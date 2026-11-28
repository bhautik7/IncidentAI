from dataclasses import dataclass, field
from typing import Any

from app.evidence import IncidentContext

STRONG_SIMILARITY = 0.85


@dataclass(frozen=True)
class Ranked:
    confidence: str  # "High" | "Medium" | "Low"
    probable_cause: str
    summary: str
    suggested_actions: list[str] = field(default_factory=list)


def _data(evidence: dict[str, dict[str, Any]], name: str) -> dict[str, Any] | None:
    """Return the data of one evidence item only if the provider succeeded."""
    item = evidence.get(name) or {}
    return item.get("data") if item.get("status") == "ok" else None


def rank(ctx: IncidentContext, evidence: dict[str, dict[str, Any]]) -> Ranked:
    """Deterministic: the same evidence always gives the same result. No LLM."""
    deploy = _data(evidence, "deployment")
    diff = _data(evidence, "diff")
    similar = _data(evidence, "similar_incidents")
    best = max(similar["matches"], key=lambda m: m["similarity"]) if similar else None

    summary = (
        f"{ctx.service} ({ctx.environment}) shows a new error pattern: "
        f'"{ctx.message_template}"'
        + (f" with HTTP {ctx.http_status_code}." if ctx.http_status_code else ".")
    )
    actions: list[str] = []

    if deploy:
        sha = deploy["commit_sha"][:7]
        cause = (
            f"Deploy {sha} of {deploy['repo_full_name']} went live "
            f"{deploy['minutes_before_error']} min before the error started."
        )
        actions.append(f"Roll back to the version before {sha} if users are affected.")
        if diff and diff["files"]:
            names = ", ".join(f["filename"] for f in diff["files"][:5])
            actions.append(f"Check the changed files: {names}.")
            confidence = "High"
        else:
            actions.append(f"Open commit {sha} and check what changed.")
            confidence = "Medium"
    elif best:
        cause = f"Similar to incident #{best['incident_id']} (similarity {best['similarity']:.2f})."
        confidence = "Medium" if best["similarity"] >= STRONG_SIMILARITY else "Low"
    else:
        cause = "No recent deploy and no similar past incident found."
        confidence = "Low"

    if best and best.get("resolution_notes"):
        actions.append(f"Last time this was fixed by: {best['resolution_notes']}")
    actions.append("Look at the latest log samples for this pattern.")

    return Ranked(confidence, cause, summary, actions)
