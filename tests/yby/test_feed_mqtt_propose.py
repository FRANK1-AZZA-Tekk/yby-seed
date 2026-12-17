"""R2.3 — ponte MQTT propose → FeedService (sempre pendente; segurança fail-closed)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.extensions.intent_control import SystemIntentController
from src.yby.feed.service import (
    FEED_MQTT_PROPOSE_PREFIX,
    FeedService,
    FeedServiceError,
)
from src.yby.feed.store import FeedStore


def _propose_topic(node: str = "twatch-s3") -> str:
    return f"{FEED_MQTT_PROPOSE_PREFIX}/{node}"


@pytest.mark.asyncio
async def test_propose_creates_pending_item(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "propose.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    item = await service.ingest_propose_mqtt(
        _propose_topic(),
        json.dumps(
            {
                "category": "agent_suggestion",
                "summary": "Timer 600 s",
                "idempotency_key": "r23-create-pending",
                "action_payload": {"action": "noop", "params": {"seconds": 600}},
            }
        ),
    )
    assert item is not None
    assert item.status == "pending"
    assert item.source_node == "twatch-s3"
    assert item.topic == _propose_topic()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "poison",
    [
        {"approve": True},
        {"approved": True},
        {"requires_approval": False},
        {"status": "approved"},
        {"status": "done"},
    ],
)
async def test_propose_rejects_approval_or_status_fields(
    tmp_path: Path, poison: dict[str, object]
) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / f"poison-{list(poison)}.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    body = {
        "category": "agent_suggestion",
        "summary": "bypass",
        "idempotency_key": "r23-poison-fields",
        "action_payload": {"action": "noop"},
        **poison,
    }
    with pytest.raises(FeedServiceError) as excinfo:
        await service.ingest_propose_mqtt(_propose_topic(), json.dumps(body))
    assert excinfo.value.status_code == 422
    items, total = await service.list_items()
    assert total == 0
    assert items == []


@pytest.mark.asyncio
async def test_propose_system_intent_never_born_approved(tmp_path: Path) -> None:
    intent = SystemIntentController(initial={"offline_strict": False})
    service = FeedService(
        store=FeedStore(tmp_path / "si.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
        intent=intent,
    )
    await service.ensure_ready()
    item = await service.ingest_propose_mqtt(
        _propose_topic("pc-hub"),
        json.dumps(
            {
                "category": "agent_suggestion",
                "summary": "ligar offline_strict",
                "idempotency_key": "r23-sys-intent-01",
                "action_payload": {
                    "action": "system_intent",
                    "params": {"key": "offline_strict", "value": True},
                },
            }
        ),
    )
    assert item is not None
    assert item.status == "pending"
    assert item.status != "approved"
    assert intent.get("offline_strict") is False


@pytest.mark.asyncio
async def test_propose_rejects_oversized_payload(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "big.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    huge = json.dumps(
        {
            "category": "alert",
            "summary": "x" * 5000,
            "idempotency_key": "r23-oversized-01",
            "action_payload": {"action": "noop"},
        }
    )
    with pytest.raises(FeedServiceError):
        await service.ingest_propose_mqtt(_propose_topic(), huge)
    _, total = await service.list_items()
    assert total == 0


@pytest.mark.asyncio
async def test_propose_rate_limit_per_node(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "rl.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
        propose_rate_limit=3,
        propose_rate_window_s=60.0,
    )
    await service.ensure_ready()
    for i in range(3):
        body = json.dumps(
            {
                "category": "telemetry",
                "summary": "ping",
                "idempotency_key": f"r23-rate-node-{i:02d}",
                "action_payload": {"action": "noop"},
            }
        )
        item = await service.ingest_propose_mqtt(_propose_topic(), body)
        assert item is not None
    with pytest.raises(FeedServiceError) as excinfo:
        await service.ingest_propose_mqtt(
            _propose_topic(),
            json.dumps(
                {
                    "category": "telemetry",
                    "summary": "ping",
                    "idempotency_key": "r23-rate-node-03",
                    "action_payload": {"action": "noop"},
                }
            ),
        )
    assert excinfo.value.status_code == 429
    # Outro nó não compartilha o orçamento.
    other = await service.ingest_propose_mqtt(
        _propose_topic("pc-hub"),
        json.dumps(
            {
                "category": "telemetry",
                "summary": "ping",
                "idempotency_key": "r23-rate-other-01",
                "action_payload": {"action": "noop"},
            }
        ),
    )
    assert other is not None


@pytest.mark.asyncio
async def test_propose_rejects_unknown_topic(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "topic.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    with pytest.raises(FeedServiceError):
        await service.ingest_propose_mqtt(
            "yby/feed/card/abc",
            json.dumps(
                {
                    "category": "alert",
                    "summary": "nope",
                    "idempotency_key": "r23-bad-topic-01",
                    "action_payload": {"action": "noop"},
                }
            ),
        )
