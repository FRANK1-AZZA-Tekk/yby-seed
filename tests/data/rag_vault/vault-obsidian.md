# Memória em vault Obsidian

A memória persistente do projeto fica armazenada em arquivos Markdown comuns dentro da pasta apontada por `YBY_VAULT_PATH`, compatível com o aplicativo Obsidian.

Os índices locais derivados ficam em `.yby/index.json` (léxico) e `.yby/semantic.sqlite3` (vetores). O Syncthing replica apenas as notas Markdown entre dispositivos e ignora o diretório interno `.yby/`.
