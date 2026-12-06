from typing import Optional, List, Any
from dataclasses import dataclass
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.database import get_db

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/auth/login"
)


@dataclass
class TenantContext:
    tenant_id: str
    user: Any
    membership: Any
    role: Any
    tenant: Any
    is_impersonated: bool = False
    impersonated_by: Optional[str] = None
    read_only: bool = False


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
    token: str = Depends(oauth2_scheme),
):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM]
        )
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    from app.modules.auth.models import User

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalars().first()
    if user is None or not user.is_active:
        raise credentials_exception

    request.state.token_payload = payload

    # Enforce strict read-only support impersonation guard across all non-safe HTTP methods
    if payload.get("token_type") == "impersonation" or payload.get("read_only") is True:
        if not user.is_superuser:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Impersonation session invalidated: Super Admin privileges required.",
            )
        if request.method.upper() not in ("GET", "HEAD", "OPTIONS"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Read-only support impersonation mode: modifying workspace data is disabled.",
            )

    return user


async def require_superuser(
    request: Request,
    current_user=Depends(get_current_user),
):
    """
    Platform-level Super Admin dependency guard.
    Blocks standard workspace users and blocks active support impersonation tokens.
    """
    if not getattr(current_user, "is_superuser", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Super Admin privileges required to access this resource.",
        )

    payload = getattr(request.state, "token_payload", {}) or {}
    if payload.get("token_type") == "impersonation":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Exit support impersonation mode before calling Super Admin endpoints.",
        )
    return current_user


async def get_tenant_context(
    request: Request,
    x_tenant_id: Optional[str] = Header(None, alias="X-Tenant-ID"),
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TenantContext:
    """
    Validates that the current user has access to the workspace (tenant)
    and returns a structured TenantContext with membership & role.
    Supports Super Admin read-only impersonation tokens and blocks suspended workspaces.
    """
    from app.modules.workspaces.models import Membership, Tenant, TenantStatus, PlanTier, PLAN_TIER_DEFAULTS, UserRole

    payload = getattr(request.state, "token_payload", {}) or {}
    if payload.get("token_type") == "impersonation":
        imp_tenant_id = payload.get("impersonated_tenant_id")
        if not imp_tenant_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid impersonation token: missing target workspace.",
            )
        if x_tenant_id and x_tenant_id.strip() not in ("", "undefined", "null") and x_tenant_id != imp_tenant_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Impersonation token is scoped strictly to the inspected workspace.",
            )

        t_res = await db.execute(select(Tenant).where(Tenant.id == imp_tenant_id))
        tenant = t_res.scalars().first()
        if not tenant:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Inspected workspace no longer exists.",
            )
        return TenantContext(
            tenant_id=tenant.id,
            user=current_user,
            membership=None,
            role=UserRole.OWNER,
            tenant=tenant,
            is_impersonated=True,
            impersonated_by=payload.get("impersonated_by") or current_user.id,
            read_only=bool(payload.get("read_only", True)),
        )

    # Fallback if X-Tenant-ID header was omitted or invalid
    if not x_tenant_id or x_tenant_id.strip() in ("", "undefined", "null"):
        result = await db.execute(
            select(Membership)
            .options(selectinload(Membership.tenant))
            .where(Membership.user_id == current_user.id)
            .order_by(Membership.created_at.asc())
        )
        membership = result.scalars().first()
        if not membership:
            # Auto-provision a default workspace
            slug = current_user.email.split("@")[0].lower() + "-store"
            slug_check = await db.execute(select(Tenant).where(Tenant.slug == slug))
            if slug_check.scalars().first():
                slug = f"{slug}-{current_user.id[:6]}"
            new_tenant = Tenant(
                name=f"{current_user.full_name or 'My'} Workspace",
                slug=slug,
                currency="BDT",
                timezone="Asia/Dhaka",
                status=TenantStatus.ACTIVE.value,
                plan_tier=PlanTier.FREE.value,
                limits=dict(PLAN_TIER_DEFAULTS[PlanTier.FREE.value]),
            )
            db.add(new_tenant)
            await db.flush()
            membership = Membership(
                tenant_id=new_tenant.id,
                user_id=current_user.id,
                role=UserRole.OWNER,
            )
            db.add(membership)
            await db.commit()
            await db.refresh(membership, ["tenant"])

        if getattr(membership.tenant, "status", TenantStatus.ACTIVE.value) == TenantStatus.SUSPENDED.value:
            reason = getattr(membership.tenant, "suspended_reason", None)
            detail = "This workspace has been suspended. Please contact platform support."
            if reason:
                detail = f"{detail} Reason: {reason}"
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)

        return TenantContext(
            tenant_id=membership.tenant_id,
            user=current_user,
            membership=membership,
            role=membership.role,
            tenant=membership.tenant,
        )

    # When X-Tenant-ID is explicitly provided, validate user's membership
    result = await db.execute(
        select(Membership)
        .options(selectinload(Membership.tenant))
        .where(
            Membership.tenant_id == x_tenant_id,
            Membership.user_id == current_user.id,
        )
    )
    membership = result.scalars().first()
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this workspace",
        )

    if getattr(membership.tenant, "status", TenantStatus.ACTIVE.value) == TenantStatus.SUSPENDED.value:
        reason = getattr(membership.tenant, "suspended_reason", None)
        detail = "This workspace has been suspended. Please contact platform support."
        if reason:
            detail = f"{detail} Reason: {reason}"
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)

    return TenantContext(
        tenant_id=x_tenant_id,
        user=current_user,
        membership=membership,
        role=membership.role,
        tenant=membership.tenant,
    )


async def get_current_tenant(
    context: TenantContext = Depends(get_tenant_context),
) -> str:
    """Convenience dependency returning strictly the tenant_id string."""
    return context.tenant_id


def require_roles(allowed_roles: List[Any]):
    """
    RBAC dependency factory that validates the user's role in the active workspace.
    Example: Depends(require_roles([UserRole.OWNER, UserRole.ADMIN]))
    """
    async def role_checker(
        context: TenantContext = Depends(get_tenant_context),
    ) -> TenantContext:
        if context.role not in allowed_roles:
            role_names = [r.value if hasattr(r, "value") else str(r) for r in allowed_roles]
            user_role = context.role.value if hasattr(context.role, "value") else str(context.role)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Requires one of roles {role_names}, but you are '{user_role}'.",
            )
        return context

    return role_checker
