"""Ranking semanal por lane com quarentena e relatório."""

from __future__ import annotations

from typing import Any

from router_updater import db
from router_updater.io_util import atomic_write_json, atomic_write_text, backup_if_exists, read_json
from router_updater.matcher import load_lanes_seed, match_lanes
from router_updater.paths import (
    router_config_path,
    router_config_prev_path,
    weekly_diff_path,
)

NEUTRAL_QUALITY = 50.0
BAYES_N0 = 5.0
BAYES_PRIOR = 0.60
MEDIA_FINAL = {"media_final_image", "media_final_video"}
MEDIA_DRAFT = {"media_draft_image", "media_draft_video"}


def _weights_ok(weights: dict[str, Any]) -> bool:
    keys = ("quality", "reliability", "cost", "latency")
    total = 0.0
    for key in keys:
        total += float(weights.get(key) or 0.0)
    return abs(total - 1.0) < 1e-9


def validate_lane_weights(seed: dict[str, Any]) -> None:
    for name, cfg in seed["lanes"].items():
        weights = cfg.get("weights") or {}
        if not _weights_ok(weights):
            raise ValueError(f"pesos da lane {name} não somam 1.0")


def estimate_call_cost(model: dict[str, Any], lane_cfg: dict[str, Any]) -> float:
    if model.get("is_free"):
        return 0.0
    prompt = float(model.get("pricing_prompt_per_token") or 0.0)
    completion = float(model.get("pricing_completion_per_token") or 0.0)
    pricing = model.get("pricing") if isinstance(model.get("pricing"), dict) else {}
    outputs = set(model.get("output_modalities") or [])
    extras = 0.0
    for key in ("request", "image", "image_output", "image_token", "audio", "audio_output"):
        try:
            extras = max(extras, float(pricing.get(key) or 0.0))
        except (TypeError, ValueError):
            continue
    if outputs & {"image", "video", "transcription"}:
        if extras > 0:
            return extras
        if prompt >= 0.001:
            return prompt
        # Sem preço publicado: custo conservador acima do degrau survival.
        return 0.05
    profile = lane_cfg.get("token_profile") or {}
    prompt_tokens = float(profile.get("prompt") or 1000)
    completion_tokens = float(profile.get("completion") or 300)
    return prompt * prompt_tokens + completion * completion_tokens + extras


def _eligible(model: dict[str, Any], lane_name: str, lane_cfg: dict[str, Any], reserved_final: set[str]) -> str | None:
    if lane_cfg.get("requires_tee") and not model.get("is_tee"):
        return "exige TEE"
    if not lane_cfg.get("allow_free", True) and model.get("is_free"):
        return "free bloqueado"
    min_context = int(lane_cfg.get("min_context") or 0)
    effective = int(model.get("effective_context") or model.get("context_length") or 0)
    if min_context and effective < min_context:
        return f"contexto {effective} < {min_context}"
    required_output = lane_cfg.get("required_output")
    outputs = model.get("output_modalities") or []
    if required_output and required_output not in outputs:
        return f"sem saída {required_output}"
    if lane_cfg.get("require_tools") and not model.get("supports_tools"):
        return "sem tools"
    if lane_name in MEDIA_DRAFT and model.get("id") in reserved_final:
        return "reservado a media_final"
    if lane_name == "private_code" and not model.get("is_tee"):
        return "private_code exige TEE"
    max_cost = float(lane_cfg.get("max_cost_per_call_usd") or 0.0)
    estimate = estimate_call_cost(model, lane_cfg)
    if max_cost > 0 and estimate > max_cost and not model.get("is_free"):
        return f"custo estimado {estimate:.4f} > teto da lane"
    return None


def reliability_score(stats: dict[str, Any]) -> float:
    successes = float(stats.get("successes") or 0)
    failures = float(stats.get("failures") or 0)
    n = successes + failures
    adjusted = successes
    adjusted -= 0.35 * float(stats.get("retries") or 0)
    adjusted -= 0.50 * float(stats.get("feedback_down") or 0)
    adjusted += 0.25 * float(stats.get("feedback_up") or 0)
    adjusted = max(0.0, min(n, adjusted)) if n else 0.0
    posterior = (adjusted + BAYES_N0 * BAYES_PRIOR) / (n + BAYES_N0)
    return max(0.0, min(100.0, posterior * 100.0))


