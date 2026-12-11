import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from flexkit.database.base import Base
from flexkit.models.mixins import AuditMixin


class UserSession(Base, AuditMixin):
    __tablename__ = "user_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    jti: Mapped[str] = mapped_column(String, unique=True, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Refresh-token lifetime; NULL on legacy/no-refresh rows (fall back to expires_at).
    refresh_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    client_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    # Current refresh token id; indexed so refresh lookups don't scan every live session.
    refresh_jti: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)
