"""Testes de regressão para cache/roteamento híbrido e otimizações do motor."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.engine.budget import CloudBudget
from src.engine.cache import ResponseCache
from src.engine.cloud_usage_log import CloudUsageLog
from src.engine.hybrid import (
    CLOUD_CACHE_PREFIX,
    LOCAL_CACHE_TAG,
    SYSTEM_PROMPT,
    HybridEngine,
    _cloud_confirm_path,
    _response_cache,
    engine_from_env,
)
from src.engine.providers import ProviderError
from src.engine.routing import DEFAULT_HEAVY_PHRASES, decide_route
from tests.test_engine import FakeCloud, FakeOllama, _config


def _route(prompt: str, *, heavy_min_questions: int = 3) -> str:
    decision = decide_route(
        prompt,
        explicit_heavy=False,
        heavy_min_chars=1200,
        heavy_min_lines=25,
        heavy_min_questions=heavy_min_questions,
        heavy_phrases=DEFAULT_HEAVY_PHRASES,
    )
    return decision.target


def _budget(tmp_path: Path, *, require_confirm: bool = True) -> CloudBudget:
    return CloudBudget(
        cloud_mode="ask",
        log_path=tmp_path / "cloud_usage.jsonl",
        daily_token_limit=50_000,
        warn_daily_token_limit=40_000,
        monthly_token_limit=200_000,
        warn_token_limit=150_000,
        require_confirm=require_confirm,
        allow_no_tty=True,
    )


def test_bug1_cache_nuvem_nunca_e_lido_no_caminho_local() -> None:
    """Bug 1: namespace cloud separado impede vazamento de cache de nuvem no local."""
    cache = ResponseCache(ttl_seconds=60)
    cfg = _config(local_model="shared-model", cloud_model="shared-model")
    ollama = FakeOllama(text="resposta-local")
    cloud = FakeCloud(text="resposta-nuvem")
    engine = HybridEngine(
        cfg,
        ollama,
        cloud,
        cache=cache,
        confirm_fn=lambda _msg: True,
        has_tty_fn=lambda: True,
    )

    assert engine._cloud_cache_tag().startswith(f"{CLOUD_CACHE_PREFIX}:")
    assert LOCAL_CACHE_TAG != CLOUD_CACHE_PREFIX

    # Popula o cache de nuvem com o mesmo prompt e mesmo nome de modelo.
    cloud_reply = engine.reply("explica listas", explicit_heavy=True)
    assert cloud_reply.provider == "cloud"
    assert cloud_reply.text == "resposta-nuvem"

    # Também injeta chave legada sem namespace (cache_extra="") para garantir isolamento.
    legacy_key = cache.make_key(
        "explica listas",
        model="shared-model",
        system=SYSTEM_PROMPT,
        cache_extra="",
    )
    cache.set(legacy_key, "resposta-legada-sem-tag")

    # Caminho local não pode ler o cache da nuvem nem a chave sem namespace.
    local_reply = engine.reply("explica listas")
    assert local_reply.provider == "local"
    assert local_reply.text == "resposta-local"
    assert len(ollama.calls) == 1

    # Segunda chamada local reutiliza somente o cache local recém-gravado.
    ollama.text = "local-diferente"
    cached_local = engine.reply("explica listas")
    assert cached_local.provider == "local"
    assert cached_local.text == "resposta-local"
    assert len(ollama.calls) == 1

    # E a chamada nuvem continua lendo o cache de nuvem sem colidir com o local.
    cloud.text = "nuvem-nova"
    cached_cloud = engine.reply("explica listas", explicit_heavy=True)
    assert cached_cloud.provider == "cloud"
    assert cached_cloud.text == "resposta-nuvem"
    assert len(cloud.calls) == 1


def test_bug2_cache_local_nao_e_servido_como_fallback_de_nuvem() -> None:
    """Bug 2: falha na nuvem não reutiliza cache local antigo sem fallback explícito."""
    cache = ResponseCache(ttl_seconds=60)
    ollama = FakeOllama(text="cache-local-antigo")
    cloud = FakeCloud(error=ProviderError("HTTP 503"))
    engine = HybridEngine(
        _config(),
        ollama,
        cloud,
        cache=cache,
        confirm_fn=lambda _msg: True,
        has_tty_fn=lambda: True,
    )

    # Popula o cache local em um pedido intencionalmente local.
    first = engine.reply("explica listas")
    assert first.provider == "local"
    assert first.text == "cache-local-antigo"
    assert len(ollama.calls) == 1

    # Pedido pesado falha na nuvem -> deve consultar Ollama de verdade, não o cache antigo.
    ollama.text = "resposta-local-fresca"
    fallback_reply = engine.reply("explica listas", explicit_heavy=True)
    assert fallback_reply.provider == "local"
    assert fallback_reply.text == "resposta-local-fresca"
    assert fallback_reply.notice is not None
    assert "Nuvem falhou" in fallback_reply.notice
    assert "cache local" not in fallback_reply.notice
    assert len(ollama.calls) == 2

    # Quando o usuário pede fallback em cache local explicitamente, o cache local é aceito.
    ollama.text = "nao-deve-chamar"
    explicit_reply = engine.reply(
        "explica listas",
        explicit_heavy=True,
        explicit_local_fallback=True,
    )
    assert explicit_reply.provider == "local"
    assert explicit_reply.text == "cache-local-antigo"
    assert explicit_reply.notice is not None
    assert "cache local" in explicit_reply.notice
    assert len(ollama.calls) == 2


@pytest.mark.parametrize(
    "prompt",
    [
        'Analise este JSON: {"a": "ok?", "b": "talvez?", "c": "fim?"}',
        'Veja o trecho:\n```python\nx = "um?"\ny = "dois?"\nz = "tres?"\n```',
        "Compare `a ? b : c`, `x ?? y` e `foo?` no código",
        "Python com aspas simples: x = 'um? dois? tres?'",
        'String com escape: {"msg": "ok? \\"sim?\\" fim?"}',
    ],
)
def test_bug3_heuristica_ignora_interrogacoes_em_codigo_e_strings(prompt: str) -> None:
    """Bug 3: `?` dentro de blocos de código ou strings literais não dispara nuvem."""
    assert _route(prompt) == "local"


def test_bug3_heuristica_mantem_perguntas_reais_e_contracoes() -> None:
    """Bug 3: perguntas reais fora de código/strings continuam indo para nuvem."""
    assert _route("um? dois? três?") == "cloud"
    assert _route("What's wrong? Isn't it fixed? Why?") == "cloud"
    assert _route("Explique `a ? b : c`? O que retorna? Por quê?") == "cloud"


def test_otimizacao1_confirmacao_nuvem_persiste_entre_instancias_e_expira_no_ttl(
    tmp_path: Path,
) -> None:
    """Otimização 1: confirmação salva em disco evita re-perguntar dentro do TTL."""
    confirm_path = tmp_path / "cloud-confirm.json"
    now = {"t": 1_700_000_000.0}
    asks = {"count": 0}

    def confirm(_msg: str) -> bool:
        asks["count"] += 1
        return True

    def make_engine() -> HybridEngine:
        return HybridEngine(
            _config(cache_ttl_seconds=0),
            FakeOllama(),
            FakeCloud(text="ok-nuvem"),
            cache=ResponseCache(ttl_seconds=0),
            cloud_log=CloudUsageLog(tmp_path / "usage.jsonl"),
            budget=_budget(tmp_path, require_confirm=True),
            confirm_fn=confirm,
            has_tty_fn=lambda: True,
            cloud_confirm_path=confirm_path,
            cloud_confirm_ttl_seconds=3600.0,
            clock=lambda: now["t"],
        )

    # 1ª invocação (processo CLI 1): pede confirmação e grava token/timestamp em disco.
    r1 = make_engine().reply("oi", explicit_heavy=True)
    assert r1.provider == "cloud"
    assert asks["count"] == 1
    assert confirm_path.is_file()
    payload = json.loads(confirm_path.read_text(encoding="utf-8"))
    assert payload["confirmed_at"] == pytest.approx(1_700_000_000.0)
    assert payload["expires_at"] == pytest.approx(1_700_003_600.0)
    assert isinstance(payload["token"], str) and len(payload["token"]) >= 16
    assert confirm_path.stat().st_mode & 0o777 == 0o600

    # 2ª invocação (novo processo CLI 2) 30 min depois: reutiliza confirmação sem perguntar.
    now["t"] += 1800.0
    r2 = make_engine().reply("oi", explicit_heavy=True)
    assert r2.provider == "cloud"
    assert asks["count"] == 1

    # 3ª invocação após expirar 1h: volta a pedir confirmação.
    now["t"] += 1801.0
    r3 = make_engine().reply("oi", explicit_heavy=True)
    assert r3.provider == "cloud"
    assert asks["count"] == 2


def test_otimizacao2_cache_e_estado_em_windows_e_fallback_seguro(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Otimização 2: Windows usa AppData/Local (ou LOCALAPPDATA) e degrada sem erro."""
    fake_home = tmp_path / "win_home"
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: fake_home))

    cfg = _config(cache_ttl_seconds=60)

    # Sem LOCALAPPDATA: cai em Path.home() / "AppData" / "Local" / "yby-seed".
    cache_home = _response_cache(cfg, environ={}, platform="win32")
    expected_home_dir = fake_home / "AppData" / "Local" / "yby-seed"
    assert cache_home.path == expected_home_dir / "response-cache.json"
    assert expected_home_dir.is_dir()

    confirm_home = _cloud_confirm_path(environ={}, platform="win32")
    assert confirm_home == expected_home_dir / "cloud-confirm.json"

    # Com LOCALAPPDATA definido: respeita a variável padrão do Windows.
    local_app_data = tmp_path / "custom_local_appdata"
    cache_env = _response_cache(
        cfg,
        environ={"LOCALAPPDATA": str(local_app_data)},
        platform="win32",
    )
    assert cache_env.path == local_app_data / "yby-seed" / "response-cache.json"

    # Se criar diretório falhar (OSError), cai para cache em memória sem quebrar.
    def _fail_mkdir(self: Path, *args: object, **kwargs: object) -> None:
        raise OSError("permissão negada")

    monkeypatch.setattr(Path, "mkdir", _fail_mkdir)
    fallback_cache = _response_cache(cfg, environ={}, platform="win32")
    assert fallback_cache.path is None
    assert fallback_cache.enabled is True
    assert _cloud_confirm_path(environ={}, platform="win32") is None


def test_engine_from_env_respeita_yby_cloud_confirm_path_e_ttl(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """YBY_CLOUD_CONFIRM_PATH e YBY_CLOUD_CONFIRM_TTL_SECONDS configuram engine_from_env."""
    confirm_file = tmp_path / "confirm.json"
    monkeypatch.setenv("YBY_CACHE_PATH", "memory")
    monkeypatch.setenv("YBY_CLOUD_CONFIRM_PATH", str(confirm_file))
    monkeypatch.setenv("YBY_CLOUD_CONFIRM_TTL_SECONDS", "120")

    engine = engine_from_env(confirm_fn=lambda _msg: False)
    assert engine._cloud_confirm_path == confirm_file
    assert engine._cloud_confirm_ttl_seconds == pytest.approx(120.0)

    monkeypatch.setenv("YBY_CLOUD_CONFIRM_PATH", "off")
    engine_off = engine_from_env(confirm_fn=lambda _msg: False)
    assert engine_off._cloud_confirm_path is None
