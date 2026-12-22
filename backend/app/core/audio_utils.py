import os
import re
import math
import wave
import uuid
import struct
import shutil
import logging
import subprocess
import unicodedata
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("AudioUtils")

_LAUGH_TAGS = (
    "laugh", "laughs", "laughing", "giggle", "giggles", "giggling",
    "chuckle", "chuckles", "chuckling", "snicker", "snickers", "haha",
)
_PAUSE_TAGS = ("heavy pause", "long pause", "deliberate pause", "pause", "beat", "silence")
_BREATH_TAGS = (
    "sigh", "sighs", "sighing", "gasp", "gasps", "gasping",
    "sob", "sobbing", "cry", "cries", "crying", "pant", "panting",
    "groan", "groans", "clears throat", "cough", "coughs", "gulp", "gulps", "yawn", "yawns",
)
_SLOW_TAGS = (
    "slow", "slowly", "storytelling", "deliberate", "reflective", "nostalgic",
    "melancholic", "somber", "sad", "sadly", "hesitant", "hesitantly", "trembling",
    "whisper", "whispering", "quietly", "softly", "thought", "thinking",
    "thoughtful", "thoughtfully", "wistful", "emotional", "emotionally", "gentle", "gently",
)
_FAST_TAGS = ("excited", "excitedly", "urgent", "urgently", "cheerful", "brightly", "shouting", "rapid")
_NON_ACOUSTIC_MARKERS = {"thought", "thinking", "internal", "inner voice", "narration", "narrator", "voiceover"}


def _grapheme_char_weight(text: str) -> float:
    """
    Computes syllabic/grapheme character weight so Indic scripts (Hindi Devanagari matras/halants)
    and Latin scripts scale comparably by spoken time rather than raw UTF codepoint length.
    """
    total = 0.0
    for ch in text or "":
        if ch.isspace():
            continue
        cat = unicodedata.category(ch)
        if cat in ("Mn", "Me"):
            # Combining vowel signs & virama/halant share the syllable rather than adding a full beat
            total += 0.25
        elif cat == "Mc":
            total += 0.45
        else:
            total += 1.0
    return total


def _score_expression_tag(tag_content: str) -> Tuple[float, float]:
    """Returns (additive_pause_weight, pacing_multiplier) for one bracketed expression/mood tag."""
    tag = (tag_content or "").strip().lower()
    if not tag or tag in _NON_ACOUSTIC_MARKERS:
        return (1.5 if tag in ("thought", "thinking") else 0.0), (1.05 if tag in ("thought", "thinking") else 1.0)

    if any(k in tag for k in _PAUSE_TAGS):
        extra = 13.0 if any(x in tag for x in ("heavy", "long", "deliberate")) else 8.0
        return extra, 1.0
    if any(k in tag for k in _LAUGH_TAGS):
        extra = 8.5 if any(k in tag for k in ("giggle", "chuckle", "softly", "snicker")) else 11.5
        return extra, 1.0
    if any(k in tag for k in _BREATH_TAGS):
        extra = 14.0 if any(k in tag for k in ("sob", "cry")) else 8.0
        return extra, 1.0
    if any(k in tag for k in _SLOW_TAGS):
        return 0.0, 1.07
    if any(k in tag for k in _FAST_TAGS):
        return 0.0, 0.96
    return 1.5, 1.0


def estimate_turn_acoustic_profile(raw_text: str, clean_text: str = "") -> Dict[str, Any]:
    """
    Computes total acoustic weight for a turn (counting spoken syllables/graphemes,
    punctuation beats, and non-verbal expression tags like [giggle], [laughs], [sighs],
    [pause], [slow]), plus leading, trailing, and inline word-gap expression fractions.
    """
    from app.core.dialogue_processor import clean_dialogue_display_text

    src_raw = (raw_text or "").strip()
    spoken = re.sub(r"\s+", " ", (clean_text or clean_dialogue_display_text(src_raw) or "").strip())

    # Strip leading slot/narrator prefix if caller passed full raw line
    src_body = re.sub(r"^(?:S\d+|NARRATOR|NARRATION|VOICEOVER)\s*[:\-]\s*", "", src_raw, flags=re.IGNORECASE).strip()

    base = max(4.0, _grapheme_char_weight(spoken))
    base += 6.0 * len(re.findall(r"(?<!\.)\.(?!\.)|[!?।]", spoken))
    base += 7.5 * len(re.findall(r"\.\.\.|…", spoken))
    base += 3.5 * len(re.findall(r"[,;:—]", spoken))

    tokens = re.findall(r"\[[^\]]+\]|[^\s\[\]]+", src_body or spoken)
    lead_extra = 0.0
    tail_extra = 0.0
    mid_extra = 0.0
    mult = 1.0
    words_seen = 0
    pending_inline_extra = 0.0
    # Maps 0-based spoken word index -> extra expression weight occurring right BEFORE/ON this word
    inline_word_gaps: Dict[int, float] = {}
    has_seen_spoken_word = False

    # First check total word count so trailing tags (after last spoken word) are identified accurately
    last_word_tok_idx = -1
    for t_idx, tok in enumerate(tokens):
        if not (tok.startswith("[") and tok.endswith("]")):
            cleaned_tok = clean_dialogue_display_text(tok)
            if cleaned_tok:
                last_word_tok_idx = t_idx

    for t_idx, tok in enumerate(tokens):
        if tok.startswith("[") and tok.endswith("]"):
            extra, t_mult = _score_expression_tag(tok[1:-1])
            mult = max(0.88, min(1.22, mult * t_mult))
            if not has_seen_spoken_word:
                lead_extra += extra
            elif last_word_tok_idx >= 0 and t_idx > last_word_tok_idx:
                tail_extra += extra
            else:
                mid_extra += extra
                pending_inline_extra += extra
        else:
            cleaned_tok = clean_dialogue_display_text(tok)
            if not cleaned_tok:
                continue
            has_seen_spoken_word = True
            if pending_inline_extra > 0.0 and words_seen > 0:
                # Attach mid-sentence expression pause to the word immediately preceding the resume
                prev_word_idx = words_seen - 1
                inline_word_gaps[prev_word_idx] = inline_word_gaps.get(prev_word_idx, 0.0) + pending_inline_extra
                pending_inline_extra = 0.0
            words_seen += len(cleaned_tok.split())

    total_extra = lead_extra + mid_extra + tail_extra
    total_weight = max(5.0, base * mult + total_extra)
    # Non-verbal expression pauses only delay/extend typing when substantive (> 3.0 weight units)
    sig_lead = lead_extra if lead_extra >= 4.0 else 0.0
    sig_tail = tail_extra if tail_extra >= 4.0 else 0.0
    lead_ratio = min(0.42, sig_lead / total_weight) if total_weight > 0 else 0.0
    tail_ratio = min(0.35, sig_tail / total_weight) if total_weight > 0 else 0.0

    return {
        "weight": round(total_weight, 3),
        "lead_ratio": round(lead_ratio, 4),
        "tail_ratio": round(tail_ratio, 4),
        "inline_word_gaps": inline_word_gaps,
    }


