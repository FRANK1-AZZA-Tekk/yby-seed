# Notas por pilar — YBY SEED (v1)

Snapshot de análise em **2026-11-11** (owner Alisson), com **frescor de status em 2026-03-26** na triagem Function over Form. Decisões vigentes: [DECISIONS.md](../DECISIONS.md) (D1–D15).

## Readiness geral

| Área | Estado |
|---|---|
| Núcleo CLI (`ask` / `run` / `gate` / `note` / `recall` / `listen`) | **pronto no código** |
| Docs de mapa/dev lean | **parcial** — PR [#37](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/37) |
| Deploy hub sempre ligado (D9) | **parcial no repo** (systemd/scripts/testes); Hub físico pendente — ver [PHASE-P-CHECKLIST](PHASE-P-CHECKLIST.md) |
| Integração entre camadas (`ask`↔memória, `ask`↔ações) | **parcial** — auto-note grava vault; `ask` ainda não lê/injeta vault no prompt; `ask`↔ações permanece proposital |

Ordem sugerida a partir daqui: **(1)** mergear [#37](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/37) → **(2)** Plataforma D9 no hub → **(3)** smoke real Ollama+vault+voz no servidor → **(4)** só então skills/integrações leves.

### Não fazer

- Reabrir absorção cross-repo no seed — conflita com D7 (PR [#35](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/35) **fechado** sem merge).
- Programar features YBY em forks (`langgraph`, `llama.cpp`, …).
- Trazer modelos **7B** (D4 / GTX 1650 4 GB).
- Tratar `src/agents`, `src/rag`, `src/gateway` como caminho do `ask`.
- Confiar em [#28](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/28) (**fechado** sem merge; restos em #100–#102).
- Docker no núcleo (D5); UI / MQTT / LangGraph no v1 imediato.

### PRs (status observado)

| PR | Estado | Nota |
|---|---|---|
| [#36](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/36) Voice | **MERGED** | Whisper + Piper em `main` |
| [#37](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/37) docs org | histórico | verificar se já merged na main |
| [#35](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/35) consolidação | **CLOSED** | fechado sem merge (D7) |
| [#28](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/28) recovery | **CLOSED** | fechado sem merge |
| [#190](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/190) limpeza estrutural | **MERGED** | archive/historical + índices |
| [#191](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/191) rules canônicas | **OPEN** | `yby-seed.mdc` — mergear antes deste doc se ainda aberto |

---

## 1. Purpose — exocórtex pessoal / PC Hub

**Estado:** feito (decisão + escopo).

**Evidência:** D1/D9; README posiciona o seed como hub local-first; mobile/firmware fora (`docs/archive/FORA-DO-V1.md`).

**Funciona:** narrativa e fronteira v1 claras no código ativo (`yby.py` → camadas).

**Lacunas:** `ARCHITECTURE.md` na raiz ainda descreve pipeline RouterAgent (legado); `ROADMAP.md` em `main` ainda lista fases antigas (Qdrant/Postgres) — corrigidos no [#37](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/37).

**Próximos passos:**

1. Mergear [#37](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/37).
2. Manter Purpose como âncora: qualquer feature nova passa no teste “serve o hub no servidor de casa?”.
3. Não reabrir mobile/ESP no seed.

**Deps:** nenhuma de código; guia D1–D15.

---

## 2. Engine — híbrido Ollama / OpenRouter

**Estado:** feito (#30).

**Evidência:** `src/engine/` (`hybrid.py`, `routing.py`, `providers.py`, `config.py`); CLI `yby ask`; testes `tests/test_engine.py`, `tests/test_ask_cli.py`; D3/D4/D12.

**Funciona:** local-first `qwen2.5-coder:3b`; nuvem por `--heavy` / frases / tamanho / complexidade; destino nuvem padrão = **OpenRouter** (`YBY_CLOUD_*` / `OPENROUTER_API_KEY`); se OpenRouter falhar, degrada para local/aviso — **sem** failover automático para Grok; system prompt sem tools/shell.

**Lacunas:** `ask` não lê/injeta vault no prompt nem dispara `actions`; LiteLLM na raiz é legado/opcional (motor fala direto com providers); smoke no hub real ainda depende de Ollama (+ chave OpenRouter só se usar nuvem).

**Próximos passos:**

1. No hub: `ollama pull qwen2.5-coder:3b` + `yby ask` smoke.
2. Preencher `YBY_CLOUD_API_KEY` / `OPENROUTER_API_KEY` só se for usar o caminho nuvem (OpenRouter). Chaves Grok/xAI ficam para evolução futura (#42), sem failover automático.
3. Ajustar limiares `YBY_HEAVY_*` com uso real (não antecipar).
4. Não ligar agents/RAG ao `ask` ainda.

**Deps:** Plataforma (Ollama no ar); nuvem opcional.

---

## 3. Safety — allowlist gate

**Estado:** feito (#31).

**Evidência:** `src/safety/policy.py`; `config/safety-allowlist.txt`; CLI `gate`; D10. Decide `run` / `ask` / `refuse` — **não executa**.

**Funciona:** read-only + git + scripts em pastas do projeto; confirmação s/n; refuse de padrões destrutivos; AST guard paralelo em `src/security/ast_guard.py` (código gerado / agentes).

**Lacunas:** allowlist ainda enxuta; glue de shell (`&&`, `|`) sempre pede confirmação; `ask` não passa pela safety (proposital — não executa shell).

**Próximos passos:**

1. Expandir `[read]` só com comandos realmente usados no hub.
2. Manter `gate` como diagnóstico; execução só via `run`.
3. Revisar `[refuse]` após primeiros usos reais.
4. Não afrouxar confirmação para “conveniência”.

**Deps:** Actions consome a decisão; Engine independente.

---

## 4. Actions — run após o gate

**Estado:** feito (#34).

**Evidência:** `src/actions/runner.py`; CLI `yby run`; testes `tests/test_actions.py`; D10.

**Funciona:** subprocess só após `run` ou `ask`+sim; timeout; `refuse` nunca chega ao shell.

**Lacunas:** sem dry-run de skills no caminho ativo (D6 ainda aspiracional para skills); sem fila/serviço; cwd = raiz do projeto.

**Próximos passos:**

1. Smoke no hub: `yby run "ls"`, `yby run "rm …"` (deve ask/refuse).
2. Documentar timeout padrão (30s) no DEV quando [#37](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/37) mergear.
3. Skills dry-run só depois da plataforma estável.
4. Não deixar o LLM chamar `run` automaticamente.

**Deps:** Safety obrigatória; Purpose (confirmação humana).

---

## 5. Memory — Obsidian + índice + Syncthing

**Estado:** parcial.

**Evidência:** `src/memory/vault.py`, `src/memory/auto_note.py`; CLI `note` / `recall`; D8; `docs/MEMORY.md`. Índice **keyword** em `.yby/index.json`; modo `recall --semantic` via Ollama → `.yby/semantic.sqlite3`. Syncthing **fora** do repo (só sincroniza a pasta).

**Funciona:** CRUD Markdown sob `YBY_VAULT_PATH`; recall keyword (padrão) e `--semantic` local; auto-gravação após `ask`/`listen`/`agent` via `maybe_save_auto_note` (`_run_auto_memory`); path traversal bloqueado.

**Lacunas:** `ask` ainda **não** lê/injeta vault no prompt do motor; Syncthing não configurado no código; vault vazio sem `YBY_VAULT_PATH`.

**Próximos passos:**

1. Definir pasta do vault no hub + Syncthing pasta↔pasta.
2. Smoke `note` / `recall` (e `recall --semantic`) com `YBY_VAULT_PATH`.
3. Só depois (se houver aceite): injetar contexto do vault no prompt do `ask` — lacuna restante; auto-write já existe.
4. Não introduzir Qdrant/Postgres no v1.

**Deps:** Plataforma (pasta + Syncthing); Engine só se/quando integrar recall no prompt.

---

## 6. Voice — Whisper + Piper

**Estado:** feito (#36, merged em `main`).

**Evidência:** `src/voice/` (`session`, `stt`, `tts`, `mic`, `config`); `requirements-voice.txt`; CLI `listen` / `ask --voice`; D11; testes `tests/test_voice.py`.

**Funciona:** push-to-talk (grava até Enter) → STT → HybridEngine → TTS; deps opcionais com degradação clara; Whisper `base` CPU/`int8` por padrão.

**Lacunas:** precisa mic + Piper binário + `YBY_PIPER_MODEL` no hub; sem wake-word / streaming; TTS opcional (pode cair em texto).

**Próximos passos:**

1. Instalar `requirements-voice.txt` + Piper no hub.
2. Smoke `yby listen` com Ollama no ar.
3. Avaliar `YBY_WHISPER_MODEL=small` só se qualidade exigir.
4. Não puxar stack de voz do YBY wearable.

**Deps:** Engine; Plataforma (áudio no servidor).

---

## 7. Platform — servidor doméstico always-on

**Estado:** parcial no repositório (**VALIDADO_REPO**); Hub físico ainda não aceito como Fase P.

**Evidência:** D9; `src/platform`, `scripts/yby-hub.service`, `scripts/install-hub-service.sh`, `docs/PHASE-P-CHECKLIST.md`; hardware em `HARDWARE_SPEC.md` (Ryzen 5 / 16 GB / GTX 1650); `docs/archive/historical/PC_DEPLOYMENT.md` é guia histórico/Docker-heavy — **não** é o caminho lean do núcleo (D5).

**Funciona:** artefatos systemd/hub/backup/loopback no repo + testes VM; núcleo CLI continua sem Docker (D5).

**Lacunas:** execução e aceite no PC Hub físico (reboot, Syncthing real, timer de backup, `ss` em produção) — checkboxes das Fases 1–6 ainda abertos; “P aceito” exige checklist do Hub.

**Próximos passos:**

1. Checklist mínimo no hub: Ubuntu + Ollama + venv + `.env` + vault path.
2. Syncthing da pasta do vault.
3. Instalar/ativar unit systemd no Hub (`install-hub-service.sh`) e validar reboot.
4. Evitar Compose/Qdrant/Postgres nesta fase.

**Deps:** Purpose; desbloqueia smoke real de Engine/Memory/Voice.

---

## Fora do v1 (breve)

| Tema | Estado | Nota |
|---|---|---|
| Interface além da voz | não iniciado | Sem web/TUI no caminho ativo; FRANK UI fora |
| Integrations (gateway/MQTT) | no disco, fora do `ask` | `src/gateway` loopback + token; não expandir agora |
| Agents / RAG stubs | no disco, fora do `ask` | `src/agents`, `src/rag`, `src/core` — não reescrever sem decisão |
| Outros repos | separados | YBY, yby-core, FRANK_* — **não absorver** ([#35](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/35)) |

---

## Incerteza

- Smoke real no hardware do dono (Ollama GPU, mic, Piper, Syncthing) **não** foi executado nesta análise — só leitura de código/docs/PRs.
- Conteúdo exato do [#37](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/37) após rebase com Voice: ROADMAP do branch docs ainda podia dizer Voice “aberto”; em `main` Voice já está merged.
- D7 em `main` e o fechamento de [#35](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/35) confirmam anti-absorção; rules canônicas em [#191](https://github.com/FRANK1-AZZA-Tekk/yby-seed/pull/191).
