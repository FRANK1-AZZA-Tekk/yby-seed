"""Perfil de GPU do Hub — defaults seguros de VRAM (D4 / HARDWARE_SPEC).

`YBY_GPU_PROFILE` escolhe o envelope padrão de modelos locais da malha/LiteLLM
e se FUSION pode subir. Overrides explícitos (`YBY_CODE_MODEL`, `FUSION_ENABLED`)
sempre ganham do perfil.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

GpuProfileName = Literal["gtx1650_4gb", "rtx3060_12gb"]

DEFAULT_GPU_PROFILE: GpuProfileName = "gtx1650_4gb"
ENV_GPU_PROFILE = "YBY_GPU_PROFILE"
ENV_FUSION_ENABLED = "FUSION_ENABLED"

DEFAULT_FAST_MODEL = "qwen2.5-coder:3b"
SAFE_CODE_MODEL_3B = "qwen2.5-coder:3b"
CODE_MODEL_7B = "qwen2.5-coder:7b"

_KNOWN_PROFILES: frozenset[str] = frozenset({"gtx1650_4gb", "rtx3060_12gb"})


@dataclass(frozen=True)
class GpuProfile:
    """Envelope de defaults por capacidade de VRAM."""

    name: GpuProfileName
    fast_model: str
    code_model: str
    fusion_enabled: bool
    vram_gb: int
    note: str

    @property
    def litellm_code_model(self) -> str:
        return f"ollama/{self.code_model}"


_PROFILES: dict[str, GpuProfile] = {
    "gtx1650_4gb": GpuProfile(
        name="gtx1650_4gb",
        fast_model=DEFAULT_FAST_MODEL,
        code_model=SAFE_CODE_MODEL_3B,
        fusion_enabled=False,
        vram_gb=4,
        note=(
            "Padrão seguro do Hub (GTX 1650 4 GB): malha/LiteLLM em 3B; "
            "FUSION desabilitado (precisa ~8 GB+)."
        ),
    ),
    "rtx3060_12gb": GpuProfile(
        name="rtx3060_12gb",
        fast_model=DEFAULT_FAST_MODEL,
        code_model=CODE_MODEL_7B,
        fusion_enabled=True,
        vram_gb=12,
        note=(
            "GPU ≥12 GB: yby-code pode usar 7B; FUSION permitido "
            "(ainda sob demanda / bitsandbytes)."
        ),
    ),
}


def normalize_gpu_profile_name(raw: str | None) -> GpuProfileName:
    """Normaliza o nome do perfil; desconhecido → padrão seguro."""

    if raw is None or not str(raw).strip():
        return DEFAULT_GPU_PROFILE
    name = str(raw).strip().casefold().replace("-", "_")
    aliases = {
        "gtx1650": "gtx1650_4gb",
        "gtx_1650": "gtx1650_4gb",
        "1650": "gtx1650_4gb",
        "rtx3060": "rtx3060_12gb",
        "rtx_3060": "rtx3060_12gb",
        "3060": "rtx3060_12gb",
    }
    name = aliases.get(name, name)
    if name not in _KNOWN_PROFILES:
        return DEFAULT_GPU_PROFILE
    return name  # type: ignore[return-value]


def resolve_gpu_profile(environ: Mapping[str, str] | None = None) -> GpuProfile:
    """Lê `YBY_GPU_PROFILE` (default `gtx1650_4gb`)."""

    import os

    source: Mapping[str, str] = environ if environ is not None else os.environ
    name = normalize_gpu_profile_name(source.get(ENV_GPU_PROFILE))
    return _PROFILES[name]


def default_fast_model(
    profile: GpuProfile | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    return (profile or resolve_gpu_profile(environ if environ is not None else {})).fast_model


def default_code_model(
    profile: GpuProfile | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    return (profile or resolve_gpu_profile(environ if environ is not None else {})).code_model


def is_fusion_enabled(
    environ: Mapping[str, str] | None = None,
    *,
    profile: GpuProfile | None = None,
) -> bool:
    """FUSION off no perfil 1650 salvo `FUSION_ENABLED=1` explícito."""

    import os

    source: Mapping[str, str] = environ if environ is not None else os.environ
    raw = str(source.get(ENV_FUSION_ENABLED, "")).strip().casefold()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    resolved = profile or resolve_gpu_profile(source)
    return resolved.fusion_enabled


def fusion_disabled_message(
    profile: GpuProfile | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    resolved = profile or resolve_gpu_profile(environ if environ is not None else {})
    return (
        f"FUSION desabilitado no perfil GPU `{resolved.name}` "
        f"({resolved.vram_gb} GB VRAM). "
        "Habilite com YBY_GPU_PROFILE=rtx3060_12gb (GPU 12 GB+) "
        "ou FUSION_ENABLED=1 (aceite explícito de risco de VRAM)."
    )
