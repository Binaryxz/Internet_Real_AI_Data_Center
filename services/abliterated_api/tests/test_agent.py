"""Agente contínuo: núcleo do laço e o endpoint SSE /v1/agente."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import agent
from app.main import create_app

ROOT = Path(__file__).resolve().parent.parent
ADMIN = "admin-segredo-0123456789"
ADMIN_SHA = hashlib.sha256(ADMIN.encode()).hexdigest()
A = {"x-admin-key": ADMIN}
MODEL = "qwen3.6-binary-35b-a3b"


# ------------------------------------------------------------------ núcleo

def test_done_marker_detection():
    assert agent._done("CONCLUÍDO: pronto")
    assert agent._done("  concluído: ok")
    assert not agent._done("ainda trabalhando")


def test_loop_runs_until_max_when_never_done():
    passos = list(agent.run_agent(lambda m: ("trabalhando...", 0.001), "faça X", max_passos=3))
    assert [p["passo"] for p in passos] == [1, 2, 3]
    assert passos[-1]["ultimo"] is True and passos[-1]["concluido"] is False
    assert all(p["custo_usd"] == 0.001 for p in passos)


def test_loop_stops_when_model_marks_done():
    calls = {"n": 0}

    def chat(msgs):
        calls["n"] += 1
        return ("CONCLUÍDO: resultado" if calls["n"] == 2 else "passo parcial", 0.002)

    passos = list(agent.run_agent(chat, "faça X", max_passos=9))
    assert len(passos) == 2 and passos[-1]["concluido"] is True
    assert calls["n"] == 2  # parou, não gastou os 9 passos


def test_loop_feeds_transcript_forward():
    seen = []

    def chat(msgs):
        seen.append(len(msgs))
        return ("x", 0.0)

    list(agent.run_agent(chat, "obj", max_passos=3))
    assert seen == [2, 4, 6]  # system+user, depois +assistant+user a cada volta


# ------------------------------------------------------------------ endpoint SSE

class Upstream:
    def __init__(self, reply="CONCLUÍDO: feito"):
        self.reply = reply

    def __call__(self, request):
        return httpx.Response(200, json={
            "id": "x", "object": "chat.completion", "model": "m",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": self.reply}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 200, "total_tokens": 300}})


def _client(tmp_path, reply):
    app = create_app(data_dir=tmp_path, models_file=ROOT / "models.yaml", upstream_url="http://ollama:11434/v1",
                     upstream_key="tok-up", admin_key_sha256=ADMIN_SHA, transport=httpx.MockTransport(Upstream(reply)))
    return TestClient(app)


def _key(c, usd=10.0):
    r = c.post("/admin/keys", json={"name": "cliente", "credits_usd": usd}, headers=A)
    assert r.status_code == 201, r.text
    return {"authorization": f"Bearer {r.json()['key']}"}


def _events(text):
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("data:"):
            d = line[5:].strip()
            if d != "[DONE]":
                out.append(json.loads(d))
    return out


def test_agente_stops_when_done_and_charges(tmp_path):
    c = _client(tmp_path, "CONCLUÍDO: feito")
    auth = _key(c, usd=10)
    r = c.post("/v1/agente", headers=auth, json={"objetivo": "resolva isso", "model": MODEL, "max_passos": 5})
    assert r.status_code == 200
    evs = _events(r.text)
    passos = [e for e in evs if "passo" in e]
    assert len(passos) == 1 and passos[0]["concluido"] is True
    assert any(e.get("fim") for e in evs)
    # cobrou um passo (100*0,30 + 200*0,90 = 0,00021)
    assert c.get("/v1/balance", headers=auth).json()["balance_usd"] == pytest.approx(10 - 0.00021)


def test_agente_runs_max_passos_when_never_done(tmp_path):
    c = _client(tmp_path, "ainda trabalhando")
    auth = _key(c, usd=10)
    r = c.post("/v1/agente", headers=auth, json={"objetivo": "tarefa longa", "model": MODEL, "max_passos": 3})
    passos = [e for e in _events(r.text) if "passo" in e]
    assert [p["passo"] for p in passos] == [1, 2, 3] and passos[-1]["ultimo"] is True


def test_agente_requires_key(tmp_path):
    c = _client(tmp_path, "x")
    assert c.post("/v1/agente", json={"objetivo": "x"}).status_code == 401
