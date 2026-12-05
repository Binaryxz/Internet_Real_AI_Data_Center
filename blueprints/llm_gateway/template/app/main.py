"""Gateway de LLMs — OpenAI-compatível, com chaves virtuais, orçamento, limite de taxa e auditoria sem conteúdo.

- Chaves virtuais: só o sha256 é guardado; o texto aparece uma única vez na criação.
- Orçamento por chave (tokens): a requisição é recusada ANTES de chamar o provedor se a
  estimativa (entrada + max_tokens) passar do saldo.
- Auditoria: guarda hash e tamanho das mensagens, nunca o conteúdo.
- Provedores: `openai_compatible` (qualquer endpoint /v1/chat/completions) e `mock`
  (respostas determinísticas, só para testes e canário).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

DEFAULT_MODELS = {
    "mock-small": {"provider": "mock"},
}


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def estimate_tokens(messages: list[dict]) -> int:
    """Estimativa conservadora (≈4 caracteres por token). Marcada como estimativa no uso."""
    chars = sum(len(str(m.get("content", ""))) for m in messages)
    return max(1, chars // 4 + 4 * len(messages))


class Message(BaseModel):
    role: str = Field(pattern="^(system|user|assistant|tool)$")
    content: str = Field(max_length=200_000)


class ChatRequest(BaseModel):
    model: str
    messages: list[Message] = Field(min_length=1, max_length=500)
    max_tokens: int = Field(default=512, ge=1, le=32_000)
    temperature: float | None = Field(default=None, ge=0, le=2)


class NewKey(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    budget_tokens: int = Field(ge=1)
    rpm: int = Field(default=60, ge=1, le=10_000)
    models: list[str] = Field(min_length=1)


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.lock = threading.Lock()
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS keys (id TEXT PRIMARY KEY, name TEXT, key_sha256 TEXT UNIQUE,
              budget_tokens INTEGER, used_tokens INTEGER DEFAULT 0, rpm INTEGER, models TEXT, active INTEGER DEFAULT 1);
            CREATE TABLE IF NOT EXISTS audit (ts REAL, key_id TEXT, model TEXT, status INTEGER, prompt_sha256 TEXT,
              prompt_chars INTEGER, tokens INTEGER, estimated INTEGER, latency_ms REAL, error TEXT);
        """)

    def q(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur.fetchall()


class MockProvider:
    def chat(self, model: str, req: ChatRequest) -> dict:
        last = req.messages[-1].content
        text = f"[{model}] recebido: {len(last)} caracteres"
        prompt = estimate_tokens([m.model_dump() for m in req.messages])
        completion = min(req.max_tokens, max(1, len(text) // 4))
        return {"choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": prompt, "completion_tokens": completion,
                          "total_tokens": prompt + completion}}


class OpenAICompatibleProvider:
    def __init__(self, base_url: str, upstream_model: str, api_key_env: str | None,
                 transport: httpx.BaseTransport | None = None):
        self.base_url, self.upstream_model, self.api_key_env = base_url.rstrip("/"), upstream_model, api_key_env
        self.client = httpx.Client(timeout=120, transport=transport)

    def chat(self, model: str, req: ChatRequest) -> dict:
        headers = {}
        if self.api_key_env and os.environ.get(self.api_key_env):
            headers["authorization"] = f"Bearer {os.environ[self.api_key_env]}"
        payload = req.model_dump(exclude_none=True)
        payload["model"] = self.upstream_model
        r = self.client.post(f"{self.base_url}/v1/chat/completions", json=payload, headers=headers)
        if r.status_code >= 400:
            raise HTTPException(502, {"code": "upstream_error", "status": r.status_code})
        return r.json()


def build_providers(models: dict, transport: httpx.BaseTransport | None = None) -> dict:
    out = {}
    for name, cfg in models.items():
        if cfg["provider"] == "mock":
            out[name] = MockProvider()
        elif cfg["provider"] == "openai_compatible":
            out[name] = OpenAICompatibleProvider(cfg["base_url"], cfg.get("upstream_model", name),
                                                 cfg.get("api_key_env"), transport)
        else:
            raise ValueError(f"provedor desconhecido: {cfg['provider']}")
    return out


def create_app(data_dir: Path | None = None, models: dict | None = None,
               admin_key: str | None = None, transport: httpx.BaseTransport | None = None) -> FastAPI:
    data_dir = data_dir or Path(os.environ.get("APP_DATA_DIR", "runtime"))
    if models is None:
        cfg = os.environ.get("APP_MODELS_FILE")
        models = json.loads(Path(cfg).read_text()) if cfg else DEFAULT_MODELS
    admin_key = admin_key if admin_key is not None else os.environ.get("APP_ADMIN_KEY", "")
    store = Store(data_dir / "gateway.db")
    providers = build_providers(models, transport)
    windows: dict[str, deque] = defaultdict(deque)
    win_lock = threading.Lock()

    app = FastAPI(title="Gateway de LLMs", version="1.0.0")
    app.state.store = store

    def require_admin(x_admin_key: str | None = Header(default=None)):
        if not admin_key:
            raise HTTPException(503, {"code": "admin_disabled", "message": "defina APP_ADMIN_KEY"})
        if not x_admin_key or not hmac.compare_digest(_sha(x_admin_key), _sha(admin_key)):
            raise HTTPException(401, {"code": "unauthorized"})

    def require_key(authorization: str | None = Header(default=None)) -> dict:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(401, {"code": "unauthorized"})
        rows = store.q("SELECT id, name, budget_tokens, used_tokens, rpm, models, active FROM keys WHERE key_sha256=?",
                       (_sha(authorization[7:].strip()),))
        if not rows or not rows[0][6]:
            raise HTTPException(401, {"code": "unauthorized"})
        r = rows[0]
        return {"id": r[0], "name": r[1], "budget": r[2], "used": r[3], "rpm": r[4], "models": json.loads(r[5])}

    @app.get("/health")
    def health():
        return {"ok": True, "app": "llm_gateway", "models": sorted(providers)}

    @app.post("/admin/keys", dependencies=[Depends(require_admin)], status_code=201)
    def create_key(body: NewKey):
        unknown = set(body.models) - set(providers)
        if unknown:
            raise HTTPException(422, {"code": "unknown_model", "models": sorted(unknown)})
        plain = "vk-" + secrets.token_urlsafe(32)
        kid = "key_" + secrets.token_hex(6)
        store.q("INSERT INTO keys (id, name, key_sha256, budget_tokens, rpm, models) VALUES (?,?,?,?,?,?)",
                (kid, body.name, _sha(plain), body.budget_tokens, body.rpm, json.dumps(body.models)))
        return {"id": kid, "key": plain, "note": "guarde agora: a chave não será mostrada de novo"}

    @app.post("/admin/keys/{kid}/revoke", dependencies=[Depends(require_admin)])
    def revoke(kid: str):
        store.q("UPDATE keys SET active=0 WHERE id=?", (kid,))
        return {"id": kid, "active": False}

    @app.get("/admin/usage", dependencies=[Depends(require_admin)])
    def usage():
        rows = store.q("SELECT id, name, budget_tokens, used_tokens, rpm, models, active FROM keys")
        return [{"id": r[0], "name": r[1], "budget_tokens": r[2], "used_tokens": r[3], "rpm": r[4],
                 "models": json.loads(r[5]), "active": bool(r[6])} for r in rows]

    @app.get("/v1/models")
    def list_models(key: dict = Depends(require_key)):
        return {"object": "list", "data": [{"id": m, "object": "model"} for m in key["models"] if m in providers]}

    @app.post("/v1/chat/completions")
    def chat(req: ChatRequest, request: Request, key: dict = Depends(require_key)):
        t0 = time.perf_counter()
        msgs = [m.model_dump() for m in req.messages]
        prompt_sha = _sha(json.dumps(msgs, sort_keys=True))
        chars = sum(len(m["content"]) for m in msgs)

        def audit(status: int, tokens: int = 0, estimated: bool = True, error: str = ""):
            store.q("INSERT INTO audit VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (time.time(), key["id"], req.model, status, prompt_sha, chars, tokens, int(estimated),
                     (time.perf_counter() - t0) * 1000, error))

        if req.model not in providers:
            audit(404, error="unknown_model")
            raise HTTPException(404, {"code": "unknown_model"})
        if req.model not in key["models"]:
            audit(403, error="model_not_allowed")
            raise HTTPException(403, {"code": "model_not_allowed"})
        now = time.monotonic()
        with win_lock:
            w = windows[key["id"]]
            while w and now - w[0] > 60:
                w.popleft()
            if len(w) >= key["rpm"]:
                audit(429, error="rate_limited")
                raise HTTPException(429, {"code": "rate_limited"})
            w.append(now)
        need = estimate_tokens(msgs) + req.max_tokens
        remaining = key["budget"] - key["used"]
        if need > remaining:
            audit(429, error="budget_exceeded")
            raise HTTPException(429, {"code": "budget_exceeded", "remaining_tokens": remaining})
        resp = providers[req.model].chat(req.model, req)
        usage_ = resp.get("usage") or {}
        tokens = int(usage_.get("total_tokens") or need)
        estimated = "total_tokens" not in usage_
        store.q("UPDATE keys SET used_tokens = used_tokens + ? WHERE id=?", (tokens, key["id"]))
        audit(200, tokens, estimated)
        resp["model"] = req.model
        resp.setdefault("object", "chat.completion")
        resp["x_gateway"] = {"key_id": key["id"], "tokens": tokens, "estimated": estimated,
                             "remaining_tokens": remaining - tokens}
        return resp

    return app


app = create_app()
