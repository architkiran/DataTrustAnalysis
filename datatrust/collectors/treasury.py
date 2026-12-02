"""US Treasury FiscalData: Debt to the Penny (daily) and Treasury reporting rates of exchange (quarterly)."""
from __future__ import annotations

from datetime import date, timedelta

from .base import clean, ingestion_run, record_shape, store_response

SOURCE = "treasury"
BASE = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service"
DEBT_ENDPOINT = f"{BASE}/v2/accounting/od/debt_to_penny"
FX_ENDPOINT = f"{BASE}/v1/accounting/od/rates_of_exchange"
PAGE_SIZE = 10000


def _fetch_all(conn, fetcher, endpoint: str, since: date):
    page, out, shape = 1, [], set()
    while True:
        params = {"filter": f"record_date:gte:{since.isoformat()}", "sort": "record_date",
                  "page[size]": PAGE_SIZE, "page[number]": page}
        with ingestion_run(conn, SOURCE, endpoint) as run:
            res = fetcher.get(endpoint, params=params)
            run.http_status, run.latency_ms = res.response.status_code, res.latency_ms
            body = res.response.json()
            data = body.get("data", [])
            run.rows = len(data)
            store_response(conn, SOURCE, endpoint, params, res.response.status_code, res.response.content,
                           parsed=None if len(data) > 200 else body)
        if data:
            shape.update(data[0].keys())
        shape.update("meta." + k for k in body.get("meta", {}).keys())
        out.extend(data)
        total_pages = int(body.get("meta", {}).get("total-pages", 1) or 1)
        if page >= total_pages:
            break
        page += 1
    record_shape(conn, SOURCE, endpoint, shape)
    return out


def _since(conn, table: str, default: date, overlap_days: int) -> date:
    row = conn.execute(f"SELECT max(record_date) AS d FROM raw.{table}").fetchone()
    return (row["d"] - timedelta(days=overlap_days)) if row and row["d"] else default


def load_debt(conn, data) -> int:
    inserted = 0
    with conn.transaction():
        for r in data:
            cur = conn.execute(
                """INSERT INTO raw.treasury_debt_to_penny
                   (record_date, debt_held_public_amt, intragov_hold_amt, tot_pub_debt_out_amt)
                   VALUES (%s,%s,%s,%s) ON CONFLICT (record_date) DO NOTHING""",
                (r["record_date"], clean(r.get("debt_held_public_amt")), clean(r.get("intragov_hold_amt")),
                 clean(r.get("tot_pub_debt_out_amt"))))
            inserted += cur.rowcount
    return inserted


def load_fx(conn, data) -> int:
    inserted = 0
    with conn.transaction():
        for r in data:
            cur = conn.execute(
                """INSERT INTO raw.treasury_fx_rates
                   (record_date, country, currency, country_currency_desc, exchange_rate, effective_date)
                   VALUES (%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (record_date, country_currency_desc, effective_date) DO NOTHING""",
                (r["record_date"], clean(r.get("country")), clean(r.get("currency")),
                 r["country_currency_desc"], clean(r.get("exchange_rate")),
                 r.get("effective_date") or r["record_date"]))
            inserted += cur.rowcount
    return inserted


def collect_debt(conn, fetcher, backfill_from: date = date(2023, 1, 1)) -> dict:
    data = _fetch_all(conn, fetcher, DEBT_ENDPOINT, _since(conn, "treasury_debt_to_penny", backfill_from, 7))
    return {"rows": len(data), "new": load_debt(conn, data)}


def collect_fx(conn, fetcher, backfill_from: date = date(2020, 1, 1)) -> dict:
    data = _fetch_all(conn, fetcher, FX_ENDPOINT, _since(conn, "treasury_fx_rates", backfill_from, 100))
    return {"rows": len(data), "new": load_fx(conn, data)}
