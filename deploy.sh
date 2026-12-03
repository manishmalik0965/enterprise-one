#!/bin/bash
# Deploy script — Enterprise One (Contabo, 169.58.147.238)
#
# Usage (run ON Contabo as root, from anywhere):
#   /srv/clients/enterprise-one/deploy.sh <source-dir>
#
# <source-dir> is a clean checkout/export of this repo, e.g. /tmp/e1-release,
# containing at least app.py at its top level. The script:
#   1. runs ./ci-check.sh on the source (byte-compile + login.html parse
#      check + tests if present) — aborts if it fails;
#   2. takes a backup FIRST (dated tarball excluding secrets + an online
#      SQLite snapshot via the backup API, sqlite3 .backup as fallback,
#      AND a pg_dump when the live backend is PostgreSQL);
#   3. copies ONLY changed files (rsync --checksum, never a blind tree copy,
#      never --delete, never any secret/db/avatar file);
#   4. sets ownership ubuntu:ubuntu and permissions (644 files / 755 dirs,
#      755 for *.sh, 640 for *.db* if any are ever copied);
#   5. restarts enterprise-one.service and verifies health
#      (localhost /healthz + public login page, both must be 200),
#      then prints md5s of every deployed file.
#
# FAILS LOUDLY: set -euo pipefail throughout; any failed step aborts the
# deploy before the service is restarted wherever possible.
#
# ROLLBACK: `git revert <bad-commit>` in the repo, re-export, and run this
# script again. If the tree itself is broken, restore the dated tarball in
# /srv/backups/enterprise-one (see RUNBOOK.md — tarball fallback).
#
# DO NOT run against the old VPS (144.24.127.84). Contabo only.
set -euo pipefail

# --- Service identity (edit these four lines for another service) ---
SERVICE="enterprise-one"
SERVICE_UNIT="enterprise-one.service"
APP_DIR="/srv/clients/enterprise-one"
APP_PORT=8095
DB_PATH="/srv/clients/enterprise-one/data/enterprise-one.db"
PG_DBNAME="enterprise_one"
PUBLIC_URL="https://enterprise.knkptravels.com"
PUBLIC_CHECK_PATH="/login.html"
BACKUP_DIR="/srv/backups/enterprise-one"
# --- End service identity ---

if [ "$(id -u)" -eq 0 ]; then SUDO=""; else SUDO="sudo"; fi

SRC="${1:-}"
if [ -z "$SRC" ]; then
  echo "Usage: $0 <source-dir>" >&2
  echo "  <source-dir> must be a clean checkout/export of the $SERVICE repo." >&2
  exit 2
fi
SRC="$(cd "$SRC" && pwd)"
if [ "$SRC" = "$APP_DIR" ]; then
  echo "FAIL: source dir is the live tree itself ($APP_DIR). Refusing — deploy from a separate checkout/export." >&2
  exit 2
fi
if [ ! -f "$SRC/app.py" ]; then
  echo "FAIL: $SRC/app.py not found — source dir does not look like the $SERVICE repo." >&2
  exit 2
fi
if [ ! -f "$SRC/ci-check.sh" ]; then
  echo "FAIL: $SRC/ci-check.sh not found — refusing to deploy without the CI gate." >&2
  exit 2
fi
command -v rsync >/dev/null 2>&1 || { echo "FAIL: rsync not found on this host." >&2; exit 1; }

STAMP="$(date +%Y%m%d-%H%M%S)"
TAR_BALL="$BACKUP_DIR/$SERVICE-$STAMP.tar.gz"
DB_SNAP="$BACKUP_DIR/$SERVICE-$STAMP-db-backupapi.db"
PG_DUMP="$BACKUP_DIR/$SERVICE-$STAMP-pg.dump"
CHANGED_LIST="$(mktemp)"
trap 'rm -f "$CHANGED_LIST" "$CHANGED_LIST.files"' EXIT

echo "== Deploy $SERVICE =="
echo "source : $SRC"
echo "target : $APP_DIR"
echo "stamp  : $STAMP"

echo "== Step 1: CI gate on source =="
bash "$SRC/ci-check.sh"

