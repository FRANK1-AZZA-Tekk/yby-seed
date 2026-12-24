# YBY Cockpit UI (U2+)

SPA mínima local-first do PhoneBox. Stack fechada da auditoria §3 (`docs/ui/U2-dependency-audit.md`).

## Princípios

- Function over Form
- Bind `127.0.0.1` apenas
- Token em `sessionStorage` (nunca cloud)
- Sem `react-aria-components` / sem Lighthouse no `package.json`
- Phosphor: imports nomeados (subset)

## Telas

| ID | Componente |
|---|---|
| C-STATUS | `StatusPanel` → `GET /api/v1/cockpit/status` |
| C-ACTIONS | `ActionsPanel` → `POST /api/v1/cockpit/webhook` |
| C-AUTH | `AuthTokenForm` → storage local |

## Comandos

```bash
cd ui/cockpit
npm ci
npm test
npm run build
npm run dev          # http://127.0.0.1:5173  proxy /api → :8000
npm run preview      # http://127.0.0.1:4173
npm run audit:deps
```

Lighthouse (não é dependency):

```bash
npx --yes lighthouse http://127.0.0.1:4173 --only-categories=performance,accessibility --quiet --chrome-flags="--headless --no-sandbox"
```

## Runtime

A SPA U2 continua em Vite. A aba **Supervisor & Extism** é HTML/CSS/JS estático servido pelo FastAPI em `http://127.0.0.1:8000/cockpit` (também `/`), com CSP `script-src 'self'` e sem CDN. A API permanece a fonte de verdade.
