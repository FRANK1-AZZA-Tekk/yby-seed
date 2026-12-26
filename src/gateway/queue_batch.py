"""Coleta de fila asyncio sem perder item já retirado no timeout."""

from __future__ import annotations

import asyncio
from typing import Any


async def queue_get_lossless(queue: asyncio.Queue[Any], timeout: float) -> Any:
    """Espera um item sem o race de ``asyncio.wait_for(queue.get())``.

    Se o timeout estourar depois que ``get()`` já tirou o item, espera a
    conclusão em vez de cancelar e descartar o valor.
    """

    getter = asyncio.create_task(queue.get())
    done, _pending = await asyncio.wait({getter}, timeout=timeout)
    if getter in done:
        return getter.result()

    waiters = list(getattr(queue, "_getters", ()))
    still_waiting = any(not waiter.done() for waiter in waiters)
    if not still_waiting:
        # get() já saiu da espera e pode estar devolvendo um item retirado.
        return await getter

    getter.cancel()
    try:
        return await getter
    except asyncio.CancelledError as exc:
        raise TimeoutError from exc


async def collect_queue_batch(
    queue: asyncio.Queue[Any],
    *,
    max_items: int,
    first_timeout: float,
) -> list[Any]:
    """Monta um lote: espera o primeiro item e drena o restante sem bloquear."""

    batch: list[Any] = []
    try:
        first = await queue_get_lossless(queue, first_timeout)
    except TimeoutError:
        return batch
    batch.append(first)
    while len(batch) < max_items:
        try:
            batch.append(queue.get_nowait())
        except asyncio.QueueEmpty:
            break
    return batch
