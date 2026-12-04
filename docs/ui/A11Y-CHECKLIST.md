# Checklist a11y — Cockpit YBY

SoT visual: [DESIGN.md](DESIGN.md) (quando mergeado) · tokens `--yby-*`.

## Automatizado

- [ ] Vitest tokens: `--yby-touch-min: 48px`, `:focus-visible`, `prefers-reduced-motion` (`ui/cockpit/src/styles/tokens.test.ts` no branch de design).
- [ ] Lighthouse a11y no `preview` (npx pontual; não dependency).

## Manual / chrome-devtools-mcp

Ver [../integrations/CHROME-DEVTOOLS-MCP.md](../integrations/CHROME-DEVTOOLS-MCP.md).

- [ ] Contraste fg/bg ≈ 21:1; muted ≥ 4.5:1 em bg.
- [ ] Botões/inputs ≥ 48×48 CSS px.
- [ ] Foco teclado visível (`:focus-visible`).
- [ ] Labels em inputs; `lang` / `title` / viewport sem `user-scalable=no`.
- [ ] `role="status"` / `role="alert"` onde couber.
- [ ] Com `prefers-reduced-motion: reduce`, sem transitions.

## Watch (LVGL)

- [ ] Touch floor ≥ 44 px; Action Row 48–52 px.
- [ ] Sem glass/blur; só 6 hex `YBY_HEX_*`.

## Não fazer

- Glassmorphism / glow / Zero green no produto.
- Embutir chrome-devtools no runtime.
