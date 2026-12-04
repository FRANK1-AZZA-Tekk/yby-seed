"""Coletor determinístico de fontes confiáveis (GitHub + RSS), offline-first."""

from __future__ import annotations

import asyncio
import logging
import os
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any
from urllib.parse import urlparse

import httpx

from src.yby_scout.research.embedder import CpuOllamaEmbedder, Embedder
from src.yby_scout.research.extract import html_to_markdown
from src.yby_scout.research.offgrid import is_offgrid_mode
from src.yby_scout.research.repository import ResearchRepository, SourceCreate, SourceRecord

logger = logging.getLogger(__name__)

GITHUB_REPOS: tuple[str, ...] = (
    "ollama/ollama",
    "ggml-org/llama.cpp",
    "langchain-ai/langgraph",
    "BerriAI/litellm",
    "espressif/esp-idf",
    "eclipse-mosquitto/mosquitto",
)

RSS_FEEDS: tuple[tuple[str, int], ...] = (
    ("https://huggingface.co/blog/feed.xml", 2),
    ("https://simonwillison.net/atom/everything/", 2),
    ("https://tldrsec.com/feed.xml", 1),
    ("https://rss.arxiv.org/rss/cs.AI", 2),
    ("https://rss.arxiv.org/rss/cs.AR", 2),
)

YBY_KEYWORDS: tuple[str, ...] = (
    "quantization",
    "small language models",
    "esp32",
    "lora",
    "edge ai",
    "moe",
)

MAX_CONCURRENT_FETCHES = 5
MAX_HTML_BYTES = 1_500_000  # ~1.5MB — evita HTML gigante em RAM na coleta
GITHUB_API = "https://api.github.com"

OffgridChecker = Callable[..., Awaitable[bool]]


def _domain_of(url: str) -> str:
    host = urlparse(url).hostname or ""
    return host.casefold().removeprefix("www.")


def _matches_yby_keywords(text: str) -> bool:
    lowered = text.casefold()
    return any(kw in lowered for kw in YBY_KEYWORDS)


