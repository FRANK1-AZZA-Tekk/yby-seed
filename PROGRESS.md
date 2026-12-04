# PROGRESS — YBY SEED

Estado operacional atual. Histórico de camadas concluídas: [docs/HISTORY.md](docs/HISTORY.md). Sem `CONTRACT.md` / `config/agent/state.json` neste repo ainda.

## Retomada atual

**Atualizado:** 2026-12-04 (H1 housekeeping — pós #221).

| Campo | Estado |
|-------|--------|
| **Tarefa desta linha** | H1: fechar housekeeping #120/#42; alinhar Retomada a `main` @ `a42d03c`; esclarecer R6–R12 **sem** iniciar. |
| **Branch** | `main` @ `a42d03c` (docs desta linha: `cursor/h1-housekeeping-ffaa`) |
| **Validação local** | `ruff` limpo; `pytest` **1411 passed**, 3 skipped (VM pós-#221). |
| **Pendência real** | Fechamento humano de #120/#42 no GitHub (agente: 403 em comentário/close); smokes Ollama/OpenRouter no **PC Hub** (H2). |
| **Próxima sugerida** | H2 smokes PC Hub → H3 robustez PR-4…PR-7 → H4 security path (ficha). R6–R12 só com aceite **por item**. |
*Não é fonte de autorização; regras em `AGENTS.md`.*

### Housekeeping (esta onda)

| Item | Estado |
|------|--------|
| #221 / #121 `close()` CLI | Mergeado em `main` @ `a42d03c` |
| #120 A01+A02 | Validação local **PASS** em `a42d03c` (A01/A02 já ancestrais de main; cherry-pick N/A). Issue: fechar com comentário preparado. |
| #42 FinOps | Código S0–S5 em `main` ([CLOUD_USAGE_SPEC](docs/CLOUD_USAGE_SPEC.md)); opcional `prompt_hash` fora do escopo. Issue: fechar housekeeping. |
| R6–R12 | Esclarecidos abaixo — **não iniciados** nesta onda |

---

## R6–R12 — status e ordem (não executar sem aceite)

Origem: auditoria cross-repo (canvas). **Não** há spec numerada canônica em `docs/`; esta tabela é o esclarecimento operacional. Backlog formal de robustez no seed: [ROBUSTNESS-SCAN](docs/ROBUSTNESS-SCAN.md) PR-4…PR-7 (ondas H3).

| ID | Título | Repo SoT | Status @ H1 | Ordem se autorizado |
|----|--------|----------|-------------|---------------------|
| **R6** | Mapa canônico de routing (`ask` SoT vs malha D15) | yby-seed (`src/README`, `docs/DEV`, `LAYER_ADMISSION`) | **Pendente** — dual-path documentado, tabela SoT incompleta | 1º entre R restantes (baixo risco, só docs) |
| **R7** | Renome/disclaimer glass → contracts/sim | yby-seed | **Pendente** — disclaimer existe; rename amplo arriscado | Só com aceite explícito |
| **R8** | Portas Compose vs app + `mqtt_http_url` | yby-core (compose canônico) + refs seed | **Pendente** / parcial fora do seed | Aceite no core; seed só links |
| **R9** | Reclassificar risco LOW com side-effects (HITL) | yby-core | **Pendente** | Aceite no core |
| **R10** | Defaults `accent_color` → U0 (compat legado) | yby-seed (+ contratos) | **Feito** na consolidação (#220) — default U0; legado `#00FF66` na leitura | — |
| **R11** | Sync tokens docs↔SPA (sem Style Dictionary) | yby-seed (`scripts/`, `docs/ui`, `ui/cockpit`) | **Pendente** | P2; após R6 se ainda necessário |
| **R12** | Alias/rename `yby_core` → scout/ext | yby-seed | **Feito** como `yby_scout` (#220) — sem colisão com repo core | — |

**Regra:** nenhum R6–R12 inicia sem frase explícita de autorização por item. H1 **não** executa nenhum.

---

## Checklist de aceite do núcleo (consolidado)

**Base documentada:** `main` @ `a42d03c` (pós #221). Itens verificados em ondas anteriores; camadas no [índice do histórico](docs/HISTORY.md#índice-de-camadas-sem-seção-própria).

### Verificado (sem provedor real)

| Item | Evidência |
|------|-----------|
| Gates | `ruff` + `pytest` (VM pós-#221: **1411 passed**, 3 skipped — assist_voice / Ollama off / Pillow) |
| CLI offline | `note`/`recall`/`gate`/`run`; `ask` sem Ollama → exit 1 + aviso D12 |
| Motor / HTTP lifecycle | `close()` em ask/listen/agent; #121 preserva `SystemExit`/`KeyboardInterrupt` |
| Nuvem (código) | FinOps S0–S5 (#42 stack); `max_tokens`; confirm TTY; sem failover Ollama→nuvem / OpenRouter→Grok |
| OpenRouter (config) | `.env.example` + `docs/DEV.md` — **sem** chamada real nesta VM |
| Núcleo **não** fechado | Dois smokes no PC abaixo (**H2**) |

### Pendente — smoke 1: Ollama (PC) — H2

| | |
|---|---|
| Onde | PC Hub (não VM Cursor) |
| Pré-requisitos | `make setup`; `make check`; Ollama ativo; `ollama pull qwen2.5-coder:3b` |
| Comando | `python yby.py ask "Em uma frase: o que é uma lista ligada?"` |
| Aceite | `exit 0`; stderr `modelo: local qwen2.5-coder:3b` (ou `YBY_LOCAL_MODEL`); resposta em stdout |
| Rejeitar como aceite | Falha D12 / `provider none` — comportamento esperado **sem** Ollama, já validado na VM |

### Pendente — smoke 2: OpenRouter (PC; aprovação humana) — H2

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
