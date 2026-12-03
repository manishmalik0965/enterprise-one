# Enterprise One — foundation build (v0.2-foundation)

Working portal + IT console built from the design pack in `docs/`
(14 markdown files, supplied unmodified).

## What works now
- Sign-in (local demo accounts, pbkdf2 hashes, HttpOnly session cookie,
  CSRF token, idle timeout, login rate limiting, session revocation)
- App catalogue (only apps assigned to the signed-in user) + launch audit
- Web-category access requests: employee submits → approver approves/rejects
  → provisioning job against an allowlisted group only → verification →
  active → automatic expiry + revocation (mock directory, idempotent jobs)
- Category policies (allow/block/warn, priority)
- Device inventory (enrolled, OS, online state, agent version, eligibility)
- Remote sessions: audited, short-lived (15 min) tickets, view-only
  unless the user holds Remote Controller; password step-up required.
  **No screen is streamed in this build — the remote engine is not
  connected, and no VNC/RDP port is exposed.**
- Audit trail for login, launches, requests, decisions, provisioning,
  remote sessions and denials (no passwords or tokens are logged)
- Integration health page that honestly reports mock / not-configured status

## What is NOT real yet (do not claim otherwise)
- No Entra ID / corporate IdP connection (local demo accounts only)
- No real Active Directory, LDAP, or domain controller connection
- No web-filter vendor connection — membership here filters nothing
- No remote-access engine, no screen streaming, no recording, no keylogging
- Seed app launch URLs are placeholders

Production requires the gate in `docs/11_Security_Privacy_and_Threat_Model.md`:
real IdP, lab-tested connector with delegated least-privilege rights,
approved web-filter and remote-engine vendors, privacy/legal notice,
backups and rollback rehearsal.

## Running
- Service: `enterprise-one.service` (systemd, user ubuntu)
- Port: 127.0.0.1:8095 (localhost only; public route via the main
  Cloudflare tunnel, hostname enterprise.blackgrass.xyz)
- Data: `data/enterprise-one.db` (SQLite, local disk only)
- Logs: `journalctl -u enterprise-one -f`
- Direct run: `python3 app.py --port 8095`

## Demo accounts
Given privately to the owner at handover. Change them (Admin → change
password, or replace with a real IdP) before any real use. Roles:
admin = platform_admin, it = it_support, employee = employee,
approver = approver, auditor = auditor.

## Layout
- `app.py` — backend (stdlib only, no build step)
- `static/` — frontend (vanilla JS, no framework)
- `docs/` — the supplied design pack, unmodified
- `data/` — SQLite database and logs (created at runtime, not shipped)
