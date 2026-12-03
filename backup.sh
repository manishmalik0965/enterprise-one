#!/bin/bash
# Enterprise One + HRMS — daily backup (Layer 16: backup & recovery automation)
#
# What it does, per run:
#   1. Dated tarball of each service tree, EXCLUDING secrets and live WAL files.
#   2. Online SQLite snapshot of each DB via sqlite3's backup API
#      (WAL-aware; NEVER a raw cp of a live WAL-mode DB).
#   3. Verifies every artefact (tarball lists cleanly + exclusions absent;
#      PRAGMA integrity_check on each snapshot returns "ok").
#   4. Appends ONE log line per run to $BACKUP_DIR/backup.log.
#   5. Deletes backup files older than 14 days (retention).
#
# Run by: systemd timer e1-backup.timer, daily 03:30 local (see
# e1-backup.service / e1-backup.timer), or manually as root:
#   /srv/clients/enterprise-one/backup.sh
#
# Safety: read-only against the live DBs (backup API from a mode=ro
# connection). Does NOT restart any service, does NOT touch payroll data,
# does NOT write anywhere except $BACKUP_DIR and /tmp scratch files.
# The tarball still contains a copy of the live *.db file (as the
# deploy-backup.sh pattern does), but that copy is NOT the restore source:
# restore from the *-db-*.db backup-API snapshot, which is guaranteed
# consistent. Never restore the tarball's .db directly.
#
# Exit code: 0 = all artefacts verified; non-zero = something failed
# (details in the log line, status=FAIL).

set -u
umask 027

BACKUP_DIR="/srv/clients/enterprise-one/backups"
LOG_FILE="$BACKUP_DIR/backup.log"
STAMP="$(date +%Y%m%d-%H%M%S)"
RUN_ISO="$(date -Iseconds)"
RETENTION_DAYS=14
LOCK_FILE="/tmp/e1-backup.lock"

E1_DIR="/srv/clients/enterprise-one"
HRMS_DIR="/srv/clients/hrms"
E1_DB="/srv/clients/enterprise-one/data/enterprise-one.db"
HRMS_DB="/srv/clients/hrms/data/hrms.db"

mkdir -p "$BACKUP_DIR"

# Single-instance guard: a daily run must never overlap itself.
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
    echo "$RUN_ISO status=SKIPPED reason=already-running" >> "$LOG_FILE"
    exit 1
fi

FAILURES=""
note_fail() { FAILURES="$FAILURES $1"; }

E1_TAR="$BACKUP_DIR/e1-$STAMP.tar.gz"
HRMS_TAR="$BACKUP_DIR/hrms-$STAMP.tar.gz"
E1_SNAP="$BACKUP_DIR/e1-db-$STAMP.db"
HRMS_SNAP="$BACKUP_DIR/hrms-db-$STAMP.db"

# ---------------------------------------------------------------- tarballs
# Exclusions (verified against deploy-backup.sh, which excluded the same
# three credential filenames; extended here per the Layer 16 spec):
#   .krb5cc, ad-bind-password, vpn.env (exact credential files)
#   any filename containing secret / password / credential
#   live WAL sidecar files (*.db-wal, *.db-shm) — never back up a live WAL
#   the backups/ dir itself (else each tarball would swallow prior backups)
tar -czf "$E1_TAR" \
    --exclude=.krb5cc --exclude=ad-bind-password --exclude=vpn.env \
    --exclude='*secret*' --exclude='*password*' --exclude='*credential*' \
    --exclude='*.db-wal' --exclude='*.db-shm' \
    --exclude='enterprise-one/backups' \
    -C /srv/clients enterprise-one 2>/tmp/e1-backup-tar-e1.err \
    || note_fail "e1-tar(exit=$?)"
tar -czf "$HRMS_TAR" \
    --exclude=.krb5cc --exclude=ad-bind-password --exclude=vpn.env \
    --exclude='*secret*' --exclude='*password*' --exclude='*credential*' \
    --exclude='*.db-wal' --exclude='*.db-shm' \
    -C /srv/clients hrms 2>/tmp/e1-backup-tar-hrms.err \
    || note_fail "hrms-tar(exit=$?)"

