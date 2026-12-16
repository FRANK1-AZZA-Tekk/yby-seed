"""Fila circular de no máximo 5 cards ativos (espelho do orçamento do ESP32-S3)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from time import time

from src.yby.feed.schemas import FEED_RING_CAPACITY, FeedCard


@dataclass(frozen=True)
class _Slot:
    card: FeedCard
    expires_at: float


class FeedRing:
    """Cards mais antigos saem quando o sexto chega. O cursor aponta o card vivo."""

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        self._now = clock or time
        self._slots: list[_Slot] = []
        self.cursor = 0

    def expire(self) -> list[FeedCard]:
        now = self._now()
        kept: list[_Slot] = []
        dropped: list[FeedCard] = []
        for slot in self._slots:
            if slot.expires_at <= now:
                dropped.append(slot.card)
            else:
                kept.append(slot)
        self._slots = kept
        self._clamp_cursor()
        return dropped

    def push(self, card: FeedCard) -> FeedCard | None:
        """Entra o card e devolve o que saiu por capacidade, se houve."""

        self.expire()
        expires_at = self._now() + card.ttl
        for index, slot in enumerate(self._slots):
            if slot.card.id == card.id:
                self._slots[index] = _Slot(card, expires_at)
                self.cursor = index
                return None
        evicted: FeedCard | None = None
        if len(self._slots) >= FEED_RING_CAPACITY:
            evicted = self._slots.pop(0).card
        self._slots.append(_Slot(card, expires_at))
        self.cursor = len(self._slots) - 1
        return evicted

    def resolve(self, card_id: str) -> bool:
        self.expire()
        for index, slot in enumerate(self._slots):
            if slot.card.id == card_id:
                del self._slots[index]
                self._clamp_cursor()
                return True
        return False

    def swipe(self, delta: int) -> FeedCard | None:
        self.expire()
        count = len(self._slots)
        if count == 0:
            self.cursor = 0
            return None
        self.cursor = (self.cursor + delta) % count
        return self._slots[self.cursor].card

    @property
    def cards(self) -> tuple[FeedCard, ...]:
        self.expire()
        return tuple(slot.card for slot in self._slots)

    def _clamp_cursor(self) -> None:
        if not self._slots:
            self.cursor = 0
        elif self.cursor >= len(self._slots):
            self.cursor = len(self._slots) - 1
        elif self.cursor < 0:
            self.cursor = 0
