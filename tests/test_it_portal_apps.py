"""IT portal tiles tests — SCRATCH ONLY (2026-11-18).

Covers the My Apps / sidebar change Manish ordered (2026-11-18 ~01:26 IST):
the six ITSM / knowledge pages become launchable tiles in My Apps, with
the sidebar glyph as the tile icon; the sidebar group ADMINISTRATION is
renamed "IT Server" and Knowledge Base moves into IT OPERATIONS.

  1. Unit: _app_visible_to (extracted from app.py by AST, like the
     2026-11-17 visibility test) returns the right boolean per role for
     each of the seven IT app names — mirroring eoNavVisible in
     static/app.js — with the AD Manager / Finance gates unchanged.
  2. Files: the served static/app.js has group "IT Server" (not
     "ADMINISTRATION"), Knowledge Base inside the IT OPERATIONS items
     right after SLA Policies, and hydrateAssignedApps prefers the row
     icon; migration 0014 exists and SEED_APPS holds the six new apps.
  3. Scratch server (real handlers, real DB): GET /api/v1/apps returns
     exactly the seven IT rows with the right launch_url / icon /
     description and no duplicates, per role; an employee launching
     Problem Management gets 403 while launching IT Support gets 200;
     POST create accepts/returns an icon and PUT updates it (the
     named-column INSERT/UPDATE — a positional INSERT would break once
     the icon column exists).

Run the unit + file checks in-process (no server, no DB):

    python3 -m unittest discover -s tests -p 'test_it_portal_apps.py' -v

Run the server checks ONLY against a scratch E1 booted from the source
under test, with a scratch DB copy (same boot pattern as the helpdesk
suite):

    E1_DIRECT_URL=http://127.0.0.1:18097 E1_PG_DBNAME=e1_ci_scratch \
        E1_IT_TILES_TEST_SCRATCH=1 \
        python3 -m unittest discover -s tests -p 'test_it_portal_apps.py' -v

SAFETY: the suite INSERTS clearly-marked test users into the scratch
DB and deletes them afterwards. It refuses to run the server checks
unless E1_IT_TILES_TEST_SCRATCH=1 is set AND the DB is not a live
database name, so a stray run can never touch the live user table.
Test users are named it-tiles-test-<thing>-<random>@enterprise.local
and can never collide with a real account.

LOGIN-ATTEMPT BUDGET: every login here uses the CORRECT password, so
no login-bucket attempt is consumed. A 429 on login still skips the
test instead of failing it.
"""

import ast
import base64
import hashlib
import hmac
import http.cookiejar
import json
import os
import random
import re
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

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(_HERE)
APP_PY = os.path.join(_REPO, "app.py")
APP_JS = os.path.join(_REPO, "static", "app.js")
MIGRATION = os.path.join(_REPO, "migrations", "0014_it_portal_apps.sql")

E1_DIRECT = os.environ.get("E1_DIRECT_URL", "http://127.0.0.1:8095").rstrip("/")
E1_DB_PATH = os.environ.get(
    "E1_DB_PATH", "/srv/clients/enterprise-one/data/enterprise-one.db"
)
E1_PG_DBNAME = os.environ.get("E1_PG_DBNAME", "")
SCRATCH_OK = os.environ.get("E1_IT_TILES_TEST_SCRATCH", "") == "1"
LIVE_DB = "/srv/clients/enterprise-one/data/enterprise-one.db"

TIMEOUT = 15
USER_AGENT = "EnterpriseOne-TestSuite/1.0 (IT portal tiles checks)"

_RUN = str(random.randint(100000, 999999))
ADMIN_EMAIL = "it-tiles-test-admin-%s@enterprise.local" % _RUN
IT_EMAIL = "it-tiles-test-it-%s@enterprise.local" % _RUN
AUD_EMAIL = "it-tiles-test-aud-%s@enterprise.local" % _RUN
MGR_EMAIL = "it-tiles-test-mgr-%s@enterprise.local" % _RUN
APP_EMAIL = "it-tiles-test-appr-%s@enterprise.local" % _RUN
EMP_EMAIL = "it-tiles-test-emp-%s@enterprise.local" % _RUN
PASSWORD = "It-Tiles-2026-x7Q!"
ADMIN_TOTP_SECRET = "IT7QK2P5XJ3KQ7QZ2YVJ3KQ7QZ2YVJ3"
IT_TOTP_SECRET = "IT3QK2P5XJ3KQ7QZ2YVJ3KQ7QZ2YVJ3K"
# Auditor + approver are MFA-enforced roles (MFA_ENFORCED_ROLES in
# app.py), so the scratch users for them are inserted enrolled and log
# in via the TOTP challenge — a plain login would return
# mfa_enrol_required instead of a session.
AUD_TOTP_SECRET = "IT7AK2P5XJ3KQ7QZ2YVJ3KQ7QZ2YVJ3"
APP_TOTP_SECRET = "IT5AK2P5XJ3KQ7QZ2YVJ3KQ7QZ2YVJ3"

