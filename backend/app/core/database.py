import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import event, inspect, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import declarative_base

from app.core.config import mask_database_url, normalize_database_url, settings

logger = logging.getLogger("Database")


def utc_now() -> datetime:
    """Returns naive UTC datetime compatible with both SQLite and PostgreSQL asyncpg."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _attach_sqlite_pragmas(target_engine: AsyncEngine) -> None:
    @event.listens_for(target_engine.sync_engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=60000")
        cursor.close()


def build_engine(raw_url: str) -> AsyncEngine:
    """Builds an AsyncEngine for either local SQLite or Supabase PostgreSQL."""
    normalized_url, connect_args = normalize_database_url(raw_url)
    if normalized_url.startswith("sqlite"):
        new_engine = create_async_engine(
            normalized_url,
            echo=False,
            connect_args=connect_args,
        )
        _attach_sqlite_pragmas(new_engine)
        return new_engine

    return create_async_engine(
        normalized_url,
        echo=False,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        connect_args=connect_args,
    )


engine: AsyncEngine = build_engine(settings.get_active_database_url())

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)

Base = declarative_base()


async def get_db():
    """Dependency for API endpoints to provide an async DB session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


def _get_existing_columns(sync_conn) -> dict[str, set[str]]:
    inspector = inspect(sync_conn)
    tables = set(inspector.get_table_names())
    cols_by_table: dict[str, set[str]] = {}
    for table in ("episodes", "hf_token_states", "global_characters", "characters", "scenes", "provider_modules"):
        if table in tables:
            cols_by_table[table] = {c["name"] for c in inspector.get_columns(table)}
    return cols_by_table


async def init_db(target_engine: Optional[AsyncEngine] = None):
    """Initializes database tables and applies dialect-safe additive column migrations."""
    # Ensure all models (including AppSetting) are registered on Base.metadata
    import app.models  # noqa: F401

    active_engine = target_engine or engine
    try:
        async with active_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

            cols_by_table = await conn.run_sync(_get_existing_columns)
            dialect_name = conn.dialect.name
            datetime_type = "TIMESTAMP" if dialect_name == "postgresql" else "DATETIME"

            migrations = [
                ("episodes", "master_video_url", "ALTER TABLE episodes ADD COLUMN master_video_url VARCHAR(512);"),
                ("episodes", "narrator_voice", "ALTER TABLE episodes ADD COLUMN narrator_voice VARCHAR(128) DEFAULT 'Man Voice';"),
                ("episodes", "narrator_voice_id", "ALTER TABLE episodes ADD COLUMN narrator_voice_id VARCHAR(128) DEFAULT '';"),
                ("hf_token_states", "pool_order", "ALTER TABLE hf_token_states ADD COLUMN pool_order INTEGER DEFAULT 0;"),
                ("hf_token_states", "exhausted_image_until", f"ALTER TABLE hf_token_states ADD COLUMN exhausted_image_until {datetime_type};"),
                ("hf_token_states", "exhausted_tts_until", f"ALTER TABLE hf_token_states ADD COLUMN exhausted_tts_until {datetime_type};"),
                ("hf_token_states", "exhausted_sfx_until", f"ALTER TABLE hf_token_states ADD COLUMN exhausted_sfx_until {datetime_type};"),
                ("characters", "gender", "ALTER TABLE characters ADD COLUMN gender VARCHAR(128) DEFAULT '';"),
                ("characters", "voice_id", "ALTER TABLE characters ADD COLUMN voice_id VARCHAR(128) DEFAULT '';"),
                ("characters", "global_character_id", "ALTER TABLE characters ADD COLUMN global_character_id VARCHAR(36);"),
                ("scenes", "ai_history", "ALTER TABLE scenes ADD COLUMN ai_history JSON;"),
                ("scenes", "raw_image_url", "ALTER TABLE scenes ADD COLUMN raw_image_url VARCHAR(512);"),
                ("scenes", "previous_raw_image_url", "ALTER TABLE scenes ADD COLUMN previous_raw_image_url VARCHAR(512);"),
                ("scenes", "previous_image_url", "ALTER TABLE scenes ADD COLUMN previous_image_url VARCHAR(512);"),
                ("scenes", "audio_turn_timings", "ALTER TABLE scenes ADD COLUMN audio_turn_timings JSON;"),
                ("scenes", "previous_audio_url", "ALTER TABLE scenes ADD COLUMN previous_audio_url VARCHAR(512);"),
                ("scenes", "previous_audio_duration", "ALTER TABLE scenes ADD COLUMN previous_audio_duration FLOAT;"),
                ("scenes", "previous_audio_turn_timings", "ALTER TABLE scenes ADD COLUMN previous_audio_turn_timings JSON;"),
                ("scenes", "sfx_timing", "ALTER TABLE scenes ADD COLUMN sfx_timing JSON;"),
                ("provider_modules", "parameters", "ALTER TABLE provider_modules ADD COLUMN parameters JSON;"),
            ]

            for table_name, column_name, sql in migrations:
                existing_cols = cols_by_table.get(table_name)
                if existing_cols is None or column_name in existing_cols:
                    continue
                await conn.execute(text(sql))
    except Exception as e:
        if target_engine is None:
            rt_path = settings.get_runtime_settings_path()
            rt_note = (
                f" (overridden by {rt_path})"
                if rt_path.exists() and settings._read_runtime_overrides()
                else ""
            )
            logger.error(
                f"Database initialization failed for {mask_database_url(settings.get_active_database_url())}{rt_note}: {e}"
            )
        raise


