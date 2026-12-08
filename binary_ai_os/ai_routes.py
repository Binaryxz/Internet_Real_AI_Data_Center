"""Rotas do hub de cada IA: console do dono (/os/ai/…) e superfície pública (/ai/…)."""

from __future__ import annotations

import asyncio
import copy
import json
import time
from pathlib import Path

import httpx
import tempfile

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from .ai_hub import AiHub

UI_DIR = Path(__file__).resolve().parent / "ui"
HOP = {"host", "content-length", "connection", "authorization", "x-api-key", "cookie", "transfer-encoding",
       "keep-alive", "upgrade", "accept-encoding"}


class ChatMsg(BaseModel):
    role: str = Field(pattern="^(system|user|assistant)$")
    content: str = Field(max_length=20_000)


class ChatIn(BaseModel):
    messages: list[ChatMsg] = Field(min_length=1, max_length=60)
    max_tokens: int = Field(default=700, ge=1, le=4000)


class OpenAIChatIn(BaseModel):
    model: str | None = None
    messages: list[ChatMsg] = Field(min_length=1, max_length=60)
    max_tokens: int | None = Field(default=None, ge=1, le=4000)
    stream: bool = False


class KeyIn(BaseModel):
    name: str = Field(default="chave", max_length=60)


class DocsIn(BaseModel):
    public: bool


class ChannelIn(BaseModel):
    enabled: bool = True
    config: dict[str, str | int | None] = Field(default_factory=dict)


class ToolIn(BaseModel):
    description: str = Field(min_length=3, max_length=500)
    method: str = Field(default="GET", pattern="^(GET|POST|PUT|PATCH|DELETE)$")
    url: str = Field(min_length=8, max_length=1000)
    args: dict[str, str] = Field(default_factory=dict)
    headers_secret: dict[str, str] | None = None  # só escrita: nunca volta
    enabled: bool = True


class HookIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    session: str = Field(default="default", max_length=120)


class DatasetPatch(BaseModel):
    weight: float | None = Field(default=None, ge=0, le=10)
    enabled: bool | None = None


class ConnectIn(BaseModel):
    config: dict[str, str] = Field(default_factory=dict)  # só escrita: nunca volta


class ImportIn(BaseModel):
    source: str = Field(pattern="^(huggingface|kaggle|gcs)$")
    ref: str = Field(min_length=2, max_length=400)
    file: str | None = Field(default=None, max_length=300)  # Kaggle: arquivo; Hugging Face: configuração
    weight: float = Field(default=1.0, gt=0, le=10)
    max_rows: int = Field(default=2000, ge=10, le=20000)


class BenchIn(BaseModel):
    suites: list[str] | None = Field(default=None, max_length=5)
    n: int = Field(default=30, ge=5, le=100)
    refs: list[str] | None = Field(default=None, max_length=3)
    resample: bool = False


