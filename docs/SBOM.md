# SBOM local — YBY SEED

Inventário gerado neste ambiente a partir de `requirements*.txt` e das versões instaladas em `.venv`.

## Limitação

- Este inventário local não é o SBOM CycloneDX. O job `sbom` do CI instala `cyclonedx-bom` só no runner e publica `sbom.cdx.json`.
- `uv export` é proibido pela regra local (`nunca uv`).
- `cyclonedx-bom`, `pip-audit` e `bandit` não entram nos `requirements*.txt` do repositório.
- Pacotes opcionais (voz, visão, mesh, IoT, Wasm, REA) só aparecem como instalados se já estavam no `.venv`.
- Gerado em: 2026-12-24T23:00:07Z (UTC).
- Interpretador: `3.12.3`.

## `requirements-dev.txt`

| Pacote | Constraint no repo | Versão no `.venv` |
|---|---|---|
| `pytest` | `pytest>=7.4.0` | `9.2.0` |
| `pytest-cov` | `pytest-cov>=4.1.0` | `7.1.0` |
| `pytest-asyncio` | `pytest-asyncio>=0.21.0` | `1.5.0` |
| `flake8` | `flake8>=6.1.0` | `7.5.0` |
| `black` | `black>=23.11.0` | `26.12.0` |
| `mypy` | `mypy>=1.7.0` | `2.4.1` |
| `isort` | `isort>=5.12.0` | `9.0.2` |
| `ruff` | `ruff>=0.17.4` | `0.17.7` |
| `mkdocs` | `mkdocs>=1.5.0` | `1.6.1` |
| `mkdocs-material` | `mkdocs-material>=9.5.0` | `9.8.2` |
| `pre-commit` | `pre-commit>=3.5.0` | `4.7.0` |

## `requirements-iot.txt`

| Pacote | Constraint no repo | Versão no `.venv` |
|---|---|---|
| `paho-mqtt` | `paho-mqtt>=1.6,<3` | `2.2.0` |

## `requirements-mesh.txt`

| Pacote | Constraint no repo | Versão no `.venv` |
|---|---|---|
| `redis` | `redis>=5.0.0` | `(não instalado neste .venv)` |
| `psycopg` | `psycopg[binary]>=3.2.0` | `(não instalado neste .venv)` |
| `pgvector` | `pgvector>=0.3.0` | `(não instalado neste .venv)` |

## `requirements-rea.txt`

| Pacote | Constraint no repo | Versão no `.venv` |
|---|---|---|
| `bleak` | `bleak>=0.22.0` | `(não instalado neste .venv)` |
| `esptool` | `esptool>=4.7.0` | `(não instalado neste .venv)` |
| `pyserial` | `pyserial>=3.5` | `(não instalado neste .venv)` |
| `r2pipe` | `r2pipe>=1.9.0` | `(não instalado neste .venv)` |

## `requirements-vision.txt`

| Pacote | Constraint no repo | Versão no `.venv` |
|---|---|---|
| `transformers` | `transformers>=4.44.0` | `(não instalado neste .venv)` |
| `torch` | `torch>=2.1.0` | `(não instalado neste .venv)` |
| `pillow` | `pillow>=10.0.0` | `(não instalado neste .venv)` |
| `fastapi` | `fastapi>=0.135,<0.142` | `0.141.1` |
| `uvicorn` | `uvicorn>=0.24.0` | `0.57.0` |

## `requirements-voice.txt`

| Pacote | Constraint no repo | Versão no `.venv` |
|---|---|---|
| `faster-whisper` | `faster-whisper>=1.0.3` | `(não instalado neste .venv)` |
| `sounddevice` | `sounddevice>=0.4.6` | `(não instalado neste .venv)` |
| `numpy` | `numpy>=1.26.0` | `(não instalado neste .venv)` |

## `requirements-wasm.txt`

| Pacote | Constraint no repo | Versão no `.venv` |
|---|---|---|
| `extism` | `extism>=1.0.0,<2` | `1.1.1` |

## `requirements.txt`

| Pacote | Constraint no repo | Versão no `.venv` |
|---|---|---|
| `litellm` | `litellm>=1.83.10,!=1.107.0,<1.116` | `1.113.5` |
| `pydantic` | `pydantic>=2.5.0` | `2.14.4` |
| `python-dotenv` | `python-dotenv>=1.0.0` | `1.2.4` |
| `click` | `click>=8.1.0` | `8.5.1` |
| `loguru` | `loguru>=0.7.0` | `0.8.0` |
| `rich` | `rich>=13.7.0` | `15.0.0` |
| `textual` | `textual>=0.40.0` | `8.2.8` |
| `fastapi` | `fastapi>=0.135,<0.142` | `0.141.1` |
| `uvicorn` | `uvicorn>=0.24.0` | `0.57.0` |
| `paho-mqtt` | `paho-mqtt>=1.6.1` | `2.2.0` |
| `requests` | `requests>=2.31.0` | `2.34.2` |
| `httpx` | `httpx>=0.27.0` | `0.29.0` |
| `pyyaml` | `pyyaml>=6.0` | `6.0.5` |

## `tests/requirements.txt`

Redireciona para outro manifesto (`-r`). Sem pacotes próprios.

## Cruzamento rápido do núcleo (`requirements.txt`)

Todos os pacotes de `requirements.txt` têm versão instalada neste `.venv`.

Este arquivo **não** substitui um SBOM CycloneDX assinado nem um scan de CVE.
