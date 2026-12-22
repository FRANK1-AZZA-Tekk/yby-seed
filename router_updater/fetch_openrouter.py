"""Baixa e normaliza o catálogo público do OpenRouter."""

from __future__ import annotations

from typing import Any

import requests

from router_updater.io_util import atomic_write_json, backup_if_exists, read_json
from router_updater.paths import catalog_path, catalog_prev_path

MODELS_URL = "https://openrouter.ai/api/v1/models"
# Sem filtro, o endpoint devolve só modelos com saída de texto. As lanes de
# mídia e STT exigem o catálogo completo.
MODELS_QUERY = {"output_modalities": "all"}
REQUEST_TIMEOUT_SECONDS = 30.0


def _as_float(value: Any) -> float:
    if value is None or value is False:
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _as_int(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _explicit_tee(model_id: str, name: str, raw: dict[str, Any]) -> bool:
    blob_id = model_id.casefold()
    blob_name = name.casefold()
    if blob_id.endswith(":tee") or ":tee/" in blob_id:
        return True
    if "(tee)" in blob_name:
        return True
    for key in ("tee", "is_tee", "confidential", "privacy"):
        value = raw.get(key)
        if value is True:
            return True
        if isinstance(value, str) and value.strip().casefold() in {"tee", "confidential", "enclave"}:
            return True
    architecture = raw.get("architecture")
    if isinstance(architecture, dict):
        privacy = architecture.get("privacy") or architecture.get("tee")
        if privacy is True:
            return True
        if isinstance(privacy, str) and "tee" in privacy.casefold():
            return True
    return False


def _paid_price_present(pricing: dict[str, Any]) -> bool:
    for key, value in pricing.items():
        if key == "overrides":
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, dict) and _paid_price_present(item):
                        return True
            continue
        if isinstance(value, (dict, list)):
            continue
        if _as_float(value) > 0.0:
            return True
    return False


def _is_free(
    model_id: str,
    name: str,
    prompt: float,
    completion: float,
    pricing: dict[str, Any],
    output_modalities: list[Any],
) -> bool:
    ident = model_id.casefold()
    label = name.casefold()
    if ident.endswith(":free") or "(free)" in label:
        return True
    if _paid_price_present(pricing):
        return False
    # Preço de mídia frequentemente vem zerado em prompt/completion e o valor
    # real fica em outro campo ou nem aparece na listagem. Isso não é evidência de free.
    outputs = [str(item) for item in output_modalities]
    text_only = (not outputs) or outputs == ["text"]
    return text_only and prompt <= 0.0 and completion <= 0.0


def normalize_model(raw: dict[str, Any]) -> dict[str, Any] | None:
    model_id = str(raw.get("id") or "").strip()
    if not model_id:
        return None
    name = str(raw.get("name") or model_id).strip()
    pricing = raw.get("pricing") if isinstance(raw.get("pricing"), dict) else {}
    prompt = _as_float(pricing.get("prompt"))
    completion = _as_float(pricing.get("completion"))
    architecture = raw.get("architecture") if isinstance(raw.get("architecture"), dict) else {}
    top = raw.get("top_provider") if isinstance(raw.get("top_provider"), dict) else {}
    context_length = _as_int(raw.get("context_length"))
    top_context = _as_int(top.get("context_length"))
    if context_length and top_context:
        effective_context = min(context_length, top_context)
    else:
        effective_context = context_length or top_context
    supported = raw.get("supported_parameters") or []
    if not isinstance(supported, list):
        supported = []
    input_modalities = architecture.get("input_modalities") or []
    output_modalities = architecture.get("output_modalities") or []
    if not isinstance(input_modalities, list):
        input_modalities = []
    if not isinstance(output_modalities, list):
        output_modalities = []
    endpoints = raw.get("endpoints") or []
    if not isinstance(endpoints, list):
        endpoints = []
    return {
        "id": model_id,
        "name": name,
        "context_length": context_length,
        "top_provider_context": top_context,
        "effective_context": effective_context,
        "pricing_prompt_per_token": prompt,
        "pricing_completion_per_token": completion,
        "pricing_prompt_per_1m": prompt * 1_000_000.0,
        "pricing_completion_per_1m": completion * 1_000_000.0,
        "pricing": {str(k): v for k, v in pricing.items() if k != "overrides"},
        "is_free": _is_free(model_id, name, prompt, completion, pricing, output_modalities),
        "is_tee": _explicit_tee(model_id, name, raw),
        "input_modalities": [str(item) for item in input_modalities],
        "output_modalities": [str(item) for item in output_modalities],
        "supports_tools": "tools" in supported,
        "supported_parameters": [str(item) for item in supported],
        "endpoints": [str(item) for item in endpoints],
        "canonical_slug": str(raw.get("canonical_slug") or model_id),
    }


