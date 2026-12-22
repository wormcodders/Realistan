import re
import logging
from typing import List, Dict, Any, Optional, Tuple

logger = logging.getLogger("DialogueProcessor")

EMOTION_EXPRESSION_MAP = {
    # Core Emotions
    "confident": "confident, self-assured facial expression with a charismatic slight smile",
    "hesitant": "hesitant, contemplative expression with searching discerning eyes",
    "surprised": "surprised wide-eyed expression with raised eyebrows and slightly parted lips",
    "worried": "worried, concerned expression with a subtly furrowed brow",
    "tense": "tense, alert expression with tight focused jaw and watchful eyes",
    "urgent": "urgent, intense expression with sharp focused gaze",
    "amused": "amused expression with a playful warm smile and crinkling eyes",
    "happy": "warm joyful expression with a bright genuine smile",
    "excited": "bright excited expression with wide lively eyes and an eager smile",
    "excitement": "bright excited expression with wide lively eyes and an eager smile",
    "excitment": "bright excited expression with wide lively eyes and an eager smile",
    "giggle": "playful joyful expression with a charming light giggle and sparkling eyes",
    "giggles": "playful joyful expression with a charming light giggle and sparkling eyes",
    "giggling": "playful joyful expression with a charming light giggle and sparkling eyes",
    "playful": "playful, animated expression with warm amused eyes",
    "cheerful": "cheerful, radiant expression with a bright welcoming smile",
    "sad": "melancholic, sorrowful expression with downcast gentle eyes",
    "angry": "stern, fierce expression with tight lips and intense stare",
    "calm": "calm, relaxed and serene facial expression",
    "nervous": "nervous, uneasy expression with cautious apprehensive eyes",
    "scared": "startled, fearful wide-eyed expression",
    "disappointed": "disappointed, crestfallen facial expression",
    "relieved": "relieved, softened expression with relaxed shoulders",
    "somber": "somber, grave expression with solemn eyes",
    "frustrated": "frustrated, exasperated expression with clenched jaw",
    "curious": "curious, intrigued expression with head slightly tilted",
    "sarcastic": "sarcastic smirking expression with one slightly raised eyebrow",
    # Vocal delivery & paralanguage
    "whisper": "subdued, secretive expression speaking with quiet focused intensity",
    "thought": "deep in thought, reflective introspective gaze looking slightly away in inner contemplation",
    "thinking": "contemplative thinking expression with reflective, introspective eyes",
    "internal": "pensive inner monologue expression",
    "inner voice": "introspective contemplative expression",
    "chuckles": "chuckling, amused expression with warm mirth",
    "laughs": "laughing expression with genuine open smile",
    "winks": "charming playful winking expression with a confident grin",
    "sighs": "wistful, weary expression with a gentle exhale",
    "gasps": "gasping in mild astonishment with wide eyes and parted lips",
    "trembling": "vulnerable, emotionally trembling facial expression",
    "panting": "breathless, energetic expression",
    "welcoming": "warm welcoming expression with an open hospitable smile",
    "affectionately": "affectionate, loving expression with soft warm eyes",
    "tenderly": "tender, gentle expression with caring affectionate eyes",
    "nostalgic": "nostalgic, wistful expression filled with fond memories",
    "melancholic": "melancholic, reflective expression with heavy sorrowful eyes",
    "annoyed": "mildly annoyed expression with narrowed eyes and pursed lips",
    "wistful": "wistful, longing expression with dreamy gentle eyes",
    "proud": "proud, beaming expression with lifted chin and warm smile",
    "sheepish": "sheepish, slightly embarrassed expression with a shy apologetic smile",
    "hopeful": "hopeful, lifted expression with bright optimistic eyes",
    "concerned": "concerned, attentive expression with empathetic furrowed brow",
    "stern": "stern, serious expression with firm unyielding gaze",
    "smiling": "warm expressive smile with bright friendly eyes",
}

