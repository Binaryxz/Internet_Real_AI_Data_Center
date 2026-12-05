"""Interface com a Forja (o "Motor": Dados + Ensinar → Provas + Segurança → Teste + Produção).

A Forja ainda não existe neste repositório (ver docs/os/00-forja-audit.md).
`ForjaClient` é o contrato que o OS usa; `LocalForjaStub` registra pedidos e
responde de forma explícita como stub — nunca finge treino ou eval reais.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ForjaJob:
    id: str
    recipe: dict
    status: str  # queued | running | succeeded | failed | stub
    message: str = ""


class ForjaClient(Protocol):
    def submit_recipe(self, recipe: dict) -> ForjaJob: ...
    def job(self, job_id: str) -> ForjaJob: ...
    def transcribe(self, audio: bytes, media_type: str) -> str | None: ...
    def engine_status(self) -> dict: ...


@dataclass
class LocalForjaStub:
    jobs: dict[str, ForjaJob] = field(default_factory=dict)

    def submit_recipe(self, recipe: dict) -> ForjaJob:
        job = ForjaJob(id=f"fj_{uuid.uuid4().hex[:10]}", recipe=recipe, status="stub",
                       message="Forja não conectada: job registrado, nada foi treinado.")
        self.jobs[job.id] = job
        return job

    def job(self, job_id: str) -> ForjaJob:
        return self.jobs[job_id]

    def transcribe(self, audio: bytes, media_type: str) -> str | None:
        return None  # Whisper da Forja ainda não conectado

    def engine_status(self) -> dict:
        layer = {"connected": False, "status": "stub"}
        return {
            "connected": False,
            "layers": {"data_training": layer, "evals_safety": layer, "live_production": layer},
            "jobs": len(self.jobs),
        }
