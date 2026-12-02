"""Apply db/schema/*.sql in order. All statements are idempotent."""
import pathlib

from .db import connect

SCHEMA_DIR = pathlib.Path(__file__).resolve().parent.parent / "db" / "schema"


def migrate(url: str | None = None) -> list[str]:
    applied = []
    with connect(url) as conn:
        for f in sorted(SCHEMA_DIR.glob("*.sql")):
            conn.execute(f.read_text())
            applied.append(f.name)
        conn.commit()
        from .contracts import seed
        seed(conn)
        conn.commit()
        applied.append("contracts")
    return applied


if __name__ == "__main__":
    print("applied:", ", ".join(migrate()))