def resolve_character_gender(character: Any) -> str:
    """
    Resolves a character's voice/gender descriptor (e.g., 'Indian Woman', 'Indian Man', 'Young Boy')
    for OpenRouter TTS input formatting:
    1. Uses explicit character.gender if provided.
    2. Otherwise infers from character.description (e.g. 'Indian woman in her 30s' -> 'Indian Woman').
    3. Falls back to pronouns in description or character.name.
    """
    if character is None:
        return "Speaker"

    is_dict = isinstance(character, dict)
    raw_gender = (character.get("gender") if is_dict else getattr(character, "gender", "")) or ""
    if raw_gender.strip():
        return raw_gender.strip()

    desc = (character.get("description") if is_dict else getattr(character, "description", "")) or ""
    name = (character.get("name") if is_dict else getattr(character, "name", "")) or ""

    # Look for explicit nationality/age + gender descriptor in visual/personality description
    gender_pattern = re.compile(
        r"\b(?:(?:elderly|old|young|middle-aged|teenage|adult)\s+)?"
        r"(?:(?:indian|american|british|asian|european|african|japanese|korean|chinese|spanish|french|italian|arab|russian|latina|latino)\s+)?"
        r"(woman|man|girl|boy|female|male|lady|gentleman)\b",
        re.IGNORECASE
    )
    match = gender_pattern.search(desc)
    if match:
        matched = re.sub(r"\s+", " ", match.group(0)).strip()
        # Normalize 'female'/'male' to 'Woman'/'Man' if standalone, or preserve multi-word descriptor
        lower_m = matched.lower()
        if lower_m == "female":
            return "Woman"
        if lower_m == "male":
            return "Man"
        return " ".join(w.capitalize() for w in matched.split())

    # Pronoun fallback in description
    if re.search(r"\b(she|her|hers)\b", desc, re.IGNORECASE):
        return "Woman"
    if re.search(r"\b(he|him|his)\b", desc, re.IGNORECASE):
        return "Man"

    return name.strip() or "Speaker"

_TAG_CONNECTOR_WORDS = {"and", "or", "with", "in", "of", "the", "a", "an", "to", "for", "at", "but"}


def _heal_outside_brackets(match: re.Match) -> str:
    if match.group(1) is not None:
        return match.group(1)
    return f"{match.group(2)}[{match.group(3)}]"


def _split_comma_bracket_tags(match: re.Match) -> str:
    inner = match.group(1).strip()
    if "," not in inner:
        return match.group(0)
    parts = [p.strip() for p in inner.split(",")]
    if not all(parts):
        return match.group(0)
    for part in parts:
        words = re.findall(r"[a-zA-Z_]+", part.lower())
        if not words or len(words) > 3 or any(w in _TAG_CONNECTOR_WORDS for w in words):
            return match.group(0)
    return " ".join(f"[{p}]" for p in parts)


def repair_missing_tag_brackets(text: str) -> str:
    """
    Repairs malformed emotion/expression brackets while formatting stacked tags cleanly:
    1. Heals malformed nested tags like '[surprised, [happy]' -> '[surprised] [happy]'.
    2. Auto-heals missing opening '[' outside existing brackets (e.g., 'confident]' -> '[confident]').
    3. Splits comma-separated emotion pairs like '[surprised, happy]' -> '[surprised] [happy]'.
    """
    if not text:
        return text

    healed = text
    prev = None
    while prev != healed:
        prev = healed
        healed = re.sub(r'\[([^\[\]]+?)\s*,\s*\[([^\[\]]+?)\]', r'[\1] [\2]', healed)

    healed = re.sub(
        r'(\[[^\]]*\])|(^|[\s:])([a-zA-Z_]+(?:\s*,\s*[a-zA-Z_]+)*)\]',
        _heal_outside_brackets,
        healed,
    )
    healed = re.sub(r'\[([^\[\]]+)\]', _split_comma_bracket_tags, healed)
    healed = re.sub(r'\]\s*\[', '] [', healed)
    return healed

