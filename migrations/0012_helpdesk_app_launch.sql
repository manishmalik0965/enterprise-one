-- 0012_helpdesk_app_launch.sql
-- IT Helpdesk inbuilt app (2026-11-17): point the seeded "IT Helpdesk"
-- catalogue row at the in-portal helpdesk home instead of the
-- https://helpdesk.example.com placeholder from the foundation seed.
-- The row is the front door Manish ordered ("also create IT helpdesk"):
-- launching it opens the SPA with ?page=IT Helpdesk, which the shell
-- honours after sign-in (see loadShellProfile in static/app.js).
-- Additive / idempotent: only the placeholder row is touched — a row a
-- platform admin already re-pointed is left alone. No SLA policies are
-- seeded here (that is Manish's call); tickets keep no due times until
-- a policy exists. Runs on SQLite and PostgreSQL.
UPDATE apps SET launch_url='https://enterprise.knkptravels.com/?page=IT%20Helpdesk', sso_type='portal'
WHERE name='IT Helpdesk' AND launch_url LIKE '%example.com%';
