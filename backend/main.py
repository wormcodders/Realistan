import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core import database
from app.core.auth import is_protected_path, is_request_authenticated
from app.core.config import ROOT_DIR, is_truthy_env, settings
from app.core.token_manager import HFTokenManager
from app.providers.registry import ProviderRegistry
from app.services.media_storage import MediaStorageService
from app.services.storage_cleanup import StorageCleanupService
from app.services.video_engine import VideoEngine
from app.api.auth import router as auth_router
from app.api.episodes import router as episodes_router
from app.api.global_cast import router as global_cast_router
from app.api.characters import router as characters_router
from app.api.scenes import router as scenes_router
from app.api.tokens import router as tokens_router
from app.api.modules import router as modules_router
from app.api.settings import router as settings_router

FRONTEND_DIST_DIR = ROOT_DIR / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize database tables and columns on startup
    await database.init_db()
    StorageCleanupService.purge_temp_and_test_artifacts(keep_url_cache=True)
    # Pre-sync tokens, built-in provider modules, and DB-stored app settings on startup
    async with database.AsyncSessionLocal() as session:
        await HFTokenManager.sync_tokens_with_db(session)
        await ProviderRegistry.seed_builtin_modules(session)
        await database.load_persisted_app_settings(session)
        await MediaStorageService.warm_mirror_index_from_db(session)
    await asyncio.to_thread(VideoEngine.get_video_accel_info)
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    version="1.0.0",
    lifespan=lifespan
)


@app.middleware("http")
async def admin_auth_middleware(request: Request, call_next):
    path = request.url.path
    if request.method != "OPTIONS" and is_protected_path(path):
        if settings.is_auth_required() and not settings.is_password_configured():
            return JSONResponse(
                status_code=503,
                content={"detail": "Server access locked: ADMIN_PASSWORD environment variable is not configured."},
            )
        if not is_request_authenticated(request):
            return JSONResponse(
                status_code=401,
                content={"detail": "Admin password login required."},
            )
    response = await call_next(request)
    if is_protected_path(path):
        response.headers.setdefault("Cache-Control", "private, no-store")
    return response


# Enable CORS outermost so even 401/503 auth responses include CORS headers
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_cors_origins_list(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount local media directory for streaming images, audio, video in browser
app.mount("/media", StaticFiles(directory=str(settings.MEDIA_DIR)), name="media")
app.mount("/sfx_cache", StaticFiles(directory=str(settings.SFX_CACHE_DIR)), name="sfx_cache")

# Include API Routers
app.include_router(auth_router, prefix=settings.API_V1_STR)
app.include_router(episodes_router, prefix=settings.API_V1_STR)
app.include_router(global_cast_router, prefix=settings.API_V1_STR)
app.include_router(characters_router, prefix=settings.API_V1_STR)
app.include_router(scenes_router, prefix=settings.API_V1_STR)
app.include_router(tokens_router, prefix=settings.API_V1_STR)
app.include_router(modules_router, prefix=settings.API_V1_STR)
app.include_router(settings_router, prefix=settings.API_V1_STR)


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "project": settings.PROJECT_NAME,
        "database_mode": settings.get_effective_database_mode(),
        "dialect": database.engine.dialect.name,
        "media_storage_mode": settings.MEDIA_STORAGE_MODE,
        "catbox_ready": settings.MEDIA_STORAGE_MODE != "catbox" or bool((settings.CATBOX_USERHASH or "").strip()),
        "auth_required": settings.is_auth_required(),
        "image_provider": settings.IMAGE_PROVIDER,
        "tts_provider": settings.TTS_PROVIDER,
        "sfx_provider": settings.SFX_PROVIDER,
        "video_accel": VideoEngine.get_video_accel_info(),
    }


# Serve compiled frontend bundle in single-container production deployments (e.g. Render Docker)
if (FRONTEND_DIST_DIR / "index.html").exists():
    assets_dir = FRONTEND_DIST_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @app.get("/", include_in_schema=False)
    def serve_spa_root():
        return FileResponse(str(FRONTEND_DIST_DIR / "index.html"))

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa_fallback(full_path: str):
        if full_path.startswith(("api/", "media/", "sfx_cache/")):
            raise HTTPException(status_code=404, detail="Not found")
        dist_root = FRONTEND_DIST_DIR.resolve()
        candidate = (dist_root / full_path).resolve()
        if candidate.is_relative_to(dist_root) and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST_DIR / "index.html"))


if __name__ == "__main__":
    import uvicorn
    import sys
    import asyncio
    if sys.platform == "win32":
        try:
            import uvicorn.loops.asyncio as uvicorn_asyncio
            uvicorn_asyncio.asyncio_loop_factory = lambda use_subprocess=False: asyncio.ProactorEventLoop
        except Exception:
            pass
    port = int(os.environ.get("PORT", "8000"))
    host = "0.0.0.0" if is_truthy_env(os.environ.get("RENDER")) else "127.0.0.1"
    uvicorn.run("main:app", host=host, port=port, reload=(host == "127.0.0.1"))
