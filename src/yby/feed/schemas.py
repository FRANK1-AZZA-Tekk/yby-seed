"""Contrato compacto do YBY Agent Feed (hub → nós embarcados, MQTT local).

O firmware LVGL fica no `yby-watch` (D16). Este módulo é o SoT do payload
que o Mosquitto local carrega. Nenhuma chamada HTTP externa.
"""

from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FEED_CARD_MAX_BYTES = 512
FEED_RING_CAPACITY = 5
DECK_COLUMN_LIMIT = 4

TOPIC_FEED_BROADCAST = "yby/feed/broadcast"

NODE_TWATCH = "twatch-s3"
NODE_YBYDECK = "ybydeck"
DECK_STATUS_NODES = ("pc-hub", "xiaomi-12", "twatch-s3", "yby-glass")
WEARABLE_NODES = (NODE_TWATCH, NODE_YBYDECK)

FeedCategory = Literal["suggestion", "alert", "info"]
FeedSource = Literal["pc-hub", "xiaomi-12", "twatch-s3", "yby-glass", "ybydeck"]
FeedDecisionName = Literal["approve", "dismiss"]

_NODE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_NODE_BODY = r"[a-z0-9][a-z0-9-]{0,31}"
_ACTIONS_TOPIC_RE = re.compile(rf"^yby/feed/nodes/({_NODE_BODY})/actions$")
_TELEMETRY_TOPIC_RE = re.compile(rf"^yby/telemetry/({_NODE_BODY})$")


class FeedError(ValueError):
    """Erro de contrato do feed (payload, tópico ou fila)."""


class FeedPayloadError(FeedError):
    """Card acima de 512 bytes ou JSON inválido."""


class FeedTopicError(FeedError):
    """Tópico MQTT ou `node_id` fora do padrão local."""


def require_node_id(node_id: str) -> str:
    if not _NODE_RE.fullmatch(node_id):
        raise FeedTopicError(f"node_id inválido: {node_id!r}")
    return node_id


def feed_cards_topic(node_id: str) -> str:
    return f"yby/feed/nodes/{require_node_id(node_id)}/cards"


def feed_actions_topic(node_id: str) -> str:
    return f"yby/feed/nodes/{require_node_id(node_id)}/actions"


def feed_telemetry_topic(node_id: str) -> str:
    return f"yby/telemetry/{require_node_id(node_id)}"


def node_id_from_actions_topic(topic: str) -> str:
    match = _ACTIONS_TOPIC_RE.fullmatch(topic)
    if match is None:
        raise FeedTopicError(f"tópico de ação inválido: {topic!r}")
    return match.group(1)


def node_id_from_telemetry_topic(topic: str) -> str:
    match = _TELEMETRY_TOPIC_RE.fullmatch(topic)
    if match is None:
        raise FeedTopicError(f"tópico de telemetria inválido: {topic!r}")
    return match.group(1)


def card_wants_haptic(cat: FeedCategory) -> bool:
    """Pulso curto no DRV2605 só para alerta ou sugestão (regra do relógio)."""

    return cat in {"alert", "suggestion"}


def mqtt_backoff_ms(attempt: int, *, base_ms: int = 1000, cap_ms: int = 30_000) -> int:
    """Atraso da próxima tentativa. Quem chama agenda; esta função não bloqueia."""

    if attempt < 0:
        raise FeedError("attempt negativo")
    if base_ms < 1 or cap_ms < base_ms:
        raise FeedError("backoff inválido")
    shift = min(attempt, 8)
    return min(cap_ms, base_ms * (2**shift))


class FeedCard(BaseModel):
    """Um card vivo. JSON compacto obrigatoriamente ≤ 512 bytes UTF-8."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    src: FeedSource
    cat: FeedCategory
    title: str = Field(min_length=1, max_length=48)
    body: str = Field(min_length=1, max_length=160)
    act_ok: FeedDecisionName = "approve"
    act_no: FeedDecisionName = "dismiss"
    ttl: int = Field(default=300, ge=1, le=86_400)

    def compact_json(self) -> str:
        raw = json.dumps(
            self.model_dump(mode="json"),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        size = len(raw.encode("utf-8"))
        if size > FEED_CARD_MAX_BYTES:
            raise FeedPayloadError(
                f"card {self.id} tem {size} bytes; teto {FEED_CARD_MAX_BYTES}"
            )
        return raw


class FeedDecision(BaseModel):
    """Toque APROVAR/DISPENSAR publicado pelo nó."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    decision: FeedDecisionName
    node: str = Field(min_length=1, max_length=32)

    def compact_json(self) -> str:
        return json.dumps(
            self.model_dump(mode="json"),
            ensure_ascii=False,
            separators=(",", ":"),
        )


def example_card() -> FeedCard:
    """Card de referência do contrato (backup do vault)."""

    return FeedCard(
        id="card_01",
        src="pc-hub",
        cat="suggestion",
        title="Backup Vault",
        body="Sincronizar 12 notas no pgvector?",
        act_ok="approve",
        act_no="dismiss",
        ttl=300,
    )


class FeedTelemetry(BaseModel):
    """Presença do nó. O identificador vai no tópico, não no corpo."""

    model_config = ConfigDict(extra="forbid")

    online: bool

    def compact_json(self) -> str:
        return json.dumps(
            self.model_dump(mode="json"),
            separators=(",", ":"),
        )
