# Binary AI OS

**MULTIMODAL** · Binary Tech Operations

A IA que cria IAs: um time de IA de elite em um só sistema → novas IAs 100% proprietárias (pesos, dados e infra da Binary), prontas, testadas e no ar.

O **Binary AI OS** é a plataforma principal. O **Abliterated** (`services/abliterated_api`) é um módulo debaixo dele: a API de modelos obliterados, com site, console do cliente e painel do operador. No ar, tudo roda numa porta só: o AI OS em `/` e o Abliterated em `/abliterated` (a API dele continua em `/v1`).

### Polímata ao vivo

![Polímata ao vivo](docs/os/img/gifs/polimata.gif)

O Polímata continua sendo o orquestrador do pipeline: ideia → spec → app base → plano → montagem → provas → aprovação → no ar, com portões de evidência assinada, aprovação humana e kill switch. Em cima dele, o console ganhou a experiência de construir conversando (`#/polimata` ou o botão **Nova ideia**):
- **Conversa:** você descreve a ideia (texto, ou anexo de áudio, imagem ou vídeo) e o Polímata narra cada etapa. A aprovação para publicar aparece na própria conversa.
- **Time ao vivo:** os papéis executores (Polímata, Engenheiro de LLM, MLOps, QA e segurança) acendem quando estão trabalhando e mostram o que estão fazendo.
- **Construção em tempo real:**
  - os artefatos aparecem conforme são produzidos (spec, escolha do app base, plano, tarefas, relatórios);
  - o terminal do sandbox transmite a saída dos testes e dos evals linha a linha;
  - a aba Arquivos mostra o projeto montado;
  - a aba Provas mostra cada teste e eval.
- **Ajustes:** uma mensagem depois que o ciclo termina abre uma nova iteração do pipeline com o ajuste (`iteration_of`).

API: `GET /os/pipelines/{id}/live` (diário), `GET /os/pipelines/{id}/files[/caminho]`, `POST /os/pipelines/{id}/messages`; eventos ao vivo no WebSocket `/os/stream/{id}` (`event: "live"`).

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
- **Forja em CPU** (`forja_cpu.py` + `forja_train.py`): ensina uma IA própria destilando um modelo próprio. Ligada com `BAIOS_FORJA=cpu` (padrão no nó); sem isso, fica o stub declarado.
  1. **Dados:** exemplos do cliente e/ou perguntas geradas pelo professor a partir do tema. Duplicados são removidos e dados pessoais (e-mail, CPF, telefone) também.
  2. **Destilar:** o professor (obliterado 35B, pelo motor) responde com o papel da IA.
  3. **Ambiente:** torch CPU + transformers + peft numa venv própria no volume, preparada uma vez.
  4. **Ensinar:** LoRA em CPU sobre o aluno (Qwen3-0.6B), só nas respostas.
  5. **Provar:** ROUGE-L contra o professor, antes e depois. O portão exige melhora.
  6. **Registrar:** merge, GGUF (conversor do llama.cpp) com sha256 e registro. O motor do nó passa a servir a IA nova pelo colibri (`ia-<nome>`).

  No Polímata, a aba **Forja** e o botão "Ensinar esta IA na Forja" mostram tudo isso ao vivo, com os papéis do time acendendo. API: `POST /os/forja/jobs`, `GET /os/forja/jobs[/{id}]`. Treinar a fundo os modelos grandes continua precisando de GPU; ver `docs/os/00-forja-audit.md`.
- **Motor de modelos do nó** (`deploy/orbit/motor.py`, `models.json`): o [colibri](https://github.com/JustVugg/colibri) serve os modelos próprios na CPU, e o Ollama fica atrás dele como reserva e baixador.
  - **Porta:** o motor fica na porta de sempre (`127.0.0.1:11434`), então o OS e o Abliterated não mudam.
  - **Download:** cada GGUF é conferido pelo sha256 fixado. O motor reaproveita o arquivo do Ollama quando ele já existe; senão, baixa do Hugging Face com retomada.
  - **RAM:** cada modelo só sobe se couber na RAM do contêiner; senão fica como "falta RAM".
  - **Status:** `GET /motor/status`.
  - **Binário:** compila o colibri no nó; se não houver compilador, usa o binário estático em `deploy/orbit/bin/`.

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

O time usa só modelos próprios (`routing` em `models/catalog.yaml`): os obliterados Qwen 3.6 35B-A3B e Qwen 3.8 27B no Ollama do próprio nó; o QA e segurança usa o 9B não obliterado, porque o catálogo proíbe obliterado no papel de segurança. Bedrock e Hugging Face continuam no catálogo, mas nenhum papel depende deles.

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
