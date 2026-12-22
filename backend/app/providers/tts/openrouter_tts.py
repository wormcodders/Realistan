import os
import re
import uuid
import base64
import asyncio
import logging
from typing import Optional, Dict, Any, List, Tuple, Union
from pathlib import Path
import httpx

from app.core.config import settings
from app.core.audio_utils import (
    build_concatenated_turn_timings_from_api_words,
    build_normalized_turn_timings,
    build_normalized_turn_timings_with_speech_bounds,
    build_turn_timings_from_api_words,
    concatenate_audio_files,
    detect_speech_envelope,
    estimate_turn_timings_from_single_audio,
    probe_audio_duration,
)
from app.core.dialogue_processor import (
    clean_dialogue_display_text,
    repair_missing_tag_brackets,
    _THOUGHT_TAG_PATTERN,
)
from app.providers.base import BaseTTSProvider
from app.providers.mock_providers import MockTTSProvider

logger = logging.getLogger("OpenRouterTTSProvider")


class _TimestampTimeoutError(RuntimeError):
    """Raised when batch timestamp alignment times out so multi-turn pinned calls can chunk cleanly."""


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
        request_word_timestamps: Optional[bool] = None,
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
        self.request_word_timestamps = True if request_word_timestamps is None else bool(request_word_timestamps)
        self.mock_fallback = MockTTSProvider()
        self.last_generation_id: Optional[str] = None
        self.last_word_timestamps: Optional[List[Dict[str, Any]]] = None

    def _has_valid_api_key(self) -> bool:
        return bool(self.api_key and self.api_key != "your-openrouter-api-key")

    @staticmethod
    def _normalize_dialogue_tags(text: str) -> str:
        """Ensures vocal emotions and expressions are enclosed in valid separate square brackets [...]."""
        cleaned = (text or "").strip()
        # Convert legacy Fish Audio scoped tags like <whisper>...</whisper> into [whisper] ...
        cleaned = re.sub(r"<(whisper|slow|emphasis)>", r"[\1] ", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"</(whisper|slow|emphasis)>", "", cleaned, flags=re.IGNORECASE)
        # Convert short parenthetical expressions like (giggle) / (chuckles) into [giggle] / [chuckles]
        cleaned = re.sub(r"\(([^()]{1,40})\)", r"[\1]", cleaned)
        cleaned = repair_missing_tag_brackets(cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned

    @classmethod
    def _format_voice_cue(cls, label: str) -> str:
        clean = re.sub(r"\s+", " ", (label or "").strip()).lower()
        return f"({clean})" if clean else ""

    @classmethod
    def _split_voice_prefix(
        cls,
        line_text: str,
        gender_label: Optional[str] = None,
        speaker_names: Optional[Dict[int, str]] = None,
        speaker_genders: Optional[Dict[int, str]] = None,
    ) -> Tuple[Optional[str], str]:
        """Extracts optional speaker/voice prefix and returns (resolved_voice_label, normalized_body)."""
        raw = (line_text or "").strip()
        if not raw:
            return None, ""

        known_genders = {
            g.strip().lower()
            for g in (speaker_genders or {}).values()
            if g and g.strip()
        }

        def _is_voice_or_speaker_prefix(prefix: str) -> Optional[str]:
            p_clean = prefix.strip()
            p_lower = p_clean.lower()
            if speaker_names and speaker_genders:
                for slot, name in speaker_names.items():
                    if name and name.strip().lower() == p_lower:
                        mapped_gender = (speaker_genders.get(slot) or "").strip()
                        return mapped_gender or p_clean
            if (
                (gender_label and p_lower == gender_label.strip().lower())
                or p_lower in known_genders
                or any(re.search(rf"\b{kw}\b", p_lower) for kw in cls.VOICE_LABEL_HINTS)
            ):
                return p_clean
            return None

        paren_match = re.match(r"^\(([^()]{1,45})\)\s*:?\s*(.+)$", raw)
        if paren_match:
            resolved = _is_voice_or_speaker_prefix(paren_match.group(1))
            if resolved:
                return resolved, cls._normalize_dialogue_tags(paren_match.group(2).strip())

        label_match = re.match(r"^([A-Za-z][A-Za-z\s\-]{1,35})\s*:\s+(.+)$", raw)
        if label_match:
            resolved = _is_voice_or_speaker_prefix(label_match.group(1))
            if resolved:
                return resolved, cls._normalize_dialogue_tags(label_match.group(2).strip())

        return None, cls._normalize_dialogue_tags(raw)

    @classmethod
    def format_turn_text_only(
        cls,
        line_text: str,
        gender_label: Optional[str] = None,
        speaker_names: Optional[Dict[int, str]] = None,
        speaker_genders: Optional[Dict[int, str]] = None,
    ) -> str:
        """Strips leading speaker/gender labels cleanly when synthesizing with a pinned Fish Audio voice_id."""
        _, clean_body = cls._split_voice_prefix(
            line_text,
            gender_label=gender_label,
            speaker_names=speaker_names,
            speaker_genders=speaker_genders,
        )
        return clean_body

    @classmethod
    def format_turn_input(
        cls,
        line_text: str,
        gender_label: Optional[str] = None,
        speaker_names: Optional[Dict[int, str]] = None,
        speaker_genders: Optional[Dict[int, str]] = None,
    ) -> str:
        """
        Formats dialogue into the Fish Audio OpenRouter TTS input format:
        '(<character native voice>) : [emotion] Dialogue text [expression].'
        Example: '(young indian boy) : [cheerful] Namaste Bhabhi ji!'
        """
        resolved_prefix, clean_body = cls._split_voice_prefix(
            line_text,
            gender_label=gender_label,
            speaker_names=speaker_names,
            speaker_genders=speaker_genders,
        )
        if not clean_body:
            return ""

        target_label = resolved_prefix or (gender_label.strip() if gender_label and gender_label.strip() else "")
        if target_label:
            return f"{cls._format_voice_cue(target_label)} : {clean_body}".strip()

        return clean_body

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

    def _build_payload(
        self,
        formatted_input: Union[str, List[Dict[str, str]]],
        voice: Optional[str] = None,
        include_timestamps: Optional[bool] = None,
    ) -> Dict[str, Any]:
        providers_list = [p.strip() for p in self.provider_only.split(",") if p.strip()]
        use_timestamps = self.request_word_timestamps if include_timestamps is None else bool(include_timestamps)
        payload: Dict[str, Any] = {
            "model": self.model,
            "input": formatted_input,
            "response_format": self.response_format,
            "provider": {"only": providers_list or ["fish-audio"]},
        }
        if voice and str(voice).strip():
            payload["voice"] = str(voice).strip()
        if use_timestamps:
            payload["timestamp_granularities"] = ["word"]
        return payload

    @staticmethod
    def _decode_tts_response(
        response: httpx.Response,
    ) -> Tuple[bytes, Optional[List[Dict[str, Any]]]]:
        """
        Parses either OpenRouter's buffered JSON response ({audio, media_type, words}) returned
        when `timestamp_granularities` is requested, or raw binary audio bytes.
        """
        content_type = response.headers.get("content-type", "").lower()
        raw_bytes = response.content or b""
        if not raw_bytes:
            raise ValueError("OpenRouter TTS returned empty audio content")

        is_json = ("application/json" in content_type) or raw_bytes.lstrip().startswith(b"{")
        if is_json:
            data = response.json()
            if isinstance(data, dict) and data.get("audio") and not data.get("error"):
                audio_val = str(data["audio"]).strip()
                if "," in audio_val and audio_val.lower().startswith("data:"):
                    audio_val = audio_val.split(",", 1)[1]
                decoded_audio = base64.b64decode(audio_val)
                if not decoded_audio:
                    raise ValueError("OpenRouter TTS decoded audio payload was empty")
                raw_words = data.get("words")
                words = list(raw_words) if isinstance(raw_words, list) else None
                return decoded_audio, words
            raise ValueError(f"OpenRouter TTS returned JSON instead of audio: {response.text[:300]}")

        return raw_bytes, None

    async def _synthesize_single_turn(
        self,
        formatted_input: Union[str, List[Dict[str, str]]],
        output_path: str,
        voice: Optional[str] = None,
        *,
        allow_timestamp_fallback: bool = True,
    ) -> str:
        """Sends a TTS request (single voice or multi-turn voice array) to OpenRouter /api/v1/audio/speech."""
        if not self._has_valid_api_key():
            raise ValueError("OPENROUTER_API_KEY is not configured")

        headers = self._build_headers()
        self.last_word_timestamps = None
        include_timestamps = self.request_word_timestamps

        last_error: Optional[Exception] = None
        max_attempts = 3
        attempt = 0
        ts_timeouts = 0

        while attempt < max_attempts:
            payload = self._build_payload(
                formatted_input,
                voice=voice,
                include_timestamps=include_timestamps,
            )
            try:
                logger.info(
                    f"Calling OpenRouter TTS ({self.model}) at '{self.url}' "
                    f"(attempt {attempt + 1}/{max_attempts}, word_timestamps={include_timestamps})..."
                )
                async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0)) as client:
                    response = await client.post(
                        url=self.url,
                        headers=headers,
                        json=payload,
                    )

                resp_text = getattr(response, "text", "") or ""
                if (
                    include_timestamps
                    and response.status_code in (400, 404, 422)
                    and "timestamp" in resp_text.lower()
                ):
                    logger.warning(
                        f"OpenRouter endpoint for '{self.model}' rejected timestamp_granularities "
                        f"(HTTP {response.status_code}); retrying without word timestamps."
                    )
                    include_timestamps = False
                    continue

                if (
                    include_timestamps
                    and response.status_code in (502, 503, 504)
                    and "timestamp" in resp_text.lower()
                ):
                    ts_timeouts += 1
                    logger.warning(
                        f"OpenRouter TTS timestamps timed out (HTTP {response.status_code}, "
                        f"retry {ts_timeouts}): {resp_text[:200]}"
                    )
                    if ts_timeouts == 1:
                        await asyncio.sleep(1.0)
                        continue
                    if not allow_timestamp_fallback:
                        raise _TimestampTimeoutError(f"HTTP {response.status_code}: {resp_text[:200]}")
                    logger.warning(
                        "Falling back to audio synthesis without OpenRouter word timestamps after repeated timestamp timeout."
                    )
                    include_timestamps = False
                    attempt = 0
                    continue

                if response.status_code in (429, 500, 502, 503, 504) and attempt < max_attempts - 1:
                    logger.warning(
                        f"OpenRouter TTS returned HTTP {response.status_code} "
                        f"(attempt {attempt + 1}/{max_attempts}): {resp_text[:200]}"
                    )
                    attempt += 1
                    await asyncio.sleep(1.0 * attempt)
                    continue

                response.raise_for_status()

                audio_bytes, word_timestamps = self._decode_tts_response(response)
                Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                with open(output_path, "wb") as f:
                    f.write(audio_bytes)

                generation_id = response.headers.get("X-Generation-Id")
                self.last_generation_id = generation_id
                self.last_word_timestamps = word_timestamps
                logger.info(
                    f"Audio saved: {output_path}. Generation ID: {generation_id} "
                    f"(api_words={len(word_timestamps) if word_timestamps else 0})"
                )
                return output_path

            except _TimestampTimeoutError:
                raise
            except httpx.HTTPStatusError as e:
                last_error = e
                logger.error(f"OpenRouter TTS HTTP error {e.response.status_code}: {e.response.text[:300]}")
                break
            except httpx.TimeoutException as e:
                last_error = e
                if include_timestamps:
                    ts_timeouts += 1
                    logger.warning(f"OpenRouter TTS timed out with word timestamps (retry {ts_timeouts}): {e}")
                    if ts_timeouts == 1:
                        await asyncio.sleep(1.0)
                        continue
                    if not allow_timestamp_fallback:
                        raise _TimestampTimeoutError(str(e))
                    include_timestamps = False
                    attempt = 0
                    continue
                attempt += 1
                if attempt < max_attempts:
                    await asyncio.sleep(1.0 * attempt)
                    continue
                break
            except httpx.RequestError as e:
                last_error = e
                logger.warning(f"OpenRouter TTS request failed (attempt {attempt + 1}/{max_attempts}): {e}")
                attempt += 1
                if attempt < max_attempts:
                    await asyncio.sleep(1.0 * attempt)
                    continue
                break
            except Exception as e:
                last_error = e
                logger.error(f"OpenRouter TTS synthesis error: {e}")
                break

        raise RuntimeError(f"OpenRouter TTS call failed: {last_error}")

    def _finalize_single_batch_timings(
        self,
        turn_meta: List[Dict[str, Any]],
        audio_path: str,
        timings_out: List[Dict[str, Any]],
        api_words: Optional[List[Dict[str, Any]]],
    ) -> None:
        dur = probe_audio_duration(audio_path)
        aligned = (
            build_turn_timings_from_api_words(turn_meta, api_words, audio_path, dur)
            if api_words
            else None
        )
        timings_out.clear()
        if aligned:
            timings_out.extend(aligned)
        else:
            timings_out.extend(estimate_turn_timings_from_single_audio(turn_meta, audio_path, dur))

    async def _synthesize_turn_by_turn_and_concat(
        self,
        *,
        turns: List[Tuple[int, str, str]],
        turn_meta: List[Dict[str, Any]],
        voice_id_map: Dict[int, str],
        speaker_genders: Optional[Dict[int, str]],
        speaker_names: Optional[Dict[int, str]],
        ext: str,
        timings_out: Optional[List[Dict[str, Any]]],
    ) -> str:
        """Synthesizes turns individually (keeping pinned voices & word timestamps per turn) and stitches them cleanly."""
        turn_audio_paths: List[str] = []
        per_turn_words: List[Optional[List[Dict[str, Any]]]] = []
        raw_turn_durations: List[float] = []
        turn_speech_bounds: List[tuple[float, float]] = []
        turn_pause = 0.25
        try:
            for idx, (slot, text, _) in enumerate(turns):
                gender_label = (speaker_genders or {}).get(slot)
                if slot == self.NARRATOR_SLOT and not gender_label:
                    gender_label = "Man Voice"
                vid = voice_id_map.get(slot, "")
                temp_turn_path = str(settings.TEMP_DIR / f"or_turn_{idx}_{uuid.uuid4().hex[:8]}{ext}")
                if vid:
                    txt = self.format_turn_text_only(
                        text,
                        gender_label=gender_label,
                        speaker_names=speaker_names,
                        speaker_genders=speaker_genders,
                    )
                    await self._synthesize_single_turn(
                        txt or text.strip(),
                        temp_turn_path,
                        voice=vid,
                        allow_timestamp_fallback=True,
                    )
                else:
                    formatted_line = self.format_turn_input(
                        text,
                        gender_label=gender_label,
                        speaker_names=speaker_names,
                        speaker_genders=speaker_genders,
                    )
                    pref_match = re.match(r"^\(([^)]+)\)\s*:", formatted_line)
                    if pref_match:
                        turn_meta[idx]["prefix_words"] = pref_match.group(1).split()
                    await self._synthesize_single_turn(
                        formatted_line,
                        temp_turn_path,
                        allow_timestamp_fallback=True,
                    )
                per_turn_words.append(self.last_word_timestamps)
                turn_audio_paths.append(temp_turn_path)
                t_dur = probe_audio_duration(temp_turn_path)
                raw_turn_durations.append(t_dur)
                a_s, a_e, _ = detect_speech_envelope(temp_turn_path, t_dur)
                turn_speech_bounds.append((a_s, a_e))

            target_filename = f"voice_openrouter_{uuid.uuid4().hex[:12]}{ext}"
            final_target = str(settings.MEDIA_DIR / target_filename)
            concatenate_audio_files(turn_audio_paths, final_target, pause_duration=turn_pause)
            if timings_out is not None:
                final_total = probe_audio_duration(final_target)
                timings_out.clear()
                timings_out.extend(
                    build_concatenated_turn_timings_from_api_words(
                        turn_meta,
                        per_turn_words,
                        turn_audio_paths,
                        raw_turn_durations,
                        turn_speech_bounds,
                        final_total,
                        pause_duration=turn_pause,
                    )
                )
            return final_target
        finally:
            for tmp_p in turn_audio_paths:
                if os.path.exists(tmp_p):
                    try:
                        os.remove(tmp_p)
                    except OSError:
                        pass

    async def generate_speech(
        self,
        script: str,
        speaker_samples: Optional[Dict[int, str]] = None,
        speaker_transcripts: Optional[Dict[int, str]] = None,
        speaker_genders: Optional[Dict[int, str]] = None,
        speaker_names: Optional[Dict[int, str]] = None,
        speaker_voice_ids: Optional[Dict[int, str]] = None,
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
                "raw_text": self._normalize_dialogue_tags(
                    self._split_voice_prefix(
                        text,
                        gender_label=(speaker_genders or {}).get(slot),
                        speaker_names=speaker_names,
                        speaker_genders=speaker_genders,
                    )[1] or text
                ),
            }
            for slot, text, b_type in turns
        ]
        ext = f".{self.response_format.lstrip('.')}"
        voice_id_map = {int(k): str(v).strip() for k, v in (speaker_voice_ids or {}).items() if v and str(v).strip()}
        turn_voice_ids = [voice_id_map.get(slot, "") for slot, _, _ in turns]
        all_pinned = all(bool(vid) for vid in turn_voice_ids)
        any_pinned = any(bool(vid) for vid in turn_voice_ids)

        try:
            if all_pinned:
                clean_texts = []
                for slot, text, _ in turns:
                    gender_label = (speaker_genders or {}).get(slot)
                    if slot == self.NARRATOR_SLOT and not gender_label:
                        gender_label = "Man Voice"
                    txt = self.format_turn_text_only(
                        text,
                        gender_label=gender_label,
                        speaker_names=speaker_names,
                        speaker_genders=speaker_genders,
                    )
                    clean_texts.append(txt or text.strip())

                unique_voices = set(turn_voice_ids)
                target_filename = f"voice_openrouter_{uuid.uuid4().hex[:12]}{ext}"
                target_path = str(settings.MEDIA_DIR / target_filename)
                allow_batch_ts_fallback = len(turns) <= 1

                try:
                    if len(unique_voices) == 1:
                        pinned_voice = turn_voice_ids[0]
                        logger.info(
                            f"Synthesizing {len(turns)} turn(s) in a single OpenRouter TTS request "
                            f"with pinned Fish Audio voice '{pinned_voice}'..."
                        )
                        out_path = await self._synthesize_single_turn(
                            "\n".join(clean_texts),
                            target_path,
                            voice=pinned_voice,
                            allow_timestamp_fallback=allow_batch_ts_fallback,
                        )
                    else:
                        turn_payload = [
                            {"text": txt, "voice": vid}
                            for txt, vid in zip(clean_texts, turn_voice_ids)
                        ]
                        logger.info(
                            f"Synthesizing {len(turns)} turn(s) in a single multi-speaker OpenRouter TTS request "
                            f"with {len(unique_voices)} pinned Fish Audio voice IDs..."
                        )
                        out_path = await self._synthesize_single_turn(
                            turn_payload,
                            target_path,
                            allow_timestamp_fallback=allow_batch_ts_fallback,
                        )
                except _TimestampTimeoutError:
                    logger.warning(
                        f"Multi-turn OpenRouter batch timestamps timed out across {len(turns)} pinned turns; "
                        f"switching to per-turn pinned synthesis to preserve word timestamps cleanly."
                    )
                    return await self._synthesize_turn_by_turn_and_concat(
                        turns=turns,
                        turn_meta=turn_meta,
                        voice_id_map=voice_id_map,
                        speaker_genders=speaker_genders,
                        speaker_names=speaker_names,
                        ext=ext,
                        timings_out=timings_out,
                    )

                if timings_out is not None:
                    self._finalize_single_batch_timings(
                        turn_meta,
                        out_path,
                        timings_out,
                        self.last_word_timestamps,
                    )
                return out_path

            if any_pinned:
                # Mixed pinned + unpinned speakers: synthesize turn-by-turn so pinned turns lock exact voice_id
                logger.info(
                    f"Mixed pinned/unpinned speakers across {len(turns)} turn(s); synthesizing per turn and concatenating..."
                )
                return await self._synthesize_turn_by_turn_and_concat(
                    turns=turns,
                    turn_meta=turn_meta,
                    voice_id_map=voice_id_map,
                    speaker_genders=speaker_genders,
                    speaker_names=speaker_names,
                    ext=ext,
                    timings_out=timings_out,
                )

            # Unpinned fallback: batch all turns with parenthesized native voice cues in a single request
            formatted_lines: List[str] = []
            for idx, (slot, text, _) in enumerate(turns):
                gender_label = (speaker_genders or {}).get(slot)
                if slot == self.NARRATOR_SLOT and not gender_label:
                    gender_label = "Man Voice"
                line_input = self.format_turn_input(
                    text,
                    gender_label=gender_label,
                    speaker_names=speaker_names,
                    speaker_genders=speaker_genders,
                )
                if line_input:
                    formatted_lines.append(line_input)
                    pref_match = re.match(r"^\(([^)]+)\)\s*:", line_input)
                    if pref_match and idx < len(turn_meta):
                        turn_meta[idx]["prefix_words"] = pref_match.group(1).split()

            combined_input = "\n".join(formatted_lines) if formatted_lines else self.format_turn_input(
                script.strip(),
                gender_label=(speaker_genders or {}).get(0),
                speaker_names=speaker_names,
                speaker_genders=speaker_genders,
            )

            logger.info(
                f"Synthesizing {len(turns)} turn(s) in a single OpenRouter TTS request "
                f"with parenthesized native voice cues..."
            )
            target_filename = f"voice_openrouter_{uuid.uuid4().hex[:12]}{ext}"
            target_path = str(settings.MEDIA_DIR / target_filename)
            out_path = await self._synthesize_single_turn(combined_input, target_path)
            if timings_out is not None:
                self._finalize_single_batch_timings(
                    turn_meta,
                    out_path,
                    timings_out,
                    self.last_word_timestamps,
                )
            return out_path
        except Exception as e:
            logger.warning(f"Falling back to mock TTS due to: {e}")
            return await self.mock_fallback.generate_speech(script=script, timings_out=timings_out)
