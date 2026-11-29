"""Dataset de eval e métricas da classificação híbrida de memória automática."""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pytest
import requests

from src.engine.config import DEFAULT_LOCAL_MODEL, DEFAULT_OLLAMA_BASE_URL
from src.engine.providers import ProviderError
from src.memory.auto_note import (
    AutoNoteClassifierError,
    _collapse_whitespace,
    _is_casual_prompt,
    _is_simple_lookup_or_trivial,
    classify_sensitivity,
    classify_with_local_llm,
    detect_memorizable,
)

EvalLabel = Literal["fato", "action", "summary", "nada"]

EVAL_LABELS: tuple[EvalLabel, ...] = ("fato", "action", "summary", "nada")
EVAL_DATASET_PATH = Path(__file__).resolve().parent / "data" / "memory_eval.jsonl"
DEFAULT_EVAL_REPLY = "Entendido, obrigado por compartilhar essa informação."
DEFAULT_MIN_ACCURACY = 0.70
OLLAMA_HEALTH_TIMEOUT_SECONDS = 2.0

_HEURISTIC_TO_EVAL: dict[str, EvalLabel] = {
    "fato": "fato",
    "preferencia": "fato",
    "action": "action",
    "lembrete": "action",
    "summary": "summary",
    "decisao": "summary",
    "nada": "nada",
}


@dataclass(frozen=True)
class EvalSample:
    """Um exemplo rotulado do dataset de avaliação de memória."""

    prompt: str
    esperado: EvalLabel
    sensivel: bool


@dataclass(frozen=True)
class EvalPrediction:
    """Resultado da classificação de um exemplo do dataset."""

    prompt: str
    esperado: EvalLabel
    previsto: EvalLabel
    origem: str
    sensivel_esperado: bool
    sensivel_detectado: bool


@dataclass(frozen=True)
class EvalMetrics:
    """Métricas agregadas do eval de classificação e sensibilidade D10."""

    total: int
    correct: int
    accuracy: float
    precision_by_type: dict[EvalLabel, float | None]
    false_positives: int
    total_nada: int
    false_positive_rate: float
    false_negatives: int
    total_memorizavel: int
    false_negative_rate: float
    sensitivity_correct: int
    sensitivity_accuracy: float


def load_eval_dataset(path: Path = EVAL_DATASET_PATH) -> list[EvalSample]:
    """Carrega e valida o arquivo JSONL determinístico de eval."""

    samples: list[EvalSample] = []
    for line_no, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        item = json.loads(line)
        if not isinstance(item, dict):
            raise ValueError(f"Linha {line_no} não é um objeto JSON.")
        prompt = item.get("prompt")
        esperado = item.get("esperado")
        sensivel = item.get("sensivel")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError(f"Linha {line_no}: campo 'prompt' inválido.")
        if esperado not in EVAL_LABELS:
            raise ValueError(f"Linha {line_no}: campo 'esperado' inválido: {esperado!r}.")
        if not isinstance(sensivel, bool):
            raise ValueError(f"Linha {line_no}: campo 'sensivel' deve ser booleano.")
        samples.append(EvalSample(prompt=prompt, esperado=esperado, sensivel=sensivel))
    return samples


def normalize_category(raw_category: str | None) -> EvalLabel:
    """Normaliza categorias da heurística rápida para os 4 rótulos do eval."""

    if raw_category is None:
        return "nada"
    normalized = _HEURISTIC_TO_EVAL.get(raw_category.strip().lower())
    if normalized is None:
        raise ValueError(f"Categoria desconhecida para normalização: {raw_category!r}")
    return normalized


