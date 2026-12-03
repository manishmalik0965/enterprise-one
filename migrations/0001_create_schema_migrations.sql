-- 0001_create_schema_migrations.sql
-- Creates the migration ledger itself. The runner treats "this table
-- does not exist yet" as "nothing applied yet", so this migration is
-- always first on a fresh database.
CREATE TABLE IF NOT EXISTS schema_migrations (
  id TEXT PRIMARY KEY,
  applied_at TEXT NOT NULL,
  checksum TEXT NOT NULL
);
