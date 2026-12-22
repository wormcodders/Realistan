import uuid
from sqlalchemy import Column, String, Text, Integer, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from app.core.database import Base, utc_now

class Character(Base):
    __tablename__ = "characters"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    episode_id = Column(String(36), ForeignKey("episodes.id", ondelete="CASCADE"), nullable=False)
    global_character_id = Column(
        String(36),
        ForeignKey("global_characters.id", ondelete="SET NULL"),
        nullable=True,
    )
    name = Column(String(128), nullable=False)
    tag = Column(String(64), nullable=False)  # e.g., @john
    gender = Column(String(128), default="", nullable=True)  # e.g., "Indian Woman", "Indian Man" for OpenRouter TTS
    voice_id = Column(String(128), default="", nullable=True)  # Optional pinned Fish Audio voice/reference ID
    description = Column(Text, nullable=True)  # Visual & personality description for photorealism injection
    reference_image_url = Column(String(512), nullable=True)  # Reference portrait for Viggle Qwen
    voice_sample_audio_url = Column(String(512), nullable=True)  # Optional legacy sample voice for Gradio cloning
    voice_sample_transcript = Column(Text, default="", nullable=True)  # Transcript for s0_text
    speaker_slot = Column(Integer, default=0)  # S0, S1, S2, S3
    
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    # Relationship
    episode = relationship("Episode", back_populates="characters")