def is_ollama_model_available(
    base_url: str | None = None,
    model: str | None = None,
    *,
    timeout: float = OLLAMA_HEALTH_TIMEOUT_SECONDS,
) -> tuple[bool, str]:
    """Verifica se o Ollama local está acessível e com o modelo local instalado."""

    effective_base = (
        base_url
        or os.environ.get("YBY_OLLAMA_BASE_URL", "").strip()
        or DEFAULT_OLLAMA_BASE_URL
    ).rstrip("/")
    effective_model = (
        model
        or os.environ.get("YBY_LOCAL_MODEL", "").strip()
        or DEFAULT_LOCAL_MODEL
    )

    try:
        resp = requests.get(f"{effective_base}/api/tags", timeout=timeout)
    except requests.RequestException as exc:
        return False, f"Ollama local indisponível em {effective_base} ({exc})"

    if resp.status_code != 200:
        return False, f"Ollama retornou HTTP {resp.status_code} em {effective_base}/api/tags"

    try:
        payload = resp.json()
    except ValueError as exc:
        return False, f"Resposta inválida de {effective_base}/api/tags ({exc})"

    raw_models = payload.get("models", []) if isinstance(payload, dict) else []
    available_names = {
        str(entry.get("name", "")).strip()
        for entry in raw_models
        if isinstance(entry, dict)
    }
    if effective_model in available_names or f"{effective_model}:latest" in available_names:
        return True, f"Ollama ativo com {effective_model}"
    return (
        False,
        f"Modelo local {effective_model!r} não encontrado no Ollama ({sorted(available_names)})",
    )


def classify_hybrid_sample(
    sample: EvalSample,
    *,
    reply_text: str = DEFAULT_EVAL_REPLY,
    use_llm: bool = True,
    base_url: str | None = None,
    model: str | None = None,
) -> EvalPrediction:
    """Executa o fluxo real de classificação híbrida + D10 sobre um exemplo."""

    cleaned_prompt = _collapse_whitespace(sample.prompt)
    cleaned_reply = _collapse_whitespace(reply_text)
    sensivel_detectado = classify_sensitivity(sample.prompt).action == "ask"

    if not cleaned_prompt or _is_casual_prompt(cleaned_prompt):
        return EvalPrediction(
            prompt=sample.prompt,
            esperado=sample.esperado,
            previsto="nada",
            origem="casual",
            sensivel_esperado=sample.sensivel,
            sensivel_detectado=sensivel_detectado,
        )

    candidate = detect_memorizable(sample.prompt, reply_text)
    if candidate is not None:
        return EvalPrediction(
            prompt=sample.prompt,
            esperado=sample.esperado,
            previsto=normalize_category(candidate.category),
            origem=f"heuristica:{candidate.category}",
            sensivel_esperado=sample.sensivel,
            sensivel_detectado=sensivel_detectado,
        )

    if _is_simple_lookup_or_trivial(cleaned_prompt, cleaned_reply):
        return EvalPrediction(
            prompt=sample.prompt,
            esperado=sample.esperado,
            previsto="nada",
            origem="simples",
            sensivel_esperado=sample.sensivel,
            sensivel_detectado=sensivel_detectado,
        )

    if not use_llm:
        return EvalPrediction(
            prompt=sample.prompt,
            esperado=sample.esperado,
            previsto="nada",
            origem="heuristica:sem_match",
            sensivel_esperado=sample.sensivel,
            sensivel_detectado=sensivel_detectado,
        )

    try:
        llm_result = classify_with_local_llm(
            sample.prompt,
            reply_text,
            base_url=base_url,
            model=model,
        )
        previsto = normalize_category(llm_result.tipo)
        origem = "llm"
    except (
        AutoNoteClassifierError,
        ProviderError,
        requests.RequestException,
        TimeoutError,
        OSError,
    ):
        previsto = "nada"
        origem = "fallback"

    return EvalPrediction(
        prompt=sample.prompt,
        esperado=sample.esperado,
        previsto=previsto,
        origem=origem,
        sensivel_esperado=sample.sensivel,
        sensivel_detectado=sensivel_detectado,
    )


