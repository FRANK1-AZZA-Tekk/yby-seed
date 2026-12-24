"""Política fail-closed do runtime Wasm: memória, rede anti-SSRF, storage e ambiente."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import socket
from pathlib import Path
from typing import Any, Callable

from src.yby_machine.permissions import (
    MAX_MEMORY_MB_CEILING,
    MicroAppPermissions,
    resolve_permissions,
)

WASM_MAX_BYTES_DEFAULT = 16 * 1024 * 1024
RSS_MARGIN_MB_DEFAULT = 64
MAX_PAYLOAD_BYTES = 1_048_576
PAGE_KIB = 64

_SAFE_ENV_KEYS = ("PATH", "LANG", "LC_ALL", "PYTHONNOUSERSITE", "PYTHONPATH")
_BLOCKED_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)
_HOST_SIDE_EFFECT = {
    "ui:notify": "yby_ui_notify",
    "data:read_local": "yby_data_read_local",
    "data:export_pix": "yby_data_export_pix",
}


class WasmPolicyError(ValueError):
    """Violação de política Wasm com mensagem em pt-BR."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def max_pages_from_memory_mb(max_memory_mb: int) -> int:
    """1 página Wasm = 64 KiB ⇒ ``max_pages = max(1, mb * 16)``."""

    mb = int(max_memory_mb)
    if mb < 1 or mb > MAX_MEMORY_MB_CEILING:
        raise WasmPolicyError(
            "memoria_teto",
            f"max_memory_mb={mb} fora do teto permitido (1..{MAX_MEMORY_MB_CEILING}).",
        )
    return max(1, mb * 16)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 64)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def verify_wasm_artifact(
    path: Path,
    expected_sha256: str,
    *,
    max_bytes: int = WASM_MAX_BYTES_DEFAULT,
) -> str:
    if not path.is_file():
        raise WasmPolicyError("wasm_ausente", f"arquivo .wasm não encontrado: {path}")
    size = path.stat().st_size
    if size <= 0 or size > max_bytes:
        raise WasmPolicyError(
            "wasm_tamanho",
            f"tamanho do .wasm ({size} bytes) fora do limite de {max_bytes} bytes.",
        )
    actual = sha256_file(path)
    expected = (expected_sha256 or "").strip().casefold()
    if len(expected) != 64 or not hmac.compare_digest(actual, expected):
        raise WasmPolicyError(
            "sha256_divergente",
            "SHA-256 do plugin.wasm diverge do snapshot; execução abortada.",
        )
    return actual


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return any(ip in net for net in _BLOCKED_NETS)


def resolve_host_ips(
    host: str,
    resolver: Callable[[str], list[str]] | None = None,
) -> list[str]:
    if resolver is not None:
        return list(resolver(host))
    infos = socket.getaddrinfo(host, None)
    found: list[str] = []
    for info in infos:
        addr = info[4][0]
        if addr not in found:
            found.append(addr)
    return found


def validate_allowed_hosts(
    permissions: MicroAppPermissions,
    *,
    resolver: Callable[[str], list[str]] | None = None,
) -> list[str]:
    hosts = list(permissions.network.allowed_hosts)
    if any(h == "*" or "*" in h for h in hosts):
        raise WasmPolicyError("host_curinga", "curinga em allowed_hosts é proibido.")
    if not hosts:
        return []
    cleaned: list[str] = []
    for host in hosts:
        try:
            ips = resolve_host_ips(host, resolver=resolver)
        except OSError as exc:
            raise WasmPolicyError(
                "host_resolucao",
                f"não foi possível resolver o host permitido: {host}",
            ) from exc
        if not ips:
            raise WasmPolicyError("host_resolucao", f"host sem endereço resolvido: {host}")
        for raw in ips:
            ip = ipaddress.ip_address(raw)
            if _is_blocked_ip(ip) and not permissions.network.allow_lan:
                raise WasmPolicyError(
                    "ssrf_bloqueado",
                    f"host {host} resolve para endereço bloqueado ({raw}) com allow_lan=false.",
                )
        cleaned.append(host)
    return cleaned


def assert_connect_host(
    permissions: MicroAppPermissions,
    host: str,
    *,
    resolver: Callable[[str], list[str]] | None = None,
) -> None:
    target = (host or "").strip().casefold()
    if not target:
        raise WasmPolicyError("rede_bloqueada", "host vazio; rede bloqueada.")
    allowed = set(validate_allowed_hosts(permissions, resolver=resolver))
    # Também valida o próprio alvo, mesmo que não esteja na lista, para anti-SSRF.
    try:
        ips = resolve_host_ips(target, resolver=resolver)
    except OSError as exc:
        raise WasmPolicyError("host_resolucao", f"falha ao resolver {target}") from exc
    for raw in ips:
        ip = ipaddress.ip_address(raw)
        if _is_blocked_ip(ip) and not permissions.network.allow_lan:
            raise WasmPolicyError(
                "ssrf_bloqueado",
                f"conexão para {target} ({raw}) bloqueada com allow_lan=false.",
            )
    if target not in allowed:
        raise WasmPolicyError("rede_bloqueada", f"host não permitido pelo manifesto: {target}")


def safe_join(root: Path, relative: str) -> Path:
    base = root.resolve()
    joined = base / relative
    if joined.is_symlink():
        real = joined.resolve()
        if not real.is_relative_to(base):
            raise WasmPolicyError("symlink_escape", "symlink aponta para fora do sandbox.")
    candidate = joined.resolve()
    if not candidate.is_relative_to(base):
        raise WasmPolicyError("path_escape", "caminho fora do sandbox rejeitado.")
    return candidate


