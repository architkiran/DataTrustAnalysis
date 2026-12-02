"""Controlled fault injector. Faults are applied ONLY to a copy of the data in the sandbox schema,
so real-world results are never contaminated. Every injection is written to dq.fault_log as ground truth."""
from __future__ import annotations

import json

from psycopg import sql

TARGET = "ecb_fx_rates"

DESCRIPTIONS = {
    "late_fx": "Latest 3 days of ECB rates never arrived",
    "duplicated_batch": "Latest ECB batch loaded twice",
    "renamed_column": "Upstream renamed column rate to rate_value",
    "null_spike": "30 percent of recent ECB rates arrive as NULL",
    "missing_day": "One business day missing in the middle of the history",
    "scaled_values": "Latest 3 days of ECB rates silently scaled by 100",
    "rounding_drift": "Latest 20 days rounded to 2 decimals (small precision drift)",
}


def clone_to_sandbox(conn, tables: list[str]) -> None:
    for t in tables:
        conn.execute(sql.SQL("DROP TABLE IF EXISTS sandbox.{}").format(sql.Identifier(t)))
        conn.execute(sql.SQL("CREATE TABLE sandbox.{t} AS TABLE raw.{t}").format(t=sql.Identifier(t)))
    conn.execute("DELETE FROM dq.schema_snapshots WHERE schema_name='sandbox'")


def _latest_dates(conn, n: int):
    return [r["d"] for r in conn.execute(
        "SELECT DISTINCT rate_date AS d FROM sandbox.ecb_fx_rates ORDER BY 1 DESC LIMIT %s", (n,)).fetchall()]


def inject(conn, fault_type: str, trial_id: str) -> dict:
    if fault_type not in DESCRIPTIONS:
        raise ValueError(f"unknown fault {fault_type}")
    details: dict = {"description": DESCRIPTIONS[fault_type]}
    if fault_type == "late_fx":
        d = _latest_dates(conn, 3)
        conn.execute("DELETE FROM sandbox.ecb_fx_rates WHERE rate_date = ANY(%s)", (d,))
        details["removed_dates"] = [x.isoformat() for x in d]
    elif fault_type == "duplicated_batch":
        d = _latest_dates(conn, 1)[0]
        conn.execute("INSERT INTO sandbox.ecb_fx_rates SELECT * FROM sandbox.ecb_fx_rates WHERE rate_date=%s", (d,))
        details["duplicated_date"] = d.isoformat()
    elif fault_type == "renamed_column":
        conn.execute("ALTER TABLE sandbox.ecb_fx_rates RENAME COLUMN rate TO rate_value")
    elif fault_type == "null_spike":
        d = _latest_dates(conn, 10)[-1]
        cur = conn.execute("UPDATE sandbox.ecb_fx_rates SET rate=NULL WHERE rate_date >= %s AND hashtext(currency || rate_date::text) %% 10 < 3", (d,))
        details["rows_nulled"] = cur.rowcount
    elif fault_type == "missing_day":
        d = _latest_dates(conn, 25)[10]
        conn.execute("DELETE FROM sandbox.ecb_fx_rates WHERE rate_date=%s", (d,))
        details["removed_date"] = d.isoformat()
    elif fault_type == "scaled_values":
        d = _latest_dates(conn, 3)
        cur = conn.execute("UPDATE sandbox.ecb_fx_rates SET rate = rate * 100 WHERE rate_date = ANY(%s)", (d,))
        details["rows_scaled"] = cur.rowcount
    elif fault_type == "rounding_drift":
        d = _latest_dates(conn, 20)[-1]
        cur = conn.execute("UPDATE sandbox.ecb_fx_rates SET rate = round(rate, 2) WHERE rate_date >= %s", (d,))
        details["rows_rounded"] = cur.rowcount
    row = conn.execute(
        "INSERT INTO dq.fault_log (trial_id, fault_type, target, details) VALUES (%s,%s,%s,%s) RETURNING injected_at",
        (trial_id, fault_type, f"sandbox.{TARGET}", json.dumps(details))).fetchone()
    details["injected_at"] = row["injected_at"]
    return details
