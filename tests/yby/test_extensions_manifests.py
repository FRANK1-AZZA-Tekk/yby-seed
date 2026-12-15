"""Validação de manifestos skills/plugins e política offline_safe."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from src.yby.extensions.registry import ExtensionRegistry, OfflinePolicyError
from src.yby.extensions.schemas import PluginManifest, SkillManifest


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_skill_and_plugin_manifests_validate_from_catalog() -> None:
    registry = ExtensionRegistry(
        skills_dir=REPO_ROOT / "skills",
        plugins_dir=REPO_ROOT / "plugins",
        models_dir=REPO_ROOT / "models",
        harnesses_dir=REPO_ROOT / "harnesses",
        offline_strict=False,
    )
    registry.discover()

    assert "system-intent-control" in registry.skills
    skill = registry.skills["system-intent-control"]
    assert skill.offline_safe is True
    assert "settings_write" in skill.permissions

    assert "mqtt-bridge" in registry.plugins
    plugin = registry.plugins["mqtt-bridge"]
    assert plugin.offline_safe is True
    assert any(t.startswith("yby/") for t in plugin.mqtt_topics)

    assert "local-fast" in registry.models
    assert registry.models["local-fast"].backend == "ollama"
    assert "local-agent-loop" in registry.harnesses


def test_plugin_requires_network_cannot_claim_offline_safe() -> None:
    with pytest.raises(ValidationError):
        PluginManifest(
            name="cloud-webhook",
            version="1.0.0",
            description="plugin inválido",
            entrypoint="x:Y",
            offline_safe=True,
            requires_network=True,
        )


def test_offline_strict_blocks_non_offline_plugin(tmp_path: Path) -> None:
    plugins = tmp_path / "plugins" / "remote-hook"
    plugins.mkdir(parents=True)
    (plugins / "manifest.yaml").write_text(
        """
kind: plugin
name: remote-hook
version: 0.1.0
description: Conector que exige rede externa
entrypoint: fake:Plugin
permissions: []
mqtt_topics: []
routes_allowed: []
offline_safe: false
requires_network: true
""".strip(),
        encoding="utf-8",
    )

    registry = ExtensionRegistry(
        skills_dir=tmp_path / "skills",
        plugins_dir=tmp_path / "plugins",
        models_dir=tmp_path / "models",
        harnesses_dir=tmp_path / "harnesses",
        offline_strict=True,
    )
    registry.discover()
    assert "remote-hook" in registry.plugins

    with pytest.raises(OfflinePolicyError):
        registry.load_plugin("remote-hook")

    # Com offline_strict desligado, carrega normalmente.
    registry.offline_strict = False
    loaded = registry.load_plugin("remote-hook")
    assert loaded.name == "remote-hook"
    assert loaded.offline_safe is False


def test_skill_manifest_rejects_foreign_mqtt_topic() -> None:
    with pytest.raises(ValidationError):
        SkillManifest(
            name="bad-skill",
            version="1.0.0",
            description="tópico inválido",
            mqtt_topics=["aws/iot/shadow"],
            offline_safe=True,
        )
