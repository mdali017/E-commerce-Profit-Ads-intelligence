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
from app.modules.workspaces.models import Tenant
from app.modules.superadmin.models import AdminAuditLog, PlatformAnnouncement
from app.modules.superadmin.migrations import ensure_superadmin_schema
from app.modules.superadmin.seed_admin import seed_super_admin


async def run_superadmin_tests():
    print("=" * 72)
    print("STARTING SUPER ADMIN LAYER VERIFICATION SUITE...")
    print("=" * 72)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_superadmin_schema(engine)
    await ensure_superadmin_schema(engine)
    print("1. Schema Migration Idempotency Verified (ensure_superadmin_schema x2 OK)")

    uid = uuid.uuid4().hex[:6]
    admin_email = f"superadmin_test_{uid}@profitpulse.com"
    admin_pass = "SuperAdminPass!123"
    merchant_email = f"merchant_test_{uid}@profitpulse.com"
    merchant_pass = "MerchantPass!123"
    created_announcement_id = None

    try:
        # 2. Seed Super Admin via CLI helper (create + idempotent promote)
        await seed_super_admin(email=admin_email, password=admin_pass, full_name="Test Super Admin")
        await seed_super_admin(email=admin_email, password=admin_pass, full_name="Test Super Admin")
        print(f"2. CLI Super Admin Seed Idempotency Verified ({admin_email})")

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 3. Normal merchant signup + RBAC isolation check
            m_signup = await client.post(
                "/api/v1/auth/signup",
                json={
                    "email": merchant_email,
                    "password": merchant_pass,
                    "full_name": "Merchant Owner",
                    "phone_number": "01711223344",
                },
            )
            assert m_signup.status_code == 201, m_signup.text
            m_data = m_signup.json()
            assert m_data["user"]["is_superuser"] is False
            m_token = m_data["access_token"]
            m_tenant_id = m_data["active_tenant_id"]
            m_headers = {"Authorization": f"Bearer {m_token}", "X-Tenant-ID": m_tenant_id}

            # Merchant MUST NOT access any /superadmin endpoint
            for ep in ["/api/v1/superadmin/overview", "/api/v1/superadmin/tenants", "/api/v1/superadmin/users"]:
                forbidden_res = await client.get(ep, headers=m_headers)
                assert forbidden_res.status_code == 403, f"Expected 403 on {ep}, got {forbidden_res.status_code}"
            print("3. Normal User Blocked from Super Admin Endpoints (403 Forbidden OK)")

            # 4. Super Admin login & Overview
            a_login = await client.post(
                "/api/v1/auth/login",
                json={"email": admin_email, "password": admin_pass},
            )
            assert a_login.status_code == 200, a_login.text
            a_data = a_login.json()
            assert a_data["user"]["is_superuser"] is True
            a_token = a_data["access_token"]
            admin_id = a_data["user"]["id"]
            a_headers = {"Authorization": f"Bearer {a_token}"}

            ov_res = await client.get("/api/v1/superadmin/overview", headers=a_headers)
            assert ov_res.status_code == 200, ov_res.text
            ov = ov_res.json()
            assert ov["total_tenants"] >= 2
            assert ov["superusers_count"] >= 1
            assert len(ov["daily_trend"]) == 14
            print("4. Platform Overview KPIs & 14-Day Trend Verified")

            # 5. Tenants List & Deep-Dive Detail
            t_list = await client.get(
                f"/api/v1/superadmin/tenants?search={merchant_email}",
                headers=a_headers,
            )
            assert t_list.status_code == 200, t_list.text
            assert any(t["id"] == m_tenant_id for t in t_list.json()["items"])

            t_det = await client.get(
                f"/api/v1/superadmin/tenants/{m_tenant_id}",
                headers=a_headers,
            )
            assert t_det.status_code == 200, t_det.text
            assert t_det.json()["plan_tier"] == "free"
            assert t_det.json()["status"] == "active"
            print("5. Tenant Directory Search & Deep-Dive Inspection Verified")

            # 6. Plan Tier Governance
            plan_res = await client.patch(
                f"/api/v1/superadmin/tenants/{m_tenant_id}/plan",
                headers=a_headers,
                json={
                    "plan_tier": "growth",
                    "apply_tier_defaults": True,
                    "limits": {"max_orders_per_month": 15000},
                },
            )
            assert plan_res.status_code == 200, plan_res.text
            assert plan_res.json()["plan_tier"] == "growth"
            assert plan_res.json()["limits"]["max_orders_per_month"] == 15000
            print("6. Plan Tier & Custom Limits Update Verified")

            # 7. Workspace Suspension Enforcement & Read-Only Support Impersonation
            susp_res = await client.patch(
                f"/api/v1/superadmin/tenants/{m_tenant_id}/status",
                headers=a_headers,
                json={"status": "suspended", "reason": "Billing overdue test"},
            )
            assert susp_res.status_code == 200, susp_res.text
            assert susp_res.json()["status"] == "suspended"

            # Merchant should now receive 403 on workspace APIs
            blocked_orders = await client.get("/api/v1/orders/", headers=m_headers)
            assert blocked_orders.status_code == 403, f"Expected 403 for suspended tenant, got {blocked_orders.status_code}"

            # Super Admin starts Read-Only Impersonation (works even while workspace is suspended!)
            imp_res = await client.post(
                f"/api/v1/superadmin/tenants/{m_tenant_id}/impersonate",
                headers=a_headers,
            )
            assert imp_res.status_code == 200, imp_res.text
            imp_data = imp_res.json()
            assert imp_data["read_only"] is True
            imp_token = imp_data["access_token"]
            imp_headers = {"Authorization": f"Bearer {imp_token}", "X-Tenant-ID": m_tenant_id}

            # Verify /auth/me & /workspaces/me with impersonation token
            me_imp = await client.get("/api/v1/auth/me", headers=imp_headers)
            assert me_imp.status_code == 200, me_imp.text
            assert me_imp.json()["impersonation"]["active"] is True
            assert me_imp.json()["impersonation"]["tenant_id"] == m_tenant_id

            ws_imp = await client.get("/api/v1/workspaces/me", headers=imp_headers)
            assert ws_imp.status_code == 200, ws_imp.text
            assert ws_imp.json()[0]["tenant_id"] == m_tenant_id

            # Read endpoints MUST succeed
            read_orders = await client.get("/api/v1/orders/", headers=imp_headers)
            assert read_orders.status_code == 200, read_orders.text

            # Mutating endpoints MUST be blocked with 403
            write_prod = await client.post(
                "/api/v1/products/",
                headers=imp_headers,
                json={"name": "Should Fail", "regular_price": 500},
            )
            assert write_prod.status_code == 403, f"Expected 403 on write during impersonation, got {write_prod.status_code}"

            # Superadmin endpoints MUST be blocked while holding an impersonation token
            sa_while_imp = await client.get("/api/v1/superadmin/overview", headers=imp_headers)
            assert sa_while_imp.status_code == 403
            print("7. Suspension Enforcement & Read-Only Support Impersonation Verified")

            # Reactivate workspace
            react_res = await client.patch(
                f"/api/v1/superadmin/tenants/{m_tenant_id}/status",
                headers=a_headers,
                json={"status": "active", "reason": "Resolved"},
            )
            assert react_res.status_code == 200
            assert (await client.get("/api/v1/orders/", headers=m_headers)).status_code == 200

            # 8. User Governance & Self-Lockout Prevention
            u_list = await client.get(
                f"/api/v1/superadmin/users?search={merchant_email}",
                headers=a_headers,
            )
            assert u_list.status_code == 200, u_list.text
            merchant_user_id = u_list.json()["items"][0]["id"]

            # Self-deactivation and self-demotion must fail with 400
            assert (
                await client.patch(
                    f"/api/v1/superadmin/users/{admin_id}/status",
                    headers=a_headers,
                    json={"is_active": False},
                )
            ).status_code == 400
            assert (
                await client.patch(
                    f"/api/v1/superadmin/users/{admin_id}/superuser",
                    headers=a_headers,
                    json={"is_superuser": False},
                )
            ).status_code == 400

            # Deactivate & reactivate merchant
            deact = await client.patch(
                f"/api/v1/superadmin/users/{merchant_user_id}/status",
                headers=a_headers,
                json={"is_active": False, "reason": "Test ban"},
            )
            assert deact.status_code == 200 and deact.json()["is_active"] is False
            assert (await client.get("/api/v1/auth/me", headers=m_headers)).status_code == 401

            react_u = await client.patch(
                f"/api/v1/superadmin/users/{merchant_user_id}/status",
                headers=a_headers,
                json={"is_active": True, "reason": "Test unban"},
            )
            assert react_u.status_code == 200 and react_u.json()["is_active"] is True
            print("8. User Moderation & Self-Lockout Protection Verified")

            # 9. System Health & Ops Triggers
            sys_res = await client.get("/api/v1/superadmin/system/health", headers=a_headers)
            assert sys_res.status_code == 200, sys_res.text
            assert sys_res.json()["database_status"] == "connected"

            sync_res = await client.post(
                "/api/v1/superadmin/system/courier-sync",
                headers=a_headers,
                json={"sync_type": "pathao_refresh"},
            )
            assert sync_res.status_code == 200, sync_res.text
            assert sync_res.json()["status"] == "completed"
            print("9. System Health & Ops Sync Trigger Verified")

            # 10. Announcements & Audit Logs
            ann_res = await client.post(
                "/api/v1/superadmin/announcements",
                headers=a_headers,
                json={
                    "title": f"Test Notice {uid}",
                    "message": "Scheduled maintenance tonight at 2 AM BST.",
                    "severity": "warning",
                    "is_active": True,
                },
            )
            assert ann_res.status_code == 201, ann_res.text
            created_announcement_id = ann_res.json()["id"]

            active_anns = await client.get("/api/v1/platform/announcements/active", headers=m_headers)
            assert active_anns.status_code == 200, active_anns.text
            assert any(a["id"] == created_announcement_id for a in active_anns.json())

            logs_res = await client.get("/api/v1/superadmin/audit-logs?limit=25", headers=a_headers)
            assert logs_res.status_code == 200, logs_res.text
            actions = {item["action"] for item in logs_res.json()["items"]}
            assert "TENANT_PLAN_UPDATED" in actions
            assert "TENANT_STATUS_UPDATED" in actions
            assert "IMPERSONATION_STARTED" in actions
            assert "USER_STATUS_UPDATED" in actions
            assert "SYSTEM_JOB_TRIGGERED" in actions
            assert "ANNOUNCEMENT_CREATED" in actions
            print("10. Platform Announcements & Immutable Audit Logs Verified")

            # Clean up announcement via API
            del_ann = await client.delete(
                f"/api/v1/superadmin/announcements/{created_announcement_id}",
                headers=a_headers,
            )
            assert del_ann.status_code == 200
            created_announcement_id = None

    finally:
        # Clean up synthetic test data
        async with AsyncSessionLocal() as db:
            if created_announcement_id:
                await db.execute(
                    delete(PlatformAnnouncement).where(PlatformAnnouncement.id == created_announcement_id)
                )
            await db.execute(
                delete(AdminAuditLog).where(AdminAuditLog.actor_email == admin_email)
            )
            u_res = await db.execute(
                select(User).where(User.email.in_([admin_email, merchant_email]))
            )
            test_users = u_res.scalars().all()
            test_user_ids = [u.id for u in test_users]
            if test_user_ids:
                # Find workspaces owned solely by test users
                from app.modules.workspaces.models import Membership
                m_res = await db.execute(select(Membership.tenant_id).where(Membership.user_id.in_(test_user_ids)))
                t_ids = list({r[0] for r in m_res.all()})
                if t_ids:
                    await db.execute(delete(Tenant).where(Tenant.id.in_(t_ids)))
                await db.execute(delete(User).where(User.id.in_(test_user_ids)))
            await db.commit()

    print("=" * 72)
    print("ALL SUPER ADMIN BACKEND TESTS PASSED (10/10)!")
    print("=" * 72)


if __name__ == "__main__":
    asyncio.run(run_superadmin_tests())
