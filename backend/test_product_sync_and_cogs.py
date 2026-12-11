"""
Isolated SQLite end-to-end test suite for Scalable Product Sync & Bulk COGS Management:
1. 1-Click WooCommerce Product & Variant Auto-Sync + COGS meta detection + idempotency
2. Import Sold Products from Orders + Sold-priority sorting
3. Export Missing-Cost CSV Template (real catalog)
4. Bulk CSV Cost Upload (SKU & product_name matching) + Auto Order Profit Backfill
5. 1-Click Bulk Default Cost % Rule (preserving existing exact costs)
6. Cost Coverage 100% + Overview Step 4 (products_configured = True)
"""

import asyncio
import csv
import io
import os
import tempfile
import uuid
from decimal import Decimal

# Isolated SQLite test DB before importing app
_tmp_db = os.path.join(tempfile.gettempdir(), f"profitpulse_prod_sync_{uuid.uuid4().hex[:8]}.db")
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_tmp_db.replace(os.sep, '/')}"
os.environ["UPSTASH_REDIS_REST_URL"] = ""
os.environ["UPSTASH_REDIS_REST_TOKEN"] = ""

import httpx
from app.main import app
from app.core.database import engine, Base


async def run_tests():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. Signup & workspace setup
        email = f"sync_owner_{uuid.uuid4().hex[:6]}@profitpulse.app"
        r = await client.post(
            "/api/v1/auth/signup",
            json={
                "email": email,
                "password": "TestPassword!123",
                "full_name": "Sync Owner",
                "workspace_name": "Bedsheet Emporium",
            },
        )
        assert r.status_code in (200, 201), f"Signup failed: {r.status_code} {r.text}"
        token = r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        ws_r = await client.get("/api/v1/workspaces/me", headers=headers)
        assert ws_r.status_code == 200 and len(ws_r.json()) > 0
        tenant_id = ws_r.json()[0]["tenant_id"]
        headers["X-Tenant-Id"] = tenant_id
        print("[PASS] 1. Auth signup & workspace bootstrap")

        # 2. Connect mock WooCommerce REST API v3
        wc_r = await client.post(
            "/api/v1/orders/store-sync/woocommerce/connect",
            headers=headers,
            json={
                "store_url": "https://bedsheet.example.com",
                "consumer_key": "ck_mock_sync_12345",
                "consumer_secret": "cs_mock_sync_67890",
                "two_way_sync_enabled": True,
                "sync_delete_to_store": False,
            },
        )
        assert wc_r.status_code == 200, f"WC connect failed: {wc_r.status_code} {wc_r.text}"

        # 3. 1-Click WooCommerce Product Sync (1st run + idempotency 2nd run)
        sync_1 = await client.post(
            "/api/v1/products/sync/woocommerce",
            headers=headers,
            json={"include_variations": True, "auto_backfill_orders": True},
        )
        assert sync_1.status_code == 200, f"WC product sync failed: {sync_1.status_code} {sync_1.text}"
        s1 = sync_1.json()
        assert s1["mode"] == "mock"
        assert s1["fetched_products"] == 4
        assert s1["created_products"] == 4  # Includes 2 distinct WC IDs (WC-9003, WC-9004) sharing the exact same title!
        assert s1["synced_variants"] == 2
        assert s1["costs_auto_detected"] == 2  # 1 base product (_wc_cog_cost) + 1 variant (_alg_wc_cog_cost)

        # Idempotent 2nd run: zero duplicates created
        sync_2 = await client.post(
            "/api/v1/products/sync/woocommerce",
            headers=headers,
            json={"include_variations": True, "auto_backfill_orders": True},
        )
        assert sync_2.status_code == 200
        s2 = sync_2.json()
        assert s2["created_products"] == 0, f"Duplicate products created on resync: {s2}"
        assert s2["updated_products"] == 4
        print("[PASS] 2. 1-Click WooCommerce Product & Variant Sync + COGS auto-detect + Idempotency")

        # 4. Create uncosted manual order for an uncataloged item, then import from orders
        ord_r = await client.post(
            "/api/v1/orders/",
            headers=headers,
            json={
                "customer_name": "Rafiqul Islam",
                "customer_phone": "01711000111",
                "shipping_address": "Dhanmondi, Dhaka",
                "source": "facebook",
                "payment_method": "cod",
                "delivery_fee": 80,
                "items": [
                    {
                        "product_name": "Eid Special Panjabi",
                        "sku": "",
                        "quantity": 2,
                        "unit_price": 1600,
                    }
                ],
            },
        )
        assert ord_r.status_code in (200, 201), f"Order create failed: {ord_r.status_code} {ord_r.text}"
        order_id = ord_r.json()["id"]
        assert Decimal(str(ord_r.json()["total_cogs"])) == Decimal("0.00")

        imp_r = await client.post("/api/v1/products/sync/from-orders", headers=headers)
        assert imp_r.status_code == 200, f"Import from orders failed: {imp_r.text}"
        assert imp_r.json()["created_products"] == 1

        # Verify sold product missing cost floats to the very top of GET /products/
        list_r = await client.get("/api/v1/products/", headers=headers)
        assert list_r.status_code == 200
        prods = list_r.json()
        assert len(prods) == 5
        assert prods[0]["name"] == "Eid Special Panjabi", f"Expected sold uncosted item first, got {prods[0]['name']}"
        assert prods[0]["sold_units"] == 2
        assert prods[0]["order_count"] == 1
        assert prods[0]["has_cost"] is False
        print("[PASS] 3. Import Sold Products from Orders + Sold-priority sorting")

        # 5. Export Missing-Cost CSV Template
        csv_r = await client.get(
            "/api/v1/products/export/cost-template?missing_only=true", headers=headers
        )
        assert csv_r.status_code == 200
        rows = list(csv.DictReader(io.StringIO(csv_r.text)))
        exported_names = [row["product_name"] for row in rows]
        assert "Eid Special Panjabi" in exported_names
        assert "Queen Size Floral Bedsheet Set" in exported_names
        assert "Microfiber Pillow Pair" in exported_names
        assert "King Size Luxury Cotton Bedsheet" not in exported_names  # Already costed via _wc_cog_cost!
        print(f"[PASS] 4. Export Missing-Cost CSV ({len(rows)} uncosted rows exported, costed items excluded)")

        # 6. Bulk CSV Upload by product_name + Auto Order Profit Backfill
        bulk_r = await client.post(
            "/api/v1/products/bulk/costs",
            headers=headers,
            json={
                "auto_backfill_orders": True,
                "items": [
                    {
                        "product_name": "Eid Special Panjabi",
                        "cost_price": 900,
                        "packaging_cost": 25,
                        "handling_cost": 5,
                        "reason": "Supplier invoice #42",
                    }
                ],
            },
        )
        assert bulk_r.status_code == 200, f"Bulk upload failed: {bulk_r.text}"
        br = bulk_r.json()
        assert br["updated_count"] == 1
        assert br["orders_recalculated"] == 1

        # Verify historical order profit was automatically backfilled!
        ord_check = await client.get(f"/api/v1/orders/{order_id}", headers=headers)
        assert ord_check.status_code == 200
        oc = ord_check.json()
        assert Decimal(str(oc["total_cogs"])) == Decimal("1800.00"), f"Expected 1800 COGS, got {oc['total_cogs']}"
        assert Decimal(str(oc["total_packaging_cost"])) == Decimal("50.00")
        assert Decimal(str(oc["total_handling_cost"])) == Decimal("10.00")
        print("[PASS] 5. Bulk CSV Upload + Retroactive Historical Order COGS Backfill")

        # 7. 1-Click Bulk Default Cost % Rule (60% of selling price, only_missing_cost=True)
        rule_r = await client.post(
            "/api/v1/products/bulk/apply-margin-rule",
            headers=headers,
            json={
                "cost_percent_of_price": 60,
                "packaging_cost": 20,
                "handling_cost": 10,
                "only_missing_cost": True,
                "auto_backfill_orders": True,
            },
        )
        assert rule_r.status_code == 200, f"Margin rule failed: {rule_r.text}"
        rr = rule_r.json()
        assert rr["updated_count"] == 3, f"Expected 3 remaining uncosted items updated, got {rr}"

        # Verify exact costs were preserved and new % costs calculated accurately
        prods_after = (await client.get("/api/v1/products/", headers=headers)).json()
        by_sku = {p["sku"]: p for p in prods_after}
        by_name = {p["name"]: p for p in prods_after}
        assert Decimal(str(by_sku["BED-KING-001"]["cost_price"])) == Decimal("980.00")
        assert Decimal(str(by_name["Eid Special Panjabi"]["cost_price"])) == Decimal("900.00")
        assert Decimal(str(by_sku["BED-QUEEN-002"]["cost_price"])) == Decimal("870.00")  # 1450 * 60%
        assert Decimal(str(by_sku["WC-9003"]["cost_price"])) == Decimal("474.00")  # 790 * 60%
        assert Decimal(str(by_sku["WC-9004"]["cost_price"])) == Decimal("510.00")  # 850 * 60%
        print("[PASS] 6. Bulk Default Cost % Rule (accurate math + preserves existing exact costs)")

        # 8. Coverage 100% + Overview Step 4 green
        cov_r = await client.get("/api/v1/products/stats/cost-coverage", headers=headers)
        assert cov_r.status_code == 200
        cov = cov_r.json()
        assert cov["total_products"] == 5
        assert cov["products_with_cost"] == 5
        assert cov["products_missing_cost"] == 0
        assert cov["cost_coverage_percentage"] == 100.0

        ov_r = await client.get("/api/v1/analytics/overview?date_range=last_7_days", headers=headers)
        assert ov_r.status_code == 200
        assert ov_r.json()["integrations"]["products_configured"] is True
        print("[PASS] 7. 100% Cost Coverage & Overview Step 4 products_configured=True")

    await engine.dispose()
    if os.path.exists(_tmp_db):
        os.remove(_tmp_db)
    print("\nALL 7 BACKEND PRODUCT SYNC & BULK COGS TESTS PASSED!")


if __name__ == "__main__":
    asyncio.run(run_tests())
