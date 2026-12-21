"""Authentication for inbound store webhooks (WooCommerce, Shopify, custom sites).

Every workspace owns one random secret. A webhook call is accepted only when it carries that
secret in one of these ways:
  * `?token=<secret>` query parameter (works for any platform, including ones that cannot add headers)
  * `X-Webhook-Secret` header (custom sites)
  * a valid WooCommerce `X-WC-Webhook-Signature` (base64 HMAC-SHA256 of the raw body, keyed by the secret)
"""
import base64
import hashlib
import hmac
import secrets
from typing import Optional

from fastapi import HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.couriers.crypto import decrypt_secret, encrypt_secret
from app.modules.workspaces.models import Tenant


def _new_secret() -> str:
    return secrets.token_urlsafe(32)


async def get_or_create_webhook_secret(db: AsyncSession, tenant_id: str) -> str:
    """Returns the workspace's webhook secret, creating it on first use."""
    tenant = (await db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalars().first()
    if not tenant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    plain = decrypt_secret(tenant.webhook_secret) if tenant.webhook_secret else ""
    if plain:
        return plain
    plain = _new_secret()
    tenant.webhook_secret = encrypt_secret(plain)
    await db.commit()
    return plain


async def rotate_webhook_secret(db: AsyncSession, tenant_id: str) -> str:
    tenant = (await db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalars().first()
    if not tenant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    plain = _new_secret()
    tenant.webhook_secret = encrypt_secret(plain)
    await db.commit()
    return plain


def _woo_signature(secret: str, body: bytes) -> str:
    return base64.b64encode(hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest()).decode("utf-8")


async def authenticate_webhook(
    db: AsyncSession,
    tenant_id: Optional[str],
    request: Request,
    raw_body: bytes,
) -> str:
    """Returns the tenant_id if the request proves knowledge of that workspace's secret, else raises 401."""
    denied = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing webhook secret. Copy the latest webhook URL from the store connection screen.",
    )
    if not tenant_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="tenant_id query parameter or X-Tenant-ID header is required.",
        )
    tenant = (await db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalars().first()
    if not tenant or not tenant.webhook_secret:
        raise denied
    secret = decrypt_secret(tenant.webhook_secret)
    if not secret:
        raise denied

    provided = (
        request.query_params.get("token")
        or request.headers.get("x-webhook-secret")
        or ""
    ).strip()
    if provided and hmac.compare_digest(provided.encode("utf-8"), secret.encode("utf-8")):
        return tenant_id

    signature = (request.headers.get("x-wc-webhook-signature") or "").strip()
    if signature and hmac.compare_digest(signature, _woo_signature(secret, raw_body)):
        return tenant_id

    raise denied
