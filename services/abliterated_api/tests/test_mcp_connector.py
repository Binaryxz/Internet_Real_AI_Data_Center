"""Conector MCP: núcleo do protocolo (puro) e o endpoint remoto POST /mcp."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import mcp_server
from app.main import create_app

ROOT = Path(__file__).resolve().parent.parent
ADMIN = "admin-segredo-0123456789"
ADMIN_SHA = hashlib.sha256(ADMIN.encode()).hexdigest()
A = {"x-admin-key": ADMIN}
MODEL = "qwen3.6-binary-35b-a3b"


class FakeExec:
    def __init__(self):
        self.last = None

    def models(self):
        return [{"id": "m1", "name": "Modelo Um", "kind": "codificação", "pricing_usd_per_mtok": {"input": 0.3, "output": 0.9}}]

    def balance(self):
        return {"balance_usd": 12.5, "project": "default"}

    def chat(self, modelo, mensagem, sistema=None, max_tokens=None, temperatura=None):
        self.last = {"modelo": modelo, "mensagem": mensagem, "sistema": sistema}
        return f"eco:{mensagem}"


# ------------------------------------------------------------------ núcleo (puro)

def test_initialize_announces_protocol_and_server():
    r = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, FakeExec())
    assert r["result"]["protocolVersion"] == mcp_server.PROTOCOL_VERSION
    assert r["result"]["serverInfo"]["name"] == "binary-abliterated"
    assert "tools" in r["result"]["capabilities"]


def test_initialized_notification_has_no_response():
    assert mcp_server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, FakeExec()) is None


def test_tools_list_has_all_tools():
    r = mcp_server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, FakeExec())
    names = {t["name"] for t in r["result"]["tools"]}
    assert names == {"conversar", "listar_modelos", "saldo", "criar_tarefa", "ver_tarefa", "cancelar_tarefa"}
    conv = next(t for t in r["result"]["tools"] if t["name"] == "conversar")
    assert conv["inputSchema"]["required"] == ["modelo", "mensagem"]


def test_tool_conversar_calls_executor():
    ex = FakeExec()
    r = mcp_server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                           "params": {"name": "conversar", "arguments": {"modelo": "m1", "mensagem": "oi", "sistema": "seja breve"}}}, ex)
    assert r["result"]["content"][0]["text"] == "eco:oi"
    assert not r["result"].get("isError")
    assert ex.last == {"modelo": "m1", "mensagem": "oi", "sistema": "seja breve"}


def test_tool_listar_modelos_and_saldo():
    r = mcp_server.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "listar_modelos"}}, FakeExec())
    assert "m1" in r["result"]["content"][0]["text"] and "codificação" in r["result"]["content"][0]["text"]
    r = mcp_server.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "saldo"}}, FakeExec())
    assert "12.50" in r["result"]["content"][0]["text"]


def test_tool_error_is_reported_without_breaking_session():
    class Boom(FakeExec):
        def chat(self, *a, **k):
            raise mcp_server.ToolError("sem saldo")
    r = mcp_server.handle({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                           "params": {"name": "conversar", "arguments": {"modelo": "m1", "mensagem": "x"}}}, Boom())
    assert r["result"]["isError"] is True and "sem saldo" in r["result"]["content"][0]["text"]


def test_unknown_method_is_a_protocol_error():
    r = mcp_server.handle({"jsonrpc": "2.0", "id": 7, "method": "coisa/estranha"}, FakeExec())
    assert r["error"]["code"] == -32601


def test_missing_required_arg_is_tool_error():
    r = mcp_server.handle({"jsonrpc": "2.0", "id": 8, "method": "tools/call",
                           "params": {"name": "conversar", "arguments": {"modelo": "m1"}}}, FakeExec())
    assert r["result"]["isError"] is True


# ------------------------------------------------------------------ endpoint remoto /mcp

class Upstream:
    delay = 0

    def __call__(self, request):
        time.sleep(self.delay)
        if json.loads(request.content).get("stream"):
            evs = [{"choices": [{"index": 0, "delta": {"content": "resposta do modelo"}, "finish_reason": "stop"}]},
                   {"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 200}}]
            return httpx.Response(200, content="".join(f"data: {json.dumps(e)}\n\n" for e in evs) + "data: [DONE]\n\n")
        return httpx.Response(200, json={
            "id": "x", "object": "chat.completion", "model": "m",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "resposta do modelo"}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 200, "total_tokens": 300}})


@pytest.fixture
def client(tmp_path):
    app = create_app(data_dir=tmp_path, models_file=ROOT / "models.yaml", upstream_url="http://ollama:11434/v1",
                     upstream_key="tok-up", admin_key_sha256=ADMIN_SHA, transport=httpx.MockTransport(Upstream()))
    return TestClient(app)


def _key(c, usd=10.0):
    r = c.post("/admin/keys", json={"name": "cliente", "credits_usd": usd}, headers=A)
    assert r.status_code == 201, r.text
    return {"authorization": f"Bearer {r.json()['key']}"}


def test_mcp_requires_a_key(client):
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert r.status_code == 401


def test_mcp_initialize_and_list(client):
    auth = _key(client)
    r = client.post("/mcp", headers=auth, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert r.status_code == 200 and r.json()["result"]["serverInfo"]["name"] == "binary-abliterated"
    r = client.post("/mcp", headers=auth, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert {t["name"] for t in r.json()["result"]["tools"]} == {"conversar", "listar_modelos", "saldo", "criar_tarefa", "ver_tarefa", "cancelar_tarefa"}


def test_mcp_listar_modelos_lists_real_catalog(client):
    auth = _key(client)
    r = client.post("/mcp", headers=auth, json={"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "listar_modelos"}})
    assert MODEL in r.json()["result"]["content"][0]["text"]


def _sse_json(text):
    """Pega a última linha data: de uma resposta SSE e decodifica o JSON-RPC."""
    for line in text.splitlines():
        if line.startswith("data:"):
            return json.loads(line[5:].strip())
    raise AssertionError(f"sem evento data: em {text!r}")


def test_mcp_conversar_charges_and_returns_text(client):
    auth = _key(client, usd=10)
    # conversar chama o modelo: responde em SSE (keepalive) para o gateway não cortar (~100s)
    r = client.post("/mcp", headers=auth, json={"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                    "params": {"name": "conversar", "arguments": {"modelo": MODEL, "mensagem": "olá"}}})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert _sse_json(r.text)["result"]["content"][0]["text"] == "resposta do modelo"
    # descontou do saldo (100*0,30 + 200*0,90 = 210 micro-USD = 0,00021)
    assert client.get("/v1/balance", headers=auth).json()["balance_usd"] == pytest.approx(10 - 0.00021)


def test_mcp_notification_returns_202(client):
    auth = _key(client)
    r = client.post("/mcp", headers=auth, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert r.status_code == 202


def test_mcp_client_script_is_served(client):
    r = client.get("/mcp/client.py")
    assert r.status_code == 200 and "BINARY_API_KEY" in r.text and "def forward" in r.text


def test_mcp_conversar_longa_vira_tarefa(client, monkeypatch):
    """O cliente MCP desiste em ~60 s: antes disso devolvemos o id e a resposta continua no servidor."""
    auth = _key(client)
    call = lambda name, **a: _sse_or_json(client.post("/mcp", headers=auth, json={  # noqa: E731
        "jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": name, "arguments": a}}))
    monkeypatch.setattr(mcp_server, "MCP_WAIT", 0.3)
    monkeypatch.setattr(Upstream, "delay", 1.0)
    txt = call("conversar", modelo=MODEL, mensagem="oi")
    tid = txt.split("tarefa ")[1].split(".")[0]
    assert tid.startswith("tar_")
    assert "resposta do modelo" in call("ver_tarefa", id=tid)
    outra = _key(client)
    r = client.post("/mcp", headers=outra, json={"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                                                "params": {"name": "ver_tarefa", "arguments": {"id": tid}}})
    assert _sse_json(r.text)["result"]["isError"] is True  # tarefa de outra chave não aparece


def test_mcp_conversar_rapida_nao_guarda_nada(client):
    client.post("/mcp", headers=_key(client), json={"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {"name": "conversar", "arguments": {"modelo": MODEL, "mensagem": "olá"}}})
    assert client.app.state.store.q("SELECT COUNT(*) FROM tarefas")[0][0] == 0


def _sse_or_json(r):
    d = _sse_json(r.text) if r.headers["content-type"].startswith("text/event-stream") else r.json()
    return d["result"]["content"][0]["text"]


def test_conector_stdio_entrega_so_o_json_quando_a_resposta_vem_em_sse(monkeypatch):
    import importlib.util
    import io
    spec = importlib.util.spec_from_file_location("bx_mcp", ROOT / "connector" / "bx_mcp.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    resp = io.BytesIO(b': keepalive\n\n: keepalive\n\ndata: {"jsonrpc": "2.0", "id": 1, "result": {}}\n\n')
    resp.headers = {"Content-Type": "text/event-stream; charset=utf-8"}
    monkeypatch.setattr(mod.urllib.request, "urlopen", lambda *a, **k: resp)
    assert json.loads(mod.forward('{"jsonrpc":"2.0","id":1,"method":"tools/call"}')) == {"jsonrpc": "2.0", "id": 1, "result": {}}
