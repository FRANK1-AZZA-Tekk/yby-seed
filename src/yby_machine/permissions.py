"""Contrato de permissões de micro-app (Extism/A2UI) e derivação de CSP."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

STORAGE_SCOPES = ("none", "app_ephemeral", "app_persistent", "vault_read_only")
TRUST_BOUNDARIES = ("declarative_only", "mediated_tools")
MAX_STORAGE_KB_CEILING = 4096
MAX_MEMORY_MB_CEILING = 128
MAX_TIMEOUT_MS_CEILING = 120_000
MAX_LOOP_STEPS_CEILING = 64

_HOST_RE = re.compile(
    r"^(?=.{1,253}$)(?!-)[a-zA-Z0-9-]{1,63}(?<!-)(\.(?!-)[a-zA-Z0-9-]{1,63}(?<!-))*$"
)
_SCHEME_RE = re.compile(r"^https?://[a-zA-Z0-9._~:/?#\[\]@!$&'()*+,;=%-]+$")
_CAP_RE = re.compile(
    r"^(ui|data):[a-z][a-z0-9_]*$|^mcp:[a-zA-Z0-9._-]+:[a-zA-Z0-9._-]+$"
)
_SCOPE_RANK = {
    "none": 0,
    "vault_read_only": 1,
    "app_ephemeral": 2,
    "app_persistent": 3,
}


class NetworkPermissions(BaseModel):
    """Rede: deny-all por padrão."""

    allowed_hosts: list[str] = Field(default_factory=list)
    allow_lan: bool = False
    allowed_external_schemes: list[str] = Field(default_factory=list)

    @field_validator("allowed_hosts")
    @classmethod
    def _hosts(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in value:
            host = (raw or "").strip().casefold()
            if not host:
                raise ValueError("allowed_hosts não aceita item vazio")
            if "*" in host or host == "*":
                raise ValueError("curinga irrestrito em allowed_hosts é proibido")
            if not _HOST_RE.match(host):
                raise ValueError(f"host inválido: {raw}")
            if host not in seen:
                seen.add(host)
                cleaned.append(host)
        return cleaned

    @field_validator("allowed_external_schemes")
    @classmethod
    def _schemes(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in value:
            item = (raw or "").strip()
            if not item:
                raise ValueError("allowed_external_schemes não aceita item vazio")
            if "*" in item:
                raise ValueError("curinga irrestrito em allowed_external_schemes é proibido")
            if not _SCHEME_RE.match(item):
                raise ValueError(f"esquema externo inválido: {raw}")
            key = item.casefold()
            if key not in seen:
                seen.add(key)
                cleaned.append(item)
        return cleaned


class StoragePermissions(BaseModel):
    """Escopo de armazenamento local do micro-app."""

    scope: Literal["none", "app_ephemeral", "app_persistent", "vault_read_only"] = (
        "app_ephemeral"
    )
    max_kb: int = Field(default=512, ge=0, le=MAX_STORAGE_KB_CEILING)


class ExecutionPermissions(BaseModel):
    """Limites de execução (circuit breaker)."""

    max_memory_mb: int = Field(default=16, ge=1, le=MAX_MEMORY_MB_CEILING)
    timeout_ms: int = Field(default=10_000, ge=1, le=MAX_TIMEOUT_MS_CEILING)
    max_loop_steps: int = Field(default=8, ge=1, le=MAX_LOOP_STEPS_CEILING)
    allow_wasm: bool = False


class MicroAppPermissions(BaseModel):
    """Manifesto restritivo de um micro-app YBY."""

    version: Literal["1.0"] = "1.0"
    network: NetworkPermissions = Field(default_factory=NetworkPermissions)
    storage: StoragePermissions = Field(default_factory=StoragePermissions)
    execution: ExecutionPermissions = Field(default_factory=ExecutionPermissions)
    capabilities: list[str] = Field(default_factory=list)
    trust_boundary: Literal["declarative_only", "mediated_tools"] = "declarative_only"

    @field_validator("capabilities")
    @classmethod
    def _capabilities(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in value:
            cap = (raw or "").strip()
            if not cap:
                raise ValueError("capability vazia")
            if cap == "*" or cap == "mcp:*" or "*" in cap:
                raise ValueError("curinga irrestrito em capabilities é proibido")
            if not _CAP_RE.match(cap):
                raise ValueError(f"capability inválida: {raw}")
            if cap not in seen:
                seen.add(cap)
                cleaned.append(cap)
        return cleaned

    @model_validator(mode="after")
    def _mediated_requires_caps(self) -> MicroAppPermissions:
        if self.trust_boundary == "mediated_tools" and not self.capabilities:
            raise ValueError("mediated_tools exige ao menos uma capability explícita")
        return self


class PermissionDiff(BaseModel):
    """Resultado estruturado de `diff_permissions`."""

    level: Literal["none", "safe", "warning", "escalation"]
    changes: list[str]
    requires_user_approval: bool


def deny_all_permissions() -> MicroAppPermissions:
    """Perfil seguro para specs antigas sem bloco `permissions`."""

    return MicroAppPermissions(
        network=NetworkPermissions(),
        storage=StoragePermissions(scope="none", max_kb=0),
        execution=ExecutionPermissions(),
        capabilities=[],
        trust_boundary="declarative_only",
    )


def resolve_permissions(spec: Any) -> MicroAppPermissions:
    """Extrai permissões da spec; ausência do bloco implica deny-all."""

    raw = getattr(spec, "permissions", None)
    if raw is None:
        return deny_all_permissions()
    if isinstance(raw, MicroAppPermissions):
        return raw
    return MicroAppPermissions.model_validate(raw)


def build_csp_from_permissions(permissions: MicroAppPermissions | dict[str, Any] | None) -> str:
    """Deriva CSP coerente com o manifesto. Nunca inclui unsafe-eval."""

    perms = (
        deny_all_permissions()
        if permissions is None
        else (
            permissions
            if isinstance(permissions, MicroAppPermissions)
            else MicroAppPermissions.model_validate(permissions)
        )
    )
    hosts = list(perms.network.allowed_hosts)
    if hosts:
        connect = " ".join(f"https://{host}" for host in hosts)
        if perms.network.allow_lan:
            connect = f"{connect} http://127.0.0.1:* http://localhost:*"
        connect_src = connect
    else:
        connect_src = "'none'"
        if perms.network.allow_lan:
            connect_src = "http://127.0.0.1:* http://localhost:*"

    parts = [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data:",
        "font-src 'self'",
        f"connect-src {connect_src}",
        "manifest-src 'self'",
        "worker-src 'self'",
        "base-uri 'self'",
        "form-action 'self'",
        "object-src 'none'",
        "frame-src 'none'",
        "frame-ancestors 'none'",
        "child-src 'none'",
    ]
    csp = "; ".join(parts)
    if "unsafe-eval" in csp or "unsafe-inline" in csp:
        raise RuntimeError("CSP gerada não pode conter unsafe-eval/unsafe-inline")
    return csp


def _as_perms(value: MicroAppPermissions | dict[str, Any] | None) -> MicroAppPermissions:
    if value is None:
        return deny_all_permissions()
    if isinstance(value, MicroAppPermissions):
        return value
    return MicroAppPermissions.model_validate(value)


def diff_permissions(
    old_permissions: MicroAppPermissions | dict[str, Any] | None,
    new_permissions: MicroAppPermissions | dict[str, Any] | None,
) -> PermissionDiff:
    """Compara manifestos e classifica escalada de permissões."""

    old = _as_perms(old_permissions)
    new = _as_perms(new_permissions)
    changes: list[str] = []
    escalation = False
    warning = False
    safe = False

    old_hosts = set(old.network.allowed_hosts)
    new_hosts = set(new.network.allowed_hosts)
    added_hosts = sorted(new_hosts - old_hosts)
    removed_hosts = sorted(old_hosts - new_hosts)
    if added_hosts:
        escalation = True
        changes.append("Novos hosts de rede: " + ", ".join(added_hosts))
    if removed_hosts:
        safe = True
        changes.append("Hosts removidos: " + ", ".join(removed_hosts))

    if (not old.network.allow_lan) and new.network.allow_lan:
        escalation = True
        changes.append("Rede local (LAN) passou de bloqueada para permitida")
    elif old.network.allow_lan and not new.network.allow_lan:
        safe = True
        changes.append("Rede local (LAN) voltou a ficar bloqueada")

    old_schemes = set(old.network.allowed_external_schemes)
    new_schemes = set(new.network.allowed_external_schemes)
    added_schemes = sorted(new_schemes - old_schemes)
    removed_schemes = sorted(old_schemes - new_schemes)
    if added_schemes:
        warning = True
        changes.append("Novos esquemas externos: " + ", ".join(added_schemes))
    if removed_schemes:
        safe = True
        changes.append("Esquemas externos removidos: " + ", ".join(removed_schemes))

    old_rank = _SCOPE_RANK[old.storage.scope]
    new_rank = _SCOPE_RANK[new.storage.scope]
    if new.storage.scope != old.storage.scope:
        changes.append(
            f"Escopo de armazenamento: {old.storage.scope} → {new.storage.scope}"
        )
        if new_rank > old_rank and new.storage.scope in {
            "app_ephemeral",
            "app_persistent",
        }:
            escalation = True
        elif new_rank > old_rank:
            warning = True
        else:
            safe = True

    if new.storage.max_kb > old.storage.max_kb:
        escalation = True
        changes.append(f"Teto de armazenamento aumentou: {old.storage.max_kb} → {new.storage.max_kb} KB")
    elif new.storage.max_kb < old.storage.max_kb:
        safe = True
        changes.append(f"Teto de armazenamento reduziu: {old.storage.max_kb} → {new.storage.max_kb} KB")

    exec_fields = (
        ("max_memory_mb", "Memória máxima (MB)"),
        ("timeout_ms", "Timeout (ms)"),
        ("max_loop_steps", "Passos máximos de loop"),
    )
    for attr, label in exec_fields:
        old_v = getattr(old.execution, attr)
        new_v = getattr(new.execution, attr)
        if new_v > old_v:
            escalation = True
            changes.append(f"{label} aumentou: {old_v} → {new_v}")
        elif new_v < old_v:
            safe = True
            changes.append(f"{label} reduziu: {old_v} → {new_v}")

    if (not old.execution.allow_wasm) and new.execution.allow_wasm:
        escalation = True
        changes.append("Runtime Wasm foi ativado")
    elif old.execution.allow_wasm and not new.execution.allow_wasm:
        safe = True
        changes.append("Runtime Wasm foi desativado")

    old_caps = set(old.capabilities)
    new_caps = set(new.capabilities)
    added_caps = sorted(new_caps - old_caps)
    removed_caps = sorted(old_caps - new_caps)
    for cap in added_caps:
        changes.append(f"Nova capability: {cap}")
        if cap.startswith("mcp:"):
            escalation = True
        else:
            warning = True
    if removed_caps:
        safe = True
        changes.append("Capabilities removidas: " + ", ".join(removed_caps))

    if old.trust_boundary == "declarative_only" and new.trust_boundary == "mediated_tools":
        escalation = True
        changes.append("Fronteira de confiança passou de declarative_only para mediated_tools")
    elif old.trust_boundary == "mediated_tools" and new.trust_boundary == "declarative_only":
        safe = True
        changes.append("Fronteira de confiança voltou para declarative_only")

    if not changes:
        return PermissionDiff(level="none", changes=[], requires_user_approval=False)
    if escalation:
        return PermissionDiff(level="escalation", changes=changes, requires_user_approval=True)
    if warning:
        return PermissionDiff(level="warning", changes=changes, requires_user_approval=False)
    if safe:
        return PermissionDiff(level="safe", changes=changes, requires_user_approval=False)
    return PermissionDiff(level="none", changes=changes, requires_user_approval=False)


def host_allowed(permissions: MicroAppPermissions, host: str) -> bool:
    """Checa se um host está no manifesto (LAN só com allow_lan)."""

    target = (host or "").strip().casefold()
    if not target:
        return False
    lan_hosts = {"localhost", "127.0.0.1", "::1"}
    if target in lan_hosts or target.startswith("192.168.") or target.startswith("10."):
        return bool(permissions.network.allow_lan)
    return target in set(permissions.network.allowed_hosts)
