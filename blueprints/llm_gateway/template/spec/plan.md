# plan.md — Gateway de LLMs

1. **Modelos** (Engenheiro de LLM): declarar provedores em `APP_MODELS_FILE` (openai_compatible + `api_key_env`); chaves de provedor só via variável de ambiente/segredo.
2. **Política** (QA e segurança): chaves virtuais com hash, orçamento antes da chamada, limite de taxa, auditoria sem conteúdo.
3. **Provas**: testes unitários, evals de roteamento, contabilidade, segurança e overhead.
4. **No ar** (MLOps): canário com saúde e rejeição sem autenticação; segredos via Flux secrets.