def _apply_expression_fields(
    item: Dict[str, Any],
    dur: float,
    raw_text: str,
    clean_text: str,
) -> Dict[str, Any]:
    prof = estimate_turn_acoustic_profile(raw_text or clean_text, clean_text)
    lead_sec = round(min(max(0.0, dur * prof["lead_ratio"]), 2.2), 3)
    tail_sec = round(min(max(0.0, dur * prof["tail_ratio"]), 1.8), 3)
    out = dict(item)
    if raw_text:
        out["raw_text"] = raw_text
    out["lead_expr_sec"] = lead_sec
    out["tail_expr_sec"] = tail_sec
    out["timing_version"] = 2
    return out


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
        clean_txt = str(meta.get("text", ""))
        raw_txt = str(meta.get("raw_text") or clean_txt)
        timings.append(
            _apply_expression_fields(
                {
                    "turn_index": idx,
                    "slot": int(meta.get("slot", 0)),
                    "bubble_type": str(meta.get("bubble_type", "speech")),
                    "text": clean_txt,
                    "start_sec": round(start_sec, 3),
                    "end_sec": round(end_sec, 3),
                    "duration_sec": round(dur, 3),
                },
                dur=dur,
                raw_text=raw_txt,
                clean_text=clean_txt,
            )
        )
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
        item = {
            **t,
            "start_sec": round(s, 3),
            "end_sec": round(e, 3),
            "duration_sec": round(max(0.05, e - s), 3),
        }
        if "lead_expr_sec" in item and item["lead_expr_sec"] is not None:
            item["lead_expr_sec"] = round(float(item["lead_expr_sec"]) * factor, 3)
        if "tail_expr_sec" in item and item["tail_expr_sec"] is not None:
            item["tail_expr_sec"] = round(float(item["tail_expr_sec"]) * factor, 3)
        if isinstance(item.get("word_timings"), list):
            item["word_timings"] = [
                {
                    **wt,
                    "start_sec": round(float(wt.get("start_sec", 0.0)) * factor, 3),
                    "end_sec": round(float(wt.get("end_sec", 0.0)) * factor, 3),
                }
                for wt in item["word_timings"]
            ]
        rescaled.append(item)
    return rescaled


def detect_silence_intervals(
    audio_path: str,
    noise_db: float = -32.0,
    min_silence_dur: float = 0.14,
    total_duration: float = 0.0,
) -> List[tuple[float, float]]:
    """Detects contiguous silence (start_sec, end_sec) intervals inside an audio file via FFmpeg."""
    if not audio_path or not os.path.exists(audio_path):
        return []
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-i", audio_path,
        "-af", f"silencedetect=noise={noise_db}dB:d={min_silence_dur}",
        "-f", "null",
        "-",
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        output = res.stderr or ""
        starts: List[float] = []
        intervals: List[tuple[float, float]] = []
        for line in output.splitlines():
            m_start = re.search(r"silence_start:\s*([0-9.]+)", line)
            if m_start:
                starts.append(float(m_start.group(1)))
                continue
            m_end = re.search(r"silence_end:\s*([0-9.]+)", line)
            if m_end and starts:
                s_val = starts.pop(0)
                e_val = float(m_end.group(1))
                if e_val >= s_val:
                    intervals.append((s_val, e_val))
        if starts and total_duration > 0:
            for s_val in starts:
                if total_duration > s_val:
                    intervals.append((s_val, float(total_duration)))
        return sorted(intervals, key=lambda item: item[0])
    except Exception as e:
        logger.debug(f"FFmpeg silencedetect skipped for {audio_path}: {e}")
        return []


def detect_silence_midpoints(
    audio_path: str,
    noise_db: float = -32.0,
    min_silence_dur: float = 0.14,
) -> List[float]:
    """Detects pause/silence midpoint timestamps (in seconds) inside a single synthesized audio file."""
    return [
        (s_val + e_val) / 2.0
        for s_val, e_val in detect_silence_intervals(
            audio_path,
            noise_db=noise_db,
            min_silence_dur=min_silence_dur,
        )
    ]


def detect_speech_envelope(
    audio_path: str,
    total_duration: float,
    noise_db: float = -32.0,
    min_silence_dur: float = 0.14,
) -> tuple[float, float, List[tuple[float, float]]]:
    """
    Returns (active_start_sec, active_end_sec, internal_silences) so bubble typing waits for
    actual leading voice onset, pauses cleanly across inter-turn gaps, and avoids trailing silence.
    """
    safe_total = max(0.05, float(total_duration or 0.0))
    intervals = detect_silence_intervals(
        audio_path,
        noise_db=noise_db,
        min_silence_dur=min_silence_dur,
        total_duration=safe_total,
    )
    if not intervals:
        return 0.0, safe_total, []

    active_start = 0.0
    active_end = safe_total
    internal: List[tuple[float, float]] = []

    for s_val, e_val in intervals:
        if s_val <= 0.08 and e_val < safe_total - 0.15:
            active_start = max(active_start, e_val)
        elif e_val >= safe_total - 0.08 and s_val > active_start + 0.15:
            active_end = min(active_end, s_val)
        else:
            internal.append((s_val, e_val))

    if active_end - active_start < 0.15:
        return 0.0, safe_total, []

    internal = [
        (s_val, e_val)
        for s_val, e_val in internal
        if s_val >= active_start + 0.10 and e_val <= active_end - 0.10
    ]
    return round(active_start, 3), round(active_end, 3), internal


