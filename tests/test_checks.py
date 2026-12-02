import pytest

from datatrust.checks import REGISTRY
from datatrust.checks.common import Ctx
from datatrust.runner import load_contracts, run_checks

from .conftest import NOW, seed_fixture


@pytest.fixture()
def seeded(conn):
    seed_fixture(conn)
    return conn


def run(conn, table, check, schema="raw"):
    contract = load_contracts(conn)[table]
    return REGISTRY[check](Ctx(conn, contract, schema, NOW))


def test_clean_fixture_passes_every_check(seeded):
    res = run_checks(seeded, now=NOW, alert=False, manifest={})
    bad = seeded.execute("SELECT table_name, check_name, detail FROM dq.check_results WHERE NOT passed").fetchall()
    assert res["failed"] == 0, bad
    assert res["checks"] > 25


def test_freshness_ecb_late(seeded):
    seeded.execute("DELETE FROM raw.ecb_fx_rates WHERE rate_date >= '2026-11-27'")
    o = run(seeded, "ecb_fx_rates", "freshness")[0]
    assert not o.passed and o.observed == 3


def test_gaps_ignore_weekends_and_target_holidays(seeded):
    assert run(seeded, "ecb_fx_rates", "gaps")[0].passed
    seeded.execute("DELETE FROM raw.ecb_fx_rates WHERE rate_date = '2026-11-18'")
    o = run(seeded, "ecb_fx_rates", "gaps")[0]
    assert not o.passed and o.detail["missing"] == ["2026-11-18"]


def test_treasury_freshness_and_thanksgiving(seeded):
    assert run(seeded, "treasury_debt_to_penny", "freshness")[0].passed
    assert run(seeded, "treasury_debt_to_penny", "gaps")[0].passed
    seeded.execute("DELETE FROM raw.treasury_debt_to_penny WHERE record_date >= '2026-11-27'")
    assert not run(seeded, "treasury_debt_to_penny", "freshness")[0].passed


def test_volume_uniqueness_in_sandbox_copy(seeded):
    seeded.execute("CREATE TABLE sandbox.ecb_fx_rates AS TABLE raw.ecb_fx_rates")
    seeded.execute("INSERT INTO sandbox.ecb_fx_rates SELECT * FROM sandbox.ecb_fx_rates WHERE rate_date='2026-12-01'")
    assert not run(seeded, "ecb_fx_rates", "uniqueness", "sandbox")[0].passed
    assert not any(o.passed for o in run(seeded, "ecb_fx_rates", "volume", "sandbox") if o.detail.get("scope") == "latest_period")


def test_schema_drift_rename_and_snapshot(seeded):
    seeded.execute("CREATE TABLE sandbox.ecb_fx_rates AS TABLE raw.ecb_fx_rates")
    assert run(seeded, "ecb_fx_rates", "schema_drift", "sandbox")[0].passed       # first snapshot
    seeded.execute("ALTER TABLE sandbox.ecb_fx_rates RENAME COLUMN rate TO rate_value")
    o = run(seeded, "ecb_fx_rates", "schema_drift", "sandbox")[0]
    assert not o.passed and o.detail["missing_required"] == ["rate"] and o.detail["added"] == ["rate_value"]


def test_response_shape_drift(seeded):
    seeded.execute("INSERT INTO dq.response_shapes (source, endpoint, keys) VALUES ('ecb','u','[\"a\",\"b\"]')")
    seeded.execute("INSERT INTO dq.response_shapes (source, endpoint, keys) VALUES ('ecb','u','[\"a\",\"c\"]')")
    outs = run(seeded, "ecb_fx_rates", "schema_drift")
    shape = next(o for o in outs if o.check_name == "response_shape_drift")
    assert not shape.passed and shape.detail["changes"]["u"] == {"added": ["c"], "removed": ["b"]}


