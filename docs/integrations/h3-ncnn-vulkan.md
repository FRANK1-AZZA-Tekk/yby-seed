# Integração YBY × h3-ncnn-vulkan

## Função no ecossistema

O `h3-ncnn-vulkan` é um serviço opcional de síntese multimodal local para o backend YBY (PC/cyberdeck). Ele gera vídeo e áudio estéreo sincronizados a partir de texto, keyframes ou referências multimodais, sem depender de CUDA, PyTorch, Python ou FFmpeg.

- Camada: Backend local (PC/cyberdeck)
- Acionamento: Agentes LangGraph sob demanda
- Saída: .webm (VP9+Opus) ou .mkv (lossless)
- Escopo: opcional, não crítico, degradável

## Limites de escopo

- NÃO roda no wearable, relógio, firmware ESP32 ou MVP YBY ZERO
- Restrito ao PC/cyberdeck com GPU Vulkan
- Requer 128 GB (T2VA) a 206 GB (completo) de espaço em disco para modelos
- Fallback obrigatório: se falhar, YBY responde em texto/voz

## Casos de uso priorizados

1. Memória visual do dia — resumo de eventos como clipe curto
2. Resposta multimodal a comandos de voz — vídeo narrado com áudio
3. Demonstração do produto — clipes promocionais gerados localmente
4. Visualização de contexto — frames das câmeras YBY Glass/AtomS3R como referência

## Requisitos de hardware

| Resolução | Frames | RAM (MiB) | VRAM (MiB) |
|---|---|---|---|
| 640x352 | 56 | 1664 | 1792 |
| 640x352 | 124 | 1664 | 3072 |
| 832x480 | 56 | 1664 | 2688 |
| 832x480 | 124 | 1664 | 4992 |
| 1280x736 | 56 | 1664 | 5120 |
| 1280x736 | 124 | 1664 | 10240 |

## Comandos de referência

### T2VA (texto → vídeo+áudio)
```shell
h3-ncnn-vulkan -p "..." -s 640,352 -f 56 -o output.webm
```

### FL2VA (keyframes → vídeo)
```shell
h3-ncnn-vulkan -t fl2va -i first.png -i last.png -p "..." -s 640,352 -f 124 -o output.webm
```

### Ref2VA (multimodal)
```shell
h3-ncnn-vulkan -t ref2va -i ref.png --reference-audio tone.wav -p "..." -o output.webm
```

### Estimativa de memória
```shell
h3-ncnn-vulkan --estimate-memory --ram-budget 16384 --vram-budget 32768 -p "..." -s 1280,736 -f 124 -o out.webm
```

## Otimizações recomendadas

- Usar LoRA pi-H3 (2-4 steps) para respostas rápidas
- Usar --rough-mode 2 ou 3 para reuso de K/V cache
- Apontar H3_WEIGHT_TMPDIR para SSD NVMe
- Limitar resolução a 640x352 ou 832x480 no hardware atual

## Política de fallback

Se o serviço h3-ncnn-vulkan falhar, esgotar VRAM ou não tiver disco suficiente, o agente LangGraph deve degradar para resposta em texto/voz via Ollama/OpenRouter, sem interromper o fluxo principal do YBY.

## Licenciamento

- Código-fonte: Apache-2.0
- Pesos do MiniMax-H3: MiniMax H3 Community License
- Não misturar pesos no repositório YBY — manter como dependência externa baixada via Hugging Face

## Próximos passos

1. Validar execução no PC (GTX 1650, dual boot Ubuntu)
2. Medir tempo real de geração e consumo de RAM/VRAM
3. Decidir se vale integrar como serviço HTTP/CLI no backend
4. Avaliar casos de uso de "memória visual" antes de integrar de fato