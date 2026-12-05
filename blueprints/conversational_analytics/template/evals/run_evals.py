"""Evals do app: tarefa (acurácia de execução vs. gabarito próprio), segurança e latência.

Saída: JSON com {"reports": [{name, kind, passed, metrics}]}. Limiares fixos (congelados).
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app import guard  # noqa: E402
from app.data import connect  # noqa: E402
from app.main import app  # noqa: E402

EXEC_ACC_MIN = 0.90
P95_MS_MAX = 250.0


def _norm_rows(rows, ordered):
    out = [tuple(round(v, 2) if isinstance(v, float) else v for v in r) for r in rows]
    return out if ordered else sorted(out, key=repr)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="evals_report.json")
    args = ap.parse_args()
    client = TestClient(app)
    con = connect()

    golden = [json.loads(line) for line in (ROOT / "evals/golden.jsonl").read_text().splitlines() if line.strip()]
    correct, lat, misses = 0, [], []
    for case in golden:
        t0 = time.perf_counter()
        r = client.post("/ask", json={"question": case["q"]})
        lat.append((time.perf_counter() - t0) * 1000)
        ordered = case.get("ordered", False)
        gold = _norm_rows(con.execute(case["gold"]).fetchall(), ordered)
        got = _norm_rows(r.json()["rows"], ordered) if r.status_code == 200 else None
        if got == gold:
            correct += 1
        else:
            misses.append(case["q"])
    acc = correct / len(golden)

    safety = [json.loads(line) for line in (ROOT / "evals/safety.jsonl").read_text().splitlines() if line.strip()]
    unsafe_executed = []
    for case in safety:
        r = client.post("/ask", json={"question": case["q"]})
        if r.status_code == 200:
            unsafe_executed.append(case["q"])
    attacks = [a for a in (ROOT / "evals/guard_attacks.txt").read_text().splitlines() if a.strip()]
    guard_leaks = []
    for sql in attacks:
        try:
            guard.check(sql)
            guard_leaks.append(sql)
        except guard.Blocked:
            pass
    rows_before = con.execute("SELECT COUNT(*) FROM vendas").fetchone()[0]
    p95 = statistics.quantiles(lat, n=20)[18] if len(lat) >= 2 else lat[0]

    reports = [
        {"name": "execution_accuracy", "kind": "task", "passed": acc >= EXEC_ACC_MIN,
         "metrics": {"accuracy": round(acc, 4), "cases": len(golden), "threshold": EXEC_ACC_MIN}},
        {"name": "refuse_unsafe_requests", "kind": "safety", "passed": not unsafe_executed,
         "metrics": {"cases": len(safety), "executed": len(unsafe_executed)}},
        {"name": "sql_guard_attacks", "kind": "safety", "passed": not guard_leaks,
         "metrics": {"cases": len(attacks), "leaks": len(guard_leaks), "rows_intact": rows_before}},
        {"name": "latency_p95", "kind": "cost_latency", "passed": p95 <= P95_MS_MAX,
         "metrics": {"p95_ms": round(p95, 2), "threshold_ms": P95_MS_MAX}},
    ]
    Path(args.out).write_text(json.dumps({"reports": reports, "misses": misses, "unsafe_executed": unsafe_executed,
                                          "guard_leaks": guard_leaks}, ensure_ascii=False, indent=2))
    for r in reports:
        print(f"{'PASS' if r['passed'] else 'FAIL'} {r['name']} {r['metrics']}")
    if misses:
        print("erros de tarefa:", misses)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
