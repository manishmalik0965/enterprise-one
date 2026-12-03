# Enterprise One + HRMS — RUNBOOK

Live on Contabo (169.58.147.238) at https://enterprise.knkptravels.com.
Last updated: 2026-11-14 (Layer 7 hosting/deploy + Layer 8 CI/version control).

## 0. Quick reference

| Service | Tree | Port | systemd unit | Public URL |
|---|---|---|---|---|
| Enterprise One | `/srv/clients/enterprise-one/` | 8095 | `enterprise-one.service` | https://enterprise.knkptravels.com |
| HRMS | `/srv/clients/hrms/` | 8096 | `hrms.service` | via E1 (HRMS app on :8096, no separate public domain) |

| Item | Path |
|---|---|
| E1 git repo (working tree = live tree) | `/srv/clients/enterprise-one/.git` (branch `main`) |
| HRMS git repo | `/srv/clients/hrms/.git` (branch `main`) |
| Bare backup mirrors | `/srv/git/enterprise-one.git`, `/srv/git/hrms.git` (remote name `backup`) |
| CI check | `<repo>/ci-check.sh` |
| Deploy script | `<repo>/deploy.sh` (E1 and HRMS versions differ only in the header block) |
| Deploy backups | `/srv/backups/enterprise-one/`, `/srv/backups/hrms/` (created by deploy.sh) |
| E1 database | `/srv/clients/enterprise-one/data/enterprise-one.db` |
| HRMS database | `/srv/clients/hrms/data/hrms.db` |
| nginx site | `/etc/nginx/sites-enabled/enterprise.knkptravels.com.conf` (proxies to 127.0.0.1:8095) |
| nginx logs | `/home/crm/logs/nginx/error.log`, `/home/crm/logs/nginx/access.log` |
| TLS cert | `/etc/letsencrypt/live/enterprise.knkptravels.com/` (expires 2027-02-11) |

Git identity is repo-local (`Enterprise One <ops@enterprise.knkptravels.com>`).
All git commands below run as `ubuntu` (`sudo -u ubuntu git ...` when you are root).
All deploys run on Contabo as root. **Never touch the old VPS (144.24.127.84)** — fallback only.

## 1. Everyday git workflow

```sh
cd /srv/clients/enterprise-one        # or /srv/clients/hrms
sudo -u ubuntu git status             # must be clean before you start
sudo -u ubuntu git add -A
sudo -u ubuntu git commit -m "Short summary of the change"
sudo -u ubuntu git push backup main   # mirror survives even if the working tree is lost
sudo -u ubuntu git log --oneline      # verify
```

Baseline (2026-11-14):

- E1 `07b70ee` — "Baseline: live state 2026-11-14, pre-version-control" (109 files)
- E1 `4699065` — post-baseline `migrate.py` edit + `backups/` ignored
- E1 `3a7c44c` — `MONITORING.md` tracked; `f00dbdc` — `BACKUP.md` tracked
- E1 `87e58fe` — ci-check.sh `find` fix (unreadable `backups/` dir)
- E1 `a0faa1c` — RUNBOOK.md added
- E1 `93b2944` — coordinator dark-theme batch (login.html dark theme,
  `static/hrms/bridge.js` theme support, `static/logos/hrms.svg`) +
  `monitoring/state.json` untracked (HEAD before this runbook update)
- HRMS `c4f8490` — "Baseline: live state 2026-11-14, pre-version-control" (8 files)
- HRMS `bece231` — ci-check.sh `find` fix
- HRMS `7ad2463` — `.gitignore` sync (HEAD)

Verify no secrets are tracked at any time:

```sh
sudo -u ubuntu git ls-files | grep -E '(^|/)\.krb5cc$|(^|/)ad-bind-password$|(^|/)vpn\.env$|(^|/)\.env$|\.pem$|\.key$|\.db$|\.db-shm$|\.db-wal$|avatars/' \
  && echo "SECRETS TRACKED — STOP" || echo "OK: no secrets tracked"
```

