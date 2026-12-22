import logging
import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.character import Character
from app.models.episode import Episode
from app.models.global_character import GlobalCharacter
from app.models.media_mirror import MediaMirror
from app.models.scene import Scene
from app.models.sfx_cache import SFXCacheItem
from app.services.media_storage import MediaStorageService
from app.services.sfx_cache import SFXCacheService

logger = logging.getLogger("StorageCleanupService")


def _extract_names(
    values: Iterable[Any],
    remote_urls_out: Optional[Set[str]] = None,
) -> Set[str]:
    names: Set[str] = set()
    for val in values:
        text = str(val or "").strip()
        if not text:
            continue
        if MediaStorageService.is_remote_url(text):
            if remote_urls_out is not None:
                remote_urls_out.add(text)
            cache_p = MediaStorageService.cache_path_for_url(text)
            names.add(cache_p.name)
            cb_name = MediaStorageService.extract_catbox_filename(text)
            if cb_name:
                names.add(cb_name)
            mirrored = MediaStorageService.get_mirrored_local_path(text)
            if mirrored:
                names.add(Path(mirrored).name)
        else:
            names.add(Path(text).name)
    return names


def _collect_local_sqlite_asset_names() -> Set[str]:
    db_file = settings.STORAGE_DIR / "realistan.db"
    if not db_file.exists():
        return set()
    names: Set[str] = set()
    try:
        con = sqlite3.connect(str(db_file))
        queries = [
            "SELECT reference_image_url, voice_sample_audio_url FROM characters",
            "SELECT audio_path FROM sfx_cache",
        ]
        gc_cols = {r[1] for r in con.execute("PRAGMA table_info(global_characters)").fetchall()}
        if "reference_image_url" in gc_cols:
            queries.append("SELECT reference_image_url FROM global_characters")
        sc_cols = {r[1] for r in con.execute("PRAGMA table_info(scenes)").fetchall()}
        wanted_sc = [
            c
            for c in (
                "raw_image_url",
                "image_url",
                "previous_raw_image_url",
                "previous_image_url",
                "audio_url",
                "previous_audio_url",
                "sfx_audio_url",
                "clip_url",
            )
            if c in sc_cols
        ]
        if wanted_sc:
            queries.append(f"SELECT {', '.join(wanted_sc)} FROM scenes")
        ep_cols = {r[1] for r in con.execute("PRAGMA table_info(episodes)").fetchall()}
        wanted_ep = [c for c in ("cover_image_url", "master_video_url") if c in ep_cols]
        if wanted_ep:
            queries.append(f"SELECT {', '.join(wanted_ep)} FROM episodes")

        for q in queries:
            try:
                for row in con.execute(q).fetchall():
                    names.update(_extract_names(row))
            except Exception:
                pass
        con.close()
    except Exception as e:
        logger.warning(f"Could not inspect local SQLite references: {e}")
    return names


