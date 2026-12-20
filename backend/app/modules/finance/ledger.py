"""
Builds the day-by-day profit ledger. The P&L summary, the daily chart and the dashboard all read
from this one function, so the sum of the daily bars always equals the headline net profit.
"""
from dataclasses import dataclass, field, fields
from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, Iterable, List

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import as_date, local_day, utc_bounds, utc_offset
from app.modules.ads.models import MetaAdAccount, MetaDailyInsight
from app.modules.couriers.models import CourierShipment
from app.modules.finance.models import ExpenseCategory, OperatingExpense, RecurrencePeriod
from app.modules.orders import money
from app.modules.orders.models import FINAL_ORDER_STATUSES, Order, OrderStatus

ZERO = Decimal("0")
DELIVERED = OrderStatus.DELIVERED.value
RETURNED = OrderStatus.RETURNED.value


def _dec(value) -> Decimal:
    return Decimal(str(value or 0))


@dataclass
class DayLine:
    delivered: int = 0
    returned: int = 0
    cancelled: int = 0

    sales_value: Decimal = ZERO      # Billed value of the orders that closed this day
    revenue: Decimal = ZERO          # Money really earned from them
    cogs: Decimal = ZERO
    courier: Decimal = ZERO
    packing: Decimal = ZERO
    gateway: Decimal = ZERO
    meta_ads: Decimal = ZERO
    other_ads: Decimal = ZERO
    opex: Decimal = ZERO

    # What is estimated or unknown inside the figures above
    missing_cost_orders: int = 0
    missing_cost_revenue: Decimal = ZERO
    estimated_courier_orders: int = 0
    estimated_partial_orders: int = 0
    unknown_partial_orders: int = 0
    unknown_return_fee_orders: int = 0

    @property
    def ads(self) -> Decimal:
        return self.meta_ads + self.other_ads

    @property
    def expenses(self) -> Decimal:
        return self.cogs + self.courier + self.packing + self.gateway + self.ads + self.opex

    @property
    def net_profit(self) -> Decimal:
        return self.revenue - self.expenses


@dataclass
class Ledger:
    settings: money.MoneySettings
    days: Dict[date, DayLine] = field(default_factory=dict)

    @property
    def total(self) -> DayLine:
        out = DayLine()
        for line in self.days.values():
            for f in fields(DayLine):
                setattr(out, f.name, getattr(out, f.name) + getattr(line, f.name))
        return out


def closing_date_expr(date_basis: str):
    """delivery_date = the day the outcome happened; order_date = the day the customer ordered."""
    if date_basis == "order_date":
        return Order.order_date
    return func.coalesce(Order.closed_at, Order.updated_at)


def spread_expenses(
    expenses: Iterable[OperatingExpense], start: date, end: date
) -> Dict[date, Dict[str, Decimal]]:
    """
    Splits expenses over days as {day: {"opex": x, "ads": y}}. Non-Meta marketing counts as ad
    spend only. A recurring expense starts on its own date; it never reaches back before it.
    """
    out: Dict[date, Dict[str, Decimal]] = {}

    def add(day: date, bucket: str, amount: Decimal) -> None:
        out.setdefault(day, {"opex": ZERO, "ads": ZERO})[bucket] += amount

    for exp in expenses:
        bucket = "ads" if exp.category == ExpenseCategory.MARKETING_OTHER.value else "opex"
        amount = _dec(exp.amount)
        if not exp.is_recurring:
            if start <= exp.expense_date <= end:
                add(exp.expense_date, bucket, amount)
            continue
        days_in_cycle = Decimal("7") if exp.recurrence_period == RecurrencePeriod.WEEKLY.value else Decimal("30")
        day = max(start, exp.expense_date)
        while day <= end:
            add(day, bucket, amount / days_in_cycle)
            day += timedelta(days=1)
    return out


async def load_expenses(db: AsyncSession, tenant_id: str, end: date) -> List[OperatingExpense]:
    stmt = select(OperatingExpense).where(
        and_(OperatingExpense.tenant_id == tenant_id, OperatingExpense.expense_date <= end)
    )
    return list((await db.execute(stmt)).scalars().all())


