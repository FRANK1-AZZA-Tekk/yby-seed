# U2 — Auditoria de dependências (SPA cockpit)

**Status:** stack §3 **instalada** em `ui/cockpit/` (Base UI only; pins com `npm audit` = 0).  
**Princípio:** Function over Form · local-first · sem cloud por padrão.  
**Escopo:** docs + SPA mínima; runtime FastAPI/LVGL intactos.  
**SHA base docs:** `0f214f6` (#206). SPA: branch `cursor/ui-u2-spa-eda5`.

---

## 1. Revisão U1 (pré-requisito)

| Artefato | Veredito |
|---|---|
| [U1-wireframes.md](U1-wireframes.md) | OK — cockpit PhoneBox + grade watch |
| [assets/cockpit-phonebox.excalidraw](assets/cockpit-phonebox.excalidraw) | OK — C-STATUS + C-ACTIONS |
| [assets/watch-screens.excalidraw](assets/watch-screens.excalidraw) | OK — 11 telas (referência; fora do código SPA) |
| [assets/watch-home-status-confirm.excalidraw](assets/watch-home-status-confirm.excalidraw) | OK — detalhe HOME/STATUS/CONFIRM |
| [tokens.json](tokens.json) / [tokens.css](tokens.css) | OK — 6 cores espelham `YBY_HEX_*` do watch |
| Runtime FastAPI / LVGL | Intactos — U1 documental |

**SPA U2 mínima (após install aprovado) mapeia:** C-STATUS, C-ACTIONS, C-AUTH (token local).  
**Fora desta fatia:** C-MESH, alteração de `src/` Python, firmware watch, Archive/delete.

---

## 2. Método da auditoria

1. Inventário dos candidatos pedidos (Base UI, React Aria, RHF, Phosphor, RTL, Lighthouse) + toolchain Vite/TS/Vitest.
2. Metadados npm registry (licença, versão, `unpackedSize`, depreciação) — artefato bruto: `/opt/cursor/artifacts/u2-dep-audit-raw.json`.
3. `npm audit` isolado (fora do repo) sobre o conjunto proposto — **0 vulnerabilidades** (`u2-npm-audit.txt`).
4. Critérios: licença permissiva (MIT/Apache-2.0), manutenção ativa, tamanho/bundle, ausência de telemetria cloud, alinhamento PRIVACY + D1–D15.

---

## 3. Stack fechada recomendada (após aceite)

Local sugerido: `ui/cockpit/` (pacote Vite separado). **Não** altera runtime seed/watch.

### 3.1 Produção

| Pacote | Pin | Licença | Unpacked (aprox.) | Manutenção | Veredito |
|---|---|---|---|---|---|
| `react` | `19.2.x` | MIT | ~0,2 MB | Alta | **APROVAR** |
| `react-dom` | `19.2.x` | MIT | ~8 MB | Alta | **APROVAR** |
| `@base-ui/react` | `1.9.x` | MIT | ~10 MB | Alta (MUI) | **APROVAR** — headless primário |
| `react-hook-form` | `7.92.x` | MIT | ~1,7 MB | Alta | **APROVAR** |
| `zod` | `4.x` | MIT | ~6 MB | Alta | **APROVAR** — validação local |
| `@hookform/resolvers` | `7.x` | MIT | ~1,2 MB | Alta | **APROVAR** |
| `@phosphor-icons/react` | `2.1.x` | MIT | ~33 MB full | Alta | **APROVAR com subset** — import ícone a ícone |

### 3.2 Desenvolvimento / teste

| Pacote | Pin | Licença | Veredito |
|---|---|---|---|
| `vite` | `7.x` ou `8.x` estável no lock | MIT | **APROVAR** |
| `@vitejs/plugin-react` | compatível Vite | MIT | **APROVAR** |
| `typescript` | **`5.9.x`** (não `7.x` canary/latest) | Apache-2.0 | **APROVAR** |
| `vitest` + `jsdom` | linha estável | MIT | **APROVAR** |
| `@testing-library/react` + `user-event` + `jest-dom` | latest estável | MIT | **APROVAR** |

### 3.3 Auditoria / CI (não em `dependencies`)

| Ferramenta | Veredito |
|---|---|
| Lighthouse | **NÃO** adicionar ao `package.json` — usar `npx lighthouse` / job CI pontual (~19 MB unpacked) |

---

## 4. Rejeitar / adiar

| Item | Motivo |
|---|---|
| `@base-ui-components/react` | **Deprecated** — renomeado para `@base-ui/react` |
| `react-aria-components` + Base UI juntos (v1) | Duplica stack a11y (~166 KB + ~283 KB gz típicos) — custo vs Function over Form |
| `react-aria` (meta-pacote) | ~15 MB unpacked; desnecessário se Base UI for primário |
| `typescript@7` latest npm | Linha nova; pin `5.9.x` até estabilizar tooling |
| Lighthouse como dependency | Dev/CI only via `npx` |
| Mantine / Chakra / daisyUI / Uppy / analytics SDKs | Fora do escopo; risco de forma e cloud |
| Qualquer SDK cloud / telemetria | Viola PRIVACY (default off) e local-first |

**Nota sobre o pedido “Base UI + React Aria”:** na v1 da SPA, **Base UI é o primário**. React Aria Components fica **adiado**; se um primitivo específico faltar, reavaliar um pacote `@react-aria/*` pontual (não o meta-pacote) em nova auditoria.

---

## 5. CVE / segurança

- `npm audit` (conjunto proposto, ambiente isolado): **found 0 vulnerabilities**.
- Nenhuma dependência candidata exige rede em runtime da SPA além do hub local (`127.0.0.1`).
- Token cockpit: só `localStorage`/`sessionStorage` ou campo em memória; nunca enviar a terceiros (C-AUTH / PRIVACY).

---

## 6. Controles de governança (pós-aceite)

| Regra | Como cumprir |
|---|---|
| Sem alterar runtime FastAPI | SPA só consome `/api/v1/cockpit/*` via proxy Vite → loopback |
| Sem alterar LVGL / watch | Zero commits em firmware; tokens só espelho CSS |
| Sem cloud por padrão | Bind `127.0.0.1`; sem analytics |
| Sem Archive / delete | Só adição sob `ui/cockpit/` + docs |
| Sem merge sem CI verde | PR separado; merge só com checks OK |
| D1–D15 / PRIVACY | Sem telemetria; vault/memória intactos; D12 local-first |

---

## 7. Plano de validação (após install)

1. `make doctor` / `make lint` / `make test` (seed) — não devem regredir.
2. Em `ui/cockpit/`: `npm test` (Vitest + Testing Library) — C-STATUS, C-ACTIONS, C-AUTH.
3. Lighthouse (perf + a11y) via `npx` em build `preview` local.
4. Checklist final + próximo passo: integração real com API FastAPI (já no escopo de “próximo”, não desta auditoria).

---

## 8. Aceite explícito requerido

Responda **aprovando o install** da **stack fechada da §3** (com Base UI primário e **sem** `react-aria-components` na v1), ou indique variante:

- `APROVAR INSTALL — stack §3 (Base UI only)`
- `APROVAR INSTALL — stack §3 + react-aria-components` (aceita custo de bundle)
- `REJEITAR` / ajustes

Até uma dessas respostas, **nenhum** `npm install` / scaffold de SPA no repositório.

---

## 9. Checklist deste gate

- [x] Revisão U1 (wireframes + tokens)
- [x] Auditoria licença / tamanho / manutenção / CVE
- [x] Relatório versionado neste arquivo
- [x] Aceite explícito (implementação do veredito supply chain)
- [x] Install + SPA + testes (Vitest/RTL em `ui/cockpit`)
- [x] Lighthouse (perf 100 / a11y 100) + RTL verdes
- [x] doctor/lint/test seed verdes
