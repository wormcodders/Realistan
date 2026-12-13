import hmac
import os
from typing import Optional

from fastapi import APIRouter, Header, HTTPException

from app.core import database
from app.core.config import (
    is_truthy_env,
    mask_database_url,
    mask_secret,
    normalize_database_url,
    settings,
)
from app.schemas.all_schemas import (
    CatboxTestRequest,
    DatabaseMigrateRequest,
    DatabaseTestRequest,
    StorageSettingsStatusResponse,
    StorageSettingsUpdateRequest,
)
from app.services.db_migration import migrate_database
from app.services.media_storage import MediaStorageConfigurationError, MediaStorageService

router = APIRouter(prefix="/settings", tags=["Settings"])


def _require_admin_if_configured(
    header_key: Optional[str] = None,
    body_key: Optional[str] = None,
) -> None:
    if not settings.ALLOW_RUNTIME_SETTINGS_UPDATE:
        raise HTTPException(status_code=403, detail="Runtime settings updates are disabled.")
    expected = (settings.SETTINGS_ADMIN_KEY or "").strip()
    if not expected:
        return
    provided = (header_key or body_key or "").strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=403, detail="Valid Settings admin key is required.")


def _build_status() -> StorageSettingsStatusResponse:
    active_url = settings.get_active_database_url()
    has_hash = bool((settings.CATBOX_USERHASH or "").strip())
    media_mode = "catbox" if settings.MEDIA_STORAGE_MODE == "catbox" else "local"
    return StorageSettingsStatusResponse(
        database_mode=settings.get_effective_database_mode(),  # type: ignore[arg-type]
        configured_database_mode="supabase" if settings.DATABASE_MODE == "supabase" else "local",
        dialect=database.engine.dialect.name,
        masked_database_url=mask_database_url(active_url),
        local_database_url=settings.get_local_database_url(),
        has_supabase_url=bool((settings.SUPABASE_DB_URL or "").strip()),
        masked_supabase_url=mask_database_url(settings.SUPABASE_DB_URL),
        media_storage_mode=media_mode,  # type: ignore[arg-type]
        has_catbox_userhash=has_hash,
        masked_catbox_userhash=mask_secret(settings.CATBOX_USERHASH),
        catbox_ready=(media_mode != "catbox") or has_hash,
        on_render=is_truthy_env(os.environ.get("RENDER")),
        requires_admin_key=bool((settings.SETTINGS_ADMIN_KEY or "").strip()),
        runtime_updates_allowed=settings.ALLOW_RUNTIME_SETTINGS_UPDATE,
    )


@router.get("/storage", response_model=StorageSettingsStatusResponse)
async def get_storage_settings():
    """Returns current database mode and Catbox.moe media storage status with masked credentials."""
    return _build_status()


