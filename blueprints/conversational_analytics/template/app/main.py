"""Analytics por conversa — perguntas em linguagem natural viram SQL segura sobre os dados."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import guard
from .data import SCHEMA_DOC, connect
from .nl2sql import Refused, translate

PIPELINE = json.loads((Path(__file__).parent / "pipeline.json").read_text()) \
    if (Path(__file__).parent / "pipeline.json").exists() else {}

app = FastAPI(title="Analytics por conversa", version="1.0.0")
_con = connect()
_lock = threading.Lock()


class Ask(BaseModel):
    question: str = Field(min_length=3, max_length=500)


@app.get("/health")
def health():
    return {"ok": True, "app": "conversational_analytics", "pipeline": PIPELINE.get("pipeline_id")}


@app.get("/schema")
def schema():
    return SCHEMA_DOC


@app.post("/ask")
def ask(body: Ask):
    t0 = time.perf_counter()
    try:
        sql, engine = translate(body.question)
    except Refused as e:
        raise HTTPException(422, {"code": "blocked", "message": str(e)}) from None
    if sql is None:
        raise HTTPException(400, {"code": "not_understood",
                                  "message": "Não entendi a pergunta. Exemplo: 'faturamento por região em março'."})
    try:
        safe_sql = guard.check(sql)
    except guard.Blocked as e:
        raise HTTPException(422, {"code": "blocked", "message": str(e)}) from None
    with _lock:
        cur = _con.execute(safe_sql)
        cols = [d[0] for d in cur.description]
        rows = [list(r) for r in cur.fetchall()]
    return {"question": body.question, "sql": safe_sql, "engine": engine, "columns": cols,
            "rows": rows, "latency_ms": round((time.perf_counter() - t0) * 1000, 2)}
