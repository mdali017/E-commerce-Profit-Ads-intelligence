import hmac
import uuid
import asyncio
import logging
from decimal import Decimal
from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any
from sqlalchemy import select, func, and_, or_, case
from sqlalchemy.orm import selectinload, noload
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException, status
from app.core.config import settings

from app.modules.couriers.models import (
    CourierCredential,
    CourierShipment,
    CourierTrackingEvent,
    CourierSettlement,
    CourierProvider,
    ShipmentStatus,
)
from app.modules.couriers.schemas import (
    CourierCredentialCreate,
    CourierCredentialResponse,
    CourierTestConnectionRequest,
    CourierTestConnectionResponse,
    BookShipmentRequest,
    BulkDispatchRequest,
    BulkDispatchResponse,
    BulkDispatchItemResult,
    CourierKPIStats,
    FraudCheckResponse,
    ProviderPerformanceItem,
    DailyCourierTrendPoint,
    DeliveryPerformanceAnalyticsResponse,
    ProviderCostBreakdown,
    CostAnalysisResponse,
    CityPerformanceItem,
    CourierSettlementCreate,
    CourierSettlementUpdate,
    CourierImportRequest,
    CourierImportItemResult,
    CourierImportResponse,
)
from app.modules.couriers.crypto import encrypt_secret, decrypt_secret, mask_secret
from app.modules.couriers.connectors.steadfast import SteadfastConnector
from app.modules.couriers.connectors.pathao import PathaoConnector
from app.modules.couriers.connectors.ecourier import ECourierConnector
from app.modules.orders import money
from app.modules.orders.models import Order, OrderStatus, OrderSource, PaymentMethod, PaymentStatus, OrderStatusHistory
from app.modules.crm.service import CRMService
from app.modules.couriers.outcome import (
    DELIVERED_STATUSES,
    OpenOrderMatcher,
    apply_outcome,
    cod_fee_for,
    local_to_utc,
    resolve_return,
)
from app.modules.workspaces.models import Tenant
from app.common.dates import utc_offset
from app.core.redis import get_cache, set_cache, delete_cache_prefix, invalidate_money_caches

logger = logging.getLogger("courier_service")


def _is_masked_or_empty(val: Optional[str]) -> bool:
    return not val or val.strip() == "" or val.strip().startswith("••••")


