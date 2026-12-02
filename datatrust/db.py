"""Database helpers."""
import psycopg
from psycopg.rows import dict_row

from . import config


def connect(url: str | None = None, autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(url or config.database_url(), row_factory=dict_row, autocommit=autocommit)
