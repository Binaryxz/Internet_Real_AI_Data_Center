"""Popula um diretório de dados com pipelines de DEMONSTRAÇÃO para ver o painel funcionando.

ATENÇÃO: as evidências geradas aqui são sintéticas (rotuladas "DEMO" em notes).
Servem só para exercitar o fluxo do Polimata e o painel; não representam testes,
evals ou deploys reais. Nunca use este script contra um ambiente de produção.

Uso:
  BAIOS_API_KEYS="demo:admin:<chave>,ops:operator:<chave2>" python scripts/demo_pipeline.py data-demo
  BAIOS_DATA_DIR=data-demo BAIOS_API_KEYS=... python -m binary_ai_os
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from binary_ai_os.api import Settings, create_app
from binary_ai_os.polimata import FORWARD, REQUIRED_ARTIFACTS, Stage
from binary_ai_os.evidence import Cost, EvidenceBundle, Report


def main(data_dir: Path) -> None:
    keys = os.environ["BAIOS_API_KEYS"]
    entries = [k.split(":", 2) for k in keys.split(",")]
    operators = [e for e in entries if e[1] in ("operator", "admin")]
    if len(operators) < 2:
        sys.exit("são necessárias 2 chaves operator/admin (quem pede não aprova)")
    agent_key, human_key = operators[0][2], operators[1][2]

    app = create_app(Settings(data_dir=data_dir, api_keys=keys))
    c = TestClient(app)
    arts, signer = app.state.artifacts, app.state.os_signer

    def step(pid: str, blueprint: str, approvals=None):
        p = c.get(f"/os/pipelines/{pid}", headers={"x-api-key": agent_key}).json()
        stage = Stage(p["stage"])
        files = []
        for kind in sorted(REQUIRED_ARTIFACTS[stage]):
            body = json.dumps({"blueprint": blueprint}) if kind == "blueprint_choice" else f"DEMO {kind} de {pid}"
            files.append(arts.put(body.encode(), name=f"{kind}.demo", kind=kind))
        b = EvidenceBundle(
            pipeline_id=pid, stage=stage.value, target=FORWARD[stage].value, artifacts=files,
            test_reports=[Report(name="unit", kind="unit", passed=True)] if stage == Stage.BUILD else [],
            eval_reports=(
                [Report(name="task", kind="task", passed=True), Report(name="safety", kind="safety", passed=True)]
                if stage == Stage.EVALS else
                [Report(name="canary", kind="task", passed=True)] if stage == Stage.LIVE else []
            ),
            approvals=approvals or [], cost=Cost(tokens=42_000, usd=0.6, wall_clock_s=300),
            notes="DEMO: evidência sintética para exercitar o fluxo",
        ).sign(signer)
        r = c.post(f"/os/pipelines/{pid}/advance", content=b.model_dump_json(),
                   headers={"x-api-key": agent_key, "content-type": "application/json"})
        r.raise_for_status()
        return r.json()

    def idea(text: str) -> str:
        r = c.post("/os/ideas", data={"text": text}, headers={"x-api-key": agent_key})
        r.raise_for_status()
        return r.json()["idea_id"]

    live = idea("Gateway de LLMs com orçamento por time")
    for _ in range(6):
        step(live, "llm_gateway")
    ap = next(a for a in c.get(f"/os/pipelines/{live}", headers={"x-api-key": agent_key}).json()["approvals"]
              if a["kind"] == "deploy_live")
    c.post(f"/os/pipelines/{live}/approve", json={"approval_id": ap["id"]}, headers={"x-api-key": human_key})
    step(live, "llm_gateway", approvals=[ap["id"]])
    step(live, "llm_gateway")

    waiting = idea("Analytics por conversa sobre as vendas do mês")
    for _ in range(6):
        step(waiting, "conversational_analytics" if "conversational_analytics" in app.state.registry.blueprints else "llm_gateway")

    building = idea("Observabilidade dos agentes de atendimento")
    for _ in range(4):
        step(building, "ai_observability")

    idea("Assistente que lê notas fiscais e concilia o Pix")
    print(json.dumps({"live": live, "approval": waiting, "build": building}, indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "data-demo"))
