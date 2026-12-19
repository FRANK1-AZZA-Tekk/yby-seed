"""Laço pressionar-para-falar do assist — mesma sessão/executor do texto."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from src.assist.session import AssistSession
from src.assist.types import TurnOutcome
from src.voice.config import VoiceConfig
from src.voice.mic import MicError, check_mic, record_until_enter
from src.voice.stt import (
    SttError,
    TranscriptResult,
    check_stt,
    transcribe_detailed,
)
from src.voice.tts import TtsError, check_tts, speak


@dataclass
class TurnTiming:
    label: str
    stt_ms: float = 0.0
    interpret_ms: float = 0.0
    execute_ms: float = 0.0
    tts_ms: float = 0.0

    def dominant(self) -> str:
        pairs = [
            ("transcrição", self.stt_ms),
            ("interpretação", self.interpret_ms),
            ("execução", self.execute_ms),
            ("síntese", self.tts_ms),
        ]
        return max(pairs, key=lambda p: p[1])[0]


@dataclass
class VoiceLoopState:
    turn_index: int = 0
    timings: list[TurnTiming] = field(default_factory=list)


_FALA_FEITO = "Feito."
_FALA_NAO = "Não executei."
_FALA_PARCIAL = "Não concluí. Veja o terminal."
_FALA_ROTINA = "Rotina interrompida. Veja o terminal."
_FALA_TERMINAL = "Veja o terminal."
_FALA_TEXTO = frozenset({"chat", "clarify"})
_FALA_CONTAGEM = frozenset({"files.find", "vault.search"})
_CONFIRMACAO_NEGADA = frozenset(
    {"confirmação negada", "confirmação negada ou indisponível"}
)


def speech_for_outcome(outcome: TurnOutcome) -> str:
    """Texto falado: estado fixo. chat e clarify falam o próprio texto."""

    result = outcome.result
    # TurnOutcome guarda a política em `policy`; não há campo `decision`.
    decision = outcome.policy
    if result is None:
        if outcome.proposal is None:
            return _FALA_TERMINAL
        return _FALA_PARCIAL
    if not result.ok:
        if decision is not None and decision.action == "refuse":
            return _FALA_NAO
        if result.error in _CONFIRMACAO_NEGADA:
            return _FALA_NAO
        ran = result.data.get("ran")
        if result.tool == "routine.run" and isinstance(ran, list) and ran:
            return _FALA_ROTINA
        return _FALA_PARCIAL
    if result.tool in _FALA_TEXTO:
        return result.narration
    if result.tool in _FALA_CONTAGEM:
        hits = result.data.get("hits")
        if isinstance(hits, list):
            return f"Encontrei {len(hits)} item(ns)."
        return _FALA_FEITO
    if result.tool:
        return _FALA_FEITO
    return _FALA_PARCIAL


def format_timing_line(timing: TurnTiming) -> str:
    """Só números e rótulos — sem conteúdo da fala."""

    return (
        f"tempo[{timing.label}] "
        f"stt={timing.stt_ms:.0f}ms "
        f"interpret={timing.interpret_ms:.0f}ms "
        f"exec={timing.execute_ms:.0f}ms "
        f"tts={timing.tts_ms:.0f}ms "
        f"dominante={timing.dominant()}"
    )


def _stdio_is_tty() -> bool:
    try:
        return bool(sys.stdin.isatty() and sys.stdout.isatty())
    except Exception:  # noqa: BLE001
        return False


class VoiceConfirm:
    """Confirmação digitada. Voz não aprova ação com efeito; sem TTY, nega."""

    _TYPED_YES = frozenset({"s", "sim", "y", "yes"})

    def __init__(
        self,
        *,
        input_fn: Callable[[str], str] | None = None,
        output_fn: Callable[[str], None] | None = None,
        tty_fn: Callable[[], bool] | None = None,
    ) -> None:
        self.input_fn = input_fn
        self.output_fn = output_fn or (lambda _m: None)
        self.tty_fn = tty_fn or _stdio_is_tty

    def __call__(self, preview: str) -> bool:
        if not self.tty_fn():
            self.output_fn("Sem TTY — confirmação negada.")
            return False

        self.output_fn(preview)
        try:
            answer = (self.input_fn or input)("")
        except (EOFError, KeyboardInterrupt):
            self.output_fn("Confirmação não concedida. Nada foi executado.")
            return False

        token = answer.strip().casefold()
        if token in self._TYPED_YES:
            return True
        self.output_fn("Confirmação não concedida. Nada foi executado.")
        return False


def run_voice_session(
    session: AssistSession,
    voice_config: VoiceConfig,
    *,
    input_fn: Callable[[str], str] | None = None,
    output_fn: Callable[[str], None] | None = None,
    err_fn: Callable[[str], None] | None = None,
    record_fn: Callable[..., Any] | None = None,
    transcribe_fn: Callable[..., TranscriptResult] | None = None,
    speak_fn: Callable[[str, VoiceConfig], Any] | None = None,
    tty_fn: Callable[[], bool] | None = None,
    max_turns: int | None = None,
) -> VoiceLoopState:
    """Pressionar para falar → mesma sessão. Sem gravação contínua / nuvem / log de áudio."""

    say = output_fn or (lambda _m: None)
    err = err_fn or say
    state = VoiceLoopState()
    rec = record_fn or record_until_enter
    tr = transcribe_fn or transcribe_detailed
    spk = speak_fn or speak
    wait = input_fn

    ok_mic, msg_mic = check_mic()
    ok_stt, msg_stt = check_stt()
    if not ok_mic or not ok_stt:
        err(f"{msg_mic} {msg_stt}".strip())
        err("Sem microfone/STT — continue com `python yby.py assist` (texto).")
        return state

    confirm = VoiceConfirm(
        input_fn=wait,
        output_fn=say,
        tty_fn=tty_fn,
    )
    session.origin = "voice"
    session.confirm_fn = confirm

    say(
        "YBY assist (voz). Pressionar para falar: Enter para parar a gravação. "
        "Fale 'sair' para encerrar. Ctrl+C também encerra."
    )
    for msg in session.startup_messages():
        say(msg)

    turns = 0
    while max_turns is None or turns < max_turns:
        try:
            t0 = time.perf_counter()
            wav = rec(voice_config, input_fn=wait, output_fn=say)
            try:
                detailed = tr(wav, voice_config)
            finally:
                try:
                    wav.unlink(missing_ok=True)
                except OSError:
                    pass
            stt_ms = (time.perf_counter() - t0) * 1000
        except (EOFError, KeyboardInterrupt):
            say("\nEncerrado.")
            break
        except MicError as exc:
            err(f"Microfone: {exc}. Digite o pedido (texto) ou Enter vazio para pular.")
            utterance, stt_ms = _fallback_text(wait, err)
            if utterance is None:
                break
            if utterance == "":
                continue
            detailed = TranscriptResult(text=utterance)
        except SttError as exc:
            err(
                f"Transcrição falhou: {exc}. Nada foi executado. "
                "Digite o pedido ou Enter vazio para pular."
            )
            utterance, stt_ms = _fallback_text(wait, err)
            if utterance is None:
                break
            if utterance == "":
                continue
            detailed = TranscriptResult(text=utterance)
        else:
            if detailed.ambiguous:
                err(
                    "Transcrição ambígua — não confirmo nem executo. "
                    "Digite o pedido ou Enter vazio para pular."
                )
                utterance, stt_ms = _fallback_text(wait, err)
                if utterance is None:
                    break
                if utterance == "":
                    continue
                detailed = TranscriptResult(text=utterance)
            utterance = detailed.text
            say(f"você: {utterance}")

        if utterance.strip().casefold() in {"sair", "exit", "quit"}:
            say("Até logo.")
            break

        label = _label_for_turn(session, state.turn_index, utterance)
        timing = TurnTiming(label=label, stt_ms=stt_ms)

        t1 = time.perf_counter()
        outcome = session.handle(utterance)
        elapsed = (time.perf_counter() - t1) * 1000
        if outcome.result is not None:
            timing.interpret_ms = elapsed * 0.4
            timing.execute_ms = elapsed * 0.6
        else:
            timing.interpret_ms = elapsed

        if outcome.user_message == "__EXIT__":
            say("Até logo.")
            state.timings.append(timing)
            err(format_timing_line(timing))
            break

        say(outcome.user_message)

        falado = speech_for_outcome(outcome)
        if falado.strip():
            t2 = time.perf_counter()
            try:
                path = spk(falado, voice_config)
                if path is not None:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass
            except TtsError as exc:
                err(f"TTS indisponível: {exc} (ação já refletida acima; não repito).")
            timing.tts_ms = (time.perf_counter() - t2) * 1000

        state.timings.append(timing)
        err(format_timing_line(timing))
        state.turn_index += 1
        turns += 1

    return state


def _fallback_text(
    wait: Callable[[str], str] | None,
    err: Callable[[str], None],
) -> tuple[str | None, float]:
    try:
        text = (wait or input)("assist-texto> ")
    except (EOFError, KeyboardInterrupt):
        err("\nEncerrado.")
        return None, 0.0
    return text.strip(), 0.0


def _label_for_turn(session: AssistSession, index: int, utterance: str) -> str:
    from src.assist.config import match_routine_alias

    if match_routine_alias(session.config, utterance) is not None:
        return "rotina_sem_ollama"
    if index == 0:
        return "primeira"
    return "seguinte"


def voice_available(config: VoiceConfig) -> tuple[bool, str]:
    ok_mic, msg_mic = check_mic()
    ok_stt, msg_stt = check_stt()
    ok_tts, msg_tts = check_tts(config)
    if not ok_mic or not ok_stt:
        return False, f"{msg_mic} {msg_stt}".strip()
    if not ok_tts:
        return True, f"(TTS opcional) {msg_tts}"
    return True, "voz pronta"
