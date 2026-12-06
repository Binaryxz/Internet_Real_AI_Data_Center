# Binary AI OS

**MULTIMODAL** · Binary Tech Operations

Um time de IA de elite em um só sistema → aplicações prontas, testadas e no ar.

O **Binary AI OS** é a plataforma principal. O **Abliterated** (`services/abliterated_api`) é um módulo debaixo dele: a API de modelos obliterados, com site, console do cliente e painel do operador. No ar, tudo roda numa porta só: o AI OS em `/` e o Abliterated em `/abliterated` (a API dele continua em `/v1`).

### Polímata: construir conversando

![Polímata construindo ao vivo](docs/os/img/gifs/polimata.gif)

No console (`#/polimata` ou o botão **Nova ideia**), você escreve o pedido e acompanha o time trabalhando, como no Lovable:
- o **Arquiteto** planeja;
- o **Designer** e o **Dev** escrevem os arquivos na sua frente (o código aparece sendo digitado);
- o **QA** roda as provas (HTML válido, arquivos referenciados, nada de rede externa, sem segredos, tamanho);
- a **prévia** atualiza a cada versão.

Depois é só seguir conversando ("muda para roxo", "adiciona depoimentos"). Cada pedido vira uma versão; dá para voltar a qualquer uma e publicar quando o QA aprova.

Detalhes:
- **Modelo.** Com modelo-cérebro configurado (`BAIOS_BRAIN_URL` + `BAIOS_BRAIN_MODEL`, ou a cadeia do catálogo), o Dev pede os arquivos ao modelo. Sem modelo, o time trabalha no **modo demonstração**: entende tipo de app (tarefas, agendamento, loja/cardápio, página), nome entre aspas, cores, tema e seções, e avisa quando não entendeu.
- **Isolamento.** A prévia roda em sandbox de origem opaca (CSP `sandbox allow-scripts`, sem `allow-same-origin`, `connect-src 'none'`): o app gerado não lê a chave do console nem chama a rede.
- **Kill switch.** O kill switch global também para o Polímata.
- **API.** `POST /os/studio`, `POST /os/studio/{id}/messages`, `GET /os/studio/{id}`, `POST .../revert`, `POST|DELETE .../publish`; eventos ao vivo em `ws /os/studio/{id}/stream`.

| Console do Binary AI OS | Playground do Abliterated |
|---|---|
| ![Console do OS](docs/os/img/gifs/os-console.gif) | ![Playground](docs/os/img/gifs/playground.gif) |
| **Chaves e consumo** | **Políticas** |
| ![Chaves e consumo](docs/os/img/gifs/chaves.gif) | ![Políticas](docs/os/img/gifs/politicas.gif) |

## O que existe hoje (Fases 1, 2 e 3)

- **Polimata** (`binary_ai_os/polimata.py`): orquestrador determinístico em máquina de estados.
  - Estados: `IDEA → SPEC → BLUEPRINT → PLAN → BUILD → EVALS → APPROVAL → LIVE → MONITOR`, mais os terminais `FAILED`, `ROLLED_BACK` e `KILLED`.
  - Cada transição exige um **EvidenceBundle** assinado (Ed25519), com artefatos verificados por sha256.
  - Inclui orçamento com pausa automática, fila de aprovação humana e kill switch global e por pipeline.
- **Audit log** com hash encadeado (`store.py`) e verificação de integridade.
- **8 papéis** (`roles/`) e **12 apps de referência** (`blueprints/`), com política de licenças aplicada no carregamento.
- **API** FastAPI com RBAC (admin/operator/viewer) e stream WebSocket (`api.py`).
- **Design system Binary Tech Operations** (`binary_ai_os/ui/ds/`): tokens, componentes `bx-*` e guia vivo em `/ui/ds.html`. Ver `docs/design-system.md`.
- **Console de operação** (`/`): visão geral, pipelines, aprovações, time, apps, motor e auditoria, com uma gaveta "Nova ideia".
- **Fábrica** (`factory.py`): executores por papel (`polimata`, `llm_engineer`, `mlops`, `qa_safety`), cada um com sua chave.
  - Executa pytest e evals num sandbox sem rede (`unshare -rn`). Se o isolamento não estiver disponível, a execução é recusada.
  - Para em APPROVAL até um humano aprovar.
  - Depois faz deploy local com canário e rollback automático.
