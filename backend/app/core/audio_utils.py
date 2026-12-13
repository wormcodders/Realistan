import os
import shutil
import logging
import subprocess
from typing import Any, Dict, List

logger = logging.getLogger("AudioUtils")


def probe_audio_duration(audio_path: str, min_duration: float = 0.05, default_duration: float = 2.0) -> float:
    """Returns exact un-clamped audio duration in seconds via ffprobe."""
    if not audio_path or not os.path.exists(audio_path):
        return default_duration
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        audio_path,
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
        val = float(res.stdout.strip())
        return max(min_duration, val)
    except Exception as e:
        logger.warning(f"ffprobe duration probe failed for {audio_path}: {e}")
        return default_duration


def build_normalized_turn_timings(
    turn_meta: List[Dict[str, Any]],
    raw_turn_durations: List[float],
    final_total_duration: float,
    pause_duration: float = 0.30,
) -> List[Dict[str, Any]]:
    """
    Computes exact [start_sec, end_sec] timing intervals for each synthesized TTS turn
    after concatenating individual turn clips with inter-turn pauses, normalized against
    the final concatenated audio duration.
    """
    if not turn_meta or not raw_turn_durations:
        return []
    n = min(len(turn_meta), len(raw_turn_durations))
    pauses = pause_duration * max(0, n - 1)
    raw_total = sum(raw_turn_durations[:n]) + pauses
    scale = (final_total_duration / raw_total) if (raw_total > 0 and final_total_duration > 0) else 1.0

    timings: List[Dict[str, Any]] = []
    cursor = 0.0
    for idx in range(n):
        meta = turn_meta[idx]
        dur = max(0.05, float(raw_turn_durations[idx]) * scale)
        start_sec = cursor
        end_sec = start_sec + dur
        cursor = end_sec + (pause_duration * scale)
        timings.append({
            "turn_index": idx,
            "slot": int(meta.get("slot", 0)),
            "bubble_type": str(meta.get("bubble_type", "speech")),
            "text": str(meta.get("text", "")),
            "start_sec": round(start_sec, 3),
            "end_sec": round(end_sec, 3),
            "duration_sec": round(dur, 3),
        })
    return timings


def rescale_turn_timings(
    timings: List[Dict[str, Any]],
    target_total_duration: float,
) -> List[Dict[str, Any]]:
    """Proportionally rescales saved per-turn timings after audio speed/tempo adjustment."""
    if not timings or target_total_duration <= 0:
        return list(timings or [])
    prev_end = max(float(t.get("end_sec", 0.0) or 0.0) for t in timings)
    if prev_end <= 0:
        return list(timings)
    factor = target_total_duration / prev_end
    rescaled: List[Dict[str, Any]] = []
    for t in timings:
        s = float(t.get("start_sec", 0.0)) * factor
        e = float(t.get("end_sec", 0.0)) * factor
        rescaled.append({
            **t,
            "start_sec": round(s, 3),
            "end_sec": round(e, 3),
            "duration_sec": round(max(0.05, e - s), 3),
        })
    return rescaled


def concatenate_audio_files(input_paths: List[str], output_path: str, pause_duration: float = 0.25) -> str:
    """Concatenates multiple audio files (MP3/WAV) with a natural conversational pause between turns."""
    if not input_paths:
        raise ValueError("No audio files to concatenate")
    if len(input_paths) == 1:
        shutil.copy2(input_paths[0], output_path)
        return output_path

    num_inputs = len(input_paths)
    num_silences = num_inputs - 1

    cmd_inputs = []
    for p in input_paths:
        cmd_inputs.extend(["-i", p])

    filter_parts = [
        f"[{i}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=mono[a{i}];"
        for i in range(num_inputs)
    ]

    if num_silences == 1:
        filter_parts.append(
            f"aevalsrc=0:d={pause_duration}:s=44100,aformat=sample_fmts=fltp:channel_layouts=mono[s0];"
        )
    else:
        silence_pads = "".join(f"[s{i}]" for i in range(num_silences))
        filter_parts.append(
            f"aevalsrc=0:d={pause_duration}:s=44100,aformat=sample_fmts=fltp:channel_layouts=mono,asplit={num_silences}{silence_pads};"
        )

    concat_parts = []
    for i in range(num_inputs):
        concat_parts.append(f"[a{i}]")
        if i < num_silences:
            concat_parts.append(f"[s{i}]")

    total_segments = len(concat_parts)
    filter_str = f"{''.join(filter_parts)}{''.join(concat_parts)}concat=n={total_segments}:v=0:a=1[outa]"

    cmd = [
        "ffmpeg", "-y",
        *cmd_inputs,
        "-filter_complex", filter_str,
        "-map", "[outa]",
    ]
    if output_path.lower().endswith(".mp3"):
        cmd.extend(["-c:a", "libmp3lame", "-b:a", "192k"])
    cmd.append(output_path)

    try:
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        return output_path
    except Exception as e:
        logger.warning(f"FFmpeg audio concatenation failed: {e}. Falling back to first file.")
        shutil.copy2(input_paths[0], output_path)
        return output_path