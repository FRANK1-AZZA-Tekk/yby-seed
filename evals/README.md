# Evals (datasets)

Datasets JSON na raiz de `evals/` (defaults em `scripts/eval_*.py` e testes).

| Arquivo | Conteúdo | Comando |
|---|---|---|
| `ptbr_basico.json` | Casos offline pt-BR | `PYTHONPATH=. .venv/bin/python scripts/eval_offline.py` / `make test-eval` |
| `rag_ptbr.json` | Itens RAG | `make test-rag` |

Não mover esta pasta sem atualizar scripts e testes. Runtime `ask` não carrega estes arquivos.

Ver [docs/EVAL_RAG.md](../docs/EVAL_RAG.md) e [docs/DEV.md](../docs/DEV.md).
