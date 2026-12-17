"""Read-only warehouse access.

Defence in depth: (1) connect with a read-only DB user, (2) this module
rejects anything that is not a single SELECT, (3) rows are capped.
Statement timeouts belong on the DB user (e.g. Postgres
`ALTER ROLE deckllm SET statement_timeout = '30s'`)."""

from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlalchemy import create_engine, inspect, text

_FORBIDDEN = (exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter,
              exp.Merge, exp.Command, exp.TruncateTable)


class UnsafeSQL(ValueError):
    pass


def guard_sql(sql: str, dialect: str | None = None) -> str:
    """Return the SQL if it is one read-only query, else raise UnsafeSQL."""
    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except sqlglot.errors.ParseError as e:
        raise UnsafeSQL(f"could not parse SQL: {e}") from e
    if len(statements) != 1:
        raise UnsafeSQL("exactly one statement is allowed")
    tree = statements[0]
    if not isinstance(tree, exp.Query):
        raise UnsafeSQL(f"only SELECT queries are allowed, got {type(tree).__name__}")
    for node in tree.walk():
        if isinstance(node, _FORBIDDEN):
            raise UnsafeSQL(f"forbidden operation: {type(node).__name__}")
    return sql.strip().rstrip(";")


def _clean(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    return v


@dataclass
class QueryResult:
    id: str
    purpose: str
    sql: str
    columns: list[str]
    rows: list[list]
    truncated: bool = False

    def to_dict(self) -> dict:
        return self.__dict__.copy()

    def column(self, name: str) -> list:
        i = self.columns.index(name)
        return [r[i] for r in self.rows]


class Warehouse:
    def __init__(self, url: str, dialect: str | None = None, max_rows: int = 1000):
        if url.startswith("sqlite:///"):  # open SQLite files read-only at the driver level too
            uri = Path(url[len("sqlite:///"):]).resolve().as_uri() + "?mode=ro"  # works on Windows too
            self.engine = create_engine("sqlite://", creator=lambda: sqlite3.connect(uri, uri=True))
        else:
            self.engine = create_engine(url)
        self.dialect = dialect or self.engine.dialect.name
        self.max_rows = max_rows

    def run(self, qid: str, purpose: str, sql: str) -> QueryResult:
        sql = guard_sql(sql, self.dialect)
        with self.engine.connect() as conn:
            cur = conn.execute(text(sql))
            columns = list(cur.keys())
            rows = cur.fetchmany(self.max_rows + 1)
        truncated = len(rows) > self.max_rows
        rows = [[_clean(v) for v in r] for r in rows[: self.max_rows]]
        return QueryResult(qid, purpose, sql, columns, rows, truncated)

    def schema(self) -> dict[str, list[str]]:
        insp = inspect(self.engine)
        return {t: [c["name"] for c in insp.get_columns(t)] for t in insp.get_table_names()}
