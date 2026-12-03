#!/usr/bin/env python3
"""MeshCentral -> E1 audit mirror (I6, 2026-11-15).

Reads MeshCentral session events from its event store and mirrors them
into E1 `audit_events` (actor, target device, mode, start/end, result),
flagging any MeshCentral session with NO live E1 ticket as a rogue
session (audit row `mesh_session_rogue`, result `denied`, plus a
`notification_events` row for every platform_admin).

STATUS: the real MeshCentral server is NOT installed (track I6 is E1-side
code only). This module therefore runs against a STUB event source in
this track: a local JSON fixture file (E1_MESH_EVENTS_FILE) or a tiny
stub HTTP server serving the same JSON (E1_MESH_EVENTS_URL). The event
shape is the stub's shape (see tests/mesh_events_stub.json); the real
MeshCentral PostgreSQL event store has a different row shape, so the
reader WILL need a real-store adapter before it ever runs against a
live MeshCentral — the mirror/rogue logic below is the part that is
already real and tested.

Event shape (stub):
    {"event_id": str, "type": "session_started" | "session_ended" |
     "agent_heartbeat", "mesh_user": str (email or username),
     "node_id": str (MeshCentral node id), "mode": "view" | "control",
     "started_at": ISO-8601, "ended_at": ISO-8601,
     "online_status": str, "agent_version": str}

Rules:
  * Dedupe: an event already mirrored (an audit_events row whose detail
    carries `mesh_event=<event_id>`) is skipped, so re-running the sync
    never double-writes audit rows or rogue notifications.
  * Live-ticket correlation: a session_started event is "covered" only
    by a remote_sessions row for the same device with status='active'
    whose [created_at, expires_at] window contains the event's
    started_at. When the MeshCentral user maps to an E1 user by email,
    the ticket must belong to that user; when the user does not map to
    any E1 user, any live ticket for the device covers the session
    (device-level correlation — the username cannot be matched).
  * Rogue: a session_started event with no covering ticket writes
    `mesh_session_rogue` (result `denied`, reason `no_live_ticket`)
    and one notification_events row per platform_admin user
    (category `remote_access`). No screen content, no keystrokes and
    no recordings are stored anywhere in this flow.
  * Heartbeats update devices.online_status / agent_version only; they
    write no audit row.
  * The sync switch is the system_settings key `meshcentral_sync_enabled`
    (0/1, default 0 = off). The CLI runs only when it is 1 unless
    --force is given (explicit operator run); --dry-run reports counts
    without writing anything. The on-demand API endpoint
    POST /api/v1/remote-sessions/mesh-sync enforces the same switch
    when it reads the configured source, but an explicit `events` array
    in the request body always runs (explicit operator action).

Usage (on Contabo, scratch DB only unless --live):
    python3 remote_mesh_sync.py --pg-dbname e1_i6_scratch --force
    python3 remote_mesh_sync.py --pg-dbname e1_i6_scratch \\
        --events-file tests/mesh_events_stub.json --force
    python3 remote_mesh_sync.py --db /path/to/copy.db --events-file x.json

SAFETY: refuses the live PostgreSQL databases (enterprise_one, hrms)
and the live SQLite path unless --live is also given. Never touches
Keycloak, HRMS payroll, or any live service. No credentials are read
or printed here beyond the PG credentials file db.py already uses.
"""

import argparse
import json
import os
import sys
import urllib.request
import uuid
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db import Database  # noqa: E402

LIVE_PG_DBNAMES = ("enterprise_one", "hrms")
LIVE_SQLITE_PATH = "/srv/clients/enterprise-one/data/enterprise-one.db"
DEFAULT_SQLITE_PATH = LIVE_SQLITE_PATH
SESSION_EVENT_TYPES = ("session_started", "session_ended")


def now_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def new_id():
    return str(uuid.uuid4())


