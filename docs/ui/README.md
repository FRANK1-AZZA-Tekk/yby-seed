# YBY UI — documentação (U0 / U1)

**Escopo:** somente docs. Sem SPA, sem install de libs UI, sem mudança de runtime.

Princípio: **Function over Form**.

| Fase | Status | Conteúdo |
|---|---|---|
| **U0** | entregue | [U0-screen-map.md](U0-screen-map.md) · [U0-token-inventory.md](U0-token-inventory.md) |
| **U1** | entregue | [U1-wireframes.md](U1-wireframes.md) · [tokens.json](tokens.json) · [tokens.css](tokens.css) · [assets/](assets/) |
| **U2+** | SPA mínima | [U2-dependency-audit.md](U2-dependency-audit.md) · código em [`ui/cockpit/`](../../ui/cockpit/) |

## Superfícies

| Superfície | Estado hoje | Docs |
|---|---|---|
| Cockpit PhoneBox | API FastAPI + SPA mínima em [`ui/cockpit/`](../../ui/cockpit/) | este diretório · [U2-validation.md](U2-validation.md) |
| Wearable LVGL | Design system em `yby-watch` | espelho + contratos; SoT visual: [yby-watch design-system](https://github.com/FRANK1-AZZA-Tekk/yby-watch/blob/main/docs/design-system.md) |

## Abrir wireframes

Arquivos `.excalidraw` em [assets/](assets/). Abrir em [excalidraw.com](https://excalidraw.com) (File → Open) ou extensão Excalidraw no editor. Não há runtime embutido.

## Próximo passo

1. Rodar a SPA: `cd ui/cockpit && npm ci && npm run dev` (proxy `/api` → `127.0.0.1:8000`).
2. Integração end-to-end com o hub FastAPI real (token, capture/reindex/mqtt).
3. Lighthouse pontual via `npx` no `preview` (não é dependency).
