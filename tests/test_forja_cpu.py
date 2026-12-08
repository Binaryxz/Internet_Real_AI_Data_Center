"""Forja em CPU: etapas, portões e registro, com professor e treinador de teste."""
from __future__ import annotations

import hashlib
import json
import sys
import textwrap
from pathlib import Path

import pytest

from binary_ai_os.forja_cpu import CpuForja, Runtime, redact

FAKE_TRAINER = textwrap.dedent("""\
    import json, sys, pathlib
    job = pathlib.Path(sys.argv[1]); r = json.loads((job / "recipe.json").read_text())
    after = float(__import__("os").environ.get("FAKE_AFTER", "0.6"))
    def e(**d): print(json.dumps(d), flush=True)
    print("aviso qualquer do transformers")
    e(stage="load", base=r["base"]); e(stage="eval_before", done=True, rouge_l=0.2)
    for i in range(1, 4): e(stage="train", step=i, steps=3, epoch=1, loss=1.0 / i)
    e(stage="eval_after", done=True, rouge_l=after)
    out = job / "out"; out.mkdir(exist_ok=True); g = out / (r["name"] + ".gguf"); g.write_bytes(b"GGUF-teste")
    e(stage="done", before={"rouge_l": 0.2}, after={"rouge_l": after}, gguf=str(g))
""")


def teacher(system, prompt):
    if "perguntas" in prompt:
        return "\n".join(f"{i}. Como fica a venda do produto {i} no mês?" for i in range(1, 30))
    return f"Resposta do professor para: {prompt}"


@pytest.fixture
def forja(tmp_path, monkeypatch):
    t = tmp_path / "trainer.py"
    t.write_text(FAKE_TRAINER)
    events, says = [], []
    f = CpuForja(tmp_path / "data", teacher, Runtime(tmp_path, python=sys.executable, convert=""),
                 live=lambda pid, typ, **d: events.append((pid, typ, d)),
                 say=lambda pid, text, **x: says.append((pid, text, x)), trainer=t)
    f.events, f.says = events, says
    return f


def test_full_job_registers_model(forja):
    sources = [{"name": "ana/vendas/vendas.jsonl", "source": "kaggle", "ref": "ana/vendas", "license": "CC0",
                "commercial": True, "weight": 1.0}]
    j = forja.submit_recipe({"name": "Vendas Mês", "topic": "IA que responde sobre vendas do mês", "n": 10,
                             "data_sources": sources}, pipeline_id="pl_0123456789ab", wait=True)
    job = forja.get(j.id)
    assert job.status == "succeeded", job.message
    assert all(v == "feito" for v in job.stages.values())
    assert job.data["examples"] == 10 and job.data["train"] + job.data["eval"] == 10
    assert job.metrics == {"metric": "rouge_l", "before": 0.2, "after": 0.6, "gain": 0.4, "min_gain": 0.0}
    reg = forja.registry()
    assert reg[0]["id"] == "ia-vendas-mes" and len(reg[0]["sha256"]) == 64 and reg[0]["file"].endswith(".gguf")
    # instruções e origem dos dados vão no registro, que o Abliterated lê
    assert reg[0]["system"] and reg[0]["data_sources"] == sources
    code = job.data["claim_code"]  # código de posse para o Abliterated: só o hash fica no registro
    assert code.startswith("bxc_") and code not in json.dumps(reg)
    assert reg[0]["claim_sha256"] == hashlib.sha256(code.encode()).hexdigest()
    rows = [json.loads(x) for x in (forja.job_dir(job) / "train.jsonl").read_text().splitlines()]
    assert all(r["response"].startswith("Resposta do professor") and r["provenance"] == "teacher_output" for r in rows)
    stages = [(d["stage"], d["state"]) for _, t, d in forja.events if t == "forja" and "state" in d]
    assert ("ensinar", "trabalhando") in stages and ("registrar", "feito") in stages
    assert any("passo 3/3" in d.get("line", "") for _, t, d in forja.events if t == "log")
    assert "Forja concluída" in forja.says[-1][1]
    assert forja.engine_status()["connected"] and forja.engine_status()["registry"][0]["id"] == "ia-vendas-mes"