def _parse_time(value):
    """ISO-8601 (with Z) -> aware datetime, or None when unparseable."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None


def load_events(source_file=None, source_url=None):
    """Load a stub event list from a JSON file or a stub HTTP server.

    Accepts either a bare JSON list or {"events": [...]}. Returns None
    when no source is given (caller reports "not configured").
    """
    raw = None
    if source_file:
        with open(source_file, encoding="utf-8") as fh:
            raw = json.load(fh)
    elif source_url:
        req = urllib.request.Request(source_url, headers={"User-Agent": "EnterpriseOne-MeshSync/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    else:
        return None
    if isinstance(raw, dict):
        raw = raw.get("events", [])
    if not isinstance(raw, list):
        raise ValueError("MeshCentral event source must be a JSON list (or {\"events\": [...]})")
    return raw


def event_source_from_env():
    """(source_file, source_url) from the environment, or (None, None)."""
    return (os.environ.get("E1_MESH_EVENTS_FILE") or None,
            os.environ.get("E1_MESH_EVENTS_URL") or None)


class Syncer:
    """Mirror + rogue-flag logic over a q(sql, params, one=) callable.

    `q` is app.py's q() when called from the API endpoint, or the
    Database-backed wrapper built by main() for the CLI. `dry_run`
    reports counts without writing any row.
    """

    def __init__(self, q, dry_run=False):
        self.q = q
        self.dry_run = dry_run

    # -- settings ------------------------------------------------------
    def sync_enabled(self):
        try:
            row = self.q("SELECT setting_value FROM system_settings WHERE setting_key=?",
                         ("meshcentral_sync_enabled",), one=True)
        except Exception:
            return False
        if not row:
            return False
        try:
            val = json.loads(row["setting_value"])
        except Exception:
            val = row["setting_value"]
        return val is True or val == 1 or val == "1"

    # -- writes (no-ops under --dry-run) --------------------------------
    def _audit(self, actor_type, actor_id, action, target_id, result, reason, detail):
        if self.dry_run:
            return
        self.q("INSERT INTO audit_events VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
               (new_id(), now_iso(), actor_type, actor_id, action, "device",
                target_id, result, reason, "", "enterprise-one", detail[:2000]))

    def _notify_admins(self, title, body):
        if self.dry_run:
            return 0
        admins = self.q("SELECT id FROM users WHERE role='platform_admin' AND status='active'")
        for admin in admins:
            self.q("INSERT INTO notification_events VALUES (?,?,?,?,?,?,?)",
                   (new_id(), admin["id"], title, body, "remote_access", None, now_iso()))
        return len(admins)

    # -- lookups ---------------------------------------------------------
    def _resolve_actor(self, mesh_user):
        """(actor_type, actor_id) for a MeshCentral username.

        An email that matches an E1 user maps to that user; anything
        else stays a MeshCentral-side actor id (the username itself).
        """
        mesh_user = (mesh_user or "").strip()
        if "@" in mesh_user:
            row = self.q("SELECT id FROM users WHERE LOWER(email)=LOWER(?)",
                         (mesh_user,), one=True)
            if row:
                return "user", row["id"]
        return "meshcentral", mesh_user or "unknown"

    def _live_ticket(self, device, actor_id, started_at):
        """The live E1 ticket covering a MeshCentral session, or None.

        The ticket must be for this device, status='active', and its
        [created_at, expires_at] window must contain the session's
        started_at (or now, when the event carries no start time). When
        the MeshCentral user mapped to an E1 user, the ticket must
        belong to that user.
        """
        if not device:
            return None
        rows = self.q("SELECT * FROM remote_sessions WHERE device_id=? AND status='active' "
                      "ORDER BY created_at DESC", (device["id"],))
        moment = started_at or datetime.now(timezone.utc)
        for row in rows:
            try:
                created = _parse_time(row["created_at"])
                expires = _parse_time(row["expires_at"])
            except Exception:
                continue
            if expires is None or moment > expires:
                continue
            if created is not None and moment < created:
                continue
            if actor_id and row["admin_id"] != actor_id:
                continue
            return row
        return None

    def _already_mirrored(self, event_id):
        row = self.q("SELECT COUNT(*) c FROM audit_events WHERE detail LIKE ?",
                     ("%" + "mesh_event=" + event_id + "%",), one=True)
        return bool(row and row["c"])

    # -- one event -------------------------------------------------------
    def sync_one(self, event, counts):
        if not isinstance(event, dict):
            counts["skipped"] += 1
            return
        event_id = str(event.get("event_id") or "").strip()
        etype = event.get("type")
        node_id = str(event.get("node_id") or "").strip()
        if not event_id or etype not in SESSION_EVENT_TYPES + ("agent_heartbeat",):
            counts["skipped"] += 1
            return
        device = None
        if node_id:
            device = self.q("SELECT * FROM devices WHERE mesh_node_id=?", (node_id,), one=True)
        if self._already_mirrored(event_id):
            counts["skipped"] += 1
            return
        mesh_user = str(event.get("mesh_user") or "")
        mode = event.get("mode") or "view"
        started = _parse_time(event.get("started_at") or event.get("event_time"))
        asset = device["asset_tag"] if device else "unknown-device"
        detail_base = "mesh_event=%s node=%s device=%s mode=%s mesh_user=%s" % (
            event_id, node_id or "?", asset, mode, mesh_user or "?")
        if etype == "agent_heartbeat":
            if device:
                # Idempotent: a heartbeat that changes nothing is a
                # no-op (skipped), not a second "heartbeat" — heartbeat
                # events write no audit row, so the audit dedupe above
                # cannot see them; the value comparison is the dedupe.
                new_status = event.get("online_status") or device["online_status"]
                new_version = event.get("agent_version") or device["agent_version"]
                if new_status == device["online_status"] and new_version == device["agent_version"]:
                    counts["skipped"] += 1
                else:
                    self.q("UPDATE devices SET online_status=?, agent_version=? WHERE id=?",
                           (new_status, new_version, device["id"]))
                    counts["heartbeat"] += 1
            else:
                counts["skipped"] += 1
            return
        actor_type, actor_id = self._resolve_actor(mesh_user)
        ticket = self._live_ticket(device, actor_id if actor_type == "user" else None, started)
        if etype == "session_started":
            if device and ticket:
                self._audit(actor_type, actor_id, "mesh_session_started", device["id"],
                            "ok", "", detail_base + " ticket=%s" % ticket["id"])
                counts["mirrored"] += 1
            else:
                self._audit(actor_type, actor_id, "mesh_session_rogue",
                            device["id"] if device else node_id,
                            "denied", "no_live_ticket", detail_base + " ticket=none")
                self._notify_admins(
                    "Rogue MeshCentral session detected",
                    "MeshCentral session by %s on %s (%s) at %s had no live E1 ticket."
                    % (mesh_user or "unknown user", asset, mode,
                       event.get("started_at") or event.get("event_time") or "unknown time"))
                counts["rogue"] += 1
            return
        # session_ended: mirror the close (a close with no live ticket is
        # still a fact about the device — it is mirrored, not flagged;
        # the rogue flag belongs to the session start).
        self._audit(actor_type, actor_id, "mesh_session_ended",
                    device["id"] if device else node_id,
                    "ok", "", detail_base + " ticket=%s" % (ticket["id"] if ticket else "none"))
        counts["mirrored"] += 1

    def sync_events(self, events):
        counts = {"mirrored": 0, "rogue": 0, "heartbeat": 0, "skipped": 0, "errors": 0}
        for event in events or []:
            try:
                self.sync_one(event, counts)
            except Exception as exc:  # one bad event must not kill the run
                counts["errors"] += 1
                print("mesh-sync: event %r failed: %s" % (event, exc), file=sys.stderr)
        return counts


def _make_q(sqlite_path, pg_dbname):
    """q() wrapper over db.Database, mirroring app.py's q()."""
    if pg_dbname:
        os.environ["E1_PG_DBNAME"] = pg_dbname
    db = Database(sqlite_path, "enterprise_one", "E1_DB_BACKEND", "E1_PG_DBNAME")
    def q(sql, params=(), one=False):
        cur = db.execute(sql, params)
        rows = cur.fetchall()
        db.commit()
        if one:
            return rows[0] if rows else None
        return rows
    return q


