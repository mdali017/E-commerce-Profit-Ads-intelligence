import asyncio
import logging
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select

from app.common.dates import local_today
from app.core.database import AsyncSessionLocal
from app.modules.ads.connector import MetaMarketingConnector
from app.modules.ads.models import MetaAdAccount
from app.modules.ads.service import AdsService
from app.modules.workspaces.models import Tenant, TenantStatus
from app.modules.workspaces.quotas import is_feature_enabled

logger = logging.getLogger("ads_tasks")

CHECK_INTERVAL_SECONDS = 10 * 60
REFRESH_AFTER = timedelta(minutes=55)
OVERLAP_DAYS = 3      # Meta keeps correcting the last couple of days
MAX_CATCH_UP_DAYS = 90


async def refresh_stale_ad_accounts() -> int:
    """Brings the ad spend of every connected account up to today. Returns how many were refreshed."""
    due_before = datetime.utcnow() - REFRESH_AFTER
    refreshed = 0
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(MetaAdAccount.id, MetaAdAccount.access_token, MetaAdAccount.last_synced_at, Tenant)
                .join(Tenant, MetaAdAccount.tenant_id == Tenant.id)
                .where(MetaAdAccount.is_active == True, Tenant.status != TenantStatus.SUSPENDED.value)
            )
        ).all()
        due = [
            (r.id, r.Tenant.id, r.Tenant.timezone, r.last_synced_at)
            for r in rows
            if not MetaMarketingConnector._is_mock_token(r.access_token)
            and is_feature_enabled(r.Tenant, "meta_ads_enabled")
            and (r.last_synced_at is None or r.last_synced_at < due_before)
        ]

    for account_id, tenant_id, tz_name, last_synced_at in due:
        today = local_today(tz_name)
        since = today - timedelta(days=MAX_CATCH_UP_DAYS if last_synced_at is None else OVERLAP_DAYS)
        if last_synced_at is not None:
            # After an outage, go back far enough to fill the gap
            gap_start = last_synced_at.date() - timedelta(days=OVERLAP_DAYS)
            since = max(min(since, gap_start), today - timedelta(days=MAX_CATCH_UP_DAYS))
        async with AsyncSessionLocal() as db:
            account = await db.get(MetaAdAccount, account_id)
            if account is None:
                continue
            try:
                await AdsService.sync_campaigns(db, tenant_id, account)
                await AdsService.sync_daily_insights(db, tenant_id, account, since=since)
                refreshed += 1
            except HTTPException as e:
                await AdsService._record_sync_error(db, account, str(e.detail))
                logger.warning(f"Ad spend refresh failed for account {account_id}: {e.detail}")
            except Exception as e:
                logger.warning(f"Ad spend refresh error for account {account_id}: {type(e).__name__}: {e}")
    return refreshed


async def ads_background_sync_loop() -> None:
    """Keeps Meta ad spend fresh without anyone pressing a button. Each account syncs about once an hour."""
    await asyncio.sleep(45)
    while True:
        try:
            count = await refresh_stale_ad_accounts()
            if count:
                logger.info(f"Ad spend refreshed for {count} account(s).")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"Ads background sync iteration error: {e}")
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)
