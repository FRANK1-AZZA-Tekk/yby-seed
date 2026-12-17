"""R2.4 — piloto timer 600 s: propose MQTT → HTTP approve → exec → revert (sem hardware)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.yby.app import create_mesh_app
from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.extensions.intent_control import SystemIntentController
from src.yby.feed.service import (
    FEED_MQTT_CARD_PREFIX,
    FEED_MQTT_PENDING_TOPIC,
    FEED_MQTT_PROPOSE_PREFIX,
    FeedService,
)
from src.yby.feed.store import FeedStore
from src.yby.feed.views import FEED_CARD_MAX_BYTES, compact_card_json


@pytest.mark.asyncio
async def test_timer_600s_pilot_e2e(tmp_path: Path) -> None:
    bus = InMemoryMqttBus()
    intent = SystemIntentController(
        state_path=tmp_path / "intent.json",
        initial={"feed_verbosity": "normal", "offline_strict": False},
    )
    service = FeedService(
        store=FeedStore(tmp_path / "pilot.sqlite3"),
        mqtt_bus=bus,
        intent=intent,
    )
    await service.ensure_ready()

    propose_topic = f"{FEED_MQTT_PROPOSE_PREFIX}/twatch-s3"
    proposed = await service.ingest_propose_mqtt(
        propose_topic,
        json.dumps(
            {
                "category": "agent_suggestion",
                "summary": "timer 600 s",
                "idempotency_key": "pilot-timer-600-e2e",
                "action_payload": {
                    "action": "system_intent",
                    "params": {
                        "key": "feed_verbosity",
                        "value": "quiet",
                        "reason": "pilot-timer-600",
                    },
                },
            }
        ),
    )
    assert proposed.status == "pending"
    assert intent.get("feed_verbosity") == "normal"

    # Projeção publicada (saída) sem estourar teto.
    card_msgs = [m for m in bus.messages if m.topic == f"{FEED_MQTT_CARD_PREFIX}/{proposed.id}"]
    assert card_msgs
    assert len(card_msgs[-1].payload.encode("utf-8")) <= FEED_CARD_MAX_BYTES
    assert any(m.topic == FEED_MQTT_PENDING_TOPIC for m in bus.messages)

    token = "pilot-feed-token"
    app = create_mesh_app(feed_service=service, feed_token=token)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token}"}

    approved = client.post(
        f"/api/v1/feed/{proposed.id}/approve",
        headers=headers,
        json={},
    )
    assert approved.status_code == 200
    assert approved.json()["item"]["status"] == "done"
    assert intent.get("feed_verbosity") == "quiet"

    reverted = client.post(
        f"/api/v1/feed/{proposed.id}/revert",
        headers=headers,
        json={},
    )
    assert reverted.status_code == 200
    assert reverted.json()["item"]["status"] == "reverted"
    assert intent.get("feed_verbosity") == "normal"

    # Compact JSON do card final ainda cabe no teto.
    final = await service.get_item(proposed.id)
    raw = compact_card_json(final)
    assert len(raw.encode("utf-8")) <= FEED_CARD_MAX_BYTES


def test_simulate_script_pilot_self_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """O script piloto roda offline (sem Mosquitto) e retorna 0."""

    monkeypatch.chdir(tmp_path)
    from scripts import simulate_yby_feed_mqtt as sim

    code = sim.main(["--pilot", "--db", str(tmp_path / "feed.sqlite3")])
    assert code == 0
