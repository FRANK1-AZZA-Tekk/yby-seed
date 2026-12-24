"""Permissões YBY-Spec, share QR/SHA-256 e cristalização de skills. Offline."""

from __future__ import annotations

import base64
import hashlib
import json
import zlib
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from src.skills.crystallize import (
    crystallize_run,
    plan_skill,
    record_skill_outcome,
    sanitize_text,
)
from src.yby_machine.compiler import compile_pwa
from src.yby_machine.fallback import fallback_spec_from_prompt
from src.yby_machine.http import create_app
from src.yby_machine.permissions import (
    MicroAppPermissions,
    build_csp_from_permissions,
    deny_all_permissions,
    diff_permissions,
    resolve_permissions,
)
from src.yby_machine.runtime import RuntimeOk, RuntimeViolation, SpecSupervisor
from src.yby_machine.share import (
    QR_MAX_BYTES,
    decode_v1_fragment,
    encode_envelope,
    export_share,
    extract_fragment,
    inspect_share,
    install_share,
    package_canonical_bytes,
    build_package,
)
from src.yby_machine.spec import YBYSpec

_ENCOMENDA = "App de encomendas com Pix estático e botão WhatsApp wa.me"


def _spec() -> YBYSpec:
    return fallback_spec_from_prompt(_ENCOMENDA)


def test_spec_without_permissions_is_deny_all() -> None:
    spec = _spec()
    assert spec.permissions is None
    perms = resolve_permissions(spec)
    denied = deny_all_permissions()
    assert perms.network.allowed_hosts == []
    assert perms.network.allow_lan is False
    assert perms.storage.scope == "none"
    assert perms.capabilities == []
    assert perms.trust_boundary == "declarative_only"
    assert perms.model_dump() == denied.model_dump()
    html = compile_pwa(spec)["index.html"]
    assert "connect-src 'none'" in html
    assert "unsafe-eval" not in html


def test_build_csp_empty_hosts_and_never_unsafe_eval() -> None:
    csp = build_csp_from_permissions(deny_all_permissions())
    assert "connect-src 'none'" in csp
    assert "unsafe-eval" not in csp
    assert "unsafe-inline" not in csp
    with_host = MicroAppPermissions(
        network={"allowed_hosts": ["api.exemplo.local"], "allow_lan": False}
    )
    csp_host = build_csp_from_permissions(with_host)
    assert "https://api.exemplo.local" in csp_host
    assert "unsafe-eval" not in csp_host


def test_reject_wildcard_capabilities() -> None:
    with pytest.raises(ValidationError):
        MicroAppPermissions(capabilities=["*"])
    with pytest.raises(ValidationError):
        MicroAppPermissions(capabilities=["mcp:*"])
    with pytest.raises(ValidationError):
        YBYSpec.model_validate(
            {**_spec().model_dump(mode="json"), "permissions": {"capabilities": ["mcp:*"]}}
        )


def test_diff_permissions_levels() -> None:
    base = deny_all_permissions()
    none = diff_permissions(base, base)
    assert none.level == "none"
    assert none.requires_user_approval is False

    safer = MicroAppPermissions(
        storage={"scope": "none", "max_kb": 0},
        execution={"timeout_ms": 1000, "max_memory_mb": 8, "max_loop_steps": 4},
    )
    safe = diff_permissions(
        MicroAppPermissions(storage={"scope": "none", "max_kb": 0}),
        safer,
    )
    assert safe.level == "safe"
    assert safe.requires_user_approval is False

    warned = diff_permissions(
        base,
        MicroAppPermissions(
            storage={"scope": "none", "max_kb": 0},
            capabilities=["ui:render"],
        ),
    )
    assert warned.level == "warning"
    assert warned.requires_user_approval is False

    escalated = diff_permissions(
        base,
        MicroAppPermissions(
            network={"allowed_hosts": ["pix.exemplo.local"], "allow_lan": True},
            storage={"scope": "app_persistent", "max_kb": 1024},
            execution={"timeout_ms": 20000, "allow_wasm": True, "max_memory_mb": 32},
            capabilities=["mcp:files:read"],
            trust_boundary="mediated_tools",
        ),
    )
    assert escalated.level == "escalation"
    assert escalated.requires_user_approval is True
    assert escalated.changes


