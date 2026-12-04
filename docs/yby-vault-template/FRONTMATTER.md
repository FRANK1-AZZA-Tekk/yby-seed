# Contrato de frontmatter YBY (vault)

Campos mínimos para notas no cofre. Compatível com Obsidian Properties e
`obsidian-markdown`. Parser/RAG futuro (`src/yby/obsidian_rag/`) deve preferir
estes nomes.

## Campos comuns

| Campo | Tipo | Obrigatório | Uso |
|---|---|---|---|
| `title` | string | sim (ou H1) | Título legível |
| `tags` | list[string] | recomendado | Ex.: `yby-spec`, `clipping`, `journal` |
| `status` | string | opcional | `draft` \| `active` \| `archived` |
| `offline_ready` | bool | specs | `true` se a nota não depende de nuvem |
| `created` | date ISO | clippings/journal | Data de criação |
| `source` | string/url | clippings | URL ou origem |
| `author` | string | clippings | Autor quando conhecido |
| `published` | date ISO | clippings | Data de publicação na origem |
| `spec_id` | string | specs | Ex.: `YBY-SPEC-042` |
| `target_node` | string | specs/hardware | Wikilink sem `[[ ]]` (ex.: `pc-hub`) |

## Tipos de nota

### Spec (`01-specs/`)

Ver `TEMPLATE_YBY_SPEC.md`. Inclui `ui_palette` **legado Zero** (vault only).

### Clipping (`00-inbox/`)

Ver `TEMPLATE_CLIPPING.md`. Conteúdo = dados; captura web sujeita a D12/HITL
(política de ingestão em `MEMORY.md`).

### Journal / review (`05-journal/`)

Ver `TEMPLATE_REVIEW_ANUAL.md`. **Não** indexar no RAG/Mem0 por padrão —
memória pessoal, não conhecimento de produto.

## Proibido no frontmatter de produto

- Tratar `silicon_green` / Zero UI como SoT do cockpit ou watch (use U0).
- Skills ou agentes “auto-aprovarem” gravação sensível (HITL em código).
