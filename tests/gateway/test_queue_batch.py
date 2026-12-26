"""Fase 2 — coleta em lote sem perder item já retirado da fila."""

from __future__ import annotations

import asyncio

import pytest

from src.gateway.queue_batch import collect_queue_batch, queue_get_lossless


class RaceQueue(asyncio.Queue):
    """Simula get() que já tirou o item e só então devolve o controle."""

    async def get(self):  # noqa: ANN201
        item = await super().get()
        await asyncio.sleep(0.05)
        return item


@pytest.mark.asyncio
async def test_wait_for_perde_item_ja_retirado() -> None:
    queue: RaceQueue = RaceQueue()
    await queue.put("nao-pode-sumir")
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(queue.get(), timeout=0.01)
    assert queue.empty()


@pytest.mark.asyncio
async def test_item_retirado_nao_se_perde_no_timeout() -> None:
    queue: RaceQueue = RaceQueue()
    await queue.put("nao-pode-sumir")
    item = await queue_get_lossless(queue, timeout=0.01)
    assert item == "nao-pode-sumir"
    assert queue.empty()


@pytest.mark.asyncio
async def test_coleta_em_lote_preserva_backpressure_e_itens() -> None:
    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=2)
    queue.put_nowait("a")
    queue.put_nowait("b")
    with pytest.raises(asyncio.QueueFull):
        queue.put_nowait("c")
    batch = await collect_queue_batch(queue, max_items=10, first_timeout=0.05)
    assert batch == ["a", "b"]
    assert queue.empty()


@pytest.mark.asyncio
async def test_timeout_sem_item_devolve_lote_vazio() -> None:
    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=4)
    batch = await collect_queue_batch(queue, max_items=10, first_timeout=0.02)
    assert batch == []
