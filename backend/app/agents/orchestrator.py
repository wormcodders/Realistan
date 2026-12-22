import json
import logging
from typing import List, Dict, Any, Optional

from app.providers.registry import ProviderRegistry
from app.providers.mock_providers import MockLLMProvider
from app.models.character import Character
from app.core.json_utils import extract_json_from_llm
from app.core.scene_pacing import (
    MAX_MERGED_TURNS,
    extract_raw_scenes_from_payload,
    smart_pace_raw_scenes,
)

logger = logging.getLogger("OrchestratorAgent")


class OrchestratorAgent:
    BASE_SYSTEM_PROMPT = """You are the Lead Narrative Orchestrator for Realistan Studio, an AI video production pipeline creating compelling short-form narrative episodes in portrait 9:16 format.

Your mission:
1. Take the user's story premise, requirements, target scene count, and tone preferences.
2. Review the registered Project Characters provided in the context. If the user mentions '@character_name', weave their specific backstory, visual traits, and personality seamlessly into the plot.
3. Establish a rich, vivid PRIMARY SETTING (the common supporting background environment) that grounds the entire story world and remains consistent across all scenes of this project.
4. Produce a structured Episode Outline in valid JSON format.
5. OPENING NARRATION SCENE RULE: If the user's premise or injected script includes an opening scene/shot with no character dialogue (establishing shot, atmosphere, or situation setup before characters speak), reflect that explicitly as Scene 1 (e.g., "Scene 1: Opening Narration - Establishes the current situation, story premise, and closes on a hook continuing into Scene 2 (no dialogue)") so Slide 1 renders cleanly with voiceover narration and subtitles instead of speech bubbles."""

    STRICT_COUNT_ADDENDUM = """
6. IMPORTANT: Adhere strictly to the requested TARGET SCENE COUNT. The "narrative_beats" array MUST contain exactly that number of distinct scene beats (numbered Scene 1 through Scene N).

JSON Schema:
{
  "title": "String (engaging episode title)",
  "logline": "String (1-2 sentences summarizing the dramatic core)",
  "primary_setting": "String (concise architectural style, palette, and location names where the episode unfolds — do NOT combine multiple times of day into one single frame)",
  "synopsis": "String (summary of the storyline)",
  "characters_used": [
    {
      "name": "String",
      "tag": "@tag",
      "role_in_episode": "String"
    }
  ],
  "narrative_beats": [
    "Scene 1: Opening hook and discovery",
    "Scene 2: Rising conflict"
  ]
}

Only return valid JSON."""

    SMART_PACING_ADDENDUM = f"""
6. SMART VISUAL PACING ENGINE (1 SCENE = 1 DISTINCT CAMERA IMAGE):
   Treat TARGET SCENE COUNT (or raw JSON length) as a pacing guideline, NOT a rigid lock. Optimize every beat for visual clarity and zero wasted image generations:
   - WHEN TO SPLIT A SCENE (1 -> N): If one scene/beat contains TWO OR MORE distinct visual states, camera locations, or physical blocking changes required for viewers to follow the story (for example: two people talking on a sofa, then the doorbell rings and one walks over to open the door; stepping out onto a balcony; moving to another room; unboxing/revealing an important prop), SPLIT it into consecutive scenes in "scene_plans" and "narrative_beats" with `"pace_action": "split"`.
     * Partition dialogue chronologically across the split slides without dropping any lines.
     * Keep shared apartment/room style anchors from "primary_setting" across split parts while shifting `location_anchor` and `visual_shot` (e.g., "Living Room Sofa" -> "Apartment Front Doorway").
     * Place trigger SFX causing movement (doorbell, knock, phone chime) at the END (`{{"mode": "after", "gap_sec": 0.4, "insert_pause": true, "volume": 0.85}}`) of the pre-cut slide, and arrival/action SFX (door opening, creaking, outside footsteps) at the START (`{{"mode": "before", "gap_sec": 0.6, "insert_pause": true, "volume": 0.85}}`) of the post-cut slide.
   - WHEN TO MERGE ADJACENT SCENES (N -> 1): If two or more consecutive scenes occur in the EXACT SAME location/background, same lighting/time-of-day, same characters on screen, with NO physical movement, NO new entrances/exits, <= {MAX_MERGED_TURNS} total turns, and non-colliding SFX (pure static back-and-forth conversation), MERGE them into ONE scene (`"pace_action": "merged"`). Realistan plays unlimited dialogue bubbles sequentially one-by-one over that single image!
     * Concatenate dialogue turns sequentially in chronological order without deleting lines.
     * Never merge an Opening Narration / Visual Opening Scene 1 into Scene 2.
     * If the second merged part has a natural SFX cue (and the first does not), assign it to `sfx_timing` at the exact turn boundary: `{{"mode": "between", "after_turn_index": <last_0based_turn_index_of_part_1>, "gap_sec": 1.0, "insert_pause": true, "volume": 0.85}}`.

JSON Schema:
{{
  "title": "String (engaging episode title)",
  "logline": "String (1-2 sentences summarizing the dramatic core)",
  "primary_setting": "String (concise architectural style, palette, and locations across the episode)",
  "synopsis": "String (summary of the storyline)",
  "characters_used": [
    {{
      "name": "String",
      "tag": "@tag",
      "role_in_episode": "String"
    }}
  ],
  "narrative_beats": [
    "Scene 1: ...",
    "Scene 2: ..."
  ],
  "scene_plans": [
    {{
      "scene_number": 1,
      "beat": "Scene 1: ...",
      "location_anchor": "Specific room or framing spot (e.g., Living Room Sofa)",
      "visual_shot": "Concrete visual composition, character poses, and camera framing for THIS slide's image",
      "pace_action": "kept | split | merged | created",
      "source_scene_numbers": [1],
      "pace_reason": "Brief reason if split or merged, else empty string",
      "dialogue_slice": "Optional exact S0:/S1:/NARRATOR: lines allocated to this slide when injected JSON was provided",
      "sfx_prompt": null,
      "sfx_timing": null
    }}
  ],
  "optimization_summary": {{
    "original_scene_count": 3,
    "optimized_scene_count": 4,
    "split_count": 1,
    "merged_count": 0,
    "notes": ["Concise visual optimization log"]
  }}
}}

Only return valid JSON."""

    # Preserve `.SYSTEM_PROMPT` attribute compatibility for existing imports/tests
    SYSTEM_PROMPT = BASE_SYSTEM_PROMPT + SMART_PACING_ADDENDUM

    @staticmethod
    def _build_default_scene_plans(
        beats: List[str],
        primary_setting: str,
        default_action: str = "kept",
    ) -> List[Dict[str, Any]]:
        return [
            {
                "scene_number": idx,
                "beat": beat,
                "location_anchor": primary_setting[:80] if primary_setting else f"Scene {idx} Setting",
                "visual_shot": f"Photorealistic 9:16 single camera composition capturing {beat}",
                "pace_action": default_action,
                "source_scene_numbers": [idx],
                "pace_reason": "",
                "dialogue_slice": "",
                "sfx_prompt": None,
                "sfx_timing": None,
            }
            for idx, beat in enumerate(beats, start=1)
        ]

    @classmethod
    def _normalize_outline_data(
        cls,
        data: Dict[str, Any],
        premise: str,
        characters: List[Character],
        target_scenes: int,
        original_scene_count: int,
        smart_pace: bool,
        injected_data: Optional[Any],
    ) -> Dict[str, Any]:
        if "characters_used" not in data or not isinstance(data["characters_used"], list):
            data["characters_used"] = [{"name": c.name, "tag": c.tag, "role_in_episode": "Lead"} for c in characters]

        data.setdefault("title", "Episode: " + (premise[:40] if premise else "Untitled"))
        data.setdefault("logline", premise[:120] if premise else "A dramatic episode.")
        data.setdefault("synopsis", premise or "Episode storyline.")
        if not data.get("primary_setting"):
            data["primary_setting"] = f"A vivid, detailed real-world environment setting for {(premise or 'this episode')[:80]}"

        primary_setting = str(data.get("primary_setting") or "")

        # Normalize narrative_beats
        raw_beats = data.get("narrative_beats", [])
        normalized_beats: List[str] = []
        if isinstance(raw_beats, list):
            for idx, b in enumerate(raw_beats, start=1):
                if isinstance(b, dict):
                    b_num = b.get("beat_number", idx)
                    b_title = b.get("title", "")
                    b_desc = b.get("description", b.get("beat", ""))
                    if b_title and b_desc:
                        normalized_beats.append(f"Scene {b_num}: {b_title} - {b_desc}")
                    elif b_desc:
                        normalized_beats.append(f"Scene {b_num}: {b_desc}")
                    elif b_title:
                        normalized_beats.append(f"Scene {b_num}: {b_title}")
                    else:
                        normalized_beats.append(f"Scene {b_num}: {json.dumps(b)}")
                elif isinstance(b, str) and b.strip():
                    normalized_beats.append(b.strip())
                else:
                    normalized_beats.append(str(b))

        raw_plans = data.get("scene_plans")
        normalized_plans: List[Dict[str, Any]] = []
        if isinstance(raw_plans, list) and raw_plans:
            for idx, p in enumerate(raw_plans, start=1):
                if not isinstance(p, dict):
                    continue
                beat_str = str(
                    p.get("beat")
                    or (normalized_beats[idx - 1] if idx - 1 < len(normalized_beats) else f"Scene {idx}: Dramatic moment")
                ).strip()
                action = str(p.get("pace_action") or "kept").strip().lower()
                if action not in ("kept", "split", "merged", "created"):
                    action = "kept"
                src_nums = p.get("source_scene_numbers")
                if not isinstance(src_nums, list):
                    src_nums = [idx]
                normalized_plans.append({
                    "scene_number": idx,
                    "beat": beat_str,
                    "location_anchor": str(p.get("location_anchor") or primary_setting[:80] or f"Location {idx}").strip(),
                    "visual_shot": str(p.get("visual_shot") or f"Single continuous shot for {beat_str}").strip(),
                    "pace_action": action,
                    "source_scene_numbers": [int(n) for n in src_nums if isinstance(n, (int, float))],
                    "pace_reason": str(p.get("pace_reason") or "").strip(),
                    "dialogue_slice": str(p.get("dialogue_slice") or "").strip(),
                    "sfx_prompt": p.get("sfx_prompt") if p.get("sfx_prompt") else None,
                    "sfx_timing": p.get("sfx_timing") if isinstance(p.get("sfx_timing"), dict) else None,
                })

        if normalized_plans and not normalized_beats:
            normalized_beats = [p["beat"] for p in normalized_plans]

        if not normalized_beats:
            normalized_beats = [
                f"Scene {i}: Progression & discovery regarding {(premise or 'story')[:35]}"
                for i in range(1, max(1, target_scenes) + 1)
            ]
            if normalized_beats:
                normalized_beats[0] = f"Scene 1: Introduction of {(premise or 'story')[:40]}"
                if len(normalized_beats) > 1:
                    normalized_beats[-1] = f"Scene {len(normalized_beats)}: Dramatic climax and cliffhanger"

        if not normalized_plans:
            normalized_plans = cls._build_default_scene_plans(normalized_beats, primary_setting)
        elif len(normalized_plans) < len(normalized_beats):
            extra = cls._build_default_scene_plans(
                normalized_beats[len(normalized_plans):],
                primary_setting,
            )
            for offset, item in enumerate(extra, start=len(normalized_plans) + 1):
                item["scene_number"] = offset
                item["source_scene_numbers"] = [offset]
                normalized_plans.append(item)
        elif len(normalized_beats) < len(normalized_plans):
            normalized_beats = [p["beat"] for p in normalized_plans]

        # Ensure every scene_plan's beat stays synced cleanly with narrative_beats
        for idx, plan in enumerate(normalized_plans):
            plan["scene_number"] = idx + 1
            if idx < len(normalized_beats) and normalized_beats[idx]:
                plan["beat"] = normalized_beats[idx]
            else:
                normalized_beats.append(plan["beat"])

        data["narrative_beats"] = normalized_beats
        data["scene_plans"] = normalized_plans

        # Build / normalize optimization_summary
        raw_summary = data.get("optimization_summary") if isinstance(data.get("optimization_summary"), dict) else {}
        split_sources = set()
        merged_groups = 0
        notes: List[str] = list(raw_summary.get("notes") or []) if isinstance(raw_summary.get("notes"), list) else []
        for p in normalized_plans:
            if p["pace_action"] == "split":
                for src in (p.get("source_scene_numbers") or [p["scene_number"]]):
                    split_sources.add(src)
                if p["pace_reason"] and p["pace_reason"] not in notes:
                    notes.append(p["pace_reason"])
            elif p["pace_action"] == "merged":
                merged_groups += 1
                if p["pace_reason"] and p["pace_reason"] not in notes:
                    notes.append(p["pace_reason"])

        split_count = raw_summary.get("split_count")
        if not isinstance(split_count, int):
            split_count = len(split_sources)
        merged_count = raw_summary.get("merged_count")
        if not isinstance(merged_count, int):
            merged_count = merged_groups

        data["optimization_summary"] = {
            "original_scene_count": int(raw_summary.get("original_scene_count") or original_scene_count or len(normalized_beats)),
            "optimized_scene_count": len(normalized_beats),
            "split_count": int(split_count) if smart_pace else 0,
            "merged_count": int(merged_count) if smart_pace else 0,
            "notes": [str(n) for n in notes if str(n).strip()],
        }

        if injected_data is not None:
            data["injected_data"] = injected_data

        return data

    @classmethod
    async def generate_outline(
        cls,
        premise: str,
        characters: List[Character],
        target_scenes: int = 5,
        injected_data: Optional[Any] = None,
        smart_pace: bool = True,
    ) -> Dict[str, Any]:
        char_manifest = [
            {
                "name": c.name,
                "tag": c.tag,
                "gender": getattr(c, "gender", "") or "",
                "description": c.description,
                "speaker_slot": f"S{c.speaker_slot}",
            }
            for c in characters
        ]

        # Detect scene count in user-injected JSON script
        detected_scene_count: Optional[int] = None
        if injected_data:
            raw_extracted, _ = extract_raw_scenes_from_payload(injected_data, default_premise=premise)
            if raw_extracted:
                detected_scene_count = len(raw_extracted)

        original_scene_count = detected_scene_count or target_scenes
        if detected_scene_count and detected_scene_count > 0 and not smart_pace:
            target_scenes = detected_scene_count

        system_prompt = cls.BASE_SYSTEM_PROMPT + (cls.SMART_PACING_ADDENDUM if smart_pace else cls.STRICT_COUNT_ADDENDUM)

        injected_section = ""
        if injected_data:
            if isinstance(injected_data, str):
                try:
                    parsed_injected = json.loads(injected_data)
                    injected_str = json.dumps(parsed_injected, indent=2)
                except Exception:
                    injected_str = injected_data
            else:
                injected_str = json.dumps(injected_data, indent=2)

            if smart_pace:
                pace_injected_rule = (
                    f"- SMART VISUAL SPLITTING & MERGING ON INPUT SCENES ({original_scene_count} input scene(s)):\n"
                    "     * SPLIT any input scene containing 2+ visual shots / physical transitions (e.g., sofa conversation -> doorbell rings & opening door) into separate consecutive scene_plans with partitioned dialogue_slice.\n"
                    "     * MERGE consecutive input scenes sharing the exact same location, framing, and cast with zero movement into one slide with concatenated chronological dialogue_slice and between-turn sfx_timing.\n"
                    "     * Do NOT drop a single spoken/thought line when redistributing into scene_plans[].dialogue_slice."
                )
            else:
                pace_injected_rule = f"- NARRATIVE BEATS: Structure the plot into exactly {target_scenes} narrative beats numbered Scene 1 through Scene {target_scenes}."

            injected_section = f"""
USER INJECTED SCRIPT / DIALOGUE / PARTIAL STORYLINE JSON:
{injected_str}

SMART ORCHESTRATION INSTRUCTIONS FOR INJECTED DATA:
1. The user has provided custom, partial story material in the JSON above (which may include dialogue lines, scene drafts, character notes, or narrative beats).
2. TREAT WHATEVER IS IN THE JSON AS GROUND TRUTH: Faithfully preserve their dialogue, character interactions, and plot trajectory.
3. THE USER'S JSON DOES NOT NEED TO HAVE EVERYTHING: Your smart mission is to formulate and complete ALL missing requirements:
   - DEDUCE TITLE, LOGLINE & SYNOPSIS: If not present, synthesize an engaging title, logline, and synopsis that fit the story.
   - ESTABLISH COMMON PRIMARY SETTING: If missing, infer a rich, consistent, vivid common supporting background environment where these scenes realistically occur.
   {pace_injected_rule}
   - CAST BINDING: Map dialogue and characters naturally to the registered project cast ({', '.join([c.name for c in characters]) or 'cast'}).
"""

        if smart_pace:
            target_instruction = (
                f"TARGET SCENE COUNT GUIDELINE (SMART PACING ON):\n"
                f"Use ~{original_scene_count} scene(s) as your starting guideline, but AUTOMATICALLY SPLIT scenes that require multiple distinct images "
                "and MERGE adjacent static same-background scenes with no movement."
            )
            closing_instruction = (
                "Generate the complete visually-optimized structured episode outline in JSON including narrative_beats, scene_plans, and optimization_summary."
            )
        else:
            target_instruction = (
                f"TARGET SCENE COUNT:\n"
                f"Generate exactly {target_scenes} distinct narrative scene beats."
            )
            closing_instruction = (
                f"Generate the complete structured episode outline adhering strictly to the JSON schema with exactly {target_scenes} narrative beats."
            )

        user_prompt = f"""PROJECT CHARACTERS:
{json.dumps(char_manifest, indent=2)}

{target_instruction}
{injected_section}
USER PREMISE & STORY REQUIREMENTS:
{premise or 'Create an engaging episode utilizing the provided cast and injected materials.'}

{closing_instruction}"""

        llm = ProviderRegistry.get_llm_provider()
        response_text = await llm.generate_text(system_prompt, user_prompt, json_mode=True)

        try:
            data = extract_json_from_llm(response_text)
            if not isinstance(data, dict):
                raise ValueError(f"Expected dict, got {type(data)}")

            if "outline" in data and isinstance(data["outline"], dict):
                data = data["outline"]

            return cls._normalize_outline_data(
                data=data,
                premise=premise,
                characters=characters,
                target_scenes=target_scenes,
                original_scene_count=original_scene_count,
                smart_pace=smart_pace,
                injected_data=injected_data,
            )
        except Exception as e:
            logger.error(f"Failed to parse orchestrator JSON: {e}. Raw: {response_text}")
            if injected_data:
                try:
                    raw_scenes, meta = extract_raw_scenes_from_payload(injected_data, default_premise=premise)
                    _, plans, summary = smart_pace_raw_scenes(
                        raw_scenes,
                        characters=characters,
                        primary_setting=meta.get("primary_setting", ""),
                        smart_pace=smart_pace,
                    )
                    fallback_data = {
                        "title": meta.get("title") or "Episode: " + ((premise or "Custom Script")[:40]),
                        "logline": meta.get("logline") or (premise[:120] if premise else "A custom user storyline."),
                        "primary_setting": meta.get("primary_setting") or f"Real-world setting for {(premise or 'this episode')[:60]}",
                        "synopsis": premise or meta.get("logline") or "Episode outline based on user script.",
                        "narrative_beats": [p["beat"] for p in plans],
                        "scene_plans": plans,
                        "optimization_summary": summary,
                    }
                    return cls._normalize_outline_data(
                        data=fallback_data,
                        premise=premise,
                        characters=characters,
                        target_scenes=len(plans),
                        original_scene_count=original_scene_count,
                        smart_pace=smart_pace,
                        injected_data=injected_data,
                    )
                except Exception:
                    pass

            try:
                mock_res = await MockLLMProvider().generate_text(system_prompt, user_prompt, json_mode=True)
                mock_data = extract_json_from_llm(mock_res)
                if isinstance(mock_data, dict):
                    return cls._normalize_outline_data(
                        data=mock_data,
                        premise=premise,
                        characters=characters,
                        target_scenes=target_scenes,
                        original_scene_count=original_scene_count,
                        smart_pace=smart_pace,
                        injected_data=injected_data,
                    )
            except Exception:
                pass

            emergency_beats = [
                f"Scene {i}: Dramatic progression"
                for i in range(1, target_scenes + 1)
            ]
            if emergency_beats:
                emergency_beats[0] = f"Scene 1: Introduction of {(premise or 'story')[:30]}"
                if len(emergency_beats) > 1:
                    emergency_beats[-1] = f"Scene {len(emergency_beats)}: Cliffhanger resolution"
            emergency_result = {
                "title": "Episode: " + (premise[:40] if premise else "Custom Script"),
                "logline": premise[:120] if premise else "A custom user storyline.",
                "synopsis": premise or "Episode outline based on user script.",
                "narrative_beats": emergency_beats,
            }
            return cls._normalize_outline_data(
                data=emergency_result,
                premise=premise,
                characters=characters,
                target_scenes=target_scenes,
                original_scene_count=original_scene_count,
                smart_pace=smart_pace,
                injected_data=injected_data,
            )
