"""Dual-backend database layer for Enterprise One / HRMS (Layer 5, PG cutover).

One object, two backends, behind the sqlite3-connection interface the apps
already use: execute / executemany / executescript / commit / rollback /
table_columns, plus .backend. All query sites keep going through q(); the
only per-site SQL changes are the SQLite-only spellings (INSERT OR
IGNORE/REPLACE, PRAGMA table_info), rewritten explicitly at each site.

Backend selection: env <BACKEND_ENV> ("postgres" or "sqlite", default
"sqlite" — the safe default; the live services get postgres via a systemd
drop-in, so rollback is a config change + restart, not a redeploy).
PostgreSQL connection config comes ONLY from the mode-600 credentials file
/srv/clients/enterprise-one/.pg-credentials (PGHOST/PGPORT/PGUSER/
PGPASSWORD; the database name is <pg_dbname> unless <PG_DBNAME_ENV> says
otherwise). The password is never logged or printed.

Why thread-local psycopg2 connections (not one shared connection): a
psycopg2 connection is not safe to use from two threads at once, and not
every DB site in the apps holds DB_LOCK (e.g. ad_sync's DELETE, the AD
push handler). Each thread therefore gets its own connection, created
lazily; DB_LOCK keeps serialising q() and the background worker exactly
as it did for SQLite. A dead connection (server restart, network blip)
is discarded and the statement retried once; any other DB error rolls
the connection's transaction back so the next statement is usable.
Rows come back as DictCursor rows: r["col"], r[0] and dict(r) all work,
exactly like sqlite3.Row.
"""

import os
import sqlite3
import threading

try:
    import psycopg2
    import psycopg2.extras
except ImportError:  # pragma: no cover - psycopg2 absent (sandbox without PG)
    psycopg2 = None

PG_CREDS_PATH = "/srv/clients/enterprise-one/.pg-credentials"


def _read_pg_creds(path=None):
    """PG connection keywords from the credentials file (never logged).

    Returns dict(host, port, user, password). The password value is only
    ever handed to psycopg2.connect; it is never printed or logged.
    """
    path = path or os.environ.get("E1_PG_CREDENTIALS", PG_CREDS_PATH)
    creds = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            creds[k.strip()] = v.strip()
    for k in ("PGHOST", "PGPORT", "PGUSER", "PGPASSWORD"):
        if k not in creds:
            raise RuntimeError("pg credentials file %s is missing %s" % (path, k))
    return {
        "host": creds["PGHOST"],
        "port": int(creds["PGPORT"]),
        "user": creds["PGUSER"],
        "password": creds["PGPASSWORD"],
    }


