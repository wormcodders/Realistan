from sqlalchemy import Column, String, Text, DateTime
from app.core.database import Base, utc_now


class AppSetting(Base):
    """Persisted runtime configuration values (such as Catbox settings) inside the active DB."""
    __tablename__ = "app_settings"

    key = Column(String(128), primary_key=True)
    value = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)
