"""Supervisor local de micro-apps: snapshots, canary e auto-rollback."""

from src.supervisor.engine import Supervisor, supervisor_from_env

__all__ = ["Supervisor", "supervisor_from_env"]
