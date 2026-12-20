"""
Checks the profit figures against sums worked out by hand.
Always runs on its own temporary SQLite file, never on the database in .env.
"""
import asyncio
import os
import sys
import tempfile
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal as D

_tmp = tempfile.mkdtemp(prefix="profit_test_")
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_tmp.replace(os.sep, '/')}/test.db"
os.environ["DEBUG"] = "false"
for _key in ("UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN", "REDIS_URL", "SMTP_HOST", "RESEND_API_KEY"):
    os.environ[_key] = ""

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import httpx
from fastapi import HTTPException
from sqlalchemy import select

from app.core.config import settings

assert settings.DATABASE_URL.startswith("sqlite"), "Refusing to run: this test only uses a temporary SQLite file"

from app.main import app
from app.common.dates import local_today
from app.core.database import AsyncSessionLocal, Base, engine
from app.modules.ads.connector import MetaMarketingConnector
from app.modules.ads.models import MetaAdAccount, MetaDailyInsight
from app.modules.couriers.service import CourierService
from app.modules.couriers.models import CourierProvider, CourierShipment, ShipmentStatus
from app.modules.finance.migrations import ensure_finance_schema
from app.modules.orders.models import Order

TODAY = local_today()
API = "/api/v1"


class Shop:
    """A fresh workspace with helpers for the few calls these checks need."""

    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def open(self) -> "Shop":
        email = f"profit_{uuid.uuid4().hex[:10]}@example.com"
        res = await self.client.post(
            f"{API}/auth/signup",
            json={"email": email, "password": "Password123!", "full_name": "T", "phone_number": "01700000000"},
        )
        assert res.status_code == 201, res.text
        self.headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
        self.id = (await self.call("GET", "/workspaces/me"))[0]["tenant_id"]
        self.headers["X-Tenant-ID"] = self.id
        return self

    async def call(self, method: str, path: str, expect: int = 0, **kw):
        res = await self.client.request(method, f"{API}{path}", headers=self.headers, **kw)
        assert res.status_code == expect if expect else res.status_code < 300, f"{method} {path}: {res.status_code} {res.text}"
        return res.json()

    async def order(self, price=1000, cost=500, ship=60, pack=10, phone="01711111111", **kw):
        item = {"product_name": "Shirt", "quantity": 1, "unit_price": price, "unit_packaging_cost": pack}
        if cost is not None:
            item["unit_cost_price"] = cost
        return await self.call(
            "POST",
            "/orders/",
            json={
                "customer_name": "C", "customer_phone": phone, "shipping_address": "Dhaka",
                "shipping_fee": ship, "source": "phone_call", "items": [item], **kw,
            },
        )

    async def parcel(self, order, fee=60):
        """Hands the order to Steadfast."""
        async with AsyncSessionLocal() as db:
            cod = D(str(order["total_amount"]))
            row = CourierShipment(
                tenant_id=self.id, order_id=order["id"], provider=CourierProvider.STEADFAST,
                consignment_id=uuid.uuid4().hex, invoice_number=order["order_number"],
                status=ShipmentStatus.IN_TRANSIT, raw_status="pending", recipient_name="C",
                recipient_phone=order["customer_phone"], recipient_address="D",
                cod_amount=cod, delivery_fee=D(fee), cod_fee=(cod / 100).quantize(D("0.01")),
            )
            db.add(row)
            (await db.get(Order, order["id"])).status = "in_courier"
            await db.commit()
            return row.consignment_id

    async def courier_says(self, cid, status, **payload):
        async with AsyncSessionLocal() as db:
            return await CourierService.process_courier_webhook(
                db, CourierProvider.STEADFAST, {"consignment_id": cid, "status": status, **payload}, tenant_id=self.id
            )

    async def connect_courier(self):
        await self.call("POST", "/couriers/credentials", json={
            "provider": "steadfast", "api_key": "mock_key", "secret_key": "mock_secret", "is_default": True,
        })

    async def pnl(self, start=TODAY, end=TODAY, basis="delivery_date"):
        return await self.call("GET", f"/finance/pnl/summary?start_date={start}&end_date={end}&date_basis={basis}")

    async def net(self, **kw):
        return D(str((await self.pnl(**kw))["net_profit"]))


