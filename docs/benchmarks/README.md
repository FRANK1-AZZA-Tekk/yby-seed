# Benchmark local (PC Hub)

Baseline de desempenho do YBY com Ollama local, medida **antes** de considerar outro runtime (Ollama vs oMLX ou outro). Os ganhos publicados do oMLX 0.8.4 são de Apple Silicon e não se transferem automaticamente para Linux + GTX 1650 4GB.

Harness: [`scripts/bench_local.py`](../../scripts/bench_local.py) (só stdlib; sem Docker, Redis, Postgres, Qdrant; sem nuvem; não baixa nem instala modelo).

## Como rodar no PC Hub

```bash
git checkout main && git pull origin main
curl -s http://127.0.0.1:11434/api/tags      # precisa listar qwen2.5-coder:3b e nomic-embed-text
python scripts/bench_local.py --out docs/benchmarks/baseline-pc-hub-$(git rev-parse --short HEAD).json
```

Opções: `--runs N` (padrão 3), `--scenarios 1,2,3,4,5`, `--vault DIR` (cenário 2), `--no-unload` (não descarrega o modelo antes do cenário 1), `--calibrate-abstain` (cenário 5: varre limiares e só **sugere** um).

Saída: JSON em stdout (e em `--out`). Exit `0` = `BASELINE_ESTABLISHED`; exit `2` = `BASELINE_BLOCKED` (o motivo está em `verdict_reason`).

## Cenários

| # | `scenario` | O que mede |
|---|------------|------------|
| 1 | `ask_curto` | `yby ask` curto, 3 rodadas (a 1ª fria: o modelo é descarregado antes). |
| 2 | `ask_com_contexto_vault` | `recall --semantic` + `ask` com trechos das notas no prompt, em vault sintético temporário. |
| 3 | `dois_pedidos_simultaneos` | Dois `ask` em paralelo vs os mesmos em sequência; vazão somada e razão. |
| 4 | `eval_hibrido` | `make test-eval`; exige o teste híbrido **PASSED** (SKIPPED conta como falha). Acurácia do híbrido separada da heurística (92,3%). |
| 5 | `eval_rag` | `make test-rag` + `eval_rag.py --mode compare`: recall@k, precision@k, mrr@k, `abstain_accuracy`, `fallback_rate`, `semantic_lift`. |

## Como ler os números

- `median_total_ms`: relógio de parede do processo `python yby.py ask ...` (cache de resposta em memória, para as rodadas 2 e 3 não virarem acertos de cache em disco).
- `median_ttft_ms`, `median_tokens_per_sec`, `tokens_generated`, `context_tokens`: `yby ask` não expõe tokens nem streaming. O harness faz uma chamada direta em stream a `/api/generate`, com o mesmo corpo (`build_ollama_generate_payload`), system prompt e prompt, logo após cada `ask`. `context_tokens` é `prompt_eval_count` máximo e inclui o system prompt.
- Cenário 3: `median_total_ms` é o tempo de parede dos dois `ask` concorrentes; a comparação com a sequência está em `sequential`, `concurrent` e `comparison`. O ganho depende de `OLLAMA_NUM_PARALLEL` e da VRAM.
- Cenário 2: o `ask` não injeta contexto sozinho; o harness monta o prompt (até 900 caracteres de contexto, abaixo do limite que mandaria o pedido para a rota de nuvem).
- `status`: `ok`, `failed` ou `not_run`. Qualquer cenário fora de `ok` impede `BASELINE_ESTABLISHED`.

## Restrições

`YBY_CLOUD_MODE=local_only` é forçado nos subprocessos; a URL do Ollama precisa ser loopback (D3/D12); o modelo é o da instalação (`qwen2.5-coder:3b`, D4). O relatório não registra variáveis de ambiente, nome de máquina nem conteúdo de vault.

## Arquivos

- [`baseline-template.json`](baseline-template.json): estrutura do relatório, sem medições.
- [`baseline-blocked-d1371f0.json`](baseline-blocked-d1371f0.json): rodada em VM de nuvem sem Ollama nem GPU; os 5 cenários ficaram `not_run` e o parecer é `BASELINE_BLOCKED`. **Não é baseline**: a baseline real vem do PC Hub.
