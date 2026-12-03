-- 0005_i2_queues.sql
-- I2 (2026-11-15): queues + assignment + escalation (ITSM parity, J2).
-- New tables (queues, queue_members, assign_rules, escalation_rules)
-- plus additive queue_id / assigned_to columns on the ITSM tables.
-- Additive only: no existing table or column is changed or dropped.
-- Runs on SQLite and PostgreSQL (plain CREATE TABLE IF NOT EXISTS /
-- ALTER TABLE ADD COLUMN; migrate.py records the file, so re-runs are
-- a no-op). NOTE the deploy ordering: run migrate.py BEFORE the first
-- boot of the new code — db_init also adds these columns on boot (the
-- auth_source pattern), so a migrate run after that first boot would
-- fail on the duplicate column, exactly as 0003 (totp_secret) behaves
-- today. Either path alone is correct; do not run both.
CREATE TABLE IF NOT EXISTS queues(id TEXT PRIMARY KEY, name TEXT UNIQUE, description TEXT, default_assignee_group TEXT, created_by TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS queue_members(id TEXT PRIMARY KEY, queue_id TEXT, user_id TEXT, member_role TEXT DEFAULT 'member', joined_at TEXT, UNIQUE(queue_id, user_id));
CREATE TABLE IF NOT EXISTS assign_rules(id TEXT PRIMARY KEY, queue_id TEXT, match_category TEXT, match_priority TEXT, strategy TEXT, target_user_id TEXT, last_assigned_user_id TEXT, active INTEGER DEFAULT 1, created_by TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS escalation_rules(id TEXT PRIMARY KEY, queue_id TEXT, trigger TEXT, age_mins INTEGER, from_priority TEXT, to_priority TEXT, escalate_to_queue_id TEXT, escalate_to_user_id TEXT, active INTEGER DEFAULT 1, created_by TEXT, created_at TEXT, updated_at TEXT);
ALTER TABLE helpdesk_tickets ADD COLUMN queue_id TEXT;
ALTER TABLE incidents ADD COLUMN queue_id TEXT;
ALTER TABLE incidents ADD COLUMN assigned_to TEXT;
