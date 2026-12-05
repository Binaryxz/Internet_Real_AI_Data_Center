# Observabilidade de IA — spec base

Ingestão de spans OpenTelemetry GenAI e visão de custo, tokens, erros e latência por modelo, sem guardar conteúdo por padrão.

## Aceite
- Agregação igual a um cálculo independente (600 spans, metade com nomes antigos de atributo).
- Conteúdo descartado por padrão; com captura ligada, PII redigida antes de gravar.
- Autenticação obrigatória.
- 1000 spans ingeridos em ≤ 3 s.

Commit das convenções GenAI: fixar em `ATTR_ALIASES` quando o ADR 0004 for aceito.
