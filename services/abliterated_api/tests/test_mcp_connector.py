"""Conector MCP: núcleo do protocolo (puro) e o endpoint remoto POST /mcp."""
from __future__ import annotations

import hashlib
import json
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


def test_tools_list_has_the_three_tools():
    r = mcp_server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, FakeExec())
    names = {t["name"] for t in r["result"]["tools"]}
    assert names == {"conversar", "listar_modelos", "saldo"}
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
    def __call__(self, request):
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
    assert {t["name"] for t in r.json()["result"]["tools"]} == {"conversar", "listar_modelos", "saldo"}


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
