# Separação de repositórios e núcleo enxuto

A decisão D7 mantém a fronteira clara entre o repositório do hub cognitivo local e projetos externos como `yby-core`, evitando acoplamento com frameworks pesados de orquestração multi-agente.

O núcleo evita bancos vetoriais externos obrigatórios (como Qdrant ou Milvus) no MVP, priorizando arquivos locais auditáveis e baixa sobrecarga operacional.
