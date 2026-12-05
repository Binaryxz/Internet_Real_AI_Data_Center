# ADR 0004 — Observabilidade

**Status:** proposto (Fase 2)

**Proposta:**
- Convenções OpenTelemetry GenAI com **commit fixado** do repositório `semantic-conventions-genai` (status Development), mais uma camada de mapeamento para absorver renomeações.
- Exportar para Langfuse self-hosted.
- Telemetria de terceiros desligada.

O audit log do OS (hash encadeado) continua sendo a fonte de verdade de ações; traces servem para depuração e custo.
