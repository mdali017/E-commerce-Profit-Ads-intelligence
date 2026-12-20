import logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger("finance_migrations")

# (column, postgres type, sqlite type) - additive only, nothing is dropped or rewritten
_NEW_COLUMNS = {
    "tenants": [
        ("usd_rate", "NUMERIC(12,4)", "NUMERIC(12,4)"),
        ("default_delivery_fee", "NUMERIC(10,2)", "NUMERIC(10,2)"),
        ("default_return_fee", "NUMERIC(10,2)", "NUMERIC(10,2)"),
    ],
    "orders": [
        ("closed_at", "TIMESTAMP", "DATETIME"),
        ("is_partial_delivery", "BOOLEAN NOT NULL DEFAULT FALSE", "BOOLEAN NOT NULL DEFAULT 0"),
        ("realized_amount", "NUMERIC(12,2)", "NUMERIC(12,2)"),
        ("realized_cogs", "NUMERIC(12,2)", "NUMERIC(12,2)"),
    ],
    "meta_ad_accounts": [("last_sync_error", "TEXT", "TEXT")],
    "meta_daily_insights": [("fx_rate", "NUMERIC(12,4)", "NUMERIC(12,4)")],
}

# Fills only the new closed_at column of old orders: courier delivery date, else the moment the
# status changed, else the old updated_at that reports used until now.
_BACKFILL_CLOSED_AT = """
UPDATE orders SET closed_at = COALESCE(
    (SELECT MAX(s.delivery_date) FROM courier_shipments s
      WHERE s.order_id = orders.id AND orders.status = 'delivered'),
    (SELECT MAX(h.created_at) FROM order_status_history h
      WHERE h.order_id = orders.id AND h.to_status = orders.status
        AND (h.from_status IS NULL OR h.from_status <> h.to_status)),
    orders.updated_at
)
WHERE closed_at IS NULL AND status IN ('delivered', 'returned', 'cancelled')
"""


async def ensure_finance_schema(engine: AsyncEngine) -> None:
    """Idempotently adds the profit-accuracy columns on PostgreSQL and SQLite."""
    is_pg = engine.dialect.name == "postgresql"
    async with engine.begin() as conn:
        for table, cols in _NEW_COLUMNS.items():
            existing = set()
            if not is_pg:
                res = await conn.execute(text(f"PRAGMA table_info({table})"))
                existing = {row[1] for row in res.fetchall()}
            for name, pg_type, sqlite_type in cols:
                if is_pg:
                    await conn.execute(
                        text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {pg_type}")
                    )
                elif name not in existing:
                    await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {sqlite_type}"))

        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_orders_tenant_closed_at ON orders (tenant_id, closed_at)")
        )
        await conn.execute(text(_BACKFILL_CLOSED_AT))
