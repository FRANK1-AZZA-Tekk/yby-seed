"""assist --voice: mesma sessão/permissões do texto (mic/STT/TTS substituíveis)."""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from src.assist.config import AssistConfig, AppEntry, RoutineEntry, RoutineStep
from src.assist.reminders import ReminderStore
from src.assist.router import ScriptedAssistPlanner
from src.assist.session import AssistSession
from src.assist.types import ToolProposal
from src.assist.voice_loop import (
    VoiceConfirm,
    format_timing_line,
    run_voice_session,
)
from src.main import cli
from src.voice.config import VoiceConfig
from src.voice.stt import TranscriptResult


def _vcfg() -> VoiceConfig:
    return VoiceConfig(
        whisper_model="base",
        whisper_device="cpu",
        whisper_compute_type="int8",
        sample_rate=16_000,
        piper_bin="piper",
        piper_model="/tmp/fake.onnx",
        play_bin="aplay",
        max_seconds=30,
    )


def _cfg(tmp_path: Path) -> AssistConfig:
    return AssistConfig(
        apps={"obsidian": AppEntry(argv=("obsidian",))},
        search_roots=(tmp_path / "docs",),
        routines={
            "modo_estudo": RoutineEntry(
                aliases=("modo estudo",),
                steps=(RoutineStep("app.open", {"name": "obsidian"}),),
            )
        },
        reminders_path=tmp_path / "r.json",
        audit_log_path=tmp_path / "a.jsonl",
        ollama_base_url="http://127.0.0.1:9",
        ollama_timeout=1.0,
    )


