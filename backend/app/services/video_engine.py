import os
import re
import math
import subprocess
import threading
import json
import uuid
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional, List, Dict, Any

from app.core.audio_utils import probe_audio_duration
from app.core.config import settings
from app.services.media_storage import MediaStorageService

logger = logging.getLogger("VideoEngine")


class VideoEngine:
    _hw_accel_lock = threading.Lock()
    _hw_accel_cache: Optional[Dict[str, Any]] = None

    @classmethod
    def reset_hw_accel_cache(cls) -> None:
        with cls._hw_accel_lock:
            cls._hw_accel_cache = None

    @classmethod
    def _detect_nvenc_pipeline(cls) -> Dict[str, Any]:
        """Runs a fast 0.05s synthetic CUDA/NVENC probe once to verify GPU overlay + encode support."""
        with cls._hw_accel_lock:
            if cls._hw_accel_cache is not None:
                return dict(cls._hw_accel_cache)

            info: Dict[str, Any] = {
                "cuda_overlay_nvenc": False,
                "gpu_name": "",
            }
            probe_cmd = [
                "ffmpeg", "-v", "error",
                "-init_hw_device", "cuda=cu:0",
                "-filter_hw_device", "cu",
                "-f", "lavfi", "-i", "color=black:s=256x256:d=0.05",
                "-f", "lavfi", "-i", "color=white@0.5:s=256x256:d=0.05",
                "-filter_complex", "[0:v]format=yuv420p,hwupload_cuda[bg];[1:v]format=yuva420p,hwupload_cuda[ov];[bg][ov]overlay_cuda=0:0[v]",
                "-map", "[v]",
                "-c:v", "h264_nvenc", "-preset", "p4",
                "-f", "null", "-",
            ]
            try:
                proc = subprocess.run(probe_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=12)
                if proc.returncode == 0:
                    info["cuda_overlay_nvenc"] = True
                    try:
                        smi = subprocess.run(
                            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            text=True,
                            timeout=5,
                        )
                        if smi.returncode == 0 and smi.stdout.strip():
                            info["gpu_name"] = smi.stdout.strip().splitlines()[0].strip()
                    except Exception:
                        pass
            except Exception as e:
                logger.debug(f"NVENC hardware probe unavailable, using CPU fallback: {e}")

            cls._hw_accel_cache = dict(info)
            return info

    @classmethod
    def get_video_accel_info(cls) -> Dict[str, Any]:
        """Returns active Checkpoint 4/5 hardware acceleration status respecting settings.VIDEO_HWACCEL."""
        mode = (getattr(settings, "VIDEO_HWACCEL", "auto") or "auto").strip().lower()
        use_gpu = False
        gpu_name = ""
        if mode != "cpu":
            probe = cls._detect_nvenc_pipeline()
            use_gpu = bool(probe.get("cuda_overlay_nvenc"))
            gpu_name = str(probe.get("gpu_name") or "")

        concurrency = cls.get_recommended_batch_concurrency(use_gpu=use_gpu)
        return {
            "mode": mode,
            "backend": "nvenc" if use_gpu else "cpu",
            "encoder": "h264_nvenc" if use_gpu else "libx264",
            "gpu_name": gpu_name,
            "label": f"NVIDIA NVENC ({gpu_name})" if (use_gpu and gpu_name) else ("NVIDIA NVENC GPU" if use_gpu else "CPU libx264"),
            "recommended_concurrency": concurrency,
        }

    @classmethod
    def get_recommended_batch_concurrency(cls, use_gpu: Optional[bool] = None) -> int:
        configured = int(getattr(settings, "VIDEO_BATCH_CONCURRENCY", 0) or 0)
        if configured > 0:
            return configured
        if use_gpu is None:
            mode = (getattr(settings, "VIDEO_HWACCEL", "auto") or "auto").strip().lower()
            use_gpu = False if mode == "cpu" else bool(cls._detect_nvenc_pipeline().get("cuda_overlay_nvenc"))
        if use_gpu:
            return 3
        return min(2, max(1, os.cpu_count() or 1))

    @staticmethod
    def _ffmpeg_cuda_init_flags() -> List[str]:
        return ["-init_hw_device", "cuda=cu:0", "-filter_hw_device", "cu"]

    @staticmethod
    def _video_encode_flags(
        use_nvenc: bool,
        *,
        motion_style: str = "speaker_focus",
        cpu_preset: str = "veryfast",
        cpu_crf: Optional[int] = None,
    ) -> List[str]:
        if use_nvenc:
            return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "19", "-b:v", "0", "-pix_fmt", "yuv420p"]
        flags = ["-c:v", "libx264", "-preset", cpu_preset]
        if cpu_crf is not None:
            flags.extend(["-crf", str(cpu_crf)])
        elif motion_style == "static":
            flags.extend(["-tune", "stillimage"])
        flags.extend(["-pix_fmt", "yuv420p"])
        return flags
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
    def compute_sfx_audio_plan(
        cls,
        vocal_dur: float,
        sfx_dur: float,
        has_sfx: bool,
        has_dialogue: bool,
        sfx_timing: Optional[Dict[str, Any]] = None,
        sfx_position: str = "before",
        sfx_gap: float = 1.5,
        audio_turn_timings: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Computes unified timeline placement for Vocal Dialogue + SFX across all 4 modes:
        - 'before': SFX -> gap -> full dialogue
        - 'after': full dialogue -> gap -> SFX
        - 'between': dialogue turns 0..K -> gap -> SFX -> gap -> turns K+1..end (or overlapped if insert_pause=False)
        - 'at_time': custom timestamp offset_sec (overlapped under voice, or paused & inserted if insert_pause=True)
        Returns adjusted per-turn timings so speech bubbles, live ASS text, and speaker zoom stay in exact sync.
        """
        sorted_turns = [
            dict(t)
            for t in sorted(
                [item for item in (audio_turn_timings or []) if isinstance(item, dict)],
                key=lambda item: float(item.get("start_sec", 0.0)),
            )
        ]

        if not has_sfx:
            return {
                "has_sfx": False,
                "mode": "none",
                "insert_pause": False,
                "split_sec": None,
                "sfx_start_sec": 0.0,
                "sfx_end_sec": 0.0,
                "vocal_offset_pre": 0.0,
                "post_start_sec": None,
                "post_shift_sec": 0.0,
                "gap_sec": 0.0,
                "volume": 0.85,
                "total_audio_dur": float(vocal_dur),
                "shifted_turn_timings": sorted_turns if audio_turn_timings is not None else None,
            }

        cfg = dict(sfx_timing) if isinstance(sfx_timing, dict) else {}
        raw_mode = str(cfg.get("mode") or sfx_position or "before").strip().lower()
        mode_aliases = {
            "before": "before",
            "before_dialogue": "before",
            "after": "after",
            "after_dialogue": "after",
            "between": "between",
            "after_turn": "between",
            "in_between": "between",
            "at_time": "at_time",
            "custom": "at_time",
            "overlay": "at_time",
        }
        mode = mode_aliases.get(raw_mode, "before")

        default_gap = 1.0 if mode == "between" else float(sfx_gap if sfx_gap is not None else 1.5)
        try:
            gap_sec = max(0.0, min(5.0, float(cfg["gap_sec"]))) if cfg.get("gap_sec") is not None else max(0.0, default_gap)
        except (TypeError, ValueError):
            gap_sec = max(0.0, default_gap)

        try:
            sfx_vol = max(0.05, min(2.0, float(cfg.get("volume", 0.85))))
        except (TypeError, ValueError):
            sfx_vol = 0.85

        default_insert = mode != "at_time"
        insert_pause = bool(cfg.get("insert_pause")) if "insert_pause" in cfg else default_insert

        if not has_dialogue:
            return {
                "has_sfx": True,
                "mode": "before",
                "insert_pause": True,
                "split_sec": None,
                "sfx_start_sec": 0.0,
                "sfx_end_sec": float(sfx_dur),
                "vocal_offset_pre": 0.0,
                "post_start_sec": None,
                "post_shift_sec": 0.0,
                "gap_sec": gap_sec,
                "volume": sfx_vol,
                "total_audio_dur": float(max(vocal_dur, sfx_dur)),
                "shifted_turn_timings": sorted_turns if audio_turn_timings is not None else None,
            }

        def _shift_word_timings(
            word_list: Optional[List[dict]],
            shift_sec: float,
            split_at: Optional[float] = None,
        ) -> Optional[List[dict]]:
            if not word_list:
                return None
            out_w: List[dict] = []
            for wt in word_list:
                ws = float(wt.get("start_sec", 0.0))
                we = float(wt.get("end_sec", ws))
                if split_at is None or ws >= split_at - 0.03:
                    ws += shift_sec
                    we += shift_sec
                elif we > split_at + 0.03:
                    we += shift_sec
                out_w.append({
                    **wt,
                    "start_sec": round(ws, 3),
                    "end_sec": round(max(ws, we), 3),
                })
            return out_w

        def _make_before_plan() -> Dict[str, Any]:
            pre_shift = float(sfx_dur) + gap_sec
            shifted = [
                {
                    **t,
                    "start_sec": round(float(t.get("start_sec", 0.0)) + pre_shift, 3),
                    "end_sec": round(float(t.get("end_sec", 0.0)) + pre_shift, 3),
                    **(
                        {"word_timings": _shift_word_timings(t.get("word_timings"), pre_shift)}
                        if t.get("word_timings")
                        else {}
                    ),
                }
                for t in sorted_turns
            ]
            return {
                "has_sfx": True,
                "mode": "before",
                "insert_pause": True,
                "split_sec": None,
                "sfx_start_sec": 0.0,
                "sfx_end_sec": round(float(sfx_dur), 4),
                "vocal_offset_pre": round(pre_shift, 4),
                "post_start_sec": None,
                "post_shift_sec": round(pre_shift, 4),
                "gap_sec": round(gap_sec, 4),
                "volume": round(sfx_vol, 3),
                "total_audio_dur": round(float(vocal_dur) + pre_shift, 4),
                "shifted_turn_timings": shifted if audio_turn_timings is not None else None,
            }

        def _make_after_plan() -> Dict[str, Any]:
            sfx_s = round(float(vocal_dur) + gap_sec, 4)
            return {
                "has_sfx": True,
                "mode": "after",
                "insert_pause": True,
                "split_sec": None,
                "sfx_start_sec": sfx_s,
                "sfx_end_sec": round(sfx_s + float(sfx_dur), 4),
                "vocal_offset_pre": 0.0,
                "post_start_sec": None,
                "post_shift_sec": 0.0,
                "gap_sec": round(gap_sec, 4),
                "volume": round(sfx_vol, 3),
                "total_audio_dur": round(sfx_s + float(sfx_dur), 4),
                "shifted_turn_timings": sorted_turns if audio_turn_timings is not None else None,
            }

        def _make_split_plan(eff_mode: str, cut_point: float, forced_after_turn: Optional[int] = None) -> Dict[str, Any]:
            if cut_point <= 0.04:
                return _make_before_plan()
            if cut_point >= vocal_dur - 0.04:
                return _make_after_plan()

            split_s = round(float(cut_point), 4)
            sfx_s = round(split_s + gap_sec, 4)
            sfx_e = round(sfx_s + float(sfx_dur), 4)
            post_start = round(sfx_e + gap_sec, 4)
            post_shift = round(post_start - split_s, 4)
            total_dur = round(max(float(vocal_dur) + post_shift, sfx_e), 4)

            shifted: List[Dict[str, Any]] = []
            for idx, t in enumerate(sorted_turns):
                orig_s = float(t.get("start_sec", 0.0))
                orig_e = float(t.get("end_sec", orig_s))
                w_list = t.get("word_timings")
                shifted_words = None
                if forced_after_turn is not None:
                    if idx > forced_after_turn:
                        new_s = round(orig_s + post_shift, 3)
                        new_e = round(orig_e + post_shift, 3)
                        shifted_words = _shift_word_timings(w_list, post_shift)
                    else:
                        new_s = round(orig_s, 3)
                        new_e = round(orig_e, 3)
                        shifted_words = list(w_list) if w_list else None
                else:
                    if orig_s >= split_s - 0.03:
                        new_s = round(orig_s + post_shift, 3)
                        new_e = round(orig_e + post_shift, 3)
                        shifted_words = _shift_word_timings(w_list, post_shift)
                    elif orig_e > split_s + 0.03:
                        new_s = round(orig_s, 3)
                        new_e = round(orig_e + post_shift, 3)
                        shifted_words = _shift_word_timings(w_list, post_shift, split_at=split_s)
                    else:
                        new_s = round(orig_s, 3)
                        new_e = round(orig_e, 3)
                        shifted_words = list(w_list) if w_list else None
                entry = {**t, "start_sec": new_s, "end_sec": new_e}
                if shifted_words is not None:
                    entry["word_timings"] = shifted_words
                shifted.append(entry)

            return {
                "has_sfx": True,
                "mode": eff_mode,
                "insert_pause": True,
                "split_sec": split_s,
                "sfx_start_sec": sfx_s,
                "sfx_end_sec": sfx_e,
                "vocal_offset_pre": 0.0,
                "post_start_sec": post_start,
                "post_shift_sec": post_shift,
                "gap_sec": round(gap_sec, 4),
                "volume": round(sfx_vol, 3),
                "total_audio_dur": total_dur,
                "shifted_turn_timings": shifted if audio_turn_timings is not None else None,
            }

        if mode == "after":
            return _make_after_plan()

        if mode == "between":
            if len(sorted_turns) < 2:
                return _make_after_plan() if len(sorted_turns) == 1 else _make_before_plan()
            try:
                req_idx = int(cfg.get("after_turn_index", 0) or 0)
            except (TypeError, ValueError):
                req_idx = 0
            if req_idx >= len(sorted_turns) - 1:
                return _make_after_plan()
            cut_idx = max(0, min(len(sorted_turns) - 2, req_idx))
            t_prev_end = float(sorted_turns[cut_idx].get("end_sec", 0.0))
            t_next_start = float(sorted_turns[cut_idx + 1].get("start_sec", t_prev_end))
            cut_point = max(0.0, min(float(vocal_dur), (t_prev_end + t_next_start) / 2.0))
            if insert_pause:
                return _make_split_plan("between", cut_point, forced_after_turn=cut_idx)
            sfx_s = round(cut_point, 4)
            sfx_e = round(sfx_s + float(sfx_dur), 4)
            return {
                "has_sfx": True,
                "mode": "between",
                "insert_pause": False,
                "split_sec": None,
                "sfx_start_sec": sfx_s,
                "sfx_end_sec": sfx_e,
                "vocal_offset_pre": 0.0,
                "post_start_sec": None,
                "post_shift_sec": 0.0,
                "gap_sec": 0.0,
                "volume": round(sfx_vol, 3),
                "total_audio_dur": round(max(float(vocal_dur), sfx_e), 4),
                "shifted_turn_timings": sorted_turns if audio_turn_timings is not None else None,
            }

        if mode == "at_time":
            try:
                offset_sec = max(0.0, float(cfg.get("offset_sec", 0.0) or 0.0))
            except (TypeError, ValueError):
                offset_sec = 0.0
            if insert_pause:
                return _make_split_plan("at_time", max(0.0, min(float(vocal_dur), offset_sec)))
            sfx_s = round(min(offset_sec, float(vocal_dur) + 30.0), 4)
            sfx_e = round(sfx_s + float(sfx_dur), 4)
            return {
                "has_sfx": True,
                "mode": "at_time",
                "insert_pause": False,
                "split_sec": None,
                "sfx_start_sec": sfx_s,
                "sfx_end_sec": sfx_e,
                "vocal_offset_pre": 0.0,
                "post_start_sec": None,
                "post_shift_sec": 0.0,
                "gap_sec": 0.0,
                "volume": round(sfx_vol, 3),
                "total_audio_dur": round(max(float(vocal_dur), sfx_e), 4),
                "shifted_turn_timings": sorted_turns if audio_turn_timings is not None else None,
            }

        return _make_before_plan()

    @staticmethod
    def _build_mixed_audio_filtergraph(
        vocal_dur: float,
        has_sfx: bool,
        has_dialogue: bool,
        plan: Dict[str, Any],
    ) -> Optional[str]:
        """Builds an FFmpeg filtergraph segment producing stereo 44.1kHz output label [a]."""
        if not has_sfx:
            return None

        audio_fmt = "aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo"
        sfx_vol = float(plan.get("volume", 0.85))
        if not has_dialogue:
            return (
                f"[1:a]{audio_fmt},volume=0.0[a1];"
                f"[2:a]{audio_fmt},volume={sfx_vol:.2f},apad[a2];"
                f"[a1][a2]amix=inputs=2:duration=longest:normalize=0[a]"
            )

        split_sec = plan.get("split_sec")
        if split_sec is not None and 0.04 < float(split_sec) < max(0.05, float(vocal_dur) - 0.04):
            sp = float(split_sec)
            fade_out = min(0.015, sp * 0.25)
            fade_in = min(0.015, max(0.0, (float(vocal_dur) - sp) * 0.25))
            fade_out_f = f",afade=t=out:st={max(0.0, sp - fade_out):.4f}:d={fade_out:.4f}" if fade_out >= 0.002 else ""
            fade_in_f = f",afade=t=in:st=0:d={fade_in:.4f}" if fade_in >= 0.002 else ""
            post_ms = max(0, int(round(float(plan["post_start_sec"]) * 1000)))
            sfx_ms = max(0, int(round(float(plan["sfx_start_sec"]) * 1000)))
            sfx_delay_f = f",adelay={sfx_ms}:all=1" if sfx_ms > 0 else ""
            return (
                f"[1:a]{audio_fmt},asplit=2[vpre_raw][vpost_raw];"
                f"[vpre_raw]atrim=start=0:end={sp:.4f},asetpts=PTS-STARTPTS{fade_out_f}[vpre];"
                f"[vpost_raw]atrim=start={sp:.4f},asetpts=PTS-STARTPTS{fade_in_f},adelay={post_ms}:all=1[vpost];"
                f"[2:a]{audio_fmt},volume={sfx_vol:.2f}{sfx_delay_f}[sfxa];"
                f"[vpre][vpost][sfxa]amix=inputs=3:duration=longest:normalize=0[a]"
            )

        voc_ms = max(0, int(round(float(plan.get("vocal_offset_pre", 0.0)) * 1000)))
        sfx_ms = max(0, int(round(float(plan.get("sfx_start_sec", 0.0)) * 1000)))
        voc_delay_f = f",adelay={voc_ms}:all=1" if voc_ms > 0 else ""
        sfx_delay_f = f",adelay={sfx_ms}:all=1" if sfx_ms > 0 else ""
        return (
            f"[1:a]{audio_fmt},volume=1.0{voc_delay_f}[a1];"
            f"[2:a]{audio_fmt},volume={sfx_vol:.2f}{sfx_delay_f}[a2];"
            f"[a1][a2]amix=inputs=2:duration=longest:normalize=0[a]"
        )

    @classmethod
    def estimate_turn_timings_from_dialogue(
        cls,
        dialogue: str,
        characters: List[Any],
        vocal_duration: float,
        vocal_audio_path: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Derives turn timing estimates (snapped to real speech onset/pauses when audio is given)."""
        from app.core.audio_utils import estimate_turn_acoustic_profile, estimate_turn_timings_from_single_audio
        from app.core.dialogue_processor import (
            enforce_per_character_bubble_limits,
            normalize_dialogue_slots,
            parse_sequential_dialogue_turns,
        )

        if not dialogue or not dialogue.strip():
            return []
        norm = normalize_dialogue_slots(dialogue, characters) if characters else dialogue
        norm = enforce_per_character_bubble_limits(norm)
        parsed = parse_sequential_dialogue_turns(norm, characters=characters, include_narration=True)
        if not parsed:
            return []

        if vocal_audio_path and os.path.exists(vocal_audio_path):
            turn_meta = [
                {
                    "slot": int(item.get("slot", 0)),
                    "bubble_type": str(item.get("bubble_type") or "speech"),
                    "text": str(item.get("clean_text") or ""),
                    "raw_text": str(item.get("tts_text") or item.get("raw_line") or item.get("clean_text") or ""),
                }
                for item in parsed
            ]
            return estimate_turn_timings_from_single_audio(turn_meta, vocal_audio_path, float(vocal_duration))

        n = len(parsed)
        inter_gap = 0.25 if n > 1 else 0.0
        usable = max(0.25 * n, float(vocal_duration) - inter_gap * max(0, n - 1))
        weights = [
            estimate_turn_acoustic_profile(
                str(item.get("tts_text") or item.get("raw_line") or ""),
                str(item.get("clean_text") or ""),
            )["weight"]
            for item in parsed
        ]
        total_w = sum(weights) or 1.0
        cursor = 0.0
        timings: List[Dict[str, Any]] = []
        for idx, (item, w) in enumerate(zip(parsed, weights)):
            dur = usable * (w / total_w)
            timings.append({
                "turn_index": idx,
                "slot": int(item.get("slot", 0)),
                "bubble_type": str(item.get("bubble_type") or "speech"),
                "text": str(item.get("clean_text") or ""),
                "raw_text": str(item.get("tts_text") or item.get("raw_line") or ""),
                "start_sec": round(cursor, 3),
                "end_sec": round(cursor + dur, 3),
                "duration_sec": round(dur, 3),
            })
            cursor += dur + inter_gap
        return timings

    @classmethod
    def render_sfx_preview_mix(
        cls,
        vocal_audio_path: Optional[str],
        sfx_audio_path: Optional[str],
        output_path: str,
        sfx_timing: Optional[Dict[str, Any]] = None,
        audio_turn_timings: Optional[List[Dict[str, Any]]] = None,
        has_dialogue: bool = True,
    ) -> str:
        """Fast audio-only FFmpeg mix for Checkpoint 3 SFX placement auditioning."""
        local_vocal = MediaStorageService.ensure_local_file_sync(vocal_audio_path) if vocal_audio_path else None
        local_sfx = MediaStorageService.ensure_local_file_sync(sfx_audio_path) if sfx_audio_path else None
        has_sfx = bool(local_sfx and os.path.exists(local_sfx))
        has_voc = bool(local_vocal and os.path.exists(local_vocal))

        if not has_voc and not has_sfx:
            raise FileNotFoundError("At least one vocal or SFX audio track is required for preview mix")

        vocal_dur = probe_audio_duration(local_vocal) if has_voc else 0.0
        sfx_dur = probe_audio_duration(local_sfx) if has_sfx else 0.0

        if has_voc and not has_sfx:
            cmd = [
                "ffmpeg", "-y", "-i", local_vocal,
                "-c:a", "libmp3lame", "-b:a", "160k", output_path,
            ]
            subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            return output_path

        if not has_voc and has_sfx:
            cmd = [
                "ffmpeg", "-y", "-i", local_sfx,
                "-c:a", "libmp3lame", "-b:a", "160k", output_path,
            ]
            subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            return output_path

        plan = cls.compute_sfx_audio_plan(
            vocal_dur=vocal_dur,
            sfx_dur=sfx_dur,
            has_sfx=True,
            has_dialogue=has_dialogue,
            sfx_timing=sfx_timing,
            audio_turn_timings=audio_turn_timings,
        )
        # Keep the same stream index convention ([1:a]=vocal, [2:a]=sfx) by supplying a silent [0:a] null source or mapping 0/1:
        filter_str = cls._build_mixed_audio_filtergraph(vocal_dur, True, has_dialogue, plan)
        assert filter_str is not None
        # Shift [1:a]/[2:a] -> [0:a]/[1:a] for the 2-input audio command cleanly
        mix_filter = (
            filter_str
            .replace("[1:a]", "[0:a]")
            .replace("[2:a]", "[1:a]")
        )
        cmd = [
            "ffmpeg", "-y",
            "-i", local_vocal,
            "-i", local_sfx,
            "-filter_complex", mix_filter,
            "-map", "[a]",
            "-t", f"{max(0.5, float(plan['total_audio_dur']) + 0.1):.3f}",
            "-c:a", "libmp3lame",
            "-b:a", "160k",
            output_path,
        ]
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        return output_path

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
                shifted_words = [
                    {
                        "index": int(wt.get("index", wi)),
                        "text": str(wt.get("text") or ""),
                        "start_sec": round(max(0.0, vocal_offset + float(wt.get("start_sec", 0.0))), 3),
                        "end_sec": round(max(0.0, vocal_offset + float(wt.get("end_sec", 0.0))), 3),
                    }
                    for wi, wt in enumerate(item.get("word_timings") or [])
                    if isinstance(wt, dict)
                ]
                common_fields = {
                    "turn_index": idx,
                    "raw_text": str(item.get("raw_text") or ""),
                    "lead_expr_sec": float(item.get("lead_expr_sec") or 0.0),
                    "tail_expr_sec": float(item.get("tail_expr_sec") or 0.0),
                    "timing_source": str(item.get("timing_source") or ""),
                    "word_timings": shifted_words,
                    "appear_sec": s_sec,
                    "speak_end_sec": e_sec,
                }
                if b_type == "narration" or slot == -1:
                    ntext = (
                        narration_lines[narr_idx]
                        if narration_lines and narr_idx < len(narration_lines)
                        else str(item.get("text", ""))
                    )
                    narr_idx += 1
                    if ntext.strip():
                        raw_windows.append({
                            **common_fields,
                            "kind": "narration",
                            "layout": None,
                            "narration_text": ntext,
                        })
                else:
                    if char_idx < len(turn_layouts):
                        raw_windows.append({
                            **common_fields,
                            "kind": "bubble",
                            "layout": turn_layouts[char_idx],
                            "narration_text": None,
                        })
                        char_idx += 1

            # Append any remaining character layouts proportionally only if script was edited after voice generation
            if raw_windows and char_idx < len(turn_layouts):
                raw_windows = []

            if raw_windows:
                prev_end = 0.0
                for i, w in enumerate(raw_windows):
                    voice_start = max(prev_end, float(w["appear_sec"]))
                    voice_end = max(voice_start + 0.14, float(w["speak_end_sec"]))
                    turn_words = w.get("word_timings") or []
                    if w.get("timing_source") == "openrouter_words" and turn_words:
                        speak_start = max(voice_start, min(voice_end - 0.06, float(turn_words[0]["start_sec"])))
                        speak_end = max(speak_start + 0.10, min(voice_end, float(turn_words[-1]["end_sec"])))
                    else:
                        turn_span = voice_end - voice_start
                        lead_s = min(max(0.0, float(w.get("lead_expr_sec") or 0.0)), max(0.0, turn_span * 0.40))
                        tail_s = min(max(0.0, float(w.get("tail_expr_sec") or 0.0)), max(0.0, (turn_span - lead_s) * 0.35))
                        speak_start = voice_start + lead_s
                        speak_end = max(speak_start + 0.12, voice_end - tail_s - 0.02)

                    appear_sec = max(prev_end, voice_start - 0.05)
                    if i + 1 < len(raw_windows):
                        next_voice = float(raw_windows[i + 1]["appear_sec"])
                        win_end = max(voice_end + 0.02, min(next_voice - 0.04, voice_end + 0.35))
                        if win_end >= next_voice - 0.02:
                            win_end = max(speak_start + 0.10, next_voice - 0.04)
                    else:
                        win_end = max(voice_end + 0.08, total_duration)
                    prev_end = win_end
                    windows.append({
                        **w,
                        "appear_sec": appear_sec,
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

    @staticmethod
    def _build_speaker_focus_zoompan_expr(
        zoom_turns: List[dict],
        fps: int,
        total_frames: int,
        zoom_delta: float = 0.24,
    ) -> Optional[tuple[str, str, str]]:
        """
        Builds flat FFmpeg zoompan expressions that smoothly zoom in (1.0 -> 1.0 + zoom_delta)
        toward each active speaker while their dialogue bubble writes, then instantly reset to 1.0
        when their turn finishes.
        """
        intervals = []
        sorted_turns = sorted(
            [t for t in zoom_turns if t],
            key=lambda item: float(item.get("start", 0.0)),
        )
        for idx, t in enumerate(sorted_turns):
            s_sec = max(0.0, float(t.get("start", 0.0)))
            speak_end = float(t.get("speak_end") or t.get("end") or (s_sec + 0.5))
            win_end = float(t.get("end") or speak_end)
            zoom_end_sec = max(s_sec + 0.10, min(win_end, speak_end + 0.06))

            f0 = max(0, int(round(s_sec * fps)))
            f1 = min(total_frames - 1, max(f0 + 1, int(round(zoom_end_sec * fps))))

            if idx + 1 < len(sorted_turns):
                next_f0 = max(0, int(round(float(sorted_turns[idx + 1].get("start", 0.0)) * fps)))
                # Keep at least 1 full frame at z=1.00 between turns for an instant zoom-out reset
                f1 = min(f1, next_f0 - 2)

            if f1 - f0 < 2:
                continue

            fx = max(0.10, min(0.90, float(t.get("focus_x", 0.5))))
            fy = max(0.15, min(0.85, float(t.get("focus_y", 0.42))))
            intervals.append((f0, f1, fx, fy))

        if not intervals:
            return None

        z_terms = [
            f"between(in,{f0},{f1})*{zoom_delta:.3f}*(in-{f0})/{f1 - f0}"
            for f0, f1, _, _ in intervals
        ]
        fx_terms = [
            f"between(in,{f0},{f1})*({fx - 0.5:+.4f})"
            for f0, f1, fx, _ in intervals
        ]
        fy_terms = [
            f"between(in,{f0},{f1})*({fy - 0.5:+.4f})"
            for f0, f1, _, fy in intervals
        ]

        z_expr = "1+" + "+".join(z_terms)
        fx_expr = "0.5+" + "+".join(fx_terms)
        fy_expr = "0.5+" + "+".join(fy_terms)
        x_expr = f"max(0,min(iw-iw/zoom,(iw*({fx_expr}))-(iw/zoom/2)))"
        y_expr = f"max(0,min(ih-ih/zoom,(ih*({fy_expr}))-(ih/zoom/2)))"
        return z_expr, x_expr, y_expr

    @classmethod
    def build_progressive_overlay_timeline(
        cls,
        turn_windows: List[dict],
        clip_duration: float,
        target_width: int = 1080,
        target_height: int = 1920,
        animate_dialogue: bool = True,
        output_dir: Optional[str] = None,
        overlay_region_out: Optional[Dict[str, int]] = None,
    ) -> tuple[str, List[str]]:
        """
        Builds a single FFmpeg ffconcat manifest of HarfBuzz-shaped transparent RGBA PNG overlays
        covering [0, clip_duration] cleanly for both sequential bubble turns (live word-by-word
        or static) and bottom narration subtitles, completely avoiding libass Indic shaping bugs.
        When overlay_region_out is provided, crops overlays tightly to their union bounding box
        and saves PNGs with compress_level=0 across a thread pool for fast GPU/CPU compositing.
        Returns (manifest_path, temp_files_for_cleanup).
        """
        from PIL import Image, ImageDraw
        from app.core.text_shaper import ShapedTextRenderer
        from app.services.bubble_renderer import BubbleRenderer

        out_dir = Path(output_dir) if output_dir else settings.TEMP_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        uid = uuid.uuid4().hex[:10]
        cleanup_files: List[str] = []
        pending_saves: List[tuple[str, Any]] = []
        bbox_bounds: Optional[List[int]] = None

        def _include_bbox(box: Optional[tuple[int, int, int, int]]) -> None:
            nonlocal bbox_bounds
            if not box:
                return
            x0, y0, x1, y1 = box
            if x1 <= x0 or y1 <= y0:
                return
            if bbox_bounds is None:
                bbox_bounds = [x0, y0, x1, y1]
            else:
                bbox_bounds[0] = min(bbox_bounds[0], x0)
                bbox_bounds[1] = min(bbox_bounds[1], y0)
                bbox_bounds[2] = max(bbox_bounds[2], x1)
                bbox_bounds[3] = max(bbox_bounds[3], y1)

        blank_path = str(out_dir / f"ov_blank_{uid}.png")
        cleanup_files.append(blank_path)

        segments: List[tuple[float, float, str]] = []
        scale = target_width / 1080.0

        def _render_narration_pill_png(text_chunk: str, step_tag: str) -> str:
            sub_img = Image.new("RGBA", (target_width, target_height), (0, 0, 0, 0))
            sub_font_size = max(22, int(round(48 * scale)))
            max_line_w = int(target_width * 0.84)
            words = text_chunk.split()
            wrapped: List[str] = []
            cur_words: List[str] = []
            for word in words:
                cand = " ".join(cur_words + [word])
                w_px, _ = ShapedTextRenderer.measure_text(cand, sub_font_size, bold=True)
                if w_px <= max_line_w:
                    cur_words.append(word)
                else:
                    if cur_words:
                        wrapped.append(" ".join(cur_words))
                        cur_words = [word]
                    else:
                        wrapped.append(word)
            if cur_words:
                wrapped.append(" ".join(cur_words))
            if not wrapped:
                return blank_path

            _, _, metric_h = ShapedTextRenderer.get_line_metrics(sub_font_size, bold=True)
            line_spacing = max(4, int(round(8 * scale)))
            line_dims = [ShapedTextRenderer.measure_text(ln, sub_font_size, bold=True) for ln in wrapped]
            max_w = max(w for w, _ in line_dims)
            line_hs = [max(metric_h, h) for _, h in line_dims]
            text_block_h = sum(line_hs) + line_spacing * max(0, len(wrapped) - 1)

            pad_x = max(16, int(round(28 * scale)))
            pad_y = max(10, int(round(16 * scale)))
            box_w = min(int(target_width * 0.92), max_w + pad_x * 2)
            box_h = text_block_h + pad_y * 2
            box_x = (target_width - box_w) // 2
            bottom_margin = int(round(target_height * 0.08))
            box_y = max(20, target_height - bottom_margin - box_h)

            d = ImageDraw.Draw(sub_img)
            d.rounded_rectangle(
                [box_x, box_y, box_x + box_w, box_y + box_h],
                radius=max(10, int(round(20 * scale))),
                fill=(10, 14, 24, 195),
                outline=(255, 255, 255, 45),
                width=max(1, int(round(2 * scale))),
            )

            cur_y = box_y + pad_y
            for idx_ln, ln in enumerate(wrapped):
                lw = line_dims[idx_ln][0]
                lx = (target_width - lw) // 2
                ShapedTextRenderer.draw_text(
                    sub_img,
                    (lx, cur_y),
                    ln,
                    font_size=sub_font_size,
                    color=(255, 255, 255, 255),
                    bold=True,
                )
                cur_y += line_hs[idx_ln] + line_spacing

            out_p = str(out_dir / f"ov_narr_{uid}_{step_tag}.png")
            _include_bbox((box_x, box_y, box_x + box_w, box_y + box_h))
            pending_saves.append((out_p, sub_img))
            cleanup_files.append(out_p)
            return out_p

        for w_idx, w in enumerate(turn_windows or []):
            appear_sec = max(0.0, float(w.get("appear_sec", 0.0)))
            speak_start = max(appear_sec, float(w.get("speak_start_sec", appear_sec)))
            speak_end = max(speak_start + 0.12, float(w.get("speak_end_sec", speak_start + 0.5)))
            win_end = max(speak_end, float(w.get("window_end_sec", speak_end)))
            kind = w.get("kind")

            if kind == "narration" and w.get("narration_text"):
                clean_n = BubbleRenderer.clean_speech_bubble_text(str(w["narration_text"]))
                if not clean_n:
                    continue
                raw_clauses = re.split(r"(?<=[.!?।,;])\s+", clean_n)
                chunks: List[str] = []
                for clause in raw_clauses:
                    words = clause.split()
                    if not words:
                        continue
                    if len(words) <= 9:
                        chunks.append(" ".join(words))
                    else:
                        for i in range(0, len(words), 8):
                            chunks.append(" ".join(words[i : i + 8]))
                if not chunks:
                    chunks = [clean_n]

                turn_api_words = list(w.get("word_timings") or [])
                chunk_word_counts = [len(c.split()) for c in chunks]
                if turn_api_words and len(turn_api_words) == sum(chunk_word_counts):
                    w_cursor = 0
                    chunk_starts: List[float] = []
                    for c_idx, wc in enumerate(chunk_word_counts):
                        ws = speak_start if c_idx == 0 else max(
                            chunk_starts[-1] + 0.05,
                            float(turn_api_words[min(w_cursor, len(turn_api_words) - 1)]["start_sec"]),
                        )
                        chunk_starts.append(ws)
                        w_cursor += wc
                    for c_idx, chunk in enumerate(chunks):
                        s_t = chunk_starts[c_idx]
                        e_t = win_end if c_idx == len(chunks) - 1 else max(s_t + 0.05, chunk_starts[c_idx + 1])
                        p_png = _render_narration_pill_png(chunk, f"{w_idx}_{c_idx}")
                        segments.append((s_t, e_t, p_png))
                else:
                    span = max(0.2, speak_end - speak_start)
                    total_chars = sum(max(1, len(c)) for c in chunks)
                    cur_t = speak_start
                    for c_idx, chunk in enumerate(chunks):
                        dur = span * (max(1, len(chunk)) / total_chars)
                        e_t = win_end if c_idx == len(chunks) - 1 else (cur_t + dur)
                        p_png = _render_narration_pill_png(chunk, f"{w_idx}_{c_idx}")
                        segments.append((cur_t, max(cur_t + 0.05, e_t), p_png))
                        cur_t += dur
                continue

            if kind == "bubble" and w.get("layout"):
                lay = w["layout"]
                ov_path = lay.get("overlay_path")
                if not ov_path or not os.path.exists(ov_path):
                    continue

                if not animate_dialogue:
                    if overlay_region_out is not None:
                        static_im = Image.open(ov_path).convert("RGBA")
                        _include_bbox(static_im.getbbox())
                        crop_static_p = str(out_dir / f"ov_static_{uid}_{w_idx}.png")
                        pending_saves.append((crop_static_p, static_im))
                        cleanup_files.append(crop_static_p)
                        segments.append((appear_sec, win_end, crop_static_p))
                    else:
                        segments.append((appear_sec, win_end, ov_path))
                    continue

                line_positions = list(lay.get("line_positions") or [])
                if not line_positions and lay.get("wrapped_lines"):
                    b_fs = int(lay.get("text_font_size") or 56)
                    _, _, mh = ShapedTextRenderer.get_line_metrics(b_fs, bold=True)
                    ls = int(lay.get("line_spacing") or int(10 * scale))
                    cy = int(lay.get("text_y") or 100)
                    cx = int(lay.get("text_x") or 100)
                    for wl in lay["wrapped_lines"]:
                        line_positions.append({"x": cx, "y": cy, "text": wl})
                        cy += mh + ls

                word_steps: List[tuple[int, int, int, str, str]] = []
                for lp_idx, lp in enumerate(line_positions):
                    words = str(lp.get("text") or "").split()
                    lx = int(lp.get("x", 0))
                    ly = int(lp.get("y", 0))
                    for wi in range(len(words)):
                        word_steps.append((lp_idx, lx, ly, " ".join(words[: wi + 1]), words[wi]))

                base_img = Image.open(ov_path).convert("RGBA")
                _include_bbox(base_img.getbbox())

                if not word_steps:
                    if overlay_region_out is not None:
                        empty_turn_p = str(out_dir / f"ov_static_{uid}_{w_idx}.png")
                        pending_saves.append((empty_turn_p, base_img))
                        cleanup_files.append(empty_turn_p)
                        segments.append((appear_sec, win_end, empty_turn_p))
                    else:
                        segments.append((appear_sec, win_end, ov_path))
                    continue

                if speak_start - appear_sec >= 0.02:
                    if overlay_region_out is not None:
                        pre_turn_p = str(out_dir / f"ov_pre_{uid}_{w_idx}.png")
                        pending_saves.append((pre_turn_p, base_img))
                        cleanup_files.append(pre_turn_p)
                        segments.append((appear_sec, speak_start, pre_turn_p))
                    else:
                        segments.append((appear_sec, speak_start, ov_path))

                accum_img = base_img.copy()
                b_font_size = int(lay.get("text_font_size") or max(24, int(56 * scale)))
                text_color = tuple((lay.get("palette") or {}).get("text", (0, 0, 0, 255)))
                span = max(0.15, speak_end - speak_start)

                from app.core.audio_utils import (
                    _dp_align_word_tokens,
                    _grapheme_char_weight,
                    _normalize_align_token,
                    estimate_turn_acoustic_profile,
                )

                raw_t = str(w.get("raw_text") or "")
                inline_gaps = (
                    estimate_turn_acoustic_profile(raw_t, str(lay.get("text") or ""))["inline_word_gaps"]
                    if raw_t
                    else {}
                )

                turn_api_words = list(w.get("word_timings") or [])
                api_step_starts: Optional[List[float]] = None
                if turn_api_words and word_steps:
                    if len(turn_api_words) == len(word_steps):
                        raw_starts = [float(wt.get("start_sec", speak_start)) for wt in turn_api_words]
                    else:
                        exp_step_toks = [
                            {"turn_idx": 0, "disp_idx": si, "text": wt, "norm": _normalize_align_token(wt)}
                            for si, (_, _, _, _, wt) in enumerate(word_steps)
                        ]
                        api_step_toks = [
                            {
                                "text": str(aw.get("text") or ""),
                                "norm": _normalize_align_token(str(aw.get("text") or "")),
                                "start": float(aw.get("start_sec", speak_start)),
                                "end": float(aw.get("end_sec", speak_start)),
                            }
                            for aw in turn_api_words
                        ]
                        exp_valid = [t for t in exp_step_toks if t["norm"]]
                        api_valid = [t for t in api_step_toks if t["norm"]]
                        matched_pairs = _dp_align_word_tokens(exp_valid, api_valid)
                        matched_idx_time = {exp_valid[ei]["disp_idx"]: api_valid[ai]["start"] for ei, ai in matched_pairs}
                        if len(matched_idx_time) >= max(1, int(0.6 * len(word_steps))):
                            raw_starts = []
                            for si in range(len(word_steps)):
                                if si in matched_idx_time:
                                    raw_starts.append(matched_idx_time[si])
                                else:
                                    prev_t = raw_starts[-1] if raw_starts else speak_start
                                    next_vals = [matched_idx_time[nk] for nk in range(si + 1, len(word_steps)) if nk in matched_idx_time]
                                    nxt = next_vals[0] if next_vals else speak_end
                                    raw_starts.append(min(nxt, prev_t + 0.04))
                        else:
                            raw_starts = []

                    if raw_starts:
                        # Enforce monotonic timing strictly anchored at speak_start inside [speak_start, win_end]
                        monotonic_starts: List[float] = []
                        prev_s = speak_start
                        for si, rs in enumerate(raw_starts):
                            s_val = speak_start if si == 0 else max(prev_s + 0.02, min(win_end - 0.02, float(rs)))
                            monotonic_starts.append(s_val)
                            prev_s = s_val
                        api_step_starts = monotonic_starts

                def _word_weight(step_idx: int, w_tok: str) -> float:
                    base = max(2.0, _grapheme_char_weight(w_tok))
                    if w_tok.endswith((".", "!", "?", "।")):
                        base += 3.0
                    elif w_tok.endswith((",", ";", ":", "—")):
                        base += 1.8
                    base += float(inline_gaps.get(step_idx, 0.0))
                    return base

                step_weights = [_word_weight(step_idx, wtok) for step_idx, (_, _, _, _, wtok) in enumerate(word_steps)]
                total_w = sum(step_weights) or 1.0

                active_lp_idx = -1
                cur_step_t = speak_start
                for step_idx, (lp_idx, lx, ly, partial_text, _) in enumerate(word_steps):
                    if lp_idx != active_lp_idx:
                        if active_lp_idx >= 0 and active_lp_idx < len(line_positions):
                            prev_lp = line_positions[active_lp_idx]
                            ShapedTextRenderer.draw_text(
                                accum_img,
                                (int(prev_lp["x"]), int(prev_lp["y"])),
                                str(prev_lp.get("text") or ""),
                                font_size=b_font_size,
                                color=text_color,  # type: ignore[arg-type]
                                bold=True,
                            )
                        active_lp_idx = lp_idx

                    step_img = accum_img.copy()
                    ShapedTextRenderer.draw_text(
                        step_img,
                        (lx, ly),
                        partial_text,
                        font_size=b_font_size,
                        color=text_color,  # type: ignore[arg-type]
                        bold=True,
                    )
                    step_png = str(out_dir / f"ov_step_{uid}_{w_idx}_{step_idx}.png")
                    pending_saves.append((step_png, step_img))
                    cleanup_files.append(step_png)

                    if api_step_starts is not None:
                        s_t = api_step_starts[step_idx]
                        e_t = win_end if step_idx == len(word_steps) - 1 else max(s_t + 0.02, api_step_starts[step_idx + 1])
                    else:
                        dur_step = span * (step_weights[step_idx] / total_w)
                        s_t = cur_step_t
                        e_t = win_end if step_idx == len(word_steps) - 1 else (cur_step_t + dur_step)
                        cur_step_t += dur_step
                    segments.append((s_t, max(s_t + 0.02, e_t), step_png))

        # Compute aligned even union crop box when caller requested cropped overlays
        crop_box: Optional[tuple[int, int, int, int]] = None
        if overlay_region_out is not None:
            if bbox_bounds is not None:
                ux0 = max(0, (bbox_bounds[0] - 4) & ~1)
                uy0 = max(0, (bbox_bounds[1] - 4) & ~1)
                ux1 = min(target_width, ((bbox_bounds[2] + 5) & ~1))
                uy1 = min(target_height, ((bbox_bounds[3] + 5) & ~1))
                if ux1 - ux0 < 2:
                    ux1 = min(target_width, ux0 + 2)
                if uy1 - uy0 < 2:
                    uy1 = min(target_height, uy0 + 2)
                crop_box = (ux0, uy0, ux1, uy1)
                overlay_region_out.update({"x": ux0, "y": uy0, "w": ux1 - ux0, "h": uy1 - uy0})
            else:
                crop_box = (0, 0, 2, 2)
                overlay_region_out.update({"x": 0, "y": 0, "w": 2, "h": 2})
            blank_img = Image.new("RGBA", (crop_box[2] - crop_box[0], crop_box[3] - crop_box[1]), (0, 0, 0, 0))
        else:
            blank_img = Image.new("RGBA", (target_width, target_height), (0, 0, 0, 0))

        all_writes: List[tuple[str, Any]] = [(blank_path, blank_img)]
        for dest_p, src_im in pending_saves:
            img_to_save = src_im.crop(crop_box) if crop_box is not None else src_im
            all_writes.append((dest_p, img_to_save))

        def _save_fast_png(item: tuple[str, Any]) -> None:
            item[1].save(item[0], "PNG", compress_level=0)

        with ThreadPoolExecutor(max_workers=min(4, max(1, len(all_writes)))) as pool:
            list(pool.map(_save_fast_png, all_writes))

        # Flatten chronologically across [0.0, clip_duration]
        timeline_entries: List[tuple[str, float]] = []
        cursor = 0.0
        total_dur = max(0.2, float(clip_duration))
        segments.sort(key=lambda item: item[0])

        for s_t, e_t, png_p in segments:
            s_clamped = max(cursor, min(total_dur, s_t))
            e_clamped = max(s_clamped, min(total_dur, e_t))
            if e_clamped - s_clamped < 0.015:
                continue
            if s_clamped - cursor >= 0.015:
                timeline_entries.append((blank_path, s_clamped - cursor))
            timeline_entries.append((png_p, e_clamped - s_clamped))
            cursor = e_clamped

        if total_dur - cursor >= 0.015:
            timeline_entries.append((blank_path, total_dur - cursor))
        if not timeline_entries:
            timeline_entries.append((blank_path, total_dur))

        def _esc_concat(path_str: str) -> str:
            return Path(path_str).resolve().as_posix().replace("'", "'\\''")

        manifest_lines = ["ffconcat version 1.0"]
        for fpath, dur_s in timeline_entries:
            manifest_lines.append(f"file '{_esc_concat(fpath)}'")
            manifest_lines.append(f"duration {dur_s:.4f}")
        # Repeat last file entry per FFmpeg concat demuxer spec so final duration is honored
        manifest_lines.append(f"file '{_esc_concat(timeline_entries[-1][0])}'")

        manifest_path = str(out_dir / f"ov_timeline_{uid}.txt")
        Path(manifest_path).write_text("\n".join(manifest_lines), encoding="utf-8")
        cleanup_files.append(manifest_path)
        return manifest_path, cleanup_files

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
        motion_style: str = "speaker_focus",
        ass_subtitles_path: Optional[str] = None,
        sfx_position: str = "before",
        sfx_gap: float = 1.5,
        has_dialogue: bool = True,
        subtitle_after_zoom: bool = False,
        timed_overlays: Optional[List[dict]] = None,
        zoom_turns: Optional[List[dict]] = None,
        sfx_timing: Optional[Dict[str, Any]] = None,
        audio_turn_timings: Optional[List[Dict[str, Any]]] = None,
        overlay_timeline_path: Optional[str] = None,
        overlay_region: Optional[Dict[str, int]] = None,
    ) -> str:
        """
        Combines 9:16 image, vocal audio, and optional SFX audio into a 9:16 portrait MP4 clip.
        Uses once-per-clip base scaling and auto-detected NVIDIA CUDA overlay_cuda + h264_nvenc
        when available, falling back seamlessly to CPU libx264 + overlay.
        """
        if not output_path:
            filename = f"clip_{uuid.uuid4().hex[:10]}.mp4"
            output_path = str(settings.MEDIA_DIR / filename)

        local_image = MediaStorageService.ensure_local_file_sync(image_path) or image_path
        local_vocal = MediaStorageService.ensure_local_file_sync(vocal_audio_path) or vocal_audio_path
        local_sfx = MediaStorageService.ensure_local_file_sync(sfx_audio_path) if sfx_audio_path else None

        vocal_dur = cls.get_audio_duration(local_vocal)
        has_sfx = bool(local_sfx and os.path.exists(local_sfx))
        sfx_dur = probe_audio_duration(local_sfx) if has_sfx else 0.0

        plan = cls.compute_sfx_audio_plan(
            vocal_dur=vocal_dur,
            sfx_dur=sfx_dur,
            has_sfx=has_sfx,
            has_dialogue=has_dialogue,
            sfx_timing=sfx_timing,
            sfx_position=sfx_position,
            sfx_gap=sfx_gap,
            audio_turn_timings=audio_turn_timings,
        )
        clip_duration = float(plan["total_audio_dur"]) + 0.5
        audio_filter_str = cls._build_mixed_audio_filtergraph(vocal_dur, has_sfx, has_dialogue, plan)

        total_frames = max(1, int(clip_duration * fps))
        loop_frames = max(2, int(math.ceil(clip_duration * fps)) + 4)
        loop_tail = f"loop=loop={loop_frames}:size=1:start=0,setpts=N/({fps}*TB),fps={fps}"

        # High-res canvas scale (2x target resolution) scaled ONCE before loop for smooth zoompan.
        canvas_w = target_width * 2
        canvas_h = target_height * 2

        valid_overlays = [
            ov for ov in (timed_overlays or [])
            if ov.get("image_path") and os.path.exists(ov["image_path"])
        ]

        escaped_sub = ""
        if ass_subtitles_path and os.path.exists(ass_subtitles_path):
            escaped_sub = str(ass_subtitles_path).replace("\\", "/").replace(":", r"\:")

        ox = max(0, int((overlay_region or {}).get("x", 0) or 0))
        oy = max(0, int((overlay_region or {}).get("y", 0) or 0))

        def _base_motion_filter(with_sub_prefix: str = "", with_sub_suffix: str = "") -> str:
            if motion_style == "static":
                base_scale = (
                    f"scale={target_width}:{target_height}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={target_width}:{target_height},"
                    f"{loop_tail}"
                )
                parts = [p for p in (base_scale, with_sub_prefix, with_sub_suffix) if p]
                return ",".join(parts)

            if motion_style == "speaker_focus" and zoom_turns:
                focus_exprs = cls._build_speaker_focus_zoompan_expr(zoom_turns, fps=fps, total_frames=total_frames)
                if focus_exprs is not None:
                    z_expr, x_expr, y_expr = focus_exprs
                    zoom_f = f"zoompan=z='{z_expr}':d=1:x='{x_expr}':y='{y_expr}':s={target_width}x{target_height}:fps={fps}"
                else:
                    zoom_expr = f"1+0.18*0.5*(1-cos(3.14159265*in/{total_frames}))"
                    zoom_f = f"zoompan=z='{zoom_expr}':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={target_width}x{target_height}:fps={fps}"
            elif motion_style == "pull_out":
                zoom_expr = f"1.18-0.18*0.5*(1-cos(3.14159265*in/{total_frames}))"
                zoom_f = f"zoompan=z='{zoom_expr}':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={target_width}x{target_height}:fps={fps}"
            else:
                zoom_expr = f"1+0.18*0.5*(1-cos(3.14159265*in/{total_frames}))"
                zoom_f = f"zoompan=z='{zoom_expr}':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={target_width}x{target_height}:fps={fps}"

            base_scale = (
                f"scale={canvas_w}:{canvas_h}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={canvas_w}:{canvas_h},"
                f"{loop_tail}"
            )
            parts = [p for p in (base_scale, with_sub_prefix, zoom_f, with_sub_suffix) if p]
            return ",".join(parts)

        def _execute_clip_render(use_nvenc: bool) -> str:
            encode_flags = cls._video_encode_flags(use_nvenc, motion_style=motion_style)
            use_cuda_overlay = bool(use_nvenc and not escaped_sub)

            extra_input_flags: List[str] = []
            video_filter_str = ""
            hw_init_flags = cls._ffmpeg_cuda_init_flags() if use_cuda_overlay else []
            log_msg = f"Rendering scene clip ({clip_duration:.1f}s, {'NVENC' if use_nvenc else 'CPU'}) -> {output_path}"

            if overlay_timeline_path and os.path.exists(overlay_timeline_path):
                ov_idx = 3 if has_sfx else 2
                extra_input_flags = ["-f", "concat", "-safe", "0", "-i", overlay_timeline_path]
                if use_cuda_overlay:
                    video_filter_str = (
                        f"[0:v]{_base_motion_filter()},format=yuv420p,hwupload_cuda[bg_cu];"
                        f"[{ov_idx}:v]format=yuva420p,hwupload_cuda[ov_cu];"
                        f"[bg_cu][ov_cu]overlay_cuda=x={ox}:y={oy}:eof_action=pass[v]"
                    )
                else:
                    video_filter_str = (
                        f"[0:v]{_base_motion_filter()}[bg0];"
                        f"[bg0][{ov_idx}:v]overlay=x={ox}:y={oy}:eof_action=pass,format=yuv420p[v]"
                    )
                log_msg = (
                    f"Rendering shaped overlay timeline clip ({clip_duration:.1f}s, "
                    f"{'CUDA+NVENC' if use_cuda_overlay else 'CPU'}) -> {output_path}"
                )
            elif valid_overlays:
                ov_start_idx = 3 if has_sfx else 2
                if use_cuda_overlay:
                    video_filters = [f"[0:v]{_base_motion_filter()},format=yuv420p,hwupload_cuda[bg0]"]
                    cur_label = "bg0"
                    for k, ov in enumerate(valid_overlays):
                        inp_idx = ov_start_idx + k
                        s_val = max(0.0, float(ov.get("start", 0.0)))
                        e_val = max(s_val + 0.05, float(ov.get("end", clip_duration)))
                        extra_input_flags.extend(["-i", ov["image_path"]])
                        ov_cu = f"ovc{k}"
                        next_label = "v" if k == len(valid_overlays) - 1 else f"bg{k + 1}"
                        video_filters.append(
                            f"[{inp_idx}:v]{loop_tail},format=yuva420p,hwupload_cuda[{ov_cu}]"
                        )
                        video_filters.append(
                            f"[{cur_label}][{ov_cu}]overlay_cuda=x={ox}:y={oy}:shortest=1:enable='between(t,{s_val:.3f},{e_val:.3f})'[{next_label}]"
                        )
                        cur_label = next_label
                    video_filter_str = ";".join(video_filters)
                else:
                    video_filters = [f"[0:v]{_base_motion_filter()}[bg0]"]
                    cur_label = "bg0"
                    for k, ov in enumerate(valid_overlays):
                        inp_idx = ov_start_idx + k
                        s_val = max(0.0, float(ov.get("start", 0.0)))
                        e_val = max(s_val + 0.05, float(ov.get("end", clip_duration)))
                        extra_input_flags.extend(["-i", ov["image_path"]])
                        ov_lbl = f"ov{k}"
                        next_label = f"bg{k + 1}"
                        video_filters.append(f"[{inp_idx}:v]{loop_tail}[{ov_lbl}]")
                        video_filters.append(
                            f"[{cur_label}][{ov_lbl}]overlay=x={ox}:y={oy}:shortest=1:enable='between(t,{s_val:.3f},{e_val:.3f})'[{next_label}]"
                        )
                        cur_label = next_label
                    final_tail = f"subtitles='{escaped_sub}',format=yuv420p" if escaped_sub else "format=yuv420p"
                    video_filters.append(f"[{cur_label}]{final_tail}[v]")
                    video_filter_str = ";".join(video_filters)
                log_msg = (
                    f"Rendering sequential multi-turn clip ({len(valid_overlays)} bubble turns, "
                    f"{clip_duration:.1f}s, {'CUDA+NVENC' if use_cuda_overlay else 'CPU'}) -> {output_path}"
                )
            else:
                sub_prefix = f"subtitles='{escaped_sub}'" if (escaped_sub and not subtitle_after_zoom) else ""
                sub_suffix = f"subtitles='{escaped_sub}'" if (escaped_sub and subtitle_after_zoom) else ""
                vf_filter = f"{_base_motion_filter(sub_prefix, sub_suffix)},format=yuv420p"
                video_filter_str = f"[0:v]{vf_filter}[v]"

            if has_sfx and audio_filter_str:
                cmd = [
                    "ffmpeg", "-y",
                    *hw_init_flags,
                    "-i", local_image,
                    "-i", local_vocal,
                    "-i", local_sfx,
                    *extra_input_flags,
                    "-filter_complex", f"{video_filter_str};{audio_filter_str}",
                    "-map", "[v]",
                    "-map", "[a]",
                    *encode_flags,
                    "-c:a", "aac",
                    "-b:a", "192k",
                    "-t", str(clip_duration),
                    output_path,
                ]
            else:
                cmd = [
                    "ffmpeg", "-y",
                    *hw_init_flags,
                    "-i", local_image,
                    "-i", local_vocal,
                    *extra_input_flags,
                    "-filter_complex", video_filter_str,
                    "-map", "[v]",
                    "-map", "1:a",
                    *encode_flags,
                    "-c:a", "aac",
                    "-b:a", "192k",
                    "-t", str(clip_duration),
                    output_path,
                ]

            logger.info(log_msg)
            subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            return output_path

        want_nvenc = cls.get_video_accel_info()["backend"] == "nvenc" and target_width >= 256 and target_height >= 256
        if want_nvenc:
            try:
                return _execute_clip_render(use_nvenc=True)
            except subprocess.CalledProcessError as e:
                err_tail = (e.stderr or b"").decode("utf-8", errors="ignore")[-400:].strip()
                logger.warning(f"NVENC/CUDA render failed ({err_tail}); retrying with CPU libx264 fallback.")
                return _execute_clip_render(use_nvenc=False)
        return _execute_clip_render(use_nvenc=False)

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
        Optionally generates an intro cover slide. Uses NVENC when available with CPU fallback.
        """
        if not output_path:
            filename = f"episode_{uuid.uuid4().hex[:10]}_final.mp4"
            output_path = str(settings.MEDIA_DIR / filename)

        all_clips: List[str] = []
        for c_path in clip_paths:
            local_clip = MediaStorageService.ensure_local_file_sync(c_path) or c_path
            all_clips.append(local_clip)

        local_cover = MediaStorageService.ensure_local_file_sync(cover_image_path) if cover_image_path else None
        temp_files_to_clean: List[str] = []
        want_nvenc = cls.get_video_accel_info()["backend"] == "nvenc"

        # Generate cover title slide clip if cover image provided
        if local_cover and os.path.exists(local_cover):
            cover_clip_path = str(settings.TEMP_DIR / f"cover_{uuid.uuid4().hex[:8]}.mp4")
            cover_vf = (
                "scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,"
                "crop=1080:1920,"
                "loop=loop=75:size=1:start=0,setpts=N/(30*TB),fps=30,"
                "fade=t=out:st=2.0:d=0.5,format=yuv420p"
            )
            for try_nvenc in ([True, False] if want_nvenc else [False]):
                cmd_cover = [
                    "ffmpeg", "-y",
                    "-i", local_cover,
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                    "-vf", cover_vf,
                    *cls._video_encode_flags(try_nvenc, motion_style="static"),
                    "-c:a", "aac", "-b:a", "192k",
                    "-t", "2.5",
                    cover_clip_path,
                ]
                try:
                    subprocess.run(cmd_cover, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
                    all_clips.insert(0, cover_clip_path)
                    temp_files_to_clean.append(cover_clip_path)
                    break
                except Exception as e:
                    if not try_nvenc:
                        logger.warning(f"Could not render cover intro slide: {e}")

        # Create concat demuxer text file
        concat_file_path = str(settings.TEMP_DIR / f"concat_{uuid.uuid4().hex[:8]}.txt")
        temp_files_to_clean.append(concat_file_path)
        with open(concat_file_path, "w", encoding="utf-8") as f:
            for c_path in all_clips:
                clean_p = c_path.replace("\\", "/")
                f.write(f"file '{clean_p}'\n")

        inputs = []
        filter_parts = []
        for i, c_path in enumerate(all_clips):
            inputs.extend(["-i", c_path])
            filter_parts.append(f"[{i}:v:0][{i}:a:0]")

        concat_filter = f"{''.join(filter_parts)}concat=n={len(all_clips)}:v=1:a=1[v][a]"

        try:
            logger.info(f"Concatenating {len(all_clips)} scene clips into final episode: {output_path}")
            success = False
            for try_nvenc in ([True, False] if want_nvenc else [False]):
                cmd_concat = [
                    "ffmpeg", "-y",
                    *inputs,
                    "-filter_complex", concat_filter,
                    "-map", "[v]",
                    "-map", "[a]",
                    *cls._video_encode_flags(try_nvenc, cpu_preset="medium", cpu_crf=20),
                    "-c:a", "aac",
                    "-b:a", "192k",
                    output_path,
                ]
                result = subprocess.run(cmd_concat, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                if result.returncode == 0:
                    success = True
                    break
                logger.warning(
                    f"Episode concat ({'NVENC' if try_nvenc else 'CPU'}) failed: "
                    f"{result.stderr.decode('utf-8', errors='ignore')[-300:]}"
                )

            if not success:
                cmd_copy = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_file_path, "-c", "copy", output_path]
                subprocess.run(cmd_copy, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        finally:
            for tmp_p in temp_files_to_clean:
                if tmp_p and os.path.exists(tmp_p):
                    try:
                        os.remove(tmp_p)
                    except OSError:
                        pass

        return output_path
