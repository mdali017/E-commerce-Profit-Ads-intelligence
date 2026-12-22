import uuid
from decimal import Decimal
from datetime import datetime, date, timedelta
from typing import List, Optional, Tuple
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from sqlalchemy import func, or_, desc, case

from app.modules.orders.models import (
    Order,
    OrderItem,
    OrderStatusHistory,
    OrderAttribution,
    OrderStatus,
    OrderSource,
    PaymentStatus,
    AttributionConfidence,
)
from app.modules.ads.models import MetaCampaign
from app.modules.orders import money
from app.modules.orders.schemas import (
    OrderCreate,
    OrderUpdate,
    OrderStatusUpdate,
    OrderKPIStats,
)
from app.modules.products.models import Product, ProductVariant
from app.modules.workspaces.quotas import enforce_monthly_order_quota
from app.core.redis import get_cache, set_cache, invalidate_money_caches


DUPLICATE_WINDOW = timedelta(hours=72)
_OPEN_STATUSES = (
    OrderStatus.PENDING.value,
    OrderStatus.CONFIRMED.value,
    OrderStatus.PROCESSING.value,
    OrderStatus.ON_HOLD.value,
    OrderStatus.IN_COURIER.value,
)


def _phone_key(phone: Optional[str]) -> str:
    """Last 10 digits, so +880 17..., 017... and 17-... count as the same number."""
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return digits[-10:] if len(digits) >= 10 else ""


