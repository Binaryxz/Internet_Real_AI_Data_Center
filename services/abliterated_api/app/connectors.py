"""Conectores: ferramentas externas (MCP) que o agente contínuo do cliente pode chamar.

O cliente liga qualquer servidor MCP (Streamable HTTP) sem sair do nosso app: escolhe na lista, autoriza na
janela do serviço (OAuth, app/mcp_oauth.py) e volta. O agente passa a enxergar e chamar as ferramentas dele.
Os apps do Composio ficam em app/composio.py.

O que FAZ:
  - guarda os conectores da conta (URL do servidor MCP + token opcional) e as ferramentas que ele expõe;
  - fala o protocolo MCP (JSON-RPC 2.0 por HTTP: initialize → tools/list → tools/call), igual ao nosso
    próprio servidor em app/mcp_server.py, só que como CLIENTE;
  - monta um "toolset" para o agente: a lista de ferramentas (para o prompt) e um `call_tool` que executa.

O que NÃO faz: não guarda nada da conversa (sem logs, como o resto da API); o token do conector fica
no banco e a API NUNCA o devolve (igual às chaves de pagamento). O agente usa ReAct em texto (o modelo
escreve `CHAMAR: {json}`), então funciona com qualquer modelo obliterado, inclusive em CPU.
"""
from __future__ import annotations

import ipaddress
import json
import secrets
import socket
import time
from collections.abc import Callable
from urllib.parse import urlparse

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import mcp_oauth

PROTOCOL_VERSION = "2024-11-05"
CLIENT_INFO = {"name": "binary-abliterated-agent", "title": "Binary AI OS · Agente", "version": "1.0.0"}

MCP_TIMEOUT = 25.0          # um passo de ferramenta não pode travar o agente
MAX_RESULT_CHARS = 8000     # corta resultado gigante antes de voltar pro modelo
MAX_TOOLS = 24              # teto de ferramentas que o agente enxerga de uma vez

# Destaques: servidores MCP remotos oficiais. `auth`: "none" liga direto; "oauth" abre a janela de login do
# serviço e volta pro app (app/mcp_oauth.py). Só entram aqui serviços que aceitam registrar o nosso app sozinhos
# (conferido um a um); os que exigem aprovação do fornecedor (GitHub, Figma, Vercel...) ficam pelo Composio.
def _c(slug, name, category, auth, url, description):
    return {"slug": slug, "name": name, "category": category, "auth": auth, "url": url, "description": description}


CATALOG = [
    _c("notion", "Notion", "Produtividade", "oauth", "https://mcp.notion.com/mcp",
       "Páginas e bancos de dados do Notion."),
    _c("linear", "Linear", "Produtividade", "oauth", "https://mcp.linear.app/mcp",
       "Tarefas e projetos."),
    _c("atlassian", "Jira e Confluence", "Produtividade", "oauth", "https://mcp.atlassian.com/v1/mcp",
       "Chamados do Jira e páginas do Confluence."),
    _c("clickup", "ClickUp", "Produtividade", "oauth", "https://mcp.clickup.com/mcp",
       "Tarefas, listas e documentos."),
    _c("monday", "monday.com", "Produtividade", "oauth", "https://mcp.monday.com/mcp",
       "Quadros e itens de trabalho."),
    _c("todoist", "Todoist", "Produtividade", "oauth", "https://ai.todoist.net/mcp",
       "Lista de tarefas."),
    _c("airtable", "Airtable", "Dados", "oauth", "https://mcp.airtable.com/mcp",
       "Bases e registros."),
    _c("sentry", "Sentry", "Código", "oauth", "https://mcp.sentry.dev/mcp",
       "Erros e issues do seu projeto."),
    _c("supabase", "Supabase", "Código", "oauth", "https://mcp.supabase.com/mcp",
       "Banco de dados e projetos."),
    _c("neon", "Neon", "Código", "oauth", "https://mcp.neon.tech/mcp",
       "Postgres sem servidor."),
    _c("posthog", "PostHog", "Dados", "oauth", "https://mcp.posthog.com/mcp",
       "Análise de produto."),
    _c("paypal", "PayPal", "Pagamentos", "oauth", "https://mcp.paypal.com/mcp",
       "Faturas e pagamentos."),
    _c("canva", "Canva", "Design", "oauth", "https://mcp.canva.com/mcp",
       "Criações e modelos."),
    _c("miro", "Miro", "Design", "oauth", "https://mcp.miro.com",
       "Quadros brancos."),
    _c("webflow", "Webflow", "Sites", "oauth", "https://mcp.webflow.com/mcp",
       "Sites e conteúdo."),
    _c("wix", "Wix", "Sites", "oauth", "https://mcp.wix.com/mcp",
       "Sites e lojas."),
    _c("exa", "Exa", "Busca", "none", "https://mcp.exa.ai/mcp",
       "Busca na web para agentes."),
    _c("deepwiki", "DeepWiki", "Busca", "none", "https://mcp.deepwiki.com/mcp",
       "Perguntas sobre repositórios públicos."),
    _c("context7", "Context7", "Busca", "none", "https://mcp.context7.com/mcp",
       "Documentação de bibliotecas."),
    _c("huggingface", "Hugging Face", "Busca", "none", "https://huggingface.co/mcp",
       "Modelos, datasets e Spaces."),
    _c("microsoft-learn", "Microsoft Learn", "Busca", "none", "https://learn.microsoft.com/api/mcp",
       "Documentação da Microsoft."),
    _c("cloudflare-docs", "Cloudflare Docs", "Busca", "none", "https://docs.mcp.cloudflare.com/mcp",
       "Documentação da Cloudflare."),
]
CATALOG_SLUGS = {c["slug"] for c in CATALOG} | {"remote", "registry"}
REGISTRY = "https://registry.modelcontextprotocol.io/v0/servers"