Never committed (`.gitignore`): `.krb5cc`, `ad-bind-password`, `vpn.env`, `.env`,
`*.pem`, `*.key`, `*.db*`, `data/avatars/`, `__pycache__/`, `*.pyc`, `.well-known/`,
`*.log`, `backups/` (holds live DB copies — see §5),
`monitoring/state.json` (monitor-rewritten health state, churns every few
minutes). `.well-known/` does not
exist in either tree today; it is ignored because it only ever holds transient
ACME challenge state.

## 2. CI check

```sh
cd /srv/clients/enterprise-one && sudo -u ubuntu bash ci-check.sh
cd /srv/clients/hrms        && sudo -u ubuntu bash ci-check.sh
```

What it does (exits non-zero on any failure):

1. `python3 -m py_compile` on every `*.py` file (E1: 10 files, HRMS: 1).
2. Parse-checks the inline `<script>` blocks in `static/login.html` with
   `node --check` (the 2026-11-14 login lesson, §8). Skipped in HRMS
   (no `login.html` there).
3. Runs `tests/` if present — `pytest` if installed, else `unittest discover`.
   E1 has the Layer 14 live suite (15 tests: 13 pass, 2 skipped by design —
   the rate-limiter tests stay skipped until the per-IP limiter ships).
   HRMS has no `tests/` yet: the step prints `SKIPPED` and CI still passes.
4. Fails if any secret/runtime file is tracked in git.

Run it before every deploy (deploy.sh runs it automatically on the source).
Note: E1's tests are live black-box tests over HTTPS and make exactly **two**
failed-login attempts per run against E1 (wrong password + missing fields).
The live limiter shares one bucket for all users (10 failures / 5 min → 429
for everyone), so do **not** run CI in a tight loop and never add another
login POST to the suite without counting it. The suite skips (does not fail)
if it gets a 429.

Known gap: `pytest` is **not** installed on Contabo, so tests run via the
`unittest` fallback. If the test suite ever becomes pytest-style, install
pytest first (`pip install pytest`) — do not weaken the gate.

CI status 2026-11-14: E1 PASS, HRMS PASS (both run on Contabo).

## 3. Deploy

Deploy script: `/srv/clients/enterprise-one/deploy.sh` (HRMS: `/srv/clients/hrms/deploy.sh`).
It replaces ad-hoc scp deploys. **It has never been run against live yet** —
first live use must be watched end-to-end. `bash -n` passes on both.

```sh
# 1. Prepare a clean source export on Contabo (from the repo, after committing):
cd /srv/clients/enterprise-one
sudo -u ubuntu git archive main | sudo -u ubuntu tar -x -C /tmp/e1-release
#    (or: git clone /srv/git/enterprise-one.git /tmp/e1-release)

# 2. Run the deploy (as root). It refuses if the source is the live tree itself,
#    if app.py or ci-check.sh is missing, or if CI fails on the source.
sudo bash /srv/clients/enterprise-one/deploy.sh /tmp/e1-release
```

What it does, in order:

1. **CI gate** on the source (`ci-check.sh` — compile + login parse check + tests).
2. **Backup first** (service keeps running): dated tarball
   `/srv/backups/enterprise-one/enterprise-one-YYYYMMDD-HHMMSS.tar.gz`
   (credential filenames excluded, live DB included for restore) + an online
   SQLite snapshot via the Python backup API
   (`...-db-backupapi.db`, `sqlite3 .backup` as fallback), verified with
   `PRAGMA integrity_check`. Prints both md5s.
3. **Copy only changed files** (`rsync -a --checksum`, never `--delete`,
   never a blind tree copy). Never copied: secrets, `*.db*`, `data/avatars/`,
   `.well-known/`, `__pycache__`, `*.pyc`, `tests/`, `.git/`, `deploy.sh`
   itself (the deployer is updated by hand, not by deploy).
   If nothing changed it stops here — no restart, backup still kept.
4. **Ownership/permissions on changed files only**: `ubuntu:ubuntu`,
   644 files / 755 dirs / 755 `*.sh` / 640 `*.db*`.
