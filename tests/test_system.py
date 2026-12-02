"""Incident grouping, blast radius, fault injection scoring and the API, on synthetic fixture data."""
import json

import pytest
from fastapi.testclient import TestClient

from datatrust import benchmark, faults, lineage
from datatrust.runner import load_contracts, run_checks

from .conftest import NOW, seed_fixture

MANIFEST = {
    "sources": {"source.datatrust.raw.ecb_fx_rates": {"name": "ecb_fx_rates"}},
    "nodes": {"model.datatrust.fct_fx_daily": {"name": "fct_fx_daily"}, "test.datatrust.t1": {"name": "t1"}},
    "exposures": {"exposure.datatrust.fx_monitor": {"name": "fx_monitor", "label": "FX Monitor", "owner": {"name": "me"}}},
    "child_map": {"source.datatrust.raw.ecb_fx_rates": ["model.datatrust.fct_fx_daily", "test.datatrust.t1"],
                  "model.datatrust.fct_fx_daily": ["exposure.datatrust.fx_monitor"]},
}


@pytest.fixture()
def seeded(conn):
    seed_fixture(conn)
    return conn


def test_lineage_skips_tests_and_includes_exposures():
    out = lineage.downstream(MANIFEST, "ecb_fx_rates")
    assert [(a["name"], a["type"], a["depth"]) for a in out] == [("fct_fx_daily", "model", 1), ("fx_monitor", "exposure", 2)]
    assert lineage.downstream(MANIFEST, "missing") == [] and lineage.downstream(None, "x") == []


def test_incident_lifecycle_dedupe_and_resolve(seeded):
    seeded.execute("DELETE FROM raw.ecb_fx_rates WHERE rate_date >= '2026-11-27'")
    r1 = run_checks(seeded, now=NOW, alert=False, manifest=MANIFEST)
    assert len(r1["incidents_opened"]) == 1
    inc = r1["incidents_opened"][0]
    assert inc["root_cause_table"] == "ecb_fx_rates" and inc["owner"] == "data-platform:fx"
    assert [a["name"] for a in inc["affected_assets"]] == ["fct_fx_daily", "fx_monitor"]
    assert inc["confirmed_real"] is None and "late" in inc["likely_cause"].lower()
    r2 = run_checks(seeded, now=NOW, alert=False, manifest=MANIFEST)
    assert r2["incidents_opened"] == []                                   # deduped
    assert seeded.execute("SELECT count(*) AS n FROM dq.incidents WHERE status='open'").fetchone()["n"] == 1


def test_collector_outage_becomes_the_likely_cause(seeded):
    seeded.execute("DELETE FROM raw.treasury_debt_to_penny WHERE record_date >= '2026-11-25'")
    seeded.execute("INSERT INTO dq.ingestion_log (source, endpoint, started_at, status, http_status, error) VALUES ('treasury','u',now(),'error',503,'HTTP 503')")
    inc = run_checks(seeded, now=NOW, alert=False, manifest=MANIFEST)["incidents_opened"][0]
    assert "HTTP 503" in inc["likely_cause"]


def test_incident_auto_resolves_when_checks_pass(seeded):
    seeded.execute("CREATE TEMP TABLE keep AS SELECT * FROM raw.ecb_fx_rates WHERE rate_date >= '2026-11-27'")
    seeded.execute("DELETE FROM raw.ecb_fx_rates WHERE rate_date >= '2026-11-27'")
    run_checks(seeded, now=NOW, alert=False, manifest=MANIFEST)
    seeded.execute("INSERT INTO raw.ecb_fx_rates SELECT * FROM keep")
    r = run_checks(seeded, now=NOW, alert=False, manifest=MANIFEST)
    assert len(r["incidents_resolved"]) == 1


@pytest.mark.parametrize("fault,expected_check", [
    ("late_fx", "freshness"), ("duplicated_batch", "uniqueness"), ("renamed_column", "schema_drift"),
    ("null_spike", "null_rate"), ("missing_day", "gaps"), ("scaled_values", "drift")])
def test_each_injected_fault_is_detected_on_sandbox_only(seeded, fault, expected_check):
    before = seeded.execute("SELECT count(*) AS n FROM raw.ecb_fx_rates").fetchone()["n"]
    t = benchmark.trial(seeded, fault, list(load_contracts(seeded)), now=NOW)
    assert t["detected"] and expected_check in t["checks_fired"], t
    assert t["baseline_failed"] == []
    assert seeded.execute("SELECT count(*) AS n FROM raw.ecb_fx_rates").fetchone()["n"] == before   # raw untouched
    gt = seeded.execute("SELECT fault_type, target FROM dq.fault_log ORDER BY id DESC LIMIT 1").fetchone()
    assert gt["fault_type"] == fault and gt["target"].startswith("sandbox.")
    assert t["detection_seconds"] is not None and t["detection_seconds"] >= 0


def test_rounding_drift_is_scored_honestly(seeded):
    t = benchmark.trial(seeded, "rounding_drift", list(load_contracts(seeded)), now=NOW)
    assert t["baseline_failed"] == []           # whether or not it is caught, the clean baseline must be clean
    assert isinstance(t["detected"], bool)


def test_benchmark_requires_real_history(seeded):
    seeded.execute("DELETE FROM raw.ecb_fx_rates WHERE rate_date < '2026-11-20'")
    with pytest.raises(SystemExit):
        benchmark.run_benchmark(seeded, trials=1, now=NOW)


def test_api(conn, monkeypatch):
    from datetime import datetime, timezone
    seed_fixture(conn, now=datetime.now(timezone.utc))
    seeded = conn
    monkeypatch.setenv("DATABASE_URL", "postgresql://trust:dev@localhost:5432/datatrust_test")
    from api.main import app
    c = TestClient(app)
    assert c.get("/health").json() == {"ok": True}
    assert set(c.get("/faults/types").json()) == set(faults.DESCRIPTIONS)
    run_checks(seeded, alert=False, manifest=MANIFEST)
    assert c.get("/checks/latest").status_code == 200 and len(c.get("/checks/latest").json()) > 20
    assert c.get("/stats").json()["sources_monitored"] == 3
    r = c.post("/faults/inject", json={"fault_type": "renamed_column"})
    assert r.status_code == 200 and r.json()["result"]["detected"]
    assert c.post("/faults/inject", json={"fault_type": "nope"}).status_code == 422
    inc = c.get("/incidents?target=sandbox").json()
    assert inc and c.post(f"/incidents/{inc[0]['id']}/review", json={"confirmed_real": False}).json()["confirmed_real"] is False
    assert c.get("/incidents/9999").status_code == 404


def test_lineage_snapshot_roundtrip(conn, tmp_path):
    p = tmp_path / "manifest.json"
    p.write_text(json.dumps({**MANIFEST, "nodes": {"model.datatrust.fct_fx_daily": {"name": "fct_fx_daily", "raw_code": "select 1"}}}))
    assert lineage.store_manifest(conn, p)
    m = lineage.load_manifest(path=tmp_path / "missing.json", conn=conn)
    assert "raw_code" not in json.dumps(m)
    assert [a["name"] for a in lineage.downstream(m, "ecb_fx_rates")] == ["fct_fx_daily", "fx_monitor"]
    assert lineage.load_manifest(path=tmp_path / "missing.json") is None