class ConnectorError(Exception):
    """Falha ao falar com o servidor MCP do conector (rede, protocolo, ferramenta)."""

    def __init__(self, message: str, *, status: int | None = None, challenge: str | None = None):
        super().__init__(message)
        self.status, self.challenge = status, challenge


class ConnectorIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=8, max_length=400)
    token: str | None = Field(default=None, max_length=4000)
    slug: str = Field(default="remote", max_length=40)


class OAuthFinishIn(BaseModel):
    state: str = Field(min_length=8, max_length=200)
    code: str = Field(min_length=1, max_length=4000)
    iss: str | None = Field(default=None, max_length=400)


class ToolCallIn(BaseModel):
    tool: str = Field(min_length=1, max_length=120)
    args: dict = Field(default_factory=dict)


# --------------------------------------------------------------------- guarda de SSRF
# A rede do Flux já limita a saída; esta guarda bloqueia os alvos internos óbvios (metadados de nuvem,
# loopback em produção). Em teste/dev, ALLOW_LOCAL deixa o loopback passar (servidor MCP falso local).
_BLOCK_ALWAYS = {"169.254.169.254", "metadata.google.internal"}


def _resolve_ips(host: str) -> list[str]:
    try:
        return [ai[4][0] for ai in socket.getaddrinfo(host, None)]
    except OSError:
        return []


def check_url(url: str, *, allow_local: bool) -> str:
    """Valida o esquema e barra alvos internos. Devolve a URL normalizada ou levanta ConnectorError."""
    u = urlparse(url.strip())
    if u.scheme not in ("http", "https"):
        raise ConnectorError("use http(s)://")
    host = (u.hostname or "").lower()
    if not host or host in _BLOCK_ALWAYS:
        raise ConnectorError("host não permitido")
    ips = _resolve_ips(host)
    for ip in ips:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if ip in _BLOCK_ALWAYS:
            raise ConnectorError("host não permitido")
        addr = getattr(addr, "ipv4_mapped", None) or addr
        if addr.is_link_local or (not addr.is_global and not allow_local):
            raise ConnectorError("endereço interno não é permitido")
    return u.geturl()


# --------------------------------------------------------------------- cliente MCP (HTTP)
Post = Callable[..., httpx.Response]