_NARRATOR_PREFIX_RE = re.compile(r"^(?:NARRATOR|NARRATION|VOICEOVER)\s*[:\-]\s*(.*)$", re.IGNORECASE)
_NARRATOR_TAG_RE = re.compile(r"\[(?:narration|narrator|voiceover)\]", re.IGNORECASE)


def is_narration_line(line: str) -> bool:
    """Returns True when a dialogue line represents voiceover narration rather than a character bubble."""
    if not line or not line.strip():
        return False
    stripped = line.strip()
    return bool(_NARRATOR_PREFIX_RE.match(stripped) or _NARRATOR_TAG_RE.search(stripped))


def split_narration_and_dialogue(dialogue: str) -> Tuple[List[str], str]:
    """
    Separates opening/storyteller NARRATOR lines from spoken/thought character lines.
    Returns (narration_texts_without_prefix, character_only_dialogue_str).
    """
    if not dialogue or not dialogue.strip():
        return [], ""

    narration_lines: List[str] = []
    char_lines: List[str] = []

    for raw_line in dialogue.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if is_narration_line(line):
            m = _NARRATOR_PREFIX_RE.match(line)
            body = m.group(1).strip() if m else line
            # Strip stray slot prefix if e.g. 'S0: [narration] ...'
            body = re.sub(r"^S\d+\s*[:\-]\s*", "", body).strip()
            if body:
                narration_lines.append(body)
        else:
            char_lines.append(line)

    return narration_lines, "\n".join(char_lines)


def is_narration_scene(dialogue: str, speaker: str = "") -> bool:
    """Returns True when a slide consists exclusively of narrator voiceover (no character dialogue)."""
    if not dialogue or not dialogue.strip():
        return False
    narration_lines, char_dialogue = split_narration_and_dialogue(dialogue)
    if narration_lines and not char_dialogue:
        return True
    if not char_dialogue and (speaker or "").strip().lower() in ("narrator", "narration", "voiceover", "storyteller"):
        return True
    return False


