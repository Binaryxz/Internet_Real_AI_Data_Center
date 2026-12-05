from __future__ import annotations

import asyncio
import time

import pytest

from binary_ai_os.polimata import FORWARD, Budget, Idea, Stage, TransitionError
from binary_ai_os.crypto import Signer
from binary_ai_os.evidence import Cost
from helpers import bundle_for


def drive_to(env, pid: str, target: Stage, actor: str = "agent") -> None:
    while env.orch.get(pid).stage != target:
        p = env.orch.get(pid)
        approvals = []
        if p.stage == Stage.APPROVAL:
            a = next(a for a in env.orch.approvals(pid) if a.kind == "deploy_live" and a.status == "pending")
            env.orch.decide(pid, True, actor="human:ana", approval_id=a.id)
            approvals = [a.id]
        env.orch.advance(pid, bundle_for(pid, p.stage, env.artifacts, env.signer, approvals=approvals), actor)


def test_happy_path_reaches_monitor(env):
    p = env.orch.create(Idea(text="gateway de LLMs para o time"), actor="human:ana")
    drive_to(env, p.id, Stage.MONITOR)
    p = env.orch.get(p.id)
    assert p.stage == Stage.MONITOR
    assert p.blueprint == "llm_gateway"
    assert [t.to_stage for t in p.history] == list(FORWARD.values())
    assert len(env.store.list_evidence(p.id)) == 8
    assert env.store.verify_audit_chain() == (True, None)


