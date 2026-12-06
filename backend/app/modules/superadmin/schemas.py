from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Platform Overview
# ---------------------------------------------------------------------------

class DailyPlatformTrendPoint(BaseModel):
    date: str
    new_tenants: int = 0
    orders_count: int = 0
    gmv: float = 0.0


class TopWorkspaceItem(BaseModel):
    tenant_id: str
    name: str
    slug: str
    plan_tier: str
    status: str
    orders_count: int
    total_gmv: float
    members_count: int


class PlatformOverviewResponse(BaseModel):
    # Tenants
    total_tenants: int
    active_tenants: int
    trial_tenants: int
    suspended_tenants: int
    new_tenants_last_7d: int
    tenants_by_plan: Dict[str, int]

    # Users
    total_users: int
    active_users: int
    superusers_count: int
    new_users_last_7d: int

    # Platform E-commerce Volume
    total_orders: int
    orders_last_7d: int
    orders_today: int
    total_gmv: float
    delivered_gmv: float
    total_ad_spend_tracked: float
    total_sms_sent: int

    # Integrations Summary
    active_meta_accounts: int
    active_courier_integrations: int
    courier_providers_breakdown: Dict[str, int]
    total_shipments: int
    active_sms_gateways: int
    expiring_pathao_tokens: int

    # Trends & Leaderboard
    daily_trend: List[DailyPlatformTrendPoint]
    top_workspaces: List[TopWorkspaceItem]


# ---------------------------------------------------------------------------
# Tenant Governance
# ---------------------------------------------------------------------------

class TenantIntegrationSummary(BaseModel):
    has_meta_ads: bool = False
    has_courier: bool = False
    courier_providers: List[str] = Field(default_factory=list)
    has_sms_gateway: bool = False
    order_sources: List[str] = Field(default_factory=list)


class AdminTenantListItem(BaseModel):
    id: str
    name: str
    slug: str
    currency: str
    timezone: str
    status: str
    plan_tier: str
    limits: Dict[str, Any] = Field(default_factory=dict)
    suspended_reason: Optional[str] = None
    suspended_at: Optional[datetime] = None
    owner_email: Optional[str] = None
    owner_name: Optional[str] = None
    members_count: int = 0
    orders_count: int = 0
    orders_this_month: int = 0
    total_gmv: float = 0.0
    integrations: TenantIntegrationSummary = Field(default_factory=TenantIntegrationSummary)
    created_at: datetime


class PaginatedTenantsResponse(BaseModel):
    items: List[AdminTenantListItem]
    total: int
    page: int
    limit: int


class TenantMemberInfo(BaseModel):
    membership_id: str
    user_id: str
    email: str
    full_name: Optional[str] = None
    role: str
    is_active: bool
    is_superuser: bool
    joined_at: datetime


class TenantCourierHealthItem(BaseModel):
    provider: str
    is_active: bool
    is_default: bool
    is_sandbox: bool
    token_expires_at: Optional[datetime] = None
    updated_at: datetime


class TenantMetaHealthItem(BaseModel):
    account_id: str
    name: str
    currency: str
    is_active: bool
    last_synced_at: Optional[datetime] = None


class TenantSMSHealthItem(BaseModel):
    provider: str
    sender_id: str
    is_active: bool
    remaining_balance: float


class AdminTenantDetailResponse(BaseModel):
    id: str
    name: str
    slug: str
    currency: str
    timezone: str
    date_basis: str
    status: str
    plan_tier: str
    limits: Dict[str, Any]
    suspended_reason: Optional[str] = None
    suspended_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    # Usage & Quotas
    members_count: int
    products_count: int
    customers_count: int
    orders_count: int
    orders_this_month: int
    shipments_count: int
    total_gmv: float
    delivered_gmv: float
    total_ad_spend: float
    total_sms_sent: int
    order_sources: List[str] = Field(default_factory=list)

    # Relationships & Masked Integration Health
    members: List[TenantMemberInfo]
    courier_integrations: List[TenantCourierHealthItem]
    meta_integrations: List[TenantMetaHealthItem]
    sms_integrations: List[TenantSMSHealthItem]


