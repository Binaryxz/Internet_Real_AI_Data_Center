"""Guarda de SQL: só um SELECT, só tabelas permitidas, sem funções de arquivo/sistema.

Toda SQL — venha do motor de regras ou de um LLM — passa por aqui antes de rodar.
"""

from __future__ import annotations

import sqlglot
from sqlglot import exp

ALLOWED_TABLES = {"vendas"}
MAX_LIMIT = 1000
FORBIDDEN_NODES = (
    exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command,
    exp.Merge, exp.Pragma, exp.Set, exp.Use, exp.Transaction, exp.Commit, exp.Rollback,
)
FORBIDDEN_FUNC_FRAGMENTS = ("read_", "glob", "copy", "export", "import", "attach", "install", "load",
                            "system", "getenv", "httpfs", "query_table", "sniff")


class Blocked(ValueError):
    pass


def check(sql: str) -> str:
    """Valida e devolve a SQL normalizada (com LIMIT). Levanta Blocked se insegura."""
    try:
        statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except sqlglot.errors.ParseError as e:
        raise Blocked(f"SQL inválida: {e.errors[0]['description'] if e.errors else e}") from None
    if len(statements) != 1:
        raise Blocked("apenas uma instrução é permitida")
    tree = statements[0]
    if not isinstance(tree, exp.Select):
        raise Blocked(f"apenas SELECT é permitido (recebido {type(tree).__name__})")
    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise Blocked(f"operação proibida: {type(node).__name__}")
        if isinstance(node, (exp.Anonymous, exp.Func)):
            name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()
            if any(f in name for f in FORBIDDEN_FUNC_FRAGMENTS):
                raise Blocked(f"função proibida: {name}")
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if table.args.get("db") or table.args.get("catalog"):
            raise Blocked("referência a schema/catálogo externo proibida")
        name = table.name.lower()
        if not name:
            raise Blocked("fonte de dados não permitida")
        if name not in ALLOWED_TABLES and name not in ctes:
            raise Blocked(f"tabela não permitida: {name}")
    limit = tree.args.get("limit")
    if limit is None:
        tree = tree.limit(MAX_LIMIT)
    else:
        try:
            if int(limit.expression.name) > MAX_LIMIT:
                tree = tree.limit(MAX_LIMIT)
        except (AttributeError, ValueError):
            tree = tree.limit(MAX_LIMIT)
    return tree.sql(dialect="duckdb")
