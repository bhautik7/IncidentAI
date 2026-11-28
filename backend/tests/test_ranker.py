from datetime import UTC, datetime

from app.evidence import IncidentContext
from app.ranker import rank

CTX = IncidentContext(
    incident_id=1,
    service="payments",
    environment="prod",
    first_seen_at=datetime.now(UTC),
    message_template="DB timeout after {NUM} ms",
    exception_type="TimeoutError",
    http_status_code=500,
)
DEPLOY = {
    "status": "ok",
    "data": {
        "deployment_id": 7,
        "commit_sha": "abc1234",
        "repo_full_name": "bhautik7/payments",
        "version": "1.4.0",
        "deployed_at": "2026-11-28T10:00:00+00:00",
        "minutes_before_error": 3.0,
    },
}
DIFF = {
    "status": "ok",
    "data": {"files": [{"filename": "app/db.py"}], "truncated": False, "omitted_files": []},
}


def similar(score: float) -> dict:
    return {
        "status": "ok",
        "data": {
            "matches": [
                {"incident_id": 42, "similarity": score, "resolution_notes": "Raised pool size"}
            ]
        },
    }


EMPTY = {"status": "empty"}
SKIPPED = {"status": "skipped", "reason": "TimeoutError"}


def test_deploy_with_diff_is_high():
    r = rank(CTX, {"deployment": DEPLOY, "diff": DIFF, "similar_incidents": EMPTY})
    assert r.confidence == "High"
    assert "abc1234" in r.probable_cause
    assert any("roll back" in a.lower() for a in r.suggested_actions)


def test_deploy_without_diff_is_medium():
    r = rank(CTX, {"deployment": DEPLOY, "diff": SKIPPED, "similar_incidents": EMPTY})
    assert r.confidence == "Medium"


def test_close_similar_incident_is_medium_and_shows_old_fix():
    r = rank(CTX, {"deployment": EMPTY, "diff": EMPTY, "similar_incidents": similar(0.91)})
    assert r.confidence == "Medium"
    assert any("Raised pool size" in a for a in r.suggested_actions)


def test_weak_similar_incident_is_low():
    r = rank(CTX, {"deployment": EMPTY, "diff": EMPTY, "similar_incidents": similar(0.78)})
    assert r.confidence == "Low"


def test_no_evidence_is_low_and_still_has_summary():
    r = rank(CTX, {})
    assert r.confidence == "Low"
    assert "payments" in r.summary and "DB timeout" in r.summary
    assert r.suggested_actions  # never empty
