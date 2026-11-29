"""Testes da memória automática no comando `ask` (texto, --voice e D10)."""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from src.engine.hybrid import EngineReply
from src.main import cli
from src.memory.auto_note import (
    VOICE_SAVED_CONFIRMATION,
    auto_memory_enabled,
    classify_sensitivity,
    detect_memorizable,
    maybe_save_auto_note,
    summarize_for_note,
)
from src.memory.vault import Vault
from src.voice.config import VoiceConfig
from src.voice.session import VoiceTurn
from src.voice.tts import TtsError


class _ScriptedEngine:
    def __init__(self, reply: EngineReply) -> None:
        self.reply_value = reply
        self.closed = False

    def reply(self, prompt: str, *, explicit_heavy: bool = False) -> EngineReply:
        _ = (prompt, explicit_heavy)
        return self.reply_value

    def close(self) -> None:
        self.closed = True


def _local_reply(text: str) -> EngineReply:
    return EngineReply(
        text=text,
        provider="local",
        model="qwen2.5-coder:3b",
        reasons=("pedido dentro do limite local",),
        notice=None,
    )


def _voice_cfg() -> VoiceConfig:
    return VoiceConfig(
        whisper_model="base",
        whisper_device="cpu",
        whisper_compute_type="int8",
        sample_rate=16_000,
        piper_bin="piper",
        piper_model="/tmp/fake-voice.onnx",
        play_bin="aplay",
    )


def test_ask_grava_nota_automatica_em_resposta_memorizavel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path))
    monkeypatch.delenv("YBY_AUTO_MEMORY", raising=False)
    engine = _ScriptedEngine(
        _local_reply(
            "Ótima escolha! Neovim com LSP em Python funciona muito bem no Linux. "
            "Você pode configurar o pyright depois."
        )
    )
    monkeypatch.setattr("src.main.build_engine", lambda: engine)

    result = CliRunner().invoke(
        cli,
        ["ask", "Prefiro usar Neovim para programar em Python no Linux."],
    )

    assert result.exit_code == 0
    assert "Ótima escolha!" in result.output
    assert "nota gravada: auto/" in result.output
    assert engine.closed is True

    vault = Vault(tmp_path)
    notes = vault.list_notes()
    assert len(notes) == 1
    assert notes[0].startswith("auto/")

    body = vault.read_note(notes[0])
    assert "source: yby-ask" in body
    assert "category: preferencia" in body
    assert "Neovim" in body
    assert "pyright" not in body  # resumo curto (1-2 frases), não despeja o texto inteiro

    hits = vault.search("Neovim Python")
    assert hits
    assert hits[0].name == notes[0]


@pytest.mark.parametrize(
    ("prompt", "reply_text"),
    [
        ("que horas são?", "Agora são 14h30 no relógio local."),
        ("oi", "Olá! Como posso ajudar hoje?"),
        ("explica uma lista", "Uma lista guarda itens em ordem."),
        ("Que horas são agora?", "Sem acesso ao relógio, mas sempre uso o horário local."),
    ],
)
def test_ask_nao_grava_nota_em_resposta_casual(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    prompt: str,
    reply_text: str,
) -> None:
    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path))
    monkeypatch.delenv("YBY_AUTO_MEMORY", raising=False)
    engine = _ScriptedEngine(_local_reply(reply_text))
    monkeypatch.setattr("src.main.build_engine", lambda: engine)

    result = CliRunner().invoke(cli, ["ask", prompt])

    assert result.exit_code == 0
    assert reply_text in result.output
    assert "nota gravada" not in result.output
    assert Vault(tmp_path).list_notes() == []


def test_ask_flag_no_memory_desabilita_gravacao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")
    engine = _ScriptedEngine(
        _local_reply("Decisão registrada: manter o banco local em SQLite no PC Hub.")
    )
    monkeypatch.setattr("src.main.build_engine", lambda: engine)

    result = CliRunner().invoke(
        cli,
        ["ask", "--no-memory", "Decidimos usar SQLite no servidor de casa."],
    )

    assert result.exit_code == 0
    assert "Decisão registrada" in result.output
    assert "nota gravada" not in result.output
    assert Vault(tmp_path).list_notes() == []


