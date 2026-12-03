"""MFA enrolment-enforcement tests — SCRATCH ONLY (Track C, 2026-11-14).

Covers the login-page enrolment flow for privileged roles:

  1. An unenrolled platform_admin login returns mfa_enrol_required
     (NO session cookie) + an audit row, while an unenrolled employee
     still signs straight in.
  2. enrol-token returns the secret + otpauth:// URL; confirm-token
     rejects a wrong code (401), accepts the right code (200 + session),
     and the token is single-use (reuse -> 401).
  3. After enrolment the next login returns mfa_required; the challenge
     rejects a wrong code, accepts the right code, and is single-use.
  4. The session-based /enrol + /confirm still work (employee path).
  5. Disable (with a code) returns the privileged user to a plain login.
  6. enrol-token / confirm-token with a garbage token return 401, not 404.

Run ONLY against a scratch E1 booted from the source under test, with a
scratch DB copy (the CI gate does exactly this — see ci-check.sh step 3):

    E1_DIRECT_URL=http://127.0.0.1:18097 E1_DB_PATH=/tmp/e1-scratch.db \\
        E1_MFA_TEST_SCRATCH=1 python3 -m unittest discover -s tests -p 'test_mfa_enrol.py' -v

PostgreSQL (CI gate after the Layer 5 cutover) — same, but the scratch
database is PostgreSQL instead of a SQLite file:

    E1_DIRECT_URL=http://127.0.0.1:18097 E1_PG_DBNAME=e1_ci_scratch \\
        E1_MFA_TEST_SCRATCH=1 python3 -m unittest discover -s tests -p 'test_mfa_enrol.py' -v

SAFETY: the suite INSERTS clearly-marked test users into E1_DB_PATH and
deletes them afterwards. It refuses to run unless E1_MFA_TEST_SCRATCH=1
is set AND E1_DB_PATH is not the live database path, so a stray run can
never touch the live user table. Test users are named
mfa-test-<role>-<random>@enterprise.local and can never collide with a
real account.

LOGIN-ATTEMPT BUDGET: every login here uses the CORRECT password, so no
login-bucket attempt is consumed; wrong codes go to the MFA endpoints,
which do not touch the login limiter. A 429 on login still skips the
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
SCRATCH_OK = os.environ.get("E1_MFA_TEST_SCRATCH", "") == "1"
LIVE_DB = "/srv/clients/enterprise-one/data/enterprise-one.db"

TIMEOUT = 15
USER_AGENT = "EnterpriseOne-TestSuite/1.0 (MFA enrolment checks)"

_RUN = str(random.randint(100000, 999999))
PRIV_EMAIL = "mfa-test-priv-%s@enterprise.local" % _RUN
PRIV2_EMAIL = "mfa-test-priv2-%s@enterprise.local" % _RUN
EMP_EMAIL = "mfa-test-emp-%s@enterprise.local" % _RUN
PRIV_PASSWORD = "TestPriv-Pass-%s!" % _RUN
EMP_PASSWORD = "TestEmp-Pass-%s!" % _RUN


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


def wrong_code(secret_b32):
    """A 6-digit code that is certainly not valid right now (not the
    current, previous or next TOTP step)."""
    good = {totp_code(secret_b32, time.time() + d * 30) for d in (-1, 0, 1)}
    for cand in ("000000", "000001", "123456", "999999"):
        if cand not in good:
            return cand
    raise AssertionError("no safe wrong code")


def raw_post(path, payload, headers=None):
    """POST JSON; returns (status, headers, parsed_body). No cookies kept."""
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


def raw_get(path):
    req = urllib.request.Request(
        E1_DIRECT + path, method="GET", headers={"User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


class AuthedClient:
    """A cookie-keeping client for one signed-in session."""

    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )
        self.csrf = None

    def login_with_cookies(self, email, password):
        """Login through this client's opener so the session cookie lands
        in the jar; returns (status, body)."""
        data = json.dumps({"email": email, "password": password}).encode()
        req = urllib.request.Request(
            E1_DIRECT + "/api/v1/auth/login",
            data=data,
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        )
        try:
            with self.opener.open(req, timeout=TIMEOUT) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except Exception:
                return e.code, {}

    def post(self, path, payload):
        """Session POST with the CSRF token (as the SPA sends it)."""
        data = json.dumps(payload).encode()
        hdrs = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
        if self.csrf:
            hdrs["X-CSRF-Token"] = self.csrf
        req = urllib.request.Request(
            E1_DIRECT + path, data=data, method="POST", headers=hdrs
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
        req = urllib.request.Request(
            E1_DIRECT + path, method="GET", headers={"User-Agent": USER_AGENT}
        )
        try:
            with self.opener.open(req, timeout=TIMEOUT) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except Exception:
                return e.code, {}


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


def _db_row(sql, params=()):
    if E1_PG_DBNAME:
        if psycopg2 is None:
            raise unittest.SkipTest("psycopg2 not installed — cannot read PG scratch DB")
        conn = psycopg2.connect(dbname=E1_PG_DBNAME, **_pg_creds())
        try:
            cur = conn.cursor()
            cur.execute(_to_pg(sql), params)
            return cur.fetchone()
        finally:
            conn.close()
    import sqlite3

    con = sqlite3.connect("file:%s?mode=ro" % E1_DB_PATH, uri=True, timeout=30)
    try:
        return con.execute(sql, params).fetchone()
    finally:
        con.close()


def _insert_user(email, role, password):
    _db_write(
        "INSERT INTO users (id, email, display_name, role, department, "
        "directory_id, password_hash, mfa_enabled, status, created_at, "
        "auth_source) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            str(uuid.uuid4()),
            email,
            "MFA scratch test (%s)" % role,
            role,
            "IT Platform",
            "dir-mfatest-%s" % _RUN,
            hash_pw(password),
            0,
            "active",
            time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "local",
        ),
    )


class MfaEnrolTests(unittest.TestCase):
    """Login-page MFA enrolment for privileged roles (scratch only)."""

    @classmethod
    def setUpClass(cls):
        if not SCRATCH_OK:
            raise unittest.SkipTest(
                "refusing to run: set E1_MFA_TEST_SCRATCH=1 and point "
                "E1_DB_PATH at a scratch DB copy (never the live DB)"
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
        _insert_user(PRIV_EMAIL, "platform_admin", PRIV_PASSWORD)
        _insert_user(PRIV2_EMAIL, "platform_admin", PRIV_PASSWORD)
        _insert_user(EMP_EMAIL, "employee", EMP_PASSWORD)
        cls.priv_secret = None  # secret enrolled for PRIV_EMAIL in test_02

    @classmethod
    def tearDownClass(cls):
        for email in (PRIV_EMAIL, PRIV2_EMAIL, EMP_EMAIL):
            try:
                _db_write("DELETE FROM users WHERE email=?", (email,))
            except Exception:
                pass

    def test_01_privileged_unenrolled_login_requires_enrol(self):
        status, headers, body = raw_post(
            "/api/v1/auth/login",
            {"email": PRIV_EMAIL, "password": PRIV_PASSWORD},
        )
        if status == 429:
            self.skipTest("login bucket exhausted (429) — re-run in 5 minutes")
        self.assertEqual(status, 200, "login should succeed at the password step, got %s %s" % (status, body))
        self.assertTrue(body.get("mfa_enrol_required"), "expected mfa_enrol_required, got %s" % body)
        self.assertTrue(body.get("enrol_token"), "expected an enrol_token in %s" % body)
        self.assertIsNone(
            headers.get("Set-Cookie"),
            "unenrolled privileged login must NOT issue a session cookie",
        )
        # No session: /me without a cookie is 401.
        status_me, _, _ = raw_get("/api/v1/me")
        self.assertEqual(status_me, 401, "/me without a session must be 401, got %s" % status_me)
        # The gate is audited.
        row = _db_row(
            "SELECT action FROM audit_events WHERE action='login_mfa_enrol_required' "
            "AND actor_id IN (SELECT id FROM users WHERE email=?) "
            "ORDER BY id DESC LIMIT 1",
            (PRIV_EMAIL,),
        )
        self.assertIsNotNone(row, "no login_mfa_enrol_required audit row for %s" % PRIV_EMAIL)

    def test_02_enrol_via_token_wrong_then_right_single_use(self):
        _, _, login = raw_post(
            "/api/v1/auth/login",
            {"email": PRIV2_EMAIL, "password": PRIV_PASSWORD},
        )
        token = login.get("enrol_token")
        self.assertTrue(token, "expected enrol_token, got %s" % login)
        # Step 1: enrol-token returns the secret as text + otpauth URL.
        status, _, body = raw_post(
            "/api/v1/auth/mfa/enrol-token", {"enrol_token": token}
        )
        self.assertEqual(status, 200, "enrol-token failed: %s %s" % (status, body))
        secret = body.get("secret")
        self.assertTrue(secret, "enrol-token must return the secret, got %s" % body)
        self.assertTrue(
            (body.get("otpauth_url") or "").startswith("otpauth://totp/"),
            "enrol-token must return an otpauth:// URL, got %s" % body,
        )
        self.assertIn(secret, body.get("otpauth_url", ""))
        # Wrong code is rejected and the token survives for a retry.
        status, _, body = raw_post(
            "/api/v1/auth/mfa/confirm-token",
            {"enrol_token": token, "code": wrong_code(secret)},
        )
        self.assertEqual(status, 401, "wrong confirm code must be 401, got %s %s" % (status, body))
        # Right code signs the user in (session cookie issued).
        status, headers, body = raw_post(
            "/api/v1/auth/mfa/confirm-token",
            {"enrol_token": token, "code": totp_code(secret)},
        )
        self.assertEqual(status, 200, "right confirm code must be 200, got %s %s" % (status, body))
        self.assertTrue(body.get("ok"), "confirm-token must return ok, got %s" % body)
        self.assertIsNotNone(
            headers.get("Set-Cookie"),
            "successful confirm-token must issue a session cookie",
        )
        self.assertTrue(body.get("user", {}).get("mfa_enabled"), "user must be MFA-enabled after confirm, got %s" % body)
        MfaEnrolTests.priv_secret = secret
        # Single-use: the same token is dead now.
        status, _, body = raw_post(
            "/api/v1/auth/mfa/confirm-token",
            {"enrol_token": token, "code": totp_code(secret)},
        )
        self.assertEqual(status, 401, "reused enrol token must be 401, got %s %s" % (status, body))

    def test_03_enrolled_privileged_login_challenge(self):
        self.assertIsNotNone(
            MfaEnrolTests.priv_secret, "test_02 must enrol PRIV2 first"
        )
        secret = MfaEnrolTests.priv_secret
        _, _, login = raw_post(
            "/api/v1/auth/login",
            {"email": PRIV2_EMAIL, "password": PRIV_PASSWORD},
        )
        self.assertTrue(login.get("mfa_required"), "enrolled login must return mfa_required, got %s" % login)
        self.assertFalse(login.get("mfa_enrol_required"), "enrolled login must not ask to enrol again: %s" % login)
        chal = login.get("challenge")
        self.assertTrue(chal, "expected a challenge token, got %s" % login)
        # Wrong challenge code -> 401.
        status, _, body = raw_post(
            "/api/v1/auth/mfa/challenge", {"challenge": chal, "code": wrong_code(secret)}
        )
        self.assertEqual(status, 401, "wrong challenge code must be 401, got %s %s" % (status, body))
        # Right code -> 200 + session; token single-use.
        status, headers, body = raw_post(
            "/api/v1/auth/mfa/challenge",
            {"challenge": chal, "code": totp_code(secret)},
        )
        self.assertEqual(status, 200, "right challenge code must be 200, got %s %s" % (status, body))
        self.assertIsNotNone(headers.get("Set-Cookie"), "challenge success must issue a session")
        status, _, body = raw_post(
            "/api/v1/auth/mfa/challenge",
            {"challenge": chal, "code": totp_code(secret)},
        )
        self.assertEqual(status, 401, "reused challenge token must be 401, got %s %s" % (status, body))

    def test_04_employee_plain_login_unchanged(self):
        client = AuthedClient()
        status, body = client.login_with_cookies(EMP_EMAIL, EMP_PASSWORD)
        self.assertEqual(status, 200, "employee login failed: %s %s" % (status, body))
        self.assertFalse(body.get("mfa_required"), "employee must not be challenged: %s" % body)
        self.assertFalse(body.get("mfa_enrol_required"), "employee must not be asked to enrol: %s" % body)
        status, me = client.get("/api/v1/me")
        self.assertEqual(status, 200, "/me after employee login failed: %s %s" % (status, me))
        self.assertEqual(me.get("user", {}).get("email"), EMP_EMAIL)

    def test_05_session_enrol_still_works_for_employee(self):
        client = AuthedClient()
        status, body = client.login_with_cookies(EMP_EMAIL, EMP_PASSWORD)
        self.assertEqual(status, 200, "employee login failed: %s %s" % (status, body))
        client.csrf = body.get("csrf")
        status, body = client.post("/api/v1/auth/mfa/enrol", {})
        self.assertEqual(status, 200, "session enrol failed: %s %s" % (status, body))
        secret = body.get("secret")
        self.assertTrue(secret, "session enrol must return the secret: %s" % body)
        status, body = client.post(
            "/api/v1/auth/mfa/confirm", {"code": wrong_code(secret)}
        )
        self.assertEqual(status, 401, "wrong session-confirm code must be 401, got %s %s" % (status, body))
        status, body = client.post(
            "/api/v1/auth/mfa/confirm", {"code": totp_code(secret)}
        )
        self.assertEqual(status, 200, "right session-confirm code must be 200, got %s %s" % (status, body))
        # Now the employee login is challenged too (enrolled users of any role).
        _, _, login = raw_post(
            "/api/v1/auth/login", {"email": EMP_EMAIL, "password": EMP_PASSWORD}
        )
        self.assertTrue(login.get("mfa_required"), "enrolled employee must get mfa_required, got %s" % login)

    def test_06_disable_then_plain_login(self):
        client = AuthedClient()
        _, _, login = raw_post(
            "/api/v1/auth/login",
            {"email": PRIV2_EMAIL, "password": PRIV_PASSWORD},
        )
        self.assertTrue(login.get("mfa_required"), "expected mfa_required before disable, got %s" % login)
        status, headers, body = raw_post(
            "/api/v1/auth/mfa/challenge",
            {"challenge": login["challenge"], "code": totp_code(MfaEnrolTests.priv_secret)},
        )
        self.assertEqual(status, 200, "challenge before disable failed: %s %s" % (status, body))
        # Move the issued session cookie into the authed client.
        cookie = headers.get("Set-Cookie") or ""
        token = cookie.split(";")[0].split("=", 1)[1]
        jar_cookie = http.cookiejar.Cookie(
            version=0, name="e1_session", value=token, port=None, port_specified=False,
            domain="127.0.0.1", domain_specified=True, domain_initial_dot=False,
            path="/", path_specified=True, secure=False, expires=None,
            discard=True, comment=None, comment_url=None, rest={}, rfc2109=False,
        )
        client.jar.set_cookie(jar_cookie)
        client.csrf = body.get("csrf")
        status, body = client.post(
            "/api/v1/auth/mfa/disable", {"code": totp_code(MfaEnrolTests.priv_secret)}
        )
        self.assertEqual(status, 200, "disable failed: %s %s" % (status, body))
        self.assertFalse(body.get("mfa_enabled"), "disable must return mfa_enabled false: %s" % body)
        # Back to a plain login — but the role is enforced, so the gate
        # asks for enrolment again (no session, no dead end).
        status, headers, body = raw_post(
            "/api/v1/auth/login",
            {"email": PRIV2_EMAIL, "password": PRIV_PASSWORD},
        )
        self.assertEqual(status, 200, "login after disable failed: %s %s" % (status, body))
        self.assertTrue(
            body.get("mfa_enrol_required"),
            "unenrolled privileged user must be asked to enrol again, got %s" % body,
        )
        self.assertIsNone(headers.get("Set-Cookie"), "no session before enrolment")

    def test_07_token_endpoints_reject_garbage_with_401(self):
        for path, payload in (
            ("/api/v1/auth/mfa/enrol-token", {"enrol_token": "no-such-token"}),
            ("/api/v1/auth/mfa/confirm-token", {"enrol_token": "no-such-token", "code": "123456"}),
            ("/api/v1/auth/mfa/enrol-token", {}),
        ):
            status, _, body = raw_post(path, payload)
            self.assertEqual(
                status, 401, "%s with a bad token must be 401, got %s %s" % (path, status, body)
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
