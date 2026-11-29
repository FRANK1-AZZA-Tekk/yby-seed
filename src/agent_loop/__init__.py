"""Loop de agente controlado (P0) — fora do caminho padrão do `ask`."""

from src.agent_loop.loop import AgentRunResult, ControlledAgentLoop
from src.agent_loop.tools import (
    ApprovalDeniedError,
    ApprovalRequest,
    ToolRegistry,
    default_tool_registry,
)

__all__ = [
    "AgentRunResult",
    "ApprovalDeniedError",
    "ApprovalRequest",
    "ControlledAgentLoop",
    "ToolRegistry",
    "default_tool_registry",
]