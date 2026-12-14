"""Validação hub-side do envelope de intenção do enxame.

Espelha `schemas/swarm_intent.schema.json`. Não publica MQTT, não chama modelo
e não entra no caminho do `ask`.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TOPIC_SWARM_INTENT_PREFIX = "yby/swarm/intent/"

NODE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")

SwarmIntentName = Literal[
    "capture_context",
    "capture_audio",
    "capture_vision",
    "publish_telemetry",
    "display_status",
    "lora_relay",
    "ble_advertise",
    "confirm_action",
    "power_sleep",
    "route_intent",
]
SwarmTransport = Literal["mqtt", "ble", "lora"]

TRANSPORT_MAX_BYTES: dict[str, int] = {
    "mqtt": 1024,
    "ble": 180,
    "lora": 220,
}

_SCALAR = (str, int, float, bool, type(None))


def swarm_intent_topic(node_id: str) -> str:
    """Tópico MQTT canônico `yby/swarm/intent/<node_id>`."""
    if not NODE_ID_RE.fullmatch(node_id):
        raise ValueError("node_id inválido para tópico do enxame")
    return f"{TOPIC_SWARM_INTENT_PREFIX}{node_id}"


class SwarmIntent(BaseModel):
    """Envelope rígido. Campos extras, tipos aninhados e teto de bytes falham fechado."""

    model_config = ConfigDict(extra="forbid")

    sensor: str = Field(..., min_length=2, max_length=63)
    confidence: float = Field(..., ge=0.0, le=1.0)
    intent: SwarmIntentName
    args: dict[str, Any]
    execution_node: str = Field(..., min_length=2, max_length=63)
    transport: SwarmTransport

    @field_validator("sensor", "execution_node")
    @classmethod
    def _node_id(cls, value: str) -> str:
        if not NODE_ID_RE.fullmatch(value):
            raise ValueError("identificador de nó deve ser [a-z0-9][a-z0-9-]{1,62}")
        return value

    @field_validator("confidence")
    @classmethod
    def _finite_confidence(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("confidence deve ser finita")
        return value

    @field_validator("args")
    @classmethod
    def _flat_args(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(value) > 8:
            raise ValueError("args aceita no máximo 8 propriedades")
        for key, item in value.items():
            if not isinstance(key, str) or not key or len(key) > 32:
                raise ValueError("chave de args inválida")
            if not isinstance(item, _SCALAR):
                raise ValueError("args aceita só string, número, boolean ou null")
            if isinstance(item, float) and not math.isfinite(item):
                raise ValueError("número de args deve ser finito")
            if isinstance(item, str) and len(item) > 64:
                raise ValueError("string de args excede 64 caracteres")
        return value

    @model_validator(mode="after")
    def _serialized_budget(self) -> SwarmIntent:
        payload = json.dumps(self.model_dump(), separators=(",", ":"), ensure_ascii=False)
        limit = TRANSPORT_MAX_BYTES[self.transport]
        if len(payload.encode("utf-8")) > limit:
            raise ValueError(f"envelope excede {limit} bytes no transporte {self.transport}")
        return self
