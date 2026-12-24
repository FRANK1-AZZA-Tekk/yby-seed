"""Executor Wasm isolado em subprocesso, regido pelo contrato permissions."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Protocol

from src.yby_machine.permissions import MicroAppPermissions
from src.yby_machine.wasm_policy import (
    MAX_PAYLOAD_BYTES,
    RSS_MARGIN_MB_DEFAULT,
    WASM_MAX_BYTES_DEFAULT,
    WasmPolicyError,
    build_extism_manifest,
    enforce_quota,
    host_functions_for,
    max_pages_from_memory_mb,
    prepare_storage,
    sanitized_worker_env,
    verify_wasm_artifact,
)


class WasmRuntimeUnavailableError(RuntimeError):
    """Extism/libextism ausente. Produção falha fechado; não simula execução."""


class WasmRuntimeBackend(Protocol):
    def available(self) -> bool: ...

    def describe(self) -> dict[str, Any]: ...


class ExtismBackend:
    """Adaptador real: manifesto dict + ``extism.Plugin`` (SDK 1.1.x)."""

    def available(self) -> bool:
        try:
            import extism  # noqa: F401
        except Exception:
            return False
        try:
            import extism as sdk

            sdk.extism_version()
        except Exception:
            return False
        return True

    def describe(self) -> dict[str, Any]:
        if not self.available():
            return {"backend": "extism", "available": False}
        import extism as sdk

        return {
            "backend": "extism",
            "available": True,
            "extism_version": sdk.extism_version(),
            "plugin_signature": "(plugin: dict, wasi: bool = False, config=None, functions=[])",
        }


def extism_available() -> bool:
    return ExtismBackend().available()


def _vmrss_mb(pid: int) -> float | None:
    status = Path(f"/proc/{pid}/status")
    if not status.is_file():
        return None
    try:
        for line in status.read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"):
                kb = int(line.split()[1])
                return kb / 1024.0
    except (OSError, ValueError, IndexError):
        return None
    return None


def _kill_worker(proc: subprocess.Popen[str], *, grace_s: float = 0.5) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.send_signal(signal.SIGTERM)
    except OSError:
        return
    deadline = time.monotonic() + grace_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return
        time.sleep(0.05)
    try:
        proc.kill()
    except OSError:
        return
    try:
        proc.wait(timeout=1)
    except subprocess.TimeoutExpired:
        pass


class WasmExecutor:
    """Sobe um worker dedicado; crash nativo não derruba o processo pai."""

    def __init__(
        self,
        *,
        state_dir: Path,
        rss_margin_mb: int = RSS_MARGIN_MB_DEFAULT,
        wasm_max_bytes: int = WASM_MAX_BYTES_DEFAULT,
    ) -> None:
        self.state_dir = state_dir
        self.rss_margin_mb = rss_margin_mb
        self.wasm_max_bytes = wasm_max_bytes
        self._workers: list[subprocess.Popen[str]] = []

    def shutdown(self) -> None:
        for proc in list(self._workers):
            _kill_worker(proc)
        self._workers.clear()

    def execute(
        self,
        *,
        app_id: str,
        permissions: MicroAppPermissions,
        wasm_path: Path | None,
        expected_sha256: str | None,
        function: str = "run",
        input_data: str = "",
        backend: str = "extism",
        test_mode: str | None = None,
    ) -> dict[str, Any]:
        started = time.monotonic()
        if backend == "test" and os.environ.get("YBY_WASM_ALLOW_TEST_BACKEND") != "1":
            raise WasmPolicyError(
                "backend_teste",
                "backend de teste recusado fora do modo explícito de testes.",
            )
        if not permissions.execution.allow_wasm and backend != "probe":
            raise WasmPolicyError(
                "wasm_bloqueado",
                "allow_wasm=false: carregamento do plugin bloqueado antes de abrir o arquivo.",
            )
        if permissions.execution.allow_wasm:
            max_pages_from_memory_mb(permissions.execution.max_memory_mb)
            host_functions_for(permissions)

        sha = None
        if permissions.execution.allow_wasm:
            if wasm_path is None or not expected_sha256:
                raise WasmPolicyError("wasm_ausente", "app com allow_wasm exige plugin.wasm e SHA-256.")
            sha = verify_wasm_artifact(
                wasm_path,
                expected_sha256,
                max_bytes=self.wasm_max_bytes,
            )

        if backend == "extism" and permissions.execution.allow_wasm and not extism_available():
            raise WasmRuntimeUnavailableError(
                "Runtime Extism/libextism indisponível. Instale o extra opcional: "
                "pip install -r requirements-wasm.txt"
            )

        ephemeral = tempfile.TemporaryDirectory(prefix="yby-wasm-")
        try:
            storage = prepare_storage(
                permissions,
                app_id=app_id,
                state_dir=self.state_dir,
                ephemeral_dir=Path(ephemeral.name),
            )
            if storage.get("path"):
                enforce_quota(Path(str(storage["path"])), permissions.storage.max_kb)

            manifest = None
            if permissions.execution.allow_wasm and wasm_path is not None and sha:
                manifest = build_extism_manifest(
                    wasm_path=wasm_path,
                    sha256=sha,
                    permissions=permissions,
                    allowed_paths=storage.get("allowed_paths") or {},
                )

            request = {
                "backend": backend,
                "test_mode": test_mode,
                "function": function,
                "input": input_data,
                "manifest": manifest,
                "permissions": permissions.model_dump(mode="json"),
                "storage": storage,
                "host_functions": host_functions_for(permissions)
                if permissions.execution.allow_wasm
                else [],
                "max_loop_steps": permissions.execution.max_loop_steps,
                "max_kb": permissions.storage.max_kb,
                "wasi": False,
            }
            result = self._run_worker(
                request,
                timeout_ms=permissions.execution.timeout_ms,
                max_memory_mb=permissions.execution.max_memory_mb,
            )
            if storage.get("path"):
                enforce_quota(Path(str(storage["path"])), permissions.storage.max_kb)
            result["duration_ms"] = int((time.monotonic() - started) * 1000)
            result["sha256"] = sha
            result["manifest"] = manifest
            return result
        finally:
            ephemeral.cleanup()

    def _run_worker(
        self,
        request: dict[str, Any],
        *,
        timeout_ms: int,
        max_memory_mb: int,
    ) -> dict[str, Any]:
        payload = json.dumps(request, ensure_ascii=False)
        if len(payload.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise WasmPolicyError("ipc_frame", "frame IPC excede 1 MB.")

        env = sanitized_worker_env()
        repo_root = str(Path(__file__).resolve().parents[2])
        env["PYTHONPATH"] = repo_root
        proc = subprocess.Popen(
            [sys.executable, "-m", "src.yby_machine.wasm_worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            cwd=repo_root,
        )
        self._workers.append(proc)
        peak = 0.0
        deadline = time.monotonic() + (timeout_ms / 1000.0)
        limit_mb = max_memory_mb + self.rss_margin_mb
        stdout = ""
        stderr = ""
        try:
            assert proc.stdin is not None
            try:
                proc.stdin.write(payload + "\n")
                proc.stdin.close()
            except OSError as exc:
                _kill_worker(proc)
                raise WasmPolicyError("worker_ipc", f"falha ao enviar pedido ao worker: {exc}") from exc

            while True:
                rss = _vmrss_mb(proc.pid)
                if rss is not None:
                    peak = max(peak, rss)
                    if rss > limit_mb:
                        _kill_worker(proc)
                        raise WasmPolicyError(
                            "memoria_rss",
                            f"worker excedeu VmRSS ({rss:.1f} MB > {limit_mb} MB).",
                        )
                if time.monotonic() > deadline:
                    _kill_worker(proc)
                    raise WasmPolicyError(
                        "timeout",
                        f"timeout_ms={timeout_ms} excedido; worker encerrado com SIGTERM/SIGKILL.",
                    )
                if proc.poll() is not None:
                    break
                time.sleep(0.02)

            stdout = proc.stdout.read() if proc.stdout is not None else ""
            stderr = proc.stderr.read() if proc.stderr is not None else ""
        finally:
            if proc.poll() is None:
                _kill_worker(proc)
            if proc in self._workers:
                self._workers.remove(proc)
        if len(stdout.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise WasmPolicyError("ipc_frame", "resposta do worker excede 1 MB.")
        if proc.returncode not in (0, None) and not stdout.strip():
            raise WasmPolicyError(
                "worker_crash",
                f"worker encerrou com código {proc.returncode}: {stderr.strip()[:240]}",
            )
        try:
            data = json.loads(stdout.strip().splitlines()[-1])
        except (json.JSONDecodeError, IndexError) as exc:
            raise WasmPolicyError(
                "worker_resposta",
                f"resposta IPC inválida do worker (código {proc.returncode}).",
            ) from exc
        if not isinstance(data, dict):
            raise WasmPolicyError("worker_resposta", "resposta do worker deve ser objeto JSON.")
        data["peak_rss_mb"] = round(peak, 3)
        data["worker_returncode"] = proc.returncode
        if not data.get("ok"):
            raise WasmPolicyError(
                str(data.get("code") or "worker_erro"),
                str(data.get("message") or "falha no worker Wasm"),
            )
        return data
