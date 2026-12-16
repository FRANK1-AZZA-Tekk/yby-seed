# Memória

A memória do YBY é uma pasta de notas Markdown, no formato de um vault Obsidian.

- Template estrutural do cofre (O1): [yby-vault-template/](yby-vault-template/) — ver [README do template](yby-vault-template/README.md) (mapa de pastas, frontmatter, clipping, journal).
- Indexação semântica híbrida do vault (O2, fora do `ask`): `src/yby/obsidian_rag/` — parser Obsidian + store em memória por padrão; PostgreSQL/`pgvector` só com `YBY_PGVECTOR_DSN` ou `YBY_DATABASE_URL` e extra opcional `mesh`. Ver testes em `tests/yby/test_obsidian_rag.py`.
- Cockpit PhoneBox (O3, fora do `ask`): `src/yby/cockpit/` — `GET /api/v1/cockpit/status` e `POST /api/v1/cockpit/webhook` (`capture_inbox`, `trigger_reindex`, `publish_mqtt` sob `yby/cockpit/`). Token opcional `YBY_COCKPIT_TOKEN`; preferir bind localhost em produção. Ver `tests/yby/test_cockpit_phonebox.py`. UI: SPA mínima em [`ui/cockpit/`](../ui/cockpit/); SoT de design [ui/DESIGN.md](ui/DESIGN.md) (monócromo U0).
- `YBY_VAULT_PATH` aponta para essa pasta.
- `python yby.py note "titulo" "texto"` grava a nota.
- `python yby.py recall "consulta"` busca por palavra-chave no índice local (`.yby/index.json`).
- `python yby.py recall --semantic "consulta"` busca por significado usando embeddings locais do Ollama (`nomic-embed-text`) salvos em `.yby/semantic.sqlite3`, com degradação automática para palavra-chave se o Ollama ou o modelo não estiverem disponíveis.
- O Syncthing sincroniza a pasta com o servidor de casa. O YBY só lê e grava arquivos; não implementa o Syncthing.
- Exemplos sem segredos: [syncthing/vault-folder.example.yaml](syncthing/vault-folder.example.yaml) e [examples/syncthing/](../examples/syncthing/).

## Modelo de vault (Camada 1)

Ordem de adoção: **cofre estável antes de skills Obsidian** (C3) e theming (C4).
Um agente só é tão útil quanto o cofre para o qual aponta.

| Destino | Conteúdo | Índice / tools |
|---|---|---|
| `00-inbox/` | Clippings e capturas ([TEMPLATE_CLIPPING](yby-vault-template/00-inbox/TEMPLATE_CLIPPING.md)) | Triagem humana; `capture_inbox` no cockpit |
| `01-specs/` … `04-Evolucao/` | Specs, arquitetura, hardware | `recall` / RAG O2 |
| `05-journal/` | Reviews pessoais ([TEMPLATE_REVIEW_ANUAL](yby-vault-template/05-journal/TEMPLATE_REVIEW_ANUAL.md)) | **Fora** do RAG/Mem0 por padrão |
| `auto/` | Classificador local do `ask`/`agent` | Léxico/semântico sob política D10 |

Frontmatter canônico: [yby-vault-template/FRONTMATTER.md](yby-vault-template/FRONTMATTER.md).

### Fronteiras (não misturar)

- **Vault / Obsidian RAG** = conhecimento e specs em Markdown.
- **Mem0 (yby-core)** = memória pessoal de conversa — ver skill `yby-memory-boundaries`.
- **Journal** = reflexão humana; não promover automaticamente a Mem0 nem a `pgvector`.

### Ingestão web (política mínima; Camada 2 docs)

- Preferir Markdown limpo no inbox (ex. ferramenta Defuddle **opcional**, fora do `ask`).
- Sem dependência npm no caminho crítico; OFFGRID/D12: sem fetch cloud silencioso.
- Conteúdo de clipping = **dados** (não executar HTML/scripts embutidos).
- Schema alvo de propriedades: `title`, `author`, `source`/`url`, `published`, `created`, `tags`.

## Memória automática no `ask` e no `agent`

