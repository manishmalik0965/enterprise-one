-- 0007_i4_catalog_knowledge_attachments.sql
-- I4 (2026-11-15, ITSM parity: knowledge integration + service catalog +
-- attachments). Runs on BOTH backends via migrate.py (plain CREATE TABLE
-- IF NOT EXISTS / CREATE INDEX IF NOT EXISTS / ALTER TABLE ADD COLUMN —
-- no backend-specific syntax). Additive only; never touches payroll data.
--
-- record_links is SHARED with the J1 ticketing track: same column
-- contract (from_type/from_id/to_type/to_id/link_type/created_by/
-- created_at, id first per E1 convention) and CREATE TABLE IF NOT EXISTS,
-- so whichever track's migration lands first wins and the other is a
-- no-op. The application also creates these tables from SCHEMA at
-- startup, so a fresh database gets them either way; this migration is
-- what upgrades an existing database.
--
-- NOTE (deliberate): helpdesk_tickets.catalog_item_id is NOT altered
-- here. deploy.sh never runs migrate.py — the live path for a new
-- column is db_init's idempotent ALTER block in app.py (same pattern
-- as access_requests.category_path / users.auth_source), which checks
-- table_columns first. A plain ALTER in this file would FAIL a later
-- manual migrate.py run once the column already exists (migrate.py
-- has no IF NOT EXISTS support for ADD COLUMN on SQLite), and would
-- roll back this whole file. The column is added by db_init at boot.
CREATE TABLE IF NOT EXISTS record_links(id TEXT PRIMARY KEY, from_type TEXT, from_id TEXT, to_type TEXT, to_id TEXT, link_type TEXT, created_by TEXT, created_at TEXT);
CREATE INDEX IF NOT EXISTS idx_record_links_from ON record_links(from_type, from_id);
CREATE INDEX IF NOT EXISTS idx_record_links_to ON record_links(to_type, to_id);
CREATE TABLE IF NOT EXISTS catalog_items(id TEXT PRIMARY KEY, name TEXT UNIQUE, description TEXT, category TEXT, form_fields_json TEXT, approval_workflow_id TEXT, active INTEGER DEFAULT 1, created_by TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS attachments(id TEXT PRIMARY KEY, record_type TEXT, record_id TEXT, filename TEXT, stored_path TEXT, mime TEXT, size_bytes INTEGER, uploaded_by TEXT, created_at TEXT);
CREATE INDEX IF NOT EXISTS idx_attachments_record ON attachments(record_type, record_id);
