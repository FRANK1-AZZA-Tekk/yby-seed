# Contratos Watch — Módulo C (T-Watch S3 Plus)

> **Status:** W0 = contratos + docs no `yby-seed`. Firmware, LVGL, PMU e flash ficam no [yby-watch](https://github.com/FRANK1-AZZA-Tekk/yby-watch).  
> Código do contrato: [`src/yby/audio/schemas.py`](../src/yby/audio/schemas.py).  
> Decisão: **D16** (adendo a D15). Princípio: Watch = cliente fino; PC Hub = cérebro.

Este documento é a especificação canônica dos **contratos hub-side**. Não autoriza árvore `firmware/` neste repositório.

---

## 1. Fronteira

| Camada | Onde |
|---|---|
| Schemas MQTT / Pydantic | `yby-seed` (`src/yby/audio/schemas.py`) |
| Ponte hub (`TWatchBridge`, HIL) | fatias futuras W1–W3 no `yby-seed` |
| Firmware ESP-IDF / LVGL / energia / háptico | **só** `yby-watch` |
| Flash / backup USB | W2 (scripts apontando ao `yby-watch`) + HITL |

```text
[T-Watch — yby-watch]                 [PC Hub — yby-seed]
  UI / PMU / háptico                  schemas + (futuro) TWatchBridge
  transporte: ver §3.1                CognitiveRouter + PrivacyGate
  display_text / haptic_pulse   ◀────  TWatchCommand
```

---

## 2. Tópicos MQTT (QoS 1) — contrato hub-side (alvo)

| Tópico | Constante | Direção | Payload |
|---|---|---|---|
| `yby/audio/state` | `TOPIC_AUDIO_STATE` | Hub → Watch (retain) | `AudioStateEvent` |
| `yby/nodes/twatch/cmd` | `TOPIC_TWATCH_CMD` | Hub → Watch | `TWatchCommand` |
| `yby/nodes/twatch/telemetry` | `TOPIC_TWATCH_TELEMETRY` | Watch → Hub | `TWatchTelemetry` |
| `yby/nodes/twatch/voice` | `TOPIC_TWATCH_VOICE` | Watch → Hub | `TWatchVoiceEnvelope` |

### 2.1 Aliases legados (não SoT)

| Alias legado | Equivalente canônico | Quem ainda pode emitir |
|---|---|---|
| `yby/watch/vibrate` | `yby/nodes/twatch/cmd` com `command=haptic_pulse` | yby-core `vibrate_watch` (ponte → canônico) |
| `yby/watch/*` (genérico) | `yby/nodes/twatch/*` | Evitar em código novo |

SoT de payloads/tópicos = este documento + `src/yby/audio/schemas.py`. O orch LangGraph em **yby-core** deve publicar no canônico; aliases só com dual-publish transitório documentado.

Cockpit MQTT (`yby/cockpit/*`) é árvore **separada** (UI PhoneBox) — não misturar com Watch.

---

## 3. Escolhas arquiteturais (1A–6A)

- **1A (alvo de contrato):** Wi-Fi STA + MQTT; broker primário PC Hub (`1883`); failover Xiaomi 12 opcional.
- **2C:** sem mic/amp no pulso no MVP; atalhos com `transcript`, `audio_b64=null`, `sensitivity="private"`.
- **3A:** UI LVGL no `yby-watch`. **Produto (U0 / `DESIGN.md`):** monócromo `YBY_HEX_*` (sem Silicon Green). A tríade Zero UI `#0D0D0D` / `#F5F5F2` / `#00FF66` é **legado** de vault/contratos antigos — não usar verde neon como token de produto no cockpit nem no watch.
- **4A:** energia `AXP2101` (light/deep sleep) no `yby-watch`.
- **5A:** háptico `DRV2605` no `yby-watch`; hub dispara via `command="haptic_pulse"`.
- **6A:** backup/flash com HITL; path de firmware = repo `yby-watch`, não `yby-seed/firmware/`.

### 3.1 Transporte — alvo vs firmware atual

| Fase | Transporte | Onde |
|---|---|---|
| **Atual (MVP firmware)** | BLE-first (pareamento, sync, fila offline NVS); Wi‑Fi/LoRa/GPS off por política de safe-mode | `yby-watch` |
| **Alvo (contrato 1A)** | Wi‑Fi STA + MQTT nos tópicos da §2; schemas Pydantic deste doc | hub `yby-seed` + fase MQTT no watch |

Não implementar MQTT/Wi‑Fi no binário sem fatia dedicada + HITL. Até lá, o hub trata BLE como bridge operacional e MQTT como SoT de **payload/tópicos**. Accent de comando: preferir U0 (`#FFFFFF` / `#000000` / cinzas); ver §4.

---

## 4. Contratos Pydantic (resumo)

### `AudioStateEvent`

`state ∈ {listening, thinking, speaking, idle}`; `source_node` padrão `desktop-yby`.

### `TWatchTelemetry`

`device_id`, `battery_pct` 0–100, `charging`, `wifi_rssi` opcional, `state`, `timestamp`.

### `TWatchCommand`

`command ∈ {display_text, haptic_pulse, set_state, ping}`; `text` ≤ 160; `accent_color` **default U0** `#FFFFFF`. Aceita U0 `{#FFFFFF, #000000, #8A8F98, #3A3F46, #1A1D21}` e legado Zero `{#F5F5F2, #0D0D0D, #00FF66}` (leitura/inbound). **Não escrever** `#00FF66` em código novo ([ui/DESIGN.md](ui/DESIGN.md)).

### `TWatchVoiceEnvelope`

Sempre `sensitivity="private"`. MVP: `transcript` preenchido, `audio_b64=null`.

---

## 5. YBY Agent Feed (hub → wearable / deck)

SoT de payload no seed. A tela LVGL (T-Watch S3 Plus e CyberTupã / YBYdeck) **não** mora aqui (D16): o device só assina e publica MQTT no Mosquitto local.

| Tópico | Direção | Payload |
|---|---|---|
| `yby/feed/nodes/{node_id}/cards` | Hub → nó | `FeedCard` compacto, ≤ 512 bytes |
| `yby/feed/broadcast` | Hub → todos | o mesmo `FeedCard` |
| `yby/feed/nodes/{node_id}/actions` | Nó → hub | `{"id","decision","node"}` |
| `yby/telemetry/{node_id}` | Nó → hub | `{"online":true}` |

`node_id` estável: `twatch-s3` (LILYGO T-Watch S3 Plus) e `ybydeck` (CyberTupã / YBYdeck). O deck lista presença de `pc-hub`, `xiaomi-12`, `twatch-s3`, `yby-glass`.

Regras que o firmware reproduz (testadas em `tests/yby/test_feed.py`):

- Fila circular de **5** cards; o sexto expulsa o mais antigo. Um card por vez no relógio (swipe). No deck, até **4** recentes à esquerda e o detalhe à direita; o encoder gira a seleção e um clique envia `approve`.
- `cat` `alert` ou `suggestion` pede um pulso curto no DRV2605. `info` não vibra.
- Reconexão MQTT: `mqtt_backoff_ms` (1 s, 2 s, 4 s… teto 30 s). A função só devolve o atraso; não bloqueia.
- Ponto de status no topo: online / offline. Sem animação.
- Botões no tema U0 (`YBY_HEX_*`): APROVAR é texto preto sobre branco; DISPENSAR é cinza `#8A8F98`. Sem `#00FF66`.

Publicação local: `POST /api/v1/feed/cards` no hub (loopback). O nó não chama HTTP.

## 6. Fora de escopo (W0)

- Implementação de `TWatchBridge`, CLI USB, HIL QA (W1–W3).
- Qualquer código C/C++/PlatformIO/ESP-IDF neste repo.
- Compose / Docker / Archive / delete de branches.
- Merge do monólito #150.
