# Binary Abliterated API

Modelos obliterados (sem recusa) atrás de uma API compatível com OpenAI e Anthropic. Inclui:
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

Todas as rotas `/admin` usam o header `x-admin-key`.

## Variáveis

| Variável | Para quê |
|---|---|
| `ABLIT_UPSTREAM_URL` | Servidor de inferência (`/v1`). |
| `ABLIT_UPSTREAM_KEY` | Opcional. |
| `ABLIT_ADMIN_KEY_SHA256` | Hash da chave admin; nunca a chave em si. |
| `ABLIT_JUDGE_URL`, `ABLIT_JUDGE_MODEL`, `ABLIT_JUDGE_KEY` | Juiz das políticas (modelo com recusa). |
| `ABLIT_DATA_DIR`, `ABLIT_MODELS_FILE` | Onde ficam os dados e a lista de modelos. |

## Flux

`deploy/flux.json` sobe dois componentes no mesmo app: o gateway (porta 38080) e o Ollama (sem porta). A estimativa pela fórmula pública do Flux é de **US$ 9,69/mês** com 1 instância. A cotação oficial exige um Flux ID, e nada foi enviado.

Depois de subir, os modelos precisam ser baixados no Ollama: `POST /admin/models/pull` no próprio gateway, um modelo por vez.

O gateway encontra o Ollama pelo nome interno `fluxollama_baiosablit`. Esse é o padrão `flux{componente}_{app}` da documentação do Flux.

A imagem do gateway é publicada pelo workflow `abliterated-image`, que imprime o digest. O pacote no ghcr.io precisa estar **público**, porque o Flux não consegue puxar imagem privada sem expor a credencial na spec.
