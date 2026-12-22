import json
import asyncio
import hashlib
import logging
import mimetypes
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import urlsplit

import httpx

from app.core.config import is_truthy_env, settings

logger = logging.getLogger("MediaStorageService")

MAX_CATBOX_BYTES = 200 * 1024 * 1024  # 200 MB limit on Catbox.moe
DEFAULT_HTTP_HEADERS: Dict[str, str] = {
    "User-Agent": "RealistanStudio/1.0",
    "Accept": "*/*",
}
RETRYABLE_STATUS_CODES: Set[int] = {429, 500, 502, 503, 504}
HTTP_MAX_ATTEMPTS = 3


class MediaStorageConfigurationError(ValueError):
    """Raised when Catbox.moe storage is active without mandatory CATBOX_USERHASH."""


class MediaStorageService:
    """
    Handles local disk, lockstep Local + Catbox.moe Mirror sync, and Catbox-only cloud
    persistence (upload + remote delete) alongside transparent local lookup for FFmpeg & Pillow.
    """

    _mirror_lock = threading.Lock()

    @classmethod
    def is_catbox_enabled(cls, mode: Optional[str] = None) -> bool:
        m = (mode if mode is not None else settings.MEDIA_STORAGE_MODE or "local").strip().lower()
        return m in {"catbox", "local_catbox"}

    @classmethod
    def prefers_local_storage(cls, mode: Optional[str] = None) -> bool:
        """
        True when running Local Only ('local') or Local + Catbox Mirror ('local_catbox').
        In both modes, files load directly from local disk for fast processing and UI playback;
        only 'catbox' (Catbox Cloud Only) loads assets exclusively from Catbox.
        """
        if is_truthy_env(os.environ.get("RENDER")):
            return False
        m = (mode if mode is not None else settings.MEDIA_STORAGE_MODE or "local").strip().lower()
        return m in {"local", "local_catbox"}

    @classmethod
    def to_public_local_url(cls, local_path: Optional[str]) -> Optional[str]:
        val = (local_path or "").strip()
        if not val or cls.is_remote_url(val):
            return None
        try:
            p = Path(val).resolve()
            if not p.exists() or not p.is_file():
                return None
            media_root = settings.MEDIA_DIR.resolve()
            if media_root in p.parents:
                rel = p.relative_to(media_root).as_posix()
                return f"/media/{rel}"
            sfx_root = settings.SFX_CACHE_DIR.resolve()
            if sfx_root in p.parents:
                rel = p.relative_to(sfx_root).as_posix()
                return f"/sfx_cache/{rel}"
        except Exception:
            pass
        return None

    @classmethod
    def get_local_mirror_url_map(cls) -> Dict[str, str]:
        """Returns {remote_catbox_url: '/media/...' | '/sfx_cache/...'} when local storage is preferred."""
        if not cls.prefers_local_storage():
            return {}
        out: Dict[str, str] = {}
        with cls._mirror_lock:
            idx = cls._load_mirror_index()
        for remote_url, local_path in idx.items():
            pub = cls.to_public_local_url(local_path)
            if pub:
                out[remote_url] = pub
        return out

    @classmethod
    async def warm_mirror_index_from_db(cls, session: Any) -> int:
        """Populates local media_mirror_cache.json from MediaMirror rows whose local file exists."""
        try:
            from sqlalchemy import select
            from app.models.media_mirror import MediaMirror

            rows = (await session.execute(select(MediaMirror))).scalars().all()
            added = 0
            with cls._mirror_lock:
                idx = cls._load_mirror_index()
                changed = False
                for row in rows:
                    if row.remote_url and row.local_path and os.path.exists(row.local_path):
                        if idx.get(row.remote_url) != row.local_path:
                            idx[row.remote_url] = row.local_path
                            changed = True
                            added += 1
                if changed:
                    cls._save_mirror_index(idx)
            return added
        except Exception as e:
            logger.debug(f"Could not warm local mirror index from DB: {e}")
            return 0

    @classmethod
    def _get_mirror_index_path(cls) -> Path:
        settings.STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        return settings.STORAGE_DIR / "media_mirror_cache.json"

    @classmethod
    def _load_mirror_index(cls) -> Dict[str, str]:
        path = cls._get_mirror_index_path()
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
        except Exception:
            return {}

    @classmethod
    def _save_mirror_index(cls, mapping: Dict[str, str]) -> None:
        path = cls._get_mirror_index_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(mapping, indent=2), encoding="utf-8")
        except Exception as e:
            logger.warning(f"Failed saving media mirror cache index: {e}")

    @classmethod
    def record_mirror_mapping(cls, remote_url: str, local_path: str) -> None:
        r_url = (remote_url or "").strip()
        l_path = (local_path or "").strip()
        if not r_url or not l_path or not cls.is_remote_url(r_url):
            return
        with cls._mirror_lock:
            idx = cls._load_mirror_index()
            idx[r_url] = l_path
            cls._save_mirror_index(idx)

    @classmethod
    def get_mirrored_local_path(cls, remote_url: Optional[str]) -> Optional[str]:
        r_url = (remote_url or "").strip()
        if not r_url or not cls.is_remote_url(r_url):
            return None
        with cls._mirror_lock:
            idx = cls._load_mirror_index()
            cand = idx.get(r_url)
        if cand and os.path.exists(cand) and os.path.isfile(cand):
            return cand
        return None

    @classmethod
    def pop_mirrored_local_paths(cls, remote_urls: Iterable[str]) -> List[str]:
        removed_paths: List[str] = []
        with cls._mirror_lock:
            idx = cls._load_mirror_index()
            changed = False
            for r_url in remote_urls:
                if r_url in idx:
                    lp = idx.pop(r_url)
                    if lp:
                        removed_paths.append(lp)
                    changed = True
            if changed:
                cls._save_mirror_index(idx)
        return removed_paths

    @classmethod
    def prune_mirror_index(cls, active_remote_urls: Set[str]) -> int:
        with cls._mirror_lock:
            idx = cls._load_mirror_index()
            pruned = {
                k: v
                for k, v in idx.items()
                if k in active_remote_urls and v and os.path.exists(v)
            }
            removed = len(idx) - len(pruned)
            if removed > 0:
                cls._save_mirror_index(pruned)
            return removed

    @classmethod
    async def _record_mirror_db_entry(cls, remote_url: str, local_path: str, session: Optional[Any] = None) -> None:
        if not remote_url or not local_path:
            return
        try:
            from app.core.database import AsyncSessionLocal, utc_now
            from app.models.media_mirror import MediaMirror

            async def _upsert(s: Any) -> None:
                await s.merge(
                    MediaMirror(
                        remote_url=remote_url,
                        local_path=local_path,
                        updated_at=utc_now(),
                    )
                )

            if session is not None:
                await _upsert(session)
            else:
                async with AsyncSessionLocal() as new_s:
                    await _upsert(new_s)
                    await new_s.commit()
        except Exception as e:
            logger.debug(f"Could not write MediaMirror DB row ({remote_url}): {e}")

    @classmethod
    async def _delete_mirror_db_entries(cls, remote_urls: List[str]) -> List[str]:
        if not remote_urls:
            return []
        found_local_paths: List[str] = []
        try:
            from sqlalchemy import select
            from app.core.database import AsyncSessionLocal
            from app.models.media_mirror import MediaMirror

            async with AsyncSessionLocal() as s:
                rows = (
                    await s.execute(select(MediaMirror).where(MediaMirror.remote_url.in_(remote_urls)))
                ).scalars().all()
                for row in rows:
                    if row.local_path:
                        found_local_paths.append(row.local_path)
                    await s.delete(row)
                if rows:
                    await s.commit()
        except Exception as e:
            logger.debug(f"Could not prune MediaMirror DB rows: {e}")
        return found_local_paths

    @classmethod
    def get_url_cache_dir(cls) -> Path:
        cache_dir = settings.TEMP_DIR / "url_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        return cache_dir

    @classmethod
    def is_remote_url(cls, path_or_url: Optional[str]) -> bool:
        val = (path_or_url or "").strip().lower()
        return val.startswith("http://") or val.startswith("https://")

    @classmethod
    def is_catbox_url(cls, path_or_url: Optional[str]) -> bool:
        val = (path_or_url or "").strip()
        if not cls.is_remote_url(val):
            return False
        try:
            host = (urlsplit(val).hostname or "").lower()
            return host == "catbox.moe" or host.endswith(".catbox.moe")
        except Exception:
            return False

    @classmethod
    def extract_catbox_filename(cls, url: str) -> Optional[str]:
        if not cls.is_catbox_url(url):
            return None
        path = urlsplit(url).path.strip("/")
        if not path:
            return None
        # files.catbox.moe/<filename> -> <filename>
        return path.split("/")[-1] or None

    @classmethod
    def require_catbox_userhash(cls, userhash: Optional[str] = None) -> str:
        resolved = (userhash if userhash is not None else settings.CATBOX_USERHASH or "").strip()
        if not resolved:
            raise MediaStorageConfigurationError(
                "CATBOX_USERHASH is required for Catbox.moe uploads. "
                "Please enter your Catbox userhash in Settings before uploading or generating media."
            )
        return resolved

    @classmethod
    def validate_active_storage_config(cls) -> None:
        """Fail fast before running AI generation or FFmpeg if Catbox mode lacks userhash."""
        if cls.is_catbox_enabled():
            cls.require_catbox_userhash()

    @classmethod
    def cache_path_for_url(cls, url: str, suffix: Optional[str] = None) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
        ext = suffix
        if not ext:
            url_path = Path(urlsplit(url).path)
            ext = url_path.suffix or ".bin"
        if not ext.startswith("."):
            ext = f".{ext}"
        return cls.get_url_cache_dir() / f"{digest}{ext}"

    @classmethod
    def _http_headers(cls) -> Dict[str, str]:
        """Returns explicit non-default headers so Catbox CDN does not drop python-httpx requests."""
        return dict(DEFAULT_HTTP_HEADERS)

    @classmethod
    def _http_timeout(cls, total_seconds: float = 180.0) -> httpx.Timeout:
        return httpx.Timeout(total_seconds, connect=15.0)

    @classmethod
    def _is_retryable_exc(cls, exc: Exception) -> bool:
        if isinstance(exc, httpx.RequestError):
            return True
        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code in RETRYABLE_STATUS_CODES
        return False

    @classmethod
    def _should_retry(cls, attempt: int, exc: Optional[Exception] = None, status_code: Optional[int] = None) -> bool:
        if attempt >= HTTP_MAX_ATTEMPTS:
            return False
        if status_code is not None and status_code in RETRYABLE_STATUS_CODES:
            return True
        return exc is not None and cls._is_retryable_exc(exc)

    @classmethod
    async def _run_async_with_retries(cls, op, *, label: str):
        for attempt in range(1, HTTP_MAX_ATTEMPTS + 1):
            try:
                result = await op()
                status_code = result.status_code if isinstance(result, httpx.Response) else None
                if cls._should_retry(attempt, status_code=status_code):
                    logger.warning(
                        f"{label} returned HTTP {status_code} (attempt {attempt}/{HTTP_MAX_ATTEMPTS}); retrying."
                    )
                    await asyncio.sleep(0.5 * attempt)
                    continue
                return result
            except Exception as e:
                if cls._should_retry(attempt, exc=e):
                    logger.warning(f"{label} attempt {attempt}/{HTTP_MAX_ATTEMPTS} failed: {e}; retrying.")
                    await asyncio.sleep(0.5 * attempt)
                    continue
                raise

    @classmethod
    def _run_sync_with_retries(cls, op, *, label: str):
        for attempt in range(1, HTTP_MAX_ATTEMPTS + 1):
            try:
                return op()
            except Exception as e:
                if cls._should_retry(attempt, exc=e):
                    logger.warning(f"{label} attempt {attempt}/{HTTP_MAX_ATTEMPTS} failed: {e}; retrying.")
                    time.sleep(0.5 * attempt)
                    continue
                raise

    @classmethod
    def _resolve_cached_asset(
        cls,
        path_or_url: Optional[str],
        suffix: Optional[str] = None,
    ) -> Tuple[Optional[str], Optional[str], Optional[Path]]:
        """
        Resolves assets in mode-appropriate priority:
        - 'local' / 'local_catbox': resolve directly from local storage / mirror index first.
        - 'catbox' (Catbox Cloud Only): resolve exclusively via Catbox URL cache / Catbox CDN.
        """
        val = (path_or_url or "").strip()
        if not val:
            return None, None, None
        if not cls.is_remote_url(val):
            return (val if os.path.exists(val) else None), None, None

        if cls.prefers_local_storage():
            mirrored = cls.get_mirrored_local_path(val)
            if mirrored:
                return mirrored, None, None

        cache_path = cls.cache_path_for_url(val, suffix=suffix)
        if cache_path.exists() and cache_path.stat().st_size > 0:
            return str(cache_path), None, None
        return None, val, cache_path

    @classmethod
    def asset_exists(cls, path_or_url: Optional[str]) -> bool:
        if not path_or_url:
            return False
        if cls.is_remote_url(path_or_url):
            return True
        return os.path.exists(path_or_url)

    @classmethod
    async def upload_to_catbox(
        cls,
        local_path: str,
        userhash: Optional[str] = None,
    ) -> str:
        """
        Uploads a local file to Catbox.moe using the mandatory userhash so the file
        remains owned by the user and eligible for remote deletion via `deletefiles`.
        """
        resolved_hash = cls.require_catbox_userhash(userhash)
        src = Path(local_path)
        if not src.exists() or not src.is_file():
            raise FileNotFoundError(f"Asset file not found for Catbox upload: {local_path}")

        size = src.stat().st_size
        if size <= 0:
            raise ValueError(f"Refusing to upload empty file to Catbox: {local_path}")
        if size > MAX_CATBOX_BYTES:
            raise ValueError(
                f"File exceeds Catbox.moe 200MB upload limit ({size / (1024 * 1024):.1f} MB): {src.name}"
            )

        mime_type = mimetypes.guess_type(src.name)[0] or "application/octet-stream"

        async def _post_file():
            async with httpx.AsyncClient(
                timeout=cls._http_timeout(180.0),
                follow_redirects=True,
                headers=cls._http_headers(),
            ) as client:
                with open(src, "rb") as fh:
                    return await client.post(
                        settings.CATBOX_API_URL,
                        data={"reqtype": "fileupload", "userhash": resolved_hash},
                        files={"fileToUpload": (src.name, fh, mime_type)},
                    )

        response = await cls._run_async_with_retries(_post_file, label="Catbox upload")
        if response.status_code != 200:
            raise RuntimeError(
                f"Catbox.moe upload failed (HTTP {response.status_code}): {response.text[:300]}"
            )

        uploaded_url = response.text.strip()
        if not cls.is_remote_url(uploaded_url):
            raise RuntimeError(f"Catbox.moe returned unexpected upload response: {uploaded_url[:300]}")

        # Warm local url_cache immediately so follow-up steps work seamlessly if staging file is removed
        try:
            cache_dest = cls.cache_path_for_url(uploaded_url, suffix=src.suffix)
            if not cache_dest.exists():
                import shutil
                shutil.copy2(src, cache_dest)
        except Exception as e:
            logger.warning(f"Failed to warm url_cache after Catbox upload: {e}")

        logger.info(f"Uploaded asset to Catbox.moe: {src.name} -> {uploaded_url}")
        return uploaded_url

    @classmethod
    async def delete_from_catbox(
        cls,
        urls: Iterable[Optional[str]],
        userhash: Optional[str] = None,
    ) -> List[str]:
        """Deletes owned Catbox files via reqtype=deletefiles when CATBOX_USERHASH is set."""
        filenames: List[str] = []
        seen: Set[str] = set()
        for u in urls:
            if not u:
                continue
            fname = cls.extract_catbox_filename(u)
            if fname and fname not in seen:
                seen.add(fname)
                filenames.append(fname)

        if not filenames:
            return []

        resolved_hash = (userhash if userhash is not None else settings.CATBOX_USERHASH or "").strip()
        if not resolved_hash:
            logger.warning(
                f"Skipping remote Catbox deletion for {len(filenames)} file(s): CATBOX_USERHASH is empty."
            )
            return []

        async def _post_delete():
            async with httpx.AsyncClient(
                timeout=cls._http_timeout(60.0),
                follow_redirects=True,
                headers=cls._http_headers(),
            ) as client:
                return await client.post(
                    settings.CATBOX_API_URL,
                    data={
                        "reqtype": "deletefiles",
                        "userhash": resolved_hash,
                        "files": " ".join(filenames),
                    },
                )

        try:
            response = await cls._run_async_with_retries(_post_delete, label="Catbox deletefiles")
            body = response.text.strip()
            if response.status_code != 200 or body.lower().startswith(("error", "invalid", "failed")):
                logger.warning(
                    f"Catbox deletefiles returned status={response.status_code} body={body[:300]}"
                )
                return []

            logger.info(f"Deleted {len(filenames)} file(s) from Catbox.moe: {filenames}")
            return filenames
        except Exception as e:
            logger.warning(f"Remote Catbox deletion failed for {filenames}: {e}")
            return []

    @classmethod
    async def persist_asset(
        cls,
        local_path: str,
        *,
        remove_local_after_upload: Optional[bool] = None,
    ) -> str:
        """
        Persists a newly created or uploaded local file according to MEDIA_STORAGE_MODE:
        - 'local': keeps local file and returns local_path.
        - 'local_catbox': keeps local file intact (1+1 / 1 SFX), mirrors to Catbox, records mapping, returns Catbox URL.
        - 'catbox': validates mandatory CATBOX_USERHASH, uploads to Catbox, caches under TEMP_DIR/url_cache,
                    removes local staging file when remove_local_after_upload=True, and returns Catbox URL.
        """
        mode = (settings.MEDIA_STORAGE_MODE or "local").strip().lower()
        if mode not in {"catbox", "local_catbox"}:
            return local_path

        resolved_hash = cls.require_catbox_userhash()
        should_remove = (mode == "catbox") if remove_local_after_upload is None else bool(remove_local_after_upload)
        uploaded_url = await cls.upload_to_catbox(local_path, userhash=resolved_hash)
        if should_remove:
            try:
                src = Path(local_path).resolve()
                storage_root = settings.STORAGE_DIR.resolve()
                if src.exists() and storage_root in src.parents:
                    src.unlink(missing_ok=True)
            except Exception as e:
                logger.debug(f"Could not remove staging local copy {local_path}: {e}")
        else:
            # Mirror keeps local_path directly in STORAGE_DIR, so remove any duplicate TEMP url_cache copy
            try:
                dup_cache = cls.cache_path_for_url(uploaded_url, suffix=Path(local_path).suffix)
                if dup_cache.exists():
                    dup_cache.unlink(missing_ok=True)
            except Exception:
                pass
            cls.record_mirror_mapping(uploaded_url, str(local_path))
            await cls._record_mirror_db_entry(uploaded_url, str(local_path))
        return uploaded_url

    @classmethod
    async def delete_assets(
        cls,
        paths_or_urls: Iterable[Optional[str]],
        userhash: Optional[str] = None,
    ) -> None:
        """Deletes local files, mirrored local copies, url_cache copies, and remote Catbox files."""
        catbox_urls: List[str] = []
        seen: Set[str] = set()
        remote_items: List[str] = []

        for item in paths_or_urls:
            val = (item or "").strip()
            if not val or val in seen:
                continue
            seen.add(val)

            if cls.is_remote_url(val):
                remote_items.append(val)
                # Remove any cached local files in url_cache for this URL
                try:
                    digest = hashlib.sha256(val.encode("utf-8")).hexdigest()[:24]
                    for cached in cls.get_url_cache_dir().glob(f"{digest}.*"):
                        cached.unlink(missing_ok=True)
                except Exception:
                    pass
                if cls.is_catbox_url(val):
                    catbox_urls.append(val)
            else:
                try:
                    p = Path(val)
                    if p.exists() and p.is_file():
                        p.unlink(missing_ok=True)
                except Exception as e:
                    logger.warning(f"Failed deleting local file {val}: {e}")

        if remote_items:
            mirrored_locals = cls.pop_mirrored_local_paths(remote_items)
            mirrored_locals.extend(await cls._delete_mirror_db_entries(remote_items))
            storage_root = settings.STORAGE_DIR.resolve()
            for lp in dict.fromkeys(mirrored_locals):
                try:
                    p = Path(lp).resolve()
                    if p.exists() and p.is_file() and storage_root in p.parents:
                        p.unlink(missing_ok=True)
                except Exception as e:
                    logger.warning(f"Failed deleting mirrored local file {lp}: {e}")

        if catbox_urls:
            await cls.delete_from_catbox(catbox_urls, userhash=userhash)

    @classmethod
    async def delete_asset(cls, path_or_url: Optional[str], userhash: Optional[str] = None) -> None:
        if path_or_url:
            await cls.delete_assets([path_or_url], userhash=userhash)

    @classmethod
    async def ensure_local_file(
        cls,
        path_or_url: Optional[str],
        suffix: Optional[str] = None,
    ) -> Optional[str]:
        """Resolves a local path or downloads and caches a remote URL to disk."""
        resolved, val, cache_path = cls._resolve_cached_asset(path_or_url, suffix=suffix)
        if resolved or not val or not cache_path:
            return resolved

        if cls.prefers_local_storage():
            try:
                from app.core.database import AsyncSessionLocal
                from app.models.media_mirror import MediaMirror

                async with AsyncSessionLocal() as s:
                    row = await s.get(MediaMirror, val)
                if row and row.local_path and os.path.exists(row.local_path):
                    cls.record_mirror_mapping(val, row.local_path)
                    return row.local_path
            except Exception as e:
                logger.debug(f"Could not check MediaMirror DB for {val}: {e}")

        async def _download_once() -> str:
            tmp_path = cache_path.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
            try:
                async with httpx.AsyncClient(
                    timeout=cls._http_timeout(180.0),
                    follow_redirects=True,
                    headers=cls._http_headers(),
                ) as client:
                    async with client.stream("GET", val) as resp:
                        resp.raise_for_status()
                        with open(tmp_path, "wb") as out:
                            async for chunk in resp.aiter_bytes(chunk_size=65536):
                                out.write(chunk)
                os.replace(tmp_path, cache_path)
                return str(cache_path)
            except Exception:
                if tmp_path.exists():
                    tmp_path.unlink(missing_ok=True)
                raise

        try:
            return await cls._run_async_with_retries(_download_once, label=f"Download {val}")
        except Exception as e:
            logger.error(f"Failed downloading remote asset {val}: {e}")
            raise

    @classmethod
    def ensure_local_file_sync(
        cls,
        path_or_url: Optional[str],
        suffix: Optional[str] = None,
    ) -> Optional[str]:
        """Synchronous variant for Pillow / FFmpeg / Gradio helpers."""
        resolved, val, cache_path = cls._resolve_cached_asset(path_or_url, suffix=suffix)
        if resolved or not val or not cache_path:
            return resolved

        def _download_once() -> str:
            tmp_path = cache_path.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
            try:
                with httpx.Client(
                    timeout=cls._http_timeout(180.0),
                    follow_redirects=True,
                    headers=cls._http_headers(),
                ) as client:
                    with client.stream("GET", val) as resp:
                        resp.raise_for_status()
                        with open(tmp_path, "wb") as out:
                            for chunk in resp.iter_bytes(chunk_size=65536):
                                out.write(chunk)
                os.replace(tmp_path, cache_path)
                return str(cache_path)
            except Exception:
                if tmp_path.exists():
                    tmp_path.unlink(missing_ok=True)
                raise

        try:
            return cls._run_sync_with_retries(_download_once, label=f"Sync download {val}")
        except Exception as e:
            logger.error(f"Failed downloading remote asset synchronously {val}: {e}")
            raise

    @classmethod
    async def test_catbox_connection(cls, userhash: Optional[str] = None) -> dict:
        """
        Tests both Catbox.moe `fileupload` (with mandatory userhash) and `deletefiles`
        by uploading and immediately deleting a tiny temporary probe file.
        """
        resolved_hash = cls.require_catbox_userhash(userhash)
        tmp_fd, tmp_name = tempfile.mkstemp(prefix="catbox_probe_", suffix=".txt", dir=str(settings.TEMP_DIR))
        os.close(tmp_fd)
        probe_path = Path(tmp_name)
        try:
            probe_path.write_text("realistan catbox storage check", encoding="utf-8")
            uploaded_url = await cls.upload_to_catbox(str(probe_path), userhash=resolved_hash)
            deleted = await cls.delete_from_catbox([uploaded_url], userhash=resolved_hash)
            # Clean probe cache entry
            cached = cls.cache_path_for_url(uploaded_url, suffix=".txt")
            if cached.exists():
                cached.unlink(missing_ok=True)
            return {
                "ok": bool(uploaded_url and deleted),
                "uploaded_url": uploaded_url,
                "deleted_remote": bool(deleted),
            }
        finally:
            if probe_path.exists():
                probe_path.unlink(missing_ok=True)
