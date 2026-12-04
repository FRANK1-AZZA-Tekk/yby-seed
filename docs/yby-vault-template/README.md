# YBY Vault Template (O1)

Modelo estrutural do cofre Markdown (Obsidian-compatible). SoT operacional:
[`docs/MEMORY.md`](../MEMORY.md). Governança de agentes:
[`.cursor/rules/yby-core.mdc`](../../.cursor/rules/yby-core.mdc).

**Princípio:** Function over Form · offline-first (D12) · Mem0 ≠ vault/RAG.

## Mapa de pastas

| Pasta | Uso YBY | Conceito próximo (kepano-obsidian) |
|---|---|---|
| `00-inbox/` | Capturas brutas, clippings, notas do dia | Daily + Clippings |
| `01-specs/` | Specs determinísticas (`YBY-SPEC-*`) | Templates / Evergreen técnico |
| `02-architecture/` | Topologia (`.canvas`), ADRs em prosa | Architecture notes |
| `03-hardware/` | Inventário `.base` + fichas de nós | Categories / Projects |
| `04-Evolucao/` | Changelog / evolução do produto | Periodic notes |
| `05-journal/` | Reviews pessoais (fora do `ask` / RAG) | Ritual / journal |
| `auto/` (runtime) | Notas do classificador local (`ask`/`agent`) | — (só com `YBY_VAULT_PATH`) |

Pastas `auto/` e `.yby/` existem no vault **do usuário** (`YBY_VAULT_PATH`), não neste template de docs.

## Fronteiras de memória

| Store | Conteúdo | Não fazer |
|---|---|---|
| Vault Markdown (este modelo) | Specs, hardware, clippings, auto-notas | Misturar PII de journal no índice sem política |
| Mem0 (yby-core) | Memória pessoal de conversa | Tratar como RAG de docs |
| Open Notebook / Surreal | KB curada | Confundir com vault Syncthing |

Ver skill `yby-memory-boundaries` no yby-core.

## Contratos de nota

- Specs: [`01-specs/TEMPLATE_YBY_SPEC.md`](01-specs/TEMPLATE_YBY_SPEC.md)
- Clipping: [`00-inbox/TEMPLATE_CLIPPING.md`](00-inbox/TEMPLATE_CLIPPING.md)
- Review anual (inspiração): [`05-journal/TEMPLATE_REVIEW_ANUAL.md`](05-journal/TEMPLATE_REVIEW_ANUAL.md)
- Frontmatter canônico: [`FRONTMATTER.md`](FRONTMATTER.md)

## Identidade visual no vault

- **Produto** (cockpit / watch): monócromo U0 — [`docs/ui/DESIGN.md`](../ui/DESIGN.md).
- **Legado Zero** em templates de spec (`ui_palette` / Silicon Green): só cofre histórico — **não** é token de produto.

## Referências externas (inspiração, sem cópia)

- [kepano/kepano-obsidian](https://github.com/kepano/kepano-obsidian) — estrutura bottom-up
- [kepano/40-questions](https://github.com/kepano/40-questions) — ritual de review (sem LICENSE no upstream; não redistribuir o texto)
- [obsidianmd/obsidian-skills](https://github.com/obsidianmd/obsidian-skills) — skills após este modelo estável
