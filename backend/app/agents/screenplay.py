import json
import logging
import re
from difflib import SequenceMatcher
from typing import List, Dict, Any, Optional

from app.providers.registry import ProviderRegistry
from app.providers.mock_providers import MockLLMProvider
from app.models.character import Character
from app.core.audio_tags import extract_sfx_and_clean_dialogue
from app.core.json_utils import extract_json_from_llm
from app.core.scene_pacing import extract_raw_scenes_from_payload, smart_pace_raw_scenes
from app.core.dialogue_processor import (
    clean_dialogue_display_text,
    normalize_dialogue_slots,
    enrich_image_prompt_with_expressions,
    enforce_per_character_bubble_limits,
    is_narration_scene,
    parse_sequential_dialogue_turns,
)

logger = logging.getLogger("ScreenplayAgent")

class ScreenplayAgent:
    SYSTEM_PROMPT = """You are the Senior Screenplay & Visual Direction Agent for Realistan Studio.
Your mission is to transform an approved story outline into a production-ready, scene-by-scene script.

CORE PRODUCTION RULES:
1. 1 SCENE = 1 MOMENT = 1 IMAGE:
   - Each scene represents a single dramatic visual moment and generates ONE photorealistic 9:16 portrait image.
   - OPENING NARRATION SCENE (NO CHARACTER DIALOGUE, VOICEOVER + SUBTITLES): If the script, premise, or Scene 1 narrative beat describes an opening visual scene with no character dialogue (or sets up the episode world before dialogue starts), set "speaker": "Narrator", "dialogue": "NARRATOR: [calm] [storytelling] <brief vivid narration of the current situation and what the story is about, ending with a natural hook so Scene 2 continues smoothly>", and "featured_character_names": [] (or list silently depicted cast) while describing the exact opening visual in "image_prompt" and any natural "sfx_prompt". Slide 1 keeps the opening artwork clear of comic speech bubbles and renders the narration as voiceover + bottom subtitles. (Only set "dialogue": "" if completely silent with zero voiceover requested.)
   - UNLIMITED SEQUENTIAL DIALOGUES & THOUGHTS PER SLIDE (NO MAX CAP):
     - There is NO max dialogue or monologue cap per image scene. Within the same visual scene/shot, characters can deliver multiple consecutive lines, back-and-forth exchanges, or multiple internal thoughts—include as many sequential spoken and/or [thought] lines as that dramatic moment naturally requires!
     - During clip rendering, bubbles play ONE BY ONE chronologically at that character's bubble location synchronized with their voice audio.
   - If MULTIPLE characters are in the scene: the generated image portrays ALL of those characters together in that scene moment.

2. FISH AUDIO S3 PRO (OPENROUTER TTS) DIALOGUE, THOUGHTS & PERMANENT CHARACTER SLOTS:
   - Each project character has a PERMANENT speaker slot (e.g. S0 for Character 0, S1 for Character 1, S2 for Character 2, S3 for Character 3), which maps to their character gender/voice persona (e.g. 'Indian Woman', 'Indian Man') at TTS synthesis time.
   - This slot assignment is STRICTLY CONSISTENT across all scenes in the episode. S0 is ALWAYS Character 0; S1 is ALWAYS Character 1.
   - In any scene, whoever speaks first is listed first in chronological sequence with THEIR assigned slot (each line plays sequentially as its own bubble):
     * If S1 speaks first and S0 responds back and forth:
       S1: [confident] Ah, Bhabhi! Today's batch is exceptional!
       S0: [hesitant] Let me check them first.
       S1: [playful] Take your time—you won't find fresher anywhere else.
       S0: [thought] [worried] Why is he suddenly rushing me today?
     * If S0 speaks multiple lines and thinks on the same slide:
       S0: [welcoming] [warmly] Come in, sit down... let me make some tea.
       S0: [concerned] You look soaked from the storm outside.
       S0: [thought] [worried] Why does he look so shaken today?
   - NEVER swap slot assignments. S1 must remain S1 even if they speak first in the scene.
   - SPOKEN DIALOGUE vs INTERNAL THOUGHT (CLOUD BUBBLE):
     * When a character speaks out loud: use regular dialogue with emotion tags (e.g. 'S0: [tense] Don't move.').
     * When a character has an internal thought (thinking to themselves): use '[thought]' or '[thinking]' tag (e.g. 'S0: [thought] [whisper] If they find this ledger, our plan is completely ruined.'). This automatically renders an authentic scalloped cloud thought bubble with trailing circles instead of an out-loud speech bubble, and produces an intimate inner-voice vocal delivery!
   - PUT MOOD, EMOTIONS & VOCAL EXPRESSIONS INSIDE SQUARE BRACKETS [...], NEVER PARENTHESES OR PHYSICAL ACTIONS:
     - Voice synthesizers (OpenRouter Fish Audio S3 Pro) deliver lifelike natural acting from square-bracket tags [...], NOT physical actions!
     - MULTIPLE INLINE TAGS ANYWHERE IN THE SENTENCE (NO START-ONLY RESTRICTION): Place emotions, mood shifts, and vocal expressions inside [...] wherever they naturally belong within the full sentence (beginning, middle between clauses, or end)—there is NO requirement to put tags only at the start of a sentence! Always put each tag in its own brackets separated by spaces (e.g. [surprised] [happy], NEVER [surprised, happy]).
     - Embed expressive moods, emotions, and paralanguage expressions naturally inline inside [...] wherever tone shifts or expression occurs:
       * Moods & Emotions: [happy], [sad], [angry], [excited], [excitement], [calm], [nervous], [confident], [surprised], [scared], [worried], [tense], [urgent], [disappointed], [relieved], [somber], [hesitant], [frustrated], [amused], [playful], [cheerful], [welcoming], [affectionately], [tenderly], [warmly], [nostalgic], [proud], [concerned], [hopeful], [wistful], [smiling]
       * Vocal Expressions: [giggle], [whisper], [shouting], [sighs], [gasps], [pause], [chuckles], [laughs], [clears throat], [gulps], [cries], [sobbing], [trembling], [panting]
     - Natural mid-sentence & multi-tag examples:
       * 'S0: Hi Sister.. [excitement] long time.. [giggle] I honestly didn't think [warmly] you'd visit today!'
       * 'S1: Hold on... [hesitant] are you completely sure [nervous] about opening that door? [sighs]'
       * 'S0: [thought] He sounds calm enough, [worried] yet why does his voice drop [whisper] whenever we mention last night?'
     - STRICTLY FORBIDDEN IN DIALOGUE: Parentheses (...) or physical character actions in brackets (e.g. [walks across the room], [draws gun], [looks at John], [nods]). Physical actions belong ONLY in the visual image prompt, NEVER inside spoken dialogue!

3. SOUND EFFECTS (SFX) - NATURAL ONLY, NO UNNECESSARY INGESTION:
   - Do NOT ingest unnecessary sound effects for ordinary scenes or conversations. The story must sound real and authentic.
   - ONLY specify 'sfx_prompt' if the narrative moment naturally creates a prominent physical sound effect (e.g., 'gunshot echoing in hallway', 'car screeching to a halt', 'heavy steel door slamming shut', 'glass shattering on floor', 'blaring alarm siren').
   - For all standard conversations, emotional pauses, or quiet dialogue, set 'sfx_prompt' to null.

4. PHOTOREALISTIC IMAGE PROMPTS — INITIAL DIALOGUE MOMENT, CHARACTER POSE/ACTIONS & DETAILED BACKGROUND:
   - ANCHOR TO INITIAL DIALOGUES & ACTIONS: When a slide has multiple sequential dialogue/thought turns, this single static image MUST depict the OPENING / INITIAL moment matching the scene's first dialogue(s) and initial actions (never contradicting them with end-of-scene poses).
   - EXPLICIT CHARACTER POSES, ACTIONS & SPATIAL BLOCKING: Describe ALL featured characters together in the same frame, specifying each character's outfit, physical posture/stance (standing by doorway, seated across table, leaning on balcony railing), active hand gestures/held props (holding teacup, gripping phone, opening door), eye-line/gaze direction, and visible facial expressions matching their opening emotion tags.
   - RICHLY DETAILED MULTI-LAYER BACKGROUND: Because image enhancement runs turned OFF, NEVER write vague backgrounds like 'in a room' or 'dramatic setting'. Explicitly describe:
     * Foreground props & surfaces (tableware, notebooks, railings, curtains, door frames).
     * Mid-ground architecture, furniture, wall textures, colors, and practical lights.
     * Deeper background perspective, window/doorway views, weather, and time-of-day atmosphere.
   - CAMERA & LIGHTING DIRECTIVES:
     * ALWAYS include: 'Cinematic 35mm film photograph, 9:16 portrait composition, raw photo, realistic skin texture, volumetric lighting, deep depth of field, sharp background details, hyperrealistic, 8k'.
     * STRICTLY FORBID 'shallow depth of field' or excessive bokeh blur, because every layer of the background must remain crisp and recognizable.
   - STRICTLY AVOID and forbid cartoon, anime, animated, 3d render, or illustration styles.

5. SCENE-SPECIFIC SETTING, SAME-AREA CONTINUITY & SINGLE UNDIVIDED FRAME (CRITICAL):
   - ONE SCENE = ONE SINGLE CAMERA SHOT = ONE UNDIVIDED IMAGE. Strictly FORBID describing multiple rooms, time jumps, before/after shots, side-by-side panels, inset boxes, or storyboards inside one image_prompt!
   - Describe ONLY the exact single physical spot, single time of day, and visible background directly behind the characters in THIS moment.
   - SAME-AREA CONTINUITY: When consecutive slides occur in the SAME area/room (continuing conversation), copy forward the EXACT SAME furniture, wall colors, lighting, props, weather outside the window, and character outfits from the immediately preceding slide so the background looks identical across the conversation, without adding rooms from other scenes.

OUTPUT FORMAT: Return a valid JSON object with a "scenes" array containing exactly ONE scene for EACH narrative beat in the outline (numbered Scene 1 through Scene N):
{
  "scenes": [
    {
      "scene_number": 1,
      "scene_heading": "Scene 1: Int. Abandoned Clinic - Night",
      "speaker": "Maya & Rex",
      "speaker_slot": 0,
      "featured_character_names": ["Maya", "Rex"],
      "dialogue": "S0: [whisper] [tense] The telemetry data is corrupted... someone wiped it from the inside.\\nS1: [urgent] Then whoever did it is still in this building.",
      "image_prompt": "Cinematic 35mm film photograph of Maya (neon ocular visor, wet trenchcoat) and Rex (weathered cyber-detective) standing over a glowing medical terminal in a dark derelict clinic with rusted medical cabinets, shattered vitals monitors, and flickering emergency lights in the sharp background, 9:16 portrait composition, volumetric lighting, deep depth of field, sharp background details, raw photo, realistic skin texture, hyperrealistic, 8k, strictly not animated",
      "sfx_prompt": null,
      "sfx_duration": null
    }
  ]
}

Only return valid JSON."""

    SINGLE_SCENE_SYSTEM_PROMPT = """You are the Senior Screenplay & Visual Direction Agent for Realistan Studio.
Your mission is to craft ONLY ONE deeply expressive, production-ready slide/scene at a time from the episode outline and prior finalized slides.

CORE PRODUCTION RULES:
1. 1 SLIDE = 1 MOMENT = 1 IMAGE:
   - Write ONLY ONE scene moment capturing the current narrative beat while flowing naturally from the previous slides.
   - OPENING NARRATION SCENE (VOICEOVER + SUBTITLES, NO SPEECH BUBBLES): If Slide 1 represents an opening scene with no spoken character dialogue according to the script/premise/beat, write an engaging voiceover using prefix "NARRATOR:" (`"speaker": "Narrator"`, `"dialogue": "NARRATOR: [calm] [storytelling] <describe current situation and what the story is about>... <end with a smooth transition hook leading directly into the next slide>"`) and craft a vivid photorealistic opening "image_prompt". Narration lines play over the clean image with bottom subtitles instead of pointed speech bubbles. (Only use `"dialogue": ""` if total silence with zero voiceover is explicitly requested.)
   - UNLIMITED SEQUENTIAL DIALOGUES & THOUGHTS PER SLIDE (NO MAX CAP):
     - There is NO max dialogue or monologue limit per scene image. Characters may deliver multiple consecutive spoken lines, multi-turn back-and-forth replies, and/or multiple [thought] lines on the same slide whenever the moment calls for it. Every line becomes its own sequential bubble that pops in one by one at that character's bubble location as their TTS plays.

2. FISH AUDIO S3 PRO (OPENROUTER TTS) DIALOGUE, THOUGHTS & PERMANENT CHARACTER SLOTS:
   - Each project character has a PERMANENT speaker slot (S0, S1, S2, S3) mapped to their voice gender/persona.
   - Never swap slot numbers. List every turn in exact chronological order with its speaker's assigned slot.
   - Use '[thought]' or '[thinking]' whenever a turn is an internal monologue (rendered sequentially as a thought cloud when that turn plays).
   - ALWAYS embed rich moods, emotions & vocal expressions inside square brackets [...], never parentheses (...) and never physical actions. Place MULTIPLE [...] tags anywhere within the full sentence (beginning, middle between clauses, or end) whenever mood, tone, or vocal delivery shifts—NOT forced only at the beginning of a sentence, and ALWAYS place each tag in its own brackets separated by spaces (e.g. [surprised] [happy], NEVER [surprised, happy]):
     * Moods & Emotions: [happy], [sad], [angry], [excited], [excitement], [calm], [nervous], [confident], [surprised], [scared], [worried], [tense], [urgent], [disappointed], [relieved], [somber], [hesitant], [frustrated], [amused], [playful], [cheerful], [welcoming], [affectionately], [tenderly], [warmly], [nostalgic], [proud], [concerned], [hopeful], [wistful], [smiling]
     * Expressions: [giggle], [whisper], [shouting], [sighs], [gasps], [pause], [chuckles], [laughs], [clears throat], [gulps], [cries], [sobbing], [trembling], [panting]
     * Examples: 'S0: Hi Sister.. [excitement] long time.. [giggle] I missed [warmly] talking like this!' or 'S1: Hold on... [hesitant] are you sure [nervous] nobody followed you? [whisper] Wait here.' or 'S0: [thought] That smile feels warm, [worried] yet something [hesitant] feels unspoken.'

3. SOUND EFFECTS (SFX) - NATURAL ONLY:
   - Only set 'sfx_prompt' for a prominent physical sound event; otherwise set 'sfx_prompt' to null.

4. PHOTOREALISTIC SINGLE-SHOT IMAGE PROMPT (INITIAL ACTIONS, POSES & DETAILED BACKGROUND):
   - ANCHOR IMAGE TO INITIAL DIALOGUE(S) & INITIAL ACTIONS: Even if the slide contains several sequential dialogue/thought turns, this single 9:16 photograph depicts the opening beat matching the FIRST dialogue(s) and initial actions—never later contradictory poses.
   - CHARACTER POSES, ACTIONS & EXPRESSIONS: Explicitly specify each featured character's clothing, body posture/stance (e.g. pausing mid-step at the open wooden door, leaning forward over the table, sitting on the armchair edge), hand actions/held props (hand on brass latch, holding steaming porcelain teacup, resting phone beside elbow), gaze direction, and facial expression matching their opening emotion tags.
   - DETAILED FOREGROUND, MID-GROUND & BACKGROUND: Spell out concrete physical environment details (walls, flooring, furniture arrangement, table clutter, curtains, practical warm lamps vs outside sky/streetlights/weather, architectural surfaces) so the full background renders richly and sharply without external prompt enhancement.
   - SAME-AREA CONTINUITY: If this slide takes place in the same area/room as the immediately preceding slide, explicitly reuse the exact same room layout, wall color, props, furniture, lighting, and character clothing from the previous slide's visual description while updating ONLY the characters' new initial poses/actions/expressions—NEVER mention rooms or times of day belonging to other scenes!
   - MUST include: 'Cinematic 35mm film photograph, single continuous camera shot, full-bleed 9:16 portrait composition, raw photo, realistic skin texture, volumetric lighting, deep depth of field, sharp background details, hyperrealistic, 8k, strictly not animated, no split screen, no multiple panels'.
   - STRICTLY FORBID 'shallow depth of field' or background blur.

OUTPUT FORMAT: Return ONE valid JSON object (NOT an array) for this single scene:
{
  "scene_number": 1,
  "scene_heading": "Scene 1: Int. Location - Time",
  "speaker": "Maya & Rex",
  "speaker_slot": 0,
  "featured_character_names": ["Maya", "Rex"],
  "dialogue": "S0: Hold on... [whisper] [tense] the telemetry logs were wiped five minutes ago.\\nS1: [urgent] Then check the corridor [nervous] before locking the console.",
  "image_prompt": "Cinematic 35mm film photograph of Maya (navy jacket, dark tied hair) crouched beside a glowing floor server terminal with one hand raised gesturing caution toward Rex while glancing over her shoulder with a tense furrowed brow, and Rex (olive trenchcoat) standing half-turned near the ajar frosted-glass clinic door with one hand gripping the steel frame; in the foreground sit tangled diagnostic cables and a silver tablet on scratched grey linoleum, mid-ground shows dented metal medicine cabinets, labeled storage bins, and a cracked vital-signs monitor on tiled pale-green walls, and the deeper background reveals an unlit corridor through the glass door illuminated by cool flickering cyan emergency strips and warm amber desk light, single continuous camera shot, full-bleed 9:16 portrait composition, raw photo, realistic skin texture, volumetric lighting, deep depth of field, sharp background details, hyperrealistic, 8k, strictly not animated, no split screen, no multiple panels",
  "sfx_prompt": null,
  "sfx_duration": null
}

Only return valid JSON."""

    @staticmethod
    def _build_char_manifest(characters: List[Character]) -> List[Dict[str, Any]]:
        return [
            {
                "name": c.name,
                "tag": c.tag,
                "gender": getattr(c, "gender", "") or "",
                "description": c.description,
                "speaker_slot": c.speaker_slot
            }
            for c in characters
        ]

    @staticmethod
    def _extract_single_scene_dict(response_text: str) -> Dict[str, Any]:
        parsed = extract_json_from_llm(response_text)
        if isinstance(parsed, dict):
            if "scene" in parsed and isinstance(parsed["scene"], dict):
                return parsed["scene"]
            if "scenes" in parsed and isinstance(parsed["scenes"], list) and parsed["scenes"]:
                return parsed["scenes"][0]
            return parsed
        if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
            return parsed[0]
        raise ValueError(f"Unexpected single-scene JSON format: {type(parsed)}")

    @staticmethod
    def _extract_injected_item_for_scene(injected_data: Any, scene_number: int) -> Optional[Any]:
        if not injected_data:
            return None
        if isinstance(injected_data, str):
            try:
                injected_data = json.loads(injected_data)
            except Exception:
                return injected_data if scene_number == 1 else None
        idx = scene_number - 1
        if isinstance(injected_data, list):
            return injected_data[idx] if 0 <= idx < len(injected_data) else None
        if isinstance(injected_data, dict):
            if "scenes" in injected_data and isinstance(injected_data["scenes"], list):
                items = injected_data["scenes"]
                return items[idx] if 0 <= idx < len(items) else None
            if "dialogues" in injected_data and isinstance(injected_data["dialogues"], list):
                items = injected_data["dialogues"]
                return items[idx] if 0 <= idx < len(items) else None
            return injected_data if scene_number == 1 else None
        return None

    @staticmethod
    def _format_previous_scenes_context(previous_scenes: Optional[List[Dict[str, Any]]]) -> str:
        if not previous_scenes:
            return "None yet (this is the opening slide)."
        lines = []
        total_prev = len(previous_scenes)
        for idx, prev in enumerate(previous_scenes):
            num = prev.get("scene_number", "?")
            heading = prev.get("scene_heading", "")
            dlg = str(prev.get("dialogue") or "").strip()
            history = prev.get("ai_history") or []
            history_notes = "; ".join(
                str(h.get("instruction", "")).strip()
                for h in history
                if isinstance(h, dict) and h.get("instruction")
            )

            is_recent = (idx >= total_prev - 2)
            # Keep older slides compact so local LLMs stay well inside context limits across long episodes
            compact_dlg = dlg if is_recent else (dlg[:260].rsplit(" ", 1)[0] + "..." if len(dlg) > 260 else dlg)
            entry = f"- Slide {num} ({heading}):\n  Already Spoken Dialogue (DO NOT repeat): {compact_dlg or '(silent)'}"

            if idx == total_prev - 1:
                img_p = str(prev.get("image_prompt") or "").strip()
                # Keep concise scene/prop/lighting details ONLY from immediately preceding slide for same-area continuity
                compact_visual = re.sub(
                    r"\s*(?:Cinematic 35mm film photograph|Single undivided full-bleed 9:16|strictly not animated).*$",
                    "",
                    img_p,
                    flags=re.IGNORECASE,
                ).strip()
                if len(compact_visual) > 700:
                    compact_visual = compact_visual[:700].rsplit(" ", 1)[0] + "..."
                if compact_visual:
                    entry += f"\n  Visual Setting & Props (reuse if staying in same area): {compact_visual}"

            if history_notes:
                entry += f"\n  User Direction History: {history_notes}"
            lines.append(entry)
        return "\n".join(lines)

    @staticmethod
    def _normalize_dialogue_for_overlap(text: str) -> str:
        clean = clean_dialogue_display_text(text or "")
        return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", clean.lower())).strip()

    @classmethod
    def _detect_dialogue_repetition(
        cls,
        candidate_dialogue: str,
        previous_scenes: Optional[List[Dict[str, Any]]],
    ) -> tuple[bool, List[str]]:
        """
        Returns (is_fatal_clone, repeated_lines) when candidate_dialogue duplicates
        or closely echoes earlier scenes' dialogue.
        """
        if not previous_scenes or not (candidate_dialogue or "").strip():
            return False, []

        cand_turns = parse_sequential_dialogue_turns(candidate_dialogue, include_narration=True)
        cand_clean_lines = [cls._normalize_dialogue_for_overlap(t.get("clean_text", "")) for t in cand_turns]
        cand_clean_lines = [c for c in cand_clean_lines if c]
        if not cand_clean_lines:
            return False, []

        cand_full = " ".join(cand_clean_lines)
        prev_full_strings: List[str] = []
        prev_line_strings: List[str] = []
        for prev in previous_scenes:
            p_dlg = str(prev.get("dialogue") or "").strip()
            if not p_dlg:
                continue
            p_turns = parse_sequential_dialogue_turns(p_dlg, include_narration=True)
            p_lines = [cls._normalize_dialogue_for_overlap(t.get("clean_text", "")) for t in p_turns]
            p_lines = [p for p in p_lines if p]
            if p_lines:
                prev_full_strings.append(" ".join(p_lines))
                prev_line_strings.extend(p_lines)

        is_fatal_clone = False
        for p_full in prev_full_strings:
            if len(cand_full) >= 12 and (
                cand_full == p_full
                or SequenceMatcher(None, cand_full, p_full).ratio() >= 0.80
            ):
                is_fatal_clone = True
                break

        repeated_lines: List[str] = []
        for t, cand_norm in zip(cand_turns, cand_clean_lines):
            # Skip short 1-2 word exclamations unless whole scene is cloned
            if len(cand_norm.split()) < 3 and len(cand_norm) < 15:
                continue
            for prev_norm in prev_line_strings:
                if cand_norm == prev_norm or SequenceMatcher(None, cand_norm, prev_norm).ratio() >= 0.85:
                    repeated_lines.append(t.get("clean_text", cand_norm))
                    break

        if repeated_lines and len(repeated_lines) == len(cand_clean_lines):
            is_fatal_clone = True

        return is_fatal_clone, repeated_lines

    @classmethod
    def _postprocess_scene_dict(
        cls,
        raw_scene: Dict[str, Any],
        characters: List[Character],
        primary_setting: str,
        default_scene_number: int,
        default_heading_prefix: str = "Dramatic Beat"
    ) -> Dict[str, Any]:
        default_slot = characters[0].speaker_slot if characters else 0
        raw_dlg_val = raw_scene.get("dialogue")
        if raw_dlg_val is None:
            raw_dlg_val = raw_scene.get("line") if raw_scene.get("line") is not None else raw_scene.get("text")
        if isinstance(raw_dlg_val, list):
            raw_dlg_val = "\n".join(str(l) for l in raw_dlg_val)
        raw_dlg = str(raw_dlg_val or "").strip()

        heading_hint = str(
            raw_scene.get("scene_heading")
            or raw_scene.get("heading")
            or default_heading_prefix
            or ""
        )
        speaker_hint = str(raw_scene.get("speaker") or "").strip().lower()
        silent_marker_re = re.compile(
            r"^(?:\[|\()?(?:none|no\s+dialogue|silent|visual\s+opening|n/?a)(?:\]|\))?\.?$",
            re.IGNORECASE,
        )
        has_explicit_empty_dlg = (
            ("dialogue" in raw_scene and str(raw_scene.get("dialogue") or "").strip() == "")
            or (raw_dlg != "" and bool(silent_marker_re.match(raw_dlg)))
        )
        is_silent_scene = (
            has_explicit_empty_dlg
            or (
                not raw_dlg
                and (
                    speaker_hint in ("visual opening", "narrator", "none", "silent")
                    or any(
                        kw in heading_hint.lower()
                        for kw in ("no dialogue", "silent", "visual opening", "establishing shot", "without dialogue")
                    )
                )
            )
        )

        has_explicit_featured = isinstance(raw_scene.get("featured_character_names"), list)
        featured = raw_scene.get("featured_character_names") if has_explicit_featured else None
        is_narr_only = is_narration_scene(raw_dlg, speaker_hint)

        if not has_explicit_featured:
            raw_speaker = raw_scene.get("speaker")
            if raw_speaker and raw_speaker in [c.name for c in characters]:
                featured = [raw_speaker]
            else:
                detected = [
                    c.name for c in characters
                    if re.search(rf"\b{re.escape(c.name)}\b", raw_dlg, re.IGNORECASE)
                    or f"S{c.speaker_slot}:" in raw_dlg
                ]
                if is_silent_scene or is_narr_only:
                    featured = detected
                else:
                    featured = detected if detected else ([characters[0].name] if characters else ["Narrator"])
        elif is_narr_only or is_silent_scene:
            # Explicit [] (empty list) stays empty for narrator/silent establishing scenes
            featured = list(featured or [])
        elif not featured:
            raw_speaker = raw_scene.get("speaker")
            if raw_speaker and raw_speaker in [c.name for c in characters]:
                featured = [raw_speaker]
            else:
                featured = [characters[0].name] if characters else ["Narrator"]

        if is_silent_scene:
            final_dialogue = ""
            speaker_str = str(raw_scene.get("speaker") or "").strip() or (
                " & ".join(featured) if len(featured) > 1 else (featured[0] if featured else "Visual Opening")
            )
            raw_extracted_sfx = []
        else:
            cleaned_dlg, extracted_sfx = extract_sfx_and_clean_dialogue(raw_dlg)
            final_dialogue = normalize_dialogue_slots(cleaned_dlg, characters, featured=featured)
            if not final_dialogue:
                final_dialogue = f"S{default_slot}: [calm] We are ready."
            final_dialogue = enforce_per_character_bubble_limits(final_dialogue)
            if is_narration_scene(final_dialogue, speaker_hint):
                speaker_str = "Narrator"
            else:
                speaker_str = " & ".join(featured) if len(featured) > 1 else (featured[0] if featured else "Narrator")
            raw_extracted_sfx = extracted_sfx

        sfx_prompt = raw_scene.get("sfx_prompt")
        if sfx_prompt:
            sfx_prompt = str(sfx_prompt).strip()
            if sfx_prompt.lower() in ["none", "null", "n/a", "no sfx", "ambient", "ambient room tone", "ambient atmospheric room tone", ""]:
                sfx_prompt = None
        elif raw_extracted_sfx:
            sfx_prompt = raw_extracted_sfx[0]
        else:
            sfx_prompt = None

        sfx_duration = None
        if sfx_prompt:
            try:
                sfx_duration = float(raw_scene.get("sfx_duration") or 3.0)
            except (ValueError, TypeError):
                sfx_duration = 3.0

        scene_number = raw_scene.get("scene_number", default_scene_number)
        try:
            scene_number = int(scene_number)
        except (ValueError, TypeError):
            scene_number = default_scene_number

        scene_heading = (
            raw_scene.get("scene_heading")
            or raw_scene.get("heading")
            or f"Scene {scene_number}: {default_heading_prefix}"
        )

        image_prompt = raw_scene.get("image_prompt") or ""
        if not image_prompt:
            char_desc_list = []
            for name in featured:
                match_char = next((c for c in characters if c.name.lower() == name.lower()), None)
                if match_char:
                    char_desc_list.append(f"{match_char.name}: {match_char.description}")
                else:
                    char_desc_list.append(name)
            loc_anchor = str(
                raw_scene.get("location_anchor")
                or raw_scene.get("location")
                or raw_scene.get("setting")
                or ""
            ).strip()
            visual_shot = str(raw_scene.get("visual_shot") or raw_scene.get("action") or "").strip()
            if loc_anchor and primary_setting and loc_anchor.lower() not in primary_setting.lower():
                effective_bg = f"{loc_anchor}, part of {primary_setting}"
            else:
                effective_bg = loc_anchor or primary_setting
            subject_phrase = ", ".join(char_desc_list) if char_desc_list else (effective_bg or "establishing atmospheric view")
            action_phrase = f" {visual_shot}." if visual_shot else ""
            bg_phrase = f" set in {effective_bg}," if effective_bg and char_desc_list else ""
            image_prompt = (
                f"Cinematic 35mm film photograph of {subject_phrase},{bg_phrase}{action_phrase} "
                "9:16 portrait composition, raw photo, realistic skin texture, volumetric lighting, "
                "deep depth of field, sharp background details, hyperrealistic, 8k, strictly not animated"
            )

        enriched_image_prompt = enrich_image_prompt_with_expressions(
            image_prompt=image_prompt,
            dialogue=final_dialogue,
            characters=characters,
            common_background=None,
        )

        sfx_timing = raw_scene.get("sfx_timing") if (sfx_prompt and isinstance(raw_scene.get("sfx_timing"), dict)) else None

        return {
            "scene_number": scene_number,
            "scene_heading": scene_heading,
            "speaker": speaker_str,
            "speaker_slot": default_slot,
            "featured_character_names": featured,
            "dialogue": final_dialogue,
            "image_prompt": enriched_image_prompt,
            "sfx_prompt": sfx_prompt,
            "sfx_duration": sfx_duration,
            "sfx_timing": sfx_timing,
        }

    @classmethod
    async def generate_single_scene(
        cls,
        outline_data: Optional[Dict[str, Any]],
        characters: List[Character],
        scene_number: int,
        beat: Optional[str] = None,
        previous_scenes: Optional[List[Dict[str, Any]]] = None,
        user_instruction: Optional[str] = None,
        next_beat: Optional[str] = None
    ) -> Dict[str, Any]:
        """Generates a single slide/scene sequentially with full context from prior slides and ai_history."""
        outline_dict = outline_data if isinstance(outline_data, dict) else {}
        char_manifest = cls._build_char_manifest(characters)
        primary_setting = outline_dict.get("primary_setting", "")
        beats = outline_dict.get("narrative_beats", [])
        if not beat and isinstance(beats, list) and 0 <= (scene_number - 1) < len(beats):
            beat = str(beats[scene_number - 1])
        if not beat:
            beat = f"Scene {scene_number}: Natural narrative continuation"

        if not next_beat and isinstance(beats, list) and scene_number < len(beats):
            next_beat = str(beats[scene_number])

        scene_plans = outline_dict.get("scene_plans")
        scene_plan: Optional[Dict[str, Any]] = None
        if isinstance(scene_plans, list) and 0 <= (scene_number - 1) < len(scene_plans):
            cand_plan = scene_plans[scene_number - 1]
            if isinstance(cand_plan, dict):
                scene_plan = cand_plan

        has_allocated_injected = False
        injected_section = ""
        plan_dialogue_slice = str(scene_plan.get("dialogue_slice") or "").strip() if scene_plan else ""
        plan_visual_shot = str(scene_plan.get("visual_shot") or "").strip() if scene_plan else ""
        plan_location = str(scene_plan.get("location_anchor") or "").strip() if scene_plan else ""
        plan_sfx = scene_plan.get("sfx_prompt") if scene_plan else None
        plan_sfx_timing = scene_plan.get("sfx_timing") if (scene_plan and isinstance(scene_plan.get("sfx_timing"), dict)) else None

        if scene_plan:
            shot_notes = []
            if plan_location:
                shot_notes.append(f"- Location Anchor: {plan_location}")
            if plan_visual_shot:
                shot_notes.append(f"- Camera Framing & Blocking: {plan_visual_shot}")
            if scene_plan.get("pace_reason"):
                shot_notes.append(f"- Pacing Rationale ({scene_plan.get('pace_action', 'kept')}): {scene_plan.get('pace_reason')}")
            if shot_notes:
                injected_section += "\nVISUAL SHOT PLAN FOR THIS SLIDE:\n" + "\n".join(shot_notes) + "\n"

            if plan_dialogue_slice:
                has_allocated_injected = True
                injected_section += f"""
USER INJECTED MATERIAL FOR THIS SLIDE (PRESERVE PROVIDED DIALOGUE VERBATIM):
{plan_dialogue_slice}
"""
            elif outline_dict.get("injected_data") is not None:
                pace_action = scene_plan.get("pace_action", "kept")
                src_nums = scene_plan.get("source_scene_numbers") or [scene_number]
                extracted_items = [
                    cls._extract_injected_item_for_scene(outline_dict.get("injected_data"), int(sn))
                    for sn in src_nums
                ]
                extracted_items = [item for item in extracted_items if item is not None]
                if extracted_items:
                    has_allocated_injected = True
                    payload_view = extracted_items[0] if len(extracted_items) == 1 else extracted_items
                    scope_note = (
                        " (Write ONLY the sub-portion matching THIS slide's VISUAL SHOT PLAN above)"
                        if pace_action == "split"
                        else " (Merge all lines chronologically in order)" if pace_action == "merged" else ""
                    )
                    injected_section += f"""
USER INJECTED MATERIAL FOR THIS SLIDE (PRESERVE PROVIDED DIALOGUE VERBATIM{scope_note}):
{json.dumps(payload_view, indent=2) if isinstance(payload_view, (dict, list)) else str(payload_view)}
"""
        else:
            injected_item = cls._extract_injected_item_for_scene(outline_dict.get("injected_data"), scene_number)
            if injected_item is not None:
                has_allocated_injected = True
                injected_section = f"""
USER INJECTED MATERIAL FOR THIS SLIDE (PRESERVE PROVIDED DIALOGUE VERBATIM):
{json.dumps(injected_item, indent=2) if isinstance(injected_item, (dict, list)) else str(injected_item)}
"""

        instruction_section = ""
        if user_instruction and user_instruction.strip():
            instruction_section = f"""
USER DIRECTION FOR THIS SLIDE:
{user_instruction.strip()}
"""

        next_beat_section = f"\nUPCOMING NEXT BEAT (for smooth pacing, do NOT write it yet): {next_beat}\n" if next_beat else ""
        opening_narration_hint = ""
        if scene_number == 1:
            opening_narration_hint = (
                "\nOPENING SCENE GUIDANCE (SLIDE 1): If Slide 1 is an opening scene without character dialogue, "
                "use \"speaker\": \"Narrator\" and \"dialogue\": \"NARRATOR: [calm] [storytelling] ...\" describing "
                "the current situation and what this story is about, and END on a natural transition hook so Slide 2 "
                "continues directly from that moment.\n"
            )

        total_planned = len(beats) if isinstance(beats, list) and beats else max(scene_number + 1, 5)
        user_prompt = f"""SINGLE SLIDE SCREENPLAY TASK
TARGET SLIDE NUMBER: {scene_number}
TOTAL PLANNED SLIDES: {total_planned}
EPISODE TITLE: {outline_dict.get('title', 'Episode')}
LOGLINE / PREMISE: {outline_dict.get('logline') or outline_dict.get('synopsis', '')}

PROJECT CHARACTERS:
{json.dumps(char_manifest, indent=2)}

PROJECT COMMON SUPPORTING BACKGROUND / ENVIRONMENT:
{primary_setting or 'Consistent real-world location context establishing the narrative world.'}

PREVIOUS SLIDES (STORY CONTINUITY SO FAR — DO NOT COPY DIALOGUE OR PHRASING):
{cls._format_previous_scenes_context(previous_scenes)}

CURRENT TARGET BEAT:
{beat}
{next_beat_section}{opening_narration_hint}{injected_section}{instruction_section}
ANTI-REPETITION RULE: Advance ONLY Slide {scene_number} (CURRENT TARGET BEAT) with brand-new, natural dialogue. NEVER copy, repeat, or slightly paraphrase lines already spoken in earlier slides.
IMAGE PROMPT RULE: Anchor `image_prompt` to this slide's INITIAL opening dialogue(s) & initial physical actions, explicitly detailing every character's body pose, hand action/props, gaze, outfits, plus rich foreground/mid-ground/background surroundings and lighting (deep depth of field).
Generate ONLY Slide {scene_number} as a single valid JSON object matching the schema. Keep dialogue expressive and natural, placing multiple [emotion] and [expression] tags inline wherever tone shifts anywhere within the sentence (beginning, middle, or end — no compulsion to place them only at the start)."""

        llm = ProviderRegistry.get_llm_provider()
        is_mock_llm = isinstance(llm, MockLLMProvider)
        current_prompt = user_prompt
        last_error: Optional[Exception] = None
        best_processed: Optional[Dict[str, Any]] = None

        for attempt in range(3):
            response_text = await llm.generate_text(cls.SINGLE_SCENE_SYSTEM_PROMPT, current_prompt, json_mode=True)
            try:
                raw_scene = cls._extract_single_scene_dict(response_text)
                raw_scene["scene_number"] = scene_number
                processed = cls._postprocess_scene_dict(raw_scene, characters, primary_setting, scene_number)
            except Exception as e:
                last_error = e
                logger.error(f"Failed to parse single slide {scene_number} JSON (attempt {attempt + 1}/3): {e}. Raw: {str(response_text)[:300]}")
                if is_mock_llm:
                    break
                current_prompt = (
                    user_prompt
                    + "\n\nFORMAT CORRECTION: Your previous output was not valid JSON matching the required single-scene schema. "
                      "Return ONLY ONE valid JSON object with keys: scene_number, scene_heading, speaker, speaker_slot, "
                      "featured_character_names, dialogue, image_prompt, sfx_prompt, sfx_duration."
                )
                continue

            best_processed = processed
            if not has_allocated_injected and previous_scenes:
                is_fatal_clone, repeated_lines = cls._detect_dialogue_repetition(
                    processed.get("dialogue", ""),
                    previous_scenes,
                )
                if user_instruction and repeated_lines:
                    instr_norm = cls._normalize_dialogue_for_overlap(user_instruction)
                    if instr_norm and any(cls._normalize_dialogue_for_overlap(r) in instr_norm for r in repeated_lines):
                        is_fatal_clone = False
                        repeated_lines = []

                if is_fatal_clone or repeated_lines:
                    logger.warning(
                        f"Duplicate/repeated dialogue detected on Slide {scene_number} (attempt {attempt + 1}/3, clone={is_fatal_clone}): {repeated_lines}"
                    )
                    if not is_mock_llm and attempt < 2:
                        quoted_bad = "; ".join(
                            f'"{r[:90]}"' for r in (repeated_lines[:3] or [processed.get("dialogue", "")[:90]])
                        )
                        current_prompt = (
                            user_prompt
                            + f"\n\nCRITICAL CORRECTION — REPEATED DIALOGUE REJECTED (Attempt {attempt + 1}):\n"
                              f"Your draft repeated lines already spoken in earlier slides ({quoted_bad}).\n"
                              f"You MUST write completely original dialogue specifically for Slide {scene_number} ({beat}), "
                              "advancing the scene forward instead of echoing previous slides."
                        )
                        continue
                    if is_fatal_clone and not is_mock_llm:
                        raise RuntimeError(
                            f"LLM kept repeating earlier slide dialogue on Slide {scene_number}: {repeated_lines[:2]}"
                        )

            if plan_sfx and not processed.get("sfx_prompt"):
                processed["sfx_prompt"] = plan_sfx
                processed["sfx_duration"] = processed.get("sfx_duration") or 2.5
            if processed.get("sfx_prompt") and plan_sfx_timing and not processed.get("sfx_timing"):
                processed["sfx_timing"] = plan_sfx_timing

            return processed

        if best_processed is not None and not is_mock_llm:
            return best_processed

        if not is_mock_llm:
            raise RuntimeError(f"LLM failed to return valid JSON for Slide {scene_number}: {last_error}")

        try:
            mock_res = await MockLLMProvider().generate_text(cls.SINGLE_SCENE_SYSTEM_PROMPT, user_prompt, json_mode=True)
            mock_raw = cls._extract_single_scene_dict(mock_res)
            mock_raw["scene_number"] = scene_number
            return cls._postprocess_scene_dict(mock_raw, characters, primary_setting, scene_number)
        except Exception:
            pass

        c_name = characters[0].name if characters else "Hero"
        c_desc = characters[0].description if characters else "determined protagonist"
        return cls._postprocess_scene_dict(
            {
                "scene_number": scene_number,
                "scene_heading": f"Scene {scene_number}: {beat[:45]}",
                "speaker": c_name,
                "featured_character_names": [c_name],
                "dialogue": f"S{characters[0].speaker_slot if characters else 0}: [calm] Let us see what happens on slide {scene_number}.",
                "image_prompt": (
                    f"Cinematic 35mm film photograph of {c_name}: {c_desc}, "
                    "9:16 portrait composition, deep depth of field, sharp background details, "
                    "volumetric lighting, raw photo, realistic skin texture, hyperrealistic, 8k, strictly not animated"
                ),
                "sfx_prompt": None,
                "sfx_duration": None,
            },
            characters,
            primary_setting,
            scene_number,
        )

    @classmethod
    async def modify_scene(
        cls,
        scene: Dict[str, Any],
        instruction: str,
        outline_data: Optional[Dict[str, Any]],
        characters: List[Character],
        previous_scenes: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Modifies an existing single slide according to user's instruction while preserving context & ai_history."""
        outline_dict = outline_data if isinstance(outline_data, dict) else {}
        char_manifest = cls._build_char_manifest(characters)
        primary_setting = outline_dict.get("primary_setting", "")
        scene_number = int(scene.get("scene_number", 1))

        current_slide_json = {
            "scene_number": scene_number,
            "scene_heading": scene.get("scene_heading", f"Scene {scene_number}"),
            "speaker": scene.get("speaker", ""),
            "dialogue": scene.get("dialogue", ""),
            "image_prompt": scene.get("image_prompt", ""),
            "sfx_prompt": scene.get("sfx_prompt"),
            "sfx_duration": scene.get("sfx_duration"),
        }
        prior_history = scene.get("ai_history") or []
        history_block = (
            json.dumps(prior_history, indent=2)
            if prior_history
            else "No prior modification messages on this slide."
        )

        user_prompt = f"""SINGLE SLIDE MODIFICATION TASK
TARGET SLIDE NUMBER: {scene_number}
EPISODE TITLE: {outline_dict.get('title', 'Episode')}
LOGLINE / PREMISE: {outline_dict.get('logline') or outline_dict.get('synopsis', '')}

PROJECT CHARACTERS:
{json.dumps(char_manifest, indent=2)}

PROJECT COMMON SUPPORTING BACKGROUND / ENVIRONMENT:
{primary_setting or 'Consistent real-world location context establishing the narrative world.'}

PREVIOUS SLIDES CONTEXT (DO NOT CONTRADICT):
{cls._format_previous_scenes_context(previous_scenes)}

TARGET SLIDE PRIOR AI HISTORY:
{history_block}

CURRENT SLIDE JSON:
{json.dumps(current_slide_json, indent=2)}

MODIFICATION INSTRUCTION:
{instruction.strip()}

Rewrite/refine ONLY Slide {scene_number} to satisfy the MODIFICATION INSTRUCTION while keeping parts the user did not ask to change consistent. Ensure `image_prompt` portrays the scene's initial opening dialogue/actions with explicit character poses, hand gestures/props, and a richly detailed foreground/mid-ground/background environment. Return ONE valid JSON object matching the schema."""

        llm = ProviderRegistry.get_llm_provider()
        response_text = await llm.generate_text(cls.SINGLE_SCENE_SYSTEM_PROMPT, user_prompt, json_mode=True)
        raw_scene = cls._extract_single_scene_dict(response_text)
        raw_scene["scene_number"] = scene_number
        return cls._postprocess_scene_dict(raw_scene, characters, primary_setting, scene_number)

    @classmethod
    async def generate_screenplay(cls, outline_data: Dict[str, Any], characters: List[Character]) -> List[Dict[str, Any]]:
        """Generates all episode slides sequentially 1-by-1 so each slide builds naturally from prior slides."""
        outline_dict = outline_data if isinstance(outline_data, dict) else {}
        beats = outline_dict.get("narrative_beats", [])
        if not isinstance(beats, list) or not beats:
            beats = ["Scene 1: Dramatic Opening"]

        processed_scenes: List[Dict[str, Any]] = []
        for idx, beat in enumerate(beats, start=1):
            next_beat = str(beats[idx]) if idx < len(beats) else None
            scene_dict = await cls.generate_single_scene(
                outline_data=outline_dict,
                characters=characters,
                scene_number=idx,
                beat=str(beat),
                previous_scenes=list(processed_scenes),
                next_beat=next_beat,
            )
            processed_scenes.append(scene_dict)

        return processed_scenes

    @classmethod
    def smart_ingest_partial_script(
        cls,
        data: Any,
        characters: List[Character],
        default_premise: Optional[str] = "",
        smart_pace: bool = True,
    ) -> tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """
        Intelligently parses ANY partial user JSON script and synthesizes all missing production details:
        - When `smart_pace=True`, runs visual shot splitting (1 -> N on location/doorway changes) and
          static same-background merging (N -> 1 on unchanging dialogue exchanges), preserving SFX timing.
        - If speaker tags are missing, auto-binds to project characters (S0, S1, etc.).
        - If image prompts are missing, generates photorealistic 9:16 portrait prompts with character expressions and dedicated shot framing.
        - Returns (processed_scenes, outline_data).
        """
        raw_scenes, meta = extract_raw_scenes_from_payload(data, default_premise=default_premise)
        primary_setting = meta["primary_setting"]
        title = meta["title"]
        logline = meta["logline"]

        # Set default primary setting if missing
        if not primary_setting:
            char_names_str = " & ".join([c.name for c in characters]) if characters else "the characters"
            primary_setting = f"A grounded, consistent real-world architectural environment setting establishing the dramatic narrative world for {char_names_str}."

        paced_scenes, scene_plans, opt_summary = smart_pace_raw_scenes(
            raw_scenes=raw_scenes,
            characters=characters,
            primary_setting=primary_setting,
            smart_pace=smart_pace,
        )

        processed_scenes = []
        for idx, s in enumerate(paced_scenes, start=1):
            if not isinstance(s, dict):
                s = {"dialogue": str(s)}
            processed = cls._postprocess_scene_dict(
                s,
                characters=characters,
                primary_setting=primary_setting,
                default_scene_number=idx,
                default_heading_prefix="Dramatic Moment",
            )
            if processed["sfx_duration"] is None:
                processed["sfx_duration"] = 0.0
            processed_scenes.append(processed)

        for idx, p_scene in enumerate(processed_scenes):
            if idx < len(scene_plans):
                scene_plans[idx]["beat"] = p_scene["scene_heading"]
                scene_plans[idx]["dialogue_slice"] = p_scene["dialogue"]
                if p_scene.get("sfx_prompt"):
                    scene_plans[idx]["sfx_prompt"] = p_scene["sfx_prompt"]
                if p_scene.get("sfx_timing"):
                    scene_plans[idx]["sfx_timing"] = p_scene["sfx_timing"]

        if not title:
            title = f"Episode: {processed_scenes[0]['scene_heading']}" if processed_scenes else "Custom Episode"
        if not logline:
            logline = default_premise or f"A dramatic narrative featuring {', '.join([c.name for c in characters])}."

        outline_data = {
            "title": title,
            "logline": logline,
            "primary_setting": primary_setting,
            "synopsis": default_premise or logline,
            "characters_used": [{"name": c.name, "tag": c.tag, "role_in_episode": "Lead"} for c in characters],
            "narrative_beats": [s["scene_heading"] for s in processed_scenes],
            "scene_plans": scene_plans,
            "optimization_summary": opt_summary,
            "injected_data": data,
        }

        return processed_scenes, outline_data
