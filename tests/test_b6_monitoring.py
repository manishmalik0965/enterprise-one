"""B6 monitoring-dashboard tests — SCRATCH ONLY (2026-11-15).

Covers the read-only monitoring dashboard added by track B6 of the
Enterprise One completion job (AUDIT.md §7 item 15; design doc 12):

  1. GET /api/v1/monitoring/summary is 401 unauthenticated, 403 for an
     employee, 200 for platform_admin / it_support / auditor.
  2. The summary shape: every section present, portal uptime/listener
     real, alerts destination "not_configured", api_latency.series null
     (no timing log exists), no_data_source non-empty.
  3. Spot-checks against direct SQL / file reads: sign-in counts over
     24 h, provisioning by-status + depth, device totals, certificate
     expiry vs openssl, newest backup artefact vs the backup dir.
  4. No secret leak: the payload contains no password hashes, TOTP
     secrets, key hashes or CSRF tokens.

Run ONLY against a scratch E1 booted from the source under test, with a
scratch DB copy (the CI gate boots exactly this — see ci-check.sh
step 3, and the B2 verification script for the full boot):

    E1_DIRECT_URL=http://127.0.0.1:18398 E1_PG_DBNAME=e1_b6_scratch \
        E1_B6_TEST_SCRATCH=1 python3 -m unittest discover -s tests -p 'test_b6_monitoring.py' -v

The scratch server is booted WITHOUT an E1_BACKUP_DIR override, so the
summary reads the live backup dir (read-only stat of artefact mtimes);
the tests never POST /backups, so no live backup can run from them.

SAFETY: the suite INSERTS clearly-marked test users into the scratch
DB and deletes them afterwards. It refuses to run unless
E1_B6_TEST_SCRATCH=1 is set AND the DB is not a live database name, so
a stray run can never touch the live user table. Test users are named
b6-test-<thing>-<random>@enterprise.local and can never collide with a
real account.

LOGIN-ATTEMPT BUDGET: every login here uses the CORRECT password, so
no login-bucket attempt is consumed. A 429 on login still skips the
test instead of failing it.
"""

import base64
import datetime
import hashlib
import hmac
import http.cookiejar
import json
import os
import random
import struct
import subprocess
import time
import unittest
import urllib.error
import urllib.request
import uuid

try:
    import psycopg2
except ImportError:
    psycopg2 = None

E1_DIRECT = os.environ.get("E1_DIRECT_URL", "http://127.0.0.1:8095").rstrip("/")
E1_DB_PATH = os.environ.get(
    "E1_DB_PATH", "/srv/clients/enterprise-one/data/enterprise-one.db"
)
# PostgreSQL scratch database (CI gate, Layer 5 cutover): when set, the
# helpers below use psycopg2 against it instead of SQLite. The value
# must never be a live database name (checked in setUpClass).
E1_PG_DBNAME = os.environ.get("E1_PG_DBNAME", "")
SCRATCH_OK = os.environ.get("E1_B6_TEST_SCRATCH", "") == "1"
LIVE_DB = "/srv/clients/enterprise-one/data/enterprise-one.db"
# Backup dir the scratch server reads (same default as app.py).
BACKUP_DIR = os.environ.get(
    "E1_BACKUP_DIR", "/srv/clients/enterprise-one/backups"
)
CERT_PATH = os.environ.get(
    "E1_CERT_PATH",
    "/etc/letsencrypt/live/enterprise.knkptravels.com/fullchain.pem",
)

TIMEOUT = 15
USER_AGENT = "EnterpriseOne-TestSuite/1.0 (B6 monitoring checks)"

_RUN = str(random.randint(100000, 999999))
ADMIN_EMAIL = "b6-test-admin-%s@enterprise.local" % _RUN
IT_EMAIL = "b6-test-it-%s@enterprise.local" % _RUN
AUDITOR_EMAIL = "b6-test-auditor-%s@enterprise.local" % _RUN
EMP_EMAIL = "b6-test-emp-%s@enterprise.local" % _RUN
ADMIN_PASSWORD = "B6-Scratch-Admin-9f2K"
IT_PASSWORD = "B6-Scratch-It-7d4Q"
AUDITOR_PASSWORD = "B6-Scratch-Aud-3m8Z"
EMP_PASSWORD = "B6-Scratch-Emp-5t1W"
# Fixed TOTP secret for the scratch privileged users (inserted directly
# with mfa_enabled=1, so login takes the challenge path — proves the
# session works exactly like a real enrolled admin's).
ADMIN_TOTP_SECRET = "JBSWY3DPEHPK3PXP"
IT_TOTP_SECRET = "JBSWY3DPEHPK3PXQ"
AUDITOR_TOTP_SECRET = "JBSWY3DPEHPK3PXR"


