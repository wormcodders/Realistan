from typing import List, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.core.token_manager import HFTokenManager
from app.core.audio_tags import get_drama3_tag_manifest
from app.models.token_state import HFTokenState
from app.schemas.all_schemas import TokenAddRequest, TokenAddResponse

router = APIRouter(prefix="/tokens", tags=["Tokens & Tags"])

@router.get("/status")
async def get_token_pool_status(db: AsyncSession = Depends(get_db)):
    """Returns status of all Hugging Face tokens in pool."""
    return await HFTokenManager.get_status_summary(db)

@router.post("", response_model=TokenAddResponse)
async def add_tokens_to_pool(req: TokenAddRequest, db: AsyncSession = Depends(get_db)):
    """Saves one or more Hugging Face tokens (comma or newline separated) into the database."""
    result = await HFTokenManager.add_tokens(req.tokens, session=db)
    if result["added"] == 0 and result["skipped"] == 0:
        raise HTTPException(
            status_code=400,
            detail="No valid tokens provided. Paste one or more HF tokens separated by commas or newlines.",
        )
    return result

@router.delete("/{token_hash}")
async def delete_token_from_pool(token_hash: str, db: AsyncSession = Depends(get_db)):
    """Deletes a Hugging Face token from the database token pool."""
    deleted = await HFTokenManager.delete_token(token_hash, session=db)
    if not deleted:
        raise HTTPException(status_code=404, detail="Token not found")
    return {"status": "deleted", "token_hash": token_hash}

@router.post("/reset")
async def reset_token_cooldowns(db: AsyncSession = Depends(get_db)):
    """Manually resets all exhausted token cooldowns across all services."""
    result = await db.execute(select(HFTokenState))
    states = result.scalars().all()
    for s in states:
        s.is_exhausted = False
        s.exhausted_until = None
        s.exhausted_image_until = None
        s.exhausted_tts_until = None
        s.exhausted_sfx_until = None
    await db.commit()
    return {"status": "all token cooldowns reset"}

@router.post("/{token_hash}/reset")
async def reset_single_token(
    token_hash: str,
    service: Optional[str] = None,
    db: AsyncSession = Depends(get_db)
):
    """Manually resets cooldowns for a single token (optionally for a specific service)."""
    result = await db.execute(select(HFTokenState).where(HFTokenState.token_hash == token_hash))
    state = result.scalar_one_or_none()
    if state:
        srv = (service or "all").lower()
        if srv == "image":
            state.exhausted_image_until = None
        elif srv == "tts":
            state.exhausted_tts_until = None
        elif srv == "sfx":
            state.exhausted_sfx_until = None
        else:
            state.is_exhausted = False
            state.exhausted_until = None
            state.exhausted_image_until = None
            state.exhausted_tts_until = None
            state.exhausted_sfx_until = None
            
        await db.commit()
        return {"status": f"token {state.masked_token} reset for {srv}"}
    return {"status": "token not found"}

@router.get("/drama3-tags")
async def get_drama3_tags():
    """Returns the Fish Audio Drama 3 tag catalog for UI popups and autocomplete."""
    return get_drama3_tag_manifest()
