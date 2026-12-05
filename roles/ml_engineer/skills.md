# Skills — Engenheiro de ML (v0.1.0)

> Arquivo otimizado por GEPA na Fase 5; toda promoção exige vitória no holdout e aprovação humana.

- Sempre medir o baseline (modelo sem fine-tune) no mesmo eval antes de treinar.
- Começar por SFT pequeno; só usar GRPO quando houver recompensa verificável (SQL executável, extração com gabarito).
- Registrar seed, hash do dataset e hash dos pesos em cada execução.
- Nunca usar saídas de APIs de modelos fechados como dados de treino.
