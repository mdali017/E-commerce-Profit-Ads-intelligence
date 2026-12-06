from typing import List, Optional
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user, require_superuser
from app.modules.auth.models import User
from app.modules.superadmin.schemas import (
    PlatformOverviewResponse,
    PaginatedTenantsResponse,
    AdminTenantDetailResponse,
    TenantStatusUpdateRequest,
    TenantPlanUpdateRequest,
    ImpersonationResponse,
    PaginatedUsersResponse,
    AdminUserListItem,
    UserStatusUpdateRequest,
    UserSuperuserToggleRequest,
    SystemHealthResponse,
    SystemSyncRequest,
    SystemSyncResponse,
    PaginatedAuditLogsResponse,
    AnnouncementCreateRequest,
    AnnouncementUpdateRequest,
    AnnouncementResponse,
)
from app.modules.superadmin.service import SuperAdminService

router = APIRouter(
    prefix="/superadmin",
    tags=["Super Admin Control Plane"],
    dependencies=[Depends(require_superuser)],
)

platform_router = APIRouter(
    prefix="/platform",
    tags=["Platform Notices"],
)


def _client_ip(request: Request) -> Optional[str]:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


# ---------------------------------------------------------------------------
# Public-to-Authenticated Platform Endpoint (All Workspace Users)
# ---------------------------------------------------------------------------
@platform_router.get("/announcements/active", response_model=List[AnnouncementResponse])
async def get_active_platform_announcements(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Returns active platform-wide announcements for authenticated workspace banners."""
    return await SuperAdminService.list_active_announcements(db)


# ---------------------------------------------------------------------------
# Super Admin Endpoints (Strict `require_superuser` Guard)
# ---------------------------------------------------------------------------
@router.get("/overview", response_model=PlatformOverviewResponse)
async def get_platform_overview(db: AsyncSession = Depends(get_db)):
    """Platform-wide SaaS KPIs, tenant/user counts, GMV, integrations, and 14-day growth."""
    return await SuperAdminService.get_platform_overview(db)


@router.get("/tenants", response_model=PaginatedTenantsResponse)
async def list_tenants(
    search: Optional[str] = Query(None),
    status: Optional[str] = Query(None, description="active | trial | suspended | all"),
    plan_tier: Optional[str] = Query(None, description="free | starter | growth | enterprise | all"),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """List and filter all workspaces across the platform."""
    return await SuperAdminService.list_tenants(
        db=db,
        search=search,
        status_filter=status,
        plan_filter=plan_tier,
        page=page,
        limit=limit,
    )


@router.get("/tenants/{tenant_id}", response_model=AdminTenantDetailResponse)
async def get_tenant_detail(tenant_id: str, db: AsyncSession = Depends(get_db)):
    """Inspect a specific workspace's usage, members, and masked integration health."""
    return await SuperAdminService.get_tenant_detail(db, tenant_id)


@router.patch("/tenants/{tenant_id}/status", response_model=AdminTenantDetailResponse)
async def update_tenant_status(
    tenant_id: str,
    payload: TenantStatusUpdateRequest,
    request: Request,
    actor: User = Depends(require_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Suspend, trial, or activate a workspace with audit logging."""
    return await SuperAdminService.update_tenant_status(
        db=db,
        actor=actor,
        tenant_id=tenant_id,
        new_status=payload.status,
        reason=payload.reason,
        ip_address=_client_ip(request),
    )


@router.patch("/tenants/{tenant_id}/plan", response_model=AdminTenantDetailResponse)
async def update_tenant_plan(
    tenant_id: str,
    payload: TenantPlanUpdateRequest,
    request: Request,
    actor: User = Depends(require_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Update a workspace's plan_tier and quota/feature limits."""
    return await SuperAdminService.update_tenant_plan(
        db=db,
        actor=actor,
        tenant_id=tenant_id,
        plan_tier=payload.plan_tier,
        limits=payload.limits,
        apply_tier_defaults=payload.apply_tier_defaults,
        ip_address=_client_ip(request),
    )


@router.post("/tenants/{tenant_id}/impersonate", response_model=ImpersonationResponse)
async def impersonate_tenant_readonly(
    tenant_id: str,
    request: Request,
    actor: User = Depends(require_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Generate a short-lived, strictly read-only support impersonation token for a workspace."""
    return await SuperAdminService.start_impersonation(
        db=db,
        actor=actor,
        tenant_id=tenant_id,
        ip_address=_client_ip(request),
    )


@router.get("/users", response_model=PaginatedUsersResponse)
async def list_users(
    search: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    is_superuser: Optional[bool] = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """List and search all platform users with workspace memberships."""
    return await SuperAdminService.list_users(
        db=db,
        search=search,
        is_active=is_active,
        is_superuser=is_superuser,
        page=page,
        limit=limit,
    )


@router.patch("/users/{user_id}/status", response_model=AdminUserListItem)
async def update_user_status(
    user_id: str,
    payload: UserStatusUpdateRequest,
    request: Request,
    actor: User = Depends(require_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Activate or deactivate a platform user account (blocks self-deactivation)."""
    return await SuperAdminService.update_user_status(
        db=db,
        actor=actor,
        user_id=user_id,
        is_active=payload.is_active,
        reason=payload.reason,
        ip_address=_client_ip(request),
    )


@router.patch("/users/{user_id}/superuser", response_model=AdminUserListItem)
async def toggle_user_superuser(
    user_id: str,
    payload: UserSuperuserToggleRequest,
    request: Request,
    actor: User = Depends(require_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Grant or revoke Super Admin privileges for another user (blocks self-demotion)."""
    return await SuperAdminService.toggle_user_superuser(
        db=db,
        actor=actor,
        user_id=user_id,
        is_superuser=payload.is_superuser,
        reason=payload.reason,
        ip_address=_client_ip(request),
    )


@router.get("/system/health", response_model=SystemHealthResponse)
async def get_system_health(db: AsyncSession = Depends(get_db)):
    """Database, Redis, Courier OAuth/polling, Meta sync health, and recent jobs."""
    return await SuperAdminService.get_system_health(db)


@router.post("/system/courier-sync", response_model=SystemSyncResponse)
async def trigger_system_courier_sync(
    payload: SystemSyncRequest,
    request: Request,
    actor: User = Depends(require_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Trigger global eCourier active parcel polling or Pathao OAuth token refresh."""
    return await SuperAdminService.trigger_system_courier_sync(
        db=db,
        actor=actor,
        sync_type=payload.sync_type,
        ip_address=_client_ip(request),
    )


@router.get("/audit-logs", response_model=PaginatedAuditLogsResponse)
async def list_audit_logs(
    action: Optional[str] = Query(None),
    target_type: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve immutable Super Admin audit trail."""
    return await SuperAdminService.list_audit_logs(
        db=db,
        action=action,
        target_type=target_type,
        search=search,
        page=page,
        limit=limit,
    )


@router.get("/announcements", response_model=List[AnnouncementResponse])
async def list_all_announcements(db: AsyncSession = Depends(get_db)):
    """List all platform announcements (active and inactive)."""
    return await SuperAdminService.list_announcements(db)


@router.post(
    "/announcements",
    response_model=AnnouncementResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_announcement(
    payload: AnnouncementCreateRequest,
    request: Request,
    actor: User = Depends(require_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Create a new platform-wide banner announcement."""
    return await SuperAdminService.create_announcement(
        db=db, actor=actor, payload=payload, ip_address=_client_ip(request)
    )


@router.patch("/announcements/{announcement_id}", response_model=AnnouncementResponse)
async def update_announcement(
    announcement_id: str,
    payload: AnnouncementUpdateRequest,
    request: Request,
    actor: User = Depends(require_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Update or toggle an existing platform announcement."""
    return await SuperAdminService.update_announcement(
        db=db,
        actor=actor,
        announcement_id=announcement_id,
        payload=payload,
        ip_address=_client_ip(request),
    )


@router.delete("/announcements/{announcement_id}")
async def delete_announcement(
    announcement_id: str,
    request: Request,
    actor: User = Depends(require_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Delete a platform announcement."""
    return await SuperAdminService.delete_announcement(
        db=db, actor=actor, announcement_id=announcement_id, ip_address=_client_ip(request)
    )
