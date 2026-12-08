# PROGRESS — YBY SEED

Estado operacional atual. Histórico de camadas concluídas: [docs/HISTORY.md](docs/HISTORY.md). Sem `CONTRACT.md` / `config/agent/state.json` neste repo ainda.

## Retomada atual

**Atualizado:** 2026-12-08 (onda R0 — verdade documental). **HEAD de referência:** `main` @ `a42d03c`.

| Campo | Estado |
|-------|--------|
| **Tarefa desta linha** | R0: alinhar docs à realidade do código (D8 auto-note, vault sem injeção no `ask`, Watch W0, skips, Fase P = VALIDADO_REPO). |
| **Branch** | `cursor/r0-verdade-documental-6366` |
| **Validação local** | Grep de frases proibidas + diff exclusivo de documentação (sem mudança de runtime). |
| **Entrega anterior** | #121 entrou em `main` via [#221](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/221) (`a42d03c`). |
| **Pendência real** | Docs R0 em PR; Fase P no Hub físico ainda pendente (ver [PHASE-P-CHECKLIST](docs/PHASE-P-CHECKLIST.md)). |
| **Próxima sugerida** | Após merge R0: backlog docs/stubs ou R6–R12 com aceite por item; smokes Ollama/OpenRouter no PC Hub. |
*Não é fonte de autorização; regras em `AGENTS.md`.*

## Checklist de aceite do núcleo (consolidado)

**Base documentada:** `main` @ `a42d03c` (PR #221; #121 close() CLI). Itens verificados introduzidos em #123–#127; camadas posteriores no [índice do histórico](docs/HISTORY.md#índice-de-camadas-sem-seção-própria).

### Verificado (sem provedor real)

| Item | Evidência |
|------|-----------|
| Gates | `make check`: doctor + ruff + pytest — **não congelar** contagem de passed/skipped; medir no SHA atual (`make test` / `pytest -rs`) antes de afirmar estado; inventário de skips em [ROBUSTNESS-SCAN](docs/ROBUSTNESS-SCAN.md#skips-conhecidos-pytest--rs) |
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
