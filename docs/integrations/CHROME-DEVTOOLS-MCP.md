# chrome-devtools-mcp — uso YBY (dev only)

**Não** é dependency do `ui/cockpit/package.json` nem do runtime FastAPI/SEED.

## Para quê

Validar o cockpit SPA: a11y (contraste, tap ≥48, foco), LCP, console, screenshots — alinhado a [`docs/ui/DESIGN.md`](../ui/DESIGN.md) e [`docs/ui/A11Y-CHECKLIST.md`](../ui/A11Y-CHECKLIST.md).

## Como (fora do produto)

1. Subir preview local: `cd ui/cockpit && npm ci && npm run build && npm run preview`.
2. No agente Cursor (ou CLI), usar MCP `chrome-devtools-mcp` via `npx -y chrome-devtools-mcp@…` **pontual**, ou skill `a11y-debugging` se disponível no harness.
3. Não commitar config que force o pacote no CI do seed sem auditoria.
4. Não apontar o browser MCP para sessões com secrets/token real de produção.

## OFFGRID

Ferramenta de **desenvolvimento humano**. Não entra no path `yby ask` nem no orquestrador core.

## Rollback

Remover entrada MCP do cliente do agente; SPA permanece intacta.
