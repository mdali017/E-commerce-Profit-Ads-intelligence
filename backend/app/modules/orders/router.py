import json
from datetime import datetime
from typing import List, Optional
from urllib.parse import parse_qs, urlparse
from fastapi import APIRouter, Depends, Query, Header, Request, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.redis import delete_cache_prefix
from app.core.webhook_auth import (
    authenticate_webhook,
    get_or_create_webhook_secret,
    rotate_webhook_secret,
)
from app.core.dependencies import (
    get_tenant_context,
    require_roles,
    TenantContext,
)
from app.modules.workspaces.models import Tenant, UserRole
from app.modules.orders.models import Order, OrderSource, StoreWebhookConnection
from app.modules.orders.schemas import (
    OrderCreate,
    OrderUpdate,
    OrderStatusUpdate,
    OrderResponse,
    OrderDetailResponse,
    OrderDeleteResponse,
    OrderKPIStats,
    PaginatedOrdersResponse,
    OrderCampaignUpdate,
    PossibleDuplicate,
    WebhookVerifyRequest,
    WebhookVerifyResponse,
    WooCommerceSyncConfigUpsert,
    WooCommerceSyncConfigResponse,
    WooCommerceSyncTestRequest,
    WooCommerceSyncTestResponse,
    WooCommercePrimaryConnectRequest,
    WooCommercePrimaryConnectResponse,
)
from app.modules.orders.service import OrderService
from app.modules.orders.woocommerce import WooCommerceConnector
from app.modules.orders.connectors import (
    UniversalCustomStoreConnector,
    ShopifyConnector,
    SampleStoreOrderGenerator,
)
from app.modules.orders.sync import OrderSyncQueueService

router = APIRouter(prefix="/orders", tags=["Orders & Ingestion"])

_SAMPLE_CUSTOMER_EMAILS = (
    "rahim.customer@gmail.com",
    "tanvir.test@shopify.com",
    "shakib.custom@example.com",
)


def _extract_webhook_source(request: Request) -> Optional[str]:
    candidates = [
        request.headers.get("x-wc-webhook-source"),
        request.headers.get("x-shopify-shop-domain"),
        request.headers.get("origin"),
        request.headers.get("referer"),
    ]
    for raw in candidates:
        if not raw or not raw.strip():
            continue
        cleaned = raw.strip().rstrip("/")
        if cleaned.startswith(("http://", "https://")):
            parsed = urlparse(cleaned)
            if parsed.netloc:
                return f"{parsed.scheme}://{parsed.netloc}"
        return cleaned
    return None


def _extract_webhook_id(request: Request, body_str: str = "") -> Optional[str]:
    wid = request.query_params.get("webhook_id") or request.headers.get("x-wc-webhook-id")
    if wid:
        return str(wid)[:100]
    if body_str and "webhook_id=" in body_str:
        parsed = parse_qs(body_str)
        if parsed.get("webhook_id"):
            return str(parsed["webhook_id"][0])[:100]
    return None


async def _record_webhook_connection(
    db: AsyncSession,
    tenant_id: Optional[str],
    platform: str,
    event_type: str,
    request: Request,
    body_str: str = "",
) -> None:
    if not tenant_id:
        return
    t_res = await db.execute(select(Tenant.id).where(Tenant.id == tenant_id))
    if not t_res.scalar():
        return

    now = datetime.utcnow()
    source_host = _extract_webhook_source(request)
    webhook_id = _extract_webhook_id(request, body_str)
    platform_clean = platform.lower().strip()

    existing_res = await db.execute(
        select(StoreWebhookConnection).where(
            and_(
                StoreWebhookConnection.tenant_id == tenant_id,
                StoreWebhookConnection.platform == platform_clean,
            )
        )
    )
    conn = existing_res.scalars().first()
    if conn:
        conn.status = "verified"
        conn.last_event_type = event_type
        conn.last_ping_at = now
        conn.verified_at = now
        if source_host:
            conn.source_host = source_host
        if webhook_id:
            conn.webhook_id = webhook_id
    else:
        conn = StoreWebhookConnection(
            tenant_id=tenant_id,
            platform=platform_clean,
            status="verified",
            source_host=source_host,
            webhook_id=webhook_id,
            last_event_type=event_type,
            last_ping_at=now,
            verified_at=now,
        )
        db.add(conn)

    await db.commit()
    await delete_cache_prefix(f"overview:{tenant_id}:")


