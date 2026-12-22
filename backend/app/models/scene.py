import uuid
from sqlalchemy import Column, String, Text, Boolean, Integer, Float, DateTime, ForeignKey, JSON
from sqlalchemy.orm import relationship
from app.core.database import Base, utc_now

class Scene(Base):
    __tablename__ = "scenes"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    episode_id = Column(String(36), ForeignKey("episodes.id", ondelete="CASCADE"), nullable=False)
    scene_number = Column(Integer, nullable=False)
    scene_heading = Column(String(255), nullable=True)  # e.g., "Scene 1: Alleyway - Midnight"
    speaker = Column(String(128), default="Narrator")
    character_ids = Column(JSON, default=list)  # IDs of characters featured in this scene
    
    # 1x1 block: dialogue lines with Fish Audio S3 Pro (OpenRouter) emotion/expression tags
    dialogue = Column(Text, nullable=False)
    ai_history = Column(JSON, default=list)  # Persisted per-slide LLM modification prompts & summaries
    
    # Strictly photorealistic prompt (non-animated) with character visual traits injected
    image_prompt = Column(Text, nullable=False)
    negative_prompt = Column(Text, default="animated, cartoon, anime, 3d render, illustration, drawing, painting, bad quality")
    
    # Image asset (retains current + 1 previous backup generation per scene)
    raw_image_url = Column(String(512), nullable=True)  # Clean image without burned bubbles
    image_url = Column(String(512), nullable=True)
    previous_raw_image_url = Column(String(512), nullable=True)
    previous_image_url = Column(String(512), nullable=True)
    image_approved = Column(Boolean, default=False)
    bubble_positions = Column(JSON, nullable=True)  # List of {slot: int, x_pct: float, y_pct: float}
    
    # Vocal asset (OpenRouter Fish Audio S3 Pro; retains current + 1 previous backup take per scene)
    audio_url = Column(String(512), nullable=True)
    audio_duration = Column(Float, default=0.0)
    audio_turn_timings = Column(JSON, nullable=True)  # Per-turn {turn_index, slot, bubble_type, text, start_sec, end_sec, duration_sec}
    previous_audio_url = Column(String(512), nullable=True)
    previous_audio_duration = Column(Float, nullable=True)
    previous_audio_turn_timings = Column(JSON, nullable=True)
    audio_approved = Column(Boolean, default=False)
    
    # Sound effect asset (Stable Audio 3)
    sfx_prompt = Column(String(255), nullable=True)
    sfx_duration = Column(Float, default=3.0)  # Agent-specified duration (s)
    sfx_audio_url = Column(String(512), nullable=True)
    sfx_timing = Column(JSON, nullable=True)  # Placement config: {mode, after_turn_index, offset_sec, insert_pause, gap_sec, volume}
    sfx_approved = Column(Boolean, default=False)
    
    # Video clip asset (FFmpeg merged 9:16 portrait MP4)
    clip_url = Column(String(512), nullable=True)
    clip_approved = Column(Boolean, default=False)
    
    status = Column(String(64), default="DRAFT")  # DRAFT, MEDIA_READY, CLIP_READY, APPROVED
    
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    # Relationship
    episode = relationship("Episode", back_populates="scenes")
