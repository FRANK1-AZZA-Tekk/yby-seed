"""Fase 2 — SSE do Feed não perde item já retirado da fila no timeout."""

from __future__ import annotations

import asyncio

import pytest

from src.gateway.queue_batch import queue_get_lossless


class RaceQueue(asyncio.Queue):
    async def get(self):  # noqa: ANN201
        item = await super().get()
        await asyncio.sleep(0.05)
        return item


@pytest.mark.asyncio
async def test_feed_sse_helper_nao_perde_item_no_timeout() -> None:
    queue: RaceQueue = RaceQueue()
    await queue.put({"id": "card-1"})
    item = await queue_get_lossless(queue, timeout=0.01)
    assert item == {"id": "card-1"}
