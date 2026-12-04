# YBY — Checklist de prompt de design (espelho enhance-prompt)

Usar **antes** de pedir UI a um agente ou ferramenta de geração. Sempre anexar o bloco **DESIGN SYSTEM** a partir de [DESIGN.md](DESIGN.md).

## 1. Avaliar o pedido

| Elemento | Se faltar… |
|---|---|
| Plataforma | `web` (cockpit), `watch` (LVGL 240×240) ou ambos |
| Tipo de superfície | workspace / form / status / confirmation — **não** landing hero |
| Estrutura | seções numeradas (header, status, actions) |
| Estilo | “industrial monocromático, Function over Form” |
| Cores | hex do DESIGN.md (`bg`/`fg`/`muted`/`dim`/`line`/`critical`) |
| Componentes | button, panel, input, action row — nomes concretos |

## 2. DESIGN SYSTEM (REQUIRED)

Copiar tokens e Do's/Don'ts de [DESIGN.md](DESIGN.md). Em especial:

- 6 cores U0 apenas; Zero green `#00FF66` **fora** do produto.
- `shadow: none`; radius `2px`; touch web `48px`; watch ≥ `44px`.
- Sem glass, blur, roxo, glow, Inter obrigatório.

## 3. Amplificar sem quebrar o princípio

| Vago | Preferir |
|---|---|
| “menu no topo” | “header com marca YBY + lede curto; sem nav marketing” |
| “botão” | “primary CTA full-width altura 48px” ou “Action Row cancelar/confirmar” |
| “moderno / premium” | “flat industrial, alto contraste, divisores 1px” |
| “dark mode glass” | **rejeitar** — usar painel flat `bg` + borda `line` |

Não amplificar “vibes” que peçam glassmorphism, gradients de marca ou neon.

## 4. Estrutura sugerida (cockpit)

```text
1. Header: marca YBY + uma frase de suporte
2. Banner de conexão / status (role=status)
3. Auth / token se necessário
4. Layout: StatusPanel | ActionsPanel
5. Erros com role=alert e critical só quando real
```

## 5. Watch

- Uma pergunta, uma ação principal.
- Status bar 28px; Action Row 48px.
- Estados de voz: LISTENING / PROCESSING / RESPONDING — tipografia, sem gradiente.

## 6. Mídia (opcional)

Imagem/vídeo de marketing: ver [media-prompts.md](media-prompts.md). Nunca no runtime do produto.
