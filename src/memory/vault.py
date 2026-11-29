"""Vault Obsidian: notas Markdown e um índice vetorial local."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from src.memory.semantic import (
    EmbeddingProvider,
    EmbeddingUnavailableError,
    OllamaEmbeddingClient,
    SemanticIndex,
)

_TOKEN = re.compile(r"[0-9A-Za-zÀ-ÿ]+")
_DIM = 64


@dataclass(frozen=True)
class Hit:
    """Nota encontrada na busca."""

    name: str
    score: float


@dataclass(frozen=True)
class SearchResult:
    """Resultado de busca com modo efetivo e motivo de fallback, se houver."""

    hits: list[Hit]
    mode: str = "keyword"
    fallback_reason: str | None = None


class VaultError(ValueError):
    """Caminho de nota inválido."""


class Vault:
    """Lê e grava Markdown. O Syncthing sincroniza a pasta; este módulo não."""

    def __init__(self, path: Path | str):
        self.root = Path(path)
        try:
            self.root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise VaultError(
                f"caminho do vault inválido (não é uma pasta utilizável): {self.root}"
            ) from exc
        self.index_path = self.root / ".yby" / "index.json"
        self.semantic_index = SemanticIndex(self.root)

    def write_note(self, name: str, body: str) -> Path:
        path = self._note_path(name)
        temporary = path.with_suffix(path.suffix + ".tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Mesmo padrão do índice: crash no meio do write não deixa .md pela metade.
            temporary.write_text(body, encoding="utf-8")
            os.replace(temporary, path)
        except OSError as exc:
            temporary.unlink(missing_ok=True)
            raise VaultError(f"falha ao gravar nota '{name}': {exc}") from exc
        self._update_index(self._relative(path), body)
        return path

    def read_note(self, name: str) -> str:
        path = self._note_path(name)
        if not path.is_file():
            raise VaultError(f"nota inexistente: {name}")
        try:
            return path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise VaultError(f"falha ao ler nota '{name}': {exc}") from exc

    def list_notes(self) -> list[str]:
        root_resolved = self.root.resolve()
        notes: list[str] = []
        for path in self.root.rglob("*.md"):
            if ".yby" in path.parts or not path.is_file():
                continue
            rel = self._relative_or_none(path, root_resolved)
            if rel is None or ".yby" in Path(rel).parts:
                continue
            notes.append(rel)
        return sorted(notes)

    def search(self, query: str, k: int = 3) -> list[Hit]:
        if k <= 0:
            return []
        index = self._sync_index()
        query_vector = _vector(query)
        scored = [
            Hit(name, _dot(query_vector, vector))
            for name, vector in index.items()
            if vector
        ]
        scored.sort(key=lambda hit: hit.score, reverse=True)
        return [hit for hit in scored[:k] if hit.score > 0]

    def search_semantic(
        self,
        query: str,
        k: int = 3,
        *,
        embedder: EmbeddingProvider | None = None,
        fallback_to_keyword: bool = True,
        min_score: float = 0.0,
    ) -> SearchResult:
        """Busca semântica via embeddings locais com fallback para palavra-chave."""

        if k <= 0:
            return SearchResult(hits=[], mode="semantic")
        owned_provider: OllamaEmbeddingClient | None = None
        try:
            if embedder is not None:
                provider: EmbeddingProvider = embedder
            else:
                owned_provider = OllamaEmbeddingClient()
                provider = owned_provider
            semantic_hits = self.semantic_index.search(
                query,
                embedder=provider,
                k=k,
                min_score=min_score,
            )
            return SearchResult(
                hits=[Hit(name=item.name, score=item.score) for item in semantic_hits],
                mode="semantic",
            )
        except (EmbeddingUnavailableError, sqlite3.Error, OSError) as exc:
            if not fallback_to_keyword:
                raise
            return SearchResult(
                hits=self.search(query, k=k),
                mode="keyword",
                fallback_reason=str(exc),
            )
        finally:
            if owned_provider is not None:
                closer = getattr(owned_provider, "close", None)
                if callable(closer):
                    closer()

    def _note_path(self, name: str) -> Path:
        cleaned = name.strip().replace("\\", "/")
        if not cleaned or cleaned.startswith("/"):
            raise VaultError("nome de nota inválido")
        if not cleaned.endswith(".md"):
            cleaned = f"{cleaned}.md"
        root_resolved = self.root.resolve()
        path = (self.root / cleaned).resolve()
        try:
            rel = path.relative_to(root_resolved)
        except ValueError as exc:
            raise VaultError("a nota precisa ficar dentro do vault") from exc
        if ".yby" in rel.parts:
            raise VaultError("não é permitido acessar a pasta interna .yby")
        return path

    def _relative(self, path: Path, root_resolved: Path | None = None) -> str:
        base = root_resolved if root_resolved is not None else self.root.resolve()
        return path.resolve().relative_to(base).as_posix()

    @staticmethod
    def _relative_or_none(path: Path, root_resolved: Path) -> str | None:
        try:
            return path.resolve().relative_to(root_resolved).as_posix()
        except (OSError, ValueError):
            return None

    def _load_records(self) -> dict[str, tuple[list[float], float]]:
        if not self.index_path.is_file():
            return {}
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return {}
        notes = data.get("notes", {})
        if not isinstance(notes, dict):
            return {}
        records: dict[str, tuple[list[float], float]] = {}
        for name, raw in notes.items():
            if not isinstance(name, str):
                continue
            if isinstance(raw, list):
                records[name] = ([float(value) for value in raw], 0.0)
            elif isinstance(raw, dict) and isinstance(raw.get("v"), list):
                mtime = raw.get("m", 0.0)
                stamp = float(mtime) if isinstance(mtime, (int, float)) else 0.0
                records[name] = ([float(value) for value in raw["v"]], stamp)
        return records

    def _write_records(self, records: dict[str, tuple[list[float], float]]) -> None:
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "notes": {
                name: {"v": vector, "m": mtime} for name, (vector, mtime) in records.items()
            }
        }
        # Escrita atômica: crash no meio do write_text corrompia o índice.
        temporary = self.index_path.with_suffix(self.index_path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(temporary, self.index_path)

    def _update_index(self, name: str, body: str) -> None:
        records = self._load_records()
        path = self.root / name
        mtime = path.stat().st_mtime if path.is_file() else 0.0
        records[name] = (_vector(body), mtime)
        self._write_records(records)

    def _sync_index(self) -> dict[str, list[float]]:
        """Reindexa notas criadas ou editadas fora de `write_note` (Obsidian)."""

        records = self._load_records()
        changed = False
        seen: set[str] = set()
        root_resolved = self.root.resolve()
        for path in self.root.rglob("*.md"):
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
            current = records.get(rel)
            if current is not None and current[1] >= mtime:
                continue
            try:
                body = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            records[rel] = (_vector(body), mtime)
            changed = True
        for name in [name for name in records if name not in seen]:
            del records[name]
            changed = True
        if changed:
            self._write_records(records)
        return {name: vector for name, (vector, _mtime) in records.items()}


def vault_from_env() -> Vault:
    """Abre o vault apontado por YBY_VAULT_PATH."""

    raw = os.getenv("YBY_VAULT_PATH", "").strip()
    if not raw:
        raise VaultError("defina YBY_VAULT_PATH")
    return Vault(Path(raw))


def _vector(text: str) -> list[float]:
    buckets = [0.0] * _DIM
    for token in _TOKEN.findall(text.casefold()):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        buckets[int.from_bytes(digest[:2], "big") % _DIM] += 1.0
    norm = math.sqrt(sum(value * value for value in buckets)) or 1.0
    return [value / norm for value in buckets]


def _dot(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=False))
