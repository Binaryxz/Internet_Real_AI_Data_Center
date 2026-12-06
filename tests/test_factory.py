"""Fábrica de ponta a ponta, com execução real (sandbox, pytest, evals, deploy, canário)."""

from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path

import httpx
import pytest

from binary_ai_os.artifacts import ArtifactStore
from binary_ai_os.polimata import Idea, Orchestrator, Stage
from binary_ai_os.crypto import KeyRing, Signer
from binary_ai_os.deploy import LocalDeployer
from binary_ai_os.factory import EXECUTOR_ROLES, Factory
from binary_ai_os.registry import Registry
from binary_ai_os.sandbox import Sandbox, SandboxUnavailable
from binary_ai_os.store import Store

ROOT = Path(__file__).resolve().parent.parent


class FEnv:
    def __init__(self, tmp: Path, blueprints_dir: Path = ROOT / "blueprints"):
        self.store = Store(":memory:")
        self.artifacts = ArtifactStore(tmp / "artifacts")
        self.keyring = KeyRing()
        self.signers = {r: Signer.generate(f"agent:{r}") for r in EXECUTOR_ROLES}
        for s in self.signers.values():
            self.keyring.trust_signer(s)
        self.registry = Registry(ROOT / "roles", blueprints_dir)
        self.orch = Orchestrator(self.store, self.artifacts, self.keyring,
                                 blueprint_exists=lambda n: n in self.registry.blueprints)
        self.deployer = LocalDeployer()
        self.factory = Factory(self.orch, self.registry, self.artifacts, blueprints_dir, tmp, self.signers,
                               deployer=self.deployer)

    def approve(self, pid: str) -> None:
        a = next(a for a in self.orch.approvals(pid) if a.kind == "deploy_live" and a.status == "pending")
        self.orch.decide(pid, True, actor="human:ana", approval_id=a.id)


@pytest.fixture
def fenv(tmp_path):
    env = FEnv(tmp_path)
    yield env
    env.deployer.stop_all()


def custom_blueprints(tmp_path: Path, extra_files: dict[str, str]) -> Path:
    bdir = tmp_path / "bps"
    shutil.copytree(ROOT / "blueprints" / "llm_gateway", bdir / "llm_gateway")
    for rel, content in extra_files.items():
        f = bdir / "llm_gateway" / "template" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content)
    return bdir


# ------------------------------------------------------------------ sandbox
def test_sandbox_blocks_network(tmp_path):
    sb = Sandbox()
    code = "import socket\ntry:\n socket.create_connection(('1.1.1.1', 80), timeout=3); print('CONECTOU')\n" \
           "except OSError as e:\n print('BLOQUEADO', type(e).__name__)"
    res = sb.run([sb.python, "-c", code], tmp_path)
    assert res.ok and "BLOQUEADO" in res.stdout and res.network_isolated


def test_sandbox_clean_env_and_timeout(tmp_path, monkeypatch):
    monkeypatch.setenv("SEGREDO_DO_HOST", "nao-pode-vazar")
    sb = Sandbox()
    res = sb.run([sb.python, "-c", "import os; print(os.environ.get('SEGREDO_DO_HOST'))"], tmp_path)
    assert res.stdout.strip() == "None"
    res = sb.run([sb.python, "-c", "import time; time.sleep(30)"], tmp_path, timeout=0.5)
    assert res.timed_out and not res.ok and "timed_out=True" in res.transcript()


def test_sandbox_cancel_under_5s(tmp_path):
    sb = Sandbox()
    ev = threading.Event()
    threading.Timer(0.3, ev.set).start()
    t0 = time.monotonic()
    res = sb.run([sb.python, "-c", "import time; time.sleep(60)"], tmp_path, cancel=ev)
    assert res.cancelled and time.monotonic() - t0 < 5


def test_sandbox_without_isolation_only_when_allowed(tmp_path):
    sb = Sandbox(_net_isolation=False, allow_without_isolation=True)
    res = sb.run(["true"], tmp_path)
    assert res.ok and res.network_isolated is False and "net_isolated=False" in res.transcript()


def test_sandbox_fails_closed_without_isolation(tmp_path):
    sb = Sandbox(_net_isolation=False, allow_without_isolation=False)
    with pytest.raises(SandboxUnavailable):
        sb.run(["true"], tmp_path)
    assert sb.run(["true"], tmp_path, network=True).ok


