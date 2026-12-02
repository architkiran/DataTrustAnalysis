"""Fast idempotent loading. Row by row inserts over a network (Neon, Supabase) take hours for EDGAR facts,
so rows are COPYed into a temp table and inserted in one statement."""
from __future__ import annotations


def bulk_insert(conn, table: str, columns: list[str], rows: list, conflict: str) -> int:
    """Insert rows, skipping existing keys. Returns the number of rows actually inserted."""
    if not rows:
        return 0
    cols = ", ".join(columns)
    with conn.transaction():
        conn.execute(f"CREATE TEMP TABLE _stage ON COMMIT DROP AS SELECT {cols} FROM {table} WITH NO DATA")
        with conn.cursor() as cur, cur.copy(f"COPY _stage ({cols}) FROM STDIN") as cp:
            for r in rows:
                cp.write_row(r)
        return conn.execute(
            f"INSERT INTO {table} ({cols}) SELECT {cols} FROM _stage ON CONFLICT ({conflict}) DO NOTHING").rowcount