# (name, icon, launch_url, description) — must match IT_PORTAL_APPS in
# app.py, SEED_APPS, and migration 0014 exactly.
IT_TILES = [
    ("IT Support", "◷", "https://enterprise.knkptravels.com/?page=IT%20Support",
     "Manage incidents, service requests and IT support operations."),
    ("Problem Management", "◇", "https://enterprise.knkptravels.com/?page=Problem%20Management",
     "Investigate the root cause of recurring incidents and track known errors."),
    ("Change Management", "⇄", "https://enterprise.knkptravels.com/?page=Change%20Management",
     "Plan, approve and implement changes with risk and backout plans."),
    ("Queues", "▤", "https://enterprise.knkptravels.com/?page=Queues",
     "Team queues for tickets and incidents: members, auto-assignment rules and escalation."),
    ("SLA Policies", "◷", "https://enterprise.knkptravels.com/?page=SLA%20Policies",
     "Response and resolution targets per queue, priority and category."),
    ("Knowledge Base", "▤", "https://enterprise.knkptravels.com/?page=Knowledge%20Base",
     "Find IT guides, troubleshooting articles and self-service help."),
]
# Expected visible IT tiles per role (eoNavVisible mirror). IT Helpdesk
# ("◷", "Tickets and support") is visible to every role.
EXPECTED_BY_ROLE = {
    "platform_admin": ["IT Support", "IT Helpdesk", "Problem Management",
                       "Change Management", "Queues", "SLA Policies", "Knowledge Base"],
    "it_support": ["IT Support", "IT Helpdesk", "Problem Management",
                   "Change Management", "Queues", "SLA Policies", "Knowledge Base"],
    "auditor": ["IT Support", "IT Helpdesk", "Queues", "SLA Policies", "Knowledge Base"],
    "manager": ["IT Support", "IT Helpdesk", "Problem Management",
                "Change Management", "SLA Policies", "Knowledge Base"],
    "approver": ["IT Support", "IT Helpdesk", "Knowledge Base"],
    "employee": ["IT Support", "IT Helpdesk", "Knowledge Base"],
    "remote_controller": ["IT Support", "IT Helpdesk", "Knowledge Base"],
}


