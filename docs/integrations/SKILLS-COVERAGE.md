# Cobertura: agent-skills / EGM ↔ skills YBY

Sem `npx skills add`. Metodologia espelhada; skills canônicas ficam no repo.

## Mapa Addy → YBY

| agent-skills (conceito) | Seed | Core |
|---|---|---|
| `/spec` | `speckit-specify` | — |
| `/plan` | `speckit-plan` / `tasks` | `yby-core-orient` |
| `/build` | `speckit-implement` | — |
| `/test` | `make test` + constituição | `yby-prompt-eval` |
| `/review` | `yby-audit-s1-s4` | `yby-hitl-policy` / `yby-tool-risk` |
| `/constraints` | [CONSTRAINTS.md](../CONSTRAINTS.md) | `_COMMON_SECURITY.md` |
| doubt-driven / EGM | `yby-egm-review` | review ADR fresco |
| frontend / a11y | `docs/ui/A11Y-CHECKLIST.md` + DESIGN.md | — |
| webperf | checklist opcional via chrome-devtools (dev) | — |
| firmware | `yby-firmware-safe` | `yby-wearable-thin-client` |
| memory / private | — | `yby-memory-boundaries` / `yby-private-mode` |
| OS offline | `yby-os-checklist` | — |

## Gaps (aceitos nesta onda)

| Gap | Mitigação |
|---|---|
| Pack Addy completo | Não instalar; CONSTRAINTS + DoD nas skills |
| webperf skill dedicada | CHROME-DEVTOOLS-MCP.md (dev) |
| EVAL.yaml por skill | `yby-prompt-eval` no core cobre prompts orch |

## Domínios YBY (organização)

firmware · security · research · product/docs · testing · architecture · wearable · memory · HITL
