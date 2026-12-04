# Mapa: 16 repos Gemini/Google → YBY

**SoT** deste mapa (seed). Espelho curto no core — não divergir; editar aqui primeiro.

**Status:** documental (sem install em massa, sem mudança de runtime).  
**Princípio:** Function over Form · offline-first (D12) · Core orquestra / Seed executa / Watch cliente fino.  
**HITL:** determinístico em código; skills **não** aprovam (`auto_approve: false`).

Espelho curto: [yby-core `docs/integrations/GOOGLE-GEMINI-REPOS-MAP.md`](https://github.com/FRANK1-AZZA-Tekk/yby-core/blob/main/docs/integrations/GOOGLE-GEMINI-REPOS-MAP.md).

## Top 3 (começar)

| # | Repo | Uso YBY | Proibido |
|---|---|---|---|
| 1 | [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) | Metodologia DEFINE→SHIP, gates, anti-racionalização; mapear para Speckit + skills YBY | `npx skills add` em massa sem auditoria |
| 2 | [ChromeDevTools/chrome-devtools-mcp](https://github.com/ChromeDevTools/chrome-devtools-mcp) | Evidência a11y/perf no cockpit (dev only) | Embutir no runtime / `ask` / produto offgrid |
| 3 | [google/elephant-goldfish-model](https://github.com/google/elephant-goldfish-model) | Draft + review em contexto fresco; skill [`yby-egm-review`](../../.cursor/skills/yby-egm-review/SKILL.md) | Substituir pytest / HITL |

## OFFGRID / cloud

- Com `OFFGRID_MODE` / `YBY_OFFGRID_MODE`: **não** usar gemini-cli, Google Workspace, Vertex/Genkit skills, Stitch cloud, ADK deploy cloud.
- Cloud só com confirmação S1 + log local (constituição / D12).
- chrome-devtools-mcp e agent-skills são **metodologia/dev**; não exigem Gemini API.

## Relatório dos 16

### CLI e skills

| # | Repo | Veredito |
|---|---|---|
| 1 | agent-skills | Adotar padrões |
| 2 | gemini-cli | Opcional cloud; não harness padrão |
| 3 | google/skills | Seleção mínima GCP; bulk = ruído |
| 4 | elephant-goldfish-model | Adotar fluxo (texto/skill YBY) |

### Design e UI

| # | Repo | Veredito |
|---|---|---|
| 5 | design.md | Já alinhado (`docs/ui/DESIGN.md`) |
| 6 | A2UI | Estudar; só cockpit futuro; **nunca** watch |
| 7 | stitch-skills | Método (enhance/extract); não produto |
| 8 | cookbook | Referência quando cloud liberado |

### Orquestração

| # | Repo | Veredito |
|---|---|---|
| 9 | A2A | Estudar Agent Cards; não trocar LangGraph |
| 10 | adk-python | Não substituir Core |
| 11 | ax | Fora do MVP hub |
| 12 | adk-recipes | Checklist pontual; não fork base |

### Ferramentas e dados

| # | Repo | Veredito |
|---|---|---|
| 13 | chrome-devtools-mcp | Dev only — ver [CHROME-DEVTOOLS-MCP.md](CHROME-DEVTOOLS-MCP.md) |
| 14 | langextract | Candidato research — [LANGEXTRACT-SPIKE.md](LANGEXTRACT-SPIKE.md) |
| 15 | googleworkspace/cli | Fora do produto |
| 16 | mcp-toolbox / genai-toolbox | Dev/DB only; não path `ask` |

## Mapa Core / Seed / Watch

```text
agent-skills / EGM ──► skills seed + core (metodologia)
chrome-devtools-mcp ──► ui/cockpit (dev evidence)
A2A / A2UI (estudo) ──► ADR core; renderer só cockpit
langextract (spike) ──► research seed (Ollama first)
watch ──► LVGL fino; sem A2UI/React/MCP server
```

## Cobertura de skills

Ver [SKILLS-COVERAGE.md](SKILLS-COVERAGE.md) e [CONSTRAINTS.md](../CONSTRAINTS.md).

## Rollback

Reverter commits só em `docs/` e skills markdown. Sem feature flag de runtime.
