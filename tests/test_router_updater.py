"""Testes offline do atualizador e do roteador por lane."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from router_updater import db
from router_updater.fetch_openrouter import catalog_diff, normalize_catalog
from router_updater.io_util import atomic_write_json
from router_updater.matcher import load_lanes_seed, match_lanes, match_name
from router_updater.ranker import apply_ranking, rank_lanes, reliability_score, rollback_router_config
from router_updater.router import record_outcome, reset_runtime_cache, select_route

ROOT = Path(__file__).resolve().parents[1]


def _model(
    model_id: str,
    name: str,
    *,
    context: int = 128000,
    prompt: float = 0.000001,
    completion: float = 0.000002,
    free: bool = False,
    tee: bool = False,
    outputs: list[str] | None = None,
    tools: bool = True,
) -> dict:
    return {
        "id": model_id,
        "name": name,
        "context_length": context,
        "top_provider": {"context_length": context},
        "pricing": {
            "prompt": "0" if free else str(prompt),
            "completion": "0" if free else str(completion),
        },
        "architecture": {
            "input_modalities": ["text"],
            "output_modalities": outputs or ["text"],
        },
        "supported_parameters": ["tools"] if tools else ["max_tokens"],
        "endpoints": ["/api/v1/chat/completions"],
    }


CATALOG_RAW = {
    "data": [
        _model("scaledown/toolcall-fast:free", "ScaleDown: Toolcall Fast (free)", free=True, context=100000),
        _model("scaledown/toolcall:free", "ScaleDown: Toolcall (free)", free=True, context=100000),
        _model("meta/muse-ember-1.1", "Meta: Muse Ember 1.1", prompt=7e-8, completion=3.5e-7, context=1048576),
        _model("mistralai/mistral-5-nano", "Mistral: Mistral 5 Nano", prompt=4.2e-8, completion=1.2e-7, context=1048576),
        _model("tencent/hy4-flash", "Tencent: Hy4 flash", prompt=7e-8, completion=2.81e-7, context=1048576),
        _model("recursive/flint-v1.1:free", "Recursive: Flint 1.1 (free)", free=True, context=262144),
        _model("mistralai/mistral-5-flash", "Mistral: Mistral 5 Flash", prompt=8e-8, completion=2e-7, context=1048576),
        _model("subquadratic/subq-savant-1.5", "Subquadratic: SubQ Savant 1.5", context=4194304),
        _model("google/gemini-helium", "Google: Gemini Helium", prompt=1.5e-6, completion=7.5e-6, context=1048576),
        _model("google/gemini-helium:batch", "Google: Gemini Helium (batch)", prompt=7e-7, completion=3e-6, context=1048576),
        _model("google/gemini-4-neon", "Google: Gemini 4 Neon", prompt=3e-6, completion=1.5e-5, context=1048576),
        _model("xiaomi/mimo-v2.6-flash-mopd", "Xiaomi: MiMo-V2.6-Flash-MOPD", prompt=5e-7, completion=1e-6, context=1048576),
        _model("openai/gpt-6.2-sol", "OpenAI: GPT-6.2 Sol", prompt=2e-6, completion=1e-5, context=1050000),
        _model("anthropic/claude-sonnet-5.6", "Anthropic: Claude Sonnet 5.6", prompt=2e-6, completion=1e-5, context=1000000),
        _model("anthropic/claude-opus-5.6", "Anthropic: Claude Opus 5.6", prompt=4e-6, completion=2e-5, context=1000000),
        _model("openai/gpt-6.3-astra", "OpenAI: GPT-6.3 Astra", prompt=8e-6, completion=4e-5, context=1050000),
        _model("deepseek/deepseek-v4.1-flash-1214:tee", "DeepSeek: DeepSeek V4.1 Flash 1214 (TEE)", tee=True, prompt=5.5e-7, completion=1.4e-6, context=1048576),
        _model("deepseek/deepseek-v4.1-flash-1214", "DeepSeek: DeepSeek V4.1 Flash 1214", prompt=3.4e-8, completion=4.6e-7, context=1048576),
        _model("amazon/ergo-1.0:tee", "Amazon Ergo (TEE)", tee=True, prompt=8.5e-7, completion=2.65e-6, context=1048576),
        _model("amazon/ergo-1.0", "Amazon Ergo", prompt=1e-6, completion=3e-6, context=1048576),
        _model("qwen/qwen4-35b-a3b:tee", "Qwen: Qwen4 35B A3B (TEE)", tee=True, prompt=2.9e-8, completion=1.75e-7, context=262144),
        _model("elevenlabs/scribe-v3", "ElevenLabs: Scribe v3", outputs=["transcription"], tools=False, context=0),
        _model("recraft/recraft-v4.1-flash-v2", "Recraft: Recraft V4.1 Flash V2", outputs=["image"], tools=False, prompt=0.02, completion=0.0, context=0),
        _model("meta/muse-image-2", "Meta: Muse Image 2", outputs=["image"], tools=False, prompt=0.03, completion=0.0, context=0),
        _model("google/gemini-nano-banana-3", "Google: Nano Banana 3", outputs=["image", "text"], prompt=1.5e-6, completion=7.5e-6, context=131072),
        _model("tbc/mischief-2", "TBC: mischief 2", outputs=["video"], tools=False, prompt=0.04, completion=0.0, context=0),
        _model("bytedance/seedance-2.5-flash", "ByteDance: Seedance 2.5 Flash", outputs=["video"], tools=False, prompt=0.05, completion=0.0, context=0),
        _model("bytedance/seedance-2.6", "ByteDance: Seedance 2.6", outputs=["video"], tools=False, prompt=0.08, completion=0.0, context=0),
        _model("meta/muse-video-2", "Meta: Muse Video 2", outputs=["video"], tools=False, prompt=0.07, completion=0.0, context=0),
        _model("paid/plain", "Paid Plain", prompt=1e-6, completion=2e-6),
        _model("free/generic:free", "Generic Free (free)", free=True),
    ]
}


@pytest.fixture()
def router_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("YBY_ROUTER_ROOT", str(tmp_path))
    monkeypatch.setenv("YBY_LANES_SEED", str(ROOT / "config" / "lanes.seed.json"))
    monkeypatch.setenv("YBY_MONTHLY_BUDGET_USD", "10.00")
    monkeypatch.setenv("YBY_ENABLE_CANARY_TRAFFIC", "false")
    monkeypatch.setenv("YBY_OLLAMA_FALLBACK_MODEL", "qwen2.5-coder:3b")
    (tmp_path / "data").mkdir()
    (tmp_path / "config").mkdir()
    (tmp_path / "tests").mkdir()
    models = normalize_catalog(CATALOG_RAW)
    atomic_write_json(tmp_path / "data" / "openrouter_models.json", {"models": models, "count": len(models)})
    reset_runtime_cache()
    return tmp_path


def _write_config(root: Path, lanes: dict) -> None:
    atomic_write_json(root / "data" / "router_config.json", {"version": 1, "lanes": lanes})
    reset_runtime_cache()


def test_lane_weights_sum_to_one() -> None:
    seed = load_lanes_seed(ROOT / "config" / "lanes.seed.json")
    assert len(seed["lanes"]) == 12
    for name, cfg in seed["lanes"].items():
        weights = cfg["weights"]
        total = weights["quality"] + weights["reliability"] + weights["cost"] + weights["latency"]
        assert abs(total - 1.0) < 1e-9, name


def test_matcher_uses_real_slugs_and_unmatched(router_env: Path) -> None:
    models = normalize_catalog(CATALOG_RAW)
    hit = match_name("Muse Ember 1.1", models)
    assert hit is not None
    assert hit["slug"] == "meta/muse-ember-1.1"
    tee = match_name("Amazon Ergo (TEE)", models)
    assert tee is not None
    assert tee["slug"] == "amazon/ergo-1.0:tee"
    helium = match_name("Gemini Helium", models)
    assert helium is not None
    assert helium["slug"] == "google/gemini-helium"
    missing = match_name("Scribe v3 Live", models)
    assert missing is None
    invented = match_name("Modelo Inventado XYZ 9", models)
    assert invented is None
    result = match_lanes(models=models, rankings=None)
    unmatched_names = {item["model_name"] for item in result["unmatched"]}
    assert "Realtime STT-1.5 (free)" in unmatched_names
    assert "Realtime STT-1.5" in unmatched_names
    assert "Scribe v3 Live" in unmatched_names
    for rows in result["matched"].values():
        for row in rows:
            assert row["slug"] in {m["id"] for m in models}


def test_privacy_blocks_free_and_non_tee(router_env: Path) -> None:
    _write_config(
        router_env,
        {
            "coding_exec": {
                "primary": "free/generic:free",
                "fallbacks": ["paid/plain", "amazon/ergo-1.0:tee"],
                "canary": None,
                "ranked": [
                    {"slug": "free/generic:free", "is_free": True, "is_tee": False, "estimated_cost_usd": 0},
                    {"slug": "paid/plain", "is_free": False, "is_tee": False, "estimated_cost_usd": 0.01},
                    {"slug": "amazon/ergo-1.0:tee", "is_free": False, "is_tee": True, "estimated_cost_usd": 0.01},
                ],
            },
            "private_code": {
                "primary": "deepseek/deepseek-v4.1-flash-1214",
                "fallbacks": ["deepseek/deepseek-v4.1-flash-1214:tee"],
                "canary": None,
                "ranked": [
                    {"slug": "deepseek/deepseek-v4.1-flash-1214", "is_free": False, "is_tee": False, "estimated_cost_usd": 0.01},
                    {"slug": "deepseek/deepseek-v4.1-flash-1214:tee", "is_free": False, "is_tee": True, "estimated_cost_usd": 0.01},
                ],
            },
        },
    )
    sensitive = select_route("coding_exec", sensitive=True)
    assert sensitive["primary"] == "amazon/ergo-1.0:tee"
    assert "free/generic:free" not in [sensitive["primary"], *sensitive["fallbacks"]]
    assert "paid/plain" not in [sensitive["primary"], *sensitive["fallbacks"]]
    private = select_route("private_code")
    assert private["primary"] == "deepseek/deepseek-v4.1-flash-1214:tee"
    assert "deepseek/deepseek-v4.1-flash-1214" not in [private["primary"], *private["fallbacks"]]


def test_media_draft_never_uses_final_fallback(router_env: Path) -> None:
    conn = db.connect()
    try:
        ranking = rank_lanes(conn=conn)
    finally:
        conn.close()
    draft_image = ranking["lanes"]["media_draft_image"]
    final_image = set()
    if ranking["lanes"]["media_final_image"]["primary"]:
        final_image.add(ranking["lanes"]["media_final_image"]["primary"])
    final_image.update(ranking["lanes"]["media_final_image"]["fallbacks"])
    draft_slugs = set(draft_image["fallbacks"])
    if draft_image["primary"]:
        draft_slugs.add(draft_image["primary"])
    # Seed final candidates must not be selected as draft fallbacks when they are reserved.
    reserved = {"google/gemini-nano-banana-3", "meta/muse-image-2"}
    assert reserved.isdisjoint(draft_slugs)
    draft_video = ranking["lanes"]["media_draft_video"]
    video_slugs = set(draft_video["fallbacks"])
    if draft_video["primary"]:
        video_slugs.add(draft_video["primary"])
    assert "bytedance/seedance-2.6" not in video_slugs
    assert "meta/muse-video-2" not in video_slugs


def test_budget_steps(router_env: Path) -> None:
    _write_config(
        router_env,
        {
            "hard_reasoning": {
                "primary": "anthropic/claude-opus-5.6",
                "fallbacks": ["openai/gpt-6.3-astra"],
                "canary": None,
                "ranked": [
                    {"slug": "anthropic/claude-opus-5.6", "is_free": False, "is_tee": False, "estimated_cost_usd": 0.03},
                    {"slug": "openai/gpt-6.3-astra", "is_free": False, "is_tee": False, "estimated_cost_usd": 0.04},
                ],
            },
            "coding_exec": {
                "primary": "google/gemini-helium",
                "fallbacks": ["recursive/flint-v1.1:free"],
                "canary": None,
                "ranked": [
                    {"slug": "google/gemini-helium", "is_free": False, "is_tee": False, "estimated_cost_usd": 0.02},
                    {"slug": "recursive/flint-v1.1:free", "is_free": True, "is_tee": False, "estimated_cost_usd": 0.0},
                ],
            },
            "fast_worker": {
                "primary": "scaledown/toolcall-fast:free",
                "fallbacks": ["meta/muse-ember-1.1"],
                "canary": None,
                "ranked": [
                    {"slug": "scaledown/toolcall-fast:free", "is_free": True, "is_tee": False, "estimated_cost_usd": 0.0},
                    {"slug": "meta/muse-ember-1.1", "is_free": False, "is_tee": False, "estimated_cost_usd": 0.001},
                ],
            },
        },
    )
    conn = db.connect()
    try:
        db.set_spend(conn, 6.90, hard_cap_usd=10.0)
    finally:
        conn.close()
    reset_runtime_cache()
    plan_69 = select_route("hard_reasoning")
    assert plan_69["mode"] == "eco_balanced"
    assert plan_69["primary"] == "anthropic/claude-opus-5.6"

    conn = db.connect()
    try:
        db.set_spend(conn, 7.00, hard_cap_usd=10.0)
    finally:
        conn.close()
    reset_runtime_cache()
    plan_70 = select_route("hard_reasoning")
    assert plan_70["mode"] == "eco_strict"
    assert plan_70["lane"] == "coding_exec"
    forced = select_route("hard_reasoning", force_frontier=True)
    assert forced["primary"] == "anthropic/claude-opus-5.6"

    conn = db.connect()
    try:
        db.set_spend(conn, 9.00, hard_cap_usd=10.0)
    finally:
        conn.close()
    reset_runtime_cache()
    plan_90 = select_route("coding_exec")
    assert plan_90["mode"] == "survival"
    assert plan_90["primary"] == "recursive/flint-v1.1:free"

    conn = db.connect()
    try:
        db.set_spend(conn, 10.00, hard_cap_usd=10.0)
    finally:
        conn.close()
    reset_runtime_cache()
    plan_100 = select_route("coding_exec")
    assert plan_100["mode"] == "locked_free_only"
    assert plan_100["primary"] == "recursive/flint-v1.1:free"
    blocked = select_route("hard_reasoning", force_frontier=True)
    assert blocked["use_ollama_fallback"] is True
    sensitive_locked = select_route("fast_worker", sensitive=True)
    assert sensitive_locked["use_ollama_fallback"] is True


def test_circuit_breaker_cooldown(router_env: Path) -> None:
    slug = "meta/muse-ember-1.1"
    record_outcome(lane="fast_worker", model_slug=slug, success=False, error_type="timeout", http_status=None)
    conn = db.connect()
    try:
        state = db.get_circuit(conn, slug)
        assert state["consecutive_failures"] == 1
        assert not db.circuit_open(state)
        record_outcome(lane="fast_worker", model_slug=slug, success=False, http_status=429, error_type="http_429")
        state = db.get_circuit(conn, slug)
        assert db.circuit_open(state)
        remaining = float(state["cooldown_until"]) - time.time()
        assert 250 < remaining <= 300
        # reincidencia após retorno
        conn.execute(
            "UPDATE circuit_state SET cooldown_until = ? WHERE model_slug = ?",
            (time.time() - 1, slug),
        )
        conn.commit()
    finally:
        conn.close()
    record_outcome(lane="fast_worker", model_slug=slug, success=False, http_status=503, error_type="http_5xx")
    record_outcome(lane="fast_worker", model_slug=slug, success=False, http_status=503, error_type="http_5xx")
    conn = db.connect()
    try:
        state = db.get_circuit(conn, slug)
        remaining = float(state["cooldown_until"]) - time.time()
        assert 550 < remaining <= 600
        # sobe até o teto de 30 min
        for expected in (1200, 1800, 1800):
            conn.execute(
                "UPDATE circuit_state SET cooldown_until = ? WHERE model_slug = ?",
                (time.time() - 1, slug),
            )
            conn.commit()
            conn.close()
            record_outcome(lane="fast_worker", model_slug=slug, success=False, error_type="timeout")
            record_outcome(lane="fast_worker", model_slug=slug, success=False, error_type="timeout")
            conn = db.connect()
            state = db.get_circuit(conn, slug)
            remaining = float(state["cooldown_until"]) - time.time()
            assert remaining <= expected + 5
            assert remaining > expected - 50
        record_outcome(lane="fast_worker", model_slug=slug, success=True)
        state = db.get_circuit(conn, slug)
        assert state["consecutive_failures"] == 0
        assert state["cooldown_until"] is None
        assert float(state["last_cooldown_seconds"]) == 0
    finally:
        conn.close()


def test_bayesian_smoothing_blocks_one_lucky_success() -> None:
    stable = reliability_score(
        {"successes": 20, "failures": 1, "retries": 0, "feedback_up": 0, "feedback_down": 0, "n": 21}
    )
    lucky = reliability_score(
        {"successes": 1, "failures": 0, "retries": 0, "feedback_up": 0, "feedback_down": 0, "n": 1}
    )
    assert lucky < stable


def test_backup_and_rollback_are_atomic(router_env: Path) -> None:
    first = {"version": 1, "lanes": {"fast_worker": {"primary": "meta/muse-ember-1.1", "fallbacks": []}}}
    second = {"version": 1, "lanes": {"fast_worker": {"primary": "tencent/hy4-flash", "fallbacks": []}}}
    atomic_write_json(router_env / "data" / "router_config.json", first)
    ranking = {
        "bootstrap": False,
        "previous": first,
        "week": None,
        "used_external_rankings": False,
        "unmatched": [],
        "skipped": [],
        "lanes": {
            "fast_worker": {
                "primary": "tencent/hy4-flash",
                "fallbacks": [],
                "canary": None,
                "ranked": [],
                "quarantine_notes": [],
                "allow_auto_escalate": True,
                "requires_tee": False,
                "allow_free": True,
                "max_cost_per_call_usd": 0.01,
            }
        },
    }
    apply_ranking(ranking, dry_run=False)
    prev = json.loads((router_env / "data" / "router_config.prev.json").read_text(encoding="utf-8"))
    current = json.loads((router_env / "data" / "router_config.json").read_text(encoding="utf-8"))
    assert prev["lanes"]["fast_worker"]["primary"] == "meta/muse-ember-1.1"
    assert current["lanes"]["fast_worker"]["primary"] == "tencent/hy4-flash"
    rollback_router_config()
    restored = json.loads((router_env / "data" / "router_config.json").read_text(encoding="utf-8"))
    assert restored["lanes"]["fast_worker"]["primary"] == "meta/muse-ember-1.1"
    # dry-run não substitui o config
    apply_ranking({**ranking, "previous": restored, "lanes": {"fast_worker": {**ranking["lanes"]["fast_worker"], "primary": "mistralai/mistral-5-flash"}}}, dry_run=True)
    still = json.loads((router_env / "data" / "router_config.json").read_text(encoding="utf-8"))
    assert still["lanes"]["fast_worker"]["primary"] == "meta/muse-ember-1.1"
    assert (router_env / "data" / "weekly_diff.md").is_file()
    _ = second


def test_select_route_average_latency_under_5ms(router_env: Path) -> None:
    _write_config(
        router_env,
        {
            "fast_worker": {
                "primary": "meta/muse-ember-1.1",
                "fallbacks": ["tencent/hy4-flash", "recursive/flint-v1.1:free"],
                "canary": "tencent/hy4-flash",
                "ranked": [
                    {"slug": "meta/muse-ember-1.1", "is_free": False, "is_tee": False, "estimated_cost_usd": 0.001},
                    {"slug": "tencent/hy4-flash", "is_free": False, "is_tee": False, "estimated_cost_usd": 0.001},
                    {"slug": "recursive/flint-v1.1:free", "is_free": True, "is_tee": False, "estimated_cost_usd": 0.0},
                ],
            }
        },
    )
    select_route("fast_worker")
    samples = []
    for _ in range(200):
        started = time.perf_counter()
        select_route("fast_worker")
        samples.append((time.perf_counter() - started) * 1000.0)
    average = sum(samples) / len(samples)
    assert average < 5.0, average


def test_normalize_and_diff_detects_price_and_new_models() -> None:
    first = normalize_catalog({"data": [_model("a/one", "A: One", prompt=1e-6, completion=2e-6)]})
    second = normalize_catalog(
        {
            "data": [
                _model("a/one", "A: One", prompt=2e-6, completion=2e-6),
                _model("b/two", "B: Two", free=True),
            ]
        }
    )
    diff = catalog_diff(first, second)
    assert diff["added"] == ["b/two"]
    assert diff["price_changes"][0]["id"] == "a/one"
    assert first[0]["is_free"] is False
    assert second[1]["is_free"] is True
    tee = normalize_catalog(
        {"data": [_model("x/y:tee", "X: Y (TEE)")]}
    )
    assert tee[0]["is_tee"] is True
    not_tee = normalize_catalog({"data": [_model("x/y", "X: Y")]})
    assert not_tee[0]["is_tee"] is False
    image = _model("img/one", "Img One", outputs=["image"], prompt=0.0, completion=0.0)
    image["pricing"]["image_output"] = "0.02"
    normalized_image = normalize_catalog({"data": [image]})
    assert normalized_image[0]["is_free"] is False
    video = _model("vid/one", "Vid One", outputs=["video"], prompt=0.0, completion=0.0)
    assert normalize_catalog({"data": [video]})[0]["is_free"] is False
