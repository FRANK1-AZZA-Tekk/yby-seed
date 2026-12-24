# CI e revisão de PRs

O que o repositório realmente valida hoje. Sem deploy automático e sem publicação de secrets.

## Gate bloqueante (GitHub Actions)

Workflow: [`.github/workflows/ci.yml`](../.github/workflows/ci.yml)

Dispara em:

- `pull_request` (qualquer branch)
- `push` (qualquer branch, incluindo feature)

Caminho oficial de instalação: **pip** + `requirements.txt` + `requirements-dev.txt` + `.venv` local. A regra do repositório proíbe `uv`. A migração do CI para `uv` foi **recusada**; este workflow não usa `uv run`, `uv sync` nem `uv.lock`.

Actions estão pinadas no SHA do tag (`checkout` v4, `setup-python` v5, `setup-node` v4), resolvido na API do GitHub no momento da alteração.

Jobs (falha = PR vermelho):

1. **Doctor** — Python 3.11 no runner; `pip install`; `make doctor`
2. **Lint** — `make lint` (`ruff check src tests`; regras `E9`, `F`, `I`)
3. **Test** — `make test` (`pytest tests -q`)
4. **Cockpit Vitest** — `ui/cockpit` existe (`package.json` + `package-lock.json`); `npm ci` + `npm test`

Python no GitHub: **3.11** (o `setup-python` instala no runner). Desenvolvimento local documentado: **3.12+**. Python **3.14** não entra na matriz: o interpretador não está neste ambiente de validação, e não há resultado local para afirmar.

Localmente, o mesmo gate Python:

```bash
make setup    # uma vez
make check    # doctor + lint + test
```

Aceite local extra desta fase: `ruff check .` (mesmo `select` do `pyproject.toml`).

**Type check (mypy):** está em `requirements-dev.txt` e no `.venv`, mas **não** entra no gate — o legado falha em massa (dezenas de erros). O gate real é ruff + pytest.

**Scanners não instalados / não declarados:** `pip-audit`, `bandit`, `pyright`. Não entram no CI. Dependência nova exige aprovação explícita.

**Ruff gradual:** o gate atual (`E9`, `F`) permanece. Esta fase acrescenta `I` (isort), com correção automática. `E` (inclui E501), `B`, `S` e `UP` ficam de fora: o legado gera dezenas a milhares de achados (`S101` em testes, linhas longas, anotações antigas).

### Branch protection (manual, mantenedor)

Para o CI de fato bloquear merge em `main`:

1. GitHub → Settings → Branches → Branch protection rule em `main`
2. Exigir status checks dos jobs `Doctor`, `Lint`, `Test` e `Cockpit Vitest` do workflow **CI**
3. Não permitir bypass sem revisão, se o time quiser

Sem essa regra no GitHub, o workflow ainda falha o check, mas o merge pode ser forçado.

Sem `git push` desta branch, o CI do GitHub **não** é executado daqui. Validação desta fase é só local.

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
