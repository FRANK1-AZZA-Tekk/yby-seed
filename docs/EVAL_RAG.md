# Avaliação de RAG local (`eval_rag`)

Avaliação reproduzível e 100% local da qualidade de recuperação no vault Obsidian do YBY SEED (`src/memory/vault.py`), sem nuvem, sem Docker e sem acessar o vault pessoal do usuário (D3, D4, D5, D8, D12).

## Escolha de framework (RAGAS vs open-rag-eval vs Python puro)

Antes de implementar a suíte, foram comparadas três opções sob o princípio *Function over Form* e restrição de zero bloat no núcleo:

| Critério | RAGAS (`explodinggradients/ragas`) | `open-rag-eval` (`vectara/open-rag-eval`) | Avaliador Python puro + hook opcional (adotado) |
| --- | --- | --- | --- |
| Dependências no núcleo | Alto (`langchain`, `datasets`, `pyarrow`, `openai`, etc.) | Médio/alto (stack ML e avaliadores extras) | **Zero dependências novas** (stdlib + `src/memory/vault.py`) |
| Compatibilidade com Ollama local | Possível via adaptadores LangChain | Configurável, foco em pipelines externos | **Nativa** via `Vault.search_semantic` (`nomic-embed-text`) |
| Execução em CI sem Ollama | Exige mocks pesados de LLM-as-judge | Exige mocks/stubs externos | **Determinística (<1s)** em `pytest` com embedder fake e fallback |
| Métricas cobertas | `faithfulness`, `answer_relevancy`, `context_recall` (LLM-as-judge) | `context_relevance`, métricas de geração/citação | `recall@k`, `precision@k`, `mrr@k`, `abstain_accuracy`, `fallback_rate`, `semantic_lift` |

**Decisão:** nenhuma dependência nova foi adicionada em `pyproject.toml`. O núcleo de avaliação (`scripts/eval_rag.py`) roda em Python puro com fallback seguro quando o Ollama está offline, mantendo a flag opcional `--use-ragas` via detecção dinâmica (`importlib.util.find_spec("ragas")`): se o usuário instalar `ragas` no ambiente local no futuro, o script detecta a disponibilidade sem quebrar execuções sem o pacote.

## Vault sintético e dataset pt-BR

- **Vault sintético:** `tests/data/rag_vault/` contém 9 notas Markdown fictícias cobrindo tópicos técnicos do YBY SEED (`hardware-local.md`, `seguranca-d10.md`, `vault-obsidian.md`, `roteamento-d12.md`, `voz-local.md`, `fase-b-acao-controlada.md`, `orcamento-nuvem.md`, `embeddings-semanticos.md`, `rede-mesh-borda.md`). Nenhum dado pessoal ou segredo está presente (validado por `classify_sensitivity()`).
- **Isolamento em execução:** `scripts/eval_rag.py` sempre copia as notas `.md` para um diretório temporário (`tempfile.TemporaryDirectory`) antes de instanciar `Vault`, evitando criar `.yby/index.json` ou `.yby/semantic.sqlite3` dentro de `tests/data/rag_vault/`.
- **Dataset:** `evals/rag_ptbr.json` reúne **24 perguntas em pt-BR** divididas em 4 categorias:
  - `direct` (8 itens): resposta localizada em 1 nota específica.
  - `multi_note` (6 itens): exigem recuperação de 2 notas relacionadas (`expected_chunks` com 2 arquivos).
  - `abstain` (5 itens): temas fora do vault (`expected_chunks: []`, `expected_behavior: "abstain"`).
  - `semantic` (5 itens): paráfrases e sinônimos com baixa sobreposição lexical para medir o ganho dos embeddings locais.

Esquema por item em `evals/rag_ptbr.json`:

```json
{
  "id": "rag-01",
  "category": "direct",
  "question": "Qual modelo local padrão é usado no Ollama pela decisão D4?",
  "expected_chunks": ["hardware-local.md"],
  "expected_answer": "...",
  "expected_behavior": "answer"
}
```

## Métricas calculadas

- **`recall@k`** (itens `answer`): fração das notas esperadas presentes nos `k` primeiros resultados.
- **`precision@k`** (itens `answer`): fração dos `k` resultados retornados que pertencem a `expected_chunks`.
- **`mrr@k`** (itens `answer`): média do inverso da posição (`1/rank`) da primeira nota relevante retornada.
- **`abstain_accuracy`** (itens `abstain`): proporção de perguntas fora de escopo que retornam lista vazia ou score máximo abaixo de `--abstain-threshold` (padrão `0.25`).
- **`fallback_rate`**: fração das consultas no modo `semantic` que degradaram automaticamente para `keyword` (ex.: Ollama offline ou `nomic-embed-text` ausente).
- **`semantic_lift_*`** (modo `compare`): diferença (`semantic - keyword`) em `recall@k` e `mrr@k`.

## Como rodar

```bash
# Atalho completo (testes offline + relatório comparativo):
make test-rag

# Somente a suíte automatizada (sem Ollama):
PYTHONPATH=. .venv/bin/python -m pytest tests/test_eval_rag.py -v

# Relatório direto no terminal (modo semantic com fallback seguro):
PYTHONPATH=. .venv/bin/python scripts/eval_rag.py --mode semantic --k 3

# Comparar embeddings locais (nomic-embed-text) vs busca por palavra-chave no PC Hub:
PYTHONPATH=. .venv/bin/python scripts/eval_rag.py --mode compare --k 3 --format text

# Exportar relatório estruturado em JSON ou CSV:
PYTHONPATH=. .venv/bin/python scripts/eval_rag.py --mode compare --format json --out /tmp/rag_eval.json
PYTHONPATH=. .venv/bin/python scripts/eval_rag.py --mode compare --format csv --out /tmp/rag_eval.csv

# Verificação opcional do hook RAGAS (não exige pacote instalado):
PYTHONPATH=. .venv/bin/python scripts/eval_rag.py --mode keyword --use-ragas
```

## Como interpretar resultados (offline vs PC Hub)

- **Baseline offline medido (`fallback_rate = 100%`, índice léxico 64-dim em `Vault.search`)**:
  - `direct`: `recall@3 = 100.0%`, `mrr@3 = 72.9%`
  - `multi_note`: `recall@3 = 50.0%`, `mrr@3 = 75.0%`
  - `semantic`: `recall@3 = 50.0%`, `mrr@3 = 23.3%`
  - `abstain (limiar < 0.25)`: `0.0%` no índice léxico por colisões de hashing de stopwords comuns em 64 dimensões (sinal útil para calibrar `--abstain-threshold` separadamente em embeddings reais).
- **No PC Hub com Ollama ativo e `nomic-embed-text` (`ollama pull nomic-embed-text`)**:
  - `fallback_rate` deve ser `0.0%` (`mode_counts: {'semantic': 24}`).
  - Espera-se `semantic_lift_recall_at_k > 0` e `semantic_lift_mrr_at_k > 0`, especialmente na categoria `semantic` (paráfrases sem coincidência literal de palavras).
  - Ajuste `--abstain-threshold` conforme a distribuição real de similaridade de cosseno do `nomic-embed-text` para separar perguntas respondíveis de consultas fora do vault.
