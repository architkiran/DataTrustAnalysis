"""ECB euro foreign exchange reference rates (information only, not for trading)."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date

from .base import ingestion_run, record_shape, store_response

SOURCE = "ecb"
URLS = {
    "daily": "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml",
    "hist90": "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml",
    "hist": "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.xml",
}


def parse_ecb_xml(text: str | bytes):
    """Return (rows, shape_keys). Rows are (rate_date, currency, rate)."""
    root = ET.fromstring(text)
    rows, shape = [], set()
    for node in root.iter():
        tag = node.tag.split("}")[-1]
        if tag != "Cube":
            continue
        shape.add("Cube")
        shape.update(node.attrib.keys())
    for day in root.iter():
        if day.tag.split("}")[-1] == "Cube" and "time" in day.attrib:
            d = date.fromisoformat(day.attrib["time"])
            for c in day:
                if "currency" in c.attrib:
                    rate = c.attrib.get("rate")
                    rows.append((d, c.attrib["currency"], None if rate in (None, "", "N/A") else rate))
    return rows, shape


def load_rates(conn, rows) -> int:
    inserted = 0
    with conn.transaction():
        for r in rows:
            cur = conn.execute(
                "INSERT INTO raw.ecb_fx_rates (rate_date, currency, rate) VALUES (%s,%s,%s) "
                "ON CONFLICT (rate_date, currency) DO NOTHING", r)
            inserted += cur.rowcount
    return inserted


def collect(conn, fetcher, which: str = "hist90") -> dict:
    url = URLS[which]
    with ingestion_run(conn, SOURCE, url) as run:
        res = fetcher.get(url)
        run.http_status, run.latency_ms = res.response.status_code, res.latency_ms
        rows, shape = parse_ecb_xml(res.response.content)
        store_response(conn, SOURCE, url, None, res.response.status_code, res.response.content,
                       parsed={"rows": len(rows)})
        record_shape(conn, SOURCE, url, shape)
        run.rows = len(rows)
        run.rows_new = load_rates(conn, rows)
        return {"rows": run.rows, "new": run.rows_new}
