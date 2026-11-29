# Fase B — Entrega B1: ação controlada no agente

No loop controlado `yby agent`, a primeira ferramenta com efeito colateral permitida é `vault_note_write`, configurada com `autonomy: manual` e `risk: write`.

Antes de gravar, o terminal imprime um preview em `stderr` preservando `stdout` limpo para `--json`. Cada execução aceita no máximo uma escrita por rodada e retorna código de saída `0` (`completed`), `2` (`aborted` em recusa) ou `1` (`error`).
