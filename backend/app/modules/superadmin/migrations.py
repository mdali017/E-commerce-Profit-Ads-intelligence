import logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger("superadmin_migrations")

_TENANT_COLUMNS = [
    ("status", "VARCHAR(30) NOT NULL DEFAULT 'active'", "VARCHAR(30) NOT NULL DEFAULT 'active'"),
    ("plan_tier", "VARCHAR(30) NOT NULL DEFAULT 'free'", "VARCHAR(30) NOT NULL DEFAULT 'free'"),
    ("limits", "JSON", "JSON"),
    ("suspended_reason", "TEXT", "TEXT"),
    ("suspended_at", "TIMESTAMP", "DATETIME"),
]


async def ensure_superadmin_schema(engine: AsyncEngine) -> None:
    """
    Idempotently upgrades existing `tenants` table with platform governance columns
    (`status`, `plan_tier`, `limits`, `suspended_reason`, `suspended_at`) across PostgreSQL and SQLite.
    """
    dialect = engine.dialect.name

    if dialect == "postgresql":
        async with engine.begin() as conn:
            for col_name, pg_type, _ in _TENANT_COLUMNS:
                await conn.execute(
                    text(f"ALTER TABLE tenants ADD COLUMN IF NOT EXISTS {col_name} {pg_type}")
                )
            await conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_tenants_status ON tenants (status)")
            )
            await conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_tenants_plan_tier ON tenants (plan_tier)")
            )
    else:
        async with engine.begin() as conn:
            res = await conn.execute(text("PRAGMA table_info(tenants)"))
            existing = {row[1] for row in res.fetchall()}
            if existing:
                for col_name, _, sqlite_type in _TENANT_COLUMNS:
                    if col_name not in existing:
                        await conn.execute(
                            text(f"ALTER TABLE tenants ADD COLUMN {col_name} {sqlite_type}")
                        )
