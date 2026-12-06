"""Polímata Studio: construir conversando, com time e prévia ao vivo."""
from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from binary_ai_os.api import Settings, create_app
from binary_ai_os.studio import Studio, demo_interpret, demo_render, qa_checks, validate_files, StudioError

ADMIN, OPER, VIEW = "admin-key-0123456789", "oper-key-0123456789", "view-key-0123456789"
KEYS = f"root:admin:{ADMIN},ana:operator:{OPER},vic:viewer:{VIEW}"
H = lambda k: {"x-api-key": k}  # noqa: E731


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path / "data", api_keys=KEYS, studio_pace=0))
    app.state.studio.brain = None  # testes não dependem de modelo configurado no ambiente
    return TestClient(app)


def wait(client, sid, timeout=10):
    t0 = time.time()
    while time.time() - t0 < timeout:
        p = client.get(f"/os/studio/{sid}", headers=H(VIEW)).json()
        if not p["running"]:
            return p
        time.sleep(0.05)
    raise AssertionError("o time não terminou")


def create(client, prompt='Um app de agendamento para barbearia chamado "Navalha" em azul'):
    r = client.post("/os/studio", json={"prompt": prompt}, headers=H(OPER))
    assert r.status_code == 201, r.text
    return wait(client, r.json()["id"])


def test_demo_interpret_understands_kind_name_color_sections():
    s, did, missed = demo_interpret('loja chamada "Brasa" em laranja, tema escuro, com preços e FAQ', None)
    assert (s["kind"], s["name"], s["dark"]) == ("loja", "Brasa", True)
    assert s["sections"] == ["precos", "faq"] and not missed
    s2, did2, _ = demo_interpret("remove o faq e muda para verde", s)
    assert s2["sections"] == ["precos"] and "cor principal: verde" in did2
    _, did3, missed3 = demo_interpret("faz uma integração com o SAP", s2)
    assert not did3 and missed3


def test_demo_render_passes_qa():
    for kind in ("tarefas", "agendamento", "loja", "landing"):
        s, _, _ = demo_interpret(f"um app de {kind}", None)
        s["kind"], s["sections"] = kind, ["precos", "depoimentos", "faq", "contato", "equipe"]
        files = demo_render(s)
        assert all(c["ok"] for c in qa_checks(files)), (kind, qa_checks(files))


def test_qa_catches_problems():
    bad = {"index.html": '<html><head><script src="https://cdn.x/y.js"></script></head><body>'
                         '<link href="falta.css" rel="stylesheet"><p>sk-' + "a" * 30 + "</p></body></html>"}
    res = {c["name"]: c["ok"] for c in qa_checks(bad)}
    assert not res["sem recursos externos"] and not res["arquivos referenciados existem"]
    assert not res["sem segredos no código"]


def test_validate_files_rejects_paths():
    with pytest.raises(StudioError):
        validate_files({"../x.html": "<html></html>"})
    with pytest.raises(StudioError):
        validate_files({"app.py": "print()"})
    with pytest.raises(StudioError):
        validate_files({"styles.css": "a{}"})  # sem index.html


def test_create_builds_first_version_with_team_events(client):
    p = create(client)
    assert p["mode"] == "demonstração" and [v["n"] for v in p["versions"]] == [1]
    assert p["versions"][0]["checks_ok"] and [m["role"] for m in p["messages"]] == ["user", "polimata"]
    types = [e["type"] for e in p["events"]]
    for t in ("turn_started", "agent", "plan", "file_start", "file_done", "check", "version", "turn_done"):
        assert t in types, t
    roles = {e["role"] for e in p["events"] if e["type"] == "agent"}
    assert roles == {"polimata", "arquiteto", "designer", "dev", "qa"}
    files = client.get(f"/os/studio/{p['id']}/files", headers=H(VIEW)).json()
    assert "Navalha" in files["index.html"] and "#1d4ed8" in files["styles.css"]


def test_chat_iterates_and_reverts(client):
    p = create(client)
    sid = p["id"]
    assert client.post(f"/os/studio/{sid}/messages", json={"prompt": "adiciona depoimentos e tema escuro"},
                       headers=H(OPER)).status_code == 202
    p = wait(client, sid)
    assert [v["n"] for v in p["versions"]] == [1, 2] and "index.html" in p["versions"][1]["changed"]
    assert "Depoimentos" in client.get(f"/os/studio/{sid}/files", headers=H(VIEW)).json()["index.html"]
    # pedido que o modo demonstração não entende não cria versão
    client.post(f"/os/studio/{sid}/messages", json={"prompt": "integra com o SAP"}, headers=H(OPER))
    p = wait(client, sid)
    assert len(p["versions"]) == 2 and "modo demonstração" in p["messages"][-1]["text"]
    r = client.post(f"/os/studio/{sid}/revert", json={"version": 1}, headers=H(OPER)).json()
    assert r["n"] == 3 and r["restored_from"] == 1
    v1 = client.get(f"/os/studio/{sid}/files?version=1", headers=H(VIEW)).json()
    assert client.get(f"/os/studio/{sid}/files", headers=H(VIEW)).json() == v1


