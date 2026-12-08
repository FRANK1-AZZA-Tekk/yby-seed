# Checklist — Fase P (PC Hub sempre ligado)

Marcar conforme execução no hardware real. Alinhado a [PHASE-P.md](PHASE-P.md) e [PHASE-P-DECISIONS.md](PHASE-P-DECISIONS.md).

**Não marque itens como feitos sem hardware.** Agentes/CI não substituem reboot, Syncthing real nem restauração no PC Hub.

**Qualificadores:** use **VALIDADO_REPO** (repositório/VM/CI) ou **VALIDADO_HUB** (PC Hub físico). A coluna abaixo é só **VALIDADO_REPO**. **“P aceito” exige o checklist do Hub físico** (Fases 1–6 abaixo ainda desmarcadas) — VALIDADO_REPO **não** fecha a Fase P.

## Verificação parcial (repo / CI / cloud agent)

Antes do Hub, rode o runner local — ele valida automaticamente tudo o que é verificável no repositório/VM (units systemd, backup + restauração real em pasta temporária, alerta visível do Ollama, validação loopback-only `hub --check-ports`, D12 e `make doctor`); itens de hardware físico ficam explicitamente como `SKIP`:

```bash
bash scripts/phase-p-check.sh
```

Saída típica: `PASS` nos checks automatizados do repo + `SKIP` nos itens que exigem o PC Hub físico. **FAIL** = regressão no repo; corrija antes de ir ao Hub.

## Status dos 8 critérios de aceite (PHASE-P.md)

Resumo transparente: o que já está **VALIDADO_REPO** (automação no repositório/VM) vs o que depende de **execução física no PC Hub** (ainda sem VALIDADO_HUB):

| # | Critério (`docs/PHASE-P.md`) | VALIDADO_REPO (repo / VM) | PC Hub físico (hardware) |
|---|------------------------------|---------------------------|--------------------------|
| 1 | `yby-hub.service` ativo (`systemctl --user`) | **VALIDADO_REPO** — unit sincronizada (`scripts/` e `deploy/systemd/`) + instalador testado em `tests/test_phase_p.py` | Pendente de `systemctl --user status yby-hub` no Hub |
| 2 | Início automático após reboot (`enable-linger`) | **VALIDADO_REPO** — `WantedBy=default.target`, `After=network-online.target ollama.service` e dica `enable-linger` verificados | Pendente de reboot físico no PC Hub |
| 3 | Reinício automático + alerta visível em falha | **VALIDADO_REPO** — `Restart=on-failure`, `RestartSec=10` + alerta visível `[ALERTA YBY HUB]` em `stderr` e recuperação `[OK YBY HUB]` (`tests/test_platform_hub.py`) | Pendente de simulação real de queda do processo/Ollama no Hub |
| 4 | Vault sincronizado pelo Syncthing | **VALIDADO_REPO** — exemplos `examples/syncthing/` + `.stignore.example` ignorando `.yby/` | Pendente de sync real PC↔Hub |
| 5 | Backup local restaurável (retenção 7) | **VALIDADO_REPO** — `scripts/backup-vault.sh` testado de ponta a ponta (backup, retenção 7, restauração real e proteção contra sobrescrita em `tests/test_phase_p.py` e `phase-p-check.sh`) | Pendente de habilitar `yby-vault-backup.timer` e restaurar no Hub |
| 6 | Nenhuma porta além de loopback exposta | **VALIDADO_REPO** — `python yby.py hub --check-ports` (`validate_loopback_config` + parser `/proc/net/tcp`), `.env.example` e units testados em `tests/test_platform_hub.py` e `tests/test_phase_p.py` | Pendente de conferir `ss -tlnp` no Hub em produção |
| 7 | Nenhuma chamada à nuvem sem D12 | **VALIDADO_REPO** — falha do Ollama nunca aciona nuvem (`tests/test_engine.py`, `tests/test_cloud_usage_log.py`) e alerta reforça política D12 | Pendente de confirmar `.env` do Hub sem chaves cloud |
| 8 | Testes e Ruff passando (`make check`) | **VALIDADO_REPO** — `make doctor`, `make lint` e `make test` verdes no SHA medido | Reexecutar após `git pull` no Hub |

### Roteiro rápido de validação pós-reboot no PC Hub

Após instalar com `bash scripts/install-hub-service.sh --enable` e `loginctl enable-linger "$USER"`, execute `sudo reboot` e, ao voltar, rode:

```bash
systemctl --user status yby-hub.service --no-pager
python yby.py hub --once
python yby.py hub --check-ports
ss -tlnp | grep -E '11434|python|yby' || true
```

## Como rodar no Hub (guia rápido)

Ordem sugerida com as [decisões do dono fechadas](PHASE-P-DECISIONS.md) (8/8 em 2026-11-19; todas as recomendações):

1. Inventário (Fase 1): usuário Linux, `YBY_VAULT_PATH`, Python, `ollama list`, Syncthing instalado.
2. Serviço: `bash scripts/install-hub-service.sh --enable` → `systemctl --user status yby-hub` → `loginctl enable-linger $USER` se login sem GUI.
3. Saúde: `python yby.py hub --once` e reboot completo (Fase 3 / Fase 6).
4. Syncthing (serviço de usuário): só a pasta do vault; ver `examples/syncthing/` + `.stignore.example` (Fase 4).
5. Backup: `YBY_BACKUP_DIR=~/backups/yby-vault` + `bash scripts/backup-vault.sh` e restauração em pasta vazia — [BACKUP.md](BACKUP.md) (Fase 5).
6. Nuvem: hub **sem** chaves no `.env` na estabilização; confirmar que falha de Ollama **não** chama nuvem (D12 / #42).

Itens abaixo continuam para execução no **hardware real** — não marcar como feitos só por docs/CI / `phase-p-check.sh`.

## Fase 1 — Inventário

- [ ] Confirmar usuário Linux e diretório do projeto.
- [ ] Confirmar caminho do vault Obsidian.
- [ ] Confirmar Python e versão.
- [ ] Confirmar Ollama instalado e modelo disponível.
- [ ] Confirmar Syncthing instalado.

## Fase 2 — Serviço systemd

- [ ] Criar unidade systemd apenas para o usuário atual, se possível.
- [ ] Definir `Restart=on-failure`.
- [ ] Definir `RestartSec`.
- [ ] Definir `After=network-online.target`.
- [ ] Definir `Wants=network-online.target`.
- [ ] Definir `WorkingDirectory`.
- [ ] Definir `EnvironmentFile`.
- [ ] Garantir que segredos fiquem fora do repositório.

## Fase 3 — Boot e saúde

- [ ] Habilitar serviço no boot.
- [ ] Testar reboot.
- [ ] Criar comando de status.
- [ ] Criar log local.
- [ ] Validar que o serviço não expõe porta pública.

## Fase 4 — Syncthing

- [ ] Sincronizar apenas a pasta do vault.
- [ ] Ignorar `.yby/`, caches e arquivos temporários.
- [ ] Validar sincronização entre PC e servidor.
- [ ] Garantir que segredos não entrem na pasta sincronizada.

## Fase 5 — Backup

- [ ] Criar backup local diário.
- [ ] Manter no mínimo 7 backups.
- [ ] Testar restauração real.
- [ ] Garantir que backup não sobrescreva o vault.
- [ ] Registrar local e retenção.

## Fase 6 — Validação final

- [ ] Reboot completo.
- [ ] Falha simulada do serviço.
- [ ] Falha simulada do Ollama.
- [ ] Falha simulada de rede.
- [ ] Restauração do backup.
- [ ] Nenhuma chamada de nuvem sem autorização.
