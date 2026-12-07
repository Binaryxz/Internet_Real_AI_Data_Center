from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from binary_ai_os.api import Settings, create_app, parse_api_keys
from binary_ai_os.polimata import Stage
from helpers import bundle_for

ADMIN, OPER, VIEW, OPER2 = "admin-key-0123456789", "oper-key-0123456789", "view-key-0123456789", "oper2-key-012345678"
KEYS = f"root:admin:{ADMIN},ana:operator:{OPER},vic:viewer:{VIEW},bia:operator:{OPER2}"


@pytest.fixture
def app(tmp_path):
    return create_app(Settings(data_dir=tmp_path / "data", api_keys=KEYS))


@pytest.fixture
def client(app):
    return TestClient(app)


def h(key):
    return {"x-api-key": key}


def new_pipeline(client, text="analytics por conversa sobre vendas") -> str:
    r = client.post("/os/ideas", data={"text": text}, headers=h(OPER))
    assert r.status_code == 201, r.text
    return r.json()["idea_id"]


def advance(client, app, pid, approvals=None, blueprint="llm_gateway"):
    p = client.get(f"/os/pipelines/{pid}", headers=h(VIEW)).json()
    b = bundle_for(pid, Stage(p["stage"]), app.state.artifacts, app.state.os_signer,
                   approvals=approvals, blueprint=blueprint)
    return client.post(f"/os/pipelines/{pid}/advance", content=b.model_dump_json(),
                       headers={**h(OPER), "content-type": "application/json"})


def test_parse_api_keys_validation():
    with pytest.raises(ValueError, match="papel inválido"):
        parse_api_keys("x:god:0123456789abcdef")
    with pytest.raises(ValueError, match="curta"):
        parse_api_keys("x:admin:short")
    assert parse_api_keys("") == {}


def test_parse_api_keys_accepts_sha256_form():
    import hashlib
    digest = hashlib.sha256(b"chave-do-operador-123").hexdigest()
    keys = parse_api_keys(f"ops:operator:sha256:{digest.upper()}")
    assert keys[digest].name == "ops" and keys[digest].role == "operator"
    with pytest.raises(ValueError, match="hash"):
        parse_api_keys("ops:operator:sha256:abc")


def test_health_public_and_auth_required(client):
    assert client.get("/os/health").json()["name"] == "Binary AI OS"
    assert client.get("/os/meta").status_code == 401
    assert client.get("/os/meta", headers=h("errada-0123456789")).status_code == 401
    assert client.get("/os/meta", headers=h(VIEW)).json()["badge"] == "MULTIMODAL"


def test_whoami(client):
    assert client.get("/os/whoami", headers=h(OPER)).json() == {"name": "ana", "role": "operator"}


def test_rbac(client):
    assert client.post("/os/ideas", data={"text": "x"}, headers=h(VIEW)).status_code == 403
    assert client.post("/os/kill", headers=h(OPER)).status_code == 403
    assert client.get("/os/audit/verify", headers=h(OPER)).status_code == 403
    actions = [e["action"] for e in client.app.state.store.audit_entries()]
    assert actions.count("forbidden") == 3


def test_idea_validation(client):
    assert client.post("/os/ideas", data={"text": "  "}, headers=h(OPER)).status_code == 422
    r = client.post("/os/ideas", files={"file": ("x.bin", b"\x00", "application/zip")}, headers=h(OPER))
    assert r.status_code == 415


def test_multimodal_ideas(client):
    r = client.post("/os/ideas", files={"file": ("ideia.wav", b"RIFF....", "audio/wav")}, headers=h(OPER))
    assert r.status_code == 201
    pl = r.json()["pipeline"]
    assert pl["idea"]["modality"] == "áudio" and pl["idea"]["artifact"]["kind"] == "idea_input"
    r = client.post("/os/ideas", data={"text": "editar fotos"}, files={"file": ("a.png", b"\x89PNG", "image/png")},
                    headers=h(OPER))
    assert r.json()["pipeline"]["idea"]["modality"] == "imagem"


