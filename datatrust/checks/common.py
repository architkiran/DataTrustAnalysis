"""Shared types and helpers for data quality checks."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from psycopg import sql

IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


@dataclass
class Outcome:
    check_name: str
    table_name: str
    passed: bool
    observed: float | None = None
    threshold: str = ""
    detail: dict = field(default_factory=dict)


@dataclass
class Ctx:
    conn: object
    contract: dict          # row of dq.table_owners
    schema: str             # schema actually checked ('raw' or 'sandbox')
    now: datetime

    @property
    def table(self) -> str:
        return self.contract["table_name"]

    @property
    def ident(self) -> sql.Composed:
        return sql.SQL("{}.{}").format(sql.Identifier(self.schema), sql.Identifier(self.table))

    def col(self, name: str) -> sql.Identifier:
        if not IDENT.match(name):
            raise ValueError(f"bad identifier {name}")
        return sql.Identifier(name)

    def out(self, name: str, passed: bool, observed=None, threshold="", **detail) -> Outcome:
        return Outcome(name, self.table, passed, None if observed is None else float(observed), str(threshold), detail)
