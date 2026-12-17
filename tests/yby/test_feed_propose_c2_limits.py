"""C2 — teto global de propose por janela + teto de cards pending."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.feed.service import FEED_MQTT_PROPOSE_PREFIX, FeedService, FeedServiceError
from src.yby.feed.store import FeedStore


def _body(summary: str = "ping", *, key: str | None = None) -> str:
    idem = key or ("k-" + summary.replace(" ", "-")[:40]).ljust(8, "0")[:64]
    return json.dumps(
        {
            "category": "telemetry",
            "summary": summary,
            "idempotency_key": idem,
            "action_payload": {"action": "noop"},
        }
    )


def _topic(node: str) -> str:
    return f"{FEED_MQTT_PROPOSE_PREFIX}/{node}"


@pytest.mark.asyncio
async def test_global_propose_rate_blocks_across_nodes(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c2-global.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
        propose_rate_limit=10,  # por nó folgado
        propose_global_rate_limit=3,
        propose_rate_window_s=60.0,
        propose_max_pending=100,
    )
    await service.ensure_ready()
    nodes = ("twatch-s3", "pc-hub", "xiaomi-12")
    for node in nodes:
        item = await service.ingest_propose_mqtt(_topic(node), _body(f"ok-{node}"))
        assert item is not None
    with pytest.raises(FeedServiceError) as excinfo:
        await service.ingest_propose_mqtt(_topic("yby-glass"), _body("blocked"))
    assert excinfo.value.status_code == 429
    assert "global" in excinfo.value.detail.lower()


@pytest.mark.asyncio
async def test_pending_ceiling_returns_429(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c2-pending.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
        propose_rate_limit=50,
        propose_global_rate_limit=50,
        propose_max_pending=2,
        propose_max_pending_per_node=2,
    )
    await service.ensure_ready()
    await service.ingest_propose_mqtt(_topic("twatch-s3"), _body("p1"))
    await service.ingest_propose_mqtt(_topic("pc-hub"), _body("p2"))
    with pytest.raises(FeedServiceError) as excinfo:
        await service.ingest_propose_mqtt(_topic("xiaomi-12"), _body("p3"))
    assert excinfo.value.status_code == 429
    assert "pending" in excinfo.value.detail.lower()
    pending = await service.store.count(status="pending")
    assert pending == 2
