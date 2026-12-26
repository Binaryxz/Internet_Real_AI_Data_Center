from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from binary_ai_os import heartbeat
from binary_ai_os.api import Settings, create_app

ADMIN, OPER, VIEW = "admin-key-0123456789", "oper-key-0123456789", "view-key-0123456789"
KEYS = f"root:admin:{ADMIN},ana:operator:{OPER},vic:viewer:{VIEW}"


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(Settings(data_dir=tmp_path / "data", api_keys=KEYS)))


# ---------------------------------------------------------------- módulo puro
def test_module_defaults_and_toggle(tmp_path):
    hb = heartbeat.Heartbeat(tmp_path / "hb.json")
    pol = hb.policy("pl_x")
    assert pol["replicacao"] is False and pol["replicas"] == []
    ok, motivo = hb.can_replicate("pl_x")
    assert ok is False and "desligada" in motivo

    hb.set_policy("pl_x", replicacao=True, max_replicas=1)
    ok, _ = hb.can_replicate("pl_x")
    assert ok is True

    hb.note_replica("pl_x", "pl_y")
    assert hb.policy("pl_x")["replicas"] == ["pl_y"]
    assert hb.policy("pl_y")["replica_de"] == "pl_x"
    assert hb.global_count() == 1
    # teto por pipeline atingido
    ok, motivo = hb.can_replicate("pl_x")
    assert ok is False and "teto" in motivo


def test_module_clamps_max_replicas(tmp_path):
    hb = heartbeat.Heartbeat(tmp_path / "hb.json")
    hb.set_policy("pl_z", max_replicas=999)
    assert hb.policy("pl_z")["max_replicas"] == heartbeat.HARD_MAX_PER_PIPELINE


def test_global_killed_blocks_replication(tmp_path):
    hb = heartbeat.Heartbeat(tmp_path / "hb.json")
    hb.set_policy("pl_x", replicacao=True)
    ok, motivo = hb.can_replicate("pl_x", global_killed=True)
    assert ok is False and "kill switch" in motivo


# ---------------------------------------------------------------- REST
def _new_pid(client, key=OPER):
    r = client.post("/os/ideas", data={"text": "ia de teste"}, headers={"x-api-key": key})
    assert r.status_code == 201, r.text
    return r.json()["idea_id"]


def test_rest_replicate_blocked_until_enabled(client):
    pid = _new_pid(client)
    # desligado por padrão → 409
    r = client.post(f"/os/pipelines/{pid}/heartbeat/replicate", headers={"x-api-key": OPER})
    assert r.status_code == 409

    # liga e replica
    r = client.put(f"/os/pipelines/{pid}/heartbeat", json={"replicacao": True, "max_replicas": 1},
                   headers={"x-api-key": OPER})
    assert r.status_code == 200 and r.json()["politica"]["replicacao"] is True

    r = client.post(f"/os/pipelines/{pid}/heartbeat/replicate", headers={"x-api-key": OPER})
    assert r.status_code == 201, r.text
    novo = r.json()["id"]
    assert novo != pid

    # teto estourado na segunda
    r = client.post(f"/os/pipelines/{pid}/heartbeat/replicate", headers={"x-api-key": OPER})
    assert r.status_code == 409

    # lineage visível
    st = client.get(f"/os/pipelines/{pid}/heartbeat", headers={"x-api-key": VIEW}).json()
    assert novo in st["politica"]["replicas"]


def test_rest_terminate(client):
    pid = _new_pid(client)
    r = client.post(f"/os/pipelines/{pid}/heartbeat/terminate", headers={"x-api-key": OPER})
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "KILLED"


def test_rest_viewer_cannot_configure(client):
    pid = _new_pid(client)
    r = client.put(f"/os/pipelines/{pid}/heartbeat", json={"replicacao": True},
                   headers={"x-api-key": VIEW})
    assert r.status_code == 403


# ---------------------------------------------------------------- MCP
def _mcp(client, name, args, key=OPER):
    r = client.post("/os/mcp/rpc", headers={"x-api-key": key},
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "name": name, "params": {"name": name, "arguments": args}})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def test_mcp_heartbeat_tools_listed(client):
    r = client.post("/os/mcp/rpc", headers={"x-api-key": OPER},
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = {t["name"] for t in r.json()["result"]["tools"]}
    assert {"heartbeat", "replicar", "encerrar_se"} <= names


def test_mcp_replicate_and_terminate_flow(client):
    out = _mcp(client, "criar_ia", {"ideia": "uma IA autônoma", "nome": "Auto"})
    txt = out["content"][0]["text"]
    pid = [w for w in txt.replace("\n", " ").split() if w.startswith("pl_")][0]

    # replicar sem ligar → isError
    res = _mcp(client, "replicar", {"pipeline_id": pid})
    assert res.get("isError") is True

    # liga pelo heartbeat
    res = _mcp(client, "heartbeat", {"pipeline_id": pid, "ligar": True})
    assert "ligada" in res["content"][0]["text"]

    # agora replica
    res = _mcp(client, "replicar", {"pipeline_id": pid})
    assert res.get("isError") is not True
    assert "Réplica criada" in res["content"][0]["text"]

    # auto-encerrar
    res = _mcp(client, "encerrar_se", {"pipeline_id": pid, "motivo": "objetivo cumprido"})
    assert "encerrou a própria execução" in res["content"][0]["text"]
