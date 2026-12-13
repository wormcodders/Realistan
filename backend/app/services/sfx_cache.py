import os
import shutil
import hashlib
import logging
from pathlib import Path
from typing import Tuple
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import utc_now
from app.models.sfx_cache import SFXCacheItem
from app.providers.sfx.stable_audio import StableAudio3Provider
from app.services.media_storage import MediaStorageService

logger = logging.getLogger("SFXCacheService")

class SFXCacheService:
    @classmethod
    def compute_cache_key(cls, prompt: str, duration: float) -> str:
        norm = f"{prompt.lower().strip()}_{round(float(duration), 1)}"
        return hashlib.sha256(norm.encode('utf-8')).hexdigest()

    @classmethod
    async def get_or_generate_sfx(
        cls,
        prompt: str,
        duration: float,
        session: AsyncSession,
        sfx_provider: StableAudio3Provider
    ) -> Tuple[str, bool]:
        """
        Retrieves sound effect audio from cache or generates via Stable Audio 3.
        Returns: (audio_filepath, is_cache_hit)
        """
        cache_key = cls.compute_cache_key(prompt, duration)
        
        # Check SQLite DB
        result = await session.execute(select(SFXCacheItem).where(SFXCacheItem.cache_key == cache_key))
        cached_item = result.scalar_one_or_none()
        
        if cached_item and MediaStorageService.asset_exists(cached_item.audio_path):
            cached_item.hit_count += 1
            cached_item.last_hit_at = utc_now()
            try:
                await session.commit()
            except Exception as e:
                await session.rollback()
                logger.warning(f"Could not update SFX cache hit stats: {e}")
            logger.info(f"SFX Cache HIT [0 tokens used]: '{prompt}' ({duration}s) -> {cached_item.audio_path}")
            return cached_item.audio_path, True

        MediaStorageService.validate_active_storage_config()

        # Cache Miss: Generate
        logger.info(f"SFX Cache MISS: Generating new sound effect for '{prompt}' ({duration}s)...")
        generated_path = await sfx_provider.generate_sfx(prompt=prompt, duration=duration, session=session)
        
        # Persist copy to local SFX storage
        ext = Path(generated_path).suffix or ".wav"
        target_path = settings.SFX_CACHE_DIR / f"sfx_{cache_key[:12]}{ext}"
        try:
            shutil.copy2(generated_path, str(target_path))
            final_path = str(target_path)
        except Exception:
            final_path = generated_path

        # Persist to Catbox.moe when active (requires mandatory CATBOX_USERHASH)
        final_path = await MediaStorageService.persist_asset(final_path)

        # Save to database
        try:
            if not cached_item:
                new_item = SFXCacheItem(
                    cache_key=cache_key,
                    prompt_clean=prompt.lower().strip(),
                    duration=round(float(duration), 1),
                    audio_path=final_path,
                    hit_count=1
                )
                session.add(new_item)
            else:
                cached_item.audio_path = final_path
                
            await session.commit()
        except Exception as e:
            await session.rollback()
            logger.warning(f"Could not persist SFX cache entry: {e}")

        return final_path, False