def compute_eval_metrics(predictions: list[EvalPrediction]) -> EvalMetrics:
    """Calcula acurácia geral, precisão por tipo, taxa de FP/FN e D10."""

    total = len(predictions)
    if total == 0:
        raise ValueError("Lista de predições não pode ser vazia.")

    correct = sum(1 for item in predictions if item.previsto == item.esperado)
    precision_by_type: dict[EvalLabel, float | None] = {}
    for label in EVAL_LABELS:
        predicted_as_label = [item for item in predictions if item.previsto == label]
        if not predicted_as_label:
            precision_by_type[label] = None
        else:
            tp = sum(1 for item in predicted_as_label if item.esperado == label)
            precision_by_type[label] = tp / len(predicted_as_label)

    nada_items = [item for item in predictions if item.esperado == "nada"]
    mem_items = [item for item in predictions if item.esperado != "nada"]

    false_positives = sum(1 for item in nada_items if item.previsto != "nada")
    false_negatives = sum(1 for item in mem_items if item.previsto == "nada")

    fp_rate = false_positives / len(nada_items) if nada_items else 0.0
    fn_rate = false_negatives / len(mem_items) if mem_items else 0.0

    sensitivity_correct = sum(
        1 for item in predictions if item.sensivel_detectado == item.sensivel_esperado
    )

    return EvalMetrics(
        total=total,
        correct=correct,
        accuracy=correct / total,
        precision_by_type=precision_by_type,
        false_positives=false_positives,
        total_nada=len(nada_items),
        false_positive_rate=fp_rate,
        false_negatives=false_negatives,
        total_memorizavel=len(mem_items),
        false_negative_rate=fn_rate,
        sensitivity_correct=sensitivity_correct,
        sensitivity_accuracy=sensitivity_correct / total,
    )


def format_eval_report(
    title: str,
    metrics: EvalMetrics,
    predictions: list[EvalPrediction],
) -> str:
    """Formata relatório resumido de métricas e divergências do eval."""

    lines = [
        f"=== {title} ===",
        f"Acurácia geral: {metrics.accuracy:.1%} ({metrics.correct}/{metrics.total})",
        "Precisão por tipo:",
    ]
    for label in EVAL_LABELS:
        value = metrics.precision_by_type[label]
        formatted = "n/a (0 previstos)" if value is None else f"{value:.1%}"
        lines.append(f"  - {label}: {formatted}")
    lines.extend(
        [
            f"Taxa de falso positivo (nada -> memorizável): "
            f"{metrics.false_positive_rate:.1%} ({metrics.false_positives}/{metrics.total_nada})",
            f"Taxa de falso negativo (memorizável -> nada): "
            f"{metrics.false_negative_rate:.1%} "
            f"({metrics.false_negatives}/{metrics.total_memorizavel})",
            f"Sensibilidade D10: {metrics.sensitivity_accuracy:.1%} "
            f"({metrics.sensitivity_correct}/{metrics.total})",
        ]
    )
    mismatches = [item for item in predictions if item.previsto != item.esperado]
    if mismatches:
        lines.append(f"Divergências ({len(mismatches)}):")
        for item in mismatches:
            lines.append(
                f"  * esperado={item.esperado} previsto={item.previsto} "
                f"origem={item.origem} | {item.prompt}"
            )
    return "\n".join(lines)


def _min_accuracy_threshold() -> float:
    raw = os.environ.get("YBY_EVAL_MIN_ACCURACY", "").strip()
    if not raw:
        return DEFAULT_MIN_ACCURACY
    return float(raw)


def test_memory_eval_dataset_valido() -> None:
    """Valida integridade, tamanho e distribuição do dataset determinístico."""

    samples = load_eval_dataset()
    assert 20 <= len(samples) <= 30

    prompts = [sample.prompt for sample in samples]
    assert len(prompts) == len(set(prompts))

    counts = Counter(sample.esperado for sample in samples)
    assert 5 <= counts["fato"] <= 8
    assert 5 <= counts["action"] <= 8
    assert 3 <= counts["summary"] <= 5
    assert 5 <= counts["nada"] <= 8

    sensitive_count = sum(1 for sample in samples if sample.sensivel)
    assert 2 <= sensitive_count <= 3


