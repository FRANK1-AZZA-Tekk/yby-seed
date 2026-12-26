"""Cockpit visual Supervisor & Extism: API, CSP, fila de aprovações e UI estática."""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.supervisor.engine import Supervisor
from src.yby.cockpit.api import create_cockpit_app
from src.yby.cockpit.service import CockpitService
from src.yby.cockpit.ui import STATIC_DIR
from src.yby.obsidian_rag import InMemoryObsidianStore, ObsidianVaultIndexer
from src.yby_machine.fallback import fallback_spec_from_prompt
from src.yby_machine.permissions import (
    ExecutionPermissions,
    MicroAppPermissions,
    NetworkPermissions,
)
from src.yby_machine.share import export_share
from tests.wasm_fixtures import MINIMAL_WASM

CSRF = {"Content-Type": "application/json", "X-YBY-Cockpit-Action": "1"}
_PROMPT = "App de encomendas com Pix estático e botão WhatsApp wa.me"


def _spec(**perm_overrides: object):
    spec = fallback_spec_from_prompt(_PROMPT)
    perms = MicroAppPermissions()
    if perm_overrides:
        data = perms.model_dump()
        for key, value in perm_overrides.items():
            if key in data and isinstance(value, dict):
                data[key].update(value)
            else:
                data[key] = value
        perms = MicroAppPermissions.model_validate(data)
    return spec.model_copy(update={"permissions": perms})


