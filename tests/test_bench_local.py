"""Testes offline do harness `scripts/bench_local.py` (sem Ollama real, sem nuvem)."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Sequence
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from scripts import bench_local
from scripts.bench_local import (
    BenchContext,
    BenchError,
    CommandResult,
    GenerateStats,
    OllamaHttp,
)

MODEL = "qwen2.5-coder:3b"

EVAL_OUTPUT_OK = """\
tests/test_memory_eval.py::test_memory_eval_heuristica_baseline === Eval Memória (heurística pura, sem LLM) ===
Acurácia geral: 92.3% (24/26)
PASSED
tests/test_memory_eval.py::test_memory_eval_classificador_hibrido_ollama === Eval Memória (híbrido: heurística + Ollama local) ===
Acurácia geral: 96.2% (25/26)
PASSED
"""

EVAL_OUTPUT_SKIPPED = """\
tests/test_memory_eval.py::test_memory_eval_heuristica_baseline === Eval Memória (heurística pura, sem LLM) ===
Acurácia geral: 92.3% (24/26)
PASSED
tests/test_memory_eval.py::test_memory_eval_classificador_hibrido_ollama SKIPPED (Ollama off)
"""

RAG_JSON = {
    "k": 3,
    "abstain_threshold": 0.25,
    "recall_at_k": 0.9,
    "precision_at_k": 0.5,
    "mrr_at_k": 0.8,
    "abstain_accuracy": 1.0,
    "fallback_rate": 0.0,
    "mode_counts": {"semantic": 10},
    "comparison": {"semantic_lift_recall_at_k": 0.2, "semantic_lift_mrr_at_k": 0.1},
}


class _FakeOllama:
    def __init__(self, models: Sequence[str] = (MODEL, "nomic-embed-text:latest")) -> None:
        self.models = list(models)
        self.unloaded: list[str] = []
        self.prompts: list[str] = []
        self.down = False

    def tags(self) -> dict:
        if self.down:
            raise OSError("down")
        return {"models": [{"name": name} for name in self.models]}

    def version(self) -> str:
        return "0.0-test"

    def unload(self, model: str) -> None:
        self.unloaded.append(model)

    def stream_generate(self, model: str, prompt: str) -> GenerateStats:
        self.prompts.append(prompt)
        return GenerateStats(
            total_ms=900.0, ttft_ms=120.0, tokens=30, tokens_per_sec=15.0, prompt_tokens=80
        )


class _FakeRunner:
    def __init__(self, *, eval_output: str = EVAL_OUTPUT_OK, rag_fallback: float = 0.0) -> None:
        self.calls: list[list[str]] = []
        self.env_extras: list[dict[str, str] | None] = []
        self.eval_output = eval_output
        self.rag_fallback = rag_fallback

    def __call__(
        self, cmd: Sequence[str], timeout: float, env_extra: dict[str, str] | None = None
    ) -> CommandResult:
        command = list(cmd)
        self.calls.append(command)
        self.env_extras.append(env_extra)
        if command[:2] == ["make", "test-eval"]:
            return CommandResult(4000.0, 0, self.eval_output, "")
        if command[:2] == ["make", "test-rag"]:
            return CommandResult(2000.0, 0, "ok", "")
        if "scripts/eval_rag.py" in command:
            payload = dict(RAG_JSON, fallback_rate=self.rag_fallback)
            return CommandResult(1500.0, 0, json.dumps(payload), "")
        if "recall" in command:
            return CommandResult(250.0, 0, "0.90 hardware-local\n0.50 voz-local\n", "")
        time.sleep(0.005)
        return CommandResult(1000.0, 0, "resposta", "modelo: local qwen2.5-coder:3b (motivo)")


def _ctx(runner: _FakeRunner, ollama: _FakeOllama, tmp_path: Path, **kwargs) -> BenchContext:
    vault = tmp_path / "vault_src"
    vault.mkdir()
    (vault / "hardware-local.md").write_text("# Hardware\n\nGTX 1650 com 4GB.\n", encoding="utf-8")
    (vault / "voz-local.md").write_text("Voz local com Piper.\n", encoding="utf-8")
    return BenchContext(
        ollama=ollama, model=MODEL, embed_model="nomic-embed-text", run=runner,
        vault_source=vault, **kwargs,
    )  # fmt: skip


def _report(ctx: BenchContext, selected: Sequence[str] = ("1", "2", "3", "4", "5")) -> dict:
    return bench_local.build_report(
        ctx, selected, base_url="http://127.0.0.1:11434", git={"sha": "abc", "dirty": False}
    )


def test_medianas_ignoram_none_e_arredondam() -> None:
    assert bench_local.median_int([100.4, None, 300.0, 200.0]) == 200
    assert bench_local.median_float([10.0, 12.0]) == 11.0
    assert bench_local.median_int([None]) is None


def test_assert_loopback_recusa_host_remoto() -> None:
    assert bench_local.assert_loopback("http://127.0.0.1:11434/") == "http://127.0.0.1:11434"
    assert bench_local.assert_loopback("http://localhost:11434") == "http://localhost:11434"
    with pytest.raises(BenchError):
        bench_local.assert_loopback("http://192.168.0.10:11434")
    with pytest.raises(BenchError):
        OllamaHttp("https://example.com")


def test_generate_stats_from_final_calcula_tokens_por_segundo() -> None:
    stats = bench_local.generate_stats_from_final(
        {"eval_count": 50, "eval_duration": 2_000_000_000, "prompt_eval_count": 12},
        total_ms=2500.0,
        ttft_ms=300.0,
    )
    assert stats.tokens == 50
    assert stats.tokens_per_sec == pytest.approx(25.0)
    assert stats.prompt_tokens == 12
    empty = bench_local.generate_stats_from_final({}, total_ms=1.0, ttft_ms=None)
    assert empty.tokens == 0 and empty.tokens_per_sec is None and empty.prompt_tokens is None


def test_preconditions_ollama_fora_do_ar_e_modelo_ausente() -> None:
    down = _FakeOllama()
    down.down = True
    ok, reason = bench_local.check_preconditions(down, [MODEL])
    assert not ok and "inacessível" in reason

    missing = _FakeOllama(models=[MODEL])
    ok, reason = bench_local.check_preconditions(missing, [MODEL, "nomic-embed-text"])
    assert not ok and "nomic-embed-text" in reason

    ok, _ = bench_local.check_preconditions(_FakeOllama(), [MODEL, "nomic-embed-text"])
    assert ok


def test_ollama_fora_do_ar_gera_baseline_blocked_sem_executar_nada(tmp_path: Path) -> None:
    runner = _FakeRunner()
    ollama = _FakeOllama()
    ollama.down = True
    report = _report(_ctx(runner, ollama, tmp_path))

    assert report["verdict"] == "BASELINE_BLOCKED"
    assert "pré-condição" in report["verdict_reason"]
    assert report["constraints"]["installs_or_downloads"] is False
    assert [s["status"] for s in report["scenarios"]] == ["not_run"] * 5
    assert runner.calls == []
    assert ollama.unloaded == []


def test_main_sem_ollama_sai_com_2_e_salva_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("YBY_OLLAMA_BASE_URL", "http://127.0.0.1:9")
    out = tmp_path / "report.json"
    code = bench_local.main(["--out", str(out), "--scenarios", "1"])
    assert code == 2
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["verdict"] == "BASELINE_BLOCKED"
    assert json.loads(capsys.readouterr().out)["verdict"] == "BASELINE_BLOCKED"


def test_main_recusa_url_fora_do_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("YBY_OLLAMA_BASE_URL", "http://10.0.0.5:11434")
    with pytest.raises(BenchError):
        bench_local.main(["--scenarios", "1"])


def test_cinco_cenarios_ok_geram_baseline_established(tmp_path: Path) -> None:
    runner = _FakeRunner()
    ollama = _FakeOllama()
    report = _report(_ctx(runner, ollama, tmp_path))

    assert report["verdict"] == "BASELINE_ESTABLISHED"
    by_name = {s["scenario"]: s for s in report["scenarios"]}
    assert set(by_name) == {
        "ask_curto",
        "ask_com_contexto_vault",
        "dois_pedidos_simultaneos",
        "eval_hibrido",
        "eval_rag",
    }
    assert all(s["status"] == "ok" for s in by_name.values())

    curto = by_name["ask_curto"]
    assert curto["runs"] == 3
    assert curto["median_total_ms"] == 1000
    assert curto["median_ttft_ms"] == 120
    assert curto["median_tokens_per_sec"] == 15.0
    assert curto["tokens_generated"] == 30
    assert curto["context_tokens"] == 80
    assert curto["model"] == MODEL
    assert ollama.unloaded == [MODEL]

    vault = by_name["ask_com_contexto_vault"]
    assert vault["median_recall_ms"] == 250
    assert vault["median_ask_ms"] == 1000
    assert vault["median_total_ms"] == 1250
    assert vault["recall_hits"] == [2, 2, 2]
    assert any("GTX 1650" in prompt for prompt in ollama.prompts)

    conc = by_name["dois_pedidos_simultaneos"]
    assert set(conc["concurrent"]["per_request_tokens_per_sec"]) == {"A", "B"}
    assert conc["concurrent"]["tokens_generated_total"] == 60
    assert conc["comparison"]["wall_speedup_cli_sequential_over_concurrent"] is not None
    assert conc["throughput_tokens_per_sec_sequential"] > 0

    hybrid = by_name["eval_hibrido"]["metrics"]
    assert hybrid["hybrid_accuracy"] == pytest.approx(0.962)
    assert hybrid["heuristic_accuracy"] == pytest.approx(0.923)

    rag = by_name["eval_rag"]["metrics"]
    assert rag["semantic_lift_recall_at_k"] == 0.2
    assert rag["fallback_rate"] == 0.0
    assert by_name["eval_rag"]["abstain_calibration"] is None


def test_vault_de_origem_so_e_lido_via_copia_temporaria(tmp_path: Path) -> None:
    runner = _FakeRunner()
    ctx = _ctx(runner, _FakeOllama(), tmp_path)
    report = _report(ctx, ["2"])
    assert report["scenarios"][0]["status"] == "ok"
    extras = [e for e in runner.env_extras if e]
    assert extras and all(Path(e["YBY_VAULT_PATH"]) != ctx.vault_source for e in extras)


def test_eval_hibrido_skipped_nao_conta_como_passou(tmp_path: Path) -> None:
    runner = _FakeRunner(eval_output=EVAL_OUTPUT_SKIPPED)
    report = _report(_ctx(runner, _FakeOllama(), tmp_path), ["4"])
    entry = report["scenarios"][0]
    assert entry["status"] == "failed"
    assert "SKIPPED" in entry["notes"]
    assert entry["metrics"]["heuristic_accuracy"] == pytest.approx(0.923)
    assert entry["metrics"]["hybrid_accuracy"] is None
    assert report["verdict"] == "BASELINE_BLOCKED"


def test_rag_com_fallback_de_embeddings_falha(tmp_path: Path) -> None:
    runner = _FakeRunner(rag_fallback=1.0)
    report = _report(_ctx(runner, _FakeOllama(), tmp_path), ["5"])
    assert report["scenarios"][0]["status"] == "failed"
    assert "fallback_rate" in report["scenarios"][0]["notes"]


def test_calibracao_de_abstencao_so_sugere(tmp_path: Path) -> None:
    runner = _FakeRunner()
    ctx = _ctx(runner, _FakeOllama(), tmp_path, calibrate_abstain=True)
    report = _report(ctx, ["5"])
    calibration = report["scenarios"][0]["abstain_calibration"]
    assert calibration["applied"] is False
    assert len(calibration["sweep"]) == len(bench_local.ABSTAIN_SWEEP)
    assert calibration["suggested_threshold"] == 0.25


def test_subconjunto_de_cenarios_nao_estabelece_baseline(tmp_path: Path) -> None:
    report = _report(_ctx(_FakeRunner(), _FakeOllama(), tmp_path), ["1"])
    assert report["verdict"] == "BASELINE_BLOCKED"
    assert "cenários não executados" in report["verdict_reason"]


def test_ask_fora_da_rota_local_falha_o_cenario(tmp_path: Path) -> None:
    class _CloudRunner(_FakeRunner):
        def __call__(self, cmd, timeout, env_extra=None):  # type: ignore[override]
            if "ask" in cmd:
                return CommandResult(900.0, 0, "x", "modelo: cloud openrouter (heavy)")
            return super().__call__(cmd, timeout, env_extra)

    report = _report(_ctx(_CloudRunner(), _FakeOllama(), tmp_path), ["1"])
    assert report["scenarios"][0]["status"] == "failed"
    assert "rota local" in report["scenarios"][0]["notes"]


def test_sugestao_de_limiar_prefere_maior_acuracia_e_mais_perto_do_padrao() -> None:
    sweep = [
        {"threshold": 0.15, "recall_at_k": 0.9, "abstain_accuracy": 0.8},
        {"threshold": 0.20, "recall_at_k": 0.9, "abstain_accuracy": 1.0},
        {"threshold": 0.30, "recall_at_k": 0.9, "abstain_accuracy": 1.0},
        {"threshold": 0.40, "recall_at_k": 0.7, "abstain_accuracy": 1.0},
    ]
    assert bench_local.suggest_abstain_threshold(sweep) == 0.20
    assert bench_local.suggest_abstain_threshold([]) is None


def test_parse_recall_hits_e_prompt_de_contexto_cabem_na_rota_local() -> None:
    assert bench_local.parse_recall_hits("0.91 hardware-local\nAviso: x\n0.5 voz\n") == [
        "hardware-local",
        "voz",
    ]
    long_note = "palavra " * 500
    prompt = bench_local.build_context_prompt(
        bench_local.RECALL_QUERY, [("a", long_note), ("b", long_note), ("c", long_note)]
    )
    assert len(prompt) < 1200
    assert prompt.count("\n") < 25
    assert bench_local.build_context_prompt("só pergunta", []) == "só pergunta"


def test_child_env_forca_local_only_e_cache_em_memoria(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("YBY_CLOUD_MODE", "ask")
    env = bench_local.child_env("http://127.0.0.1:11434")
    assert env["YBY_CLOUD_MODE"] == "local_only"
    assert env["YBY_CACHE_PATH"] == "memory"
    assert env["YBY_OLLAMA_BASE_URL"] == "http://127.0.0.1:11434"


def test_relatorio_nao_vaza_variaveis_de_ambiente(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "segredo-nao-deve-aparecer")
    report = _report(_ctx(_FakeRunner(), _FakeOllama(), tmp_path))
    assert "segredo-nao-deve-aparecer" not in json.dumps(report)


class _OllamaStub(BaseHTTPRequestHandler):
    def log_message(self, *args: object) -> None:
        return

    def do_GET(self) -> None:
        body = json.dumps({"models": [{"name": MODEL}], "version": "9.9"}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length))
        self.server.payloads.append(payload)  # type: ignore[attr-defined]
        self.send_response(200)
        self.end_headers()
        if payload.get("keep_alive") == 0:
            self.wfile.write(b'{"done": true}\n')
            return
        chunks = [
            {"response": "Uma ", "done": False},
            {"response": "lista.", "done": False},
            {"done": True, "eval_count": 10, "eval_duration": 500_000_000, "prompt_eval_count": 7},
        ]
        for chunk in chunks:
            self.wfile.write((json.dumps(chunk) + "\n").encode())
            self.wfile.flush()


@pytest.fixture
def ollama_stub():
    server = HTTPServer(("127.0.0.1", 0), _OllamaStub)
    server.payloads = []  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_ollama_http_stream_mede_ttft_tokens_e_usa_payload_do_yby(ollama_stub) -> None:
    client = OllamaHttp(f"http://127.0.0.1:{ollama_stub.server_port}", timeout=10.0)
    assert client.version() == "9.9"
    assert MODEL in {m["name"] for m in client.tags()["models"]}

    client.unload(MODEL)
    stats = client.stream_generate(MODEL, "Em uma frase: x")

    unload, generate = ollama_stub.payloads
    assert unload == {"model": MODEL, "keep_alive": 0}
    assert generate["stream"] is True
    assert generate["model"] == MODEL
    assert generate["options"]["num_ctx"] > 0
    assert stats.tokens == 10
    assert stats.tokens_per_sec == pytest.approx(20.0)
    assert stats.prompt_tokens == 7
    assert stats.ttft_ms is not None and stats.ttft_ms <= stats.total_ms
