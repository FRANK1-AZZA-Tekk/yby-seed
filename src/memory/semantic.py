"""Índice vetorial local para busca semântica no vault (Ollama + SQLite)."""

from __future__ import annotations

import contextlib
import hashlib
import ipaddress
import math
import os
import re
import sqlite3
from array import array
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

import requests

DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434"
DEFAULT_EMBED_MODEL = "nomic-embed-text"
DEFAULT_EMBED_TIMEOUT = 10.0
MAX_CHUNK_CHARS = 1200
_EMBED_BATCH_SIZE = 64

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_PARAGRAPH_SPLIT = re.compile(r"\n\s*\n+")


class EmbeddingUnavailableError(RuntimeError):
    """Embeddings locais indisponíveis (Ollama offline, modelo ausente ou URL inválida)."""


@dataclass(frozen=True)
class SemanticHit:
    """Nota ranqueada por similaridade cosseno."""

    name: str
    score: float


class EmbeddingProvider(Protocol):
    """Interface mínima para geração local de embeddings."""

    model: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def is_loopback_url(url: str) -> bool:
    """True apenas se a URL apontar para loopback local (D3/D12, sem nuvem)."""

    host = (urlparse(url).hostname or "").strip().strip("[]").casefold()
    if not host:
        return False
    if host in _LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def chunk_markdown(text: str, *, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """Divide nota Markdown em parágrafos não vazios, quebrando blocos longos."""

    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []

    chunks: list[str] = []
    for raw_para in _PARAGRAPH_SPLIT.split(normalized):
        para = raw_para.strip()
        if not para:
            continue
        if len(para) <= max_chars:
            chunks.append(para)
            continue
        chunks.extend(_split_long_paragraph(para, max_chars=max_chars))
    return chunks


def _split_long_paragraph(paragraph: str, *, max_chars: int) -> list[str]:
    parts: list[str] = []
    remaining = paragraph
    while len(remaining) > max_chars:
        window = remaining[:max_chars]
        cut = max(window.rfind(". "), window.rfind("\n"), window.rfind(" "))
        if cut < max_chars // 3:
            cut = max_chars
        else:
            cut += 1
        piece = remaining[:cut].strip()
        if piece:
            parts.append(piece)
        remaining = remaining[cut:].strip()
    if remaining:
        parts.append(remaining)
    return parts


def _dot(left: Sequence[float], right: Sequence[float]) -> float:
    sumprod = getattr(math, "sumprod", None)
    if sumprod is not None:
        return float(sumprod(left, right))
    return float(sum(a * b for a, b in zip(left, right, strict=False)))


def _normalize_vector(values: Sequence[float]) -> array:
    if not values:
        raise EmbeddingUnavailableError("embedding vazio devolvido pelo provedor")
    vec = array("f", (float(v) for v in values))
    norm_sq = _dot(vec, vec)
    if not math.isfinite(norm_sq) or norm_sq <= 0.0:
        raise EmbeddingUnavailableError("embedding inválido ou norma zero")
    inv_norm = 1.0 / math.sqrt(norm_sq)
    return array("f", (v * inv_norm for v in vec))


def _unpack_vector(blob: bytes) -> array:
    vec = array("f")
    vec.frombytes(blob)
    return vec


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


class OllamaEmbeddingClient:
    """Cliente HTTP local para gerar embeddings via Ollama (/api/embed ou /api/embeddings)."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        session: Any | None = None,
    ) -> None:
        raw_url = (
            base_url
            if base_url is not None
            else os.getenv("YBY_OLLAMA_BASE_URL", DEFAULT_OLLAMA_BASE_URL)
        ).strip()
        self.base_url = (raw_url or DEFAULT_OLLAMA_BASE_URL).rstrip("/")
        if not is_loopback_url(self.base_url):
            raise EmbeddingUnavailableError(
                f"YBY_OLLAMA_BASE_URL fora do loopback não permitido (D3/D12): {self.base_url}"
            )
        raw_model = (
            model if model is not None else os.getenv("YBY_EMBED_MODEL", DEFAULT_EMBED_MODEL)
        ).strip()
        self.model = raw_model or DEFAULT_EMBED_MODEL
        self.timeout = (
            timeout
            if timeout is not None
            else _env_float("YBY_EMBED_TIMEOUT", DEFAULT_EMBED_TIMEOUT)
        )
        self._session = session
        self._owns_session = False

    def _get_client(self) -> Any:
        if self._session is None:
            self._session = requests.Session()
            self._owns_session = True
        return self._session

    def close(self) -> None:
        if self._owns_session and self._session is not None:
            self._session.close()
            self._session = None
            self._owns_session = False

    def __enter__(self) -> OllamaEmbeddingClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        client = self._get_client()
        batch_url = f"{self.base_url}/api/embed"
        try:
            response = client.post(
                batch_url,
                json={
                    "model": self.model,
                    "input": texts,
                    # Tier 1: embeddings na CPU; não retenha o modelo na VRAM.
                    "keep_alive": "0",
                    "options": {"num_gpu": 0},
                },
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise EmbeddingUnavailableError(f"Ollama local indisponível: {exc}") from exc

        if response.status_code == 404:
            # Compatibilidade com versões antigas do Ollama (/api/embeddings) ou modelo ausente.
            return self._embed_legacy(client, texts, batch_error=response)
        if response.status_code >= 400:
            detail = _extract_error(response)
            raise EmbeddingUnavailableError(
                f"Ollama /api/embed retornou HTTP {response.status_code}: {detail}"
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise EmbeddingUnavailableError("resposta JSON inválida do Ollama /api/embed") from exc

        embeddings = payload.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(texts):
            raise EmbeddingUnavailableError(
                "resposta inesperada do Ollama /api/embed (quantidade de vetores divergente)"
            )
        return [_validate_float_list(vec) for vec in embeddings]

    def _embed_legacy(
        self,
        client: Any,
        texts: list[str],
        *,
        batch_error: Any,
    ) -> list[list[float]]:
        legacy_url = f"{self.base_url}/api/embeddings"
        results: list[list[float]] = []
        for text in texts:
            try:
                response = client.post(
                    legacy_url,
                    json={
                        "model": self.model,
                        "prompt": text,
                        "keep_alive": "0",
                        "options": {"num_gpu": 0},
                    },
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                raise EmbeddingUnavailableError(f"Ollama local indisponível: {exc}") from exc
            if response.status_code >= 400:
                detail = _extract_error(response) or _extract_error(batch_error)
                raise EmbeddingUnavailableError(
                    f"modelo '{self.model}' indisponível no Ollama "
                    f"(HTTP {response.status_code}: {detail})"
                )
            try:
                payload = response.json()
            except ValueError as exc:
                raise EmbeddingUnavailableError(
                    "resposta JSON inválida do Ollama /api/embeddings"
                ) from exc
            vec = payload.get("embedding")
            if not isinstance(vec, list):
                raise EmbeddingUnavailableError("resposta sem campo 'embedding' no Ollama")
            results.append(_validate_float_list(vec))
        return results


def _extract_error(response: Any) -> str:
    try:
        data = response.json()
        if isinstance(data, dict) and data.get("error"):
            return str(data["error"])
    except Exception:
        pass
    text = getattr(response, "text", "")
    return str(text).strip()[:200] or "erro desconhecido"


def _validate_float_list(raw: Any) -> list[float]:
    if not isinstance(raw, list) or not raw:
        raise EmbeddingUnavailableError("vetor de embedding vazio ou malformado")
    try:
        return [float(value) for value in raw]
    except (TypeError, ValueError) as exc:
        raise EmbeddingUnavailableError("valores não numéricos no vetor de embedding") from exc


class SemanticIndex:
    """Armazena embeddings normalizados (float32) por parágrafo em SQLite local."""

    def __init__(self, vault_root: Path | str, *, db_path: Path | None = None) -> None:
        self.vault_root = Path(vault_root)
        self.db_path = db_path or (self.vault_root / ".yby" / "semantic.sqlite3")

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS meta ("
            "  key TEXT PRIMARY KEY,"
            "  value TEXT NOT NULL"
            ")"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS chunks ("
            "  note_name TEXT NOT NULL,"
            "  chunk_idx INTEGER NOT NULL,"
            "  mtime REAL NOT NULL,"
            "  content_hash TEXT NOT NULL,"
            "  dims INTEGER NOT NULL,"
            "  embedding BLOB NOT NULL,"
            "  PRIMARY KEY (note_name, chunk_idx)"
            ")"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_note ON chunks(note_name)")
        return conn

    def _relative(self, path: Path, root_resolved: Path | None = None) -> str:
        base = root_resolved if root_resolved is not None else self.vault_root.resolve()
        return path.resolve().relative_to(base).as_posix()

    @staticmethod
    def _relative_or_none(path: Path, root_resolved: Path) -> str | None:
        try:
            return path.resolve().relative_to(root_resolved).as_posix()
        except (OSError, ValueError):
            return None

    def sync(self, embedder: EmbeddingProvider) -> int:
        """Sincroniza notas novas/editadas/removidas no índice SQLite."""

        with contextlib.closing(self._connect()) as conn:
            with conn:
                return self._sync_with_conn(conn, embedder)

    def _sync_with_conn(self, conn: sqlite3.Connection, embedder: EmbeddingProvider) -> int:
        row = conn.execute("SELECT value FROM meta WHERE key = 'model'").fetchone()
        stored_model = row[0] if row else None
        model_changed = stored_model is not None and stored_model != embedder.model

        existing: dict[str, tuple[float, str]] = {}
        if not model_changed:
            for name, mtime, content_hash in conn.execute(
                "SELECT note_name, MAX(mtime), MIN(content_hash) FROM chunks GROUP BY note_name"
            ):
                existing[name] = (float(mtime), str(content_hash))

        seen: set[str] = set()
        to_embed: list[tuple[str, float, str, list[str]]] = []
        mtime_updates: list[tuple[float, str]] = []
        root_resolved = self.vault_root.resolve()

        for path in sorted(self.vault_root.rglob("*.md")):
            if ".yby" in path.parts or not path.is_file():
                continue
            rel = self._relative_or_none(path, root_resolved)
            if rel is None or ".yby" in Path(rel).parts:
                continue
            seen.add(rel)
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            cached = existing.get(rel)
            if cached is not None and cached[0] >= mtime:
                continue
            try:
                body = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
            if cached is not None and cached[1] == digest:
                mtime_updates.append((mtime, rel))
                continue
            chunks = chunk_markdown(body)
            to_embed.append((rel, mtime, digest, chunks))

        # Calcula todos os novos embeddings ANTES de mutar o banco.
        flat_texts: list[str] = []
        flat_meta: list[tuple[str, int, float, str]] = []
        for rel, mtime, digest, chunks in to_embed:
            for idx, chunk in enumerate(chunks):
                flat_texts.append(chunk)
                flat_meta.append((rel, idx, mtime, digest))

        embedded_rows: list[tuple[str, int, float, str, int, bytes]] = []
        for start in range(0, len(flat_texts), _EMBED_BATCH_SIZE):
            batch_texts = flat_texts[start : start + _EMBED_BATCH_SIZE]
            batch_meta = flat_meta[start : start + _EMBED_BATCH_SIZE]
            raw_vectors = embedder.embed(batch_texts)
            if len(raw_vectors) != len(batch_texts):
                raise EmbeddingUnavailableError(
                    "provedor devolveu quantidade incorreta de embeddings"
                )
            for (rel, idx, mtime, digest), raw_vec in zip(
                batch_meta, raw_vectors, strict=True
            ):
                norm_vec = _normalize_vector(raw_vec)
                embedded_rows.append(
                    (rel, idx, mtime, digest, len(norm_vec), norm_vec.tobytes())
                )

        if model_changed:
            conn.execute("DELETE FROM chunks")

        conn.execute(
            "INSERT INTO meta(key, value) VALUES('model', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (embedder.model,),
        )

        removed = [name for name in existing if name not in seen]
        if removed:
            conn.executemany("DELETE FROM chunks WHERE note_name = ?", [(n,) for n in removed])

        if mtime_updates:
            conn.executemany(
                "UPDATE chunks SET mtime = ? WHERE note_name = ?",
                mtime_updates,
            )

        if to_embed:
            conn.executemany(
                "DELETE FROM chunks WHERE note_name = ?",
                [(rel,) for rel, _m, _d, _c in to_embed],
            )
        if embedded_rows:
            conn.executemany(
                "INSERT INTO chunks(note_name, chunk_idx, mtime, content_hash, dims, embedding)"
                " VALUES(?, ?, ?, ?, ?, ?)",
                embedded_rows,
            )

        return len(to_embed)

    def search(
        self,
        query: str,
        *,
        embedder: EmbeddingProvider,
        k: int = 3,
        min_score: float = 0.0,
        sync_first: bool = True,
    ) -> list[SemanticHit]:
        """Retorna top-k notas por maior similaridade cosseno entre parágrafos."""

        cleaned = query.strip()
        if k <= 0 or not cleaned:
            return []

        raw_query_vecs = embedder.embed([cleaned])
        if not raw_query_vecs:
            raise EmbeddingUnavailableError("embedding da consulta vazio")
        query_vec = _normalize_vector(raw_query_vecs[0])
        q_dims = len(query_vec)

        if not sync_first and not self.db_path.is_file():
            return []

        best_by_note: dict[str, float] = {}
        with contextlib.closing(self._connect()) as conn:
            if sync_first:
                with conn:
                    self._sync_with_conn(conn, embedder)
            cursor = conn.execute(
                "SELECT note_name, embedding FROM chunks WHERE dims = ?",
                (q_dims,),
            )
            for note_name, blob in cursor:
                vec = _unpack_vector(blob)
                score = _dot(query_vec, vec)
                prev = best_by_note.get(note_name)
                if prev is None or score > prev:
                    best_by_note[note_name] = score

        ranked = sorted(best_by_note.items(), key=lambda item: item[1], reverse=True)
        return [
            SemanticHit(name=name, score=score)
            for name, score in ranked[:k]
            if score > min_score
        ]