5. **Restart** (`systemctl restart enterprise-one.service`), waits for the
   unit to be active.
6. **Verify health**: `http://127.0.0.1:8095/healthz` → 200 and
   `https://enterprise.knkptravels.com/login.html` → 200, then prints md5s
   of every deployed file.

Any failed step aborts loudly (`set -euo pipefail`). HRMS differs only in
the header block: port 8096, `hrms.service`, DB `data/hrms.db`, second health
check is `http://127.0.0.1:8096/` → 200 (no separate public domain).

## 4. Rollback

Preferred — `git revert` + redeploy:

```sh
cd /srv/clients/enterprise-one
sudo -u ubuntu git log --oneline            # find the bad commit
sudo -u ubuntu git revert <bad-commit>      # creates a revert commit
sudo -u ubuntu git push backup main
sudo -u ubuntu git archive main | sudo -u ubuntu tar -x -C /tmp/e1-release
sudo bash /srv/clients/enterprise-one/deploy.sh /tmp/e1-release
```

Tarball fallback — if the tree itself is broken or git is unusable:

```sh
# 1. Find the last good backup (deploy.sh prints the path; else list the dir):
ls -lt /srv/backups/enterprise-one/ | head
# 2. Stop the service, restore the TREE from the tarball into a scratch dir first:
sudo systemctl stop enterprise-one.service
mkdir -p /tmp/e1-restore && sudo tar -xzf /srv/backups/enterprise-one/enterprise-one-<STAMP>.tar.gz -C /tmp/e1-restore
# 3. Copy back only the code/static files (NEVER overwrite the live DB from the tar):
sudo rsync -a --exclude='*.db*' --exclude=data/ /tmp/e1-restore/enterprise-one/ /srv/clients/enterprise-one/
# 4. If the DB itself is corrupt, restore the SNAPSHOT — to a temp file, check it,
#    then swap (never restore a dump straight into a live table):
cp /srv/backups/enterprise-one/enterprise-one-<STAMP>-db-backupapi.db /tmp/e1-db-check.db
sqlite3 /tmp/e1-db-check.db "PRAGMA integrity_check; SELECT COUNT(*) FROM users;"
#    only if integrity_check = ok:
sudo systemctl stop enterprise-one.service
sudo cp /srv/clients/enterprise-one/data/enterprise-one.db /srv/backups/enterprise-one/enterprise-one.db.pre-restore-<STAMP>
sudo cp /tmp/e1-db-check.db /srv/clients/enterprise-one/data/enterprise-one.db
sudo rm -f /srv/clients/enterprise-one/data/enterprise-one.db-shm /srv/clients/enterprise-one/data/enterprise-one.db-wal
sudo chown ubuntu:ubuntu /srv/clients/enterprise-one/data/enterprise-one.db
sudo chmod 640 /srv/clients/enterprise-one/data/enterprise-one.db
# 5. Restart + verify (§6).
```

## 5. Restart + health

```sh
sudo systemctl restart enterprise-one.service   # or hrms.service
sudo systemctl is-active enterprise-one.service hrms.service   # both must print: active
sudo systemctl status enterprise-one.service --no-pager | head -15

curl -s -o /dev/null -w "E1 /healthz: %{http_code}\n" http://127.0.0.1:8095/healthz
curl -s -o /dev/null -w "HRMS /healthz: %{http_code}\n" http://127.0.0.1:8096/healthz
curl -s -o /dev/null -w "E1 login page: %{http_code}\n" https://enterprise.knkptravels.com/login.html
# All three must be 200. /healthz body is {"ok": true, "service": "enterprise-one"}.
```

Both services are `Restart=always` (5 s delay), so a crash restarts itself —
but a crash-loop still needs the journal (§6), not repeated restarts.

## 6. Logs

