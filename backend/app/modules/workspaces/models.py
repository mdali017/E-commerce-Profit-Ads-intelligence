import uuid
from enum import Enum
from sqlalchemy import Column, String, ForeignKey, Enum as SQLEnum, DateTime, Text, JSON, Numeric
from sqlalchemy.orm import relationship
from app.core.database import Base
from app.common.models import TimestampMixin


class UserRole(str, Enum):
    OWNER = "owner"
    ADMIN = "admin"
    MARKETER = "marketer"
    OPERATOR = "operator"
    ACCOUNTANT = "accountant"


class TenantStatus(str, Enum):
    ACTIVE = "active"
    TRIAL = "trial"
    SUSPENDED = "suspended"


class PlanTier(str, Enum):
    FREE = "free"
    STARTER = "starter"
    GROWTH = "growth"
    ENTERPRISE = "enterprise"


PLAN_TIER_DEFAULTS = {
    PlanTier.FREE.value: {
        "max_orders_per_month": 250,
        "max_team_members": 2,
        "ai_briefing_enabled": True,
        "sms_enabled": True,
        "meta_ads_enabled": True,
        "courier_sync_enabled": True,
    },
    PlanTier.STARTER.value: {
        "max_orders_per_month": 1500,
        "max_team_members": 5,
        "ai_briefing_enabled": True,
        "sms_enabled": True,
        "meta_ads_enabled": True,
        "courier_sync_enabled": True,
    },
    PlanTier.GROWTH.value: {
        "max_orders_per_month": 10000,
        "max_team_members": 15,
        "ai_briefing_enabled": True,
        "sms_enabled": True,
        "meta_ads_enabled": True,
        "courier_sync_enabled": True,
    },
    PlanTier.ENTERPRISE.value: {
        "max_orders_per_month": 100000,
        "max_team_members": 100,
        "ai_briefing_enabled": True,
        "sms_enabled": True,
        "meta_ads_enabled": True,
        "courier_sync_enabled": True,
    },
}


class Tenant(Base, TimestampMixin):
    __tablename__ = "tenants"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(255), nullable=False)
    slug = Column(String(255), unique=True, index=True, nullable=False)
    currency = Column(String(10), default="BDT", nullable=False)
    timezone = Column(String(50), default="Asia/Dhaka", nullable=False)
    date_basis = Column(String(20), default="order_date", nullable=False)  # order_date or delivery_date

    # Profit assumptions set by the owner. NULL = not set yet (the dashboard then says the figure is an estimate)
    usd_rate = Column(Numeric(12, 4), nullable=True)               # 1 USD = ? workspace currency
    default_delivery_fee = Column(Numeric(10, 2), nullable=True)   # Used when the courier charge is unknown
    default_return_fee = Column(Numeric(10, 2), nullable=True)     # Extra charge per returned parcel

    # Platform Governance & Plan Tier
    status = Column(String(30), default=TenantStatus.ACTIVE.value, nullable=False, index=True)
    plan_tier = Column(String(30), default=PlanTier.FREE.value, nullable=False, index=True)
    limits = Column(JSON, nullable=True)
    suspended_reason = Column(Text, nullable=True)
    suspended_at = Column(DateTime, nullable=True)

    # Shared secret that store webhooks (WooCommerce / Shopify / custom sites) must present. Stored encrypted.
    webhook_secret = Column(Text, nullable=True)

    memberships = relationship("Membership", back_populates="tenant", cascade="all, delete-orphan")


class Membership(Base, TimestampMixin):
    __tablename__ = "memberships"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id = Column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    role = Column(SQLEnum(UserRole), default=UserRole.OWNER, nullable=False)

    tenant = relationship("Tenant", back_populates="memberships")
    user = relationship("User", foreign_keys=[user_id])
