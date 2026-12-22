import shutil
import uuid
from pathlib import Path
from typing import Iterable, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.models.character import Character
from app.models.global_character import GlobalCharacter
from app.schemas.all_schemas import (
    GlobalCharacterCreate,
    GlobalCharacterResponse,
    GlobalCharacterUpdate,
)
from app.services.media_storage import MediaStorageConfigurationError, MediaStorageService
from app.services.storage_cleanup import StorageCleanupService

router = APIRouter(prefix="/global-cast", tags=["Global Cast"])


def normalize_character_tag(raw_tag: Optional[str], fallback_name: str = "") -> str:
    """Normalizes a character handle to a consistent lowercase `@tag` format."""
    base = (raw_tag or "").strip() or (fallback_name or "character").strip()
    clean = "_".join(base.lower().split())
    if not clean.startswith("@"):
        clean = f"@{clean}"
    return clean


async def delete_assets_if_unreferenced(
    db: AsyncSession,
    candidate_urls: Iterable[Optional[str]],
) -> None:
    """Deletes only assets no longer referenced anywhere in Global Cast, Characters, Episodes, or Scenes."""
    deletable = await StorageCleanupService.filter_unreferenced_assets(db, candidate_urls)
    if deletable:
        await MediaStorageService.delete_assets(deletable)


async def persist_and_swap_reference_image(
    db: AsyncSession,
    target_obj: object,
    filename_prefix: str,
    file: UploadFile,
) -> str:
    """Uploads and persists a character reference portrait, safely cleaning the prior portrait only if unreferenced."""
    try:
        MediaStorageService.validate_active_storage_config()
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    ext = Path(file.filename or "").suffix or ".png"
    obj_id = str(getattr(target_obj, "id", "") or uuid.uuid4().hex)
    filename = f"{filename_prefix}_{obj_id[:8]}_{uuid.uuid4().hex[:6]}{ext}"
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

    old_ref = getattr(target_obj, "reference_image_url", None)
    setattr(target_obj, "reference_image_url", final_url)
    await db.commit()

    if old_ref and old_ref != final_url:
        await delete_assets_if_unreferenced(db, [old_ref])

    return final_url


@router.get("", response_model=List[GlobalCharacterResponse])
async def list_global_cast(db: AsyncSession = Depends(get_db)):
    """Lists all studio-wide reusable characters."""
    result = await db.execute(
        select(GlobalCharacter).order_by(GlobalCharacter.created_at.desc(), GlobalCharacter.name.asc())
    )
    return result.scalars().all()


@router.post("", response_model=GlobalCharacterResponse)
async def create_global_character(data: GlobalCharacterCreate, db: AsyncSession = Depends(get_db)):
    """Creates a new Global Cast profile reusable across episodes."""
    clean_name = (data.name or "").strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Character name is required.")

    gc = GlobalCharacter(
        name=clean_name,
        default_tag=normalize_character_tag(data.default_tag, clean_name),
        gender=(data.gender or "").strip(),
        voice_id=(data.voice_id or "").strip(),
        description=(data.description or "").strip(),
    )
    db.add(gc)
    await db.commit()
    await db.refresh(gc)
    return gc


@router.patch("/{id}", response_model=GlobalCharacterResponse)
async def update_global_character(
    id: str,
    data: GlobalCharacterUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Updates an existing Global Cast profile without mutating independent episode copies."""
    gc = await db.get(GlobalCharacter, id)
    if not gc:
        raise HTTPException(status_code=404, detail="Global character not found")

    if data.name is not None:
        clean_name = data.name.strip()
        if not clean_name:
            raise HTTPException(status_code=400, detail="Character name cannot be empty.")
        gc.name = clean_name
    if data.default_tag is not None:
        gc.default_tag = normalize_character_tag(data.default_tag, gc.name)
    if data.gender is not None:
        gc.gender = data.gender.strip()
    if data.voice_id is not None:
        gc.voice_id = data.voice_id.strip()
    if data.description is not None:
        gc.description = data.description

    await db.commit()
    await db.refresh(gc)
    return gc


@router.post("/{id}/upload-reference")
async def upload_global_character_reference_image(
    id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """Uploads or replaces a Global Cast member's reference portrait."""
    gc = await db.get(GlobalCharacter, id)
    if not gc:
        raise HTTPException(status_code=404, detail="Global character not found")

    final_url = await persist_and_swap_reference_image(db, gc, "global_char_ref", file)
    return {"reference_image_url": final_url}


@router.delete("/{id}")
async def delete_global_character(id: str, db: AsyncSession = Depends(get_db)):
    """Deletes a Global Cast profile while preserving existing episode characters and any shared portrait still in use."""
    gc = await db.get(GlobalCharacter, id)
    if not gc:
        raise HTTPException(status_code=404, detail="Global character not found")

    ref_img = gc.reference_image_url
    await db.execute(
        update(Character)
        .where(Character.global_character_id == id)
        .values(global_character_id=None)
    )
    await db.delete(gc)
    await db.commit()

    await delete_assets_if_unreferenced(db, [ref_img])
    return {"status": "deleted", "id": id}