# ------------------------------------------------- online SQLite snapshots
# sqlite3 backup API from a read-only connection: WAL-aware, consistent,
# works while the services keep running. Snapshot goes to /tmp first, then
# is moved into place so a partial file never looks like a good backup.
python3 - "$E1_DB" "/tmp/e1-db-$STAMP.db" <<'PYEOF' || note_fail "e1-snapshot"
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close(); src.close()
PYEOF
python3 - "$HRMS_DB" "/tmp/hrms-db-$STAMP.db" <<'PYEOF' || note_fail "hrms-snapshot"
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close(); src.close()
PYEOF
[ -f "/tmp/e1-db-$STAMP.db" ] && mv "/tmp/e1-db-$STAMP.db" "$E1_SNAP"
[ -f "/tmp/hrms-db-$STAMP.db" ] && mv "/tmp/hrms-db-$STAMP.db" "$HRMS_SNAP"
[ -f "$E1_SNAP" ] || note_fail "e1-snapshot-missing"
[ -f "$HRMS_SNAP" ] || note_fail "hrms-snapshot-missing"

# ------------------------------------------------- PostgreSQL dumps (Layer 5)
# pg_dump (custom format) of both live PG databases, as the postgres
# superuser (no password handling — peer auth). The dump goes to /tmp
# first and is moved into place: the postgres user cannot write to
# BACKUP_DIR (root-owned), exactly like the SQLite snapshots below.
# Kept ALONGSIDE the SQLite snapshots: after the cutover the SQLite
# files are the frozen rollback source, while the dumps are the
# live-data backup. A dump is only REQUIRED once its database actually
# holds tables (pre-cutover the PG databases are empty, so a
# missing/empty dump is recorded as pg_status=empty, not a failure).
# Verified with pg_restore -l.
E1_PG_DUMP="$BACKUP_DIR/e1-pg-$STAMP.dump"
HRMS_PG_DUMP="$BACKUP_DIR/hrms-pg-$STAMP.dump"
KC_PG_DUMP="$BACKUP_DIR/kc-pg-$STAMP.dump"
E1_PG="?"; HRMS_PG="?"
E1_PG_USERS="?"; HRMS_PG_USERS="?"
pg_dump_one() {  # $1=dbname $2=outfile $3=varname-prefix
    _db="$1"; _out="$2"; _pfx="$3"
    _tables="$(sudo -u postgres psql -d "$_db" -tAc \
        "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'" 2>/dev/null || echo "?")"
    if [ "$_tables" = "?" ]; then
        eval "${_pfx}_PG=\"unavailable\""
        return 0  # PG down / DB missing: SQLite snapshot is still the backup
    fi
    if [ "$_tables" = "0" ]; then
        eval "${_pfx}_PG=\"empty\""
        return 0  # pre-cutover: nothing to dump yet
    fi
    if sudo -u postgres pg_dump -Fc -d "$_db" -f "/tmp/pg-$_db-$STAMP.dump" 2>/tmp/e1-backup-pg-$_db.err; then
        if pg_restore -l "/tmp/pg-$_db-$STAMP.dump" >/dev/null 2>&1; then
            mv "/tmp/pg-$_db-$STAMP.dump" "$_out"
            eval "${_pfx}_PG=\"ok\""
            eval "${_pfx}_PG_USERS=\"$(sudo -u postgres psql -d "$_db" -tAc 'SELECT COUNT(*) FROM users' 2>/dev/null || echo '?')\""
        else
            eval "${_pfx}_PG=\"restore-list-failed\""
            rm -f "/tmp/pg-$_db-$STAMP.dump"
            note_fail "${_pfx}-pgdump-verify"
        fi
    else
        eval "${_pfx}_PG=\"dump-failed\""
        rm -f "/tmp/pg-$_db-$STAMP.dump"
        note_fail "${_pfx}-pgdump"
    fi
}
pg_dump_one enterprise_one "$E1_PG_DUMP" E1
pg_dump_one hrms "$HRMS_PG_DUMP" HRMS
pg_dump_one keycloak "$KC_PG_DUMP" KC

# ------------------------------------------------------------------ verify
# Tarball: must list cleanly AND contain none of the excluded names.
E1_TAR_N=0; HRMS_TAR_N=0
if [ -f "$E1_TAR" ]; then
    E1_TAR_N=$(tar -tzf "$E1_TAR" 2>/dev/null | wc -l)
    [ "$E1_TAR_N" -gt 0 ] || note_fail "e1-tar-empty"
    if tar -tzf "$E1_TAR" 2>/dev/null | grep -Eq '(^|/)\.krb5cc$|(^|/)ad-bind-password$|(^|/)vpn\.env$|secret|password|credential|\.db-wal$|\.db-shm$'; then
        note_fail "e1-tar-exclusion-leak"
    fi
