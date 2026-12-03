-- 0006_sla_policies_and_timers.sql
-- I3 SLA engine (2026-11-15, ITSM parity track J3): SLA policies + due-time /
-- breach / pause columns on helpdesk_tickets and incidents. Additive only;
-- the same statements run on SQLite and PostgreSQL.
-- Policy matching (see sla_match_policy in app.py): most specific active
-- policy wins — record_type+priority+category > record_type+category >
-- record_type+priority > record_type-only (priority/category NULL = any).
-- NOTE (deploy): run migrate.py BEFORE restarting with the new code —
-- the create/PUT handlers reference the new columns.
-- NOTE (v1 limitation): on_hold pauses the breach sweep (sla_paused=1)
-- but due times are NOT shifted; the pause is recorded in audit_events.
CREATE TABLE IF NOT EXISTS sla_policies (
  id TEXT PRIMARY KEY,
  name TEXT UNIQUE,
  record_type TEXT NOT NULL,
  priority TEXT,
  category TEXT,
  response_mins INTEGER NOT NULL,
  resolution_mins INTEGER NOT NULL,
  active INTEGER DEFAULT 1,
  created_by TEXT,
  created_at TEXT,
  updated_at TEXT
);
ALTER TABLE helpdesk_tickets ADD COLUMN sla_response_due TEXT;
ALTER TABLE helpdesk_tickets ADD COLUMN sla_resolution_due TEXT;
ALTER TABLE helpdesk_tickets ADD COLUMN sla_breached INTEGER DEFAULT 0;
ALTER TABLE helpdesk_tickets ADD COLUMN sla_paused INTEGER DEFAULT 0;
ALTER TABLE helpdesk_tickets ADD COLUMN sla_first_response_at TEXT;
ALTER TABLE incidents ADD COLUMN sla_response_due TEXT;
ALTER TABLE incidents ADD COLUMN sla_resolution_due TEXT;
ALTER TABLE incidents ADD COLUMN sla_breached INTEGER DEFAULT 0;
ALTER TABLE incidents ADD COLUMN sla_paused INTEGER DEFAULT 0;
ALTER TABLE incidents ADD COLUMN sla_first_response_at TEXT;
CREATE INDEX IF NOT EXISTS idx_sla_policies_match ON sla_policies(record_type, priority, category, active);
CREATE INDEX IF NOT EXISTS idx_helpdesk_sla_breached ON helpdesk_tickets(sla_breached, status);
CREATE INDEX IF NOT EXISTS idx_incidents_sla_breached ON incidents(sla_breached, status);
