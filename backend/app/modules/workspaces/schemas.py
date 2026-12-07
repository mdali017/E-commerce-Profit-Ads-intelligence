from typing import Optional, List, Dict, Any
from pydantic import BaseModel, EmailStr
from datetime import datetime
from app.modules.workspaces.models import UserRole


class WorkspaceBase(BaseModel):
    name: str
    currency: Optional[str] = "BDT"
    timezone: Optional[str] = "Asia/Dhaka"


class WorkspaceCreate(WorkspaceBase):
    slug: Optional[str] = None


class WorkspaceUpdate(BaseModel):
    name: Optional[str] = None
    currency: Optional[str] = None
    timezone: Optional[str] = None
    date_basis: Optional[str] = None  # order_date or delivery_date


class WorkspaceResponse(WorkspaceBase):
    id: str
    slug: str
    date_basis: str
    status: str = "active"
    plan_tier: str = "free"
    limits: Optional[Dict[str, Any]] = None
    suspended_reason: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class MemberUserResponse(BaseModel):
    id: str
    email: str
    full_name: Optional[str] = None
    phone_number: Optional[str] = None

    class Config:
        from_attributes = True


class WorkspaceMemberInvite(BaseModel):
    email: EmailStr
    role: UserRole = UserRole.OPERATOR


class WorkspaceMemberUpdate(BaseModel):
    role: UserRole


class WorkspaceMemberDetail(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    role: UserRole
    created_at: datetime
    user: Optional[MemberUserResponse] = None

    class Config:
        from_attributes = True


class MembershipResponse(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    role: UserRole
    tenant: WorkspaceResponse

    class Config:
        from_attributes = True


class WorkspaceSwitchResponse(BaseModel):
    active_tenant: WorkspaceResponse
    role: UserRole
    available_workspaces: List[MembershipResponse]


class WorkspaceUsageCounters(BaseModel):
    orders_this_month: int = 0
    total_orders: int = 0
    team_members_count: int = 0
    products_count: int = 0
    active_meta_accounts: int = 0
    active_couriers: int = 0
    sms_sent_this_month: int = 0


class WorkspaceUsageResponse(BaseModel):
    tenant_id: str
    name: str
    slug: str
    status: str
    plan_tier: str
    limits: Dict[str, Any]
    usage: WorkspaceUsageCounters
    orders_usage_percent: float = 0.0
    members_usage_percent: float = 0.0


class ConnectedIntegrationItem(BaseModel):
    id: str
    category: str  # store | meta_ads | courier | sms
    provider: str
    name: str
    detail: Optional[str] = None
    status: str = "connected"
    connected_at: Optional[datetime] = None
    manage_href: str


class WorkspaceIntegrationsResponse(BaseModel):
    tenant_id: str
    total_connected: int
    items: List[ConnectedIntegrationItem]


class IntegrationDisconnectResponse(BaseModel):
    success: bool = True
    category: str
    id: str
    message: str
