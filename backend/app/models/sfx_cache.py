import uuid
from sqlalchemy import Column, String, Float, Integer, DateTime
from app.core.database import Base, utc_now

class SFXCacheItem(Base):
    __tablename__ = "sfx_cache"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    cache_key = Column(String(64), unique=True, index=True, nullable=False)  # Hash of prompt + duration
    prompt_clean = Column(String(255), nullable=False)
    duration = Column(Float, nullable=False)
    audio_path = Column(String(512), nullable=False)
    hit_count = Column(Integer, default=1)
    
    created_at = Column(DateTime, default=utc_now)
    last_hit_at = Column(DateTime, default=utc_now, onupdate=utc_now)
