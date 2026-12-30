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


def msgs_of(client, pid):
    return [e for e in client.get(f"/os/pipelines/{pid}/live", headers=H(VIEW)).json()["events"] if e["type"] == "message"]


def wait_for(fn, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        out = fn()
        if out:
            return out
        time.sleep(0.1)
    raise AssertionError("condição não aconteceu")


def test_intent_question_vs_change():
    from binary_ai_os.assistant import intent
    for q in ("qual é a URL da API?", "os testes passaram?", "como funciona o guard", "cadê os arquivos",
              "o que falta pra ir pro ar", "status"):
        assert intent(q) == "question", q
    for c in ("adiciona limite por usuário", "agora com limite de gasto por usuário", "troca o modelo para o 27b",
              "pode adicionar suporte a whatsapp?", "quero que responda em inglês também", "e agora em inglês"):
        assert intent(c) == "change", c


def test_question_is_answered_without_touching_the_flow(client):
    pid = start(client)
    # pergunta no meio do trabalho: responde e o time segue
    r = client.post(f"/os/pipelines/{pid}/messages", json={"text": "em que etapa vocês estão?"}, headers=H(OPER))
    assert r.status_code == 202 and r.json() == {"pipeline_id": pid, "iteration": False, "intent": "question"}
    live = wait(client, pid)
    assert live["next"] == []  # nenhuma iteração
    ans = wait_for(lambda: [e for e in msgs_of(client, pid) if e.get("answer")])
    assert ans[0]["role"] == "polimata" and ans[0]["text"].startswith("Agora:") and ans[0]["source"] == "estado"
    stage = client.get(f"/os/pipelines/{pid}", headers=H(VIEW)).json()["stage"]
    assert stage == "APPROVAL"  # o fluxo chegou onde chegaria sem a pergunta
    # pergunta citando um arquivo: a resposta usa o projeto de verdade
    client.post(f"/os/pipelines/{pid}/messages", json={"text": "o que tem no pipeline.json?"}, headers=H(OPER))
    ans = wait_for(lambda: [e for e in msgs_of(client, pid) if e.get("answer") and "pipeline.json" in e["text"]])
    assert ans and client.get(f"/os/pipelines/{pid}", headers=H(VIEW)).json()["stage"] == "APPROVAL"
    assert client.post(f"/os/pipelines/{pid}/messages", json={"text": "status?"}, headers=H(VIEW)).status_code == 403


def test_change_mid_cycle_is_queued_then_becomes_iteration(client):
    pid = start(client)
    wait(client, pid)  # parado em aprovação
    r = client.post(f"/os/pipelines/{pid}/messages", json={"text": "adiciona limite por usuário"}, headers=H(OPER))
    assert r.status_code == 202 and r.json() == {"pipeline_id": pid, "iteration": False, "intent": "change", "queued": 1}
    assert any("ajuste(s) na fila" in e["text"] for e in msgs_of(client, pid))
    assert client.get(f"/os/pipelines/{pid}/live", headers=H(VIEW)).json()["next"] == []
    # rejeitar a versão atual abre a iteração com o ajuste da fila, já com os arquivos
    appr = client.get(f"/os/pipelines/{pid}", headers=H(VIEW)).json()["approvals"]
    aid = next(a["id"] for a in appr if a["status"] == "pending")
    client.post(f"/os/pipelines/{pid}/reject", json={"approval_id": aid, "reason": "quero o ajuste"}, headers=H(OPER))
    nxt = wait_for(lambda: client.get(f"/os/pipelines/{pid}/live", headers=H(VIEW)).json()["next"])
    new = nxt[0]
    ev = client.get(f"/os/pipelines/{new}/live", headers=H(VIEW)).json()["events"]
    first_files = next(e for e in ev if e["type"] == "files")
    assert any(f["path"] == "app/main.py" for f in first_files["files"])
    assert "Ajuste pedido: adiciona limite por usuário" in client.get(f"/os/pipelines/{new}", headers=H(VIEW)).json()["idea"]["text"]
    wait(client, new)


def test_iteration_keeps_blueprint_and_files_even_if_text_would_reclassify(client):
    pid = start(client)
    wait(client, pid)
    client.post(f"/os/pipelines/{pid}/kill", json={"reason": "teste"}, headers=H(OPER))
    # o texto do ajuste puxaria outro app base (dados, vendas, sql, dashboard): tem que continuar o mesmo projeto
    r = client.post(f"/os/pipelines/{pid}/messages", json={"text": "adiciona dashboard de vendas com sql e métricas"},
                    headers=H(OPER)).json()
    assert r["iteration"]
    new = r["pipeline_id"]
    ev = client.get(f"/os/pipelines/{new}/live", headers=H(VIEW)).json()["events"]
    assert any(e["type"] == "files" and e["files"] for e in ev)  # arquivos na hora em que a iteração nasce
    wait(client, new)
    d = client.get(f"/os/pipelines/{new}", headers=H(VIEW)).json()
    assert d["blueprint"] == "llm_gateway"
    paths = {f["path"] for f in client.get(f"/os/pipelines/{new}/files", headers=H(VIEW)).json()}
    assert "app/main.py" in paths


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


def test_eventos_ignoram_linha_pela_metade(tmp_path):
    from binary_ai_os.live import Live
    lv = Live(tmp_path, lambda *a, **k: None)
    f = lv._file("pl_0123456789ab")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text('{"a": 1}\n{"b": "ainda escrev')
    assert lv.events("pl_0123456789ab") == [{"a": 1}]
