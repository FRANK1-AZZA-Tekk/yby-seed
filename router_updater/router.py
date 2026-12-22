"""Roteador local por lane. A decisão não consulta a rede."""

from __future__ import annotations

import os
import random
import re
import threading
import time
from typing import Any

from router_updater import db
from router_updater.io_util import read_json
from router_updater.paths import catalog_path, router_config_path

CRITICAL_LANES = frozenset({"hard_reasoning", "private_code", "media_final_image", "media_final_video"})
SURVIVAL_COST_USD = 0.005
CANARY_TRAFFIC_RATIO = 0.10

_LOCK = threading.Lock()
_CACHE: dict[str, Any] = {
    "config": None,
    "config_mtime": None,
    "catalog": None,
    "catalog_mtime": None,
    "budget": None,
    "circuits": {},
    "runtime_loaded": False,
}


def _truthy(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name, "").strip().casefold()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on", "sim"}


def _monthly_cap() -> float:
    raw = os.environ.get("YBY_MONTHLY_BUDGET_USD", "").strip()
    if not raw:
        return db.DEFAULT_HARD_CAP_USD
    try:
        value = float(raw)
    except ValueError:
        return db.DEFAULT_HARD_CAP_USD
    return value if value > 0 else db.DEFAULT_HARD_CAP_USD


def _ollama_model() -> str:
    return os.environ.get("YBY_OLLAMA_FALLBACK_MODEL", "").strip() or os.environ.get(
        "YBY_LOCAL_MODEL", "qwen2.5-coder:3b"
    )


