import json

import httpx
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.llm_clients import (
    LLMBadOutput,
    OpenAICompatEmbedder,
    OpenAICompatLLM,
    build_embedder,
    build_llm,
)
from app.models import EMBEDDING_DIM


def client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_llm_sends_key_and_reads_answer():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    async with client(handler) as http:
        llm = OpenAICompatLLM(http, "https://x.test/v1", SecretStr("k1"), "m1")
        assert await llm.complete("sys", "user") == "{}"

    req = seen[0]
    assert str(req.url) == "https://x.test/v1/chat/completions"
    assert req.headers["Authorization"] == "Bearer k1"
    body = json.loads(req.content)
    assert body["model"] == "m1"
    assert body["temperature"] == 0
    assert body["messages"][0] == {"role": "system", "content": "sys"}


async def test_llm_http_error_raises():
    async with client(lambda r: httpx.Response(429, json={})) as http:
        llm = OpenAICompatLLM(http, "https://x.test/v1", SecretStr("k"), "m")
        with pytest.raises(httpx.HTTPStatusError):
            await llm.complete("s", "u")


async def test_embedder_checks_dimension():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"embedding": [0.1] * 10}]})

    async with client(handler) as http:
        emb = OpenAICompatEmbedder(http, "https://x.test/v1", SecretStr("k"), "e1")
        with pytest.raises(ValueError):
            await emb.embed("text")


async def test_embedder_returns_vector():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"embedding": [0.1] * EMBEDDING_DIM}]})

    async with client(handler) as http:
        emb = OpenAICompatEmbedder(http, "https://x.test/v1", SecretStr("k"), "e1")
        assert len(await emb.embed("text")) == EMBEDDING_DIM


async def test_no_key_means_no_client():
    s = Settings(llm_api_key=None, embedding_api_key=None)
    async with httpx.AsyncClient() as http:
        assert build_llm(s, http) is None
        assert build_embedder(s, http) is None


def test_key_is_hidden_in_repr():
    s = Settings(llm_api_key="sk-secret-value")
    assert "sk-secret-value" not in repr(s)


@pytest.mark.parametrize(
    "reply",
    [
        {"choices": [{"message": {"content": None}}]},  # a refusal
        {"choices": []},
        {"error": "x"},
    ],
)
async def test_llm_reply_without_text_is_bad_output(reply):
    async with client(lambda r: httpx.Response(200, json=reply)) as http:
        llm = OpenAICompatLLM(http, "https://x.test/v1", SecretStr("k"), "m")
        with pytest.raises(LLMBadOutput):
            await llm.complete("s", "u")