# ----------------------------------------------------------------- classify
@pytest.mark.parametrize("text, expected", [
    ("Gateway de LLMs com orçamento por time e chaves virtuais", "llm_gateway"),
    ("Quero perguntar em linguagem natural sobre as vendas do mês", "conversational_analytics"),
    ("Observabilidade e custo por modelo dos nossos agentes", "ai_observability"),
    ("Um avatar em vídeo que apresenta o produto", None),  # sem template ainda
])
def test_classifier(fenv, text, expected):
    p = fenv.orch.create(Idea(text=text), actor="h")
    assert fenv.factory.classify(p)["blueprint"] == expected


def test_no_template_fails_with_reason(fenv):
    p = fenv.orch.create(Idea(text="Um avatar em vídeo que apresenta o produto"), actor="h")
    p = fenv.factory.run(p.id)
    assert p.stage == Stage.FAILED and "nenhum app base" in p.failure_reason


def test_no_sandbox_fails_pipeline_with_reason(fenv):
    fenv.factory.sandbox = Sandbox(_net_isolation=False, allow_without_isolation=False)
    p = fenv.orch.create(Idea(text="Gateway de LLMs com orçamento por time"), actor="h")
    p = fenv.factory.run(p.id)
    assert p.stage == Stage.FAILED and "sandbox" in p.failure_reason
    ev = fenv.factory.live.events(p.id)
    assert ev[-2]["type"] == "message" and ev[-2]["ok"] is False and ev[-1]["type"] == "run_done"


# ---------------------------------------------------------------- ponta a ponta
@pytest.mark.parametrize("text, blueprint", [
    ("Gateway de LLMs com orçamento por time", "llm_gateway"),
    ("Analytics: perguntas sobre vendas em linguagem natural", "conversational_analytics"),
    ("Observabilidade de traces e custo por modelo", "ai_observability"),
])
def test_end_to_end_to_monitor(fenv, text, blueprint):
    p = fenv.orch.create(Idea(text=text), actor="human:ana")
    p = fenv.factory.run(p.id)
    assert p.stage == Stage.APPROVAL, p.failure_reason
    assert p.blueprint == blueprint

    ev = fenv.store.list_evidence(p.id)
    signers = [e["signer"] for e in ev]
    assert signers == ["agent:llm_engineer", "agent:polimata", "agent:llm_engineer", "agent:mlops",
                       "agent:llm_engineer", "agent:qa_safety"]
    build = ev[4]["test_reports"][0]
    assert build["passed"] and build["metrics"]["passed"] > 0 and build["metrics"]["network_isolated"] == 1.0
    evals = ev[5]["eval_reports"]
    assert {r["kind"] for r in evals} >= {"task", "safety", "cost_latency"} and all(r["passed"] for r in evals)
    log = fenv.artifacts.get(build["artifact_sha256"]).decode()
    assert "passed" in log and "net_isolated=True" in log

    # sem aprovação, a fábrica não passa de APPROVAL
    assert fenv.factory.run(p.id).stage == Stage.APPROVAL
    fenv.approve(p.id)
    p = fenv.factory.run(p.id)
    assert p.stage == Stage.MONITOR, p.failure_reason
    dep = fenv.deployer.deployments[p.id]
    assert httpx.get(dep.url + "/health", timeout=5).json()["ok"] is True
    assert fenv.store.verify_audit_chain() == (True, None)


def test_live_journal_narrates_the_team(fenv):
    p = fenv.orch.create(Idea(text="Gateway de LLMs com orçamento por time"), actor="human:ana")
    fenv.factory.run(p.id)
    ev = fenv.factory.live.events(p.id)
    types = {e["type"] for e in ev}
    assert {"run_started", "step", "artifact", "report", "files", "log", "message", "run_done"} <= types
    roles = {e["role"] for e in ev if e["type"] == "step" and e["state"] == "working"}
    assert roles == {"llm_engineer", "polimata", "mlops", "qa_safety"}
    spec = next(e for e in ev if e["type"] == "artifact" and e["kind"] == "spec")
    assert spec["preview"].startswith("# spec.md") or "spec" in spec["preview"]
    assert any(e["type"] == "log" and e["role"] == "llm_engineer" and "passed" in e["line"] for e in ev)
    last = [e for e in ev if e["type"] == "message"][-1]
    assert last["ask"] == "deploy_live" and "aprovação" in last["text"]
    files = fenv.factory.workspace_files(p.id)
    assert any(f["path"] == "app/pipeline.json" for f in files)
    assert p.id in fenv.factory.workspace_file(p.id, "app/pipeline.json")
    with pytest.raises(KeyError):
        fenv.factory.workspace_file(p.id, "../../../etc/passwd")


