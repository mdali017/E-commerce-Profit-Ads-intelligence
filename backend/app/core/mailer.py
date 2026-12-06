import asyncio
import logging
import smtplib
from email.message import EmailMessage

from app.core.config import settings
from app.core.http import get_http_client

logger = logging.getLogger("mailer")


def is_email_delivery_configured() -> bool:
    """Return True if an external email provider (Resend or SMTP) is configured."""
    return bool(settings.RESEND_API_KEY or settings.SMTP_HOST)


def _send_via_smtp_sync(
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.SMTP_FROM_EMAIL
    msg["To"] = to_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    smtp_cls = smtplib.SMTP_SSL if settings.SMTP_PORT == 465 else smtplib.SMTP
    with smtp_cls(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
        if settings.SMTP_PORT != 465 and settings.SMTP_USE_TLS:
            server.starttls()
        if settings.SMTP_USER and settings.SMTP_PASSWORD:
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        server.send_message(msg)


async def send_email(
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> str:
    """
    Send a transactional email using Resend HTTP API, SMTP, or development console fallback.
    Returns the delivery channel used: 'resend', 'smtp', or 'dev_console'.
    """
    if settings.RESEND_API_KEY:
        try:
            client = get_http_client()
            resp = await client.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {settings.RESEND_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": settings.SMTP_FROM_EMAIL,
                    "to": [to_email],
                    "subject": subject,
                    "html": html_body,
                    "text": text_body,
                },
            )
            if 200 <= resp.status_code < 300:
                return "resend"
            logger.warning("Resend email delivery failed (%s): %s", resp.status_code, resp.text)
        except Exception as exc:
            logger.warning("Resend HTTP error while sending email: %s", exc)

    if settings.SMTP_HOST:
        try:
            await asyncio.to_thread(_send_via_smtp_sync, to_email, subject, html_body, text_body)
            return "smtp"
        except Exception as exc:
            logger.warning("SMTP email delivery failed: %s", exc)

    logger.info("Email delivery simulated (dev_console) to=%s subject=%s", to_email, subject)
    return "dev_console"