def _extract_chunk_acoustic_features(
    audio_path: str,
    chunks: List[Tuple[float, float]],
) -> List[Dict[str, Any]]:
    """
    Extracts lightweight per-chunk speaker characteristics (voiced median log-F0 and log-RMS)
    using a single FFmpeg 16kHz mono PCM decode so speaker switches can snap cleanly to real pauses.
    """
    neutral = [{"log_f0": None, "log_rms": 0.0, "dur": max(0.05, e - s)} for s, e in chunks]
    if not chunks or not audio_path or not os.path.exists(audio_path):
        return neutral

    from app.core.config import settings

    settings.TEMP_DIR.mkdir(parents=True, exist_ok=True)
    wav_tmp = str(settings.TEMP_DIR / f"f0_probe_{uuid.uuid4().hex[:10]}.wav")
    try:
        res = subprocess.run(
            ["ffmpeg", "-y", "-i", audio_path, "-ac", "1", "-ar", "16000", wav_tmp],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if res.returncode != 0 or not os.path.exists(wav_tmp):
            return neutral

        with wave.open(wav_tmp, "rb") as wf:
            sr = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
        if len(raw) < 4 or sr <= 0:
            return neutral
        samples = struct.unpack(f"<{len(raw) // 2}h", raw[: (len(raw) // 2) * 2])

        feats: List[Dict[str, Any]] = []
        step = int(0.05 * sr)
        win = int(0.035 * sr)
        energy_thresh = win * 140 * 140
        for s_t, e_t in chunks:
            i0 = max(0, int(s_t * sr))
            i1 = min(len(samples), int(e_t * sr))
            seg = samples[i0:i1]
            dur = max(0.05, float(e_t - s_t))
            if len(seg) < 320:
                feats.append({"log_f0": None, "log_rms": 0.0, "dur": dur})
                continue

            rms = math.sqrt(sum(x * x for x in seg) / len(seg))
            log_rms = math.log(max(100.0, rms))
            f0s: List[float] = []
            max_st = len(seg) - win - 200
            for st in range(0, max(0, max_st), step):
                fr = seg[st : st + win]
                if sum(x * x for x in fr) < energy_thresh:
                    continue
                best_lag = 0
                best_r = -1.0
                for lag in range(52, 185, 2):
                    r = sum(seg[st + k] * seg[st + k + lag] for k in range(0, win, 3))
                    if r > best_r:
                        best_r = r
                        best_lag = lag
                if best_r > 0 and best_lag > 0:
                    f0s.append(sr / best_lag)

            med_f0 = sorted(f0s)[len(f0s) // 2] if f0s else None
            feats.append({
                "log_f0": math.log(med_f0) if med_f0 else None,
                "log_rms": log_rms,
                "dur": dur,
            })
        return feats
    except Exception as e:
        logger.debug(f"Acoustic feature probe skipped for {audio_path}: {e}")
        return neutral
    finally:
        if os.path.exists(wav_tmp):
            try:
                os.remove(wav_tmp)
            except OSError:
                pass


def _dp_align_turn_boundaries(
    turn_meta: List[Dict[str, Any]],
    weights: List[float],
    cands: List[Tuple[float, float]],
    chunk_feats: List[Dict[str, Any]],
    active_start: float,
    active_end: float,
    slot_centroids: Optional[Dict[int, Tuple[float, float]]] = None,
) -> Optional[List[int]]:
    """
    Finds the globally optimal monotonic sequence of silence boundaries via dynamic programming,
    minimizing per-turn duration drift without cascading cumulative lag across turns.
    """
    n = len(turn_meta)
    m = len(cands)
    if n <= 1 or m < n - 1:
        return None

    total_w = sum(weights) or float(n)
    span = max(0.10 * n, active_end - active_start)
    exp_durs = [span * (w / total_w) for w in weights]
    exp_cum = [active_start]
    for d in exp_durs:
        exp_cum.append(exp_cum[-1] + d)

    def _sil_bonus(j: int) -> float:
        d = cands[j][1] - cands[j][0]
        return -0.60 * min(1.0, max(0.0, d - 0.14) / 0.22)

    def _jump_bonus(k: int, j: int) -> float:
        if int(turn_meta[k].get("slot", 0)) == int(turn_meta[k + 1].get("slot", 0)):
            return 0.0
        if j + 1 >= len(chunk_feats):
            return 0.0
        f_l = chunk_feats[j]
        f_r = chunk_feats[j + 1]
        score = 0.0
        if f_l["log_f0"] is not None and f_r["log_f0"] is not None:
            score += min(0.75, abs(f_r["log_f0"] - f_l["log_f0"]) * 2.2)
        if f_l["log_rms"] > 0.0 and f_r["log_rms"] > 0.0:
            score += min(0.55, abs(f_r["log_rms"] - f_l["log_rms"]) * 0.75)
        return -score

    def _speaker_cost(turn_slot: int, b_start_idx: int, b_end_idx: int) -> float:
        if not slot_centroids or turn_slot not in slot_centroids:
            return 0.0
        cent_f0, cent_rms = slot_centroids[turn_slot]
        c0 = 0 if b_start_idx < 0 else b_start_idx + 1
        c1 = min(len(chunk_feats) - 1, b_end_idx)
        tot_d = 0.0
        cost_sum = 0.0
        for ci in range(c0, c1 + 1):
            ft = chunk_feats[ci]
            d = ft["dur"]
            c = 0.0
            if ft["log_f0"] is not None and cent_f0 is not None:
                c += ((ft["log_f0"] - cent_f0) / 0.22) ** 2
            if cent_rms and ft["log_rms"] > 0.0:
                c += 0.45 * ((ft["log_rms"] - cent_rms) / 0.40) ** 2
            cost_sum += c * d
            tot_d += d
        return (cost_sum / tot_d) if tot_d > 0 else 0.0

    inf = 1e18
    dp = [[inf] * m for _ in range(n - 1)]
    parent = [[-1] * m for _ in range(n - 1)]
    anchor_scale = max(2.2, min(5.5, 0.04 * span))
    min_seg = min(0.20, span / max(1, n * 3))

    ed0 = exp_durs[0]
    max_seg0 = max(2.4, ed0 * 2.4)
    slot0 = int(turn_meta[0].get("slot", 0))
    for j in range(m):
        s_j, e_j = cands[j]
        seg_dur = s_j - active_start
        if seg_dur < min_seg or seg_dur > max_seg0:
            continue
        dur_err = ((seg_dur - ed0) / max(0.55, 0.30 * ed0)) ** 2
        anchor_err = (((s_j + e_j) / 2.0 - exp_cum[1]) / anchor_scale) ** 2
        spk_err = _speaker_cost(slot0, -1, j)
        dp[0][j] = dur_err + 0.75 * anchor_err + _sil_bonus(j) + _jump_bonus(0, j) + 0.70 * spk_err

    for k in range(1, n - 1):
        ed = exp_durs[k]
        t_slot = int(turn_meta[k].get("slot", 0))
        max_seg = max(2.4, ed * 2.4)
        anchor_tol = max(9.0, 0.16 * span)
        for j in range(k, m):
            s_j, e_j = cands[j]
            mid_j = (s_j + e_j) / 2.0
            if abs(mid_j - exp_cum[k + 1]) > anchor_tol:
                continue
            anchor_err = ((mid_j - exp_cum[k + 1]) / anchor_scale) ** 2
            bon = _sil_bonus(j) + _jump_bonus(k, j)
            best_val = inf
            best_p = -1
            for pj in range(k - 1, j):
                if dp[k - 1][pj] >= inf * 0.5:
                    continue
                prev_e = cands[pj][1]
                seg_dur = s_j - prev_e
                if seg_dur < min_seg or seg_dur > max_seg:
                    continue
                dur_err = ((seg_dur - ed) / max(0.55, 0.30 * ed)) ** 2
                spk_err = _speaker_cost(t_slot, pj, j)
                cost = dp[k - 1][pj] + dur_err + 0.75 * anchor_err + bon + 0.70 * spk_err
                if cost < best_val:
                    best_val = cost
                    best_p = pj
            dp[k][j] = best_val
            parent[k][j] = best_p

    best_last_j = -1
    best_total = inf
    ed_last = exp_durs[-1]
    max_seg_last = max(2.4, ed_last * 2.5)
    t_slot_last = int(turn_meta[-1].get("slot", 0))
    for j in range(n - 2, m):
        if dp[n - 2][j] >= inf * 0.5:
            continue
        seg_dur = active_end - cands[j][1]
        if seg_dur < min_seg or seg_dur > max_seg_last:
            continue
        dur_err = ((seg_dur - ed_last) / max(0.55, 0.30 * ed_last)) ** 2
        spk_err = _speaker_cost(t_slot_last, j, m)
        tot = dp[n - 2][j] + dur_err + 0.70 * spk_err
        if tot < best_total:
            best_total = tot
            best_last_j = j

    if best_last_j < 0:
        return None

    chosen = [0] * (n - 1)
    cur = best_last_j
    for k in range(n - 2, -1, -1):
        chosen[k] = cur
        cur = parent[k][cur]
    return chosen


def estimate_turn_timings_from_single_audio(
    turn_meta: List[Dict[str, Any]],
    audio_path: str,
    total_duration: float,
) -> List[Dict[str, Any]]:
    """
    Computes sequential [start_sec, end_sec] timing windows for N turns inside a single
    combined TTS audio file using:
    1. Expression-aware & syllabic-grapheme weights (counting [giggle], [laughs], [sighs], [pause], etc.)
    2. Real leading/trailing voice onset/offset detection
    3. 2-pass Dynamic Programming across real inter-turn silence pauses & speaker voice changes.
    """
    if not turn_meta:
        return []
    safe_total = max(0.05 * len(turn_meta), float(total_duration or 0.0))
    active_start, active_end, internal_silences = detect_speech_envelope(audio_path, safe_total)

    if len(turn_meta) == 1:
        dur = max(0.05, active_end - active_start)
        meta0 = turn_meta[0]
        clean_txt = str(meta0.get("text", ""))
        raw_txt = str(meta0.get("raw_text") or clean_txt)
        return [
            _apply_expression_fields(
                {
                    "turn_index": 0,
                    "slot": int(meta0.get("slot", 0)),
                    "bubble_type": str(meta0.get("bubble_type", "speech")),
                    "text": clean_txt,
                    "start_sec": round(active_start, 3),
                    "end_sec": round(active_end, 3),
                    "duration_sec": round(dur, 3),
                },
                dur=dur,
                raw_text=raw_txt,
                clean_text=clean_txt,
            )
        ]

    n = len(turn_meta)
    weights = [
        estimate_turn_acoustic_profile(
            str(m.get("raw_text") or m.get("text") or ""),
            str(m.get("text") or ""),
        )["weight"]
        for m in turn_meta
    ]
    total_weight = sum(weights) or float(n)
    active_span = max(0.10 * n, active_end - active_start)

    cands = [
        (s_v, e_v)
        for s_v, e_v in internal_silences
        if s_v >= active_start + 0.12 and e_v <= active_end - 0.12
    ]

    chosen_boundaries: Optional[List[int]] = None
    if len(cands) >= n - 1:
        chunks = (
            [(active_start, cands[0][0])]
            + [(cands[i][1], cands[i + 1][0]) for i in range(len(cands) - 1)]
            + [(cands[-1][1], active_end)]
        )
        chunk_feats = _extract_chunk_acoustic_features(audio_path, chunks)
        chosen1 = _dp_align_turn_boundaries(turn_meta, weights, cands, chunk_feats, active_start, active_end)
        if chosen1 is not None:
            slot_samples: Dict[int, List[Dict[str, Any]]] = {}
            prev_b = -1
            for k in range(n):
                cur_b = chosen1[k] if k < n - 1 else len(cands)
                c0 = 0 if prev_b < 0 else prev_b + 1
                c1 = min(len(chunk_feats) - 1, cur_b)
                sl = int(turn_meta[k].get("slot", 0))
                slot_samples.setdefault(sl, []).extend(chunk_feats[c0 : c1 + 1])
                prev_b = cur_b

            centroids: Dict[int, Tuple[float, float]] = {}
            for sl, flist in slot_samples.items():
                f0s = sorted([f["log_f0"] for f in flist if f["log_f0"] is not None])
                rms_s = sorted([f["log_rms"] for f in flist if f["log_rms"] > 0.0])
                if f0s or rms_s:
                    f0_val = f0s[len(f0s) // 2] if f0s else None
                    rms_val = rms_s[len(rms_s) // 2] if rms_s else 0.0
                    centroids[sl] = (f0_val, rms_val)  # type: ignore[assignment]

            chosen2 = _dp_align_turn_boundaries(
                turn_meta, weights, cands, chunk_feats, active_start, active_end, slot_centroids=centroids
            )
            chosen_boundaries = chosen2 if chosen2 is not None else chosen1

    turn_starts: List[float] = [active_start]
    turn_ends: List[float] = []

    if chosen_boundaries is not None:
        for b_idx in chosen_boundaries:
            sil_s, sil_e = cands[b_idx]
            turn_ends.append(max(turn_starts[-1] + 0.05, sil_s))
            turn_starts.append(min(active_end - 0.05, max(turn_ends[-1], sil_e)))
        turn_ends.append(active_end)
    else:
        # Fallback when an audio track has fewer silences than turn transitions
        expected_bounds: List[float] = [active_start]
        cum = 0.0
        for w in weights[:-1]:
            cum += w
            expected_bounds.append(active_start + active_span * (cum / total_weight))
        expected_bounds.append(active_end)

        min_seg = min(0.20, active_span / max(1, n * 2))
        for idx in range(1, n):
            exp_t = expected_bounds[idx]
            left_min = turn_starts[-1] + min_seg
            right_max = active_end - (min_seg * (n - idx))
            local_span = expected_bounds[idx + 1] - expected_bounds[idx - 1]
            tol = max(0.45, min(2.2, 0.45 * local_span * 0.5))

            chosen_pair = None
            if cands:
                valid = [
                    (s_v, e_v)
                    for s_v, e_v in cands
                    if s_v >= left_min and e_v <= right_max and abs(((s_v + e_v) / 2.0) - exp_t) <= tol
                ]
                if valid:
                    chosen_pair = min(valid, key=lambda pair: abs(((pair[0] + pair[1]) / 2.0) - exp_t))

            if chosen_pair is not None:
                sil_s, sil_e = chosen_pair
                turn_ends.append(max(left_min, sil_s))
                turn_starts.append(min(right_max, max(turn_ends[-1], sil_e)))
            else:
                fallback_t = max(left_min, min(exp_t, right_max))
                turn_ends.append(fallback_t)
                turn_starts.append(fallback_t)
        turn_ends.append(active_end)

    timings: List[Dict[str, Any]] = []
    for idx, meta in enumerate(turn_meta):
        s_sec = turn_starts[idx]
        e_sec = max(s_sec + 0.05, turn_ends[idx])
        dur = max(0.05, e_sec - s_sec)
        clean_txt = str(meta.get("text", ""))
        raw_txt = str(meta.get("raw_text") or clean_txt)
        timings.append(
            _apply_expression_fields(
                {
                    "turn_index": idx,
                    "slot": int(meta.get("slot", 0)),
                    "bubble_type": str(meta.get("bubble_type", "speech")),
                    "text": clean_txt,
                    "start_sec": round(s_sec, 3),
                    "end_sec": round(e_sec, 3),
                    "duration_sec": round(dur, 3),
                },
                dur=dur,
                raw_text=raw_txt,
                clean_text=clean_txt,
            )
        )
    return timings


def build_normalized_turn_timings_with_speech_bounds(
    turn_meta: List[Dict[str, Any]],
    raw_turn_durations: List[float],
    turn_speech_bounds: List[tuple[float, float]],
    final_total_duration: float,
    pause_duration: float = 0.25,
) -> List[Dict[str, Any]]:
    """
    Like build_normalized_turn_timings, but trims each turn's internal leading/trailing silence
    using per-turn speech envelopes before concatenating.
    """
    if not turn_meta or not raw_turn_durations:
        return []
    n = min(len(turn_meta), len(raw_turn_durations), len(turn_speech_bounds))
    pauses = pause_duration * max(0, n - 1)
    raw_total = sum(raw_turn_durations[:n]) + pauses
    scale = (final_total_duration / raw_total) if (raw_total > 0 and final_total_duration > 0) else 1.0

    timings: List[Dict[str, Any]] = []
    cursor = 0.0
    for idx in range(n):
        meta = turn_meta[idx]
        full_dur = float(raw_turn_durations[idx]) * scale
        a_s, a_e = turn_speech_bounds[idx]
        start_sec = cursor + max(0.0, a_s) * scale
        end_sec = cursor + max(a_s + 0.05, min(float(raw_turn_durations[idx]), a_e)) * scale
        dur = max(0.05, end_sec - start_sec)
        cursor = cursor + full_dur + (pause_duration * scale)
        clean_txt = str(meta.get("text", ""))
        raw_txt = str(meta.get("raw_text") or clean_txt)
        timings.append(
            _apply_expression_fields(
                {
                    "turn_index": idx,
                    "slot": int(meta.get("slot", 0)),
                    "bubble_type": str(meta.get("bubble_type", "speech")),
                    "text": clean_txt,
                    "start_sec": round(start_sec, 3),
                    "end_sec": round(end_sec, 3),
                    "duration_sec": round(dur, 3),
                },
                dur=dur,
                raw_text=raw_txt,
                clean_text=clean_txt,
            )
        )
    return timings


def _normalize_align_token(token: str) -> str:
    """
    Normalizes Latin and Indic (e.g. Hindi Devanagari) word tokens to a stable consonant/base
    skeleton by NFKD-decomposing and dropping combining marks (Mn/Mc/Cf) and punctuation.
    Matches OpenRouter's ASR/forced-alignment word output reliably across Devanagari matras.
    """
    decomposed = unicodedata.normalize("NFKD", (token or "").lower())
    out_chars: List[str] = []
    for ch in decomposed:
        cat = unicodedata.category(ch)
        if cat in ("Mn", "Mc", "Cf"):
            continue
        if ch.isalnum():
            out_chars.append(ch)
    return "".join(out_chars)


def _split_subwords_for_align(display_word: str) -> List[str]:
    parts = [p for p in re.split(r"[-—–/]+", display_word or "") if p]
    norm_parts = [p for p in parts if _normalize_align_token(p)]
    if len(norm_parts) >= 2:
        return norm_parts
    return [display_word]


def _word_pair_similarity(exp_norm: str, api_norm: str) -> float:
    if not exp_norm or not api_norm:
        return 0.0
    if exp_norm == api_norm:
        return 1.0
    if len(exp_norm) >= 2 and len(api_norm) >= 2 and (exp_norm.startswith(api_norm) or api_norm.startswith(exp_norm)):
        return 0.88
    return SequenceMatcher(None, exp_norm, api_norm).ratio()


def _dp_align_word_tokens(
    exp_tokens: List[Dict[str, Any]],
    api_tokens: List[Dict[str, Any]],
) -> List[Tuple[int, int]]:
    """
    Monotonic Needleman-Wunsch alignment between expected dialogue/prefix tokens and
    OpenRouter's `words` array. Returns sorted matched `(exp_idx, api_idx)` pairs.
    """
    m = len(exp_tokens)
    n = len(api_tokens)
    if m == 0 or n == 0:
        return []
    if m * n > 120000:
        # Guard pathological ultra-long inputs against quadratic blowup
        return []

    neg_inf = -1e12
    dp = [[neg_inf] * (n + 1) for _ in range(m + 1)]
    move = [[0] * (n + 1) for _ in range(m + 1)]  # 1: diag, 2: skip exp, 3: skip api
    dp[0][0] = 0.0
    for i in range(1, m + 1):
        skip_cost = -0.35 if exp_tokens[i - 1]["disp_idx"] < 0 else -1.0
        dp[i][0] = dp[i - 1][0] + skip_cost
        move[i][0] = 2
    for j in range(1, n + 1):
        dp[0][j] = dp[0][j - 1] - 0.55
        move[0][j] = 3

    for i in range(1, m + 1):
        en = exp_tokens[i - 1]["norm"]
        skip_exp = -0.35 if exp_tokens[i - 1]["disp_idx"] < 0 else -1.0
        dp_i = dp[i]
        dp_prev = dp[i - 1]
        mv_i = move[i]
        for j in range(1, n + 1):
            sim = _word_pair_similarity(en, api_tokens[j - 1]["norm"])
            if sim >= 0.999:
                sub = 4.0
            elif sim >= 0.72:
                sub = 2.6 * sim
            elif sim >= 0.45:
                sub = 0.45
            else:
                sub = -2.2

            v_diag = dp_prev[j - 1] + sub
            v_up = dp_prev[j] + skip_exp
            v_left = dp_i[j - 1] - 0.55

            if v_diag >= v_up and v_diag >= v_left:
                dp_i[j] = v_diag
                mv_i[j] = 1
            elif v_up >= v_left:
                dp_i[j] = v_up
                mv_i[j] = 2
            else:
                dp_i[j] = v_left
                mv_i[j] = 3

    matches: List[Tuple[int, int]] = []
    i, j = m, n
    while i > 0 or j > 0:
        mv = move[i][j]
        if mv == 1:
            sim = _word_pair_similarity(exp_tokens[i - 1]["norm"], api_tokens[j - 1]["norm"])
            if sim >= 0.45:
                matches.append((i - 1, j - 1))
            i -= 1
            j -= 1
        elif mv == 2:
            i -= 1
        else:
            j -= 1
    matches.reverse()
    return matches


def _smooth_word_timings_for_turn(
    disp_words: List[str],
    matched_by_word: Dict[int, Tuple[float, float]],
    turn_floor: float,
    turn_ceil: float,
) -> List[Dict[str, Any]]:
    """
    Produces complete chronological per-word timings for every display word in a turn:
    - Fills isolated unmatched words by weighted interpolation between neighbors
    - Distributes zero-width forced-aligner clusters (`start == end`) cleanly within available headroom
    """
    k = len(disp_words)
    if k == 0:
        return []

    raw_intervals: List[Optional[Tuple[float, float]]] = [matched_by_word.get(idx) for idx in range(k)]

    # Check if turn has any matched words; if none, weight-distribute cleanly across [turn_floor, turn_ceil]
    if all(iv is None for iv in raw_intervals):
        weights = [max(2.0, _grapheme_char_weight(w)) for w in disp_words]
        tot_w = sum(weights) or 1.0
        span = max(0.15, turn_ceil - turn_floor)
        cur = turn_floor
        out: List[Dict[str, Any]] = []
        for idx, (dw, w) in enumerate(zip(disp_words, weights)):
            step_d = span * (w / tot_w)
            s_t = cur
            e_t = turn_ceil if idx == k - 1 else (cur + step_d)
            cur = e_t
            out.append({
                "index": idx,
                "text": dw,
                "start_sec": round(s_t, 3),
                "end_sec": round(max(s_t + 0.02, e_t), 3),
            })
        return out

    # Step 1: Interpolate any unmatched words cleanly between surrounding matched anchors
    resolved: List[Tuple[float, float]] = [(0.0, 0.0)] * k
    idx = 0
    while idx < k:
        iv = raw_intervals[idx]
        if iv is not None:
            resolved[idx] = (max(turn_floor, float(iv[0])), min(turn_ceil, max(float(iv[0]), float(iv[1]))))
            idx += 1
            continue

        run_start = idx
        while idx < k and raw_intervals[idx] is None:
            idx += 1
        run_end = idx - 1

        left_bound = turn_floor if run_start == 0 else resolved[run_start - 1][1]
        if run_end + 1 < k and raw_intervals[run_end + 1] is not None:
            right_bound = max(left_bound, min(turn_ceil, float(raw_intervals[run_end + 1][0])))
        else:
            right_bound = max(left_bound, min(turn_ceil, left_bound + 0.28 * (run_end - run_start + 1)))

        if run_start == 0 and right_bound > turn_floor + 0.35:
            # First word unmatched before a later anchor: stay tightly anchored just before next matched word
            span_est = min(right_bound - left_bound, 0.26 * (run_end - run_start + 1))
            left_bound = max(turn_floor, right_bound - span_est)

        weights = [max(2.0, _grapheme_char_weight(disp_words[wi])) for wi in range(run_start, run_end + 1)]
        tot_w = sum(weights) or 1.0
        cur = left_bound
        span = max(0.0, right_bound - left_bound)
        for offset, wi in enumerate(range(run_start, run_end + 1)):
            d = span * (weights[offset] / tot_w)
            s_t = cur
            e_t = right_bound if wi == run_end else (cur + d)
            resolved[wi] = (s_t, e_t)
            cur = e_t

    # Step 2: Expand tied / zero-width runs (start == end) from forced alignment cleanly without overlapping pauses
    out_items: List[Dict[str, Any]] = []
    idx = 0
    while idx < k:
        s_i, e_i = resolved[idx]
        if e_i - s_i >= 0.03:
            out_items.append({
                "index": idx,
                "text": disp_words[idx],
                "start_sec": round(s_i, 3),
                "end_sec": round(e_i, 3),
            })
            idx += 1
            continue

        # Collect adjacent words collapsed at essentially the same start frame (including an ending frame carrier)
        grp_start = idx
        base_t = s_i
        j = idx + 1
        while j < k and resolved[j][0] <= base_t + 0.03 and (resolved[j][1] - resolved[j][0]) < 0.03:
            j += 1

        # If the immediately following word shares the same start_t (e.g., "आ":2.72..2.72, "गए":2.72..2.72, "आइए":2.72..3.12)
        if j < k and resolved[j][0] <= base_t + 0.03 and resolved[j][1] > base_t + 0.03:
            grp_end_inclusive = j
            grp_upper = min(turn_ceil, resolved[j][1])
            next_idx = j + 1
        else:
            grp_end_inclusive = j - 1
            next_word_t = resolved[j][0] if j < k else turn_ceil
            max_tail = min(turn_ceil, next_word_t - (0.04 if j < k else 0.0))
            run_count = grp_end_inclusive - grp_start + 1
            grp_upper = max(base_t + 0.04 * run_count, min(max_tail, base_t + 0.24 * run_count))
            grp_upper = min(turn_ceil, grp_upper)
            next_idx = j

        weights = [max(2.0, _grapheme_char_weight(disp_words[wi])) for wi in range(grp_start, grp_end_inclusive + 1)]
        tot_w = sum(weights) or 1.0
        span = max(0.03 * (grp_end_inclusive - grp_start + 1), grp_upper - base_t)
        cur = base_t
        for offset, wi in enumerate(range(grp_start, grp_end_inclusive + 1)):
            d = span * (weights[offset] / tot_w)
            s_t = cur
            e_t = (base_t + span) if wi == grp_end_inclusive else (cur + d)
            out_items.append({
                "index": wi,
                "text": disp_words[wi],
                "start_sec": round(s_t, 3),
                "end_sec": round(max(s_t + 0.02, e_t), 3),
            })
            cur = e_t
        idx = next_idx

    return out_items


def build_turn_timings_from_api_words(
    turn_meta: List[Dict[str, Any]],
    api_words: Optional[List[Dict[str, Any]]],
    audio_path: Optional[str],
    total_duration: float,
) -> Optional[List[Dict[str, Any]]]:
    """
    Aligns word-level timestamps directly returned by OpenRouter (`timestamp_granularities=['word']`)
    onto sequential dialogue/narration turns, preserving real acoustic durations of inline expressions
    like [giggle], [laughing], [sigh], and [pause], and using silence-envelope snapping for leading/
    trailing non-verbal expressions.

    Returns None when API word timestamps are empty, unaligned, or collapsed so callers fall back
    seamlessly to local acoustic estimation.
    """
    if not turn_meta or not api_words:
        return None

    safe_total = max(0.1 * len(turn_meta), float(total_duration or 0.0))

    api_tokens: List[Dict[str, Any]] = []
    for w in api_words:
        if not isinstance(w, dict):
            continue
        raw_w = str(w.get("text") or w.get("word") or "").strip()
        norm_w = _normalize_align_token(raw_w)
        if not norm_w:
            continue
        try:
            s_t = max(0.0, min(safe_total, float(w.get("start", 0.0))))
            e_t = max(s_t, min(safe_total, float(w.get("end", s_t))))
        except (TypeError, ValueError):
            continue
        api_tokens.append({"text": raw_w, "norm": norm_w, "start": s_t, "end": e_t})

    if not api_tokens:
        return None

    exp_tokens: List[Dict[str, Any]] = []
    disp_words_by_turn: List[List[str]] = []
    for t_idx, meta in enumerate(turn_meta):
        for pw in meta.get("prefix_words") or []:
            pw_norm = _normalize_align_token(str(pw))
            if pw_norm:
                exp_tokens.append({"turn_idx": t_idx, "disp_idx": -1, "text": str(pw), "norm": pw_norm})

        clean_txt = str(meta.get("text") or "").strip()
        disp_words = clean_txt.split() if clean_txt else []
        disp_words_by_turn.append(disp_words)
        for d_idx, dw in enumerate(disp_words):
            for sub in _split_subwords_for_align(dw):
                sub_norm = _normalize_align_token(sub)
                if sub_norm:
                    exp_tokens.append({"turn_idx": t_idx, "disp_idx": d_idx, "text": sub, "norm": sub_norm})

    total_disp_words = sum(len(wlist) for wlist in disp_words_by_turn)
    if total_disp_words == 0 or not exp_tokens:
        return None

    pairs = _dp_align_word_tokens(exp_tokens, api_tokens)
    if not pairs:
        return None

    matched_dialogue_words: Dict[Tuple[int, int], Tuple[float, float]] = {}
    turn_prefix_ranges: Dict[int, Tuple[float, float]] = {}
    turns_with_dialogue: set[int] = set()
    matched_api_times: List[float] = []

    for exp_idx, api_idx in pairs:
        et = exp_tokens[exp_idx]
        at = api_tokens[api_idx]
        t_idx = et["turn_idx"]
        d_idx = et["disp_idx"]
        if d_idx < 0:
            prev_p = turn_prefix_ranges.get(t_idx)
            if prev_p is None:
                turn_prefix_ranges[t_idx] = (at["start"], at["end"])
            else:
                turn_prefix_ranges[t_idx] = (min(prev_p[0], at["start"]), max(prev_p[1], at["end"]))
        else:
            turns_with_dialogue.add(t_idx)
            matched_api_times.append(at["start"])
            key = (t_idx, d_idx)
            prev_w = matched_dialogue_words.get(key)
            if prev_w is None:
                matched_dialogue_words[key] = (at["start"], at["end"])
            else:
                matched_dialogue_words[key] = (min(prev_w[0], at["start"]), max(prev_w[1], at["end"]))

    matched_disp_count = len(matched_dialogue_words)
    if total_disp_words >= 4 and (matched_disp_count / total_disp_words) < 0.40:
        return None
    if len(turn_meta) > 1 and len(turns_with_dialogue) < max(1, (len(turn_meta) + 1) // 2):
        return None
    if safe_total > 1.8 and len(matched_api_times) >= 4 and (max(matched_api_times) - min(matched_api_times)) < 0.15:
        return None

    active_start, active_end, internal_silences = (
        detect_speech_envelope(audio_path, safe_total)
        if audio_path and os.path.exists(audio_path)
        else (0.0, safe_total, [])
    )

    n = len(turn_meta)
    # Precompute earliest anchor per turn so previous turns never spill into next turn's speech/prefix
    turn_raw_word_starts: List[Optional[float]] = []
    turn_raw_word_ends: List[Optional[float]] = []
    for t_idx in range(n):
        w_ivals = [matched_dialogue_words[(t_idx, di)] for di in range(len(disp_words_by_turn[t_idx])) if (t_idx, di) in matched_dialogue_words]
        turn_raw_word_starts.append(min(iv[0] for iv in w_ivals) if w_ivals else None)
        turn_raw_word_ends.append(max(iv[1] for iv in w_ivals) if w_ivals else None)

    timings: List[Dict[str, Any]] = []
    prev_end = 0.0
    for t_idx, meta in enumerate(turn_meta):
        clean_txt = str(meta.get("text") or "").strip()
        raw_txt = str(meta.get("raw_text") or clean_txt)
        disp_words = disp_words_by_turn[t_idx]
        matched_map = {
            di: matched_dialogue_words[(t_idx, di)]
            for di in range(len(disp_words))
            if (t_idx, di) in matched_dialogue_words
        }

        pref_range = turn_prefix_ranges.get(t_idx)
        turn_floor = prev_end + (0.02 if prev_end > 0.0 else 0.0)
        if pref_range is not None:
            turn_floor = max(turn_floor, pref_range[1])

        # Determine upper bound before next turn starts
        next_event = safe_total
        if t_idx + 1 < n:
            cand_events: List[float] = []
            if (t_idx + 1) in turn_prefix_ranges:
                cand_events.append(turn_prefix_ranges[t_idx + 1][0])
            if turn_raw_word_starts[t_idx + 1] is not None:
                cand_events.append(float(turn_raw_word_starts[t_idx + 1]))
            if cand_events:
                next_event = max(turn_floor + 0.12, min(cand_events) - 0.04)

        word_timings = _smooth_word_timings_for_turn(
            disp_words=disp_words,
            matched_by_word=matched_map,
            turn_floor=turn_floor,
            turn_ceil=next_event,
        )

        anchor_start = float(word_timings[0]["start_sec"]) if word_timings else turn_floor
        anchor_end = float(word_timings[-1]["end_sec"]) if word_timings else min(safe_total, anchor_start + 0.3)

        prof = estimate_turn_acoustic_profile(raw_txt, clean_txt)
        turn_start = max(turn_floor, anchor_start - 0.04)
        if prof["lead_ratio"] > 0.0 and anchor_start > turn_floor + 0.08:
            # Pull turn_start back across active leading expression audio (e.g. [giggle], [sigh])
            # stopping cleanly after the latest silence separating the prior speaker
            prior_sils = [
                (ss, se)
                for ss, se in internal_silences
                if ss >= turn_floor - 0.05 and se <= anchor_start - 0.04
            ]
            if prior_sils:
                lead_cand = max(turn_floor, prior_sils[-1][1] - 0.02)
            elif t_idx == 0 and pref_range is None:
                lead_cand = max(0.0, active_start - 0.02)
            else:
                lead_cand = anchor_start
            if anchor_start - lead_cand >= 0.08:
                turn_start = max(turn_floor, max(anchor_start - 2.4, lead_cand))

        turn_end = max(anchor_end, turn_start + 0.10)
        if prof["tail_ratio"] > 0.0 and next_event > anchor_end + 0.08:
            # Extend turn_end across active trailing expression audio (e.g. "...! [laugh]") before silence/next speaker
            after_sils = [
                (ss, se)
                for ss, se in internal_silences
                if ss >= anchor_end - 0.04 and ss <= next_event
            ]
            if after_sils:
                tail_cand = min(next_event, after_sils[0][0] + 0.02)
            elif t_idx == n - 1:
                tail_cand = min(next_event, max(anchor_end, active_end))
            else:
                tail_cand = anchor_end
            if tail_cand > turn_end + 0.06:
                turn_end = min(next_event, min(anchor_end + 2.2, tail_cand))

        turn_end = min(next_event, max(turn_start + 0.08, turn_end))
        lead_expr_sec = round(min(2.4, max(0.0, anchor_start - turn_start)), 3)
        tail_expr_sec = round(min(2.2, max(0.0, turn_end - anchor_end)), 3)
        dur = round(max(0.08, turn_end - turn_start), 3)
        prev_end = turn_end

        timings.append({
            "turn_index": t_idx,
            "slot": int(meta.get("slot", 0)),
            "bubble_type": str(meta.get("bubble_type", "speech")),
            "text": clean_txt,
            "raw_text": raw_txt,
            "start_sec": round(turn_start, 3),
            "end_sec": round(turn_end, 3),
            "duration_sec": dur,
            "lead_expr_sec": lead_expr_sec,
            "tail_expr_sec": tail_expr_sec,
            "timing_version": 2,
            "timing_source": "openrouter_words",
            "word_timings": word_timings,
        })

    return timings


def build_concatenated_turn_timings_from_api_words(
    turn_meta: List[Dict[str, Any]],
    per_turn_api_words: List[Optional[List[Dict[str, Any]]]],
    turn_audio_paths: List[str],
    raw_turn_durations: List[float],
    turn_speech_bounds: List[Tuple[float, float]],
    final_total_duration: float,
    pause_duration: float = 0.25,
) -> List[Dict[str, Any]]:
    """
    Combines per-turn OpenRouter API word timestamps across individually synthesized + concatenated
    turns (e.g. mixed pinned + unpinned scenes), shifting and scaling every word timestamp into the
    final stitched track timeline and falling back cleanly per turn when API words are unavailable.
    """
    n = min(len(turn_meta), len(raw_turn_durations), len(turn_speech_bounds))
    if n == 0:
        return []

    pauses = pause_duration * max(0, n - 1)
    raw_total = sum(raw_turn_durations[:n]) + pauses
    scale = (final_total_duration / raw_total) if (raw_total > 0 and final_total_duration > 0) else 1.0

    timings: List[Dict[str, Any]] = []
    cursor = 0.0
    for idx in range(n):
        meta = turn_meta[idx]
        t_dur = float(raw_turn_durations[idx])
        scaled_dur = t_dur * scale
        a_s, a_e = turn_speech_bounds[idx]
        words_i = per_turn_api_words[idx] if idx < len(per_turn_api_words) else None
        path_i = turn_audio_paths[idx] if idx < len(turn_audio_paths) else None

        aligned_single = (
            build_turn_timings_from_api_words([meta], words_i, path_i, t_dur)
            if words_i
            else None
        )
        if aligned_single:
            item = aligned_single[0]
            s_sec = cursor + float(item["start_sec"]) * scale
            e_sec = cursor + float(item["end_sec"]) * scale
            scaled_words = [
                {
                    **wt,
                    "start_sec": round(cursor + float(wt["start_sec"]) * scale, 3),
                    "end_sec": round(cursor + float(wt["end_sec"]) * scale, 3),
                }
                for wt in (item.get("word_timings") or [])
            ]
            timings.append({
                **item,
                "turn_index": idx,
                "start_sec": round(s_sec, 3),
                "end_sec": round(e_sec, 3),
                "duration_sec": round(max(0.05, e_sec - s_sec), 3),
                "lead_expr_sec": round(float(item.get("lead_expr_sec") or 0.0) * scale, 3),
                "tail_expr_sec": round(float(item.get("tail_expr_sec") or 0.0) * scale, 3),
                "word_timings": scaled_words,
            })
        else:
            start_sec = cursor + max(0.0, a_s) * scale
            end_sec = cursor + max(a_s + 0.05, min(t_dur, a_e)) * scale
            dur = max(0.05, end_sec - start_sec)
            clean_txt = str(meta.get("text", ""))
            raw_txt = str(meta.get("raw_text") or clean_txt)
            timings.append(
                _apply_expression_fields(
                    {
                        "turn_index": idx,
                        "slot": int(meta.get("slot", 0)),
                        "bubble_type": str(meta.get("bubble_type", "speech")),
                        "text": clean_txt,
                        "start_sec": round(start_sec, 3),
                        "end_sec": round(end_sec, 3),
                        "duration_sec": round(dur, 3),
                    },
                    dur=dur,
                    raw_text=raw_txt,
                    clean_text=clean_txt,
                )
            )
        cursor = cursor + scaled_dur + (pause_duration * scale)

    return timings


def _extract_raw_turns_for_realign(
    turn_timings: List[Dict[str, Any]],
    raw_dialogue: Optional[str],
    characters: Optional[List[Any]],
) -> List[Dict[str, Any]]:
    meta = [
        {
            "slot": int(t.get("slot", 0)),
            "bubble_type": str(t.get("bubble_type", "speech")),
            "text": str(t.get("text", "")),
            "raw_text": str(t.get("raw_text") or t.get("text") or ""),
        }
        for t in turn_timings
    ]
    if not raw_dialogue or not raw_dialogue.strip():
        return meta

    from app.core.dialogue_processor import (
        enforce_per_character_bubble_limits,
        normalize_dialogue_slots,
        parse_sequential_dialogue_turns,
    )

    norm = normalize_dialogue_slots(raw_dialogue, characters) if characters else raw_dialogue
    norm = enforce_per_character_bubble_limits(norm)
    parsed = parse_sequential_dialogue_turns(norm, characters=characters, include_narration=True)
    if len(parsed) == len(meta):
        for i, p in enumerate(parsed):
            raw_t = str(p.get("tts_text") or p.get("raw_line") or meta[i]["raw_text"])
            meta[i]["raw_text"] = raw_t
            if p.get("clean_text"):
                meta[i]["text"] = str(p["clean_text"])
    return meta


def realign_turn_timings_to_audio(
    turn_timings: Optional[List[Dict[str, Any]]],
    audio_path: Optional[str],
    total_duration: float,
    raw_dialogue: Optional[str] = None,
    characters: Optional[List[Any]] = None,
    force: bool = False,
) -> Optional[List[Dict[str, Any]]]:
    """
    Preserves v2 Checkpoint-3 extracted timings untouched (unless `force=True` or duration drifted
    badly), while automatically upgrading legacy v1 timings (where expression tags like [giggle]/
    [laughs]/[sighs] were stripped or leading/trailing silence was not snapped) using full `raw_dialogue`.
    """
    if not turn_timings or not audio_path or not os.path.exists(audio_path):
        return turn_timings

    safe_total = max(0.1, float(total_duration or 0.0))
    is_already_v2 = all(int(t.get("timing_version") or 1) >= 2 for t in turn_timings)
    last_e = float(turn_timings[-1].get("end_sec", safe_total))
    duration_mismatch = abs(last_e - safe_total) > max(1.5, 0.15 * safe_total)

    meta = _extract_raw_turns_for_realign(turn_timings, raw_dialogue=raw_dialogue, characters=characters)

    if is_already_v2 and not force and not duration_mismatch:
        # Enrich raw_text / expression fields non-destructively without moving v2 timestamps
        enriched: List[Dict[str, Any]] = []
        for t, m in zip(turn_timings, meta):
            if "lead_expr_sec" in t and t.get("raw_text"):
                enriched.append(t)
            else:
                dur = max(0.05, float(t.get("duration_sec") or (float(t.get("end_sec", 0.0)) - float(t.get("start_sec", 0.0)))))
                enriched.append(_apply_expression_fields(t, dur=dur, raw_text=m["raw_text"], clean_text=m["text"]))
        return enriched

    # If legacy turns came from turn-by-turn concatenation with real silence gaps already separating turns,
    # only recompute if onset/tail silence wasn't trimmed or adjacent turns had zero separation (`end == next_start`).
    active_start, active_end, _ = detect_speech_envelope(audio_path, safe_total)
    first_s = float(turn_timings[0].get("start_sec", 0.0))
    needs_onset_fix = first_s <= 0.08 and active_start >= 0.14
    needs_tail_fix = last_e >= safe_total - 0.08 and active_end <= safe_total - 0.16
    has_zero_gap_boundaries = len(turn_timings) > 1 and any(
        abs(float(turn_timings[i + 1].get("start_sec", 0.0)) - float(turn_timings[i].get("end_sec", 0.0))) <= 0.05
        for i in range(len(turn_timings) - 1)
    )
    has_expr_tags = any("[" in (m.get("raw_text") or "") for m in meta)

    should_realign = (
        force
        or needs_onset_fix
        or needs_tail_fix
        or duration_mismatch
        or (not is_already_v2 and (has_zero_gap_boundaries or has_expr_tags))
    )
    if not should_realign:
        return [
            _apply_expression_fields(
                t,
                dur=max(0.05, float(t.get("duration_sec") or (float(t.get("end_sec", 0.0)) - float(t.get("start_sec", 0.0))))),
                raw_text=m["raw_text"],
                clean_text=m["text"],
            )
            for t, m in zip(turn_timings, meta)
        ]

    return estimate_turn_timings_from_single_audio(meta, audio_path, safe_total)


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
