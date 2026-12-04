"""Testes offline do ResearchRepository (Fase 1) com fake Postgres."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest
from pydantic import ValidationError

from src.yby_scout.research.repository import (
    EMBEDDING_DIM,
    CouncilDebateRecord,
    ResearchRepository,
    SourceCreate,
    SourceRecord,
    _sha256_text,
)


def _vec(seed: float = 0.01) -> list[float]:
    return [float((i + 1) * seed) for i in range(EMBEDDING_DIM)]


class FakeAsyncCursor:
    def __init__(self, store: dict[str, dict[str, Any]], executed: list[str]) -> None:
        self._store = store
        self._executed = executed
        self._last_one: tuple[Any, ...] | None = None
        self._last_all: list[tuple[Any, ...]] = []
        self._next_id = 1 + max((int(v["id"]) for v in store.values()), default=0)

    async def __aenter__(self) -> FakeAsyncCursor:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> None:
        compact = " ".join(sql.split())
        self._executed.append(compact)
        upper = compact.upper()
        self._last_one = None
        self._last_all = []

        if "FROM YBY_RESEARCH.SOURCES WHERE URL" in upper and params is not None:
            row = self._store.get(str(params[0]))
            if row:
                self._last_one = (
                    row["id"],
                    row["url"],
                    row["domain"],
                    row["trust_tier"],
                    row["title"],
                    row["content_md"],
                    row["content_hash"],
                    row["fetched_at"],
                    row["last_verified_at"],
                )
            return

        if "UPDATE YBY_RESEARCH.SOURCES SET LAST_VERIFIED_AT" in upper and params is not None:
            for row in self._store.values():
                if int(row["id"]) == int(params[0]):
                    row["last_verified_at"] = datetime.now(timezone.utc)
                    self._last_one = (
                        row["id"],
                        row["url"],
                        row["domain"],
                        row["trust_tier"],
                        row["title"],
                        row["content_md"],
                        row["content_hash"],
                        row["fetched_at"],
                        row["last_verified_at"],
                    )
                    return
            return

        if "INSERT INTO YBY_RESEARCH.SOURCES" in upper and params is not None:
            url = str(params[0])
            existing = self._store.get(url)
            now = datetime.now(timezone.utc)
            if existing is None:
                row = {
                    "id": self._next_id,
                    "url": url,
                    "domain": params[1],
                    "trust_tier": params[2],
                    "title": params[3],
                    "content_md": params[4],
                    "content_hash": params[5],
                    "embedding": params[6],
                    "fetched_at": now,
                    "last_verified_at": now,
                }
                self._next_id += 1
                self._store[url] = row
            else:
                existing.update(
                    {
                        "domain": params[1],
                        "trust_tier": params[2],
                        "title": params[3],
                        "content_md": params[4],
                        "content_hash": params[5],
                        "embedding": params[6],
                        "last_verified_at": now,
                    }
                )
                row = existing
            self._last_one = (
                row["id"],
                row["url"],
                row["domain"],
                row["trust_tier"],
                row["title"],
                row["content_md"],
                row["content_hash"],
                row["fetched_at"],
                row["last_verified_at"],
            )
            return

        if "ORDER BY EMBEDDING <=>" in upper and "YBY_RESEARCH.SOURCES" in upper:
            for row in self._store.values():
                self._last_all.append(
                    (
                        row["id"],
                        row["url"],
                        row["domain"],
                        row["trust_tier"],
                        row["title"],
                        row["content_md"],
                        row["content_hash"],
                        row["fetched_at"],
                        row["last_verified_at"],
                        0.91,
                    )
                )
            return

        if "YBY_RESEARCH.EVOLUTION_LOG" in upper:
            self._last_all = []
            return

    async def fetchone(self) -> tuple[Any, ...] | None:
        return self._last_one

    async def fetchall(self) -> list[tuple[Any, ...]]:
        return self._last_all


class FakeAsyncPgConnection:
    def __init__(self, store: dict[str, dict[str, Any]], executed: list[str]) -> None:
        self._store = store
        self._executed = executed
        self.closed = False

    def cursor(self) -> FakeAsyncCursor:
        return FakeAsyncCursor(self._store, self._executed)

    async def commit(self) -> None:
        return None

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_upsert_dedup_by_content_hash_skips_embedding() -> None:
    store: dict[str, dict[str, Any]] = {}
    executed: list[str] = []

    async def factory() -> FakeAsyncPgConnection:
        return FakeAsyncPgConnection(store, executed)

    repo = ResearchRepository(dsn="postgresql://local/test", connection_factory=factory)
    source = SourceCreate(
        url="https://github.com/ollama/ollama/releases/tag/v1",
        domain="github.com",
        trust_tier=1,
        title="v1",
        content_md="# release\n\nbody",
    )
    record, outcome = await repo.upsert_source(source, embedding=_vec())
    assert outcome == "inserted"
    assert record.content_hash == _sha256_text(source.content_md)

    record2, outcome2 = await repo.upsert_source(source, embedding=None)
    assert outcome2 == "unchanged"
    assert record2.id == record.id
    assert not any("INSERT INTO yby_research.sources" in s.lower() and "ON CONFLICT" in s.upper() for s in executed[-2:])


@pytest.mark.asyncio
async def test_upsert_updates_when_hash_changes() -> None:
    store: dict[str, dict[str, Any]] = {}
    executed: list[str] = []

    async def factory() -> FakeAsyncPgConnection:
        return FakeAsyncPgConnection(store, executed)

    repo = ResearchRepository(dsn="postgresql://local/test", connection_factory=factory)
    first = SourceCreate(
        url="https://example.com/a",
        domain="example.com",
        content_md="versão 1",
    )
    await repo.upsert_source(first, embedding=_vec(0.01))
    second = SourceCreate(
        url="https://example.com/a",
        domain="example.com",
        content_md="versão 2 alterada",
    )
    record, outcome = await repo.upsert_source(second, embedding=_vec(0.02))
    assert outcome == "updated"
    assert record.content_md == "versão 2 alterada"
    assert record.content_hash == _sha256_text("versão 2 alterada")


@pytest.mark.asyncio
async def test_export_debate_to_obsidian(tmp_path: Any) -> None:
    async def factory() -> FakeAsyncPgConnection:
        return FakeAsyncPgConnection({}, [])

    repo = ResearchRepository(
        dsn="postgresql://local/test",
        connection_factory=factory,
        vault_root=tmp_path,
    )
    debate = CouncilDebateRecord(
        id=7,
        topic="Quantização no edge",
        problem_summary="VRAM 4GB",
        models_used=["qwen2.5-coder:3b"],
        transcript=[{"role": "assistant", "text": "ok"}],
        consensus_spec="Usar nomic-embed-text em CPU.",
        status="approved",
    )
    sources = [
        (
            "[SRC-01]",
            SourceRecord(
                id=1,
                url="https://github.com/ollama/ollama",
                domain="github.com",
                trust_tier=1,
                title="Ollama",
                content_md="docs",
                content_hash="abc",
            ),
        )
    ]
    path = await repo.export_debate_to_obsidian(
        debate,
        sources,
        now=datetime(2026, 3, 26, tzinfo=timezone.utc),
    )
    text = path.read_text(encoding="utf-8")
    assert path.name == "2026-03-26-quantizacao-no-edge.md"
    assert path.parent.name == "04-Evolucao"
    assert text.startswith("---\n")
    assert "offline_ready: true" in text
    assert "Usar nomic-embed-text em CPU." in text
    assert "[SRC-01]" in text


def test_pydantic_schemas_forbid_extras() -> None:
    with pytest.raises(ValidationError):
        SourceCreate(url="https://x", content_md="a", extra_field=1)  # type: ignore[call-arg]
    src = SourceCreate(url="https://x.test/a", content_md="hello")
    assert src.trust_tier == 2
    assert src.domain == ""
