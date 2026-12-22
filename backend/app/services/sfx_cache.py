import hashlib
import logging
import os
import re
import shutil
import unicodedata
import uuid
from pathlib import Path
from typing import List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import utc_now
from app.models.scene import Scene
from app.models.sfx_cache import SFXCacheItem
from app.providers.sfx.stable_audio import StableAudio3Provider
from app.services.media_storage import MediaStorageService

logger = logging.getLogger("SFXCacheService")

_COMPOUND_REPLACEMENTS = (
    (r"\bdoor\s+bell(s)?\b", r"doorbell\1"),
    (r"\bfoot\s+step(s)?\b", r"footstep\1"),
    (r"\brain\s+drop(s)?\b", r"raindrop\1"),
    (r"\bthunder\s+storm(s)?\b", r"thunderstorm\1"),
    (r"\bwater\s+fall(s)?\b", r"waterfall\1"),
    (r"\bkey\s+board(s)?\b", r"keyboard\1"),
    (r"\bcell\s+phone(s)?\b", r"phone\1"),
)


class SFXCacheService:
    @classmethod
    def canonicalize_sfx_prompt(cls, prompt: str) -> str:
        """
        Normalizes SFX descriptions so minor punctuation, article, spacing, and
        compound variants (e.g. 'Loud door bell ring.' vs 'doorbell ring') share
        one canonical local cache entry regardless of target duration.
        """
        text = unicodedata.normalize("NFKC", (prompt or "")).lower().strip()
        text = re.sub(r"[^a-z0-9\s]", " ", text)
        for pattern, repl in _COMPOUND_REPLACEMENTS:
            text = re.sub(pattern, repl, text)
        tokens = [tok for tok in text.split() if tok not in {"a", "an", "the"}]
        return " ".join(tokens)

    @classmethod
    def compute_cache_key(cls, prompt: str, duration: float = 0.0) -> str:  # noqa: ARG003
        canonical = cls.canonicalize_sfx_prompt(prompt) or (prompt or "").lower().strip()
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    async def _find_matching_cache_items(
        cls,
        session: AsyncSession,
        prompt: str,
    ) -> Tuple[str, str, List[SFXCacheItem]]:
        canonical = cls.canonicalize_sfx_prompt(prompt)
        cache_key = cls.compute_cache_key(prompt)
        all_items = (await session.execute(select(SFXCacheItem))).scalars().all()
        matching = [
            item
            for item in all_items
            if item.cache_key == cache_key
            or (canonical and cls.canonicalize_sfx_prompt(item.prompt_clean) == canonical)
        ]
        matching.sort(
            key=lambda it: (it.last_hit_at or it.created_at or utc_now()),
            reverse=True,
        )
        return canonical, cache_key, matching

    @classmethod
    async def _cleanup_sfx_files(
        cls,
        stale_paths: List[str],
        *,
        keep_path: Optional[str] = None,
        cache_prefix: Optional[str] = None,
        session: Optional[AsyncSession] = None,
    ) -> None:
        """
        Deletes superseded SFX files for a canonical sound kind (keeping only the latest one),
        and safely remaps any Scene rows that pointed at evicted duplicate paths.
        """
        keep_norm = str(keep_path or "").strip()
        keep_name = Path(keep_norm).name if keep_norm else ""

        to_delete: List[str] = []
        seen: set[str] = set()
        resolved_keep_local = (
            MediaStorageService.get_mirrored_local_path(keep_norm) or keep_norm
        )
        keep_local_name = Path(resolved_keep_local).name if resolved_keep_local else ""

        for raw_p in stale_paths:
            val = (raw_p or "").strip()
            if not val or val == keep_norm:
                continue
            if not MediaStorageService.is_remote_url(val) and keep_local_name and Path(val).name == keep_local_name:
                continue
            if val not in seen:
                seen.add(val)
                to_delete.append(val)

        # Also catch any orphan file fragments matching this canonical prefix inside SFX_CACHE_DIR
        if cache_prefix and settings.SFX_CACHE_DIR.exists():
            for cand in settings.SFX_CACHE_DIR.glob(f"{cache_prefix}*"):
                if cand.is_file() and cand.name != keep_local_name and str(cand) not in seen:
                    seen.add(str(cand))
                    to_delete.append(str(cand))

        if not to_delete:
            return

        if session is not None and keep_norm:
            old_set = set(to_delete)
            old_names = {Path(p).name for p in to_delete if not MediaStorageService.is_remote_url(p)}
            scenes = (await session.execute(select(Scene))).scalars().all()
            for sc in scenes:
                if sc.sfx_audio_url and (
                    sc.sfx_audio_url in old_set
                    or (not MediaStorageService.is_remote_url(sc.sfx_audio_url) and Path(sc.sfx_audio_url).name in old_names)
                ):
                    sc.sfx_audio_url = keep_norm

        await MediaStorageService.delete_assets(to_delete)

    @classmethod
    def _ensure_local_copy_in_sfx_cache(
        cls,
        src_path: str,
        cache_key: str,
    ) -> str:
        """Ensures the active SFX file resides inside settings.SFX_CACHE_DIR cleanly."""
        settings.SFX_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        src = Path(src_path)
        ext = src.suffix or ".wav"
        prefix = f"sfx_{cache_key[:12]}"
        target_path = settings.SFX_CACHE_DIR / f"{prefix}_{uuid.uuid4().hex[:6]}{ext}"

        if src.exists() and src.is_file():
            shutil.copy2(str(src), str(target_path))
            # Remove staging file (e.g. MockSFXProvider's sfx_mock_*.wav inside SFX_CACHE_DIR or TEMP/MEDIA)
            try:
                src_resolved = src.resolve()
                storage_roots = (
                    settings.MEDIA_DIR.resolve(),
                    settings.TEMP_DIR.resolve(),
                    settings.SFX_CACHE_DIR.resolve(),
                )
                if src_resolved != target_path.resolve() and any(
                    r in src_resolved.parents for r in storage_roots
                ):
                    src.unlink(missing_ok=True)
            except Exception:
                pass
            return str(target_path)
        return src_path

    @classmethod
    async def get_or_generate_sfx(
        cls,
        prompt: str,
        duration: float,
        session: AsyncSession,
        sfx_provider: StableAudio3Provider,
        force_regenerate: bool = False,
    ) -> Tuple[str, bool]:
        """
        Retrieves canonical cached sound effect audio or generates via Stable Audio 3.
        Always saves SFX locally inside settings.SFX_CACHE_DIR, reuses the existing local
        cache across scenes without calling the API, and keeps ONLY the latest 1 audio file
        per sound kind (evicting any older duplicate files of the same kind).

        Returns: (audio_filepath, is_cache_hit)
        """
        canonical, cache_key, matching_items = await cls._find_matching_cache_items(session, prompt)
        cache_prefix = f"sfx_{cache_key[:12]}"

        if not force_regenerate:
            for idx, item in enumerate(matching_items):
                cand_path = (item.audio_path or "").strip()
                exists = False
                local_copy: Optional[str] = None

                if cand_path:
                    if MediaStorageService.is_remote_url(cand_path):
                        mirrored = (
                            MediaStorageService.get_mirrored_local_path(cand_path)
                            if MediaStorageService.prefers_local_storage()
                            else None
                        )
                        if mirrored:
                            local_copy = mirrored
                            exists = True
                        else:
                            local_matches = (
                                sorted(
                                    settings.SFX_CACHE_DIR.glob(f"{cache_prefix}*"),
                                    key=lambda p: p.stat().st_mtime,
                                    reverse=True,
                                )
                                if MediaStorageService.prefers_local_storage()
                                else []
                            )
                            if local_matches:
                                local_copy = str(local_matches[0])
                                MediaStorageService.record_mirror_mapping(cand_path, local_copy)
                                await MediaStorageService._record_mirror_db_entry(cand_path, local_copy, session=session)
                                exists = True
                            else:
                                downloaded = await MediaStorageService.ensure_local_file(cand_path)
                                if downloaded and os.path.exists(downloaded):
                                    if MediaStorageService.prefers_local_storage():
                                        local_copy = cls._ensure_local_copy_in_sfx_cache(downloaded, cache_key)
                                        MediaStorageService.record_mirror_mapping(cand_path, local_copy)
                                        await MediaStorageService._record_mirror_db_entry(cand_path, local_copy, session=session)
                                    else:
                                        local_copy = downloaded
                                    exists = True
                    elif os.path.exists(cand_path):
                        if not Path(cand_path).name.startswith(cache_prefix):
                            local_copy = cls._ensure_local_copy_in_sfx_cache(cand_path, cache_key)
                        else:
                            local_copy = cand_path
                        exists = True

                if exists and local_copy:
                    resolved_url = cand_path if MediaStorageService.is_remote_url(cand_path) else local_copy
                    if MediaStorageService.is_catbox_enabled() and not MediaStorageService.is_remote_url(resolved_url):
                        MediaStorageService.validate_active_storage_config()
                        resolved_url = await MediaStorageService.persist_asset(
                            local_copy,
                            remove_local_after_upload=False,
                        )
                    elif not MediaStorageService.is_catbox_enabled():
                        resolved_url = local_copy

                    item.cache_key = cache_key
                    item.prompt_clean = canonical or prompt.lower().strip()
                    item.audio_path = resolved_url
                    item.hit_count = int(item.hit_count or 0) + 1
                    item.last_hit_at = utc_now()

                    stale_paths = [
                        other.audio_path
                        for other_idx, other in enumerate(matching_items)
                        if other_idx != idx and other.audio_path
                    ]
                    for other_idx, other in enumerate(matching_items):
                        if other_idx != idx:
                            await session.delete(other)

                    await cls._cleanup_sfx_files(
                        stale_paths,
                        keep_path=resolved_url,
                        cache_prefix=cache_prefix,
                        session=session,
                    )
                    try:
                        await session.commit()
                    except Exception as e:
                        await session.rollback()
                        logger.warning(f"Could not update SFX cache hit stats: {e}")

                    logger.info(
                        f"SFX Cache HIT [0 tokens used]: '{prompt}' ({duration}s) -> {resolved_url}"
                    )
                    return resolved_url, True

        MediaStorageService.validate_active_storage_config()

        # Cache Miss or explicit Force-Regenerate: synthesize fresh SFX and keep only the latest 1 copy
        logger.info(
            f"SFX {'REGENERATE' if force_regenerate else 'Cache MISS'}: "
            f"Generating sound effect for '{prompt}' ({duration}s)..."
        )
        generated_path = await sfx_provider.generate_sfx(
            prompt=prompt,
            duration=duration,
            session=session,
        )

        local_cached_path = cls._ensure_local_copy_in_sfx_cache(generated_path, cache_key)
        final_path = local_cached_path
        if MediaStorageService.is_catbox_enabled():
            # Upload to Catbox while retaining the local cached copy inside settings.SFX_CACHE_DIR
            final_path = await MediaStorageService.persist_asset(
                local_cached_path,
                remove_local_after_upload=False,
            )

        stale_paths = [it.audio_path for it in matching_items if it.audio_path]
        survivor = matching_items[0] if matching_items else None
        for extra in matching_items[1:]:
            await session.delete(extra)

        try:
            if survivor is not None:
                survivor.cache_key = cache_key
                survivor.prompt_clean = canonical or prompt.lower().strip()
                survivor.duration = round(float(duration), 1)
                survivor.audio_path = final_path
                survivor.hit_count = int(survivor.hit_count or 0) + 1
                survivor.last_hit_at = utc_now()
            else:
                session.add(
                    SFXCacheItem(
                        cache_key=cache_key,
                        prompt_clean=canonical or prompt.lower().strip(),
                        duration=round(float(duration), 1),
                        audio_path=final_path,
                        hit_count=1,
                    )
                )

            await cls._cleanup_sfx_files(
                stale_paths,
                keep_path=local_cached_path,
                cache_prefix=cache_prefix,
                session=session,
            )
            await session.commit()
        except Exception as e:
            await session.rollback()
            logger.warning(f"Could not persist SFX cache entry: {e}")

        return final_path, False
