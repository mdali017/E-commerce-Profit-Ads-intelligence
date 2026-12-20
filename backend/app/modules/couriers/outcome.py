"""
Carries a parcel's result (delivered, partly delivered, returned...) over to its order. Webhooks,
polling and Excel import all use this, so the same parcel always produces the same profit.
"""
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Dict, Iterable, List, Optional, Tuple

from sqlalchemy import and_, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.couriers.models import CourierProvider, CourierShipment, ShipmentStatus
from app.modules.orders.models import Order, OrderStatus, OrderStatusHistory, PaymentStatus

ZERO = Decimal("0.00")
COD_FEE_RATE = Decimal("0.01")

DELIVERED_STATUSES = (ShipmentStatus.DELIVERED, ShipmentStatus.PARTIALLY_DELIVERED)

# Orders that have not been handed to a courier yet
WAITING_STATUSES = (
    OrderStatus.PENDING.value,
    OrderStatus.CONFIRMED.value,
    OrderStatus.PROCESSING.value,
    OrderStatus.ON_HOLD.value,
)

# Steadfast states in which the parcel is still with the merchant
_NOT_PICKED_UP = {"", "new", "created", "in_review"}


def cod_fee_for(amount: Decimal) -> Decimal:
    return (amount * COD_FEE_RATE).quantize(Decimal("0.01"))


def resolve_return(
    provider: CourierProvider,
    status: ShipmentStatus,
    previous_raw_status: Optional[str],
    charge: Optional[Decimal] = None,
) -> ShipmentStatus:
    """
    Steadfast reports a refused parcel as "cancelled". If it had already been picked up, or the
    courier billed for it, it is a return that costs the merchant money.
    """
    if provider != CourierProvider.STEADFAST or status != ShipmentStatus.CANCELLED:
        return status
    previous = (previous_raw_status or "").strip().lower().replace(" ", "_").replace("-", "_")
    was_moving = previous not in _NOT_PICKED_UP and not previous.startswith("cancelled")
    return ShipmentStatus.RETURNED if was_moving or (charge or ZERO) > 0 else status


def local_to_utc(value: Optional[datetime], offset: timedelta) -> Optional[datetime]:
    """Courier portal exports carry Bangladesh time. A date without a time stays on that same day."""
    if value is None:
        return None
    if value.tzinfo:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value if value.time() == time.min else value - offset


def apply_outcome(
    order: Order,
    shipment: CourierShipment,
    closed_at: Optional[datetime] = None,
    reason: Optional[str] = None,
) -> Optional[OrderStatusHistory]:
    """
    Updates the order from its parcel. Returns the history row to store when the status changed.
    `closed_at` is the courier's own date; without it the moment of the change is used.
    """
    courier = shipment.provider.value.title()
    if shipment.status in DELIVERED_STATUSES:
        target = OrderStatus.DELIVERED.value
        reason = reason or f"Delivered by {courier} (CID: {shipment.consignment_id})"
    elif shipment.status == ShipmentStatus.RETURNED:
        target = OrderStatus.RETURNED.value
        reason = reason or f"Returned by customer via {courier}"
    elif shipment.status == ShipmentStatus.CANCELLED:
        if order.status != OrderStatus.IN_COURIER.value:
            return None
        target = OrderStatus.CANCELLED.value
        reason = reason or f"Shipment cancelled via {courier}"
    else:
        if order.status not in WAITING_STATUSES:
            return None
        target = OrderStatus.IN_COURIER.value
        reason = reason or f"Parcel is with {courier} (CID: {shipment.consignment_id})"

    history = None
    if order.status != target:
        history = OrderStatusHistory(
            order_id=order.id,
            tenant_id=order.tenant_id,
            from_status=order.status,
            to_status=target,
            reason=reason,
        )
        order.status = target

    if closed_at is not None and order.closed_at is not None:
        order.closed_at = closed_at
    if target == OrderStatus.DELIVERED.value:
        order.payment_status = PaymentStatus.PAID.value
        _record_collected_money(order, shipment)
    return history


def _record_collected_money(order: Order, shipment: CourierShipment) -> None:
    """An order earns its bill minus whatever the rider could not collect (advance payments stay counted)."""
    expected = Decimal(str(shipment.cod_amount or 0))
    collected = Decimal(str(shipment.collected_amount or 0))
    shortfall = max(ZERO, expected - collected) if collected > 0 else ZERO

    order.is_partial_delivery = shipment.status == ShipmentStatus.PARTIALLY_DELIVERED
    if shortfall > 0:
        order.realized_amount = max(ZERO, Decimal(str(order.total_amount)) - shortfall)
        if shipment.cod_fee == cod_fee_for(expected):  # Our own 1% estimate, not a figure from the courier
            shipment.cod_fee = cod_fee_for(collected)
    elif not order.is_partial_delivery:
        order.realized_amount = None


def _phone_key(phone: Optional[str]) -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return digits[-10:] if len(digits) >= 10 else ""


class OpenOrderMatcher:
    """
    Finds the order behind a parcel whose invoice number is unknown to us, such as a phone order
    typed straight into the courier portal. It links only when exactly one waiting order has the
    same phone number and amount; otherwise it leaves the parcel alone.
    """

    def __init__(self, orders: Iterable[Order]):
        self._orders: Dict[Tuple[str, Decimal], List[Order]] = {}
        for o in orders:
            key = _phone_key(o.customer_phone)
            if key:
                self._orders.setdefault((key, Decimal(str(o.total_amount))), []).append(o)

    @classmethod
    async def load(cls, db: AsyncSession, tenant_id: str, phone: Optional[str] = None) -> "OpenOrderMatcher":
        has_parcel = exists().where(
            and_(CourierShipment.order_id == Order.id, CourierShipment.status != ShipmentStatus.CANCELLED)
        )
        conditions = [
            Order.tenant_id == tenant_id,
            Order.status.in_((*WAITING_STATUSES, OrderStatus.IN_COURIER.value)),
            ~has_parcel,
        ]
        if phone is not None:
            key = _phone_key(phone)
            if not key:
                return cls([])
            # Last 4 digits survive any way of writing the number; the exact check is done in Python
            conditions.append(Order.customer_phone.like(f"%{key[-4:]}"))
        return cls((await db.execute(select(Order).where(and_(*conditions)))).scalars().all())

    def take(self, phone: Optional[str], amount: Decimal, booked_at: Optional[datetime] = None) -> Optional[Order]:
        key = (_phone_key(phone), Decimal(str(amount or 0)))
        if not key[0] or key[1] <= 0:
            return None
        found = self._orders.get(key, [])
        if booked_at is not None:
            # A parcel cannot belong to an order placed after it, nor to one from months ago
            found = [
                o for o in found
                if booked_at - timedelta(days=30) <= o.order_date <= booked_at + timedelta(days=1)
            ]
        if len(found) != 1:
            return None
        self._orders[key].remove(found[0])
        return found[0]
