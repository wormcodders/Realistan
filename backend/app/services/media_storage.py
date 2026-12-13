import asyncio
import hashlib
import logging
import mimetypes
import os
import tempfile
import time
import uuid
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import urlsplit

import httpx

from app.core.config import settings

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
    Handles local disk and Catbox.moe cloud persistence (upload + remote delete)
    alongside transparent local URL caching for FFmpeg, Pillow, and Gradio.
    """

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
        if settings.MEDIA_STORAGE_MODE == "catbox":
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
        """Resolves local paths and URL cache hits; returns (resolved_path, remote_url, cache_path)."""
        val = (path_or_url or "").strip()
        if not val:
            return None, None, None
        if not cls.is_remote_url(val):
            return (val if os.path.exists(val) else None), None, None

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
    async def upload_to_catbox(cls, local_path: str, userhash: Optional[str] = None) -> str:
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

        # Warm local url_cache immediately so follow-up bubble/video steps avoid re-downloading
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
        remove_local_after_upload: bool = True,
    ) -> str:
        """
        Persists a newly created or uploaded local file according to MEDIA_STORAGE_MODE.
        - 'local': returns local_path unchanged.
        - 'catbox': validates mandatory CATBOX_USERHASH, uploads to Catbox, caches under TEMP_DIR/url_cache,
                    and returns the https://files.catbox.moe/... URL.
        """
        if settings.MEDIA_STORAGE_MODE != "catbox":
            return local_path

        uploaded_url = await cls.upload_to_catbox(local_path)
        if remove_local_after_upload:
            try:
                src = Path(local_path).resolve()
                storage_root = settings.STORAGE_DIR.resolve()
                if src.exists() and storage_root in src.parents:
                    src.unlink(missing_ok=True)
            except Exception as e:
                logger.debug(f"Could not remove staging local copy {local_path}: {e}")
        return uploaded_url

    @classmethod
    async def delete_assets(
        cls,
        paths_or_urls: Iterable[Optional[str]],
        userhash: Optional[str] = None,
    ) -> None:
        """Deletes local files/url_cache copies and batches remote Catbox deletions."""
        catbox_urls: List[str] = []
        seen: Set[str] = set()

        for item in paths_or_urls:
            val = (item or "").strip()
            if not val or val in seen:
                continue
            seen.add(val)

            if cls.is_remote_url(val):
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
