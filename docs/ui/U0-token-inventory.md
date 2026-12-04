# U0 — Inventário de tokens de design

**SoT wearable:** `yby-watch/components/yby_ui/src/yby_ui_theme.h` + `docs/design-system.md`.  
**SoT agent-facing (web):** [DESIGN.md](DESIGN.md).  
**Draft / espelho:** [tokens.json](tokens.json) / [tokens.css](tokens.css); SPA consome cópia em `ui/cockpit/src/styles/tokens.css`.

Princípio: Function over Form; contraste alto; zero roxo/glow genérico.

**Legado (não produto):** paleta Zero UI / Silicon Green `#00FF66` em vault e contratos antigos — não é token canônico; não usar no cockpit nem no watch.

---

## 1. Cores (paleta estrita — 6 tokens)

| Token YBY | Hex | Papel | Contraste alvo |
|---|---|---|---|
| `color.bg` | `#000000` | Fundo | — |
| `color.fg` | `#FFFFFF` | Texto primário / CTA | FG on BG ≈ 21:1 |
| `color.muted` | `#8A8F98` | Secundário / meta | ≥ 4.5:1 em BG |
| `color.dim` | `#3A3F46` | Inativo / borda sec. | UI não-texto |
| `color.line` | `#1A1D21` | Divisores / flat sec. | UI |
| `color.critical` | `#FF3B30` | Erro / bat crítica / SOS | só estados críticos |

### Regras

- Nenhuma outra cor no watch (`components/yby_ui/src/`).
- Critical **nunca** como decoração.
- Cockpit web futuro: mesma família; tema “claro” **não** é default do PhoneBox (device escuro); se houver tema claro, documentar em U2 com contraste ≥ WCAG AA.

### Light draft (só docs — não usar no watch)

| Token | Hex | Nota |
|---|---|---|
| `color.bg.light` | `#F7F7F8` | Opcional hub desktop |
| `color.fg.light` | `#111113` | |
| `color.line.light` | `#E4E4E7` | |
| `color.critical` | `#FF3B30` | Inalterado |

---

## 2. Tipografia

| Camada | Watch (LVGL) | Cockpit draft (CSS) |
|---|---|---|
| Display | Dot-matrix 5×7 | `font-family: ui-monospace` + tracking largo (logo/hora) |
| Body | Montserrat 16 / 14 | `system-ui, "Segoe UI", sans-serif` — **sem** Inter/Roboto obrigatório |
| Meta | unscii 8 | `ui-monospace, monospace` uppercase |

Tamanhos draft web: `12 / 14 / 16 / 20` px. Evitar mais de 3 tamanhos por view.

---

## 3. Espaçamento e grid

| Token | Watch | Draft CSS |
|---|---:|---|
| `space.1` | 8 px (`MARGIN` / `ACTION_GAP`) | `--yby-space-1: 8px` |
| `space.2` | 10 px (`PAD_X`) | `--yby-space-2: 10px` |
| `space.3` | 28 px (status bar) | `--yby-space-3: 28px` |
| `space.4` | 44–52 px (touch / action) | `--yby-space-4: 48px` |
| `radius` | 2 px | `--yby-radius: 2px` |
| `touch.min` | 44 px (físico; ações 48–50) | `--yby-touch-min: 48px` (web WCAG/tap) |

Cockpit PhoneBox (mobile): largura útil ~360 CSS px; actions full-width ≥ 48 px altura. Watch mantém piso físico 44 px por DPI/tela.

---

## 4. Movimento

| Token | Valor | Uso |
|---|---|---|
| `motion.fast` | 120 ms | press feedback web |
| `motion.base` | 200 ms | drawer/sheet |
| `motion.watch` | n/a React | FSM LVGL / shell idle |

Sem bounce exagerado; preferir CSS transitions a libs de spring (U2+).

---

## 5. Elevação / sombra

**Proibido** no watch. No draft web: `shadow: none`; hierarquia por `line` / `dim`, não por sombra.

---

## 6. Sincronização watch ↔ web

| Passo | Responsável |
|---|---|
| Mudança de hex no watch | PR `yby-watch` + atualizar este inventário e `tokens.*` no seed |
| Mudança só no draft web | Não alterar `yby_ui_theme.h` sem revisão firmware |
| Geração automática Style Dictionary | **U2+** / futuro — não nesta entrega |

---

## 7. Critérios U0 tokens

- [x] 6 cores inventariadas com hex canônicos
- [x] Tipografia / espaço / touch documentados
- [x] Draft light marcado como opcional e fora do watch
- [x] Sem install / sem runtime
