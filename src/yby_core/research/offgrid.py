"""Detecção de modo off-grid (Redis OFFGRID_MODE + fallback env)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any, Protocol


class RedisLike(Protocol):
    async def get(self, key: str) -> Any: ...


_TRUTHY = frozenset({"1", "true", "yes", "on"})


def _as_bool(raw: str | None) -> bool:
    if raw is None:
        return False
    return str(raw).strip().casefold() in _TRUTHY


async def is_offgrid_mode(
    *,
    redis_client: RedisLike | None = None,
    environ: Mapping[str, str] | None = None,
) -> bool:
    """True se Redis `OFFGRID_MODE` ou `YBY_OFFGRID_MODE` estiver ativo."""

    if redis_client is not None:
        try:
            value = await redis_client.get("OFFGRID_MODE")
        except Exception:  # noqa: BLE001 — fallback env se Redis falhar
            value = None
        if value is not None:
            if isinstance(value, bytes):
                value = value.decode("utf-8", errors="replace")
            return _as_bool(str(value))

    source = environ if environ is not None else os.environ
    return _as_bool(source.get("YBY_OFFGRID_MODE"))


__all__ = ["is_offgrid_mode"]
