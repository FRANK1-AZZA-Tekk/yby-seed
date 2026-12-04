"""Regressões da auditoria deep-audit: DLP, VRAM pin e fallback offline."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from src.evo.sanitize import REDACTED, sanitize_text
from src.security.cloud_sanitizer import sanitize_for_cloud
from src.yby_scout.research.dossier_builder import build_evidence_dossier
from src.yby_scout.research.embedder import CpuOllamaEmbedder
from src.yby_scout.research.repository import SourceRecord


def test_sanitize_redacts_tavily_mqtt_and_db_url_passwords() -> None:
    raw = (
        "TAVILY_API_KEY=tvly-secret-value-12345 "
        "MQTT_PASSWORD=hunter2secret "
        "DATABASE_URL=postgresql://user:SuperSecretPass@192.168.1.5:5432/yby "
        "YBY_REDIS_URL=redis://:redisPass@127.0.0.1:6379/0"
    )
    cleaned = sanitize_text(raw)
    assert "tvly-secret-value-12345" not in cleaned
    assert "hunter2secret" not in cleaned
    assert "SuperSecretPass" not in cleaned
    assert "redisPass" not in cleaned
    assert REDACTED in cleaned

    cloud = sanitize_for_cloud(raw)
    assert "tvly-secret" not in cloud.text
    assert "SuperSecretPass" not in cloud.text
    assert "192.168.1.5" not in cloud.text
    # URL inteira pode ser redigida como secret; IP não deve sobrar.


def test_sanitize_redacts_tailscale_ipv6_and_agent_paths() -> None:
    raw = (
        "peer fd7a:115c:a1e0::1 path=/agent/repos/yby-seed/.env "
        "and ./ .env backup"
    )
    # Normaliza para cobrir dotenv_path
    raw = "peer fd7a:115c:a1e0::1 path=/agent/repos/yby-seed/.env and .env"
    result = sanitize_for_cloud(raw)
    assert "fd7a:115c:a1e0::1" not in result.text
    assert "/agent/repos" not in result.text
    assert "[IP_REDACTED]" in result.text
    assert "[PATH_REDACTED]" in result.text


@pytest.mark.asyncio
async def test_cpu_embedder_sends_num_gpu_zero_and_keep_alive_zero() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["json"] = request.read()
        return httpx.Response(
            200,
            json={"embedding": [0.1] * 768},
            request=request,
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    embedder = CpuOllamaEmbedder(http_client=client, dim=768)
    vec = await embedder.embed("ping")
    await client.aclose()
    assert len(vec) == 768
    body = seen["json"].decode("utf-8")
    assert '"num_gpu": 0' in body or '"num_gpu":0' in body
    assert "keep_alive" in body


class _FakeRepo:
    async def search_similar_sources(self, *_a: Any, **_k: Any) -> list[SourceRecord]:
        raise RuntimeError("ollama/pg down")


@pytest.mark.asyncio
async def test_dossier_survives_embed_failure_with_local_docs(tmp_path: Any) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "note.md").write_text("quantization edge AI ESP32 local", encoding="utf-8")

    class BoomEmbedder:
        async def embed(self, text: str) -> list[float]:
            raise httpx.ConnectError("offline")

    async def offgrid_true(**_k: Any) -> bool:
        return True

    md, items = await build_evidence_dossier(
        "quantization ESP32",
        max_sources=5,
        repository=_FakeRepo(),  # type: ignore[arg-type]
        embedder=BoomEmbedder(),
        offgrid_checker=offgrid_true,
        environ={"YBY_OFFGRID_MODE": "true"},
        docs_root=docs,
    )
    assert items
    assert items[0]["tag"] == "[SRC-01]"
    assert "quantization" in md.casefold() or "ESP32" in md