def normalize_dialogue_slots(
    dialogue: str,
    characters: List[Any],
    featured: Optional[List[str]] = None
) -> str:
    """
    Normalizes multi-character dialogue so character-to-slot binding is strictly preserved across all scenes:
    - If a character is assigned speaker_slot 0 (e.g. Veena), they are ALWAYS S0 across all scenes.
    - If a character is assigned speaker_slot 1 (e.g. Ramesh), they are ALWAYS S1 across all scenes.
    - If S1 speaks first in Scene 2 and S0 speaks second, the chronological sequence is preserved:
        S1: [confident] Ramesh dialogue
        S0: [hesitant] Veena dialogue
    - Recognizes lines starting with character names (e.g., 'Ramesh:', 'Veena:', '@ramesh:'),
      maps them to their assigned speaker_slot, strips the name prefix, and formats as 'S{slot}: ...'.
    - Corrects any LLM hallucinated slots where the speaker name does not match the slot number.
    - Auto-heals missing opening '[' brackets on emotion and delivery tags.
    """
    if not dialogue or not dialogue.strip():
        return ""

    dialogue = repair_missing_tag_brackets(dialogue)

    # Build character lookup maps
    name_to_slot: Dict[str, int] = {}
    tag_to_slot: Dict[str, int] = {}
    slot_to_char: Dict[int, Any] = {}
    gender_to_slots: Dict[str, List[int]] = {}

    for c in characters:
        slot = getattr(c, "speaker_slot", None) if not isinstance(c, dict) else c.get("speaker_slot")
        name = getattr(c, "name", None) if not isinstance(c, dict) else c.get("name")
        tag = getattr(c, "tag", None) if not isinstance(c, dict) else c.get("tag")
        raw_gender = getattr(c, "gender", None) if not isinstance(c, dict) else c.get("gender")

        if slot is not None and name:
            name_to_slot[name.lower().strip()] = int(slot)
            slot_to_char[int(slot)] = c
        if slot is not None and tag:
            tag_to_slot[tag.lower().strip()] = int(slot)
        if slot is not None:
            resolved_g = (raw_gender or "").strip() or resolve_character_gender(c)
            if resolved_g:
                gender_to_slots.setdefault(resolved_g.lower().strip(), []).append(int(slot))

    lines = [l.strip() for l in dialogue.splitlines() if l.strip()]
    normalized_lines = []

    for l_idx, line in enumerate(lines):
        matched_slot: Optional[int] = None
        content = line

        # 0. Dedicated opening/storyteller NARRATOR line (separate from cast S0..S3 slots)
        narr_m = _NARRATOR_PREFIX_RE.match(line)
        if narr_m or _NARRATOR_TAG_RE.search(line):
            narr_body = narr_m.group(1).strip() if narr_m else re.sub(r"^S\d+\s*[:\-]\s*", "", line).strip()
            normalized_lines.append(f"NARRATOR: {narr_body}" if narr_body else "NARRATOR:")
            continue

        # 1. Check if line starts with 'S{digit}: ...' or 'S{digit} (Name): ...'
        s_match = re.match(r"^S(\d+)(?:\s*[\(\[][^:\)\]]+[\)\]])?\s*[:\-]\s*(.*)$", line)
        if s_match:
            cand_slot = int(s_match.group(1))
            rest = s_match.group(2).strip()

            # Check if rest starts with a character name e.g. 'Ramesh: ...' or '(Ramesh): ...'
            matched_name = None
            for name_str, assigned_slot in sorted(name_to_slot.items(), key=lambda x: len(x[0]), reverse=True):
                prefix_pat = rf"^(?:[\(\[]\s*@?{re.escape(name_str)}\s*[\)\]]|@?{re.escape(name_str)})\s*[:\-]\s*(.*)$"
                pm = re.match(prefix_pat, rest, re.IGNORECASE)
                if pm:
                    matched_slot = assigned_slot
                    content = pm.group(1).strip()
                    matched_name = name_str
                    break

            if matched_name is None:
                matched_slot = cand_slot
                content = rest
                # Also strip redundant gender prefix if present (e.g. 'S0: Indian Woman : ...')
                for g_str in sorted(gender_to_slots.keys(), key=len, reverse=True):
                    g_pat = rf"^(?:[\(\[]\s*{re.escape(g_str)}\s*[\)\]]|{re.escape(g_str)})\s*[:\-]\s*(.*)$"
                    gm = re.match(g_pat, content, re.IGNORECASE)
                    if gm:
                        content = gm.group(1).strip()
                        break

        # 2. Check if line starts directly with 'CharacterName: ...' or '(CharacterName): ...'
        if matched_slot is None:
            for name_str, assigned_slot in sorted(name_to_slot.items(), key=lambda x: len(x[0]), reverse=True):
                pat = rf"^(?:[\(\[]\s*@?{re.escape(name_str)}\s*[\)\]]|@?{re.escape(name_str)})\s*[:\-]\s*(.*)$"
                m = re.match(pat, line, re.IGNORECASE)
                if m:
                    matched_slot = assigned_slot
                    content = m.group(1).strip()
                    break

        # 2b. Check if line starts directly with character gender prefix e.g. 'Indian Woman : ...'
        if matched_slot is None:
            for g_str, g_slots in sorted(gender_to_slots.items(), key=lambda x: len(x[0]), reverse=True):
                pat = rf"^(?:[\(\[]\s*{re.escape(g_str)}\s*[\)\]]|{re.escape(g_str)})\s*[:\-]\s*(.*)$"
                m = re.match(pat, line, re.IGNORECASE)
                if m:
                    if len(g_slots) == 1:
                        matched_slot = g_slots[0]
                    elif featured and l_idx < len(featured):
                        f_slot = name_to_slot.get(featured[l_idx].lower().strip())
                        matched_slot = f_slot if f_slot in g_slots else g_slots[l_idx % len(g_slots)]
                    else:
                        matched_slot = g_slots[l_idx % len(g_slots)]
                    content = m.group(1).strip()
                    break

        # 3. Fallback if no prefix found at all
        if matched_slot is None:
            if featured and l_idx < len(featured):
                f_name = featured[l_idx].lower().strip()
                matched_slot = name_to_slot.get(f_name, l_idx % 4)
            else:
                matched_slot = l_idx % 4
            content = line

        normalized_lines.append(f"S{matched_slot}: {content}")

    return "\n".join(normalized_lines)

