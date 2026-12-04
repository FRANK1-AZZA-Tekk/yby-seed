"""Aplica vencedores do scout: YAML LiteLLM dinâmico, Redis e Obsidian."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

import httpx
import yaml

from src.yby_scout.research.model_scout import ModelRole, RouteWinner
from src.yby_scout.routing.hardware_profiler import (
    MIN_DISK_FREE_GB_FOR_PULL,
    HardwareProfile,
    RoutingMemoryBudget,
)

logger = logging.getLogger(__name__)

REDIS_ACTIVE_PROFILE_KEY = "yby:routing:active_profile"
NIGHT_EVOLUTION_REDIS_KEY = "NIGHT_EVOLUTION_MODE"

_REPO_ROOT = Path(__file__).resolve().parents[3]


class RedisLike(Protocol):
    async def get(self, key: str) -> Any: ...

    async def set(self, key: str, value: str, *, ttl_seconds: int | None = None) -> None: ...


class OllamaPullClient(Protocol):
    async def pull(self, model: str) -> bool: ...

    async def healthcheck(self, model: str) -> bool: ...


OffgridChecker = Callable[..., Awaitable[bool]]


def _as_bool(raw: str | None) -> bool:
    if raw is None:
        return False
    return str(raw).strip().casefold() in {"1", "true", "yes", "on"}


async def is_night_evolution_mode(
    *,
    redis_client: RedisLike | None = None,
    environ: Mapping[str, str] | None = None,
) -> bool:
    if redis_client is not None:
        try:
            value = await redis_client.get(NIGHT_EVOLUTION_REDIS_KEY)
        except Exception:  # noqa: BLE001
            value = None
        if value is not None:
            if isinstance(value, bytes):
                value = value.decode("utf-8", errors="replace")
            return _as_bool(str(value))
    source = environ if environ is not None else os.environ
    return _as_bool(source.get("NIGHT_EVOLUTION_MODE") or source.get("YBY_NIGHT_EVOLUTION_MODE"))


class HttpxOllamaClient:
    """Cliente mínimo pull + healthcheck via generate ping."""

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:11434",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._http_client = http_client
        self._owns = http_client is None
        self.pull_calls: list[str] = []

    async def _client(self) -> httpx.AsyncClient:
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(timeout=120.0)
        return self._http_client

    async def pull(self, model: str) -> bool:
        self.pull_calls.append(model)
        client = await self._client()
        try:
            resp = await client.post(f"{self.base_url}/api/pull", json={"name": model})
            return resp.status_code < 400
        except Exception as exc:  # noqa: BLE001
            logger.warning("ollama pull falhou: %s", type(exc).__name__)
            return False

    async def healthcheck(self, model: str) -> bool:
        client = await self._client()
        try:
            resp = await client.post(
                f"{self.base_url}/api/generate",
                json={
                    "model": model,
                    "prompt": "ping",
                    "stream": False,
                    "format": "json",
                    "options": {"num_predict": 16, "num_gpu": 0},
                },
            )
            if resp.status_code >= 400:
                return False
            data = resp.json()
            return isinstance(data, dict) and bool(data.get("response") is not None or data)
        except Exception:  # noqa: BLE001
            return False

    async def aclose(self) -> None:
        if self._owns and self._http_client is not None:
            await self._http_client.aclose()
            self._http_client = None


def build_litellm_dynamic_yaml(
    winners: Mapping[ModelRole, RouteWinner],
    budget: RoutingMemoryBudget,
) -> dict[str, Any]:
    """Monta model_list dinâmico com aliases yby-*."""

    def ollama_entry(name: str, tag: str) -> dict[str, Any]:
        return {
            "model_name": name,
            "litellm_params": {
                "model": f"ollama/{tag}",
                "api_base": "os.environ/OLLAMA_API_BASE",
            },
        }

    fast = winners["fast_voice"].model_tag
    core = winners["general_core"].model_tag
    coder = winners["coder"].model_tag
    judge = winners["logic_judge"].model_tag
    embed = winners["embedding"].model_tag

    model_list = [
        ollama_entry("yby-local", fast),
        ollama_entry("yby-fast", fast),
        ollama_entry("yby-core", core),
        ollama_entry("yby-code", coder),
        ollama_entry("yby-coder", coder),
        ollama_entry("yby-judge-local", judge),
        ollama_entry("yby-embed", embed),
        {
            "model_name": "yby-cloud-frontier",
            "litellm_params": {"model": "openrouter/openrouter/free"},
        },
        {
            "model_name": "yby-mobile-fallback",
            "litellm_params": {
                "model": "openai/qwen2.5-coder-3b-instruct",
                "api_base": "os.environ/YBY_POCKETPAL_BASE_URL",
                "api_key": "pocketpal-local",
            },
        },
    ]
    return {
        "model_list": model_list,
        "router_settings": {
            "routing_strategy": "simple-shuffle",
            "num_retries": 2,
            "timeout": 120,
        },
        "yby_memory_budget": {
            "tier": budget.tier,
            "num_ctx": budget.num_ctx,
            "kv_cache_type": budget.kv_cache_type,
            "quant": budget.quant,
            "embed_on_cpu": budget.embed_on_cpu,
            "max_gpu_params_b": budget.max_gpu_params_b,
            "max_hybrid_params_b": budget.max_hybrid_params_b,
        },
    }


def render_obsidian_status(
    profile: HardwareProfile,
    budget: RoutingMemoryBudget,
    winners: Mapping[ModelRole, RouteWinner],
    *,
    now: datetime | None = None,
) -> str:
    stamp = now or datetime.now(timezone.utc)
    lines = [
        "---",
        "type: hardware-routing",
        f"updated_at: {stamp.strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "offline_ready: true",
        "tags:",
        "  - yby-research",
        "  - hardware",
        "  - routing",
        "---",
        "",
        "# Hardware routing status",
        "",
        f"- GPU: `{profile.gpu_name or 'none'}`",
        f"- VRAM: {profile.vram_total_mb} MB (livre {profile.vram_free_mb} MB)",
        f"- RAM: {profile.ram_total_mb} MB (disponível {profile.ram_available_mb} MB)",
        f"- CPU cores: {profile.cpu_cores}, AVX2={profile.has_avx2}",
        f"- Disco livre: {profile.disk_free_gb} GB",
        f"- Tier orçamento: **{budget.tier}** (GPU ≤ {budget.max_gpu_params_b}B, "
        f"híbrido ≤ {budget.max_hybrid_params_b}B, quant `{budget.quant}`, "
        f"num_ctx={budget.num_ctx})",
        "",
        "## Modelos eleitos",
        "",
    ]
    for role, winner in winners.items():
        urls = ", ".join(winner.source_urls) if winner.source_urls else "_sem fonte_"
        lines.append(
            f"### `{winner.route_alias}` ({role})\n"
            f"- Modelo: `{winner.model_tag}` ({winner.provider})\n"
            f"- Params: {winner.params_b}B | VRAM est. {winner.estimated_vram_mb} MB\n"
            f"- Instalado: {winner.is_installed}\n"
            f"- Motivo: {winner.reason}\n"
            f"- Fontes: {urls}\n"
        )
    return "\n".join(lines).rstrip() + "\n"


def scout_apply_enabled(
    *,
    apply: bool | None = None,
    environ: Mapping[str, str] | None = None,
) -> bool:
    """Escrita YAML/Redis/Obsidian é opt-in (S1). Default off: `YBY_SCOUT_APPLY=0`."""

    if apply is not None:
        return bool(apply)
    source = environ if environ is not None else os.environ
    return _as_bool(source.get("YBY_SCOUT_APPLY"))


async def apply_routing_winners(
    profile: HardwareProfile,
    budget: RoutingMemoryBudget,
    winners: Mapping[ModelRole, RouteWinner],
    *,
    redis_client: RedisLike | None = None,
    ollama_client: OllamaPullClient | None = None,
    repo_root: Path | None = None,
    environ: Mapping[str, str] | None = None,
    offgrid: bool = False,
    allow_pull: bool | None = None,
    apply: bool | None = None,
) -> dict[str, Any]:
    """Aplica vencedores do scout.

    Por padrão é **dry-run** (sem gravar YAML/Redis/Obsidian e sem pull): exige
    `apply=True` ou `YBY_SCOUT_APPLY=1` (confirmação S1 / HITL humano).
    Pull ainda exige noite + online + disco ≥ 15GB (ou `allow_pull` explícito)
    e nunca roda em OFFGRID.
    """

    root = Path(repo_root) if repo_root is not None else _REPO_ROOT
    env = environ if environ is not None else os.environ
    night = await is_night_evolution_mode(redis_client=redis_client, environ=env)
    do_apply = scout_apply_enabled(apply=apply, environ=env)
    can_pull = (
        allow_pull
        if allow_pull is not None
        else (night and not offgrid and profile.disk_free_gb >= MIN_DISK_FREE_GB_FOR_PULL)
    )
    # Pull só com apply liberado e nunca em OFFGRID (mesmo se allow_pull=True por engano).
    can_pull = bool(can_pull) and do_apply and not offgrid

    pulled: list[str] = []
    skipped_pull: list[str] = []
    client = ollama_client
    if can_pull and client is not None:
        for winner in winners.values():
            if winner.provider != "ollama" or winner.is_installed:
                continue
            ok_pull = await client.pull(winner.model_tag)
            if not ok_pull:
                skipped_pull.append(winner.model_tag)
                continue
            ok_health = await client.healthcheck(winner.model_tag)
            if ok_health:
                pulled.append(winner.model_tag)
                winner.is_installed = True
            else:
                skipped_pull.append(winner.model_tag)
                logger.warning(
                    "healthcheck falhou para %s — mantendo modelo anterior no YAML",
                    winner.model_tag,
                )
    elif not can_pull:
        for winner in winners.values():
            if winner.provider == "ollama" and not winner.is_installed:
                skipped_pull.append(winner.model_tag)

    payload = build_litellm_dynamic_yaml(winners, budget)
    status_md = render_obsidian_status(profile, budget, winners)
    yaml_path = root / "config" / "litellm_dynamic.yaml"
    vault_path = (
        root / "docs" / "yby-vault-template" / "04-Evolucao" / "hardware-routing-status.md"
    )

    active = {
        "profile": profile.model_dump(),
        "budget": budget.model_dump(),
        "winners": {k: v.model_dump() for k, v in winners.items()},
        "pulled": pulled,
        "skipped_pull": skipped_pull,
        "night_evolution_mode": night,
        "offgrid": offgrid,
        "applied": False,
        "dry_run": True,
        "payload_preview": payload,
    }

    if not do_apply:
        logger.info(
            "scout dry-run: YBY_SCOUT_APPLY off — sem escrita YAML/Redis/Obsidian/pull"
        )
        return active

    yaml_path.parent.mkdir(parents=True, exist_ok=True)
    yaml_path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    vault_path.parent.mkdir(parents=True, exist_ok=True)
    vault_path.write_text(status_md, encoding="utf-8")

    active["applied"] = True
    active["dry_run"] = False
    active.pop("payload_preview", None)

    if redis_client is not None:
        try:
            await redis_client.set(REDIS_ACTIVE_PROFILE_KEY, json.dumps(active, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Redis active_profile falhou: %s", type(exc).__name__)

    return active


__all__ = [
    "HttpxOllamaClient",
    "REDIS_ACTIVE_PROFILE_KEY",
    "apply_routing_winners",
    "build_litellm_dynamic_yaml",
    "is_night_evolution_mode",
    "render_obsidian_status",
    "scout_apply_enabled",
]
