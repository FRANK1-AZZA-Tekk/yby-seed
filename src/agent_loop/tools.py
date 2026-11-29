"""Registro de tools allowlisted para o loop P0.

Toda chamada passa pela política versionada (`src/safety/agent_policy`):
autonomous roda, manual exige `approve`, human_only nunca roda.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from src.agent_loop.schemas import (
    EchoArgs,
    VaultNoteWriteArgs,
    VaultSearchArgs,
    format_validation_error,
)
from src.memory.auto_note import classify_sensitivity
from src.memory.semantic import EmbeddingProvider
from src.memory.vault import Vault, VaultError
from src.safety.agent_policy import AgentPolicy, load_agent_policy
from src.safety.policy import Decision

T = TypeVar("T", bound=BaseModel)


class ApprovalDeniedError(PermissionError):
    """Aprovação humana negada ou canal de confirmação indisponível."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[BaseModel], dict[str, Any]]


@dataclass(frozen=True)
class ApprovalRequest:
    """O que o humano aprova: tool, argumentos já validados e a decisão da política."""

    tool: str
    arguments: dict[str, Any]
    decision: Decision
    plan_reason: str | None = None
    sensitive_reason: str | None = None


def _collect_text_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        parts: list[str] = []
        for v in value.values():
            parts.extend(_collect_text_values(v))
        return parts
    if isinstance(value, list):
        parts = []
        for item in value:
            parts.extend(_collect_text_values(item))
        return parts
    return []


def _detect_sensitive_arguments(arguments: dict[str, Any]) -> str | None:
    joined = "\n".join(_collect_text_values(arguments)).strip()
    if not joined:
        return None
    decision = classify_sensitivity(joined)
    if decision.action != "run":
        return decision.reason
    return None


Approver = Callable[[ApprovalRequest], bool]


@dataclass(frozen=True, eq=False)
class AuthorizedCall:
    """Autorização de uso único emitida por `ToolRegistry.authorize`."""

    tool: str
    decision: Decision
    _spec: ToolSpec = field(repr=False)
    _parsed: BaseModel = field(repr=False)


