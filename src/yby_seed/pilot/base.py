"""Contrato do driver de UI e kill-switch de segurança."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol


DESTRUCTIVE_HINTS = (
    "delete",
    "deletar",
    "apagar",
    "excluir",
    "remove",
    "enviar",
    "send",
    "email",
    "e-mail",
    "fechar",
    "close",
    "quit",
    "sair sem salvar",
    "don't save",
    "nao salvar",
    "não salvar",
)


class PilotAborted(RuntimeError):
    """Loop do piloto interrompido pelo kill-switch."""


class ConfirmationRequired(PermissionError):
    """Ação destrutiva/sensível bloqueada sem confirmação explícita."""


@dataclass(frozen=True)
class UIElement:
    role: str
    name: str
    element_id: str
    bounds: tuple[int, int, int, int]

    def to_json(self) -> dict[str, object]:
        payload = asdict(self)
        payload["bounds"] = list(self.bounds)
        return payload


class InputMonitor(Protocol):
    def double_escape(self) -> bool: ...

    def abrupt_mouse(self) -> bool: ...


class NullInputMonitor:
    """Monitor inerte para CI e testes."""

    def double_escape(self) -> bool:
        return False

    def abrupt_mouse(self) -> bool:
        return False


class SafetyGuard:
    """Interrompe o loop se abortar, flag de emergência ou sinal de pânico."""

    def __init__(
        self,
        *,
        abort_file: Path | None = None,
        input_monitor: InputMonitor | None = None,
        require_confirmation: bool = True,
        confirm_fn: Callable[[str], bool] | None = None,
    ) -> None:
        self.abort_file = abort_file
        self.input_monitor = input_monitor or NullInputMonitor()
        self.require_confirmation = require_confirmation
        self.confirm_fn = confirm_fn
        self._aborted = False

    def abort(self) -> None:
        self._aborted = True

    @property
    def aborted(self) -> bool:
        return self._aborted

    def emergency_flag_set(self) -> bool:
        return bool(self.abort_file and self.abort_file.exists())

    def check(self) -> None:
        if self._aborted:
            raise PilotAborted("abort() chamado")
        if self.emergency_flag_set():
            raise PilotAborted("flag de emergência acionada")
        if self.input_monitor.double_escape():
            raise PilotAborted("duplo Esc")
        if self.input_monitor.abrupt_mouse():
            raise PilotAborted("movimento brusco do mouse")

    def authorize(
        self,
        action: str,
        *,
        target_name: str = "",
        confirmed: bool = False,
        sensitive: bool | None = None,
    ) -> None:
        self.check()
        is_sensitive = self.is_sensitive(action, target_name) if sensitive is None else sensitive
        if not is_sensitive:
            return
        if not self.require_confirmation:
            return
        if confirmed:
            return
        if self.confirm_fn is not None and self.confirm_fn(f"{action}:{target_name}"):
            return
        raise ConfirmationRequired(
            f"ação sensível '{action}' exige confirmação explícita"
        )

    @staticmethod
    def is_sensitive(action: str, target_name: str = "") -> bool:
        blob = f"{action} {target_name}".casefold()
        return any(hint in blob for hint in DESTRUCTIVE_HINTS)


class BasePilotDriver(ABC):
    """Interface mínima do piloto de acessibilidade."""

    def __init__(self, guard: SafetyGuard | None = None) -> None:
        self.guard = guard or SafetyGuard()

    @abstractmethod
    def get_ui_tree(self) -> list[UIElement]:
        raise NotImplementedError

    @abstractmethod
    def click_element(self, element_id: str, *, confirmed: bool = False) -> None:
        raise NotImplementedError

    @abstractmethod
    def type_text(self, element_id: str, text: str, *, confirmed: bool = False) -> None:
        raise NotImplementedError

    def abort(self) -> None:
        self.guard.abort()
