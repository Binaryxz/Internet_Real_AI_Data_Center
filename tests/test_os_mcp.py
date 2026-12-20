from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from binary_ai_os.api import Settings, create_app

ADMIN, OPER, VIEW = "admin-key-0123456789", "oper-key-0123456789", "view-key-0123456789"
KEYS = f"root:admin:{ADMIN},ana:operator:{OPER},vic:viewer:{VIEW}"


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(Settings(data_dir=tmp_path / "data", api_keys=KEYS)))


def rpc(client, method, params=None, key=OPER, rid=1, header="x-api-key"):
    body = {"jsonrpc": "2.0", "id": rid, "method": method}
    if params is not None:
        body["params"] = params
    headers = {header: key} if header == "x-api-key" else {"authorization": f"Bearer {key}"}
    return client.post("/os/mcp/rpc", json=body, headers=headers)


def call(client, name, args=None, **kw):
    r = rpc(client, "tools/call", {"name": name, "arguments": args or {}}, **kw)
    assert r.status_code == 200, r.text
    return r.json()["result"]


def text_of(result):
    return result["content"][0]["text"]


def test_mcp_requires_operator_key(client):
    # sem chave
    r = client.post("/os/mcp/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "status"})
    assert r.status_code == 401
    # viewer não basta
    r = rpc(client, "tools/list", key=VIEW)
    assert r.status_code == 403


def test_initialize_and_tools_list(client):
    r = rpc(client, "initialize", {"protocolVersion": "2024-11-05"})
    assert r.status_code == 200, r.text
    info = r.json()["result"]["serverInfo"]
    assert info["name"] == "binary-polimata"

    r = rpc(client, "tools/list")
    names = {t["name"] for t in r.json()["result"]["tools"]}
    assert {"status", "criar_ia", "rodar", "aprovar", "conversar", "treinar_na_forja", "forja_status"} <= names


def test_bearer_auth_works(client):
    r = rpc(client, "tools/list", header="authorization")
    assert r.status_code == 200, r.text


def test_create_run_and_inspect_pipeline(client):
    out = call(client, "criar_ia", {"ideia": "uma IA que resume vendas", "nome": "Vendas"})
    txt = text_of(out)
    assert "pl_" in txt
    pid = [w for w in txt.replace("\n", " ").split() if w.startswith("pl_")][0]

    # aparece na listagem
    assert pid in text_of(call(client, "listar_ias"))

    # roda em segundo plano
    assert "trabalhando" in text_of(call(client, "rodar", {"pipeline_id": pid})).lower()

    # detalhe
    det = text_of(call(client, "ver_pipeline", {"pipeline_id": pid}))
    assert pid in det

    # status geral
    assert "Polímata" in text_of(call(client, "status"))


def test_conversar_question_does_not_error(client):
    out = call(client, "criar_ia", {"ideia": "ia de suporte"})
    pid = [w for w in text_of(out).replace("\n", " ").split() if w.startswith("pl_")][0]
    res = call(client, "conversar", {"pipeline_id": pid, "texto": "qual o estágio agora?", "intencao": "question"})
    assert res.get("isError") is not True
    assert "Pergunta" in text_of(res)


def test_tool_error_is_iserror_not_protocol_error(client):
    res = call(client, "ver_pipeline", {"pipeline_id": "pl_000000000000"})
    assert res.get("isError") is True
    assert "Erro" in text_of(res)


def test_notification_returns_202(client):
    r = client.post("/os/mcp/rpc", json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                    headers={"x-api-key": OPER})
    assert r.status_code == 202
