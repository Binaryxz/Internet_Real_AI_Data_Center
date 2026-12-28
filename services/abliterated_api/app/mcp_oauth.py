"""OAuth dos servidores MCP: o cliente clica em "Conectar", autoriza numa janela e volta pro nosso app.

Segue a especificação de autorização do MCP: descobre o servidor de autorização (RFC 9728 e RFC 8414),
registra o nosso app na hora (RFC 7591), usa PKCE S256 (RFC 7636) e renova o token sozinho. O cliente nunca
cola token. O que fica guardado (token e refresh) mora só no banco e a API nunca devolve.

Toda URL descoberta passa pela mesma guarda de SSRF dos conectores, e nenhum redirecionamento é seguido.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import threading
import time
from collections.abc import Callable
from urllib.parse import urlencode, urlparse

import httpx

TIMEOUT = 20.0
PENDING_TTL = 900      # 15 min para o cliente terminar a autorização
REFRESH_MARGIN = 60    # renova um minuto antes de vencer
CLIENT_NAME = "Binary AI OS"
_refresh_lock = threading.Lock()


class OAuthError(Exception):
    """Falha na autorização. `code` vira o código de erro da nossa API."""

    def __init__(self, message: str, code: str = "oauth_failed"):
        super().__init__(message)
        self.code = code


Check = Callable[[str], str]


def _json(method: str, url: str, check: Check, **kw) -> tuple[int, dict]:
    try:
        r = httpx.request(method, check(url), timeout=TIMEOUT, follow_redirects=False, **kw)
    except httpx.HTTPError as e:
        raise OAuthError(f"sem resposta do servidor de autorização ({type(e).__name__})") from e
    try:
        data = r.json()
    except ValueError:
        data = {}
    return r.status_code, data if isinstance(data, dict) else {}


def _origin(url: str) -> str:
    u = urlparse(url)
    return f"{u.scheme}://{u.netloc}"


def challenge_params(header: str | None) -> dict:
    """Parâmetros do WWW-Authenticate (resource_metadata, scope...)."""
    return {k.lower(): v for k, v in re.findall(r'([A-Za-z_]+)="([^"]*)"', header or "")}


def discover(url: str, challenge: str | None, check: Check) -> dict:
    """Metadados do servidor de autorização do servidor MCP em `url`."""
    params = challenge_params(challenge)
    origin, path = _origin(url), urlparse(url).path.rstrip("/")
    tries = [params.get("resource_metadata"), f"{origin}/.well-known/oauth-protected-resource{path}",
             f"{origin}/.well-known/oauth-protected-resource"]
    prm: dict = {}
    for t in dict.fromkeys(x for x in tries if x):
        status, data = _json("GET", t, check)
        if status == 200 and data.get("authorization_servers"):
            prm = data
            break
    servers = prm.get("authorization_servers") or [origin]
    issuer = str(servers[0]).rstrip("/")
    iorigin, ipath = _origin(issuer), urlparse(issuer).path.rstrip("/")
    meta: dict = {}
    for t in dict.fromkeys([f"{iorigin}/.well-known/oauth-authorization-server{ipath}",
                            f"{iorigin}/.well-known/openid-configuration{ipath}",
                            f"{issuer}/.well-known/openid-configuration",
                            f"{iorigin}/.well-known/oauth-authorization-server"]):
        status, data = _json("GET", t, check)
        if status == 200 and data.get("authorization_endpoint") and data.get("token_endpoint"):
            meta = data
            break
    if not meta:
        raise OAuthError("este servidor pede login, mas não publica como autorizar. Use um token.", "token_required")
    if "S256" not in (meta.get("code_challenge_methods_supported") or ["S256"]):
        raise OAuthError("o servidor de autorização não aceita PKCE S256. Use um token.", "token_required")
    if not meta.get("registration_endpoint"):
        raise OAuthError("este serviço não aceita registro automático de apps. Use um token.", "token_required")
    scope = params.get("scope") or " ".join(prm.get("scopes_supported") or [])
    return {"issuer": meta.get("issuer") or issuer, "authorize": meta["authorization_endpoint"],
            "token": meta["token_endpoint"], "register": meta["registration_endpoint"],
            "iss_param": bool(meta.get("authorization_response_iss_parameter_supported")),
            "methods": meta.get("token_endpoint_auth_methods_supported") or [],
            "resource": prm.get("resource") or url, "scope": scope}


def register(meta: dict, redirect_uri: str, check: Check) -> dict:
    methods = meta["methods"]
    method = "none" if not methods or "none" in methods else (
        "client_secret_post" if "client_secret_post" in methods else "client_secret_basic")
    body = {"client_name": CLIENT_NAME, "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
            "token_endpoint_auth_method": method}
    if meta.get("scope"):
        body["scope"] = meta["scope"]
    status, data = _json("POST", meta["register"], check, json=body)
    if status not in (200, 201) or not data.get("client_id"):
        why = data.get("error_description") or data.get("error") or f"HTTP {status}"
        raise OAuthError(f"o serviço recusou registrar o nosso app: {str(why)[:200]}. Use um token.", "token_required")
    return {"client_id": data["client_id"], "client_secret": data.get("client_secret"),
            "method": data.get("token_endpoint_auth_method") or method}


def begin(store, user_id: str, *, name: str, slug: str, url: str, challenge: str | None, redirect_uri: str,
          check: Check) -> str:
    """Prepara a autorização e devolve o endereço que a janela do cliente deve abrir."""
    meta = discover(url, challenge, check)
    check(meta["authorize"])  # nunca devolver javascript: ou host interno pro navegador
    meta.update(register(meta, redirect_uri, check))
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    now = time.time()
    store.q("DELETE FROM mcp_oauth_pending WHERE created<?", (now - PENDING_TTL,))
    store.q("INSERT INTO mcp_oauth_pending (state, user_id, name, slug, url, redirect_uri, verifier, meta, created) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (hashlib.sha256(state.encode()).hexdigest(), user_id, name, slug, url, redirect_uri, verifier,
             json.dumps(meta), now))
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    q = {"response_type": "code", "client_id": meta["client_id"], "redirect_uri": redirect_uri, "state": state,
         "code_challenge": digest, "code_challenge_method": "S256", "resource": meta["resource"]}
    if meta.get("scope"):
        q["scope"] = meta["scope"]
    return meta["authorize"] + ("&" if "?" in meta["authorize"] else "?") + urlencode(q)


def _token(meta: dict, form: dict, check: Check) -> dict:
    form = {**form, "client_id": meta["client_id"], "resource": meta["resource"]}
    kw: dict = {}
    if meta.get("client_secret"):
        if meta.get("method") == "client_secret_basic":
            kw["auth"] = (meta["client_id"], meta["client_secret"])
        else:
            form["client_secret"] = meta["client_secret"]
    status, data = _json("POST", meta["token"], check, data=form, headers={"accept": "application/json"}, **kw)
    if status != 200 or not data.get("access_token"):
        why = data.get("error_description") or data.get("error") or f"HTTP {status}"
        raise OAuthError(f"o serviço recusou a autorização: {str(why)[:200]}")
    exp = data.get("expires_in")
    return {"access": data["access_token"], "refresh": data.get("refresh_token"),
            "expires": time.time() + float(exp) if exp else None}


def finish(store, user_id: str, *, state: str, code: str, iss: str | None, check: Check) -> dict:
    """Troca o código por token. O estado só vale para a conta que começou, e uma única vez."""
    sid = hashlib.sha256(state.encode()).hexdigest()
    got = store.q("SELECT user_id, name, slug, url, redirect_uri, verifier, meta, created FROM mcp_oauth_pending "
                  "WHERE state=?", (sid,))
    if not got or got[0][0] != user_id or time.time() - got[0][7] > PENDING_TTL:
        raise OAuthError("autorização vencida ou de outra conta. Clique em Conectar de novo.", "oauth_state")
    store.q("DELETE FROM mcp_oauth_pending WHERE state=?", (sid,))
    _u, name, slug, url, redirect_uri, verifier, meta_json, _c = got[0]
    meta = json.loads(meta_json)
    if (iss and iss != meta["issuer"]) or (meta["iss_param"] and not iss):
        raise OAuthError("a resposta veio de outro servidor de autorização.", "oauth_state")
    tok = _token(meta, {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
                        "code_verifier": verifier}, check)
    return {"name": name, "slug": slug, "url": url, "token": tok["access"],
            "oauth": json.dumps({"meta": meta, "refresh": tok["refresh"], "expires": tok["expires"]})}


def fresh_token(store, cid: str, token: str | None, oauth_json: str | None, check: Check) -> str | None:
    """Token válido do conector: renova e grava se estiver perto de vencer. Sem OAuth, devolve o que há."""
    if not oauth_json:
        return token
    def due(d: dict) -> bool:
        return bool(d.get("expires") and d.get("refresh")) and d["expires"] - time.time() <= REFRESH_MARGIN

    if not due(json.loads(oauth_json)):
        return token
    with _refresh_lock:  # o refresh costuma valer uma vez só: quem chega depois relê o token já renovado
        got = store.q("SELECT token, oauth_json FROM account_connectors WHERE id=?", (cid,))
        token, data = (got[0][0], json.loads(got[0][1])) if got else (token, json.loads(oauth_json))
        if not due(data):
            return token
        tok = _token(data["meta"], {"grant_type": "refresh_token", "refresh_token": data["refresh"]}, check)
        data.update(refresh=tok["refresh"] or data["refresh"], expires=tok["expires"])
        store.q("UPDATE account_connectors SET token=?, oauth_json=? WHERE id=?",
                (tok["access"], json.dumps(data), cid))
        return tok["access"]


def init(store) -> None:
    store.q("CREATE TABLE IF NOT EXISTS mcp_oauth_pending (state TEXT PRIMARY KEY, user_id TEXT, name TEXT, slug TEXT, "
            "url TEXT, redirect_uri TEXT, verifier TEXT, meta TEXT, created REAL)")
