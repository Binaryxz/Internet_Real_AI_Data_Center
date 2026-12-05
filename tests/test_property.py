"""Testes de propriedade das transições do Polimata (Hypothesis).

Para qualquer sequência de ações (avançar com evidência válida ou inválida,
aprovar, rejeitar, falhar, matar, rollback), valem os invariantes:
1. nenhum pipeline chega a LIVE sem aprovação humana 'deploy_live' aprovada;
2. todo movimento do histórico é FORWARD ou vai para um estado terminal;
3. estado terminal nunca muda;
4. o audit log permanece íntegro.
"""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from binary_ai_os.polimata import FORWARD, TERMINAL, Idea, Stage, TransitionError
from conftest import Env
from helpers import bundle_for

ACTIONS = st.sampled_from(
    ["advance_ok", "advance_unsigned", "advance_failing", "approve", "reject", "fail", "kill", "rollback", "usage"]
)


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(ACTIONS, min_size=1, max_size=40))
def test_state_machine_invariants(actions):
    with TemporaryDirectory() as tmp:
        env = Env(Path(tmp))
        from binary_ai_os.polimata import Budget
        from binary_ai_os.evidence import Cost

        pid = env.orch.create(Idea(text="prop"), actor="h", budget=Budget(tokens=50)).id
        for act in actions:
            p = env.orch.get(pid)
            before = p.stage
            try:
                if act.startswith("advance") and p.stage in FORWARD:
                    approvals = [a.id for a in env.orch.approvals(pid) if a.status == "approved"]
                    signer = None if act == "advance_unsigned" else env.signer
                    b = bundle_for(pid, p.stage, env.artifacts, signer, approvals=approvals,
                                   passed=act != "advance_failing", cost=Cost(tokens=10))
                    env.orch.advance(pid, b, "agent")
                elif act in ("approve", "reject"):
                    env.orch.decide(pid, act == "approve", actor="human:ana")
                elif act == "fail":
                    env.orch.fail(pid, "x", "agent")
                elif act == "kill":
                    env.orch.kill(pid, "human:ana")
                elif act == "rollback":
                    env.orch.rollback(pid, "x", "mlops")
                elif act == "usage":
                    env.orch.record_usage(pid, Cost(tokens=7), "agent")
            except TransitionError:
                pass
            after = env.orch.get(pid).stage
            if before in TERMINAL:
                assert after == before

        p = env.orch.get(pid)
        for t in p.history:
            assert t.to_stage in TERMINAL or FORWARD.get(t.from_stage) == t.to_stage
        reached_live = any(t.to_stage == Stage.LIVE for t in p.history)
        if reached_live:
            assert any(a.kind == "deploy_live" and a.status == "approved" for a in env.orch.approvals(pid))
        assert env.store.verify_audit_chain() == (True, None)
        env.store.close()
