"""Small FastAPI service behind the live demo."""
from __future__ import annotations

import threading
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from datatrust import benchmark, faults, lineage
from datatrust.db import connect
from datatrust.runner import load_contracts, run_checks
from datatrust.stats import real_world

app = FastAPI(title="Data Trust Layer API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
_inject_lock = threading.Lock()


def db():
    return connect(autocommit=True)


@app.get("/health")
def health():
    with db() as c:
        c.execute("SELECT 1")
    return {"ok": True}


@app.get("/stats")
def stats():
    with db() as c:
        return real_world(c)


@app.get("/incidents")
def incidents(target: str = "raw", status: str | None = None, limit: int = 50):
    q, params = "SELECT * FROM dq.incidents WHERE target_schema=%s", [target]
    if status:
        q += " AND status=%s"
        params.append(status)
    q += " ORDER BY detected_at DESC LIMIT %s"
    params.append(min(limit, 200))
    with db() as c:
        return c.execute(q, params).fetchall()


@app.get("/incidents/{incident_id}")
def incident(incident_id: int):
    with db() as c:
        row = c.execute("SELECT * FROM dq.incidents WHERE id=%s", (incident_id,)).fetchone()
    if not row:
        raise HTTPException(404, "incident not found")
    return row


class Review(BaseModel):
    confirmed_real: bool


@app.post("/incidents/{incident_id}/review")
def review(incident_id: int, body: Review):
    with db() as c:
        row = c.execute("UPDATE dq.incidents SET confirmed_real=%s WHERE id=%s RETURNING *", (body.confirmed_real, incident_id)).fetchone()
    if not row:
        raise HTTPException(404, "incident not found")
    return row


@app.get("/checks/latest")
def latest_checks(target: str = "raw"):
    with db() as c:
        run = c.execute("SELECT run_id FROM dq.check_results WHERE schema_name=%s ORDER BY run_at DESC LIMIT 1", (target,)).fetchone()
        if not run:
            return []
        return c.execute("SELECT check_name, table_name, observed_value, threshold, passed, detail, run_at "
                         "FROM dq.check_results WHERE run_id=%s ORDER BY passed, table_name, check_name", (run["run_id"],)).fetchall()


@app.get("/contracts")
def contracts():
    with db() as c:
        return list(load_contracts(c).values())


@app.get("/lineage/graph")
def lineage_graph():
    with db() as c:
        return lineage.graph(lineage.load_manifest(conn=c))


@app.get("/lineage/{table}")
def lineage_for(table: str):
    with db() as c:
        return lineage.downstream(lineage.load_manifest(conn=c), table)


@app.get("/ingestion")
def ingestion(limit: int = 50):
    with db() as c:
        return c.execute("SELECT * FROM dq.ingestion_log ORDER BY started_at DESC LIMIT %s", (min(limit, 200),)).fetchall()


@app.get("/faults/types")
def fault_types():
    return faults.DESCRIPTIONS


class Inject(BaseModel):
    fault_type: str


@app.post("/faults/inject")
def inject(body: Inject):
    """Inject a fault into a sandbox copy of the real data and run the checks. Never touches the raw schema."""
    if body.fault_type not in faults.DESCRIPTIONS:
        raise HTTPException(422, f"unknown fault_type, choose from {list(faults.DESCRIPTIONS)}")
    if not _inject_lock.acquire(blocking=False):
        raise HTTPException(429, "another injection is running, try again in a few seconds")
    try:
        with db() as c:
            days = c.execute("SELECT count(DISTINCT rate_date) AS n FROM raw.ecb_fx_rates").fetchone()["n"]
            if days < 30:
                raise HTTPException(409, f"need at least 30 days of ECB data before injecting faults, found {days}")
            r = benchmark.trial(c, body.fault_type, list(load_contracts(c)))
            inc = c.execute("SELECT * FROM dq.incidents WHERE target_schema='sandbox' ORDER BY id DESC LIMIT 1").fetchone()
        return {"label": "controlled test on a sandbox copy", "result": r, "incident": inc}
    finally:
        _inject_lock.release()
