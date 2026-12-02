# Data Trust Layer

> I built the layer that tells a team their data is wrong before the business does.

A data quality and incident detection system over real public financial data: SEC EDGAR filings and XBRL facts, ECB euro FX reference rates and US Treasury FiscalData. Collectors run on a schedule, data contracts are enforced by ten automated checks, and when something breaks an incident names the likely cause, the table owner and the downstream assets that are now unreliable (blast radius, from dbt lineage).

Teams usually find out data is wrong when a stakeholder spots a bad number in a dashboard. This makes the platform find it first.

## Architecture

```mermaid
flowchart LR
  A[SEC EDGAR / ECB / US Treasury] --> C[Python collectors<br/>rate limited, retried, idempotent]
  C --> R[(Postgres raw)]
  R --> D[dbt staging and marts]
  D --> M[dbt lineage manifest]
  K[Data contracts] --> X[Check runner]
  R --> X
  X --> I[Incidents: cause, owner, blast radius]
  M --> I
  I --> S[Slack alerts]
  I --> P[FastAPI] --> W[Next.js demo]
  F[Fault injector, sandbox copy only] --> X
```

More detail: [docs/architecture.md](docs/architecture.md).

## Run it

```bash
cp .env.example .env     # set SEC_USER_AGENT to "ProjectName you@domain.com"
docker compose up --build
```

This starts Postgres, the collector and scheduler (hourly checks, dbt refresh) and the API on http://localhost:8000. The demo UI lives in `web/` (`npm install && npm run dev`, set `NEXT_PUBLIC_API_URL`).

Tests (need a local Postgres):

```bash
export TEST_DATABASE_URL=postgresql://trust:dev@localhost:5432/datatrust_test
pytest -q
```

Going live with unattended collection on GitHub Actions and a hosted Postgres: [docs/RUNBOOK.md](docs/RUNBOOK.md).

## What is in the box

| Piece | Where |
|---|---|
| Collectors (SEC, ECB, Treasury) with rate limiting, retries, backoff, idempotent loads, per-pull logging | `datatrust/collectors`, `datatrust/http.py` |
| Contracts (owner, schedule, expected rows, required columns) | `config/contracts.yml` seeded into `dq.table_owners` |
| Ten checks, calendar aware (TARGET days, US business days) | `datatrust/checks` |
| Incident grouping, likely cause, alerts | `datatrust/incidents.py`, `datatrust/alerts.py` |
| dbt staging and marts, tests, exposures for downstream dashboards | `dbt/` |
| Blast radius from the dbt manifest | `datatrust/lineage.py` |
| Controlled fault injector (sandbox only) and benchmark | `datatrust/faults.py`, `datatrust/benchmark.py` |
| FastAPI and Next.js demo | `api/`, `web/` |

An example incident (from synthetic test fixtures, only to show the format): [docs/example_incident.json](docs/example_incident.json).

## Results

Two separate result sets. Nothing below is filled in until the system has measured it.

**Real-world observation** (live ingestion, `python -m datatrust.stats`)

| Metric | Value |
|---|---|
| Sources monitored | pending live run |
| Checks run | pending live run |
| Incidents flagged / confirmed real / false alarm rate | pending live run |
| Collection success per source | pending live run |

**Controlled test** (injected faults on a sandbox copy of real data, `python -m datatrust.benchmark`)

| Metric | Value |
|---|---|
| Faults detected | pending live run |
| Median detection time | pending live run |
| False positives over clean runs | pending live run |

## Status and limits

- The code is covered by an automated test suite that runs against a real Postgres using synthetic fixtures (the fixtures are never used for results or the demo).
- The live API integrations follow the documented formats of each source, but the first scheduled run against the real services is what confirms them end to end. Collector failures are logged in `dq.ingestion_log` and surface as incidents.
- Injected faults are a controlled test and are reported separately from real-world results. The rounding drift fault is deliberately subtle and may be missed.
- Small number of sources, public data, demo scale. Postgres is not a warehouse-scale claim.
- ECB reference rates are for information only and not for trading.

## Data sources

[SEC EDGAR APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) (no key, max 10 requests per second, declared User-Agent required), [ECB euro reference rates](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html) (about 16:00 CET on TARGET days), [US Treasury FiscalData](https://fiscaldata.treasury.gov/api-documentation/) (no key).
