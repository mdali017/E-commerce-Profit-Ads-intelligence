import time
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List
from fastapi import HTTPException, status
from sqlalchemy import select, func, desc, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import engine
from app.core.redis import ping_redis, get_redis_client, _in_memory_cache
from app.core.queue import job_manager, TaskStatus
from app.core.security import create_access_token
from app.modules.auth.models import User
from app.modules.workspaces.models import (
    Tenant,
    Membership,
    UserRole,
    TenantStatus,
    PlanTier,
    PLAN_TIER_DEFAULTS,
)
from app.modules.orders.models import Order, OrderStatus
from app.modules.products.models import Product
from app.modules.ads.models import MetaAdAccount, MetaDailyInsight
from app.modules.couriers.models import CourierCredential, CourierShipment, CourierProvider
from app.modules.couriers.polling import poll_active_shipments
from app.modules.couriers.tasks import refresh_expiring_pathao_tokens
from app.modules.crm.models import Customer, SMSGatewayCredential, SMSMessageLog
from app.modules.superadmin.models import AdminAuditLog, PlatformAnnouncement
from app.modules.superadmin.schemas import (
    PlatformOverviewResponse,
    DailyPlatformTrendPoint,
    TopWorkspaceItem,
    PaginatedTenantsResponse,
    AdminTenantListItem,
    TenantIntegrationSummary,
    AdminTenantDetailResponse,
    TenantMemberInfo,
    TenantCourierHealthItem,
    TenantMetaHealthItem,
    TenantSMSHealthItem,
    ImpersonationResponse,
    PaginatedUsersResponse,
    AdminUserListItem,
    UserMembershipBrief,
    SystemHealthResponse,
    SystemJobItem,
    CourierTokenAlertItem,
    MetaSyncAlertItem,
    SystemSyncResponse,
    PaginatedAuditLogsResponse,
    AuditLogItem,
    AnnouncementCreateRequest,
    AnnouncementUpdateRequest,
    AnnouncementResponse,
)

VALID_TENANT_STATUSES = {s.value for s in TenantStatus}
VALID_PLAN_TIERS = {p.value for p in PlanTier}
VALID_ANNOUNCEMENT_SEVERITIES = {"info", "warning", "critical", "success"}


def _enum_str(val: Any) -> str:
    return val.value if hasattr(val, "value") else str(val)


