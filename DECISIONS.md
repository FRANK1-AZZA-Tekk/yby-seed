# Decisões — YBY SEED

Decisões do dono em **2026-11-11** substituem a redação anterior quando o assunto é o mesmo. O texto antigo fica registrado na própria decisão.

## D1 — PC-first

A fase atual foca exclusivamente no PC Hub. Mobile e ESP32 ficam fora do v1; o código saiu da árvore e permanece no histórico do git.

A plataforma desse PC Hub está em D9: servidor doméstico sempre ligado.

## D2 — Documentação antes de código

Inventário real de repositórios e arquitetura por domínios antes de qualquer código novo.

## D3 — Local-first, nuvem sob demanda (2026-11-11; revisão alinhada ao código v1)

Ollama local primeiro. A nuvem entra **somente** quando o roteamento classifica o pedido como pesado (`src/engine/routing.py`): flag `--heavy`, frases configuradas, limites de tamanho/complexidade — não por falha silenciosa do Ollama (ver D12 / fase P).

Quando o destino é nuvem, o provedor compatível com a API OpenAI é configurável por URL, modelo e chave no `.env` do servidor. **Destino padrão do caminho nuvem:** OpenRouter, modelo `openrouter/free` (`YBY_CLOUD_*` / `OPENROUTER_API_KEY`).

