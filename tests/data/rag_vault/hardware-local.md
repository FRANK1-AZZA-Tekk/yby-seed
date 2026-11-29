# Hardware local e motor de inferência

O PC Hub executa a inferência principal localmente usando o serviço Ollama escutando em `localhost` na porta `11434`.

O modelo padrão único definido pela decisão D4 é `qwen2.5-coder:3b`, escolhido para equilibrar velocidade em estação doméstica e consumo enxuto de memória RAM sem depender de containers Docker no núcleo (D5).
