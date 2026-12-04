---
name: YBY Industrial Monochrome
version: "1.0.0"
description: >-
  Function over Form. Assistente/wearable local-first: paleta estrita de 6 cores,
  flat, sem glass/glow. SoT web em yby-seed; SoT hex wearable em yby-watch.
omitted:
  - Elevation & Depth
colors:
  bg: "#000000"
  fg: "#FFFFFF"
  muted: "#8A8F98"
  dim: "#3A3F46"
  line: "#1A1D21"
  critical: "#FF3B30"
  bgLight: "#F7F7F8"
  fgLight: "#111113"
  lineLight: "#E4E4E7"
typography:
  display:
    fontFamily: ui-monospace, SFMono-Regular, Menlo, monospace
    fontSize: 20px
    fontWeight: "600"
    letterSpacing: 0.06em
  body:
    fontFamily: system-ui, "Segoe UI", sans-serif
    fontSize: 16px
    fontWeight: "400"
    lineHeight: 1.4
  body-sm:
    fontFamily: system-ui, "Segoe UI", sans-serif
    fontSize: 14px
    fontWeight: "400"
  meta:
    fontFamily: ui-monospace, SFMono-Regular, Menlo, monospace
    fontSize: 12px
    fontWeight: "600"
    letterSpacing: 0.04em
rounded:
  DEFAULT: 2px
spacing:
  unit: 8px
  pad-x: 10px
  status-bar: 28px
  action: 48px
  touch-min-web: 48px
  touch-min-watch: 44px
  phonebox-width: 360px
  watch-screen: 240px
motion:
  fast:
    duration: 120ms
    easing: ease
  base:
    duration: 200ms
    easing: ease
components:
  button:
    height: "{spacing.touch-min-web}"
    rounded: "{rounded.DEFAULT}"
    backgroundColor: "{colors.line}"
    textColor: "{colors.fg}"
    borderColor: "{colors.dim}"
  button-primary:
    backgroundColor: "{colors.fg}"
    textColor: "{colors.bg}"
    borderColor: "{colors.fg}"
  button-critical:
    backgroundColor: "{colors.critical}"
    textColor: "{colors.fg}"
    borderColor: "{colors.critical}"
  panel:
    backgroundColor: "{colors.bg}"
    borderColor: "{colors.line}"
    padding: "{spacing.pad-x}"
  input:
    height: "{spacing.touch-min-web}"
    backgroundColor: "{colors.bg}"
    textColor: "{colors.fg}"
    borderColor: "{colors.dim}"
    rounded: "{rounded.DEFAULT}"
  focus-ring:
    outlineColor: "{colors.fg}"
    outlineWidth: 2px
    outlineOffset: 2px
---

# Design System: YBY Industrial Monochrome

## Overview

YBY é assistente e wearable de IA **local-first**, com privacidade, baixo custo e modularidade. A identidade visual é **industrial monocromática**: preto absoluto, branco, cinzas frios e um único vermelho crítico. Hierarquia vem de tipografia, divisores `1px` e contraste — nunca de sombra, blur ou glow.

Princípio: **Function over Form**. O cockpit abre como workspace (status + ações), não como landing com hero. O watch é cliente fino LVGL (`240×240`), sem React no device.

**SoT de cor do produto:** macros `YBY_HEX_*` em `yby-watch` (`components/yby_ui/src/yby_ui_theme.h`) e espelho CSS `--yby-*` em `ui/cockpit/src/styles/tokens.css`. Este `DESIGN.md` é a SoT narrativa/agent-facing para o ecossistema web; hex canônicos não divergem do watch.

**Fronteira de legado:** a paleta “Zero UI” (Obsidian / Silicon Green `#00FF66` / Titanium Gray) em vault e contratos antigos **não** é token de produto. Não usar verde neon no cockpit nem no watch.

## Colors

Seis tokens de produto (tema escuro default = PhoneBox / watch):

| Token | Hex | Papel | Contraste |
|---|---|---|---|
| `bg` | `#000000` | Fundo | — |
| `fg` | `#FFFFFF` | Texto / CTA primário | ≈ 21:1 em `bg` |
| `muted` | `#8A8F98` | Secundário / meta | ≥ 4.5:1 em `bg` |
| `dim` | `#3A3F46` | Inativo / borda sec. | UI não-texto |
| `line` | `#1A1D21` | Divisores / flat sec. | UI |
| `critical` | `#FF3B30` | Erro / bateria crítica / SOS | só estados críticos |

