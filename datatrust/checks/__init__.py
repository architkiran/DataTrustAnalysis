from .freshness import filing_cadence, freshness, gaps
from .statistical import drift, fx_crosscheck, revision
from .structure import null_rate, schema_drift, uniqueness, volume

REGISTRY = {
    "freshness": freshness,
    "gaps": gaps,
    "filing_cadence": filing_cadence,
    "volume": volume,
    "schema_drift": schema_drift,
    "null_rate": null_rate,
    "uniqueness": uniqueness,
    "drift": drift,
    "revision": revision,
    "fx_crosscheck": fx_crosscheck,
}
