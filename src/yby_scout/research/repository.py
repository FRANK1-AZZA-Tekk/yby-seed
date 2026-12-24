"""Persistência async do schema yby_research (pgvector + export Obsidian)."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import unicodedata
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator

EMBEDDING_DIM = 768
UpsertOutcome = Literal["inserted", "updated", "unchanged"]

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_VAULT = _REPO_ROOT / "docs" / "yby-vault-template"
_EVOLUCAO_DIR = "04-Evolucao"
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _format_pgvector(vec: Sequence[float] | None) -> str | None:
    if vec is None:
        return None
    formatted: list[str] = []
    for raw in vec:
        val = float(raw)
        if not math.isfinite(val):
            raise ValueError("embedding contém valor não finito (NaN/Inf)")
        formatted.append(f"{val:.6f}")
    return "[" + ",".join(formatted) + "]"


def _slugify(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = _SLUG_RE.sub("-", ascii_text.casefold()).strip("-")
    return (slug[:80].rstrip("-") if slug else "debate") or "debate"


def _parse_json_value(raw: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if raw is None or raw == "":
        return {}
    try:
        return json.loads(str(raw))
    except (json.JSONDecodeError, TypeError):
        return {}


def _domain_from_url(url: str) -> str:
    host = urlparse(url).hostname or ""
    return host.casefold().removeprefix("www.")


class SourceCreate(BaseModel):
    """Payload de escrita de fonte confiável (hash calculado no repositório)."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(..., min_length=1)
    domain: str = Field(default="", min_length=0)
    trust_tier: int = Field(default=2, ge=1, le=5)
    title: str | None = None
    content_md: str = Field(..., min_length=1)

    @field_validator("url")
    @classmethod
    def _strip_url(cls, value: str) -> str:
        url = value.strip()
        if not url:
            raise ValueError("url não pode ser vazia")
        return url

    @field_validator("domain")
    @classmethod
    def _strip_domain(cls, value: str) -> str:
        return value.strip()


class SourceRecord(BaseModel):
    """Linha persistida em yby_research.sources."""

    model_config = ConfigDict(extra="forbid")

    id: int
    url: str
    domain: str
    trust_tier: int = 2
    title: str | None = None
    content_md: str
    content_hash: str
    embedding: list[float] | None = None
    fetched_at: datetime | None = None
    last_verified_at: datetime | None = None
    score: float | None = None


class CouncilDebateRecord(BaseModel):
    """Debate do conselho noturno."""

    model_config = ConfigDict(extra="forbid")

    id: int
    topic: str
    problem_summary: str
    models_used: list[Any] | dict[str, Any]
    transcript: list[Any] | dict[str, Any]
    consensus_spec: str
    status: str = "pending"
    created_at: datetime | None = None


class EvolutionLogRecord(BaseModel):
    """Histórico de evolução aplicada a um repositório."""

    model_config = ConfigDict(extra="forbid")

    id: int
    debate_id: int | None = None
    repo_name: str
    branch_name: str
    pr_url: str | None = None
    pytest_passed: bool = False
    tests_count: int | None = None
    outcome_notes: str | None = None
    embedding: list[float] | None = None
    applied_at: datetime | None = None
    score: float | None = None


