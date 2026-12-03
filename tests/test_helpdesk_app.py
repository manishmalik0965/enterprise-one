"""IT Helpdesk app tests — SCRATCH ONLY (2026-11-17).

Covers the Helpdesk app Manish ordered (2026-11-17 ~03:43 IST, "also
create IT helpdesk"), built ON the ITSM ticket engine — same
helpdesk_tickets, queues and SLA, no separate store:

  1. Employee raise: POST /api/v1/helpdesk creates a ticket (status
     "new"); with no matching SLA policy the ticket honestly carries no
     due times (no policy is seeded anywhere).
  2. Employee scoping: an employee lists only their own tickets and a
     foreign ticket id is 404 (existence does not leak).
  3. Agent priority change (new in this build): PUT accepts a validated
     priority, persists it, audits "priority <old> -> <new>"; an invalid
     priority is 400; employees get 403.
  4. Agent status flow: new -> open -> in_progress -> resolved, first
     response stamped on the first move out of new/open; the employee
     sees every status change on their own ticket.
  5. Comments: public replies visible to the requester, internal notes
     hidden from them; employees may not post internal notes.
  6. App catalogue row: the "IT Helpdesk" app launches inside the
     portal (migration 0012), not at the old example.com placeholder.
  7. Auditor is read-only on ticket creation; employees may not read
     SLA policies (403), so the UI derives SLA state from ticket dues.

Run ONLY against a scratch E1 booted from the source under test, with
a scratch DB copy (same boot pattern as the I1/I2 suites):

    E1_DIRECT_URL=http://127.0.0.1:18097 E1_PG_DBNAME=e1_ci_scratch \
        E1_HD_TEST_SCRATCH=1 \
        python3 -m unittest discover -s tests -p 'test_helpdesk_app.py' -v

SAFETY: the suite INSERTS clearly-marked test users into the scratch
DB and deletes them afterwards. It refuses to run unless
E1_HD_TEST_SCRATCH=1 is set AND the DB is not a live database name, so
a stray run can never touch the live user table. Test users are named
hd-test-<thing>-<random>@enterprise.local and can never collide with a
real account.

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
SCRATCH_OK = os.environ.get("E1_HD_TEST_SCRATCH", "") == "1"
LIVE_DB = "/srv/clients/enterprise-one/data/enterprise-one.db"

TIMEOUT = 15
USER_AGENT = "EnterpriseOne-TestSuite/1.0 (IT Helpdesk app checks)"

_RUN = str(random.randint(100000, 999999))
ADMIN_EMAIL = "hd-test-admin-%s@enterprise.local" % _RUN
IT_EMAIL = "hd-test-it-%s@enterprise.local" % _RUN
EMP_EMAIL = "hd-test-emp-%s@enterprise.local" % _RUN
EMP2_EMAIL = "hd-test-emp2-%s@enterprise.local" % _RUN
AUD_EMAIL = "hd-test-aud-%s@enterprise.local" % _RUN
ADMIN_PASSWORD = "Hd-Test-2026-x7Q!"
IT_PASSWORD = "Hd-Test-2026-x7Q!"
EMP_PASSWORD = "Hd-Test-2026-x7Q!"
AUD_PASSWORD = "Hd-Test-2026-x7Q!"
# Fixed TOTP secrets for the scratch admin / IT user (inserted directly
# with mfa_enabled=1, so login takes the challenge path — proves the
# session works exactly like a real enrolled admin's).
ADMIN_TOTP_SECRET = "HD7QK2P5XJ3KQ7QZ2YVJ3KQ7QZ2YVJ3"
IT_TOTP_SECRET = "HD3QK2P5XJ3KQ7QZ2YVJ3KQ7QZ2YVJ3K"


def hash_pw(password):
    """Same format as app.py hash_pw (PBKDF2-SHA256, 200k iters, salt:hex)."""
    import secrets as _secrets

    salt_hex = _secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt_hex), 200000
    ).hex()
    return "%s:%s" % (salt_hex, h)


# Fixed TOTP secret for the scratch auditor (M6: auditors are now
# MFA-enforced — inserted enrolled, logs in via the TOTP challenge).
AUD_TOTP_SECRET = "HD7AK2P5XJ3KQ7QZ2YVJ3KQ7QZ2YVJ3"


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
            "HD scratch test (%s)" % role,
            role,
            "IT Platform",
            "dir-hdtest-%s" % _RUN,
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


class HelpdeskAppTests(unittest.TestCase):
    """IT Helpdesk app on the ITSM ticket engine."""

    admin = None
    it = None
    emp = None
    emp2 = None
    aud = None

    @classmethod
    def setUpClass(cls):
        if not SCRATCH_OK:
            raise unittest.SkipTest(
                "refusing to run: set E1_HD_TEST_SCRATCH=1 and point "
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
        _insert_user(EMP_EMAIL, "employee", EMP_PASSWORD)
        _insert_user(EMP2_EMAIL, "employee", EMP_PASSWORD)
        _insert_user(AUD_EMAIL, "auditor", AUD_PASSWORD, AUD_TOTP_SECRET)
        cls.admin = AuthedClient()
        status, body = cls.admin.login_mfa(ADMIN_EMAIL, ADMIN_PASSWORD, ADMIN_TOTP_SECRET)
        if status == 429:
            raise unittest.SkipTest("login bucket exhausted (429) — re-run in 5 minutes")
        assert status == 200 and cls.admin.csrf, "admin MFA login failed: %s %s" % (status, body)
        cls.it = AuthedClient()
        status, body = cls.it.login_mfa(IT_EMAIL, IT_PASSWORD, IT_TOTP_SECRET)
        if status == 429:
            raise unittest.SkipTest("login bucket exhausted (429) — re-run in 5 minutes")
        assert status == 200 and cls.it.csrf, "it MFA login failed: %s %s" % (status, body)
        for name, email, password in (
            ("emp", EMP_EMAIL, EMP_PASSWORD),
            ("emp2", EMP2_EMAIL, EMP_PASSWORD),
        ):
            client = AuthedClient()
            status, body = client.login(email, password)
            if status == 429:
                raise unittest.SkipTest("login bucket exhausted (429) — re-run in 5 minutes")
            assert status == 200 and client.csrf, "%s login failed: %s %s" % (name, status, body)
            setattr(cls, name, client)
        cls.aud = AuthedClient()
        status, body = cls.aud.login_mfa(AUD_EMAIL, AUD_PASSWORD,
                                         AUD_TOTP_SECRET)
        if status == 429:
            raise unittest.SkipTest("login bucket exhausted (429) — re-run in 5 minutes")
        assert status == 200 and cls.aud.csrf, "aud MFA login failed: %s %s" % (status, body)

    @classmethod
    def tearDownClass(cls):
        # Sweep test users. The scratch DB is dropped by the harness
        # afterwards, so a leftover here is a test-hygiene signal, not
        # live residue.
        for email in (ADMIN_EMAIL, IT_EMAIL, EMP_EMAIL, EMP2_EMAIL, AUD_EMAIL):
            try:
                _db_write("DELETE FROM users WHERE email=?", (email,))
            except Exception:
                pass
        try:
            _db_write("DELETE FROM users WHERE email LIKE 'hd-test-%@enterprise.local'")
        except Exception:
            pass

    # -- helpers ---------------------------------------------------------
    def setUp(self):
        self.created = []  # ticket ids for best-effort cleanup

    def tearDown(self):
        for rid in self.created:
            try:
                self.admin.delete("/api/v1/helpdesk/%s" % rid)
            except Exception:
                pass

    def _track(self, rid):
        self.created.append(rid)
        return rid

    def _create_ticket(self, client=None, subject="HD test ticket",
                       category="hd-test-category", priority="medium"):
        client = client or self.emp
        status, body = client.post(
            "/api/v1/helpdesk",
            {"subject": subject, "category": category,
             "priority": priority,
             "description": "HD scratch ticket body text"},
        )
        self.assertEqual(status, 201, "create ticket: %s %s" % (status, body))
        return self._track(body["id"])

    def _get_ticket(self, client, tid):
        status, body = client.get("/api/v1/helpdesk/%s" % tid)
        self.assertEqual(status, 200, "get ticket: %s %s" % (status, body))
        return body["ticket"]

    # -- tests -----------------------------------------------------------
    def test_employee_raise_honest_sla_state(self):
        """Raise works; with no matching SLA policy the ticket carries
        no due times (honest 'No SLA policy', never invented dues)."""
        status, policies = self.admin.get("/api/v1/sla/policies")
        self.assertEqual(status, 200, "sla policies: %s %s" % (status, policies))
        tid = self._create_ticket()
        t = self._get_ticket(self.emp, tid)
        self.assertEqual(t["status"], "new")
        self.assertEqual(t["priority"], "medium")
        self.assertTrue(t["ticket_key"].startswith("HD-"))
        if not policies.get("policies"):
            self.assertIsNone(t.get("sla_response_due"))
            self.assertIsNone(t.get("sla_resolution_due"))
        # Audit: the create is logged.
        row = _db_row(
            "SELECT * FROM audit_events WHERE action=? AND target_id=?",
            ("helpdesk_ticket_created", tid),
        )
        self.assertIsNotNone(row, "helpdesk_ticket_created audit row missing")

    def test_employee_scope_own_tickets_only(self):
        """Employees list only their own tickets; a foreign id is 404."""
        mine = self._create_ticket(subject="HD scope mine")
        theirs = self._create_ticket(client=self.emp2, subject="HD scope theirs")
        status, body = self.emp.get("/api/v1/helpdesk")
        self.assertEqual(status, 200, "emp list: %s %s" % (status, body))
        ids = [x["id"] for x in body.get("tickets", [])]
        self.assertIn(mine, ids)
        self.assertNotIn(theirs, ids)
        status, body = self.emp.get("/api/v1/helpdesk/%s" % theirs)
        self.assertEqual(status, 404, "foreign ticket must be 404: %s %s" % (status, body))

    def test_agent_priority_change(self):
        """PUT accepts a validated priority, persists it, audits it;
        invalid priority is 400; employees get 403."""
        tid = self._create_ticket(priority="medium")
        status, body = self.it.put(
            "/api/v1/helpdesk/%s" % tid, {"status": "new", "priority": "high"})
        self.assertEqual(status, 200, "priority change: %s %s" % (status, body))
        self.assertEqual(self._get_ticket(self.it, tid)["priority"], "high")
        row = _db_row(
            "SELECT * FROM audit_events WHERE action=? AND target_id=? "
            "ORDER BY event_time DESC",
            ("helpdesk_ticket_updated", tid),
        )
        self.assertIsNotNone(row, "helpdesk_ticket_updated audit row missing")
        self.assertIn("priority medium -> high", row.get("detail") or "")
        status, body = self.it.put(
            "/api/v1/helpdesk/%s" % tid, {"status": "new", "priority": "urgent"})
        self.assertEqual(status, 400, "invalid priority must be 400: %s %s" % (status, body))
        status, body = self.emp.put(
            "/api/v1/helpdesk/%s" % tid, {"status": "new", "priority": "low"})
        self.assertEqual(status, 403, "employee PUT must be 403: %s %s" % (status, body))
        # Priority survives the rejected attempts unchanged.
        self.assertEqual(self._get_ticket(self.it, tid)["priority"], "high")

    def test_agent_status_flow_reflects_for_employee(self):
        """new -> open -> in_progress -> resolved; the employee sees
        every status change on their own ticket."""
        tid = self._create_ticket()
        for nxt in ("open", "in_progress", "resolved"):
            status, body = self.it.put(
                "/api/v1/helpdesk/%s" % tid, {"status": nxt})
            self.assertEqual(status, 200, "to %s: %s %s" % (nxt, status, body))
            self.assertEqual(self._get_ticket(self.emp, tid)["status"], nxt)
        t = self._get_ticket(self.it, tid)
        self.assertIsNotNone(
            t.get("sla_first_response_at"),
            "first response must be stamped on the first move out of new",
        )

    def test_comments_public_vs_internal(self):
        """Public replies reach the requester; internal notes do not;
        employees may not post internal notes."""
        tid = self._create_ticket()
        status, body = self.emp.post(
            "/api/v1/helpdesk/%s/comments" % tid,
            {"body": "HD scratch: still broken for me", "visibility": "public"})
        self.assertEqual(status, 201, "emp comment: %s %s" % (status, body))
        status, body = self.it.post(
            "/api/v1/helpdesk/%s/comments" % tid,
            {"body": "HD scratch: internal work note", "visibility": "internal"})
        self.assertEqual(status, 201, "it internal comment: %s %s" % (status, body))
        status, body = self.emp.post(
            "/api/v1/helpdesk/%s/comments" % tid,
            {"body": "HD scratch: trying internal", "visibility": "internal"})
        self.assertEqual(status, 403, "emp internal comment must be 403: %s %s" % (status, body))
        status, body = self.emp.get("/api/v1/helpdesk/%s/comments" % tid)
        self.assertEqual(status, 200, "emp comments: %s %s" % (status, body))
        bodies = [c["body"] for c in body.get("comments", [])]
        self.assertIn("HD scratch: still broken for me", bodies)
        self.assertNotIn("HD scratch: internal work note", bodies)
        status, body = self.it.get("/api/v1/helpdesk/%s/comments" % tid)
        self.assertEqual(status, 200, "it comments: %s %s" % (status, body))
        bodies = [c["body"] for c in body.get("comments", [])]
        self.assertIn("HD scratch: internal work note", bodies)

    def test_app_row_points_in_portal(self):
        """The IT Helpdesk catalogue row launches inside the portal
        (migration 0012), not at the old example.com placeholder."""
        status, body = self.admin.get("/api/v1/apps")
        self.assertEqual(status, 200, "apps: %s %s" % (status, body))
        rows = [a for a in body.get("apps", []) if a.get("name") == "IT Helpdesk"]
        self.assertEqual(len(rows), 1, "exactly one IT Helpdesk app row expected")
        app = rows[0]
        self.assertEqual(
            app.get("launch_url"),
            "https://enterprise.knkptravels.com/?page=IT%20Helpdesk",
        )
        self.assertNotIn("example.com", app.get("launch_url") or "")
        self.assertEqual(app.get("sso_type"), "portal")
        self.assertEqual(app.get("status"), "active")

    def test_auditor_readonly_and_employee_sla_gate(self):
        """Auditor cannot raise tickets; employees cannot read SLA
        policies (403) — the UI derives SLA state from ticket dues."""
        status, body = self.aud.post(
            "/api/v1/helpdesk",
            {"subject": "HD audit attempt", "category": "general",
             "priority": "low", "description": "HD scratch auditor body"},
        )
        self.assertEqual(status, 403, "auditor create must be 403: %s %s" % (status, body))
        status, body = self.emp.get("/api/v1/sla/policies")
        self.assertEqual(status, 403, "employee sla policies must be 403: %s %s" % (status, body))


if __name__ == "__main__":
    unittest.main(verbosity=2)