def _parse(resp: httpx.Response) -> dict:
    """Lê a resposta JSON-RPC: pode vir como JSON puro ou como SSE (text/event-stream)."""
    ct = resp.headers.get("content-type", "")
    body = resp.text
    if "text/event-stream" in ct:
        last = None
        for line in body.splitlines():
            line = line.strip()
            if line.startswith("data:"):
                chunk = line[5:].strip()
                if chunk and chunk != "[DONE]":
                    try:
                        last = json.loads(chunk)
                    except json.JSONDecodeError:
                        pass
        if last is None:
            raise ConnectorError("resposta SSE vazia do servidor MCP")
        return last
    try:
        return resp.json()
    except json.JSONDecodeError as e:
        raise ConnectorError("resposta não-JSON do servidor MCP") from e


def _headers(token: str | None, session: str | None) -> dict:
    h = {"content-type": "application/json", "accept": "application/json, text/event-stream",
         "mcp-protocol-version": PROTOCOL_VERSION}
    if token:
        h["authorization"] = token if token.lower().startswith("bearer ") else f"Bearer {token}"
    if session:
        h["mcp-session-id"] = session
    return h


def _rpc(post: Post, url: str, token: str | None, session: str | None, method: str,
         params: dict | None, *, notify: bool = False) -> tuple[dict | None, str | None]:
    msg = {"jsonrpc": "2.0", "method": method}
    if not notify:
        msg["id"] = secrets.token_hex(4)
    if params is not None:
        msg["params"] = params
    try:
        resp = post(url, headers=_headers(token, session), json=msg, timeout=MCP_TIMEOUT)
    except httpx.HTTPError as e:
        raise ConnectorError(f"não consegui falar com o servidor MCP: {e}") from e
    new_session = resp.headers.get("mcp-session-id") or session
    if resp.status_code >= 400:
        raise ConnectorError(f"servidor MCP respondeu {resp.status_code}", status=resp.status_code,
                             challenge=resp.headers.get("www-authenticate"))
    if notify or resp.status_code == 202 or not (resp.text or "").strip():
        return None, new_session
    data = _parse(resp)
    if isinstance(data, dict) and data.get("error"):
        raise ConnectorError(str(data["error"].get("message") or data["error"]))
    return (data.get("result") if isinstance(data, dict) else None), new_session


def _open(post: Post, url: str, token: str | None) -> tuple[str | None, dict]:
    """Handshake MCP (initialize + initialized). Devolve (mcp-session-id, serverInfo)."""
    res, session = _rpc(post, url, token, None, "initialize", {
        "protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": CLIENT_INFO})
    server = (res or {}).get("serverInfo") or {}
    try:
        _none, session = _rpc(post, url, token, session, "notifications/initialized", None, notify=True)
    except ConnectorError:
        pass  # alguns servidores não aceitam a notificação; segue mesmo assim
    return session, server


def _norm_tools(result: dict | None) -> list[dict]:
    out = []
    for t in (result or {}).get("tools", []) or []:
        if not isinstance(t, dict) or not t.get("name"):
            continue
        out.append({"name": str(t["name"])[:120],
                    "description": str(t.get("description") or "")[:500],
                    "schema": t.get("inputSchema") or t.get("input_schema") or {"type": "object"}})
        if len(out) >= MAX_TOOLS:
            break
    return out


def probe(url: str, token: str | None = None, *, post: Post | None = None) -> dict:
    """Conecta no servidor MCP e devolve {server, tools:[...]}. Levanta ConnectorError em falha."""
    post = post or httpx.post
    session, server = _open(post, url, token)
    result, _ = _rpc(post, url, token, session, "tools/list", {})
    return {"server": server, "tools": _norm_tools(result)}


def _result_text(result: dict | None) -> str:
    content = (result or {}).get("content") or []
    parts = []
    for c in content:
        if isinstance(c, dict) and c.get("type") == "text":
            parts.append(c.get("text") or "")
        elif isinstance(c, dict):
            parts.append(json.dumps(c, ensure_ascii=False))
    txt = "\n".join(p for p in parts if p) or json.dumps(result, ensure_ascii=False)
    if (result or {}).get("isError"):
        txt = f"[erro da ferramenta] {txt}"
    return txt[:MAX_RESULT_CHARS]


def call(url: str, token: str | None, name: str, args: dict, *, post: Post | None = None) -> str:
    """Chama uma ferramenta do servidor MCP e devolve o texto do resultado (cortado)."""
    post = post or httpx.post
    session, _server = _open(post, url, token)
    result, _ = _rpc(post, url, token, session, "tools/call", {"name": name, "arguments": args or {}})
    return _result_text(result)