Light draft (`bgLight` / `fgLight` / `lineLight`) é **opcional** para hub desktop; **proibido** no watch.

Regras:

- Nenhuma outra cor no produto (incluindo pressed/hover).
- `critical` nunca como decoração.
- Proibido: roxo, neon, gradientes de marca, glass (`backdrop-filter`), Silicon Green `#00FF66`.

## Typography

No máximo **2 famílias** e **3 tamanhos de body** (12 / 14 / 16); display/brand 20px isento do limite de body.

| Camada | Web | Watch (LVGL) |
|---|---|---|
| Display | `ui-monospace`, tracking largo, uppercase (marca/hora) | Dot-matrix 5×7 |
| Body | `system-ui` 16 / 14 | Montserrat 16 / 14 |
| Meta | `ui-monospace` 12 uppercase | unscii 8 |

Sem Inter/Roboto obrigatório. Cockpit pode usar `ALL CAPS` em meta técnica (terminal/tool), alinhado ao watch.

## Layout & Spacing

Grid base **8px**. Tokens: `8 / 10 / 28 / 48`.

- Cockpit PhoneBox: largura útil ~360 CSS px; hub desktop fluido (`max-width: 960px`), duas colunas ≥720px.
- Watch: tela `240×240`; margem 8; pad texto 10; status bar 28; action row 48.
- Touch: web **`--yby-touch-min: 48px`**; watch físico **≥44px** (`YBY_UI_TOUCH_MIN_PX`), botões de ação tipicamente 48–50px.
- Sem cards aninhados; painéis flat com borda `line`.

## Elevation & Depth

**Omitido de propósito.** `shadow: none` em web e watch. Profundidade só por `line` / `dim` e tipografia. Atmospheric Glass e glassmorphism são **rejeitados** como visual YBY (formato `DESIGN.md` aproveitado; estética não).

## Shapes

`radius: 2px` máximo. Sem pills arredondados, sem `rounded-xl`. Bordas `1px` sólidas.

## Motion & Micro-interaction

| Token | Valor | Uso |
|---|---|---|
| `motion.fast` | 120ms | press / hover border |
| `motion.base` | 200ms | sheet/drawer futuro |
| Watch | FSM / haptics | sem CSS |

Animar só `border-color`, `background`, `opacity`, `transform`. Nunca `transition: all`. Honrar `prefers-reduced-motion: reduce` (web: desligar transitions). Sem scroll-driven drama no cockpit; sem bob idle loops.

Sinal de estado de IA (ouvindo / pensando / pronto): mínimo e utilitário — tipografia/meta + pill monocromático; sem gradiente “energia” de marca.

## Voice & Content Strategy

- Direto: o que o hub/watch faz agora.
- Sem filler (“seamless”, “elevate”, “reimagined”).
- Uma pergunta / uma ação principal por tela no watch.
- Cockpit: brand `YBY` visível; lede curto; workspace imediato.

## Components

- **Button:** altura ≥48 web; primary = invert `fg`/`bg`; critical = fill vermelho; disabled opacity 0.45.
- **Panel:** borda `line`, gap `space-2`, título meta uppercase muted.
- **Input:** mesma altura touch; fundo `bg`; foco com ring `fg` 2px offset 2px (`:focus-visible`).
- **Banner / status:** `role="status"` / `role="alert"`; tom warn usa borda critical.
- **Watch Action Row:** 1 botão full-width 224×48 ou par 108×48; pressed monocromático.

## Do's and Don'ts

**Do**

- Manter as 6 cores `YBY_HEX_*` sincronizadas entre watch, `tokens.css` e este arquivo.
- Preferir workspace-first no cockpit; checklist a11y (contraste AA, touch 48 web, foco teclado, labels).
- Injetar este DESIGN SYSTEM em prompts de UI (`PROMPT-CHECKLIST.md`).

**Don't**

- Não copiar Atmospheric Glass (blur, alpha glass, roxo/rosa, Inter, sombra soft).
- Não introduzir Zero green `#00FF66` nem glow neon no produto.
- Não instalar skills Google (`npx`, Puppeteer) no repo sem auditoria; usar só como método.
- Não alterar runtime FastAPI/firmware por mudança só de docs de design.
