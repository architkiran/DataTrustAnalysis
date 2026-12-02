"""Real-world observation metrics, computed only from what the system recorded."""
from __future__ import annotations

from .db import connect


def real_world(conn) -> dict:
    one = lambda q: conn.execute(q).fetchone()
    inc = one("""SELECT count(*) AS flagged,
                        count(*) FILTER (WHERE confirmed_real IS TRUE) AS confirmed_real,
                        count(*) FILTER (WHERE confirmed_real IS FALSE) AS false_alarms,
                        count(*) FILTER (WHERE confirmed_real IS NULL) AS unreviewed
                 FROM dq.incidents WHERE target_schema='raw'""")
    reviewed = inc["confirmed_real"] + inc["false_alarms"]
    per_source = conn.execute("""SELECT source, count(*) AS pulls, count(*) FILTER (WHERE status='success') AS ok,
                                        min(started_at) AS first_pull, max(started_at) AS last_pull
                                 FROM dq.ingestion_log GROUP BY source ORDER BY source""").fetchall()
    return {
        "sources_monitored": one("SELECT count(DISTINCT source) AS n FROM dq.table_owners WHERE source IS NOT NULL")["n"],
        "tables_monitored": one("SELECT count(*) AS n FROM dq.table_owners")["n"],
        "checks_run": one("SELECT count(*) AS n FROM dq.check_results WHERE schema_name='raw'")["n"],
        "check_failures": one("SELECT count(*) AS n FROM dq.check_results WHERE schema_name='raw' AND NOT passed")["n"],
        "incidents_flagged": inc["flagged"], "incidents_confirmed_real": inc["confirmed_real"],
        "incidents_false_alarm": inc["false_alarms"], "incidents_unreviewed": inc["unreviewed"],
        "false_alarm_rate": round(inc["false_alarms"] / reviewed, 3) if reviewed else None,
        "collection": [{"source": r["source"], "pulls": r["pulls"], "success_rate": round(r["ok"] / r["pulls"], 4),
                        "first_pull": r["first_pull"], "last_pull": r["last_pull"]} for r in per_source],
    }


if __name__ == "__main__":
    import json
    with connect(autocommit=True) as c:
        print(json.dumps(real_world(c), indent=2, default=str))
