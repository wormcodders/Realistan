from sqlalchemy import Column, DateTime, String

from app.core.database import Base, utc_now


class MediaMirror(Base):
    """Maps a replicated Catbox.moe remote URL back to its persistent local file path."""

    __tablename__ = "media_mirrors"

    remote_url = Column(String(512), primary_key=True)
    local_path = Column(String(512), nullable=False, index=True)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)
