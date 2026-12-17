"""C5 follow-up — ValidationError vira motivo explícito sem valores do payload."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.feed.service import FEED_MQTT_PROPOSE_PREFIX, FeedService, FeedServiceError
from src.yby.feed.store import FeedStore


@pytest.mark.asyncio
async def test_validation_error_detail_names_field_not_value(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c5-val.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    secret = "LEAK_ME_NOW_42"
    with caplog.at_level(logging.WARNING, logger="src.yby.feed.service"):
        with pytest.raises(FeedServiceError) as excinfo:
            await service.ingest_propose_mqtt(
                f"{FEED_MQTT_PROPOSE_PREFIX}/twatch-s3",
                json.dumps(
                    {
                        "category": "alert",
                        "summary": "x",
                        "idempotency_key": "c5-val-detail-01",
                        "action_payload": {"action": "noop", "evil": secret},
                    }
                ),
            )
    detail = excinfo.value.detail.lower()
    assert "evil" in detail
    assert "extra" in detail or "forbid" in detail
    assert secret.lower() not in detail
    joined = "\n".join(r.getMessage() for r in caplog.records)
    assert secret not in joined
