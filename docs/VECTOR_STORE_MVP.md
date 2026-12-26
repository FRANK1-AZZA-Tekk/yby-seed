# Base vetorial do MVP

## Escolha

A base vetorial do MVP é **PostgreSQL + pgvector**.

Evidência no código atual (não no Compose legado):

- `src/yby_machine/store_pgvector.py` — specs/PWA (`yby machine`)
- `src/yby/obsidian_rag/store.py` — RAG do cofre
- `src/yby/edge_sync/store.py` — Edge Sync da malha (`DECISIONS.md`)
- `src/yby_scout/research/repository.py` + `migrations/004_yby_research_schema.sql` — já cria índice **HNSW**

O caminho `yby ask` (D5) continua sem Docker e sem banco vetorial.

## Índice

Consultas vetoriais do MVP devem:

1. Criar índice `USING hnsw (... vector_cosine_ops)` quando o schema sobe.
2. Executar `SET hnsw.iterative_scan = relaxed_order` na mesma conexão da busca.

Imagem Compose da malha: `pgvector/pgvector:0.8.7-pg16` (`hnsw.iterative_scan` existe a partir do pgvector 0.8).

## Legado marcado deprecated

| Base | Onde ainda aparece | Motivo de não apagar agora |
|---|---|---|
| **Qdrant** | `docker-compose.yml`, `make qdrant-up`, `ARCHITECTURE.md` | `src/README.md` trata módulo fora do `ask` como legado/futuro, não obsoleto por inferência. `src/rag/` no disco **não** chama Qdrant hoje. |
| **LanceDB** | `src/gateway/lancedb_client.py`, `src/rag/rag_optimizer.py` | Gateway MQTT ainda grava métricas/vetores em arquivo local, sem exigir Postgres. |

Odin e OMI permanecem fora deste repositório.

## Plano de migração

1. Manter LanceDB só para telemetria numérica do gateway (tabela `metrics`).
2. Eventos textuais do gateway passam a gravar embedding em pgvector (`YBY_PGVECTOR_DSN` / `YBY_DATABASE_URL`) quando o Postgres da malha estiver no ar.
3. `src/rag/` deixa de indexar em LanceDB e passa a usar o mesmo store pgvector do cofre/máquina.
4. Remover o serviço Qdrant do Compose deste repo depois que nenhum alvo `make qdrant-*` restar documentado como caminho ativo.
5. Só então apagar `LanceDBClient`, com testes do gateway apontando para o adapter pgvector.

Até o passo 5, Qdrant e LanceDB ficam **deprecated**, não removidos.
