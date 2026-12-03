# Enterprise One + HRMS — Backup & Recovery (Layers 5 + 16)

Host: Contabo `169.58.147.238` — `https://enterprise.knkptravels.com`.
E1: `/srv/clients/enterprise-one/` (port 8095, SQLite `data/enterprise-one.db`,
39 tables, WAL mode). HRMS: `/srv/clients/hrms/` (port 8096, SQLite
`data/hrms.db`, 11 tables). Both apps are Python 3 stdlib-only.
The old VPS (`144.24.127.84`) is fallback only and is never touched by
any of this.

## RPO / RTO

- **RPO: 24 hours.** Backups run once daily; worst case, changes made
  since the last 03:30 run are lost.
- **RTO: ~1 hour** for a full restore (decision + extract + snapshot
  restore + service restart + verification). The automated part alone
  was measured at ~3 s in the rehearsal below; the hour covers the
  human steps and checks around it.

## What is backed up

Per run, four artefacts in `/srv/clients/enterprise-one/backups/`:

| Artefact | Contents |
|---|---|
| `e1-<stamp>.tar.gz` | Full E1 service tree |
| `hrms-<stamp>.tar.gz` | Full HRMS service tree |
| `e1-db-<stamp>.db` | E1 DB snapshot via sqlite3 backup API (WAL-aware) |
| `hrms-db-<stamp>.db` | HRMS DB snapshot via sqlite3 backup API (WAL-aware) |

Snapshots are taken with the sqlite3 backup API from a read-only
connection while the services keep running — never a raw `cp` of a live
WAL-mode DB. The tarballs still contain a copy of the live `*.db` file
(as the manual `deploy-backup.sh` pattern does), but that copy is **not**
the restore source: always restore from the `-db-*.db` snapshot, which
is guaranteed consistent.

Excluded from tarballs (verified on every run — a leak fails the run):
`.krb5cc`, `ad-bind-password`, `vpn.env`, any filename containing
`secret` / `password` / `credential`, live `*.db-wal` / `*.db-shm`
sidecars, and the `backups/` directory itself.

## Schedule

- **Daily 03:30 local (CET)** via systemd: `e1-backup.service` +
  `e1-backup.timer` (`/etc/systemd/system/`), `Persistent=true`
  (catches up if the host was down at 03:30).
- Script: `/srv/clients/enterprise-one/backup.sh` (run as root).
- Check: `systemctl list-timers e1-backup.timer`
  — next run after install: **Sat 2026-11-14 03:30 CET**.
- Manual run: `/srv/clients/enterprise-one/backup.sh`
  (exit 0 = all artefacts verified).

## Retention

Keep **14 days**; the script deletes tarballs/snapshots older than
14 days (`-mtime +14`) on every run. The append-only log
`backups/backup.log` is never deleted by retention. One line per run:
date, sizes, entry counts, integrity results, smoke counts, deleted
count, `status=OK` / `status=FAIL:...`.

## Verification (per run, inside the script)

1. Tarball lists cleanly (`tar -tzf`) and contains none of the excluded
   names.
2. `PRAGMA integrity_check` on each snapshot returns exactly `ok`.
3. Smoke counts (`users`, `audit_events`) recorded in the log line.

## Proof so far

- **First automated backup:** 2026-11-13 20:34:58 CET, stamp
  `20261113-203458`, exit 0, ~1 s. E1 tar 888,996 B / 172 entries,
  E1 snapshot 581,632 B, integrity `ok`, users 8, audit 357.
  HRMS tar 36,848 B / 9 entries, HRMS snapshot 106,496 B,
  integrity `ok`, users 5, audit 16. `status=OK`.
- **Restore rehearsal:** 2026-11-13 20:35, `RESULT: PASS` in ~3 s
  (log: `backups/restore-rehearsal-20261113-203519.log`).
  Steps, all in scratch `/tmp/e1-restore-test-20261113-203519`:
  1. Extracted newest E1 tarball — 114 files, `app.py` present.
  2. Restored newest E1 + HRMS snapshots to scratch files.
  3. `integrity_check` = `ok` on both; E1 39 tables / 8 users /
     357 audit events / payroll run `final`; HRMS 11 tables / 5 users /
     16 audit events.
  4. Booted a COPY of E1 against the scratch DB on scratch port
     **18095** — `/healthz` HTTP **200** — then stopped it.
     Booted a COPY of HRMS against its scratch DB on scratch port
     **18096** — `/healthz` HTTP **200** — then stopped it.
  5. Scratch dir deleted; log kept. Live DBs and live ports
     (8095/8096) were never touched; live services stayed `active`
     and `/healthz` 200 throughout.
  - Re-run any time: `/srv/clients/enterprise-one/restore-rehearsal.sh`

