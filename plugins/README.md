# YBY Plugins (conectores locais)

Catálogo de **plugins** plugáveis do hub. Cada pasta contém `manifest.yaml` validado por `src/yby/extensions/schemas.py` (`PluginManifest`).

| Campo | Papel |
|---|---|
| `offline_safe` | Obrigatório; sob `offline_strict` só entram plugins `true` |
| `mqtt_topics` | Somente prefixo `yby/` (Mosquitto local) |
| `routes_allowed` | Rotas HTTP locais ou tópicos MQTT |
| `requires_network` | Se `true`, exige `offline_safe=false` |

Runtime: `ExtensionRegistry` em `src/yby/extensions/registry.py`.
