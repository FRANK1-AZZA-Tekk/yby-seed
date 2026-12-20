"""Driver Linux AT-SPI2. Sem captura de imagem / VLM.

`pyatspi` é opcional (pacote de sistema). Sem ele, o driver aceita um
provedor injetável — obrigatório nos testes — e falha de forma explícita
em produção quando a árvore real é pedida.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable, Sequence
from typing import Any

from src.yby_seed.pilot.base import (
    BasePilotDriver,
    SafetyGuard,
    UIElement,
)

TreeProvider = Callable[[], Sequence[Any]]
ActionFn = Callable[[str], None]
TypeFn = Callable[[str, str], None]


def pyatspi_available() -> bool:
    return importlib.util.find_spec("pyatspi") is not None


class LinuxAtspiDriver(BasePilotDriver):
    """Lê só a janela ativa e devolve JSON enxuto."""

    def __init__(
        self,
        guard: SafetyGuard | None = None,
        *,
        tree_provider: TreeProvider | None = None,
        click_fn: ActionFn | None = None,
        type_fn: TypeFn | None = None,
    ) -> None:
        super().__init__(guard)
        self._tree_provider = tree_provider
        self._click_fn = click_fn
        self._type_fn = type_fn
        self._index: dict[str, UIElement] = {}

    def get_ui_tree(self) -> list[UIElement]:
        self.guard.check()
        raw_nodes = self._load_raw_tree()
        elements = [_coerce_element(node, index) for index, node in enumerate(raw_nodes)]
        self._index = {item.element_id: item for item in elements}
        return elements

    def tree_as_json(self) -> list[dict[str, object]]:
        return [item.to_json() for item in self.get_ui_tree()]

    def click_element(self, element_id: str, *, confirmed: bool = False) -> None:
        element = self._require_element(element_id)
        self.guard.authorize("click", target_name=element.name, confirmed=confirmed)
        if self._click_fn is not None:
            self._click_fn(element_id)
            return
        if self._tree_provider is not None:
            return
        self._click_live(element_id)

    def type_text(self, element_id: str, text: str, *, confirmed: bool = False) -> None:
        element = self._require_element(element_id)
        self.guard.authorize("type", target_name=element.name, confirmed=confirmed)
        if self._type_fn is not None:
            self._type_fn(element_id, text)
            return
        if self._tree_provider is not None:
            return
        self._type_live(element_id, text)

    def _require_element(self, element_id: str) -> UIElement:
        self.guard.check()
        if element_id not in self._index:
            self.get_ui_tree()
        element = self._index.get(element_id)
        if element is None:
            raise KeyError(f"elemento não encontrado: {element_id}")
        return element

    def _load_raw_tree(self) -> Sequence[Any]:
        if self._tree_provider is not None:
            return list(self._tree_provider())
        if not pyatspi_available():
            raise RuntimeError(
                "pyatspi indisponível; instale python3-pyatspi no Ubuntu "
                "ou injete tree_provider nos testes"
            )
        return _read_active_window_atspi()

    def _click_live(self, element_id: str) -> None:
        node = _find_live_node(element_id)
        action = node.queryAction()
        action.doAction(0)

    def _type_live(self, element_id: str, text: str) -> None:
        node = _find_live_node(element_id)
        editable = node.queryEditableText()
        editable.setTextContents(text)


def _coerce_element(node: Any, index: int) -> UIElement:
    if isinstance(node, UIElement):
        return node
    if isinstance(node, dict):
        bounds = node.get("bounds") or (0, 0, 0, 0)
        if isinstance(bounds, list):
            bounds = tuple(int(v) for v in bounds[:4])
        return UIElement(
            role=str(node.get("role") or "unknown"),
            name=str(node.get("name") or ""),
            element_id=str(node.get("element_id") or f"n{index}"),
            bounds=tuple(bounds),  # type: ignore[arg-type]
        )
    role = str(getattr(node, "role", None) or getattr(node, "getRoleName", lambda: "unknown")())
    name = str(getattr(node, "name", "") or "")
    element_id = str(getattr(node, "element_id", "") or f"n{index}")
    bounds = getattr(node, "bounds", (0, 0, 0, 0))
    return UIElement(role=role, name=name, element_id=element_id, bounds=tuple(bounds))


def _read_active_window_atspi() -> list[dict[str, object]]:
    import pyatspi

    desktop = pyatspi.Registry.getDesktop(0)
    active = None
    for app in desktop:
        if app is None:
            continue
        for window in app:
            if window is None:
                continue
            try:
                state = window.getState()
            except Exception:
                continue
            if state.contains(pyatspi.STATE_ACTIVE):
                active = window
                break
        if active is not None:
            break
    if active is None:
        return []
    collected: list[dict[str, object]] = []
    _walk(active, collected, prefix="w")
    return collected


def _walk(node: Any, collected: list[dict[str, object]], *, prefix: str) -> None:
    try:
        role = node.getRoleName()
        name = node.name or ""
        extents = node.queryComponent().getExtents(0)
        bounds = (int(extents.x), int(extents.y), int(extents.width), int(extents.height))
    except Exception:
        role, name, bounds = "unknown", "", (0, 0, 0, 0)
    element_id = f"{prefix}-{len(collected)}"
    collected.append(
        {
            "role": role,
            "name": name,
            "element_id": element_id,
            "bounds": bounds,
        }
    )
    try:
        children = list(node)
    except Exception:
        children = []
    for child in children:
        if child is None:
            continue
        _walk(child, collected, prefix=element_id)


def _find_live_node(element_id: str) -> Any:
    # Ações live precisam do objeto AT-SPI, não só do JSON.
    import pyatspi

    desktop = pyatspi.Registry.getDesktop(0)
    handles: dict[str, Any] = {}

    def walk(node: Any, prefix: str) -> None:
        current_id = f"{prefix}-{len(handles)}"
        handles[current_id] = node
        try:
            children = list(node)
        except Exception:
            return
        for child in children:
            if child is None:
                continue
            walk(child, current_id)

    for app in desktop:
        if app is None:
            continue
        for window in app:
            if window is None:
                continue
            try:
                state = window.getState()
            except Exception:
                continue
            if state.contains(pyatspi.STATE_ACTIVE):
                walk(window, "w")
                break
    node = handles.get(element_id)
    if node is None:
        raise KeyError(f"elemento AT-SPI não encontrado: {element_id}")
    return node
