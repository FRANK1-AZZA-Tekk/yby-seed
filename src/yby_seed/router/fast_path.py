"""Camada Zero — Fast Path determinístico (0 tokens).

Roda antes do roteador de LLMs. Comando não reconhecido devolve
`pass_through=True` para seguir ao HybridEngine (Ollama local / nuvem explícita).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from src.yby_seed.flags import flag_enabled

IntentHandler = Callable[["IntentMatch", "FastPathContext"], str]


@dataclass(frozen=True)
class IntentMatch:
    intent_id: str
    groups: tuple[str, ...] = ()


@dataclass
class FastPathContext:
    dry_run: bool = False
    now: Callable[[], datetime] = datetime.now
    runner: Callable[[Sequence[str]], str] | None = None
    app_whitelist: frozenset[str] = field(default_factory=frozenset)
    folder_roots: tuple[Path, ...] = ()


@dataclass(frozen=True)
class FastPathResult:
    pass_through: bool
    intent_id: str | None
    output: str
    latency_ms: float
    dry_run: bool
    handled: bool


@dataclass(frozen=True)
class Intent:
    intent_id: str
    patterns: tuple[re.Pattern[str], ...]
    handler: IntentHandler


def fast_path_enabled(environ: Mapping[str, str] | None = None) -> bool:
    return flag_enabled("YBY_FAST_PATH", default=True, environ=environ)


def fast_path_dry_run(environ: Mapping[str, str] | None = None) -> bool:
    return flag_enabled("YBY_FAST_PATH_DRY_RUN", default=False, environ=environ)


def default_app_whitelist(environ: Mapping[str, str] | None = None) -> frozenset[str]:
    source = environ if environ is not None else os.environ
    raw = source.get("YBY_FAST_PATH_APP_WHITELIST", "firefox,nautilus,gnome-terminal,code")
    names = {item.strip().casefold() for item in raw.split(",") if item.strip()}
    return frozenset(names)


def default_folder_roots() -> tuple[Path, ...]:
    home = Path.home()
    return (home, home / "Documents", home / "Downloads", home / "Documentos")


def try_fast_path(
    text: str,
    *,
    dry_run: bool | None = None,
    environ: Mapping[str, str] | None = None,
    context: FastPathContext | None = None,
    intents: Sequence[Intent] | None = None,
) -> FastPathResult | None:
    """Tenta resolver o pedido localmente.

    Retorna `None` quando a camada está desligada. Comando não reconhecido
    devolve `FastPathResult(pass_through=True)` para o LLM.
    """

    if not fast_path_enabled(environ):
        return None

    started = time.perf_counter()
    use_dry = fast_path_dry_run(environ) if dry_run is None else dry_run
    ctx = context or FastPathContext(
        dry_run=use_dry,
        app_whitelist=default_app_whitelist(environ),
        folder_roots=default_folder_roots(),
    )
    ctx.dry_run = use_dry

    normalized = " ".join(text.strip().split())
    table = tuple(intents) if intents is not None else DEFAULT_INTENTS
    for intent in table:
        for pattern in intent.patterns:
            match = pattern.search(normalized)
            if not match:
                continue
            groups = tuple(g for g in match.groups() if g is not None)
            output = intent.handler(IntentMatch(intent.intent_id, groups), ctx)
            latency = (time.perf_counter() - started) * 1000.0
            return FastPathResult(
                pass_through=False,
                intent_id=intent.intent_id,
                output=output,
                latency_ms=latency,
                dry_run=use_dry,
                handled=True,
            )

    latency = (time.perf_counter() - started) * 1000.0
    return FastPathResult(
        pass_through=True,
        intent_id=None,
        output="",
        latency_ms=latency,
        dry_run=use_dry,
        handled=False,
    )


def _handle_time(_match: IntentMatch, ctx: FastPathContext) -> str:
    now = ctx.now()
    return now.strftime("%H:%M:%S")


def _handle_date(_match: IntentMatch, ctx: FastPathContext) -> str:
    now = ctx.now()
    return now.strftime("%Y-%m-%d")


def _handle_datetime(_match: IntentMatch, ctx: FastPathContext) -> str:
    now = ctx.now()
    return now.strftime("%Y-%m-%d %H:%M:%S")


def _read_meminfo() -> tuple[int, int]:
    total_kb = 0
    avail_kb = 0
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                total_kb = int(line.split()[1])
            elif line.startswith("MemAvailable:"):
                avail_kb = int(line.split()[1])
    except OSError:
        return (0, 0)
    return total_kb, avail_kb


def _handle_status(_match: IntentMatch, ctx: FastPathContext) -> str:
    load = os.getloadavg() if hasattr(os, "getloadavg") else (0.0, 0.0, 0.0)
    total_kb, avail_kb = _read_meminfo()
    used_mb = max(total_kb - avail_kb, 0) / 1024.0
    total_mb = total_kb / 1024.0
    gpu = _gpu_status(ctx)
    ram = f"{used_mb:.0f}/{total_mb:.0f} MB" if total_kb else "indisponível"
    return (
        f"CPU load {load[0]:.2f} {load[1]:.2f} {load[2]:.2f}; "
        f"RAM {ram}; GPU {gpu}"
    )


def _gpu_status(ctx: FastPathContext) -> str:
    binary = shutil.which("nvidia-smi")
    if not binary:
        return "nvidia-smi indisponível"
    if ctx.dry_run:
        return "dry_run (nvidia-smi não executado)"
    output = _run(
        ctx,
        [
            binary,
            "--query-gpu=utilization.gpu,memory.used,memory.total",
            "--format=csv,noheader,nounits",
        ],
    )
    return output.strip() or "sem leitura"


def _handle_volume(match: IntentMatch, ctx: FastPathContext) -> str:
    action = (match.groups[0] if match.groups else "status").casefold()
    mapping = {
        "up": ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+5%"],
        "aumentar": ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+5%"],
        "down": ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-5%"],
        "diminuir": ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-5%"],
        "mute": ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"],
        "mudo": ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"],
        "status": ["pactl", "get-sink-volume", "@DEFAULT_SINK@"],
    }
    argv = mapping.get(action, mapping["status"])
    if ctx.dry_run:
        return f"dry_run volume:{action} ({' '.join(argv)})"
    if not shutil.which("pactl"):
        return "pactl indisponível"
    return _run(ctx, argv).strip() or f"volume:{action} ok"


def _handle_media(match: IntentMatch, ctx: FastPathContext) -> str:
    action = (match.groups[0] if match.groups else "play-pause").casefold()
    mapping = {
        "play": "play",
        "pause": "pause",
        "pausa": "pause",
        "next": "next",
        "próxima": "next",
        "proxima": "next",
        "previous": "previous",
        "anterior": "previous",
        "play-pause": "play-pause",
    }
    cmd = mapping.get(action, "play-pause")
    argv = ["playerctl", cmd]
    if ctx.dry_run:
        return f"dry_run media:{cmd}"
    if not shutil.which("playerctl"):
        return "playerctl indisponível"
    return _run(ctx, argv).strip() or f"media:{cmd} ok"


def _handle_open(match: IntentMatch, ctx: FastPathContext) -> str:
    target = (match.groups[0] if match.groups else "").strip().strip("\"'")
    if not target:
        return "alvo vazio"
    folded = target.casefold()
    if folded in ctx.app_whitelist:
        argv = [target]
        if ctx.dry_run:
            return f"dry_run open app:{folded}"
        if not shutil.which(target):
            return f"aplicativo não encontrado: {target}"
        _spawn(argv)
        return f"aberto: {target}"

    path = Path(target).expanduser()
    if not path.is_absolute():
        path = (Path.home() / path).resolve()
    else:
        path = path.resolve()
    if not _path_allowed(path, ctx.folder_roots):
        return "caminho fora da whitelist"
    if ctx.dry_run:
        return f"dry_run open folder:{path}"
    opener = shutil.which("xdg-open")
    if not opener:
        return "xdg-open indisponível"
    _spawn([opener, str(path)])
    return f"aberto: {path}"


def _handle_machine(match: IntentMatch, ctx: FastPathContext) -> str:
    prompt = (match.groups[0] if match.groups else "").strip()
    if not prompt:
        return "informe o pedido do yby_machine"
    from src.yby_machine.fallback import fallback_spec_from_prompt

    spec = fallback_spec_from_prompt(prompt)
    prefix = "dry_run " if ctx.dry_run else ""
    return f"{prefix}yby_machine hook: {spec.title} ({spec.name})"


def _path_allowed(path: Path, roots: Sequence[Path]) -> bool:
    resolved = path.resolve()
    for root in roots:
        try:
            resolved.relative_to(root.expanduser().resolve())
            return True
        except ValueError:
            continue
    return False


def _run(ctx: FastPathContext, argv: Sequence[str]) -> str:
    if ctx.runner is not None:
        return ctx.runner(argv)
    completed = subprocess.run(
        list(argv),
        check=False,
        capture_output=True,
        text=True,
        timeout=2,
    )
    return (completed.stdout or completed.stderr or "").strip()


def _spawn(argv: Sequence[str]) -> None:
    subprocess.Popen(
        list(argv),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def _compile(*phrases: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(p, re.IGNORECASE) for p in phrases)


DEFAULT_INTENTS: tuple[Intent, ...] = (
    Intent(
        "time",
        _compile(
            r"^(?:que horas(?: são| sao)?|hora atual|what time(?: is it)?|current time)\??$",
        ),
        _handle_time,
    ),
    Intent(
        "date",
        _compile(
            r"^(?:que dia(?: é| e)?(?: hoje)?|data de hoje|data atual|today'?s date|current date)\??$",
        ),
        _handle_date,
    ),
    Intent(
        "datetime",
        _compile(
            r"^(?:data e hora|date and time|agora)\??$",
        ),
        _handle_datetime,
    ),
    Intent(
        "status",
        _compile(
            r"^(?:status(?: do sistema| da maquina| da máquina)?|"
            r"uso de (?:cpu|ram|gpu)|cpu|ram|gpu|"
            r"system status|cpu status|memory status)\??$",
        ),
        _handle_status,
    ),
    Intent(
        "volume",
        _compile(
            r"^(?:volume|som)\s+(up|down|mute|aumentar|diminuir|mudo|status)$",
            r"^(aumentar|diminuir)(?: o)? volume$",
            r"^(mute|mudo)$",
        ),
        _handle_volume,
    ),
    Intent(
        "media",
        _compile(
            r"^(?:m[ií]dia|media)\s+(play|pause|pausa|next|pr[oó]xima|previous|anterior)$",
            r"^(play|pause|pausa)$",
        ),
        _handle_media,
    ),
    Intent(
        "open",
        _compile(
            r"^(?:abrir|abre|open)\s+(.+)$",
        ),
        _handle_open,
    ),
    Intent(
        "yby_machine",
        _compile(
            r"^(?:yby\s+)?machine\s+(.+)$",
            r"^gerar(?: um)? app(?: pwa)?\s+(.+)$",
        ),
        _handle_machine,
    ),
)