def _resolve_limits(plan_tier: str, raw_limits: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    defaults = dict(PLAN_TIER_DEFAULTS.get(plan_tier, PLAN_TIER_DEFAULTS[PlanTier.FREE.value]))
    if raw_limits and isinstance(raw_limits, dict):
        defaults.update(raw_limits)
    return defaults


class SuperAdminService:
    """
    Platform Control Plane service for tenant governance, user moderation,
    read-only impersonation, system ops diagnostics, audit trails, and announcements.
    """

    @staticmethod
    async def record_audit_log(
        db: AsyncSession,
        actor: User,
        action: str,
        target_type: str,
        target_id: Optional[str] = None,
        target_label: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        ip_address: Optional[str] = None,
    ) -> AdminAuditLog:
        log = AdminAuditLog(
            actor_user_id=actor.id,
            actor_email=actor.email,
            action=action,
            target_type=target_type,
            target_id=target_id,
            target_label=target_label,
            details=details or {},
            ip_address=ip_address,
        )
        db.add(log)
        return log

    # -----------------------------------------------------------------------
    # 1. Platform Overview
    # -----------------------------------------------------------------------
    @classmethod
    async def get_platform_overview(cls, db: AsyncSession) -> PlatformOverviewResponse:
        now = datetime.utcnow()
        today_start = datetime(now.year, now.month, now.day)
        seven_days_ago = now - timedelta(days=7)
        fourteen_days_start = datetime(now.year, now.month, now.day) - timedelta(days=13)

        # Tenants summary
        tenants = (await db.execute(select(Tenant))).scalars().all()
        total_tenants = len(tenants)
        active_tenants = sum(1 for t in tenants if t.status == TenantStatus.ACTIVE.value)
        trial_tenants = sum(1 for t in tenants if t.status == TenantStatus.TRIAL.value)
        suspended_tenants = sum(1 for t in tenants if t.status == TenantStatus.SUSPENDED.value)
        new_tenants_last_7d = sum(1 for t in tenants if t.created_at and t.created_at >= seven_days_ago)

        tenants_by_plan: Dict[str, int] = {p.value: 0 for p in PlanTier}
        for t in tenants:
            tier = t.plan_tier or PlanTier.FREE.value
            tenants_by_plan[tier] = tenants_by_plan.get(tier, 0) + 1

        # Users summary
        users = (await db.execute(select(User))).scalars().all()
        total_users = len(users)
        active_users = sum(1 for u in users if u.is_active)
        superusers_count = sum(1 for u in users if u.is_superuser)
        new_users_last_7d = sum(1 for u in users if u.created_at and u.created_at >= seven_days_ago)

        # Orders & GMV aggregates
        total_orders = (await db.execute(select(func.count(Order.id)))).scalar() or 0
        orders_last_7d = (
            await db.execute(select(func.count(Order.id)).where(Order.created_at >= seven_days_ago))
        ).scalar() or 0
        orders_today = (
            await db.execute(select(func.count(Order.id)).where(Order.order_date >= today_start))
        ).scalar() or 0
        total_gmv = float(
            (await db.execute(select(func.coalesce(func.sum(Order.total_amount), 0)))).scalar() or 0
        )
        delivered_gmv = float(
            (
                await db.execute(
                    select(func.coalesce(func.sum(Order.total_amount), 0)).where(
                        Order.status == OrderStatus.DELIVERED.value
                    )
                )
            ).scalar()
            or 0
        )

        # Ad spend & Meta accounts
        total_ad_spend_tracked = float(
            (await db.execute(select(func.coalesce(func.sum(MetaDailyInsight.spend), 0)))).scalar() or 0
        )
        active_meta_accounts = (
            await db.execute(
                select(func.count(MetaAdAccount.id)).where(MetaAdAccount.is_active == True)
            )
        ).scalar() or 0

        # Couriers & Shipments
        active_creds = (
            await db.execute(select(CourierCredential).where(CourierCredential.is_active == True))
        ).scalars().all()
        active_courier_integrations = len(active_creds)
        courier_providers_breakdown: Dict[str, int] = {}
        expiring_threshold = now + timedelta(hours=24)
        expiring_pathao_tokens = 0
        for c in active_creds:
            prov = _enum_str(c.provider)
            courier_providers_breakdown[prov] = courier_providers_breakdown.get(prov, 0) + 1
            if prov == CourierProvider.PATHAO.value and c.token_expires_at and c.token_expires_at <= expiring_threshold:
                expiring_pathao_tokens += 1

        total_shipments = (await db.execute(select(func.count(CourierShipment.id)))).scalar() or 0

        # SMS
        active_sms_gateways = (
            await db.execute(
                select(func.count(SMSGatewayCredential.id)).where(SMSGatewayCredential.is_active == True)
            )
        ).scalar() or 0
        total_sms_sent = (
            await db.execute(select(func.coalesce(func.sum(SMSMessageLog.sms_count), 0)))
        ).scalar() or 0

        # 14-day daily trend (dialect-agnostic Python bucketing)
        trend_map: Dict[str, Dict[str, Any]] = {}
        for i in range(14):
            d_str = (fourteen_days_start + timedelta(days=i)).strftime("%Y-%m-%d")
            trend_map[d_str] = {"new_tenants": 0, "orders_count": 0, "gmv": 0.0}

        for t in tenants:
            if t.created_at and t.created_at >= fourteen_days_start:
                d_str = t.created_at.strftime("%Y-%m-%d")
                if d_str in trend_map:
                    trend_map[d_str]["new_tenants"] += 1

        recent_orders_rows = (
            await db.execute(
                select(Order.order_date, Order.total_amount).where(
                    Order.order_date >= fourteen_days_start
                )
            )
        ).all()
        for o_date, o_amt in recent_orders_rows:
            if o_date:
                d_str = o_date.strftime("%Y-%m-%d")
                if d_str in trend_map:
                    trend_map[d_str]["orders_count"] += 1
                    trend_map[d_str]["gmv"] += float(o_amt or 0)

        daily_trend = [
            DailyPlatformTrendPoint(
                date=d_str,
                new_tenants=vals["new_tenants"],
                orders_count=vals["orders_count"],
                gmv=round(vals["gmv"], 2),
            )
            for d_str, vals in trend_map.items()
        ]

        # Top 5 Workspaces by GMV / Orders
        order_agg_rows = (
            await db.execute(
                select(
                    Order.tenant_id,
                    func.count(Order.id).label("orders_count"),
                    func.coalesce(func.sum(Order.total_amount), 0).label("total_gmv"),
                ).group_by(Order.tenant_id)
            )
        ).all()
        order_agg = {
            r.tenant_id: (int(r.orders_count or 0), float(r.total_gmv or 0))
            for r in order_agg_rows
        }

        mem_agg_rows = (
            await db.execute(
                select(
                    Membership.tenant_id,
                    func.count(Membership.id).label("members_count"),
                ).group_by(Membership.tenant_id)
            )
        ).all()
        mem_agg = {r.tenant_id: int(r.members_count or 0) for r in mem_agg_rows}

        top_workspaces = sorted(
            [
                TopWorkspaceItem(
                    tenant_id=t.id,
                    name=t.name,
                    slug=t.slug,
                    plan_tier=t.plan_tier or PlanTier.FREE.value,
                    status=t.status or TenantStatus.ACTIVE.value,
                    orders_count=order_agg.get(t.id, (0, 0.0))[0],
                    total_gmv=round(order_agg.get(t.id, (0, 0.0))[1], 2),
                    members_count=mem_agg.get(t.id, 0),
                )
                for t in tenants
            ],
            key=lambda x: (x.total_gmv, x.orders_count),
            reverse=True,
        )[:5]

        return PlatformOverviewResponse(
            total_tenants=total_tenants,
            active_tenants=active_tenants,
            trial_tenants=trial_tenants,
            suspended_tenants=suspended_tenants,
            new_tenants_last_7d=new_tenants_last_7d,
            tenants_by_plan=tenants_by_plan,
            total_users=total_users,
            active_users=active_users,
            superusers_count=superusers_count,
            new_users_last_7d=new_users_last_7d,
            total_orders=int(total_orders),
            orders_last_7d=int(orders_last_7d),
            orders_today=int(orders_today),
            total_gmv=round(total_gmv, 2),
            delivered_gmv=round(delivered_gmv, 2),
            total_ad_spend_tracked=round(total_ad_spend_tracked, 2),
            total_sms_sent=int(total_sms_sent),
            active_meta_accounts=int(active_meta_accounts),
            active_courier_integrations=active_courier_integrations,
            courier_providers_breakdown=courier_providers_breakdown,
            total_shipments=int(total_shipments),
            active_sms_gateways=int(active_sms_gateways),
            expiring_pathao_tokens=expiring_pathao_tokens,
            daily_trend=daily_trend,
            top_workspaces=top_workspaces,
        )

    # -----------------------------------------------------------------------
    # 2. Tenant Governance
    # -----------------------------------------------------------------------
    @classmethod
    async def list_tenants(
        cls,
        db: AsyncSession,
        search: Optional[str] = None,
        status_filter: Optional[str] = None,
        plan_filter: Optional[str] = None,
        page: int = 1,
        limit: int = 20,
    ) -> PaginatedTenantsResponse:
        conditions = []
        if status_filter and status_filter != "all":
            conditions.append(Tenant.status == status_filter)
        if plan_filter and plan_filter != "all":
            conditions.append(Tenant.plan_tier == plan_filter)
        if search and search.strip():
            q = f"%{search.strip()}%"
            # Match tenant name/slug or owner/member email
            matching_user_tenant_ids = select(Membership.tenant_id).join(
                User, Membership.user_id == User.id
            ).where(or_(User.email.ilike(q), User.full_name.ilike(q)))
            conditions.append(
                or_(
                    Tenant.name.ilike(q),
                    Tenant.slug.ilike(q),
                    Tenant.id.in_(matching_user_tenant_ids),
                )
            )

        base_stmt = select(Tenant)
        count_stmt = select(func.count(Tenant.id))
        if conditions:
            base_stmt = base_stmt.where(and_(*conditions))
            count_stmt = count_stmt.where(and_(*conditions))

        total = int((await db.execute(count_stmt)).scalar() or 0)
        offset = (page - 1) * limit
        tenants = (
            await db.execute(
                base_stmt.order_by(desc(Tenant.created_at)).offset(offset).limit(limit)
            )
        ).scalars().all()

        if not tenants:
            return PaginatedTenantsResponse(items=[], total=total, page=page, limit=limit)

        tenant_ids = [t.id for t in tenants]
        month_start = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        # Members & owners
        mem_rows = (
            await db.execute(
                select(Membership, User)
                .join(User, Membership.user_id == User.id)
                .where(Membership.tenant_id.in_(tenant_ids))
                .order_by(Membership.created_at.asc())
            )
        ).all()
        members_by_tenant: Dict[str, int] = {}
        owner_by_tenant: Dict[str, tuple] = {}
        for mem, usr in mem_rows:
            members_by_tenant[mem.tenant_id] = members_by_tenant.get(mem.tenant_id, 0) + 1
            role_str = _enum_str(mem.role)
            if mem.tenant_id not in owner_by_tenant or role_str == UserRole.OWNER.value:
                owner_by_tenant[mem.tenant_id] = (usr.email, usr.full_name)

        # Orders count & GMV
        order_rows = (
            await db.execute(
                select(
                    Order.tenant_id,
                    func.count(Order.id).label("cnt"),
                    func.coalesce(func.sum(Order.total_amount), 0).label("gmv"),
                )
                .where(Order.tenant_id.in_(tenant_ids))
                .group_by(Order.tenant_id)
            )
        ).all()
        orders_map = {r.tenant_id: (int(r.cnt or 0), float(r.gmv or 0)) for r in order_rows}

        # Orders this month
        month_rows = (
            await db.execute(
                select(Order.tenant_id, func.count(Order.id).label("cnt"))
                .where(Order.tenant_id.in_(tenant_ids), Order.order_date >= month_start)
                .group_by(Order.tenant_id)
            )
        ).all()
        month_map = {r.tenant_id: int(r.cnt or 0) for r in month_rows}

        # Sources per tenant
        source_rows = (
            await db.execute(
                select(Order.tenant_id, Order.source)
                .where(Order.tenant_id.in_(tenant_ids))
                .distinct()
            )
        ).all()
        sources_map: Dict[str, List[str]] = {}
        for tid, src in source_rows:
            if src:
                sources_map.setdefault(tid, []).append(str(src))

        # Meta ads active
        meta_rows = (
            await db.execute(
                select(MetaAdAccount.tenant_id)
                .where(MetaAdAccount.tenant_id.in_(tenant_ids), MetaAdAccount.is_active == True)
                .distinct()
            )
        ).all()
        meta_set = {r[0] for r in meta_rows}

        # Couriers active
        courier_rows = (
            await db.execute(
                select(CourierCredential.tenant_id, CourierCredential.provider)
                .where(CourierCredential.tenant_id.in_(tenant_ids), CourierCredential.is_active == True)
            )
        ).all()
        couriers_map: Dict[str, List[str]] = {}
        for tid, prov in courier_rows:
            p_str = _enum_str(prov)
            lst = couriers_map.setdefault(tid, [])
            if p_str not in lst:
                lst.append(p_str)

        # SMS active
        sms_rows = (
            await db.execute(
                select(SMSGatewayCredential.tenant_id)
                .where(SMSGatewayCredential.tenant_id.in_(tenant_ids), SMSGatewayCredential.is_active == True)
                .distinct()
            )
        ).all()
        sms_set = {r[0] for r in sms_rows}

        items: List[AdminTenantListItem] = []
        for t in tenants:
            owner_email, owner_name = owner_by_tenant.get(t.id, (None, None))
            ord_cnt, gmv = orders_map.get(t.id, (0, 0.0))
            c_provs = couriers_map.get(t.id, [])
            items.append(
                AdminTenantListItem(
                    id=t.id,
                    name=t.name,
                    slug=t.slug,
                    currency=t.currency,
                    timezone=t.timezone,
                    status=t.status or TenantStatus.ACTIVE.value,
                    plan_tier=t.plan_tier or PlanTier.FREE.value,
                    limits=_resolve_limits(t.plan_tier or PlanTier.FREE.value, t.limits),
                    suspended_reason=t.suspended_reason,
                    suspended_at=t.suspended_at,
                    owner_email=owner_email,
                    owner_name=owner_name,
                    members_count=members_by_tenant.get(t.id, 0),
                    orders_count=ord_cnt,
                    orders_this_month=month_map.get(t.id, 0),
                    total_gmv=round(gmv, 2),
                    integrations=TenantIntegrationSummary(
                        has_meta_ads=t.id in meta_set,
                        has_courier=len(c_provs) > 0,
                        courier_providers=c_provs,
                        has_sms_gateway=t.id in sms_set,
                        order_sources=sources_map.get(t.id, []),
                    ),
                    created_at=t.created_at,
                )
            )

        return PaginatedTenantsResponse(items=items, total=total, page=page, limit=limit)

    @classmethod
    async def get_tenant_detail(cls, db: AsyncSession, tenant_id: str) -> AdminTenantDetailResponse:
        t = (await db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalars().first()
        if not t:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")

        month_start = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        # Members
        mem_rows = (
            await db.execute(
                select(Membership, User)
                .join(User, Membership.user_id == User.id)
                .where(Membership.tenant_id == tenant_id)
                .order_by(Membership.created_at.asc())
            )
        ).all()
        members = [
            TenantMemberInfo(
                membership_id=m.id,
                user_id=u.id,
                email=u.email,
                full_name=u.full_name,
                role=_enum_str(m.role),
                is_active=u.is_active,
                is_superuser=u.is_superuser,
                joined_at=m.created_at,
            )
            for m, u in mem_rows
        ]

        # Counts & metrics
        products_count = int(
            (await db.execute(select(func.count(Product.id)).where(Product.tenant_id == tenant_id))).scalar() or 0
        )
        customers_count = int(
            (await db.execute(select(func.count(Customer.id)).where(Customer.tenant_id == tenant_id))).scalar() or 0
        )
        orders_count = int(
            (await db.execute(select(func.count(Order.id)).where(Order.tenant_id == tenant_id))).scalar() or 0
        )
        orders_this_month = int(
            (
                await db.execute(
                    select(func.count(Order.id)).where(
                        Order.tenant_id == tenant_id, Order.order_date >= month_start
                    )
                )
            ).scalar()
            or 0
        )
        shipments_count = int(
            (
                await db.execute(
                    select(func.count(CourierShipment.id)).where(CourierShipment.tenant_id == tenant_id)
                )
            ).scalar()
            or 0
        )
        total_gmv = float(
            (
                await db.execute(
                    select(func.coalesce(func.sum(Order.total_amount), 0)).where(Order.tenant_id == tenant_id)
                )
            ).scalar()
            or 0
        )
        delivered_gmv = float(
            (
                await db.execute(
                    select(func.coalesce(func.sum(Order.total_amount), 0)).where(
                        Order.tenant_id == tenant_id, Order.status == OrderStatus.DELIVERED.value
                    )
                )
            ).scalar()
            or 0
        )
        total_ad_spend = float(
            (
                await db.execute(
                    select(func.coalesce(func.sum(MetaDailyInsight.spend), 0)).where(
                        MetaDailyInsight.tenant_id == tenant_id
                    )
                )
            ).scalar()
            or 0
        )
        total_sms_sent = int(
            (
                await db.execute(
                    select(func.coalesce(func.sum(SMSMessageLog.sms_count), 0)).where(
                        SMSMessageLog.tenant_id == tenant_id
                    )
                )
            ).scalar()
            or 0
        )
        source_rows = (
            await db.execute(select(Order.source).where(Order.tenant_id == tenant_id).distinct())
        ).all()
        order_sources = [str(r[0]) for r in source_rows if r[0]]

        # Masked integration metadata (NEVER return secret keys or access tokens)
        courier_rows = (
            await db.execute(select(CourierCredential).where(CourierCredential.tenant_id == tenant_id))
        ).scalars().all()
        courier_integrations = [
            TenantCourierHealthItem(
                provider=_enum_str(c.provider),
                is_active=c.is_active,
                is_default=c.is_default,
                is_sandbox=c.is_sandbox,
                token_expires_at=c.token_expires_at,
                updated_at=c.updated_at,
            )
            for c in courier_rows
        ]

        meta_rows = (
            await db.execute(select(MetaAdAccount).where(MetaAdAccount.tenant_id == tenant_id))
        ).scalars().all()
        meta_integrations = [
            TenantMetaHealthItem(
                account_id=m.account_id,
                name=m.name,
                currency=m.currency,
                is_active=m.is_active,
                last_synced_at=m.last_synced_at,
            )
            for m in meta_rows
        ]

        sms_rows = (
            await db.execute(select(SMSGatewayCredential).where(SMSGatewayCredential.tenant_id == tenant_id))
        ).scalars().all()
        sms_integrations = [
            TenantSMSHealthItem(
                provider=s.provider,
                sender_id=s.sender_id,
                is_active=s.is_active,
                remaining_balance=float(s.remaining_balance or 0),
            )
            for s in sms_rows
        ]

        return AdminTenantDetailResponse(
            id=t.id,
            name=t.name,
            slug=t.slug,
            currency=t.currency,
            timezone=t.timezone,
            date_basis=t.date_basis,
            status=t.status or TenantStatus.ACTIVE.value,
            plan_tier=t.plan_tier or PlanTier.FREE.value,
            limits=_resolve_limits(t.plan_tier or PlanTier.FREE.value, t.limits),
            suspended_reason=t.suspended_reason,
            suspended_at=t.suspended_at,
            created_at=t.created_at,
            updated_at=t.updated_at,
            members_count=len(members),
            products_count=products_count,
            customers_count=customers_count,
            orders_count=orders_count,
            orders_this_month=orders_this_month,
            shipments_count=shipments_count,
            total_gmv=round(total_gmv, 2),
            delivered_gmv=round(delivered_gmv, 2),
            total_ad_spend=round(total_ad_spend, 2),
            total_sms_sent=total_sms_sent,
            order_sources=order_sources,
            members=members,
            courier_integrations=courier_integrations,
            meta_integrations=meta_integrations,
            sms_integrations=sms_integrations,
        )

    @classmethod
    async def update_tenant_status(
        cls,
        db: AsyncSession,
        actor: User,
        tenant_id: str,
        new_status: str,
        reason: Optional[str],
        ip_address: Optional[str],
    ) -> AdminTenantDetailResponse:
        status_norm = new_status.lower().strip()
        if status_norm not in VALID_TENANT_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status '{new_status}'. Must be one of {sorted(VALID_TENANT_STATUSES)}.",
            )

        t = (await db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalars().first()
        if not t:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")

        old_status = t.status
        t.status = status_norm
        if status_norm == TenantStatus.SUSPENDED.value:
            t.suspended_at = datetime.utcnow()
            t.suspended_reason = reason or "Suspended by platform administrator"
        else:
            t.suspended_at = None
            t.suspended_reason = None

        await cls.record_audit_log(
            db=db,
            actor=actor,
            action="TENANT_STATUS_UPDATED",
            target_type="tenant",
            target_id=t.id,
            target_label=f"{t.name} ({t.slug})",
            details={"old_status": old_status, "new_status": status_norm, "reason": reason},
            ip_address=ip_address,
        )
        await db.commit()
        return await cls.get_tenant_detail(db, tenant_id)

    @classmethod
    async def update_tenant_plan(
        cls,
        db: AsyncSession,
        actor: User,
        tenant_id: str,
        plan_tier: str,
        limits: Optional[Dict[str, Any]],
        apply_tier_defaults: bool,
        ip_address: Optional[str],
    ) -> AdminTenantDetailResponse:
        tier_norm = plan_tier.lower().strip()
        if tier_norm not in VALID_PLAN_TIERS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid plan_tier '{plan_tier}'. Must be one of {sorted(VALID_PLAN_TIERS)}.",
            )

        t = (await db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalars().first()
        if not t:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")

        old_plan = t.plan_tier
        old_limits = t.limits

        new_limits = dict(PLAN_TIER_DEFAULTS[tier_norm]) if apply_tier_defaults else _resolve_limits(tier_norm, t.limits)
        if limits and isinstance(limits, dict):
            new_limits.update(limits)

        t.plan_tier = tier_norm
        t.limits = new_limits

        await cls.record_audit_log(
            db=db,
            actor=actor,
            action="TENANT_PLAN_UPDATED",
            target_type="tenant",
            target_id=t.id,
            target_label=f"{t.name} ({t.slug})",
            details={
                "old_plan_tier": old_plan,
                "new_plan_tier": tier_norm,
                "old_limits": old_limits,
                "new_limits": new_limits,
            },
            ip_address=ip_address,
        )
        await db.commit()
        return await cls.get_tenant_detail(db, tenant_id)

    @classmethod
    async def start_impersonation(
        cls,
        db: AsyncSession,
        actor: User,
        tenant_id: str,
        ip_address: Optional[str],
    ) -> ImpersonationResponse:
        t = (await db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalars().first()
        if not t:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")

        expires_minutes = 30
        token = create_access_token(
            subject=actor.id,
            expires_delta=timedelta(minutes=expires_minutes),
            extra_claims={
                "token_type": "impersonation",
                "impersonated_by": actor.id,
                "impersonated_tenant_id": t.id,
                "read_only": True,
            },
        )

        await cls.record_audit_log(
            db=db,
            actor=actor,
            action="IMPERSONATION_STARTED",
            target_type="tenant",
            target_id=t.id,
            target_label=f"{t.name} ({t.slug})",
            details={"mode": "read_only", "expires_in_minutes": expires_minutes},
            ip_address=ip_address,
        )
        await db.commit()

        return ImpersonationResponse(
            access_token=token,
            token_type="bearer",
            expires_in_minutes=expires_minutes,
            read_only=True,
            tenant_id=t.id,
            tenant_name=t.name,
            tenant_slug=t.slug,
            tenant_status=t.status or TenantStatus.ACTIVE.value,
            plan_tier=t.plan_tier or PlanTier.FREE.value,
        )

    # -----------------------------------------------------------------------
    # 3. User Governance
    # -----------------------------------------------------------------------
    @classmethod
    async def list_users(
        cls,
        db: AsyncSession,
        search: Optional[str] = None,
        is_active: Optional[bool] = None,
        is_superuser: Optional[bool] = None,
        page: int = 1,
        limit: int = 20,
    ) -> PaginatedUsersResponse:
        conditions = []
        if is_active is not None:
            conditions.append(User.is_active == is_active)
        if is_superuser is not None:
            conditions.append(User.is_superuser == is_superuser)
        if search and search.strip():
            q = f"%{search.strip()}%"
            conditions.append(
                or_(
                    User.email.ilike(q),
                    User.full_name.ilike(q),
                    User.phone_number.ilike(q),
                )
            )

        stmt = select(User)
        count_stmt = select(func.count(User.id))
        if conditions:
            stmt = stmt.where(and_(*conditions))
            count_stmt = count_stmt.where(and_(*conditions))

        total = int((await db.execute(count_stmt)).scalar() or 0)
        offset = (page - 1) * limit
        users = (
            await db.execute(stmt.order_by(desc(User.created_at)).offset(offset).limit(limit))
        ).scalars().all()

        if not users:
            return PaginatedUsersResponse(items=[], total=total, page=page, limit=limit)

        user_ids = [u.id for u in users]
        mem_rows = (
            await db.execute(
                select(Membership, Tenant)
                .join(Tenant, Membership.tenant_id == Tenant.id)
                .where(Membership.user_id.in_(user_ids))
            )
        ).all()
        mem_map: Dict[str, List[UserMembershipBrief]] = {}
        for m, t in mem_rows:
            mem_map.setdefault(m.user_id, []).append(
                UserMembershipBrief(
                    tenant_id=t.id,
                    tenant_name=t.name,
                    tenant_status=t.status or TenantStatus.ACTIVE.value,
                    role=_enum_str(m.role),
                )
            )

        items = [
            AdminUserListItem(
                id=u.id,
                email=u.email,
                full_name=u.full_name,
                phone_number=u.phone_number,
                is_active=u.is_active,
                is_superuser=u.is_superuser,
                workspaces_count=len(mem_map.get(u.id, [])),
                memberships=mem_map.get(u.id, []),
                created_at=u.created_at,
            )
            for u in users
        ]
        return PaginatedUsersResponse(items=items, total=total, page=page, limit=limit)

    @classmethod
    async def update_user_status(
        cls,
        db: AsyncSession,
        actor: User,
        user_id: str,
        is_active: bool,
        reason: Optional[str],
        ip_address: Optional[str],
    ) -> AdminUserListItem:
        if user_id == actor.id and not is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You cannot deactivate your own Super Admin account.",
            )

        target = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
        if not target:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

        old_active = target.is_active
        target.is_active = is_active

        await cls.record_audit_log(
            db=db,
            actor=actor,
            action="USER_STATUS_UPDATED",
            target_type="user",
            target_id=target.id,
            target_label=target.email,
            details={"old_is_active": old_active, "new_is_active": is_active, "reason": reason},
            ip_address=ip_address,
        )
        await db.commit()
        res = await cls.list_users(db, search=target.email, page=1, limit=5)
        for u in res.items:
            if u.id == target.id:
                return u
        return AdminUserListItem(
            id=target.id,
            email=target.email,
            full_name=target.full_name,
            phone_number=target.phone_number,
            is_active=target.is_active,
            is_superuser=target.is_superuser,
            created_at=target.created_at,
        )

    @classmethod
    async def toggle_user_superuser(
        cls,
        db: AsyncSession,
        actor: User,
        user_id: str,
        is_superuser: bool,
        reason: Optional[str],
        ip_address: Optional[str],
    ) -> AdminUserListItem:
        if user_id == actor.id and not is_superuser:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You cannot revoke your own Super Admin privileges.",
            )

        target = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
        if not target:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

        old_super = target.is_superuser
        target.is_superuser = is_superuser

        await cls.record_audit_log(
            db=db,
            actor=actor,
            action="USER_SUPERUSER_TOGGLED",
            target_type="user",
            target_id=target.id,
            target_label=target.email,
            details={"old_is_superuser": old_super, "new_is_superuser": is_superuser, "reason": reason},
            ip_address=ip_address,
        )
        await db.commit()
        res = await cls.list_users(db, search=target.email, page=1, limit=5)
        for u in res.items:
            if u.id == target.id:
                return u
        return AdminUserListItem(
            id=target.id,
            email=target.email,
            full_name=target.full_name,
            phone_number=target.phone_number,
            is_active=target.is_active,
            is_superuser=target.is_superuser,
            created_at=target.created_at,
        )

    # -----------------------------------------------------------------------
    # 4. System Health & Ops
    # -----------------------------------------------------------------------
    @classmethod
    async def get_system_health(cls, db: AsyncSession) -> SystemHealthResponse:
        from sqlalchemy import text

        t0 = time.perf_counter()
        db_status = "connected"
        try:
            res = await db.execute(text("SELECT 1"))
            if res.scalar() != 1:
                db_status = "unexpected_result"
        except Exception as exc:
            db_status = f"error: {exc}"
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)

        redis_client = get_redis_client()
        if redis_client:
            redis_ok = await ping_redis()
            redis_status = "connected" if redis_ok else "unreachable"
            redis_mode = "upstash_rest"
        else:
            redis_status = "fallback_active"
            redis_mode = "in_memory_l1"

        # Tenant name lookup
        tenants_map = {
            r[0]: r[1] for r in (await db.execute(select(Tenant.id, Tenant.name))).all()
        }

        now = datetime.utcnow()
        soon_threshold = now + timedelta(hours=24)

        active_couriers = (
            await db.execute(select(CourierCredential).where(CourierCredential.is_active == True))
        ).scalars().all()
        courier_breakdown: Dict[str, int] = {}
        expiring_pathao_tokens: List[CourierTokenAlertItem] = []

        for c in active_couriers:
            prov = _enum_str(c.provider)
            courier_breakdown[prov] = courier_breakdown.get(prov, 0) + 1
            if prov == CourierProvider.PATHAO.value:
                if not c.token_expires_at:
                    t_status = "missing"
                elif c.token_expires_at <= now:
                    t_status = "expired"
                elif c.token_expires_at <= soon_threshold:
                    t_status = "expiring_soon"
                else:
                    t_status = "valid"

                if t_status != "valid":
                    expiring_pathao_tokens.append(
                        CourierTokenAlertItem(
                            tenant_id=c.tenant_id,
                            tenant_name=tenants_map.get(c.tenant_id, "Unknown"),
                            provider=prov,
                            is_sandbox=c.is_sandbox,
                            token_expires_at=c.token_expires_at,
                            status=t_status,
                        )
                    )

        # Meta Ads sync freshness (>24h stale or never synced)
        stale_threshold = now - timedelta(hours=24)
        meta_rows = (
            await db.execute(select(MetaAdAccount).where(MetaAdAccount.is_active == True))
        ).scalars().all()
        stale_meta_accounts: List[MetaSyncAlertItem] = []
        for m in meta_rows:
            if not m.last_synced_at:
                m_status = "never_synced"
            elif m.last_synced_at < stale_threshold:
                m_status = "stale"
            else:
                m_status = "healthy"
            if m_status != "healthy":
                stale_meta_accounts.append(
                    MetaSyncAlertItem(
                        tenant_id=m.tenant_id,
                        tenant_name=tenants_map.get(m.tenant_id, "Unknown"),
                        account_id=m.account_id,
                        name=m.name,
                        last_synced_at=m.last_synced_at,
                        status=m_status,
                    )
                )

        # Recent L1 in-memory background jobs
        import json as _json

        recent_jobs: List[SystemJobItem] = []
        for k, (exp_ts, val_str) in list(_in_memory_cache.items()):
            if k.startswith("job:") and exp_ts > time.time():
                try:
                    data = _json.loads(val_str) if isinstance(val_str, str) else val_str
                    if isinstance(data, dict) and "job_id" in data:
                        recent_jobs.append(
                            SystemJobItem(
                                job_id=data["job_id"],
                                type=data.get("type", "unknown"),
                                status=data.get("status", "unknown"),
                                progress=int(data.get("progress", 0)),
                                created_at=str(data.get("created_at", "")),
                                updated_at=str(data.get("updated_at", "")),
                                result=data.get("result"),
                                error=data.get("error"),
                            )
                        )
                except Exception:
                    continue
        recent_jobs.sort(key=lambda j: j.updated_at, reverse=True)

        return SystemHealthResponse(
            environment=settings.ENVIRONMENT,
            database_status=db_status,
            database_dialect=engine.dialect.name,
            database_latency_ms=latency_ms,
            redis_status=redis_status,
            redis_mode=redis_mode,
            total_active_couriers=len(active_couriers),
            courier_breakdown=courier_breakdown,
            expiring_pathao_tokens=expiring_pathao_tokens,
            stale_meta_accounts=stale_meta_accounts,
            recent_jobs=recent_jobs[:15],
        )

    @classmethod
    async def trigger_system_courier_sync(
        cls,
        db: AsyncSession,
        actor: User,
        sync_type: str,
        ip_address: Optional[str],
    ) -> SystemSyncResponse:
        sync_norm = sync_type.lower().strip()
        if sync_norm not in ("ecourier_poll", "pathao_refresh"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="sync_type must be 'ecourier_poll' or 'pathao_refresh'",
            )

        job_id = await job_manager.create_job(
            job_type=f"superadmin_{sync_norm}",
            metadata={"triggered_by": actor.email},
        )
        await job_manager.update_job(job_id, status=TaskStatus.RUNNING, progress=25)

        try:
            if sync_norm == "ecourier_poll":
                summary = await poll_active_shipments(db, provider=CourierProvider.ECOURIER)
            else:
                refreshed = await refresh_expiring_pathao_tokens()
                summary = {"pathao_tokens_refreshed": refreshed}

            await job_manager.update_job(
                job_id, status=TaskStatus.COMPLETED, progress=100, result=summary
            )
            await cls.record_audit_log(
                db=db,
                actor=actor,
                action="SYSTEM_JOB_TRIGGERED",
                target_type="system",
                target_id=job_id,
                target_label=sync_norm,
                details=summary,
                ip_address=ip_address,
            )
            await db.commit()
            return SystemSyncResponse(
                sync_type=sync_norm,
                job_id=job_id,
                status=TaskStatus.COMPLETED,
                summary=summary,
            )
        except Exception as exc:
            await job_manager.update_job(job_id, status=TaskStatus.FAILED, error=str(exc))
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"System sync failed: {exc}",
            )

    # -----------------------------------------------------------------------
    # 5. Audit Logs
    # -----------------------------------------------------------------------
    @classmethod
    async def list_audit_logs(
        cls,
        db: AsyncSession,
        action: Optional[str] = None,
        target_type: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        limit: int = 25,
    ) -> PaginatedAuditLogsResponse:
        conditions = []
        if action and action != "all":
            conditions.append(AdminAuditLog.action == action)
        if target_type and target_type != "all":
            conditions.append(AdminAuditLog.target_type == target_type)
        if search and search.strip():
            q = f"%{search.strip()}%"
            conditions.append(
                or_(
                    AdminAuditLog.actor_email.ilike(q),
                    AdminAuditLog.target_label.ilike(q),
                    AdminAuditLog.action.ilike(q),
                )
            )

        stmt = select(AdminAuditLog)
        count_stmt = select(func.count(AdminAuditLog.id))
        if conditions:
            stmt = stmt.where(and_(*conditions))
            count_stmt = count_stmt.where(and_(*conditions))

        total = int((await db.execute(count_stmt)).scalar() or 0)
        offset = (page - 1) * limit
        rows = (
            await db.execute(
                stmt.order_by(desc(AdminAuditLog.created_at)).offset(offset).limit(limit)
            )
        ).scalars().all()

        return PaginatedAuditLogsResponse(
            items=[AuditLogItem.model_validate(r) for r in rows],
            total=total,
            page=page,
            limit=limit,
        )

    # -----------------------------------------------------------------------
    # 6. Announcements
    # -----------------------------------------------------------------------
    @classmethod
    async def list_announcements(cls, db: AsyncSession) -> List[AnnouncementResponse]:
        rows = (
            await db.execute(
                select(PlatformAnnouncement).order_by(desc(PlatformAnnouncement.created_at))
            )
        ).scalars().all()
        return [AnnouncementResponse.model_validate(r) for r in rows]

    @classmethod
    async def list_active_announcements(cls, db: AsyncSession) -> List[AnnouncementResponse]:
        now = datetime.utcnow()
        rows = (
            await db.execute(
                select(PlatformAnnouncement)
                .where(
                    PlatformAnnouncement.is_active == True,
                    or_(
                        PlatformAnnouncement.expires_at == None,
                        PlatformAnnouncement.expires_at > now,
                    ),
                )
                .order_by(desc(PlatformAnnouncement.created_at))
            )
        ).scalars().all()
        return [AnnouncementResponse.model_validate(r) for r in rows]

    @classmethod
    async def create_announcement(
        cls,
        db: AsyncSession,
        actor: User,
        payload: AnnouncementCreateRequest,
        ip_address: Optional[str],
    ) -> AnnouncementResponse:
        sev = payload.severity.lower().strip()
        if sev not in VALID_ANNOUNCEMENT_SEVERITIES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"severity must be one of {sorted(VALID_ANNOUNCEMENT_SEVERITIES)}",
            )

        item = PlatformAnnouncement(
            title=payload.title.strip(),
            message=payload.message.strip(),
            severity=sev,
            is_active=payload.is_active,
            expires_at=payload.expires_at,
            created_by_user_id=actor.id,
        )
        db.add(item)
        await db.flush()

        await cls.record_audit_log(
            db=db,
            actor=actor,
            action="ANNOUNCEMENT_CREATED",
            target_type="announcement",
            target_id=item.id,
            target_label=item.title,
            details={"severity": sev, "is_active": item.is_active},
            ip_address=ip_address,
        )
        await db.commit()
        await db.refresh(item)
        return AnnouncementResponse.model_validate(item)

    @classmethod
    async def update_announcement(
        cls,
        db: AsyncSession,
        actor: User,
        announcement_id: str,
        payload: AnnouncementUpdateRequest,
        ip_address: Optional[str],
    ) -> AnnouncementResponse:
        item = (
            await db.execute(
                select(PlatformAnnouncement).where(PlatformAnnouncement.id == announcement_id)
            )
        ).scalars().first()
        if not item:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement not found.")

        if payload.title is not None:
            item.title = payload.title.strip()
        if payload.message is not None:
            item.message = payload.message.strip()
        if payload.severity is not None:
            sev = payload.severity.lower().strip()
            if sev not in VALID_ANNOUNCEMENT_SEVERITIES:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"severity must be one of {sorted(VALID_ANNOUNCEMENT_SEVERITIES)}",
                )
            item.severity = sev
        if payload.is_active is not None:
            item.is_active = payload.is_active
        if payload.expires_at is not None:
            item.expires_at = payload.expires_at

        await cls.record_audit_log(
            db=db,
            actor=actor,
            action="ANNOUNCEMENT_UPDATED",
            target_type="announcement",
            target_id=item.id,
            target_label=item.title,
            details={"is_active": item.is_active, "severity": item.severity},
            ip_address=ip_address,
        )
        await db.commit()
        await db.refresh(item)
        return AnnouncementResponse.model_validate(item)

    @classmethod
    async def delete_announcement(
        cls,
        db: AsyncSession,
        actor: User,
        announcement_id: str,
        ip_address: Optional[str],
    ) -> dict:
        item = (
            await db.execute(
                select(PlatformAnnouncement).where(PlatformAnnouncement.id == announcement_id)
            )
        ).scalars().first()
        if not item:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement not found.")

        title = item.title
        await db.delete(item)
        await cls.record_audit_log(
            db=db,
            actor=actor,
            action="ANNOUNCEMENT_DELETED",
            target_type="announcement",
            target_id=announcement_id,
            target_label=title,
            details={},
            ip_address=ip_address,
        )
        await db.commit()
        return {"message": "Announcement deleted", "id": announcement_id}
