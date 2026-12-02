"""Test fixtures. All data generated here is SYNTHETIC and exists only to exercise the code.
It is never used for results, README numbers or the demo."""
import os
import random
from datetime import date, datetime, timedelta, timezone

import psycopg
import pytest
from psycopg.rows import dict_row

from datatrust import calendars as cal
from datatrust.migrate import migrate

TEST_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://trust:dev@localhost:5432/datatrust_test")
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
CCY = ["USD", "JPY", "CZK", "DKK", "GBP", "HUF", "PLN", "RON", "SEK", "CHF", "ISK", "NOK", "TRY", "AUD", "BRL", "CAD",
       "CNY", "HKD", "IDR", "ILS", "INR", "KRW", "MXN", "MYR", "NZD", "PHP", "SGD", "THB", "ZAR"]
BASE = {"USD": 1.09, "JPY": 174.0, "CZK": 24.3, "DKK": 7.46, "GBP": 0.85, "HUF": 390.0, "PLN": 4.3, "RON": 5.0, "SEK": 11.0,
        "CHF": 0.93, "ISK": 150.0, "NOK": 11.6, "TRY": 40.0, "AUD": 1.65, "BRL": 6.0, "CAD": 1.5, "CNY": 7.8, "HKD": 8.5,
        "IDR": 17000.0, "ILS": 4.0, "INR": 95.0, "KRW": 1500.0, "MXN": 20.0, "MYR": 4.8, "NZD": 1.8, "PHP": 62.0,
        "SGD": 1.45, "THB": 37.0, "ZAR": 20.0}


@pytest.fixture()
def conn():
    with psycopg.connect(TEST_URL, row_factory=dict_row, autocommit=True) as c:
        migrate(TEST_URL)
        for t in ["raw.api_responses", "raw.ecb_fx_rates", "raw.treasury_debt_to_penny", "raw.treasury_fx_rates",
                  "raw.sec_companies", "raw.sec_filings", "raw.sec_company_facts", "dq.ingestion_log", "dq.check_results",
                  "dq.incidents", "dq.fault_log", "dq.schema_snapshots", "dq.response_shapes"]:
            c.execute(f"TRUNCATE {t} RESTART IDENTITY")
        c.execute("DROP SCHEMA IF EXISTS sandbox CASCADE")
        c.execute("CREATE SCHEMA sandbox")
        yield c


def seed_fixture(c, now=NOW):
    rnd = random.Random(7)
    end = cal.last_expected_ecb_date(now)
    dates = cal.ecb_expected_dates(end - timedelta(days=90), end)
    level = dict(BASE)
    for d in dates:
        for k in CCY:
            level[k] *= 1 + rnd.gauss(0, 0.003)
            c.execute("INSERT INTO raw.ecb_fx_rates (rate_date, currency, rate) VALUES (%s,%s,%s)", (d, k, round(level[k], 4)))
    # treasury debt on US business days
    tend = cal.last_expected_treasury_date(now)
    d, debt = date(2026, 6, 1), 36.0e12
    while d <= tend:
        if cal.is_us_business_day(d):
            debt *= 1.0004
            c.execute("INSERT INTO raw.treasury_debt_to_penny (record_date, debt_held_public_amt, intragov_hold_amt, tot_pub_debt_out_amt) VALUES (%s,%s,%s,%s)",
                      (d, debt * 0.8, debt * 0.2, debt))
        d += timedelta(days=1)
    # treasury quarterly fx, consistent with ECB on the latest quarter end inside the ECB window
    from datatrust.checks.statistical import COUNTRY_TO_ECB
    ecb_codes = {v: k for k, v in COUNTRY_TO_ECB.items()}
    for qd in [date(2026, 3, 31), date(2026, 6, 30), date(2026, 9, 30)]:
        ed = max(x for x in dates if x <= qd) if qd >= dates[0] else None
        for code, country in ecb_codes.items():
            if code not in CCY and code != "EUR":
                continue
            if ed is None:
                rate = BASE.get(code, 1.0) / BASE["USD"]
            else:
                r = c.execute("SELECT rate FROM raw.ecb_fx_rates WHERE rate_date=%s AND currency=%s", (ed, code)).fetchone()
                u = c.execute("SELECT rate FROM raw.ecb_fx_rates WHERE rate_date=%s AND currency='USD'", (ed,)).fetchone()
                rate = (float(r["rate"]) if r else 1.0) / float(u["rate"])
            c.execute("INSERT INTO raw.treasury_fx_rates (record_date, country, currency, country_currency_desc, exchange_rate, effective_date) VALUES (%s,%s,%s,%s,%s,%s)",
                      (qd, country, code, f"{country}-{code}", round(rate, 3), qd))
    # sec: 10 companies, filings within cadence, facts
    for i in range(10):
        cik = str(1000 + i).zfill(10)
        c.execute("INSERT INTO raw.sec_companies (cik, ticker, name) VALUES (%s,%s,%s)", (cik, f"TST{i}", f"Test Co {i}"))
        for q in range(18):
            fd = now.date() - timedelta(days=30 + 91 * q)
            c.execute("INSERT INTO raw.sec_filings (cik, accession_number, form, filing_date, report_date, primary_document) VALUES (%s,%s,%s,%s,%s,%s)",
                      (cik, f"{cik}-{q}", "10-Q" if q % 4 else "10-K", fd, fd - timedelta(days=30), "d.htm"))
            for tag in ["Revenues", "NetIncomeLoss", "Assets", "Liabilities", "StockholdersEquity"]:
                for span in (91, 365):
                    start = fd - timedelta(days=30 + span) if tag in ("Revenues", "NetIncomeLoss") else date(1900, 1, 1)
                    try:
                        c.execute("INSERT INTO raw.sec_company_facts (cik, taxonomy, tag, unit, period_start, period_end, val, accn, fy, fp, form, filed) VALUES (%s,'us-gaap',%s,'USD',%s,%s,%s,%s,2025,'FY','10-K',%s)",
                                  (cik, tag, start, fd - timedelta(days=30), 1e9 + q, f"{cik}-{q}", fd))
                    except psycopg.errors.UniqueViolation:
                        pass
    c.execute("INSERT INTO dq.ingestion_log (source, endpoint, started_at, finished_at, status, http_status) VALUES ('sec','x',%s,%s,'success',200)",
              (now - timedelta(hours=2), now - timedelta(hours=2)))
