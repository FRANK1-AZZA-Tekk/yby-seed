"""Entrada única: Fast Path e, se passar, segue para o motor."""

from __future__ import annotations

from collections.abc import Mapping

from src.yby_seed.router.fast_path import FastPathResult, try_fast_path
from src.yby_seed.security.scrubber import scrub_enabled, scrub_text


def resolve_fast_path(
    text: str,
    *,
    dry_run: bool | None = None,
    environ: Mapping[str, str] | None = None,
) -> FastPathResult | None:
    """Devolve o resultado tratado ou None quando deve seguir ao LLM."""

    result = try_fast_path(text, dry_run=dry_run, environ=environ)
    if result is None or result.pass_through:
        return None
    return result


def scrub_outbound(text: str, *, environ: Mapping[str, str] | None = None) -> str:
    """Mascara o texto se o scrubber estiver ligado."""

    if not scrub_enabled(environ):
        return text
    return scrub_text(text, environ=environ).sanitized_text