def test_gate_blocks_when_student_does_not_improve(forja, monkeypatch):
    monkeypatch.setenv("FAKE_AFTER", "0.1")
    j = forja.submit_recipe({"name": "x", "topic": "y", "n": 6}, wait=True)
    job = forja.get(j.id)
    assert job.status == "failed" and job.stage == "provar" and "não melhorou" in job.message
    assert forja.registry() == []


def test_no_teacher_fails_with_reason(tmp_path):
    f = CpuForja(tmp_path, None, Runtime(tmp_path, python=sys.executable, convert=""))
    job = f.get(f.submit_recipe({"topic": "algo", "n": 6}, wait=True).id)
    assert job.status == "failed" and job.stage == "dados" and "professor indisponível" in job.message
    assert not f.engine_status()["layers"]["data_training"]["connected"]


def test_customer_examples_are_cleaned(forja):
    ex = [{"prompt": "Meu e-mail é ana@x.com, e o CPF 123.456.789-09?", "response": "Anotado."},
          {"prompt": "meu e-mail é ana@x.com, e o cpf 123.456.789-09?", "response": "dup"},
          {"prompt": "Ligue (11) 91234-5678", "response": ""}, {"prompt": "Pergunta 3?", "response": "r"},
          {"prompt": "Pergunta 4?", "response": "r"}, {"prompt": "Pergunta 5?", "response": "r"}]
    job = forja.get(forja.submit_recipe({"name": "c", "examples": ex, "n": 0}, wait=True).id)
    assert job.status == "succeeded", job.message
    assert job.data["examples"] == 5 and job.data["pii_removed"] == 3
    text = (forja.job_dir(job) / "dados.jsonl").read_text()
    assert "ana@x.com" not in text and "[cpf]" in text and "[telefone]" in text


def test_redact():
    assert redact("fale com joao@empresa.com.br ou 11 98765-4321") == ("fale com [email] ou [telefone]", 2)


def test_jobs_survive_restart(forja, tmp_path):
    j = forja.submit_recipe({"name": "z", "topic": "t", "n": 5}, wait=True)
    again = CpuForja(tmp_path / "data", teacher, Runtime(tmp_path, python=sys.executable, convert=""))
    assert again.get(j.id).status == "succeeded"


def test_trainer_rouge_l():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "binary_ai_os"))
    from forja_train import rouge_l
    assert rouge_l("a b c d", "a b c d") == 1.0 and rouge_l("a b", "c d") == 0.0
    assert 0 < rouge_l("o gato subiu no telhado", "o gato desceu do telhado") < 1


