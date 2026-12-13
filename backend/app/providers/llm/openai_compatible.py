import asyncio
import json
import logging
import re
import httpx
from typing import Optional, Mapping

from app.core.config import settings
from app.providers.base import BaseLLMProvider
from app.providers.mock_providers import MockLLMProvider

logger = logging.getLogger("OpenAICompatibleProvider")

class OpenAICompatibleProvider(BaseLLMProvider):
    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        timeout_seconds: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ):
        self.base_url = (base_url or settings.OPENAI_BASE_URL or "https://api.openai.com/v1").rstrip("/")
        self.api_key = api_key if api_key is not None else settings.OPENAI_API_KEY
        self.model = model or settings.OPENAI_MODEL or "gpt-4o-mini"
        self.temperature = 0.7 if temperature is None else float(temperature)
        self.timeout_seconds = 180.0 if timeout_seconds is None else max(10.0, float(timeout_seconds))
        self.max_tokens = int(max_tokens) if max_tokens else None
        self.mock_fallback = MockLLMProvider()

    @staticmethod
    def _compute_rate_limit_wait(headers: Optional[Mapping[str, str]], err_text: str, retry_idx: int) -> float:
        """Parses Retry-After, OpenAI 'try again in Xs/ms', or Limit/Used/Requested TPM math for backoff."""
        if headers:
            ra = headers.get("retry-after") or headers.get("Retry-After")
            if ra is not None:
                try:
                    return max(1.0, min(30.0, float(ra) + 0.5))
                except (ValueError, TypeError):
                    pass

        m_try = re.search(r"try again in\s+(\d+(?:\.\d+)?)\s*(ms|s)\b", err_text or "", re.IGNORECASE)
        if m_try:
            val = float(m_try.group(1))
            if m_try.group(2).lower() == "ms":
                val /= 1000.0
            return max(1.5, min(30.0, val + 0.75))

        m_tpm = re.search(r"Limit\s+(\d+)\s*,\s*Used\s+(\d+)\s*,\s*Requested\s+(\d+)", err_text or "", re.IGNORECASE)
        if m_tpm:
            limit_v = max(1, int(m_tpm.group(1)))
            used_v = int(m_tpm.group(2))
            req_v = int(m_tpm.group(3))
            deficit = max(0, (used_v + req_v) - limit_v)
            per_sec = limit_v / 60.0
            est = (deficit / per_sec) + 1.5 if per_sec > 0 else 4.0
            return max(2.5, min(30.0, est + retry_idx * 1.5))

        fallback_schedule = [4.0, 8.0, 15.0]
        return fallback_schedule[min(retry_idx, len(fallback_schedule) - 1)]

    async def generate_text(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        api_key = self.api_key
        base_url = self.base_url
        model = self.model

        is_default_openai = "api.openai.com" in base_url.lower()
        is_local = any(h in base_url.lower() for h in ["localhost", "127.0.0.1", "0.0.0.0", "192.168.", "trycloudflare.com", ".loca.lt", "ngrok"])
        model_lower = model.lower()
        is_strict_model = any(x in model_lower for x in ["o1", "o3", "gpt-6", "luna", "reasoning", "deepseek-r1"])

        # Only fall back to MockLLMProvider if targeting default official OpenAI API with NO API key configured
        if is_default_openai and not api_key:
            logger.info("Default OpenAI endpoint configured without an API key. Falling back to MockLLMProvider.")
            return await self.mock_fallback.generate_text(system_prompt, user_prompt, json_mode)

        headers = {
            "Content-Type": "application/json"
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        else:
            headers["Authorization"] = "Bearer local"

        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ]
        }

        # Reasoning models strictly reject custom temperature (require default 1)
        if not is_strict_model:
            payload["temperature"] = self.temperature

        if self.max_tokens and self.max_tokens > 0:
            payload["max_tokens"] = self.max_tokens

        # Send response_format in JSON mode when model is not an early reasoning model
        if json_mode and not any(x in model_lower for x in ["o1-mini", "o1-preview"]):
            payload["response_format"] = {"type": "json_object"}

        # Intelligent retry loop with error diagnosis & rate-limit backoff
        last_exception = None
        last_error_detail = ""
        rate_limit_retries = 0
        non_rl_attempts = 0
        total_attempts = 0

        while non_rl_attempts < 3 and total_attempts < 6:
            total_attempts += 1
            try:
                # Generous timeout (configurable per module in DB; defaults to 180s)
                async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                    response = await client.post(f"{base_url}/chat/completions", headers=headers, json=payload)

                    if response.status_code == 200:
                        content = None

                        # Case A: Standard non-streaming JSON
                        if response.text.strip().startswith("{"):
                            try:
                                data = response.json()
                                if "choices" in data and len(data["choices"]) > 0:
                                    choice = data["choices"][0]
                                    if "message" in choice and choice["message"].get("content"):
                                        content = choice["message"]["content"]
                                    elif "text" in choice:
                                        content = choice["text"]
                            except Exception:
                                pass

                        # Case B: Server-Sent Events (SSE) streaming chunks (e.g. data: {"choices": [{"delta": ...}]})
                        if not content and "data:" in response.text:
                            content_parts = []
                            reasoning_parts = []
                            for line in response.text.splitlines():
                                line = line.strip()
                                if line.startswith("data:"):
                                    chunk = line[5:].strip()
                                    if chunk == "[DONE]":
                                        break
                                    try:
                                        cdata = json.loads(chunk)
                                        if "choices" in cdata and len(cdata["choices"]) > 0:
                                            delta = cdata["choices"][0].get("delta", {})
                                            if delta.get("content"):
                                                content_parts.append(delta["content"])
                                            elif delta.get("reasoning_content"):
                                                reasoning_parts.append(delta["reasoning_content"])
                                    except Exception:
                                        pass
                            content = "".join(content_parts).strip()
                            if not content and reasoning_parts:
                                content = "".join(reasoning_parts).strip()

                        if content:
                            return content

                    err_text = response.text
                    last_error_detail = f"HTTP {response.status_code}: {err_text[:200]}"
                    logger.warning(f"LLM API returned status {response.status_code} (try {total_attempts}): {err_text[:200]}")

                    if response.status_code in (429, 503) and rate_limit_retries < 3:
                        resp_headers = getattr(response, "headers", None)
                        wait_s = self._compute_rate_limit_wait(resp_headers, err_text, rate_limit_retries)
                        rate_limit_retries += 1
                        logger.info(f"LLM rate limited ({response.status_code}); waiting {wait_s:.1f}s before retry {rate_limit_retries}/3...")
                        await asyncio.sleep(wait_s)
                        continue

                    if response.status_code == 400 and non_rl_attempts < 2:
                        modified = False

                        # 1. Temperature fix: remove temperature if rejected
                        if ("temperature" in err_text.lower() or non_rl_attempts == 1) and "temperature" in payload:
                            logger.info("Removing 'temperature' from payload to satisfy model requirement.")
                            del payload["temperature"]
                            modified = True

                        # 2. Response format fix: remove response_format if rejected
                        if ("response_format" in err_text.lower() or "json_object" in err_text.lower() or non_rl_attempts == 1) and "response_format" in payload:
                            logger.info("Removing 'response_format' from payload and relying on prompt JSON directives.")
                            del payload["response_format"]
                            modified = True

                        # 3. System role fix: convert system role if rejected
                        if "system" in err_text.lower() and any(m.get("role") == "system" for m in payload.get("messages", [])):
                            logger.info("Converting 'system' role into user prompt prefix for model compatibility.")
                            new_msgs = []
                            sys_content = ""
                            for m in payload["messages"]:
                                if m["role"] == "system":
                                    sys_content = m["content"]
                                else:
                                    if sys_content:
                                        new_msgs.append({"role": "user", "content": f"{sys_content}\n\n{m['content']}"})
                                        sys_content = ""
                                    else:
                                        new_msgs.append(m)
                            payload["messages"] = new_msgs
                            modified = True

                        if modified:
                            non_rl_attempts += 1
                            continue

                    response.raise_for_status()

            except Exception as e:
                last_exception = e
                non_rl_attempts += 1
                if not last_error_detail:
                    last_error_detail = str(e)
                logger.error(f"OpenAI compatible call attempt {non_rl_attempts}/3 failed: {e}")
                if non_rl_attempts < 3:
                    payload.pop("temperature", None)
                    payload.pop("response_format", None)
                    continue

        if is_default_openai and not api_key:
            logger.info("OpenAI default fallback to mock generator.")
            return await self.mock_fallback.generate_text(system_prompt, user_prompt, json_mode)

        err_msg = last_error_detail or str(last_exception) or "Unknown LLM error"
        logger.error(f"OpenAI compatible call completely failed ({base_url} / {model}): {err_msg}")
        raise RuntimeError(f"LLM request failed ({model} at {base_url}): {err_msg}")
