"""Retenção determinística de logs de pesquisa/evolução (NVMe)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any


async def prune_old_evolution_rows(
    *,
    connection_factory: Callable[[], Awaitable[Any]],
    keep_days: int = 90,
) -> int:
    """Remove linhas antigas de evolution_log; retorna quantidade deletada."""

    if keep_days < 1:
        raise ValueError("keep_days deve ser >= 1")
    conn = await connection_factory()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                DELETE FROM yby_research.evolution_log
                WHERE applied_at < NOW() - (%s || ' days')::interval
                """,
                (int(keep_days),),
            )
            deleted = int(getattr(cur, "rowcount", 0) or 0)
        await conn.commit()
        return deleted
    finally:
        await conn.close()


__all__ = ["prune_old_evolution_rows"]
