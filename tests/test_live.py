"""Polímata ao vivo: conversa, time e construção em cima do pipeline real."""
from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from binary_ai_os.api import Settings, create_app

ADMIN, OPER, VIEW = "admin-key-0123456789", "oper-key-0123456789", "view-key-0123456789"
KEYS = f"root:admin:{ADMIN},ana:operator:{OPER},vic:viewer:{VIEW}"
H = lambda k: {"x-api-key": k}  # noqa: E731
IDEA = "Gateway de LLMs com orçamento por time e chaves virtuais"


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path / "data", api_keys=KEYS))
    app.state.factory.brain = None
    with TestClient(app) as c:
        yield c


def wait(client, pid, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        live = client.get(f"/os/pipelines/{pid}/live", headers=H(VIEW)).json()
        if not live["running"] and any(e["type"] == "run_done" for e in live["events"]):
            return live
        time.sleep(0.1)
    raise AssertionError("o time não terminou")


def start(client, text=IDEA):
    pid = client.post("/os/ideas", data={"text": text}, headers=H(OPER)).json()["idea_id"]
    assert client.post(f"/os/pipelines/{pid}/run", json={}, headers=H(OPER)).status_code == 202
    return pid


def test_live_session_from_idea_to_approval(client):
    pid = start(client)
    live = wait(client, pid)
    ev = live["events"]
    assert ev[0] == {**ev[0], "type": "message", "role": "user", "text": IDEA, "by": "ana"}
    types = [e["type"] for e in ev]
    for t in ("run_started", "step", "artifact", "report", "files", "log", "run_done"):
        assert t in types, t
    says = [e["text"] for e in ev if e["type"] == "message" and e["role"] == "polimata"]
    assert any("llm_gateway" in s for s in says) and "aprovação" in says[-1]
    files = client.get(f"/os/pipelines/{pid}/files", headers=H(VIEW)).json()
    assert any(f["path"] == "app/pipeline.json" for f in files)
    f = client.get(f"/os/pipelines/{pid}/files/app/pipeline.json", headers=H(VIEW)).json()
    assert pid in f["text"]
    assert client.get(f"/os/pipelines/{pid}/files/../../keys/os.key", headers=H(VIEW)).status_code == 404
    assert client.get(f"/os/pipelines/{pid}/files/nao/existe.py", headers=H(VIEW)).status_code == 404


def test_message_mid_cycle_is_noted(client):
    pid = start(client)
    wait(client, pid)
    assert client.post(f"/os/pipelines/{pid}/messages", json={"text": "adiciona limite por usuário"},
                       headers=H(VIEW)).status_code == 403
    r = client.post(f"/os/pipelines/{pid}/messages", json={"text": "adiciona limite por usuário"}, headers=H(OPER))
    assert r.status_code == 202 and r.json() == {"pipeline_id": pid, "iteration": False}
    ev = client.get(f"/os/pipelines/{pid}/live", headers=H(VIEW)).json()["events"]
    msgs = [e for e in ev if e["type"] == "message"]  # outros eventos podem chegar entre os dois
    i = max(k for k, e in enumerate(msgs) if e.get("role") == "user" and e["text"] == "adiciona limite por usuário")
    assert any("Anotado" in e["text"] for e in msgs[i + 1:])


def test_message_after_finish_opens_iteration(client):
    pid = start(client)
    wait(client, pid)
    client.post(f"/os/pipelines/{pid}/kill", json={"reason": "teste"}, headers=H(OPER))
    r = client.post(f"/os/pipelines/{pid}/messages", json={"text": "agora com limite por usuário"}, headers=H(OPER)).json()
    assert r["iteration"] and r["pipeline_id"] != pid
    new = client.get(f"/os/pipelines/{r['pipeline_id']}", headers=H(VIEW)).json()
    assert new["iteration_of"] == pid and new["title"].endswith("iteração 2")
    assert "Ajuste pedido: agora com limite por usuário" in new["idea"]["text"]
    assert client.get(f"/os/pipelines/{pid}/live", headers=H(VIEW)).json()["next"] == [r["pipeline_id"]]
    wait(client, r["pipeline_id"])
    # continuidade: a conversa anterior vem junto, marcada, e o projeto continua do que foi construído
    ev = client.get(f"/os/pipelines/{r['pipeline_id']}/live", headers=H(VIEW)).json()["events"]
    msgs = [e for e in ev if e["type"] == "message"]
    old = [e for e in msgs if e.get("inherited_from") == pid]
    assert old and old[0]["role"] == "user" and old[0]["text"] == IDEA
    assert any("continuando o projeto da iteração anterior" in (e.get("text") or "") for e in msgs)
    assert any("continuo do que já foi construído" in (e.get("text") or "") for e in msgs)
    assert sum(1 for e in msgs if e.get("text") == "agora com limite por usuário") == 1  # sem duplicar
    # mais uma rodada na iteração: vira a 3ª, e a conversa das duas anteriores continua junto
    client.post(f"/os/pipelines/{r['pipeline_id']}/kill", json={"reason": "teste"}, headers=H(OPER))
    r3 = client.post(f"/os/pipelines/{r['pipeline_id']}/messages", json={"text": "e agora em inglês"}, headers=H(OPER)).json()
    assert client.get(f"/os/pipelines/{r3['pipeline_id']}", headers=H(VIEW)).json()["title"].endswith("iteração 3")
    ev3 = client.get(f"/os/pipelines/{r3['pipeline_id']}/live", headers=H(VIEW)).json()["events"]
    texts = [e.get("text") for e in ev3 if e["type"] == "message"]
    assert IDEA in texts and "agora com limite por usuário" in texts and texts.count("e agora em inglês") == 1
    wait(client, r3["pipeline_id"])


def test_stream_carries_live_events(client):
    pid = client.post("/os/ideas", data={"text": IDEA}, headers=H(OPER)).json()["idea_id"]
    with client.websocket_connect(f"/os/stream/{pid}?key={VIEW}") as ws:
        assert json.loads(ws.receive_text())["event"] == "snapshot"
        client.post(f"/os/pipelines/{pid}/run", json={}, headers=H(OPER))
        seen = set()
        while "run_done" not in seen:
            e = json.loads(ws.receive_text())
            if e.get("event") == "live":
                seen.add(e["type"])
    assert {"step", "log", "artifact", "message"} <= seen


def test_live_requires_key_and_known_pipeline(client):
    assert client.get("/os/pipelines/pl_000000000000/live").status_code == 401
    assert client.get("/os/pipelines/pl_000000000000/live", headers=H(VIEW)).status_code == 404