```sh
# App logs (stdout/stderr go to the journal):
sudo journalctl -u enterprise-one.service -n 100 --no-pager
sudo journalctl -u hrms.service -n 100 --no-pager
sudo journalctl -u enterprise-one.service --since "1 hour ago" --no-pager

# nginx (shared log for all sites on this host; grep for the host):
sudo tail -n 100 /home/crm/logs/nginx/error.log
sudo grep enterprise.knkptravels.com /home/crm/logs/nginx/access.log | tail -n 20

# Audit trail (READ-ONLY queries — never write to the live DB):
sqlite3 "file:/srv/clients/enterprise-one/data/enterprise-one.db?mode=ro" \
  "SELECT COUNT(*) FROM audit_events;"
sqlite3 "file:/srv/clients/enterprise-one/data/enterprise-one.db?mode=ro" \
  "SELECT id, created_at, actor, action FROM audit_events ORDER BY id DESC LIMIT 10;"
sqlite3 "file:/srv/clients/hrms/data/hrms.db?mode=ro" \
  "SELECT COUNT(*) FROM audit_events;"
```

## 7. Cert renewal

- `certbot.timer` is active (runs twice daily). Cert
  `enterprise.knkptravels.com` expires **2027-02-11** (ECDSA).
- Check: `sudo certbot certificates` and `sudo systemctl status certbot.timer --no-pager`.
- Dry-run a renewal: `sudo certbot renew --dry-run`.
- If a renewal ever fails, check the nginx `/.well-known` location in
  `/etc/nginx/sites-enabled/enterprise.knkptravels.com.conf` and that port 80
  reaches this host; then `sudo systemctl reload nginx` after a manual renewal.
- Never delete anything under `/etc/letsencrypt/`.

## 8. If the login breaks

The 2026-11-14 lesson — a one-character typo in the inline `<script>` of
`static/login.html` (`raw.includes('\')` — a single backslash escapes the
closing quote, so the string never terminates and the **whole script fails to
parse**). Symptom: login page loads (200) but signing in does nothing — the
form does a native GET reload, fields empty, no error, **no login POST, no
audit rows**. The password was never the problem.

Diagnose (in order):

1. `curl -s -o /dev/null -w "%{http_code}\n" https://enterprise.knkptravels.com/login.html` — 200 only proves the page serves.
2. `sudo journalctl -u enterprise-one.service --since "30 min ago" | grep -i login` — if a real
   attempt reached the server you will see it; silence + no `audit_events`
   rows for the attempt means the browser-side script is dead.
3. Extract the inline scripts and parse-check them (this is what `ci-check.sh` step 2 does):
   `cd /srv/clients/enterprise-one && sudo -u ubuntu bash ci-check.sh`
   — a parse failure names the exact line.
4. Also check `static/login.html` against its backup (`login.html.bak-20261114-loginfix`)
   and the last good commit: `sudo -u ubuntu git diff HEAD -- static/login.html`.

Fix: correct the JS, back the file up first
(`cp static/login.html static/login.html.bak-YYYYMMDD-<reason>`), re-run
`ci-check.sh`, redeploy via §3 (never hand-edit live without committing —
commit the fix, then deploy). Verify with a **wrong** password: the page must
show the red "email or password is wrong" and keep the entered values.
Never sign in with a real credential to test — the wrong-password probe is the test.

## 9. Hard rules

- Contabo only. Never the old VPS (144.24.127.84).
- Never edit `app.py`, `static/`, or nginx files as part of Layer 7/8 work —
  those belong to the feature coordinators; this layer is additive
  (new files + `.git` dirs only).
- Never restart a service except through `deploy.sh` or §5, and never
  without a backup first.
- Never sign in with any credential (including the test suite — it uses only
  fake/wrong credentials by design).
- Never touch HRMS payroll data; never write to a live DB (read-only
  `?mode=ro` queries only, §6). A dump import never goes straight into a
  live table — restore to a temp file, integrity-check, then swap (§4).
- Never deploy a whole tree blindly — `deploy.sh` copies changed files only.
- The parallel coordinator is actively editing the E1 tree (HRMS "My apps"
  work). `git status` can go dirty between commands; commit promptly and say
  so in the commit message when a commit captures someone else's drop
  (see §1 history).
