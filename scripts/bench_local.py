#!/usr/bin/env python3
"""Benchmark local do YBY SEED no PC Hub (baseline antes de qualquer troca de runtime).

Mede o `yby ask`, o recall semântico, a concorrência de dois pedidos e as avaliações
(`make test-eval`, `make test-rag`) contra o Ollama local. Só stdlib, só loopback
(D3/D12): força `YBY_CLOUD_MODE=local_only`, não baixa nem instala modelo e não
registra variáveis de ambiente nem conteúdo de vault.

Uso (na raiz do repositório):

    python scripts/bench_local.py --out docs/benchmarks/baseline-pc-hub-<sha7>.json

Parecer: `BASELINE_ESTABLISHED` (exit 0) quando os 5 cenários passam; caso contrário
`BASELINE_BLOCKED` (exit 2) com a justificativa no relatório.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.engine.config import DEFAULT_LOCAL_MODEL, DEFAULT_OLLAMA_BASE_URL  # noqa: E402
from src.engine.hybrid import SYSTEM_PROMPT  # noqa: E402
from src.engine.providers import build_ollama_generate_payload  # noqa: E402

SCHEMA_VERSION = 1
EMBED_MODEL = "nomic-embed-text"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
DEFAULT_VAULT_SOURCE = ROOT / "tests" / "data" / "rag_vault"

ASK_CURTO_PROMPT = "Em uma frase: o que é uma lista ligada?"
RECALL_QUERY = "Resuma o que sei sobre hardware local"
CONCURRENT_PROMPTS = {
    "A": "Em uma frase: o que é uma pilha?",
    "B": "Em uma frase: o que é uma fila?",
}
# Abaixo de DEFAULT_HEAVY_MIN_CHARS (1200) para o `ask` continuar na rota local.
CONTEXT_CHAR_BUDGET = 900
ABSTAIN_SWEEP = (0.15, 0.20, 0.25, 0.30, 0.35, 0.40)
DEFAULT_ABSTAIN_THRESHOLD = 0.25

VERDICT_ESTABLISHED = "BASELINE_ESTABLISHED"
VERDICT_BLOCKED = "BASELINE_BLOCKED"

CLI_TIMEOUT_SECONDS = 600
EVAL_TIMEOUT_SECONDS = 1800
SEMANTIC_FALLBACK_MARKER = "busca semântica indisponível"


class BenchError(RuntimeError):
    """Falha de medição com mensagem segura para o relatório."""


@dataclass(frozen=True)
class CommandResult:
    elapsed_ms: float
    returncode: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class GenerateStats:
    total_ms: float
    ttft_ms: float | None
    tokens: int
    tokens_per_sec: float | None
    prompt_tokens: int | None


def assert_loopback(base_url: str) -> str:
    """Garante que o Ollama alvo é local (D3/D12)."""

    host = urlparse(base_url).hostname
    if host not in LOOPBACK_HOSTS:
        raise BenchError(f"URL do Ollama fora do loopback não permitida (D3/D12): {host!r}")
    return base_url.rstrip("/")


class OllamaHttp:
    """Cliente mínimo (urllib) do Ollama local: tags, versão, unload e geração com stream."""

    def __init__(self, base_url: str, *, timeout: float = 300.0) -> None:
        self.base_url = assert_loopback(base_url)
        self.timeout = timeout

    def _get_json(self, path: str, *, timeout: float) -> Any:
        with urllib.request.urlopen(f"{self.base_url}{path}", timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def tags(self, *, timeout: float = 5.0) -> Any:
        return self._get_json("/api/tags", timeout=timeout)

    def version(self) -> str | None:
        try:
            payload = self._get_json("/api/version", timeout=5.0)
        except (OSError, ValueError):
            return None
        value = payload.get("version") if isinstance(payload, dict) else None
        return str(value) if value else None

    def _post(self, payload: dict[str, Any]) -> urllib.request.Request:
        return urllib.request.Request(
            f"{self.base_url}/api/generate",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

    def unload(self, model: str) -> None:
        """Descarrega o modelo da memória (`keep_alive: 0`) para medir a partida a frio."""

        request = self._post({"model": model, "keep_alive": 0})
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            response.read()

    def stream_generate(self, model: str, prompt: str) -> GenerateStats:
        """Gera com o mesmo corpo do YBY (`build_ollama_generate_payload`), em stream."""

        payload = build_ollama_generate_payload(prompt, model=model, system=SYSTEM_PROMPT)
        payload["stream"] = True
        request = self._post(payload)
        started = time.perf_counter()
        ttft_ms: float | None = None
        final: dict[str, Any] = {}
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            for raw_line in response:
                line = raw_line.strip()
                if not line:
                    continue
                chunk = json.loads(line)
                if "error" in chunk:
                    raise BenchError(f"Ollama devolveu erro: {str(chunk['error'])[:160]}")
                produced = chunk.get("response") or chunk.get("thinking")
                if ttft_ms is None and produced:
                    ttft_ms = (time.perf_counter() - started) * 1000
                if chunk.get("done"):
                    final = chunk
        total_ms = (time.perf_counter() - started) * 1000
        if not final:
            raise BenchError("stream do Ollama terminou sem o chunk final")
        return generate_stats_from_final(final, total_ms=total_ms, ttft_ms=ttft_ms)


def generate_stats_from_final(
    final: dict[str, Any], *, total_ms: float, ttft_ms: float | None
) -> GenerateStats:
    tokens = int(final.get("eval_count") or 0)
    eval_duration = int(final.get("eval_duration") or 0)
    tokens_per_sec = tokens / (eval_duration / 1e9) if tokens and eval_duration > 0 else None
    prompt_raw = final.get("prompt_eval_count")
    return GenerateStats(
        total_ms=total_ms,
        ttft_ms=ttft_ms,
        tokens=tokens,
        tokens_per_sec=tokens_per_sec,
        prompt_tokens=int(prompt_raw) if prompt_raw is not None else None,
    )


def run_command(
    cmd: Sequence[str], env: dict[str, str], cwd: Path, timeout: float
) -> CommandResult:
    """Executa um comando medindo o relógio de parede."""

    started = time.perf_counter()
    try:
        completed = subprocess.run(
            list(cmd),
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise BenchError(f"timeout de {timeout:g}s em `{' '.join(cmd[:3])}`") from exc
    elapsed_ms = (time.perf_counter() - started) * 1000
    return CommandResult(elapsed_ms, completed.returncode, completed.stdout, completed.stderr)


@dataclass
class BenchContext:
    ollama: Any
    model: str
    embed_model: str
    run: Callable[..., CommandResult]
    runs: int = 3
    unload: bool = True
    vault_source: Path = DEFAULT_VAULT_SOURCE
    calibrate_abstain: bool = False
    python: str = field(default_factory=lambda: sys.executable)
    root: Path = ROOT

    def yby(self, *args: str) -> CommandResult:
        return self.run([self.python, "yby.py", *args], CLI_TIMEOUT_SECONDS)


def median_or_none(values: Sequence[float | int | None]) -> float | None:
    clean = [float(v) for v in values if v is not None]
    return statistics.median(clean) if clean else None


def median_int(values: Sequence[float | int | None]) -> int | None:
    value = median_or_none(values)
    return None if value is None else int(round(value))


def median_float(values: Sequence[float | int | None], digits: int = 2) -> float | None:
    value = median_or_none(values)
    return None if value is None else round(value, digits)


def scenario_entry(
    scenario: str, status: str, notes: str, *, runs: int, model: str | None, **extra: Any
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "scenario": scenario,
        "status": status,
        "runs": runs,
        "median_total_ms": None,
        "median_ttft_ms": None,
        "median_tokens_per_sec": None,
        "tokens_generated": None,
        "model": model,
        "context_tokens": None,
        "notes": notes,
    }
    entry.update(extra)
    return entry


def short_error(text: str, limit: int = 160) -> str:
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return first[:limit]


def require_local_ask(result: CommandResult, label: str) -> None:
    if result.returncode != 0:
        raise BenchError(
            f"{label}: exit {result.returncode}; stderr: {short_error(result.stderr) or 'vazio'}"
        )
    if "modelo: local" not in result.stderr:
        raise BenchError(f"{label}: resposta não veio da rota local (stderr sem 'modelo: local')")


def scenario_ask_curto(ctx: BenchContext) -> dict[str, Any]:
    name = "ask_curto"
    if ctx.unload:
        ctx.ollama.unload(ctx.model)
    totals: list[float] = []
    stats: list[GenerateStats] = []
    for index in range(ctx.runs):
        cli = ctx.yby("ask", "--no-memory", ASK_CURTO_PROMPT)
        require_local_ask(cli, f"ask #{index + 1}")
        totals.append(cli.elapsed_ms)
        stats.append(ctx.ollama.stream_generate(ctx.model, ASK_CURTO_PROMPT))
    prompt_tokens = [s.prompt_tokens for s in stats if s.prompt_tokens is not None]
    notes = (
        "Tempo total medido no CLI `yby ask` (processo completo, cache em memória). "
        "TTFT, tokens e tokens/s vêm de uma chamada direta em stream a /api/generate com o "
        "mesmo corpo e prompt, feita logo depois (modelo já quente). "
        + (
            "Modelo descarregado antes da 1ª rodada (frio). "
            if ctx.unload
            else "Sem descarregar o modelo: a 1ª rodada pode não ser fria. "
        )
        + "context_tokens = prompt_eval_count máximo (inclui o system prompt)."
    )
    return scenario_entry(
        name,
        "ok",
        notes,
        runs=ctx.runs,
        model=ctx.model,
        median_total_ms=median_int(totals),
        median_ttft_ms=median_int([s.ttft_ms for s in stats]),
        median_tokens_per_sec=median_float([s.tokens_per_sec for s in stats]),
        tokens_generated=median_int([s.tokens for s in stats]),
        context_tokens=max(prompt_tokens) if prompt_tokens else None,
        cold_total_ms=int(round(totals[0])) if totals else None,
        totals_ms=[int(round(t)) for t in totals],
    )


def parse_recall_hits(stdout: str) -> list[str]:
    """Extrai nomes das linhas `score nome` do `yby recall`."""

    names: list[str] = []
    for line in stdout.splitlines():
        parts = line.strip().split(maxsplit=1)
        if len(parts) == 2 and re.fullmatch(r"\d+(\.\d+)?", parts[0]):
            names.append(parts[1])
    return names


def find_note_text(vault_dir: Path, name: str) -> str:
    for candidate in (vault_dir / name, vault_dir / f"{name}.md"):
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8", errors="ignore")
    for candidate in vault_dir.rglob("*.md"):
        if candidate.stem == Path(name).stem:
            return candidate.read_text(encoding="utf-8", errors="ignore")
    return ""


def build_context_prompt(
    question: str, notes: Sequence[tuple[str, str]], budget: int = CONTEXT_CHAR_BUDGET
) -> str:
    """Prompt `ask` com trechos das notas em linhas únicas, dentro do limite local."""

    if not notes:
        return question
    per_note = max(budget // len(notes), 1)
    parts = []
    for name, text in notes:
        snippet = " ".join(text.split())[:per_note]
        parts.append(f"[{name}] {snippet}")
    return "Contexto do vault: " + " | ".join(parts) + f"\nPergunta: {question}"


def scenario_ask_com_vault(ctx: BenchContext) -> dict[str, Any]:
    name = "ask_com_contexto_vault"
    if not ctx.vault_source.is_dir():
        raise BenchError("vault de origem inexistente")
    recall_ms: list[float] = []
    ask_ms: list[float] = []
    stats: list[GenerateStats] = []
    hit_counts: list[int] = []
    with tempfile.TemporaryDirectory(prefix="yby_bench_vault_") as tmp:
        vault_dir = Path(tmp) / "vault"
        shutil.copytree(ctx.vault_source, vault_dir, ignore=shutil.ignore_patterns(".*"))
        for index in range(ctx.runs):
            recall = _recall(ctx, vault_dir)
            if recall.returncode != 0:
                raise BenchError(
                    f"recall #{index + 1}: exit {recall.returncode}; "
                    f"stderr: {short_error(recall.stderr) or 'vazio'}"
                )
            if SEMANTIC_FALLBACK_MARKER in recall.stderr:
                raise BenchError(
                    "recall semântico caiu para palavra-chave (embeddings locais indisponíveis)"
                )
            hits = parse_recall_hits(recall.stdout)
            notes = [(hit, find_note_text(vault_dir, hit)) for hit in hits]
            prompt = build_context_prompt(RECALL_QUERY, notes)
            cli = ctx.yby("ask", "--no-memory", prompt)
            require_local_ask(cli, f"ask #{index + 1}")
            recall_ms.append(recall.elapsed_ms)
            ask_ms.append(cli.elapsed_ms)
            hit_counts.append(len(hits))
            stats.append(ctx.ollama.stream_generate(ctx.model, prompt))
    totals = [r + a for r, a in zip(recall_ms, ask_ms, strict=True)]
    prompt_tokens = [s.prompt_tokens for s in stats if s.prompt_tokens is not None]
    notes_text = (
        "Vault sintético isolado em diretório temporário (sem conteúdo de vault pessoal). "
        "O `ask` não injeta contexto sozinho: recall --semantic e ask rodam separados e os "
        "trechos das notas entram no prompt do ask (limite de "
        f"{CONTEXT_CHAR_BUDGET} caracteres para manter a rota local). "
        "Tokens, TTFT e tokens/s vêm de chamada direta em stream com o mesmo prompt."
    )
    return scenario_entry(
        name,
        "ok",
        notes_text,
        runs=ctx.runs,
        model=ctx.model,
        median_total_ms=median_int(totals),
        median_ttft_ms=median_int([s.ttft_ms for s in stats]),
        median_tokens_per_sec=median_float([s.tokens_per_sec for s in stats]),
        tokens_generated=median_int([s.tokens for s in stats]),
        context_tokens=max(prompt_tokens) if prompt_tokens else None,
        median_recall_ms=median_int(recall_ms),
        median_ask_ms=median_int(ask_ms),
        recall_hits=hit_counts,
    )


def _recall(ctx: BenchContext, vault_dir: Path) -> CommandResult:
    return ctx.run(
        [ctx.python, "yby.py", "recall", "--semantic", RECALL_QUERY],
        CLI_TIMEOUT_SECONDS,
        env_extra={"YBY_VAULT_PATH": str(vault_dir)},
    )


def _cli_pair(ctx: BenchContext, *, concurrent: bool) -> tuple[dict[str, CommandResult], float]:
    labels = list(CONCURRENT_PROMPTS)
    started = time.perf_counter()
    results: dict[str, CommandResult] = {}
    if concurrent:
        with ThreadPoolExecutor(max_workers=len(labels)) as pool:
            futures = {
                label: pool.submit(ctx.yby, "ask", "--no-memory", CONCURRENT_PROMPTS[label])
                for label in labels
            }
            results = {label: future.result() for label, future in futures.items()}
    else:
        for label in labels:
            results[label] = ctx.yby("ask", "--no-memory", CONCURRENT_PROMPTS[label])
    wall_ms = (time.perf_counter() - started) * 1000
    for label, result in results.items():
        require_local_ask(result, f"ask {label}")
    return results, wall_ms


def _api_pair(ctx: BenchContext, *, concurrent: bool) -> tuple[dict[str, GenerateStats], float]:
    labels = list(CONCURRENT_PROMPTS)
    started = time.perf_counter()
    if concurrent:
        with ThreadPoolExecutor(max_workers=len(labels)) as pool:
            futures = {
                label: pool.submit(ctx.ollama.stream_generate, ctx.model, CONCURRENT_PROMPTS[label])
                for label in labels
            }
            stats = {label: future.result() for label, future in futures.items()}
    else:
        stats = {
            label: ctx.ollama.stream_generate(ctx.model, CONCURRENT_PROMPTS[label])
            for label in labels
        }
    return stats, (time.perf_counter() - started) * 1000


def _summarize_mode(samples: list[dict[str, Any]]) -> dict[str, Any]:
    labels = list(CONCURRENT_PROMPTS)
    tokens_pair = [sum(s["api"][label].tokens for label in labels) for s in samples]
    throughput = [
        tokens / (s["api_wall_ms"] / 1000)
        for tokens, s in zip(tokens_pair, samples, strict=True)
        if s["api_wall_ms"] > 0
    ]
    return {
        "median_wall_ms_cli": median_int([s["cli_wall_ms"] for s in samples]),
        "median_wall_ms_api": median_int([s["api_wall_ms"] for s in samples]),
        "per_request_total_ms_cli": {
            label: median_int([s["cli"][label].elapsed_ms for s in samples]) for label in labels
        },
        "per_request_tokens_per_sec": {
            label: median_float([s["api"][label].tokens_per_sec for s in samples])
            for label in labels
        },
        "per_request_ttft_ms": {
            label: median_int([s["api"][label].ttft_ms for s in samples]) for label in labels
        },
        "tokens_generated_total": median_int(tokens_pair),
        "throughput_tokens_per_sec": median_float(throughput),
    }


def scenario_concorrencia(ctx: BenchContext) -> dict[str, Any]:
    name = "dois_pedidos_simultaneos"
    ctx.ollama.stream_generate(ctx.model, CONCURRENT_PROMPTS["A"])
    modes: dict[str, list[dict[str, Any]]] = {"sequential": [], "concurrent": []}
    for _ in range(ctx.runs):
        for mode in ("sequential", "concurrent"):
            concurrent = mode == "concurrent"
            cli, cli_wall = _cli_pair(ctx, concurrent=concurrent)
            api, api_wall = _api_pair(ctx, concurrent=concurrent)
            modes[mode].append(
                {"cli": cli, "cli_wall_ms": cli_wall, "api": api, "api_wall_ms": api_wall}
            )
    sequential = _summarize_mode(modes["sequential"])
    concurrent_summary = _summarize_mode(modes["concurrent"])
    seq_wall = sequential["median_wall_ms_cli"]
    con_wall = concurrent_summary["median_wall_ms_cli"]
    seq_tput = sequential["throughput_tokens_per_sec"]
    con_tput = concurrent_summary["throughput_tokens_per_sec"]
    comparison = {
        "wall_speedup_cli_sequential_over_concurrent": (
            round(seq_wall / con_wall, 3) if seq_wall and con_wall else None
        ),
        "throughput_ratio_concurrent_over_sequential": (
            round(con_tput / seq_tput, 3) if seq_tput and con_tput else None
        ),
    }
    per_request = concurrent_summary["per_request_tokens_per_sec"].values()
    return scenario_entry(
        name,
        "ok",
        "Dois `ask` simultâneos (threads) contra os mesmos dois em sequência; modelo aquecido "
        "por uma chamada inicial fora da medição. Tempo de parede vem do CLI; tokens/s e "
        "vazão somada (tokens de A e B / tempo de parede) vêm de chamadas diretas em stream "
        "em paralelo ou em sequência. O ganho depende de OLLAMA_NUM_PARALLEL e da VRAM.",
        runs=ctx.runs,
        model=ctx.model,
        median_total_ms=con_wall,
        median_ttft_ms=median_int(list(concurrent_summary["per_request_ttft_ms"].values())),
        median_tokens_per_sec=median_float(list(per_request)),
        tokens_generated=concurrent_summary["tokens_generated_total"],
        throughput_tokens_per_sec_concurrent=con_tput,
        throughput_tokens_per_sec_sequential=seq_tput,
        concurrent=concurrent_summary,
        sequential=sequential,
        comparison=comparison,
    )


EVAL_BLOCK_RE = re.compile(
    r"=== (Eval Memória \([^)]*\)) ===\s*\n\s*Acurácia geral: ([\d.]+)% \((\d+)/(\d+)\)"
)
HYBRID_TEST_RE = re.compile(
    r"::test_memory_eval_classificador_hibrido_ollama.*?(PASSED|SKIPPED|FAILED|ERROR)", re.DOTALL
)


def parse_memory_eval(output: str) -> dict[str, Any]:
    """Lê o status do teste híbrido e as acurácias impressas por `make test-eval`."""

    match = HYBRID_TEST_RE.search(output)
    result: dict[str, Any] = {
        "hybrid_status": match.group(1) if match else "NOT_FOUND",
        "hybrid_accuracy": None,
        "hybrid_correct": None,
        "heuristic_accuracy": None,
        "heuristic_correct": None,
        "total": None,
    }
    for title, pct, correct, total in EVAL_BLOCK_RE.findall(output):
        key = "hybrid" if "híbrido" in title else "heuristic" if "heurística pura" in title else ""
        if not key:
            continue
        result[f"{key}_accuracy"] = round(float(pct) / 100, 4)
        result[f"{key}_correct"] = int(correct)
        result["total"] = int(total)
    return result


def scenario_eval_hibrido(ctx: BenchContext) -> dict[str, Any]:
    name = "eval_hibrido"
    completed = ctx.run(["make", "test-eval"], EVAL_TIMEOUT_SECONDS)
    parsed = parse_memory_eval(completed.stdout + "\n" + completed.stderr)
    ran = parsed["hybrid_status"] == "PASSED"
    if completed.returncode != 0 or not ran:
        reason = (
            "teste híbrido foi SKIPPED (Ollama ou modelo indisponível)"
            if parsed["hybrid_status"] == "SKIPPED"
            else f"make test-eval: exit {completed.returncode}; "
            f"teste híbrido={parsed['hybrid_status']}"
        )
        return scenario_entry(name, "failed", reason, runs=1, model=ctx.model, metrics=parsed)
    return scenario_entry(
        name,
        "ok",
        "Acurácia do classificador híbrido (heurística + Ollama) registrada separadamente "
        "da heurística pura (referência histórica 92,3%).",
        runs=1,
        model=ctx.model,
        median_total_ms=int(round(completed.elapsed_ms)),
        metrics=parsed,
    )


def run_eval_rag_json(ctx: BenchContext, *, mode: str, threshold: float) -> dict[str, Any]:
    result = ctx.run(
        [
            ctx.python,
            "scripts/eval_rag.py",
            "--mode",
            mode,
            "--format",
            "json",
            "--abstain-threshold",
            str(threshold),
        ],
        EVAL_TIMEOUT_SECONDS,
    )
    if result.returncode != 0:
        raise BenchError(
            f"eval_rag.py: exit {result.returncode}; stderr: {short_error(result.stderr)}"
        )
    try:
        payload = json.loads(result.stdout)
    except ValueError as exc:
        raise BenchError("eval_rag.py não devolveu JSON válido") from exc
    if not isinstance(payload, dict):
        raise BenchError("eval_rag.py devolveu JSON inesperado")
    return payload


def suggest_abstain_threshold(sweep: Sequence[dict[str, Any]]) -> float | None:
    """Melhor limiar por abstain_accuracy, sem piorar recall@k; empate → mais perto do padrão."""

    if not sweep:
        return None
    baseline_recall = max(float(row["recall_at_k"]) for row in sweep)
    eligible = [row for row in sweep if float(row["recall_at_k"]) >= baseline_recall]
    best = max(float(row["abstain_accuracy"]) for row in eligible)
    top = [row for row in eligible if float(row["abstain_accuracy"]) == best]
    chosen = min(top, key=lambda row: abs(float(row["threshold"]) - DEFAULT_ABSTAIN_THRESHOLD))
    return float(chosen["threshold"])


def scenario_eval_rag(ctx: BenchContext) -> dict[str, Any]:
    name = "eval_rag"
    started = time.perf_counter()
    make_result = ctx.run(["make", "test-rag"], EVAL_TIMEOUT_SECONDS)
    payload = run_eval_rag_json(ctx, mode="compare", threshold=DEFAULT_ABSTAIN_THRESHOLD)
    comparison = payload.get("comparison") or {}
    metrics = {
        "k": payload.get("k"),
        "abstain_threshold": payload.get("abstain_threshold"),
        "recall_at_k": payload.get("recall_at_k"),
        "precision_at_k": payload.get("precision_at_k"),
        "mrr_at_k": payload.get("mrr_at_k"),
        "abstain_accuracy": payload.get("abstain_accuracy"),
        "fallback_rate": payload.get("fallback_rate"),
        "semantic_lift_recall_at_k": comparison.get("semantic_lift_recall_at_k"),
        "semantic_lift_mrr_at_k": comparison.get("semantic_lift_mrr_at_k"),
        "mode_counts": payload.get("mode_counts"),
    }
    calibration: dict[str, Any] | None = None
    if ctx.calibrate_abstain:
        sweep = []
        for threshold in ABSTAIN_SWEEP:
            row = run_eval_rag_json(ctx, mode="semantic", threshold=threshold)
            sweep.append(
                {
                    "threshold": threshold,
                    "recall_at_k": row.get("recall_at_k"),
                    "abstain_accuracy": row.get("abstain_accuracy"),
                }
            )
        calibration = {
            "sweep": sweep,
            "suggested_threshold": suggest_abstain_threshold(sweep),
            "applied": False,
        }
    elapsed_ms = int(round((time.perf_counter() - started) * 1000))
    problems = []
    if make_result.returncode != 0:
        problems.append(f"make test-rag: exit {make_result.returncode}")
    fallback = metrics["fallback_rate"]
    if fallback is None or float(fallback) > 0:
        problems.append(
            f"fallback_rate={fallback}: embeddings locais indisponíveis, "
            "semantic_lift não representa o modo semântico"
        )
    abstain = metrics["abstain_accuracy"]
    hint = ""
    if abstain is not None and float(abstain) < 1.0 and calibration is None:
        hint = " abstain_accuracy < 100%: repetir com --calibrate-abstain (apenas sugere)."
    return scenario_entry(
        name,
        "failed" if problems else "ok",
        (
            "; ".join(problems)
            if problems
            else "Vault sintético; modo compare (semantic vs keyword)."
        )
        + hint,
        runs=1,
        model=ctx.embed_model,
        median_total_ms=elapsed_ms,
        metrics=metrics,
        abstain_calibration=calibration,
    )


SCENARIOS: dict[str, tuple[str, Callable[[BenchContext], dict[str, Any]]]] = {
    "1": ("ask_curto", scenario_ask_curto),
    "2": ("ask_com_contexto_vault", scenario_ask_com_vault),
    "3": ("dois_pedidos_simultaneos", scenario_concorrencia),
    "4": ("eval_hibrido", scenario_eval_hibrido),
    "5": ("eval_rag", scenario_eval_rag),
}


def run_scenario(ctx: BenchContext, key: str) -> dict[str, Any]:
    name, func = SCENARIOS[key]
    try:
        return func(ctx)
    except (BenchError, OSError, ValueError, urllib.error.URLError) as exc:
        message = str(exc) or type(exc).__name__
        return scenario_entry(name, "failed", message[:300], runs=ctx.runs, model=ctx.model)


def check_preconditions(ollama: Any, required: Sequence[str]) -> tuple[bool, str]:
    """Ollama ativo e modelos exigidos instalados. Nunca instala nem baixa nada."""

    try:
        payload = ollama.tags()
    except (OSError, ValueError, urllib.error.URLError) as exc:
        return False, f"Ollama inacessível em /api/tags ({type(exc).__name__})"
    models = payload.get("models", []) if isinstance(payload, dict) else []
    installed = {str(m.get("name", "")).strip() for m in models if isinstance(m, dict)}
    missing = [
        model for model in required if model not in installed and f"{model}:latest" not in installed
    ]
    if missing:
        return False, f"modelos ausentes no Ollama: {', '.join(missing)}"
    return True, "Ollama ativo com os modelos exigidos"


def git_info(root: Path = ROOT) -> dict[str, Any]:
    def git(*args: str) -> str | None:
        try:
            done = subprocess.run(
                ["git", *args], cwd=root, capture_output=True, text=True, timeout=10, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        return done.stdout.strip() if done.returncode == 0 else None

    status = git("status", "--porcelain")
    return {
        "sha": git("rev-parse", "HEAD"),
        "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "dirty": None if status is None else bool(status),
    }


def detect_gpu() -> str | None:
    """Nome e VRAM da GPU NVIDIA, se `nvidia-smi` existir."""

    if shutil.which("nvidia-smi") is None:
        return None
    try:
        done = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return short_error(done.stdout) if done.returncode == 0 and done.stdout.strip() else None


def collect_environment(ollama_version: str | None) -> dict[str, Any]:
    """Hardware e versões, sem variáveis de ambiente nem nome de máquina."""

    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "gpu": detect_gpu(),
        "ollama_version": ollama_version,
    }


def decide_verdict(
    scenarios: Sequence[dict[str, Any]], selected: Sequence[str], precondition_error: str | None
) -> tuple[str, str]:
    if precondition_error:
        return VERDICT_BLOCKED, f"pré-condição falhou: {precondition_error}"
    not_selected = sorted(set(SCENARIOS) - set(selected))
    if not_selected:
        return VERDICT_BLOCKED, f"cenários não executados: {', '.join(not_selected)}"
    failed = [s["scenario"] for s in scenarios if s["status"] != "ok"]
    if failed:
        return VERDICT_BLOCKED, f"cenários com falha: {', '.join(failed)}"
    return VERDICT_ESTABLISHED, "5 cenários concluídos"


def build_report(
    ctx: BenchContext,
    selected: Sequence[str],
    *,
    base_url: str,
    git: dict[str, Any],
    now: datetime | None = None,
) -> dict[str, Any]:
    ok, reason = check_preconditions(ctx.ollama, [ctx.model, ctx.embed_model])
    precondition_error = None if ok else reason
    scenarios: list[dict[str, Any]] = []
    for key in selected:
        if ok:
            scenarios.append(run_scenario(ctx, key))
        else:
            name = SCENARIOS[key][0]
            scenarios.append(
                scenario_entry(name, "not_run", f"não executado: {reason}", runs=0, model=ctx.model)
            )
    verdict, verdict_reason = decide_verdict(scenarios, selected, precondition_error)
    version = ctx.ollama.version() if ok and hasattr(ctx.ollama, "version") else None
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": stamp,
        "verdict": verdict,
        "verdict_reason": verdict_reason,
        "baseline": git,
        "constraints": {
            "cloud_mode": "local_only",
            "ollama_base_url": base_url,
            "model": ctx.model,
            "embedding_model": ctx.embed_model,
            "installs_or_downloads": False,
        },
        "environment": collect_environment(version),
        "preconditions": {"ok": ok, "detail": reason},
        "scenarios": scenarios,
    }


def child_env(base_url: str) -> dict[str, str]:
    """Ambiente dos subprocessos: local-only, loopback, cache só em memória.

    O cache de disco do `ask` faria as rodadas 2 e 3 virarem acertos de cache.
    """

    env = dict(os.environ)
    env.update(
        {
            "YBY_CLOUD_MODE": "local_only",
            "YBY_OLLAMA_BASE_URL": base_url,
            "YBY_CACHE_PATH": "memory",
            "PYTHONPATH": str(ROOT),
        }
    )
    return env


def make_runner(base_url: str) -> Callable[..., CommandResult]:
    def runner(
        cmd: Sequence[str], timeout: float, env_extra: dict[str, str] | None = None
    ) -> CommandResult:
        env = child_env(base_url)
        if env_extra:
            env.update(env_extra)
        return run_command(cmd, env, ROOT, timeout)

    return runner


def parse_scenarios(raw: str) -> list[str]:
    keys = [part.strip() for part in raw.split(",") if part.strip()]
    unknown = [key for key in keys if key not in SCENARIOS]
    if not keys or unknown:
        raise argparse.ArgumentTypeError(f"cenários válidos: 1,2,3,4,5 (recebido: {raw!r})")
    return list(dict.fromkeys(keys))


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Benchmark local do YBY SEED (Ollama, sem nuvem, sem dependências novas)."
    )
    parser.add_argument("--out", type=Path, default=None, help="Salva o relatório JSON aqui.")
    parser.add_argument("--runs", type=int, default=3, help="Rodadas por cenário (padrão: 3).")
    parser.add_argument(
        "--scenarios",
        type=parse_scenarios,
        default=list(SCENARIOS),
        help="Lista separada por vírgula (padrão: 1,2,3,4,5).",
    )
    parser.add_argument(
        "--vault",
        type=Path,
        default=DEFAULT_VAULT_SOURCE,
        help="Vault de origem do cenário 2 (copiado para pasta temporária).",
    )
    parser.add_argument(
        "--no-unload",
        action="store_true",
        help="Não descarrega o modelo antes do cenário 1 (a 1ª rodada pode não ser fria).",
    )
    parser.add_argument(
        "--calibrate-abstain",
        action="store_true",
        help="Varre limiares de abstenção no cenário 5 e sugere um (não aplica).",
    )
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs deve ser >= 1")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    base_url = assert_loopback(
        os.environ.get("YBY_OLLAMA_BASE_URL", "").strip() or DEFAULT_OLLAMA_BASE_URL
    )
    model = os.environ.get("YBY_LOCAL_MODEL", "").strip() or DEFAULT_LOCAL_MODEL
    ctx = BenchContext(
        ollama=OllamaHttp(base_url),
        model=model,
        embed_model=EMBED_MODEL,
        run=make_runner(base_url),
        runs=args.runs,
        unload=not args.no_unload,
        vault_source=args.vault,
        calibrate_abstain=args.calibrate_abstain,
    )
    report = build_report(ctx, args.scenarios, base_url=base_url, git=git_info())
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    sys.stdout.write(rendered + "\n")
    return 0 if report["verdict"] == VERDICT_ESTABLISHED else 2


if __name__ == "__main__":
    raise SystemExit(main())
