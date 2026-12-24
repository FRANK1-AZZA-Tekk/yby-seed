"""Máquina de estados do supervisor: canary, circuit breaker e auto-rollback."""

from __future__ import annotations

import base64
import hashlib
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

from src.skills.crystallize import record_skill_outcome
from src.supervisor.store import STATES, SupervisorStore, default_state_dir, validate_app_id
from src.yby_machine.permissions import (
    MicroAppPermissions,
    build_csp_from_permissions,
    diff_permissions,
    resolve_permissions,
)
from src.yby_machine.spec import YBYSpec
from src.yby_machine.wasm_policy import WasmPolicyError, sha256_file
from src.yby_machine.wasm_runtime import ExtismBackend, WasmExecutor, WasmRuntimeUnavailableError

FAILURE_WINDOW_S = 60
FAILURE_THRESHOLD = 3
BACKOFF_CAP_S = 30
SECURITY_CODES = {
    "sha256_divergente",
    "ssrf_bloqueado",
    "rede_bloqueada",
    "path_escape",
    "symlink_escape",
    "host_curinga",
    "capability_curinga",
    "wasm_bloqueado",
}


class SupervisorError(RuntimeError):
    def __init__(self, code: str, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code

    def as_dict(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "message": self.message}


def supervisor_from_env() -> Supervisor:
    return Supervisor(state_dir=default_state_dir())


def peek_status(state_dir: Path | None = None) -> dict[str, Any]:
    """Leitura não bloqueante para o cockpit; falha vira resumo vazio."""

    try:
        return Supervisor(state_dir=state_dir or default_state_dir()).status()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"supervisor indisponível: {exc}"}


