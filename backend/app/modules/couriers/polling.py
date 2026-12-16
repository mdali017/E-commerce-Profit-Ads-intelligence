import asyncio
import logging
from datetime import datetime
from typing import Dict, Any, Optional, Tuple
from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.couriers.models import CourierCredential, CourierShipment, CourierProvider, ShipmentStatus
from app.modules.couriers.service import CourierService

logger = logging.getLogger("courier_polling")

ACTIVE_POLL_STATUSES = [
    ShipmentStatus.PENDING,
    ShipmentStatus.BOOKED,
    ShipmentStatus.IN_TRANSIT,
]


async def poll_active_shipments(
    db: AsyncSession,
    tenant_id: Optional[str] = None,
    provider: Optional[CourierProvider] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    """
    Polls active (non-terminal) courier shipments ONLY for actively connected couriers.
    Never creates or polls unconfigured/disconnected providers.
    """
    cred_conditions = [CourierCredential.is_active == True]
    if tenant_id:
        cred_conditions.append(CourierCredential.tenant_id == tenant_id)
    if provider:
        cred_conditions.append(CourierCredential.provider == provider)

    creds_res = await db.execute(select(CourierCredential).where(and_(*cred_conditions)))
    active_creds = creds_res.scalars().all()

    if not active_creds:
        return {
            "checked": 0,
            "updated": 0,
            "errors": 0,
            "connected_providers": [],
            "provider": provider.value if provider else "connected",
            "polled_at": datetime.utcnow().isoformat(),
        }

    creds_cache: Dict[Tuple[str, CourierProvider], CourierCredential] = {
        (c.tenant_id, c.provider): c for c in active_creds
    }
    connected_providers = sorted({c.provider.value for c in active_creds})
    connectors_cache: Dict[CourierProvider, Any] = {}

    # Pre-refresh Pathao OAuth tokens sequentially so AsyncSession isn't shared across concurrent tasks
    for c in active_creds:
        if c.provider not in connectors_cache:
            connectors_cache[c.provider] = CourierService.get_connector(c.provider)
        if c.provider == CourierProvider.PATHAO:
            connector = connectors_cache[c.provider]
            if not connector.is_mock_credential(c):
                try:
                    await connector._ensure_token(c, db=db)
                except Exception as e:
                    logger.warning(f"Pathao token pre-refresh failed for tenant {c.tenant_id}: {e}")

    pair_filters = [
        and_(CourierShipment.tenant_id == tid, CourierShipment.provider == prov)
        for tid, prov in creds_cache.keys()
    ]
    stmt = (
        select(CourierShipment)
        .where(
            and_(
                CourierShipment.status.in_(ACTIVE_POLL_STATUSES),
                or_(*pair_filters),
            )
        )
        .order_by(CourierShipment.last_polled_at.asc().nullsfirst(), CourierShipment.created_at.desc())
        .limit(limit)
    )
    res = await db.execute(stmt)
    shipments = res.scalars().all()

    if not shipments:
        now = datetime.utcnow()
        for c in active_creds:
            c.last_synced_at = now
        await db.commit()
        return {
            "checked": 0,
            "updated": 0,
            "errors": 0,
            "connected_providers": connected_providers,
            "provider": provider.value if provider else "connected",
            "polled_at": now.isoformat(),
        }

    sem = asyncio.Semaphore(10)

    async def fetch_tracking(shipment: CourierShipment):
        cred = creds_cache.get((shipment.tenant_id, shipment.provider))
        connector = connectors_cache.get(shipment.provider)
        if not cred or not connector:
            return shipment, None, Exception(f"No active connector for provider {shipment.provider}")
        async with sem:
            try:
                tracking = await connector.get_tracking_status(
                    credential=cred,
                    consignment_id=shipment.consignment_id,
                    invoice_number=shipment.invoice_number,
                    tracking_code=shipment.tracking_code,
                )
                return shipment, tracking, None
            except Exception as e:
                return shipment, None, e

    tracking_results = await asyncio.gather(*(fetch_tracking(s) for s in shipments))

    checked = 0
    updated = 0
    errors = 0
    now = datetime.utcnow()

    for shipment, tracking, error in tracking_results:
        checked += 1
        shipment.last_polled_at = now
        if error or not tracking:
            errors += 1
            logger.warning(f"Polling error for shipment {shipment.consignment_id}: {error}")
            continue

        try:
            changed = await CourierService._apply_status_transition(
                db=db,
                shipment=shipment,
                new_canonical=tracking["status"],
                raw_status=str(tracking.get("raw_status") or tracking["status"].value),
                message=tracking.get("message") or f"Auto-polled from {shipment.provider.value.title()}",
                location=tracking.get("location"),
                source="polling",
                collected_amount=tracking.get("collected_amount"),
                delivery_fee=tracking.get("delivery_fee"),
            )
            if changed:
                updated += 1
        except Exception as e:
            errors += 1
            logger.warning(f"Error applying polled status for shipment {shipment.consignment_id}: {e}")

    for c in active_creds:
        c.last_synced_at = now
        c.last_sync_error = None if errors == 0 else f"{errors} shipment(s) failed to poll"
    await db.commit()

    return {
        "checked": checked,
        "updated": updated,
        "errors": errors,
        "connected_providers": connected_providers,
        "provider": provider.value if provider else "connected",
        "polled_at": now.isoformat(),
    }
