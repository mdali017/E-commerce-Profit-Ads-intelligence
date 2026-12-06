from datetime import datetime
from typing import Any, Dict, Optional
from fastapi import Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import TenantContext, get_tenant_context
from app.modules.workspaces.models import (
    Membership,
    PLAN_TIER_DEFAULTS,
    PlanTier,
    Tenant,
)


def resolve_tenant_limits(tenant: Optional[Tenant]) -> Dict[str, Any]:
    """Merges plan tier defaults with any tenant-specific custom quota/feature overrides."""
    tier = (tenant.plan_tier if tenant and tenant.plan_tier else PlanTier.FREE.value)
    defaults = dict(PLAN_TIER_DEFAULTS.get(tier, PLAN_TIER_DEFAULTS[PlanTier.FREE.value]))
    if tenant and isinstance(tenant.limits, dict):
        defaults.update(tenant.limits)
    return defaults


def is_feature_enabled(tenant: Optional[Tenant], feature_key: str) -> bool:
    """Checks whether a boolean feature flag is enabled for the workspace."""
    limits = resolve_tenant_limits(tenant)
    val = limits.get(feature_key, True)
    return bool(val)


def require_feature(feature_key: str, feature_label: str):
    """
    FastAPI dependency factory enforcing workspace plan feature flags.
    Example: Depends(require_feature("ai_briefing_enabled", "AI Business Analyst"))
    """
    async def feature_checker(
        context: TenantContext = Depends(get_tenant_context),
    ) -> TenantContext:
        if not is_feature_enabled(context.tenant, feature_key):
            tier = getattr(context.tenant, "plan_tier", PlanTier.FREE.value)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Feature '{feature_label}' is not enabled on your current '{tier}' plan. "
                    "Upgrade your workspace plan or contact platform support."
                ),
            )
        return context

    return feature_checker


async def enforce_monthly_order_quota(db: AsyncSession, tenant_id: str) -> None:
    """
    Enforces `max_orders_per_month` quota prior to creating a new order.
    Should be invoked after idempotency checks so duplicate webhook retries never fail.
    """
    from app.modules.orders.models import Order

    tenant = (await db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalars().first()
    if not tenant:
        return

    limits = resolve_tenant_limits(tenant)
    max_orders = limits.get("max_orders_per_month")
    if max_orders is None or int(max_orders) <= 0:
        return

    month_start = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    current_count = int(
        (
            await db.execute(
                select(func.count(Order.id)).where(
                    Order.tenant_id == tenant_id,
                    Order.order_date >= month_start,
                )
            )
        ).scalar()
        or 0
    )

    if current_count >= int(max_orders):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Monthly order quota reached ({current_count}/{int(max_orders)}) on your "
                f"'{tenant.plan_tier}' plan. Upgrade your workspace plan to ingest more orders."
            ),
        )


async def enforce_team_member_quota(db: AsyncSession, tenant_id: str) -> None:
    """Enforces `max_team_members` quota prior to adding a workspace member."""
    tenant = (await db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalars().first()
    if not tenant:
        return

    limits = resolve_tenant_limits(tenant)
    max_members = limits.get("max_team_members")
    if max_members is None or int(max_members) <= 0:
        return

    current_count = int(
        (
            await db.execute(
                select(func.count(Membership.id)).where(Membership.tenant_id == tenant_id)
            )
        ).scalar()
        or 0
    )

    if current_count >= int(max_members):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Team member seat limit reached ({current_count}/{int(max_members)}) on your "
                f"'{tenant.plan_tier}' plan. Upgrade your workspace plan to invite more team members."
            ),
        )
