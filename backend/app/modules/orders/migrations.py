import logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger("orders_migrations")

_STORE_WEBHOOK_COLUMNS = [
    ("api_store_url", "VARCHAR(255)", "VARCHAR(255)"),
    ("api_consumer_key", "TEXT", "TEXT"),
    ("api_consumer_secret", "TEXT", "TEXT"),
    ("two_way_sync_enabled", "BOOLEAN NOT NULL DEFAULT FALSE", "BOOLEAN NOT NULL DEFAULT 0"),
    ("sync_delete_to_store", "BOOLEAN NOT NULL DEFAULT FALSE", "BOOLEAN NOT NULL DEFAULT 0"),
]


async def ensure_orders_schema(engine: AsyncEngine) -> None:
    """
    Idempotently upgrades `store_webhook_connections` with optional Two-Way REST API sync
    columns across PostgreSQL and SQLite.
    """
    dialect = engine.dialect.name

    if dialect == "postgresql":
        async with engine.begin() as conn:
            for col_name, pg_type, _ in _STORE_WEBHOOK_COLUMNS:
                await conn.execute(
                    text(
                        f"ALTER TABLE store_webhook_connections "
                        f"ADD COLUMN IF NOT EXISTS {col_name} {pg_type}"
                    )
                )
    else:
        async with engine.begin() as conn:
            res = await conn.execute(text("PRAGMA table_info(store_webhook_connections)"))
            existing = {row[1] for row in res.fetchall()}
            if existing:
                for col_name, _, sqlite_type in _STORE_WEBHOOK_COLUMNS:
                    if col_name not in existing:
                        await conn.execute(
                            text(
                                f"ALTER TABLE store_webhook_connections "
                                f"ADD COLUMN {col_name} {sqlite_type}"
                            )
                        )


async def ensure_tenant_webhook_secret_column(engine: AsyncEngine) -> None:
    """Idempotently adds `tenants.webhook_secret` (shared secret for incoming store webhooks)."""
    if engine.dialect.name == "postgresql":
        async with engine.begin() as conn:
            await conn.execute(text("ALTER TABLE tenants ADD COLUMN IF NOT EXISTS webhook_secret TEXT"))
    else:
        async with engine.begin() as conn:
            res = await conn.execute(text("PRAGMA table_info(tenants)"))
            existing = {row[1] for row in res.fetchall()}
            if existing and "webhook_secret" not in existing:
                await conn.execute(text("ALTER TABLE tenants ADD COLUMN webhook_secret TEXT"))
