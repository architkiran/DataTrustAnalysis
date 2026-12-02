# Resume bullets (template)

Rule: every number comes from `python -m datatrust.stats` or `python -m datatrust.benchmark`. Do not publish a bullet with an unfilled bracket.

- Built a data quality and incident detection layer (dbt, PostgreSQL, Python) monitoring [N] live public financial feeds (SEC EDGAR, ECB, US Treasury); flagged [X] anomalies over [Y] weeks ([Z]% confirmed real after manual review).
- Detected [A] of [B] injected faults in a controlled test (median [T] seconds) with lineage-based blast radius naming the affected dbt models and dashboards in each incident.
- Shipped contracts, calendar-aware freshness checks and an hourly GitHub Actions pipeline with idempotent, rate-limited collectors; [P]% collection success across [N] sources.
