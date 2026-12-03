-- 0002_create_audit_event_time_index.sql
-- Example / second migration: a safe, idempotent index on the audit
-- log's event_time (used by audit listing and retention queries).
-- Pattern for future migrations: one change per file, IF NOT EXISTS /
-- IF EXISTS where possible, never touching payroll data.
CREATE INDEX IF NOT EXISTS idx_audit_events_event_time
  ON audit_events(event_time);