def test_circuit_breaker_timeout_and_permission_rollback() -> None:
    original = _spec()
    supervisor = SpecSupervisor(original)
    timed = original.model_copy(
        update={
            "title": "Outro",
            "permissions": MicroAppPermissions(execution={"timeout_ms": 10}),
        }
    )
    fail_timeout = supervisor.apply_update(timed, elapsed_ms=50, loop_steps=1)
    assert isinstance(fail_timeout, RuntimeViolation)
    assert fail_timeout.code == "timeout"
    assert fail_timeout.restored is True
    assert fail_timeout.spec is not None
    assert fail_timeout.spec["title"] == original.title
    assert "timeout" in fail_timeout.message.casefold() or "Circuit breaker" in fail_timeout.message

    blocked = original.model_copy(
        update={"permissions": MicroAppPermissions(network={"allowed_hosts": []})}
    )
    fail_host = supervisor.apply_update(blocked, requested_host="evil.example")
    assert isinstance(fail_host, RuntimeViolation)
    assert fail_host.code == "permissao_rede"
    assert supervisor.last_valid is not None
    assert supervisor.last_valid.title == original.title

    ok = supervisor.apply_update(original, elapsed_ms=1, loop_steps=1)
    assert isinstance(ok, RuntimeOk)

    steps_fail = supervisor.run_steps(original, [lambda: None] * 20)
    assert isinstance(steps_fail, RuntimeViolation)
    assert steps_fail.code == "max_loop_steps"
    assert supervisor.last_valid is not None


def test_share_roundtrip_export_inspect_install(tmp_path: Path) -> None:
    spec = _spec()
    exported = export_share(
        spec=spec,
        app_id="encomendas",
        author_handle="loja",
        created_at="2026-12-24T00:00:00+00:00",
    )
    assert exported.qr_fits is True
    assert exported.envelope is not None
    assert exported.envelope.startswith("yby://app#v1.")
    assert exported.svg is not None
    assert "#00FF66" in exported.svg
    assert "#0D0D0D" in exported.svg
    assert "#F5F5F2" in exported.svg
    assert exported.sha256 == hashlib.sha256(
        package_canonical_bytes(
            build_package(
                spec=spec,
                app_id="encomendas",
                author_handle="loja",
                created_at="2026-12-24T00:00:00+00:00",
            )
        )
    ).hexdigest()

    inspected = inspect_share(exported.envelope, store_dir=tmp_path)
    assert inspected.ok is True
    assert inspected.sha256 == exported.sha256
    assert inspected.spec is not None
    assert inspected.spec["name"] == spec.name

    installed = install_share(exported.envelope, store_dir=tmp_path)
    assert installed.ok is True
    saved = YBYSpec.model_validate(
        json.loads((tmp_path / "encomendas" / "spec.json").read_text(encoding="utf-8"))
    )
    assert saved.name == spec.name
    assert saved.title == spec.title


def test_share_rejects_tampered_payload_or_hash(tmp_path: Path) -> None:
    exported = export_share(spec=_spec(), app_id="encomendas", include_svg=False)
    assert exported.envelope is not None
    fragment = extract_fragment(exported.envelope)
    version, digest, payload = fragment.split(".", 2)

    raw = bytearray(base64.urlsafe_b64decode(payload + "=" * ((4 - len(payload) % 4) % 4)))
    raw[0] ^= 0x01
    tampered_payload = base64.urlsafe_b64encode(bytes(raw)).decode("ascii").rstrip("=")
    bad_payload = f"yby://app#{version}.{digest}.{tampered_payload}"
    rejected = inspect_share(bad_payload, store_dir=tmp_path)
    assert rejected.ok is False

    flipped = digest[:-1] + ("0" if digest[-1] != "0" else "1")
    bad_hash = f"yby://app#{version}.{flipped}.{payload}"
    rejected_hash = inspect_share(bad_hash, store_dir=tmp_path)
    assert rejected_hash.ok is False
    assert "SHA-256" in rejected_hash.message