# --------------------------------------------------------------------- toolset para o agente
def account_toolset(store, user_id: str, *, post: Post | None = None, allow_local: bool = False):
    """Monta (tools, call_tool) a partir dos conectores LIGADOS da conta.

    `tools` é uma lista [{nome, descricao, schema}] para o prompt do agente (nomes já sem colisão).
    `call_tool(nome, args)` executa ao vivo no servidor MCP certo e devolve texto (nunca levanta).
    """
    rows = store.q("SELECT id, name, url, token, tools_json, oauth_json FROM account_connectors "
                   "WHERE user_id=? AND enabled=1 ORDER BY created", (user_id,))
    tools: list[dict] = []
    dispatch: dict[str, tuple] = {}  # nome_exposto -> (id, url, tool_real, token, oauth)
    for cid, cname, url, token, tools_json, oauth_json in rows:
        try:
            cached = json.loads(tools_json or "[]")
        except json.JSONDecodeError:
            cached = []
        for t in cached:
            raw = t.get("name")
            if not raw:
                continue
            exposed = raw if raw not in dispatch else f"{raw}#{len(dispatch)}"
            if len(tools) >= MAX_TOOLS:
                break
            tools.append({"nome": exposed, "descricao": f"({cname}) {t.get('description') or ''}".strip(),
                          "schema": t.get("schema") or {"type": "object"}})
            dispatch[exposed] = (cid, url, raw, token, oauth_json)

    def call_tool(nome: str, args: dict) -> str:
        if nome not in dispatch:
            return f"Erro: ferramenta desconhecida '{nome}'."
        cid, url, real, token, oauth_json = dispatch[nome]
        try:
            if oauth_json:  # o token pode ter sido renovado por outra chamada: lê o atual
                got = store.q("SELECT token, oauth_json FROM account_connectors WHERE id=?", (cid,))
                token = mcp_oauth.fresh_token(store, cid, *(got[0] if got else (token, None)),
                                              lambda u: check_url(u, allow_local=allow_local))
            return call(url, token, real, args or {}, post=post)
        except (ConnectorError, mcp_oauth.OAuthError) as e:
            return f"Erro ao chamar '{nome}': {e}"

    return tools, call_tool


def merge_toolsets(*pairs):
    """Junta vários (tools, call_tool) num só. Nomes repetidos ganham sufixo; cada nome vai pro
    call_tool de origem. Usado pra somar o navegador embutido com os conectores da conta."""
    tools: list[dict] = []
    dispatch: dict[str, Callable[[str, dict], str]] = {}
    seen: set[str] = set()
    for pair in pairs:
        if not pair:
            continue
        ptools, pcall = pair
        if not ptools or not pcall:
            continue
        for t in ptools:
            nome = t.get("nome")
            if not nome:
                continue
            exposed = nome if nome not in seen else f"{nome}#{len(dispatch)}"
            seen.add(exposed)
            tools.append({**t, "nome": exposed})
            dispatch[exposed] = (pcall, nome)

    def call_tool(nome: str, args: dict) -> str:
        if nome not in dispatch:
            return f"Erro: ferramenta desconhecida '{nome}'."
        pcall, real = dispatch[nome]
        return pcall(real, args or {})

    return tools, call_tool


# --------------------------------------------------------------------- rotas
def return_url(request: Request) -> str:
    """Página nossa para onde a janela de autorização volta. O navegador manda Origin em todo POST."""
    origin = request.headers.get("origin") or ""
    base = origin if origin.startswith(("http://", "https://")) else str(request.base_url)
    return base.rstrip("/") + "/static/oauth.html"


