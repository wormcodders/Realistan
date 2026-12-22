import asyncio
import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import List, Optional, Dict, Any
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Query, Body, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core import database
from app.core.database import get_db
from app.core.config import settings
from app.models.scene import Scene
from app.models.episode import Episode
from app.models.character import Character
from app.schemas.all_schemas import (
    SceneUpdate,
    SceneResponse,
    SceneGenerateNextRequest,
    SceneModifyRequest,
    SceneModifyResponse,
    SceneCreateRequest,
    SceneGenerateSfxRequest,
)
from app.agents.screenplay import ScreenplayAgent
from app.providers.registry import ProviderRegistry
from app.services.sfx_cache import SFXCacheService
from app.services.video_engine import VideoEngine
from app.services.bubble_renderer import BubbleRenderer
from app.services.media_storage import MediaStorageService, MediaStorageConfigurationError
from app.core.audio_utils import probe_audio_duration, realign_turn_timings_to_audio, rescale_turn_timings
from app.core.dialogue_processor import (
    normalize_dialogue_slots,
    enrich_image_prompt_with_expressions,
    resolve_character_gender,
    enforce_per_character_bubble_limits,
    split_narration_and_dialogue,
)

router = APIRouter(tags=["Scenes"])


def _collect_scene_media(scene: Scene) -> List[Optional[str]]:
    """
    Collects per-scene local/remote media URLs eligible for deletion.
    Includes retained previous image/speech backups alongside current assets, while
    excluding shared `sfx_audio_url` because `sfx_cache` shares SFX globally across scenes.
    """
    return [
        scene.raw_image_url,
        scene.image_url,
        getattr(scene, "previous_raw_image_url", None),
        getattr(scene, "previous_image_url", None),
        scene.audio_url,
        getattr(scene, "previous_audio_url", None),
        scene.clip_url,
    ]


def _rotate_scene_image_backup(
    scene: Scene,
    new_raw_url: str,
    new_image_url: str,
) -> List[str]:
    """
    Retains at most 2 image versions per scene (current + 1 last generated backup),
    returning older superseded URLs/paths for immediate deletion.
    """
    keep_new = {u for u in (new_raw_url, new_image_url) if u}
    evicted_candidates = [
        getattr(scene, "previous_raw_image_url", None),
        getattr(scene, "previous_image_url", None),
    ]
    if scene.image_url or scene.raw_image_url:
        cur_pair = {u for u in (scene.raw_image_url, scene.image_url) if u}
        if cur_pair != keep_new:
            scene.previous_raw_image_url = scene.raw_image_url
            scene.previous_image_url = scene.image_url
    scene.raw_image_url = new_raw_url
    scene.image_url = new_image_url

    retained_now = {
        u
        for u in (
            scene.raw_image_url,
            scene.image_url,
            getattr(scene, "previous_raw_image_url", None),
            getattr(scene, "previous_image_url", None),
        )
        if u
    }
    return [u for u in evicted_candidates if u and u not in retained_now]


def _rotate_scene_audio_backup(
    scene: Scene,
    new_audio_url: str,
    new_duration: float,
    new_turn_timings: Optional[List[Dict[str, Any]]],
) -> List[str]:
    """
    Retains at most 2 speech audio versions per scene (current + 1 last generated backup),
    returning older superseded audio URLs/paths for immediate deletion.
    """
    evicted = getattr(scene, "previous_audio_url", None)
    if scene.audio_url and scene.audio_url != new_audio_url:
        scene.previous_audio_url = scene.audio_url
        scene.previous_audio_duration = scene.audio_duration
        scene.previous_audio_turn_timings = scene.audio_turn_timings
    scene.audio_url = new_audio_url
    scene.audio_duration = new_duration
    scene.audio_turn_timings = new_turn_timings

    retained = {u for u in (scene.audio_url, getattr(scene, "previous_audio_url", None)) if u}
    return [evicted] if evicted and evicted not in retained else []


async def _cleanup_scene_media(scene: Scene) -> None:
    """Deletes local and remote Catbox media files attached to a single scene."""
    await MediaStorageService.delete_assets(_collect_scene_media(scene))


def _resolve_raw_image_url(scene: Scene) -> str:
    """Returns the clean bubble-free base image URL/path for a scene."""
    if scene.raw_image_url and MediaStorageService.asset_exists(scene.raw_image_url):
        return scene.raw_image_url
    if scene.image_url and not MediaStorageService.is_remote_url(scene.image_url):
        cur_p = Path(scene.image_url)
        if "_bubbles" in cur_p.stem:
            raw_stem = cur_p.stem.split("_bubbles")[0]
            raw_cand = cur_p.parent / f"{raw_stem}{cur_p.suffix}"
            if raw_cand.exists():
                return str(raw_cand)
    return scene.image_url or ""


def _scene_to_context_dict(scene: Scene) -> Dict[str, Any]:
    """Serializes a Scene ORM object into lightweight context for LLM prompts."""
    return {
        "scene_number": scene.scene_number,
        "scene_heading": scene.scene_heading,
        "speaker": scene.speaker,
        "dialogue": scene.dialogue,
        "image_prompt": scene.image_prompt,
        "sfx_prompt": scene.sfx_prompt,
        "sfx_duration": scene.sfx_duration,
        "ai_history": scene.ai_history or [],
    }


def _build_scene_model(
    episode_id: str,
    scene_number: int,
    s_data: Dict[str, Any],
    characters: List[Character],
    ai_history: Optional[List[Dict[str, Any]]] = None,
) -> Scene:
    char_map = {c.name.lower(): c.id for c in characters}
    featured_ids = [
        char_map[name.lower()]
        for name in s_data.get("featured_character_names", [])
        if name.lower() in char_map
    ]
    return Scene(
        episode_id=episode_id,
        scene_number=scene_number,
        scene_heading=s_data.get("scene_heading", f"Scene {scene_number}"),
        speaker=s_data.get("speaker", "Narrator"),
        character_ids=featured_ids,
        dialogue=s_data.get("dialogue", ""),
        ai_history=ai_history if ai_history is not None else [],
        image_prompt=s_data.get("image_prompt", ""),
        sfx_prompt=s_data.get("sfx_prompt") if s_data.get("sfx_prompt") else None,
        sfx_duration=float(s_data.get("sfx_duration") or 3.0) if s_data.get("sfx_prompt") else 0.0,
        sfx_timing=s_data.get("sfx_timing") if isinstance(s_data.get("sfx_timing"), dict) else None,
        status="DRAFT",
    )


@router.get("/episodes/{episode_id}/scenes", response_model=List[SceneResponse])
async def list_scenes(episode_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Scene)
        .where(Scene.episode_id == episode_id)
        .order_by(Scene.scene_number)
    )
    return result.scalars().all()


