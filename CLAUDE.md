# Binary AI OS

Antes de qualquer coisa, leia `docs/HANDOFF.md`: estado do projeto, como roda, deploy, onde ficam as
credenciais (nunca no git: o repositório é público), regras de trabalho, histórico e pendências.

Resumo das regras:
- Trabalhe no branch `claude/sleepy-hopper-31yodm`; publicar = push para `deploy` (o Orbit puxa a cada 5 min).
- Rode os testes antes de commitar.
- Nunca commite segredos nem coloque segredo em claro nas variáveis do Flux: só hash sha256.
- Gasto de dinheiro e aprovações humanas são decisão do dono.
- Telas e mensagens em português (PT-BR).
- Ao fechar uma etapa, atualize as seções 7 e 8 de `docs/HANDOFF.md`.
