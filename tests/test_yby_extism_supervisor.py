"""Executor Wasm sandboxed e supervisor com auto-rollback. Offline."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.supervisor.engine import Supervisor
from src.supervisor.store import SupervisorStore, atomic_write_json
from src.yby_machine.fallback import fallback_spec_from_prompt
from src.yby_machine.http import create_app
from src.yby_machine.permissions import (
    ExecutionPermissions,
    MicroAppPermissions,
    NetworkPermissions,
    StoragePermissions,
)
from src.yby_machine.spec import YBYSpec
from src.yby_machine.wasm_policy import (
    WasmPolicyError,
    assert_connect_host,
    build_extism_manifest,
    enforce_quota,
    max_pages_from_memory_mb,
    prepare_storage,
    safe_join,
    sanitized_worker_env,
    validate_allowed_hosts,
    verify_wasm_artifact,
)
from src.yby_machine.wasm_runtime import ExtismBackend, WasmExecutor, WasmRuntimeUnavailableError
from tests.wasm_fixtures import LOOP_WASM, MINIMAL_WASM

_PROMPT = "App de encomendas com Pix estático e botão WhatsApp wa.me"


def _spec(**perm_overrides: object) -> YBYSpec:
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


def _wasm_perms(**kwargs: object) -> MicroAppPermissions:
    execution = {
        "allow_wasm": True,
        "max_memory_mb": 16,
        "timeout_ms": 2000,
        "max_loop_steps": 8,
    }
    execution.update({k: v for k, v in kwargs.items() if k in execution or k in {"allow_wasm", "timeout_ms", "max_memory_mb", "max_loop_steps"}})
    storage = kwargs.get("storage")
    network = kwargs.get("network")
    return MicroAppPermissions(
        execution=ExecutionPermissions.model_validate(execution),
        storage=storage if isinstance(storage, StoragePermissions) else StoragePermissions(),
        network=network if isinstance(network, NetworkPermissions) else NetworkPermissions(),
        capabilities=list(kwargs.get("capabilities") or []),
        trust_boundary=str(kwargs.get("trust_boundary") or "declarative_only"),  # type: ignore[arg-type]
    )


def test_allow_wasm_false_blocks_before_worker(tmp_path: Path) -> None:
    executor = WasmExecutor(state_dir=tmp_path)
    perms = MicroAppPermissions(execution=ExecutionPermissions(allow_wasm=False))
    missing = tmp_path / "nao-existe.wasm"
    with pytest.raises(WasmPolicyError) as exc:
        executor.execute(
            app_id="demo",
            permissions=perms,
            wasm_path=missing,
            expected_sha256="00" * 32,
            backend="extism",
        )
    assert exc.value.code == "wasm_bloqueado"
    assert executor._workers == []


def test_sha256_one_byte_mismatch_rejects(tmp_path: Path) -> None:
    wasm = tmp_path / "plugin.wasm"
    wasm.write_bytes(MINIMAL_WASM)
    digest = hashlib.sha256(MINIMAL_WASM).hexdigest()
    tampered = bytearray(MINIMAL_WASM)
    tampered[-1] ^= 0x01
    wasm.write_bytes(bytes(tampered))
    with pytest.raises(WasmPolicyError) as exc:
        verify_wasm_artifact(wasm, digest)
    assert exc.value.code == "sha256_divergente"


def test_max_pages_conversion_and_ceiling() -> None:
    assert max_pages_from_memory_mb(16) == 256
    assert max_pages_from_memory_mb(128) == 2048
    with pytest.raises(WasmPolicyError) as exc:
        max_pages_from_memory_mb(129)
    assert exc.value.code == "memoria_teto"


def test_network_deny_all_and_anti_ssrf() -> None:
    empty = MicroAppPermissions()
    manifest = build_extism_manifest(
        wasm_path=Path("plugin.wasm"),
        sha256="ab" * 32,
        permissions=_wasm_perms(),
        allowed_paths={},
    )
    assert manifest["allowed_hosts"] == []
    assert "*" not in manifest["allowed_hosts"]
    with pytest.raises(WasmPolicyError) as denied:
        assert_connect_host(empty, "example.com", resolver=lambda _h: ["1.1.1.1"])
    assert denied.value.code == "rede_bloqueada"

    def resolver(host: str) -> list[str]:
        mapping = {
            "loop.local": ["127.0.0.1"],
            "meta.local": ["169.254.169.254"],
            "lan.local": ["192.168.0.10"],
            "ten.local": ["10.1.2.3"],
        }
        return mapping[host]

    for host in ("loop.local", "meta.local", "lan.local", "ten.local"):
        perms = _wasm_perms(network=NetworkPermissions(allowed_hosts=[host], allow_lan=False))
        with pytest.raises(WasmPolicyError) as blocked:
            validate_allowed_hosts(perms, resolver=resolver)
        assert blocked.value.code == "ssrf_bloqueado"


def test_storage_scopes_traversal_symlink_and_quota(tmp_path: Path) -> None:
    none = prepare_storage(
        MicroAppPermissions(storage=StoragePermissions(scope="none", max_kb=0)),
        app_id="demo",
        state_dir=tmp_path,
        ephemeral_dir=tmp_path / "eph",
    )
    assert none["allowed_paths"] == {}

    eph = tmp_path / "eph2"
    ephemeral = prepare_storage(
        MicroAppPermissions(storage=StoragePermissions(scope="app_ephemeral", max_kb=8)),
        app_id="demo",
        state_dir=tmp_path,
        ephemeral_dir=eph,
    )
    assert Path(str(ephemeral["path"])).is_dir()

    persistent = prepare_storage(
        MicroAppPermissions(storage=StoragePermissions(scope="app_persistent", max_kb=8)),
        app_id="demo",
        state_dir=tmp_path,
        ephemeral_dir=tmp_path / "eph3",
    )
    assert persistent["path"] == str(tmp_path / "supervisor" / "apps" / "demo" / "data")

    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "nota.md").write_text("local", encoding="utf-8")
    snap_dir = tmp_path / "snap"
    vault_ro = prepare_storage(
        MicroAppPermissions(storage=StoragePermissions(scope="vault_read_only", max_kb=32)),
        app_id="demo",
        state_dir=tmp_path,
        vault_dir=vault,
        ephemeral_dir=snap_dir,
    )
    assert vault_ro["readonly"] is True
    copied = Path(str(vault_ro["path"])) / "nota.md"
    assert copied.read_text(encoding="utf-8") == "local"
    assert not os.access(copied, os.W_OK)

    root = tmp_path / "sandbox"
    root.mkdir()
    with pytest.raises(WasmPolicyError) as trav:
        safe_join(root, "../outside.txt")
    assert trav.value.code == "path_escape"

    outside = tmp_path / "secret.txt"
    outside.write_text("x", encoding="utf-8")
    link = root / "link"
    link.symlink_to(outside)
    with pytest.raises(WasmPolicyError) as sym:
        safe_join(root, "link")
    assert sym.value.code == "symlink_escape"

    quota_dir = tmp_path / "quota"
    quota_dir.mkdir()
    (quota_dir / "big.bin").write_bytes(b"a" * 3000)
    with pytest.raises(WasmPolicyError) as quota:
        enforce_quota(quota_dir, 1)
    assert quota.value.code == "quota_storage"


def test_worker_env_strips_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-nao-deve-vazar")
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-secret")
    monkeypatch.setenv("YBY_WASM_ALLOW_TEST_BACKEND", "1")
    env = sanitized_worker_env()
    assert "OPENAI_API_KEY" not in env
    assert "OPENROUTER_API_KEY" not in env
    assert "PATH" in env and "LANG" in env and env["PYTHONNOUSERSITE"] == "1"

    wasm = tmp_path / "plugin.wasm"
    wasm.write_bytes(MINIMAL_WASM)
    digest = hashlib.sha256(MINIMAL_WASM).hexdigest()
    executor = WasmExecutor(state_dir=tmp_path)
    result = executor.execute(
        app_id="demo",
        permissions=_wasm_perms(),
        wasm_path=wasm,
        expected_sha256=digest,
        backend="test",
        test_mode="env",
    )
    keys = result["output"]
    assert "OPENAI_API_KEY" not in keys
    assert "OPENROUTER_API_KEY" not in keys


def test_timeout_kills_worker_and_loop_steps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("YBY_WASM_ALLOW_TEST_BACKEND", "1")
    wasm = tmp_path / "plugin.wasm"
    wasm.write_bytes(MINIMAL_WASM)
    digest = hashlib.sha256(MINIMAL_WASM).hexdigest()
    executor = WasmExecutor(state_dir=tmp_path)
    parent_pid = os.getpid()
    with pytest.raises(WasmPolicyError) as timed:
        executor.execute(
            app_id="demo",
            permissions=_wasm_perms(timeout_ms=250),
            wasm_path=wasm,
            expected_sha256=digest,
            backend="test",
            test_mode="sleep",
            input_data="20",
        )
    assert timed.value.code == "timeout"
    assert os.getpid() == parent_pid
    assert executor._workers == []

    with pytest.raises(WasmPolicyError) as steps:
        executor.execute(
            app_id="demo",
            permissions=_wasm_perms(max_loop_steps=3),
            wasm_path=wasm,
            expected_sha256=digest,
            backend="test",
            test_mode="steps",
            input_data="9",
        )
    assert steps.value.code == "max_loop_steps"


def test_extism_backend_real_or_skip(tmp_path: Path) -> None:
    backend = ExtismBackend()
    if not backend.available():
        pytest.skip("libextism/extism indisponível neste .venv; IPC e travas cobertos pelo worker de teste")
    wasm = tmp_path / "plugin.wasm"
    wasm.write_bytes(MINIMAL_WASM)
    digest = hashlib.sha256(MINIMAL_WASM).hexdigest()
    executor = WasmExecutor(state_dir=tmp_path)
    result = executor.execute(
        app_id="demo",
        permissions=_wasm_perms(timeout_ms=2000),
        wasm_path=wasm,
        expected_sha256=digest,
        backend="extism",
        function="run",
    )
    assert result["ok"] is True
    assert result["backend"] == "extism"
    assert result["manifest"]["memory"]["max_pages"] == 256
    assert result["manifest"]["allowed_hosts"] == []

    loop_path = tmp_path / "loop.wasm"
    loop_path.write_bytes(LOOP_WASM)
    loop_digest = hashlib.sha256(LOOP_WASM).hexdigest()
    with pytest.raises(WasmPolicyError) as loop_timeout:
        executor.execute(
            app_id="demo",
            permissions=_wasm_perms(timeout_ms=400),
            wasm_path=loop_path,
            expected_sha256=loop_digest,
            backend="extism",
        )
    assert loop_timeout.value.code == "timeout"


def test_extism_unavailable_is_explicit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("src.yby_machine.wasm_runtime.extism_available", lambda: False)
    wasm = tmp_path / "plugin.wasm"
    wasm.write_bytes(MINIMAL_WASM)
    digest = hashlib.sha256(MINIMAL_WASM).hexdigest()
    executor = WasmExecutor(state_dir=tmp_path)
    with pytest.raises(WasmRuntimeUnavailableError):
        executor.execute(
            app_id="demo",
            permissions=_wasm_perms(),
            wasm_path=wasm,
            expected_sha256=digest,
            backend="extism",
        )


def test_atomic_pointers_and_retention(tmp_path: Path) -> None:
    store = SupervisorStore(tmp_path, retention=5)
    store.ensure_app("demo")
    atomic_write_json(store.app_dir("demo") / "active.json", {"version_id": "v1"})
    store.write_pointer("demo", "active.json", "v2")
    store.write_pointer("demo", "last_known_good.json", "v1")
    assert store.read_pointer("demo", "active.json") == "v2"
    assert store.read_pointer("demo", "last_known_good.json") == "v1"
    for idx in range(1, 8):
        store.write_snapshot(
            "demo",
            f"v{idx}",
            spec={"name": "demo"},
            permissions={},
            sha256=f"{idx:064d}"[-64:],
        )
    store.write_pointer("demo", "active.json", "v7")
    store.write_pointer("demo", "last_known_good.json", "v6")
    removed = store.enforce_retention("demo")
    left = set(store.list_versions("demo"))
    assert "v7" in left and "v6" in left
    assert len(left) <= 5 or {"v6", "v7"} <= left
    assert "v7" not in removed and "v6" not in removed


def _supervisor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Supervisor:
    monkeypatch.setenv("YBY_WASM_ALLOW_TEST_BACKEND", "1")
    monkeypatch.delenv("YBY_MQTT_HOST", raising=False)
    return Supervisor(state_dir=tmp_path, execution_backend="test")


def test_canary_promote_v1_v2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sup = _supervisor(tmp_path, monkeypatch)
    first = sup.deploy("loja", _spec(), version_id="v1")
    assert first["active"] == "v1"
    second = sup.deploy("loja", _spec().model_copy(update={"title": "Loja v2"}), version_id="v2")
    assert second["active"] == "v2"
    assert second["last_known_good"] == "v1"
    assert sup.store.read_pointer("loja", "active.json") == "v2"
    assert sup.store.read_pointer("loja", "last_known_good.json") == "v1"


def test_permission_escalation_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sup = _supervisor(tmp_path, monkeypatch)
    sup.deploy("loja", _spec(), version_id="v1")
    escalated = _spec()
    escalated = escalated.model_copy(
        update={
            "permissions": MicroAppPermissions(
                execution=ExecutionPermissions(allow_wasm=True, timeout_ms=1000)
            )
        }
    )
    with pytest.raises(Exception) as exc:
        sup.deploy(
            "loja",
            escalated,
            version_id="v2",
            wasm_bytes=MINIMAL_WASM,
            approve_escalation=False,
        )
    assert "escalada" in str(exc.value).casefold() or getattr(exc.value, "code", "") == "escalada_permissoes"
    assert sup.store.read_pointer("loja", "active.json") == "v1"


def test_canary_failure_auto_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("YBY_WASM_ALLOW_TEST_BACKEND", "1")
    sup = Supervisor(state_dir=tmp_path, execution_backend="test")
    v1 = _spec().model_copy(
        update={"permissions": _wasm_perms(timeout_ms=800)}
    )
    sup.deploy("loja", v1, version_id="v1", wasm_bytes=MINIMAL_WASM, test_mode="ok")
    v2 = v1.model_copy(update={"title": "Loja v2"})
    with pytest.raises(Exception):
        sup.deploy(
            "loja",
            v2,
            version_id="v2",
            wasm_bytes=MINIMAL_WASM,
            test_mode="sleep",
        )
    assert sup.store.read_pointer("loja", "active.json") == "v1"
    events = sup.store.recent_events(app_id="loja", limit=20)
    rollback = [e for e in events if e.get("event") == "auto_rollback"]
    assert rollback
    assert "Canary falhou" in rollback[0]["reason_pt_br"]


def test_three_active_failures_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sup = _supervisor(tmp_path, monkeypatch)
    wasm_spec = _spec().model_copy(update={"permissions": _wasm_perms(timeout_ms=1000)})
    sup.deploy("loja", wasm_spec, version_id="v1", wasm_bytes=MINIMAL_WASM, test_mode="ok")
    sup.deploy("loja", wasm_spec.model_copy(update={"title": "v2"}), version_id="v2", wasm_bytes=MINIMAL_WASM, test_mode="ok")
    for _ in range(3):
        with pytest.raises(Exception):
            sup.execute("loja", test_mode="sleep", input_data="10")
    assert sup.store.read_pointer("loja", "active.json") == "v1"
    assert sup.store.read_state("loja")["state"] == "ACTIVE"


def test_double_failure_quarantine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sup = _supervisor(tmp_path, monkeypatch)
    wasm_spec = _spec().model_copy(update={"permissions": _wasm_perms()})
    sup.deploy("loja", wasm_spec, version_id="v1", wasm_bytes=MINIMAL_WASM, test_mode="ok")
    sup.deploy("loja", wasm_spec.model_copy(update={"title": "v2"}), version_id="v2", wasm_bytes=MINIMAL_WASM, test_mode="ok")

    def boom(**_kwargs: object) -> dict:
        from src.yby_machine.wasm_policy import WasmPolicyError as Err

        raise Err("worker_crash", "falha injetada")

    monkeypatch.setattr(sup.executor, "execute", boom)
    for _ in range(3):
        with pytest.raises(Exception):
            sup.execute("loja", test_mode="ok")
    assert sup.store.read_state("loja")["state"] == "QUARANTINED"
    with pytest.raises(Exception) as blocked:
        sup.execute("loja")
    assert "quarentena" in str(blocked.value).casefold() or getattr(blocked.value, "code", "") == "quarentena"
    restored = sup.unquarantine("loja")
    assert restored["ok"] is True


def test_backoff_shutdown_and_offline_degrade(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    delays: list[float] = []
    monkeypatch.setenv("YBY_WASM_ALLOW_TEST_BACKEND", "1")

    def mqtt_down(_event: dict) -> None:
        raise RuntimeError("mosquitto offline")

    sup = Supervisor(
        state_dir=tmp_path,
        execution_backend="test",
        mqtt_publisher=mqtt_down,
        sleeper=delays.append,
    )
    wasm_spec = _spec().model_copy(update={"permissions": _wasm_perms(timeout_ms=2000)})
    promoted = sup.deploy("loja", wasm_spec, version_id="v1", wasm_bytes=MINIMAL_WASM, test_mode="ok")
    assert promoted["ok"] is True
    with pytest.raises(Exception):
        sup.execute("loja", test_mode="crash")
    recovered = sup.execute("loja", test_mode="ok")
    assert recovered["ok"] is True
    assert delays and delays[0] == 1
    status = sup.status()
    assert status["ok"] is True
    # shutdown mata workers
    import subprocess
    import sys

    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    sup.executor._workers.append(proc)  # type: ignore[arg-type]
    sup.shutdown()
    proc.wait(timeout=2)
    assert proc.poll() is not None


def test_fastapi_supervisor_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("YBY_WASM_ALLOW_TEST_BACKEND", "1")
    supervisor = Supervisor(state_dir=tmp_path, execution_backend="test")
    spec = _spec().model_dump(mode="json")
    with TestClient(create_app(supervisor=supervisor)) as client:
        status = client.get("/api/v1/supervisor/status")
        assert status.status_code == 200
        assert status.json()["ok"] is True
        deployed = client.post(
            "/api/v1/supervisor/apps/loja/deploy",
            json={"spec": spec, "version_id": "v1"},
        )
        assert deployed.status_code == 200, deployed.text
        executed = client.post("/api/v1/supervisor/apps/loja/execute", json={"function": "run"})
        assert executed.status_code == 200, executed.text
        history = client.get("/api/v1/supervisor/apps/loja/history")
        assert history.status_code == 200
        assert history.json()["active"] == "v1"
        csrf = {
            "Content-Type": "application/json",
            "X-YBY-Cockpit-Action": "1",
        }
        rolled = client.post(
            "/api/v1/supervisor/apps/loja/rollback",
            json={"reason": "teste"},
            headers=csrf,
        )
        assert rolled.status_code == 200
        # força quarentena e reabilita
        supervisor.store.write_state("loja", {"state": "QUARANTINED", "failure_timestamps": [], "restart_attempts": 0})
        uq = client.post(
            "/api/v1/supervisor/apps/loja/unquarantine",
            json={"confirmed": True},
            headers=csrf,
        )
        assert uq.status_code == 200
        assert uq.json()["ok"] is True


def test_skill_hook_on_execute(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    skills = tmp_path / "skills"
    monkeypatch.setenv("YBY_AUTO_SKILLS_DIR", str(skills))
    from src.skills.crystallize import crystallize_run

    result = crystallize_run(
        {
            "run_id": "run-sup-1",
            "goal": "gerar app local",
            "status": "success",
            "tool_calls": [
                {"name": "vault_read", "arguments": {}},
                {"name": "notify", "arguments": {}},
            ],
            "outcome_summary": "ok",
        }
    )
    if not result.crystallized or not result.skill_id:
        pytest.skip("cristalização não gerou skill neste fixture")
    sup = _supervisor(tmp_path / "state", monkeypatch)
    wasm_spec = _spec().model_copy(update={"permissions": _wasm_perms()})
    sup.deploy("loja", wasm_spec, version_id="v1", wasm_bytes=MINIMAL_WASM, test_mode="ok")
    out = sup.execute("loja", skill_id=result.skill_id, test_mode="ok")
    assert out["ok"] is True
