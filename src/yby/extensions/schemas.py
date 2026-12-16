"""Schemas Pydantic dos manifestos plugáveis (skills, plugins, models, harnesses)."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
_MQTT_TOPIC_RE = re.compile(r"^yby/[a-zA-Z0-9_/#+-]+$")
_LOCAL_ROUTE_RE = re.compile(r"^(/[a-zA-Z0-9_./-]{1,120}|yby/[a-zA-Z0-9_/#+-]+)$")

LocalPermission = Literal[
    "fs_read",
    "fs_write",
    "shell",
    "mqtt_pub",
    "mqtt_sub",
    "http_local",
    "settings_write",
    "vault_write",
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SkillManifest(_StrictModel):
    """Manifesto de skill declarativa (Markdown/YAML) consumível pelo runtime YBY."""

    kind: Literal["skill"] = "skill"
    name: str
    version: str = Field(..., min_length=1, max_length=32)
    description: str = Field(..., min_length=1, max_length=500)
    permissions: list[LocalPermission] = Field(default_factory=list)
    mqtt_topics: list[str] = Field(default_factory=list)
    routes_allowed: list[str] = Field(default_factory=list)
    offline_safe: bool = True
    reversible: bool = False
    tags: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        if not _NAME_RE.match(value):
            raise ValueError("name deve ser kebab/snake lowercase (2–64 chars)")
        return value

    @field_validator("mqtt_topics")
    @classmethod
    def _validate_mqtt(cls, value: list[str]) -> list[str]:
        for topic in value:
            if not _MQTT_TOPIC_RE.match(topic):
                raise ValueError(f"tópico MQTT fora do prefixo yby/: {topic}")
        return value

    @field_validator("routes_allowed")
    @classmethod
    def _validate_routes(cls, value: list[str]) -> list[str]:
        for route in value:
            if not _LOCAL_ROUTE_RE.match(route):
                raise ValueError(f"rota local inválida: {route}")
        return value


class PluginManifest(_StrictModel):
    """Manifesto de plugin/conector local (MQTT, webhooks, ingestão vault, etc.)."""

    kind: Literal["plugin"] = "plugin"
    name: str
    version: str = Field(..., min_length=1, max_length=32)
    description: str = Field(..., min_length=1, max_length=500)
    entrypoint: str = Field(..., min_length=1, max_length=200)
    permissions: list[LocalPermission] = Field(default_factory=list)
    mqtt_topics: list[str] = Field(default_factory=list)
    routes_allowed: list[str] = Field(default_factory=list)
    offline_safe: bool = True
    requires_network: bool = False
    tags: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        if not _NAME_RE.match(value):
            raise ValueError("name deve ser kebab/snake lowercase (2–64 chars)")
        return value

    @field_validator("mqtt_topics")
    @classmethod
    def _validate_mqtt(cls, value: list[str]) -> list[str]:
        for topic in value:
            if not _MQTT_TOPIC_RE.match(topic):
                raise ValueError(f"tópico MQTT fora do prefixo yby/: {topic}")
        return value

    @field_validator("routes_allowed")
    @classmethod
    def _validate_routes(cls, value: list[str]) -> list[str]:
        for route in value:
            if not _LOCAL_ROUTE_RE.match(route):
                raise ValueError(f"rota local inválida: {route}")
        return value

    @model_validator(mode="after")
    def _network_implies_not_offline_safe(self) -> PluginManifest:
        if self.requires_network and self.offline_safe:
            raise ValueError("requires_network=true exige offline_safe=false")
        return self


class ModelProfile(_StrictModel):
    """Perfil de roteamento local (Ollama / LiteLLM / llama.cpp)."""

    kind: Literal["model_profile"] = "model_profile"
    name: str
    version: str = Field(default="1.0.0", min_length=1, max_length=32)
    description: str = Field(..., min_length=1, max_length=500)
    backend: Literal["ollama", "litellm", "llamacpp"] = "ollama"
    litellm_model: str = Field(..., min_length=1, max_length=120)
    latency_class: Literal["fast", "balanced", "heavy"] = "fast"
    sensitivity: Literal["private", "nonsensitive", "any"] = "private"
    offline_safe: bool = True
    max_vram_gb: float = Field(default=4.0, ge=0.5, le=48.0)
    tags: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        if not _NAME_RE.match(value):
            raise ValueError("name deve ser kebab/snake lowercase (2–64 chars)")
        return value


class HarnessManifest(_StrictModel):
    """Adaptador de execução agêntica local (sem alterar o núcleo do YBY Core)."""

    kind: Literal["harness"] = "harness"
    name: str
    version: str = Field(..., min_length=1, max_length=32)
    description: str = Field(..., min_length=1, max_length=500)
    adapter: str = Field(..., min_length=1, max_length=200)
    permissions: list[LocalPermission] = Field(default_factory=list)
    mqtt_topics: list[str] = Field(default_factory=list)
    routes_allowed: list[str] = Field(default_factory=list)
    offline_safe: bool = True
    tags: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        if not _NAME_RE.match(value):
            raise ValueError("name deve ser kebab/snake lowercase (2–64 chars)")
        return value

    @field_validator("mqtt_topics")
    @classmethod
    def _validate_mqtt(cls, value: list[str]) -> list[str]:
        for topic in value:
            if not _MQTT_TOPIC_RE.match(topic):
                raise ValueError(f"tópico MQTT fora do prefixo yby/: {topic}")
        return value

    @field_validator("routes_allowed")
    @classmethod
    def _validate_routes(cls, value: list[str]) -> list[str]:
        for route in value:
            if not _LOCAL_ROUTE_RE.match(route):
                raise ValueError(f"rota local inválida: {route}")
        return value
