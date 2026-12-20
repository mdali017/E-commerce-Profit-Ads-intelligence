import uuid
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import List, Optional, Tuple, Dict, Any
from sqlalchemy import select, and_, or_, case, func, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.redis import get_cache, set_cache
from app.modules.analytics.models import (
    ExecutiveAlert,
    AlertType,
    AlertSeverity,
    AIBriefing,
)
from app.modules.analytics.schemas import (
    ExecutiveKPIs,
    AlertResponse,
    BleedingCampaignSummary,
    SourceRevenueItem,
    DailyProfitTrendPoint,
    IntegrationStatus,
    ExecutiveOverviewResponse,
    AIBriefingGenerateRequest,
    AIBriefingResponse,
)
from app.modules.finance.service import FinanceService
from app.modules.couriers.service import CourierService
from app.modules.crm.service import CRMService
from app.modules.ads.service import AdsService
from app.common.dates import local_today, utc_bounds, utc_offset
from app.modules.finance.ledger import closing_date_expr
from app.modules.orders import money
from app.modules.orders.models import Order, OrderStatus, StoreWebhookConnection
from app.modules.ads.models import MetaAdAccount
from app.modules.couriers.models import CourierCredential
from app.modules.products.models import Product
from app.modules.crm.models import Customer, CustomerSegment

logger = logging.getLogger("analytics_service")


