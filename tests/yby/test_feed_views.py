"""R2.1 — projeção pura FeedItem → payload MQTT compacto (sem I/O)."""

from __future__ import annotations

import json

import pytest

from src.yby.feed.schemas import FeedItem
from src.yby.feed.views import (
    FEED_CARD_MAX_BYTES,
    compact_card_payload,
    compact_card_json,
    truncate_utf8,
)


def _item(**overrides: object) -> FeedItem:
    base = {
        "id": "card_timer_01",
        "source_node": "pc-hub",
        "category": "agent_suggestion",
        "summary": "Timer 600 s",
        "status": "pending",
        "action_payload": {"action": "noop"},
    }
    base.update(overrides)
    return FeedItem(**base)  # type: ignore[arg-type]


def test_truncate_utf8_respects_byte_budget() -> None:
    text = "á" * 20  # 2 bytes cada em UTF-8
    out = truncate_utf8(text, max_bytes=10)
    assert len(out.encode("utf-8")) <= 10
    assert out


def test_compact_card_payload_keys_and_status() -> None:
    payload = compact_card_payload(_item())
    assert payload["id"] == "card_timer_01"
    assert payload["src"] == "pc-hub"
    assert payload["cat"] == "agent_suggestion"
    assert payload["st"] == "pending"
    assert "title" in payload
    assert "body" in payload
    # Sem campos de aprovação / side-effect na projeção.
    for forbidden in ("approve", "approved", "requires_approval", "action_payload", "result"):
        assert forbidden not in payload


def test_compact_card_json_respects_byte_ceiling() -> None:
    long_summary = "Backup do vault " + ("x" * 800)
    raw = compact_card_json(_item(summary=long_summary), max_bytes=FEED_CARD_MAX_BYTES)
    assert len(raw.encode("utf-8")) <= FEED_CARD_MAX_BYTES
    data = json.loads(raw)
    assert data["id"] == "card_timer_01"
    assert len(data["body"]) < len(long_summary)


def test_compact_card_json_custom_ceiling() -> None:
    raw = compact_card_json(_item(summary="oi"), max_bytes=120)
    assert len(raw.encode("utf-8")) <= 120
    assert json.loads(raw)["title"]


def test_compact_card_json_raises_if_id_alone_exceeds_ceiling() -> None:
    with pytest.raises(ValueError):
        compact_card_json(_item(), max_bytes=8)
