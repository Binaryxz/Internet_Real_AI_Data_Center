# ADR 0006: Binary AI OS · Abliterated

Status: proposto · 2026-12-05

## Contexto

O operador quer um serviço de API de modelos obliterados no estilo do abliteration.ai, usando os modelos que vamos hospedar.

O abliteration.ai, lido em 2026-12-05, tem:

- API compatível com OpenAI e Anthropic;
- chaves `ak_`;
- créditos pré-pagos e preço por 1M de tokens;
- zero retenção de conteúdo por padrão;
- um Policy Gateway, em que cada regra é uma pergunta sim/não com modo Monitorar ou Bloquear, estados Rascunho/Monitorando/Aplicando/Pausado, aplicada a projetos selecionados ou só quando pedida.

## Decisão

Serviço próprio em `services/abliterated_api/`, separado do OS. Ele roda no mesmo app Flux que o Ollama: só o gateway tem porta pública, e o Ollama não tem nenhuma.

| Item | O que fizemos |
|---|---|
| Compatibilidade | `/v1/chat/completions`, `/v1/models` e `/v1/messages` (Anthropic). Sem streaming na v0.1. |
| Chaves | `bx_…`. Só o sha256 é guardado. Escopo por modelo e projeto; limite de RPM. |
| Créditos | Micro-USD inteiros. O pior caso (entrada estimada + `max_tokens`) é checado antes da inferência; débito pelo uso real; extrato em `ledger`. |
| Zero retenção | O banco guarda só metadados: nem texto nem hash do texto (há teste para isso). O uvicorn roda sem access log. |
| Policy gateway | Regras por regex ou por pergunta a um modelo juiz (não obliterado), sobre requisição, resposta ou ambos. Os estados e o escopo são os mesmos do abliteration.ai. |
| Piso fixo | Conteúdo sexual com menores é sempre bloqueado, na entrada e na saída. Não pode ser pausado, editado nem apagado. Com juiz configurado, o juiz decide, porque o regex sozinho bloqueia, por exemplo, educação sexual infantil. Sem juiz, ou com ele fora do ar, vale o regex. |
| Admin | Só o sha256 da chave admin vai na spec (as variáveis de ambiente do Flux são públicas). |

| Contas e telas | Site público, console do cliente e painel do operador servidos pelo próprio gateway (`web/`, CSP restrita, sem HTML vindo da API). Contas com scrypt, cookie httpOnly com SameSite=Strict e header CSRF. Carteira por conta, compartilhada pelas chaves do cliente. Políticas por conta somadas às globais. Cadastro fechado por padrão. |
| Recarga | Por pedido manual, confirmado pelo operador, enquanto não há provedor de pagamento. |

Os preços em `models.yaml` são **provisórios**: o operador define antes de abrir ao público.

## Pendências

- **Termos de uso:** rascunho em `/legal/terms`. Revisar com jurídico antes de abrir ao público.
- **Base legal e operação:** cobrança real (gateway de pagamento), KYC/idade e canal de denúncia.
- **Streaming (SSE)** com cobrança pelo `usage` final.
- **Nome DNS entre componentes no Flux:** `fluxollama_baiosablit` está a confirmar na documentação do Flux.
- **Imagem do gateway:** publicar a imagem assinada e trocar `REPLACE_WITH_SIGNED_DIGEST`.