_THOUGHT_TAG_PATTERN = re.compile(
    r"\[(?:thought|thinking|thinks|internal|inner\s*voice|inner\s*thought)\]|\((?:thought|thinking|thinks|internal|inner\s*voice|inner\s*thought)\)",
    re.IGNORECASE,
)
_BRACKET_DISPLAY_STRIP_RE = re.compile(
    r"\[[^\]]*\]|\([^\)]*\)|\{[^\}]*\}|<[^>]*>|（[^）]*）|【[^】]*】|［[^］]*］|〔[^〕]*〕|《[^》]*》"
)


def clean_dialogue_display_text(text: str) -> str:
    """
    Strips all bracketed emotion tags, vocal direction, and markup from dialogue
    so only clean spoken words or thoughts render inside visual bubbles/subtitles.
    """
    if not text:
        return ""
    t = repair_missing_tag_brackets(text)
    prev = None
    while prev != t:
        prev = t
        t = _BRACKET_DISPLAY_STRIP_RE.sub("", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"^[:,\-\s]+", "", t)
    t = re.sub(r"\s+([,.\?!;:])", r"\1", t)
    return t.strip()


def parse_sequential_dialogue_turns(
    dialogue: str,
    characters: Optional[List[Any]] = None,
    *,
    include_narration: bool = False,
) -> List[Dict[str, Any]]:
    """
    Parses multi-line dialogue chronologically into sequential turn objects without
    collapsing multiple lines by the same speaker.
    """
    if not dialogue or not dialogue.strip():
        return []

    healed = repair_missing_tag_brackets(dialogue)
    char_map: Dict[Any, str] = {}
    known_labels: set[str] = set()
    if characters:
        for c in characters:
            if isinstance(c, dict):
                slot = c.get("speaker_slot")
                name = c.get("name")
                gender = c.get("gender")
            else:
                slot = getattr(c, "speaker_slot", None)
                name = getattr(c, "name", None)
                gender = getattr(c, "gender", None)
            if slot is not None and name:
                char_map[int(slot)] = name
                char_map[name.lower()] = name
                known_labels.add(name.lower().strip())
            if gender and str(gender).strip():
                known_labels.add(str(gender).lower().strip())

    turns: List[Dict[str, Any]] = []
    for idx, raw_l in enumerate(healed.splitlines()):
        line = raw_l.strip()
        if not line:
            continue

        if is_narration_line(line):
            if not include_narration:
                continue
            narr_m = _NARRATOR_PREFIX_RE.match(line)
            body = narr_m.group(1).strip() if narr_m else re.sub(r"^S\d+\s*[:\-]\s*", "", line).strip()
            clean = clean_dialogue_display_text(body)
            if clean or body:
                turns.append({
                    "turn_index": len(turns),
                    "slot": -1,
                    "bubble_type": "narration",
                    "raw_line": line,
                    "tts_text": body,
                    "clean_text": clean,
                })
            continue

        slot_match = re.match(r"^S(\d+):\s*(.*)$", line)
        if slot_match:
            slot = int(slot_match.group(1))
            content = slot_match.group(2).strip()
            inner_label_match = re.match(r"^([^:]+):\s*(.*)$", content)
            if inner_label_match:
                cand_inner = inner_label_match.group(1).strip().lower()
                if cand_inner in known_labels or re.search(
                    r"\b(woman|man|girl|boy|female|male|lady|gentleman|narrator|speaker)\b",
                    cand_inner,
                ):
                    content = inner_label_match.group(2).strip()
        else:
            name_match = re.match(r"^([^:]+):\s*(.*)$", line)
            if name_match:
                cand_name = name_match.group(1).strip()
                content = name_match.group(2).strip()
                slot = idx
                for s_slot, s_name in char_map.items():
                    if isinstance(s_slot, int) and s_name.lower() == cand_name.lower():
                        slot = s_slot
                        break
            else:
                slot = idx
                content = line

        is_thought = bool(_THOUGHT_TAG_PATTERN.search(line))
        clean = clean_dialogue_display_text(content)
        if clean:
            turns.append({
                "turn_index": len(turns),
                "slot": slot,
                "bubble_type": "thought" if is_thought else "speech",
                "raw_line": line,
                "tts_text": content,
                "clean_text": clean,
            })

    return turns


