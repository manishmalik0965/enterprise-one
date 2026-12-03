-- 0004_i1_ticketing_core.sql
-- I1 (2026-11-15): Ticketing core — problems, changes, record comments,
-- record links. Additive only: four new tables, no existing table is
-- altered. Mirrors the CREATE TABLE IF NOT EXISTS entries in app.py's
-- SCHEMA (boot creates them on a fresh database; this migration records
-- them in the schema_migrations ledger for deploy-time verification).
-- Pattern per migrations/0002: one change per file, IF NOT EXISTS.
CREATE TABLE IF NOT EXISTS problems (
  id TEXT PRIMARY KEY,
  problem_key TEXT UNIQUE,
  title TEXT,
  description TEXT,
  status TEXT DEFAULT 'new',
  priority TEXT,
  owner TEXT,
  root_cause TEXT,
  created_by TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS changes (
  id TEXT PRIMARY KEY,
  change_key TEXT UNIQUE,
  title TEXT,
  description TEXT,
  type TEXT,
  status TEXT DEFAULT 'draft',
  risk TEXT,
  implementation_plan TEXT,
  backout_plan TEXT,
  scheduled_start TEXT,
  scheduled_end TEXT,
  requested_by TEXT,
  approver TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS record_comments (
  id TEXT PRIMARY KEY,
  record_type TEXT,
  record_id TEXT,
  author_id TEXT,
  body TEXT,
  visibility TEXT DEFAULT 'public',
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS record_links (
  id TEXT PRIMARY KEY,
  from_type TEXT,
  from_id TEXT,
  to_type TEXT,
  to_id TEXT,
  link_type TEXT,
  created_by TEXT,
  created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_record_comments_record
  ON record_comments(record_type, record_id);
CREATE INDEX IF NOT EXISTS idx_record_links_from
  ON record_links(from_type, from_id);
CREATE INDEX IF NOT EXISTS idx_record_links_to
  ON record_links(to_type, to_id);