async def _verify_store_connection(
    db: AsyncSession, tenant_id: str, platform: str
) -> WebhookVerifyResponse:
    platform_clean = (platform or "woocommerce").lower().strip()
    platform_candidates = (
        ["wix", "custom"] if platform_clean == "wix" else [platform_clean]
    )

    conn_res = await db.execute(
        select(StoreWebhookConnection).where(
            and_(
                StoreWebhookConnection.tenant_id == tenant_id,
                StoreWebhookConnection.platform.in_(platform_candidates),
            )
        )
    )
    conns = conn_res.scalars().all()
    verified_conn = next((c for c in conns if c.status == "verified"), None)
    if verified_conn:
        host_note = f" from {verified_conn.source_host}" if verified_conn.source_host else ""
        return WebhookVerifyResponse(
            verified=True,
            platform=platform_clean,
            status="connected",
            source_host=verified_conn.source_host,
            last_event_type=verified_conn.last_event_type,
            verified_at=verified_conn.verified_at,
            message=(
                f"Website connected successfully! Real-time webhook handshake verified{host_note}."
            ),
        )

    # If the user explicitly disconnected this store platform, do not auto-reconnect from historical orders
    disconnected_conn = next((c for c in conns if c.status == "disconnected"), None)
    if disconnected_conn:
        reconnect_ts = int((disconnected_conn.updated_at or datetime.utcnow()).timestamp())
        reconnect_token = str(reconnect_ts)
        if platform_clean == "woocommerce":
            msg = (
                "এই স্টোরটি পূর্বে ডিসকানেক্ট করা হয়েছিল। WooCommerce একই URL-এ আবার Save চাপলে নতুন পিং পাঠায় না — "
                "পুনরায় কানেক্ট করতে উপরের আপডেটেড Webhook URL কপি করে পেস্ট করে Save দিন, অথবা Status একবার Paused -> Save -> Active -> Save দিয়ে Verify চাপুন।"
            )
        else:
            msg = (
                "এই স্টোরটি পূর্বে ডিসকানেক্ট করা হয়েছিল। পুনরায় কানেক্ট করতে উপরের আপডেটেড Webhook URL ব্যবহার করে একটি নতুন পিং বা টেস্ট অর্ডার পাঠিয়ে Verify চাপুন।"
            )
        return WebhookVerifyResponse(
            verified=False,
            platform=platform_clean,
            status="pending",
            reconnect_token=reconnect_token,
            message=msg,
        )

    source_map = {
        "woocommerce": [OrderSource.WOOCOMMERCE.value],
        "shopify": [OrderSource.SHOPIFY.value],
        "wix": [OrderSource.WIX.value, OrderSource.CUSTOM_WEBHOOK.value],
        "custom": [OrderSource.CUSTOM_WEBHOOK.value, OrderSource.API.value],
    }
    target_sources = source_map.get(platform_clean, [OrderSource.WOOCOMMERCE.value])
    real_order_res = await db.execute(
        select(Order)
        .where(
            and_(
                Order.tenant_id == tenant_id,
                Order.source.in_(target_sources),
                or_(
                    Order.customer_email.is_(None),
                    Order.customer_email.notin_(_SAMPLE_CUSTOMER_EMAILS),
                ),
            )
        )
        .limit(1)
    )
    real_order = real_order_res.scalars().first()
    if real_order:
        now = datetime.utcnow()
        new_conn = StoreWebhookConnection(
            tenant_id=tenant_id,
            platform=platform_clean,
            status="verified",
            last_event_type="order",
            last_ping_at=now,
            verified_at=now,
        )
        db.add(new_conn)
        await db.commit()
        await delete_cache_prefix(f"overview:{tenant_id}:")
        return WebhookVerifyResponse(
            verified=True,
            platform=platform_clean,
            status="connected",
            last_event_type="order",
            verified_at=now,
            message="Website connected successfully! Verified live order ingestion from your store.",
        )

    platform_hint = (
        "WooCommerce -> Settings -> Advanced -> Webhooks-এ গিয়ে 'Save webhook' বাটনে একবার ক্লিক করে"
        if platform_clean == "woocommerce"
        else "আপনার সাইট থেকে একটি টেস্ট পিং বা অর্ডার পাঠিয়ে"
    )
    return WebhookVerifyResponse(
        verified=False,
        platform=platform_clean,
        status="pending",
        message=(
            f"Webhook listener সক্রিয় আছে, তবে এখনো ওয়েবসাইট থেকে পিং আসেনি। অনুগ্রহ করে {platform_hint} পুনরায় Verify বাটনে ক্লিক করুন।"
        ),
    )


