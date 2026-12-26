# Documentação

## Comece por aqui (v1 ativo)

| Doc | Conteúdo |
|---|---|
| [../.cursor/rules/yby-seed.mdc](../.cursor/rules/yby-seed.mdc) | Regras canônicas Cursor (Function over Form; ambiente; arquitetura; segurança) |
| [REPOS.md](REPOS.md) | Onde programar; checklist de camadas; repos separados; ADRs duas árvores |
| [DEV.md](DEV.md) | Setup, CLI, env, testes, pastas, requirements |
| [REQUIREMENTS.md](REQUIREMENTS.md) | Matriz requirements base/dev/voice/iot/mesh/vision |
| [CI.md](CI.md) | Gate CI, revisão automática de PRs, Bugbot |
| [PLATFORM.md](PLATFORM.md) | Hub systemd, Syncthing, nuvem (OpenRouter; D12) |
| [MEMORY.md](MEMORY.md) | Vault Obsidian |
| [ui/README.md](ui/README.md) | UI U0/U1 — mapa de telas, tokens draft, wireframes Excalidraw (docs only) |
| [PRIVACY.md](PRIVACY.md) | Privacidade e limites |
| [../DECISIONS.md](../DECISIONS.md) | D1–D15 (vigentes; **índice na raiz**) |
| [../ARCHITECTURE.md](../ARCHITECTURE.md) | Arquitetura do v1 (`ask` / safety / engine) |
| [ARQUITETURA-DECISOES.md](ARQUITETURA-DECISOES.md) | Contratos YBY-Spec, MQTT e API cockpit já no código |
| [SBOM.md](SBOM.md) | Inventário local de dependências (sem CycloneDX) |
| [../ROADMAP.md](../ROADMAP.md) | Fases (atualizar com o checklist em REPOS) |
| [TOOL_IDEMPOTENCY.md](TOOL_IDEMPOTENCY.md) | Contrato de idempotência para tools |
| [LAYER_ADMISSION.md](LAYER_ADMISSION.md) | Política de admissão de camadas |
| [archive/FORA-DO-V1.md](archive/FORA-DO-V1.md) | Mobile/firmware removidos da árvore |
| [future/PLANO_ECOSISTEMA_WEARABLE.md](future/PLANO_ECOSISTEMA_WEARABLE.md) | Wearable (fora do v1) |
| [YBY_GLASS_SPEC.md](YBY_GLASS_SPEC.md) | YBY Glass v0.1 — spec simulada offline |
| [OPENCODE_INTEGRATION.md](OPENCODE_INTEGRATION.md) | OpenCode como ferramenta de engenharia |
| [future/EVO_NIGHT_WATCH.md](future/EVO_NIGHT_WATCH.md) | Evo / Night Watch (fora do `ask`) |
| [future/](future/) | Índice mobile/ESP / Evo |
| [HISTORY.md](HISTORY.md) | Histórico de camadas; estado atual em [../PROGRESS.md](../PROGRESS.md) |

## Mapa do repositório (estrutura)

| Path | Papel |
|---|---|
| `src/`, `yby.py` | Runtime CLI (`ask`, safety, engine, …) |
| `config/` | Allowlist + agent-policy (não mover sem patch em `src/safety`) |
| `scripts/` | Doctor, evals, hub/backup — ver [../scripts/README.md](../scripts/README.md) |
| `skills/` | Catálogo Markdown (≠ pacote `src/skills/`) |
| `evals/` | Datasets JSON — ver [../evals/README.md](../evals/README.md) |
| `litellm_config.yaml` | LiteLLM **canônica** (raiz) |
| `litellm/` | Espelho **legado** do proxy |
| `grafana/`, `process-manager/`, `deploy/` | Ops / legado; fora do caminho `ask` |
| `examples/`, `specs/`, `evo/` | Exemplos, Speckit, relatórios |

## Archive (histórico)

Textos úteis como referência, **desatualizados** em relação a D3–D15. Não usar como guia do v1.

Índice: [archive/historical/](archive/historical/)

| Tema | Path |
|---|---|
| Arquiteturas / matrizes antigas | `archive/historical/ARCHITECTURE*.md`, `HYBRID_ARCHITECTURE.md`, `MODEL_MATRIX.md`, `architecture/` |
| Mobile na raiz de docs | `archive/historical/MOBILE_SETUP.md`, `ANDROID_OPTIMIZATIONS.md` (preferir `future/`) |
| Custos / quickstart / PC-first | `archive/historical/PLANEJAMENTO-CUSTOS-IA.md`, `archive/historical/QUICKSTART.md`, `archive/historical/PLANO-PC-FIRST.md`, `archive/historical/PC_DEPLOYMENT.md` |
| Processo / instituto / financiamento | `FLUXO-TRABALHO.md`, `GOVERNMENT_FUNDING.md`, `EXECUTIVE_SUMMARY.md`, `AGENTIC_SDLC.md`, `cybertupa/` |
| Checklists / offline / obs | `OPTIMIZATION_CHECKLIST.md`, `OTIMIZACOES.md`, `OFFLINE_FIRST.md`, `OBSERVABILITY.md`, `AUTO_EVOLUTION.md` |
| Segurança auxiliar / Strix | `SECURITY_BEST_PRACTICES.md`, `SECURITY_SCANNING_STRIX.md` |
| Roadmap MQTT antigo | `archive/historical/ROADMAP.md` (vigente: `ROADMAP.md` na raiz) |
| Remoções v1 | [archive/FORA-DO-V1.md](archive/FORA-DO-V1.md) |

## Docs ativos adicionais

`BACKUP.md`, `EVAL_RAG.md`, `IOT.md`, `LEARNING.md`, `PHASE-P*.md`, `CLOUD_USAGE_SPEC.md`, `SOURCE_SURVEY.md`, `SENSES-ROADMAP.md`, `PROMPT-TEMPLATE.md`, `diagrams/`, `schemas/`, `syncthing/`, `tutorials/`, `integrations/`.

Homônimos: `ARCHITECTURE.md` / `SECURITY.md` / `ROADMAP.md` **na raiz** são os vigentes; cópias antigas em `docs/` foram para `archive/historical/` quando aplicável.
