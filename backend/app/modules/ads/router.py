from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import (
    get_tenant_context,
    require_roles,
    TenantContext,
)
from app.modules.workspaces.models import UserRole
from app.modules.workspaces.quotas import require_feature
from app.modules.ads.schemas import (
    ConnectAdAccountRequest,
    MetaAdAccountResponse,
    MetaCampaignResponse,
    CampaignPerformanceItem,
    AdsKPIStats,
    UpdateMetaEntityRequest,
    MetaEntityUpdateResponse,
    MetaAdSetItem,
    MetaAdItem,
    UnattributedOrdersResponse,
)
from app.modules.ads.service import AdsService

router = APIRouter(prefix="/ads", tags=["Meta Ads & Attribution Engine"])


@router.post(
    "/accounts/connect",
    response_model=MetaAdAccountResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Connect Meta (Facebook) Ad Account",
)
async def connect_ad_account(
    request_in: ConnectAdAccountRequest,
    context: TenantContext = Depends(
        require_roles([UserRole.OWNER, UserRole.ADMIN, UserRole.MARKETER])
    ),
    _feature: TenantContext = Depends(require_feature("meta_ads_enabled", "Meta Ads Integration")),
    db: AsyncSession = Depends(get_db),
):
    """
    Connects a Meta Ad Account via Access Token.
    Automatically triggers discovery of active campaigns and daily insights.
    """
    return await AdsService.connect_ad_account(db, context.tenant_id, request_in)


@router.get(
    "/accounts",
    response_model=List[MetaAdAccountResponse],
    summary="List Connected Ad Accounts",
)
async def list_ad_accounts(
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve all connected Meta Ad Accounts for the workspace."""
    return await AdsService.get_ad_accounts(db, context.tenant_id)


@router.post(
    "/sync/daily-insights",
    summary="Trigger Meta Insights Synchronization",
)
async def sync_daily_insights(
    date_preset: str = Query("last_30d"),
    context: TenantContext = Depends(
        require_roles([UserRole.OWNER, UserRole.ADMIN, UserRole.MARKETER])
    ),
    _feature: TenantContext = Depends(require_feature("meta_ads_enabled", "Meta Ads Integration")),
    db: AsyncSession = Depends(get_db),
):
    """Fetches latest campaigns and spend, impressions, clicks, and Pixel conversion metrics from Meta."""
    synced, errors = await AdsService.sync_all_accounts(db, context.tenant_id, date_preset=date_preset)
    if errors and not synced:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="; ".join(errors))
    message = f"Successfully synced campaigns & {synced} daily insight records."
    if errors:
        message += f" Failed: {'; '.join(errors)}"
    return {
        "status": "partial" if errors else "success",
        "synced_records": synced,
        "message": message,
    }


@router.get(
    "/unattributed-orders",
    response_model=UnattributedOrdersResponse,
    summary="Orders Without a Known Campaign",
)
async def get_unattributed_orders(
    date_range: str = Query("last_30d"),
    limit: int = Query(50, ge=1, le=200),
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    """Lists phone, inbox and organic orders that no campaign is credited for."""
    return await AdsService.get_unattributed_orders(db, context.tenant_id, date_range, limit)


@router.get(
    "/campaigns",
    response_model=List[MetaCampaignResponse],
    summary="List Meta Campaigns",
)
async def list_campaigns(
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    """List all synced campaigns for the active workspace."""
    return await AdsService.get_campaigns(db, context.tenant_id)


@router.patch(
    "/campaigns/{campaign_id}",
    response_model=MetaEntityUpdateResponse,
    summary="Update Campaign Status (On/Off) or Budget on Meta",
)
async def update_campaign(
    campaign_id: str,
    req: UpdateMetaEntityRequest,
    context: TenantContext = Depends(
        require_roles([UserRole.OWNER, UserRole.ADMIN, UserRole.MARKETER])
    ),
    _feature: TenantContext = Depends(require_feature("meta_ads_enabled", "Meta Ads Integration")),
    db: AsyncSession = Depends(get_db),
):
    """Toggles a Meta campaign ACTIVE/PAUSED or updates its daily/lifetime budget."""
    return await AdsService.update_campaign_settings(db, context.tenant_id, campaign_id, req)


@router.get(
    "/campaigns/{campaign_id}/adsets",
    response_model=List[MetaAdSetItem],
    summary="List Ad Sets & Live Spend for Campaign",
)
async def list_campaign_adsets(
    campaign_id: str,
    date_range: str = Query("last_30d"),
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    return await AdsService.list_adsets_for_campaign(db, context.tenant_id, campaign_id, date_range=date_range)


@router.patch(
    "/adsets/{adset_id}",
    response_model=MetaEntityUpdateResponse,
    summary="Update Ad Set Status (On/Off) or Budget on Meta",
)
async def update_adset(
    adset_id: str,
    req: UpdateMetaEntityRequest,
    context: TenantContext = Depends(
        require_roles([UserRole.OWNER, UserRole.ADMIN, UserRole.MARKETER])
    ),
    _feature: TenantContext = Depends(require_feature("meta_ads_enabled", "Meta Ads Integration")),
    db: AsyncSession = Depends(get_db),
):
    return await AdsService.update_adset_or_ad(db, context.tenant_id, "adset", adset_id, req)


@router.get(
    "/adsets/{adset_id}/ads",
    response_model=List[MetaAdItem],
    summary="List Ads & Creatives for Ad Set",
)
async def list_adset_ads(
    adset_id: str,
    date_range: str = Query("last_30d"),
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    return await AdsService.list_ads_for_adset(db, context.tenant_id, adset_id, date_range=date_range)


@router.patch(
    "/ads/{ad_id}",
    response_model=MetaEntityUpdateResponse,
    summary="Update Ad Status (On/Off) on Meta",
)
async def update_ad(
    ad_id: str,
    req: UpdateMetaEntityRequest,
    context: TenantContext = Depends(
        require_roles([UserRole.OWNER, UserRole.ADMIN, UserRole.MARKETER])
    ),
    _feature: TenantContext = Depends(require_feature("meta_ads_enabled", "Meta Ads Integration")),
    db: AsyncSession = Depends(get_db),
):
    return await AdsService.update_adset_or_ad(db, context.tenant_id, "ad", ad_id, req)


@router.get(
    "/performance",
    response_model=List[CampaignPerformanceItem],
    summary="Campaign Attribution & Ground-Truth ROAS Comparison",
)
async def get_campaign_performance(
    date_range: str = Query("last_30d"),
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns campaign-by-campaign comparison of:
    - Meta Pixel Claimed ROAS vs Actual Delivered ROAS (from Courier)
    - Blended POAS (Profit On Ad Spend)
    - Inflation Gap percentage
    """
    return await AdsService.get_campaign_performance(db, context.tenant_id, date_range=date_range)


@router.get(
    "/stats/kpis",
    response_model=AdsKPIStats,
    summary="Get Overall Ads Performance KPIs",
)
async def get_ads_kpis(
    date_range: str = Query("last_30d"),
    context: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    """
    Executive summary of total ad spend, impressions, CPC, CTR,
    Meta Claimed Revenue/ROAS vs Ground-Truth Delivered Cash/ROAS and POAS.
    """
    return await AdsService.get_ads_kpis(db, context.tenant_id, date_range=date_range)
