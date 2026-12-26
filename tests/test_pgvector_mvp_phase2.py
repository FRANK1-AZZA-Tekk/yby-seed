"""Fase 2 — pgvector como base vetorial do MVP (HNSW + iterative_scan)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.yby.edge_sync.schemas import EMBEDDING_DIM
from src.yby.edge_sync.store import PgVectorEdgeStore
from src.yby.obsidian_rag.store import PgVectorObsidianStore
from src.yby_machine.store_pgvector import PgVectorSpecStore

ROOT = Path(__file__).resolve().parents[1]


class _RecordingCursor:
    def __init__(self, executed: list[str]) -> None:
        self._executed = executed

    async def __aenter__(self) -> _RecordingCursor:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> None:
        del params
        self._executed.append(" ".join(sql.split()))

    async def fetchone(self) -> tuple[Any, ...] | None:
        return None

    async def fetchall(self) -> list[tuple[Any, ...]]:
        return []


class _RecordingConn:
    def __init__(self, executed: list[str]) -> None:
        self._executed = executed

    def cursor(self) -> _RecordingCursor:
        return _RecordingCursor(self._executed)

    async def commit(self) -> None:
        return None

    async def close(self) -> None:
        return None


def _factory(executed: list[str]):
    async def _connect() -> _RecordingConn:
        return _RecordingConn(executed)

    return _connect


@pytest.mark.asyncio
async def test_edge_store_cria_hnsw_e_liga_iterative_scan() -> None:
    executed: list[str] = []
    store = PgVectorEdgeStore(dsn="postgresql://local/test", connection_factory=_factory(executed))
    await store.ensure_schema()
    await store.search_similar([0.1] * EMBEDDING_DIM, limit=3)
    joined = " | ".join(executed).lower()
    assert "using hnsw" in joined
    assert "hnsw.iterative_scan" in joined


@pytest.mark.asyncio
async def test_obsidian_store_cria_hnsw_e_liga_iterative_scan() -> None:
    executed: list[str] = []
    store = PgVectorObsidianStore(
        dsn="postgresql://local/test",
        embedding_dim=4,
        connection_factory=_factory(executed),
    )
    await store.ensure_schema()
    await store.hybrid_search("rag", [0.1, 0.2, 0.3, 0.4], limit=2)
    joined = " | ".join(executed).lower()
    assert "using hnsw" in joined
    assert "hnsw.iterative_scan" in joined


@pytest.mark.asyncio
async def test_machine_store_cria_hnsw_e_liga_iterative_scan() -> None:
    executed: list[str] = []
    store = PgVectorSpecStore(dsn="postgresql://local/test", connection_factory=_factory(executed))
    await store.find_similar([0.1] * 128)
    joined = " | ".join(executed).lower()
    assert "using hnsw" in joined
    assert "hnsw.iterative_scan" in joined


def test_doc_mvp_pgvector_marca_legado() -> None:
    doc = (ROOT / "docs" / "VECTOR_STORE_MVP.md").read_text(encoding="utf-8")
    lower = doc.lower()
    assert "pgvector" in lower
    assert "hnsw" in lower
    assert "deprecated" in lower or "obsoleto" in lower or "legado" in lower
    assert "qdrant" in lower
    assert "lancedb" in lower
    assert "migra" in lower
