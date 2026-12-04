"""Montagem de dossiê de evidências com tags [SRC-XX], offline-first."""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from src.yby_scout.research.embedder import CpuOllamaEmbedder, Embedder
from src.yby_scout.research.offgrid import is_offgrid_mode
from src.yby_scout.research.repository import ResearchRepository, SourceRecord

logger = logging.getLogger(__name__)

TRUSTED_DOMAINS: frozenset[str] = frozenset(
    {
        "github.com",
        "api.github.com",
        "huggingface.co",
        "arxiv.org",
        "export.arxiv.org",
        "rss.arxiv.org",
        "simonwillison.net",
        "tldrsec.com",
        "docs.ollama.com",
        "ollama.com",
        "langchain.dev",
        "python.langchain.com",
        "litellm.ai",
        "docs.litellm.ai",
        "espressif.com",
        "docs.espressif.com",
        "mosquitto.org",
        "local",
    }
)

EXCERPT_MAX_CHARS = 3200  # ~800 tokens (heurística 4 chars/token)
DEFAULT_MAX_SOURCES = 15
OffgridChecker = Callable[..., Awaitable[bool]]


def format_src_tag(index: int) -> str:
    """Formata tag estrita [SRC-01] … [SRC-15]."""

    if index < 1:
        raise ValueError("índice de fonte deve ser >= 1")
    return f"[SRC-{index:02d}]"


def truncate_excerpt(text: str, *, max_chars: int = EXCERPT_MAX_CHARS) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 1].rstrip() + "…"


def _domain_of(url: str) -> str:
    if url.startswith("file://") or (not urlparse(url).scheme and "/" in url):
        return "local"
    host = urlparse(url).hostname or ""
    return host.casefold().removeprefix("www.")


def is_trusted_domain(url: str, *, allowlist: frozenset[str] = TRUSTED_DOMAINS) -> bool:
    domain = _domain_of(url)
    if domain == "local" or domain in allowlist:
        return True
    return any(domain.endswith("." + d) for d in allowlist)


def _lexical_score(topic: str, text: str) -> float:
    tokens = [t for t in re.split(r"[^\w]+", topic.casefold()) if len(t) > 2]
    if not tokens:
        return 0.0
    hay = text.casefold()
    hits = sum(1 for t in tokens if t in hay)
    return hits / len(tokens)


