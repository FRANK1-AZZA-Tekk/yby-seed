# Busca semântica com embeddings locais

O comando `yby recall --semantic` divide as notas Markdown por parágrafos e gera vetores densos localmente usando o modelo `nomic-embed-text` no Ollama em loopback (`localhost`).

A indexação em SQLite é incremental, reprocessando somente notas criadas ou modificadas. Se o servidor de embeddings estiver offline, a busca degrada automaticamente para o índice por palavra-chave emitindo aviso em `stderr`.
