# Memória

A memória do YBY é uma pasta de notas Markdown, no formato de um vault Obsidian.

- `YBY_VAULT_PATH` aponta para essa pasta.
- `python yby.py note "titulo" "texto"` grava a nota.
- `python yby.py recall "consulta"` busca por palavra-chave no índice local (`.yby/index.json`).
- `python yby.py recall --semantic "consulta"` busca por significado usando embeddings locais do Ollama (`nomic-embed-text`) salvos em `.yby/semantic.sqlite3`, com degradação automática para palavra-chave se o Ollama ou o modelo não estiverem disponíveis.
- O Syncthing sincroniza a pasta com o servidor de casa. O YBY só lê e grava arquivos; não implementa o Syncthing.
- Exemplos sem segredos: [syncthing/vault-folder.example.yaml](syncthing/vault-folder.example.yaml) e [examples/syncthing/](../examples/syncthing/).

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

## Registro de decisões de execução

- D12 define economia de execução: local primeiro, nuvem apenas sob demanda e limites mensais de Cursor e OpenRouter.
- D13 registra que voz em nuvem via Grok/xAI é opcional e futura; a voz local continua sendo o padrão.
