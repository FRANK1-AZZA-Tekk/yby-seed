# Matriz de requirements

Arquivos na **raiz** (Makefile, CI e `scripts/doctor.py` dependem disso). Não mover sem atualizar setup.

| Arquivo | Uso | Quem instala |
|---|---|---|
| `requirements.txt` | Faixas do core runtime (`ask`, safety, …) | fonte do lock; `pip-audit` |
| `requirements-dev.txt` | Faixas de pytest, ruff, qualidade | fonte do lock; `pip-audit` |
| `requirements-hashed.txt` | Lock do core com hashes (`pip-compile --generate-hashes`) | `make setup`, CI (`--require-hashes`) |
| `requirements-dev-hashed.txt` | Lock de dev com hashes, restrito pelo lock do core | `make setup`, CI (`--require-hashes`) |
| `requirements-voice.txt` | STT/TTS opcional | manual |
| `requirements-iot.txt` | MQTT opcional (`paho-mqtt` também no core) | manual |
| `requirements-mesh.txt` | Redis / pgvector (malha) | manual / `uv sync --extra mesh` |
| `requirements-vision.txt` | FUSION-X opcional | manual |
| `requirements-wasm.txt` | Extism/libextism opcional (runtime Wasm) | manual / extra `wasm` |

Legado: `tests/requirements.txt` apenas **redireciona** para `requirements-dev.txt` (compatível com `scripts/setup-dev.sh`).

`pyproject.toml` espelha parte das deps e extras; o caminho oficial do CI instala os locks com hash.

Regenerar os locks (não adiciona `pip-tools` ao repositório; instale só na hora, no `.venv`):

```bash
.venv/bin/pip install pip-tools
.venv/bin/pip-compile --generate-hashes --allow-unsafe --output-file=requirements-hashed.txt requirements.txt
.venv/bin/pip-compile --generate-hashes --allow-unsafe --constraint=requirements-hashed.txt --output-file=requirements-dev-hashed.txt requirements-dev.txt
```

Os locks atuais foram gerados com Python 3.12. `requirements.txt` limita `rpds-py<2026.12` porque `2026.12.2` exige Python `>=3.12` e a matriz bloqueante inclui 3.11. Instalação: `pip install --require-hashes -r requirements-hashed.txt -r requirements-dev-hashed.txt`.

Ver também [DEV.md](DEV.md). Por que `uv` fica fora: [ARQUITETURA-DECISOES.md](ARQUITETURA-DECISOES.md).
