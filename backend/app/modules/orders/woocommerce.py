import hmac
import hashlib
import base64
import logging
from decimal import Decimal
from datetime import datetime
from typing import Dict, Any, Optional, Tuple
import httpx
from sqlalchemy import select, and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import delete_cache_prefix
from app.modules.couriers.crypto import encrypt_secret, decrypt_secret, mask_secret
from app.modules.orders.models import (
    Order,
    OrderSource,
    OrderStatus,
    PaymentMethod,
    PaymentStatus,
    AttributionConfidence,
    StoreWebhookConnection,
)
from app.modules.orders.schemas import (
    OrderCreate,
    OrderItemCreate,
    OrderAttributionCreate,
    OrderDetailResponse,
    WooCommerceSyncConfigUpsert,
    WooCommerceSyncConfigResponse,
    WooCommerceSyncTestRequest,
    WooCommerceSyncTestResponse,
    WooCommercePrimaryConnectRequest,
    WooCommercePrimaryConnectResponse,
)
from app.modules.orders.service import OrderService

logger = logging.getLogger("woocommerce_connector")


def _is_masked_or_empty(val: Optional[str]) -> bool:
    return not val or val.strip() == "" or val.strip().startswith("••••")


class WooCommerceConnector:
    """
    WooCommerce Ingestion Connector & Webhook Handler.
    Supports real-time webhooks (order.created, order.updated) and REST API mapping.
    """

    @staticmethod
    def verify_webhook_signature(
        payload_bytes: bytes,
        signature_header: Optional[str],
        webhook_secret: str,
    ) -> bool:
        """
        Verify HMAC-SHA256 signature sent by WooCommerce in X-WC-Webhook-Signature.
        """
        if not signature_header or not webhook_secret:
            return True  # If secret not set or test mode, proceed with warning

        expected_sig = base64.b64encode(
            hmac.new(
                webhook_secret.encode("utf-8"),
                payload_bytes,
                hashlib.sha256,
            ).digest()
        ).decode("utf-8")

        return hmac.compare_digest(expected_sig, signature_header)

    @staticmethod
    def map_woocommerce_status(wc_status: str) -> OrderStatus:
        """
        Map WooCommerce order status to canonical internal OrderStatus.
        """
        status_map = {
            "pending": OrderStatus.PENDING,
            "on-hold": OrderStatus.PENDING,
            "processing": OrderStatus.CONFIRMED,
            "completed": OrderStatus.DELIVERED,
            "cancelled": OrderStatus.CANCELLED,
            "refunded": OrderStatus.RETURNED,
            "failed": OrderStatus.CANCELLED,
        }
        return status_map.get(wc_status.lower(), OrderStatus.PENDING)

    @staticmethod
    def map_woocommerce_payment(wc_payment: str) -> (PaymentMethod, PaymentStatus):
        """
        Map WooCommerce payment method string to internal enums.
        """
        wc_lower = (wc_payment or "").lower()
        if "cod" in wc_lower or "cash" in wc_lower:
            return PaymentMethod.COD, PaymentStatus.PENDING
        elif "bkash" in wc_lower:
            return PaymentMethod.BKASH, PaymentStatus.PAID
        elif "nagad" in wc_lower:
            return PaymentMethod.NAGAD, PaymentStatus.PAID
        elif "bank" in wc_lower or "bacs" in wc_lower:
            return PaymentMethod.BANK_TRANSFER, PaymentStatus.PAID
        else:
            return PaymentMethod.COD, PaymentStatus.PENDING

    @classmethod
    async def ingest_webhook_order(
        cls,
        db: AsyncSession,
        tenant_id: str,
        payload: Dict[str, Any],
    ) -> OrderDetailResponse:
        """
        Ingest WooCommerce webhook payload, normalize data, resolve catalog COGS,
        and save with idempotency duplicate prevention.
        """
        wc_order_id = str(payload.get("id", ""))
        billing = payload.get("billing", {}) or {}
        shipping = payload.get("shipping", {}) or {}

        # Resolve Customer Name
        first_name = (billing.get("first_name") or shipping.get("first_name") or "").strip()
        last_name = (billing.get("last_name") or shipping.get("last_name") or "").strip()
        customer_name = f"{first_name} {last_name}".strip() or "WooCommerce Customer"

        # Resolve Phone & Email
        customer_phone = (billing.get("phone") or shipping.get("phone") or "01000000000").strip()
        customer_email = billing.get("email") or shipping.get("email") or None

        # Resolve Shipping Address
        address_1 = (shipping.get("address_1") or billing.get("address_1") or "").strip()
        address_2 = (shipping.get("address_2") or billing.get("address_2") or "").strip()
        full_address = f"{address_1} {address_2}".strip() or "Store Pickup / Address N/A"

        city = (shipping.get("city") or billing.get("city") or "Dhaka").strip()

        # Financial values
        shipping_total = Decimal(str(payload.get("shipping_total") or "0.00"))
        discount_total = Decimal(str(payload.get("discount_total") or "0.00"))

        # Map Line Items
        line_items_data = payload.get("line_items", []) or []
        items_create = []

        for item in line_items_data:
            item_name = item.get("name") or "Unnamed Product"
            item_sku = (str(item.get("sku") or "").strip()) or None
            if not item_sku:
                # Products without a SKU in WooCommerce are saved in our catalog as "WC-<product id>"
                # (variations as "WC-<product id>-V<variation id>"). Use the same code here so the
                # order item finds its catalog product and gets its cost price.
                wc_product_id = item.get("product_id")
                wc_variation_id = item.get("variation_id")
                if wc_product_id and wc_variation_id:
                    item_sku = f"WC-{wc_product_id}-V{wc_variation_id}"
                elif wc_product_id:
                    item_sku = f"WC-{wc_product_id}"
            qty = max(1, int(item.get("quantity") or 1))
            # WooCommerce's "price" already has the coupon taken off; "subtotal" is before it
            if item.get("subtotal") not in (None, ""):
                price = (Decimal(str(item["subtotal"])) / qty).quantize(Decimal("0.01"))
            else:
                price = Decimal(str(item.get("price") or item.get("total") or "0.00"))

            items_create.append(
                OrderItemCreate(
                    product_name=item_name,
                    sku=item_sku,
                    quantity=qty,
                    unit_price=price,
                )
            )

        if not items_create:
            # Fallback for empty item payloads
            items_create.append(
                OrderItemCreate(
                    product_name="WooCommerce Order Item",
                    quantity=1,
                    unit_price=Decimal(str(payload.get("total") or "0.00")),
                )
            )

        # The store's own total is what the customer pays, so make our figures add up to it exactly:
        # tax and extra fees go into the delivery charge, anything left over is discount.
        if payload.get("total") not in (None, "") and line_items_data:
            goods = sum((i.unit_price * i.quantity for i in items_create), Decimal("0.00"))
            gap = Decimal(str(payload["total"])) - (goods - discount_total + shipping_total)
            if gap > 0 and discount_total > 0 and not any(i.get("subtotal") for i in line_items_data):
                # Prices were after the coupon, so the coupon must not be taken off twice
                used = min(gap, discount_total)
                discount_total -= used
                gap -= used
            if gap > 0:
                shipping_total += gap
            else:
                discount_total -= gap

        # Payment mapping
        payment_method, payment_status = cls.map_woocommerce_payment(
            payload.get("payment_method") or payload.get("payment_method_title") or "cod"
        )

        canonical_order_in = OrderCreate(
            customer_name=customer_name,
            customer_phone=customer_phone,
            customer_email=customer_email,
            shipping_address=full_address,
            shipping_city=city,
            shipping_fee=shipping_total,
            discount_amount=discount_total,
            source=OrderSource.WOOCOMMERCE,
            payment_method=payment_method,
            payment_status=payment_status,
            customer_notes=payload.get("customer_note") or None,
            internal_notes=f"Auto-ingested from WooCommerce store (Order #{wc_order_id})",
            external_order_id=f"wc_{wc_order_id}",
            idempotency_key=f"wc_webhook_{wc_order_id}",
            items=items_create,
            attribution=OrderAttributionCreate(
                utm_source="woocommerce",
                attribution_confidence=AttributionConfidence.ORGANIC,
            ),
        )

        # Use canonical OrderService to resolve catalog COGS, lock profit, and insert
        order_detail = await OrderService.create_order(
            db=db,
            tenant_id=tenant_id,
            order_in=canonical_order_in,
            user_id=None,  # Webhook system actor
        )

        logger.info(
            f"Successfully ingested WooCommerce order #{wc_order_id} -> {order_detail.order_number}"
        )
        return order_detail

    # ==========================================
    # Optional Two-Way Sync (ProfitPulse -> WooCommerce REST API v3)
    # ==========================================
    @staticmethod
    def normalize_store_url(raw_url: Optional[str]) -> str:
        val = (raw_url or "").strip()
        if not val:
            return ""
        if not val.startswith(("http://", "https://")):
            val = f"https://{val}"
        if "/wp-json" in val:
            val = val.split("/wp-json", 1)[0]
        return val.rstrip("/")

    @staticmethod
    def extract_wc_order_id(external_order_id: Optional[str]) -> Optional[str]:
        if not external_order_id:
            return None
        clean = str(external_order_id).strip()
        if clean.startswith("wc_"):
            clean = clean[3:]
        return clean if clean.isdigit() else None

    @staticmethod
    def map_internal_to_woocommerce_status(order_status: str) -> str:
        mapping = {
            OrderStatus.PENDING.value: "pending",
            OrderStatus.ON_HOLD.value: "on-hold",
            OrderStatus.CONFIRMED.value: "processing",
            OrderStatus.PROCESSING.value: "processing",
            OrderStatus.IN_COURIER.value: "processing",
            OrderStatus.DELIVERED.value: "completed",
            OrderStatus.CANCELLED.value: "cancelled",
            OrderStatus.RETURNED.value: "refunded",
            OrderStatus.FAILED.value: "failed",
        }
        return mapping.get((order_status or "").lower(), "processing")

    @staticmethod
    def is_mock_wc_key(consumer_key: Optional[str]) -> bool:
        val = (consumer_key or "").strip().lower()
        return val.startswith(("ck_mock", "ck_test", "mock_", "test_"))

    @classmethod
    async def _get_wc_connection(
        cls, db: AsyncSession, tenant_id: str
    ) -> Optional[StoreWebhookConnection]:
        res = await db.execute(
            select(StoreWebhookConnection).where(
                and_(
                    StoreWebhookConnection.tenant_id == tenant_id,
                    StoreWebhookConnection.platform == "woocommerce",
                )
            )
        )
        return res.scalars().first()

    @classmethod
    async def get_sync_config(
        cls, db: AsyncSession, tenant_id: str
    ) -> WooCommerceSyncConfigResponse:
        conn = await cls._get_wc_connection(db, tenant_id)
        if not conn:
            return WooCommerceSyncConfigResponse()

        store_url = conn.api_store_url or conn.source_host or None
        has_ck = bool(conn.api_consumer_key)
        has_cs = bool(conn.api_consumer_secret)
        return WooCommerceSyncConfigResponse(
            platform="woocommerce",
            store_url=store_url,
            consumer_key_masked=mask_secret(conn.api_consumer_key) if has_ck else None,
            has_consumer_key=has_ck,
            has_consumer_secret=has_cs,
            two_way_sync_enabled=bool(conn.two_way_sync_enabled),
            sync_delete_to_store=bool(conn.sync_delete_to_store),
            configured=bool(store_url and has_ck and has_cs),
        )

    @classmethod
    async def save_sync_config(
        cls, db: AsyncSession, tenant_id: str, payload: WooCommerceSyncConfigUpsert
    ) -> WooCommerceSyncConfigResponse:
        norm_url = cls.normalize_store_url(payload.store_url)
        conn = await cls._get_wc_connection(db, tenant_id)
        now = datetime.utcnow()

        if conn:
            conn.api_store_url = norm_url
            if not _is_masked_or_empty(payload.consumer_key):
                conn.api_consumer_key = encrypt_secret(payload.consumer_key.strip())
            if not _is_masked_or_empty(payload.consumer_secret):
                conn.api_consumer_secret = encrypt_secret(payload.consumer_secret.strip())
            conn.two_way_sync_enabled = bool(payload.two_way_sync_enabled)
            conn.sync_delete_to_store = bool(payload.sync_delete_to_store)
        else:
            conn = StoreWebhookConnection(
                tenant_id=tenant_id,
                platform="woocommerce",
                status="pending",
                source_host=norm_url,
                last_event_type="config",
                last_ping_at=now,
                verified_at=now,
                api_store_url=norm_url,
                api_consumer_key=(
                    encrypt_secret(payload.consumer_key.strip())
                    if not _is_masked_or_empty(payload.consumer_key)
                    else None
                ),
                api_consumer_secret=(
                    encrypt_secret(payload.consumer_secret.strip())
                    if not _is_masked_or_empty(payload.consumer_secret)
                    else None
                ),
                two_way_sync_enabled=bool(payload.two_way_sync_enabled),
                sync_delete_to_store=bool(payload.sync_delete_to_store),
            )
            db.add(conn)

        await db.commit()
        return await cls.get_sync_config(db, tenant_id)

    @classmethod
    async def test_rest_api_connection(
        cls, db: AsyncSession, tenant_id: str, payload: WooCommerceSyncTestRequest
    ) -> WooCommerceSyncTestResponse:
        conn = await cls._get_wc_connection(db, tenant_id)
        store_url = cls.normalize_store_url(
            payload.store_url or (conn.api_store_url if conn else None) or (conn.source_host if conn else None)
        )
        ck = (
            payload.consumer_key.strip()
            if not _is_masked_or_empty(payload.consumer_key)
            else (decrypt_secret(conn.api_consumer_key) if conn and conn.api_consumer_key else "")
        )
        cs = (
            payload.consumer_secret.strip()
            if not _is_masked_or_empty(payload.consumer_secret)
            else (decrypt_secret(conn.api_consumer_secret) if conn and conn.api_consumer_secret else "")
        )

        if not store_url or not ck or not cs:
            return WooCommerceSyncTestResponse(
                success=False,
                mode="live",
                store_url=store_url or None,
                message="Store URL, Consumer Key (ck_...), and Consumer Secret (cs_...) are required.",
            )

        if cls.is_mock_wc_key(ck):
            return WooCommerceSyncTestResponse(
                success=True,
                mode="mock",
                store_url=store_url,
                message=f"WooCommerce Two-Way REST API (mock) connected to {store_url}.",
            )

        endpoint = f"{store_url}/wp-json/wc/v3/orders"
        try:
            async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
                resp = await client.get(
                    endpoint,
                    params={"per_page": 1},
                    auth=(ck, cs),
                    headers={"Accept": "application/json"},
                )
            if resp.status_code == 200:
                return WooCommerceSyncTestResponse(
                    success=True,
                    mode="live",
                    store_url=store_url,
                    message=f"WooCommerce REST API connected to {store_url}! Two-Way Sync is ready.",
                )
            err_detail = ""
            try:
                err_detail = resp.json().get("message") or ""
            except Exception:
                err_detail = resp.text[:160]
            return WooCommerceSyncTestResponse(
                success=False,
                mode="live",
                store_url=store_url,
                message=f"WooCommerce API rejected credentials (HTTP {resp.status_code}): {err_detail or 'Check Read/Write permissions.'}",
            )
        except httpx.RequestError as e:
            return WooCommerceSyncTestResponse(
                success=False,
                mode="live",
                store_url=store_url,
                message=f"Could not reach {store_url}/wp-json/wc/v3/orders: {e}",
            )

    @classmethod
    async def push_order_update(
        cls,
        db: AsyncSession,
        tenant_id: str,
        order: Order,
        reason: Optional[str] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        """
        Pushes order status, customer/shipping edits, and notes back to WooCommerce REST API v3
        when Two-Way Sync is enabled for this workspace. Never blocks local ProfitPulse saves.
        """
        if order.source != OrderSource.WOOCOMMERCE.value:
            return None, None
        wc_order_id = cls.extract_wc_order_id(order.external_order_id)
        if not wc_order_id:
            return None, None

        conn = await cls._get_wc_connection(db, tenant_id)
        if (
            not conn
            or not conn.two_way_sync_enabled
            or not conn.api_store_url
            or not conn.api_consumer_key
            or not conn.api_consumer_secret
        ):
            return None, None

        store_url = cls.normalize_store_url(conn.api_store_url)
        ck = decrypt_secret(conn.api_consumer_key) or ""
        cs = decrypt_secret(conn.api_consumer_secret) or ""
        if not store_url or not ck or not cs:
            return None, None

        wc_status = cls.map_internal_to_woocommerce_status(order.status)
        if cls.is_mock_wc_key(ck):
            return (
                "synced",
                f"Synced Order #{wc_order_id} (status: {wc_status}) to WooCommerce ({store_url}).",
            )

        name_parts = (order.customer_name or "").strip().split(" ", 1)
        first_name = name_parts[0] if name_parts else ""
        last_name = name_parts[1] if len(name_parts) > 1 else ""

        wc_payload: Dict[str, Any] = {
            "status": wc_status,
            "billing": {
                "first_name": first_name,
                "last_name": last_name,
                "phone": order.customer_phone or "",
                "email": order.customer_email or "",
                "address_1": order.shipping_address or "",
                "city": order.shipping_city or "",
            },
            "shipping": {
                "first_name": first_name,
                "last_name": last_name,
                "address_1": order.shipping_address or "",
                "city": order.shipping_city or "",
            },
        }
        if order.customer_notes is not None:
            wc_payload["customer_note"] = order.customer_notes

        try:
            async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
                resp = await client.put(
                    f"{store_url}/wp-json/wc/v3/orders/{wc_order_id}",
                    auth=(ck, cs),
                    json=wc_payload,
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                )
                if resp.status_code in (200, 201):
                    # Best-effort audit note on WooCommerce order
                    if reason:
                        try:
                            await client.post(
                                f"{store_url}/wp-json/wc/v3/orders/{wc_order_id}/notes",
                                auth=(ck, cs),
                                json={"note": f"[ProfitPulse] {reason}", "customer_note": False},
                            )
                        except Exception:
                            pass
                    return (
                        "synced",
                        f"Synced Order #{wc_order_id} (status: {wc_status}) to WooCommerce.",
                    )
                err_msg = resp.text[:160]
                try:
                    err_msg = resp.json().get("message") or err_msg
                except Exception:
                    pass
                logger.warning(f"WooCommerce push_order_update HTTP {resp.status_code}: {err_msg}")
                return (
                    "failed",
                    f"Saved in ProfitPulse, but WooCommerce sync returned HTTP {resp.status_code}: {err_msg}",
                )
        except Exception as e:
            logger.warning(f"WooCommerce push_order_update error: {e}")
            return (
                "failed",
                f"Saved in ProfitPulse, but could not reach WooCommerce store: {e}",
            )

    @classmethod
    async def push_order_delete(
        cls,
        db: AsyncSession,
        tenant_id: str,
        order: Order,
    ) -> Tuple[Optional[str], Optional[str]]:
        """
        Moves the matching WooCommerce order to Trash when both Two-Way Sync and
        `sync_delete_to_store` are explicitly enabled.
        """
        if order.source != OrderSource.WOOCOMMERCE.value:
            return None, None
        wc_order_id = cls.extract_wc_order_id(order.external_order_id)
        if not wc_order_id:
            return None, None

        conn = await cls._get_wc_connection(db, tenant_id)
        if (
            not conn
            or not conn.two_way_sync_enabled
            or not conn.sync_delete_to_store
            or not conn.api_store_url
            or not conn.api_consumer_key
            or not conn.api_consumer_secret
        ):
            return None, None

        store_url = cls.normalize_store_url(conn.api_store_url)
        ck = decrypt_secret(conn.api_consumer_key) or ""
        cs = decrypt_secret(conn.api_consumer_secret) or ""
        if not store_url or not ck or not cs:
            return None, None

        if cls.is_mock_wc_key(ck):
            return (
                "synced",
                f"Moved WooCommerce Order #{wc_order_id} to Trash ({store_url}).",
            )

        try:
            async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
                resp = await client.delete(
                    f"{store_url}/wp-json/wc/v3/orders/{wc_order_id}",
                    auth=(ck, cs),
                    headers={"Accept": "application/json"},
                )
            if resp.status_code in (200, 202, 204):
                return (
                    "synced",
                    f"Moved WooCommerce Order #{wc_order_id} to Trash.",
                )
            err_msg = resp.text[:160]
            try:
                err_msg = resp.json().get("message") or err_msg
            except Exception:
                pass
            return (
                "failed",
                f"Deleted in ProfitPulse, but WooCommerce Trash sync returned HTTP {resp.status_code}: {err_msg}",
            )
        except Exception as e:
            return (
                "failed",
                f"Deleted in ProfitPulse, but could not reach WooCommerce store: {e}",
            )

    @classmethod
    async def connect_primary_store(
        cls,
        db: AsyncSession,
        tenant_id: str,
        payload: WooCommercePrimaryConnectRequest,
    ) -> WooCommercePrimaryConnectResponse:
        """
        Primary 1-click WooCommerce Read/Write connection:
        1. Validates Store URL + Consumer Key/Secret against WooCommerce REST API v3.
        2. Auto-provisions (or updates) the `order.created` Webhook in WordPress using Read/Write API.
        3. Encrypts & saves credentials, marks the store `verified`, activates Two-Way Sync,
           and invalidates executive overview cache immediately.
        """
        conn = await cls._get_wc_connection(db, tenant_id)
        store_url = cls.normalize_store_url(
            payload.store_url or (conn.api_store_url if conn else None) or (conn.source_host if conn else None)
        )
        ck = (
            payload.consumer_key.strip()
            if not _is_masked_or_empty(payload.consumer_key)
            else (decrypt_secret(conn.api_consumer_key) if conn and conn.api_consumer_key else "")
        )
        cs = (
            payload.consumer_secret.strip()
            if not _is_masked_or_empty(payload.consumer_secret)
            else (decrypt_secret(conn.api_consumer_secret) if conn and conn.api_consumer_secret else "")
        )

        if not store_url or not ck or not cs:
            return WooCommercePrimaryConnectResponse(
                connected=False,
                verified=False,
                mode="live",
                store_url=store_url,
                message="Store URL, Consumer Key (ck_...) এবং Consumer Secret (cs_...) — তিনটিই আবশ্যক।",
            )

        is_mock = cls.is_mock_wc_key(ck)
        webhook_auto_created = False
        registered_webhook_id: Optional[str] = conn.webhook_id if conn else None
        delivery_url = (payload.webhook_delivery_url or "").strip()
        is_public_delivery = bool(
            delivery_url
            and delivery_url.startswith(("http://", "https://"))
            and "127.0.0.1" not in delivery_url
            and "localhost" not in delivery_url
        )

        if is_mock:
            webhook_auto_created = True
            registered_webhook_id = registered_webhook_id or "mock_wh_1"
        else:
            # Step 1: Verify Read access against /wp-json/wc/v3/orders
            try:
                async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                    orders_resp = await client.get(
                        f"{store_url}/wp-json/wc/v3/orders",
                        params={"per_page": 1},
                        auth=(ck, cs),
                        headers={"Accept": "application/json"},
                    )
                    if orders_resp.status_code != 200:
                        err_detail = ""
                        try:
                            err_detail = orders_resp.json().get("message") or ""
                        except Exception:
                            err_detail = orders_resp.text[:160]
                        return WooCommercePrimaryConnectResponse(
                            connected=False,
                            verified=False,
                            mode="live",
                            store_url=store_url,
                            message=(
                                f"WooCommerce API কানেক্ট হয়নি (HTTP {orders_resp.status_code}): "
                                f"{err_detail or 'Consumer Key/Secret এবং Read/Write পারমিশন চেক করুন।'}"
                            ),
                        )

                    # Step 2: Verify Write permission & auto-register order.created webhook
                    if is_public_delivery:
                        existing_wh_id: Optional[str] = None
                        wh_list_resp = await client.get(
                            f"{store_url}/wp-json/wc/v3/webhooks",
                            params={"per_page": 100},
                            auth=(ck, cs),
                            headers={"Accept": "application/json"},
                        )
                        if wh_list_resp.status_code == 200 and isinstance(wh_list_resp.json(), list):
                            for wh in wh_list_resp.json():
                                wh_name = str(wh.get("name") or "")
                                wh_url = str(wh.get("delivery_url") or "")
                                if (
                                    wh_name == "ProfitPulse Realtime Order Sync"
                                    or "/orders/webhook/woocommerce" in wh_url
                                ):
                                    existing_wh_id = str(wh.get("id"))
                                    break

                        wh_body = {
                            "name": "ProfitPulse Realtime Order Sync",
                            "topic": "order.created",
                            "delivery_url": delivery_url,
                            "status": "active",
                        }
                        if existing_wh_id:
                            wh_save = await client.put(
                                f"{store_url}/wp-json/wc/v3/webhooks/{existing_wh_id}",
                                auth=(ck, cs),
                                json=wh_body,
                                headers={"Content-Type": "application/json", "Accept": "application/json"},
                            )
                        else:
                            wh_save = await client.post(
                                f"{store_url}/wp-json/wc/v3/webhooks",
                                auth=(ck, cs),
                                json=wh_body,
                                headers={"Content-Type": "application/json", "Accept": "application/json"},
                            )

                        if wh_save.status_code in (200, 201):
                            webhook_auto_created = True
                            try:
                                registered_webhook_id = str(wh_save.json().get("id") or existing_wh_id or "")
                            except Exception:
                                registered_webhook_id = existing_wh_id
                        elif wh_save.status_code in (401, 403):
                            return WooCommercePrimaryConnectResponse(
                                connected=False,
                                verified=False,
                                mode="live",
                                store_url=store_url,
                                message=(
                                    "এই API Key-তে Write পারমিশন নেই (শুধু Read আছে)। "
                                    "অনুগ্রহ করে WooCommerce -> REST API -> Add key থেকে Permissions: 'Read/Write' সিলেক্ট করে নতুন Key দিন।"
                                ),
                            )
                        else:
                            logger.warning(
                                f"WooCommerce auto-webhook warning ({wh_save.status_code}): {wh_save.text[:160]}"
                            )
            except httpx.RequestError as e:
                return WooCommercePrimaryConnectResponse(
                    connected=False,
                    verified=False,
                    mode="live",
                    store_url=store_url,
                    message=f"{store_url}-এ সংযোগ করা যায়নি: {e}",
                )

        # Step 3: Persist verified connection + encrypted Read/Write credentials.
        # Registering the webhook above makes WooCommerce ping our webhook endpoint right away,
        # and that handler may have already created this tenant's connection row. Re-read it so
        # we update that row instead of inserting a duplicate (unique tenant+platform index).
        now = datetime.utcnow()
        enc_ck = encrypt_secret(ck)
        enc_cs = encrypt_secret(cs)

        def _apply_connection(row: StoreWebhookConnection) -> None:
            row.status = "verified"
            row.source_host = store_url
            row.webhook_id = registered_webhook_id or row.webhook_id
            row.last_event_type = "api_connect"
            row.last_ping_at = now
            row.verified_at = now
            row.api_store_url = store_url
            row.api_consumer_key = enc_ck
            row.api_consumer_secret = enc_cs
            row.two_way_sync_enabled = bool(payload.two_way_sync_enabled)
            row.sync_delete_to_store = bool(payload.sync_delete_to_store)

        conn = await cls._get_wc_connection(db, tenant_id)
        if conn:
            _apply_connection(conn)
        else:
            conn = StoreWebhookConnection(tenant_id=tenant_id, platform="woocommerce")
            _apply_connection(conn)
            db.add(conn)

        try:
            await db.commit()
        except IntegrityError:
            # The webhook ping created the row between our read and our insert: update it instead.
            await db.rollback()
            conn = await cls._get_wc_connection(db, tenant_id)
            if not conn:
                raise
            _apply_connection(conn)
            await db.commit()
        await delete_cache_prefix(f"overview:{tenant_id}:")

        wh_note = (
            " Real-time order webhook auto-configured & Two-Way Sync active!"
            if webhook_auto_created
            else " Two-Way Read/Write Sync active!"
        )
        return WooCommercePrimaryConnectResponse(
            connected=True,
            verified=True,
            mode="mock" if is_mock else "live",
            store_url=store_url,
            webhook_auto_created=webhook_auto_created,
            webhook_id=registered_webhook_id,
            two_way_sync_enabled=bool(payload.two_way_sync_enabled),
            sync_delete_to_store=bool(payload.sync_delete_to_store),
            consumer_key_masked=mask_secret(enc_ck),
            message=f"Website connected successfully!{wh_note}",
        )

