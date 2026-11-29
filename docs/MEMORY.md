# Memória

A memória do YBY é uma pasta de notas Markdown, no formato de um vault Obsidian.

- `YBY_VAULT_PATH` aponta para essa pasta.
- `python yby.py note "titulo" "texto"` grava a nota.
- `python yby.py recall "consulta"` busca no índice local (`.yby/index.json`).
- O Syncthing sincroniza a pasta com o servidor de casa. O YBY só lê e grava arquivos; não implementa o Syncthing.
- Exemplos sem segredos: [syncthing/vault-folder.example.yaml](syncthing/vault-folder.example.yaml) e [examples/syncthing/](../examples/syncthing/).

## Memória automática no `ask`

Após entregar uma resposta em `python yby.py ask` (inclusive em `--voice` / `listen`), o módulo `src/memory/auto_note.py` executa uma classificação híbrida 100% local (D3/D4/D5/D12): primeiro rejeita rapidamente saudações e perguntas simples (ex.: `"que horas são?"`, `"oi"`, `"explica uma lista"`) e grava diretamente via heurística rápida quando há sinais claros (`lembre que`, `prefiro`, `decidi`, `anote que`); apenas em turnos ambíguos consulta o Ollama local (`qwen2.5-coder:3b`, prompt few-shot em JSON `{"tipo": "fato|action|summary|nada", "resumo": "..."}` com timeout de 5s e validação manual). Se o Ollama local estiver offline, estourar o timeout ou devolver JSON inválido, a falha é registrada em `stderr` e o fluxo degrada com segurança para a heurística determinística sem interromper o `ask`. Quando `YBY_VAULT_PATH` está configurada e o conteúdo é memorizável, um resumo curto é gravado em `auto/` no vault e confirmado no terminal (e falado pelo Piper quando `--voice` está ativo).

- Flag `--no-memory`: desabilita a gravação automática naquela execução (`python yby.py ask --no-memory "..."`).
- Variável `YBY_AUTO_MEMORY`: `1` (padrão) habilita; `0` desabilita globalmente.
- Segurança (D10): conteúdo com dados sensíveis (PII ou segredos) — tanto no caminho rápido quanto após classificação pelo LLM local — é classificado via `Decision` de `src/safety/policy.py` e nunca é gravado sem confirmação interativa `[s/n]`.

### Avaliação da classificação (`eval`)

O dataset determinístico `tests/data/memory_eval.jsonl` (26 exemplos rotulados: 7 `fato`, 6 `action`, 5 `summary`, 8 `nada`, sendo 3 casos sensíveis D10) permite medir a precisão do classificador híbrido localmente via `tests/test_memory_eval.py`:

```bash
make test-eval
# ou diretamente:
pytest tests/test_memory_eval.py -v -s
# ou como script standalone:
PYTHONPATH=. python tests/test_memory_eval.py
```

- **Limiar de aprovação**: o teste híbrido com Ollama exige acurácia geral mínima de `70%` (ajustável via `YBY_EVAL_MIN_ACCURACY`, ex.: `YBY_EVAL_MIN_ACCURACY=0.80`).
- **Skip seguro offline**: quando o Ollama local (`YBY_OLLAMA_BASE_URL`, padrão `http://127.0.0.1:11434`) não está acessível ou o modelo (`YBY_LOCAL_MODEL`, padrão `qwen2.5-coder:3b`) não está baixado, `test_memory_eval_classificador_hibrido_ollama` é marcado como `SKIPPED` para não quebrar `make test` nem o CI.
- **Métricas reportadas**:
  - **Acurácia geral**: porcentagem de acertos exatos entre `previsto` e `esperado` (com categorias da heurística normalizadas: `preferencia -> fato`, `lembrete -> action`, `decisao -> summary`).
  - **Precisão por tipo**: acertos por classe (`fato`, `action`, `summary`, `nada`) sobre o total previsto naquela classe.
  - **Taxa de falso positivo**: proporção de exemplos `nada` classificados como memorizáveis.
  - **Taxa de falso negativo**: proporção de exemplos memorizáveis classificados como `nada`.
  - **Sensibilidade D10**: acurácia de `classify_sensitivity()` frente ao campo `sensivel` (`true`/`false`).
- **Baseline medido (26 exemplos)**:
  - **Heurística pura (sem LLM, ambiente sem Ollama)**: acurácia geral `73.1%` (`19/26`), precisão `fato=100.0%`, `action=100.0%`, `summary=100.0%`, `nada=53.3%`, falso positivo `0.0%` (`0/8`), falso negativo `38.9%` (`7/18` — os 7 casos ambíguos sem palavra-chave destinados ao LLM local), sensibilidade D10 `100.0%` (`26/26`).
  - **Híbrido completo (heurística + `qwen2.5-coder:3b` via Ollama local)**: ainda não executado neste ambiente (Ollama offline -> `SKIPPED`); rode `make test-eval` no PC Hub com `ollama pull qwen2.5-coder:3b` para registrar o baseline híbrido local.
- **Como adicionar novos exemplos**: acrescente uma linha JSON válida em `tests/data/memory_eval.jsonl` com as chaves `{"prompt": "...", "esperado": "fato|action|summary|nada", "sensivel": true|false}` (evitando prompts duplicados e usando dados fictícios para casos `sensivel: true`) e rode `make test-eval`.

## Registro de decisões de execução

- D12 define economia de execução: local primeiro, nuvem apenas sob demanda e limites mensais de Cursor e OpenRouter.
- D13 registra que voz em nuvem via Grok/xAI é opcional e futura; a voz local continua sendo o padrão.
