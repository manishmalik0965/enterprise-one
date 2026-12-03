"""Rate-limiter tests for the FIXED limiter — ENABLED (fix shipped 2026-11-14).

The live limiter now keys each login attempt on the real client IP
(first X-Forwarded-For entry, else X-Real-IP, else the TCP peer) and a
429 writes an audit row (action login_failed, detail "rate_limited
ip=<client-ip>"). The tests below deliberately make 11+ failed logins
from one test IP; the buckets are per-IP and the test IPs are fresh
TEST-NET-1 addresses per run, so they can never lock out a real user.

Run ONLY this file from a host that can reach the backend directly:
    E1_DIRECT_URL=http://127.0.0.1:8095 python3 -m unittest tests.test_rate_limiter_fixed -v

It must run against the DIRECT backend (not through nginx), because only
there can the test client set X-Forwarded-For itself. Through nginx,
nginx overwrites X-Real-IP with the real client IP, so distinct test IPs
cannot be simulated.

What it asserts (fix shipped 2026-11-14, tests enabled):
  1. Per-IP buckets: 10 failed logins from test IP-A all return 401, the
     11th from IP-A returns 429 — while a failed login from a different
     test IP-B in between still returns 401 (IP-B's bucket is untouched).
  2. A 429 writes an audit row: after tripping a 429 from a fresh test IP,
     a recent row exists in audit_events (read-only SQLite query) whose
     action mentions rate limiting or whose detail mentions the test IP.

Test IPs come from TEST-NET-1 (203.0.113.0/24, RFC 5737 documentation
range) so they can never collide with a real user's address.
"""

import os
import time
import unittest

try:
    import psycopg2
except ImportError:
    psycopg2 = None

try:
    from tests.test_live import json_body  # run via discover from the project root
except ImportError:  # pragma: no cover - run directly from inside tests/
    from test_live import json_body

# Direct backend URL — never the public URL (see module docstring).
E1_DIRECT = os.environ.get("E1_DIRECT_URL", "http://127.0.0.1:8095").rstrip("/")
E1_DB_PATH = os.environ.get(
    "E1_DB_PATH", "/srv/clients/enterprise-one/data/enterprise-one.db"
)
# PostgreSQL scratch database (CI gate, Layer 5 cutover): when set, the
# audit-row check below reads the scratch PG database instead of SQLite.
E1_PG_DBNAME = os.environ.get("E1_PG_DBNAME", "")


def _pg_creds():
    """PG connection keywords from the server-side credentials file."""
    path = os.environ.get(
        "E1_PG_CREDENTIALS", "/srv/clients/enterprise-one/.pg-credentials"
    )
    creds = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                creds[k.strip()] = v.strip()
    return {
        "host": creds["PGHOST"],
        "port": int(creds["PGPORT"]),
        "user": creds["PGUSER"],
        "password": creds["PGPASSWORD"],
    }


def _pg_audit_row(ip):
    """Most recent audit row for a 429 from `ip` (scratch PG), or None.

    The time filter runs in Python (the event_time column is TEXT ISO,
    so a SQL-side timestamptz comparison would depend on casting rules);
    the query only pulls the 50 most recent rows.
    """
    if psycopg2 is None:
        raise unittest.SkipTest("psycopg2 not installed — cannot check PG audit rows")
    conn = psycopg2.connect(dbname=E1_PG_DBNAME, **_pg_creds())
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT id, event_time, action, result, detail FROM audit_events "
            "ORDER BY event_time DESC LIMIT 50"
        )
        rows = cur.fetchall()
    finally:
        conn.close()
    import datetime as _dt

    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(minutes=10)
    for _id, event_time, action, _result, detail in rows:
        try:
            ts = _dt.datetime.fromisoformat(str(event_time).replace("Z", "+00:00"))
        except ValueError:
            continue
        if ts < cutoff:
            continue
        if "rate" in (action or "") or ip in (detail or ""):
            return (_id, event_time, action, _result, detail)
    return None
