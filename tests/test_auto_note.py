"""Testes da memória automática no comando `ask` (texto, --voice e D10)."""

from __future__ import annotations

from pathlib import Path

import pytest
import requests
from click.testing import CliRunner

from src.engine.hybrid import EngineReply
from src.engine.providers import ProviderError
from src.main import cli
from src.memory.auto_note import (
    LLM_CLASSIFIER_TIMEOUT_SECONDS,
    VOICE_SAVED_CONFIRMATION,
    AutoNoteClassifierError,
    LLMClassification,
    auto_memory_enabled,
    classify_sensitivity,
    classify_with_local_llm,
    detect_memorizable,
    maybe_save_auto_note,
    parse_llm_classification,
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


@pytest.mark.parametrize(
    ("prompt", "expected_category"),
    [
        ("Lembre que a reunião com o cliente é quinta-feira às 10h.", "lembrete"),
        ("Prefiro usar terminal escuro no Linux.", "preferencia"),
        ("Decidi manter o banco de dados em SQLite local.", "decisao"),
        ("Anote que o backup automático roda todo domingo às 22h.", "lembrete"),
    ],
)
def test_caminho_rapido_palavras_chave_nao_chama_llm(
    tmp_path: Path,
    prompt: str,
    expected_category: str,
) -> None:
    vault = Vault(tmp_path)
    llm_called = False

    def _forbidden_llm(_p: str, _r: str) -> LLMClassification:
        nonlocal llm_called
        llm_called = True
        raise AssertionError("LLM local não deve ser acionado no caminho rápido")

    result = maybe_save_auto_note(
        prompt,
        "Perfeito, informação registrada na conversa.",
        vault=vault,
        llm_classifier=_forbidden_llm,
    )

    assert llm_called is False
    assert result.saved is True
    assert result.category == expected_category
    assert len(vault.list_notes()) == 1


@pytest.mark.parametrize(
    ("prompt", "reply_text"),
    [
        ("que horas são?", "Agora são 14h30 no relógio local."),
        ("oi", "Olá! Como posso ajudar hoje?"),
        ("explica uma lista", "Uma lista guarda itens em ordem."),
        ("o que é Python?", "Python é uma linguagem de programação interpretada."),
    ],
)
def test_prompts_casuais_ou_simples_nao_chamam_llm(
    tmp_path: Path,
    prompt: str,
    reply_text: str,
) -> None:
    vault = Vault(tmp_path)
    llm_called = False

    def _forbidden_llm(_p: str, _r: str) -> LLMClassification:
        nonlocal llm_called
        llm_called = True
        raise AssertionError("LLM local não deve ser acionado em prompt casual/simples")

    result = maybe_save_auto_note(
        prompt,
        reply_text,
        vault=vault,
        llm_classifier=_forbidden_llm,
    )

    assert llm_called is False
    assert result.saved is False
    assert vault.list_notes() == []


@pytest.mark.parametrize(
    ("prompt", "reply_text", "llm_json", "expected_saved", "expected_category"),
    [
        (
            "Na quarta-feira farei a entrega do protótipo do sensor para a diretoria.",
            "Boa sorte na apresentação! Revise o checklist de bancada antes de sair.",
            '{"tipo": "action", "resumo": "Entregar protótipo do sensor à diretoria na quarta."}',
            True,
            "action",
        ),
        (
            "O servidor do escritório roda Debian 12 com 32 GB de RAM e dois SSDs NVMe.",
            "Ótima configuração para rodar serviços locais com folga de memória.",
            '{"tipo": "fato", "resumo": "Servidor do escritório roda Debian 12 com 32 GB de RAM."}',
            True,
            "fato",
        ),
        (
            "Alinhamos os marcos da fase dois com entregas quinzenais e revisão às sextas.",
            "Cadência clara ajuda o time a manter previsibilidade sem sobrecarga.",
            '{"tipo": "summary", "resumo": "Fase dois com entregas quinzenais e revisão sexta."}',
            True,
            "summary",
        ),
        (
            "Estava pensando em testar uma receita de pão de fermentação natural no domingo.",
            "Fermentação longa realça o sabor e melhora a textura da casca.",
            '{"tipo": "nada", "resumo": ""}',
            False,
            None,
        ),
    ],
)
def test_conteudo_ambiguo_aciona_llm_local_e_salva_nota(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    prompt: str,
    reply_text: str,
    llm_json: str,
    expected_saved: bool,
    expected_category: str | None,
) -> None:
    captured_request: dict[str, object] = {}

    class _FakeResponse:
        status_code = 200
        text = ""

        def json(self) -> dict[str, object]:
            return {"response": llm_json}

    def _fake_post(url: str, *, json: dict[str, object], timeout: object) -> _FakeResponse:
        captured_request["url"] = url
        captured_request["json"] = json
        captured_request["timeout"] = timeout
        return _FakeResponse()

    monkeypatch.setattr("src.memory.auto_note.requests.post", _fake_post)

    vault = Vault(tmp_path)
    errors: list[str] = []
    result = maybe_save_auto_note(
        prompt,
        reply_text,
        vault=vault,
        environ={
            "YBY_AUTO_MEMORY": "1",
            "YBY_OLLAMA_BASE_URL": "http://127.0.0.1:11434",
            "YBY_LOCAL_MODEL": "qwen2.5-coder:3b",
        },
        error_fn=errors.append,
    )

    assert errors == []
    assert captured_request["url"] == "http://127.0.0.1:11434/api/generate"
    assert captured_request["timeout"] == (2.0, LLM_CLASSIFIER_TIMEOUT_SECONDS)
    payload = captured_request["json"]
    assert isinstance(payload, dict)
    assert payload["model"] == "qwen2.5-coder:3b"
    assert payload["format"] == "json"
    assert payload["stream"] is False

    assert result.saved is expected_saved
    assert result.category == expected_category
    notes = vault.list_notes()
    if expected_saved:
        assert len(notes) == 1
        body = vault.read_note(notes[0])
        assert f"category: {expected_category}" in body
        assert result.summary is not None and result.summary in body
    else:
        assert notes == []


@pytest.mark.parametrize(
    "exc_to_raise",
    [
        requests.Timeout("read timed out after 5s"),
        requests.ConnectionError("connection refused"),
        ProviderError("ollama local indisponível"),
    ],
)
def test_fallback_quando_llm_falha_ou_da_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    exc_to_raise: Exception,
) -> None:
    def _boom(*_a, **_k):
        raise exc_to_raise

    monkeypatch.setattr("src.memory.auto_note.requests.post", _boom)
    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")

    engine = _ScriptedEngine(
        _local_reply("Boa organização! Dividir os módulos em etapas facilita a manutenção.")
    )
    monkeypatch.setattr("src.main.build_engine", lambda: engine)

    result = CliRunner().invoke(
        cli,
        [
            "ask",
            "Na segunda-feira começaremos a revisar a arquitetura dos sensores do galpão.",
        ],
    )

    assert result.exit_code == 0
    assert "Boa organização!" in result.output
    assert "nota gravada" not in result.output
    assert "falha no classificador local" in result.output
    assert Vault(tmp_path).list_notes() == []


