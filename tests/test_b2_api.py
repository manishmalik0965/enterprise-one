"""B2 API-completeness tests — SCRATCH ONLY (2026-11-15).

Covers the routes added/fixed by track B2 of the Enterprise One
completion job (AUDIT.md §7 items 10, 11, 14):

  1. Single-item GET/DELETE for helpdesk, incidents, knowledge,
     notifications, departments, workflows, backups (only PUT existed).
  2. GET/PUT/DELETE /api/v1/users/{id} (all 404 before), including the
     self-delete / last-platform-admin / self-role-change guards.
  3. GET/PUT /api/v1/network/keys/{id} (DELETE already worked).
  4. GET /api/v1/apps/{id}/assignments (POST was write-only).
  5. POST /users local-only creation (default; no AD attempt) and the
     create-then-login-then-delete round-trip via the API.
  6. GET /api/v1/ad/push-keys (list) + DELETE .../{id} (revoke),
     including proof the revoked key stops authenticating /ad/push.
  7. POST /api/v1/backups actually runs a backup (async, 202 +
     `running`, then `succeeded`/`failed` with a recovery point),
     including the 409 while one is running and the failure path.

Run ONLY against a scratch E1 booted from the source under test, with a
scratch DB copy (the CI gate boots exactly this — see ci-check.sh
step 3, and the B2 verification script for the full boot):

    E1_DIRECT_URL=http://127.0.0.1:18198 E1_PG_DBNAME=e1_b2_scratch \\
        E1_B2_TEST_SCRATCH=1 E1_B2_BACKUP_DIR=/tmp/e1-b2-scratch-backups \\
        python3 -m unittest discover -s tests -p 'test_b2_api.py' -v

The scratch server itself must be booted with the backup-stub env so
POST /backups never touches the real backup script (which hardcodes
the live trees and live databases):

    E1_BACKUP_SCRIPT=/tmp/e1-b2-scratch-backups/stub-backup.sh \\
    E1_BACKUP_DIR=/tmp/e1-b2-scratch-backups E1_BACKUP_USE_SUDO=0

The stub sleeps ~2 s, writes an e1-pg-<stamp>.dump marker into
E1_B2_BACKUP_DIR, and exits 0 — or exits 3 if the fail-flag file
$E1_B2_BACKUP_DIR/B2-FAIL exists. Backup tests SKIP (do not fail) when
E1_B2_BACKUP_DIR is unset.

SAFETY: the suite INSERTS clearly-marked test users into the scratch
DB and deletes them afterwards. It refuses to run unless
E1_B2_TEST_SCRATCH=1 is set AND the DB is not a live database name, so
a stray run can never touch the live user table. Test users are named
b2-test-<thing>-<random>@enterprise.local and can never collide with a
real account. The explicit-AD path (POST /users with create_ad: true)
is NOT covered here: its outcome depends on live DC password policy,
not on code behaviour — it is verified by hand in the B2 report
instead (same AD rejection as the audit, portal row rolled back).

LOGIN-ATTEMPT BUDGET: every login here uses the CORRECT password, so
no login-bucket attempt is consumed. A 429 on login still skips the
test instead of failing it.
"""

import base64
import hashlib
import hmac
import http.cookiejar
import json
import os
import random
import struct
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
SCRATCH_OK = os.environ.get("E1_B2_TEST_SCRATCH", "") == "1"
LIVE_DB = "/srv/clients/enterprise-one/data/enterprise-one.db"
# Scratch backup dir (test side): where the stub writes its marker.
# The server side reads the same dir via E1_BACKUP_DIR.
BACKUP_DIR = os.environ.get("E1_B2_BACKUP_DIR", "")
BACKUP_FAIL_FLAG = os.path.join(BACKUP_DIR, "B2-FAIL") if BACKUP_DIR else ""

TIMEOUT = 15
USER_AGENT = "EnterpriseOne-TestSuite/1.0 (B2 API completeness checks)"

_RUN = str(random.randint(100000, 999999))
ADMIN_EMAIL = "b2-test-admin-%s@enterprise.local" % _RUN
EMP_EMAIL = "b2-test-emp-%s@enterprise.local" % _RUN
EMP2_EMAIL = "b2-test-emp2-%s@enterprise.local" % _RUN
ADMIN_PASSWORD = "B2-Admin-Pass-%s!" % _RUN
EMP_PASSWORD = "B2-Emp-Pass-%s!" % _RUN
# Fixed TOTP secret for the scratch admin (inserted directly with
# mfa_enabled=1, so login takes the challenge path — proves the admin
# session works exactly like a real enrolled admin's).
ADMIN_TOTP_SECRET = "JBSWY3DPEHPK3PXP"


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
            "B2 scratch test (%s)" % role,
            role,
            "IT Platform",
            "dir-b2test-%s" % _RUN,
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

    def post(self, path, payload):
        return self._request("POST", path, payload)

    def put(self, path, payload):
        return self._request("PUT", path, payload)

    def delete(self, path):
        return self._request("DELETE", path)


