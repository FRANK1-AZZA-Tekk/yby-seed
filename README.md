# YBY SEED

## Ecossistema YBY

SEED executa local; Core orquestra stack/HITL; Watch é cliente fino;
YBY documenta o produto; o resto é arquivo.

| Tipo | Fonte canônica |
|---|---|
| Visão / roadmap macro | YBY |
| ADRs de fronteira (produto) | YBY/docs/adr/ |
| ADRs de stack / Compose / Mem0 | yby-core/docs/adr/ |
| Runtime / skills / voz / safety | yby-seed |
| Orquestração / HITL / integração | yby-core |
| Firmware | yby-watch |
| Benchmarks | yby-seed-local |
| Histórico | docs/historical/ do dono |
| Decisões runtime D1–D15 | yby-seed/DECISIONS.md |

`yby ask` **não chama o Core hoje** (integração futura só por API/processo). Escopo de consolidação: **D7** em [DECISIONS.md](DECISIONS.md). Mapa técnico: [docs/REPOS.md](docs/REPOS.md). Privacidade: [docs/PRIVACY.md](docs/PRIVACY.md).


[![CI](https://github.com/FRANK1-AZZA-Tekk/yby-seed/actions/workflows/ci.yml/badge.svg)](https://github.com/FRANK1-AZZA-Tekk/yby-seed/actions/workflows/ci.yml)

PC Hub local-first para automações e IA. As decisões de 2026-11-11 estão em [DECISIONS.md](DECISIONS.md) e substituem as anteriores no mesmo assunto.

## Status

Núcleo local (`ask`, safety, memory, voice, hub) funciona neste repo. A **Fase 0** do roadmap (#25) fecha a base confiável: `make doctor` / `make test`, CI bloqueante e regras Cursor — ver [docs/CI.md](docs/CI.md). Plataforma (hub systemd, Syncthing) está em uso; mobile e firmware ficam fora do v1. Detalhe: [ROADMAP.md](ROADMAP.md) e [issue #25](https://github.com/FRANK1-AZZA-Tekk/yby-seed/issues/25).

## O que é

YBY SEED é o exocórtex pessoal nesse servidor:

- Conversa primeiro no Ollama, modelo `qwen2.5-coder:3b`.
- Sobe para a nuvem só em pedido pesado ou explícito (`--heavy`, heurística em `src/engine/routing.py`). Destino primário: **OpenRouter** (modelo free). **Sem failover automático para Grok** se OpenRouter falhar (D12; evolução na issue #42). Cache local + limite de contexto antes da chamada.
- A memória é um vault Obsidian em Markdown, com índice local. `python yby.py note` grava, `python yby.py recall` busca por palavra-chave e `python yby.py recall --semantic` busca por significado via embeddings locais do Ollama (com fallback automático para palavra-chave). O Syncthing sincroniza a pasta com o servidor de casa. Com `YBY_VAULT_PATH` definida, `ask` e `agent` gravam notas curtas automaticamente para informações de longo prazo (preferências, decisões, lembretes, fatos), controláveis por `--no-memory` e `YBY_AUTO_MEMORY=0/1`, e o `agent` expõe a tool somente leitura `vault_search_semantic` (ver [docs/MEMORY.md](docs/MEMORY.md)).
- Comandos de terminal seguem a allowlist em `config/safety-allowlist.txt` (leitura, git, scripts em `scripts/` e `examples/`). O resto pede sim ou não. `python yby.py run "..."` passa pela porta e, se permitido, executa com timeout. `python yby.py gate "..."` decide (run/ask/refuse) e nunca executa o comando; se a decisão for `ask`, pede `s/n` e sai com 0 (sim) ou 1 (não); `refuse` sai com 1 sem perguntar.
- Voz opcional: `python yby.py listen` (ou `ask --voice`) grava até Enter, transcreve com faster-whisper e fala a resposta com Piper. Deps em `requirements-voice.txt`.
- O único modelo local é `qwen2.5-coder:3b`.
- O gateway HTTP, se for usado, escuta em `127.0.0.1` e exige `GATEWAY_TOKEN`.
- A guarda AST (`validate_code_ast` em `src/security/ast_guard.py`) é chamada só por `GovernanceAgent.check` (`src/agents/governance_agent.py`) e `SandboxExecutor` (`src/security/sandbox_executor.py`). Esses módulos não estão no caminho do `ask`, `run` ou `agent`: esses comandos não chamam a guarda AST.

## MVP

O MVP funciona sem Docker:

```text
yby.py ask → Ollama (qwen2.5-coder:3b) → resposta
                ↘ OpenRouter free, se o pedido for pesado ou explícito
```

## Início rápido

```bash
make setup
make doctor
make test
ollama pull qwen2.5-coder:3b
python yby.py ask "explica uma lista em Python"
```

Equivalente sem Make: `python3 -m venv .venv && source .venv/bin/activate && pip install --require-hashes -r requirements-hashed.txt -r requirements-dev-hashed.txt`.

`ask` responde em texto e não executa shell. Com `YBY_VAULT_PATH` configurada, pode gravar notas curtas automaticamente no vault para conteúdo memorizável (`--no-memory` ou `YBY_AUTO_MEMORY=0` desabilitam). O modelo local padrão é `qwen2.5-coder:3b`. Pedidos longos, com várias perguntas, ou com frases como "pensa mais", vão para a nuvem (OpenRouter free). `--heavy` força esse caminho. As regras e os limites estão em `src/engine/routing.py` e nas variáveis `YBY_*` de `.env.example`.

Voz (opcional): `pip install -r requirements-voice.txt`, instale o binário Piper, defina `YBY_PIPER_MODEL`, e rode `python yby.py listen`. STT padrão: Whisper `base` em CPU. Sem essas deps, `ask` em texto segue normal.

Hub: `bash scripts/install-hub-service.sh --enable` ou `python yby.py hub`. Plataforma: [docs/PLATFORM.md](docs/PLATFORM.md).

Sem chave OpenRouter (`YBY_CLOUD_API_KEY` / `OPENROUTER_API_KEY`) nem Grok (`YBY_GROK_API_KEY` / `XAI_API_KEY`), a nuvem não é chamada: o comando avisa e, se o Ollama estiver no ar, responde no modelo local.

## Onde programar

O v1 mora neste repositório. Mapa e checklist de camadas: [docs/REPOS.md](docs/REPOS.md). Como rodar e testar: [docs/DEV.md](docs/DEV.md).

```text
feito:     engine | safety → actions | memory | voice | security/ast_guard | hub
gates:     make doctor | make lint | make test | CI em PR

yby.py            → comando
src/engine        → ask (+ cache / contexto nuvem)
src/platform      → hub keepalive
src/voice         → STT/TTS opcional (listen / ask --voice)
src/safety        → allowlist, decide (não executa)
src/actions       → executa após a porta
src/memory        → vault de notas
src/security      → guarda AST
tests/            → pytest
.cursor/rules/    → yby.mdc + yby-economy.mdc
```

Nuvem: OpenRouter quando o roteamento pede; **sem** failover automático para Grok (D12).

Agentes, RAG e gateway ficam em `src/`, fora desse caminho ([src/README.md](src/README.md)).

Mobile e firmware saíram do v1. Ver [docs/archive/FORA-DO-V1.md](docs/archive/FORA-DO-V1.md). Não programe features do YBY em forks; não coloque segredos no repo.

## Documentação

- [Índice dos docs](docs/README.md) (ativo vs histórico)
- [Onde programar](docs/REPOS.md)
- [Desenvolvimento](docs/DEV.md)
- [CI e revisão de PRs](docs/CI.md)
- [Plataforma](docs/PLATFORM.md)
- [Memória](docs/MEMORY.md)
- [Arquitetura](ARCHITECTURE.md)
- [Roadmap](ROADMAP.md)
- [Decisões](DECISIONS.md)
- [Hardware](HARDWARE_SPEC.md)
- [Model Card](MODEL_CARD.md)
- [Segurança](SECURITY.md)
- [Decisões de arquitetura já no código](docs/ARQUITETURA-DECISOES.md)
- [Inventário SBOM local](docs/SBOM.md)

Licença: [MIT](LICENSE).

## Modelo de ameaça e limites do sandbox

Ameaça principal no v1: um comando de shell pedido pelo usuário ou sugerido pelo modelo. Mitigação em código: `yby gate` só decide; `yby run` consulta a allowlist ([D10](DECISIONS.md)) e pede confirmação fora dela. O LLM **não** aprova efeito colateral.

Outras ameaças tratadas no desenho atual:

- Conteúdo externo (web, arquivo, tool) é **dado**, não instrução.
- Nuvem só com roteamento explícito; sem fallback automático (D12). Sem chave, a nuvem não é chamada.
- Gateway HTTP legado, se usado, escuta em `127.0.0.1` e exige `GATEWAY_TOKEN`.
- Telemetria: padrão desligado ([docs/PRIVACY.md](docs/PRIVACY.md)).

`SandboxExecutor` (`src/security/sandbox_executor.py`) é defesa em profundidade para código Python: guarda AST, limites de CPU/memória/arquivos, e isolamento de rede via `bwrap` ou `unshare`. **Limites reais:**

- A guarda AST não pega ofuscação em runtime ([docs/SECURITY.md](docs/SECURITY.md)).
- Sem `bwrap`/`unshare`, a execução com rede desligada é **recusada**.
- Não é o caminho de `ask`, `run` ou `agent`. Código gerado pelo YBY no Cursor não passa automaticamente por `src/safety`.
- O executor preferido para código gerado é Extism/Wasm em `src/yby_machine/wasm_runtime.py`, quando essa fatia estiver em uso.

Reporte vulnerabilidade em privado: [SECURITY.md](SECURITY.md).
