#!/usr/bin/env python3
"""Enterprise One — schema-migration runner (Layer 5).

Applies pending numbered SQL migration files from the migrations/
directory (next to this script, or --migrations-dir) to a SQLite
database (--backend sqlite, the default) or a PostgreSQL database
(--backend postgres --pg-dbname <name>), in order, each inside its own
transaction, recording every applied migration in the `schema_migrations`
table (id + applied_at + sha256 checksum of the file).

Usage:
    python3 migrate.py --db /path/to/copy.db            # SQLite test / scratch DB
    python3 migrate.py --db /path/to/copy.db --dry-run  # list pending only
    python3 migrate.py --db data/enterprise-one.db --live   # LIVE SQLite DB
    python3 migrate.py --backend postgres --pg-dbname e1_scratch
    python3 migrate.py --backend postgres --pg-dbname enterprise_one --live

SAFETY (hard rules):
  * SQLite mode: --db is REQUIRED. There is no default database.
  * Refuses to run against the live E1 / HRMS database paths unless
    --live is also given.
  * Even with --live, refuses unless a backup-API snapshot of the E1 DB
    exists in /srv/clients/enterprise-one/backups/ modified within the
    last 36 hours (i.e. a backup from the daily 03:30 run exists).
    Take a backup first: /srv/clients/enterprise-one/backup.sh
    (PostgreSQL mode: a recent pg_dump in the same directory counts.)
  * Refuses a --db file that does not exist (no silent fresh-DB creation).
  * Each migration runs in one transaction: on any error the migration
    is rolled back and NOT recorded, and the runner stops.
  * Re-running is a no-op: already-recorded migrations are skipped.

Migration files: NNNN_descriptive_name.sql, e.g. 0001_create_....sql.
Migration 0001 creates the schema_migrations table itself; the runner
treats "table does not exist yet" as "nothing applied yet".

Migration files must be written in SQL that runs on BOTH backends
(the three shipped files are: plain CREATE TABLE / CREATE INDEX IF NOT
EXISTS / ALTER TABLE ADD COLUMN).
"""
import argparse
import hashlib
import os
import sqlite3
import sys
from datetime import datetime, timezone

try:
    import psycopg2
except ImportError:
    psycopg2 = None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db import split_sql_statements, _read_pg_creds  # noqa: E402

LIVE_E1_DB = "/srv/clients/enterprise-one/data/enterprise-one.db"
LIVE_HRMS_DB = "/srv/clients/hrms/data/hrms.db"
LIVE_PG_DBNAMES = ("enterprise_one", "hrms")
BACKUP_DIR = "/srv/clients/enterprise-one/backups"
BACKUP_MAX_AGE_SECONDS = 36 * 3600  # a backup from the last daily run


def fail(msg):
    print(f"migrate: REFUSED: {msg}", file=sys.stderr)
    sys.exit(2)


def split_statements(sql):
    """Split SQL text into statements, honouring strings.

    Shared splitter from db.py (quote-aware; semicolons inside string
    literals do not split a statement). Full-line `--` comments are
    kept inside the statement text — they are legal SQL on both
    backends.
    """
    return split_sql_statements(sql)


def fresh_backup_exists():
    """A backup from the last daily run: a SQLite snapshot (e1-db-*.db)
    or a PostgreSQL dump (e1-pg-*.dump / hrms-pg-*.dump) in BACKUP_DIR."""
    if not os.path.isdir(BACKUP_DIR):
        return False
    now = datetime.now(timezone.utc).timestamp()
    for name in os.listdir(BACKUP_DIR):
        if ((name.startswith("e1-db-") and name.endswith(".db"))
                or (name.startswith("e1-pg-") and name.endswith(".dump"))
                or (name.startswith("hrms-pg-") and name.endswith(".dump"))):
            try:
                if now - os.path.getmtime(os.path.join(BACKUP_DIR, name)) <= BACKUP_MAX_AGE_SECONDS:
                    return True
            except OSError:
                continue
    return False


def _migration_files(mig_dir):
    files = sorted(f for f in os.listdir(mig_dir)
                   if f.endswith(".sql") and f[:4].isdigit() and f[4] == "_")
    return files


