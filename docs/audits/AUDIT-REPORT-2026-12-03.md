---
type: audit
date: 2026-12-03
branch: fix/deep-audit-optimization
offline_ready: true
tags:
  - audit
  - sre
  - yby-seed
---

# AUDIT-REPORT — 2026-12-03

Auditoria SRE / segurança / memória no `yby-seed` (host alvo: GTX 1650 4GB + 16GB RAM; escala via HardwareProfile quando presente).

## Escopo executado

1. Diagnóstico estático: `ruff check .`, `pytest -q --durations=15` (baseline **1394 passed**).
2. Correções cirúrgicas de DLP, pin de embeddings em CPU, resiliência do dossiê, MQTT não bloqueante, caps de payload.
3. Retenção mínima de `evolution_log` + testes de regressão.
4. Débitos técnicos não bloqueantes listados para o ciclo `night_evolve` (Fase 4 ainda pendente).

## Bugs corrigidos (antes → depois)

| Área | Antes | Depois |
|------|--------|--------|
| DLP `evo.sanitize` | `TAVILY_API_KEY`, `MQTT_PASSWORD`, senhas em `DATABASE_URL`/`REDIS_URL` vazavam | Redação de env ampliada + `user:password@` em URLs |
| DLP `cloud_sanitizer` | IPv6 Tailscale (`fd…`) e paths `/agent`/`.env` vazavam | Padrões IPv6 ULA + paths `/agent`/`/tmp` + `.env` |
| Embeddings | `semantic` / edge / machine / research sem `num_gpu:0` ou sem unload | `options.num_gpu=0` + `keep_alive: "0"` |
| Router mesh | Sem `keep_alive` no chat Ollama | `keep_alive: "2m"` em tiers locais |
| Dossiê | Falha dura se Ollama/pgvector cair no embed | try/except → segue com docs locais |
| Radar | HTML completo + embeds paralelos ilimitados; client sem close | Cap 1.5MB, truncagem 16k, semáforo no ingest, `aclose` no `finally` |
| MQTT gateway | `connect()` bloqueava o event loop; payload sem limite | `asyncio.to_thread` + cap 256KB + soft schema `device_id` |
| Redis cache | Sem `aclose` | `RedisCacheBackend.aclose()` |
| Env | Sem `OLLAMA_MAX_LOADED_MODELS` | Documentado `=1` em `.env.example` |
| Ruff | 8 achados F401/F541 espalhados | `--fix` aplicado |

## Ganho estimado

| Recurso | Estimativa |
|---------|------------|
| VRAM (Tier 1) | Evita co-residência embed+LLM: ordem de **0.5–1.5 GB** liberados ao forçar CPU + `keep_alive:0` em embeds; `MAX_LOADED_MODELS=1` reduz OOM 3B+7B |
| RAM | Caps HTML/radar + truncagem de `content_md` evitam picos de dezenas de MB por página |
| Latência event loop | MQTT connect fora do loop; scan de docs do dossiê via `to_thread` |

## Testes

- Novos: `tests/test_audit_hardening.py` (DLP, embed CPU flags, dossiê offline).
- Suíte completa deve permanecer verde após as correções.

## Débitos técnicos (próximo ciclo / night_evolve)

1. Stub `council_graph` + `night_evolve.py` (Fase 4) ainda não landados — unload STT/TTS sob `NIGHT_EVOLUTION_MODE`.
2. Pool Postgres compartilhado (hoje connect-per-call) sob carga de harvest.
3. Validação MQTT gateway mais estrita (schema completo por tópico) sem quebrar publishers legados.
4. Circuit-breaker Redis explícito para OpenRouter/Tavily além do soft-skip atual.
5. Integração do `HardwareProfile` (Fase 5 em PR separado) ao `CognitiveRouter` em runtime.
6. Warnings deprecados do Paho Callback API v1 no gateway.

## Comandos de verificação

```bash
.venv/bin/ruff check .
.venv/bin/pytest -q
```
