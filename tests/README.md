# Enterprise One + HRMS — automated test suite (Layer 14)

First automated test suite for Enterprise One. Black-box: every test hits
the **live services over HTTP** (public URLs by default). Nothing imports
`app.py`, nothing touches the live database, nothing restarts a service.

## Run

From `/srv/clients/enterprise-one`:

```sh
python3 -m unittest discover -s tests -v
```

Python 3 stdlib only (`unittest` + `urllib`) — no new dependencies.

## Files

| File | What it is |
|---|---|
| `test_live.py` | The live suite: 13 tests over E1 + HRMS (see below). |
| `test_rate_limiter_fixed.py` | Tests for the **fixed** per-IP rate limiter — **enabled** (fix shipped 2026-11-14). Runs against the scratch server in CI only, never live. See its header. |
| `__init__.py` | Empty; makes `tests/` a package so `discover` imports cleanly. |

## What `test_live.py` covers (13 tests)

Enterprise One (`E1_BASE_URL`, default `https://enterprise.knkptravels.com`):

1. `test_healthz_returns_200_ok_true` — GET /healthz → 200, `{"ok": true, "service": "enterprise-one"}`.
2. `test_login_page_returns_200` — GET /login.html → 200, HTML, looks like a login form.
3. `test_spa_shell_returns_200` — GET / → 200, HTML.
4. `test_static_app_js_returns_200` — GET /app.js → 200, JavaScript.
5. `test_integrations_health_returns_200_without_signin` — GET /api/v1/integrations/health → 200, has `integrations`.
6. `test_sso_hrms_requires_signin` — GET /sso/hrms with no session → 401.
7. `test_me_without_session_returns_401` — GET /api/v1/me with no session → 401.
8. `test_login_wrong_password_returns_401` — POST /api/v1/auth/login with fake email `test@example.com` + wrong password → 401, no session cookie.
9. `test_login_missing_fields_returns_400` — POST /api/v1/auth/login with `{}` → 400.

HRMS (`HRMS_BASE_URL`, default `https://enterprise.knkptravels.com/hrms`) — the live HRMS surface served by E1 on Contabo (pages under `/hrms/`, API via `/api/v1/hrms/*`):

10. `test_hrms_dashboard_redirects_unsigned_users` — GET /hrms/dashboard with no session → 302 to `/` (no public HRMS root exists: GET /hrms/ is 404).
11. `test_hrms_static_bridge_js_returns_200` — GET /hrms/bridge.js → 200, JavaScript.
12. `test_hrms_me_without_session_returns_401` — GET /api/v1/hrms/me with no session → 401.
13. `test_hrms_login_requires_e1_session_returns_401` — POST /api/v1/hrms/auth/login with no E1 session → 401 from the session gate (never reaches HRMS as a login attempt).

## Login-attempt budget (important)

The live E1 login limiter keys one bucket **per client IP** (Layer 10, shipped 2026-11-14; the old shared bucket is gone). This suite therefore makes **exactly 2 failed-login attempts against E1 per run** (tests 8–9) and **0 against HRMS** (test 13 is answered by the E1 session gate, not by HRMS). The missing-fields POST counts — the live handler records even that against the per-IP bucket.

Rules for anyone extending this suite:

- Count every login POST. Stay under 5 failed E1 logins per run, and
  never run the suite twice within 5 minutes of a run that already made
  attempts (attempts accumulate in the same 5-minute window).
- If a login probe gets a 429, the test **skips** with a printed note
  ("per-IP login bucket … exhausted") — it does not fail and does not
  retry.
- **Never** sign in with a real credential here.

## What is NOT tested (needs a real credential)

- Any authenticated flow: signed-in `/api/v1/me`, profile/password
  changes, HRMS dashboard/employees, payroll, SSO token exchange.
- HRMS missing-fields login: HRMS returns 401 (not 400) for `{}` — the
  current build has no missing-field validation there, so it is
  intentionally unasserted rather than enshrined as a test.
- The standalone HRMS login itself (127.0.0.1:8096) is not publicly
  reachable, so this suite covers HRMS only through the live E1
  surface (`/hrms/` pages + `/api/v1/hrms/*` proxy).

## Environment overrides

- `E1_BASE_URL` — default `https://enterprise.knkptravels.com`
- `HRMS_BASE_URL` — default `https://enterprise.knkptravels.com/hrms`
- `E1_TEST_EMAIL` — fake email for the wrong-password probes (default `test@example.com`; must not be a real account)

## First live run

2026-11-13: 13 tests, all passing against the live services; rate-limiter
2/2 and MFA enrolment 7/7 passed against the scratch server in the same
CI run (`/tmp/e1-ci-root.log`). Re-run counts go in the Layer 14 handoff,
not here — this file documents the suite, not its history.

Note: the first run had all 4 HRMS tests failing with 403 —
Cloudflare fronting the HRMS host rejects the default
`Python-urllib/...` User-Agent. Fixed by sending
`EnterpriseOne-TestSuite/1.0` as the UA on every request (see
`test_live.py`); the re-run passed 13/13.