def issue_codes(pnl):
    return {i["code"] for i in pnl["data_quality"]["issues"]}


async def check_parcels(client):
    shop = await Shop(client).open()
    cid = await shop.parcel(await shop.order())
    assert await shop.net() == 0, "a parcel still on the way must not touch profit"
    assert (await shop.pnl())["data_quality"]["in_transit_orders"] == 1
    await shop.courier_says(cid, "delivered")
    assert await shop.net() == D("479.40")  # 1060 - 500 - 60 - 10.60 - 10
    print("OK  delivered parcel: 479.40, parcel on the way: 0")

    shop = await Shop(client).open()
    cid = await shop.parcel(await shop.order())
    await shop.courier_says(cid, "cancelled")  # Steadfast's word for a refused parcel
    p = await shop.pnl()
    assert p["returned_orders_count"] == 1 and D(str(p["net_profit"])) == D("-70"), p  # 60 + 10, no COD fee
    assert "return_fee_missing" in issue_codes(p)
    await shop.courier_says(cid, "cancelled")  # the same message again changes nothing
    assert await shop.net() == D("-70")
    await shop.call("PATCH", f"/workspaces/{shop.id}", json={"default_return_fee": 30})
    p = await shop.pnl()
    assert D(str(p["net_profit"])) == D("-100") and "return_fee_missing" not in issue_codes(p)
    print("OK  returned parcel: -70, and -100 once the 30 return charge is set")

    shop = await Shop(client).open()
    order = await shop.order(price=2000, cost=1000, ship=0, pack=0)
    await shop.courier_says(await shop.parcel(order), "partial_delivered", collected_amount=1000)
    p = await shop.pnl()
    assert D(str(p["net_profit"])) == D("430") and D(str(p["delivered_revenue"])) == 1000  # 1000 - 500 - 60 - 10
    assert "partial_cost_estimated" in issue_codes(p)
    # The owner knows that the piece kept had cost 700
    await shop.call("PATCH", f"/orders/{order['id']}", json={
        "is_partial_delivery": True, "realized_amount": 1000, "realized_cogs": 700, "sync_to_store": False,
    })
    p = await shop.pnl()
    assert D(str(p["net_profit"])) == D("230") and "partial_cost_estimated" not in issue_codes(p)
    k = await shop.call("GET", "/orders/stats/kpis")
    assert [D(str(k[x])) for x in ("total_revenue", "total_cogs", "total_gross_profit")] == [1000, 700, 300], k
    print("OK  partial delivery: 430, and 230 with the real cost of the goods kept")

    shop = await Shop(client).open()
    order = await shop.order(price=2000, cost=1000, ship=0, pack=0)
    await shop.courier_says(await shop.parcel(order), "partial_delivered")
    assert "partial_amount_unknown" in issue_codes(await shop.pnl())
    print("OK  partial delivery without an amount is reported as incomplete")

    shop = await Shop(client).open()
    await shop.parcel(await shop.order())
    parcel_id = (await shop.call("GET", "/couriers/shipments"))[0]["id"]
    await shop.call("POST", f"/couriers/shipments/{parcel_id}/cancel", json={})
    p = await shop.pnl()
    assert D(str(p["net_profit"])) == 0 and (p["cancelled_orders_count"], p["returned_orders_count"]) == (1, 0)
    print("OK  a parcel cancelled by the shop itself costs nothing")


