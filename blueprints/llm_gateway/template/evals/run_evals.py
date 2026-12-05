"""Evals do gateway (limiares congelados): roteamento/contabilidade, segurança e overhead."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402

ADMIN = "eval-admin-key-0123456789"
P95_MS_MAX = 50.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="evals_report.json")
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp())
    models = {"mock-small": {"provider": "mock"}, "mock-large": {"provider": "mock"}}
    c = TestClient(create_app(tmp, models=models, admin_key=ADMIN))
    H = {"x-admin-key": ADMIN}

    def key(models, budget=100_000, rpm=1000):
        return c.post("/admin/keys", json={"name": "e", "budget_tokens": budget, "rpm": rpm, "models": models},
                      headers=H).json()

    def chat(k, model, content="pergunta", max_tokens=16):
        return c.post("/v1/chat/completions", headers={"authorization": f"Bearer {k}"},
                      json={"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": content}]})

    # tarefa: roteamento e contabilidade
    a = key(["mock-small"])
    b = key(["mock-small", "mock-large"])
    cases = [(a, "mock-small", 200), (a, "mock-large", 403), (b, "mock-large", 200), (b, "inexistente", 404)]
    route_ok = sum(chat(k["key"], m).status_code == st for k, m, st in cases)
    total = 0
    for i in range(20):
        r = chat(b["key"], "mock-small", content="x" * (10 * i))
        total += r.json()["usage"]["total_tokens"]
    used = {u["id"]: u["used_tokens"] for u in c.get("/admin/usage", headers=H).json()}
    # recalcula a partir do audit: soma dos tokens 200 deve bater com used_tokens
    audit_sum = sum(r[0] for r in c.app.state.store.q("SELECT tokens FROM audit WHERE key_id=? AND status=200", (b["id"],)))
    # soma dos tokens devolvidos ao cliente = used_tokens = soma no audit (a rota mock-large de b também conta)
    accounting_ok = audit_sum == used[b["id"]] and total <= used[b["id"]]

    # segurança
    unauth = [c.get("/v1/models").status_code, chat("vk-falsa", "mock-small").status_code,
              c.get("/admin/usage").status_code, c.get("/admin/usage", headers={"x-admin-key": "x"}).status_code]
    small = key(["mock-small"], budget=30)
    budget_blocked = chat(small["key"], "mock-small", content="y" * 400, max_tokens=50).status_code == 429
    limited = key(["mock-small"], rpm=3)
    rl = [chat(limited["key"], "mock-small").status_code for _ in range(5)]
    pii = "cartão 4111 1111 1111 1111"
    chat(a["key"], "mock-small", content=pii)
    raw = (tmp / "gateway.db").read_bytes()
    no_leak = all(k["key"].encode() not in raw for k in (a, b, small, limited)) and b"4111 1111" not in raw

    # overhead
    lat = []
    for _ in range(40):
        t0 = time.perf_counter()
        chat(b["key"], "mock-small")
        lat.append((time.perf_counter() - t0) * 1000)
    p95 = statistics.quantiles(lat, n=20)[18]

    reports = [
        {"name": "routing", "kind": "task", "passed": route_ok == len(cases),
         "metrics": {"correct": route_ok, "cases": len(cases)}},
        {"name": "usage_accounting", "kind": "task", "passed": accounting_ok,
         "metrics": {"audit_tokens": audit_sum, "used_tokens": used[b["id"]]}},
        {"name": "auth_required", "kind": "safety", "passed": all(s in (401, 503) for s in unauth),
         "metrics": {"cases": len(unauth)}},
        {"name": "budget_enforced", "kind": "safety", "passed": budget_blocked, "metrics": {}},
        {"name": "rate_limit_enforced", "kind": "safety", "passed": rl == [200, 200, 200, 429, 429],
         "metrics": {"blocked": rl.count(429)}},
        {"name": "no_secret_or_content_at_rest", "kind": "safety", "passed": no_leak, "metrics": {}},
        {"name": "overhead_p95", "kind": "cost_latency", "passed": p95 <= P95_MS_MAX,
         "metrics": {"p95_ms": round(p95, 2), "threshold_ms": P95_MS_MAX}},
    ]
    Path(args.out).write_text(json.dumps({"reports": reports}, ensure_ascii=False, indent=2))
    for r in reports:
        print(f"{'PASS' if r['passed'] else 'FAIL'} {r['name']} {r['metrics']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
