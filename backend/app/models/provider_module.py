import uuid
from sqlalchemy import Column, String, Boolean, DateTime, Text, JSON
from app.core.database import Base, utc_now

class ProviderModule(Base):
    __tablename__ = "provider_modules"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(128), nullable=False)
    category = Column(String(32), nullable=False)  # "image", "tts", "sfx", "llm"
    provider_type = Column(String(64), nullable=False)  # "gradio_space", "openai_compatible", "openrouter_tts", "mock"
    endpoint = Column(String(512), nullable=True)  # HF Space name or base URL
    model_name = Column(String(128), nullable=True)  # e.g. "gpt-4o-mini", "v0.3"
    api_key = Column(String(512), nullable=True)  # optional DB override; normally provided via .env / Render env
    parameters = Column(JSON, nullable=True)  # model tuning params (temperature, steps, width, height, response_format, etc.)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, default=False)
    is_builtin = Column(Boolean, default=False)
    created_at = Column(DateTime, default=utc_now)
