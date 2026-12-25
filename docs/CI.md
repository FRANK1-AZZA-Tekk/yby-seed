# CI e revisão de PRs

O que o repositório realmente valida hoje. Sem deploy automático e sem publicação de secrets.

## Gate bloqueante (GitHub Actions)

Workflow: [`.github/workflows/ci.yml`](../.github/workflows/ci.yml)

Dispara em:

- `pull_request` (qualquer branch)
- `push` (qualquer branch, incluindo feature)

Caminho oficial de instalação: **pip** + `requirements-hashed.txt` + `requirements-dev-hashed.txt` + `--require-hashes` + `.venv` local. As faixas continuam em `requirements.txt` e `requirements-dev.txt`. A regra do repositório proíbe `uv`. A migração do CI para `uv` foi **recusada**; este workflow não usa `uv run`, `uv sync` nem `uv.lock`. Motivo: [ARQUITETURA-DECISOES.md](ARQUITETURA-DECISOES.md).

Actions estão pinadas no SHA do tag (`checkout` v4, `setup-python` v5, `setup-node` v4, `upload-artifact` v7.0.2), resolvido na API do GitHub no momento da alteração.

Jobs bloqueantes (falha = PR vermelho), matriz Python **3.11** e **3.12**:

1. **Doctor** — `pip install --require-hashes`; `make doctor`
2. **Lint** — `make lint` (`ruff check src tests`; regras `E9`, `F`, `I`; `S` e `B` só em `src/security`, `src/gateway` e `src/supervisor`)
3. **Test** — `make test` (`pytest tests -q`). No runner `ubuntu-24.04`, o job libera user namespace (`kernel.apparmor_restrict_unprivileged_userns=0`) para o sandbox conseguir isolar a rede. Sem isso o executor recusa a execução e os testes de código seguro falham.
4. **SBOM** — `pip install cyclonedx-bom` no job; gera `sbom.cdx.json`; publica com `actions/upload-artifact`
5. **Cockpit Vitest** — `ui/cockpit` existe (`package.json` + `package-lock.json`); `npm ci` + `npm test`

Python **3.14** entra na mesma matriz de Doctor, Lint e Test com `continue-on-error: true`. Não é bloqueante.

Job **Security** (`continue-on-error: true` desde 2026-12-25; comentário no workflow marca 2027-01-31 para virar bloqueante):

- instala `pip-audit` e `bandit` só no job (não entram em `requirements*.txt`)
- `pip-audit -r requirements.txt -r requirements-dev.txt`
- `bandit -r src -ll`

Desenvolvimento local documentado: **3.12+**. Este ambiente de validação local tem só Python 3.12. A matriz 3.11/3.14, os scanners e o upload do SBOM só o runner do GitHub executa.

Localmente, o mesmo gate Python:

```bash
make setup    # uma vez
make check    # doctor + lint + test
```

O gate local de lint é `make lint` (`ruff check src tests`). `S` e `B` não se aplicam a `examples/`, `scripts/` nem `process-manager/`.

**Type check (mypy):** está em `requirements-dev.txt` e no `.venv`, mas **não** entra no gate — o legado falha em massa (dezenas de erros). O gate real é ruff + pytest.

**Scanners:** `pip-audit` e `bandit` rodam no job Security, instalados só nesse job. `pyright` continua fora do CI. Dependência nova no repositório exige aprovação explícita.

**Ruff gradual:** o gate mantém `E9`, `F` e `I`. `S` e `B` valem só em `src/security`, `src/gateway` e `src/supervisor`; o restante de `src` e `tests` ignora essas regras (`S101` em testes, volume legado). `E` (inclui E501) e `UP` ficam de fora.

### Branch protection (manual, mantenedor)

Para o CI de fato bloquear merge em `main`:

1. GitHub → Settings → Branches → Branch protection rule em `main`
2. Exigir status checks dos jobs `Doctor (Python 3.11)`, `Doctor (Python 3.12)`, `Lint (Python 3.11)`, `Lint (Python 3.12)`, `Test (Python 3.11)`, `Test (Python 3.12)`, `SBOM` e `Cockpit Vitest` do workflow **CI**. Não exigir `Security` nem a matriz `3.14` enquanto `continue-on-error` estiver ativo.
3. Não permitir bypass sem revisão, se o time quiser

Sem essa regra no GitHub, o workflow ainda falha o check, mas o merge pode ser forçado.

Sem execução no runner do GitHub, a matriz 3.11/3.14, `pip-audit`, `bandit` e o upload do artefato SBOM não ficam validados. O gate local continua `make doctor`, `make lint` e `make test`.

## Revisão automática de PRs

Workflow: [`.github/workflows/pr-review.yml`](../.github/workflows/pr-review.yml)

- Comenta (ou atualiza) um checklist no PR com achados determinísticos (legado tocado, possíveis secrets no diff, código sem teste).
- Não chama APIs de nuvem; não altera o código; não é o gate de merge (o CI é).

Script: `scripts/pr_auto_review.py` (também rodável localmente após um commit).

## Cursor Bugbot (opcional)

Se a conta/organização tiver **Cursor Bugbot** (ou Bugbot no marketplace GitHub):

1. Instale o GitHub App do Cursor / Bugbot no repositório `yby-seed`
2. Em Cursor → Settings → Bugbot (ou documentação atual da Cursor), habilite revisão automática de PRs
3. Confirme que o app tem permissão de leitura de código e comentários em PR

Com Bugbot ativo, ele passa a ser a revisão LLM principal; o workflow `PR Review` permanece como rede de segurança determinística. Se Bugbot não estiver disponível, só o Action acima comenta.

Não há chave de Bugbot no repositório — a ativação é configuração da conta/org, não código.
