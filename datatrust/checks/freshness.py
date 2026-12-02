"""Calendar-aware freshness, gap detection and filing cadence."""
from __future__ import annotations

from datetime import timedelta

from psycopg import sql

from .. import calendars as cal
from .common import Ctx, Outcome


def _max_date(c: Ctx):
    q = sql.SQL("SELECT max({t}) AS d FROM {tbl}").format(t=c.col(c.contract["time_column"]), tbl=c.ident)
    return c.conn.execute(q).fetchone()["d"]


def freshness(c: Ctx) -> list[Outcome]:
    st = c.contract["schedule_type"]
    lag_allowed = float(c.contract["max_lag_days"] or 0)
    if st == "sec_cadence":
        row = c.conn.execute(
            "SELECT max(finished_at) AS t FROM dq.ingestion_log WHERE source=%s AND status='success'",
            (c.contract["source"],)).fetchone()
        if not row["t"]:
            return [c.out("freshness", False, None, f"<= {lag_allowed * 24:.0f}h since last pull",
                          reason="no successful pull recorded")]
        hours = (c.now - row["t"]).total_seconds() / 3600
        return [c.out("freshness", hours <= lag_allowed * 24, round(hours, 2), f"<= {lag_allowed * 24:.0f}h since last successful pull",
                      last_success=row["t"].isoformat())]
    latest = _max_date(c)
    if latest is None:
        return [c.out("freshness", False, None, "table not empty", reason="table is empty")]
    if st == "ecb_target":
        expected = cal.last_expected_ecb_date(c.now)
        lag = cal.business_days_between(latest, expected, cal.is_target_day) if expected > latest else 0
        return [c.out("freshness", lag <= lag_allowed, lag, f"<= {lag_allowed:g} TARGET days behind",
                      latest=latest.isoformat(), expected=expected.isoformat())]
    if st == "us_business_day":
        expected = cal.last_expected_treasury_date(c.now)
        lag = cal.business_days_between(latest, expected, cal.is_us_business_day) if expected > latest else 0
        return [c.out("freshness", lag <= lag_allowed, lag, f"<= {lag_allowed:g} US business days behind",
                      latest=latest.isoformat(), expected=expected.isoformat())]
    if st == "quarterly":
        age = (c.now.date() - latest).days
        return [c.out("freshness", age <= lag_allowed, age, f"<= {lag_allowed:g} days old", latest=latest.isoformat())]
    raise ValueError(f"unknown schedule_type {st}")


def gaps(c: Ctx, window_days: int = 60) -> list[Outcome]:
    """Missing expected business days inside the window. Holidays and weekends are not gaps."""
    st = c.contract["schedule_type"]
    pred = cal.is_target_day if st == "ecb_target" else cal.is_us_business_day
    q = sql.SQL("SELECT DISTINCT {t} AS d FROM {tbl}").format(t=c.col(c.contract["time_column"]), tbl=c.ident)
    have = {r["d"] for r in c.conn.execute(q).fetchall()}
    if not have:
        return [c.out("gaps", False, None, "0 missing days", reason="table is empty")]
    end = max(have)
    start = max(min(have), end - timedelta(days=window_days))
    missing, d = [], start
    while d <= end:
        if pred(d) and d not in have:
            missing.append(d.isoformat())
        d += timedelta(days=1)
    return [c.out("gaps", not missing, len(missing), "0 missing business days", missing=missing[:20])]


def filing_cadence(c: Ctx, max_age_days: int = 150) -> list[Outcome]:
    """Companies whose latest 10-K or 10-Q is older than the expected quarterly cadence."""
    rows = c.conn.execute(
        sql.SQL("""SELECT co.ticker, max(f.filing_date) AS last_filed
                   FROM {co} co LEFT JOIN {f} f ON f.cik = co.cik GROUP BY co.ticker""").format(
            co=sql.SQL("{}.{}").format(sql.Identifier(c.schema), sql.Identifier("sec_companies")), f=c.ident)).fetchall()
    late = [r["ticker"] for r in rows if r["last_filed"] is None or (c.now.date() - r["last_filed"]).days > max_age_days]
    return [c.out("filing_cadence", not late, len(late), f"0 companies without a periodic filing in {max_age_days}d",
                  late=late[:20], companies=len(rows))]