async def check_dates_and_missing_cost(client):
    shop = await Shop(client).open()
    order = await shop.order()
    await shop.courier_says(await shop.parcel(order), "delivered")
    async with AsyncSessionLocal() as db:
        row = await db.get(Order, order["id"])
        row.closed_at = datetime.utcnow() - timedelta(days=60)
        await db.commit()
    await shop.call("PATCH", f"/orders/{order['id']}", json={"internal_notes": "called back", "sync_to_store": False})
    assert await shop.net() == 0, "editing an old order must not move its profit to today"
    past = TODAY - timedelta(days=62)
    assert await shop.net(start=past, end=TODAY) == D("479.40")
    print("OK  a note on an old order leaves its profit on the delivery day")

    # 00:30 in Dhaka is still "yesterday" in UTC
    async with AsyncSessionLocal() as db:
        row = await db.get(Order, order["id"])
        row.closed_at = datetime.combine(TODAY, datetime.min.time()) + timedelta(minutes=30) - timedelta(hours=6)
        await db.commit()
    await shop.call("PATCH", f"/orders/{order['id']}", json={"internal_notes": "x", "sync_to_store": False})
    assert await shop.net() == D("479.40")
    points = await shop.call("GET", f"/finance/pnl/timeseries?start_date={TODAY - timedelta(days=6)}&end_date={TODAY}")
    assert D(str(points[-1]["net_profit"])) == D("479.40") and points[-1]["report_date"] == str(TODAY)
    print("OK  a parcel delivered just after midnight belongs to the new day")

    shop = await Shop(client).open()
    order = await shop.order(cost=None)
    await shop.courier_says(await shop.parcel(order), "delivered")
    p = await shop.pnl()
    assert not p["data_quality"]["is_complete"] and "missing_cost" in issue_codes(p)
    products = await shop.call("GET", f"/finance/pnl/by-product?start_date={TODAY}&end_date={TODAY}")
    assert products[0]["product_id"] is None and products[0]["units_sold"] == 1
    print("OK  a product without a buying price is reported, not hidden")


async def check_expenses(client):
    shop = await Shop(client).open()
    assert await shop.net() == 0
    expense = {"is_recurring": False, "recurrence_period": "one_time", "expense_date": str(TODAY)}
    await shop.call("POST", "/finance/expenses", json={"title": "Influencer", "category": "marketing_other", "amount": 1000, **expense})
    p = await shop.pnl()
    assert D(str(p["net_profit"])) == -1000 and D(str(p["ad_spend"])) == 1000 and D(str(p["operating_expenses"])) == 0
    await shop.call("POST", "/finance/expenses", json={
        "title": "Rent", "category": "rent", "amount": 30000, "expense_date": str(TODAY),
        "is_recurring": True, "recurrence_period": "monthly",
    })
    assert await shop.net() == -2000
    later = TODAY + timedelta(days=5)
    listed = await shop.call("GET", f"/finance/expenses?start_date={later}&end_date={later}")
    assert [e["title"] for e in listed] == ["Rent"], "a running rent stays visible after its first day"
    old = TODAY - timedelta(days=90)
    assert await shop.net(start=old, end=old + timedelta(days=29)) == 0
    print("OK  influencer cost is counted once, rent starts on its own date, new costs show at once")


async def check_chart_matches_card(client):
    shop = await Shop(client).open()
    await shop.courier_says(await shop.parcel(await shop.order(payment_method="bkash")), "delivered")
    await shop.courier_says(await shop.parcel(await shop.order(phone="01722222222", source="whatsapp")), "cancelled")
    await shop.call("POST", "/finance/expenses", json={
        "title": "Salary", "category": "salary", "amount": 10000, "expense_date": str(TODAY - timedelta(days=3)),
        "is_recurring": True, "recurrence_period": "monthly",
    })
    start = TODAY - timedelta(days=6)
    for basis in ("delivery_date", "order_date"):
        p = await shop.pnl(start=start, basis=basis)
        days = await shop.call("GET", f"/finance/pnl/timeseries?start_date={start}&end_date={TODAY}&date_basis={basis}")
        gap = abs(sum(D(str(d["net_profit"])) for d in days) - D(str(p["net_profit"])))
        assert gap <= D("0.05"), (basis, gap)  # daily figures are rounded one by one
        assert D(str(p["delivered_revenue"])) - D(str(p["total_expenses"])) == D(str(p["net_profit"]))
    view = await shop.call("GET", "/analytics/overview?date_range=last_7_days")
    p = await shop.pnl(start=start)
    k = view["kpis"]
    assert D(str(k["net_profit"])) == D(str(p["net_profit"]))
    assert D(str(k["delivered_revenue"])) - D(str(k["total_expenses"])) == D(str(k["net_profit"]))
    parts = ("product_cost", "courier_cost", "packaging_cost", "gateway_fees", "total_ad_spend", "total_opex")
    assert sum(D(str(k[x])) for x in parts) == D(str(k["total_expenses"]))
    assert (k["delivered_orders"], k["returned_orders"]) == (1, 1)
    assert view["daily_trends"][-1]["report_date"] == str(TODAY) and "is_profitable" in view["daily_trends"][-1]
    assert view["data_quality"]["is_complete"] is False
    sold, came_back = view["revenue_by_source"]
    assert D(str(sold["total_revenue"])) == D(str(k["delivered_revenue"]))
    assert (came_back["source"], came_back["order_count"], came_back["returned_count"]) == ("whatsapp", 0, 1)
    assert D(str(came_back["total_revenue"])) == 0
    print("OK  dashboard, P&L and daily chart agree; sales - expenses = net profit")


