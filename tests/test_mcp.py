"""Ecossistema MCP: registro, política por papel, portão, config por agente e servidores próprios."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from mcp import Client, StdioServerParameters

from binary_ai_os import mcp_servers
from binary_ai_os.api import Settings, create_app
from binary_ai_os.mcp import (McpGate, McpServer, client_config, load_servers, matrix, role_mcp_problems,
                              server_problems)
from binary_ai_os.registry import Registry

ROOT = Path(__file__).resolve().parent.parent
SERVERS = load_servers(ROOT / "mcp" / "servers.yaml")
REG = Registry(ROOT / "roles", ROOT / "blueprints")
ADMIN, OPER, VIEW = "admin-key-0123456789", "oper-key-0123456789", "view-key-0123456789"
KEYS = f"root:admin:{ADMIN},ana:operator:{OPER},vic:viewer:{VIEW}"


def role(rid, **changes):
    return REG.roles[rid].model_copy(update=changes)


def test_registry_and_all_roles_are_valid():
    assert [p for s in SERVERS.values() for p in server_problems(s)] == []
    assert {r.id: role_mcp_problems(r, SERVERS) for r in REG.roles.values()} == {r: [] for r in REG.roles}
    assert all(r.mcp for r in REG.roles.values())  # todo agente tem seu ecossistema


def test_policy_violations():
    probs = lambda r: " | ".join(role_mcp_problems(r, SERVERS))  # noqa: E731
    # lê web e escreve
    assert "separe em dois papéis" in probs(role("qa_safety", mcp={**REG.roles["qa_safety"].mcp,
                                                                    "filesystem": ["write_file"]}))
    # lê web sem declarar
    assert "reads_untrusted_web" in probs(role("llm_engineer", mcp={"fetch": ["fetch"]}))
    # deploy sem can_deploy
    assert "can_deploy" in probs(role("llm_engineer", mcp={"flux": ["flux_deploy_app"]}))
    # admin nunca
    assert "admin" in probs(role("mlops", mcp={"flux": ["flux_generate_keys"]}))
    # obliterado no papel de segurança
    assert "obliterado" in probs(role("qa_safety", mcp={"baios-abliterated": ["balance"]}))
    # gasto sem orçamento
    b = REG.roles["polimata"].budget.model_copy(update={"usd": 0})
    assert "orçamento" in probs(role("polimata", budget=b))
    # inexistentes
    assert "inexistente" in probs(role("mlops", mcp={"nada": ["x"]}))
    assert "inexistente" in probs(role("mlops", mcp={"git": ["git_push_force"]}))


def test_server_problems():
    bad = McpServer(id="x", label="x", source="npm", package="pacote-sem-versao", transport="stdio", command=[],
                    tools={"t": "magic"})
    p = " | ".join(server_problems(bad))
    assert "acesso desconhecido" in p and "stdio sem comando" in p and "sem versão fixada" in p
    assert "http sem url" in " ".join(server_problems(McpServer(id="h", label="h", source="hosted",
                                                                transport="http", tools={})))


def test_gate_decisions_are_audited():
    log = []
    gate = McpGate(SERVERS, REG.roles, audit=lambda *a: log.append(a))
    assert gate.check("mlops", "flux", "flux_quote_app").allowed
    d = gate.check("mlops", "flux", "flux_deploy_app")
    assert not d.allowed and d.needs_approval
    assert gate.check("mlops", "flux", "flux_deploy_app", approval_id="apr_1").allowed
    assert gate.check("llm_engineer", "flux", "flux_quote_app").reason == "fora da allowlist do papel"
    assert gate.check("ninguem", "flux", "flux_quote_app").reason == "papel desconhecido"
    assert gate.check("mlops", "flux", "nao_existe").reason == "ferramenta desconhecida"
    assert [e[1] for e in log] == ["mcp_call_allowed", "mcp_call_denied", "mcp_call_allowed",
                                   "mcp_call_denied", "mcp_call_denied", "mcp_call_denied"]


def test_client_config_has_only_allowed_and_no_secrets(monkeypatch):
    env = {"HF_TOKEN": "hf_SEGREDO", "FLUX_MCP_URL": "https://flux.example/mcp"}
    cfg = client_config(REG.roles["mlops"], SERVERS, env=env, workspace="/ws/pl_1")
    assert set(cfg["mcpServers"]) == set(REG.roles["mlops"].mcp)
    assert "mcp__flux__flux_deploy_app" in cfg["allowedTools"] and cfg["needsApproval"] == [
        "mcp__flux__flux_deploy_app", "mcp__flux__flux_control_app"]
    assert "mcp__flux__flux_generate_keys" not in cfg["allowedTools"]
    assert cfg["mcpServers"]["flux"]["url"] == "https://flux.example/mcp"
    assert "/ws/pl_1" in cfg["mcpServers"]["git"]["args"]
    qa = client_config(REG.roles["qa_safety"], SERVERS, env=env)
    assert "hf_SEGREDO" not in json.dumps(qa) and qa["mcpServers"]["huggingface"]["headersFrom"]
    assert not any(t.startswith("mcp__filesystem") for t in qa["allowedTools"])
    rows = {r["role"]: r for r in matrix(REG.roles, SERVERS)}
    assert "untrusted_input" in rows["qa_safety"]["access"] and "write" not in rows["qa_safety"]["access"]


# ----------------------------------------------------------- servidores próprios (protocolo MCP real)
def run(coro):
    return asyncio.run(coro)


async def tools_of(server) -> set[str]:
    async with Client(server) as c:
        return {t.name for t in (await c.list_tools()).tools}


async def call(server, name, args=None) -> str:
    async with Client(server) as c:
        res = await c.call_tool(name, args or {})
        assert not res.is_error, res
        return res.content[0].text


@pytest.mark.parametrize("sid", ["baios-os", "baios-models", "baios-abliterated"])
def test_first_party_tools_match_registry(sid):
    assert run(tools_of(mcp_servers.SERVERS[sid](env={}))) == set(SERVERS[sid].tools)


def test_models_server_tools():
    def post(url, headers, json, timeout):
        return httpx.Response(200, json={"choices": [{"message": {"content": "olá"}}], "usage": {"total_tokens": 3}},
                              request=httpx.Request("POST", url))
    srv = mcp_servers.models_server(env={"AWS_BEARER_TOKEN_BEDROCK": "t", "BAIOS_OLLAMA_URL": "http://ollama:11434"}, post=post)
    models = json.loads(run(call(srv, "list_models")))
    assert any(m["id"] == "kimi-k3" and m["configured"] for m in models)
    r = json.loads(run(call(srv, "resolve_model", {"ref": "hf:a/b-abliterated-GGUF:Q4_K"})))
    assert r["abliterated"] is True
    spec = json.loads(run(call(srv, "flux_inference_spec", {"models": ["kimi-k3-distill-9b"]})))
    assert spec["sent"] is False and spec["estimate"]["usd_per_month"] > 0
    a = json.loads(run(call(srv, "ask_model", {"role": "polimata", "prompt": "oi"})))
    assert a == {"ok": True, "model": "qwen3.6-35b-a3b-abliterated", "tokens": 3, "provenance": "brain_output", "text": "olá"}
    off = mcp_servers.models_server(env={})
    assert json.loads(run(call(off, "ask_model", {"role": "polimata", "prompt": "oi"})))["ok"] is False


def test_os_server_uses_agent_key():
    seen = []

    def get(url, headers, timeout):
        seen.append((url, headers["x-api-key"]))
        data = [{"id": "pl_1", "title": "t", "stage": "MONITOR", "blueprint": "llm_gateway", "x": 1}] \
            if url.endswith("/os/pipelines") else {"ok": 1}
        return httpx.Response(200, json=data, request=httpx.Request("GET", url))
    srv = mcp_servers.os_server(env={"BAIOS_URL": "http://os:8800", "BAIOS_AGENT_KEY": "k"}, http=get)
    out = json.loads(run(call(srv, "list_pipelines")))
    assert out == [{"id": "pl_1", "title": "t", "stage": "MONITOR", "blueprint": "llm_gateway", "failure_reason": None}]
    run(call(srv, "get_evidence", {"pipeline_id": "pl_abc123"}))
    assert seen[-1] == ("http://os:8800/os/evidence/pl_abc123", "k")

    async def bad():
        async with Client(srv) as c:
            return await c.call_tool("get_pipeline", {"pipeline_id": "../../os/audit"})
    assert run(bad()).is_error


def test_abliterated_server():
    def get(url, headers, timeout):
        assert headers["authorization"] == "Bearer bx_k"
        return httpx.Response(200, json={"balance_usd": 4.2}, request=httpx.Request("GET", url))

    def post(url, headers, timeout, json):
        if "proibido" in json["messages"][0]["content"]:
            return httpx.Response(403, json={"detail": {"code": "policy_blocked"}}, request=httpx.Request("POST", url))
        return httpx.Response(200, json={"choices": [{"message": {"content": "sem recusa"}}], "usage": {"total_tokens": 5}},
                              request=httpx.Request("POST", url))
    srv = mcp_servers.abliterated_server(env={"ABLIT_URL": "http://api", "ABLIT_KEY": "bx_k"}, http_get=get, http_post=post)
    assert json.loads(run(call(srv, "balance")))["balance_usd"] == 4.2
    assert json.loads(run(call(srv, "abliterated_chat", {"prompt": "oi"})))["text"] == "sem recusa"
    blocked = json.loads(run(call(srv, "abliterated_chat", {"prompt": "proibido"})))
    assert blocked["ok"] is False and blocked["status"] == 403


def test_stdio_round_trip():
    params = StdioServerParameters(command=sys.executable, args=["-m", "binary_ai_os.mcp_servers", "baios-models"],
                                   cwd=str(ROOT), env={"PATH": "/usr/bin:/bin"})
    assert run(tools_of(params)) == set(SERVERS["baios-models"].tools)


def test_main_usage():
    with pytest.raises(SystemExit, match="uso"):
        mcp_servers.main(["nada"])


# ----------------------------------------------------------- API do OS
@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(Settings(data_dir=tmp_path / "d", api_keys=KEYS)))


def test_api_mcp(client):
    ov = client.get("/os/mcp", headers={"x-api-key": VIEW}).json()
    assert {s["id"] for s in ov["servers"]} == set(SERVERS) and all(r["problems"] == [] for r in ov["roles"])
    assert client.get("/os/roles/mlops/mcp-config", headers={"x-api-key": VIEW}).status_code == 403
    cfg = client.get("/os/roles/mlops/mcp-config", headers={"x-api-key": OPER}).json()
    assert "flux" in cfg["mcpServers"]
    assert client.get("/os/roles/nada/mcp-config", headers={"x-api-key": OPER}).status_code == 404
    r = client.post("/os/mcp/check", json={"role": "mlops", "server": "flux", "tool": "flux_deploy_app"},
                    headers={"x-api-key": OPER}).json()
    assert r["allowed"] is False and r["needs_approval"] is True
    assert client.post("/os/mcp/check", json={"role": "mlops", "server": "flux", "tool": "flux_deploy_app",
                                              "approval_id": "apr_fake", "pipeline_id": "pl_x"},
                       headers={"x-api-key": OPER}).status_code == 422
    audit = client.get("/os/audit?limit=5", headers={"x-api-key": ADMIN}).json()
    assert any(e["action"] == "mcp_call_denied" for e in audit)


def test_api_mcp_check_with_real_approval(client):
    from binary_ai_os.polimata import Idea
    orch = client.app.state.orchestrator
    p = orch.create(Idea(text="x"), actor="h")
    a = orch.request_approval(p.id, "deploy_live")
    orch.decide(p.id, True, actor="human:ana", approval_id=a.id)
    r = client.post("/os/mcp/check", json={"role": "mlops", "server": "flux", "tool": "flux_deploy_app",
                                           "pipeline_id": p.id, "approval_id": a.id}, headers={"x-api-key": OPER})
    assert r.json()["allowed"] is True