@router.post(
    "/sync/backfill-cogs",
    summary="Trigger Retroactive COGS Backfill Queue",
)
async def backfill_order_cogs(
    context: TenantContext = Depends(
        require_roles([UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT])
    ),
    db: AsyncSession = Depends(get_db),
):
    """
    Background batch process that matches uncosted order items against
    updated catalog products by SKU, updates snapshot COGS, and re-locks gross profit.
    """
    return await OrderSyncQueueService.retroactive_cogs_backfill(
        db=db, tenant_id=context.tenant_id
    )



def _resolve_webhook_tenant_id(tenant_id: Optional[str], x_tenant_id: Optional[str]) -> Optional[str]:
    """Webhooks must name their workspace explicitly. Never guess one."""
    return tenant_id or x_tenant_id


@router.api_route(
    "/webhook/woocommerce",
    methods=["POST", "GET", "HEAD"],
    summary="WooCommerce Realtime Webhook Ingestion & Handshake",
)
async def woocommerce_webhook(
    request: Request,
    tenant_id: Optional[str] = Query(None),
    x_tenant_id: Optional[str] = Header(None, alias="X-Tenant-ID"),
    x_wc_webhook_signature: Optional[str] = Header(None, alias="X-WC-Webhook-Signature"),
    db: AsyncSession = Depends(get_db),
):
    """
    Ingest orders in real-time from WooCommerce webhooks.
    Validates HMAC signature, maps WooCommerce schema to canonical Order,
    resolves catalog COGS, and prevents duplicate submissions via idempotency.
    Also handles WooCommerce preflight GET/HEAD and webhook ping handshakes.
    """
    if request.method in ("GET", "HEAD"):
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"status": "active", "message": "WooCommerce Webhook Listener Active"},
        )

    raw_body = await request.body()
    body_str = raw_body.decode("utf-8", errors="ignore") if raw_body else ""

    await authenticate_webhook(db, tenant_id or x_tenant_id, request, raw_body)

    x_wc_topic = (request.headers.get("x-wc-webhook-topic") or "").lower()
    x_wc_event = (request.headers.get("x-wc-webhook-event") or "").lower()
    x_wc_resource = (request.headers.get("x-wc-webhook-resource") or "").lower()

    is_ping = (
        "delivery" in x_wc_topic
        or "ping" in x_wc_topic
        or "ping" in x_wc_event
        or "ping" in x_wc_resource
        or "webhook_id" in body_str
        or "webhook_id" in request.query_params
    )

    explicit_tenant_id = tenant_id or x_tenant_id

    if is_ping:
        await _record_webhook_connection(
            db, explicit_tenant_id, "woocommerce", "ping", request, body_str
        )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"status": "active", "message": "WooCommerce webhook handshake verified"},
        )

    try:
        payload = json.loads(body_str) if body_str else {}
    except Exception:
        payload = {}

    if not payload or ("id" not in payload and "line_items" not in payload):
        await _record_webhook_connection(
            db, explicit_tenant_id, "woocommerce", "ping", request, body_str
        )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"status": "active", "message": "WooCommerce ping or probe acknowledged"},
        )

    effective_tenant_id = _resolve_webhook_tenant_id(tenant_id, x_tenant_id)

    order_res = await WooCommerceConnector.ingest_webhook_order(
        db=db,
        tenant_id=effective_tenant_id,
        payload=payload,
    )
    await _record_webhook_connection(
        db, effective_tenant_id, "woocommerce", "order", request, body_str
    )
    return order_res


