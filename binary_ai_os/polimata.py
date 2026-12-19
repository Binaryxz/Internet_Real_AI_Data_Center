"""Polimata — orquestrador determinístico do Binary AI OS.

O Polimata é código, não um LLM: decide fluxo, orçamento e portões. Agentes (LLMs)
apenas produzem artefatos; nenhuma transição acontece sem um EvidenceBundle
assinado, íntegro e que satisfaça o portão da etapa. Ações irreversíveis passam
pela fila de aprovações humana; kill switch global e por pipeline.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable

from pydantic import BaseModel, Field

from .artifacts import Artifact, ArtifactStore
from .crypto import KeyRing
from .evidence import Cost, EvidenceBundle, verify_bundle
from .store import Store


class Stage(str, Enum):
    IDEA = "IDEA"
    SPEC = "SPEC"
    BLUEPRINT = "BLUEPRINT"
    PLAN = "PLAN"
    BUILD = "BUILD"
    EVALS = "EVALS"
    APPROVAL = "APPROVAL"
    LIVE = "LIVE"
    MONITOR = "MONITOR"
    FAILED = "FAILED"
    ROLLED_BACK = "ROLLED_BACK"
    KILLED = "KILLED"


TERMINAL = {Stage.FAILED, Stage.ROLLED_BACK, Stage.KILLED}

FORWARD: dict[Stage, Stage] = {
    Stage.IDEA: Stage.SPEC,
    Stage.SPEC: Stage.BLUEPRINT,
    Stage.BLUEPRINT: Stage.PLAN,
    Stage.PLAN: Stage.BUILD,
    Stage.BUILD: Stage.EVALS,
    Stage.EVALS: Stage.APPROVAL,
    Stage.APPROVAL: Stage.LIVE,
    Stage.LIVE: Stage.MONITOR,
}

# Artefatos obrigatórios (por `kind`) para sair de cada estágio.
REQUIRED_ARTIFACTS: dict[Stage, set[str]] = {
    Stage.IDEA: {"spec"},
    Stage.SPEC: {"blueprint_choice"},
    Stage.BLUEPRINT: {"plan", "tasks"},
    Stage.PLAN: {"workspace"},
    Stage.BUILD: {"build"},
    Stage.EVALS: set(),
    Stage.APPROVAL: {"deploy"},
    Stage.LIVE: {"canary_report"},
}

REQUIRED_EVAL_KINDS = {"task", "safety"}


class TransitionError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


class Budget(BaseModel):
    tokens: int = 2_000_000
    gpu_hours: float = 2.0
    wall_clock_s: float = 6 * 3600
    usd: float = 50.0

    def exceeded_by(self, usage: Cost) -> list[str]:
        return [f for f in ("tokens", "gpu_hours", "wall_clock_s", "usd") if getattr(usage, f) > getattr(self, f)]


class Transition(BaseModel):
    from_stage: Stage
    to_stage: Stage
    ts: str
    actor: str
    reason: str = ""
    evidence_index: int | None = None


class Idea(BaseModel):
    modality: str = "texto"
    text: str = ""
    artifact: Artifact | None = None


class Pipeline(BaseModel):
    id: str
    title: str
    idea: Idea
    stage: Stage = Stage.IDEA
    blueprint: str | None = None
    budget: Budget = Field(default_factory=Budget)
    usage: Cost = Field(default_factory=Cost)
    paused: bool = False
    paused_reason: str = ""
    failure_reason: str = ""
    iteration_of: str | None = None  # pipeline anterior quando o pedido é um ajuste
    history: list[Transition] = Field(default_factory=list)
    created_at: str
    updated_at: str

    @property
    def terminal(self) -> bool:
        return self.stage in TERMINAL


class Approval(BaseModel):
    id: str
    pipeline_id: str
    kind: str  # deploy_live | budget_override
    status: str = "pending"  # pending | approved | rejected
    requested_by: str = "polimata"
    decided_by: str | None = None
    reason: str = ""
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: str
    decided_at: str | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Orchestrator:
    def __init__(
        self,
        store: Store,
        artifacts: ArtifactStore,
        keyring: KeyRing,
        blueprint_exists: Callable[[str], bool] = lambda name: True,
    ):
        self.store = store
        self.artifacts = artifacts
        self.keyring = keyring
        self.blueprint_exists = blueprint_exists
        self.global_killed = bool(self._global_kill_state())
        self._subscribers: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}
        self._tasks: dict[str, set[asyncio.Task]] = {}
        self._kill_hooks: list[Callable[[str | None], None]] = []

    def on_kill(self, hook: Callable[[str | None], None]) -> None:
        """Gancho chamado no kill: pid do pipeline, ou None no kill global."""
        self._kill_hooks.append(hook)

    def _run_kill_hooks(self, pid: str | None) -> None:
        for hook in self._kill_hooks:
            hook(pid)

    # ------------------------------------------------------------------ util
    def _global_kill_state(self) -> bool:
        for e in reversed(self.store.audit_entries(target="os")):
            if e["action"] in ("global_kill", "global_kill_reset"):
                return e["action"] == "global_kill"
        return False

    def get(self, pid: str) -> Pipeline:
        doc = self.store.get_pipeline(pid)
        if doc is None:
            raise KeyError(pid)
        return Pipeline.model_validate(doc)

    def list(self) -> list[Pipeline]:
        return sorted(
            (Pipeline.model_validate(d) for d in self.store.list_pipelines()),
            key=lambda p: p.created_at,
            reverse=True,
        )

    def _save(self, p: Pipeline, actor: str, action: str, payload: dict | None = None) -> None:
        p.updated_at = _now()
        self.store.put_pipeline(p.id, p.model_dump(mode="json"))
        self.store.audit(actor, action, p.id, payload or {})
        self._publish(p.id, {"event": action, "pipeline": p.model_dump(mode="json")})

    def _move(self, p: Pipeline, to: Stage, actor: str, reason: str = "", evidence_index: int | None = None) -> None:
        p.history.append(
            Transition(from_stage=p.stage, to_stage=to, ts=_now(), actor=actor, reason=reason,
                       evidence_index=evidence_index)
        )
        prev = p.stage
        p.stage = to
        self._save(p, actor, "transition", {"from": prev.value, "to": to.value, "reason": reason})

    # ---------------------------------------------------------------- events
    def subscribe(self, pid: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._subscribers.setdefault(pid, []).append((asyncio.get_running_loop(), q))
        return q

    def unsubscribe(self, pid: str, q: asyncio.Queue) -> None:
        self._subscribers[pid] = [(lp, x) for lp, x in self._subscribers.get(pid, []) if x is not q]

    def publish(self, pid: str, event: dict) -> None:
        """Evento ao vivo de quem trabalha no pipeline (fábrica, agentes)."""
        self._publish(pid, event)

    def _publish(self, pid: str, event: dict) -> None:
        for key in (pid, "*"):
            for loop, q in list(self._subscribers.get(key, [])):
                try:
                    loop.call_soon_threadsafe(q.put_nowait, event)
                except RuntimeError:  # loop fechado
                    self.unsubscribe(key, q)

    # ------------------------------------------------------------- lifecycle
    def create(self, idea: Idea, actor: str, title: str | None = None, budget: Budget | None = None,
               iteration_of: str | None = None) -> Pipeline:
        if self.global_killed:
            raise TransitionError(["kill switch global ativo: novos pipelines bloqueados"])
        now = _now()
        p = Pipeline(
            id=f"pl_{uuid.uuid4().hex[:12]}",
            title=title or (idea.text[:80] if idea.text else f"Ideia ({idea.modality})"),
            idea=idea,
            budget=budget or Budget(),
            iteration_of=iteration_of,
            created_at=now,
            updated_at=now,
        )
        self._save(p, actor, "pipeline_created", {"modality": idea.modality})
        return p

    def gate_problems(self, p: Pipeline, bundle: EvidenceBundle) -> list[str]:
        problems: list[str] = []
        if self.global_killed:
            problems.append("kill switch global ativo")
        if p.terminal:
            problems.append(f"pipeline em estado terminal {p.stage.value}")
            return problems
        if p.paused:
            problems.append(f"pipeline pausado: {p.paused_reason}")
        expected = FORWARD.get(p.stage)
        if expected is None:
            problems.append(f"sem transição adiante a partir de {p.stage.value}")
            return problems
        if bundle.pipeline_id != p.id:
            problems.append("bundle de outro pipeline")
        if bundle.stage != p.stage.value or bundle.target != expected.value:
            problems.append(f"bundle declara {bundle.stage}→{bundle.target}, esperado {p.stage.value}→{expected.value}")
        problems += verify_bundle(bundle, self.keyring, self.artifacts)

        missing = REQUIRED_ARTIFACTS[p.stage] - bundle.artifact_kinds()
        if missing:
            problems.append(f"artefatos obrigatórios ausentes: {sorted(missing)}")

        if p.stage == Stage.SPEC and "blueprint_choice" in bundle.artifact_kinds():
            name = self._read_blueprint_choice(bundle)
            if name is None:
                problems.append("blueprint_choice ilegível (esperado JSON {\"blueprint\": nome})")
            elif not self.blueprint_exists(name):
                problems.append(f"blueprint desconhecido: {name}")
        if p.stage == Stage.BUILD:
            if not bundle.test_reports:
                problems.append("nenhum relatório de teste")
            problems += [f"teste falhou: {r.name}" for r in bundle.test_reports if not r.passed]
        if p.stage in (Stage.EVALS, Stage.LIVE):
            if not bundle.eval_reports:
                problems.append("nenhum relatório de eval")
            problems += [f"eval falhou: {r.name}" for r in bundle.eval_reports if not r.passed]
        if p.stage == Stage.EVALS:
            kinds = {r.kind for r in bundle.eval_reports}
            missing_kinds = REQUIRED_EVAL_KINDS - kinds
            if missing_kinds:
                problems.append(f"evals obrigatórios ausentes: {sorted(missing_kinds)}")
        if p.stage == Stage.APPROVAL:
            ok = any(
                (a := self.store.get_approval(aid)) is not None
                and a["pipeline_id"] == p.id
                and a["kind"] == "deploy_live"
                and a["status"] == "approved"
                for aid in bundle.approvals
            )
            if not ok:
                problems.append("falta aprovação humana 'deploy_live' aprovada para este pipeline")
        return problems

    def _read_blueprint_choice(self, bundle: EvidenceBundle) -> str | None:
        art = next(a for a in bundle.artifacts if a.kind == "blueprint_choice")
        try:
            name = json.loads(self.artifacts.get(art.sha256))["blueprint"]
            return name if isinstance(name, str) else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def advance(self, pid: str, bundle: EvidenceBundle, actor: str) -> Pipeline:
        p = self.get(pid)
        problems = self.gate_problems(p, bundle)
        if problems:
            self.store.audit(actor, "transition_rejected", pid, {"problems": problems, "stage": p.stage.value})
            raise TransitionError(problems)

        self.store.add_evidence(pid, bundle.model_dump(mode="json"))
        idx = len(self.store.list_evidence(pid)) - 1
        for f in ("tokens", "gpu_hours", "wall_clock_s", "usd"):
            setattr(p.usage, f, getattr(p.usage, f) + getattr(bundle.cost, f))
        if p.stage == Stage.SPEC:
            p.blueprint = self._read_blueprint_choice(bundle)

        to = FORWARD[p.stage]
        self._move(p, to, actor, evidence_index=idx)

        if to == Stage.APPROVAL:
            self.request_approval(p.id, "deploy_live", details={"blueprint": p.blueprint})
        exceeded = p.budget.exceeded_by(p.usage)
        if exceeded:
            self._pause_for_budget(p, exceeded)
        return self.get(pid)

    # ---------------------------------------------------------------- budget
    def _pause_for_budget(self, p: Pipeline, exceeded: list[str]) -> None:
        p.paused = True
        p.paused_reason = f"orçamento estourado: {', '.join(exceeded)}"
        proposed = p.budget.model_dump()
        for f in exceeded:
            proposed[f] = max(proposed[f] * 2, getattr(p.usage, f) * 1.5)
        self._save(p, "polimata", "budget_paused", {"exceeded": exceeded})
        self.request_approval(p.id, "budget_override", details={"exceeded": exceeded, "proposed_budget": proposed})

    def record_usage(self, pid: str, cost: Cost, actor: str) -> Pipeline:
        """Consumo fora de transição (ex.: tokens gastos pelo agente durante BUILD)."""
        p = self.get(pid)
        for f in ("tokens", "gpu_hours", "wall_clock_s", "usd"):
            setattr(p.usage, f, getattr(p.usage, f) + getattr(cost, f))
        self._save(p, actor, "usage_recorded", cost.model_dump())
        exceeded = p.budget.exceeded_by(p.usage)
        if exceeded and not p.paused and not p.terminal:
            self._pause_for_budget(p, exceeded)
        return self.get(pid)

    # ------------------------------------------------------------- approvals
    def request_approval(self, pid: str, kind: str, details: dict | None = None, actor: str = "polimata") -> Approval:
        a = Approval(
            id=f"ap_{uuid.uuid4().hex[:12]}", pipeline_id=pid, kind=kind, requested_by=actor,
            details=details or {}, created_at=_now(),
        )
        self.store.put_approval(a.id, pid, a.model_dump(mode="json"))
        self.store.audit(actor, "approval_requested", pid, {"approval_id": a.id, "kind": kind})
        self._publish(pid, {"event": "approval_requested", "approval": a.model_dump(mode="json")})
        return a

    def approvals(self, pid: str | None = None) -> list[Approval]:
        return [Approval.model_validate(d) for d in self.store.list_approvals(pid)]

    def decide(self, pid: str, approve: bool, actor: str, approval_id: str | None = None, reason: str = "") -> Approval:
        pending = [a for a in self.approvals(pid) if a.status == "pending"]
        if approval_id:
            pending = [a for a in pending if a.id == approval_id]
        if not pending:
            raise TransitionError(["nenhuma aprovação pendente correspondente"])
        if self.get(pid).terminal:
            raise TransitionError([f"pipeline já em {self.get(pid).stage.value}: decisão ignorada"])
        a = pending[0]
        if a.requested_by == actor:
            raise TransitionError(["quem pede não pode aprovar o próprio pedido"])
        a.status = "approved" if approve else "rejected"
        a.decided_by, a.reason, a.decided_at = actor, reason, _now()
        self.store.put_approval(a.id, pid, a.model_dump(mode="json"))
        self.store.audit(actor, f"approval_{a.status}", pid, {"approval_id": a.id, "kind": a.kind, "reason": reason})

        p = self.get(pid)
        if a.kind == "budget_override" and approve:
            p.budget = Budget.model_validate(a.details["proposed_budget"])
            p.paused, p.paused_reason = False, ""
            self._save(p, actor, "budget_resumed", {"budget": p.budget.model_dump()})
        elif a.kind == "budget_override" and not approve:
            p.failure_reason = "orçamento estourado e extensão rejeitada"
            self._move(p, Stage.FAILED, actor, reason=p.failure_reason)
        elif a.kind == "deploy_live" and not approve:
            p.failure_reason = f"deploy rejeitado: {reason}"
            self._move(p, Stage.FAILED, actor, reason=p.failure_reason)
        else:
            self._publish(pid, {"event": "approval_approved", "approval": a.model_dump(mode="json")})
        return a

    # ------------------------------------------------------- failure / stop
    def fail(self, pid: str, reason: str, actor: str) -> Pipeline:
        p = self.get(pid)
        if p.terminal:
            raise TransitionError([f"pipeline já em {p.stage.value}"])
        p.failure_reason = reason
        self._move(p, Stage.FAILED, actor, reason=reason)
        self._cancel_tasks(pid)
        return p

    def rollback(self, pid: str, reason: str, actor: str) -> Pipeline:
        """Rollback é ação de segurança: não exige aprovação."""
        p = self.get(pid)
        if p.stage not in (Stage.LIVE, Stage.MONITOR):
            raise TransitionError([f"rollback só a partir de LIVE/MONITOR (atual: {p.stage.value})"])
        p.failure_reason = reason
        self._move(p, Stage.ROLLED_BACK, actor, reason=reason)
        return p

    def kill(self, pid: str, actor: str, reason: str = "kill switch") -> Pipeline:
        p = self.get(pid)
        self._cancel_tasks(pid)
        self._run_kill_hooks(pid)
        if not p.terminal:
            self._move(p, Stage.KILLED, actor, reason=reason)
        return p

    def kill_all(self, actor: str, reason: str = "kill switch global") -> list[str]:
        self.global_killed = True
        self.store.audit(actor, "global_kill", "os", {"reason": reason})
        killed = []
        for p in self.list():
            if not p.terminal:
                self.kill(p.id, actor, reason)
                killed.append(p.id)
        for pid in list(self._tasks):
            self._cancel_tasks(pid)
        self._run_kill_hooks(None)
        return killed

    def reset_global_kill(self, actor: str) -> None:
        self.global_killed = False
        self.store.audit(actor, "global_kill_reset", "os", {})

    # ---------------------------------------------------------- task runner
    def spawn(self, pid: str, coro) -> asyncio.Task:
        """Roda trabalho de agente vinculado ao pipeline; o kill o cancela."""
        p = self.get(pid)
        if p.terminal or self.global_killed:
            coro.close()
            raise TransitionError([f"pipeline {p.stage.value}; não aceita trabalho"])
        task = asyncio.get_running_loop().create_task(coro)
        tasks = self._tasks.setdefault(pid, set())
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return task

    def _cancel_tasks(self, pid: str) -> None:
        for t in list(self._tasks.get(pid, ())):
            loop = t.get_loop()
            if loop.is_closed():
                continue
            loop.call_soon_threadsafe(t.cancel)