echo "== Step 2: backup first (service keeps running) =="
$SUDO mkdir -p "$BACKUP_DIR"
echo "-- tarball (credential filenames excluded, DB included for restore) --"
$SUDO tar -czf "$TAR_BALL" \
  --exclude=.krb5cc --exclude=ad-bind-password --exclude=vpn.env \
  --exclude='*.db-shm' --exclude='*.db-wal' \
  --exclude=__pycache__ --exclude='*.pyc' \
  -C /srv/clients "$SERVICE"
$SUDO tar -tzf "$TAR_BALL" | grep -E "(^|/)\.krb5cc$|(^|/)ad-bind-password$|(^|/)vpn\.env$" && {
  echo "FAIL: credential filename present in tarball — backup rejected." >&2; exit 1; } || echo "EXCLUSIONS_OK_NONE_PRESENT"
echo "tarball: $TAR_BALL"
echo "-- online SQLite snapshot (backup API, sqlite3 .backup fallback) --"
if [ -f "$DB_PATH" ]; then
  SNAP_TMP="$(mktemp /tmp/${SERVICE}-db-snap-XXXXXX.db)"
  if python3 - "$DB_PATH" "$SNAP_TMP" <<'PYEOF'; then
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close(); src.close()
print("backup-api done")
PYEOF
    echo "snapshot via Python backup API"
  else
    echo "Python backup API failed — falling back to sqlite3 .backup (WAL-aware)"
    sqlite3 "file:$DB_PATH?mode=ro" ".backup '$SNAP_TMP'"
  fi
  $SUDO cp "$SNAP_TMP" "$DB_SNAP"
  rm -f "$SNAP_TMP"
  CHECK="$(python3 -c "import sqlite3; c=sqlite3.connect('$DB_SNAP'); print(c.execute('PRAGMA integrity_check').fetchone()[0])")"
  [ "$CHECK" = "ok" ] || { echo "FAIL: DB snapshot integrity_check = $CHECK" >&2; exit 1; }
  echo "snapshot: $DB_SNAP (integrity_check ok)"
else
  echo "WARN: $DB_PATH not found — no DB snapshot taken (fresh install?)" >&2
fi
echo "-- PostgreSQL dump (only when the live backend is PG) --"
# After the cutover the live data is in PostgreSQL; the SQLite file is
# the frozen rollback source (snapshotted above). Before the cutover the
# PG database is empty (0 tables) and no dump is taken.
PG_TABLES="$(sudo -u postgres psql -d "$PG_DBNAME" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'" 2>/dev/null || echo "?")"
if [ "$PG_TABLES" != "?" ] && [ "$PG_TABLES" != "0" ]; then
  # Dump to /tmp first: the postgres user cannot write to BACKUP_DIR.
  PG_TMP="$(mktemp /tmp/${SERVICE}-pg-XXXXXX.dump)"
  # pg_dump runs as postgres and opens the file itself: the mktemp file
  # belongs to the deploy user (mode 600), so hand it to postgres first
  # (same wart B5 fixed in ci-check.sh, 2026-11-15).
  $SUDO chown postgres:postgres "$PG_TMP"
  sudo -u postgres pg_dump -Fc -d "$PG_DBNAME" -f "$PG_TMP" || { echo "FAIL: pg_dump of $PG_DBNAME failed" >&2; rm -f "$PG_TMP"; exit 1; }
  pg_restore -l "$PG_TMP" >/dev/null || { echo "FAIL: pg_dump verification (pg_restore -l) failed" >&2; rm -f "$PG_TMP"; exit 1; }
  $SUDO cp "$PG_TMP" "$PG_DUMP" && rm -f "$PG_TMP"
  echo "pg_dump: $PG_DUMP (tables=$PG_TABLES, pg_restore -l ok)"
else
  echo "PG database $PG_DBNAME holds no tables yet — no pg_dump taken (SQLite snapshot above is the backup)"
fi
$SUDO md5sum "$TAR_BALL"
[ -f "$DB_SNAP" ] && $SUDO md5sum "$DB_SNAP"
[ -f "$PG_DUMP" ] && $SUDO md5sum "$PG_DUMP"

