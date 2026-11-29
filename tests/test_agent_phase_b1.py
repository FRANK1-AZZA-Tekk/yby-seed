"""Testes da Fase B — Entrega B1: ação controlada (`vault_note_write`).

Cobre os três critérios obrigatórios de aceite (100% local, sem nuvem):
1. Aprovação humana (`[s]`): preview em stderr, execução única, limite de 1 escrita,
   recall em nova sessão (léxico e semântico/fallback), `--no-memory`/`YBY_AUTO_MEMORY`/D10.
2. Recusa humana (`[n]`, Enter padrão, EOF não interativo): zero efeitos no vault,
   `status == "aborted"` (exit 2), `--json` limpo, sem auto-memória.
3. Falha após aprovação (`VaultError` em `.yby/`, `OSError`, `TimeoutError`):
   `status == "error"` (exit 1), sem traceback solto, vault íntegro sem `.tmp` órfão
   e sem auto-memória.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest
from click.testing import CliRunner
from pydantic import ValidationError

from src.agent_loop import (
    ApprovalDeniedError,
    ApprovalRequest,
    ControlledAgentLoop,
    ToolRegistry,
    default_tool_registry,
)
from src.agent_loop.planner import ScriptedPlanner
from src.agent_loop.schemas import ToolCallStep, VaultNoteWriteArgs, parse_planner_step
from src.agent_loop.tools import ToolSpec
from src.main import cli
from src.memory.semantic import EmbeddingUnavailableError
from src.memory.vault import Vault
from src.safety.agent_policy import load_agent_policy


class _FakeSemanticEmbedder:
    """Embedder determinístico em memória (sem rede/Ollama)."""

    model = "fake-embed-v1"

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            low = text.casefold()
            v0 = 1.0 if ("b1" in low or "aprovacao" in low or "plano" in low) else 0.1
            v1 = 1.0 if ("arquitetura" in low or "local" in low) else 0.1
            v2 = 1.0 if ("rede" in low or "syncthing" in low) else 0.1
            vectors.append([v0, v1, v2])
        return vectors


class _OfflineEmbedder:
    model = "fake-embed-v1"

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise EmbeddingUnavailableError("Ollama local offline")


def _write_script(tmp_path: Path, steps: list[dict], name: str = "script.json") -> Path:
    script_path = tmp_path / name
    script_path.write_text(json.dumps(steps, ensure_ascii=False), encoding="utf-8")
    return script_path


def _vault_snapshot(vault_root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(vault_root).as_posix(): p.read_bytes()
        for p in sorted(vault_root.rglob("*"))
        if p.is_file()
    }


def _make_runner() -> CliRunner:
    return CliRunner()


# ---------------------------------------------------------------------------
# Política e schemas
# ---------------------------------------------------------------------------


def test_policy_vault_note_write_is_manual_write_and_human_only_intact() -> None:
    policy = load_agent_policy()
    assert "vault_note_write" in policy.actions
    rule = policy.actions["vault_note_write"]
    assert rule.autonomy == "manual"
    assert rule.risk == "write"
    decision = policy.decide("vault_note_write")
    assert decision.action == "ask"

    for forbidden in ("shell.exec", "secrets.read", "deploy", "data.delete"):
        assert policy.actions[forbidden].autonomy == "human_only"
        assert policy.decide(forbidden).action == "refuse"


def test_vault_note_write_args_trims_and_rejects_blank() -> None:
    parsed = VaultNoteWriteArgs(title="  Plano B1  ", body="  Texto da nota.  ")
    assert parsed.title == "Plano B1"
    assert parsed.body == "Texto da nota."

    with pytest.raises(ValidationError):
        VaultNoteWriteArgs(title="   ", body="ok")
    with pytest.raises(ValidationError):
        VaultNoteWriteArgs(title="ok", body="   \n\t ")


def test_tool_call_step_optional_plan_reason_and_backwards_compat() -> None:
    without_reason = parse_planner_step(
        '{"action":"tool","name":"echo_json","arguments":{"message":"oi"}}'
    )
    assert isinstance(without_reason, ToolCallStep)
    assert without_reason.plan_reason is None

    with_reason = parse_planner_step(
        '{"action":"tool","name":"vault_note_write",'
        '"arguments":{"title":"nota","body":"conteudo"},'
        '"plan_reason":"Registrar decisão da fase B1"}'
    )
    assert isinstance(with_reason, ToolCallStep)
    assert with_reason.plan_reason == "Registrar decisão da fase B1"


# ---------------------------------------------------------------------------
# Critério 1 — Aprovação humana ([s]) e consulta entre sessões
# ---------------------------------------------------------------------------


def test_b1_approval_cli_preview_stderr_writes_once_and_recalls_in_new_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault_root = tmp_path / "vault"
    vault = Vault(vault_root)
    vault.write_note("contexto", "Base local consolidada com Ollama.")

    script = _write_script(
        tmp_path,
        [
            {"action": "tool", "name": "vault_search", "arguments": {"query": "Ollama", "k": 3}},
            {
                "action": "tool",
                "name": "vault_note_write",
                "plan_reason": "Persistir resumo validado da entrega B1",
                "arguments": {
                    "title": "decisao-b1",
                    "body": "Entrega B1 aprovada com confirmacao manual e recall local.",
                },
            },
            {"action": "finish", "answer": {"status": "nota gravada", "note": "decisao-b1.md"}},
        ],
    )

    monkeypatch.setenv("YBY_VAULT_PATH", str(vault_root))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "0")

    runner = _make_runner()
    res = runner.invoke(
        cli,
        ["agent", "--script", str(script), "--json", "registre a decisao da fase B1"],
        input="s\n",
    )

    assert res.exit_code == 0, res.output
    data = json.loads(res.stdout)
    assert data["status"] == "completed"
    assert data["iterations"] == 3
    assert data["steps"][1]["detail"]["name"] == "vault_note_write"
    assert data["steps"][1]["detail"]["result"] == {
        "ok": True,
        "name": "decisao-b1.md",
        "title": "decisao-b1",
    }

    assert "[ação controlada]" in res.stderr
    assert "vault_note_write" in res.stderr
    assert "Persistir resumo validado da entrega B1" in res.stderr
    assert "decisao-b1" in res.stderr
    assert "Entrega B1 aprovada com confirmacao manual" in res.stderr

    assert (vault_root / "decisao-b1.md").exists()
    assert not (vault_root / "auto").exists()

    # Nova sessão isolada: recall léxico via CLI
    recall_res = _make_runner().invoke(cli, ["recall", "confirmacao manual"])
    assert recall_res.exit_code == 0
    assert "decisao-b1.md" in recall_res.stdout

    # Nova sessão isolada: recall semântico com embedder local mockado + fallback offline
    fresh_vault = Vault(vault_root)
    sem = fresh_vault.search_semantic("aprovacao plano B1", k=3, embedder=_FakeSemanticEmbedder())
    assert sem.mode == "semantic"
    assert any(hit.name == "decisao-b1.md" for hit in sem.hits)

    fb = fresh_vault.search_semantic("confirmacao manual", k=3, embedder=_OfflineEmbedder())
    assert fb.mode == "keyword"
    assert fb.fallback_reason is not None
    assert any(hit.name == "decisao-b1.md" for hit in fb.hits)


def test_b1_single_use_authorized_call_cannot_be_replayed(tmp_path: Path) -> None:
    vault = Vault(tmp_path / "vault")
    approvals: list[ApprovalRequest] = []

    def approve(req: ApprovalRequest) -> bool:
        approvals.append(req)
        return True

    registry = default_tool_registry(vault=vault, include_vault=True, approve=approve)
    call = registry.authorize("vault_note_write", {"title": "unica", "body": "execucao unica"})
    assert len(approvals) == 1

    first = registry.execute(call)
    assert first == {"ok": True, "name": "unica.md", "title": "unica"}

    with pytest.raises(PermissionError, match="já usada"):
        registry.execute(call)


def test_b1_max_write_actions_blocks_second_write_without_reprompting(tmp_path: Path) -> None:
    vault = Vault(tmp_path / "vault")
    prompt_count = 0

    def approve(req: ApprovalRequest) -> bool:
        nonlocal prompt_count
        prompt_count += 1
        return True

    registry = default_tool_registry(vault=vault, include_vault=True, approve=approve)
    planner = ScriptedPlanner(
        [
            {
                "action": "tool",
                "name": "vault_note_write",
                "arguments": {"title": "primeira", "body": "primeira nota"},
            },
            {
                "action": "tool",
                "name": "vault_note_write",
                "arguments": {"title": "segunda", "body": "nao deve executar"},
            },
            {"action": "finish", "answer": {"ok": True}},
        ]
    )
    loop = ControlledAgentLoop(
        registry=registry,
        planner=planner,
        max_write_actions=1,
        abort_on_denial=True,
    )
    res = loop.run("gravar duas notas")

    assert res.status == "error"
    assert prompt_count == 1
    assert (vault.root / "primeira.md").exists()
    assert not (vault.root / "segunda.md").exists()
    assert res.steps[-1].error is not None
    assert "limite de 1" in res.steps[-1].error


def test_b1_auto_memory_respects_no_memory_and_env_toggle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = _write_script(
        tmp_path,
        [
            {
                "action": "tool",
                "name": "vault_note_write",
                "arguments": {"title": "registro-b1", "body": "nota controlada"},
            },
            {"action": "finish", "answer": {"resumo": "ok"}},
        ],
    )

    # Caso A: --no-memory com YBY_AUTO_MEMORY=1 -> nota manual gravada, auto/ ausente
    vault_no_mem = tmp_path / "vault_no_mem"
    monkeypatch.setenv("YBY_VAULT_PATH", str(vault_no_mem))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")
    res_no_mem = _make_runner().invoke(
        cli,
        [
            "agent",
            "--script",
            str(script),
            "--no-memory",
            "--json",
            "lembre que a entrega B1 usa aprovacao manual",
        ],
        input="s\n",
    )
    assert res_no_mem.exit_code == 0
    assert (vault_no_mem / "registro-b1.md").exists()
    assert not (vault_no_mem / "auto").exists()

    # Caso B: YBY_AUTO_MEMORY=1 sem --no-memory -> nota manual + nota em auto/
    vault_with_mem = tmp_path / "vault_with_mem"
    monkeypatch.setenv("YBY_VAULT_PATH", str(vault_with_mem))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")
    res_with_mem = _make_runner().invoke(
        cli,
        [
            "agent",
            "--script",
            str(script),
            "--json",
            "lembre que a entrega B1 usa aprovacao manual",
        ],
        input="s\n",
    )
    assert res_with_mem.exit_code == 0
    assert (vault_with_mem / "registro-b1.md").exists()
    auto_notes = list((vault_with_mem / "auto").glob("*.md"))
    assert len(auto_notes) == 1


def test_b1_sensitive_argument_shows_d10_warning_in_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault_root = tmp_path / "vault"
    script = _write_script(
        tmp_path,
        [
            {
                "action": "tool",
                "name": "vault_note_write",
                "arguments": {
                    "title": "rascunho",
                    "body": "chave ficticia sk-or-v1-1234567890abcdef1234567890abcdef",
                },
            },
            {"action": "finish", "answer": {"ok": True}},
        ],
    )
    monkeypatch.setenv("YBY_VAULT_PATH", str(vault_root))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "0")

    res = _make_runner().invoke(
        cli,
        ["agent", "--script", str(script), "--json", "salvar rascunho"],
        input="n\n",
    )
    assert res.exit_code == 2
    assert "[AVISO D10]" in res.stderr
    assert not (vault_root / "rascunho.md").exists()


# ---------------------------------------------------------------------------
# Critério 2 — Recusa humana ([n], Enter padrão, EOF não interativo)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("user_input", ["n\n", "\n", ""])
def test_b1_refusal_and_eof_abort_with_zero_side_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, user_input: str
) -> None:
    vault_root = tmp_path / "vault"
    vault = Vault(vault_root)
    vault.write_note("existente", "Conteúdo preservado antes da recusa.")
    before = _vault_snapshot(vault_root)

    script = _write_script(
        tmp_path,
        [
            {
                "action": "tool",
                "name": "vault_note_write",
                "arguments": {"title": "nao-gravar", "body": "nao pode existir"},
            },
            {"action": "finish", "answer": {"ok": True}},
        ],
    )
    monkeypatch.setenv("YBY_VAULT_PATH", str(vault_root))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")

    res = _make_runner().invoke(
        cli,
        ["agent", "--script", str(script), "--json", "lembre que nao deve gravar"],
        input=user_input,
    )

    assert res.exit_code == 2
    assert "Traceback" not in res.output
    data = json.loads(res.stdout)
    assert data["status"] == "aborted"
    assert data["abort_reason"]
    assert "não aprovada" in data["abort_reason"]
    assert _vault_snapshot(vault_root) == before
    assert not (vault_root / "auto").exists()


def test_b1_refusal_never_invokes_handler_and_raises_approval_denied(tmp_path: Path) -> None:
    calls = 0

    def handler(_args: VaultNoteWriteArgs) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {"ok": True}

    registry = ToolRegistry(policy=load_agent_policy(), approve=lambda _req: False)
    registry.register(
        ToolSpec(
            name="vault_note_write",
            description="Write mock",
            args_model=VaultNoteWriteArgs,
            handler=handler,
        )
    )

    with pytest.raises(ApprovalDeniedError):
        registry.authorize("vault_note_write", {"title": "t", "body": "b"})

    planner = ScriptedPlanner(
        [
            {
                "action": "tool",
                "name": "vault_note_write",
                "arguments": {"title": "t", "body": "b"},
            },
            {"action": "finish", "answer": {"ok": True}},
        ]
    )
    loop = ControlledAgentLoop(registry=registry, planner=planner, abort_on_denial=True)
    res = loop.run("tentar escrita")
    assert res.status == "aborted"
    assert res.abort_reason is not None
    assert calls == 0


# ---------------------------------------------------------------------------
# Critério 3 — Falha de execução após aprovação (VaultError, OSError, timeout)
# ---------------------------------------------------------------------------


def test_b1_post_approval_vault_error_yby_path_keeps_vault_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault_root = tmp_path / "vault"
    vault = Vault(vault_root)
    vault.write_note("base", "Nota íntegra existente.")
    before = _vault_snapshot(vault_root)

    script = _write_script(
        tmp_path,
        [
            {
                "action": "tool",
                "name": "vault_note_write",
                "arguments": {"title": ".yby/proibido", "body": "tentativa invalida"},
            },
            {"action": "finish", "answer": {"ok": True}},
        ],
    )
    monkeypatch.setenv("YBY_VAULT_PATH", str(vault_root))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")

    res = _make_runner().invoke(
        cli,
        ["agent", "--script", str(script), "--json", "lembre que houve erro"],
        input="s\n",
    )

    assert res.exit_code == 1
    assert "Traceback" not in res.output
    data = json.loads(res.stdout)
    assert data["status"] == "error"
    assert data["steps"][0]["error"]
    assert ".yby" in data["steps"][0]["error"]
    assert _vault_snapshot(vault_root) == before
    assert list(vault_root.rglob("*.tmp")) == []
    assert not (vault_root / "auto").exists()
    assert Vault(vault_root).search("íntegra")[0].name == "base.md"


def test_b1_post_approval_io_error_returns_error_and_leaves_no_tmp_or_auto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault_root = tmp_path / "vault"
    vault = Vault(vault_root)
    vault.write_note("estavel", "Conteúdo estável.")
    before = _vault_snapshot(vault_root)

    def _boom(self: Vault, title: str, content: str) -> Path:
        raise OSError("disco cheio simulado")

    monkeypatch.setattr(Vault, "write_note", _boom)

    script = _write_script(
        tmp_path,
        [
            {
                "action": "tool",
                "name": "vault_note_write",
                "arguments": {"title": "falha-io", "body": "conteudo"},
            },
            {"action": "finish", "answer": {"ok": True}},
        ],
    )
    monkeypatch.setenv("YBY_VAULT_PATH", str(vault_root))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")

    res = _make_runner().invoke(
        cli,
        ["agent", "--script", str(script), "--json", "lembre que falhou escrita"],
        input="s\n",
    )

    assert res.exit_code == 1
    assert "Traceback" not in res.output
    data = json.loads(res.stdout)
    assert data["status"] == "error"
    assert "disco cheio simulado" in (data["steps"][0]["error"] or "")
    assert _vault_snapshot(vault_root) == before
    assert list(vault_root.rglob("*.tmp")) == []
    assert not (vault_root / "auto").exists()


def test_b1_post_approval_timeout_returns_error_status() -> None:
    release = threading.Event()

    def slow_write(_args: VaultNoteWriteArgs) -> dict[str, object]:
        release.wait(timeout=2.0)
        time.sleep(0.01)
        return {"ok": True}

    registry = ToolRegistry(policy=load_agent_policy(), approve=lambda _req: True)
    registry.register(
        ToolSpec(
            name="vault_note_write",
            description="Escrita lenta simulada",
            args_model=VaultNoteWriteArgs,
            handler=slow_write,
        )
    )
    planner = ScriptedPlanner(
        [
            {
                "action": "tool",
                "name": "vault_note_write",
                "arguments": {"title": "lenta", "body": "demora"},
            },
            {"action": "finish", "answer": {"ok": True}},
        ]
    )
    loop = ControlledAgentLoop(
        registry=registry,
        planner=planner,
        tool_timeout_seconds=0.05,
        abort_on_denial=True,
    )
    try:
        res = loop.run("escrita com timeout")
    finally:
        release.set()

    assert res.status == "error"
    assert res.steps[0].error is not None
    assert "excedeu" in res.steps[0].error
