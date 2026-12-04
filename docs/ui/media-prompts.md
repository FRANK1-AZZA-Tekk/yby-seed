# YBY — templates de prompt de mídia (Nano Banana / Veo 3.1)

**Escopo:** marketing e documentação **apenas**. Fora do runtime (D12 / offline-first).  
Executar geração cloud só com **aprovação explícita de gasto**. Sem chaves no repo.

Identidade visual: [DESIGN.md](DESIGN.md) — monocromo industrial; sem glass/roxo/glow; sem Silicon Green no produto.

## Nano Banana (imagem)

Fórmula: `[Subject] + [Action] + [Location/context] + [Composition] + [Style]`

- Framing positivo (descrever o que deve aparecer).
- Termos de câmera: low angle, macro, medium shot, etc.
- Referências: anexar foto do hardware real quando possível.

### Template produto (watch)

```text
Subject: YBY Watch on a matte black desk, square 240px-class IPS face readable.
Action: Device idle, showing white monochrome clock digits on pure black bezel.
Location: Dim workshop bench, no neon props, no purple lighting.
Composition: Centered product hero, 4:5, clean negative space for headline overlay.
Style: Industrial documentary photo, hard key light, high contrast black and white
with one optional critical red LED only if battery warning is the story. No glassmorphism,
no glow, no green neon accents.
```

### Template cockpit / hub

```text
Subject: Laptop screen showing YBY cockpit PhoneBox UI.
Action: Status panel and action buttons visible, flat black UI, white text, 1px dividers.
Location: Local desk, privacy-first home lab, no cloud logos.
Composition: 16:9 desktop screenshot framing, UI legible, brand wordmark YBY top-left.
Style: Straightforward UI capture aesthetic, monochrome product design, Function over Form.
```

## Veo 3.1 (vídeo)

Fórmula: `[Cinematography] + [Subject] + [Action] + [Context] + [Style & Ambiance]`

Fluxo recomendado: gerar frame com Nano Banana → Veo image-to-video (ou first/last frame).

### Template demo curto (8s)

```text
Cinematography: Slow push-in, locked exposure, no whip pans.
Subject: YBY Watch on wrist / desk.
Action: Screen wakes to HOME clock, then a single confirmation tap on Action Row.
Context: Quiet indoor night desk, black surfaces, no RGB peripherals flashing.
Style & Ambiance: Industrial mono, subtle ambient room tone only if audio enabled;
no synthwave, no neon purple, no glass blur overlays.
```

### First / last frame

1. First: watch idle black face + white time.
2. Last: confirmation sheet APPROVED state, still monochrome.
3. Veo prompt: describe only the camera move and the UI state change between frames.

## Não fazer

- Não gerar assets que contradigam DESIGN.md.
- Não embutir geração no firmware, MQTT ou FastAPI.
- Não commitar binários pesados sem necessidade; preferir links ou `/opt/cursor/artifacts` em PRs de demo.
