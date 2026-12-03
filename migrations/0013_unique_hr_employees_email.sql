-- 0013_unique_hr_employees_email.sql
-- Human bug sweep v2 (2026-11-17): the code-level 409 on duplicate
-- employee emails was already proven, but nothing in the schema stopped
-- two rows with the same email from landing by another path. Enforce it
-- in the database: a case-insensitive UNIQUE index on hr_employees.email.
-- Pre-checked 2026-11-17: zero duplicate emails in the live E1 DB, so
-- the index builds cleanly. Runs on SQLite and PostgreSQL.
CREATE UNIQUE INDEX IF NOT EXISTS idx_hr_employees_email_lower ON hr_employees (lower(email));
