# Memória

A memória do YBY é uma pasta de notas Markdown, no formato de um vault Obsidian.

- `YBY_VAULT_PATH` aponta para essa pasta.
- `python yby.py note "titulo" "texto"` grava a nota.
- `python yby.py recall "consulta"` busca no índice local (`.yby/index.json`).
- O Syncthing sincroniza a pasta com o servidor de casa. O YBY só lê e grava arquivos; não implementa o Syncthing.
- Exemplos sem segredos: [syncthing/vault-folder.example.yaml](syncthing/vault-folder.example.yaml) e [examples/syncthing/](../examples/syncthing/).

## Memória automática no `ask`

Após entregar uma resposta em `python yby.py ask` (inclusive em `--voice` / `listen`), o módulo `src/memory/auto_note.py` avalia localmente (heurística determinística, sem nuvem nem chamada extra de modelo) se a conversa traz informação de longo prazo (preferência, decisão, lembrete ou fato). Quando `YBY_VAULT_PATH` está configurada e o conteúdo é memorizável, um resumo curto (1–2 frases) é gravado em `auto/` no vault e confirmado no terminal (e falado pelo Piper quando `--voice` está ativo). Perguntas casuais/simples (ex.: `"que horas são?"`) não geram nota.

- Flag `--no-memory`: desabilita a gravação automática naquela execução (`python yby.py ask --no-memory "..."`).
- Variável `YBY_AUTO_MEMORY`: `1` (padrão) habilita; `0` desabilita globalmente.
- Segurança (D10): conteúdo com dados sensíveis (PII ou segredos) é classificado via `Decision` de `src/safety/policy.py` e nunca é gravado sem confirmação interativa `[s/n]`.

## Registro de decisões de execução

- D12 define economia de execução: local primeiro, nuvem apenas sob demanda e limites mensais de Cursor e OpenRouter.
- D13 registra que voz em nuvem via Grok/xAI é opcional e futura; a voz local continua sendo o padrão.