fi
if [ -f "$HRMS_TAR" ]; then
    HRMS_TAR_N=$(tar -tzf "$HRMS_TAR" 2>/dev/null | wc -l)
    [ "$HRMS_TAR_N" -gt 0 ] || note_fail "hrms-tar-empty"
    if tar -tzf "$HRMS_TAR" 2>/dev/null | grep -Eq '(^|/)\.krb5cc$|(^|/)ad-bind-password$|(^|/)vpn\.env$|secret|password|credential|\.db-wal$|\.db-shm$'; then
        note_fail "hrms-tar-exclusion-leak"
    fi
fi

# Snapshots: integrity_check must return exactly "ok", plus smoke counts.
E1_OK="?"; HRMS_OK="?"
E1_USERS="?"; E1_AUDIT="?"; HRMS_USERS="?"; HRMS_AUDIT="?"
if [ -f "$E1_SNAP" ]; then
    E1_OK=$(sqlite3 "$E1_SNAP" "PRAGMA integrity_check;" 2>/dev/null | head -n 1)
    [ "$E1_OK" = "ok" ] || note_fail "e1-integrity($E1_OK)"
    E1_USERS=$(sqlite3 "$E1_SNAP" "SELECT COUNT(*) FROM users;" 2>/dev/null)
    E1_AUDIT=$(sqlite3 "$E1_SNAP" "SELECT COUNT(*) FROM audit_events;" 2>/dev/null)
fi
if [ -f "$HRMS_SNAP" ]; then
    HRMS_OK=$(sqlite3 "$HRMS_SNAP" "PRAGMA integrity_check;" 2>/dev/null | head -n 1)
    [ "$HRMS_OK" = "ok" ] || note_fail "hrms-integrity($HRMS_OK)"
    HRMS_USERS=$(sqlite3 "$HRMS_SNAP" "SELECT COUNT(*) FROM users;" 2>/dev/null)
    HRMS_AUDIT=$(sqlite3 "$HRMS_SNAP" "SELECT COUNT(*) FROM audit_events;" 2>/dev/null)
fi

# --------------------------------------------------------------- retention
# Keep 14 days of backups; delete older backup files (tarballs, snapshots, PG dumps).
DELETED=$(find "$BACKUP_DIR" -maxdepth 1 -type f \
    \( -name 'e1-*.tar.gz' -o -name 'hrms-*.tar.gz' \
       -o -name 'e1-db-*.db' -o -name 'hrms-db-*.db' \
       -o -name 'e1-pg-*.dump' -o -name 'hrms-pg-*.dump' -o -name 'kc-pg-*.dump' \) \
    -mtime +$RETENTION_DAYS -print -delete 2>/dev/null | wc -l)

# --------------------------------------------------------------------- log
sz() { [ -f "$1" ] && stat -c%s "$1" || echo 0; }
STATUS="OK"
[ -n "$FAILURES" ] && STATUS="FAIL:${FAILURES# }"
echo "$RUN_ISO stamp=$STAMP e1_tar=$(sz "$E1_TAR")B entries=$E1_TAR_N e1_db=$(sz "$E1_SNAP")B e1_integrity=$E1_OK e1_users=$E1_USERS e1_audit=$E1_AUDIT e1_pg=$E1_PG e1_pg_dump=$(sz "$E1_PG_DUMP")B e1_pg_users=$E1_PG_USERS hrms_tar=$(sz "$HRMS_TAR")B entries=$HRMS_TAR_N hrms_db=$(sz "$HRMS_SNAP")B hrms_integrity=$HRMS_OK hrms_users=$HRMS_USERS hrms_audit=$HRMS_AUDIT hrms_pg=$HRMS_PG hrms_pg_dump=$(sz "$HRMS_PG_DUMP")B hrms_pg_users=$HRMS_PG_USERS kc_pg=$KC_PG kc_pg_dump=$(sz "$KC_PG_DUMP")B retention_deleted=$DELETED status=$STATUS" >> "$LOG_FILE"

[ -z "$FAILURES" ] && exit 0 || exit 1
