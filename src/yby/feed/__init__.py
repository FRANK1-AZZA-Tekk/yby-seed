"""YBY Agent Feed — contrato e publicação MQTT local para nós embarcados."""

from __future__ import annotations

from src.yby.feed.api import create_feed_app, create_feed_router
from src.yby.feed.schemas import (
    FEED_CARD_MAX_BYTES,
    FEED_RING_CAPACITY,
    NODE_TWATCH,
    NODE_YBYDECK,
    TOPIC_FEED_BROADCAST,
    FeedCard,
    FeedDecision,
    card_wants_haptic,
    feed_actions_topic,
    feed_cards_topic,
    mqtt_backoff_ms,
)
from src.yby.feed.service import FeedHub

__all__ = [
    "FEED_CARD_MAX_BYTES",
    "FEED_RING_CAPACITY",
    "NODE_TWATCH",
    "NODE_YBYDECK",
    "TOPIC_FEED_BROADCAST",
    "FeedCard",
    "FeedDecision",
    "FeedHub",
    "card_wants_haptic",
    "create_feed_app",
    "create_feed_router",
    "feed_actions_topic",
    "feed_cards_topic",
    "mqtt_backoff_ms",
]
