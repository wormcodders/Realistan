from typing import List, Dict, Optional
import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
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


CURATED_FISH_VOICES = [
    {
        "voice_id": "6366ea69a97d41ada9eb855a64e56fba",
        "title": "Bunty (Indian Male - Warm & Confident)",
        "languages": ["hi", "en"],
        "tags": ["male", "warm", "confident", "Hindi", "Indian Accent"],
        "curated": True,
    },
    {
        "voice_id": "7cccb9161ca24b13861f77f038aaa97a",
        "title": "Amir (Indian Male - Conversational)",
        "languages": ["en", "hi"],
        "tags": ["male", "conversational", "friendly", "South Asian", "Indian-Accent"],
        "curated": True,
    },
    {
        "voice_id": "0de8162a9e384545a0106046b57488a7",
        "title": "Narration Hindi (Deep Male Storyteller)",
        "languages": ["hi"],
        "tags": ["male", "deep", "clear", "narrator", "Hindi"],
        "curated": True,
    },
    {
        "voice_id": "57d3b77e5746448db5ef44e0b3dc22df",
        "title": "Senpaispider (Young Male - Energetic)",
        "languages": ["hi"],
        "tags": ["male", "young", "energetic", "character-voice", "Hindi"],
        "curated": True,
    },
    {
        "voice_id": "94fc4065e6e04b9baf1aea2107e91d66",
        "title": "Friendly Hindi Voice (Young Female - Expressive)",
        "languages": ["hi"],
        "tags": ["female", "young", "cheerful", "warm", "expressive", "storytelling"],
        "curated": True,
    },
    {
        "voice_id": "2b9e2a84cb664489a7ab9ca71af5dff5",
        "title": "Indian Girl (Young Female - Bright)",
        "languages": ["hi"],
        "tags": ["female", "young", "friendly", "bright", "animated"],
        "curated": True,
    },
    {
        "voice_id": "4d7609058bd34213b1378b29efbde1f1",
        "title": "Girl Hindi (Young Female - Clear)",
        "languages": ["hi"],
        "tags": ["female", "young", "confident", "clear", "Hindi"],
        "curated": True,
    },
]


@router.get("/fish-voices")
async def list_fish_voices(
    query: str = Query(default="", max_length=80),
    language: str = Query(default="hi", max_length=12),
):
    """Returns curated Hindi/Indian presets plus live Fish Audio public directory search results."""
    q_clean = (query or "").strip()
    q_lower = q_clean.lower()
    lang_clean = (language or "").strip().lower()

    results: List[Dict] = []
    seen_ids = set()

    for item in CURATED_FISH_VOICES:
        if q_lower:
            haystack = " ".join([item["title"], *item["tags"], *item["languages"], item["voice_id"]]).lower()
            if q_lower not in haystack:
                continue
        seen_ids.add(item["voice_id"])
        results.append(item)

    params: Dict[str, object] = {"page_size": 15, "sort_by": "task_count"}
    if q_clean:
        params["title"] = q_clean
    if lang_clean and lang_clean != "all":
        params["language"] = lang_clean

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get("https://api.fish.audio/model", params=params)
            if resp.status_code == 200:
                data = resp.json()
                for entry in data.get("items") or []:
                    vid = str(entry.get("_id") or "").strip()
                    if not vid or vid in seen_ids:
                        continue
                    seen_ids.add(vid)
                    results.append({
                        "voice_id": vid,
                        "title": str(entry.get("title") or vid).strip(),
                        "languages": list(entry.get("languages") or []),
                        "tags": list(entry.get("tags") or [])[:8],
                        "curated": False,
                    })
    except Exception:
        pass

    return results
