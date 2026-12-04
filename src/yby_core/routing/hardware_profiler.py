"""Detecção de hardware e orçamento seguro de memória por tier de VRAM."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

VRAM_RESERVE_MB = 700
RAM_RESERVE_MB = 3000
MIN_DISK_FREE_GB_FOR_PULL = 15.0

NvidiaSmiRunner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]


class HardwareProfile(BaseModel):
    """Capacidade real do host (GPU opcional; fallback seguro sem NVIDIA)."""

    model_config = ConfigDict(extra="forbid")

    gpu_name: str | None = None
    vram_total_mb: int = Field(default=0, ge=0)
    vram_free_mb: int = Field(default=0, ge=0)
    ram_total_mb: int = Field(..., ge=0)
    ram_available_mb: int = Field(..., ge=0)
    cpu_cores: int = Field(..., ge=1)
    has_avx2: bool = False
    disk_free_gb: float = Field(default=0.0, ge=0.0)


class RoutingMemoryBudget(BaseModel):
    """Envelope seguro por rota após reservas de SO/driver."""

    model_config = ConfigDict(extra="forbid")

    tier: Literal[1, 2, 3]
    vram_reserve_mb: int = VRAM_RESERVE_MB
    ram_reserve_mb: int = RAM_RESERVE_MB
    max_gpu_params_b: float
    max_hybrid_params_b: float
    quant: str = "Q4_K_M"
    num_ctx: int = 4096
    kv_cache_type: str | None = None
    embed_on_cpu: bool = True
    usable_vram_mb: int = 0
    usable_ram_mb: int = 0


def _default_nvidia_smi(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["nvidia-smi", *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=5.0,
    )


def _parse_meminfo_kb(meminfo: str, key: str) -> int:
    match = re.search(rf"^{re.escape(key)}:\s+(\d+)\s+kB", meminfo, re.MULTILINE)
    if not match:
        return 0
    return int(match.group(1))


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _disk_free_gb(path: Path) -> float:
    try:
        st = os.statvfs(path)
    except OSError:
        return 0.0
    return (st.f_bavail * st.f_frsize) / (1024.0**3)


def detect_hardware(
    *,
    nvidia_smi_runner: NvidiaSmiRunner | None = None,
    meminfo_text: str | None = None,
    cpuinfo_text: str | None = None,
    disk_path: Path | str | None = None,
) -> HardwareProfile:
    """Coleta GPU/RAM/CPU/disco com injeção total para testes offline."""

    runner = nvidia_smi_runner or _default_nvidia_smi
    gpu_name: str | None = None
    vram_total_mb = 0
    vram_free_mb = 0
    try:
        name_proc = runner(["--query-gpu=name", "--format=csv,noheader"])
        if name_proc.returncode == 0 and name_proc.stdout.strip():
            gpu_name = name_proc.stdout.strip().splitlines()[0].strip() or None
        mem_proc = runner(
            ["--query-gpu=memory.total,memory.free", "--format=csv,noheader,nounits"]
        )
        if mem_proc.returncode == 0 and mem_proc.stdout.strip():
            parts = [p.strip() for p in mem_proc.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 2:
                vram_total_mb = max(0, int(float(parts[0])))
                vram_free_mb = max(0, int(float(parts[1])))
    except (OSError, ValueError, subprocess.SubprocessError):
        gpu_name = None
        vram_total_mb = 0
        vram_free_mb = 0

    meminfo = meminfo_text if meminfo_text is not None else _read_text(Path("/proc/meminfo"))
    ram_total_kb = _parse_meminfo_kb(meminfo, "MemTotal")
    ram_avail_kb = _parse_meminfo_kb(meminfo, "MemAvailable") or _parse_meminfo_kb(
        meminfo, "MemFree"
    )
    ram_total_mb = max(0, ram_total_kb // 1024)
    ram_available_mb = max(0, ram_avail_kb // 1024)

    cpuinfo = cpuinfo_text if cpuinfo_text is not None else _read_text(Path("/proc/cpuinfo"))
    has_avx2 = "avx2" in cpuinfo.casefold()
    cpu_cores = os.cpu_count() or 1

    root = Path(disk_path) if disk_path is not None else Path("/")
    return HardwareProfile(
        gpu_name=gpu_name,
        vram_total_mb=vram_total_mb,
        vram_free_mb=vram_free_mb,
        ram_total_mb=ram_total_mb or 1,
        ram_available_mb=ram_available_mb,
        cpu_cores=max(1, int(cpu_cores)),
        has_avx2=has_avx2,
        disk_free_gb=round(_disk_free_gb(root), 2),
    )


def compute_memory_budget(profile: HardwareProfile) -> RoutingMemoryBudget:
    """Calcula tetos de parâmetros/quantização por faixa de VRAM + RAM."""

    usable_vram = max(0, int(profile.vram_total_mb) - VRAM_RESERVE_MB)
    usable_ram = max(0, int(profile.ram_available_mb) - RAM_RESERVE_MB)
    vram = int(profile.vram_total_mb)
    ram_total = int(profile.ram_total_mb)

    if vram <= 4096:
        hybrid = 8.0 if ram_total >= 16000 else 4.0
        return RoutingMemoryBudget(
            tier=1,
            max_gpu_params_b=4.0,
            max_hybrid_params_b=hybrid,
            quant="Q4_K_M",
            num_ctx=4096,
            kv_cache_type=None,
            embed_on_cpu=True,
            usable_vram_mb=usable_vram,
            usable_ram_mb=usable_ram,
        )

    if vram <= 12288:
        if ram_total >= 32000:
            hybrid = 35.0
            quant = "IQ3_M"
        elif ram_total >= 16000:
            hybrid = 26.0
            quant = "Q4_K_M"
        else:
            hybrid = 14.0
            quant = "Q4_K_M"
        return RoutingMemoryBudget(
            tier=2,
            max_gpu_params_b=14.0,
            max_hybrid_params_b=hybrid,
            quant=quant,
            num_ctx=8192,
            kv_cache_type="q8_0",
            embed_on_cpu=True,
            usable_vram_mb=usable_vram,
            usable_ram_mb=usable_ram,
        )

    # Tier 3: >16GB VRAM (inclui faixa 12–16GB tratada como densa maior se >12288)
    if vram > 16384:
        return RoutingMemoryBudget(
            tier=3,
            max_gpu_params_b=32.0,
            max_hybrid_params_b=35.0 if ram_total >= 32000 else 26.0,
            quant="Q4_K_M",
            num_ctx=8192,
            kv_cache_type="q8_0",
            embed_on_cpu=True,
            usable_vram_mb=usable_vram,
            usable_ram_mb=usable_ram,
        )

    # 12GB < vram <= 16GB: ainda Tier 2 com teto um pouco maior na GPU
    return RoutingMemoryBudget(
        tier=2,
        max_gpu_params_b=14.0,
        max_hybrid_params_b=26.0 if ram_total >= 16000 else 14.0,
        quant="Q4_K_M",
        num_ctx=8192,
        kv_cache_type="q8_0",
        embed_on_cpu=True,
        usable_vram_mb=usable_vram,
        usable_ram_mb=usable_ram,
    )


def estimate_vram_mb(params_b: float, *, quant: str = "Q4_K_M") -> int:
    """Heurística determinística: ~0.65 GB/B em Q4_K_M + overhead fixo."""

    factor = 0.55 if quant.upper().startswith("IQ3") else 0.65
    return int(params_b * factor * 1024) + 400


def estimate_ram_mb(params_b: float, *, hybrid: bool = False) -> int:
    base = int(params_b * 0.7 * 1024) + 800
    return base + (2048 if hybrid else 0)


def profile_from_mapping(data: Mapping[str, object]) -> HardwareProfile:
    return HardwareProfile.model_validate(dict(data))


__all__ = [
    "HardwareProfile",
    "MIN_DISK_FREE_GB_FOR_PULL",
    "RAM_RESERVE_MB",
    "RoutingMemoryBudget",
    "VRAM_RESERVE_MB",
    "compute_memory_budget",
    "detect_hardware",
    "estimate_ram_mb",
    "estimate_vram_mb",
]
