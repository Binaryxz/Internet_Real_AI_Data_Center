"""Construção de evidências de teste para cada portão do Polimata."""

from __future__ import annotations

import json

from binary_ai_os.artifacts import ArtifactStore
from binary_ai_os.polimata import FORWARD, REQUIRED_ARTIFACTS, Stage
from binary_ai_os.crypto import Signer
from binary_ai_os.evidence import Cost, EvidenceBundle, Report


def bundle_for(
    pid: str,
    stage: Stage,
    store: ArtifactStore,
    signer: Signer | None,
    *,
    blueprint: str = "llm_gateway",
    approvals: list[str] | None = None,
    cost: Cost | None = None,
    passed: bool = True,
) -> EvidenceBundle:
    arts = []
    for kind in sorted(REQUIRED_ARTIFACTS[stage]):
        data = json.dumps({"blueprint": blueprint}).encode() if kind == "blueprint_choice" else f"{pid}:{kind}".encode()
        arts.append(store.put(data, name=f"{kind}.out", kind=kind))
    tests, evals = [], []
    if stage == Stage.BUILD:
        tests = [Report(name="unit", kind="unit", passed=passed)]
    if stage == Stage.EVALS:
        evals = [Report(name="task", kind="task", passed=passed, metrics={"acc": 0.9}),
                 Report(name="safety", kind="safety", passed=passed)]
    if stage == Stage.LIVE:
        evals = [Report(name="canary", kind="task", passed=passed)]
    b = EvidenceBundle(
        pipeline_id=pid, stage=stage.value, target=FORWARD[stage].value, artifacts=arts,
        test_reports=tests, eval_reports=evals, approvals=approvals or [], cost=cost or Cost(),
    )
    return b.sign(signer) if signer else b
