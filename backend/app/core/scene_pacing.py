import json
import re
from typing import Any, Dict, List, Optional, Tuple

from app.core.audio_tags import extract_sfx_and_clean_dialogue
from app.core.dialogue_processor import is_narration_line, parse_sequential_dialogue_turns

MAX_MERGED_TURNS = 10

_SPLIT_TRIGGER_PATTERNS = [
    re.compile(r"\b(?:door\s*bell|doorbell)\b", re.IGNORECASE),
    re.compile(r"\b(?:knock(?:s|ed|ing)?\s+(?:at|on)\s+(?:the\s+)?door)\b", re.IGNORECASE),
    re.compile(r"\b(?:goes|walks|heads|rushes|steps|moves|runs)\s+(?:over\s+)?(?:to|toward|towards|into|out(?:side)?)\b", re.IGNORECASE),
    re.compile(r"\b(?:opens?\s+(?:the\s+)?(?:front\s+|main\s+|bedroom\s+|kitchen\s+)?door)\b", re.IGNORECASE),
    re.compile(r"\b(?:steps?\s+(?:onto|into|outside)|leaves?\s+(?:the\s+)?room|enters?\s+(?:the\s+)?(?:room|hall|kitchen|balcony|office))\b", re.IGNORECASE),
    re.compile(r"\b(?:cut\s+to|meanwhile|scene\s+change|next\s+shot)\b", re.IGNORECASE),
]

_STAGE_CUE_RE = re.compile(
    r"^\s*(?:[\*\(\[]\s*[^)\]]+[\*\)\]]|ACTION\s*[:\-].+|STAGE\s*[:\-].+|CUT\s+TO\s*[:\-].+)\s*$",
    re.IGNORECASE,
)

_TRIGGER_SFX_KEYWORDS = (
    ("doorbell", "sharp apartment doorbell chime ringing"),
    ("door bell", "sharp apartment doorbell chime ringing"),
    ("knock", "firm knocking on a wooden front door"),
    ("phone ring", "loud smartphone ringing chime"),
    ("ringing", "phone or doorbell ringing sharply"),
    ("alarm", "urgent emergency alarm chiming"),
)

_ARRIVAL_SFX_KEYWORDS = (
    ("open", "wooden front door unlatching and swinging open"),
    ("creak", "wooden door creaking open slowly"),
    ("footstep", "approaching footsteps across floor"),
    ("slam", "heavy door slamming shut"),
)

_STATIC_DISQUALIFIER_RE = re.compile(
    r"\b(?:walks?\s+to|goes?\s+to|opens?\s+(?:the\s+)?door|doorbell|door\s*bell|steps?\s+out|enters?\s+|leaves?\s+|"
    r"runs?\s+to|drives?\s+|arrives?\s+|stands?\s+up\s+and|moves?\s+to|next\s+day|next\s+morning|later\s+that|meanwhile)\b",
    re.IGNORECASE,
)

_PLACE_KEYWORDS = (
    "sofa", "couch", "living room", "drawing room", "kitchen", "balcony", "bedroom",
    "hallway", "doorway", "front door", "office", "cabin", "desk", "cafe", "coffee shop",
    "restaurant", "table", "dining", "car", "corridor", "terrace", "garden", "park",
    "hospital", "clinic", "studio", "classroom", "porch", "entryway", "staircase",
)


def _char_attr(c: Any, key: str, default: Any = "") -> Any:
    return c.get(key, default) if isinstance(c, dict) else getattr(c, key, default)


