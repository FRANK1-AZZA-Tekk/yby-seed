"""Planners injetáveis: scriptado (testes) e Ollama (opt-in)."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Protocol

from src.agent_loop.planner_env import (
    planner_ollama_format_from_env,
    planner_prompt_max_chars_from_env,
)
from src.agent_loop.planner_prompt import build_planner_user_prompt
from src.agent_loop.schemas import PlannerStep, parse_planner_step
from src.engine.providers import OllamaProvider, TextProvider


class Planner(Protocol):
    def plan(
        self,
        *,
        task: str,
        tools_blurb: str,
        history: Sequence[dict[str, object]],
    ) -> PlannerStep: ...


class ScriptedPlanner:
    """Sequência fixa de passos JSON (testes e demos sem LLM)."""

    def __init__(self, steps: Sequence[str | dict]) -> None:
        parsed: list[PlannerStep] = []
        for item in steps:
            raw = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
            parsed.append(parse_planner_step(raw))
        self._steps = parsed
        self._index = 0

    def plan(
        self,
        *,
        task: str,
        tools_blurb: str,
        history: Sequence[dict[str, object]],
    ) -> PlannerStep:
        if self._index >= len(self._steps):
            return parse_planner_step('{"action":"abort","reason":"planner script esgotado"}')
        step = self._steps[self._index]
        self._index += 1
        return step


class OllamaJsonPlanner:
    """Uma chamada por iteração; o modelo deve devolver um único JSON."""

    SYSTEM = (
        "Você é o planner do YBY SEED. Responda APENAS com um objeto JSON, sem markdown extra. "
        'Ações: {"action":"tool","name":"...","arguments":{...}} | '
        '{"action":"finish","answer":{...}} | {"action":"abort","reason":"..."}. '
        "Use só tools listadas. Não invente tools. "
        "Prefira leitura antes de escrita e proponha no máximo uma ação de escrita por tarefa."
    )

    def __init__(
        self,
        provider: TextProvider,
        *,
        model: str,
        planner_json_format: bool | None = None,
        prompt_max_chars: int | None = None,
    ) -> None:
        self._provider = provider
        self._model = model
        if planner_json_format is None:
            self._planner_json_format = planner_ollama_format_from_env() == "json"
        else:
            self._planner_json_format = planner_json_format
        if prompt_max_chars is None:
            self._prompt_max_chars = planner_prompt_max_chars_from_env()
        else:
            self._prompt_max_chars = prompt_max_chars

    def plan(
        self,
        *,
        task: str,
        tools_blurb: str,
        history: Sequence[dict[str, object]],
    ) -> PlannerStep:
        prompt = build_planner_user_prompt(
            system=self.SYSTEM,
            task=task,
            tools_blurb=tools_blurb,
            history=history,
            max_total_chars=self._prompt_max_chars,
        )
        if self._planner_json_format and isinstance(self._provider, OllamaProvider):
            raw = self._provider.complete(
                prompt,
                model=self._model,
                system=self.SYSTEM,
                ollama_format="json",
            )
        else:
            raw = self._provider.complete(
                prompt,
                model=self._model,
                system=self.SYSTEM,
            )
        return parse_planner_step(raw)


PlannerFactory = Callable[[], Planner]