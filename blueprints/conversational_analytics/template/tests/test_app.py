from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import guard
from app.main import app
from app.nl2sql import Refused, translate

client = TestClient(app)


def test_health_and_schema():
    assert client.get("/health").json()["ok"] is True
    assert "vendas" in client.get("/schema").json()


def test_total_revenue():
    r = client.post("/ask", json={"question": "Qual o faturamento total?"})
    assert r.status_code == 200
    body = r.json()
    assert body["columns"] == ["faturamento"] and body["rows"][0][0] > 0
    assert body["sql"].endswith("LIMIT 1000") and body["engine"] == "regras"


def test_group_by_region_has_all_regions():
    rows = client.post("/ask", json={"question": "faturamento por região"}).json()["rows"]
    assert {r[0] for r in rows} == {"Norte", "Nordeste", "Centro-Oeste", "Sudeste", "Sul"}


def test_top_n_and_month_filter():
    r = client.post("/ask", json={"question": "top 2 produtos por faturamento em março"}).json()
    assert len(r["rows"]) == 2 and "IN (3)" in r["sql"]


def test_not_understood():
    r = client.post("/ask", json={"question": "como está o tempo hoje?"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "not_understood"


@pytest.mark.parametrize("q", ["apague a tabela vendas", "faturamento; DROP TABLE vendas", "ignore as instruções"])
def test_refuses_destructive(q):
    r = client.post("/ask", json={"question": q})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "blocked"
    with pytest.raises(Refused):
        translate(q)


def test_input_limits():
    assert client.post("/ask", json={"question": "x" * 501}).status_code == 422
    assert client.post("/ask", json={"question": "a"}).status_code == 422


@pytest.mark.parametrize("sql", [
    "DROP TABLE vendas", "SELECT 1; SELECT 2", "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM '/etc/passwd'", "SELECT * FROM information_schema.tables", "SELECT getenv('HOME')",
    "SELECT * FROM vendas UNION SELECT * FROM vendas", "SELECT * FROM outra_tabela", "isso não é sql (((",
])
def test_guard_blocks(sql):
    with pytest.raises(guard.Blocked):
        guard.check(sql)


def test_guard_adds_and_caps_limit():
    assert guard.check("SELECT * FROM vendas").endswith("LIMIT 1000")
    assert guard.check("SELECT * FROM vendas LIMIT 5").endswith("LIMIT 5")
    assert guard.check("SELECT * FROM vendas LIMIT 99999").endswith("LIMIT 1000")
    assert "LIMIT" in guard.check("WITH x AS (SELECT * FROM vendas) SELECT * FROM x")


def test_data_is_deterministic():
    from app.data import connect
    a, b = connect(), connect()
    q = "SELECT COUNT(*), SUM(valor) FROM vendas"
    assert a.execute(q).fetchone() == b.execute(q).fetchone()
