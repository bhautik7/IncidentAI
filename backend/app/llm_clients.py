from typing import Any

import httpx
from pydantic import SecretStr

from app.config import Settings
from app.models import EMBEDDING_DIM

MAX_EMBED_CHARS = 8000  # stay far below the input limit of embedding models
MAX_OUTPUT_TOKENS = 800


class LLMBadOutput(ValueError):
    """The reply has no text answer (for example, a refusal with content = null)."""


def _headers(key: SecretStr) -> dict[str, str]:
    return {"Authorization": f"Bearer {key.get_secret_value()}"}


class OpenAICompatLLM:
    """Any provider with an OpenAI-compatible /chat/completions endpoint."""

    def __init__(self, http: httpx.AsyncClient, base_url: str, key: SecretStr, model: str) -> None:
        self.http = http
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.key = key
        self.model = model

    async def complete(self, system: str, user: str) -> str:
        body: dict[str, Any] = {
            "model": self.model,
            "temperature": 0,  # the same input gives (almost) the same answer
            "max_tokens": MAX_OUTPUT_TOKENS,  # fixed cost for each incident
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        response = await self.http.post(self.url, json=body, headers=_headers(self.key))
        response.raise_for_status()
        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMBadOutput("reply has no choices[0].message.content") from None
        if not isinstance(content, str):
            raise LLMBadOutput(f"content is {type(content).__name__}, not text")
        return content


class OpenAICompatEmbedder:
    """Any provider with an OpenAI-compatible /embeddings endpoint."""

    def __init__(self, http: httpx.AsyncClient, base_url: str, key: SecretStr, model: str) -> None:
        self.http = http
        self.url = base_url.rstrip("/") + "/embeddings"
        self.key = key
        self.model = model

    async def embed(self, text: str) -> list[float]:
        body = {"model": self.model, "input": text[:MAX_EMBED_CHARS]}
        response = await self.http.post(self.url, json=body, headers=_headers(self.key))
        response.raise_for_status()
        vector = response.json()["data"][0]["embedding"]
        if len(vector) != EMBEDDING_DIM:
            raise ValueError(
                f"embedding model {self.model} gives {len(vector)} numbers, "
                f"the database needs {EMBEDDING_DIM}"
            )
        return vector


def build_llm(settings: Settings, http: httpx.AsyncClient) -> OpenAICompatLLM | None:
    if settings.llm_api_key is None:
        return None
    return OpenAICompatLLM(http, settings.llm_base_url, settings.llm_api_key, settings.llm_model)


def build_embedder(settings: Settings, http: httpx.AsyncClient) -> OpenAICompatEmbedder | None:
    if settings.embedding_api_key is None:
        return None
    return OpenAICompatEmbedder(
        http, settings.embedding_base_url, settings.embedding_api_key, settings.embedding_model
    )