def translate_placeholders(sql):
    """Translate SQLite '?' placeholders to psycopg2 '%s'.

    Quote-aware: '?' inside single/double-quoted literals and comments is
    left alone (e.g. a URL or LIKE pattern in a string literal). Only
    placeholders outside literals are translated.
    """
    out = []
    i, n = 0, len(sql)
    in_sq = in_dq = False
    while i < n:
        c = sql[i]
        if in_sq:
            out.append(c)
            if c == "'":
                if i + 1 < n and sql[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                in_sq = False
            i += 1
            continue
        if in_dq:
            out.append(c)
            if c == '"':
                if i + 1 < n and sql[i + 1] == '"':
                    out.append('"')
                    i += 2
                    continue
                in_dq = False
            i += 1
            continue
        if c == "'":
            in_sq = True
            out.append(c)
            i += 1
            continue
        if c == '"':
            in_dq = True
            out.append(c)
            i += 1
            continue
        if c == "-" and i + 1 < n and sql[i + 1] == "-":
            j = sql.find("\n", i)
            if j == -1:
                j = n
            out.append(sql[i:j])
            i = j
            continue
        if c == "/" and i + 1 < n and sql[i + 1] == "*":
            j = sql.find("*/", i + 2)
            if j == -1:
                j = n - 2
            out.append(sql[i:j + 2])
            i = j + 2
            continue
        if c == "?":
            out.append("%s")
            i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def split_sql_statements(sql):
    """Split SQL text into statements on ';' outside literals/comments.

    Full-line '--' comments are kept inside the statement text (they are
    legal SQL); empty statements are dropped. Semicolons inside string
    literals never split.
    """
    stmts, buf = [], []
    i, n = 0, len(sql)
    in_sq = in_dq = False
    while i < n:
        c = sql[i]
        if in_sq:
            buf.append(c)
            if c == "'":
                if i + 1 < n and sql[i + 1] == "'":
                    buf.append("'")
                    i += 2
                    continue
                in_sq = False
            i += 1
            continue
        if in_dq:
            buf.append(c)
            if c == '"':
                if i + 1 < n and sql[i + 1] == '"':
                    buf.append('"')
                    i += 2
                    continue
                in_dq = False
            i += 1
            continue
        if c == "'":
            in_sq = True
            buf.append(c)
            i += 1
            continue
        if c == '"':
            in_dq = True
            buf.append(c)
            i += 1
            continue
        if c == "-" and i + 1 < n and sql[i + 1] == "-":
            j = sql.find("\n", i)
            if j == -1:
                j = n
            buf.append(sql[i:j])
            i = j
            continue
        if c == "/" and i + 1 < n and sql[i + 1] == "*":
            j = sql.find("*/", i + 2)
            if j == -1:
                j = n - 2
            buf.append(sql[i:j + 2])
            i = j + 2
            continue
        if c == ";":
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(c)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


class _Cursor:
    """Cursor wrapper: fetchall/fetchone on a statement with no result
    set (INSERT/UPDATE/DELETE/DDL) return []/None instead of raising.

    q() calls fetchall() after EVERY statement, and sqlite3 tolerates
    that on a write cursor (it returns []). psycopg2 raises
    ProgrammingError ('no results to fetch') instead — so without this
    wrapper every audit()/INSERT via q() would 500 on PostgreSQL.
    `description is None` is exactly 'this statement returns no rows'
    on both drivers.
    """

    def __init__(self, cur):
        self._cur = cur

    def fetchall(self):
        if self._cur.description is None:
            return []
        return self._cur.fetchall()

    def fetchone(self):
        if self._cur.description is None:
            return None
        return self._cur.fetchone()

    def fetchmany(self, size=None):
        if self._cur.description is None:
            return []
        if size is None:
            return self._cur.fetchmany()
        return self._cur.fetchmany(size)

    def __iter__(self):
        return iter(self.fetchall())

    def __getattr__(self, name):
        return getattr(self._cur, name)


class Database:
    """Backend behind the apps' DB object. See module docstring."""

    def __init__(self, sqlite_path, pg_dbname, backend_env, pg_dbname_env):
        self.sqlite_path = sqlite_path
        self.pg_dbname_default = pg_dbname
        self.backend_env = backend_env
        self.pg_dbname_env = pg_dbname_env
        self.backend = os.environ.get(backend_env, "sqlite").strip().lower()
        if self.backend not in ("sqlite", "postgres"):
            raise RuntimeError(
                "%s must be 'sqlite' or 'postgres', got %r"
                % (backend_env, self.backend)
            )
        self._local = threading.local()
        self._sqlite_conn = None
        self._sqlite_lock = threading.Lock()

    @property
    def pg_dbname(self):
        return os.environ.get(self.pg_dbname_env) or self.pg_dbname_default

    # -- connections -----------------------------------------------------
    def _pg_conn(self):
        conn = getattr(self._local, "pg_conn", None)
        if conn is None or conn.closed:
            if psycopg2 is None:
                raise RuntimeError(
                    "postgres backend selected but psycopg2 is not installed"
                )
            kw = _read_pg_creds()
            conn = psycopg2.connect(
                dbname=self.pg_dbname, connect_timeout=5, **kw
            )
            self._local.pg_conn = conn
        return conn

    def _pg_discard(self):
        conn = getattr(self._local, "pg_conn", None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
            self._local.pg_conn = None

    def _get_sqlite_conn(self):
        if self._sqlite_conn is None:
            with self._sqlite_lock:
                if self._sqlite_conn is None:
                    conn = sqlite3.connect(
                        self.sqlite_path, check_same_thread=False
                    )
                    conn.row_factory = sqlite3.Row
                    self._sqlite_conn = conn
        return self._sqlite_conn

    # -- the interface the apps use --------------------------------------
    def execute(self, sql, params=()):
        if self.backend == "postgres":
            return self._pg_execute(sql, params)
        return _Cursor(self._get_sqlite_conn().execute(sql, params))

    def _pg_execute(self, sql, params=()):
        pg_sql = translate_placeholders(sql)
        conn = self._pg_conn()
        try:
            cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
            cur.execute(pg_sql, params if params else None)
            return _Cursor(cur)
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            # Dead connection (server restart / network blip): drop it,
            # reconnect once and retry the statement once.
            self._pg_discard()
            conn = self._pg_conn()
            cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
            cur.execute(pg_sql, params if params else None)
            return _Cursor(cur)
        except psycopg2.Error:
            # Any other DB error aborts the PG transaction; roll back so
            # the connection stays usable for the next statement.
            try:
                conn.rollback()
            except Exception:
                self._pg_discard()
            raise

    def executemany(self, sql, seq):
        if self.backend == "postgres":
            pg_sql = translate_placeholders(sql)
            conn = self._pg_conn()
            cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
            try:
                cur.executemany(pg_sql, list(seq))
            except psycopg2.Error:
                try:
                    conn.rollback()
                except Exception:
                    self._pg_discard()
                raise
            return _Cursor(cur)
        return _Cursor(self._get_sqlite_conn().executemany(sql, seq))

    def executescript(self, sql):
        """Run a multi-statement schema script (db_init's SCHEMA)."""
        if self.backend == "postgres":
            for stmt in split_sql_statements(sql):
                self.execute(stmt)
            return
        self._get_sqlite_conn().executescript(sql)

    def commit(self):
        if self.backend == "postgres":
            conn = getattr(self._local, "pg_conn", None)
            if conn is not None and not conn.closed:
                conn.commit()
            return
        if self._sqlite_conn is not None:
            self._sqlite_conn.commit()

    def rollback(self):
        if self.backend == "postgres":
            conn = getattr(self._local, "pg_conn", None)
            if conn is not None and not conn.closed:
                try:
                    conn.rollback()
                except Exception:
                    self._pg_discard()
            return
        if self._sqlite_conn is not None:
            self._sqlite_conn.rollback()

    def table_columns(self, table):
        """Column names of `table`, in order. PRAGMA on SQLite,
        information_schema on PostgreSQL."""
        if self.backend == "postgres":
            cur = self.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = ? "
                "ORDER BY ordinal_position",
                (table,),
            )
            return [r[0] for r in cur.fetchall()]
        cur = self.execute("PRAGMA table_info(%s)" % table)
        return [r[1] for r in cur.fetchall()]

    def close(self):
        if self.backend == "postgres":
            self._pg_discard()
            return
        if self._sqlite_conn is not None:
            self._sqlite_conn.close()
            self._sqlite_conn = None
