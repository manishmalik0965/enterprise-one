-- 0011_add_oidc_sub.sql
-- OIDC sign-in via Keycloak (k1-oidc, IDP-PLAN §3, 2026-11-17).
-- users.oidc_sub stores the Keycloak subject claim for the OIDC login
-- (later back-channel logout, v1.1); nullable, never used for auth.
-- Plus the two system_settings rows the OIDC code reads per request:
-- oidc_enabled=1 (kill-switch, §3.8 — set to 0 to hide the Keycloak
-- button and 503 the OIDC routes with no restart) and
-- oidc_mfa_required_roles (roles that must arrive with 'otp' in the ID
-- token's amr claim; mirrors MFA_ENFORCED_ROLES).
-- Plain DDL that runs on BOTH backends (SQLite + PostgreSQL).
CREATE TABLE IF NOT EXISTS system_settings(setting_key TEXT PRIMARY KEY, setting_value TEXT, updated_by TEXT, updated_at TEXT);
ALTER TABLE users ADD COLUMN oidc_sub TEXT;
INSERT INTO system_settings (setting_key, setting_value, updated_by, updated_at) VALUES ('oidc_enabled', '1', 'oidc-migration', '2026-11-17T00:00:00Z') ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO system_settings (setting_key, setting_value, updated_by, updated_at) VALUES ('oidc_mfa_required_roles', 'platform_admin,it_support,approver', 'oidc-migration', '2026-11-17T00:00:00Z') ON CONFLICT (setting_key) DO NOTHING;
