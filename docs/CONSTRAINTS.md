# CONSTRAINTS — barra de qualidade YBY (agentes)

Inspirado em *constraint-driven-development* (agent-skills), sem instalar o pack externo.

## Sempre verdadeiro

| Constraint | Evidência |
|---|---|
| Function over Form | Diff mínimo; sem chrome decorativo |
| Offline-first (D12) | Sem fallback silencioso para nuvem |
| HITL em código | Skills/LLMs **não** aprovam |
| Sem deps novas sem auditoria + S1 | `requirements*` só com aprovação |
| Sem alterar runtime fora do escopo | `ask` / firmware / Compose só se pedido |
| Testes passam no escopo | `make doctor` · `make lint` · `make test` (seed); Vitest cockpit se UI |
| Docs só do que mudou | Sem inventar endpoints |

## Limiares sugeridos

- PR focado (~mudança lógica única; preferir fatias pequenas).
- Touch web ≥ 48px; watch ≥ 44px (`DESIGN.md` / `YBY_HEX_*`).
- Contraste texto AA (fg/bg; muted ≥ 4.5:1 em bg).
- Sem `transition: all`; honrar `prefers-reduced-motion`.
- Sem glass/roxo/glow/Zero green `#00FF66` no produto.

## Definition of Done (qualquer mudança)

1. Aceite da tarefa atendido.
2. Evidência (teste, log, screenshot) — “parece certo” não basta.
3. Docs diretamente afetados atualizados (ou nota de por que não).
4. Sem secrets no diff.
5. Rollback descrito se comportamento mudar.
