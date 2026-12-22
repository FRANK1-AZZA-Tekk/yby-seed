"""Canary semanal opcional. Sem chave ou sem --run-canary, não chama a API."""

from __future__ import annotations

import json
import os
import time
from typing import Any

import requests

from router_updater import db
from router_updater.io_util import read_json
from router_updater.paths import canary_prompts_path
from router_updater.router import scrub_hook

OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
TEXT_LANES = (
    "tool_routing",
    "fast_worker",
    "repo_memory",
    "data_analysis",
    "coding_exec",
    "hard_reasoning",
    "private_code",
)


def load_prompts() -> dict[str, list[dict[str, Any]]]:
    payload = read_json(canary_prompts_path())
    if not isinstance(payload, dict):
        raise ValueError("tests/canary_prompts.json inválido")
    return payload


def _canary_budget() -> float:
    raw = os.environ.get("YBY_CANARY_MAX_COST_USD", "0.10").strip() or "0.10"
    try:
        return max(0.0, float(raw))
    except ValueError:
        return 0.10


def _estimate_cost(model: dict[str, Any], prompt_tokens: int, completion_tokens: int) -> float:
    if model.get("is_free"):
        return 0.0
    prompt = float(model.get("pricing_prompt_per_token") or 0.0)
    completion = float(model.get("pricing_completion_per_token") or 0.0)
    return prompt * prompt_tokens + completion * completion_tokens


def _check_prompt(kind: str, text: str, expect: dict[str, Any]) -> bool:
    body = text.strip()
    if kind == "json":
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            start = body.find("{")
            end = body.rfind("}")
            if start < 0 or end <= start:
                return False
            try:
                parsed = json.loads(body[start : end + 1])
            except json.JSONDecodeError:
                return False
        if not isinstance(parsed, dict):
            return False
        for key, value in (expect.get("equals") or {}).items():
            if parsed.get(key) != value:
                return False
        return True
    if kind == "constraint":
        needle = str(expect.get("contains") or "")
        forbidden = str(expect.get("not_contains") or "")
        if needle and needle.casefold() not in body.casefold():
            return False
        if forbidden and forbidden.casefold() in body.casefold():
            return False
        max_chars = expect.get("max_chars")
        if isinstance(max_chars, int) and len(body) > max_chars:
            return False
        return True
    if kind == "bugfix":
        needle = str(expect.get("contains") or "")
        return bool(needle) and needle in body
    return False


def run_canaries(
    *,
    ranking: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
    conn,
    run_id: int | None = None,
    session: requests.Session | None = None,
) -> dict[tuple[str, str], bool]:
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    results: dict[tuple[str, str], bool] = {}
    if not api_key:
        return results
    budget = db.get_budget(conn)
    if float(budget["ratio"]) >= 0.70:
        return results

    prompts = load_prompts()
    spent = 0.0
    cap = _canary_budget()
    client = session or requests.Session()

    for lane in TEXT_LANES:
        lane_row = (ranking.get("lanes") or {}).get(lane) or {}
        candidates = []
        if lane_row.get("canary"):
            candidates.append(lane_row["canary"])
        if lane_row.get("primary") and lane_row["primary"] not in candidates:
            candidates.append(lane_row["primary"])
        lane_prompts = prompts.get(lane) or []
        for slug in candidates:
            model = catalog.get(slug) or {"id": slug, "is_free": slug.endswith(":free")}
            passed_all = True
            total_score = 0.0
            total_cost = 0.0
            details: list[str] = []
            started = time.perf_counter()
            for item in lane_prompts:
                if spent >= cap:
                    passed_all = False
                    details.append("teto YBY_CANARY_MAX_COST_USD atingido")
                    break
                prompt = scrub_hook(str(item.get("prompt") or ""))
                try:
                    response = client.post(
                        OPENROUTER_CHAT_URL,
                        headers={
                            "Authorization": f"Bearer {api_key}",
                            "Content-Type": "application/json",
                        },
                        json={
                            "model": slug,
                            "messages": [{"role": "user", "content": prompt}],
                            "max_tokens": 120,
                            "temperature": 0,
                        },
                        timeout=30,
                    )
                    http_status = response.status_code
                    payload = response.json() if response.content else {}
                    text = ""
                    usage = payload.get("usage") if isinstance(payload, dict) else {}
                    if isinstance(payload, dict):
                        choices = payload.get("choices") or []
                        if choices:
                            text = str(((choices[0] or {}).get("message") or {}).get("content") or "")
                    prompt_tokens = int((usage or {}).get("prompt_tokens") or 32)
                    completion_tokens = int((usage or {}).get("completion_tokens") or 32)
                    cost = _estimate_cost(model, prompt_tokens, completion_tokens)
                    ok = http_status == 200 and _check_prompt(
                        str(item.get("kind") or ""),
                        text,
                        item.get("expect") or {},
                    )
                except requests.RequestException as exc:
                    http_status = None
                    cost = 0.0
                    ok = False
                    details.append(type(exc).__name__)
                spent += cost
                total_cost += cost
                total_score += 1.0 if ok else 0.0
                if not ok:
                    passed_all = False
                    details.append(f"{item.get('id')}: falhou status={http_status}")
                db.add_spend(conn, cost)
            latency_ms = (time.perf_counter() - started) * 1000.0
            score = 0.0 if not lane_prompts else 100.0 * (total_score / max(1, len(lane_prompts)))
            db.insert_canary_result(
                conn,
                run_id=run_id,
                lane=lane,
                model_slug=slug,
                passed=passed_all and bool(lane_prompts),
                score=score,
                cost_usd=total_cost,
                latency_ms=latency_ms,
                details="; ".join(details) or "ok",
            )
            results[(lane, slug)] = passed_all and bool(lane_prompts)
    return results
