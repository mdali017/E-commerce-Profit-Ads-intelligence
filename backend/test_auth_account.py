import os
import sys
import asyncio
import uuid
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import httpx
from sqlalchemy import delete, select, update

from app.main import app
from app.core.config import settings
from app.core.database import AsyncSessionLocal, Base, engine
from app.modules.auth.models import PasswordResetToken, User
from app.modules.superadmin.migrations import ensure_superadmin_schema
from app.modules.superadmin.models import AdminAuditLog
from app.modules.superadmin.seed_admin import seed_super_admin
from app.modules.workspaces.models import Membership, Tenant


async def run_auth_account_tests():
    print("=" * 72)
    print("STARTING USER PROFILE, CHANGE PASSWORD & RESET PASSWORD TESTS...")
    print("=" * 72)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_superadmin_schema(engine)

    uid = uuid.uuid4().hex[:6]
    user_email = f"merchant_auth_{uid}@profitpulse.com"
    admin_email = f"sa_auth_{uid}@profitpulse.com"
    pw1 = "InitialPass!123"
    pw2 = "RotatedPass!456"
    pw3 = "RecoveredPass!789"

    orig_env = settings.ENVIRONMENT
    orig_debug = settings.DEBUG

    try:
        await seed_super_admin(email=admin_email, password=pw1, full_name="Auth Test Admin")

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Signup, normalized case-insensitive login, and /auth/me
            s_res = await client.post(
                "/api/v1/auth/signup",
                json={
                    "email": user_email,
                    "password": pw1,
                    "full_name": "Rahim Ahmed",
                    "phone_number": "01711001122",
                },
            )
            assert s_res.status_code == 201, s_res.text
            tenant_id = s_res.json()["active_tenant_id"]

            login_mixed = await client.post(
                "/api/v1/auth/login",
                json={"email": user_email.upper(), "password": pw1},
            )
            assert login_mixed.status_code == 200, login_mixed.text
            token = login_mixed.json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            me_res = await client.get("/api/v1/auth/me", headers=headers)
            assert me_res.status_code == 200, me_res.text
            assert me_res.json()["full_name"] == "Rahim Ahmed"
            assert me_res.json()["impersonation"] is None
            print("1. Case-Insensitive Login & /auth/me Verified")

            # 2. Profile update & empty full_name guard
            bad_prof = await client.patch(
                "/api/v1/auth/profile",
                headers=headers,
                json={"full_name": "   "},
            )
            assert bad_prof.status_code == 400

            upd_prof = await client.patch(
                "/api/v1/auth/profile",
                headers=headers,
                json={"full_name": "Rahim Uddin", "phone_number": "01899887766"},
            )
            assert upd_prof.status_code == 200, upd_prof.text
            assert upd_prof.json()["full_name"] == "Rahim Uddin"
            assert upd_prof.json()["phone_number"] == "01899887766"
            print("2. User Profile Update & Validation Verified")

            # 3. Change password validations + impersonation read-only guard
            wrong_cur = await client.post(
                "/api/v1/auth/change-password",
                headers=headers,
                json={"current_password": "WrongPassword!", "new_password": pw2},
            )
            assert wrong_cur.status_code == 400

            short_new = await client.post(
                "/api/v1/auth/change-password",
                headers=headers,
                json={"current_password": pw1, "new_password": "short"},
            )
            assert short_new.status_code == 422

            same_pw = await client.post(
                "/api/v1/auth/change-password",
                headers=headers,
                json={"current_password": pw1, "new_password": pw1},
            )
            assert same_pw.status_code == 400

            ok_pw = await client.post(
                "/api/v1/auth/change-password",
                headers=headers,
                json={"current_password": pw1, "new_password": pw2},
            )
            assert ok_pw.status_code == 200, ok_pw.text

            # Verify old password fails and new password succeeds
            assert (
                await client.post("/api/v1/auth/login", json={"email": user_email, "password": pw1})
            ).status_code == 401
            assert (
                await client.post("/api/v1/auth/login", json={"email": user_email, "password": pw2})
            ).status_code == 200

            # Impersonation guard blocks profile/password mutations
            sa_login = await client.post("/api/v1/auth/login", json={"email": admin_email, "password": pw1})
            sa_headers = {"Authorization": f"Bearer {sa_login.json()['access_token']}"}
            imp_res = await client.post(
                f"/api/v1/superadmin/tenants/{tenant_id}/impersonate",
                headers=sa_headers,
                json={"reason": "Support check"},
            )
            assert imp_res.status_code == 200, imp_res.text
            imp_headers = {"Authorization": f"Bearer {imp_res.json()['access_token']}"}

            assert (
                await client.patch("/api/v1/auth/profile", headers=imp_headers, json={"full_name": "Hacked"})
            ).status_code == 403
            assert (
                await client.post(
                    "/api/v1/auth/change-password",
                    headers=imp_headers,
                    json={"current_password": pw1, "new_password": pw3},
                )
            ).status_code == 403
            print("3. Change Password Validation & Impersonation Read-Only Guard Verified")

            # 4. Forgot password anti-enumeration, production secrecy & token hashing
            unknown_fp = await client.post(
                "/api/v1/auth/forgot-password",
                json={"email": f"missing_{uid}@profitpulse.com"},
            )
            assert unknown_fp.status_code == 200
            assert unknown_fp.json()["dev_reset_token"] is None

            settings.ENVIRONMENT = "production"
            prod_fp = await client.post("/api/v1/auth/forgot-password", json={"email": user_email})
            assert prod_fp.status_code == 200
            assert prod_fp.json()["dev_reset_token"] is None
            assert prod_fp.json()["dev_reset_url"] is None
            settings.ENVIRONMENT = "development"
            settings.DEBUG = True

            fp1 = await client.post("/api/v1/auth/forgot-password", json={"email": user_email})
            assert fp1.status_code == 200, fp1.text
            token1 = fp1.json()["dev_reset_token"]
            assert token1 and len(token1) > 20

            # Requesting a 2nd token invalidates token1 and stores only SHA-256 hash in DB
            fp2 = await client.post("/api/v1/auth/forgot-password", json={"email": user_email})
            assert fp2.status_code == 200
            token2 = fp2.json()["dev_reset_token"]
            assert token2 and token2 != token1

            async with AsyncSessionLocal() as db:
                tok_rows = (
                    await db.execute(
                        select(PasswordResetToken)
                        .join(User, PasswordResetToken.user_id == User.id)
                        .where(User.email == user_email)
                    )
                ).scalars().all()
                assert all(r.token_hash != token2 and r.token_hash != token1 for r in tok_rows)

            v1 = await client.get(f"/api/v1/auth/reset-password/verify?token={token1}")
            assert v1.status_code == 200
            assert v1.json()["valid"] is False
            print("4. Anti-Enumeration, Prod Secrecy, Hash Storage & Token Superseding Verified")

            # 5. Token verification, expiry check, consumption & single-use guard
            v2 = await client.get(f"/api/v1/auth/reset-password/verify?token={token2}")
            assert v2.status_code == 200
            assert v2.json()["valid"] is True
            assert "***@" in (v2.json()["email_hint"] or "")

            # Request another token to test expiration behavior separately
            fp3 = await client.post("/api/v1/auth/forgot-password", json={"email": user_email})
            exp_token = fp3.json()["dev_reset_token"]
            async with AsyncSessionLocal() as db:
                u_id = (await db.execute(select(User.id).where(User.email == user_email))).scalar()
                await db.execute(
                    update(PasswordResetToken)
                    .where(PasswordResetToken.user_id == u_id, PasswordResetToken.used_at.is_(None))
                    .values(expires_at=datetime.utcnow() - timedelta(minutes=5))
                )
                await db.commit()

            v_exp = await client.get(f"/api/v1/auth/reset-password/verify?token={exp_token}")
            assert v_exp.json()["valid"] is False
            assert (
                await client.post(
                    "/api/v1/auth/reset-password",
                    json={"token": exp_token, "new_password": pw3},
                )
            ).status_code == 400

            # Generate fresh token, reset password, verify single-use & new login
            fp4 = await client.post("/api/v1/auth/forgot-password", json={"email": user_email})
            active_token = fp4.json()["dev_reset_token"]
            reset_ok = await client.post(
                "/api/v1/auth/reset-password",
                json={"token": active_token, "new_password": pw3},
            )
            assert reset_ok.status_code == 200, reset_ok.text

            # Reusing same reset token MUST fail
            reuse_res = await client.post(
                "/api/v1/auth/reset-password",
                json={"token": active_token, "new_password": "AnotherPass!999"},
            )
            assert reuse_res.status_code == 400

            # Old pw2 blocked, new pw3 works
            assert (
                await client.post("/api/v1/auth/login", json={"email": user_email, "password": pw2})
            ).status_code == 401
            assert (
                await client.post("/api/v1/auth/login", json={"email": user_email, "password": pw3})
            ).status_code == 200
            print("5. Token Expiry, Reset Consumption, Single-Use & New Login Verified")

    finally:
        settings.ENVIRONMENT = orig_env
        settings.DEBUG = orig_debug
        async with AsyncSessionLocal() as db:
            await db.execute(delete(AdminAuditLog).where(AdminAuditLog.actor_email == admin_email))
            u_res = await db.execute(select(User).where(User.email.in_([user_email, admin_email])))
            u_ids = [u.id for u in u_res.scalars().all()]
            if u_ids:
                await db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id.in_(u_ids)))
                m_res = await db.execute(select(Membership.tenant_id).where(Membership.user_id.in_(u_ids)))
                t_ids = list({r[0] for r in m_res.all()})
                if t_ids:
                    await db.execute(delete(Tenant).where(Tenant.id.in_(t_ids)))
                await db.execute(delete(User).where(User.id.in_(u_ids)))
            await db.commit()

    print("=" * 72)
    print("ALL AUTH PROFILE & PASSWORD RECOVERY TESTS PASSED (5/5)!")
    print("=" * 72)


if __name__ == "__main__":
    asyncio.run(run_auth_account_tests())
