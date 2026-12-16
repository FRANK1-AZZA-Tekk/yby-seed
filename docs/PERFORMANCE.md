# Performance — medições reais

Somente tempos observados. Sem metas nem números inventados.

**HEAD medido:** `3ae31ed` (`main`, pós #228) · sessão 2026-12-16 · worktree de scan / Lote A

| Medição | Tempo | Fonte |
|---|---|---|
| `pytest tests -q` (suíte completa) | **24.49s** (1444 passed, 5 skipped, 2 warnings) | corrida única no HEAD |
| `test_doctor_passes` | **3.68s** (~3.7s) | top durations da mesma corrida |
| `test_ast_guard` (caso timeout) | **4.03s** (~4.0s) | top durations da mesma corrida |
| `test_rag_optimizer` | **2.90s** (~2.9s) | top durations da mesma corrida |

Reconfirmação Lote A (mesmo SHA, outra corrida): `1444 passed, 5 skipped` em **24.33s**.
