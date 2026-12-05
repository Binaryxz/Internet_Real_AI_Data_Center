# ADR 0001 — Orquestração: Polimata como máquina de estados determinística

**Status:** aceito (05/12/2026)

## Contexto
Sistemas multiagente falham mais por coordenação e verificação do que por "inteligência" (MAST, NeurIPS 2025; MAS-FIRE, 2026). Pipelines lineares sem checagem propagam erros.

## Decisão
O Polimata é **código**, não um LLM. Estados: `IDEA→SPEC→BLUEPRINT→PLAN→BUILD→EVALS→APPROVAL→LIVE→MONITOR`, mais os terminais `FAILED`, `ROLLED_BACK` e `KILLED`.
- Toda transição adiante exige um `EvidenceBundle` **assinado (Ed25519) por um assinante confiável**, com artefatos cujo sha256 é recalculado no artifact store.
- Portões por estágio (`REQUIRED_ARTIFACTS`, testes verdes em BUILD, evals `task`+`safety` verdes em EVALS, aprovação humana `deploy_live` em APPROVAL).
- Quem pede uma aprovação não pode aprová-la.
- Estouro de orçamento → pausa + pedido `budget_override`. Rejeição → `FAILED`.
- Rollback e kill não exigem aprovação, porque são ações de segurança.
- Invariantes verificados por teste de propriedade (Hypothesis).

## Consequências
LLMs ficam restritos a produzir artefatos. A confiabilidade vem de etapas curtas e verificadas. O custo é mais cerimônia por transição.
