# Futuro: Mobile + ESP32 + ecossistema wearable

> **Fora do v1.** Código de mobile/firmware não mora nesta árvore — [FORA-DO-V1.md](../archive/FORA-DO-V1.md).  
> **v1 ativo:** [docs/DEV.md](../DEV.md), [ROADMAP.md](../../ROADMAP.md) (trilha de agentes).

## Documentos de planejamento (vigentes)

| Doc | Conteúdo |
|---|---|
| [EVO_NIGHT_WATCH.md](EVO_NIGHT_WATCH.md) | Evo / Night Watch — auto-evolução **supervisionada** (design; não é rewrite livre) |
| [PLANO_ECOSISTEMA_WEARABLE.md](PLANO_ECOSISTEMA_WEARABLE.md) | Arquitetura hub↔watch, gateway, rede, OSS, execução |
| [SCAN_TWATCH_S3_PLUS.md](SCAN_TWATCH_S3_PLUS.md) | Scan Plus: classificação, gargalos, sprints (2026-11-19) |
| [BENCHMARK_OSS_LOCAL_FIRST.md](BENCHMARK_OSS_LOCAL_FIRST.md) | Benchmark MIT/Apache/BSD: MQTT, ESP32, edge AI — padrões e anti-patterns (D7) |
| [ESTRATEGIA_YBY_ZERO.md](ESTRATEGIA_YBY_ZERO.md) | Estratégia mestre hub→Plus: riscos, navegação ≤5, W0–W6, perguntas ao dono |
| [METRICAS_OBSERVABILIDADE.md](METRICAS_OBSERVABILIDADE.md) | Catálogo de métricas (PC + futuro) |
| [FICHA_INVESTIGACAO.md](FICHA_INVESTIGACAO.md) | Template rigoroso (fato vs hipótese); bloco YBY-WATCH-001 |
| [MOBILE_FUTURE.md](MOBILE_FUTURE.md) | Android / Termux (histórico-planejamento) |

## Fases (resumo)

1. **Agora (yby-seed):** PC Hub + fase P + agente P0.  
2. **Depois:** mobile gateway (repo YBY).  
3. **Depois:** T-Watch **S3 Plus** (FRANK_ZER0 / YBY), nunca confundir com T-Watch 2020 ou S3 sem “Plus”.

## Ferramenta opcional: REA

Ver nota original abaixo — somente com autorização explícita.

O REA pode ser avaliado futuramente, apenas quando houver uma necessidade concreta e autorização para investigar o comportamento de um aplicativo, artefato ou sistema próprio ou autorizado. Ele oferece ferramentas locais via MCP/CLI; isso não significa que os dados enviados ao modelo conectado permaneçam locais, pois o provedor do modelo tem sua própria política de dados.

- Não é dependência do YBY SEED.
- Não instalar nem configurar sem decisão explícita.

## Links

- [ROADMAP.md](../../ROADMAP.md) · [ARCHITECTURE.md](../../ARCHITECTURE.md) · [DECISIONS.md](../../DECISIONS.md)