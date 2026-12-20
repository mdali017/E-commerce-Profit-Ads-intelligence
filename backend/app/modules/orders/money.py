"""
One definition of what an order really earned and cost. P&L, the dashboard, product and campaign
reports all build on these SQL expressions so their figures agree.
"""
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from sqlalchemy import and_, case, exists, func, or_, select

from app.modules.ads.models import MetaAdAccount, MetaDailyInsight
from app.modules.couriers.models import CourierShipment, ShipmentStatus
from app.modules.orders.models import Order, OrderItem, OrderStatus
from app.modules.workspaces.models import Tenant

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
ONE = Decimal("1.0")
GATEWAY_FEE_RATE = Decimal("0.015")

# Used only until the owner enters real values in Settings; the dashboard labels the result as an estimate.
FALLBACK_USD_RATE = Decimal("120.00")
FALLBACK_DELIVERY_FEE = Decimal("80.00")


@dataclass(frozen=True)
class MoneySettings:
    currency: str
    timezone: str
    usd_rate: Decimal
    usd_rate_is_set: bool
    delivery_fee: Decimal
    delivery_fee_is_set: bool
    return_fee: Decimal
    return_fee_is_set: bool

    @classmethod
    def from_tenant(cls, tenant: Optional[Tenant]) -> "MoneySettings":
        usd = getattr(tenant, "usd_rate", None)
        delivery = getattr(tenant, "default_delivery_fee", None)
        returned = getattr(tenant, "default_return_fee", None)
        return cls(
            currency=(getattr(tenant, "currency", None) or "BDT").upper(),
            timezone=getattr(tenant, "timezone", None) or "Asia/Dhaka",
            usd_rate=Decimal(str(usd)) if usd else FALLBACK_USD_RATE,
            usd_rate_is_set=bool(usd),
            delivery_fee=Decimal(str(delivery)) if delivery is not None else FALLBACK_DELIVERY_FEE,
            delivery_fee_is_set=delivery is not None,
            return_fee=Decimal(str(returned)) if returned is not None else ZERO,
            return_fee_is_set=returned is not None,
        )


async def load_money_settings(db, tenant_id: str) -> MoneySettings:
    tenant = (await db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one_or_none()
    return MoneySettings.from_tenant(tenant)


# ---------------------------------------------------------------- revenue & product cost

def revenue_expr():
    """Money the sale really brought in (the part actually collected on a partial delivery)."""
    return func.coalesce(Order.realized_amount, Order.total_amount)


def kept_ratio_expr():
    """Share of the ordered goods the customer kept: 1 unless the parcel was partially delivered."""
    goods_total = Order.total_amount - Order.shipping_fee
    goods_paid = revenue_expr() - Order.shipping_fee
    return case(
        (Order.is_partial_delivery.is_(False), ONE),
        (or_(goods_total <= 0, goods_paid >= goods_total), ONE),
        (goods_paid <= 0, Decimal("0.0")),
        else_=goods_paid * ONE / goods_total,
    )


def cogs_expr():
    """Cost of the goods that were really sold; the user's own figure wins over the ratio estimate."""
    return func.coalesce(Order.realized_cogs, Order.total_cogs * kept_ratio_expr())


def packing_expr():
    return func.coalesce(Order.total_packaging_cost, ZERO) + func.coalesce(Order.total_handling_cost, ZERO)


def gateway_fee_expr():
    return case(
        (func.lower(Order.payment_method) != "cod", revenue_expr() * GATEWAY_FEE_RATE),
        else_=ZERO,
    )


def missing_cost_expr():
    """True when some item has no buying price, or the order came from a courier with no items at all."""
    item = OrderItem.order_id == Order.id
    no_cost = or_(OrderItem.unit_cost_price.is_(None), OrderItem.unit_cost_price <= 0)
    return and_(
        Order.realized_cogs.is_(None),
        or_(~exists().where(item), exists().where(and_(item, no_cost))),
    )


# ---------------------------------------------------------------- courier

def has_live_shipment_expr():
    """The order has at least one parcel that was not cancelled before pickup."""
    return exists().where(
        and_(CourierShipment.order_id == Order.id, CourierShipment.status != ShipmentStatus.CANCELLED)
    )


def shipment_is_charged_expr():
    """Courier money is booked together with the order's outcome, not while a parcel is still on the way."""
    return or_(
        and_(
            Order.status.in_([OrderStatus.DELIVERED.value, OrderStatus.RETURNED.value]),
            CourierShipment.status != ShipmentStatus.CANCELLED,
        ),
        and_(
            Order.status == OrderStatus.CANCELLED.value,
            CourierShipment.status == ShipmentStatus.RETURNED,
        ),
    )


def came_back_expr():
    return or_(
        CourierShipment.status == ShipmentStatus.RETURNED,
        Order.status == OrderStatus.RETURNED.value,
    )


def shipment_cost_parts(cfg: MoneySettings):
    """(delivery charge, COD fee if cash was collected, return charge if the parcel came back)"""
    return (
        case((CourierShipment.delivery_fee > 0, CourierShipment.delivery_fee), else_=cfg.delivery_fee),
        case((came_back_expr(), ZERO), else_=CourierShipment.cod_fee),
        case(
            (came_back_expr(), case((CourierShipment.return_fee > 0, CourierShipment.return_fee), else_=cfg.return_fee)),
            else_=ZERO,
        ),
    )


def shipment_cost_expr(cfg: MoneySettings):
    delivery, cod, returned = shipment_cost_parts(cfg)
    return delivery + cod + returned


# ---------------------------------------------------------------- ads

def fx_expr(cfg: MoneySettings):
    """Converts an insight row from the ad account's currency. Needs MetaAdAccount joined."""
    return case(
        (func.upper(MetaAdAccount.currency) == cfg.currency, ONE),
        (MetaDailyInsight.fx_rate.is_not(None), MetaDailyInsight.fx_rate),
        (func.upper(MetaAdAccount.currency) == "USD", cfg.usd_rate),
        else_=ONE,
    )
