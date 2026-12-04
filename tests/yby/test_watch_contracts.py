"""W0: contratos MQTT/Pydantic do Watch permanecem no seed; firmware fora."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.yby.audio.schemas import (
    TOPIC_AUDIO_STATE,
    TOPIC_TWATCH_CMD,
    TOPIC_TWATCH_TELEMETRY,
    TOPIC_TWATCH_VOICE,
    AudioStateEvent,
    TWatchCommand,
    TWatchTelemetry,
    TWatchVoiceEnvelope,
)


def test_watch_mqtt_topics_estaveis() -> None:
    assert TOPIC_AUDIO_STATE == "yby/audio/state"
    assert TOPIC_TWATCH_TELEMETRY == "yby/nodes/twatch/telemetry"
    assert TOPIC_TWATCH_CMD == "yby/nodes/twatch/cmd"
    assert TOPIC_TWATCH_VOICE == "yby/nodes/twatch/voice"


def test_twatch_telemetry_roundtrip() -> None:
    raw = TWatchTelemetry(
        device_id="twatch-s3-plus-1",
        battery_pct=87,
        charging=False,
        wifi_rssi=-54,
        state="idle",
    ).model_dump()
    again = TWatchTelemetry.model_validate(raw)
    assert again.device_id == "twatch-s3-plus-1"
    assert again.battery_pct == 87


def test_twatch_command_accepts_palette_and_rejects_unknown() -> None:
    default = TWatchCommand(command="display_text", text="ok")
    assert default.accent_color == "#FFFFFF"
    legacy = TWatchCommand(command="display_text", text="ok", accent_color="#00FF66")
    assert legacy.command == "display_text"
    assert legacy.accent_color == "#00FF66"  # leitura legado OK
    with pytest.raises(ValidationError):
        TWatchCommand(command="display_text", text="x", accent_color="#FF0000")


def test_voice_envelope_sempre_private_sem_audio_no_mvp() -> None:
    env = TWatchVoiceEnvelope(
        device_id="twatch-s3-plus-1",
        transcript="Resumo do dia",
        audio_b64=None,
    )
    assert env.sensitivity == "private"
    assert env.audio_b64 is None
    with pytest.raises(ValidationError):
        TWatchVoiceEnvelope(device_id="x", transcript="y", sensitivity="public")


def test_audio_state_event_retain_contract() -> None:
    event = AudioStateEvent(state="listening", detail="baseus")
    assert event.source_node == "desktop-yby"
    assert event.state == "listening"
