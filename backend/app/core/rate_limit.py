"""Small in-memory rate limiter and trusted client-IP helper.

Per-process only: with several workers each worker counts separately, so the real limit is
`limit x workers`. Move the counters to Redis when the API runs on more than one instance.
"""
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

from fastapi import HTTPException, Request, status

from app.core.config import settings

_hits: Dict[str, Deque[float]] = defaultdict(deque)
_MAX_KEYS = 50_000


def get_client_ip(request: Request) -> Optional[str]:
    """Client IP. X-Forwarded-For is only trusted when TRUST_PROXY_HEADERS=True (API behind your own proxy)."""
    if settings.TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _prune(key: str, window: int, now: float) -> Deque[float]:
    q = _hits[key]
    while q and q[0] <= now - window:
        q.popleft()
    if not q:
        # drop empty buckets so the dict cannot grow forever
        _hits.pop(key, None)
        if len(_hits) > _MAX_KEYS:
            _hits.clear()
        q = _hits[key]
    return q


def too_many(key: str, limit: int, window: int) -> bool:
    """True when `key` already used up `limit` hits in the last `window` seconds (does not record a hit)."""
    if not settings.RATE_LIMIT_ENABLED:
        return False
    return len(_prune(key, window, time.time())) >= limit


def record_hit(key: str, window: int) -> None:
    if not settings.RATE_LIMIT_ENABLED:
        return
    now = time.time()
    _prune(key, window, now).append(now)


def clear(key: str) -> None:
    _hits.pop(key, None)


def reset_all() -> None:
    _hits.clear()


def rate_limit(name: str, limit: int, window: int):
    """FastAPI dependency: at most `limit` calls per `window` seconds per client IP for this endpoint."""

    async def _dep(request: Request) -> None:
        key = f"{name}:{get_client_ip(request) or 'unknown'}"
        if too_many(key, limit, window):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please wait a few minutes and try again.",
                headers={"Retry-After": str(window)},
            )
        record_hit(key, window)

    return _dep