def enforce_per_character_bubble_limits(dialogue: str) -> str:
    """
    Sequential Multi-Turn Dialogue Normalizer (no max cap per image scene).
    Previously collapsed same-speaker turns into 1 speech + 1 thought bubble; now preserves
    every chronological spoken and [thought] line individually so they play one by one
    on the same scene image synced with TTS.
    """
    if not dialogue or not dialogue.strip():
        return ""

    healed = repair_missing_tag_brackets(dialogue)
    cleaned_lines: List[str] = []

    for raw_line in healed.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        n_match = _NARRATOR_PREFIX_RE.match(line)
        m = re.match(r"^(S\d+)\s*:\s*(.*)$", line)
        if n_match:
            content = re.sub(r"[ \t]+", " ", n_match.group(1)).strip()
            if content:
                cleaned_lines.append(f"NARRATOR: {content}")
        elif m:
            slot_key = m.group(1)
            content = re.sub(r"[ \t]+", " ", m.group(2)).strip()
            if content:
                cleaned_lines.append(f"{slot_key}: {content}")
        else:
            content = re.sub(r"[ \t]+", " ", line).strip()
            if content:
                cleaned_lines.append(f"S0: {content}")

    return "\n".join(cleaned_lines)

def extract_character_expressions(
    dialogue: str,
    characters: List[Any]
) -> Dict[str, str]:
    """
    Analyzes each character's lines in dialogue:
    - Extracts emotion tags [bracket words], paralanguage (winks, chuckles), mood, and dialogue sentiment.
    - Returns a dict mapping character_name -> descriptive facial expression & mood.
    """
    if not dialogue or not characters:
        return {}

    dialogue = repair_missing_tag_brackets(dialogue)

    slot_to_name = {}
    for c in characters:
        slot = getattr(c, "speaker_slot", None) if not isinstance(c, dict) else c.get("speaker_slot")
        name = getattr(c, "name", None) if not isinstance(c, dict) else c.get("name")
        if slot is not None and name:
            slot_to_name[int(slot)] = name

    char_expressions: Dict[str, List[str]] = {}
    char_has_explicit_initial: set[str] = set()

    for line in dialogue.splitlines():
        line = line.strip()
        if not line:
            continue
        slot_match = re.match(r"^S(\d+):\s*(.*)$", line)
        if slot_match:
            slot = int(slot_match.group(1))
            content = slot_match.group(2)
            char_name = slot_to_name.get(slot)
        else:
            # Also support Name: ... or NARRATOR lines cleanly
            name_m = re.match(r"^([^:]+):\s*(.*)$", line)
            if not name_m:
                continue
            cand = name_m.group(1).strip().lower()
            content = name_m.group(2)
            char_name = next((n for n in slot_to_name.values() if n.lower() == cand), None)

        if not char_name:
            continue

        # Lock onto each character's initial/opening turn emotion for the static scene image
        if char_name in char_has_explicit_initial:
            continue

        if char_name not in char_expressions:
            char_expressions[char_name] = []

        # Find all bracketed tags: [emotion] or (paralanguage)
        tags = re.findall(r'\[([^\]]+)\]|\(([^)]+)\)', content)
        found_tags = [t[0] or t[1] for t in tags]

        line_exprs = []
        for tag in found_tags:
            tag_clean = tag.lower().strip()
            # Direct match
            if tag_clean in EMOTION_EXPRESSION_MAP:
                line_exprs.append(EMOTION_EXPRESSION_MAP[tag_clean])
            else:
                # Substring keyword match
                for kw, expr in EMOTION_EXPRESSION_MAP.items():
                    if kw in tag_clean:
                        line_exprs.append(expr)
                        break

        if line_exprs:
            # Character's opening tagged turn defines their visual expression for the initial frame
            char_expressions[char_name] = list(line_exprs)
            char_has_explicit_initial.add(char_name)
        elif not char_expressions[char_name]:
            # Fallback cue if no explicit emotion tag yet
            if "?" in content:
                char_expressions[char_name].append("curious questioning expression, inquiring gaze")
            elif "!" in content:
                char_expressions[char_name].append("expressive animated expression with bright engaged eyes")
            elif "..." in content:
                char_expressions[char_name].append("thoughtful contemplative expression with reflective eyes")
            else:
                char_expressions[char_name].append("natural engaged expression delivering dialogue")

    # Format into concise descriptions
    result: Dict[str, str] = {}
    for name, expr_list in char_expressions.items():
        # Deduplicate while preserving order
        seen = set()
        deduped = []
        for e in expr_list:
            if e not in seen:
                seen.add(e)
                deduped.append(e)
        result[name] = ", ".join(deduped[:2])

    return result

