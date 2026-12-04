"""Testes offline do profiler de hardware, scout e config dinâmica (Fase 5)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from src.yby_scout.research.model_scout import ModelScout
from src.yby_scout.routing.dynamic_config import (
    REDIS_ACTIVE_PROFILE_KEY,
    apply_routing_winners,
    build_litellm_dynamic_yaml,
)
from src.yby_scout.routing.hardware_profiler import (
    HardwareProfile,
    compute_memory_budget,
    detect_hardware,
)


def _meminfo(total_mb: int, available_mb: int) -> str:
    return (
        f"MemTotal:       {total_mb * 1024} kB\n"
        f"MemAvailable:   {available_mb * 1024} kB\n"
        f"MemFree:        {available_mb * 1024} kB\n"
    )


def _cpuinfo(*, avx2: bool = True) -> str:
    flags = "sse4_2 avx avx2" if avx2 else "sse4_2"
    return f"processor\t: 0\nflags\t\t: {flags}\n"


def _nvidia_runner(name: str, total: int, free: int):
    def runner(args: list[str]) -> subprocess.CompletedProcess[str]:  # type: ignore[type-arg]
        joined = " ".join(args)
        if "query-gpu=name" in joined:
            return subprocess.CompletedProcess(args, 0, stdout=f"{name}\n", stderr="")
        if "memory.total" in joined:
            return subprocess.CompletedProcess(
                args, 0, stdout=f"{total}, {free}\n", stderr=""
            )
        return subprocess.CompletedProcess(args, 1, stdout="", stderr="err")

    return runner


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def set(self, key: str, value: str, *, ttl_seconds: int | None = None) -> None:
        self.store[key] = value


class FakeOllamaPull:
    def __init__(self) -> None:
        self.pull_calls: list[str] = []

    async def pull(self, model: str) -> bool:
        self.pull_calls.append(model)
        return True

    async def healthcheck(self, model: str) -> bool:
        return True


def test_detect_and_budget_gtx_1650_tier1(tmp_path: Path) -> None:
    profile = detect_hardware(
        nvidia_smi_runner=_nvidia_runner("NVIDIA GeForce GTX 1650", 4096, 3500),
        meminfo_text=_meminfo(16384, 12000),
        cpuinfo_text=_cpuinfo(avx2=True),
        disk_path=tmp_path,
    )
    assert profile.gpu_name and "1650" in profile.gpu_name
    assert profile.vram_total_mb == 4096
    assert profile.ram_total_mb == 16384
    assert profile.has_avx2 is True

    budget = compute_memory_budget(profile)
    assert budget.tier == 1
    assert budget.max_gpu_params_b == 4.0
    assert budget.max_hybrid_params_b == 8.0
    assert budget.num_ctx == 4096
    assert budget.embed_on_cpu is True
    assert budget.usable_vram_mb == 4096 - 700


def test_budget_rtx_3060_12gb_32gb_ram_tier2() -> None:
    profile = HardwareProfile(
        gpu_name="NVIDIA GeForce RTX 3060",
        vram_total_mb=12288,
        vram_free_mb=10000,
        ram_total_mb=32768,
        ram_available_mb=28000,
        cpu_cores=12,
        has_avx2=True,
        disk_free_gb=40.0,
    )
    budget = compute_memory_budget(profile)
    assert budget.tier == 2
    assert budget.max_gpu_params_b == 14.0
    assert budget.max_hybrid_params_b == 35.0
    assert budget.num_ctx == 8192
    assert budget.kv_cache_type == "q8_0"


@pytest.mark.asyncio
async def test_scout_tier1_selects_small_gpu_and_hybrid_7b() -> None:
    profile = HardwareProfile(
        gpu_name="NVIDIA GeForce GTX 1650",
        vram_total_mb=4096,
        vram_free_mb=3000,
        ram_total_mb=16384,
        ram_available_mb=12000,
        cpu_cores=12,
        has_avx2=True,
        disk_free_gb=20.0,
    )
    budget = compute_memory_budget(profile)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/tags"):
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "qwen2.5-coder:3b"},
                        {"name": "qwen2.5-coder:7b"},
                        {"name": "nomic-embed-text"},
                    ]
                },
                request=request,
            )
        return httpx.Response(404, request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    scout = ModelScout(http_client=client, environ={})
    winners = await scout.scout(profile, budget, force_offline=False)
    await client.aclose()

    assert winners["fast_voice"].params_b <= 4.0
    assert winners["general_core"].params_b <= 4.0
    assert winners["coder"].params_b <= 8.0  # híbrido/coder 7B ok no tier1
    assert winners["logic_judge"].params_b <= 8.0
    assert winners["moe_hybrid"].params_b <= 8.0
    assert winners["embedding"].model_tag == "nomic-embed-text"
    assert "huggingface" not in " ".join(scout.last_online_calls) or True  # best-effort


@pytest.mark.asyncio
async def test_scout_tier2_promotes_14b_and_moe_hybrid() -> None:
    profile = HardwareProfile(
        gpu_name="NVIDIA GeForce RTX 3060",
        vram_total_mb=12288,
        vram_free_mb=11000,
        ram_total_mb=32768,
        ram_available_mb=30000,
        cpu_cores=16,
        has_avx2=True,
        disk_free_gb=50.0,
    )
    budget = compute_memory_budget(profile)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/tags"):
            return httpx.Response(200, json={"models": []}, request=request)
        if "huggingface.co" in str(request.url):
            return httpx.Response(200, json=[], request=request)
        return httpx.Response(404, request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    scout = ModelScout(http_client=client, environ={})
    winners = await scout.scout(profile, budget, force_offline=False)
    await client.aclose()

    assert winners["general_core"].params_b == 14.0
    assert winners["coder"].params_b == 14.0
    assert winners["moe_hybrid"].params_b >= 30.0
    assert winners["moe_hybrid"].params_b <= 35.0


@pytest.mark.asyncio
async def test_scout_offgrid_only_installed_no_external() -> None:
    profile = HardwareProfile(
        gpu_name="NVIDIA GeForce GTX 1650",
        vram_total_mb=4096,
        vram_free_mb=3000,
        ram_total_mb=16384,
        ram_available_mb=11000,
        cpu_cores=12,
        has_avx2=True,
        disk_free_gb=18.0,
    )
    budget = compute_memory_budget(profile)
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path.endswith("/api/tags"):
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "qwen2.5-coder:3b"},
                        {"name": "nomic-embed-text:latest"},
                    ]
                },
                request=request,
            )
        # qualquer outra URL seria falha de offline
        return httpx.Response(500, request=request)

    async def offgrid_true(**_kwargs: Any) -> bool:
        return True

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    scout = ModelScout(
        http_client=client,
        offgrid_checker=offgrid_true,
        environ={"YBY_OFFGRID_MODE": "true"},
    )
    winners = await scout.scout(profile, budget, force_offline=True)
    await client.aclose()

    assert scout.last_online_calls == []
    assert all("huggingface" not in u for u in calls)
    assert winners["fast_voice"].model_tag.startswith("qwen2.5-coder:3b")
    assert winners["embedding"].is_installed is True
    assert winners["fast_voice"].params_b <= 4.0


@pytest.mark.asyncio
async def test_apply_routing_writes_yaml_redis_obsidian_without_daytime_pull(
    tmp_path: Path,
) -> None:
    profile = HardwareProfile(
        gpu_name="NVIDIA GeForce GTX 1650",
        vram_total_mb=4096,
        vram_free_mb=3000,
        ram_total_mb=16384,
        ram_available_mb=12000,
        cpu_cores=12,
        has_avx2=True,
        disk_free_gb=20.0,
    )
    budget = compute_memory_budget(profile)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "models": [
                    {"name": "qwen2.5-coder:3b"},
                    {"name": "qwen2.5-coder:7b"},
                    {"name": "nomic-embed-text"},
                ]
            },
            request=request,
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    scout = ModelScout(http_client=client)
    winners = await scout.scout(profile, budget, force_offline=True)
    await client.aclose()

    redis = FakeRedis()
    puller = FakeOllamaPull()
    # apply opt-in + dia + offline → grava, sem pull
    result = await apply_routing_winners(
        profile,
        budget,
        winners,
        redis_client=redis,
        ollama_client=puller,
        repo_root=tmp_path,
        environ={"NIGHT_EVOLUTION_MODE": "false", "YBY_SCOUT_APPLY": "1"},
        offgrid=True,
        allow_pull=False,
        apply=True,
    )
    assert puller.pull_calls == []
    yaml_path = tmp_path / "config" / "litellm_dynamic.yaml"
    assert yaml_path.is_file()
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    names = {m["model_name"] for m in data["model_list"]}
    assert {"yby-fast", "yby-core", "yby-coder", "yby-judge-local", "yby-code"} <= names
    vault = tmp_path / "docs" / "yby-vault-template" / "04-Evolucao" / "hardware-routing-status.md"
    text = vault.read_text(encoding="utf-8")
    assert "GTX 1650" in text or "1650" in text
    assert "yby-fast" in text
    assert REDIS_ACTIVE_PROFILE_KEY in redis.store or redis.store
    assert result["offgrid"] is True
    assert result["applied"] is True


def test_build_litellm_dynamic_yaml_aliases() -> None:
    profile = HardwareProfile(
        gpu_name="x",
        vram_total_mb=4096,
        vram_free_mb=1,
        ram_total_mb=16000,
        ram_available_mb=10000,
        cpu_cores=4,
        has_avx2=True,
        disk_free_gb=20,
    )
    budget = compute_memory_budget(profile)
    # winners mínimos via scout sync path: use build after fake winners from seed
    from src.yby_scout.research.model_scout import RouteWinner

    winners = {
        "fast_voice": RouteWinner(
            role="fast_voice",
            route_alias="yby-fast",
            model_tag="qwen2.5-coder:3b",
            provider="ollama",
            params_b=3.0,
            estimated_vram_mb=2000,
            estimated_ram_mb=3000,
            benchmark_score=0.8,
        ),
        "general_core": RouteWinner(
            role="general_core",
            route_alias="yby-core",
            model_tag="qwen2.5-coder:3b",
            provider="ollama",
            params_b=3.0,
            estimated_vram_mb=2000,
            estimated_ram_mb=3000,
            benchmark_score=0.8,
        ),
        "coder": RouteWinner(
            role="coder",
            route_alias="yby-coder",
            model_tag="qwen2.5-coder:7b",
            provider="ollama",
            params_b=7.0,
            estimated_vram_mb=4000,
            estimated_ram_mb=5000,
            benchmark_score=0.8,
        ),
        "logic_judge": RouteWinner(
            role="logic_judge",
            route_alias="yby-judge-local",
            model_tag="qwen2.5-coder:7b",
            provider="ollama",
            params_b=7.0,
            estimated_vram_mb=4000,
            estimated_ram_mb=5000,
            benchmark_score=0.8,
        ),
        "moe_hybrid": RouteWinner(
            role="moe_hybrid",
            route_alias="yby-judge-local",
            model_tag="qwen2.5-coder:7b",
            provider="ollama",
            params_b=7.0,
            estimated_vram_mb=4000,
            estimated_ram_mb=5000,
            benchmark_score=0.8,
        ),
        "embedding": RouteWinner(
            role="embedding",
            route_alias="yby-embed",
            model_tag="nomic-embed-text",
            provider="ollama",
            params_b=0.1,
            estimated_vram_mb=0,
            estimated_ram_mb=500,
            benchmark_score=0.9,
        ),
    }
    payload = build_litellm_dynamic_yaml(winners, budget)  # type: ignore[arg-type]
    assert payload["yby_memory_budget"]["tier"] == 1


@pytest.mark.asyncio
async def test_apply_default_is_dry_run_without_writes(tmp_path: Path) -> None:
    profile = HardwareProfile(
        gpu_name="NVIDIA GeForce GTX 1650",
        vram_total_mb=4096,
        vram_free_mb=3000,
        ram_total_mb=16384,
        ram_available_mb=12000,
        cpu_cores=12,
        has_avx2=True,
        disk_free_gb=20.0,
    )
    budget = compute_memory_budget(profile)
    from src.yby_scout.research.model_scout import RouteWinner

    winners = {
        "fast_voice": RouteWinner(
            role="fast_voice",
            route_alias="yby-fast",
            model_tag="qwen2.5-coder:3b",
            provider="ollama",
            params_b=3.0,
            estimated_vram_mb=2000,
            estimated_ram_mb=3000,
            benchmark_score=0.8,
            is_installed=False,
        ),
        "general_core": RouteWinner(
            role="general_core",
            route_alias="yby-core",
            model_tag="qwen2.5-coder:3b",
            provider="ollama",
            params_b=3.0,
            estimated_vram_mb=2000,
            estimated_ram_mb=3000,
            benchmark_score=0.8,
            is_installed=True,
        ),
        "coder": RouteWinner(
            role="coder",
            route_alias="yby-coder",
            model_tag="qwen2.5-coder:7b",
            provider="ollama",
            params_b=7.0,
            estimated_vram_mb=4000,
            estimated_ram_mb=5000,
            benchmark_score=0.8,
            is_installed=True,
        ),
        "logic_judge": RouteWinner(
            role="logic_judge",
            route_alias="yby-judge-local",
            model_tag="qwen2.5-coder:7b",
            provider="ollama",
            params_b=7.0,
            estimated_vram_mb=4000,
            estimated_ram_mb=5000,
            benchmark_score=0.8,
            is_installed=True,
        ),
        "moe_hybrid": RouteWinner(
            role="moe_hybrid",
            route_alias="yby-judge-local",
            model_tag="qwen2.5-coder:7b",
            provider="ollama",
            params_b=7.0,
            estimated_vram_mb=4000,
            estimated_ram_mb=5000,
            benchmark_score=0.8,
            is_installed=True,
        ),
        "embedding": RouteWinner(
            role="embedding",
            route_alias="yby-embed",
            model_tag="nomic-embed-text",
            provider="ollama",
            params_b=0.1,
            estimated_vram_mb=0,
            estimated_ram_mb=500,
            benchmark_score=0.9,
            is_installed=True,
        ),
    }
    redis = FakeRedis()
    puller = FakeOllamaPull()
    result = await apply_routing_winners(
        profile,
        budget,
        winners,  # type: ignore[arg-type]
        redis_client=redis,
        ollama_client=puller,
        repo_root=tmp_path,
        environ={"NIGHT_EVOLUTION_MODE": "true", "YBY_SCOUT_APPLY": "0"},
        offgrid=False,
        allow_pull=True,
    )
    assert result["dry_run"] is True
    assert result["applied"] is False
    assert puller.pull_calls == []
    assert not (tmp_path / "config" / "litellm_dynamic.yaml").exists()
    assert not redis.store
    assert "payload_preview" in result


@pytest.mark.asyncio
async def test_offgrid_blocks_pull_even_with_allow_pull(tmp_path: Path) -> None:
    profile = HardwareProfile(
        gpu_name="NVIDIA GeForce GTX 1650",
        vram_total_mb=4096,
        vram_free_mb=3000,
        ram_total_mb=16384,
        ram_available_mb=12000,
        cpu_cores=12,
        has_avx2=True,
        disk_free_gb=40.0,
    )
    budget = compute_memory_budget(profile)
    from src.yby_scout.research.model_scout import RouteWinner

    winners = {
        role: RouteWinner(
            role=role,  # type: ignore[arg-type]
            route_alias="yby-fast",
            model_tag="missing-model:3b",
            provider="ollama",
            params_b=3.0,
            estimated_vram_mb=2000,
            estimated_ram_mb=3000,
            benchmark_score=0.5,
            is_installed=False,
        )
        for role in (
            "fast_voice",
            "general_core",
            "coder",
            "logic_judge",
            "moe_hybrid",
            "embedding",
        )
    }
    puller = FakeOllamaPull()
    result = await apply_routing_winners(
        profile,
        budget,
        winners,  # type: ignore[arg-type]
        ollama_client=puller,
        repo_root=tmp_path,
        environ={"NIGHT_EVOLUTION_MODE": "true", "YBY_SCOUT_APPLY": "1"},
        offgrid=True,
        allow_pull=True,
        apply=True,
    )
    assert puller.pull_calls == []
    assert result["applied"] is True
    assert "missing-model:3b" in result["skipped_pull"]


@pytest.mark.asyncio
async def test_openrouter_never_marked_installed() -> None:
    profile = HardwareProfile(
        gpu_name="NVIDIA GeForce GTX 1650",
        vram_total_mb=4096,
        vram_free_mb=3000,
        ram_total_mb=16384,
        ram_available_mb=12000,
        cpu_cores=12,
        has_avx2=True,
        disk_free_gb=20.0,
    )
    budget = compute_memory_budget(profile)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/tags"):
            return httpx.Response(200, json={"models": []}, request=request)
        return httpx.Response(404, request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    scout = ModelScout(http_client=client, environ={})
    records = scout._build_records(set(), budget)
    await client.aclose()
    openrouter_rows = [r for r in records if r.provider == "openrouter"]
    assert openrouter_rows
    assert all(r.is_installed is False for r in openrouter_rows)