def directory_size_kb(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for item in path.rglob("*"):
        if item.is_symlink():
            real = item.resolve()
            if not real.is_relative_to(path.resolve()):
                raise WasmPolicyError("symlink_escape", "symlink aponta para fora do sandbox.")
            continue
        if item.is_file():
            total += item.stat().st_size
    return (total + 1023) // 1024


def enforce_quota(path: Path, max_kb: int) -> None:
    used = directory_size_kb(path)
    if used > max_kb:
        raise WasmPolicyError(
            "quota_storage",
            f"quota de armazenamento excedida: {used} KB > {max_kb} KB.",
        )


def prepare_storage(
    permissions: MicroAppPermissions,
    *,
    app_id: str,
    state_dir: Path,
    vault_dir: Path | None = None,
    ephemeral_dir: Path | None = None,
) -> dict[str, Any]:
    scope = permissions.storage.scope
    if scope == "none":
        return {"scope": scope, "path": None, "readonly": True, "allowed_paths": {}}
    if scope == "app_ephemeral":
        if ephemeral_dir is None:
            raise WasmPolicyError("storage_efemero", "diretório efêmero ausente.")
        ephemeral_dir.mkdir(parents=True, exist_ok=True)
        return {
            "scope": scope,
            "path": str(ephemeral_dir),
            "readonly": False,
            "allowed_paths": {str(ephemeral_dir): "/data"},
        }
    if scope == "app_persistent":
        path = state_dir / "supervisor" / "apps" / app_id / "data"
        path.mkdir(parents=True, exist_ok=True)
        enforce_quota(path, permissions.storage.max_kb)
        return {
            "scope": scope,
            "path": str(path),
            "readonly": False,
            "allowed_paths": {str(path): "/data"},
        }
    # vault_read_only: o SDK Extism não garante read-only no SO; usamos snapshot só leitura.
    source = vault_dir
    if source is None:
        raw = os.environ.get("YBY_VAULT_PATH", "").strip()
        source = Path(raw) if raw else None
    if source is None or not source.exists():
        raise WasmPolicyError(
            "vault_ausente",
            "storage.scope=vault_read_only exige YBY_VAULT_PATH existente.",
        )
    if ephemeral_dir is None:
        raise WasmPolicyError("storage_snapshot", "snapshot somente-leitura exige diretório temporário.")
    snap = ephemeral_dir / "vault_ro"
    snap.mkdir(parents=True, exist_ok=True)
    _copy_readonly_snapshot(source, snap)
    return {
        "scope": scope,
        "path": str(snap),
        "readonly": True,
        "allowed_paths": {str(snap): "/vault"},
        "limitation": (
            "Extism/WASI não garante read-only no SO; o host entrega um snapshot "
            "temporário e bloqueia escrita."
        ),
    }


def _copy_readonly_snapshot(source: Path, dest: Path) -> None:
    root = source.resolve()
    for item in root.rglob("*"):
        rel = item.relative_to(root)
        target = safe_join(dest, str(rel))
        if item.is_symlink():
            real = item.resolve()
            if not real.is_relative_to(root):
                raise WasmPolicyError("symlink_escape", "symlink do vault aponta para fora.")
            continue
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif item.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(item.read_bytes())
            target.chmod(0o444)
    dest.chmod(0o555)


def host_functions_for(permissions: MicroAppPermissions) -> list[str]:
    if permissions.trust_boundary == "declarative_only":
        return []
    names: list[str] = []
    for cap in permissions.capabilities:
        if cap in {"*", "mcp:*"} or "*" in cap:
            raise WasmPolicyError("capability_curinga", "curinga em capabilities é proibido.")
        mapped = _HOST_SIDE_EFFECT.get(cap)
        if mapped:
            names.append(mapped)
    return names


def build_extism_manifest(
    *,
    wasm_path: Path,
    sha256: str,
    permissions: MicroAppPermissions,
    allowed_paths: dict[str, str],
    resolver: Callable[[str], list[str]] | None = None,
) -> dict[str, Any]:
    hosts = validate_allowed_hosts(permissions, resolver=resolver)
    pages = max_pages_from_memory_mb(permissions.execution.max_memory_mb)
    manifest: dict[str, Any] = {
        "wasm": [{"path": str(wasm_path), "hash": sha256}],
        "memory": {"max_pages": pages},
        "allowed_hosts": hosts,  # lista vazia = nenhuma rede (nunca omitir/null)
        "timeout_ms": int(permissions.execution.timeout_ms),
    }
    if allowed_paths:
        manifest["allowed_paths"] = dict(allowed_paths)
    return manifest


def sanitized_worker_env(base: dict[str, str] | None = None) -> dict[str, str]:
    source = base if base is not None else os.environ
    env: dict[str, str] = {}
    for key in _SAFE_ENV_KEYS:
        value = source.get(key)
        if value:
            env[key] = value
    env.setdefault("PATH", "/usr/bin:/bin")
    env.setdefault("LANG", "C.UTF-8")
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if source.get("YBY_WASM_ALLOW_TEST_BACKEND") == "1":
        env["YBY_WASM_ALLOW_TEST_BACKEND"] = "1"
    return env


def permissions_of(spec: Any) -> MicroAppPermissions:
    return resolve_permissions(spec)
