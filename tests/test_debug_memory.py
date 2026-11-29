"""Testes de regressão de robustez e performance da memória (D8) da rodada de debug."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.memory.semantic import OllamaEmbeddingClient, SemanticIndex
from src.memory.vault import Vault, VaultError


class _FakeEmbedder:
    model = "fake-embed"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]


def test_vault_bloqueia_leitura_e_escrita_na_pasta_interna_yby(tmp_path: Path) -> None:
    vault = Vault(tmp_path)

    for forbidden in (".yby/index", ".yby/hack.md", "sub/../.yby/secret"):
        with pytest.raises(VaultError, match=r"\.yby"):
            vault.write_note(forbidden, "conteudo")
        with pytest.raises(VaultError, match=r"\.yby"):
            vault.read_note(forbidden)


def test_vault_ignora_arquivo_utf8_corrompido_e_continua_buscando(tmp_path: Path) -> None:
    vault = Vault(tmp_path)
    vault.write_note("valida", "projeto yby seed local")
    (tmp_path / "corrompida.md").write_bytes(b"\xff\xfe\xfd dados binarios")

    hits = vault.search("projeto yby")
    assert [h.name for h in hits] == ["valida.md"]

    with pytest.raises(VaultError, match="falha ao ler"):
        vault.read_note("corrompida")


def test_vault_e_semantic_ignoram_symlink_externo_e_diretorio_md(tmp_path: Path) -> None:
    outside = tmp_path / "fora.txt"
    outside.write_text("segredo externo\n", encoding="utf-8")

    vault_dir = tmp_path / "vault"
    vault = Vault(vault_dir)
    vault.write_note("boa", "documentacao local confiavel")
    (vault_dir / "escape.md").symlink_to(outside)
    (vault_dir / "pasta.md").mkdir()

    assert vault.list_notes() == ["boa.md"]

    kw_hits = vault.search("documentacao confiavel")
    assert [h.name for h in kw_hits] == ["boa.md"]

    sem_res = vault.search_semantic("documentacao confiavel", embedder=_FakeEmbedder())
    assert sem_res.mode == "semantic"
    assert [h.name for h in sem_res.hits] == ["boa.md"]


def test_write_note_falha_em_oserror_limpa_tmp_e_lanca_vault_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault = Vault(tmp_path)

    def _boom_replace(_src: object, _dst: object) -> None:
        raise OSError("disco cheio")

    monkeypatch.setattr("src.memory.vault.os.replace", _boom_replace)

    with pytest.raises(VaultError, match="falha ao gravar"):
        vault.write_note("falha", "conteudo")

    assert not (tmp_path / "falha.md.tmp").exists()


def test_semantic_search_usa_uma_conexao_sqlite_e_fecha_sem_vazamento(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault = Vault(tmp_path)
    vault.write_note("nota1", "arquitetura local first")

    opened: list[sqlite3.Connection] = []
    original_connect = SemanticIndex._connect

    def tracking_connect(self: SemanticIndex) -> sqlite3.Connection:
        conn = original_connect(self)
        opened.append(conn)
        return conn

    monkeypatch.setattr(SemanticIndex, "_connect", tracking_connect)

    result = vault.search_semantic("arquitetura", embedder=_FakeEmbedder())
    assert result.mode == "semantic"
    assert len(result.hits) == 1
    assert len(opened) == 1

    # Conexão precisa estar fechada (execução deve levantar ProgrammingError).
    with pytest.raises(sqlite3.ProgrammingError):
        opened[0].execute("SELECT 1")


def test_ollama_embedding_client_reutiliza_sessao_e_fecha_limpamente() -> None:
    client = OllamaEmbeddingClient(base_url="http://127.0.0.1:11434")
    s1 = client._get_client()
    s2 = client._get_client()
    assert s1 is s2
    client.close()
    assert client._session is None
