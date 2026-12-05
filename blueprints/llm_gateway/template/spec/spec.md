# Gateway de LLMs — spec base

Um ponto único, OpenAI-compatível, para todos os apps e agentes falarem com modelos. Oferece chaves virtuais por time, orçamento em tokens, limite de taxa e auditoria sem conteúdo.

## Aceite
- Roteamento correto e contabilidade de uso igual ao audit.
- Sem autenticação = 401; orçamento estourado = 429 sem chamar o provedor; limite de taxa aplicado.
- Nenhuma chave em texto puro nem conteúdo de mensagem gravado em disco.
- Overhead p95 < 50 ms (provedor mock).

Decisão aberta (ADR 0002): colocar o Bifrost como motor de roteamento atrás desta camada de política.
