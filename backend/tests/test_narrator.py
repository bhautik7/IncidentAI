import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import ValidationError

from app.evidence import IncidentContext
from app.llm_clients import LLMBadOutput
from app.narrator import ContextPackage, build_package, narrate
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
    llm = FakeLLM(delay=2)
    out = await narrate(llm, CTX, RANKED, EVIDENCE, llm_timeout=0.1, retry_delay=0)
    assert len(llm.prompts) == 2  # one retry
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


async def test_noisy_diff_is_withheld_but_llm_still_runs():
    llm = FakeLLM()
    patch = "\n".join(f"+KEY{i}=AKIA" + "A" * 16 for i in range(20))
    evidence = {
        "diff": {"status": "ok", "data": {"files": [{"filename": "keys.txt", "patch": patch}]}}
    }
    out = await narrate(llm, CTX, RANKED, evidence, max_redactions=5)
    assert len(llm.prompts) == 1
    assert "AKIA" not in llm.prompts[0]
    assert json.loads(llm.prompts[0])["withheld"] == {"diff": "redaction_blocked"}
    assert out.llm_model == "fake-1"
    assert out.withheld == {"diff": "redaction_blocked"}


async def test_secret_in_error_template_blocks_the_call():
    llm = FakeLLM()
    ctx = replace(CTX, message_template="login failed password=hunter2")
    out = await narrate(llm, ctx, RANKED, EVIDENCE)
    assert llm.prompts == []  # fail closed: the LLM was never called
    assert out.fallback_reason == "redaction_blocked"
    assert out.redactions == {"assignment": 1}


async def test_masked_template_is_not_a_secret():
    ctx = replace(CTX, message_template="auth token={SECRET} for {USER}:{SECRET}@db {EMAIL}")
    out = await narrate(FakeLLM(), ctx, RANKED, EVIDENCE)
    assert out.llm_model == "fake-1"


async def test_cut_private_key_in_diff_is_withheld():
    llm = FakeLLM()
    patch = "+-----BEGIN RSA PRIVATE KEY-----\n+MIIEowIBAAKCAQEA"  # no END line: cut by the cap
    evidence = {"diff": {"status": "ok", "data": {"files": [{"filename": "k", "patch": patch}]}}}
    out = await narrate(llm, CTX, RANKED, evidence)
    assert "MIIEow" not in llm.prompts[0]
    assert out.withheld == {"diff": "redaction_blocked"}


def test_package_forbids_unknown_fields():
    package, _ = build_package(CTX, RANKED, EVIDENCE)
    with pytest.raises(ValidationError):
        ContextPackage(**package.model_dump(), extra_field="x")


class ScriptedLLM:
    """Gives each answer (or raises it) in order, one per call."""

    model = "fake-1"

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.calls = 0

    async def complete(self, system: str, user: str) -> str:
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def http_error(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://llm.test")
    return httpx.HTTPStatusError("x", request=request, response=httpx.Response(code))


@pytest.mark.parametrize(
    "first", ["not json", http_error(503), http_error(429), httpx.ConnectError("down")]
)
async def test_one_retry_on_transient_or_bad_output(first):
    llm = ScriptedLLM(first, json.dumps(GOOD))
    out = await narrate(llm, CTX, RANKED, EVIDENCE, retry_delay=0)
    assert llm.calls == 2
    assert out.llm_model == "fake-1"


async def test_no_retry_on_client_error():
    llm = ScriptedLLM(http_error(401), json.dumps(GOOD))
    out = await narrate(llm, CTX, RANKED, EVIDENCE, retry_delay=0)
    assert llm.calls == 1
    assert out.fallback_reason == "llm_error"


async def test_two_bad_answers_fall_back():
    llm = ScriptedLLM("bad", LLMBadOutput("content is NoneType"))
    out = await narrate(llm, CTX, RANKED, EVIDENCE, retry_delay=0)
    assert llm.calls == 2
    assert out.fallback_reason == "bad_output"


async def test_fallback_keeps_withheld_info():
    patch = "+-----BEGIN RSA PRIVATE KEY-----\n+MIIEow"
    evidence = {"diff": {"status": "ok", "data": {"files": [{"filename": "k", "patch": patch}]}}}
    llm = ScriptedLLM("bad", "bad")
    out = await narrate(llm, CTX, RANKED, evidence, retry_delay=0)
    assert out.fallback_reason == "bad_output"
    assert out.withheld == {"diff": "redaction_blocked"}
