import json
import logging
import os
import ssl
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("Config")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
ROOT_DIR = BASE_DIR.parent


def is_truthy_env(value: Optional[str]) -> bool:
    if value is None:
        return False
    return value.strip().lower() in {"1", "true", "yes", "on"}


def is_postgres_url(url: Optional[str]) -> bool:
    if not url:
        return False
    lower = url.strip().lower()
    return lower.startswith(("postgres://", "postgresql://", "postgresql+asyncpg://"))


def normalize_database_url(raw_url: str) -> Tuple[str, Dict[str, Any]]:
    """
    Normalizes local SQLite or Supabase/PostgreSQL connection strings into an
    async SQLAlchemy URL plus dialect-appropriate connect_args.

    Handles:
    - postgres:// and postgresql:// -> postgresql+asyncpg://
    - sqlite:/// -> sqlite+aiosqlite:///
    - ?sslmode=... -> asyncpg `ssl` connect_arg
    - Supabase PgBouncer/Supavisor (:6543) statement cache disabling
    """
    url = (raw_url or "").strip()
    if not url:
        raise ValueError("Database URL cannot be empty.")

    if url.startswith("sqlite:///") and not url.startswith("sqlite+aiosqlite:///"):
        url = "sqlite+aiosqlite:///" + url[len("sqlite:///"):]

    if url.startswith("sqlite"):
        return url, {"check_same_thread": False, "timeout": 60.0}

    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]
    elif not url.startswith("postgresql+asyncpg://"):
        raise ValueError(
            "Unsupported database URL scheme. Use sqlite+aiosqlite://... or postgresql://..."
        )

    parts = urlsplit(url)
    query_pairs = parse_qsl(parts.query, keep_blank_values=True)

    sslmode: Optional[str] = None
    kept_params: List[Tuple[str, str]] = []
    # Parameters specific to libpq/Prisma/Supavisor query strings that asyncpg rejects in DSN
    strip_params = {"sslmode", "pgbouncer", "supa", "channel_binding", "connection_limit"}

    for key, val in query_pairs:
        low_key = key.lower()
        if low_key == "sslmode":
            sslmode = val.strip().lower()
        elif low_key not in strip_params:
            kept_params.append((key, val))

    connect_args: Dict[str, Any] = {
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
    }

    hostname = (parts.hostname or "").lower()
    is_supabase_host = ".supabase." in hostname

    if sslmode in {"verify-ca", "verify-full"}:
        connect_args["ssl"] = ssl.create_default_context()
    elif sslmode in {"require", "prefer"}:
        connect_args["ssl"] = "require"
    elif sslmode == "disable":
        pass
    elif is_supabase_host:
        connect_args["ssl"] = "require"

    rebuilt = urlunsplit(
        (
            parts.scheme,
            parts.netloc,
            parts.path,
            urlencode(kept_params),
            parts.fragment,
        )
    )
    return rebuilt, connect_args


def mask_database_url(raw_url: Optional[str]) -> str:
    """Masks password in database URLs for safe API responses and logging."""
    url = (raw_url or "").strip()
    if not url:
        return ""
    if url.startswith("sqlite"):
        return url
    try:
        parts = urlsplit(url)
        if not parts.password:
            return url
        username = parts.username or ""
        host = parts.hostname or ""
        port = f":{parts.port}" if parts.port else ""
        auth = f"{username}:****@" if username else "****@"
        netloc = f"{auth}{host}{port}"
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    except Exception:
        return "****"


def mask_secret(secret: Optional[str]) -> str:
    val = (secret or "").strip()
    if not val:
        return ""
    if len(val) <= 6:
        return "*" * len(val)
    return f"{val[:3]}...{val[-3:]}"


