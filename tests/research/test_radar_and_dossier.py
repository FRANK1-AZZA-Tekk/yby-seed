"""Testes offline do radar e dossiê (Fase 2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from src.yby_scout.research.dossier_builder import (
    EXCERPT_MAX_CHARS,
    EvidenceDossierBuilder,
    build_evidence_dossier,
    format_src_tag,
    truncate_excerpt,
)
from src.yby_scout.research.extract import html_to_markdown
from src.yby_scout.research.radar_harvester import RadarHarvester, parse_feed_entries
from src.yby_scout.research.repository import EMBEDDING_DIM, SourceCreate, SourceRecord


def _vec(seed: float = 0.01) -> list[float]:
    return [float((i + 1) * seed) % 1.0 for i in range(EMBEDDING_DIM)]


class FakeEmbedder:
    async def embed(self, text: str) -> list[float]:
        return _vec(0.02 if "quant" in text.casefold() else 0.01)


class FakeRepo:
    def __init__(self) -> None:
        self.upserts: list[tuple[SourceCreate, list[float] | None]] = []
        self._sources: list[SourceRecord] = []

    async def upsert_source(
        self,
        source: SourceCreate,
        embedding: list[float] | None = None,
    ) -> tuple[SourceRecord, str]:
        self.upserts.append((source, embedding))
        record = SourceRecord(
            id=len(self.upserts),
            url=source.url,
            domain=source.domain or "github.com",
            trust_tier=source.trust_tier,
            title=source.title,
            content_md=source.content_md,
            content_hash="deadbeef",
        )
        self._sources.append(record)
        return record, "inserted"

    async def search_similar_sources(
        self,
        query_embedding: list[float],
        *,
        limit: int = 5,
        min_score: float = 0.0,
    ) -> list[SourceRecord]:
        return self._sources[:limit]


def test_html_to_markdown_fallback_strips_tags() -> None:
    html = """
    <html><head><style>.x{color:red}</style><script>alert(1)</script></head>
    <body><h1>Release Notes</h1><p>Quantization for <b>edge AI</b>.</p>
    <a href="https://example.com/a">link</a></body></html>
    """
    md = html_to_markdown(html)
    assert "Release Notes" in md
    assert "Quantization" in md
    assert "alert(1)" not in md
    assert "color:red" not in md


def test_parse_atom_and_rss_feeds() -> None:
    atom = """<?xml version="1.0"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <title>ESP32 LoRa edge AI</title>
        <link href="https://simonwillison.net/2026/esp32" rel="alternate"/>
        <summary>Notes on ESP32 and LoRa</summary>
      </entry>
    </feed>
    """
    entries = parse_feed_entries(atom)
    assert len(entries) == 1
    assert entries[0]["url"].endswith("/esp32")

    rss = """<?xml version="1.0"?>
    <rss version="2.0"><channel>
      <item>
        <title>MoE quantization</title>
        <link>https://arxiv.org/abs/2401.00001</link>
        <description>edge AI paper</description>
      </item>
    </channel></rss>
    """
    rss_entries = parse_feed_entries(rss)
    assert rss_entries[0]["title"] == "MoE quantization"


@pytest.mark.asyncio
async def test_harvest_offline_skips_http() -> None:
    calls = {"http": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["http"] += 1
        return httpx.Response(500, request=request)

    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)

    async def offgrid_true(**_kwargs: Any) -> bool:
        return True

    repo = FakeRepo()
    harvester = RadarHarvester(
        repository=repo,  # type: ignore[arg-type]
        embedder=FakeEmbedder(),
        http_client=client,
        offgrid_checker=offgrid_true,
        environ={"YBY_OFFGRID_MODE": "true"},
    )
    result = await harvester.harvest()
    assert result == []
    assert calls["http"] == 0
    assert repo.upserts == []
    await client.aclose()


@pytest.mark.asyncio
async def test_harvest_online_persists_github_release() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/releases"):
            return httpx.Response(
                200,
                json=[
                    {
                        "html_url": "https://github.com/ollama/ollama/releases/tag/v0.1",
                        "name": "v0.1",
                        "tag_name": "v0.1",
                        "body": "Quantization and edge AI improvements",
                    }
                ],
                request=request,
            )
        if path.endswith("/security-advisories"):
            return httpx.Response(200, json=[], request=request)
        if "feed" in str(request.url) or "atom" in str(request.url) or "rss" in str(request.url):
            return httpx.Response(
                200,
                text="<?xml version='1.0'?><rss version='2.0'><channel></channel></rss>",
                request=request,
            )
        return httpx.Response(404, request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def offgrid_false(**_kwargs: Any) -> bool:
        return False

    repo = FakeRepo()
    harvester = RadarHarvester(
        repository=repo,  # type: ignore[arg-type]
        embedder=FakeEmbedder(),
        http_client=client,
        offgrid_checker=offgrid_false,
        environ={},
        github_repos=["ollama/ollama"],
        rss_feeds=[],
    )
    records = await harvester.harvest(limit_per_source=1)
    assert len(records) == 1
    assert len(repo.upserts) == 1
    source, embedding = repo.upserts[0]
    assert source.url.endswith("/v0.1")
    assert source.trust_tier == 1
    assert embedding is not None
    assert len(embedding) == EMBEDDING_DIM
    await client.aclose()


@pytest.mark.asyncio
async def test_build_evidence_dossier_src_tags_and_offline(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "edge-quantization.md").write_text(
        "Notas locais sobre quantization e edge AI no ESP32.\n" + ("word " * 1000),
        encoding="utf-8",
    )

    repo = FakeRepo()
    repo._sources = [
        SourceRecord(
            id=1,
            url="https://github.com/ggml-org/llama.cpp",
            domain="github.com",
            trust_tier=1,
            title="llama.cpp",
            content_md="Quantization MoE for edge AI " + ("x" * 5000),
            content_hash="aa",
            score=0.88,
        ),
        SourceRecord(
            id=2,
            url="https://huggingface.co/blog/quantization",
            domain="huggingface.co",
            trust_tier=2,
            title="HF Quant",
            content_md="Blog post",
            content_hash="bb",
            score=0.7,
        ),
    ]

    cloud_hits = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        cloud_hits["n"] += 1
        return httpx.Response(200, json={"results": []}, request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def offgrid_true(**_kwargs: Any) -> bool:
        return True

    md, items = await build_evidence_dossier(
        "quantization edge AI ESP32",
        max_sources=15,
        repository=repo,  # type: ignore[arg-type]
        embedder=FakeEmbedder(),
        http_client=client,
        offgrid_checker=offgrid_true,
        environ={
            "YBY_OFFGRID_MODE": "true",
            "TAVILY_API_KEY": "tvly-secret",
            "OPENROUTER_API_KEY": "or-secret",
        },
        docs_root=docs,
    )
    await client.aclose()

    assert cloud_hits["n"] == 0
    assert items
    assert items[0]["tag"] == "[SRC-01]"
    for i, item in enumerate(items, start=1):
        assert item["tag"] == format_src_tag(i)
        assert len(item["excerpt"]) <= EXCERPT_MAX_CHARS
        assert f"{item['tag']}" in md
    assert "[SRC-01]" in md
    # tags continuous without gaps
    expected = [format_src_tag(i) for i in range(1, len(items) + 1)]
    assert [x["tag"] for x in items] == expected


def test_truncate_excerpt_and_src_format() -> None:
    assert format_src_tag(1) == "[SRC-01]"
    assert format_src_tag(15) == "[SRC-15]"
    long = "a" * 5000
    cut = truncate_excerpt(long)
    assert len(cut) <= EXCERPT_MAX_CHARS
    assert cut.endswith("…")


@pytest.mark.asyncio
async def test_dossier_builder_caps_at_15(tmp_path: Path) -> None:
    repo = FakeRepo()
    repo._sources = [
        SourceRecord(
            id=i,
            url=f"https://github.com/org/repo-{i}",
            domain="github.com",
            trust_tier=1,
            title=f"r{i}",
            content_md=f"quantization {i}",
            content_hash=str(i),
            score=1.0 - (i * 0.01),
        )
        for i in range(1, 25)
    ]

    async def offgrid_true(**_kwargs: Any) -> bool:
        return True

    builder = EvidenceDossierBuilder(
        repository=repo,  # type: ignore[arg-type]
        embedder=FakeEmbedder(),
        offgrid_checker=offgrid_true,
        docs_root=tmp_path,
    )
    _md, items = await builder.build_evidence_dossier("quantization", max_sources=20)
    assert len(items) <= 15
    assert items[-1]["tag"] == format_src_tag(len(items))
