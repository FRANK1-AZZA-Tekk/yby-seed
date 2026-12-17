"""Projeção pura FeedItem → payload MQTT compacto (watch/deck).

Sem estado e sem I/O. O firmware LVGL fica no yby-watch (D16).
"""

from __future__ import annotations

import json
from typing import Any

from src.yby.feed.schemas import FeedItem

FEED_CARD_MAX_BYTES = 512
_TITLE_MAX_BYTES = 48
_BODY_MAX_BYTES = 160


def truncate_utf8(text: str, *, max_bytes: int) -> str:
    """Corta texto sem partir um codepoint UTF-8 além do orçamento em bytes."""

    if max_bytes < 1:
        return ""
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    cut = raw[:max_bytes]
    while cut:
        try:
            return cut.decode("utf-8")
        except UnicodeDecodeError:
            cut = cut[:-1]
    return ""


def compact_card_payload(
    item: FeedItem,
    *,
    title_max_bytes: int = _TITLE_MAX_BYTES,
    body_max_bytes: int = _BODY_MAX_BYTES,
) -> dict[str, Any]:
    """Dicionário compacto (só leitura) a partir de um card persistido."""

    summary = item.summary.strip() or item.category
    title = truncate_utf8(summary, max_bytes=title_max_bytes)
    body = truncate_utf8(summary, max_bytes=body_max_bytes)
    return {
        "id": item.id,
        "src": item.source_node,
        "cat": item.category,
        "title": title,
        "body": body,
        "st": item.status,
    }


def compact_card_json(
    item: FeedItem,
    *,
    max_bytes: int = FEED_CARD_MAX_BYTES,
) -> str:
    """JSON compacto ≤ `max_bytes` UTF-8; trunca title/body até caber."""

    if max_bytes < 1:
        raise ValueError("max_bytes deve ser >= 1")

    title_budget = _TITLE_MAX_BYTES
    body_budget = _BODY_MAX_BYTES
    for _ in range(64):
        payload = compact_card_payload(
            item,
            title_max_bytes=max(1, title_budget),
            body_max_bytes=max(1, body_budget),
        )
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        size = len(raw.encode("utf-8"))
        if size <= max_bytes:
            return raw
        # Encolhe o maior campo de texto primeiro.
        if body_budget > title_budget and body_budget > 1:
            body_budget = max(1, body_budget // 2)
        elif title_budget > 1:
            title_budget = max(1, title_budget // 2)
        else:
            break

    # Última tentativa: só id/src/cat/st (sem texto longo).
    minimal = {
        "id": item.id,
        "src": item.source_node,
        "cat": item.category,
        "title": "",
        "body": "",
        "st": item.status,
    }
    raw = json.dumps(minimal, ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode("utf-8")) > max_bytes:
        raise ValueError(
            f"projeção do card {item.id} excede teto de {max_bytes} bytes"
        )
    return raw
