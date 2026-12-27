from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from binary_ai_os import actions
from binary_ai_os.api import Settings, create_app

ADMIN, OPER, VIEW = "admin-key-0123456789", "oper-key-0123456789", "view-key-0123456789"
KEYS = f"root:admin:{ADMIN},ana:operator:{OPER},vic:viewer:{VIEW}"


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(Settings(data_dir=tmp_path / "data", api_keys=KEYS)))


# ----------------------------------------------------- módulo puro
def test_module_propose_decide(tmp_path):
    st = actions.ActionStore(tmp_path / "a.json")
    a = st.propose("contratar_humano", {"tarefa": "revisar texto"}, "ana")
    assert a["status"] == "pending" and a["id"].startswith("act_")
    assert st.list("pending")[0]["id"] == a["id"]

    d = st.decide(a["id"], True, "root", "ok")
    assert d["status"] == "approved" and d["decidida_por"] == "root"
    # não decide duas vezes
    with pytest.raises(actions.ActionError):
        st.decide(a["id"], True, "root")


def test_module_rejects_unknown_kind(tmp_path):
    st = actions.ActionStore(tmp_path / "a.json")
    with pytest.raises(actions.ActionError):
        st.propose("hackear", {}, "ana")


# ----------------------------------------------------- REST
def test_rest_propose_requires_operator_approve_requires_admin(client):
    # viewer não propõe
    r = client.post("/os/actions", json={"kind": "gastar_cartao", "params": {"valor": "US$ 10", "descricao": "x"}},
                    headers={"x-api-key": VIEW})
    assert r.status_code == 403

    # operador propõe
    r = client.post("/os/actions", json={"kind": "enviar_cripto",
                    "params": {"moeda": "BTC", "endereco": "bc1qxyz", "valor": "0.01"}},
                    headers={"x-api-key": OPER})
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    assert r.json()["status"] == "pending"

    # operador NÃO aprova (gasto é do dono = admin)
    r = client.post(f"/os/actions/{aid}/approve", headers={"x-api-key": OPER})
    assert r.status_code == 403

    # admin aprova
    r = client.post(f"/os/actions/{aid}/approve", json={"motivo": "liberado"}, headers={"x-api-key": ADMIN})
    assert r.status_code == 200 and r.json()["status"] == "approved"

    # aparece na listagem
    r = client.get("/os/actions?status=approved", headers={"x-api-key": VIEW})
    assert any(a["id"] == aid for a in r.json()["actions"])


def test_rest_unknown_kind_422(client):
    r = client.post("/os/actions", json={"kind": "nope", "params": {}}, headers={"x-api-key": OPER})
    assert r.status_code == 422


# ----------------------------------------------------- MCP
def _mcp(client, name, args, key=OPER):
    r = client.post("/os/mcp/rpc", headers={"x-api-key": key},
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": name, "arguments": args}})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def test_mcp_action_tools_listed(client):
    r = client.post("/os/mcp/rpc", headers={"x-api-key": OPER},
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = {t["name"] for t in r.json()["result"]["tools"]}
    assert {"contratar_humano", "enviar_cripto", "gastar_cartao", "escalar", "acoes"} <= names


def _token_of(tmp_path, aid):
    st = actions.ActionStore(tmp_path / "data" / "actions.json")
    return st.get(aid)["token"]


def test_propose_does_not_leak_token(client):
    r = client.post("/os/actions", json={"kind": "gastar_cartao", "params": {"valor": "US$ 5", "descricao": "x"}},
                    headers={"x-api-key": OPER})
    assert r.status_code == 201
    body = r.json()
    assert "token" not in body                 # proponente não recebe o token do link
    assert body["notificacao"]["sent"] is False  # sem canal configurado
    # a listagem também não vaza token
    lst = client.get("/os/actions", headers={"x-api-key": VIEW}).json()["actions"]
    assert all("token" not in a for a in lst)


def test_contratar_humano_gets_fiverr_link(client):
    r = client.post("/os/actions", json={"kind": "contratar_humano", "params": {"tarefa": "traduzir landing"}},
                    headers={"x-api-key": OPER})
    assert r.status_code == 201
    assert "fiverr.com/search" in r.json()["params"]["marketplace_url"]


def test_review_link_approves_without_admin_key(client, tmp_path):
    aid = client.post("/os/actions", json={"kind": "enviar_cripto",
                      "params": {"moeda": "BTC", "endereco": "bc1q", "valor": "0.01"}},
                      headers={"x-api-key": OPER}).json()["id"]
    tok = _token_of(tmp_path, aid)

    # token errado → 403
    assert client.get(f"/os/actions/{aid}/review?t=errado").status_code == 403
    # token certo → página 200 com o rótulo
    page = client.get(f"/os/actions/{aid}/review?t={tok}")
    assert page.status_code == 200 and "Enviar pagamento em cripto" in page.text

    # aprova pelo formulário do link (sem chave de admin)
    d = client.post(f"/os/actions/{aid}/decide", data={"t": tok, "decisao": "aprovar"})
    assert d.status_code == 200 and "aprovada" in d.text.lower()
    assert client.get(f"/os/actions/{aid}/review?t={tok}").status_code == 200
    # confirma no estado
    st = [a for a in client.get("/os/actions", headers={"x-api-key": VIEW}).json()["actions"] if a["id"] == aid][0]
    assert st["status"] == "approved" and st["decidida_por"] == "dono (link)"


def test_notify_config_masks_secret(client):
    r = client.put("/os/notify", json={"channel": "email",
                   "email": {"smtp_host": "smtp.x.com", "username": "a@x.com", "password": "segredo", "to": "dono@x.com"}},
                   headers={"x-api-key": ADMIN})
    assert r.status_code == 200
    assert r.json()["email"]["password"] == "********"   # nunca devolve o segredo
    assert r.json()["configured"] is True
    # viewer não lê a config
    assert client.get("/os/notify", headers={"x-api-key": VIEW}).status_code == 403


def test_mcp_propose_lands_in_queue(client):
    res = _mcp(client, "contratar_humano", {"tarefa": "traduzir landing", "orcamento": "US$ 40"})
    assert res.get("isError") is not True
    txt = res["content"][0]["text"]
    assert "Pendente de APROVAÇÃO do dono" in txt
    aid = [w for w in txt.replace("\n", " ").split() if w.startswith("act_")][0]

    # agente lista a fila
    lista = _mcp(client, "acoes", {"status": "pending"})["content"][0]["text"]
    assert aid in lista

    # o agente (operador) não consegue aprovar pela REST
    r = client.post(f"/os/actions/{aid}/approve", headers={"x-api-key": OPER})
    assert r.status_code == 403
