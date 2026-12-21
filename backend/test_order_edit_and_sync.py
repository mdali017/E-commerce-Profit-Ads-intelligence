import os
import sys
import asyncio
import uuid
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import httpx
from sqlalchemy import delete, select

from app.main import app
from app.core.database import AsyncSessionLocal, Base, engine
from app.modules.auth.models import User
from app.modules.orders.migrations import ensure_orders_schema
from app.modules.orders.models import Order, StoreWebhookConnection
from app.modules.products.models import Product
from app.modules.superadmin.migrations import ensure_superadmin_schema
from app.modules.workspaces.models import Membership, Tenant


async def run_order_edit_and_sync_tests():
    print("=" * 72)
    print("STARTING FULL ORDER EDIT & WOOCOMMERCE TWO-WAY SYNC TESTS...")
    print("=" * 72)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_superadmin_schema(engine)
    await ensure_orders_schema(engine)

    uid = uuid.uuid4().hex[:6]
    owner_email = f"oms_owner_{uid}@profitpulse.com"
    pw = "StrongPass!123"

    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Signup merchant & create catalog product with COGS
            s_res = await client.post(
                "/api/v1/auth/signup",
                json={"email": owner_email, "password": pw, "full_name": "Ali Merchant"},
            )
            assert s_res.status_code == 201, s_res.text
            token = s_res.json()["access_token"]
            tenant_id = s_res.json()["active_tenant_id"]
            headers = {"Authorization": f"Bearer {token}", "X-Tenant-ID": tenant_id}
            wh_cfg = await client.get("/api/v1/orders/webhook/config", headers=headers)
            assert wh_cfg.status_code == 200, wh_cfg.text
            wh_token = wh_cfg.json()["webhook_secret"]

            p_res = await client.post(
                "/api/v1/products/",
                headers=headers,
                json={
                    "name": "King Cotton Bedsheet",
                    "sku": f"BED-{uid}",
                    "selling_price": 1400,
                    "cost_price": 650,
                    "packaging_cost": 20,
                    "handling_cost": 10,
                },
            )
            assert p_res.status_code == 201, p_res.text
            sku = f"BED-{uid}"

            # 2. Ingest WooCommerce order #7001 via webhook
            wc_payload = {
                "id": 7001,
                "status": "processing",
                "payment_method": "cod",
                "shipping_total": "80.00",
                "discount_total": "0.00",
                "billing": {
                    "first_name": "Kamrul",
                    "last_name": "Hasan",
                    "phone": "01711000111",
                    "email": "kamrul@example.com",
                    "address_1": "House 12, Road 4, Dhanmondi",
                    "city": "Dhaka",
                },
                "line_items": [
                    {"name": "King Cotton Bedsheet", "sku": sku, "quantity": 1, "price": "1400"}
                ],
            }
            wh_res = await client.post(
                f"/api/v1/orders/webhook/woocommerce?tenant_id={tenant_id}&token={wh_token}",
                json=wc_payload,
                headers={"X-WC-Webhook-Source": "https://bedsheet.skylightitsolution.com/"},
            )
            assert wh_res.status_code == 200, wh_res.text
            order_id = wh_res.json()["id"]
            assert Decimal(str(wh_res.json()["total_amount"])) == Decimal("1480.00")
            assert Decimal(str(wh_res.json()["total_cogs"])) == Decimal("650.00")
            print("1. WooCommerce Order Ingestion & Initial COGS Snapshot Verified")

            # 3. Option A: Full Master OMS Order Edit (customer + address + fee + discount + status + line items)
            edit_res = await client.patch(
                f"/api/v1/orders/{order_id}",
                headers=headers,
                json={
                    "customer_name": "Kamrul Hasan (Updated)",
                    "customer_phone": "01711999888",
                    "shipping_address": "House 44, Sector 7, Uttara",
                    "shipping_city": "Dhaka",
                    "shipping_zone": "Inside Dhaka",
                    "internal_notes": "Customer requested 2 bedsheets + 1 pillow cover on call",
                    "shipping_fee": 60,
                    "discount_amount": 100,
                    "payment_method": "bkash",
                    "payment_status": "paid",
                    "status": "confirmed",
                    "status_reason": "Phone verification complete with revised qty",
                    "items": [
                        {"product_name": "King Cotton Bedsheet", "sku": sku, "quantity": 2, "unit_price": 1400},
                        {"product_name": "Extra Pillow Cover", "sku": "PILLOW-01", "quantity": 1, "unit_price": 300},
                    ],
                },
            )
            assert edit_res.status_code == 200, edit_res.text
            ed = edit_res.json()
            assert ed["customer_name"] == "Kamrul Hasan (Updated)"
            assert ed["shipping_address"] == "House 44, Sector 7, Uttara"
            assert ed["status"] == "confirmed"
            assert ed["payment_method"] == "bkash"
            assert ed["payment_status"] == "paid"
            assert len(ed["items"]) == 2
            assert Decimal(str(ed["subtotal"])) == Decimal("3100.00"), ed
            assert Decimal(str(ed["total_amount"])) == Decimal("3060.00"), ed
            assert Decimal(str(ed["total_cogs"])) == Decimal("1300.00"), ed
            assert Decimal(str(ed["total_packaging_cost"])) == Decimal("40.00"), ed
            assert Decimal(str(ed["total_handling_cost"])) == Decimal("20.00"), ed
            assert Decimal(str(ed["gross_profit"])) == Decimal("1700.00"), ed
            assert any(h["to_status"] == "confirmed" and "revised qty" in (h["reason"] or "") for h in ed["status_history"])
            assert ed.get("store_sync_status") is None  # Two-Way Sync not enabled yet
            print("2. Full Master OMS Order Edit (Line Items + COGS + Profit + Audit Log) Verified")

            # 4. Option B: Configure & Test WooCommerce Two-Way Sync (REST API v3)
            cfg_save = await client.post(
                "/api/v1/orders/store-sync/woocommerce",
                headers=headers,
                json={
                    "store_url": "https://bedsheet.skylightitsolution.com/",
                    "consumer_key": "ck_mock_1234567890",
                    "consumer_secret": "cs_mock_secret987654",
                    "two_way_sync_enabled": True,
                    "sync_delete_to_store": False,
                },
            )
            assert cfg_save.status_code == 200, cfg_save.text
            cfg = cfg_save.json()
            assert cfg["configured"] is True
            assert cfg["two_way_sync_enabled"] is True
            assert cfg["sync_delete_to_store"] is False
            assert cfg["consumer_key_masked"].startswith("••••")
            assert "ck_mock" not in cfg["consumer_key_masked"]

            cfg_test = await client.post(
                "/api/v1/orders/store-sync/woocommerce/test",
                headers=headers,
                json={},
            )
            assert cfg_test.status_code == 200, cfg_test.text
            assert cfg_test.json()["success"] is True
            print("3. WooCommerce Two-Way Sync Encryption, Masking & Test API Verified")

            # 5. Option B: Status Update & Order Edit Automatically Push to WooCommerce
            st_res = await client.patch(
                f"/api/v1/orders/{order_id}/status",
                headers=headers,
                json={"status": "delivered", "reason": "Delivered by Steadfast"},
            )
            assert st_res.status_code == 200, st_res.text
            assert st_res.json()["store_sync_status"] == "synced", st_res.json()
            assert "status: completed" in (st_res.json()["store_sync_message"] or "")

            ed2_res = await client.patch(
                f"/api/v1/orders/{order_id}",
                headers=headers,
                json={"customer_notes": "Leave at reception"},
            )
            assert ed2_res.status_code == 200, ed2_res.text
            assert ed2_res.json()["store_sync_status"] == "synced", ed2_res.json()
            print("4. Automatic Two-Way Push on Status Update & Order Edit Verified")

            # 6. Delete Safety: sync_delete_to_store=False keeps WooCommerce untouched
            del1 = await client.delete(f"/api/v1/orders/{order_id}", headers=headers)
            assert del1.status_code == 200, del1.text
            assert del1.json()["store_sync_status"] is None

            # 7. Enable sync_delete_to_store=True -> Delete moves WooCommerce order to Trash
            wc_payload_2 = {**wc_payload, "id": 7002}
            wh2 = await client.post(
                f"/api/v1/orders/webhook/woocommerce?tenant_id={tenant_id}&token={wh_token}",
                json=wc_payload_2,
            )
            assert wh2.status_code == 200, wh2.text
            order_id_2 = wh2.json()["id"]

            cfg_del = await client.post(
                "/api/v1/orders/store-sync/woocommerce",
                headers=headers,
                json={
                    "store_url": "https://bedsheet.skylightitsolution.com",
                    "two_way_sync_enabled": True,
                    "sync_delete_to_store": True,
                },
            )
            assert cfg_del.status_code == 200 and cfg_del.json()["sync_delete_to_store"] is True

            del2 = await client.delete(f"/api/v1/orders/{order_id_2}", headers=headers)
            assert del2.status_code == 200, del2.text
            assert del2.json()["store_sync_status"] == "synced", del2.json()
            assert "Trash" in (del2.json()["store_sync_message"] or "")

            # Confirm KPIs cache invalidated cleanly
            kpi_res = await client.get("/api/v1/orders/stats/kpis", headers=headers)
            assert kpi_res.status_code == 200
            assert kpi_res.json()["total_orders"] == 0
            print("5. Delete Order Local-Only vs Two-Way WooCommerce Trash Sync & KPI Cache Invalidation Verified")

            # 8. Primary 1-Click WooCommerce Read/Write Connect & Auto-Webhook Provisioning
            primary_res = await client.post(
                "/api/v1/orders/store-sync/woocommerce/connect",
                headers=headers,
                json={
                    "store_url": "https://bedsheet.skylightitsolution.com",
                    "consumer_key": "ck_mock_primary9999",
                    "consumer_secret": "cs_mock_secret9999",
                    "two_way_sync_enabled": True,
                    "sync_delete_to_store": False,
                    "webhook_delivery_url": f"https://enlarging-plural-unfrosted.ngrok-free.dev/api/v1/orders/webhook/woocommerce?tenant_id={tenant_id}&token={wh_token}",
                },
            )
            assert primary_res.status_code == 200, primary_res.text
            pr = primary_res.json()
            assert pr["connected"] is True and pr["verified"] is True, pr
            assert pr["webhook_auto_created"] is True, pr
            assert pr["two_way_sync_enabled"] is True, pr
            assert pr["consumer_key_masked"].startswith("••••")

            st_check = await client.get(
                "/api/v1/orders/webhook/status?platform=woocommerce",
                headers=headers,
            )
            assert st_check.status_code == 200
            assert st_check.json()["verified"] is True
            assert st_check.json()["source_host"] == "https://bedsheet.skylightitsolution.com"
            print("6. Primary 1-Click WooCommerce Read/Write Connect & Auto-Webhook Verified")

    finally:
        async with AsyncSessionLocal() as db:
            u_res = await db.execute(select(User).where(User.email == owner_email))
            u_ids = [u.id for u in u_res.scalars().all()]
            if u_ids:
                m_res = await db.execute(select(Membership.tenant_id).where(Membership.user_id.in_(u_ids)))
                t_ids = list({r[0] for r in m_res.all()})
                if t_ids:
                    await db.execute(delete(StoreWebhookConnection).where(StoreWebhookConnection.tenant_id.in_(t_ids)))
                    await db.execute(delete(Order).where(Order.tenant_id.in_(t_ids)))
                    await db.execute(delete(Product).where(Product.tenant_id.in_(t_ids)))
                    await db.execute(delete(Tenant).where(Tenant.id.in_(t_ids)))
                await db.execute(delete(User).where(User.id.in_(u_ids)))
            await db.commit()

    print("=" * 72)
    print("ALL ORDER EDIT & WOOCOMMERCE TWO-WAY SYNC TESTS PASSED (6/6)!")
    print("=" * 72)


if __name__ == "__main__":
    asyncio.run(run_order_edit_and_sync_tests())