@pytest.mark.parametrize(
    "raw_output",
    [
        "não é um json válido",
        '{"tipo": "desconhecido", "resumo": "alguma coisa"}',
        '{"tipo": "fato", "resumo": "   "}',
        '["fato", "resumo"]',
        '{"tipo": "action", "resumo": 123}',
    ],
)
def test_fallback_quando_llm_retorna_json_invalido(
    tmp_path: Path,
    raw_output: str,
) -> None:
    with pytest.raises(AutoNoteClassifierError):
        parse_llm_classification(raw_output)

    vault = Vault(tmp_path)
    errors: list[str] = []

    def _bad_classifier(prompt: str, reply_text: str) -> LLMClassification:
        return classify_with_local_llm(
            prompt,
            reply_text,
            complete_fn=lambda _p, _s, _t: raw_output,
        )

    result = maybe_save_auto_note(
        "Na sexta faremos a revisão do plano de manutenção das máquinas.",
        "Combinado, revisar os sensores e logs primeiro ajuda bastante.",
        vault=vault,
        llm_classifier=_bad_classifier,
        error_fn=errors.append,
    )

    assert result.saved is False
    assert vault.list_notes() == []
    assert len(errors) == 1
    assert "falha no classificador local" in errors[0]


def test_heuristica_refinada_novos_padroes_e_sem_falso_positivo() -> None:
    assert (
        detect_memorizable("Tenho que pagar o seguro antes de sexta.", "Entendido.").category
        == "lembrete"
    )
    assert (
        detect_memorizable("Preciso comprar pilhas recarregáveis amanhã.", "Certo.").category
        == "lembrete"
    )
    assert (
        detect_memorizable("Na terça-feira vou atualizar o firmware do sensor.", "Ok.").category
        == "lembrete"
    )
    assert (
        detect_memorizable("Uso Fedora no notebook para desenvolver em Python.", "Ok.").category
        == "fato"
    )
    assert (
        detect_memorizable("Estou desenvolvendo um painel local de telemetria.", "Ok.").category
        == "summary"
    )

    # Guardas contra falso positivo em perguntas ou estados efêmeros.
    assert detect_memorizable("Como uso git no PC?", "Rode git init na pasta.") is None
    assert detect_memorizable("Preciso de ajuda com listas em Python.", "Claro.") is None
    assert detect_memorizable("Estou com sono depois do almoço.", "Descanse um pouco.") is None


