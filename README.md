# Binary AI OS

**MULTIMODAL** · Binary Tech Operations

Um time de IA de elite em um só sistema → aplicações prontas, testadas e no ar.

## O que existe hoje (Fases 1 e 2)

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
- **Forja (motor):** só a interface `ForjaClient`, com um stub declarado. Ver `docs/os/00-forja-audit.md`.

## Rodar

```bash
python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
export BAIOS_API_KEYS="ana:admin:<chave-longa>,bia:operator:<outra-chave-longa>"
python -m binary_ai_os          # http://127.0.0.1:8800
pytest --cov                    # cobertura mínima 85%
```

Cérebro opcional: um gateway compatível com OpenAI, configurado por `BAIOS_BRAIN_URL`, `BAIOS_BRAIN_MODEL` e `BAIOS_BRAIN_KEY`. Sem ele, os passos usam templates determinísticos.

Dados de demonstração, com evidências sintéticas rotuladas DEMO:

```bash
python scripts/demo_pipeline.py data-demo && BAIOS_DATA_DIR=data-demo python -m binary_ai_os
```

## API

`POST /os/ideas` · `POST /os/pipelines/{id}/run` (fábrica) · `GET /os/approvals` · `GET /os/factory` · `GET /os/audit` · `GET /os/pipelines[/{id}]` · `POST /os/pipelines/{id}/advance|approve|reject|rollback|kill|usage` ·
`POST|DELETE /os/kill` · `GET /os/blueprints` · `POST /os/blueprints/{name}/fork` · `GET /os/roles` ·
`GET /os/evidence/{id}` · `GET /os/audit/verify` · `POST /os/artifacts` · `GET /os/engine` · `WS /os/stream/{id|*}`

## Documentos

`docs/os/00-forja-audit.md` · `docs/os/licenses.md` · `docs/os/adr/` · `docs/os/checkpoints/`
