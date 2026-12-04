"""Embeddings locais via Ollama forçados em CPU (nomic-embed-text, 768 dims)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

import httpx

from src.yby_scout.research.repository import EMBEDDING_DIM

DEFAULT_EMBED_MODEL = "nomic-embed-text"
DEFAULT_OLLAMA_BASE = "http://127.0.0.1:11434"


class Embedder(Protocol):
    async def embed(self, text: str) -> list[float]: ...


class CpuOllamaEmbedder:
    """Chama `/api/embeddings` com `num_gpu: 0` para não ocupar a GTX 1650."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_OLLAMA_BASE,
        model: str = DEFAULT_EMBED_MODEL,
        dim: int = EMBEDDING_DIM,
        timeout: float = 60.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.dim = int(dim)
        self.timeout = timeout
        self._http_client = http_client
        self._owns_client = http_client is None

    async def _client(self) -> httpx.AsyncClient:
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(timeout=self.timeout)
        return self._http_client

    async def embed(self, text: str) -> list[float]:
        client = await self._client()
        response = await client.post(
            f"{self.base_url}/api/embeddings",
            json={
                "model": self.model,
                "prompt": text,
                # CPU-only + unload rápido: libera GTX 1650 4GB para LLMs.
                "keep_alive": "0",
                "options": {"num_gpu": 0},
            },
        )
        response.raise_for_status()
        payload: dict[str, Any] = response.json()
        embedding = payload.get("embedding")
        if not isinstance(embedding, list) or not embedding:
            raise RuntimeError("resposta de embedding inválida do Ollama")
        vec = [float(x) for x in embedding]
        if len(vec) != self.dim:
            raise RuntimeError(
                f"embedding Ollama dim={len(vec)} esperado={self.dim} (modelo={self.model})"
            )
        return vec

    async def embed_many(self, texts: Sequence[str]) -> list[list[float]]:
        return [await self.embed(t) for t in texts]

    async def aclose(self) -> None:
        if self._owns_client and self._http_client is not None:
            await self._http_client.aclose()
            self._http_client = None


__all__ = ["CpuOllamaEmbedder", "DEFAULT_EMBED_MODEL", "DEFAULT_OLLAMA_BASE", "Embedder"]