def test_full_pipeline_over_api(client, app):
    pid = new_pipeline(client)
    for _ in range(6):
        assert advance(client, app, pid).status_code == 200
    p = client.get(f"/os/pipelines/{pid}", headers=h(VIEW)).json()
    assert p["stage"] == "APPROVAL" and p["step"] == 4 and p["blueprint"] == "llm_gateway"
    approval = next(a for a in p["approvals"] if a["kind"] == "deploy_live")

    r = advance(client, app, pid, approvals=[approval["id"]])
    assert r.status_code == 409 and "falta aprovação humana" in str(r.json())

    assert client.post(f"/os/pipelines/{pid}/approve", json={"approval_id": approval["id"]},
                       headers=h(VIEW)).status_code == 403
    r = client.post(f"/os/pipelines/{pid}/approve", json={"approval_id": approval["id"]}, headers=h(OPER2))
    assert r.status_code == 200 and r.json()["approval"]["decided_by"] == "bia"
    assert advance(client, app, pid, approvals=[approval["id"]]).json()["stage"] == "LIVE"
    assert advance(client, app, pid).json()["stage"] == "MONITOR"

    ev = client.get(f"/os/evidence/{pid}", headers=h(VIEW)).json()
    assert len(ev) == 8 and all(e["signature"] for e in ev)
    r = client.post(f"/os/pipelines/{pid}/rollback", json={"reason": "falha injetada"}, headers=h(OPER))
    assert r.json()["stage"] == "ROLLED_BACK"
    assert client.post(f"/os/pipelines/{pid}/rollback", json={"reason": "x"}, headers=h(OPER)).status_code == 409
    v = client.get("/os/audit/verify", headers=h(ADMIN)).json()
    assert v["ok"] and v["entries"] > 20


def test_unknown_blueprint_via_api(client, app):
    pid = new_pipeline(client)
    advance(client, app, pid)
    r = advance(client, app, pid, blueprint="nao_existe")
    assert r.status_code == 409 and "blueprint desconhecido" in str(r.json())


def test_reject_and_no_pending(client, app):
    pid = new_pipeline(client)
    assert client.post(f"/os/pipelines/{pid}/approve", json={}, headers=h(OPER)).status_code == 409
    for _ in range(6):
        advance(client, app, pid)
    r = client.post(f"/os/pipelines/{pid}/reject", json={"reason": "não agora"}, headers=h(OPER))
    assert r.json()["pipeline"]["stage"] == "FAILED"


def test_usage_budget_pause(client):
    pid = new_pipeline(client)
    r = client.post(f"/os/pipelines/{pid}/usage", json={"usd": 999}, headers=h(OPER))
    assert r.json()["paused"] is True
    kinds = [a["kind"] for a in r.json()["approvals"]]
    assert "budget_override" in kinds


def test_kill_and_global_kill(client):
    pid = new_pipeline(client)
    other = new_pipeline(client, "outra")
    assert client.post(f"/os/pipelines/{pid}/kill", json={}, headers=h(OPER)).json()["stage"] == "KILLED"
    r = client.post("/os/kill", json={"reason": "incidente"}, headers=h(ADMIN))
    assert r.json()["killed"] == [other]
    assert client.post("/os/ideas", data={"text": "x"}, headers=h(OPER)).status_code == 409
    assert client.delete("/os/kill", headers=h(ADMIN)).json() == {"global_killed": False}
    new_pipeline(client)


def test_not_found(client):
    assert client.get("/os/pipelines/pl_nope", headers=h(VIEW)).status_code == 404
    assert client.get("/os/evidence/pl_nope", headers=h(VIEW)).status_code == 404
    assert client.get("/os/roles/nope/skills", headers=h(VIEW)).status_code == 404
    assert client.post("/os/blueprints/nope/fork", json={"pipeline_id": "x"}, headers=h(OPER)).status_code == 404


def test_registries_and_fork(client, app):
    roles = client.get("/os/roles", headers=h(VIEW)).json()
    assert len(roles) == 8 and {r["label"] for r in roles} >= {"Polimata (orquestrador)", "QA e segurança"}
    assert "Skills" in client.get("/os/roles/mlops/skills", headers=h(VIEW)).json()["skills"]
    bps = client.get("/os/blueprints", headers=h(VIEW)).json()
    assert len(bps) == 12 and bps[0]["label"] == "Vídeo com avatar" and bps[-1]["label"] == "LLM local"
    assert client.get("/os/engine", headers=h(VIEW)).json()["connected"] is False

    pid = new_pipeline(client)
    for _ in range(3):
        advance(client, app, pid)
    r = client.post("/os/blueprints/llm_gateway/fork", json={"pipeline_id": pid}, headers=h(OPER))
    assert r.status_code == 201
    art = r.json()["artifact"]
    assert art["kind"] == "workspace" and "blueprint.yaml" in r.json()["manifest"]["files"]
    client.post("/os/blueprints/llm_gateway/fork", json={"pipeline_id": pid}, headers=h(OPER))  # re-fork limpa


