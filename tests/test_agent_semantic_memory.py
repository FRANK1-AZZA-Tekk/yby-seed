"""Testes de recall semântico, tool vault_search_semantic e memória automática no agent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from src.agent_loop.loop import ControlledAgentLoop
from src.agent_loop.planner import ScriptedPlanner
from src.agent_loop.tools import default_tool_registry
from src.main import _format_agent_reply_for_memory, cli
from src.memory.semantic import EmbeddingUnavailableError
from src.memory.vault import Vault
from src.safety.agent_policy import load_agent_policy


class _FakeSemanticEmbedder:
    """Embedder determinístico em memória (sem HTTP/Ollama).

    Mapeia termos sem overlap léxico para o mesmo eixo vetorial (ex.: "esp32" e
    "microcontrolador" compartilham a dimensão 0; "wireguard"/"túnel" compartilham
    a dimensão 1; "café" fica na dimensão 2).
    """

    model = "fake-embed-test"

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def _vector(self, text: str) -> list[float]:
        lowered = text.casefold()
        vec = [0.0, 0.0, 0.0, 0.05]
        if any(tok in lowered for tok in ("esp32", "microcontrolador", "sensor", "iot")):
            vec[0] += 1.0
        if any(tok in lowered for tok in ("wireguard", "tunel", "túnel", "vpn", "esp32")):
            vec[1] += 0.45 if "esp32" in lowered and "vpn" not in lowered else 1.0
        if any(tok in lowered for tok in ("café", "cafe", "receita", "cozinha")):
            vec[2] += 1.0
        return vec

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [self._vector(item) for item in texts]


class _FailingEmbedder:
    """Simula Ollama local offline ou modelo de embedding ausente."""

    model = "fake-embed-offline"

    def __init__(self, reason: str = "ollama local indisponível") -> None:
        self.reason = reason
        self.calls: int = 0

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        raise EmbeddingUnavailableError(self.reason)


def _populate_vault(root: Path) -> Vault:
    vault = Vault(root)
    vault.write_note(
        "hardware",
        "# Hardware\n\nPlaca com microcontrolador para leitura de sensor IoT no quarto.\n",
    )
    vault.write_note(
        "rede",
        "# Rede\n\nAcesso remoto por túnel VPN WireGuard para o servidor doméstico.\n",
    )
    vault.write_note(
        "culinaria",
        "# Culinária\n\nReceita de café coado sem açúcar pela manhã.\n",
    )
    return vault


def _write_script(tmp_path: Path, name: str, steps: list[dict[str, object]]) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(steps, ensure_ascii=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# 1. recall --semantic / -k vs recall por palavra-chave
# ---------------------------------------------------------------------------


def test_recall_semantic_usa_embeddings_sem_overlap_lexico_e_respeita_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _populate_vault(tmp_path)
    embedder = _FakeSemanticEmbedder()
    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path))
    monkeypatch.setattr("src.memory.vault.OllamaEmbeddingClient", lambda: embedder)

    res_k1 = CliRunner().invoke(cli, ["recall", "--semantic", "-k", "1", "ESP32"])
    assert res_k1.exit_code == 0, res_k1.output
    lines_k1 = [line for line in res_k1.stdout.splitlines() if line.strip()]
    assert len(lines_k1) == 1
    assert lines_k1[0].endswith("hardware.md")
    assert res_k1.stderr == ""

    res_k2 = CliRunner().invoke(cli, ["recall", "--semantic", "--limit", "2", "ESP32"])
    assert res_k2.exit_code == 0, res_k2.output
    lines_k2 = [line for line in res_k2.stdout.splitlines() if line.strip()]
    assert len(lines_k2) == 2
    assert lines_k2[0].endswith("hardware.md")
    assert lines_k2[1].endswith("rede.md")


def test_recall_padrao_mantem_busca_por_palavra_chave_sem_embeddings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _populate_vault(tmp_path)

    def _forbidden_embedder() -> object:
        raise AssertionError("recall padrão não deve instanciar provedor de embeddings")

    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path))
    monkeypatch.setattr("src.memory.vault.OllamaEmbeddingClient", _forbidden_embedder)

    res = CliRunner().invoke(cli, ["recall", "microcontrolador"])
    assert res.exit_code == 0, res.output
    lines = [line for line in res.stdout.splitlines() if line.strip()]
    assert lines
    assert lines[0].endswith("hardware.md")


def test_recall_semantic_fallback_automatico_para_palavra_chave_quando_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _populate_vault(tmp_path)
    failing = _FailingEmbedder("ollama local offline")
    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path))
    monkeypatch.setattr("src.memory.vault.OllamaEmbeddingClient", lambda: failing)

    res = CliRunner().invoke(cli, ["recall", "--semantic", "microcontrolador"])
    assert res.exit_code == 0, res.output
    assert "hardware.md" in res.stdout
    assert "busca semântica indisponível" in res.stderr
    assert "ollama local offline" in res.stderr
    assert failing.calls >= 1


# ---------------------------------------------------------------------------
# 2. Tool vault_search_semantic no agent_loop + política real
# ---------------------------------------------------------------------------


def test_politica_real_permite_vault_search_semantic_como_autonomous_read() -> None:
    policy = load_agent_policy()
    decision = policy.decide("vault_search_semantic")
    assert decision.action == "run"
    rule = policy.actions["vault_search_semantic"]
    assert rule.autonomy == "autonomous"
    assert rule.risk == "read"


def test_default_tool_registry_inclui_vault_search_semantic_apenas_com_vault(
    tmp_path: Path,
) -> None:
    sem_vault = default_tool_registry(include_vault=False)
    assert sem_vault.names() == ["echo_json"]

    vault = _populate_vault(tmp_path)
    com_vault = default_tool_registry(
        vault=vault,
        include_vault=True,
        embedder=_FakeSemanticEmbedder(),
    )
    assert com_vault.names() == [
        "echo_json",
        "vault_note_write",
        "vault_search",
        "vault_search_semantic",
    ]
    assert "vault_search_semantic" in com_vault.describe_for_prompt()


def test_agent_loop_executa_vault_search_semantic_com_politica_real(
    tmp_path: Path,
) -> None:
    vault = _populate_vault(tmp_path)
    registry = default_tool_registry(
        vault=vault,
        include_vault=True,
        policy=load_agent_policy(),
        approve=None,
        embedder=_FakeSemanticEmbedder(),
    )
    planner = ScriptedPlanner(
        [
            {
                "action": "tool",
                "name": "vault_search_semantic",
                "arguments": {"query": "ESP32", "k": 2},
            },
            {
                "action": "finish",
                "answer": {"summary": "Encontrei a nota hardware.md sobre o sensor."},
            },
        ]
    )
    loop = ControlledAgentLoop(registry=registry, planner=planner, max_iterations=4)
    result = loop.run("Encontre notas relacionadas a ESP32")

    assert result.status == "completed"
    assert result.iterations == 2
    tool_step = result.steps[0]
    assert tool_step.kind == "tool"
    assert tool_step.error is None
    tool_output = tool_step.detail["result"]
    assert tool_output["ok"] is True
    assert tool_output["mode"] == "semantic"
    assert "fallback_reason" not in tool_output
    hit_names = [item["name"] for item in tool_output["hits"]]
    assert hit_names == ["hardware.md", "rede.md"]


def test_vault_search_semantic_degrada_para_palavra_chave_quando_embeddings_falham(
    tmp_path: Path,
) -> None:
    vault = _populate_vault(tmp_path)
    failing = _FailingEmbedder("modelo nomic-embed-text ausente")
    registry = default_tool_registry(
        vault=vault,
        include_vault=True,
        policy=load_agent_policy(),
        embedder=failing,
    )
    planner = ScriptedPlanner(
        [
            {
                "action": "tool",
                "name": "vault_search_semantic",
                "arguments": {"query": "microcontrolador", "k": 2},
            },
            {"action": "finish", "answer": {"summary": "Busca concluída com fallback."}},
        ]
    )
    loop = ControlledAgentLoop(registry=registry, planner=planner, max_iterations=4)
    result = loop.run("Busque microcontrolador no vault")

    assert result.status == "completed"
    tool_output = result.steps[0].detail["result"]
    assert tool_output["ok"] is True
    assert tool_output["mode"] == "keyword"
    assert tool_output["fallback_reason"] == "modelo nomic-embed-text ausente"
    hit_names = [item["name"] for item in tool_output["hits"]]
    assert hit_names
    assert hit_names[0] == "hardware.md"


def test_cli_agent_executa_vault_search_semantic_e_emite_json_valido(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault_dir = tmp_path / "vault"
    _populate_vault(vault_dir)
    script = _write_script(
        tmp_path,
        "semantic_tool.json",
        [
            {
                "action": "tool",
                "name": "vault_search_semantic",
                "arguments": {"query": "ESP32", "k": 1},
            },
            {
                "action": "finish",
                "answer": {"summary": "hardware.md trata do microcontrolador IoT."},
            },
        ],
    )
    monkeypatch.setenv("YBY_VAULT_PATH", str(vault_dir))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "0")
    monkeypatch.setattr(
        "src.memory.vault.OllamaEmbeddingClient",
        lambda: _FakeSemanticEmbedder(),
    )

    res = CliRunner().invoke(
        cli,
        ["agent", "--script", str(script), "--json", "Consulte notas de ESP32"],
    )
    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["status"] == "completed"
    tool_result = payload["steps"][0]["detail"]["result"]
    assert tool_result["mode"] == "semantic"
    assert tool_result["hits"][0]["name"] == "hardware.md"


# ---------------------------------------------------------------------------
# 3. Memória automática no comando `agent`
# ---------------------------------------------------------------------------


def test_format_agent_reply_for_memory() -> None:
    assert _format_agent_reply_for_memory(None) == ""
    assert _format_agent_reply_for_memory({}) == ""
    assert _format_agent_reply_for_memory({"summary": "  Texto limpo  "}) == "Texto limpo"
    multi = _format_agent_reply_for_memory({"ok": True, "resumo": "PC Hub em Debian 12"})
    assert json.loads(multi) == {"ok": True, "resumo": "PC Hub em Debian 12"}


def test_agent_grava_memoria_automatica_apos_completed_e_preserva_stdout_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    script = _write_script(
        tmp_path,
        "finish.json",
        [
            {
                "action": "finish",
                "answer": {"summary": "Anotado: o PC Hub roda Debian 12 com Ollama local."},
            }
        ],
    )
    monkeypatch.setenv("YBY_VAULT_PATH", str(vault_dir))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")

    res = CliRunner().invoke(
        cli,
        [
            "agent",
            "--script",
            str(script),
            "--json",
            "Lembre que o PC Hub roda Debian 12 com Ollama local.",
        ],
    )
    assert res.exit_code == 0, res.output
    # stdout deve permanecer estritamente JSON válido
    payload = json.loads(res.stdout)
    assert payload["status"] == "completed"
    # aviso de memória vai exclusivamente para stderr
    assert "nota gravada: auto/" in res.stderr

    notes = Vault(vault_dir).list_notes()
    assert len(notes) == 1
    assert notes[0].startswith("auto/")
    content = Vault(vault_dir).read_note(notes[0])
    assert "Debian 12" in content


def test_agent_respeita_no_memory_e_env_desabilitada(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    script = _write_script(
        tmp_path,
        "finish.json",
        [{"action": "finish", "answer": {"summary": "Preferência registrada."}}],
    )
    monkeypatch.setenv("YBY_VAULT_PATH", str(vault_dir))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")

    res_flag = CliRunner().invoke(
        cli,
        [
            "agent",
            "--no-memory",
            "--script",
            str(script),
            "Prefiro respostas curtas e objetivas em português.",
        ],
    )
    assert res_flag.exit_code == 0, res_flag.output
    assert Vault(vault_dir).list_notes() == []

    monkeypatch.setenv("YBY_AUTO_MEMORY", "0")
    res_env = CliRunner().invoke(
        cli,
        [
            "agent",
            "--script",
            str(script),
            "Prefiro respostas curtas e objetivas em português.",
        ],
    )
    assert res_env.exit_code == 0, res_env.output
    assert Vault(vault_dir).list_notes() == []


def test_agent_respeita_d10_para_conteudo_sensivel_com_e_sem_tty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    script = _write_script(
        tmp_path,
        "finish.json",
        [{"action": "finish", "answer": {"summary": "Contato processado."}}],
    )
    prompt = "Anote que meu e-mail de trabalho é dev@empresa.com.br."
    monkeypatch.setenv("YBY_VAULT_PATH", str(vault_dir))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")

    # Sem TTY: bloqueia gravação sem travar e mantém stdout JSON limpo
    monkeypatch.setattr("src.main._has_tty", lambda: False)
    res_no_tty = CliRunner().invoke(
        cli,
        ["agent", "--script", str(script), "--json", prompt],
    )
    assert res_no_tty.exit_code == 0, res_no_tty.output
    assert json.loads(res_no_tty.stdout)["status"] == "completed"
    assert "nota não gravada" in res_no_tty.stderr
    assert Vault(vault_dir).list_notes() == []

    # Com TTY: recusa -> não grava; confirmação -> grava e preserva JSON em stdout
    monkeypatch.setattr("src.main._has_tty", lambda: True)
    res_deny = CliRunner().invoke(
        cli,
        ["agent", "--script", str(script), "--json", prompt],
        input="n\n",
    )
    assert res_deny.exit_code == 0, res_deny.output
    assert json.loads(res_deny.stdout)["status"] == "completed"
    assert "nota não gravada" in res_deny.stderr
    assert Vault(vault_dir).list_notes() == []

    res_allow = CliRunner().invoke(
        cli,
        ["agent", "--script", str(script), "--json", prompt],
        input="s\n",
    )
    assert res_allow.exit_code == 0, res_allow.output
    assert json.loads(res_allow.stdout)["status"] == "completed"
    assert "nota gravada: auto/" in res_allow.stderr
    assert len(Vault(vault_dir).list_notes()) == 1


@pytest.mark.parametrize(
    ("steps", "expected_code"),
    [
        ([{"action": "abort", "reason": "cancelado pelo planner"}], 2),
        (
            [
                {
                    "action": "tool",
                    "name": "tool_inexistente",
                    "arguments": {},
                }
            ],
            1,
        ),
    ],
)
def test_agent_nao_grava_memoria_quando_aborted_ou_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    steps: list[dict[str, object]],
    expected_code: int,
) -> None:
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    script = _write_script(tmp_path, "non_completed.json", steps)
    monkeypatch.setenv("YBY_VAULT_PATH", str(vault_dir))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")

    res = CliRunner().invoke(
        cli,
        [
            "agent",
            "--script",
            str(script),
            "Lembre que decidi manter o servidor local em Debian 12.",
        ],
    )
    assert res.exit_code == expected_code
    assert Vault(vault_dir).list_notes() == []
