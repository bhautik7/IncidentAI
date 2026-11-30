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
    link = f"{base_url.rstrip('/')}/incidents/{incident_id}"
    return {
        "text": _cut(f"Incident {incident_id} in {service}: {summary}", 200),
        "blocks": [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": _cut(f"Incident {incident_id}: {service} ({environment})", 150),
                },
            },
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*Summary*\n{_cut(summary)}"}},
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Probable cause*\n{_cut(probable_cause)}"},
            },
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": f"Confidence: *{confidence}*  |  <{link}|Open incident>",
                    }
                ],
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
    """Post one card for each incident. Never raises. Returns True if posted."""
    if settings.slack_webhook_url is None or environment in SKIP_ENVIRONMENTS:
        return False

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
    card = build_card(
        incident_id=incident_id,
        service=service,
        environment=environment,
        summary=summary,
        probable_cause=probable_cause,
        confidence=confidence,
        base_url=settings.app_base_url,
    )
    try:
        r = await http.post(
            settings.slack_webhook_url.get_secret_value(),
            json=card,
            timeout=settings.slack_timeout_seconds,
        )
        r.raise_for_status()
        return True
    except httpx.HTTPError:
        # Never log the URL: it holds the token.
        log.warning("slack post failed", extra={"incident_id": incident_id})
        # 3. Give back the claim, so a retry can post.
        async with engine.begin() as conn:
            await conn.execute(
                update(Incident).where(Incident.id == incident_id).values(notified_at=None)
            )
        return False
