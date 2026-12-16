"""Ciclo completo do Agent Feed: evento/MQTT → card → background → approve/revert."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.yby.app import create_mesh_app
from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.extensions.intent_control import SystemIntentController
from src.yby.feed.schemas import FeedItemCreate
from src.yby.feed.service import FeedService
from src.yby.feed.store import FeedStore


@pytest.mark.asyncio
async def test_feed_mqtt_ingest_background_approve_and_revert(tmp_path: Path) -> None:
    bus = InMemoryMqttBus()
    intent = SystemIntentController(
        state_path=tmp_path / "intent.json",
        initial={"offline_strict": False, "model_profile": "local-fast"},
    )
    service = FeedService(
        store=FeedStore(tmp_path / "feed.sqlite3"),
        mqtt_bus=bus,
        intent=intent,
    )
    await service.ensure_ready()

    # 1) Publicação via evento/MQTT → card
    item = await service.ingest_mqtt_payload(
        "yby/feed/agent_suggestion/demo",
        json.dumps(
            {
                "source_node": "pc-hub",
                "category": "agent_suggestion",
                "summary": "Ativar offline_strict",
                "status": "awaiting_approval",
                "action_payload": {
                    "action": "system_intent",
                    "requires_approval": True,
                    "reversible": True,
                    "params": {
                        "key": "offline_strict",
                        "value": True,
                        "reason": "test",
                    },
                },
            }
        ),
    )
    assert item.status == "awaiting_approval"
    assert any(m.topic.startswith("yby/feed/") for m in bus.messages)

    # 2) Background task publica sugestão após preparação
    bg = await service.create_item(
        FeedItemCreate(
            source_node="xiaomi-12",
            category="background_task",
            summary="Preparar sugestão de verbosidade",
            status="pending",
            action_payload={
                "action": "system_intent",
                "requires_approval": True,
                "params": {"key": "feed_verbosity", "value": "quiet", "reason": "bg"},
            },
        )
    )
    done_bg = None
    for _ in range(40):
        if service._bg_tasks:  # noqa: SLF001
            done_bg = await asyncio.wait_for(
                next(iter(service._bg_tasks)),  # noqa: SLF001
                timeout=2.0,
            )
            break
        current = await service.get_item(bg.id)
        if current.status == "awaiting_approval":
            done_bg = current
            break
        await asyncio.sleep(0.05)
    assert done_bg is not None
    assert done_bg.id == bg.id
    assert done_bg.status == "awaiting_approval"
    assert done_bg.result.get("prepared") is True
    # Side effect ainda não aplicado (HITL).
    assert intent.get("feed_verbosity") == "normal"

    # 3) Aprovação em 1 toque
    approved = await service.approve(item.id)
    assert approved.status == "done"
    assert intent.get("offline_strict") is True

    # 4) Reversão (undo)
    reverted = await service.revert(item.id)
    assert reverted.status == "reverted"
    assert intent.get("offline_strict") is False


def test_feed_http_api_list_approve_dismiss(tmp_path: Path) -> None:
    bus = InMemoryMqttBus()
    intent = SystemIntentController(initial={"model_profile": "local-fast"})
    feed = FeedService(
        store=FeedStore(tmp_path / "feed-http.sqlite3"),
        mqtt_bus=bus,
        intent=intent,
    )
    token = "feed-http-test-token"
    headers = {"Authorization": f"Bearer {token}"}
    app = create_mesh_app(feed_service=feed, feed_token=token)
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["modules"]["feed"] is True

    created = client.post(
        "/api/v1/feed/events",
        headers=headers,
        json={
            "source_node": "twatch-s3",
            "category": "alert",
            "summary": "Trocar perfil para local-code",
            "status": "awaiting_approval",
            "action_payload": {
                "action": "system_intent",
                "params": {"key": "model_profile", "value": "local-code"},
            },
        },
    )
    assert created.status_code == 201
    item_id = created.json()["id"]

    listed = client.get("/api/v1/feed", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["total"] >= 1

    approved = client.post(
        f"/api/v1/feed/{item_id}/approve", json={}, headers=headers
    )
    assert approved.status_code == 200
    assert approved.json()["item"]["status"] == "done"
    assert intent.get("model_profile") == "local-code"

    other = client.post(
        "/api/v1/feed",
        headers=headers,
        json={
            "source_node": "yby-glass",
            "category": "telemetry",
            "summary": "ping",
            "status": "awaiting_approval",
            "action_payload": {"action": "noop"},
        },
    )
    other_id = other.json()["id"]
    dismissed = client.post(f"/api/v1/feed/{other_id}/dismiss", headers=headers)
    assert dismissed.status_code == 200
    assert dismissed.json()["item"]["status"] == "dismissed"
