"""
CLI bootstrap script to create or promote the initial Platform Super Admin.

Usage:
  cd backend
  .venv\\Scripts\\python.exe -m app.modules.superadmin.seed_admin
  .venv\\Scripts\\python.exe -m app.modules.superadmin.seed_admin --email admin@example.com --password StrongPassword123! --name "Platform Owner"
"""

import argparse
import asyncio
import sys
from typing import Optional

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from sqlalchemy.future import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal, Base, engine
from app.core.security import get_password_hash
import app.modules.auth.models  # noqa: F401
import app.modules.workspaces.models  # noqa: F401
import app.modules.superadmin.models  # noqa: F401
from app.modules.auth.models import User
from app.modules.workspaces.models import (
    Tenant,
    Membership,
    UserRole,
    TenantStatus,
    PlanTier,
    PLAN_TIER_DEFAULTS,
)
from app.modules.superadmin.migrations import ensure_superadmin_schema


async def seed_super_admin(
    email: str,
    password: Optional[str] = None,
    full_name: str = "Platform Super Admin",
) -> None:
    if not email or "@" not in email:
        raise ValueError("A valid super admin email is required.")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_superadmin_schema(engine)

    async with AsyncSessionLocal() as db:
        res = await db.execute(select(User).where(User.email == email))
        user = res.scalars().first()

        if user:
            user.is_superuser = True
            user.is_active = True
            if full_name and not user.full_name:
                user.full_name = full_name
            if password:
                user.hashed_password = get_password_hash(password)
            action_msg = f"Promoted existing user '{email}' to Super Admin."
        else:
            if not password or len(password) < 8:
                raise ValueError(
                    "Creating a new Super Admin requires a password of at least 8 characters "
                    "(pass --password or set INITIAL_SUPERUSER_PASSWORD in backend/.env)."
                )
            user = User(
                email=email,
                hashed_password=get_password_hash(password),
                full_name=full_name,
                is_active=True,
                is_superuser=True,
            )
            db.add(user)
            await db.flush()

            # Ensure the super admin also has a default workspace if they switch into workspace view
            slug = f"{email.split('@')[0].lower()}-admin-hq"
            slug_check = await db.execute(select(Tenant).where(Tenant.slug == slug))
            if slug_check.scalars().first():
                slug = f"{slug}-{user.id[:6]}"

            tenant = Tenant(
                name=f"{full_name} HQ",
                slug=slug,
                currency="BDT",
                timezone="Asia/Dhaka",
                status=TenantStatus.ACTIVE.value,
                plan_tier=PlanTier.ENTERPRISE.value,
                limits=dict(PLAN_TIER_DEFAULTS[PlanTier.ENTERPRISE.value]),
            )
            db.add(tenant)
            await db.flush()
            db.add(
                Membership(
                    tenant_id=tenant.id,
                    user_id=user.id,
                    role=UserRole.OWNER,
                )
            )
            action_msg = f"Created new Super Admin user '{email}' (with Enterprise HQ workspace)."

        await db.commit()
        print(f"[OK] {action_msg}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed or promote a ProfitPulse Platform Super Admin.")
    parser.add_argument("--email", default=settings.INITIAL_SUPERUSER_EMAIL, help="Super Admin email")
    parser.add_argument("--password", default=settings.INITIAL_SUPERUSER_PASSWORD, help="Super Admin password")
    parser.add_argument("--name", default=settings.INITIAL_SUPERUSER_NAME, help="Display name")
    args = parser.parse_args()

    if not args.email:
        print(
            "[ERROR] No email supplied. Pass --email <email> or set INITIAL_SUPERUSER_EMAIL in backend/.env.",
            file=sys.stderr,
        )
        sys.exit(1)

    asyncio.run(seed_super_admin(email=args.email, password=args.password, full_name=args.name))


if __name__ == "__main__":
    main()
