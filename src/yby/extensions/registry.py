"""Descoberta e enforcement offline_safe dos catálogos de extensão."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from src.yby.extensions.schemas import (
    HarnessManifest,
    ModelProfile,
    PluginManifest,
    SkillManifest,
)

ManifestT = SkillManifest | PluginManifest | ModelProfile | HarnessManifest


class OfflinePolicyError(PermissionError):
    """Plugin/skill não-offline bloqueado sob modo offline estrito."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def _load_yaml(path: Path) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"manifesto YAML inválido: {path}")
    return raw


def parse_skill_manifest(data: dict[str, Any]) -> SkillManifest:
    return SkillManifest.model_validate(data)


def parse_plugin_manifest(data: dict[str, Any]) -> PluginManifest:
    return PluginManifest.model_validate(data)


def parse_model_profile(data: dict[str, Any]) -> ModelProfile:
    return ModelProfile.model_validate(data)


def parse_harness_manifest(data: dict[str, Any]) -> HarnessManifest:
    return HarnessManifest.model_validate(data)


class ExtensionRegistry:
    """Carrega catálogos locais e aplica política offline_safe."""

    def __init__(
        self,
        *,
        skills_dir: Path | None = None,
        plugins_dir: Path | None = None,
        models_dir: Path | None = None,
        harnesses_dir: Path | None = None,
        offline_strict: bool = False,
    ) -> None:
        root = Path.cwd()
        self.skills_dir = skills_dir or root / "skills"
        self.plugins_dir = plugins_dir or root / "plugins"
        self.models_dir = models_dir or root / "models"
        self.harnesses_dir = harnesses_dir or root / "harnesses"
        self.offline_strict = offline_strict
        self.skills: dict[str, SkillManifest] = {}
        self.plugins: dict[str, PluginManifest] = {}
        self.models: dict[str, ModelProfile] = {}
        self.harnesses: dict[str, HarnessManifest] = {}

    def discover(self) -> None:
        self.skills = self._discover_skills()
        self.plugins = self._discover_plugins()
        self.models = self._discover_models()
        self.harnesses = self._discover_harnesses()

    def _discover_skills(self) -> dict[str, SkillManifest]:
        found: dict[str, SkillManifest] = {}
        if not self.skills_dir.is_dir():
            return found
        # Preferir manifest.yaml tipado; SKILL.md cobre legado / fallback.
        for manifest_path in sorted(self.skills_dir.glob("*/manifest.yaml")):
            try:
                data = _load_yaml(manifest_path)
            except (OSError, ValueError, yaml.YAMLError):
                continue
            data.setdefault("kind", "skill")
            try:
                manifest = parse_skill_manifest(data)
            except ValidationError:
                continue
            found[manifest.name] = manifest
        for skill_md in sorted(self.skills_dir.glob("*/SKILL.md")):
            try:
                frontmatter = _extract_frontmatter(skill_md.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError):
                continue
            if not frontmatter:
                continue
            name = str(frontmatter.get("name") or skill_md.parent.name)
            if name in found:
                continue
            # Skills legadas sem kind/offline_safe: defaults seguros.
            frontmatter.setdefault("kind", "skill")
            frontmatter.setdefault("offline_safe", True)
            if "version" not in frontmatter:
                frontmatter["version"] = "0.0.0"
            try:
                manifest = parse_skill_manifest(frontmatter)
            except ValidationError:
                # Skill legada incompleta / campos extras: tenta mínimo.
                minimal = {
                    "name": name,
                    "version": str(frontmatter.get("version") or "0.0.0"),
                    "description": str(
                        frontmatter.get("description") or skill_md.parent.name
                    ),
                    "offline_safe": bool(frontmatter.get("offline_safe", True)),
                }
                try:
                    manifest = parse_skill_manifest(minimal)
                except ValidationError:
                    continue
            found[manifest.name] = manifest
        return found

    def _discover_plugins(self) -> dict[str, PluginManifest]:
        found: dict[str, PluginManifest] = {}
        if not self.plugins_dir.is_dir():
            return found
        for path in sorted(self.plugins_dir.glob("*/manifest.yaml")):
            data = _load_yaml(path)
            data.setdefault("kind", "plugin")
            manifest = parse_plugin_manifest(data)
            found[manifest.name] = manifest
        return found

    def _discover_models(self) -> dict[str, ModelProfile]:
        found: dict[str, ModelProfile] = {}
        if not self.models_dir.is_dir():
            return found
        for path in sorted(self.models_dir.glob("*.yaml")):
            data = _load_yaml(path)
            data.setdefault("kind", "model_profile")
            if "name" not in data:
                data["name"] = path.stem
            profile = parse_model_profile(data)
            found[profile.name] = profile
        return found

    def _discover_harnesses(self) -> dict[str, HarnessManifest]:
        found: dict[str, HarnessManifest] = {}
        if not self.harnesses_dir.is_dir():
            return found
        for path in sorted(self.harnesses_dir.glob("*/manifest.yaml")):
            data = _load_yaml(path)
            data.setdefault("kind", "harness")
            manifest = parse_harness_manifest(data)
            found[manifest.name] = manifest
        return found

    def assert_loadable(self, manifest: ManifestT) -> None:
        """Bloqueia extensão não offline_safe quando offline_strict=True."""

        offline_safe = bool(getattr(manifest, "offline_safe", True))
        requires_network = bool(getattr(manifest, "requires_network", False))
        if self.offline_strict and (not offline_safe or requires_network):
            raise OfflinePolicyError(
                f"extensão '{manifest.name}' violou offline_safe sob modo offline estrito"
            )

    def load_plugin(self, name: str) -> PluginManifest:
        if name not in self.plugins:
            self.discover()
        if name not in self.plugins:
            raise KeyError(f"plugin não encontrado: {name}")
        plugin = self.plugins[name]
        self.assert_loadable(plugin)
        return plugin

    def load_skill(self, name: str) -> SkillManifest:
        if name not in self.skills:
            self.discover()
        if name not in self.skills:
            raise KeyError(f"skill não encontrada: {name}")
        skill = self.skills[name]
        self.assert_loadable(skill)
        return skill


def _extract_frontmatter(text: str) -> dict[str, Any] | None:
    if not text.startswith("---"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None
    data = yaml.safe_load(parts[1])
    return data if isinstance(data, dict) else None