class StorageCleanupService:
    @classmethod
    async def deduplicate_sfx_cache(cls, session: AsyncSession) -> Dict[str, Any]:
        """
        Ensures only 1 latest SFXCacheItem row & local file exists per canonical sound kind,
        repointing any Scene rows referencing older duplicate files and deleting extra files.
        """
        items = (await session.execute(select(SFXCacheItem))).scalars().all()
        scenes = (await session.execute(select(Scene))).scalars().all()

        by_canonical: Dict[str, list[SFXCacheItem]] = {}
        for item in items:
            key = SFXCacheService.compute_cache_key(item.prompt_clean or "")
            by_canonical.setdefault(key, []).append(item)

        removed_rows = 0
        removed_files = 0
        freed_bytes = 0
        stale_paths: list[str] = []

        for canonical_key, group in by_canonical.items():
            group.sort(key=lambda it: (it.last_hit_at or it.created_at), reverse=True)
            # Prefer a row whose audio actually exists
            survivor = next(
                (it for it in group if it.audio_path and MediaStorageService.asset_exists(it.audio_path)),
                group[0],
            )
            canonical_clean = SFXCacheService.canonicalize_sfx_prompt(survivor.prompt_clean or "")
            survivor.cache_key = canonical_key
            survivor.prompt_clean = canonical_clean or survivor.prompt_clean

            evicted_names: Set[str] = set()
            # Migrate survivor's local file to canonical prefix if needed
            if survivor.audio_path and not MediaStorageService.is_remote_url(survivor.audio_path):
                surv_p = Path(survivor.audio_path)
                prefix = f"sfx_{canonical_key[:12]}"
                if surv_p.exists() and not surv_p.name.startswith(prefix):
                    evicted_names.add(surv_p.name)
                    survivor.audio_path = SFXCacheService._ensure_local_copy_in_sfx_cache(
                        str(surv_p),
                        canonical_key,
                    )

            keep_path = survivor.audio_path
            keep_name = Path(keep_path).name if keep_path else ""

            for item in group:
                if item.id == survivor.id:
                    continue
                if item.audio_path and Path(item.audio_path).name != keep_name:
                    stale_paths.append(item.audio_path)
                    evicted_names.add(Path(item.audio_path).name)
                await session.delete(item)
                removed_rows += 1

            if evicted_names and keep_path:
                for sc in scenes:
                    if sc.sfx_audio_url and Path(sc.sfx_audio_url).name in evicted_names:
                        sc.sfx_audio_url = keep_path

        for path_str in stale_paths:
            p = Path(path_str)
            if p.exists() and p.is_file():
                try:
                    freed_bytes += p.stat().st_size
                except OSError:
                    pass
                removed_files += 1
        if stale_paths:
            await MediaStorageService.delete_assets(stale_paths)
        await session.commit()

        return {
            "deduplicated_rows": removed_rows,
            "removed_duplicate_files": removed_files,
            "freed_bytes": freed_bytes,
        }

    @classmethod
    def purge_temp_and_test_artifacts(cls, *, keep_url_cache: bool = False) -> Dict[str, Any]:
        """Removes transient FFmpeg temp files and leftover test DB artifacts."""
        removed_files = 0
        freed_bytes = 0

        if settings.TEMP_DIR.exists():
            url_cache_dir = MediaStorageService.get_url_cache_dir().resolve()
            for item in settings.TEMP_DIR.rglob("*"):
                if not item.is_file():
                    continue
                if keep_url_cache and url_cache_dir in item.resolve().parents:
                    continue
                try:
                    sz = item.stat().st_size
                    item.unlink(missing_ok=True)
                    removed_files += 1
                    freed_bytes += sz
                except OSError as e:
                    logger.debug(f"Could not delete temp file {item}: {e}")

        for pattern in ("test_realistan.db*", "test_runtime_settings.json"):
            for candidate in settings.STORAGE_DIR.glob(pattern):
                if candidate.is_file():
                    try:
                        sz = candidate.stat().st_size
                        candidate.unlink(missing_ok=True)
                        removed_files += 1
                        freed_bytes += sz
                    except OSError:
                        pass

        return {
            "removed_temp_files": removed_files,
            "freed_bytes": freed_bytes,
        }

    @classmethod
    async def _collect_active_references(
        cls,
        session: AsyncSession,
    ) -> Tuple[Set[str], Set[str], Set[str], list[MediaMirror], Dict[str, str]]:
        """Collects all active media filenames, remote URLs, exact values, and mirror links across every DB table."""
        referenced_names: Set[str] = set()
        referenced_remotes: Set[str] = set()
        referenced_exact: Set[str] = set()

        def _record(values: Iterable[Any]) -> None:
            cleaned: list[str] = []
            for raw in values:
                text = str(raw or "").strip()
                if not text:
                    continue
                referenced_exact.add(text)
                if not MediaStorageService.is_remote_url(text):
                    referenced_exact.add(str(Path(text)))
                cleaned.append(text)
            referenced_names.update(_extract_names(cleaned, referenced_remotes))

        eps = (await session.execute(select(Episode))).scalars().all()
        global_chars = (await session.execute(select(GlobalCharacter))).scalars().all()
        chars = (await session.execute(select(Character))).scalars().all()
        scenes = (await session.execute(select(Scene))).scalars().all()
        sfxs = (await session.execute(select(SFXCacheItem))).scalars().all()
        mirrors = (await session.execute(select(MediaMirror))).scalars().all()
        mirror_by_url = {m.remote_url: m.local_path for m in mirrors if m.remote_url and m.local_path}

        for ep in eps:
            _record([ep.cover_image_url, ep.master_video_url])
        for gc in global_chars:
            _record([gc.reference_image_url])
        for ch in chars:
            _record([ch.reference_image_url, ch.voice_sample_audio_url])
        for sc in scenes:
            _record(
                [
                    sc.raw_image_url,
                    sc.image_url,
                    getattr(sc, "previous_raw_image_url", None),
                    getattr(sc, "previous_image_url", None),
                    sc.audio_url,
                    getattr(sc, "previous_audio_url", None),
                    sc.sfx_audio_url,
                    sc.clip_url,
                ]
            )
        for sx in sfxs:
            _record([sx.audio_path])
            if sx.cache_key:
                for local_cand in settings.SFX_CACHE_DIR.glob(f"sfx_{sx.cache_key[:12]}*"):
                    if local_cand.is_file():
                        referenced_names.add(local_cand.name)
                        referenced_exact.add(str(local_cand))
                        break

        for r_url in referenced_remotes:
            lp = mirror_by_url.get(r_url)
            if lp:
                referenced_names.add(Path(lp).name)
                referenced_exact.add(str(Path(lp)))

        return referenced_names, referenced_remotes, referenced_exact, mirrors, mirror_by_url

    @classmethod
    async def filter_unreferenced_assets(
        cls,
        session: AsyncSession,
        candidate_urls: Iterable[Optional[str]],
    ) -> List[str]:
        """
        Filters candidate URLs/paths down to assets that are no longer referenced by ANY
        remaining Episode, GlobalCharacter, Character, Scene, or SFXCacheItem in the database.
        Prevents shared portraits from being deleted when one episode or character is removed.
        """
        items = [str(c or "").strip() for c in candidate_urls if str(c or "").strip()]
        if not items:
            return []

        referenced_names, referenced_remotes, referenced_exact, _, _ = await cls._collect_active_references(session)
        deletable: List[str] = []
        seen: Set[str] = set()

        for val in items:
            if val in seen:
                continue
            seen.add(val)

            if val in referenced_exact:
                continue
            if MediaStorageService.is_remote_url(val):
                if val in referenced_remotes:
                    continue
                mirrored = MediaStorageService.get_mirrored_local_path(val)
                if mirrored and (str(Path(mirrored)) in referenced_exact or Path(mirrored).name in referenced_names):
                    continue
            else:
                if str(Path(val)) in referenced_exact or Path(val).name in referenced_names:
                    continue

            deletable.append(val)
        return deletable

    @classmethod
    async def purge_unreferenced_storage(
        cls,
        session: AsyncSession,
        *,
        include_local_sqlite_refs: bool = True,
        clear_temp: bool = True,
    ) -> Dict[str, Any]:
        """
        Purges unreferenced dev/orphan files from MEDIA_DIR and SFX_CACHE_DIR while retaining:
        - Every active & 1-backup (`previous_*`) image and speech asset referenced by DB scenes
        - All active episode covers/masters, global cast portraits, & episode character portraits
        - 1 canonical latest SFX file per cached sound kind
        """
        dedup_stats = await cls.deduplicate_sfx_cache(session)
        referenced_names, referenced_remotes, _, mirrors, _ = await cls._collect_active_references(session)

        for m in mirrors:
            if m.remote_url not in referenced_remotes:
                await session.delete(m)
        MediaStorageService.prune_mirror_index(referenced_remotes)

        bind = getattr(session, "bind", None)
        dialect_name = getattr(getattr(bind, "dialect", None), "name", "sqlite")
        if include_local_sqlite_refs and dialect_name != "sqlite":
            referenced_names.update(_collect_local_sqlite_asset_names())

        removed_media = 0
        removed_sfx = 0
        freed_bytes = int(dedup_stats.get("freed_bytes", 0))

        if settings.MEDIA_DIR.exists():
            for f in settings.MEDIA_DIR.iterdir():
                if f.is_file() and f.name not in referenced_names:
                    try:
                        sz = f.stat().st_size
                        f.unlink(missing_ok=True)
                        removed_media += 1
                        freed_bytes += sz
                    except OSError as e:
                        logger.warning(f"Failed removing unreferenced media {f}: {e}")

        if settings.SFX_CACHE_DIR.exists():
            for f in settings.SFX_CACHE_DIR.iterdir():
                if f.is_file() and f.name not in referenced_names:
                    try:
                        sz = f.stat().st_size
                        f.unlink(missing_ok=True)
                        removed_sfx += 1
                        freed_bytes += sz
                    except OSError as e:
                        logger.warning(f"Failed removing unreferenced SFX {f}: {e}")

        await session.commit()

        temp_stats = (
            cls.purge_temp_and_test_artifacts(keep_url_cache=False)
            if clear_temp
            else {"removed_temp_files": 0, "freed_bytes": 0}
        )
        freed_bytes += int(temp_stats.get("freed_bytes", 0))

        return {
            "ok": True,
            "removed_media_files": removed_media,
            "removed_sfx_files": removed_sfx + int(dedup_stats.get("removed_duplicate_files", 0)),
            "removed_temp_files": int(temp_stats.get("removed_temp_files", 0)),
            "deduplicated_sfx_rows": int(dedup_stats.get("deduplicated_rows", 0)),
            "retained_referenced_files": len(referenced_names),
            "freed_mb": round(freed_bytes / (1024 * 1024), 2),
        }

    @classmethod
    async def sync_local_media_to_catbox(
        cls,
        session: AsyncSession,
        *,
        userhash: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Replicates all active & 1+1 backup local media assets (episodes, characters,
        scenes, and cached SFX) onto Catbox.moe while retaining the local files on disk,
        recording MediaMirror links, and updating DB URLs to `https://files.catbox.moe/...`
        so the Render cloud app stays 100% in sync.
        """
        resolved_hash = MediaStorageService.require_catbox_userhash(userhash)
        await cls.deduplicate_sfx_cache(session)

        eps = (await session.execute(select(Episode))).scalars().all()
        global_chars = (await session.execute(select(GlobalCharacter))).scalars().all()
        chars = (await session.execute(select(Character))).scalars().all()
        scenes = (await session.execute(select(Scene))).scalars().all()
        sfxs = (await session.execute(select(SFXCacheItem))).scalars().all()
        mirrors = (await session.execute(select(MediaMirror))).scalars().all()

        path_to_remote: Dict[str, str] = {}
        # Pre-seed from existing MediaMirror DB rows and local mirror JSON index so already-uploaded
        # Catbox mirrors commit cleanly even across interrupted runs or Catbox content-hash dedup.
        for m in mirrors:
            if m.remote_url and m.local_path and os.path.exists(m.local_path):
                MediaStorageService.record_mirror_mapping(m.remote_url, m.local_path)
                path_to_remote[str(Path(m.local_path))] = m.remote_url
        for rem_url, loc_p in MediaStorageService._load_mirror_index().items():
            if rem_url and loc_p and os.path.exists(loc_p):
                norm_k = str(Path(loc_p))
                if norm_k not in path_to_remote:
                    path_to_remote[norm_k] = rem_url
                    await MediaStorageService._record_mirror_db_entry(rem_url, loc_p, session=session)

        seen_mirror_urls: Set[str] = {m.remote_url for m in mirrors if m.remote_url}
        seen_mirror_urls.update(path_to_remote.values())
        stats: Dict[str, int] = {
            "uploaded_files": 0,
            "updated_references": 0,
            "already_remote": 0,
            "skipped_missing": 0,
        }

        async def _sync_field(obj: Any, attr: str) -> None:
            raw_val = (getattr(obj, attr, None) or "").strip()
            if not raw_val:
                return
            if MediaStorageService.is_remote_url(raw_val):
                stats["already_remote"] += 1
                return

            norm_key = str(Path(raw_val))
            if norm_key in path_to_remote:
                setattr(obj, attr, path_to_remote[norm_key])
                stats["updated_references"] += 1
                return

            if not os.path.exists(raw_val) or not os.path.isfile(raw_val):
                stats["skipped_missing"] += 1
                return

            remote_url = await MediaStorageService.upload_to_catbox(
                raw_val,
                userhash=resolved_hash,
            )
            try:
                dup_cache = MediaStorageService.cache_path_for_url(remote_url, suffix=Path(raw_val).suffix)
                if dup_cache.exists():
                    dup_cache.unlink(missing_ok=True)
            except Exception:
                pass
            path_to_remote[norm_key] = remote_url
            MediaStorageService.record_mirror_mapping(remote_url, raw_val)
            if remote_url not in seen_mirror_urls:
                await MediaStorageService._record_mirror_db_entry(remote_url, raw_val, session=session)
                seen_mirror_urls.add(remote_url)
            setattr(obj, attr, remote_url)
            stats["uploaded_files"] += 1
            stats["updated_references"] += 1

        for ep in eps:
            await _sync_field(ep, "cover_image_url")
            await _sync_field(ep, "master_video_url")

        for gc in global_chars:
            await _sync_field(gc, "reference_image_url")

        for ch in chars:
            await _sync_field(ch, "reference_image_url")
            await _sync_field(ch, "voice_sample_audio_url")

        for sc in scenes:
            for col in (
                "raw_image_url",
                "image_url",
                "previous_raw_image_url",
                "previous_image_url",
                "audio_url",
                "previous_audio_url",
                "sfx_audio_url",
                "clip_url",
            ):
                await _sync_field(sc, col)

        for sx in sfxs:
            await _sync_field(sx, "audio_path")

        await session.commit()
        return {"ok": True, **stats}
