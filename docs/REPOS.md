# Onde programar

O código do **v1 (PC Hub)** fica neste repositório, `yby-seed`. Os outros repositórios do dono continuam **separados**. Forks de terceiros não entram aqui. Não copie segredos (`.env`, chaves) para o git.

Guia prático de comandos e pastas: [DEV.md](DEV.md).

**Frase operacional:** *SEED executa local; Core orquestra stack/HITL; Watch é cliente fino; YBY documenta o produto; o resto é arquivo.*

## Mapa do ecossistema (canônicos)

| Repo | Papel | SoT |
|---|---|---|
| [YBY](https://github.com/FRANK1-AZZA-Tekk/YBY) | Produto, visão, ADRs de fronteira | Docs de produto |
| [yby-core](https://github.com/FRANK1-AZZA-Tekk/yby-core) | Compose canônico, ADRs de stack, orch `app/` | Infra + HITL orch |
| **yby-seed** (este) | CLI `ask`, safety, vault, voz local; contratos **W0** do Watch (ponte runtime W1–W3 futura) | Runtime v1 |
| [yby-watch](https://github.com/FRANK1-AZZA-Tekk/yby-watch) | Firmware T-Watch S3 Plus | Hardware (contratos no seed: [WATCH_CONTRACTS.md](WATCH_CONTRACTS.md), D16) |
| [yby-seed-local](https://github.com/FRANK1-AZZA-Tekk/yby-seed-local) | Benchmarks Ollama / evidência | Ops pessoal (não produto) |

Integração entre canônicos: **links + contratos** (API/MQTT/processo). Sem submódulos e sem dump de árvore nesta onda (D7).

**Caminho `ask` hoje:** local-first no seed — **não** integra Watch (além dos schemas W0), **não** chama yby-core e **não** usa FRANK. A ponte runtime Watch W1–W3 permanece futura.

**Compose:** SoT = [yby-core](https://github.com/FRANK1-AZZA-Tekk/yby-core). O `docker-compose.yml` deste repo é **opcional** (RAG/mesh) e **não** canônico. Colisão típica: Qdrant `:6333` e proxy cockpit `:8000` vs SurrealDB do core — ver [yby-core compose-canonico](https://github.com/FRANK1-AZZA-Tekk/yby-core/blob/main/docs/compose-canonico.md).

**Nome:** o pacote Python `src/yby_scout/` (radar/scout) **não** é o repositório yby-core (antes `src/yby_core/`). Routers: [ROUTERS.md](ROUTERS.md). Gate U0: `scripts/check_u0_tokens.py`.

### ADRs — duas árvores

Números iguais **não** são o mesmo documento. Cite o repositório.

| Árvore | Índice |
|---|---|
| Produto / fronteira | [YBY/docs/adr/README.md](https://github.com/FRANK1-AZZA-Tekk/YBY/blob/main/docs/adr/README.md) |
| Stack / infraestrutura | [yby-core/docs/adr/README.md](https://github.com/FRANK1-AZZA-Tekk/yby-core/blob/main/docs/adr/README.md) |

Colisões e temas sobrepostos estão nos índices (não neste mapa).

```text
YBY (produto/docs)
├── yby-core   Compose · Mem0/RAG · orch/HITL
├── yby-seed   ask · safety · vault · voz
├── yby-watch  firmware fino (BLE/MQTT cliente)
 └── yby-seed-local  benches → evidência para SEED (D4)
```


## Checklist de camadas (v1)

| Camada | Pasta / entrada | Estado |
|---|---|---|
| CLI | `yby.py` → `src/main.py` | feito |
| Motor `ask` | `src/engine` | feito (#30) |
| Porta de segurança | `src/safety` | feito (#31) |
| Auditoria / AST / vault | `src/security`, `src/memory`, … | feito (#33) |
| Execução | `src/actions` | feito (#34) |
| Memória (vault) | `src/memory` | feito |
| Voz (STT/TTS) | `src/voice` | feito (#36) |
| **Plataforma** | `src/platform`, `scripts/install-hub-service.sh` (D9) | **em andamento** — hub systemd (keepalive Ollama), Syncthing (docs), cache/cloud log; nuvem OpenRouter quando roteamento pede (D12); Watch = contratos W0 apenas |
| Agentes / RAG / gateway / AST | `src/agents`, `src/rag`, `src/gateway`, `src/security/ast_guard.py`, … | no disco; **fora** do caminho do `ask` |

Caminho ativo hoje:

```text
yby.py → engine | safety → actions | memory | voice | platform
```

## Neste repositório

| Pasta | Papel |
|---|---|
| `src/engine` | `ask`: Ollama local e fallback de nuvem |
| `src/safety` | decide run, ask ou refuse; não executa |
| `src/actions` | executa shell só depois da porta permitir |
| `src/memory` | notas Markdown do vault |
| `src/voice` | STT/TTS opcional (`listen` / `ask --voice`) |
| `src/platform` | hub keepalive Ollama (serviço systemd); não é hub runtime do Watch |
| `src/security/ast_guard.py` | legado (GovernanceAgent / sandbox); **fora** do `ask` |
| `tests/` | suíte que o CI roda |
| `config/safety-allowlist.txt` | allowlist da porta |
| `litellm_config.yaml` | config LiteLLM **canônica** na raiz (ver [DEV.md](DEV.md)) |

O resto de `src/` existe e ainda não entra no `ask`. Mobile e firmware saíram da árvore; ver [archive/FORA-DO-V1.md](archive/FORA-DO-V1.md). Mapa interno: [src/README.md](../src/README.md).

## Repositórios do dono, separados

**Não absorva** o código desses repos neste seed (nem “consolide” copiando YBY / yby-core / FRANK para cá). Integração futura, se houver, é por API/processo ou decisão explícita — não por dump de árvore. Clarificação D7 em [DECISIONS.md](../DECISIONS.md).

| Repositório | O que é | Por que não mescla no seed |
|---|---|---|
| [YBY](https://github.com/FRANK1-AZZA-Tekk/YBY) | Hub de produto / ADRs de fronteira (+ kernel experimental) | Produto ≠ runtime CLI; v1 é só PC Hub |
| [yby-core](https://github.com/FRANK1-AZZA-Tekk/yby-core) | Compose canônico + orch FastAPI/LangGraph | Outro processo; o `ask` **não** chama Core hoje |
| [yby-watch](https://github.com/FRANK1-AZZA-Tekk/yby-watch) | Firmware ESP-IDF / LVGL do T-Watch | Firmware nunca no seed (D7 / Módulo C) |
| [yby-seed-local](https://github.com/FRANK1-AZZA-Tekk/yby-seed-local) | Benches Ollama; Compose local **deprecated** | Evidência (D4), não runtime |
| [FRANK_ZER0](https://github.com/FRANK1-AZZA-Tekk/FRANK_ZER0) | Protótipo 2026 (TS / Android / ESP) | **Arquivar**; UI/hardware fora do v1 |
| [FRANK_ZERO](https://github.com/FRANK1-AZZA-Tekk/FRANK_ZERO) | Stub README | **Arquivar** |
| [YBY-brasil](https://github.com/FRANK1-AZZA-Tekk/YBY-brasil) | Stub | **Arquivar** |
| [YBY-YOU-BY-YOURSELF](https://github.com/FRANK1-AZZA-Tekk/YBY-YOU-BY-YOURSELF) | Stub | **Arquivar** |
| [empathic-voice-interface-starter](https://github.com/FRANK1-AZZA-Tekk/empathic-voice-interface-starter) | Fork Hume EVI (voz cloud) | **Arquivar**; voz canônica = local neste seed |
| [codexskills](https://github.com/FRANK1-AZZA-Tekk/codexskills) | Mirror de skills Codex | Fora do produto; não ligar ao runtime YBY |

## Integrações / mapas externos

- Gemini/Google (16 repos, top 3, OFFGRID): [integrations/GOOGLE-GEMINI-REPOS-MAP.md](integrations/GOOGLE-GEMINI-REPOS-MAP.md)
- Constraints de qualidade para agentes: [CONSTRAINTS.md](CONSTRAINTS.md)

## Forks

`langgraph`, `litellm`, `llama.cpp`, `whisper.cpp`, `omi` e os demais forks sob a org são **upstream de terceiros**. Dependência, quando existir, fica no `requirements`. **Não programe features do YBY nesses forks** e não copie o código deles para cá.

## Branches remotas candidatas a limpeza

Lista somente-leitura (sem delete automático): [BRANCHES-CANDIDATES-DELETE.md](BRANCHES-CANDIDATES-DELETE.md). Remoção remota exige aprovação explícita por SHA.
