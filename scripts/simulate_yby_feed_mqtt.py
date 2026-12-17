#!/usr/bin/env python3
"""Piloto offline do Agent Feed via MQTT propose + HTTP approve/revert.

Sem hardware. O padrão `--pilot` usa FeedService + barramento in-memory e
HTTP autenticado (token de teste). Mosquitto real é opcional (`--publish`).

  PYTHONPATH=. .venv/bin/python scripts/simulate_yby_feed_mqtt.py --pilot
  PYTHONPATH=. .venv/bin/python scripts/simulate_yby_feed_mqtt.py --self-check
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from src.yby.app import create_mesh_app
from src.yby.audio.mqtt_bus import InMemoryMqttBus
from src.yby.extensions.intent_control import SystemIntentController
from src.yby.feed.schemas import FeedItem
from src.yby.feed.service import (
    FEED_MQTT_PROPOSE_PREFIX,
    FeedService,
)
from src.yby.feed.store import FeedStore
from src.yby.feed.views import FEED_CARD_MAX_BYTES, compact_card_json


TIMER_SECONDS = 600
DEFAULT_TOKEN = "yby-feed-pilot-token"


def _timer_propose_body() -> dict[str, Any]:
    return {
        "category": "agent_suggestion",
        "summary": f"timer {TIMER_SECONDS} s",
        "idempotency_key": f"pilot-timer-{TIMER_SECONDS}-v1",
        "action_payload": {
            "action": "system_intent",
            "params": {
                "key": "feed_verbosity",
                "value": "quiet",
                "reason": f"pilot-timer-{TIMER_SECONDS}",
            },
        },
    }


def _self_check() -> int:
    item = FeedItem(
        id="pilot_timer",
        source_node="twatch-s3",
        category="agent_suggestion",
        summary=f"timer {TIMER_SECONDS} s",
        status="pending",
        action_payload={"action": "noop"},
    )
    raw = compact_card_json(item)
    size = len(raw.encode("utf-8"))
    print(f"bytes={size} teto={FEED_CARD_MAX_BYTES}")
    print(raw)
    if size > FEED_CARD_MAX_BYTES:
        print("card acima do teto", file=sys.stderr)
        return 1
    return 0


async def _run_pilot(*, db_path: Path, token: str) -> int:
    bus = InMemoryMqttBus()
    intent = SystemIntentController(
        state_path=db_path.with_suffix(".intent.json"),
        initial={"feed_verbosity": "normal"},
    )
    service = FeedService(store=FeedStore(db_path), mqtt_bus=bus, intent=intent)
    await service.ensure_ready()

    topic = f"{FEED_MQTT_PROPOSE_PREFIX}/twatch-s3"
    body = _timer_propose_body()
    item = await service.ingest_propose_mqtt(topic, json.dumps(body))
    print(f"1) propose → {item.id} status={item.status}")
    if item.status != "pending":
        print("esperado pending", file=sys.stderr)
        return 1

    app = create_mesh_app(feed_service=service, feed_token=token)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token}"}

    approved = client.post(f"/api/v1/feed/{item.id}/approve", headers=headers, json={})
    print(f"2) approve HTTP → {approved.status_code} {approved.json()['item']['status']}")
    if approved.status_code != 200 or approved.json()["item"]["status"] != "done":
        return 1
    if intent.get("feed_verbosity") != "quiet":
        print("execução simulada não aplicou system_intent", file=sys.stderr)
        return 1
    print("3) execução simulada (system_intent) ok")

    reverted = client.post(f"/api/v1/feed/{item.id}/revert", headers=headers, json={})
    print(f"4) revert HTTP → {reverted.status_code} {reverted.json()['item']['status']}")
    if reverted.status_code != 200 or reverted.json()["item"]["status"] != "reverted":
        return 1
    if intent.get("feed_verbosity") != "normal":
        print("revert não restaurou old_value", file=sys.stderr)
        return 1
    print("piloto timer 600 s: OK")
    return 0


def _publish_optional(host: str, port: int, node: str) -> int:
    """Publica propose no Mosquitto local se disponível (não usado no E2E)."""

    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        print("paho-mqtt ausente; use --pilot", file=sys.stderr)
        return 1

    topic = f"{FEED_MQTT_PROPOSE_PREFIX}/{node}"
    raw = json.dumps(_timer_propose_body(), ensure_ascii=False, separators=(",", ":"))
    if hasattr(mqtt, "CallbackAPIVersion"):
        client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    else:
        client = mqtt.Client()
    try:
        client.connect(host, port, keepalive=30)
    except OSError as exc:
        print(f"Mosquitto indisponível em {host}:{port} ({exc})", file=sys.stderr)
        return 1
    client.loop_start()
    try:
        info = client.publish(topic, payload=raw, qos=1, retain=False)
        if hasattr(info, "wait_for_publish"):
            info.wait_for_publish(timeout=5.0)
    finally:
        client.loop_stop()
        client.disconnect()
    print(f"publicado {topic} ({len(raw.encode('utf-8'))} bytes)")
    print(raw)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Piloto MQTT local do YBY Agent Feed")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--node", default="twatch-s3")
    parser.add_argument("--token", default=DEFAULT_TOKEN)
    parser.add_argument("--db", default="")
    parser.add_argument("--pilot", action="store_true", help="E2E in-process (sem broker)")
    parser.add_argument("--publish", action="store_true", help="Publica propose no Mosquitto")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args(argv)

    if args.self_check and not args.pilot and not args.publish:
        return _self_check()

    if args.pilot or not (args.publish or args.self_check):
        if args.self_check:
            code = _self_check()
            if code != 0:
                return code
        db = Path(args.db) if args.db else Path(tempfile.mkdtemp()) / "pilot_feed.sqlite3"
        db.parent.mkdir(parents=True, exist_ok=True)
        return asyncio.run(_run_pilot(db_path=db, token=args.token))

    if args.publish:
        return _publish_optional(args.host, args.port, args.node)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