def test_env_yby_auto_memory_controla_gravacao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert auto_memory_enabled({}) is True
    assert auto_memory_enabled({"YBY_AUTO_MEMORY": "1"}) is True
    assert auto_memory_enabled({"YBY_AUTO_MEMORY": "0"}) is False
    assert auto_memory_enabled({"YBY_AUTO_MEMORY": "false"}) is False
    assert auto_memory_enabled({"YBY_AUTO_MEMORY": "off"}) is False

    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "0")
    engine = _ScriptedEngine(
        _local_reply("Combinado, lembrar de revisar os backups toda sexta-feira.")
    )
    monkeypatch.setattr("src.main.build_engine", lambda: engine)

    result = CliRunner().invoke(
        cli,
        ["ask", "Lembre-me de revisar o backup toda sexta-feira."],
    )

    assert result.exit_code == 0
    assert "nota gravada" not in result.output
    assert Vault(tmp_path).list_notes() == []


@pytest.mark.parametrize(
    "sensitive_prompt",
    [
        "Lembre-me de que meu email principal é usuario@exemplo.com.",
        "Anote que meu CPF é 123.456.789-00 para o cadastro.",
        "Decidi usar api_key=sk-1234567890abcdef1234567890 no teste local.",
        "Minha senha do roteador é SegredoSuper123.",
        "Anote que as chaves ficam no arquivo .env do servidor.",
    ],
)
def test_conteudo_sensivel_bloqueado_sem_confirmacao(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sensitive_prompt: str,
) -> None:
    decision = classify_sensitivity(sensitive_prompt)
    assert decision.action == "ask"

    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")
    engine = _ScriptedEngine(_local_reply("Informação recebida sobre a sua configuração."))
    monkeypatch.setattr("src.main.build_engine", lambda: engine)
    monkeypatch.setattr("src.main._has_tty", lambda: False)

    result = CliRunner().invoke(cli, ["ask", sensitive_prompt])

    assert result.exit_code == 0
    assert "nota não gravada" in result.output
    assert Vault(tmp_path).list_notes() == []


def test_conteudo_sensivel_respeita_confirmacao_interativa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")
    engine = _ScriptedEngine(_local_reply("E-mail de contato registrado na conversa."))
    monkeypatch.setattr("src.main.build_engine", lambda: engine)
    monkeypatch.setattr("src.main._has_tty", lambda: True)

    prompt = "Anote que meu e-mail de trabalho é dev@empresa.com.br."

    recusado = CliRunner().invoke(cli, ["ask", prompt], input="n\n")
    assert recusado.exit_code == 0
    assert "nota não gravada" in recusado.output
    assert Vault(tmp_path).list_notes() == []

    confirmado = CliRunner().invoke(cli, ["ask", prompt], input="s\n")
    assert confirmado.exit_code == 0
    assert "nota gravada: auto/" in confirmado.output
    assert len(Vault(tmp_path).list_notes()) == 1


def test_ask_voice_fala_confirmacao_quando_grava_nota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")

    reply = _local_reply("Decisão sólida: Piper local entrega baixa latência no hub.")
    engine = _ScriptedEngine(reply)
    spoken: list[str] = []
    wav_out = tmp_path / "confirm.wav"
    wav_out.write_bytes(b"RIFF")

    def _fake_speak(text: str, _cfg: VoiceConfig) -> Path:
        spoken.append(text)
        return wav_out

    monkeypatch.setattr("src.main.build_engine", lambda: engine)
    monkeypatch.setattr("src.main.voice_config_from_env", _voice_cfg)
    monkeypatch.setattr(
        "src.main.listen_once",
        lambda *_a, **_k: VoiceTurn(
            transcript="Decidi adotar Piper para síntese de voz local.",
            reply=reply,
            tts_path=None,
            tts_notice=None,
        ),
    )
    monkeypatch.setattr("src.main.speak", _fake_speak)

    result = CliRunner().invoke(cli, ["ask", "--voice"])

    assert result.exit_code == 0
    assert "nota gravada: auto/" in result.output
    assert spoken == [VOICE_SAVED_CONFIRMATION]
    assert not wav_out.exists()
    assert len(Vault(tmp_path).list_notes()) == 1


