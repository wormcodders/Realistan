import json
import logging
from typing import List, Dict, Any, Optional

from app.providers.registry import ProviderRegistry
from app.providers.mock_providers import MockLLMProvider
from app.models.character import Character
from app.core.json_utils import extract_json_from_llm

logger = logging.getLogger("OrchestratorAgent")

class OrchestratorAgent:
    SYSTEM_PROMPT = """You are the Lead Narrative Orchestrator for Realistan Studio, an AI video production pipeline creating compelling short-form narrative episodes in portrait 9:16 format.

Your mission:
1. Take the user's story premise, requirements, target scene count, and tone preferences.
2. Review the registered Project Characters provided in the context. If the user mentions '@character_name', weave their specific backstory, visual traits, and personality seamlessly into the plot.
3. Establish a rich, vivid PRIMARY SETTING (the common supporting background environment) that grounds the entire story world and remains consistent across all scenes of this project.
4. Produce a structured Episode Outline in valid JSON format.
5. OPENING NARRATION SCENE RULE: If the user's premise or injected script includes an opening scene/shot with no character dialogue (establishing shot, atmosphere, or situation setup before characters speak), reflect that explicitly as Scene 1 (e.g., "Scene 1: Opening Narration - Establishes the current situation, story premise, and closes on a hook continuing into Scene 2 (no dialogue)") so Slide 1 renders cleanly with voiceover narration and subtitles instead of speech bubbles.
6. IMPORTANT: Adhere strictly to the requested TARGET SCENE COUNT. The "narrative_beats" array MUST contain exactly that number of distinct scene beats (numbered Scene 1 through Scene N).

JSON Schema:
{
  "title": "String (engaging episode title)",
  "logline": "String (1-2 sentences summarizing the dramatic core)",
  "primary_setting": "String (concise architectural style, palette, and location names where the episode unfolds, e.g., rooms and surroundings — do NOT combine multiple times of day into one single frame)",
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
    "Scene 2: Rising conflict",
    "... (generate exactly the requested number of narrative beats)"
  ]
}

Only return valid JSON."""

    @classmethod
    async def generate_outline(
        cls,
        premise: str,
        characters: List[Character],
        target_scenes: int = 5,
        injected_data: Optional[Any] = None
    ) -> Dict[str, Any]:
        char_manifest = [
            {
                "name": c.name,
                "tag": c.tag,
                "gender": getattr(c, "gender", "") or "",
                "description": c.description,
                "speaker_slot": f"S{c.speaker_slot}"
            }
            for c in characters
        ]

        # Auto-detect scene count if user passed N scenes in injected data
        detected_scene_count = None
        if injected_data:
            if isinstance(injected_data, list):
                detected_scene_count = len(injected_data)
            elif isinstance(injected_data, dict):
                if "scenes" in injected_data and isinstance(injected_data["scenes"], list):
                    detected_scene_count = len(injected_data["scenes"])
                elif "narrative_beats" in injected_data and isinstance(injected_data["narrative_beats"], list):
                    detected_scene_count = len(injected_data["narrative_beats"])
        
        if detected_scene_count and detected_scene_count > 0:
            target_scenes = detected_scene_count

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

            injected_section = f"""
USER INJECTED SCRIPT / DIALOGUE / PARTIAL STORYLINE JSON:
{injected_str}

SMART ORCHESTRATION INSTRUCTIONS FOR INJECTED DATA:
1. The user has provided custom, partial story material in the JSON above (which may include dialogue lines, scene drafts, character notes, or narrative beats).
2. TREAT WHATEVER IS IN THE JSON AS GROUND TRUTH: Faithfully preserve their dialogue, character interactions, and plot trajectory.
3. THE USER'S JSON DOES NOT NEED TO HAVE EVERYTHING: Your smart mission is to formulate and complete ALL missing requirements:
   - DEDUCE TITLE, LOGLINE & SYNOPSIS: If not present, synthesize an engaging title, logline, and synopsis that fit the story.
   - ESTABLISH COMMON PRIMARY SETTING: If missing, infer a rich, consistent, vivid common supporting background environment (location, physical details, architecture, atmosphere, lighting) where these scenes realistically occur.
   - NARRATIVE BEATS: Structure the plot into exactly {target_scenes} narrative beats numbered Scene 1 through Scene {target_scenes}.
   - CAST BINDING: Map dialogue and characters naturally to the registered project cast ({', '.join([c.name for c in characters]) or 'cast'}).
"""
        
        user_prompt = f"""PROJECT CHARACTERS:
{json.dumps(char_manifest, indent=2)}

TARGET SCENE COUNT:
Generate exactly {target_scenes} distinct narrative scene beats.
{injected_section}
USER PREMISE & STORY REQUIREMENTS:
{premise or 'Create an engaging episode utilizing the provided cast and injected materials.'}

Generate the complete structured episode outline adhering strictly to the JSON schema with exactly {target_scenes} narrative beats."""

        llm = ProviderRegistry.get_llm_provider()
        response_text = await llm.generate_text(cls.SYSTEM_PROMPT, user_prompt, json_mode=True)
        
        try:
            data = extract_json_from_llm(response_text)
            if not isinstance(data, dict):
                raise ValueError(f"Expected dict, got {type(data)}")
                
            if "outline" in data and isinstance(data["outline"], dict):
                data = data["outline"]

            # Normalize narrative_beats (models can return strings or structured objects)
            raw_beats = data.get("narrative_beats", [])
            normalized_beats = []
            if isinstance(raw_beats, list):
                for idx, b in enumerate(raw_beats, start=1):
                    if isinstance(b, dict):
                        b_num = b.get("beat_number", idx)
                        b_title = b.get("title", "")
                        b_desc = b.get("description", "")
                        if b_title and b_desc:
                            normalized_beats.append(f"Scene {b_num}: {b_title} - {b_desc}")
                        elif b_desc:
                            normalized_beats.append(f"Scene {b_num}: {b_desc}")
                        elif b_title:
                            normalized_beats.append(f"Scene {b_num}: {b_title}")
                        else:
                            normalized_beats.append(f"Scene {b_num}: {json.dumps(b)}")
                    elif isinstance(b, str):
                        normalized_beats.append(b)
                    else:
                        normalized_beats.append(str(b))
            
            fallback_beats = [
                f"Scene {i}: Progression & discovery regarding {premise[:35]}"
                for i in range(1, target_scenes + 1)
            ]
            if fallback_beats:
                fallback_beats[0] = f"Scene 1: Introduction of {premise[:40]}"
                fallback_beats[-1] = f"Scene {target_scenes}: Dramatic climax and cliffhanger"

            data["narrative_beats"] = normalized_beats or fallback_beats

            # Normalize characters_used
            if "characters_used" not in data or not isinstance(data["characters_used"], list):
                data["characters_used"] = [{"name": c.name, "tag": c.tag, "role_in_episode": "Lead"} for c in characters]

            data.setdefault("title", "Episode: " + premise[:40])
            data.setdefault("logline", premise[:120])
            data.setdefault("synopsis", premise)
            if not data.get("primary_setting"):
                data["primary_setting"] = f"A vivid, detailed real-world environment setting for {premise[:80]}"

            if injected_data:
                data["injected_data"] = injected_data

            return data
        except Exception as e:
            logger.error(f"Failed to parse orchestrator JSON: {e}. Raw: {response_text}")
            try:
                mock_res = await MockLLMProvider().generate_text(cls.SYSTEM_PROMPT, user_prompt, json_mode=True)
                mock_data = extract_json_from_llm(mock_res)
                if isinstance(mock_data, dict):
                    if injected_data:
                        mock_data["injected_data"] = injected_data
                    return mock_data
            except Exception:
                pass

            emergency_beats = [
                f"Scene {i}: Dramatic progression"
                for i in range(1, target_scenes + 1)
            ]
            if emergency_beats:
                emergency_beats[0] = f"Scene 1: Introduction of {premise[:30]}"
                emergency_beats[-1] = f"Scene {target_scenes}: Cliffhanger resolution"
            emergency_result = {
                "title": "Episode: " + (premise[:40] if premise else "Custom Script"),
                "logline": premise[:120] if premise else "A custom user storyline.",
                "synopsis": premise or "Episode outline based on user script.",
                "characters_used": [{"name": c.name, "tag": c.tag, "role_in_episode": "Lead"} for c in characters],
                "narrative_beats": emergency_beats
            }
            if injected_data:
                emergency_result["injected_data"] = injected_data
            return emergency_result
