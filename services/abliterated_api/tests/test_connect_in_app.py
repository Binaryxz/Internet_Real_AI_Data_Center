"""Conectar sem sair do app: OAuth dos servidores MCP, lista pública de servidores e Composio."""
from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app import connectors, mcp_oauth
from test_accounts import CSRF, signup
from test_api import A, Upstream, make
from test_connectors import fake_mcp

MCP, AS = "https://mcp.exemplo.com/mcp", "https://auth.exemplo.com"
ORIGIN = {"origin": "https://app.exemplo.com"}


class AuthServer:
    """Servidor MCP que exige login + servidor de autorização com registro automático e PKCE."""

    def __init__(self):
        self.challenge, self.refreshes, self.expires_in, self.valid, self.dcr = None, 0, 3600, {"tok-1"}, True
        self.mcp = fake_mcp({"somar": "42"})

    def post(self, url, headers=None, json=None, timeout=None):
        if (headers or {}).get("authorization", "").removeprefix("Bearer ") not in self.valid:
            return httpx.Response(401, headers={
                "www-authenticate": 'Bearer resource_metadata="https://mcp.exemplo.com/.well-known/prm", scope="ler"'})
        return self.mcp(url, headers=headers, json=json, timeout=timeout)

    def request(self, method, url, **kw):
        assert kw["follow_redirects"] is False
        if url == "https://mcp.exemplo.com/.well-known/prm":
            return httpx.Response(200, json={"resource": MCP, "authorization_servers": [AS]})
        if url == AS + "/.well-known/oauth-authorization-server":
            meta = {"issuer": AS, "authorization_endpoint": AS + "/authorize", "token_endpoint": AS + "/token",
                    "code_challenge_methods_supported": ["S256"]}
            return httpx.Response(200, json={**meta, **({"registration_endpoint": AS + "/register"} if self.dcr else {})})
        if url == AS + "/register":
            assert kw["json"]["redirect_uris"] == ["https://app.exemplo.com/static/oauth.html"]
            return httpx.Response(201, json={"client_id": "cli-1"})
        if url == AS + "/token":
            f = kw["data"]
            if f["grant_type"] == "refresh_token":
                assert f["refresh_token"] == "ref-1"
                self.refreshes += 1
                self.valid = {"tok-2"}
                return httpx.Response(200, json={"access_token": "tok-2", "expires_in": 3600})
            digest = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).rstrip(b"=").decode()
            assert digest == self.challenge and f["code"] == "cod"
            return httpx.Response(200, json={"access_token": "tok-1", "refresh_token": "ref-1", "expires_in": self.expires_in})
        return httpx.Response(404, json={})


@pytest.fixture
def srv(monkeypatch):
    s = AuthServer()
    monkeypatch.setattr(connectors.httpx, "post", s.post)
    monkeypatch.setattr(mcp_oauth.httpx, "request", s.request)
    return s


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setenv("ABLIT_SIGNUP_OPEN", "1")
    return make(tmp_path, Upstream())


def start(c, srv):
    r = c.post("/account/connectors", headers={**CSRF, **ORIGIN}, json={"name": "Notion", "url": MCP, "slug": "notion"})
    assert r.status_code == 202, r.text
    q = {k: v[0] for k, v in parse_qs(urlparse(r.json()["authorize_url"]).query).items()}
    srv.challenge = q["code_challenge"]
    assert q["resource"] == MCP and q["scope"] == "ler" and q["code_challenge_method"] == "S256"
    return q["state"]


def finish(c, state, **kw):
    return c.post("/account/connectors/oauth/finish", headers=CSRF, json={"state": state, "code": "cod", **kw})


def test_oauth_connects_without_token_pasting(c, srv):
    signup(c)
    state = start(c, srv)
    assert c.get("/account/connectors").json() == []  # só vira conector depois de autorizado
    r = finish(c, state, iss=AS)
    assert r.status_code == 201 and r.json()["tools"][0]["name"] == "somar"
    assert finish(c, state).status_code == 422  # o estado vale uma vez
    lst = c.get("/account/connectors")
    assert lst.json()[0]["oauth"] is True and "tok-1" not in lst.text and "ref-1" not in lst.text


def test_oauth_state_belongs_to_who_started(c, srv):
    signup(c)
    state = start(c, srv)
    c.post("/account/logout", headers=CSRF)
    signup(c, "outro@exemplo.com")
    r = finish(c, state)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "oauth_state"


def test_oauth_rejects_other_issuer(c, srv):
    signup(c)
    assert finish(c, start(c, srv), iss="https://mal.exemplo.com").status_code == 422


def test_oauth_token_is_refreshed_for_the_agent(c, srv):
    srv.expires_in = 5
    uid = signup(c)
    finish(c, start(c, srv))
    _tools, call = connectors.account_toolset(c.app.state.store, uid)
    assert call("somar", {}) == "42" and call("somar", {}) == "42"
    assert srv.refreshes == 1


def test_server_without_registration_asks_for_token(c, srv):
    srv.dcr = False
    signup(c)
    r = c.post("/account/connectors", headers=CSRF, json={"name": "x", "url": MCP})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "token_required"


