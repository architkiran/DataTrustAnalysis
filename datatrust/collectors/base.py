"""Shared collector plumbing: ingestion logging, raw response storage, shape capture."""
from __future__ import annotations

import hashlib
import json
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from ..http import FetchError

PAYLOAD_CAP_BYTES = 256 * 1024  # larger bodies are stored as hash and size only


class Run:
    def __init__(self):
        self.http_status = None
        self.rows = None
        self.rows_new = None
        self.latency_ms = None


@contextmanager
def ingestion_run(conn, source: str, endpoint: str):
    """Log one pull to dq.ingestion_log whether it succeeds or fails. Errors are re-raised."""
    run = Run()
    started = datetime.now(timezone.utc)
    t0 = time.monotonic()
    err = None
    try:
        yield run
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
        if isinstance(e, FetchError):
            run.http_status = e.http_status
        raise
    finally:
        latency = run.latency_ms if run.latency_ms is not None else int((time.monotonic() - t0) * 1000)
        conn.execute(
            """INSERT INTO dq.ingestion_log
               (source, endpoint, started_at, finished_at, status, http_status, rows, rows_new, latency_ms, error)
               VALUES (%s,%s,%s,now(),%s,%s,%s,%s,%s,%s)""",
            (source, endpoint, started, "error" if err else "success", run.http_status,
             run.rows, run.rows_new, latency, err),
        )


def store_response(conn, source: str, endpoint: str, params, status: int, body: bytes, parsed=None) -> None:
    payload = None
    if parsed is not None and len(body) <= PAYLOAD_CAP_BYTES:
        payload = json.dumps(parsed)
    conn.execute(
        """INSERT INTO raw.api_responses (source, endpoint, params, http_status, body_sha256, body_bytes, payload)
           VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (source, endpoint, json.dumps(params) if params else None, status,
         hashlib.sha256(body).hexdigest(), len(body), payload),
    )


def record_shape(conn, source: str, endpoint: str, keys) -> None:
    conn.execute("INSERT INTO dq.response_shapes (source, endpoint, keys) VALUES (%s,%s,%s)",
                 (source, endpoint, json.dumps(sorted(keys))))


def clean(v):
    """Treasury returns every value as a string and uses 'null' for missing."""
    if v is None:
        return None
    v = str(v).strip()
    return None if v in ("", "null", "None") else v