def mount(app: FastAPI, *, store, current_user, csrf, allow_local: bool = False, post: Post | None = None) -> None:
    store.q("CREATE TABLE IF NOT EXISTS account_connectors (id TEXT PRIMARY KEY, user_id TEXT, slug TEXT, "
            "name TEXT, url TEXT, token TEXT, tools_json TEXT, enabled INTEGER DEFAULT 1, created REAL)")
    if "oauth_json" not in {r[1] for r in store.q("PRAGMA table_info(account_connectors)")}:
        store.q("ALTER TABLE account_connectors ADD COLUMN oauth_json TEXT")
    mcp_oauth.init(store)
    registry_cache: dict[tuple, tuple[dict, float]] = {}

    def check(u: str) -> str:
        return check_url(u, allow_local=allow_local)

    def save(user_id: str, slug: str, name: str, url: str, token: str | None, probed: dict,
             oauth_json: str | None = None) -> dict:
        cid = "con_" + secrets.token_hex(6)
        store.q("INSERT INTO account_connectors (id, user_id, slug, name, url, token, tools_json, enabled, created, "
                "oauth_json) VALUES (?,?,?,?,?,?,?,1,?,?)",
                (cid, user_id, slug, name, url, token, json.dumps(probed["tools"], ensure_ascii=False), time.time(),
                 oauth_json))
        return {"id": cid, "name": name, "server": probed["server"], "tools": probed["tools"]}

    def token_of(r: tuple) -> str | None:
        """Token atual do conector (renovado se for OAuth e estiver vencendo)."""
        return mcp_oauth.fresh_token(store, r[0], r[4], r[8], check)

    def row(r: tuple, tools: list | None = None) -> dict:
        try:
            cached = tools if tools is not None else json.loads(r[5] or "[]")
        except (json.JSONDecodeError, IndexError):
            cached = []
        return {"id": r[0], "slug": r[1], "name": r[2], "url": r[3], "has_token": bool(r[4]),
                "oauth": bool(r[8]), "enabled": bool(r[6]), "created": r[7],
                "tools": [{"name": t.get("name"), "description": t.get("description")} for t in cached],
                "tool_count": len(cached)}

    def find(user: dict, cid: str) -> tuple:
        got = store.q("SELECT id, slug, name, url, token, tools_json, enabled, created, oauth_json FROM account_connectors "
                      "WHERE id=? AND user_id=?", (cid, user["id"]))
        if not got:
            raise HTTPException(404, {"code": "connector_not_found"})
        return got[0]

    @app.get("/public/connectors")
    def catalog():
        cats = []
        for c in CATALOG:
            cat = c.get("category", "Geral")
            if cat not in cats:
                cats.append(cat)
        return {"catalog": CATALOG, "categories": cats}

    @app.get("/public/mcp-servers")
    def mcp_servers(q: str = "", cursor: str = ""):
        """Lista pública de servidores MCP remotos (registro oficial do protocolo), buscável dentro do app."""
        q, cursor = q.strip()[:80], cursor[:300]
        hit = registry_cache.get((q, cursor))
        if hit and time.time() - hit[1] < 900:
            return hit[0]
        items, seen, nxt = [], set(), cursor or None
        for _ in range(4):  # muitos registros só rodam na máquina do usuário: pula até juntar uma página
            params = {"limit": 60, "version": "latest", **({"search": q} if q else {}), **({"cursor": nxt} if nxt else {})}
            try:
                r = httpx.get(REGISTRY, params=params, timeout=15)
                r.raise_for_status()
                data = r.json()
            except (httpx.HTTPError, ValueError) as e:
                if items:
                    break
                raise HTTPException(503, {"code": "registry_unavailable",
                                          "message": "a lista de servidores MCP não respondeu agora"}) from e
            for entry in data.get("servers") or []:
                srv = entry.get("server") or {}
                remote = next((x for x in srv.get("remotes") or [] if x.get("type") == "streamable-http"
                               and str(x.get("url", "")).startswith("https://") and "{" not in x["url"]), None)
                if not remote or remote["url"] in seen:
                    continue
                seen.add(remote["url"])
                needs = [h.get("name") for h in remote.get("headers") or [] if h.get("isRequired") or h.get("isSecret")]
                items.append({"id": srv.get("name"), "name": (srv.get("title") or srv.get("name", "").split("/")[-1])[:80],
                              "description": str(srv.get("description") or "")[:240], "url": remote["url"],
                              "host": urlparse(remote["url"]).hostname, "auth": "token" if needs else "auto"})
            nxt = (data.get("metadata") or {}).get("nextCursor")
            if not nxt or len(items) >= 24:
                break
        out = {"items": items, "next_cursor": nxt}
        if len(registry_cache) > 500:
            registry_cache.clear()
        registry_cache[(q, cursor)] = (out, time.time())
        return out

    @app.get("/account/connectors")
    def list_connectors(user: dict = Depends(current_user)):
        rows = store.q("SELECT id, slug, name, url, token, tools_json, enabled, created, oauth_json FROM account_connectors "
                       "WHERE user_id=? ORDER BY created DESC", (user["id"],))
        return [row(r) for r in rows]

    @app.post("/account/connectors", dependencies=[Depends(csrf)], status_code=201)
    def add_connector(body: ConnectorIn, request: Request, user: dict = Depends(current_user)):
        """Liga o servidor. Se ele pedir login, devolve 202 com `authorize_url` para a janela de autorização."""
        if body.slug not in CATALOG_SLUGS:
            raise HTTPException(422, {"code": "unknown_slug", "slugs": sorted(CATALOG_SLUGS)})
        name = body.name.strip()
        try:
            url = check(body.url)
            probed = probe(url, body.token, post=post)
        except ConnectorError as e:
            if e.status not in (401, 403) or body.token:
                msg = "o servidor recusou este token" if e.status in (401, 403) else str(e)
                raise HTTPException(422, {"code": "connector_unreachable", "message": msg}) from None
            try:
                auth = mcp_oauth.begin(store, user["id"], name=name, slug=body.slug, url=url, challenge=e.challenge,
                                       redirect_uri=return_url(request), check=check)
            except mcp_oauth.OAuthError as oe:
                raise HTTPException(422, {"code": oe.code, "message": str(oe)}) from None
            except ConnectorError as ce:
                raise HTTPException(422, {"code": "connector_unreachable", "message": str(ce)}) from None
            return JSONResponse({"authorize_url": auth}, status_code=202)
        return save(user["id"], body.slug, name, url, body.token or None, probed)

    @app.post("/account/connectors/oauth/finish", dependencies=[Depends(csrf)], status_code=201)
    def finish_oauth(body: OAuthFinishIn, user: dict = Depends(current_user)):
        try:
            got = mcp_oauth.finish(store, user["id"], state=body.state, code=body.code, iss=body.iss, check=check)
            probed = probe(got["url"], got["token"], post=post)
        except mcp_oauth.OAuthError as e:
            raise HTTPException(422, {"code": e.code, "message": str(e)}) from None
        except ConnectorError as e:
            raise HTTPException(422, {"code": "connector_unreachable", "message": str(e)}) from None
        return save(user["id"], got["slug"], got["name"], got["url"], got["token"], probed, got["oauth"])

    @app.post("/account/connectors/{cid}/refresh", dependencies=[Depends(csrf)])
    def refresh_connector(cid: str, user: dict = Depends(current_user)):
        r = find(user, cid)
        try:
            probed = probe(r[3], token_of(r), post=post)
        except (ConnectorError, mcp_oauth.OAuthError) as e:
            raise HTTPException(422, {"code": "connector_unreachable", "message": str(e)})
        store.q("UPDATE account_connectors SET tools_json=? WHERE id=?",
                (json.dumps(probed["tools"], ensure_ascii=False), cid))
        return row(r, tools=probed["tools"])

    @app.post("/account/connectors/{cid}/enabled", dependencies=[Depends(csrf)])
    def set_enabled(cid: str, body: dict, user: dict = Depends(current_user)):
        find(user, cid)
        store.q("UPDATE account_connectors SET enabled=? WHERE id=?", (1 if body.get("enabled") else 0, cid))
        return {"id": cid, "enabled": bool(body.get("enabled"))}

    @app.post("/account/connectors/{cid}/call", dependencies=[Depends(csrf)])
    def call_one(cid: str, body: ToolCallIn, user: dict = Depends(current_user)):
        r = find(user, cid)
        try:
            text = call(r[3], token_of(r), body.tool, body.args, post=post)
        except (ConnectorError, mcp_oauth.OAuthError) as e:
            raise HTTPException(422, {"code": "tool_call_failed", "message": str(e)})
        return {"tool": body.tool, "text": text}

    @app.delete("/account/connectors/{cid}", dependencies=[Depends(csrf)])
    def delete_connector(cid: str, user: dict = Depends(current_user)):
        find(user, cid)
        store.q("DELETE FROM account_connectors WHERE id=?", (cid,))
        return {"id": cid, "deleted": True}
