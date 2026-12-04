# PROGRESS — YBY SEED

Estado operacional atual. Histórico de camadas concluídas: [docs/HISTORY.md](docs/HISTORY.md). Sem `CONTRACT.md` / `config/agent/state.json` neste repo ainda.

## Retomada atual

**Atualizado:** 2026-12-04 (consolidação ecossistema P0–P2).

| Campo | Estado |
|-------|--------|
| **Tarefa desta linha** | Consolidação mínima: SoT MQTT, rename `yby_scout`, accent U0, ROUTERS + gate tokens. |
| **Branch** | `cursor/ecosystem-consolidate-ffaa` |
| **Validação local** | `ruff` OK; pytest suite completa (após fastapi pin env); `scripts/check_u0_tokens.py` CSS OK. |
| **Pendência real** | Merge PRs por repo (core/seed/local/YBY); R6–R12 só com aceite por item. |
| **Próxima sugerida** | Após merge: sync CI watch `YBY_HEX_*` quando clone no workspace. |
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
