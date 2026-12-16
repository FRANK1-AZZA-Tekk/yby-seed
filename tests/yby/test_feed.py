"""Contrato do Agent Feed: card ≤ 512 bytes, fila de 5, decisão MQTT."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from src.yby.app import create_mesh_app
from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.feed.ring import FeedRing
from src.yby.feed.schemas import (
    FEED_CARD_MAX_BYTES,
    TOPIC_FEED_BROADCAST,
    FeedCard,
    FeedDecision,
    FeedPayloadError,
    FeedTopicError,
    card_wants_haptic,
    example_card,
    feed_actions_topic,
    feed_cards_topic,
    mqtt_backoff_ms,
)
from src.yby.feed.service import FeedHub
from src.yby.feed.views import deck_view, encoder_confirm, watch_decision, watch_view

EXAMPLE_JSON = (
    '{"id":"card_01","src":"pc-hub","cat":"suggestion","title":"Backup Vault",'
    '"body":"Sincronizar 12 notas no pgvector?","act_ok":"approve","act_no":"dismiss","ttl":300}'
)


def _card(card_id: str, *, cat: str = "info", ttl: int = 300) -> FeedCard:
    return FeedCard(
        id=card_id,
        src="pc-hub",
        cat=cat,  # type: ignore[arg-type]
        title=f"T {card_id}",
        body="corpo",
        ttl=ttl,
    )


def test_example_card_compact_matches_contract_and_fits() -> None:
    raw = example_card().compact_json()
    assert raw == EXAMPLE_JSON
    assert len(raw.encode("utf-8")) <= FEED_CARD_MAX_BYTES
    again = FeedCard.model_validate_json(raw)
    assert again.id == "card_01"
    assert again.cat == "suggestion"


def test_card_rejects_extra_fields_and_oversized_body() -> None:
    with pytest.raises(ValidationError):
        FeedCard.model_validate({**example_card().model_dump(), "glow": True})
    huge = FeedCard(
        id="card_big",
        src="pc-hub",
        cat="info",
        title="字" * 48,
        body="字" * 160,
        ttl=300,
    )
    with pytest.raises(FeedPayloadError):
        huge.compact_json()


def test_haptic_only_for_alert_and_suggestion() -> None:
    assert card_wants_haptic("alert") is True
    assert card_wants_haptic("suggestion") is True
    assert card_wants_haptic("info") is False


def test_ring_keeps_five_and_drops_oldest() -> None:
    now = {"t": 1_000.0}
    ring = FeedRing(clock=lambda: now["t"])
    for index in range(6):
        evicted = ring.push(_card(f"c{index}"))
    assert evicted is not None
    assert evicted.id == "c0"
    assert [card.id for card in ring.cards] == ["c1", "c2", "c3", "c4", "c5"]
    assert ring.cursor == 4


def test_ring_expires_by_ttl_and_swipe_wraps() -> None:
    now = {"t": 0.0}
    ring = FeedRing(clock=lambda: now["t"])
    ring.push(_card("a", ttl=10))
    ring.push(_card("b", ttl=10))
    assert ring.swipe(1).id == "a"  # type: ignore[union-attr]
    assert ring.swipe(1).id == "b"  # type: ignore[union-attr]
    now["t"] = 10.0
    assert ring.cards == ()
    assert ring.swipe(1) is None


def test_watch_decision_and_deck_encoder() -> None:
    now = {"t": 0.0}
    ring = FeedRing(clock=lambda: now["t"])
    ring.push(_card("info1", cat="info"))
    ring.push(_card("sug1", cat="suggestion"))
    view = watch_view(ring, mqtt_online=False)
    assert view.card is not None
    assert view.card.id == "sug1"
    assert view.mqtt_online is False
    assert view.haptic is True
    decision = watch_decision(ring, "twatch-s3", approve=False)
    assert decision is not None
    assert decision.compact_json() == '{"id":"sug1","decision":"dismiss","node":"twatch-s3"}'
    for index in range(3):
        ring.push(_card(f"d{index}"))
    deck = deck_view(ring, {"pc-hub": True})
    assert len(deck.column) == 4
    assert deck.column[0].id == ring.cards[-1].id
    assert deck.nodes == {
        "pc-hub": "online",
        "xiaomi-12": "offline",
        "twatch-s3": "offline",
        "yby-glass": "offline",
    }
    confirmed = encoder_confirm(ring, "ybydeck")
    assert confirmed is not None
    assert confirmed.decision == "approve"
    assert confirmed.node == "ybydeck"


def test_backoff_grows_and_caps_without_sleep() -> None:
    assert mqtt_backoff_ms(0) == 1000
    assert mqtt_backoff_ms(1) == 2000
    assert mqtt_backoff_ms(2) == 4000
    assert mqtt_backoff_ms(8) == 30_000
    assert mqtt_backoff_ms(20) == 30_000


@pytest.mark.asyncio
async def test_hub_publishes_compact_card_and_applies_mqtt_action() -> None:
    bus = InMemoryMqttBus()
    hub = FeedHub(bus)
    published = await hub.publish_card(example_card(), "twatch-s3", broadcast=True)
    assert published.topic == feed_cards_topic("twatch-s3")
    assert published.topic == "yby/feed/nodes/twatch-s3/cards"
    assert published.nbytes <= FEED_CARD_MAX_BYTES
    assert published.haptic is True
    assert [message.topic for message in bus.messages] == [
        "yby/feed/nodes/twatch-s3/cards",
        TOPIC_FEED_BROADCAST,
    ]
    assert bus.messages[0].payload == EXAMPLE_JSON
    assert bus.messages[0].qos == 1

    raw = '{"id":"card_01","decision":"approve","node":"twatch-s3"}'
    applied = hub.ingest_action_payload(feed_actions_topic("twatch-s3"), raw)
    assert applied.applied is True
    assert hub.ring_for("twatch-s3").cards == ()
    assert hub.decisions[0].decision.decision == "approve"

    missing = hub.ingest_action_payload(
        feed_actions_topic("twatch-s3"),
        '{"id":"nope","decision":"dismiss","node":"twatch-s3"}',
    )
    assert missing.applied is False
    with pytest.raises(FeedTopicError):
        hub.ingest_action_payload(
            "yby/feed/nodes/twatch-s3/actions",
            '{"id":"card_01","decision":"approve","node":"ybydeck"}',
        )
    with pytest.raises(FeedTopicError):
        hub.ingest_action_payload("yby/cloud/cards", raw)


@pytest.mark.asyncio
async def test_telemetry_updates_presence() -> None:
    hub = FeedHub(InMemoryMqttBus())
    node = hub.ingest_telemetry_payload(
        "yby/telemetry/twatch-s3",
        '{"online":true}',
    )
    assert node == "twatch-s3"
    assert hub.presence["twatch-s3"] is True
    topic = await hub.publish_telemetry("xiaomi-12", online=False)
    assert topic == "yby/telemetry/xiaomi-12"


def test_fastapi_publish_uses_local_bus_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("YBY_FEED_TOKEN", raising=False)
    bus = InMemoryMqttBus()
    hub = FeedHub(bus)
    app = create_mesh_app(feed_hub=hub)
    client = TestClient(app)
    health = client.get("/health")
    assert health.json()["modules"]["feed"] is True

    response = client.post(
        "/api/v1/feed/cards",
        json={
            "node_id": "ybydeck",
            "broadcast": False,
            "card": json.loads(EXAMPLE_JSON),
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["topic"] == "yby/feed/nodes/ybydeck/cards"
    assert body["payload"] == EXAMPLE_JSON
    assert body["nbytes"] == len(EXAMPLE_JSON.encode("utf-8"))
    assert len(bus.messages) == 1

    queue = client.get("/api/v1/feed/nodes/ybydeck")
    assert queue.status_code == 200
    assert queue.json()["cards"][0]["id"] == "card_01"

    monkeypatch.setenv("YBY_FEED_TOKEN", "feed-local")
    locked = TestClient(create_mesh_app(feed_hub=hub))
    assert locked.post(
        "/api/v1/feed/cards",
        json={"node_id": "twatch-s3", "card": json.loads(EXAMPLE_JSON)},
    ).status_code == 401
    allowed = locked.post(
        "/api/v1/feed/cards",
        headers={"Authorization": "Bearer feed-local"},
        json={"node_id": "twatch-s3", "card": json.loads(EXAMPLE_JSON)},
    )
    assert allowed.status_code == 200


def test_decision_roundtrip_json() -> None:
    decision = FeedDecision(id="card_01", decision="approve", node="twatch-s3")
    assert FeedDecision.model_validate_json(decision.compact_json()).node == "twatch-s3"