def cost_score(model: dict[str, Any], stats: dict[str, Any], lane_cfg: dict[str, Any], peer_costs: list[float]) -> float:
    if stats.get("avg_success_cost") is not None:
        cost = float(stats["avg_success_cost"])
    else:
        cost = estimate_call_cost(model, lane_cfg)
    if model.get("is_free"):
        base = 100.0
    elif not peer_costs:
        base = 70.0
    else:
        lo = min(peer_costs)
        hi = max(peer_costs)
        if hi <= lo:
            base = 80.0
        else:
            base = 100.0 * (1.0 - ((cost - lo) / (hi - lo)))
    n = float(stats.get("n") or 0)
    if model.get("is_free") and n > 0:
        penalty = 40.0 * (float(stats.get("rate_limited") or 0) / n)
        base -= penalty
    return max(0.0, min(100.0, base))


def latency_score(stats: dict[str, Any], peer_latencies: list[float]) -> float:
    samples = list(stats.get("latencies") or [])
    if len(samples) < 3 or not peer_latencies:
        return 50.0
    samples_sorted = sorted(samples)
    p50 = samples_sorted[len(samples_sorted) // 2]
    lo = min(peer_latencies)
    hi = max(peer_latencies)
    if hi <= lo:
        return 50.0
    return max(0.0, min(100.0, 100.0 * (1.0 - ((p50 - lo) / (hi - lo)))))


def quality_score(ranking_row: dict[str, Any] | None) -> tuple[float, bool]:
    if ranking_row and ranking_row.get("quality_score_0_100") is not None:
        try:
            return max(0.0, min(100.0, float(ranking_row["quality_score_0_100"]))), True
        except (TypeError, ValueError):
            return NEUTRAL_QUALITY, False
    return NEUTRAL_QUALITY, False


def _load_previous_config() -> dict[str, Any] | None:
    path = router_config_path()
    if not path.is_file():
        return None
    payload = read_json(path)
    return payload if isinstance(payload, dict) else None


def _previous_primary(previous: dict[str, Any] | None, lane: str) -> str | None:
    if not previous:
        return None
    lanes = previous.get("lanes") or {}
    row = lanes.get(lane) or {}
    primary = row.get("primary")
    return str(primary) if primary else None


def rank_lanes(
    *,
    conn,
    matched: dict[str, Any] | None = None,
    canary_passed: dict[tuple[str, str], bool] | None = None,
) -> dict[str, Any]:
    seed = load_lanes_seed()
    validate_lane_weights(seed)
    match_result = matched or match_lanes(lanes_seed=seed)
    previous = _load_previous_config()
    bootstrap = previous is None
    reserved_final: set[str] = set()
    for final_lane in MEDIA_FINAL:
        for row in match_result["matched"].get(final_lane) or []:
            reserved_final.add(row["slug"])

    lane_results: dict[str, Any] = {}
    skipped: list[dict[str, str]] = []
    for lane_name, lane_cfg in seed["lanes"].items():
        weights = lane_cfg["weights"]
        eligible_rows: list[dict[str, Any]] = []
        for row in match_result["matched"].get(lane_name) or []:
            reason = _eligible(row["model"], lane_name, lane_cfg, reserved_final)
            if reason:
                skipped.append({"lane": lane_name, "slug": row["slug"], "reason": reason})
                continue
            stats = db.window_stats(conn, lane=lane_name, model_slug=row["slug"])
            eligible_rows.append({**row, "stats": stats})

        peer_costs = []
        peer_latencies = []
        for row in eligible_rows:
            stats = row["stats"]
            if stats.get("avg_success_cost") is not None:
                peer_costs.append(float(stats["avg_success_cost"]))
            else:
                peer_costs.append(estimate_call_cost(row["model"], lane_cfg))
            samples = stats.get("latencies") or []
            if len(samples) >= 3:
                ordered = sorted(samples)
                peer_latencies.append(ordered[len(ordered) // 2])

        scored: list[dict[str, Any]] = []
        prev_primary = _previous_primary(previous, lane_name)
        for row in eligible_rows:
            q, q_known = quality_score(row.get("ranking"))
            e = reliability_score(row["stats"])
            c = cost_score(row["model"], row["stats"], lane_cfg, peer_costs)
            lat = latency_score(row["stats"], peer_latencies)
            score = (
                float(weights["quality"]) * q
                + float(weights["reliability"]) * e
                + float(weights["cost"]) * c
                + float(weights["latency"]) * lat
            )
            canary_ok = False
            if canary_passed is not None:
                canary_ok = bool(canary_passed.get((lane_name, row["slug"])))
            else:
                canary_ok = db.latest_canary_pass(conn, lane=lane_name, model_slug=row["slug"])
            scored.append(
                {
                    "slug": row["slug"],
                    "name": row["model"].get("name"),
                    "score": round(score, 4),
                    "Q": round(q, 4),
                    "E": round(e, 4),
                    "C": round(c, 4),
                    "L": round(lat, 4),
                    "quality_known": q_known,
                    "is_free": bool(row["model"].get("is_free")),
                    "is_tee": bool(row["model"].get("is_tee")),
                    "estimated_cost_usd": round(estimate_call_cost(row["model"], lane_cfg), 6),
                    "canary_passed": canary_ok,
                    "was_previous_primary": row["slug"] == prev_primary,
                }
            )
        scored.sort(key=lambda item: item["score"], reverse=True)

        primary = None
        quarantine_notes: list[str] = []
        for candidate in scored:
            allowed = True
            if not candidate["was_previous_primary"]:
                if bootstrap:
                    quarantine_notes.append(
                        f"{candidate['slug']}: bootstrap sem router_config.json prévio"
                    )
                elif candidate["canary_passed"]:
                    pass
                elif candidate["quality_known"] and prev_primary is None:
                    pass
                else:
                    allowed = False
                    quarantine_notes.append(
                        f"{candidate['slug']}: quarentena — não era primary e sem canary aprovado"
                    )
            if allowed:
                primary = candidate
                break
        if primary is None and scored:
            # Mantém o primary anterior se ainda elegível; senão o primeiro com aviso.
            for candidate in scored:
                if candidate["was_previous_primary"]:
                    primary = candidate
                    break
            if primary is None:
                primary = scored[0]
                quarantine_notes.append(
                    f"{primary['slug']}: promovido só como último recurso da lane"
                )

        fallbacks = [item["slug"] for item in scored if primary and item["slug"] != primary["slug"]]
        canary_slug = None
        for item in scored:
            if primary and item["slug"] != primary["slug"] and not item["was_previous_primary"]:
                canary_slug = item["slug"]
                break
        if canary_slug is None and fallbacks:
            canary_slug = fallbacks[0]

        lane_results[lane_name] = {
            "primary": None if primary is None else primary["slug"],
            "fallbacks": fallbacks,
            "canary": canary_slug,
            "ranked": scored,
            "quarantine_notes": quarantine_notes,
            "allow_auto_escalate": bool(lane_cfg.get("allow_auto_escalate", True)),
            "requires_tee": bool(lane_cfg.get("requires_tee")),
            "allow_free": bool(lane_cfg.get("allow_free", True)),
            "max_cost_per_call_usd": float(lane_cfg.get("max_cost_per_call_usd") or 0.0),
        }

    return {
        "bootstrap": bootstrap,
        "previous": previous,
        "lanes": lane_results,
        "unmatched": match_result["unmatched"],
        "skipped": skipped,
        "week": match_result.get("week"),
        "used_external_rankings": match_result.get("used_external_rankings"),
        "catalog_diff": None,
    }


def _diff_promotions(previous: dict[str, Any] | None, lanes: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    promoted: list[dict[str, Any]] = []
    demoted: list[dict[str, Any]] = []
    prev_lanes = (previous or {}).get("lanes") or {}
    for lane, row in lanes.items():
        before = (prev_lanes.get(lane) or {}).get("primary")
        after = row.get("primary")
        if before != after:
            ranked = {item["slug"]: item for item in row.get("ranked") or []}
            promoted.append(
                {
                    "lane": lane,
                    "from": before,
                    "to": after,
                    "score": None if after not in ranked else ranked[after]["score"],
                    "reason": None if after not in ranked else ranked[after],
                }
            )
            if before:
                demoted.append({"lane": lane, "slug": before, "replaced_by": after})
    return promoted, demoted


def render_weekly_diff(
    ranking: dict[str, Any],
    *,
    catalog_diff: dict[str, Any] | None = None,
    dry_run: bool = False,
) -> str:
    promoted, demoted = _diff_promotions(ranking.get("previous"), ranking["lanes"])
    lines = [
        "# Diff semanal do roteador OpenRouter",
        "",
        f"- dry_run: {'sim' if dry_run else 'não'}",
        f"- bootstrap: {'sim' if ranking.get('bootstrap') else 'não'}",
        f"- boletim externo: {'sim' if ranking.get('used_external_rankings') else 'não (seed + catálogo + SQLite)'}",
        f"- semana: {ranking.get('week') or 'n/d'}",
        "",
        "## Promoções",
        "",
    ]
    if not promoted:
        lines.append("Nenhuma troca de primary.")
    for item in promoted:
        reason = item.get("reason") or {}
        lines.append(
            f"- `{item['lane']}`: {item.get('from') or '∅'} → `{item.get('to')}` "
            f"(score {item.get('score')}; Q={reason.get('Q')} E={reason.get('E')} "
            f"C={reason.get('C')} L={reason.get('L')})"
        )
    lines.extend(["", "## Rebaixamentos", ""])
    if not demoted:
        lines.append("Nenhum primary anterior saiu.")
    for item in demoted:
        lines.append(f"- `{item['lane']}`: `{item['slug']}` saiu; entrou `{item['replaced_by']}`")
    lines.extend(["", "## Unmatched", ""])
    unmatched = ranking.get("unmatched") or []
    if not unmatched:
        lines.append("Nenhum nome ficou sem slug seguro.")
    for item in unmatched:
        lines.append(f"- `{item['lane']}`: {item['model_name']}")
    lines.extend(["", "## Modelos pulados na elegibilidade", ""])
    skipped = ranking.get("skipped") or []
    if not skipped:
        lines.append("Nenhum.")
    for item in skipped:
        lines.append(f"- `{item['lane']}` `{item['slug']}`: {item['reason']}")
    lines.extend(["", "## Quarentena", ""])
    any_notes = False
    for lane, row in ranking["lanes"].items():
        for note in row.get("quarantine_notes") or []:
            any_notes = True
            lines.append(f"- `{lane}`: {note}")
    if not any_notes:
        lines.append("Sem avisos de quarentena.")
    diff = catalog_diff or ranking.get("catalog_diff") or {}
    lines.extend(["", "## Catálogo OpenRouter", ""])
    added = diff.get("added") or []
    removed = diff.get("removed") or []
    lines.append(f"- novos: {len(added)}")
    for slug in added[:40]:
        lines.append(f"  - `{slug}`")
    if len(added) > 40:
        lines.append(f"  - … +{len(added) - 40}")
    lines.append(f"- removidos: {len(removed)}")
    for slug in removed[:40]:
        lines.append(f"  - `{slug}`")
    lines.append(f"- mudanças de preço: {len(diff.get('price_changes') or [])}")
    lines.append(f"- mudanças de contexto: {len(diff.get('context_changes') or [])}")
    lines.extend(["", "## Campeões", ""])
    for lane, row in ranking["lanes"].items():
        lines.append(
            f"- `{lane}`: primary `{row.get('primary')}`; "
            f"fallbacks {', '.join(f'`{s}`' for s in (row.get('fallbacks') or [])[:4]) or '—'}"
        )
    lines.append("")
    return "\n".join(lines)


def build_router_config(ranking: dict[str, Any]) -> dict[str, Any]:
    lanes = {}
    for name, row in ranking["lanes"].items():
        lanes[name] = {
            "primary": row.get("primary"),
            "fallbacks": row.get("fallbacks") or [],
            "canary": row.get("canary"),
            "ranked": row.get("ranked") or [],
            "allow_auto_escalate": row.get("allow_auto_escalate", True),
            "requires_tee": row.get("requires_tee", False),
            "allow_free": row.get("allow_free", True),
            "max_cost_per_call_usd": row.get("max_cost_per_call_usd", 0.0),
        }
    return {
        "version": 1,
        "week": ranking.get("week"),
        "bootstrap": ranking.get("bootstrap"),
        "lanes": lanes,
    }


def write_weekly_diff(text: str) -> None:
    atomic_write_text(weekly_diff_path(), text)


def apply_ranking(ranking: dict[str, Any], *, dry_run: bool) -> dict[str, Any]:
    config = build_router_config(ranking)
    report = render_weekly_diff(ranking, catalog_diff=ranking.get("catalog_diff"), dry_run=dry_run)
    write_weekly_diff(report)
    promoted, demoted = _diff_promotions(ranking.get("previous"), ranking["lanes"])
    if not dry_run:
        backup_if_exists(router_config_path(), router_config_prev_path())
        atomic_write_json(router_config_path(), config)
    return {
        "config": config,
        "promoted": promoted,
        "demoted": demoted,
        "unmatched": ranking.get("unmatched") or [],
        "report": report,
        "applied": not dry_run,
    }


def rollback_router_config() -> None:
    prev = router_config_prev_path()
    if not prev.is_file():
        raise FileNotFoundError("data/router_config.prev.json ausente")
    payload = read_json(prev)
    atomic_write_json(router_config_path(), payload)
