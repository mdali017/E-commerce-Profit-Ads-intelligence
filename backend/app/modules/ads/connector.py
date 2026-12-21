import json
import logging
import re
import httpx
from decimal import Decimal
from datetime import datetime, date, timedelta
from typing import List, Dict, Any, Optional

from fastapi import HTTPException, status
from app.core.config import settings
from app.core.http import get_http_client

logger = logging.getLogger("meta_connector")


class MetaMarketingConnector:
    """
    Connector for Meta (Facebook) Marketing Graph API v19.0.
    Handles campaign metadata fetching, daily insights aggregation, and metric parsing.
    """

    GRAPH_API_BASE = "https://graph.facebook.com/v19.0"

    @staticmethod
    def normalize_account_id(account_id: str) -> str:
        """
        Normalizes Meta Ad Account ID inputs such as:
        - '1053137078639127' -> 'act_1053137078639127'
        - 'act=1053137078639127' -> 'act_1053137078639127'
        - 'https://adsmanager.facebook.com/...?act=1053137078639127' -> 'act_1053137078639127'
        - 'act_1053137078639127' -> 'act_1053137078639127'
        """
        raw = (account_id or "").strip()
        if not raw:
            return raw
        match = re.search(r"act[=_](\d+)", raw, flags=re.IGNORECASE)
        if match:
            return f"act_{match.group(1)}"
        if raw.isdigit():
            return f"act_{raw}"
        if raw.lower().startswith("act_"):
            return f"act_{raw[4:]}"
        return f"act_{raw}"

    @staticmethod
    def _is_mock_token(access_token: str) -> bool:
        if not settings.mock_integrations_allowed:
            return False
        tok = (access_token or "").strip().lower()
        return tok.startswith(("mock_", "test_"))

    @staticmethod
    def _parse_actions_summary(insight_row: Dict[str, Any]) -> tuple[int, Decimal]:
        # Meta lists the same sale under both "omni_purchase" and "purchase"; counting both doubles it
        def pick(rows: Any) -> Decimal:
            by_type = {r.get("action_type"): Decimal(str(r.get("value") or "0")) for r in rows or []}
            return by_type.get("omni_purchase", by_type.get("purchase", Decimal("0")))

        return int(pick(insight_row.get("actions"))), pick(insight_row.get("action_values"))

    @classmethod
    async def _get_all_pages(cls, url: str, params: Dict[str, Any], what: str) -> List[Dict[str, Any]]:
        """Reads every page of a Graph API list. Raises instead of returning a partial list."""
        rows: List[Dict[str, Any]] = []
        query = dict(params)
        client = get_http_client()
        for _ in range(200):
            try:
                resp = await client.get(url, params=query)
            except Exception as e:
                logger.warning(f"Meta Graph API {what} request failed: {type(e).__name__}")
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Could not reach Meta Graph API ({type(e).__name__}).",
                )
            if resp.status_code != 200:
                try:
                    err_msg = resp.json().get("error", {}).get("message") or resp.text[:160]
                except Exception:
                    err_msg = resp.text[:160]
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Meta Graph API rejected the {what} request (HTTP {resp.status_code}): {err_msg}",
                )
            data = resp.json()
            rows.extend(data.get("data", []))
            paging = data.get("paging") or {}
            after = (paging.get("cursors") or {}).get("after")
            if not paging.get("next") or not after:
                return rows
            query["after"] = after
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Meta returned too many pages of {what}."
        )

    @classmethod
    async def fetch_account_currency(cls, account_id: str, access_token: str) -> Optional[str]:
        """The currency Meta really bills this ad account in. None when it cannot be read."""
        if cls._is_mock_token(access_token):
            return None
        try:
            resp = await get_http_client().get(
                f"{cls.GRAPH_API_BASE}/{cls.normalize_account_id(account_id)}",
                params={"access_token": access_token, "fields": "currency"},
            )
            return (resp.json().get("currency") or None) if resp.status_code == 200 else None
        except Exception as e:
            logger.warning(f"Meta account currency lookup failed: {type(e).__name__}")
            return None

    @classmethod
    async def fetch_campaigns(
        cls, account_id: str, access_token: str
    ) -> List[Dict[str, Any]]:
        """
        Fetches campaigns for a given Meta Ad Account (act_...).
        Falls back to resilient mock campaigns if mock/test token supplied.
        """
        clean_act_id = cls.normalize_account_id(account_id)

        if not cls._is_mock_token(access_token):
            rows = await cls._get_all_pages(
                f"{cls.GRAPH_API_BASE}/{clean_act_id}/campaigns",
                {
                    "access_token": access_token,
                    "fields": "id,name,objective,status,effective_status,daily_budget,lifetime_budget",
                    "limit": 100,
                },
                "campaigns",
            )

            def budget(value: Any) -> Optional[Decimal]:
                return (Decimal(str(value)) / Decimal("100")).quantize(Decimal("0.01")) if value else None

            return [
                {
                    "campaign_id": item["id"],
                    "name": item["name"],
                    "objective": item.get("objective", "OUTCOME_SALES"),
                    "status": (item.get("status") or item.get("effective_status") or "ACTIVE").upper(),
                    "daily_budget": budget(item.get("daily_budget")),
                    "lifetime_budget": budget(item.get("lifetime_budget")),
                }
                for item in rows
            ]

        # Resilient demo campaigns generator for Bangladeshi e-commerce
        return [
            {
                "campaign_id": "238491001",
                "name": "Panjabi_Eid_MegaSale_CBO",
                "objective": "OUTCOME_SALES",
                "status": "ACTIVE",
                "daily_budget": Decimal("2500.00"),
                "lifetime_budget": None,
            },
            {
                "campaign_id": "238491002",
                "name": "Silk_Polo_Conversion_Advantage",
                "objective": "OUTCOME_SALES",
                "status": "ACTIVE",
                "daily_budget": Decimal("1800.00"),
                "lifetime_budget": None,
            },
            {
                "campaign_id": "238491003",
                "name": "Website_Retargeting_Catalog_DPA",
                "objective": "OUTCOME_SALES",
                "status": "ACTIVE",
                "daily_budget": Decimal("1200.00"),
                "lifetime_budget": None,
            },
        ]

    @classmethod
    async def fetch_insights(
        cls,
        account_id: str,
        access_token: str,
        date_preset: str = "last_30d",
        since: Optional[date] = None,
        until: Optional[date] = None,
    ) -> List[Dict[str, Any]]:
        """
        Fetches daily insights breakdown at campaign level.
        Extracts spend, impressions, clicks, CPC, CPM, and Meta reported purchase value.
        An explicit since/until is preferred: Meta's own "last N days" presets leave out today.
        """
        clean_act_id = cls.normalize_account_id(account_id)

        if not cls._is_mock_token(access_token):
            params = {
                "access_token": access_token,
                "level": "campaign",
                "time_increment": 1,
                "fields": "campaign_id,campaign_name,spend,impressions,clicks,cpc,cpm,ctr,actions,action_values,date_start",
                "limit": 200,
            }
            if since and until:
                params["time_range"] = json.dumps({"since": since.isoformat(), "until": until.isoformat()})
            else:
                params["date_preset"] = date_preset

            insights = []
            for row in await cls._get_all_pages(
                f"{cls.GRAPH_API_BASE}/{clean_act_id}/insights", params, "insights"
            ):
                spend = Decimal(str(row.get("spend") or "0.00"))
                purchases, conversion_val = cls._parse_actions_summary(row)
                insights.append({
                    "campaign_id": row["campaign_id"],
                    "campaign_name": row["campaign_name"],
                    "report_date": datetime.strptime(row["date_start"], "%Y-%m-%d").date(),
                    "spend": spend,
                    "impressions": int(row.get("impressions") or 0),
                    "clicks": int(row.get("clicks") or 0),
                    "cpc": Decimal(str(row.get("cpc") or "0.00")),
                    "cpm": Decimal(str(row.get("cpm") or "0.00")),
                    "ctr": float(row.get("ctr") or 0.0),
                    "meta_reported_purchases": purchases,
                    "meta_reported_conversion_value": conversion_val,
                    "meta_claimed_roas": round(float(conversion_val / spend), 2) if spend > 0 else 0.0,
                })
            return insights

        # Resilient simulation dataset for offline development & live testing
        today = date.today()
        return [
            {
                "campaign_id": "238491001",
                "campaign_name": "Panjabi_Eid_MegaSale_CBO",
                "report_date": today,
                "spend": Decimal("3500.00"),
                "impressions": 48500,
                "clicks": 1420,
                "cpc": Decimal("2.46"),
                "cpm": Decimal("72.16"),
                "ctr": 2.93,
                "meta_reported_purchases": 12,
                "meta_reported_conversion_value": Decimal("18720.00"),
                "meta_claimed_roas": 5.35,
            },
            {
                "campaign_id": "238491002",
                "campaign_name": "Silk_Polo_Conversion_Advantage",
                "report_date": today,
                "spend": Decimal("2200.00"),
                "impressions": 31200,
                "clicks": 890,
                "cpc": Decimal("2.47"),
                "cpm": Decimal("70.51"),
                "ctr": 2.85,
                "meta_reported_purchases": 6,
                "meta_reported_conversion_value": Decimal("7800.00"),
                "meta_claimed_roas": 3.55,
            },
            {
                "campaign_id": "238491003",
                "campaign_name": "Website_Retargeting_Catalog_DPA",
                "report_date": today,
                "spend": Decimal("1100.00"),
                "impressions": 14800,
                "clicks": 410,
                "cpc": Decimal("2.68"),
                "cpm": Decimal("74.32"),
                "ctr": 2.77,
                "meta_reported_purchases": 3,
                "meta_reported_conversion_value": Decimal("3900.00"),
                "meta_claimed_roas": 3.55,
            },
        ]

    @classmethod
    async def fetch_adsets(
        cls,
        campaign_id: str,
        access_token: str,
        date_preset: str = "last_30d",
    ) -> List[Dict[str, Any]]:
        """Fetches Ad Sets for a Campaign along with their aggregated insights."""
        preset = date_preset if date_preset in ("today", "yesterday", "last_7d", "last_30d", "maximum") else "last_30d"

        if not cls._is_mock_token(access_token):
            url = f"{cls.GRAPH_API_BASE}/{campaign_id}/adsets"
            fields = (
                f"id,name,status,effective_status,daily_budget,lifetime_budget,optimization_goal,"
                f"insights.date_preset({preset}){{spend,impressions,clicks,cpc,ctr,actions,action_values}}"
            )
            try:
                client = get_http_client()
                resp = await client.get(
                    url,
                    params={"access_token": access_token, "fields": fields, "limit": 100},
                )
                if resp.status_code != 200:
                    err_msg = resp.json().get("error", {}).get("message") if resp.content else resp.text[:160]
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Meta Ad Sets fetch failed ({resp.status_code}): {err_msg}",
                    )
                out: List[Dict[str, Any]] = []
                for item in resp.json().get("data", []):
                    ins_rows = (item.get("insights") or {}).get("data") or []
                    ins = ins_rows[0] if ins_rows else {}
                    purchases, conv_val = cls._parse_actions_summary(ins)
                    out.append(
                        {
                            "adset_id": str(item["id"]),
                            "campaign_id": str(campaign_id),
                            "name": item.get("name", "Untitled Ad Set"),
                            "status": str(item.get("status") or "PAUSED").upper(),
                            "effective_status": item.get("effective_status"),
                            "daily_budget": (Decimal(str(item["daily_budget"])) / Decimal("100")).quantize(Decimal("0.01"))
                            if item.get("daily_budget")
                            else None,
                            "lifetime_budget": (Decimal(str(item["lifetime_budget"])) / Decimal("100")).quantize(Decimal("0.01"))
                            if item.get("lifetime_budget")
                            else None,
                            "optimization_goal": item.get("optimization_goal"),
                            "spend": Decimal(str(ins.get("spend") or "0.00")),
                            "impressions": int(ins.get("impressions") or 0),
                            "clicks": int(ins.get("clicks") or 0),
                            "cpc": Decimal(str(ins.get("cpc") or "0.00")).quantize(Decimal("0.01")),
                            "ctr": round(float(ins.get("ctr") or 0.0), 2),
                            "purchases": purchases,
                            "conversion_value": conv_val,
                        }
                    )
                return out
            except HTTPException:
                raise
            except Exception as e:
                logger.warning(f"Meta Ad Sets request error: {e}")
                raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Meta API error: {e}")

        return [
            {
                "adset_id": f"{campaign_id}01",
                "campaign_id": campaign_id,
                "name": "Dhaka Broad 18-38 (COD Buyers)",
                "status": "ACTIVE",
                "effective_status": "ACTIVE",
                "daily_budget": Decimal("1200.00"),
                "lifetime_budget": None,
                "optimization_goal": "OFFSITE_CONVERSIONS",
                "spend": Decimal("1850.00"),
                "impressions": 24100,
                "clicks": 710,
                "cpc": Decimal("2.61"),
                "ctr": 2.95,
                "purchases": 8,
                "conversion_value": Decimal("12400.00"),
            },
            {
                "adset_id": f"{campaign_id}02",
                "campaign_id": campaign_id,
                "name": "Lookalike 2% Past Delivered",
                "status": "PAUSED",
                "effective_status": "PAUSED",
                "daily_budget": Decimal("800.00"),
                "lifetime_budget": None,
                "optimization_goal": "OFFSITE_CONVERSIONS",
                "spend": Decimal("650.00"),
                "impressions": 9400,
                "clicks": 265,
                "cpc": Decimal("2.45"),
                "ctr": 2.82,
                "purchases": 3,
                "conversion_value": Decimal("4650.00"),
            },
        ]

    @classmethod
    async def fetch_ads(
        cls,
        adset_id: str,
        access_token: str,
        date_preset: str = "last_30d",
    ) -> List[Dict[str, Any]]:
        """Fetches individual Ads + creative previews and insights for an Ad Set."""
        preset = date_preset if date_preset in ("today", "yesterday", "last_7d", "last_30d", "maximum") else "last_30d"

        if not cls._is_mock_token(access_token):
            url = f"{cls.GRAPH_API_BASE}/{adset_id}/ads"
            fields = (
                f"id,name,status,effective_status,creative{{id,title,body,thumbnail_url,image_url}},"
                f"insights.date_preset({preset}){{spend,impressions,clicks,cpc,ctr,actions,action_values}}"
            )
            try:
                client = get_http_client()
                resp = await client.get(
                    url,
                    params={"access_token": access_token, "fields": fields, "limit": 100},
                )
                if resp.status_code != 200:
                    err_msg = resp.json().get("error", {}).get("message") if resp.content else resp.text[:160]
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Meta Ads fetch failed ({resp.status_code}): {err_msg}",
                    )
                out: List[Dict[str, Any]] = []
                for item in resp.json().get("data", []):
                    ins_rows = (item.get("insights") or {}).get("data") or []
                    ins = ins_rows[0] if ins_rows else {}
                    creative = item.get("creative") or {}
                    purchases, conv_val = cls._parse_actions_summary(ins)
                    out.append(
                        {
                            "ad_id": str(item["id"]),
                            "adset_id": str(adset_id),
                            "name": item.get("name", "Untitled Ad"),
                            "status": str(item.get("status") or "PAUSED").upper(),
                            "effective_status": item.get("effective_status"),
                            "thumbnail_url": creative.get("thumbnail_url") or creative.get("image_url"),
                            "creative_title": creative.get("title"),
                            "creative_body": creative.get("body"),
                            "spend": Decimal(str(ins.get("spend") or "0.00")),
                            "impressions": int(ins.get("impressions") or 0),
                            "clicks": int(ins.get("clicks") or 0),
                            "cpc": Decimal(str(ins.get("cpc") or "0.00")).quantize(Decimal("0.01")),
                            "ctr": round(float(ins.get("ctr") or 0.0), 2),
                            "purchases": purchases,
                            "conversion_value": conv_val,
                        }
                    )
                return out
            except HTTPException:
                raise
            except Exception as e:
                logger.warning(f"Meta Ads request error: {e}")
                raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Meta API error: {e}")

        return [
            {
                "ad_id": f"{adset_id}91",
                "adset_id": adset_id,
                "name": "Video Hook 1 - Cash On Delivery Offer",
                "status": "ACTIVE",
                "effective_status": "ACTIVE",
                "thumbnail_url": None,
                "creative_title": "Order Now — Cash on Delivery",
                "creative_body": "Limited stock available across Bangladesh",
                "spend": Decimal("1200.00"),
                "impressions": 16200,
                "clicks": 495,
                "cpc": Decimal("2.42"),
                "ctr": 3.06,
                "purchases": 6,
                "conversion_value": Decimal("9300.00"),
            },
            {
                "ad_id": f"{adset_id}92",
                "adset_id": adset_id,
                "name": "Static Carousel - Customer Reviews",
                "status": "PAUSED",
                "effective_status": "PAUSED",
                "thumbnail_url": None,
                "creative_title": "4.9★ Rated Collection",
                "creative_body": "Fast 48h delivery nationwide",
                "spend": Decimal("650.00"),
                "impressions": 7900,
                "clicks": 215,
                "cpc": Decimal("3.02"),
                "ctr": 2.72,
                "purchases": 2,
                "conversion_value": Decimal("3100.00"),
            },
        ]

    @classmethod
    async def update_entity(
        cls,
        entity_id: str,
        access_token: str,
        status_val: Optional[str] = None,
        daily_budget: Optional[Decimal] = None,
        lifetime_budget: Optional[Decimal] = None,
    ) -> Dict[str, Any]:
        """
        Updates status (ACTIVE/PAUSED) or budget on a Meta Campaign, Ad Set, or Ad
        via Graph API POST /{entity_id}. Requires 'ads_management' permission for live tokens.
        """
        if cls._is_mock_token(access_token):
            return {
                "success": True,
                "mode": "mock",
                "status": status_val,
                "daily_budget": daily_budget,
                "lifetime_budget": lifetime_budget,
            }

        payload: Dict[str, Any] = {"access_token": access_token}
        if status_val:
            payload["status"] = status_val.upper()
        if daily_budget is not None:
            payload["daily_budget"] = str(int(round(Decimal(str(daily_budget)) * Decimal("100"))))
        if lifetime_budget is not None:
            payload["lifetime_budget"] = str(int(round(Decimal(str(lifetime_budget)) * Decimal("100"))))

        if len(payload) <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No status or budget changes supplied.",
            )

        url = f"{cls.GRAPH_API_BASE}/{entity_id}"
        try:
            client = get_http_client()
            resp = await client.post(url, data=payload)
            if resp.status_code == 200 and resp.json().get("success", True):
                return {
                    "success": True,
                    "mode": "live",
                    "status": status_val.upper() if status_val else None,
                    "daily_budget": daily_budget,
                    "lifetime_budget": lifetime_budget,
                }
            err_obj = resp.json().get("error", {}) if resp.content else {}
            err_msg = err_obj.get("error_user_msg") or err_obj.get("message") or resp.text[:200]
            if resp.status_code in (401, 403) or "ads_management" in str(err_msg).lower() or "permission" in str(err_msg).lower():
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Meta permission error: {err_msg}. Reconnect your Meta token with 'ads_management' permission enabled.",
                )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Meta rejected update ({resp.status_code}): {err_msg}",
            )
        except HTTPException:
            raise
        except Exception as e:
            logger.warning(f"Meta Graph API update failed for {entity_id}: {e}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Could not reach Meta Graph API: {e}",
            )

