import os
import re
import subprocess
import json
import uuid
import logging
from pathlib import Path
from typing import Optional, List

from app.core.config import settings
from app.services.media_storage import MediaStorageService

logger = logging.getLogger("VideoEngine")

class VideoEngine:
    @classmethod
    def get_audio_duration(cls, audio_path: str) -> float:
        """Uses ffprobe to extract accurate duration of an audio file."""
        local_audio = MediaStorageService.ensure_local_file_sync(audio_path)
        if not local_audio or not os.path.exists(local_audio):
            return 2.5
            
        cmd = [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            local_audio
        ]
        try:
            result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
            val = float(result.stdout.strip())
            return max(1.0, val)
        except Exception as e:
            logger.warning(f"ffprobe failed for {audio_path}: {e}. Estimating 3.0s.")
            return 3.0

    @classmethod
    def adjust_audio_speed(cls, audio_path: str, speed: float = 1.0) -> str:
        """
        Adjusts vocal playback speed / tempo using FFmpeg's high-fidelity atempo filter.
        Preserves pitch and natural timbre while altering pace (e.g. 1.15 = 15% faster).
        """
        if not audio_path or abs(speed - 1.0) < 0.02:
            return audio_path
        local_audio = MediaStorageService.ensure_local_file_sync(audio_path)
        if not local_audio or not os.path.exists(local_audio):
            return audio_path
        
        speed = max(0.5, min(2.0, speed))
        src_p = Path(local_audio)
        out_filename = f"{src_p.stem}_speed_{speed:.2f}_{uuid.uuid4().hex[:6]}{src_p.suffix or '.mp3'}"
        out_path = str(settings.MEDIA_DIR / out_filename)

        cmd = [
            "ffmpeg", "-y",
            "-i", local_audio,
            "-filter:a", f"atempo={speed:.3f}",
            out_path
        ]
        try:
            subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            return out_path
        except Exception as e:
            logger.warning(f"Audio speed adjustment failed: {e}. Keeping original audio.")
            return audio_path

    @classmethod
    def format_ass_time(cls, seconds: float) -> str:
        """Formats floating-point seconds into ASS format (h:mm:ss.cc)."""
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = int(seconds % 60)
        cs = int(round((seconds - int(seconds)) * 100))
        if cs >= 100:
            cs = 99
        return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

    @classmethod
    def create_silent_audio(cls, duration: float = 3.0, output_path: Optional[str] = None) -> str:
        """Creates a clean silent MP3 audio track of the requested duration for dialogue-free visual scenes."""
        safe_dur = max(0.5, float(duration or 3.0))
        if not output_path:
            output_path = str(settings.MEDIA_DIR / f"silent_{uuid.uuid4().hex[:10]}.mp3")
        cmd = [
            "ffmpeg", "-y",
            "-f", "lavfi",
            "-i", "anullsrc=r=44100:cl=mono",
            "-t", f"{safe_dur:.3f}",
            "-c:a", "libmp3lame",
            "-b:a", "128k",
            output_path,
        ]
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        return output_path

    @classmethod
    def _build_ass_header(cls, play_res_x: int, play_res_y: int, base_font_size: int = 56) -> List[str]:
        return [
            "[Script Info]",
            "ScriptType: v4.00+",
            f"PlayResX: {play_res_x}",
            f"PlayResY: {play_res_y}",
            "WrapStyle: 2",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            f"Style: BubbleText,Nirmala UI,{base_font_size},&H00000000,&H000000FF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
            "Style: NarrationSub,Nirmala UI,54,&H00FFFFFF,&H000000FF,&H00000000,&H99000000,-1,0,0,0,100,100,0,0,1,4,2,2,72,72,180,1",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]

    @classmethod
    def _append_bubble_turn_ass_events(
        cls,
        ass_lines: List[str],
        b: dict,
        bubble_t_start: float,
        bubble_t_speak_end: float,
        bubble_t_window_end: float,
        base_font_size: int,
    ) -> None:
        b_font_size = int(b.get("text_font_size") or base_font_size)
        fs_tag = f"\\fs{b_font_size}"
        is_thought = (b.get("bubble_type") == "thought")
        italic_tag = "\\i1" if is_thought else ""

        line_positions = b.get("line_positions")
        if line_positions:
            word_steps = []
            for lp_idx, lp in enumerate(line_positions):
                words = str(lp.get("text", "")).split()
                for w_idx in range(len(words)):
                    word_steps.append((
                        lp_idx,
                        int(lp["x"]),
                        int(lp["y"]),
                        " ".join(words[:w_idx + 1]),
                        w_idx == len(words) - 1,
                    ))
            if not word_steps:
                return
            span = max(0.15, bubble_t_speak_end - bubble_t_start)
            step_dur = span / max(1, len(word_steps))
            for step_idx, (lp_idx, lx, ly, partial_text, is_last_in_line) in enumerate(word_steps):
                s_time = bubble_t_start + (step_idx * step_dur)
                if is_last_in_line:
                    e_time = max(s_time + 0.05, bubble_t_window_end)
                else:
                    e_time = bubble_t_start + ((step_idx + 1) * step_dur)
                s_str = cls.format_ass_time(s_time)
                e_str = cls.format_ass_time(e_time)
                ass_lines.append(
                    f"Dialogue: 0,{s_str},{e_str},BubbleText,,0,0,0,,{{\\an7\\pos({lx},{ly}){fs_tag}{italic_tag}}}{partial_text}"
                )
        else:
            wrapped = b.get("wrapped_lines", [])
            text_x = b.get("text_x", 100)
            text_y = b.get("text_y", 100)
            steps = []
            cumulative_lines = []
            for line in wrapped:
                words = line.split()
                for w_idx in range(len(words)):
                    prev_part = "\\N".join(cumulative_lines)
                    curr_part = " ".join(words[:w_idx + 1])
                    step_text = f"{prev_part}\\N{curr_part}" if prev_part else curr_part
                    steps.append(step_text)
                cumulative_lines.append(line)

            if not steps:
                return

            num_steps = len(steps)
            step_duration = max(0.15, bubble_t_speak_end - bubble_t_start) / max(1, num_steps)
            for step_idx, step_text in enumerate(steps):
                s_time = bubble_t_start + (step_idx * step_duration)
                if step_idx < num_steps - 1:
                    e_time = bubble_t_start + ((step_idx + 1) * step_duration)
                else:
                    e_time = max(s_time + 0.05, bubble_t_window_end)
                s_str = cls.format_ass_time(s_time)
                e_str = cls.format_ass_time(e_time)
                style_override = "{\\i1}" if is_thought else ""
                ass_lines.append(
                    f"Dialogue: 0,{s_str},{e_str},BubbleText,,0,0,0,,{{\\an7\\pos({text_x},{text_y})}}{style_override}{step_text}"
                )

    @classmethod
    def compute_sequential_turn_windows(
        cls,
        turn_layouts: List[dict],
        audio_turn_timings: Optional[List[dict]],
        vocal_duration: float,
        total_duration: float,
        vocal_offset: float = 0.0,
        narration_lines: Optional[List[str]] = None,
    ) -> List[dict]:
        """
        Matches visual character bubble turns (and optional narrator turns) against exact
        TTS audio timestamps (with word-weighted fallback for legacy scenes without saved timings).
        Returns ordered window descriptors:
          {kind: 'bubble'|'narration', turn_index, layout, narration_text, appear_sec, speak_start_sec, speak_end_sec, window_end_sec}
        """
        windows: List[dict] = []

        if audio_turn_timings:
            # Map recorded TTS turns sequentially to character bubble layouts & narration lines
            char_idx = 0
            narr_idx = 0
            raw_windows: List[dict] = []
            for idx, item in enumerate(audio_turn_timings):
                b_type = str(item.get("bubble_type") or "speech")
                slot = int(item.get("slot", 0))
                s_sec = max(0.0, vocal_offset + float(item.get("start_sec", 0.0)))
                e_sec = max(s_sec + 0.12, vocal_offset + float(item.get("end_sec", s_sec + 0.5)))
                if b_type == "narration" or slot == -1:
                    ntext = (
                        narration_lines[narr_idx]
                        if narration_lines and narr_idx < len(narration_lines)
                        else str(item.get("text", ""))
                    )
                    narr_idx += 1
                    if ntext.strip():
                        raw_windows.append({
                            "kind": "narration",
                            "turn_index": idx,
                            "layout": None,
                            "narration_text": ntext,
                            "appear_sec": s_sec,
                            "speak_end_sec": e_sec,
                        })
                else:
                    if char_idx < len(turn_layouts):
                        raw_windows.append({
                            "kind": "bubble",
                            "turn_index": idx,
                            "layout": turn_layouts[char_idx],
                            "narration_text": None,
                            "appear_sec": s_sec,
                            "speak_end_sec": e_sec,
                        })
                        char_idx += 1

            # Append any remaining character layouts proportionally only if script was edited after voice generation
            if raw_windows and char_idx < len(turn_layouts):
                raw_windows = []

            if raw_windows:
                for i, w in enumerate(raw_windows):
                    speak_start = w["appear_sec"] + 0.03
                    speak_end = max(speak_start + 0.15, w["speak_end_sec"] - 0.02)
                    if i + 1 < len(raw_windows):
                        next_appear = raw_windows[i + 1]["appear_sec"]
                        win_end = max(speak_end + 0.02, min(next_appear - 0.04, speak_end + 0.35))
                        if win_end >= next_appear:
                            win_end = max(speak_start + 0.10, next_appear - 0.04)
                    else:
                        win_end = max(speak_end + 0.08, total_duration)
                    windows.append({
                        **w,
                        "speak_start_sec": speak_start,
                        "speak_end_sec": speak_end,
                        "window_end_sec": win_end,
                    })
                return windows

        # Fallback: word-count weighted estimation across [vocal_offset + 0.08, vocal_offset + vocal_duration - 0.08]
        t_start = max(0.0, vocal_offset) + 0.08
        t_end = max(t_start + 0.30, max(0.0, vocal_offset) + vocal_duration - 0.08)
        items_desc: List[dict] = []
        if narration_lines:
            for nt in narration_lines:
                if nt.strip():
                    items_desc.append({"kind": "narration", "layout": None, "narration_text": nt, "weight": max(3, len(nt.strip()))})
        for lay in turn_layouts:
            txt = str(lay.get("text") or "")
            items_desc.append({"kind": "bubble", "layout": lay, "narration_text": None, "weight": max(3, len(txt.strip()))})

        if not items_desc:
            return []

        inter_gap = 0.25 if len(items_desc) > 1 else 0.0
        usable_span = max(0.25 * len(items_desc), (t_end - t_start) - inter_gap * max(0, len(items_desc) - 1))
        total_w = sum(d["weight"] for d in items_desc) or 1
        cursor = t_start
        for idx, d in enumerate(items_desc):
            dur = usable_span * (d["weight"] / total_w)
            appear = cursor
            speak_start = appear + 0.03
            speak_end = max(speak_start + 0.12, appear + dur - 0.02)
            win_end = (appear + dur + max(0.0, inter_gap - 0.04)) if idx + 1 < len(items_desc) else max(speak_end + 0.08, total_duration)
            cursor = appear + dur + inter_gap
            windows.append({
                "kind": d["kind"],
                "turn_index": idx,
                "layout": d["layout"],
                "narration_text": d["narration_text"],
                "appear_sec": appear,
                "speak_start_sec": speak_start,
                "speak_end_sec": speak_end,
                "window_end_sec": win_end,
            })
        return windows

    @classmethod
    def generate_sequential_transcription_ass(
        cls,
        turn_windows: List[dict],
        target_width: int = 1080,
        target_height: int = 1920,
        output_path: Optional[str] = None,
    ) -> str:
        """
        Generates progressive live word transcription subtitles (.ass) synced to each
        turn's [appear_sec, speak_end_sec, window_end_sec] window so text starts typing
        as the bubble appears and vanishes cleanly before the next turn begins.
        """
        if output_path:
            ass_path = Path(output_path)
            ass_path.parent.mkdir(parents=True, exist_ok=True)
        else:
            ass_path = settings.TEMP_DIR / f"seq_transcription_{uuid.uuid4().hex[:10]}.ass"

        base_font_size = 56
        play_res_x = target_width
        play_res_y = target_height
        first_bubble = next((w["layout"] for w in turn_windows if w.get("layout")), None)
        if first_bubble:
            base_font_size = int(first_bubble.get("text_font_size") or 56)
            play_res_x = int(first_bubble.get("canvas_width") or target_width)
            play_res_y = int(first_bubble.get("canvas_height") or target_height)

        ass_lines = cls._build_ass_header(play_res_x, play_res_y, base_font_size)

        from app.services.bubble_renderer import BubbleRenderer

        for w in turn_windows:
            if w["kind"] == "bubble" and w.get("layout"):
                cls._append_bubble_turn_ass_events(
                    ass_lines=ass_lines,
                    b=w["layout"],
                    bubble_t_start=w["speak_start_sec"],
                    bubble_t_speak_end=w["speak_end_sec"],
                    bubble_t_window_end=w["window_end_sec"],
                    base_font_size=base_font_size,
                )
            elif w["kind"] == "narration" and w.get("narration_text"):
                clean_n = BubbleRenderer.clean_speech_bubble_text(w["narration_text"])
                if not clean_n:
                    continue
                words = clean_n.split()
                chunks = (
                    [" ".join(words[i:i + 9]) for i in range(0, len(words), 9)]
                    if len(words) > 10
                    else [clean_n]
                )
                span = max(0.2, w["speak_end_sec"] - w["speak_start_sec"])
                total_chars = sum(max(1, len(c)) for c in chunks)
                cur_t = w["speak_start_sec"]
                for c_idx, chunk in enumerate(chunks):
                    dur = span * (max(1, len(chunk)) / total_chars)
                    e_t = w["window_end_sec"] if c_idx == len(chunks) - 1 else (cur_t + dur)
                    ass_lines.append(
                        f"Dialogue: 0,{cls.format_ass_time(cur_t)},{cls.format_ass_time(max(cur_t + 0.08, e_t))},NarrationSub,,0,0,0,,{chunk}"
                    )
                    cur_t += dur

        with open(ass_path, "w", encoding="utf-8") as f:
            f.write("\n".join(ass_lines))
        return str(ass_path)

    @classmethod
    def generate_live_transcription_ass(
        cls,
        layout_list: List[dict],
        vocal_duration: float,
        total_duration: float,
        target_width: int = 1080,
        target_height: int = 1920,
        output_path: Optional[str] = None,
        vocal_offset: float = 0.0,
    ) -> str:
        """
        Generates an Advanced SubStation Alpha (.ass) subtitle file where words appear progressively
        in sync with the vocal audio duration, matching the exact pre-wrapped Pillow layout metrics inside each bubble.
        """
        if output_path:
            ass_path = Path(output_path)
            ass_path.parent.mkdir(parents=True, exist_ok=True)
        else:
            ass_filename = f"transcription_{uuid.uuid4().hex[:10]}.ass"
            ass_path = settings.TEMP_DIR / ass_filename

        base_font_size = 56
        play_res_x = target_width
        play_res_y = target_height
        if layout_list:
            base_font_size = int(layout_list[0].get("text_font_size") or 56)
            play_res_x = int(layout_list[0].get("canvas_width") or target_width)
            play_res_y = int(layout_list[0].get("canvas_height") or target_height)

        ass_lines = cls._build_ass_header(play_res_x, play_res_y, base_font_size)

        num_bubbles = len(layout_list)
        if num_bubbles == 0:
            with open(ass_path, "w", encoding="utf-8") as f:
                f.write("\n".join(ass_lines))
            return str(ass_path)

        t_start = max(0.0, vocal_offset) + 0.12
        t_end = max(t_start + 0.3, max(0.0, vocal_offset) + vocal_duration - 0.12)
        total_speech_time = t_end - t_start
        time_per_bubble = total_speech_time / num_bubbles

        for b_idx, b in enumerate(layout_list):
            bubble_t_start = t_start + (b_idx * time_per_bubble)
            bubble_t_end = bubble_t_start + time_per_bubble
            cls._append_bubble_turn_ass_events(
                ass_lines=ass_lines,
                b=b,
                bubble_t_start=bubble_t_start,
                bubble_t_speak_end=bubble_t_end,
                bubble_t_window_end=total_duration,
                base_font_size=base_font_size,
            )

        with open(ass_path, "w", encoding="utf-8") as f:
            f.write("\n".join(ass_lines))

        return str(ass_path)

    @classmethod
    def generate_narration_subtitle_ass(
        cls,
        narration_lines: List[str],
        vocal_duration: float,
        total_duration: float,
        target_width: int = 1080,
        target_height: int = 1920,
        output_path: Optional[str] = None,
        vocal_offset: float = 0.0,
    ) -> str:
        """
        Generates bottom-centered cinematic subtitles (.ass) timed phrase-by-phrase in sync
        with the opening narrator voiceover so the portrait scene remains completely clear of bubbles.
        """
        from app.services.bubble_renderer import BubbleRenderer

        if output_path:
            ass_path = Path(output_path)
            ass_path.parent.mkdir(parents=True, exist_ok=True)
        else:
            ass_filename = f"narration_{uuid.uuid4().hex[:10]}.ass"
            ass_path = settings.TEMP_DIR / ass_filename

        full_text = " ".join(
            BubbleRenderer.clean_speech_bubble_text(line)
            for line in narration_lines
            if line and line.strip()
        ).strip()

        ass_lines = [
            "[Script Info]",
            "ScriptType: v4.00+",
            f"PlayResX: {target_width}",
            f"PlayResY: {target_height}",
            "WrapStyle: 1",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            "Style: NarrationSub,Nirmala UI,54,&H00FFFFFF,&H000000FF,&H00000000,&H99000000,-1,0,0,0,100,100,0,0,1,4,2,2,72,72,180,1",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]

        if not full_text:
            with open(ass_path, "w", encoding="utf-8") as f:
                f.write("\n".join(ass_lines))
            return str(ass_path)

        # Split into readable 6-11 word phrases on natural punctuation or word count
        raw_clauses = re.split(r"(?<=[.!?।,;])\s+", full_text)
        chunks: List[str] = []
        for clause in raw_clauses:
            words = clause.split()
            if not words:
                continue
            if len(words) <= 10:
                chunks.append(" ".join(words))
            else:
                for i in range(0, len(words), 9):
                    chunks.append(" ".join(words[i:i + 9]))

        if not chunks:
            chunks = [full_text]

        t_start = max(0.0, vocal_offset) + 0.08
        t_end = max(t_start + 0.4, max(0.0, vocal_offset) + vocal_duration - 0.05)
        span = t_end - t_start
        total_chars = sum(max(1, len(c)) for c in chunks)

        cur_t = t_start
        for idx, chunk in enumerate(chunks):
            weight = max(1, len(chunk)) / total_chars
            dur = span * weight
            s_time = cur_t
            e_time = total_duration if idx == len(chunks) - 1 else (cur_t + dur)
            cur_t += dur
            s_str = cls.format_ass_time(s_time)
            e_str = cls.format_ass_time(max(s_time + 0.1, e_time))
            ass_lines.append(f"Dialogue: 0,{s_str},{e_str},NarrationSub,,0,0,0,,{chunk}")

        with open(ass_path, "w", encoding="utf-8") as f:
            f.write("\n".join(ass_lines))

        return str(ass_path)

    @classmethod
    def build_scene_clip(
        cls,
        image_path: str,
        vocal_audio_path: str,
        sfx_audio_path: Optional[str] = None,
        output_path: Optional[str] = None,
        target_width: int = 1080,
        target_height: int = 1920,
        fps: int = 30,
        motion_style: str = "push_in",
        ass_subtitles_path: Optional[str] = None,
        sfx_position: str = "before",
        sfx_gap: float = 1.5,
        has_dialogue: bool = True,
        subtitle_after_zoom: bool = False,
        timed_overlays: Optional[List[dict]] = None,
    ) -> str:
        """
        Combines 9:16 image, vocal audio, and optional SFX audio into a 9:16 portrait MP4 clip.
        Keeps a clean gap (default 1.5s) between SFX and dialogue in either chronological order
        ('before': SFX -> gap -> dialogue, 'after': dialogue -> gap -> SFX).
        When timed_overlays is supplied, overlays each sequential bubble PNG across its
        exact [start, end] time window after camera motion, topped with live ASS transcription.
        """
        if not output_path:
            filename = f"clip_{uuid.uuid4().hex[:10]}.mp4"
            output_path = str(settings.MEDIA_DIR / filename)

        local_image = MediaStorageService.ensure_local_file_sync(image_path) or image_path
        local_vocal = MediaStorageService.ensure_local_file_sync(vocal_audio_path) or vocal_audio_path
        local_sfx = MediaStorageService.ensure_local_file_sync(sfx_audio_path) if sfx_audio_path else None

        vocal_dur = cls.get_audio_duration(local_vocal)
        has_sfx = bool(local_sfx and os.path.exists(local_sfx))
        sfx_dur = cls.get_audio_duration(local_sfx) if has_sfx else 0.0
        gap = max(0.0, float(sfx_gap or 0.0))

        if has_sfx and has_dialogue:
            clip_duration = vocal_dur + gap + sfx_dur + 0.5
        elif has_sfx and not has_dialogue:
            clip_duration = max(vocal_dur, sfx_dur) + 0.5
        else:
            clip_duration = vocal_dur + 0.5

        total_frames = max(1, int(clip_duration * fps))

        # High-res canvas scale (2x target resolution) for smooth sub-pixel zoompan.
        canvas_w = target_width * 2
        canvas_h = target_height * 2

        valid_overlays = [
            ov for ov in (timed_overlays or [])
            if ov.get("image_path") and os.path.exists(ov["image_path"])
        ]

        escaped_sub = ""
        if ass_subtitles_path and os.path.exists(ass_subtitles_path):
            escaped_sub = str(ass_subtitles_path).replace("\\", "/").replace(":", r"\:")

        def _base_motion_filter(with_sub_prefix: str = "", with_sub_suffix: str = "") -> str:
            if motion_style == "static":
                core = (
                    f"scale={target_width}:{target_height}:force_original_aspect_ratio=increase,"
                    f"crop={target_width}:{target_height}"
                )
            elif motion_style == "pull_out":
                zoom_expr = f"1.05-0.05*0.5*(1-cos(3.14159265*in/{total_frames}))"
                core = (
                    f"scale={canvas_w}:{canvas_h}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={canvas_w}:{canvas_h},"
                    f"zoompan=z='{zoom_expr}':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={target_width}x{target_height}:fps={fps}"
                )
            else:
                zoom_expr = f"1+0.05*0.5*(1-cos(3.14159265*in/{total_frames}))"
                core = (
                    f"scale={canvas_w}:{canvas_h}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={canvas_w}:{canvas_h},"
                    f"zoompan=z='{zoom_expr}':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={target_width}x{target_height}:fps={fps}"
                )
            parts = [p for p in (with_sub_prefix, core, with_sub_suffix) if p]
            return ",".join(parts)

        if valid_overlays:
            # Sequential turn overlays: apply camera motion first, overlay each turn PNG across its active window, then ASS subtitles
            video_filters = [f"[0:v]{_base_motion_filter()}[bg0]"]
            overlay_input_flags: List[str] = []
            ov_start_idx = 3 if has_sfx else 2
            cur_label = "bg0"
            for k, ov in enumerate(valid_overlays):
                inp_idx = ov_start_idx + k
                s_val = max(0.0, float(ov.get("start", 0.0)))
                e_val = max(s_val + 0.05, float(ov.get("end", clip_duration)))
                overlay_input_flags.extend(["-framerate", str(fps), "-loop", "1", "-i", ov["image_path"]])
                next_label = f"bg{k + 1}"
                video_filters.append(
                    f"[{cur_label}][{inp_idx}:v]overlay=0:0:shortest=1:enable='between(t,{s_val:.3f},{e_val:.3f})'[{next_label}]"
                )
                cur_label = next_label

            final_tail = f"subtitles='{escaped_sub}',format=yuv420p" if escaped_sub else "format=yuv420p"
            video_filters.append(f"[{cur_label}]{final_tail}[v]")
            video_filter_str = ";".join(video_filters)

            if has_sfx:
                if not has_dialogue:
                    audio_filter_str = "[1:a]volume=0.0[a1];[2:a]volume=0.85,apad[a2];[a1][a2]amix=inputs=2:duration=longest:normalize=0[a]"
                elif sfx_position == "after":
                    delay_ms = int(round((vocal_dur + gap) * 1000))
                    audio_filter_str = f"[1:a]volume=1.0[a1];[2:a]volume=0.80,adelay={delay_ms}:all=1[a2];[a1][a2]amix=inputs=2:duration=longest:normalize=0[a]"
                else:
                    delay_ms = int(round((sfx_dur + gap) * 1000))
                    audio_filter_str = f"[1:a]volume=1.0,adelay={delay_ms}:all=1[a1];[2:a]volume=0.80[a2];[a1][a2]amix=inputs=2:duration=longest:normalize=0[a]"
                cmd = [
                    "ffmpeg", "-y",
                    "-framerate", str(fps), "-loop", "1", "-i", local_image,
                    "-i", local_vocal,
                    "-i", local_sfx,
                    *overlay_input_flags,
                    "-filter_complex", f"{video_filter_str};{audio_filter_str}",
                    "-map", "[v]",
                    "-map", "[a]",
                    "-c:v", "libx264",
                    "-preset", "veryfast",
                    "-tune", "stillimage",
                    "-c:a", "aac",
                    "-b:a", "192k",
                    "-t", str(clip_duration),
                    output_path,
                ]
            else:
                cmd = [
                    "ffmpeg", "-y",
                    "-framerate", str(fps), "-loop", "1", "-i", local_image,
                    "-i", local_vocal,
                    *overlay_input_flags,
                    "-filter_complex", video_filter_str,
                    "-map", "[v]",
                    "-map", "1:a",
                    "-c:v", "libx264",
                    "-preset", "veryfast",
                    "-tune", "stillimage",
                    "-c:a", "aac",
                    "-b:a", "192k",
                    "-t", str(clip_duration),
                    output_path,
                ]

            logger.info(f"Rendering sequential multi-turn clip ({len(valid_overlays)} bubble turns, {clip_duration:.1f}s) -> {output_path}")
            subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            return output_path

        sub_prefix = f"subtitles='{escaped_sub}'" if (escaped_sub and not subtitle_after_zoom) else ""
        sub_suffix = f"subtitles='{escaped_sub}'" if (escaped_sub and subtitle_after_zoom) else ""
        vf_filter = f"{_base_motion_filter(sub_prefix, sub_suffix)},format=yuv420p"

        if has_sfx:
            if not has_dialogue:
                # Silent visual scene + standalone SFX
                filter_complex = (
                    f"[0:v]{vf_filter}[v];"
                    f"[1:a]volume=0.0[a1];"
                    f"[2:a]volume=0.85,apad[a2];"
                    f"[a1][a2]amix=inputs=2:duration=longest:normalize=0[a]"
                )
            elif sfx_position == "after":
                # Vocal dialogue first -> clean gap -> SFX
                delay_ms = int(round((vocal_dur + gap) * 1000))
                filter_complex = (
                    f"[0:v]{vf_filter}[v];"
                    f"[1:a]volume=1.0[a1];"
                    f"[2:a]volume=0.80,adelay={delay_ms}:all=1[a2];"
                    f"[a1][a2]amix=inputs=2:duration=longest:normalize=0[a]"
                )
            else:
                # Default "before": SFX first -> clean gap -> Vocal dialogue
                delay_ms = int(round((sfx_dur + gap) * 1000))
                filter_complex = (
                    f"[0:v]{vf_filter}[v];"
                    f"[1:a]volume=1.0,adelay={delay_ms}:all=1[a1];"
                    f"[2:a]volume=0.80[a2];"
                    f"[a1][a2]amix=inputs=2:duration=longest:normalize=0[a]"
                )
            cmd = [
                "ffmpeg", "-y",
                "-framerate", str(fps), "-loop", "1", "-i", local_image,
                "-i", local_vocal,
                "-i", local_sfx,
                "-filter_complex", filter_complex,
                "-map", "[v]",
                "-map", "[a]",
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-tune", "stillimage",
                "-c:a", "aac",
                "-b:a", "192k",
                "-t", str(clip_duration),
                output_path
            ]
        else:
            cmd = [
                "ffmpeg", "-y",
                "-framerate", str(fps), "-loop", "1", "-i", local_image,
                "-i", local_vocal,
                "-vf", vf_filter,
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-tune", "stillimage",
                "-c:a", "aac",
                "-b:a", "192k",
                "-t", str(clip_duration),
                output_path
            ]

        logger.info(f"Rendering scene clip ({clip_duration:.1f}s) -> {output_path}")
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        return output_path

    @classmethod
    def concatenate_episode(
        cls,
        clip_paths: List[str],
        cover_image_path: Optional[str] = None,
        episode_title: str = "",
        output_path: Optional[str] = None
    ) -> str:
        """
        Concatenates all approved 9:16 scene clips into a complete episode video.
        Optionally generates an intro cover slide.
        """
        if not output_path:
            filename = f"episode_{uuid.uuid4().hex[:10]}_final.mp4"
            output_path = str(settings.MEDIA_DIR / filename)

        all_clips: List[str] = []
        for c_path in clip_paths:
            local_clip = MediaStorageService.ensure_local_file_sync(c_path) or c_path
            all_clips.append(local_clip)

        local_cover = MediaStorageService.ensure_local_file_sync(cover_image_path) if cover_image_path else None

        # Generate cover title slide clip if cover image provided
        if local_cover and os.path.exists(local_cover):
            cover_clip_path = str(settings.TEMP_DIR / f"cover_{uuid.uuid4().hex[:8]}.mp4")
            # 2.5-second intro title card with silent audio
            cmd_cover = [
                "ffmpeg", "-y",
                "-loop", "1", "-i", local_cover,
                "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fade=t=out:st=2.0:d=0.5,format=yuv420p",
                "-c:v", "libx264", "-preset", "veryfast",
                "-c:a", "aac",
                "-t", "2.5",
                cover_clip_path
            ]
            try:
                subprocess.run(cmd_cover, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
                all_clips.insert(0, cover_clip_path)
            except Exception as e:
                logger.warning(f"Could not render cover intro slide: {e}")

        # Create concat demuxer text file
        concat_file_path = str(settings.TEMP_DIR / f"concat_{uuid.uuid4().hex[:8]}.txt")
        with open(concat_file_path, "w", encoding="utf-8") as f:
            for c_path in all_clips:
                # Escape path for ffmpeg concat
                clean_p = c_path.replace("\\", "/")
                f.write(f"file '{clean_p}'\n")

        # Concatenate using ffmpeg filter_complex for seamless audio/video syncing
        # Build filter complex to ensure identical framerate and timebases
        inputs = []
        filter_parts = []
        for i, c_path in enumerate(all_clips):
            inputs.extend(["-i", c_path])
            filter_parts.append(f"[{i}:v:0][{i}:a:0]")
        
        concat_filter = f"{''.join(filter_parts)}concat=n={len(all_clips)}:v=1:a=1[v][a]"
        
        cmd_concat = [
            "ffmpeg", "-y",
            *inputs,
            "-filter_complex", concat_filter,
            "-map", "[v]",
            "-map", "[a]",
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "20",
            "-c:a", "aac",
            "-b:a", "192k",
            output_path
        ]

        logger.info(f"Concatenating {len(all_clips)} scene clips into final episode: {output_path}")
        result = subprocess.run(cmd_concat, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode != 0:
            logger.error(f"FFmpeg concat failed: {result.stderr.decode('utf-8', errors='ignore')}")
            # Fallback to copy demuxer
            cmd_copy = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_file_path, "-c", "copy", output_path]
            subprocess.run(cmd_copy, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

        return output_path
