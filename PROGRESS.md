# PROGRESS — YBY SEED

Estado operacional atual. Histórico de camadas concluídas: [docs/HISTORY.md](docs/HISTORY.md). Sem `CONTRACT.md` / `config/agent/state.json` neste repo ainda.

## Retomada atual

**Atualizado:** 2026-11-30 (harness de benchmark local; sem Ollama nesta VM, nenhum número medido).

| Campo | Estado |
|-------|--------|
| **Tarefa desta linha** | **Benchmark local no PC Hub** — harness `scripts/bench_local.py` (stdlib, local-only, loopback) + `tests/test_bench_local.py` (offline) + [docs/benchmarks/](docs/benchmarks/README.md). Cenários: `ask` curto, `ask` com recall, dois pedidos simultâneos, `make test-eval`, `make test-rag`. Parecer desta VM: **BASELINE_BLOCKED** (Ollama inacessível, sem GPU; relatório `docs/benchmarks/baseline-blocked-d1371f0.json`). Nenhum modelo baixado, nenhum runtime instalado. Branch `cursor/benchmark-local-harness-9bc7`. |
| **`main` remoto (base)** | `d1371f0468fc935f738aabd62bd39f5d4b2f760f`. |
| **Validação local** | `make doctor` PASS; `make lint` OK; `make test` **1112 passed, 2 skipped**; `tests/test_bench_local.py` 19 passed. Harness executado sem Ollama: exit 2, `BASELINE_BLOCKED`. CI: consultar no SHA final do PR. |
| **WIP / stash** | OID `1688e8117cc7669a54f95c9d38b479c82cdc2dfa` **não existe nesta VM** (`git stash list` vazio); nenhum comando de stash executado. Se existir em outra máquina, segue preservado lá. |
| **Pendência real** | (1) Aceite do núcleo no PC Hub: smokes Ollama e OpenRouter do [checklist](#checklist-de-aceite-do-núcleo-consolidado), não executados nesta VM. (2) Lacunas de cobertura de `src/gateway` e `src/rag` (item A11 de [AUDIT-REPORT.md](docs/AUDIT-REPORT.md)), fora do núcleo. (3) Backlog P0 do [ROADMAP.md](ROADMAP.md) ("loop controlado", "contratos de tools") parece implementado em `src/agent_loop`, mas não foi conferido contra os critérios de aceite. (4) Decisão do dono sobre as recomendações de [LAYER_ADMISSION.md](docs/LAYER_ADMISSION.md#6-classificação-das-camadas-existentes) (congelar/arquivar). (5) Registro persistente de operações e integração no `ToolRegistry`, só junto da primeira tool mutável (ficha própria). (6) Avaliação: modo local real (mesmo conjunto contra Ollama no PC Hub, latência real) exige aprovação; classificar a nova frente `evals/` em LAYER_ADMISSION. |
| **Próxima sugerida** | Rodar `python scripts/bench_local.py --out docs/benchmarks/baseline-pc-hub-<sha7>.json` no PC Hub e então decidir: comparar com oMLX 0.8.4 (exige autorização) ou otimizar o gargalo medido. Demais itens: smokes no PC Hub; canal local de aprovação na CLI; Glass G1b; OpenCode O1 — todas exigem aprovação. |

*Não é fonte de autorização; regras em `AGENTS.md`.*

## Checklist de aceite do núcleo (consolidado)

**Base documentada:** `main` @ `69e841e` (PR #155). Itens verificados introduzidos em #123–#127; camadas posteriores no [índice do histórico](docs/HISTORY.md#índice-de-camadas-sem-seção-própria).

### Verificado (sem provedor real)

| Item | Evidência |
|------|-----------|
| Gates | `make check`: doctor + ruff + pytest (última referência VM: **728 passed**, 1 skipped após #155; ver [ROBUSTNESS-SCAN](docs/ROBUSTNESS-SCAN.md#skips-conhecidos-pytest--rs)) |
| CLI offline | `note`/`recall`/`gate`/`run`; `ask` sem Ollama → exit 1 + aviso D12 (não é aceite Ollama) |
| Motor / HTTP lifecycle | `yby ask` → `HybridEngine.close()` (#125); `yby agent --local` → `OllamaProvider.close()` (#126) |
| Nuvem (código) | `max_tokens` no POST + env `YBY_CLOUD_MAX_OUTPUT_TOKENS` (padrão 512, #127); cache cloud inclui o limite na chave |
| OpenRouter (config) | Template `.env.example` + secção em `docs/DEV.md` — **sem** chamada real neste repositório/VM |
| Núcleo **não** fechado | Dois smokes no PC abaixo |

### Pendente — smoke 1: Ollama (PC)

| | |
|---|---|
| Onde | PC Hub (não VM Cursor) |
| Pré-requisitos | `make setup`; `make check`; Ollama ativo; `ollama pull qwen2.5-coder:3b` |
| Comando | `python yby.py ask "Em uma frase: o que é uma lista ligada?"` |
| Aceite | `exit 0`; stderr `modelo: local qwen2.5-coder:3b` (ou `YBY_LOCAL_MODEL`); resposta em stdout |
| Rejeitar como aceite | Falha D12 / `provider none` — comportamento esperado **sem** Ollama, já validado na VM |

### Pendente — smoke 2: OpenRouter (PC; aprovação humana)

| | |
|---|---|
| Onde | PC Hub; chave só no `.env` local |
| Pré-requisitos | Chave configurada; TTY; `YBY_CLOUD_REQUIRE_CONFIRM=1`; aprovação explícita de gasto |
| Comando | `YBY_CACHE_PATH=memory python yby.py ask --heavy "Responda apenas com a palavra OK."` → confirmar `s` |
| Aceite (CLI) | `exit 0`; `modelo: cloud …` + `heavy_flag`; sem degradação local mascarando o provedor |
| Aceite (log) | JSONL: `cloud_requested` → `cloud_confirmed` → `cloud_completed`; `provider` **openrouter** ou **cloud**, não só `cache` |
| Não confundir | `YBY_CLOUD_MAX_OUTPUT_TOKENS` = teto HTTP; campos `*_tokens_estimate` no JSONL = heurística `len/4`; fatura = painel OpenRouter |
| Corroboração | Atividade no dashboard OpenRouter (sem expor chave ou conteúdo de prompt) |

Roteiro detalhado: `docs/DEV.md` (Smokes de aceite).