def test_discovered_urls_pass_the_ssrf_guard():
    def check(u):
        return connectors.check_url(u, allow_local=False)
    with pytest.raises(connectors.ConnectorError):
        mcp_oauth.discover(MCP, 'Bearer resource_metadata="http://169.254.169.254/x"', check)
    for bad in ("http://127.0.0.1/x", "http://10.0.0.1/", "http://[::ffff:127.0.0.1]/", "http://0.0.0.0/", "http://100.64.0.1/"):
        with pytest.raises(connectors.ConnectorError):
            check(bad)


def test_registry_lists_only_remote_servers(c, monkeypatch):
    def get(url, params=None, timeout=None):
        return httpx.Response(200, request=httpx.Request("GET", url), json={"metadata": {}, "servers": [
            {"server": {"name": "a/local", "description": "só local"}},
            {"server": {"name": "a/remoto", "title": "Remoto", "remotes": [{"type": "streamable-http", "url": MCP}]}},
            {"server": {"name": "a/molde", "remotes": [{"type": "streamable-http", "url": "https://{x}.com/mcp"}]}}]})
    monkeypatch.setattr(connectors.httpx, "get", get)
    d = c.get("/public/mcp-servers?q=rem").json()
    assert [x["name"] for x in d["items"]] == ["Remoto"] and d["next_cursor"] is None


# ------------------------------------------------------------------ Composio
class FakeComposio:
    def __init__(self):
        self.users, self.active, self.seen = {}, {}, []

    def __call__(self, req):
        path, body = req.url.path.removeprefix("/api/v3.1"), json.loads(req.content or b"{}")
        self.seen.append((req.method, path, body))
        if req.headers.get("x-api-key") != "ck_boa":
            return httpx.Response(401, json={"error": {"message": "Invalid API key"}})
        if path == "/toolkits":
            return httpx.Response(200, json={"items": []})
        if path == "/tool_router/session":
            sid = f"trs_{len(self.users)}"
            self.users[sid] = body["user_id"]
            return httpx.Response(201, json={"session_id": sid})
        if path == "/tools":
            return httpx.Response(200, json={"items": [{"slug": "GMAIL_SEND_EMAIL", "description": "envia",
                                                       "toolkit": {"name": "Gmail"}, "input_parameters": {"type": "object"}}]})
        if path.startswith("/connected_accounts/"):
            self.active.clear()
            return httpx.Response(200, json={"success": True})
        sid = path.split("/")[3]
        if path.endswith("/link"):
            self.active[sid] = body["toolkit"]
            return httpx.Response(201, json={"redirect_url": "https://connect.composio.dev/link/x"})
        if path.endswith("/toolkits"):
            t = self.active.get(sid)
            return httpx.Response(200, json={"next_cursor": None, "items": [
                {"slug": t, "name": "Gmail", "connected_account": {"id": "ca_1", "status": "ACTIVE"}}] if t else []})
        if path.endswith("/execute"):
            return httpx.Response(200, json={"result_type": "completed", "data": {"ok": True}, "error": None})
        return httpx.Response(404, json={})


@pytest.fixture
def cx(c):
    f = FakeComposio()
    c.app.state.composio.http = httpx.Client(transport=httpx.MockTransport(f))
    return f


def test_composio_list_works_without_key_but_connect_says_why(c, cx):
    d = c.get("/public/composio/toolkits").json()
    assert d["configured"] is False and d["total"] > 2000 and d["items"][0]["slug"] == "gmail"
    assert c.get("/public/composio/toolkits?q=notion").json()["items"][0]["slug"] == "notion"
    signup(c)
    r = c.post("/account/composio/connect", headers=CSRF, json={"toolkit": "gmail"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "composio_off"


def test_composio_key_is_checked_and_never_returned(c, cx):
    assert c.post("/admin/composio", json={"api_key": "ck_ruim"}, headers=A).status_code == 422
    assert c.post("/admin/composio", json={"api_key": "ck_boa"}).status_code == 401  # só o operador
    r = c.post("/admin/composio", json={"api_key": "ck_boa"}, headers=A)
    assert r.json() == {"configured": True} and "ck_boa" not in c.get("/admin/composio", headers=A).text


def test_composio_connect_use_and_isolation(c, cx):
    c.post("/admin/composio", json={"api_key": "ck_boa"}, headers=A)
    uid = signup(c)
    r = c.post("/account/composio/connect", headers={**CSRF, **ORIGIN}, json={"toolkit": "gmail"})
    assert r.json()["authorize_url"].startswith("https://connect.composio.dev/")
    link = next(b for m, p, b in cx.seen if p.endswith("/link"))
    assert link["callback_url"] == "https://app.exemplo.com/static/oauth.html?via=composio"
    assert c.get("/account/composio").json()["connected"][0]["slug"] == "gmail"
    tools, call = c.app.state.composio.toolset(uid)
    assert tools[0]["nome"] == "GMAIL_SEND_EMAIL" and '"ok": true' in call("GMAIL_SEND_EMAIL", {"to": "x"})
    assert "desconhecida" in call("SLACK_X", {})
    c.post("/account/logout", headers=CSRF)
    other = signup(c, "outro@exemplo.com")
    assert c.get("/account/composio").json()["connected"] == []
    assert c.app.state.composio.toolset(other)[0] == []
    assert c.delete("/account/composio/gmail", headers=CSRF).status_code == 404
    assert cx.active  # a conexão do primeiro continua
