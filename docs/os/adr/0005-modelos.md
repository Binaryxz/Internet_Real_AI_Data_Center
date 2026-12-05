# ADR 0005: modelos do cérebro (Kimi K3, Ergo, Hugging Face, Ollama, obliterados)

Status: proposto · 2026-12-05

## Contexto

O operador definiu as fontes de modelo:

- Kimi K3, incluindo o que roda na CPU (kimi-k3-in-c);
- Amazon Ergo;
- qualquer modelo do Hugging Face;
- qualquer modelo do Ollama;
- os melhores modelos obliterados.

A hospedagem própria é o Flux.

## Fatos levantados (2026-12-05)

| Modelo | Tamanho | Onde existe | Cabe no Flux? |
|---|---|---|---|
| Kimi K3 (`moonshotai/Kimi-K3`) | 2,78T de parâmetros, 1,56 TB | Bedrock: `us.moonshotai.kimi-k3` | Não |
| Amazon Ergo 1.0 (`Amazon-FMR/Ergo`) | 1,1T total / 55B ativos, ~626 GB | Bedrock: `us.amazon.ergo-1.0`. Sem GGUF oficial. | Não |
| kimi-k3-in-c (FareedKhan-dev, Apache-2.0) | Roda os pesos oficiais do K3 em C99 com 8 GB de RAM; precisa de ~1,7 TB de disco | Local | Não: disco máx. 820 GB por componente |
| Limite do Flux (schema v8) | 15 vCPU, 59 GB de RAM, 820 GB de disco por componente; sem GPU | | |

- **Bedrock:** os dois modelos falam Chat Completions em `https://bedrock-runtime.<região>.amazonaws.com/openai/v1`, com `AWS_BEARER_TOKEN_BEDROCK`.
- **Velocidade do kimi-k3-in-c:** 26,5 s/token com 8 GB de RAM; 5,6 s/token com 128 GB ou mais (medidas do autor).
- **Obliterados no Hugging Face:** a ordem por downloads é liderada pela família huihui-ai. Os pesos que cabem no Flux:
  - Qwen3.6-35B-A3B Q4_K: 21,7 GB, e só 3B ativos (bom para CPU);
  - Qwen3.8-27B IQ4_XS: 14,4 GB.
- **Obliterados que não cabem no Flux:** DeepSeek V4 Flash (99,7 GB) e GLM 5.3 Flash (108,7 GB).

## Decisão

1. **Um protocolo só, o Chat Completions.** Os provedores são:
   - Bedrock, para Kimi K3 e Ergo;
   - Hugging Face Inference Providers;
   - Ollama, que puxa qualquer GGUF via `hf.co/<repo>:<quant>`.

   O kimi-k3-in-c é a exceção: entra como provedor de linha de comando, para lote.
2. **Catálogo versionado em `models/catalog.yaml`:**
   - modelos obliterados têm revisão fixada e `base_model` declarado (a licença vem dele);
   - modelos fora do catálogo podem ser referenciados por `hf:`, `ollama:` e `hf-router:`, e entram como `unverified`.
3. **Rotas por papel com fallback.** A primeira opção é o melhor modelo via API, e a última é a opção de CPU. O kimi-k3-in-c fica fora das rotas padrão por ser lento.
4. **O papel `qa_safety` nunca usa modelo obliterado.** Quem julga segurança precisa manter a recusa.
5. **No Flux, só inferência de CPU (Ollama)**, sem porta pública: o Ollama não tem autenticação, e as variáveis de ambiente de uma spec Flux são públicas.

## Pendências

- Credenciais do Bedrock e do HF.
- Escolher onde hospedar DeepSeek/GLM obliterados (precisa de GPU).
- Confirmar que a "Kimi K3 License" e a licença do Ergo permitem o uso pretendido.