async def check_import(client):
    shop = await Shop(client).open()
    await shop.connect_courier()
    known = await shop.order()
    by_phone = await shop.order(price=900, phone="+880 1733-333333", ship=100)
    for i in (1, 2):  # two identical waiting orders: too ambiguous to link
        await shop.order(price=700, phone="01744444444", ship=0)
    day = TODAY - timedelta(days=2)
    rows = [
        {"consignment_id": "A1", "invoice_number": known["order_number"], "recipient_phone": "01711111111",
         "cod_amount": 1060, "delivery_fee": 60, "raw_status": "delivered", "delivery_date": f"{day}T23:30:00"},
        {"consignment_id": "A2", "recipient_phone": "01733333333", "cod_amount": 1000, "delivery_fee": 60,
         "raw_status": "delivered", "delivery_date": str(day)},
        {"consignment_id": "A3", "recipient_phone": "01744444444", "cod_amount": 700, "delivery_fee": 60, "raw_status": "delivered"},
    ]
    first = await shop.call("POST", "/couriers/sync/import", json={"provider": "steadfast", "rows": rows})
    assert first["imported_count"] == 3, first
    for o in (known, by_phone):
        got = await shop.call("GET", f"/orders/{o['id']}")
        assert got["status"] == "delivered" and got["payment_status"] == "paid", got
    p = await shop.pnl(start=day, end=day)
    assert p["delivered_orders_count"] == 2, "the file's own delivery date (Bangladesh time) decides the day"
    orders = await shop.call("GET", "/orders/?limit=100")
    assert len(orders) == 5 and sum(o["status"] == "pending" for o in orders) == 2
    before = await shop.net(start=day, end=TODAY)
    await shop.call("POST", "/couriers/sync/import", json={"provider": "steadfast", "rows": rows})
    assert await shop.net(start=day, end=TODAY) == before, "importing the same file twice must change nothing"
    print("OK  Excel import closes existing orders on the real day, links phone orders, and can be repeated")


async def check_coupon(client):
    shop = await Shop(client).open()

    async def ingest(**extra):
        payload = {"id": uuid.uuid4().int % 10**8, "status": "processing", "payment_method": "cod",
                   "billing": {"first_name": "A", "phone": "01755555555", "address_1": "x", "city": "Dhaka"}, **extra}
        from app.modules.orders.woocommerce import WooCommerceConnector
        async with AsyncSessionLocal() as db:
            return await WooCommerceConnector.ingest_webhook_order(db, shop.id, payload)

    o = await ingest(total="960.00", shipping_total="60.00", discount_total="100.00",
                     line_items=[{"name": "S", "quantity": 2, "price": 450, "subtotal": "1000.00", "total": "900.00"}])
    assert (o.subtotal, o.discount_amount, o.total_amount) == (1000, 100, 960)
    o = await ingest(total="960.00", shipping_total="60.00", discount_total="100.00",
                     line_items=[{"name": "S", "quantity": 2, "price": 450}])
    assert o.total_amount == 960
    o = await ingest(total="1110.00", shipping_total="60.00", discount_total="0.00",
                     line_items=[{"name": "S", "quantity": 1, "price": 1000, "subtotal": "1000.00"}])
    assert o.total_amount == 1110  # 50 of extra fee
    print("OK  coupon and fee orders match the amount the customer pays")


