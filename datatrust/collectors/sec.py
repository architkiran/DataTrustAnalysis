"""SEC EDGAR: filing history (submissions) and XBRL company facts. Max 10 req/s, User-Agent required."""
from __future__ import annotations

import pathlib

import yaml

from ..bulk import bulk_insert
from .base import ingestion_run, record_shape, store_response

SOURCE = "sec"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
PERIODIC_FORMS = {"10-K", "10-Q", "10-K/A", "10-Q/A"}
FACT_TAGS = {
    "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
    "NetIncomeLoss", "OperatingIncomeLoss", "Assets", "Liabilities", "StockholdersEquity",
    "CashAndCashEquivalentsAtCarryingValue",
}
SENTINEL_START = "1900-01-01"


def load_universe(path: str | pathlib.Path = "config/companies.yml") -> list[str]:
    return list(yaml.safe_load(pathlib.Path(path).read_text())["tickers"])


def resolve_companies(conn, fetcher, tickers: list[str]) -> dict[str, str]:
    """Return {ticker: zero padded CIK} and upsert raw.sec_companies."""
    with ingestion_run(conn, SOURCE, TICKERS_URL) as run:
        res = fetcher.get(TICKERS_URL)
        run.http_status, run.latency_ms = res.response.status_code, res.latency_ms
        data = res.response.json()
        by_ticker = {v["ticker"].upper(): v for v in data.values()}
        run.rows = len(by_ticker)
    out = {}
    with conn.transaction():
        for t in tickers:
            v = by_ticker.get(t.upper())
            if not v:
                continue
            cik = str(v["cik_str"]).zfill(10)
            out[t] = cik
            conn.execute(
                "INSERT INTO raw.sec_companies (cik, ticker, name) VALUES (%s,%s,%s) ON CONFLICT (cik) DO NOTHING",
                (cik, t.upper(), v.get("title")))
    return out


def parse_submissions(body: dict):
    recent = body.get("filings", {}).get("recent", {})
    keys = ("accessionNumber", "filingDate", "reportDate", "form", "primaryDocument")
    cols = [recent.get(k, []) for k in keys]
    rows = []
    for acc, fdate, rdate, form, doc in zip(*cols):
        if form in PERIODIC_FORMS:
            rows.append((acc, form, fdate or None, rdate or None, doc))
    return rows, set(body.keys()) | {"filings.recent." + k for k in recent.keys()}


def parse_facts(body: dict):
    """Yield fact rows for the tracked tags in USD."""
    rows, shape = [], set(body.keys())  # shape is the stable top level only; taxonomies vary by company
    for taxonomy, tags in body.get("facts", {}).items():
        for tag, spec in tags.items():
            if taxonomy != "us-gaap" or tag not in FACT_TAGS:
                continue
            for unit, items in spec.get("units", {}).items():
                if unit != "USD":
                    continue
                for it in items:
                    rows.append((taxonomy, tag, unit, it.get("start") or SENTINEL_START, it["end"],
                                 it.get("val"), it["accn"], it.get("fy"), it.get("fp"), it.get("form"),
                                 it.get("filed")))
    return rows, shape


def collect_company(conn, fetcher, cik: str) -> dict:
    new_f = new_x = 0
    url = SUBMISSIONS_URL.format(cik=cik)
    with ingestion_run(conn, SOURCE, url) as run:
        res = fetcher.get(url)
        run.http_status, run.latency_ms = res.response.status_code, res.latency_ms
        body = res.response.json()
        rows, shape = parse_submissions(body)
        store_response(conn, SOURCE, "submissions", {"cik": cik}, 200, res.response.content, parsed=None)
        record_shape(conn, SOURCE, "submissions", shape)
        run.rows = len(rows)
        new_f = bulk_insert(conn, "raw.sec_filings",
                            ["cik", "accession_number", "form", "filing_date", "report_date", "primary_document"],
                            [(cik, acc, form, fdate, rdate, doc) for acc, form, fdate, rdate, doc in rows],
                            "cik, accession_number")
        run.rows_new = new_f
    url = FACTS_URL.format(cik=cik)
    with ingestion_run(conn, SOURCE, url) as run:
        res = fetcher.get(url)
        run.http_status, run.latency_ms = res.response.status_code, res.latency_ms
        body = res.response.json()
        rows, shape = parse_facts(body)
        store_response(conn, SOURCE, "companyfacts", {"cik": cik}, 200, res.response.content, parsed=None)
        record_shape(conn, SOURCE, "companyfacts", shape)
        run.rows = len(rows)
        new_x = bulk_insert(conn, "raw.sec_company_facts",
                            ["cik", "taxonomy", "tag", "unit", "period_start", "period_end", "val", "accn", "fy", "fp", "form", "filed"],
                            [(cik, *r) for r in rows], "cik, taxonomy, tag, unit, period_start, period_end, accn")
        run.rows_new = new_x
    return {"filings_new": new_f, "facts_new": new_x}


def collect(conn, fetcher, tickers: list[str], skip_recent_minutes: int = 1435) -> dict:
    """Collect every company, skipping those already pulled successfully within the window, so an
    interrupted run resumes where it stopped instead of being skipped or restarted."""
    ciks = resolve_companies(conn, fetcher, tickers)
    done = {r["endpoint"] for r in conn.execute(
        "SELECT DISTINCT endpoint FROM dq.ingestion_log WHERE source=%s AND status='success' "
        "AND started_at > now() - make_interval(mins => %s)", (SOURCE, skip_recent_minutes)).fetchall()}
    totals = {"companies": 0, "failed": 0, "skipped": 0, "filings_new": 0, "facts_new": 0}
    for t, cik in ciks.items():
        if SUBMISSIONS_URL.format(cik=cik) in done and FACTS_URL.format(cik=cik) in done:
            totals["skipped"] += 1
            continue
        try:
            r = collect_company(conn, fetcher, cik)
            totals["companies"] += 1
            totals["filings_new"] += r["filings_new"]
            totals["facts_new"] += r["facts_new"]
            print(f"sec {t}: {r}", flush=True)
        except Exception:  # noqa: BLE001  (already logged in dq.ingestion_log)
            totals["failed"] += 1
    return totals
