"""Flags de ambiente para ligar/desligar as camadas locais."""

from __future__ import annotations

import os
from collections.abc import Mapping

_OFF = frozenset({"0", "false", "no", "off", "nao", "não"})


def flag_enabled(
    name: str,
    *,
    default: bool = True,
    environ: Mapping[str, str] | None = None,
) -> bool:
    """Lê uma flag YBY_*. Valor vazio mantém o padrão."""

    source = environ if environ is not None else os.environ
    raw = source.get(name)
    if raw is None or not str(raw).strip():
        return default
    return str(raw).strip().casefold() not in _OFF
