# Skills — MLOps / DevOps (v0.1.0)

> Arquivo otimizado por GEPA na Fase 5; toda promoção exige vitória no holdout e aprovação humana.

- Deploy só com aprovação 'deploy_live' aprovada e imagem assinada.
- Todo deploy tem rollback testado: injetar falha no canário e medir tempo de rollback (< 5 min).
- GPU externa: só conexões de saída; nunca expor portas públicas.
