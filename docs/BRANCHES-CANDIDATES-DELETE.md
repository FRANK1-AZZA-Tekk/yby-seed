# Branches remotas candidatas a delete (SEED)

**Política:** listar apenas. **Não** apagar branches remotas sem aprovação explícita com SHA de recuperação.

Critério desta lista: branches `origin/cursor/*` com último commit em **2026-11-11** (onda inicial) e sem PR aberto conhecido na consolidação 2026-12. Revalidar antes de qualquer `git push --delete`.

## Candidatas (2026-11-11)

| Branch | Tip date | Nota |
|---|---|---|
| `cursor/actions-layer-c31b` | 2026-11-11 | provável merged/superseded |
| `cursor/audit-fixes-c31b` | 2026-11-11 | |
| `cursor/d12-cloud-fallback-ed62` | 2026-11-11 | |
| `cursor/debug-gate-cli-ed62` | 2026-11-11 | |
| `cursor/debug-repo-recovery-3a6f` | 2026-11-11 | |
| `cursor/dev-org-docs-c31b` | 2026-11-11 | |
| `cursor/doc-governance-ed62` | 2026-11-11 | |
| `cursor/fix-vercel-ignored-build-c31b` | 2026-11-11 | |
| `cursor/ollama-perf-security-ed62` | 2026-11-11 | |
| `cursor/ollama-provider-tuning-ed62` | 2026-11-11 | |
| `cursor/phase-p-spec-5b1a` | 2026-11-11 | |
| `cursor/phase-p-systemd-ed62` | 2026-11-11 | |
| `cursor/pillar-notes-c31b` | 2026-11-11 | |
| `cursor/platform-layer-c31b` | 2026-11-11 | |
| `cursor/repo-consolidation-fef8` | 2026-11-11 | ponte docs antiga |
| `cursor/safety-gate-c31b` | 2026-11-11 | |
| `cursor/sandbox-runtime-hardening-ed62` | 2026-11-11 | |
| `cursor/voice-layer-c31b` | 2026-11-11 | |
| `cursor/yby-ask-hybrid-engine-c31b` | 2026-11-11 | |

## Não apagar sem revisão

- Qualquer branch com PR **aberto**
- Branches de 2026-11-27+ ainda referenciadas em issues
- `main` / tags / branches de release

## Como apagar (após OK)

```bash
# 1) anotar SHA: git rev-parse origin/<branch>
# 2) git push origin --delete <branch>
```

Rollback: recriar branch a partir do SHA anotado.
