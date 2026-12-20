"""Conectores: cliente MCP (HTTP), toolset do agente, guarda de SSRF e as rotas da conta."""
from __future__ import annotations

import json as pyjson

import httpx
import pytest

from app import agent, connectors
from test_accounts import CSRF, make_key, signup
from test_api import Upstream, make


@pytest.fixture
def up():
    return Upstream()


@pytest.fixture
def c(tmp_path, up, monkeypatch):
    monkeypatch.setenv("ABLIT_SIGNUP_OPEN", "1")
    monkeypatch.setenv("ABLIT_SIGNUP_CREDIT_USD", "1")
    return make(tmp_path, up)


# ------------------------------------------------------------------ servidor MCP falso
def fake_mcp(answers=None, *, tools=None):
    """Devolve um `post` que fala JSON-RPC MCP. Registra as chamadas em .seen."""
    answers = answers or {}
    tools = tools or [{"name": "somar", "description": "soma dois números",
                       "inputSchema": {"type": "object", "properties": {"a": {}, "b": {}}}}]
    seen = []

    def post(url, headers=None, json=None, timeout=None):
        seen.append({"url": url, "method": json.get("method"), "params": json.get("params"),
                     "auth": (headers or {}).get("authorization")})
        method = json.get("method")
        if method and method.startswith("notifications"):
            return httpx.Response(202)
        if method == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": json.get("id"),
                                             "result": {"protocolVersion": "2024-11-05",
                                                        "serverInfo": {"name": "fake-mcp"}}},
                                  headers={"mcp-session-id": "sess-1"})
        if method == "tools/list":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": json.get("id"), "result": {"tools": tools}})
        if method == "tools/call":
            name = json["params"]["name"]
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": json.get("id"),
                                             "result": {"content": [{"type": "text",
                                                                     "text": answers.get(name, f"ok:{name}")}]}})
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": json.get("id"), "error": {"message": "nao"}})

    post.seen = seen
    return post


# ------------------------------------------------------------------ núcleo (sem app)
def test_parse_tool_call():
    assert connectors  # import ok
    assert agent.parse_tool_call('CHAMAR: {"ferramenta": "somar", "args": {"a": 1}}') == {
        "ferramenta": "somar", "args": {"a": 1}}
    # pega a última e aceita "tool"/"arguments"
    assert agent.parse_tool_call('bla\nCHAMAR: {"tool":"x"}\nCHAMAR: {"tool":"y","arguments":{"z":2}}') == {
        "ferramenta": "y", "args": {"z": 2}}
    assert agent.parse_tool_call("sem chamada nenhuma") is None
    assert agent.parse_tool_call('CHAMAR: {json quebrado') is None


def test_check_url_blocks_internal():
    with pytest.raises(connectors.ConnectorError):
        connectors.check_url("ftp://x/y", allow_local=False)
    with pytest.raises(connectors.ConnectorError):
        connectors.check_url("http://169.254.169.254/latest/meta-data", allow_local=False)
    with pytest.raises(connectors.ConnectorError):
        connectors.check_url("http://127.0.0.1:9000/mcp", allow_local=False)
    # com allow_local o loopback passa (servidor MCP de teste/dev)
    assert connectors.check_url("http://127.0.0.1:9000/mcp", allow_local=True).startswith("http://127.0.0.1")


def test_probe_and_call():
    post = fake_mcp({"somar": "3"})
    info = connectors.probe("https://mcp.exemplo.com/x", "segredo", post=post)
    assert info["server"]["name"] == "fake-mcp"
    assert [t["name"] for t in info["tools"]] == ["somar"]
    assert connectors.call("https://mcp.exemplo.com/x", "segredo", "somar", {"a": 1, "b": 2}, post=post) == "3"
    # fez o handshake e mandou o Bearer
    assert post.seen[0]["method"] == "initialize"
    assert post.seen[0]["auth"] == "Bearer segredo"
    assert any(s["method"] == "tools/call" for s in post.seen)


def test_agent_react_tool_loop():
    post = fake_mcp({"somar": "resultado=42"})
    tools, call_tool = _toolset_from(post)
    scripted = iter([
        'vou somar\nCHAMAR: {"ferramenta": "somar", "args": {"a": 40, "b": 2}}',
        "CONCLUÍDO: a soma deu 42",
    ])

    def chat(_msgs):
        return (next(scripted), 0.0)

    evs = list(agent.run_agent(chat, "some 40 e 2", max_passos=4, tools=tools, call_tool=call_tool))
    tool_evs = [e for e in evs if "ferramenta" in e]
    assert len(tool_evs) == 1 and tool_evs[0]["resultado"] == "resultado=42"
    assert any(e.get("concluido") for e in evs)
    # a chamada foi parseada no passo 1
    assert evs[0].get("chamada") == {"ferramenta": "somar", "args": {"a": 40, "b": 2}}


