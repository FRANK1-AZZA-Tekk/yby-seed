"""Schemas do Agent Feed (cards vivos + ações em 1 toque)."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FeedCategory = Literal["telemetry", "agent_suggestion", "background_task", "alert"]
FeedItemStatus = Literal[
    "pending",
    "running",
    "awaiting_approval",
    "approved",
    "dismissed",
    "done",
    "failed",
    "reverted",
]
SourceNode = Literal[
    "pc-hub",
    "xiaomi-12",
    "cybertupa",
    "twatch-s3",
    "yby-glass",
    "moto-edge-30",
    "system",
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class FeedActionPayload(_StrictModel):
    """Payload estruturado de ação sugerida (HITL em 1 toque)."""

    action: str = Field(..., min_length=1, max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)
    reversible: bool = True
    requires_approval: bool = True


class FeedItemCreate(_StrictModel):
    source_node: SourceNode = "pc-hub"
    category: FeedCategory
    summary: str = Field(..., min_length=1, max_length=500)
    action_payload: dict[str, Any] = Field(default_factory=dict)
    status: FeedItemStatus = "pending"
    topic: str | None = Field(default=None, max_length=200)
    idempotency_key: str | None = Field(default=None, max_length=64)


class FeedItem(_StrictModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp: datetime = Field(default_factory=_utc_now)
    source_node: SourceNode
    category: FeedCategory
    summary: str
    action_payload: dict[str, Any] = Field(default_factory=dict)
    status: FeedItemStatus = "pending"
    topic: str | None = None
    result: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = None

    @field_validator("timestamp", mode="before")
    @classmethod
    def _parse_ts(cls, value: Any) -> Any:
        if isinstance(value, str):
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        return value


class FeedListResponse(_StrictModel):
    items: list[FeedItem]
    total: int


class FeedDecisionResponse(_StrictModel):
    ok: bool
    item: FeedItem
    detail: str


class FeedEventIn(_StrictModel):
    """Evento MQTT/HTTP que materializa um card no Feed."""

    source_node: SourceNode = "pc-hub"
    category: FeedCategory = "agent_suggestion"
    summary: str = Field(..., min_length=1, max_length=500)
    action_payload: dict[str, Any] = Field(default_factory=dict)
    status: FeedItemStatus = "awaiting_approval"
    topic: str | None = None


# Campos que a ponte MQTT propose NUNCA aceita (qualquer nível; normalizados).
FEED_PROPOSE_FORBIDDEN_FIELDS: frozenset[str] = frozenset(
    {"approve", "approved", "requires_approval", "status"}
)
# Formas normalizadas (minúsculas, sem `_`/`-`) + similares.
_FEED_PROPOSE_FORBIDDEN_NORMALIZED: frozenset[str] = frozenset(
    {
        "approve",
        "approved",
        "requiresapproval",
        "status",
        "approval",
        "dismiss",
        "dismissed",
        "decision",
    }
)
FEED_PROPOSE_MAX_BYTES = 2048
FEED_PROPOSE_MAX_DEPTH = 64


class FeedProposeDepthError(ValueError):
    """JSON do propose excede o teto de profundidade do walker."""


def normalize_feed_key(key: str) -> str:
    """Compara chaves sem diferença de caixa e ignorando `_` e `-`."""

    return re.sub(r"[_-]", "", str(key)).lower()


def find_forbidden_feed_keys(
    value: Any,
    *,
    path: str = "$",
    _depth: int = 0,
    max_depth: int = FEED_PROPOSE_MAX_DEPTH,
) -> list[str]:
    """Varre o payload e lista caminhos com chaves de aprovação/estado.

    Levanta `FeedProposeDepthError` se a árvore passar de `max_depth`.
    """

    if _depth > max_depth:
        raise FeedProposeDepthError(
            f"propose rejeitado: profundidade excede {max_depth}"
        )
    hits: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            norm = normalize_feed_key(key)
            child_path = f"{path}.{key}"
            if norm in _FEED_PROPOSE_FORBIDDEN_NORMALIZED:
                hits.append(child_path)
            hits.extend(
                find_forbidden_feed_keys(
                    child, path=child_path, _depth=_depth + 1, max_depth=max_depth
                )
            )
    elif isinstance(value, list):
        for idx, child in enumerate(value):
            hits.extend(
                find_forbidden_feed_keys(
                    child,
                    path=f"{path}[{idx}]",
                    _depth=_depth + 1,
                    max_depth=max_depth,
                )
            )
    return hits


class FeedProposeActionPayload(_StrictModel):
    """Equivalente estrito de FeedActionPayload para propose (sem HITL flags)."""

    action: str = Field(..., min_length=1, max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _forbid_nested_state_keys(self) -> FeedProposeActionPayload:
        hits = find_forbidden_feed_keys(self.params, path="params")
        if hits:
            raise ValueError(
                "propose rejeitado: campos proibidos em params: " + ",".join(hits)
            )
        return self


class FeedProposeIn(_StrictModel):
    """Proposta MQTT → card pendente. Sem status/aprovação no payload."""

    category: FeedCategory
    summary: str = Field(..., min_length=1, max_length=500)
    idempotency_key: str = Field(
        ...,
        min_length=8,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]{8,64}$",
    )
    action_payload: FeedProposeActionPayload
