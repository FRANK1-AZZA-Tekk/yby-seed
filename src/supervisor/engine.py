"""Máquina de estados do supervisor: canary, circuit breaker e auto-rollback."""

from __future__ import annotations

import base64
import hashlib
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from src.skills.crystallize import record_skill_outcome
from src.supervisor.store import STATES, SupervisorStore, default_state_dir, validate_app_id
from src.yby_machine.permissions import (
    MicroAppPermissions,
    PermissionDiff,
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
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra or {}

    def as_dict(self) -> dict[str, Any]:
        payload = {"ok": False, "code": self.code, "message": self.message}
        payload.update(self.extra)
        return payload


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
        from src.supervisor.store import utc_now

        current["updated_at"] = utc_now()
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
        pending = [
            item
            for item in self.store.read_approvals()
            if item.get("status") == "pending"
        ]
        canary_degraded = 0
        rss_total = 0.0
        enriched: list[dict[str, Any]] = []
        for item in apps:
            app_id = str(item["app_id"])
            state = self.store.read_state(app_id)
            current_state = str(state.get("state") or "IDLE")
            if current_state in {"CANARY", "DEGRADED", "ROLLING_BACK"}:
                canary_degraded += 1
            peak = state.get("peak_rss_mb")
            if isinstance(peak, (int, float)):
                rss_total += float(peak)
            active_version = item.get("active_version")
            sha256 = ""
            permissions: dict[str, Any] = {}
            has_wasm = False
            if active_version:
                try:
                    snap = self.store.load_snapshot(app_id, str(active_version))
                    sha256 = str(snap.get("sha256") or "")
                    permissions = snap.get("permissions") or {}
                    has_wasm = snap.get("wasm_path") is not None
                except Exception:  # noqa: BLE001
                    sha256 = ""
            stamps = state.get("failure_timestamps") or []
            enriched.append(
                {
                    **item,
                    "sha256": sha256,
                    "has_wasm": has_wasm,
                    "permissions": permissions,
                    "failure_count": len(stamps) if isinstance(stamps, list) else 0,
                    "restart_attempts": int(state.get("restart_attempts") or 0),
                    "peak_rss_mb": peak if isinstance(peak, (int, float)) else 0,
                    "updated_at": state.get("updated_at"),
                    "reason_pt_br": state.get("last_error") or "",
                }
            )
        rollbacks_24h = self._count_rollbacks_24h()
        return {
            "ok": True,
            "apps_active": active,
            "apps_quarantined": quarantined,
            "apps_canary_degraded": canary_degraded,
            "pending_approvals": len(pending),
            "rollbacks_24h": rollbacks_24h,
            "apps": enriched,
            "wasm_backend": backend,
            "extism_available": bool(backend.get("available")),
            "memory_rss_mb_peak": max(rss_values) if rss_values else 0.0,
            "memory_rss_mb_total": round(rss_total, 2),
            "recent_events": self.store.recent_events(limit=10),
            "state_dir": str(self.store.state_dir),
        }

    def _count_rollbacks_24h(self) -> int:
        cutoff = self.clock() - 86400
        count = 0
        for event in self.store.recent_events(limit=200):
            name = str(event.get("event") or "")
            if name not in {"rollback", "auto_rollback"}:
                continue
            raw_ts = str(event.get("timestamp") or "")
            try:
                from datetime import datetime

                ts = datetime.fromisoformat(raw_ts.replace("Z", "+00:00")).timestamp()
            except Exception:  # noqa: BLE001
                continue
            if ts >= cutoff:
                count += 1
        return count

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
        queue_approval_on_escalation: bool = False,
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
                queue_approval_on_escalation=queue_approval_on_escalation,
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
        queue_approval_on_escalation: bool,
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
                extra: dict[str, Any] = {}
                if queue_approval_on_escalation:
                    queued = self._queue_deploy_approval(
                        app_id=app_id,
                        spec=spec,
                        new_perms=new_perms,
                        previous_active=previous_active,
                        version_id=version_id,
                        wasm_bytes=wasm_bytes,
                        sha256=sha256,
                        diff=diff,
                    )
                    extra["approval_id"] = queued["approval_id"]
                raise SupervisorError(
                    "escalada_permissoes",
                    "escalada de permissões recusada sem approve_escalation=true: "
                    + "; ".join(diff.changes),
                    status_code=409,
                    extra=extra,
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

    def _queue_deploy_approval(
        self,
        *,
        app_id: str,
        spec: YBYSpec,
        new_perms: MicroAppPermissions,
        previous_active: str | None,
        version_id: str | None,
        wasm_bytes: bytes | None,
        sha256: str | None,
        diff: PermissionDiff,
    ) -> dict[str, Any]:
        if new_perms.execution.allow_wasm:
            if not wasm_bytes:
                raise SupervisorError("wasm_ausente", "allow_wasm=true exige plugin.wasm no deploy.")
            digest = hashlib.sha256(wasm_bytes).hexdigest()
            if sha256 and sha256.casefold() != digest:
                raise SupervisorError(
                    "sha256_divergente",
                    "SHA-256 informado diverge do plugin.wasm enviado.",
                )
            package_sha256 = digest
        else:
            package_sha256 = hashlib.sha256(spec.model_dump_json().encode("utf-8")).hexdigest()
            wasm_bytes = None
        candidate_version = version_id or f"v{int(self.clock())}"
        return self.queue_approval(
            app_id=app_id,
            source="deploy",
            candidate_version=candidate_version,
            active_version=previous_active,
            package_sha256=package_sha256,
            diff=diff,
            candidate_spec=spec.model_dump(mode="json"),
            wasm_bytes=wasm_bytes,
        )

    def queue_approval(
        self,
        *,
        app_id: str,
        source: str,
        candidate_version: str,
        active_version: str | None,
        package_sha256: str,
        diff: PermissionDiff | dict[str, Any],
        candidate_spec: dict[str, Any],
        wasm_bytes: bytes | None = None,
        envelope: str | None = None,
    ) -> dict[str, Any]:
        app_id = validate_app_id(app_id)
        if source not in {"deploy", "share_import"}:
            raise SupervisorError("fonte_invalida", "origem da aprovação inválida.")
        diff_payload = diff.model_dump() if isinstance(diff, PermissionDiff) else dict(diff)
        approvals = self.store.read_approvals()
        existing = next(
            (
                item
                for item in approvals
                if item.get("app_id") == app_id
                and item.get("source") == source
                and item.get("status") == "pending"
            ),
            None,
        )
        approval_id = str(existing.get("approval_id")) if existing else uuid.uuid4().hex
        from src.supervisor.store import utc_now

        staging = self.store.staging_path(approval_id)
        staging.mkdir(parents=True, exist_ok=True)
        from src.supervisor.store import atomic_write_bytes, atomic_write_json

        atomic_write_json(staging / "spec.json", candidate_spec)
        wasm_rel = None
        if wasm_bytes is not None:
            atomic_write_bytes(staging / "plugin.wasm", wasm_bytes)
            wasm_rel = str(staging / "plugin.wasm")
        if envelope:
            atomic_write_bytes(staging / "envelope.txt", envelope.encode("utf-8"))
        record = {
            "approval_id": approval_id,
            "app_id": app_id,
            "source": source,
            "status": "pending",
            "created_at": existing.get("created_at") if existing else utc_now(),
            "decided_at": None,
            "candidate_version": candidate_version,
            "active_version": active_version,
            "package_sha256": package_sha256,
            "diff_permissions": {
                "level": diff_payload.get("level"),
                "changes": list(diff_payload.get("changes") or []),
                "requires_user_approval": bool(diff_payload.get("requires_user_approval")),
            },
            "candidate_spec": candidate_spec,
            "wasm_staging_path": wasm_rel,
            "decision_note": None,
        }
        replaced = False
        updated: list[dict[str, Any]] = []
        for item in approvals:
            if item.get("approval_id") == approval_id:
                updated.append(record)
                replaced = True
            else:
                updated.append(item)
        if not replaced:
            updated.append(record)
        self.store.write_approvals(updated)
        self._publish(
            {
                "app_id": app_id,
                "from_version": active_version,
                "to_version": candidate_version,
                "event": "approval_queued",
                "reason_pt_br": "Escalada de permissões enfileirada; versão ativa preservada.",
                "duration_ms": 0,
                "peak_rss_mb": 0,
                "sha256": package_sha256,
                "approval_id": approval_id,
                "source": source,
            }
        )
        return record

    def list_approvals(self, *, status: str | None = None) -> dict[str, Any]:
        items = self.store.read_approvals()
        if status:
            items = [item for item in items if item.get("status") == status]
        items = sorted(items, key=lambda item: str(item.get("created_at") or ""), reverse=True)
        return {"ok": True, "approvals": items, "count": len(items)}

    def _find_approval(self, approval_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        cleaned = (approval_id or "").strip()
        approvals = self.store.read_approvals()
        found = next((item for item in approvals if item.get("approval_id") == cleaned), None)
        if found is None:
            raise SupervisorError("aprovacao_ausente", "aprovação não encontrada.", status_code=404)
        return approvals, found

    def approve_escalation(
        self,
        approval_id: str,
        *,
        confirmed: bool,
        expected_sha256: str,
        test_mode: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if not confirmed:
                raise SupervisorError(
                    "confirmacao_obrigatoria",
                    "aprovação exige confirmed=true após revisão humana.",
                    status_code=400,
                )
            expected = (expected_sha256 or "").strip().casefold()
            if len(expected) != 64:
                raise SupervisorError(
                    "sha256_invalido",
                    "expected_sha256 deve ter 64 caracteres hexadecimais.",
                    status_code=400,
                )
            approvals, item = self._find_approval(approval_id)
            if item.get("status") != "pending":
                raise SupervisorError(
                    "aprovacao_decidida",
                    "esta solicitação já foi decidida.",
                    status_code=409,
                )
            app_id = str(item["app_id"])
            stored_sha = str(item.get("package_sha256") or "").casefold()
            if stored_sha != expected:
                raise SupervisorError(
                    "sha256_divergente",
                    "SHA-256 informado diverge do pacote pendente.",
                    status_code=409,
                )
            current_active = self.store.read_pointer(app_id, "active.json")
            if current_active != item.get("active_version"):
                raise SupervisorError(
                    "estado_alterado",
                    "a versão ativa mudou desde o pedido; revise a escalada novamente.",
                    status_code=409,
                )
            spec_payload = item.get("candidate_spec")
            if not isinstance(spec_payload, dict):
                raise SupervisorError("spec_invalida", "spec candidata ausente na fila.")
            spec = YBYSpec.model_validate(spec_payload)
            new_perms = resolve_permissions(spec)
            if current_active:
                old_snap = self.store.load_snapshot(app_id, current_active)
                diff = diff_permissions(old_snap["permissions"], new_perms)
                stored_diff = item.get("diff_permissions") or {}
                if list(diff.changes) != list(stored_diff.get("changes") or []):
                    raise SupervisorError(
                        "diff_alterado",
                        "o diff de permissões mudou em relação à versão ativa atual.",
                        status_code=409,
                    )
            staging = self.store.staging_path(str(item["approval_id"]))
            wasm_bytes = None
            wasm_path = staging / "plugin.wasm"
            source = str(item.get("source") or "deploy")
            envelope_path = staging / "envelope.txt"
            deploy_sha = stored_sha
            if source == "share_import":
                if not envelope_path.is_file():
                    raise SupervisorError(
                        "envelope_ausente",
                        "envelope de share em staging não encontrado.",
                        status_code=409,
                    )
                from src.yby_machine.share import inspect_share, install_share

                inspected = inspect_share(envelope_path.read_text(encoding="utf-8"))
                if not inspected.ok or (inspected.sha256 or "").casefold() != stored_sha:
                    raise SupervisorError(
                        "sha256_divergente",
                        "SHA-256 do envelope em staging diverge do pedido.",
                        status_code=409,
                    )
                installed = install_share(
                    envelope_path.read_text(encoding="utf-8"),
                    approve_escalation=True,
                )
                if not installed.ok:
                    raise SupervisorError(
                        "share_install_falhou",
                        installed.message,
                        status_code=409,
                    )
                if wasm_path.is_file():
                    wasm_bytes = wasm_path.read_bytes()
                    deploy_sha = hashlib.sha256(wasm_bytes).hexdigest()
                else:
                    deploy_sha = hashlib.sha256(spec.model_dump_json().encode("utf-8")).hexdigest()
            elif wasm_path.is_file():
                wasm_bytes = wasm_path.read_bytes()
                actual = hashlib.sha256(wasm_bytes).hexdigest()
                if actual != stored_sha:
                    raise SupervisorError(
                        "sha256_divergente",
                        "SHA-256 do artefato em staging diverge do pedido.",
                        status_code=409,
                    )
            elif new_perms.execution.allow_wasm:
                raise SupervisorError(
                    "wasm_ausente",
                    "plugin.wasm em staging não encontrado.",
                    status_code=409,
                )
            else:
                actual = hashlib.sha256(spec.model_dump_json().encode("utf-8")).hexdigest()
                if actual != stored_sha:
                    raise SupervisorError(
                        "sha256_divergente",
                        "SHA-256 da spec candidata diverge do pedido.",
                        status_code=409,
                    )

            result = self._deploy(
                app_id,
                spec,
                version_id=str(item.get("candidate_version") or "") or None,
                wasm_bytes=wasm_bytes,
                sha256=deploy_sha,
                approve_escalation=True,
                backend=None,
                test_mode=test_mode,
                queue_approval_on_escalation=False,
            )
            from src.supervisor.store import utc_now

            item["status"] = "approved"
            item["decided_at"] = utc_now()
            item["decision_note"] = "aprovado pelo operador"
            self.store.write_approvals(approvals)
            self.store.clear_staging(str(item["approval_id"]))
            self._publish(
                {
                    "app_id": app_id,
                    "from_version": current_active,
                    "to_version": result.get("active"),
                    "event": "approval_approved",
                    "reason_pt_br": "Escalada aprovada; deploy passou pelo canary.",
                    "duration_ms": 0,
                    "peak_rss_mb": 0,
                    "sha256": stored_sha,
                    "approval_id": item["approval_id"],
                }
            )
            return {"ok": True, "approval": item, "deploy": result}

    def reject_approval(self, approval_id: str, *, reason: str | None = None) -> dict[str, Any]:
        with self._lock:
            approvals, item = self._find_approval(approval_id)
            if item.get("status") != "pending":
                raise SupervisorError(
                    "aprovacao_decidida",
                    "esta solicitação já foi decidida.",
                    status_code=409,
                )
            from src.supervisor.store import utc_now

            note = (reason or "").strip() or "rejeitado pelo operador"
            item["status"] = "rejected"
            item["decided_at"] = utc_now()
            item["decision_note"] = note
            self.store.write_approvals(approvals)
            self.store.clear_staging(str(item["approval_id"]))
            self._publish(
                {
                    "app_id": item.get("app_id"),
                    "from_version": item.get("active_version"),
                    "to_version": item.get("candidate_version"),
                    "event": "approval_rejected",
                    "reason_pt_br": f"Escalada rejeitada. {note}",
                    "duration_ms": 0,
                    "peak_rss_mb": 0,
                    "sha256": item.get("package_sha256") or "",
                    "approval_id": item["approval_id"],
                }
            )
            return {"ok": True, "approval": item}

    def list_events(
        self,
        *,
        limit: int = 100,
        event_type: str | None = None,
        app_id: str | None = None,
    ) -> dict[str, Any]:
        cap = max(1, min(int(limit), 200))
        wanted = _event_filter_names(event_type)
        events = self.store.recent_events(app_id=app_id, limit=400)
        if wanted is not None:
            events = [item for item in events if str(item.get("event") or "") in wanted]
        return {"ok": True, "events": events[:cap], "limit": cap}

    def _skill(self, skill_id: str, *, success: bool) -> None:
        try:
            record_skill_outcome(skill_id, success=success)
        except Exception:
            return


_EVENT_FILTERS = {
    "rollback": {"rollback", "auto_rollback"},
    "quarantine": {"quarantine", "unquarantine"},
    "deploy": {"staging", "promote", "canary"},
    "canary": {"staging", "promote", "canary"},
    "approval": {"approval_queued", "approval_approved", "approval_rejected"},
    "rejection": {"approval_rejected"},
    "security_violation": {"falha_execucao", "quarantine"},
}


def _event_filter_names(event_type: str | None) -> set[str] | None:
    raw = (event_type or "").strip()
    if not raw:
        return None
    if raw in _EVENT_FILTERS:
        return set(_EVENT_FILTERS[raw])
    return {raw}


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
