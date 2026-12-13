import json
import logging
import re
from typing import Any, Optional

logger = logging.getLogger("JsonUtils")

def extract_json_from_llm(text: str, default: Optional[Any] = None) -> Any:
    """
    Robustly parses JSON from LLM outputs that may contain:
    - Direct JSON strings
    - Markdown code fences (```json ... ``` or ``` ... ```)
    - Conversational preambles or explanations
    - Trailing commas before closing braces/brackets
    """
    if not text:
        if default is not None:
            return default
        raise ValueError("Empty response text")

    text = text.strip()

    # Strip reasoning tags emitted by reasoning models (e.g. DeepSeek-R1 / Qwen thinking models)
    clean_text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()
    if clean_text:
        text = clean_text

    # 1. Direct parse attempt
    try:
        return json.loads(text)
    except Exception:
        pass

    # 2. Extract from markdown code fences: ```(?:json)? ... ```
    fence_matches = re.findall(r"```(?:json)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    for candidate in fence_matches:
        candidate = candidate.strip()
        try:
            return json.loads(candidate)
        except Exception:
            # Strip trailing commas
            cleaned = re.sub(r",\s*([}\]])", r"\1", candidate)
            try:
                return json.loads(cleaned)
            except Exception:
                pass

    # 3. Find outermost { ... }
    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidate = text[first_brace:last_brace + 1].strip()
        try:
            return json.loads(candidate)
        except Exception:
            cleaned = re.sub(r",\s*([}\]])", r"\1", candidate)
            try:
                return json.loads(cleaned)
            except Exception:
                pass

    # 4. Find outermost [ ... ]
    first_bracket = text.find("[")
    last_bracket = text.rfind("]")
    if first_bracket != -1 and last_bracket > first_bracket:
        candidate = text[first_bracket:last_bracket + 1].strip()
        try:
            return json.loads(candidate)
        except Exception:
            cleaned = re.sub(r",\s*([}\]])", r"\1", candidate)
            try:
                return json.loads(cleaned)
            except Exception:
                pass

    if default is not None:
        logger.warning(f"Could not parse JSON from LLM response, returning default. Raw: {text[:150]}")
        return default

    raise ValueError(f"Could not extract valid JSON from LLM response: {text[:150]}")
