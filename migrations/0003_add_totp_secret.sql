-- 0003_add_totp_secret.sql
-- Layer 6 (MFA): TOTP shared secret per user. Stored as base32 text;
-- NULL/empty means never enrolled. mfa_enabled (existing flag) is only
-- set to 1 after the user confirms enrolment with a valid code, so a
-- half-finished enrolment can never lock anyone out.
-- One change per file. Does not touch payroll data.
ALTER TABLE users ADD COLUMN totp_secret TEXT;