async def check_phone_orders(client, monkey):
    shop = await Shop(client).open()
    await shop.call("POST", "/ads/accounts/connect", json={
        "account_id": "act_1234567", "name": "Main", "currency": "BDT", "access_token": "real_token", "is_primary": True,
    })
    perf = {c["campaign_id"]: c for c in await shop.call("GET", "/ads/performance?date_range=last_30d")}
    assert set(perf) == {"C1", "C2"}

    tagged = await shop.order(attribution={"campaign_id": "C1", "utm_campaign": "Eid", "attribution_confidence": "fcommerce_manual"})
    untagged = await shop.order(phone="01766666666")
    for o in (tagged, untagged):
        await shop.courier_says(await shop.parcel(o), "delivered")

    perf = {c["campaign_id"]: c for c in await shop.call("GET", "/ads/performance?date_range=last_30d")}
    assert perf["C1"]["delivered_orders_count"] == 1, "'Eid' must not also count for 'Eid Panjabi'"
    assert perf["C2"]["delivered_orders_count"] == 0
    unknown = await shop.call("GET", "/ads/unattributed-orders")
    assert unknown["count"] == 1 and unknown["orders"][0]["id"] == untagged["id"]
    assert unknown["delivered_count"] == 1 and D(str(unknown["delivered_revenue"])) == 1060
    view = await shop.call("GET", "/analytics/overview?date_range=last_7_days")
    c2 = next(c for c in view["bleeding_campaigns"] if c["campaign_id"] == "C2")
    assert c2["severity"] == "warning", "untagged deliveries may be its own, so no 'pause it now'"

    await shop.call("PUT", f"/orders/{untagged['id']}/campaign", json={"campaign_id": "C2"})
    await shop.call("PUT", f"/orders/{untagged['id']}/campaign", json={"campaign_id": "nope"}, expect=404)
    perf = {c["campaign_id"]: c for c in await shop.call("GET", "/ads/performance?date_range=last_30d")}
    assert perf["C2"]["delivered_orders_count"] == 1
    assert (await shop.call("GET", "/ads/unattributed-orders"))["count"] == 0
    await shop.call("PUT", f"/orders/{untagged['id']}/campaign", json={"campaign_id": None})
    assert (await shop.call("GET", "/ads/unattributed-orders"))["count"] == 1
    print("OK  phone orders: choose a campaign, change it, or leave it under 'unknown'")

    first = await shop.order(phone="+8801777777777")
    found = await shop.call("GET", "/orders/possible-duplicates", params={"phone": "01777-777777"})
    assert [f["order_number"] for f in found] == [first["order_number"]]
    second = await shop.order(phone="01777777777")
    listed = {o["id"]: o for o in await shop.call("GET", "/orders/?limit=100")}
    assert listed[second["id"]]["possible_duplicate_of"] == first["order_number"]
    assert listed[tagged["id"]]["possible_duplicate_of"] is None
    await shop.call("PATCH", f"/orders/{second['id']}/status", json={"status": "cancelled"})
    listed = {o["id"]: o for o in await shop.call("GET", "/orders/?limit=100")}
    assert listed[first["id"]]["possible_duplicate_of"] is None
    print("OK  same phone typed twice is pointed out, however the number is written")


