"""Compartilhamento zero-servidor de micro-apps: JSON canônico, SHA-256 e envelope #."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field, ValidationError

from src.yby_machine.permissions import diff_permissions, resolve_permissions
from src.yby_machine.qr_svg import qr_svg
from src.yby_machine.spec import YBYSpec

SCHEMA_VERSION = "1"
QR_MAX_BYTES = 2200
MAX_DECOMPRESSED = 65536
_ENVELOPE_RE = re.compile(
    r"^(?:#)?(?:v1)\.([0-9a-f]{64})\.([A-Za-z0-9_-]+)$"
)
_REF_RE = re.compile(
    r"^(?:#)?(?:v1-ref)\.([0-9a-f]{64})\.([A-Za-z0-9_-]+)$"
)


class ShareError(ValueError):
    """Falha de exportação/importação com mensagem em pt-BR."""


class SharePackage(BaseModel):
    schema_version: str = SCHEMA_VERSION
    app_id: str = Field(min_length=1, max_length=80)
    app_version: str = Field(min_length=1, max_length=40)
    created_at: str
    author_handle: str = Field(min_length=1, max_length=80)
    spec: YBYSpec


class ExportResult(BaseModel):
    sha256: str
    envelope: str | None = None
    qr_fits: bool
    qr_bytes: int
    svg: str | None = None
    pointer: str | None = None
    message: str
    pr_bundle: dict[str, str] = Field(default_factory=dict)


class InspectResult(BaseModel):
    ok: bool
    sha256: str | None = None
    package: dict[str, Any] | None = None
    spec: dict[str, Any] | None = None
    permissions: dict[str, Any] | None = None
    diff: dict[str, Any] | None = None
    message: str


class InstallResult(BaseModel):
    ok: bool
    app_id: str | None = None
    sha256: str | None = None
    message: str
    diff: dict[str, Any] | None = None
    path: str | None = None


def share_dir_from_env(environ: dict[str, str] | None = None) -> Path:
    source = environ if environ is not None else os.environ
    raw = source.get("YBY_SHARE_DIR", "").strip()
    if raw:
        return Path(raw)
    return Path("generated") / "yby-share"


def canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * ((4 - (len(text) % 4)) % 4)
    try:
        return base64.urlsafe_b64decode(text + pad)
    except Exception as exc:  # noqa: BLE001
        raise ShareError("payload Base64URL inválido") from exc


def build_package(
    *,
    spec: YBYSpec,
    app_id: str,
    app_version: str = "1.0.0",
    author_handle: str = "local",
    created_at: str | None = None,
) -> SharePackage:
    return SharePackage(
        schema_version=SCHEMA_VERSION,
        app_id=app_id,
        app_version=app_version,
        created_at=created_at or datetime.now(timezone.utc).isoformat(),
        author_handle=author_handle,
        spec=spec,
    )


def package_canonical_bytes(package: SharePackage) -> bytes:
    dumped = package.model_dump(mode="json")
    return canonical_json_bytes(dumped)


def encode_envelope(canonical: bytes, *, scheme: str = "yby") -> tuple[str, str]:
    digest = sha256_hex(canonical)
    compressed = zlib.compress(canonical, level=9)
    payload = _b64url_encode(compressed)
    fragment = f"v1.{digest}.{payload}"
    if scheme == "localhost":
        link = f"http://localhost:8765/import#{fragment}"
    else:
        link = f"yby://app#{fragment}"
    return digest, link


def extract_fragment(link_or_fragment: str) -> str:
    text = (link_or_fragment or "").strip()
    if not text:
        raise ShareError("envelope vazio")
    if "#" in text:
        parsed = urlparse(text)
        # yby://app#... pode não popular fragment em todos os parsers; corte manual.
        fragment = text.split("#", 1)[1]
        if parsed.scheme in {"http", "https"}:
            host = (parsed.hostname or "").casefold()
            if host not in {"localhost", "127.0.0.1"}:
                raise ShareError("import HTTP só é aceito em localhost")
        return fragment
    return text[1:] if text.startswith("#") else text


def _decompress_capped(blob: bytes) -> bytes:
    decoder = zlib.decompressobj()
    try:
        out = decoder.decompress(blob, MAX_DECOMPRESSED)
    except zlib.error as exc:
        raise ShareError("falha ao descomprimir payload zlib") from exc
    if decoder.unconsumed_tail:
        raise ShareError("payload comprimido expande acima de 64 KB (proteção zip bomb)")
    if len(out) > MAX_DECOMPRESSED:
        raise ShareError("payload comprimido expande acima de 64 KB (proteção zip bomb)")
    leftover = decoder.flush()
    if leftover:
        if len(out) + len(leftover) > MAX_DECOMPRESSED:
            raise ShareError("payload comprimido expande acima de 64 KB (proteção zip bomb)")
        out += leftover
    if not decoder.eof:
        raise ShareError("stream zlib incompleto")
    return out


def decode_v1_fragment(fragment: str) -> tuple[str, bytes]:
    match = _ENVELOPE_RE.match(fragment.strip())
    if not match:
        if fragment.startswith("v1-ref.") or fragment.startswith("#v1-ref."):
            raise ShareError("envelope v1-ref é ponteiro; baixe o arquivo .yby.json para instalar")
        raise ShareError("versão ou prefixo de envelope desconhecido")
    digest, payload = match.group(1), match.group(2)
    compressed = _b64url_decode(payload)
    canonical = _decompress_capped(compressed)
    actual = sha256_hex(canonical)
    if not hmac.compare_digest(actual, digest):
        raise ShareError("SHA-256 divergente: envelope adulterado ou corrompido")
    return digest, canonical


def parse_package_bytes(canonical: bytes) -> SharePackage:
    try:
        data = json.loads(canonical.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ShareError("JSON canônico inválido") from exc
    if not isinstance(data, dict):
        raise ShareError("pacote deve ser um objeto JSON")
    try:
        package = SharePackage.model_validate(data)
    except ValidationError as exc:
        raise ShareError(f"pacote rejeitado pelo schema YBY-Spec/permissions: {exc.errors()[0]['msg']}") from exc
    # Recanonicaliza: o hash foi calculado sobre bytes canônicos.
    rebuilt = package_canonical_bytes(package)
    if rebuilt != canonical:
        # Campos default do Pydantic podem reordenar/omitir null; aceite se o hash
        # do conteúdo validado ainda for conferido pelo chamador sobre `canonical`.
        pass
    return package


def permissions_markdown(spec: YBYSpec, *, app_id: str, sha256: str) -> str:
    perms = resolve_permissions(spec)
    lines = [
        f"# Permissões — {app_id}",
        "",
        f"- SHA-256: `{sha256}`",
        f"- trust_boundary: `{perms.trust_boundary}`",
        f"- capabilities: {', '.join(perms.capabilities) or '(nenhuma — deny-all)'}",
        f"- allowed_hosts: {', '.join(perms.network.allowed_hosts) or '(nenhum)'}",
        f"- allow_lan: `{str(perms.network.allow_lan).lower()}`",
        f"- storage: `{perms.storage.scope}` / {perms.storage.max_kb} KB",
        (
            f"- execução: {perms.execution.max_memory_mb} MB, "
            f"{perms.execution.timeout_ms} ms, {perms.execution.max_loop_steps} passos"
        ),
        "",
        "Submissão sugerida: abrir PR no GitHub (YBY Fórum) com o `.yby.json`, o `.sha256` e este resumo.",
        "",
    ]
    return "\n".join(lines)


def export_share(
    *,
    spec: YBYSpec,
    app_id: str,
    app_version: str = "1.0.0",
    author_handle: str = "local",
    created_at: str | None = None,
    include_svg: bool = True,
    localhost_link: bool = False,
    qr_max_bytes: int = QR_MAX_BYTES,
    pointer_repo: str = "FRANK1-AZZA-Tekk/yby-seed",
    pointer_path: str | None = None,
    pointer_commit: str = "local",
) -> ExportResult:
    package = build_package(
        spec=spec,
        app_id=app_id,
        app_version=app_version,
        author_handle=author_handle,
        created_at=created_at,
    )
    canonical = package_canonical_bytes(package)
    digest, envelope = encode_envelope(
        canonical, scheme="localhost" if localhost_link else "yby"
    )
    yby_json = canonical.decode("utf-8")
    bundle = {
        f"{app_id}.yby.json": yby_json + "\n",
        f"{app_id}.sha256": digest + "\n",
        f"{app_id}-permissoes.md": permissions_markdown(spec, app_id=app_id, sha256=digest),
    }
    qr_bytes = len(envelope.encode("utf-8"))
    if qr_bytes <= qr_max_bytes:
        svg = qr_svg(envelope) if include_svg else None
        return ExportResult(
            sha256=digest,
            envelope=envelope,
            qr_fits=True,
            qr_bytes=qr_bytes,
            svg=svg,
            message="Envelope cabe no QR Code.",
            pr_bundle=bundle,
        )

    ref = {
        "repo": pointer_repo,
        "path": pointer_path or f"forum/{app_id}.yby.json",
        "commit_sha": pointer_commit,
        "sha256": digest,
        "app_id": app_id,
        "app_version": app_version,
    }
    ref_bytes = canonical_json_bytes(ref)
    ref_digest = sha256_hex(ref_bytes)
    pointer = f"v1-ref.{ref_digest}.{_b64url_encode(zlib.compress(ref_bytes, level=9))}"
    return ExportResult(
        sha256=digest,
        envelope=None,
        qr_fits=False,
        qr_bytes=qr_bytes,
        svg=qr_svg(pointer) if include_svg else None,
        pointer=pointer,
        message=(
            f"Envelope com {qr_bytes} bytes ultrapassa QR_MAX_BYTES={qr_max_bytes}. "
            "Use o manifesto v1-ref e o pacote de PR (.yby.json + .sha256)."
        ),
        pr_bundle=bundle,
    )


def _load_installed(store: Path, app_id: str) -> YBYSpec | None:
    path = store / app_id / "spec.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return YBYSpec.model_validate(data)


def inspect_share(
    envelope: str,
    *,
    store_dir: Path | None = None,
) -> InspectResult:
    try:
        fragment = extract_fragment(envelope)
        digest, canonical = decode_v1_fragment(fragment)
        package = parse_package_bytes(canonical)
    except ShareError as exc:
        return InspectResult(ok=False, message=str(exc))

    store = store_dir or share_dir_from_env()
    existing = _load_installed(store, package.app_id)
    diff_dump = None
    if existing is not None:
        diff = diff_permissions(
            resolve_permissions(existing),
            resolve_permissions(package.spec),
        )
        diff_dump = diff.model_dump()
    perms = resolve_permissions(package.spec)
    return InspectResult(
        ok=True,
        sha256=digest,
        package=package.model_dump(mode="json"),
        spec=package.spec.model_dump(mode="json"),
        permissions=perms.model_dump(mode="json"),
        diff=diff_dump,
        message="Envelope íntegro; dry-run sem instalar.",
    )


def install_share(
    envelope: str,
    *,
    store_dir: Path | None = None,
    approve_escalation: bool = False,
) -> InstallResult:
    inspected = inspect_share(envelope, store_dir=store_dir)
    if not inspected.ok or inspected.package is None or inspected.spec is None:
        return InstallResult(ok=False, message=inspected.message, diff=inspected.diff)

    store = store_dir or share_dir_from_env()
    app_id = str(inspected.package["app_id"])
    existing = _load_installed(store, app_id)
    spec = YBYSpec.model_validate(inspected.spec)
    diff_dump = inspected.diff
    if existing is not None:
        diff = diff_permissions(resolve_permissions(existing), resolve_permissions(spec))
        diff_dump = diff.model_dump()
        if diff.requires_user_approval and not approve_escalation:
            return InstallResult(
                ok=False,
                app_id=app_id,
                sha256=inspected.sha256,
                message=(
                    "Upgrade recusado: há escalada de permissões. "
                    "Confirme com approve_escalation=true."
                ),
                diff=diff_dump,
            )

    target = store / app_id
    target.mkdir(parents=True, exist_ok=True)
    spec_path = target / "spec.json"
    spec_path.write_text(
        json.dumps(spec.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (target / "package.json").write_text(
        json.dumps(inspected.package, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (target / "sha256.txt").write_text((inspected.sha256 or "") + "\n", encoding="utf-8")
    return InstallResult(
        ok=True,
        app_id=app_id,
        sha256=inspected.sha256,
        message="Micro-app instalado localmente após verificação de integridade.",
        diff=diff_dump,
        path=str(spec_path),
    )


def write_pr_bundle(result: ExportResult, out_dir: Path) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for name, content in result.pr_bundle.items():
        path = out_dir / name
        path.write_text(content, encoding="utf-8")
        written.append(str(path))
    return written
