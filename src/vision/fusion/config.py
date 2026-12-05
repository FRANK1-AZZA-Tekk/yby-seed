"""Configuração do modelo FUSION-X para análise de imagens."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass

from dotenv import load_dotenv

from src.yby.hardware_profile import fusion_disabled_message, is_fusion_enabled, resolve_gpu_profile

DEFAULT_MODEL_PATH = "starriver030515/FUSION-X-Phi3.5-3B-Stage1"
DEFAULT_DEVICE = "auto"
DEFAULT_QUANTIZATION = "4bit"
DEFAULT_MAX_NEW_TOKENS = 256
DEFAULT_LANGUAGE = "pt-BR"

logger = logging.getLogger(__name__)


class FusionDisabledError(RuntimeError):
    """FUSION bloqueado pelo perfil de GPU (VRAM insuficiente no default)."""


def _text(source: Mapping[str, str], name: str, default: str) -> str:
    raw = source.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    return str(raw).strip()


def _int(source: Mapping[str, str], name: str, default: int) -> int:
    raw = source.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(str(raw).strip())
    except ValueError as exc:
        raise ValueError(f"{name} deve ser um inteiro válido.") from exc


@dataclass(frozen=True)
class FusionConfig:
    """Parâmetros de inferência FUSION. Sem segredos embutidos."""

    model_path: str
    device: str
    quantization: str
    max_new_tokens: int
    language: str = DEFAULT_LANGUAGE

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> FusionConfig:
        if environ is None:
            load_dotenv(override=False)
            source: Mapping[str, str] = os.environ
        else:
            source = environ

        profile = resolve_gpu_profile(source)
        if not is_fusion_enabled(source, profile=profile):
            message = fusion_disabled_message(profile, source)
            logger.warning(message)
            raise FusionDisabledError(message)

        max_tokens = _int(source, "FUSION_MAX_NEW_TOKENS", DEFAULT_MAX_NEW_TOKENS)
        if max_tokens < 1:
            raise ValueError("FUSION_MAX_NEW_TOKENS deve ser >= 1.")

        quantization = _text(source, "FUSION_QUANTIZATION", DEFAULT_QUANTIZATION).lower()
        if quantization not in {"none", "4bit", "8bit"}:
            raise ValueError("FUSION_QUANTIZATION deve ser none, 4bit ou 8bit.")

        return cls(
            model_path=_text(source, "FUSION_MODEL_PATH", DEFAULT_MODEL_PATH),
            device=_text(source, "FUSION_DEVICE", DEFAULT_DEVICE),
            quantization=quantization,
            max_new_tokens=max_tokens,
            language=DEFAULT_LANGUAGE,
        )