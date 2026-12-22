import os
import uuid
import wave
import math
import struct
import json
import re
from pathlib import Path
from typing import Optional, List, Dict, Any
from PIL import Image, ImageDraw, ImageFont

from app.core.config import settings
from app.core.json_utils import extract_json_from_llm
from app.core.dialogue_processor import enrich_image_prompt_with_expressions
from app.providers.base import BaseLLMProvider, BaseImageProvider, BaseTTSProvider, BaseSFXProvider

class MockLLMProvider(BaseLLMProvider):
    def _extract_premise(self, user_prompt: str) -> str:
        m = re.search(r"USER PREMISE & STORY REQUIREMENTS:\s*\n(.*?)(?=\n\s*Generate|\Z)", user_prompt, re.DOTALL | re.IGNORECASE)
        if m and m.group(1).strip():
            return m.group(1).strip()
        lines = [line.strip() for line in user_prompt.splitlines() if line.strip() and not line.startswith(("PROJECT CHARACTERS", "APPROVED OUTLINE", "Generate", "{", "}", "[", "]"))]
        return " ".join(lines) if lines else "A gripping dramatic confrontation."

    def _extract_characters(self, user_prompt: str) -> List[Dict[str, Any]]:
        if "PROJECT CHARACTERS:" in user_prompt:
            part = user_prompt.split("PROJECT CHARACTERS:", 1)[1]
            for sep in ["APPROVED OUTLINE:", "TARGET SCENE COUNT:", "USER PREMISE"]:
                if sep in part:
                    part = part.split(sep, 1)[0]
            try:
                data = extract_json_from_llm(part)
                if isinstance(data, list):
                    return data
            except Exception:
                pass
        return []

    def _extract_outline(self, user_prompt: str) -> Dict[str, Any]:
        if "APPROVED OUTLINE" in user_prompt:
            after = user_prompt.split("APPROVED OUTLINE", 1)[1]
            if ":" in after:
                part = after.split(":", 1)[1]
            else:
                part = after
            try:
                data = extract_json_from_llm(part)
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {}

    def _generate_title(self, premise: str) -> str:
        m = re.search(r'(?:title|episode)\s*[:\-]\s*([^\n\.,;]+)', premise, re.IGNORECASE)
        if m and len(m.group(1).strip()) > 3:
            return m.group(1).strip().title()

        clean = re.sub(r'[@#\n\r]', ' ', premise)
        clean = re.sub(r'\s+', ' ', clean).strip()
        words = clean.split()
        if not words:
            return "A Tale of Secrets"

        if len(words) <= 4:
            return clean.title()

        lead_words = " ".join(words[:4]).rstrip(",:;.-").title()
        prefixes = ("The ", "A ", "In ", "Echoes", "Shadows", "Beyond", "Chronicles", "Secrets")
        if any(lead_words.startswith(p) for p in prefixes):
            return lead_words
        return f"Chronicles of {lead_words}"

    def _determine_sound_effect(self, text: str) -> Optional[str]:
        lower = text.lower()
        if any(w in lower for w in ["gunshot", "shoot", "firearm", "bullet"]):
            return "sharp echoing gunshot in enclosed corridor"
        if any(w in lower for w in ["explosion", "blast", "bomb", "detonate"]):
            return "deep resonant explosion rumble"
        if any(w in lower for w in ["door", "latch", "slam"]):
            return "heavy metal door slamming shut"
        if any(w in lower for w in ["glass", "shatter", "window"]):
            return "glass window shattering across concrete"
        if any(w in lower for w in ["car", "tire", "screech", "crash"]):
            return "loud tire screech and impact crash"
        if any(w in lower for w in ["alarm", "siren"]):
            return "pulsing emergency klaxon alarm siren"
        # Natural story: no unnecessary ambient noise by default
        return None

    def _build_mock_scene_for_beat(self, idx: int, beat: str, characters: List[Dict[str, Any]], total_beats: int = 3, user_instruction: str = "") -> Dict[str, Any]:
        if not characters:
            characters = [{"name": "Protagonist", "tag": "@protagonist", "description": "sharp focused individual, 30yo", "speaker_slot": 0}]

        emotion_pairs = [
            ("[tense] [whisper]", "[worried]"),
            ("[urgent]", "[scared]"),
            ("[calm] [hesitant]", "[confident]"),
            ("[surprised]", "[urgent]"),
        ]
        feat_chars = characters[:2] if len(characters) >= 2 else [characters[0]]
        speaker_names = [c.get("name", "Speaker") for c in feat_chars]
        speaker_title = " & ".join(speaker_names) if len(speaker_names) > 1 else speaker_names[0]

        is_opening_narration = (
            idx == 1
            and any(
                k in beat.lower()
                for k in ("opening narration", "narrator", "narrated", "no dialogue", "without dialogue", "visual opening")
            )
            and "pure silent" not in beat.lower()
            and not user_instruction
        )
        sfx = self._determine_sound_effect(beat)

        if is_opening_narration:
            desc_anchor = f"{feat_chars[0].get('name')} ({feat_chars[0].get('description')})"
            narration_text = (
                f"NARRATOR: [calm] [storytelling] The story begins inside a vivid moment where {beat[:70]} "
                "reveals the real tensions beneath everyday appearances. [dramatic] Just as everyone assumes things are quiet, "
                "the next moment is about to change everything..."
            )
            base_image_prompt = (
                f"Cinematic 35mm film photograph of an atmospheric opening scene featuring {desc_anchor} "
                f"in a vivid real-world environment ({beat[:60]}), volumetric lighting, raw photo, realistic skin texture, "
                "deep depth of field, sharp background details, 9:16 portrait composition, 8k, strictly not animated, not cartoon"
            )
            return {
                "scene_number": idx,
                "scene_heading": f"Scene {idx}: {beat[:45]}",
                "speaker": "Narrator",
                "speaker_slot": 0,
                "featured_character_names": [],
                "dialogue": narration_text,
                "image_prompt": base_image_prompt,
                "sfx_prompt": sfx,
                "sfx_duration": 3.0 if sfx else None,
            }

        is_silent_opening = (
            idx == 1
            and "pure silent" in beat.lower()
            and not user_instruction
        )

        if is_silent_opening:
            desc_anchor = f"{feat_chars[0].get('name')} ({feat_chars[0].get('description')})"
            base_image_prompt = (
                f"Cinematic 35mm film photograph of an atmospheric opening shot establishing {desc_anchor} "
                f"in a vivid real-world environment ({beat[:60]}), volumetric lighting, raw photo, realistic skin texture, "
                "deep depth of field, sharp background details, 9:16 portrait composition, 8k, strictly not animated, not cartoon"
            )
            return {
                "scene_number": idx,
                "scene_heading": f"Scene {idx}: {beat[:45]}",
                "speaker": "Visual Opening",
                "speaker_slot": int(feat_chars[0].get("speaker_slot", 0)),
                "featured_character_names": [],
                "dialogue": "",
                "image_prompt": base_image_prompt,
                "sfx_prompt": sfx,
                "sfx_duration": 3.0 if sfx else None,
            }

        beat_core = re.sub(r"^(?:Scene|Slide)\s*\d+\s*[:\-–—]?\s*", "", (beat or "").strip(), flags=re.IGNORECASE).strip()
        beat_core = re.sub(r"\s+", " ", beat_core)[:90].rstrip(".,;: ") or f"moment {idx}"

        c0_templates = [
            f"Did you catch what just happened with {beat_core}?",
            f"Wait—look at {beat_core}, something feels off.",
            f"I didn't expect {beat_core} to turn out like this.",
            f"Hold on, we need to deal with {beat_core} right now.",
            f"Notice how {beat_core} changes everything between us?",
            f"Let's take this step by step around {beat_core}.",
        ]
        c1_templates = [
            f"Yeah, and {beat_core} is only half of it.",
            f"Stay calm—let's see where {beat_core} leads next.",
            f"Honestly, {beat_core} caught me off guard too.",
            f"Right, no rushing now while {beat_core} unfolds.",
            f"I'm listening—tell me what you noticed about {beat_core}.",
            f"Don't worry, we'll handle {beat_core} together.",
        ]

        dialogue_lines = []
        for c_idx, char in enumerate(feat_chars):
            slot = char.get("speaker_slot", c_idx)
            slot_num = slot[1:] if isinstance(slot, str) and slot.startswith("S") else str(slot)
            em_tag = emotion_pairs[(idx - 1) % len(emotion_pairs)][c_idx % 2]
            thought_prefix = "[thought] " if any(w in beat.lower() for w in ["think", "thought", "wonder", "suspect", "inner", "ponder"]) and c_idx == 1 else ""

            if c_idx == 0:
                if user_instruction:
                    line = f"S{slot_num}: {em_tag} {user_instruction.strip()}"
                elif idx == 1:
                    line = f"S{slot_num}: {em_tag} Look closely... {beat_core} is just starting."
                elif total_beats > 1 and idx == total_beats:
                    line = f"S{slot_num}: {em_tag} Everything comes down to {beat_core} right now."
                else:
                    line = f"S{slot_num}: {em_tag} {c0_templates[(idx - 1) % len(c0_templates)]}"
            else:
                if idx == 1:
                    line = f"S{slot_num}: {thought_prefix}{em_tag} Keep watching—something about {beat_core} stands out."
                elif total_beats > 1 and idx == total_beats:
                    line = f"S{slot_num}: {thought_prefix}{em_tag} No turning back after {beat_core}."
                else:
                    line = f"S{slot_num}: {thought_prefix}{em_tag} {c1_templates[(idx - 1) % len(c1_templates)]}"

            dialogue_lines.append(line)

        dialogue_formatted = "\n".join(dialogue_lines)
        sfx = self._determine_sound_effect(beat)

        if len(feat_chars) > 1:
            char_desc = (
                f"{feat_chars[0].get('name')} ({feat_chars[0].get('description')}) standing half-turned toward "
                f"{feat_chars[1].get('name')} ({feat_chars[1].get('description')}), one hand mid-gesture as the conversation begins "
                f"while {feat_chars[1].get('name')} listens attentively facing across the room"
            )
        else:
            char_desc = (
                f"{feat_chars[0].get('name')} ({feat_chars[0].get('description')}) pausing in an expressive opening stance, "
                "one hand near a surface prop with eyes focused on the unfolding moment"
            )

        base_image_prompt = (
            f"Cinematic 35mm film photograph of {char_desc}; in the foreground sit wooden tabletop textures and everyday household objects, "
            f"mid-ground shows detailed room architecture, painted walls, framed doorways, curtains, and natural prop clutter reflecting {beat_core}, "
            "with warm interior practical lighting balanced against natural window/outdoor depth in the crisp background, "
            "volumetric lighting, raw photo, realistic skin texture, deep depth of field, sharp background details, 9:16 portrait composition, 8k, strictly not animated, not cartoon"
        )
        enriched_image_prompt = enrich_image_prompt_with_expressions(base_image_prompt, dialogue_formatted, feat_chars)

        return {
            "scene_number": idx,
            "scene_heading": f"Scene {idx}: {beat[:45]}",
            "speaker": speaker_title,
            "speaker_slot": int(feat_chars[0].get("speaker_slot", 0)),
            "featured_character_names": speaker_names,
            "dialogue": dialogue_formatted,
            "image_prompt": enriched_image_prompt,
            "sfx_prompt": sfx,
            "sfx_duration": 3.0 if sfx else None,
        }

    async def generate_text(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        # Check if asked to modify a single slide
        if "MODIFICATION INSTRUCTION:" in user_prompt:
            characters = self._extract_characters(user_prompt)
            current_slide = {}
            if "CURRENT SLIDE JSON:" in user_prompt:
                part = user_prompt.split("CURRENT SLIDE JSON:", 1)[1].split("MODIFICATION INSTRUCTION:", 1)[0]
                try:
                    parsed = extract_json_from_llm(part)
                    if isinstance(parsed, dict):
                        current_slide = parsed
                except Exception:
                    pass
            instr_m = re.search(r"MODIFICATION INSTRUCTION:\s*\n(.*?)(?=\n\nRewrite/refine|\Z)", user_prompt, re.DOTALL)
            instruction = instr_m.group(1).strip() if instr_m else ""
            scene_num = int(current_slide.get("scene_number", 1))
            orig_dlg = str(current_slide.get("dialogue", "S0: [calm] We need to talk.")).strip()
            tags = re.findall(r"\[[^\]]+\]", instruction)
            tag_prefix = (" ".join(tags) + " ") if tags else "[confident] "
            first_line = orig_dlg.splitlines()[0] if orig_dlg else "S0: We need to talk."
            slot_m = re.match(r"^(S\d+:\s*)", first_line)
            slot_prefix = slot_m.group(1) if slot_m else "S0: "
            updated_dlg = f"{slot_prefix}{tag_prefix}({instruction[:60]})".replace("(", "").replace(")", "") if "replace" in instruction.lower() else f"{orig_dlg} {' '.join(tags)}".strip()
            if not tags and instruction:
                updated_dlg = f"{slot_prefix}{tag_prefix}{instruction[:120]}"

            feat_names = [c.get("name") for c in characters[:2]] if characters else ["Protagonist"]
            res_obj = {
                "scene_number": scene_num,
                "scene_heading": current_slide.get("scene_heading") or f"Scene {scene_num}: Revised Moment",
                "speaker": " & ".join(feat_names) if len(feat_names) > 1 else feat_names[0],
                "speaker_slot": int(characters[0].get("speaker_slot", 0)) if characters else 0,
                "featured_character_names": feat_names,
                "dialogue": updated_dlg,
                "image_prompt": current_slide.get("image_prompt") or f"Cinematic 35mm film photograph reflecting {instruction[:80]}, 9:16 portrait composition, deep depth of field, sharp background details, raw photo, realistic skin texture, hyperrealistic, 8k, strictly not animated",
                "sfx_prompt": current_slide.get("sfx_prompt"),
                "sfx_duration": current_slide.get("sfx_duration"),
            }
            return json.dumps(res_obj)

        # Check if asked for a single slide screenplay
        if "CURRENT TARGET BEAT:" in user_prompt or "SINGLE SLIDE SCREENPLAY TASK" in user_prompt:
            characters = self._extract_characters(user_prompt)
            num_m = re.search(r"TARGET SLIDE NUMBER:\s*(\d+)", user_prompt)
            idx = int(num_m.group(1)) if num_m else 1
            total_m = re.search(r"TOTAL PLANNED SLIDES:\s*(\d+)", user_prompt)
            total_beats = int(total_m.group(1)) if total_m else max(idx + 1, 5)
            beat_m = re.search(r"CURRENT TARGET BEAT:\s*\n(.*)", user_prompt)
            beat = beat_m.group(1).strip() if beat_m else f"Scene {idx}: Dramatic beat"
            instr_m = re.search(r"USER DIRECTION FOR THIS SLIDE:\s*\n(.*?)(?=\n\n|\Z)", user_prompt, re.DOTALL)
            user_instr = instr_m.group(1).strip() if instr_m else ""
            scene_obj = self._build_mock_scene_for_beat(idx, beat, characters, total_beats=total_beats, user_instruction=user_instr)

            # Honor injected/allocated dialogue_slice & visual shot plan if passed
            inj_m = re.search(
                r"USER INJECTED MATERIAL FOR THIS SLIDE[^\n]*:\s*\n(.*?)(?=\n\n(?:USER DIRECTION|ANTI-REPETITION)|\Z)",
                user_prompt,
                re.DOTALL,
            )
            if inj_m and inj_m.group(1).strip():
                inj_raw = inj_m.group(1).strip()
                parsed_applied = False
                if inj_raw.startswith("{") or inj_raw.startswith("[{") or inj_raw.startswith('["'):
                    try:
                        parsed_inj = extract_json_from_llm(inj_raw)
                        if isinstance(parsed_inj, dict) and parsed_inj.get("dialogue"):
                            scene_obj["dialogue"] = str(parsed_inj["dialogue"])
                            parsed_applied = True
                        elif isinstance(parsed_inj, list):
                            lines = [str(it.get("dialogue", "")) for it in parsed_inj if isinstance(it, dict) and it.get("dialogue")]
                            if lines:
                                scene_obj["dialogue"] = "\n".join(lines)
                                parsed_applied = True
                    except Exception:
                        pass
                if not parsed_applied:
                    scene_obj["dialogue"] = inj_raw

            shot_m = re.search(r"- Camera Framing & Blocking:\s*(.*)", user_prompt)
            loc_m = re.search(r"- Location Anchor:\s*(.*)", user_prompt)
            if shot_m or loc_m:
                shot_txt = shot_m.group(1).strip() if shot_m else ""
                loc_txt = loc_m.group(1).strip() if loc_m else ""
                scene_obj["image_prompt"] = (
                    f"Cinematic 35mm film photograph framed at {loc_txt or 'scene location'}: {shot_txt or beat}. "
                    + scene_obj["image_prompt"]
                )
            return json.dumps(scene_obj) if json_mode else str(scene_obj)

        # Check if asked for screenplay scenes first
        if "screenplay" in system_prompt.lower() or "APPROVED OUTLINE:" in user_prompt:
            outline = self._extract_outline(user_prompt)
            characters = self._extract_characters(user_prompt)
            beats = outline.get("narrative_beats") or [
                "Scene 1: Opening setup and initial revelation",
                "Scene 2: Conflict escalation and mounting stakes",
                "Scene 3: Dramatic resolution and cliffhanger"
            ]
            scenes = [
                self._build_mock_scene_for_beat(idx, beat, characters, total_beats=len(beats))
                for idx, beat in enumerate(beats, start=1)
            ]
            return json.dumps(scenes) if json_mode else str(scenes)

        # If asked for outline
        if "outline" in system_prompt.lower() or "USER PREMISE & STORY REQUIREMENTS:" in user_prompt:
            premise = self._extract_premise(user_prompt)
            characters = self._extract_characters(user_prompt)
            title = self._generate_title(premise)
            smart_pace_on = "SMART VISUAL PACING" in system_prompt or "SMART PACING ON" in user_prompt

            chars_used = []
            if characters:
                for idx, c in enumerate(characters):
                    role = "Lead Protagonist" if idx == 0 else ("Key Partner" if idx == 1 else "Supporting Figure")
                    chars_used.append({
                        "name": c.get("name", f"Character {idx+1}"),
                        "tag": c.get("tag", f"@{c.get('name', 'hero').lower()}"),
                        "role_in_episode": role
                    })
            else:
                chars_used = [{"name": "Lead Protagonist", "tag": "@protagonist", "role_in_episode": "Lead"}]

            lead_name = chars_used[0]["name"]
            sec_name = chars_used[1]["name"] if len(chars_used) > 1 else lead_name

            # When user-injected JSON script is present in prompt, honor real split/merge pacing deterministically
            if "USER INJECTED SCRIPT / DIALOGUE / PARTIAL STORYLINE JSON:" in user_prompt:
                from app.core.scene_pacing import extract_raw_scenes_from_payload, smart_pace_raw_scenes
                part = user_prompt.split("USER INJECTED SCRIPT / DIALOGUE / PARTIAL STORYLINE JSON:", 1)[1]
                for stop_marker in ("SMART ORCHESTRATION INSTRUCTIONS FOR INJECTED DATA:", "USER PREMISE & STORY REQUIREMENTS:"):
                    if stop_marker in part:
                        part = part.split(stop_marker, 1)[0]
                try:
                    injected_obj = extract_json_from_llm(part)
                    raw_scenes, meta = extract_raw_scenes_from_payload(injected_obj, default_premise=premise)
                    _, plans, summary = smart_pace_raw_scenes(
                        raw_scenes,
                        characters=characters,
                        primary_setting=meta.get("primary_setting", ""),
                        smart_pace=smart_pace_on,
                    )
                    res = {
                        "title": meta.get("title") or title,
                        "logline": meta.get("logline") or (premise[:140] + ("." if premise and not premise.endswith(".") else "")),
                        "primary_setting": meta.get("primary_setting") or f"Grounded real-world environment framing {lead_name} and {sec_name}",
                        "synopsis": premise,
                        "characters_used": chars_used,
                        "narrative_beats": [p["beat"] for p in plans],
                        "scene_plans": plans,
                        "optimization_summary": summary,
                    }
                    return json.dumps(res) if json_mode else f"Title: {res['title']}\nLogline: {res['logline']}"
                except Exception:
                    pass

            target_scenes = 5
            match = re.search(r"(?:Generate exactly|Use ~)\s*(\d+)\s*(?:distinct narrative|scene\(s\))", user_prompt)
            if match:
                target_scenes = max(1, int(match.group(1)))

            beats = []
            scene_plans = []
            silent_opening_premise = any(
                k in premise.lower()
                for k in ("opening scene", "opening narration", "no dialogue", "silent opening", "visual opening", "without dialogue")
            )
            split_premise = smart_pace_on and bool(
                re.search(r"\b(?:doorbell|door\s*bell|opens?\s+(?:the\s+)?door|walks?\s+(?:over\s+)?to)\b", premise, re.IGNORECASE)
            )
            for i in range(1, target_scenes + 1):
                if i == 1:
                    if silent_opening_premise:
                        beat_txt = f"Scene 1: Opening Narration (no dialogue) - Sets up the current situation and premise of {premise[:60]}, closing on a transition hook into Scene 2."
                    elif split_premise:
                        beat_txt = f"Scene 1: Living Room Sofa Conversation - {lead_name} and {sec_name} talk on the sofa until the doorbell chimes."
                    else:
                        beat_txt = f"Scene 1: Inciting Hook - {lead_name} discovers the first sign of trouble regarding {premise[:70]}."
                elif split_premise and i == 2:
                    beat_txt = f"Scene 2: Front Doorway Cut - {sec_name} walks over and opens the front door to investigate."
                elif i == target_scenes:
                    beat_txt = f"Scene {i}: Critical Climax - A tense confrontation and revelation forces a decisive turning point."
                else:
                    beat_txt = f"Scene {i}: Escalation & Discovery - {sec_name} and {lead_name} uncover an unexpected obstacle as stakes escalate."
                beats.append(beat_txt)
                scene_plans.append({
                    "scene_number": i,
                    "beat": beat_txt,
                    "location_anchor": "Apartment Front Doorway" if (split_premise and i == 2) else ("Living Room Sofa" if (split_premise and i == 1) else f"Scene {i} Setting"),
                    "visual_shot": f"Single photorealistic 9:16 composition matching {beat_txt}",
                    "pace_action": "split" if (split_premise and i in (1, 2)) else "kept",
                    "source_scene_numbers": [1] if (split_premise and i in (1, 2)) else [i],
                    "pace_reason": (
                        "Split sofa conversation and doorway entrance into separate camera shots."
                        if (split_premise and i in (1, 2))
                        else ""
                    ),
                    "dialogue_slice": "",
                    "sfx_prompt": "sharp apartment doorbell chime ringing" if (split_premise and i == 1) else None,
                    "sfx_timing": {"mode": "after", "gap_sec": 0.4, "insert_pause": True, "volume": 0.85} if (split_premise and i == 1) else None,
                })

            res = {
                "title": title,
                "logline": premise[:140] + ("." if not premise.endswith(".") else ""),
                "synopsis": premise,
                "characters_used": chars_used,
                "narrative_beats": beats,
                "scene_plans": scene_plans,
                "optimization_summary": {
                    "original_scene_count": target_scenes - 1 if split_premise and target_scenes > 1 else target_scenes,
                    "optimized_scene_count": len(beats),
                    "split_count": 1 if split_premise else 0,
                    "merged_count": 0,
                    "notes": ["Split sofa conversation and doorway opening into separate visual slides."] if split_premise else [],
                },
            }
            return json.dumps(res) if json_mode else f"Title: {res['title']}\nLogline: {res['logline']}"

        return "Response generated successfully."

class MockImageProvider(BaseImageProvider):
    async def generate_image(
        self,
        prompt: str,
        negative_prompt: str = "",
        reference_images: Optional[List[str]] = None,
        custom_width: int = 1152,
        custom_height: int = 2048,
        seed: int = 0,
        randomize_seed: bool = True,
        session: Any = None,
        **kwargs
    ) -> str:
        # Generate a stylized 9:16 portrait placeholder using PIL
        img = Image.new("RGB", (custom_width, custom_height), color=(18, 22, 34))
        draw = ImageDraw.Draw(img)
        
        # Draw gradient or border
        draw.rectangle([20, 20, custom_width - 20, custom_height - 20], outline=(60, 90, 150), width=4)
        draw.rectangle([40, 40, custom_width - 40, custom_height - 40], outline=(30, 45, 80), width=2)
        
        # Draw info
        header_text = "REALISTAN 9:16 PORTRAIT [PREVIEW MOCK]"
        draw.text((60, 80), header_text, fill=(0, 220, 255))
        
        # Wrap prompt text
        prompt_snippet = (prompt[:180] + "...") if len(prompt) > 180 else prompt
        draw.text((60, 140), f"Prompt: {prompt_snippet}", fill=(220, 220, 220))
        
        if reference_images:
            draw.text((60, 240), f"Attached Character References: {len(reference_images)} images", fill=(100, 255, 150))
        
        draw.text((60, custom_height - 120), f"Resolution: {custom_width}x{custom_height} (Portrait 9:16)", fill=(150, 150, 150))
        
        filename = f"img_mock_{uuid.uuid4().hex[:8]}.png"
        filepath = settings.MEDIA_DIR / filename
        img.save(filepath, "PNG")
        return str(filepath)

class MockTTSProvider(BaseTTSProvider):
    async def generate_speech(
        self,
        script: str,
        speaker_samples: Optional[Dict[int, str]] = None,
        speaker_transcripts: Optional[Dict[int, str]] = None,
        speaker_genders: Optional[Dict[int, str]] = None,
        speaker_names: Optional[Dict[int, str]] = None,
        director_note: str = "",
        session: Any = None,
        timings_out: Optional[List[Dict[str, Any]]] = None,
        **kwargs
    ) -> str:
        from app.core.audio_utils import build_normalized_turn_timings, estimate_turn_acoustic_profile
        from app.core.dialogue_processor import parse_sequential_dialogue_turns

        turns = parse_sequential_dialogue_turns(script, include_narration=True)
        pause_duration = 0.30
        if turns:
            turn_durs = [
                max(
                    0.9,
                    estimate_turn_acoustic_profile(
                        t.get("tts_text") or t.get("raw_line") or "",
                        t.get("clean_text") or "",
                    )["weight"] / 14.0,
                )
                for t in turns
            ]
            duration = sum(turn_durs) + pause_duration * max(0, len(turn_durs) - 1)
        else:
            turn_durs = []
            duration = max(2.0, len(script) / 14.0)

        filename = f"tts_mock_{uuid.uuid4().hex[:8]}.wav"
        filepath = settings.MEDIA_DIR / filename
        
        sample_rate = 24000
        total_samples = int(sample_rate * duration)
        
        # Synthesize a soft warm tone
        with wave.open(str(filepath), 'wb') as wav_file:
            wav_file.setnchannels(1)  # Mono
            wav_file.setsampwidth(2)  # 16-bit
            wav_file.setframerate(sample_rate)
            
            freq = 280.0
            data = bytearray()
            for i in range(total_samples):
                # Gentle decay
                volume = 0.25 * math.sin(math.pi * i / total_samples)
                val = int(volume * 32767.0 * math.sin(2.0 * math.pi * freq * i / sample_rate))
                data.extend(struct.pack('<h', val))
            wav_file.writeframes(data)

        if timings_out is not None and turns:
            turn_meta = [
                {
                    "slot": t["slot"],
                    "bubble_type": t["bubble_type"],
                    "text": t["clean_text"],
                    "raw_text": t.get("tts_text") or t.get("clean_text") or "",
                }
                for t in turns
            ]
            timings_out.clear()
            timings_out.extend(
                build_normalized_turn_timings(
                    turn_meta,
                    turn_durs,
                    duration,
                    pause_duration=pause_duration if len(turns) > 1 else 0.0,
                )
            )
            
        return str(filepath)

class MockSFXProvider(BaseSFXProvider):
    async def generate_sfx(
        self,
        prompt: str,
        duration: float = 3.0,
        session: Any = None,
        **kwargs
    ) -> str:
        filename = f"sfx_mock_{uuid.uuid4().hex[:8]}.wav"
        filepath = settings.SFX_CACHE_DIR / filename
        
        sample_rate = 24000
        total_samples = int(sample_rate * max(1.0, duration))
        
        with wave.open(str(filepath), 'wb') as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(sample_rate)
            
            data = bytearray()
            freq = 140.0
            for i in range(total_samples):
                # Subtle resonant rumble
                volume = 0.15 * math.exp(-2.0 * i / total_samples)
                val = int(volume * 32767.0 * math.sin(2.0 * math.pi * freq * i / sample_rate))
                data.extend(struct.pack('<h', val))
            wav_file.writeframes(data)
            
        return str(filepath)
