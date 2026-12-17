"""Schemas do Agent Feed (cards vivos + ações em 1 toque)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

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


# Campos que a ponte MQTT propose NUNCA aceita (descarta + registra).
FEED_PROPOSE_FORBIDDEN_FIELDS: frozenset[str] = frozenset(
    {"approve", "approved", "requires_approval", "status"}
)
FEED_PROPOSE_MAX_BYTES = 2048


class FeedProposeIn(_StrictModel):
    """Proposta MQTT → card pendente. Sem status/aprovação no payload."""

    category: FeedCategory
    summary: str = Field(..., min_length=1, max_length=500)
    action_payload: dict[str, Any] = Field(default_factory=dict)