def test_unsigned_bundle_rejected(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    with pytest.raises(TransitionError) as e:
        env.orch.advance(p.id, bundle_for(p.id, Stage.IDEA, env.artifacts, None), "a")
    assert "bundle não assinado" in e.value.problems
    assert env.orch.get(p.id).stage == Stage.IDEA
    assert env.store.audit_entries(p.id)[-1]["action"] == "transition_rejected"


def test_untrusted_signer_rejected(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    rogue = Signer.generate("agent:rogue")
    with pytest.raises(TransitionError, match="não confiável"):
        env.orch.advance(p.id, bundle_for(p.id, Stage.IDEA, env.artifacts, rogue), "a")


def test_tampered_bundle_rejected(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    b = bundle_for(p.id, Stage.IDEA, env.artifacts, env.signer)
    b.notes = "alterado depois de assinado"
    with pytest.raises(TransitionError, match="assinatura inválida"):
        env.orch.advance(p.id, b, "a")


def test_missing_artifact_blob_rejected(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    b = bundle_for(p.id, Stage.IDEA, env.artifacts, None)
    b.artifacts[0] = b.artifacts[0].model_copy(update={"sha256": "f" * 64})
    with pytest.raises(TransitionError, match="hash divergente"):
        env.orch.advance(p.id, b.sign(env.signer), "a")


def test_missing_required_artifact(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    b = bundle_for(p.id, Stage.IDEA, env.artifacts, None)
    b.artifacts = []
    with pytest.raises(TransitionError, match="artefatos obrigatórios ausentes"):
        env.orch.advance(p.id, b.sign(env.signer), "a")


def test_wrong_stage_declared(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    with pytest.raises(TransitionError, match="esperado IDEA→SPEC"):
        env.orch.advance(p.id, bundle_for(p.id, Stage.SPEC, env.artifacts, env.signer), "a")


def test_bundle_for_other_pipeline(env):
    p1 = env.orch.create(Idea(text="1"), actor="h")
    p2 = env.orch.create(Idea(text="2"), actor="h")
    with pytest.raises(TransitionError, match="outro pipeline"):
        env.orch.advance(p1.id, bundle_for(p2.id, Stage.IDEA, env.artifacts, env.signer), "a")


def test_unknown_blueprint_rejected(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    drive_to(env, p.id, Stage.SPEC)
    with pytest.raises(TransitionError, match="blueprint desconhecido"):
        env.orch.advance(p.id, bundle_for(p.id, Stage.SPEC, env.artifacts, env.signer, blueprint="wav2lip"), "a")


def test_unreadable_blueprint_choice(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    drive_to(env, p.id, Stage.SPEC)
    b = bundle_for(p.id, Stage.SPEC, env.artifacts, None)
    b.artifacts = [env.artifacts.put(b"not json", name="c", kind="blueprint_choice")]
    with pytest.raises(TransitionError, match="ilegível"):
        env.orch.advance(p.id, b.sign(env.signer), "a")


def test_failing_tests_block_build(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    drive_to(env, p.id, Stage.BUILD)
    with pytest.raises(TransitionError, match="teste falhou"):
        env.orch.advance(p.id, bundle_for(p.id, Stage.BUILD, env.artifacts, env.signer, passed=False), "a")
    b = bundle_for(p.id, Stage.BUILD, env.artifacts, None)
    b.test_reports = []
    with pytest.raises(TransitionError, match="nenhum relatório de teste"):
        env.orch.advance(p.id, b.sign(env.signer), "a")


def test_evals_require_task_and_safety(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    drive_to(env, p.id, Stage.EVALS)
    b = bundle_for(p.id, Stage.EVALS, env.artifacts, None)
    b.eval_reports = [r for r in b.eval_reports if r.kind != "safety"]
    with pytest.raises(TransitionError, match="evals obrigatórios ausentes"):
        env.orch.advance(p.id, b.sign(env.signer), "a")
    with pytest.raises(TransitionError, match="eval falhou"):
        env.orch.advance(p.id, bundle_for(p.id, Stage.EVALS, env.artifacts, env.signer, passed=False), "a")
    b = bundle_for(p.id, Stage.EVALS, env.artifacts, None)
    b.eval_reports = []
    with pytest.raises(TransitionError, match="nenhum relatório de eval"):
        env.orch.advance(p.id, b.sign(env.signer), "a")


def test_live_requires_human_approval(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    drive_to(env, p.id, Stage.APPROVAL)
    pending = [a for a in env.orch.approvals(p.id) if a.status == "pending"]
    assert [a.kind for a in pending] == ["deploy_live"]
    with pytest.raises(TransitionError, match="falta aprovação humana"):
        env.orch.advance(p.id, bundle_for(p.id, Stage.APPROVAL, env.artifacts, env.signer), "a")
    # ID de aprovação ainda pendente também não serve
    with pytest.raises(TransitionError, match="falta aprovação humana"):
        env.orch.advance(p.id, bundle_for(p.id, Stage.APPROVAL, env.artifacts, env.signer,
                                          approvals=[pending[0].id]), "a")


def test_requester_cannot_self_approve(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    drive_to(env, p.id, Stage.APPROVAL)
    with pytest.raises(TransitionError, match="próprio pedido"):
        env.orch.decide(p.id, True, actor="polimata")


def test_approval_from_other_pipeline_not_accepted(env):
    p1 = env.orch.create(Idea(text="1"), actor="h")
    p2 = env.orch.create(Idea(text="2"), actor="h")
    drive_to(env, p1.id, Stage.APPROVAL)
    drive_to(env, p2.id, Stage.APPROVAL)
    a1 = env.orch.approvals(p1.id)[0]
    env.orch.decide(p1.id, True, actor="human:ana", approval_id=a1.id)
    with pytest.raises(TransitionError, match="falta aprovação humana"):
        env.orch.advance(p2.id, bundle_for(p2.id, Stage.APPROVAL, env.artifacts, env.signer, approvals=[a1.id]), "a")


def test_reject_deploy_fails_pipeline(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    drive_to(env, p.id, Stage.APPROVAL)
    env.orch.decide(p.id, False, actor="human:ana", reason="custo alto")
    p = env.orch.get(p.id)
    assert p.stage == Stage.FAILED and "custo alto" in p.failure_reason
    with pytest.raises(TransitionError, match="nenhuma aprovação pendente"):
        env.orch.decide(p.id, True, actor="human:ana")


def test_terminal_is_final(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    env.orch.fail(p.id, "erro", "a")
    with pytest.raises(TransitionError, match="estado terminal"):
        env.orch.advance(p.id, bundle_for(p.id, Stage.IDEA, env.artifacts, env.signer), "a")
    with pytest.raises(TransitionError):
        env.orch.fail(p.id, "de novo", "a")


def test_monitor_has_no_forward(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    drive_to(env, p.id, Stage.MONITOR)
    b = bundle_for(p.id, Stage.LIVE, env.artifacts, env.signer)
    with pytest.raises(TransitionError, match="sem transição adiante"):
        env.orch.advance(p.id, b, "a")


def test_rollback_only_from_live(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    with pytest.raises(TransitionError, match="rollback só"):
        env.orch.rollback(p.id, "falha", "mlops")
    drive_to(env, p.id, Stage.LIVE)
    p = env.orch.rollback(p.id, "erro 5xx no canário", "mlops")
    assert p.stage == Stage.ROLLED_BACK


def test_budget_pause_and_resume(env):
    p = env.orch.create(Idea(text="x"), actor="h", budget=Budget(tokens=100, gpu_hours=1, wall_clock_s=100, usd=1))
    p = env.orch.advance(p.id, bundle_for(p.id, Stage.IDEA, env.artifacts, env.signer, cost=Cost(tokens=500)), "a")
    assert p.paused and p.stage == Stage.SPEC
    with pytest.raises(TransitionError, match="pausado"):
        env.orch.advance(p.id, bundle_for(p.id, Stage.SPEC, env.artifacts, env.signer), "a")
    a = next(a for a in env.orch.approvals(p.id) if a.kind == "budget_override")
    assert a.details["proposed_budget"]["tokens"] == 750
    env.orch.decide(p.id, True, actor="human:ana", approval_id=a.id)
    p = env.orch.get(p.id)
    assert not p.paused and p.budget.tokens == 750
    env.orch.advance(p.id, bundle_for(p.id, Stage.SPEC, env.artifacts, env.signer), "a")


def test_budget_record_usage_and_reject(env):
    p = env.orch.create(Idea(text="x"), actor="h", budget=Budget(tokens=10, gpu_hours=1, wall_clock_s=100, usd=1))
    p = env.orch.record_usage(p.id, Cost(usd=5), "agent")
    assert p.paused and "usd" in p.paused_reason
    env.orch.decide(p.id, False, actor="human:ana")
    assert env.orch.get(p.id).stage == Stage.FAILED


def test_kill_pipeline(env):
    p = env.orch.create(Idea(text="x"), actor="h")
    assert env.orch.kill(p.id, "human:ana").stage == Stage.KILLED
    assert env.orch.kill(p.id, "human:ana").stage == Stage.KILLED  # idempotente


def test_global_kill_blocks_everything_and_persists(env):
    p1 = env.orch.create(Idea(text="1"), actor="h")
    p2 = env.orch.create(Idea(text="2"), actor="h")
    env.orch.fail(p2.id, "x", "a")
    assert env.orch.kill_all("admin") == [p1.id]
    with pytest.raises(TransitionError, match="kill switch global"):
        env.orch.create(Idea(text="3"), actor="h")
    # nova instância sobre o mesmo store lembra o estado
    from binary_ai_os.polimata import Orchestrator
    assert Orchestrator(env.store, env.artifacts, env.keyring).global_killed
    env.orch.reset_global_kill("admin")
    assert not Orchestrator(env.store, env.artifacts, env.keyring).global_killed
    env.orch.create(Idea(text="4"), actor="h")


def test_unknown_pipeline(env):
    with pytest.raises(KeyError):
        env.orch.get("pl_nope")


def test_kill_cancels_running_work_under_5s(env):
    p = env.orch.create(Idea(text="x"), actor="h")

    async def scenario():
        async def agent_work():
            await asyncio.sleep(60)

        task = env.orch.spawn(p.id, agent_work())
        await asyncio.sleep(0.05)
        t0 = time.monotonic()
        env.orch.kill(p.id, "human:ana")
        with pytest.raises(asyncio.CancelledError):
            await task
        return time.monotonic() - t0

    elapsed = asyncio.run(scenario())
    assert elapsed < 5.0
    assert env.orch.get(p.id).stage == Stage.KILLED


def test_global_kill_cancels_work_and_spawn_refused(env):
    p = env.orch.create(Idea(text="x"), actor="h")

    async def scenario():
        task = env.orch.spawn(p.id, asyncio.sleep(60))
        await asyncio.sleep(0.01)
        env.orch.kill_all("admin")
        with pytest.raises(asyncio.CancelledError):
            await task
        with pytest.raises(TransitionError):
            env.orch.spawn(p.id, asyncio.sleep(1))

    asyncio.run(scenario())


def test_events_published_to_subscribers(env):
    p = env.orch.create(Idea(text="x"), actor="h")

    async def scenario():
        q_one = env.orch.subscribe(p.id)
        q_all = env.orch.subscribe("*")
        env.orch.advance(p.id, bundle_for(p.id, Stage.IDEA, env.artifacts, env.signer), "a")
        e1 = await asyncio.wait_for(q_one.get(), 1)
        e2 = await asyncio.wait_for(q_all.get(), 1)
        env.orch.unsubscribe(p.id, q_one)
        return e1, e2

    e1, e2 = asyncio.run(scenario())
    assert e1["event"] == "transition" and e1["pipeline"]["stage"] == "SPEC"
    assert e2["event"] == "transition"
    # loop encerrado: publicar não quebra e remove o assinante morto
    env.orch.record_usage(p.id, Cost(tokens=1), "a")
    assert env.orch._subscribers["*"] == []