@router.post("/episodes/{episode_id}/scenes/generate-next", response_model=SceneResponse)
async def generate_next_scene(
    episode_id: str,
    payload: Optional[SceneGenerateNextRequest] = None,
    db: AsyncSession = Depends(get_db),
):
    """Generates the next sequential slide/scene conditioned on prior slides and their ai_history."""
    result = await db.execute(
        select(Episode)
        .options(selectinload(Episode.characters), selectinload(Episode.scenes))
        .where(Episode.id == episode_id)
    )
    episode = result.scalar_one_or_none()
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")

    existing = sorted(episode.scenes, key=lambda s: s.scene_number)
    next_num = len(existing) + 1
    outline_data = episode.outline_data or {
        "title": episode.title or "Untitled Episode",
        "logline": episode.premise or "",
        "synopsis": episode.premise or "",
        "primary_setting": "",
        "narrative_beats": [],
    }

    beats = outline_data.get("narrative_beats", []) if isinstance(outline_data, dict) else []
    beat = payload.beat.strip() if (payload and payload.beat and payload.beat.strip()) else None
    if not beat and isinstance(beats, list) and (next_num - 1) < len(beats):
        beat = str(beats[next_num - 1])
    next_beat = str(beats[next_num]) if isinstance(beats, list) and next_num < len(beats) else None

    user_instruction = payload.instruction.strip() if (payload and payload.instruction and payload.instruction.strip()) else None
    prev_context = [_scene_to_context_dict(s) for s in existing]

    try:
        scene_data = await ScreenplayAgent.generate_single_scene(
            outline_data=outline_data,
            characters=episode.characters,
            scene_number=next_num,
            beat=beat,
            previous_scenes=prev_context,
            user_instruction=user_instruction,
            next_beat=next_beat,
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to generate Slide {next_num}: {e}")

    initial_history: List[Dict[str, Any]] = []
    if user_instruction:
        initial_history.append({
            "instruction": user_instruction,
            "action": "generated",
            "heading": scene_data.get("scene_heading", ""),
            "dialogue_preview": str(scene_data.get("dialogue", ""))[:140],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })

    scene = _build_scene_model(
        episode_id=episode.id,
        scene_number=next_num,
        s_data=scene_data,
        characters=episode.characters,
        ai_history=initial_history,
    )
    db.add(scene)
    if episode.current_step in ("CAST_SETUP", "OUTLINE_REVIEW"):
        episode.current_step = "SCRIPT_REVIEW"
    await db.commit()
    await db.refresh(scene)
    return scene


@router.post("/episodes/{episode_id}/scenes", response_model=SceneResponse)
async def create_manual_scene(
    episode_id: str,
    payload: SceneCreateRequest,
    db: AsyncSession = Depends(get_db),
):
    """Manually creates a new slide/scene without invoking the LLM."""
    result = await db.execute(
        select(Episode)
        .options(selectinload(Episode.characters), selectinload(Episode.scenes))
        .where(Episode.id == episode_id)
    )
    episode = result.scalar_one_or_none()
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")

    existing = sorted(episode.scenes, key=lambda s: s.scene_number)
    next_num = len(existing) + 1
    primary_setting = (
        episode.outline_data.get("primary_setting", "")
        if isinstance(episode.outline_data, dict)
        else ""
    )

    raw_scene = {
        "scene_number": next_num,
        "scene_heading": (payload.scene_heading or "").strip() or f"Scene {next_num}: Custom Slide",
        "speaker": payload.speaker,
        "dialogue": (payload.dialogue or "").strip() if payload.dialogue is not None else "",
        "image_prompt": (payload.image_prompt or "").strip(),
        "sfx_prompt": payload.sfx_prompt,
        "sfx_duration": payload.sfx_duration,
    }
    processed = ScreenplayAgent._postprocess_scene_dict(
        raw_scene,
        characters=episode.characters,
        primary_setting=primary_setting,
        default_scene_number=next_num,
        default_heading_prefix="Custom Slide",
    )

    scene = _build_scene_model(
        episode_id=episode.id,
        scene_number=next_num,
        s_data=processed,
        characters=episode.characters,
        ai_history=[],
    )
    db.add(scene)
    if episode.current_step in ("CAST_SETUP", "OUTLINE_REVIEW"):
        episode.current_step = "SCRIPT_REVIEW"
    await db.commit()
    await db.refresh(scene)
    return scene


@router.post("/scenes/{id}/modify", response_model=SceneModifyResponse)
async def modify_scene_with_ai(
    id: str,
    payload: SceneModifyRequest,
    db: AsyncSession = Depends(get_db),
):
    """Modifies a slide via LLM instruction, persists ai_history, and nullifies downstream slides (Option A)."""
    instruction = (payload.instruction or "").strip()
    if not instruction:
        raise HTTPException(status_code=400, detail="Modification instruction cannot be empty")

    result = await db.execute(
        select(Scene)
        .options(
            selectinload(Scene.episode).selectinload(Episode.characters),
            selectinload(Scene.episode).selectinload(Episode.scenes),
        )
        .where(Scene.id == id)
    )
    scene = result.scalar_one_or_none()
    if not scene or not scene.episode:
        raise HTTPException(status_code=404, detail="Scene not found")

    episode = scene.episode
    chars = episode.characters or []
    ordered_scenes = sorted(episode.scenes, key=lambda s: s.scene_number)
    previous_scenes = [
        _scene_to_context_dict(s)
        for s in ordered_scenes
        if s.scene_number < scene.scene_number
    ]
    outline_data = episode.outline_data or {
        "title": episode.title or "Untitled Episode",
        "logline": episode.premise or "",
        "synopsis": episode.premise or "",
        "primary_setting": "",
        "narrative_beats": [],
    }

    try:
        updated_data = await ScreenplayAgent.modify_scene(
            scene=_scene_to_context_dict(scene),
            instruction=instruction,
            outline_data=outline_data,
            characters=chars,
            previous_scenes=previous_scenes,
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to modify slide with AI: {e}")

    char_map = {c.name.lower(): c.id for c in chars}
    new_featured_ids = [
        char_map[name.lower()]
        for name in updated_data.get("featured_character_names", [])
        if name.lower() in char_map
    ]

    dialogue_changed = updated_data["dialogue"] != scene.dialogue
    prompt_changed = updated_data["image_prompt"] != scene.image_prompt

    scene.scene_heading = updated_data.get("scene_heading", scene.scene_heading)
    scene.speaker = updated_data.get("speaker", scene.speaker)
    scene.character_ids = new_featured_ids
    scene.dialogue = updated_data["dialogue"]
    scene.image_prompt = updated_data["image_prompt"]
    scene.sfx_prompt = updated_data.get("sfx_prompt") if updated_data.get("sfx_prompt") else None
    scene.sfx_duration = (
        float(updated_data.get("sfx_duration") or 3.0)
        if updated_data.get("sfx_prompt")
        else 0.0
    )

    if dialogue_changed:
        scene.audio_approved = False
        scene.audio_turn_timings = None
        scene.clip_approved = False
        scene.status = "DRAFT"
    if prompt_changed:
        scene.image_approved = False
        scene.clip_approved = False
        scene.status = "DRAFT"

    history_list = list(scene.ai_history or [])
    history_list.append({
        "instruction": instruction,
        "action": "modified",
        "heading": scene.scene_heading,
        "dialogue_preview": scene.dialogue[:140],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    scene.ai_history = history_list

    downstream_assets: List[Optional[str]] = []
    truncated_count = 0
    if payload.truncate_downstream:
        downstream = [s for s in ordered_scenes if s.scene_number > scene.scene_number]
        for ds in downstream:
            downstream_assets.extend(_collect_scene_media(ds))
            await db.delete(ds)
        truncated_count = len(downstream)

    await db.commit()
    await db.refresh(scene)

    if downstream_assets:
        await MediaStorageService.delete_assets(downstream_assets)

    rem_res = await db.execute(
        select(Scene)
        .where(Scene.episode_id == episode.id)
        .order_by(Scene.scene_number)
    )
    remaining = rem_res.scalars().all()
    return SceneModifyResponse(
        scene=scene,
        scenes=remaining,
        truncated_count=truncated_count,
    )


@router.delete("/scenes/{id}")
async def delete_scene(id: str, db: AsyncSession = Depends(get_db)):
    """Deletes a slide, cleans up its local/remote media, and renumbers remaining slides sequentially."""
    result = await db.execute(select(Scene).where(Scene.id == id))
    scene = result.scalar_one_or_none()
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")

    episode_id = scene.episode_id
    assets_to_delete = _collect_scene_media(scene)
    await db.delete(scene)
    await db.flush()

    rem_res = await db.execute(
        select(Scene)
        .where(Scene.episode_id == episode_id)
        .order_by(Scene.scene_number)
    )
    remaining = rem_res.scalars().all()
    for idx, rem_scene in enumerate(remaining, start=1):
        rem_scene.scene_number = idx

    await db.commit()
    await MediaStorageService.delete_assets(assets_to_delete)
    return {"status": "deleted", "id": id, "remaining_count": len(remaining)}


@router.patch("/scenes/{id}", response_model=SceneResponse)
async def update_scene(id: str, data: SceneUpdate, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Scene).where(Scene.id == id))
    scene = result.scalar_one_or_none()
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")

    fields_set = data.model_fields_set
    if data.scene_heading is not None: scene.scene_heading = data.scene_heading
    if data.speaker is not None: scene.speaker = data.speaker
    if data.dialogue is not None:
        if data.dialogue != scene.dialogue:
            scene.audio_turn_timings = None
        scene.dialogue = data.dialogue
    if data.image_prompt is not None: scene.image_prompt = data.image_prompt
    if data.image_approved is not None: scene.image_approved = data.image_approved
    if data.audio_approved is not None: scene.audio_approved = data.audio_approved
    if "sfx_prompt" in fields_set:
        cleaned_sfx = (data.sfx_prompt or "").strip() if data.sfx_prompt is not None else ""
        if cleaned_sfx:
            scene.sfx_prompt = cleaned_sfx
        else:
            scene.sfx_prompt = None
            scene.sfx_duration = 0.0
            scene.sfx_audio_url = None
            scene.sfx_timing = None
            scene.sfx_approved = False
    if "sfx_duration" in fields_set and data.sfx_duration is not None:
        scene.sfx_duration = max(0.0, float(data.sfx_duration))
    if "sfx_timing" in fields_set:
        scene.sfx_timing = data.sfx_timing
    if data.sfx_approved is not None: scene.sfx_approved = data.sfx_approved
    if data.clip_approved is not None: scene.clip_approved = data.clip_approved
    if data.status is not None: scene.status = data.status

    await db.commit()
    await db.refresh(scene)
    return scene


@router.post("/scenes/{id}/upload-custom-image")
async def upload_custom_scene_image(id: str, file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    try:
        MediaStorageService.validate_active_storage_config()
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    result = await db.execute(select(Scene).where(Scene.id == id))
    scene = result.scalar_one_or_none()
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")

    ext = Path(file.filename or "").suffix or ".png"
    filename = f"scene_img_{scene.id[:8]}_{uuid.uuid4().hex[:6]}{ext}"
    dest_path = settings.MEDIA_DIR / filename

    with open(dest_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    try:
        final_url = await MediaStorageService.persist_asset(str(dest_path))
    except MediaStorageConfigurationError as e:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=502, detail=f"Failed to persist custom scene image: {e}")

    evicted_assets = _rotate_scene_image_backup(scene, final_url, final_url)
    scene.image_approved = True
    await db.commit()

    if evicted_assets:
        await MediaStorageService.delete_assets(evicted_assets)

    return {
        "image_url": final_url,
        "raw_image_url": final_url,
        "previous_image_url": scene.previous_image_url,
        "previous_raw_image_url": scene.previous_raw_image_url,
    }


@router.post("/scenes/{id}/generate-image")
async def generate_scene_image(id: str, db: AsyncSession = Depends(get_db)):
    try:
        MediaStorageService.validate_active_storage_config()
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    result = await db.execute(
        select(Scene)
        .options(selectinload(Scene.episode).selectinload(Episode.characters))
        .where(Scene.id == id)
    )
    scene = result.scalar_one_or_none()
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")

    # Collect reference images ONLY for characters featured in this specific slide
    # (prevents extra unused character portraits from inducing multi-panel collages)
    reference_images = []
    chars = scene.episode.characters if scene.episode else []
    if chars:
        scene_char_ids = set(scene.character_ids or [])
        prompt_and_dlg = f"{scene.speaker or ''}\n{scene.dialogue or ''}\n{scene.image_prompt or ''}".lower()
        featured_chars = [
            c for c in chars
            if c.reference_image_url
            and MediaStorageService.asset_exists(c.reference_image_url)
            and (
                (
                    # Prefer explicit image_prompt / speaker / dialogue presence for narration or dialogue scenes
                    re.search(rf"\b{re.escape(c.name.lower())}\b", prompt_and_dlg) is not None
                    or f"s{c.speaker_slot}:" in (scene.dialogue or "").lower()
                )
                or (
                    not (scene.speaker or "").strip().lower().startswith("narrator")
                    and c.id in scene_char_ids
                )
            )
        ]
        # Fallback to all refs only for character scenes when no specific name/slot matched
        if not featured_chars and (scene.speaker or "").strip().lower() not in ("narrator", "visual opening"):
            featured_chars = [
                c for c in chars if c.reference_image_url and MediaStorageService.asset_exists(c.reference_image_url)
            ]
        reference_images = [c.reference_image_url for c in featured_chars]

    # Enrich prompt ONLY with scene-specific expressions & single-frame lock (never inject whole-episode multi-room setting/premise)
    effective_prompt = enrich_image_prompt_with_expressions(
        image_prompt=scene.image_prompt,
        dialogue=scene.dialogue or "",
        characters=chars,
        common_background=None
    )

    image_provider = ProviderRegistry.get_image_provider()
    img_path = await image_provider.generate_image(
        prompt=effective_prompt,
        negative_prompt=scene.negative_prompt,
        reference_images=reference_images,
        custom_width=getattr(image_provider, "default_width", settings.DEFAULT_WIDTH),
        custom_height=getattr(image_provider, "default_height", settings.DEFAULT_HEIGHT),
        session=db
    )

    # Automatically overlay dialogue speech bubbles only when spoken/thought character lines exist
    # (NARRATOR opening lines stay clean on the image and use bottom subtitles during clip rendering)
    bubbled_local_path = img_path
    if scene.dialogue and scene.dialogue.strip():
        normalized_dlg = normalize_dialogue_slots(scene.dialogue, chars) if chars else scene.dialogue
        normalized_dlg = enforce_per_character_bubble_limits(normalized_dlg)
        _, char_dialogue = split_narration_and_dialogue(normalized_dlg)
        if char_dialogue:
            raw_p = Path(img_path)
            bubbled_filename = f"{raw_p.stem}_bubbles_{uuid.uuid4().hex[:6]}{raw_p.suffix}"
            bubbled_path = str(settings.MEDIA_DIR / bubbled_filename)
            bubbled_local_path = BubbleRenderer.overlay_dialogue_bubbles(
                image_path=img_path,
                dialogue=char_dialogue,
                characters=chars,
                output_path=bubbled_path,
                positions=scene.bubble_positions,
                active_turn_index=0,
            )

    try:
        raw_url = await MediaStorageService.persist_asset(img_path)
        if bubbled_local_path != img_path:
            final_url = await MediaStorageService.persist_asset(bubbled_local_path)
        else:
            final_url = raw_url
    except MediaStorageConfigurationError as e:
        Path(img_path).unlink(missing_ok=True)
        if bubbled_local_path != img_path:
            Path(bubbled_local_path).unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to persist generated scene image: {e}")

    evicted_assets = _rotate_scene_image_backup(scene, raw_url, final_url)
    await db.commit()

    if evicted_assets:
        await MediaStorageService.delete_assets(evicted_assets)

    return {
        "image_url": final_url,
        "raw_image_url": raw_url,
        "previous_image_url": scene.previous_image_url,
        "previous_raw_image_url": scene.previous_raw_image_url,
    }


@router.post("/scenes/{id}/restore-previous-image")
async def restore_previous_scene_image(id: str, db: AsyncSession = Depends(get_db)):
    """Swaps the active scene image with its retained 1-step previous image generation."""
    result = await db.execute(select(Scene).where(Scene.id == id))
    scene = result.scalar_one_or_none()
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")

    prev_img = getattr(scene, "previous_image_url", None)
    prev_raw = getattr(scene, "previous_raw_image_url", None)
    if not (prev_img or prev_raw):
        raise HTTPException(status_code=400, detail="No previous image backup exists for this scene")
    if not (
        (prev_img and MediaStorageService.asset_exists(prev_img))
        or (prev_raw and MediaStorageService.asset_exists(prev_raw))
    ):
        raise HTTPException(status_code=400, detail="Previous image backup file is no longer available")

    cur_raw, cur_img = scene.raw_image_url, scene.image_url
    scene.raw_image_url = prev_raw or prev_img
    scene.image_url = prev_img or prev_raw
    scene.previous_raw_image_url = cur_raw
    scene.previous_image_url = cur_img
    await db.commit()

    return {
        "image_url": scene.image_url,
        "raw_image_url": scene.raw_image_url,
        "previous_image_url": scene.previous_image_url,
        "previous_raw_image_url": scene.previous_raw_image_url,
    }


class BurnBubblesRequest(BaseModel):
    positions: Optional[List[Dict[str, Any]]] = None
    swap: Optional[bool] = False
    preview_turn: Optional[int] = None


@router.post("/scenes/{id}/burn-bubbles")
async def burn_scene_bubbles(id: str, body: Optional[BurnBubblesRequest] = None, db: AsyncSession = Depends(get_db)):
    try:
        MediaStorageService.validate_active_storage_config()
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    result = await db.execute(
        select(Scene)
        .options(selectinload(Scene.episode).selectinload(Episode.characters))
        .where(Scene.id == id)
    )
    scene = result.scalar_one_or_none()
    if not scene or not scene.image_url or not MediaStorageService.asset_exists(scene.image_url):
        raise HTTPException(status_code=400, detail="Scene image not found")

    chars = scene.episode.characters if scene.episode else []
    base_url = _resolve_raw_image_url(scene)
    local_base = await MediaStorageService.ensure_local_file(base_url)
    if not local_base or not os.path.exists(local_base):
        raise HTTPException(status_code=400, detail="Scene base image could not be loaded")

    local_p = Path(local_base)
    raw_stem = local_p.stem.split("_bubbles")[0]

    swap_val = False
    if body and body.swap is not None:
        swap_val = body.swap

    if body and body.positions is not None:
        scene.bubble_positions = body.positions

    normalized_dlg = normalize_dialogue_slots(scene.dialogue, chars) if chars else scene.dialogue
    normalized_dlg = enforce_per_character_bubble_limits(normalized_dlg)
    _, char_dialogue = split_narration_and_dialogue(normalized_dlg)
    old_img = scene.image_url

    if not char_dialogue:
        scene.raw_image_url = base_url
        scene.image_url = base_url
        await db.commit()
        if old_img and old_img != base_url:
            await MediaStorageService.delete_asset(old_img)
        return {"image_url": base_url, "bubble_positions": scene.bubble_positions}

    new_filename = f"{raw_stem}_bubbles_{uuid.uuid4().hex[:6]}{local_p.suffix or '.png'}"
    new_output_path = str(settings.MEDIA_DIR / new_filename)
    preview_turn_idx = body.preview_turn if (body and body.preview_turn is not None) else 0
    bubbled_local = BubbleRenderer.overlay_dialogue_bubbles(
        image_path=local_base,
        dialogue=char_dialogue,
        characters=chars,
        output_path=new_output_path,
        positions=scene.bubble_positions,
        swap_positions=swap_val,
        active_turn_index=preview_turn_idx,
    )

    try:
        bubbled_url = await MediaStorageService.persist_asset(bubbled_local)
    except MediaStorageConfigurationError as e:
        Path(bubbled_local).unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        Path(bubbled_local).unlink(missing_ok=True)
        raise HTTPException(status_code=502, detail=f"Failed to persist bubbled image: {e}")

    scene.raw_image_url = base_url
    scene.image_url = bubbled_url
    await db.commit()

    if old_img and old_img not in {base_url, bubbled_url}:
        await MediaStorageService.delete_asset(old_img)

    return {"image_url": bubbled_url, "bubble_positions": scene.bubble_positions}


@router.post("/scenes/{id}/toggle-bubbles")
async def toggle_scene_bubbles(id: str, body: Optional[BurnBubblesRequest] = None, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Scene)
        .options(selectinload(Scene.episode).selectinload(Episode.characters))
        .where(Scene.id == id)
    )
    scene = result.scalar_one_or_none()
    if not scene or not scene.image_url or not MediaStorageService.asset_exists(scene.image_url):
        raise HTTPException(status_code=400, detail="Scene image not found")

    chars = scene.episode.characters if scene.episode else []
    base_url = _resolve_raw_image_url(scene)
    old_img = scene.image_url
    currently_bubbled = bool(
        (scene.raw_image_url and scene.image_url != scene.raw_image_url)
        or (not MediaStorageService.is_remote_url(scene.image_url) and "_bubbles" in Path(scene.image_url).stem)
    )

    if (
        currently_bubbled
        and not (body and (body.swap or body.positions or body.preview_turn is not None))
        and base_url
        and MediaStorageService.asset_exists(base_url)
    ):
        scene.raw_image_url = base_url
        scene.image_url = base_url
        await db.commit()
        if old_img and old_img != base_url:
            await MediaStorageService.delete_asset(old_img)
        return {"image_url": base_url, "has_bubbles": False}

    try:
        MediaStorageService.validate_active_storage_config()
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    local_base = await MediaStorageService.ensure_local_file(base_url)
    if not local_base or not os.path.exists(local_base):
        raise HTTPException(status_code=400, detail="Scene base image could not be loaded")

    local_p = Path(local_base)
    raw_stem = local_p.stem.split("_bubbles")[0]

    swap_val = body.swap if body else False
    if body and body.positions is not None:
        scene.bubble_positions = body.positions

    normalized_dlg = normalize_dialogue_slots(scene.dialogue, chars) if chars else scene.dialogue
    normalized_dlg = enforce_per_character_bubble_limits(normalized_dlg)
    _, char_dialogue = split_narration_and_dialogue(normalized_dlg)
    if not char_dialogue:
        scene.raw_image_url = base_url
        scene.image_url = base_url
        await db.commit()
        if old_img and old_img != base_url:
            await MediaStorageService.delete_asset(old_img)
        return {"image_url": base_url, "has_bubbles": False, "bubble_positions": scene.bubble_positions}

    new_filename = f"{raw_stem}_bubbles_{uuid.uuid4().hex[:6]}{local_p.suffix or '.png'}"
    new_output_path = str(settings.MEDIA_DIR / new_filename)
    preview_turn_idx = body.preview_turn if (body and body.preview_turn is not None) else 0
    bubbled_local = BubbleRenderer.overlay_dialogue_bubbles(
        image_path=local_base,
        dialogue=char_dialogue,
        characters=chars,
        output_path=new_output_path,
        positions=scene.bubble_positions,
        swap_positions=swap_val,
        active_turn_index=preview_turn_idx,
    )

    try:
        bubbled_url = await MediaStorageService.persist_asset(bubbled_local)
    except MediaStorageConfigurationError as e:
        Path(bubbled_local).unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        Path(bubbled_local).unlink(missing_ok=True)
        raise HTTPException(status_code=502, detail=f"Failed to persist toggled bubble image: {e}")

    scene.raw_image_url = base_url
    scene.image_url = bubbled_url
    await db.commit()

    if old_img and old_img not in {base_url, bubbled_url}:
        await MediaStorageService.delete_asset(old_img)

    return {"image_url": bubbled_url, "has_bubbles": True, "bubble_positions": scene.bubble_positions}


class VoiceSpeedRequest(BaseModel):
    speed: float = 1.0


@router.post("/scenes/{id}/generate-voice")
async def generate_scene_voice(
    id: str,
    speed: float = Query(default=1.0, ge=0.5, le=2.0),
    db: AsyncSession = Depends(get_db)
):
    try:
        MediaStorageService.validate_active_storage_config()
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    result = await db.execute(
        select(Scene)
        .options(selectinload(Scene.episode).selectinload(Episode.characters))
        .where(Scene.id == id)
    )
    scene = result.scalar_one_or_none()
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")

    # Build speaker metadata maps (genders/personas for OpenRouter TTS, plus optional legacy samples)
    speaker_samples = {}
    speaker_transcripts = {}
    speaker_genders = {}
    speaker_names = {}
    speaker_voice_ids = {}
    chars = scene.episode.characters if scene.episode else []
    # Always bind reserved slot -1 to Episode narrator_voice (default 'Man Voice')
    narrator_voice = (getattr(scene.episode, "narrator_voice", None) or "").strip() if scene.episode else ""
    narrator_voice_id = (getattr(scene.episode, "narrator_voice_id", None) or "").strip() if scene.episode else ""
    speaker_names[-1] = "Narrator"
    speaker_genders[-1] = narrator_voice or "Man Voice"
    if narrator_voice_id:
        speaker_voice_ids[-1] = narrator_voice_id
    if chars:
        for c in chars:
            speaker_names[c.speaker_slot] = c.name
            speaker_genders[c.speaker_slot] = resolve_character_gender(c)
            if (getattr(c, "voice_id", None) or "").strip():
                speaker_voice_ids[c.speaker_slot] = c.voice_id.strip()
            if c.voice_sample_audio_url and MediaStorageService.asset_exists(c.voice_sample_audio_url):
                speaker_samples[c.speaker_slot] = c.voice_sample_audio_url
                speaker_transcripts[c.speaker_slot] = c.voice_sample_transcript or ""

    old_audio = scene.audio_url

    # Handle dialogue-free silent opening / visual scenes cleanly without calling TTS
    if not scene.dialogue or not scene.dialogue.strip():
        silent_dur = float(scene.sfx_duration or 3.0)
        if scene.sfx_audio_url and MediaStorageService.asset_exists(scene.sfx_audio_url):
            silent_dur = max(3.0, VideoEngine.get_audio_duration(scene.sfx_audio_url))
        audio_path = VideoEngine.create_silent_audio(duration=silent_dur)
        duration = VideoEngine.get_audio_duration(audio_path)
        try:
            final_audio_url = await MediaStorageService.persist_asset(audio_path)
        except MediaStorageConfigurationError as e:
            Path(audio_path).unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail=str(e))
        scene.audio_url = final_audio_url
        scene.audio_duration = duration
        scene.audio_turn_timings = None
        await db.commit()
        if old_audio and old_audio != final_audio_url:
            await MediaStorageService.delete_asset(old_audio)
        return {"audio_url": final_audio_url, "audio_duration": duration, "is_silent": True, "audio_turn_timings": None}

    # Strictly preserve character slot binding and chronological sequential turn order
    normalized_dialogue = normalize_dialogue_slots(scene.dialogue, chars) if chars else scene.dialogue
    normalized_dialogue = enforce_per_character_bubble_limits(normalized_dialogue)

    tts_provider = ProviderRegistry.get_tts_provider()
    turn_timings: List[Dict[str, Any]] = []
    audio_path = await tts_provider.generate_speech(
        script=normalized_dialogue,
        speaker_samples=speaker_samples,
        speaker_transcripts=speaker_transcripts,
        speaker_genders=speaker_genders,
        speaker_names=speaker_names,
        speaker_voice_ids=speaker_voice_ids,
        session=db,
        timings_out=turn_timings,
    )

    # Apply manual speed/tempo adjustment if requested (e.g. 1.15x for brisk pace)
    if abs(speed - 1.0) >= 0.02:
        adjusted_path = VideoEngine.adjust_audio_speed(audio_path, speed)
        if adjusted_path != audio_path:
            Path(audio_path).unlink(missing_ok=True)
            audio_path = adjusted_path
            if turn_timings:
                turn_timings = rescale_turn_timings(turn_timings, probe_audio_duration(audio_path))

    duration = VideoEngine.get_audio_duration(audio_path)
    try:
        final_audio_url = await MediaStorageService.persist_asset(audio_path)
    except MediaStorageConfigurationError as e:
        Path(audio_path).unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to persist voice audio: {e}")

    evicted_audio = _rotate_scene_audio_backup(
        scene,
        final_audio_url,
        duration,
        turn_timings or None,
    )
    await db.commit()

    if evicted_audio:
        await MediaStorageService.delete_assets(evicted_audio)

    return {
        "audio_url": final_audio_url,
        "audio_duration": duration,
        "audio_turn_timings": scene.audio_turn_timings,
        "previous_audio_url": scene.previous_audio_url,
    }


@router.post("/scenes/{id}/adjust-voice-speed")
async def adjust_scene_voice_speed(
    id: str,
    body: VoiceSpeedRequest,
    db: AsyncSession = Depends(get_db)
):
    """Adjusts the vocal tempo/pace of an existing rendered voice track without consuming new tokens."""
    try:
        MediaStorageService.validate_active_storage_config()
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    result = await db.execute(select(Scene).where(Scene.id == id))
    scene = result.scalar_one_or_none()
    if not scene or not scene.audio_url or not MediaStorageService.asset_exists(scene.audio_url):
        raise HTTPException(status_code=400, detail="Scene has no audio to adjust")

    new_audio = VideoEngine.adjust_audio_speed(scene.audio_url, body.speed)
    if new_audio == scene.audio_url:
        return {
            "audio_url": scene.audio_url,
            "audio_duration": scene.audio_duration,
            "audio_turn_timings": scene.audio_turn_timings,
        }

    duration = VideoEngine.get_audio_duration(new_audio)
    rescaled_timings = (
        rescale_turn_timings(scene.audio_turn_timings, probe_audio_duration(new_audio))
        if scene.audio_turn_timings
        else None
    )
    try:
        final_audio_url = await MediaStorageService.persist_asset(new_audio)
    except MediaStorageConfigurationError as e:
        Path(new_audio).unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(e))

    evicted_audio = _rotate_scene_audio_backup(
        scene,
        final_audio_url,
        duration,
        rescaled_timings,
    )
    await db.commit()

    if evicted_audio:
        await MediaStorageService.delete_assets(evicted_audio)

    return {
        "audio_url": final_audio_url,
        "audio_duration": duration,
        "audio_turn_timings": scene.audio_turn_timings,
        "previous_audio_url": scene.previous_audio_url,
    }


@router.post("/scenes/{id}/restore-previous-voice")
async def restore_previous_scene_voice(id: str, db: AsyncSession = Depends(get_db)):
    """Swaps the active scene speech track with its retained 1-step previous speech backup."""
    result = await db.execute(select(Scene).where(Scene.id == id))
    scene = result.scalar_one_or_none()
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")

    prev_audio = getattr(scene, "previous_audio_url", None)
    if not prev_audio or not MediaStorageService.asset_exists(prev_audio):
        raise HTTPException(status_code=400, detail="No previous voice backup available for this scene")

    cur_audio = scene.audio_url
    cur_dur = scene.audio_duration
    cur_timings = scene.audio_turn_timings

    scene.audio_url = prev_audio
    scene.audio_duration = float(getattr(scene, "previous_audio_duration", None) or 0.0)
    scene.audio_turn_timings = getattr(scene, "previous_audio_turn_timings", None)

    scene.previous_audio_url = cur_audio
    scene.previous_audio_duration = cur_dur
    scene.previous_audio_turn_timings = cur_timings
    await db.commit()

    return {
        "audio_url": scene.audio_url,
        "audio_duration": scene.audio_duration,
        "audio_turn_timings": scene.audio_turn_timings,
        "previous_audio_url": scene.previous_audio_url,
    }


@router.post("/scenes/{id}/realign-timings")
async def realign_scene_timings(
    id: str,
    db: AsyncSession = Depends(get_db),
):
    """Re-extracts expression-aware and speaker-aligned bubble turn timestamps from existing voice audio (0 TTS tokens)."""
    result = await db.execute(
        select(Scene)
        .options(selectinload(Scene.episode).selectinload(Episode.characters))
        .where(Scene.id == id)
    )
    scene = result.scalar_one_or_none()
    if not scene or not scene.audio_url or not MediaStorageService.asset_exists(scene.audio_url):
        raise HTTPException(status_code=400, detail="Scene has no voice audio to align")
    if not scene.dialogue or not scene.dialogue.strip():
        scene.audio_turn_timings = None
        await db.commit()
        return {"audio_turn_timings": None, "audio_duration": scene.audio_duration}

    chars = scene.episode.characters if scene.episode else []
    local_vocal = (await MediaStorageService.ensure_local_file(scene.audio_url)) or scene.audio_url
    vocal_dur = VideoEngine.get_audio_duration(local_vocal)
    updated_timings = VideoEngine.estimate_turn_timings_from_dialogue(
        scene.dialogue,
        chars,
        vocal_dur,
        vocal_audio_path=local_vocal,
    )
    scene.audio_duration = vocal_dur
    scene.audio_turn_timings = updated_timings or None
    await db.commit()
    return {
        "audio_turn_timings": scene.audio_turn_timings,
        "audio_duration": scene.audio_duration,
    }


@router.post("/scenes/{id}/generate-sfx")
async def generate_scene_sfx(
    id: str,
    payload: Optional[SceneGenerateSfxRequest] = Body(default=None),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Scene).where(Scene.id == id))
    scene = result.scalar_one_or_none()
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")

    if payload is not None:
        if payload.prompt is not None:
            scene.sfx_prompt = payload.prompt.strip() or None
        if payload.duration is not None:
            scene.sfx_duration = max(0.5, min(15.0, float(payload.duration)))

    if not scene.sfx_prompt:
        await db.commit()
        return {"sfx_audio_url": None, "cached": False, "sfx_prompt": None, "sfx_duration": scene.sfx_duration}

    target_dur = max(0.5, min(15.0, float(scene.sfx_duration or 3.0)))
    scene.sfx_duration = target_dur
    force_regen = bool(payload.force_regenerate) if payload is not None else False

    sfx_provider = ProviderRegistry.get_sfx_provider()
    try:
        sfx_path, is_cached = await SFXCacheService.get_or_generate_sfx(
            prompt=scene.sfx_prompt,
            duration=target_dur,
            session=db,
            sfx_provider=sfx_provider,
            force_regenerate=force_regen,
        )
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    scene.sfx_audio_url = sfx_path
    await db.commit()
    return {
        "sfx_audio_url": sfx_path,
        "cached": is_cached,
        "sfx_prompt": scene.sfx_prompt,
        "sfx_duration": scene.sfx_duration,
    }


