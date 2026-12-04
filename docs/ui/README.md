# YBY UI — documentação (U0 / U1 / Design System)

Princípio: **Function over Form**.

**SoT agent-facing (web):** [DESIGN.md](DESIGN.md) — formato Google Labs DESIGN.md; paleta monócroma U0 / `YBY_HEX_*`.  
**SoT hex wearable:** [yby-watch design-system](https://github.com/FRANK1-AZZA-Tekk/yby-watch/blob/main/docs/design-system.md) + `yby_ui_theme.h`.  
**Espelho CSS/JSON:** [tokens.css](tokens.css) · [tokens.json](tokens.json) · runtime SPA [`ui/cockpit/src/styles/tokens.css`](../../ui/cockpit/src/styles/tokens.css).

| Fase | Status | Conteúdo |
|---|---|---|
| **Design System** | ativo | [DESIGN.md](DESIGN.md) · [PROMPT-CHECKLIST.md](PROMPT-CHECKLIST.md) · [media-prompts.md](media-prompts.md) |
| **U0** | entregue | [U0-screen-map.md](U0-screen-map.md) · [U0-token-inventory.md](U0-token-inventory.md) |
| **U1** | entregue | [U1-wireframes.md](U1-wireframes.md) · [tokens.json](tokens.json) · [tokens.css](tokens.css) · [assets/](assets/) |
| **U2+** | SPA mínima | [U2-dependency-audit.md](U2-dependency-audit.md) · código em [`ui/cockpit/`](../../ui/cockpit/) · [U2-validation.md](U2-validation.md) |
| **A11y** | checklist | [A11Y-CHECKLIST.md](A11Y-CHECKLIST.md) · [chrome-devtools (dev)](../integrations/CHROME-DEVTOOLS-MCP.md) |

## Decisões travadas (Google design resources → YBY)

1. **Paleta canônica:** monócromo U0 (`YBY_HEX_*`). Silicon Green `#00FF66` / Zero UI = **legado vault**, fora do produto.
2. **Atmospheric Glass:** rejeitado como visual; aproveitar só formato DESIGN.md, grid 8px, touch ≥48 (web) e contraste.

## Superfícies

| Superfície | Estado hoje | Docs |
|---|---|---|
| Cockpit PhoneBox | API FastAPI + SPA em [`ui/cockpit/`](../../ui/cockpit/) | DESIGN.md · U2-validation |
| Wearable LVGL | Cliente fino; sem React no device | yby-watch design-system · espelho seed |

## Abrir wireframes

Arquivos `.excalidraw` em [assets/](assets/). Abrir em [excalidraw.com](https://excalidraw.com) (File → Open) ou extensão Excalidraw no editor.

## Próximo passo

1. Rodar a SPA: `cd ui/cockpit && npm ci && npm run dev` (proxy `/api` → `127.0.0.1:8000`).
2. Antes de gerar UI: [PROMPT-CHECKLIST.md](PROMPT-CHECKLIST.md).
3. Lighthouse / a11y pontual via `npx` no `preview` (não é dependency do projeto).
