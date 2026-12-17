"""R2.2 — publicação MQTT de saída (projeção + pendentes; broker falho não quebra)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.feed.schemas import FeedItemCreate
from src.yby.feed.service import (
    FEED_MQTT_CARD_PREFIX,
    FEED_MQTT_PENDING_TOPIC,
    FeedService,
    is_allowed_feed_publish_topic,
)
from src.yby.feed.store import FeedStore


class _FailingMqttBus:
    async def publish(
        self,
        topic: str,
        payload: str,
        *,
        qos: int = 1,
        retain: bool = False,
    ) -> None:
        raise OSError("broker indisponível")


def test_allowlist_feed_publish_topics() -> None:
    assert is_allowed_feed_publish_topic(f"{FEED_MQTT_CARD_PREFIX}/abc")
    assert is_allowed_feed_publish_topic(FEED_MQTT_PENDING_TOPIC)
    assert not is_allowed_feed_publish_topic("yby/feed/nodes/twatch/actions")
    assert not is_allowed_feed_publish_topic("yby/other/card/1")
    assert not is_allowed_feed_publish_topic(f"{FEED_MQTT_CARD_PREFIX}/")


@pytest.mark.asyncio
async def test_create_publishes_compact_card_and_pending(tmp_path: Path) -> None:
    bus = InMemoryMqttBus()
    service = FeedService(store=FeedStore(tmp_path / "feed.sqlite3"), mqtt_bus=bus)
    await service.ensure_ready()
    item = await service.create_item(
        FeedItemCreate(
            source_node="pc-hub",
            category="agent_suggestion",
            summary="Timer 600 s",
            status="pending",
            action_payload={"action": "noop"},
        )
    )
    card_topics = [m for m in bus.messages if m.topic == f"{FEED_MQTT_CARD_PREFIX}/{item.id}"]
    assert card_topics
    payload = json.loads(card_topics[-1].payload)
    assert payload["id"] == item.id
    assert payload["st"] == "pending"
    assert "action_payload" not in payload

    pending = [m for m in bus.messages if m.topic == FEED_MQTT_PENDING_TOPIC]
    assert pending
    summary = json.loads(pending[-1].payload)
    assert item.id in summary["ids"]
    assert summary["count"] >= 1


@pytest.mark.asyncio
async def test_broker_failure_does_not_break_create(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "feed-fail.sqlite3"),
        mqtt_bus=_FailingMqttBus(),  # type: ignore[arg-type]
    )
    await service.ensure_ready()
    item = await service.create_item(
        FeedItemCreate(
            source_node="pc-hub",
            category="alert",
            summary="ainda persiste",
            status="pending",
            action_payload={"action": "noop"},
        )
    )
    assert item.id
    stored = await service.get_item(item.id)
    assert stored.summary == "ainda persiste"
