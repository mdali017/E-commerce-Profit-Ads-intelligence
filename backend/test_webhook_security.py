"""Security tests: store webhooks need the workspace secret, no tenant guessing, production config guard."""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import httpx

from app.main import app
from app.core.database import Base, engine
from app.core.config import Settings
from app.modules.orders.migrations import ensure_tenant_webhook_secret_column


async def _run():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_tenant_webhook_secret_column(engine)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        uid = uuid.uuid4().hex[:6]
        s = await client.post(
            "/api/v1/auth/signup",
            json={"email": f"whsec_{uid}@profitpulse.com", "password": "StrongPass!123", "full_name": "Sec Owner"},
        )
        assert s.status_code == 201, s.text
        tenant_id = s.json()["active_tenant_id"]
        headers = {"Authorization": f"Bearer {s.json()['access_token']}", "X-Tenant-ID": tenant_id}

        order = {
            "order_id": f"SEC-{uid}",
            "customer_name": "Test Buyer",
            "customer_phone": "01712345678",
            "shipping_address": "Dhaka",
            "items": [{"product_name": "Thing", "quantity": 1, "unit_price": 500}],
        }
        wc_order = {"id": int(uid, 16), "number": uid, "status": "processing", "total": "500", "line_items": []}

        # secret endpoints need login
        assert (await client.get("/api/v1/orders/webhook/config")).status_code == 401
        cfg = await client.get("/api/v1/orders/webhook/config", headers=headers)
        assert cfg.status_code == 200, cfg.text
        secret = cfg.json()["webhook_secret"]
        assert len(secret) >= 32
        assert (await client.get("/api/v1/orders/webhook/config", headers=headers)).json()["webhook_secret"] == secret

        # 1. no secret -> 401 on all three platforms
        for path, body in (("custom", order), ("woocommerce", wc_order), ("shopify", wc_order)):
            r = await client.post(f"/api/v1/orders/webhook/{path}?tenant_id={tenant_id}", json=body)
            assert r.status_code == 401, (path, r.status_code, r.text)
            r = await client.post(f"/api/v1/orders/webhook/{path}?tenant_id={tenant_id}&token=wrong", json=body)
            assert r.status_code == 401, (path, "wrong", r.status_code)

        # 2. no tenant id at all -> rejected, never falls back to "first tenant"
        r = await client.post("/api/v1/orders/webhook/custom", json=order)
        assert r.status_code == 400, r.text
        r = await client.post(f"/api/v1/orders/webhook/custom?token={secret}", json=order)
        assert r.status_code == 400, r.text

        # 3. unknown tenant with a real-looking secret -> 401
        r = await client.post(f"/api/v1/orders/webhook/custom?tenant_id={uuid.uuid4()}&token={secret}", json=order)
        assert r.status_code == 401, r.text

        # 4. correct token (query) works
        r = await client.post(f"/api/v1/orders/webhook/custom?tenant_id={tenant_id}&token={secret}", json=order)
        assert r.status_code in (200, 201), r.text

        # 5. header secret works
        order2 = dict(order, order_id=f"SEC2-{uid}")
        r = await client.post(
            f"/api/v1/orders/webhook/custom?tenant_id={tenant_id}", json=order2, headers={"X-Webhook-Secret": secret}
        )
        assert r.status_code in (200, 201), r.text

        # 6. WooCommerce HMAC signature works (and a bad one does not)
        raw = json.dumps(wc_order).encode()
        good = base64.b64encode(hmac.new(secret.encode(), raw, hashlib.sha256).digest()).decode()
        bad = base64.b64encode(hmac.new(b"not-the-secret", raw, hashlib.sha256).digest()).decode()
        h = {"Content-Type": "application/json"}
        r = await client.post(f"/api/v1/orders/webhook/woocommerce?tenant_id={tenant_id}", content=raw,
                              headers={**h, "X-WC-Webhook-Signature": bad})
        assert r.status_code == 401, r.text
        r = await client.post(f"/api/v1/orders/webhook/woocommerce?tenant_id={tenant_id}", content=raw,
                              headers={**h, "X-WC-Webhook-Signature": good})
        assert r.status_code == 200, r.text

        # 7. test-sample needs login
        r = await client.post(f"/api/v1/orders/webhook/test-sample?tenant_id={tenant_id}&platform=wix")
        assert r.status_code == 401, r.text
        r = await client.post("/api/v1/orders/webhook/test-sample?platform=wix", headers=headers)
        assert r.status_code == 201, r.text

        # 8. rotating the secret kills the old one
        rot = await client.post("/api/v1/orders/webhook/config/rotate", headers=headers)
        assert rot.status_code == 200
        new_secret = rot.json()["webhook_secret"]
        assert new_secret != secret
        r = await client.post(f"/api/v1/orders/webhook/custom?tenant_id={tenant_id}&token={secret}",
                              json=dict(order, order_id=f"SEC3-{uid}"))
        assert r.status_code == 401


def test_webhook_security():
    asyncio.run(_run())


def test_production_config_guard():
    good = dict(
        ENVIRONMENT="production", DEBUG=False,
        SECRET_KEY="x" * 48, DATABASE_URL="postgresql://u:p@host/db",
    )
    s = Settings(_env_file=None, **good)
    assert s.is_production and s.mock_integrations_allowed is False

    for bad in (
        dict(good, SECRET_KEY="supersecretdevelopmentkeythatisatleast32byteslong123456"),
        dict(good, SECRET_KEY="short"),
        dict(good, DEBUG=True),
        dict(good, DATABASE_URL="sqlite+aiosqlite:///./x.db"),
        dict(good, ALLOW_MOCK_INTEGRATIONS=True),
    ):
        try:
            Settings(_env_file=None, **bad)
        except Exception:
            continue
        raise AssertionError(f"unsafe production config accepted: {bad}")

    dev = Settings(_env_file=None, ENVIRONMENT="development")
    assert dev.mock_integrations_allowed is True


if __name__ == "__main__":
    test_webhook_security()
    test_production_config_guard()
    print("ALL WEBHOOK SECURITY TESTS PASSED")