def _load_visible_fn():
    """Extract _app_visible_to from app.py by AST and exec it with a
    stub finance_api mirroring the real fin_role_for (finance_api.py):
    platform_admin -> finance_admin, auditor -> finance_auditor, a
    fin_access grant -> the granted role, else None."""
    with open(APP_PY, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    func = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_app_visible_to":
            func = node
            break
    assert func is not None, "_app_visible_to not found in app.py"
    grants = {"u-grant": "finance_viewer", "u-itgrant": "finance_manager"}

    class FakeFinanceApi:
        @staticmethod
        def fin_role_for(user):
            if user["role"] == "platform_admin":
                return "finance_admin"
            if user["role"] == "auditor":
                return "finance_auditor"
            return grants.get(user["id"])

    ns = {"finance_api": FakeFinanceApi}
    exec(compile(ast.Module(body=[func], type_ignores=[]), APP_PY, "exec"), ns)
    return ns["_app_visible_to"]


class VisibilityUnitTests(unittest.TestCase):
    """_app_visible_to per role for the seven IT app names (no server)."""

    def test_it_tiles_per_role(self):
        visible = _load_visible_fn()
        it_names = [t[0] for t in IT_TILES] + ["IT Helpdesk"]
        for role, expected in EXPECTED_BY_ROLE.items():
            got = sorted(n for n in it_names
                         if visible({"id": "u-%s" % role, "role": role}, n))
            self.assertEqual(got, sorted(expected), "role %s" % role)

    def test_ad_manager_and_finance_gates_unchanged(self):
        visible = _load_visible_fn()
        u = lambda role, uid="u1": {"id": uid, "role": role}
        self.assertTrue(visible(u("platform_admin"), "AD Manager"))
        for role in ("it_support", "auditor", "manager", "approver", "employee"):
            self.assertFalse(visible(u(role), "AD Manager"), role)
        self.assertTrue(visible(u("platform_admin"), "Finance"))
        self.assertTrue(visible(u("auditor"), "Finance"))
        self.assertFalse(visible(u("employee"), "Finance"))
        self.assertFalse(visible(u("it_support"), "Finance"))
        self.assertTrue(visible(u("employee", "u-grant"), "Finance"))
        self.assertTrue(visible(u("it_support", "u-itgrant"), "Finance"))

    def test_unrelated_apps_stay_visible_to_all(self):
        visible = _load_visible_fn()
        for role in EXPECTED_BY_ROLE:
            for name in ("HRMS", "Company Mail", "Youtube"):
                self.assertTrue(
                    visible({"id": "u", "role": role}, name), "%s / %s" % (role, name))


class FileChecks(unittest.TestCase):
    """Sidebar + tile renderer + migration + seed (file reads only)."""

    def test_sidebar_renamed_and_kb_moved(self):
        with open(APP_JS, encoding="utf-8") as f:
            js = f.read()
        self.assertIn('{group:"IT Server"', js)
        self.assertNotIn('"ADMINISTRATION"', js)
        self.assertNotIn("group:\"ADMINISTRATION\"", js)
        # Knowledge Base sits in IT OPERATIONS right after SLA Policies.
        self.assertIn('["SLA Policies","◷"],["Knowledge Base","▤"]', js)
        # ... and no longer leads the (renamed) IT Server group.
        self.assertIn('{group:"IT Server",items:[["Applications"', js)
        # No other sidebar item renamed, removed or reordered: spot-check
        # the neighbours of the move in both groups.
        self.assertIn('["Queues","▤"],["SLA Policies","◷"],["Knowledge Base","▤"],["Remote Support","⌘"]', js)
        self.assertIn('["Applications","▦"],["Access Requests","⇧"],["User Management","♙"]', js)

    def test_tile_renderer_prefers_row_icon(self):
        with open(APP_JS, encoding="utf-8") as f:
            js = f.read()
        self.assertIn("const _logo=x.icon?eoEsc(x.icon):(x.logo_url?", js)
        # The rest of the tile markup is untouched: same card, same
        # kpi-icon slot, same heading / description / Launch button.
        self.assertIn("'<div class=\"card app-card\" style=\"box-shadow:none\"><div class=\"kpi-icon\">'+_logo+'</div><h3 style=\"font-size:13px;margin:12px 0 4px\">'", js)
        self.assertIn("data-action=\"launch\"", js)

    def test_migration_0014(self):
        self.assertTrue(os.path.isfile(MIGRATION), "migration 0014 missing")
        with open(MIGRATION, encoding="utf-8") as f:
            sql = f.read()
        self.assertIn("ALTER TABLE apps ADD COLUMN icon TEXT;", sql)
        for name, icon, url, desc in IT_TILES:
            self.assertIn("'%s'" % name, sql)
            self.assertIn("'%s'" % url, sql)
            self.assertIn("'%s'" % desc, sql)
            self.assertIn("'%s'" % icon, sql)
            self.assertIn("WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='%s')" % name, sql)
        self.assertIn("UPDATE apps SET icon='◷' WHERE name='IT Helpdesk'", sql)

    def test_seed_apps_hold_the_six_tiles(self):
        with open(APP_PY, encoding="utf-8") as f:
            src = f.read()
        for name, icon, url, desc in IT_TILES:
            self.assertIn('("%s", "portal", "%s", "%s", "active"' % (name, url, desc), src)
        # The seed INSERT is named-column (positional would break once
        # the icon column exists) and carries the icon.
        self.assertIn("INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon)", src)
        self.assertIn("for name, sso, url, desc, status, icon in SEED_APPS:", src)

    def test_post_put_use_named_columns_with_icon(self):
        with open(APP_PY, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, logo_url, icon)", src)
        self.assertIn("UPDATE apps SET name=?, sso_type=?, launch_url=?, description=?, status=?, logo_url=?, icon=? WHERE id=?", src)
        self.assertNotIn('q("INSERT INTO apps VALUES (', src)


# --------------------------------------------------------------------------
# Scratch-server checks (copied pattern from tests/test_helpdesk_app.py).
# --------------------------------------------------------------------------

def hash_pw(password):
    import secrets as _secrets

    salt_hex = _secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt_hex), 200000
    ).hex()
    return "%s:%s" % (salt_hex, h)


