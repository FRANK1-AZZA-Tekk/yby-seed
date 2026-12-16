"""Contrato de extensões YBY (skills / plugins / models / harnesses)."""

from __future__ import annotations

from src.yby.extensions.intent_control import IntentControlError, SystemIntentController
from src.yby.extensions.registry import ExtensionRegistry, OfflinePolicyError
from src.yby.extensions.schemas import (
    HarnessManifest,
    ModelProfile,
    PluginManifest,
    SkillManifest,
)

__all__ = [
    "ExtensionRegistry",
    "HarnessManifest",
    "IntentControlError",
    "ModelProfile",
    "OfflinePolicyError",
    "PluginManifest",
    "SkillManifest",
    "SystemIntentController",
]