def test_few_shot_prompt_conciso_e_cobre_quatro_tipos() -> None:
    from src.memory.auto_note import LLM_CLASSIFIER_FEW_SHOT_PROMPT

    for kind in ('"tipo": "fato"', '"tipo": "action"', '"tipo": "summary"', '"tipo": "nada"'):
        assert kind in LLM_CLASSIFIER_FEW_SHOT_PROMPT
    assert len(LLM_CLASSIFIER_FEW_SHOT_PROMPT) <= 2200


def test_parse_llm_classification_aceita_cerca_markdown() -> None:
    parsed = parse_llm_classification(
        '```json\n{"tipo": "fato", "resumo": "Equipamento principal usa Debian 12."}\n```'
    )
    assert parsed == LLMClassification(tipo="fato", resumo="Equipamento principal usa Debian 12.")


def test_d10_confirmacao_sensivel_apos_classificacao_llm(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("YBY_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("YBY_AUTO_MEMORY", "1")
    engine = _ScriptedEngine(
        _local_reply("Canal de contato alinhado para incidentes do ambiente local.")
    )
    monkeypatch.setattr("src.main.build_engine", lambda: engine)
    monkeypatch.setattr(
        "src.memory.auto_note.classify_with_local_llm",
        lambda *_a, **_k: LLMClassification(
            tipo="fato",
            resumo="Contato de suporte de incidentes: suporte@empresa.com.br.",
        ),
    )

    prompt = "Na reunião ficou alinhado que o contato de incidentes será suporte@empresa.com.br."

    monkeypatch.setattr("src.main._has_tty", lambda: False)
    sem_tty = CliRunner().invoke(cli, ["ask", prompt])
    assert sem_tty.exit_code == 0
    assert "nota não gravada" in sem_tty.output
    assert Vault(tmp_path).list_notes() == []

    monkeypatch.setattr("src.main._has_tty", lambda: True)
    recusado = CliRunner().invoke(cli, ["ask", prompt], input="n\n")
    assert recusado.exit_code == 0
    assert "nota não gravada" in recusado.output
    assert Vault(tmp_path).list_notes() == []

    confirmado = CliRunner().invoke(cli, ["ask", prompt], input="s\n")
    assert confirmado.exit_code == 0
    assert "nota gravada: auto/" in confirmado.output
    assert len(Vault(tmp_path).list_notes()) == 1

