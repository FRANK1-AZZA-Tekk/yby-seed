# U1 — Wireframes Excalidraw + draft de tokens

Entrega documental. **Não** há SPA nem dependências instaladas.

---

## 1. Artefatos Excalidraw

| Arquivo | Conteúdo |
|---|---|
| [assets/cockpit-phonebox.excalidraw](assets/cockpit-phonebox.excalidraw) | STATUS (GET) + ACTIONS (webhook) em moldura PhoneBox |
| [assets/watch-screens.excalidraw](assets/watch-screens.excalidraw) | Grade das 11 telas 240×240 |
| [assets/watch-home-status-confirm.excalidraw](assets/watch-home-status-confirm.excalidraw) | Detalhe HOME / STATUS / CONFIRM |

### Como abrir

1. Abra [https://excalidraw.com](https://excalidraw.com) (ou extensão Excalidraw).
2. Menu → **Open** → selecione o `.excalidraw`.
3. Não publicar o board em cloud compartilhada com PII/secrets.

### Embed (Markdown)

O GitHub renderiza preview limitado de `.excalidraw`. Preferência: linkar o arquivo no repo e, se necessário, exportar PNG localmente para PRs futuros (sem commit de binários nesta fase, salvo pedido).

```markdown
Wireframe cockpit: docs/ui/assets/cockpit-phonebox.excalidraw
Wireframe watch (mapa): docs/ui/assets/watch-screens.excalidraw
Wireframe watch (detalhe): docs/ui/assets/watch-home-status-confirm.excalidraw
```

---

## 2. Draft de tokens (web ↔ watch)

| Arquivo | Formato | Uso |
|---|---|---|
| [tokens.json](tokens.json) | JSON | Inventário machine-readable |
| [tokens.css](tokens.css) | CSS vars | Rascunho para U2+ |

Hex alinhados a `YBY_HEX_*` do watch. Tema light só como opcional documental.

---

## 3. Conteúdo dos wireframes (resumo)

### Cockpit

- Coluna esquerda: painel **STATUS** com 4 serviços + counts + `ok|degraded`.
- Coluna direita: três ações **Capture / Reindex / MQTT**.
- Nota: token opcional + bind localhost.

### Watch

- Grade 11 telas com status bar + action row.
- Detalhe: HOME (Status/Silenciar), STATUS (Voltar), CONFIRM (Cancelar/Confirmar HITL).
- Critical só em erro / bateria / safe mode.

---

## 4. Fora de escopo (U1)

- Install Base UI / React Aria / Phosphor / etc.
- Servir `tokens.css` no FastAPI.
- Alterar `yby_ui_theme.h`.
- Merge automático.

---

## 5. Critérios U1

- [x] Três `.excalidraw` versionados e JSON válidos
- [x] `tokens.json` + `tokens.css` alinhados à paleta 6 cores
- [x] Docs em PT-BR apontando SoT watch
- [x] Sem install / sem runtime