class Settings(BaseSettings):
    PROJECT_NAME: str = "Realistan Story Video Studio"
    API_V1_STR: str = "/api/v1"

    # Storage directories
    STORAGE_DIR: Path = BASE_DIR / "storage"
    EPISODES_DIR: Path = BASE_DIR / "storage" / "episodes"
    MEDIA_DIR: Path = BASE_DIR / "storage" / "media"
    SFX_CACHE_DIR: Path = BASE_DIR / "storage" / "sfx_cache"
    TEMP_DIR: Path = BASE_DIR / "storage" / "temp"

    # Database (Dual: local SQLite or Supabase PostgreSQL)
    DATABASE_MODE: str = "local"  # "local" | "supabase"
    DATABASE_URL: str = f"sqlite+aiosqlite:///{BASE_DIR / 'storage' / 'realistan.db'}"
    SUPABASE_DB_URL: str = ""

    # Media Storage (Local disk, Local + Catbox Mirror Sync, or Catbox Cloud Only)
    MEDIA_STORAGE_MODE: str = "local"  # "local" | "local_catbox" | "catbox"
    CATBOX_API_URL: str = "https://catbox.moe/user/api.php"
    CATBOX_USERHASH: str = ""

    # Deployment / Runtime Settings Security
    ADMIN_PASSWORD: str = ""
    AUTH_SECRET: str = ""
    AUTH_SESSION_TTL_HOURS: int = 168
    CORS_ORIGINS: str = "*"
    SETTINGS_ADMIN_KEY: str = ""
    ALLOW_RUNTIME_SETTINGS_UPDATE: bool = True

    # Hugging Face Multi-Token Pool
    HF_TOKENS: str = ""  # Comma or newline separated

    # OpenAI Compatible LLM Endpoint
    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    OPENAI_MODEL: str = "gpt-4o-mini"

    # OpenRouter TTS Endpoint (Dialogue Generation)
    OPENROUTER_API_KEY: str = ""
    OPENROUTER_TTS_URL: str = "https://openrouter.ai/api/v1/audio/speech"
    OPENROUTER_TTS_MODEL: str = "fish-audio/s3-pro:free"
    OPENROUTER_TTS_RESPONSE_FORMAT: str = "mp3"
    OPENROUTER_TTS_PROVIDER_ONLY: str = "fish-audio"
    OPENROUTER_SITE_URL: str = ""
    OPENROUTER_SITE_NAME: str = "Realistan Story Video Studio"

    # Gradio Space Names
    IMAGE_SPACE_NAME: str = "Viggle/Qwen-Image-2.1-viggle-turbo"
    TTS_SPACE_NAME: str = "hugging-apps/fish-audio-drama-3"
    SFX_SPACE_NAME: str = "stabilityai/stable-audio-3"

    # Active Providers ('mock', 'viggle_qwen', 'openrouter_tts', 'fish_audio_drama', 'stable_audio', 'openai_compatible')
    IMAGE_PROVIDER: str = "viggle_qwen"
    TTS_PROVIDER: str = "openrouter_tts"
    SFX_PROVIDER: str = "stable_audio"
    LLM_PROVIDER: str = "openai_compatible"

    # Default 9:16 Portrait Dimensions & Video Render Acceleration
    DEFAULT_WIDTH: int = 1152
    DEFAULT_HEIGHT: int = 2048
    VIDEO_HWACCEL: str = "auto"  # "auto" | "nvenc" | "cpu"
    VIDEO_BATCH_CONCURRENCY: int = 0  # 0 = auto (3 on GPU NVENC, min(2, cpu_count) on CPU)

    model_config = SettingsConfigDict(
        env_file=[str(BASE_DIR / ".env"), str(ROOT_DIR / ".env")],
        extra="ignore",
    )

    def model_post_init(self, __context: Any) -> None:
        self.load_runtime_overrides()

        on_render = is_truthy_env(os.environ.get("RENDER"))
        # Auto-detect supabase mode if direct DATABASE_URL is a postgres URL
        if self.DATABASE_MODE not in {"local", "supabase"}:
            self.DATABASE_MODE = "local"
        if is_postgres_url(self.DATABASE_URL) and self.DATABASE_MODE == "local":
            self.DATABASE_MODE = "supabase"
            if not self.SUPABASE_DB_URL:
                self.SUPABASE_DB_URL = self.DATABASE_URL

        # Auto-default media storage to catbox on Render unless explicitly overridden
        if on_render and "MEDIA_STORAGE_MODE" not in self.model_fields_set:
            override = self._read_runtime_overrides()
            if "media_storage_mode" not in override:
                self.MEDIA_STORAGE_MODE = "catbox"

        if self.MEDIA_STORAGE_MODE not in {"local", "local_catbox", "catbox"}:
            self.MEDIA_STORAGE_MODE = "local"

    def get_runtime_settings_path(self) -> Path:
        custom = os.environ.get("RUNTIME_SETTINGS_FILE", "").strip()
        if custom:
            return Path(custom)
        return self.STORAGE_DIR / "runtime_settings.json"

    def _read_runtime_overrides(self) -> Dict[str, Any]:
        if is_truthy_env(os.environ.get("REALISTAN_TESTING")) or os.environ.get("PYTEST_CURRENT_TEST"):
            if not os.environ.get("RUNTIME_SETTINGS_FILE"):
                return {}
        path = self.get_runtime_settings_path()
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception as e:
            logger.warning(f"Failed to read runtime settings override: {e}")
            return {}

    def load_runtime_overrides(self) -> None:
        data = self._read_runtime_overrides()
        if not data:
            return
        if data.get("database_mode") in {"local", "supabase"}:
            self.DATABASE_MODE = data["database_mode"]
        if isinstance(data.get("supabase_db_url"), str) and data["supabase_db_url"].strip():
            self.SUPABASE_DB_URL = data["supabase_db_url"].strip()
        if data.get("media_storage_mode") in {"local", "local_catbox", "catbox"}:
            self.MEDIA_STORAGE_MODE = data["media_storage_mode"]
        if isinstance(data.get("catbox_userhash"), str) and data["catbox_userhash"].strip():
            self.CATBOX_USERHASH = data["catbox_userhash"].strip()

    def save_runtime_overrides(
        self,
        *,
        database_mode: Optional[str] = None,
        supabase_db_url: Optional[str] = None,
        media_storage_mode: Optional[str] = None,
        catbox_userhash: Optional[str] = None,
    ) -> None:
        data = self._read_runtime_overrides()
        if database_mode is not None:
            data["database_mode"] = database_mode
        if supabase_db_url is not None:
            data["supabase_db_url"] = supabase_db_url
        if media_storage_mode is not None:
            data["media_storage_mode"] = media_storage_mode
        if catbox_userhash is not None:
            data["catbox_userhash"] = catbox_userhash

        path = self.get_runtime_settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def get_local_database_url(self) -> str:
        if self.DATABASE_URL and not is_postgres_url(self.DATABASE_URL):
            return self.DATABASE_URL
        return f"sqlite+aiosqlite:///{self.STORAGE_DIR / 'realistan.db'}"

    def get_active_database_url(self) -> str:
        if self.DATABASE_MODE == "supabase" and self.SUPABASE_DB_URL.strip():
            return self.SUPABASE_DB_URL.strip()
        return self.get_local_database_url()

    def get_effective_database_mode(self) -> str:
        return "supabase" if is_postgres_url(self.get_active_database_url()) else "local"

    def get_admin_password(self) -> str:
        return (self.ADMIN_PASSWORD or "").strip()

    def is_password_configured(self) -> bool:
        return bool(self.get_admin_password())

    def is_auth_required(self) -> bool:
        return self.is_password_configured() or is_truthy_env(os.environ.get("RENDER"))

    def get_cors_origins_list(self) -> List[str]:
        raw = (self.CORS_ORIGINS or "*").strip()
        if raw == "*" or not raw:
            return ["*"]
        return [origin.strip() for origin in raw.split(",") if origin.strip()]

    def get_hf_token_list(self) -> List[str]:
        """Parses comma or newline-separated HF tokens into a clean, deduplicated list."""
        if not self.HF_TOKENS:
            return []
        raw_tokens = self.HF_TOKENS.replace("\n", ",").split(",")
        seen = set()
        clean_tokens = []
        for t in raw_tokens:
            item = t.strip()
            if item and item not in seen:
                seen.add(item)
                clean_tokens.append(item)
        return clean_tokens


settings = Settings()

# Ensure directories exist
for folder in [
    settings.STORAGE_DIR,
    settings.EPISODES_DIR,
    settings.MEDIA_DIR,
    settings.SFX_CACHE_DIR,
    settings.TEMP_DIR,
]:
    folder.mkdir(parents=True, exist_ok=True)