@router.post("/scenes/{id}/preview-mix")
async def preview_scene_audio_mix(
    id: str,
    sfx_timing: Optional[Dict[str, Any]] = Body(default=None),
    db: AsyncSession = Depends(get_db),
):
    """Renders an ephemeral MP3 mix of vocal dialogue + SFX using exact scene or preview placement settings."""
    result = await db.execute(
        select(Scene)
        .options(selectinload(Scene.episode).selectinload(Episode.characters))
        .where(Scene.id == id)
    )
    scene = result.scalar_one_or_none()
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")

    has_dialogue = bool(scene.dialogue and scene.dialogue.strip())
    has_vocal = bool(scene.audio_url and MediaStorageService.asset_exists(scene.audio_url))
    has_sfx = bool(scene.sfx_audio_url and MediaStorageService.asset_exists(scene.sfx_audio_url))

    if not has_vocal and not has_sfx:
        raise HTTPException(status_code=400, detail="Generate Vocal audio or SFX before previewing combined mix")

    local_vocal = (await MediaStorageService.ensure_local_file(scene.audio_url)) if has_vocal else None
    local_sfx = (await MediaStorageService.ensure_local_file(scene.sfx_audio_url)) if has_sfx else None
    chars = scene.episode.characters if scene.episode else []
    vocal_dur = VideoEngine.get_audio_duration(local_vocal) if local_vocal else 0.0
    base_turn_timings = (
        realign_turn_timings_to_audio(
            scene.audio_turn_timings,
            local_vocal,
            vocal_dur,
            raw_dialogue=scene.dialogue,
            characters=chars,
        )
        if scene.audio_turn_timings and local_vocal
        else (
            VideoEngine.estimate_turn_timings_from_dialogue(
                scene.dialogue, chars, vocal_dur, vocal_audio_path=local_vocal
            )
            if has_dialogue and local_vocal
            else scene.audio_turn_timings
        )
    )
    eff_timing = sfx_timing if isinstance(sfx_timing, dict) else scene.sfx_timing

    preview_path = str(settings.TEMP_DIR / f"sfx_mix_preview_{uuid.uuid4().hex[:10]}.mp3")
    try:
        await run_in_threadpool(
            VideoEngine.render_sfx_preview_mix,
            local_vocal,
            local_sfx,
            preview_path,
            eff_timing,
            base_turn_timings,
            has_dialogue and has_vocal,
        )
        audio_bytes = Path(preview_path).read_bytes()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to mix audio preview: {e}")
    finally:
        Path(preview_path).unlink(missing_ok=True)

    return Response(content=audio_bytes, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


def _render_scene_sync_pipeline(
    *,
    input_image: str,
    local_vocal: str,
    local_sfx: Optional[str],
    has_sfx: bool,
    has_dialogue: bool,
    dialogue: str,
    bubble_positions: Any,
    audio_turn_timings: Any,
    chars: List[SimpleNamespace],
    motion_style: str,
    animate_dialogue: bool,
    eff_sfx_timing: Optional[Dict[str, Any]],
    normalized_pos: str,
    gap_sec: float,
) -> tuple[str, Any]:
    """Runs CPU/GPU rendering (timings, cropped parallel PNG overlays, FFmpeg) off the asyncio loop."""
    vocal_dur = VideoEngine.get_audio_duration(local_vocal)
    sfx_dur = probe_audio_duration(local_sfx) if has_sfx else 0.0

    base_turn_timings = (
        realign_turn_timings_to_audio(
            audio_turn_timings,
            local_vocal,
            vocal_dur,
            raw_dialogue=dialogue,
            characters=chars,
        )
        if audio_turn_timings
        else (
            VideoEngine.estimate_turn_timings_from_dialogue(
                dialogue, chars, vocal_dur, vocal_audio_path=local_vocal
            )
            if has_dialogue
            else None
        )
    )
    sfx_plan = VideoEngine.compute_sfx_audio_plan(
        vocal_dur=vocal_dur,
        sfx_dur=sfx_dur,
        has_sfx=has_sfx,
        has_dialogue=has_dialogue,
        sfx_timing=eff_sfx_timing,
        sfx_position=normalized_pos,
        sfx_gap=gap_sec,
        audio_turn_timings=base_turn_timings,
    )
    clip_dur = float(sfx_plan["total_audio_dur"]) + 0.5
    vocal_offset = float(sfx_plan["vocal_offset_pre"])

    overlay_timeline_path = None
    overlay_region: Optional[Dict[str, int]] = None
    timed_overlays: List[Dict[str, Any]] = []
    zoom_turns: List[Dict[str, Any]] = []
    temp_cleanup_files: List[str] = []

    if has_dialogue:
        normalized_dlg = normalize_dialogue_slots(dialogue, chars) if chars else dialogue
        normalized_dlg = enforce_per_character_bubble_limits(normalized_dlg)
        narration_lines, char_dialogue = split_narration_and_dialogue(normalized_dlg)

        turn_layouts = []
        if char_dialogue:
            turn_layouts = BubbleRenderer.render_sequential_turn_overlays(
                dialogue=char_dialogue,
                characters=chars,
                positions=bubble_positions,
                target_width=1080,
                target_height=1920,
                draw_text=not animate_dialogue,
            )
            for item in turn_layouts:
                if item.get("overlay_path"):
                    temp_cleanup_files.append(item["overlay_path"])

        if turn_layouts or narration_lines:
            shifted_timings = sfx_plan.get("shifted_turn_timings")
            turn_windows = VideoEngine.compute_sequential_turn_windows(
                turn_layouts=turn_layouts,
                audio_turn_timings=shifted_timings,
                vocal_duration=vocal_dur,
                total_duration=clip_dur,
                vocal_offset=0.0 if shifted_timings else vocal_offset,
                narration_lines=narration_lines,
            )
            timed_overlays = [
                {
                    "image_path": w["layout"]["overlay_path"],
                    "start": w["appear_sec"],
                    "end": w["window_end_sec"],
                }
                for w in turn_windows
                if w["kind"] == "bubble" and w.get("layout") and w["layout"].get("overlay_path")
            ]
            for w in turn_windows:
                if w["kind"] == "bubble" and w.get("layout"):
                    fx, fy = BubbleRenderer.compute_speaker_focus_point(w["layout"])
                    zoom_turns.append({
                        "slot": w["layout"].get("slot", 0),
                        "start": w["appear_sec"],
                        "speak_end": w["speak_end_sec"],
                        "end": w["window_end_sec"],
                        "focus_x": fx,
                        "focus_y": fy,
                    })

            if turn_windows:
                region_box: Dict[str, int] = {}
                overlay_timeline_path, timeline_tmp = VideoEngine.build_progressive_overlay_timeline(
                    turn_windows=turn_windows,
                    clip_duration=clip_dur,
                    target_width=1080,
                    target_height=1920,
                    animate_dialogue=animate_dialogue,
                    overlay_region_out=region_box,
                )
                overlay_region = region_box or None
                temp_cleanup_files.extend(timeline_tmp)

    try:
        clip_path = VideoEngine.build_scene_clip(
            image_path=input_image,
            vocal_audio_path=local_vocal,
            sfx_audio_path=local_sfx,
            motion_style=motion_style,
            ass_subtitles_path=None,
            sfx_position=normalized_pos,
            sfx_gap=gap_sec,
            has_dialogue=has_dialogue,
            timed_overlays=None if overlay_timeline_path else timed_overlays,
            zoom_turns=zoom_turns,
            sfx_timing=eff_sfx_timing,
            audio_turn_timings=base_turn_timings,
            overlay_timeline_path=overlay_timeline_path,
            overlay_region=overlay_region,
        )
    finally:
        for tmp_file in temp_cleanup_files:
            if tmp_file and os.path.exists(tmp_file):
                try:
                    os.remove(tmp_file)
                except Exception:
                    pass

    return clip_path, base_turn_timings


async def _render_single_scene_clip(
    scene_id: str,
    *,
    motion_style: str = "speaker_focus",
    animate_dialogue: bool = True,
    sfx_position: Optional[str] = None,
    sfx_gap: Optional[float] = None,
    db: AsyncSession,
    commit_lock: Optional[asyncio.Lock] = None,
) -> Dict[str, str]:
    result = await db.execute(
        select(Scene)
        .options(selectinload(Scene.episode).selectinload(Episode.characters))
        .where(Scene.id == scene_id)
    )
    scene = result.scalar_one_or_none()
    if not scene or not scene.image_url or not MediaStorageService.asset_exists(scene.image_url):
        raise HTTPException(status_code=400, detail="Scene requires an image before rendering clip")

    has_dialogue = bool(scene.dialogue and scene.dialogue.strip())
    if not scene.audio_url or not MediaStorageService.asset_exists(scene.audio_url):
        if not has_dialogue:
            silent_dur = max(3.0, float(scene.sfx_duration or 3.0))
            if scene.sfx_audio_url and MediaStorageService.asset_exists(scene.sfx_audio_url):
                local_sfx_probe = (await MediaStorageService.ensure_local_file(scene.sfx_audio_url)) or scene.sfx_audio_url
                silent_dur = max(3.0, await asyncio.to_thread(VideoEngine.get_audio_duration, local_sfx_probe))
            silent_local = await asyncio.to_thread(VideoEngine.create_silent_audio, duration=silent_dur)
            scene.audio_duration = await asyncio.to_thread(VideoEngine.get_audio_duration, silent_local)
            scene.audio_url = await MediaStorageService.persist_asset(silent_local)
        else:
            raise HTTPException(status_code=400, detail="Scene requires both an image and voice audio before rendering clip")

    raw_chars = scene.episode.characters if scene.episode else []
    char_snapshots = [
        SimpleNamespace(
            id=c.id,
            name=c.name,
            tag=c.tag,
            gender=getattr(c, "gender", "") or "",
            voice_id=getattr(c, "voice_id", "") or "",
            speaker_slot=c.speaker_slot,
        )
        for c in raw_chars
    ]

    has_sfx = bool(scene.sfx_audio_url and MediaStorageService.asset_exists(scene.sfx_audio_url))
    normalized_pos = "after" if str(sfx_position or "before").lower() == "after" else "before"
    gap_sec = max(0.0, float(sfx_gap if sfx_gap is not None else 1.5))

    eff_sfx_timing: Optional[Dict[str, Any]] = None
    if isinstance(scene.sfx_timing, dict) and scene.sfx_timing.get("mode"):
        eff_sfx_timing = dict(scene.sfx_timing)
    elif sfx_position is not None or sfx_gap is not None:
        eff_sfx_timing = {
            "mode": normalized_pos,
            "gap_sec": gap_sec,
            "insert_pause": True,
            "volume": 0.85,
        }

    local_vocal = (await MediaStorageService.ensure_local_file(scene.audio_url)) or scene.audio_url
    local_sfx = ((await MediaStorageService.ensure_local_file(scene.sfx_audio_url)) or scene.sfx_audio_url) if has_sfx else None
    base_url = _resolve_raw_image_url(scene)
    input_image = (await MediaStorageService.ensure_local_file(base_url)) or base_url or scene.image_url

    clip_path, base_turn_timings = await asyncio.to_thread(
        _render_scene_sync_pipeline,
        input_image=input_image,
        local_vocal=local_vocal,
        local_sfx=local_sfx,
        has_sfx=has_sfx,
        has_dialogue=has_dialogue,
        dialogue=scene.dialogue or "",
        bubble_positions=scene.bubble_positions,
        audio_turn_timings=scene.audio_turn_timings,
        chars=char_snapshots,
        motion_style=motion_style,
        animate_dialogue=animate_dialogue,
        eff_sfx_timing=eff_sfx_timing,
        normalized_pos=normalized_pos,
        gap_sec=gap_sec,
    )

    try:
        final_clip_url = await MediaStorageService.persist_asset(clip_path)
    except MediaStorageConfigurationError as e:
        Path(clip_path).unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        Path(clip_path).unlink(missing_ok=True)
        raise HTTPException(status_code=502, detail=f"Failed to persist scene clip: {e}")

    old_clip = scene.clip_url
    scene.clip_url = final_clip_url
    scene.status = "CLIP_READY"
    if has_dialogue and base_turn_timings:
        scene.audio_turn_timings = base_turn_timings

    if commit_lock is not None:
        async with commit_lock:
            await db.commit()
    else:
        await db.commit()

    if old_clip and old_clip != final_clip_url:
        await MediaStorageService.delete_asset(old_clip)

    return {"clip_url": final_clip_url}


@router.post("/scenes/{id}/render-clip")
async def render_scene_clip(
    id: str,
    motion_style: str = "speaker_focus",
    animate_dialogue: bool = True,
    sfx_position: Optional[str] = None,
    sfx_gap: Optional[float] = None,
    db: AsyncSession = Depends(get_db)
):
    try:
        MediaStorageService.validate_active_storage_config()
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return await _render_single_scene_clip(
        id,
        motion_style=motion_style,
        animate_dialogue=animate_dialogue,
        sfx_position=sfx_position,
        sfx_gap=sfx_gap,
        db=db,
    )


@router.post("/episodes/{episode_id}/batch-generate-images")
async def batch_generate_images(episode_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Scene)
        .options(selectinload(Scene.episode).selectinload(Episode.characters))
        .where(Scene.episode_id == episode_id)
        .order_by(Scene.scene_number)
    )
    scenes = result.scalars().all()
    generated = []
    for s in scenes:
        if not s.image_url or not MediaStorageService.asset_exists(s.image_url):
            await generate_scene_image(s.id, db)
            generated.append(s.id)
    return {"generated_count": len(generated)}


