import logging
from typing import Any

import httpx
from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.models import Incident

log = logging.getLogger(__name__)

MAX_FIELD_CHARS = 1000  # Slack limit is 3000 for each text block; stay far below
SKIP_ENVIRONMENTS = {"diagnose"}  # a paste is not a production alert


def _cut(text: str, limit: int = MAX_FIELD_CHARS) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _esc(text: str) -> str:
    """Escape Slack mrkdwn control characters. Log text must not make links or pings.

    Without this, "<!channel>" or "<https://evil|click>" in an LLM summary works.
    """
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_card(
    *,
    incident_id: int,
    service: str,
    environment: str,
    summary: str,
    probable_cause: str,
    confidence: str,
    base_url: str,
) -> dict[str, Any]:
    footer = f"Confidence: *{_esc(confidence)}*"
    if base_url:  # no host = no link; "/incidents/7" alone is a broken link in Slack
        footer += f"  |  <{base_url.rstrip('/')}/incidents/{incident_id}|Open incident>"
    return {
        "text": _esc(
            _cut(f"Incident {incident_id} in {service}: {summary}", 200)
        ),  # notification text is mrkdwn too
        "blocks": [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": _cut(f"Incident {incident_id}: {service} ({environment})", 150),
                },
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Summary*\n{_esc(_cut(summary))}"},
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Probable cause*\n{_esc(_cut(probable_cause))}",
                },
            },
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": footer}],
            },
        ],
    }


async def notify(
    engine: AsyncEngine,
    http: httpx.AsyncClient,
    settings: Settings,
    *,
    incident_id: int,
    service: str,
    environment: str,
    summary: str,
    probable_cause: str,
    confidence: str,
) -> bool:
    """Post one card for each incident. Never raises. Returns True if posted.

    The analysis is already saved when this runs. A Slack or DB problem here must
    not fail the job, so every error is caught and logged.
    """
    if settings.slack_webhook_url is None or environment in SKIP_ENVIRONMENTS:
        return False
    try:
        return await _notify(
            engine,
            http,
            settings,
            webhook_url=settings.slack_webhook_url.get_secret_value(),
            incident_id=incident_id,
            service=service,
            environment=environment,
            summary=summary,
            probable_cause=probable_cause,
            confidence=confidence,
        )
    except Exception as exc:  # a DB blip in the claim, a bug in the card, anything
        log.warning(
            "slack notify failed",
            extra={"incident_id": incident_id, "error": type(exc).__name__},
        )
        return False


async def _notify(
    engine: AsyncEngine,
    http: httpx.AsyncClient,
    settings: Settings,
    *,
    webhook_url: str,
    incident_id: int,
    service: str,
    environment: str,
    summary: str,
    probable_cause: str,
    confidence: str,
) -> bool:
    # 1. Claim the right to post. Only one worker gets a row back.
    async with engine.begin() as conn:
        claimed = (
            await conn.execute(
                update(Incident)
                .where(Incident.id == incident_id, Incident.notified_at.is_(None))
                .values(notified_at=func.now())
                .returning(Incident.id)
            )
        ).one_or_none()
    if claimed is None:
        return False  # already posted (or another worker is posting)

    # 2. Post. The DB transaction is closed, so a slow Slack holds no lock.
    try:
        card = build_card(
            incident_id=incident_id,
            service=service,
            environment=environment,
            summary=summary,
            probable_cause=probable_cause,
            confidence=confidence,
            base_url=settings.app_base_url,
        )
        r = await http.post(
            webhook_url,
            json=card,
            timeout=settings.slack_timeout_seconds,
        )
        r.raise_for_status()
        return True
    except Exception:
        # Never log the URL or the exception text: they can hold the webhook token.
        log.warning("slack post failed", extra={"incident_id": incident_id})
        # 3. Give back the claim, so a retry can post.
        async with engine.begin() as conn:
            await conn.execute(
                update(Incident).where(Incident.id == incident_id).values(notified_at=None)
            )
        return False
