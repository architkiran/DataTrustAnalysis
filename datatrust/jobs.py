"""Jobs, run once or on a schedule."""
from __future__ import annotations

import pathlib
import subprocess
import sys
import time
from datetime import datetime, timezone

from . import config
from .collectors import ecb, sec, treasury
from .db import connect
from .http import Fetcher
from .migrate import migrate
from .runner import run_checks

ROOT = pathlib.Path(__file__).resolve().parent.parent


def job_ecb(conn):
    return ecb.collect(conn, Fetcher(max_rps=1), "hist90")


def job_ecb_backfill(conn):
    return ecb.collect(conn, Fetcher(max_rps=1), "hist")


def job_treasury_debt(conn):
    return treasury.collect_debt(conn, Fetcher(max_rps=2))


def job_treasury_fx(conn):
    return treasury.collect_fx(conn, Fetcher(max_rps=2))


def job_sec(conn):
    f = Fetcher(headers={"User-Agent": config.sec_user_agent(), "Accept-Encoding": "gzip, deflate"},
                max_rps=config.sec_max_rps())
    return sec.collect(conn, f, sec.load_universe(ROOT / "config" / "companies.yml"))


def _dbt_env() -> dict:
    """dbt reads POSTGRES_* variables; derive them from DATABASE_URL when that is what is configured."""
    import os
    from urllib.parse import urlparse
    env = dict(os.environ)
    url = os.environ.get("DATABASE_URL")
    if url:
        u = urlparse(url)
        env.update(POSTGRES_HOST=u.hostname or "localhost", POSTGRES_PORT=str(u.port or 5432), POSTGRES_USER=u.username or "",
                   POSTGRES_PASSWORD=u.password or "", POSTGRES_DB=(u.path or "/").lstrip("/"))
        if "sslmode=require" in (u.query or ""):
            env["POSTGRES_SSLMODE"] = "require"
    return env


def job_dbt_parse(conn):
    """Cheap, needs no data: refreshes the manifest and stores a slim copy in the database."""
    cmd = ["dbt", "parse", "--project-dir", str(ROOT / "dbt"), "--profiles-dir", str(ROOT / "dbt")]
    r = subprocess.run(cmd, capture_output=True, text=True, env=_dbt_env())
    from . import lineage
    return {"returncode": r.returncode, "stored": r.returncode == 0 and lineage.store_manifest(conn, ROOT / "dbt" / "target" / "manifest.json")}


def job_dbt(conn):
    cmd = ["dbt", "build", "--project-dir", str(ROOT / "dbt"), "--profiles-dir", str(ROOT / "dbt")]
    r = subprocess.run(cmd, capture_output=True, text=True, env=_dbt_env())
    from . import lineage
    stored = r.returncode == 0 and lineage.store_manifest(conn, ROOT / "dbt" / "target" / "manifest.json")
    return {"returncode": r.returncode, "manifest_stored": stored, "tail": r.stdout[-300:]}


def job_checks(conn):
    s = run_checks(conn)
    s["incidents_opened"] = len(s["incidents_opened"])
    s["incidents_resolved"] = len(s["incidents_resolved"])
    return s


JOBS = {"ecb": job_ecb, "ecb_backfill": job_ecb_backfill, "treasury_debt": job_treasury_debt,
        "treasury_fx": job_treasury_fx, "sec": job_sec, "dbt": job_dbt, "checks": job_checks}
COLLECT_ORDER = ["ecb", "treasury_debt", "treasury_fx", "sec"]
# minutes between runs when scheduled; collectors are idempotent so polling is safe.
INTERVALS = {"ecb": 60, "treasury_debt": 360, "treasury_fx": 1440, "sec": 1440, "dbt": 360, "checks": 60}


def run_job(name: str) -> dict:
    with connect(autocommit=True) as conn:
        return JOBS[name](conn)


def run_all() -> dict:
    migrate()
    out = {}
    for name in COLLECT_ORDER + ["dbt", "checks"]:
        try:
            out[name] = run_job(name)
        except Exception as e:  # noqa: BLE001  one failing source must not stop the others
            out[name] = {"error": f"{type(e).__name__}: {e}"}
    return out


# (source, endpoint LIKE pattern, minimum minutes between successful pulls) used by run_due
DUE = {"ecb": ("ecb", "%", 55), "treasury_debt": ("treasury", "%debt_to_penny", 355),
       "treasury_fx": ("treasury", "%rates_of_exchange", 1435), "sec": ("sec", "%submissions%", 1435)}


def run_due() -> dict:
    """Run only the jobs whose last successful pull is older than their interval. Used by the hourly GitHub Action."""
    migrate()
    out = {}
    with connect(autocommit=True) as conn:
        for name, (source, pattern, minutes) in DUE.items():
            row = conn.execute(
                "SELECT max(started_at) > now() - make_interval(mins => %s) AS fresh FROM dq.ingestion_log "
                "WHERE source=%s AND endpoint LIKE %s AND status='success'", (minutes, source, pattern)).fetchone()
            if name == "sec":  # complete only when every company in the universe was pulled recently
                done = conn.execute(
                    "SELECT count(DISTINCT endpoint) AS n FROM dq.ingestion_log WHERE source='sec' AND status='success' "
                    "AND endpoint LIKE '%%companyfacts%%' AND started_at > now() - make_interval(mins => %s)", (minutes,)).fetchone()["n"]
                row = {"fresh": done >= len(sec.load_universe(ROOT / "config" / "companies.yml"))}
            if row["fresh"]:
                out[name] = "skipped (recent)"
                print(name, out[name], flush=True)
                continue
            try:
                out[name] = JOBS[name](conn)
            except Exception as e:  # noqa: BLE001
                out[name] = {"error": f"{type(e).__name__}: {e}"}
            print(name, out[name], flush=True)
        out["dbt"] = job_dbt(conn) if datetime.now(timezone.utc).hour % 6 == 0 else job_dbt_parse(conn)
        out["checks"] = job_checks(conn)
    return out


def scheduler_loop() -> None:
    migrate()
    next_run = {n: 0.0 for n in INTERVALS}
    print("scheduler started", datetime.now(timezone.utc).isoformat(), flush=True)
    while True:
        now = time.monotonic()
        for name, every in INTERVALS.items():
            if now >= next_run[name]:
                try:
                    print(name, run_job(name), flush=True)
                except Exception as e:  # noqa: BLE001
                    print(name, "failed:", type(e).__name__, e, flush=True)
                next_run[name] = time.monotonic() + every * 60
        time.sleep(30)


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else "all"
    if arg == "scheduler":
        scheduler_loop()
    elif arg == "due":
        print(run_due())
    elif arg == "all":
        print(run_all())
    else:
        migrate()
        print(run_job(arg))
