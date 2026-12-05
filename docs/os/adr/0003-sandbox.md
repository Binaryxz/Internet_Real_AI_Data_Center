# ADR 0003 — Sandbox dos executores de papel

**Status:** proposto (Fase 2)

**Proposta:** executores sobre o OpenHands Software Agent SDK (MIT, versão a verificar), um container rootless por tarefa:
- sem rede por padrão, com allowlist de egress por papel;
- limites de CPU, memória e tempo;
- segredos via registry, nunca no contexto do LLM.

Política já aplicada no registro: um papel com `reads_untrusted_web: true` não pode ter ferramentas de escrita/deploy (`registry.role_problems`).
O trabalho do agente roda como tarefa vinculada ao pipeline (`Orchestrator.spawn`), e o kill cancela em menos de 5 s (testado).
