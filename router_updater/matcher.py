"""Casa nomes de exibição com slugs reais do catálogo OpenRouter."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from router_updater.io_util import read_json
from router_updater.paths import catalog_path, lanes_seed_path, rankings_path

FUZZY_THRESHOLD = 0.88
_PROVIDER_PREFIX = re.compile(r"^[^:]+:\s*")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def normalize_name(value: str) -> str:
    text = value.strip().casefold()
    text = _PROVIDER_PREFIX.sub("", text)
    text = text.replace("(free)", " free ").replace("(tee)", " tee ")
    text = text.replace(":free", " free ").replace(":tee", " tee ")
    text = _NON_ALNUM.sub(" ", text)
    return " ".join(text.split())


def _wants_tee(name: str) -> bool:
    folded = name.casefold()
    return "(tee)" in folded or folded.endswith(" tee") or ":tee" in folded


def _wants_free(name: str) -> bool:
    folded = name.casefold()
    return "(free)" in folded or folded.endswith(" free") or folded.endswith(":free")


def _wants_batch(name: str) -> bool:
    return "batch" in name.casefold()


def load_lanes_seed(path=None) -> dict[str, Any]:
    payload = read_json(path or lanes_seed_path())
    if not isinstance(payload, dict) or not isinstance(payload.get("lanes"), dict):
        raise ValueError("config/lanes.seed.json inválido")
    return payload


def load_catalog_models(path=None) -> list[dict[str, Any]]:
    target = path or catalog_path()
    if not target.is_file():
        return []
    payload = read_json(target)
    if isinstance(payload, dict) and isinstance(payload.get("models"), list):
        return [row for row in payload["models"] if isinstance(row, dict) and row.get("id")]
    if isinstance(payload, dict) and isinstance(payload.get("data"), list):
        from router_updater.fetch_openrouter import normalize_catalog

        return normalize_catalog(payload)
    return []


def load_external_rankings(path=None) -> dict[str, Any] | None:
    target = path or rankings_path()
    if not target.is_file():
        return None
    payload = read_json(target)
    if not isinstance(payload, dict):
        return None
    return payload


def _eligible_for_query(model: dict[str, Any], query: str) -> bool:
    model_id = str(model.get("id") or "")
    name = str(model.get("name") or "")
    if not _wants_batch(query) and (model_id.endswith(":batch") or "(batch)" in name.casefold()):
        return False
    if _wants_tee(query) and not model.get("is_tee"):
        return False
    if not _wants_tee(query) and model.get("is_tee"):
        return False
    if _wants_free(query) and not model.get("is_free"):
        return False
    if not _wants_free(query) and model.get("is_free") and "(free)" not in name.casefold():
        # Um pedido sem "free" ainda pode casar um modelo pago de mesmo nome.
        # Modelos só-free continuam elegíveis se o nome normalizado bater.
        pass
    return True


def match_name(query: str, models: list[dict[str, Any]]) -> dict[str, Any] | None:
    needle = query.strip()
    if not needle:
        return None
    pool = [model for model in models if _eligible_for_query(model, needle)]
    for model in pool:
        if needle == model.get("id") or needle == model.get("name"):
            return {"slug": model["id"], "model": model, "method": "exact", "score": 1.0}

    normalized = normalize_name(needle)
    exact_norm: list[dict[str, Any]] = []
    for model in pool:
        if normalized in {normalize_name(str(model.get("id") or "")), normalize_name(str(model.get("name") or ""))}:
            exact_norm.append(model)
    if len(exact_norm) == 1:
        model = exact_norm[0]
        return {"slug": model["id"], "model": model, "method": "normalized", "score": 1.0}
    if len(exact_norm) > 1:
        preferred = [m for m in exact_norm if not str(m["id"]).endswith(":batch")]
        if len(preferred) == 1:
            model = preferred[0]
            return {"slug": model["id"], "model": model, "method": "normalized", "score": 1.0}
        return None

    scored: list[tuple[float, dict[str, Any]]] = []
    for model in pool:
        name_score = SequenceMatcher(None, normalized, normalize_name(str(model.get("name") or ""))).ratio()
        id_score = SequenceMatcher(None, normalized, normalize_name(str(model.get("id") or ""))).ratio()
        scored.append((max(name_score, id_score), model))
    scored.sort(key=lambda item: item[0], reverse=True)
    if not scored:
        return None
    best_score, best_model = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0.0
    if best_score >= FUZZY_THRESHOLD and best_score - second >= 0.02:
        return {
            "slug": best_model["id"],
            "model": best_model,
            "method": "fuzzy",
            "score": best_score,
        }
    return None


def match_lanes(
    *,
    lanes_seed: dict[str, Any] | None = None,
    models: list[dict[str, Any]] | None = None,
    rankings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    seed = lanes_seed or load_lanes_seed()
    catalog = models if models is not None else load_catalog_models()
    bulletin = rankings if rankings is not None else load_external_rankings()
    unmatched: list[dict[str, str]] = []
    matched_by_lane: dict[str, list[dict[str, Any]]] = {}

    ranking_lanes = {}
    if bulletin and isinstance(bulletin.get("lanes"), dict):
        ranking_lanes = bulletin["lanes"]

    for lane_name, lane_cfg in seed["lanes"].items():
        seen: set[str] = set()
        rows: list[dict[str, Any]] = []
        names: list[tuple[str, dict[str, Any] | None]] = []
        for candidate in lane_cfg.get("seed_candidates") or []:
            names.append((str(candidate), None))
        extra = ranking_lanes.get(lane_name) or []
        if isinstance(extra, list):
            for item in extra:
                if isinstance(item, dict) and item.get("model_name"):
                    names.append((str(item["model_name"]), item))
        for display, ranking_row in names:
            hit = match_name(display, catalog)
            if hit is None:
                unmatched.append({"lane": lane_name, "model_name": display})
                continue
            slug = hit["slug"]
            if slug in seen:
                if ranking_row is not None:
                    for row in rows:
                        if row["slug"] == slug:
                            row["ranking"] = ranking_row
                continue
            seen.add(slug)
            rows.append(
                {
                    "slug": slug,
                    "display_name": display,
                    "method": hit["method"],
                    "match_score": hit["score"],
                    "model": hit["model"],
                    "ranking": ranking_row,
                }
            )
        matched_by_lane[lane_name] = rows

    return {
        "week": None if not bulletin else bulletin.get("week"),
        "matched": matched_by_lane,
        "unmatched": unmatched,
        "used_external_rankings": bulletin is not None,
    }