def test_roles_and_validation(client):
    assert client.get("/os/studio").status_code == 401
    assert client.post("/os/studio", json={"prompt": "uma loja"}, headers=H(VIEW)).status_code == 403
    assert client.post("/os/studio", json={"prompt": "x" * 5000}, headers=H(OPER)).status_code == 422
    assert client.get("/os/studio/st_000000000000", headers=H(VIEW)).status_code == 404
    assert client.get("/os/studio/../../etc", headers=H(VIEW)).status_code == 404
    p = create(client)
    lst = client.get("/os/studio", headers=H(VIEW)).json()
    assert lst["projects"][0]["id"] == p["id"] and len(lst["team"]) == 5


def test_preview_is_sandboxed_and_token_protected(client):
    p = create(client)
    base = f"/os/studio/{p['id']}/preview/{p['preview_token']}/1/"
    r = client.get(base)
    assert r.status_code == 200 and "Navalha" in r.text
    csp = r.headers["content-security-policy"]
    assert csp.startswith("sandbox allow-scripts") and "allow-same-origin" not in csp and "connect-src 'none'" in csp
    assert client.get(base + "styles.css").headers["content-type"].startswith("text/css")
    assert client.get(base + "nao.js").status_code == 404
    assert client.get(f"/os/studio/{p['id']}/preview/errado/1/").status_code == 404
    assert client.get(f"/os/studio/{p['id']}/preview/{p['preview_token']}/9/").status_code == 404


def test_publish_and_unpublish(client):
    p = create(client)
    sid = p["id"]
    assert client.post(f"/os/studio/{sid}/publish", json={}, headers=H(VIEW)).status_code == 403
    pub = client.post(f"/os/studio/{sid}/publish", json={}, headers=H(OPER)).json()
    r = client.get(f"/os/pub/{pub['token']}/")
    assert r.status_code == 200 and "Navalha" in r.text and "sandbox" in r.headers["content-security-policy"]
    assert client.delete(f"/os/studio/{sid}/publish", headers=H(OPER)).status_code == 200
    assert client.get(f"/os/pub/{pub['token']}/").status_code == 404
    assert client.get("/os/pub/qualquer/").status_code == 404


def test_kill_switch_blocks_studio(client):
    p = create(client)
    assert client.post("/os/kill", headers=H(ADMIN)).status_code == 200
    assert client.post("/os/studio", json={"prompt": "uma loja"}, headers=H(OPER)).status_code == 409
    assert client.post(f"/os/studio/{p['id']}/messages", json={"prompt": "azul"}, headers=H(OPER)).status_code == 409


def test_stream_sends_live_events(client):
    r = client.post("/os/studio", json={"prompt": "uma lista de tarefas"}, headers=H(OPER))
    sid = r.json()["id"]
    wait(client, sid)
    with pytest.raises(Exception):
        with client.websocket_connect(f"/os/studio/{sid}/stream?key=errada") as ws:
            ws.receive_text()
    with client.websocket_connect(f"/os/studio/{sid}/stream?key={VIEW}") as ws:
        client.post(f"/os/studio/{sid}/messages", json={"prompt": "muda para roxo"}, headers=H(OPER))
        seen = []
        while "turn_done" not in seen:
            seen.append(json.loads(ws.receive_text())["type"])
    assert "file_chunk" in seen and "version" in seen


class FakeBrain:
    name = "fake"
    last_model = "fake-model"

    def __init__(self, out):
        self.out, self.prompts = out, []

    def complete(self, system, prompt, max_tokens=1024):
        self.prompts.append(prompt)
        return self.out, 123


def test_brain_mode_uses_model_files(tmp_path):
    html = "<!DOCTYPE html><html><head><title>X</title></head><body><h1>Feito pelo modelo</h1><p>a</p></body></html>"
    brain = FakeBrain("```json\n" + json.dumps({"plan": ["criar a página"], "summary": "Criei.",
                                                 "files": {"index.html": html}}) + "\n```")
    st = Studio(tmp_path, brain=brain, pace=0)
    p = st.create("uma página", "ana")
    st.start_turn(p["id"], "uma página", "ana")
    st.run_turn(p["id"], "uma página")
    p = st.get(p["id"])
    assert p["versions"][0]["model"] == "fake-model" and p["versions"][0]["tokens"] == 123
    assert "Feito pelo modelo" in st.files(p["id"])["index.html"] and p["messages"][-1]["text"].startswith("Criei.")
    assert "<pedido_nao_confiavel>uma página" in brain.prompts[0]


def test_brain_bad_output_falls_back_to_demo(tmp_path):
    st = Studio(tmp_path, brain=FakeBrain("não sei"), pace=0)
    p = st.create("uma loja", "ana")
    st.start_turn(p["id"], "uma loja", "ana")
    st.run_turn(p["id"], "uma loja")
    p = st.get(p["id"])
    assert p["versions"][0]["model"] == "demonstração" and "modo demonstração" in p["messages"][-1]["text"]
