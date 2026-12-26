# MCP do Polímata + Forja (conector remoto para o Claude)

Um servidor MCP que **faz tudo** na fábrica do Binary AI OS de dentro do Claude: cria IA, põe o
Polímata para trabalhar, aprova/rejeita as etapas, conversa/ajusta, ensina na Forja e mostra o
status — reaproveitando a mesma orquestração, a mesma auditoria e o mesmo portão de aprovação humana
do console.

- **Endpoint:** `https://binaryplat.app.runonflux.io/os/mcp/rpc`
- **Protocolo:** JSON-RPC 2.0 sobre HTTP POST (MCP `2024-11-05`), igual ao MCP do Abliterated.
- **Autenticação:** chave de **operador** do OS no cabeçalho `Authorization: Bearer <chave>`
  (ou `x-api-key: <chave>`). Papel mínimo: `operator`. A chave real é entregue ao dono fora do git
  (o repositório é público); nos exemplos abaixo use `bxo_SUA_CHAVE`.

## Conectar no Claude (conector personalizado)

1. Claude → Configurações → Conectores → **Adicionar conector personalizado**.
2. URL: `https://binaryplat.app.runonflux.io/os/mcp/rpc`
3. Cabeçalho de autenticação: `Authorization: Bearer bxo_SUA_CHAVE`
4. Salvar. As 15 ferramentas abaixo aparecem para o Claude usar.

## Ferramentas

| Ferramenta | O que faz | Parâmetros |
|---|---|---|
| `status` | Visão geral: pipelines por estágio, aprovações pendentes, jobs da Forja, kill switch. | — |
| `listar_ias` | Lista as IAs/pipelines (id, título, estágio, se roda). | — |
| `ver_pipeline` | Detalhe de uma IA: estágio, aprovações, deploy e últimas mensagens ao vivo. | `pipeline_id` |
| `criar_ia` | Cria uma IA a partir de uma ideia em texto; devolve o id. | `ideia`, `nome?` |
| `rodar` | Põe o Polímata a trabalhar no pipeline (segundo plano). | `pipeline_id` |
| `aprovar` | Aprova a etapa pendente (libera ação que pede aprovação humana). | `pipeline_id`, `approval_id?`, `motivo?` |
| `rejeitar` | Rejeita a etapa pendente. | `pipeline_id`, `approval_id?`, `motivo?` |
| `matar` | Interrompe um pipeline (kill switch do pipeline). | `pipeline_id`, `motivo?` |
| `heartbeat` | Vê/configura a autonomia do agente. Sem `ligar`/`max_replicas` só mostra; com eles liga/desliga a auto-replicação e ajusta o teto. | `pipeline_id`, `ligar?`, `max_replicas?` |
| `replicar` | O agente cria uma cópia de si mesmo (nova IA da mesma ideia). Exige `heartbeat` com replicação **ligada**; respeita o teto por pipeline e o global. | `pipeline_id`, `rodar?` |
| `encerrar_se` | O agente encerra a própria execução (auto-terminar). | `pipeline_id`, `motivo?` |
| `conversar` | Fala com o time: pergunta responde sem parar o trabalho; ajuste vira a próxima iteração. | `pipeline_id`, `texto`, `intencao?` (`auto`\|`question`\|`change`) |
| `treinar_na_forja` | Submete treino/destilação na Forja (CPU). Com `pipeline_id`, usa os dados dele. | `pipeline_id?`, `tema?`, `nome?`, `sistema?`, `n?` |
| `forja_status` | Status dos jobs da Forja. Sem `job_id` lista todos; com `job_id` traz detalhe + fim do log. | `job_id?` |
| `listar_modelos` | Catálogo de modelos do OS (base da Forja e roteador). | — |

Aprovações e gastos continuam sendo **decisão humana**: o Claude só propõe; aprovar/rejeitar é um
passo seu (via `aprovar`/`rejeitar`), com tudo registrado no audit log.