@router.post("/episodes/{episode_id}/batch-generate-voices")
async def batch_generate_voices(episode_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Scene)
        .options(selectinload(Scene.episode).selectinload(Episode.characters))
        .where(Scene.episode_id == episode_id)
        .order_by(Scene.scene_number)
    )
    scenes = result.scalars().all()
    generated = []
    for s in scenes:
        if not s.audio_url or not MediaStorageService.asset_exists(s.audio_url):
            await generate_scene_voice(s.id, db=db)
            generated.append(s.id)
    return {"generated_count": len(generated)}


@router.post("/episodes/{episode_id}/batch-render-clips")
async def batch_render_clips(
    episode_id: str,
    motion_style: str = "speaker_focus",
    animate_dialogue: bool = True,
    sfx_position: Optional[str] = None,
    sfx_gap: Optional[float] = None,
    db: AsyncSession = Depends(get_db)
):
    try:
        MediaStorageService.validate_active_storage_config()
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    result = await db.execute(
        select(Scene)
        .where(Scene.episode_id == episode_id)
        .order_by(Scene.scene_number)
    )
    scenes = result.scalars().all()
    eligible_ids = [
        s.id
        for s in scenes
        if s.image_url and (s.audio_url or not (s.dialogue and s.dialogue.strip()))
    ]
    if not eligible_ids:
        return {"rendered_count": 0}

    concurrency = max(1, VideoEngine.get_recommended_batch_concurrency())
    sem = asyncio.Semaphore(concurrency)
    commit_lock = asyncio.Lock()

    async def _worker(sc_id: str) -> str:
        async with sem:
            async with database.AsyncSessionLocal() as scene_db:
                await _render_single_scene_clip(
                    sc_id,
                    motion_style=motion_style,
                    animate_dialogue=animate_dialogue,
                    sfx_position=sfx_position,
                    sfx_gap=sfx_gap,
                    db=scene_db,
                    commit_lock=commit_lock,
                )
            return sc_id

    rendered = await asyncio.gather(*[_worker(sc_id) for sc_id in eligible_ids])
    return {"rendered_count": len(rendered)}
