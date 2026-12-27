"""Conectores: ferramentas externas (MCP) que o agente contínuo do cliente pode chamar.

O dono pediu "tools (MCP) igual aos connectors do Claude, já com todos os conectores de lá".
O catálogo de conectores do Claude é fechado (não dá para importar), então aqui está o jeito
honesto e aberto: o cliente liga QUALQUER servidor MCP (Streamable HTTP) — o mesmo padrão que os
conectores do Claude usam — e o agente obliterado passa a enxergar e chamar as ferramentas dele.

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
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

PROTOCOL_VERSION = "2024-11-05"
CLIENT_INFO = {"name": "binary-abliterated-agent", "title": "Binary AI OS · Agente", "version": "1.0.0"}

MCP_TIMEOUT = 25.0          # um passo de ferramenta não pode travar o agente
MAX_RESULT_CHARS = 8000     # corta resultado gigante antes de voltar pro modelo
MAX_TOOLS = 24              # teto de ferramentas que o agente enxerga de uma vez

# Marketplace de conectores (estilo "plugins/connectors do Claude), mas ABERTO: o catálogo do Claude é
# fechado e não dá pra importar. Então listamos servidores MCP REMOTOS públicos e conhecidos (padrão
# Streamable HTTP, o mesmo dos conectores do Claude) — NÃO hospedamos nenhum deles; são de terceiros.
# "Adicionar" pré-preenche a URL; o cliente confirma a URL/token na doc do provedor. A URL pode mudar;
# se falhar, o próprio probe mostra o erro. `remote` é o curinga pra qualquer outro servidor MCP.
CATALOG = [
    {"slug": "remote", "name": "Servidor MCP remoto", "category": "Geral", "needs_token": "optional",
     "url": "", "docs": "https://modelcontextprotocol.io/",
     "description": "Qualquer servidor MCP (Streamable HTTP) por URL. O mesmo padrão aberto dos conectores "
                    "do Claude — cole a URL e, se precisar, um token."},
    {"slug": "mcpservers", "name": "mcpservers.org", "category": "Geral", "needs_token": "none",
     "url": "", "docs": "https://mcpservers.org/", "directory": True,
     "description": "Diretório aberto com centenas de servidores MCP. Abra, escolha um servidor e cole a "
                    "URL dele aqui no 'Servidor MCP remoto' — com token, se o servidor pedir."},
    {"slug": "exa", "name": "Exa Search", "category": "IA e dados", "needs_token": "optional",
     "url": "https://mcp.exa.ai/mcp", "docs": "https://docs.exa.ai/reference/exa-mcp",
     "description": "Busca na web com qualidade para agentes (listado no mcpservers.org)."},
    {"slug": "deepwiki", "name": "DeepWiki", "category": "Código", "needs_token": "none",
     "url": "https://mcp.deepwiki.com/mcp", "docs": "https://deepwiki.com/",
     "description": "Pergunte sobre qualquer repositório público do GitHub (documentação gerada)."},
    {"slug": "context7", "name": "Context7", "category": "Código", "needs_token": "optional",
     "url": "https://mcp.context7.com/mcp", "docs": "https://context7.com/",
     "description": "Documentação atualizada de bibliotecas e frameworks, direto no contexto do agente."},
    {"slug": "huggingface", "name": "Hugging Face", "category": "IA e dados", "needs_token": "optional",
     "url": "https://huggingface.co/mcp", "docs": "https://huggingface.co/settings/mcp",
     "description": "Busca modelos, datasets e Spaces no Hugging Face."},
    {"slug": "github", "name": "GitHub", "category": "Código", "needs_token": "required",
     "url": "https://api.githubcopilot.com/mcp/", "docs": "https://github.com/github/github-mcp-server",
     "description": "Repositórios, issues e pull requests do GitHub. Precisa de token do GitHub."},
    {"slug": "sentry", "name": "Sentry", "category": "Observabilidade", "needs_token": "required",
     "url": "https://mcp.sentry.dev/mcp", "docs": "https://docs.sentry.io/product/sentry-mcp/",
     "description": "Erros e issues do Sentry do seu projeto."},
    {"slug": "linear", "name": "Linear", "category": "Produtividade", "needs_token": "required",
     "url": "https://mcp.linear.app/mcp", "docs": "https://linear.app/docs/mcp",
     "description": "Tarefas e projetos no Linear."},
    {"slug": "notion", "name": "Notion", "category": "Produtividade", "needs_token": "required",
     "url": "https://mcp.notion.com/mcp", "docs": "https://developers.notion.com/docs/mcp",
     "description": "Páginas e bancos de dados do Notion."},
    {"slug": "stripe", "name": "Stripe", "category": "Pagamentos", "needs_token": "required",
     "url": "https://mcp.stripe.com", "docs": "https://docs.stripe.com/mcp",
     "description": "Consultas e operações na conta Stripe. Precisa de chave da Stripe."},
    {"slug": "cloudflare-docs", "name": "Cloudflare Docs", "category": "Código", "needs_token": "none",
     "url": "https://docs.mcp.cloudflare.com/mcp", "docs": "https://developers.cloudflare.com/agents/model-context-protocol/",
     "description": "Documentação da Cloudflare para consulta."},
]
CATALOG_SLUGS = {c["slug"] for c in CATALOG}


class ConnectorError(Exception):
    """Falha ao falar com o servidor MCP do conector (rede, protocolo, ferramenta)."""


class ConnectorIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=8, max_length=400)
    token: str | None = Field(default=None, max_length=4000)
    slug: str = Field(default="remote", max_length=40)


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
        if addr.is_link_local or (addr.is_loopback and not allow_local) or (addr.is_private and not allow_local):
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
        raise ConnectorError(f"servidor MCP respondeu {resp.status_code}")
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
def account_toolset(store, user_id: str, *, post: Post | None = None):
    """Monta (tools, call_tool) a partir dos conectores LIGADOS da conta.

    `tools` é uma lista [{nome, descricao, schema}] para o prompt do agente (nomes já sem colisão).
    `call_tool(nome, args)` executa ao vivo no servidor MCP certo e devolve texto (nunca levanta).
    """
    rows = store.q("SELECT id, name, url, token, tools_json FROM account_connectors "
                   "WHERE user_id=? AND enabled=1 ORDER BY created", (user_id,))
    tools: list[dict] = []
    dispatch: dict[str, tuple[str, str, str | None]] = {}  # nome_exposto -> (url, tool_real, token)
    for cid, cname, url, token, tools_json in rows:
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
            dispatch[exposed] = (url, raw, token)

    def call_tool(nome: str, args: dict) -> str:
        if nome not in dispatch:
            return f"Erro: ferramenta desconhecida '{nome}'."
        url, real, token = dispatch[nome]
        try:
            return call(url, token, real, args or {}, post=post)
        except ConnectorError as e:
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
def mount(app: FastAPI, *, store, current_user, csrf, allow_local: bool = False, post: Post | None = None) -> None:
    store.q("CREATE TABLE IF NOT EXISTS account_connectors (id TEXT PRIMARY KEY, user_id TEXT, slug TEXT, "
            "name TEXT, url TEXT, token TEXT, tools_json TEXT, enabled INTEGER DEFAULT 1, created REAL)")

    def row(r: tuple, tools: list | None = None) -> dict:
        try:
            cached = tools if tools is not None else json.loads(r[5] or "[]")
        except (json.JSONDecodeError, IndexError):
            cached = []
        return {"id": r[0], "slug": r[1], "name": r[2], "url": r[3], "has_token": bool(r[4]),
                "enabled": bool(r[6]), "created": r[7],
                "tools": [{"name": t.get("name"), "description": t.get("description")} for t in cached],
                "tool_count": len(cached)}

    def find(user: dict, cid: str) -> tuple:
        got = store.q("SELECT id, slug, name, url, token, tools_json, enabled, created FROM account_connectors "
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
        return {"catalog": CATALOG, "categories": cats,
                "note": "Marketplace aberto (MCP, Streamable HTTP — o mesmo padrão dos conectores do Claude). "
                        "Não hospedamos conectores de terceiros: ligamos você a servidores MCP públicos e você "
                        "também pode apontar para qualquer outro. Confirme URL e token na doc do provedor. "
                        "A saída de rede do servidor depende da política da sua instância."}

    @app.get("/account/connectors")
    def list_connectors(user: dict = Depends(current_user)):
        rows = store.q("SELECT id, slug, name, url, token, tools_json, enabled, created FROM account_connectors "
                       "WHERE user_id=? ORDER BY created DESC", (user["id"],))
        return [row(r) for r in rows]

    @app.post("/account/connectors", dependencies=[Depends(csrf)], status_code=201)
    def add_connector(body: ConnectorIn, user: dict = Depends(current_user)):
        if body.slug not in CATALOG_SLUGS:
            raise HTTPException(422, {"code": "unknown_slug", "slugs": sorted(CATALOG_SLUGS)})
        try:
            url = check_url(body.url, allow_local=allow_local)
            probed = probe(url, body.token, post=post)
        except ConnectorError as e:
            raise HTTPException(422, {"code": "connector_unreachable", "message": str(e)})
        cid = "con_" + secrets.token_hex(6)
        store.q("INSERT INTO account_connectors (id, user_id, slug, name, url, token, tools_json, enabled, created) "
                "VALUES (?,?,?,?,?,?,?,1,?)",
                (cid, user["id"], body.slug, body.name.strip(), url, body.token or None,
                 json.dumps(probed["tools"], ensure_ascii=False), time.time()))
        return {"id": cid, "name": body.name.strip(), "server": probed["server"], "tools": probed["tools"]}

    @app.post("/account/connectors/{cid}/refresh", dependencies=[Depends(csrf)])
    def refresh_connector(cid: str, user: dict = Depends(current_user)):
        r = find(user, cid)
        try:
            probed = probe(r[3], r[4], post=post)
        except ConnectorError as e:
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
            text = call(r[3], r[4], body.tool, body.args, post=post)
        except ConnectorError as e:
            raise HTTPException(422, {"code": "tool_call_failed", "message": str(e)})
        return {"tool": body.tool, "text": text}

    @app.delete("/account/connectors/{cid}", dependencies=[Depends(csrf)])
    def delete_connector(cid: str, user: dict = Depends(current_user)):
        find(user, cid)
        store.q("DELETE FROM account_connectors WHERE id=?", (cid,))
        return {"id": cid, "deleted": True}