def _local(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag


def parse_feed_entries(xml_text: str) -> list[dict[str, str]]:
    """Parse RSS/Atom mínimo via ElementTree (sem feedparser)."""

    root = ET.fromstring(xml_text)
    entries: list[dict[str, str]] = []

    # Atom
    for entry in root.iter():
        if _local(entry.tag) != "entry":
            continue
        title = ""
        link = ""
        summary = ""
        for child in list(entry):
            name = _local(child.tag)
            if name == "title" and child.text:
                title = child.text.strip()
            elif name == "summary" and child.text:
                summary = child.text.strip()
            elif name == "content" and child.text:
                summary = summary or child.text.strip()
            elif name == "link":
                href = child.attrib.get("href") or (child.text or "").strip()
                rel = child.attrib.get("rel", "alternate")
                if href and rel in {"alternate", ""}:
                    link = href
        if link:
            entries.append({"title": title, "url": link, "summary": summary})

    if entries:
        return entries

    # RSS 2.0
    channel = root.find("channel")
    items = channel.findall("item") if channel is not None else root.findall("item")
    for item in items:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        summary = (item.findtext("description") or item.findtext("summary") or "").strip()
        if link:
            entries.append({"title": title, "url": link, "summary": summary})
    return entries


class RadarHarvester:
    """Coleta releases/advisories GitHub e feeds técnicos; persiste via ResearchRepository."""

    def __init__(
        self,
        repository: ResearchRepository,
        *,
        embedder: Embedder | None = None,
        http_client: httpx.AsyncClient | None = None,
        offgrid_checker: OffgridChecker | None = None,
        environ: Mapping[str, str] | None = None,
        max_concurrent: int = MAX_CONCURRENT_FETCHES,
        github_repos: Sequence[str] = GITHUB_REPOS,
        rss_feeds: Sequence[tuple[str, int]] = RSS_FEEDS,
    ) -> None:
        self.repository = repository
        self.embedder = embedder or CpuOllamaEmbedder()
        self._http_client = http_client
        self._owns_client = http_client is None
        self._offgrid_checker = offgrid_checker or is_offgrid_mode
        self._environ = environ
        self._semaphore = asyncio.Semaphore(max(1, int(max_concurrent)))
        self.github_repos = tuple(github_repos)
        self.rss_feeds = tuple(rss_feeds)

    async def _client(self) -> httpx.AsyncClient:
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(timeout=30.0, follow_redirects=True)
        return self._http_client

    def _github_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "yby-research-radar",
        }
        source = self._environ if self._environ is not None else os.environ
        token = (source.get("GITHUB_TOKEN") or "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    async def harvest(self, *, limit_per_source: int = 10) -> list[SourceRecord]:
        if await self._offgrid_checker(
            redis_client=None,
            environ=self._environ,
        ):
            logger.info("OFFGRID_MODE ativo — harvest externo ignorado")
            return []

        try:
            candidates = await self._collect_candidates(limit_per_source=limit_per_source)
            results: list[SourceRecord] = []
            # Semáforo único serializa fetch+embed (evita N embeddings simultâneos na 1650).
            async with asyncio.TaskGroup() as tg:
                tasks = [tg.create_task(self._ingest_candidate(c)) for c in candidates]
            for task in tasks:
                record = task.result()
                if record is not None:
                    results.append(record)
            return results
        finally:
            if self._owns_client:
                await self.aclose()

    async def _collect_candidates(self, *, limit_per_source: int) -> list[dict[str, Any]]:
        client = await self._client()
        out: list[dict[str, Any]] = []
        for repo in self.github_repos:
            out.extend(
                await self._github_release_candidates(client, repo, limit=limit_per_source)
            )
            out.extend(
                await self._github_advisory_candidates(client, repo, limit=limit_per_source)
            )
        for feed_url, trust_tier in self.rss_feeds:
            out.extend(
                await self._rss_candidates(
                    client, feed_url, trust_tier=trust_tier, limit=limit_per_source
                )
            )
        # dedupe by url preserving order
        seen: set[str] = set()
        unique: list[dict[str, Any]] = []
        for item in out:
            url = str(item["url"])
            if url in seen:
                continue
            seen.add(url)
            unique.append(item)
        return unique

    async def _github_release_candidates(
        self,
        client: httpx.AsyncClient,
        repo: str,
        *,
        limit: int,
    ) -> list[dict[str, Any]]:
        url = f"{GITHUB_API}/repos/{repo}/releases"
        try:
            async with self._semaphore:
                resp = await client.get(
                    url,
                    headers=self._github_headers(),
                    params={"per_page": max(1, limit)},
                )
            if resp.status_code >= 400:
                logger.warning("GitHub releases %s HTTP %s", repo, resp.status_code)
                return []
            payload = resp.json()
        except Exception as exc:  # noqa: BLE001
            logger.warning("GitHub releases %s falhou: %s", repo, type(exc).__name__)
            return []
        items: list[dict[str, Any]] = []
        if not isinstance(payload, list):
            return items
        for release in payload[:limit]:
            html_url = str(release.get("html_url") or "").strip()
            if not html_url:
                continue
            body = str(release.get("body") or "")
            title = str(release.get("name") or release.get("tag_name") or repo)
            content = body.strip() or title
            items.append(
                {
                    "url": html_url,
                    "title": title,
                    "content_md": f"# {title}\n\n{content}\n",
                    "trust_tier": 1,
                    "domain": "github.com",
                    "needs_fetch": False,
                }
            )
        return items

    async def _github_advisory_candidates(
        self,
        client: httpx.AsyncClient,
        repo: str,
        *,
        limit: int,
    ) -> list[dict[str, Any]]:
        url = f"{GITHUB_API}/repos/{repo}/security-advisories"
        try:
            async with self._semaphore:
                resp = await client.get(
                    url,
                    headers=self._github_headers(),
                    params={"per_page": max(1, limit)},
                )
            if resp.status_code >= 400:
                # endpoint pode ser 404 em repos sem advisories — silencioso
                return []
            payload = resp.json()
        except Exception as exc:  # noqa: BLE001
            logger.warning("GitHub advisories %s falhou: %s", repo, type(exc).__name__)
            return []
        items: list[dict[str, Any]] = []
        if not isinstance(payload, list):
            return items
        for adv in payload[:limit]:
            html_url = str(adv.get("html_url") or adv.get("url") or "").strip()
            if not html_url:
                continue
            title = str(adv.get("summary") or adv.get("ghsa_id") or "advisory")
            body = str(adv.get("description") or title)
            items.append(
                {
                    "url": html_url,
                    "title": title,
                    "content_md": f"# {title}\n\n{body}\n",
                    "trust_tier": 1,
                    "domain": "github.com",
                    "needs_fetch": False,
                }
            )
        return items

    async def _rss_candidates(
        self,
        client: httpx.AsyncClient,
        feed_url: str,
        *,
        trust_tier: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        try:
            async with self._semaphore:
                resp = await client.get(feed_url)
            if resp.status_code >= 400:
                logger.warning("RSS %s HTTP %s", feed_url, resp.status_code)
                return []
            entries = parse_feed_entries(resp.text)
        except Exception as exc:  # noqa: BLE001
            logger.warning("RSS %s falhou: %s", feed_url, type(exc).__name__)
            return []

        require_keywords = "arxiv.org" in feed_url.casefold() or "rss.arxiv" in feed_url.casefold()
        items: list[dict[str, Any]] = []
        for entry in entries:
            blob = f"{entry.get('title', '')} {entry.get('summary', '')}"
            if require_keywords and not _matches_yby_keywords(blob):
                continue
            if not require_keywords and "arxiv" not in feed_url.casefold():
                # feeds técnicos gerais: ainda filtra por keywords YBY quando possível
                if not _matches_yby_keywords(blob) and "tldr" not in feed_url.casefold():
                    # Simon/HF: aceitar se keyword bater; senão pular para poupar RAM
                    if not _matches_yby_keywords(blob):
                        continue
            items.append(
                {
                    "url": entry["url"],
                    "title": entry.get("title") or entry["url"],
                    "content_md": "",
                    "summary": entry.get("summary") or "",
                    "trust_tier": trust_tier,
                    "domain": _domain_of(entry["url"]),
                    "needs_fetch": True,
                }
            )
            if len(items) >= limit:
                break
        return items

    async def _ingest_candidate(self, candidate: dict[str, Any]) -> SourceRecord | None:
        url = str(candidate["url"])
        async with self._semaphore:
            try:
                content_md = str(candidate.get("content_md") or "")
                if candidate.get("needs_fetch"):
                    client = await self._client()
                    resp = await client.get(url)
                    if resp.status_code >= 400:
                        summary = str(candidate.get("summary") or "")
                        content_md = summary or str(candidate.get("title") or url)
                    else:
                        raw = resp.content[:MAX_HTML_BYTES]
                        text = raw.decode(resp.encoding or "utf-8", errors="replace")
                        ctype = (resp.headers.get("content-type") or "").casefold()
                        if "html" in ctype or text.lstrip().startswith("<"):
                            content_md = html_to_markdown(text, url=url)
                        else:
                            content_md = text.strip()
                        if not content_md:
                            content_md = str(
                                candidate.get("summary") or candidate.get("title") or url
                            )

                if not content_md.strip():
                    return None

                # Truncar persistência também (16k chars) — Function Over Form / RAM.
                content_md = content_md[:16_000]
                embedding = await self.embedder.embed(content_md[:8000])
                source = SourceCreate(
                    url=url,
                    domain=str(candidate.get("domain") or _domain_of(url)),
                    trust_tier=int(candidate.get("trust_tier") or 2),
                    title=str(candidate.get("title") or None) or None,
                    content_md=content_md,
                )
                record, _outcome = await self.repository.upsert_source(
                    source, embedding=embedding
                )
                return record
            except Exception as exc:  # noqa: BLE001
                logger.warning("ingest falhou para %s: %s", url, type(exc).__name__)
                return None

    async def aclose(self) -> None:
        if self._owns_client and self._http_client is not None:
            await self._http_client.aclose()
            self._http_client = None


__all__ = [
    "GITHUB_REPOS",
    "MAX_CONCURRENT_FETCHES",
    "RSS_FEEDS",
    "YBY_KEYWORDS",
    "RadarHarvester",
    "parse_feed_entries",
]