@router.api_route(
    "/webhook/custom",
    methods=["POST", "GET", "HEAD"],
    summary="Universal Custom Store Webhook Ingestion",
)
async def custom_store_webhook(
    request: Request,
    tenant_id: Optional[str] = Query(None),
    x_tenant_id: Optional[str] = Header(None, alias="X-Tenant-ID"),
    db: AsyncSession = Depends(get_db),
):
    """
    Ingest orders from custom websites (PHP, Laravel, Next.js, React, HTML, Node.js, Wix).
    Automatically maps line items to the product catalog, snapshots COGS, and calculates profit.
    """
    if request.method in ("GET", "HEAD"):
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"status": "active", "message": "Custom Store Webhook Listener Active"},
        )

    explicit_tenant_id = tenant_id or x_tenant_id
    raw_body = await request.body()
    effective_tenant_id = await authenticate_webhook(db, explicit_tenant_id, request, raw_body)

    try:
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else None
        if payload is None:
            raise ValueError("empty")
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON payload.",
        )

    if isinstance(payload, dict) and (payload.get("ping") is True or payload.get("event") == "webhook_test"):
        await _record_webhook_connection(db, explicit_tenant_id, "custom", "ping", request)
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"status": "active", "message": "Custom store webhook handshake verified"},
        )

    order_res = await UniversalCustomStoreConnector.ingest_custom_order(
        db=db,
        tenant_id=effective_tenant_id,
        payload=payload,
    )
    await _record_webhook_connection(db, effective_tenant_id, "custom", "order", request)
    return order_res


@router.api_route(
    "/webhook/shopify",
    methods=["POST", "GET", "HEAD"],
    summary="Shopify Realtime Webhook Ingestion",
)
async def shopify_webhook(
    request: Request,
    tenant_id: Optional[str] = Query(None),
    x_tenant_id: Optional[str] = Header(None, alias="X-Tenant-ID"),
    db: AsyncSession = Depends(get_db),
):
    """
    Ingest orders in real-time from Shopify webhooks (orders/create).
    Normalizes Shopify payload, resolves catalog COGS, and locks gross profit.
    """
    if request.method in ("GET", "HEAD"):
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"status": "active", "message": "Shopify Webhook Listener Active"},
        )

    raw_body = await request.body()
    body_str = raw_body.decode("utf-8", errors="ignore") if raw_body else ""
    explicit_tenant_id = tenant_id or x_tenant_id
    await authenticate_webhook(db, explicit_tenant_id, request, raw_body)
    try:
        payload = json.loads(body_str) if body_str else {}
    except Exception:
        payload = {}

    if not payload or ("id" not in payload and "line_items" not in payload):
        await _record_webhook_connection(
            db, explicit_tenant_id, "shopify", "ping", request, body_str
        )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"status": "active", "message": "Shopify webhook probe verified"},
        )

    effective_tenant_id = _resolve_webhook_tenant_id(tenant_id, x_tenant_id)

    order_res = await ShopifyConnector.ingest_webhook_order(
        db=db,
        tenant_id=effective_tenant_id,
        payload=payload,
    )
    await _record_webhook_connection(
        db, effective_tenant_id, "shopify", "order", request, body_str
    )
    return order_res


@router.post(
    "/webhook/test-sample",
    response_model=OrderDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Simulate Sample Order for Any Platform",
)
async def simulate_test_order(
    platform: str = Query("woocommerce", description="Platform type: woocommerce, custom, shopify, wix, nextjs, php"),
    context: TenantContext = Depends(require_roles([UserRole.OWNER, UserRole.ADMIN])),
    db: AsyncSession = Depends(get_db),
):
    """
    Simulate and ingest a realistic sample order for any platform (signed-in owners/admins only).
    Allows users to verify integrations immediately on their dashboard with 1 click.
    """
    return await SampleStoreOrderGenerator.simulate_test_order(
        db=db,
        tenant_id=context.tenant_id,
        platform=platform,
    )


@router.get(
    "/webhook/config",
    summary="Get Webhook Secret For This Workspace",
)
async def get_webhook_config(
    context: TenantContext = Depends(require_roles([UserRole.OWNER, UserRole.ADMIN])),
    db: AsyncSession = Depends(get_db),
):
    """Returns the secret that must be appended to webhook URLs as `token=`."""
    return {"webhook_secret": await get_or_create_webhook_secret(db, context.tenant_id)}


@router.post(
    "/webhook/config/rotate",
    summary="Rotate Webhook Secret",
)
async def rotate_webhook_config(
    context: TenantContext = Depends(require_roles([UserRole.OWNER, UserRole.ADMIN])),
    db: AsyncSession = Depends(get_db),
):
    """Issues a new secret. Existing store webhooks stop working until their URL is updated."""
    return {"webhook_secret": await rotate_webhook_secret(db, context.tenant_id)}


