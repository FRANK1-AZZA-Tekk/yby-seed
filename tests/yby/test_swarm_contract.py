"""Contrato do enxame: schema JSON, validador hub-side e header C++."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from src.yby.swarm.schemas import (
    TOPIC_SWARM_INTENT_PREFIX,
    SwarmIntent,
    swarm_intent_topic,
)

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "schemas" / "swarm_intent.schema.json"
HEADER_PATH = ROOT / "firmware" / "common" / "yby_swarm_protocol.h"

EXAMPLE = {
    "sensor": "yby-glass-01",
    "confidence": 0.96,
    "intent": "capture_context",
    "args": {"mode": "vision_note"},
    "execution_node": "yby-core",
    "transport": "mqtt",
}


def _schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def test_schema_file_is_closed_and_matches_example() -> None:
    schema = _schema()
    assert schema["additionalProperties"] is False
    assert schema["required"] == [
        "sensor",
        "confidence",
        "intent",
        "args",
        "execution_node",
        "transport",
    ]
    assert schema["properties"]["transport"]["enum"] == ["mqtt", "ble", "lora"]
    assert schema["examples"][0] == EXAMPLE
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(EXAMPLE)
    SwarmIntent.model_validate(EXAMPLE)


def test_topic_and_roundtrip() -> None:
    assert TOPIC_SWARM_INTENT_PREFIX == "yby/swarm/intent/"
    assert swarm_intent_topic("yby-glass-01") == "yby/swarm/intent/yby-glass-01"
    parsed = SwarmIntent.model_validate(EXAMPLE)
    again = SwarmIntent.model_validate(parsed.model_dump())
    assert again.sensor == "yby-glass-01"
    assert again.execution_node == "yby-core"
    assert again.args == {"mode": "vision_note"}


@pytest.mark.parametrize(
    "patch",
    [
        {"confidence": 1.2},
        {"confidence": -0.01},
        {"transport": "wifi"},
        {"intent": "run_shell"},
        {"sensor": "YBY Glass"},
        {"args": {"nested": {"mode": "x"}}},
        {"extra": True},
    ],
)
def test_rejects_invalid_envelope(patch: dict) -> None:
    payload = dict(EXAMPLE)
    payload.update(patch)
    with pytest.raises(ValidationError):
        SwarmIntent.model_validate(payload)
    errors = list(Draft202012Validator(_schema()).iter_errors(payload))
    assert errors


def test_rejects_missing_field() -> None:
    payload = dict(EXAMPLE)
    del payload["transport"]
    with pytest.raises(ValidationError):
        SwarmIntent.model_validate(payload)


def test_lora_budget_rejects_oversized_args() -> None:
    payload = dict(EXAMPLE)
    payload["transport"] = "lora"
    payload["args"] = {f"k{i}": "x" * 64 for i in range(8)}
    with pytest.raises(ValidationError):
        SwarmIntent.model_validate(payload)


def test_header_declares_codec_and_limits() -> None:
    text = HEADER_PATH.read_text(encoding="utf-8")
    for needle in (
        "yby/swarm/intent/",
        "ArduinoJson",
        "bool deserialize(",
        "size_t serialize(",
        "topic_for_node",
        "kLoraMaxBytes = 220",
        "kBleMaxBytes = 180",
        "kMqttMaxBytes = 1024",
        "capture_context",
    ):
        assert needle in text
    assert "INMP441" not in text
    assert "0x400000" not in text