def _client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, Supervisor]:
    monkeypatch.setenv("YBY_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("YBY_SHARE_DIR", str(tmp_path / "share"))
    monkeypatch.setenv("YBY_WASM_ALLOW_TEST_BACKEND", "1")
    monkeypatch.delenv("YBY_MQTT_HOST", raising=False)
    supervisor = Supervisor(state_dir=tmp_path, execution_backend="test")
    service = CockpitService(
        vault_path=tmp_path / "vault",
        indexer=ObsidianVaultIndexer(store=InMemoryObsidianStore()),
    )
    app = create_cockpit_app(service=service, expected_token="", supervisor=supervisor)
    return TestClient(app), supervisor


def test_cockpit_html_tab_and_csp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _supervisor = _client(tmp_path, monkeypatch)
    resp = client.get("/cockpit")
    assert resp.status_code == 200
    body = resp.text
    assert "Supervisor & Extism" in body
    csp = resp.headers.get("content-security-policy", "")
    assert "unsafe-eval" not in csp
    assert "script-src 'self'" in csp
    assert "style-src 'self'" in csp
    lowered = body.casefold()
    for tag in ("script", "link", "img"):
        for match in re.finditer(rf"<{tag}[^>]+>", lowered):
            snippet = match.group(0)
            assert "http://" not in snippet
            assert "https://" not in snippet
    css = client.get("/cockpit/static/cockpit.css")
    js = client.get("/cockpit/static/cockpit.js")
    assert css.status_code == 200
    assert js.status_code == 200
    assert "unsafe-eval" not in css.headers.get("content-security-policy", "")


def test_cockpit_status_exposes_supervisor_counters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, supervisor = _client(tmp_path, monkeypatch)
    supervisor.deploy("loja", _spec(), version_id="v1")
    supervisor.store.write_state(
        "loja",
        {"state": "QUARANTINED", "failure_timestamps": [], "restart_attempts": 0},
    )
    resp = client.get("/api/v1/cockpit/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["supervisor_quarantined_count"] == 1
    assert body["supervisor_pending_approvals_count"] == 0


def test_pending_approval_cycle_and_reject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, supervisor = _client(tmp_path, monkeypatch)
    first = client.post(
        "/api/v1/supervisor/apps/loja/deploy",
        json={"spec": _spec().model_dump(mode="json"), "version_id": "v1"},
    )
    assert first.status_code == 200, first.text
    escalated = _spec().model_copy(
        update={
            "permissions": MicroAppPermissions(
                execution=ExecutionPermissions(allow_wasm=True, timeout_ms=1000)
            )
        }
    )
    wasm_b64 = base64.b64encode(MINIMAL_WASM).decode("ascii")
    denied = client.post(
        "/api/v1/supervisor/apps/loja/deploy",
        json={
            "spec": escalated.model_dump(mode="json"),
            "version_id": "v2",
            "wasm_b64": wasm_b64,
            "approve_escalation": False,
        },
    )
    assert denied.status_code == 409
    detail = denied.json()["detail"]
    assert detail["code"] == "escalada_permissoes"
    approval_id = detail["approval_id"]
    assert supervisor.store.read_pointer("loja", "active.json") == "v1"

    listed = client.get("/api/v1/supervisor/approvals?status=pending")
    assert listed.status_code == 200
    approvals = listed.json()["approvals"]
    assert len(approvals) == 1
    assert approvals[0]["approval_id"] == approval_id
    digest = approvals[0]["package_sha256"]
    assert digest == hashlib.sha256(MINIMAL_WASM).hexdigest()

    status = client.get("/api/v1/cockpit/status").json()
    assert status["supervisor_pending_approvals_count"] == 1

    mismatch = client.post(
        f"/api/v1/supervisor/approvals/{approval_id}/approve",
        json={"confirmed": True, "expected_sha256": "ab" * 32},
        headers=CSRF,
    )
    assert mismatch.status_code == 409
    assert "sha-256" in mismatch.text.casefold() or "diverge" in mismatch.text.casefold()
    assert supervisor.store.read_pointer("loja", "active.json") == "v1"

    approved = client.post(
        f"/api/v1/supervisor/approvals/{approval_id}/approve",
        json={"confirmed": True, "expected_sha256": digest},
        headers=CSRF,
    )
    assert approved.status_code == 200, approved.text
    assert supervisor.store.read_pointer("loja", "active.json") == "v2"
    events = client.get("/api/v1/supervisor/events?event_type=approval").json()["events"]
    names = [item["event"] for item in events]
    assert "approval_approved" in names
    assert "approval_queued" in names

    denied_again = client.post(
        "/api/v1/supervisor/apps/loja/deploy",
        json={
            "spec": escalated.model_copy(
                update={
                    "permissions": MicroAppPermissions(
                        execution=ExecutionPermissions(allow_wasm=True, timeout_ms=1000),
                        network=NetworkPermissions(allowed_hosts=["api.loja.local"]),
                    )
                }
            ).model_dump(mode="json"),
            "version_id": "v3",
            "wasm_b64": wasm_b64,
        },
    )
    assert denied_again.status_code == 409
    reject_id = denied_again.json()["detail"]["approval_id"]
    rejected = client.post(
        f"/api/v1/supervisor/approvals/{reject_id}/reject",
        json={"reason": "hosts demais"},
        headers=CSRF,
    )
    assert rejected.status_code == 200
    assert rejected.json()["approval"]["status"] == "rejected"
    assert supervisor.store.read_pointer("loja", "active.json") == "v2"


def test_events_filters_limit_and_rollback_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, supervisor = _client(tmp_path, monkeypatch)
    spec = _spec().model_dump(mode="json")
    assert client.post("/api/v1/supervisor/apps/loja/deploy", json={"spec": spec, "version_id": "v1"}).status_code == 200
    assert (
        client.post(
            "/api/v1/supervisor/apps/loja/deploy",
            json={"spec": _spec().model_copy(update={"title": "v2"}).model_dump(mode="json"), "version_id": "v2"},
        ).status_code
        == 200
    )
    rolled = client.post(
        "/api/v1/supervisor/apps/loja/rollback",
        json={"reason": "teste ui"},
        headers=CSRF,
    )
    assert rolled.status_code == 200
    supervisor.rollback("loja", reason="segundo rollback", automatic=False)
    events = client.get("/api/v1/supervisor/events?event_type=rollback&limit=100")
    assert events.status_code == 200
    payload = events.json()["events"]
    assert payload
    stamps = [item["timestamp"] for item in payload]
    assert stamps == sorted(stamps, reverse=True)
    capped = client.get("/api/v1/supervisor/events?limit=201")
    assert capped.status_code == 422
    ok_cap = client.get("/api/v1/supervisor/events?limit=200")
    assert ok_cap.status_code == 200
    assert ok_cap.json()["limit"] == 200
    filtered = client.get("/api/v1/supervisor/events?app_id=loja&event_type=deploy")
    assert filtered.status_code == 200
    assert all(item.get("app_id") == "loja" for item in filtered.json()["events"])


def test_csrf_and_content_type_on_mutations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, supervisor = _client(tmp_path, monkeypatch)
    spec = _spec().model_dump(mode="json")
    client.post("/api/v1/supervisor/apps/loja/deploy", json={"spec": spec, "version_id": "v1"})
    client.post(
        "/api/v1/supervisor/apps/loja/deploy",
        json={"spec": _spec().model_copy(update={"title": "v2"}).model_dump(mode="json"), "version_id": "v2"},
    )
    no_csrf = client.post(
        "/api/v1/supervisor/apps/loja/rollback",
        json={"reason": "sem csrf"},
    )
    assert no_csrf.status_code == 403
    bad_type = client.post(
        "/api/v1/supervisor/apps/loja/rollback",
        content=b"reason=x",
        headers={"Content-Type": "text/plain", "X-YBY-Cockpit-Action": "1"},
    )
    assert bad_type.status_code == 415
    supervisor.store.write_state(
        "loja",
        {"state": "QUARANTINED", "failure_timestamps": [], "restart_attempts": 0},
    )
    uq = client.post("/api/v1/supervisor/apps/loja/unquarantine", json={"confirmed": True})
    assert uq.status_code == 403
    approve = client.post(
        "/api/v1/supervisor/approvals/deadbeef/approve",
        json={"confirmed": True, "expected_sha256": "aa" * 32},
    )
    assert approve.status_code == 403
    reject = client.post(
        "/api/v1/supervisor/approvals/deadbeef/reject",
        json={"reason": "nao"},
        headers={"Content-Type": "application/json"},
    )
    assert reject.status_code == 403


def test_share_inspect_queues_escalation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, supervisor = _client(tmp_path, monkeypatch)
    share_dir = tmp_path / "share"
    share_dir.mkdir()
    base = _spec()
    first = export_share(spec=base, app_id="loja", created_at="2026-12-24T00:00:00+00:00", include_svg=False)
    installed = client.post("/api/v1/share/install", json={"envelope": first.envelope})
    assert installed.status_code == 200, installed.text
    supervisor.deploy("loja", base, version_id="v1")
    upgraded = _spec().model_copy(
        update={"permissions": MicroAppPermissions(network=NetworkPermissions(allowed_hosts=["api.loja.local"]))}
    )
    second = export_share(
        spec=upgraded,
        app_id="loja",
        created_at="2026-12-24T01:00:00+00:00",
        include_svg=False,
    )
    inspected = client.post(
        "/api/v1/share/inspect",
        json={"envelope": second.envelope, "queue_approval_on_escalation": True},
    )
    assert inspected.status_code == 200
    body = inspected.json()
    assert body["ok"] is True
    assert body.get("approval_id")
    listed = client.get("/api/v1/supervisor/approvals?status=pending").json()["approvals"]
    assert listed[0]["source"] == "share_import"
    assert supervisor.store.read_pointer("loja", "active.json") == "v1"


def test_static_ui_tokens_and_security() -> None:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    css = (STATIC_DIR / "cockpit.css").read_text(encoding="utf-8")
    js = (STATIC_DIR / "cockpit.js").read_text(encoding="utf-8")
    blob = html + css + js
    assert "#0d0d0d" in css.casefold()
    assert "#f5f5f2" in css.casefold()
    assert "#00ff66" in css.casefold()
    assert "innerHTML" not in js
    assert "onclick=" not in blob.casefold()
    assert "cdn." not in blob.casefold()
    assert "https://" not in blob.casefold()
    assert "http://" not in blob.casefold()
    for attr in ('role="alert"', 'role="dialog"', "aria-modal", "aria-selected", "aria-label"):
        assert attr in blob
    assert "Supervisor & Extism" in html


def test_playwright_optional_skip() -> None:
    playwright = pytest.importorskip("playwright")
    assert playwright is not None
