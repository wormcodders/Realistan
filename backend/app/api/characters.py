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
from app.models.episode import Episode
from app.models.global_character import GlobalCharacter
from app.schemas.all_schemas import (
    CharacterCreate,
    CharacterUpdate,
    CharacterResponse,
    GlobalCharacterResponse,
    ImportGlobalCharactersRequest,
)
from app.services.media_storage import MediaStorageService, MediaStorageConfigurationError
from app.api.global_cast import (
    delete_assets_if_unreferenced,
    normalize_character_tag,
    persist_and_swap_reference_image,
)

router = APIRouter(tags=["Characters"])


def _next_available_speaker_slot(existing: List[Character]) -> int:
    used_slots = {int(c.speaker_slot) for c in existing if c.speaker_slot is not None}
    for candidate in range(4):
        if candidate not in used_slots:
            return candidate
    return len(existing) % 4


def _unique_character_tag(raw_tag: str | None, fallback_name: str, existing: List[Character]) -> str:
    base_tag = normalize_character_tag(raw_tag, fallback_name)
    used_tags = {(c.tag or "").strip().lower() for c in existing if c.tag}
    if base_tag.lower() not in used_tags:
        return base_tag
    suffix = 2
    while f"{base_tag}_{suffix}".lower() in used_tags:
        suffix += 1
    return f"{base_tag}_{suffix}"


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
    result = await db.execute(select(Character).where(Character.episode_id == episode_id))
    existing = list(result.scalars().all())
    slot = _next_available_speaker_slot(existing)
    clean_tag = _unique_character_tag(data.tag, data.name, existing)

    character = Character(
        episode_id=episode_id,
        global_character_id=data.global_character_id,
        name=data.name.strip(),
        tag=clean_tag,
        gender=(data.gender or "").strip(),
        voice_id=(data.voice_id or "").strip(),
        description=data.description or "",
        speaker_slot=slot,
        voice_sample_transcript=data.voice_sample_transcript or "",
    )
    db.add(character)
    await db.commit()
    await db.refresh(character)
    return character


@router.post("/episodes/{episode_id}/characters/from-global", response_model=List[CharacterResponse])
async def add_characters_from_global(
    episode_id: str,
    payload: ImportGlobalCharactersRequest,
    db: AsyncSession = Depends(get_db),
):
    """Creates independent episode character copies from selected Global Cast profiles."""
    episode = await db.get(Episode, episode_id)
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")

    requested_ids = list(dict.fromkeys([gid.strip() for gid in payload.global_character_ids if gid and gid.strip()]))
    if not requested_ids:
        return []

    global_rows = (
        await db.execute(select(GlobalCharacter).where(GlobalCharacter.id.in_(requested_ids)))
    ).scalars().all()
    by_id = {gc.id: gc for gc in global_rows}
    missing = [gid for gid in requested_ids if gid not in by_id]
    if missing:
        raise HTTPException(status_code=404, detail=f"Global character(s) not found: {', '.join(missing)}")

    existing = list(
        (await db.execute(select(Character).where(Character.episode_id == episode_id))).scalars().all()
    )
    already_linked_ids = {c.global_character_id for c in existing if c.global_character_id}

    created_chars: List[Character] = []
    for gid in requested_ids:
        if gid in already_linked_ids:
            continue
        gc = by_id[gid]
        slot = _next_available_speaker_slot(existing)
        unique_tag = _unique_character_tag(gc.default_tag, gc.name, existing)
        char = Character(
            episode_id=episode_id,
            global_character_id=gc.id,
            name=gc.name,
            tag=unique_tag,
            gender=(gc.gender or "").strip(),
            voice_id=(gc.voice_id or "").strip(),
            description=gc.description or "",
            reference_image_url=gc.reference_image_url,
            speaker_slot=slot,
            voice_sample_transcript="",
        )
        db.add(char)
        existing.append(char)
        already_linked_ids.add(gc.id)
        created_chars.append(char)

    if not created_chars:
        return []

    await db.commit()
    for ch in created_chars:
        await db.refresh(ch)
    return created_chars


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
    if data.voice_id is not None:
        character.voice_id = data.voice_id.strip()
    if data.description is not None:
        character.description = data.description
    if data.speaker_slot is not None:
        character.speaker_slot = data.speaker_slot
    if data.voice_sample_transcript is not None:
        character.voice_sample_transcript = data.voice_sample_transcript

    await db.commit()
    await db.refresh(character)
    return character


@router.post("/characters/{id}/save-to-global", response_model=GlobalCharacterResponse)
async def save_character_to_global(id: str, db: AsyncSession = Depends(get_db)):
    """Saves an episode character to the Global Cast library and links its copy (or updates the linked profile)."""
    character = await db.get(Character, id)
    if not character:
        raise HTTPException(status_code=404, detail="Character not found")

    existing_gc = (
        await db.get(GlobalCharacter, character.global_character_id)
        if character.global_character_id
        else None
    )
    if existing_gc:
        old_ref = existing_gc.reference_image_url
        existing_gc.name = character.name
        existing_gc.default_tag = normalize_character_tag(character.tag, character.name)
        existing_gc.gender = (character.gender or "").strip()
        existing_gc.voice_id = (character.voice_id or "").strip()
        existing_gc.description = character.description or ""
        existing_gc.reference_image_url = character.reference_image_url
        await db.commit()
        await db.refresh(existing_gc)
        if old_ref and old_ref != existing_gc.reference_image_url:
            await delete_assets_if_unreferenced(db, [old_ref])
        return existing_gc

    gc = GlobalCharacter(
        name=character.name,
        default_tag=normalize_character_tag(character.tag, character.name),
        gender=(character.gender or "").strip(),
        voice_id=(character.voice_id or "").strip(),
        description=character.description or "",
        reference_image_url=character.reference_image_url,
    )
    db.add(gc)
    await db.flush()
    character.global_character_id = gc.id
    await db.commit()
    await db.refresh(gc)
    return gc


@router.post("/characters/{id}/sync-from-global", response_model=CharacterResponse)
async def sync_character_from_global(id: str, db: AsyncSession = Depends(get_db)):
    """Refreshes an episode character copy with the latest identity, portrait, and voice from Global Cast."""
    character = await db.get(Character, id)
    if not character:
        raise HTTPException(status_code=404, detail="Character not found")
    if not character.global_character_id:
        raise HTTPException(status_code=400, detail="Character is not linked to a Global Cast entry")

    gc = await db.get(GlobalCharacter, character.global_character_id)
    if not gc:
        raise HTTPException(status_code=404, detail="Linked Global Cast entry no longer exists")

    old_ref = character.reference_image_url
    character.name = gc.name
    character.gender = (gc.gender or "").strip()
    character.voice_id = (gc.voice_id or "").strip()
    character.description = gc.description or ""
    character.reference_image_url = gc.reference_image_url
    await db.commit()
    await db.refresh(character)

    if old_ref and old_ref != character.reference_image_url:
        await delete_assets_if_unreferenced(db, [old_ref])

    return character


@router.post("/characters/{id}/upload-reference")
async def upload_character_reference_image(id: str, file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Character).where(Character.id == id))
    character = result.scalar_one_or_none()
    if not character:
        raise HTTPException(status_code=404, detail="Character not found")

    final_url = await persist_and_swap_reference_image(db, character, "char_ref", file)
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
        await delete_assets_if_unreferenced(db, [old_voice])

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
    await delete_assets_if_unreferenced(db, assets)
    return {"status": "deleted"}