class EvidenceDossierBuilder:
    """Combina pgvector + docs locais (+ APIs opcionais) em dossiê numerado."""

    def __init__(
        self,
        repository: ResearchRepository,
        *,
        embedder: Embedder | None = None,
        http_client: httpx.AsyncClient | None = None,
        offgrid_checker: OffgridChecker | None = None,
        environ: Mapping[str, str] | None = None,
        docs_root: Path | None = None,
    ) -> None:
        self.repository = repository
        self.embedder = embedder or CpuOllamaEmbedder()
        self._http_client = http_client
        self._owns_client = http_client is None
        self._offgrid_checker = offgrid_checker or is_offgrid_mode
        self._environ = environ
        repo_root = Path(__file__).resolve().parents[3]
        self.docs_root = Path(docs_root) if docs_root is not None else repo_root / "docs"

    async def _client(self) -> httpx.AsyncClient:
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(timeout=30.0, follow_redirects=True)
        return self._http_client

    async def build_evidence_dossier(
        self,
        topic: str,
        max_sources: int = DEFAULT_MAX_SOURCES,
    ) -> tuple[str, list[dict[str, Any]]]:
        cap = max(1, min(int(max_sources), DEFAULT_MAX_SOURCES))
        offgrid = await self._offgrid_checker(redis_client=None, environ=self._environ)

        candidates: list[dict[str, Any]] = []
        if not offgrid:
            candidates.extend(await self._fetch_online_candidates(topic, limit=cap))

        similar: list[SourceRecord] = []
        try:
            query_embedding = await self.embedder.embed(topic)
            similar = await self.repository.search_similar_sources(
                query_embedding, limit=cap
            )
        except Exception as exc:  # noqa: BLE001 — offline/local docs ainda funcionam
            logger.warning(
                "embed/pgvector indisponível no dossiê (%s) — só docs locais",
                type(exc).__name__,
            )
        for record in similar:
            candidates.append(self._from_source_record(record, score=record.score or 0.0))

        candidates.extend(await asyncio.to_thread(self._scan_local_docs, topic, limit=cap))

        merged = self._merge_rank(candidates, limit=cap)
        numbered = self._number_sources(merged)
        markdown = self._render_markdown(topic, numbered)
        return markdown, numbered

    def _from_source_record(self, record: SourceRecord, *, score: float) -> dict[str, Any]:
        return {
            "url": record.url,
            "domain": record.domain,
            "trust_tier": record.trust_tier,
            "title": record.title or record.domain,
            "excerpt": truncate_excerpt(record.content_md),
            "score": float(score),
        }

    def _scan_local_docs(self, topic: str, *, limit: int) -> list[dict[str, Any]]:
        root = self.docs_root
        if not root.is_dir():
            return []
        hits: list[dict[str, Any]] = []
        for path in sorted(root.rglob("*.md")):
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            score = _lexical_score(topic, text)
            if score <= 0:
                continue
            rel = path.as_posix()
            hits.append(
                {
                    "url": f"file://{rel}",
                    "domain": "local",
                    "trust_tier": 1,
                    "title": path.stem,
                    "excerpt": truncate_excerpt(text),
                    "score": score,
                }
            )
        hits.sort(key=lambda item: (-float(item["score"]), int(item["trust_tier"])))
        return hits[:limit]

    async def _fetch_online_candidates(self, topic: str, *, limit: int) -> list[dict[str, Any]]:
        source = self._environ if self._environ is not None else os.environ
        tavily = (source.get("TAVILY_API_KEY") or "").strip()
        openrouter = (source.get("OPENROUTER_API_KEY") or "").strip()
        out: list[dict[str, Any]] = []
        if tavily:
            out.extend(await self._tavily_search(topic, api_key=tavily, limit=limit))
        elif openrouter:
            out.extend(await self._perplexity_sonar(topic, api_key=openrouter, limit=limit))
        return [c for c in out if is_trusted_domain(str(c["url"]))][:limit]

    async def _tavily_search(
        self,
        topic: str,
        *,
        api_key: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        client = await self._client()
        try:
            resp = await client.post(
                "https://api.tavily.com/search",
                json={
                    "api_key": api_key,
                    "query": topic,
                    "max_results": limit,
                    "include_domains": sorted(TRUSTED_DOMAINS - {"local"}),
                },
            )
            if resp.status_code >= 400:
                logger.warning("Tavily HTTP %s", resp.status_code)
                return []
            payload = resp.json()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Tavily falhou: %s", type(exc).__name__)
            return []
        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list):
            return []
        out: list[dict[str, Any]] = []
        for item in results:
            url = str(item.get("url") or "").strip()
            if not url:
                continue
            out.append(
                {
                    "url": url,
                    "domain": _domain_of(url),
                    "trust_tier": 2,
                    "title": str(item.get("title") or url),
                    "excerpt": truncate_excerpt(str(item.get("content") or "")),
                    "score": float(item.get("score") or 0.5),
                }
            )
        return out

    async def _perplexity_sonar(
        self,
        topic: str,
        *,
        api_key: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Consulta Perplexity Sonar via OpenRouter; extrai citações quando presentes."""

        client = await self._client()
        try:
            resp = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "perplexity/sonar",
                    "messages": [
                        {
                            "role": "user",
                            "content": (
                                "Liste até "
                                f"{limit} fontes técnicas confiáveis sobre: {topic}. "
                                "Responda só com linhas 'URL | trecho'."
                            ),
                        }
                    ],
                },
            )
            if resp.status_code >= 400:
                logger.warning("OpenRouter/Sonar HTTP %s", resp.status_code)
                return []
            payload = resp.json()
        except Exception as exc:  # noqa: BLE001
            logger.warning("OpenRouter/Sonar falhou: %s", type(exc).__name__)
            return []

        choices = payload.get("choices") if isinstance(payload, dict) else None
        if not isinstance(choices, list) or not choices:
            return []
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = ""
        if isinstance(message, dict):
            content = str(message.get("content") or "")
        out: list[dict[str, Any]] = []
        for line in content.splitlines():
            if "http" not in line:
                continue
            parts = [p.strip() for p in line.split("|", 1)]
            url_match = re.search(r"https?://\S+", parts[0])
            if not url_match:
                continue
            url = url_match.group(0).rstrip(").,]")
            excerpt = parts[1] if len(parts) > 1 else parts[0]
            out.append(
                {
                    "url": url,
                    "domain": _domain_of(url),
                    "trust_tier": 2,
                    "title": _domain_of(url),
                    "excerpt": truncate_excerpt(excerpt),
                    "score": 0.4,
                }
            )
            if len(out) >= limit:
                break
        return out

    def _merge_rank(
        self,
        candidates: Sequence[dict[str, Any]],
        *,
        limit: int,
    ) -> list[dict[str, Any]]:
        best: dict[str, dict[str, Any]] = {}
        for item in candidates:
            url = str(item.get("url") or "").strip()
            if not url:
                continue
            if not is_trusted_domain(url) and _domain_of(url) != "local":
                continue
            prev = best.get(url)
            if prev is None or float(item.get("score") or 0) > float(prev.get("score") or 0):
                best[url] = dict(item)
        ranked = sorted(
            best.values(),
            key=lambda x: (int(x.get("trust_tier") or 99), -float(x.get("score") or 0.0)),
        )
        return ranked[:limit]

    def _number_sources(self, sources: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        numbered: list[dict[str, Any]] = []
        for idx, item in enumerate(sources, start=1):
            numbered.append(
                {
                    "tag": format_src_tag(idx),
                    "url": str(item["url"]),
                    "domain": str(item.get("domain") or _domain_of(str(item["url"]))),
                    "trust_tier": int(item.get("trust_tier") or 2),
                    "excerpt": truncate_excerpt(str(item.get("excerpt") or "")),
                    "title": str(item.get("title") or item.get("domain") or item["url"]),
                    "score": float(item.get("score") or 0.0),
                }
            )
        return numbered

    def _render_markdown(self, topic: str, sources: Sequence[dict[str, Any]]) -> str:
        lines = [
            f"# Dossiê de evidências: {topic}",
            "",
            f"Fontes numeradas: {len(sources)}",
            "",
        ]
        for item in sources:
            lines.append(
                f"## {item['tag']} {item.get('title') or item['domain']}\n"
                f"- URL: {item['url']}\n"
                f"- Domínio: `{item['domain']}`\n"
                f"- Trust tier: {item['trust_tier']}\n"
                f"- Trecho: {item['excerpt']}\n"
            )
        return "\n".join(lines).rstrip() + "\n"

    async def aclose(self) -> None:
        if self._owns_client and self._http_client is not None:
            await self._http_client.aclose()
            self._http_client = None


async def build_evidence_dossier(
    topic: str,
    max_sources: int = DEFAULT_MAX_SOURCES,
    *,
    repository: ResearchRepository,
    embedder: Embedder | None = None,
    http_client: httpx.AsyncClient | None = None,
    offgrid_checker: OffgridChecker | None = None,
    environ: Mapping[str, str] | None = None,
    docs_root: Path | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """API funcional pedida pelo plano Fase 2."""

    builder = EvidenceDossierBuilder(
        repository,
        embedder=embedder,
        http_client=http_client,
        offgrid_checker=offgrid_checker,
        environ=environ,
        docs_root=docs_root,
    )
    try:
        return await builder.build_evidence_dossier(topic, max_sources=max_sources)
    finally:
        await builder.aclose()


__all__ = [
    "DEFAULT_MAX_SOURCES",
    "EXCERPT_MAX_CHARS",
    "EvidenceDossierBuilder",
    "TRUSTED_DOMAINS",
    "build_evidence_dossier",
    "format_src_tag",
    "is_trusted_domain",
    "truncate_excerpt",
]