- **3 apps MVP com template executável:** `conversational_analytics`, `llm_gateway` e `ai_observability`.
- **Spec Flux:** gerada a partir de `deploy/flux.json` e apenas mostrada; nada é enviado.
- **Modelos** (`models/catalog.yaml`, tela "Modelos"):
  - Kimi K3 e Amazon Ergo via Bedrock;
  - Kimi K3 na CPU via kimi-k3-in-c;
  - qualquer modelo do Hugging Face (`hf:`, `hf-router:`) e do Ollama (`ollama:`);
  - obliterados da huihui-ai com revisão fixada.

  Cada papel tem uma cadeia de fallback. Para os modelos que cabem, há spec e estimativa de custo no Flux.
- **Binary AI OS · Abliterated** (`services/abliterated_api/`): API de modelos obliterados no estilo do abliteration.ai. Tem compatibilidade OpenAI e Anthropic, créditos, zero retenção, policy gateway e um piso fixo de segurança.
- **MCP por agente** (`mcp/servers.yaml` + `mcp:` em cada `role.yaml`):
  - um portão de política com auditoria;
  - config de cliente por papel;
  - 3 servidores MCP próprios: `python -m binary_ai_os.mcp_servers baios-os|baios-models|baios-abliterated`.
- **Forja (motor):** só a interface `ForjaClient`, com um stub declarado. Ver `docs/os/00-forja-audit.md`.

## Rodar

```bash
python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
export BAIOS_API_KEYS="ana:admin:<chave-longa>,bia:operator:<outra-chave-longa>"
python -m binary_ai_os          # http://127.0.0.1:8800
pytest --cov                    # cobertura mínima 85%
```

O cérebro dos agentes liga sozinho quando há credencial no ambiente:

| Variável | Liga |
|---|---|
| `AWS_BEARER_TOKEN_BEDROCK` (+ `AWS_REGION`) | Kimi K3 e Ergo |
| `HF_TOKEN` | Hugging Face |
| `BAIOS_OLLAMA_URL` | Ollama local ou no Flux |
| `BAIOS_K3C_BIN`, `BAIOS_K3C_MODEL`, `BAIOS_K3C_TRUNK` | kimi-k3-in-c |
| `BAIOS_BRAIN_URL` | Gateway fixo; tem prioridade sobre os outros |

Sem nenhuma delas, os passos usam templates determinísticos.

Dados de demonstração, com evidências sintéticas rotuladas DEMO:

```bash
python scripts/demo_pipeline.py data-demo && BAIOS_DATA_DIR=data-demo python -m binary_ai_os
```

## API

`POST /os/ideas` · `POST /os/pipelines/{id}/run` (fábrica) · `GET /os/approvals` · `GET /os/factory` · `GET /os/audit` · `GET /os/models` · `POST /os/models/resolve|flux-spec|pull` · `GET /os/mcp` · `GET /os/roles/{id}/mcp-config` · `POST /os/mcp/check` · `GET /os/pipelines[/{id}]` · `POST /os/pipelines/{id}/advance|approve|reject|rollback|kill|usage` ·
`POST|DELETE /os/kill` · `GET /os/blueprints` · `POST /os/blueprints/{name}/fork` · `GET /os/roles` ·
`GET /os/evidence/{id}` · `GET /os/audit/verify` · `POST /os/artifacts` · `GET /os/engine` · `WS /os/stream/{id|*}`

## Documentos

`docs/os/00-forja-audit.md` · `docs/os/licenses.md` · `docs/os/adr/` · `docs/os/checkpoints/`
