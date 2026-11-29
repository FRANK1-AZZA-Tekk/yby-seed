"""Testes de busca semântica local no vault (embeddings Ollama + SQLite + fallback)."""

from __future__ import annotations

import os
import sqlite3
import time
from array import array
from pathlib import Path
from typing import Any

import pytest
import requests
from click.testing import CliRunner

from src.main import cli
from src.memory.semantic import (
    EmbeddingUnavailableError,
    OllamaEmbeddingClient,
    SemanticIndex,
    chunk_markdown,
)
from src.memory.vault import Vault


class _SemanticConceptEmbedder:
    """Embedder determinístico em memória que mapeia conceitos relacionados ao mesmo eixo."""

    def __init__(self, model: str = "nomic-embed-text") -> None:
        self.model = model
        self.calls: list[list[str]] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [self._encode(text) for text in texts]

    @staticmethod
    def _encode(text: str) -> list[float]:
        low = text.casefold()
        # Eixo 0: hardware/embarcados (ESP32 <-> microcontrolador/firmware/GPIO)
        hw_terms = ("esp32", "microcontrolador", "firmware", "gpio")
        hw = 1.0 if any(k in low for k in hw_terms) else 0.0
        # Eixo 1: culinária (bolo/cenoura/receita)
        food = 1.0 if any(k in low for k in ("bolo", "cenoura", "receita", "cozinha")) else 0.0
        # Eixo 2: servidor/backup (syncthing/backup/systemd)
        ops = 1.0 if any(k in low for k in ("servidor", "backup", "syncthing", "systemd")) else 0.0
        if hw == 0.0 and food == 0.0 and ops == 0.0:
            return [0.0, 0.0, 0.0, 1.0]
        return [hw, food, ops, 0.0]


class _FakeResponse:
    def __init__(self, status_code: int, payload: Any = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeSession:
    def __init__(self, responses: list[_FakeResponse | Exception]) -> None:
        self.responses = list(responses)
        self.requests: list[tuple[str, dict[str, Any]]] = []

    def post(self, url: str, *, json: dict[str, Any], timeout: float) -> _FakeResponse:
        self.requests.append((url, json))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_chunk_markdown_por_paragrafo_e_blocos_longos() -> None:
    note = "# Título\n\nPrimeiro parágrafo curto.\n\n\nSegundo parágrafo.\n\n" + ("palavra " * 80)
    chunks = chunk_markdown(note, max_chars=200)
    assert chunks[0] == "# Título"
    assert chunks[1] == "Primeiro parágrafo curto."
    assert chunks[2] == "Segundo parágrafo."
    assert len(chunks) > 4
    assert all(len(c) <= 200 for c in chunks)
    assert chunk_markdown("   \n\n  ") == []


def test_busca_semantica_encontra_sinonimo_sem_overlap_lexico(tmp_path: Path) -> None:
    vault = Vault(tmp_path)
    vault.write_note(
        "hardware/placa",
        "Introdução geral.\n\nProjeto com microcontrolador wifi e pinos GPIO para sensores.",
    )
    vault.write_note("cozinha/bolo", "Receita de bolo de cenoura com cobertura.")

    # Busca por palavra-chave pura não encontra "ESP32" em nota que só cita "microcontrolador".
    assert vault.search("ESP32") == []

    embedder = _SemanticConceptEmbedder()
    result = vault.search_semantic("ESP32", k=3, embedder=embedder)

    assert result.mode == "semantic"
    assert result.fallback_reason is None
    assert result.hits
    assert result.hits[0].name == "hardware/placa.md"
    assert result.hits[0].score > 0.99
    assert (tmp_path / ".yby" / "semantic.sqlite3").is_file()


def test_sync_incremental_atualiza_edicao_e_remove_nota_apagada(tmp_path: Path) -> None:
    vault = Vault(tmp_path)
    vault.write_note("placa", "Firmware para microcontrolador.")
    vault.write_note("temporaria", "Backup diário no servidor.")

    embedder = _SemanticConceptEmbedder()
    idx = SemanticIndex(tmp_path)

    assert idx.sync(embedder) == 2
    calls_after_first = len(embedder.calls)

    # Segunda sincronização sem mudanças não re-embebe nenhuma nota.
    assert idx.sync(embedder) == 0
    assert len(embedder.calls) == calls_after_first

    # Edita nota fora de write_note e avança mtime.
    note_path = tmp_path / "placa.md"
    note_path.write_text("Receita de bolo de cenoura.\n", encoding="utf-8")
    future = time.time() + 10
    os.utime(note_path, (future, future))

    # Apaga nota temporária.
    (tmp_path / "temporaria.md").unlink()

    assert idx.sync(embedder) == 1
    hits_food = idx.search("cozinha", embedder=embedder, k=3, sync_first=False)
    assert [h.name for h in hits_food] == ["placa.md"]
    hits_ops = idx.search("syncthing", embedder=embedder, k=3, sync_first=False)
    assert hits_ops == []


def test_ollama_client_batch_legacy_e_bloqueio_nao_loopback() -> None:
    with pytest.raises(EmbeddingUnavailableError, match="fora do loopback"):
        OllamaEmbeddingClient(base_url="https://api.externa.exemplo:11434")

    # Caminho moderno: POST /api/embed em lote.
    batch_session = _FakeSession(
        [_FakeResponse(200, {"embeddings": [[1.0, 0.0], [0.0, 1.0]]})]
    )
    client = OllamaEmbeddingClient(
        base_url="http://127.0.0.1:11434",
        model="nomic-embed-text",
        session=batch_session,
    )
    vecs = client.embed(["a", "b"])
    assert vecs == [[1.0, 0.0], [0.0, 1.0]]
    assert batch_session.requests[0][0].endswith("/api/embed")

    # Fallback para Ollama antigo (/api/embed 404 -> /api/embeddings).
    legacy_session = _FakeSession(
        [
            _FakeResponse(404, {"error": "not found"}),
            _FakeResponse(200, {"embedding": [0.5, 0.5]}),
        ]
    )
    legacy_client = OllamaEmbeddingClient(
        base_url="http://localhost:11434",
        model="nomic-embed-text",
        session=legacy_session,
    )
    assert legacy_client.embed(["x"]) == [[0.5, 0.5]]
    assert legacy_session.requests[1][0].endswith("/api/embeddings")


def test_fallback_automatico_para_palavra_chave_quando_ollama_offline(
    tmp_path: Path,
) -> None:
    vault = Vault(tmp_path)
    vault.write_note("servidor", "O servidor de casa guarda backups diários.")

    offline_session = _FakeSession([requests.ConnectionError("connection refused")])
    offline_client = OllamaEmbeddingClient(
        base_url="http://127.0.0.1:11434",
        session=offline_session,
    )

    result = vault.search_semantic("servidor de casa", k=3, embedder=offline_client)
    assert result.mode == "keyword"
    assert result.fallback_reason is not None
    assert "indisponível" in result.fallback_reason
    assert result.hits
    assert result.hits[0].name == "servidor.md"


def test_cli_recall_padrao_e_semantic_com_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("src.main.load_dotenv", lambda *args, **kwargs: False)
    vault = Vault(tmp_path / "vault")
    vault.write_note("hw", "Guia de firmware em microcontrolador com pinos GPIO.")
    vault.write_note("bolo", "Receita simples de bolo de cenoura.")
    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path / "vault"))

    # 1. Modo padrão (palavra-chave) não chama Ollama.
    def _boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("modo padrão não deve chamar rede")

    monkeypatch.setattr(requests, "post", _boom)
    kw_res = CliRunner().invoke(cli, ["recall", "bolo de cenoura"])
    assert kw_res.exit_code == 0
    assert "bolo.md" in kw_res.output

    # 2. Modo --semantic com Ollama mockado encontra "hw.md" ao buscar "ESP32".
    fake_embedder = _SemanticConceptEmbedder()
    monkeypatch.setattr("src.memory.vault.OllamaEmbeddingClient", lambda: fake_embedder)
    sem_res = CliRunner().invoke(cli, ["recall", "--semantic", "ESP32"])
    assert sem_res.exit_code == 0
    assert "hw.md" in sem_res.output
    assert "Aviso:" not in sem_res.stderr

    # 3. Modo --semantic com Ollama offline degrada para palavra-chave sem quebrar.
    class _FailingEmbedder:
        model = "nomic-embed-text"

        def embed(self, texts: list[str]) -> list[list[float]]:
            raise EmbeddingUnavailableError("Ollama local offline")

    monkeypatch.setattr("src.memory.vault.OllamaEmbeddingClient", lambda: _FailingEmbedder())
    fb_res = CliRunner().invoke(cli, ["recall", "--semantic", "bolo de cenoura"])
    assert fb_res.exit_code == 0
    assert "bolo.md" in fb_res.stdout
    assert "usando busca por palavra-chave" in fb_res.stderr


