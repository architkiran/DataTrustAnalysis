"""Controlled fault test. Results are labeled controlled and reported separately from real-world results."""
from __future__ import annotations

import json
import pathlib
import statistics
import uuid
from datetime import datetime, timezone

from . import faults
from .db import connect
from .runner import load_contracts, run_checks

OUT = pathlib.Path(__file__).resolve().parent.parent / "results"


def failing(conn, run_id: str) -> set[tuple[str, str]]:
    rows = conn.execute("SELECT table_name, check_name FROM dq.check_results WHERE run_id=%s AND NOT passed", (run_id,)).fetchall()
    return {(r["table_name"], r["check_name"]) for r in rows}


def trial(conn, fault_type: str, tables: list[str], now=None) -> dict:
    """One injection trial: clean baseline run, inject, run again, score against fault_log ground truth."""
    tid = uuid.uuid4().hex[:10]
    conn.execute("DELETE FROM dq.incidents WHERE target_schema='sandbox'")
    faults.clone_to_sandbox(conn, tables)
    base = run_checks(conn, schema="sandbox", alert=False, now=now)
    base_fail = failing(conn, base["run_id"])
    details = faults.inject(conn, fault_type, tid)
    res = run_checks(conn, schema="sandbox", alert=False, now=now)
    new_fail = {f for f in failing(conn, res["run_id"]) - base_fail if f[0] == faults.TARGET}
    inc = conn.execute(
        "SELECT i.detected_at, i.id, i.severity, i.affected_assets, i.likely_cause FROM dq.incidents i "
        "WHERE i.target_schema='sandbox' AND i.root_cause_table=%s ORDER BY i.id DESC LIMIT 1", (faults.TARGET,)).fetchone()
    baseline_clean = not any(t == faults.TARGET for t, _ in base_fail)
    detected = baseline_clean and bool(new_fail) and inc is not None
    secs = (inc["detected_at"] - details["injected_at"]).total_seconds() if detected else None
    return {"trial_id": tid, "fault_type": fault_type, "detected": detected, "baseline_clean": baseline_clean, "detection_seconds": secs,
            "checks_fired": sorted(c for _, c in new_fail),
            "blast_radius_assets": [a["name"] for a in inc["affected_assets"]] if detected else [],
            "severity": inc["severity"] if detected else None, "baseline_failed": sorted(f"{t}.{c}" for t, c in base_fail)}


def run_benchmark(conn, trials: int = 3, clean_runs: int = 5, now=None) -> dict:
    contracts = load_contracts(conn)
    n = conn.execute("SELECT count(DISTINCT rate_date) AS n FROM raw.ecb_fx_rates").fetchone()["n"]
    if n < 30:
        raise SystemExit(f"Need at least 30 days of real ECB data in raw.ecb_fx_rates, found {n}. Let the collectors run first.")
    tables = list(contracts)
    results = [trial(conn, f, tables, now) for f in faults.DESCRIPTIONS for _ in range(trials)]
    clean = []
    for _ in range(clean_runs):
        faults.clone_to_sandbox(conn, tables)
        r = run_checks(conn, schema="sandbox", alert=False, now=now)
        clean.append(sorted(f"{t}.{c}" for t, c in failing(conn, r["run_id"])))
    per_fault = {}
    for f in faults.DESCRIPTIONS:
        rs = [r for r in results if r["fault_type"] == f and r["baseline_clean"]]
        secs = [r["detection_seconds"] for r in rs if r["detected"]]
        per_fault[f] = {"trials": len(rs), "excluded_dirty_baseline": sum(1 for r in results if r["fault_type"] == f and not r["baseline_clean"]),
                         "detected": sum(r["detected"] for r in rs),
                        "median_detection_seconds": round(statistics.median(secs), 3) if secs else None,
                        "checks_fired": sorted({c for r in rs for c in r["checks_fired"]})}
    out = {"label": "CONTROLLED TEST (injected faults on a sandbox copy of real data)",
           "generated_at": datetime.now(timezone.utc).isoformat(),
           "ecb_days_in_data": n, "trials_per_fault": trials, "per_fault": per_fault,
           "overall_detection_rate": round(sum(r["detected"] for r in results) / max(1, sum(r["baseline_clean"] for r in results)), 3),
           "trials_excluded_dirty_baseline": sum(1 for r in results if not r["baseline_clean"]),
           "clean_runs": len(clean), "clean_runs_with_any_failure": sum(1 for c in clean if c),
           "clean_run_failures": sorted({x for c in clean for x in c}),
           "note": "A trial is excluded when the clean copy already fails a check on the target table, so detection is only scored against a clean baseline. Detection time is in-process check latency after injection. In production, latency is bounded by the check interval (60 minutes).",
           "trials": results}
    OUT.mkdir(exist_ok=True)
    (OUT / "controlled_test.json").write_text(json.dumps(out, indent=2, default=str))
    lines = ["# Controlled fault test", "", out["label"], "",
             f"Generated {out['generated_at']} on {n} days of real ECB data, {trials} trials per fault.", "",
             "| Fault | Detected | Median detection (s) | Checks that fired |", "|---|---|---|---|"]
    for f, v in per_fault.items():
        lines.append(f"| {f} | {v['detected']}/{v['trials']} | {v['median_detection_seconds']} | {', '.join(v['checks_fired']) or 'none'} |")
    lines += ["", f"Overall detection rate: {out['overall_detection_rate']:.1%}.",
              f"Clean runs with any failure: {out['clean_runs_with_any_failure']}/{out['clean_runs']} "
              f"(failures seen: {', '.join(out['clean_run_failures']) or 'none'}).", "", out["note"]]
    (OUT / "controlled_test.md").write_text("\n".join(lines) + "\n")
    return out


if __name__ == "__main__":
    import sys
    with connect(autocommit=True) as c:
        r = run_benchmark(c, trials=int(sys.argv[1]) if len(sys.argv) > 1 else 3)
        print(json.dumps({k: v for k, v in r.items() if k != "trials"}, indent=2, default=str))
