"""HybridEngine: confirm_fn=None é fail-closed (nunca auto-aprova nuvem)."""

from __future__ import annotations

from src.engine.cache import ResponseCache
from src.engine.config import EngineConfig
from src.engine.hybrid import HybridEngine
from src.engine.providers import CloudCompletion
from src.engine.routing import DEFAULT_HEAVY_PHRASES


def _config(**overrides: object) -> EngineConfig:
    values: dict[str, object] = {
        "ollama_base_url": "http://ollama.test",
        "local_model": "qwen2.5-coder:3b",
        "cloud_base_url": "https://openrouter.ai/api/v1",
        "cloud_model": "openrouter/free",
        "cloud_api_key": "test-key",
        "cloud_fallback_base_url": "https://api.x.ai/v1",
        "cloud_fallback_model": "grok-4.7",
        "cloud_fallback_api_key": "",
        "heavy_min_chars": 1200,
        "heavy_min_lines": 25,
        "heavy_min_questions": 3,
        "heavy_phrases": DEFAULT_HEAVY_PHRASES,
        "ollama_timeout": 5.0,
        "cloud_timeout": 5.0,
        "cache_ttl_seconds": 0.0,
        "cloud_max_chars": 12000,
        "cloud_max_output_tokens": 512,
    }
    values.update(overrides)
    return EngineConfig(**values)  # type: ignore[arg-type]


class _FakeOllama:
    def __init__(self, text: str = "resposta-local") -> None:
        self.text = text
        self.calls: list[dict[str, str]] = []

    def complete(self, prompt: str, *, model: str, system: str) -> str:
        self.calls.append({"prompt": prompt, "model": model, "system": system})
        return self.text


class _FakeCloud:
    def __init__(self, text: str = "resposta-nuvem", *, api_key: str = "test-key") -> None:
        self.text = text
        self.api_key = api_key
        self.calls: list[dict[str, str]] = []

    def has_credentials(self) -> bool:
        return bool(self.api_key)

    def complete(self, prompt: str, *, model: str, system: str) -> str:
        return self.complete_detail(prompt, model=model, system=system).text

    def complete_detail(self, prompt: str, *, model: str, system: str) -> CloudCompletion:
        self.calls.append({"prompt": prompt, "model": model, "system": system})
        return CloudCompletion(text=self.text)


def test_confirm_fn_none_bloqueia_nuvem() -> None:
    """Sem confirm_fn: gate nega; ask degrada para local (D12) sem HTTP de nuvem."""

    ollama = _FakeOllama(text="fallback-local")
    cloud = _FakeCloud()
    engine = HybridEngine(
        _config(),
        ollama,
        cloud,
        cache=ResponseCache(ttl_seconds=0),
        has_tty_fn=lambda: True,
    )
    reply = engine.reply("pensa mais sobre fail-closed")
    assert reply.provider == "local"
    assert reply.text == "fallback-local"
    assert reply.notice is not None
    assert "cancelado" in reply.notice.casefold()
    assert cloud.calls == []
    assert len(ollama.calls) == 1


def test_confirm_fn_false_bloqueia_nuvem() -> None:
    ollama = _FakeOllama(text="fallback-local")
    cloud = _FakeCloud()
    engine = HybridEngine(
        _config(),
        ollama,
        cloud,
        cache=ResponseCache(ttl_seconds=0),
        confirm_fn=lambda _msg: False,
        has_tty_fn=lambda: True,
    )
    reply = engine.reply("pensa mais sobre fail-closed")
    assert reply.provider == "local"
    assert "cancelado" in (reply.notice or "").casefold()
    assert cloud.calls == []


def test_confirm_fn_true_permite_nuvem() -> None:
    ollama = _FakeOllama()
    cloud = _FakeCloud()
    engine = HybridEngine(
        _config(),
        ollama,
        cloud,
        cache=ResponseCache(ttl_seconds=0),
        confirm_fn=lambda _msg: True,
        has_tty_fn=lambda: True,
    )
    reply = engine.reply("pensa mais sobre fail-closed")
    assert reply.provider == "cloud"
    assert reply.text == "resposta-nuvem"
    assert len(cloud.calls) == 1
    assert ollama.calls == []


def test_confirm_fn_none_local_ainda_funciona() -> None:
    ollama = _FakeOllama(text="ok-local")
    cloud = _FakeCloud()
    engine = HybridEngine(
        _config(),
        ollama,
        cloud,
        cache=ResponseCache(ttl_seconds=0),
    )
    reply = engine.reply("explica lista")
    assert reply.provider == "local"
    assert reply.text == "ok-local"
    assert cloud.calls == []
