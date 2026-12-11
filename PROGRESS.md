# PROGRESS — YBY SEED

Estado operacional atual. Histórico de camadas concluídas: [docs/HISTORY.md](docs/HISTORY.md). Sem `CONTRACT.md` / `config/agent/state.json` neste repo ainda.

## Retomada atual

**Atualizado:** 2026-12-11 (Fase 2 auditoria — P0/P1). **HEAD de referência:** branch `chore/audit-fix-organize` (base `main` @ `97b1184`).

| Campo | Estado |
|-------|--------|
| **Tarefa desta linha** | Fase 2: perfil GPU seguro (`YBY_GPU_PROFILE=gtx1650_4gb`), HybridEngine fail-closed, links `PLANEJAMENTO-CUSTOS-IA`. |
| **Branch** | `chore/audit-fix-organize` |
| **Validação local** | `make doctor` / `make lint` / `make test` nesta branch (ver PR). |
| **Resolvido nesta fase** | Default malha/LiteLLM 3B no perfil 1650; FUSION off por padrão; `confirm_fn=None` não auto-aprova nuvem; links mortos de custos apontam para `docs/archive/historical/`. |
| **Pendência real** | Aceite do dono para **Fase 3** (organização: litellm legado, systemd duplo, PROGRESS/PRs stale, docs/REQUIREMENTS, etc.). Merge desta PR só com aprovação. |
| **Próxima sugerida** | Após OK: Fase 3 organização (sem mover pastas destrutivo sem aceite). Smokes Ollama/OpenRouter no PC Hub seguem abaixo. PR #223 (voice/vision) permanece separado. |
*Não é fonte de autorização; regras em `AGENTS.md`.*

## Checklist de aceite do núcleo (consolidado)

**Base documentada:** `main` @ `97b1184` (pós #225 R0). Itens verificados em ondas anteriores; camadas no [índice do histórico](docs/HISTORY.md#índice-de-camadas-sem-seção-própria).

### Verificado (sem provedor real)

| Item | Evidência |
|------|-----------|
| Gates | `make check`: doctor + ruff + pytest — medir no SHA atual; inventário de skips em [ROBUSTNESS-SCAN](docs/ROBUSTNESS-SCAN.md#skips-conhecidos-pytest--rs) |
| CLI offline | `note`/`recall`/`gate`/`run`; `ask` sem Ollama → exit 1 + aviso D12 |
| Motor / HTTP lifecycle | `close()` em ask/listen/agent; #121/#221 |
| Nuvem (código) | FinOps S0–S5; `confirm_fn=None` fail-closed; sem failover Ollama→nuvem / OpenRouter→Grok |
| GPU Hub | `YBY_GPU_PROFILE` default `gtx1650_4gb` (3B; FUSION off) |
| OpenRouter (config) | `.env.example` + `docs/DEV.md` — **sem** chamada real nesta VM |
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