def raw_post(path, payload, headers=None):
    """POST JSON without a session; returns (status, headers, body)."""
    data = json.dumps(payload).encode()
    hdrs = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(
        E1_DIRECT + path, data=data, method="POST", headers=hdrs
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.status, resp.headers, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read() or b"{}")
        except Exception:
            body = {}
        return e.code, e.headers, body


class B2ApiTests(unittest.TestCase):
    """B2 single-item routes + user CRUD + backup wiring (scratch only)."""

    admin = None
    emp = None
    emp2 = None

    @classmethod
    def setUpClass(cls):
        if not SCRATCH_OK:
            raise unittest.SkipTest(
                "refusing to run: set E1_B2_TEST_SCRATCH=1 and point "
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
        _insert_user(EMP_EMAIL, "employee", EMP_PASSWORD)
        _insert_user(EMP2_EMAIL, "employee", EMP_PASSWORD)
        cls.admin = AuthedClient()
        status, body = cls.admin.login_mfa(ADMIN_EMAIL, ADMIN_PASSWORD, ADMIN_TOTP_SECRET)
        if status == 429:
            raise unittest.SkipTest("login bucket exhausted (429) — re-run in 5 minutes")
        assert status == 200 and cls.admin.csrf, "admin MFA login failed: %s %s" % (status, body)
        cls.emp = AuthedClient()
        status, body = cls.emp.login(EMP_EMAIL, EMP_PASSWORD)
        if status == 429:
            raise unittest.SkipTest("login bucket exhausted (429) — re-run in 5 minutes")
        assert status == 200 and cls.emp.csrf, "employee login failed: %s %s" % (status, body)
        cls.emp2 = AuthedClient()
        status, body = cls.emp2.login(EMP2_EMAIL, EMP_PASSWORD)
        if status == 429:
            raise unittest.SkipTest("login bucket exhausted (429) — re-run in 5 minutes")
        assert status == 200 and cls.emp2.csrf, "second employee login failed: %s %s" % (status, body)

    @classmethod
    def tearDownClass(cls):
        # Sweep every B2 test row by its marker prefix, then the users.
        # The scratch DB is dropped by the harness afterwards, so a
        # leftover here is a test-hygiene signal, not live residue.
        for email in (ADMIN_EMAIL, EMP_EMAIL, EMP2_EMAIL):
            try:
                _db_write("DELETE FROM users WHERE email=?", (email,))
            except Exception:
                pass
        try:
            _db_write("DELETE FROM users WHERE email LIKE 'b2-test-%@enterprise.local'")
        except Exception:
            pass

    # -- helpers ---------------------------------------------------------
    def _poll_backup(self, job_id, timeout=60):
        """Poll GET /backups/{id} until terminal, or fail. Returns the row."""
        deadline = time.time() + timeout
        last = {}
        while time.time() < deadline:
            status, body = self.admin.get("/api/v1/backups/" + job_id)
            self.assertEqual(status, 200, "poll GET backup %s: %s %s" % (job_id, status, body))
            last = body.get("job") or {}
            if last.get("status") in ("succeeded", "failed"):
                return last
            time.sleep(1)
        self.fail("backup job %s did not finish in %ss (last: %s)" % (job_id, timeout, last))

    def _require_backup_env(self):
        if not BACKUP_DIR:
            self.skipTest("no E1_B2_BACKUP_DIR — boot the scratch server with the backup stub env")

    # -- item 1: ITSM single-item GET/DELETE -----------------------------
    def test_assignments_get(self):
        # Item 4 (kept alphabetical here): POST works, GET was 404.
        status, body = self.admin.post(
            "/api/v1/apps",
            {"name": "B2-TEST-APP", "launch_url": "https://example.invalid/b2-test",
             "sso_type": "oidc", "description": "b2 scratch test app"},
        )
        self.assertEqual(status, 200, "create app: %s %s" % (status, body))
        app_id = body["id"]
        try:
            status, body = self.admin.post(
                "/api/v1/apps/%s/assignments" % app_id, {"user_ids": [self.emp.user_id]}
            )
            self.assertEqual(status, 200, "assign: %s %s" % (status, body))
            status, body = self.admin.get("/api/v1/apps/%s/assignments" % app_id)
            self.assertEqual(status, 200, "GET assignments as admin: %s %s" % (status, body))
            got = {a["id"]: a for a in body.get("assignments", [])}
            self.assertIn(self.emp.user_id, got, "assigned employee missing: %s" % body)
            self.assertEqual(got[self.emp.user_id]["email"], EMP_EMAIL)
            self.assertIn("display_name", got[self.emp.user_id])
            # Assigned employee sees it; an unassigned employee gets 403.
            status, body = self.emp.get("/api/v1/apps/%s/assignments" % app_id)
            self.assertEqual(status, 200, "GET assignments as assignee: %s %s" % (status, body))
            status, body = self.emp2.get("/api/v1/apps/%s/assignments" % app_id)
            self.assertEqual(status, 403, "GET assignments as stranger must be 403, got %s %s" % (status, body))
            status, body = self.admin.get("/api/v1/apps/does-not-exist/assignments")
            self.assertEqual(status, 404, "GET assignments for fake app must be 404, got %s" % status)
        finally:
            self.admin.delete("/api/v1/apps/" + app_id)

    def test_backups_get_delete(self):
        # Item 1 (backups leg) + item 7 shape: POST runs the stub, then
        # GET reads the finished row and DELETE removes it.
        self._require_backup_env()
        status, body = self.admin.post(
            "/api/v1/backups", {"workload": "B2-TEST", "policy_name": "b2-daily"}
        )
        self.assertEqual(status, 202, "POST backup must be 202, got %s %s" % (status, body))
        self.assertEqual(body.get("status"), "running")
        job_id = body["id"]
        try:
            row = self._poll_backup(job_id)
            self.assertEqual(row.get("status"), "succeeded", "stub backup must succeed: %s" % row)
            status, body = self.admin.get("/api/v1/backups/" + job_id)
            self.assertEqual(status, 200, "GET backup: %s %s" % (status, body))
            self.assertEqual(body.get("job", {}).get("id"), job_id)
            self.assertTrue((body.get("job", {}).get("recovery_point") or "").startswith("e1-pg-"),
                            "recovery point must be the pg dump artefact: %s" % body)
            status, body = self.emp.get("/api/v1/backups/" + job_id)
            self.assertEqual(status, 403, "GET backup as employee must be 403, got %s" % status)
            status, body = self.admin.get("/api/v1/backups/does-not-exist")
            self.assertEqual(status, 404, "GET fake backup must be 404, got %s" % status)
            status, body = self.emp.delete("/api/v1/backups/" + job_id)
            self.assertEqual(status, 403, "DELETE backup as employee must be 403, got %s" % status)
            status, body = self.admin.delete("/api/v1/backups/" + job_id)
            self.assertEqual(status, 200, "DELETE backup: %s %s" % (status, body))
            status, body = self.admin.get("/api/v1/backups/" + job_id)
            self.assertEqual(status, 404, "GET after DELETE must be 404, got %s" % status)
            job_id = None
        finally:
            if job_id:
                self.admin.delete("/api/v1/backups/" + job_id)

    def test_backup_job_failure_then_success(self):
        # Item 7 failure path: stub exits 3 while the flag file exists.
        self._require_backup_env()
        with open(BACKUP_FAIL_FLAG, "w") as _f:
            _f.write("fail this run\n")
        try:
            status, body = self.admin.post(
                "/api/v1/backups", {"workload": "B2-TEST-FAIL", "policy_name": "b2-daily"}
            )
            self.assertEqual(status, 202, "POST backup (failing stub): %s %s" % (status, body))
            job_id = body["id"]
            try:
                row = self._poll_backup(job_id)
                self.assertEqual(row.get("status"), "failed", "failing stub must mark failed: %s" % row)
            finally:
                self.admin.delete("/api/v1/backups/" + job_id)
        finally:
            try:
                os.remove(BACKUP_FAIL_FLAG)
            except OSError:
                pass
        # ... and the next POST works again (no stuck `running` row).
        status, body = self.admin.post(
            "/api/v1/backups", {"workload": "B2-TEST-AFTER-FAIL", "policy_name": "b2-daily"}
        )
        self.assertEqual(status, 202, "POST after failure: %s %s" % (status, body))
        row = self._poll_backup(body["id"])
        self.assertEqual(row.get("status"), "succeeded", "post-failure backup must succeed: %s" % row)
        self.admin.delete("/api/v1/backups/" + body["id"])

    def test_backup_job_runs_and_409_while_running(self):
        # Item 7: 202 + running immediately, 409 for a second POST while
        # the first runs, then succeeded with a real marker artefact.
        self._require_backup_env()
        before = set(os.listdir(BACKUP_DIR))
        status, body = self.admin.post(
            "/api/v1/backups", {"workload": "B2-TEST-409", "policy_name": "b2-daily"}
        )
        self.assertEqual(status, 202, "first POST: %s %s" % (status, body))
        job_id = body["id"]
        try:
            status2, body2 = self.admin.post(
                "/api/v1/backups", {"workload": "B2-TEST-409-B", "policy_name": "b2-daily"}
            )
            self.assertEqual(status2, 409, "second POST while running must be 409, got %s %s" % (status2, body2))
            self.assertEqual(body2.get("id"), job_id)
            row = self._poll_backup(job_id)
            self.assertEqual(row.get("status"), "succeeded", "stub backup must succeed: %s" % row)
            # The stub really ran: a new marker artefact exists.
            after = set(os.listdir(BACKUP_DIR))
            new = [n for n in (after - before) if n.startswith("e1-pg-")]
            self.assertTrue(new, "stub must have written an e1-pg-*.dump marker: new=%s" % sorted(after - before))
            self.assertEqual(row.get("recovery_point"), sorted(new)[-1])
        finally:
            self.admin.delete("/api/v1/backups/" + job_id)

    def test_departments_get_delete(self):
        status, body = self.admin.post(
            "/api/v1/departments", {"name": "B2-TEST-DEPT", "head_name": "B2 Head"}
        )
        self.assertEqual(status, 201, "create department: %s %s" % (status, body))
        did = body["id"]
        try:
            status, body = self.emp.get("/api/v1/departments/" + did)
            self.assertEqual(status, 200, "GET department as employee: %s %s" % (status, body))
            self.assertEqual(body.get("department", {}).get("name"), "B2-TEST-DEPT")
            status, body = self.admin.get("/api/v1/departments/does-not-exist")
            self.assertEqual(status, 404, "GET fake department must be 404, got %s" % status)
            status, body = self.emp.delete("/api/v1/departments/" + did)
            self.assertEqual(status, 403, "DELETE department as employee must be 403, got %s" % status)
            status, body = self.admin.delete("/api/v1/departments/" + did)
            self.assertEqual(status, 200, "DELETE department: %s %s" % (status, body))
            status, body = self.admin.get("/api/v1/departments/" + did)
            self.assertEqual(status, 404, "GET after DELETE must be 404, got %s" % status)
            did = None
        finally:
            if did:
                self.admin.delete("/api/v1/departments/" + did)

    def test_helpdesk_get_delete(self):
        status, body = self.emp.post(
            "/api/v1/helpdesk",
            {"subject": "B2 test ticket", "description": "B2 scratch ticket body",
             "category": "general", "priority": "low"},
        )
        self.assertEqual(status, 201, "create ticket: %s %s" % (status, body))
        tid = body["id"]
        try:
            status, body = self.admin.get("/api/v1/helpdesk/" + tid)
            self.assertEqual(status, 200, "GET ticket as admin: %s %s" % (status, body))
            self.assertEqual(body.get("ticket", {}).get("subject"), "B2 test ticket")
            status, body = self.emp.get("/api/v1/helpdesk/" + tid)
            self.assertEqual(status, 200, "GET own ticket: %s %s" % (status, body))
            status, body = self.emp2.get("/api/v1/helpdesk/" + tid)
            self.assertEqual(status, 404, "GET another user's ticket must be 404, got %s %s" % (status, body))
            status, body = self.admin.get("/api/v1/helpdesk/does-not-exist")
            self.assertEqual(status, 404, "GET fake ticket must be 404, got %s" % status)
            status, body = self.emp.delete("/api/v1/helpdesk/" + tid)
            self.assertEqual(status, 403, "DELETE ticket as requester must be 403, got %s" % status)
            status, body = self.admin.delete("/api/v1/helpdesk/" + tid)
            self.assertEqual(status, 200, "DELETE ticket: %s %s" % (status, body))
            status, body = self.admin.get("/api/v1/helpdesk/" + tid)
            self.assertEqual(status, 404, "GET after DELETE must be 404, got %s" % status)
            tid = None
        finally:
            if tid:
                self.admin.delete("/api/v1/helpdesk/" + tid)

    def test_incidents_get_delete(self):
        status, body = self.admin.post(
            "/api/v1/incidents",
            {"title": "B2 test incident", "service": "B2", "priority": "low",
             "description": "B2 scratch incident"},
        )
        self.assertEqual(status, 201, "create incident: %s %s" % (status, body))
        iid = body["id"]
        try:
            status, body = self.emp.get("/api/v1/incidents/" + iid)
            self.assertEqual(status, 200, "GET incident as employee: %s %s" % (status, body))
            self.assertEqual(body.get("incident", {}).get("title"), "B2 test incident")
            status, body = self.emp.delete("/api/v1/incidents/" + iid)
            self.assertEqual(status, 403, "DELETE incident as employee must be 403, got %s" % status)
            status, body = self.admin.delete("/api/v1/incidents/" + iid)
            self.assertEqual(status, 200, "DELETE incident: %s %s" % (status, body))
            status, body = self.admin.get("/api/v1/incidents/" + iid)
            self.assertEqual(status, 404, "GET after DELETE must be 404, got %s" % status)
            iid = None
        finally:
            if iid:
                self.admin.delete("/api/v1/incidents/" + iid)

    def test_knowledge_get_delete(self):
        status, body = self.admin.post(
            "/api/v1/knowledge",
            {"title": "B2 test article", "slug": "b2-test-article-%s" % _RUN,
             "body": "B2 scratch article body, long enough to pass.",
             "visibility": "draft"},
        )
        self.assertEqual(status, 201, "create article: %s %s" % (status, body))
        kid = body["id"]
        try:
            status, body = self.emp.get("/api/v1/knowledge/" + kid)
            self.assertEqual(status, 404, "GET draft as employee must be 404, got %s" % status)
            status, body = self.admin.get("/api/v1/knowledge/" + kid)
            self.assertEqual(status, 200, "GET draft as admin: %s %s" % (status, body))
            status, body = self.admin.put("/api/v1/knowledge/" + kid, {"visibility": "published"})
            self.assertEqual(status, 200, "publish article: %s %s" % (status, body))
            status, body = self.emp.get("/api/v1/knowledge/" + kid)
            self.assertEqual(status, 200, "GET published as employee: %s %s" % (status, body))
            status, body = self.emp.delete("/api/v1/knowledge/" + kid)
            self.assertEqual(status, 403, "DELETE article as employee must be 403, got %s" % status)
            status, body = self.admin.delete("/api/v1/knowledge/" + kid)
            self.assertEqual(status, 200, "DELETE article: %s %s" % (status, body))
            status, body = self.admin.get("/api/v1/knowledge/" + kid)
            self.assertEqual(status, 404, "GET after DELETE must be 404, got %s" % status)
            kid = None
        finally:
            if kid:
                self.admin.delete("/api/v1/knowledge/" + kid)

    def test_network_keys_get_put(self):
        # Item 3: create returns the raw key once; GET/PUT never do.
        status, body = self.admin.post("/api/v1/network/keys", {"name": "B2-TEST-KEY"})
        self.assertEqual(status, 200, "create network key: %s %s" % (status, body))
        kid = body["id"]
        raw_key = body.get("key")
        self.assertTrue(raw_key, "create must return the raw key once")
        try:
            status, body = self.admin.get("/api/v1/network/keys/" + kid)
            self.assertEqual(status, 200, "GET key: %s %s" % (status, body))
            key = body.get("key") or {}
            self.assertEqual(key.get("name"), "B2-TEST-KEY")
            self.assertNotIn("key_hash", key, "GET must never return the key hash")
            self.assertNotIn("key", key, "GET must never return the key value")
            self.assertEqual(key.get("active"), 1)
            status, body = self.emp.get("/api/v1/network/keys/" + kid)
            self.assertEqual(status, 403, "GET key as employee must be 403, got %s" % status)
            status, body = self.admin.get("/api/v1/network/keys/does-not-exist")
            self.assertEqual(status, 404, "GET fake key must be 404, got %s" % status)
            status, body = self.admin.put("/api/v1/network/keys/" + kid, {"name": "B2-TEST-KEY-2"})
            self.assertEqual(status, 200, "PUT rename: %s %s" % (status, body))
            self.assertEqual(body.get("key", {}).get("name"), "B2-TEST-KEY-2")
            status, body = self.admin.put("/api/v1/network/keys/" + kid, {"active": False})
            self.assertEqual(status, 200, "PUT deactivate: %s %s" % (status, body))
            self.assertEqual(body.get("key", {}).get("active"), 0)
            status, body = self.admin.put("/api/v1/network/keys/" + kid, {"active": "yes"})
            self.assertEqual(status, 400, "PUT active=string must be 400, got %s" % status)
            status, body = self.emp.put("/api/v1/network/keys/" + kid, {"name": "x"})
            self.assertEqual(status, 403, "PUT key as employee must be 403, got %s" % status)
            # Revoke via the pre-existing DELETE; the row stays (active=0).
            status, body = self.admin.delete("/api/v1/network/keys/" + kid)
            self.assertEqual(status, 200, "DELETE (revoke) key: %s %s" % (status, body))
            status, body = self.admin.get("/api/v1/network/keys/" + kid)
            self.assertEqual(status, 200, "GET after revoke still returns the row: %s" % status)
            self.assertEqual(body.get("key", {}).get("active"), 0)
        finally:
            self.admin.delete("/api/v1/network/keys/" + kid)

    def test_notifications_get_delete(self):
        status, body = self.admin.post(
            "/api/v1/notifications",
            {"user_id": self.emp.user_id, "title": "B2 test note",
             "body": "B2 scratch notification", "category": "general"},
        )
        self.assertEqual(status, 201, "create notification: %s %s" % (status, body))
        nid = body["id"]
        try:
            status, body = self.emp.get("/api/v1/notifications/" + nid)
            self.assertEqual(status, 200, "GET own notification: %s %s" % (status, body))
            self.assertEqual(body.get("notification", {}).get("title"), "B2 test note")
            status, body = self.admin.get("/api/v1/notifications/" + nid)
            self.assertEqual(status, 404, "GET someone else's notification must be 404, got %s" % status)
            status, body = self.emp2.get("/api/v1/notifications/" + nid)
            self.assertEqual(status, 404, "GET another user's notification must be 404, got %s" % status)
            status, body = self.emp.delete("/api/v1/notifications/" + nid)
            self.assertEqual(status, 200, "DELETE own notification: %s %s" % (status, body))
            status, body = self.emp.get("/api/v1/notifications/" + nid)
            self.assertEqual(status, 404, "GET after DELETE must be 404, got %s" % status)
            nid = None
        finally:
            if nid:
                self.admin.delete("/api/v1/notifications/" + nid)
        # Admin override: platform_admin may delete a notification
        # addressed to someone else (cleanup); a non-owner may not.
        status, body = self.admin.post(
            "/api/v1/notifications",
            {"user_id": self.emp2.user_id, "title": "B2 test note 2",
             "body": "B2 scratch notification 2", "category": "general"},
        )
        self.assertEqual(status, 201, "create notification 2: %s %s" % (status, body))
        nid2 = body["id"]
        try:
            status, body = self.emp.delete("/api/v1/notifications/" + nid2)
            self.assertEqual(status, 404, "DELETE another user's notification must be 404, got %s" % status)
            status, body = self.admin.delete("/api/v1/notifications/" + nid2)
            self.assertEqual(status, 200, "DELETE as admin (override): %s %s" % (status, body))
            nid2 = None
        finally:
            if nid2:
                self.admin.delete("/api/v1/notifications/" + nid2)

    def test_push_keys_list_revoke(self):
        # Item 6: mint (POST, unchanged) -> list (no key values) ->
        # revoke -> the raw key stops authenticating /ad/push.
        status, body = self.admin.post("/api/v1/ad/push-keys", {"name": "B2-TEST-PUSH"})
        self.assertEqual(status, 200, "mint push key: %s %s" % (status, body))
        raw_key = body.get("key")
        self.assertTrue(raw_key, "mint must return the raw key once")
        try:
            status, body = self.admin.get("/api/v1/ad/push-keys")
            self.assertEqual(status, 200, "GET push-keys: %s %s" % (status, body))
            keys = body.get("keys", [])
            mine = [k for k in keys if k.get("name") == "B2-TEST-PUSH" and k.get("active") == 1]
            self.assertTrue(mine, "minted key missing from list: %s" % keys)
            kid = mine[0]["id"]
            self.assertNotIn("key_hash", mine[0], "list must never return the key hash")
            self.assertNotIn("key", mine[0], "list must never return the key value")
            self.assertNotIn(raw_key, json.dumps(body), "raw key value must not appear in the list body")
            status, body = self.emp.get("/api/v1/ad/push-keys")
            self.assertEqual(status, 403, "GET push-keys as employee must be 403, got %s" % status)
            status, body = self.emp.delete("/api/v1/ad/push-keys/" + kid)
            self.assertEqual(status, 403, "DELETE push-key as employee must be 403, got %s" % status)
            status, body = self.admin.delete("/api/v1/ad/push-keys/does-not-exist")
            self.assertEqual(status, 404, "DELETE fake push-key must be 404, got %s" % status)
            status, body = self.admin.delete("/api/v1/ad/push-keys/" + kid)
            self.assertEqual(status, 200, "DELETE (revoke) push-key: %s %s" % (status, body))
            status, body = self.admin.get("/api/v1/ad/push-keys")
            mine = [k for k in body.get("keys", []) if k.get("id") == kid]
            self.assertTrue(mine and mine[0].get("active") == 0, "revoked key must list as active=0: %s" % body)
            # The revoked key no longer authenticates the push endpoint.
            status, _h, _b = raw_post(
                "/api/v1/ad/push", {"users": [], "groups": []},
                headers={"X-AD-Push-Key": raw_key},
            )
            self.assertEqual(status, 403, "revoked push key must get 403 on /ad/push, got %s" % status)
        finally:
            # Belt and braces: leave no active B2 push key behind.
            try:
                _db_write("UPDATE ad_push_keys SET active=0 WHERE name=?", ("B2-TEST-PUSH",))
            except Exception:
                pass

    def test_users_create_local_only_roundtrip(self):
        # Item 5: create (default local-only) -> log in as the new user
        # -> PUT -> DELETE -> the user is gone (GET 404, login 401).
        email = "b2-test-roundtrip-%s@enterprise.local" % _RUN
        password = "B2-Roundtrip-Pass-%s!" % _RUN
        status, body = self.admin.post(
            "/api/v1/users",
            {"email": email, "password": password, "role": "employee",
             "display_name": "B2 Roundtrip", "department": "B2"},
        )
        self.assertEqual(status, 200, "local-only create: %s %s" % (status, body))
        self.assertEqual((body.get("ad") or {}).get("status"), "skipped",
                         "default create must skip AD: %s" % body)
        uid = body["id"]
        try:
            status, body = self.admin.get("/api/v1/users/" + uid)
            self.assertEqual(status, 200, "GET new user: %s %s" % (status, body))
            self.assertEqual(body.get("user", {}).get("email"), email)
            self.assertEqual(body.get("user", {}).get("status"), "active")
            # The new user can actually sign in (local path, no MFA).
            newbie = AuthedClient()
            status, body = newbie.login(email, password)
            if status == 429:
                self.skipTest("login bucket exhausted (429) — re-run in 5 minutes")
            self.assertEqual(status, 200, "login as new user: %s %s" % (status, body))
            self.assertTrue(newbie.csrf, "new-user login must return a csrf token")
            status, body = self.admin.put(
                "/api/v1/users/" + uid,
                {"display_name": "B2 Roundtrip Renamed", "department": "B2b"},
            )
            self.assertEqual(status, 200, "PUT new user: %s %s" % (status, body))
            self.assertEqual(body.get("user", {}).get("display_name"), "B2 Roundtrip Renamed")
            status, body = self.admin.delete("/api/v1/users/" + uid)
            self.assertEqual(status, 200, "DELETE new user: %s %s" % (status, body))
            status, body = self.admin.get("/api/v1/users/" + uid)
            self.assertEqual(status, 404, "GET after DELETE must be 404, got %s" % status)
            gone = AuthedClient()
            status, body = gone.login(email, password)
            self.assertEqual(status, 401, "login as deleted user must be 401, got %s %s" % (status, body))
            uid = None
        finally:
            if uid:
                self.admin.delete("/api/v1/users/" + uid)

    def test_users_guards(self):
        # Item 2 guards: self-delete / self-role-change / self-disable,
        # last-admin delete/demote, bad role, employee 403s, fake-id 404.
        # The last-admin checks run BEFORE the self checks in the code,
        # so a sole admin hitting them gets the last-admin error — the
        # test asserts the exact message in each situation.
        status, body = self.admin.get("/api/v1/users/does-not-exist")
        self.assertEqual(status, 404, "GET fake user must be 404, got %s" % status)
        status, body = self.emp.get("/api/v1/users/" + self.admin.user_id)
        self.assertEqual(status, 403, "GET user as employee must be 403, got %s" % status)
        # Other admins exist here, so the self errors fire, not last-admin.
        status, body = self.admin.put("/api/v1/users/" + self.admin.user_id, {"role": "employee"})
        self.assertEqual(status, 400, "changing own role must be 400, got %s %s" % (status, body))
        self.assertIn("your own role", body.get("error", ""))
        status, body = self.admin.put("/api/v1/users/" + self.admin.user_id, {"status": "disabled"})
        self.assertEqual(status, 400, "disabling own account must be 400, got %s %s" % (status, body))
        self.assertIn("your own account", body.get("error", ""))
        status, body = self.admin.delete("/api/v1/users/" + self.admin.user_id)
        self.assertEqual(status, 400, "deleting self must be 400, got %s %s" % (status, body))
        self.assertIn("your own account", body.get("error", ""))
        status, body = self.admin.put("/api/v1/users/" + self.emp.user_id, {"role": "superuser"})
        self.assertEqual(status, 400, "unknown role must be 400, got %s %s" % (status, body))
        status, body = self.admin.post(
            "/api/v1/users",
            {"email": "b2-test-badrole-%s@enterprise.local" % _RUN,
             "password": "B2-Badrole-Pass-%s!" % _RUN, "role": "superuser"},
        )
        self.assertEqual(status, 400, "create with unknown role must be 400, got %s" % status)
        # A second admin can be demoted and deleted while another admin
        # remains (the guards only bite on the LAST one).
        status, body = self.admin.post(
            "/api/v1/users",
            {"email": "b2-test-secondadmin-%s@enterprise.local" % _RUN,
             "password": "B2-Secondadmin-Pass-%s!" % _RUN, "role": "platform_admin",
             "display_name": "B2 Second Admin"},
        )
        self.assertEqual(status, 200, "create second admin: %s %s" % (status, body))
        second_id = body["id"]
        try:
            status, body = self.admin.put("/api/v1/users/" + second_id, {"role": "employee"})
            self.assertEqual(status, 200, "demote non-last admin: %s %s" % (status, body))
            status, body = self.admin.delete("/api/v1/users/" + second_id)
            self.assertEqual(status, 200, "delete non-last admin: %s %s" % (status, body))
            second_id = None
        finally:
            if second_id:
                self.admin.delete("/api/v1/users/" + second_id)
        # Last-admin guard: demote every OTHER platform_admin in the
        # scratch DB (restored in finally), leaving the B2 admin sole.
        admins = _db_rows("SELECT id, role FROM users WHERE role='platform_admin'")
        others = [a for a in admins if a["id"] != self.admin.user_id]
        self.assertTrue(others, "scratch DB should have other platform_admins to demote")
        try:
            for a in others:
                _db_write("UPDATE users SET role='employee' WHERE id=?", (a["id"],))
            status, body = self.admin.delete("/api/v1/users/" + self.admin.user_id)
            self.assertEqual(status, 400, "deleting the last platform admin must be 400, got %s %s" % (status, body))
            self.assertIn("last platform admin", body.get("error", ""))
            status, body = self.admin.put("/api/v1/users/" + self.admin.user_id, {"role": "employee"})
            self.assertEqual(status, 400, "demoting the last platform admin must be 400, got %s %s" % (status, body))
            self.assertIn("last platform admin", body.get("error", ""))
        finally:
            for a in others:
                _db_write("UPDATE users SET role='platform_admin' WHERE id=?", (a["id"],))
        # The other admins are back: verify the set is restored.
        admins_after = _db_rows("SELECT id FROM users WHERE role='platform_admin'")
        self.assertEqual(
            {a["id"] for a in admins_after}, {a["id"] for a in admins},
            "platform_admin set must be restored after the guard test",
        )

    def test_workflows_get_delete(self):
        status, body = self.admin.post(
            "/api/v1/workflows",
            {"name": "B2-TEST-WORKFLOW", "resource_type": "access-request",
             "stages": ["manager", "it"]},
        )
        self.assertEqual(status, 201, "create workflow: %s %s" % (status, body))
        wid = body["id"]
        try:
            status, body = self.emp.get("/api/v1/workflows/" + wid)
            self.assertEqual(status, 200, "GET workflow as employee: %s %s" % (status, body))
            self.assertEqual(body.get("workflow", {}).get("name"), "B2-TEST-WORKFLOW")
            status, body = self.emp.delete("/api/v1/workflows/" + wid)
            self.assertEqual(status, 403, "DELETE workflow as employee must be 403, got %s" % status)
            status, body = self.admin.delete("/api/v1/workflows/" + wid)
            self.assertEqual(status, 200, "DELETE workflow: %s %s" % (status, body))
            status, body = self.admin.get("/api/v1/workflows/" + wid)
            self.assertEqual(status, 404, "GET after DELETE must be 404, got %s" % status)
            wid = None
        finally:
            if wid:
                self.admin.delete("/api/v1/workflows/" + wid)


if __name__ == "__main__":
    unittest.main(verbosity=2)
