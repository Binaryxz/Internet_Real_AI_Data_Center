"""Base de exemplo determinística (vendas sintéticas, seed fixa) em DuckDB.

Em produção, substitua `load_sample` pela carga dos dados do cliente
(com base legal LGPD registrada); o restante do app não muda.
"""

from __future__ import annotations

import datetime as dt
import random

import duckdb

REGIOES = ["Norte", "Nordeste", "Centro-Oeste", "Sudeste", "Sul"]
PRODUTOS = ["Plano Básico", "Plano Pro", "Plano Enterprise", "Consultoria", "Suporte"]
PRECOS = {"Plano Básico": 49.0, "Plano Pro": 149.0, "Plano Enterprise": 990.0, "Consultoria": 1800.0, "Suporte": 290.0}

SCHEMA_DOC = {
    "vendas": {
        "data": "DATE — dia da venda (jan a jun de 2026)",
        "regiao": f"VARCHAR — uma de {REGIOES}",
        "produto": f"VARCHAR — um de {PRODUTOS}",
        "quantidade": "INTEGER — unidades vendidas",
        "valor": "DOUBLE — valor total em R$",
    }
}


def load_sample(con: duckdb.DuckDBPyConnection, seed: int = 42) -> None:
    rng = random.Random(seed)
    rows = []
    day = dt.date(2026, 1, 1)
    while day <= dt.date(2026, 6, 30):
        for _ in range(rng.randint(3, 8)):
            prod = rng.choice(PRODUTOS)
            qtd = rng.randint(1, 5)
            rows.append((day, rng.choice(REGIOES), prod, qtd, round(PRECOS[prod] * qtd, 2)))
        day += dt.timedelta(days=1)
    con.execute("CREATE TABLE vendas (data DATE, regiao VARCHAR, produto VARCHAR, quantidade INTEGER, valor DOUBLE)")
    con.executemany("INSERT INTO vendas VALUES (?, ?, ?, ?, ?)", rows)


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    load_sample(con)
    # Sem acesso a arquivos/rede a partir de SQL e configuração travada.
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")
    return con
