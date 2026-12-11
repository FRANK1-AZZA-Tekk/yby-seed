"""Perfil YBY_GPU_PROFILE — defaults seguros de VRAM."""

from __future__ import annotations

from src.yby.hardware_profile import (
    DEFAULT_GPU_PROFILE,
    default_code_model,
    default_fast_model,
    is_fusion_enabled,
    normalize_gpu_profile_name,
    resolve_gpu_profile,
)
from src.yby.routing.router import RouterConfig


def test_default_profile_is_gtx1650() -> None:
    profile = resolve_gpu_profile({})
    assert profile.name == DEFAULT_GPU_PROFILE == "gtx1650_4gb"
    assert profile.code_model == "qwen2.5-coder:3b"
    assert profile.fast_model == "qwen2.5-coder:3b"
    assert profile.fusion_enabled is False
    assert is_fusion_enabled({}) is False


def test_rtx3060_allows_7b_and_fusion() -> None:
    env = {"YBY_GPU_PROFILE": "rtx3060_12gb"}
    profile = resolve_gpu_profile(env)
    assert profile.name == "rtx3060_12gb"
    assert default_code_model(profile, env) == "qwen2.5-coder:7b"
    assert default_fast_model(profile, env) == "qwen2.5-coder:3b"
    assert is_fusion_enabled(env) is True


def test_unknown_profile_falls_back_to_safe() -> None:
    assert normalize_gpu_profile_name("gpu-alien") == "gtx1650_4gb"
    assert resolve_gpu_profile({"YBY_GPU_PROFILE": "gpu-alien"}).name == "gtx1650_4gb"


def test_router_config_defaults_follow_gpu_profile() -> None:
    cfg_1650 = RouterConfig.from_env({})
    assert cfg_1650.code_model == "qwen2.5-coder:3b"
    assert cfg_1650.fast_model == "qwen2.5-coder:3b"

    cfg_3060 = RouterConfig.from_env({"YBY_GPU_PROFILE": "rtx3060_12gb"})
    assert cfg_3060.code_model == "qwen2.5-coder:7b"

    override = RouterConfig.from_env(
        {"YBY_GPU_PROFILE": "gtx1650_4gb", "YBY_CODE_MODEL": "qwen2.5-coder:7b"}
    )
    assert override.code_model == "qwen2.5-coder:7b"


def test_fusion_enabled_explicit_override() -> None:
    assert is_fusion_enabled({"YBY_GPU_PROFILE": "gtx1650_4gb", "FUSION_ENABLED": "1"})
    assert not is_fusion_enabled({"YBY_GPU_PROFILE": "rtx3060_12gb", "FUSION_ENABLED": "0"})
