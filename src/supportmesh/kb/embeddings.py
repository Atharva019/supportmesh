"""Configurable embedding provider for KB ingestion and retrieval.

Supports:
- ``fake``: deterministic 384-dim token/trigram hashing embedder (no network/LLM, CI-safe).
- ``ollama``: local Ollama ``/api/embed`` endpoint via ``httpx``.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

import httpx

from supportmesh.config import get_settings
from supportmesh.db.models import EMBEDDING_DIM

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


class Embedder(Protocol):
    """Protocol for text embedding providers."""

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Return one embedding vector of length ``EMBEDDING_DIM`` per text."""
        ...


class FakeEmbedder:
    """Deterministic local hash-based embedder (384 dims) for offline & CI tests.

    Produces unit-normalized bag-of-words + character-trigram projections so
    semantically overlapping queries ("return window", "damaged item", "cancel order")
    have high cosine similarity without calling any external model.
    """

    def __init__(self, dim: int = EMBEDDING_DIM) -> None:
        self.dim = dim

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            vec[0] = 1.0
            return vec

        features: list[tuple[str, float]] = []
        for tok in tokens:
            features.append((f"w:{tok}", 2.0))
            if len(tok) >= 3:
                for i in range(len(tok) - 2):
                    features.append((f"c:{tok[i : i + 3]}", 0.5))

        for feat, weight in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign * weight

        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            vec = [v / norm for v in vec]
        return vec

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]


class OllamaEmbedder:
    """Async embedder calling a local Ollama server's ``/api/embed`` endpoint."""

    def __init__(self, base_url: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{self.base_url}/api/embed",
                json={"model": self.model, "input": texts},
            )
            resp.raise_for_status()
            data = resp.json()
            embeddings: list[list[float]] = data["embeddings"]
            return embeddings


class GoogleEmbedder:
    """Async embedder using Google Gemini embeddings (``EMBEDDING_DIM`` dims)."""

    def __init__(self, model: str, api_key: str) -> None:
        from langchain_google_genai import GoogleGenerativeAIEmbeddings
        from pydantic import SecretStr

        kwargs: dict[str, object] = {"model": model}
        if api_key:
            kwargs["google_api_key"] = SecretStr(api_key)
        self._client = GoogleGenerativeAIEmbeddings.model_validate(kwargs)

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return await self._client.aembed_documents(texts, output_dimensionality=EMBEDDING_DIM)


def get_embedder(provider: str | None = None, model: str | None = None) -> Embedder:
    """Return an ``Embedder`` configured from settings (or explicit override)."""
    settings = get_settings()
    chosen_provider = (provider or settings.embedding_provider).lower()
    chosen_model = model or settings.embedding_model

    if chosen_provider == "fake" or chosen_model == "fake":
        return FakeEmbedder()
    if chosen_provider == "ollama":
        return OllamaEmbedder(base_url=settings.ollama_base_url, model=chosen_model)
    if chosen_provider in {"google", "google_genai"}:
        return GoogleEmbedder(
            model=chosen_model,
            api_key=settings.llm_api_key.get_secret_value(),
        )
    raise ValueError(f"Unsupported embedding provider: {chosen_provider!r}")
