# Architecture

```mermaid
flowchart LR
  A[SEC EDGAR] --> C
  B[ECB FX] --> C
  T[US Treasury FiscalData] --> C
  C[Python collectors<br/>rate limited, retried, idempotent] --> R[(Postgres raw)]
  C --> L[dq.ingestion_log]
  R --> D[dbt staging and marts]
  D --> M[manifest.json lineage]
  K[dq.table_owners<br/>data contracts] --> X
  R --> X[Check runner<br/>hourly]
  X --> I[dq.incidents<br/>cause, owner, blast radius]
  M --> I
  I --> S[Slack alert]
  I --> P[FastAPI]
  P --> W[Next.js demo]
  F[Fault injector<br/>sandbox copy only] --> X
  F --> G[dq.fault_log ground truth]
```

## Schemas

| Schema | Purpose |
|---|---|
| `raw` | Untouched API data. Typed tables per source plus `api_responses` (payload kept when small, hash and size otherwise). |
| `staging`, `marts` | dbt models. Marts: `fct_fx_daily`, `fct_fx_crosscheck`, `fct_treasury_debt_daily`, `fct_company_financials_usd`, `dashboard_company_summary`. |
| `dq` | `ingestion_log`, `table_owners` (contracts), `check_results`, `incidents`, `fault_log`, `schema_snapshots`, `response_shapes`, `lineage_snapshots`. |
| `sandbox` | Throwaway copies of raw tables where faults are injected. Real tables are never modified by the injector. |

## Checks

| Check | What it catches | Calendar aware |
|---|---|---|
| freshness | Late data (ECB TARGET days, US business days, quarterly, SEC pull recency) | yes |
| gaps | Missing business days inside the last 60 days | yes |
| filing_cadence | Companies with no 10-K or 10-Q in 150 days | no |
| volume | Table total outside contract range, latest period far from median | no |
| schema_drift | Missing or retyped contract columns, column changes since last snapshot, API response key changes | no |
| null_rate | Null rate above 5 percent or 5 point spike versus baseline | no |
| uniqueness | Duplicate keys, double loaded batches | no |
| drift | Abrupt relative jumps versus robust history (median and MAD), catches silent scaling | no |
| revision | Restated EDGAR facts, amended Treasury rates | no |
| fx_crosscheck | Treasury quarter-end rates versus rates implied by ECB cross rates | no |

Incidents group failed checks per table, name the likely cause (collector errors from the ingestion log take priority), the owner from the contract, and the downstream dbt models and dashboard exposures from the lineage manifest. An open incident with the same failing checks is updated, not duplicated. It resolves automatically when all checks on the table pass again. A human then marks each incident real or false alarm (`python -m datatrust.review`), which is what makes the false-alarm rate a measurement.

## Design notes

- Raw tables are append only with natural primary keys, so reloads are idempotent.
- EDGAR restatements show up as the same period reported by a later accession with a different value, so facts are keyed by accession.
- The ECB freshness cutoff is 20:00 Berlin on TARGET days (rates publish around 16:00), which leaves slack for hourly polling.
- ECB rates are for information only and are not suitable for trading or as a benchmark. This project uses them for monitoring demonstrations only.
