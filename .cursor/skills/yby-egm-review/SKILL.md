---
name: yby-egm-review
description: >-
  Review de especificação/ADR no estilo Elephant–Goldfish: redigir com contexto
  do projeto e revisar em contexto fresco. Use para specs, ADRs e planos YBY.
compatibility: "YBY SEED / yby-core — Function over Form; não substitui pytest nem HITL"
---

# YBY EGM Review (Elephant / Goldfish)

Inspirado em [google/elephant-goldfish-model](https://github.com/google/elephant-goldfish-model). **Texto only** — sem plugin Antigravity obrigatório.

## Papéis

| Papel | Contexto | Faz |
|---|---|---|
| **Elephant** | Projeto, requisitos, decisões anteriores | Redige brief/spec/ADR |
| **Goldfish** | Só o documento + fontes citadas (sem chat anterior) | Achados: ambiguidades, riscos, gaps |
| **Humano** | Objetivos reais | Resolve trade-offs e aprova |

## Quando usar

- Nova feature / ADR / plano cross-repo (seed ↔ core ↔ watch).
- Antes de implementar mudanças de política, HITL, firmware ou cloud.

## Passos

1. **Elephant:** rascunho com links a ADRs/`DECISIONS.md`/`DESIGN.md`/`REPOS.md`.
2. **Goldfish:** em subagente ou sessão limpa, revisar só o rascunho + arquivos referenciados.
3. Checklist Goldfish:
   - Premissas não ditas?
   - Offline-first / OFFGRID respeitado?
   - HITL ainda em código (não em skill)?
   - Watch continua cliente fino?
   - Deps novas? Install sem auditoria?
   - Critérios de aceite e rollback presentes?
4. **Humano:** aceitar, rejeitar ou pedir revisão.
5. **Drift (opcional):** comparar spec mergeada com o código atual.

## Definition of Done

- Achados Goldfish listados (mesmo que “nenhum”).
- Decisões humanas registradas no doc.
- Evidência de gates locais se houver código (`make test` / Vitest).

## Não fazer

- Não tratar review EGM como aprovação HITL de ação perigosa.
- Não pular testes.
- Não instalar marketplaces/plugins só para rodar este fluxo.
