"""Seed dq.table_owners from config/contracts.yml."""
import json
import pathlib

import yaml

from .db import connect

PATH = pathlib.Path(__file__).resolve().parent.parent / "config" / "contracts.yml"


def seed(conn, path: pathlib.Path = PATH) -> int:
    tables = yaml.safe_load(path.read_text())["tables"]
    for t in tables:
        conn.execute(
            """INSERT INTO dq.table_owners
               (schema_name, table_name, owner, source, schedule_type, max_lag_days, time_column, group_column,
                min_rows, max_rows, required_columns, key_columns, null_columns, drift_column, checks)
               VALUES ('raw',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (schema_name, table_name) DO UPDATE SET
                 owner=EXCLUDED.owner, source=EXCLUDED.source, schedule_type=EXCLUDED.schedule_type,
                 max_lag_days=EXCLUDED.max_lag_days, time_column=EXCLUDED.time_column,
                 group_column=EXCLUDED.group_column, min_rows=EXCLUDED.min_rows, max_rows=EXCLUDED.max_rows,
                 required_columns=EXCLUDED.required_columns, key_columns=EXCLUDED.key_columns,
                 null_columns=EXCLUDED.null_columns, drift_column=EXCLUDED.drift_column, checks=EXCLUDED.checks""",
            (t["table_name"], t["owner"], t.get("source"), t["schedule_type"], t.get("max_lag_days"),
             t.get("time_column"), t.get("group_column"), t.get("min_rows"), t.get("max_rows"),
             json.dumps(t["required_columns"]), json.dumps(t["key_columns"]),
             json.dumps(t.get("null_columns", [])), t.get("drift_column"), json.dumps(t["checks"])))
    return len(tables)


if __name__ == "__main__":
    with connect(autocommit=True) as c:
        print("contracts seeded:", seed(c))