def enrich_image_prompt_with_expressions(
    image_prompt: str,
    dialogue: str,
    characters: List[Any],
    common_background: Optional[str] = None
) -> str:
    """
    Enriches a scene's dedicated image generation prompt without appending multi-room/multi-time episode summaries:
    1. Replacing 'shallow depth of field' with 'deep depth of field, sharp background details'.
    2. Adding visible facial expressions/mood matching each character's dialogue tags.
    3. Enforcing a strict single-frame / anti-split-panel composition lock.
    """
    if not image_prompt:
        return image_prompt

    # 1. Eliminate shallow depth of field / blur so backgrounds remain crisp and visible
    cleaned_prompt = re.sub(
        r'\bshallow depth of field\b',
        'deep depth of field, sharp background details',
        image_prompt,
        flags=re.IGNORECASE
    )
    cleaned_prompt = re.sub(
        r'The background is a blur of\s+',
        'In the sharp, clearly visible background with detailed ',
        cleaned_prompt,
        flags=re.IGNORECASE
    )

    base = cleaned_prompt.strip()
    if not base.endswith("."):
        base += "."

    # Only use common_background if caller passed an essentially empty/minimal prompt (< 6 words)
    if common_background and common_background.strip() and len(base.split()) < 6:
        base = f"{base} Set in {common_background.strip()}."

    # 2. Add facial expressions from dialogue emotion tags
    if dialogue and characters:
        expr_map = extract_character_expressions(dialogue, characters)
        if expr_map:
            expression_phrases = []
            for char_name, expr in expr_map.items():
                if f"{char_name} has" in base or f"{char_name} with a" in base:
                    continue
                expression_phrases.append(f"{char_name} has a {expr}")

            if expression_phrases:
                combined_expr = "; ".join(expression_phrases)
                base = f"{base} In this single moment, {combined_expr}."

    # 3. Single-frame composition lock (prevents multi-panel comic grids / split screens)
    if "no split screen" not in base.lower() and "no multiple panels" not in base.lower():
        base = (
            f"{base} Single undivided full-bleed 9:16 portrait photograph, "
            "one continuous camera shot, strictly no split screen, no multiple panels, no comic grid, no collage, no borders."
        )

    return base
