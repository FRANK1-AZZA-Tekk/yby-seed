"""Camada Zero: acerto local, pass-through e latência."""

from __future__ import annotations

import time
from datetime import datetime

from src.yby_seed.router.fast_path import FastPathContext, try_fast_path


def test_time_command_hits_instantly_in_dry_run() -> None:
    ctx = FastPathContext(dry_run=True, now=lambda: datetime(2026, 12, 20, 15, 4, 5))
    result = try_fast_path("que horas são?", dry_run=True, context=ctx)
    assert result is not None
    assert result.pass_through is False
    assert result.handled is True
    assert result.intent_id == "time"
    assert result.output == "15:04:05"
    assert result.dry_run is True


def test_english_date_and_status_dry_run() -> None:
    ctx = FastPathContext(dry_run=True, now=lambda: datetime(2026, 12, 20, 8, 0, 0))
    date = try_fast_path("today's date", dry_run=True, context=ctx)
    assert date is not None and date.intent_id == "date"
    assert date.output == "2026-12-20"

    status = try_fast_path("system status", dry_run=True, context=ctx)
    assert status is not None and status.intent_id == "status"
    assert "CPU" in status.output
    assert "RAM" in status.output
    assert "GPU" in status.output


def test_volume_and_open_never_touch_the_os_in_dry_run() -> None:
    calls: list[list[str]] = []

    def runner(argv):
        calls.append(list(argv))
        return "should-not-run"

    ctx = FastPathContext(
        dry_run=True,
        runner=runner,
        app_whitelist=frozenset({"firefox"}),
    )
    volume = try_fast_path("aumentar volume", dry_run=True, context=ctx)
    opened = try_fast_path("abrir firefox", dry_run=True, context=ctx)
    assert volume is not None and volume.output.startswith("dry_run volume:")
    assert opened is not None and opened.output == "dry_run open app:firefox"
    assert calls == []


def test_open_question_passes_through_to_llm() -> None:
    result = try_fast_path("explica o que é uma lista ligada em Python", dry_run=True)
    assert result is not None
    assert result.pass_through is True
    assert result.handled is False
    assert result.intent_id is None


def test_fast_path_latency_under_50ms() -> None:
    started = time.perf_counter()
    for _ in range(25):
        result = try_fast_path("what time is it?", dry_run=True)
        assert result is not None and result.pass_through is False
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    assert elapsed_ms / 25 < 50.0
    assert result is not None
    assert result.latency_ms < 50.0


def test_machine_hook_dry_run() -> None:
    result = try_fast_path("gerar app encomendas com Pix", dry_run=True)
    assert result is not None
    assert result.intent_id == "yby_machine"
    assert "yby_machine hook" in result.output
    assert result.output.startswith("dry_run")
