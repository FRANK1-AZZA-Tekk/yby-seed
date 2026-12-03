# YBY UI — documentação (U0 / U1)

**Escopo:** somente docs. Sem SPA, sem install de libs UI, sem mudança de runtime.

Princípio: **Function over Form**.

| Fase | Status | Conteúdo |
|---|---|---|
| **U0** | entregue | [U0-screen-map.md](U0-screen-map.md) · [U0-token-inventory.md](U0-token-inventory.md) |
| **U1** | entregue | [U1-wireframes.md](U1-wireframes.md) · [tokens.json](tokens.json) · [tokens.css](tokens.css) · [assets/](assets/) |
| **U2+** | bloqueado | SPA cockpit — exige aceite explícito |

## Superfícies

| Superfície | Estado hoje | Docs |
|---|---|---|
| Cockpit PhoneBox | API FastAPI (`/api/v1/cockpit/*`) — **sem frontend** | este diretório |
| Wearable LVGL | Design system em `yby-watch` | espelho + contratos; SoT visual: [yby-watch design-system](https://github.com/FRANK1-AZZA-Tekk/yby-watch/blob/main/docs/design-system.md) |

## Abrir wireframes

Arquivos `.excalidraw` em [assets/](assets/). Abrir em [excalidraw.com](https://excalidraw.com) (File → Open) ou extensão Excalidraw no editor. Não há runtime embutido.

## Próximo passo

**U2 (SPA)** só após aprovação humana + auditoria de dependências. Stack preferida (não instalada): Base UI + React Aria + Phosphor + React Hook Form.
