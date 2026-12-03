-- 0008_i5_cmdb_analytics.sql
-- I5 (2026-11-15, ITSM parity J5): CMDB-lite tables + incident CMDB links.
-- Additive only: three new tables and two nullable columns on incidents.
-- Fresh DBs also get the tables from the SCHEMA string in app.py, and
-- db_init() adds the incident columns behind a table_columns() guard,
-- so applying this file twice (or after a boot) is a no-op via the
-- schema_migrations ledger. No existing data is changed. No SMTP/email.
CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY, asset_tag TEXT UNIQUE, name TEXT, type TEXT, status TEXT DEFAULT 'active', owner_user_id TEXT, location TEXT, device_id TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS services(id TEXT PRIMARY KEY, name TEXT UNIQUE, description TEXT, owner_user_id TEXT, criticality TEXT DEFAULT 'medium', created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS asset_links(id TEXT PRIMARY KEY, asset_id TEXT, service_id TEXT, created_by TEXT, created_at TEXT);
ALTER TABLE incidents ADD COLUMN service_id TEXT;
ALTER TABLE incidents ADD COLUMN asset_id TEXT;
