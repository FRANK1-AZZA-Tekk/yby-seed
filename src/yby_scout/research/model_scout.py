"""Scout diário de modelos locais/cloud compatíveis com o orçamento de hardware."""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from src.yby_scout.research.offgrid import is_offgrid_mode
from src.yby_scout.routing.hardware_profiler import (
    HardwareProfile,
    RoutingMemoryBudget,
    estimate_ram_mb,
    estimate_vram_mb,
)

logger = logging.getLogger(__name__)

ModelRole = Literal[
    "fast_voice",
    "general_core",
    "coder",
    "logic_judge",
    "moe_hybrid",
    "embedding",
]

ROUTE_ROLES: tuple[ModelRole, ...] = (
    "fast_voice",
    "general_core",
    "coder",
    "logic_judge",
    "moe_hybrid",
    "embedding",
)

ROLE_TO_ALIAS: dict[ModelRole, str] = {
    "fast_voice": "yby-fast",
    "general_core": "yby-core",
    "coder": "yby-coder",
    "logic_judge": "yby-judge-local",
    "moe_hybrid": "yby-judge-local",
    "embedding": "yby-embed",
}

# Catálogo seed determinístico (offline / baseline).
_SEED_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "model_tag": "qwen2.5-coder:3b",
        "provider": "ollama",
        "role": "fast_voice",
        "params_b": 3.0,
        "active_params_b": 3.0,
        "benchmark_score": 0.82,
        "source_urls": ["https://ollama.com/library/qwen2.5-coder"],
    },
    {
        "model_tag": "qwen2.5-coder:3b",
        "provider": "ollama",
        "role": "general_core",
        "params_b": 3.0,
        "active_params_b": 3.0,
        "benchmark_score": 0.80,
        "source_urls": ["https://ollama.com/library/qwen2.5-coder"],
    },
    {
        "model_tag": "qwen2.5-coder:7b",
        "provider": "ollama",
        "role": "coder",
        "params_b": 7.0,
        "active_params_b": 7.0,
        "benchmark_score": 0.88,
        "source_urls": ["https://ollama.com/library/qwen2.5-coder"],
    },
    {
        "model_tag": "qwen2.5-coder:7b",
        "provider": "ollama",
        "role": "logic_judge",
        "params_b": 7.0,
        "active_params_b": 7.0,
        "benchmark_score": 0.84,
        "source_urls": ["https://ollama.com/library/qwen2.5-coder"],
    },
    {
        "model_tag": "qwen2.5-coder:7b",
        "provider": "ollama",
        "role": "moe_hybrid",
        "params_b": 7.0,
        "active_params_b": 7.0,
        "benchmark_score": 0.83,
        "source_urls": ["https://ollama.com/library/qwen2.5-coder"],
    },
    {
        "model_tag": "qwen2.5:14b-instruct-q4_K_M",
        "provider": "ollama",
        "role": "general_core",
        "params_b": 14.0,
        "active_params_b": 14.0,
        "benchmark_score": 0.90,
        "source_urls": ["https://ollama.com/library/qwen2.5"],
    },
    {
        "model_tag": "qwen2.5:14b-instruct-q4_K_M",
        "provider": "ollama",
        "role": "coder",
        "params_b": 14.0,
        "active_params_b": 14.0,
        "benchmark_score": 0.91,
        "source_urls": ["https://ollama.com/library/qwen2.5"],
    },
    {
        "model_tag": "qwen2.5:32b-instruct-q4_K_M",
        "provider": "ollama",
        "role": "moe_hybrid",
        "params_b": 32.0,
        "active_params_b": 32.0,
        "benchmark_score": 0.86,
        "source_urls": ["https://ollama.com/library/qwen2.5"],
    },
    {
        "model_tag": "qwen2.5:14b-instruct-q4_K_M",
        "provider": "ollama",
        "role": "logic_judge",
        "params_b": 14.0,
        "active_params_b": 14.0,
        "benchmark_score": 0.89,
        "source_urls": ["https://ollama.com/library/qwen2.5"],
    },
    {
        "model_tag": "nomic-embed-text",
        "provider": "ollama",
        "role": "embedding",
        "params_b": 0.137,
        "active_params_b": 0.137,
        "benchmark_score": 0.95,
        "source_urls": ["https://ollama.com/library/nomic-embed-text"],
    },
    {
        "model_tag": "openrouter/free",
        "provider": "openrouter",
        "role": "general_core",
        "params_b": 0.0,
        "active_params_b": 0.0,
        "benchmark_score": 0.70,
        "source_urls": ["https://openrouter.ai/"],
    },
)

OffgridChecker = Callable[..., Awaitable[bool]]
_PARAMS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[bB]\b")


class ModelBenchmarkRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_tag: str
    provider: Literal["ollama", "openrouter"]
    role: ModelRole
    params_b: float = Field(..., ge=0)
    active_params_b: float | None = None
    estimated_vram_mb: int = Field(..., ge=0)
    estimated_ram_mb: int = Field(..., ge=0)
    benchmark_score: float = 0.0
    source_urls: list[str] = Field(default_factory=list)
    is_installed: bool = False


class RouteWinner(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: ModelRole
    route_alias: str
    model_tag: str
    provider: str
    params_b: float
    estimated_vram_mb: int
    estimated_ram_mb: int
    benchmark_score: float
    source_urls: list[str] = Field(default_factory=list)
    is_installed: bool = False
    reason: str = ""


def _parse_params_from_tag(tag: str) -> float | None:
    match = _PARAMS_RE.search(tag.replace("-", " ").replace(":", " "))
    if not match:
        # padrões ollama tipo qwen2.5-coder:3b
        m2 = re.search(r":(\d+(?:\.\d+)?)b\b", tag.casefold())
        if not m2:
            return None
        return float(m2.group(1))
    return float(match.group(1))


def _fits_budget(
    record: ModelBenchmarkRecord,
    budget: RoutingMemoryBudget,
    *,
    for_gpu: bool,
) -> bool:
    if record.role == "embedding":
        return True
    if record.provider == "openrouter":
        return True
    max_params = budget.max_gpu_params_b if for_gpu else budget.max_hybrid_params_b
    if record.params_b > max_params + 1e-6:
        return False
    if for_gpu and record.estimated_vram_mb > budget.usable_vram_mb > 0:
        # se usable_vram conhecido e estimado estoura, rejeita
        if budget.usable_vram_mb > 0 and record.estimated_vram_mb > budget.usable_vram_mb:
            return False
    return True


def _role_uses_gpu(role: ModelRole) -> bool:
    return role in {"fast_voice", "general_core", "coder"}


class ModelScout:
    """Elege Top-1 por papel respeitando RoutingMemoryBudget e modo offgrid."""

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient | None = None,
        offgrid_checker: OffgridChecker | None = None,
        environ: Mapping[str, str] | None = None,
        ollama_base_url: str = "http://127.0.0.1:11434",
        seed_catalog: Sequence[Mapping[str, Any]] | None = None,
    ) -> None:
        self._http_client = http_client
        self._owns_client = http_client is None
        self._offgrid_checker = offgrid_checker or is_offgrid_mode
        self._environ = environ
        self.ollama_base_url = ollama_base_url.rstrip("/")
        self._seed_catalog = tuple(seed_catalog) if seed_catalog is not None else _SEED_CATALOG
        self.last_online_calls: list[str] = []

    async def _client(self) -> httpx.AsyncClient:
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(timeout=20.0)
        return self._http_client

    async def list_installed_tags(self) -> set[str]:
        client = await self._client()
        try:
            resp = await client.get(f"{self.ollama_base_url}/api/tags")
            if resp.status_code >= 400:
                return set()
            payload = resp.json()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Ollama /api/tags falhou: %s", type(exc).__name__)
            return set()
        models = payload.get("models") if isinstance(payload, dict) else None
        if not isinstance(models, list):
            return set()
        tags: set[str] = set()
        for item in models:
            if isinstance(item, dict):
                name = str(item.get("name") or item.get("model") or "").strip()
                if name:
                    tags.add(name)
                    tags.add(name.split(":")[0])
        return tags

    def _build_records(
        self,
        installed: set[str],
        budget: RoutingMemoryBudget,
        extra: Sequence[Mapping[str, Any]] | None = None,
    ) -> list[ModelBenchmarkRecord]:
        rows: list[ModelBenchmarkRecord] = []
        for raw in list(self._seed_catalog) + list(extra or ()):
            tag = str(raw["model_tag"])
            role = str(raw["role"])
            params = float(raw.get("params_b") or _parse_params_from_tag(tag) or 0.0)
            quant = budget.quant
            vram = int(raw.get("estimated_vram_mb") or estimate_vram_mb(params, quant=quant))
            ram = int(
                raw.get("estimated_ram_mb")
                or estimate_ram_mb(params, hybrid=role in {"logic_judge", "moe_hybrid"})
            )
            # OpenRouter nunca conta como "instalado" local (OFFGRID / D12).
            provider = str(raw.get("provider") or "ollama")
            if provider == "openrouter":
                is_installed = False
            else:
                is_installed = tag in installed or tag.split(":")[0] in installed
            rows.append(
                ModelBenchmarkRecord(
                    model_tag=tag,
                    provider=raw.get("provider") or "ollama",  # type: ignore[arg-type]
                    role=role,  # type: ignore[arg-type]
                    params_b=params,
                    active_params_b=float(raw.get("active_params_b") or params),
                    estimated_vram_mb=vram,
                    estimated_ram_mb=ram,
                    benchmark_score=float(raw.get("benchmark_score") or 0.0),
                    source_urls=[str(u) for u in (raw.get("source_urls") or [])],
                    is_installed=is_installed,
                )
            )
        return rows

    async def _fetch_online_extras(self) -> list[dict[str, Any]]:
        """Fontes opcionais online; falhas são engolidas (offline-first)."""

        self.last_online_calls.append("online_enrichment")
        extras: list[dict[str, Any]] = []
        client = await self._client()
        # Hugging Face trending GGUF (best-effort)
        try:
            resp = await client.get(
                "https://huggingface.co/api/models",
                params={"filter": "gguf", "sort": "downloads", "limit": 5},
            )
            if resp.status_code < 400:
                self.last_online_calls.append("huggingface")
                payload = resp.json()
                if isinstance(payload, list):
                    for item in payload[:5]:
                        if not isinstance(item, dict):
                            continue
                        model_id = str(item.get("id") or "")
                        params = _parse_params_from_tag(model_id) or 7.0
                        extras.append(
                            {
                                "model_tag": model_id.replace("/", "-")[:80],
                                "provider": "ollama",
                                "role": "coder",
                                "params_b": params,
                                "benchmark_score": 0.75,
                                "source_urls": [f"https://huggingface.co/{model_id}"],
                            }
                        )
        except Exception:  # noqa: BLE001
            logger.info("HF enrichment indisponível — seguindo catálogo local")
        return extras

    async def scout(
        self,
        profile: HardwareProfile,
        budget: RoutingMemoryBudget,
        *,
        force_offline: bool | None = None,
    ) -> dict[ModelRole, RouteWinner]:
        offline = (
            force_offline
            if force_offline is not None
            else await self._offgrid_checker(redis_client=None, environ=self._environ)
        )
        installed = await self.list_installed_tags()
        extras: list[dict[str, Any]] = []
        if not offline:
            extras = await self._fetch_online_extras()
        else:
            self.last_online_calls = []

        records = self._build_records(installed, budget, extras)
        winners: dict[ModelRole, RouteWinner] = {}
        for role in ROUTE_ROLES:
            candidates = [r for r in records if r.role == role]
            if offline:
                candidates = [r for r in candidates if r.is_installed]
            gpu_role = _role_uses_gpu(role)
            hybrid_role = role in {"logic_judge", "moe_hybrid"}
            fitted = [
                r
                for r in candidates
                if _fits_budget(r, budget, for_gpu=gpu_role and not hybrid_role)
            ]
            if not fitted and not offline:
                # online: permite recomendação não instalada que caiba no orçamento
                fitted = [
                    r
                    for r in records
                    if r.role == role
                    and _fits_budget(r, budget, for_gpu=gpu_role and not hybrid_role)
                ]
            if not fitted:
                # fallback seguro: menor modelo do papel que ainda caiba no teto híbrido/GPU
                pool = [r for r in records if r.role == role]
                if offline:
                    pool = [r for r in pool if r.is_installed]
                fitted = [
                    r
                    for r in pool
                    if _fits_budget(r, budget, for_gpu=gpu_role and not hybrid_role)
                ]
                if not fitted:
                    fitted = sorted(pool, key=lambda x: (x.params_b, -x.benchmark_score))[:1]
            fitted.sort(key=lambda r: (-r.benchmark_score, r.params_b, r.model_tag))
            best = fitted[0]
            reason = (
                f"tier={budget.tier} max_gpu={budget.max_gpu_params_b}B "
                f"max_hybrid={budget.max_hybrid_params_b}B quant={budget.quant}; "
                f"escolhido {best.model_tag} score={best.benchmark_score:.2f}"
            )
            if offline:
                reason = "OFFGRID: " + reason + " (somente instalados)"
            winners[role] = RouteWinner(
                role=role,
                route_alias=ROLE_TO_ALIAS[role],
                model_tag=best.model_tag,
                provider=best.provider,
                params_b=best.params_b,
                estimated_vram_mb=best.estimated_vram_mb,
                estimated_ram_mb=best.estimated_ram_mb,
                benchmark_score=best.benchmark_score,
                source_urls=list(best.source_urls),
                is_installed=best.is_installed,
                reason=reason,
            )
        return winners

    async def aclose(self) -> None:
        if self._owns_client and self._http_client is not None:
            await self._http_client.aclose()
            self._http_client = None


__all__ = [
    "ModelBenchmarkRecord",
    "ModelRole",
    "ModelScout",
    "ROLE_TO_ALIAS",
    "ROUTE_ROLES",
    "RouteWinner",
]
