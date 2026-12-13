import shutil
import uuid
from pathlib import Path
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.config import settings
from app.models.episode import Episode
from app.models.character import Character
from app.models.scene import Scene
from app.schemas.all_schemas import (
    EpisodeCreate,
    EpisodeUpdate,
    EpisodeResponse,
    OrchestrateRequest,
    ScriptImportRequest,
    ApproveOutlineRequest,
)
from app.agents.orchestrator import OrchestratorAgent
from app.agents.screenplay import ScreenplayAgent
from app.services.video_engine import VideoEngine
from app.services.media_storage import MediaStorageService, MediaStorageConfigurationError
from app.api.scenes import _build_scene_model, _collect_scene_media

router = APIRouter(prefix="/episodes", tags=["Episodes"])


@router.get("", response_model=List[EpisodeResponse])
async def list_episodes(db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Episode)
        .options(selectinload(Episode.characters), selectinload(Episode.scenes))
        .order_by(Episode.created_at.desc())
    )
    return result.scalars().all()


@router.post("", response_model=EpisodeResponse)
async def create_episode(data: EpisodeCreate, db: AsyncSession = Depends(get_db)):
    episode = Episode(
        title=data.title or "Untitled Episode",
        premise=data.premise or "",
        cover_image_url=data.cover_image_url,
        narrator_voice=(data.narrator_voice or "").strip() or "Man Voice",
        aspect_ratio="9:16",
        current_step="CAST_SETUP"
    )
    db.add(episode)
    await db.commit()
    await db.refresh(episode, ["characters", "scenes"])
    return episode


@router.delete("/{id}")
async def delete_episode(id: str, db: AsyncSession = Depends(get_db)):
    """Deletes an episode, its associated scenes, characters, and local/remote media assets."""
    result = await db.execute(
        select(Episode)
        .options(selectinload(Episode.characters), selectinload(Episode.scenes))
        .where(Episode.id == id)
    )
    episode = result.scalar_one_or_none()
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")

    assets_to_delete: List[Optional[str]] = [episode.cover_image_url, episode.master_video_url]
    for scene in episode.scenes:
        assets_to_delete.extend(_collect_scene_media(scene))
    for char in episode.characters:
        assets_to_delete.extend([char.reference_image_url, char.voice_sample_audio_url])

    await db.delete(episode)
    await db.commit()
    await MediaStorageService.delete_assets(assets_to_delete)
    return {"status": "deleted", "id": id}


@router.get("/{id}", response_model=EpisodeResponse)
async def get_episode(id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Episode)
        .options(selectinload(Episode.characters), selectinload(Episode.scenes))
        .where(Episode.id == id)
    )
    episode = result.scalar_one_or_none()
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")
    return episode


@router.patch("/{id}", response_model=EpisodeResponse)
async def update_episode(id: str, data: EpisodeUpdate, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Episode)
        .options(selectinload(Episode.characters), selectinload(Episode.scenes))
        .where(Episode.id == id)
    )
    episode = result.scalar_one_or_none()
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")

    if data.title is not None:
        episode.title = data.title
    if data.premise is not None:
        episode.premise = data.premise
    if data.cover_image_url is not None:
        episode.cover_image_url = data.cover_image_url
    if data.narrator_voice is not None:
        episode.narrator_voice = data.narrator_voice.strip() or "Man Voice"
    if data.current_step is not None:
        episode.current_step = data.current_step
    if data.outline_data is not None:
        episode.outline_data = data.outline_data

    await db.commit()
    await db.refresh(episode, ["characters", "scenes"])
    return episode


