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
| `security/ast_guard.py` | guarda de código gerado |
| `yby_seed/` | Fast Path, scrubber de egresso e pilot AT-SPI (PC Hub) |
| `main.py` | Click CLI |

## Presente no disco, fora do `ask`

Não apague em massa. Trate como legado / futuro até uma decisão explícita:

| Pasta | Nota |
|---|---|
| `agent_loop/` | loop P0 controlado (`yby agent`); fora do `ask` |
| `yby/` | CognitiveRouter, voz, bridges, cockpit, Agent Feed (`yby/feed`), extensões (`yby/extensions`) — ver [docs/ROUTERS.md](../docs/ROUTERS.md) e [docs/architecture/yby-agent-feed-and-plugins.md](../docs/architecture/yby-agent-feed-and-plugins.md) |
| `yby_scout/` | radar/pesquisa/hardware scout (**não** o repo yby-core) |
| `yby_machine/` | Spec-First: prompt → YBYSpec → PWA (`yby machine`); ver `yby_machine/README.md` |
| `agents/` | stubs/agentes antigos (Router, Planning, …); ver `agents/README.md` |
| `core/` | cliente Ollama e helpers usados por agentes, não pelo HybridEngine |
| `rag/` | otimizações RAG; fora do fluxo atual |
| `gateway/` | FastAPI/MQTT; loopback + token se usado |
| `skills/`, `monitoring/`, `evaluation/` | suporte / métricas; não no CLI do v1 |

Detalhe de camadas e outros repos: [docs/REPOS.md](../docs/REPOS.md).

## Consolidação (D7)

Não absorver YBY / yby-core / yby-watch / FRANK neste pacote. Legado em disco permanece marcado **fora do `ask`** até decisão explícita. Mapa: [docs/REPOS.md](../docs/REPOS.md).