class OrderService:
    @staticmethod
    async def _resolve_order_items(
        db: AsyncSession,
        tenant_id: str,
        items_in: list,
    ) -> Tuple[List[OrderItem], Decimal, Decimal, Decimal, Decimal]:
        """
        Resolves line items against the workspace Product/Variant catalog for automatic
        COGS/packaging/handling snapshots and computes exact financial totals.
        """
        subtotal = Decimal("0.00")
        total_cogs = Decimal("0.00")
        total_packaging = Decimal("0.00")
        total_handling = Decimal("0.00")
        db_items: List[OrderItem] = []

        for item_in in items_in:
            unit_price = item_in.unit_price
            unit_cost = item_in.unit_cost_price
            unit_pkg = item_in.unit_packaging_cost or Decimal("0.00")
            unit_hnd = item_in.unit_handling_cost or Decimal("0.00")
            matched_prod_id = item_in.product_id
            matched_var_id = item_in.variant_id

            if unit_cost is None:
                if matched_var_id:
                    v_res = await db.execute(
                        select(ProductVariant).where(
                            ProductVariant.id == matched_var_id,
                            ProductVariant.tenant_id == tenant_id,
                        )
                    )
                    v = v_res.scalars().first()
                    if v and v.cost_price is not None:
                        unit_cost = v.cost_price

                if unit_cost is None and matched_prod_id:
                    p_res = await db.execute(
                        select(Product).where(
                            Product.id == matched_prod_id,
                            Product.tenant_id == tenant_id,
                        )
                    )
                    p = p_res.scalars().first()
                    if p:
                        if p.cost_price is not None:
                            unit_cost = p.cost_price
                        if unit_pkg == Decimal("0.00") and p.packaging_cost is not None:
                            unit_pkg = p.packaging_cost
                        if unit_hnd == Decimal("0.00") and p.handling_cost is not None:
                            unit_hnd = p.handling_cost

                if unit_cost is None and item_in.sku:
                    sku_clean = item_in.sku.strip()
                    var_match = await db.execute(
                        select(ProductVariant).where(
                            ProductVariant.tenant_id == tenant_id,
                            ProductVariant.sku == sku_clean,
                        )
                    )
                    vm = var_match.scalars().first()
                    if vm:
                        matched_var_id = vm.id
                        matched_prod_id = vm.product_id
                        unit_cost = vm.cost_price
                    else:
                        prod_match = await db.execute(
                            select(Product).where(
                                Product.tenant_id == tenant_id,
                                Product.sku == sku_clean,
                            )
                        )
                        pm = prod_match.scalars().first()
                        if pm:
                            matched_prod_id = pm.id
                            unit_cost = pm.cost_price
                            if unit_pkg == Decimal("0.00"):
                                unit_pkg = pm.packaging_cost
                            if unit_hnd == Decimal("0.00"):
                                unit_hnd = pm.handling_cost

            # Last resort when there is no SKU/ID match: same product name in the catalog
            # (this is also how the later cost backfill matches), preferring one that has a cost.
            if unit_cost is None and matched_prod_id is None and item_in.product_name:
                name_match = await db.execute(
                    select(Product)
                    .where(
                        Product.tenant_id == tenant_id,
                        func.lower(Product.name) == item_in.product_name.strip().lower(),
                    )
                    .order_by(Product.cost_price.is_(None), Product.created_at)
                    .limit(1)
                )
                nm = name_match.scalars().first()
                if nm:
                    matched_prod_id = nm.id
                    if nm.cost_price is not None:
                        unit_cost = nm.cost_price
                    if unit_pkg == Decimal("0.00") and nm.packaging_cost is not None:
                        unit_pkg = nm.packaging_cost
                    if unit_hnd == Decimal("0.00") and nm.handling_cost is not None:
                        unit_hnd = nm.handling_cost

            qty = item_in.quantity
            item_total_price = unit_price * qty
            item_total_cost = (unit_cost * qty) if unit_cost is not None else Decimal("0.00")

            subtotal += item_total_price
            total_cogs += item_total_cost
            total_packaging += unit_pkg * qty
            total_handling += unit_hnd * qty

            db_items.append(
                OrderItem(
                    tenant_id=tenant_id,
                    product_id=matched_prod_id,
                    variant_id=matched_var_id,
                    product_name=item_in.product_name,
                    variant_name=item_in.variant_name,
                    sku=item_in.sku,
                    quantity=qty,
                    unit_price=unit_price,
                    unit_cost_price=unit_cost,
                    unit_packaging_cost=unit_pkg,
                    unit_handling_cost=unit_hnd,
                    total_price=item_total_price,
                    total_cost=item_total_cost,
                )
            )

        return db_items, subtotal, total_cogs, total_packaging, total_handling

    @staticmethod
    async def _invalidate_order_caches(tenant_id: str) -> None:
        await invalidate_money_caches(tenant_id)

    @staticmethod
    async def generate_order_number(db: AsyncSession, tenant_id: str) -> str:
        """
        Generates a clean sequential human-readable order number.
        Example: ORD-20261106-0001
        """
        today_str = datetime.utcnow().strftime("%Y%m%d")
        prefix = f"ORD-{today_str}-"

        # Count orders created today for this workspace
        count_res = await db.execute(
            select(func.count(Order.id)).where(
                Order.tenant_id == tenant_id,
                Order.order_number.like(f"{prefix}%"),
            )
        )
        today_count = count_res.scalar() or 0
        return f"{prefix}{today_count + 1:04d}"

    @staticmethod
    async def create_order(
        db: AsyncSession,
        tenant_id: str,
        order_in: OrderCreate,
        user_id: Optional[str] = None,
    ) -> Order:
        """
        Ingest order from manual entry, WooCommerce webhook, or Landing page.
        Automatically resolves product catalog COGS snapshot and calculates profit.
        """
        # 1. Idempotency Check to prevent duplicate ingestion
        if order_in.idempotency_key:
            existing = await db.execute(
                select(Order).where(
                    Order.tenant_id == tenant_id,
                    Order.idempotency_key == order_in.idempotency_key,
                )
            )
            existing_order = existing.scalars().first()
            if existing_order:
                return await OrderService.get_order_detail(db, tenant_id, existing_order.id)

        if order_in.external_order_id:
            existing_ext = await db.execute(
                select(Order).where(
                    Order.tenant_id == tenant_id,
                    Order.external_order_id == order_in.external_order_id,
                    Order.source == order_in.source.value,
                )
            )
            existing_ext_order = existing_ext.scalars().first()
            if existing_ext_order:
                return await OrderService.get_order_detail(db, tenant_id, existing_ext_order.id)

        # 1b. Enforce monthly order quota for the tenant's plan (after idempotency check)
        await enforce_monthly_order_quota(db, tenant_id)

        # 2. Generate sequential Order Number
        order_number = await OrderService.generate_order_number(db, tenant_id)

        # 3. Process Line Items and Calculate Financials
        subtotal = Decimal("0.00")
        total_cogs = Decimal("0.00")
        total_packaging = Decimal("0.00")
        total_handling = Decimal("0.00")
        db_items: List[OrderItem] = []

        for item_in in order_in.items:
            unit_price = item_in.unit_price
            unit_cost = item_in.unit_cost_price
            unit_pkg = item_in.unit_packaging_cost
            unit_hnd = item_in.unit_handling_cost
            matched_prod_id = item_in.product_id
            matched_var_id = item_in.variant_id

            # Auto-lookup COGS from product catalog if not provided
            if unit_cost is None:
                if matched_var_id:
                    v_res = await db.execute(
                        select(ProductVariant).where(
                            ProductVariant.id == matched_var_id,
                            ProductVariant.tenant_id == tenant_id,
                        )
                    )
                    v = v_res.scalars().first()
                    if v and v.cost_price is not None:
                        unit_cost = v.cost_price

                if unit_cost is None and matched_prod_id:
                    p_res = await db.execute(
                        select(Product).where(
                            Product.id == matched_prod_id,
                            Product.tenant_id == tenant_id,
                        )
                    )
                    p = p_res.scalars().first()
                    if p:
                        if p.cost_price is not None:
                            unit_cost = p.cost_price
                        if unit_pkg == Decimal("0.00") and p.packaging_cost is not None:
                            unit_pkg = p.packaging_cost
                        if unit_hnd == Decimal("0.00") and p.handling_cost is not None:
                            unit_hnd = p.handling_cost

                # Lookup by SKU fallback
                if unit_cost is None and item_in.sku:
                    sku_clean = item_in.sku.strip()
                    # Check variant SKU first
                    var_match = await db.execute(
                        select(ProductVariant).where(
                            ProductVariant.tenant_id == tenant_id,
                            ProductVariant.sku == sku_clean,
                        )
                    )
                    vm = var_match.scalars().first()
                    if vm:
                        matched_var_id = vm.id
                        matched_prod_id = vm.product_id
                        unit_cost = vm.cost_price
                    else:
                        prod_match = await db.execute(
                            select(Product).where(
                                Product.tenant_id == tenant_id,
                                Product.sku == sku_clean,
                            )
                        )
                        pm = prod_match.scalars().first()
                        if pm:
                            matched_prod_id = pm.id
                            unit_cost = pm.cost_price
                            if unit_pkg == Decimal("0.00"):
                                unit_pkg = pm.packaging_cost
                            if unit_hnd == Decimal("0.00"):
                                unit_hnd = pm.handling_cost

            # Calculate item totals
            # Last resort when there is no SKU/ID match: same product name in the catalog
            # (this is also how the later cost backfill matches), preferring one that has a cost.
            if unit_cost is None and matched_prod_id is None and item_in.product_name:
                name_match = await db.execute(
                    select(Product)
                    .where(
                        Product.tenant_id == tenant_id,
                        func.lower(Product.name) == item_in.product_name.strip().lower(),
                    )
                    .order_by(Product.cost_price.is_(None), Product.created_at)
                    .limit(1)
                )
                nm = name_match.scalars().first()
                if nm:
                    matched_prod_id = nm.id
                    if nm.cost_price is not None:
                        unit_cost = nm.cost_price
                    if unit_pkg == Decimal("0.00") and nm.packaging_cost is not None:
                        unit_pkg = nm.packaging_cost
                    if unit_hnd == Decimal("0.00") and nm.handling_cost is not None:
                        unit_hnd = nm.handling_cost

            qty = item_in.quantity
            item_total_price = unit_price * qty
            item_total_cost = (unit_cost * qty) if unit_cost is not None else Decimal("0.00")

            subtotal += item_total_price
            total_cogs += item_total_cost
            total_packaging += (unit_pkg * qty)
            total_handling += (unit_hnd * qty)

            db_items.append(
                OrderItem(
                    tenant_id=tenant_id,
                    product_id=matched_prod_id,
                    variant_id=matched_var_id,
                    product_name=item_in.product_name,
                    variant_name=item_in.variant_name,
                    sku=item_in.sku,
                    quantity=qty,
                    unit_price=unit_price,
                    unit_cost_price=unit_cost,
                    unit_packaging_cost=unit_pkg,
                    unit_handling_cost=unit_hnd,
                    total_price=item_total_price,
                    total_cost=item_total_cost,
                )
            )

        # 4. Total Amount (payable) & Gross Profit
        shipping_fee = order_in.shipping_fee or Decimal("0.00")
        discount = order_in.discount_amount or Decimal("0.00")
        total_amount = subtotal - discount + shipping_fee
        gross_profit = total_amount - (total_cogs + total_packaging + total_handling)

        # 5. Create Order Record
        order = Order(
            tenant_id=tenant_id,
            order_number=order_number,
            source=order_in.source.value,
            status=OrderStatus.PENDING.value,
            payment_method=order_in.payment_method.value,
            payment_status=order_in.payment_status.value,
            customer_name=order_in.customer_name.strip(),
            customer_phone=order_in.customer_phone.strip(),
            customer_email=order_in.customer_email.strip() if order_in.customer_email else None,
            shipping_address=order_in.shipping_address.strip(),
            shipping_city=order_in.shipping_city,
            shipping_zone=order_in.shipping_zone,
            customer_notes=order_in.customer_notes,
            internal_notes=order_in.internal_notes,
            subtotal=subtotal,
            discount_amount=discount,
            shipping_fee=shipping_fee,
            total_amount=total_amount,
            total_cogs=total_cogs,
            total_packaging_cost=total_packaging,
            total_handling_cost=total_handling,
            gross_profit=gross_profit,
            external_order_id=order_in.external_order_id,
            idempotency_key=order_in.idempotency_key,
            order_date=order_in.order_date or datetime.utcnow(),
        )
        db.add(order)
        await db.flush()

        # 6. Associate Items with Order
        for item in db_items:
            item.order_id = order.id
            db.add(item)

        # 7. Initial Status History Audit Entry
        history = OrderStatusHistory(
            tenant_id=tenant_id,
            order_id=order.id,
            from_status=None,
            to_status=order.status,
            changed_by_user_id=user_id,
            reason=f"Order created via {order.source.capitalize()}",
        )
        db.add(history)

        # 8. Marketing Attribution Metadata if provided
        if order_in.attribution:
            attr_in = order_in.attribution
            attribution = OrderAttribution(
                tenant_id=tenant_id,
                order_id=order.id,
                utm_source=attr_in.utm_source,
                utm_medium=attr_in.utm_medium,
                utm_campaign=attr_in.utm_campaign,
                utm_content=attr_in.utm_content,
                utm_term=attr_in.utm_term,
                fbclid=attr_in.fbclid,
                campaign_id=attr_in.campaign_id,
                adset_id=attr_in.adset_id,
                ad_id=attr_in.ad_id,
                attribution_confidence=attr_in.attribution_confidence.value,
            )
            db.add(attribution)

        await db.commit()
        await OrderService._invalidate_order_caches(tenant_id)

        # 9. Auto-sync Customer CRM profile
        try:
            from app.modules.crm.service import CRMService
            await CRMService.sync_customer_from_order(db, tenant_id, order)
        except Exception:
            pass

        return await OrderService.get_order_detail(db, tenant_id, order.id)

    @staticmethod
    async def get_order_detail(db: AsyncSession, tenant_id: str, order_id: str) -> Order:
        """Fetch complete order with items, status history, and marketing attribution."""
        result = await db.execute(
            select(Order)
            .where(Order.id == order_id, Order.tenant_id == tenant_id)
            .options(
                selectinload(Order.items),
                selectinload(Order.status_history),
                selectinload(Order.attribution),
            )
        )
        order = result.scalars().first()
        if not order:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Order not found in this workspace",
            )
        order.item_count = len(order.items) if order.items else 0
        return order

    @staticmethod
    async def update_order_status(
        db: AsyncSession,
        tenant_id: str,
        order_id: str,
        status_in: OrderStatusUpdate,
        user_id: Optional[str] = None,
    ) -> Order:
        """
        Update order lifecycle status with audit history.
        E.g. Operator confirms order by phone: PENDING -> CONFIRMED
        """
        order = await OrderService.get_order_detail(db, tenant_id, order_id)
        new_status_val = status_in.status.value

        if order.status != new_status_val:
            history = OrderStatusHistory(
                tenant_id=tenant_id,
                order_id=order.id,
                from_status=order.status,
                to_status=new_status_val,
                changed_by_user_id=user_id,
                reason=status_in.reason or f"Status changed to {new_status_val}",
            )
            db.add(history)
            order.status = new_status_val

            # Auto update payment status for COD upon delivery
            if (
                new_status_val == OrderStatus.DELIVERED.value
                and order.payment_method == "cod"
                and order.payment_status == PaymentStatus.PENDING.value
            ):
                order.payment_status = PaymentStatus.PAID.value

            await db.commit()
            await OrderService._invalidate_order_caches(tenant_id)
            await db.refresh(order, ["items", "status_history", "attribution"])
            order.item_count = len(order.items) if order.items else 0

            # Auto-sync customer profile & trigger automations
            try:
                from app.modules.crm.service import CRMService
                await CRMService.sync_customer_from_order(db, tenant_id, order)
                if new_status_val == OrderStatus.DELIVERED.value:
                    await CRMService.trigger_event_automations(db, tenant_id, "order_delivered", order.id)
                elif new_status_val == OrderStatus.CONFIRMED.value:
                    await CRMService.trigger_event_automations(db, tenant_id, "order_confirmed", order.id)
            except Exception:
                pass

            # Optional Two-Way Store Sync (e.g. ProfitPulse -> WooCommerce)
            try:
                from app.modules.orders.woocommerce import WooCommerceConnector
                sync_st, sync_msg = await WooCommerceConnector.push_order_update(
                    db, tenant_id, order, reason=status_in.reason
                )
                order.store_sync_status = sync_st
                order.store_sync_message = sync_msg
            except Exception:
                order.store_sync_status = None
                order.store_sync_message = None

        return order

    @staticmethod
    async def update_order(
        db: AsyncSession,
        tenant_id: str,
        order_id: str,
        update_in: OrderUpdate,
        user_id: Optional[str] = None,
    ) -> Order:
        """
        Full Master OMS order editor: updates customer/shipping fields, payment method/status,
        delivery fee, discount, notes, lifecycle status, and line items with live COGS & profit recalculation.
        Optionally pushes edits back to WooCommerce when Two-Way Sync is enabled.
        """
        order = await OrderService.get_order_detail(db, tenant_id, order_id)

        # 1. Update address, customer, & notes fields
        for field in [
            "customer_name",
            "customer_phone",
            "customer_email",
            "shipping_address",
            "shipping_city",
            "shipping_zone",
            "customer_notes",
            "internal_notes",
        ]:
            val = getattr(update_in, field)
            if val is not None:
                setattr(order, field, val.strip() if isinstance(val, str) else val)

        if update_in.payment_method is not None:
            order.payment_method = update_in.payment_method.value
        if update_in.payment_status is not None:
            order.payment_status = update_in.payment_status.value

        # 2. Optional lifecycle status change with audit history
        status_changed = False
        if update_in.status is not None and update_in.status.value != order.status:
            new_status_val = update_in.status.value
            db.add(
                OrderStatusHistory(
                    tenant_id=tenant_id,
                    order_id=order.id,
                    from_status=order.status,
                    to_status=new_status_val,
                    changed_by_user_id=user_id,
                    reason=update_in.status_reason or f"Updated via order editor to {new_status_val}",
                )
            )
            order.status = new_status_val
            status_changed = True
            if (
                new_status_val == OrderStatus.DELIVERED.value
                and order.payment_method == "cod"
                and order.payment_status == PaymentStatus.PENDING.value
            ):
                order.payment_status = PaymentStatus.PAID.value

        # 3. Optional full line items replacement (add/edit/remove items + re-snapshot COGS)
        recalc_totals = False
        if update_in.items is not None:
            if len(update_in.items) == 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="An order must contain at least one line item.",
                )
            new_items, subtotal, total_cogs, total_pkg, total_hnd = await OrderService._resolve_order_items(
                db, tenant_id, update_in.items
            )
            # Clear existing items (cascade="all, delete-orphan" deletes removed rows)
            order.items.clear()
            await db.flush()
            for item in new_items:
                item.order_id = order.id
                order.items.append(item)

            order.subtotal = subtotal
            order.total_cogs = total_cogs
            order.total_packaging_cost = total_pkg
            order.total_handling_cost = total_hnd
            recalc_totals = True

        # 4. Recalculate financial totals if items, fee, or discount changed
        if update_in.shipping_fee is not None:
            order.shipping_fee = update_in.shipping_fee
            recalc_totals = True
        if update_in.discount_amount is not None:
            order.discount_amount = update_in.discount_amount
            recalc_totals = True

        if recalc_totals:
            order.total_amount = max(
                Decimal("0.00"),
                order.subtotal - order.discount_amount + order.shipping_fee,
            )
            order.gross_profit = order.total_amount - (
                order.total_cogs + order.total_packaging_cost + order.total_handling_cost
            )

        # 5. Money really received and goods really kept, when that differs from the bill
        outcome = update_in.model_fields_set & {"is_partial_delivery", "realized_amount", "realized_cogs"}
        if outcome:
            if order.status != OrderStatus.DELIVERED.value:
                if any(getattr(update_in, f) for f in outcome):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Partial delivery can only be recorded on a delivered order.",
                    )
            else:
                for field in outcome:
                    setattr(order, field, getattr(update_in, field))
                if not order.is_partial_delivery:
                    order.is_partial_delivery = False
                    order.realized_cogs = None
                    if "realized_amount" not in outcome:
                        order.realized_amount = None

        await db.commit()
        await OrderService._invalidate_order_caches(tenant_id)
        await db.refresh(order, ["items", "status_history", "attribution"])
        order.item_count = len(order.items) if order.items else 0

        # 6. Sync CRM profile
        try:
            from app.modules.crm.service import CRMService
            await CRMService.sync_customer_from_order(db, tenant_id, order)
        except Exception:
            pass

        # 7. Optional Two-Way Store Sync (ProfitPulse -> WooCommerce)
        if update_in.sync_to_store:
            try:
                from app.modules.orders.woocommerce import WooCommerceConnector
                sync_reason = (
                    update_in.status_reason
                    if status_changed and update_in.status_reason
                    else "Order updated from ProfitPulse dashboard"
                )
                sync_st, sync_msg = await WooCommerceConnector.push_order_update(
                    db, tenant_id, order, reason=sync_reason
                )
                order.store_sync_status = sync_st
                order.store_sync_message = sync_msg
            except Exception:
                order.store_sync_status = None
                order.store_sync_message = None

        return order

    @staticmethod
    async def list_orders(
        db: AsyncSession,
        tenant_id: str,
        status_filter: Optional[str] = None,
        source_filter: Optional[str] = None,
        payment_status_filter: Optional[str] = None,
        search: Optional[str] = None,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
        skip: int = 0,
        limit: int = 50,
    ) -> List[Order]:
        """Query orders with multi-criteria filtering, search, and sorting."""
        conditions = OrderService._list_conditions(
            tenant_id, status_filter, source_filter, payment_status_filter, search, date_from, date_to
        )
        return await OrderService._fetch_orders(db, tenant_id, conditions, skip, limit)

    @staticmethod
    async def list_orders_paginated(
        db: AsyncSession,
        tenant_id: str,
        status_filter: Optional[str] = None,
        source_filter: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """One page of orders, plus how many match in total."""
        conditions = OrderService._list_conditions(tenant_id, status_filter, source_filter, search=search)
        total = (await db.execute(select(func.count(Order.id)).where(*conditions))).scalar() or 0
        total_pages = max(1, -(-total // page_size))
        page = min(page, total_pages)  # The last page may have emptied since it was opened
        return {
            "items": await OrderService._fetch_orders(db, tenant_id, conditions, (page - 1) * page_size, page_size),
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
        }

    @staticmethod
    def _list_conditions(
        tenant_id: str,
        status_filter: Optional[str] = None,
        source_filter: Optional[str] = None,
        payment_status_filter: Optional[str] = None,
        search: Optional[str] = None,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
    ) -> list:
        conditions = [Order.tenant_id == tenant_id]
        if status_filter:
            conditions.append(Order.status == status_filter)
        if source_filter:
            conditions.append(Order.source == source_filter)
        if payment_status_filter:
            conditions.append(Order.payment_status == payment_status_filter)
        if date_from:
            conditions.append(Order.order_date >= date_from)
        if date_to:
            conditions.append(Order.order_date <= date_to)
        if search:
            search_clean = f"%{search.strip()}%"
            conditions.append(
                or_(
                    Order.order_number.ilike(search_clean),
                    Order.customer_name.ilike(search_clean),
                    Order.customer_phone.ilike(search_clean),
                    Order.external_order_id.ilike(search_clean),
                )
            )
        return conditions

    @staticmethod
    async def _fetch_orders(
        db: AsyncSession, tenant_id: str, conditions: list, skip: int, limit: int
    ) -> List[Order]:
        stmt = (
            select(Order)
            .where(*conditions)
            .options(
                selectinload(Order.items),
                selectinload(Order.attribution),
            )
            # The id settles ties, so no order shows up on two pages
            .order_by(desc(Order.order_date), desc(Order.created_at), desc(Order.id))
            .offset(skip)
            .limit(limit)
        )
        res = await db.execute(stmt)
        orders = list(res.scalars().all())

        for o in orders:
            o.item_count = len(o.items) if o.items else 0
        await OrderService._flag_duplicates(db, tenant_id, orders)

        return orders

    @staticmethod
    async def _orders_with_phones(
        db: AsyncSession, tenant_id: str, phone_keys: set, start: datetime, end: datetime
    ) -> list:
        """Live orders of these customers in a time window (light rows, not full objects)."""
        if not phone_keys:
            return []
        rows = await db.execute(
            select(
                Order.id,
                Order.order_number,
                Order.customer_name,
                Order.customer_phone,
                Order.source,
                Order.status,
                Order.total_amount,
                Order.order_date,
            )
            .where(
                Order.tenant_id == tenant_id,
                Order.status.notin_([OrderStatus.CANCELLED.value, OrderStatus.RETURNED.value]),
                Order.order_date >= start,
                Order.order_date <= end,
                # The last 4 digits narrow it down in SQL however the number is written
                or_(*(Order.customer_phone.like(f"%{tail}") for tail in {k[-4:] for k in phone_keys})),
            )
            .order_by(desc(Order.order_date))
        )
        return [r for r in rows.all() if _phone_key(r.customer_phone) in phone_keys]

    @staticmethod
    async def find_possible_duplicates(db: AsyncSession, tenant_id: str, phone: str) -> list:
        """Recent orders from the same phone, to warn staff before they type the same sale twice."""
        key = _phone_key(phone)
        now = datetime.utcnow()
        return await OrderService._orders_with_phones(
            db, tenant_id, {key} if key else set(), now - DUPLICATE_WINDOW, now + timedelta(days=1)
        )

    @staticmethod
    async def _flag_duplicates(db: AsyncSession, tenant_id: str, orders: List[Order]) -> None:
        """Marks orders still in progress that have a twin: same phone, placed within three days."""
        in_progress = [o for o in orders if o.status in _OPEN_STATUSES and _phone_key(o.customer_phone)]
        if not in_progress:
            return
        dates = [o.order_date for o in in_progress]
        others = await OrderService._orders_with_phones(
            db,
            tenant_id,
            {_phone_key(o.customer_phone) for o in in_progress},
            min(dates) - DUPLICATE_WINDOW,
            max(dates) + DUPLICATE_WINDOW,
        )
        for o in in_progress:
            twin = next(
                (
                    r for r in others
                    if r.id != o.id
                    and _phone_key(r.customer_phone) == _phone_key(o.customer_phone)
                    and abs(r.order_date - o.order_date) <= DUPLICATE_WINDOW
                ),
                None,
            )
            o.possible_duplicate_of = twin.order_number if twin else None

    @staticmethod
    async def set_order_campaign(
        db: AsyncSession, tenant_id: str, order_id: str, campaign_id: Optional[str]
    ) -> Order:
        """Credits an order to a campaign picked by staff, or marks its campaign as unknown."""
        order = await OrderService.get_order_detail(db, tenant_id, order_id)
        campaign_id = (campaign_id or "").strip() or None
        if campaign_id:
            found = await db.execute(
                select(MetaCampaign.id).where(
                    MetaCampaign.tenant_id == tenant_id, MetaCampaign.campaign_id == campaign_id
                )
            )
            if found.first() is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found in this workspace"
                )
        attribution = order.attribution
        if attribution is None:
            attribution = OrderAttribution(tenant_id=tenant_id, order_id=order.id)
            order.attribution = attribution
        attribution.campaign_id = campaign_id
        if campaign_id:
            attribution.attribution_confidence = AttributionConfidence.FCOMMERCE_MANUAL.value
        else:
            attribution.utm_campaign = None
            attribution.attribution_confidence = AttributionConfidence.ORGANIC.value
        await db.commit()
        await OrderService._invalidate_order_caches(tenant_id)
        return await OrderService.get_order_detail(db, tenant_id, order_id)

    @staticmethod
    async def get_order_kpis(db: AsyncSession, tenant_id: str) -> OrderKPIStats:
        """Calculate executive order metrics and status breakdown via a single consolidated SQL aggregation."""
        cache_key = f"orders:kpis:{tenant_id}"
        cached = await get_cache(cache_key)
        if cached:
            try:
                return OrderKPIStats(**cached)
            except Exception:
                pass

        # Returned and cancelled orders earn nothing, so they are left out of the money figures
        still_counts = Order.status.notin_([OrderStatus.CANCELLED.value, OrderStatus.RETURNED.value])
        stmt = select(
            func.count(Order.id).label("total_orders"),
            func.sum(case((Order.status == OrderStatus.PENDING.value, 1), else_=0)).label("pending"),
            func.sum(case((Order.status == OrderStatus.CONFIRMED.value, 1), else_=0)).label("confirmed"),
            func.sum(case((Order.status == OrderStatus.PROCESSING.value, 1), else_=0)).label("processing"),
            func.sum(case((Order.status == OrderStatus.IN_COURIER.value, 1), else_=0)).label("in_courier"),
            func.sum(case((Order.status == OrderStatus.DELIVERED.value, 1), else_=0)).label("delivered"),
            func.sum(case((Order.status == OrderStatus.CANCELLED.value, 1), else_=0)).label("cancelled"),
            func.sum(case((Order.status == OrderStatus.RETURNED.value, 1), else_=0)).label("returned"),
            func.sum(case((still_counts, money.revenue_expr()), else_=money.ZERO)).label("revenue"),
            func.sum(case((still_counts, money.cogs_expr()), else_=money.ZERO)).label("cogs"),
            func.sum(case((still_counts, money.packing_expr()), else_=money.ZERO)).label("packing"),
        ).where(Order.tenant_id == tenant_id)

        res = await db.execute(stmt)
        row = res.first()

        total_orders = int(row.total_orders or 0)
        pending = int(row.pending or 0)
        confirmed = int(row.confirmed or 0)
        processing = int(row.processing or 0)
        in_courier = int(row.in_courier or 0)
        delivered = int(row.delivered or 0)
        cancelled = int(row.cancelled or 0)
        returned = int(row.returned or 0)
        total_revenue, total_cogs, total_packing = (
            Decimal(str(v or 0)).quantize(Decimal("0.01")) for v in (row.revenue, row.cogs, row.packing)
        )
        total_profit = total_revenue - total_cogs - total_packing

        # AOV and Delivery/Return Rates
        counted_orders = total_orders - cancelled - returned
        aov = (
            round(total_revenue / Decimal(str(counted_orders)), 2)
            if counted_orders > 0
            else Decimal("0.00")
        )

        completed_deliveries = delivered + returned
        delivery_rate = (
            round((delivered / completed_deliveries) * 100, 2)
            if completed_deliveries > 0
            else 0.0
        )
        return_rate = (
            round((returned / completed_deliveries) * 100, 2)
            if completed_deliveries > 0
            else 0.0
        )

        kpis = OrderKPIStats(
            total_orders=total_orders,
            pending_orders=pending,
            confirmed_orders=confirmed,
            processing_orders=processing,
            in_courier_orders=in_courier,
            delivered_orders=delivered,
            cancelled_orders=cancelled,
            returned_orders=returned,
            total_revenue=total_revenue,
            total_cogs=total_cogs,
            total_gross_profit=total_profit,
            average_order_value=aov,
            delivery_rate_percent=delivery_rate,
            return_rate_percent=return_rate,
        )
        await set_cache(cache_key, kpis.model_dump(mode="json"), ttl_seconds=180)
        return kpis

    @staticmethod
    async def delete_order(
        db: AsyncSession,
        tenant_id: str,
        order_id: str,
        sync_to_store: bool = True,
    ) -> dict:
        """
        Deletes order locally (cascades items, status history, attribution) and
        optionally moves the matching WooCommerce order to Trash if Two-Way Delete Sync is enabled.
        """
        order = await OrderService.get_order_detail(db, tenant_id, order_id)
        order_number = order.order_number

        sync_st: Optional[str] = None
        sync_msg: Optional[str] = None
        if sync_to_store:
            try:
                from app.modules.orders.woocommerce import WooCommerceConnector
                sync_st, sync_msg = await WooCommerceConnector.push_order_delete(
                    db, tenant_id, order
                )
            except Exception:
                sync_st, sync_msg = None, None

        await db.delete(order)
        await db.commit()
        await OrderService._invalidate_order_caches(tenant_id)
        return {
            "message": f"Order #{order_number} deleted successfully",
            "store_sync_status": sync_st,
            "store_sync_message": sync_msg,
        }

