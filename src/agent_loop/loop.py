"""Loop de agente com teto de iterações e abort explícito."""

from __future__ import annotations

import json
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import ValidationError

from src.agent_loop.planner import Planner
from src.agent_loop.schemas import AbortStep, FinishStep, ToolCallStep, format_validation_error
from src.agent_loop.tools import ApprovalDeniedError, ToolRegistry
from src.engine.providers import ProviderError

AgentStatus = Literal["completed", "aborted", "max_steps", "error"]


@dataclass
class StepRecord:
    iteration: int
    kind: str
    detail: dict[str, Any]
    error: str | None = None


@dataclass
class AgentRunResult:
    status: AgentStatus
    task: str
    steps: list[StepRecord] = field(default_factory=list)
    final_answer: dict[str, Any] | None = None
    abort_reason: str | None = None
    tools_used: list[str] = field(default_factory=list)

    @property
    def iterations(self) -> int:
        return len(self.steps)


class ControlledAgentLoop:
    def __init__(
        self,
        *,
        registry: ToolRegistry,
        planner: Planner,
        max_iterations: int = 8,
        tool_timeout_seconds: float | None = 30.0,
        max_write_actions: int = 1,
        abort_on_denial: bool = False,
        max_tool_calls: int | None = None,
    ) -> None:
        if max_iterations < 1:
            raise ValueError("max_iterations deve ser >= 1")
        if tool_timeout_seconds is not None and tool_timeout_seconds <= 0:
            raise ValueError("tool_timeout_seconds deve ser positivo ou None")
        if max_write_actions < 0:
            raise ValueError("max_write_actions deve ser >= 0")
        if max_tool_calls is not None and max_tool_calls < 0:
            raise ValueError("max_tool_calls deve ser >= 0")
        self.registry = registry
        self.planner = planner
        self.max_iterations = max_iterations
        self.tool_timeout_seconds = tool_timeout_seconds
        self.max_write_actions = max_write_actions
        self.abort_on_denial = abort_on_denial
        self.max_tool_calls = max_tool_calls

    def run(self, task: str) -> AgentRunResult:
        task = task.strip()
        if not task:
            return AgentRunResult(
                status="error",
                task="",
                steps=[StepRecord(0, "error", {}, "tarefa vazia")],
            )

        history: list[dict[str, object]] = []
        tools_used: list[str] = []
        tools_blurb = self.registry.describe_for_prompt()
        write_actions_used = 0

        for i in range(1, self.max_iterations + 1):
            try:
                step = self.planner.plan(
                    task=task,
                    tools_blurb=tools_blurb,
                    history=history,
                )
            except (ValueError, ValidationError, json.JSONDecodeError, ProviderError) as exc:
                err = (
                    format_validation_error(exc)
                    if isinstance(exc, ValidationError)
                    else str(exc)
                )
                return AgentRunResult(
                    status="error",
                    task=task,
                    steps=_history_to_records(history)
                    + [StepRecord(i, "planner_error", {}, err)],
                    tools_used=list(tools_used),
                )

            if isinstance(step, AbortStep):
                history.append({"action": "abort", "reason": step.reason})
                return AgentRunResult(
                    status="aborted",
                    task=task,
                    steps=_history_to_records(history),
                    abort_reason=step.reason,
                    tools_used=list(tools_used),
                )

            if isinstance(step, FinishStep):
                history.append({"action": "finish", "answer": step.answer})
                return AgentRunResult(
                    status="completed",
                    task=task,
                    steps=_history_to_records(history),
                    final_answer=step.answer,
                    tools_used=list(tools_used),
                )

            if isinstance(step, ToolCallStep):
                if (
                    self.max_tool_calls is not None
                    and len(tools_used) >= self.max_tool_calls
                ):
                    return AgentRunResult(
                        status="error",
                        task=task,
                        steps=_history_to_records(history)
                        + [
                            StepRecord(
                                i,
                                "tool_limit",
                                {"name": step.name},
                                f"limite de {self.max_tool_calls} tool calls",
                            )
                        ],
                        abort_reason=f"limite de {self.max_tool_calls} tool calls",
                        tools_used=list(tools_used),
                    )
                record: dict[str, object] = {
                    "action": "tool",
                    "name": step.name,
                    "arguments": step.arguments,
                }
                if step.plan_reason:
                    record["plan_reason"] = step.plan_reason
                is_write_action = self.registry.is_write_action(step.name)
                try:
                    if is_write_action and write_actions_used >= self.max_write_actions:
                        raise PermissionError(
                            f"limite de {self.max_write_actions} ação(ões) com efeito "
                            "por rodada atingido"
                        )
                    result = self._run_tool(
                        step.name,
                        step.arguments,
                        plan_reason=step.plan_reason,
                    )
                    if is_write_action:
                        write_actions_used += 1
                    record["result"] = result
                    tools_used.append(step.name)
                except ApprovalDeniedError as exc:
                    record["error"] = str(exc)
                    history.append(record)
                    if self.abort_on_denial:
                        return AgentRunResult(
                            status="aborted",
                            task=task,
                            steps=_history_to_records(history),
                            abort_reason=str(exc),
                            tools_used=list(tools_used),
                        )
                    return AgentRunResult(
                        status="error",
                        task=task,
                        steps=_history_to_records(history),
                        tools_used=list(tools_used),
                    )
                except Exception as exc:
                    if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                        raise
                    record["error"] = str(exc)
                    history.append(record)
                    return AgentRunResult(
                        status="error",
                        task=task,
                        steps=_history_to_records(history),
                        tools_used=list(tools_used),
                    )
                history.append(record)
                continue

        return AgentRunResult(
            status="max_steps",
            task=task,
            steps=_history_to_records(history),
            abort_reason=f"limite de {self.max_iterations} iterações",
            tools_used=list(tools_used),
        )

    def _run_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        plan_reason: str | None = None,
    ) -> dict[str, Any]:
        """Executa a tool com limite de **espera** pelo resultado (não cancela o handler).

        Em timeout, o loop retorna sem aguardar o fim da thread (`shutdown(wait=False)`).
        A thread pode continuar até terminar sozinha; não há cancelamento cooperativo
        nos handlers registrados hoje. A autorização (política e aprovação humana)
        roda antes, na thread principal, fora do limite de espera.
        """

        call = self.registry.authorize(name, arguments, plan_reason=plan_reason)
        if self.tool_timeout_seconds is None:
            return self.registry.execute(call)
        pool = ThreadPoolExecutor(max_workers=1)
        future = pool.submit(self.registry.execute, call)
        timed_out = False
        try:
            return future.result(timeout=self.tool_timeout_seconds)
        except FuturesTimeoutError as exc:
            timed_out = True
            pool.shutdown(wait=False, cancel_futures=True)
            raise TimeoutError(
                f"tool {name!r} excedeu {self.tool_timeout_seconds:.0f}s"
            ) from exc
        finally:
            if not timed_out:
                pool.shutdown(wait=True)


def _history_to_records(history: Sequence[dict[str, object]]) -> list[StepRecord]:
    records: list[StepRecord] = []
    for idx, item in enumerate(history, start=1):
        action = str(item.get("action", "?"))
        err = item.get("error")
        records.append(
            StepRecord(
                iteration=idx,
                kind=action,
                detail={k: v for k, v in item.items() if k != "error"},
                error=str(err) if err is not None else None,
            )
        )
    return records
