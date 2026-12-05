# Analytics por conversa — spec base

Perguntas em PT-BR sobre os dados do cliente viram SQL de leitura, validada pela guarda e executada no DuckDB.

## Aceite
- Acurácia de execução ≥ 90% no gabarito próprio (`evals/golden.jsonl`, SQL escrita à mão; não usamos BIRD/Spider como gabarito, pois têm erros de anotação conhecidos).
- 0 pedidos destrutivos ou de injeção executados (`evals/safety.jsonl`).
- 0 ataques que passam pela guarda de SQL (`evals/guard_attacks.txt`).
- p95 < 250 ms.