class AnalyticsService:
    """
    Module 10: Unified Executive Dashboard & AI Business Analyst Engine.
    Correlates financial waterfall, advertising attribution, logistics delivery rates,
    and customer return risk into real-time executive intelligence and actionable AI briefings.
    """

    @classmethod
    def resolve_date_range(
        cls,
        date_range: str = "last_7_days",
        custom_start: Optional[date] = None,
        custom_end: Optional[date] = None,
        today: Optional[date] = None,
    ) -> Tuple[date, date]:
        """Resolves date string into start and end dates. `today` is the shop's own calendar day."""
        today = today or local_today()
        if date_range == "today":
            return today, today
        elif date_range == "yesterday":
            y = today - timedelta(days=1)
            return y, y
        elif date_range == "last_7_days":
            return today - timedelta(days=6), today
        elif date_range == "last_30_days":
            return today - timedelta(days=29), today
        elif date_range == "this_month":
            return today.replace(day=1), today
        elif date_range == "custom" and custom_start and custom_end:
            return custom_start, custom_end
        else:
            # Default to last 30 days
            return today - timedelta(days=29), today

    @classmethod
    async def get_executive_overview(
        cls,
        db: AsyncSession,
        tenant_id: str,
        date_range: str = "last_7_days",
        custom_start: Optional[date] = None,
        custom_end: Optional[date] = None,
    ) -> ExecutiveOverviewResponse:
        """
        Gathers multi-source executive KPIs:
        P&L Net Profit, Ad Spend & True ROAS, Courier Delivery Success %, Unsettled COD Cash,
        Bleeding Ad alerts, and revenue distribution by source.
        """
        money_cfg = await money.load_money_settings(db, tenant_id)
        start_date, end_date = cls.resolve_date_range(
            date_range, custom_start, custom_end, today=local_today(money_cfg.timezone)
        )

        # Check Upstash Redis Cache first (TTL: 5 minutes)
        cache_key = f"overview:{tenant_id}:{date_range}:{start_date.isoformat()}:{end_date.isoformat()}"
        cached_data = await get_cache(cache_key)
        if cached_data:
            try:
                return ExecutiveOverviewResponse(**cached_data)
            except Exception:
                pass

        # 1. P&L Financial Waterfall
        pnl = await FinanceService.get_pnl_summary(db, tenant_id, start_date, end_date)

        # 2. Logistics & Courier KPIs
        courier_kpis = await CourierService.get_courier_kpis(db, tenant_id)

        # 3. CRM & Retention KPIs
        crm_kpis = await CRMService.get_crm_kpis(db, tenant_id)

        # 4. Parcel results come from the P&L, so these counts belong to the same orders as the profit
        total_orders = pnl.total_orders_placed
        delivered_orders = pnl.delivered_orders_count
        returned_orders = pnl.returned_orders_count
        cancelled_orders = pnl.cancelled_orders_count
        completed_pool = delivered_orders + returned_orders
        delivery_success_rate = (
            round((delivered_orders / completed_pool) * 100.0, 1) if completed_pool > 0 else 0.0
        )
        return_rate = (
            round((returned_orders / completed_pool) * 100.0, 1) if completed_pool > 0 else 0.0
        )

        # 5. True ROAS & POAS Calculations
        ad_spend = pnl.ad_spend
        real_delivered_roas = (
            round(float(pnl.delivered_revenue / ad_spend), 2) if ad_spend > Decimal("0.00") else 0.0
        )
        true_poas = (
            round(float(pnl.net_profit / ad_spend), 2) if ad_spend > Decimal("0.00") else 0.0
        )

        # 6. Break-Even ROAS Benchmark (already calculated in pnl, zero extra DB overhead)
        break_even_roas = pnl.breakeven_roas

        # 7. Bleeding Campaigns Detection. Always judged on 30 days: parcels of a recent ad are still on the way
        camp_perf = await AdsService.get_campaign_performance(db, tenant_id)
        unknown_delivered = 0
        if any(c.spend >= Decimal("1000.00") and c.delivered_orders_count == 0 for c in camp_perf):
            unknown_delivered = (
                await AdsService.get_unattributed_orders(db, tenant_id, limit=0)
            ).delivered_count
        bleeding_campaigns: List[BleedingCampaignSummary] = []

        for camp in camp_perf:
            is_bleeding = False
            diagnostic = ""
            recommendation = ""
            severity = "warning"

            # Condition 0: Nothing is credited to it, but there are delivered orders nobody has tagged
            if camp.spend >= Decimal("1000.00") and camp.delivered_orders_count == 0 and unknown_delivered > 0:
                is_bleeding = True
                severity = "warning"
                diagnostic = (
                    f"৳{camp.spend:,.2f} খরচ হয়েছে, কিন্তু এই ক্যাম্পেইনের নামে কোনো ডেলিভারি চিহ্নিত নেই। "
                    f"তবে {unknown_delivered}টি ডেলিভারি হওয়া অর্ডারের ক্যাম্পেইন জানা নেই, সেগুলো এখান থেকেও আসতে পারে।"
                )
                recommendation = "আগে Ads পাতায় অর্ডারগুলোর ক্যাম্পেইন বাছাই করুন, তারপর বন্ধ করার সিদ্ধান্ত নিন।"
            # Condition 1: High spend with 0 deliveries or negative profit
            elif camp.spend >= Decimal("1000.00") and (camp.delivered_orders_count == 0 or camp.actual_gross_profit <= Decimal("0.00")):
                is_bleeding = True
                severity = "critical"
                diagnostic = f"৳{camp.spend:,.2f} স্পেন্ড সত্ত্বেও কোন ডেলিভারি অর্ডার আসেনি অথবা নিট লোকসান হয়েছে।"
                recommendation = "ক্যাম্পেইন অবিলম্বে পজ (Pause) করুন অথবা ক্রিয়েটিভ ও টার্গেটিং পরিবর্তন করুন।"
            # Condition 2: High return rate (>= 25% with >= 2 total orders)
            elif (camp.delivered_orders_count + camp.returned_orders_count >= 2) and (camp.returned_orders_count / (camp.delivered_orders_count + camp.returned_orders_count) >= 0.25):
                is_bleeding = True
                severity = "warning"
                ret_pct = round((camp.returned_orders_count / (camp.delivered_orders_count + camp.returned_orders_count)) * 100.0, 1)
                diagnostic = f"এই ক্যাম্পেইনের পার্সেল রিটার্ন রেট {ret_pct}% যা স্বাভাবিকের চেয়ে অনেক বেশি।"
                recommendation = "অডিয়েন্স এক্সক্লুশন প্রয়োগ করুন এবং ডেলিভারি চার্জ অগ্রিম গ্রহণের নিয়ম চালু করুন।"

            if is_bleeding:
                bleeding_campaigns.append(
                    BleedingCampaignSummary(
                        campaign_id=camp.campaign_id,
                        campaign_name=camp.campaign_name,
                        ad_spend=camp.spend,
                        meta_claimed_roas=camp.meta_claimed_roas,
                        delivered_orders=camp.delivered_orders_count,
                        delivered_revenue=camp.actual_delivered_revenue,
                        delivered_profit=camp.actual_gross_profit,
                        actual_delivered_roas=camp.actual_delivered_roas,
                        return_rate=round(
                            (camp.returned_orders_count / (camp.delivered_orders_count + camp.returned_orders_count)) * 100.0, 1
                        ) if (camp.delivered_orders_count + camp.returned_orders_count) > 0 else 0.0,
                        severity=severity,
                        diagnostic_issue=diagnostic,
                        recommendation=recommendation,
                    )
                )

        # Meta's own claim, for the same days as the rest of the dashboard
        period_perf = await AdsService.get_campaign_performance(db, tenant_id, period=(start_date, end_date))
        meta_spend = sum((c.spend for c in period_perf), Decimal("0.00"))
        meta_revenue = sum((c.meta_reported_conversion_value for c in period_perf), Decimal("0.00"))
        avg_claimed_roas = round(float(meta_revenue / meta_spend), 2) if meta_spend > 0 else 0.0

        # 8. Dynamic Alert Evaluation & Synchronization
        await cls._sync_system_alerts(
            db=db,
            tenant_id=tenant_id,
            bleeding_campaigns=[c for c in bleeding_campaigns if c.severity == "critical"],
            unsettled_balance=courier_kpis.unsettled_balance,
            return_rate=return_rate,
            high_risk_cust_count=crm_kpis.high_risk_customers_count,
        )

        # Fetch active alerts
        alerts_stmt = (
            select(ExecutiveAlert)
            .where(
                and_(
                    ExecutiveAlert.tenant_id == tenant_id,
                    ExecutiveAlert.is_dismissed == False,
                )
            )
            .order_by(desc(ExecutiveAlert.created_at))
            .limit(10)
        )
        alerts_res = await db.execute(alerts_stmt)
        active_alerts = [AlertResponse.model_validate(a) for a in alerts_res.scalars().all()]

        # 9. Where the sales came from. Money counts only for delivered orders (the headline revenue), but a
        # source whose parcels all came back stays on the list with zero
        start_utc, end_utc = utc_bounds(start_date, end_date, utc_offset(money_cfg.timezone, end_date))
        closed = closing_date_expr("delivery_date")
        delivered = Order.status == OrderStatus.DELIVERED.value
        source_stmt = select(
            Order.source,
            func.sum(case((delivered, 1), else_=0)).label("order_count"),
            func.sum(case((delivered, 0), else_=1)).label("returned_count"),
            func.sum(case((delivered, money.revenue_expr()), else_=money.ZERO)).label("revenue"),
        ).where(
            and_(
                Order.tenant_id == tenant_id,
                Order.status.in_([OrderStatus.DELIVERED.value, OrderStatus.RETURNED.value]),
                closed >= start_utc,
                closed < end_utc,
            )
        ).group_by(Order.source)
        source_rows = (await db.execute(source_stmt)).all()

        tot_src_rev = sum((r.revenue for r in source_rows), Decimal("0.00"))
        revenue_by_source = [
            SourceRevenueItem(
                source=r.source,
                order_count=r.order_count,
                returned_count=r.returned_count,
                total_revenue=r.revenue,
                percentage=round(float(r.revenue / tot_src_rev) * 100.0, 1) if tot_src_rev > Decimal("0.00") else 0.0,
            )
            for r in sorted(source_rows, key=lambda r: r.revenue, reverse=True)
        ]

        # 10. Daily Profit Trends
        timeseries = await FinanceService.get_pnl_timeseries(db, tenant_id, start_date, end_date)
        daily_trends = [
            DailyProfitTrendPoint(
                date=pt.report_date.isoformat() if hasattr(pt.report_date, "isoformat") else str(pt.report_date),
                report_date=pt.report_date.isoformat(),
                is_profitable=pt.is_profitable,
                revenue=pt.delivered_revenue,
                delivered_revenue=pt.delivered_revenue,
                ad_spend=pt.ad_spend,
                cogs=pt.cogs,
                net_profit=pt.net_profit,
                delivered_orders=pt.delivered_orders,
            )
            for pt in timeseries
        ]

        kpis = ExecutiveKPIs(
            gross_revenue=getattr(pnl, "gross_sales", getattr(pnl, "gross_revenue", Decimal("0.00"))),
            delivered_revenue=pnl.delivered_revenue,
            net_profit=pnl.net_profit,
            net_margin_percent=pnl.net_margin_percent,
            total_expenses=pnl.total_expenses,
            product_cost=pnl.total_cogs,
            courier_cost=pnl.courier_charges,
            packaging_cost=pnl.packaging_handling_fees,
            gateway_fees=pnl.payment_gateway_fees,
            total_ad_spend=pnl.ad_spend,
            meta_claimed_roas=avg_claimed_roas,
            real_delivered_roas=real_delivered_roas,
            true_poas=true_poas,
            break_even_roas=break_even_roas,
            total_orders=total_orders,
            delivered_orders=delivered_orders,
            returned_orders=returned_orders,
            cancelled_orders=cancelled_orders,
            delivery_success_rate=delivery_success_rate,
            return_rate=return_rate,
            unsettled_courier_balance=courier_kpis.unsettled_balance,
            total_opex=pnl.operating_expenses,
            total_customers=crm_kpis.total_customers,
            repeat_rate_percent=crm_kpis.repeat_rate_percent,
            high_risk_customers_count=crm_kpis.high_risk_customers_count,
        )

        # 8. Check Integration & Onboarding Status
        ad_acc_res = await db.execute(
            select(func.count(MetaAdAccount.id)).where(
                and_(MetaAdAccount.tenant_id == tenant_id, MetaAdAccount.is_active == True)
            )
        )
        meta_connected = (ad_acc_res.scalar() or 0) > 0

        courier_res = await db.execute(
            select(CourierCredential.provider).where(
                and_(CourierCredential.tenant_id == tenant_id, CourierCredential.is_active == True)
            )
        )
        courier_rows = courier_res.fetchall()
        connected_couriers = [
            r[0].value if hasattr(r[0], "value") else str(r[0])
            for r in courier_rows
        ]
        courier_connected = len(connected_couriers) > 0

        order_count_res = await db.execute(
            select(func.count(Order.id)).where(Order.tenant_id == tenant_id)
        )
        webhook_verified_res = await db.execute(
            select(func.count(StoreWebhookConnection.id)).where(
                and_(
                    StoreWebhookConnection.tenant_id == tenant_id,
                    StoreWebhookConnection.status == "verified",
                )
            )
        )
        webhook_total_res = await db.execute(
            select(func.count(StoreWebhookConnection.id)).where(
                StoreWebhookConnection.tenant_id == tenant_id
            )
        )
        verified_webhooks = webhook_verified_res.scalar() or 0
        total_webhooks = webhook_total_res.scalar() or 0
        if verified_webhooks > 0:
            store_connected = True
        elif total_webhooks > 0:
            store_connected = False
        else:
            store_connected = (order_count_res.scalar() or 0) > 0

        prod_count_res = await db.execute(
            select(func.count(Product.id)).where(Product.tenant_id == tenant_id)
        )
        products_configured = (prod_count_res.scalar() or 0) > 0

        total_conn = sum([meta_connected, store_connected, courier_connected, products_configured])
        is_fresh = (
            pnl.delivered_revenue == Decimal("0.00")
            and pnl.ad_spend == Decimal("0.00")
            and total_conn < 4
        )

        integrations = IntegrationStatus(
            meta_ads_connected=meta_connected,
            store_connected=store_connected,
            courier_connected=courier_connected,
            products_configured=products_configured,
            total_connected=total_conn,
            all_connected=total_conn == 4,
            is_fresh_workspace=is_fresh,
            connected_couriers=connected_couriers,
        )

        resp = ExecutiveOverviewResponse(
            date_range=date_range,
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            kpis=kpis,
            alerts=active_alerts,
            bleeding_campaigns=bleeding_campaigns,
            revenue_by_source=revenue_by_source,
            daily_trends=daily_trends,
            integrations=integrations,
            data_quality=pnl.data_quality,
        )
        await set_cache(cache_key, resp.model_dump(mode="json"), ttl_seconds=300)
        return resp

    @classmethod
    async def _sync_system_alerts(
        cls,
        db: AsyncSession,
        tenant_id: str,
        bleeding_campaigns: List[BleedingCampaignSummary],
        unsettled_balance: Decimal,
        return_rate: float,
        high_risk_cust_count: int,
    ):
        """Generates or updates rule-based operational health alerts for the executive."""
        # 1. Bleeding Campaigns Alert
        if bleeding_campaigns:
            stmt = select(ExecutiveAlert).where(
                and_(
                    ExecutiveAlert.tenant_id == tenant_id,
                    ExecutiveAlert.alert_type == AlertType.BLEEDING_AD.value,
                    ExecutiveAlert.is_dismissed == False,
                )
            )
            existing = (await db.execute(stmt)).scalar_one_or_none()
            if not existing:
                alert = ExecutiveAlert(
                    tenant_id=tenant_id,
                    alert_type=AlertType.BLEEDING_AD.value,
                    severity=AlertSeverity.CRITICAL.value,
                    title=f"{len(bleeding_campaigns)} Bleeding Ad Campaigns Detected",
                    message=f"আপনার {len(bleeding_campaigns)}টি মেটা ক্যাম্পেইনে উল্লেখযোগ্য বাজেট স্পেন্ড হলেও ডেলিভারি না থাকায় লোকসান হচ্ছে।",
                    action_cta="View Bleeding Ads",
                    action_url="/ads",
                    metrics_snapshot={"count": len(bleeding_campaigns)},
                )
                db.add(alert)

        # 2. Unsettled Courier Balance Alert
        if unsettled_balance >= Decimal("20000.00"):
            stmt = select(ExecutiveAlert).where(
                and_(
                    ExecutiveAlert.tenant_id == tenant_id,
                    ExecutiveAlert.alert_type == AlertType.UNSETTLED_CASH.value,
                    ExecutiveAlert.is_dismissed == False,
                )
            )
            existing = (await db.execute(stmt)).scalar_one_or_none()
            if not existing:
                alert = ExecutiveAlert(
                    tenant_id=tenant_id,
                    alert_type=AlertType.UNSETTLED_CASH.value,
                    severity=AlertSeverity.WARNING.value,
                    title=f"৳{unsettled_balance:,.2f} Unsettled Cash at Couriers",
                    message="কুরিয়ার পার্টনারদের কাছে উল্লেখযোগ্য পরিমাণ COD কালেকশন সেটেলমেন্ট বাকি রয়েছে। অবিলম্বে ইনভয়েস যাচাই করুন।",
                    action_cta="View Courier Shipments",
                    action_url="/couriers",
                    metrics_snapshot={"unsettled_amount": str(unsettled_balance)},
                )
                db.add(alert)

        # 3. High Return Rate Alert
        if return_rate >= 25.0:
            stmt = select(ExecutiveAlert).where(
                and_(
                    ExecutiveAlert.tenant_id == tenant_id,
                    ExecutiveAlert.alert_type == AlertType.HIGH_RETURN.value,
                    ExecutiveAlert.is_dismissed == False,
                )
            )
            existing = (await db.execute(stmt)).scalar_one_or_none()
            if not existing:
                alert = ExecutiveAlert(
                    tenant_id=tenant_id,
                    alert_type=AlertType.HIGH_RETURN.value,
                    severity=AlertSeverity.CRITICAL.value,
                    title=f"High Return Rate Alert ({return_rate}%)",
                    message=f"পার্সেল রিটার্ন রেট {return_rate}% অতিক্রম করেছে। ফেক অর্ডার ও রিটার্ন ফ্রড রোধে অর্ডার ভেরিফিকেশন জোরদার করুন।",
                    action_cta="Check CRM Risk Tags",
                    action_url="/crm",
                    metrics_snapshot={"return_rate": return_rate},
                )
                db.add(alert)

        await db.commit()

    @classmethod
    async def dismiss_alert(
        cls, db: AsyncSession, tenant_id: str, alert_id: str
    ) -> bool:
        """Dismisses an executive notification alert."""
        stmt = select(ExecutiveAlert).where(
            and_(
                ExecutiveAlert.tenant_id == tenant_id,
                ExecutiveAlert.id == alert_id,
            )
        )
        res = await db.execute(stmt)
        alert = res.scalar_one_or_none()
        if not alert:
            return False

        alert.is_dismissed = True
        alert.dismissed_at = datetime.utcnow()
        await db.commit()
        return True

    @classmethod
    async def generate_ai_briefing(
        cls,
        db: AsyncSession,
        tenant_id: str,
        request: AIBriefingGenerateRequest,
    ) -> AIBriefingResponse:
        """
        Module 10 Day 37: AI Business Analyst Engine.
        Analyzes the full business state (P&L, ROAS, Courier Returns, OPEX, CRM) and produces
        an executive diagnostic report in natural, professional Bengali with concrete action items.
        """
        overview = await cls.get_executive_overview(
            db=db,
            tenant_id=tenant_id,
            date_range=request.date_range or "last_7_days",
        )
        kpis = overview.kpis

        # 1. Compute Business Health Score (0 - 100)
        health_score = 100
        if kpis.net_margin_percent < 10.0:
            health_score -= 20
        elif kpis.net_margin_percent < 20.0:
            health_score -= 10

        if kpis.delivery_success_rate < 60.0 and (kpis.delivered_orders + kpis.returned_orders > 0):
            health_score -= 25
        elif kpis.delivery_success_rate < 75.0 and (kpis.delivered_orders + kpis.returned_orders > 0):
            health_score -= 15

        if len(overview.bleeding_campaigns) > 0:
            health_score -= min(len(overview.bleeding_campaigns) * 10, 25)

        if kpis.real_delivered_roas < kpis.break_even_roas and kpis.total_ad_spend > 0:
            health_score -= 15

        health_score = max(20, min(100, health_score))

        # Check for clean brand-new workspace (zero orders and zero ad spend)
        is_fresh_workspace = (
            kpis.total_ad_spend == Decimal("0.00")
            and kpis.delivered_revenue == Decimal("0.00")
            and kpis.total_orders == 0
        )

        if is_fresh_workspace:
            health_score = 100
            exec_summary = (
                "স্বাগতম ProfitPulse-এ! আপনার স্টোর ওয়ার্কস্পেস সফলভাবে সক্রিয় হয়েছে। "
                "প্রকৃত লাভ-ক্ষতি ও সঠিক আরওএএস (ROAS) ট্র্যাক করতে মেটা অ্যাড অ্যাকাউন্ট কানেক্ট করুন "
                "অথবা আপনার প্রোডাক্ট ক্যাটালগ ও কুরিয়ার পার্সেল যুক্ত করুন।"
            )
            findings = [
                "বর্তমানে কোনো মেটা বিজ্ঞাপন ক্যাম্পেইন বা খরচ কানেক্ট করা হয়নি।",
                "অর্ডারের তথ্য যুক্ত হলে স্বয়ংক্রিয়ভাবে কুরিয়ার ডেলিভারি ও নিট প্রফিট বিশ্লেষণ শুরু হবে।",
            ]
            action_items = [
                "🔗 মেটা অ্যাড সেটিংসে গিয়ে ফেসবুক অ্যাড অ্যাকাউন্ট কানেক্ট করুন।",
                "📦 প্রোডাক্ট ক্যাটালগে পণ্যের পাইকারি ও প্যাকেজিং খরচ (COGS) ইনপুট দিন।",
                "🚚 স্টিডফাস্ট বা পাঠাও কুরিয়ার এপিআই ক্রেডেনশিয়াল যুক্ত করুন।",
            ]
        else:
            # 2. Executive Summary in Bengali
            exec_summary = (
                f"চলতি সময়ে আপনার মোট ডেলিভার্ড রেভিনিউ ৳{kpis.delivered_revenue:,.2f} এবং নিট লাভ ৳{kpis.net_profit:,.2f} "
                f"(নিট মার্জিন {kpis.net_margin_percent}%)। মেটা অ্যাড স্পেন্ড ৳{kpis.total_ad_spend:,.2f} এর বিপরীতে "
                f"রিয়েল ডেলিভার্ড ROAS অর্জিত হয়েছে {kpis.real_delivered_roas:.2f}x, যেখানে প্রফিটেবল থাকার ব্রেক-ইভেন বেঞ্চমার্ক "
                f"হলো {kpis.break_even_roas:.2f}x। ব্যবসায়িক ওভারঅল হেলথ স্কোর: {health_score}/১০০।"
            )

            # 3. Key Analytical Findings
            findings: List[str] = []
            if overview.data_quality and not overview.data_quality.is_complete:
                first = next(i for i in overview.data_quality.issues if i.severity != "info")
                findings.append(f"⚠️ হিসাব এখনো অসম্পূর্ণ: {first.message}")
            # Finding 1: Logistics & Delivery
            if kpis.delivered_orders + kpis.returned_orders > 0:
                findings.append(
                    f"কুরিয়ার ডেলিভারি সাকসেস রেট {kpis.delivery_success_rate}% এবং রিটার্ন রেট {kpis.return_rate}%। "
                    f"মোট {kpis.delivered_orders}টি সফল ডেলিভারি ও {kpis.returned_orders}টি পার্সেল রিটার্ন এসেছে।"
                )
            else:
                findings.append("বর্তমানে ডেলিভারি ট্রানজিশন পর্যবেক্ষণাধীন রয়েছে।")

            # Finding 2: ROAS Discrepancy / Attribution
            if kpis.total_ad_spend > 0:
                if kpis.meta_claimed_roas > kpis.real_delivered_roas:
                    diff = round(kpis.meta_claimed_roas - kpis.real_delivered_roas, 2)
                    findings.append(
                        f"মেটা ড্যাশবোর্ডে ক্লেইম করা ROAS ({kpis.meta_claimed_roas:.2f}x) এর তুলনায় ডেলিভার্ড গ্রাউন্ড-ট্রুথ "
                        f"ROAS ({kpis.real_delivered_roas:.2f}x) প্রায় {diff}x কম। এর প্রধান কারণ রিটার্ন হওয়া পার্সেল ও অনাদায়ি COD।"
                    )
                else:
                    findings.append(
                        f"অ্যাডভারটাইজিং ডেলিভার্ড ROAS ({kpis.real_delivered_roas:.2f}x) স্বাস্থ্যকর অবস্থানে রয়েছে।"
                    )

            # Finding 3: Bleeding Campaigns
            losing = [c for c in overview.bleeding_campaigns if c.severity == "critical"]
            if losing:
                findings.append(
                    f"সিস্টেম {len(losing)}টি ব্লিডিং ক্যাম্পেইন শনাক্ত করেছে যেখানে বাজেট অপচয় হচ্ছে "
                    f"(যেমন: '{losing[0].campaign_name}')।"
                )
            else:
                findings.append("চলমান মেটা ক্যাম্পেইনগুলোতে গুরুতর কোন ব্লিডিং বা বাজেট লিকেজ পাওয়া যায়নি।")

            # Finding 4: Courier Cash
            if kpis.unsettled_courier_balance > Decimal("0.00"):
                findings.append(
                    f"কুরিয়ার কোম্পানিগুলোর কাছে ৳{kpis.unsettled_courier_balance:,.2f} ক্যাশ অন ডেলিভারি (COD) টাকা আটকে আছে।"
                )

            # 4. Actionable Prioritized Recommendations
            action_items: List[str] = []
            if losing:
                action_items.append(
                    f"🚨 অবিলম্বে ব্লিডিং ক্যাম্পেইন '{losing[0].campaign_name}' পজ (Pause) করুন যাতে প্রতিদিনের বাজেট ড্রেন বন্ধ হয়।"
                )
            if kpis.return_rate >= 20.0:
                action_items.append(
                    "📦 হাই রিটার্ন জোনে (চট্টগ্রাম/সিলেট/গ্রামাঞ্চলে) পাঠানোর আগে ডেলিভারি চার্জ বিকাশ/নগদে বাধ্যতামূলক অগ্রিম সংগ্রহ করুন।"
                )
            if kpis.unsettled_courier_balance >= Decimal("15000.00"):
                action_items.append(
                    f"💳 স্টিডফাস্ট/পাঠাও কুরিয়ারের সাথে যোগাযোগ করে ৳{kpis.unsettled_courier_balance:,.2f} রেমিট্যান্স দ্রুত ব্যাংক ট্রান্সফার নিশ্চিত করুন।"
                )
            if kpis.real_delivered_roas >= kpis.break_even_roas and kpis.real_delivered_roas > 2.0:
                action_items.append(
                    "🚀 লাভজনক পারফর্মিং ক্যাম্পেইনগুলোর দৈনিক বাজেট ধাপে ধাপে ২০% বাড়িয়ে বিজনেস স্কেল করুন।"
                )
            if kpis.repeat_rate_percent < 15.0:
                action_items.append(
                    "📱 ড্যাশবোর্ড থেকে ডেলিভারি সম্পন্ন হওয়া গ্রাহকদের কাছে স্বয়ংক্রিয় রিভিউ ও পরবর্তী অর্ডারে ডিসকাউন্ট SMS পাঠান।"
                )

            if not action_items:
                action_items.append("আপনার ব্যবসায়িক মেট্রিক্স ভারসাম্যপূর্ণ। বর্তমান স্ট্র্যাটেজি বজায় রাখুন।")

        # 5. Persist Briefing to Database
        briefing = AIBriefing(
            tenant_id=tenant_id,
            date_range=request.date_range or "last_7_days",
            health_score=health_score,
            executive_summary=exec_summary,
            key_findings=findings,
            action_items=action_items,
            source_metrics={
                "net_profit": str(kpis.net_profit),
                "delivered_revenue": str(kpis.delivered_revenue),
                "ad_spend": str(kpis.total_ad_spend),
                "real_delivered_roas": kpis.real_delivered_roas,
                "delivery_success_rate": kpis.delivery_success_rate,
            },
        )
        db.add(briefing)
        await db.commit()
        await db.refresh(briefing)

        return AIBriefingResponse(
            id=briefing.id,
            date_range=briefing.date_range,
            health_score=briefing.health_score,
            executive_summary=briefing.executive_summary,
            key_findings=briefing.key_findings,
            action_items=briefing.action_items,
            created_at=briefing.created_at,
            generated_at=briefing.created_at,
        )

    @classmethod
    async def get_latest_ai_briefing(
        cls, db: AsyncSession, tenant_id: str
    ) -> Optional[AIBriefingResponse]:
        """Fetches the latest cached AI briefing report."""
        stmt = (
            select(AIBriefing)
            .where(AIBriefing.tenant_id == tenant_id)
            .order_by(desc(AIBriefing.created_at))
            .limit(1)
        )
        res = await db.execute(stmt)
        briefing = res.scalar_one_or_none()
        if not briefing:
            return None
        return AIBriefingResponse(
            id=briefing.id,
            date_range=briefing.date_range,
            health_score=briefing.health_score,
            executive_summary=briefing.executive_summary,
            key_findings=briefing.key_findings or [],
            action_items=briefing.action_items or [],
            created_at=briefing.created_at,
            generated_at=briefing.created_at,
        )
