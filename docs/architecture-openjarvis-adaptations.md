# Adaptações OpenJarvis / OpenUltron no yby-seed

Camadas local-first no PC Hub. Sem HUD, WebGL ou VLM. Mobile/ESP32 ficam fora desta fatia.

## Fluxo

```text
Input
  -> Fast Path (0 tokens, meta <100 ms)
  -> Scrubber (antes de LLM externo)
  -> LLM Router (nuvem explícita / Ollama 4 GB, ex. qwen2.5-coder:3b)
  -> Pilot Driver (AT-SPI2, JSON enxuto)
```

Comando reconhecido na Camada Zero responde na hora e **não** chama modelo.
Pergunta aberta devolve `pass_through=True` e segue o HybridEngine (D12: sem fallback automático para nuvem).

## Módulos

| Camada | Arquivo | Flag |
|---|---|---|
| Fast Path | `src/yby_seed/router/fast_path.py` | `YBY_FAST_PATH` (padrão ligado) |
| Scrubber | `src/yby_seed/security/scrubber.py` | `YBY_SCRUBBER` (padrão ligado) |
| Pilot + kill-switch | `src/yby_seed/pilot/` | `YBY_PILOT_ABORT_FILE` opcional |
| Entrada | `src/yby_seed/ingress.py` | usado por `yby ask` e `HybridEngine.reply` |

O sanitizer de nuvem já existente (`src/security/cloud_sanitizer.py`, `YBY_CLOUD_SANITIZE`) continua no egresso HTTP. O scrubber entra antes e cobre cartão (Luhn), OTP contextual, senha em texto e tokens de alta entropia.

## Ubuntu — ativar e testar

```bash
# flags (padrão já ligado)
export YBY_FAST_PATH=1
export YBY_SCRUBBER=1
# testes nunca devem executar pactl/playerctl/xdg-open:
export YBY_FAST_PATH_DRY_RUN=1

# Camada Zero
python yby.py ask "que horas são"
python yby.py ask "status"
python yby.py ask "explica uma lista"   # pass-through ao LLM

# desligar uma camada
YBY_FAST_PATH=0 python yby.py ask "que horas são"
YBY_SCRUBBER=0 python yby.py ask --heavy "texto com sk-..."

# testes
PYTHONPATH=. .venv/bin/python -m pytest tests/test_scrubber.py tests/test_fast_path.py tests/test_pilot_atspi.py -q
```

Pilot real no desktop (opcional, pacote de sistema, não entra no CI):

```bash
sudo apt install python3-pyatspi
# abortar o loop: criar o arquivo de emergência
touch "${YBY_PILOT_ABORT_FILE:-$HOME/.local/state/yby-seed/pilot.abort}"
```

Ações destrutivas (apagar, enviar, fechar) exigem `confirmed=True`. `abort()`, duplo Esc ou movimento brusco do mouse interrompem o loop — os dois últimos entram por `InputMonitor` injetável.

## O que esta fatia não faz

- Não captura tela nem chama VLM.
- Não adiciona `psutil` nem dependência de GPU: CPU/RAM vêm de `/proc` e `os.getloadavg`; GPU só se `nvidia-smi` existir.
- Não altera firmware, Watch ou apps mobile.
