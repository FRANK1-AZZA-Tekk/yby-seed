# U0 — Mapa de telas (cockpit + wearable)

Status: **documental**. Descreve o que existe hoje e o que é proposta de UI futura.

Referências de código:

- Cockpit: `src/yby/cockpit/` (`api.py`, `schemas.py`, `service.py`)
- Watch: repo `yby-watch` — `components/yby_ui/` (11 telas)

---

## 1. Cockpit PhoneBox (yby-seed)

### 1.1 Superfície atual (API — não há tela web)

| “Tela” lógica | Endpoint | Papel | Entrada | Saída |
|---|---|---|---|---|
| Status | `GET /api/v1/cockpit/status` | Health compacto do hub | Header token opcional | `ok`/`degraded`, serviços, counts |
| Capture inbox | `POST /api/v1/cockpit/webhook` `capture_inbox` | Grava nota no vault | `note`, `title?`, `tags?` | paths / confirmação |
| Reindex | `POST .../webhook` `trigger_reindex` | Reindex Obsidian RAG | `force_reindex?` | files_indexed / skipped |
| Publish MQTT | `POST .../webhook` `publish_mqtt` | Pub local sob `yby/cockpit/` | `mqtt_topic`, `mqtt_payload?` | topic publicado |

Auth: `YBY_COCKPIT_TOKEN` opcional (C1). Preferir bind `127.0.0.1`.

### 1.2 Telas web propostas (futuro U2 — **não implementadas**)

| ID | Nome | Fonte | Prioridade | Notas |
|---|---|---|---|---|
| C-STATUS | Painel status | GET status | P0 | Cards de serviço + degraded |
| C-ACTIONS | Ações táteis | webhook | P0 | 3 botões; confirmação HITL se risco |
| C-AUTH | Token local | env / settings UI | P0 | Nunca enviar token a cloud |
| C-INBOX | Formulário captura | capture_inbox | P1 | Markdown curto |
| C-REINDEX | Progresso reindex | trigger_reindex | P1 | Mostrar skipped/indexed |
| C-MQTT | Publicar ação | publish_mqtt | P1 | Topic allowlist `yby/cockpit/` |
| C-MESH | Grafo de nós | opcional | P2 | Fora do MVP PhoneBox |

Fluxo PhoneBox (hoje, via cliente HTTP no Moto Edge):

```text
[PhoneBox UI nativa / app]
        │  HTTPS/HTTP localhost (túnel local)
        ▼
[PC Hub FastAPI /api/v1/cockpit/*]
        ├── vault Obsidian
        ├── indexer RAG
        └── MQTT yby/cockpit/*
```

---

## 2. Wearable YBY Watch (yby-watch)

Paleta estrita **6 cores**; display **240×240**; toque **≥ 44 px**.

### 2.1 Inventário das 11 telas

| # | Enum | Objetivo | Ações principais | Crítico? |
|---|---|---|---|---|
| 1 | `BOOT` | Identidade + diagnóstico | auto → HOME ou SAFE_MODE | se ERROR |
| 2 | `HOME` | Relógio + HUD | Status, Silenciar | bat ≤15% |
| 3 | `STATUS` | Resumo sistema | Voltar HOME | — |
| 4 | `NOTIFICATION` | Alerta curto | Primária / Dispensar | — |
| 5 | `CONFIRMATION` | HITL MCP | Cancelar / Confirmar | — |
| 6 | `ERROR` | Falha + sugestão | Ignorar / Reiniciar | sim |
| 7 | `OFFLINE` | Fila NVS | Retry / Voltar | — |
| 8 | `FOCUS` | Timer foco | Encerrar | — |
| 9 | `VOICE_OVERLAY` | Overlay passivo v0.1 | Fechar | — |
| 10 | `SAFE_MODE` | Degradado | Reiniciar | sim |
| 11 | `DIAGNOSTIC` | Suite testes | Run / Voltar | falhas |

### 2.2 Transições relevantes (FSM / shell)

```text
BOOT ──► HOME ◄── STATUS / NOTIF / OFFLINE / FOCUS / VOICE / DIAG
           │
           ├── idle / gesto ──► BODY (tela off) ──► SLEEP
           ├── CONFIRM (MCP) ──► hold idle (C4 guards)
           └── ERROR / SAFE_MODE (crítico)
```

Detalhe visual canônico: `yby-watch/docs/design-system.md`.

---

## 3. Critérios U0

- [x] Cockpit mapeado como API (sem inventar SPA existente)
- [x] 11 telas watch listadas com enums reais
- [x] Futuro U2 marcado como futuro
- [x] Sem alteração de runtime
