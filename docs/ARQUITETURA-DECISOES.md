---
title: Decisões de arquitetura já implementadas
spec_id: YBY-ARCH-001
target_node: pc-hub
status: active
offline_ready: true
tags:
  - yby-spec
  - architecture
  - local-first
---

# YBY-ARCH-001 — Contratos já existentes no código

> [!info] Escopo
> Esta nota descreve só o que o código deste repositório já implementa. Não trata futuro O2/O3 como pronto além das rotas e tópicos abaixo. Visão do v1: [ARCHITECTURE.md](../ARCHITECTURE.md).

## 1. Contexto

- **Nó alvo:** [[pc-hub]]
- **Problema:** registrar, em um só lugar, os contratos YBY-Spec, MQTT e API cockpit que já estão em `src/`.

## 2. YBY-Spec (Machine)

Fonte: [`src/yby_machine/spec.py`](../src/yby_machine/spec.py) — modelo Pydantic v2 `YBYSpec`.

Campos principais: `name`, `title`, `description`, `entities` (mín. 1), `actions`, `calc_rules`, `payment_statuses`, `pix`, `whatsapp`, `theme` (`yby`), `version` (`1`), `permissions` (ausente = deny-all).

Tipos de campo: `texto`, `numero`, `data`, `cpf`, `cnpj`, `cep`, `moeda_brl`, `telefone_br`.

HTTP local em [`src/yby_machine/http.py`](../src/yby_machine/http.py):

| Método | Rota | Função |
|---|---|---|
| GET | `/health` | saúde do serviço Machine |
| GET | `/api/machine/schema` | JSON Schema de `YBYSpec` |
| POST | `/api/machine/generate` | prompt → spec + arquivos |
| GET | `/api/machine/apps` | lista apps |
| GET | `/api/machine/apps/{app_id}` | detalhe |
| POST | `/api/v1/share/export` | exporta pacote |
| POST | `/api/v1/share/inspect` | inspeciona envelope |
| POST | `/api/v1/share/install` | instala envelope |

Permissões de micro-app: [`src/yby_machine/permissions.py`](../src/yby_machine/permissions.py).

## 3. MQTT (tópicos no código)

Não há um único broker obrigatório no caminho `ask`. Os tópicos abaixo existem como constantes, filtros ou publicação no código.

| Tópico / filtro | Onde |
|---|---|
| `yby/telemetry/#` | ingestão do gateway [`src/gateway/mqtt_listener.py`](../src/gateway/mqtt_listener.py); mensagens fora de `yby/telemetry` são rejeitadas |
| `yby/status` | LWT / presença do listener; **não** entra na ingestão |
| `yby/cockpit/action` | padrão de `publish_mqtt` no cockpit; prefixo obrigatório `yby/cockpit/` |
| `yby/feed/#` | Agent Feed [`src/yby/feed/service.py`](../src/yby/feed/service.py) |
| `yby/audio/state` | [`src/yby/audio/schemas.py`](../src/yby/audio/schemas.py) |
| `yby/nodes/twatch/telemetry` | idem (contrato hub-side; firmware fora deste repo) |
| `yby/nodes/twatch/cmd` | idem |
| `yby/nodes/twatch/voice` | idem |
| `yby/bridges/ble/{mac}/telemetry` | [`src/yby/bridges/schemas.py`](../src/yby/bridges/schemas.py) |
| `yby/bridges/ble/{mac}/cmd` | idem |
| `yby/bridges/traffic/{source}/event` | idem |
| `yby/sensors/#` | cliente IoT [`src/iot/config.py`](../src/iot/config.py) |
| `yby/supervisor/events` | publicação do supervisor [`src/supervisor/engine.py`](../src/supervisor/engine.py) |

Cliente Paho: API de callback **VERSION2** em `src/gateway/mqtt_listener.py`, `src/iot/client.py`, `src/yby/audio/mqtt_bus.py` e `scripts/simulate_yby_feed_mqtt.py`. QoS 1 aparece nos publishers do cockpit, feed e áudio.

## 4. API cockpit

Fonte: [`src/yby/cockpit/api.py`](../src/yby/cockpit/api.py) e [`src/yby/cockpit/schemas.py`](../src/yby/cockpit/schemas.py).

| Método | Rota | Contrato |
|---|---|---|
| GET | `/api/v1/cockpit/status` | `CockpitStatusResponse` (serviços fastapi/redis/postgres_pgvector/mqtt, contagens) |
| POST | `/api/v1/cockpit/webhook` | ações `capture_inbox`, `trigger_reindex`, `publish_mqtt` |

Token: se `YBY_COCKPIT_TOKEN` estiver definido, as rotas exigem o header validado por `check_token`. Sem token, a checagem é omitida.

Ações do webhook:

- `capture_inbox` exige `note` não vazio
- `publish_mqtt` exige `mqtt_payload` objeto não vazio e `mqtt_topic` sob `yby/cockpit/`
- `trigger_reindex` usa `force_reindex`

UI HTML local: `/` e `/cockpit`, estáticos `/cockpit/static` ([`src/yby/cockpit/ui.py`](../src/yby/cockpit/ui.py)).

A fábrica da malha [`src/yby/app.py`](../src/yby/app.py) monta o router do cockpit só quando `cockpit_service` é injetado.

Supervisor local (montado junto em várias fábricas): prefixo `/api/v1/supervisor` em [`src/supervisor/api.py`](../src/supervisor/api.py).

## 5. Fora deste contrato

- Firmware do T-Watch: repositório `yby-watch`.
- Caminho `yby ask` continua sem chamar o Core.
- Indexação semântica O2 e qualquer ponte PhoneBox **além** das rotas e do tópico acima não são afirmadas aqui como fatia extra.

## 6. Por que uv fica fora

O caminho oficial de instalação e de CI é **pip** + `.venv`. A regra do repositório (`yby-seed`: ambiente) manda usar `.venv/bin/python` e **nunca** `uv`.

Motivos vigentes:

- O contrato local e o `Makefile` já instalam com pip. Trocar o resolvedor mudaria o comando de setup, o cache do CI e a forma de reproduzir o ambiente.
- `uv` não está no gate documentado (`make setup`, `make doctor`, `make lint`, `make test`). Introduzi-lo exigiria aprovação de dependência e de contrato.
- O pin com hashes usa `pip-compile --generate-hashes` e `pip install --require-hashes`. Isso cobre integridade dos artefatos sem adotar outro gerenciador.
- `requirements.txt` e `requirements-dev.txt` continuam sendo a fonte das faixas (incluindo o teto do LiteLLM). Os arquivos `requirements-hashed.txt` e `requirements-dev-hashed.txt` são o lock instalável. `pip-tools` não entra nas dependências do repositório: a geração é um passo de manutenção com instalação temporária.

Por isso o CI não usa `uv run`, `uv sync` nem `uv.lock`.

## 7. Referências

- [[pc-hub]]
- [docs/WATCH_CONTRACTS.md](WATCH_CONTRACTS.md)
- [src/README.md](../src/README.md)