def test_voice_o_segundo_seleciona_nao_abre(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("src.assist.voice_loop.check_mic", lambda: (True, "ok"))
    monkeypatch.setattr("src.assist.voice_loop.check_stt", lambda: (True, "ok"))
    root = tmp_path / "docs"
    root.mkdir()
    (root / "a-relatorio.txt").write_text("1", encoding="utf-8")
    (root / "b-relatorio.txt").write_text("2", encoding="utf-8")
    cfg = _cfg(tmp_path)
    session = AssistSession(
        config=cfg,
        planner=ScriptedAssistPlanner(
            [ToolProposal("files.find", {"query": "relatorio", "limit": 10}, "ollama")]
        ),
        confirm_fn=lambda _m: True,
    )
    spoken: list[str] = []
    transcripts = iter(
        [
            TranscriptResult("acha relatorio"),
            TranscriptResult("o segundo"),
            TranscriptResult("sair"),
        ]
    )

    def fake_record(config, **_k):  # noqa: ANN001
        p = tmp_path / "t.wav"
        p.write_bytes(b"RIFF")
        return p

    def fake_tr(_wav, _cfg):  # noqa: ANN001
        return next(transcripts)

    def fake_speak(text: str, _cfg):  # noqa: ANN001
        spoken.append(text)
        return None

    state = run_voice_session(
        session,
        _vcfg(),
        record_fn=fake_record,
        transcribe_fn=fake_tr,
        speak_fn=fake_speak,
        max_turns=10,
    )
    assert state.turn_index >= 1
    assert any("item" in t for t in spoken)
    assert all("Não abri" not in t for t in spoken)
    assert all("a-relatorio" not in t and "b-relatorio" not in t for t in spoken)


def _typed_confirm(
    *,
    answer: str | BaseException,
    tty: bool = True,
    shown: list[str] | None = None,
) -> VoiceConfirm:
    def fake_input(_prompt: str = "") -> str:
        if isinstance(answer, BaseException):
            raise answer
        return answer

    return VoiceConfirm(
        input_fn=fake_input,
        output_fn=(shown.append if shown is not None else (lambda _m: None)),
        tty_fn=lambda: tty,
    )


def test_voice_fala_sim_nao_autoriza_lembrete(tmp_path: Path) -> None:
    store = ReminderStore(tmp_path / "r.json")
    session = AssistSession(
        config=_cfg(tmp_path),
        planner=ScriptedAssistPlanner(
            [
                ToolProposal(
                    "reminder.create",
                    {
                        "text": "estudar",
                        "date": "2026-12-01",
                        "time": "10:00",
                        "tz": "UTC",
                    },
                    "ollama",
                )
            ]
        ),
        reminder_store=store,
        origin="voice",
        confirm_fn=_typed_confirm(answer="confirmo"),
    )
    out = session.handle("lembrete")
    assert out.result is not None and out.result.ok is False
    assert store.load() == []


def test_voice_cancela_nao_confirma_lembrete(tmp_path: Path) -> None:
    store = ReminderStore(tmp_path / "r.json")
    session = AssistSession(
        config=_cfg(tmp_path),
        planner=ScriptedAssistPlanner(
            [
                ToolProposal(
                    "reminder.create",
                    {
                        "text": "estudar",
                        "date": "2026-12-01",
                        "time": "10:00",
                        "tz": "UTC",
                    },
                    "ollama",
                )
            ]
        ),
        reminder_store=store,
        origin="voice",
        confirm_fn=_typed_confirm(answer="n"),
    )
    out = session.handle("lembrete")
    assert out.result is not None
    assert out.result.ok is False
    assert store.load() == []


def test_voice_sem_tty_nao_abre_app(tmp_path: Path) -> None:
    launches: list[tuple[str, ...]] = []
    session = AssistSession(
        config=_cfg(tmp_path),
        planner=ScriptedAssistPlanner(
            [ToolProposal("app.open", {"name": "obsidian"}, "ollama")]
        ),
        launcher=lambda argv: launches.append(tuple(argv)),
        origin="voice",
        confirm_fn=_typed_confirm(answer="s", tty=False),
    )
    out = session.handle("abre obsidian")
    assert out.result is not None and out.result.ok is False
    assert launches == []


def test_voice_tty_mostra_acao_e_alvo_e_aprova_uma_vez(tmp_path: Path) -> None:
    launches: list[tuple[str, ...]] = []
    shown: list[str] = []
    answers = iter(["s", "n"])

    def fake_input(_prompt: str = "") -> str:
        return next(answers)

    confirm = VoiceConfirm(
        input_fn=fake_input,
        output_fn=shown.append,
        tty_fn=lambda: True,
    )
    session = AssistSession(
        config=_cfg(tmp_path),
        planner=ScriptedAssistPlanner(
            [
                ToolProposal("app.open", {"name": "obsidian"}, "ollama"),
                ToolProposal("app.open", {"name": "obsidian"}, "ollama"),
            ]
        ),
        launcher=lambda argv: launches.append(tuple(argv)),
        origin="voice",
        confirm_fn=confirm,
    )
    first = session.handle("abre obsidian")
    assert first.result is not None and first.result.ok is True
    assert launches == [("obsidian",)]
    preview = "\n".join(shown)
    assert "app.open" in preview
    assert "obsidian" in preview
    second = session.handle("abre obsidian")
    assert second.result is not None and second.result.ok is False
    assert launches == [("obsidian",)]


def test_voice_resposta_vazia_eof_e_recusa_nao_pausam_sentinela(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    from src.assist.types import ToolResult

    def fake_pause(*, rule: str) -> ToolResult:
        calls.append(rule)
        return ToolResult(
            ok=True,
            tool="sentinel.rules.pause",
            data={"rule": rule, "paused": True},
            narration="pausado",
        )

    monkeypatch.setattr("src.assist.executor.tool_sentinel_rules_pause", fake_pause)
    for answer in ("", "n", EOFError(), KeyboardInterrupt()):
        calls.clear()
        session = AssistSession(
            config=_cfg(tmp_path),
            planner=ScriptedAssistPlanner(
                [ToolProposal("sentinel.rules.pause", {"rule": "disk"}, "ollama")]
            ),
            origin="voice",
            confirm_fn=_typed_confirm(answer=answer),
        )
        out = session.handle("pausa sentinela")
        assert out.result is not None and out.result.ok is False
        assert calls == []


def test_voice_rotina_exige_confirmacao_por_passo_e_recusa_para(
    tmp_path: Path,
) -> None:
    launches: list[tuple[str, ...]] = []
    cfg = _cfg(tmp_path)
    cfg = AssistConfig(
        apps={
            "obsidian": AppEntry(argv=("obsidian",)),
            "notes": AppEntry(argv=("notes",)),
            "calendar": AppEntry(argv=("calendar",)),
        },
        search_roots=cfg.search_roots,
        routines={
            "modo_estudo": RoutineEntry(
                aliases=("modo estudo",),
                steps=(
                    RoutineStep("app.open", {"name": "obsidian"}),
                    RoutineStep("app.open", {"name": "notes"}),
                    RoutineStep("app.open", {"name": "calendar"}),
                ),
            )
        },
        reminders_path=cfg.reminders_path,
        audit_log_path=cfg.audit_log_path,
        ollama_base_url=cfg.ollama_base_url,
        ollama_timeout=cfg.ollama_timeout,
    )
    answers = iter(["s", "s", "n"])
    session = AssistSession(
        config=cfg,
        planner=None,
        launcher=lambda argv: launches.append(tuple(argv)),
        origin="voice",
        confirm_fn=VoiceConfirm(
            input_fn=lambda _p="": next(answers),
            output_fn=lambda _m: None,
            tty_fn=lambda: True,
        ),
    )
    out = session.handle("modo estudo")
    assert out.result is not None and out.result.ok is False
    assert launches == [("obsidian",)]
    assert out.result.data.get("ran") == ["app.open"]
    assert out.result.data.get("skipped") == ["app.open"]
    assert str(out.result.data.get("failed", "")).startswith("app.open")


def test_voice_leitura_nao_pede_confirmacao(tmp_path: Path) -> None:
    root = tmp_path / "docs"
    root.mkdir()
    (root / "a-relatorio.txt").write_text("1", encoding="utf-8")
    asked: list[str] = []
    session = AssistSession(
        config=_cfg(tmp_path),
        planner=ScriptedAssistPlanner(
            [ToolProposal("files.find", {"query": "relatorio", "limit": 10}, "ollama")]
        ),
        origin="voice",
        confirm_fn=lambda msg: asked.append(msg) or False,
    )
    out = session.handle("acha relatorio")
    assert out.result is not None and out.result.ok is True
    assert asked == []


def test_texto_app_open_continua_sem_confirmacao(tmp_path: Path) -> None:
    launches: list[tuple[str, ...]] = []
    asked: list[str] = []
    session = AssistSession(
        config=_cfg(tmp_path),
        planner=ScriptedAssistPlanner(
            [ToolProposal("app.open", {"name": "obsidian"}, "ollama")]
        ),
        launcher=lambda argv: launches.append(tuple(argv)),
        origin="text",
        confirm_fn=lambda msg: asked.append(msg) or False,
    )
    out = session.handle("abre obsidian")
    assert out.result is not None and out.result.ok is True
    assert launches == [("obsidian",)]
    assert asked == []


def test_origem_desconhecida_exige_confirmacao_e_nao_abre_app(tmp_path: Path) -> None:
    for origin in ("Voice", "voz"):
        launches: list[tuple[str, ...]] = []
        asked: list[str] = []
        session = AssistSession(
            config=_cfg(tmp_path),
            planner=ScriptedAssistPlanner(
                [ToolProposal("app.open", {"name": "obsidian"}, "ollama")]
            ),
            launcher=lambda argv: launches.append(tuple(argv)),
            origin=origin,
            confirm_fn=lambda msg: asked.append(msg) or False,
        )
        out = session.handle("abre obsidian")
        assert session.origin == "voice"
        assert out.result is not None and out.result.ok is False
        assert launches == []
        assert asked, "confirmação digitada precisa ser pedida"


def test_fala_sim_nao_confirma_nem_abre_app(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("src.assist.voice_loop.check_mic", lambda: (True, "ok"))
    monkeypatch.setattr("src.assist.voice_loop.check_stt", lambda: (True, "ok"))
    launches: list[tuple[str, ...]] = []
    record_calls: list[str] = []
    transcribe_calls: list[str] = []
    transcripts = iter([TranscriptResult("abre obsidian")])

    def fake_record(config, **_k):  # noqa: ANN001
        record_calls.append("record")
        path = tmp_path / f"t{len(record_calls)}.wav"
        path.write_bytes(b"RIFF")
        return path

    def fake_tr(_wav, _cfg):  # noqa: ANN001
        transcribe_calls.append("transcribe")
        return next(transcripts)

    session = AssistSession(
        config=_cfg(tmp_path),
        planner=ScriptedAssistPlanner(
            [ToolProposal("app.open", {"name": "obsidian"}, "ollama")]
        ),
        launcher=lambda argv: launches.append(tuple(argv)),
    )
    run_voice_session(
        session,
        _vcfg(),
        input_fn=lambda _p="": "talvez",
        output_fn=lambda _m: None,
        record_fn=fake_record,
        transcribe_fn=fake_tr,
        speak_fn=lambda *_a, **_k: None,
        tty_fn=lambda: True,
        max_turns=1,
    )
    assert launches == []
    assert record_calls == ["record"]
    assert transcribe_calls == ["transcribe"]


def test_voice_politica_recusa_app_desconhecido(tmp_path: Path) -> None:
    launches: list[tuple[str, ...]] = []
    asked: list[str] = []
    session = AssistSession(
        config=_cfg(tmp_path),
        planner=ScriptedAssistPlanner(
            [ToolProposal("app.open", {"name": "/bin/bash"}, "ollama")]
        ),
        launcher=lambda argv: launches.append(tuple(argv)),
        origin="voice",
        confirm_fn=lambda msg: asked.append(msg) or True,
    )
    out = session.handle("abre bash")
    assert out.result is not None and out.result.ok is False
    assert launches == []
    assert asked == []
    assert out.policy is not None and out.policy.action == "refuse"


def test_tts_falha_nao_repete_acao(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("src.assist.voice_loop.check_mic", lambda: (True, "ok"))
    monkeypatch.setattr("src.assist.voice_loop.check_stt", lambda: (True, "ok"))
    launches: list[tuple[str, ...]] = []
    session = AssistSession(
        config=_cfg(tmp_path),
        planner=None,
        launcher=lambda argv: launches.append(tuple(argv)),
        confirm_fn=lambda _m: True,
    )
    from src.voice.tts import TtsError

    transcripts = iter([TranscriptResult("modo estudo"), TranscriptResult("sair")])

    def fake_record(config, **_k):  # noqa: ANN001
        p = tmp_path / "t.wav"
        p.write_bytes(b"x")
        return p

    def boom(_text: str, _cfg):  # noqa: ANN001
        raise TtsError("piper down")

    run_voice_session(
        session,
        _vcfg(),
        input_fn=lambda _p="": "s",
        record_fn=fake_record,
        transcribe_fn=lambda *_a, **_k: next(transcripts),
        speak_fn=boom,
        tty_fn=lambda: True,
        max_turns=5,
    )
    assert launches == [("obsidian",)]


def _voice_turn(
    session: AssistSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    saida: list[str],
    falado: list[str],
    typed: str = "s",
    utterance: str = "pedido",
) -> None:
    monkeypatch.setattr("src.assist.voice_loop.check_mic", lambda: (True, "ok"))
    monkeypatch.setattr("src.assist.voice_loop.check_stt", lambda: (True, "ok"))
    transcripts = iter([TranscriptResult(utterance), TranscriptResult("sair")])

    def fake_record(config, **_k):  # noqa: ANN001
        path = tmp_path / "turno.wav"
        path.write_bytes(b"RIFF")
        return path

    run_voice_session(
        session,
        _vcfg(),
        input_fn=lambda _p="": typed,
        output_fn=saida.append,
        record_fn=fake_record,
        transcribe_fn=lambda *_a, **_k: next(transcripts),
        speak_fn=lambda text, _cfg: falado.append(text),
        tty_fn=lambda: True,
        max_turns=2,
    )


def _assert_terminal_completo(saida: list[str], sentinela: str) -> None:
    texto = "\n".join(saida)
    assert sentinela in texto
    assert "[proposta:" in texto


def _assert_fala_sem_segredo(falado: list[str], *sentinelas: str) -> None:
    junto = "\n".join(falado)
    assert falado, "o turno precisa falar o estado"
    for sentinela in sentinelas:
        assert sentinela not in junto
    assert "[proposta:" not in junto


def test_voz_nao_fala_args_de_app_arquivo_vault_e_lembrete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = "segredo-app-123"
    query = "SEGREDO-Q-123"
    vault_q = "SEGREDO-VAULT-123"
    lembrete = "SEGREDO-LEM-123"
    launches: list[tuple[str, ...]] = []
    root = tmp_path / "docs"
    root.mkdir()
    (root / f"{query}.txt").write_text("1", encoding="utf-8")

    class _Hit:
        name = "SEGREDO-NOTA-123"
        score = 0.9

    class _Vault:
        def search(self, query: str, k: int = 3) -> list[_Hit]:
            return [_Hit()]

    cfg = AssistConfig(
        apps={app: AppEntry(argv=("obsidian",))},
        search_roots=(root,),
        routines={},
        reminders_path=tmp_path / "r.json",
        audit_log_path=tmp_path / "a.jsonl",
        ollama_base_url="http://127.0.0.1:9",
        ollama_timeout=1.0,
    )
    casos = [
        (
            ToolProposal("app.open", {"name": app}, "ollama"),
            app,
            None,
        ),
        (
            ToolProposal("files.find", {"query": query, "limit": 10}, "ollama"),
            query,
            None,
        ),
        (
            ToolProposal("vault.search", {"query": vault_q, "k": 3}, "ollama"),
            vault_q,
            _Vault(),
        ),
        (
            ToolProposal(
                "reminder.create",
                {
                    "text": lembrete,
                    "date": "2026-12-01",
                    "time": "10:00",
                    "tz": "UTC",
                },
                "ollama",
            ),
            lembrete,
            None,
        ),
    ]
    for proposta, sentinela, vault in casos:
        saida: list[str] = []
        falado: list[str] = []
        session = AssistSession(
            config=cfg,
            planner=ScriptedAssistPlanner([proposta]),
            launcher=lambda argv: launches.append(tuple(argv)),
            vault=vault,  # type: ignore[arg-type]
            reminder_store=ReminderStore(tmp_path / "r.json"),
        )
        _voice_turn(session, tmp_path, monkeypatch, saida=saida, falado=falado)
        _assert_terminal_completo(saida, sentinela)
        extras = ("SEGREDO-NOTA-123",) if proposta.tool == "vault.search" else ()
        _assert_fala_sem_segredo(falado, sentinela, *extras)
        if proposta.tool == "app.open":
            assert launches == [("obsidian",)]
        if proposta.tool == "files.find":
            assert any("1" in t for t in falado)


def test_voz_falha_recusa_e_confirmacao_negada_falam_frase_fixa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    falha = "SEGREDO-FALHA-123"
    recusa = "SEGREDO-RECUSA-123"
    negado = "SEGREDO-NEGADO-123"

    def boom(_argv):  # noqa: ANN001
        raise OSError(falha)

    casos = [
        (
            AssistSession(
                config=_cfg(tmp_path),
                planner=ScriptedAssistPlanner(
                    [ToolProposal("app.open", {"name": "obsidian"}, "ollama")]
                ),
                launcher=boom,
            ),
            falha,
            "s",
        ),
        (
            AssistSession(
                config=_cfg(tmp_path),
                planner=ScriptedAssistPlanner(
                    [ToolProposal("app.open", {"name": recusa}, "ollama")]
                ),
                launcher=lambda _argv: None,
            ),
            recusa,
            "s",
        ),
        (
            AssistSession(
                config=_cfg(tmp_path),
                planner=ScriptedAssistPlanner(
                    [
                        ToolProposal(
                            "reminder.create",
                            {
                                "text": negado,
                                "date": "2026-12-01",
                                "time": "10:00",
                                "tz": "UTC",
                            },
                            "ollama",
                        )
                    ]
                ),
                reminder_store=ReminderStore(tmp_path / "neg.json"),
            ),
            negado,
            "n",
        ),
    ]
    frases: list[str] = []
    for session, sentinela, typed in casos:
        saida: list[str] = []
        falado: list[str] = []
        _voice_turn(
            session,
            tmp_path,
            monkeypatch,
            saida=saida,
            falado=falado,
            typed=typed,
        )
        _assert_terminal_completo(saida, sentinela)
        _assert_fala_sem_segredo(falado, sentinela)
        assert len(falado) == 1
        frases.append(falado[0])
    assert frases == [
        "Não concluí. Veja o terminal.",
        "Não executei.",
        "Não executei.",
    ]


def test_voz_chat_e_clarify_falam_o_texto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for tool, chave, sentinela in (
        ("chat", "text", "SEGREDO-CHAT-123"),
        ("clarify", "question", "SEGREDO-CLAR-123"),
    ):
        saida: list[str] = []
        falado: list[str] = []
        session = AssistSession(
            config=_cfg(tmp_path),
            planner=ScriptedAssistPlanner(
                [ToolProposal(tool, {chave: sentinela}, "ollama")]
            ),
        )
        _voice_turn(session, tmp_path, monkeypatch, saida=saida, falado=falado)
        assert any(sentinela in t for t in falado)
        assert all("[proposta:" not in t for t in falado)


def test_fala_desconhecida_usa_frase_fixa() -> None:
    from src.assist.types import PolicyDecision, ToolResult, TurnOutcome
    from src.assist.voice_loop import speech_for_outcome

    outcome = TurnOutcome(
        ToolProposal("ferramenta.nova", {"alvo": "SEGREDO-DESC-123"}, "ollama"),
        PolicyDecision("allow", "SEGREDO-DESC-123"),
        ToolResult(
            ok=True,
            tool="ferramenta.nova",
            narration="abri SEGREDO-DESC-123",
        ),
        "[proposta:ollama] ferramenta.nova {'alvo': 'SEGREDO-DESC-123'}",
    )
    falado = speech_for_outcome(outcome)
    assert falado == "Feito."
    assert "SEGREDO-DESC-123" not in falado
    assert "[proposta:" not in falado


def test_voz_rotina_parcial_nao_diz_que_nada_rodou(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rotina = "segredo-rot-123"
    app_ok = "segredo-app-ok-123"
    app_falha = "segredo-app-falha-123"
    launches: list[tuple[str, ...]] = []
    cfg = AssistConfig(
        apps={app_ok: AppEntry(argv=("obsidian",))},
        search_roots=(tmp_path / "docs",),
        routines={
            rotina: RoutineEntry(
                aliases=("modo estudo",),
                steps=(
                    RoutineStep("app.open", {"name": app_ok}),
                    RoutineStep("app.open", {"name": app_falha}),
                ),
            )
        },
        reminders_path=tmp_path / "r.json",
        audit_log_path=tmp_path / "a.jsonl",
        ollama_base_url="http://127.0.0.1:9",
        ollama_timeout=1.0,
    )
    session = AssistSession(
        config=cfg,
        planner=None,
        launcher=lambda argv: launches.append(tuple(argv)),
    )
    saida: list[str] = []
    falado: list[str] = []
    _voice_turn(
        session,
        tmp_path,
        monkeypatch,
        saida=saida,
        falado=falado,
        utterance="modo estudo",
    )
    assert launches == [("obsidian",)]
    texto = "\n".join(saida)
    assert rotina in texto
    assert app_ok in texto
    junto = "\n".join(falado)
    assert falado == ["Rotina interrompida. Veja o terminal."]
    assert "Não executei" not in junto
    _assert_fala_sem_segredo(falado, rotina, app_ok, app_falha)


def test_voz_excecao_fala_frase_neutra(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sentinela = "SEGREDO-EXC-123"

    def boom(*_a, **_k):  # noqa: ANN001
        raise RuntimeError(sentinela)

    monkeypatch.setattr("src.assist.session.execute_proposal", boom)
    session = AssistSession(
        config=_cfg(tmp_path),
        planner=ScriptedAssistPlanner(
            [ToolProposal("app.open", {"name": "obsidian"}, "ollama")]
        ),
        launcher=lambda _argv: None,
    )
    saida: list[str] = []
    falado: list[str] = []
    _voice_turn(session, tmp_path, monkeypatch, saida=saida, falado=falado)
    assert sentinela in "\n".join(saida)
    assert "Erro na execução" in "\n".join(saida)
    assert falado == ["Não concluí. Veja o terminal."]
    _assert_fala_sem_segredo(falado, sentinela)


def test_voz_ajuda_cancela_e_vazio_remetem_ao_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.assist.voice_loop import speech_for_outcome

    for utterance in ("ajuda", "cancela"):
        session = AssistSession(config=_cfg(tmp_path), planner=None)
        saida: list[str] = []
        falado: list[str] = []
        _voice_turn(
            session,
            tmp_path,
            monkeypatch,
            saida=saida,
            falado=falado,
            utterance=utterance,
        )
        assert falado == ["Veja o terminal."]
        assert "[proposta:" not in "\n".join(falado)

    vazio = AssistSession(config=_cfg(tmp_path)).handle("")
    assert vazio.result is None
    assert speech_for_outcome(vazio) == "Veja o terminal."
    assert "[proposta:" not in speech_for_outcome(vazio)


def test_timing_sem_conteudo() -> None:
    from src.assist.voice_loop import TurnTiming

    line = format_timing_line(
        TurnTiming("primeira", stt_ms=10, interpret_ms=20, execute_ms=5, tts_ms=1)
    )
    assert "stt=10ms" in line
    assert "dominante=interpretação" in line
    assert "água" not in line


@pytest.mark.skip(reason="desempenho pendente: sem fone/modelo real no PC Hub")
def test_desempenho_hub_pendente() -> None:
    """Não marca como aprovado sem medição real no hub."""

    raise AssertionError("não deve rodar")


def test_listen_e_ask_voice_inalterados(monkeypatch) -> None:
    """Regressão: listen / ask --voice seguem no HybridEngine."""

    from src.engine.hybrid import EngineReply
    from src.voice.session import VoiceTurn

    class _Eng:
        def reply(self, prompt: str, *, explicit_heavy: bool = False) -> EngineReply:
            return EngineReply("ok", "local", "qwen2.5-coder:3b", ("local",), None)

        def close(self) -> None:
            return None

    monkeypatch.setattr("src.main.build_engine", lambda: _Eng())
    monkeypatch.setattr(
        "src.main.listen_once",
        lambda *a, **k: VoiceTurn("oi", _Eng().reply("oi"), None, None),
    )
    runner = CliRunner()
    assert runner.invoke(cli, ["ask", "--voice"]).exit_code == 0
    assert runner.invoke(cli, ["listen"]).exit_code == 0
