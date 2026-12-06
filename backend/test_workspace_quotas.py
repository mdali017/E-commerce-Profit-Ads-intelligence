import os
import sys
import asyncio
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import httpx
from sqlalchemy import select, delete

from app.main import app
from app.core.database import engine, Base, AsyncSessionLocal
from app.modules.auth.models import User
from app.modules.workspaces.models import Tenant, Membership
from app.modules.superadmin.models import AdminAuditLog
from app.modules.superadmin.migrations import ensure_superadmin_schema
from app.modules.superadmin.seed_admin import seed_super_admin


async def run_workspace_quota_tests():
    print("=" * 72)
    print("STARTING WORKSPACE RBAC & PLAN QUOTA ENFORCEMENT TESTS...")
    print("=" * 72)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_superadmin_schema(engine)

    uid = uuid.uuid4().hex[:6]
    admin_email = f"sa_quota_{uid}@profitpulse.com"
    owner_email = f"owner_quota_{uid}@profitpulse.com"
    op_email = f"op_quota_{uid}@profitpulse.com"
    mkt_email = f"mkt_quota_{uid}@profitpulse.com"
    pw = "StrongPass!123"

    try:
        await seed_super_admin(email=admin_email, password=pw, full_name="Quota Test Admin")

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Signup owner + two team candidates + superadmin login
            a_login = await client.post("/api/v1/auth/login", json={"email": admin_email, "password": pw})
            assert a_login.status_code == 200, a_login.text
            a_headers = {"Authorization": f"Bearer {a_login.json()['access_token']}"}

            o_res = await client.post(
                "/api/v1/auth/signup",
                json={"email": owner_email, "password": pw, "full_name": "Store Owner"},
            )
            assert o_res.status_code == 201, o_res.text
            o_token = o_res.json()["access_token"]
            tenant_id = o_res.json()["active_tenant_id"]
            o_headers = {"Authorization": f"Bearer {o_token}", "X-Tenant-ID": tenant_id}

            op_res = await client.post(
                "/api/v1/auth/signup",
                json={"email": op_email, "password": pw, "full_name": "Ops Staff"},
            )
            assert op_res.status_code == 201
            op_headers = {"Authorization": f"Bearer {op_res.json()['access_token']}", "X-Tenant-ID": tenant_id}

            mkt_res = await client.post(
                "/api/v1/auth/signup",
                json={"email": mkt_email, "password": pw, "full_name": "Ads Marketer"},
            )
            assert mkt_res.status_code == 201

            # 2. Check /workspaces/{id}/usage
            usage_res = await client.get(f"/api/v1/workspaces/{tenant_id}/usage", headers=o_headers)
            assert usage_res.status_code == 200, usage_res.text
            u_json = usage_res.json()
            assert u_json["plan_tier"] == "free"
            assert u_json["limits"]["max_team_members"] == 2
            assert u_json["usage"]["team_members_count"] == 1
            print("1. Workspace Usage Endpoint Verified")

            # 3. Invite 2nd member (Operator) -> OK (2/2 seats)
            inv1 = await client.post(
                f"/api/v1/workspaces/{tenant_id}/members",
                headers=o_headers,
                json={"email": op_email, "role": "operator"},
            )
            assert inv1.status_code == 201, inv1.text
            op_mem_id = inv1.json()["id"]

            # Non-owner/admin Operator cannot update workspace settings -> 403
            op_patch = await client.patch(
                f"/api/v1/workspaces/{tenant_id}",
                headers=op_headers,
                json={"name": "Unauthorized Rename"},
            )
            assert op_patch.status_code == 403

            # Invite 3rd member on FREE plan (max_team_members=2) -> Blocked 403
            inv2_blocked = await client.post(
                f"/api/v1/workspaces/{tenant_id}/members",
                headers=o_headers,
                json={"email": mkt_email, "role": "marketer"},
            )
            assert inv2_blocked.status_code == 403, inv2_blocked.text
            assert "seat limit reached" in inv2_blocked.json()["detail"].lower()
            print("2. Team Member Quota Enforcement (2/2 Blocked) Verified")

            # Upgrade plan to STARTER (max_team_members=5) -> 3rd member now succeeds!
            up_res = await client.patch(
                f"/api/v1/superadmin/tenants/{tenant_id}/plan",
                headers=a_headers,
                json={"plan_tier": "starter", "apply_tier_defaults": True},
            )
            assert up_res.status_code == 200

            inv2_ok = await client.post(
                f"/api/v1/workspaces/{tenant_id}/members",
                headers=o_headers,
                json={"email": mkt_email, "role": "marketer"},
            )
            assert inv2_ok.status_code == 201, inv2_ok.text
            mkt_mem_id = inv2_ok.json()["id"]

            # Role change preserves user payload + remove member works
            role_chg = await client.patch(
                f"/api/v1/workspaces/{tenant_id}/members/{op_mem_id}",
                headers=o_headers,
                json={"role": "admin"},
            )
            assert role_chg.status_code == 200, role_chg.text
            assert role_chg.json()["role"] == "admin"
            assert role_chg.json()["user"]["email"] == op_email

            # Admin cannot promote someone to Owner -> 403
            adm_promote = await client.patch(
                f"/api/v1/workspaces/{tenant_id}/members/{mkt_mem_id}",
                headers=op_headers,
                json={"role": "owner"},
            )
            assert adm_promote.status_code == 403

            del_mem = await client.delete(
                f"/api/v1/workspaces/{tenant_id}/members/{mkt_mem_id}",
                headers=o_headers,
            )
            assert del_mem.status_code == 200
            print("3. Role Update, Owner Escalation Guard & Removal Verified")

            # 4. Enforce max_orders_per_month quota + idempotency retry safety
            lim_res = await client.patch(
                f"/api/v1/superadmin/tenants/{tenant_id}/plan",
                headers=a_headers,
                json={
                    "plan_tier": "free",
                    "apply_tier_defaults": False,
                    "limits": {
                        "max_orders_per_month": 1,
                        "max_team_members": 5,
                        "ai_briefing_enabled": False,
                        "sms_enabled": False,
                        "meta_ads_enabled": False,
                        "courier_sync_enabled": False,
                    },
                },
            )
            assert lim_res.status_code == 200

            ord1 = await client.post(
                "/api/v1/orders/",
                headers=o_headers,
                json={
                    "customer_name": "Quota Test Customer",
                    "customer_phone": "01711223344",
                    "shipping_address": "Dhanmondi, Dhaka",
                    "idempotency_key": f"idem_{uid}_1",
                    "items": [{"product_name": "Test Item", "quantity": 1, "unit_price": 500}],
                },
            )
            assert ord1.status_code == 201, ord1.text

            # Idempotent retry MUST still succeed even at 1/1 quota!
            ord1_retry = await client.post(
                "/api/v1/orders/",
                headers=o_headers,
                json={
                    "customer_name": "Quota Test Customer",
                    "customer_phone": "01711223344",
                    "shipping_address": "Dhanmondi, Dhaka",
                    "idempotency_key": f"idem_{uid}_1",
                    "items": [{"product_name": "Test Item", "quantity": 1, "unit_price": 500}],
                },
            )
            assert ord1_retry.status_code == 201, ord1_retry.text

            # New 2nd order MUST be blocked with 403!
            ord2_blocked = await client.post(
                "/api/v1/orders/",
                headers=o_headers,
                json={
                    "customer_name": "Second Customer",
                    "customer_phone": "01811223344",
                    "shipping_address": "Banani, Dhaka",
                    "items": [{"product_name": "Test Item 2", "quantity": 1, "unit_price": 600}],
                },
            )
            assert ord2_blocked.status_code == 403, ord2_blocked.text
            assert "monthly order quota reached" in ord2_blocked.json()["detail"].lower()
            print("4. Monthly Order Quota & Idempotency Safety Verified")

            # 5. Feature flag enforcement checks
            ai_blocked = await client.post(
                "/api/v1/analytics/ai-briefing",
                headers=o_headers,
                json={"date_range": "last_7_days"},
            )
            assert ai_blocked.status_code == 403

            sms_blocked = await client.post(
                "/api/v1/crm/sms/test-send",
                headers=o_headers,
                json={"recipient_phone": "01711223344", "message": "Hello"},
            )
            assert sms_blocked.status_code == 403

            ads_blocked = await client.post(
                "/api/v1/ads/accounts/connect",
                headers=o_headers,
                json={"account_id": "act_12345", "name": "Test", "access_token": "mock_tok"},
            )
            assert ads_blocked.status_code == 403

            cour_blocked = await client.post(
                "/api/v1/couriers/dispatch",
                headers=o_headers,
                json={"order_id": ord1.json()["id"], "provider": "steadfast"},
            )
            assert cour_blocked.status_code == 403
            print("5. Plan Feature Flags (AI, SMS, Meta Ads, Courier) Enforcement Verified")

            # 6. Create additional workspace + update workspace settings
            new_ws = await client.post(
                "/api/v1/workspaces/",
                headers=o_headers,
                json={"name": f"Second Store {uid}", "currency": "USD", "timezone": "UTC"},
            )
            assert new_ws.status_code == 201, new_ws.text
            new_tid = new_ws.json()["id"]
            upd_ws = await client.patch(
                f"/api/v1/workspaces/{new_tid}",
                headers={"Authorization": f"Bearer {o_token}", "X-Tenant-ID": new_tid},
                json={"date_basis": "delivery_date"},
            )
            assert upd_ws.status_code == 200
            assert upd_ws.json()["date_basis"] == "delivery_date"
            print("6. Additional Workspace Creation & Settings Update Verified")

    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(AdminAuditLog).where(AdminAuditLog.actor_email == admin_email))
            u_res = await db.execute(
                select(User).where(User.email.in_([admin_email, owner_email, op_email, mkt_email]))
            )
            u_ids = [u.id for u in u_res.scalars().all()]
            if u_ids:
                m_res = await db.execute(select(Membership.tenant_id).where(Membership.user_id.in_(u_ids)))
                t_ids = list({r[0] for r in m_res.all()})
                if t_ids:
                    await db.execute(delete(Tenant).where(Tenant.id.in_(t_ids)))
                await db.execute(delete(User).where(User.id.in_(u_ids)))
            await db.commit()

    print("=" * 72)
    print("ALL WORKSPACE & QUOTA ENFORCEMENT TESTS PASSED (6/6)!")
    print("=" * 72)


if __name__ == "__main__":
    asyncio.run(run_workspace_quota_tests())