def test_artifact_upload(client):
    r = client.post("/os/artifacts", data={"kind": "spec"}, files={"file": ("spec.md", b"# spec", "text/markdown")},
                    headers=h(OPER))
    assert r.status_code == 201 and r.json()["kind"] == "spec" and r.json()["size"] == 6


def test_list_pipelines(client):
    new_pipeline(client, "a")
    new_pipeline(client, "b")
    assert len(client.get("/os/pipelines", headers=h(VIEW)).json()) == 2


def test_websocket_stream(client, app):
    pid = new_pipeline(client)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/os/stream/{pid}?key=errada") as ws:
            ws.receive_text()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/os/stream/pl_nope?key={VIEW}") as ws:
            ws.receive_text()
    with client.websocket_connect(f"/os/stream/{pid}?key={VIEW}") as ws:
        assert ws.receive_json()["event"] == "snapshot"
        advance(client, app, pid)
        evt = ws.receive_json()
        assert evt["event"] == "transition" and evt["pipeline"]["stage"] == "SPEC"


def test_ui_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "Binary Tech Operations" in r.text
    assert client.get("/ui/app.js").status_code == 200


def test_trusted_signers_and_invalid_registry(tmp_path):
    from binary_ai_os.crypto import Signer
    s = Signer.generate("agent:x")
    app = create_app(Settings(data_dir=tmp_path / "d", api_keys=KEYS,
                              trusted_signers=f"agent:x={s.public_key_b64}"))
    assert app.state.orchestrator.keyring.is_trusted("agent:x")
    bad = tmp_path / "bps" / "bad"
    bad.mkdir(parents=True)
    (bad / "blueprint.yaml").write_text(
        "id: bad\nlabel: B\nicon: x\ndescription: d\nmodalities: []\nhardware: cpu\nphase: 1\nspecialist: s\n"
        "components:\n- {id: wav2lip, name: W, url: u, code_license: MIT}\n")
    with pytest.raises(RuntimeError, match="registro inválido"):
        create_app(Settings(data_dir=tmp_path / "e", api_keys=KEYS, blueprints_dir=tmp_path / "bps"))


# ------------------------------------------------------------------ Fase 2
def wait_stage(client, pid, stages, timeout=120):
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        p = client.get(f"/os/pipelines/{pid}", headers=h(VIEW)).json()
        if p["stage"] in stages and pid not in client.app.state.factory.running:
            return p
        time.sleep(0.2)
    raise AssertionError(f"pipeline não chegou a {stages}: {p['stage']}")


def test_factory_run_over_api(client):
    info = client.get("/os/factory", headers=h(VIEW)).json()
    assert set(info["buildable"]) == {"llm_gateway", "ai_observability", "conversational_analytics"}
    assert info["network_isolation"] is True and set(info["agents"]) == {"polimata", "llm_engineer", "mlops", "qa_safety"}
    roles = {r["id"]: r for r in client.get("/os/roles", headers=h(VIEW)).json()}
    assert roles["mlops"]["executor"] and not roles["data_scientist"]["executor"]

    pid = new_pipeline(client, "Observabilidade de traces e custo por modelo")
    assert client.post(f"/os/pipelines/{pid}/run", json={}, headers=h(VIEW)).status_code == 403
    assert client.post(f"/os/pipelines/{pid}/run", json={"inject_fault": True}, headers=h(OPER)).status_code == 403
    assert client.post(f"/os/pipelines/{pid}/run", json={}, headers=h(OPER)).status_code == 202
    p = wait_stage(client, pid, {"APPROVAL", "FAILED"})
    assert p["stage"] == "APPROVAL", p["failure_reason"]

    pend = client.get("/os/approvals", headers=h(VIEW)).json()
    assert [a["pipeline_id"] for a in pend] == [pid] and pend[0]["pipeline_title"]
    assert len(client.get("/os/approvals?status=all", headers=h(VIEW)).json()) == 1
    client.post(f"/os/pipelines/{pid}/approve", json={"approval_id": pend[0]["id"]}, headers=h(OPER2))
    assert client.post(f"/os/pipelines/{pid}/run", json={}, headers=h(OPER)).status_code == 202
    p = wait_stage(client, pid, {"MONITOR", "ROLLED_BACK", "FAILED"})
    assert p["stage"] == "MONITOR", p["failure_reason"]
    deps = client.get("/os/deployments", headers=h(VIEW)).json()
    assert deps[0]["pipeline_id"] == pid and deps[0]["alive"]

    ev = client.get(f"/os/evidence/{pid}", headers=h(VIEW)).json()
    sha = ev[4]["test_reports"][0]["artifact_sha256"]
    log = client.get(f"/os/artifacts/{sha}", headers=h(VIEW))
    assert log.status_code == 200 and "net_isolated=True" in log.text
    assert client.get("/os/artifacts/xyz", headers=h(VIEW)).status_code == 400
    assert client.get("/os/artifacts/" + "0" * 64, headers=h(VIEW)).status_code == 404

    client.post(f"/os/pipelines/{pid}/rollback", json={"reason": "teste"}, headers=h(OPER))
    assert client.get("/os/deployments", headers=h(VIEW)).json() == []
    assert client.post(f"/os/pipelines/{pid}/run", json={}, headers=h(OPER)).status_code == 409


