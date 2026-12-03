#!/usr/bin/env python3
"""Content-equality check: SQLite source vs PostgreSQL target, all tables.

Compares every row (sorted, as text, with float normalisation) between a
SQLite file (opened read-only) and a PostgreSQL database. Run after
pg_migrate.py, before switching the apps over.

Usage (on Contabo):
    python3 pg_verify_migration.py --sqlite /path/to/snapshot.db --pg-dbname enterprise_one

Prints per-table content PASS/FAIL and exits 0 only when every table
matches. The password comes from the server-side credentials file only
(see db.py) and is never printed.
"""
import argparse
import os
import sqlite3
import sys

import psycopg2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db import _read_pg_creds  # noqa: E402


def qident(name):
    return '"' + name.replace('"', '""') + '"'


def norm(rows):
    """Canonical form: float-looking values normalised ('3.0' == '3')."""
    out = []
    for r in rows:
        nr = []
        for v in r:
            try:
                f = float(v)
                if v not in ("",) and f == f and str(f) in (v, v + ".0"):
                    nr.append(repr(f))
                    continue
            except (ValueError, TypeError):
                pass
            nr.append(v)
        out.append(tuple(nr))
    return sorted(out)


def main():
    ap = argparse.ArgumentParser(description="SQLite vs PostgreSQL content check")
    ap.add_argument("--sqlite", required=True, help="source SQLite file (read-only)")
    ap.add_argument("--pg-dbname", required=True, help="target PostgreSQL database")
    args = ap.parse_args()

    if not os.path.isfile(args.sqlite):
        print("pg_verify: sqlite file not found: %s" % args.sqlite, file=sys.stderr)
        return 2

    kw = _read_pg_creds()
    sq = sqlite3.connect("file:%s?mode=ro" % args.sqlite, uri=True)
    tables = [r[0] for r in sq.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    pg = psycopg2.connect(dbname=args.pg_dbname, **kw)
    cur = pg.cursor()
    ok = True
    print("pg_verify: %s -> PG %s (%d tables)" % (args.sqlite, args.pg_dbname, len(tables)))
    for t in tables:
        srows = sorted(tuple("" if v is None else str(v) for v in r)
                       for r in sq.execute("SELECT * FROM %s" % qident(t)))
        cur.execute("SELECT * FROM %s" % qident(t))
        prows = sorted(tuple("" if v is None else str(v) for v in r)
                       for r in cur.fetchall())
        if norm(srows) == norm(prows):
            print("  %s: content PASS (%d rows)" % (t, len(srows)))
        else:
            ok = False
            print("  %s: FAIL sqlite=%d pg=%d" % (t, len(srows), len(prows)))
            for a, b in zip(norm(srows), norm(prows)):
                if a != b:
                    print("    first diff:\n      sqlite=%s\n      pg=%s" % (a, b))
                    break
    cur.close()
    pg.close()
    sq.close()
    print("CONTENT-" + ("OK" if ok else "MISMATCH"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