class CourierService:
    """
    Central business logic orchestrator for multi-courier dispatch (Steadfast, Pathao, eCourier),
    OAuth & API credential lifecycle, automated webhook & polling delivery tracking,
    fraud intelligence, analytics, and COD settlement reconciliation.
    """

    @classmethod
    def get_connector(cls, provider: CourierProvider):
        if provider == CourierProvider.STEADFAST:
            return SteadfastConnector()
        elif provider == CourierProvider.PATHAO:
            return PathaoConnector()
        elif provider == CourierProvider.ECOURIER:
            return ECourierConnector()
        else:
            return SteadfastConnector()

    @classmethod
    def map_status(cls, provider: CourierProvider, raw_status: str) -> ShipmentStatus:
        if provider == CourierProvider.STEADFAST:
            return SteadfastConnector.map_steadfast_status(raw_status)
        elif provider == CourierProvider.PATHAO:
            return PathaoConnector.map_pathao_status(raw_status)
        elif provider == CourierProvider.ECOURIER:
            return ECourierConnector.map_ecourier_status(raw_status)
        return SteadfastConnector.map_steadfast_status(raw_status)

    @classmethod
    def serialize_credential(
        cls,
        cred: CourierCredential,
        initial_sync: Optional[Dict[str, Any]] = None,
    ) -> CourierCredentialResponse:
        now = datetime.utcnow()
        has_valid_token = bool(
            cred.access_token and cred.token_expires_at and cred.token_expires_at > now
        )
        return CourierCredentialResponse(
            id=cred.id,
            tenant_id=cred.tenant_id,
            provider=cred.provider,
            api_key=cred.api_key or cred.client_id or "",
            secret_key=mask_secret(cred.secret_key or cred.client_secret_key),
            store_id=cred.store_id,
            webhook_secret=mask_secret(cred.webhook_secret) if cred.webhook_secret else None,
            user_id=cred.user_id,
            client_id=cred.client_id,
            username=cred.username,
            is_sandbox=bool(cred.is_sandbox),
            has_secret=bool(cred.secret_key or cred.client_secret_key),
            has_password=bool(cred.password_encrypted),
            has_valid_token=has_valid_token,
            token_expires_at=cred.token_expires_at,
            is_active=cred.is_active,
            is_default=cred.is_default,
            last_synced_at=cred.last_synced_at,
            last_sync_error=cred.last_sync_error,
            initial_sync=initial_sync,
            created_at=cred.created_at,
            updated_at=cred.updated_at,
        )

    # ==========================================
    # Credentials & Connection Validation
    # ==========================================
    @classmethod
    async def save_credential(
        cls,
        db: AsyncSession,
        tenant_id: str,
        cred_in: CourierCredentialCreate,
    ) -> CourierCredentialResponse:
        """Saves or updates courier API/OAuth credentials for a tenant with at-rest encryption."""
        stmt = select(CourierCredential).where(
            and_(
                CourierCredential.tenant_id == tenant_id,
                CourierCredential.provider == cred_in.provider,
            )
        )
        res = await db.execute(stmt)
        existing = res.scalar_one_or_none()

        if cred_in.is_default:
            all_defs = await db.execute(
                select(CourierCredential).where(
                    and_(
                        CourierCredential.tenant_id == tenant_id,
                        CourierCredential.is_default == True,
                    )
                )
            )
            for c in all_defs.scalars().all():
                c.is_default = False

        api_key_val = (cred_in.api_key or cred_in.client_id or "").strip()
        if not api_key_val and existing:
            api_key_val = existing.api_key

        client_id_val = (cred_in.client_id or api_key_val or "").strip() or None
        raw_secret = cred_in.secret_key or cred_in.client_secret

        if existing:
            existing.api_key = api_key_val
            if not _is_masked_or_empty(raw_secret):
                enc_sec = encrypt_secret(raw_secret.strip())
                existing.secret_key = enc_sec
                existing.client_secret_key = enc_sec
            if cred_in.store_id is not None:
                existing.store_id = cred_in.store_id.strip() or None
            if not _is_masked_or_empty(cred_in.webhook_secret):
                existing.webhook_secret = encrypt_secret(cred_in.webhook_secret.strip())
            if cred_in.user_id is not None:
                existing.user_id = cred_in.user_id.strip() or None
            if client_id_val:
                existing.client_id = client_id_val
            if cred_in.username is not None:
                existing.username = cred_in.username.strip() or None
            if not _is_masked_or_empty(cred_in.password):
                existing.password_encrypted = encrypt_secret(cred_in.password.strip())
            existing.is_sandbox = bool(cred_in.is_sandbox)
            existing.is_active = cred_in.is_active
            existing.is_default = cred_in.is_default
            # Reset cached OAuth token on credential update
            existing.access_token = None
            existing.token_expires_at = None

            await db.commit()
            await delete_cache_prefix(f"overview:{tenant_id}:")
            await db.refresh(existing)
            saved_cred = existing
        else:
            enc_sec = encrypt_secret(raw_secret.strip()) if not _is_masked_or_empty(raw_secret) else None
            enc_wh = encrypt_secret(cred_in.webhook_secret.strip()) if not _is_masked_or_empty(cred_in.webhook_secret) else None
            enc_pw = encrypt_secret(cred_in.password.strip()) if not _is_masked_or_empty(cred_in.password) else None

            new_cred = CourierCredential(
                tenant_id=tenant_id,
                provider=cred_in.provider,
                api_key=api_key_val or f"mock_key_{cred_in.provider.value}",
                secret_key=enc_sec,
                client_secret_key=enc_sec,
                store_id=cred_in.store_id.strip() if cred_in.store_id else None,
                webhook_secret=enc_wh,
                user_id=cred_in.user_id.strip() if cred_in.user_id else None,
                client_id=client_id_val,
                username=cred_in.username.strip() if cred_in.username else None,
                password_encrypted=enc_pw,
                is_sandbox=bool(cred_in.is_sandbox),
                is_active=cred_in.is_active,
                is_default=cred_in.is_default,
            )
            db.add(new_cred)
            await db.commit()
            await delete_cache_prefix(f"overview:{tenant_id}:")
            await db.refresh(new_cred)
            saved_cred = new_cred

        initial_sync: Optional[Dict[str, Any]] = None
        if saved_cred.is_active:
            try:
                initial_sync = await cls.sync_connected_couriers(
                    db, tenant_id=tenant_id, provider=saved_cred.provider
                )
            except Exception as e:
                logger.warning(f"Initial sync after saving {saved_cred.provider.value} failed: {e}")
                saved_cred.last_sync_error = str(e)
                await db.commit()
                initial_sync = {
                    "connected_providers": [saved_cred.provider.value],
                    "checked": 0,
                    "updated": 0,
                    "matched_orders": 0,
                    "errors": 1,
                    "message": f"Connected, but initial sync encountered an error: {e}",
                }
            await db.refresh(saved_cred)

        return cls.serialize_credential(saved_cred, initial_sync=initial_sync)

    @classmethod
    async def get_credentials(
        cls, db: AsyncSession, tenant_id: str
    ) -> List[CourierCredentialResponse]:
        stmt = select(CourierCredential).where(CourierCredential.tenant_id == tenant_id)
        res = await db.execute(stmt)
        return [cls.serialize_credential(c) for c in res.scalars().all()]

    @classmethod
    async def delete_credential(
        cls, db: AsyncSession, tenant_id: str, credential_id: str
    ) -> Dict[str, Any]:
        res = await db.execute(
            select(CourierCredential).where(
                and_(
                    CourierCredential.id == credential_id,
                    CourierCredential.tenant_id == tenant_id,
                )
            )
        )
        cred = res.scalar_one_or_none()
        if not cred:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found.")
        await db.delete(cred)
        await db.commit()
        await delete_cache_prefix(f"overview:{tenant_id}:")
        return {"success": True, "message": f"{cred.provider.value} credential removed."}

    @classmethod
    async def get_active_credential(
        cls, db: AsyncSession, tenant_id: str, provider: Optional[CourierProvider] = None
    ) -> CourierCredential:
        """Finds active credential or provisions a mock sandbox credential if none configured."""
        if provider:
            stmt = select(CourierCredential).where(
                and_(
                    CourierCredential.tenant_id == tenant_id,
                    CourierCredential.provider == provider,
                    CourierCredential.is_active == True,
                )
            )
        else:
            stmt = select(CourierCredential).where(
                and_(
                    CourierCredential.tenant_id == tenant_id,
                    CourierCredential.is_active == True,
                )
            ).order_by(CourierCredential.is_default.desc())

        res = await db.execute(stmt)
        cred = res.scalars().first()

        if not cred:
            if not settings.mock_integrations_allowed:
                # Production: never invent a placeholder credential. The merchant must connect a real courier.
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="কোনো courier connect করা নেই। আগে Courier API connect করুন।",
                )
            target_provider = provider or CourierProvider.STEADFAST
            cred = CourierCredential(
                tenant_id=tenant_id,
                provider=target_provider,
                api_key=f"mock_key_{target_provider.value}",
                secret_key=encrypt_secret("mock_secret_key"),
                user_id="mock_user_id" if target_provider == CourierProvider.ECOURIER else None,
                client_id=f"mock_client_{target_provider.value}" if target_provider == CourierProvider.PATHAO else None,
                is_sandbox=True,
                is_active=True,
                is_default=(provider is None),
            )
            db.add(cred)
            await db.commit()
            await db.refresh(cred)

        return cred

    @classmethod
    async def get_optional_credential(
        cls, db: AsyncSession, tenant_id: str, provider: CourierProvider
    ) -> Optional[CourierCredential]:
        res = await db.execute(
            select(CourierCredential).where(
                and_(
                    CourierCredential.tenant_id == tenant_id,
                    CourierCredential.provider == provider,
                    CourierCredential.is_active == True,
                )
            )
        )
        return res.scalars().first()

    @classmethod
    async def test_connection(
        cls,
        db: AsyncSession,
        tenant_id: str,
        req: CourierTestConnectionRequest,
    ) -> CourierTestConnectionResponse:
        existing = await cls.get_optional_credential(db, tenant_id, req.provider)

        if existing and _is_masked_or_empty(req.api_key) and _is_masked_or_empty(req.client_id):
            cred = existing
            persist_db = db
        else:
            # Construct transient credential (falling back to existing encrypted fields if masked)
            raw_sec = req.secret_key or req.client_secret
            if _is_masked_or_empty(raw_sec) and existing:
                sec_val = existing.secret_key or existing.client_secret_key
            else:
                sec_val = encrypt_secret(raw_sec.strip()) if not _is_masked_or_empty(raw_sec) else None

            if _is_masked_or_empty(req.password) and existing:
                pw_val = existing.password_encrypted
            else:
                pw_val = encrypt_secret(req.password.strip()) if not _is_masked_or_empty(req.password) else None

            cred = CourierCredential(
                tenant_id=tenant_id,
                provider=req.provider,
                api_key=(req.api_key or req.client_id or (existing.api_key if existing else "")).strip(),
                secret_key=sec_val,
                client_secret_key=sec_val,
                store_id=(req.store_id if req.store_id is not None else (existing.store_id if existing else None)),
                user_id=(req.user_id if req.user_id is not None else (existing.user_id if existing else None)),
                client_id=(req.client_id or req.api_key or (existing.client_id if existing else None)),
                username=(req.username if req.username is not None else (existing.username if existing else None)),
                password_encrypted=pw_val,
                is_sandbox=req.is_sandbox if req.is_sandbox is not None else (existing.is_sandbox if existing else False),
            )
            persist_db = None

        connector = cls.get_connector(req.provider)
        result = await connector.test_connection(cred, db=persist_db)
        return CourierTestConnectionResponse(
            success=bool(result.get("success")),
            provider=req.provider,
            mode=str(result.get("mode", "mock")),
            message=str(result.get("message", "")),
            details=result.get("details") or {},
        )

    # ==========================================
    # Dispatch (Single & Bulk)
    # ==========================================
    @classmethod
    async def dispatch_order(
        cls,
        db: AsyncSession,
        tenant_id: str,
        request_in: BookShipmentRequest,
        user_id: Optional[str] = None,
    ) -> CourierShipment:
        """
        Dispatches an order to the selected courier (Steadfast, Pathao, or eCourier).
        Updates Order status to IN_COURIER and logs tracking timeline + audit history.
        """
        order_res = await db.execute(
            select(Order)
            .where(and_(Order.id == request_in.order_id, Order.tenant_id == tenant_id))
            .options(selectinload(Order.items))
        )
        order = order_res.scalar_one_or_none()
        if not order:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Order '{request_in.order_id}' not found.",
            )

        existing_res = await db.execute(
            select(CourierShipment).where(
                and_(
                    CourierShipment.order_id == order.id,
                    CourierShipment.status.notin_([ShipmentStatus.CANCELLED, ShipmentStatus.RETURNED]),
                )
            )
        )
        if existing_res.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Order #{order.order_number} already has an active courier shipment.",
            )

        cred = await cls.get_active_credential(db, tenant_id, request_in.provider)
        connector = cls.get_connector(request_in.provider)

        cod_amount = (
            request_in.custom_cod_amount
            if request_in.custom_cod_amount is not None
            else order.total_amount
        )
        item_desc = ", ".join(i.product_name for i in (order.items or [])) or f"Order {order.order_number}"
        item_qty = sum(i.quantity for i in (order.items or [])) or 1
        city_val = request_in.recipient_city or order.shipping_city

        try:
            booking_result = await connector.create_parcel(
                credential=cred,
                invoice_number=order.order_number,
                recipient_name=order.customer_name,
                recipient_phone=order.customer_phone,
                recipient_address=order.shipping_address,
                cod_amount=cod_amount,
                notes=request_in.notes or order.internal_notes,
                recipient_city=city_val,
                recipient_zone=request_in.recipient_zone,
                recipient_area=request_in.recipient_area,
                recipient_postcode=request_in.recipient_postcode,
                city_id=request_in.city_id,
                zone_id=request_in.zone_id,
                area_id=request_in.area_id,
                item_weight=request_in.item_weight,
                delivery_type=request_in.delivery_type,
                package_code=request_in.package_code,
                payment_method=request_in.payment_method,
                store_id=request_in.store_id,
                item_description=item_desc[:250],
                item_quantity=item_qty,
                db=db,
            )
        except RuntimeError as e:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))

        delivery_fee = booking_result.get("delivery_fee", Decimal("60.00"))
        cod_fee = (cod_amount * Decimal("0.01")).quantize(Decimal("0.01"))

        shipment = CourierShipment(
            tenant_id=tenant_id,
            order_id=order.id,
            provider=request_in.provider,
            consignment_id=booking_result["consignment_id"],
            tracking_code=booking_result.get("tracking_code"),
            invoice_number=order.order_number,
            status=booking_result["status"],
            raw_status=booking_result.get("raw_status"),
            recipient_name=order.customer_name,
            recipient_phone=order.customer_phone,
            recipient_address=order.shipping_address,
            recipient_city=city_val,
            recipient_zone=request_in.recipient_zone,
            recipient_area=request_in.recipient_area,
            recipient_postcode=request_in.recipient_postcode,
            city_id=request_in.city_id,
            zone_id=request_in.zone_id,
            area_id=request_in.area_id,
            item_weight=request_in.item_weight,
            delivery_type=request_in.delivery_type,
            cod_amount=cod_amount,
            delivery_fee=delivery_fee,
            cod_fee=cod_fee,
            estimated_delivery_date=datetime.utcnow() + timedelta(days=2),
            notes=request_in.notes,
        )
        db.add(shipment)
        await db.flush()

        event = CourierTrackingEvent(
            shipment_id=shipment.id,
            event_status="BOOKED",
            raw_status=booking_result.get("raw_status"),
            message=f"Consignment booked with {request_in.provider.value.title()} (CID: {shipment.consignment_id})",
            location=city_val or "Merchant Warehouse",
            source="dispatch",
            timestamp=datetime.utcnow(),
        )
        db.add(event)

        old_status = order.status
        order.status = OrderStatus.IN_COURIER.value

        audit = OrderStatusHistory(
            order_id=order.id,
            tenant_id=order.tenant_id,
            from_status=old_status.value if hasattr(old_status, "value") else str(old_status),
            to_status=OrderStatus.IN_COURIER.value,
            changed_by_user_id=user_id,
            reason=f"Dispatched via {request_in.provider.value.title()} (Consignment #{shipment.consignment_id})",
        )
        db.add(audit)

        await db.commit()
        await invalidate_money_caches(tenant_id)
        stmt = (
            select(CourierShipment)
            .where(CourierShipment.id == shipment.id)
            .options(selectinload(CourierShipment.tracking_events))
        )
        return (await db.execute(stmt)).scalar_one()

    @classmethod
    async def bulk_dispatch_orders(
        cls,
        db: AsyncSession,
        tenant_id: str,
        req: BulkDispatchRequest,
        user_id: Optional[str] = None,
    ) -> BulkDispatchResponse:
        """
        Dispatches multiple orders at once.
        Uses Steadfast native /create_order/bulk-order (batches of <= 500) when provider is Steadfast,
        or orchestrates individual parcel creation for Pathao/eCourier.
        """
        results: List[BulkDispatchItemResult] = []
        cred = await cls.get_active_credential(db, tenant_id, req.provider)

        # Fetch all requested orders + active shipment check
        orders_res = await db.execute(
            select(Order).where(
                and_(Order.tenant_id == tenant_id, Order.id.in_(req.order_ids))
            )
        )
        orders_by_id = {o.id: o for o in orders_res.scalars().all()}

        active_res = await db.execute(
            select(CourierShipment.order_id).where(
                and_(
                    CourierShipment.order_id.in_(req.order_ids),
                    CourierShipment.status.notin_([ShipmentStatus.CANCELLED, ShipmentStatus.RETURNED]),
                )
            )
        )
        already_dispatched = {row[0] for row in active_res.all()}

        eligible_orders: List[Order] = []
        for oid in req.order_ids:
            order = orders_by_id.get(oid)
            if not order:
                results.append(BulkDispatchItemResult(order_id=oid, success=False, error="Order not found"))
            elif oid in already_dispatched:
                results.append(
                    BulkDispatchItemResult(
                        order_id=oid,
                        order_number=order.order_number,
                        success=False,
                        error="Already has an active courier shipment",
                    )
                )
            else:
                eligible_orders.append(order)

        if req.provider == CourierProvider.STEADFAST and eligible_orders:
            connector = SteadfastConnector()
            bulk_payload = [
                {
                    "invoice": o.order_number,
                    "recipient_name": o.customer_name,
                    "recipient_phone": o.customer_phone,
                    "recipient_address": o.shipping_address,
                    "recipient_city": o.shipping_city,
                    "cod_amount": o.total_amount,
                    "note": req.notes or o.internal_notes,
                }
                for o in eligible_orders
            ]
            api_results = await connector.create_bulk_parcels(cred, bulk_payload)
            orders_by_inv = {o.order_number: o for o in eligible_orders}

            for item in api_results:
                order = orders_by_inv.get(item["invoice"])
                if not order:
                    continue
                if item.get("status") == "success":
                    cod_amount = order.total_amount
                    delivery_fee = item.get("delivery_fee", Decimal("60.00"))
                    cod_fee = (cod_amount * Decimal("0.01")).quantize(Decimal("0.01"))
                    shipment = CourierShipment(
                        tenant_id=tenant_id,
                        order_id=order.id,
                        provider=CourierProvider.STEADFAST,
                        consignment_id=item["consignment_id"],
                        tracking_code=item.get("tracking_code"),
                        invoice_number=order.order_number,
                        status=item.get("shipment_status", ShipmentStatus.BOOKED),
                        raw_status=item.get("raw_status", "in_review"),
                        recipient_name=order.customer_name,
                        recipient_phone=order.customer_phone,
                        recipient_address=order.shipping_address,
                        recipient_city=order.shipping_city,
                        item_weight=req.item_weight,
                        delivery_type=req.delivery_type,
                        cod_amount=cod_amount,
                        delivery_fee=delivery_fee,
                        cod_fee=cod_fee,
                        estimated_delivery_date=datetime.utcnow() + timedelta(days=2),
                        notes=req.notes,
                    )
                    db.add(shipment)
                    await db.flush()

                    db.add(
                        CourierTrackingEvent(
                            shipment_id=shipment.id,
                            event_status="BOOKED",
                            raw_status="in_review",
                            message=f"Bulk dispatched via Steadfast (CID: {shipment.consignment_id})",
                            location=order.shipping_city or "Merchant Warehouse",
                            source="dispatch",
                            timestamp=datetime.utcnow(),
                        )
                    )
                    old_st = order.status
                    order.status = OrderStatus.IN_COURIER.value
                    db.add(
                        OrderStatusHistory(
                            order_id=order.id,
                            tenant_id=tenant_id,
                            from_status=old_st.value if hasattr(old_st, "value") else str(old_st),
                            to_status=OrderStatus.IN_COURIER.value,
                            changed_by_user_id=user_id,
                            reason=f"Bulk dispatched via Steadfast (Consignment #{shipment.consignment_id})",
                        )
                    )
                    results.append(
                        BulkDispatchItemResult(
                            order_id=order.id,
                            order_number=order.order_number,
                            success=True,
                            consignment_id=shipment.consignment_id,
                            tracking_code=shipment.tracking_code,
                            shipment_id=shipment.id,
                        )
                    )
                else:
                    results.append(
                        BulkDispatchItemResult(
                            order_id=order.id,
                            order_number=order.order_number,
                            success=False,
                            error=item.get("error") or "Dispatch failed",
                        )
                    )
            await db.commit()
        else:
            connector = cls.get_connector(req.provider)
            sem = asyncio.Semaphore(5)

            async def create_single_parcel(order: Order):
                cod_amount = order.total_amount
                city_val = order.shipping_city
                async with sem:
                    try:
                        booking_result = await connector.create_parcel(
                            credential=cred,
                            invoice_number=order.order_number,
                            recipient_name=order.customer_name,
                            recipient_phone=order.customer_phone,
                            recipient_address=order.shipping_address,
                            cod_amount=cod_amount,
                            notes=req.notes or order.internal_notes,
                            recipient_city=city_val,
                            item_weight=req.item_weight,
                            delivery_type=req.delivery_type,
                            item_description=f"Order {order.order_number}",
                            item_quantity=1,
                            db=db,
                        )
                        return (order, booking_result, None)
                    except Exception as e:
                        return (order, None, e)

            api_tasks = await asyncio.gather(*(create_single_parcel(o) for o in eligible_orders))

            for order, booking_result, err in api_tasks:
                if err or not booking_result:
                    results.append(
                        BulkDispatchItemResult(
                            order_id=order.id,
                            order_number=order.order_number,
                            success=False,
                            error=str(getattr(err, "detail", str(err))),
                        )
                    )
                else:
                    cod_amount = order.total_amount
                    delivery_fee = booking_result.get("delivery_fee", Decimal("60.00"))
                    cod_fee = (cod_amount * Decimal("0.01")).quantize(Decimal("0.01"))
                    shipment = CourierShipment(
                        tenant_id=tenant_id,
                        order_id=order.id,
                        provider=req.provider,
                        consignment_id=booking_result["consignment_id"],
                        tracking_code=booking_result.get("tracking_code"),
                        invoice_number=order.order_number,
                        status=booking_result.get("status", ShipmentStatus.BOOKED),
                        raw_status=booking_result.get("raw_status"),
                        recipient_name=order.customer_name,
                        recipient_phone=order.customer_phone,
                        recipient_address=order.shipping_address,
                        recipient_city=order.shipping_city,
                        item_weight=req.item_weight,
                        delivery_type=req.delivery_type,
                        cod_amount=cod_amount,
                        delivery_fee=delivery_fee,
                        cod_fee=cod_fee,
                        estimated_delivery_date=datetime.utcnow() + timedelta(days=2),
                        notes=req.notes,
                    )
                    db.add(shipment)
                    await db.flush()

                    db.add(
                        CourierTrackingEvent(
                            shipment_id=shipment.id,
                            event_status="BOOKED",
                            raw_status=str(booking_result.get("raw_status") or "booked"),
                            message=f"Bulk dispatched via {req.provider.value.title()} (CID: {shipment.consignment_id})",
                            location=order.shipping_city or "Merchant Warehouse",
                            source="dispatch",
                            timestamp=datetime.utcnow(),
                        )
                    )
                    old_st = order.status
                    order.status = OrderStatus.IN_COURIER.value
                    db.add(
                        OrderStatusHistory(
                            order_id=order.id,
                            tenant_id=tenant_id,
                            from_status=old_st.value if hasattr(old_st, "value") else str(old_st),
                            to_status=OrderStatus.IN_COURIER.value,
                            changed_by_user_id=user_id,
                            reason=f"Bulk dispatched via {req.provider.value.title()} (Consignment #{shipment.consignment_id})",
                        )
                    )
                    results.append(
                        BulkDispatchItemResult(
                            order_id=order.id,
                            order_number=order.order_number,
                            success=True,
                            consignment_id=shipment.consignment_id,
                            tracking_code=shipment.tracking_code,
                            shipment_id=shipment.id,
                        )
                    )
            await db.commit()

        succeeded = sum(1 for r in results if r.success)
        return BulkDispatchResponse(
            provider=req.provider,
            total_requested=len(req.order_ids),
            succeeded_count=succeeded,
            failed_count=len(results) - succeeded,
            results=results,
        )

    # ==========================================
    # Shipments Query, Sync, Cancel & Webhooks
    # ==========================================
    @classmethod
    def _build_shipments_conditions(
        cls,
        tenant_id: str,
        provider: Optional[str] = None,
        status_filter: Optional[str] = None,
        is_settled: Optional[bool] = None,
        days: Optional[int] = None,
        search: Optional[str] = None,
    ) -> List[Any]:
        conditions: List[Any] = [CourierShipment.tenant_id == tenant_id]

        if provider and provider != "all":
            try:
                conditions.append(CourierShipment.provider == CourierProvider(provider.strip().lower()))
            except ValueError:
                conditions.append(CourierShipment.provider == provider)

        if status_filter and status_filter != "all":
            norm_st = status_filter.strip().lower()
            if norm_st == "delivered":
                conditions.append(
                    CourierShipment.status.in_([ShipmentStatus.DELIVERED, ShipmentStatus.PARTIALLY_DELIVERED])
                )
            elif norm_st == "booked":
                conditions.append(
                    CourierShipment.status.in_([ShipmentStatus.BOOKED, ShipmentStatus.PENDING])
                )
            else:
                try:
                    conditions.append(CourierShipment.status == ShipmentStatus(norm_st))
                except ValueError:
                    conditions.append(CourierShipment.status == status_filter)

        if is_settled is not None:
            conditions.append(CourierShipment.is_settled == is_settled)
        if days and days > 0:
            cutoff = datetime.utcnow() - timedelta(days=days)
            conditions.append(CourierShipment.created_at >= cutoff)
        if search and search.strip():
            term = f"%{search.strip()}%"
            conditions.append(
                or_(
                    CourierShipment.consignment_id.ilike(term),
                    CourierShipment.tracking_code.ilike(term),
                    CourierShipment.invoice_number.ilike(term),
                    CourierShipment.recipient_phone.ilike(term),
                    CourierShipment.recipient_name.ilike(term),
                )
            )
        return conditions

    @classmethod
    async def list_shipments(
        cls,
        db: AsyncSession,
        tenant_id: str,
        provider: Optional[str] = None,
        status: Optional[str] = None,
        is_settled: Optional[bool] = None,
        days: Optional[int] = None,
        search: Optional[str] = None,
        skip: int = 0,
        limit: int = 50,
    ) -> List[CourierShipment]:
        conditions = cls._build_shipments_conditions(
            tenant_id=tenant_id,
            provider=provider,
            status_filter=status,
            is_settled=is_settled,
            days=days,
            search=search,
        )
        stmt = (
            select(CourierShipment)
            .where(and_(*conditions))
            .options(selectinload(CourierShipment.tracking_events))
            .order_by(CourierShipment.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        res = await db.execute(stmt)
        return res.scalars().all()

    @classmethod
    async def list_shipments_paginated(
        cls,
        db: AsyncSession,
        tenant_id: str,
        provider: Optional[str] = None,
        status: Optional[str] = None,
        is_settled: Optional[bool] = None,
        days: Optional[int] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> Dict[str, Any]:
        conditions = cls._build_shipments_conditions(
            tenant_id=tenant_id,
            provider=provider,
            status_filter=status,
            is_settled=is_settled,
            days=days,
            search=search,
        )
        where_clause = and_(*conditions)
        safe_page = max(page, 1)
        skip = (safe_page - 1) * page_size

        total_col = func.count(CourierShipment.id).over().label("total_count")
        stmt = (
            select(CourierShipment, total_col)
            .where(where_clause)
            .options(noload(CourierShipment.tracking_events))
            .order_by(CourierShipment.created_at.desc(), CourierShipment.id.desc())
            .offset(skip)
            .limit(page_size)
        )
        rows = (await db.execute(stmt)).all()

        if rows:
            items = [row[0] for row in rows]
            total = int(rows[0][1] or 0)
            total_pages = max(1, (total + page_size - 1) // page_size)
        elif safe_page > 1:
            total = int(
                (await db.execute(select(func.count(CourierShipment.id)).where(where_clause))).scalar() or 0
            )
            total_pages = max(1, (total + page_size - 1) // page_size)
            safe_page = min(safe_page, total_pages)
            if total > 0:
                retry_stmt = (
                    select(CourierShipment)
                    .where(where_clause)
                    .options(noload(CourierShipment.tracking_events))
                    .order_by(CourierShipment.created_at.desc(), CourierShipment.id.desc())
                    .offset((safe_page - 1) * page_size)
                    .limit(page_size)
                )
                items = (await db.execute(retry_stmt)).scalars().all()
            else:
                items = []
        else:
            items = []
            total = 0
            total_pages = 1

        return {
            "items": items,
            "total": total,
            "page": safe_page,
            "page_size": page_size,
            "total_pages": total_pages,
        }

    @classmethod
    async def get_shipment_detail(
        cls, db: AsyncSession, tenant_id: str, shipment_id: str
    ) -> CourierShipment:
        stmt = (
            select(CourierShipment)
            .where(
                and_(
                    CourierShipment.id == shipment_id,
                    CourierShipment.tenant_id == tenant_id,
                )
            )
            .options(selectinload(CourierShipment.tracking_events))
        )
        res = await db.execute(stmt)
        shipment = res.scalar_one_or_none()
        if not shipment:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Courier shipment not found.",
            )
        return shipment

    @classmethod
    async def get_shipment_by_order(
        cls, db: AsyncSession, tenant_id: str, order_id: str
    ) -> Optional[CourierShipment]:
        stmt = (
            select(CourierShipment)
            .where(
                and_(
                    CourierShipment.order_id == order_id,
                    CourierShipment.tenant_id == tenant_id,
                )
            )
            .options(selectinload(CourierShipment.tracking_events))
            .order_by(CourierShipment.created_at.desc())
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    @classmethod
    async def _apply_status_transition(
        cls,
        db: AsyncSession,
        shipment: CourierShipment,
        new_canonical: ShipmentStatus,
        raw_status: str,
        message: str,
        location: Optional[str] = None,
        source: str = "webhook",
        collected_amount: Optional[Decimal] = None,
        delivery_fee: Optional[Decimal] = None,
        return_fee: Optional[Decimal] = None,
    ) -> bool:
        """Applies shipment status change, updates linked Order + CRM, and logs event if changed."""
        old_status = shipment.status
        old_raw = shipment.raw_status
        if source != "manual":
            if old_status == ShipmentStatus.RETURNED and new_canonical == ShipmentStatus.CANCELLED:
                new_canonical = ShipmentStatus.RETURNED  # Same "cancelled" message, already understood as a return
            new_canonical = resolve_return(shipment.provider, new_canonical, old_raw)
        shipment.status = new_canonical
        shipment.raw_status = raw_status

        if delivery_fee is not None and delivery_fee > Decimal("0.00"):
            shipment.delivery_fee = delivery_fee

        if return_fee is not None and return_fee > Decimal("0.00"):
            shipment.return_fee = return_fee

        order: Optional[Order] = None
        is_final = new_canonical in (*DELIVERED_STATUSES, ShipmentStatus.RETURNED, ShipmentStatus.CANCELLED)
        if is_final:
            if new_canonical in DELIVERED_STATUSES:
                shipment.collected_amount = (
                    collected_amount
                    if collected_amount is not None and collected_amount > Decimal("0.00")
                    else shipment.cod_amount
                )
                if not shipment.delivery_date:
                    shipment.delivery_date = datetime.utcnow()

            order = (
                await db.execute(select(Order).where(Order.id == shipment.order_id))
            ).scalar_one_or_none()
            if order:
                history = apply_outcome(order, shipment)
                if history:
                    db.add(history)

        changed = (old_status != new_canonical) or (old_raw != raw_status)
        if changed or source == "webhook":
            db.add(
                CourierTrackingEvent(
                    shipment_id=shipment.id,
                    event_status=new_canonical.value.upper(),
                    raw_status=raw_status,
                    message=message,
                    location=location,
                    source=source,
                    timestamp=datetime.utcnow(),
                )
            )

        await db.commit()
        if changed or is_final:
            await invalidate_money_caches(shipment.tenant_id)

        # Sync CRM profile metrics & optional Two-Way Store Sync when order transitions
        if order:
            try:
                await CRMService.sync_customer_from_order(db, order.tenant_id, order)
            except Exception as e:
                logger.warning(f"CRM post-delivery sync warning: {e}")
            try:
                from app.modules.orders.woocommerce import WooCommerceConnector
                await WooCommerceConnector.push_order_update(
                    db, order.tenant_id, order, reason=message
                )
            except Exception as e:
                logger.warning(f"WooCommerce post-courier sync warning: {e}")

        return changed

    @classmethod
    async def sync_shipment_status(
        cls, db: AsyncSession, tenant_id: str, shipment_id: str
    ) -> CourierShipment:
        """Polls live status from the courier API and updates local shipment & order state."""
        shipment = await cls.get_shipment_detail(db, tenant_id, shipment_id)
        cred = await cls.get_optional_credential(db, tenant_id, shipment.provider)
        if not cred:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{shipment.provider.value.title()} is not currently connected for this workspace.",
            )
        connector = cls.get_connector(shipment.provider)

        try:
            if shipment.provider == CourierProvider.PATHAO:
                tracking = await connector.get_tracking_status(
                    credential=cred,
                    consignment_id=shipment.consignment_id,
                    invoice_number=shipment.invoice_number,
                    tracking_code=shipment.tracking_code,
                    db=db,
                )
            else:
                tracking = await connector.get_tracking_status(
                    credential=cred,
                    consignment_id=shipment.consignment_id,
                    invoice_number=shipment.invoice_number,
                    tracking_code=shipment.tracking_code,
                )
        except RuntimeError as e:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))

        shipment.last_polled_at = datetime.utcnow()

        await cls._apply_status_transition(
            db=db,
            shipment=shipment,
            new_canonical=tracking["status"],
            raw_status=str(tracking.get("raw_status") or tracking["status"].value),
            message=tracking.get("message") or f"Synced status from {shipment.provider.value.title()}",
            location=tracking.get("location"),
            source="polling",
            collected_amount=tracking.get("collected_amount"),
            delivery_fee=tracking.get("delivery_fee"),
        )
        return await cls.get_shipment_detail(db, tenant_id, shipment_id)

    @classmethod
    async def _find_or_create_order_for_shipment(
        cls,
        db: AsyncSession,
        tenant_id: str,
        provider: CourierProvider,
        invoice_number: Optional[str],
        recipient_name: Optional[str],
        recipient_phone: Optional[str],
        recipient_address: Optional[str],
        recipient_city: Optional[str],
        cod_amount: Decimal,
        shipment_status: ShipmentStatus,
    ) -> Order:
        """Matches an existing workspace Order by invoice/order_number, or creates a synced Order."""
        clean_inv = (invoice_number or "").strip()
        if clean_inv:
            existing_res = await db.execute(
                select(Order).where(
                    and_(
                        Order.tenant_id == tenant_id,
                        or_(
                            Order.order_number == clean_inv,
                            Order.external_order_id == clean_inv,
                        ),
                    )
                )
            )
            existing_order = existing_res.scalars().first()
            if existing_order:
                return existing_order

        matcher = await OpenOrderMatcher.load(db, tenant_id, phone=recipient_phone or "")
        same_order = matcher.take(recipient_phone, cod_amount, booked_at=datetime.utcnow())
        if same_order:
            return same_order

        if shipment_status in (ShipmentStatus.DELIVERED, ShipmentStatus.PARTIALLY_DELIVERED):
            order_status = OrderStatus.DELIVERED.value
            pay_status = PaymentStatus.PAID.value
        elif shipment_status == ShipmentStatus.RETURNED:
            order_status = OrderStatus.RETURNED.value
            pay_status = PaymentStatus.PENDING.value
        elif shipment_status == ShipmentStatus.CANCELLED:
            order_status = OrderStatus.CANCELLED.value
            pay_status = PaymentStatus.PENDING.value
        else:
            order_status = OrderStatus.IN_COURIER.value
            pay_status = PaymentStatus.PENDING.value

        generated_number = clean_inv or f"{provider.value[:3].upper()}-{uuid.uuid4().hex[:6].upper()}"
        order = Order(
            tenant_id=tenant_id,
            order_number=generated_number,
            source=OrderSource.API.value,
            status=order_status,
            payment_method=PaymentMethod.COD.value,
            payment_status=pay_status,
            customer_name=(recipient_name or "Courier Customer").strip(),
            customer_phone=(recipient_phone or "01000000000").strip(),
            shipping_address=(recipient_address or "Imported from courier").strip(),
            shipping_city=recipient_city,
            subtotal=cod_amount,
            total_amount=cod_amount,
            external_order_id=clean_inv or None,
            internal_notes=f"Auto-synced from {provider.value.title()} courier",
            order_date=datetime.utcnow(),
        )
        db.add(order)
        await db.flush()
        return order

    @classmethod
    async def sync_connected_couriers(
        cls,
        db: AsyncSession,
        tenant_id: str,
        provider: Optional[CourierProvider] = None,
    ) -> Dict[str, Any]:
        """
        Syncs ONLY the couriers connected by this workspace:
        1. Attempts invoice-based matching for existing unlinked workspace orders (e.g. Steadfast live).
        2. Polls all active (non-terminal) shipments across the connected provider(s).
        """
        from app.modules.couriers.polling import poll_active_shipments

        cred_conditions = [
            CourierCredential.tenant_id == tenant_id,
            CourierCredential.is_active == True,
        ]
        if provider:
            cred_conditions.append(CourierCredential.provider == provider)

        creds = (await db.execute(select(CourierCredential).where(and_(*cred_conditions)))).scalars().all()
        if not creds:
            return {
                "connected_providers": [],
                "checked": 0,
                "updated": 0,
                "matched_orders": 0,
                "errors": 0,
                "provider": provider.value if provider else "connected",
                "polled_at": datetime.utcnow().isoformat(),
                "message": "No courier connected yet. Connect Steadfast, Pathao, or eCourier first.",
            }

        connected_providers = sorted({c.provider.value for c in creds})
        matched_orders = 0

        # Step 1: Match existing unlinked workspace orders against live Steadfast /status_by_invoice
        stdf_cred = next((c for c in creds if c.provider == CourierProvider.STEADFAST), None)
        if stdf_cred and not SteadfastConnector.is_mock_credential(stdf_cred):
            subq = select(CourierShipment.order_id).where(
                and_(
                    CourierShipment.tenant_id == tenant_id,
                    CourierShipment.status.notin_([ShipmentStatus.CANCELLED]),
                )
            )
            unlinked_orders = (
                await db.execute(
                    select(Order)
                    .where(
                        and_(
                            Order.tenant_id == tenant_id,
                            Order.status != OrderStatus.CANCELLED.value,
                            ~Order.id.in_(subq),
                        )
                    )
                    .order_by(Order.created_at.desc())
                    .limit(40)
                )
            ).scalars().all()

            stdf_connector = SteadfastConnector()
            sem = asyncio.Semaphore(5)

            async def lookup_invoice(order: Order):
                async with sem:
                    try:
                        res = await stdf_connector.get_tracking_status(
                            credential=stdf_cred,
                            consignment_id="",
                            invoice_number=order.order_number,
                        )
                        return order, res
                    except Exception:
                        return order, None

            if unlinked_orders:
                matches = await asyncio.gather(*(lookup_invoice(o) for o in unlinked_orders))
                for order, tracking in matches:
                    if not tracking:
                        continue
                    cid = str(tracking.get("consignment_id") or "").strip()
                    if not cid:
                        continue
                    dup_check = (
                        await db.execute(
                            select(CourierShipment).where(CourierShipment.consignment_id == cid)
                        )
                    ).scalar_one_or_none()
                    if dup_check:
                        continue

                    cod_amt = tracking.get("cod_amount") or order.total_amount
                    del_fee = tracking.get("delivery_fee") or Decimal("60.00")
                    shipment = CourierShipment(
                        tenant_id=tenant_id,
                        order_id=order.id,
                        provider=CourierProvider.STEADFAST,
                        consignment_id=cid,
                        tracking_code=tracking.get("tracking_code") or f"STDF{cid}",
                        invoice_number=order.order_number,
                        status=tracking["status"],
                        raw_status=str(tracking.get("raw_status") or tracking["status"].value),
                        recipient_name=tracking.get("recipient_name") or order.customer_name,
                        recipient_phone=tracking.get("recipient_phone") or order.customer_phone,
                        recipient_address=tracking.get("recipient_address") or order.shipping_address,
                        recipient_city=order.shipping_city,
                        cod_amount=cod_amt,
                        delivery_fee=del_fee,
                        cod_fee=cod_fee_for(cod_amt),
                        last_polled_at=datetime.utcnow(),
                    )
                    db.add(shipment)
                    await db.flush()
                    await cls._apply_status_transition(
                        db=db,
                        shipment=shipment,
                        new_canonical=tracking["status"],
                        raw_status=str(tracking.get("raw_status") or tracking["status"].value),
                        message=f"Auto-matched existing Steadfast parcel (CID: {cid})",
                        source="sync",
                        collected_amount=tracking.get("collected_amount"),
                        delivery_fee=del_fee,
                    )
                    matched_orders += 1

        # Step 2: Poll all active shipments for connected provider(s)
        poll_summary = await poll_active_shipments(db, tenant_id=tenant_id, provider=provider)
        await invalidate_money_caches(tenant_id)

        checked = int(poll_summary.get("checked", 0))
        updated = int(poll_summary.get("updated", 0))
        errors = int(poll_summary.get("errors", 0))
        return {
            "connected_providers": connected_providers,
            "checked": checked,
            "updated": updated,
            "matched_orders": matched_orders,
            "errors": errors,
            "provider": provider.value if provider else "connected",
            "polled_at": poll_summary.get("polled_at") or datetime.utcnow().isoformat(),
            "message": (
                f"Synced {', '.join(p.title() for p in connected_providers)}: "
                f"matched {matched_orders} existing order(s), checked {checked} active parcel(s), updated {updated}."
            ),
        }

    @classmethod
    async def import_shipments(
        cls,
        db: AsyncSession,
        tenant_id: str,
        req: CourierImportRequest,
    ) -> CourierImportResponse:
        """
        Imports existing or externally created courier parcels (via consignment IDs or portal CSV export)
        for a connected courier, fetching live status and linking/creating Orders automatically.
        """
        provider = req.provider
        if provider:
            cred = await cls.get_optional_credential(db, tenant_id, provider)
            if not cred:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"{provider.value.title()} is not connected. Connect its API credentials first.",
                )
        else:
            res = await db.execute(
                select(CourierCredential)
                .where(
                    and_(
                        CourierCredential.tenant_id == tenant_id,
                        CourierCredential.is_active == True,
                    )
                )
                .order_by(CourierCredential.is_default.desc())
            )
            cred = res.scalars().first()
            if not cred:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No courier is connected yet. Connect a courier API first.",
                )
            provider = cred.provider

        connector = cls.get_connector(provider)
        is_mock = connector.is_mock_credential(cred)
        tz_name = (await db.execute(select(Tenant.timezone).where(Tenant.id == tenant_id))).scalar_one_or_none()
        offset = utc_offset(tz_name)

        normalized_items: List[Dict[str, Any]] = []
        seen_keys = set()

        for raw_cid in req.consignment_ids:
            clean = (raw_cid or "").strip()
            if not clean or clean in seen_keys:
                continue
            seen_keys.add(clean)
            normalized_items.append({"consignment_id": clean})

        for row in req.rows:
            cid = (row.consignment_id or "").strip() or None
            trk = (row.tracking_code or "").strip() or None
            inv = (row.invoice_number or "").strip() or None
            key = cid or trk or inv
            if not key or key in seen_keys:
                continue
            seen_keys.add(key)
            normalized_items.append(
                {
                    "consignment_id": cid,
                    "tracking_code": trk,
                    "invoice_number": inv,
                    "recipient_name": row.recipient_name,
                    "recipient_phone": row.recipient_phone,
                    "recipient_address": row.recipient_address,
                    "recipient_city": row.recipient_city,
                    "cod_amount": row.cod_amount,
                    "collected_amount": row.collected_amount,
                    "delivery_fee": row.delivery_fee,
                    "cod_fee": row.cod_fee,
                    "return_fee": row.return_fee,
                    "raw_status": row.raw_status,
                    "payment_status": row.payment_status,
                    "rider_name": row.rider_name,
                    "rider_phone": row.rider_phone,
                    "notes": row.notes,
                    "created_at": local_to_utc(row.created_at, offset),
                    "delivery_date": local_to_utc(row.delivery_date, offset),
                }
            )

        if not normalized_items:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provide at least one consignment ID, tracking code, or CSV/Excel row.",
            )

        terminal_statuses = {
            ShipmentStatus.DELIVERED,
            ShipmentStatus.PARTIALLY_DELIVERED,
            ShipmentStatus.RETURNED,
            ShipmentStatus.CANCELLED,
        }

        # Step 1: Concurrently fetch live courier API status ONLY for items without a terminal snapshot
        items_needing_api = []
        non_terminal_with_raw = sum(
            1
            for it in normalized_items
            if it.get("raw_status") and cls.map_status(provider, str(it["raw_status"])) not in terminal_statuses
        )
        for idx, it in enumerate(normalized_items):
            if is_mock:
                continue
            raw_st = it.get("raw_status")
            if not raw_st:
                items_needing_api.append(idx)
            elif cls.map_status(provider, str(raw_st)) not in terminal_statuses and non_terminal_with_raw <= 50:
                items_needing_api.append(idx)

        tracking_by_idx: Dict[int, Dict[str, Any]] = {}
        api_error_by_idx: Dict[int, str] = {}

        if items_needing_api:
            if provider == CourierProvider.PATHAO:
                try:
                    await connector._ensure_token(cred, db=db)
                except Exception as e:
                    logger.warning(f"Pathao token refresh before import failed: {e}")

            sem = asyncio.Semaphore(8)

            async def _fetch_one(idx: int):
                it = normalized_items[idx]
                async with sem:
                    try:
                        res = await connector.get_tracking_status(
                            credential=cred,
                            consignment_id=it.get("consignment_id") or "",
                            invoice_number=it.get("invoice_number"),
                            tracking_code=it.get("tracking_code"),
                        )
                        return idx, res, None
                    except Exception as e:
                        return idx, None, str(e)

            fetched = await asyncio.gather(*(_fetch_one(i) for i in items_needing_api))
            for idx, res, err in fetched:
                if res:
                    tracking_by_idx[idx] = res
                elif err:
                    api_error_by_idx[idx] = err

        # Step 2: Pre-load existing shipments and orders in bulk to avoid N+1 DB round-trips
        cand_cids: List[str] = []
        cand_trks: List[str] = []
        cand_invs: List[str] = []
        for idx, it in enumerate(normalized_items):
            tr = tracking_by_idx.get(idx)
            cid = str((tr.get("consignment_id") if tr else None) or it.get("consignment_id") or it.get("tracking_code") or it.get("invoice_number") or "").strip()
            trk = str((tr.get("tracking_code") if tr else None) or it.get("tracking_code") or cid).strip()
            inv = ((tr.get("invoice_number") if tr else None) or it.get("invoice_number") or "").strip()
            if cid:
                cand_cids.append(cid)
            if trk:
                cand_trks.append(trk)
            if inv:
                cand_invs.append(inv)

        ship_by_cid: Dict[str, CourierShipment] = {}
        ship_by_trk: Dict[str, CourierShipment] = {}
        for i in range(0, max(len(cand_cids), 1), 400):
            cid_chunk = cand_cids[i : i + 400]
            trk_chunk = cand_trks[i : i + 400]
            conds = []
            if cid_chunk:
                conds.append(CourierShipment.consignment_id.in_(cid_chunk))
            if trk_chunk:
                conds.append(
                    and_(
                        CourierShipment.tenant_id == tenant_id,
                        CourierShipment.tracking_code.in_(trk_chunk),
                    )
                )
            if conds:
                existing_ships = (
                    await db.execute(select(CourierShipment).where(or_(*conds)))
                ).scalars().all()
                for s in existing_ships:
                    ship_by_cid[s.consignment_id] = s
                    if s.tenant_id == tenant_id and s.tracking_code:
                        ship_by_trk[s.tracking_code] = s

        order_by_inv: Dict[str, Order] = {}
        for i in range(0, len(cand_invs), 400):
            inv_chunk = cand_invs[i : i + 400]
            existing_orders = (
                await db.execute(
                    select(Order).where(
                        and_(
                            Order.tenant_id == tenant_id,
                            or_(
                                Order.order_number.in_(inv_chunk),
                                Order.external_order_id.in_(inv_chunk),
                            ),
                        )
                    )
                )
            ).scalars().all()
            for o in existing_orders:
                if o.order_number:
                    order_by_inv[o.order_number] = o
                if o.external_order_id:
                    order_by_inv[o.external_order_id] = o

        # Orders behind the parcels we already know, so a re-import also brings them up to date
        order_by_id: Dict[str, Order] = {}
        known_order_ids = list({s.order_id for s in ship_by_cid.values() if s.tenant_id == tenant_id})
        for i in range(0, len(known_order_ids), 400):
            for o in (
                await db.execute(select(Order).where(Order.id.in_(known_order_ids[i : i + 400])))
            ).scalars().all():
                order_by_id[o.id] = o
        open_orders = await OpenOrderMatcher.load(db, tenant_id)

        # Step 3: Batch-create / update Orders, Shipments, and Tracking Events
        results: List[CourierImportItemResult] = []
        imported_count = 0
        updated_count = 0
        failed_count = 0
        now = datetime.utcnow()
        new_orders: List[Order] = []
        new_shipments: List[CourierShipment] = []
        new_events: List[CourierTrackingEvent] = []
        new_history: List[OrderStatusHistory] = []

        for idx, item in enumerate(normalized_items):
            cid = item.get("consignment_id")
            trk = item.get("tracking_code")
            inv = item.get("invoice_number")
            identifier = cid or trk or inv or f"row-{idx + 1}"

            if idx in api_error_by_idx and not item.get("raw_status"):
                failed_count += 1
                results.append(
                    CourierImportItemResult(
                        identifier=identifier,
                        action="failed",
                        error=api_error_by_idx[idx],
                    )
                )
                continue

            tracking = tracking_by_idx.get(idx)
            resolved_cid = str(
                (tracking.get("consignment_id") if tracking else None)
                or cid
                or trk
                or inv
                or ""
            ).strip()
            if not resolved_cid:
                failed_count += 1
                results.append(
                    CourierImportItemResult(
                        identifier=identifier,
                        action="failed",
                        error="Missing consignment ID or tracking code.",
                    )
                )
                continue

            resolved_trk = str(
                (tracking.get("tracking_code") if tracking else None)
                or trk
                or resolved_cid
            ).strip()
            resolved_inv = (
                (tracking.get("invoice_number") if tracking else None)
                or inv
            )
            raw_st = str(
                (tracking.get("raw_status") if tracking else None)
                or item.get("raw_status")
                or ("in_review" if is_mock else "pending")
            )
            canonical = tracking["status"] if tracking else cls.map_status(provider, raw_st)

            cod_amt = (
                item.get("cod_amount")
                if item.get("cod_amount") is not None
                else (
                    tracking.get("cod_amount")
                    if tracking and tracking.get("cod_amount") is not None
                    else Decimal("0.00")
                )
            )
            del_fee = (
                item.get("delivery_fee")
                if item.get("delivery_fee") is not None
                else (tracking.get("delivery_fee") if tracking and tracking.get("delivery_fee") is not None else Decimal("0.00"))
            )
            cod_fee = item.get("cod_fee") if item.get("cod_fee") is not None else cod_fee_for(cod_amt)
            return_fee = item.get("return_fee") or Decimal("0.00")
            existing_ship = ship_by_cid.get(resolved_cid) or ship_by_trk.get(resolved_trk)
            canonical = resolve_return(
                provider, canonical, existing_ship.raw_status if existing_ship else None, del_fee
            )
            is_delivered = canonical in DELIVERED_STATUSES
            # A blank or zero "collected" on a delivered parcel means the file does not know it
            collected_amt = (
                item.get("collected_amount")
                if item.get("collected_amount")
                else (
                    tracking.get("collected_amount")
                    if tracking and tracking.get("collected_amount") is not None and tracking.get("collected_amount") > Decimal("0.00")
                    else (cod_amt if is_delivered else Decimal("0.00"))
                )
            )
            is_paid_settlement = (
                is_delivered
                and str(item.get("payment_status") or "").strip().lower() == "paid"
            )
            created_dt = item.get("created_at") or now
            reported_dt = item.get("delivery_date")
            delivery_dt = reported_dt or (created_dt if is_delivered else None)

            if existing_ship:
                if existing_ship.tenant_id != tenant_id:
                    failed_count += 1
                    results.append(
                        CourierImportItemResult(
                            identifier=identifier,
                            action="failed",
                            error="Consignment ID already belongs to another workspace.",
                        )
                    )
                    continue

                changed = (existing_ship.status != canonical) or (existing_ship.raw_status != raw_st)
                existing_ship.status = canonical
                existing_ship.raw_status = raw_st
                existing_ship.last_polled_at = now
                if del_fee > Decimal("0.00"):
                    existing_ship.delivery_fee = del_fee
                if return_fee > Decimal("0.00"):
                    existing_ship.return_fee = return_fee
                if item.get("cod_fee") is not None:
                    existing_ship.cod_fee = item["cod_fee"]
                if is_delivered:
                    existing_ship.collected_amount = (
                        collected_amt if collected_amt > Decimal("0.00") else existing_ship.cod_amount
                    )
                    if reported_dt or not existing_ship.delivery_date:
                        existing_ship.delivery_date = reported_dt or now
                known_order = order_by_id.get(existing_ship.order_id)
                if known_order:
                    history = apply_outcome(
                        known_order,
                        existing_ship,
                        closed_at=reported_dt,
                        reason=f"Updated from {provider.value.title()} file import ({raw_st})",
                    )
                    if history:
                        new_history.append(history)
                if is_paid_settlement and not existing_ship.is_settled:
                    existing_ship.is_settled = True
                    existing_ship.settled_at = delivery_dt or now
                if item.get("rider_name") and not existing_ship.rider_name:
                    existing_ship.rider_name = item["rider_name"]
                if item.get("rider_phone") and not existing_ship.rider_phone:
                    existing_ship.rider_phone = item["rider_phone"]

                if changed:
                    new_events.append(
                        CourierTrackingEvent(
                            id=str(uuid.uuid4()),
                            shipment_id=existing_ship.id,
                            event_status=canonical.value.upper(),
                            raw_status=raw_st,
                            message=(tracking.get("message") if tracking else None)
                            or f"Updated via import ({raw_st})",
                            location=tracking.get("location") if tracking else None,
                            source="import",
                            timestamp=now,
                        )
                    )

                updated_count += 1
                results.append(
                    CourierImportItemResult(
                        identifier=identifier,
                        action="updated",
                        consignment_id=existing_ship.consignment_id,
                        shipment_id=existing_ship.id,
                        order_id=existing_ship.order_id,
                        status=existing_ship.status.value,
                    )
                )
                continue

            rec_name = (item.get("recipient_name") or (tracking.get("recipient_name") if tracking else None) or "Courier Customer").strip()
            rec_phone = (item.get("recipient_phone") or (tracking.get("recipient_phone") if tracking else None) or "01000000000").strip()
            rec_addr = (item.get("recipient_address") or (tracking.get("recipient_address") if tracking else None) or "Imported from courier").strip()
            rec_city = item.get("recipient_city")

            order = order_by_inv.get(resolved_inv) if resolved_inv else None
            if not order:
                order = open_orders.take(rec_phone, cod_amt, booked_at=created_dt)
            is_own_order = order is not None
            if not order:
                if is_delivered:
                    order_status = OrderStatus.DELIVERED.value
                    pay_status = PaymentStatus.PAID.value
                elif canonical == ShipmentStatus.RETURNED:
                    order_status = OrderStatus.RETURNED.value
                    pay_status = PaymentStatus.PENDING.value
                elif canonical == ShipmentStatus.CANCELLED:
                    order_status = OrderStatus.CANCELLED.value
                    pay_status = PaymentStatus.PENDING.value
                else:
                    order_status = OrderStatus.IN_COURIER.value
                    pay_status = PaymentStatus.PENDING.value

                order_num = (resolved_inv or f"{provider.value[:3].upper()}-{resolved_cid}")[:50]
                order = Order(
                    id=str(uuid.uuid4()),
                    tenant_id=tenant_id,
                    order_number=order_num,
                    source=OrderSource.API.value,
                    status=order_status,
                    payment_method=PaymentMethod.COD.value,
                    payment_status=pay_status,
                    customer_name=rec_name[:255],
                    customer_phone=rec_phone[:50],
                    shipping_address=rec_addr,
                    shipping_city=rec_city[:100] if rec_city else None,
                    subtotal=cod_amt,
                    total_amount=cod_amt,
                    external_order_id=resolved_inv[:100] if resolved_inv else None,
                    internal_notes=f"Imported from {provider.value.title()} export",
                    order_date=created_dt,
                    created_at=created_dt,
                    updated_at=delivery_dt or created_dt,
                )
                if order.closed_at is not None:
                    order.closed_at = delivery_dt or created_dt
                new_orders.append(order)
                order_by_inv[order_num] = order

            shipment = CourierShipment(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                order_id=order.id,
                provider=provider,
                consignment_id=resolved_cid[:100],
                tracking_code=resolved_trk[:100] if resolved_trk else None,
                invoice_number=(resolved_inv or order.order_number)[:100],
                status=canonical,
                raw_status=raw_st[:100],
                recipient_name=rec_name[:255],
                recipient_phone=rec_phone[:50],
                recipient_address=rec_addr,
                recipient_city=(rec_city or order.shipping_city)[:100] if (rec_city or order.shipping_city) else None,
                cod_amount=cod_amt if cod_amt > Decimal("0.00") else order.total_amount,
                collected_amount=collected_amt,
                delivery_fee=del_fee,
                cod_fee=cod_fee,
                return_fee=return_fee,
                is_settled=is_paid_settlement,
                settled_at=(delivery_dt or now) if is_paid_settlement else None,
                delivery_date=delivery_dt,
                last_polled_at=now,
                rider_name=item["rider_name"][:150] if item.get("rider_name") else None,
                rider_phone=item["rider_phone"][:50] if item.get("rider_phone") else None,
                notes=item.get("notes"),
                created_at=created_dt,
                updated_at=delivery_dt or created_dt,
            )
            new_shipments.append(shipment)
            history = apply_outcome(
                order,
                shipment,
                closed_at=reported_dt if is_own_order else None,
                reason=f"Updated from {provider.value.title()} file import ({raw_st})",
            )
            if history:
                new_history.append(history)
            ship_by_cid[resolved_cid] = shipment
            if resolved_trk:
                ship_by_trk[resolved_trk] = shipment

            new_events.append(
                CourierTrackingEvent(
                    id=str(uuid.uuid4()),
                    shipment_id=shipment.id,
                    event_status=canonical.value.upper(),
                    raw_status=raw_st[:100],
                    message=(tracking.get("message") if tracking else None)
                    or f"Imported existing {provider.value.title()} parcel (CID: {resolved_cid})",
                    location=tracking.get("location") if tracking else None,
                    source="import",
                    timestamp=delivery_dt or created_dt,
                )
            )
            imported_count += 1
            results.append(
                CourierImportItemResult(
                    identifier=identifier,
                    action="imported",
                    consignment_id=shipment.consignment_id,
                    shipment_id=shipment.id,
                    order_id=order.id,
                    status=shipment.status.value,
                )
            )

        if new_orders:
            db.add_all(new_orders)
            await db.flush()
        if new_shipments:
            db.add_all(new_shipments)
            await db.flush()
        if new_events:
            db.add_all(new_events)
        if new_history:
            db.add_all(new_history)
        cred.last_synced_at = now
        cred.last_sync_error = None
        await db.commit()
        await invalidate_money_caches(tenant_id)

        return CourierImportResponse(
            provider=provider,
            total_submitted=len(normalized_items),
            imported_count=imported_count,
            updated_count=updated_count,
            failed_count=failed_count,
            results=results,
        )

    @classmethod
    async def cancel_shipment(
        cls, db: AsyncSession, tenant_id: str, shipment_id: str, reason: Optional[str] = None
    ) -> CourierShipment:
        shipment = await cls.get_shipment_detail(db, tenant_id, shipment_id)
        if shipment.status in (ShipmentStatus.DELIVERED, ShipmentStatus.RETURNED, ShipmentStatus.CANCELLED):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot cancel shipment in '{shipment.status.value}' state.",
            )
        cred = await cls.get_active_credential(db, tenant_id, shipment.provider)
        connector = cls.get_connector(shipment.provider)
        res = await connector.cancel_parcel(cred, shipment.consignment_id, reason=reason)
        if not res.get("success") and shipment.provider == CourierProvider.ECOURIER:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=res.get("message"))

        await cls._apply_status_transition(
            db=db,
            shipment=shipment,
            new_canonical=ShipmentStatus.CANCELLED,
            raw_status="cancelled",
            message=res.get("message") or reason or "Cancelled by merchant",
            source="manual",
        )
        return await cls.get_shipment_detail(db, tenant_id, shipment_id)

    @classmethod
    def _verify_webhook_headers(
        cls,
        provider: CourierProvider,
        cred: Optional[CourierCredential],
        headers: Optional[Dict[str, str]],
        raw_body: Optional[bytes],
    ) -> None:
        if not cred or not cred.webhook_secret:
            return
        secret = decrypt_secret(cred.webhook_secret)
        if not secret:
            return
        lower_headers = {k.lower(): v for k, v in (headers or {}).items()}
        if provider == CourierProvider.PATHAO:
            sig = lower_headers.get("x-pathao-signature")
            if not PathaoConnector.verify_webhook_signature(secret, sig, raw_body or b""):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid Pathao webhook signature.",
                )
        else:
            auth_hdr = lower_headers.get("authorization", "").replace("Bearer ", "").strip()
            custom_hdr = lower_headers.get("x-webhook-secret", "").strip()
            provided = auth_hdr or custom_hdr
            if not provided or not hmac.compare_digest(provided, secret):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or missing courier webhook secret.",
                )

    @classmethod
    async def process_courier_webhook(
        cls,
        db: AsyncSession,
        provider: CourierProvider,
        payload: Dict[str, Any],
        headers: Optional[Dict[str, str]] = None,
        raw_body: Optional[bytes] = None,
        tenant_id: Optional[str] = None,
        already_authorized: bool = False,
    ) -> Dict[str, Any]:
        """
        Universal webhook processor for Steadfast, Pathao, and eCourier.
        Verifies webhook signature if configured, auto-creates shipments for parcels
        created directly on the courier portal (when tenant_id is scoped), and syncs Order & CRM status.
        """
        event_name = str(payload.get("event") or "").strip().lower()
        if event_name == "webhook_integration":
            if tenant_id and not already_authorized:
                cred = await cls.get_optional_credential(db, tenant_id, provider)
                cls._verify_webhook_headers(provider, cred, headers, raw_body)
            return {"status": "success", "message": "Webhook integration verified."}

        consignment_id = str(
            payload.get("consignment_id")
            or payload.get("cid")
            or payload.get("consignment")
            or payload.get("tracking_no")
            or payload.get("tracking")
            or ""
        ).strip()
        invoice = str(
            payload.get("invoice")
            or payload.get("invoice_number")
            or payload.get("merchant_order_id")
            or payload.get("ep_id")
            or ""
        ).strip()
        raw_status = str(
            payload.get("order_status_slug")
            or payload.get("status")
            or payload.get("delivery_status")
            or payload.get("order_status")
            or payload.get("event")
            or ""
        ).strip()

        if not consignment_id and not invoice:
            return {"status": "ignored", "reason": "No identifier in webhook payload"}

        stmt = select(CourierShipment).options(selectinload(CourierShipment.tracking_events))
        if tenant_id:
            stmt = stmt.where(CourierShipment.tenant_id == tenant_id)
        if consignment_id:
            stmt = stmt.where(CourierShipment.consignment_id == consignment_id)
        elif invoice:
            stmt = stmt.where(CourierShipment.invoice_number == invoice)

        res = await db.execute(stmt)
        shipment = res.scalar_one_or_none()

        target_tenant_id = shipment.tenant_id if shipment else tenant_id
        if not target_tenant_id:
            return {"status": "ignored", "reason": f"No shipment matched for CID: {consignment_id}"}

        cred = await cls.get_optional_credential(db, target_tenant_id, provider)
        if not already_authorized:
            cls._verify_webhook_headers(provider, cred, headers, raw_body)

        new_canonical = cls.map_status(provider, raw_status)
        collected_amt = None
        if payload.get("collected_amount") is not None:
            collected_amt = Decimal(str(payload["collected_amount"]))
        elif payload.get("cod_collected") is not None:
            collected_amt = Decimal(str(payload["cod_collected"]))

        cod_amount_payload = None
        if payload.get("cod_amount") is not None:
            cod_amount_payload = Decimal(str(payload["cod_amount"]))
        elif payload.get("amount_to_collect") is not None:
            cod_amount_payload = Decimal(str(payload["amount_to_collect"]))

        delivery_fee = None
        if payload.get("delivery_fee") is not None:
            delivery_fee = Decimal(str(payload["delivery_fee"]))
        elif payload.get("delivery_charge") is not None:
            delivery_fee = Decimal(str(payload["delivery_charge"]))

        return_fee = None
        if payload.get("return_charge") is not None or payload.get("return_fee") is not None:
            return_fee = Decimal(str(payload.get("return_charge") or payload.get("return_fee") or 0))

        # On delivery some couriers (Steadfast) send only cod_amount, already lowered to what was collected
        if collected_amt is None and shipment and new_canonical in DELIVERED_STATUSES:
            collected_amt = cod_amount_payload

        if not shipment:
            if not cred:
                return {"status": "ignored", "reason": f"Courier {provider.value} is not connected for this workspace."}

            resolved_cid = consignment_id or invoice
            cod_amt = cod_amount_payload or collected_amt or Decimal("0.00")
            rec_name = payload.get("recipient_name") or payload.get("customer_name")
            rec_phone = payload.get("recipient_phone") or payload.get("customer_phone")
            rec_addr = payload.get("recipient_address") or payload.get("customer_address")
            rec_city = payload.get("recipient_city")

            order = await cls._find_or_create_order_for_shipment(
                db=db,
                tenant_id=target_tenant_id,
                provider=provider,
                invoice_number=invoice or None,
                recipient_name=rec_name,
                recipient_phone=rec_phone,
                recipient_address=rec_addr,
                recipient_city=rec_city,
                cod_amount=cod_amt,
                shipment_status=new_canonical,
            )
            shipment = CourierShipment(
                tenant_id=target_tenant_id,
                order_id=order.id,
                provider=provider,
                consignment_id=resolved_cid,
                tracking_code=str(payload.get("tracking_code") or resolved_cid),
                invoice_number=invoice or order.order_number,
                status=new_canonical,
                raw_status=raw_status or "created",
                recipient_name=rec_name or order.customer_name,
                recipient_phone=rec_phone or order.customer_phone,
                recipient_address=rec_addr or order.shipping_address,
                recipient_city=rec_city or order.shipping_city,
                cod_amount=cod_amt,
                delivery_fee=delivery_fee or Decimal("0.00"),
                cod_fee=cod_fee_for(cod_amt),
            )
            db.add(shipment)
            await db.flush()
            old_status_val = "new"
        else:
            old_status_val = shipment.status.value

        msg = (
            payload.get("message")
            or payload.get("tracking_message")
            or f"Status changed to {raw_status or new_canonical.value} via {provider.value.title()} webhook"
        )
        await cls._apply_status_transition(
            db=db,
            shipment=shipment,
            new_canonical=new_canonical,
            raw_status=raw_status or new_canonical.value,
            message=msg,
            location=payload.get("location") or payload.get("hub_name"),
            source="webhook",
            collected_amount=collected_amt,
            delivery_fee=delivery_fee,
            return_fee=return_fee,
        )

        return {
            "status": "success",
            "consignment_id": shipment.consignment_id,
            "old_status": old_status_val,
            "new_status": shipment.status.value,
        }

    # ==========================================
    # Fraud Check & Merchant Balance
    # ==========================================
    @classmethod
    async def fraud_check(
        cls, db: AsyncSession, tenant_id: str, phone: str
    ) -> FraudCheckResponse:
        clean_phone = CRMService.normalize_phone(phone)
        cred = await cls.get_optional_credential(db, tenant_id, CourierProvider.STEADFAST)
        connector = SteadfastConnector()
        ext = await connector.fraud_check(cred, clean_phone)

        # Also query workspace internal orders for this phone
        orders_res = await db.execute(
            select(Order.status).where(
                and_(
                    Order.tenant_id == tenant_id,
                    Order.customer_phone.ilike(f"%{clean_phone[-10:]}%"),
                )
            )
        )
        statuses = [r[0] for r in orders_res.all()]
        internal_total = len(statuses)
        internal_delivered = sum(1 for s in statuses if s == OrderStatus.DELIVERED.value)
        internal_returned = sum(1 for s in statuses if s in (OrderStatus.RETURNED.value, OrderStatus.CANCELLED.value))

        total_p = ext["total_parcels"]
        deliv_p = ext["total_delivered"]
        canc_p = ext["total_cancelled"]
        reports = ext["fraud_reports"]
        rate = ext["success_rate"]

        if ext.get("source") == "unavailable":
            # No live Steadfast data: judge only from this store's own orders, and say so.
            if internal_total == 0:
                risk = "unavailable"
                summary = "Steadfast connect করা নেই, তাই এই গ্রাহকের ডেলিভারি ইতিহাস দেখা যাচ্ছে না।"
            elif internal_returned >= 2 and internal_delivered == 0:
                risk = "high"
                summary = f"আপনার স্টোরে এই গ্রাহকের {internal_returned}টি অর্ডার ফেরত বা বাতিল হয়েছে, একটিও পৌঁছায়নি।"
            elif internal_returned > 0:
                risk = "medium"
                summary = f"আপনার স্টোরে {internal_total}টি অর্ডারের মধ্যে {internal_returned}টি ফেরত বা বাতিল হয়েছে।"
            else:
                risk = "low"
                summary = f"আপনার স্টোরে {internal_total}টি অর্ডার, {internal_delivered}টি পৌঁছেছে।"
        elif total_p == 0 and internal_total == 0:
            risk = "no_history"
            summary = "New customer — no prior Steadfast or store delivery history."
        elif reports > 0 or (total_p >= 3 and rate < 55.0) or (internal_returned >= 2 and internal_delivered == 0):
            risk = "high"
            summary = f"High return/cancellation risk! {rate}% Steadfast success ({deliv_p}/{total_p}), {reports} fraud report(s)."
        elif (total_p >= 2 and rate < 80.0) or internal_returned > 0:
            risk = "medium"
            summary = f"Moderate risk — {rate}% Steadfast delivery rate across {total_p} parcel(s)."
        else:
            risk = "low"
            summary = f"Reliable buyer — {rate}% delivery success ({deliv_p}/{total_p} parcels)."

        return FraudCheckResponse(
            phone=clean_phone,
            total_parcels=total_p,
            total_delivered=deliv_p,
            total_cancelled=canc_p,
            fraud_reports=reports,
            success_rate=rate,
            risk_level=risk,
            internal_total_orders=internal_total,
            internal_delivered_orders=internal_delivered,
            internal_returned_orders=internal_returned,
            source=ext["source"],
            summary=summary,
        )

    @classmethod
    async def get_steadfast_balance(cls, db: AsyncSession, tenant_id: str) -> Dict[str, Any]:
        cred = await cls.get_active_credential(db, tenant_id, CourierProvider.STEADFAST)
        return await SteadfastConnector().get_balance(cred)

    # ==========================================
    # KPIs & Analytics
    # ==========================================
    @classmethod
    async def get_courier_kpis(
        cls, db: AsyncSession, tenant_id: str
    ) -> CourierKPIStats:
        """Calculates executive courier delivery performance metrics via a single SQL aggregate."""
        cache_key = f"courier:kpis:{tenant_id}"
        cached = await get_cache(cache_key)
        if cached:
            try:
                return CourierKPIStats(**cached)
            except Exception:
                pass

        dialect = db.bind.dialect.name if db.bind is not None else "postgresql"
        if dialect == "postgresql":
            hours_expr = func.avg(
                case(
                    (
                        and_(
                            CourierShipment.delivery_date.is_not(None),
                            CourierShipment.delivery_date >= CourierShipment.created_at,
                        ),
                        func.extract("epoch", CourierShipment.delivery_date - CourierShipment.created_at) / 3600.0,
                    ),
                    else_=None,
                )
            )
        else:
            hours_expr = func.avg(
                case(
                    (
                        and_(
                            CourierShipment.delivery_date.is_not(None),
                            CourierShipment.delivery_date >= CourierShipment.created_at,
                        ),
                        (func.julianday(CourierShipment.delivery_date) - func.julianday(CourierShipment.created_at)) * 24.0,
                    ),
                    else_=None,
                )
            )

        # Same rule as the P&L: a parcel is charged once it was delivered or came back
        cfg = await money.load_money_settings(db, tenant_id)
        charged = money.shipment_is_charged_expr()
        delivery_fee, _, _ = money.shipment_cost_parts(cfg)

        agg_stmt = select(
            func.count(CourierShipment.id).label("total"),
            func.coalesce(
                func.sum(
                    case(
                        (CourierShipment.status.in_([ShipmentStatus.BOOKED, ShipmentStatus.PENDING]), 1),
                        else_=0,
                    )
                ),
                0,
            ).label("booked"),
            func.coalesce(
                func.sum(case((CourierShipment.status == ShipmentStatus.IN_TRANSIT, 1), else_=0)),
                0,
            ).label("transit"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            CourierShipment.status.in_(
                                [ShipmentStatus.DELIVERED, ShipmentStatus.PARTIALLY_DELIVERED]
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("delivered"),
            func.coalesce(
                func.sum(case((CourierShipment.status == ShipmentStatus.RETURNED, 1), else_=0)),
                0,
            ).label("returned"),
            func.coalesce(
                func.sum(case((CourierShipment.status == ShipmentStatus.CANCELLED, 1), else_=0)),
                0,
            ).label("cancelled"),
            func.coalesce(func.sum(CourierShipment.cod_amount), Decimal("0.00")).label("total_cod"),
            func.coalesce(func.sum(CourierShipment.collected_amount), Decimal("0.00")).label("total_collected"),
            func.sum(case((charged, delivery_fee), else_=money.ZERO)).label("delivery_fees"),
            func.sum(case((charged, money.shipment_cost_expr(cfg)), else_=money.ZERO)).label("charges"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            and_(
                                CourierShipment.is_settled == False,
                                CourierShipment.collected_amount > Decimal("0.00"),
                            ),
                            CourierShipment.collected_amount,
                        ),
                        else_=Decimal("0.00"),
                    )
                ),
                Decimal("0.00"),
            ).label("unsettled"),
            hours_expr.label("avg_hours"),
        ).join(Order, CourierShipment.order_id == Order.id).where(CourierShipment.tenant_id == tenant_id)

        row = (await db.execute(agg_stmt)).one()

        total = int(row.total or 0)
        booked = int(row.booked or 0)
        transit = int(row.transit or 0)
        delivered = int(row.delivered or 0)
        returned = int(row.returned or 0)
        cancelled = int(row.cancelled or 0)

        finished = delivered + returned  # Parcels still on the way have no outcome yet
        delivery_rate = round((delivered / finished * 100), 2) if finished > 0 else 0.0
        return_rate = round((returned / finished * 100), 2) if finished > 0 else 0.0

        total_cod = Decimal(str(row.total_cod or "0.00"))
        total_collected = Decimal(str(row.total_collected or "0.00"))
        delivery_fees = Decimal(str(row.delivery_fees or 0)).quantize(money.CENT)
        total_charges = Decimal(str(row.charges or 0)).quantize(money.CENT)
        unsettled = Decimal(str(row.unsettled or "0.00"))
        avg_hours = round(float(row.avg_hours), 1) if row.avg_hours is not None else None

        kpis = CourierKPIStats(
            total_shipments=total,
            booked_count=booked,
            in_transit_count=transit,
            delivered_count=delivered,
            returned_count=returned,
            cancelled_count=cancelled,
            delivery_success_rate=delivery_rate,
            return_rate=return_rate,
            total_cod_amount=total_cod,
            total_collected_amount=total_collected,
            total_delivery_fees=delivery_fees,
            total_courier_charges=total_charges,
            unsettled_balance=unsettled,
            avg_delivery_hours=avg_hours,
        )
        await set_cache(cache_key, kpis.model_dump(mode="json"), ttl_seconds=180)
        return kpis

    @classmethod
    async def get_delivery_performance(
        cls, db: AsyncSession, tenant_id: str, days: int = 30, provider: Optional[str] = None
    ) -> DeliveryPerformanceAnalyticsResponse:
        cutoff = datetime.utcnow() - timedelta(days=days)
        stmt = select(CourierShipment).where(
            and_(
                CourierShipment.tenant_id == tenant_id,
                CourierShipment.created_at >= cutoff,
            )
        )
        if provider and provider != "all":
            stmt = stmt.where(CourierShipment.provider == provider)

        shipments = (await db.execute(stmt)).scalars().all()

        # Group by provider
        by_provider: Dict[CourierProvider, List[CourierShipment]] = {}
        for s in shipments:
            by_provider.setdefault(s.provider, []).append(s)

        provider_items: List[ProviderPerformanceItem] = []
        for prov, plist in by_provider.items():
            tot = len(plist)
            bkd = sum(1 for x in plist if x.status in (ShipmentStatus.BOOKED, ShipmentStatus.PENDING))
            trns = sum(1 for x in plist if x.status == ShipmentStatus.IN_TRANSIT)
            delv = sum(1 for x in plist if x.status in (ShipmentStatus.DELIVERED, ShipmentStatus.PARTIALLY_DELIVERED))
            ret = sum(1 for x in plist if x.status == ShipmentStatus.RETURNED)
            canc = sum(1 for x in plist if x.status == ShipmentStatus.CANCELLED)
            completed = delv + ret
            d_rate = round((delv / completed * 100), 1) if completed > 0 else (100.0 if delv > 0 else 0.0)
            r_rate = round((ret / completed * 100), 1) if completed > 0 else 0.0
            tot_fee = sum((x.delivery_fee for x in plist), Decimal("0.00"))
            hrs = [
                (x.delivery_date - x.created_at).total_seconds() / 3600.0
                for x in plist
                if x.delivery_date and x.created_at and x.delivery_date >= x.created_at
            ]
            provider_items.append(
                ProviderPerformanceItem(
                    provider=prov,
                    total_shipments=tot,
                    booked_count=bkd,
                    in_transit_count=trns,
                    delivered_count=delv,
                    returned_count=ret,
                    cancelled_count=canc,
                    delivery_rate=d_rate,
                    return_rate=r_rate,
                    total_cod=sum((x.cod_amount for x in plist), Decimal("0.00")),
                    total_collected=sum((x.collected_amount for x in plist), Decimal("0.00")),
                    total_fees=tot_fee,
                    avg_delivery_fee=(tot_fee / Decimal(str(tot))).quantize(Decimal("0.01")) if tot > 0 else Decimal("0.00"),
                    avg_delivery_hours=round(sum(hrs) / len(hrs), 1) if hrs else None,
                )
            )

        # Daily trend
        daily_map: Dict[str, Dict[str, Any]] = {}
        for s in shipments:
            day_str = s.created_at.strftime("%Y-%m-%d")
            bucket = daily_map.setdefault(
                day_str, {"booked": 0, "delivered": 0, "returned": 0, "cod_collected": Decimal("0.00")}
            )
            bucket["booked"] += 1
            if s.status in (ShipmentStatus.DELIVERED, ShipmentStatus.PARTIALLY_DELIVERED):
                bucket["delivered"] += 1
                bucket["cod_collected"] += s.collected_amount
            elif s.status == ShipmentStatus.RETURNED:
                bucket["returned"] += 1

        trend = [
            DailyCourierTrendPoint(date=d, **vals)
            for d, vals in sorted(daily_map.items())
        ]

        total_del = sum(p.delivered_count for p in provider_items)
        total_ret = sum(p.returned_count for p in provider_items)
        comp = total_del + total_ret
        all_hrs = [
            (s.delivery_date - s.created_at).total_seconds() / 3600.0
            for s in shipments
            if s.delivery_date and s.created_at and s.delivery_date >= s.created_at
        ]

        return DeliveryPerformanceAnalyticsResponse(
            days=days,
            overall_delivery_rate=round((total_del / comp * 100), 1) if comp > 0 else 0.0,
            overall_return_rate=round((total_ret / comp * 100), 1) if comp > 0 else 0.0,
            avg_delivery_hours=round(sum(all_hrs) / len(all_hrs), 1) if all_hrs else None,
            providers=provider_items,
            daily_trend=trend,
        )

    @classmethod
    async def get_cost_analysis(
        cls, db: AsyncSession, tenant_id: str, days: int = 30
    ) -> CostAnalysisResponse:
        """What each courier charged for finished parcels, by the same rule as the P&L."""
        cutoff = datetime.utcnow() - timedelta(days=days)
        cfg = await money.load_money_settings(db, tenant_id)
        delivery, cod, returned = money.shipment_cost_parts(cfg)
        rows = (
            await db.execute(
                select(
                    CourierShipment.provider,
                    func.count(CourierShipment.id).label("parcels"),
                    func.sum(delivery).label("delivery"),
                    func.sum(cod).label("cod"),
                    func.sum(returned).label("returned"),
                    func.sum(CourierShipment.collected_amount).label("collected"),
                )
                .join(Order, CourierShipment.order_id == Order.id)
                .where(
                    and_(
                        CourierShipment.tenant_id == tenant_id,
                        CourierShipment.created_at >= cutoff,
                        money.shipment_is_charged_expr(),
                    )
                )
                .group_by(CourierShipment.provider)
            )
        ).all()

        breakdown: List[ProviderCostBreakdown] = []
        tot_del = Decimal("0.00")
        tot_cod = Decimal("0.00")
        tot_ret = Decimal("0.00")

        for row in rows:
            d_fee, c_fee, r_fee, collected = (
                Decimal(str(v or 0)).quantize(money.CENT) for v in (row.delivery, row.cod, row.returned, row.collected)
            )
            total_c = d_fee + c_fee + r_fee
            cnt = row.parcels
            tot_del += d_fee
            tot_cod += c_fee
            tot_ret += r_fee
            breakdown.append(
                ProviderCostBreakdown(
                    provider=row.provider,
                    shipment_count=cnt,
                    delivery_fees=d_fee,
                    cod_fees=c_fee,
                    return_fees=r_fee,
                    total_cost=total_c,
                    avg_cost_per_shipment=(total_c / Decimal(str(cnt))).quantize(Decimal("0.01")) if cnt > 0 else Decimal("0.00"),
                    cost_to_collected_ratio=round(float(total_c / collected * 100), 2) if collected > Decimal("0.00") else 0.0,
                )
            )

        return CostAnalysisResponse(
            days=days,
            total_delivery_fees=tot_del,
            total_cod_fees=tot_cod,
            total_return_fees=tot_ret,
            total_courier_cost=tot_del + tot_cod + tot_ret,
            by_provider=breakdown,
        )

    @classmethod
    async def get_city_performance(
        cls, db: AsyncSession, tenant_id: str, days: int = 30
    ) -> List[CityPerformanceItem]:
        cutoff = datetime.utcnow() - timedelta(days=days)
        shipments = (
            await db.execute(
                select(CourierShipment).where(
                    and_(
                        CourierShipment.tenant_id == tenant_id,
                        CourierShipment.created_at >= cutoff,
                    )
                )
            )
        ).scalars().all()

        by_city: Dict[str, List[CourierShipment]] = {}
        for s in shipments:
            city = (s.recipient_city or "Unspecified").strip() or "Unspecified"
            by_city.setdefault(city, []).append(s)

        out: List[CityPerformanceItem] = []
        for city, plist in sorted(by_city.items(), key=lambda kv: len(kv[1]), reverse=True):
            tot = len(plist)
            delv = sum(1 for x in plist if x.status in (ShipmentStatus.DELIVERED, ShipmentStatus.PARTIALLY_DELIVERED))
            ret = sum(1 for x in plist if x.status == ShipmentStatus.RETURNED)
            comp = delv + ret
            tot_fee = sum((x.delivery_fee for x in plist), Decimal("0.00"))
            out.append(
                CityPerformanceItem(
                    city=city,
                    total_shipments=tot,
                    delivered_count=delv,
                    returned_count=ret,
                    delivery_rate=round((delv / comp * 100), 1) if comp > 0 else 0.0,
                    return_rate=round((ret / comp * 100), 1) if comp > 0 else 0.0,
                    avg_delivery_fee=(tot_fee / Decimal(str(tot))).quantize(Decimal("0.01")) if tot > 0 else Decimal("0.00"),
                )
            )
        return out

    @classmethod
    async def get_stale_shipments(
        cls, db: AsyncSession, tenant_id: str, hours: int = 48
    ) -> List[CourierShipment]:
        cutoff = datetime.utcnow() - timedelta(hours=hours)
        stmt = (
            select(CourierShipment)
            .where(
                and_(
                    CourierShipment.tenant_id == tenant_id,
                    CourierShipment.status.in_([ShipmentStatus.BOOKED, ShipmentStatus.PENDING, ShipmentStatus.IN_TRANSIT]),
                    CourierShipment.updated_at <= cutoff,
                )
            )
            .options(selectinload(CourierShipment.tracking_events))
            .order_by(CourierShipment.updated_at.asc())
        )
        return (await db.execute(stmt)).scalars().all()

    # ==========================================
    # COD Settlement Management
    # ==========================================
    @classmethod
    async def list_settlements(
        cls, db: AsyncSession, tenant_id: str, provider: Optional[str] = None
    ) -> List[CourierSettlement]:
        stmt = (
            select(CourierSettlement)
            .where(CourierSettlement.tenant_id == tenant_id)
            .order_by(CourierSettlement.payout_date.desc())
        )
        if provider and provider != "all":
            stmt = stmt.where(CourierSettlement.provider == provider)
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def get_unsettled_shipments(
        cls, db: AsyncSession, tenant_id: str, provider: Optional[str] = None
    ) -> List[CourierShipment]:
        stmt = (
            select(CourierShipment)
            .where(
                and_(
                    CourierShipment.tenant_id == tenant_id,
                    CourierShipment.is_settled == False,
                    CourierShipment.status.in_([ShipmentStatus.DELIVERED, ShipmentStatus.PARTIALLY_DELIVERED]),
                )
            )
            .options(selectinload(CourierShipment.tracking_events))
            .order_by(CourierShipment.delivery_date.desc())
        )
        if provider and provider != "all":
            stmt = stmt.where(CourierShipment.provider == provider)
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def create_settlement(
        cls, db: AsyncSession, tenant_id: str, req: CourierSettlementCreate
    ) -> CourierSettlement:
        res = await db.execute(
            select(CourierShipment).where(
                and_(
                    CourierShipment.tenant_id == tenant_id,
                    CourierShipment.id.in_(req.shipment_ids),
                    CourierShipment.is_settled == False,
                )
            )
        )
        shipments = res.scalars().all()
        if not shipments:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No eligible unsettled shipments found for the provided IDs.",
            )

        total_collected = sum((s.collected_amount for s in shipments), Decimal("0.00"))
        total_del_fees = sum((s.delivery_fee for s in shipments), Decimal("0.00"))
        total_cod_fees = sum((s.cod_fee for s in shipments), Decimal("0.00"))
        net_payout = total_collected - total_del_fees - total_cod_fees

        payout_dt = req.payout_date or datetime.utcnow()
        settlement = CourierSettlement(
            tenant_id=tenant_id,
            provider=req.provider,
            settlement_number=req.settlement_number.strip(),
            total_collected_amount=total_collected,
            total_delivery_fees=total_del_fees,
            total_cod_fees=total_cod_fees,
            net_payout_amount=net_payout,
            shipment_count=len(shipments),
            payout_date=payout_dt,
            status=req.status.upper(),
            reference_number=req.reference_number,
            bank_account=req.bank_account,
            notes=req.notes,
        )
        db.add(settlement)
        await db.flush()

        for s in shipments:
            s.is_settled = True
            s.settled_at = payout_dt
            s.settlement_id = settlement.id

        await db.commit()
        await db.refresh(settlement)
        return settlement

    @classmethod
    async def get_settlement_detail(
        cls, db: AsyncSession, tenant_id: str, settlement_id: str
    ) -> CourierSettlement:
        res = await db.execute(
            select(CourierSettlement)
            .where(
                and_(
                    CourierSettlement.id == settlement_id,
                    CourierSettlement.tenant_id == tenant_id,
                )
            )
            .options(
                selectinload(CourierSettlement.shipments).selectinload(CourierShipment.tracking_events)
            )
        )
        s = res.scalar_one_or_none()
        if not s:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Settlement record not found.")
        return s

    @classmethod
    async def update_settlement(
        cls, db: AsyncSession, tenant_id: str, settlement_id: str, req: CourierSettlementUpdate
    ) -> CourierSettlement:
        res = await db.execute(
            select(CourierSettlement).where(
                and_(
                    CourierSettlement.id == settlement_id,
                    CourierSettlement.tenant_id == tenant_id,
                )
            )
        )
        s = res.scalar_one_or_none()
        if not s:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Settlement record not found.")
        if req.status is not None:
            s.status = req.status.upper()
        if req.reference_number is not None:
            s.reference_number = req.reference_number
        if req.bank_account is not None:
            s.bank_account = req.bank_account
        if req.notes is not None:
            s.notes = req.notes
        await db.commit()
        await db.refresh(s)
        return s
