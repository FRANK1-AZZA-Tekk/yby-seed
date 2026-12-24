"""Fase 2 — embedding só em evento textual e dimensão configurada."""

from __future__ import annotations

import sys
from types import ModuleType
from unittest.mock import MagicMock, patch

import httpx
import pytest

if "lancedb" not in sys.modules:
    sys.modules["lancedb"] = ModuleType("lancedb")
    sys.modules["lancedb"].connect = MagicMock()

from src.gateway import fastapi_mqtt_bridge as bridge  # noqa: E402
from src.gateway.config import Settings, load_settings  # noqa: E402


NUMERIC = {
    "device_id": "watch-001",
    "timestamp": "2026-12-24T00:00:00Z",
    "metrics": {"heart_rate": 72, "battery": 90, "steps": 1200},
}

TEXTUAL = {
    "device_id": "watch-001",
    "timestamp": "2026-12-24T00:00:01Z",
    "metrics": {"heart_rate": 88},
    "text": "usuário relatou tontura após esforço",
}


class RecordingDB:
    def __init__(self) -> None:
        self.metrics: list[dict] = []
        self.vectors: list[dict] = []

    async def insert_metrics(self, data: dict) -> None:
        self.metrics.append(data)

    async def insert_vector(self, data: dict) -> None:
        self.vectors.append(data)

    async def insert(self, data: dict) -> None:
        await self.insert_metrics(data)
        if data.get("vector") is not None:
            await self.insert_vector(
                {
                    "device_id": data["device_id"],
                    "timestamp": data["timestamp"],
                    "text": "legacy",
                    "vector": data["vector"],
                }
            )


@pytest.mark.asyncio
async def test_telemetria_numerica_grava_tabela_sem_embedding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = RecordingDB()
    monkeypatch.setattr(bridge, "db_client", db)
    called = {"n": 0}

    def _boom(_features: dict, **_kwargs: object) -> list[float]:
        called["n"] += 1
        raise AssertionError("telemetria numérica não deve gerar embedding")

    monkeypatch.setattr(bridge, "generate_embedding", _boom)
    await bridge.process_batch([NUMERIC])
    assert called["n"] == 0
    assert len(db.metrics) == 1
    assert db.metrics[0]["device_id"] == "watch-001"
    assert db.vectors == []


@pytest.mark.asyncio
async def test_evento_textual_gera_embedding(monkeypatch: pytest.MonkeyPatch) -> None:
    db = RecordingDB()
    monkeypatch.setattr(bridge, "db_client", db)
    monkeypatch.setattr(bridge, "generate_embedding", lambda _features, **_k: [0.2] * 384)
    await bridge.process_batch([TEXTUAL])
    assert len(db.metrics) == 1
    assert len(db.vectors) == 1
    assert db.vectors[0]["text"] == TEXTUAL["text"]
    assert len(db.vectors[0]["vector"]) == 384


def test_fallback_respeita_dimensao_configurada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bridge, "settings", Settings(EMBEDDING_DIM=16, GATEWAY_TOKEN="tok"))
    with patch("src.gateway.fastapi_mqtt_bridge.httpx.post", side_effect=httpx.ConnectError("offline")):
        vec = bridge.generate_embedding({"text": "nota"}, allow_fallback=True)
    assert len(vec) == 16


def test_embedding_dimensao_errada_falha_explicitamente(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bridge, "settings", Settings(EMBEDDING_DIM=384, GATEWAY_TOKEN="tok"))
    fake_resp = MagicMock()
    fake_resp.raise_for_status = MagicMock()
    fake_resp.json.return_value = {"embedding": [0.1] * 8}
    with patch("src.gateway.fastapi_mqtt_bridge.httpx.post", return_value=fake_resp):
        with pytest.raises(RuntimeError, match="dimens"):
            bridge.generate_embedding({"text": "consulta"}, allow_fallback=False)


def test_load_settings_le_dimensao_do_ambiente() -> None:
    settings = load_settings({"GATEWAY_EMBEDDING_DIM": "128"})
    assert settings.EMBEDDING_DIM == 128


@pytest.mark.asyncio
async def test_carga_leve_lote_numerico_sem_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    db = RecordingDB()
    monkeypatch.setattr(bridge, "db_client", db)
    monkeypatch.setattr(
        bridge,
        "generate_embedding",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("LLM/embed não deve rodar")),
    )
    batch = [
        {
            "device_id": f"watch-{i:03d}",
            "timestamp": "2026-12-24T00:00:00Z",
            "metrics": {"heart_rate": 60 + (i % 20), "battery": 80},
        }
        for i in range(200)
    ]
    await bridge.process_batch(batch)
    assert len(db.metrics) == 200
    assert db.vectors == []
