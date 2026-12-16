"""Publica cards e aplica decisões MQTT. O broker é sempre o Mosquitto local."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from src.yby.audio.mqtt_bus import MqttPublisher
from src.yby.feed.ring import FeedRing
from src.yby.feed.schemas import (
    DECK_STATUS_NODES,
    TOPIC_FEED_BROADCAST,
    FeedCard,
    FeedDecision,
    FeedTelemetry,
    FeedTopicError,
    card_wants_haptic,
    feed_actions_topic,
    feed_cards_topic,
    feed_telemetry_topic,
    node_id_from_actions_topic,
    node_id_from_telemetry_topic,
    require_node_id,
)


@dataclass(frozen=True)
class PublishedFeed:
    topic: str
    payload: str
    nbytes: int
    haptic: bool
    ring_len: int
    broadcast: bool


@dataclass(frozen=True)
class AppliedDecision:
    decision: FeedDecision
    topic: str
    applied: bool


class FeedHub:
    """Fila por nó + publicação QoS 1. Testes injetam `InMemoryMqttBus`."""

    def __init__(
        self,
        bus: MqttPublisher,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.bus = bus
        self._clock = clock
        self.rings: dict[str, FeedRing] = {}
        self.presence: dict[str, bool] = {name: False for name in DECK_STATUS_NODES}
        self.decisions: list[AppliedDecision] = []

    def ring_for(self, node_id: str) -> FeedRing:
        key = require_node_id(node_id)
        ring = self.rings.get(key)
        if ring is None:
            ring = FeedRing(clock=self._clock)
            self.rings[key] = ring
        return ring

    async def publish_card(
        self,
        card: FeedCard,
        node_id: str,
        *,
        broadcast: bool = False,
    ) -> PublishedFeed:
        payload = card.compact_json()
        topic = feed_cards_topic(node_id)
        ring = self.ring_for(node_id)
        ring.push(card)
        await self.bus.publish(topic, payload, qos=1, retain=False)
        if broadcast:
            await self.bus.publish(TOPIC_FEED_BROADCAST, payload, qos=1, retain=False)
        return PublishedFeed(
            topic=topic,
            payload=payload,
            nbytes=len(payload.encode("utf-8")),
            haptic=card_wants_haptic(card.cat),
            ring_len=len(ring.cards),
            broadcast=broadcast,
        )

    def ingest_action_payload(self, topic: str, payload: str) -> AppliedDecision:
        node_id = node_id_from_actions_topic(topic)
        try:
            decision = FeedDecision.model_validate_json(payload)
        except Exception as exc:
            raise FeedTopicError(f"ação inválida: {exc}") from exc
        if decision.node != node_id:
            raise FeedTopicError("node do payload difere do tópico")
        applied = self.ring_for(node_id).resolve(decision.id)
        record = AppliedDecision(decision=decision, topic=topic, applied=applied)
        self.decisions.append(record)
        return record

    def ingest_telemetry_payload(self, topic: str, payload: str) -> str:
        node_id = node_id_from_telemetry_topic(topic)
        try:
            body = FeedTelemetry.model_validate_json(payload)
        except Exception as exc:
            raise FeedTopicError(f"telemetria inválida: {exc}") from exc
        self.presence[node_id] = body.online
        return node_id

    async def publish_decision(self, decision: FeedDecision) -> str:
        """Caminho do simulador: o nó publica a decisão no tópico de ações."""

        topic = feed_actions_topic(decision.node)
        await self.bus.publish(topic, decision.compact_json(), qos=1, retain=False)
        return topic

    async def publish_telemetry(self, node_id: str, *, online: bool) -> str:
        topic = feed_telemetry_topic(node_id)
        payload = FeedTelemetry(online=online).compact_json()
        await self.bus.publish(topic, payload, qos=1, retain=True)
        self.presence[require_node_id(node_id)] = online
        return topic
