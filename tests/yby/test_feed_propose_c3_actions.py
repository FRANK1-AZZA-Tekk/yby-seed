"""C3 — ação desconhecida rejeitada na entrada (fonte: self._handlers)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.feed.service import FEED_MQTT_PROPOSE_PREFIX, FeedService, FeedServiceError
from src.yby.feed.store import FeedStore


@pytest.mark.asyncio
async def test_propose_rejects_unknown_action_shell(tmp_path: Path) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c3-shell.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    assert "shell" not in service._handlers  # noqa: SLF001 — SoT do executor
    with pytest.raises(FeedServiceError) as excinfo:
        await service.ingest_propose_mqtt(
            f"{FEED_MQTT_PROPOSE_PREFIX}/twatch-s3",
            json.dumps(
                {
                    "category": "agent_suggestion",
                    "summary": "não execute shell",
                    "idempotency_key": "c3-shell-reject-01",
                    "action_payload": {"action": "shell", "params": {"cmd": "id"}},
                }
            ),
        )
    assert excinfo.value.status_code == 422
    assert "shell" in excinfo.value.detail.lower() or "ação" in excinfo.value.detail.lower()
    _, total = await service.list_items()
    assert total == 0


@pytest.mark.asyncio
async def test_propose_accepts_handler_registered_action(tmp_path: Path) -> None:
    async def custom(item: object) -> dict[str, object]:
        return {"ok": True, "action": "custom_ok"}

    service = FeedService(
        store=FeedStore(tmp_path / "c3-ok.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
        action_handlers={"custom_ok": custom},
    )
    await service.ensure_ready()
    item = await service.ingest_propose_mqtt(
        f"{FEED_MQTT_PROPOSE_PREFIX}/pc-hub",
        json.dumps(
            {
                "category": "agent_suggestion",
                "summary": "custom",
                "idempotency_key": "c3-custom-ok-0001",
                "action_payload": {"action": "custom_ok"},
            }
        ),
    )
    assert item.status == "pending"
    assert item.action_payload["action"] == "custom_ok"
