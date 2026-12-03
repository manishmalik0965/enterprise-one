-- 0009_add_meshcentral_remote_fields.sql
-- I6 (2026-11-15): MeshCentral E1-side integration (E1 code only — no
-- MeshCentral server is installed by this track).
-- Additive only, one change per file pattern (see 0003):
--   devices.mesh_node_id   TEXT, nullable — MeshCentral node id for the
--                            device (base64 SHA384 id from the agent).
--                            NULL/empty = not enrolled in MeshCentral.
--   remote_sessions.launch_url TEXT, nullable — the MeshCentral viewer
--                            URL minted with the session (NULL when no
--                            MeshCentral base URL is configured or the
--                            device has no node id; the session then
--                            behaves exactly as the agent-relay session).
-- Runs on both backends (plain ALTER TABLE ADD COLUMN). Never touches
-- payroll data. Safe to re-run: migrate.py records it in
-- schema_migrations; db_init also adds the columns idempotently at boot.
ALTER TABLE devices ADD COLUMN mesh_node_id TEXT;
ALTER TABLE remote_sessions ADD COLUMN launch_url TEXT;