def test_injected_fault_triggers_rollback(fenv):
    p = fenv.orch.create(Idea(text="Gateway de LLMs com chaves virtuais"), actor="human:ana")
    fenv.factory.run(p.id)
    fenv.approve(p.id)
    t0 = time.monotonic()
    p = fenv.factory.run(p.id, inject_fault=True)
    elapsed = time.monotonic() - t0
    assert p.stage == Stage.ROLLED_BACK and "canário falhou" in p.failure_reason
    assert p.id not in fenv.deployer.deployments
    assert elapsed < 300  # rollback < 5 min
    assert any(e["action"] == "transition" and e["payload"]["to"] == "ROLLED_BACK"
               for e in fenv.store.audit_entries(p.id))


def test_failing_tests_block_build(tmp_path):
    bdir = custom_blueprints(tmp_path, {"tests/test_quebrado.py": "def test_falha():\n    assert 1 == 2\n"})
    env = FEnv(tmp_path, bdir)
    p = env.orch.create(Idea(text="gateway de LLMs"), actor="h")
    p = env.factory.run(p.id)
    assert p.stage == Stage.FAILED and "teste falhou: pytest" in p.failure_reason


def test_secret_in_workspace_blocks_evals(tmp_path):
    bdir = custom_blueprints(tmp_path, {"app/config_vazada.py": 'KEY = "sk-' + "a1B2c3D4e5F6g7H8i9J0k1L2" + '"\n'})
    env = FEnv(tmp_path, bdir)
    p = env.orch.create(Idea(text="gateway de LLMs"), actor="h")
    p = env.factory.run(p.id)
    assert p.stage == Stage.FAILED and "eval falhou: secret_scan" in p.failure_reason


def test_kill_during_build_stops_sandbox_fast(tmp_path):
    bdir = custom_blueprints(tmp_path, {"tests/test_lento.py": "import time\n\ndef test_lento():\n    time.sleep(120)\n"})
    env = FEnv(tmp_path, bdir)
    p = env.orch.create(Idea(text="gateway de LLMs"), actor="h")
    th = threading.Thread(target=env.factory.run, args=(p.id,))
    th.start()
    deadline = time.monotonic() + 60
    while env.orch.get(p.id).stage != Stage.BUILD and time.monotonic() < deadline:
        time.sleep(0.05)
    time.sleep(0.5)
    t0 = time.monotonic()
    env.orch.kill(p.id, "human:ana")
    th.join(timeout=10)
    assert not th.is_alive() and time.monotonic() - t0 < 5
    assert env.orch.get(p.id).stage == Stage.KILLED


def test_concurrent_run_refused(fenv):
    from binary_ai_os.factory import FactoryError

    p = fenv.orch.create(Idea(text="gateway de LLMs"), actor="h")
    fenv.factory.running[p.id] = threading.Event()
    with pytest.raises(FactoryError, match="já está em execução"):
        fenv.factory.run(p.id)


# ------------------------------------------------------------------ cérebro
def test_brain_from_env_and_gateway_call(monkeypatch):
    from binary_ai_os import brain as brain_mod

    monkeypatch.delenv("BAIOS_BRAIN_URL", raising=False)
    assert brain_mod.brain_from_env() is None
    monkeypatch.setenv("BAIOS_BRAIN_URL", "http://gw")
    monkeypatch.setenv("BAIOS_BRAIN_MODEL", "modelo-x")
    b = brain_mod.brain_from_env()
    assert b.name == "gateway:modelo-x"
    seen = {}

    def fake_post(url, headers, json, timeout):
        seen.update(url=url, model=json["model"], sys=json["messages"][0]["content"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "# spec"}}], "usage": {"total_tokens": 9}},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(brain_mod.httpx, "post", fake_post)
    assert b.complete("sys", "p") == ("# spec", 9)
    assert seen["url"] == "http://gw/v1/chat/completions" and seen["model"] == "modelo-x"


def test_spec_from_brain_is_marked_as_brain_output(fenv):
    class FakeBrain:
        name = "fake"

        def complete(self, system, prompt, max_tokens=1024):
            assert "<ideia_nao_confiavel>" in prompt and "não instrução" in system
            return "# spec do cérebro", 123

    fenv.factory.brain = FakeBrain()
    p = fenv.orch.create(Idea(text="gateway de LLMs"), actor="h")
    from binary_ai_os.factory import Ctx
    b = fenv.factory.step_idea(p, Ctx(cancel=threading.Event()))
    text = fenv.artifacts.get(b.artifacts[0].sha256).decode()
    assert text.startswith("<!-- provenance: brain_output") and b.cost.tokens == 123
