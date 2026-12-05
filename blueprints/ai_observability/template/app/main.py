"""Observabilidade de IA — recebe spans no formato OpenTelemetry GenAI, agrega custo, tokens e latência.

- Camada de mapeamento: as convenções GenAI estão em status Development e mudam de nome;
  `ATTR_ALIASES` traduz nomes antigos para os atuais num só lugar.
- Conteúdo de prompts/respostas é descartado por padrão. Com APP_CAPTURE_CONTENT=1 é
  guardado com redação de PII (e-mail, CPF, cartão, telefone).
- Autenticação por APP_API_KEY (ingestão e leitura). Sem chave configurada, a API recusa (503).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sqlite3
import statistics
import threading
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

ATTR_ALIASES = {
    "gen_ai.system": "gen_ai.provider.name",
    "gen_ai.usage.prompt_tokens": "gen_ai.usage.input_tokens",
    "gen_ai.usage.completion_tokens": "gen_ai.usage.output_tokens",
    "llm.model": "gen_ai.request.model",
}
CONTENT_ATTRS = {"gen_ai.input.messages", "gen_ai.output.messages", "gen_ai.prompt", "gen_ai.completion",
                 "gen_ai.system_instructions"}
# Preços em US$ por 1M tokens (entrada, saída). Configure com APP_PRICES_FILE.
DEFAULT_PRICES = {"mock-small": [0.10, 0.40], "mock-large": [1.00, 4.00]}

PII = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[email]"),
    (re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b"), "[cpf]"),
    (re.compile(r"\b\d(?:[ -]?\d){12,15}\b"), "[cartao]"),
    (re.compile(r"\(?\b\d{2}\)?\s?9?\d{4}-?\d{4}\b"), "[telefone]"),
]


def redact(text: str) -> str:
    for pat, repl in PII:
        text = pat.sub(repl, text)
    return text


def normalize(attrs: dict) -> dict:
    out = {}
    for k, v in attrs.items():
        out[ATTR_ALIASES.get(k, k)] = v
    return out


class Span(BaseModel):
    trace_id: str = Field(min_length=1, max_length=64)
    span_id: str = Field(min_length=1, max_length=64)
    name: str = Field(max_length=200)
    start_ms: float
    end_ms: float
    attributes: dict = Field(default_factory=dict)


class Batch(BaseModel):
    spans: list[Span] = Field(min_length=1, max_length=1000)


def create_app(data_dir: Path | None = None, api_key: str | None = None, capture_content: bool | None = None,
               prices: dict | None = None) -> FastAPI:
    data_dir = data_dir or Path(os.environ.get("APP_DATA_DIR", "runtime"))
    data_dir.mkdir(parents=True, exist_ok=True)
    api_key = api_key if api_key is not None else os.environ.get("APP_API_KEY", "")
    capture = capture_content if capture_content is not None else os.environ.get("APP_CAPTURE_CONTENT") == "1"
    if prices is None:
        pf = os.environ.get("APP_PRICES_FILE")
        prices = json.loads(Path(pf).read_text()) if pf else DEFAULT_PRICES
    db = sqlite3.connect(str(data_dir / "traces.db"), check_same_thread=False)
    lock = threading.Lock()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS spans (trace_id TEXT, span_id TEXT PRIMARY KEY, name TEXT, model TEXT,
          provider TEXT, operation TEXT, input_tokens INTEGER, output_tokens INTEGER, duration_ms REAL,
          error TEXT, attributes TEXT);
    """)

    app = FastAPI(title="Observabilidade de IA", version="1.0.0")
    app.state.db_path = data_dir / "traces.db"

    def auth(x_api_key: str | None = Header(default=None)):
        if not api_key:
            raise HTTPException(503, {"code": "auth_not_configured", "message": "defina APP_API_KEY"})
        if not x_api_key or not hmac.compare_digest(hashlib.sha256(x_api_key.encode()).digest(),
                                                    hashlib.sha256(api_key.encode()).digest()):
            raise HTTPException(401, {"code": "unauthorized"})

    @app.get("/health")
    def health():
        return {"ok": True, "app": "ai_observability", "capture_content": capture}

    @app.post("/v1/traces", dependencies=[Depends(auth)], status_code=202)
    def ingest(batch: Batch):
        rows = []
        for s in batch.spans:
            if s.end_ms < s.start_ms:
                raise HTTPException(422, {"code": "invalid_span", "span_id": s.span_id})
            a = normalize(s.attributes)
            kept = {}
            for k, v in a.items():
                if k in CONTENT_ATTRS:
                    if capture:
                        kept[k] = redact(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
                    continue
                kept[k] = redact(v) if isinstance(v, str) else v
            rows.append((s.trace_id, s.span_id, s.name, a.get("gen_ai.request.model") or a.get("gen_ai.response.model"),
                         a.get("gen_ai.provider.name"), a.get("gen_ai.operation.name"),
                         int(a.get("gen_ai.usage.input_tokens") or 0), int(a.get("gen_ai.usage.output_tokens") or 0),
                         s.end_ms - s.start_ms, a.get("error.type"), json.dumps(kept, ensure_ascii=False)))
        with lock:
            db.executemany("INSERT OR REPLACE INTO spans VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
            db.commit()
        return {"accepted": len(rows)}

    @app.get("/v1/summary", dependencies=[Depends(auth)])
    def summary():
        with lock:
            rows = db.execute("SELECT model, input_tokens, output_tokens, duration_ms, error FROM spans "
                              "WHERE model IS NOT NULL").fetchall()
        by: dict[str, dict] = {}
        for model, tin, tout, dur, err in rows:
            m = by.setdefault(model, {"calls": 0, "errors": 0, "input_tokens": 0, "output_tokens": 0, "lat": []})
            m["calls"] += 1
            m["errors"] += 1 if err else 0
            m["input_tokens"] += tin
            m["output_tokens"] += tout
            m["lat"].append(dur)
        out = []
        for model, m in sorted(by.items()):
            lat = sorted(m.pop("lat"))
            p_in, p_out = prices.get(model, [None, None])
            cost = None if p_in is None else round((m["input_tokens"] * p_in + m["output_tokens"] * p_out) / 1e6, 6)
            out.append({"model": model, **m, "cost_usd": cost, "priced": p_in is not None,
                        "p50_ms": round(statistics.median(lat), 2),
                        "p95_ms": round(lat[max(0, int(round(0.95 * len(lat))) - 1)], 2)})
        return {"models": out}

    @app.get("/v1/traces/{trace_id}", dependencies=[Depends(auth)])
    def trace(trace_id: str):
        with lock:
            rows = db.execute("SELECT span_id, name, model, duration_ms, error, attributes FROM spans "
                              "WHERE trace_id=?", (trace_id,)).fetchall()
        if not rows:
            raise HTTPException(404, {"code": "not_found"})
        return {"trace_id": trace_id, "spans": [
            {"span_id": r[0], "name": r[1], "model": r[2], "duration_ms": r[3], "error": r[4],
             "attributes": json.loads(r[5])} for r in rows]}

    return app


app = create_app()
