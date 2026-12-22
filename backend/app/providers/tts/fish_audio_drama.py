import os
import re
import shutil
import uuid
import logging
from typing import Optional, Dict, Any, List, Tuple
from pathlib import Path
from gradio_client import handle_file

from app.core.config import settings
from app.core.audio_utils import (
    build_normalized_turn_timings,
    concatenate_audio_files,
    probe_audio_duration,
)
from app.core.dialogue_processor import clean_dialogue_display_text, _THOUGHT_TAG_PATTERN
from app.core.token_manager import HFTokenManager
from app.providers.base import BaseTTSProvider
from app.providers.mock_providers import MockTTSProvider
from app.providers.gradio_utils import create_gradio_client
from app.services.media_storage import MediaStorageService

logger = logging.getLogger("FishAudioDrama3Provider")

class FishAudioDrama3Provider(BaseTTSProvider):
    def __init__(self, space_name: Optional[str] = None):
        self.space_name = space_name or settings.TTS_SPACE_NAME
        self.mock_fallback = MockTTSProvider()

    async def _synthesize_single_turn(
        self,
        slot: int,
        line_text: str,
        speaker_samples: Optional[Dict[int, str]],
        speaker_transcripts: Optional[Dict[int, str]],
        director_note: str = "",
        session: Any = None
    ) -> str:
        """Synthesizes a single character's dialogue turn via Fish Audio Drama 3."""
        # Setup audio files: slot gets its sample if present, all others None (blank)
        sample_path = (speaker_samples or {}).get(slot)
        slot_audio = None
        if sample_path:
            try:
                local_sample = await MediaStorageService.ensure_local_file(sample_path)
                if local_sample and os.path.exists(local_sample):
                    slot_audio = handle_file(local_sample)
            except Exception as e:
                logger.warning(f"Error handling voice sample for S{slot}: {e}")

        s0_audio = slot_audio if slot == 0 else None
        s1_audio = slot_audio if slot == 1 else None
        s2_audio = slot_audio if slot == 2 else None
        s3_audio = slot_audio if slot == 3 else None

        slot_transcript = (speaker_transcripts or {}).get(slot, "")
        s0_text = slot_transcript if slot == 0 else ""
        s1_text = slot_transcript if slot == 1 else ""
        s2_text = slot_transcript if slot == 2 else ""
        s3_text = slot_transcript if slot == 3 else ""

        turn_script = f"S{slot}: {line_text.strip()}"
        max_attempts = max(1, await HFTokenManager.get_pool_size(session=session))
        last_error = None

        for attempt in range(max_attempts):
            async with HFTokenManager.lease_token(service="tts", session=session) as active_token:
                try:
                    logger.info(f"Calling Fish Audio Drama 3 for S{slot} on '{self.space_name}' (attempt {attempt+1}/{max_attempts})...")
                    client = create_gradio_client(self.space_name, hf_token=active_token)
                    
                    result = client.predict(
                        script=turn_script,
                        s0_audio=s0_audio,
                        s1_audio=s1_audio,
                        s2_audio=s2_audio,
                        s3_audio=s3_audio,
                        s0_text=s0_text,
                        s1_text=s1_text,
                        s2_text=s2_text,
                        s3_text=s3_text,
                        note=director_note,
                        use_context=False,
                        temperature=1.0,
                        top_p=0.9,
                        top_k=0,
                        max_frames=220,
                        seed=-1,
                        api_name="/synthesize"
                    )

                    if active_token:
                        await HFTokenManager.record_success(active_token, service="tts")

                    if result and isinstance(result, (list, tuple)) and len(result) > 0:
                        audio_filepath = result[0]
                        if isinstance(audio_filepath, str) and os.path.exists(audio_filepath):
                            return audio_filepath
                            
                    raise ValueError(f"Unexpected output from Fish Audio for S{slot}: {result}")

                except Exception as e:
                    err_str = str(e)
                    last_error = err_str
                    logger.error(f"Fish Audio call for S{slot} failed: {err_str}")
                    
                    if HFTokenManager.is_quota_error(err_str) and active_token:
                        await HFTokenManager.mark_exhausted(active_token, service="tts", hours=24)
                        continue
                    else:
                        break

        raise RuntimeError(f"Fish Audio Drama 3 turn for S{slot} failed: {last_error}")

    async def generate_speech(
        self,
        script: str,
        speaker_samples: Optional[Dict[int, str]] = None,
        speaker_transcripts: Optional[Dict[int, str]] = None,
        director_note: str = "",
        session: Any = None,
        timings_out: Optional[List[Dict[str, Any]]] = None,
        **kwargs
    ) -> str:
        # Parse dialogue lines into sequential speaker turns
        raw_lines = [l.strip() for l in script.splitlines() if l.strip()]
        turns: List[Tuple[int, str, str]] = []

        for idx, line in enumerate(raw_lines):
            slot_match = re.match(r"^S(\d+):\s*(.*)$", line)
            if slot_match:
                slot = int(slot_match.group(1))
                text = slot_match.group(2)
            else:
                slot = idx
                text = line
            b_type = "thought" if _THOUGHT_TAG_PATTERN.search(line) else "speech"
            if text.strip():
                turns.append((slot, text, b_type))

        if not turns:
            turns = [(0, script, "speech")]

        turn_meta = [
            {
                "slot": slot,
                "bubble_type": b_type,
                "text": clean_dialogue_display_text(text),
                "raw_text": text,
            }
            for slot, text, b_type in turns
        ]
        turn_pause = 0.30

        try:
            # Single turn: make a direct synthesis call
            if len(turns) == 1:
                slot, single_text, _ = turns[0]
                audio_file = await self._synthesize_single_turn(
                    slot=slot,
                    line_text=single_text,
                    speaker_samples=speaker_samples,
                    speaker_transcripts=speaker_transcripts,
                    director_note=director_note,
                    session=session
                )
                ext = Path(audio_file).suffix or ".wav"
                target_filename = f"voice_drama3_{uuid.uuid4().hex[:12]}{ext}"
                target_path = settings.MEDIA_DIR / target_filename
                shutil.copy2(audio_file, str(target_path))
                if timings_out is not None:
                    dur = probe_audio_duration(str(target_path))
                    timings_out.clear()
                    timings_out.extend(build_normalized_turn_timings(turn_meta, [dur], dur, pause_duration=0.0))
                return str(target_path)

            # Multiple sequential turns: synthesize each turn individually for synced bubble timings
            logger.info(f"Sequential script detected with {len(turns)} turns. Synthesizing each turn separately...")
            turn_audio_paths = []
            raw_turn_durations = []
            for slot, text, _ in turns:
                turn_path = await self._synthesize_single_turn(
                    slot=slot,
                    line_text=text,
                    speaker_samples=speaker_samples,
                    speaker_transcripts=speaker_transcripts,
                    director_note=director_note,
                    session=session
                )
                turn_audio_paths.append(turn_path)
                raw_turn_durations.append(probe_audio_duration(turn_path))

            target_filename = f"voice_drama3_{uuid.uuid4().hex[:12]}.wav"
            final_target = settings.MEDIA_DIR / target_filename
            concatenate_audio_files(turn_audio_paths, str(final_target), pause_duration=turn_pause)
            if timings_out is not None:
                final_total = probe_audio_duration(str(final_target))
                timings_out.clear()
                timings_out.extend(
                    build_normalized_turn_timings(
                        turn_meta, raw_turn_durations, final_total, pause_duration=turn_pause
                    )
                )
            logger.info(f"Successfully assembled sequential scene audio: {final_target}")
            return str(final_target)

        except Exception as e:
            logger.warning(f"Falling back to mock TTS due to: {e}")
            return await self.mock_fallback.generate_speech(script=script, timings_out=timings_out)