## How to restore (exact commands)

Run as root on Contabo. Pick the stamp you want (list with
`ls -t /srv/clients/enterprise-one/backups/`).

```bash
# 1. Stop the affected service(s) — restores need the writer stopped.
systemctl stop enterprise-one   # and/or: systemctl stop hrms

# 2. Safety copy of the current (broken) DB, just in case.
cp /srv/clients/enterprise-one/data/enterprise-one.db \
   /srv/clients/enterprise-one/data/enterprise-one.db.broken-<stamp>
# (same for /srv/clients/hrms/data/hrms.db if restoring HRMS)

# 3. Restore the DB from the backup-API snapshot (NOT from the tarball's .db).
cp /srv/clients/enterprise-one/backups/e1-db-<stamp>.db \
   /srv/clients/enterprise-one/data/enterprise-one.db
# remove any stale WAL sidecars so the restored DB starts clean:
rm -f /srv/clients/enterprise-one/data/enterprise-one.db-wal \
      /srv/clients/enterprise-one/data/enterprise-one.db-shm
chown ubuntu:ubuntu /srv/clients/enterprise-one/data/enterprise-one.db
chmod 640 /srv/clients/enterprise-one/data/enterprise-one.db

# 4. Verify BEFORE restarting.
sqlite3 /srv/clients/enterprise-one/data/enterprise-one.db "PRAGMA integrity_check;"
sqlite3 /srv/clients/enterprise-one/data/enterprise-one.db \
  "SELECT COUNT(*) FROM users; SELECT COUNT(*) FROM audit_events;"

# 5. Restore code files only if the tree itself is damaged
#    (extract the tarball to a scratch dir first, copy back only what is needed):
mkdir -p /tmp/e1-restore-manual && \
  tar -xzf /srv/clients/enterprise-one/backups/e1-<stamp>.tar.gz -C /tmp/e1-restore-manual
# ... copy needed files, then: chown -R ubuntu:ubuntu <restored paths>

# 6. Restart and verify.
systemctl start enterprise-one   # and/or: systemctl start hrms
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8095/healthz  # expect 200
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8096/healthz  # expect 200
```

## Migration framework (Layer 5)

- Runner: `/srv/clients/enterprise-one/migrate.py` (Python 3 stdlib only).
- Migrations: `/srv/clients/enterprise-one/migrations/` —
  `0001_create_schema_migrations.sql` (creates the ledger table),
  `0002_create_audit_event_time_index.sql` (example: index on
  `audit_events(event_time)`).
- Usage: `python3 migrate.py --db <path> [--dry-run]`
  `--db` is required; there is no default database.
- Safety: refuses the live DB paths unless `--live` is also given,
  and even then only if an E1 DB snapshot exists in `backups/`
  from the last 36 h. Each migration runs in one transaction and is
  recorded in `schema_migrations` (id, applied_at, sha256 checksum);
  on error it rolls back, is not recorded, and the runner stops.
  Re-runs skip applied migrations.
- **Live schema is unchanged by this work.** Tested 2026-11-13 on a
  scratch copy of the live DB: dry-run listed 2 pending; apply
  recorded both (`0001_…`, `0002_…`) and created the index; re-run
  reported 0 pending; a deliberately broken `0003` rolled back
  cleanly (its partial table did not survive, migration not recorded);
  `--db <live path>` without `--live` was refused (exit 2), and the
  live DB still has 39 tables, no `schema_migrations` table.
- **Do NOT migrate the live DB to PostgreSQL** — that is a separate
  owner decision; this framework is SQLite only.
- **Do NOT run `migrate.py --live` without a fresh backup first.**
  The 2026-10 payroll is FINAL — no migration may touch payroll data.

## Files

| Path (Contabo) | Local copy |
|---|---|
| `/srv/clients/enterprise-one/backup.sh` | `~/workspace/enterprise-one-build/backup.sh` |
| `/srv/clients/enterprise-one/restore-rehearsal.sh` | `~/workspace/enterprise-one-build/restore-rehearsal.sh` |
| `/srv/clients/enterprise-one/migrate.py` | `~/workspace/enterprise-one-build/migrate.py` |
| `/srv/clients/enterprise-one/migrations/0001_…sql`, `0002_…sql` | `~/workspace/enterprise-one-build/migrations/` |
| `/etc/systemd/system/e1-backup.service`, `e1-backup.timer` | `~/workspace/enterprise-one-build/e1-backup.*` |
| `/srv/clients/enterprise-one/BACKUP.md` (this file) | `~/workspace/enterprise-one-build/BACKUP.md` |
| `/srv/clients/enterprise-one/backups/` (artefacts + logs) | — |
