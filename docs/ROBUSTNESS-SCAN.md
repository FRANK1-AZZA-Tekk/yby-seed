# Scan de robustez — plano em camadas (pós visão + IoT)

Mapeamento e correções incrementais. Um PR por camada. Métricas transversais de desempenho ficam para o PR-7 futuro (documento dedicado ainda **não** existe neste repositório).

| PR | Camada | Status |
| :--- | :--- | :--- |
| **PR-1** | `src/core`, `src/engine`, `src/agent_loop` | Concluído (#113) |
| **PR-A** | Revisão da camada 1 (pós-merge #113) | Concluído (#116) |
| **PR-2** | `src/memory`, `src/rag` | Concluído (#114) |
| **PR-3** | `src/iot` | Concluído (#115) |
| PR-4 | `src/voice`, `src/vision` | Pendente |
| PR-5 | `src/safety`, `src/security` | Pendente |
| PR-6 | `src/gateway`, `src/monitoring` | Pendente |
| PR-7 | Transversal + métricas de desempenho | Pendente |

Detalhes de cada entrega: [HISTORY.md](HISTORY.md) (seção Robustez PR-n / PR-A).

## Skips conhecidos (`pytest -rs`)

Não congelar contagem de passed/skipped: medir no SHA atual com `make test` ou `pytest -rs` antes de afirmar estado. Há **mais de um** skip no código; a quantidade efetiva depende do ambiente (Pillow, Ollama, `git`, imports opcionais).

Inventário de skips no código (revisão documental 2026-12-08, referência `main` @ `a42d03c`):

| Área | Tipo | Motivo | Classe |
| :--- | :--- | :--- | :--- |
| `tests/test_assist_voice.py` (`test_desempenho_hub_pendente`) | `@pytest.mark.skip` | Desempenho pendente: sem fone/modelo real no PC Hub | Legítimo |
| `tests/test_opencode_config.py` | `skipif` / `pytest.skip` | `git` indisponível ou fora de checkout | Condicional |
| `tests/test_memory_eval.py` | `pytest.skip` | Eval híbrido com LLM local ignorado se Ollama/modelo indisponível | Condicional |
| `tests/vision/test_fusion_client.py` | `pytest.skip` | Pillow ausente — extra opcional em `requirements-vision.txt`; visão fora do `ask` | Condicional |
| `tests/test_agents_smoke.py` | `pytest.skip` | Dependência ausente ao importar módulo de agente | Condicional |

Removidos na auditoria de 2026-11-26: 14 placeholders sem asserts em `tests/test_agents.py` (8), `tests/test_gateway.py` (3) e `tests/test_rag.py` (3). Os motivos declarados ("não implementado", "fixtures pendentes") estavam desatualizados: as classes existem e o comportamento tem testes reais (`tests/test_*_agent.py`, `tests/test_vault.py`, `tests/gateway/`, `tests/test_gateway_auth.py`, `tests/rag/`, `tests/test_deep_scan_regressions.py`).

## PR-A — checklist (core / engine / agent_loop)

| Item | Estado |
| :--- | :--- |
| HTTP retry/backoff (`_post_with_retry`, 408/429/502/503/504) | OK (#113) |
| `HybridEngine.close()` / provedores | OK (#113) |
| `tool_timeout_seconds` no `ControlledAgentLoop` | OK (#113) |
| `OllamaClientError` + timeouts no legado | OK (#113) |
| Exceção não prevista em tool → `status=error` (sem crash) | Corrigido (PR-A) |
| `yby ask` / `ask --voice` / `listen` / `agent --local` chamam `close()` em `finally` (sucesso, erro e `KeyboardInterrupt`) | OK (#125, #126, #163) |
| `close()` não mascara `SystemExit`/`KeyboardInterrupt` pendentes (helper `_close_resource`) | OK (#121; testes em `tests/test_ask_cli.py`, `tests/test_agent_cli.py`, `tests/test_cli_close_interrupt.py`) |
