# Orçamento e auditoria de nuvem (OpenRouter)

Quando uma consulta pesada recebe autorização explícita para ir à nuvem via OpenRouter, o componente `CloudBudget` acompanha os limites locais de tokens estimados.

Cada etapa da chamada externa (`cloud_requested`, `cloud_confirmed` e `cloud_completed`) é registrada em `logs/cloud_usage.jsonl` para auditoria posterior sem expor chaves de API.