def main(argv=None):
    ap = argparse.ArgumentParser(description="Mirror MeshCentral session events into E1 audit_events.")
    ap.add_argument("--db", default=None, help="SQLite DB file (default: live path — refused without --live)")
    ap.add_argument("--pg-dbname", default=None, help="PostgreSQL database name")
    ap.add_argument("--events-file", default=None, help="Stub event JSON file (default: $E1_MESH_EVENTS_FILE)")
    ap.add_argument("--events-url", default=None, help="Stub event JSON URL (default: $E1_MESH_EVENTS_URL)")
    ap.add_argument("--dry-run", action="store_true", help="Report counts without writing anything")
    ap.add_argument("--force", action="store_true", help="Run even when meshcentral_sync_enabled is 0")
    ap.add_argument("--live", action="store_true", help="Allow the live database (never in this track)")
    args = ap.parse_args(argv)

    backend = os.environ.get("E1_DB_BACKEND", "sqlite").strip().lower()
    pg_dbname = args.pg_dbname or os.environ.get("E1_PG_DBNAME") or ""
    sqlite_path = args.db or os.environ.get("E1_DB_PATH") or DEFAULT_SQLITE_PATH
    if backend == "postgres":
        if pg_dbname in LIVE_PG_DBNAMES and not args.live:
            print("mesh-sync: REFUSED: %s is a LIVE PostgreSQL database. Re-run with --live "
                  "(and only after a backup exists)." % pg_dbname, file=sys.stderr)
            return 2
        if not pg_dbname:
            print("mesh-sync: --pg-dbname (or $E1_PG_DBNAME) is required in postgres mode.",
                  file=sys.stderr)
            return 2
    else:
        if os.path.realpath(sqlite_path) == os.path.realpath(LIVE_SQLITE_PATH) and not args.live:
            print("mesh-sync: REFUSED: %s is the LIVE database. Re-run with --live "
                  "(and only after a backup exists)." % sqlite_path, file=sys.stderr)
            return 2
        if not os.path.isfile(sqlite_path):
            print("mesh-sync: database file does not exist: %s" % sqlite_path, file=sys.stderr)
            return 2

    source_file = args.events_file or os.environ.get("E1_MESH_EVENTS_FILE") or None
    source_url = args.events_url or os.environ.get("E1_MESH_EVENTS_URL") or None
    try:
        events = load_events(source_file, source_url)
    except Exception as exc:
        print("mesh-sync: cannot read event source: %s" % exc, file=sys.stderr)
        return 2
    if events is None:
        print("mesh-sync: no event source configured "
              "(set E1_MESH_EVENTS_FILE or E1_MESH_EVENTS_URL); nothing synced.")
        return 0

    q = _make_q(sqlite_path, pg_dbname)
    syncer = Syncer(q, dry_run=args.dry_run)
    if not args.force and not args.dry_run and not syncer.sync_enabled():
        print("mesh-sync: meshcentral_sync_enabled is 0 — sync is off. "
              "Enable it in system_settings or re-run with --force.")
        return 0
    counts = syncer.sync_events(events)
    print("mesh-sync: mirrored=%d rogue=%d heartbeat=%d skipped=%d errors=%d%s"
          % (counts["mirrored"], counts["rogue"], counts["heartbeat"],
             counts["skipped"], counts["errors"],
             " (dry run — nothing written)" if args.dry_run else ""))
    return 1 if counts["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