def test_ask_voice_degrada_se_tts_falhar_na_confirmacao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path))
    reply = _local_reply("Perfeito, vamos manter respostas curtas.")
    monkeypatch.setattr("src.main.build_engine", lambda: _ScriptedEngine(reply))
    monkeypatch.setattr("src.main.voice_config_from_env", _voice_cfg)
    monkeypatch.setattr(
        "src.main.listen_once",
        lambda *_a, **_k: VoiceTurn(
            transcript="Prefiro respostas sempre curtas e diretas.",
            reply=reply,
            tts_path=None,
            tts_notice=None,
        ),
    )

    def _tts_boom(*_a, **_k):
        raise TtsError("sem piper")

    monkeypatch.setattr("src.main.speak", _tts_boom)

    result = CliRunner().invoke(cli, ["ask", "--voice"])

    assert result.exit_code == 0
    assert "nota gravada: auto/" in result.output
    assert "TTS indisponível" in result.output
    assert len(Vault(tmp_path).list_notes()) == 1


def test_ask_voice_no_memory_nao_grava_nem_fala_confirmacao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path))
    reply = _local_reply("Combinado.")
    spoken: list[str] = []
    monkeypatch.setattr("src.main.build_engine", lambda: _ScriptedEngine(reply))
    monkeypatch.setattr("src.main.voice_config_from_env", _voice_cfg)
    monkeypatch.setattr(
        "src.main.listen_once",
        lambda *_a, **_k: VoiceTurn(
            transcript="Decidi usar Linux no hub.",
            reply=reply,
            tts_path=None,
            tts_notice=None,
        ),
    )
    monkeypatch.setattr("src.main.speak", lambda text, _cfg: spoken.append(text))

    result = CliRunner().invoke(cli, ["ask", "--voice", "--no-memory"])

    assert result.exit_code == 0
    assert "nota gravada" not in result.output
    assert spoken == []
    assert Vault(tmp_path).list_notes() == []


def test_ask_sem_vault_path_nao_quebra(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("YBY_VAULT_PATH", raising=False)
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")
    engine = _ScriptedEngine(_local_reply("Anotado que você prefere café sem açúcar."))
    monkeypatch.setattr("src.main.build_engine", lambda: engine)

    result = CliRunner().invoke(cli, ["ask", "Prefiro café sem açúcar."])

    assert result.exit_code == 0
    assert "café sem açúcar" in result.output
    assert "nota gravada" not in result.output


def test_detect_memorizable_categorias_e_resumo_curto(tmp_path: Path) -> None:
    assert detect_memorizable("Lembre-me de pagar a luz dia 10.", "Anotado!").category == "lembrete"
    assert (
        detect_memorizable("Vamos usar Ruff como linter único.", "Excelente decisão.").category
        == "decisao"
    )
    assert (
        detect_memorizable("Prefiro temas escuros no editor.", "Ok!").category == "preferencia"
    )
    assert (
        detect_memorizable("Meu servidor roda Debian 12 com GTX 1650.", "Entendido.").category
        == "fato"
    )

    summary = summarize_for_note(
        "Decidimos usar Obsidian com Syncthing para notas locais.",
        "Essa combinação garante sincronização offline confiável. Além disso, evita nuvem paga.",
        "decisao",
    )
    assert len(summary) <= 280
    assert "Obsidian" in summary
    assert "evita nuvem paga" not in summary

    vault = Vault(tmp_path)
    first = maybe_save_auto_note(
        "Prefiro teclado mecânico silencioso.",
        "Boa escolha para trabalhar em casa.",
        vault=vault,
    )
    second = maybe_save_auto_note(
        "Prefiro teclado mecânico silencioso.",
        "Boa escolha para trabalhar em casa.",
        vault=vault,
    )
    assert first.saved is True
    assert second.saved is True
    assert first.relative_path != second.relative_path
