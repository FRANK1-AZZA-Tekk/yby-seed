"""Controle de configurações por intenção — alterações auditáveis e reversíveis."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

SafeSettingKey = Literal[
    "offline_strict",
    "model_profile",
    "feed_verbosity",
    "mqtt_node_state",
]

ALLOWED_KEYS: frozenset[str] = frozenset(
    {"offline_strict", "model_profile", "feed_verbosity", "mqtt_node_state"}
)

ALLOWED_MODEL_PROFILES: frozenset[str] = frozenset(
    {
        "local-fast",
        "local-code",
        "hybrid-nonsensitive",
        "yby-fast",
        "yby-code",
        "yby-local",
    }
)

ALLOWED_FEED_VERBOSITY: frozenset[str] = frozenset({"quiet", "normal", "verbose"})

ALLOWED_MQTT_NODES: frozenset[str] = frozenset(
    {"pc-hub", "xiaomi-12", "cybertupa", "twatch-s3", "yby-glass", "moto-edge-30"}
)


class IntentControlError(ValueError):
    """Alteração de setting rejeitada por política local."""


@dataclass(frozen=True)
class SettingChange:
    key: SafeSettingKey
    old_value: Any
    new_value: Any
    timestamp: str
    reason: str


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SystemIntentController:
    """Aplica mudanças operacionais seguras com undo da última alteração."""

    def __init__(
        self,
        *,
        state_path: Path | None = None,
        initial: dict[str, Any] | None = None,
    ) -> None:
        self.state_path = state_path
        self._state: dict[str, Any] = {
            "offline_strict": False,
            "model_profile": "local-fast",
            "feed_verbosity": "normal",
            "mqtt_node_state": {node: "online" for node in sorted(ALLOWED_MQTT_NODES)},
        }
        if initial:
            self._state.update(initial)
        self._history: list[SettingChange] = []
        if self.state_path and self.state_path.exists():
            self._load()

    @property
    def state(self) -> dict[str, Any]:
        return json.loads(json.dumps(self._state))

    def get(self, key: SafeSettingKey) -> Any:
        self._require_key(key)
        return self._state[key]

    def apply(
        self,
        key: SafeSettingKey,
        value: Any,
        *,
        reason: str = "intent",
    ) -> SettingChange:
        self._require_key(key)
        coerced = self._coerce(key, value)
        old = self._state[key]
        if old == coerced:
            return SettingChange(
                key=key,
                old_value=old,
                new_value=coerced,
                timestamp=_utc_now_iso(),
                reason=reason,
            )
        change = SettingChange(
            key=key,
            old_value=old,
            new_value=coerced,
            timestamp=_utc_now_iso(),
            reason=reason,
        )
        self._state[key] = coerced
        self._history.append(change)
        self._persist()
        return change

    def undo_last(self) -> SettingChange:
        if not self._history:
            raise IntentControlError("nenhuma alteração para desfazer")
        last = self._history.pop()
        self._state[last.key] = last.old_value
        self._persist()
        return SettingChange(
            key=last.key,
            old_value=last.new_value,
            new_value=last.old_value,
            timestamp=_utc_now_iso(),
            reason=f"undo:{last.reason}",
        )

    def history(self) -> list[SettingChange]:
        return list(self._history)

    def _require_key(self, key: str) -> None:
        if key not in ALLOWED_KEYS:
            raise IntentControlError(f"chave não permitida: {key}")

    def _coerce(self, key: SafeSettingKey, value: Any) -> Any:
        if key == "offline_strict":
            if isinstance(value, bool):
                return value
            if isinstance(value, str) and value.lower() in {"true", "1", "on", "yes"}:
                return True
            if isinstance(value, str) and value.lower() in {"false", "0", "off", "no"}:
                return False
            raise IntentControlError("offline_strict exige bool")
        if key == "model_profile":
            text = str(value).strip()
            if text not in ALLOWED_MODEL_PROFILES:
                raise IntentControlError(f"model_profile inválido: {text}")
            return text
        if key == "feed_verbosity":
            text = str(value).strip()
            if text not in ALLOWED_FEED_VERBOSITY:
                raise IntentControlError(f"feed_verbosity inválido: {text}")
            return text
        if key == "mqtt_node_state":
            if not isinstance(value, dict):
                raise IntentControlError("mqtt_node_state exige objeto {node: state}")
            merged = dict(self._state.get("mqtt_node_state") or {})
            for node, state in value.items():
                node_s = str(node)
                state_s = str(state)
                if node_s not in ALLOWED_MQTT_NODES:
                    raise IntentControlError(f"nó MQTT desconhecido: {node_s}")
                if state_s not in {"online", "offline", "maintenance"}:
                    raise IntentControlError(f"estado MQTT inválido: {state_s}")
                merged[node_s] = state_s
            return merged
        raise IntentControlError(f"chave não permitida: {key}")

    def _persist(self) -> None:
        if self.state_path is None:
            return
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "state": self._state,
            "history": [
                {
                    "key": c.key,
                    "old_value": c.old_value,
                    "new_value": c.new_value,
                    "timestamp": c.timestamp,
                    "reason": c.reason,
                }
                for c in self._history
            ],
        }
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.state_path)

    def _load(self) -> None:
        assert self.state_path is not None
        data = json.loads(self.state_path.read_text(encoding="utf-8"))
        state = data.get("state")
        if isinstance(state, dict):
            self._state.update(state)
        history = data.get("history") or []
        self._history = []
        if isinstance(history, list):
            for row in history:
                if not isinstance(row, dict):
                    continue
                key = row.get("key")
                if key not in ALLOWED_KEYS:
                    continue
                self._history.append(
                    SettingChange(
                        key=key,  # type: ignore[arg-type]
                        old_value=row.get("old_value"),
                        new_value=row.get("new_value"),
                        timestamp=str(row.get("timestamp") or _utc_now_iso()),
                        reason=str(row.get("reason") or "restored"),
                    )
                )
