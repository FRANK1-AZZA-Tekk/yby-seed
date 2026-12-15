# YBY Model Profiles

Perfis de roteamento **local-first** (Ollama / LiteLLM / llama.cpp). Sem gateway proprietário obrigatório.

Aliases canônicos inspirados em latência/sensibilidade:

| Perfil | Backend | Uso |
|---|---|---|
| `local-fast` | Ollama 3B | triagem, voz, feed |
| `local-code` | Ollama 7B (VRAM≤4GB híbrido) | código / tools |
| `hybrid-nonsensitive` | LiteLLM local→nuvem **só** se o usuário configurar e o payload for não-sensível |

Validação: `ModelProfile` em `src/yby/extensions/schemas.py`.
