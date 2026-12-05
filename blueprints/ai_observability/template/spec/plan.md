# plan.md — Observabilidade de IA

1. **Ingestão** (Engenheiro de dados): endpoint /v1/traces com mapeamento de nomes; lote máximo de 1000 spans.
2. **Privacidade** (QA e segurança): conteúdo fora por padrão, redação de PII, autenticação.
3. **Custo** (Cientista de dados): tabela de preços por modelo (`APP_PRICES_FILE`), p50/p95.
4. **No ar** (MLOps): canário com saúde e rejeição sem chave.
