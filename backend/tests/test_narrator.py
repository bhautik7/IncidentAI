import asyncio
import json
from datetime import UTC, datetime

from app.evidence import IncidentContext
from app.narrator import narrate
from app.ranker import Ranked

CTX = IncidentContext(
    incident_id=1,
    service="payments",
    environment="prod",
    first_seen_at=datetime.now(UTC),
    message_template="DB timeout after {NUM} ms",
    exception_type="TimeoutError",
    http_status_code=500,
)
RANKED = Ranked(
    confidence="Medium",
    probable_cause="Deploy abc1234 went live 3 min before the error.",
    summary="payments shows a new error.",
    suggested_actions=["Roll back abc1234."],
)
EVIDENCE = {
    "diff": {
        "status": "ok",
        "data": {"files": [{"filename": "app/db.py", "patch": "-pool_size = 20\n+pool_size = 2"}]},
    }
}
GOOD = {
    "summary": "payments fails with DB timeouts.",
    "probable_cause": "Commit abc1234 changed pool_size from 20 to 2.",
    "suggested_actions": ["Set pool_size back to 20."],
    "confidence": "High",
}


class FakeLLM:
    model = "fake-1"

    def __init__(self, reply: str = json.dumps(GOOD), delay: float = 0.0) -> None:
        self.reply = reply
        self.delay = delay
        self.prompts: list[str] = []

    async def complete(self, system: str, user: str) -> str:
        self.prompts.append(user)
        await asyncio.sleep(self.delay)
        return self.reply


async def test_llm_answer_is_used_and_confidence_is_capped():
    out = await narrate(FakeLLM(), CTX, RANKED, EVIDENCE)
    assert out.probable_cause == GOOD["probable_cause"]
    assert out.llm_model == "fake-1"
    assert out.confidence == "Medium"  # LLM said High, ranker said Medium


async def test_lower_llm_confidence_is_kept():
    reply = json.dumps({**GOOD, "confidence": "Low"})
    out = await narrate(FakeLLM(reply), CTX, RANKED, EVIDENCE)
    assert out.confidence == "Low"


async def test_bad_json_falls_back_to_ranker():
    out = await narrate(FakeLLM("sorry, I cannot"), CTX, RANKED, EVIDENCE)
    assert out.probable_cause == RANKED.probable_cause
    assert out.llm_model == "none"
    assert out.fallback_reason == "bad_output"


async def test_json_in_code_fence_is_accepted():
    out = await narrate(FakeLLM(f"```json\n{json.dumps(GOOD)}\n```"), CTX, RANKED, EVIDENCE)
    assert out.llm_model == "fake-1"


async def test_timeout_falls_back_to_ranker():
    out = await narrate(FakeLLM(delay=2), CTX, RANKED, EVIDENCE, llm_timeout=0.1)
    assert out.fallback_reason == "timeout"
    assert out.summary == RANKED.summary


async def test_secret_never_reaches_llm():
    llm = FakeLLM()
    evidence = {
        "diff": {
            "status": "ok",
            "data": {"files": [{"filename": ".env", "patch": "+API_TOKEN=" + "x" * 30}]},
        }
    }
    out = await narrate(llm, CTX, RANKED, evidence)
    assert "x" * 30 not in llm.prompts[0]
    assert out.redactions == {"assignment": 1}


async def test_too_many_secrets_blocks_the_call():
    llm = FakeLLM()
    patch = "\n".join(f"+KEY{i}=AKIA" + "A" * 16 for i in range(20))
    evidence = {
        "diff": {"status": "ok", "data": {"files": [{"filename": "keys.txt", "patch": patch}]}}
    }
    out = await narrate(llm, CTX, RANKED, evidence, max_redactions=5)
    assert llm.prompts == []  # the LLM was never called
    assert out.fallback_reason == "redaction_blocked"
