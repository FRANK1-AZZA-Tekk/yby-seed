"""Testes offline da Fase 1 — Avaliação de RAG local (`scripts/eval_rag.py`)."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

from scripts import eval_rag
from src.memory.auto_note import classify_sensitivity
from src.memory.semantic import EmbeddingUnavailableError
from src.memory.vault import Hit


class _FakeTopicEmbedder:
    """Embedder determinístico por tópicos (sem rede/Ollama) que entende sinônimos."""

    model = "fake-nomic-eval"

    _TOPICS: tuple[tuple[str, ...], ...] = (
        ("ollama", "qwen2.5", "11434", "d4", "d5", "hardware", "estação", "docker"),
        (
            "d10",
            "human_only",
            "allowlist",
            "shell.exec",
            "secrets.read",
            "apague",
            "perigosos",
            "permissão",
            "sensível",
        ),
        ("obsidian", "yby_vault_path", "syncthing", "index.json", "markdown", "vault"),
        (
            "d12",
            "roteamento",
            "heavy",
            "fallback automático",
            "indisponível",
            "sem resposta",
            "gastos inesperados",
        ),
        ("whisper", "piper", "listen", "voz", "microfone", "fala", "áudio", "audio"),
        ("b1", "vault_note_write", "stderr", "aborted", "completed", "preview", "saída"),
        ("openrouter", "cloudbudget", "cloud_usage", "orçamento", "apis pagas", "auditoria"),
        (
            "nomic-embed-text",
            "semantic",
            "embeddings",
            "sqlite",
            "significado",
            "parágrafos",
            "incremental",
        ),
        (
            "d7",
            "yby-core",
            "qdrant",
            "milvus",
            "repositórios",
            "multi-agente",
            "vários agentes",
            "frameworks",
        ),
    )

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            low = text.casefold()
            vec = [
                float(sum(1 for kw in keywords if kw in low))
                for keywords in self._TOPICS
            ]
            # Dimensão extra de ruído ortogonal para itens fora de domínio (abstain)
            if sum(vec) == 0.0:
                vec.append(1.0)
            else:
                vec.append(0.0)
            vectors.append(vec)
        return vectors


class _OfflineEmbedder:
    model = "fake-nomic-offline"

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise EmbeddingUnavailableError("Ollama local indisponível")


def test_dataset_rag_ptbr_schema_size_categories_and_vault_refs() -> None:
    items = eval_rag.load_dataset(eval_rag.DEFAULT_DATASET_PATH)
    assert 20 <= len(items) <= 30

    categories = {item.category for item in items}
    assert categories == {"direct", "multi_note", "abstain", "semantic"}

    multi_items = [item for item in items if item.category == "multi_note"]
    assert len(multi_items) >= 4
    assert all(len(item.expected_chunks) >= 2 for item in multi_items)

    abstain_items = [item for item in items if item.category == "abstain"]
    assert len(abstain_items) >= 4
    assert all(
        item.expected_behavior == "abstain" and item.expected_chunks == ()
        for item in abstain_items
    )

    available_notes = {
        p.relative_to(eval_rag.DEFAULT_VAULT_PATH).as_posix()
        for p in eval_rag.DEFAULT_VAULT_PATH.rglob("*.md")
        if ".yby" not in p.parts
    }
    assert len(available_notes) >= 8

    for item in items:
        for chunk in item.expected_chunks:
            assert chunk in available_notes, f"{item.id} referencia nota ausente: {chunk}"
        assert classify_sensitivity(item.question).action == "run"
        if item.expected_answer:
            assert classify_sensitivity(item.expected_answer).action == "run"

    for note_path in sorted(eval_rag.DEFAULT_VAULT_PATH.rglob("*.md")):
        body = note_path.read_text(encoding="utf-8")
        assert classify_sensitivity(body).action == "run", f"nota sintética sensível: {note_path}"


def test_load_dataset_rejects_invalid_entries(tmp_path: Path) -> None:
    bad_dup = tmp_path / "dup.json"
    bad_dup.write_text(
        json.dumps(
            {
                "items": [
                    {
                        "id": "x1",
                        "category": "direct",
                        "question": "q1",
                        "expected_chunks": ["a.md"],
                        "expected_behavior": "answer",
                    },
                    {
                        "id": "x1",
                        "category": "direct",
                        "question": "q2",
                        "expected_chunks": ["a.md"],
                        "expected_behavior": "answer",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicado"):
        eval_rag.load_dataset(bad_dup)

    bad_abstain = tmp_path / "abstain.json"
    bad_abstain.write_text(
        json.dumps(
            {
                "items": [
                    {
                        "id": "x2",
                        "category": "abstain",
                        "question": "q",
                        "expected_chunks": ["a.md"],
                        "expected_behavior": "abstain",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="abstain"):
        eval_rag.load_dataset(bad_abstain)


def test_metric_helpers_exact_partial_and_empty() -> None:
    assert eval_rag.compute_recall_at_k(["a.md", "b.md"], ["a.md", "b.md", "c.md"]) == 1.0
    assert eval_rag.compute_recall_at_k(["a.md", "b.md"], ["a.md", "c.md"]) == 0.5
    assert eval_rag.compute_recall_at_k(["a.md"], []) == 0.0

    assert eval_rag.compute_precision_at_k(["a.md", "b.md"], ["a.md", "b.md"]) == 1.0
    assert eval_rag.compute_precision_at_k(["a.md"], ["a.md", "b.md"]) == 0.5
    assert eval_rag.compute_precision_at_k(["a.md"], []) == 0.0

    assert eval_rag.compute_mrr_at_k(["b.md"], ["a.md", "b.md", "c.md"]) == 0.5
    assert eval_rag.compute_mrr_at_k(["a.md"], ["a.md", "b.md"]) == 1.0
    assert eval_rag.compute_mrr_at_k(["z.md"], ["a.md", "b.md"]) == 0.0

    assert eval_rag.is_abstain_correct([], abstain_threshold=0.25) is True
    assert eval_rag.is_abstain_correct([Hit("a.md", 0.12)], abstain_threshold=0.25) is True
    assert eval_rag.is_abstain_correct([Hit("a.md", 0.45)], abstain_threshold=0.25) is False


def test_evaluate_rag_semantic_mode_with_mocked_embedder() -> None:
    summary = eval_rag.evaluate_rag(
        mode="semantic",
        k=3,
        abstain_threshold=0.25,
        embedder=_FakeTopicEmbedder(),
    )

    assert summary.total_items == 24
    assert summary.fallback_rate == 0.0
    assert summary.mode_counts == {"semantic": 24}
    assert summary.recall_at_k >= 0.85
    assert summary.mrr_at_k >= 0.85
    assert summary.abstain_accuracy == 1.0
    assert summary.by_category["semantic"]["recall_at_k"] >= 0.8


def test_evaluate_rag_offline_fallback_to_keyword_without_error() -> None:
    summary = eval_rag.evaluate_rag(
        mode="semantic",
        k=3,
        abstain_threshold=0.25,
        embedder=_OfflineEmbedder(),
    )

    assert summary.total_items == 24
    assert summary.fallback_rate == 1.0
    assert summary.mode_counts == {"keyword": 24}
    assert all(item.fallback_reason for item in summary.items)
    assert summary.by_category["direct"]["recall_at_k"] >= 0.75


def test_evaluate_rag_compare_mode_reports_semantic_lift() -> None:
    summary = eval_rag.evaluate_rag(
        mode="compare",
        k=3,
        abstain_threshold=0.25,
        embedder=_FakeTopicEmbedder(),
    )

    assert summary.comparison is not None
    assert "keyword_recall_at_k" in summary.comparison
    assert "semantic_recall_at_k" in summary.comparison
    assert "semantic_lift_recall_at_k" in summary.comparison
    assert summary.comparison["semantic_recall_at_k"] >= summary.comparison["keyword_recall_at_k"]


def test_source_vault_is_never_mutated_by_eval() -> None:
    assert not (eval_rag.DEFAULT_VAULT_PATH / ".yby").exists()
    eval_rag.evaluate_rag(mode="keyword", k=3)
    assert not (eval_rag.DEFAULT_VAULT_PATH / ".yby").exists()


def test_cli_exports_json_csv_and_handles_optional_ragas_hook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(eval_rag, "check_ragas_available", lambda: False)

    json_out = tmp_path / "report.json"
    rc_json = eval_rag.main(
        ["--mode", "keyword", "--k", "3", "--format", "json", "--use-ragas", "--out", str(json_out)]
    )
    assert rc_json == 0
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert payload["total_items"] == 24
    assert payload["ragas_requested"] is True
    assert payload["ragas_available"] is False
    assert "não instalado" in payload["ragas_note"]

    csv_out = tmp_path / "report.csv"
    rc_csv = eval_rag.main(["--mode", "keyword", "--format", "csv", "--out", str(csv_out)])
    assert rc_csv == 0
    rows = list(csv.DictReader(io.StringIO(csv_out.read_text(encoding="utf-8"))))
    assert len(rows) == 24
    assert {"id", "category", "recall_at_k", "abstain_correct"}.issubset(rows[0].keys())

    monkeypatch.setattr(eval_rag, "check_ragas_available", lambda: True)
    rc_text = eval_rag.main(["--mode", "keyword", "--format", "text", "--use-ragas"])
    assert rc_text == 0
    captured = capsys.readouterr()
    assert "Eval RAG" in captured.out
    assert "ragas detectado" in captured.out
