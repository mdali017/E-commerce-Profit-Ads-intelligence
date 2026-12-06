import uuid
from datetime import datetime
from sqlalchemy import Column, String, Boolean, DateTime, Text, JSON, ForeignKey, Index
from app.core.database import Base
from app.common.models import TimestampMixin


class AdminAuditLog(Base):
    """
    Immutable platform-level audit trail for every Super Admin governance action.
    """
    __tablename__ = "admin_audit_logs"
    __table_args__ = (
        Index("ix_admin_audit_logs_created_at", "created_at"),
        Index("ix_admin_audit_logs_action_target", "action", "target_type"),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    actor_user_id = Column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_email = Column(String(255), nullable=False, index=True)

    action = Column(String(80), nullable=False, index=True)
    target_type = Column(String(40), nullable=False, index=True)  # tenant | user | announcement | system
    target_id = Column(String(64), nullable=True, index=True)
    target_label = Column(String(255), nullable=True)

    details = Column(JSON, nullable=True)
    ip_address = Column(String(64), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class PlatformAnnouncement(Base, TimestampMixin):
    """
    Global banner notifications shown across all tenant dashboards (e.g., maintenance, updates).
    """
    __tablename__ = "platform_announcements"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(String(255), nullable=False)
    message = Column(Text, nullable=False)
    severity = Column(String(20), default="info", nullable=False)  # info | warning | critical | success
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    starts_at = Column(DateTime, nullable=True)
    expires_at = Column(DateTime, nullable=True)
    created_by_user_id = Column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
