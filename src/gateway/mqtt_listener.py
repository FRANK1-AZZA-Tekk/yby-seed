"""
MQTT Listener — Subscriber assíncrono com auto-reconnect

Responsabilidade:
- Assinar tópicos MQTT (yby/telemetry/#)
- Enfileirar mensagens para processamento (backpressure)
- Auto-reconnect com backoff exponencial
- Last Will Testament (LWT) para detectar desconexões

Arquitetura:
[MQTT Broker] → [paho.mqtt.client] → [on_message callback] → [asyncio.Queue]

Backoff exponencial:
- reconnect_timeout_ms=1000 (inicial)
- reconnect_timeout_ms *= 2 (após cada falha)
- reconnect_timeout_ms_max=60000 (máximo 60s)

Licença: MIT
"""

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Callable

import paho.mqtt.client as mqtt
from pydantic import BaseModel, Field, ValidationError, field_validator

from .config import settings

logger = logging.getLogger(__name__)

MQTT_TELEMETRY_FILTER = "yby/telemetry/#"

mqtt_runtime: dict[str, Any] = {
    "status": "idle",
    "connected": False,
    "last_error": None,
    "reconnects": 0,
}


class TelemetryPayload(BaseModel):
    """Contrato mínimo de telemetria com limites de tamanho."""

    device_id: str = Field(min_length=1, max_length=128)
    timestamp: str = Field(min_length=1, max_length=64)
    metrics: dict[str, Any]
    context: dict[str, Any] = Field(default_factory=dict)
    text: str | None = Field(default=None, max_length=4000)

    @field_validator("device_id", "timestamp")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("campo obrigatório vazio")
        return cleaned

    @field_validator("metrics")
    @classmethod
    def _metrics_limited(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(value) > 64:
            raise ValueError("metrics excede 64 chaves")
        return value


def parse_telemetry_payload(data: dict[str, Any]) -> dict[str, Any]:
    payload = TelemetryPayload.model_validate(data)
    parsed = payload.model_dump()
    if "_metadata" in data:
        parsed["_metadata"] = data["_metadata"]
    return parsed


def _set_mqtt_state(**fields: Any) -> None:
    mqtt_runtime.update(fields)


def _configure_mqtt_security(client: Any) -> None:
    if settings.MQTT_USERNAME:
        client.username_pw_set(settings.MQTT_USERNAME, settings.MQTT_PASSWORD or "")
    if settings.MQTT_USE_TLS:
        tls_kwargs: dict[str, Any] = {}
        if settings.MQTT_CA_CERTS:
            tls_kwargs["ca_certs"] = settings.MQTT_CA_CERTS
        if settings.MQTT_CERTFILE:
            tls_kwargs["certfile"] = settings.MQTT_CERTFILE
        if settings.MQTT_KEYFILE:
            tls_kwargs["keyfile"] = settings.MQTT_KEYFILE
        client.tls_set(**tls_kwargs)
        if settings.MQTT_TLS_INSECURE:
            client.tls_insecure_set(True)


async def mqtt_listener(queue: asyncio.Queue[Any]) -> None:
    """
    Subscriber MQTT assíncrono com ciclo de vida completo (encerra loop no cancelamento).

    Args:
        queue: asyncio.Queue para enfileirar mensagens (backpressure)
    """
    logger.info("📡 Iniciando MQTT listener...")
    _set_mqtt_state(status="connecting", connected=False)

    loop = asyncio.get_running_loop()
    client_kwargs: dict[str, Any] = {
        "client_id": settings.MQTT_CLIENT_ID,
        "clean_session": False,  # Manter sessão para QoS 2
        "userdata": {"queue": queue, "loop": loop},
    }
    if hasattr(mqtt, "CallbackAPIVersion"):
        client_kwargs["callback_api_version"] = mqtt.CallbackAPIVersion.VERSION2
    client = mqtt.Client(**client_kwargs)

    # Callbacks
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.on_subscribe = on_subscribe

    _configure_mqtt_security(client)

    # Auto-reconnect com backoff exponencial (assinatura paho: min_delay, max_delay)
    client.reconnect_delay_set(
        min_delay=1,
        max_delay=60,
    )

    # Last Will Testament (LWT)
    client.will_set(
        topic="yby/status",
        payload=f"{settings.MQTT_CLIENT_ID} offline",
        qos=1,
        retain=True,
    )

    # Conectar e manter ativo até cancelamento do lifespan
    started = False
    try:
        # connect() do Paho é bloqueante — fora do event loop.
        await asyncio.to_thread(
            lambda: client.connect(
                host=settings.MQTT_BROKER_HOST,
                port=settings.MQTT_BROKER_PORT,
                keepalive=60,
            )
        )
        client.loop_start()
        started = True
        logger.info("✅ MQTT listener conectado")
        await asyncio.Event().wait()
    except asyncio.CancelledError:
        logger.info("🛑 Encerrando MQTT listener...")
        _set_mqtt_state(status="stopped", connected=False)
        raise
    except Exception as e:
        logger.error(f"❌ Erro ao conectar MQTT: {e}")
        _set_mqtt_state(status="error", connected=False, last_error=type(e).__name__)
        raise
    finally:
        if started:
            try:
                client.loop_stop()
            finally:
                client.disconnect()
        if mqtt_runtime.get("status") != "stopped":
            _set_mqtt_state(connected=False)


async def mqtt_listener_supervised(queue: asyncio.Queue[Any]) -> None:
    """Mantém o listener vivo com reconexão e backoff exponencial."""

    delay = 1.0
    while True:
        try:
            _set_mqtt_state(status="connecting")
            await mqtt_listener(queue)
            delay = 1.0
        except asyncio.CancelledError:
            _set_mqtt_state(status="stopped", connected=False)
            raise
        except Exception as exc:
            mqtt_runtime["reconnects"] = int(mqtt_runtime.get("reconnects") or 0) + 1
            _set_mqtt_state(
                status="reconnecting",
                connected=False,
                last_error=type(exc).__name__,
            )
            logger.error("MQTT listener caiu (%s); nova tentativa em %.0fs", type(exc).__name__, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60.0)


def on_connect(client, userdata, flags, reason_code, properties=None):
    """Callback VERSION2: conexão estabelecida."""
    del userdata, flags, properties
    if reason_code == 0:
        logger.info("✅ MQTT conectado com sucesso")

        _set_mqtt_state(status="connected", connected=True, last_error=None)
        # Assinar só telemetria; yby/status é LWT/publicação, não ingestão.
        client.subscribe(MQTT_TELEMETRY_FILTER, qos=1)
        logger.info("📥 Assinando tópicos: %s", MQTT_TELEMETRY_FILTER)

        # Publicar status online
        client.publish(
            topic="yby/status",
            payload=f"{settings.MQTT_CLIENT_ID} online",
            qos=1,
            retain=True,
        )

    else:
        logger.error("❌ Falha ao conectar MQTT: rc=%s", reason_code)


def on_disconnect(client, userdata, disconnect_flags, reason_code, properties=None):
    """Callback VERSION2: desconexão detectada."""
    del client, userdata, disconnect_flags, properties
    _set_mqtt_state(connected=False, status="disconnected")
    if reason_code != 0:
        logger.warning("⚠️  MQTT desconectado inesperadamente: rc=%s", reason_code)
        # Auto-reconnect será acionado automaticamente


def on_subscribe(client, userdata, mid, reason_codes, properties=None):
    """Callback VERSION2: subscrição confirmada."""
    del client, userdata, properties
    logger.info("✅ Subscrição confirmada: mid=%s, qos=%s", mid, reason_codes)


def enqueue_mqtt_payload(
    loop: asyncio.AbstractEventLoop,
    queue: asyncio.Queue[Any],
    data: dict[str, Any],
    *,
    on_dropped: Callable[[], None] | None = None,
) -> None:
    """
    Agenda ``put_nowait`` no loop asyncio (seguro a partir da thread do Paho).
    """

    def _put() -> None:
        try:
            queue.put_nowait(data)
        except asyncio.QueueFull:
            if on_dropped is not None:
                on_dropped()
            else:
                logger.warning("iot_mqtt_gateway_queue_drop", extra={"queue_size": queue.qsize()})

    if loop.is_closed():
        logger.debug("iot_mqtt_gateway_loop_closed")
        return
    try:
        loop.call_soon_threadsafe(_put)
    except RuntimeError:
        logger.debug("iot_mqtt_gateway_loop_closed")


_MAX_MQTT_PAYLOAD_BYTES = 256_000


def on_message(client, userdata, msg) -> None:
    """
    Callback: mensagem recebida (thread do Paho).

    Enfileira via ``call_soon_threadsafe`` para o ``asyncio.Queue`` do worker.
    """
    del client
    queue: asyncio.Queue[Any] = userdata["queue"]
    loop: asyncio.AbstractEventLoop = userdata["loop"]

    try:
        raw = msg.payload or b""
        if len(raw) > _MAX_MQTT_PAYLOAD_BYTES:
            logger.warning(
                "iot_mqtt_gateway_payload_too_large",
                extra={"size": len(raw), "topic": getattr(msg, "topic", "")},
            )
            return
        topic = str(getattr(msg, "topic", "") or "")
        if topic == "yby/status" or not (
            topic == "yby/telemetry" or topic.startswith("yby/telemetry/")
        ):
            logger.warning("iot_mqtt_gateway_topic_rejected", extra={"topic": topic})
            return
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            logger.warning("iot_mqtt_gateway_invalid_payload_type")
            return
        try:
            data = parse_telemetry_payload(data)
        except ValidationError:
            logger.warning("iot_mqtt_gateway_invalid_telemetry", extra={"topic": topic})
            return
        data["_metadata"] = {
            "topic": topic,
            "qos": msg.qos,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        enqueue_mqtt_payload(loop, queue, data)
        logger.debug("iot_mqtt_gateway_enqueued", extra={"topic": msg.topic})
    except Exception as e:
        logger.error("iot_mqtt_gateway_parse_error", extra={"error_type": type(e).__name__})
