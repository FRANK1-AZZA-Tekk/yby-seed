"""Layout imutável do supervisor: escrita atômica, retenção e audit log JSONL."""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.skills.crystallize import sanitize_text

APP_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$")
VERSION_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
EVENT_LOG_MAX_BYTES = 5 * 1024 * 1024
DEFAULT_RETENTION = 5

STATES = (
    "IDLE",
    "STAGING",
    "CANARY",
    "ACTIVE",
    "DEGRADED",
    "ROLLING_BACK",
    "QUARANTINED",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_state_dir() -> Path:
    raw = os.environ.get("YBY_STATE_DIR", "").strip()
    if raw:
        return Path(raw)
    return Path("data") / "yby-state"


def validate_app_id(app_id: str) -> str:
    cleaned = (app_id or "").strip()
    if not APP_ID_RE.match(cleaned):
        raise ValueError("app_id inválido")
    return cleaned


def validate_version_id(version_id: str) -> str:
    cleaned = (version_id or "").strip()
    if not VERSION_ID_RE.match(cleaned):
        raise ValueError("version_id inválido")
    return cleaned


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    raw = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    atomic_write_bytes(path, raw.encode("utf-8"))


def read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"JSON inválido em {path}")
    return data


def _sanitize_event(event: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, value in event.items():
        if isinstance(value, str):
            cleaned[key] = sanitize_text(value)
        else:
            cleaned[key] = value
    return cleaned


class SupervisorStore:
    """Persistência local em `<YBY_STATE_DIR>/supervisor/`."""

    def __init__(
        self,
        state_dir: Path | None = None,
        *,
        retention: int = DEFAULT_RETENTION,
        event_max_bytes: int = EVENT_LOG_MAX_BYTES,
    ) -> None:
        self.state_dir = Path(state_dir) if state_dir is not None else default_state_dir()
        self.root = self.state_dir / "supervisor"
        self.apps_dir = self.root / "apps"
        self.events_path = self.root / "events.jsonl"
        self.approvals_path = self.root / "pending_approvals.json"
        self.staging_dir = self.root / "pending_staging"
        self.retention = max(1, int(retention))
        self.event_max_bytes = event_max_bytes
        self.root.mkdir(parents=True, exist_ok=True)
        self.apps_dir.mkdir(parents=True, exist_ok=True)
        self.staging_dir.mkdir(parents=True, exist_ok=True)

    def read_approvals(self) -> list[dict[str, Any]]:
        data = read_json(self.approvals_path)
        if data is None:
            return []
        items = data.get("approvals")
        if not isinstance(items, list):
            return []
        return [item for item in items if isinstance(item, dict)]

    def write_approvals(self, approvals: list[dict[str, Any]]) -> None:
        atomic_write_json(self.approvals_path, {"approvals": approvals})

    def staging_path(self, approval_id: str) -> Path:
        cleaned = "".join(ch for ch in (approval_id or "") if ch.isalnum() or ch in "-_")
        if not cleaned or cleaned != approval_id:
            raise ValueError("approval_id inválido")
        return self.staging_dir / cleaned

    def clear_staging(self, approval_id: str) -> None:
        path = self.staging_path(approval_id)
        if not path.exists():
            return
        for child in sorted(path.rglob("*"), reverse=True):
            if child.is_file() or child.is_symlink():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
        if path.exists():
            path.rmdir()

    def app_dir(self, app_id: str) -> Path:
        return self.apps_dir / validate_app_id(app_id)

    def version_dir(self, app_id: str, version_id: str) -> Path:
        return self.app_dir(app_id) / "versions" / validate_version_id(version_id)

    def ensure_app(self, app_id: str) -> Path:
        path = self.app_dir(app_id)
        (path / "versions").mkdir(parents=True, exist_ok=True)
        (path / "data").mkdir(parents=True, exist_ok=True)
        state_path = path / "state.json"
        if not state_path.is_file():
            self.write_state(
                app_id,
                {
                    "state": "IDLE",
                    "failure_timestamps": [],
                    "restart_attempts": 0,
                    "last_error": None,
                },
            )
        return path

    def write_state(self, app_id: str, state: dict[str, Any]) -> None:
        atomic_write_json(self.app_dir(app_id) / "state.json", state)

    def read_state(self, app_id: str) -> dict[str, Any]:
        data = read_json(self.app_dir(app_id) / "state.json")
        if data is None:
            return {
                "state": "IDLE",
                "failure_timestamps": [],
                "restart_attempts": 0,
                "last_error": None,
            }
        return data

    def write_pointer(self, app_id: str, name: str, version_id: str | None) -> None:
        if name not in {"active.json", "last_known_good.json"}:
            raise ValueError("ponteiro inválido")
        payload = {"version_id": version_id, "updated_at": utc_now()}
        atomic_write_json(self.app_dir(app_id) / name, payload)

    def read_pointer(self, app_id: str, name: str) -> str | None:
        data = read_json(self.app_dir(app_id) / name)
        if not data:
            return None
        version = data.get("version_id")
        return str(version) if version else None

    def write_snapshot(
        self,
        app_id: str,
        version_id: str,
        *,
        spec: dict[str, Any],
        permissions: dict[str, Any],
        sha256: str,
        wasm_bytes: bytes | None = None,
    ) -> Path:
        dest = self.version_dir(app_id, version_id)
        dest.mkdir(parents=True, exist_ok=True)
        atomic_write_json(dest / "spec.json", spec)
        atomic_write_json(dest / "permissions.json", permissions)
        if wasm_bytes is not None:
            atomic_write_bytes(dest / "plugin.wasm", wasm_bytes)
        manifest = {
            "app_id": app_id,
            "version_id": version_id,
            "sha256": sha256,
            "has_wasm": wasm_bytes is not None,
            "created_at": utc_now(),
        }
        atomic_write_json(dest / "manifest.sha256", manifest)
        # arquivo texto simples também, para inspeção humana
        atomic_write_bytes(dest / "manifest.sha256.txt", (sha256 + "\n").encode("utf-8"))
        return dest

    def load_snapshot(self, app_id: str, version_id: str) -> dict[str, Any]:
        dest = self.version_dir(app_id, version_id)
        spec = read_json(dest / "spec.json")
        permissions = read_json(dest / "permissions.json")
        manifest = read_json(dest / "manifest.sha256")
        if spec is None or permissions is None or manifest is None:
            raise FileNotFoundError(f"snapshot incompleto: {app_id}/{version_id}")
        wasm_path = dest / "plugin.wasm"
        return {
            "spec": spec,
            "permissions": permissions,
            "manifest": manifest,
            "wasm_path": wasm_path if wasm_path.is_file() else None,
            "sha256": str(manifest.get("sha256") or ""),
        }

    def list_versions(self, app_id: str) -> list[str]:
        versions = self.app_dir(app_id) / "versions"
        if not versions.is_dir():
            return []
        return sorted(p.name for p in versions.iterdir() if p.is_dir())

    def enforce_retention(self, app_id: str) -> list[str]:
        versions = self.list_versions(app_id)
        active = self.read_pointer(app_id, "active.json")
        good = self.read_pointer(app_id, "last_known_good.json")
        protected = {v for v in (active, good) if v}
        removable = [v for v in versions if v not in protected]
        removed: list[str] = []
        overflow = len(versions) - self.retention
        if overflow <= 0:
            return removed
        for version_id in removable:
            if overflow <= 0:
                break
            target = self.version_dir(app_id, version_id)
            for child in sorted(target.rglob("*"), reverse=True):
                if child.is_file() or child.is_symlink():
                    child.unlink()
                elif child.is_dir():
                    child.rmdir()
            if target.exists():
                target.rmdir()
            removed.append(version_id)
            overflow -= 1
        return removed

    def append_event(self, event: dict[str, Any]) -> dict[str, Any]:
        payload = _sanitize_event(dict(event))
        payload.setdefault("timestamp", utc_now())
        self._rotate_events_if_needed()
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        self.events_path.parent.mkdir(parents=True, exist_ok=True)
        with self.events_path.open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())
        return payload

    def _rotate_events_if_needed(self) -> None:
        if not self.events_path.is_file():
            return
        if self.events_path.stat().st_size < self.event_max_bytes:
            return
        rotated = self.events_path.with_suffix(".jsonl.1")
        os.replace(self.events_path, rotated)

    def recent_events(self, *, app_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        if not self.events_path.is_file():
            return []
        lines = self.events_path.read_text(encoding="utf-8").splitlines()
        events: list[dict[str, Any]] = []
        for line in reversed(lines):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(item, dict):
                continue
            if app_id and item.get("app_id") != app_id:
                continue
            events.append(item)
            if len(events) >= limit:
                break
        return events

    def list_app_ids(self) -> list[str]:
        if not self.apps_dir.is_dir():
            return []
        return sorted(p.name for p in self.apps_dir.iterdir() if p.is_dir())