TEST_EMAIL = os.environ.get("E1_TEST_EMAIL", "test@example.com")

# TEST-NET-1 (203.0.113.0/24, RFC 5737) — documentation range, can never
# collide with a real user's address. Octets are drawn fresh per run so the
# suite is re-runnable inside the 5-minute bucket window (a second run would
# otherwise hit the already-full buckets from the first run and fail).
import random as _random

_OCTETS = _random.Random().sample(range(1, 255), 3)
IP_A = "203.0.113.%d" % _OCTETS[0]
IP_B = "203.0.113.%d" % _OCTETS[1]
IP_C = "203.0.113.%d" % _OCTETS[2]  # fresh IP used only for the audit-row test

LIMIT = 10  # failed attempts per IP per 5 minutes (live limiter constant)


def _login_as(ip, email=TEST_EMAIL):
    """One failed login, pretending to come from `ip`.

    NOTE: this helper sends X-Forwarded-For, which the FIXED per-IP
    limiter honours (Layer 10, shipped 2026-11-14). It runs against the
    scratch server in CI, never against live.
    """
    import json as _json
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        E1_DIRECT + "/api/v1/auth/login",
        data=_json.dumps({"email": email, "password": "Wrong-Password-12345!"}).encode(),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Forwarded-For": ip,
            "X-Real-IP": ip,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class FixedRateLimiterTests(unittest.TestCase):
    """Per-IP login buckets + audit row on 429 (fixed limiter only)."""

    def test_per_ip_buckets(self):
        # 10 failures from IP-A: all 401 (bucket fills but does not trip).
        for i in range(LIMIT):
            status, _body = _login_as(IP_A)
            self.assertEqual(
                status, 401,
                "IP-A attempt %d/%d: expected 401, got %s" % (i + 1, LIMIT, status),
            )
        # A failure from a DIFFERENT IP is unaffected by IP-A's full bucket.
        status, _body = _login_as(IP_B)
        self.assertEqual(
            status, 401,
            "IP-B first attempt while IP-A bucket is full: expected 401, got %s" % status,
        )
        # The 11th failure from IP-A trips IP-A's bucket only.
        status, body = _login_as(IP_A)
        self.assertEqual(status, 429, "IP-A attempt 11: expected 429, got %s" % status)
        data = json_body(body)
        self.assertIsNotNone(data)
        self.assertIn("error", data)

    def test_429_writes_audit_row(self):
        # Trip the bucket for a fresh IP, then check the audit log.
        for _ in range(LIMIT):
            _login_as(IP_C)
        status, _body = _login_as(IP_C)
        self.assertEqual(status, 429, "IP-C attempt 11: expected 429, got %s" % status)

        if E1_PG_DBNAME:
            row = _pg_audit_row(IP_C)
        else:
            import sqlite3

            if not os.path.exists(E1_DB_PATH):
                self.skipTest("live DB not found at %s — cannot check audit rows" % E1_DB_PATH)
            con = sqlite3.connect("file:%s?mode=ro" % E1_DB_PATH, uri=True)
            try:
                # The fix must record the block: either an action naming rate
                # limiting, or a login_failed row whose detail names the IP.
                # (Exact action string to be confirmed against the shipped fix;
                # if the fix uses a different action name, update the LIKE below.)
                row = con.execute(
                    "SELECT id, event_time, action, result, detail FROM audit_events "
                    "WHERE event_time >= datetime('now', '-10 minutes') "
                    "  AND (action LIKE '%rate%' OR detail LIKE ?) "
                    "ORDER BY event_time DESC LIMIT 1",
                    ("%" + IP_C + "%",),
                ).fetchone()
            finally:
                con.close()
        self.assertIsNotNone(
            row,
            "No audit row found for the 429 from %s in the last 10 minutes "
            "(expected an action like 'login_rate_limited' or a detail "
            "mentioning the IP). Check the fix's audit action name." % IP_C,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