class ToolRegistry:
    def __init__(
        self,
        *,
        policy: AgentPolicy | None = None,
        approve: Approver | None = None,
    ) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._policy = policy if policy is not None else load_agent_policy()
        self._approve = approve
        self._issued: set[AuthorizedCall] = set()
        self._lock = threading.Lock()

    @property
    def policy(self) -> AgentPolicy:
        return self._policy

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def names(self) -> list[str]:
        return sorted(self._tools)

    def is_write_action(self, name: str) -> bool:
        """Indica se a tool registrada tem risco com efeito (`risk != 'read'`) na política."""

        if name not in self._tools:
            return False
        rule = self._policy.actions.get(name)
        return rule is not None and rule.risk != "read"

    def describe_for_prompt(self) -> str:
        lines = []
        for name in self.names():
            spec = self._tools[name]
            lines.append(f"- {name}: {spec.description}")
        return "\n".join(lines)

    def authorize(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        plan_reason: str | None = None,
    ) -> AuthorizedCall:
        """Valida e decide sem executar. Recusa levanta `PermissionError`."""

        if name not in self._tools:
            raise KeyError(f"tool não allowlisted: {name}")
        spec = self._tools[name]
        decision = self._policy.decide(name)
        if decision.action == "refuse":
            raise PermissionError(f"tool {name!r} recusada: {decision.reason}")
        try:
            parsed = spec.args_model.model_validate(arguments)
        except ValidationError as exc:
            raise ValueError(format_validation_error(exc)) from exc
        if decision.action == "ask":
            if self._approve is None:
                raise ApprovalDeniedError(
                    f"tool {name!r} exige aprovação humana e não há canal de confirmação"
                )
            dumped = parsed.model_dump()
            request = ApprovalRequest(
                name,
                dumped,
                decision,
                plan_reason=plan_reason,
                sensitive_reason=_detect_sensitive_arguments(dumped),
            )
            if self._approve(request) is not True:
                raise ApprovalDeniedError(f"tool {name!r} não aprovada")
        call = AuthorizedCall(tool=name, decision=decision, _spec=spec, _parsed=parsed)
        with self._lock:
            self._issued.add(call)
        return call

    def execute(self, call: AuthorizedCall) -> dict[str, Any]:
        """Executa uma autorização deste registry, no máximo uma vez."""

        with self._lock:
            if call not in self._issued:
                raise PermissionError("autorização inválida ou já usada")
            self._issued.discard(call)
        return call._spec.handler(call._parsed)

    def run(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return self.execute(self.authorize(name, arguments))


def _echo_handler(args: EchoArgs) -> dict[str, Any]:
    return {"ok": True, "message": args.message}


def _vault_search_handler_factory(vault: Vault) -> Callable[[BaseModel], dict[str, Any]]:
    def handler(args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, VaultSearchArgs)
        hits = vault.search(args.query, k=args.k)
        return {
            "ok": True,
            "hits": [{"name": h.name, "score": round(h.score, 4)} for h in hits],
        }

    return handler


def _vault_search_semantic_handler_factory(
    vault: Vault,
    *,
    embedder: EmbeddingProvider | None = None,
) -> Callable[[BaseModel], dict[str, Any]]:
    def handler(args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, VaultSearchArgs)
        result = vault.search_semantic(args.query, k=args.k, embedder=embedder)
        payload: dict[str, Any] = {
            "ok": True,
            "mode": result.mode,
            "hits": [{"name": h.name, "score": round(h.score, 4)} for h in result.hits],
        }
        if result.fallback_reason:
            payload["fallback_reason"] = result.fallback_reason
        return payload

    return handler


def _vault_note_write_handler_factory(vault: Vault) -> Callable[[BaseModel], dict[str, Any]]:
    def handler(args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, VaultNoteWriteArgs)
        path = vault.write_note(args.title, args.body)
        rel = path.relative_to(vault.root).as_posix()
        return {"ok": True, "name": rel, "title": args.title}

    return handler


def default_tool_registry(
    *,
    vault: Vault | None = None,
    include_vault: bool = True,
    policy: AgentPolicy | None = None,
    approve: Approver | None = None,
    embedder: EmbeddingProvider | None = None,
) -> ToolRegistry:
    registry = ToolRegistry(policy=policy, approve=approve)
    registry.register(
        ToolSpec(
            name="echo_json",
            description="Devolve JSON validado com a mensagem (teste e demos).",
            args_model=EchoArgs,
            handler=_echo_handler,
        )
    )
    if include_vault and vault is not None:
        registry.register(
            ToolSpec(
                name="vault_search",
                description="Busca notas no vault (somente leitura).",
                args_model=VaultSearchArgs,
                handler=_vault_search_handler_factory(vault),
            )
        )
        registry.register(
            ToolSpec(
                name="vault_search_semantic",
                description=(
                    "Busca semântica no vault via embeddings locais "
                    "(somente leitura; fallback automático para palavra-chave)."
                ),
                args_model=VaultSearchArgs,
                handler=_vault_search_semantic_handler_factory(vault, embedder=embedder),
            )
        )
        registry.register(
            ToolSpec(
                name="vault_note_write",
                description=(
                    "Cria ou atualiza nota Markdown no vault "
                    "(requer confirmação humana; argumentos: title, body)."
                ),
                args_model=VaultNoteWriteArgs,
                handler=_vault_note_write_handler_factory(vault),
            )
        )
    return registry


def vault_registry_or_skip(
    *,
    policy: AgentPolicy | None = None,
    approve: Approver | None = None,
    embedder: EmbeddingProvider | None = None,
) -> ToolRegistry:
    """CLI: vault se configurado; senão só echo_json."""

    from src.memory.vault import vault_from_env

    try:
        vault = vault_from_env()
    except VaultError:
        return default_tool_registry(
            vault=None, include_vault=False, policy=policy, approve=approve
        )
    return default_tool_registry(
        vault=vault,
        include_vault=True,
        policy=policy,
        approve=approve,
        embedder=embedder,
    )