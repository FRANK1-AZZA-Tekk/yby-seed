"""C5 — logs de propose sem payload nem str(exc)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.feed.service import FEED_MQTT_PROPOSE_PREFIX, FeedService, FeedServiceError
from src.yby.feed.store import FeedStore


@pytest.mark.asyncio
async def test_propose_log_omits_secret_payload(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    service = FeedService(
        store=FeedStore(tmp_path / "c5-logs.sqlite3"),
        mqtt_bus=InMemoryMqttBus(),
    )
    await service.ensure_ready()
    secret = "SUPER_SECRET_TOKEN_XYZ_999"
    payload = json.dumps(
        {
            "category": "agent_suggestion",
            "summary": "leak-check",
            "idempotency_key": "c5-log-secret-01",
            "action_payload": {"action": "noop", "evil": secret},
            "status": "approved",
        }
    )
    with caplog.at_level(logging.WARNING, logger="src.yby.feed.service"):
        with pytest.raises(FeedServiceError) as excinfo:
            await service.ingest_propose_mqtt(
                f"{FEED_MQTT_PROPOSE_PREFIX}/twatch-s3",
                payload,
            )
    assert excinfo.value.status_code == 422
    joined = "\n".join(r.getMessage() for r in caplog.records)
    assert secret not in joined
    assert "evil" not in joined
    assert "SUPER_SECRET" not in joined
    assert "campos proibidos" not in joined
    assert "type=FeedServiceError" in joined
    assert "node_id=twatch-s3" in joined
    assert "size=" in joined
    assert "code=422" in joined
