"""Group failed checks into incidents with a likely cause, owner and blast radius."""
from __future__ import annotations

import json

from . import lineage

SEVERITY = {"schema_drift": 3, "response_shape_drift": 3, "uniqueness": 3, "check_error": 3, "freshness": 2, "gaps": 2,
            "volume": 2, "null_rate": 2, "drift": 2, "fx_crosscheck": 2, "filing_cadence": 1, "revision": 1}
LABEL = {3: "high", 2: "medium", 1: "low"}


def _cause(conn, contract: dict, failed: list[dict]) -> str:
    src = contract["source"]
    if src:
        err = conn.execute(
            """SELECT error, http_status, started_at FROM dq.ingestion_log
               WHERE source=%s AND status='error' AND started_at > now() - interval '24 hours'
               ORDER BY started_at DESC LIMIT 1""", (src,)).fetchone()
        if err:
            return (f"Collector errors from source '{src}' in the last 24h (latest HTTP {err['http_status']}): "
                    f"{err['error']}. Likely outage, rate limit or blocked client.")
    parts = []
    for f in failed:
        d, n = f["detail"], f["check_name"]
        if n in ("schema_drift", "response_shape_drift"):
            parts.append("Structure changed: " + json.dumps({k: v for k, v in d.items() if v}, default=str)[:300])
        elif n == "freshness":
            parts.append(f"Data is late (latest {d.get('latest')}, expected {d.get('expected')}); check the collector and source status")
        elif n == "gaps":
            parts.append(f"Missing expected days: {d.get('missing')}")
        elif n == "uniqueness":
            parts.append("Duplicate keys, likely a re-delivered or double-loaded batch")
        elif n == "volume":
            parts.append(f"Row count off baseline (latest {d.get('latest_rows')} vs median {d.get('median_rows')})")
        elif n == "null_rate":
            parts.append(f"Null rate spike in column {d.get('column')} ({f['observed_value']})")
        elif n == "drift":
            parts.append("Abrupt value change, possible unit or scale error: " + json.dumps(d.get("flagged", [])[:2]))
        elif n == "fx_crosscheck":
            parts.append("ECB and Treasury rates disagree beyond tolerance")
        elif n == "revision":
            parts.append("Previously reported values were restated upstream (may be legitimate)")
        elif n == "filing_cadence":
            parts.append(f"Companies without a recent periodic filing: {d.get('late')}")
        else:
            parts.append(f"{n} failed: {d}")
    return "; ".join(parts)


def open_incidents(conn, failed_by_table: dict[str, list[dict]], contracts: dict[str, dict], schema: str,
                   manifest: dict | None, passed_tables: set[str]) -> tuple[list[dict], list[int]]:
    """Return (new incidents, ids auto-resolved). Open incidents with the same failing checks are updated, not duplicated."""
    created, resolved = [], []
    for table, failed in failed_by_table.items():
        contract = contracts[table]
        names = sorted({f["check_name"] for f in failed})
        sev = LABEL[max(SEVERITY.get(n, 2) for n in names)]
        existing = conn.execute(
            "SELECT id, failed_checks FROM dq.incidents WHERE root_cause_table=%s AND target_schema=%s AND status='open'",
            (table, schema)).fetchall()
        match = next((e for e in existing if sorted(x["check_name"] for x in e["failed_checks"]) == names), None)
        payload = [{"check_name": f["check_name"], "observed_value": f["observed_value"], "detail": f["detail"]} for f in failed]
        if match:
            conn.execute("UPDATE dq.incidents SET last_seen_at=now(), failed_checks=%s WHERE id=%s",
                         (json.dumps(payload, default=str), match["id"]))
            continue
        assets = lineage.downstream(manifest, table)
        row = conn.execute(
            """INSERT INTO dq.incidents (target_schema, root_cause_table, severity, title, likely_cause, owner,
                                         failed_checks, affected_assets)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (schema, table, sev, f"{schema}.{table}: {', '.join(names)} failed",
             _cause(conn, contract, failed) + ("" if manifest else " (lineage manifest not found, blast radius unavailable)"),
             contract["owner"], json.dumps(payload, default=str), json.dumps(assets))).fetchone()
        created.append(row)
    for table in passed_tables:
        for r in conn.execute(
                "UPDATE dq.incidents SET status='resolved', resolved_at=now() WHERE root_cause_table=%s AND target_schema=%s "
                "AND status='open' RETURNING id", (table, schema)).fetchall():
            resolved.append(r["id"])
    return created, resolved
