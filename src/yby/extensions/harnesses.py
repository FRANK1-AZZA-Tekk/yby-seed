"""Adaptadores de harness locais (execução agêntica plugável)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class HarnessResult:
    ok: bool
    detail: str
    data: dict[str, Any]


class LocalAgentLoopHarness:
    """Harness mínimo: valida intent e devolve plano — não auto-aprova side effects."""

    name = "local-agent-loop"
    offline_safe = True

    def plan(self, goal: str, *, context: dict[str, Any] | None = None) -> HarnessResult:
        text = (goal or "").strip()
        if not text:
            return HarnessResult(ok=False, detail="goal vazio", data={})
        steps = [
            "classificar intenção local",
            "selecionar skill/plugin offline_safe",
            "publicar sugestão no Agent Feed",
            "aguardar HITL (approve/dismiss)",
        ]
        return HarnessResult(
            ok=True,
            detail="plano local gerado (sem execução automática)",
            data={"goal": text, "steps": steps, "context": context or {}},
        )