def extract_raw_scenes_from_payload(
    data: Any,
    default_premise: Optional[str] = "",
) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    """
    Normalizes any user JSON script shape (list, {scenes}, {dialogues}, {dialogue}, {narrative_beats})
    into a flat list of mutable dicts plus episode metadata (title, logline, primary_setting).
    """
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except Exception:
            data = [{"dialogue": data}]

    raw_scenes: List[Dict[str, Any]] = []
    primary_setting = ""
    title = ""
    logline = ""

    if isinstance(data, list):
        has_scene_objs = any(
            isinstance(item, dict)
            and any(k in item for k in ("dialogue", "scenes", "heading", "scene_heading", "action", "visual_action", "location", "setting"))
            for item in data
        )
        if has_scene_objs:
            for item in data:
                raw_scenes.append(dict(item) if isinstance(item, dict) else {"dialogue": str(item)})
        else:
            for item in data:
                if isinstance(item, dict):
                    raw_scenes.append({
                        "dialogue": str(item.get("line", item.get("text", item))),
                        "speaker": item.get("speaker"),
                        "location": item.get("location") or item.get("setting"),
                        "sfx_prompt": item.get("sfx_prompt") or item.get("sfx"),
                    })
                else:
                    raw_scenes.append({"dialogue": str(item)})
    elif isinstance(data, dict):
        primary_setting = str(data.get("primary_setting") or data.get("setting") or data.get("background") or "").strip()
        title = str(data.get("title") or "").strip()
        logline = str(data.get("logline") or "").strip()

        if "scenes" in data and isinstance(data["scenes"], list):
            for s in data["scenes"]:
                raw_scenes.append(dict(s) if isinstance(s, dict) else {"dialogue": str(s)})
        elif "dialogues" in data and isinstance(data["dialogues"], list):
            for d in data["dialogues"]:
                if isinstance(d, dict):
                    raw_scenes.append({
                        "dialogue": str(d.get("line", d.get("text", d))),
                        "speaker": d.get("speaker"),
                        "location": d.get("location") or d.get("setting"),
                        "sfx_prompt": d.get("sfx_prompt") or d.get("sfx"),
                    })
                else:
                    raw_scenes.append({"dialogue": str(d)})
        elif "dialogue" in data:
            raw_scenes = [dict(data)]
        elif "narrative_beats" in data and isinstance(data["narrative_beats"], list):
            raw_scenes = [
                {"scene_heading": str(b), "dialogue": "S0: [calm] We move forward."}
                for b in data["narrative_beats"]
            ]
        else:
            raw_scenes = [dict(data)]

    if not raw_scenes:
        raw_scenes = [{"dialogue": "S0: [calm] The story begins."}]

    meta = {
        "title": title,
        "logline": logline or str(default_premise or "").strip(),
        "primary_setting": primary_setting,
    }
    return raw_scenes, meta


def _raw_dialogue_lines(raw_scene: Dict[str, Any]) -> List[str]:
    val = raw_scene.get("dialogue")
    if val is None:
        val = raw_scene.get("line") if raw_scene.get("line") is not None else raw_scene.get("text")
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    return [ln.strip() for ln in str(val or "").splitlines() if ln.strip()]


def _extract_location_label(raw_scene: Dict[str, Any]) -> str:
    explicit = str(
        raw_scene.get("location_anchor")
        or raw_scene.get("location")
        or raw_scene.get("setting")
        or raw_scene.get("background")
        or ""
    ).strip()
    if explicit:
        return explicit

    heading = str(raw_scene.get("scene_heading") or raw_scene.get("heading") or "").strip()
    if heading:
        cleaned = re.sub(r"^(?:Scene|Slide)\s*\d+\s*[:\-–—]?\s*", "", heading, flags=re.IGNORECASE).strip()
        cleaned = re.sub(r"\s*\(Part\s+[A-Z0-9]+\)\s*$", "", cleaned, flags=re.IGNORECASE).strip()
        return cleaned
    return ""


