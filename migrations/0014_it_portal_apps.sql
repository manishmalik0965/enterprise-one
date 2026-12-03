-- 0014_it_portal_apps.sql
-- IT portal tiles (2026-11-18, Manish order): the six ITSM / knowledge
-- pages become launchable tiles in My Apps, with the sidebar glyph as
-- the tile icon — same pattern as the IT Helpdesk tile (migration
-- 0012). The tile opens https://enterprise.knkptravels.com/?page=<name>,
-- which the shell honours after sign-in. Runs on SQLite and PostgreSQL.
-- Additive / idempotent: the column add runs once (db_init adds it the
-- same way for fresh boots — migrate.py runs BEFORE the first boot of
-- the new code, so it never sees a duplicate column); each INSERT only
-- fires when no row with that name exists (the apps table has no UNIQUE
-- on name, so ON CONFLICT cannot be used); the IT Helpdesk icon is set
-- only when it is still empty. No other catalogue row is touched.
ALTER TABLE apps ADD COLUMN icon TEXT;
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon)
SELECT '3a2c9fa4-21fc-4526-b209-ddb08bb7c490', 'IT Support', 'portal', 'https://enterprise.knkptravels.com/?page=IT%20Support', 'Manage incidents, service requests and IT support operations.', 'active', '2026-11-18T00:00:00Z', '◷'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='IT Support');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon)
SELECT '03a02f5f-2f7f-4671-b9e0-9b9c5f12c134', 'Problem Management', 'portal', 'https://enterprise.knkptravels.com/?page=Problem%20Management', 'Investigate the root cause of recurring incidents and track known errors.', 'active', '2026-11-18T00:00:00Z', '◇'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Problem Management');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon)
SELECT 'cb271711-eab6-4e4b-991e-3e9c766c61d2', 'Change Management', 'portal', 'https://enterprise.knkptravels.com/?page=Change%20Management', 'Plan, approve and implement changes with risk and backout plans.', 'active', '2026-11-18T00:00:00Z', '⇄'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Change Management');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon)
SELECT 'f0849651-bb35-4909-9a99-62197ceecdd3', 'Queues', 'portal', 'https://enterprise.knkptravels.com/?page=Queues', 'Team queues for tickets and incidents: members, auto-assignment rules and escalation.', 'active', '2026-11-18T00:00:00Z', '▤'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Queues');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon)
SELECT '3a08f2ea-806f-43ec-be45-9317230b3d3a', 'SLA Policies', 'portal', 'https://enterprise.knkptravels.com/?page=SLA%20Policies', 'Response and resolution targets per queue, priority and category.', 'active', '2026-11-18T00:00:00Z', '◷'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='SLA Policies');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon)
SELECT 'dc074096-b424-493b-96d4-5d31cb55fee7', 'Knowledge Base', 'portal', 'https://enterprise.knkptravels.com/?page=Knowledge%20Base', 'Find IT guides, troubleshooting articles and self-service help.', 'active', '2026-11-18T00:00:00Z', '▤'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Knowledge Base');
UPDATE apps SET icon='◷' WHERE name='IT Helpdesk' AND (icon IS NULL OR icon='');
