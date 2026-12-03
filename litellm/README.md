# LiteLLM (espelho legado)

A configuração **canônica** do projeto é [`litellm_config.yaml`](../litellm_config.yaml) na **raiz** do repositório (D3/D4).

Este diretório (`litellm/config.yaml` + `.env.example`) é um **espelho/legado**. Prefira editar a raiz. Não delete este diretório sem aprovação explícita.

O comando `yby ask` **não** depende deste proxy: usa `src/engine` (Ollama + nuvem direta). O proxy LiteLLM é opcional/legado de custo.

Ver [docs/DEV.md](../docs/DEV.md) e [docs/REQUIREMENTS.md](../docs/REQUIREMENTS.md).
