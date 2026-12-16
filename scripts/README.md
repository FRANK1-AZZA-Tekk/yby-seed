# Scripts operacionais

Paths estáveis na raiz de `scripts/` (Makefile, CI, units systemd e allowlist dependem disso). **Não** reorganizar em subpastas sem atualizar consumidores.

| Domínio | Arquivos | Uso |
|---|---|---|
| Doctor / gates | `doctor.py`, `phase-p-check.sh`, `check_u0_tokens.py` | `make doctor`; Fase P; sync U0 CSS↔watch |
| Eval | `eval_offline.py`, `eval_rag.py` | `make test-eval` / `test-rag` |
| Skills | `validate_skills.py` | Validação do catálogo `skills/` |
| Hub / backup | `install-hub-service.sh`, `yby-hub.service`, `backup-vault.sh`, `yby-vault-backup.*` | Platform D9 |
| CI | `pr_auto_review.py` | workflow PR Review |
| Demos / legado | `glass_sim.py`, `setup-dev.sh` | Glass offline; setup antigo |
| Feed MQTT | `simulate_yby_feed_mqtt.py` | Card de teste no Mosquitto local (`--self-check` sem broker) |

Espelho do unit do hub também em `deploy/systemd/` (teste phase-p exige sync). SoT de instalação: **este** diretório.

Índice do repo: [docs/README.md](../docs/README.md).
