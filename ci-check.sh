#!/bin/bash
# CI check — Enterprise One / HRMS (same script, one copy per repo).
# Runs on every change, on Contabo or locally. Exits non-zero on failure.
#   ./ci-check.sh
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_DIR"
echo "== CI check: $REPO_DIR =="

echo "== 1. byte-compile all Python files =="
# -exec ... + handles any number of files, no word-splitting hazards.
# NOTE: `find` exits 1 when it hits an unreadable dir (e.g. root-owned
# ./backups/) — the `|| true` guards keep that from failing the CI gate;
# the unreadable dir holds backup tarballs, never source. stderr is
# silenced for the same reason. py_compile itself still fails loudly.
if [ -n "$(find . -path ./.git -prune -o -path ./backups -prune -o -type f -name '*.py' -print 2>/dev/null | head -1)" ]; then
  (find . -path ./.git -prune -o -path ./backups -prune -o -type f -name '*.py' -print0 2>/dev/null || true) | xargs -0 python3 -m py_compile
  PY_COUNT="$((find . -path ./.git -prune -o -path ./backups -prune -o -type f -name '*.py' -print 2>/dev/null || true) | wc -l)"
  echo "py_compile: OK ($PY_COUNT files)"
else
  echo "no .py files found — nothing to compile"
fi

echo "== 2. login.html inline-script parse check (2026-11-14 lesson) =="
# On 2026-11-14 a one-character typo in an inline <script> (includes('\'))
# killed the whole login script: no handler attached, form did a native GET
# reload, no login POST, no audit rows. node --check catches this.
if [ -f static/login.html ]; then
  if command -v node >/dev/null 2>&1; then
    TMPDIR_CI="$(mktemp -d)"
    trap 'rm -rf "$TMPDIR_CI"' EXIT
    python3 - "$TMPDIR_CI" static/login.html <<'PYEOF'
import re, sys
outdir, path = sys.argv[1], sys.argv[2]
html = open(path, encoding="utf-8").read()
# Inline scripts only (no src=); external files are covered by py_compile/node separately.
blocks = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, re.S | re.I)
for i, code in enumerate(blocks):
    if code.strip():
        open(f"{outdir}/inline-{i}.js", "w", encoding="utf-8").write(code)
print(f"found {len([b for b in blocks if b.strip()])} non-empty inline script block(s)")
PYEOF
    shopt -s nullglob
    FOUND=0
    for f in "$TMPDIR_CI"/inline-*.js; do
      FOUND=1
      node --check "$f" || { echo "FAIL: $f does not parse (see node error above)"; exit 1; }
    done
    shopt -u nullglob
    if [ "$FOUND" -eq 1 ]; then
      echo "login.html inline scripts: parse OK"
    else
      echo "login.html: no inline scripts found — nothing to parse-check"
    fi
    # Layer 9: the login scripts are external files now (login.js,
    # login-theme.js), so also parse-check every .js under static/.
    # node --check only parses (never executes), so browser globals are fine.
    JS_BAD=0
    for _js in $(find static -name '*.js' -type f 2>/dev/null); do
      node --check "$_js" || { echo "FAIL: $_js does not parse (see node error above)"; JS_BAD=1; }
    done
    [ "$JS_BAD" -eq 0 ] || exit 1
    echo "static .js files: parse OK"
    trap - EXIT
    rm -rf "$TMPDIR_CI"
  else
    echo "node not found — login.html parse check SKIPPED"
  fi
else
  echo "static/login.html not present — parse check SKIPPED"
fi

echo "== 2b. I7 file checks (no server needed) =="
# Phase 3 §5 follow-up template/JS checks (tests/test_i7_phase3_followups.py,
# TestI7Files only): logo self-hosted, no hardcoded date/fiction, chart
# hooks present, delete-button wiring, mobile spacing. Pure file reads —
# safe anywhere, no login attempts, no DB. The API half of the same file
# skips without E1_I7_TEST_SCRATCH=1, so running the TestI7Files class
# here runs exactly the file checks.
if [ -f tests/test_i7_phase3_followups.py ]; then
  python3 -m unittest tests.test_i7_phase3_followups.TestI7Files -v || {
    echo "FAIL: I7 file checks failed" >&2
    exit 1
  }
else
  echo "tests/test_i7_phase3_followups.py not present — I7 file checks SKIPPED"