class Supervisor:
    """Gerencia snapshots versionados e execução supervisionada no PC Hub."""

    def __init__(
        self,
        *,
        state_dir: Path | None = None,
        retention: int = 5,
        mqtt_publisher: Callable[[dict[str, Any]], None] | None = None,
        clock: Callable[[], float] | None = None,
        sleeper: Callable[[float], None] | None = None,
        execution_backend: str | None = None,
    ) -> None:
        self.store = SupervisorStore(state_dir, retention=retention)
        self.executor = WasmExecutor(state_dir=self.store.state_dir)
        self.mqtt_publisher = mqtt_publisher
        self.clock = clock or time.time
        self.sleeper = sleeper or time.sleep
        self.execution_backend = execution_backend
        self._lock = threading.RLock()
        self._stopped = False

    def shutdown(self) -> None:
        self._stopped = True
        self.executor.shutdown()

    def _backend_for(self, permissions: MicroAppPermissions, override: str | None = None) -> str:
        if not permissions.execution.allow_wasm:
            return "probe"
        if override:
            return override
        if self.execution_backend:
            return self.execution_backend
        if os.environ.get("YBY_WASM_ALLOW_TEST_BACKEND") == "1" and os.environ.get(
            "YBY_SUPERVISOR_BACKEND"
        ) == "test":
            return "test"
        return "extism"

    def _publish(self, event: dict[str, Any]) -> None:
        recorded = self.store.append_event(event)
        if self.mqtt_publisher is None:
            try:
                _try_mqtt(recorded)
            except Exception:
                return
            return
        try:
            self.mqtt_publisher(recorded)
        except Exception:
            return

    def _set_state(self, app_id: str, state: str, **extra: Any) -> dict[str, Any]:
        if state not in STATES:
            raise SupervisorError("estado_invalido", f"estado inválido: {state}")
        current = self.store.read_state(app_id)
        current["state"] = state
        current.update(extra)
        self.store.write_state(app_id, current)
        return current

    def status(self) -> dict[str, Any]:
        apps = []
        quarantined = 0
        active = 0
        rss_values: list[float] = []
        for app_id in self.store.list_app_ids():
            state = self.store.read_state(app_id)
            pointer = self.store.read_pointer(app_id, "active.json")
            item = {
                "app_id": app_id,
                "state": state.get("state"),
                "active_version": pointer,
                "last_known_good": self.store.read_pointer(app_id, "last_known_good.json"),
                "last_error": state.get("last_error"),
            }
            apps.append(item)
            if state.get("state") == "QUARANTINED":
                quarantined += 1
            if state.get("state") == "ACTIVE":
                active += 1
            peak = state.get("peak_rss_mb")
            if isinstance(peak, (int, float)):
                rss_values.append(float(peak))
        backend = ExtismBackend().describe()
        return {
            "ok": True,
            "apps_active": active,
            "apps_quarantined": quarantined,
            "apps": apps,
            "wasm_backend": backend,
            "memory_rss_mb_peak": max(rss_values) if rss_values else 0.0,
            "recent_events": self.store.recent_events(limit=10),
            "state_dir": str(self.store.state_dir),
        }

    def history(self, app_id: str) -> dict[str, Any]:
        app_id = validate_app_id(app_id)
        self.store.ensure_app(app_id)
        versions = []
        for version_id in self.store.list_versions(app_id):
            snap = self.store.load_snapshot(app_id, version_id)
            versions.append(
                {
                    "version_id": version_id,
                    "sha256": snap["sha256"],
                    "has_wasm": snap["wasm_path"] is not None,
                }
            )
        return {
            "ok": True,
            "app_id": app_id,
            "state": self.store.read_state(app_id),
            "active": self.store.read_pointer(app_id, "active.json"),
            "last_known_good": self.store.read_pointer(app_id, "last_known_good.json"),
            "versions": versions,
            "events": self.store.recent_events(app_id=app_id, limit=30),
        }

    def deploy(
        self,
        app_id: str,
        spec_payload: dict[str, Any] | YBYSpec,
        *,
        version_id: str | None = None,
        wasm_bytes: bytes | None = None,
        sha256: str | None = None,
        approve_escalation: bool = False,
        backend: str | None = None,
        test_mode: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            return self._deploy(
                app_id,
                spec_payload,
                version_id=version_id,
                wasm_bytes=wasm_bytes,
                sha256=sha256,
                approve_escalation=approve_escalation,
                backend=backend,
                test_mode=test_mode,
            )

    def _deploy(
        self,
        app_id: str,
        spec_payload: dict[str, Any] | YBYSpec,
        *,
        version_id: str | None,
        wasm_bytes: bytes | None,
        sha256: str | None,
        approve_escalation: bool,
        backend: str | None,
        test_mode: str | None,
    ) -> dict[str, Any]:
        app_id = validate_app_id(app_id)
        self.store.ensure_app(app_id)
        state = self.store.read_state(app_id)
        if state.get("state") == "QUARANTINED":
            raise SupervisorError(
                "quarentena",
                "app em quarentena; reabilitação exige unquarantine humano explícito.",
                status_code=409,
            )

        spec = spec_payload if isinstance(spec_payload, YBYSpec) else YBYSpec.model_validate(spec_payload)
        new_perms = resolve_permissions(spec)
        build_csp_from_permissions(new_perms)

        previous_active = self.store.read_pointer(app_id, "active.json")
        if previous_active:
            old_snap = self.store.load_snapshot(app_id, previous_active)
            diff = diff_permissions(old_snap["permissions"], new_perms)
            if diff.requires_user_approval and not approve_escalation:
                raise SupervisorError(
                    "escalada_permissoes",
                    "escalada de permissões recusada sem approve_escalation=true: "
                    + "; ".join(diff.changes),
                    status_code=409,
                )

        if new_perms.execution.allow_wasm:
            if not wasm_bytes:
                raise SupervisorError("wasm_ausente", "allow_wasm=true exige plugin.wasm no deploy.")
            digest = hashlib.sha256(wasm_bytes).hexdigest()
            if sha256 and sha256.casefold() != digest:
                raise SupervisorError(
                    "sha256_divergente",
                    "SHA-256 informado diverge do plugin.wasm enviado.",
                )
            sha256 = digest
        else:
            sha256 = hashlib.sha256(
                spec.model_dump_json().encode("utf-8")
            ).hexdigest()
            wasm_bytes = None

        version_id = version_id or f"v{int(self.clock())}"
        self._set_state(app_id, "STAGING", last_error=None)
        self._publish(
            {
                "app_id": app_id,
                "from_version": previous_active,
                "to_version": version_id,
                "event": "staging",
                "reason_pt_br": "Snapshot em preparação.",
                "duration_ms": 0,
                "peak_rss_mb": 0,
                "sha256": sha256,
            }
        )

        self.store.write_snapshot(
            app_id,
            version_id,
            spec=spec.model_dump(mode="json"),
            permissions=new_perms.model_dump(mode="json"),
            sha256=sha256,
            wasm_bytes=wasm_bytes,
        )
        snap = self.store.load_snapshot(app_id, version_id)
        if snap["wasm_path"] is not None:
            actual = sha256_file(snap["wasm_path"])
            if actual != sha256:
                raise SupervisorError("sha256_divergente", "SHA-256 do snapshot divergiu após a gravação.")

        self._set_state(app_id, "CANARY")
        started = self.clock()
        try:
            probe = self._run_version(
                app_id,
                version_id,
                backend=backend,
                test_mode=test_mode or ("ok" if (backend or self._backend_for(new_perms)) == "test" else None),
                function="run",
                input_data="",
            )
        except (WasmPolicyError, WasmRuntimeUnavailableError, SupervisorError) as exc:
            duration_ms = int((self.clock() - started) * 1000)
            reason = getattr(exc, "message", str(exc))
            self._fail_canary(
                app_id,
                previous_active=previous_active,
                failed_version=version_id,
                reason=reason,
                duration_ms=duration_ms,
                sha256=sha256,
            )
            raise SupervisorError(
                getattr(exc, "code", "canary_falhou"),
                f"canary falhou; versão ativa preservada. {reason}",
                status_code=409,
            ) from exc

        duration_ms = int((self.clock() - started) * 1000)
        if previous_active:
            self.store.write_pointer(app_id, "last_known_good.json", previous_active)
        else:
            self.store.write_pointer(app_id, "last_known_good.json", version_id)
        self.store.write_pointer(app_id, "active.json", version_id)
        self._set_state(
            app_id,
            "ACTIVE",
            failure_timestamps=[],
            restart_attempts=0,
            last_error=None,
            peak_rss_mb=probe.get("peak_rss_mb") or 0,
        )
        removed = self.store.enforce_retention(app_id)
        event = self.store.append_event(
            {
                "app_id": app_id,
                "from_version": previous_active,
                "to_version": version_id,
                "event": "promote",
                "reason_pt_br": "Canary aprovado; versão promovida para ACTIVE.",
                "duration_ms": duration_ms,
                "peak_rss_mb": probe.get("peak_rss_mb") or 0,
                "sha256": sha256,
            }
        )
        self._publish_only(event)
        return {
            "ok": True,
            "app_id": app_id,
            "active": version_id,
            "last_known_good": self.store.read_pointer(app_id, "last_known_good.json"),
            "removed_versions": removed,
            "canary": probe,
        }

    def _publish_only(self, event: dict[str, Any]) -> None:
        if self.mqtt_publisher is not None:
            try:
                self.mqtt_publisher(event)
            except Exception:
                return
            return
        try:
            _try_mqtt(event)
        except Exception:
            return

    def _fail_canary(
        self,
        app_id: str,
        *,
        previous_active: str | None,
        failed_version: str,
        reason: str,
        duration_ms: int,
        sha256: str,
    ) -> None:
        if previous_active:
            self.store.write_pointer(app_id, "active.json", previous_active)
            self._set_state(app_id, "ACTIVE", last_error=reason)
        else:
            self.store.write_pointer(app_id, "active.json", None)
            self._set_state(app_id, "IDLE", last_error=reason)
        self._publish(
            {
                "app_id": app_id,
                "from_version": failed_version,
                "to_version": previous_active,
                "event": "auto_rollback",
                "reason_pt_br": f"Canary falhou; rollback automático. {reason}",
                "duration_ms": duration_ms,
                "peak_rss_mb": 0,
                "sha256": sha256,
            }
        )

    def execute(
        self,
        app_id: str,
        *,
        function: str = "run",
        input_data: str = "",
        skill_id: str | None = None,
        backend: str | None = None,
        test_mode: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            return self._execute(
                app_id,
                function=function,
                input_data=input_data,
                skill_id=skill_id,
                backend=backend,
                test_mode=test_mode,
            )

    def _execute(
        self,
        app_id: str,
        *,
        function: str,
        input_data: str,
        skill_id: str | None,
        backend: str | None,
        test_mode: str | None,
    ) -> dict[str, Any]:
        app_id = validate_app_id(app_id)
        self.store.ensure_app(app_id)
        state = self.store.read_state(app_id)
        if state.get("state") == "QUARANTINED":
            raise SupervisorError(
                "quarentena",
                "app em quarentena; execução bloqueada até unquarantine humano.",
                status_code=409,
            )
        version_id = self.store.read_pointer(app_id, "active.json")
        if not version_id:
            raise SupervisorError("sem_versao", "nenhuma versão ativa para executar.", status_code=404)

        attempts = int(state.get("restart_attempts") or 0)
        if attempts > 0:
            delay = min(BACKOFF_CAP_S, 2 ** (attempts - 1))
            self.sleeper(delay)

        started = self.clock()
        try:
            result = self._run_version(
                app_id,
                version_id,
                backend=backend,
                test_mode=test_mode,
                function=function,
                input_data=input_data,
            )
        except (WasmPolicyError, WasmRuntimeUnavailableError) as exc:
            duration_ms = int((self.clock() - started) * 1000)
            code = getattr(exc, "code", "execucao_falhou")
            reason = getattr(exc, "message", str(exc))
            self._on_active_failure(
                app_id,
                version_id=version_id,
                code=code,
                reason=reason,
                duration_ms=duration_ms,
                security=code in SECURITY_CODES,
            )
            if skill_id:
                self._skill(skill_id, success=False)
            raise SupervisorError(code, reason, status_code=409) from exc

        self._set_state(
            app_id,
            "ACTIVE",
            restart_attempts=0,
            last_error=None,
            peak_rss_mb=result.get("peak_rss_mb") or 0,
        )
        if skill_id:
            self._skill(skill_id, success=True)
        return {"ok": True, "app_id": app_id, "version_id": version_id, "result": result}

    def _run_version(
        self,
        app_id: str,
        version_id: str,
        *,
        backend: str | None,
        test_mode: str | None,
        function: str,
        input_data: str,
    ) -> dict[str, Any]:
        snap = self.store.load_snapshot(app_id, version_id)
        perms = MicroAppPermissions.model_validate(snap["permissions"])
        chosen = self._backend_for(perms, backend)
        wasm_path = snap["wasm_path"]
        expected = snap["sha256"] if wasm_path is not None else None
        if chosen == "extism" and perms.execution.allow_wasm and not ExtismBackend().available():
            raise WasmRuntimeUnavailableError(
                "Runtime Extism/libextism indisponível. Instale o extra opcional: "
                "pip install -r requirements-wasm.txt"
            )
        return self.executor.execute(
            app_id=app_id,
            permissions=perms,
            wasm_path=wasm_path,
            expected_sha256=expected,
            function=function,
            input_data=input_data,
            backend=chosen,
            test_mode=test_mode,
        )

    def _on_active_failure(
        self,
        app_id: str,
        *,
        version_id: str,
        code: str,
        reason: str,
        duration_ms: int,
        security: bool,
    ) -> None:
        state = self.store.read_state(app_id)
        now = self.clock()
        stamps = [float(x) for x in state.get("failure_timestamps") or [] if now - float(x) <= FAILURE_WINDOW_S]
        stamps.append(now)
        attempts = int(state.get("restart_attempts") or 0) + 1
        self._set_state(
            app_id,
            "DEGRADED",
            failure_timestamps=stamps,
            restart_attempts=attempts,
            last_error=reason,
        )
        sha = ""
        try:
            sha = self.store.load_snapshot(app_id, version_id)["sha256"]
        except Exception:
            sha = ""
        self._publish(
            {
                "app_id": app_id,
                "from_version": version_id,
                "to_version": version_id,
                "event": "falha_execucao",
                "reason_pt_br": reason,
                "duration_ms": duration_ms,
                "peak_rss_mb": 0,
                "sha256": sha,
                "code": code,
            }
        )
        if security or len(stamps) >= FAILURE_THRESHOLD:
            self.rollback(app_id, reason=reason, automatic=True)

    def rollback(self, app_id: str, *, reason: str = "rollback manual", automatic: bool = False) -> dict[str, Any]:
        with self._lock:
            return self._rollback(app_id, reason=reason, automatic=automatic)

    def _rollback(self, app_id: str, *, reason: str, automatic: bool) -> dict[str, Any]:
        app_id = validate_app_id(app_id)
        self.store.ensure_app(app_id)
        current = self.store.read_pointer(app_id, "active.json")
        good = self.store.read_pointer(app_id, "last_known_good.json")
        self._set_state(app_id, "ROLLING_BACK", last_error=reason)

        target = good if good and good != current else None
        if target is None and good and good == current:
            # Já estamos no LKG; se ele falhou, quarentena.
            target = None

        if target is None:
            self._set_state(app_id, "QUARANTINED", last_error=reason)
            self._publish(
                {
                    "app_id": app_id,
                    "from_version": current,
                    "to_version": None,
                    "event": "quarantine",
                    "reason_pt_br": "Sem last_known_good saudável; app em quarentena até unquarantine.",
                    "duration_ms": 0,
                    "peak_rss_mb": 0,
                    "sha256": "",
                }
            )
            return {
                "ok": False,
                "app_id": app_id,
                "state": "QUARANTINED",
                "message": "app em quarentena; fallback inválido ou ausente.",
            }

        self.store.write_pointer(app_id, "active.json", target)
        try:
            self._run_version(
                app_id,
                target,
                backend=None,
                test_mode="ok" if self._backend_for(
                    MicroAppPermissions.model_validate(
                        self.store.load_snapshot(app_id, target)["permissions"]
                    )
                )
                == "test"
                else None,
                function="run",
                input_data="",
            )
        except Exception as exc:  # noqa: BLE001
            self._set_state(app_id, "QUARANTINED", last_error=str(exc))
            self._publish(
                {
                    "app_id": app_id,
                    "from_version": current,
                    "to_version": target,
                    "event": "quarantine",
                    "reason_pt_br": f"last_known_good também falhou: {exc}",
                    "duration_ms": 0,
                    "peak_rss_mb": 0,
                    "sha256": "",
                }
            )
            return {
                "ok": False,
                "app_id": app_id,
                "state": "QUARANTINED",
                "message": "dupla falha: versão ativa e last_known_good falharam.",
            }

        self._set_state(app_id, "ACTIVE", failure_timestamps=[], restart_attempts=0, last_error=None)
        event_name = "auto_rollback" if automatic else "rollback"
        self._publish(
            {
                "app_id": app_id,
                "from_version": current,
                "to_version": target,
                "event": event_name,
                "reason_pt_br": reason if automatic else f"Rollback manual: {reason}",
                "duration_ms": 0,
                "peak_rss_mb": 0,
                "sha256": self.store.load_snapshot(app_id, target)["sha256"],
            }
        )
        return {"ok": True, "app_id": app_id, "active": target, "state": "ACTIVE"}

    def unquarantine(self, app_id: str) -> dict[str, Any]:
        with self._lock:
            app_id = validate_app_id(app_id)
            self.store.ensure_app(app_id)
            state = self.store.read_state(app_id)
            if state.get("state") != "QUARANTINED":
                raise SupervisorError("nao_quarentena", "app não está em quarentena.")
            good = self.store.read_pointer(app_id, "last_known_good.json")
            next_state = "ACTIVE" if good else "IDLE"
            if good:
                self.store.write_pointer(app_id, "active.json", good)
            self._set_state(app_id, next_state, failure_timestamps=[], restart_attempts=0, last_error=None)
            self._publish(
                {
                    "app_id": app_id,
                    "from_version": None,
                    "to_version": good,
                    "event": "unquarantine",
                    "reason_pt_br": "Reabilitação humana explícita da quarentena.",
                    "duration_ms": 0,
                    "peak_rss_mb": 0,
                    "sha256": "",
                }
            )
            return {"ok": True, "app_id": app_id, "state": next_state, "active": good}

    def _skill(self, skill_id: str, *, success: bool) -> None:
        try:
            record_skill_outcome(skill_id, success=success)
        except Exception:
            return


def decode_wasm_b64(raw: str | None) -> bytes | None:
    if not raw:
        return None
    return base64.b64decode(raw.encode("ascii"), validate=True)


def _try_mqtt(event: dict[str, Any]) -> None:
    host = os.environ.get("YBY_MQTT_HOST", "").strip()
    if not host:
        return
    import json

    from src.yby.audio.mqtt_bus import PahoMqttPublisher

    publisher = PahoMqttPublisher(host=host, port=int(os.environ.get("YBY_MQTT_PORT") or 1883), client_id="yby-supervisor")
    try:
        publisher._publish_sync(  # noqa: SLF001
            "yby/supervisor/events",
            json.dumps(event, ensure_ascii=False),
            1,
            False,
        )
    finally:
        publisher.close()
