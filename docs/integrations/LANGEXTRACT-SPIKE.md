# Spike documental — langextract + Ollama (G4)

**Status:** spike **sem** `pip install`. Nenhuma dep adicionada a `requirements*`.

## Objetivo

Avaliar [google/langextract](https://github.com/google/langextract) para extração estruturada com rastreabilidade (`char_interval`) em dossiês/radar YBY Research, preferindo **Ollama local**.

## Hipótese

`lx.extract(..., model_id=<tag Ollama>)` pode alimentar excertos `[SRC-nn]` com citação ao texto-fonte, melhorando o dossier_builder sem Gemini cloud.

## Passos futuros (só após auditoria + S1)

1. Auditar licença, deps transitivas, egress.
2. Ambiente isolado (venv scratch): `pip install langextract` — **não** no venv produto sem aceite.
3. Fixture local redigida (sem PII): 1–2 exemplos `ExampleData` com `extraction_text` verbatim.
4. Rodar contra Ollama (`nomic`/`llama` disponível); medir alinhamento e falhas.
5. Se útil: proposta de integração em `src/yby_scout/research/` com OFFGRID gate; senão, arquivar spike.

## Critérios de sucesso do spike

- Extrações com intervalo de caracteres utilizável em Markdown Obsidian.
- Funciona offline com Ollama; Gemini API **não** obrigatória.
- Sem regressão no path `ask`.

## Não fazer agora

- Não adicionar ao `requirements.txt`.
- Não chamar Gemini API sem confirmação e log.
- Não misturar com runtime MQTT/watch.