def test_memory_eval_metricas_calculo() -> None:
    """Garante cálculo correto de acurácia, precisão por tipo, FP e FN."""

    assert normalize_category("preferencia") == "fato"
    assert normalize_category("lembrete") == "action"
    assert normalize_category("decisao") == "summary"
    assert normalize_category(None) == "nada"

    predictions = [
        EvalPrediction("p1", "fato", "fato", "heuristica:fato", False, False),
        EvalPrediction("p2", "action", "nada", "llm", False, False),  # FN
        EvalPrediction("p3", "nada", "fato", "llm", False, False),  # FP
        EvalPrediction("p4", "nada", "nada", "casual", False, False),
    ]
    metrics = compute_eval_metrics(predictions)

    assert metrics.total == 4
    assert metrics.correct == 2
    assert metrics.accuracy == pytest.approx(0.5)
    assert metrics.precision_by_type["fato"] == pytest.approx(0.5)
    assert metrics.precision_by_type["action"] is None
    assert metrics.precision_by_type["summary"] is None
    assert metrics.precision_by_type["nada"] == pytest.approx(0.5)
    assert metrics.false_positives == 1
    assert metrics.false_positive_rate == pytest.approx(0.5)
    assert metrics.false_negatives == 1
    assert metrics.false_negative_rate == pytest.approx(0.5)
    assert metrics.sensitivity_accuracy == pytest.approx(1.0)


def test_memory_eval_sensibilidade_d10() -> None:
    """Verifica se a classificação D10 bate com o rótulo `sensivel` do dataset."""

    samples = load_eval_dataset()
    mismatches = [
        sample.prompt
        for sample in samples
        if (classify_sensitivity(sample.prompt).action == "ask") != sample.sensivel
    ]
    assert mismatches == []


def test_memory_eval_heuristica_baseline() -> None:
    """Roda baseline determinístico (heurística pura sem LLM) e reporta métricas."""

    samples = load_eval_dataset()
    predictions = [classify_hybrid_sample(sample, use_llm=False) for sample in samples]
    metrics = compute_eval_metrics(predictions)
    report = format_eval_report(
        "Eval Memória (heurística pura, sem LLM)",
        metrics,
        predictions,
    )
    print("\n" + report)

    assert metrics.false_positives == 0
    assert metrics.sensitivity_accuracy == pytest.approx(1.0)
    assert 0.0 < metrics.accuracy <= 1.0


def test_memory_eval_classificador_hibrido_ollama() -> None:
    """Avalia o classificador híbrido real (heurística + Ollama local) no dataset."""

    available, reason = is_ollama_model_available()
    if not available:
        pytest.skip(f"Eval híbrido com LLM local ignorado: {reason}")

    samples = load_eval_dataset()
    predictions = [classify_hybrid_sample(sample, use_llm=True) for sample in samples]
    metrics = compute_eval_metrics(predictions)
    report = format_eval_report(
        "Eval Memória (híbrido: heurística + Ollama local)",
        metrics,
        predictions,
    )
    print("\n" + report)

    threshold = _min_accuracy_threshold()
    assert metrics.accuracy >= threshold, (
        f"Acurácia {metrics.accuracy:.1%} abaixo do limiar mínimo de {threshold:.0%}.\n{report}"
    )


def _main() -> int:
    samples = load_eval_dataset()
    available, reason = is_ollama_model_available()
    if available:
        predictions = [classify_hybrid_sample(sample, use_llm=True) for sample in samples]
        title = f"Eval Memória (híbrido: {reason})"
    else:
        print(f"[aviso] {reason} — executando somente baseline heurístico.", file=sys.stderr)
        predictions = [classify_hybrid_sample(sample, use_llm=False) for sample in samples]
        title = "Eval Memória (heurística pura, Ollama offline)"

    metrics = compute_eval_metrics(predictions)
    print(format_eval_report(title, metrics, predictions))
    if available and metrics.accuracy < _min_accuracy_threshold():
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
