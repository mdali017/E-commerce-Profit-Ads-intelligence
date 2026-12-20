import re
from datetime import datetime
from typing import List
from fastapi import HTTPException, status
from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.modules.workspaces.models import Tenant, Membership, UserRole, TenantStatus, PlanTier, PLAN_TIER_DEFAULTS
from app.modules.workspaces.quotas import enforce_team_member_quota, resolve_tenant_limits
from app.modules.workspaces.schemas import (
    WorkspaceCreate,
    WorkspaceUpdate,
    WorkspaceResponse,
    MembershipResponse,
    WorkspaceMemberInvite,
    WorkspaceMemberUpdate,
    WorkspaceMemberDetail,
    WorkspaceUsageCounters,
    WorkspaceUsageResponse,
    ConnectedIntegrationItem,
    WorkspaceIntegrationsResponse,
    IntegrationDisconnectResponse,
)
from app.core.redis import invalidate_money_caches
from app.modules.ads.models import MetaAdAccount, MetaDailyInsight
from app.modules.auth.models import User


class WorkspaceService:
    @staticmethod
    async def create_workspace(
        db: AsyncSession, user: User, workspace_in: WorkspaceCreate
    ) -> WorkspaceResponse:
        slug = workspace_in.slug or re.sub(r"[^a-zA-Z0-9]+", "-", workspace_in.name.lower()).strip("-")
        
        # Check slug uniqueness
        res = await db.execute(select(Tenant).where(Tenant.slug == slug))
        if res.scalars().first():
            slug = f"{slug}-{user.id[:4]}"

        tenant = Tenant(
            name=workspace_in.name,
            slug=slug,
            currency=workspace_in.currency or "BDT",
            timezone=workspace_in.timezone or "Asia/Dhaka",
            status=TenantStatus.ACTIVE.value,
            plan_tier=PlanTier.FREE.value,
            limits=dict(PLAN_TIER_DEFAULTS[PlanTier.FREE.value]),
        )
        db.add(tenant)
        await db.flush()

        membership = Membership(
            tenant_id=tenant.id,
            user_id=user.id,
            role=UserRole.OWNER,
        )
        db.add(membership)
        await db.commit()
        await db.refresh(tenant)
        return tenant

    @staticmethod
    async def get_user_workspaces(db: AsyncSession, user: User) -> List[MembershipResponse]:
        result = await db.execute(
            select(Membership)
            .where(Membership.user_id == user.id)
            .options(selectinload(Membership.tenant))
        )
        return result.scalars().all()

    @staticmethod
    async def get_workspace(db: AsyncSession, tenant_id: str) -> Tenant:
        result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
        tenant = result.scalars().first()
        if not tenant:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Workspace not found",
            )
        return tenant

    @staticmethod
    async def update_workspace(
        db: AsyncSession, tenant_id: str, update_in: WorkspaceUpdate
    ) -> Tenant:
        tenant = await WorkspaceService.get_workspace(db, tenant_id)
        if update_in.name is not None:
            tenant.name = update_in.name
        if update_in.currency is not None:
            tenant.currency = update_in.currency
        if update_in.timezone is not None:
            tenant.timezone = update_in.timezone
        if update_in.date_basis is not None:
            if update_in.date_basis not in ["order_date", "delivery_date"]:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="date_basis must be either 'order_date' or 'delivery_date'",
                )
            tenant.date_basis = update_in.date_basis

        old_usd_rate = tenant.usd_rate
        for field in ("usd_rate", "default_delivery_fee", "default_return_fee"):
            if field in update_in.model_fields_set:
                setattr(tenant, field, getattr(update_in, field))

        if tenant.usd_rate != old_usd_rate or update_in.apply_usd_rate_to_past:
            # A new rate counts from now on: ad spend already stored keeps the rate it had, unless
            # the owner asks to re-price it. (Before the first rate was set there is nothing to keep.)
            reprice = update_in.apply_usd_rate_to_past and tenant.usd_rate
            rate = tenant.usd_rate if reprice else old_usd_rate
            if rate:
                usd_accounts = select(MetaAdAccount.id).where(
                    MetaAdAccount.tenant_id == tenant_id, func.upper(MetaAdAccount.currency) == "USD"
                )
                conditions = [
                    MetaDailyInsight.tenant_id == tenant_id,
                    MetaDailyInsight.ad_account_id.in_(usd_accounts),
                ]
                if not reprice:
                    conditions.append(MetaDailyInsight.fx_rate.is_(None))
                await db.execute(
                    update(MetaDailyInsight)
                    .where(*conditions)
                    .values(fx_rate=rate)
                    .execution_options(synchronize_session=False)
                )

        await db.commit()
        await invalidate_money_caches(tenant_id)
        await db.refresh(tenant)
        return tenant

    @staticmethod
    async def list_members(db: AsyncSession, tenant_id: str) -> List[WorkspaceMemberDetail]:
        result = await db.execute(
            select(Membership)
            .where(Membership.tenant_id == tenant_id)
            .options(selectinload(Membership.user))
        )
        return result.scalars().all()

    @staticmethod
    async def add_or_invite_member(
        db: AsyncSession, tenant_id: str, invite_in: WorkspaceMemberInvite
    ) -> WorkspaceMemberDetail:
        # 1. Find user by email
        user_res = await db.execute(select(User).where(User.email == invite_in.email))
        target_user = user_res.scalars().first()
        if not target_user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User with email '{invite_in.email}' does not have an account yet. Please ask them to sign up first.",
            )

        # 2. Check if already a member
        mem_res = await db.execute(
            select(Membership).where(
                Membership.tenant_id == tenant_id,
                Membership.user_id == target_user.id,
            )
        )
        existing_mem = mem_res.scalars().first()
        if existing_mem:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User is already a member of this workspace.",
            )

        # 3. Enforce plan team seat quota
        await enforce_team_member_quota(db, tenant_id)

        # 4. Create membership
        new_mem = Membership(
            tenant_id=tenant_id,
            user_id=target_user.id,
            role=invite_in.role,
        )
        db.add(new_mem)
        await db.commit()

        # Re-fetch with user loaded
        result = await db.execute(
            select(Membership)
            .where(Membership.id == new_mem.id)
            .options(selectinload(Membership.user))
        )
        return result.scalars().first()

    @staticmethod
    async def update_member_role(
        db: AsyncSession,
        tenant_id: str,
        membership_id: str,
        update_in: WorkspaceMemberUpdate,
        current_user: User,
    ) -> WorkspaceMemberDetail:
        result = await db.execute(
            select(Membership)
            .where(Membership.id == membership_id, Membership.tenant_id == tenant_id)
            .options(selectinload(Membership.user))
        )
        membership = result.scalars().first()
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Membership record not found in this workspace",
            )

        # If changing an OWNER's role, verify there is at least one other owner
        if membership.role == UserRole.OWNER and update_in.role != UserRole.OWNER:
            owners_count = await db.execute(
                select(Membership).where(
                    Membership.tenant_id == tenant_id,
                    Membership.role == UserRole.OWNER,
                )
            )
            if len(owners_count.scalars().all()) <= 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot demote the only Owner of this workspace. Assign another Owner first.",
                )

        membership.role = update_in.role
        await db.commit()
        refreshed = await db.execute(
            select(Membership)
            .where(Membership.id == membership.id)
            .options(selectinload(Membership.user))
        )
        return refreshed.scalars().first()

    @staticmethod
    async def remove_member(
        db: AsyncSession, tenant_id: str, membership_id: str, current_user: User
    ) -> dict:
        result = await db.execute(
            select(Membership).where(
                Membership.id == membership_id, Membership.tenant_id == tenant_id
            )
        )
        membership = result.scalars().first()
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Membership not found in this workspace",
            )

        if membership.role == UserRole.OWNER:
            owners_count = await db.execute(
                select(Membership).where(
                    Membership.tenant_id == tenant_id,
                    Membership.role == UserRole.OWNER,
                )
            )
            if len(owners_count.scalars().all()) <= 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot remove the only Owner of this workspace.",
                )

        await db.delete(membership)
        await db.commit()
        return {"message": "Member removed successfully"}

    @staticmethod
    async def get_workspace_usage(db: AsyncSession, tenant_id: str) -> WorkspaceUsageResponse:
        from app.modules.orders.models import Order
        from app.modules.products.models import Product
        from app.modules.ads.models import MetaAdAccount
        from app.modules.couriers.models import CourierCredential
        from app.modules.crm.models import SMSMessageLog

        tenant = await WorkspaceService.get_workspace(db, tenant_id)
        limits = resolve_tenant_limits(tenant)
        month_start = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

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
        total_orders = int(
            (
                await db.execute(select(func.count(Order.id)).where(Order.tenant_id == tenant_id))
            ).scalar()
            or 0
        )
        team_members_count = int(
            (
                await db.execute(
                    select(func.count(Membership.id)).where(Membership.tenant_id == tenant_id)
                )
            ).scalar()
            or 0
        )
        products_count = int(
            (
                await db.execute(
                    select(func.count(Product.id)).where(Product.tenant_id == tenant_id)
                )
            ).scalar()
            or 0
        )
        active_meta_accounts = int(
            (
                await db.execute(
                    select(func.count(MetaAdAccount.id)).where(
                        MetaAdAccount.tenant_id == tenant_id, MetaAdAccount.is_active == True
                    )
                )
            ).scalar()
            or 0
        )
        active_couriers = int(
            (
                await db.execute(
                    select(func.count(CourierCredential.id)).where(
                        CourierCredential.tenant_id == tenant_id, CourierCredential.is_active == True
                    )
                )
            ).scalar()
            or 0
        )
        sms_sent_this_month = int(
            (
                await db.execute(
                    select(func.coalesce(func.sum(SMSMessageLog.sms_count), 0)).where(
                        SMSMessageLog.tenant_id == tenant_id, SMSMessageLog.sent_at >= month_start
                    )
                )
            ).scalar()
            or 0
        )

        max_orders = max(1, int(limits.get("max_orders_per_month") or 250))
        max_members = max(1, int(limits.get("max_team_members") or 2))

        return WorkspaceUsageResponse(
            tenant_id=tenant.id,
            name=tenant.name,
            slug=tenant.slug,
            status=tenant.status or TenantStatus.ACTIVE.value,
            plan_tier=tenant.plan_tier or PlanTier.FREE.value,
            limits=limits,
            usage=WorkspaceUsageCounters(
                orders_this_month=orders_this_month,
                total_orders=total_orders,
                team_members_count=team_members_count,
                products_count=products_count,
                active_meta_accounts=active_meta_accounts,
                active_couriers=active_couriers,
                sms_sent_this_month=sms_sent_this_month,
            ),
            orders_usage_percent=round(min(100.0, (orders_this_month / max_orders) * 100.0), 1),
            members_usage_percent=round(min(100.0, (team_members_count / max_members) * 100.0), 1),
        )

    @staticmethod
    async def list_integrations(
        db: AsyncSession, tenant_id: str
    ) -> WorkspaceIntegrationsResponse:
        from sqlalchemy import and_, or_
        from app.modules.orders.models import Order, OrderSource, StoreWebhookConnection
        from app.modules.ads.models import MetaAdAccount
        from app.modules.couriers.models import CourierCredential
        from app.modules.crm.models import SMSGatewayCredential

        items: List[ConnectedIntegrationItem] = []

        # 1. Website / Store Webhooks
        platform_labels = {
            "woocommerce": "WooCommerce Store",
            "shopify": "Shopify Store",
            "wix": "Wix Store",
            "custom": "Custom Website Webhook",
        }
        wh_res = await db.execute(
            select(StoreWebhookConnection).where(StoreWebhookConnection.tenant_id == tenant_id)
        )
        wh_rows = wh_res.scalars().all()
        recorded_platforms = {r.platform.lower() for r in wh_rows}

        for conn in wh_rows:
            if conn.status != "verified":
                continue
            pkey = conn.platform.lower()
            host_label = conn.source_host or conn.api_store_url or f"Live webhook ({conn.last_event_type})"
            sync_suffix = " • Two-Way Read/Write" if conn.two_way_sync_enabled else ""
            items.append(
                ConnectedIntegrationItem(
                    id=conn.id,
                    category="store",
                    provider=pkey,
                    name=platform_labels.get(pkey, f"{pkey.title()} Store"),
                    detail=f"{host_label}{sync_suffix}",
                    status="connected",
                    connected_at=conn.verified_at or conn.created_at,
                    manage_href="/orders",
                )
            )

        # Surface legacy store integrations that received real orders before webhook tracking existed
        source_to_platform = {
            OrderSource.WOOCOMMERCE.value: "woocommerce",
            OrderSource.SHOPIFY.value: "shopify",
            OrderSource.WIX.value: "wix",
            OrderSource.CUSTOM_WEBHOOK.value: "custom",
        }
        sample_emails = (
            "rahim.customer@gmail.com",
            "tanvir.test@shopify.com",
            "shakib.custom@example.com",
        )
        src_res = await db.execute(
            select(Order.source, func.max(Order.created_at))
            .where(
                and_(
                    Order.tenant_id == tenant_id,
                    Order.source.in_(list(source_to_platform.keys())),
                    or_(Order.customer_email.is_(None), Order.customer_email.notin_(sample_emails)),
                )
            )
            .group_by(Order.source)
        )
        for src_val, last_dt in src_res.all():
            pkey = source_to_platform.get(src_val)
            if pkey and pkey not in recorded_platforms:
                items.append(
                    ConnectedIntegrationItem(
                        id=f"legacy:{pkey}",
                        category="store",
                        provider=pkey,
                        name=platform_labels.get(pkey, f"{pkey.title()} Store"),
                        detail="Verified live order ingestion",
                        status="connected",
                        connected_at=last_dt,
                        manage_href="/orders",
                    )
                )

        # 2. Meta Ads Accounts
        ads_res = await db.execute(
            select(MetaAdAccount).where(
                and_(MetaAdAccount.tenant_id == tenant_id, MetaAdAccount.is_active == True)
            )
        )
        for acc in ads_res.scalars().all():
            items.append(
                ConnectedIntegrationItem(
                    id=acc.id,
                    category="meta_ads",
                    provider="meta_ads",
                    name=acc.name or f"Meta Ad Account ({acc.account_id})",
                    detail=f"Account ID: {acc.account_id} • {acc.currency}",
                    status="connected",
                    connected_at=acc.last_synced_at or acc.created_at,
                    manage_href="/ads",
                )
            )

        # 3. Courier APIs (Steadfast / Pathao / eCourier)
        cour_res = await db.execute(
            select(CourierCredential).where(
                and_(CourierCredential.tenant_id == tenant_id, CourierCredential.is_active == True)
            )
        )
        for cred in cour_res.scalars().all():
            prov = cred.provider.value if hasattr(cred.provider, "value") else str(cred.provider)
            mode_tag = "Sandbox" if cred.is_sandbox else "Live"
            items.append(
                ConnectedIntegrationItem(
                    id=cred.id,
                    category="courier",
                    provider=prov.lower(),
                    name=f"{prov.title()} Courier API",
                    detail=f"{mode_tag} credentials" + (" • Default" if cred.is_default else ""),
                    status="connected",
                    connected_at=cred.updated_at or cred.created_at,
                    manage_href="/settings/couriers",
                )
            )

        # 4. SMS Gateway (exclude auto-provisioned dev simulated default)
        sms_res = await db.execute(
            select(SMSGatewayCredential).where(
                and_(
                    SMSGatewayCredential.tenant_id == tenant_id,
                    SMSGatewayCredential.is_active == True,
                    SMSGatewayCredential.provider != "simulated",
                )
            )
        )
        for sms in sms_res.scalars().all():
            items.append(
                ConnectedIntegrationItem(
                    id=sms.id,
                    category="sms",
                    provider=sms.provider.lower(),
                    name=f"{sms.provider.replace('_', ' ').title()} SMS Gateway",
                    detail=f"Sender ID: {sms.sender_id}",
                    status="connected",
                    connected_at=sms.updated_at or sms.created_at,
                    manage_href="/crm",
                )
            )

        return WorkspaceIntegrationsResponse(
            tenant_id=tenant_id,
            total_connected=len(items),
            items=items,
        )

    @staticmethod
    async def disconnect_integration(
        db: AsyncSession,
        tenant_id: str,
        category: str,
        item_id: str,
    ) -> IntegrationDisconnectResponse:
        from sqlalchemy import and_
        from app.core.redis import delete_cache_prefix
        from app.modules.orders.models import StoreWebhookConnection
        from app.modules.ads.models import MetaAdAccount
        from app.modules.couriers.models import CourierCredential
        from app.modules.crm.models import SMSGatewayCredential

        cat = (category or "").lower().strip()
        label = ""
        store_labels = {
            "woocommerce": "WooCommerce Store",
            "shopify": "Shopify Store",
            "wix": "Wix Store",
            "custom": "Custom Website Webhook",
        }

        if cat == "store":
            if item_id.startswith("legacy:"):
                platform = item_id.split(":", 1)[1].lower().strip()
                res = await db.execute(
                    select(StoreWebhookConnection).where(
                        and_(
                            StoreWebhookConnection.tenant_id == tenant_id,
                            StoreWebhookConnection.platform == platform,
                        )
                    )
                )
                conn = res.scalars().first()
                now = datetime.utcnow()
                if conn:
                    conn.status = "disconnected"
                    conn.source_host = None
                    conn.webhook_id = None
                else:
                    db.add(
                        StoreWebhookConnection(
                            tenant_id=tenant_id,
                            platform=platform,
                            status="disconnected",
                            last_event_type="disconnected",
                            last_ping_at=now,
                            verified_at=now,
                        )
                    )
                label = store_labels.get(platform, f"{platform.title()} Store")
            else:
                res = await db.execute(
                    select(StoreWebhookConnection).where(
                        and_(
                            StoreWebhookConnection.tenant_id == tenant_id,
                            StoreWebhookConnection.id == item_id,
                        )
                    )
                )
                conn = res.scalars().first()
                if not conn:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Store integration not found.",
                    )
                conn.status = "disconnected"
                conn.source_host = None
                conn.webhook_id = None
                conn.two_way_sync_enabled = False
                conn.sync_delete_to_store = False
                conn.api_consumer_key = None
                conn.api_consumer_secret = None
                label = store_labels.get(conn.platform.lower(), f"{conn.platform.title()} Store")

        elif cat == "meta_ads":
            res = await db.execute(
                select(MetaAdAccount).where(
                    and_(
                        MetaAdAccount.tenant_id == tenant_id,
                        MetaAdAccount.id == item_id,
                    )
                )
            )
            acc = res.scalars().first()
            if not acc:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Meta Ad Account not found.",
                )
            acc.is_active = False
            acc.is_primary = False
            acc.access_token = ""
            label = acc.name or f"Meta Ad Account ({acc.account_id})"

        elif cat == "courier":
            res = await db.execute(
                select(CourierCredential).where(
                    and_(
                        CourierCredential.tenant_id == tenant_id,
                        CourierCredential.id == item_id,
                    )
                )
            )
            cred = res.scalars().first()
            if not cred:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Courier credential not found.",
                )
            prov = cred.provider.value if hasattr(cred.provider, "value") else str(cred.provider)
            label = f"{prov.title()} Courier API"
            await db.delete(cred)

        elif cat == "sms":
            res = await db.execute(
                select(SMSGatewayCredential).where(
                    and_(
                        SMSGatewayCredential.tenant_id == tenant_id,
                        SMSGatewayCredential.id == item_id,
                    )
                )
            )
            sms = res.scalars().first()
            if not sms:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="SMS Gateway credential not found.",
                )
            label = f"{sms.provider.replace('_', ' ').title()} SMS Gateway"
            await db.delete(sms)

        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported integration category '{category}'.",
            )

        await db.commit()
        await delete_cache_prefix(f"overview:{tenant_id}:")

        return IntegrationDisconnectResponse(
            success=True,
            category=cat,
            id=item_id,
            message=f"Disconnected {label} from this workspace.",
        )
