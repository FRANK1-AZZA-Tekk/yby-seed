# `src/` — layout do pacote

Pacote Python do YBY SEED (`pythonpath = ["."]` no `pyproject.toml`). Entrada CLI: `yby.py` → `src.main`.

## Caminho de produção (v1 / `ask` e amigos)

| Pacote | Papel |
|---|---|
| `engine/` | HybridEngine, roteamento local/nuvem (`routing.py`), cache |
| `safety/` | allowlist + decisão (não executa); política das tools do agente (`agent_policy.py` + `config/agent-policy.yaml`) |
| `actions/` | subprocess após a porta |
| `memory/` | vault Markdown |
| `voice/` | STT/TTS opcional (`listen` / `ask --voice`) |
| `platform/` | hub keepalive (serviço systemd) |
| `evo/` | observabilidade local v0.1 (relatórios; sem aplicar código) |
| `security/ast_guard.py` | guarda de código gerado (legado; fora do `ask`) |
| `main.py` | Click CLI |

## CLIs irmãs (registradas em `src.main`, fora do núcleo `ask`)

Comandos Click irmãos do `ask`/`run`/`gate`/`note`/`recall`/`listen`/`hub`/`route`:

| CLI | Pacote / entrada | Papel |
|---|---|---|
| `assist` | `src/assist` | sessão PT-BR para tools cadastradas do PC (sem nuvem) |
| `painel` | `src/painel` | painel local de consulta (somente leitura, loopback) |
| `sentinel` | `src/sentinel` | sentinela local (coletar → avaliar → notificar) |
| `evo` | `src/evo` | observabilidade local (relatórios; sem aplicar código) |
| `cloud` | `src/engine/cloud_cli` | FinOps local (report / prune) |
| `reminders` | `src/assist/reminders_cli` | entrega de lembretes (once; sem sessão) |
| `machine` | `src/yby_machine` | Spec-First: prompt → YBYSpec → PWA offline |
| `agent` | `src/agent_loop` | loop de agente P0 (opt-in; não altera o `ask`) |

## `src/skills` vs `src/yby/extensions`

| Caminho | Estado | Papel |
|---|---|---|
| `src/skills/` | **congelado** (esqueleto dry-run / SkillManager legado) | CLI dry-run e descoberta antiga; **não** é o contrato novo de plugins |
| `skills/` (raiz) | catálogo Markdown (`*/SKILL.md`) | receitas no disco; defaults apontam para `Path("skills")` |
| `src/yby/extensions/` | **contrato novo** (#228) | `ExtensionRegistry`, manifests (`SkillManifest` / Plugin / Model / Harness), política `offline_safe` — ver [docs/architecture/yby-agent-feed-and-plugins.md](../docs/architecture/yby-agent-feed-and-plugins.md) |

Não misturar: editar skills novas via catálogo + `src/yby/extensions`; não expandir `src/skills/` sem decisão explícita.

## Presente no disco, fora do `ask`

Não apague em massa. Trate como legado / futuro até uma decisão explícita:

| Pasta | Nota |
|---|---|
| `agent_loop/` | loop P0 controlado (`yby agent`); fora do `ask` |
| `yby/` | CognitiveRouter, voz, bridges, cockpit, Agent Feed (`yby/feed`), extensões (`yby/extensions`) — ver [docs/ROUTERS.md](../docs/ROUTERS.md) e [docs/architecture/yby-agent-feed-and-plugins.md](../docs/architecture/yby-agent-feed-and-plugins.md) |
| `yby_scout/` | radar/pesquisa/hardware scout (**não** o repo yby-core) |
| `yby_machine/` | Spec-First: prompt → YBYSpec → PWA (`yby machine`); ver `yby_machine/README.md` |
| `assist/`, `painel/`, `sentinel/` | CLIs irmãs (tabela acima) |
| `agents/` | stubs/agentes antigos (Router, Planning, …); ver `agents/README.md` |
| `core/` | cliente Ollama e helpers usados por agentes, não pelo HybridEngine |
| `rag/` | otimizações RAG; fora do fluxo atual |
| `gateway/` | FastAPI/MQTT; loopback + token se usado |
| `skills/` | pacote Python legado/congelado (ver seção acima); não confundir com `skills/` na raiz |
| `monitoring/`, `evaluation/` | suporte / métricas; não no CLI do v1 |

Detalhe de camadas e outros repos: [docs/REPOS.md](../docs/REPOS.md).

## Consolidação (D7)

Não absorver YBY / yby-core / yby-watch / FRANK neste pacote. Legado em disco permanece marcado **fora do `ask`** até decisão explícita. Mapa: [docs/REPOS.md](../docs/REPOS.md).
