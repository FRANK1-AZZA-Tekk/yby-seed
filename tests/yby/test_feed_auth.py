"""Auth fail-closed do Agent Feed: 503 sem token, 401 token errado, sucesso com token."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.yby.app import create_mesh_app
from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.extensions.intent_control import SystemIntentController
from src.yby.feed.service import FeedService
from src.yby.feed.store import FeedStore

FEED_TOKEN = "feed-secret-test"
AUTH = {"Authorization": f"Bearer {FEED_TOKEN}"}

MUTATING_CREATE = {
    "source_node": "pc-hub",
    "category": "telemetry",
    "summary": "ping auth",
    "status": "awaiting_approval",
    "action_payload": {"action": "noop"},
}


def _feed_app(tmp_path: Path, *, feed_token: str | None) -> TestClient:
    feed = FeedService(
        store=FeedStore(tmp_path / "feed-auth.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
        intent=SystemIntentController(),
    )
    app = create_mesh_app(feed_service=feed, feed_token=feed_token)
    return TestClient(app)


def test_mutating_routes_503_without_configured_token(tmp_path: Path) -> None:
    client = _feed_app(tmp_path, feed_token="")
    # Sem ALLOW_OPEN: mutações fechadas mesmo em TestClient/loopback.
    created = client.post("/api/v1/feed", json=MUTATING_CREATE)
    assert created.status_code == 503
    assert "não configurado" in created.json()["detail"]

    events = client.post("/api/v1/feed/events", json=MUTATING_CREATE)
    assert events.status_code == 503

    # Precisa de um id qualquer — 503 antes de lookup.
    for path in (
        "/api/v1/feed/fake-id/approve",
        "/api/v1/feed/fake-id/dismiss",
        "/api/v1/feed/fake-id/revert",
    ):
        res = client.post(path, json={})
        assert res.status_code == 503, path


def test_mutating_routes_401_wrong_token(tmp_path: Path) -> None:
    client = _feed_app(tmp_path, feed_token=FEED_TOKEN)
    bad = {"Authorization": "Bearer wrong"}
    created = client.post("/api/v1/feed", json=MUTATING_CREATE, headers=bad)
    assert created.status_code == 401

    events = client.post("/api/v1/feed/events", json=MUTATING_CREATE, headers=bad)
    assert events.status_code == 401

    for path in (
        "/api/v1/feed/fake-id/approve",
        "/api/v1/feed/fake-id/dismiss",
        "/api/v1/feed/fake-id/revert",
    ):
        res = client.post(path, json={}, headers=bad)
        assert res.status_code == 401, path


def test_mutating_routes_succeed_with_correct_token(tmp_path: Path) -> None:
    client = _feed_app(tmp_path, feed_token=FEED_TOKEN)
    created = client.post("/api/v1/feed", json=MUTATING_CREATE, headers=AUTH)
    assert created.status_code == 201
    item_id = created.json()["id"]

    listed = client.get("/api/v1/feed", headers=AUTH)
    assert listed.status_code == 200

    approved = client.post(f"/api/v1/feed/{item_id}/approve", json={}, headers=AUTH)
    assert approved.status_code == 200

    other = client.post(
        "/api/v1/feed/events",
        json={
            **MUTATING_CREATE,
            "summary": "dismiss me",
            "status": "awaiting_approval",
        },
        headers=AUTH,
    )
    assert other.status_code == 201
    other_id = other.json()["id"]
    dismissed = client.post(f"/api/v1/feed/{other_id}/dismiss", headers=AUTH)
    assert dismissed.status_code == 200


def test_allow_open_loopback_permits_without_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("YBY_FEED_ALLOW_OPEN", "1")
    client = _feed_app(tmp_path, feed_token="")
    created = client.post("/api/v1/feed", json=MUTATING_CREATE)
    assert created.status_code == 201


def test_reads_require_token_without_allow_open(tmp_path: Path) -> None:
    client = _feed_app(tmp_path, feed_token=FEED_TOKEN)
    listed = client.get("/api/v1/feed")
    assert listed.status_code == 401
    listed_ok = client.get("/api/v1/feed", headers=AUTH)
    assert listed_ok.status_code == 200


def test_system_intent_requires_approval_false_returns_422(tmp_path: Path) -> None:
    intent = SystemIntentController(initial={"offline_strict": False})
    feed = FeedService(
        store=FeedStore(tmp_path / "feed-422.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
        intent=intent,
    )
    client = TestClient(create_mesh_app(feed_service=feed, feed_token=FEED_TOKEN))
    res = client.post(
        "/api/v1/feed",
        headers=AUTH,
        json={
            "source_node": "pc-hub",
            "category": "agent_suggestion",
            "summary": "bypass",
            "status": "awaiting_approval",
            "action_payload": {
                "action": "system_intent",
                "requires_approval": False,
                "params": {"key": "offline_strict", "value": True},
            },
        },
    )
    assert res.status_code == 422
    assert intent.get("offline_strict") is False