async def build_ledger(
    db: AsyncSession,
    tenant_id: str,
    start: date,
    end: date,
    date_basis: str = "delivery_date",
) -> Ledger:
    cfg = await money.load_money_settings(db, tenant_id)
    offset = utc_offset(cfg.timezone, end)
    start_utc, end_utc = utc_bounds(start, end, offset)
    dialect = db.bind.dialect.name if db.bind is not None else "postgresql"

    ledger = Ledger(
        settings=cfg,
        days={start + timedelta(days=i): DayLine() for i in range((end - start).days + 1)},
    )
    closing_date = closing_date_expr(date_basis)
    closed_in_range = and_(
        Order.tenant_id == tenant_id,
        Order.status.in_(FINAL_ORDER_STATUSES),
        closing_date >= start_utc,
        closing_date < end_utc,
    )
    day_col = local_day(closing_date, offset, dialect)

    # 1. One light row per closed order, then summed by day and outcome
    o = (
        select(
            day_col.label("day"),
            Order.status.label("status"),
            Order.total_amount.label("sales_value"),
            money.revenue_expr().label("revenue"),
            money.cogs_expr().label("cogs"),
            money.packing_expr().label("packing"),
            money.gateway_fee_expr().label("gateway"),
            case((money.missing_cost_expr(), 1), else_=0).label("missing_cost"),
            case((money.has_live_shipment_expr(), 0), else_=1).label("no_shipment"),
            case(
                (and_(Order.is_partial_delivery.is_(True), Order.realized_cogs.is_(None)), 1), else_=0
            ).label("partial_guess"),
            case(
                (and_(Order.is_partial_delivery.is_(True), Order.realized_amount.is_(None)), 1), else_=0
            ).label("partial_unknown"),
        )
        .where(closed_in_range)
        .subquery()
    )
    order_rows = await db.execute(
        select(
            o.c.day,
            o.c.status,
            func.count().label("orders"),
            func.sum(o.c.sales_value).label("sales_value"),
            func.sum(o.c.revenue).label("revenue"),
            func.sum(o.c.cogs).label("cogs"),
            func.sum(o.c.packing).label("packing"),
            func.sum(o.c.gateway).label("gateway"),
            func.sum(o.c.missing_cost).label("missing_cost"),
            func.sum(o.c.missing_cost * o.c.revenue).label("missing_cost_revenue"),
            func.sum(o.c.no_shipment).label("no_shipment"),
            func.sum(o.c.partial_guess).label("partial_guess"),
            func.sum(o.c.partial_unknown).label("partial_unknown"),
        ).group_by(o.c.day, o.c.status)
    )
    for r in order_rows.all():
        line = ledger.days.get(as_date(r.day))
        if line is None:
            continue
        line.sales_value += _dec(r.sales_value)
        if r.status == DELIVERED:
            line.delivered += r.orders
            line.revenue += _dec(r.revenue)
            line.cogs += _dec(r.cogs)
            line.packing += _dec(r.packing)
            line.gateway += _dec(r.gateway)
            line.missing_cost_orders += int(r.missing_cost or 0)
            line.missing_cost_revenue += _dec(r.missing_cost_revenue)
            line.estimated_partial_orders += int(r.partial_guess or 0)
            line.unknown_partial_orders += int(r.partial_unknown or 0)
            line.courier += cfg.delivery_fee * int(r.no_shipment or 0)
            line.estimated_courier_orders += int(r.no_shipment or 0)
        elif r.status == RETURNED:
            line.returned += r.orders
            line.packing += _dec(r.packing)  # The box was used even though the goods came back
            unshipped = int(r.no_shipment or 0)
            line.courier += (cfg.delivery_fee + cfg.return_fee) * unshipped
            line.estimated_courier_orders += unshipped
            if not cfg.return_fee_is_set:
                line.unknown_return_fee_orders += unshipped
        else:
            line.cancelled += r.orders

    # 2. Courier charges, booked on the same day as the order's outcome
    s = (
        select(
            day_col.label("day"),
            money.shipment_cost_expr(cfg).label("cost"),
            case((CourierShipment.delivery_fee > 0, 0), else_=1).label("guess"),
            case(
                (and_(money.came_back_expr(), CourierShipment.return_fee <= 0), 1), else_=0
            ).label("no_return_fee"),
        )
        .join(Order, CourierShipment.order_id == Order.id)
        .where(and_(closed_in_range, money.shipment_is_charged_expr()))
        .subquery()
    )
    shipment_rows = await db.execute(
        select(
            s.c.day,
            func.sum(s.c.cost).label("cost"),
            func.sum(s.c.guess).label("guess"),
            func.sum(s.c.no_return_fee).label("no_return_fee"),
        ).group_by(s.c.day)
    )
    for r in shipment_rows.all():
        line = ledger.days.get(as_date(r.day))
        if line is None:
            continue
        line.courier += _dec(r.cost)
        line.estimated_courier_orders += int(r.guess or 0)
        if not cfg.return_fee_is_set:
            line.unknown_return_fee_orders += int(r.no_return_fee or 0)

    # 3. Meta ad spend in the workspace currency
    a = (
        select(
            MetaDailyInsight.report_date.label("day"),
            (MetaDailyInsight.spend * money.fx_expr(cfg)).label("spend"),
        )
        .join(MetaAdAccount, MetaDailyInsight.ad_account_id == MetaAdAccount.id)
        .where(
            and_(
                MetaDailyInsight.tenant_id == tenant_id,
                MetaDailyInsight.report_date >= start,
                MetaDailyInsight.report_date <= end,
            )
        )
        .subquery()
    )
    for r in (await db.execute(select(a.c.day, func.sum(a.c.spend).label("spend")).group_by(a.c.day))).all():
        ledger.days[as_date(r.day)].meta_ads += _dec(r.spend)

    # 4. Rent, salaries, influencer payments...
    for day, parts in spread_expenses(await load_expenses(db, tenant_id, end), start, end).items():
        ledger.days[day].opex += parts["opex"]
        ledger.days[day].other_ads += parts["ads"]

    return ledger
