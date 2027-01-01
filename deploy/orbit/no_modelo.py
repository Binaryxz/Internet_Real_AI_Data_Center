"""Porta pública de uma máquina que só serve modelos (BX_PAPEL=motor). O site conversa com ela pela internet.

O motor de sempre roda atrás, em 127.0.0.1. Aqui só passa quem traz o token (a máquina guarda apenas o sha256 dele), e a
resposta vai em linhas JSON com um sinal de vida a cada 10 s: o gateway da Flux corta conexão calada por ~100 s, e um
pedido longo fica calado por muito mais que isso enquanto o modelo lê o texto.

  {}                     sinal de vida
  {"s": 200, "t": "…"}   status e tipo da resposta do modelo
  {"b": "base64"}        pedaço do corpo
  {"fim": 1}             terminou inteira (sem esta linha, a conexão caiu no meio)
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import secrets

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import StreamingResponse

VIVO = 10.0


def create_app(motor_url: str | None = None, token_sha256: str | None = None, vivo: float = VIVO, transport=None) -> FastAPI:
    base = (motor_url or os.environ.get("BX_MOTOR_URL", "http://127.0.0.1:11434")).rstrip("/")
    esperado = (token_sha256 if token_sha256 is not None else os.environ.get("BX_MOTOR_TOKEN_SHA256", "")).strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", esperado):
        raise RuntimeError("defina BX_MOTOR_TOKEN_SHA256 com o sha256 do token do site")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    client = httpx.AsyncClient(timeout=httpx.Timeout(30, read=3600, pool=None), limits=httpx.Limits(max_connections=None), transport=transport)
    soltas: set[asyncio.Task] = set()

    def quem(x_motor_token: str = Header(default="")) -> None:
        if not hmac.compare_digest(hashlib.sha256(x_motor_token.encode()).hexdigest(), esperado):
            raise HTTPException(401, {"code": "unauthorized"})

    async def avisar(rid: str, r: httpx.Response | None) -> None:
        try:
            await client.post(f"{base}/motor/cancelar/{rid}", timeout=10)
            if r is not None:
                await r.aclose()
        except httpx.HTTPError:
            pass

    @app.get("/health")
    def health():
        return {"ok": True, "app": "binary-modelo"}

    @app.get("/motor/status", dependencies=[Depends(quem)])
    async def status():
        try:
            return (await client.get(f"{base}/motor/status", timeout=10)).json()
        except (httpx.HTTPError, ValueError) as e:
            raise HTTPException(503, {"code": "motor_subindo"}) from e

    @app.post("/motor/cancelar/{rid}", dependencies=[Depends(quem)])
    async def cancelar(rid: str):
        await avisar(rid if re.fullmatch(r"[\w-]{1,80}", rid) else "x", None)
        return {"ok": True}

    @app.post("/v1/{path:path}", dependencies=[Depends(quem)])
    async def v1(path: str, request: Request):
        if path not in ("chat/completions", "completions", "embeddings"):
            raise HTTPException(404, {"code": "not_found"})
        corpo = await request.body()
        rid = request.headers.get("x-bx-pedido", "")
        rid = rid if re.fullmatch(r"[\w-]{1,80}", rid) else secrets.token_hex(8)

        async def linhas():
            r, tarefa, inteira = None, None, False

            async def esperar(coro):
                """Devolve o resultado de `coro`, soltando sinais de vida enquanto ele não vem."""
                nonlocal tarefa
                tarefa = asyncio.ensure_future(coro)
                while not (await asyncio.wait({tarefa}, timeout=vivo))[0]:
                    yield None
                yield tarefa
            try:
                yield b"{}\n"
                req = client.build_request("POST", f"{base}/v1/{path}", content=corpo,
                                           headers={"content-type": "application/json", "x-bx-pedido": rid})
                async for t in esperar(client.send(req, stream=True)):
                    if t is None:
                        yield b"{}\n"
                r = tarefa.result()
                yield json.dumps({"s": r.status_code, "t": r.headers.get("content-type", "application/json")}).encode() + b"\n"
                partes = r.aiter_bytes().__aiter__()
                while True:
                    async for t in esperar(partes.__anext__()):
                        if t is None:
                            yield b"{}\n"
                    try:
                        pedaco = tarefa.result()
                    except StopAsyncIteration:
                        break
                    yield json.dumps({"b": base64.b64encode(pedaco).decode()}).encode() + b"\n"
                inteira = True
                yield b'{"fim": 1}\n'
            except httpx.HTTPError as e:
                inteira = True
                if r is None:
                    yield json.dumps({"s": 502, "t": "application/json"}).encode() + b"\n"
                    erro = json.dumps({"error": {"message": f"motor indisponível: {type(e).__name__}"}}).encode()
                    yield json.dumps({"b": base64.b64encode(erro).decode()}).encode() + b'\n{"fim": 1}\n'
            finally:
                if not inteira:  # o site desligou: tira o pedido do modelo (numa tarefa solta; esta já foi cancelada)
                    if tarefa is not None:
                        tarefa.cancel()
                    t = asyncio.get_running_loop().create_task(avisar(rid, r))
                    soltas.add(t)
                    t.add_done_callback(soltas.discard)
                elif r is not None:
                    await r.aclose()

        return StreamingResponse(linhas(), media_type="application/x-ndjson", headers={"cache-control": "no-cache", "x-accel-buffering": "no"})

    return app
