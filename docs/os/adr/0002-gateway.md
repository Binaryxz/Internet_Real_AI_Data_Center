# ADR 0002 — Gateway de LLMs: Bifrost vs. LiteLLM

**Status:** proposto (decidir no início da Fase 2)

| Critério | Bifrost | LiteLLM |
|---|---|---|
| Licença | Apache-2.0 | MIT (audit/RBAC completos são enterprise) |
| Virtual keys / budgets | sim | sim |
| Cache semântico | sim | sim |
| MCP | sim | parcial |

**Proposta:** Bifrost como padrão, porque traz RBAC/budgets sem a camada enterprise. O audit fica sempre no audit log do OS, independente do gateway. Antes de aceitar, verificar licença e versão na fonte e registrar em `licenses.md`.