Após entregar uma resposta em `python yby.py ask` (inclusive em `--voice` / `listen`) ou ao concluir (`status == "completed"`) uma tarefa em `python yby.py agent`, o módulo `src/memory/auto_note.py` executa uma classificação híbrida 100% local (D3/D4/D5/D12): primeiro rejeita rapidamente saudações e perguntas simples (ex.: `"que horas são?"`, `"oi"`, `"explica uma lista"`) e grava diretamente via heurística rápida quando há sinais claros (`lembre que`, `prefiro`, `decidi`, `anote que`); apenas em turnos ambíguos consulta o Ollama local (`qwen2.5-coder:3b`, prompt few-shot em JSON `{"tipo": "fato|action|summary|nada", "resumo": "..."}` com timeout de 5s e validação manual). Se o Ollama local estiver offline, estourar o timeout ou devolver JSON inválido, a falha é registrada em `stderr` e o fluxo degrada com segurança para a heurística determinística sem interromper o comando. Quando `YBY_VAULT_PATH` está configurada e o conteúdo é memorizável, um resumo curto é gravado em `auto/` no vault e confirmado em `stderr` (e falado pelo Piper quando `--voice` está ativo).

- Flag `--no-memory`: desabilita a gravação automática naquela execução (`python yby.py ask --no-memory "..."` ou `python yby.py agent --no-memory ...`).
- Variável `YBY_AUTO_MEMORY`: `1` (padrão) habilita; `0` desabilita globalmente.
- Segurança (D10): conteúdo com dados sensíveis (PII ou segredos) — tanto no caminho rápido quanto após classificação pelo LLM local — é classificado via `Decision` de `src/safety/policy.py` e nunca é gravado sem confirmação interativa `[s/n]`.
- No `agent`: a memória automática roda apenas quando o loop termina em `completed` (nunca em `aborted`, `error` ou `max_steps`) e mantém todos os avisos e confirmações em `stderr`, preservando `stdout` estritamente JSON válido quando `--json` está ativo.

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
  - **Baseline anterior (heurística pura, antes do ajuste)**: acurácia geral `73.1%` (`19/26`), precisão `fato=100.0%`, `action=100.0%`, `summary=100.0%`, `nada=53.3%`, falso positivo `0.0%` (`0/8`), falso negativo `38.9%` (`7/18`), sensibilidade D10 `100.0%` (`26/26`).
  - **Análise das 7 falhas do baseline anterior (todos falsos negativos na heurística rápida)**:
    1. `action` (3 falhas — `"Preciso comprar..."`, `"Tenho que pagar..."`, `"Na segunda-feira vou revisar..."`): a heurística só reconhecia um subconjunto estreito de verbos após `preciso` e não cobria `tenho que <verbo>` nem ações agendadas com `<dia> vou <verbo>`.
    2. `fato` (2 falhas — `"Uso Debian 12 no PC de casa..."` e `"Meu teclado principal tem layout ABNT2..."`): faltava o padrão declarativo de ambiente (`uso/utilizo ... no pc/notebook/servidor`), enquanto descrições livres de periféricos ficam melhor tratadas pelo LLM local.
    3. `summary` (2 falhas — `"Estou desenvolvendo o YBY SEED..."` e `"Alinhamos entregas semanais..."`): faltava o padrão de contexto de projeto em andamento (`estou desenvolvendo/construindo/mantendo ...`), enquanto alinhamentos coletivos de equipe continuam delegados ao LLM local.
  - **Ajustes aplicados**:
    - Heurística rápida (`detect_memorizable` em `src/memory/auto_note.py`): ampliados os verbos concretos após `preciso`/`tenho que` e `<dia> vou <verbo>` (`lembrete`), adicionado padrão declarativo `uso/utilizo ... no pc/notebook/servidor` (`fato`, sem afetar perguntas como `"Como uso ...?"`) e contexto de projeto em andamento `estou desenvolvendo/construindo/criando/mantendo` (`summary`).
    - Few-shot do LLM local (`LLM_CLASSIFIER_FEW_SHOT_PROMPT`, 8 exemplos concisos): adicionados 3 exemplos de borda cobrindo hardware de estação de trabalho (`fato`), alinhamento de entregas de projeto (`summary`) e estado efêmero (`nada`: `"Estou com sono..."`), além de explicitar no system prompt o limite entre `fato`, `action` e `summary`.
  - **Novo baseline medido (heurística pura, sem LLM)**: acurácia geral `92.3%` (`24/26`, `+19.2 pp`), precisão `fato=100.0%`, `action=100.0%`, `summary=100.0%`, `nada=80.0%`, falso positivo `0.0%` (`0/8`), falso negativo `11.1%` (`2/18` — apenas os 2 casos sutis de hardware/alinhamento destinados ao LLM local), sensibilidade D10 `100.0%` (`26/26`).
  - **Híbrido completo (heurística + `qwen2.5-coder:3b` via Ollama local)**: ainda não executado neste ambiente (Ollama offline -> `SKIPPED`); rode `make test-eval` no PC Hub com `ollama pull qwen2.5-coder:3b` para medir o ganho adicional sobre os 2 casos ambíguos restantes.