echo "== Step 3: copy only changed files (rsync --checksum, no --delete) =="
# Secrets, live DBs, avatars, caches, tests and VCS state never deploy.
$SUDO rsync -a --checksum --itemize-changes \
  --exclude=.git/ --exclude=.gitignore \
  --exclude=.krb5cc --exclude=ad-bind-password --exclude=vpn.env --exclude=.env \
  --exclude='*.pem' --exclude='*.key' \
  --exclude='*.db' --exclude='*.db-shm' --exclude='*.db-wal' \
  --exclude=data/avatars/ --exclude=.well-known/ \
  --exclude=__pycache__/ --exclude='*.pyc' \
  --exclude=tests/ --exclude=deploy.sh \
  "$SRC/" "$APP_DIR/" | tee "$CHANGED_LIST"
# deploy.sh itself is updated by hand (it is the deployer, not the deployed).
# NOTE: rsync exits 0 even when nothing changed; an empty list means no-op.
grep -E '^>f' "$CHANGED_LIST" > "$CHANGED_LIST.files" || true
N_CHANGED="$(wc -l < "$CHANGED_LIST.files")"
echo "changed files: $N_CHANGED"
if [ "$N_CHANGED" -eq 0 ]; then
  echo "Nothing changed — skipping restart and health check. Backup still kept at $TAR_BALL."
  exit 0
fi

echo "== Step 4: ownership + permissions on changed files only =="
while IFS= read -r line; do
  # rsync -i file lines look like: >f.st...... path/to/file
  rel="${line:12}"
  [ -n "$rel" ] || continue
  target="$APP_DIR/$rel"
  [ -e "$target" ] || continue
  $SUDO chown ubuntu:ubuntu "$target"
  if [ -d "$target" ]; then
    $SUDO chmod 755 "$target"
  else
    case "$target" in
      *.sh) $SUDO chmod 755 "$target" ;;
      *.db*) $SUDO chmod 640 "$target" ;;
      *)     $SUDO chmod 644 "$target" ;;
    esac
  fi
done < "$CHANGED_LIST.files"
# Directories created by the rsync run get 755 as well.
$SUDO find "$APP_DIR" -type d -exec chmod 755 {} +

echo "== Step 5: restart service =="
$SUDO systemctl restart "$SERVICE_UNIT"
echo "waiting for $SERVICE_UNIT to become active..."
for _ in $(seq 1 12); do
  if $SUDO systemctl is-active --quiet "$SERVICE_UNIT"; then break; fi
  sleep 2
done
$SUDO systemctl is-active --quiet "$SERVICE_UNIT" || {
  echo "FAIL: $SERVICE_UNIT is not active after restart. Check: journalctl -u $SERVICE_UNIT -n 100" >&2
  echo "Rollback: restore $TAR_BALL (see RUNBOOK.md)." >&2
  exit 1; }

echo "== Step 6: verify health =="
HEALTH_OK=0
for _ in $(seq 1 15); do
  if [ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$APP_PORT/healthz")" = "200" ]; then
    HEALTH_OK=1; break
  fi
  sleep 2
done
[ "$HEALTH_OK" -eq 1 ] || { echo "FAIL: /healthz did not return 200 on port $APP_PORT" >&2; exit 1; }
echo "localhost /healthz: 200"
PUBLIC_CODE="$(curl -s -o /dev/null -w '%{http_code}' "$PUBLIC_URL$PUBLIC_CHECK_PATH")"
[ "$PUBLIC_CODE" = "200" ] || { echo "FAIL: $PUBLIC_URL$PUBLIC_CHECK_PATH returned $PUBLIC_CODE" >&2; exit 1; }
echo "public $PUBLIC_CHECK_PATH: 200"

echo "== md5s of deployed files =="
while IFS= read -r line; do
  rel="${line:12}"
  [ -n "$rel" ] && [ -f "$APP_DIR/$rel" ] && md5sum "$APP_DIR/$rel"
done < "$CHANGED_LIST.files"

echo "== Deploy $SERVICE: OK =="
echo "backup tarball : $TAR_BALL"
[ -f "$DB_SNAP" ] && echo "db snapshot    : $DB_SNAP"
[ -f "$PG_DUMP" ] && echo "pg dump        : $PG_DUMP"
echo "Rollback: git revert <bad-commit> + redeploy, or restore the tarball (RUNBOOK.md)."