**OpenRouter → Grok:** no v1 atual **não há** failover automático de OpenRouter para Grok (xAI). Se OpenRouter falhar no caminho nuvem, o motor degrada para resposta **local** (ou aviso), com log conforme D12. Chaves `YBY_GROK_*` / `XAI_API_KEY` permanecem no template de ambiente para evolução futura (issue **#42**: reativar cascade só com autorização explícita e confirmação).

**Implementação:** `HybridEngine` + `CascadingCloudProvider` (`src/engine/hybrid.py`, `src/engine/providers.py`) chamam apenas o provedor primário (OpenRouter) no caminho nuvem.

Substitui redações que descreviam Grok como fallback automático imediato ou "OpenRouter apenas como fallback" do caminho local.

## D4 — Modelo local (2026-11-11)

Padrão local e único modelo local: `qwen2.5-coder:3b`, o vencedor dos benchmarks yby-seed-local. Cabe na GTX 1650 de 4 GB. Modelos 7B não entram no v1.

Substitui `llama3.2:3b` e as recomendações antigas de Qwen 7B. O alias `yby-local` do LiteLLM aponta para esse modelo.

## D5 — MVP sem Docker no núcleo

O núcleo (`yby.py` + o motor de `ask`) funciona sem containers. Serviços entram em fases posteriores.

## D6 — Automações seguras

Toda skill começa em dry-run e só executa após confirmação do usuário.

Para comandos de terminal, D10 é a regra vigente: a allowlist roda direto; o resto ainda pede confirmação.

## D7 — Consolidação de repositórios

Materiais de YBY, YBY Zero e outros projetos são revisados e unificados no YBY SEED quando fizer sentido técnico.

Em 2026-11-11 o inventário ficou assim: o v1 programa-se neste repositório. YBY (wearable), yby-core (LangGraph), FRANK_ZER0 (TypeScript, Android, ESP32) e FRANK_ZERO (sem código) permanecem separados. Forks de terceiros não são copiados. O mapa está em `docs/REPOS.md`.

**Clarificação (organização):** “consolidar” = inventário, docs e fronteiras claras — **não** copiar árvores de YBY / yby-core / FRANK para dentro do seed. PRs que absorvem esses produtos no `yby-seed` vão contra este escopo.

## D8 — Memória (2026-11-11; revisão alinhada ao código pós-#221)

A memória da pessoa é um vault Obsidian em Markdown. O vault sincroniza com o servidor de casa via Syncthing (o Syncthing não é implementado neste repo: só sincroniza a pasta).

`src/memory` lê e grava essa pasta (`YBY_VAULT_PATH`, comandos `note` e `recall`). Índice atual: **palavra-chave por padrão** (`.yby/index.json`); modo **`--semantic`** via embeddings locais do Ollama persistidos em `.yby/semantic.sqlite3`, com degradação para palavra-chave se o Ollama/modelo não estiver disponível. Isso **não** é um índice vetorial externo (Qdrant/pgvector) como implementação atual do v1.

Com `YBY_VAULT_PATH` definida, `ask` / `listen` / `agent` podem gravar notas curtas automaticamente via `maybe_save_auto_note` (chamada por `_run_auto_memory` em `src/main.py`), controlável por `--no-memory` e `YBY_AUTO_MEMORY`. O `ask` **ainda não** injeta nem recupera contexto do vault no prompt do motor (`HybridEngine`): gravação automática ≠ leitura/RAG no `ask`.

## D9 — Plataforma (2026-11-11)

O YBY SEED roda num servidor doméstico sempre ligado. Esse servidor é o PC Hub.

Operação: unit systemd de usuário (`scripts/yby-hub.service` + `scripts/install-hub-service.sh`) mantém um keepalive fino (`python -m src.platform.hub` / `yby hub`) que só checa o Ollama — **não** sobe o gateway MQTT. Vault via Syncthing (`examples/syncthing/`, `docs/syncthing/`). Cache de respostas e limite de contexto antes da nuvem. Detalhe: [docs/PLATFORM.md](docs/PLATFORM.md).

## D10 — Segurança de comandos (2026-11-11)

A allowlist cobre comandos somente leitura (`ls`, `cat`, `df`, estado do sistema e equivalentes), comandos `git` e scripts dentro da pasta do YBY. Qualquer outro comando pede sim ou não no terminal. Padrões destrutivos óbvios são recusados.

O módulo `src/safety` classifica o comando em run, ask ou refuse e faz a pergunta no terminal. Ele não executa o comando. O `ask` também não executa shell.

A camada `src/actions` é quem executa: só chama o subprocesso depois de `run`, ou de `ask` com sim. `refuse` nunca chega ao shell. O CLI é `python yby.py run "..."`. `gate` continua só decidindo.

## D11 — Voz local (2026-11-11)

STT com **faster-whisper** (padrão `base` em CPU/`int8`; `small` via `YBY_WHISPER_MODEL`). TTS com **Piper** (binário + `.onnx` em `YBY_PIPER_MODEL`). Cabe no servidor de casa (GTX 1650 4 GB / CPU).

CLI: `python yby.py listen` ou `python yby.py ask --voice` — grava até Enter, transcreve, chama o HybridEngine e fala a resposta. Dependências em `requirements-voice.txt` (opcionais). Sem elas, o texto (`yby ask "..."`) continua funcionando e a voz avisa com mensagem clara.

## Auditoria de 2026-11-11

- O GovernanceAgent usa uma guarda AST (`src/security/ast_guard.py`), a mesma do sandbox. As regexes antigas não bloqueavam nada.
- O gateway HTTP escuta em `127.0.0.1` por padrão (`FASTAPI_HOST`) e exige `GATEWAY_TOKEN` nas rotas de dados. `/health` fica aberto.
- A URL do Postgres vem de `YBY_DATABASE_URL`. Não há senha no código.
- O workflow da Strix foi removido: o instalador retornava 404 e não havia chave.
- O CI é `make doctor`, `make lint` (`ruff`) e `make test` (`pytest`) em push/`main` e pull request. Revisão automática de PR: `.github/workflows/pr-review.yml` (+ Bugbot opcional; `docs/CI.md`).
- `src/mobile` e `firmware/` saíram da árvore. O histórico do git guarda os arquivos. Ver `docs/archive/FORA-DO-V1.md`.

## D12 — Economia de execução (2026-11-11)

Prioridade: reduzir custo de tokens e créditos, sem reduzir a qualidade mínima necessária.

Tetos operacionais:
- Cursor Premium: R$ 100 por mês.
- OpenRouter: R$ 50 por mês.

Regras:
- O caminho padrão é local: Ollama, `qwen2.5-coder:3b`, testes e ferramentas locais.
- Nuvem só entra quando o roteamento classifica a tarefa como pesada ou quando o usuário autorizar explicitamente.
- No caminho nuvem, OpenRouter é o destino padrão configurável (`openrouter/free`).
- Não há failover automático de OpenRouter para Grok (xAI) no v1.
- Se OpenRouter falhar no caminho nuvem, o motor degrada para resposta local ou aviso, com log conforme a implementação vigente.
- Grok/xAI permanece integração futura, condicionada a autorização explícita e confirmação (issue #42).
- Cursor executa tarefas com escopo fechado: arquivos-alvo, critério de aceite, diff mínimo e testes.
- Evitar exploração ampla do repositório, refatoração não solicitada, documentação nova sem aprovação e subagentes paralelos.
- Modelos locais de 7B ou maiores não entram no v1, salvo decisão explícita do dono.
- Antes de usar nuvem, o sistema deve informar o motivo e, quando possível, o custo estimado.
- Toda execução de nuvem deve registrar modelo, finalidade, tokens estimados e resultado no log local.

Interpretação:
- “máximo: local apenas” proíbe chamadas de nuvem.
- “pode usar OpenRouter se travar” permite nuvem apenas após falha local documentada.
- Sem instrução explícita, usar o caminho local primeiro.

## D13 — Voz em nuvem opcional (futura)

A voz local permanece como padrão, conforme D11: faster-whisper + Piper.

A integração Grok Voice/xAI é opcional e futura. Ela não substitui D11 e não entra no v1.

Quando for avaliada, ela deve:
- exigir autorização explícita do usuário;
- nunca enviar áudio sem confirmação;
- operar apenas como rota alternativa;
- registrar sessões, tokens e custo;
- manter o modo local funcional sem internet;
- entrar somente após a fase P — PC Hub sempre ligado — estiver estável.

## D14 — Visão FUSION-3B (2026-11-23; atualizada com plano B Qwen3-VL-2B)

A visão do YBY usa **FUSION-X-Phi3.5-3B** (`starriver030515/FUSION-X-Phi3.5-3B-Stage1`) para análise de imagens em português brasileiro, integrado ao pipeline via LiteLLM (rota `yby-vision`) e FastAPI local.

**Quantização:** como não há checkpoint GGUF/AWQ/GPTQ oficial publicado pelo autor, a rota de redução de VRAM é **bitsandbytes 4-bit** (`FUSION_QUANTIZATION=4bit`), já implementada em `src/vision/fusion/config.py`. O fallback é 8-bit caso o 4-bit degrade demais a qualidade em pt-BR.

**Plano B — Qwen3-VL-2B (GGUF oficial):** caso o FUSION-3B em 4-bit não atenda ao requisito de VRAM ou à qualidade em pt-BR, o fallback é o **Qwen3-VL-2B** com GGUF oficial publicado pela equipe Qwen (`Qwen/Qwen3-VL-2B-Instruct-GGUF`, com variantes FP16, Q8_0 e Q4_K_M, incluindo `mmproj` para o encoder visual). Instalação via Ollama: `ollama run qwen3-vl:2b`. VRAM estimada: ~2–3 GB em Q4_K_M, bem abaixo dos 8 GB do FUSION-3B quantizado. Suporte multilíngue (incluindo pt-BR) tende a ser melhor que o FUSION (base Phi-3.5, foco em inglês).

**Limitações:** pt-BR não é garantido pelo treinamento original do FUSION (base Phi-3.5, foco em inglês) — validar com `tests/fusion_ptbr/test_fusion.py` antes de productizar. Se a qualidade for insuficiente, usar Qwen3-VL-2B.

**VRAM:** FUSION-3B: 8 GB quantizado (4-bit) ou 12–16 GB FP16. Qwen3-VL-2B: ~2–3 GB em Q4_K_M. A rota `yby-vision` não entra nos fallbacks de outros níveis para evitar latência.

## D15 — Malha de 4 Nós e Módulos A, B e D no YBY SEED (2026-11-26)

Autoriza a evolução modular da malha de 4 nós em `src/yby/` (PC Hub `desktop-yby`, Baseus Bowie MC2 Air, Xiaomi 12 via Tailscale/Termux/PocketPal e contratos MQTT para o LILYGO T-Watch S3 Plus), mantendo o núcleo `yby ask` (D5/D12) intacto sem exigir Docker, Redis ou Postgres:

- **Escopo de repositório (D1/D7 preservados):** o firmware C++/LVGL do T-Watch S3 Plus (Módulo C) permanece fora do `yby-seed`. O hub expõe apenas os contratos Pydantic e tópicos MQTT (`yby/audio/state`, `yby/nodes/twatch/telemetry`, `yby/nodes/twatch/cmd`, `yby/nodes/twatch/voice`).
- **Roteamento cognitivo e modelos (adendo a D4/D12):** `qwen2.5-coder:3b` segue como padrão leve em VRAM (`yby-local` / `yby-fast`); o perfil opcional `yby-code` (7B híbrido GPU+RAM) e o failover `yby-mobile-fallback` (PocketPal no Xiaomi 12 em `127.0.0.1:8080` via Tailscale) entram no módulo `src/yby/routing/`. O `PrivacyGate` é fail-closed: payloads com `sensitivity="private"`, dados de `pgvector`, telemetria MQTT, áudio bruto ou segredos/PII nunca alcançam `yby-cloud-frontier`. Toda chamada de nuvem passa por `sanitize_for_cloud` e grava metadados no `CloudUsageLog`.
- **Áudio não-bloqueante (adendo a D11):** `src/voice/` (faster-whisper + Piper via CLI) permanece estável. `src/yby/audio/` adiciona pipeline assíncrono opcional para PipeWire/Baseus Bowie MC2 Air (HFP/A2DP), `Whisper.cpp` e `Kokoro-82M` em CPU (preservando os 4 GB de VRAM da GTX 1650 para o LLM), publicando o estado em `yby/audio/state`.
- **Edge Sync e empacotamento:** `src/yby/edge_sync/` recebe lotes idempotentes do Xiaomi 12 autenticados via `check_token` (`src/gateway/auth.py`), gravando em PostgreSQL + `pgvector` (com fallback WAL em SQLite). Dependências extras da malha (`redis`, `psycopg[binary]`, `pgvector`) ficam em `[project.optional-dependencies].mesh` (`pyproject.toml` / `uv`) e `requirements-mesh.txt`, com serviços Docker sob `--profile mesh` em `docker-compose.yml`.

## D16 — Módulo C: contratos Watch no seed; firmware em yby-watch (2026-12-03)

Consolida as escolhas do wearable de pulso (**1A, 2C, 3A, 4A, 5A, 6A**) sem reintroduzir `firmware/` no `yby-seed`. **Substitui** qualquer redação (ex.: PR #150) que autorizava `firmware/twatch_s3_plus/` dentro deste repositório.

- **Fronteira de repositório (D1/D7/D15 preservados):** o firmware C++/LVGL/ESP-IDF do LILYGO T-Watch S3 Plus vive **somente** em [yby-watch](https://github.com/FRANK1-AZZA-Tekk/yby-watch). O `yby-seed` expõe contratos Pydantic e tópicos MQTT em `src/yby/audio/schemas.py` e a especificação canônica em `docs/WATCH_CONTRACTS.md`. Sem árvore `firmware/`, sem PlatformIO neste repo.
- **1A — Conectividade:** Wi-Fi STA + MQTT QoS 1; broker primário no PC Hub; failover opcional para Mosquitto no Xiaomi 12; BLE off por padrão no device (implementação no `yby-watch`).
- **2C — Voz via atalhos (cliente fino):** microfone/amp do relógio inativos no MVP; captura/TTS no Baseus (Módulo B). Atalhos enviam `TWatchVoiceEnvelope` (`transcript`, `audio_b64=null`, `sensitivity="private"`) em `yby/nodes/twatch/voice`. Cérebro (roteamento, privacy, LLM) permanece no PC Hub.
- **3A / 4A / 5A — UI, energia, háptico:** carrossel LVGL, PMU `AXP2101` e `DRV2605` são escopo do `yby-watch`; o hub só envia/recebe `TWatchCommand` / `TWatchTelemetry` / `AudioStateEvent`.
- **6A — Flash/backup:** automação USB (esptool / build) fica em scripts futuros do seed **apontando para o tree do `yby-watch`**, ou no próprio `yby-watch` — nunca recria `firmware/` aqui. Flash exige HITL (D10).
- **PRIVACY:** envelopes de voz do Watch são `sensitivity="private"`; PrivacyGate fail-closed (D12/D15).
