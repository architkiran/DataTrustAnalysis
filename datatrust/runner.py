"""Run every enabled check for every contract, persist results, open incidents, send alerts."""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone

from . import lineage
from .alerts import send_alert
from .checks import REGISTRY
from .checks.common import Ctx, Outcome
from .incidents import open_incidents


def load_contracts(conn) -> dict[str, dict]:
    rows = conn.execute("SELECT * FROM dq.table_owners WHERE schema_name='raw' ORDER BY table_name").fetchall()
    return {r["table_name"]: r for r in rows}


def run_checks(conn, schema: str = "raw", now: datetime | None = None, alert: bool = True,
               manifest: dict | None = None, run_id: str | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    run_id = run_id or uuid.uuid4().hex[:12]
    manifest = manifest if manifest is not None else lineage.load_manifest(conn=conn)
    contracts = load_contracts(conn)
    t0 = time.monotonic()
    outcomes: list[Outcome] = []
    for table, contract in contracts.items():
        ctx = Ctx(conn, contract, schema, now)
        for name in contract["checks"]:
            try:
                outcomes.extend(REGISTRY[name](ctx))
            except Exception as e:  # noqa: BLE001  a check that cannot run is itself a failure
                outcomes.append(Outcome("check_error", table, False, None, "check executes",
                                        {"check": name, "error": f"{type(e).__name__}: {e}"[:300]}))
                if conn.info.transaction_status != 0:
                    conn.rollback()
    for o in outcomes:
        conn.execute(
            """INSERT INTO dq.check_results (run_id, check_name, schema_name, table_name, run_at, observed_value, threshold, passed, detail)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (run_id, o.check_name, schema, o.table_name, now, o.observed, o.threshold, o.passed, json.dumps(o.detail, default=str)))
    failed: dict[str, list[dict]] = {}
    for o in outcomes:
        if not o.passed:
            failed.setdefault(o.table_name, []).append(
                {"check_name": o.check_name, "observed_value": o.observed, "detail": o.detail})
    passed_tables = set(contracts) - set(failed)
    created, resolved = open_incidents(conn, failed, contracts, schema, manifest, passed_tables)
    if alert and schema == "raw":
        for inc in created:
            send_alert(inc)
    return {"run_id": run_id, "schema": schema, "checks": len(outcomes), "failed": sum(not o.passed for o in outcomes),
            "incidents_opened": created, "incidents_resolved": resolved, "seconds": round(time.monotonic() - t0, 3)}
