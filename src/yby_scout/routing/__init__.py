"""Roteamento dinâmico YBY: hardware, orçamento de memória e config LiteLLM."""

from __future__ import annotations

from src.yby_scout.routing.hardware_profiler import (
    HardwareProfile,
    RoutingMemoryBudget,
    compute_memory_budget,
    detect_hardware,
)

__all__ = [
    "HardwareProfile",
    "RoutingMemoryBudget",
    "compute_memory_budget",
    "detect_hardware",
]