@router.get(
    "/webhook/status",
    response_model=WebhookVerifyResponse,
    summary="Check Store Webhook Connection Status",
)
async def get_webhook_connection_status(
    platform: str = Query("woocommerce"),
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    """Return current verified webhook handshake status for the active workspace."""
    return await _verify_store_connection(db, context.tenant_id, platform)


@router.post(
    "/webhook/verify",
    response_model=WebhookVerifyResponse,
    summary="Verify Live Website Webhook Connection",
)
async def verify_webhook_connection(
    payload: WebhookVerifyRequest,
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    """Verify whether the tenant's website has successfully connected via live webhook handshake or order."""
    return await _verify_store_connection(db, context.tenant_id, payload.platform)


# ==========================================
# Optional Two-Way Store Sync (WooCommerce REST API v3)
# ==========================================
@router.get(
    "/store-sync/woocommerce",
    response_model=WooCommerceSyncConfigResponse,
    summary="Get WooCommerce Two-Way Sync Settings",
)
async def get_woocommerce_sync_config(
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    """Returns current WooCommerce REST API Two-Way Sync settings (keys masked)."""
    return await WooCommerceConnector.get_sync_config(db, context.tenant_id)


@router.post(
    "/store-sync/woocommerce",
    response_model=WooCommerceSyncConfigResponse,
    summary="Save WooCommerce Two-Way Sync Settings",
)
async def save_woocommerce_sync_config(
    payload: WooCommerceSyncConfigUpsert,
    context: TenantContext = Depends(require_roles([UserRole.OWNER, UserRole.ADMIN])),
    db: AsyncSession = Depends(get_db),
):
    """Encrypts and saves WooCommerce REST API v3 credentials for optional Two-Way Sync."""
    return await WooCommerceConnector.save_sync_config(db, context.tenant_id, payload)


@router.post(
    "/store-sync/woocommerce/test",
    response_model=WooCommerceSyncTestResponse,
    summary="Test WooCommerce REST API v3 Credentials",
)
async def test_woocommerce_sync_connection(
    payload: WooCommerceSyncTestRequest,
    context: TenantContext = Depends(require_roles([UserRole.OWNER, UserRole.ADMIN])),
    db: AsyncSession = Depends(get_db),
):
    """Tests connectivity and Read/Write auth against the merchant's WooCommerce REST API v3."""
    return await WooCommerceConnector.test_rest_api_connection(db, context.tenant_id, payload)


@router.post(
    "/store-sync/woocommerce/connect",
    response_model=WooCommercePrimaryConnectResponse,
    summary="Primary 1-Click WooCommerce Read/Write Connect & Auto-Webhook Setup",
)
async def connect_woocommerce_primary_store(
    payload: WooCommercePrimaryConnectRequest,
    context: TenantContext = Depends(require_roles([UserRole.OWNER, UserRole.ADMIN])),
    db: AsyncSession = Depends(get_db),
):
    """
    Primary WooCommerce onboarding endpoint: validates Read/Write REST API v3 keys,
    auto-provisions the order.created webhook on WordPress, activates Two-Way Sync,
    and marks the store verified immediately.
    """
    return await WooCommerceConnector.connect_primary_store(db, context.tenant_id, payload)


@router.post(
    "/",
    response_model=OrderDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create / Ingest Order",
)
async def create_order(
    order_in: OrderCreate,
    context: TenantContext = Depends(
        require_roles([UserRole.OWNER, UserRole.ADMIN, UserRole.MARKETER, UserRole.OPERATOR])
    ),
    db: AsyncSession = Depends(get_db),
):
    """
    Create a new order (Manual F-Commerce entry or WooCommerce Ingestion).
    Automatically maps line items to the product catalog, snapshots COGS, and calculates profit.
    """
    return await OrderService.create_order(
        db, context.tenant_id, order_in, user_id=context.user.id
    )


@router.get(
    "/stats/kpis",
    response_model=OrderKPIStats,
    summary="Get Order Executive KPI Stats",
)
async def get_order_kpis(
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns order totals, status distribution, revenue, COGS, and delivery/return rates.
    """
    return await OrderService.get_order_kpis(db, context.tenant_id)


@router.get(
    "/",
    response_model=List[OrderResponse],
    summary="List Orders with Filters",
)
async def list_orders(
    status_filter: Optional[str] = Query(None, alias="status"),
    source_filter: Optional[str] = Query(None, alias="source"),
    payment_status_filter: Optional[str] = Query(None, alias="payment_status"),
    search: Optional[str] = Query(None, description="Search by order number, customer name, phone, or external ID"),
    date_from: Optional[datetime] = Query(None),
    date_to: Optional[datetime] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    """List orders with multi-criteria filtering, search, and pagination."""
    return await OrderService.list_orders(
        db,
        context.tenant_id,
        status_filter=status_filter,
        source_filter=source_filter,
        payment_status_filter=payment_status_filter,
        search=search,
        date_from=date_from,
        date_to=date_to,
        skip=skip,
        limit=limit,
    )


@router.get(
    "/paginated",
    response_model=PaginatedOrdersResponse,
    summary="List Orders (Paginated)",
)
async def list_orders_paginated(
    status_filter: Optional[str] = Query(None, alias="status"),
    source_filter: Optional[str] = Query(None, alias="source"),
    search: Optional[str] = Query(None, description="Search by order number, customer name, phone, or external ID"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=5, le=100),
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    """One page of orders with the total count, so the table can reach every order."""
    return await OrderService.list_orders_paginated(
        db,
        context.tenant_id,
        status_filter=status_filter,
        source_filter=source_filter,
        search=search,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/possible-duplicates",
    response_model=List[PossibleDuplicate],
    summary="Recent Orders From the Same Phone",
)
async def get_possible_duplicates(
    phone: str = Query(..., min_length=6, max_length=50),
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    """Checked while an order is typed in by hand, so the same sale is not counted twice."""
    return await OrderService.find_possible_duplicates(db, context.tenant_id, phone)


@router.put(
    "/{order_id}/campaign",
    response_model=OrderDetailResponse,
    summary="Choose the Campaign an Order Came From",
)
async def set_order_campaign(
    order_id: str,
    body: OrderCampaignUpdate,
    context: TenantContext = Depends(
        require_roles([UserRole.OWNER, UserRole.ADMIN, UserRole.MARKETER, UserRole.OPERATOR])
    ),
    db: AsyncSession = Depends(get_db),
):
    """Used for phone and inbox orders, which Meta cannot tag by itself."""
    return await OrderService.set_order_campaign(db, context.tenant_id, order_id, body.campaign_id)


@router.get(
    "/{order_id}",
    response_model=OrderDetailResponse,
    summary="Get Order Detail",
)
async def get_order_detail(
    order_id: str,
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve full order details including line items, status history timeline, and marketing attribution."""
    return await OrderService.get_order_detail(db, context.tenant_id, order_id)


@router.patch(
    "/{order_id}/status",
    response_model=OrderDetailResponse,
    summary="Update Order Status",
)
async def update_order_status(
    order_id: str,
    status_in: OrderStatusUpdate,
    context: TenantContext = Depends(
        require_roles([UserRole.OWNER, UserRole.ADMIN, UserRole.OPERATOR])
    ),
    db: AsyncSession = Depends(get_db),
):
    """
    Update order lifecycle status (e.g. Phone call confirmation: PENDING -> CONFIRMED).
    Automatically logs an audit record in order_status_history.
    """
    return await OrderService.update_order_status(
        db, context.tenant_id, order_id, status_in, user_id=context.user.id
    )


@router.patch(
    "/{order_id}",
    response_model=OrderDetailResponse,
    summary="Update Order Details & Items",
)
async def update_order(
    order_id: str,
    update_in: OrderUpdate,
    context: TenantContext = Depends(
        require_roles([UserRole.OWNER, UserRole.ADMIN, UserRole.OPERATOR])
    ),
    db: AsyncSession = Depends(get_db),
):
    """Update customer details, shipping fees, discounts, payment, status, notes, or line items."""
    return await OrderService.update_order(
        db, context.tenant_id, order_id, update_in, user_id=context.user.id
    )


@router.delete(
    "/{order_id}",
    response_model=OrderDeleteResponse,
    summary="Delete Order",
)
async def delete_order(
    order_id: str,
    sync_to_store: bool = Query(True),
    context: TenantContext = Depends(require_roles([UserRole.OWNER, UserRole.ADMIN])),
    db: AsyncSession = Depends(get_db),
):
    """Delete an order and its items (optionally moves WooCommerce order to Trash if Two-Way Delete Sync is enabled)."""
    return await OrderService.delete_order(
        db, context.tenant_id, order_id, sync_to_store=sync_to_store
    )
