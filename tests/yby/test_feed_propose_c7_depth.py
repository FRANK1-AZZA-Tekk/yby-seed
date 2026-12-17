"""C7 — teto de profundidade no walker do propose (sem RecursionError)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.feed.schemas import FEED_PROPOSE_MAX_DEPTH, find_forbidden_feed_keys
from src.yby.feed.service import FEED_MQTT_PROPOSE_PREFIX, FeedService, FeedServiceError
from src.yby.feed.store import FeedStore


def test_find_forbidden_rejects_excessive_depth() -> None:
    # Array aninhado além do teto, ainda pequeno em bytes.
    deep: object = 0
    for _ in range(FEED_PROPOSE_MAX_DEPTH + 5):
        deep = [deep]
    with pytest.raises(ValueError, match="profundidade"):
        find_forbidden_feed_keys(deep)


@pytest.mark.asyncio
async def test_propose_deep_json_returns_422_not_recursion(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c7-depth.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    # "[" * 1000 + "0" + "]" * 1000 ≈ 2001 bytes < 2048.
    raw = "[" * 1000 + "0" + "]" * 1000
    # Envelope válido no topo, profundidade no action_payload.params.
    nested: object = {"x": 1}
    for _ in range(FEED_PROPOSE_MAX_DEPTH + 10):
        nested = {"n": nested}
    body = {
        "category": "alert",
        "summary": "deep",
        "idempotency_key": "c7-depth-key-01",
        "action_payload": {"action": "noop", "params": nested},
    }
    # Preferir payload profundo via params; se JSON array puro, também 422.
    with pytest.raises(FeedServiceError) as excinfo:
        await service.ingest_propose_mqtt(
            f"{FEED_MQTT_PROPOSE_PREFIX}/twatch-s3",
            json.dumps(body),
        )
    assert excinfo.value.status_code == 422
    assert "profundidade" in excinfo.value.detail.lower()
    assert "RecursionError" not in excinfo.value.detail
    _, total = await service.list_items()
    assert total == 0

    with pytest.raises(FeedServiceError) as excinfo2:
        await service.ingest_propose_mqtt(
            f"{FEED_MQTT_PROPOSE_PREFIX}/twatch-s3",
            raw,
        )
    assert excinfo2.value.status_code == 422
