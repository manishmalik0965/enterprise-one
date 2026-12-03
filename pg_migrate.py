#!/usr/bin/env python3
"""SQLite -> PostgreSQL migration for one Enterprise One / HRMS database.

Generalises the Track A rehearsal (which passed 40/40 E1 + 11/11 HRMS
tables, full content match). Migrates schema (type-mapped DDL), all rows
(batched inserts) and standalone indexes into a PostgreSQL database.

Usage (on Contabo, as root — drop/recreate needs the postgres superuser):
    python3 pg_migrate.py --sqlite /path/to/snapshot.db --pg-dbname enterprise_one [--drop]

  --sqlite      source SQLite file. Opened READ-ONLY (mode=ro): the live
                file is never written; pass a backup-API snapshot copy.
  --pg-dbname   target PostgreSQL database (must exist, unless --drop).
  --drop        DROP + recreate the target database first (owner e1_app).
                The live target DBs are EMPTY before cutover; the script
                refuses --drop unless the target holds no tables OR
                --force is also given.

Prints per-table row counts (sqlite vs postgres) + indexes, exits 0 only
when every count matches. The password comes from the server-side
credentials file only (see db.py) and is never printed.

Data notes: the `sessions` table migrates as data (logins survive the
cutover); hr_* mirror tables move as-is (faithful move, dedup later).
"""
import argparse
import os
import sqlite3
import subprocess
import sys

import psycopg2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db import _read_pg_creds  # noqa: E402


def qident(name):
    return '"' + name.replace('"', '""') + '"'


def pg_type(sqlite_type):
    t = (sqlite_type or "").upper()
    if "INT" in t:
        return "BIGINT"
    if "REAL" in t or "FLOA" in t or "DOUB" in t:
        return "DOUBLE PRECISION"
    if "BLOB" in t:
        return "BYTEA"
    if "NUMERIC" in t or "DECIMAL" in t:
        return "NUMERIC"
    return "TEXT"


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print("CMD FAILED:", " ".join(cmd), "\n", r.stdout, r.stderr)
        sys.exit(1)
    return r.stdout.strip()


def pg_table_count(pg_db):
    """Number of tables in the target DB, or None if it does not exist."""
    kw = _read_pg_creds()
    try:
        conn = psycopg2.connect(dbname=pg_db, **kw)
    except psycopg2.OperationalError:
        return None
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = 'public'"
        )
        return cur.fetchone()[0]
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser(description="SQLite -> PostgreSQL migration")
    ap.add_argument("--sqlite", required=True, help="source SQLite file (read-only)")
    ap.add_argument("--pg-dbname", required=True, help="target PostgreSQL database")
    ap.add_argument("--drop", action="store_true",
                    help="DROP + recreate the target database first")
    ap.add_argument("--force", action="store_true",
                    help="allow --drop on a target that already holds tables")
    args = ap.parse_args()

    if not os.path.isfile(args.sqlite):
        print("pg_migrate: sqlite file not found: %s" % args.sqlite, file=sys.stderr)
        return 2

    if args.drop:
        existing = pg_table_count(args.pg_dbname)
        if existing is None:
            print("pg_migrate: target %s does not exist yet — creating it"
                  % args.pg_dbname)
            run(["sudo", "-u", "postgres", "createdb", "-O", "e1_app",
                 args.pg_dbname])
        else:
            if existing and not args.force:
                print("pg_migrate: REFUSED: target %s already holds %d tables "
                      "(pass --force to drop it anyway)"
                      % (args.pg_dbname, existing), file=sys.stderr)
                return 2
            print("pg_migrate: dropping + recreating database %s (had %d tables)"
                  % (args.pg_dbname, existing))
            run(["sudo", "-u", "postgres", "psql", "-tAc",
                 "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                 "WHERE datname='%s' AND pid <> pg_backend_pid()" % args.pg_dbname])
            run(["sudo", "-u", "postgres", "psql", "-tAc",
                 "DROP DATABASE IF EXISTS %s" % args.pg_dbname])
            run(["sudo", "-u", "postgres", "createdb", "-O", "e1_app",
                 args.pg_dbname])

    kw = _read_pg_creds()
    sq = sqlite3.connect("file:%s?mode=ro" % args.sqlite, uri=True)
    sq.row_factory = sqlite3.Row
    tables = [r[0] for r in sq.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    print("pg_migrate: %s -> PG %s (%d tables)"
          % (args.sqlite, args.pg_dbname, len(tables)))

    pg = psycopg2.connect(dbname=args.pg_dbname, **kw)
    pg.autocommit = True
    cur = pg.cursor()
    overall_ok = True
    total_rows = 0
    for t in tables:
        cols = sq.execute("PRAGMA table_info(%s)" % qident(t)).fetchall()
        defs = []
        pk_cols = []
        for c in cols:
            d = "%s %s" % (qident(c["name"]), pg_type(c["type"]))
            if c["notnull"]:
                d += " NOT NULL"
            if c["dflt_value"] is not None:
                d += " DEFAULT %s" % c["dflt_value"]
            defs.append(d)
            if c["pk"]:
                pk_cols.append(c["name"])
        if pk_cols:
            defs.append("PRIMARY KEY (" + ", ".join(qident(c) for c in pk_cols) + ")")
        for ix in sq.execute("PRAGMA index_list(%s)" % qident(t)).fetchall():
            if ix["unique"] and ix["origin"] == "u":
                ix_cols = [r["name"] for r in sq.execute(
                    "PRAGMA index_info(%s)" % qident(ix["name"])).fetchall()]
                defs.append("UNIQUE (" + ", ".join(qident(c) for c in ix_cols) + ")")
        cur.execute("CREATE TABLE %s (%s)" % (qident(t), ", ".join(defs)))
        rows = sq.execute("SELECT * FROM %s" % qident(t)).fetchall()
        colnames = [c["name"] for c in cols]
        if rows:
            ph = ", ".join(["%s"] * len(colnames))
            for start in range(0, len(rows), 500):
                batch = rows[start:start + 500]
                cur.executemany(
                    "INSERT INTO %s (%s) VALUES (%s)"
                    % (qident(t), ", ".join(qident(c) for c in colnames), ph),
                    [tuple(r[c] for c in colnames) for r in batch])
        cur.execute("SELECT COUNT(*) FROM %s" % qident(t))
        pg_count = cur.fetchone()[0]
        sq_count = len(rows)
        total_rows += sq_count
        status = "PASS" if pg_count == sq_count else "FAIL"
        if status == "FAIL":
            overall_ok = False
        print("  %s: sqlite=%d pg=%d %s" % (t, sq_count, pg_count, status))

    # Standalone indexes (e.g. migration 0002's idx_audit_events_event_time).
    # UNIQUE constraints from the DDL above are already covered; only
    # indexes with their own CREATE statement in sqlite_master are copied.
    # SQLite CREATE INDEX syntax is PostgreSQL-compatible for plain indexes.
    indexes = sq.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='index' "
        "AND sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    for ix in indexes:
        try:
            cur.execute(ix["sql"])
            print("  index %s: created" % ix["name"])
        except Exception as exc:
            print("  index %s: FAILED (%s)" % (ix["name"], exc))
            overall_ok = False

    cur.close()
    pg.close()
    sq.close()
    print("pg_migrate: %d tables, %d rows total" % (len(tables), total_rows))
    print("MIGRATE-" + ("OK" if overall_ok else "MISMATCH"))
    return 0 if overall_ok else 1


if __name__ == "__main__":
    sys.exit(main())