def test_latencia_busca_semantica_1000_notas_menor_que_2s(tmp_path: Path) -> None:
    dim = 768
    idx = SemanticIndex(tmp_path)
    idx.db_path.parent.mkdir(parents=True, exist_ok=True)

    target_vec = array("f", [0.0] * dim)
    target_vec[0] = 1.0
    other_vec = array("f", [0.0] * dim)
    other_vec[1] = 1.0

    rows = [
        (
            f"nota_{i:04d}.md",
            0,
            1.0,
            f"h{i}",
            dim,
            (target_vec if i == 777 else other_vec).tobytes(),
        )
        for i in range(1000)
    ]

    with sqlite3.connect(idx.db_path) as conn:
        conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT INTO meta(key, value) VALUES('model', 'nomic-embed-text')")
        conn.execute(
            "CREATE TABLE chunks ("
            "  note_name TEXT NOT NULL,"
            "  chunk_idx INTEGER NOT NULL,"
            "  mtime REAL NOT NULL,"
            "  content_hash TEXT NOT NULL,"
            "  dims INTEGER NOT NULL,"
            "  embedding BLOB NOT NULL,"
            "  PRIMARY KEY (note_name, chunk_idx)"
            ")"
        )
        conn.executemany("INSERT INTO chunks VALUES(?, ?, ?, ?, ?, ?)", rows)

    class _QueryOnlyEmbedder:
        model = "nomic-embed-text"

        def embed(self, texts: list[str]) -> list[list[float]]:
            vec = [0.0] * dim
            vec[0] = 1.0
            return [vec for _ in texts]

    start = time.perf_counter()
    hits = idx.search("ESP32", embedder=_QueryOnlyEmbedder(), k=3, sync_first=False)
    elapsed = time.perf_counter() - start

    assert hits
    assert hits[0].name == "nota_0777.md"
    assert hits[0].score > 0.99
    assert elapsed < 2.0, f"busca semântica em 1000 notas demorou {elapsed:.3f}s (>= 2.0s)"