def _mtime(path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def _load_json_cached(path, cache_key: str, mtime_key: str) -> dict[str, Any] | None:
    current = _mtime(path)
    if current is None:
        _CACHE[cache_key] = None
        _CACHE[mtime_key] = None
        return None
    if _CACHE[cache_key] is not None and _CACHE[mtime_key] == current:
        return _CACHE[cache_key]
    payload = read_json(path)
    _CACHE[cache_key] = payload if isinstance(payload, dict) else None
    _CACHE[mtime_key] = current
    return _CACHE[cache_key]


def _catalog_index() -> dict[str, dict[str, Any]]:
    payload = _load_json_cached(catalog_path(), "catalog", "catalog_mtime")
    models = []
    if payload and isinstance(payload.get("models"), list):
        models = payload["models"]
    return {str(row["id"]): row for row in models if isinstance(row, dict) and row.get("id")}


def _config() -> dict[str, Any] | None:
    return _load_json_cached(router_config_path(), "config", "config_mtime")


def reset_runtime_cache() -> None:
    with _LOCK:
        _CACHE["config"] = None
        _CACHE["config_mtime"] = None
        _CACHE["catalog"] = None
        _CACHE["catalog_mtime"] = None
        _CACHE["budget"] = None
        _CACHE["circuits"] = {}
        _CACHE["runtime_loaded"] = False


def _refresh_budget(conn) -> dict[str, Any]:
    cap = _monthly_cap()
    budget = db.get_budget(conn)
    if abs(float(budget["hard_cap_usd"]) - cap) > 1e-9:
        budget = db.set_spend(
            conn,
            float(budget["spent_usd"]),
            hard_cap_usd=cap,
        )
    _CACHE["budget"] = budget
    return budget


def _circuit_map(conn) -> dict[str, dict[str, Any]]:
    rows = conn.execute("SELECT * FROM circuit_state").fetchall()
    mapped = {}
    for row in rows:
        mapped[row["model_slug"]] = {
            "model_slug": row["model_slug"],
            "consecutive_failures": int(row["consecutive_failures"]),
            "cooldown_until": row["cooldown_until"],
            "last_error": row["last_error"],
            "last_cooldown_seconds": float(row["last_cooldown_seconds"] or 0.0),
        }
    _CACHE["circuits"] = mapped
    _CACHE["runtime_loaded"] = True
    return mapped


def _model_meta(slug: str, catalog: dict[str, dict[str, Any]], ranked: list[dict[str, Any]]) -> dict[str, Any]:
    if slug in catalog:
        return catalog[slug]
    for row in ranked:
        if row.get("slug") == slug:
            return {
                "id": slug,
                "is_free": bool(row.get("is_free")),
                "is_tee": bool(row.get("is_tee")),
                "estimated_cost_usd": float(row.get("estimated_cost_usd") or 0.0),
            }
    return {"id": slug, "is_free": slug.endswith(":free"), "is_tee": slug.endswith(":tee")}


def _estimated_cost(meta: dict[str, Any], ranked_row: dict[str, Any] | None) -> float:
    if meta.get("is_free"):
        return 0.0
    if ranked_row and ranked_row.get("estimated_cost_usd") is not None:
        return float(ranked_row["estimated_cost_usd"])
    return float(meta.get("estimated_cost_usd") or 0.0)


def _lane_order(config: dict[str, Any], lane: str) -> tuple[str, list[str], str | None, dict[str, Any]]:
    lanes = config.get("lanes") or {}
    row = lanes.get(lane) or {}
    primary = row.get("primary")
    fallbacks = [str(item) for item in (row.get("fallbacks") or []) if item]
    canary = row.get("canary")
    ordered: list[str] = []
    if primary:
        ordered.append(str(primary))
    for slug in fallbacks:
        if slug not in ordered:
            ordered.append(slug)
    return str(primary) if primary else "", ordered, str(canary) if canary else None, row


def _privacy_ok(lane: str, sensitive: bool, meta: dict[str, Any]) -> bool:
    if not (sensitive or lane == "private_code"):
        return True
    if meta.get("is_free"):
        return False
    return bool(meta.get("is_tee"))


def _budget_ok(mode: str, meta: dict[str, Any], cost: float) -> bool:
    if mode == "locked_free_only":
        return bool(meta.get("is_free"))
    if mode == "survival":
        return bool(meta.get("is_free")) or cost <= SURVIVAL_COST_USD
    return True


def _resolve_lane(lane: str, mode: str, force_frontier: bool) -> str:
    if mode == "eco_strict" and lane == "hard_reasoning" and not force_frontier:
        return "coding_exec"
    return lane


def select_route(
    lane: str,
    sensitive: bool = False,
    est_tokens: int = 0,
    force_frontier: bool = False,
) -> dict[str, Any]:
    """Escolhe primary/fallbacks sem rede. Overhead local deve ficar abaixo de 5 ms."""

    started_ns = time.perf_counter_ns()
    with _LOCK:
        config = _config()
        catalog = _catalog_index()
        budget = _CACHE["budget"]
        circuits = _CACHE["circuits"]
        if not _CACHE["runtime_loaded"] or budget is None:
            conn = db.connect()
            try:
                budget = _refresh_budget(conn)
                circuits = _circuit_map(conn)
            finally:
                conn.close()

        mode = str(budget.get("mode") or "eco_balanced")
        resolved_lane = _resolve_lane(lane, mode, force_frontier)
        reasons: list[str] = [f"budget:{mode}"]
        if resolved_lane != lane:
            reasons.append(f"eco_strict rebaixa {lane} para {resolved_lane}")

        ollama = _ollama_model()
        empty = {
            "mode": mode,
            "primary": None,
            "fallbacks": [],
            "canary": None,
            "use_ollama_fallback": True,
            "scrubbed_required": True,
            "reason": "",
            "ollama_model": ollama,
            "lane": resolved_lane,
        }

        if config is None:
            empty["reason"] = "router_config.json ausente; fallback Ollama local"
            empty["elapsed_ns"] = time.perf_counter_ns() - started_ns
            return empty

        _primary, ordered, canary, lane_row = _lane_order(config, resolved_lane)
        ranked = list(lane_row.get("ranked") or [])
        ranked_by_slug = {row.get("slug"): row for row in ranked if isinstance(row, dict)}
        sensitive_route = bool(sensitive or lane == "private_code" or resolved_lane == "private_code")
        if sensitive_route:
            reasons.append("privacidade: somente TEE ou Ollama")
            mode_locked_sensitive = mode == "locked_free_only"
        else:
            mode_locked_sensitive = False

        chosen: list[str] = []
        now = time.time()
        for slug in ordered:
            meta = _model_meta(slug, catalog, ranked)
            cost = _estimated_cost(meta, ranked_by_slug.get(slug))
            context = int(meta.get("effective_context") or meta.get("context_length") or 0)
            if est_tokens and context and est_tokens > context:
                continue
            if not _privacy_ok(resolved_lane if resolved_lane == "private_code" else lane, sensitive, meta):
                continue
            if sensitive_route and not meta.get("is_tee"):
                continue
            if mode_locked_sensitive:
                continue
            if not _budget_ok(mode, meta, cost):
                continue
            state = circuits.get(slug) or {}
            if db.circuit_open(state, now=now):
                continue
            chosen.append(slug)

        canary_enabled = _truthy("YBY_ENABLE_CANARY_TRAFFIC", False)
        use_canary = False
        if (
            canary_enabled
            and canary
            and not sensitive_route
            and lane not in CRITICAL_LANES
            and canary in chosen
            and random.random() < CANARY_TRAFFIC_RATIO
        ):
            use_canary = True
            chosen = [canary] + [slug for slug in chosen if slug != canary]
            reasons.append("canary traffic 10%")

        if not chosen:
            empty["reason"] = "; ".join(reasons + ["nenhum modelo de nuvem elegível"])
            empty["scrubbed_required"] = True
            empty["elapsed_ns"] = time.perf_counter_ns() - started_ns
            return empty

        primary = chosen[0]
        fallbacks = chosen[1:]
        primary_meta = _model_meta(primary, catalog, ranked)
        scrubbed = bool(primary_meta.get("is_free") or not primary_meta.get("is_tee") or sensitive_route)
        result = {
            "mode": mode,
            "primary": primary,
            "fallbacks": fallbacks,
            "canary": canary,
            "use_ollama_fallback": False,
            "scrubbed_required": scrubbed,
            "reason": "; ".join(reasons),
            "ollama_model": ollama,
            "lane": resolved_lane,
            "canary_routed": use_canary,
        }
        result["elapsed_ns"] = time.perf_counter_ns() - started_ns
        return result


def _is_breaker_failure(error_type: str | None, http_status: int | None) -> bool:
    if http_status == 429 or (http_status is not None and http_status >= 500):
        return True
    folded = (error_type or "").casefold()
    return folded in {"timeout", "http_429", "http_5xx", "server_error"}


def record_outcome(
    *,
    lane: str,
    model_slug: str,
    success: bool,
    is_canary: bool = False,
    error_type: str | None = None,
    http_status: int | None = None,
    retry_count: int = 0,
    latency_ttft_ms: float | None = None,
    latency_total_ms: float | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    cost_usd: float = 0.0,
    used_fallback: bool = False,
    user_feedback: int = 0,
) -> int:
    conn = db.connect()
    try:
        exec_id = db.record_execution(
            conn,
            lane=lane,
            model_slug=model_slug,
            success=success,
            is_canary=is_canary,
            error_type=error_type,
            http_status=http_status,
            retry_count=retry_count,
            latency_ttft_ms=latency_ttft_ms,
            latency_total_ms=latency_total_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
            used_fallback=used_fallback,
            user_feedback=user_feedback,
        )
        budget = db.add_spend(conn, cost_usd, hard_cap_usd=_monthly_cap())
        if success:
            db.note_success(conn, model_slug)
        elif _is_breaker_failure(error_type, http_status):
            db.note_failure(conn, model_slug, error=error_type or f"http_{http_status}")
        with _LOCK:
            _CACHE["budget"] = budget
            _CACHE["circuits"] = _circuit_map(conn)
        return exec_id
    finally:
        conn.close()


_FALLBACK_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer [REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"), "[API_KEY_REDACTED]"),
    (re.compile(r"(?i)\b(api[_-]?key|token|password|passwd|secret)\b\s*[:=]\s*\S+"), r"\1=[REDACTED]"),
    (
        re.compile(r"(?i)\b([A-Z0-9_]*(?:API_KEY|TOKEN|SECRET|PASSWORD))\s*=\s*\S+"),
        r"\1=[REDACTED]",
    ),
)


def scrub_hook(text: str) -> str:
    """Reusa o sanitizer local do seed; se indisponível, aplica regexes mínimas."""

    if not text:
        return text
    try:
        from src.security.cloud_sanitizer import sanitize_for_cloud

        return sanitize_for_cloud(text).text
    except Exception:
        cleaned = text
        for pattern, replacement in _FALLBACK_PATTERNS:
            cleaned = pattern.sub(replacement, cleaned)
        return cleaned
