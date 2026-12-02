"""Human review of incidents, which is what makes the false-alarm rate a real measurement.
Usage:
  python -m datatrust.review list
  python -m datatrust.review mark 12 real      (or: false)
"""
import sys

from .db import connect


def main(argv: list[str]) -> None:
    with connect(autocommit=True) as c:
        if argv[:1] == ["list"]:
            for r in c.execute("SELECT id, detected_at, severity, status, confirmed_real, title FROM dq.incidents "
                               "WHERE target_schema='raw' ORDER BY id DESC LIMIT 50").fetchall():
                tag = {None: "unreviewed", True: "real", False: "false alarm"}[r["confirmed_real"]]
                print(f"{r['id']:>4} {r['detected_at']:%Y-%m-%d %H:%M} {r['severity']:<6} {r['status']:<8} {tag:<11} {r['title']}")
        elif len(argv) == 3 and argv[0] == "mark" and argv[2] in ("real", "false"):
            c.execute("UPDATE dq.incidents SET confirmed_real=%s WHERE id=%s", (argv[2] == "real", int(argv[1])))
            print("updated")
        else:
            print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