def totp_code(secret_b32, when=None):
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
            "IT-tiles scratch test (%s)" % role,
            role,
            "IT Platform",
            "dir-ittiles-%s" % _RUN,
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


def _get_raw(path):
    req = urllib.request.Request(
        E1_DIRECT + path, method="GET", headers={"User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


class ITPortalAppTests(unittest.TestCase):
    """IT portal tiles against the real handlers on a scratch server."""

    @classmethod
    def setUpClass(cls):
        if not SCRATCH_OK:
            raise unittest.SkipTest(
                "refusing to run: set E1_IT_TILES_TEST_SCRATCH=1 and point "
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
        _insert_user(ADMIN_EMAIL, "platform_admin", PASSWORD, ADMIN_TOTP_SECRET)
        _insert_user(IT_EMAIL, "it_support", PASSWORD, IT_TOTP_SECRET)
        _insert_user(AUD_EMAIL, "auditor", PASSWORD, AUD_TOTP_SECRET)
        _insert_user(MGR_EMAIL, "manager", PASSWORD)
        _insert_user(APP_EMAIL, "approver", PASSWORD, APP_TOTP_SECRET)
        _insert_user(EMP_EMAIL, "employee", PASSWORD)
        cls.admin = AuthedClient()
        status, body = cls.admin.login_mfa(ADMIN_EMAIL, PASSWORD, ADMIN_TOTP_SECRET)
        if status == 429:
            raise unittest.SkipTest("login bucket exhausted (429) — re-run in 5 minutes")
        assert status == 200 and cls.admin.csrf, "admin MFA login failed: %s %s" % (status, body)
        cls.it = AuthedClient()
        status, body = cls.it.login_mfa(IT_EMAIL, PASSWORD, IT_TOTP_SECRET)
        if status == 429:
            raise unittest.SkipTest("login bucket exhausted (429) — re-run in 5 minutes")
        assert status == 200 and cls.it.csrf, "it MFA login failed: %s %s" % (status, body)
        for name, email in (
            ("mgr", MGR_EMAIL),
            ("emp", EMP_EMAIL),
        ):
            client = AuthedClient()
            status, body = client.login(email, PASSWORD)
            if status == 429:
                raise unittest.SkipTest("login bucket exhausted (429) — re-run in 5 minutes")
            assert status == 200 and client.csrf, "%s login failed: %s %s" % (name, status, body)
            setattr(cls, name, client)
        for name, email, secret in (
            ("aud", AUD_EMAIL, AUD_TOTP_SECRET),
            ("appr", APP_EMAIL, APP_TOTP_SECRET),
        ):
            client = AuthedClient()
            status, body = client.login_mfa(email, PASSWORD, secret)
            if status == 429:
                raise unittest.SkipTest("login bucket exhausted (429) — re-run in 5 minutes")
            assert status == 200 and client.csrf, "%s MFA login failed: %s %s" % (name, status, body)
            setattr(cls, name, client)

    @classmethod
    def tearDownClass(cls):
        for email in (ADMIN_EMAIL, IT_EMAIL, AUD_EMAIL, MGR_EMAIL, APP_EMAIL, EMP_EMAIL):
            try:
                _db_write("DELETE FROM users WHERE email=?", (email,))
            except Exception:
                pass
        try:
            _db_write("DELETE FROM users WHERE email LIKE 'it-tiles-test-%@enterprise.local'")
            _db_write("DELETE FROM apps WHERE name=?", ("IT Tiles Scratch App",))
        except Exception:
            pass

    def _apps_by_name(self, client):
        status, body = client.get("/api/v1/apps")
        self.assertEqual(status, 200, "apps list: %s %s" % (status, body))
        return {a["name"]: a for a in body.get("apps", [])}

    def test_seven_it_rows_exact_per_admin(self):
        apps = self._apps_by_name(self.admin)
        for name, icon, url, desc in IT_TILES:
            self.assertIn(name, apps, "missing tile %s" % name)
            row = apps[name]
            self.assertEqual(row.get("icon"), icon, name)
            self.assertEqual(row.get("launch_url"), url, name)
            self.assertEqual(row.get("description"), desc, name)
            self.assertEqual(row.get("sso_type"), "portal", name)
            self.assertEqual(row.get("status"), "active", name)
        hd = apps.get("IT Helpdesk")
        self.assertIsNotNone(hd, "IT Helpdesk row missing")
        self.assertEqual(hd.get("icon"), "◷")
        self.assertEqual(hd.get("launch_url"), "https://enterprise.knkptravels.com/?page=IT%20Helpdesk")
        self.assertEqual(hd.get("description"), "Tickets and support")
        # No duplicates, in the DB as well as in the listing.
        for name, _icon, _url, _desc in IT_TILES:
            rows = _db_rows("SELECT id FROM apps WHERE name=?", (name,))
            self.assertEqual(len(rows), 1, "duplicate %s rows: %d" % (name, len(rows)))
        rows = _db_rows("SELECT id FROM apps WHERE name=?", ("IT Helpdesk",))
        self.assertEqual(len(rows), 1, "duplicate IT Helpdesk rows: %d" % len(rows))

    def test_listing_matches_role_matrix(self):
        for client_name, role in (
            ("admin", "platform_admin"), ("it", "it_support"),
            ("aud", "auditor"), ("mgr", "manager"),
            ("appr", "approver"), ("emp", "employee"),
        ):
            apps = self._apps_by_name(getattr(self, client_name))
            it_names = [n for n in apps
                        if n in [t[0] for t in IT_TILES] or n == "IT Helpdesk"]
            self.assertEqual(sorted(it_names), sorted(EXPECTED_BY_ROLE[role]),
                             "role %s sees %s" % (role, it_names))

    def test_launch_gate_follows_visibility(self):
        apps = self._apps_by_name(self.admin)
        pm_id = apps["Problem Management"]["id"]
        status, body = self.emp.post("/api/v1/apps/%s/launch" % pm_id, {})
        self.assertEqual(status, 403, "employee launching Problem Management must be 403: %s %s" % (status, body))
        status, body = self.mgr.post("/api/v1/apps/%s/launch" % pm_id, {})
        self.assertEqual(status, 200, "manager launching Problem Management must be 200: %s %s" % (status, body))
        its_id = apps["IT Support"]["id"]
        status, body = self.emp.post("/api/v1/apps/%s/launch" % its_id, {})
        self.assertEqual(status, 200, "employee launching IT Support must be 200: %s %s" % (status, body))
        self.assertEqual(body.get("launch_url"), "https://enterprise.knkptravels.com/?page=IT%20Support")
        q_id = apps["Queues"]["id"]
        status, body = self.mgr.post("/api/v1/apps/%s/launch" % q_id, {})
        self.assertEqual(status, 403, "manager launching Queues must be 403: %s %s" % (status, body))
        status, body = self.aud.post("/api/v1/apps/%s/launch" % q_id, {})
        self.assertEqual(status, 200, "auditor launching Queues must be 200: %s %s" % (status, body))

    def test_create_and_update_carry_icon(self):
        status, body = self.admin.post("/api/v1/apps", {
            "name": "IT Tiles Scratch App", "sso_type": "portal",
            "launch_url": "https://enterprise.knkptravels.com/?page=IT%20Support",
            "description": "scratch test app", "icon": "◇", "logo_url": "",
        })
        self.assertEqual(status, 200, "create with icon: %s %s" % (status, body))
        aid = body["id"]
        try:
            status, body = self.admin.get("/api/v1/apps/%s" % aid)
            self.assertEqual(status, 200, "get created app: %s %s" % (status, body))
            self.assertEqual(body["app"].get("icon"), "◇")
            status, body = self.admin.put("/api/v1/apps/%s" % aid, {"icon": "▤"})
            self.assertEqual(status, 200, "PUT icon: %s %s" % (status, body))
            status, body = self.admin.get("/api/v1/apps/%s" % aid)
            self.assertEqual(body["app"].get("icon"), "▤")
            self.assertEqual(body["app"].get("launch_url"),
                             "https://enterprise.knkptravels.com/?page=IT%20Support")
        finally:
            self.admin.delete("/api/v1/apps/%s" % aid)

    def test_served_app_js_has_new_sidebar(self):
        status, text = _get_raw("/app.js")
        self.assertEqual(status, 200, "served /app.js: %s" % status)
        self.assertIn('{group:"IT Server"', text)
        self.assertNotIn('"ADMINISTRATION"', text)
        self.assertIn('["SLA Policies","◷"],["Knowledge Base","▤"]', text)
        self.assertIn("const _logo=x.icon?eoEsc(x.icon):(x.logo_url?", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
