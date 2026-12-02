"""Distribution drift, value revisions and cross-source reconciliation."""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import timedelta

from psycopg import sql

from .common import Ctx, Outcome

# Treasury "country" values mapped to ECB currency codes. Only currencies in both sources are compared.
COUNTRY_TO_ECB = {
    "Australia": "AUD", "Brazil": "BRL", "Bulgaria": "BGN", "Canada": "CAD", "China": "CNY",
    "Czech Republic": "CZK", "Denmark": "DKK", "Euro Zone": "EUR", "Hong Kong": "HKD", "Hungary": "HUF",
    "Iceland": "ISK", "India": "INR", "Indonesia": "IDR", "Israel": "ILS", "Japan": "JPY",
    "Korea": "KRW", "Malaysia": "MYR", "Mexico": "MXN", "New Zealand": "NZD", "Norway": "NOK",
    "Philippines": "PHP", "Poland": "PLN", "Romania": "RON", "Singapore": "SGD", "South Africa": "ZAR",
    "Sweden": "SEK", "Switzerland": "CHF", "Thailand": "THB", "Turkey": "TRY", "United Kingdom": "GBP",
}


def drift(c: Ctx, recent_n: int = 5, k: float = 8.0, min_pct: float = 0.05, max_dates: int = 400) -> list[Outcome]:
    """Flag abrupt relative jumps in the latest observations versus the robust history of daily changes."""
    col, tc, gc = c.contract["drift_column"], c.contract["time_column"], c.contract["group_column"]
    gsel = sql.SQL("{g}").format(g=c.col(gc)) if gc else sql.SQL("1")
    q = sql.SQL("""SELECT {g} AS grp, {t} AS d, {v}::float8 AS v FROM {tbl}
                   WHERE {v} IS NOT NULL AND {t} >= (SELECT max({t}) - %s FROM {tbl}) ORDER BY 1, 2""").format(
        g=gsel, t=c.col(tc), v=c.col(col), tbl=c.ident)
    series = defaultdict(list)
    for r in c.conn.execute(q, (max_dates,)).fetchall():
        series[r["grp"]].append((r["d"], r["v"]))
    flagged = []
    for grp, pts in series.items():
        rets = [(pts[i][0], pts[i][1] / pts[i - 1][1] - 1) for i in range(1, len(pts)) if pts[i - 1][1]]
        if len(rets) < recent_n + 10:
            continue
        base = [abs(r) for _, r in rets[:-recent_n]]
        med = statistics.median(base)
        mad = statistics.median([abs(x - med) for x in base]) or 1e-9
        limit = max(med + k * 1.4826 * mad, min_pct)
        for d, r in rets[-recent_n:]:
            if abs(r) > limit:
                flagged.append({"group": str(grp), "date": d.isoformat(), "change_pct": round(r * 100, 2),
                                "limit_pct": round(limit * 100, 2)})
                break
    return [c.out("drift", not flagged, len(flagged), f"no recent change beyond max({k} robust sigma, {min_pct:.0%})",
                  flagged=flagged[:10])]


def revision(c: Ctx, lookback_days: int = 14) -> list[Outcome]:
    since = (c.now - timedelta(days=lookback_days)).date()
    if c.table == "sec_company_facts":
        q = sql.SQL("""
            SELECT cik, tag, period_end, min(val) AS lo, max(val) AS hi, count(DISTINCT accn) AS filings
            FROM {t} GROUP BY cik, taxonomy, tag, unit, period_start, period_end
            HAVING count(DISTINCT val) > 1 AND max(filed) >= %s ORDER BY max(filed) DESC""").format(t=c.ident)
        what = "restated EDGAR facts (value changed in a later filing)"
    elif c.table == "treasury_fx_rates":
        q = sql.SQL("""
            SELECT country_currency_desc AS cik, record_date AS period_end, min(exchange_rate) AS lo,
                   max(exchange_rate) AS hi, count(*) AS filings
            FROM {t} GROUP BY country_currency_desc, record_date
            HAVING count(DISTINCT exchange_rate) > 1 AND max(loaded_at)::date >= %s""").format(t=c.ident)
        what = "amended Treasury exchange rates"
    else:
        raise ValueError(f"revision check not defined for {c.table}")
    rows = c.conn.execute(q, (since,)).fetchall()
    sample = [{k: (str(v) if v is not None else None) for k, v in r.items()} for r in rows[:5]]
    return [c.out("revision", not rows, len(rows), f"0 {what} in last {lookback_days}d", sample=sample)]


def fx_crosscheck(c: Ctx, tol: float = 0.05, max_bad_share: float = 0.2, min_compared: int = 5) -> list[Outcome]:
    """Compare Treasury quarter-end rates (foreign per USD) with the rate implied by ECB cross rates."""
    tbl = sql.SQL("{}.{}").format(sql.Identifier(c.schema), sql.Identifier("treasury_fx_rates"))
    ecb = c.ident
    row = c.conn.execute(sql.SQL("""
        SELECT max(record_date) AS d FROM {tfx}
        WHERE record_date <= (SELECT max(rate_date) FROM {e}) AND record_date >= (SELECT min(rate_date) FROM {e})""").format(
        tfx=tbl, e=ecb)).fetchone()
    if not row["d"]:
        return [c.out("fx_crosscheck", True, None, "overlap exists", skipped="no overlapping quarter-end date")]
    qd = row["d"]
    ecb_date = c.conn.execute(sql.SQL("SELECT max(rate_date) AS d FROM {e} WHERE rate_date <= %s").format(e=ecb), (qd,)).fetchone()["d"]
    rates = {r["currency"]: float(r["rate"]) for r in c.conn.execute(
        sql.SQL("SELECT currency, rate FROM {e} WHERE rate_date=%s AND rate IS NOT NULL").format(e=ecb), (ecb_date,)).fetchall()}
    rates["EUR"] = 1.0
    usd = rates.get("USD")
    if not usd:
        return [c.out("fx_crosscheck", False, None, "USD present in ECB set", reason="no USD rate on reference date")]
    t_rows = c.conn.execute(sql.SQL(
        "SELECT DISTINCT ON (country, currency) country, currency, exchange_rate FROM {t} WHERE record_date=%s AND exchange_rate IS NOT NULL "
        "ORDER BY country, currency, effective_date DESC").format(t=tbl), (qd,)).fetchall()
    compared, bad = 0, []
    for r in t_rows:
        code = COUNTRY_TO_ECB.get(r["country"])
        if not code or code not in rates or (r["country"] == "Euro Zone" and "Euro" not in (r["currency"] or "")):
            continue
        implied = rates[code] / usd
        diff = abs(float(r["exchange_rate"]) / implied - 1)
        compared += 1
        if diff > tol:
            bad.append({"country": r["country"], "treasury": float(r["exchange_rate"]), "implied_from_ecb": round(implied, 4),
                        "diff_pct": round(diff * 100, 2)})
    if compared < min_compared:
        return [c.out("fx_crosscheck", True, compared, f">= {min_compared} comparable currencies",
                      skipped="too few comparable currencies", quarter_end=qd.isoformat())]
    share = len(bad) / compared
    return [c.out("fx_crosscheck", share <= max_bad_share, round(share, 3), f"<= {max_bad_share:.0%} of currencies off by more than {tol:.0%}",
                  compared=compared, quarter_end=qd.isoformat(), ecb_date=ecb_date.isoformat(), offenders=bad[:10])]
