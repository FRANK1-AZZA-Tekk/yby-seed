"""C7 — corrida de propose com a mesma idempotency_key."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.feed.service import FEED_MQTT_PROPOSE_PREFIX, FeedService
from src.yby.feed.store import FeedStore


@pytest.mark.asyncio
async def test_concurrent_propose_same_key_returns_same_card(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c7-race.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    topic = f"{FEED_MQTT_PROPOSE_PREFIX}/twatch-s3"
    body_a = json.dumps(
        {
            "category": "agent_suggestion",
            "summary": "primeiro",
            "idempotency_key": "c7-race-key-0001",
            "action_payload": {"action": "noop", "params": {}},
        }
    )
    body_b = json.dumps(
        {
            "category": "agent_suggestion",
            "summary": "segundo-diferente",
            "idempotency_key": "c7-race-key-0001",
            "action_payload": {"action": "noop", "params": {}},
        }
    )

    results = await asyncio.gather(
        service.ingest_propose_mqtt(topic, body_a),
        service.ingest_propose_mqtt(topic, body_b),
    )
    assert results[0].id == results[1].id
    assert results[0].summary == results[1].summary
    items, total = await service.list_items()
    assert total == 1
    assert len(items) == 1
