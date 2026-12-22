import uuid
from sqlalchemy import Column, String, Text, Boolean, Integer, Float, DateTime, ForeignKey, JSON
from sqlalchemy.orm import relationship
from app.core.database import Base, utc_now

class Episode(Base):
    __tablename__ = "episodes"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(String(255), default="Untitled Episode", nullable=True)
    cover_image_url = Column(String(512), nullable=True)
    premise = Column(Text, nullable=True)
    narrator_voice = Column(String(128), default="Man Voice", nullable=True)
    narrator_voice_id = Column(String(128), default="", nullable=True)
    aspect_ratio = Column(String(16), default="9:16")  # Fixed 9:16
    current_step = Column(String(64), default="CAST_SETUP")
    # Steps: CAST_SETUP -> OUTLINE_REVIEW -> SCRIPT_REVIEW -> MEDIA_REVIEW -> CLIPS_REVIEW -> COMPLETED
    
    outline_data = Column(JSON, nullable=True)
    settings = Column(JSON, nullable=True)
    master_video_url = Column(String(512), nullable=True)
    
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    # Relationships
    characters = relationship("Character", back_populates="episode", cascade="all, delete-orphan", order_by="Character.created_at")
    scenes = relationship("Scene", back_populates="episode", cascade="all, delete-orphan", order_by="Scene.scene_number")
