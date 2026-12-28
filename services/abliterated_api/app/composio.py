"""Composio dentro do app: lista de apps, conexão por janela de autorização e ferramentas para o agente.

O operador cadastra UMA chave de projeto do Composio no painel (fica só no banco, nunca volta pela API). Cada
conta nossa vira um `user_id` no Composio, com sessão própria: um cliente nunca enxerga a conexão de outro.
A lista de apps vem de composio_toolkits.json (retrato da lista pública do Composio), então aparece mesmo sem
chave; conectar exige a chave.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

BASE = "https://backend.composio.dev/api/v3.1"
LOGOS = "https://logos.composio.dev/api/"
TIMEOUT = 25.0
MAX_TOOLS = 24
MAX_PER_APP = 8
MAX_RESULT_CHARS = 8000
SLUG = re.compile(r"^[a-z0-9_-]{1,60}$")
CATALOG = json.loads((Path(__file__).parent / "composio_toolkits.json").read_text())
SLUGS = {t["slug"] for t in CATALOG}
FEATURED = ["gmail", "googlecalendar", "googlesheets", "googledrive", "googledocs", "slack", "github", "notion",
            "linear", "hubspot", "outlook", "discord", "airtable", "trello", "asana", "jira", "salesforce",
            "supabase", "figma", "dropbox", "instagram", "linkedin", "youtube", "reddit", "calendly", "stripe",
            "shopify", "whatsapp", "telegram", "zoom"]


class ComposioError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


class ConfigIn(BaseModel):
    api_key: str = Field(max_length=300)


class ConnectIn(BaseModel):
    toolkit: str = Field(min_length=1, max_length=60)


def search(q: str = "", offset: int = 0, limit: int = 30) -> dict:
    q = q.strip().lower()
    if q:
        hits = [t for t in CATALOG if q in t["name"].lower() or q in t["slug"]]
        hits.sort(key=lambda t: (t["slug"] != q, not t["name"].lower().startswith(q), t["name"].lower()))
    else:
        by = {t["slug"]: t for t in CATALOG}
        first = [by[s] for s in FEATURED if s in by]
        seen = {t["slug"] for t in first}
        hits = first + [t for t in CATALOG if t["slug"] not in seen]
    return {"items": hits[offset:offset + limit], "total": len(hits), "offset": offset,
            "next_offset": offset + limit if offset + limit < len(hits) else None}


class Composio:
    def __init__(self, store, http: httpx.Client):
        self.store, self.http = store, http
        self.tools_cache: dict[str, tuple[list, float]] = {}
        self.logos: dict[str, bytes | None] = {}
        self.lock = threading.Lock()
        store.q("CREATE TABLE IF NOT EXISTS composio_config (k TEXT PRIMARY KEY, v TEXT)")
        store.q("CREATE TABLE IF NOT EXISTS composio_sessions (user_id TEXT PRIMARY KEY, session_id TEXT, created REAL)")

    def key(self) -> str | None:
        got = self.store.q("SELECT v FROM composio_config WHERE k='api_key'")
        return got[0][0] if got else None

    def req(self, method: str, path: str, *, key: str | None = None, **kw) -> dict:
        key = key or self.key()
        if not key:
            raise ComposioError("o Composio ainda não foi ativado pelo operador", 503)
        try:
            r = self.http.request(method, BASE + path, headers={"x-api-key": key}, timeout=TIMEOUT, **kw)
        except httpx.HTTPError as e:
            raise ComposioError(f"sem resposta do Composio ({type(e).__name__})") from e
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400:
            err = data.get("error") if isinstance(data, dict) else None
            msg = (err.get("message") if isinstance(err, dict) else err) or f"HTTP {r.status_code}"
            raise ComposioError(str(msg)[:300], r.status_code)
        return data if isinstance(data, dict) else {}

    def session(self, user_id: str, *, create: bool = True) -> str | None:
        with self.lock:
            got = self.store.q("SELECT session_id FROM composio_sessions WHERE user_id=?", (user_id,))
            if got:
                return got[0][0]
            if not create:
                return None
            data = self.req("POST", "/tool_router/session", json={
                "user_id": user_id, "manage_connections": {"enable": False}, "workbench": {"enable": False}})
            sid = data.get("session_id")
            if not sid:
                raise ComposioError("o Composio não devolveu a sessão")
            self.store.q("INSERT INTO composio_sessions VALUES (?,?,?)", (user_id, sid, time.time()))
            return sid

    def connected(self, user_id: str) -> list[dict]:
        """Apps com conta ligada desta conta (vazio se ela nunca conectou nada)."""
        sid = self.session(user_id, create=False)
        if not sid:
            return []
        out, cursor = [], None
        for _ in range(5):
            params = {"is_connected": "true", "limit": 50, **({"cursor": cursor} if cursor else {})}
            data = self.req("GET", f"/tool_router/session/{sid}/toolkits", params=params)
            for t in data.get("items") or []:
                acc = t.get("connected_account")
                if acc and acc.get("id"):
                    out.append({"slug": str(t["slug"]).lower(), "name": t.get("name") or t["slug"],
                                "account_id": acc["id"], "status": str(acc.get("status") or "ACTIVE").lower()})
            cursor = data.get("next_cursor")
            if not cursor:
                break
        return out

    def link(self, user_id: str, toolkit: str, callback: str) -> str:
        sid = self.session(user_id)
        data = self.req("POST", f"/tool_router/session/{sid}/link", json={"toolkit": toolkit, "callback_url": callback})
        url = str(data.get("redirect_url") or "")
        if not url.startswith("https://"):
            raise ComposioError("o Composio não devolveu o endereço de autorização")
        return url

    def tools(self, slug: str) -> list[dict]:
        hit = self.tools_cache.get(slug)
        if hit and time.time() - hit[1] < 3600:
            return hit[0]
        items: list = []
        for extra in ({"important": "true"}, {}):
            items = self.req("GET", "/tools", params={"toolkit_slug": slug, "limit": MAX_PER_APP, **extra}).get("items") or []
            if items:
                break
        out = [{"nome": t["slug"], "descricao": f"({t.get('toolkit', {}).get('name') or slug}) "
                f"{str(t.get('description') or '')[:400]}", "schema": t.get("input_parameters") or {"type": "object"}}
               for t in items if t.get("slug")]
        self.tools_cache[slug] = (out, time.time())
        return out

    def toolset(self, user_id: str):
        """(tools, call_tool) do agente: só apps que ESTA conta ligou."""
        if not self.key() or not self.session(user_id, create=False):
            return [], None
        apps = [a for a in self.connected(user_id) if a["status"] == "active"]
        tools: list[dict] = []
        for a in apps:
            tools += self.tools(a["slug"])
        tools = tools[:MAX_TOOLS]
        names = {t["nome"] for t in tools}
        sid = self.session(user_id, create=False)

        def call_tool(nome: str, args: dict) -> str:
            if nome not in names:
                return f"Erro: ferramenta desconhecida '{nome}'."
            try:
                d = self.req("POST", f"/tool_router/session/{sid}/execute",
                             json={"tool_slug": nome, "arguments": args or {}})
            except ComposioError as e:
                return f"Erro ao chamar '{nome}': {e}"
            if d.get("result_type", "completed") != "completed" or d.get("error"):
                return f"[erro da ferramenta] {d.get('error') or d.get('message') or d.get('result_type')}"[:MAX_RESULT_CHARS]
            return json.dumps(d.get("data"), ensure_ascii=False)[:MAX_RESULT_CHARS]

        return tools, call_tool

    def logo(self, slug: str) -> bytes | None:
        if slug not in self.logos:
            try:
                r = self.http.get(LOGOS + slug, timeout=10)
                ok = r.status_code == 200 and "svg" in r.headers.get("content-type", "") and len(r.content) < 200_000
            except httpx.HTTPError:
                return None  # falha de rede não fica em cache
            self.logos[slug] = r.content if ok else None
        return self.logos[slug]


def _fail(e: ComposioError) -> HTTPException:
    if e.status == 503:
        return HTTPException(503, {"code": "composio_off", "message": str(e)})
    if e.status in (401, 403):
        return HTTPException(502, {"code": "composio_key", "message": "o Composio recusou a chave do operador"})
    return HTTPException(502, {"code": "composio_error", "message": f"Composio: {e}"})


def mount(app: FastAPI, *, store, http, require_admin, current_user, csrf, return_url) -> Composio:
    cx = Composio(store, http)
    app.state.composio = cx

    @app.get("/public/composio/toolkits")
    def toolkits(q: str = "", offset: int = 0):
        return {**search(q[:80], max(0, offset)), "configured": bool(cx.key())}

    @app.get("/public/composio/logo/{slug}")
    def logo(slug: str):
        data = cx.logo(slug) if SLUG.match(slug) and slug in SLUGS else None
        if data is None:
            raise HTTPException(404, {"code": "logo_not_found"})
        return Response(data, media_type="image/svg+xml", headers={
            "cache-control": "public, max-age=604800", "x-content-type-options": "nosniff",
            "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"})

    @app.get("/account/composio")
    def mine(user: dict = Depends(current_user)):
        if not cx.key():
            return {"configured": False, "connected": []}
        try:
            return {"configured": True, "connected": cx.connected(user["id"])}
        except ComposioError as e:
            raise _fail(e) from None

    @app.post("/account/composio/connect", dependencies=[Depends(csrf)])
    def connect(body: ConnectIn, request: Request, user: dict = Depends(current_user)):
        slug = body.toolkit.lower()
        if slug not in SLUGS:
            raise HTTPException(404, {"code": "toolkit_not_found", "message": "app não encontrado"})
        try:
            return {"authorize_url": cx.link(user["id"], slug, return_url(request) + "?via=composio")}
        except ComposioError as e:
            raise _fail(e) from None

    @app.delete("/account/composio/{slug}", dependencies=[Depends(csrf)])
    def disconnect(slug: str, user: dict = Depends(current_user)):
        try:
            accs = [a for a in cx.connected(user["id"]) if a["slug"] == slug]
            if not accs:
                raise HTTPException(404, {"code": "connector_not_found"})
            for a in accs:
                cx.req("DELETE", f"/connected_accounts/{a['account_id']}")
        except ComposioError as e:
            raise _fail(e) from None
        return {"slug": slug, "deleted": True}

    @app.get("/admin/composio", dependencies=[Depends(require_admin)])
    def admin_get():
        n = store.q("SELECT COUNT(*) FROM composio_sessions")[0][0]
        return {"configured": bool(cx.key()), "accounts": n}

    @app.post("/admin/composio", dependencies=[Depends(require_admin)])
    def admin_set(body: ConfigIn):
        key = body.api_key.strip()
        if not key:
            store.q("DELETE FROM composio_config")
            return {"configured": False}
        try:
            cx.req("GET", "/toolkits", key=key, params={"limit": 1})
        except ComposioError as e:
            raise HTTPException(422, {"code": "composio_key", "message": f"o Composio recusou a chave: {e}"}) from None
        if key != cx.key():  # sessões são do projeto da chave antiga
            store.q("DELETE FROM composio_sessions")
        store.q("INSERT INTO composio_config VALUES ('api_key',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key,))
        return {"configured": True}

    return cx
