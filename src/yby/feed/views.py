"""Estado de tela que o firmware LVGL deve reproduzir. Sem desenho aqui (D16).

Cores de produto no device: `YBY_HEX_*` (monócromo U0). APROVAR = texto
`YBY_HEX_BG` sobre fundo `YBY_HEX_FG`. DISPENSAR = `YBY_HEX_MUTED`.
O verde `#00FF66` não é token de produto.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from src.yby.feed.ring import FeedRing
from src.yby.feed.schemas import (
    DECK_COLUMN_LIMIT,
    DECK_STATUS_NODES,
    FeedCard,
    FeedDecision,
    card_wants_haptic,
    require_node_id,
)


@dataclass(frozen=True)
class WatchFeedView:
    """Um card por vez no T-Watch. `mqtt_online` é o ponto discreto no topo."""

    card: FeedCard | None
    index: int
    count: int
    mqtt_online: bool

    @property
    def haptic(self) -> bool:
        return self.card is not None and card_wants_haptic(self.card.cat)


@dataclass(frozen=True)
class DeckFeedView:
    """Split-view do YBYdeck: até 4 cards à esquerda, detalhe à direita."""

    column: tuple[FeedCard, ...]
    detail: FeedCard | None
    nodes: dict[str, str]


def watch_view(ring: FeedRing, *, mqtt_online: bool) -> WatchFeedView:
    cards = ring.cards
    if not cards:
        return WatchFeedView(card=None, index=0, count=0, mqtt_online=mqtt_online)
    return WatchFeedView(
        card=cards[ring.cursor],
        index=ring.cursor,
        count=len(cards),
        mqtt_online=mqtt_online,
    )


def deck_view(ring: FeedRing, presence: Mapping[str, bool]) -> DeckFeedView:
    cards = ring.cards
    newest_first = tuple(reversed(cards))[:DECK_COLUMN_LIMIT]
    detail = cards[ring.cursor] if cards else None
    nodes = {
        name: "online" if presence.get(name) else "offline" for name in DECK_STATUS_NODES
    }
    return DeckFeedView(column=newest_first, detail=detail, nodes=nodes)


def watch_decision(ring: FeedRing, node_id: str, *, approve: bool) -> FeedDecision | None:
    """Toque APROVAR ou DISPENSAR no card vivo do relógio."""

    cards = ring.cards
    if not cards:
        return None
    card = cards[ring.cursor]
    return FeedDecision(
        id=card.id,
        decision=card.act_ok if approve else card.act_no,
        node=require_node_id(node_id),
    )


def encoder_confirm(ring: FeedRing, node_id: str) -> FeedDecision | None:
    """Um clique no encoder do YBYdeck confirma o card selecionado."""

    return watch_decision(ring, node_id, approve=True)
