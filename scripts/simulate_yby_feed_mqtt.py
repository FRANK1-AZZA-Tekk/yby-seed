#!/usr/bin/env python3
"""Publica cards de teste e lê decisões no Mosquitto local.

Sem nuvem e sem HTTP. O padrão é 127.0.0.1:1883.

  PYTHONPATH=. .venv/bin/python scripts/simulate_yby_feed_mqtt.py --self-check
  PYTHONPATH=. .venv/bin/python scripts/simulate_yby_feed_mqtt.py --publish --node twatch-s3
  PYTHONPATH=. .venv/bin/python scripts/simulate_yby_feed_mqtt.py --decide approve --node twatch-s3 --id card_01
  PYTHONPATH=. .venv/bin/python scripts/simulate_yby_feed_mqtt.py --listen --node twatch-s3 --seconds 5
"""

from __future__ import annotations

import argparse
import sys
import time
from typing import Any

from src.yby.feed.schemas import (
    FEED_CARD_MAX_BYTES,
    FeedDecision,
    example_card,
    feed_actions_topic,
    feed_cards_topic,
)


def _self_check() -> int:
    card = example_card()
    raw = card.compact_json()
    size = len(raw.encode("utf-8"))
    print(f"bytes={size} teto={FEED_CARD_MAX_BYTES}")
    print(raw)
    if size > FEED_CARD_MAX_BYTES:
        print("card acima do teto", file=sys.stderr)
        return 1
    return 0


def _client(host: str, port: int) -> Any:
    import paho.mqtt.client as mqtt

    if hasattr(mqtt, "CallbackAPIVersion"):
        client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    else:
        client = mqtt.Client()
    try:
        client.connect(host, port, keepalive=30)
    except OSError as exc:
        print(f"Mosquitto indisponível em {host}:{port} ({exc})", file=sys.stderr)
        raise SystemExit(1) from exc
    client.loop_start()
    return client


def _publish(host: str, port: int, node: str) -> int:
    card = example_card()
    raw = card.compact_json()
    topic = feed_cards_topic(node)
    client = _client(host, port)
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


def _decide(host: str, port: int, node: str, card_id: str, decision: str) -> int:
    body = FeedDecision(id=card_id, decision=decision, node=node)  # type: ignore[arg-type]
    raw = body.compact_json()
    topic = feed_actions_topic(node)
    client = _client(host, port)
    try:
        info = client.publish(topic, payload=raw, qos=1, retain=False)
        if hasattr(info, "wait_for_publish"):
            info.wait_for_publish(timeout=5.0)
    finally:
        client.loop_stop()
        client.disconnect()
    print(f"publicado {topic}")
    print(raw)
    return 0


def _listen(host: str, port: int, node: str, seconds: float) -> int:
    topic = feed_actions_topic(node)
    seen: list[str] = []

    def _on_message(_client: Any, _userdata: Any, message: Any) -> None:
        text = message.payload.decode("utf-8", errors="replace")
        seen.append(text)
        print(f"{message.topic} {text}")

    client = _client(host, port)
    client.on_message = _on_message
    client.subscribe(topic, qos=1)
    deadline = time.monotonic() + seconds
    try:
        while time.monotonic() < deadline:
            time.sleep(0.1)
    finally:
        client.loop_stop()
        client.disconnect()
    print(f"ações={len(seen)} tópico={topic}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Simulador MQTT local do YBY Agent Feed")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--node", default="twatch-s3")
    parser.add_argument("--id", default="card_01")
    parser.add_argument("--seconds", type=float, default=5.0)
    parser.add_argument("--decide", choices=("approve", "dismiss"))
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--listen", action="store_true")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args(argv)

    if args.self_check or not (args.publish or args.listen or args.decide):
        code = _self_check()
        if not (args.publish or args.listen or args.decide):
            return code
        if code != 0:
            return code
    if args.publish:
        _publish(args.host, args.port, args.node)
    if args.decide:
        _decide(args.host, args.port, args.node, args.id, args.decide)
    if args.listen:
        _listen(args.host, args.port, args.node, args.seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
