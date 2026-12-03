"""Testes de regressão do motor híbrido e roteamento (D3/D12) da rodada de debug."""

from __future__ import annotations

from pathlib import Path

from src.engine.budget import CloudBudget
from src.engine.cache import ResponseCache
from src.engine.cloud_usage_log import CloudUsageLog
from src.engine.hybrid import HybridEngine
from src.engine.routing import DEFAULT_HEAVY_PHRASES, decide_route
from tests.test_engine import FakeCloud, FakeOllama, _config


def _make_budget(tmp_path: Path, *, cloud_mode: str = "ask") -> CloudBudget:
    return CloudBudget(
        cloud_mode=cloud_mode,
        log_path=tmp_path / "usage.jsonl",
        daily_token_limit=50_000,
        warn_daily_token_limit=40_000,
        monthly_token_limit=200_000,
        warn_token_limit=150_000,
        require_confirm=False,
        allow_no_tty=True,
    )


def test_local_only_nao_serve_cache_de_nuvem_previamente_populado(tmp_path: Path) -> None:
    cache = ResponseCache(ttl_seconds=3600)
    log = CloudUsageLog(tmp_path / "usage.jsonl")
    ollama = FakeOllama(text="resposta-local")
    cloud = FakeCloud(text="resposta-nuvem")

    ask_engine = HybridEngine(
        _config(),
        ollama,
        cloud,
        cache=cache,
        cloud_log=log,
        budget=_make_budget(tmp_path, cloud_mode="ask"),
    )
    first = ask_engine.reply("pergunta pesada", explicit_heavy=True)
    assert first.provider == "cloud"
    assert first.text == "resposta-nuvem"

    local_only_engine = HybridEngine(
        _config(),
        ollama,
        cloud,
        cache=cache,
        cloud_log=log,
        budget=_make_budget(tmp_path, cloud_mode="local_only"),
    )
    second = local_only_engine.reply("pergunta pesada", explicit_heavy=True)
    assert second.provider == "local"
    assert second.text == "resposta-local"
    assert second.notice is not None
    assert "local_only" in second.notice
    assert len(cloud.calls) == 1
    assert len(ollama.calls) == 1


def test_teto_diario_nao_serve_cache_de_nuvem(tmp_path: Path) -> None:
    """S1: após teto diário, hit de cache cloud não contorna o gate."""

    cache = ResponseCache(ttl_seconds=3600)
    log = CloudUsageLog(tmp_path / "usage.jsonl")
    ollama = FakeOllama(text="resposta-local")
    cloud = FakeCloud(text="resposta-nuvem")

    warm = HybridEngine(
        _config(),
        ollama,
        cloud,
        cache=cache,
        cloud_log=log,
        budget=_make_budget(tmp_path, cloud_mode="ask"),
    )
    first = warm.reply("pergunta pesada", explicit_heavy=True)
    assert first.provider == "cloud"
    assert first.text == "resposta-nuvem"

    capped = CloudBudget(
        cloud_mode="ask",
        log_path=tmp_path / "usage.jsonl",
        daily_token_limit=0,
        warn_daily_token_limit=0,
        monthly_token_limit=200_000,
        warn_token_limit=150_000,
        require_confirm=False,
        allow_no_tty=True,
    )
    blocked_engine = HybridEngine(
        _config(),
        ollama,
        cloud,
        cache=cache,
        cloud_log=log,
        budget=capped,
    )
    second = blocked_engine.reply("pergunta pesada", explicit_heavy=True)
    assert second.provider == "local"
    assert second.text == "resposta-local"
    assert len(cloud.calls) == 1


def test_cloud_miss_sanitiza_prompt_apenas_uma_vez(tmp_path: Path) -> None:
    engine = HybridEngine(
        _config(),
        FakeOllama(text="local"),
        FakeCloud(text="nuvem"),
        cache=ResponseCache(ttl_seconds=3600),
        cloud_log=CloudUsageLog(tmp_path / "usage.jsonl"),
        budget=_make_budget(tmp_path, cloud_mode="ask"),
    )

    calls = 0
    original = engine._prepare_cloud_prompt

    def counting(prompt: str):
        nonlocal calls
        calls += 1
        return original(prompt)

    engine._prepare_cloud_prompt = counting  # type: ignore[method-assign]
    reply = engine.reply("analise email user@example.com", explicit_heavy=True)
    assert reply.provider == "cloud"
    assert calls == 1
    assert reply.notice is not None
    assert "redactado" in reply.notice


def test_urls_com_query_string_nao_disparam_rota_de_nuvem() -> None:
    prompt = (
        "Compare https://example.com/a?x=1&y=2 com "
        "https://example.com/b?a=1 e https://example.com/c?z=3"
    )
    decision = decide_route(
        prompt,
        explicit_heavy=False,
        heavy_min_chars=1200,
        heavy_min_lines=25,
        heavy_min_questions=3,
        heavy_phrases=DEFAULT_HEAVY_PHRASES,
    )
    assert decision.target == "local"

    # Perguntas reais após URL continuam indo para nuvem.
    heavy_prompt = (
        "Veja https://example.com/a?x=1. "
        "Por que falha? Como reproduzir? Qual correção aplicar?"
    )
    heavy_decision = decide_route(
        heavy_prompt,
        explicit_heavy=False,
        heavy_min_chars=1200,
        heavy_min_lines=25,
        heavy_min_questions=3,
        heavy_phrases=DEFAULT_HEAVY_PHRASES,
    )
    assert heavy_decision.target == "cloud"
