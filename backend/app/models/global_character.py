import uuid
from sqlalchemy import Column, DateTime, String, Text
from app.core.database import Base, utc_now


class GlobalCharacter(Base):
    """Studio-wide reusable character profile (identity, reference portrait, and voice)."""

    __tablename__ = "global_characters"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(128), nullable=False)
    default_tag = Column(String(64), nullable=False)
    gender = Column(String(128), default="", nullable=True)
    voice_id = Column(String(128), default="", nullable=True)
    description = Column(Text, nullable=True)
    reference_image_url = Column(String(512), nullable=True)

    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)
