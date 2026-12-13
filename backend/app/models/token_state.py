from datetime import datetime
from typing import Optional
from sqlalchemy import Column, String, Boolean, Integer, DateTime
from app.core.database import Base, utc_now

class HFTokenState(Base):
    __tablename__ = "hf_token_states"

    token_hash = Column(String(64), primary_key=True)  # SHA256 of token
    masked_token = Column(String(32), nullable=False)   # e.g., "hf_...9xK"
    raw_token = Column(String(255), nullable=False)
    pool_order = Column(Integer, default=0)             # Priority order from .env (0 = primary)
    is_exhausted = Column(Boolean, default=False)       # Overall exhaustion flag
    exhausted_until = Column(DateTime, nullable=True)   # General cooldown (now + 24 hours)
    exhausted_image_until = Column(DateTime, nullable=True) # Heavy GPU Image cooldown
    exhausted_tts_until = Column(DateTime, nullable=True)   # Fish Audio TTS cooldown
    exhausted_sfx_until = Column(DateTime, nullable=True)   # Stable Audio SFX cooldown
    success_count = Column(Integer, default=0)
    failure_count = Column(Integer, default=0)
    last_used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_now)

    def is_service_exhausted(self, service: str = "general", now: Optional[datetime] = None) -> bool:
        """Checks if token is currently exhausted for a specific service."""
        if now is None:
            now = utc_now()

        # Check overall exhaustion first
        if self.is_exhausted:
            if self.exhausted_until is None or self.exhausted_until > now:
                return True

        if self.exhausted_until and self.exhausted_until > now:
            return True

        srv = service.lower() if service else "general"
        if srv in ("image", "viggle", "qwen"):
            return bool(self.exhausted_image_until and self.exhausted_image_until > now)
        elif srv in ("tts", "fish", "audio_drama"):
            return bool(self.exhausted_tts_until and self.exhausted_tts_until > now)
        elif srv in ("sfx", "sound", "stable_audio"):
            return bool(self.exhausted_sfx_until and self.exhausted_sfx_until > now)

        return False