def hash_pw(password):
    """Same format as app.py hash_pw (PBKDF2-SHA256, 200k iters, salt:hex)."""
    import secrets as _secrets

    salt_hex = _secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt_hex), 200000
    ).hex()
    return "%s:%s" % (salt_hex, h)


def totp_code(secret_b32, when=None):
    """RFC 6238 TOTP (6 digits, 30 s step, HMAC-SHA1) — mirrors app.py."""
    if when is None:
        when = time.time()
    s = secret_b32.strip().upper()
    s += "=" * ((8 - len(s) % 8) % 8)
    key = base64.b32decode(s)
    counter = int(when // 30)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    off = digest[-1] & 0x0F
    num = (struct.unpack(">I", digest[off:off + 4])[0] & 0x7FFFFFFF) % 1000000
    return "%06d" % num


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


def _to_pg(sql):
    """'?' -> '%s' for the test SQL below (none of it has a '?' inside a
    string literal, so a plain replace is exact here)."""
    return sql.replace("?", "%s")


def _db_write(sql, params=()):
    if E1_PG_DBNAME:
        if psycopg2 is None:
            raise unittest.SkipTest("psycopg2 not installed — cannot write PG scratch DB")
        conn = psycopg2.connect(dbname=E1_PG_DBNAME, **_pg_creds())
        try:
            conn.cursor().execute(_to_pg(sql), params)
            conn.commit()
        finally:
            conn.close()
        return
    import sqlite3

    con = sqlite3.connect(E1_DB_PATH, timeout=30)
    try:
        con.execute(sql, params)
        con.commit()
    finally:
        con.close()


def _db_rows(sql, params=()):
    if E1_PG_DBNAME:
        if psycopg2 is None:
            raise unittest.SkipTest("psycopg2 not installed — cannot read PG scratch DB")
        conn = psycopg2.connect(dbname=E1_PG_DBNAME, **_pg_creds())
        try:
            cur = conn.cursor()
            cur.execute(_to_pg(sql), params)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
        finally:
            conn.close()
    import sqlite3

    con = sqlite3.connect("file:%s?mode=ro" % E1_DB_PATH, uri=True, timeout=30)
    try:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def _db_row(sql, params=()):
    rows = _db_rows(sql, params)
    return rows[0] if rows else None


def _insert_user(email, role, password, mfa_secret=None):
    _db_write(
        "INSERT INTO users (id, email, display_name, role, department, "
        "directory_id, password_hash, mfa_enabled, status, created_at, "
        "auth_source, totp_secret) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            str(uuid.uuid4()),
            email,
            "B6 scratch test (%s)" % role,
            role,
            "IT Platform",
            "dir-b6test-%s" % _RUN,
            hash_pw(password),
            1 if mfa_secret else 0,
            "active",
            time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "local",
            mfa_secret,
        ),
    )


class AuthedClient:
    """A cookie-keeping client for one signed-in session."""

    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )
        self.csrf = None
        self.user_id = None

    def _finish_login(self, status, body):
        if status != 200:
            return status, body
        self.csrf = body.get("csrf")
        if body.get("user"):
            self.user_id = body["user"].get("id")
        return status, body

    def login(self, email, password):
        """Plain login (no MFA) — returns (status, body)."""
        data = json.dumps({"email": email, "password": password}).encode()
        req = urllib.request.Request(
            E1_DIRECT + "/api/v1/auth/login",
            data=data,
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        )
        try:
            with self.opener.open(req, timeout=TIMEOUT) as resp:
                return self._finish_login(resp.status, json.loads(resp.read() or b"{}"))
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except Exception:
                return e.code, {}

    def login_mfa(self, email, password, secret_b32):
        """Login for an enrolled user: password step, then the TOTP
        challenge. Returns (status, body) of the challenge step."""
        status, body = self.login(email, password)
        if status == 429:
            return status, body
        if not body.get("mfa_required"):
            return status, body
        data = json.dumps(
            {"challenge": body.get("challenge"), "code": totp_code(secret_b32)}
        ).encode()
        req = urllib.request.Request(
            E1_DIRECT + "/api/v1/auth/mfa/challenge",
            data=data,
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        )
        try:
            with self.opener.open(req, timeout=TIMEOUT) as resp:
                return self._finish_login(resp.status, json.loads(resp.read() or b"{}"))
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except Exception:
                return e.code, {}

    def _request(self, method, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        hdrs = {"User-Agent": USER_AGENT}
        if data is not None:
            hdrs["Content-Type"] = "application/json"
        if self.csrf:
            hdrs["X-CSRF-Token"] = self.csrf
        req = urllib.request.Request(
            E1_DIRECT + path, data=data, method=method, headers=hdrs
        )
        try:
            with self.opener.open(req, timeout=TIMEOUT) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except Exception:
                return e.code, {}

    def get(self, path):
        return self._request("GET", path)


def _cutoff_iso(hours):
    now = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours)
    return now.isoformat().replace("+00:00", "Z")


