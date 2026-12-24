# Matriz de requirements

Arquivos na **raiz** (Makefile, CI e `scripts/doctor.py` dependem disso). Não mover sem atualizar setup.

| Arquivo | Uso | Quem instala |
|---|---|---|
| `requirements.txt` | Core runtime (`ask`, safety, …) | `make setup`, CI |
| `requirements-dev.txt` | pytest, ruff, qualidade | `make setup`, CI |
| `requirements-voice.txt` | STT/TTS opcional | manual |
| `requirements-iot.txt` | MQTT opcional (`paho-mqtt` também no core) | manual |
| `requirements-mesh.txt` | Redis / pgvector (malha) | manual / `uv sync --extra mesh` |
| `requirements-vision.txt` | FUSION-X opcional | manual |
| `requirements-wasm.txt` | Extism/libextism opcional (runtime Wasm) | manual / extra `wasm` |

Legado: `tests/requirements.txt` apenas **redireciona** para `requirements-dev.txt` (compatível com `scripts/setup-dev.sh`).

`pyproject.toml` espelha parte das deps e extras; o caminho oficial do CI continua sendo os `.txt` na raiz.

Ver também [DEV.md](DEV.md).
