"""EvidenceBundle: a prova assinada exigida para cada transição do Polimata."""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, Field

from .artifacts import Artifact, ArtifactStore
from .crypto import KeyRing, Signer, canonical_json


class Report(BaseModel):
    """Resultado de uma suíte de testes ou de eval. Só vale o que foi medido."""

    name: str
    kind: str = Field(default="task", description="task | safety | cost_latency | unit | e2e")
    passed: bool
    metrics: dict[str, float] = Field(default_factory=dict)
    artifact_sha256: str | None = Field(default=None, description="Hash da saída bruta do comando")


class Cost(BaseModel):
    tokens: int = 0
    gpu_hours: float = 0.0
    wall_clock_s: float = 0.0
    usd: float = 0.0


class EvidenceBundle(BaseModel):
    pipeline_id: str
    stage: str = Field(description="Estado do qual o pipeline está saindo")
    target: str = Field(description="Estado pretendido")
    artifacts: list[Artifact] = Field(default_factory=list)
    test_reports: list[Report] = Field(default_factory=list)
    eval_reports: list[Report] = Field(default_factory=list)
    cost: Cost = Field(default_factory=Cost)
    approvals: list[str] = Field(default_factory=list, description="IDs de aprovações humanas")
    notes: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    signer: str | None = None
    signature: str | None = None

    def payload(self) -> bytes:
        return canonical_json(self.model_dump(exclude={"signature"}))

    def sign(self, signer: Signer) -> "EvidenceBundle":
        signed = self.model_copy(update={"signer": signer.name, "signature": None})
        signed.signature = signer.sign(signed.payload())
        return signed

    def artifact_kinds(self) -> set[str]:
        return {a.kind for a in self.artifacts}


def verify_bundle(bundle: EvidenceBundle, keyring: KeyRing, store: ArtifactStore) -> list[str]:
    """Retorna a lista de problemas; vazia = bundle íntegro."""
    problems: list[str] = []
    if not bundle.signer or not bundle.signature:
        problems.append("bundle não assinado")
    elif not keyring.is_trusted(bundle.signer):
        problems.append(f"assinante não confiável: {bundle.signer}")
    elif not keyring.verify(bundle.signer, bundle.payload(), bundle.signature):
        problems.append("assinatura inválida")
    for art in bundle.artifacts:
        if not store.verify(art):
            problems.append(f"artefato ausente ou com hash divergente: {art.name}")
    return problems
