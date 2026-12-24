"""Sandbox: rede, RLIMIT_NPROC e audit hook verificável."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.security.sandbox_executor import SandboxExecutor

ROOT = Path(__file__).resolve().parents[2]
SANDBOX_SRC = (ROOT / "src" / "security" / "sandbox_executor.py").read_text(encoding="utf-8")


def test_sandbox_documenta_defesa_em_profundidade() -> None:
    assert "defesa em profundidade" in SANDBOX_SRC
    assert "src/yby_machine/wasm_runtime.py" in SANDBOX_SRC


def test_audit_hook_nao_usa_evento_nao_verificado() -> None:
    assert "object.__getattribute__" not in SANDBOX_SRC


def test_rlimit_nproc_zero_no_codigo() -> None:
    assert "RLIMIT_NPROC" in SANDBOX_SRC


def test_network_enabled_false_isola_ou_recusa(monkeypatch: pytest.MonkeyPatch) -> None:
    sandbox = SandboxExecutor(timeout=3, memory_limit_mb=128, network_enabled=False)
    result = sandbox.execute("import math\nprint(math.sqrt(4))\n")
    if result["success"]:
        assert "2.0" in result["stdout"]
        cmd = sandbox._command_for(Path("/tmp/sandbox_script.py"))
        joined = " ".join(cmd)
        assert "unshare" in joined or "bwrap" in joined
    else:
        assert result["error"]
        assert "rede" in (result["error"] + str(result.get("details") or "")).lower() or (
            "network" in (result["error"] + str(result.get("details") or "")).lower()
        )


def test_sem_isolamento_recusa_quando_rede_desligada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "src.security.sandbox_executor._network_isolation_prefix",
        lambda: None,
    )
    monkeypatch.setattr("src.security.sandbox_executor._ISOLATION_PREFIX_CACHE", None)
    sandbox = SandboxExecutor(timeout=2, network_enabled=False)
    result = sandbox.execute("print(1)\n")
    assert result["success"] is False
    assert result["exit_code"] != 0
