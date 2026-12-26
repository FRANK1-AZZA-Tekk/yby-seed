"""Fase 1 — contrato MQTT/HTTP do gateway (tópico, schema, lote, health)."""

from __future__ import annotations

import asyncio
import json
import sys
from types import ModuleType
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

if "lancedb" not in sys.modules:
    sys.modules["lancedb"] = ModuleType("lancedb")
    sys.modules["lancedb"].connect = MagicMock()

from src.gateway import fastapi_mqtt_bridge as bridge  # noqa: E402
from src.gateway.config import Settings  # noqa: E402
from src.gateway.mqtt_listener import on_connect, on_disconnect, on_message  # noqa: E402


@pytest.mark.asyncio
async def test_payload_sem_metrics_nao_enfileira() -> None:
    queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=5)
    loop = asyncio.get_running_loop()
    userdata = {"queue": queue, "loop": loop}
    body = {"device_id": "w1", "timestamp": "2026-12-24T00:00:00Z"}
    msg = MagicMock(
        topic="yby/telemetry",
        payload=json.dumps(body).encode("utf-8"),
        qos=1,
    )
    on_message(MagicMock(), userdata, msg)
    await asyncio.sleep(0.02)
    assert queue.qsize() == 0


@pytest.mark.asyncio
async def test_status_e_topico_fora_de_telemetria_sao_ignorados() -> None:
    queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=5)
    loop = asyncio.get_running_loop()
    userdata = {"queue": queue, "loop": loop}
    body = {
        "device_id": "w1",
        "timestamp": "2026-12-24T00:00:00Z",
        "metrics": {"heart_rate": 70},
    }
    for topic in ("yby/status", "yby/cockpit/action"):
        msg = MagicMock(topic=topic, payload=json.dumps(body).encode("utf-8"), qos=1)
        on_message(MagicMock(), userdata, msg)
    await asyncio.sleep(0.02)
    assert queue.qsize() == 0


def test_on_connect_assina_somente_telemetria() -> None:
    client = MagicMock()
    on_connect(client, {}, None, 0, None)
    topics = [call.args[0] if call.args else call.kwargs.get("topic") for call in client.subscribe.call_args_list]
    flat = []
    for item in topics:
        if isinstance(item, list):
            flat.extend(item)
        else:
            flat.append(item)
    assert flat
    assert all(str(t).startswith("yby/telemetry") for t in flat)
    assert not any(str(t) in {"yby/#", "yby/status"} for t in flat)


def test_on_connect_v2_reasoncode_sucesso_e_falha() -> None:
    from paho.mqtt.packettypes import PacketTypes
    from paho.mqtt.reasoncodes import ReasonCode

    ok = ReasonCode(PacketTypes.CONNACK, identifier=0)
    refused = ReasonCode(PacketTypes.CONNACK, identifier=135)  # Not authorized (MQTT5)

    client_ok = MagicMock()
    on_connect(client_ok, {}, None, ok, None)
    client_ok.subscribe.assert_called()

    client_fail = MagicMock()
    on_connect(client_fail, {}, None, refused, None)
    client_fail.subscribe.assert_not_called()
    client_fail.publish.assert_not_called()


def test_on_disconnect_v2_marca_desconectado() -> None:
    from src.gateway import mqtt_listener as listener_mod

    listener_mod.mqtt_runtime["connected"] = True
    on_disconnect(MagicMock(), {}, None, 0, None)
    assert listener_mod.mqtt_runtime["connected"] is False
    assert listener_mod.mqtt_runtime["status"] == "disconnected"


@pytest.mark.asyncio
async def test_lote_misto_insere_mensagem_valida(monkeypatch: pytest.MonkeyPatch) -> None:
    inserted: list[dict] = []

    class FakeDB:
        async def insert_metrics(self, data: dict) -> None:
            inserted.append(data)

        async def insert(self, data: dict) -> None:
            await self.insert_metrics(data)

    monkeypatch.setattr(bridge, "db_client", FakeDB())
    monkeypatch.setattr(bridge, "generate_embedding", lambda _features: [0.1] * 384)

    mixed = [
        {"device_id": "bad", "timestamp": "t"},
        {
            "device_id": "watch-ok",
            "timestamp": "2026-12-24T00:00:00Z",
            "metrics": {"heart_rate": 71, "battery": 80},
        },
    ]
    await bridge.process_batch(mixed)
    assert len(inserted) == 1
    assert inserted[0]["device_id"] == "watch-ok"


def test_health_reflete_estado_mqtt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bridge, "settings", Settings(GATEWAY_TOKEN="tok-gw"))
    client = TestClient(bridge.app)
    body = client.get("/health").json()
    assert "mqtt" in body
    assert "connected" in body["mqtt"] or "status" in body["mqtt"]


def test_telemetry_http_rejeita_payload_sem_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bridge, "settings", Settings(GATEWAY_TOKEN="tok-gw"))
    client = TestClient(bridge.app)
    res = client.post(
        "/telemetry",
        json={"device_id": "w1", "timestamp": "t"},
        headers={"Authorization": "Bearer tok-gw"},
    )
    assert res.status_code == 400
