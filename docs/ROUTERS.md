# Routers no yby-seed — quem chama quem

Três áreas distintas de “roteamento”. Não unificar; escolha pelo fluxo.

| Módulo | Papel | Chamado por | Não é |
|---|---|---|---|
| [`src/engine/routing.py`](../src/engine/routing.py) | Sinais local vs nuvem (`--heavy`, tamanho, `?`) para o HybridEngine | `src/engine/hybrid.py` → CLI `yby ask` | CognitiveRouter / hardware scout |
| [`src/yby/routing/`](../src/yby/routing/) | CognitiveRouter: cascata local-first, PrivacyGate, tiers, cache | voz (`AsyncVoicePipeline`), bridges, testes `tests/routing` / `tests/yby` | roteamento CLI `ask` |
| [`src/yby_scout/routing/`](../src/yby_scout/routing/) | Hardware profiler + budget + config dinâmica (radar/scout) | `src/yby_scout/research/model_scout.py`, testes `tests/routing/test_hardware_profiler_and_scout.py` | repo **yby-core** nem o `ask` |

Há ainda `src/router/` (legado/política auxiliar) — **fora** do caminho canônico do `ask`; ver [src/README.md](../src/README.md).

```text
yby ask ──► engine/routing.py ──► HybridEngine (Ollama | nuvem se sinal)
voz/MQTT ──► yby/routing (CognitiveRouter + PrivacyGate)
scout/radar ──► yby_scout/routing (VRAM/RAM → LiteLLM/dynamic_config)
```