def base_url(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    if host.endswith(".runonflux.io") or host.endswith(".app.runonflux.io"):
        proto = "https"
    return f"{proto}://{host}"


def mount(app: FastAPI, hub: AiHub, *, operator, viewer, get_pipeline, audit, datasets, channels,
          admin=None, market=None, bench=None) -> None:
    from .ai_market import MarketError

    def market_call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except MarketError as e:
            raise HTTPException(e.status, {"code": e.code, "message": str(e)}) from None

    def root_of(pid: str) -> str:
        get_pipeline(pid)
        return hub.root(pid)

    def public_root(root: str) -> str:
        try:
            r = hub.root(root)
        except KeyError:
            raise HTTPException(404, "IA não encontrada") from None
        if r != root:
            raise HTTPException(404, "use o identificador da IA (primeira versão)")
        return r

    def bearer(request: Request) -> str | None:
        a = request.headers.get("authorization") or ""
        return a[7:].strip() if a.lower().startswith("bearer ") else request.headers.get("x-api-key")

    def need_key(root: str, request: Request) -> None:
        if not hub.check_key(root, bearer(request)):
            raise HTTPException(401, {"code": "invalid_key", "message": "use Authorization: Bearer aik_… (crie em Usar → API)"})

    def sse_events(root: str, messages: list[dict], max_tokens: int):
        """Roda hub.reply_stream (bloqueante, httpx síncrono) num executor e entrega os eventos no laço async."""
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue()

        def produce() -> None:
            try:
                for ev in hub.reply_stream(root, messages, max_tokens):
                    loop.call_soon_threadsafe(q.put_nowait, ev)
            except Exception as e:  # noqa: BLE001 — a IA não respondeu
                loop.call_soon_threadsafe(q.put_nowait, {"type": "error", "message": f"{type(e).__name__}: {str(e)[:200]}"})
            loop.call_soon_threadsafe(q.put_nowait, None)

        loop.run_in_executor(None, produce)
        return q

    # ------------------------------------------------------------ console
    @app.get("/os/ai/{pid}")
    async def ai_view(pid: str, request: Request, _=Depends(viewer)):
        root = root_of(pid)
        c, sec = hub.cfg(root), hub.secrets(root)
        st = await asyncio.to_thread(hub.status, root)
        base = f"{base_url(request)}/ai/{root}"
        route = await asyncio.to_thread(hub.chat_route, root)
        spec = await asyncio.to_thread(hub.openapi, root)
        return {"root": root, "chain": [p.id for p in hub.chain(root)], "status": st, "base_url": base,
                "docs_public": c["docs_public"], "docs_url": f"{base}/docs", "keys": hub.public_keys(root),
                "chat_route": route, "app_paths": sorted((spec or {}).get("paths", {}).keys()),
                "integrations": channels.public(root), "hook_base": base_url(request),
                "tools": [{k: v for k, v in t.items() if k != "headers_secret"} | {
                    "has_secret_headers": bool(sec.get("tools", {}).get(t["name"], {}).get("headers"))} for t in c["tools"]],
                "datasets": c["datasets"], "datasets_summary": datasets.summary(root),
                "imports": market.imports(hub, root) if market else []}

    @app.post("/os/ai/{pid}/chat")
    async def ai_chat(pid: str, body: ChatIn, _=Depends(operator)):
        root = root_of(pid)
        t0 = time.monotonic()
        try:
            out = await asyncio.to_thread(hub.reply, root, [m.model_dump() for m in body.messages], body.max_tokens)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(502, f"a IA não respondeu: {type(e).__name__}: {str(e)[:200]}") from None
        return {**out, "latency_ms": round((time.monotonic() - t0) * 1000)}

    @app.post("/os/ai/{pid}/chat/stream")
    async def ai_chat_stream(pid: str, body: ChatIn, _=Depends(operator)):
        root = root_of(pid)
        msgs = [m.model_dump() for m in body.messages]

        async def gen():
            t0 = time.monotonic()
            q = sse_events(root, msgs, body.max_tokens)
            while True:
                ev = await q.get()
                if ev is None:
                    break
                if ev.get("type") == "done":
                    ev = {**ev, "latency_ms": round((time.monotonic() - t0) * 1000)}
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"cache-control": "no-store", "x-accel-buffering": "no"})

    @app.post("/os/ai/{pid}/keys", status_code=201)
    def ai_key(pid: str, body: KeyIn, p=Depends(operator)):
        root = root_of(pid)
        out = hub.create_key(root, body.name)
        audit(p.name, "ai_key_created", root, {"id": out["id"]})
        return {**out, "note": "guarde agora: a chave não aparece de novo"}

    @app.post("/os/ai/{pid}/keys/{kid}/revoke")
    def ai_key_revoke(pid: str, kid: str, p=Depends(operator)):
        root = root_of(pid)
        if not hub.revoke_key(root, kid):
            raise HTTPException(404, "chave não encontrada")
        audit(p.name, "ai_key_revoked", root, {"id": kid})
        return {"id": kid, "active": False}

    @app.post("/os/ai/{pid}/docs")
    def ai_docs_toggle(pid: str, body: DocsIn, p=Depends(operator)):
        root = root_of(pid)
        c = hub.cfg(root)
        c["docs_public"] = body.public
        hub.save_cfg(root, c)
        audit(p.name, "ai_docs_public", root, {"public": body.public})
        return {"docs_public": body.public}

    @app.post("/os/ai/{pid}/republish")
    def ai_republish(pid: str, p=Depends(operator)):
        root = root_of(pid)
        try:
            live = hub.republish(root)
        except LookupError as e:
            raise HTTPException(409, str(e)) from None
        audit(p.name, "ai_republish", root, {"pipeline": live})
        return {"pipeline": live, "status": hub.status(root)}

    # ------------------------------------------------------------ dados
    @app.post("/os/ai/{pid}/datasets", status_code=201)
    async def ai_dataset_add(pid: str, file: UploadFile = File(...), weight: float = Form(default=1.0),
                             p=Depends(operator)):
        from .ai_data import MAX_FILE

        root = root_of(pid)
        if not 0 < weight <= 10:
            raise HTTPException(422, "peso entre 0 e 10")
        with tempfile.NamedTemporaryFile(dir=hub.dir(root), delete=False) as tmp:
            n = 0
            while chunk := await file.read(1 << 20):
                n += len(chunk)
                if n > MAX_FILE:
                    tmp.close()
                    Path(tmp.name).unlink(missing_ok=True)
                    raise HTTPException(413, "arquivo acima de 500 MB")
                tmp.write(chunk)
        try:
            meta = await asyncio.to_thread(datasets.add, root, Path(tmp.name), file.filename or "dados.txt", weight)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        audit(p.name, "ai_dataset_added", root, {"id": meta["id"], "sha256": meta["sha256"], "weight": weight})
        return meta

    @app.patch("/os/ai/{pid}/datasets/{did}")
    def ai_dataset_patch(pid: str, did: str, body: DatasetPatch, p=Depends(operator)):
        root = root_of(pid)
        try:
            d = datasets.update(root, did, body.weight, body.enabled)
        except KeyError:
            raise HTTPException(404, "arquivo não encontrado") from None
        audit(p.name, "ai_dataset_updated", root, {"id": did, "weight": d["weight"], "enabled": d["enabled"]})
        return d

    @app.delete("/os/ai/{pid}/datasets/{did}")
    def ai_dataset_delete(pid: str, did: str, p=Depends(operator)):
        root = root_of(pid)
        try:
            datasets.remove(root, did)
        except KeyError:
            raise HTTPException(404, "arquivo não encontrado") from None
        audit(p.name, "ai_dataset_removed", root, {"id": did})
        return {"id": did, "removed": True}

    # ------------------------------------------------- catálogo de dados
    if market is not None:
        @app.get("/os/market/sources")
        def market_sources(_=Depends(viewer)):
            """Fontes do catálogo e se estão conectadas (sem nenhum segredo)."""
            return {"sources": [{"id": k, **v} for k, v in market.connections().items()]}

        @app.put("/os/market/connections/{source}")
        def market_connect(source: str, body: ConnectIn, p=Depends(admin)):
            out = market_call(market.connect, source, body.config)
            audit(p.name, "market_connected", "os", {"source": source})
            return out

        @app.delete("/os/market/connections/{source}")
        def market_disconnect(source: str, p=Depends(admin)):
            out = market_call(market.disconnect, source)
            audit(p.name, "market_disconnected", "os", {"source": source})
            return out

        @app.get("/os/market/search")
        async def market_search(source: str, q: str = "", limit: int = 20, lang: str | None = None, _=Depends(viewer)):
            return {"source": source, "q": q,
                    "results": await asyncio.to_thread(market_call, market.search, source, q, limit, lang)}

        @app.get("/os/market/files")
        async def market_files(source: str, ref: str, _=Depends(viewer)):
            return {"source": source, "ref": ref, "files": await asyncio.to_thread(market_call, market.files, source, ref)}

        @app.post("/os/ai/{pid}/datasets/import", status_code=202)
        def ai_dataset_import(pid: str, body: ImportIn, p=Depends(operator)):
            """Importa um conjunto do catálogo em segundo plano; acompanhe em /os/ai/{pid}/datasets/imports."""
            root = root_of(pid)
            job = market_call(market.start_import, hub, datasets, root, source=body.source, ref=body.ref,
                              weight=body.weight, max_rows=body.max_rows, file=body.file, actor=p.name, audit=audit)
            audit(p.name, "ai_dataset_import_started", root, {"source": body.source, "ref": body.ref, "id": job["id"]})
            return job

        @app.get("/os/ai/{pid}/datasets/imports")
        def ai_dataset_imports(pid: str, _=Depends(viewer)):
            return market.imports(hub, root_of(pid))

    if bench is not None:
        @app.get("/os/ai/{pid}/bench")
        async def ai_bench(pid: str, _=Depends(viewer)):
            """Provas de mercado: catálogo, provas sugeridas pelo foco, modelos de referência e rodadas."""
            return await asyncio.to_thread(bench.info, root_of(pid))

        @app.post("/os/ai/{pid}/bench", status_code=202)
        async def ai_bench_run(pid: str, body: BenchIn, p=Depends(operator)):
            """Refaz as provas (mesmas perguntas; resample=true sorteia outras) e recompara com as referências."""
            root = root_of(pid)
            run = await asyncio.to_thread(market_call, bench.start, root, suites=body.suites, n=body.n, refs=body.refs,
                                          resample=body.resample, actor=p.name)
            audit(p.name, "ai_bench_started", root, {"id": run["id"], "n": run["n"], "refs": run["refs"]})
            return run

    # ------------------------------------------------------ canais e ferramentas
    @app.put("/os/ai/{pid}/integrations/{ch}")
    async def ai_channel_put(pid: str, ch: str, body: ChannelIn, request: Request, p=Depends(operator)):
        root = root_of(pid)
        try:
            info = await asyncio.to_thread(channels.configure, root, ch, body.enabled, body.config, base_url(request))
        except KeyError:
            raise HTTPException(404, "canal desconhecido") from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        audit(p.name, "ai_channel_configured", root, {"channel": ch, "enabled": body.enabled,
                                                      "fields": sorted(k for k, v in body.config.items() if v)})
        return {**info, "channel": channels.public(root)[ch]}

    @app.post("/os/ai/{pid}/integrations/{ch}/test")
    async def ai_channel_test(pid: str, ch: str, _=Depends(operator)):
        return await asyncio.to_thread(channels.test, root_of(pid), ch)

    @app.delete("/os/ai/{pid}/integrations/{ch}")
    def ai_channel_delete(pid: str, ch: str, p=Depends(operator)):
        root = root_of(pid)
        channels.disable(root, ch)
        audit(p.name, "ai_channel_removed", root, {"channel": ch})
        return {"channel": ch, "removed": True}

    @app.put("/os/ai/{pid}/tools/{name}")
    def ai_tool_put(pid: str, name: str, body: ToolIn, p=Depends(operator)):
        import re as _re

        from .ai_channels import safe_public_url

        root = root_of(pid)
        if not _re.fullmatch(r"[a-z][a-z0-9_]{1,39}", name):
            raise HTTPException(422, "nome: minúsculas, números e _ (ex.: consultar_pedido)")
        if (bad := safe_public_url(body.url.split("{")[0])) is not None:
            raise HTTPException(422, f"URL recusada: {bad}")
        c = hub.cfg(root)
        tool = {"name": name, "description": body.description, "method": body.method, "url": body.url,
                "args": body.args, "enabled": body.enabled}
        c["tools"] = [t for t in c["tools"] if t["name"] != name] + [tool]
        hub.save_cfg(root, c)
        if body.headers_secret is not None:
            sec = hub.secrets(root)
            sec.setdefault("tools", {})[name] = {"headers": body.headers_secret}
            hub.save_secrets(root, sec)
        audit(p.name, "ai_tool_saved", root, {"tool": name, "url": body.url.split("?")[0]})
        return tool

    @app.delete("/os/ai/{pid}/tools/{name}")
    def ai_tool_delete(pid: str, name: str, p=Depends(operator)):
        root = root_of(pid)
        c = hub.cfg(root)
        c["tools"] = [t for t in c["tools"] if t["name"] != name]
        hub.save_cfg(root, c)
        sec = hub.secrets(root)
        sec.get("tools", {}).pop(name, None)
        hub.save_secrets(root, sec)
        audit(p.name, "ai_tool_removed", root, {"tool": name})
        return {"name": name, "removed": True}

    # --------------------------------------------------------- webhooks dos canais
    def background(fn, *args) -> None:
        asyncio.get_running_loop().run_in_executor(None, fn, *args)

    def channel_on(root: str, ch: str) -> None:
        try:
            channels.enabled(public_root(root), ch)
        except PermissionError:
            raise HTTPException(404, "canal desligado") from None

    @app.post("/hooks/{root}/telegram", include_in_schema=False)
    async def hook_telegram(root: str, request: Request):
        channel_on(root, "telegram")
        if not channels.telegram_check(root, request.headers.get("x-telegram-bot-api-secret-token")):
            raise HTTPException(401, "segredo inválido")
        background(channels.telegram_handle, root, await request.json())
        return {"ok": True}

    @app.get("/hooks/{root}/whatsapp", include_in_schema=False)
    def hook_whatsapp_verify(root: str, request: Request):
        channel_on(root, "whatsapp")
        q = request.query_params
        if not channels.whatsapp_verify(root, q.get("hub.mode"), q.get("hub.verify_token")):
            raise HTTPException(403, "token de verificação não confere")
        return Response(q.get("hub.challenge", ""), media_type="text/plain")

    @app.post("/hooks/{root}/whatsapp", include_in_schema=False)
    async def hook_whatsapp(root: str, request: Request):
        channel_on(root, "whatsapp")
        raw = await request.body()
        if not channels.whatsapp_signature_ok(root, raw, request.headers.get("x-hub-signature-256")):
            raise HTTPException(401, "assinatura inválida")
        import json as _json

        background(channels.whatsapp_handle, root, _json.loads(raw or b"{}"))
        return {"ok": True}

    @app.post("/hooks/{root}/slack", include_in_schema=False)
    async def hook_slack(root: str, request: Request):
        channel_on(root, "slack")
        raw = await request.body()
        if not channels.slack_signature_ok(root, raw, request.headers.get("x-slack-request-timestamp"),
                                           request.headers.get("x-slack-signature")):
            raise HTTPException(401, "assinatura inválida")
        import json as _json

        payload = _json.loads(raw or b"{}")
        if payload.get("type") == "url_verification":
            return {"challenge": payload.get("challenge")}
        if request.headers.get("x-slack-retry-num"):
            return {"ok": True}  # já estamos respondendo a primeira entrega
        background(channels.slack_handle, root, payload)
        return {"ok": True}

    @app.post("/hooks/{root}/webhook", include_in_schema=False)
    async def hook_generic(root: str, body: HookIn, request: Request):
        channel_on(root, "webhook")
        if not channels.webhook_ok(root, request.headers.get("x-hook-secret")):
            raise HTTPException(401, "X-Hook-Secret inválido")
        try:
            reply = await asyncio.to_thread(channels.converse, root, "webhook", body.session, body.text)
            channels._note(root, "webhook")
        except Exception as e:  # noqa: BLE001
            channels._note(root, "webhook", type(e).__name__)
            raise HTTPException(502, "a IA não respondeu") from None
        return {"reply": reply, "session": body.session}

    # ------------------------------------------------------------ público
    def openapi_doc(root: str, request: Request) -> dict:
        st = hub.chain(root)[0]
        title = st.title.split(" · iteração")[0]
        msg = {"type": "object", "required": ["role", "content"],
               "properties": {"role": {"type": "string", "enum": ["system", "user", "assistant"]}, "content": {"type": "string"}}}
        paths: dict = {
            "/v1/chat/completions": {"post": {
                "summary": "Conversar com a IA (compatível com OpenAI)", "tags": ["IA"],
                "security": [{"bearer": []}],
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["messages"],
                    "properties": {"model": {"type": "string", "description": "opcional; ignorado"},
                                   "messages": {"type": "array", "items": msg},
                                   "max_tokens": {"type": "integer", "maximum": 4000}}},
                    "example": {"messages": [{"role": "user", "content": "Olá! O que você faz?"}]}}}},
                "responses": {"200": {"description": "resposta no formato chat.completion"},
                              "401": {"description": "chave ausente ou inválida"}}}},
            "/v1/models": {"get": {"summary": "Modelo desta IA", "tags": ["IA"], "security": [{"bearer": []}],
                                   "responses": {"200": {"description": "lista com o id desta IA"}}}},
            "/status": {"get": {"summary": "Status ao vivo (público)", "tags": ["Status"],
                                "responses": {"200": {"description": "estado do app, do modelo e dos canais"}}}},
        }
        comps: dict = {"securitySchemes": {"bearer": {"type": "http", "scheme": "bearer", "bearerFormat": "aik_…"}}}
        spec = hub.openapi(root) or {}
        for path, ops in (spec.get("paths") or {}).items():
            ops2 = {}
            for m, op in ops.items():
                op = copy.deepcopy(op)
                op.setdefault("tags", ["App"])
                op["tags"] = ["App"]
                op["security"] = [{"bearer": []}]
                ops2[m] = op
            paths["/app" + path] = ops2
        for k, v in ((spec.get("components") or {}).get("schemas") or {}).items():
            comps.setdefault("schemas", {})[k] = v
        return {"openapi": "3.1.0",
                "info": {"title": f"{title} · API", "version": str(len(hub.chain(root))),
                         "description": "IA criada no Polímata da Binary. Autentique com Authorization: Bearer aik_…"},
                "servers": [{"url": f"{base_url(request)}/ai/{root}"}], "paths": paths, "components": comps}

    def need_public_docs(root: str) -> None:
        if not hub.cfg(root)["docs_public"]:
            raise HTTPException(404, "documentação não publicada")

    @app.get("/ai/{root}/docs", include_in_schema=False)
    def ai_docs_page(root: str):
        need_public_docs(public_root(root))
        return FileResponse(UI_DIR / "ai_docs.html", headers={"cache-control": "no-store"})

    @app.get("/ai/{root}/openapi.json", include_in_schema=False)
    async def ai_openapi(root: str, request: Request):
        root = public_root(root)
        need_public_docs(root)
        return await asyncio.to_thread(openapi_doc, root, request)

    @app.get("/ai/{root}/status")
    async def ai_status(root: str):
        root = public_root(root)
        need_public_docs(root)
        st = await asyncio.to_thread(hub.status, root)
        st.get("app", {}).pop("pipeline", None)
        return st

    @app.get("/ai/{root}/v1/models")
    def ai_models(root: str, request: Request):
        root = public_root(root)
        need_key(root, request)
        return {"object": "list", "data": [{"id": root, "object": "model", "owned_by": "polimata"}]}

    @app.post("/ai/{root}/v1/chat/completions")
    async def ai_completions(root: str, body: OpenAIChatIn, request: Request):
        root = public_root(root)
        need_key(root, request)
        msgs = [m.model_dump() for m in body.messages]
        mx = body.max_tokens or 700
        if body.stream:  # SSE compatível com OpenAI: chunks chat.completion.chunk + [DONE]
            created = int(time.time())
            cid = f"chatcmpl-{created}"

            def chunk(delta: dict, finish=None) -> str:
                payload = {"id": cid, "object": "chat.completion.chunk", "created": created, "model": root,
                           "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

            async def gen():
                yield chunk({"role": "assistant"})
                q = sse_events(root, msgs, mx)
                while True:
                    ev = await q.get()
                    if ev is None:
                        break
                    if ev.get("type") == "delta":
                        yield chunk({"content": ev["text"]})
                yield chunk({}, finish="stop")
                yield "data: [DONE]\n\n"

            return StreamingResponse(gen(), media_type="text/event-stream",
                                     headers={"cache-control": "no-store", "x-accel-buffering": "no"})
        t0 = time.time()
        try:
            out = await asyncio.to_thread(hub.reply, root, msgs, mx)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(502, {"code": "ai_unavailable", "message": type(e).__name__}) from None
        text = out["content"]
        return {"id": f"chatcmpl-{int(t0 * 1000)}", "object": "chat.completion", "created": int(t0), "model": root,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": sum(len(m.content) // 4 for m in body.messages),
                          "completion_tokens": len(text) // 4, "total_tokens": 0},
                "x_via": out.get("via")}

    @app.api_route("/ai/{root}/app/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def ai_app_proxy(root: str, path: str, request: Request):
        root = public_root(root)
        need_key(root, request)
        url = hub.app_url(root)
        if not url:
            raise HTTPException(503, {"code": "app_offline", "message": "nenhuma versão desta IA está no ar"})
        headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP}
        body = await request.body()
        try:
            async with httpx.AsyncClient(timeout=120) as c:
                r = await c.request(request.method, f"{url}/{path}", params=request.query_params, content=body,
                                    headers=headers)
        except httpx.HTTPError as e:
            raise HTTPException(502, {"code": "app_error", "message": type(e).__name__}) from None
        out_h = {k: v for k, v in r.headers.items() if k.lower() in ("content-type", "cache-control")}
        return Response(r.content, status_code=r.status_code, headers=out_h)

    @app.get("/ai/{root}", include_in_schema=False)
    def ai_root(root: str):
        root = public_root(root)
        need_public_docs(root)
        return JSONResponse({"docs": f"/ai/{root}/docs", "status": f"/ai/{root}/status",
                             "chat": f"/ai/{root}/v1/chat/completions"})
