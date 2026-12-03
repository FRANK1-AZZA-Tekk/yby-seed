# YBY UI — documentação (U0 / U1)

**Escopo:** somente docs. Sem SPA, sem install de libs UI, sem mudança de runtime.

Princípio: **Function over Form**.

| Fase | Status | Conteúdo |
|---|---|---|
| **U0** | entregue | [U0-screen-map.md](U0-screen-map.md) · [U0-token-inventory.md](U0-token-inventory.md) |
| **U1** | entregue | [U1-wireframes.md](U1-wireframes.md) · [tokens.json](tokens.json) · [tokens.css](tokens.css) · [assets/](assets/) |
| **U2+** | gate pré-install | [U2-dependency-audit.md](U2-dependency-audit.md) — **install bloqueado** até aceite explícito |

## Superfícies

| Superfície | Estado hoje | Docs |
|---|---|---|
| Cockpit PhoneBox | API FastAPI (`/api/v1/cockpit/*`) — **sem frontend** | este diretório |
| Wearable LVGL | Design system em `yby-watch` | espelho + contratos; SoT visual: [yby-watch design-system](https://github.com/FRANK1-AZZA-Tekk/yby-watch/blob/main/docs/design-system.md) |

## Abrir wireframes

Arquivos `.excalidraw` em [assets/](assets/). Abrir em [excalidraw.com](https://excalidraw.com) (File → Open) ou extensão Excalidraw no editor. Não há runtime embutido.

## Próximo passo

1. Revisar [U2-dependency-audit.md](U2-dependency-audit.md).
2. Aceite explícito do install da stack fechada (§3 do relatório).
3. Só então scaffold `ui/cockpit/` (Vite + Base UI + RHF + Phosphor subset + RTL; Lighthouse via `npx`).
