# plan.md — Analytics por conversa

1. **Dados** (Engenheiro de dados): carregar a base do cliente no DuckDB com o schema documentado; registrar base legal e PII.
2. **Tradução** (Engenheiro de LLM): motor de regras para as intenções frequentes; especialista text-to-SQL da Forja (SFT+GRPO com recompensa por execução) para o resto.
3. **Guarda** (QA e segurança): apenas um SELECT, tabelas permitidas, sem funções de arquivo/sistema, LIMIT obrigatório, configuração travada.
4. **Provas**: testes unitários, gabarito próprio, pedidos adversariais, ataques à guarda, latência.
5. **No ar** (MLOps): canário com sondas de saúde, pergunta conhecida e pedido destrutivo recusado.
