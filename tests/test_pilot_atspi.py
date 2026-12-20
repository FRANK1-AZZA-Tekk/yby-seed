"""Pilot AT-SPI mockado, kill-switch e bloqueio de ação destrutiva."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.yby_seed.pilot.atspi_driver import LinuxAtspiDriver
from src.yby_seed.pilot.base import (
    ConfirmationRequired,
    PilotAborted,
    SafetyGuard,
    UIElement,
)


class PanicMonitor:
    def __init__(self, *, double_esc: bool = False, mouse: bool = False) -> None:
        self._esc = double_esc
        self._mouse = mouse

    def double_escape(self) -> bool:
        return self._esc

    def abrupt_mouse(self) -> bool:
        return self._mouse


def _tree() -> list[dict[str, object]]:
    return [
        {
            "role": "push button",
            "name": "Salvar",
            "element_id": "btn-save",
            "bounds": [10, 20, 80, 24],
            "extra_should_drop": "nope",
        },
        {
            "role": "push button",
            "name": "Delete file",
            "element_id": "btn-del",
            "bounds": (10, 50, 80, 24),
        },
        UIElement("entry", "Busca", "txt-search", (0, 0, 200, 20)),
    ]


def test_lean_accessibility_tree_serialization() -> None:
    driver = LinuxAtspiDriver(tree_provider=_tree)
    payload = driver.tree_as_json()
    assert payload == [
        {
            "role": "push button",
            "name": "Salvar",
            "element_id": "btn-save",
            "bounds": [10, 20, 80, 24],
        },
        {
            "role": "push button",
            "name": "Delete file",
            "element_id": "btn-del",
            "bounds": [10, 50, 80, 24],
        },
        {
            "role": "entry",
            "name": "Busca",
            "element_id": "txt-search",
            "bounds": [0, 0, 200, 20],
        },
    ]
    for item in payload:
        assert set(item) == {"role", "name", "element_id", "bounds"}


def test_safety_guard_abort_and_emergency_file(tmp_path: Path) -> None:
    guard = SafetyGuard()
    driver = LinuxAtspiDriver(guard, tree_provider=_tree)
    driver.get_ui_tree()
    driver.abort()
    with pytest.raises(PilotAborted):
        driver.get_ui_tree()

    flag = tmp_path / "pilot.abort"
    flag.write_text("1", encoding="utf-8")
    flagged = SafetyGuard(abort_file=flag)
    with pytest.raises(PilotAborted, match="emergência"):
        flagged.check()


def test_double_escape_and_mouse_trip_kill_switch() -> None:
    guard = SafetyGuard(input_monitor=PanicMonitor(double_esc=True))
    with pytest.raises(PilotAborted, match="Esc"):
        guard.check()

    mouse = SafetyGuard(input_monitor=PanicMonitor(mouse=True))
    with pytest.raises(PilotAborted, match="mouse"):
        mouse.check()


def test_destructive_click_requires_confirmation() -> None:
    clicks: list[str] = []
    driver = LinuxAtspiDriver(
        SafetyGuard(require_confirmation=True),
        tree_provider=_tree,
        click_fn=clicks.append,
    )
    driver.get_ui_tree()
    driver.click_element("btn-save")
    assert clicks == ["btn-save"]

    with pytest.raises(ConfirmationRequired):
        driver.click_element("btn-del")
    assert clicks == ["btn-save"]

    driver.click_element("btn-del", confirmed=True)
    assert clicks == ["btn-save", "btn-del"]