def test_null_spike(seeded):
    seeded.execute("UPDATE raw.ecb_fx_rates SET rate=NULL WHERE rate_date >= '2026-11-25' AND currency IN ('JPY','GBP','CHF','USD','SEK')")
    assert not run(seeded, "ecb_fx_rates", "null_rate")[0].passed


def test_drift_catches_scaling_but_not_rounding(seeded):
    seeded.execute("UPDATE raw.ecb_fx_rates SET rate = rate * 100 WHERE rate_date >= '2026-11-27'")
    o = run(seeded, "ecb_fx_rates", "drift")[0]
    assert not o.passed and o.observed >= 20


def test_revision_detects_restated_fact(seeded):
    assert run(seeded, "sec_company_facts", "revision")[0].passed
    seeded.execute("""INSERT INTO raw.sec_company_facts (cik, taxonomy, tag, unit, period_start, period_end, val, accn, filed)
                      SELECT cik, taxonomy, tag, unit, period_start, period_end, val * 1.1, 'restated-1', %s
                      FROM raw.sec_company_facts WHERE tag='Assets' LIMIT 1""", (NOW.date(),))
    o = run(seeded, "sec_company_facts", "revision")[0]
    assert not o.passed and o.observed == 1


def test_fx_crosscheck_flags_disagreement(seeded):
    assert run(seeded, "ecb_fx_rates", "fx_crosscheck")[0].passed
    seeded.execute("UPDATE raw.treasury_fx_rates SET exchange_rate = exchange_rate * 1.5 WHERE record_date='2026-09-30'")
    o = run(seeded, "ecb_fx_rates", "fx_crosscheck")[0]
    assert not o.passed and o.observed > 0.5


def test_sec_freshness_and_filing_cadence(seeded):
    assert run(seeded, "sec_filings", "freshness")[0].passed
    seeded.execute("UPDATE dq.ingestion_log SET finished_at = now() - interval '5 days'")
    assert not run(seeded, "sec_filings", "freshness")[0].passed
    seeded.execute("UPDATE raw.sec_filings SET filing_date = filing_date - 400 WHERE cik='0000001000'")
    o = run(seeded, "sec_filings", "filing_cadence")[0]
    assert not o.passed and o.detail["late"] == ["TST0"]


def test_treasury_amendment_detected_only_when_recent(seeded):
    assert run(seeded, "treasury_fx_rates", "revision")[0].passed
    seeded.execute("""INSERT INTO raw.treasury_fx_rates (record_date, country, currency, country_currency_desc, exchange_rate, effective_date)
                      SELECT record_date, country, currency, country_currency_desc, exchange_rate * 1.2, %s
                      FROM raw.treasury_fx_rates WHERE record_date='2026-09-30' LIMIT 1""", (NOW.date(),))
    assert not run(seeded, "treasury_fx_rates", "revision")[0].passed
    seeded.execute("UPDATE raw.treasury_fx_rates SET effective_date='2026-03-01' WHERE effective_date=%s", (NOW.date(),))
    assert run(seeded, "treasury_fx_rates", "revision")[0].passed       # old amendments (for example a backfill) do not alarm


def test_sec_collect_resumes_and_skips_done_companies(conn):
    from tests.test_collectors import FakeFetcher
    from datatrust.collectors import sec
    tick = {"0": {"cik_str": 1, "ticker": "AAA", "title": "A"}, "1": {"cik_str": 2, "ticker": "BBB", "title": "B"}}
    subs = {"filings": {"recent": {"accessionNumber": [], "filingDate": [], "reportDate": [], "form": [], "primaryDocument": []}}}
    f = FakeFetcher({"company_tickers": tick, "submissions": subs, "companyfacts": {"facts": {}}})
    assert sec.collect(conn, f, ["AAA", "BBB"])["companies"] == 2
    r = sec.collect(conn, f, ["AAA", "BBB"])
    assert r["companies"] == 0 and r["skipped"] == 2
