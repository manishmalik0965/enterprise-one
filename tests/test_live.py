"""Enterprise One + HRMS — live black-box test suite (Layer 14).

Tests the LIVE services over HTTP, the way a user hits them. Nothing here
imports app.py and nothing here touches the live database.

Run from /srv/clients/enterprise-one:
    python3 -m unittest discover -s tests -v

Environment (all optional):
    E1_BASE_URL   Enterprise One base URL.
                  Default: https://enterprise.knkptravels.com
    HRMS_BASE_URL HRMS base URL — the live HRMS surface served by E1 at
                  /hrms/ on the Contabo host (NOT the retired
                  hrms.blackgrass.xyz host).
                  Default: https://enterprise.knkptravels.com/hrms
    E1_TEST_EMAIL Fake email used for the wrong-password probe.
                  Default: test@example.com (must NOT be a real account)

LOGIN-ATTEMPT BUDGET — READ THIS:
    The live E1 login rate limiter keys one bucket PER CLIENT IP
    (Layer 10, shipped 2026-11-14; the old shared bucket is gone).
    This suite therefore still makes exactly TWO failed-login attempts
    against E1 per run (one wrong password, one missing-fields) and
    ZERO against HRMS: the E1 HRMS API proxy (/api/v1/hrms/*) requires
    an E1 session before any HRMS call, so even the HRMS login probe
    is session-gated and never reaches HRMS as a login attempt. Never
    add another login POST without counting it here first. If any login
    probe gets a 429, the test SKIPS (it does not fail and does not
    retry) and prints a note that the per-IP bucket was hit.

    Never sign in with a real credential in this suite. Authenticated
    flows (a signed-in /api/v1/me, profile updates, HRMS dashboard,
    payroll, SSO) cannot be tested without one and are intentionally
    skipped — see README.md.
"""

import json
import os
import unittest
import urllib.error
import urllib.request

E1_BASE = os.environ.get("E1_BASE_URL", "https://enterprise.knkptravels.com").rstrip("/")
HRMS_BASE = os.environ.get("HRMS_BASE_URL", "https://enterprise.knkptravels.com/hrms").rstrip("/")
# E1-native HRMS API proxy: /api/v1/hrms/* on the E1 app (same host).
# Every call here requires an E1 session first — the proxy answers 401
# ("not signed in") before HRMS ever sees the request.
HRMS_API_BASE = E1_BASE + "/api/v1/hrms"
TEST_EMAIL = os.environ.get("E1_TEST_EMAIL", "test@example.com")
WRONG_PASSWORD = "Wrong-Password-12345!"

TIMEOUT = 15  # seconds per request

# Cloudflare (fronting enterprise.knkptravels.com) rejects the default
# "Python-urllib/..." User-Agent with a 403 bot-check page, while curl and
# any named UA pass. Every request therefore carries this honest,
# suite-identifying UA; without it the HRMS tests 403 before reaching HRMS.
USER_AGENT = "EnterpriseOne-TestSuite/1.0 (black-box health checks)"

RATE_LIMIT_NOTE = (
    "SKIPPED: login endpoint returned 429 — the live per-IP login bucket "
    "(10 failed attempts / 5 min for this client IP) is exhausted. Wait "
    "5 minutes and re-run; this is a skip, not a failure, and the suite "
    "did not retry."
)


