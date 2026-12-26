"""Worker isolado do runtime Wasm. Comunicação: uma linha JSON em stdin/stdout."""

from __future__ import annotations

import json
import os
import resource
import sys
import time
from pathlib import Path
from typing import Any

from src.yby_machine.permissions import MicroAppPermissions
from src.yby_machine.wasm_policy import (
    MAX_PAYLOAD_BYTES,
    WasmPolicyError,
    enforce_quota,
    host_functions_for,
    safe_join,
)


def _reply(payload: dict[str, Any]) -> None:
    raw = json.dumps(payload, ensure_ascii=False)
    if len(raw.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raw = json.dumps(
            {"ok": False, "code": "ipc_frame", "message": "resposta excede 1 MB"},
            ensure_ascii=False,
        )
    sys.stdout.write(raw + "\n")
    sys.stdout.flush()


def _apply_rlimits(max_kb: int) -> None:
    # Não usar RLIMIT_AS: Wasmtime reserva VA larga e geraria falso OOM.
    if max_kb > 0:
        bytes_limit = max(max_kb, 1) * 1024
        try:
            resource.setrlimit(resource.RLIMIT_FSIZE, (bytes_limit, bytes_limit))
        except (ValueError, OSError):
            pass


def _host_step(counter: dict[str, int], limit: int) -> None:
    counter["steps"] += 1
    if counter["steps"] > limit:
        raise WasmPolicyError(
            "max_loop_steps",
            f"max_loop_steps={limit} excedido durante a invocação.",
        )


def _run_test_backend(request: dict[str, Any]) -> dict[str, Any]:
    if os.environ.get("YBY_WASM_ALLOW_TEST_BACKEND") != "1":
        raise WasmPolicyError(
            "backend_teste",
            "backend de teste recusado fora do modo explícito de testes.",
        )
    mode = str(request.get("test_mode") or "ok")
    limit = int(request.get("max_loop_steps") or 8)
    counter = {"steps": 0}
    if mode == "sleep":
        raw_sleep = request.get("input") or request.get("sleep_s") or 30
        time.sleep(float(raw_sleep))
    elif mode == "loop":
        while True:
            _host_step(counter, limit)
            time.sleep(0.01)
    elif mode == "crash":
        os._exit(97)
    elif mode == "env":
        keys = sorted(os.environ)
        return {"ok": True, "output": keys, "steps": 1}
    elif mode == "write":
        storage = request.get("storage") or {}
        root = storage.get("path")
        if not root or storage.get("readonly"):
            raise WasmPolicyError("storage_readonly", "escrita bloqueada neste escopo de storage.")
        rel = str((request.get("input") or "nota.txt"))
        target = safe_join(Path(str(root)), rel)
        target.write_text("ok", encoding="utf-8")
        enforce_quota(Path(str(root)), int(request.get("max_kb") or 0))
    elif mode == "steps":
        n = int(request.get("input") or "1")
        for _ in range(n):
            _host_step(counter, limit)
    return {"ok": True, "output": "ok", "steps": counter["steps"] or 1, "backend": "test"}


def _run_extism(request: dict[str, Any]) -> dict[str, Any]:
    try:
        import extism
    except Exception as exc:  # noqa: BLE001
        raise WasmPolicyError(
            "extism_ausente",
            "Runtime Extism/libextism indisponível neste worker.",
        ) from exc

    manifest = request.get("manifest")
    if not isinstance(manifest, dict):
        raise WasmPolicyError("manifesto", "manifesto Extism ausente.")
    hosts = manifest.get("allowed_hosts")
    if hosts is None or any(h == "*" for h in hosts):
        raise WasmPolicyError("rede_bloqueada", "allowed_hosts deve ser lista explícita sem curinga.")

    perms = MicroAppPermissions.model_validate(request.get("permissions") or {})
    allowed_fns = set(host_functions_for(perms))
    counter = {"steps": 0}
    limit = int(request.get("max_loop_steps") or perms.execution.max_loop_steps)
    functions = []

    def _make(name: str):
        def _fn(text: str) -> str:
            _host_step(counter, limit)
            if name not in allowed_fns:
                raise WasmPolicyError("capability", f"host function não autorizada: {name}")
            return "ok"

        _fn.__annotations__ = {"text": str, "return": str}
        _fn.__name__ = name
        return extism.host_fn(name)(_fn)

    for name in sorted(allowed_fns):
        functions.append(_make(name))

    plugin = extism.Plugin(manifest, wasi=False, functions=functions)
    _host_step(counter, limit)
    output = plugin.call(str(request.get("function") or "run"), str(request.get("input") or ""))
    if isinstance(output, bytes):
        text = output.decode("utf-8", errors="replace")
    else:
        text = str(output)
    return {
        "ok": True,
        "output": text,
        "steps": counter["steps"],
        "backend": "extism",
        "extism_version": extism.extism_version(),
    }


def main() -> int:
    raw = sys.stdin.readline()
    if not raw:
        _reply({"ok": False, "code": "ipc_vazio", "message": "pedido IPC vazio"})
        return 2
    if len(raw.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        _reply({"ok": False, "code": "ipc_frame", "message": "frame IPC excede 1 MB"})
        return 2
    try:
        request = json.loads(raw)
        if not isinstance(request, dict):
            raise WasmPolicyError("ipc_json", "pedido IPC deve ser objeto JSON")
        _apply_rlimits(int(request.get("max_kb") or 0))
        backend = str(request.get("backend") or "extism")
        if backend == "probe":
            result = {"ok": True, "output": "probe", "steps": 1, "backend": "probe"}
        elif backend == "test":
            result = _run_test_backend(request)
        elif backend == "extism":
            result = _run_extism(request)
        else:
            raise WasmPolicyError("backend", f"backend desconhecido: {backend}")
        _reply(result)
        return 0
    except WasmPolicyError as exc:
        _reply({"ok": False, "code": exc.code, "message": exc.message})
        return 1
    except Exception as exc:  # noqa: BLE001
        _reply({"ok": False, "code": "worker_excecao", "message": f"falha controlada no worker: {exc}"})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
