#!/bin/bash
# Enterprise One + HRMS — restore rehearsal (Layer 16)
#
# Proves a restore works WITHOUT touching the live system:
#   1. Extracts the newest tarball into a scratch dir under /tmp.
#   2. Restores the newest backup-API DB snapshot to a scratch file.
#   3. Runs PRAGMA integrity_check + smoke counts on the scratch DBs.
#   4. Boots a COPY of the E1 app against the scratch DB on scratch port
#      18095 (and a copy of HRMS on 18096) just long enough to confirm
#      /healthz returns 200, then stops it.
#   5. Deletes the scratch data; keeps the log under backups/.
#
# Usage (as root): /srv/clients/enterprise-one/restore-rehearsal.sh
#
# HARD GUARDS: never points at the live DB files, never binds the live
# ports 8095/8096, never writes outside /tmp scratch + the rehearsal log.
# Payroll data is only READ (row counts) from the scratch snapshot copy.

set -u
umask 027

BACKUP_DIR="/srv/clients/enterprise-one/backups"
STAMP="$(date +%Y%m%d-%H%M%S)"
SCRATCH="/tmp/e1-restore-test-$STAMP"
LOG="$BACKUP_DIR/restore-rehearsal-$STAMP.log"
E1_PORT=18095
HRMS_PORT=18096

# Refuse to run against live ports, ever (defence in depth).
[ "$E1_PORT" = "8095" ] && exit 2
[ "$HRMS_PORT" = "8096" ] && exit 2

mkdir -p "$SCRATCH" "$BACKUP_DIR"
exec > >(tee -a "$LOG") 2>&1

echo "== restore rehearsal $STAMP =="
echo "scratch: $SCRATCH"
echo "log: $LOG"
echo "live DBs/ports untouched (E1 8095, HRMS 8096); scratch ports $E1_PORT/$HRMS_PORT"

newest() { ls -t "$BACKUP_DIR"/$1 2>/dev/null | head -n 1; }
E1_TAR=$(newest 'e1-*.tar.gz')
E1_SNAP=$(newest 'e1-db-*.db')
HRMS_TAR=$(newest 'hrms-*.tar.gz')
HRMS_SNAP=$(newest 'hrms-db-*.db')
echo "e1 tarball: ${E1_TAR:-NONE}"
echo "e1 snapshot: ${E1_SNAP:-NONE}"
echo "hrms tarball: ${HRMS_TAR:-NONE}"
echo "hrms snapshot: ${HRMS_SNAP:-NONE}"
[ -n "$E1_TAR" ] && [ -n "$E1_SNAP" ] && [ -n "$HRMS_SNAP" ] || { echo "RESULT: FAIL missing backup artefact"; exit 1; }

FAIL=""

# 1. extract tarball
echo "== 1. extract e1 tarball =="
tar -xzf "$E1_TAR" -C "$SCRATCH" && echo "extract ok: $(find "$SCRATCH/enterprise-one" -type f | wc -l) files" \
    || { echo "extract FAILED"; FAIL="$FAIL extract"; }
[ -f "$SCRATCH/enterprise-one/app.py" ] && echo "app.py present in extract" || { echo "app.py MISSING from extract"; FAIL="$FAIL app.py-missing"; }

# 2. restore DB snapshot to a scratch file (copy, never move the backup)
echo "== 2. restore DB snapshots to scratch files =="
cp "$E1_SNAP" "$SCRATCH/e1-restore.db"
cp "$HRMS_SNAP" "$SCRATCH/hrms-restore.db"
ls -l "$SCRATCH/e1-restore.db" "$SCRATCH/hrms-restore.db"