### Heartbeat (autonomia do agente)

O agente pode **encerrar a si mesmo** (`encerrar_se`) e **replicar-se** (`replicar`). A replicação
nasce **desligada** por pipeline (ligue com `heartbeat`), tem **teto por pipeline** (`max_replicas`,
padrão 2, máx. 10) e **teto global** (20 réplicas vivas no nó). O kill switch global continua parando
tudo, e cada batimento, réplica e encerramento vai para o audit log. Nada aqui gasta dinheiro sozinho.

Pela REST: `GET/PUT /os/pipelines/{id}/heartbeat`, `POST /os/pipelines/{id}/heartbeat/replicate`
(`{"rodar": true}` opcional), `POST /os/pipelines/{id}/heartbeat/terminate`.

## Exemplos (curl)

```bash
BASE=https://binaryplat.app.runonflux.io/os/mcp/rpc
AUTH="Authorization: Bearer bxo_SUA_CHAVE"

# listar ferramentas
curl -s "$BASE" -H "$AUTH" -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'

# criar uma IA
curl -s "$BASE" -H "$AUTH" -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"criar_ia","arguments":{"ideia":"uma IA que resume vendas por conversa","nome":"Vendas"}}}'

# rodar (use o pl_... devolvido acima)
curl -s "$BASE" -H "$AUTH" -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"rodar","arguments":{"pipeline_id":"pl_xxxxxxxxxxxx"}}}'
```

## Conectar o Kaggle e as bases que exigem autenticação

As bases de dados ficam no **catálogo de dados** do OS, não no MCP. O MCP treina a IA com os dados
já cadastrados (via `treinar_na_forja`); quem conecta as fontes é o **admin**, no console, em
**IA → Conexões (admin)**. As credenciais ficam só no volume do servidor em `market_secrets.json`
(permissão 0600) e **a API nunca as devolve**.

Fontes suportadas hoje (`GET /os/market/sources` mostra o que está conectado):

- **Kaggle** — a API exige a sua conta. Pegue em kaggle.com → Settings → **Create New API Token**
  (baixa um `kaggle.json` com `username` e `key`). Conecte:
  ```bash
  curl -s -X PUT https://binaryplat.app.runonflux.io/os/market/connections/kaggle \
    -H "x-api-key: bxos_SUA_CHAVE_ADMIN" -H 'content-type: application/json' \
    -d '{"config":{"username":"SEU_USUARIO","key":"SUA_KAGGLE_KEY"}}'
  ```
- **Hugging Face** — token que começa com `hf_` (huggingface.co → Settings → Access Tokens):
  ```bash
  curl -s -X PUT https://binaryplat.app.runonflux.io/os/market/connections/huggingface \
    -H "x-api-key: bxos_SUA_CHAVE_ADMIN" -H 'content-type: application/json' \
    -d '{"config":{"token":"hf_xxx"}}'
  ```
- **Google Cloud Storage** — JSON da **conta de serviço** (`type: service_account`, com
  `private_key`). O token OAuth é sempre trocado em `oauth2.googleapis.com`:
  ```bash
  curl -s -X PUT https://binaryplat.app.runonflux.io/os/market/connections/gcs \
    -H "x-api-key: bxos_SUA_CHAVE_ADMIN" -H 'content-type: application/json' \
    -d '{"config":{"service_account": { ... cole o JSON aqui ... }}}'
  ```

Conectar/desconectar fonte pede papel **admin do OS** (`bxos_...`, no cabeçalho `x-api-key`),
não a chave de operador do MCP. As conexões são **globais**: conecta uma vez e valem para todas as IAs.
Para desconectar: `DELETE /os/market/connections/{source}`.

> **Segurança:** nenhuma chave privada vai para o git (o repositório é público). Credenciais de
> fontes ficam só em `market_secrets.json` no volume; as chaves de API do OS entram só como hash
> sha256 em `BAIOS_API_KEYS`. A chave real do seu MCP é entregue fora do repositório.