def _run_pg(args, mig_dir):
    """PostgreSQL mode: apply pending migrations to --pg-dbname."""
    if psycopg2 is None:
        fail("psycopg2 is not installed — cannot run PostgreSQL migrations.")
    is_live = args.pg_dbname in LIVE_PG_DBNAMES
    if is_live and not args.live:
        fail("%s is a LIVE PostgreSQL database. Re-run with --live "
             "(and only after a backup exists)." % args.pg_dbname)
    if is_live and args.live and not args.dry_run and not fresh_backup_exists():
        fail("no backup (SQLite snapshot or pg_dump) in %s from the last 36h. "
             "Run /srv/clients/enterprise-one/backup.sh first, then retry."
             % BACKUP_DIR)
    if is_live:
        print("migrate: WARNING: target is the LIVE PostgreSQL database %s."
              % args.pg_dbname)

    files = _migration_files(mig_dir)
    if not files:
        print("migrate: no migration files found.")
        return 0

    kw = _read_pg_creds()
    try:
        conn = psycopg2.connect(dbname=args.pg_dbname, **kw)
    except Exception as exc:
        fail("cannot connect to PostgreSQL database %s (%s)"
             % (args.pg_dbname, exc))
    try:
        cur = conn.cursor()
        try:
            cur.execute("SELECT id FROM schema_migrations")
            applied = {r[0] for r in cur.fetchall()}
        except psycopg2.Error:
            conn.rollback()  # table does not exist yet: nothing applied
            applied = set()

        pending = [f for f in files
                   if os.path.splitext(f)[0] not in applied]
        print(f"migrate: pg_db={args.pg_dbname}")
        print(f"migrate: applied={len(applied)} pending={len(pending)}")
        for f in files:
            print(f"  {'PENDING' if f in pending else 'applied'} {f}")
        if args.dry_run or not pending:
            print("migrate: dry-run, nothing applied." if args.dry_run
                  else "migrate: nothing to do.")
            return 0

        for fname in pending:
            mid = os.path.splitext(fname)[0]
            with open(os.path.join(mig_dir, fname), "r", encoding="utf-8") as fh:
                sql = fh.read()
            checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
            statements = split_statements(sql)
            try:
                for stmt in statements:
                    cur.execute(stmt)
                cur.execute(
                    "INSERT INTO schema_migrations (id, applied_at, checksum) "
                    "VALUES (%s, %s, %s)",
                    (mid, datetime.now(timezone.utc).isoformat(), checksum))
                conn.commit()
            except Exception as exc:
                conn.rollback()
                print(f"migrate: FAILED {fname} ({exc}) — rolled back, not recorded.",
                      file=sys.stderr)
                return 1
            print(f"migrate: APPLIED {fname} ({len(statements)} statement(s))")
        print(f"migrate: done, {len(pending)} applied.")
        return 0
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser(description="Enterprise One migration runner (SQLite or PostgreSQL)")
    ap.add_argument("--backend", choices=("sqlite", "postgres"), default="sqlite",
                    help="database backend (default: sqlite)")
    ap.add_argument("--db", default=None, help="SQLite DB file to migrate (required in sqlite mode, no default)")
    ap.add_argument("--pg-dbname", default=None,
                    help="PostgreSQL database name (required in postgres mode)")
    ap.add_argument("--migrations-dir", default=None,
                    help="Directory of NNNN_name.sql files (default: migrations/ next to this script)")
    ap.add_argument("--live", action="store_true",
                    help="Allow running against the live DB path (requires a fresh backup)")
    ap.add_argument("--dry-run", action="store_true",
                    help="List pending migrations without applying anything")
    args = ap.parse_args()

    mig_dir = args.migrations_dir or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "migrations")
    if not os.path.isdir(mig_dir):
        fail(f"migrations directory does not exist: {mig_dir}")

    if args.backend == "postgres":
        if not args.pg_dbname:
            fail("--pg-dbname is required in postgres mode.")
        return _run_pg(args, mig_dir)

    if not args.db:
        fail("--db is required in sqlite mode.")
    db_path = os.path.realpath(os.path.abspath(args.db))

    if not os.path.isfile(db_path):
        fail(f"database file does not exist: {db_path}")
    if not os.path.isdir(mig_dir):
        fail(f"migrations directory does not exist: {mig_dir}")

    is_live = db_path in (os.path.realpath(LIVE_E1_DB), os.path.realpath(LIVE_HRMS_DB))
    if is_live and not args.live:
        fail(f"{db_path} is a LIVE database. Re-run with --live (and only after a backup exists), "
             f"or point --db at a scratch copy.")
    if is_live and args.live and not args.dry_run and not fresh_backup_exists():
        fail(f"no E1 DB snapshot in {BACKUP_DIR} from the last 36h. "
             f"Run /srv/clients/enterprise-one/backup.sh first, then retry.")
    if is_live:
        print("migrate: WARNING: target is the LIVE database.")

    files = sorted(f for f in os.listdir(mig_dir)
                   if f.endswith(".sql") and f[:4].isdigit() and f[4] == "_")
    if not files:
        print("migrate: no migration files found.")
        return 0

    conn = sqlite3.connect(db_path)
    conn.isolation_level = None  # autocommit; transactions managed explicitly
    try:
        try:
            applied = {r[0] for r in conn.execute("SELECT id FROM schema_migrations")}
        except sqlite3.OperationalError:
            applied = set()  # table not created yet: migration 0001 creates it

        pending = [f for f in files if os.path.splitext(f)[0] not in applied]
        print(f"migrate: db={db_path}")
        print(f"migrate: applied={len(applied)} pending={len(pending)}")
        for f in files:
            print(f"  {'PENDING' if f in pending else 'applied'} {f}")
        if args.dry_run or not pending:
            print("migrate: dry-run, nothing applied." if args.dry_run else "migrate: nothing to do.")
            return 0

        for fname in pending:
            mid = os.path.splitext(fname)[0]
            path = os.path.join(mig_dir, fname)
            with open(path, "r", encoding="utf-8") as fh:
                sql = fh.read()
            checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
            statements = split_statements(sql)
            try:
                conn.execute("BEGIN IMMEDIATE")
                for stmt in statements:
                    conn.execute(stmt)
                conn.execute(
                    "INSERT INTO schema_migrations (id, applied_at, checksum) VALUES (?, ?, ?)",
                    (mid, datetime.now(timezone.utc).isoformat(), checksum))
                conn.execute("COMMIT")
            except Exception as exc:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                print(f"migrate: FAILED {fname} ({exc}) — rolled back, not recorded.",
                      file=sys.stderr)
                return 1
            print(f"migrate: APPLIED {fname} ({len(statements)} statement(s))")
        print(f"migrate: done, {len(pending)} applied.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