def test_share_rejects_zip_bomb() -> None:
    bomb = zlib.compress(b"A" * (70 * 1024), level=9)
    digest = hashlib.sha256(b"A" * (70 * 1024)).hexdigest()
    payload = base64.urlsafe_b64encode(bomb).decode("ascii").rstrip("=")
    fragment = f"v1.{digest}.{payload}"
    with pytest.raises(Exception) as exc:
        decode_v1_fragment(fragment)
    assert "64 KB" in str(exc.value)


def test_share_qr_overflow_falls_back_to_v1_ref(tmp_path: Path) -> None:
    exported = export_share(
        spec=_spec(),
        app_id="encomendas",
        qr_max_bytes=32,
        include_svg=True,
    )
    assert exported.qr_fits is False
    assert exported.envelope is None
    assert exported.pointer is not None
    assert exported.pointer.startswith("v1-ref.")
    assert "encomendas.yby.json" in exported.pr_bundle
    assert "encomendas.sha256" in exported.pr_bundle
    assert "encomendas-permissoes.md" in exported.pr_bundle
    assert QR_MAX_BYTES == 2200
    inspect_ptr = inspect_share(exported.pointer, store_dir=tmp_path)
    assert inspect_ptr.ok is False


def test_share_upgrade_escalation_requires_approval(tmp_path: Path) -> None:
    first = export_share(
        spec=_spec(),
        app_id="loja",
        created_at="2026-12-24T00:00:00+00:00",
        include_svg=False,
    )
    assert first.envelope
    assert install_share(first.envelope, store_dir=tmp_path).ok is True

    upgraded_spec = _spec().model_copy(
        update={
            "permissions": MicroAppPermissions(
                network={"allowed_hosts": ["api.loja.local"]},
                capabilities=["ui:render"],
            )
        }
    )
    second = export_share(
        spec=upgraded_spec,
        app_id="loja",
        created_at="2026-12-24T01:00:00+00:00",
        include_svg=False,
    )
    assert second.envelope
    denied = install_share(second.envelope, store_dir=tmp_path, approve_escalation=False)
    assert denied.ok is False
    assert denied.diff is not None
    assert denied.diff["requires_user_approval"] is True

    approved = install_share(second.envelope, store_dir=tmp_path, approve_escalation=True)
    assert approved.ok is True
    saved = json.loads((tmp_path / "loja" / "spec.json").read_text(encoding="utf-8"))
    assert saved["permissions"]["network"]["allowed_hosts"] == ["api.loja.local"]


def test_share_http_export_inspect_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("YBY_SHARE_DIR", str(tmp_path))
    client = TestClient(create_app())
    spec = _spec().model_dump(mode="json")
    exported = client.post(
        "/api/v1/share/export",
        json={"spec": spec, "app_id": "http-app", "include_svg": False},
    )
    assert exported.status_code == 200
    envelope = exported.json()["envelope"]
    inspected = client.post("/api/v1/share/inspect", json={"envelope": envelope})
    assert inspected.status_code == 200
    assert inspected.json()["ok"] is True
    installed = client.post("/api/v1/share/install", json={"envelope": envelope})
    assert installed.status_code == 200
    assert installed.json()["ok"] is True


def _success_run(**overrides):
    payload = {
        "run_id": "run-1",
        "goal": "Registrar encomenda com Pix e avisar no WhatsApp",
        "status": "success",
        "tool_calls": [
            {"name": "vault.read", "arguments": {"path": "notas.md"}},
            {"name": "ui.notify", "arguments": {"text": "Pedido salvo"}},
        ],
        "outcome_summary": "Encomenda gravada.",
        "permissions_used": deny_all_permissions().model_dump(mode="json"),
        "rollback_hint": "Apagar o último registro local.",
        "permission_violation": False,
        "csp_violation": False,
    }
    payload.update(overrides)
    return payload


def test_crystallize_skips_invalid_runs(tmp_path: Path) -> None:
    assert crystallize_run(_success_run(status="error"), root=tmp_path).crystallized is False
    assert (
        crystallize_run(_success_run(permission_violation=True), root=tmp_path).crystallized
        is False
    )
    one = _success_run()
    one["tool_calls"] = one["tool_calls"][:1]
    assert crystallize_run(one, root=tmp_path).crystallized is False