def test_fault_injection_admin_only_and_rolls_back(client):
    pid = new_pipeline(client, "Gateway de LLMs com chaves virtuais")
    client.post(f"/os/pipelines/{pid}/run", json={}, headers=h(OPER))
    wait_stage(client, pid, {"APPROVAL"})
    client.post(f"/os/pipelines/{pid}/approve", json={}, headers=h(OPER2))
    assert client.post(f"/os/pipelines/{pid}/run", json={"inject_fault": True}, headers=h(ADMIN)).status_code == 202
    p = wait_stage(client, pid, {"ROLLED_BACK", "MONITOR", "FAILED"})
    assert p["stage"] == "ROLLED_BACK"


def test_run_conflicts(client):
    pid = new_pipeline(client)
    client.app.state.factory.running[pid] = object()
    assert client.post(f"/os/pipelines/{pid}/run", json={}, headers=h(OPER)).status_code == 409
    client.app.state.factory.running.pop(pid)
    client.post("/os/kill", json={}, headers=h(ADMIN))
    other = client.app.state.orchestrator
    assert client.post(f"/os/pipelines/{pid}/run", json={}, headers=h(OPER)).status_code == 409
    client.delete("/os/kill", headers=h(ADMIN))
    assert other.global_killed is False


def test_audit_list(client):
    new_pipeline(client)
    assert client.get("/os/audit", headers=h(OPER)).status_code == 403
    entries = client.get("/os/audit?limit=2", headers=h(ADMIN)).json()
    assert len(entries) == 2 and entries[0]["seq"] > entries[1]["seq"]


def test_design_system_served(client):
    assert client.get("/ui/ds.html").status_code == 200
    assert client.get("/ui/ds/tokens.json").json()["name"] == "Binary Tech Operations"


def test_admin_creates_and_revokes_console_keys(client, app):
    assert client.post("/os/keys", json={"name": "dono"}, headers=h(OPER)).status_code == 403
    r = client.post("/os/keys", json={"name": "dono", "role": "operator"}, headers=h(ADMIN))
    assert r.status_code == 201
    made = r.json()
    key = made["key"]
    assert key.startswith("bxo_") and "hash" not in made
    assert client.get("/os/whoami", headers=h(key)).json() == {"name": "dono", "role": "operator"}
    assert client.post("/os/ideas", data={"text": "analytics por conversa sobre vendas"}, headers=h(key)).status_code == 201
    assert client.post("/os/keys", json={"name": "dono"}, headers=h(ADMIN)).status_code == 409
    assert client.post("/os/keys", json={"name": "x", "role": "admin"}, headers=h(ADMIN)).status_code == 422
    listed = client.get("/os/keys", headers=h(ADMIN)).json()
    assert [k["name"] for k in listed] == ["dono"] and all("hash" not in k for k in listed)
    assert client.post(f"/os/keys/{made['id']}/revoke", headers=h(ADMIN)).json()["revoked"] is True
    assert client.get("/os/whoami", headers=h(key)).status_code == 401