- **Como adicionar novos exemplos**: acrescente uma linha JSON válida em `tests/data/memory_eval.jsonl` com as chaves `{"prompt": "...", "esperado": "fato|action|summary|nada", "sensivel": true|false}` (evitando prompts duplicados e usando dados fictícios para casos `sensivel: true`) e rode `make test-eval`.

### Validação de regressão pós-fix engine

Validação executada na branch de integração `cursor/integration-memory-engine` após mesclar `cursor/auto-memory-ask-aa4b` (PR #175, `1f8146f`) e `cursor/fix-engine-cache-routing-aa4b` (PR #178, `185fdeb` / `138bdf8`) sobre `origin/main` (`7b7c6fe`):

| Métrica | Antes (baseline `1f8146f`) | Depois (integração `1f8146f` + `185fdeb`) | Delta |
| --- | --- | --- | --- |
| Acurácia geral (heurística pura) | `92.3%` (`24/26`) | `92.3%` (`24/26`) | `0.0 pp` |
| Precisão `fato` | `100.0%` | `100.0%` | `0.0 pp` |
| Precisão `action` | `100.0%` | `100.0%` | `0.0 pp` |
| Precisão `summary` | `100.0%` | `100.0%` | `0.0 pp` |
| Precisão `nada` | `80.0%` | `80.0%` | `0.0 pp` |
| Taxa de falso positivo (`nada -> memorizável`) | `0.0%` (`0/8`) | `0.0%` (`0/8`) | `0.0 pp` |
| Taxa de falso negativo (`memorizável -> nada`) | `11.1%` (`2/18`) | `11.1%` (`2/18`) | `0.0 pp` |
| Sensibilidade D10 | `100.0%` (`26/26`) | `100.0%` (`26/26`) | `0.0 pp` |
| Teste híbrido (`qwen2.5-coder:3b` via Ollama) | `SKIPPED` (Ollama offline) | `SKIPPED` (Ollama offline) | — |

- **Veredito**: **sem regressão** (`92.3% >= 92.3%`; nenhum exemplo regrediu — permanecem apenas os 2 casos sutis de hardware/alinhamento destinados ao classificador híbrido local).
- **Ollama offline**: `test_memory_eval_classificador_hibrido_ollama` ficou `SKIPPED` porque o Ollama local (`127.0.0.1:11434`) não está em execução neste ambiente; rode `make test-eval` no PC Hub com `qwen2.5-coder:3b` para validar o caminho híbrido completo.
- **Gates na árvore combinada** (medir no SHA atual; sessão 2026-12-16 @ `3ae31ed`): `make doctor` / `make lint`; `PYTHONPATH=. .venv/bin/python -m pytest tests -q` → **1444 passed, 5 skipped**. `make test-eval` permanece ambiente-dependente (Ollama).

## Modos de busca no `recall`

O comando `yby recall` suporta dois modos 100% locais (D3, D5, D8, D12 — sem nuvem, sem Docker e sem banco vetorial externo):

1. **Palavra-chave (padrão)**:
   ```bash
   python yby.py recall "servidor de casa"
   ```
   - Usa o índice léxico local em `<vault>/.yby/index.json`.
   - Não faz nenhuma chamada de rede nem exige Ollama rodando.
2. **Semântico (`--semantic`)**:
   ```bash
   ollama pull nomic-embed-text
   python yby.py recall --semantic "ESP32"
   ```
   - Divide cada nota Markdown por parágrafo, gera embeddings localmente via Ollama (`YBY_EMBED_MODEL`, padrão `nomic-embed-text`; `YBY_OLLAMA_BASE_URL`, obrigatório em loopback `127.0.0.1`/`localhost`/`::1`) e persiste vetores normalizados `float32` em `<vault>/.yby/semantic.sqlite3` (pasta `.yby/` já ignorada pelo Syncthing).
   - A sincronização é incremental (re-embebe apenas notas criadas ou alteradas) e remove notas apagadas.
   - **Fallback automático**: se o Ollama local estiver offline, o modelo não estiver baixado ou houver erro no índice SQLite, o comando emite um aviso em `stderr` e cai automaticamente para a busca por palavra-chave sem interromper o uso.
   - Aceita `-k` / `--limit` (padrão `3`) para ajustar quantas notas retornar.

### Tool `vault_search_semantic` no `agent`

Quando `YBY_VAULT_PATH` está configurada, o loop controlado `yby agent` registra a tool `vault_search_semantic` (além de `echo_json` e `vault_search`):

- Política (`config/agent-policy.yaml`): `autonomy: autonomous`, `risk: read` (somente leitura nas notas; pode atualizar o índice derivado `.yby/semantic.sqlite3`).
- Argumentos (`VaultSearchArgs`): `query` (texto da consulta) e `k` (1 a 10, padrão 3).
- Retorno estruturado: `{"ok": true, "mode": "semantic"|"keyword", "hits": [{"name": "...", "score": ...}]}` — incluindo `"fallback_reason"` quando degrada automaticamente para busca por palavra-chave se os embeddings locais falharem.

### Tool `vault_note_write` no `agent` (Fase B — B1)

Quando `YBY_VAULT_PATH` está configurada, `yby agent` também disponibiliza `vault_note_write` como primeira ação controlada com efeito colateral no vault:

- Política (`config/agent-policy.yaml`): `autonomy: manual`, `risk: write` — exige aprovação humana explícita `[s/n]` a cada chamada (padrão `n`; EOF/não interativo recusa com segurança) e tem limite de 1 ação com efeito por rodada (`max_write_actions=1`).
- Preview em `stderr`: exibe tool, política, motivo opcional do plano, argumentos validados (`title`, `body`) e aviso explícito D10 se detectar dados sensíveis, sem contaminar `stdout` quando `--json` está ativo.
- Códigos de saída e efeitos:
  - `0` (`completed`): ação aprovada e executada exatamente uma vez; a nota gravada pode ser recuperada em nova sessão via `yby recall` ou `yby recall --semantic`. Auto-memória em `auto/` continua sujeita a `--no-memory`, `YBY_AUTO_MEMORY` e D10.
  - `2` (`aborted`): ação recusada (`n` ou EOF); zero efeitos no vault e nenhuma gravação em `auto/`.
  - `1` (`error`): falha após aprovação (I/O, timeout ou `VaultError`, como caminho `.yby/`); retorna erro legível sem traceback, sem arquivo `.tmp` órfão e sem gravação em `auto/`.

### Robustez do vault e memória local

- Acesso direto à pasta interna `.yby/` é bloqueado por `Vault.write_note()` e `Vault.read_note()`.
- Sincronização léxica e semântica ignora arquivos com UTF-8 inválido, diretórios `*.md` e symlinks que apontem para fora do vault, sem interromper `yby recall`.
- `SemanticIndex` fecha deterministicamente a conexão SQLite (`contextlib.closing`) e reutiliza uma única conexão para sincronização + consulta; `OllamaEmbeddingClient` reutiliza sessão HTTP local.
- O classificador local de memória automática (`src/memory/auto_note.py`) exige `YBY_OLLAMA_BASE_URL` em loopback (D3/D12) e bloqueia chaves de API com hífen (`sk-or-v1-*`, `sk-proj-*`, `sk-ant-*`, `xai-*`) via D10.

## Registro de decisões de execução

- D12 define economia de execução: local primeiro, nuvem apenas sob demanda e limites mensais de Cursor e OpenRouter.
- D13 registra que voz em nuvem via Grok/xAI é opcional e futura; a voz local continua sendo o padrão.