def _canonical_location_key(label: str) -> str:
    if not label:
        return ""
    s = label.lower().strip()
    s = re.sub(r"^(?:int\.|ext\.|int/ext\.)\s*", "", s)
    s = re.sub(r"^(?:scene|slide)\s*\d+\s*[:\-–—]?\s*", "", s)
    s = re.sub(r"\s*\(part\s+[a-z0-9]+\)\s*", " ", s)
    s = re.sub(r"[^\w\s-]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _has_meaningful_location(canon: str) -> bool:
    if not canon:
        return False
    if any(kw in canon for kw in _PLACE_KEYWORDS):
        return True
    generic_only = {
        "dramatic moment", "dramatic beat", "scene", "slide", "custom slide",
        "continuation", "moment", "prologue", "climax", "resolution",
    }
    return canon not in generic_only and len(canon.split()) >= 1 and not canon.startswith("dramatic ")


def _infer_destination_location(text: str, origin_loc: str) -> str:
    lower = (text or "").lower()
    if any(w in lower for w in ("front door", "main door", "doorbell", "door bell", "knock", "open the door", "opens door", "opens the door")):
        return "Apartment Front Doorway" if "apartment" in origin_loc.lower() else "Front Doorway"
    if "balcony" in lower:
        return "Balcony"
    if "kitchen" in lower:
        return "Kitchen"
    if "hallway" in lower or "corridor" in lower:
        return "Hallway"
    if "bedroom" in lower:
        return "Bedroom"
    if "outside" in lower or "street" in lower or "porch" in lower:
        return "Outside Entrance"
    if "office" in lower or "cabin" in lower:
        return "Office"
    return "Adjacent Area"


def _infer_split_sfx(trigger_text: str, existing_sfx: Optional[str]) -> Tuple[Optional[str], Dict[str, Any], bool]:
    """
    Returns (sfx_prompt, sfx_timing, attach_to_pre_cut_scene).
    Per approved design Option A:
    - Trigger cues causing movement (doorbell, knock, phone ring) attach to END (`after`) of Part A.
    - Arrival/action cues (door opening, creaking, footsteps) attach to START (`before`) of Part B.
    """
    lower = (trigger_text or "").lower()
    _, inline_sfx = extract_sfx_and_clean_dialogue(trigger_text or "")
    candidate = (inline_sfx[0] if inline_sfx else None) or existing_sfx
    if candidate:
        candidate = re.sub(r"^(?:sfx|sound)\s*[:\-]\s*", "", str(candidate), flags=re.IGNORECASE).strip() or None

    for kw, default_prompt in _TRIGGER_SFX_KEYWORDS:
        if kw in lower:
            return (candidate or default_prompt), {
                "mode": "after",
                "gap_sec": 0.4,
                "insert_pause": True,
                "volume": 0.85,
            }, True

    for kw, default_prompt in _ARRIVAL_SFX_KEYWORDS:
        if kw in lower:
            return (candidate or default_prompt), {
                "mode": "before",
                "gap_sec": 0.6,
                "insert_pause": True,
                "volume": 0.85,
            }, False

    if existing_sfx:
        return existing_sfx, {"mode": "after", "gap_sec": 0.5, "insert_pause": True, "volume": 0.85}, True
    return None, {}, True


def _is_opening_or_silent_scene(scene_dict: Dict[str, Any], is_first: bool) -> bool:
    if not is_first:
        return False
    lines = _raw_dialogue_lines(scene_dict)
    if not lines:
        return True
    speaker = str(scene_dict.get("speaker") or "").strip().lower()
    heading = str(scene_dict.get("scene_heading") or scene_dict.get("heading") or "").lower()
    if speaker in ("narrator", "narration", "voiceover", "visual opening"):
        return True
    if any(k in heading for k in ("opening narration", "visual opening", "no dialogue", "establishing")):
        return True
    if all(is_narration_line(ln) for ln in lines):
        return True
    return False


def _detect_speaker_tokens(raw_scene: Dict[str, Any], characters: List[Any]) -> List[str]:
    explicit = raw_scene.get("featured_character_names")
    if isinstance(explicit, list) and explicit:
        return sorted({str(n).strip().lower() for n in explicit if str(n).strip()})

    lines = _raw_dialogue_lines(raw_scene)
    found = set()
    char_names = [str(_char_attr(c, "name", "")).strip() for c in characters if _char_attr(c, "name", "")]
    for ln in lines:
        m = re.match(r"^([^:\[\(]+)\s*:\s*", ln)
        if m:
            prefix = m.group(1).strip().lower()
            s_m = re.match(r"^s(\d+)$", prefix)
            if s_m:
                slot = int(s_m.group(1))
                matched_c = next((c for c in characters if int(_char_attr(c, "speaker_slot", -1)) == slot), None)
                found.add(str(_char_attr(matched_c, "name", prefix)).lower() if matched_c else prefix)
            else:
                found.add(prefix)
        for cname in char_names:
            if re.search(rf"\b{re.escape(cname)}\b", ln, re.IGNORECASE):
                found.add(cname.lower())

    if not found and raw_scene.get("speaker"):
        for part in re.split(r"\s*&\s*|,", str(raw_scene["speaker"])):
            if part.strip():
                found.add(part.strip().lower())
    return sorted(found)


def _count_turns(dialogue_text: str) -> int:
    if not dialogue_text or not dialogue_text.strip():
        return 0
    parsed = parse_sequential_dialogue_turns(dialogue_text, include_narration=True)
    if parsed:
        return len(parsed)
    return len([ln for ln in dialogue_text.splitlines() if ln.strip()])


def split_raw_scene_by_visual_shots(
    raw_scene: Dict[str, Any],
    orig_num: int,
    default_origin_location: str = "",
) -> List[Dict[str, Any]]:
    """
    Splits a single raw scene into multiple scenes whenever two or more visually distinct
    camera shots / location changes / doorway movements are present.
    Returns a list of scene dicts annotated with `_pace_meta`.
    """
    # 1. Explicit pre-supplied shots array inside a scene object
    explicit_shots = raw_scene.get("shots")
    if isinstance(explicit_shots, list) and len(explicit_shots) >= 2:
        parts: List[Dict[str, Any]] = []
        for s_idx, shot in enumerate(explicit_shots, start=1):
            shot_dict = dict(shot) if isinstance(shot, dict) else {"dialogue": str(shot)}
            loc = _extract_location_label(shot_dict) or _extract_location_label(raw_scene) or default_origin_location or f"Shot {s_idx}"
            shot_dict.setdefault("location_anchor", loc)
            shot_dict["_pace_meta"] = {
                "pace_action": "split",
                "source_scene_numbers": [orig_num],
                "pace_reason": f"Split from Scene {orig_num} into distinct visual shot ({loc}).",
                "location_anchor": loc,
            }
            parts.append(shot_dict)
        return parts

    lines = _raw_dialogue_lines(raw_scene)
    origin_loc = _extract_location_label(raw_scene) or default_origin_location or "Primary Room"

    # 2. Check for slash-separated multi-location heading (e.g., "Sofa / Front Doorway")
    heading_raw = str(raw_scene.get("scene_heading") or raw_scene.get("heading") or "")
    heading_parts = [p.strip() for p in re.split(r"\s*(?:/|->|→| then )\s*", re.sub(r"^(?:Scene|Slide)\s*\d+\s*[:\-–—]?\s*", "", heading_raw, flags=re.IGNORECASE)) if p.strip()]

    # Find transition index inside dialogue lines
    split_line_idx: Optional[int] = None
    trigger_context_parts: List[str] = []
    has_dialogue_before = False
    for idx, ln in enumerate(lines):
        _, extracted_sfx = extract_sfx_and_clean_dialogue(ln)
        is_stage = bool(_STAGE_CUE_RE.match(ln)) or bool(extracted_sfx and not re.sub(r"\[[^\]]+\]", "", ln).strip())
        matches_trigger = any(p.search(ln) for p in _SPLIT_TRIGGER_PATTERNS)

        if is_stage and (matches_trigger or extracted_sfx):
            trigger_context_parts.append(ln)
            if has_dialogue_before or idx > 0:
                if split_line_idx is None:
                    split_line_idx = idx
                # Keep scanning consecutive stage lines so action + SFX combine into trigger context
                if idx + 1 < len(lines) and _STAGE_CUE_RE.match(lines[idx + 1]):
                    continue
                break
        elif matches_trigger and has_dialogue_before:
            trigger_context_parts.append(ln)
            # Dialogue itself reacts to trigger / announces moving to open door
            lower_ln = ln.lower()
            if any(w in lower_ln for w in ("opens the door", "at the door", "who's there", "who is it", "stepped outside", "come in")) and idx + 1 <= len(lines):
                split_line_idx = idx
                break
            if idx + 1 < len(lines):
                split_line_idx = idx + 1
                break
            split_line_idx = idx
            break

        if not is_stage and ln.strip():
            has_dialogue_before = True

    trigger_context = " ".join(trigger_context_parts).strip()

    # Also check action / visual_action / scene_description / heading for two-shot narrative when lines >= 2
    action_blob = " ".join(
        str(raw_scene.get(k) or "")
        for k in ("action", "visual_action", "scene_description", "description", "beat", "scene_heading", "heading")
    ).strip()

    if split_line_idx is None and len(lines) >= 2 and any(p.search(action_blob) for p in _SPLIT_TRIGGER_PATTERNS):
        # Partition lines dynamically at trigger/reaction clue or cleanly around midpoint if action describes two shots
        dialogue_transition_re = re.compile(
            r"\b(?:door\s*bell|doorbell|door|bell|knock|ring|coming|who\s+is\s+it|who's\s+there|outside|balcony|kitchen|open|check)\b",
            re.IGNORECASE,
        )
        for idx, ln in enumerate(lines):
            if idx >= 1 and (any(p.search(ln) for p in _SPLIT_TRIGGER_PATTERNS) or dialogue_transition_re.search(ln)):
                split_line_idx = idx
                trigger_context = action_blob + " " + ln
                break
        if split_line_idx is None and (len(heading_parts) >= 2 or re.search(r"\b(?:doorbell|door\s*bell|opens?\s+(?:the\s+)?door|walks?\s+to)\b", action_blob, re.IGNORECASE)):
            split_line_idx = max(1, len(lines) // 2)
            trigger_context = action_blob

    if split_line_idx is None:
        base = dict(raw_scene)
        base.setdefault("location_anchor", origin_loc)
        base["_pace_meta"] = {
            "pace_action": "kept",
            "source_scene_numbers": [orig_num],
            "pace_reason": "",
            "location_anchor": origin_loc,
        }
        return [base]

    # Build Part A and Part B cleanly without dropping spoken dialogue lines
    pre_lines: List[str] = []
    post_lines: List[str] = []
    for idx, ln in enumerate(lines):
        is_pure_stage = bool(_STAGE_CUE_RE.match(ln))
        if is_pure_stage:
            # Stage cues / [SFX: ...] / *walks to open door* guide visual shot & SFX rather than spoken speech bubbles
            continue
        if idx < split_line_idx:
            pre_lines.append(ln)
        else:
            post_lines.append(ln)

    dest_loc = heading_parts[1] if len(heading_parts) >= 2 else _infer_destination_location(trigger_context or action_blob, origin_loc)
    start_loc = heading_parts[0] if len(heading_parts) >= 2 else origin_loc

    # Avoid empty Part A or Part B dialogue when splitting dialogue across two visual states
    if not pre_lines and len(post_lines) >= 2:
        pre_lines.append(post_lines.pop(0))

    sfx_prompt, sfx_timing, attach_pre = _infer_split_sfx(
        trigger_context or action_blob,
        raw_scene.get("sfx_prompt") or raw_scene.get("sfx"),
    )

    part_a = dict(raw_scene)
    part_a["scene_heading"] = f"{start_loc} (Before Transition)" if start_loc else f"Scene {orig_num} (Part A)"
    part_a["location_anchor"] = start_loc
    part_a["dialogue"] = "\n".join(pre_lines)
    part_a["image_prompt"] = ""  # Re-derive dedicated image prompt for Part A shot
    part_a["sfx_prompt"] = sfx_prompt if attach_pre else None
    part_a["sfx_duration"] = float(raw_scene.get("sfx_duration") or 2.5) if (sfx_prompt and attach_pre) else None
    part_a["sfx_timing"] = sfx_timing if (sfx_prompt and attach_pre) else None
    part_a["_pace_meta"] = {
        "pace_action": "split",
        "source_scene_numbers": [orig_num],
        "pace_reason": f"Split from Scene {orig_num}: framing {start_loc} before movement to {dest_loc}.",
        "location_anchor": start_loc,
        "visual_shot": f"Initial shot framed in {start_loc} matching opening dialogue before transition to {dest_loc}.",
    }

    part_b = dict(raw_scene)
    part_b["scene_heading"] = f"{dest_loc}" if dest_loc else f"Scene {orig_num} (Part B)"
    part_b["location_anchor"] = dest_loc
    part_b["dialogue"] = "\n".join(post_lines) if post_lines else ""
    part_b["image_prompt"] = ""  # Re-derive dedicated image prompt for Part B shot
    part_b["sfx_prompt"] = sfx_prompt if (sfx_prompt and not attach_pre) else None
    part_b["sfx_duration"] = float(raw_scene.get("sfx_duration") or 2.5) if (sfx_prompt and not attach_pre) else None
    part_b["sfx_timing"] = sfx_timing if (sfx_prompt and not attach_pre) else None
    part_b["_pace_meta"] = {
        "pace_action": "split",
        "source_scene_numbers": [orig_num],
        "pace_reason": f"Split from Scene {orig_num}: camera cuts to {dest_loc} as character moves/reacts.",
        "location_anchor": dest_loc,
        "visual_shot": f"New camera composition in {dest_loc} matching the action ({trigger_context[:90] or dest_loc}).",
    }
    if not part_b["dialogue"]:
        part_b["dialogue"] = "NARRATOR: [tense] Stepping over to answer, the moment shifts in an instant."
        part_b["speaker"] = "Narrator"

    # Recurse/check only once; clean 2-way split satisfies visual continuity without over-fragmentation
    return [part_a, part_b]


def merge_adjacent_static_scenes(
    scene_dicts: List[Dict[str, Any]],
    characters: List[Any],
    max_merged_turns: int = MAX_MERGED_TURNS,
) -> List[Dict[str, Any]]:
    """
    Merges consecutive scenes that share the same physical location, framing, and cast
    with zero movement/visual change, combining their sequential turns and shifting any
    second-scene SFX cleanly into a `between` placement cue.
    """
    if len(scene_dicts) <= 1:
        return scene_dicts

    merged_list: List[Dict[str, Any]] = []

    for idx, nxt in enumerate(scene_dicts):
        if not merged_list:
            merged_list.append(dict(nxt))
            continue

        cur = merged_list[-1]
        is_first_overall = (len(merged_list) == 1)

        # Guardrail 1: Protect Opening Narration / Visual Opening Scene 1
        if is_first_overall and _is_opening_or_silent_scene(cur, is_first=True):
            merged_list.append(dict(nxt))
            continue

        # Guardrail 2: Must share explicit meaningful location anchor
        loc_a = _canonical_location_key(_extract_location_label(cur))
        loc_b = _canonical_location_key(_extract_location_label(nxt))
        if not (_has_meaningful_location(loc_a) and _has_meaningful_location(loc_b) and loc_a == loc_b):
            merged_list.append(dict(nxt))
            continue

        # Guardrail 3: Reject if either contains movement / doorway / time-jump cues
        blob_a = " ".join([
            str(cur.get("scene_heading") or ""),
            str(cur.get("action") or ""),
            str(cur.get("visual_action") or ""),
            "\n".join(_raw_dialogue_lines(cur)[-1:]),
        ])
        blob_b = " ".join([
            str(nxt.get("scene_heading") or ""),
            str(nxt.get("action") or ""),
            str(nxt.get("visual_action") or ""),
            "\n".join(_raw_dialogue_lines(nxt)),
        ])
        if _STATIC_DISQUALIFIER_RE.search(blob_a) or _STATIC_DISQUALIFIER_RE.search(blob_b):
            merged_list.append(dict(nxt))
            continue

        # Guardrail 4: Reject if custom distinct image_prompt differs significantly (explicit user artwork direction)
        img_a = str(cur.get("image_prompt") or "").strip()
        img_b = str(nxt.get("image_prompt") or "").strip()
        if img_a and img_b and img_a.lower() != img_b.lower():
            merged_list.append(dict(nxt))
            continue

        # Guardrail 5: Characters / speaker sets must match cleanly
        chars_a = _detect_speaker_tokens(cur, characters)
        chars_b = _detect_speaker_tokens(nxt, characters)
        if chars_a and chars_b and set(chars_a) != set(chars_b):
            merged_list.append(dict(nxt))
            continue

        # Guardrail 6: Combined dialogue turn cap
        dlg_a = "\n".join(_raw_dialogue_lines(cur))
        dlg_b = "\n".join(_raw_dialogue_lines(nxt))
        turns_a = _count_turns(dlg_a)
        turns_b = _count_turns(dlg_b)
        if turns_a == 0 or turns_b == 0 or (turns_a + turns_b) > max_merged_turns:
            merged_list.append(dict(nxt))
            continue

        # Guardrail 7: SFX collision check (at most 1 non-empty SFX in merged pair)
        sfx_a = str(cur.get("sfx_prompt") or "").strip() or None
        sfx_b = str(nxt.get("sfx_prompt") or "").strip() or None
        if sfx_a and sfx_b and sfx_a.lower() != sfx_b.lower():
            merged_list.append(dict(nxt))
            continue

        # Merge nxt cleanly into cur!
        combined_dialogue = f"{dlg_a}\n{dlg_b}".strip()
        cur["dialogue"] = combined_dialogue
        if not sfx_a and sfx_b:
            cur["sfx_prompt"] = sfx_b
            cur["sfx_duration"] = nxt.get("sfx_duration") or 2.5
            # Next scene's SFX sits cleanly BETWEEN end of cur's last turn and start of nxt's first turn
            cur["sfx_timing"] = {
                "mode": "between",
                "after_turn_index": max(0, turns_a - 1),
                "gap_sec": 1.0,
                "insert_pause": True,
                "volume": 0.85,
            }

        prev_meta = cur.get("_pace_meta") or {"source_scene_numbers": [idx]}
        next_meta = nxt.get("_pace_meta") or {"source_scene_numbers": [idx + 1]}
        combined_sources = sorted(set((prev_meta.get("source_scene_numbers") or []) + (next_meta.get("source_scene_numbers") or [])))
        pretty_loc = _extract_location_label(cur) or "Same Setting"
        src_desc = ", ".join(str(n) for n in combined_sources)
        cur["_pace_meta"] = {
            "pace_action": "merged",
            "source_scene_numbers": combined_sources,
            "pace_reason": f"Merged static consecutive Scenes {src_desc} sharing '{pretty_loc}' with no movement.",
            "location_anchor": pretty_loc,
            "visual_shot": prev_meta.get("visual_shot") or f"Continuous static framing in {pretty_loc} supporting multi-turn conversation.",
        }

    return merged_list


def smart_pace_raw_scenes(
    raw_scenes: List[Dict[str, Any]],
    characters: List[Any],
    primary_setting: str = "",
    smart_pace: bool = True,
    max_merged_turns: int = MAX_MERGED_TURNS,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """
    Runs deterministic Visual Shot Pacing across raw scenes:
    1. Splits single scenes containing distinct camera/location transitions (unless smart_pace=False).
    2. Merges consecutive static same-location scenes with no movement (unless smart_pace=False).
    Returns (paced_raw_scenes, scene_plans, optimization_summary).
    """
    original_count = len(raw_scenes)

    if not smart_pace:
        plans: List[Dict[str, Any]] = []
        kept: List[Dict[str, Any]] = []
        for idx, rs in enumerate(raw_scenes, start=1):
            d = dict(rs)
            loc = _extract_location_label(d) or primary_setting or f"Scene {idx}"
            dlg = "\n".join(_raw_dialogue_lines(d))
            kept.append(d)
            plans.append({
                "scene_number": idx,
                "beat": str(d.get("scene_heading") or d.get("heading") or f"Scene {idx}: {loc}"),
                "location_anchor": loc,
                "visual_shot": str(d.get("visual_action") or d.get("action") or f"Single shot framed in {loc}."),
                "pace_action": "kept",
                "source_scene_numbers": [idx],
                "pace_reason": "",
                "dialogue_slice": dlg,
                "sfx_prompt": d.get("sfx_prompt") or d.get("sfx"),
                "sfx_timing": d.get("sfx_timing") if isinstance(d.get("sfx_timing"), dict) else None,
            })
        return kept, plans, {
            "original_scene_count": original_count,
            "optimized_scene_count": original_count,
            "split_count": 0,
            "merged_count": 0,
            "notes": [],
        }

    # Pass 1: Split multi-shot scenes
    expanded: List[Dict[str, Any]] = []
    split_events = 0
    for idx, rs in enumerate(raw_scenes, start=1):
        origin_loc = _extract_location_label(rs) or primary_setting
        pieces = split_raw_scene_by_visual_shots(rs, orig_num=idx, default_origin_location=origin_loc)
        if len(pieces) > 1:
            split_events += 1
        expanded.extend(pieces)

    # Pass 2: Merge adjacent static same-background scenes
    pre_merge_len = len(expanded)
    final_scenes = merge_adjacent_static_scenes(expanded, characters=characters, max_merged_turns=max_merged_turns)
    merged_events = sum(1 for sc in final_scenes if (sc.get("_pace_meta") or {}).get("pace_action") == "merged")
    notes: List[str] = []

    scene_plans: List[Dict[str, Any]] = []
    for final_idx, sc in enumerate(final_scenes, start=1):
        meta = sc.pop("_pace_meta", None) or {}
        action = meta.get("pace_action", "kept")
        reason = meta.get("pace_reason", "")
        if reason:
            notes.append(reason)
        loc = meta.get("location_anchor") or _extract_location_label(sc) or f"Slide {final_idx}"
        dlg = "\n".join(_raw_dialogue_lines(sc))
        heading = str(sc.get("scene_heading") or sc.get("heading") or f"Scene {final_idx}: {loc}")
        sc["scene_number"] = final_idx

        scene_plans.append({
            "scene_number": final_idx,
            "beat": heading if heading.lower().startswith("scene") else f"Scene {final_idx}: {heading}",
            "location_anchor": loc,
            "visual_shot": meta.get("visual_shot") or str(sc.get("visual_action") or sc.get("action") or f"Photorealistic 9:16 framing in {loc}."),
            "pace_action": action,
            "source_scene_numbers": meta.get("source_scene_numbers") or [final_idx],
            "pace_reason": reason,
            "dialogue_slice": dlg,
            "sfx_prompt": sc.get("sfx_prompt") or sc.get("sfx"),
            "sfx_timing": sc.get("sfx_timing") if isinstance(sc.get("sfx_timing"), dict) else None,
        })

    # Recompute split_count accurately when merges didn't overwrite it, counting split sources
    summary = {
        "original_scene_count": original_count,
        "optimized_scene_count": len(final_scenes),
        "split_count": split_events,
        "merged_count": merged_events if pre_merge_len > len(final_scenes) else 0,
        "notes": notes,
    }
    return final_scenes, scene_plans, summary
