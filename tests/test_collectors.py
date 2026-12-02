import json

import pytest

from datatrust.collectors import ecb, sec, treasury
from datatrust.http import FetchError

# FIXTURE: structure follows the real ECB feed (verified Dec 2026), values are made up.
ECB_XML = """<?xml version="1.0" encoding="UTF-8"?>
<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
<gesmes:subject>Reference rates</gesmes:subject><gesmes:Sender><gesmes:name>European Central Bank</gesmes:name></gesmes:Sender>
<Cube><Cube time="2026-12-01"><Cube currency="USD" rate="1.0907"/><Cube currency="JPY" rate="174.37"/></Cube>
<Cube time="2026-11-30"><Cube currency="USD" rate="1.0900"/><Cube currency="JPY" rate="174.00"/></Cube></Cube></gesmes:Envelope>"""


class FakeResp:
    status_code = 200
    headers = {}

    def __init__(self, body, as_json=None):
        self.content = body if isinstance(body, bytes) else body.encode()
        self._json = as_json

    def json(self):
        return self._json


class FakeFetcher:
    """Returns canned responses by URL substring."""
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, params=None):
        self.calls.append((url, params))
        for key, val in self.routes.items():
            if key in url:
                if isinstance(val, Exception):
                    raise val
                from datatrust.http import FetchResult
                return FetchResult(FakeResp(json.dumps(val) if not isinstance(val, str) else val, val if not isinstance(val, str) else None), 12, 1)
        raise AssertionError(url)


def test_parse_ecb():
    rows, shape = ecb.parse_ecb_xml(ECB_XML)
    assert len(rows) == 4 and ("2026-12-01" == rows[0][0].isoformat()) and shape >= {"Cube", "time", "currency", "rate"}


def test_ecb_collect_idempotent_and_logged(conn):
    f = FakeFetcher({"eurofxref": ECB_XML})
    assert ecb.collect(conn, f, "daily") == {"rows": 4, "new": 4}
    assert ecb.collect(conn, f, "daily") == {"rows": 4, "new": 0}
    log = conn.execute("SELECT status, rows, rows_new FROM dq.ingestion_log ORDER BY id").fetchall()
    assert [(r["status"], r["rows"], r["rows_new"]) for r in log] == [("success", 4, 4), ("success", 4, 0)]
    assert conn.execute("SELECT count(*) AS n FROM dq.response_shapes").fetchone()["n"] == 2


def test_failed_pull_is_logged_and_raised(conn):
    f = FakeFetcher({"eurofxref": FetchError("HTTP 503", 503)})
    with pytest.raises(FetchError):
        ecb.collect(conn, f, "daily")
    r = conn.execute("SELECT status, http_status, error FROM dq.ingestion_log").fetchone()
    assert r["status"] == "error" and r["http_status"] == 503


def test_treasury_strings_and_nulls(conn):
    debt = {"data": [{"record_date": "2026-11-30", "debt_held_public_amt": "33083222601776.69", "intragov_hold_amt": "null",
                      "tot_pub_debt_out_amt": "40906043927527.08"}], "meta": {"total-pages": 1, "count": 1}}
    fx = {"data": [{"record_date": "2026-09-30", "country": "Canada", "currency": "Dollar", "country_currency_desc": "Canada-Dollar",
                    "exchange_rate": "1.39", "effective_date": "2026-09-30"}], "meta": {"total-pages": 1}}
    f = FakeFetcher({"debt_to_penny": debt, "rates_of_exchange": fx})
    assert treasury.collect_debt(conn, f)["new"] == 1
    assert treasury.collect_fx(conn, f)["new"] == 1
    assert treasury.collect_fx(conn, f)["new"] == 0
    r = conn.execute("SELECT intragov_hold_amt FROM raw.treasury_debt_to_penny").fetchone()
    assert r["intragov_hold_amt"] is None


def test_treasury_paginates(conn):
    page = {"data": [{"record_date": "2026-11-30", "tot_pub_debt_out_amt": "1"}], "meta": {"total-pages": 2}}
    f = FakeFetcher({"debt_to_penny": page})
    treasury._fetch_all(conn, f, treasury.DEBT_ENDPOINT, __import__("datetime").date(2026, 1, 1))
    assert [c[1]["page[number]"] for c in f.calls] == [1, 2]


def test_sec_parsers():
    subs = {"cik": "1", "filings": {"recent": {"accessionNumber": ["a1", "a2"], "filingDate": ["2026-01-02", "2026-02-02"],
            "reportDate": ["2025-12-31", ""], "form": ["10-K", "8-K"], "primaryDocument": ["x.htm", "y.htm"]}}}
    rows, shape = sec.parse_submissions(subs)
    assert len(rows) == 1 and rows[0][1] == "10-K" and "filings.recent.form" in shape
    facts = {"facts": {"us-gaap": {"Assets": {"units": {"USD": [{"end": "2025-12-31", "val": 5, "accn": "a1", "fy": 2025, "fp": "FY", "form": "10-K", "filed": "2026-01-02"}],
                                                        "EUR": [{"end": "2025-12-31", "val": 9, "accn": "a9"}]}},
                                 "OtherTag": {"units": {"USD": [{"end": "2025-12-31", "val": 1, "accn": "a1"}]}}}}}
    rows, _ = sec.parse_facts(facts)
    assert len(rows) == 1 and rows[0][3] == sec.SENTINEL_START


def test_sec_collect_company_idempotent(conn):
    subs = {"filings": {"recent": {"accessionNumber": ["a1"], "filingDate": ["2026-01-02"], "reportDate": ["2025-12-31"], "form": ["10-K"], "primaryDocument": ["x"]}}}
    facts = {"facts": {"us-gaap": {"Assets": {"units": {"USD": [{"end": "2025-12-31", "val": 5, "accn": "a1", "filed": "2026-01-02"}]}}}}}
    f = FakeFetcher({"submissions": subs, "companyfacts": facts})
    assert sec.collect_company(conn, f, "0000000001") == {"filings_new": 1, "facts_new": 1}
    assert sec.collect_company(conn, f, "0000000001") == {"filings_new": 0, "facts_new": 0}
