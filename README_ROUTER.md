# Roteador OpenRouter por lane

Módulo local `router_updater/`. Atualiza o ranking semanal com o catálogo real do OpenRouter e o histórico SQLite. O caminho `yby ask` continua igual até alguém plugar `select_route` / `record_outcome`.

## Boletim semanal

Grave `data/external_rankings.json` no esquema de `data/external_rankings.example.json`. Sem esse arquivo, o ranking usa `config/lanes.seed.json`, o catálogo e o SQLite.

Nomes de modelo são casados com o snapshot real. Sem correspondência segura, o nome vai para `unmatched` em `data/weekly_diff.md`. Slug não é inventado.

## Comandos

Use o Python do venv:

```bash
.venv/bin/python -m router_updater.cli fetch
.venv/bin/python -m router_updater.cli update --dry-run
.venv/bin/python -m router_updater.cli update --apply
.venv/bin/python -m router_updater.cli update --apply --run-canary
.venv/bin/python -m router_updater.cli rollback
.venv/bin/python -m router_updater.cli status
.venv/bin/python -m router_updater.cli feedback --exec-id 1 --vote up
```

`--dry-run` gera `data/weekly_diff.md` e não troca `data/router_config.json`. `--apply` faz backup em `data/router_config.prev.json` e grava o config novo de forma atômica. Canary pago só roda com `OPENROUTER_API_KEY` e `--run-canary`, respeitando `YBY_CANARY_MAX_COST_USD`.

## Timer systemd

Os arquivos em `systemd/` não são habilitados sozinhos. No PC, substitua `__YBY_ROOT__` e `__YBY_PYTHON__` (venv) e então:

```bash
systemctl --user daemon-reload
systemctl --user enable --now yby-router-update.timer
```

O timer dispara segunda-feira às 08:00.

## Plugue no fluxo atual

Quando o `HybridEngine` já decidiu nuvem, a escolha do modelo pode consultar o roteador local. Não há fallback silencioso de Ollama para nuvem.

```python
from router_updater.router import record_outcome, scrub_hook, select_route

plan = select_route("coding_exec", sensitive=False, est_tokens=1200)
outbound = scrub_hook(prompt) if plan["scrubbed_required"] else prompt
# chamar plan["primary"] ou, se plan["use_ollama_fallback"], o Ollama local
record_outcome(
    lane="coding_exec",
    model_slug=plan["primary"] or plan["ollama_model"],
    success=True,
    latency_total_ms=elapsed_ms,
    cost_usd=cost_usd,
)
```

Privacidade: `sensitive=True` ou lane `private_code` aceita só slug TEE ou fallback Ollama.
