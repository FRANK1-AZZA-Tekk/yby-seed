---
name: system-intent-control
version: 1.0.0
description: >-
  Altera parâmetros operacionais seguros do YBY por intenção estruturada
  (offline estrito, perfil de modelo, verbosidade do Feed, estado de nós MQTT)
  com auditoria e undo da última alteração — Settings Without the Search
compatibility: ubuntu, python-3.12+, yby-seed
license: MIT
offline_safe: true
reversible: true
permissions:
  - settings_write
mqtt_topics:
  - yby/feed/#
routes_allowed:
  - /api/v1/feed
tags:
  - settings
  - intent
  - local
  - hitl
---

## Quando Usar

Use esta skill quando o usuário pedir para:

- "Ativar modo offline estrito"
- "Trocar o perfil de modelo para local-fast / local-code"
- "Deixar o Feed mais quieto / verbose"
- "Marcar o nó twatch-s3 como maintenance"
- "Desfazer a última mudança de configuração"

## Princípios

1. **Somente chaves allowlisted** — nunca paths, secrets ou políticas de segurança arbitrárias.
2. **Auditável** — cada mudança gera um card no Agent Feed com `action=system_intent`.
3. **Reversível** — `undo` restaura o valor anterior (pilha local).
4. **HITL** — side effects só após `POST /api/v1/feed/{id}/approve` (ou dismiss).

## Chaves Permitidas

| Chave | Valores |
|---|---|
| `offline_strict` | `true` / `false` |
| `model_profile` | `local-fast`, `local-code`, `hybrid-nonsensitive`, `yby-fast`, `yby-code`, `yby-local` |
| `feed_verbosity` | `quiet`, `normal`, `verbose` |
| `mqtt_node_state` | mapa `{node: online\|offline\|maintenance}` para nós da malha |

## Instruções Passo a Passo

1. Extrair a intenção do usuário para `{key, value}`.
2. Publicar card no Feed:

```json
{
  "source_node": "pc-hub",
  "category": "agent_suggestion",
  "summary": "Ativar offline_strict=true",
  "status": "awaiting_approval",
  "action_payload": {
    "action": "system_intent",
    "requires_approval": true,
    "reversible": true,
    "params": {
      "key": "offline_strict",
      "value": true,
      "reason": "user-intent"
    }
  }
}
```

3. Aguardar approve/dismiss no cockpit (1 toque).
4. Em caso de arrependimento: `POST /api/v1/feed/{id}/revert` ou params `key=undo`.

## Runtime

Implementação: `src/yby/extensions/intent_control.py` (`SystemIntentController`) + handler `system_intent` em `src/yby/feed/service.py`.

## Edge Cases

- Pedido fora da allowlist → recusar com mensagem clara (sem fallback silencioso).
- `hybrid-nonsensitive` sob `offline_strict=true` → o registry bloqueia extensões `offline_safe=false`.
- Undo sem histórico → erro controlado, sem alterar estado.
