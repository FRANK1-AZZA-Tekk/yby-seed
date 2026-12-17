"""C8 — teto de cards pending por nó (menor que o global)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.feed.service import FEED_MQTT_PROPOSE_PREFIX, FeedService, FeedServiceError
from src.yby.feed.store import FeedStore


def _body(summary: str, key: str) -> str:
    return json.dumps(
        {
            "category": "telemetry",
            "summary": summary,
            "idempotency_key": key,
            "action_payload": {"action": "noop", "params": {}},
        }
    )


@pytest.mark.asyncio
async def test_pending_ceiling_per_node_does_not_block_other_node(
    tmp_path: Path,
) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c8-pending.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
        propose_max_pending_per_node=2,
        propose_max_pending=20,
        propose_rate_limit=50,
        propose_global_rate_limit=100,
    )
    await service.ensure_ready()
    topic_a = f"{FEED_MQTT_PROPOSE_PREFIX}/twatch-s3"
    topic_b = f"{FEED_MQTT_PROPOSE_PREFIX}/pc-hub"

    for i in range(2):
        item = await service.ingest_propose_mqtt(
            topic_a, _body(f"a-{i}", f"c8-node-a-key-{i:02d}")
        )
        assert item is not None
        assert item.source_node == "twatch-s3"

    with pytest.raises(FeedServiceError) as excinfo:
        await service.ingest_propose_mqtt(
            topic_a, _body("a-blocked", "c8-node-a-key-99")
        )
    assert excinfo.value.status_code == 429
    assert "twatch-s3" in excinfo.value.detail or "nó" in excinfo.value.detail.lower()

    # Nó B continua podendo propor (teto por nó não esgota o global).
    other = await service.ingest_propose_mqtt(
        topic_b, _body("b-ok", "c8-node-b-key-01")
    )
    assert other is not None
    assert other.source_node == "pc-hub"
    assert other.status == "pending"