class B6MonitoringTests(unittest.TestCase):
    """Monitoring summary: roles, shape, and spot-checks vs live data."""

    admin = None
    it = None
    auditor = None
    emp = None
    summary = None

    @classmethod
    def setUpClass(cls):
        if not SCRATCH_OK:
            raise unittest.SkipTest(
                "refusing to run: set E1_B6_TEST_SCRATCH=1 and point "
                "E1_DIRECT_URL at a scratch server (never the live server)"
            )
        if E1_PG_DBNAME:
            if E1_PG_DBNAME in ("enterprise_one", "hrms"):
                raise unittest.SkipTest(
                    "refusing to run: E1_PG_DBNAME is a live database"
                )
        elif os.path.abspath(E1_DB_PATH) == os.path.abspath(LIVE_DB):
            raise unittest.SkipTest(
                "refusing to run: E1_DB_PATH is the live database"
            )
        _insert_user(ADMIN_EMAIL, "platform_admin", ADMIN_PASSWORD, ADMIN_TOTP_SECRET)
        _insert_user(IT_EMAIL, "it_support", IT_PASSWORD, IT_TOTP_SECRET)
        _insert_user(AUDITOR_EMAIL, "auditor", AUDITOR_PASSWORD, AUDITOR_TOTP_SECRET)
        _insert_user(EMP_EMAIL, "employee", EMP_PASSWORD)
        cls.admin = AuthedClient()
        status, body = cls.admin.login_mfa(ADMIN_EMAIL, ADMIN_PASSWORD, ADMIN_TOTP_SECRET)
        if status == 429:
            raise unittest.SkipTest("login rate-limited (429) — try again later")
        assert status == 200, "admin login failed: %s %s" % (status, body)
        cls.it = AuthedClient()
        status, body = cls.it.login_mfa(IT_EMAIL, IT_PASSWORD, IT_TOTP_SECRET)
        assert status == 200, "IT login failed: %s %s" % (status, body)
        cls.auditor = AuthedClient()
        status, body = cls.auditor.login_mfa(AUDITOR_EMAIL, AUDITOR_PASSWORD, AUDITOR_TOTP_SECRET)
        assert status == 200, "auditor login failed: %s %s" % (status, body)
        cls.emp = AuthedClient()
        status, body = cls.emp.login(EMP_EMAIL, EMP_PASSWORD)
        assert status == 200, "employee login failed: %s %s" % (status, body)
        status, body = cls.admin.get("/api/v1/monitoring/summary")
        assert status == 200, "summary fetch failed: %s %s" % (status, body)
        cls.summary = body

    @classmethod
    def tearDownClass(cls):
        for email in (ADMIN_EMAIL, IT_EMAIL, AUDITOR_EMAIL, EMP_EMAIL):
            try:
                _db_write("DELETE FROM users WHERE email=?", (email,))
            except Exception:
                pass

    def test_unauthenticated_401(self):
        anon = AuthedClient()
        status, body = anon.get("/api/v1/monitoring/summary")
        self.assertEqual(status, 401)

    def test_admin_summary_shape(self):
        d = self.summary
        for key in ("generated_at", "handler_ms", "portal", "signins",
                    "api_latency", "provisioning", "connectors", "cert",
                    "backups", "database", "devices", "remote_sessions",
                    "alerts", "no_data_source"):
            self.assertIn(key, d, "missing top-level key: %s" % key)
        # Portal: real listener on this scratch port, real uptime.
        port = int(E1_DIRECT.rsplit(":", 1)[-1])
        self.assertEqual(d["portal"]["listener"]["port"], port)
        self.assertEqual(d["portal"]["listener"]["host"], "127.0.0.1")
        self.assertGreaterEqual(d["portal"]["uptime_seconds"], 0)
        self.assertTrue(d["portal"]["db_backend"].startswith("postgres:"))
        self.assertEqual(d["portal"]["public_site"]["status"], "not_visible_from_server")
        # Alerts: destination deliberately unset (Manish's choice).
        self.assertEqual(d["alerts"]["destination"], "not_configured")
        # Latency: point measurements only — no invented percentile series.
        self.assertIsNone(d["api_latency"]["series"])
        # No-data-source list is honest, not empty.
        self.assertIsInstance(d["no_data_source"], list)
        self.assertGreaterEqual(len(d["no_data_source"]), 4)
        for item in d["no_data_source"]:
            self.assertIn("metric", item)
            self.assertIn("reason", item)

    def test_roles_it_auditor_ok_employee_403(self):
        status, _ = self.it.get("/api/v1/monitoring/summary")
        self.assertEqual(status, 200)
        status, _ = self.auditor.get("/api/v1/monitoring/summary")
        self.assertEqual(status, 200)
        status, body = self.emp.get("/api/v1/monitoring/summary")
        self.assertEqual(status, 403)
        self.assertIn("admin / IT / auditor only", body.get("error", ""))

    def test_signins_match_db(self):
        cut = _cutoff_iso(24)
        direct = {
            "success": _db_row(
                "SELECT COUNT(*) c FROM audit_events WHERE action='login' "
                "AND result='ok' AND event_time>=?", (cut,))["c"],
            "failed": _db_row(
                "SELECT COUNT(*) c FROM audit_events WHERE action='login_failed' "
                "AND event_time>=?", (cut,))["c"],
            "mfa_failed": _db_row(
                "SELECT COUNT(*) c FROM audit_events WHERE action='login_mfa_failed' "
                "AND event_time>=?", (cut,))["c"],
            "rate_limited": _db_row(
                "SELECT COUNT(*) c FROM audit_events WHERE action='login_failed' "
                "AND detail LIKE ? AND event_time>=?", ("rate_limited%", cut))["c"],
        }
        # Exact match: the only logins in this window are this suite's
        # own setUpClass logins, which happened before the summary fetch.
        self.assertEqual(self.summary["signins"]["window_24h"], direct)

    def test_cert_matches_openssl(self):
        cert = self.summary["cert"]
        self.assertIn(cert["status"], ("ok", "expiring_soon"))
        self.assertGreater(cert["days_left"], 0)
        r = subprocess.run(["openssl", "x509", "-in", CERT_PATH, "-noout",
                            "-enddate"], capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, "openssl could not read the cert")
        raw = r.stdout.strip().split("=", 1)[1]  # 'Feb 11 17:36:20 2027 GMT'
        exp = datetime.datetime.strptime(raw, "%b %d %H:%M:%S %Y %Z").replace(
            tzinfo=datetime.timezone.utc)
        # Same calendar date, days-left within one (floor vs rounding).
        self.assertEqual(cert["expires_at"][:10], exp.date().isoformat())
        computed_days = int((exp - datetime.datetime.now(datetime.timezone.utc)).total_seconds() // 86400)
        self.assertLessEqual(abs(cert["days_left"] - computed_days), 1)

    def test_backups_match_disk(self):
        b = self.summary["backups"]
        self.assertEqual(b["schedule"], "daily 03:30 CET")
        self.assertEqual(b["overdue"], (b["age_hours"] or 0) > 26)
        # Newest E1 artefact on disk, by mtime.
        names = [n for n in os.listdir(BACKUP_DIR)
                 if n.startswith("e1-pg-") or n.startswith("e1-")]
        self.assertTrue(names, "no E1 backup artefacts in %s" % BACKUP_DIR)
        newest = max(names, key=lambda n: os.path.getmtime(os.path.join(BACKUP_DIR, n)))
        self.assertIsNotNone(b["newest_artefact"])
        self.assertEqual(b["newest_artefact"]["name"], newest)
        mtime = os.path.getmtime(os.path.join(BACKUP_DIR, newest))
        computed_age = (time.time() - mtime) / 3600.0
        self.assertAlmostEqual(b["newest_artefact"]["age_hours"], computed_age, delta=0.2)

    def test_provisioning_matches_db(self):
        rows = _db_rows("SELECT status, COUNT(*) c FROM provisioning_jobs GROUP BY status")
        by_status = {r["status"]: r["c"] for r in rows}
        total = _db_row("SELECT COUNT(*) c FROM provisioning_jobs")["c"]
        pv = self.summary["provisioning"]
        self.assertEqual(pv["by_status"], by_status)
        self.assertEqual(pv["total"], total)
        self.assertEqual(pv["depth"],
                         by_status.get("provisioning", 0) + by_status.get("revocation_pending", 0))

    def test_devices_match_db(self):
        total = _db_row("SELECT COUNT(*) c FROM devices")["c"]
        online = _db_row("SELECT COUNT(*) c FROM devices WHERE online_status='online'")["c"]
        dv = self.summary["devices"]
        self.assertEqual(dv["total"], total)
        self.assertEqual(dv["online"], online)

    def test_handler_latency_present(self):
        self.assertIsInstance(self.summary["handler_ms"], (int, float))
        self.assertGreaterEqual(self.summary["handler_ms"], 0)
        db_ms = self.summary["api_latency"]["db_roundtrip_ms"]
        self.assertIsInstance(db_ms, (int, float))
        self.assertGreater(db_ms, 0)

    def test_no_secret_leak(self):
        blob = json.dumps(self.summary)
        for forbidden in ("password_hash", "totp_secret", "key_hash",
                          "PRIVATE KEY", "csrf", "bind_password"):
            self.assertNotIn(forbidden, blob)
