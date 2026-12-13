import shutil
import uuid
from pathlib import Path
from typing import List
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.core.config import settings
from app.models.character import Character
from app.schemas.all_schemas import CharacterCreate, CharacterUpdate, CharacterResponse
from app.services.media_storage import MediaStorageService, MediaStorageConfigurationError

router = APIRouter(tags=["Characters"])


@router.get("/episodes/{episode_id}/characters", response_model=List[CharacterResponse])
async def list_characters(episode_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Character)
        .where(Character.episode_id == episode_id)
        .order_by(Character.speaker_slot)
    )
    return result.scalars().all()


@router.post("/episodes/{episode_id}/characters", response_model=CharacterResponse)
async def create_character(episode_id: str, data: CharacterCreate, db: AsyncSession = Depends(get_db)):
    # Auto assign speaker slot 0..3
    result = await db.execute(select(Character).where(Character.episode_id == episode_id))
    existing = result.scalars().all()
    slot = len(existing) % 4

    clean_tag = data.tag if data.tag else f"@{data.name.lower().replace(' ', '_')}"
    if not clean_tag.startswith("@"):
        clean_tag = f"@{clean_tag}"

    character = Character(
        episode_id=episode_id,
        name=data.name,
        tag=clean_tag,
        gender=(data.gender or "").strip(),
        description=data.description or "",
        speaker_slot=slot,
        voice_sample_transcript=data.voice_sample_transcript or "",
    )
    db.add(character)
    await db.commit()
    await db.refresh(character)
    return character


@router.patch("/characters/{id}", response_model=CharacterResponse)
async def update_character(id: str, data: CharacterUpdate, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Character).where(Character.id == id))
    character = result.scalar_one_or_none()
    if not character:
        raise HTTPException(status_code=404, detail="Character not found")

    if data.name is not None:
        character.name = data.name.strip()
    if data.gender is not None:
        character.gender = data.gender.strip()
    if data.description is not None:
        character.description = data.description
    if data.speaker_slot is not None:
        character.speaker_slot = data.speaker_slot
    if data.voice_sample_transcript is not None:
        character.voice_sample_transcript = data.voice_sample_transcript

    await db.commit()
    await db.refresh(character)
    return character


@router.post("/characters/{id}/upload-reference")
async def upload_character_reference_image(id: str, file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    try:
        MediaStorageService.validate_active_storage_config()
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    result = await db.execute(select(Character).where(Character.id == id))
    character = result.scalar_one_or_none()
    if not character:
        raise HTTPException(status_code=404, detail="Character not found")

    ext = Path(file.filename or "").suffix or ".png"
    filename = f"char_ref_{character.id[:8]}_{uuid.uuid4().hex[:6]}{ext}"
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
        raise HTTPException(status_code=502, detail=f"Failed to persist reference image: {e}")

    old_ref = character.reference_image_url
    character.reference_image_url = final_url
    await db.commit()

    if old_ref and old_ref != final_url:
        await MediaStorageService.delete_asset(old_ref)

    return {"reference_image_url": final_url}


@router.post("/characters/{id}/upload-voice")
async def upload_character_voice_sample(id: str, file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    try:
        MediaStorageService.validate_active_storage_config()
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    result = await db.execute(select(Character).where(Character.id == id))
    character = result.scalar_one_or_none()
    if not character:
        raise HTTPException(status_code=404, detail="Character not found")

    ext = Path(file.filename or "").suffix or ".wav"
    filename = f"char_voice_{character.id[:8]}_{uuid.uuid4().hex[:6]}{ext}"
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
        raise HTTPException(status_code=502, detail=f"Failed to persist voice sample: {e}")

    old_voice = character.voice_sample_audio_url
    character.voice_sample_audio_url = final_url
    await db.commit()

    if old_voice and old_voice != final_url:
        await MediaStorageService.delete_asset(old_voice)

    return {"voice_sample_audio_url": final_url}


@router.delete("/characters/{id}")
async def delete_character(id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Character).where(Character.id == id))
    character = result.scalar_one_or_none()
    if not character:
        raise HTTPException(status_code=404, detail="Character not found")

    assets = [character.reference_image_url, character.voice_sample_audio_url]
    await db.delete(character)
    await db.commit()
    await MediaStorageService.delete_assets(assets)
    return {"status": "deleted"}