fi
# I7 bridge harness (tests/harness_bridge.js): executes bridge.js in Node
# with a stub DOM + the real dashboard payload and asserts the generated
# chart markup (light + dark themes). No server, no network.
if [ -f tests/harness_bridge.js ] && command -v node >/dev/null 2>&1; then
  node tests/harness_bridge.js light || { echo "FAIL: bridge harness (light)" >&2; exit 1; }
  node tests/harness_bridge.js dark || { echo "FAIL: bridge harness (dark)" >&2; exit 1; }
else
  echo "bridge harness not present or node missing — SKIPPED"
fi

echo "== 3. test suite =="
if [ -d tests ]; then
  if [ -n "$(find tests \( -name 'test_*.py' -o -name '*_test.py' \) -print | head -1)" ]; then
    # Rate-limiter tests are behaviour tests: they must run against the
    # code being deployed, on a scratch server from THIS source — never
    # against the live server (which still runs the previous release and
    # would fail them, and filling live buckets is not a CI side effect).
    # Boot a scratch E1 on PostgreSQL (scratch port 18097, scratch PG
    # database e1_ci_scratch): from the live PG database when it already
    # holds data, else migrated from a snapshot of the live SQLite file
    # (pre-cutover) — then run the rate-limiter + MFA enrolment +
    # Finance API tests against it and drop it. The remaining tests are
    # live smoke tests (endpoints up, login page, 401s) and run against
    # live as before.
    # Scratch log/pid use mktemp (not fixed /tmp paths — the old fixed
    # paths broke ubuntu CI runs after a root CI run, 2026-11-14).
    if [ -f tests/test_rate_limiter_fixed.py ]; then
      _PG_CREDS="/srv/clients/enterprise-one/.pg-credentials"
      _SCRATCH_PG_DB="e1_ci_scratch"
      _SCRATCH_PORT=18097
      if [ ! -f "$_PG_CREDS" ]; then
        echo "no PG credentials file ($_PG_CREDS) — scratch-server tests SKIPPED (not the app host)"
      elif ! sudo -u postgres psql -tAc "SELECT 1" >/dev/null 2>&1; then
        echo "cannot administer PostgreSQL as this user — scratch-server tests SKIPPED (run CI as root; deploy.sh does)"
      else
        _SCRATCH_LOG="$(mktemp /tmp/e1-ci-scratch-XXXXXX.log)"
        _SCRATCH_PID="$(mktemp /tmp/e1-ci-scratch-XXXXXX.pid)"
        _cleanup_scratch() {
          kill "$(cat "$_SCRATCH_PID")" 2>/dev/null || true
          sudo -u postgres dropdb --if-exists "$_SCRATCH_PG_DB" >/dev/null 2>&1 || true
          echo "scratch log kept at $_SCRATCH_LOG"
          rm -f "$_SCRATCH_PID"
        }
        # --- build the scratch PG database ---
        sudo -u postgres dropdb --if-exists "$_SCRATCH_PG_DB" >/dev/null 2>&1
        _LIVE_PG_TABLES="$(sudo -u postgres psql -d enterprise_one -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'" 2>/dev/null || echo "?")"
        _SCRATCH_READY=1
        if [ "$_LIVE_PG_TABLES" != "?" ] && [ "$_LIVE_PG_TABLES" != "0" ]; then
          echo "scratch PG: copying live PG enterprise_one ($_LIVE_PG_TABLES tables) via pg_dump/pg_restore"
          _DUMP_TMP="$(mktemp /tmp/e1-ci-dump-XXXXXX.dump)"
          # pg_dump and pg_restore run as postgres and must open this file
          # themselves; the mktemp file belongs to the CI user, so hand it
          # over (mode stays 600 — the dump holds live user data). Without
          # this, pg_dump fails "Permission denied" (found by the first
          # post-cutover CI run, 2026-11-15: the pg_dump path had never
          # run against a populated live PG before).
          sudo chown postgres:postgres "$_DUMP_TMP"
          sudo -u postgres createdb -O e1_app "$_SCRATCH_PG_DB"
          sudo -u postgres pg_dump -Fc -d enterprise_one -f "$_DUMP_TMP"
          _RESTORE_LOG="$(mktemp /tmp/e1-ci-restore-XXXXXX.log)"
          sudo -u postgres pg_restore -d "$_SCRATCH_PG_DB" "$_DUMP_TMP" >"$_RESTORE_LOG" 2>&1 || echo "pg_restore reported warnings — verifying counts instead"
          _LIVE_USERS="$(sudo -u postgres psql -d enterprise_one -tAc 'SELECT COUNT(*) FROM users' 2>/dev/null)"
          _SCRATCH_USERS="$(sudo -u postgres psql -d "$_SCRATCH_PG_DB" -tAc 'SELECT COUNT(*) FROM users' 2>/dev/null)"
          # The dump file was chowned to postgres:postgres above so
          # pg_dump could write it — only root can remove it now
          # (plain rm fails "Operation not permitted" and, under
          # set -e, aborts CI right after pg_restore).
          sudo rm -f "$_DUMP_TMP" "$_RESTORE_LOG"
          if [ "$_LIVE_USERS" != "$_SCRATCH_USERS" ]; then
            echo "FAIL: scratch PG user count ($_SCRATCH_USERS) != live ($_LIVE_USERS)" >&2
            _cleanup_scratch; exit 1
          fi
        else
          _LIVE_DB="/srv/clients/enterprise-one/data/enterprise-one.db"
          if [ ! -f "$_LIVE_DB" ]; then
            echo "neither live PG nor live SQLite present — scratch-server tests SKIPPED"
            _SCRATCH_READY=0
          else
            echo "scratch PG: migrating live SQLite snapshot to $_SCRATCH_PG_DB"
            _SNAP_DB="$(mktemp /tmp/e1-ci-snap-XXXXXX.db)"
            python3 - "$_SNAP_DB" "$_LIVE_DB" <<'PYEOF'
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[2]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[1])
src.backup(dst); dst.close(); src.close()
PYEOF
            python3 pg_migrate.py --sqlite "$_SNAP_DB" --pg-dbname "$_SCRATCH_PG_DB" --drop || {
              echo "FAIL: SQLite -> PG scratch migration failed" >&2
              rm -f "$_SNAP_DB"; _cleanup_scratch; exit 1; }
            rm -f "$_SNAP_DB"
          fi
        fi
        if [ "$_SCRATCH_READY" = "1" ]; then
          # Pending migrations (if any) apply to the scratch DB, so the
          # tests run against exactly what would deploy.
          python3 migrate.py --backend postgres --pg-dbname "$_SCRATCH_PG_DB" || {
            echo "FAIL: migrate.py (postgres) on scratch DB" >&2
            _cleanup_scratch; exit 1; }
          (E1_DB_BACKEND=postgres E1_PG_DBNAME="$_SCRATCH_PG_DB" python3 app.py --host 127.0.0.1 --port "$_SCRATCH_PORT" > "$_SCRATCH_LOG" 2>&1 & echo $! > "$_SCRATCH_PID")
          _UP=0
          for _i in $(seq 1 15); do
            if [ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$_SCRATCH_PORT/healthz")" = "200" ]; then _UP=1; break; fi
            sleep 1
          done
          if [ "$_UP" -ne 1 ]; then
            echo "FAIL: scratch E1 (PG) did not come up (see $_SCRATCH_LOG)" >&2
            cat "$_SCRATCH_LOG" >&2 || true
            _cleanup_scratch; exit 1
          fi
          if python3 -m pytest --version >/dev/null 2>&1; then
            E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" python3 -m pytest tests/test_rate_limiter_fixed.py -q || {
              echo "FAIL: rate-limiter tests against scratch server (PG)" >&2
              _cleanup_scratch; exit 1; }
          else
            E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" python3 -m unittest discover -s tests -p 'test_rate_limiter_fixed.py' -v || {
              echo "FAIL: rate-limiter tests against scratch server (PG)" >&2
              _cleanup_scratch; exit 1; }
          fi
          # MFA enrolment tests (Track C, 2026-11-14): same scratch server +
          # scratch PG DB. They insert clearly-marked test users into the
          # scratch DB only (the suite refuses to run without
          # E1_MFA_TEST_SCRATCH=1 and never touches a live DB name).
          if [ -f tests/test_mfa_enrol.py ]; then
            if python3 -m pytest --version >/dev/null 2>&1; then
              E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" E1_MFA_TEST_SCRATCH=1 python3 -m pytest tests/test_mfa_enrol.py -q || {
                echo "FAIL: MFA enrolment tests against scratch server (PG)" >&2
                _cleanup_scratch; exit 1; }
            else
              E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" E1_MFA_TEST_SCRATCH=1 python3 -m unittest discover -s tests -p 'test_mfa_enrol.py' -v || {
                echo "FAIL: MFA enrolment tests against scratch server (PG)" >&2
                _cleanup_scratch; exit 1; }
            fi
            echo "MFA enrolment tests (scratch server, PG): PASS"
          fi
          # I2 queues tests (2026-11-15): same scratch server +
          # scratch PG DB. They insert clearly-marked test users into
          # the scratch DB only (the suite refuses to run without
          # E1_I2_TEST_SCRATCH=1 and never touches a live DB name).
          if [ -f tests/test_i2_queues.py ]; then
            if python3 -m pytest --version >/dev/null 2>&1; then
              E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" E1_I2_TEST_SCRATCH=1 python3 -m pytest tests/test_i2_queues.py -q || {
                echo "FAIL: I2 queues tests against scratch server (PG)" >&2
                _cleanup_scratch; exit 1; }
            else
              E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" E1_I2_TEST_SCRATCH=1 python3 -m unittest discover -s tests -p 'test_i2_queues.py' -v || {
                echo "FAIL: I2 queues tests against scratch server (PG)" >&2
                _cleanup_scratch; exit 1; }
            fi
            echo "I2 queues tests (scratch server, PG): PASS"
          fi
          # Finance API tests (feature/finance-app, 2026-11-16): same
          # scratch server + scratch PG DB. They insert clearly-marked
          # test users into the scratch DB only (the suite refuses to
          # run without E1_FINANCE_TEST_SCRATCH=1 and never touches a
          # live DB name) and wipe the fin_* tables in setUpClass.
          if [ -f tests/test_finance.py ]; then
            if python3 -m pytest --version >/dev/null 2>&1; then
              E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" E1_FINANCE_TEST_SCRATCH=1 python3 -m pytest tests/test_finance.py -q || {
                echo "FAIL: Finance API tests against scratch server (PG)" >&2
                _cleanup_scratch; exit 1; }
            else
              E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" E1_FINANCE_TEST_SCRATCH=1 python3 -m unittest discover -s tests -p 'test_finance.py' -v || {
                echo "FAIL: Finance API tests against scratch server (PG)" >&2
                _cleanup_scratch; exit 1; }
            fi
            echo "Finance API tests (scratch server, PG): PASS"
          fi
          # OIDC tests (k1-oidc, 2026-11-17): same scratch server +
          # scratch PG DB. Unit tests (PKCE/state/claims/JWKS) run
          # in-process; the server tests hit the real OIDC endpoints
          # (config, login redirect, callback rejection paths) and
          # the claim-mapping matrix against ad_ensure_portal_user
          # on the scratch DB only (the suite refuses to run without
          # E1_OIDC_TEST_SCRATCH=1 and never touches a live DB name).
          if [ -f tests/test_oidc.py ]; then
            if python3 -m pytest --version >/dev/null 2>&1; then
              E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" E1_OIDC_TEST_SCRATCH=1 python3 -m pytest tests/test_oidc.py -q || {
                echo "FAIL: OIDC tests against scratch server (PG)" >&2
                _cleanup_scratch; exit 1; }
            else
              E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" E1_OIDC_TEST_SCRATCH=1 python3 -m unittest discover -s tests -p 'test_oidc.py' -v || {
                echo "FAIL: OIDC tests against scratch server (PG)" >&2
                _cleanup_scratch; exit 1; }
            fi
            echo "OIDC tests (scratch server, PG): PASS"
          fi
          # IT Helpdesk app tests (2026-11-17): same scratch server +
          # scratch PG DB. They insert clearly-marked test users into
          # the scratch DB only (the suite refuses to run without
          # E1_HD_TEST_SCRATCH=1 and never touches a live DB name).
          if [ -f tests/test_helpdesk_app.py ]; then
            if python3 -m pytest --version >/dev/null 2>&1; then
              E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" E1_HD_TEST_SCRATCH=1 python3 -m pytest tests/test_helpdesk_app.py -q || {
                echo "FAIL: IT Helpdesk app tests against scratch server (PG)" >&2
                _cleanup_scratch; exit 1; }
            else
              E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" E1_HD_TEST_SCRATCH=1 python3 -m unittest discover -s tests -p 'test_helpdesk_app.py' -v || {
                echo "FAIL: IT Helpdesk app tests against scratch server (PG)" >&2
                _cleanup_scratch; exit 1; }
            fi
            echo "IT Helpdesk app tests (scratch server, PG): PASS"
          fi
          # IT portal tiles tests (2026-11-18): same scratch server +
          # scratch PG DB. They insert clearly-marked test users into
          # the scratch DB only (the suite refuses to run without
          # E1_IT_TILES_TEST_SCRATCH=1 and never touches a live DB name).
          if [ -f tests/test_it_portal_apps.py ]; then
            if python3 -m pytest --version >/dev/null 2>&1; then
              E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" E1_IT_TILES_TEST_SCRATCH=1 python3 -m pytest tests/test_it_portal_apps.py -q || {
                echo "FAIL: IT portal tiles tests against scratch server (PG)" >&2
                _cleanup_scratch; exit 1; }
            else
              E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" E1_IT_TILES_TEST_SCRATCH=1 python3 -m unittest discover -s tests -p 'test_it_portal_apps.py' -v || {
                echo "FAIL: IT portal tiles tests against scratch server (PG)" >&2
                _cleanup_scratch; exit 1; }
            fi
            echo "IT portal tiles tests (scratch server, PG): PASS"
          fi
          # No-sidebar tests (2026-11-18): same scratch server +
          # scratch PG DB. They insert clearly-marked test users into
          # the scratch DB only (the suite refuses to run without
          # E1_NOSIDEBAR_TEST_SCRATCH=1 and never touches a live DB name).
          if [ -f tests/test_no_sidebar.py ]; then
            if python3 -m pytest --version >/dev/null 2>&1; then
              E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" E1_NOSIDEBAR_TEST_SCRATCH=1 python3 -m pytest tests/test_no_sidebar.py -q || {
                echo "FAIL: No-sidebar tests against scratch server (PG)" >&2
                _cleanup_scratch; exit 1; }
            else
              E1_DIRECT_URL="http://127.0.0.1:$_SCRATCH_PORT" E1_PG_DBNAME="$_SCRATCH_PG_DB" E1_NOSIDEBAR_TEST_SCRATCH=1 python3 -m unittest discover -s tests -p 'test_no_sidebar.py' -v || {
                echo "FAIL: No-sidebar tests against scratch server (PG)" >&2
                _cleanup_scratch; exit 1; }
            fi
            echo "No-sidebar tests (scratch server, PG): PASS"
          fi
          _cleanup_scratch
          echo "rate-limiter tests (scratch server, PG): PASS"
        fi
      fi
    fi
    # Live smoke tests (everything except the rate-limiter file).
    if python3 -m pytest --version >/dev/null 2>&1; then
      python3 -m pytest tests/test_live.py -q
    else
      # No pytest: unittest fallback. It only discovers unittest-style
      # tests (TestCase classes); pytest-style test functions need pytest
      # installed — install it rather than weakening this gate.
      python3 -m unittest discover -s tests -p 'test_live.py' -v || {
        echo "FAIL: unittest discovery failed (exit $?). If the tests are pytest-style, install pytest." >&2
        exit 1
      }
    fi
  else
    echo "tests/ exists but has no test files — SKIPPED"
  fi
else
  echo "tests/: not present yet — SKIPPED (test suite lands separately)"
fi

echo "== 4. no secrets tracked in git =="
if [ -d .git ]; then
  TRACKED_SECRETS="$(git ls-files | grep -E '(^|/)\.krb5cc$|(^|/)ad-bind-password$|(^|/)vpn\.env$|(^|/)\.env$|\.pem$|\.key$|\.db$|\.db-shm$|\.db-wal$' || true)"
  if [ -n "$TRACKED_SECRETS" ]; then
    echo "FAIL: secret/runtime files are tracked in git:"
    echo "$TRACKED_SECRETS"
    exit 1
  fi
  echo "git ls-files: no secret/runtime files tracked — OK"
else
  echo "not a git checkout — secret-track check SKIPPED"
fi

echo "== CI check: PASS =="