async def check_ad_spend(client, monkey):
    monkey["currency"] = "USD"
    shop = await Shop(client).open()
    await shop.call("POST", "/ads/accounts/connect", json={
        "account_id": "act_7654321", "name": "Dollar", "currency": "BDT", "access_token": "real_token", "is_primary": True,
    })
    p = await shop.pnl()
    usd = sum(r["spend"] for r in monkey["rows"])
    assert D(str(p["ad_spend"])) == usd * 120 and "usd_rate_missing" in issue_codes(p), "Meta's own currency wins"
    await shop.call("PATCH", f"/workspaces/{shop.id}", json={"usd_rate": 125})
    p = await shop.pnl()
    assert D(str(p["ad_spend"])) == usd * 125 and "usd_rate_missing" not in issue_codes(p)
    await shop.call("PATCH", f"/workspaces/{shop.id}", json={"usd_rate": 130})
    assert D(str((await shop.pnl())["ad_spend"])) == usd * 125, "spend already counted keeps its rate"
    await shop.call("PATCH", f"/workspaces/{shop.id}", json={"usd_rate": 130, "apply_usd_rate_to_past": True})
    assert D(str((await shop.pnl())["ad_spend"])) == usd * 130
    print("OK  dollar spend uses the owner's rate; a new rate does not rewrite old days unless asked")

    # Background refresh: untouched while fresh, reads a longer window after a gap, records failures
    from app.modules.ads import tasks

    async def account(**values):
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(MetaAdAccount).where(MetaAdAccount.tenant_id == shop.id))).scalar_one()
            for k, v in values.items():
                setattr(row, k, v)
            await db.commit()
            return row.last_synced_at, row.last_sync_error

    monkey["windows"].clear()
    await tasks.refresh_stale_ad_accounts()
    assert monkey["windows"] == []
    await account(last_synced_at=datetime.utcnow() - timedelta(days=20))
    await tasks.refresh_stale_ad_accounts()
    since, until = monkey["windows"][-1]
    assert until == TODAY and (TODAY - since).days >= 20
    old = datetime.utcnow() - timedelta(hours=7)
    await account(last_synced_at=old)
    monkey["fail"] = True
    await tasks.refresh_stale_ad_accounts()
    synced_at, error = await account()
    assert synced_at == old and "expired" in error
    res = await shop.client.post(f"{API}/ads/sync/daily-insights", headers=shop.headers)
    assert res.status_code == 502 and "expired" in res.text, "a failed sync must not look like a success"
    await shop.call("PATCH", f"/workspaces/{shop.id}", json={"default_return_fee": 0})  # clears the cached figure
    assert "ads_stale" in issue_codes(await shop.pnl())
    monkey["fail"] = False
    await tasks.refresh_stale_ad_accounts()
    assert (await account())[1] is None
    print("OK  ad spend refreshes by itself, catches up after a gap, and says so when it fails")


async def check_cards_match_tables(client):
    """The cards on the ads, orders, courier and product pages against the rows below them."""
    shop = await Shop(client).open()
    await shop.courier_says(await shop.parcel(await shop.order()), "delivered")
    await shop.courier_says(await shop.parcel(await shop.order()), "delivered")
    await shop.courier_says(await shop.parcel(await shop.order()), "cancelled")
    await shop.parcel(await shop.order())  # still on the way: no charge and no outcome yet
    await shop.order()  # not sent yet
    await shop.call("PATCH", f"/workspaces/{shop.id}", json={"default_return_fee": 30})
    courier = await shop.call("GET", "/couriers/kpis")
    orders = await shop.call("GET", "/orders/stats/kpis")
    report = await shop.call("GET", "/couriers/analytics/cost-analysis?days=30")
    # 2 x (60 + 10.60 COD) + a return of 60 + 30
    assert D(str(courier["total_courier_charges"])) == D("231.20"), courier
    assert D(str(report["total_courier_cost"])) == D("231.20"), report
    assert D(str((await shop.pnl())["courier_charges"])) == D("231.20")
    assert courier["delivery_success_rate"] == orders["delivery_rate_percent"] == 66.67
    assert courier["return_rate"] == orders["return_rate_percent"] == 33.33

    seen, page = [], 1
    while True:
        got = await shop.call("GET", f"/orders/paginated?page={page}&page_size=5")
        seen += [o["id"] for o in got["items"]]
        if page == got["total_pages"]:
            break
        page += 1
    assert len(seen) == len(set(seen)) == got["total"] == orders["total_orders"] == 5
    for _ in range(2):
        await shop.order()
    got = await shop.call("GET", "/orders/paginated?page=9&page_size=5")
    assert (got["page"], got["total_pages"], len(got["items"])) == (2, 2, 2)  # past the end: the last page
    got = await shop.call("GET", "/orders/paginated?status=delivered&page_size=5")
    assert got["total"] == orders["delivered_orders"] == 2

    prices = [(1200, 1200, 0), (1200, 1195, 10), (1200, 700, 10), (1200, None, 0), (1200, 0, 0), (0, 500, 0)]
    for i, (price, cost, pack) in enumerate(prices):
        await shop.call("POST", "/products/", json={
            "name": "Bedsheet", "sku": f"S{i}", "category": f"Cat {i % 2}",
            "regular_price": price, "cost_price": cost, "packaging_cost": pack,
        })
    stats = await shop.call("GET", "/products/stats/cost-coverage")
    assert (stats["total_products"], stats["products_with_cost"], stats["products_without_profit"]) == (6, 4, 2), stats
    got = await shop.call("GET", "/products/paginated?no_profit=true&page_size=5")
    assert {p["sku"] for p in got["items"]} == {"S0", "S1"} and got["categories"] == ["Cat 0", "Cat 1"]
    first, second = [await shop.call("GET", f"/products/paginated?page={n}&page_size=5") for n in (1, 2)]
    assert len({p["id"] for p in first["items"] + second["items"]}) == first["total"] == 6  # same name, no repeats
    print("OK  cards equal their tables; every order and product can be reached page by page")