def test_api_forja_endpoints(tmp_path):
    import time

    from fastapi.testclient import TestClient

    from binary_ai_os.api import Settings, create_app

    t = tmp_path / "trainer.py"
    t.write_text(FAKE_TRAINER)
    keys = "root:admin:admin-key-0123456789,ana:operator:oper-key-0123456789,vic:viewer:view-key-0123456789"
    holder = {}
    f = CpuForja(tmp_path / "data", teacher, Runtime(tmp_path, python=sys.executable, convert=""), trainer=t,
                 live=lambda *a, **k: holder["app"].state.factory.live.emit(*a, **k),
                 say=lambda *a, **k: holder["app"].state.factory.live.say(*a, **k))
    app = create_app(Settings(data_dir=tmp_path / "data", api_keys=keys), forja=f)
    holder["app"] = app
    app.state.factory.brain = None
    H = lambda k: {"x-api-key": k}  # noqa: E731
    with TestClient(app) as c:
        pid = c.post("/os/ideas", data={"text": "IA que responde dúvidas de clientes de uma cafeteria"},
                     headers=H("oper-key-0123456789")).json()["idea_id"]
        assert c.post("/os/forja/jobs", json={"pipeline_id": pid}, headers=H("view-key-0123456789")).status_code == 403
        assert c.post("/os/forja/jobs", json={}, headers=H("oper-key-0123456789")).status_code == 422
        r = c.post("/os/forja/jobs", json={"pipeline_id": pid, "n": 6}, headers=H("oper-key-0123456789"))
        assert r.status_code == 202
        jid = r.json()["job_id"]
        t0 = time.time()
        while c.get(f"/os/forja/jobs/{jid}", headers=H("view-key-0123456789")).json()["status"] in ("queued", "running"):
            assert time.time() - t0 < 60
            time.sleep(0.1)
        j = c.get(f"/os/forja/jobs/{jid}", headers=H("view-key-0123456789")).json()
        assert j["status"] == "succeeded" and j["recipe"]["topic"].startswith("IA que responde") and j["log"]
        assert c.get("/os/forja/jobs", headers=H("view-key-0123456789")).json()[0]["id"] == jid
        assert c.get("/os/forja/jobs/fj_nada", headers=H("view-key-0123456789")).status_code == 404
        ev = c.get(f"/os/pipelines/{pid}/live", headers=H("view-key-0123456789")).json()["events"]
        assert any(e["type"] == "forja" and e.get("stage") == "registrar" and e.get("state") == "feito" for e in ev)
        assert any(e["type"] == "message" and "Forja concluída" in e.get("text", "") for e in ev)
        assert c.get("/os/engine", headers=H("view-key-0123456789")).json()["kind"] == "cpu"
        assert any(a["action"] == "forja.submit" for a in c.get("/os/audit", headers=H("admin-key-0123456789")).json())


def test_api_without_cpu_forja_says_so(tmp_path):
    from fastapi.testclient import TestClient

    from binary_ai_os.api import Settings, create_app
    app = create_app(Settings(data_dir=tmp_path, api_keys="root:admin:admin-key-0123456789"))
    with TestClient(app) as c:
        r = c.get("/os/forja/jobs", headers={"x-api-key": "admin-key-0123456789"})
        assert r.status_code == 409 and "BAIOS_FORJA=cpu" in r.text


def test_owner_documents_become_grounded_examples(forja):
    seen = []

    def grounded(system, prompt):
        seen.append(system)
        if "trecho responde" in prompt:
            return "Qual o prazo de troca?\nPreciso de nota fiscal para trocar?"
        return "30 dias, com nota fiscal." if "<trecho>" in system else "sem trecho"

    docs = [{"text": f"Loja {i}: aceita trocas em até 30 dias com nota fiscal. Fale com joao@exemplo.com."} for i in range(3)]
    n = iter(range(100))
    grounded_q = grounded

    def grounded(system, prompt):  # noqa: F811 — perguntas diferentes por trecho
        out = grounded_q(system, prompt)
        return out.replace("?", f" {next(n)}?") if "trecho responde" in prompt else out

    forja.teacher = grounded
    j = forja.submit_recipe({"name": "Trocas", "examples": [{"prompt": "Vocês entregam?", "response": "Sim, em 2 dias."}],
                             "documents": docs, "n": 4}, pipeline_id="pl_0123456789ab", wait=True)
    job = forja.get(j.id)
    assert job.status == "succeeded", job.message
    assert job.data["documents"] == 3 and job.data["from_owner"] == 1
    rows = [json.loads(x) for d in ("train.jsonl", "eval.jsonl") for x in (forja.job_dir(job) / d).read_text().splitlines()]
    assert {r["response"] for r in rows} == {"30 dias, com nota fiscal.", "Sim, em 2 dias."}
    assert all("context" not in r for r in rows)  # o trecho guia o professor, não vai para o treino
    assert seen and not any("joao@exemplo.com" in s for s in seen)  # dado pessoal não chega ao professor
    assert forja.registry()[0]["pipeline_id"] == "pl_0123456789ab"