def http_get(base, path):
    """GET path; returns (status, content_type, body_bytes). Never raises
    for HTTP error statuses (only for connection-level failures)."""
    req = urllib.request.Request(
        base + path, method="GET", headers={"User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Redirect handler that does NOT follow redirects (urllib follows
    them by default); a redirect surfaces as an HTTPError carrying the
    status code and Location header. Verified live 2026-11-15: a GET of
    /hrms/dashboard through this opener raises HTTPError 302 with
    Location "/" instead of following it."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_get_no_redirect(base, path):
    """GET path without following redirects; returns (status, headers_dict,
    body_bytes). Header names are lower-cased (HTTP/2 delivers them that
    way; a plain dict lookup would otherwise miss "Location"). Used where
    the redirect itself is the assertion (the HRMS dashboard bounces
    unsigned users to the sign-in root)."""
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(
        base + path, method="GET", headers={"User-Agent": USER_AGENT}
    )
    try:
        with opener.open(req, timeout=TIMEOUT) as resp:
            return resp.status, _lower_headers(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, _lower_headers(e.headers), e.read()


def _lower_headers(headers):
    """Case-insensitive header access as a plain dict (HTTP/2 lower-cases
    header names, so dict(headers) would hide 'Location'/'Set-Cookie')."""
    return {k.lower(): v for k, v in headers.items()}


def http_post_json(base, path, payload):
    """POST a JSON body; returns (status, headers_dict, body_bytes)."""
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        base + path, data=data, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.status, _lower_headers(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, _lower_headers(e.headers), e.read()


def json_body(raw):
    try:
        return json.loads(raw.decode())
    except (ValueError, UnicodeDecodeError):
        return None


def check_login_status(testcase, status, expected, what):
    """A 429 from a login probe means this client IP's bucket is exhausted:
    skip loudly instead of failing or hammering. Anything else must
    match the expected status exactly."""
    if status == 429:
        raise unittest.SkipTest(RATE_LIMIT_NOTE)
    testcase.assertEqual(
        status, expected,
        "%s: expected HTTP %s, got HTTP %s" % (what, expected, status),
    )


class EnterpriseOneLiveTests(unittest.TestCase):
    """Public surface of Enterprise One (port 8095)."""

    def test_healthz_returns_200_ok_true(self):
        status, _ctype, body = http_get(E1_BASE, "/healthz")
        self.assertEqual(status, 200, "GET /healthz: expected 200, got %s" % status)
        data = json_body(body)
        self.assertIsInstance(data, dict, "GET /healthz: body is not JSON: %r" % body[:200])
        self.assertTrue(data.get("ok"), "GET /healthz: 'ok' is not true: %r" % data)
        self.assertEqual(data.get("service"), "enterprise-one")

    def test_login_page_returns_200(self):
        status, ctype, body = http_get(E1_BASE, "/login.html")
        self.assertEqual(status, 200, "GET /login.html: expected 200, got %s" % status)
        self.assertIn("text/html", ctype)
        self.assertIn(b"password", body.lower(),
                      "GET /login.html: page does not look like a login form")

    def test_spa_shell_returns_200(self):
        status, ctype, body = http_get(E1_BASE, "/")
        self.assertEqual(status, 200, "GET /: expected 200, got %s" % status)
        self.assertIn("text/html", ctype)
        self.assertTrue(len(body) > 100, "GET /: SPA shell is suspiciously small")

    def test_static_app_js_returns_200(self):
        status, ctype, body = http_get(E1_BASE, "/app.js")
        self.assertEqual(status, 200, "GET /app.js: expected 200, got %s" % status)
        self.assertIn("javascript", ctype, "GET /app.js: wrong content type %r" % ctype)
        self.assertTrue(len(body) > 1000, "GET /app.js: bundle is suspiciously small")

    def test_integrations_health_returns_200_without_signin(self):
        status, _ctype, body = http_get(E1_BASE, "/api/v1/integrations/health")
        self.assertEqual(status, 200,
                         "GET /api/v1/integrations/health: expected 200, got %s" % status)
        data = json_body(body)
        self.assertIsInstance(data, dict)
        self.assertIn("integrations", data)

    def test_sso_hrms_requires_signin(self):
        status, _ctype, body = http_get(E1_BASE, "/sso/hrms")
        self.assertEqual(status, 401, "GET /sso/hrms without session: expected 401, got %s" % status)
        data = json_body(body)
        self.assertIsNotNone(data)
        self.assertIn("error", data)

    def test_me_without_session_returns_401(self):
        status, _ctype, body = http_get(E1_BASE, "/api/v1/me")
        self.assertEqual(status, 401, "GET /api/v1/me without session: expected 401, got %s" % status)
        data = json_body(body)
        self.assertIsNotNone(data, "GET /api/v1/me: 401 body is not JSON")
        self.assertIn("error", data)

    def test_login_wrong_password_returns_401(self):
        # Failed-login attempt 1 of 2 against E1 per run. Fake email, wrong
        # password; must never succeed and must not create a session.
        status, headers, body = http_post_json(
            E1_BASE, "/api/v1/auth/login",
            {"email": TEST_EMAIL, "password": WRONG_PASSWORD},
        )
        check_login_status(self, status, 401, "POST /api/v1/auth/login (wrong password)")
        data = json_body(body)
        self.assertIsNotNone(data, "wrong-password login: body is not JSON")
        self.assertIn("error", data)
        self.assertNotIn("e1_session", headers.get("set-cookie", ""),
                         "wrong-password login must not set a session cookie")

    def test_login_missing_fields_returns_400(self):
        # Failed-login attempt 2 of 2 against E1 per run. The live handler
        # counts even a missing-fields POST against the per-IP bucket.
        status, _headers, body = http_post_json(E1_BASE, "/api/v1/auth/login", {})
        check_login_status(self, status, 400, "POST /api/v1/auth/login (missing fields)")
        data = json_body(body)
        self.assertIsNotNone(data, "missing-fields login: body is not JSON")
        self.assertIn("error", data)


class HrmsLiveTests(unittest.TestCase):
    """HRMS as served live on Contabo — the E1-native /hrms/ pages and the
    /api/v1/hrms/* API proxy on https://enterprise.knkptravels.com.

    There is no public HRMS root: GET /hrms/ is 404 (only real slugs such
    as /hrms/dashboard exist), and /hrms/app.js and /hrms/api/v1/* do not
    exist — the standalone HRMS (:8096) paths are NOT reachable under
    /hrms/. The four tests below therefore assert what the live surface
    actually serves: the dashboard bounce, the bridge script, and the
    session gate on the HRMS API proxy. This class makes ZERO login
    attempts against HRMS (the proxy requires an E1 session first)."""

    def test_hrms_dashboard_redirects_unsigned_users(self):
        # No session: the live HRMS dashboard bounces to the sign-in root.
        status, headers, _body = http_get_no_redirect(HRMS_BASE, "/dashboard")
        self.assertEqual(
            status, 302,
            "HRMS GET /hrms/dashboard without session: expected 302, got %s" % status)
        self.assertEqual(
            headers.get("location"), "/",
            "HRMS dashboard bounce: expected Location '/', got %r"
            % headers.get("location"))

    def test_hrms_static_bridge_js_returns_200(self):
        status, ctype, body = http_get(HRMS_BASE, "/bridge.js")
        self.assertEqual(status, 200, "HRMS GET /hrms/bridge.js: expected 200, got %s" % status)
        self.assertIn("javascript", ctype, "HRMS bridge.js: wrong content type %r" % ctype)
        self.assertTrue(len(body) > 1000, "HRMS bridge.js: bundle is suspiciously small")

    def test_hrms_me_without_session_returns_401(self):
        status, _ctype, body = http_get(HRMS_API_BASE, "/me")
        self.assertEqual(status, 401,
                         "HRMS GET /api/v1/hrms/me without session: expected 401, got %s" % status)
        data = json_body(body)
        self.assertIsNotNone(data, "HRMS /api/v1/hrms/me: 401 body is not JSON")
        self.assertIn("error", data)

    def test_hrms_login_requires_e1_session_returns_401(self):
        # The E1 HRMS API proxy requires an E1 session before ANY HRMS call,
        # so even the login probe is answered by the session gate (401 "not
        # signed in") and never reaches HRMS as a login attempt. The
        # standalone HRMS login itself (127.0.0.1:8096) is not publicly
        # reachable and is covered by direct checks, not this suite.
        status, headers, body = http_post_json(
            HRMS_API_BASE, "/auth/login",
            {"email": TEST_EMAIL, "password": WRONG_PASSWORD},
        )
        self.assertEqual(status, 401,
                         "HRMS POST /api/v1/hrms/auth/login without E1 session: "
                         "expected 401, got %s" % status)
        data = json_body(body)
        self.assertIsNotNone(data, "HRMS login gate: 401 body is not JSON")
        self.assertIn("error", data)
        self.assertNotIn("hrms_session", headers.get("set-cookie", ""),
                         "HRMS login gate must not set a session cookie")


if __name__ == "__main__":
    unittest.main(verbosity=2)