def normalize_catalog(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise ValueError("catálogo OpenRouter sem lista data")
    models: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        item = normalize_model(raw)
        if item is None or item["id"] in seen:
            continue
        seen.add(item["id"])
        models.append(item)
    models.sort(key=lambda row: row["id"])
    return models


def catalog_diff(
    previous: list[dict[str, Any]] | None,
    current: list[dict[str, Any]],
) -> dict[str, Any]:
    prev_map = {row["id"]: row for row in previous or []}
    curr_map = {row["id"]: row for row in current}
    added = sorted(set(curr_map) - set(prev_map))
    removed = sorted(set(prev_map) - set(curr_map))
    price_changes: list[dict[str, Any]] = []
    context_changes: list[dict[str, Any]] = []
    for model_id in sorted(set(prev_map) & set(curr_map)):
        before = prev_map[model_id]
        after = curr_map[model_id]
        if (
            before.get("pricing_prompt_per_1m") != after.get("pricing_prompt_per_1m")
            or before.get("pricing_completion_per_1m") != after.get("pricing_completion_per_1m")
        ):
            price_changes.append(
                {
                    "id": model_id,
                    "prompt_before": before.get("pricing_prompt_per_1m"),
                    "prompt_after": after.get("pricing_prompt_per_1m"),
                    "completion_before": before.get("pricing_completion_per_1m"),
                    "completion_after": after.get("pricing_completion_per_1m"),
                }
            )
        if before.get("effective_context") != after.get("effective_context"):
            context_changes.append(
                {
                    "id": model_id,
                    "before": before.get("effective_context"),
                    "after": after.get("effective_context"),
                }
            )
    return {
        "added": added,
        "removed": removed,
        "price_changes": price_changes,
        "context_changes": context_changes,
    }


def load_snapshot(path=None) -> dict[str, Any] | None:
    target = path or catalog_path()
    if not target.is_file():
        return None
    payload = read_json(target)
    if not isinstance(payload, dict):
        return None
    return payload


def fetch_models(*, session: requests.Session | None = None) -> dict[str, Any]:
    client = session or requests.Session()
    response = client.get(
        MODELS_URL,
        params=MODELS_QUERY,
        timeout=REQUEST_TIMEOUT_SECONDS,
        headers={"Accept": "application/json", "User-Agent": "yby-seed-router-updater"},
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("resposta OpenRouter inválida")
    return payload


def save_catalog(models: list[dict[str, Any]], *, source: str = MODELS_URL) -> dict[str, Any]:
    previous_payload = load_snapshot()
    previous_models = []
    if previous_payload and isinstance(previous_payload.get("models"), list):
        previous_models = previous_payload["models"]
    backup_if_exists(catalog_path(), catalog_prev_path())
    diff = catalog_diff(previous_models or None, models)
    snapshot = {
        "source": source,
        "query": MODELS_QUERY,
        "count": len(models),
        "models": models,
        "diff": diff,
    }
    atomic_write_json(catalog_path(), snapshot)
    return snapshot


def fetch_and_save(*, session: requests.Session | None = None) -> dict[str, Any]:
    payload = fetch_models(session=session)
    models = normalize_catalog(payload)
    return save_catalog(models, source=f"{MODELS_URL}?output_modalities=all")
