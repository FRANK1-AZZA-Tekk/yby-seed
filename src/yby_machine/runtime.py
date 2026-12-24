"""Supervisor de micro-app: circuit breaker, violação de permissão e rollback lógico."""

from __future__ import annotations

from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from src.yby_machine.permissions import (
    MicroAppPermissions,
    build_csp_from_permissions,
    host_allowed,
    resolve_permissions,
)
from src.yby_machine.spec import YBYSpec


class RuntimeViolation(BaseModel):
    """Erro estruturado em pt-BR; o restante do yby-seed permanece de pé."""

    ok: bool = False
    code: str
    message: str
    restored: bool = False
    spec: dict[str, Any] | None = None
    csp: str | None = None


class RuntimeOk(BaseModel):
    ok: bool = True
    spec: dict[str, Any]
    csp: str
    steps: int = 0
    elapsed_ms: int = 0


class SpecSupervisor:
    """Guarda o último YBY-Spec válido e restaura em falha de atualização/execução."""

    def __init__(self, spec: YBYSpec | None = None) -> None:
        self.last_valid: YBYSpec | None = spec

    def snapshot(self) -> dict[str, Any] | None:
        if self.last_valid is None:
            return None
        return self.last_valid.model_dump(mode="json")

    def _fail(
        self,
        *,
        code: str,
        message: str,
    ) -> RuntimeViolation:
        restored = self.last_valid is not None
        csp = None
        spec_dump = None
        if self.last_valid is not None:
            spec_dump = self.last_valid.model_dump(mode="json")
            csp = build_csp_from_permissions(resolve_permissions(self.last_valid))
        return RuntimeViolation(
            code=code,
            message=message,
            restored=restored,
            spec=spec_dump,
            csp=csp,
        )

    def apply_update(
        self,
        candidate: YBYSpec | dict[str, Any],
        *,
        elapsed_ms: int = 0,
        loop_steps: int = 0,
        requested_host: str | None = None,
        compiled_csp: str | None = None,
    ) -> RuntimeOk | RuntimeViolation:
        """Valida atualização; em violação restaura o último spec válido."""

        try:
            spec = candidate if isinstance(candidate, YBYSpec) else YBYSpec.model_validate(candidate)
        except ValidationError as exc:
            return self._fail(
                code="spec_invalida",
                message=f"YBY-Spec rejeitado na validação: {exc.errors()[0]['msg']}",
            )

        perms = resolve_permissions(spec)
        expected_csp = build_csp_from_permissions(perms)
        if "unsafe-eval" in expected_csp:
            return self._fail(
                code="csp_insegura",
                message="CSP derivada contém unsafe-eval; atualização abortada.",
            )
        if compiled_csp is not None and compiled_csp.strip() != expected_csp:
            return self._fail(
                code="csp_divergente",
                message="CSP compilada diverge do manifesto de permissões; último spec válido restaurado.",
            )
        if elapsed_ms > perms.execution.timeout_ms:
            return self._fail(
                code="timeout",
                message=(
                    f"Circuit breaker: execução excedeu timeout_ms="
                    f"{perms.execution.timeout_ms} (observado {elapsed_ms} ms)."
                ),
            )
        if loop_steps > perms.execution.max_loop_steps:
            return self._fail(
                code="max_loop_steps",
                message=(
                    f"Circuit breaker: execução excedeu max_loop_steps="
                    f"{perms.execution.max_loop_steps} (observado {loop_steps})."
                ),
            )
        if requested_host and not host_allowed(perms, requested_host):
            return self._fail(
                code="permissao_rede",
                message=f"Host não permitido pelo manifesto: {requested_host}.",
            )
        self.last_valid = spec
        return RuntimeOk(
            spec=spec.model_dump(mode="json"),
            csp=expected_csp,
            steps=loop_steps,
            elapsed_ms=elapsed_ms,
        )

    def run_steps(
        self,
        spec: YBYSpec,
        steps: list[Callable[[], Any]],
        *,
        elapsed_ms: int = 0,
        requested_host: str | None = None,
    ) -> RuntimeOk | RuntimeViolation:
        """Executa passos com teto de loop; aborta sem derrubar o processo."""

        applied = self.apply_update(
            spec,
            elapsed_ms=elapsed_ms,
            loop_steps=0,
            requested_host=requested_host,
        )
        if isinstance(applied, RuntimeViolation):
            return applied

        perms = resolve_permissions(spec)
        if elapsed_ms > perms.execution.timeout_ms:
            return self._fail(
                code="timeout",
                message=(
                    f"Circuit breaker: execução excedeu timeout_ms="
                    f"{perms.execution.timeout_ms}."
                ),
            )
        if len(steps) > perms.execution.max_loop_steps:
            return self._fail(
                code="max_loop_steps",
                message=(
                    f"Circuit breaker: {len(steps)} passos excedem max_loop_steps="
                    f"{perms.execution.max_loop_steps}."
                ),
            )
        try:
            for index, step in enumerate(steps, start=1):
                if index > perms.execution.max_loop_steps:
                    return self._fail(
                        code="max_loop_steps",
                        message="Circuit breaker: teto de passos atingido durante a execução.",
                    )
                step()
        except Exception as exc:  # noqa: BLE001
            return self._fail(
                code="execucao_abortada",
                message=f"Execução abortada com falha controlada: {exc}",
            )
        return RuntimeOk(
            spec=spec.model_dump(mode="json"),
            csp=build_csp_from_permissions(perms),
            steps=len(steps),
            elapsed_ms=elapsed_ms,
        )


def check_capability(permissions: MicroAppPermissions, capability: str) -> bool:
    return capability in set(permissions.capabilities)
