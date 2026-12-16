# U2 — Relatório de validação (SPA cockpit)

## Ambiente

- Pacote: [`ui/cockpit/`](../../ui/cockpit/)
- Stack: §3 Base UI only (sem `react-aria-components`; Lighthouse só via `npx`)
- Pins: ver `ui/cockpit/package.json` + lockfile
- `npm audit`: **0 vulnerabilities**

## Testing Library / Vitest

```text
cd ui/cockpit && npm test
Test Files  1 passed (1)
Tests       3 passed (3)
```

Casos:

1. Render C-STATUS a partir de mock `GET /status`
2. C-AUTH grava token em `sessionStorage` e envia `Authorization`
3. C-ACTIONS `capture_inbox` via React Hook Form + zod

## Build

```text
npm run build
JS ~349 kB / ~110 kB gzip · CSS ~4 kB
Phosphor via imports `dist/ssr/*` (175 módulos no bundle)
```

## Lighthouse (`npx`, preview `127.0.0.1:4173`)

| Categoria | Score |
|---|---|
| Performance | **100** |
| Accessibility | **100** |

Artefato JSON: `/opt/cursor/artifacts/u2-lighthouse.json`.

## Seed gates

| Gate | Resultado |
|---|---|
| `make doctor` | PASS |
| `make lint` | PASS |
| `make test` / `pytest tests -q` | 1444 passed, 5 skipped (2026-12-16 @ `3ae31ed`) |

## PRIVACY / runtime

- Proxy e preview só em `127.0.0.1`
- Token só em `sessionStorage`
- Sem alteração em `src/yby/cockpit/` (FastAPI) nem watch LVGL
- Zero Archive/delete

## Próximo passo

Integração end-to-end com o hub FastAPI real (`:8000`) — token, capture/reindex/mqtt em ambiente com serviços locais.
