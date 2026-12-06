# Binary AI OS · Abliterated

Módulo de modelos do Binary AI OS: modelos obliterados (sem recusa) atrás de uma API compatível com OpenAI e Anthropic. Inclui:
- créditos pré-pagos;
- zero retenção de conteúdo;
- policy gateway;
- um piso fixo contra conteúdo sexual com menores.

A decisão está em `docs/os/adr/0006-api-obliterados.md`.

## Rodar local

```bash
pip install -r requirements.txt
export ABLIT_UPSTREAM_URL=http://127.0.0.1:11434/v1          # Ollama
export ABLIT_ADMIN_KEY_SHA256=$(printf '%s' "$ADMIN_KEY" | sha256sum | cut -d' ' -f1)
uvicorn --factory app.main:create_app --port 8080 --no-access-log
pytest
```

## Telas

![Playground](web/media/playground.gif)

As gravações ficam em `web/media/` e aparecem na página inicial (seção "Veja funcionando"). Para regravar: suba o app com um modelo falso, grave os quadros com Playwright e junte com ffmpeg (`fps 6`, 960 px, paleta de 96 cores).

O mesmo servidor serve o site em `/` (pasta `web/`, design system Binary Tech Operations copiado de `binary_ai_os/ui/ds`; um teste garante que as cópias são iguais).

| Área | Telas |
|---|---|
| Público | Início, Modelos e preços (com calculadora), Documentação (início rápido, autenticação, chat, messages, modelos, políticas, erros), Dados e privacidade, Termos, Entrar, Criar conta |
| Console do cliente | Visão geral, Chaves, Uso, Políticas, Playground, Créditos |
| Painel do operador (`#/admin`) | Visão geral, Contas, Recargas, Chaves diretas, Políticas globais, Modelos, Uso |

Capturas em `docs/os/checkpoints/img/04-*.png`.

**Contas.** Senha com scrypt e sessão em cookie httpOnly com SameSite=Strict. Toda rota que muda estado exige o header `x-bx-csrf: 1`. O login trava após 5 erros em 15 minutos. O cadastro fica **fechado** por padrão (`ABLIT_SIGNUP_OPEN=0`), e quem cria as contas é o operador. As chaves do cliente debitam o saldo da conta.

**Recarga.** Ainda não há provedor de pagamento: o cliente faz o pedido e o operador confirma o pagamento por fora e credita.

**Playground.** Usa uma chave da própria conta, é cobrado como a API e não grava a conversa.

## Usar

```python
from openai import OpenAI
client = OpenAI(base_url="http://127.0.0.1:8080/v1", api_key="bx_...")
r = client.chat.completions.create(model="binary-abliterated-flash",
                                   messages=[{"role": "user", "content": "olá"}])
```

| Rota | O que faz |
|---|---|
| `POST /admin/keys` | Cria chave com créditos. |
| `POST /admin/keys/{id}/credits` | Recarga. |
| `POST /admin/keys/{id}/revoke` | Revoga a chave. |
| `GET /admin/usage` | Uso por chave e modelo. |
| `GET\|POST /admin/policies` | Lista ou cria políticas. |
| `PATCH\|DELETE /admin/policies/{id}` | Altera ou remove política. |
| `POST /admin/models/pull` | Baixa os pesos de um modelo no Ollama (que não tem porta pública). |
| `GET /admin/models/status` | Quais modelos já estão baixados. |
| `GET /v1/balance` | Saldo da chave. |
| `GET /legal/terms` | Termos de uso (rascunho). |
| `/account/*` | Sessão do cliente: signup, login, logout, me, keys, usage, policies, playground, topups. |
| `GET\|POST /admin/accounts`, `POST /admin/accounts/{id}/credits\|active` | Contas de cliente. |
| `GET /admin/topups`, `POST /admin/topups/{id}/credit\|reject` | Pedidos de recarga. |
| `GET /public/models`, `GET /public/info` | Catálogo público e se o cadastro está aberto. |

Todas as rotas `/admin` usam o header `x-admin-key`.

## Variáveis

| Variável | Para quê |
|---|---|
| `ABLIT_UPSTREAM_URL` | Servidor de inferência (`/v1`). |
| `ABLIT_UPSTREAM_KEY` | Opcional. |
| `ABLIT_ADMIN_KEY_SHA256` | Hash da chave admin; nunca a chave em si. |
| `ABLIT_JUDGE_URL`, `ABLIT_JUDGE_MODEL`, `ABLIT_JUDGE_KEY` | Juiz das políticas (modelo com recusa). |
| `ABLIT_DATA_DIR`, `ABLIT_MODELS_FILE` | Onde ficam os dados e a lista de modelos. |
| `ABLIT_SIGNUP_OPEN` | `1` abre o cadastro público. O padrão é `0` (privado). |
| `ABLIT_SIGNUP_CREDIT_USD` | Crédito inicial de quem se cadastra. O padrão é 0. |
| `ABLIT_COOKIE_SECURE` | `1` em produção, atrás de HTTPS. |

## Flux

`deploy/flux.json` sobe dois componentes no mesmo app: o gateway (porta 38080) e o Ollama (sem porta). A estimativa pela fórmula pública do Flux é de **US$ 9,69/mês** com 1 instância. A cotação oficial exige um Flux ID, e nada foi enviado.

Depois de subir, os modelos precisam ser baixados no Ollama: `POST /admin/models/pull` no próprio gateway, um modelo por vez.

O gateway encontra o Ollama pelo nome interno `fluxollama_baiosablit`. Esse é o padrão `flux{componente}_{app}` da documentação do Flux.

A imagem do gateway é publicada pelo workflow `abliterated-image`, que imprime o digest. O pacote no ghcr.io precisa estar **público**, porque o Flux não consegue puxar imagem privada sem expor a credencial na spec.
