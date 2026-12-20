import logging
from decimal import Decimal
from datetime import datetime, date, timedelta
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy import select, func, and_, or_, delete
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException, status

from app.modules.ads.models import MetaAdAccount, MetaCampaign, MetaDailyInsight
from app.modules.ads.schemas import (
    ConnectAdAccountRequest,
    CampaignPerformanceItem,
    AdsKPIStats,
    UpdateMetaEntityRequest,
    MetaEntityUpdateResponse,
    MetaAdSetItem,
    MetaAdItem,
    UnattributedOrderItem,
    UnattributedOrdersResponse,
)
from app.modules.ads.connector import MetaMarketingConnector
from app.modules.ads.attribution import match_campaign
from app.modules.orders import money
from app.modules.orders.models import Order, OrderAttribution, OrderStatus
from app.common.dates import local_today, utc_bounds, utc_offset
from app.core.redis import get_cache, set_cache, invalidate_money_caches

logger = logging.getLogger("ads_service")


class AdsService:
    """
    Business logic for Meta Ad Account connections, automated insights synchronization,
    and ground-truth Order Attribution (Claimed ROAS vs Actual Delivered ROAS & POAS).
    """

    @classmethod
    async def _invalidate_ads_caches(cls, tenant_id: str) -> None:
        await invalidate_money_caches(tenant_id)

    @staticmethod
    def _resolve_date_bounds(date_range: Optional[str]) -> Tuple[Optional[date], Optional[date]]:
        dr = (date_range or "last_30d").strip().lower()
        today_bd = (datetime.utcnow() + timedelta(hours=6)).date()
        if dr == "today":
            return today_bd, today_bd
        if dr == "yesterday":
            y = today_bd - timedelta(days=1)
            return y, y
        if dr == "last_7d":
            return today_bd - timedelta(days=6), today_bd
        if dr == "last_30d":
            return today_bd - timedelta(days=29), today_bd
        return None, None

    @classmethod
    async def connect_ad_account(
        cls,
        db: AsyncSession,
        tenant_id: str,
        request_in: ConnectAdAccountRequest,
    ) -> MetaAdAccount:
        """Connects or updates a Meta Ad Account after validating credentials, then syncs campaigns & insights."""
        normalized_act_id = MetaMarketingConnector.normalize_account_id(request_in.account_id)

        # Validate credentials with Meta BEFORE saving/activating the account in DB
        await MetaMarketingConnector.fetch_campaigns(normalized_act_id, request_in.access_token)

        stmt = select(MetaAdAccount).where(
            and_(
                MetaAdAccount.tenant_id == tenant_id,
                or_(
                    MetaAdAccount.account_id == normalized_act_id,
                    MetaAdAccount.account_id == request_in.account_id.strip(),
                ),
            )
        )
        res = await db.execute(stmt)
        existing = res.scalars().first()

        if request_in.is_primary:
            # Unset other primary accounts
            all_defs = await db.execute(
                select(MetaAdAccount).where(MetaAdAccount.tenant_id == tenant_id)
            )
            for acc in all_defs.scalars().all():
                acc.is_primary = False

        if existing:
            existing.account_id = normalized_act_id
            existing.name = request_in.name
            existing.currency = request_in.currency
            existing.timezone_name = request_in.timezone_name
            existing.access_token = request_in.access_token
            existing.is_active = True
            existing.is_primary = request_in.is_primary
            target_acc = existing
        else:
            new_acc = MetaAdAccount(
                tenant_id=tenant_id,
                account_id=normalized_act_id,
                name=request_in.name,
                currency=request_in.currency,
                timezone_name=request_in.timezone_name,
                access_token=request_in.access_token,
                is_active=True,
                is_primary=request_in.is_primary,
            )
            db.add(new_acc)
            target_acc = new_acc

        await db.commit()
        await db.refresh(target_acc)

        # The form only offers a guess; Meta knows which currency it bills in
        real_currency = await MetaMarketingConnector.fetch_account_currency(
            normalized_act_id, request_in.access_token
        )
        if real_currency:
            target_acc.currency = real_currency.upper()
            await db.commit()

        # Trigger immediate campaign discovery & insights sync
        await cls.sync_campaigns(db, tenant_id, target_acc)
        # Purge any stale demo insight rows if this is a real Meta token
        if not (target_acc.access_token or "").startswith(("mock_", "test_")):
            await db.execute(
                delete(MetaDailyInsight).where(
                    and_(
                        MetaDailyInsight.tenant_id == tenant_id,
                        MetaDailyInsight.ad_account_id == target_acc.id,
                        MetaDailyInsight.campaign_id.in_(["238491001", "238491002", "238491003"]),
                    )
                )
            )
            await db.commit()
        # Trigger immediate insights discovery. A failure is kept on the account and shown to the user,
        # it must not undo the connection itself.
        try:
            await cls.sync_daily_insights(db, tenant_id, target_acc)
        except HTTPException as e:
            logger.warning(f"First insights sync failed for account {target_acc.account_id}: {e.detail}")

        # Evict cached overview, ads KPI, and P&L snapshots immediately
        await cls._invalidate_ads_caches(tenant_id)

        await db.refresh(target_acc)
        return target_acc

    @classmethod
    async def get_ad_accounts(
        cls, db: AsyncSession, tenant_id: str
    ) -> List[MetaAdAccount]:
        stmt = select(MetaAdAccount).where(
            and_(
                MetaAdAccount.tenant_id == tenant_id,
                MetaAdAccount.is_active == True,
            )
        )
        res = await db.execute(stmt)
        return res.scalars().all()

    @classmethod
    async def get_primary_account(
        cls, db: AsyncSession, tenant_id: str
    ) -> Optional[MetaAdAccount]:
        """Gets active primary account for the workspace if connected."""
        stmt = select(MetaAdAccount).where(
            and_(
                MetaAdAccount.tenant_id == tenant_id,
                MetaAdAccount.is_active == True,
            )
        ).order_by(MetaAdAccount.is_primary.desc())
        res = await db.execute(stmt)
        return res.scalars().first()

    @classmethod
    async def sync_campaigns(
        cls, db: AsyncSession, tenant_id: str, account: MetaAdAccount
    ) -> List[MetaCampaign]:
        """Fetches and upserts campaigns from Meta Marketing API."""
        campaigns_data = await MetaMarketingConnector.fetch_campaigns(
            account.account_id, account.access_token
        )

        # Batch lookup existing campaigns for this tenant in 1 query
        c_ids = [c["campaign_id"] for c in campaigns_data]
        existing_by_cid = {}
        if c_ids:
            existing_stmt = select(MetaCampaign).where(
                and_(
                    MetaCampaign.tenant_id == tenant_id,
                    MetaCampaign.campaign_id.in_(c_ids),
                )
            )
            existing_res = await db.execute(existing_stmt)
            existing_by_cid = {c.campaign_id: c for c in existing_res.scalars().all()}

        synced = []
        for c_data in campaigns_data:
            cid = c_data["campaign_id"]
            existing = existing_by_cid.get(cid)

            if existing:
                existing.name = c_data["name"]
                existing.objective = c_data.get("objective")
                existing.status = c_data.get("status", "ACTIVE")
                existing.daily_budget = c_data.get("daily_budget")
                existing.lifetime_budget = c_data.get("lifetime_budget")
                synced.append(existing)
            else:
                new_c = MetaCampaign(
                    tenant_id=tenant_id,
                    ad_account_id=account.id,
                    campaign_id=cid,
                    name=c_data["name"],
                    objective=c_data.get("objective"),
                    status=c_data.get("status", "ACTIVE"),
                    daily_budget=c_data.get("daily_budget"),
                    lifetime_budget=c_data.get("lifetime_budget"),
                )
                db.add(new_c)
                synced.append(new_c)

        await db.commit()
        await cls._invalidate_ads_caches(tenant_id)
        return synced

    @classmethod
    async def sync_all_accounts(
        cls, db: AsyncSession, tenant_id: str, date_preset: str = "last_30d"
    ) -> Tuple[int, List[str]]:
        """Syncs every connected ad account. Returns (records stored, error messages)."""
        total, errors = 0, []
        for account in await cls.get_ad_accounts(db, tenant_id):
            name = account.name
            try:
                await cls.sync_campaigns(db, tenant_id, account)
                total += len(await cls.sync_daily_insights(db, tenant_id, account, date_preset=date_preset))
            except HTTPException as e:
                await cls._record_sync_error(db, account, str(e.detail))
                errors.append(f"{name}: {e.detail}")
        return total, errors

    @staticmethod
    async def _record_sync_error(db: AsyncSession, account: MetaAdAccount, message: str) -> None:
        """Keeps last_synced_at as it was, so the dashboard can tell that ad spend is out of date."""
        account.last_sync_error = message[:500]
        await db.commit()

    @classmethod
    async def sync_daily_insights(
        cls,
        db: AsyncSession,
        tenant_id: str,
        account: Optional[MetaAdAccount] = None,
        date_preset: str = "last_30d",
        since: Optional[date] = None,
    ) -> List[MetaDailyInsight]:
        """
        Fetches daily insights breakdown and stores in database. `since` overrides the preset with
        "from that day until today". Raises when Meta cannot be read, after noting it on the account.
        """
        if not account:
            account = await cls.get_primary_account(db, tenant_id)
        if not account:
            return []

        cfg = await money.load_money_settings(db, tenant_id)
        preset = date_preset if date_preset in ("today", "yesterday", "last_7d", "last_30d", "maximum") else "last_30d"
        start, end = cls._resolve_date_bounds(preset)  # None for "maximum"
        if since:
            start, end = since, local_today(cfg.timezone)
        try:
            insights_data = await MetaMarketingConnector.fetch_insights(
                account.account_id, account.access_token, date_preset=preset, since=start, until=end
            )
        except HTTPException as e:
            await cls._record_sync_error(db, account, str(e.detail))
            raise
        account.last_sync_error = None

        # Dollar spend is locked at today's rate, so a later change of the rate never rewrites history
        is_usd = (account.currency or "").upper() == "USD" and cfg.currency != "USD"
        fx_rate = cfg.usd_rate if is_usd and cfg.usd_rate_is_set else None

        # Batch lookup existing insights for this tenant and ad account in 1 query
        if not insights_data:
            account.last_synced_at = datetime.utcnow()
            await db.commit()
            await cls._invalidate_ads_caches(tenant_id)
            return []

        camp_ids = list({row["campaign_id"] for row in insights_data})
        report_dates = list({row["report_date"] for row in insights_data})

        existing_stmt = select(MetaDailyInsight).where(
            and_(
                MetaDailyInsight.tenant_id == tenant_id,
                MetaDailyInsight.ad_account_id == account.id,
                MetaDailyInsight.campaign_id.in_(camp_ids),
                MetaDailyInsight.report_date.in_(report_dates),
            )
        )
        existing_res = await db.execute(existing_stmt)
        existing_map = {
            (r.campaign_id, r.report_date): r for r in existing_res.scalars().all()
        }

        synced = []
        for row in insights_data:
            key = (row["campaign_id"], row["report_date"])
            existing = existing_map.get(key)

            if existing:
                existing.fx_rate = existing.fx_rate or fx_rate
                existing.spend = row["spend"]
                existing.impressions = row["impressions"]
                existing.clicks = row["clicks"]
                existing.cpc = row["cpc"]
                existing.cpm = row["cpm"]
                existing.ctr = row["ctr"]
                existing.meta_reported_purchases = row["meta_reported_purchases"]
                existing.meta_reported_conversion_value = row["meta_reported_conversion_value"]
                existing.meta_claimed_roas = row["meta_claimed_roas"]
                synced.append(existing)
            else:
                new_insight = MetaDailyInsight(
                    tenant_id=tenant_id,
                    ad_account_id=account.id,
                    campaign_id=row["campaign_id"],
                    campaign_name=row["campaign_name"],
                    report_date=row["report_date"],
                    spend=row["spend"],
                    fx_rate=fx_rate,
                    impressions=row["impressions"],
                    clicks=row["clicks"],
                    cpc=row["cpc"],
                    cpm=row["cpm"],
                    ctr=row["ctr"],
                    meta_reported_purchases=row["meta_reported_purchases"],
                    meta_reported_conversion_value=row["meta_reported_conversion_value"],
                    meta_claimed_roas=row["meta_claimed_roas"],
                )
                db.add(new_insight)
                synced.append(new_insight)

        account.last_synced_at = datetime.utcnow()
        await db.commit()
        await cls._invalidate_ads_caches(tenant_id)
        return synced

    @classmethod
    async def get_campaigns(
        cls, db: AsyncSession, tenant_id: str
    ) -> List[MetaCampaign]:
        stmt = select(MetaCampaign).where(MetaCampaign.tenant_id == tenant_id)
        res = await db.execute(stmt)
        return res.scalars().all()

    @classmethod
    async def get_campaign_performance(
        cls,
        db: AsyncSession,
        tenant_id: str,
        date_range: str = "last_30d",
        period: Optional[Tuple[date, date]] = None,
    ) -> List[CampaignPerformanceItem]:
        """
        Calculates ground-truth attribution and True Delivered ROAS vs Meta Claimed ROAS.
        Cross-matches orders with campaigns via campaign_id or utm_campaign. `period` overrides `date_range`.
        """
        dr = (date_range or "last_30d").strip().lower()
        if period:
            dr = f"{period[0].isoformat()}:{period[1].isoformat()}"
        cache_key = f"ads:perf:{tenant_id}:{dr}"
        cached = await get_cache(cache_key)
        if cached:
            try:
                return [CampaignPerformanceItem(**item) for item in cached]
            except Exception:
                pass

        # 1. Fetch campaigns
        camp_stmt = select(MetaCampaign).where(MetaCampaign.tenant_id == tenant_id)
        camp_res = await db.execute(camp_stmt)
        campaigns = camp_res.scalars().all()
        if not campaigns:
            return []

        cfg = await money.load_money_settings(db, tenant_id)
        start_date, end_date = period or cls._resolve_date_bounds(dr)

        # 2. Fetch aggregated insights grouped by campaign_id via SQL
        ins_conditions = [MetaDailyInsight.tenant_id == tenant_id]
        if start_date:
            ins_conditions.append(MetaDailyInsight.report_date >= start_date)
        if end_date:
            ins_conditions.append(MetaDailyInsight.report_date <= end_date)

        # Amounts are converted row by row, because each day may carry its own dollar rate
        ins = (
            select(
                MetaDailyInsight.campaign_id,
                MetaDailyInsight.campaign_name,
                (MetaDailyInsight.spend * money.fx_expr(cfg)).label("spend"),
                MetaDailyInsight.impressions,
                MetaDailyInsight.clicks,
                MetaDailyInsight.meta_reported_purchases,
                (MetaDailyInsight.meta_reported_conversion_value * money.fx_expr(cfg)).label("conv_val"),
            )
            .join(MetaAdAccount, MetaDailyInsight.ad_account_id == MetaAdAccount.id)
            .where(and_(*ins_conditions))
            .subquery()
        )
        ins_stmt = select(
            ins.c.campaign_id,
            func.max(ins.c.campaign_name).label("campaign_name"),
            func.coalesce(func.sum(ins.c.spend), 0).label("spend"),
            func.coalesce(func.sum(ins.c.impressions), 0).label("impressions"),
            func.coalesce(func.sum(ins.c.clicks), 0).label("clicks"),
            func.coalesce(func.sum(ins.c.meta_reported_purchases), 0).label("meta_purchases"),
            func.coalesce(func.sum(ins.c.conv_val), 0).label("meta_conv_val"),
        ).group_by(ins.c.campaign_id)
        ins_res = await db.execute(ins_stmt)
        insights_by_camp = {
            row.campaign_id: {
                "spend": Decimal(str(row.spend)).quantize(Decimal("0.01")),
                "impressions": row.impressions,
                "clicks": row.clicks,
                "meta_purchases": row.meta_purchases,
                "meta_conv_val": Decimal(str(row.meta_conv_val)).quantize(Decimal("0.01")),
                "name": row.campaign_name,
            }
            for row in ins_res.all()
        }

        # 3. Fetch grouped order attributions from SQL (eliminates loading full Order ORM objects)
        placed = (
            select(
                OrderAttribution.campaign_id,
                func.lower(OrderAttribution.utm_campaign).label("utm_campaign"),
                Order.status,
                money.revenue_expr().label("revenue"),
                (money.revenue_expr() - money.cogs_expr() - money.packing_expr()).label("gross_profit"),
            )
            .join(Order, OrderAttribution.order_id == Order.id)
            .where(and_(Order.tenant_id == tenant_id, *cls._placed_between(cfg, start_date, end_date)))
            .subquery()
        )
        attr_stmt = select(
            placed.c.campaign_id,
            placed.c.utm_campaign,
            placed.c.status,
            func.count().label("order_count"),
            func.coalesce(func.sum(placed.c.revenue), 0).label("revenue"),
            func.coalesce(func.sum(placed.c.gross_profit), 0).label("gross_profit"),
        ).group_by(placed.c.campaign_id, placed.c.utm_campaign, placed.c.status)

        orders_by_camp: Dict[str, List[Any]] = {}
        for row in (await db.execute(attr_stmt)).all():
            cid = match_campaign(row.campaign_id, row.utm_campaign, campaigns)
            if cid:
                orders_by_camp.setdefault(cid, []).append(row)

        # 4. Cross-match Orders to Campaigns efficiently
        perf_list = []
        for camp in campaigns:
            cid = camp.campaign_id
            c_ins = insights_by_camp.get(
                cid,
                {
                    "spend": Decimal("0.00"),
                    "impressions": 0,
                    "clicks": 0,
                    "meta_purchases": 0,
                    "meta_conv_val": Decimal("0.00"),
                    "name": camp.name,
                },
            )

            spend = c_ins["spend"]
            impressions = c_ins["impressions"]
            clicks = c_ins["clicks"]
            cpc = (spend / clicks).quantize(Decimal("0.01")) if clicks > 0 else Decimal("0.00")
            ctr = round((clicks / impressions * 100), 2) if impressions > 0 else 0.0

            meta_purchases = c_ins["meta_purchases"]
            meta_conv_val = c_ins["meta_conv_val"]
            claimed_roas = round(float(meta_conv_val / spend), 2) if spend > 0 else 0.0

            # Match aggregated orders
            attributed_count = 0
            delivered_count = 0
            returned_count = 0
            delivered_revenue = Decimal("0.00")
            gross_profit = Decimal("0.00")

            for row in orders_by_camp.get(cid, []):
                attributed_count += row.order_count
                if row.status == OrderStatus.DELIVERED.value:
                    delivered_count += row.order_count
                    delivered_revenue += Decimal(str(row.revenue)).quantize(Decimal("0.01"))
                    gross_profit += Decimal(str(row.gross_profit)).quantize(Decimal("0.01"))
                elif row.status == OrderStatus.RETURNED.value:
                    returned_count += row.order_count

            actual_roas = round(float(delivered_revenue / spend), 2) if spend > 0 else 0.0
            blended_poas = round(float(gross_profit / spend), 2) if spend > 0 else 0.0

            # Inflation gap: If Meta claims 5.0x but actual is 2.5x -> inflation gap is 100%
            inflation_percent = 0.0
            if actual_roas > 0 and claimed_roas > actual_roas:
                inflation_percent = round(((claimed_roas - actual_roas) / actual_roas) * 100, 1)

            perf_list.append(
                CampaignPerformanceItem(
                    campaign_id=cid,
                    campaign_name=camp.name,
                    status=camp.status,
                    objective=camp.objective,
                    daily_budget=camp.daily_budget,
                    lifetime_budget=camp.lifetime_budget,
                    spend=spend,
                    impressions=impressions,
                    clicks=clicks,
                    cpc=cpc,
                    ctr=ctr,
                    meta_reported_purchases=meta_purchases,
                    meta_reported_conversion_value=meta_conv_val,
                    meta_claimed_roas=claimed_roas,
                    attributed_orders_count=attributed_count,
                    delivered_orders_count=delivered_count,
                    returned_orders_count=returned_count,
                    actual_delivered_revenue=delivered_revenue,
                    actual_gross_profit=gross_profit,
                    actual_delivered_roas=actual_roas,
                    blended_poas=blended_poas,
                    roas_inflation_percent=inflation_percent,
                )
            )

        await set_cache(cache_key, [p.model_dump(mode="json") for p in perf_list], ttl_seconds=180)
        return perf_list

    @staticmethod
    def _placed_between(cfg: money.MoneySettings, start: Optional[date], end: Optional[date]) -> List[Any]:
        """Order-date conditions for a range of local days; an open end means no limit."""
        offset = utc_offset(cfg.timezone, end)
        conditions = []
        if start:
            conditions.append(Order.order_date >= utc_bounds(start, start, offset)[0])
        if end:
            conditions.append(Order.order_date < utc_bounds(end, end, offset)[1])
        return conditions

    @classmethod
    async def get_unattributed_orders(
        cls, db: AsyncSession, tenant_id: str, date_range: str = "last_30d", limit: int = 50
    ) -> UnattributedOrdersResponse:
        """
        Orders whose campaign nobody knows: phone and inbox orders without a tag, walk-ins, organic visits.
        Their profit is in the P&L, but no campaign gets the credit until someone picks one here.
        """
        cfg = await money.load_money_settings(db, tenant_id)
        campaigns = (
            await db.execute(select(MetaCampaign).where(MetaCampaign.tenant_id == tenant_id))
        ).scalars().all()
        start, end = cls._resolve_date_bounds(date_range)
        rows = (
            await db.execute(
                select(
                    Order.id,
                    Order.order_number,
                    Order.customer_name,
                    Order.customer_phone,
                    Order.source,
                    Order.status,
                    Order.order_date,
                    money.revenue_expr().label("amount"),
                    OrderAttribution.campaign_id,
                    OrderAttribution.utm_campaign,
                )
                .outerjoin(OrderAttribution, OrderAttribution.order_id == Order.id)
                .where(
                    and_(
                        Order.tenant_id == tenant_id,
                        Order.status != OrderStatus.CANCELLED.value,
                        *cls._placed_between(cfg, start, end),
                    )
                )
                .order_by(Order.order_date.desc())
            )
        ).all()

        known: Dict[Tuple[Optional[str], Optional[str]], bool] = {}
        unknown = []
        for r in rows:
            key = (r.campaign_id, r.utm_campaign)
            if key not in known:
                known[key] = match_campaign(*key, campaigns) is not None
            if not known[key]:
                unknown.append(r)

        delivered = [r for r in unknown if r.status == OrderStatus.DELIVERED.value]
        return UnattributedOrdersResponse(
            total_orders=len(rows),
            count=len(unknown),
            delivered_count=len(delivered),
            delivered_revenue=sum((Decimal(str(r.amount or 0)) for r in delivered), Decimal("0.00")),
            orders=[
                UnattributedOrderItem(
                    id=r.id,
                    order_number=r.order_number,
                    customer_name=r.customer_name,
                    customer_phone=r.customer_phone,
                    source=r.source,
                    status=r.status,
                    amount=Decimal(str(r.amount or 0)),
                    order_date=r.order_date,
                )
                for r in unknown[:limit]
            ],
        )

    @classmethod
    async def get_ads_kpis(
        cls, db: AsyncSession, tenant_id: str, date_range: str = "last_30d"
    ) -> AdsKPIStats:
        """Overall workspace Ads Performance KPIs comparing Meta claims with actual bank collections."""
        perf_list = await cls.get_campaign_performance(db, tenant_id, date_range=date_range)

        total_spend = sum(item.spend for item in perf_list)
        total_impressions = sum(item.impressions for item in perf_list)
        total_clicks = sum(item.clicks for item in perf_list)

        avg_cpc = (total_spend / total_clicks).quantize(Decimal("0.01")) if total_clicks > 0 else Decimal("0.00")
        avg_ctr = round((total_clicks / total_impressions * 100), 2) if total_impressions > 0 else 0.0

        meta_revenue = sum(item.meta_reported_conversion_value for item in perf_list)
        meta_roas = round(float(meta_revenue / total_spend), 2) if total_spend > 0 else 0.0

        del_revenue = sum(item.actual_delivered_revenue for item in perf_list)
        total_gp = sum(item.actual_gross_profit for item in perf_list)
        actual_roas = round(float(del_revenue / total_spend), 2) if total_spend > 0 else 0.0
        blended_poas = round(float(total_gp / total_spend), 2) if total_spend > 0 else 0.0

        total_orders = sum(item.attributed_orders_count for item in perf_list)
        del_orders = sum(item.delivered_orders_count for item in perf_list)
        ret_orders = sum(item.returned_orders_count for item in perf_list)
        finished = del_orders + ret_orders  # Orders still open have no outcome yet
        delivery_rate = round((del_orders / finished * 100), 2) if finished > 0 else 0.0

        return AdsKPIStats(
            total_spend=total_spend,
            total_impressions=total_impressions,
            total_clicks=total_clicks,
            average_cpc=avg_cpc,
            average_ctr=avg_ctr,
            meta_claimed_revenue=meta_revenue,
            meta_claimed_roas=meta_roas,
            actual_delivered_revenue=del_revenue,
            actual_delivered_roas=actual_roas,
            blended_poas=blended_poas,
            total_attributed_orders=total_orders,
            delivered_orders=del_orders,
            returned_orders=ret_orders,
            delivery_rate_percent=delivery_rate,
        )

    @classmethod
    async def update_campaign_settings(
        cls,
        db: AsyncSession,
        tenant_id: str,
        campaign_id: str,
        req: UpdateMetaEntityRequest,
    ) -> MetaEntityUpdateResponse:
        camp = (
            await db.execute(
                select(MetaCampaign).where(
                    and_(
                        MetaCampaign.tenant_id == tenant_id,
                        MetaCampaign.campaign_id == campaign_id,
                    )
                )
            )
        ).scalars().first()
        if not camp:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found in workspace.")

        account = (
            await db.execute(select(MetaAdAccount).where(MetaAdAccount.id == camp.ad_account_id))
        ).scalars().first()
        if not account or not account.is_active:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Connected Meta Ad Account not active.")

        res = await MetaMarketingConnector.update_entity(
            entity_id=campaign_id,
            access_token=account.access_token,
            status_val=req.status,
            daily_budget=req.daily_budget,
            lifetime_budget=req.lifetime_budget,
        )

        if req.status:
            camp.status = req.status
        if req.daily_budget is not None:
            camp.daily_budget = req.daily_budget
        if req.lifetime_budget is not None:
            camp.lifetime_budget = req.lifetime_budget

        await db.commit()
        await cls._invalidate_ads_caches(tenant_id)

        return MetaEntityUpdateResponse(
            entity_id=campaign_id,
            entity_type="campaign",
            status=camp.status,
            daily_budget=camp.daily_budget,
            lifetime_budget=camp.lifetime_budget,
            mode=res.get("mode", "live"),
            message=f"Campaign '{camp.name}' updated on Meta ({res.get('mode', 'live')}).",
        )

    @classmethod
    async def list_adsets_for_campaign(
        cls,
        db: AsyncSession,
        tenant_id: str,
        campaign_id: str,
        date_range: str = "last_30d",
    ) -> List[MetaAdSetItem]:
        camp = (
            await db.execute(
                select(MetaCampaign).where(
                    and_(
                        MetaCampaign.tenant_id == tenant_id,
                        MetaCampaign.campaign_id == campaign_id,
                    )
                )
            )
        ).scalars().first()
        if not camp:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found.")

        account = (
            await db.execute(select(MetaAdAccount).where(MetaAdAccount.id == camp.ad_account_id))
        ).scalars().first()
        if not account:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Ad Account not found.")

        preset = "maximum" if date_range == "all" else date_range
        rows = await MetaMarketingConnector.fetch_adsets(campaign_id, account.access_token, date_preset=preset)
        return [MetaAdSetItem(**r) for r in rows]

    @classmethod
    async def list_ads_for_adset(
        cls,
        db: AsyncSession,
        tenant_id: str,
        adset_id: str,
        date_range: str = "last_30d",
    ) -> List[MetaAdItem]:
        account = await cls.get_primary_account(db, tenant_id)
        if not account:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No active Meta Ad Account connected.")

        preset = "maximum" if date_range == "all" else date_range
        rows = await MetaMarketingConnector.fetch_ads(adset_id, account.access_token, date_preset=preset)
        return [MetaAdItem(**r) for r in rows]

    @classmethod
    async def update_adset_or_ad(
        cls,
        db: AsyncSession,
        tenant_id: str,
        entity_type: str,
        entity_id: str,
        req: UpdateMetaEntityRequest,
    ) -> MetaEntityUpdateResponse:
        account = await cls.get_primary_account(db, tenant_id)
        if not account:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No active Meta Ad Account connected.")

        res = await MetaMarketingConnector.update_entity(
            entity_id=entity_id,
            access_token=account.access_token,
            status_val=req.status,
            daily_budget=req.daily_budget,
            lifetime_budget=req.lifetime_budget,
        )
        await cls._invalidate_ads_caches(tenant_id)
        return MetaEntityUpdateResponse(
            entity_id=entity_id,
            entity_type=entity_type,
            status=res.get("status"),
            daily_budget=res.get("daily_budget"),
            lifetime_budget=res.get("lifetime_budget"),
            mode=res.get("mode", "live"),
            message=f"{entity_type.title()} updated on Meta ({res.get('mode', 'live')}).",
        )

