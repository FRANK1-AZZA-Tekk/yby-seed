"""Avaliação local de recuperação (RAG) do YBY SEED sobre vault sintético.

Zero dependências externas obrigatórias (Python stdlib + `src/memory/vault.py`).
Suporta embeddings locais via Ollama (`nomic-embed-text`) com fallback seguro para
busca por palavra-chave, comparação `semantic` vs `keyword` e exportação text/JSON/CSV.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import io
import json
import shutil
import sys
import tempfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from src.memory.semantic import EmbeddingProvider
from src.memory.vault import Hit, SearchResult, Vault

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET_PATH = ROOT / "evals" / "rag_ptbr.json"
DEFAULT_VAULT_PATH = ROOT / "tests" / "data" / "rag_vault"

VALID_CATEGORIES = frozenset({"direct", "multi_note", "abstain", "semantic"})
VALID_BEHAVIORS = frozenset({"answer", "abstain"})
EvalMode = Literal["semantic", "keyword", "compare"]
OutputFormat = Literal["text", "json", "csv"]


@dataclass(frozen=True)
class RagEvalItem:
    id: str
    category: str
    question: str
    expected_chunks: tuple[str, ...]
    expected_answer: str
    expected_behavior: str


@dataclass(frozen=True)
class ItemEvaluation:
    id: str
    category: str
    expected_behavior: str
    mode: str
    fallback_reason: str | None
    expected_chunks: list[str]
    retrieved_chunks: list[str]
    top_score: float
    recall_at_k: float | None
    precision_at_k: float | None
    mrr_at_k: float | None
    abstain_correct: bool | None


@dataclass(frozen=True)
class RagEvalSummary:
    mode_requested: str
    k: int
    abstain_threshold: float
    total_items: int
    answer_items: int
    abstain_items: int
    recall_at_k: float
    precision_at_k: float
    mrr_at_k: float
    abstain_accuracy: float
    fallback_rate: float
    mode_counts: dict[str, int]
    by_category: dict[str, dict[str, float | int]]
    ragas_requested: bool
    ragas_available: bool
    ragas_note: str | None
    items: list[ItemEvaluation] = field(default_factory=list)
    comparison: dict[str, float] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_dataset(path: Path) -> list[RagEvalItem]:
    """Carrega e valida o dataset JSON de avaliação RAG."""

    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        raise ValueError(f"dataset inválido em {path}: esperado objeto com lista 'items'")

    items: list[RagEvalItem] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(raw["items"]):
        if not isinstance(entry, dict):
            raise ValueError(f"item #{idx} inválido: esperado objeto JSON")
        item_id = str(entry.get("id", "")).strip()
        category = str(entry.get("category", "")).strip()
        question = str(entry.get("question", "")).strip()
        behavior = str(entry.get("expected_behavior", "")).strip()
        expected_answer = str(entry.get("expected_answer", "")).strip()
        chunks_raw = entry.get("expected_chunks")

        if not item_id:
            raise ValueError(f"item #{idx} sem 'id'")
        if item_id in seen_ids:
            raise ValueError(f"id duplicado no dataset: {item_id}")
        seen_ids.add(item_id)

        if category not in VALID_CATEGORIES:
            raise ValueError(f"categoria inválida em {item_id}: {category!r}")
        if not question:
            raise ValueError(f"pergunta vazia em {item_id}")
        if behavior not in VALID_BEHAVIORS:
            raise ValueError(f"expected_behavior inválido em {item_id}: {behavior!r}")
        if not isinstance(chunks_raw, list) or not all(
            isinstance(c, str) and c.strip() for c in chunks_raw
        ):
            raise ValueError(f"expected_chunks inválido em {item_id}")

        chunks = tuple(c.strip() for c in chunks_raw)
        if behavior == "answer" and not chunks:
            raise ValueError(f"item answer sem expected_chunks: {item_id}")
        if behavior == "abstain" and chunks:
            raise ValueError(f"item abstain não deve ter expected_chunks: {item_id}")

        items.append(
            RagEvalItem(
                id=item_id,
                category=category,
                question=question,
                expected_chunks=chunks,
                expected_answer=expected_answer,
                expected_behavior=behavior,
            )
        )

    if not items:
        raise ValueError(f"dataset vazio em {path}")
    return items


def compute_recall_at_k(expected: Sequence[str], retrieved: Sequence[str]) -> float:
    expected_set = set(expected)
    if not expected_set:
        return 1.0
    return len(expected_set & set(retrieved)) / len(expected_set)


def compute_precision_at_k(expected: Sequence[str], retrieved: Sequence[str]) -> float:
    if not retrieved:
        return 0.0
    expected_set = set(expected)
    hits = sum(1 for name in retrieved if name in expected_set)
    return hits / len(retrieved)


def compute_mrr_at_k(expected: Sequence[str], retrieved: Sequence[str]) -> float:
    expected_set = set(expected)
    for rank, name in enumerate(retrieved, start=1):
        if name in expected_set:
            return 1.0 / rank
    return 0.0


def is_abstain_correct(hits: Sequence[Hit], *, abstain_threshold: float) -> bool:
    if not hits:
        return True
    return max(hit.score for hit in hits) < abstain_threshold


def check_ragas_available() -> bool:
    """Verifica disponibilidade opcional do pacote `ragas` sem importá-lo à força."""

    return importlib.util.find_spec("ragas") is not None


def _copy_vault_notes(source_vault: Path, dest_vault: Path) -> int:
    if not source_vault.is_dir():
        raise FileNotFoundError(f"vault sintético não encontrado: {source_vault}")
    copied = 0
    for src in sorted(source_vault.rglob("*.md")):
        if ".yby" in src.parts or not src.is_file():
            continue
        rel = src.relative_to(source_vault)
        target = dest_vault / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        copied += 1
    if copied == 0:
        raise ValueError(f"nenhuma nota .md encontrada em {source_vault}")
    return copied


def _run_single_mode(
    items: Sequence[RagEvalItem],
    vault: Vault,
    *,
    mode: Literal["semantic", "keyword"],
    k: int,
    abstain_threshold: float,
    embedder: EmbeddingProvider | None = None,
) -> list[ItemEvaluation]:
    results: list[ItemEvaluation] = []
    for item in items:
        if mode == "semantic":
            search_res: SearchResult = vault.search_semantic(
                item.question,
                k=k,
                embedder=embedder,
                fallback_to_keyword=True,
            )
            hits = search_res.hits
            effective_mode = search_res.mode
            fallback_reason = search_res.fallback_reason
        else:
            hits = vault.search(item.question, k=k)
            effective_mode = "keyword"
            fallback_reason = None

        retrieved = [hit.name for hit in hits]
        top_score = round(max((hit.score for hit in hits), default=0.0), 4)

        if item.expected_behavior == "answer":
            recall = compute_recall_at_k(item.expected_chunks, retrieved)
            precision = compute_precision_at_k(item.expected_chunks, retrieved)
            mrr = compute_mrr_at_k(item.expected_chunks, retrieved)
            abstain_ok: bool | None = None
        else:
            recall = None
            precision = None
            mrr = None
            abstain_ok = is_abstain_correct(hits, abstain_threshold=abstain_threshold)

        results.append(
            ItemEvaluation(
                id=item.id,
                category=item.category,
                expected_behavior=item.expected_behavior,
                mode=effective_mode,
                fallback_reason=fallback_reason,
                expected_chunks=list(item.expected_chunks),
                retrieved_chunks=retrieved,
                top_score=top_score,
                recall_at_k=round(recall, 4) if recall is not None else None,
                precision_at_k=round(precision, 4) if precision is not None else None,
                mrr_at_k=round(mrr, 4) if mrr is not None else None,
                abstain_correct=abstain_ok,
            )
        )
    return results


def _aggregate_metrics(
    evaluations: Sequence[ItemEvaluation],
    *,
    mode_requested: str,
    k: int,
    abstain_threshold: float,
    ragas_requested: bool,
    comparison: dict[str, float] | None = None,
) -> RagEvalSummary:
    answer_evals = [e for e in evaluations if e.expected_behavior == "answer"]
    abstain_evals = [e for e in evaluations if e.expected_behavior == "abstain"]

    def _mean(values: Sequence[float]) -> float:
        return round(sum(values) / len(values), 4) if values else 0.0

    recall_avg = _mean([e.recall_at_k for e in answer_evals if e.recall_at_k is not None])
    precision_avg = _mean(
        [e.precision_at_k for e in answer_evals if e.precision_at_k is not None]
    )
    mrr_avg = _mean([e.mrr_at_k for e in answer_evals if e.mrr_at_k is not None])
    abstain_acc = _mean(
        [1.0 if e.abstain_correct else 0.0 for e in abstain_evals if e.abstain_correct is not None]
    )

    fallback_count = sum(1 for e in evaluations if e.fallback_reason is not None)
    fallback_rate = round(fallback_count / len(evaluations), 4) if evaluations else 0.0
    mode_counts = dict(sorted(Counter(e.mode for e in evaluations).items()))

    by_category: dict[str, dict[str, float | int]] = {}
    for cat in sorted({e.category for e in evaluations}):
        cat_items = [e for e in evaluations if e.category == cat]
        cat_ans = [e for e in cat_items if e.expected_behavior == "answer"]
        cat_abs = [e for e in cat_items if e.expected_behavior == "abstain"]
        entry: dict[str, float | int] = {"count": len(cat_items)}
        if cat_ans:
            entry["recall_at_k"] = _mean(
                [e.recall_at_k for e in cat_ans if e.recall_at_k is not None]
            )
            entry["precision_at_k"] = _mean(
                [e.precision_at_k for e in cat_ans if e.precision_at_k is not None]
            )
            entry["mrr_at_k"] = _mean([e.mrr_at_k for e in cat_ans if e.mrr_at_k is not None])
        if cat_abs:
            entry["abstain_accuracy"] = _mean(
                [1.0 if e.abstain_correct else 0.0 for e in cat_abs]
            )
        by_category[cat] = entry

    ragas_available = check_ragas_available() if ragas_requested else False
    ragas_note: str | None = None
    if ragas_requested:
        if ragas_available:
            ragas_note = (
                "ragas detectado no ambiente; métricas determinísticas locais concluídas "
                "(métricas LLM-as-judge exigem configuração explícita de modelo local)."
            )
        else:
            ragas_note = (
                "ragas não instalado (dependência opcional omitida do núcleo); "
                "executado apenas o avaliador determinístico local em Python puro."
            )

    return RagEvalSummary(
        mode_requested=mode_requested,
        k=k,
        abstain_threshold=abstain_threshold,
        total_items=len(evaluations),
        answer_items=len(answer_evals),
        abstain_items=len(abstain_evals),
        recall_at_k=recall_avg,
        precision_at_k=precision_avg,
        mrr_at_k=mrr_avg,
        abstain_accuracy=abstain_acc,
        fallback_rate=fallback_rate,
        mode_counts=mode_counts,
        by_category=by_category,
        ragas_requested=ragas_requested,
        ragas_available=ragas_available,
        ragas_note=ragas_note,
        items=list(evaluations),
        comparison=comparison,
    )


def evaluate_rag(
    *,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    vault_path: Path = DEFAULT_VAULT_PATH,
    mode: EvalMode = "semantic",
    k: int = 3,
    abstain_threshold: float = 0.25,
    embedder: EmbeddingProvider | None = None,
    use_ragas: bool = False,
) -> RagEvalSummary:
    """Executa a avaliação RAG sobre uma cópia temporária isolada do vault."""

    if k < 1:
        raise ValueError("k deve ser >= 1")
    if abstain_threshold < 0:
        raise ValueError("abstain_threshold deve ser >= 0")

    items = load_dataset(dataset_path)
    with tempfile.TemporaryDirectory(prefix="yby_rag_eval_") as tmp_dir:
        isolated_vault_root = Path(tmp_dir) / "vault"
        _copy_vault_notes(vault_path, isolated_vault_root)
        vault = Vault(isolated_vault_root)

        if mode == "compare":
            sem_evals = _run_single_mode(
                items,
                vault,
                mode="semantic",
                k=k,
                abstain_threshold=abstain_threshold,
                embedder=embedder,
            )
            kw_evals = _run_single_mode(
                items,
                vault,
                mode="keyword",
                k=k,
                abstain_threshold=abstain_threshold,
            )
            kw_summary = _aggregate_metrics(
                kw_evals,
                mode_requested="keyword",
                k=k,
                abstain_threshold=abstain_threshold,
                ragas_requested=False,
            )
            sem_tmp = _aggregate_metrics(
                sem_evals,
                mode_requested="semantic",
                k=k,
                abstain_threshold=abstain_threshold,
                ragas_requested=False,
            )
            comparison = {
                "keyword_recall_at_k": kw_summary.recall_at_k,
                "semantic_recall_at_k": sem_tmp.recall_at_k,
                "semantic_lift_recall_at_k": round(
                    sem_tmp.recall_at_k - kw_summary.recall_at_k, 4
                ),
                "keyword_mrr_at_k": kw_summary.mrr_at_k,
                "semantic_mrr_at_k": sem_tmp.mrr_at_k,
                "semantic_lift_mrr_at_k": round(sem_tmp.mrr_at_k - kw_summary.mrr_at_k, 4),
                "keyword_abstain_accuracy": kw_summary.abstain_accuracy,
                "semantic_abstain_accuracy": sem_tmp.abstain_accuracy,
            }
            return _aggregate_metrics(
                sem_evals,
                mode_requested="compare",
                k=k,
                abstain_threshold=abstain_threshold,
                ragas_requested=use_ragas,
                comparison=comparison,
            )

        evals = _run_single_mode(
            items,
            vault,
            mode=mode,
            k=k,
            abstain_threshold=abstain_threshold,
            embedder=embedder,
        )
        return _aggregate_metrics(
            evals,
            mode_requested=mode,
            k=k,
            abstain_threshold=abstain_threshold,
            ragas_requested=use_ragas,
        )


def format_report_text(summary: RagEvalSummary) -> str:
    lines = [
        f"=== YBY SEED — Eval RAG (modo={summary.mode_requested}, k={summary.k}) ===",
        f"Itens: {summary.total_items} "
        f"(answer={summary.answer_items}, abstain={summary.abstain_items})",
        f"recall@{summary.k}: {summary.recall_at_k:.1%}",
        f"precision@{summary.k}: {summary.precision_at_k:.1%}",
        f"mrr@{summary.k}: {summary.mrr_at_k:.1%}",
        f"abstain_accuracy (limiar<{summary.abstain_threshold:.2f}): "
        f"{summary.abstain_accuracy:.1%}",
        f"fallback_rate: {summary.fallback_rate:.1%} | modos efetivos: {summary.mode_counts}",
        "Por categoria:",
    ]
    for cat, stats in summary.by_category.items():
        parts = [f"n={stats['count']}"]
        if "recall_at_k" in stats:
            parts.append(f"recall@{summary.k}={float(stats['recall_at_k']):.1%}")
            parts.append(f"precision@{summary.k}={float(stats['precision_at_k']):.1%}")
            parts.append(f"mrr@{summary.k}={float(stats['mrr_at_k']):.1%}")
        if "abstain_accuracy" in stats:
            parts.append(f"abstain={float(stats['abstain_accuracy']):.1%}")
        lines.append(f"  - {cat}: {', '.join(parts)}")

    if summary.comparison is not None:
        comp = summary.comparison
        lines.append("Comparação semantic vs keyword:")
        lines.append(
            f"  - recall@{summary.k}: semantic={comp['semantic_recall_at_k']:.1%} "
            f"vs keyword={comp['keyword_recall_at_k']:.1%} "
            f"(delta={comp['semantic_lift_recall_at_k']:+.1%})"
        )
        lines.append(
            f"  - mrr@{summary.k}: semantic={comp['semantic_mrr_at_k']:.1%} "
            f"vs keyword={comp['keyword_mrr_at_k']:.1%} "
            f"(delta={comp['semantic_lift_mrr_at_k']:+.1%})"
        )

    if summary.ragas_note:
        lines.append(f"RAGAS: {summary.ragas_note}")

    return "\n".join(lines)


def format_report_csv(summary: RagEvalSummary) -> str:
    buf = io.StringIO()
    fieldnames = [
        "id",
        "category",
        "expected_behavior",
        "mode",
        "fallback_reason",
        "top_score",
        "expected_chunks",
        "retrieved_chunks",
        "recall_at_k",
        "precision_at_k",
        "mrr_at_k",
        "abstain_correct",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for item in summary.items:
        writer.writerow(
            {
                "id": item.id,
                "category": item.category,
                "expected_behavior": item.expected_behavior,
                "mode": item.mode,
                "fallback_reason": item.fallback_reason or "",
                "top_score": f"{item.top_score:.4f}",
                "expected_chunks": ";".join(item.expected_chunks),
                "retrieved_chunks": ";".join(item.retrieved_chunks),
                "recall_at_k": "" if item.recall_at_k is None else f"{item.recall_at_k:.4f}",
                "precision_at_k": (
                    "" if item.precision_at_k is None else f"{item.precision_at_k:.4f}"
                ),
                "mrr_at_k": "" if item.mrr_at_k is None else f"{item.mrr_at_k:.4f}",
                "abstain_correct": (
                    "" if item.abstain_correct is None else str(item.abstain_correct).lower()
                ),
            }
        )
    return buf.getvalue()


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Avaliação local de recuperação (RAG) do YBY SEED sobre vault sintético."
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET_PATH,
        help="Caminho do dataset JSON (padrão: evals/rag_ptbr.json).",
    )
    parser.add_argument(
        "--vault",
        type=Path,
        default=DEFAULT_VAULT_PATH,
        help="Caminho do vault sintético de notas .md (padrão: tests/data/rag_vault).",
    )
    parser.add_argument(
        "--mode",
        choices=("semantic", "keyword", "compare"),
        default="semantic",
        help="Modo de busca avaliado (padrão: semantic, com fallback automático para keyword).",
    )
    parser.add_argument(
        "-k",
        "--k",
        type=int,
        default=3,
        help="Número máximo de notas retornadas por consulta (padrão: 3).",
    )
    parser.add_argument(
        "--abstain-threshold",
        type=float,
        default=0.25,
        help="Score abaixo do qual um item 'abstain' é considerado abstinência correta.",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json", "csv"),
        default="text",
        help="Formato de saída do relatório (padrão: text).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Arquivo opcional para salvar o relatório gerado.",
    )
    parser.add_argument(
        "--use-ragas",
        action="store_true",
        help="Ativa verificação opcional do adaptador RAGAS (sem exigir instalação).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    summary = evaluate_rag(
        dataset_path=args.dataset,
        vault_path=args.vault,
        mode=args.mode,
        k=args.k,
        abstain_threshold=args.abstain_threshold,
        use_ragas=args.use_ragas,
    )
    if args.output_format == "json":
        rendered = json.dumps(summary.to_dict(), ensure_ascii=False, indent=2)
    elif args.output_format == "csv":
        rendered = format_report_csv(summary)
    else:
        rendered = format_report_text(summary)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
        if not rendered.endswith("\n"):
            sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