async def test_database_connection(raw_url: str) -> dict:
    """Tests connectivity and basic SQL execution on a local SQLite or Postgres URL."""
    temp_engine = build_engine(raw_url)
    try:
        async with temp_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            dialect_name = conn.dialect.name
        return {
            "ok": True,
            "dialect": dialect_name,
            "masked_url": mask_database_url(raw_url),
        }
    finally:
        await temp_engine.dispose()


async def load_persisted_app_settings(session: AsyncSession) -> None:
    """Restores UI-persisted storage settings (such as catbox_userhash) from DB."""
    from app.models.app_setting import AppSetting

    try:
        result = await session.execute(select(AppSetting))
        rows = {row.key: (row.value or "") for row in result.scalars().all()}
        if rows.get("catbox_userhash") and not settings.CATBOX_USERHASH:
            settings.CATBOX_USERHASH = rows["catbox_userhash"].strip()
        if rows.get("media_storage_mode") in {"local", "local_catbox", "catbox"}:
            # Respect DB-saved media mode if no local runtime_settings.json override exists
            import os
            from app.core.config import is_truthy_env

            override = settings._read_runtime_overrides()
            if "media_storage_mode" not in override:
                resolved_mode = rows["media_storage_mode"]
                if is_truthy_env(os.environ.get("RENDER")) and resolved_mode == "local_catbox":
                    resolved_mode = "catbox"
                settings.MEDIA_STORAGE_MODE = resolved_mode
    except Exception as e:
        logger.warning(f"Could not load persisted app settings: {e}")


async def save_persisted_app_settings(
    session: AsyncSession,
    *,
    media_storage_mode: Optional[str] = None,
    catbox_userhash: Optional[str] = None,
) -> None:
    """Persists storage settings inside the active DB so UI changes survive container restarts."""
    from app.models.app_setting import AppSetting

    updates: dict[str, str] = {}
    if media_storage_mode is not None:
        updates["media_storage_mode"] = media_storage_mode
    if catbox_userhash is not None:
        updates["catbox_userhash"] = catbox_userhash

    for key, val in updates.items():
        existing = await session.get(AppSetting, key)
        if existing:
            existing.value = val
            existing.updated_at = utc_now()
        else:
            session.add(AppSetting(key=key, value=val))
    if updates:
        await session.commit()


async def reconfigure_database(raw_url: str) -> str:
    """
    Validates, tests, and hot-swaps the global AsyncEngine and AsyncSessionLocal
    to the target SQLite or Supabase PostgreSQL database URL.
    """
    global engine

    new_engine = build_engine(raw_url)
    try:
        async with new_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            dialect_name = conn.dialect.name
    except Exception:
        await new_engine.dispose()
        raise

    old_engine = engine
    engine = new_engine
    AsyncSessionLocal.configure(bind=new_engine)
    if old_engine is not None:
        await old_engine.dispose()

    await init_db(new_engine)

    # Re-sync tokens, built-in provider modules, and DB-stored app settings on the new engine
    from app.core.token_manager import HFTokenManager
    from app.providers.registry import ProviderRegistry

    async with AsyncSessionLocal() as session:
        await HFTokenManager.sync_tokens_with_db(session)
        await ProviderRegistry.seed_builtin_modules(session)
        await load_persisted_app_settings(session)

    logger.info(f"Switched active database ({dialect_name}): {mask_database_url(raw_url)}")
    return dialect_name