# 3. integrity + smoke queries on the scratch DBs
echo "== 3. integrity + smoke queries (scratch DBs) =="
E1_OK=$(sqlite3 "$SCRATCH/e1-restore.db" "PRAGMA integrity_check;" | head -n 1)
HRMS_OK=$(sqlite3 "$SCRATCH/hrms-restore.db" "PRAGMA integrity_check;" | head -n 1)
echo "e1 integrity_check: $E1_OK"
echo "hrms integrity_check: $HRMS_OK"
[ "$E1_OK" = "ok" ] || FAIL="$FAIL e1-integrity"
[ "$HRMS_OK" = "ok" ] || FAIL="$FAIL hrms-integrity"
echo "e1 tables: $(sqlite3 "$SCRATCH/e1-restore.db" "SELECT COUNT(*) FROM sqlite_master WHERE type='table';") users: $(sqlite3 "$SCRATCH/e1-restore.db" "SELECT COUNT(*) FROM users;") audit_events: $(sqlite3 "$SCRATCH/e1-restore.db" "SELECT COUNT(*) FROM audit_events;") payroll_runs: $(sqlite3 "$SCRATCH/e1-restore.db" "SELECT status FROM hr_payroll_runs;" 2>/dev/null)"
echo "hrms tables: $(sqlite3 "$SCRATCH/hrms-restore.db" "SELECT COUNT(*) FROM sqlite_master WHERE type='table';") users: $(sqlite3 "$SCRATCH/hrms-restore.db" "SELECT COUNT(*) FROM users;") audit_events: $(sqlite3 "$SCRATCH/hrms-restore.db" "SELECT COUNT(*) FROM audit_events;")"

# 4a. boot a COPY of E1 against the scratch DB on scratch port 18095
echo "== 4a. boot E1 copy on port $E1_PORT against scratch DB =="
cd "$SCRATCH/enterprise-one"
python3 app.py --host 127.0.0.1 --port "$E1_PORT" --db "$SCRATCH/e1-restore.db" > "$SCRATCH/e1-app.log" 2>&1 &
E1_PID=$!
E1_CODE="000"
for _ in $(seq 1 30); do
    E1_CODE=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$E1_PORT/healthz" 2>/dev/null || echo 000)
    [ "$E1_CODE" = "200" ] && break
    sleep 1
done
echo "E1 scratch /healthz: HTTP $E1_CODE (pid $E1_PID)"
[ "$E1_CODE" = "200" ] || { echo "E1 scratch boot FAILED — last log lines:"; tail -n 20 "$SCRATCH/e1-app.log"; FAIL="$FAIL e1-boot"; }
kill "$E1_PID" 2>/dev/null; wait "$E1_PID" 2>/dev/null
echo "E1 scratch app stopped"

# 4b. boot a COPY of HRMS against a scratch DB on scratch port 18096
# (HRMS resolves its DB relative to its own file, so the copy is self-contained.)
echo "== 4b. boot HRMS copy on port $HRMS_PORT against scratch DB =="
tar -xzf "$HRMS_TAR" -C "$SCRATCH" && echo "hrms extract ok" || { echo "hrms extract FAILED"; FAIL="$FAIL hrms-extract"; }
cp "$HRMS_SNAP" "$SCRATCH/hrms/data/hrms.db"
cd "$SCRATCH/hrms"
HRMS_PORT=$HRMS_PORT python3 app.py > "$SCRATCH/hrms-app.log" 2>&1 &
HRMS_PID=$!
HRMS_CODE="000"
for _ in $(seq 1 30); do
    HRMS_CODE=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$HRMS_PORT/healthz" 2>/dev/null || echo 000)
    [ "$HRMS_CODE" = "200" ] && break
    sleep 1
done
echo "HRMS scratch /healthz: HTTP $HRMS_CODE (pid $HRMS_PID)"
[ "$HRMS_CODE" = "200" ] || { echo "HRMS scratch boot FAILED — last log lines:"; tail -n 20 "$SCRATCH/hrms-app.log"; FAIL="$FAIL hrms-boot"; }
kill "$HRMS_PID" 2>/dev/null; wait "$HRMS_PID" 2>/dev/null
echo "HRMS scratch app stopped"

# 5. cleanup: delete scratch data, keep the log
echo "== 5. cleanup =="
cd /
rm -rf "$SCRATCH"
[ -d "$SCRATCH" ] && echo "scratch cleanup FAILED" || echo "scratch dir removed; log kept at $LOG"

if [ -z "$FAIL" ]; then echo "RESULT: PASS — restore rehearsal $STAMP"; exit 0;
else echo "RESULT: FAIL —$FAIL"; exit 1; fi
