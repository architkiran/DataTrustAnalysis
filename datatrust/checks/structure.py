"""Volume, uniqueness, schema drift and null-rate checks."""
from __future__ import annotations

import json
import statistics

from psycopg import sql

from .common import Ctx, Outcome


def volume(c: Ctx, groups: int = 15) -> list[Outcome]:
    out = []
    total = c.conn.execute(sql.SQL("SELECT count(*) AS n FROM {t}").format(t=c.ident)).fetchone()["n"]
    lo, hi = c.contract["min_rows"], c.contract["max_rows"]
    ok = (lo is None or total >= lo) and (hi is None or total <= hi)
    out.append(c.out("volume", ok, total, f"rows in [{lo}, {hi}]", scope="table_total"))
    tc = c.contract["time_column"]
    if tc and c.contract["schedule_type"] != "sec_cadence":
        rows = c.conn.execute(sql.SQL(
            "SELECT {t} AS d, count(*) AS n FROM {tbl} GROUP BY 1 ORDER BY 1 DESC LIMIT %s").format(
            t=c.col(tc), tbl=c.ident), (groups,)).fetchall()
        if len(rows) >= 5:
            latest, prior = rows[0]["n"], [r["n"] for r in rows[1:]]
            med = statistics.median(prior)
            ratio = latest / med if med else 0
            out.append(c.out("volume", 0.8 <= ratio <= 1.5, round(ratio, 3), "latest period rows within 0.8x to 1.5x of median",
                             scope="latest_period", latest_period=rows[0]["d"].isoformat(), latest_rows=latest, median_rows=med))
    return out


def uniqueness(c: Ctx) -> list[Outcome]:
    keys = sql.SQL(", ").join(c.col(k) for k in c.contract["key_columns"])
    n = c.conn.execute(sql.SQL(
        "SELECT count(*) AS n FROM (SELECT 1 FROM {t} GROUP BY {k} HAVING count(*) > 1) x").format(
        t=c.ident, k=keys)).fetchone()["n"]
    return [c.out("uniqueness", n == 0, n, "0 duplicate keys", key=c.contract["key_columns"])]


def _columns(c: Ctx) -> dict:
    rows = c.conn.execute(
        "SELECT column_name, data_type FROM information_schema.columns WHERE table_schema=%s AND table_name=%s",
        (c.schema, c.table)).fetchall()
    return {r["column_name"]: r["data_type"] for r in rows}


def schema_drift(c: Ctx) -> list[Outcome]:
    cols = _columns(c)
    required = c.contract["required_columns"]
    missing = sorted(set(required) - set(cols))
    retyped = {k: {"expected": v, "found": cols[k]} for k, v in required.items() if k in cols and cols[k] != v}
    prev = c.conn.execute(
        "SELECT columns FROM dq.schema_snapshots WHERE schema_name=%s AND table_name=%s ORDER BY captured_at DESC LIMIT 1",
        (c.schema, c.table)).fetchone()
    added = removed = []
    if prev:
        before = prev["columns"]
        added, removed = sorted(set(cols) - set(before)), sorted(set(before) - set(cols))
    c.conn.execute("INSERT INTO dq.schema_snapshots (schema_name, table_name, columns) VALUES (%s,%s,%s)",
                   (c.schema, c.table, json.dumps(cols)))
    problems = len(missing) + len(retyped) + len(added) + len(removed)
    outs = [c.out("schema_drift", problems == 0, problems, "0 contract or snapshot differences",
                  missing_required=missing, type_changed=retyped, added=added, removed=removed)]
    if c.schema == "raw" and c.contract["source"]:
        outs.append(_response_shape(c))
    return outs


def _response_shape(c: Ctx, history: int = 20) -> Outcome:
    """Flag keys that are new compared with everything seen recently, or keys that every recent response had but the
    latest lacks. Comparing against a window (not just the previous pull) avoids false alarms when different
    entities share an endpoint."""
    changes = {}
    for ep in c.conn.execute("SELECT DISTINCT endpoint FROM dq.response_shapes WHERE source=%s",
                             (c.contract["source"],)).fetchall():
        rows = c.conn.execute(
            "SELECT keys FROM dq.response_shapes WHERE source=%s AND endpoint=%s ORDER BY captured_at DESC, ctid DESC LIMIT %s",
            (c.contract["source"], ep["endpoint"], history + 1)).fetchall()
        if len(rows) < 2:
            continue
        latest, prior = set(rows[0]["keys"]), [set(r["keys"]) for r in rows[1:]]
        added = latest - set.union(*prior)
        removed = set.intersection(*prior) - latest
        if added or removed:
            changes[ep["endpoint"]] = {"added": sorted(added), "removed": sorted(removed)}
    return c.out("response_shape_drift", not changes, len(changes), "API response keys unchanged", changes=changes)


def null_rate(c: Ctx, window_days: int = 10, abs_max: float = 0.05, spike_delta: float = 0.05) -> list[Outcome]:
    outs = []
    tc = c.contract["time_column"]
    for col in c.contract["null_columns"]:
        if tc:
            q = sql.SQL("""
                WITH m AS (SELECT max({t}) AS mx FROM {tbl})
                SELECT avg(CASE WHEN {c} IS NULL THEN 1.0 ELSE 0 END) FILTER (WHERE {t} > m.mx - %s) AS recent,
                       avg(CASE WHEN {c} IS NULL THEN 1.0 ELSE 0 END) FILTER (WHERE {t} <= m.mx - %s) AS baseline
                FROM {tbl}, m""").format(t=c.col(tc), c=c.col(col), tbl=c.ident)
            r = c.conn.execute(q, (window_days, window_days)).fetchone()
        else:
            q = sql.SQL("SELECT avg(CASE WHEN {c} IS NULL THEN 1.0 ELSE 0 END) AS recent, 0 AS baseline FROM {tbl}").format(
                c=c.col(col), tbl=c.ident)
            r = c.conn.execute(q).fetchone()
        recent = float(r["recent"] or 0)
        base = float(r["baseline"] or 0)
        ok = recent <= abs_max and (recent - base) <= spike_delta
        outs.append(c.out("null_rate", ok, round(recent, 4), f"recent <= {abs_max} and spike <= {spike_delta}",
                          column=col, baseline=round(base, 4)))
    return outs