@router.post("/{id}/upload-cover")
async def upload_cover(id: str, file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    try:
        MediaStorageService.validate_active_storage_config()
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    result = await db.execute(select(Episode).where(Episode.id == id))
    episode = result.scalar_one_or_none()
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")

    ext = Path(file.filename or "").suffix or ".png"
    filename = f"cover_{id[:8]}_{uuid.uuid4().hex[:6]}{ext}"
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
        raise HTTPException(status_code=502, detail=f"Failed to persist cover image: {e}")

    old_cover = episode.cover_image_url
    episode.cover_image_url = final_url
    await db.commit()

    if old_cover and old_cover != final_url:
        await MediaStorageService.delete_asset(old_cover)

    return {"cover_image_url": final_url}


@router.post("/{id}/orchestrate")
async def orchestrate_storyline(id: str, payload: Optional[OrchestrateRequest] = None, db: AsyncSession = Depends(get_db)):
    """Runs Orchestrator Agent to intake premise and generate outline, with optional smart script JSON injection."""
    result = await db.execute(
        select(Episode)
        .options(selectinload(Episode.characters))
        .where(Episode.id == id)
    )
    episode = result.scalar_one_or_none()
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")

    target_scenes = payload.target_scenes if (payload and payload.target_scenes) else 5
    injected_data = payload.injected_data if payload else None

    outline = await OrchestratorAgent.generate_outline(
        premise=episode.premise or "A dramatic narrative in neo-veridia",
        characters=episode.characters,
        target_scenes=target_scenes,
        injected_data=injected_data
    )

    episode.outline_data = outline
    if outline.get("title") and episode.title in ["Untitled Episode", "", None]:
        episode.title = outline["title"]
    episode.current_step = "OUTLINE_REVIEW"
    await db.commit()
    return outline


@router.post("/{id}/import-script")
async def import_script(id: str, payload: ScriptImportRequest, db: AsyncSession = Depends(get_db)):
    """Directly imports a user script (even partial) into scenes, intelligently completing missing visual prompts, slots, and metadata."""
    result = await db.execute(
        select(Episode)
        .options(selectinload(Episode.characters), selectinload(Episode.scenes))
        .where(Episode.id == id)
    )
    episode = result.scalar_one_or_none()
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")

    scenes_data, outline_data = ScreenplayAgent.smart_ingest_partial_script(
        data=payload.data,
        characters=episode.characters,
        default_premise=episode.premise
    )

    old_assets: List[Optional[str]] = []
    for old_scene in episode.scenes:
        old_assets.extend(_collect_scene_media(old_scene))
        await db.delete(old_scene)
    await db.flush()

    for idx, s_data in enumerate(scenes_data, start=1):
        db.add(_build_scene_model(episode.id, idx, s_data, episode.characters))

    episode.outline_data = outline_data
    if outline_data.get("title") and episode.title in ["Untitled Episode", "", None]:
        episode.title = outline_data["title"]
    episode.current_step = "SCRIPT_REVIEW"
    await db.commit()
    await db.refresh(episode, ["characters", "scenes"])

    await MediaStorageService.delete_assets(old_assets)
    return episode


@router.post("/{id}/approve-outline")
async def approve_outline(
    id: str,
    payload: Optional[ApproveOutlineRequest] = None,
    db: AsyncSession = Depends(get_db)
):
    """Approves the outline and populates scenes sequentially (all_sequential, first_only, or empty)."""
    result = await db.execute(
        select(Episode)
        .options(selectinload(Episode.characters), selectinload(Episode.scenes))
        .where(Episode.id == id)
    )
    episode = result.scalar_one_or_none()
    if not episode or not episode.outline_data:
        raise HTTPException(status_code=400, detail="Episode or outline missing")

    old_assets: List[Optional[str]] = []
    for old_scene in episode.scenes:
        old_assets.extend(_collect_scene_media(old_scene))
        await db.delete(old_scene)
    await db.flush()

    mode = payload.mode if payload else "all_sequential"
    generated_scenes = []

    try:
        if mode == "first_only":
            first_scene = await ScreenplayAgent.generate_single_scene(
                outline_data=episode.outline_data,
                characters=episode.characters,
                scene_number=1,
            )
            generated_scenes = [first_scene]
        elif mode == "all_sequential":
            generated_scenes = await ScreenplayAgent.generate_screenplay(
                outline_data=episode.outline_data,
                characters=episode.characters
            )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Screenplay generation failed: {e}")

    for idx, s_data in enumerate(generated_scenes, start=1):
        db.add(_build_scene_model(episode.id, idx, s_data, episode.characters))

    episode.current_step = "SCRIPT_REVIEW"
    await db.commit()
    await db.refresh(episode, ["characters", "scenes"])

    await MediaStorageService.delete_assets(old_assets)
    return episode


@router.post("/{id}/render-episode")
async def render_final_episode(id: str, db: AsyncSession = Depends(get_db)):
    """Concatenates all approved scene clips into the master episode MP4."""
    try:
        MediaStorageService.validate_active_storage_config()
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    result = await db.execute(
        select(Episode)
        .options(selectinload(Episode.scenes))
        .where(Episode.id == id)
    )
    episode = result.scalar_one_or_none()
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")

    clip_paths = [
        s.clip_url for s in episode.scenes
        if s.clip_url and MediaStorageService.asset_exists(s.clip_url)
    ]
    if not clip_paths:
        raise HTTPException(status_code=400, detail="No rendered scene clips available to concatenate")

    master_path = VideoEngine.concatenate_episode(
        clip_paths=clip_paths,
        cover_image_path=episode.cover_image_url,
        episode_title=episode.title or "Episode"
    )

    try:
        final_master_url = await MediaStorageService.persist_asset(master_path)
    except MediaStorageConfigurationError as e:
        Path(master_path).unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        Path(master_path).unlink(missing_ok=True)
        raise HTTPException(status_code=502, detail=f"Failed to persist master video: {e}")

    old_master = episode.master_video_url
    episode.master_video_url = final_master_url
    episode.current_step = "COMPLETED"
    await db.commit()

    if old_master and old_master != final_master_url:
        await MediaStorageService.delete_asset(old_master)

    return {"master_video_url": final_master_url, "status": "COMPLETED"}
