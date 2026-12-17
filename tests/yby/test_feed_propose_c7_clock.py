"""C7 — rate limit do propose usa relógio monotônico."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.feed.service import FEED_MQTT_PROPOSE_PREFIX, FeedService, FeedServiceError
from src.yby.feed.store import FeedStore


@pytest.mark.asyncio
async def test_rate_limit_ignores_wall_clock_rewind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c7-clock.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
        propose_rate_limit=2,
        propose_global_rate_limit=100,
        propose_rate_window_s=60.0,
    )
    await service.ensure_ready()
    topic = f"{FEED_MQTT_PROPOSE_PREFIX}/twatch-s3"

    # Relógio monotônico artificial (não wall clock).
    mono = {"t": 1_000.0}

    def _fake_monotonic() -> float:
        return mono["t"]

    monkeypatch.setattr("src.yby.feed.service.time.monotonic", _fake_monotonic)

    for i in range(2):
        body = json.dumps(
            {
                "category": "telemetry",
                "summary": f"ping-{i}",
                "idempotency_key": f"c7-clock-ok-{i:02d}xx",
                "action_payload": {"action": "noop", "params": {}},
            }
        )
        item = await service.ingest_propose_mqtt(topic, body)
        assert item is not None

    # Ainda na mesma janela monotônica → 429.
    with pytest.raises(FeedServiceError) as excinfo:
        await service.ingest_propose_mqtt(
            topic,
            json.dumps(
                {
                    "category": "telemetry",
                    "summary": "blocked",
                    "idempotency_key": "c7-clock-block-01",
                    "action_payload": {"action": "noop", "params": {}},
                }
            ),
        )
    assert excinfo.value.status_code == 429

    # Rebobinar wall clock NÃO deve liberar (monotonic segue adiante só +1s).
    mono["t"] = 1_001.0
    with pytest.raises(FeedServiceError) as excinfo2:
        await service.ingest_propose_mqtt(
            topic,
            json.dumps(
                {
                    "category": "telemetry",
                    "summary": "still-blocked",
                    "idempotency_key": "c7-clock-block-02",
                    "action_payload": {"action": "noop", "params": {}},
                }
            ),
        )
    assert excinfo2.value.status_code == 429

    # Após a janela monotônica (61s), libera.
    mono["t"] = 1_000.0 + 61.0
    ok = await service.ingest_propose_mqtt(
        topic,
        json.dumps(
            {
                "category": "telemetry",
                "summary": "after-window",
                "idempotency_key": "c7-clock-after-01",
                "action_payload": {"action": "noop", "params": {}},
            }
        ),
    )
    assert ok is not None
