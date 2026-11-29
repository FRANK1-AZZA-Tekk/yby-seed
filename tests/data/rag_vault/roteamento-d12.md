# Roteamento e economia de execução D12

A política D12 determina prioridade absoluta para execução local: pedidos cotidianos sempre vão ao Ollama local sem acionar provedores externos.

A nuvem só pode ser utilizada sob demanda explícita (flag `--heavy` ou frases configuradas) e após aprovação do usuário. Quando o Ollama está indisponível, o comando falha de forma controlada sem fallback automático para a nuvem.