@router.post("/database/test")
async def test_database_settings(
    payload: DatabaseTestRequest,
    x_settings_admin_key: Optional[str] = Header(default=None, alias="X-Settings-Admin-Key"),
):
    _require_admin_if_configured(x_settings_admin_key, payload.admin_key)

    if payload.database_mode == "local":
        target_url = settings.get_local_database_url()
    else:
        target_url = (payload.supabase_db_url or settings.SUPABASE_DB_URL or "").strip()
        if not target_url or "****" in target_url:
            raise HTTPException(
                status_code=400,
                detail="Please provide a valid Supabase PostgreSQL connection string.",
            )

    try:
        return await database.test_database_connection(target_url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Database connection failed: {e}")


@router.post("/storage/test-catbox")
async def test_catbox_settings(
    payload: CatboxTestRequest,
    x_settings_admin_key: Optional[str] = Header(default=None, alias="X-Settings-Admin-Key"),
):
    _require_admin_if_configured(x_settings_admin_key, payload.admin_key)

    resolved_hash = (payload.catbox_userhash or "").strip() or (settings.CATBOX_USERHASH or "").strip()
    try:
        return await MediaStorageService.test_catbox_connection(userhash=resolved_hash)
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Catbox.moe verification failed: {e}")


@router.put("/storage", response_model=StorageSettingsStatusResponse)
async def update_storage_settings(
    payload: StorageSettingsUpdateRequest,
    x_settings_admin_key: Optional[str] = Header(default=None, alias="X-Settings-Admin-Key"),
):
    _require_admin_if_configured(x_settings_admin_key, payload.admin_key)

    target_db_mode = payload.database_mode or ("supabase" if settings.DATABASE_MODE == "supabase" else "local")
    target_supa_url = (settings.SUPABASE_DB_URL or "").strip()
    if payload.supabase_db_url is not None and payload.supabase_db_url.strip():
        candidate_url = payload.supabase_db_url.strip()
        if "****" not in candidate_url:
            target_supa_url = candidate_url

    target_media_mode = payload.media_storage_mode or (
        "catbox" if settings.MEDIA_STORAGE_MODE == "catbox" else "local"
    )
    target_userhash = (settings.CATBOX_USERHASH or "").strip()
    if payload.clear_catbox_userhash:
        target_userhash = ""
    elif payload.catbox_userhash is not None and payload.catbox_userhash.strip():
        target_userhash = payload.catbox_userhash.strip()

    if target_media_mode == "catbox" and not target_userhash:
        raise HTTPException(
            status_code=400,
            detail="CATBOX_USERHASH is mandatory when Catbox.moe media storage is enabled.",
        )

    if target_db_mode == "supabase":
        if not target_supa_url:
            raise HTTPException(
                status_code=400,
                detail="Supabase PostgreSQL URL is required when switching database_mode to 'supabase'.",
            )
        target_engine_url = target_supa_url
    else:
        target_engine_url = settings.get_local_database_url()

    # Hot-swap database engine if target differs from active engine URL
    try:
        cur_norm, _ = normalize_database_url(settings.get_active_database_url())
        next_norm, _ = normalize_database_url(target_engine_url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if next_norm != cur_norm or database.engine.dialect.name != ("postgresql" if target_db_mode == "supabase" else "sqlite"):
        try:
            await database.reconfigure_database(target_engine_url)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Failed switching database: {e}")

    settings.DATABASE_MODE = target_db_mode
    settings.SUPABASE_DB_URL = target_supa_url
    settings.MEDIA_STORAGE_MODE = target_media_mode
    settings.CATBOX_USERHASH = target_userhash

    settings.save_runtime_overrides(
        database_mode=target_db_mode,
        supabase_db_url=target_supa_url,
        media_storage_mode=target_media_mode,
        catbox_userhash=target_userhash if (target_userhash or payload.clear_catbox_userhash) else None,
    )

    async with database.AsyncSessionLocal() as session:
        await database.save_persisted_app_settings(
            session,
            media_storage_mode=target_media_mode,
            catbox_userhash=target_userhash if (target_userhash or payload.clear_catbox_userhash) else None,
        )

    return _build_status()


@router.post("/database/migrate")
async def migrate_database_endpoint(
    payload: DatabaseMigrateRequest,
    x_settings_admin_key: Optional[str] = Header(default=None, alias="X-Settings-Admin-Key"),
):
    _require_admin_if_configured(x_settings_admin_key, payload.admin_key)

    source_url = (payload.source_url or settings.get_local_database_url()).strip()
    target_url = (payload.target_url or settings.SUPABASE_DB_URL or "").strip()
    if not target_url or "****" in target_url:
        raise HTTPException(
            status_code=400,
            detail="Please provide a valid target Supabase PostgreSQL URL before migrating.",
        )

    resolved_hash = (payload.catbox_userhash or "").strip() or (settings.CATBOX_USERHASH or "").strip()
    if payload.upload_media_to_catbox and not resolved_hash:
        raise HTTPException(
            status_code=400,
            detail="CATBOX_USERHASH is mandatory to upload local media files to Catbox.moe during migration.",
        )

    try:
        result = await migrate_database(
            source_url=source_url,
            target_url=target_url,
            upload_media_to_catbox=payload.upload_media_to_catbox,
            catbox_userhash=resolved_hash if payload.upload_media_to_catbox else None,
        )
    except MediaStorageConfigurationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Migration failed: {e}")

    if payload.switch_to_target:
        try:
            await database.reconfigure_database(target_url)
            settings.DATABASE_MODE = "supabase"
            settings.SUPABASE_DB_URL = target_url
            if payload.upload_media_to_catbox:
                settings.MEDIA_STORAGE_MODE = "catbox"
                settings.CATBOX_USERHASH = resolved_hash
            settings.save_runtime_overrides(
                database_mode="supabase",
                supabase_db_url=target_url,
                media_storage_mode=settings.MEDIA_STORAGE_MODE,
                catbox_userhash=settings.CATBOX_USERHASH or None,
            )
            async with database.AsyncSessionLocal() as session:
                await database.save_persisted_app_settings(
                    session,
                    media_storage_mode=settings.MEDIA_STORAGE_MODE,
                    catbox_userhash=settings.CATBOX_USERHASH or None,
                )
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"Migration succeeded, but switching active connection failed: {e}",
            )

    result["active_status"] = _build_status().model_dump()
    return result
