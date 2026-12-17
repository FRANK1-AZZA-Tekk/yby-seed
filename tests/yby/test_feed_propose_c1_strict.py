"""C1 — schema estrito no propose (extra=forbid aninhado + chaves normalizadas)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.feed.service import FEED_MQTT_PROPOSE_PREFIX, FeedService, FeedServiceError
from src.yby.feed.store import FeedStore


def _topic(node: str = "twatch-s3") -> str:
    return f"{FEED_MQTT_PROPOSE_PREFIX}/{node}"


@pytest.mark.asyncio
async def test_propose_rejects_extra_key_in_action_payload(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c1-evil.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    with pytest.raises(FeedServiceError) as excinfo:
        await service.ingest_propose_mqtt(
            _topic(),
            json.dumps(
                {
                    "category": "agent_suggestion",
                    "summary": "evil key",
                    "idempotency_key": "c1-evil-key-01",
                    "action_payload": {"action": "noop", "evil": 1},
                }
            ),
        )
    assert excinfo.value.status_code == 422
    assert "proibid" in excinfo.value.detail.lower() or "extra" in excinfo.value.detail.lower() or "evil" in excinfo.value.detail.lower()
    _, total = await service.list_items()
    assert total == 0


@pytest.mark.asyncio
async def test_propose_rejects_approve_inside_action_payload(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c1-ap.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    with pytest.raises(FeedServiceError) as excinfo:
        await service.ingest_propose_mqtt(
            _topic(),
            json.dumps(
                {
                    "category": "agent_suggestion",
                    "summary": "nested approve",
                    "idempotency_key": "c1-approve-nested",
                    "action_payload": {"approve": True},
                }
            ),
        )
    assert excinfo.value.status_code == 422
    assert "approve" in excinfo.value.detail.lower()
    _, total = await service.list_items()
    assert total == 0


@pytest.mark.asyncio
async def test_propose_rejects_approve_case_insensitive_top_level(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c1-Approve.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    with pytest.raises(FeedServiceError) as excinfo:
        await service.ingest_propose_mqtt(
            _topic(),
            json.dumps(
                {
                    "Approve": True,
                    "category": "agent_suggestion",
                    "summary": "cased",
                    "idempotency_key": "c1-Approve-top1",
                    "action_payload": {"action": "noop"},
                }
            ),
        )
    assert excinfo.value.status_code == 422
    assert "approve" in excinfo.value.detail.lower()
    _, total = await service.list_items()
    assert total == 0


@pytest.mark.asyncio
async def test_propose_rejects_requires_approval_with_hyphen_underscore(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c1-req.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    with pytest.raises(FeedServiceError) as excinfo:
        await service.ingest_propose_mqtt(
            _topic(),
            json.dumps(
                {
                    "category": "alert",
                    "summary": "hyphen",
                    "idempotency_key": "c1-requires-hyphen",
                    "action_payload": {"action": "noop"},
                    "requires-approval": False,
                }
            ),
        )
    assert excinfo.value.status_code == 422
    _, total = await service.list_items()
    assert total == 0
