# YBY Agent Feed & Extensões Plugáveis

> Arquitetura local-first inspirada em padrões de modularidade (skills / plugins / models / harnesses) e Feed agêntico unificado — adaptada à soberania offline do YBY.

## Princípios

1. **Offline-first:** roteamento LLM via Ollama + LiteLLM local; nuvem só com perfil explícito e payload não-sensível (D12).
2. **Hardware via Mosquitto:** telemetria e ações sob `yby/#` — nunca gateways proprietários.
3. **HITL determinístico:** skills/plugins **não** auto-aprovam; cards do Feed exigem approve/dismiss.
4. **Identidade visual do produto:** cockpit usa monócromo U0 (`docs/ui/DESIGN.md`). A paleta Zero UI (Obsidian / Silicon Green `#00FF66`) é **legado de vault**, não token de produto (`yby-core.mdc`).

## Camadas plugáveis

| Camada | Catálogo | Contrato Python |
|---|---|---|
| `skills/` | receitas Markdown/YAML | `SkillManifest` |
| `plugins/` | conectores locais | `PluginManifest` |
| `models/` | perfis Ollama/LiteLLM | `ModelProfile` |
| `harnesses/` | executores agênticos | `HarnessManifest` |

Validação e política: `src/yby/extensions/` (`ExtensionRegistry`, `offline_safe`).

Sob **`offline_strict=true`**, qualquer manifesto com `offline_safe=false` (ou plugin com `requires_network=true`) é **bloqueado** (`OfflinePolicyError`).

## Agent Feed

### Persistência

- SQLite WAL em `logs/yby_feed.sqlite3` (padrão; path injetável em testes).
- Código: `src/yby/feed/store.py`.

### MQTT

- Prefixo: `yby/feed/#`
- Saída: projeção compacta em `yby/feed/card/<id>` + resumo `yby/feed/pending`.
- Entrada (propostas): `yby/feed/propose/<node_id>` → sempre card `pending` via `FeedService` (MQTT não aprova).
- Ingestão legada/HTTP: `FeedService.ingest_mqtt_payload(topic, payload)`.
- **Broker:** fora de loopback (`127.0.0.1` / `::1`), o Mosquitto (ou equivalente) **deve** exigir autenticação e ACL nos tópicos `yby/feed/#`. O Agent Feed valida schema/allowlist no hub, mas **não substitui** a autenticação/ACL do broker.

### HTTP (FastAPI)

Montado em `create_mesh_app(..., feed_service=...)`:

| Método | Rota | Papel |
|---|---|---|
| `GET` | `/api/v1/feed` | lista cards |
| `POST` | `/api/v1/feed` | cria card |
| `POST` | `/api/v1/feed/events` | ingere evento (simula MQTT) |
| `GET` | `/api/v1/feed/{id}` | detalhe |
| `POST` | `/api/v1/feed/{id}/approve` | confirmação em 1 toque |
| `POST` | `/api/v1/feed/{id}/dismiss` | descarta |
| `POST` | `/api/v1/feed/{id}/revert` | undo (system_intent) |
| `GET` | `/api/v1/feed/stream/sse` | SSE local tempo-real |

### Autenticação (fail-closed)

- Token: `YBY_FEED_TOKEN` (preferido) ou `YBY_COCKPIT_TOKEN`. Resolução em `_resolve_feed_token`.
- **Mutações** (`POST` create/events/approve/dismiss/revert): sem token configurado → **503**; token inválido → **401**. Nunca liberam abertas.
- **Leituras** (`GET` lista/detalhe/SSE): exigem token, salvo escape de desenvolvimento.
- Escape: `YBY_FEED_ALLOW_OPEN=1` **e** peer loopback (`127.0.0.1` / `::1`). Fora de loopback a flag é ignorada. Default: off.
- Condição documentada: leituras abertas só fazem sentido se o hub escuta apenas em loopback; em LAN/WAN configure token.

### Card vivo

Campos: `timestamp`, `source_node`, `category` (`telemetry` \| `agent_suggestion` \| `background_task` \| `alert`), `summary`, `action_payload`, `status`.

### Background workers

Categoria `background_task` dispara `asyncio.create_task` no hub. O worker executa preparação e publica sugestão `awaiting_approval` sem bloquear voz/CLI.

## Settings Without the Search

Skill nativa: `skills/system-intent-control/`.

Runtime: `SystemIntentController` — chaves allowlisted (`offline_strict`, `model_profile`, `feed_verbosity`, `mqtt_node_state`).

- HITL: `system_intent` **sempre** exige approve; `requires_approval: false` no payload → **422**. Só ações na allowlist do servidor (`noop`) dispensam aprovação.
- `POST .../revert` restaura o `old_value` **daquele item** (snapshot no `result`), não a pilha global `undo_last()`.

## Cockpit UI

`ui/cockpit` — painel **Agent Feed** com approve/dismiss, tokens U0 (`--yby-color-*`). Atualização via SSE `/api/v1/feed/stream/sse` com fallback de polling.

## Testes

- `tests/yby/test_extensions_manifests.py` — validação + bloqueio offline.
- `tests/yby/test_agent_feed.py` — ciclo MQTT/evento → card → background → approve/revert.

## Fora de escopo (honesto)

- Broker Mosquitto embutido no processo (usa Mosquitto do host / Compose).
- Execução remota de firmware ou computer-use.
- Fallback automático para nuvem quando Ollama falha.
