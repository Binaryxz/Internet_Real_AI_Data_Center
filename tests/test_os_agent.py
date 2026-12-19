"""Agente contínuo do Polímata: núcleo do laço e a rota SSE /os/agente."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from binary_ai_os import agent
from binary_ai_os.api import Settings, create_app

ADMIN, OPER, VIEW = "admin-key-0123456789", "oper-key-0123456789", "view-key-0123456789"
KEYS = f"root:admin:{ADMIN},ana:operator:{OPER},vic:viewer:{VIEW}"


def h(key):
    return {"x-api-key": key}


class FakeBrain:
    def __init__(self, reply="CONCLUÍDO: feito"):
        self.reply = reply
        self.calls = 0
        self.last_model = None

    @property
    def name(self) -> str:
        return "fake"

    def complete(self, system: str, prompt: str, max_tokens: int = 1024):
        self.calls += 1
        return (self.reply, 7)


def _app(tmp_path, brain):
    return create_app(Settings(data_dir=tmp_path / "data", api_keys=KEYS), brain=brain)


def _events(text):
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("data:"):
            d = line[5:].strip()
            if d != "[DONE]":
                out.append(json.loads(d))
    return out


# ------------------------------------------------------------------ núcleo

def test_done_marker_detection():
    assert agent._done("CONCLUÍDO: pronto")
    assert agent._done("  concluido: ok")
    assert not agent._done("ainda trabalhando")


def test_loop_runs_until_max_when_never_done():
    passos = list(agent.run_agent(lambda s, p, mt: ("trabalhando...", 5), "faça X", max_passos=3))
    assert [p["passo"] for p in passos] == [1, 2, 3]
    assert passos[-1]["ultimo"] is True and passos[-1]["concluido"] is False
    assert all(p["tokens"] == 5 for p in passos)


def test_loop_stops_when_model_marks_done():
    calls = {"n": 0}

    def complete(system, prompt, max_tokens):
        calls["n"] += 1
        return ("CONCLUÍDO: resultado" if calls["n"] == 2 else "passo parcial", 3)

    passos = list(agent.run_agent(complete, "faça X", max_passos=9))
    assert len(passos) == 2 and passos[-1]["concluido"] is True
    assert calls["n"] == 2  # parou, não gastou os 9 passos


def test_loop_feeds_transcript_forward():
    seen = []

    def complete(system, prompt, max_tokens):
        seen.append(prompt)
        return ("x", 0)

    list(agent.run_agent(complete, "obj", max_passos=3))
    assert len(seen) == 3
    assert seen[0] == "Tarefa: obj"
    assert "[passo 1]" in seen[1] and "[passo 2]" in seen[2]  # o transcrito cresce a cada volta


# ------------------------------------------------------------------ rota SSE

def test_agente_stops_when_done(tmp_path):
    brain = FakeBrain("CONCLUÍDO: feito")
    c = TestClient(_app(tmp_path, brain))
    r = c.post("/os/agente", json={"objetivo": "resolva isso", "max_passos": 5}, headers=h(OPER))
    assert r.status_code == 200
    evs = _events(r.text)
    passos = [e for e in evs if "passo" in e]
    assert len(passos) == 1 and passos[0]["concluido"] is True
    assert any(e.get("fim") for e in evs)
    assert brain.calls == 1


def test_agente_runs_max_passos_when_never_done(tmp_path):
    c = TestClient(_app(tmp_path, FakeBrain("ainda trabalhando")))
    r = c.post("/os/agente", json={"objetivo": "tarefa longa", "max_passos": 3}, headers=h(OPER))
    passos = [e for e in _events(r.text) if "passo" in e]
    assert [p["passo"] for p in passos] == [1, 2, 3] and passos[-1]["ultimo"] is True


def test_agente_requires_operator(tmp_path):
    c = TestClient(_app(tmp_path, FakeBrain()))
    assert c.post("/os/agente", json={"objetivo": "x"}).status_code == 401
    assert c.post("/os/agente", json={"objetivo": "x"}, headers=h(VIEW)).status_code == 403


def test_agente_without_brain_reports_error(tmp_path):
    c = TestClient(create_app(Settings(data_dir=tmp_path / "data", api_keys=KEYS)))
    r = c.post("/os/agente", json={"objetivo": "x"}, headers=h(OPER))
    assert r.status_code == 200
    evs = _events(r.text)
    assert evs and evs[0].get("erro")
