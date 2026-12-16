# Auditoria em camadas — yby-seed

## Status em 2026-12-15

Revisão documental sobre o relatório de 2026-04-08 (conteúdo original **não** reescrito abaixo). **HEAD de referência:** `3ae31ed` (`main`, pós #228). Contagem de testes nesta sessão: **1444 passed / 5 skipped**.

| Item | Status |
|---|---|
| D8 / `auto_note` e `confirm_fn` | **RESOLVIDO** |
| `gate` (docs: classifica, não pede s/n) | **tratado neste lote** (Lote A / D1) — docstring de módulo em `src/main.py` residual fora de escopo docs |
| `ast_guard` fora do caminho de produção do `ask` | **tratado neste lote** (Lote A / D2) |
| `PROGRESS.md` retomada pós-#228 | **tratado neste lote** (Lote A / D3) |
| `docs/PERFORMANCE.md` (medições reais) | **tratado neste lote** (Lote A / D4) |

---

**Data:** 2026-04-08  
**HEAD auditado:** `a42d03c` (`main` / branch de auditoria)  
**Tipo:** somente leitura + relatório — **sem** refatoração de produto nesta rodada  
**Constituição:** 1.1.0 (Princípio VI — uma camada por vez)  
**Política:** [LAYER_ADMISSION.md](LAYER_ADMISSION.md), S1–S4

## Baseline de gates (esta VM)

| Gate | Resultado |
|---|---|
| `make doctor` | PASS |
| `make lint` (`ruff check src tests`) | All checks passed |
| `make test` | **1411 passed**, **3 skipped**, 2 warnings (~22s) |

Skips observados nesta corrida (`pytest -rs`; inventário mais amplo que o congelado em [ROBUSTNESS-SCAN.md](ROBUSTNESS-SCAN.md)):

| Área | Motivo |
|---|---|
| `tests/test_assist_voice.py` | desempenho pendente: sem fone/modelo real no PC Hub |
| `tests/test_memory_eval.py` | eval híbrido: Ollama local indisponível nesta VM |
| `tests/vision/test_fusion_client.py` | Pillow ausente (extra vision) |

> Contagem antiga documentada (728 passed / 1 skipped) está **obsoleta**. Atualizar no R0.

Smokes PC Hub (Ollama / OpenRouter) **não** rodados aqui — sem Ollama nesta VM e sem gasto de nuvem (aprovação humana). Continuam pendentes conforme [PROGRESS.md](../PROGRESS.md).

---

## Veredito

O núcleo `ask` / `run` / `gate` / vault / voz / hub está **ativo e coerente com D3/D12** no código. A dívida principal é **falsa confiança documental**: D8 nega auto-notes que o código já faz; CLI expõe irmãos ativos omitidos do diagrama de produção; `ast_guard` aparece no checklist “feito” sem wiring no `ask`; “hub Watch” sobredimensiona o keepalive Ollama.

Nenhuma camada do núcleo é candidata a apagar. Congelar/arquivar aplica-se a legado e a docs enganosos.

```text
yby.py → src/main.py
  ├─ ask / listen / route     → engine (+ auto_note / voice)
  ├─ run / gate               → safety → actions (só run)
  ├─ note / recall            → memory
  ├─ hub                      → platform
  ├─ agent                    → agent_loop (+ agent_policy)
  ├─ machine                  → yby_machine
  └─ evo / cloud / assist / reminders / painel / sentinel  → CLI irmãos (fora do HybridEngine)
```

---

## 1. Matriz por camada

### Bloco A — caminho de produção

| Camada | Estado | Evidência | Gap | Sev. | Rec. |
|---|---|---|---|---|---|
| CLI (`yby.py` → `src/main.py`) | ativa (+ superfície ampla) | Click: `run`, `route`, `ask`, `listen`, `hub`, `gate`, `note`, `agent`, `recall`, `machine` + grupos `evo`/`cloud`/`assist`/`reminders`/`painel`/`sentinel` | [ARCHITECTURE.md](../ARCHITECTURE.md) omite irmãos; README/`gate` dizem que `gate` pede `s/n` — código só classifica | P1 | manter + ficha docs |
| `src/engine` | ativa | `HybridEngine`, `routing.py`, cloud HITL + log, sem fallback local→nuvem / OpenRouter→Grok (#42) | `confirm_fn=None` vira auto-approve no construtor (CLI injeta confirm — footgun para callers) | P2 | manter |
| `src/safety` + allowlist + `agent-policy.yaml` | ativa | `decide`/`confirm`; tools `autonomous`/`manual`/`human_only` | Docs de `gate` inconsistentes | P1 | manter |
| `src/actions` | ativa | `runner.py` só após porta | — | — | manter |
| `src/memory` | ativa (vault/auto_note); Mem0/episódios ambíguos | `vault.py`, `auto_note.py`; `remote_store`/`episode_*` fora do ask | **D8** ainda diz “ask ainda não grava nota sozinho” — falso | P0 | manter; ficha D8; Mem0 congelar |
| `src/security/ast_guard.py` | congelada no path ask | Call sites: `agents/` / sandbox — **não** CLI v1 | Checklist REPOS/ARCHITECTURE lista no caminho de produção | P1 | congelar + corrigir docs |
| `src/voice` | ativa (opcional D11) | `listen` / `ask --voice`; `requirements-voice.txt` | PR-4 robustez ainda pendente | P2 | manter |
| `src/platform` | ativa (keepalive); Fase P Hub físico aberta | `hub.py`, units systemd, scripts; Syncthing/backup fora de `src/platform/` | REPOS “hub Watch”; checklist VALIDADO_REPO vs Hub unchecked | P1 | manter + ficha wording |

### Bloco B — no disco, fora do HybridEngine/`ask`

| Pacote | Estado | CLI | Testes | Rec. |
|---|---|---|---|---|
| `agent_loop` | ativa (fora do ask) | `yby agent` | sim | manter |
| `assist` (+ `reminders`) | ativa | `assist`, `reminders` | sim | manter + ficha LAYER/README |
| `evo` | ativa | `evo` | sim | manter |
| `painel` | ativa | `painel` | sim | manter + ficha LAYER/README |
| `sentinel` | ativa | `sentinel` | sim | manter + ficha LAYER/README |
| `yby_machine` | ativa | `machine` | sim | manter |
| `engine.cloud_cli` | ativa (FinOps) | `cloud` | sim | manter |
| `agents` | congelada | não | smoke “tem classe” | arquivar (candidato) |
| `core` | congelada | não (via agents) | hardening | arquivar c/ agents |
| `rag` | congelada | não | `tests/rag/` | congelar |
| `gateway` | congelada | FastAPI `__main__`, não Click | sim | congelar |
| `yby/` | ambígua (contratos D15/W0) | não no CLI ask | ricos | manter contratos; congelar expansão |
| `yby_scout` | congelada | não | research/routing | congelar |
| `skills` / `skills/` | congelada | Click existe, **não** `add_command` | sim | congelar |
| `vision` | congelada | não | skip Pillow | congelar (PR-4) |
| `iot` | congelada | não | sim | congelar |
| `monitoring` | congelada/arquivável | não | há testes (LAYER stale “sem testes”) | arquivar (candidato) |
| `evaluation` | congelada | não | sim | congelar |
| `router` | congelada | não | muitos | congelar (triplo c/ engine + yby routing) |

**Leitura operacional:** “fora do `ask`” = fora do HybridEngine — **não** significa “não wired”. Vários pacotes são CLI irmãos ativos.

### Bloco C — transversal

| Tema | Achado | Sev. |
|---|---|---|
| D8 vs auto_note | Decisão desatualizada; MEMORY/README corretos | P0 |
| PROGRESS retomada | Ainda aponta #121 pendente; já mergeado como #221 | P1 |
| Contagem testes | 728/1 vs **1411/3** nesta VM | P1 |
| REPOS “hub Watch” | Exagero vs `hub.py` keepalive + W0 docs | P1 |
| Fase P | VALIDADO repo/VM vs checkboxes Hub vazios | P1 |
| ROBUSTNESS PR-4..7 | Pendentes; `docs/PERFORMANCE.md` ausente | P2 |
| D7 | `ask` sem integração Core/Watch/FRANK — ok; mantra Mem0/n8n em rules não é runtime seed | P2 |
| Smokes Hub | Ollama + OpenRouter pendentes no PC | P1 (aceite produto) |

---

## 2. Top gaps no caminho `ask` (P0–P2)

| Pri | Gap | Evidência | Efeito |
|---|---|---|---|
| **P0** | D8 nega auto-notes | `DECISIONS.md` L55 vs `maybe_save_auto_note` em `src/main.py` | Mantenedor / agente assume que `ask` não grava disco |
| **P1** | Inventário CLI ≠ ARCHITECTURE/REPOS | `cli.add_command` L89–94 vs diagrama produção | Superfície real subdocumentada |
| **P1** | `gate` documentado como HITL interativo | README / docstring vs testes (`test_cli_recall_gate_hub_machine`) | Falsa expectativa de confirmação |
| **P1** | `ast_guard` no checklist “feito” do path v1 | REPOS / ARCHITECTURE vs call sites só legado | Falsa confiança de sandbox no `ask` |
| **P1** | Fase P / “hub Watch” / PROGRESS desatualizado | PHASE-P-CHECKLIST + REPOS + PROGRESS | “P feito” / Watch pronto por inferência |
| **P2** | `confirm_fn=None` → auto-approve no engine | `HybridEngine.__init__` | Risco se caller externo omitir confirm |
| **P2** | Robustez PR-4..7 + PERFORMANCE.md | ROBUSTNESS-SCAN | Dívida conhecida, não bloqueia ask offline |
| **P2** | `ask` grava vault mas não lê no prompt | engine sem inject | Lacuna de produto (não bug de D8) |

### S1–S4 (núcleo)

| Regra | Avaliação no path `ask`/`run`/cloud |
|---|---|
| **S1** | Cloud: HITL + TTY. `run` allowlisted sem prompt (D10 by design). Auto-note não sensível grava sem prompt (tensão residual S1 — documentar em D8). |
| **S2** | Cloud: JSONL append-only. Rota **local** sem o mesmo audit trail — gap menor. Fail-closed se log cloud falha (código vigente). |
| **S3** | Sem flash no seed; MVP trava firmware — OK. |
| **S4** | Sanitizer/authz cloud; vault local; sem segredos no repo — OK com ressalvas heurísticas. |

---

## 3. Arquivar / congelar / admitir

| Ação | Alvos | Nota |
|---|---|---|
| **Admitir (ficha LAYER)** | `assist`, `painel`, `sentinel` (já CLI) | Entrar no inventário oficial sem expandir escopo |
| **Manter** | engine, safety, actions, memory(vault), voice, platform, agent_loop, evo, yby_machine, cloud CLI | Núcleo + irmãos estáveis |
| **Congelar** | `ast_guard` (fora ask), `rag`, `gateway`, `vision`, `iot`, `yby_scout`, `skills`, `evaluation`, `router`, Mem0/`episode_*` no seed | Correção/docs/testes só |
| **Arquivar (candidato; precisa aceite dono)** | `src/agents` (+ smoke), `src/core` legado, `monitoring` | Sem delete nesta rodada |
| **Não absorver (D7)** | YBY, yby-core, yby-watch, FRANK_*, forks | Continua tabela REPOS |

---

## 4. Backlog — próximas rodadas (uma camada por vez)

Cada item é ficha mínima de admissão. **Implementação só após aceite explícito do dono.**

### R0 — Verdade documental (recomendada em seguida)

| Campo | Conteúdo |
|---|---|
| **Problema** | D8/`PROGRESS`/`REPOS`/ARCHITECTURE geram falsa confiança. |
| **Escopo mínimo** | Corrigir D8 (auto-notes + índice real keyword/semantic); atualizar Retomada PROGRESS (pós-#221 + baseline 1411/3); atenuar “hub Watch” → contratos W0; alinhar `gate` e tirar `ast_guard` do diagrama de produção; refrescar skips em ROBUSTNESS-SCAN; listar CLI irmãos em `src/README.md` / LAYER. |
| **Fora** | Código de produto; PR-4..7; Hub físico; delete de pacotes. |
| **Aceite** | Grep não encontra “ask ainda não grava”; PROGRESS descreve HEAD atual; REPOS não implica Watch no `ask`; `make check` verde. |

### R1 — Fase P: separar “repo OK” de “Hub OK”

| Campo | Conteúdo |
|---|---|
| **Problema** | Coluna VALIDADO vs checkboxes físicos vazios. |
| **Escopo mínimo** | Legendares (ex. `VALIDADO_REPO`); checklist Hub como único “P aceito”. |
| **Fora** | Instalar Syncthing/reboot no agente. |
| **Aceite** | Leitor não conclui “P feito” só pelo CI. |

### R2 — Aceite Hub (smokes + checklist físico)

| Campo | Conteúdo |
|---|---|
| **Problema** | Ollama/OpenRouter e fases 1–6 P só no PC. |
| **Escopo mínimo** | Executar smokes do PROGRESS + itens reboot/status/ports no Hub; registrar evidência. |
| **Fora** | Features novas; cloud sem HITL. |
| **Aceite** | Critérios PROGRESS + coluna Hub preenchida onde aplicável. |

### R3 — Robustez PR-4 (voice) / decisão vision

| Campo | Conteúdo |
|---|---|
| **Problema** | PR-4 pendente; skip Pillow; voz “feita” no roadmap ≠ scan. |
| **Escopo mínimo** | Auditar `src/voice` **ou** ficha freeze explícita de `vision`. |
| **Fora** | Ligar visão ao `ask`. |
| **Aceite** | PR-4 fechado ou camada marcada congelada. |

### R4 — Congelar/arquivar candidatos

| Campo | Conteúdo |
|---|---|
| **Problema** | Smoke de agents e pacotes mortos inflacionam “verde”. |
| **Escopo mínimo** | Classificar `agents`/`core`/`monitoring`; marcar LAYER; opcional reduzir smoke a import-guard documentado. |
| **Fora** | Apagar sem ficha; merge de outros repos (D7). |
| **Aceite** | Lista dono-aceita; CI não depende de “import = qualidade”. |

### R5 — (depois) `ask` lê vault (opt-in)

| Campo | Conteúdo |
|---|---|
| **Problema** | Grava auto-note mas não injeta contexto. |
| **Escopo mínimo** | Recall opt-in via flag/env; testes offline. |
| **Fora** | Mem0/Qdrant/Core. |
| **Aceite** | Teste com/sem contexto; default não quebra D12/latência. |

**Ordem sugerida:** R0 → R1 → R2 → R3/R4 → R5.

---

## 5. O que esta rodada não fez

- Não alterou código de runtime.
- Não mergeou otimizações R0+.
- Não executou smokes com Ollama/OpenRouter.
- Não apagou pacotes congelados.
- Não tocou yby-core / YBY produto / forks.

---

## Referências

- [ARCHITECTURE.md](../ARCHITECTURE.md), [src/README.md](../src/README.md), [docs/REPOS.md](REPOS.md)
- [DECISIONS.md](../DECISIONS.md) (D3, D7, D8, D9, D10, D12)
- [docs/LAYER_ADMISSION.md](LAYER_ADMISSION.md), [docs/ROBUSTNESS-SCAN.md](ROBUSTNESS-SCAN.md)
- [docs/PHASE-P.md](PHASE-P.md), [docs/PHASE-P-CHECKLIST.md](PHASE-P-CHECKLIST.md)
- [PROGRESS.md](../PROGRESS.md), [ROADMAP.md](../ROADMAP.md)