def test_crystallize_writes_skill_md_with_frontmatter(tmp_path: Path) -> None:
    result = crystallize_run(_success_run(), root=tmp_path)
    assert result.crystallized is True
    assert result.path is not None
    text = Path(result.path).read_text(encoding="utf-8")
    assert text.startswith("---\n")
    end = text.find("\n---\n", 4)
    meta = yaml.safe_load(text[4:end])
    assert meta["status"] == "draft"
    assert meta["usage_count"] == 1
    assert meta["fingerprint_sha256"]
    for section in (
        "## Objetivo",
        "## Pré-condições e Permissões",
        "## Passos Determinísticos",
        "## Critério de Validação",
        "## Fallback e Rollback",
        "## Histórico de Execuções",
    ):
        assert section in text
    index = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    assert index["skills"]


def test_crystallize_sanitizes_secrets_and_pii(tmp_path: Path) -> None:
    dirty = _success_run(
        goal="Enviar token",
        outcome_summary="usou api_key=abcd1234 e sk-ABCDEFGH1234",
        rollback_hint="Bearer tok_live_123 Authorization",
        tool_calls=[
            {
                "name": "http.local",
                "arguments": {
                    "header": "Bearer supersecrettoken",
                    "note": "cliente 123.456.789-09 email pessoa@casa.com tel +55 11 98888-7777",
                },
            },
            {"name": "ui.notify", "arguments": {"api_key": "api_key=zzzz9999"}},
        ],
    )
    result = crystallize_run(dirty, root=tmp_path)
    assert result.crystallized is True
    text = Path(result.path or "").read_text(encoding="utf-8")
    assert "sk-ABCDEFGH1234" not in text
    assert "supersecrettoken" not in text
    assert "123.456.789-09" not in text
    assert "pessoa@casa.com" not in text
    assert "{{SECRET_REDACTED}}" in text or "{{param_" in text
    assert "sk-" not in sanitize_text("chave sk-ABCDEFGH1234xyz")


def test_crystallize_dedup_increments_usage(tmp_path: Path) -> None:
    first = crystallize_run(_success_run(run_id="run-a"), root=tmp_path)
    second = crystallize_run(_success_run(run_id="run-b"), root=tmp_path)
    assert first.path == second.path
    assert second.usage_count == 2
    files = list(tmp_path.glob("*/SKILL.md"))
    assert len(files) == 1


def test_skill_lifecycle_verified_and_deprecated(tmp_path: Path) -> None:
    created = crystallize_run(_success_run(), root=tmp_path)
    assert created.skill_id
    # já nasceu com success_count=1; mais dois sucessos promovem
    record_skill_outcome(created.skill_id, success=True, root=tmp_path)
    meta = record_skill_outcome(created.skill_id, success=True, root=tmp_path)
    assert meta["status"] == "verified"
    assert meta["success_count"] >= 3

    other = crystallize_run(
        _success_run(
            goal="Outra rotina distinta de backup local",
            tool_calls=[
                {"name": "fs.list", "arguments": {"dir": "data"}},
                {"name": "fs.copy", "arguments": {"dst": "bak"}},
            ],
        ),
        root=tmp_path,
    )
    assert other.skill_id
    record_skill_outcome(other.skill_id, success=False, root=tmp_path)
    record_skill_outcome(other.skill_id, success=False, root=tmp_path)
    failed = record_skill_outcome(other.skill_id, success=False, root=tmp_path)
    assert failed["status"] == "deprecated"
    assert failed["consecutive_failures"] >= 3

    plan = plan_skill(
        created.skill_id,
        granted=deny_all_permissions(),
        available_tools=["vault.read", "ui.notify"],
        root=tmp_path,
    )
    assert plan.steps
    assert plan.allowed is True
    blocked = plan_skill(other.skill_id, root=tmp_path)
    assert blocked.allowed is False


def test_localhost_fragment_parser() -> None:
    exported = export_share(
        spec=_spec(),
        app_id="encomendas",
        localhost_link=True,
        include_svg=False,
        created_at="2026-12-24T00:00:00+00:00",
    )
    assert exported.envelope is not None
    assert exported.envelope.startswith("http://localhost:")
    fragment = extract_fragment(exported.envelope)
    digest, canonical = decode_v1_fragment(fragment)
    assert digest == exported.sha256
    assert canonical
    digest2, _link = encode_envelope(canonical, scheme="localhost")
    assert digest2 == digest
