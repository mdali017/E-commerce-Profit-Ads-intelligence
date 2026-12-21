import os
import sys
import asyncio
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import httpx
from sqlalchemy import delete, select

from app.main import app
from app.core.database import AsyncSessionLocal, Base, engine
from app.modules.auth.models import User
from app.modules.orders.models import Order, StoreWebhookConnection
from app.modules.superadmin.migrations import ensure_superadmin_schema
from app.modules.workspaces.models import Membership, Tenant


async def run_webhook_verify_tests():
    print("=" * 72)
    print("STARTING STORE WEBHOOK HANDSHAKE & VERIFICATION TESTS...")
    print("=" * 72)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_superadmin_schema(engine)

    uid = uuid.uuid4().hex[:6]
    owner_email = f"wh_owner_{uid}@profitpulse.com"
    pw = "StrongPass!123"

    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Signup merchant & create workspace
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

            # 2. Before any real webhook ping: Verify MUST return verified=False (pending)
            pending_res = await client.post(
                "/api/v1/orders/webhook/verify",
                headers=headers,
                json={"platform": "woocommerce"},
            )
            assert pending_res.status_code == 200, pending_res.text
            assert pending_res.json()["verified"] is False
            assert pending_res.json()["status"] == "pending"
            print("1. Pre-Connection Pending Status Verified")

            # 3. Sample test order MUST NOT fake live website handshake verification
            sample_res = await client.post(
                f"/api/v1/orders/webhook/test-sample?platform=woocommerce",
                headers=headers,
            )
            assert sample_res.status_code == 201, sample_res.text

            after_sample = await client.post(
                "/api/v1/orders/webhook/verify",
                headers=headers,
                json={"platform": "woocommerce"},
            )
            assert after_sample.json()["verified"] is False
            print("2. Sample Order Does Not Spoof Live Website Verify")

            # 4. Simulate real WooCommerce Save Webhook ping with X-WC-Webhook-Source header
            ping_res = await client.post(
                f"/api/v1/orders/webhook/woocommerce?tenant_id={tenant_id}&token={wh_token}",
                content="webhook_id=42",
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "X-WC-Webhook-Source": "https://bedsheet.skylightitsolution.com/",
                    "X-WC-Webhook-Topic": "order.created",
                    "User-Agent": "WooCommerce/9.1 Hookshot",
                },
            )
            assert ping_res.status_code == 200, ping_res.text

            verified_res = await client.post(
                "/api/v1/orders/webhook/verify",
                headers=headers,
                json={"platform": "woocommerce"},
            )
            assert verified_res.status_code == 200, verified_res.text
            v_json = verified_res.json()
            assert v_json["verified"] is True
            assert v_json["status"] == "connected"
            assert v_json["source_host"] == "https://bedsheet.skylightitsolution.com"
            assert "Website connected successfully!" in v_json["message"]
            print("3. Real WooCommerce Handshake Ping & Verify Endpoint Confirmed")

            # 5. Executive Overview marks store_connected = True immediately
            ov_res = await client.get("/api/v1/analytics/overview?date_range=last_7_days", headers=headers)
            assert ov_res.status_code == 200, ov_res.text
            assert ov_res.json()["integrations"]["store_connected"] is True
            print("4. Overview Integrations Store Connected Flag Verified")

            # 6. Shopify probe ping records Shopify verified connection independently
            shp_ping = await client.post(
                f"/api/v1/orders/webhook/shopify?tenant_id={tenant_id}&token={wh_token}",
                json={},
                headers={"X-Shopify-Shop-Domain": "dhaka-linen.myshopify.com"},
            )
            assert shp_ping.status_code == 200
            shp_verify = await client.get(
                "/api/v1/orders/webhook/status?platform=shopify",
                headers=headers,
            )
            assert shp_verify.json()["verified"] is True
            assert shp_verify.json()["source_host"] == "dhaka-linen.myshopify.com"
            print("5. Shopify Probe Handshake & Status Verified")

            # 7. Connect Meta Ads + Courier, list all integrations on workspace, and test Disconnect
            ads_res = await client.post(
                "/api/v1/ads/accounts/connect",
                headers=headers,
                json={"account_id": f"act_{uid}", "name": "Demo Ad Account", "access_token": "mock_token_123"},
            )
            assert ads_res.status_code == 201, ads_res.text

            cour_res = await client.post(
                "/api/v1/couriers/credentials",
                headers=headers,
                json={"provider": "steadfast", "api_key": "mock_key", "secret_key": "mock_secret", "is_sandbox": True},
            )
            assert cour_res.status_code == 201, cour_res.text

            int_list = await client.get(f"/api/v1/workspaces/{tenant_id}/integrations", headers=headers)
            assert int_list.status_code == 200, int_list.text
            items = int_list.json()["items"]
            categories = {i["category"] for i in items}
            assert {"store", "meta_ads", "courier"}.issubset(categories), items

            # Disconnect WooCommerce, Shopify, Meta Ads, and Steadfast from workspace
            for item in items:
                d_res = await client.delete(
                    f"/api/v1/workspaces/{tenant_id}/integrations/{item['category']}/{item['id']}",
                    headers=headers,
                )
                assert d_res.status_code == 200, d_res.text
                assert d_res.json()["success"] is True

            int_after = await client.get(f"/api/v1/workspaces/{tenant_id}/integrations", headers=headers)
            assert int_after.status_code == 200
            assert int_after.json()["total_connected"] == 0

            # Disconnected WooCommerce MUST stay pending on verify, return a reconnect_token, and keep store_connected=False
            recheck_wc = await client.post(
                "/api/v1/orders/webhook/verify",
                headers=headers,
                json={"platform": "woocommerce"},
            )
            recheck_json = recheck_wc.json()
            assert recheck_json["verified"] is False
            reconnect_token = recheck_json.get("reconnect_token")
            assert reconnect_token and reconnect_token.isdigit(), recheck_json

            ov_after = await client.get("/api/v1/analytics/overview?date_range=last_7_days", headers=headers)
            assert ov_after.status_code == 200
            integ = ov_after.json()["integrations"]
            assert integ["store_connected"] is False
            assert integ["meta_ads_connected"] is False
            assert integ["courier_connected"] is False
            print("6. Workspace Connected Integrations List & Disconnect Flow Verified")

            # 8. Reconnect WooCommerce via updated Delivery URL (?tenant_id=...&v=<reconnect_token>)
            reconn_ping = await client.post(
                f"/api/v1/orders/webhook/woocommerce?tenant_id={tenant_id}&token={wh_token}&v={reconnect_token}",
                content="webhook_id=42",
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "User-Agent": "WooCommerce/9.1 Hookshot",
                },
            )
            assert reconn_ping.status_code == 200, reconn_ping.text

            reverified_wc = await client.post(
                "/api/v1/orders/webhook/verify",
                headers=headers,
                json={"platform": "woocommerce"},
            )
            assert reverified_wc.status_code == 200, reverified_wc.text
            rv_json = reverified_wc.json()
            assert rv_json["verified"] is True, rv_json
            assert rv_json["status"] == "connected"
            assert rv_json.get("reconnect_token") is None
            print("7. WooCommerce Reconnect Nonce Handshake & Re-Verify Confirmed")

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
                    await db.execute(delete(Tenant).where(Tenant.id.in_(t_ids)))
                await db.execute(delete(User).where(User.id.in_(u_ids)))
            await db.commit()

    print("=" * 72)
    print("ALL STORE WEBHOOK & INTEGRATIONS TESTS PASSED (7/7)!")
    print("=" * 72)


if __name__ == "__main__":
    asyncio.run(run_webhook_verify_tests())
