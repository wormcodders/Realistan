import os
import re
import uuid
import asyncio
import logging
from typing import Optional, Dict, Any, List, Tuple
from pathlib import Path
import httpx

from app.core.config import settings
from app.core.audio_utils import (
    build_normalized_turn_timings,
    concatenate_audio_files,
    probe_audio_duration,
)
from app.core.dialogue_processor import clean_dialogue_display_text, _THOUGHT_TAG_PATTERN
from app.providers.base import BaseTTSProvider
from app.providers.mock_providers import MockTTSProvider

logger = logging.getLogger("OpenRouterTTSProvider")


class OpenRouterTTSProvider(BaseTTSProvider):
    """Text-to-Speech provider backed by OpenRouter's /api/v1/audio/speech endpoint."""

    DEFAULT_URL = "https://openrouter.ai/api/v1/audio/speech"
    NARRATOR_SLOT = -1
    VOICE_LABEL_HINTS = (
        "woman", "man", "girl", "boy", "female", "male",
        "lady", "gentleman", "narrator", "storyteller", "speaker", "child", "kid", "elder"
    )

    def __init__(
        self,
        endpoint: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        response_format: Optional[str] = None,
        provider_only: Optional[str] = None,
        site_url: Optional[str] = None,
        site_name: Optional[str] = None,
    ):
        raw_url = (endpoint or settings.OPENROUTER_TTS_URL or self.DEFAULT_URL).strip().rstrip("/")
        if raw_url.endswith("/v1"):
            raw_url = f"{raw_url}/audio/speech"
        self.url = raw_url
        self.api_key = (api_key or "").strip() or (settings.OPENROUTER_API_KEY or "").strip()
        self.model = (model or settings.OPENROUTER_TTS_MODEL or "fish-audio/s3-pro:free").strip()
        self.response_format = (response_format or settings.OPENROUTER_TTS_RESPONSE_FORMAT or "mp3").strip()
        self.provider_only = (provider_only or settings.OPENROUTER_TTS_PROVIDER_ONLY or "fish-audio").strip()
        self.site_url = (site_url if site_url is not None else settings.OPENROUTER_SITE_URL).strip()
        self.site_name = (site_name if site_name is not None else settings.OPENROUTER_SITE_NAME).strip()
        self.mock_fallback = MockTTSProvider()
        self.last_generation_id: Optional[str] = None

    def _has_valid_api_key(self) -> bool:
        return bool(self.api_key and self.api_key != "your-openrouter-api-key")

    @staticmethod
    def _normalize_dialogue_tags(text: str) -> str:
        """Ensures vocal emotions and expressions are enclosed in square brackets [...]."""
        cleaned = (text or "").strip()
        # Convert legacy Fish Audio scoped tags like <whisper>...</whisper> into [whisper] ...
        cleaned = re.sub(r"<(whisper|slow|emphasis)>", r"[\1] ", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"</(whisper|slow|emphasis)>", "", cleaned, flags=re.IGNORECASE)
        # Convert short parenthetical expressions like (giggle) / (chuckles) into [giggle] / [chuckles]
        cleaned = re.sub(r"\(([^()]{1,40})\)", r"[\1]", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned

    @classmethod
    def format_turn_input(
        cls,
        line_text: str,
        gender_label: Optional[str] = None,
        speaker_names: Optional[Dict[int, str]] = None,
        speaker_genders: Optional[Dict[int, str]] = None,
    ) -> str:
        """
        Formats dialogue into the OpenRouter TTS input format:
        '<Character Gender> : [emotion] Dialogue text [expression].'
        Example: 'Indian Woman : [excitment] Hi Sister.. long Time.. [giggle].'
        """
        cleaned = cls._normalize_dialogue_tags(line_text)
        if not cleaned:
            return ""

        # Check if line already starts with an explicit gender/character label like 'Indian Woman : ...'
        label_match = re.match(r"^([A-Za-z][A-Za-z\s\-]{1,35})\s*:\s+(.+)$", cleaned)
        if label_match:
            prefix = label_match.group(1).strip()
            body = label_match.group(2).strip()
            prefix_lower = prefix.lower()

            # Upgrade character name prefix to their voice gender if mapped
            if speaker_names and speaker_genders:
                for slot, name in speaker_names.items():
                    if name and name.strip().lower() == prefix_lower:
                        mapped_gender = (speaker_genders.get(slot) or "").strip()
                        return f"{mapped_gender or prefix} : {body}"

            known_genders = {
                g.strip().lower()
                for g in (speaker_genders or {}).values()
                if g and g.strip()
            }
            is_known_voice_label = (
                (gender_label and prefix_lower == gender_label.strip().lower())
                or prefix_lower in known_genders
                or any(re.search(rf"\b{kw}\b", prefix_lower) for kw in cls.VOICE_LABEL_HINTS)
            )
            if is_known_voice_label:
                return f"{prefix} : {body}"

        if gender_label and gender_label.strip():
            return f"{gender_label.strip()} : {cleaned}"

        return cleaned

    def _build_headers(self) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if self.site_url:
            headers["HTTP-Referer"] = self.site_url
        if self.site_name:
            headers["X-OpenRouter-Title"] = self.site_name
        return headers

    def _build_payload(self, formatted_input: str) -> Dict[str, Any]:
        providers_list = [p.strip() for p in self.provider_only.split(",") if p.strip()]
        return {
            "model": self.model,
            "input": formatted_input,
            "response_format": self.response_format,
            "provider": {"only": providers_list or ["fish-audio"]},
        }

    async def _synthesize_single_turn(
        self,
        formatted_input: str,
        output_path: str,
    ) -> str:
        """Sends a single dialogue turn to OpenRouter /api/v1/audio/speech and saves MP3 audio."""
        if not self._has_valid_api_key():
            raise ValueError("OPENROUTER_API_KEY is not configured")

        headers = self._build_headers()
        payload = self._build_payload(formatted_input)

        last_error: Optional[Exception] = None
        max_attempts = 3

        for attempt in range(max_attempts):
            try:
                logger.info(
                    f"Calling OpenRouter TTS ({self.model}) at '{self.url}' "
                    f"(attempt {attempt + 1}/{max_attempts})..."
                )
                async with httpx.AsyncClient(timeout=120.0) as client:
                    response = await client.post(
                        url=self.url,
                        headers=headers,
                        json=payload,
                    )

                if response.status_code in (429, 500, 502, 503, 504) and attempt < max_attempts - 1:
                    logger.warning(
                        f"OpenRouter TTS returned HTTP {response.status_code} "
                        f"(attempt {attempt + 1}/{max_attempts}): {response.text[:200]}"
                    )
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue

                response.raise_for_status()

                content_type = response.headers.get("content-type", "").lower()
                if not response.content:
                    raise ValueError("OpenRouter TTS returned empty audio content")
                if "application/json" in content_type or response.content.lstrip().startswith(b"{"):
                    raise ValueError(f"OpenRouter TTS returned JSON instead of audio: {response.text[:300]}")

                Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                with open(output_path, "wb") as f:
                    f.write(response.content)

                generation_id = response.headers.get("X-Generation-Id")
                self.last_generation_id = generation_id
                logger.info(f"Audio saved: {output_path}. Generation ID: {generation_id}")
                return output_path

            except httpx.HTTPStatusError as e:
                last_error = e
                logger.error(f"OpenRouter TTS HTTP error {e.response.status_code}: {e.response.text[:300]}")
                break
            except (httpx.RequestError, httpx.TimeoutException) as e:
                last_error = e
                logger.warning(f"OpenRouter TTS request failed (attempt {attempt + 1}/{max_attempts}): {e}")
                if attempt < max_attempts - 1:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                break
            except Exception as e:
                last_error = e
                logger.error(f"OpenRouter TTS synthesis error: {e}")
                break

        raise RuntimeError(f"OpenRouter TTS call failed: {last_error}")

    async def generate_speech(
        self,
        script: str,
        speaker_samples: Optional[Dict[int, str]] = None,
        speaker_transcripts: Optional[Dict[int, str]] = None,
        speaker_genders: Optional[Dict[int, str]] = None,
        speaker_names: Optional[Dict[int, str]] = None,
        director_note: str = "",
        session: Any = None,
        timings_out: Optional[List[Dict[str, Any]]] = None,
        **kwargs
    ) -> str:
        raw_lines = [l.strip() for l in script.splitlines() if l.strip()]
        turns: List[Tuple[int, str, str]] = []

        for idx, line in enumerate(raw_lines):
            slot_match = re.match(r"^(?:S(\d+)|(NARRATOR|NARRATION|VOICEOVER))\s*:\s*(.*)$", line, re.IGNORECASE)
            if slot_match:
                if slot_match.group(1) is not None:
                    slot = int(slot_match.group(1))
                    b_type = "thought" if _THOUGHT_TAG_PATTERN.search(line) else "speech"
                else:
                    slot = self.NARRATOR_SLOT
                    b_type = "narration"
                text = slot_match.group(3).strip()
            else:
                slot = idx
                b_type = "thought" if _THOUGHT_TAG_PATTERN.search(line) else "speech"
                text = line
            if text:
                turns.append((slot, text, b_type))

        if not turns:
            turns = [(0, script.strip(), "speech")]

        turn_meta = [
            {
                "slot": slot,
                "bubble_type": b_type,
                "text": clean_dialogue_display_text(text),
            }
            for slot, text, b_type in turns
        ]
        ext = f".{self.response_format.lstrip('.')}"
        turn_pause = 0.30

        try:
            if len(turns) == 1:
                slot, single_text, _ = turns[0]
                gender_label = (speaker_genders or {}).get(slot)
                if slot == self.NARRATOR_SLOT and not gender_label:
                    gender_label = "Man Voice"
                formatted_input = self.format_turn_input(
                    single_text,
                    gender_label=gender_label,
                    speaker_names=speaker_names,
                    speaker_genders=speaker_genders,
                )
                target_filename = f"voice_openrouter_{uuid.uuid4().hex[:12]}{ext}"
                target_path = str(settings.MEDIA_DIR / target_filename)
                out_path = await self._synthesize_single_turn(formatted_input, target_path)
                if timings_out is not None:
                    dur = probe_audio_duration(out_path)
                    timings_out.clear()
                    timings_out.extend(
                        build_normalized_turn_timings(turn_meta, [dur], dur, pause_duration=0.0)
                    )
                return out_path

            logger.info(
                f"Sequential multi-turn script detected ({len(turns)} turns). "
                "Synthesizing each turn individually via OpenRouter TTS for exact bubble sync..."
            )
            turn_audio_paths: List[str] = []
            raw_turn_durations: List[float] = []
            try:
                for idx, (slot, text, _) in enumerate(turns):
                    gender_label = (speaker_genders or {}).get(slot)
                    if slot == self.NARRATOR_SLOT and not gender_label:
                        gender_label = "Man Voice"
                    formatted_input = self.format_turn_input(
                        text,
                        gender_label=gender_label,
                        speaker_names=speaker_names,
                        speaker_genders=speaker_genders,
                    )
                    temp_turn_path = str(settings.TEMP_DIR / f"or_turn_{idx}_{uuid.uuid4().hex[:8]}{ext}")
                    await self._synthesize_single_turn(formatted_input, temp_turn_path)
                    turn_audio_paths.append(temp_turn_path)
                    raw_turn_durations.append(probe_audio_duration(temp_turn_path))

                target_filename = f"voice_openrouter_{uuid.uuid4().hex[:12]}{ext}"
                final_target = str(settings.MEDIA_DIR / target_filename)
                concatenate_audio_files(turn_audio_paths, final_target, pause_duration=turn_pause)
                if timings_out is not None:
                    final_total = probe_audio_duration(final_target)
                    timings_out.clear()
                    timings_out.extend(
                        build_normalized_turn_timings(
                            turn_meta,
                            raw_turn_durations,
                            final_total,
                            pause_duration=turn_pause,
                        )
                    )
                logger.info(f"Successfully assembled sequential scene audio ({len(turns)} turns): {final_target}")
                return final_target
            finally:
                for tmp_p in turn_audio_paths:
                    if os.path.exists(tmp_p):
                        try:
                            os.remove(tmp_p)
                        except Exception:
                            pass

        except Exception as e:
            logger.warning(f"Falling back to mock TTS due to: {e}")
            return await self.mock_fallback.generate_speech(script=script, timings_out=timings_out)
