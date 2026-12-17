"""C4 — idempotency_key obrigatória + índice único (node, key) + replay."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.feed.service import FEED_MQTT_PROPOSE_PREFIX, FeedService, FeedServiceError
from src.yby.feed.store import FeedStore


def _topic(node: str = "twatch-s3") -> str:
    return f"{FEED_MQTT_PROPOSE_PREFIX}/{node}"


def _body(*, key: str, summary: str = "timer 600 s") -> str:
    return json.dumps(
        {
            "category": "agent_suggestion",
            "summary": summary,
            "idempotency_key": key,
            "action_payload": {"action": "noop"},
        }
    )


@pytest.mark.asyncio
async def test_propose_requires_idempotency_key(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c4-req.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    with pytest.raises(FeedServiceError) as excinfo:
        await service.ingest_propose_mqtt(
            _topic(),
            json.dumps(
                {
                    "category": "alert",
                    "summary": "sem key",
                    "action_payload": {"action": "noop"},
                }
            ),
        )
    assert excinfo.value.status_code == 422
    assert "idempotency" in excinfo.value.detail.lower()


@pytest.mark.asyncio
async def test_propose_rejects_short_idempotency_key(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c4-short.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    with pytest.raises(FeedServiceError):
        await service.ingest_propose_mqtt(_topic(), _body(key="short"))


@pytest.mark.asyncio
async def test_propose_replay_returns_same_card(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c4-replay.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    key = "timer-600-replay-01"
    first = await service.ingest_propose_mqtt(_topic(), _body(key=key, summary="primeiro"))
    second = await service.ingest_propose_mqtt(
        _topic(), _body(key=key, summary="segundo-ignored")
    )
    assert second.id == first.id
    assert second.summary == first.summary
    items, total = await service.list_items()
    assert total == 1
    assert len(items) == 1


@pytest.mark.asyncio
async def test_propose_same_key_different_nodes_are_independent(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c4-nodes.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    key = "shared-key-0001"
    a = await service.ingest_propose_mqtt(_topic("twatch-s3"), _body(key=key))
    b = await service.ingest_propose_mqtt(_topic("pc-hub"), _body(key=key))
    assert a.id != b.id
    _, total = await service.list_items()
    assert total == 2


@pytest.mark.asyncio
async def test_feed_store_migrates_idempotency_on_existing_db(tmp_path: Path) -> None:
    db = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            CREATE TABLE feed_items (
                id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                source_node TEXT NOT NULL,
                category TEXT NOT NULL,
                summary TEXT NOT NULL,
                action_payload TEXT NOT NULL,
                status TEXT NOT NULL,
                topic TEXT,
                result TEXT NOT NULL DEFAULT '{}'
            )
            """
        )
        conn.commit()
    store = FeedStore(db)
    await store.ensure_schema()
    with sqlite3.connect(db) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(feed_items)")}
        indexes = {
            row[1] for row in conn.execute("PRAGMA index_list(feed_items)")
        }
    assert "idempotency_key" in cols
    assert "idx_feed_node_idempotency" in indexes