async def check_paging():
    """Meta answers in pages; every page counts, and one sale is not counted under two names."""
    pages = {
        None: {"data": [{"n": 1}], "paging": {"next": "x", "cursors": {"after": "p2"}}},
        "p2": {"data": [{"n": 2}], "paging": {"cursors": {"after": "p3"}}},
    }

    class FakeClient:
        async def get(self, url, params):
            return httpx.Response(200, json=pages[params.get("after")])

    import app.modules.ads.connector as connector
    original, connector.get_http_client = connector.get_http_client, lambda: FakeClient()
    try:
        assert len(await MetaMarketingConnector._get_all_pages("u", {}, "rows")) == 2
    finally:
        connector.get_http_client = original
    both = [{"action_type": "purchase", "value": "3"}, {"action_type": "omni_purchase", "value": "3"}]
    assert MetaMarketingConnector._parse_actions_summary({"actions": both, "action_values": both}) == (3, D("3"))
    print("OK  all pages of Meta data are read, purchases are counted once")


def fake_meta() -> dict:
    """Replaces the calls to Facebook with fixed answers."""
    state = {"currency": "BDT", "fail": False, "windows": []}
    base = {"impressions": 1000, "clicks": 50, "cpc": D("1"), "cpm": D("1"), "ctr": 5.0,
            "meta_reported_purchases": 1, "meta_reported_conversion_value": D("100"), "meta_claimed_roas": 1.0}
    state["rows"] = [
        {"campaign_id": "C1", "campaign_name": "Eid", "report_date": TODAY, "spend": D("1500"), **base},
        {"campaign_id": "C2", "campaign_name": "Eid Panjabi", "report_date": TODAY, "spend": D("1200"), **base},
    ]

    async def campaigns(account_id, token):
        return [{"campaign_id": "C1", "name": "Eid"}, {"campaign_id": "C2", "name": "Eid Panjabi"}]

    async def insights(account_id, token, date_preset="last_30d", since=None, until=None):
        if state["fail"]:
            raise HTTPException(status_code=400, detail="Access token expired")
        state["windows"].append((since, until))
        return state["rows"]

    async def currency(account_id, token):
        return state["currency"]

    MetaMarketingConnector.fetch_campaigns = campaigns
    MetaMarketingConnector.fetch_insights = insights
    MetaMarketingConnector.fetch_account_currency = currency
    return state


async def main():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_finance_schema(engine)
    await ensure_finance_schema(engine)  # safe to run on every start
    await check_paging()
    monkey = fake_meta()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        await check_parcels(client)
        await check_dates_and_missing_cost(client)
        await check_expenses(client)
        await check_chart_matches_card(client)
        await check_cards_match_tables(client)
        await check_import(client)
        await check_coupon(client)
        await check_phone_orders(client, monkey)
        await check_ad_spend(client, monkey)
    await engine.dispose()
    print("\nALL PROFIT ACCURACY CHECKS PASSED")


if __name__ == "__main__":
    asyncio.run(main())
