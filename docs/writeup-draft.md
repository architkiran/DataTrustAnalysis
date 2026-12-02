# Write-up draft (fill the bracketed items from measured results only)

**Working title:** Your data is wrong. Who finds out first?

1. **Hook.** Most teams learn that data is wrong when a stakeholder spots a bad number in a dashboard. [Cite a survey figure on detection time here, after verifying the source.]
2. **What I built.** A data trust layer over three real public sources (SEC EDGAR, ECB, US Treasury): collectors, contracts, ten checks, incidents with likely cause, owner and blast radius from dbt lineage.
3. **Real-world observation.** [N] sources, [N] checks run over [N] weeks, [N] incidents flagged, [N] confirmed real, [N] false alarms ([X] percent). One natural example: [describe a real incident, for example an ECB holiday that did or did not raise a false alarm].
4. **Controlled test.** Seven injected faults on a sandbox copy of real data. Detected [N] of [N], median in-process detection [N] seconds, [N] of [N] clean runs flagged. Faults that were missed: [list them and why, for example rounding drift].
5. **Limits.** Injected faults are a controlled test, three public sources, demo scale, Postgres is not a warehouse-scale claim.
6. **Links.** Repo, live demo, 60 to 90 second recording.
