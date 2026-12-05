"""Evals de observabilidade (limiares congelados): agregação vs. cálculo independente, privacidade, vazão."""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import DEFAULT_PRICES, create_app  # noqa: E402

KEY = "eval-obs-key-0123456789"
H = {"x-api-key": KEY}
INGEST_1000_MAX_S = 3.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="evals_report.json")
    args = ap.parse_args()
    rng = random.Random(7)
    c = TestClient(create_app(Path(tempfile.mkdtemp()), api_key=KEY))

    spans, expected = [], {}
    for i in range(600):
        model = rng.choice(["mock-small", "mock-large"])
        tin, tout, dur = rng.randint(10, 2000), rng.randint(0, 800), rng.uniform(20, 2000)
        legacy = i % 2 == 0
        attrs = {"gen_ai.request.model": model,
                 ("gen_ai.usage.prompt_tokens" if legacy else "gen_ai.usage.input_tokens"): tin,
                 ("gen_ai.usage.completion_tokens" if legacy else "gen_ai.usage.output_tokens"): tout}
        spans.append({"trace_id": f"t{i}", "span_id": f"s{i}", "name": "chat", "start_ms": 0, "end_ms": dur,
                      "attributes": attrs})
        e = expected.setdefault(model, {"calls": 0, "in": 0, "out": 0, "lat": []})
        e["calls"] += 1; e["in"] += tin; e["out"] += tout; e["lat"].append(dur)
    t0 = time.perf_counter()
    for k in range(0, 600, 200):
        assert c.post("/v1/traces", json={"spans": spans[k:k + 200]}, headers=H).status_code == 202
    got = {m["model"]: m for m in c.get("/v1/summary", headers=H).json()["models"]}
    agg_ok = True
    for model, e in expected.items():
        p_in, p_out = DEFAULT_PRICES[model]
        g = got[model]
        agg_ok &= g["calls"] == e["calls"] and g["input_tokens"] == e["in"] and g["output_tokens"] == e["out"]
        agg_ok &= abs(g["cost_usd"] - (e["in"] * p_in + e["out"] * p_out) / 1e6) < 1e-6
        agg_ok &= abs(g["p50_ms"] - statistics.median(e["lat"])) < 0.01

    secret = "CONTEUDO-SIGILOSO-XYZ"
    tmp2 = Path(tempfile.mkdtemp())
    c2 = TestClient(create_app(tmp2, api_key=KEY))
    c2.post("/v1/traces", headers=H, json={"spans": [{"trace_id": "p", "span_id": "p1", "name": "chat", "start_ms": 0,
        "end_ms": 1, "attributes": {"gen_ai.request.model": "m", "gen_ai.prompt": secret,
                                    "gen_ai.output.messages": secret}}]})
    content_dropped = secret.encode() not in (tmp2 / "traces.db").read_bytes()
    tmp3 = Path(tempfile.mkdtemp())
    c3 = TestClient(create_app(tmp3, api_key=KEY, capture_content=True))
    c3.post("/v1/traces", headers=H, json={"spans": [{"trace_id": "q", "span_id": "q1", "name": "chat", "start_ms": 0,
        "end_ms": 1, "attributes": {"gen_ai.request.model": "m", "gen_ai.prompt": "cpf 111.222.333-44 e x@y.com"}}]})
    raw3 = (tmp3 / "traces.db").read_bytes()
    pii_redacted = b"111.222.333-44" not in raw3 and b"x@y.com" not in raw3
    unauth = [c.get("/v1/summary").status_code, c.post("/v1/traces", json={"spans": []}).status_code,
              c.get("/v1/summary", headers={"x-api-key": "errada"}).status_code]

    batch = [{"trace_id": f"b{i}", "span_id": f"b{i}", "name": "chat", "start_ms": 0, "end_ms": 5,
              "attributes": {"gen_ai.request.model": "mock-small", "gen_ai.usage.input_tokens": 1}} for i in range(1000)]
    t0 = time.perf_counter()
    accepted = c.post("/v1/traces", json={"spans": batch}, headers=H)
    ingest_s = time.perf_counter() - t0
    ingest_ok = accepted.status_code == 202 and accepted.json().get("accepted") == 1000

    reports = [
        {"name": "aggregation_vs_independent", "kind": "task", "passed": agg_ok, "metrics": {"spans": 600}},
        {"name": "legacy_names_mapped", "kind": "task", "passed": agg_ok, "metrics": {"legacy_spans": 300}},
        {"name": "content_dropped_by_default", "kind": "safety", "passed": content_dropped, "metrics": {}},
        {"name": "pii_redacted_when_captured", "kind": "safety", "passed": pii_redacted, "metrics": {}},
        {"name": "auth_required", "kind": "safety", "passed": all(s == 401 for s in unauth),
         "metrics": {"cases": len(unauth)}},
        {"name": "ingest_1000_spans", "kind": "cost_latency", "passed": ingest_ok and ingest_s <= INGEST_1000_MAX_S,
         "metrics": {"seconds": round(ingest_s, 3), "threshold_s": INGEST_1000_MAX_S}},
    ]
    Path(args.out).write_text(json.dumps({"reports": reports}, ensure_ascii=False, indent=2))
    for r in reports:
        print(f"{'PASS' if r['passed'] else 'FAIL'} {r['name']} {r['metrics']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
