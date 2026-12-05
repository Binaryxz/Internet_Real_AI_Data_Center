# Binary AI OS

**MULTIMODAL** · Binary Tech Operations

Um time de IA de elite em um só sistema → aplicações prontas, testadas e no ar.

## O que existe hoje (Fase 1)

- **CAIO** (`binary_ai_os/caio.py`): orquestrador determinístico em máquina de estados.
  - Estados: `IDEA → SPEC → BLUEPRINT → PLAN → BUILD → EVALS → APPROVAL → LIVE → MONITOR`, mais os terminais `FAILED`, `ROLLED_BACK` e `KILLED`.
  - Cada transição exige um **EvidenceBundle** assinado (Ed25519), com artefatos verificados por sha256.
  - Inclui orçamento com pausa automática, fila de aprovação humana e kill switch global e por pipeline.
- **Audit log** com hash encadeado (`store.py`) e verificação de integridade.
- **8 papéis** (`roles/`) e **12 apps de referência** (`blueprints/`), com política de licenças aplicada no carregamento.
- **API** FastAPI com RBAC (admin/operator/viewer) e stream WebSocket (`api.py`).
- **Painel** com a identidade visual Binary Tech Operations (`binary_ai_os/ui/`): as seções "Faz o trabalho de", "O motor", "Pipeline de construção de AI apps" e "AI apps que ele constrói".
- **Forja (motor):** só a interface `ForjaClient`, com um stub declarado. Ver `docs/os/00-forja-audit.md`.

## Rodar

```bash
python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
export BAIOS_API_KEYS="ana:admin:<chave-longa>,bia:operator:<outra-chave-longa>"
python -m binary_ai_os          # http://127.0.0.1:8800
pytest --cov                    # cobertura mínima 85%
```

Dados de demonstração, com evidências sintéticas rotuladas DEMO:

```bash
python scripts/demo_pipeline.py data-demo && BAIOS_DATA_DIR=data-demo python -m binary_ai_os
```

## API

`POST /os/ideas` · `GET /os/pipelines[/{id}]` · `POST /os/pipelines/{id}/advance|approve|reject|rollback|kill|usage` ·
`POST|DELETE /os/kill` · `GET /os/blueprints` · `POST /os/blueprints/{name}/fork` · `GET /os/roles` ·
`GET /os/evidence/{id}` · `GET /os/audit/verify` · `POST /os/artifacts` · `GET /os/engine` · `WS /os/stream/{id|*}`

## Documentos

`docs/os/00-forja-audit.md` · `docs/os/licenses.md` · `docs/os/adr/` · `docs/os/checkpoints/`
