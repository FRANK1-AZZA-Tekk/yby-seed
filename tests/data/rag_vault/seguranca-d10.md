# Política de segurança D10

A decisão D10 estabelece que nenhuma ação com efeito colateral roda sem passar por uma allowlist versionada em `config/agent-policy.yaml` e confirmação humana explícita `[s/n]`.

Ações críticas classificadas como `human_only` (`shell.exec`, `secrets.read`, `deploy` e `data.delete`) são recusadas automaticamente pelo motor de política. Conteúdo classificado como sensível não deve ser gravado silenciosamente em notas automáticas.
