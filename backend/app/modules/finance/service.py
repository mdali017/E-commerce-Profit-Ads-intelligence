import csv
import io
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import List, Optional, Tuple, Dict
from sqlalchemy import select, and_, or_, func, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import local_today, utc_bounds, utc_offset
from app.core.redis import get_cache, set_cache, invalidate_money_caches
from app.modules.ads.attribution import match_campaign
from app.modules.ads.connector import MetaMarketingConnector
from app.modules.ads.models import MetaAdAccount, MetaDailyInsight, MetaCampaign
from app.modules.couriers.models import CourierShipment
from app.modules.finance.ledger import (
    DayLine,
    Ledger,
    build_ledger,
    closing_date_expr,
    load_expenses,
    spread_expenses,
)
from app.modules.finance.models import OperatingExpense
from app.modules.finance.schemas import (
    ExpenseCreate,
    ExpenseUpdate,
    DataQuality,
    DataQualityIssue,
    PnLSummaryResponse,
    PnLWaterfallItem,
    PnLTimeSeriesPoint,
    BreakEvenAnalysisResponse,
    ProductPnLItem,
    CampaignPnLItem,
)
from app.modules.orders import money
from app.modules.orders.models import Order, OrderItem, OrderStatus, OrderAttribution

# The background job refreshes ad spend hourly, so anything older than this means it is failing
ADS_STALE_AFTER = timedelta(hours=6)


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class FinanceService:
    """
    Module 7: Profit & Loss (P&L) Engine & Financial Intelligence.
    Computes mathematical waterfall, daily trends, OPEX proration, Break-even ROAS,
    and product/campaign profitability breakdowns.
    """

    # ==========================================
    # 1. Operating Expense Management
    # ==========================================

    @classmethod
    async def create_expense(
        cls, db: AsyncSession, tenant_id: str, expense_in: ExpenseCreate
    ) -> OperatingExpense:
        expense = OperatingExpense(
            tenant_id=tenant_id,
            title=expense_in.title,
            category=expense_in.category,
            amount=expense_in.amount,
            expense_date=expense_in.expense_date,
            is_recurring=expense_in.is_recurring,
            recurrence_period=expense_in.recurrence_period,
            notes=expense_in.notes,
        )
        db.add(expense)
        await db.commit()
        await db.refresh(expense)
        await invalidate_money_caches(tenant_id)
        return expense

    @classmethod
    async def get_expenses(
        cls,
        db: AsyncSession,
        tenant_id: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        category: Optional[str] = None,
    ) -> List[OperatingExpense]:
        conditions = [OperatingExpense.tenant_id == tenant_id]
        if start_date:
            # A monthly rent that began earlier is still being charged in this period
            conditions.append(
                or_(OperatingExpense.expense_date >= start_date, OperatingExpense.is_recurring.is_(True))
            )
        if end_date:
            conditions.append(OperatingExpense.expense_date <= end_date)
        if category:
            conditions.append(OperatingExpense.category == category)

        stmt = (
            select(OperatingExpense)
            .where(and_(*conditions))
            .order_by(OperatingExpense.expense_date.desc(), OperatingExpense.created_at.desc())
        )
        res = await db.execute(stmt)
        return res.scalars().all()

    @classmethod
    async def get_expense(
        cls, db: AsyncSession, tenant_id: str, expense_id: str
    ) -> Optional[OperatingExpense]:
        stmt = select(OperatingExpense).where(
            and_(
                OperatingExpense.tenant_id == tenant_id,
                OperatingExpense.id == expense_id,
            )
        )
        res = await db.execute(stmt)
        return res.scalar_one_or_none()

    @classmethod
    async def update_expense(
        cls, db: AsyncSession, tenant_id: str, expense_id: str, update_in: ExpenseUpdate
    ) -> Optional[OperatingExpense]:
        expense = await cls.get_expense(db, tenant_id, expense_id)
        if not expense:
            return None

        update_data = update_in.model_dump(exclude_unset=True)
        for key, val in update_data.items():
            setattr(expense, key, val)

        await db.commit()
        await db.refresh(expense)
        await invalidate_money_caches(tenant_id)
        return expense

    @classmethod
    async def delete_expense(
        cls, db: AsyncSession, tenant_id: str, expense_id: str
    ) -> bool:
        expense = await cls.get_expense(db, tenant_id, expense_id)
        if not expense:
            return False

        await db.delete(expense)
        await db.commit()
        await invalidate_money_caches(tenant_id)
        return True

    @classmethod
    async def calculate_operating_expenses_for_period(
        cls, db: AsyncSession, tenant_id: str, start_date: date, end_date: date
    ) -> Decimal:
        """
        PRD Rule PNL-04: one-time expenses inside the window plus recurring ones prorated per day
        from their start date. Non-Meta marketing is reported as ad spend, not here.
        """
        days = spread_expenses(await load_expenses(db, tenant_id, end_date), start_date, end_date)
        return _money(sum((d["opex"] for d in days.values()), Decimal("0")))

    # ==========================================
    # 2. Mathematical P&L Waterfall Engine
    # ==========================================

    @classmethod
    async def get_pnl_summary(
        cls,
        db: AsyncSession,
        tenant_id: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        date_basis: str = "delivery_date",
    ) -> PnLSummaryResponse:
        """
        Executes the P&L Waterfall Formula from PRD Section 13.1 on top of the daily ledger.
        """
        start_date, end_date = await cls._resolve_period(db, tenant_id, start_date, end_date, 30)

        cache_key = f"pnl:summary:{tenant_id}:{date_basis}:{start_date.isoformat()}:{end_date.isoformat()}"
        cached = await get_cache(cache_key)
        if cached:
            try:
                return PnLSummaryResponse(**cached)
            except Exception:
                pass

        ledger = await build_ledger(db, tenant_id, start_date, end_date, date_basis)
        t = ledger.total
        cfg = ledger.settings

        # Orders placed in the period, whatever happened to them since
        start_utc, end_utc = utc_bounds(start_date, end_date, utc_offset(cfg.timezone, end_date))
        placed = (
            await db.execute(
                select(
                    func.count(Order.id).label("orders"),
                    func.coalesce(func.sum(Order.total_amount), Decimal("0.00")).label("value"),
                ).where(
                    and_(
                        Order.tenant_id == tenant_id,
                        Order.order_date >= start_utc,
                        Order.order_date < end_utc,
                    )
                )
            )
        ).one()

        delivered_revenue = _money(t.revenue)
        total_cogs = _money(t.cogs)
        courier_charges = _money(t.courier)
        packaging_handling_fees = _money(t.packing)
        payment_gateway_fees = _money(t.gateway)
        total_ad_spend = _money(t.ads)
        operating_expenses = _money(t.opex)

        # Both views start from a figure that really adds up to delivered revenue
        if date_basis == "order_date":
            gross_sales = _money(Decimal(str(placed.value)))
            lost_label = "Cancelled, Returned & Still Open"
        else:
            gross_sales = _money(t.sales_value)
            lost_label = "Cancelled & Returned"
        cancelled_returned_amount = gross_sales - delivered_revenue

        gross_profit = delivered_revenue - total_cogs
        variable_costs = total_cogs + courier_charges + packaging_handling_fees + payment_gateway_fees
        contribution_profit = delivered_revenue - variable_costs - total_ad_spend
        net_profit = contribution_profit - operating_expenses
        total_expenses = variable_costs + total_ad_spend + operating_expenses

        def pct(amt: Decimal) -> float:
            return round(float(amt / delivered_revenue) * 100, 2) if delivered_revenue > 0 else 0.0

        # Break-even ROAS = revenue / what is left of it after product, courier and fees
        margin_before_ads = delivered_revenue - variable_costs
        breakeven_roas = (
            round(float(delivered_revenue / margin_before_ads), 2)
            if delivered_revenue > 0 and margin_before_ads > 0
            else 0.0
        )
        actual_delivered_roas = (
            round(float(delivered_revenue / total_ad_spend), 2) if total_ad_spend > 0 else 0.0
        )
        finished = t.delivered + t.returned
        delivery_rate_percent = round((t.delivered / finished) * 100, 2) if finished > 0 else 0.0

        def line(name: str, amount: Decimal, kind: str) -> PnLWaterfallItem:
            return PnLWaterfallItem(
                line_name=name,
                amount=-amount if kind == "deduction" else amount,
                percentage_of_revenue=pct(amount),
                type=kind,
            )

        waterfall: List[PnLWaterfallItem] = [
            line("Gross Sales", gross_sales, "metric"),
            line(lost_label, cancelled_returned_amount, "deduction"),
            line("Delivered Revenue", delivered_revenue, "subtotal"),
            line("Product Cost (COGS)", total_cogs, "deduction"),
            line("Gross Profit", gross_profit, "subtotal"),
            line("Courier Charges", courier_charges, "deduction"),
            line("Packaging & Handling", packaging_handling_fees, "deduction"),
            line("Payment Gateway Fees", payment_gateway_fees, "deduction"),
            line("Ad Spend (Meta & Channels)", total_ad_spend, "deduction"),
            line("Contribution Profit", contribution_profit, "subtotal"),
            line("Operating Expenses (OPEX)", operating_expenses, "deduction"),
            line("Net Profit / Loss", net_profit, "subtotal"),
        ]

        resp = PnLSummaryResponse(
            currency=cfg.currency,
            date_basis=date_basis,
            start_date=start_date,
            end_date=end_date,
            total_orders_placed=placed.orders,
            delivered_orders_count=t.delivered,
            cancelled_orders_count=t.cancelled,
            returned_orders_count=t.returned,
            delivery_rate_percent=delivery_rate_percent,
            gross_sales=gross_sales,
            cancelled_returned_amount=cancelled_returned_amount,
            delivered_revenue=delivered_revenue,
            total_cogs=total_cogs,
            gross_profit=gross_profit,
            gross_margin_percent=pct(gross_profit),
            courier_charges=courier_charges,
            packaging_handling_fees=packaging_handling_fees,
            payment_gateway_fees=payment_gateway_fees,
            ad_spend=total_ad_spend,
            contribution_profit=contribution_profit,
            contribution_margin_percent=pct(contribution_profit),
            operating_expenses=operating_expenses,
            total_expenses=total_expenses,
            net_profit=net_profit,
            net_margin_percent=pct(net_profit),
            breakeven_roas=breakeven_roas,
            actual_delivered_roas=actual_delivered_roas,
            waterfall=waterfall,
            data_quality=await cls._assess_data_quality(db, tenant_id, ledger, t),
        )
        await set_cache(cache_key, resp.model_dump(mode="json"), ttl_seconds=180)
        return resp

    @staticmethod
    async def _resolve_period(
        db: AsyncSession,
        tenant_id: str,
        start_date: Optional[date],
        end_date: Optional[date],
        default_days: int,
    ) -> Tuple[date, date]:
        if not end_date:
            end_date = local_today((await money.load_money_settings(db, tenant_id)).timezone)
        if not start_date:
            start_date = end_date - timedelta(days=default_days - 1)
        return start_date, max(start_date, end_date)

    @staticmethod
    async def _assess_data_quality(
        db: AsyncSession, tenant_id: str, ledger: Ledger, t: DayLine
    ) -> DataQuality:
        """Lists what is missing or estimated, so the owner knows how far to trust the net profit."""
        cfg = ledger.settings
        issues: List[DataQualityIssue] = []

        def add(code: str, count: int, message: str, action_url: str, severity: str = "warning") -> None:
            issues.append(
                DataQualityIssue(code=code, count=count, message=message, action_url=action_url, severity=severity)
            )

        if t.missing_cost_orders:
            add(
                "missing_cost",
                t.missing_cost_orders,
                f"{t.missing_cost_orders}টি ডেলিভারি হওয়া অর্ডারে পণ্যের কেনা দাম বসানো নেই "
                f"(বিক্রি ৳{t.missing_cost_revenue:,.0f})। "
                "তাই লাভ আসলের চেয়ে বেশি (বা ক্ষতি কম) দেখাচ্ছে। পণ্যের তালিকায় বা অর্ডার এডিট করে দাম বসান।",
                "/products",
                "critical",
            )

        accounts = (
            await db.execute(
                select(MetaAdAccount).where(
                    and_(MetaAdAccount.tenant_id == tenant_id, MetaAdAccount.is_active == True)
                )
            )
        ).scalars().all()
        currencies = {(a.currency or cfg.currency).upper() for a in accounts} - {cfg.currency}
        if "USD" in currencies and not cfg.usd_rate_is_set:
            add(
                "usd_rate_missing",
                1,
                f"ডলারের দাম বসানো নেই। আপাতত 1 ডলার = ৳{cfg.usd_rate:.0f} ধরে বিজ্ঞাপন খরচ হিসাব হয়েছে।",
                "/settings/workspace",
            )
        unsupported = sorted(currencies - {"USD"})
        if unsupported:
            add(
                "ad_currency_unsupported",
                len(unsupported),
                f"{', '.join(unsupported)} মুদ্রার বিজ্ঞাপন খরচ {cfg.currency}-তে বদলানো যায়নি, তাই খরচের অঙ্ক ভুল হতে পারে।",
                "/ads",
                "critical",
            )
        stale_before = datetime.utcnow() - ADS_STALE_AFTER
        stale = [
            a for a in accounts
            if not MetaMarketingConnector._is_mock_token(a.access_token)
            and (a.last_sync_error or not a.last_synced_at or a.last_synced_at < stale_before)
        ]
        if stale:
            add(
                "ads_stale",
                len(stale),
                f"{len(stale)}টি বিজ্ঞাপন অ্যাকাউন্টের খরচ আপডেট হচ্ছে না। নতুন খরচ বাদ থাকলে লাভ বেশি দেখাবে।",
                "/ads",
                "critical",
            )

        if t.estimated_courier_orders:
            add(
                "courier_fee_estimated",
                t.estimated_courier_orders,
                f"{t.estimated_courier_orders}টি পার্সেলে কুরিয়ারের আসল চার্জ জানা নেই, প্রতিটিতে ৳{cfg.delivery_fee:.0f} ধরা হয়েছে।",
                "/settings/workspace",
                "info" if cfg.delivery_fee_is_set else "warning",
            )
        if t.unknown_return_fee_orders:
            add(
                "return_fee_missing",
                t.unknown_return_fee_orders,
                f"{t.unknown_return_fee_orders}টি ফেরত পার্সেলের ফেরত-চার্জ জানা নেই, তাই ৳0 ধরা হয়েছে।",
                "/settings/workspace",
            )
        if t.unknown_partial_orders:
            add(
                "partial_amount_unknown",
                t.unknown_partial_orders,
                f"{t.unknown_partial_orders}টি আংশিক ডেলিভারিতে কত টাকা আদায় হয়েছে জানা নেই, তাই পুরো বিল ধরা হয়েছে। অর্ডারে আসল টাকাটা বসান।",
                "/orders",
                "critical",
            )
        if t.estimated_partial_orders:
            add(
                "partial_cost_estimated",
                t.estimated_partial_orders,
                f"{t.estimated_partial_orders}টি আংশিক ডেলিভারিতে গ্রাহক কোন পণ্য রেখেছেন জানা নেই, পণ্যের খরচ আনুপাতিক হারে ধরা হয়েছে।",
                "/orders",
                "info",
            )

        on_the_way = (
            await db.execute(
                select(
                    func.count(Order.id).label("orders"),
                    func.coalesce(func.sum(Order.total_amount), Decimal("0.00")).label("value"),
                ).where(and_(Order.tenant_id == tenant_id, Order.status == OrderStatus.IN_COURIER.value))
            )
        ).one()

        return DataQuality(
            is_complete=not any(i.severity != "info" for i in issues),
            issues=issues,
            in_transit_orders=on_the_way.orders,
            in_transit_value=Decimal(str(on_the_way.value)),
            ads_last_synced_at=min((a.last_synced_at for a in accounts if a.last_synced_at), default=None),
        )

    # ==========================================
    # 3. Daily Profit & Loss Trend Timeseries
    # ==========================================

    @classmethod
    async def get_pnl_timeseries(
        cls,
        db: AsyncSession,
        tenant_id: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        date_basis: str = "delivery_date",
    ) -> List[PnLTimeSeriesPoint]:
        """
        Generates day-by-day profitability data points for trend bar charts.
        Profitable days render green, loss-making days render red.
        """
        start_date, end_date = await cls._resolve_period(db, tenant_id, start_date, end_date, 14)
        ledger = await build_ledger(db, tenant_id, start_date, end_date, date_basis)
        return [
            PnLTimeSeriesPoint(
                report_date=day,
                delivered_orders=line.delivered,
                delivered_revenue=_money(line.revenue),
                cogs=_money(line.cogs),
                courier_cost=_money(line.courier),
                packaging_handling=_money(line.packing),
                payment_gateway_fees=_money(line.gateway),
                ad_spend=_money(line.ads),
                operating_expense=_money(line.opex),
                gross_profit=_money(line.revenue - line.cogs),
                net_profit=_money(line.net_profit),
                is_profitable=line.net_profit >= 0,
            )
            for day, line in sorted(ledger.days.items())
        ]

    # ==========================================
    # 4. Break-Even Benchmark & Analysis
    # ==========================================

    @classmethod
    async def get_breakeven_analysis(
        cls,
        db: AsyncSession,
        tenant_id: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        date_basis: str = "delivery_date",
    ) -> BreakEvenAnalysisResponse:
        """
        Computes the Break-even ROAS benchmark and compares it against actual delivered ROAS.
        """
        summary = await cls.get_pnl_summary(db, tenant_id, start_date, end_date, date_basis)
        delivered_revenue = summary.delivered_revenue
        variable_costs = summary.total_cogs + summary.courier_charges + summary.packaging_handling_fees + summary.payment_gateway_fees

        var_ratio = float(variable_costs / delivered_revenue) if delivered_revenue > 0 else 0.0
        gross_margin_ratio = float((delivered_revenue - variable_costs) / delivered_revenue) if delivered_revenue > 0 else 0.0

        breakeven_roas = summary.breakeven_roas
        actual_delivered_roas = summary.actual_delivered_roas

        if breakeven_roas > 0:
            safety_margin = round(((actual_delivered_roas - breakeven_roas) / breakeven_roas) * 100, 2)
        else:
            safety_margin = 0.0

        if actual_delivered_roas > breakeven_roas:
            status = "profitable"
            recommended_action = f"Campaigns are operating comfortably above break-even ({actual_delivered_roas}x vs {breakeven_roas}x). Scaling ad budgets is mathematically safe."
        elif actual_delivered_roas == breakeven_roas and breakeven_roas > 0:
            status = "break_even"
            recommended_action = "Currently trading at exact break-even. Optimize ad creative or reduce courier return rates before increasing spend."
        else:
            status = "loss_making"
            recommended_action = f"Actual delivered ROAS ({actual_delivered_roas}x) is below break-even threshold ({breakeven_roas}x). Immediate ad budget reduction or product price increase required."

        return BreakEvenAnalysisResponse(
            delivered_revenue=delivered_revenue,
            variable_costs=variable_costs,
            variable_cost_ratio=round(var_ratio, 4),
            gross_margin_ratio=round(gross_margin_ratio, 4),
            breakeven_roas=breakeven_roas,
            actual_delivered_roas=actual_delivered_roas,
            safety_margin_percent=safety_margin,
            status=status,
            recommended_action=recommended_action,
        )

    # ==========================================
    # 5. Product & Campaign Profitability Breakdown
    # ==========================================

    @classmethod
    async def get_product_pnl_breakdown(
        cls,
        db: AsyncSession,
        tenant_id: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> List[ProductPnLItem]:
        """
        Ranks products by real Delivered Revenue and Gross Profit contributions.
        """
        start_date, end_date = await cls._resolve_period(db, tenant_id, start_date, end_date, 30)
        cfg = await money.load_money_settings(db, tenant_id)
        start_utc, end_utc = utc_bounds(start_date, end_date, utc_offset(cfg.timezone, end_date))
        closed = closing_date_expr("delivery_date")

        # On a partial delivery only the share the customer kept counts as sold
        kept = money.kept_ratio_expr()
        rows = (
            select(
                OrderItem.product_id,
                OrderItem.product_name,
                OrderItem.sku,
                OrderItem.quantity.label("units"),
                (OrderItem.total_price * kept).label("revenue"),
                (func.coalesce(OrderItem.unit_cost_price, Decimal("0.00")) * OrderItem.quantity * kept).label("cogs"),
            )
            .join(Order, OrderItem.order_id == Order.id)
            .where(
                and_(
                    Order.tenant_id == tenant_id,
                    Order.status == OrderStatus.DELIVERED.value,
                    closed >= start_utc,
                    closed < end_utc,
                )
            )
            .subquery()
        )
        stmt = (
            select(
                rows.c.product_id,
                rows.c.product_name,
                rows.c.sku,
                func.sum(rows.c.units).label("total_units"),
                func.sum(rows.c.revenue).label("total_revenue"),
                func.sum(rows.c.cogs).label("total_cogs"),
            )
            .group_by(rows.c.product_id, rows.c.product_name, rows.c.sku)
            .order_by(desc("total_revenue"))
        )

        items: List[ProductPnLItem] = []
        for r in (await db.execute(stmt)).all():
            rev = _money(Decimal(str(r.total_revenue or 0)))
            cogs = _money(Decimal(str(r.total_cogs or 0)))
            gp = rev - cogs
            items.append(
                ProductPnLItem(
                    product_id=r.product_id,
                    product_name=r.product_name,
                    sku=r.sku,
                    units_sold=int(r.total_units or 0),
                    delivered_revenue=rev,
                    cogs=cogs,
                    gross_profit=gp,
                    gross_margin_percent=round(float(gp / rev) * 100, 2) if rev > 0 else 0.0,
                )
            )
        return items

    @classmethod
    async def get_campaign_pnl_breakdown(
        cls,
        db: AsyncSession,
        tenant_id: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> List[CampaignPnLItem]:
        """
        Calculates Net Contribution and POAS per Meta campaign. Each order counts for one campaign only.
        """
        start_date, end_date = await cls._resolve_period(db, tenant_id, start_date, end_date, 30)
        cfg = await money.load_money_settings(db, tenant_id)
        start_utc, end_utc = utc_bounds(start_date, end_date, utc_offset(cfg.timezone, end_date))
        closed = closing_date_expr("delivery_date")

        campaigns = (
            await db.execute(select(MetaCampaign).where(MetaCampaign.tenant_id == tenant_id))
        ).scalars().all()

        spend_rows = (
            select(
                MetaDailyInsight.campaign_id,
                (MetaDailyInsight.spend * money.fx_expr(cfg)).label("spend"),
            )
            .join(MetaAdAccount, MetaDailyInsight.ad_account_id == MetaAdAccount.id)
            .where(
                and_(
                    MetaDailyInsight.tenant_id == tenant_id,
                    MetaDailyInsight.report_date >= start_date,
                    MetaDailyInsight.report_date <= end_date,
                )
            )
            .subquery()
        )
        spend_res = await db.execute(
            select(spend_rows.c.campaign_id, func.sum(spend_rows.c.spend).label("spend")).group_by(
                spend_rows.c.campaign_id
            )
        )
        spend_by_campaign = {r.campaign_id: Decimal(str(r.spend or 0)) for r in spend_res.all()}

        shipment_cost = (
            select(func.sum(money.shipment_cost_expr(cfg)))
            .select_from(CourierShipment)
            .where(and_(CourierShipment.order_id == Order.id, money.shipment_is_charged_expr()))
            .correlate(Order)
            .scalar_subquery()
        )
        order_rows = await db.execute(
            select(
                OrderAttribution.campaign_id,
                OrderAttribution.utm_campaign,
                money.revenue_expr().label("revenue"),
                money.cogs_expr().label("cogs"),
                (money.packing_expr() + func.coalesce(shipment_cost, cfg.delivery_fee)).label("courier_pack"),
            )
            .join(Order, OrderAttribution.order_id == Order.id)
            .where(
                and_(
                    Order.tenant_id == tenant_id,
                    Order.status == OrderStatus.DELIVERED.value,
                    closed >= start_utc,
                    closed < end_utc,
                )
            )
        )
        totals: Dict[str, List[Decimal]] = {}
        for r in order_rows.all():
            cid = match_campaign(r.campaign_id, r.utm_campaign, campaigns)
            if cid:
                acc = totals.setdefault(cid, [Decimal("0")] * 3)
                for i, v in enumerate((r.revenue, r.cogs, r.courier_pack)):
                    acc[i] += Decimal(str(v or 0))

        items: List[CampaignPnLItem] = []
        for camp in campaigns:
            spend = _money(spend_by_campaign.get(camp.campaign_id, Decimal("0")))
            revenue, cogs, courier_pack = (
                _money(v) for v in totals.get(camp.campaign_id, [Decimal("0")] * 3)
            )
            gross_profit = revenue - cogs
            items.append(
                CampaignPnLItem(
                    campaign_id=camp.campaign_id,
                    campaign_name=camp.name,
                    ad_spend=spend,
                    delivered_revenue=revenue,
                    cogs=cogs,
                    courier_packaging_cost=courier_pack,
                    gross_profit=gross_profit,
                    net_contribution=gross_profit - courier_pack - spend,
                    delivered_roas=round(float(revenue / spend), 2) if spend > 0 else 0.0,
                    poas=round(float(gross_profit / spend), 2) if spend > 0 else 0.0,
                )
            )

        return items

    # ==========================================
    # 6. One-Click P&L CSV Export
    # ==========================================

    @classmethod
    async def generate_pnl_csv(
        cls,
        db: AsyncSession,
        tenant_id: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        date_basis: str = "delivery_date",
    ) -> str:
        """
        Exports full Waterfall P&L statement to formatted CSV.
        """
        summary = await cls.get_pnl_summary(db, tenant_id, start_date, end_date, date_basis)
        output = io.StringIO()
        writer = csv.writer(output)

        writer.writerow(["E-commerce Profit & Ads Intelligence SaaS - Financial P&L Statement"])
        writer.writerow(["Period", f"{summary.start_date} to {summary.end_date}"])
        writer.writerow(["Date Basis", summary.date_basis])
        writer.writerow(["Currency", summary.currency])
        writer.writerow([])

        writer.writerow(["Waterfall Line Item", f"Amount ({summary.currency})", "% of Delivered Revenue", "Category Type"])
        for item in summary.waterfall:
            writer.writerow([item.line_name, f"{item.amount:.2f}", f"{item.percentage_of_revenue:.2f}%", item.type])

        writer.writerow([])
        writer.writerow(["Volume & Efficiency Benchmarks", "Value"])
        writer.writerow(["Total Orders Placed", summary.total_orders_placed])
        writer.writerow(["Delivered Orders", summary.delivered_orders_count])
        writer.writerow(["Cancelled Orders", summary.cancelled_orders_count])
        writer.writerow(["Returned Orders", summary.returned_orders_count])
        writer.writerow(["Delivery Success Rate", f"{summary.delivery_rate_percent}%"])
        writer.writerow(["Actual Delivered ROAS", f"{summary.actual_delivered_roas}x"])
        writer.writerow(["Break-even ROAS Benchmark", f"{summary.breakeven_roas}x"])

        return output.getvalue()