class ResearchRepository:
    """Acesso async ao schema yby_research via psycopg (connection_factory injetável)."""

    def __init__(
        self,
        dsn: str,
        *,
        connection_factory: Callable[[], Awaitable[Any]] | None = None,
        vault_root: Path | None = None,
        embedding_dim: int = EMBEDDING_DIM,
    ) -> None:
        self.dsn = dsn
        self.embedding_dim = int(embedding_dim)
        self._connection_factory = connection_factory
        self.vault_root = Path(vault_root) if vault_root is not None else _DEFAULT_VAULT

    async def _connect(self) -> Any:
        if self._connection_factory is not None:
            return await self._connection_factory()
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeError(
                "Dependência opcional 'psycopg' não instalada. "
                "Instale com `pip install -r requirements-mesh.txt` ou extra mesh."
            ) from exc
        return await psycopg.AsyncConnection.connect(self.dsn)

    async def ensure_schema(self) -> None:
        migration = _REPO_ROOT / "migrations" / "004_yby_research_schema.sql"
        sql = migration.read_text(encoding="utf-8")
        conn = await self._connect()
        try:
            async with conn.cursor() as cur:
                await cur.execute(sql)
            await conn.commit()
        finally:
            await conn.close()

    def _validate_embedding(self, embedding: Sequence[float] | None) -> list[float]:
        if embedding is None:
            raise ValueError("embedding obrigatório quando a fonte é nova ou o conteúdo mudou")
        vec = [float(x) for x in embedding]
        if len(vec) != self.embedding_dim:
            raise ValueError(
                f"embedding deve ter dimensão {self.embedding_dim}, recebido {len(vec)}"
            )
        if any(not math.isfinite(v) for v in vec):
            raise ValueError("embedding contém valor não finito (NaN/Inf)")
        return vec

    async def upsert_source(
        self,
        source: SourceCreate,
        embedding: Sequence[float] | None = None,
    ) -> tuple[SourceRecord, UpsertOutcome]:
        content_hash = _sha256_text(source.content_md)
        domain = source.domain.strip() or _domain_from_url(source.url)
        conn = await self._connect()
        try:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id, url, domain, trust_tier, title, content_md, content_hash,
                           fetched_at, last_verified_at
                    FROM yby_research.sources
                    WHERE url = %s
                    """,
                    (source.url,),
                )
                existing = await cur.fetchone()
                if existing is not None and str(existing[6]) == content_hash:
                    await cur.execute(
                        """
                        UPDATE yby_research.sources
                        SET last_verified_at = NOW()
                        WHERE id = %s
                        RETURNING id, url, domain, trust_tier, title, content_md, content_hash,
                                  fetched_at, last_verified_at
                        """,
                        (int(existing[0]),),
                    )
                    row = await cur.fetchone()
                    await conn.commit()
                    return self._row_to_source(row), "unchanged"

                vec = self._validate_embedding(embedding)
                vec_literal = _format_pgvector(vec)
                await cur.execute(
                    """
                    INSERT INTO yby_research.sources (
                        url, domain, trust_tier, title, content_md, content_hash, embedding
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s::vector)
                    ON CONFLICT (url) DO UPDATE SET
                        domain = EXCLUDED.domain,
                        trust_tier = EXCLUDED.trust_tier,
                        title = EXCLUDED.title,
                        content_md = EXCLUDED.content_md,
                        content_hash = EXCLUDED.content_hash,
                        embedding = EXCLUDED.embedding,
                        last_verified_at = NOW()
                    RETURNING id, url, domain, trust_tier, title, content_md, content_hash,
                              fetched_at, last_verified_at
                    """,
                    (
                        source.url,
                        domain,
                        int(source.trust_tier),
                        source.title,
                        source.content_md,
                        content_hash,
                        vec_literal,
                    ),
                )
                row = await cur.fetchone()
            await conn.commit()
            outcome: UpsertOutcome = "updated" if existing is not None else "inserted"
            return self._row_to_source(row), outcome
        finally:
            await conn.close()

    async def search_similar_sources(
        self,
        query_embedding: Sequence[float],
        *,
        limit: int = 5,
        min_score: float = 0.0,
    ) -> list[SourceRecord]:
        vec = self._validate_embedding(query_embedding)
        vec_literal = _format_pgvector(vec)
        conn = await self._connect()
        try:
            async with conn.cursor() as cur:
                await cur.execute("SET hnsw.iterative_scan = relaxed_order")
                await cur.execute(
                    """
                    SELECT id, url, domain, trust_tier, title, content_md, content_hash,
                           fetched_at, last_verified_at,
                           1.0 - (embedding <=> %s::vector) AS score
                    FROM yby_research.sources
                    WHERE embedding IS NOT NULL
                    ORDER BY embedding <=> %s::vector ASC
                    LIMIT %s
                    """,
                    (vec_literal, vec_literal, max(1, int(limit))),
                )
                rows = await cur.fetchall()
            out: list[SourceRecord] = []
            for row in rows:
                record = self._row_to_source(row[:9], score=float(row[9]) if row[9] is not None else None)
                if record.score is not None and record.score < min_score:
                    continue
                out.append(record)
            return out
        finally:
            await conn.close()

    async def check_past_evolutions(
        self,
        query_embedding: Sequence[float],
        *,
        limit: int = 5,
        only_failed: bool = True,
    ) -> list[EvolutionLogRecord]:
        vec = self._validate_embedding(query_embedding)
        vec_literal = _format_pgvector(vec)
        failed_clause = "AND pytest_passed = FALSE" if only_failed else ""
        conn = await self._connect()
        try:
            async with conn.cursor() as cur:
                await cur.execute("SET hnsw.iterative_scan = relaxed_order")
                await cur.execute(
                    f"""
                    SELECT id, debate_id, repo_name, branch_name, pr_url, pytest_passed,
                           tests_count, outcome_notes, applied_at,
                           1.0 - (embedding <=> %s::vector) AS score
                    FROM yby_research.evolution_log
                    WHERE embedding IS NOT NULL
                    {failed_clause}
                    ORDER BY embedding <=> %s::vector ASC
                    LIMIT %s
                    """,
                    (vec_literal, vec_literal, max(1, int(limit))),
                )
                rows = await cur.fetchall()
            out: list[EvolutionLogRecord] = []
            for row in rows:
                out.append(
                    EvolutionLogRecord(
                        id=int(row[0]),
                        debate_id=int(row[1]) if row[1] is not None else None,
                        repo_name=str(row[2]),
                        branch_name=str(row[3]),
                        pr_url=str(row[4]) if row[4] is not None else None,
                        pytest_passed=bool(row[5]),
                        tests_count=int(row[6]) if row[6] is not None else None,
                        outcome_notes=str(row[7]) if row[7] is not None else None,
                        applied_at=row[8],
                        score=float(row[9]) if row[9] is not None else None,
                    )
                )
            return out
        finally:
            await conn.close()

    async def export_debate_to_obsidian(
        self,
        debate: CouncilDebateRecord,
        sources_with_tags: Sequence[tuple[str, SourceRecord | Mapping[str, Any]]],
        *,
        now: datetime | None = None,
    ) -> Path:
        stamp = now or datetime.now(timezone.utc)
        day = stamp.strftime("%Y-%m-%d")
        slug = _slugify(debate.topic)
        out_dir = self.vault_root / _EVOLUCAO_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{day}-{slug}.md"

        citation_lines: list[str] = []
        for tag, source in sources_with_tags:
            if isinstance(source, SourceRecord):
                url = source.url
                title = source.title or source.domain
                domain = source.domain
                tier = source.trust_tier
            else:
                url = str(source.get("url", ""))
                title = str(source.get("title") or source.get("domain") or url)
                domain = str(source.get("domain", ""))
                tier = int(source.get("trust_tier", 2))
            citation_lines.append(
                f"- {tag} [{title}]({url}) — domínio `{domain}`, trust_tier={tier}"
            )

        frontmatter = (
            "---\n"
            f"type: evolution\n"
            f"debate_id: {debate.id}\n"
            f"topic: {json.dumps(debate.topic, ensure_ascii=False)}\n"
            f"status: {debate.status}\n"
            f"offline_ready: true\n"
            f"tags:\n"
            f"  - yby-research\n"
            f"  - evolution\n"
            f"  - council\n"
            "---\n\n"
        )
        body = (
            f"# {debate.topic}\n\n"
            f"> [!info] Spec aprovada\n"
            f"> Debate `{debate.id}` — status `{debate.status}`.\n\n"
            f"## Spec\n\n"
            f"{debate.consensus_spec.strip()}\n\n"
            f"## Citações\n\n"
            + ("\n".join(citation_lines) if citation_lines else "_Sem citações._")
            + "\n"
        )
        path.write_text(frontmatter + body, encoding="utf-8")
        return path

    @staticmethod
    def _row_to_source(
        row: Sequence[Any] | None,
        *,
        score: float | None = None,
    ) -> SourceRecord:
        if row is None:
            raise RuntimeError("linha de fonte ausente após upsert")
        return SourceRecord(
            id=int(row[0]),
            url=str(row[1]),
            domain=str(row[2]),
            trust_tier=int(row[3]),
            title=str(row[4]) if row[4] is not None else None,
            content_md=str(row[5]),
            content_hash=str(row[6]),
            fetched_at=row[7],
            last_verified_at=row[8],
            score=score,
        )


def create_research_repository_from_env(
    environ: Mapping[str, str] | None = None,
    *,
    vault_root: Path | None = None,
) -> ResearchRepository:
    source = environ if environ is not None else os.environ
    dsn = (source.get("YBY_PGVECTOR_DSN") or source.get("YBY_DATABASE_URL") or "").strip()
    if not dsn:
        raise RuntimeError("Defina YBY_PGVECTOR_DSN ou YBY_DATABASE_URL")
    return ResearchRepository(dsn=dsn, vault_root=vault_root)


__all__ = [
    "EMBEDDING_DIM",
    "CouncilDebateRecord",
    "EvolutionLogRecord",
    "ResearchRepository",
    "SourceCreate",
    "SourceRecord",
    "UpsertOutcome",
    "create_research_repository_from_env",
    "_sha256_text",
]