def _toolset_from(post):
    """Monta um toolset como account_toolset, mas com o servidor MCP falso (sem DB)."""
    probed = connectors.probe("https://mcp.exemplo.com/x", None, post=post)
    tools = [{"nome": t["name"], "descricao": t["description"], "schema": t["schema"]} for t in probed["tools"]]

    def call_tool(nome, args):
        return connectors.call("https://mcp.exemplo.com/x", None, nome, args, post=post)

    return tools, call_tool


# ------------------------------------------------------------------ rotas da conta
def test_public_connectors_catalog(c):
    d = c.get("/public/connectors").json()
    assert any(x["slug"] == "remote" for x in d["catalog"]) and "MCP" in d["note"]


def test_connector_add_list_call_delete(c, monkeypatch):
    post = fake_mcp({"somar": "7"})
    monkeypatch.setattr(connectors.httpx, "post", post)
    signup(c)
    r = c.post("/account/connectors", headers=CSRF,
               json={"name": "Meu MCP", "url": "https://mcp.exemplo.com/x", "token": "segredo"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert r.json()["server"]["name"] == "fake-mcp"

    lst = c.get("/account/connectors").json()
    assert len(lst) == 1 and lst[0]["has_token"] is True and lst[0]["tool_count"] == 1
    assert "segredo" not in pyjson.dumps(lst)  # o valor do token NUNCA sai

    call = c.post(f"/account/connectors/{cid}/call", headers=CSRF, json={"tool": "somar", "args": {"a": 3, "b": 4}})
    assert call.status_code == 200 and call.json()["text"] == "7"

    assert c.post(f"/account/connectors/{cid}/enabled", headers=CSRF, json={"enabled": False}).json()["enabled"] is False
    assert c.delete(f"/account/connectors/{cid}", headers=CSRF).json()["deleted"] is True
    assert c.get("/account/connectors").json() == []


def test_connector_requires_session_and_ownership(c, monkeypatch):
    post = fake_mcp()
    monkeypatch.setattr(connectors.httpx, "post", post)
    assert c.get("/account/connectors").status_code == 401  # sem sessão
    signup(c)
    cid = c.post("/account/connectors", headers=CSRF,
                 json={"name": "m", "url": "https://mcp.exemplo.com/x"}).json()["id"]
    c.post("/account/logout", headers=CSRF)
    signup(c, "outro@exemplo.com")
    assert c.delete(f"/account/connectors/{cid}", headers=CSRF).status_code == 404  # de outra conta


def test_connector_add_rejects_unreachable(c, monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("sem rede")
    monkeypatch.setattr(connectors.httpx, "post", boom)
    signup(c)
    r = c.post("/account/connectors", headers=CSRF, json={"name": "m", "url": "https://mcp.exemplo.com/x"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "connector_unreachable"


def test_agente_console_uses_connector(c, up, monkeypatch):
    post = fake_mcp({"somar": "a soma é 42"})
    monkeypatch.setattr(connectors.httpx, "post", post)
    signup(c)
    c.post("/account/connectors", headers=CSRF, json={"name": "MCP", "url": "https://mcp.exemplo.com/x"})
    k = make_key(c)
    up.reply = 'preciso somar\nCHAMAR: {"ferramenta": "somar", "args": {"a": 40, "b": 2}}'
    r = c.post("/account/agente", headers=CSRF,
               json={"objetivo": "some 40 e 2", "key_id": k["id"], "model": "qwen3.6-binary-35b-a3b", "max_passos": 2})
    assert r.status_code == 200, r.text
    evs = [pyjson.loads(d) for line in r.text.splitlines()
           if (d := line.strip()[5:].strip()) and line.strip().startswith("data:") and d != "[DONE]"]
    tool_evs = [e for e in evs if "ferramenta" in e]
    assert tool_evs and tool_evs[0]["resultado"] == "a soma é 42"


# ------------------------------------------------------------------ marketplace + merge
def test_marketplace_catalog_is_public(c):
    d = c.get("/public/connectors").json()
    slugs = {x["slug"] for x in d["catalog"]}
    assert "remote" in slugs and len(d["catalog"]) >= 5  # é um marketplace, não um item só
    assert "deepwiki" in slugs and "github" in slugs
    assert "categories" in d and d["categories"]
    gh = next(x for x in d["catalog"] if x["slug"] == "github")
    assert gh["needs_token"] == "required" and gh["url"].startswith("http")


def test_merge_toolsets_dedupes_and_dispatches():
    ta = ([{"nome": "x", "descricao": "a", "schema": {}}], lambda n, a: f"A:{n}")
    tb = ([{"nome": "x", "descricao": "b", "schema": {}},
           {"nome": "y", "descricao": "b", "schema": {}}], lambda n, a: f"B:{n}")
    tools, call = connectors.merge_toolsets(ta, tb)
    names = [t["nome"] for t in tools]
    assert names[0] == "x" and names[2] == "y"
    assert names[1] != "x"  # o repetido ganhou sufixo
    assert call("x", {}) == "A:x"            # 1º mantém o nome e cai no call de origem
    assert call(names[1], {}) == "B:x"       # o repetido cai no 2º call com o nome real
    assert call("y", {}) == "B:y"
    assert "desconhecida" in call("zzz", {})