class TenantStatusUpdateRequest(BaseModel):
    status: str = Field(..., description="active | trial | suspended")
    reason: Optional[str] = None


class TenantPlanUpdateRequest(BaseModel):
    plan_tier: str = Field(..., description="free | starter | growth | enterprise")
    limits: Optional[Dict[str, Any]] = None
    apply_tier_defaults: bool = True


class ImpersonationResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    read_only: bool = True
    tenant_id: str
    tenant_name: str
    tenant_slug: str
    tenant_status: str
    plan_tier: str


# ---------------------------------------------------------------------------
# Global User Governance
# ---------------------------------------------------------------------------

class UserMembershipBrief(BaseModel):
    tenant_id: str
    tenant_name: str
    tenant_status: str
    role: str


class AdminUserListItem(BaseModel):
    id: str
    email: str
    full_name: Optional[str] = None
    phone_number: Optional[str] = None
    is_active: bool
    is_superuser: bool
    workspaces_count: int = 0
    memberships: List[UserMembershipBrief] = Field(default_factory=list)
    created_at: datetime


class PaginatedUsersResponse(BaseModel):
    items: List[AdminUserListItem]
    total: int
    page: int
    limit: int


class UserStatusUpdateRequest(BaseModel):
    is_active: bool
    reason: Optional[str] = None


class UserSuperuserToggleRequest(BaseModel):
    is_superuser: bool
    reason: Optional[str] = None


# ---------------------------------------------------------------------------
# System Health & Ops
# ---------------------------------------------------------------------------

class SystemJobItem(BaseModel):
    job_id: str
    type: str
    status: str
    progress: int
    created_at: str
    updated_at: str
    result: Optional[Any] = None
    error: Optional[str] = None


class CourierTokenAlertItem(BaseModel):
    tenant_id: str
    tenant_name: str
    provider: str
    is_sandbox: bool
    token_expires_at: Optional[datetime] = None
    status: str  # valid | expiring_soon | expired | missing


class MetaSyncAlertItem(BaseModel):
    tenant_id: str
    tenant_name: str
    account_id: str
    name: str
    last_synced_at: Optional[datetime] = None
    status: str  # healthy | never_synced | stale


class SystemHealthResponse(BaseModel):
    environment: str
    database_status: str
    database_dialect: str
    database_latency_ms: float
    redis_status: str
    redis_mode: str
    total_active_couriers: int
    courier_breakdown: Dict[str, int]
    expiring_pathao_tokens: List[CourierTokenAlertItem]
    stale_meta_accounts: List[MetaSyncAlertItem]
    recent_jobs: List[SystemJobItem]


class SystemSyncRequest(BaseModel):
    sync_type: str = Field(..., description="ecourier_poll | pathao_refresh")


class SystemSyncResponse(BaseModel):
    sync_type: str
    job_id: str
    status: str
    summary: Dict[str, Any]


# ---------------------------------------------------------------------------
# Audit Logs
# ---------------------------------------------------------------------------

class AuditLogItem(BaseModel):
    id: str
    actor_user_id: Optional[str] = None
    actor_email: str
    action: str
    target_type: str
    target_id: Optional[str] = None
    target_label: Optional[str] = None
    details: Optional[Dict[str, Any]] = None
    ip_address: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class PaginatedAuditLogsResponse(BaseModel):
    items: List[AuditLogItem]
    total: int
    page: int
    limit: int


# ---------------------------------------------------------------------------
# Platform Announcements
# ---------------------------------------------------------------------------

class AnnouncementCreateRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=255)
    message: str = Field(..., min_length=2)
    severity: str = Field(default="info", description="info | warning | critical | success")
    is_active: bool = True
    expires_at: Optional[datetime] = None


class AnnouncementUpdateRequest(BaseModel):
    title: Optional[str] = Field(None, min_length=2, max_length=255)
    message: Optional[str] = Field(None, min_length=2)
    severity: Optional[str] = None
    is_active: Optional[bool] = None
    expires_at: Optional[datetime] = None


class AnnouncementResponse(BaseModel):
    id: str
    title: str
    message: str
    severity: str
    is_active: bool
    starts_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    created_by_user_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True
