"""Decides which Meta campaign an order belongs to. One order counts for at most one campaign."""
from typing import Iterable, Optional


def match_campaign(
    campaign_id: Optional[str], utm_campaign: Optional[str], campaigns: Iterable
) -> Optional[str]:
    """
    Exact campaign id first, then exact name, then the closest partial name.
    Returns None when the order's campaign is unknown.
    """
    campaigns = list(campaigns)
    if campaign_id and any(c.campaign_id == campaign_id for c in campaigns):
        return campaign_id

    utm = (utm_campaign or "").strip().lower()
    if not utm:
        return None
    names = [(c.campaign_id, (c.name or "").strip().lower()) for c in campaigns]
    for cid, name in names:
        if name == utm:
            return cid
    partial = [(abs(len(name) - len(utm)), cid) for cid, name in names if name and (utm in name or name in utm)]
    return min(partial)[1] if partial else None
