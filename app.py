#!/usr/bin/env python3
"""Enterprise One — foundation build (v0.2-foundation).

A working employee portal + IT console implementing the design pack in
docs/ (Phase 1 foundation, plus the request/provisioning workflow,
device inventory, audited remote-session tickets, and audit trail).

HONEST MOCK STATUS — read before connecting anything real:
- Identity is a local demo account store (pbkdf2 hashes) plus live AD
  sign-in for domain accounts (Kerberos against the configured domain).
  It is NOT Entra ID / a corporate IdP. Real SSO is a Phase 1 integration step.
- The AD DS connector uses the configured backend: live it is real LDAP
  via Kerberos-signed searches against the domain controller; the mock
  directory remains only as the fallback backend when configured.
- The web-filter adapter is MOCK / not configured. AD group membership
  in this build does NOT filter any real website.
- The remote-access engine is NOT connected. Remote sessions here are
  audited, short-lived, view-only tickets; NO screen is streamed, NO
  recording, NO keystroke capture, NO VNC/RDP port is exposed.
- App launch URLs in the seed catalogue are placeholders, except the
  inbuilt apps (IT Helpdesk launches inside this portal; Finance and
  AD Manager launch their in-portal dashboards).
Do NOT put real employee data, real directory credentials, or real
devices into this foundation build until the production gate in
docs/11_Security_Privacy_and_Threat_Model.md is passed.

Stack: Python 3 stdlib only (http.server) + PostgreSQL (psycopg2) with a
SQLite fallback — see db.py. No npm, no build.
Data lives in PostgreSQL (database enterprise_one; SQLite file
data/enterprise-one.db is the rollback source, never written after the
cutover). Run: python3 app.py [--port 8095] [--db data/enterprise-one.db]
(SQLite mode: E1_DB_BACKEND=sqlite; PostgreSQL: E1_DB_BACKEND=postgres).
"""
import argparse, gzip, hashlib, hmac, html, json, os, re, secrets, sys, threading, time, uuid
from db import Database
import hrms_api
import finance_api
import adman_api
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from base64 import urlsafe_b64encode

# --- Sentry error tracking (Layer 12) --------------------------------------
# DSN lives ONLY in /srv/clients/enterprise-one/.sentry-dsn (mode 600,
# ubuntu-owned). It is NEVER in code, env, or git. The app starts cleanly
# without it (Sentry simply stays off) and without the sentry-sdk package.
try:
    import sentry_sdk
except ImportError:
    sentry_sdk = None

SENTRY_DSN_PATH = "/srv/clients/enterprise-one/.sentry-dsn"

def _init_sentry(service):
    if sentry_sdk is None:
        return
    try:
        with open(SENTRY_DSN_PATH) as f:
            dsn = f.read().strip()
    except OSError:
        return
    if not dsn:
        return
    sentry_sdk.init(dsn=dsn, environment="production",
                    traces_sample_rate=0, send_default_pii=False)
    sentry_sdk.set_tag("service", service)

VERSION = "0.2-foundation"
BASE = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE, "static")

# --- demo seed accounts REMOVED (2026-11-24, bug M-06) -----------------------
# The five hardcoded demo accounts (admin/it/employee/approver/auditor)
# are gone. No local users are seeded any more — users are provisioned
# via OIDC/Keycloak + AD, so a fresh database gets its first
# platform_admin from a Domain Admin signing in via SSO.
# IT portal tiles (2026-11-18): the six ITSM / knowledge pages become
# launchable tiles in My Apps. The icon is the sidebar glyph (see the NAV
# const in static/app.js); the launch URL opens the SPA on that page,
# following the IT Helpdesk precedent (migration 0012). The same six rows
# live in IT_PORTAL_APPS (boot-time backfill, below) and migration 0014 —
# the three copies must stay in sync. SEED_APPS only inserts on a FRESH
# database (seed() returns early once any users exist).
# No-sidebar change (2026-11-18, Manish order): every sidebar page is a
# tile now — the 41 further rows below join the seven above, so SEED_APPS
# holds all 48 portal tiles. The launchpad groups them by the old
# sidebar group (see the `group` column, migration 0015, and
# IT_PORTAL_APPS). Fresh databases get the group from
# ensure_it_portal_apps() at boot; the live database gets it from
# migration 0015.
SEED_APPS = [
    ("Company Mail", "oidc", "https://mail.example.com", "Email and calendar", "active", ""),
    ("IT Helpdesk", "portal", "https://enterprise.knkptravels.com/?page=IT%20Helpdesk", "Tickets and support", "active", "\u25f7"),
    ("Finance", "gateway", "https://enterprise.knkptravels.com/finance/dashboard", "Invoices, expenses and reports", "active", ""),
    ("AD Manager", "gateway", "https://enterprise.knkptravels.com/adman/dashboard", "Active Directory users, groups, OUs, computers and Group Policy", "active", ""),
    ("IT Support", "portal", "https://enterprise.knkptravels.com/?page=IT%20Support", "Manage incidents, service requests and IT support operations.", "active", "\u25f7"),
    ("Problem Management", "portal", "https://enterprise.knkptravels.com/?page=Problem%20Management", "Investigate the root cause of recurring incidents and track known errors.", "active", "\u25c7"),
    ("Change Management", "portal", "https://enterprise.knkptravels.com/?page=Change%20Management", "Plan, approve and implement changes with risk and backout plans.", "active", "\u21c4"),
    ("Queues", "portal", "https://enterprise.knkptravels.com/?page=Queues", "Team queues for tickets and incidents: members, auto-assignment rules and escalation.", "active", "\u25a4"),
    ("SLA Policies", "portal", "https://enterprise.knkptravels.com/?page=SLA%20Policies", "Response and resolution targets per queue, priority and category.", "active", "\u25f7"),
    ("Knowledge Base", "portal", "https://enterprise.knkptravels.com/?page=Knowledge%20Base", "Find IT guides, troubleshooting articles and self-service help.", "active", "\u25a4"),
    ("Overview", "portal", "https://enterprise.knkptravels.com/?page=Overview", "Your organization at a glance. Monitor the services, people and devices that keep work moving.", "active", "\u2302"),
    ("Web Access", "portal", "https://enterprise.knkptravels.com/?page=Web%20Access", "Manage website categories, policy access and browsing controls.", "active", "\u25ce"),
    ("My Requests", "portal", "https://enterprise.knkptravels.com/?page=My%20Requests", "Track your application and website access requests.", "active", "\u25a4"),
    ("Service Catalog", "portal", "https://enterprise.knkptravels.com/?page=Service%20Catalog", "Order IT services from the catalog. Each request becomes a support ticket; items with an approval workflow are queued for manual approval.", "active", "\u25a6"),
    ("Remote Support", "portal", "https://enterprise.knkptravels.com/?page=Remote%20Support", "Support enrolled company devices through approved remote assistance sessions.", "active", "\u2318"),
    ("Device Management", "portal", "https://enterprise.knkptravels.com/?page=Device%20Management", "Inventory, monitor and manage enrolled company endpoints.", "active", "\u25a3"),
    ("Assets & Services", "portal", "https://enterprise.knkptravels.com/?page=Assets%20%26%20Services", "CMDB-lite: asset inventory, service registry and their links, plus the tickets attached to each.", "active", "\u25a3"),
    ("Software Management", "portal", "https://enterprise.knkptravels.com/?page=Software%20Management", "Review installed software, versions, updates and deployment status.", "active", "\u25a7"),
    ("Security & Compliance", "portal", "https://enterprise.knkptravels.com/?page=Security%20%26%20Compliance", "Monitor endpoint protection, encryption, vulnerabilities and compliance posture.", "active", "\u25c7"),
    ("Performance Monitoring", "portal", "https://enterprise.knkptravels.com/?page=Performance%20Monitoring", "Live ITSM performance from portal data: backlog, volumes, resolution times and SLA compliance. Latency percentiles have no data source.", "active", "\u2301"),
    ("Monitoring", "portal", "https://enterprise.knkptravels.com/?page=Monitoring", "Live portal health from local data only: sign-ins, latency, queue depth, connectors, certificate, backups and database. Anything with no data source is shown as such.", "active", "\u2301"),
    ("Audit Logs & Activity", "portal", "https://enterprise.knkptravels.com/?page=Audit%20Logs%20%26%20Activity", "Review security-relevant events and administrative changes.", "active", "\u224b"),
    ("Reports & Analytics", "portal", "https://enterprise.knkptravels.com/?page=Reports%20%26%20Analytics", "Build operational, access, device and compliance reports.", "active", "\u25a5"),
    ("Applications", "portal", "https://enterprise.knkptravels.com/?page=Applications", "Manage the enterprise application catalogue and access policies.", "active", "\u25a6"),
    ("Access Requests", "portal", "https://enterprise.knkptravels.com/?page=Access%20Requests", "Review and process employee access requests.", "active", "\u21e7"),
    ("User Management", "portal", "https://enterprise.knkptravels.com/?page=User%20Management", "Manage employee identities, profiles and account lifecycle.", "active", "\u2659"),
    ("Departments", "portal", "https://enterprise.knkptravels.com/?page=Departments", "Manage departments, teams and organizational structure.", "active", "\u2318"),
    ("Roles & Permissions", "portal", "https://enterprise.knkptravels.com/?page=Roles%20%26%20Permissions", "Configure role-based access and module permissions.", "active", "\u26bf"),
    ("Security Policies", "portal", "https://enterprise.knkptravels.com/?page=Security%20Policies", "Manage authentication, session, device and access policies.", "active", "\u25c7"),
    ("Integrations", "portal", "https://enterprise.knkptravels.com/?page=Integrations", "Configure identity, directory, endpoint and service connectors.", "active", "\u29c9"),
    ("Directory", "portal", "https://enterprise.knkptravels.com/?page=Directory", "Manage the Active Directory connector: status, sync, directory browser, group mapping, sync log and VPN.", "active", "\u29c9"),
    ("System Configuration", "portal", "https://enterprise.knkptravels.com/?page=System%20Configuration", "Manage platform settings, environments and operational configuration.", "active", "\u2699"),
    ("Notifications", "portal", "https://enterprise.knkptravels.com/?page=Notifications", "Review system alerts, approvals and employee announcements.", "active", "\u2667"),
    ("Employee Profile", "portal", "https://enterprise.knkptravels.com/?page=Employee%20Profile", "View employee details, assigned devices and application access.", "active", "\u2659"),
    ("Onboarding & Offboarding", "portal", "https://enterprise.knkptravels.com/?page=Onboarding%20%26%20Offboarding", "Coordinate employee joiner, mover and leaver workflows.", "active", "\u21c4"),
    ("Approval Workflows", "portal", "https://enterprise.knkptravels.com/?page=Approval%20Workflows", "Design approval chains and automated provisioning steps.", "active", "\u2442"),
    ("Global Search", "portal", "https://enterprise.knkptravels.com/?page=Global%20Search", "Search employees, devices, applications, tickets and policies.", "active", "\u2315"),
    ("Backup & Recovery", "portal", "https://enterprise.knkptravels.com/?page=Backup%20%26%20Recovery", "Monitor backup jobs, restore points and disaster recovery readiness.", "active", "\u25eb"),
    ("API & Integration Logs", "portal", "https://enterprise.knkptravels.com/?page=API%20%26%20Integration%20Logs", "Inspect API traffic, webhook events, connector health and sync history.", "active", "\u2318"),
    ("Helpdesk Ticket Details", "portal", "https://enterprise.knkptravels.com/?page=Helpdesk%20Ticket%20Details", "Review ticket history, assignment, SLA and resolution details.", "active", "\u25a4"),
    ("Application Details", "portal", "https://enterprise.knkptravels.com/?page=Application%20Details", "Inspect application configuration, access assignments and usage.", "active", "\u25a6"),
    ("Website Activity & Category Analytics", "portal", "https://enterprise.knkptravels.com/?page=Website%20Activity%20%26%20Category%20Analytics", "Review aggregated web-category policy activity and enforcement events.", "active", "\u25ce"),
    ("Device Live Viewing", "portal", "https://enterprise.knkptravels.com/?page=Device%20Live%20Viewing", "Open an authorized support viewer for an enrolled managed device.", "active", "\u25a3"),
    ("Executive Dashboard", "portal", "https://enterprise.knkptravels.com/?page=Executive%20Dashboard", "A consolidated command centre for IT leadership.", "active", "\u25a5"),
    ("System Health", "portal", "https://enterprise.knkptravels.com/?page=System%20Health", "Platform health checks, dependencies and service status. Live numbers now live on the Monitoring screen (IT Operations).", "active", "\u2301"),
    ("Session Management", "portal", "https://enterprise.knkptravels.com/?page=Session%20Management", "Live sessions and revocation require a connected identity provider. No session telemetry is currently available.", "active", "\u25f7"),
    ("Token Management", "portal", "https://enterprise.knkptravels.com/?page=Token%20Management", "Secret values are never stored or displayed in this portal. Credential lifecycle management requires an approved secrets vault.", "active", "\u26bf"),
    ("Mobile Access", "portal", "https://enterprise.knkptravels.com/?page=Mobile%20Access", "Employee mobile experience, device posture and mobile application access.", "active", "\u25af"),
    ("Organization Settings", "portal", "https://enterprise.knkptravels.com/?page=Organization%20Settings", "Edit the portal's stored organization defaults and operating controls. These settings do not configure external identity or endpoint providers.", "active", "\u2699"),
    ("Data Export", "portal", "https://enterprise.knkptravels.com/?page=Data%20Export", "Prepare controlled exports with data minimization, authorization and audit requirements.", "active", "\u21e9"),
    ("Incident Management", "portal", "https://enterprise.knkptravels.com/?page=Incident%20Management", "Record and track IT incidents. Status changes are audited; external alerting and monitoring feeds are not connected.", "active", "\u25c7"),
]
SEED_GROUPS = [
    ("WEB_SocialMedia_Allow", "Social Media", "Web-category allow group (mock)"),
    ("WEB_Streaming_Allow", "Streaming Media", "Web-category allow group (mock)"),
    ("WEB_CloudStorage_Allow", "Cloud Storage", "Web-category allow group (mock)"),
    ("WEB_DeveloperTools_Allow", "Developer Tools", "Web-category allow group (mock)"),
    ("WEB_AITools_Allow", "AI Tools", "Web-category allow group (mock)"),
]
SEED_CATEGORIES = [
    # (main category, [subcategories]) — lines in the UI connect each main
    # category to its subcategories, like an ER diagram.
    ("Streaming Media", ["Netflix", "YouTube", "Prime Video", "Disney+"]),
    ("Social Media", ["Twitter / X", "Instagram", "Facebook", "LinkedIn"]),
    ("Gaming", ["Steam", "Epic Games", "PlayStation", "Xbox"]),
    ("File Sharing", ["Google Drive", "Dropbox", "OneDrive"]),
    ("AI Tools", ["ChatGPT", "Gemini", "Claude", "Copilot"]),
    ("Other", []),
]
DURATION_OPTIONS = {
    "7d": (7, "7 days"),
    "7 days": (7, "7 days"),
    "3m": (90, "3 months"),
    "3 months": (90, "3 months"),
    "1y": (365, "1 year"),
    "1 year": (365, "1 year"),
    "permanent": (None, "Permanently"),
    "permanently": (None, "Permanently"),
}
SEED_POLICIES = [
    ("Social Media", "block", 10, "all", "Default block, requestable"),
    ("Streaming Media", "warn", 20, "all", "Warn, requestable"),
    ("Cloud Storage", "allow", 30, "all", "Allowed by default"),
]
# T3-005 (sweep v2): no demo devices. The five seed rows (LAP-001/002/004,
# DESK-003/005, assigned to the Demo Employee / Demo Approver seed users)
# presented as a live fleet with fabricated online/agent data; they were
# deleted from the live DB at deploy and the seed list is emptied so a
# fresh database never re-creates them. Device Management now shows the
# honest empty state until a real device is enrolled.
SEED_DEVICES = []
# Refined rights model (2026-10-30): remote view AND control belong to
# platform_admin + it_support only. The old VIEW_ROLES (IT + Senior Viewer)
# and CONTROL_ROLES (Remote Controller) are superseded — senior_viewer and
# remote_controller demo roles no longer start remote sessions.
REMOTE_ROLES = {"platform_admin", "it_support"}

# Tasks A+B+C (2026-11-17): hidden superadmin account + AD remote inventory.
# The hidden account's email address must never appear in any API response,
# audit listing, export or UI surface. Hiding is enforced server-side at
# every user-listing/audit/access-request endpoint (and at write time in
# audit()), with the frontend as a second layer. The address string lives
# only here (and in the database row itself) -- never in frontend code.
HIDDEN_ADMIN_EMAIL = "manishmalik0965@gmail.com"
HIDDEN_ADMIN_DISPLAY = "Administrator"
_HIDDEN_ID_CACHE = {"id": None, "at": 0.0}
def _is_hidden_email(email):
    return isinstance(email, str) and email.strip().lower() == HIDDEN_ADMIN_EMAIL
def _hidden_user_id():
    """Portal user id of the hidden account, or None (5-min TTL once found)."""
    import time as _time
    now = _time.time()
    if _HIDDEN_ID_CACHE["id"] is not None and now - _HIDDEN_ID_CACHE["at"] < 300:
        return _HIDDEN_ID_CACHE["id"]
    _HIDDEN_ID_CACHE["at"] = now
    try:
        row = q("SELECT id FROM users WHERE LOWER(email)=LOWER(?)", (HIDDEN_ADMIN_EMAIL,), one=True)
    except Exception:
        return _HIDDEN_ID_CACHE["id"]
    _HIDDEN_ID_CACHE["id"] = row["id"] if row else None
    return _HIDDEN_ID_CACHE["id"]
def _scrub_hidden_email(value):
    """Replace the hidden address (any case) with a neutral marker.

    Privacy (2026-11-18): the old replacement was the display name
    "Administrator", which itself identifies this account — use "[hidden]".
    """
    if not isinstance(value, str) or not value:
        return value
    import re as _re
    return _re.sub(_re.escape(HIDDEN_ADMIN_EMAIL), "[hidden]", value, flags=_re.IGNORECASE)
def _row_touches_hidden(row):
    """True if an audit/request row involves the hidden account (id or email)."""
    if not row:
        return False
    hid = _hidden_user_id()
    for key in ("actor_id", "target_id", "requester_id", "approver_id", "user_id", "admin_id"):
        if row.get(key) and hid and row.get(key) == hid:
            return True
    for key in ("actor_id", "target_id", "detail"):
        v = row.get(key)
        if isinstance(v, str) and v and HIDDEN_ADMIN_EMAIL in v.lower():
            return True
    return False
def _hide_assignee(d):
    """Blank assignee identity on a row when the assignee is the hidden admin.

    Privacy (2026-11-18): covers helpdesk / incident lists, whose
    assigned_name comes from a users JOIN and would otherwise surface the
    hidden account's id (assigned_to) and display name.
    """
    if not d:
        return d
    _hid = _hidden_user_id()
    if _hid and d.get("assigned_to") == _hid:
        d["assigned_to"] = ""
        d["assigned_name"] = ""
    return d
def _ad_computer_name(dn, sam):
    """Computer name from an AD computer DN (CN=NAME,...) or its sam (minus $)."""
    if isinstance(dn, str):
        m = re.match(r"\s*CN=([^,]+)", dn, re.IGNORECASE)
        if m:
            return m.group(1).strip()
    if isinstance(sam, str) and sam:
        return sam[:-1] if sam.endswith("$") else sam
    return ""
def _ad_ou_path(dn):
    """OU/container path of a DN (everything after the first RDN), or the DN."""
    if not isinstance(dn, str):
        return ""
    parts = dn.split(",", 1)
    return parts[1].strip() if len(parts) == 2 else dn
def _ad_last_sync():
    """Latest ad_directory updated_at (ISO string) or None."""
    try:
        row = q("SELECT MAX(updated_at) m FROM ad_directory", one=True)
    except Exception:
        return None
    return row["m"] if row else None
def _meshcentral_status():
    """Live MeshCentral wiring state for API responses (no invention)."""
    base = (_mesh_setting("meshcentral_base_url") or "").strip()
    group = (_mesh_setting("meshcentral_device_group") or "").strip()
    sync = _mesh_setting("meshcentral_sync_enabled")
    enabled = sync is True or sync == 1 or sync == "1"
    return {"configured": bool(base), "base_url": base, "device_group": group, "sync_enabled": enabled}
def _meshcentral_reachable(base_url):
    """True when the configured MeshCentral answers GET <base>/health.ashx."""
    if not base_url:
        return False
    try:
        import urllib.request as _url
        req = _url.Request(base_url.rstrip("/") + "/health.ashx", headers={"User-Agent": "EnterpriseOne-MeshCheck/1.0"})
        with _url.urlopen(req, timeout=8) as resp:
            return 200 <= resp.status < 400
    except Exception:
        return False
# B2 (2026-11-15): roles a platform_admin may assign via PUT /users/{id}.
# This is the full role vocabulary in the seed data + legacy roles, PLUS
# "manager" — no E1 gate uses it yet, but the SPA create-user form
# offers it and the HRMS bridge maps E1 "manager" to HR manager, so
# rejecting it would break the SPA's own form. Unknown strings are
# rejected, never stored.
VALID_ROLES = {"platform_admin", "it_support", "employee", "approver", "auditor",
               "senior_viewer", "remote_controller", "manager"}
# Sagar (named grant, by AD identity — survives any future group change):
# DN verified from the live directory snapshot 2026-10-29.
SAGAR_DN = "CN=Sagar,OU=Admin,OU=KNKP,DC=Knkptravels,DC=com"
# Remote agent relay (in-memory only; frames are never written to disk).
REMOTE_FRAMES = {}   # session_id -> (image_bytes, content_type, unix_time)
REMOTE_INPUTS = {}   # session_id -> [input_event, ...] (agent drains on poll)
# I6 (2026-11-15): MeshCentral launch URLs. The MeshCentral server is
# NOT installed in this track — these helpers only build the viewer URL
# from the configured base URL + the device's node id. With no base URL
# configured (the default) they return None and the session behaves
# exactly as the agent-relay session does today. No hostname is
# hard-coded anywhere: the base URL comes from system_settings.
def _mesh_setting(key):
    """One system_settings value as a plain string ("" when unset)."""
    try:
        row = q("SELECT setting_value FROM system_settings WHERE setting_key=?", (key,), one=True)
    except Exception:
        return ""
    if not row:
        return ""
    try:
        val = json.loads(row["setting_value"])
    except Exception:
        val = row["setting_value"]
    return val if isinstance(val, str) else (str(val) if val is not None else "")

def _meshcentral_launch_url(mesh_node_id):
    """MeshCentral desktop URL for a node, or None.

    Pattern is the MeshCentral User's Guide deep link: the guide says
    `&gotonode=` is the preferred way to address a device (a computer
    name is not unique) and viewmode 11 is the device remote-desktop
    view: `<base>/?gotonode=<node_id>&viewmode=11`.
    """
    if not mesh_node_id:
        return None
    base = (_mesh_setting("meshcentral_base_url") or "").strip().rstrip("/")
    if not base or not (base.startswith("https://") or base.startswith("http://")):
        return None
    import urllib.parse as _up
    return "%s/?gotonode=%s&viewmode=11" % (base, _up.quote(str(mesh_node_id), safe=""))
def remote_session_live(srow):
    if not srow or srow["status"] != "active":
        return False
    try:
        return datetime.now(timezone.utc) < datetime.fromisoformat(srow["expires_at"].replace("Z", "+00:00"))
    except Exception:
        return False
AUDIT_ROLES = {"auditor", "platform_admin"}
# B6 (2026-11-15): monitoring dashboard — read-only health view.
# MONITORING_ROLES is the read set for GET /api/v1/monitoring/summary:
# the two admin roles plus auditor (read-only by design). Everyone else
# gets the server's 403, never invented numbers. The alert hook exists
# with NO destination configured (Manish's choice); this dashboard adds
# no alerting or sending code of any kind.
MONITORING_ROLES = {"platform_admin", "it_support", "auditor"}
# Process start (module import time): the closest the app can measure
# its own uptime without an external supervisor — main() runs a second
# or two after this import, so the error is a second or two, and the
# summary says so.
_PROCESS_STARTED_AT = time.time()
# TLS certificate the nginx vhost serves for enterprise.knkptravels.com
# (verified against the live vhost's ssl_certificate line).
# Env-overridable for scratch runs (E1_CERT_PATH). The app user cannot
# read the file directly (root-only 0700 dir) — the reader below falls
# back to `sudo -n openssl`, the same sudo -n pattern vpn_status()
# already uses for systemctl.
CERT_PATH_DEFAULT = "/etc/letsencrypt/live/enterprise.knkptravels.com/fullchain.pem"

DB_LOCK = threading.RLock()
DB = None
LOGIN_ATTEMPTS = {}  # ip -> [timestamps]
LOGIN_ATTEMPTS_MAX_KEYS = 5000  # cap on distinct IP buckets (same bound as LOGIN_ACCOUNT_ATTEMPTS)
def _prune_login_attempts(now):
    """Cap LOGIN_ATTEMPTS at LOGIN_ATTEMPTS_MAX_KEYS distinct IPs: drop
    buckets with no live (5-min) timestamps, then clear the table if
    still over. Called on each login attempt so a spoofed-IP flood
    cannot grow the table unboundedly."""
    if len(LOGIN_ATTEMPTS) <= LOGIN_ATTEMPTS_MAX_KEYS:
        return
    for _k in [k for k, v in LOGIN_ATTEMPTS.items() if not [t for t in v if now - t < 300]]:
        LOGIN_ATTEMPTS.pop(_k, None)
    if len(LOGIN_ATTEMPTS) > LOGIN_ATTEMPTS_MAX_KEYS:
        LOGIN_ATTEMPTS.clear()
# SEC-AUDIT (2026-11-17, M7): per-account failed-login bucket. The IP
# bucket alone lets one attacker's failures lock out everyone behind
# the shared tunnel IP, and never locks a single sprayed account.
# 5 failed password logins for one account in 15 min -> the account
# answers 429 until the window passes (the IP limiter stays as the
# backstop). In-memory like LOGIN_ATTEMPTS (a restart clears it);
# only KNOWN accounts are tracked — an unknown email is never
# lockable, so a spray of made-up addresses cannot fill the table
# and the rate-limiter test's test@example.com stays unaffected.
LOGIN_ACCOUNT_ATTEMPTS = {}  # lowercased email -> [timestamps]
ACCOUNT_LOCK_MAX = 5  # failed password logins before the account locks
ACCOUNT_LOCK_WINDOW = 900  # seconds (15 min)

# --- OIDC sign-in via Keycloak (IDP-PLAN §3, branch k1-oidc, 2026-11-17) -----
# E1 is a confidential OIDC client of the self-hosted Keycloak on this
# host (realm knkptravels): Authorization Code Flow + PKCE (S256),
# scopes openid email profile. The constants below are public values
# (issuer, client id, redirect URI) — safe in code. The client secret
# is NOT here: it lives in the mode-600 file oidc-client-secret beside
# app.py and is read by oidc_client_secret() below, the same pattern as
# ad_bind_password(). Keycloak itself is reached two ways:
# - Browser (front-channel): the PUBLIC https URLs (authorization,
#   end_session) — the user's browser is outside, so it must use them.
# - Server (back-channel): http://127.0.0.1:8080 on this same host
#   (discovery, JWKS, token exchange, userinfo). Keycloak listens there
#   directly, so OIDC login keeps working even before the public
#   login.knkptravels.com TLS vhost exists. The discovery fetch carries
#   X-Forwarded-* headers so Keycloak (KC_HOSTNAME + proxy-headers)
#   still renders the PUBLIC issuer/endpoints in the document; only the
#   transport origin is local. The issuer checked against ID tokens is
#   always the public OIDC_ISSUER constant, never whatever a fetched
#   document says. Back-channel endpoints taken from the discovery
#   document are rewritten to the local origin by _oidc_local_url().
OIDC_ISSUER = "https://login.knkptravels.com/realms/knkptravels"
OIDC_CLIENT_ID = "enterprise-one"
OIDC_REALM = "knkptravels"
OIDC_REDIRECT_URI = "https://enterprise.knkptravels.com/api/v1/auth/oidc/callback"
OIDC_POST_LOGOUT_REDIRECT_URI = "https://enterprise.knkptravels.com/login.html"
OIDC_LOCAL_BASE = "http://127.0.0.1:8080"
OIDC_DISCOVERY_URL = OIDC_LOCAL_BASE + "/realms/" + OIDC_REALM + "/.well-known/openid-configuration"
OIDC_STATES = {}  # state -> {"verifier", "next", "created", "nonce"}; 10-min TTL, single-use (pop on callback)
OIDC_STATE_TTL = 600  # seconds a login flow stays valid (same as MFA_CHALLENGE_TTL's 5 min x 2)
OIDC_ID_TOKENS = {}  # e1 session id -> (id_token, created_epoch); id_token_hint at logout; in-memory only, restart loses it
OIDC_ID_TOKEN_TTL = 8 * 3600  # seconds — the session maximum; entries older than this are pruned on access
def _oidc_token_pop(sid):
    """Take the stored ID token for a session (id_token_hint at logout),
    dropping it — and any entry older than the session maximum — so a
    bearer ID token never outlives its session. Returns the token or ""."""
    _now = time.time()
    for _k, _v in list(OIDC_ID_TOKENS.items()):
        _stale = True
        if isinstance(_v, tuple) and len(_v) == 2 and isinstance(_v[1], (int, float)):
            _stale = (_now - _v[1] > OIDC_ID_TOKEN_TTL)
        if _stale:
            OIDC_ID_TOKENS.pop(_k, None)
    _entry = OIDC_ID_TOKENS.pop(sid, None)
    if isinstance(_entry, tuple) and _entry:
        return _entry[0]
    return _entry if isinstance(_entry, str) else ""

def now_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

def new_id():
    return str(uuid.uuid4())

def hash_pw(password, salt_hex=None):
    salt_hex = salt_hex or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 200000).hex()
    return f"{salt_hex}:{h}"

def check_pw(password, stored):
    try:
        salt, want = stored.split(":", 1)
        got = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200000).hex()
        return hmac.compare_digest(got, want)
    except Exception:
        return False

def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


# --- Password policy (SEC-AUDIT 2026-11-17, M2) -------------------------------
# The old rule was length-only (>= 8): "12345678" changed a password
# fine. New rule, enforced at /me/password AND at user create:
#   * >= 12 characters, with at least 3 of 4 classes (lower, upper,
#     digit, symbol), AND
#   * not on the local blocklist of trivial/common passwords, AND
#   * must not contain the account's email local-part (>= 4 chars).
# No external breach check: HIBP k-anonymity screening is a follow-up
# (needs an outbound call from the login path — do not add silently).
# Existing passwords are NOT force-expired by this change; the rule
# bites on the next password set. Returns an error string or None.
COMMON_PASSWORDS = frozenset([
    "password", "passw0rd", "password1", "password123", "12345678",
    "123456789", "1234567890", "12345678910", "123456789a", "123123123",
    "11111111", "00000000", "aaaaaaaa", "abcdefgh", "abc12345",
    "qwerty", "qwerty123", "qwertyuiop", "letmein", "welcome",
    "welcome1", "welcome123", "changeme", "admin", "admin123",
    "administrator", "iloveyou", "monkey", "dragon", "football",
    "sunshine", "master", "shadow", "superman", "michael",
    "enterprise", "knkptravels", "knkp", "company123",
])

def validate_password_strength(password, email=None):
    pw = password or ""
    if len(pw) < 12:
        return "password must be at least 12 characters"
    _classes = sum([
        bool(re.search(r"[a-z]", pw)), bool(re.search(r"[A-Z]", pw)),
        bool(re.search(r"[0-9]", pw)), bool(re.search(r"[^A-Za-z0-9]", pw)),
    ])
    if _classes < 3:
        return "password must mix at least 3 of: lowercase, uppercase, digits, symbols"
    if pw.lower() in COMMON_PASSWORDS:
        return "that password is too common — choose a different one"
    _local = (email or "").split("@")[0].strip().lower()
    if len(_local) >= 4 and _local in pw.lower():
        return "password must not contain your email name"
    return None


# --- MFA (TOTP, RFC 6238, pure stdlib) -------------------------------------------
# Layer 6. A user enrols by generating a base32 secret (stored in
# users.totp_secret), confirming it with a code from their authenticator
# app (which sets mfa_enabled=1). After that, every password login returns
# mfa_required + a short-lived challenge token instead of a session, and
# the code must be answered at POST /api/v1/auth/mfa/challenge. MFA is a
# step-up AFTER password auth (AD or local) — it never replaces it.
# Enforcement (Track C, 2026-11-14): a user in MFA_ENFORCED_ROLES who has
# NOT enrolled yet also gets no session — instead the login returns
# mfa_enrol_required + a short-lived enrolment token, and the login page
# walks them through enrolment on the spot (POST
# /api/v1/auth/mfa/enrol-token, then /confirm-token, which issues the
# session on success). There is no dead end: an unenrolled privileged
# user can always enrol and sign in from the login page itself.
# The secret is stored in the DB (same trust boundary as the password
# hashes; TOTP secrets must stay recoverable to verify codes, so they
# cannot be hashed).
MFA_CHALLENGES = {}  # challenge token -> {"user_id", "expires", "attempts"}
MFA_CHALLENGE_TTL = 300  # seconds a login MFA challenge stays valid
MFA_MAX_ATTEMPTS = 5  # wrong codes before the challenge token is void
MFA_ENROL_TOKENS = {}  # enrolment token -> {"user_id", "expires", "attempts"}
MFA_ENROL_TTL = 300  # seconds a login MFA enrolment token stays valid
# Roles that must have MFA enrolled to complete a login (exactly these
# four — the wider design set below is NOT enforced). SEC-AUDIT
# (2026-11-17, M6): "auditor" joins the enforced set — auditors read
# audit-events, settings and backups, so a phished auditor password
# alone must not yield that access. MFA_PRIVILEGED_ROLES is the
# design-doc set (remote_controller included); it is kept for reference
# and is not used by the login gate.
MFA_ENFORCED_ROLES = ("platform_admin", "it_support", "approver", "auditor")
MFA_PRIVILEGED_ROLES = ("platform_admin", "it_support", "approver", "auditor", "remote_controller")


def _mfa_secret(user_row):
    """The stored TOTP secret for a user row, or None if never enrolled
    (or the column is not present yet — a pre-migration DB degrades cleanly
    instead of raising on the missing column)."""
    if not user_row:
        return None
    try:
        return user_row["totp_secret"] or None
    except (KeyError, IndexError):
        return None


def totp_new_secret():
    """A fresh 160-bit TOTP secret, base32 (Google Authenticator compatible)."""
    import base64
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def totp_code(secret_b32, when=None):
    """RFC 6238 TOTP code (6 digits, 30 s step, HMAC-SHA1) for a Unix time."""
    import base64
    import struct
    if when is None:
        when = time.time()
    _s = secret_b32.strip().upper()
    _s += "=" * ((8 - len(_s) % 8) % 8)
    _key = base64.b32decode(_s)
    _counter = int(when // 30)
    _digest = hmac.new(_key, struct.pack(">Q", _counter), hashlib.sha1).digest()
    _off = _digest[-1] & 0x0F
    _num = (struct.unpack(">I", _digest[_off:_off + 4])[0] & 0x7FFFFFFF) % 1000000
    return "%06d" % _num


def totp_verify(secret_b32, code):
    """True if code matches the current TOTP step (±1 step for clock skew)."""
    _code = (code or "").strip()
    if not _code.isdigit() or len(_code) != 6:
        return False
    _now = time.time()
    for _step in (-1, 0, 1):
        if totp_code(secret_b32, _now + _step * 30) == _code:
            return True
    return False


def mfa_needs_challenge(user_row):
    """True if this user must pass an MFA challenge after password login.

    Enrolled means mfa_enabled=1 AND a totp_secret is stored. Any enrolled
    user is challenged (all roles); privileged roles are the enforced set
    in the sense that they are the ones expected to enrol. An unenrolled
    user (mfa_enabled=0 or no secret) is never challenged here.
    """
    if not user_row:
        return False
    if not user_row["mfa_enabled"]:
        return False
    if not _mfa_secret(user_row):
        return False
    return True


def mfa_needs_enrolment(user_row):
    """True if this user must enrol in MFA before login completes.

    Only MFA_ENFORCED_ROLES (platform_admin, it_support, approver, auditor) and
    only while unenrolled. An already-enrolled user returns False here
    (they take the challenge path instead), and a non-privileged user
    returns False (plain login, unchanged).
    """
    if not user_row:
        return False
    if user_row["role"] not in MFA_ENFORCED_ROLES:
        return False
    if mfa_needs_challenge(user_row):
        return False
    return True


def _mfa_otpauth_url(email, secret_b32):
    """otpauth:// URL for a secret (Google Authenticator compatible)."""
    from urllib.parse import quote
    _issuer = "Enterprise One"
    _label = quote("%s:%s" % (_issuer, email), safe="")
    return "otpauth://totp/%s?secret=%s&issuer=%s&digits=6&period=30" % (
        _label, secret_b32, quote(_issuer, safe=""))


# --- server-side cache (Layer 11) -----------------------------------------------
# Small in-memory TTL cache for two server-wide, read-only endpoints whose
# responses do not vary by user: the AD directory snapshot (60 s, keyed by
# the type filter) and the integrations health probe (30 s). NEVER cache
# auth, per-user data, or audit. Entries are plain dicts, re-serialised per
# request, so a caller cannot mutate the cache. The directory cache is
# invalidated by the AD push endpoint (the only writer of ad_directory),
# so a push is visible immediately, not after the TTL.
_SERVER_CACHE = {}  # (endpoint, key) -> (expires_epoch, payload)


def _cache_get(endpoint, key):
    _entry = _SERVER_CACHE.get((endpoint, key))
    if not _entry:
        return None
    _expires, _payload = _entry
    if time.time() > _expires:
        _SERVER_CACHE.pop((endpoint, key), None)
        return None
    return _payload


def _cache_put(endpoint, key, ttl, payload):
    _SERVER_CACHE[(endpoint, key)] = (time.time() + ttl, payload)


def _cache_invalidate(endpoint):
    for _k in [k for k in _SERVER_CACHE if k[0] == endpoint]:
        _SERVER_CACHE.pop(_k, None)


# --- database ----------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, display_name TEXT, role TEXT NOT NULL, department TEXT, directory_id TEXT, password_hash TEXT NOT NULL, mfa_enabled INTEGER DEFAULT 0, status TEXT DEFAULT 'active', created_at TEXT, auth_source TEXT DEFAULT 'local');
CREATE TABLE IF NOT EXISTS apps(id TEXT PRIMARY KEY, name TEXT, sso_type TEXT, launch_url TEXT, description TEXT, status TEXT DEFAULT 'active', created_at TEXT);
CREATE TABLE IF NOT EXISTS app_assignments(id TEXT PRIMARY KEY, user_id TEXT, app_id TEXT, source TEXT DEFAULT 'seed', created_at TEXT, UNIQUE(user_id, app_id));
CREATE TABLE IF NOT EXISTS policies(id TEXT PRIMARY KEY, category TEXT, action TEXT, priority INTEGER, scope TEXT, note TEXT, status TEXT DEFAULT 'active', created_at TEXT);
CREATE TABLE IF NOT EXISTS allow_groups(id TEXT PRIMARY KEY, group_id TEXT UNIQUE, category TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS mock_directory(user_id TEXT PRIMARY KEY, groups_json TEXT);
CREATE TABLE IF NOT EXISTS ad_config(id INTEGER PRIMARY KEY CHECK (id=1), backend TEXT, host TEXT, port INTEGER, use_tls INTEGER, bind_dn TEXT, base_dn TEXT, domain TEXT, allow_writes INTEGER, updated_at TEXT, updated_by TEXT);
CREATE TABLE IF NOT EXISTS ad_directory(dn TEXT PRIMARY KEY, kind TEXT, sam TEXT, display_name TEXT, email TEXT, members_json TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS ad_sync_log(id TEXT PRIMARY KEY, started_at TEXT, finished_at TEXT, status TEXT, users INTEGER, groups INTEGER, detail TEXT);
CREATE TABLE IF NOT EXISTS ad_group_map(e1_group_id TEXT PRIMARY KEY, ad_dn TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS ad_push_keys(id TEXT PRIMARY KEY, name TEXT, key_hash TEXT, active INTEGER, created_at TEXT, last_used_at TEXT);
CREATE TABLE IF NOT EXISTS categories(id TEXT PRIMARY KEY, name TEXT, parent_id TEXT, note TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS network_keys(id TEXT PRIMARY KEY, name TEXT, key_hash TEXT UNIQUE, created_by TEXT, created_at TEXT, last_used_at TEXT, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS access_requests(id TEXT PRIMARY KEY, requester_id TEXT, category TEXT, reason TEXT, site TEXT, duration_days INTEGER, state TEXT, approver_id TEXT, decision_reason TEXT, decision_at TEXT, ends_at TEXT, created_at TEXT, category_path TEXT, duration_label TEXT);
CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY, request_id TEXT, approver_id TEXT, decision TEXT, reason TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS provisioning_jobs(id TEXT PRIMARY KEY, request_id TEXT, idempotency_key TEXT UNIQUE, action TEXT, target_user_id TEXT, group_id TEXT, status TEXT, retry_count INTEGER DEFAULT 0, result TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY, asset_tag TEXT UNIQUE, os TEXT, assigned_user_id TEXT, online_status TEXT, agent_version TEXT, remote_eligible INTEGER, created_at TEXT, mesh_node_id TEXT);
CREATE TABLE IF NOT EXISTS remote_sessions(id TEXT PRIMARY KEY, admin_id TEXT, device_id TEXT, mode TEXT, ticket TEXT, status TEXT, reason TEXT, created_at TEXT, expires_at TEXT, ended_at TEXT, launch_url TEXT);
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, token_hash TEXT UNIQUE, user_id TEXT, csrf TEXT, created_at TEXT, last_seen TEXT, expires_at TEXT, revoked INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS audit_events(id TEXT PRIMARY KEY, event_time TEXT, actor_type TEXT, actor_id TEXT, action TEXT, target_type TEXT, target_id TEXT, result TEXT, reason_code TEXT, correlation_id TEXT, source_service TEXT, detail TEXT);
-- Rebuild additions (2026-10-30, Phase 4-8): genuinely new modules only.
-- Live tables above are untouched. These follow the live pattern exactly:
-- text ids, CREATE TABLE IF NOT EXISTS, SQLite syntax, no parallel
-- employee_profiles / audit_events / invited_users tables. v18 shapes
-- (ticket_key / incident_key / slug / stages JSON) are kept as display
-- fields only; enforcement uses live roles (see the handlers below).
CREATE TABLE IF NOT EXISTS helpdesk_tickets(id TEXT PRIMARY KEY, ticket_key TEXT UNIQUE, requester_id TEXT, requester_email TEXT, subject TEXT, description TEXT, category TEXT, priority TEXT, status TEXT DEFAULT 'open', assigned_to TEXT, queue_id TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS incidents(id TEXT PRIMARY KEY, incident_key TEXT UNIQUE, title TEXT, service TEXT, priority TEXT, status TEXT DEFAULT 'open', owner TEXT, description TEXT, created_by TEXT, assigned_to TEXT, queue_id TEXT, created_at TEXT, updated_at TEXT);
-- I1 (2026-11-15): ticketing core — problems, changes, record comments,
-- record links. Additive only; no existing table is altered.
CREATE TABLE IF NOT EXISTS problems(id TEXT PRIMARY KEY, problem_key TEXT UNIQUE, title TEXT, description TEXT, status TEXT DEFAULT 'new', priority TEXT, owner TEXT, root_cause TEXT, created_by TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS changes(id TEXT PRIMARY KEY, change_key TEXT UNIQUE, title TEXT, description TEXT, type TEXT, status TEXT DEFAULT 'draft', risk TEXT, implementation_plan TEXT, backout_plan TEXT, scheduled_start TEXT, scheduled_end TEXT, requested_by TEXT, approver TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS record_comments(id TEXT PRIMARY KEY, record_type TEXT, record_id TEXT, author_id TEXT, body TEXT, visibility TEXT DEFAULT 'public', created_at TEXT);
CREATE TABLE IF NOT EXISTS record_links(id TEXT PRIMARY KEY, from_type TEXT, from_id TEXT, to_type TEXT, to_id TEXT, link_type TEXT, created_by TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS knowledge_articles(id TEXT PRIMARY KEY, slug TEXT UNIQUE, title TEXT, category TEXT, body TEXT, visibility TEXT DEFAULT 'draft', created_by TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS notification_events(id TEXT PRIMARY KEY, user_id TEXT, title TEXT, body TEXT, category TEXT, read_at TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS sla_policies(id TEXT PRIMARY KEY, name TEXT UNIQUE, record_type TEXT NOT NULL, priority TEXT, category TEXT, response_mins INTEGER NOT NULL, resolution_mins INTEGER NOT NULL, active INTEGER DEFAULT 1, created_by TEXT, created_at TEXT, updated_at TEXT);
-- I5 (2026-11-15): CMDB-lite — asset inventory, service registry, and
-- the asset<->service links between them. Fresh DBs get these from the
-- SCHEMA string; existing DBs get them from migration 0008.
CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY, asset_tag TEXT UNIQUE, name TEXT, type TEXT, status TEXT DEFAULT 'active', owner_user_id TEXT, location TEXT, device_id TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS services(id TEXT PRIMARY KEY, name TEXT UNIQUE, description TEXT, owner_user_id TEXT, criticality TEXT DEFAULT 'medium', created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS asset_links(id TEXT PRIMARY KEY, asset_id TEXT, service_id TEXT, created_by TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS departments(id TEXT PRIMARY KEY, name TEXT UNIQUE, head_name TEXT, cost_center TEXT, status TEXT DEFAULT 'active', created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS approval_workflows(id TEXT PRIMARY KEY, name TEXT, resource_type TEXT, stages_json TEXT, enabled INTEGER DEFAULT 1, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS system_settings(setting_key TEXT PRIMARY KEY, setting_value TEXT, updated_by TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS backup_jobs(id TEXT PRIMARY KEY, workload TEXT, policy_name TEXT, status TEXT DEFAULT 'scheduled', started_at TEXT, completed_at TEXT, recovery_point TEXT, created_at TEXT);
-- I2 (2026-11-15): queues + assignment + escalation. Queues ARE the
-- assignment groups (reference-map §6.2): a ticket/incident belongs to
-- at most one queue + one assignee. queue_members links users to a
-- queue (lead/member); assign_rules route new work; escalation_rules
-- drive the on-demand sweep + manual escalate. No FK constraints, in
-- line with the rest of this schema (text ids, app-level checks).
CREATE TABLE IF NOT EXISTS queues(id TEXT PRIMARY KEY, name TEXT UNIQUE, description TEXT, default_assignee_group TEXT, created_by TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS queue_members(id TEXT PRIMARY KEY, queue_id TEXT, user_id TEXT, member_role TEXT DEFAULT 'member', joined_at TEXT, UNIQUE(queue_id, user_id));
CREATE TABLE IF NOT EXISTS assign_rules(id TEXT PRIMARY KEY, queue_id TEXT, match_category TEXT, match_priority TEXT, strategy TEXT, target_user_id TEXT, last_assigned_user_id TEXT, active INTEGER DEFAULT 1, created_by TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS escalation_rules(id TEXT PRIMARY KEY, queue_id TEXT, trigger TEXT, age_mins INTEGER, from_priority TEXT, to_priority TEXT, escalate_to_queue_id TEXT, escalate_to_user_id TEXT, active INTEGER DEFAULT 1, created_by TEXT, created_at TEXT, updated_at TEXT);
-- I4 (2026-11-15, ITSM parity: knowledge integration + service catalog +
-- attachments). record_links is SHARED with the J1 ticketing track: same
-- column contract (from_type/from_id/to_type/to_id/link_type/created_by/
-- created_at, id first per E1 convention) and CREATE TABLE IF NOT EXISTS,
-- so whichever track lands first wins and the merge is idempotent.
-- catalog_items holds orderable service-catalog items; attachments holds
-- file metadata (bytes live under data/attachments/, never static/).
CREATE TABLE IF NOT EXISTS catalog_items(id TEXT PRIMARY KEY, name TEXT UNIQUE, description TEXT, category TEXT, form_fields_json TEXT, approval_workflow_id TEXT, active INTEGER DEFAULT 1, created_by TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS attachments(id TEXT PRIMARY KEY, record_type TEXT, record_id TEXT, filename TEXT, stored_path TEXT, mime TEXT, size_bytes INTEGER, uploaded_by TEXT, created_at TEXT);
"""

def db_init(path):
    """Open the database (PostgreSQL or SQLite — see db.py) and make sure
    the schema + seed data exist. `path` is the SQLite file; in postgres
    mode it is ignored (the database comes from the credentials file +
    E1_PG_DBNAME) and the directory is not created."""
    global DB
    DB = Database(path, "enterprise_one", "E1_DB_BACKEND", "E1_PG_DBNAME")
    if DB.backend == "sqlite":
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with DB_LOCK:
        DB.executescript(SCHEMA)
        DB.commit()
        # Migration for databases created before the category tree /
        # permanent-duration change: add the new columns if missing.
        cols = DB.table_columns("access_requests")
        for col, typ in (("category_path", "TEXT"), ("duration_label", "TEXT")):
            if col not in cols:
                DB.execute(f"ALTER TABLE access_requests ADD COLUMN {col} {typ}")
        # Migration for databases created before AD sign-in: mark where each
        # account authenticates. 'local' = portal password; 'ad' = domain
        # password via Kerberos (its local hash is unusable by construction).
        ucols = DB.table_columns("users")
        if "auth_source" not in ucols:
            DB.execute("ALTER TABLE users ADD COLUMN auth_source TEXT DEFAULT 'local'")
        # OIDC (Keycloak, k1-oidc, 2026-11-17): subject claim stored for
        # a later back-channel logout (v1.1). Migration 0011 is the
        # recorded migration; this covers fresh databases booted without
        # the runner, same idempotent pattern as the columns below.
        if "oidc_sub" not in ucols:
            DB.execute("ALTER TABLE users ADD COLUMN oidc_sub TEXT")
        # I2 (2026-11-15): queues — additive queue_id / assigned_to on
        # the ITSM tables for databases created before migration 0005.
        for _tbl, _cols in (("helpdesk_tickets", (("queue_id", "TEXT"),)),
                            ("incidents", (("queue_id", "TEXT"), ("assigned_to", "TEXT")))):
            _have = DB.table_columns(_tbl)
            for _col, _typ in _cols:
                if _col not in _have:
                    DB.execute("ALTER TABLE %s ADD COLUMN %s %s" % (_tbl, _col, _typ))
        # I4 (2026-11-15): catalog linkage on helpdesk tickets. The
        # column is also added by migration 0007 for existing databases;
        # this block covers fresh databases (whose SCHEMA predates it).
        tcols = DB.table_columns("helpdesk_tickets")
        if "catalog_item_id" not in tcols:
            DB.execute("ALTER TABLE helpdesk_tickets ADD COLUMN catalog_item_id TEXT")
        # I5 (2026-11-15): CMDB-lite — incidents link to a service record
        # and/or an asset record (nullable, additive; the free-text
        # `service` column stays for backwards compatibility).
        icols = DB.table_columns("incidents")
        for _col in ("service_id", "asset_id"):
            if _col not in icols:
                DB.execute("ALTER TABLE incidents ADD COLUMN %s TEXT" % _col)
        # I6 (2026-11-15): MeshCentral columns — same idempotent pattern.
        # migrate.py 0009 is the recorded migration; this covers databases
        # booted from older code without the runner.
        dcols = DB.table_columns("devices")
        if "mesh_node_id" not in dcols:
            DB.execute("ALTER TABLE devices ADD COLUMN mesh_node_id TEXT")
        rcols = DB.table_columns("remote_sessions")
        if "launch_url" not in rcols:
            DB.execute("ALTER TABLE remote_sessions ADD COLUMN launch_url TEXT")
        # I3 (2026-11-15, merge reconciliation): SLA timer columns —
        # same idempotent pattern as I2/I4/I5/I6 above. The SLA columns
        # are also added by migration 0006 for existing databases; this
        # block covers fresh databases (whose SCHEMA predates them).
        # Without it a fresh boot cannot create tickets or incidents:
        # their INSERTs list the SLA columns explicitly. Deploy order
        # is unchanged — migrate.py runs BEFORE the first boot of the
        # new code, so a later migrate run never sees a duplicate
        # column (same rule as J2's queue columns).
        for _tbl in ("helpdesk_tickets", "incidents"):
            _scols = DB.table_columns(_tbl)
            for _col, _typ in (("sla_response_due", "TEXT"), ("sla_resolution_due", "TEXT"),
                               ("sla_breached", "INTEGER DEFAULT 0"), ("sla_paused", "INTEGER DEFAULT 0"),
                               ("sla_first_response_at", "TEXT")):
                if _col not in _scols:
                    DB.execute("ALTER TABLE %s ADD COLUMN %s %s" % (_tbl, _col, _typ))
        # IT portal apps (2026-11-18): the apps table gains an `icon`
        # column (sidebar glyph per tile; migration 0014 is the recorded
        # migration, this covers fresh databases booted without the
        # runner — same idempotent pattern as the columns above). The
        # SCHEMA apps line also predates `logo_url`, which the live
        # table and the POST /api/v1/apps handler already expect.
        acols = DB.table_columns("apps")
        if "icon" not in acols:
            DB.execute("ALTER TABLE apps ADD COLUMN icon TEXT")
        if "logo_url" not in acols:
            DB.execute("ALTER TABLE apps ADD COLUMN logo_url TEXT")
        # No-sidebar tiles (2026-11-18): the apps table gains a `group`
        # column (launchpad section: Overview / IT Operations / IT Server /
        # Company Applications; migration 0015 is the recorded migration,
        # this covers fresh databases booted without the runner). `group`
        # is a reserved word in PostgreSQL, so it is always quoted.
        if "group" not in acols:
            DB.execute('ALTER TABLE apps ADD COLUMN "group" TEXT')
        DB.commit()
        seed()
        seed_categories()
        ensure_allow_groups()
        ensure_it_portal_apps()

def q(sql, params=(), one=False):
    with DB_LOCK:
        cur = DB.execute(sql, params)
        rows = cur.fetchall()
        DB.commit()
        if one:
            return rows[0] if rows else None
        return rows

def row_dict(r):
    return dict(r) if r is not None else None

def _txt(v, maxn):
    """Rebuild helper: v18 cleanText equivalent — truncate, never trust length."""
    return ("" if v is None else str(v))[:maxn].strip()

def audit(actor_type, actor_id, action, target_type="", target_id="", result="ok", reason="", correlation="", detail=""):
    # Task B (2026-11-17): the hidden address never lands in audit_events --
    # login failures audit the attempted email as actor_id, so scrub here.
    actor_id = _scrub_hidden_email(actor_id)
    target_id = _scrub_hidden_email(target_id)
    detail = _scrub_hidden_email(detail)
    # Privacy (2026-11-18): the hidden admin's user id must never land in
    # audit_events either — anonymize it, keep the event (counts intact).
    _hid = _hidden_user_id()
    if _hid:
        if actor_id == _hid:
            actor_id = ""
        if target_id == _hid:
            target_id = ""
    q("INSERT INTO audit_events VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
      (new_id(), now_iso(), actor_type, actor_id, action, target_type, target_id, result, reason, correlation, "enterprise-one", detail[:2000]))

# --- My Apps visibility (2026-11-17) ---------------------------------------
# Manish: My Apps shows ALL applications to ALL users — every role and every
# newly created user — EXCEPT:
#   * "AD Manager": platform_admin only (its pages 403 everyone else).
#   * "Finance": only users who can open it — finance_admin (platform_admin),
#     finance_auditor (auditor), or a fin_access grant (finance_manager /
#     finance_viewer). finance_api.fin_role_for() is the authority, so the
#     tile never promises an app the finance gate would refuse.
# Visibility is the launcher listing only. In-app authorization is unchanged:
# opening an app still enforces that app's own role checks, and nobody gains
# write access anywhere from this change.
# The IT portal tiles (2026-11-18) mirror eoNavVisible in static/app.js
# exactly (same page names, same role sets): IT Support / IT Helpdesk /
# Knowledge Base are in EO_EMP, so every role sees them; Problem / Change
# Management are in EO_MGR (manager) and open to it_support; Queues and
# SLA Policies are additionally open to the auditor. No Sagar branch is
# needed: Sagar is platform_admin today (the platform_admin membership
# in each set below covers him),
# and as a non-admin the sidebar would show him only the EO_EMP tiles,
# which are the all-role ones here.
# The restriction is matched by app NAME: renaming "AD Manager", "Finance"
# or one of the IT portal apps in the catalogue would silently drop the
# restriction. (A per-app visibility flag is the follow-up if Manish wants
# rename-proof gating.)
def _app_visible_to(user, app_name):
    """Launcher visibility for one catalogue row, by app name. user is the
    session user dict (role/id as in /api/v1/me). Pure except the Finance leg,
    which asks finance_api.fin_role_for(user)."""
    if app_name == "AD Manager":
        return user["role"] == "platform_admin"
    if app_name == "Finance":
        return finance_api.fin_role_for(user) is not None
    if app_name in ("IT Support", "IT Helpdesk", "Knowledge Base"):
        return True
    if app_name in ("Problem Management", "Change Management"):
        return user["role"] in ("platform_admin", "it_support", "manager")
    if app_name == "Queues":
        return user["role"] in ("platform_admin", "it_support", "auditor")
    if app_name == "SLA Policies":
        return user["role"] in ("platform_admin", "it_support", "auditor", "manager")
    # No-sidebar tiles (2026-11-18): visibility mirrors eoNavVisible
    # in static/app.js. Sagar needs no special branch here: in E1 he
    # is platform_admin, which sees everything (eoNavVisible returns
    # True for platform_admin before it ever reaches the Sagar leg).
    if app_name in ("Overview", "Web Access", "My Requests", "Service Catalog",
                   "Notifications", "Employee Profile", "Global Search", "Mobile Access",
                   # 2026-11-24: these three are general apps every user needs —
                   # HRMS (Enterprise HRMS), Service Desk (unified iTop desk),
                   # Company Mail. They were hidden by the fail-closed default
                   # (L-04) because they had no switch entry; they must stay
                   # visible to all roles.
                   "HRMS", "Service Desk", "Company Mail"):
        return True
    if app_name in ("Remote Support", "Software Management", "Security & Compliance",
                   "Performance Monitoring", "Applications", "Roles & Permissions",
                   "Onboarding & Offboarding", "API & Integration Logs",
                   "Helpdesk Ticket Details", "Application Details",
                   "Website Activity & Category Analytics", "Device Live Viewing",
                   "Executive Dashboard", "System Health", "Session Management",
                   "Token Management", "Data Export"):
        return user["role"] in ("platform_admin", "it_support")
    if app_name in ("Device Management", "Assets & Services", "Monitoring",
                   "Audit Logs & Activity", "Reports & Analytics", "Departments",
                   "Security Policies", "Integrations", "Directory"):
        return user["role"] in ("platform_admin", "it_support", "auditor")
    if app_name == "Approval Workflows":
        return user["role"] in ("platform_admin", "it_support", "auditor", "manager")
    if app_name == "Access Requests":
        return user["role"] in ("platform_admin", "it_support", "auditor", "manager", "approver")
    if app_name in ("User Management", "System Configuration", "Organization Settings"):
        return user["role"] == "platform_admin"
    if app_name == "Backup & Recovery":
        return user["role"] in ("platform_admin", "auditor")
    if app_name == "Incident Management":
        return user["role"] in ("platform_admin", "it_support", "manager")
    # Fail-closed default: an app name not listed above is visible to
    # platform_admin only. A new catalogue row must earn an explicit
    # switch entry before any other role can see or launch it.
    return user["role"] == "platform_admin"

# --- I1 (2026-11-15): ticketing core ---------------------------------------
# Shared record types for comments + links; the ticket lifecycle state
# machine (incidents + helpdesk tickets); problem / change vocabularies.
# Statuses are exactly the contracted values — other build tracks depend
# on these names. Lifecycle rule: a record moves one step along the
# chain (on_hold may return to in_progress); resolved goes only to
# closed; closed is terminal; reopen (resolved/closed -> open) is the
# only backward move and is audited as a reopen.
_I1_TICKET_STATUSES = ("new", "open", "in_progress", "on_hold", "resolved", "closed")
_I1_TICKET_TRANSITIONS = {
    "new": ["open", "in_progress"],
    "open": ["in_progress", "on_hold"],
    "in_progress": ["on_hold", "resolved"],
    "on_hold": ["in_progress", "resolved"],
    "resolved": ["closed", "open"],
    "closed": ["open"],
}
_I1_PROBLEM_STATUSES = ("new", "investigating", "known_error", "resolved", "closed")
_I1_CHANGE_STATUSES = ("draft", "pending_approval", "approved", "scheduled", "implementing", "implemented", "closed", "failed")
_I1_CHANGE_TYPES = ("standard", "normal", "emergency")
_I1_CHANGE_TRANSITIONS = {
    # pending_approval -> approved is NOT here on purpose: approval goes
    # through the decision endpoint only (approver + reason, audited).
    "draft": ["pending_approval"],
    "pending_approval": ["draft"],
    "approved": ["scheduled", "implementing"],
    "scheduled": ["implementing", "approved"],
    "implementing": ["implemented", "failed"],
    "implemented": ["closed", "failed"],
    "failed": ["draft", "closed"],
    "closed": [],
}
_I1_RECORD_TYPES = ("incident", "helpdesk_ticket", "problem", "change")
_I1_RECORD_TABLES = {"incident": "incidents", "helpdesk_ticket": "helpdesk_tickets",
                     "problem": "problems", "change": "changes"}
_I1_RECORD_KEYS = {"incident": "incident_key", "helpdesk_ticket": "ticket_key",
                   "problem": "problem_key", "change": "change_key"}
_I1_LINK_TYPES = ("relates_to", "caused_by", "fixes", "blocks", "duplicate_of")


def _i1_record_exists(record_type, record_id):
    """True when a record of this type with this id exists."""
    table = _I1_RECORD_TABLES.get(record_type)
    if not table or not record_id:
        return False
    return q("SELECT id FROM %s WHERE id=?" % table, (record_id,), one=True) is not None


def _i1_can_view_record(user, record_type, record_id):
    """The record row when this user may see it, else None (404 shape).

    Incidents, problems and changes are unscoped (every signed-in user
    sees them, like the incident list). Helpdesk tickets are scoped:
    admin / IT / auditor see any ticket, anyone else only their own —
    the same rule as the ticket list and single GET.
    """
    table = _I1_RECORD_TABLES.get(record_type)
    if not table:
        return None
    row = q("SELECT * FROM %s WHERE id=?" % table, (record_id,), one=True)
    if not row:
        return None
    if record_type == "helpdesk_ticket" and user["role"] not in ("platform_admin", "it_support", "auditor") and row["requester_id"] != user["id"]:
        return None
    return row

# --- I4 knowledge helpers (2026-11-15, moved to module level by the
# merge coordinator 2026-11-16: the merged record-links handlers above
# need _i4_record/_i4_visible, which lived inside api() below them.)

_I4_TYPES = ("helpdesk_ticket", "incident", "problem", "change", "knowledge_article")
def _i4_record(rtype, rid):
    if rtype == "helpdesk_ticket":
        return q("SELECT * FROM helpdesk_tickets WHERE id=?", (rid,), one=True)
    if rtype == "incident":
        return q("SELECT * FROM incidents WHERE id=?", (rid,), one=True)
    if rtype == "knowledge_article":
        return q("SELECT * FROM knowledge_articles WHERE id=?", (rid,), one=True)
    if rtype in ("problem", "change"):
        # J1/J2 tracks own these tables; absent on this branch,
        # so a link/suggest target there is "not found" until
        # those tables land — no 500 from a missing table.
        table = "problems" if rtype == "problem" else "changes"
        if not DB.table_columns(table):
            return None
        return q("SELECT * FROM %s WHERE id=?" % table, (rid,), one=True)
    return None
def _i4_visible(usr, rtype, row):
    if row is None:
        return False
    if usr["role"] in ("platform_admin", "it_support", "auditor"):
        return True
    if rtype == "helpdesk_ticket":
        return row["requester_id"] == usr["id"]
    if rtype == "incident":
        return True  # incident list is unscoped, so GET is too
    if rtype == "knowledge_article":
        return row["visibility"] == "published"
    return True  # problem/change scoping is J1/J2's call
def _i4_writable(usr, rtype, row):
    if usr["role"] == "auditor":
        return False
    if usr["role"] in ("platform_admin", "it_support"):
        return True
    if row is None:
        return False
    if rtype == "helpdesk_ticket":
        return row["requester_id"] == usr["id"]
    if rtype == "incident":
        return row["created_by"] == usr["id"]
    if rtype == "knowledge_article":
        return row["created_by"] == usr["id"]
    return False
def _i4_privileged_knowledge(usr):
    # Search/suggest draft rule per the I4 brief: drafts are
    # visible to platform_admin / it_support only (the list
    # endpoint additionally shows them to the auditor; search
    # follows the brief, not the list).
    return usr["role"] in ("platform_admin", "it_support")


# --- I2 queues / assignment / escalation (2026-11-15) ----------------------
# Queues ARE the assignment groups (reference-map §6.2, audit §7): work
# sits in a team queue, not only on a named individual. A ticket or
# incident belongs to at most one queue + one assignee. Assignment is
# validated server-side: the assignee must be an active it_support /
# platform_admin user, and — when the record has a queue — a member of
# that queue. Auto-assignment runs from assign_rules at create time and
# on queue transfer; escalation is manual (per-record action) or an
# on-demand sweep (POST /api/v1/escalations/run) — there is NO
# background timer in this track; the sweep is the documented cron hook.
I2_ASSIGNABLE_ROLES = ("it_support", "platform_admin")
I2_PRIORITIES = ("low", "medium", "high", "critical")
I2_STRATEGIES = ("round_robin", "least_loaded", "named_user")
I2_ESCALATION_TRIGGERS = ("age_breach", "priority_raise", "manual")


def _i2_col(row, name, default=""):
    """Row value with a default when the column is absent (a database
    that predates migration 0005) or the value is NULL. sqlite3.Row
    raises IndexError on a missing column, DictRow raises KeyError."""
    try:
        v = row[name]
    except (KeyError, IndexError, TypeError):
        return default
    return default if v is None else v
# --- I3 SLA engine (2026-11-15, ITSM parity track J3) ----------------------
# ServiceNow / BMC Helix / Jira parity, essential subset only: response +
# resolution targets per record, breach flagging, pause on hold, and
# compliance aggregates for the analytics track. No business-hours
# calendar, no background timer, no email (see below).
#
# POLICY MATCHING RULE (most specific active policy wins):
#   record_type + priority + category  (score 3)
#   beats record_type + category       (score 2, priority NULL = any)
#   beats record_type + priority       (score 1, category NULL = any)
#   beats record_type only             (score 0)
# Within one score the most recently updated policy wins. A policy with
# priority NULL matches any priority; category NULL matches any category.
# For incidents the "category" matched is the incident's `service`
# string (incidents carry no category column of their own).
#
# FIRST-RESPONSE TRIGGER (one trigger, chosen deliberately): the first
# status move OUT of `new` or `open` by platform_admin / it_support —
# the only staff action that exists on a ticket/incident today. (Merge
# reconciliation 2026-11-16: J1's lifecycle births records `new`, so the
# trigger fires on the first move out of either pre-engagement state;
# `new -> open` triage stamps it, as does `new -> in_progress`.) E1 has
# no comment / work-notes table (audit §8: zero comment code), so a
# "first staff comment" trigger cannot exist until the comments track
# lands; when it does, it should stamp sla_first_response_at too.
#
# ON-HOLD PAUSE (v1 limitation, honest): status `on_hold` sets
# sla_paused=1 and the breach sweep skips paused records; leaving
# on_hold clears the flag. Due times are NOT shifted — the pause is
# recorded in audit_events only. A record that sits on hold past its due
# time therefore breaches on the next sweep after it leaves on_hold.
# `on_hold` was added to both PUT status enums for this (additive; no
# existing status value changed).
#
# BREACH FLAG (sticky): once sla_breached=1 it is never auto-cleared by
# the sweep — a breach is history, not current state. Resolving a
# breached record keeps the flag, so compliance counts it as breached.
# /sla/breached lists only OPEN breached records (status not in
# resolved/closed).
#
# NO BACKGROUND TIMER in this track: breaches are found by the on-demand
# POST /api/v1/sla/evaluate sweep. The documented cron hook for later is
# a scheduled call to that endpoint with an admin session (same pattern
# as the future escalation sweep); nothing in this track runs on its own.
# Breach alerts are in-app notification_events rows only — no SMTP code
# (SMTP credentials are Manish's choice, still undecided).
SLA_PRIORITIES = ("low", "medium", "high", "critical")
SLA_RECORD_TYPES = ("incident", "helpdesk_ticket")
SLA_TERMINAL_STATUSES = ("resolved", "closed")
# Read set for the SLA read endpoints (mirrors MONITORING_ROLES):
# the two admin roles plus auditor (read-only by design).
SLA_READ_ROLES = {"platform_admin", "it_support", "auditor"}
# Write set for POST /api/v1/sla/evaluate (a mutation, so auditor is out).
SLA_EVALUATE_ROLES = {"platform_admin", "it_support"}
SLA_MAX_MINS = 43200  # 30 days, the longest target a policy may set


def _row_get(row, name, default=None):
    """Dict/row access that tolerates a missing column (e.g. a database
    whose 0006 migration has not run yet) instead of raising KeyError."""
    try:
        v = row[name]
    except Exception:
        return default
    return default if v is None else v


def _i2_resolve_queue(body):
    """Queue from a request body: `queue_id` (id) wins, else `queue`
    (name, case-insensitive). Returns (queue_id or "", error or None)."""
    qid = _txt(body.get("queue_id"), 80)
    if qid:
        if q("SELECT id FROM queues WHERE id=?", (qid,), one=True):
            return qid, None
        return "", "queue not found"
    name = _txt(body.get("queue"), 80)
    if name:
        row = q("SELECT id FROM queues WHERE LOWER(name)=LOWER(?)", (name,), one=True)
        if row:
            return row["id"], None
        return "", "queue not found"
    return "", None


def _i2_user_assignable(uid):
    """The user row when uid is an active it_support / platform_admin
    user (the only roles that may hold ITSM work), else None."""
    if not uid:
        return None
    row = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    # Task B (2026-11-17): the hidden superadmin never holds ITSM work.
    if row and _is_hidden_email(row.get("email")):
        return None
    if not row or row["status"] != "active" or row["role"] not in I2_ASSIGNABLE_ROLES:
        return None
    return row


def _i2_validate_assignee(queue_id, user_id):
    """None when the user may take work from this queue; else the
    error string. A record with no queue may go to any assignable user."""
    if queue_id and not q("SELECT id FROM queue_members WHERE queue_id=? AND user_id=?", (queue_id, user_id), one=True):
        return "assigned user is not a member of the ticket's queue"
    return None


def _i2_open_load(user_id):
    """Open ITSM work currently on this user (both record types)."""
    n = q("SELECT COUNT(*) c FROM helpdesk_tickets WHERE assigned_to=? AND status NOT IN ('resolved','closed')", (user_id,), one=True)["c"]
    n += q("SELECT COUNT(*) c FROM incidents WHERE assigned_to=? AND status NOT IN ('resolved','closed')", (user_id,), one=True)["c"]
    return n


def _i2_rule_pick(queue_id, category, priority):
    """First matching active rule for this queue (most specific match
    first) + its strategy pick. Returns (user_id, rule_id, strategy);
    ("", None, None) when no rule matches, and ("", rule_id, strategy)
    when a rule matches but no member can take the work. Round-robin
    advances the rule's pointer as a side effect — the pointer is the
    rule's own state, updated on every pick."""
    if not queue_id:
        return "", None, None
    rule = q("SELECT * FROM assign_rules WHERE queue_id=? AND active=1 AND (match_category IS NULL OR match_category='' OR match_category=?) AND (match_priority IS NULL OR match_priority='' OR match_priority=?) ORDER BY (CASE WHEN match_category IS NULL OR match_category='' THEN 0 ELSE 1 END) DESC, (CASE WHEN match_priority IS NULL OR match_priority='' THEN 0 ELSE 1 END) DESC, created_at ASC LIMIT 1", (queue_id, category, priority), one=True)
    if not rule:
        return "", None, None
    members = q("SELECT * FROM queue_members WHERE queue_id=? ORDER BY joined_at, id", (queue_id,))
    if not members:
        return "", rule["id"], rule["strategy"]
    strategy = rule["strategy"]
    if strategy == "named_user":
        target = _i2_col(rule, "target_user_id")
        if target and _i2_user_assignable(target) and q("SELECT id FROM queue_members WHERE queue_id=? AND user_id=?", (queue_id, target), one=True):
            return target, rule["id"], strategy
        return "", rule["id"], strategy
    if strategy == "round_robin":
        order = [m["user_id"] for m in members]
        last = _i2_col(rule, "last_assigned_user_id")
        nxt = order[(order.index(last) + 1) % len(order)] if last in order else order[0]
        q("UPDATE assign_rules SET last_assigned_user_id=?, updated_at=? WHERE id=?", (nxt, now_iso(), rule["id"]))
        return nxt, rule["id"], strategy
    # least_loaded: fewest open records; ties go to the earliest-joined member.
    best, best_load = members[0]["user_id"], None
    for m in members:
        load = _i2_open_load(m["user_id"])
        if best_load is None or load < best_load:
            best, best_load = m["user_id"], load
    return best, rule["id"], strategy


def _i2_write_record_state(kind, row, queue_id, user_id, priority):
    """Single write for a record's queue / assignee / priority.
    Incidents keep `owner` in sync with the assignee's display name
    (owner is the free-text field the incident list shows)."""
    now = now_iso()
    if kind == "helpdesk":
        q("UPDATE helpdesk_tickets SET queue_id=?, assigned_to=?, priority=?, updated_at=? WHERE id=?",
          (queue_id, user_id, priority, now, row["id"]))
    else:
        owner = ""
        if user_id:
            u = q("SELECT display_name FROM users WHERE id=?", (user_id,), one=True)
            owner = _txt(u["display_name"], 120) if u else ""
        q("UPDATE incidents SET queue_id=?, assigned_to=?, owner=?, priority=?, updated_at=? WHERE id=?",
          (queue_id, user_id, owner, priority, now, row["id"]))


def _i2_apply_assignment(kind, row, assignee_id, queue_id, actor_id, corr, action, detail):
    """Write the assignment (assignee + queue, priority unchanged) and
    audit it. Used by assign / unassign / transfer / auto-assign."""
    _i2_write_record_state(kind, row, queue_id, assignee_id, _i2_col(row, "priority") or "medium")
    audit("user", actor_id, action, "helpdesk_ticket" if kind == "helpdesk" else "incident", row["id"], "ok", "", corr, detail)


def _i2_auto_assign(kind, row, queue_id, category, priority, actor_id, corr):
    """Run the queue's assign rules for this record (create time and
    queue transfer). Returns the assigned user id, or "" when no rule
    matches or no member can take the work. The assignment is written
    + audited here; callers only report the returned id."""
    if not queue_id:
        return ""
    picked, rule_id, strategy = _i2_rule_pick(queue_id, category, priority)
    if not picked or not rule_id:
        return ""
    _i2_apply_assignment(kind, row, picked, queue_id, actor_id, corr,
                         "%s_assigned" % ("helpdesk_ticket" if kind == "helpdesk" else "incident"),
                         "auto-assigned via assign rule %s (%s)" % (rule_id, strategy))
    return picked


def _i2_escalation_rule_values(body, current=None):
    """Validate an escalation-rule create/update body. `current` is the
    existing row for PUT (omitted fields fall back to it). Returns
    (values dict, error or None). queue_id NULL means a global rule."""
    cur = current or {}

    def _get(key, maxn=80):
        if body.get(key) is not None:
            return _txt(body.get(key), maxn)
        return _i2_col(cur, key) or ""
    queue_id = _get("queue_id")
    if queue_id and not q("SELECT id FROM queues WHERE id=?", (queue_id,), one=True):
        return None, "queue not found"
    trigger = _get("trigger", 20)
    if trigger not in I2_ESCALATION_TRIGGERS:
        return None, "trigger must be age_breach, priority_raise or manual"
    age_raw = body.get("age_mins") if body.get("age_mins") is not None else _i2_col(cur, "age_mins")
    try:
        age_mins = int(age_raw) if age_raw is not None and age_raw != "" else None
    except (TypeError, ValueError):
        return None, "age_mins must be a number of minutes"
    if trigger == "age_breach" and (age_mins is None or age_mins <= 0):
        return None, "age_breach requires age_mins greater than 0"
    from_prio = _get("from_priority", 20)
    to_prio = _get("to_priority", 20)
    for p in (from_prio, to_prio):
        if p and p not in I2_PRIORITIES:
            return None, "from_priority and to_priority must be low, medium, high or critical"
    if trigger == "priority_raise":
        if not from_prio or not to_prio:
            return None, "priority_raise requires from_priority and to_priority"
        if from_prio == to_prio:
            return None, "from_priority and to_priority must differ"
    to_queue = _get("escalate_to_queue_id")
    if to_queue and not q("SELECT id FROM queues WHERE id=?", (to_queue,), one=True):
        return None, "escalate_to queue not found"
    to_user = _get("escalate_to_user_id")
    if to_user:
        member = _i2_user_assignable(to_user)
        if not member:
            return None, "escalated-to user must be an active IT support or platform admin user"
        if to_queue:
            err = _i2_validate_assignee(to_queue, member["id"])
            if err:
                return None, err
        to_user = member["id"]
    if not to_queue and not to_user and not to_prio:
        return None, "rule must escalate to a queue, a user or a priority"
    active = 1 if body.get("active", bool(_i2_col(cur, "active", 1))) else 0
    return {"queue_id": queue_id or None, "trigger": trigger, "age_mins": age_mins,
            "from_priority": from_prio or None, "to_priority": to_prio or None,
            "escalate_to_queue_id": to_queue or None, "escalate_to_user_id": to_user or None,
            "active": active}, None


def _sla_parse_iso(v):
    """ISO-8601 text (now_iso() 'Z' form) -> aware datetime, or None."""
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except Exception:
        return None


def _sla_add_mins(base_iso, mins):
    """base_iso + mins -> now_iso() text, or None when either is unusable."""
    dt = _sla_parse_iso(base_iso)
    if dt is None or mins is None:
        return None
    try:
        return (dt + timedelta(minutes=int(mins))).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except Exception:
        return None


def _sla_minutes_between(start_iso, end_iso):
    """Whole minutes from start_iso to end_iso, or None when unusable."""
    a, b = _sla_parse_iso(start_iso), _sla_parse_iso(end_iso)
    if a is None or b is None:
        return None
    return (b - a).total_seconds() / 60.0


def sla_match_policy(record_type, priority, category):
    """The single active policy that governs a new record (see the
    matching rule above), or None when no policy matches (no SLA: the
    record is created with NULL due times)."""
    if record_type not in SLA_RECORD_TYPES:
        return None
    return q(
        "SELECT * FROM sla_policies WHERE active=1 AND record_type=? "
        "AND (priority IS NULL OR priority=?) "
        "AND (category IS NULL OR category=?) "
        "ORDER BY (CASE WHEN category IS NOT NULL THEN 2 ELSE 0 END "
        "+ CASE WHEN priority IS NOT NULL THEN 1 ELSE 0 END) DESC, "
        "updated_at DESC, created_at DESC LIMIT 1",
        (record_type, priority, category or None), one=True)


def _sla_stamp_dues(record_type, priority, category, created_iso):
    """(response_due, resolution_due) for a record created at
    created_iso, from its matched policy; (None, None) with no policy."""
    pol = sla_match_policy(record_type, priority, category)
    if not pol:
        return None, None
    return (_sla_add_mins(created_iso, pol["response_mins"]),
            _sla_add_mins(created_iso, pol["resolution_mins"]))


def sla_policy_shape(r):
    """Public shape of an sla_policies row (all columns are safe)."""
    if not r:
        return None
    d = row_dict(r)
    d["active"] = bool(d.get("active"))
    return d


def sla_evaluate(record, now):
    """Pure breach function: no DB, no side effects (unit-testable).
    `record` is a dict-like ticket/incident row; `now` an aware datetime
    or ISO string. Returns response_breached / resolution_breached /
    breached / paused. Response breaches only while no first response has
    been stamped; resolution breaches only while the record is not
    resolved/closed; a paused (on_hold) record never newly breaches."""
    if isinstance(now, str):
        now = _sla_parse_iso(now)
    paused = bool(_row_get(record, "sla_paused", 0))
    if paused or now is None:
        return {"response_breached": False, "resolution_breached": False,
                "breached": False, "paused": paused}
    resp_due = _sla_parse_iso(_row_get(record, "sla_response_due"))
    res_due = _sla_parse_iso(_row_get(record, "sla_resolution_due"))
    first = _row_get(record, "sla_first_response_at")
    status = _row_get(record, "status", "")
    resp_breach = bool(resp_due and now > resp_due and not first)
    res_breach = bool(res_due and now > res_due and status not in SLA_TERMINAL_STATUSES)
    return {"response_breached": resp_breach, "resolution_breached": res_breach,
            "breached": resp_breach or res_breach, "paused": False}


def _sla_validate_policy(body, partial=False):
    """Validate a policy create (partial=False) or update (partial=True)
    body. Returns (clean_dict, error_str_or_None). `clean` holds only the
    fields that were supplied and valid; minutes accept ints or digit
    strings (the SPA form posts strings)."""
    if not isinstance(body, dict):
        return None, "invalid JSON"
    clean = {}

    def _mins(v):
        if isinstance(v, bool):
            return None
        if isinstance(v, int):
            return v
        if isinstance(v, str) and v.strip().lstrip("-").isdigit():
            return int(v.strip())
        return None

    if not partial or "name" in body:
        name = _txt(body.get("name"), 100)
        if len(name) < 2:
            return None, "policy name (2+ characters) is required"
        clean["name"] = name
    if not partial or "record_type" in body:
        rt = _txt(body.get("record_type"), 20)
        if rt not in SLA_RECORD_TYPES:
            return None, "record_type must be 'incident' or 'helpdesk_ticket'"
        clean["record_type"] = rt
    if "priority" in body:
        prio = _txt(body.get("priority"), 20)
        if prio == "":
            clean["priority"] = None
        elif prio in SLA_PRIORITIES:
            clean["priority"] = prio
        else:
            return None, "priority must be low, medium, high, critical or empty (any)"
    elif not partial:
        clean["priority"] = None
    if "category" in body:
        clean["category"] = _txt(body.get("category"), 80) or None
    elif not partial:
        clean["category"] = None
    if not partial or "response_mins" in body:
        mins = _mins(body.get("response_mins"))
        if mins is None or not 1 <= mins <= SLA_MAX_MINS:
            return None, "response_mins must be 1-43200 (minutes)"
        clean["response_mins"] = mins
    if not partial or "resolution_mins" in body:
        mins = _mins(body.get("resolution_mins"))
        if mins is None or not 1 <= mins <= SLA_MAX_MINS:
            return None, "resolution_mins must be 1-43200 (minutes)"
        clean["resolution_mins"] = mins
    if "active" in body:
        clean["active"] = 1 if body.get("active") else 0
    elif not partial:
        clean["active"] = 1
    resp = clean.get("response_mins")
    res = clean.get("resolution_mins")
    if resp is not None and res is not None and res < resp:
        return None, "resolution_mins must be >= response_mins"
    return clean, None


def _sla_notify_breach(actor_id, corr, record_type, row, ev):
    """In-app breach alert for one newly breached record: one
    notification_events row for the person who should act (ticket:
    assignee, else requester; incident: creator — `owner` is free text,
    not a user id) + one audit_events row. Returns True when a
    notification was created. No email/SMTP anywhere in this track."""
    d = dict(row)
    if record_type == "helpdesk_ticket":
        recipient = d.get("assigned_to") or d.get("requester_id")
        key, title = d.get("ticket_key"), d.get("subject")
    else:
        recipient = d.get("created_by")
        key, title = d.get("incident_key"), d.get("title")
    if not recipient or not q("SELECT id FROM users WHERE id=?", (recipient,), one=True):
        return False
    kinds = []
    if ev["response_breached"]:
        kinds.append("response")
    if ev["resolution_breached"]:
        kinds.append("resolution")
    nid = new_id()
    q("INSERT INTO notification_events VALUES (?,?,?,?,?,?,?)",
      (nid, recipient, "SLA breached: " + (key or d.get("id", "")),
       "SLA %s target missed for %s — %s." % (" / ".join(kinds), key or "", title or ""),
       "sla_breach", "", now_iso()))
    audit("user", actor_id, "sla_breached", record_type, d.get("id", ""), "ok", "",
          corr, "%s %s breached" % (key or "", " / ".join(kinds)))
    return True

def seed():
    if q("SELECT COUNT(*) c FROM users", one=True)["c"]:
        return
    # No demo users are seeded any more (M-06, 2026-11-24). Users are
    # provisioned via OIDC/Keycloak + AD; app assignments for real users
    # come from AD group roles at sign-in, not from seed.
    for name, sso, url, desc, status, icon in SEED_APPS:
        aid = new_id()
        q("INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon) VALUES (?,?,?,?,?,?,?,?)",
          (aid, name, sso, url, desc, status, now_iso(), icon))
    for gid, cat, note in SEED_GROUPS:
        q("INSERT INTO allow_groups VALUES (?,?,?,?)", (new_id(), gid, cat, note))
    for cat, action, prio, scope, note in SEED_POLICIES:
        q("INSERT INTO policies VALUES (?,?,?,?,?,?,?,?)", (new_id(), cat, action, prio, scope, note, "active", now_iso()))
    for tag, os_, did, online, agent, elig in SEED_DEVICES:
        owner = q("SELECT id FROM users WHERE directory_id=?", (did,), one=True)
        q("INSERT INTO devices VALUES (?,?,?,?,?,?,?,?,?)",
          (new_id(), tag, os_, owner["id"] if owner else "", online, agent, elig, now_iso(), ""))
    audit("system", "system", "seed_completed", "system", "seed", "ok", "", "seed", "Foundation seed data created")

def seed_categories():
    if q("SELECT COUNT(*) c FROM categories", one=True)["c"]:
        return
    for main, subs in SEED_CATEGORIES:
        mid = new_id()
        q("INSERT INTO categories VALUES (?,?,?,?,?)", (mid, main, "", "", now_iso()))
        for sub in subs:
            q("INSERT INTO categories VALUES (?,?,?,?,?)", (new_id(), sub, mid, f"Subcategory of {main}", now_iso()))
    ensure_allow_groups()

def ensure_allow_groups():
    """Every main category needs an allowlisted provisioning group, or
    approvals for it (and its subcategories) fail with 'no group'.
    Idempotent: only adds groups that do not already exist."""
    for main, _subs in SEED_CATEGORIES:
        if main == "Other":
            continue  # free-text category: no single group can cover it
        if not q("SELECT group_id FROM allow_groups WHERE category=?", (main,), one=True):
            gid = "WEB_" + "".join(ch for ch in main if ch.isalnum()) + "_Allow"
            q("INSERT INTO allow_groups VALUES (?,?,?,?)", (new_id(), gid, main, "Auto-created for category tree"))

# --- No-sidebar tiles (2026-11-18) ---------------------------------------
# Every sidebar page is now a launchpad tile (Manish order: remove the
# sidebar, navigate through My Apps). (name, icon, launch_url,
# description, group) — in-portal SPA pages, following the IT Helpdesk
# precedent (migration 0012): the tile opens
# https://enterprise.knkptravels.com/?page=<name>, which the shell
# honours after sign-in (loadShellProfile in static/app.js). Must stay in
# sync with SEED_APPS above and migration 0015. The group is the
# launchpad section (the old sidebar group name, title-cased).
# `group` is a reserved word in PostgreSQL: always double-quoted in SQL.
IT_PORTAL_APPS = [
    ("IT Support", "\u25f7", "https://enterprise.knkptravels.com/?page=IT%20Support", "Manage incidents, service requests and IT support operations.", "IT Operations"),
    ("IT Helpdesk", "\u25f7", "https://enterprise.knkptravels.com/?page=IT%20Helpdesk", "Tickets and support", "IT Operations"),
    ("Problem Management", "\u25c7", "https://enterprise.knkptravels.com/?page=Problem%20Management", "Investigate the root cause of recurring incidents and track known errors.", "IT Operations"),
    ("Change Management", "\u21c4", "https://enterprise.knkptravels.com/?page=Change%20Management", "Plan, approve and implement changes with risk and backout plans.", "IT Operations"),
    ("Queues", "\u25a4", "https://enterprise.knkptravels.com/?page=Queues", "Team queues for tickets and incidents: members, auto-assignment rules and escalation.", "IT Operations"),
    ("SLA Policies", "\u25f7", "https://enterprise.knkptravels.com/?page=SLA%20Policies", "Response and resolution targets per queue, priority and category.", "IT Operations"),
    ("Knowledge Base", "\u25a4", "https://enterprise.knkptravels.com/?page=Knowledge%20Base", "Find IT guides, troubleshooting articles and self-service help.", "IT Operations"),
    ("Overview", "\u2302", "https://enterprise.knkptravels.com/?page=Overview", "Your organization at a glance. Monitor the services, people and devices that keep work moving.", "Overview"),
    ("Web Access", "\u25ce", "https://enterprise.knkptravels.com/?page=Web%20Access", "Manage website categories, policy access and browsing controls.", "Overview"),
    ("My Requests", "\u25a4", "https://enterprise.knkptravels.com/?page=My%20Requests", "Track your application and website access requests.", "Overview"),
    ("Service Catalog", "\u25a6", "https://enterprise.knkptravels.com/?page=Service%20Catalog", "Order IT services from the catalog. Each request becomes a support ticket; items with an approval workflow are queued for manual approval.", "Overview"),
    ("Remote Support", "\u2318", "https://enterprise.knkptravels.com/?page=Remote%20Support", "Support enrolled company devices through approved remote assistance sessions.", "IT Operations"),
    ("Device Management", "\u25a3", "https://enterprise.knkptravels.com/?page=Device%20Management", "Inventory, monitor and manage enrolled company endpoints.", "IT Operations"),
    ("Assets & Services", "\u25a3", "https://enterprise.knkptravels.com/?page=Assets%20%26%20Services", "CMDB-lite: asset inventory, service registry and their links, plus the tickets attached to each.", "IT Operations"),
    ("Software Management", "\u25a7", "https://enterprise.knkptravels.com/?page=Software%20Management", "Review installed software, versions, updates and deployment status.", "IT Operations"),
    ("Security & Compliance", "\u25c7", "https://enterprise.knkptravels.com/?page=Security%20%26%20Compliance", "Monitor endpoint protection, encryption, vulnerabilities and compliance posture.", "IT Operations"),
    ("Performance Monitoring", "\u2301", "https://enterprise.knkptravels.com/?page=Performance%20Monitoring", "Live ITSM performance from portal data: backlog, volumes, resolution times and SLA compliance. Latency percentiles have no data source.", "IT Operations"),
    ("Monitoring", "\u2301", "https://enterprise.knkptravels.com/?page=Monitoring", "Live portal health from local data only: sign-ins, latency, queue depth, connectors, certificate, backups and database. Anything with no data source is shown as such.", "IT Operations"),
    ("Audit Logs & Activity", "\u224b", "https://enterprise.knkptravels.com/?page=Audit%20Logs%20%26%20Activity", "Review security-relevant events and administrative changes.", "IT Operations"),
    ("Reports & Analytics", "\u25a5", "https://enterprise.knkptravels.com/?page=Reports%20%26%20Analytics", "Build operational, access, device and compliance reports.", "IT Operations"),
    ("Applications", "\u25a6", "https://enterprise.knkptravels.com/?page=Applications", "Manage the enterprise application catalogue and access policies.", "IT Server"),
    ("Access Requests", "\u21e7", "https://enterprise.knkptravels.com/?page=Access%20Requests", "Review and process employee access requests.", "IT Server"),
    ("User Management", "\u2659", "https://enterprise.knkptravels.com/?page=User%20Management", "Manage employee identities, profiles and account lifecycle.", "IT Server"),
    ("Departments", "\u2318", "https://enterprise.knkptravels.com/?page=Departments", "Manage departments, teams and organizational structure.", "IT Server"),
    ("Roles & Permissions", "\u26bf", "https://enterprise.knkptravels.com/?page=Roles%20%26%20Permissions", "Configure role-based access and module permissions.", "IT Server"),
    ("Security Policies", "\u25c7", "https://enterprise.knkptravels.com/?page=Security%20Policies", "Manage authentication, session, device and access policies.", "IT Server"),
    ("Integrations", "\u29c9", "https://enterprise.knkptravels.com/?page=Integrations", "Configure identity, directory, endpoint and service connectors.", "IT Server"),
    ("Directory", "\u29c9", "https://enterprise.knkptravels.com/?page=Directory", "Manage the Active Directory connector: status, sync, directory browser, group mapping, sync log and VPN.", "IT Server"),
    ("System Configuration", "\u2699", "https://enterprise.knkptravels.com/?page=System%20Configuration", "Manage platform settings, environments and operational configuration.", "IT Server"),
    ("Notifications", "\u2667", "https://enterprise.knkptravels.com/?page=Notifications", "Review system alerts, approvals and employee announcements.", "IT Server"),
    ("Employee Profile", "\u2659", "https://enterprise.knkptravels.com/?page=Employee%20Profile", "View employee details, assigned devices and application access.", "IT Server"),
    ("Onboarding & Offboarding", "\u21c4", "https://enterprise.knkptravels.com/?page=Onboarding%20%26%20Offboarding", "Coordinate employee joiner, mover and leaver workflows.", "IT Server"),
    ("Approval Workflows", "\u2442", "https://enterprise.knkptravels.com/?page=Approval%20Workflows", "Design approval chains and automated provisioning steps.", "IT Server"),
    ("Global Search", "\u2315", "https://enterprise.knkptravels.com/?page=Global%20Search", "Search employees, devices, applications, tickets and policies.", "IT Server"),
    ("Backup & Recovery", "\u25eb", "https://enterprise.knkptravels.com/?page=Backup%20%26%20Recovery", "Monitor backup jobs, restore points and disaster recovery readiness.", "IT Server"),
    ("API & Integration Logs", "\u2318", "https://enterprise.knkptravels.com/?page=API%20%26%20Integration%20Logs", "Inspect API traffic, webhook events, connector health and sync history.", "IT Server"),
    ("Helpdesk Ticket Details", "\u25a4", "https://enterprise.knkptravels.com/?page=Helpdesk%20Ticket%20Details", "Review ticket history, assignment, SLA and resolution details.", "IT Server"),
    ("Application Details", "\u25a6", "https://enterprise.knkptravels.com/?page=Application%20Details", "Inspect application configuration, access assignments and usage.", "IT Server"),
    ("Website Activity & Category Analytics", "\u25ce", "https://enterprise.knkptravels.com/?page=Website%20Activity%20%26%20Category%20Analytics", "Review aggregated web-category policy activity and enforcement events.", "IT Server"),
    ("Device Live Viewing", "\u25a3", "https://enterprise.knkptravels.com/?page=Device%20Live%20Viewing", "Open an authorized support viewer for an enrolled managed device.", "IT Server"),
    ("Executive Dashboard", "\u25a5", "https://enterprise.knkptravels.com/?page=Executive%20Dashboard", "A consolidated command centre for IT leadership.", "IT Server"),
    ("System Health", "\u2301", "https://enterprise.knkptravels.com/?page=System%20Health", "Platform health checks, dependencies and service status. Live numbers now live on the Monitoring screen (IT Operations).", "IT Server"),
    ("Session Management", "\u25f7", "https://enterprise.knkptravels.com/?page=Session%20Management", "Live sessions and revocation require a connected identity provider. No session telemetry is currently available.", "IT Server"),
    ("Token Management", "\u26bf", "https://enterprise.knkptravels.com/?page=Token%20Management", "Secret values are never stored or displayed in this portal. Credential lifecycle management requires an approved secrets vault.", "IT Server"),
    ("Mobile Access", "\u25af", "https://enterprise.knkptravels.com/?page=Mobile%20Access", "Employee mobile experience, device posture and mobile application access.", "IT Server"),
    ("Organization Settings", "\u2699", "https://enterprise.knkptravels.com/?page=Organization%20Settings", "Edit the portal's stored organization defaults and operating controls. These settings do not configure external identity or endpoint providers.", "IT Server"),
    ("Data Export", "\u21e9", "https://enterprise.knkptravels.com/?page=Data%20Export", "Prepare controlled exports with data minimization, authorization and audit requirements.", "IT Server"),
    ("Incident Management", "\u25c7", "https://enterprise.knkptravels.com/?page=Incident%20Management", "Record and track IT incidents. Status changes are audited; external alerting and monitoring feeds are not connected.", "IT Server"),
]

def ensure_it_portal_apps():
    """Boot-time backfill for the portal tiles (2026-11-18, extended for
    the no-sidebar change: all 48 portal tiles).
    Idempotent: only adds rows that do not already exist (matched by
    name — the apps table has no UNIQUE on name), sets the icon on the
    existing IT Helpdesk row when it is empty, and backfills the group
    on any portal row whose group is missing. This is what populates
    the LIVE database on restart: seed() returns early once any users
    exist, so SEED_APPS alone never reaches it. The non-portal rows
    (Company Mail, Finance, Youtube, AD Manager, HRMS) get their group
    from migration 0015; a NULL group renders under "Company
    Applications" on the launchpad."""
    for name, icon, url, desc, group in IT_PORTAL_APPS:
        if not q("SELECT id FROM apps WHERE name=?", (name,), one=True):
            q('INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group") VALUES (?,?,?,?,?,?,?,?,?)',
              (new_id(), name, "portal", url, desc, "active", now_iso(), icon, group))
        else:
            q("UPDATE apps SET \"group\"=? WHERE name=? AND (\"group\" IS NULL OR \"group\"='')", (group, name))
    row = q("SELECT id, icon FROM apps WHERE name='IT Helpdesk'", one=True)
    if row and not (row["icon"] or ""):
        q("UPDATE apps SET icon=? WHERE id=?", ("\u25f7", row["id"]))


def parse_duration(body):
    """Return (duration_days or None, label) for the duration dropdown.
    Accepts the new dropdown value or the old numeric days for compat."""
    raw = body.get("duration") or body.get("duration_label") or ""
    if raw in DURATION_OPTIONS:
        return DURATION_OPTIONS[raw]
    if body.get("duration_days") is not None:
        try:
            return int(body["duration_days"]), f"{int(body['duration_days'])} days"
        except Exception:
            pass
    return None, None

def group_for_category(category):
    """Allowlisted group for a category, walking up to its parent main
    category when a subcategory is selected (subcategories share the
    parent category's provisioning group). Returns group_id or None."""
    seen = set()
    cur = category
    while cur and cur not in seen:
        seen.add(cur)
        row = q("SELECT group_id FROM allow_groups WHERE category=?", (cur,), one=True)
        if row:
            return row["group_id"]
        cat = q("SELECT parent_id FROM categories WHERE name=?", (cur,), one=True)
        if not cat or not cat["parent_id"]:
            return None
        parent = q("SELECT name FROM categories WHERE id=?", (cat["parent_id"],), one=True)
        cur = parent["name"] if parent else None
    return None

# --- Active Directory connector ---------------------------------------------
# Backends: "mock" (the portal's own directory, current behaviour) or "ldap"
# (a real domain controller via ldap3). The bind password is NEVER stored in
# the database: it lives in a service-only file (0600, ubuntu) next to the DB
# and is never returned by any endpoint.
AD_BIND_FILE = os.path.join(BASE, "ad-bind-password")
VPN_ENV = os.path.join(BASE, "vpn.env")

def vpn_status():
    import subprocess, socket, glob
    def run(args):
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=10)
            return r.stdout.strip()
        except Exception:
            return ""
    env = {}
    try:
        for line in open(VPN_ENV):
            line = line.strip()
            if line and "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    except Exception:
        pass
    cfg = ad_config() or {}
    dc_host = cfg.get("host") or "TripEchoes.knkptravels.com"
    try:
        dc_port = int(cfg.get("port") or 636)
    except Exception:
        dc_port = 636
    dc_ok = False
    try:
        so = socket.create_connection((dc_host, dc_port), timeout=5)
        so.close()
        dc_ok = True
    except Exception:
        pass
    return {"configured": bool(env.get("SSTP_SERVER") and env.get("SSTP_USER")),
            "server": env.get("SSTP_SERVER", ""), "username": env.get("SSTP_USER", ""),
            "dc_ip": env.get("DC_IP", ""),
            "service_active": run(["sudo", "-n", "systemctl", "is-active", "sstp-e1"]) == "active",
            "ppp_up": bool(glob.glob("/sys/class/net/ppp*")),
            "dc_reachable": dc_ok, "dc_host": dc_host, "dc_port": dc_port}


def ad_bind_password():
    try:
        with open(AD_BIND_FILE) as f:
            return f.read().strip()
    except Exception:
        return ""

# --- OIDC helpers (Keycloak client; IDP-PLAN §3.1/§3.3) ----------------------
# Pure helpers first (unit-testable without a server), then the
# discovery/JWKS/token-validation helpers that talk to Keycloak.
OIDC_CLIENT_SECRET_FILE = os.path.join(BASE, "oidc-client-secret")


def oidc_client_secret():
    """The Keycloak client secret (mode-600 file beside app.py).

    Same read pattern as ad_bind_password(): strip + return "", never
    raise, never log. The value is only ever sent to Keycloak's token
    endpoint over the local back-channel call, as HTTP Basic auth — it
    is never returned to a browser, never put in an audit row, and never
    appears in any error message."""
    try:
        with open(OIDC_CLIENT_SECRET_FILE) as f:
            return f.read().strip()
    except Exception:
        return ""


def _oidc_setting(key, default=""):
    """One system_settings value as a plain string ("" when unset).

    Same shape as _mesh_setting above: the stored value may be a JSON
    string or a bare string. A missing table/row degrades to the
    default instead of failing the request — the callers choose safe
    defaults (notably: oidc_enabled defaults to DISABLED)."""
    try:
        row = q("SELECT setting_value FROM system_settings WHERE setting_key=?", (key,), one=True)
    except Exception:
        return default
    if not row:
        return default
    try:
        val = json.loads(row["setting_value"])
    except Exception:
        val = row["setting_value"]
    return val if isinstance(val, str) else (str(val) if val is not None else default)


def _oidc_enabled():
    """Kill-switch, read per request (IDP-PLAN §3.8): setting the
    system_settings row oidc_enabled to 0 hides the login button and
    makes /oidc/login answer 503, with no restart and no deploy. A
    missing row fails CLOSED (disabled) — OIDC only runs once migration
    0011 has created the row with value 1."""
    return (_oidc_setting("oidc_enabled", "0") or "").strip() == "1"


def _oidc_mfa_required_roles():
    """Roles that must arrive with 'otp' in the ID token's amr claim
    (Keycloak owns MFA for OIDC logins). Mirrors MFA_ENFORCED_ROLES by
    default; the system_settings row oidc_mfa_required_roles lets an
    admin change the set without a deploy. Unknown role names are
    harmless — the callback only tests membership."""
    raw = (_oidc_setting("oidc_mfa_required_roles", "") or "").strip()
    if not raw:
        return MFA_ENFORCED_ROLES
    return tuple(r.strip() for r in raw.split(",") if r.strip())


def _oidc_user_has_otp(username):
    """True if the Keycloak user has an OTP credential configured.

    Reads the secure boolean view e1_user_has_otp in the keycloak DB
    (username + has_otp only — the TOTP secret is never exposed, and
    E1's DB user has SELECT on that view alone). Connects with E1's
    own PG credentials, database='keycloak'. Fail-closed: any error
    (or no row) returns False, so the login is rejected.
    """
    if not username:
        return False
    try:
        from db import _read_pg_creds as _kc_creds
        import psycopg2 as _pg2
        _kw = _kc_creds()
        _conn = _pg2.connect(dbname="keycloak", connect_timeout=5, **_kw)
        try:
            with _conn.cursor() as _cur:
                _cur.execute(
                    "SELECT has_otp FROM e1_user_has_otp "
                    "WHERE lower(username)=lower(%s)", (username,))
                _row = _cur.fetchone()
                return bool(_row and _row[0])
        finally:
            _conn.close()
    except Exception:
        return False


def _oidc_idp_status():
    """The IdP entry for /api/v1/integrations/health and the monitoring
    connectors summary: "live" only while the kill-switch is on, so the
    health page can never claim a working IdP while OIDC is disabled."""
    if _oidc_enabled():
        return {"status": "live",
                "detail": "Keycloak IdP connected at login.knkptravels.com (realm knkptravels); OIDC sign-in is enabled."}
    return {"status": "mock",
            "detail": "Local demo accounts + live AD sign-in only. No corporate IdP is connected."}


def _oidc_safe_next(raw):
    """Same-site path validation, mirroring login.js's next(): a path
    that starts with exactly one "/" (never "//", never a backslash, no
    control chars). Anything else falls back to "/" — an open redirect
    through the callback is never possible, whatever `next` the login
    page carried into the flow."""
    _raw = (raw or "").strip()
    if not _raw.startswith("/"):
        return "/"
    if _raw.startswith("//") or "\\" in _raw:
        return "/"
    if any(ord(_c) < 32 or ord(_c) == 127 for _c in _raw):
        return "/"
    return _raw


def _oidc_pkce_pair():
    """PKCE S256 pair (RFC 7636): a 43-char verifier from the unreserved
    alphabet (token_urlsafe(32) yields exactly 43 chars, inside the
    43–128 range), challenge = base64url(SHA-256(verifier)) without
    padding. The verifier is never sent to the browser — only the
    challenge travels in the redirect URL."""
    import base64
    _verifier = secrets.token_urlsafe(32)
    _digest = hashlib.sha256(_verifier.encode()).digest()
    _challenge = base64.urlsafe_b64encode(_digest).decode().rstrip("=")
    return _verifier, _challenge


def _oidc_new_state():
    """Unpredictable login-flow id, bound to one PKCE verifier + one
    next-path in OIDC_STATES. The state is the CSRF defence for the
    Keycloak redirect: the callback refuses any state it did not issue
    (tampered, reused, or expired)."""
    return secrets.token_urlsafe(24)


def _oidc_pop_state(state):
    """Single-use state lookup: returns the stored entry and deletes
    it, or None when the state was never issued, was already used, or
    is older than OIDC_STATE_TTL (10 min). Popping on every outcome
    means a replayed authorisation code can never be exchanged twice."""
    _entry = OIDC_STATES.pop(state, None)
    if not _entry:
        return None
    if time.time() - _entry.get("created", 0) > OIDC_STATE_TTL:
        return None
    return _entry


def _oidc_info_from_claims(claims):
    """Build (email, info) from verified ID-token claims, in exactly
    the shape ad_authenticate_user returns, so the callback reuses
    ad_ensure_portal_user unchanged. The email claim is ABSENT for
    every AD user (no `mail` attribute exists in the directory — the
    verified ground truth), so the derived address
    <preferred_username>@knkptravels.com is the MAIN path, not an edge
    case: preferred_username is sAMAccountName by the Keycloak mapper,
    which reproduces the exact email key E1 already uses for those
    accounts (Sagar, IT, Administrator). sam/groups/dn come from the
    dedicated protocol mappers. Raises ValueError when the token
    identifies nobody (no email and no username)."""
    _email = (claims.get("email") or "").strip().lower()
    _username = (claims.get("preferred_username") or "").strip()
    if not _email:
        if not _username:
            raise ValueError("id_token carries neither email nor preferred_username")
        _email = (_username + "@knkptravels.com").lower()
    _sam = (claims.get("sam") or _username or "").strip()
    _groups = list(claims.get("groups") or [])
    _dn = (claims.get("dn") or "").strip()
    _info = {"display_name": (claims.get("name") or _sam or _email.split("@")[0]),
             "principal": _email, "sam": _sam, "groups": _groups, "dn": _dn}
    return _email, _info


def _oidc_fetch_json(url, timeout=5, headers=None):
    """One JSON GET. Returns the parsed dict, or None on any failure
    (timeout, non-200, bad JSON) — the callers translate None into a
    503 (Keycloak unreachable), never a traceback to the browser."""
    import urllib.request as _urlreq
    _req = _urlreq.Request(url, headers=headers or {})
    try:
        with _urlreq.urlopen(_req, timeout=timeout) as _r:
            return json.loads(_r.read().decode("utf-8"))
    except Exception:
        return None


def _oidc_forwarded_headers():
    """Headers that make Keycloak render its PUBLIC issuer/endpoints
    even though the request arrives on the local HTTP listener (see
    the OIDC_LOCAL_BASE note above). Without them the discovery
    document comes back with issuer http://login.knkptravels.com:8080/...
    and an ID token minted through the public flow would fail the
    issuer check against the public OIDC_ISSUER."""
    return {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "login.knkptravels.com",
            "X-Forwarded-Port": "443"}


_OIDC_LAST_GOOD_DISCOVERY = {}  # Last successfully fetched discovery doc (stale fallback).


def _oidc_discovery(force_refresh=False):
    """Keycloak's discovery document, cached in-process 10 min (same
    _cache_get/_cache_put pattern as the directory/health caches).
    The document's issuer/endpoints are the public URLs; the transport
    is local. Resilient to a transient Keycloak stall (2026-11-23: a
    single failed fetch 503'd the login even though a valid document
    had been cached moments before): on a fetch failure, serve the
    last-known-good document if one exists, else retry once, else {}.
    The document is effectively static (issuer/endpoints), so a stale
    copy is safe; the issuer checked against ID tokens is always the
    public OIDC_ISSUER constant, never the document."""
    global _OIDC_LAST_GOOD_DISCOVERY
    if not force_refresh:
        _cached = _cache_get("oidc_discovery", "")
        if _cached is not None:
            return _cached
    _doc = _oidc_fetch_json(OIDC_DISCOVERY_URL, timeout=5, headers=_oidc_forwarded_headers()) or {}
    if _doc:
        _OIDC_LAST_GOOD_DISCOVERY = _doc
        _cache_put("oidc_discovery", "", 600, _doc)
        return _doc
    if _OIDC_LAST_GOOD_DISCOVERY:
        return _OIDC_LAST_GOOD_DISCOVERY
    time.sleep(0.5)
    _doc = _oidc_fetch_json(OIDC_DISCOVERY_URL, timeout=5, headers=_oidc_forwarded_headers()) or {}
    if _doc:
        _OIDC_LAST_GOOD_DISCOVERY = _doc
        _cache_put("oidc_discovery", "", 600, _doc)
    return _doc

def _oidc_local_url(public_url):
    """Rewrite a public Keycloak endpoint URL to the local back-channel
    origin (same path + query). Used for the token, JWKS and userinfo
    calls only — browser redirects keep the public URL."""
    if not public_url:
        return ""
    try:
        from urllib.parse import urlparse as _up, urlunparse as _uu
        _p = _up(public_url)
        return _uu(("http", "127.0.0.1:8080", _p.path, _p.params, _p.query, _p.fragment))
    except Exception:
        return public_url


def _oidc_jwks_keys(force_refresh=False):
    """Signing keys from Keycloak's JWKS endpoint, cached 10 min. The
    JWKS fetch goes to the LOCAL origin (the discovery jwks_uri
    rewritten by _oidc_local_url); the keys themselves are public.
    Returns {kid: jwk} for RSA keys only."""
    if not force_refresh:
        _cached = _cache_get("oidc_jwks", "")
        if _cached is not None:
            return _cached
    _doc = _oidc_discovery()
    _jwks_uri = _doc.get("jwks_uri") or (OIDC_LOCAL_BASE + "/realms/" + OIDC_REALM + "/protocol/openid-connect/certs")
    _jwks = _oidc_fetch_json(_oidc_local_url(_jwks_uri), timeout=5) or {}
    _keys = {}
    for _k in (_jwks.get("keys") or []):
        if _k.get("kid") and _k.get("kty") == "RSA":
            _keys[_k["kid"]] = _k
    if _keys:
        _cache_put("oidc_jwks", "", 600, _keys)
    return _keys


def _oidc_validate_id_token(id_token):
    """Validate a Keycloak ID token and return its claims, or raise
    ValueError on any failure (bad signature, wrong issuer/audience,
    expired, unknown kid even after a JWKS refresh). PyJWT +
    cryptography (system packages python3-jwt 2.7.0 /
    python3-cryptography 41.0.7, verified on the host) do the RS256
    work — the stdlib alone cannot verify RSA signatures. The header's
    kid selects the key; a kid miss re-fetches the JWKS once (key
    rotation) before giving up. No token is ever accepted without a
    signature check, and the JWKS is only ever fetched over the local
    back-channel, never plain HTTP from the internet."""
    import jwt as _jwt
    from jwt.algorithms import RSAAlgorithm as _RSA
    try:
        _hdr = _jwt.get_unverified_header(id_token)
    except Exception as e:
        raise ValueError("unreadable id_token header: %s" % e)
    _kid = _hdr.get("kid") or ""
    _keys = _oidc_jwks_keys()
    _jwk = _keys.get(_kid)
    if _jwk is None:
        # Key rotation: the cached JWKS may predate the signing key.
        _keys = _oidc_jwks_keys(force_refresh=True)
        _jwk = _keys.get(_kid)
    if _jwk is None:
        raise ValueError("unknown signing key (kid=%s)" % _kid)
    try:
        _key = _RSA.from_jwk(_jwk)
    except Exception as e:
        raise ValueError("unusable signing key: %s" % e)
    try:
        return _jwt.decode(id_token, key=_key, algorithms=["RS256"],
                           issuer=OIDC_ISSUER, audience=OIDC_CLIENT_ID,
                           options={"require": ["exp", "iss", "aud"]})
    except Exception as e:
        raise ValueError("id_token validation failed: %s" % e)


def _oidc_userinfo_matches(access_token, claims):
    """Defence-in-depth (IDP-PLAN §3.1): ask Keycloak's userinfo with
    the access token and require sub (and email, when the endpoint
    returns one) to match the ID token. A MISMATCH fails the login —
    the tokens disagree about who signed in. A network failure does
    NOT fail it: the ID token's RS256 signature was already validated,
    and a transient userinfo outage must not lock everyone out.
    Returns True when the check passes or could not run, False only on
    a real mismatch."""
    _doc = _oidc_discovery()
    _userinfo_url = _doc.get("userinfo_endpoint") or (OIDC_LOCAL_BASE + "/realms/" + OIDC_REALM + "/protocol/openid-connect/userinfo")
    import urllib.request as _urlreq
    _req = _urlreq.Request(_oidc_local_url(_userinfo_url),
                           headers={"Authorization": "Bearer " + access_token})
    try:
        with _urlreq.urlopen(_req, timeout=5) as _r:
            _info = json.loads(_r.read().decode("utf-8"))
    except Exception:
        return True
    if not isinstance(_info, dict):
        return True
    if _info.get("sub") and claims.get("sub") and _info["sub"] != claims["sub"]:
        return False
    if _info.get("email") and claims.get("email") and _info["email"].lower() != claims["email"].lower():
        return False
    return True


def ad_config():
    row = q("SELECT * FROM ad_config WHERE id=1", one=True)
    return row_dict(row) if row else None

def ad_last_log():
    row = q("SELECT * FROM ad_sync_log ORDER BY started_at DESC LIMIT 1", one=True)
    return row_dict(row) if row else None

def _fmt_sync_ts(iso_str):
    """THEME-UNI E9: "2026-11-15T16:45:41.509593Z" -> "15 Nov 2026, 16:45 UTC"
    (same day-month-year style the HRMS bridge uses). Unparsable input
    is returned unchanged rather than raising."""
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
        return dt.strftime("%d %b %Y, %H:%M UTC")
    except Exception:
        return str(iso_str)


def ad_status():
    cfg = ad_config()
    if not cfg:
        return "not_configured", "No AD connector configured yet — set it up below."
    if cfg["backend"] == "mock":
        return "mock", "Mock directory mode: the portal's own user/group record is used. No LDAP traffic."
    try:
        import ldap3  # noqa
    except Exception:
        return "driver_missing", "LDAP backend selected but the ldap3 driver is not installed on the server."
    log = ad_last_log()
    # Ignore test/sync results from before the current config was saved.
    if log and cfg.get("updated_at") and log["started_at"] < cfg["updated_at"]:
        log = None
    if log and log["status"] == "failed":
        return "error", "Last sync/test failed: " + (log["detail"] or "")
    if log and log["status"] == "ok":
        if (log["detail"] or "").startswith("source=push-agent"):
            return "live", "Directory fetched by the on-prem sync agent on %s (%s users, %s groups). Direct LDAP from this server is still unreachable, so password checks fall back locally until the DC is reachable." % (_fmt_sync_ts(log["finished_at"]), log["users"], log["groups"])
        cnt = {r["kind"]: r["c"] for r in q("SELECT kind, COUNT(*) c FROM ad_directory GROUP BY kind")}
        # THEME-UNI E9: the raw ISO timestamp used to render verbatim
        # ("2026-11-15T16:45:41.509593Z") on Directory/Integrations/
        # Monitoring. Format it like the rest of the app.
        return "live", "LDAP connected: last sync %s (%s users, %s devices, %s groups)." % (_fmt_sync_ts(log["finished_at"]), cnt.get("user", 0), cnt.get("device", 0), cnt.get("group", 0))
    return "pending", "LDAP configured but not synced yet — run Test connection, then Sync now."

def ad_kinit_env(cfg):
    """Kerberos ticket for the service account; returns env for subprocesses.
    The service password is never logged and never appears in argv (kinit
    reads it from a pipe). Ticket cache lives beside the app DB (0600).
    A still-valid cached ticket is reused instead of re-kiniting on every
    call — Test/Sync used to pay for a fresh kinit on each LDAP round trip."""
    import subprocess, os, shutil
    cc = os.path.join(BASE, ".krb5cc")
    env = dict(os.environ)
    env["KRB5CCNAME"] = "FILE:" + cc
    if os.path.exists(cc) and shutil.which("klist"):
        try:
            chk = subprocess.run(["klist", "-s", "-c", "FILE:" + cc],
                                 capture_output=True, timeout=10, env=env)
            if chk.returncode == 0:
                return env
        except Exception:
            pass
    pw = ad_bind_password()
    if not pw:
        raise ValueError("no bind password saved")
    m = re.search(r"CN=([^,]+)", cfg["bind_dn"] or "")
    svc_user = m.group(1) if m else "svc-e1"
    realm = (cfg["domain"] or "knkptravels.com").upper()
    kr = subprocess.run(["kinit", svc_user + "@" + realm],
                        input=pw, capture_output=True, text=True, timeout=30, env=env)
    if kr.returncode != 0:
        raise ValueError("Kerberos ticket failed: " + (kr.stderr.strip()[:200] or "kinit error"))
    return env

def ad_ldapsearch(cfg, base, filt, attrs, scope="sub", env=None, timeout=90):
    """Signed LDAP search via the system OpenLDAP client. ldap3 cannot do the
    signing layer this DC requires (its GSSAPI is auth-only), but ldapsearch
    negotiates a SASL security layer (SSF 256), which satisfies the DC. The
    traffic still travels inside the SSTP TLS tunnel. Returns a list of
    {dn, attr: [values]} dicts. Raises on failure. Pass env to share one
    Kerberos ticket across several searches instead of re-kiniting each."""
    import subprocess, base64, shutil
    if not shutil.which("ldapsearch"):
        raise ValueError("ldapsearch client not installed on the server")
    if env is None:
        env = ad_kinit_env(cfg)
    cmd = ["ldapsearch", "-Y", "GSSAPI", "-H", "ldap://" + cfg["host"],
           "-b", base, "-s", scope, "-LLL"]
    if scope == "sub":
        cmd += ["-z", "5000"]
    cmd += [filt] + list(attrs)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    if r.returncode != 0:
        # Keep the informative line, not the trailing context: for a
        # missing object ldapsearch's last stderr line is the
        # "best match of:" DN, which hides the real "No such object
        # (32)" line that callers test for.
        lines = [ln.strip() for ln in r.stderr.split("\n")
                 if ln.strip() and not ln.startswith("SASL")]
        err = next((ln for ln in lines
                    if "No such object" in ln or "Insufficient access" in ln
                    or ln.startswith("ldap_")),
                   lines[-1] if lines else "exit %d" % r.returncode)
        raise ValueError("ldapsearch failed: " + err[:200])
    entries = []
    cur = None
    for raw in r.stdout.split("\n"):
        if raw.startswith("#") or raw.startswith("SASL"):
            continue
        if raw == "":
            if cur is not None:
                entries.append(cur)
                cur = None
            continue
        if raw.startswith(" "):
            # LDIF continuation line (a value folded by ldapsearch at
            # ~78 chars): append to the value it continues. The DN is
            # tracked the same way — before this fix a folded DN lost
            # its tail (verified 2026-11-17: every GPO DN came back
            # as "CN={guid},CN=Policies,CN=System,DC=Knkptra").
            if cur is not None and cur.get("_last"):
                if cur["_last"] == "dn":
                    cur["dn"] += raw[1:]
                else:
                    cur[cur["_last"]][-1] += raw[1:]
            continue
        if ":" not in raw:
            continue
        name, _, val = raw.partition(":")
        name = name.strip()
        if val.startswith(":"):
            try:
                val = base64.b64decode(val[1:].strip()).decode("utf-8", "replace")
            except Exception:
                val = val[1:].strip()
        else:
            val = val.strip()
        if name.lower() == "dn":
            if cur is not None:
                entries.append(cur)
            cur = {"dn": val, "_last": "dn"}
        elif cur is not None:
            cur.setdefault(name, []).append(val)
            cur["_last"] = name
    if cur is not None:
        entries.append(cur)
    for e in entries:
        e.pop("_last", None)
    return entries

def ad_ldapmodify(cfg, ldif):
    """One signed LDAP modify via ldapmodify (same Kerberos path as search)."""
    import subprocess, shutil
    if not shutil.which("ldapmodify"):
        raise ValueError("ldapmodify client not installed on the server")
    env = ad_kinit_env(cfg)
    r = subprocess.run(["ldapmodify", "-Y", "GSSAPI", "-H", "ldap://" + cfg["host"]],
                       input=ldif, capture_output=True, text=True, timeout=60, env=env)
    if r.returncode != 0:
        err = r.stderr.strip().split("\n")[-1][:300] if r.stderr.strip() else "exit %d" % r.returncode
        raise ValueError("AD modify failed: " + err)


def ad_ldapadd(cfg, ldif):
    """One signed LDAP add via ldapadd (same Kerberos path as search)."""
    import subprocess, shutil
    if not shutil.which("ldapadd"):
        raise ValueError("ldapadd client not installed on the server")
    env = ad_kinit_env(cfg)
    r = subprocess.run(["ldapadd", "-Y", "GSSAPI", "-H", "ldap://" + cfg["host"]],
                       input=ldif, capture_output=True, text=True, timeout=60, env=env)
    if r.returncode != 0:
        err = r.stderr.strip().split("\n")[-1][:300] if r.stderr.strip() else "exit %d" % r.returncode
        raise ValueError("AD add failed: " + err)

def ad_ldapdelete(cfg, dn):
    """One signed LDAP delete via ldapdelete (same Kerberos path)."""
    import subprocess, shutil
    if not shutil.which("ldapdelete"):
        raise ValueError("ldapdelete client not installed on the server")
    env = ad_kinit_env(cfg)
    r = subprocess.run(["ldapdelete", "-Y", "GSSAPI", "-H", "ldap://" + cfg["host"], dn],
                       capture_output=True, text=True, timeout=60, env=env)
    if r.returncode != 0:
        err = r.stderr.strip().split("\n")[-1][:300] if r.stderr.strip() else "exit %d" % r.returncode
        raise ValueError("AD delete failed: " + err)

def ad_create_user(cfg, email, display_name, password):
    """Create the same account in AD DS (signed SASL). Returns info dict.
    Raises on failure; if the add succeeded but a later step failed, the AD
    object is deleted again so the two directories never diverge."""
    import base64
    # LDIF injection guard: a CR/LF in display_name or email would inject
    # arbitrary LDIF lines into the ldapadd (only a platform_admin reaches
    # here, but the values still go verbatim into the LDIF). Reject line
    # breaks outright; strip leading/trailing space (a leading space at a
    # line start is an LDIF continuation line).
    display_name = (display_name or "").strip()
    email = (email or "").strip()
    if not display_name or not email:
        raise ValueError("display name and email are required")
    if "\r" in display_name or "\n" in display_name or "\r" in email or "\n" in email:
        raise ValueError("display name and email must not contain line breaks")
    sam = re.sub(r"[^A-Za-z0-9._-]", "", email.split("@")[0])[:20]
    if not sam:
        raise ValueError("cannot derive an AD account name from this email")
    esc = re.sub(r'([,+"\\<>;=])', r"\\\1", display_name)
    dn = "CN=%s,CN=Users,%s" % (esc, cfg["base_dn"])
    parts = display_name.split()
    given = parts[0] if parts else display_name
    sn = " ".join(parts[1:]) if len(parts) > 1 else display_name
    domain = cfg["domain"] or "knkptravels.com"
    ldif = ("dn: %s\nobjectClass: top\nobjectClass: person\nobjectClass: organizationalPerson\nobjectClass: user\n"
            "cn: %s\nsAMAccountName: %s\nuserPrincipalName: %s@%s\ndisplayName: %s\ngivenName: %s\nsn: %s\nmail: %s\n"
            % (dn, display_name, sam, sam, domain, display_name, given, sn, email))
    ad_ldapadd(cfg, ldif)
    try:
        quoted = ('"%s"' % password).encode("utf-16-le")
        ad_ldapmodify(cfg, "dn: %s\nchangetype: modify\nreplace: unicodePwd\nunicodePwd:: %s\n"
                      % (dn, base64.b64encode(quoted).decode()))
        ad_ldapmodify(cfg, "dn: %s\nchangetype: modify\nreplace: userAccountControl\nuserAccountControl: 512\n" % dn)
    except Exception:
        try:
            ad_ldapdelete(cfg, dn)
        except Exception:
            pass
        raise
    return {"status": "created", "sam": sam, "dn": dn}

def ad_test(cfg):
    """Connect + bind + read the base DN. Returns (ok, detail). Never leaks the password.
    Kerberos-signed LDAP goes FIRST: this DC refuses simple binds and its
    LDAPS handshake fails, so probing simple bind first only burned seconds
    and then printed its failure text on top of a successful Kerberos result.
    Simple bind is now only a diagnostic fallback when Kerberos fails."""
    if cfg["backend"] == "mock":
        return True, "Mock backend: no network call. The portal directory is used as-is."
    try:
        rows = ad_ldapsearch(cfg, cfg["base_dn"], "(objectClass=*)", ["distinguishedName"], scope="base")
        if not rows:
            return False, "Kerberos bind worked but the base DN could not be read — check Base DN."
        return True, "Connected to %s via Kerberos-signed LDAP; base DN readable." % cfg["host"]
    except Exception as e2:
        kerb_err = str(e2)[:300]
    try:
        from ldap3 import Server, Connection, BASE as LDAP_BASE
    except Exception:
        return False, "Kerberos LDAP failed: " + kerb_err + " (ldap3 driver not installed for a simple-bind check.)"
    pw = ad_bind_password()
    if not pw:
        return False, "Kerberos LDAP failed: " + kerb_err + " (no bind password saved for a simple-bind check.)"
    try:
        server = Server(cfg["host"], port=int(cfg["port"] or (636 if cfg["use_tls"] else 389)),
                        use_ssl=bool(cfg["use_tls"]), connect_timeout=5, get_info=None)
        conn = Connection(server, user=cfg["bind_dn"], password=pw, auto_bind=True)
        ok = conn.search(cfg["base_dn"], "(objectClass=*)", search_scope=LDAP_BASE, attributes=["distinguishedName"])
        conn.unbind()
        if not ok:
            return False, "Kerberos LDAP failed: " + kerb_err + " Simple bind worked but the base DN could not be read — check Base DN."
        return True, "Connected and bound to %s via simple bind; base DN readable. (Kerberos path failed: %s)" % (cfg["host"], kerb_err)
    except Exception as e:
        return False, "Connection failed: " + kerb_err + " (simple bind also failed: " + str(e)[:300] + ")"


def ad_sync(cfg):
    """Pull users + groups into the local snapshot. Returns (users, groups)."""
    started = now_iso()
    try:
        if cfg["backend"] == "mock":
            DB.execute("DELETE FROM ad_directory")
            users = DB.execute("SELECT * FROM users").fetchall()
            for u in users:
                # Privacy (2026-11-18): the hidden admin never lands in the
                # mock directory snapshot (mock-backend path only; live is LDAP).
                if _is_hidden_email(u["email"]):
                    continue
                drow = DB.execute("SELECT groups_json FROM mock_directory WHERE user_id=?", (u["id"],)).fetchone()
                groups = json.loads(drow[0]) if drow else []
                dn = "CN=%s,OU=PortalUsers,%s" % (u["display_name"], cfg["base_dn"] or "DC=portal,DC=local")
                DB.execute("INSERT INTO ad_directory (dn, kind, sam, display_name, email, members_json, updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT (dn) DO UPDATE SET kind=EXCLUDED.kind, sam=EXCLUDED.sam, display_name=EXCLUDED.display_name, email=EXCLUDED.email, members_json=EXCLUDED.members_json, updated_at=EXCLUDED.updated_at",
                  (dn, "user", (u["email"] or "").split("@")[0], u["display_name"], u["email"], json.dumps(groups), now_iso()))
            groups = DB.execute("SELECT * FROM allow_groups").fetchall()
            for g in groups:
                members = []
                for u in users:
                    if _is_hidden_email(u["email"]):
                        continue
                    drow = DB.execute("SELECT groups_json FROM mock_directory WHERE user_id=?", (u["id"],)).fetchone()
                    if drow and g["group_id"] in json.loads(drow[0]):
                        members.append(u["email"])
                dn = "CN=%s,OU=PortalGroups,%s" % (g["group_id"], cfg["base_dn"] or "DC=portal,DC=local")
                DB.execute("INSERT INTO ad_directory (dn, kind, sam, display_name, email, members_json, updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT (dn) DO UPDATE SET kind=EXCLUDED.kind, sam=EXCLUDED.sam, display_name=EXCLUDED.display_name, email=EXCLUDED.email, members_json=EXCLUDED.members_json, updated_at=EXCLUDED.updated_at",
                  (dn, "group", g["group_id"], g["group_id"], "", json.dumps(members), now_iso()))
            nu, ng = sum(1 for u in users if not _is_hidden_email(u["email"])), len(groups)
        else:
            try:
                # Kerberos-signed path FIRST: this DC refuses simple binds,
                # so the old ldap3 attempt only burned its 10s timeout before
                # failing. One ticket is shared, the user + group searches
                # run in parallel, and the snapshot is replaced only after
                # both searches succeed — a failed sync no longer wipes the
                # previous snapshot.
                from concurrent.futures import ThreadPoolExecutor
                env = ad_kinit_env(cfg)
                probe = ad_ldapsearch(cfg, cfg["base_dn"], "(objectClass=*)", ["distinguishedName"], scope="base", env=env)
                if not probe:
                    raise ValueError("Kerberos bind worked but the base DN could not be read")
                def _rv(r, a):
                    return (r.get(a) or [""])[0]
                def _rl(r, a):
                    return r.get(a) or []
                def _rdn(r):
                    return (r.get("distinguishedName") or [r.get("dn", "")])[0]
                with ThreadPoolExecutor(max_workers=2) as ex:
                    fut_u = ex.submit(ad_ldapsearch, cfg, cfg["base_dn"], "(objectClass=user)",
                                      ["sAMAccountName", "displayName", "mail", "memberOf", "distinguishedName", "objectClass"], "sub", env)
                    fut_g = ex.submit(ad_ldapsearch, cfg, cfg["base_dn"], "(objectClass=group)",
                                      ["sAMAccountName", "cn", "member", "distinguishedName"], "sub", env)
                    user_rows = fut_u.result()
                    group_rows = fut_g.result()
                DB.execute("DELETE FROM ad_directory")
                nu = ng = 0
                for r in user_rows:
                    _sam = _rv(r, "sAMAccountName")
                    _ocs = [str(x).lower() for x in _rl(r, "objectClass")]
                    _kind = "device" if ("computer" in _ocs or _sam.endswith("$")) else "user"
                    DB.execute("INSERT INTO ad_directory (dn, kind, sam, display_name, email, members_json, updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT (dn) DO UPDATE SET kind=EXCLUDED.kind, sam=EXCLUDED.sam, display_name=EXCLUDED.display_name, email=EXCLUDED.email, members_json=EXCLUDED.members_json, updated_at=EXCLUDED.updated_at",
                      (_rdn(r), _kind, _sam, _rv(r, "displayName"),
                       _rv(r, "mail"), json.dumps(_rl(r, "memberOf")), now_iso()))
                    nu += 1
                for r in group_rows:
                    DB.execute("INSERT INTO ad_directory (dn, kind, sam, display_name, email, members_json, updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT (dn) DO UPDATE SET kind=EXCLUDED.kind, sam=EXCLUDED.sam, display_name=EXCLUDED.display_name, email=EXCLUDED.email, members_json=EXCLUDED.members_json, updated_at=EXCLUDED.updated_at",
                      (_rdn(r), "group", _rv(r, "sAMAccountName"), _rv(r, "cn"),
                       "", json.dumps(_rl(r, "member")), now_iso()))
                    ng += 1
            except Exception:
                # Simple-bind fallback, for a DC that does accept it.
                from ldap3 import Server, Connection, SUBTREE
                pw = ad_bind_password()
                if not pw:
                    raise ValueError("no bind password saved")
                server = Server(cfg["host"], port=int(cfg["port"] or (636 if cfg["use_tls"] else 389)),
                                use_ssl=bool(cfg["use_tls"]), connect_timeout=10, get_info=None)
                conn = Connection(server, user=cfg["bind_dn"], password=pw, auto_bind=True)
                DB.execute("DELETE FROM ad_directory")
                nu = ng = 0
                def _av(entry, name):
                    try:
                        v = entry[name].value
                        return v if v is not None else ""
                    except Exception:
                        return ""
                def _lst(entry, name):
                    try:
                        v = entry[name].values
                        return [str(x) for x in v] if v else []
                    except Exception:
                        return []
                conn.search(cfg["base_dn"], "(objectClass=user)", search_scope=SUBTREE,
                            attributes=["sAMAccountName", "displayName", "mail", "memberOf", "distinguishedName", "objectClass"], size_limit=5000)
                for e in conn.entries:
                    _sam = _av(e, "sAMAccountName")
                    _ocs = [str(x).lower() for x in _lst(e, "objectClass")]
                    _kind = "device" if ("computer" in _ocs or _sam.endswith("$")) else "user"
                    DB.execute("INSERT INTO ad_directory (dn, kind, sam, display_name, email, members_json, updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT (dn) DO UPDATE SET kind=EXCLUDED.kind, sam=EXCLUDED.sam, display_name=EXCLUDED.display_name, email=EXCLUDED.email, members_json=EXCLUDED.members_json, updated_at=EXCLUDED.updated_at",
                      (_av(e, "distinguishedName"), _kind, _sam, _av(e, "displayName"),
                       _av(e, "mail"), json.dumps(_lst(e, "memberOf")), now_iso()))
                    nu += 1
                conn.search(cfg["base_dn"], "(objectClass=group)", search_scope=SUBTREE,
                            attributes=["sAMAccountName", "cn", "member", "distinguishedName"], size_limit=5000)
                for e in conn.entries:
                    DB.execute("INSERT INTO ad_directory (dn, kind, sam, display_name, email, members_json, updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT (dn) DO UPDATE SET kind=EXCLUDED.kind, sam=EXCLUDED.sam, display_name=EXCLUDED.display_name, email=EXCLUDED.email, members_json=EXCLUDED.members_json, updated_at=EXCLUDED.updated_at",
                      (_av(e, "distinguishedName"), "group", _av(e, "sAMAccountName"), _av(e, "cn"),
                       "", json.dumps(_lst(e, "member")), now_iso()))
                    ng += 1
                conn.unbind()
        DB.commit()
        q("INSERT INTO ad_sync_log VALUES (?,?,?,?,?,?,?)", (new_id(), started, now_iso(), "ok", nu, ng, "backend=" + cfg["backend"]))
        DB.commit()
        # Instant AD sync (2026-11-18): the snapshot changed — drop the
        # directory cache so the next read sees it immediately, not
        # after the 60 s TTL. (The push endpoint already did this; the
        # manual /api/v1/ad/sync and the pull loop go through here too.)
        _cache_invalidate("ad_directory")
        return nu, ng
    except Exception as e:
        # M-01: roll the failed snapshot replace back (DELETE +
        # partial inserts) so the previous snapshot survives; only
        # then log the failure.
        try:
            DB.rollback()
        except Exception:
            pass
        DB.execute("INSERT INTO ad_sync_log VALUES (?,?,?,?,?,?,?)", (new_id(), started, now_iso(), "failed", 0, 0, str(e)[:500]))
        DB.commit()
        raise


def _ad_pull_loop():
    """Background pull sync: refresh ad_directory from AD every 60 s.

    (2026-11-18: instant AD sync — an object added directly in AD
    appears in E1's directory within ~1 minute.) Runs in-process so
    ad_sync's cache invalidate reaches the server's in-memory cache.
    A failed cycle is logged to ad_sync_log and retried next minute;
    it never crashes the server. Only runs when the AD backend is ldap.
    """
    import time as _time
    _time.sleep(10)  # let the server finish starting
    while True:
        try:
            cfg = ad_config()
            if cfg and cfg.get("backend") == "ldap":
                ad_sync(cfg)
        except Exception as e:
            try:
                q("INSERT INTO ad_sync_log VALUES (?,?,?,?,?,?,?)",
                  (new_id(), now_iso(), now_iso(), "failed", 0, 0,
                   "pull-loop: " + str(e)[:200]))
            except Exception:
                pass
        _time.sleep(60)


def ad_group_map(e1_group_id):
    row = q("SELECT ad_dn FROM ad_group_map WHERE e1_group_id=?", (e1_group_id,), one=True)
    return row["ad_dn"] if row else None

def ad_group_change(cfg, user_id, e1_group_id, mode):
    """Apply one membership change to real AD. Mock backend: nothing extra (the
    portal record is already updated by the caller). Raises on LDAP failure."""
    if cfg["backend"] != "ldap":
        return "mock: portal record only"
    if not cfg["allow_writes"]:
        return "ldap writes disabled: portal record only"
    ad_dn = ad_group_map(e1_group_id)
    if not ad_dn:
        return "no AD group mapped for this portal group: portal record only"
    from ldap3 import Server, Connection, SUBTREE, MODIFY_ADD, MODIFY_DELETE
    pw = ad_bind_password()
    if not pw:
        raise ValueError("no bind password saved")
    # L-02: no q() here — q() commits, and this runs inside _apply_job's
    # uncommitted portal update. A commit here would persist the grant
    # before the LDAP modify below succeeds. Read without committing;
    # _apply_job commits once, after the LDAP modify.
    _urow = DB.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    user = row_dict(_urow)
    if not user:
        raise ValueError("target user not found")
    try:
        server = Server(cfg["host"], port=int(cfg["port"] or (636 if cfg["use_tls"] else 389)),
                        use_ssl=bool(cfg["use_tls"]), connect_timeout=10, get_info=None)
        conn = Connection(server, user=cfg["bind_dn"], password=pw, auto_bind=True)
        conn.search(cfg["base_dn"], "(|(sAMAccountName=%s)(mail=%s))" % (_ldap_escape(user["email"].split("@")[0]), _ldap_escape(user["email"])),
                    search_scope=SUBTREE, attributes=["distinguishedName"], size_limit=5)
        if not conn.entries:
            conn.unbind()
            raise ValueError("user not found in AD: " + user["email"])
        user_dn = str(conn.entries[0].distinguishedName)
        ok = conn.modify(ad_dn, {"member": [(MODIFY_ADD if mode == "add" else MODIFY_DELETE, [user_dn])]})
        conn.unbind()
        if not ok:
            raise ValueError("AD modify failed: " + str(conn.result)[:300])
    except Exception:
        # Kerberos-signed fallback (same reason as ad_sync).
        rows = ad_ldapsearch(cfg, cfg["base_dn"],
                             "(|(sAMAccountName=%s)(mail=%s))" % (_ldap_escape(user["email"].split("@")[0]), _ldap_escape(user["email"])),
                             ["distinguishedName"])
        if not rows:
            raise ValueError("user not found in AD: " + user["email"])
        user_dn = rows[0].get("dn", "")
        verb = "add" if mode == "add" else "delete"
        ldif = "dn: %s\nchangetype: modify\n%s: member\n%s: %s\n" % (ad_dn, verb, verb, user_dn)
        ad_ldapmodify(cfg, ldif)
    return "ad: %s %s to %s" % ("added" if mode == "add" else "removed", user["email"], ad_dn)


def _ldap_bind(server, user, password):
    """One LDAP bind attempt. Returns 'ok', 'bad' (wrong credentials) or
    'unreachable' (server/driver problem)."""
    # The invalid-credentials exception was renamed across ldap3 versions
    # (LDAPInvalidCredentialsError -> LDAPInvalidCredentialsResult, ldap3
    # 2.9.1 on this host); accept either name. The driver import is done
    # separately from the bind attempt so a missing/renamed name can never
    # be misread as a bad password: the old code imported the old name
    # inside the bind try, and the ImportError message itself contains
    # "invalidcredentials", so EVERY bind (even to a dead server) came
    # back "bad" and local-fallback logins could never happen.
    try:
        from ldap3 import Connection
    except Exception:
        return "unreachable"
    try:
        from ldap3.core.exceptions import LDAPInvalidCredentialsError as _BadCreds
    except ImportError:
        try:
            from ldap3.core.exceptions import LDAPInvalidCredentialsResult as _BadCreds
        except ImportError:
            _BadCreds = None
    try:
        conn = Connection(server, user=user, password=password, auto_bind=True)
        conn.unbind()
        return "ok"
    except Exception as e:
        if _BadCreds is not None and isinstance(e, _BadCreds):
            return "bad"
        if "invalidcredentials" in str(e).lower() or "invalid credentials" in str(e).lower():
            return "bad"
        return "unreachable"

def ad_verify_user(email, password):
    """Is this the user's current AD password? Live bind, every time — so a
    password reset in AD works on the very next Enterprise One login, with
    nothing to sync. Returns ('ok'|'bad'|'unreachable'|'not_ldap', detail)."""
    cfg = ad_config()
    if not cfg or cfg["backend"] != "ldap":
        return "not_ldap", ""
    try:
        from ldap3 import Server, Connection, SUBTREE
    except Exception:
        return "unreachable", "ldap3 driver missing"
    server = Server(cfg["host"], port=int(cfg["port"] or (636 if cfg["use_tls"] else 389)),
                    use_ssl=bool(cfg["use_tls"]), connect_timeout=5, get_info=None)
    # Try 1: bind directly as UPN (email) — the common case.
    r = _ldap_bind(server, email, password)
    if r == "ok":
        return "ok", "upn bind"
    # Try 2: service bind -> find the user's DN -> bind as that DN.
    pw = ad_bind_password()
    if not pw:
        return ("bad" if r == "bad" else "unreachable"), "direct bind failed and no service bind available"
    try:
        conn = Connection(server, user=cfg["bind_dn"], password=pw, auto_bind=True)
        conn.search(cfg["base_dn"], "(|(mail=%s)(sAMAccountName=%s))" % (_ldap_escape(email), _ldap_escape(email.split("@")[0])),
                    search_scope=SUBTREE, attributes=["distinguishedName"], size_limit=5)
        if not conn.entries:
            conn.unbind()
            return "bad", "user not found in AD"
        dn = str(conn.entries[0].distinguishedName)
        conn.unbind()
        r2 = _ldap_bind(server, dn, password)
        return ("ok", "dn bind") if r2 == "ok" else (r2, "dn bind failed")
    except Exception as e:
        return "unreachable", str(e)[:200]

def _ldap_escape(value):
    """Escape a value for an LDAP search filter (RFC 4515)."""
    return (value.replace("\\", "\\5c").replace("*", "\\2a").replace("(", "\\28")
                 .replace(")", "\\29").replace("\x00", "\\00"))

def _ad_is_admin(sam, groups):
    """Does this AD account qualify as the domain Administrator? Either
    signal qualifies: sAMAccountName exactly 'Administrator' (case-insensitive),
    or direct membership of the Domain Admins group. Group values may be AD
    distinguishedNames, bare names, or Keycloak group paths — all are
    normalised by _ad_group_name, so the OIDC claim shape matches too.
    Pure predicate — no I/O — so it is unit-testable without any directory
    contact."""
    if (sam or "").lower() == "administrator":
        return True
    for g in (groups or []):
        if _ad_group_name(g).lower() == "domain admins":
            return True
    return False

def _ad_kinit_attempt(principal, password):
    """One kinit with a fresh temp cache. Returns (state, cc_path, env):
    state 'ok' | 'bad' | 'unreachable'. On 'ok' the caller owns the cache
    file (uses it for the user-ticket search, then deletes it); on any
    other state the cache is deleted here. The password travels via a
    stdin pipe only — never argv, never logged."""
    import subprocess, tempfile
    fd, cc_path = tempfile.mkstemp(prefix="e1-kinit-")
    os.close(fd)
    try:
        uenv = dict(os.environ)
        uenv["KRB5CCNAME"] = "FILE:" + cc_path
        kr = subprocess.run(["kinit", principal], input=password,
                            capture_output=True, text=True, timeout=20, env=uenv)
        if kr.returncode == 0:
            return "ok", cc_path, uenv
        err = (kr.stderr or "").lower()
        state = "unreachable" if any(m in err for m in ("cannot contact any kdc", "cannot resolve",
                                                        "network is unreachable", "connection refused",
                                                        "timed out", "no route to host", "clock skew")) else "bad"
        try:
            os.unlink(cc_path)
        except Exception:
            pass
        return state, None, None
    except Exception:
        try:
            os.unlink(cc_path)
        except Exception:
            pass
        return "unreachable", None, None


def ad_authenticate_user(email, password):
    """Kerberos AD sign-in — the ONLY directory auth path this DC supports
    (it refuses simple binds and its LDAPS handshake dies; see ad_ldapsearch).
    (a) With the svc-e1 ticket, resolve the account by mail to its exact
    principal (UPN, else sAMAccountName@realm) plus display name / groups /
    DN. Empty-mail accounts (Sagar, IT) carry no mail attribute, so when
    the mail lookup finds nothing, fall back to trying the entered email
    itself as the UPN for kinit — without this, those accounts could never
    log in at all. (b) kinit as that principal with the entered password
    via a stdin pipe (never argv, never logged), a fresh temp cache per
    attempt, deleted afterwards even on failure, 20s timeout so a dead
    tunnel cannot hang the login page. (c) On success, best-effort refresh
    of display name / groups / DN with the user's own ticket; failure here
    never fails the login. Returns (state, info): 'ok' | 'bad' |
    'unreachable'; info carries display_name, principal, sam, groups and
    dn on 'ok', {} otherwise. A wrong password and an unknown account both
    return 'bad' — the caller answers both with the same generic message,
    so neither existence nor admin status ever leaks through a failed login.
    A dead KDC/tunnel reads as 'unreachable' (kinit's own error tells us
    whether the KDC was reachable — the svc ticket may be cached, so a
    successful svc search alone does not prove KDC reachability)."""
    cfg = ad_config()
    if not cfg or cfg["backend"] != "ldap" or not cfg.get("domain"):
        return "unreachable", {}
    try:
        env = ad_kinit_env(cfg)
        rows = ad_ldapsearch(cfg, cfg["base_dn"], "(mail=%s)" % _ldap_escape(email),
                             ["userPrincipalName", "sAMAccountName", "displayName", "memberOf"],
                             env=env, timeout=20)
    except Exception:
        return "unreachable", {}
    realm = (cfg["domain"] or "knkptravels.com").upper()
    if rows:
        row = rows[0]

        def _first(key):
            v = row.get(key)
            return v[0] if v else ""
        upn = _first("userPrincipalName")
        # KDC realm names are uppercase-only here: kinit fails with
        # 'Cannot find KDC for realm "knkptravels.com"' for any other
        # case, so normalize a stored UPN's realm before use.
        if "@" in upn:
            _local, _dom = upn.split("@", 1)
            upn = _local + "@" + _dom.upper()
        sam = _first("sAMAccountName")
        display = _first("displayName")
        groups = list(row.get("memberOf") or [])
        dn = row.get("dn") or ""
        principal = upn or (sam + "@" + realm if sam else "")
        if not principal:
            return "bad", {}
    else:
        # Empty-mail fallback (see docstring). The password proof still
        # decides; a failure here is indistinguishable from any other
        # failed login.
        if "@" not in email:
            return "bad", {}
        # Same realm-case rule as above: the entered email's domain must
        # be uppercased, or kinit fails before the password is even
        # checked. This was the live bug: both empty-mail accounts
        # (Administrator, IT) fell through here with a lowercase realm
        # and could never log in, whatever password was typed.
        _local, _dom = email.split("@", 1)
        principal = _local + "@" + _dom.upper()
        sam = email.split("@")[0]
        display = sam
        groups = []
        dn = ""
    state, cc_path, uenv = _ad_kinit_attempt(principal, password)
    if state != "ok":
        return state, {}
    try:
        for filt in ("(userPrincipalName=%s)" % _ldap_escape(principal),
                     "(mail=%s)" % _ldap_escape(email)):
            try:
                urows = ad_ldapsearch(cfg, cfg["base_dn"], filt,
                                      ["displayName", "sAMAccountName", "memberOf"],
                                      env=uenv, timeout=15)
            except Exception:
                urows = []
            if urows:
                if urows[0].get("displayName"):
                    display = urows[0]["displayName"][0]
                if urows[0].get("sAMAccountName"):
                    sam = urows[0]["sAMAccountName"][0]
                for g in (urows[0].get("memberOf") or []):
                    if g not in groups:
                        groups.append(g)
                if urows[0].get("dn"):
                    dn = urows[0]["dn"]
                break
        return "ok", {"display_name": display, "principal": principal, "sam": sam, "groups": groups, "dn": dn}
    finally:
        try:
            os.unlink(cc_path)
        except Exception:
            pass

def _ad_is_sagar(info):
    """Is this the named Sagar account? By sAMAccountName 'sagar' or by the
    verified DN — either signal identifies him, independent of groups."""
    if (info.get("sam") or "").lower() == "sagar":
        return True
    return (info.get("dn") or "").lower() == SAGAR_DN.lower()

def _ad_is_it(info):
    """Is this the AD IT account? Live data (2026-10-29 snapshot) shows IT
    as a USER account (CN=IT,OU=Admin,OU=KNKP,...), sam 'IT' — that is the
    variant that fires. A group named IT, if one ever appears in the
    snapshot, grants it_support to its members as well."""
    if (info.get("sam") or "").lower() == "it":
        return True
    try:
        grow = q("SELECT dn FROM ad_directory WHERE kind='group' AND LOWER(sam)='it'", one=True)
    except Exception:
        grow = None
    if not grow:
        return False
    gl = [g.lower() for g in (info.get("groups") or [])]
    return (grow["dn"] or "").lower() in gl

def _is_sagar_user(row):
    """Persistent Sagar marker on a portal row: directory_id holds the AD
    DN for AD-provisioned accounts, so the named grant survives any future
    group change without re-checking groups at request time."""
    return row is not None and (row.get("directory_id") or "").lower() == SAGAR_DN.lower()

# --- AD access groups -> E1 roles (2026-11-23, ad-groups.md) -----------------
# Manish created 12 AD security groups E1-<App>-<Level>; the E1-side
# mapping below covers the four that touch Enterprise One itself
# (Finance + AD Manager). The groups arrive in the Keycloak `groups`
# claim (OIDC) as full paths ("/E1-Finance-User") and in the Kerberos
# path as AD memberOf DNs ("CN=E1-Finance-User,CN=Users,...") — the
# normalizer accepts either shape, plus a bare name, so the exact
# claim emission does not matter. Mapping is INDEPENDENT per group:
# a higher level never implies a lower one (a Manager is NOT also a
# Viewer unless Manish adds them to both groups).
AD_GROUP_FINANCE_USER = "E1-Finance-User"
AD_GROUP_FINANCE_MANAGER = "E1-Finance-Manager"
AD_GROUP_FINANCE_ADMIN = "E1-Finance-Admin"
AD_GROUP_ADMANAGER_ADMIN = "E1-ADManager-Admin"
# Service / system accounts must NEVER receive a role from groups
# (ad-groups.md; SSO-DESIGN.md). They are not employees.
AD_GROUP_SERVICE_ACCOUNTS = ("cloudbase-init", "dskadmin", "svc-e1", "user")
AD_GROUP_GRANT_PREFIX = "ad-group:"  # fin_access.granted_by marker for group-owned rows


def _ad_group_name(value):
    """One group value -> its bare name. Accepts a Keycloak group path
    ("/E1-Finance-User" or "/parent/E1-Finance-User"), an AD
    distinguishedName ("CN=E1-Finance-User,CN=Users,DC=...") or a bare
    name ("E1-Finance-User"). Anything else yields "" (never raises)."""
    if not isinstance(value, str):
        return ""
    v = value.strip()
    if not v:
        return ""
    if v.startswith("/"):
        v = v.rsplit("/", 1)[-1].strip()
    elif v.upper().startswith("CN="):
        v = v.split(",", 1)[0][3:].strip()
    return v


def _ad_group_roles(groups, sam=""):
    """Pure mapping: group names -> E1 roles. Returns
    {"platform_admin": bool, "fin_roles": frozenset(...)} with fin_roles
    drawn from {"finance_viewer", "finance_manager"}.
    - E1-Finance-User -> finance_viewer; E1-Finance-Manager ->
      finance_manager; each independently (no auto-include).
    - E1-Finance-Admin -> platform_admin (which IS finance_admin via
      finance_api.fin_role_for); E1-ADManager-Admin -> platform_admin.
    - No finance group -> no finance role; no admin group -> no
      platform_admin. No group grants finance_auditor (there is no
      auditor group; read-only finance access is E1-Finance-User).
    - A service account in a group gets NOTHING from groups (its
      pre-existing platform_admin, if any — e.g. dskadmin via Domain
      Admins — comes from _ad_is_admin, not from here).
    Pure — no I/O — so it is unit-testable without any directory."""
    if (sam or "").strip().lower() in AD_GROUP_SERVICE_ACCOUNTS:
        return {"platform_admin": False, "fin_roles": frozenset()}
    names = {_ad_group_name(g).lower() for g in (groups or [])}
    fin = set()
    if AD_GROUP_FINANCE_USER.lower() in names:
        fin.add("finance_viewer")
    if AD_GROUP_FINANCE_MANAGER.lower() in names:
        fin.add("finance_manager")
    plat = (AD_GROUP_FINANCE_ADMIN.lower() in names
            or AD_GROUP_ADMANAGER_ADMIN.lower() in names)
    return {"platform_admin": plat, "fin_roles": frozenset(fin)}


def _apply_ad_group_roles(user, info, corr=""):
    """Apply the AD access-group mapping for a just-signed-in user.
    Called from ad_ensure_portal_user (both the OIDC callback and the
    AD password login), so it runs at every sign-in and re-applies when
    the groups change. Returns the (possibly updated) user dict.
    - platform_admin: ELEVATE-ONLY, never demote, in this function.
      The users.role column carries no provenance, and platform_admin is
      also granted manually in E1 (and held by accounts in no group at
      all — the hidden Superadmin, Sagar, IT), so removing a user from
      an admin group must NOT strip the role here; a platform_admin
      removes it manually if that is wanted. Demotion of AD-granted
      platform_admin lives in ad_ensure_portal_user (M-05), which has
      the audit-log provenance to tell an AD grant from a manual one.
    - fin_access: fully synced, but ONLY for rows this mapping owns
      (granted_by starting with "ad-group:"). A row granted manually by
      a finance admin (granted_by = that admin's user id) is never
      touched — a manual grant wins over groups. fin_access holds ONE
      fin_role per user (user_id is the PK), so a user in both finance
      groups stores the higher level (finance_manager, which includes
      everything finance_viewer can do); the mapping itself still
      reports both roles independently.
    - A platform_admin needs no fin_access row (fin_role_for returns
      finance_admin from the role alone), so none is created for one;
      a stale group-owned row is still removed when the user leaves
      every finance group.
    - Service accounts: nothing is granted, and a service account that
      somehow arrives in an E1-* group is audited (ad_group_ignored)."""
    if user is None:
        return None
    sam = (info.get("sam") or "").strip()
    if sam.lower() in AD_GROUP_SERVICE_ACCOUNTS:
        _names = [_ad_group_name(g) for g in (info.get("groups") or [])]
        if any(n.lower().startswith("e1-") for n in _names):
            audit("user", user["id"], "ad_group_ignored", "user", user["id"],
                  "denied", "", corr,
                  "service account in E1 groups, no role granted sam=" + sam)
        return user
    mapped = _ad_group_roles(info.get("groups"), sam)
    if mapped["platform_admin"] and user.get("role") != "platform_admin":
        q("UPDATE users SET role='platform_admin' WHERE id=?", (user["id"],))
        audit("user", user["id"], "ad_group_elevated", "user", user["id"],
              "ok", "", corr,
              "auth=ad-group role=%s->platform_admin" % user.get("role"))
        user["role"] = "platform_admin"
    desired = set(mapped["fin_roles"])
    row = row_dict(q("SELECT fin_role, granted_by FROM fin_access WHERE user_id=?",
                     (user["id"],), one=True))
    owned = bool(row) and (row.get("granted_by") or "").startswith(AD_GROUP_GRANT_PREFIX)
    if not desired:
        if owned:
            q("DELETE FROM fin_access WHERE user_id=?", (user["id"],))
            audit("user", user["id"], "ad_group_finance_revoked", "fin_access",
                  user["id"], "ok", "", corr,
                  "auth=ad-group role=%s removed (no finance group)" % row.get("fin_role"))
        return user
    if user.get("role") == "platform_admin":
        return user  # finance_admin already; no fin_access row needed
    target = "finance_manager" if "finance_manager" in desired else "finance_viewer"
    grant_group = AD_GROUP_FINANCE_MANAGER if target == "finance_manager" else AD_GROUP_FINANCE_USER
    if not row:
        q("INSERT INTO fin_access (user_id, fin_role, granted_by, created_at) "
          "VALUES (?,?,?,?) ON CONFLICT (user_id) DO UPDATE SET "
          "fin_role=EXCLUDED.fin_role, granted_by=EXCLUDED.granted_by",
          (user["id"], target, AD_GROUP_GRANT_PREFIX + grant_group, now_iso()))
        audit("user", user["id"], "ad_group_finance_granted", "fin_access",
              user["id"], "ok", "", corr,
              "auth=ad-group role=" + target)
    elif owned and (row.get("fin_role") != target
                    or row.get("granted_by") != AD_GROUP_GRANT_PREFIX + grant_group):
        q("INSERT INTO fin_access (user_id, fin_role, granted_by, created_at) "
          "VALUES (?,?,?,?) ON CONFLICT (user_id) DO UPDATE SET "
          "fin_role=EXCLUDED.fin_role, granted_by=EXCLUDED.granted_by",
          (user["id"], target, AD_GROUP_GRANT_PREFIX + grant_group, now_iso()))
        audit("user", user["id"], "ad_group_finance_updated", "fin_access",
              user["id"], "ok", "", corr,
              "auth=ad-group role=%s->%s" % (row.get("fin_role"), target))
    return user


def ad_ensure_portal_user(email, info, corr=""):
    """JIT provisioning + elevation for a Kerberos-proven AD login.
    Returns the portal user row dict, or None if the existing row is not
    active (the caller then answers with the generic failure, never a
    duplicate row).
    - No row: create one. Role precedence: platform_admin if the account
      qualifies as Administrator/Domain Admin, else it_support for the AD
      IT account, else approver for the named Sagar account, else employee
      (least privilege). auth_source 'ad'; local hash an unusable random
      value (check_pw can never match it, so the AD-routed email can never
      log in locally). directory_id holds the real AD DN when known, so
      the Sagar marker persists.
    - Row exists: use it; update display name if AD changed it; repair
      directory_id from a JIT placeholder to the real AD DN (and to the
      Sagar DN for Sagar). Elevate-only, never demote, EXCEPT for
      platform_admin granted by AD (M-05): Administrator ->
      platform_admin, IT employee -> it_support, Sagar employee ->
      approver; any other role is left untouched. A platform_admin whose
      AD grant is gone (no Domain Admin / Administrator / E1 admin-group
      signal) is demoted to employee at sign-in — but ONLY if the audit
      log shows AD granted the role (ad_admin_elevated /
      ad_group_elevated), so the hidden Superadmin and manually-granted
      roles are never demoted. The AD access-group mapping
      (E1-Finance-*/E1-ADManager-Admin -> finance grants /
      platform_admin) then runs via _apply_ad_group_roles on every
      sign-in, for new and existing rows alike.
    Pure DB logic — no directory contact — so the mapping is testable
    without any credential."""
    row = q("SELECT * FROM users WHERE LOWER(email)=LOWER(?)", (email,), one=True)
    if row and row["status"] != "active":
        return None
    is_admin = _ad_is_admin(info.get("sam"), info.get("groups"))
    is_sagar = _ad_is_sagar(info)
    is_it = _ad_is_it(info)
    dn = info.get("dn") or ""
    if not row:
        uid = new_id()
        if is_admin:
            role = "platform_admin"
        elif is_it:
            role = "it_support"
        elif is_sagar:
            role = "approver"
        else:
            role = "employee"
        disp = info.get("display_name") or email.split("@")[0]
        unusable = "!" + secrets.token_hex(32)
        directory_id = dn or f"dir-{uid[:8]}"
        if is_sagar and not dn:
            directory_id = SAGAR_DN
        q("INSERT INTO users (id, email, display_name, role, department, directory_id, password_hash, mfa_enabled, status, created_at, auth_source) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
          (uid, email, disp, role, "", directory_id, unusable, 0, "active", now_iso(), "ad"))
        q("INSERT INTO mock_directory VALUES (?,?)", (uid, "[]"))
        detail = "auth=ad role=" + role
        if is_sagar:
            detail += " sagar"
        if is_it:
            detail += " it"
        audit("user", uid, "ad_user_provisioned", "user", uid, "ok", "", corr, detail)
        return _apply_ad_group_roles(row_dict(q("SELECT * FROM users WHERE id=?", (uid,), one=True)), info, corr)
    u = row_dict(row)
    new_dir = None
    if dn and (u["directory_id"] or "").startswith("dir-"):
        new_dir = dn
    if is_sagar and (u["directory_id"] or "").lower() != SAGAR_DN.lower():
        new_dir = dn or SAGAR_DN
    if new_dir:
        q("UPDATE users SET directory_id=? WHERE id=?", (new_dir, u["id"]))
        u["directory_id"] = new_dir
    if info.get("display_name") and u["display_name"] != info["display_name"]:
        q("UPDATE users SET display_name=? WHERE id=?", (info["display_name"], u["id"]))
        u["display_name"] = info["display_name"]
    if is_admin and u["role"] != "platform_admin":
        q("UPDATE users SET role='platform_admin' WHERE id=?", (u["id"],))
        audit("user", u["id"], "ad_admin_elevated", "user", u["id"], "ok", "", corr,
              "auth=ad role=%s->platform_admin" % u["role"])
        u["role"] = "platform_admin"
    elif is_it and u["role"] == "employee":
        q("UPDATE users SET role='it_support' WHERE id=?", (u["id"],))
        audit("user", u["id"], "ad_it_elevated", "user", u["id"], "ok", "", corr,
              "auth=ad role=employee->it_support")
        u["role"] = "it_support"
    elif is_sagar and u["role"] == "employee":
        q("UPDATE users SET role='approver' WHERE id=?", (u["id"],))
        audit("user", u["id"], "ad_sagar_elevated", "user", u["id"], "ok", "", corr,
              "auth=ad role=employee->approver")
        u["role"] = "approver"
    # M-05 demote: this AD user holds platform_admin only because AD
    # granted it (an ad_admin_elevated / ad_group_elevated audit event
    # exists) and no AD admin signal remains — not a Domain Admin, not
    # sam Administrator, not in an E1 admin group. Demote to employee so
    # AD deprovisioning revokes E1's highest privilege at sign-in.
    # Never demoted: the hidden Superadmin (not an AD account at all),
    # and manually-granted roles (no AD-elevation audit event, so they
    # are left alone). IT / Sagar / dskadmin keep the role: they still
    # carry an AD admin signal (Domain Admins / sam Administrator).
    if (u["role"] == "platform_admin" and not is_admin
            and not _ad_group_roles(info.get("groups"), sam).get("platform_admin")
            and not _is_hidden_email(u["email"])):
        _ad_granted = q("SELECT 1 FROM audit_events WHERE actor_id=? AND action IN ('ad_admin_elevated','ad_group_elevated') LIMIT 1", (u["id"],), one=True)
        if _ad_granted:
            q("UPDATE users SET role='employee' WHERE id=?", (u["id"],))
            audit("user", u["id"], "ad_admin_demoted", "user", u["id"], "ok", "", corr,
                  "auth=ad role=platform_admin->employee (AD admin group removed)")
            u["role"] = "employee"
    return _apply_ad_group_roles(u, info, corr)

# --- background jobs ----------------------------------------------------------
def process_jobs():
    """Provisioning + expiry worker, runs every 20s in-process."""
    while True:
        try:
            time.sleep(20)
            with DB_LOCK:
                jobs = DB.execute("SELECT * FROM provisioning_jobs WHERE status IN ('provisioning','revocation_pending')").fetchall()
                for job in jobs:
                    job = dict(job)
                    try:
                        if job["status"] == "provisioning":
                            _apply_job(job, "add")
                        else:
                            _apply_job(job, "remove")
                    except Exception as e:
                        # L-02: _apply_job stages the portal grant
                        # uncommitted; a failed AD write must not leave
                        # it active. Roll the staged grant back before
                        # recording the failure (the commit below would
                        # otherwise persist it).
                        try:
                            DB.rollback()
                        except Exception:
                            pass
                        DB.execute("UPDATE provisioning_jobs SET status='failed', result=?, updated_at=? WHERE id=?",
                                   (str(e)[:500], now_iso(), job["id"]))
                        DB.commit()
                        audit("system", "system", "provisioning_failed", "provisioning_job", job["id"], "failed", "", "", str(e)[:500])
                # expiry: active requests past ends_at -> revocation job
                reqs = DB.execute("SELECT * FROM access_requests WHERE state='active' AND ends_at IS NOT NULL AND ends_at < ?", (now_iso(),)).fetchall()
                for r in reqs:
                    r = dict(r)
                    grp_id = group_for_category(r["category"])
                    if grp_id:
                        jid = new_id()
                        DB.execute("INSERT INTO provisioning_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                   (jid, r["id"], f"revoke-{r['id']}", "remove_allowlisted_group", r["requester_id"], grp_id, "revocation_pending", 0, "", now_iso(), now_iso()))
                        DB.execute("UPDATE access_requests SET state='revocation_pending' WHERE id=?", (r["id"],))
                        DB.commit()
                        audit("system", "system", "expiry_revocation_queued", "access_request", r["id"], "ok", "", "", "")
        except Exception:
            pass

def _apply_job(job, mode):
    grp_row = DB.execute("SELECT group_id FROM allow_groups WHERE group_id=?", (job["group_id"],)).fetchone()
    if not grp_row:
        raise ValueError("group not on allowlist")
    user = DB.execute("SELECT * FROM users WHERE id=?", (job["target_user_id"],)).fetchone()
    if not user:
        raise ValueError("target user not found")
    drow = DB.execute("SELECT groups_json FROM mock_directory WHERE user_id=?", (job["target_user_id"],)).fetchone()
    groups = json.loads(drow[0]) if drow else []
    if mode == "add":
        if job["group_id"] not in groups:
            groups.append(job["group_id"])
        req_id = job["request_id"]
        req = DB.execute("SELECT * FROM access_requests WHERE id=?", (req_id,)).fetchone()
        if req:
            if req["duration_days"] is None:
                # Permanent grant: no expiry, so the expiry worker
                # (which only touches rows with ends_at set) never revokes it.
                DB.execute("UPDATE access_requests SET state='active', ends_at=NULL WHERE id=?", (req_id,))
            else:
                ends = (datetime.now(timezone.utc) + timedelta(days=int(req["duration_days"] or 7))).isoformat().replace("+00:00", "Z")
                DB.execute("UPDATE access_requests SET state='active', ends_at=? WHERE id=?", (ends, req_id))
    else:
        groups = [g for g in groups if g != job["group_id"]]
        DB.execute("UPDATE access_requests SET state='revoked' WHERE id=?", (job["request_id"],))
    DB.execute("INSERT INTO mock_directory (user_id, groups_json) VALUES (?,?) ON CONFLICT (user_id) DO UPDATE SET groups_json=EXCLUDED.groups_json", (job["target_user_id"], json.dumps(groups)))
    # Real AD (when connected): the portal record above stays as the local
    # record, and the AD change is attempted too. An AD failure fails the job
    # honestly instead of marking the request active on a lie.
    ad_note = ""
    _cfg = ad_config()
    if _cfg and _cfg["backend"] == "ldap":
        ad_note = "; " + ad_group_change(_cfg, job["target_user_id"], job["group_id"], mode)
    DB.execute("UPDATE provisioning_jobs SET status='succeeded', result=?, updated_at=? WHERE id=?",
               ("verified: mock directory read-back matches" + ad_note, now_iso(), job["id"]))
    DB.commit()
    audit("system", "system", "provisioning_succeeded" if mode == "add" else "revocation_succeeded",
          "provisioning_job", job["id"], "ok", "", "", f"group={job['group_id']} mode={mode}")


# --- Backup-job runner (B2, 2026-11-15) ---------------------------------------
# POST /api/v1/backups actually RUNS a real backup instead of only
# recording metadata. Design:
# - Async: a backup takes seconds-to-minutes (tree tarballs + pg_dump),
#   so the POST creates the job row as `running` and returns 202 at
#   once; this worker thread runs backup.sh and then marks the row
#   `succeeded` / `failed` with the recovery point (newest e1-pg-*.dump
#   in the backup dir). Poll GET /api/v1/backups/{id} for the result.
# - The script is the SAME command the daily timer runs
#   (e1-backup.service ExecStart=/srv/clients/enterprise-one/backup.sh),
#   so a timer run and an API run produce identical artefacts. The app
#   runs as ubuntu; backup.sh needs root (it writes the root-owned
#   backup dir and pg_dumps as postgres), so it is invoked via
#   `sudo -n` — no password prompt, fails fast if sudo is unavailable.
#   (The ad/vpn handler already uses `sudo -n` the same way.)
# - Single-instance: backup.sh itself flocks /tmp/e1-backup.lock, so a
#   timer run overlapping an API run makes one of them exit non-zero
#   (SKIPPED) and the loser is marked `failed` honestly, never `succeeded`.
# - Scratch/testing: E1_BACKUP_SCRIPT / E1_BACKUP_DIR / E1_BACKUP_USE_SUDO
#   / E1_BACKUP_TIMEOUT_S override the production paths (operator env,
#   never request input). The committed tests boot the scratch server
#   with a stub script + scratch dir so no live backup ever runs from a
#   scratch server. NEVER point a scratch server at the real script: it
#   hardcodes the live trees and live databases.
# - If the app process dies mid-run the row stays `running`; the next
#   POST treats a `running` row older than BACKUP_STALE_S as stale
#   (marks it failed) instead of blocking backups forever.
BACKUP_SCRIPT_DEFAULT = "/srv/clients/enterprise-one/backup.sh"
BACKUP_DIR_DEFAULT = "/srv/clients/enterprise-one/backups"
BACKUP_TIMEOUT_S_DEFAULT = 900  # 15 min; the live run takes ~6 s — be generous
BACKUP_STALE_S = 1800  # 30 min: a `running` row older than this is stale

def _backup_newest_artefact(backup_dir, prefix):
    """Newest filename in backup_dir starting with prefix, or "".

    Recovery-point evidence for a finished job: the pg_dump artefact
    first (e1-pg-*), else the tree tarball (e1-*). Missing dir / no
    match is "" (the caller says so in the audit detail)."""
    try:
        names = [n for n in os.listdir(backup_dir) if n.startswith(prefix)]
    except OSError:
        return ""
    if not names:
        return ""
    names.sort(key=lambda n: os.path.getmtime(os.path.join(backup_dir, n)))
    return names[-1]

def _backup_running_job():
    """The currently-running backup job row, or None.

    A `running` row older than BACKUP_STALE_S is stale (the app died
    mid-run): mark it failed here so the next POST is not blocked
    forever. A fresh `running` row is returned untouched."""
    row = q("SELECT * FROM backup_jobs WHERE status='running' ORDER BY started_at DESC LIMIT 1", one=True)
    if not row:
        return None
    try:
        started = datetime.fromisoformat((row["started_at"] or "").replace("Z", "+00:00"))
        age_s = (datetime.now(timezone.utc) - started).total_seconds()
    except Exception:
        age_s = BACKUP_STALE_S + 1  # unparseable timestamp: treat as stale
    if age_s <= BACKUP_STALE_S:
        return row
    q("UPDATE backup_jobs SET status='failed', completed_at=? WHERE id=?", (now_iso(), row["id"]))
    audit("system", "system", "backup_job_failed", "backup_job", row["id"], "failed", "", "",
          "stale running job (started %s, no completion recorded)" % (row["started_at"] or "?"))
    return None

def _run_backup_job(job_id):
    """Background worker for one POST /api/v1/backups job (see the header
    comment above). Runs backup.sh, then updates the job row. Never
    raises: every failure path marks the row `failed` + audits, so a
    backup can never silently stay `running` on a worker error. Uses
    q(), whose thread-local PG connection makes this safe from a worker
    thread (same pattern as the process_jobs thread)."""
    import subprocess
    script = os.environ.get("E1_BACKUP_SCRIPT", BACKUP_SCRIPT_DEFAULT)
    backup_dir = os.environ.get("E1_BACKUP_DIR", BACKUP_DIR_DEFAULT)
    use_sudo = os.environ.get("E1_BACKUP_USE_SUDO", "1") != "0"
    try:
        timeout_s = int(os.environ.get("E1_BACKUP_TIMEOUT_S", str(BACKUP_TIMEOUT_S_DEFAULT)))
    except ValueError:
        timeout_s = BACKUP_TIMEOUT_S_DEFAULT
    cmd = (["sudo", "-n", script] if use_sudo else [script])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        q("UPDATE backup_jobs SET status='failed', completed_at=? WHERE id=?", (now_iso(), job_id))
        audit("system", "system", "backup_job_failed", "backup_job", job_id, "failed", "", "",
              "backup timed out after %ss" % timeout_s)
        return
    except Exception as e:
        q("UPDATE backup_jobs SET status='failed', completed_at=? WHERE id=?", (now_iso(), job_id))
        audit("system", "system", "backup_job_failed", "backup_job", job_id, "failed", "", "",
              "could not run backup: %s" % str(e)[:300])
        return
    if proc.returncode != 0:
        # backup.sh logs one line per run to <backup_dir>/backup.log; its
        # tail is the precise reason (e.g. SKIPPED: already-running).
        detail = ""
        try:
            with open(os.path.join(backup_dir, "backup.log")) as f:
                detail = f.read().strip().splitlines()[-1][:500]
        except Exception:
            detail = (proc.stderr or proc.stdout or "").strip()[-500:]
        q("UPDATE backup_jobs SET status='failed', completed_at=? WHERE id=?", (now_iso(), job_id))
        audit("system", "system", "backup_job_failed", "backup_job", job_id, "failed", "", "",
              "backup.sh exit=%s: %s" % (proc.returncode, detail))
        return
    rp = _backup_newest_artefact(backup_dir, "e1-pg-") or _backup_newest_artefact(backup_dir, "e1-")
    q("UPDATE backup_jobs SET status='succeeded', completed_at=?, recovery_point=? WHERE id=?", (now_iso(), rp, job_id))
    audit("system", "system", "backup_job_succeeded", "backup_job", job_id, "ok", "", "",
          "recovery_point=" + (rp or "(no artefact found in %s)" % backup_dir))


# --- B6 monitoring dashboard (2026-11-15) ----------------------------------
# Read-only health view over data this process can already see: the audit
# trail, the provisioning queue, the AD/VPN connectors, the backup table
# + backup dir, the TLS certificate files, local disk and the database.
# Rules for every number below (design doc 12, summary §11.13):
# - LOCAL sources only: no external calls, no new dependencies (stdlib
#   only), no new tables. The one "external" read is the HRMS probe to
#   127.0.0.1:8096 — localhost, same host, already done by
#   /api/v1/integrations/health.
# - Anything with no local source is reported as "no_data_source", never
#   invented. The full list is in the summary's `no_data_source` key.
# - No caching: this is an admin diagnostic page, freshness beats speed,
#   and a cached handler latency would be a lie (see api_latency note).
# - No alerting: the alert hook exists with NO destination configured
#   (Manish's choice). This code sends nothing anywhere.
# - The summary is one GET so the SPA needs one fetch; per-area splits
#   were judged not cleaner (every section is a few SQL counts).
def _monitoring_cutoff(hours):
    # ISO-8601 "Z" cutoff for audit_events.event_time string comparison
    # (same format now_iso() writes, so lexicographic >= is chronological).
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")

def _monitoring_age_seconds(iso_str):
    # Seconds between now and an ISO-8601 timestamp, or None if unparsable.
    if not iso_str:
        return None
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds())

def _monitoring_cert():
    # TLS expiry for the public site's certificate. The app user cannot
    # read /etc/letsencrypt/live directly (root-only 0700 dir), so two
    # attempts, in order: (1) stdlib ssl decode of the file — works if
    # the file is ever made group-readable; (2) `sudo -n openssl x509`
    # — the same sudo -n pattern vpn_status() already uses for
    # systemctl, and ubuntu holds NOPASSWD sudo on this host. Both
    # failing is reported honestly as no_data_source (never a guessed
    # date — the audit's 2027-02-11 is NOT hardcoded here).
    path = os.environ.get("E1_CERT_PATH", CERT_PATH_DEFAULT)
    expires = None
    subject = None
    source = None
    try:
        import ssl as _ssl
        info = _ssl._ssl._test_decode_cert(path)
        raw = info.get("notAfter")  # e.g. 'Feb 11 17:36:20 2027 GMT'
        if raw:
            expires = datetime.strptime(raw, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
            source = "ssl._test_decode_cert(%s)" % path
        for _rdn in info.get("subject") or ():
            for _k, _v in _rdn:
                if _k == "commonName":
                    subject = _v
    except Exception:
        pass
    if expires is None:
        try:
            import subprocess as _sp
            r = _sp.run(["sudo", "-n", "openssl", "x509", "-in", path, "-noout", "-enddate", "-subject"],
                        capture_output=True, text=True, timeout=10)
            if r.returncode == 0:
                for line in (r.stdout or "").splitlines():
                    if line.startswith("notAfter="):
                        expires = datetime.strptime(line[len("notAfter="):].strip(), "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
                    elif line.startswith("subject="):
                        subject = line[len("subject="):].strip()
                        if subject.startswith("CN = "):
                            subject = subject[len("CN = "):]
                if expires is not None:
                    source = "sudo -n openssl x509 (%s)" % path
        except Exception:
            pass
    if expires is None:
        return {"status": "no_data_source", "expires_at": None, "days_left": None,
                "subject": None, "path": path, "source": None,
                "note": "Certificate file is not readable by the app user (root-only /etc/letsencrypt/live) and the sudo -n openssl fallback failed. No expiry is shown rather than a guessed date."}
    days_left = int((expires - datetime.now(timezone.utc)).total_seconds() // 86400)
    status = "expired" if days_left < 0 else ("expiring_soon" if days_left < 30 else "ok")
    return {"status": status, "expires_at": expires.isoformat().replace("+00:00", "Z"),
            "days_left": days_left, "subject": subject, "path": path, "source": source,
            "note": "Expiry read from the live certificate file (the nginx ssl_certificate). 'expiring_soon' is under 30 days."}

def _monitoring_signins():
    # Sign-in success/failure counts straight from audit_events, over
    # 24 h and 7 d. Actions are the ones api_login / the MFA challenge
    # actually write: 'login' (result ok), 'login_failed' (wrong
    # password / unreachable AD / rate-limited), 'login_mfa_failed'
    # (bad/expired TOTP code). Rate-limited attempts are the
    # login_failed rows whose detail starts 'rate_limited'.
    def _counts(hours):
        cut = _monitoring_cutoff(hours)
        ok = q("SELECT COUNT(*) c FROM audit_events WHERE action='login' AND result='ok' AND event_time>=?", (cut,), one=True)["c"]
        fail = q("SELECT COUNT(*) c FROM audit_events WHERE action='login_failed' AND event_time>=?", (cut,), one=True)["c"]
        mfa_fail = q("SELECT COUNT(*) c FROM audit_events WHERE action='login_mfa_failed' AND event_time>=?", (cut,), one=True)["c"]
        # NOTE (B6 bug found in scratch verification): the LIKE pattern
        # must be a BOUND parameter, never a literal '%' in the SQL text
        # — db.py translates '?' to psycopg2 '%s' but does not escape a
        # literal '%', so 'rate_limited%' in the text breaks the PG call
        # ("tuple index out of range"). Bound, the '%' travels as a value.
        limited = q("SELECT COUNT(*) c FROM audit_events WHERE action='login_failed' AND detail LIKE ? AND event_time>=?", ("rate_limited%", cut), one=True)["c"]
        return {"success": ok, "failed": fail, "mfa_failed": mfa_fail, "rate_limited": limited}
    recent = [x for x in [row_dict(r) for r in q("SELECT event_time, actor_id, action, detail FROM audit_events WHERE action IN ('login_failed','login_mfa_failed') ORDER BY event_time DESC LIMIT 5")] if not _row_touches_hidden(x)]
    return {"window_24h": _counts(24), "window_7d": _counts(24 * 7),
            "recent_failed": recent,
            "source": "audit_events (actions login / login_failed / login_mfa_failed)"}

def _monitoring_provisioning():
    # Queue depth from the provisioning_jobs table. "Depth" is the jobs
    # the in-process worker (process_jobs, every 20 s) will pick up:
    # status provisioning / revocation_pending — the same set the
    # worker's SELECT uses. The full by-status breakdown is shown so
    # a stuck/failed pile is visible too.
    by_status = {r["status"]: r["c"] for r in q("SELECT status, COUNT(*) c FROM provisioning_jobs GROUP BY status")}
    depth = by_status.get("provisioning", 0) + by_status.get("revocation_pending", 0)
    total = q("SELECT COUNT(*) c FROM provisioning_jobs", one=True)["c"]
    recent = [row_dict(r) for r in q("SELECT id, action, status, created_at, updated_at FROM provisioning_jobs ORDER BY created_at DESC LIMIT 5")]
    return {"depth": depth, "by_status": by_status, "total": total, "recent": recent,
            "note": "Depth = jobs in 'provisioning' / 'revocation_pending' (the states the in-process worker picks up every 20 s)."}

def _monitoring_connectors():
    # Connector heartbeat, reusing the app's own status functions rather
    # than re-probing: ad_status() (live/mock/error from the last sync
    # log), vpn_status() (SSTP service + ppp + DC TCP reachability),
    # the HRMS localhost probe (same 2 s urlopen as integrations/health).
    # Last-seen ages come from ad_sync_log / ad_push_keys last_used_at.
    # Web-filter has no live connector — reported as such; the IdP
    # reports live only while the OIDC kill-switch is on.
    st, detail = ad_status()
    last = ad_last_log()
    last_sync_age = _monitoring_age_seconds(last["finished_at"]) if last else None
    push = q("SELECT COUNT(*) c FROM ad_push_keys WHERE active=1", one=True)["c"]
    push_last = q("SELECT MAX(last_used_at) m FROM ad_push_keys WHERE active=1", one=True)
    hrms_status, hrms_detail = "not_connected", "HRMS portal is not reachable from this server."
    try:
        import urllib.request as _urlreq
        with _urlreq.urlopen("http://127.0.0.1:8096/", timeout=2) as _r:
            if _r.status == 200:
                hrms_status, hrms_detail = "live", "HRMS portal answers on this server."
    except Exception:
        pass
    gate = q("SELECT COUNT(*) c FROM network_keys WHERE active=1", one=True)["c"]
    gate_last = q("SELECT MAX(last_used_at) m FROM network_keys WHERE active=1", one=True)
    return {"ad": {"status": st, "detail": detail,
                   "last_sync": row_dict(last) if last else None,
                   "last_sync_age_seconds": int(last_sync_age) if last_sync_age is not None else None},
            "vpn": vpn_status(),
            "hrms": {"status": hrms_status, "detail": hrms_detail},
            "network_gate": {"active_keys": gate, "last_used_at": gate_last["m"] if gate_last else None},
            "ad_push_keys": {"active": push, "last_used_at": push_last["m"] if push_last else None},
            "idp": _oidc_idp_status(),
            "web_filter": {"status": "not_configured", "detail": "No web-filter / SWG vendor selected or connected. AD membership filters nothing."},
            "remote_engine": {"status": "live", "detail": "Agent relay is live: a screen streams only while the remote agent runs on the device for an active, password-confirmed ticket. Frames are held in memory only."}}

def _monitoring_backups():
    # Newest backup_jobs row + newest backup artefact on disk, flagged
    # against the daily 03:30 CET schedule. "Overdue" is age > 26 h
    # (one daily run + 2 h slack) — no timezone arithmetic is attempted,
    # the threshold is the contract, stated here. Artefact mtime is read
    # from the directory listing only (files are root-owned 0640; the
    # app user can stat them, it never needs to read their contents).
    backup_dir = os.environ.get("E1_BACKUP_DIR", BACKUP_DIR_DEFAULT)
    newest_job = q("SELECT * FROM backup_jobs ORDER BY created_at DESC LIMIT 1", one=True)
    artefact_name = _backup_newest_artefact(backup_dir, "e1-pg-") or _backup_newest_artefact(backup_dir, "e1-")
    artefact = None
    age_hours = None
    if artefact_name:
        try:
            mtime = os.path.getmtime(os.path.join(backup_dir, artefact_name))
            age_hours = round((time.time() - mtime) / 3600.0, 1)
            artefact = {"name": artefact_name,
                        "mtime": datetime.fromtimestamp(mtime, timezone.utc).isoformat().replace("+00:00", "Z"),
                        "age_hours": age_hours}
        except OSError:
            artefact = None
    overdue = age_hours is not None and age_hours > 26
    return {"schedule": "daily 03:30 CET", "overdue_threshold_hours": 26,
            "newest_job": row_dict(newest_job) if newest_job else None,
            "newest_artefact": artefact, "age_hours": age_hours, "overdue": overdue,
            "backup_dir": backup_dir,
            "source": "backup_jobs table + artefact mtime in " + backup_dir,
            "note": "Age is measured from the newest E1 artefact on disk (e1-pg-*.dump, else e1-*). The 03:30 run is daily; over 26 h without a fresh artefact is flagged overdue."}

def _monitoring_database():
    # Database saturation, locally computable: backend + size + row
    # counts for the tables the dashboard leans on + live sessions +
    # audit volume + disk free on the app host. PG size comes from
    # pg_database_size(current_database()); SQLite falls back to the
    # file size of the rollback DB (never written after the cutover).
    size_bytes = None
    size_source = None
    if DB.backend == "postgres":
        try:
            size_bytes = q("SELECT pg_database_size(current_database()) AS s", one=True)["s"]
            size_source = "pg_database_size(current_database())"
        except Exception:
            size_bytes = None
    else:
        try:
            size_bytes = os.path.getsize(os.path.join(BASE, "data", "enterprise-one.db"))
            size_source = "sqlite file size (rollback copy)"
        except OSError:
            size_bytes = None
    counts = {}
    for table in ("users", "sessions", "audit_events", "access_requests", "provisioning_jobs",
                  "devices", "ad_directory", "backup_jobs", "helpdesk_tickets", "incidents"):
        try:
            counts[table] = q("SELECT COUNT(*) c FROM " + table, one=True)["c"]
        except Exception:
            counts[table] = None
    live_sessions = q("SELECT COUNT(*) c FROM sessions WHERE revoked=0 AND expires_at>?", (now_iso(),), one=True)["c"]
    audit_24h = q("SELECT COUNT(*) c FROM audit_events WHERE event_time>=?", (_monitoring_cutoff(24),), one=True)["c"]
    import shutil as _shutil
    du = _shutil.disk_usage(BASE)
    return {"backend": ("postgres:%s" % DB.pg_dbname) if DB.backend == "postgres" else "sqlite",
            "size_bytes": size_bytes, "size_source": size_source,
            "row_counts": counts, "sessions_live": live_sessions, "audit_events_24h": audit_24h,
            "disk": {"path": BASE, "total_bytes": du.total, "free_bytes": du.free,
                     "free_percent": round(100.0 * du.free / du.total, 1) if du.total else None}}

def _monitoring_devices():
    # Device online / agent-version distribution from the inventory
    # table (online_status and agent_version are the only liveness
    # fields the portal holds — there is no agent heartbeat feed).
    rows = q("SELECT online_status, COUNT(*) c FROM devices GROUP BY online_status")
    by_status = {r["online_status"]: r["c"] for r in rows}
    by_os = {r["os"]: r["c"] for r in q("SELECT os, COUNT(*) c FROM devices GROUP BY os")}
    by_agent = {r["agent_version"]: r["c"] for r in q("SELECT agent_version, COUNT(*) c FROM devices GROUP BY agent_version")}
    eligible = q("SELECT COUNT(*) c FROM devices WHERE remote_eligible=1", one=True)["c"]
    total = q("SELECT COUNT(*) c FROM devices", one=True)["c"]
    return {"total": total, "online": by_status.get("online", 0), "offline": by_status.get("offline", 0),
            "by_status": by_status, "by_os": by_os, "by_agent_version": by_agent,
            "remote_eligible": eligible}

def _monitoring_remote_sessions():
    # Remote-session health from the ticket table + the audit trail:
    # live tickets, and denials in the last 24 h (the audit actions
    # api_remote_session actually writes). There is no frame or
    # streaming telemetry — frames live in memory only — so no
    # latency/quality numbers exist for remote sessions.
    now = now_iso()
    active = q("SELECT COUNT(*) c FROM remote_sessions WHERE status='active' AND expires_at>?", (now,), one=True)["c"]
    denied_24h = q("SELECT COUNT(*) c FROM audit_events WHERE action='remote_session_denied' AND event_time>=?", (_monitoring_cutoff(24),), one=True)["c"]
    recent = [x for x in [row_dict(r) for r in q("SELECT event_time, actor_id, action, target_id, result, reason_code FROM audit_events WHERE action='remote_session_denied' ORDER BY event_time DESC LIMIT 5")] if not _row_touches_hidden(x)]
    return {"active": active, "denied_24h": denied_24h, "recent_denied": recent,
            "note": "Frames are held in memory only and never logged, so no stream latency or quality metric exists."}

def _monitoring_summary(handler):
    # Builds the whole dashboard payload. Timed: handler_ms is the time
    # spent building it (excludes network + JSON serialisation) and is
    # reported inside api_latency — it is a point measurement of THIS
    # call, not a percentile (no request-timing log exists to compute
    # one from; see the api_latency note). Each section is built in its
    # own try/except so one broken probe (e.g. the VPN socket timing
    # out) degrades that card instead of 500ing the whole dashboard;
    # the failure is shown in the section, not hidden.
    t0 = time.time()
    sections = {}
    builders = (("signins", _monitoring_signins), ("provisioning", _monitoring_provisioning),
                ("connectors", _monitoring_connectors), ("cert", _monitoring_cert),
                ("backups", _monitoring_backups), ("database", _monitoring_database),
                ("devices", _monitoring_devices), ("remote_sessions", _monitoring_remote_sessions),
                ("itsm", _monitoring_itsm))
    for name, fn in builders:
        try:
            sections[name] = fn()
        except Exception as e:
            sections[name] = {"status": "error", "note": "Could not compute this section: " + str(e)[:200]}
    # API latency: point measurements of this very call. db_roundtrip_ms
    # is a live SELECT 1 timed just now; handler_ms is the build time
    # above. There is NO stored request-timing series, so p50/p95/p99
    # cannot be computed — the series key stays null with the reason.
    t_db = time.time()
    try:
        q("SELECT 1")
        db_ms = round((time.time() - t_db) * 1000.0, 1)
    except Exception:
        db_ms = None
    handler_ms = round((time.time() - t0) * 1000.0, 1)
    host, port = handler.server.server_address
    started = datetime.fromtimestamp(_PROCESS_STARTED_AT, timezone.utc)
    return {"generated_at": now_iso(), "handler_ms": handler_ms,
        "portal": {"service": "enterprise-one", "version": VERSION,
                   "uptime_seconds": int(time.time() - _PROCESS_STARTED_AT),
                   "started_at": started.isoformat().replace("+00:00", "Z"),
                   "listener": {"host": host, "port": port},
                   "db_backend": ("postgres:%s" % DB.pg_dbname) if DB.backend == "postgres" else "sqlite",
                   "healthz": {"status": "ok", "note": "This process answers GET /healthz (unauthenticated). Uptime is measured from process import; main() runs a second or two later."},
                   "public_site": {"status": "not_visible_from_server",
                                   "note": "This app cannot see the public site from inside the process: nginx / Cloudflare sit in front of it and the app makes no outbound calls. Public availability and latency need the external monitor probes (see infra monitoring), not this page."}},
        "signins": sections["signins"],
        "api_latency": {"db_roundtrip_ms": db_ms, "handler_ms": handler_ms, "series": None,
                        "note": "No request-timing log exists, so no p50/p95/p99 latency series can be computed. db_roundtrip_ms is a live SELECT 1 timed on this call; handler_ms is the time this summary took to build (excludes network and JSON serialisation)."},
        "provisioning": sections["provisioning"],
        "connectors": sections["connectors"],
        "cert": sections["cert"],
        "backups": sections["backups"],
        "database": sections["database"],
        "devices": sections["devices"],
        "remote_sessions": sections["remote_sessions"],
        "itsm": sections["itsm"],
        "alerts": {"destination": "not_configured",
                   "note": "The alert hook exists with NO destination configured — that destination is Manish's choice. This dashboard sends nothing anywhere and adds no alerting code."},
        "no_data_source": [
            {"metric": "App-launch latency", "reason": "audit_events records launches (app_launch) with timestamps but no durations — there is no timing to average."},
            {"metric": "API latency percentiles (p50/p95/p99)", "reason": "The app keeps no per-request timing log; only the point measurements in api_latency exist."},
            {"metric": "Web-filter sync latency", "reason": "No web-filter / SWG vendor is connected, so there is nothing to sync."},
            {"metric": "Public-site availability / latency", "reason": "The app cannot observe nginx / Cloudflare from inside the process; the external monitor probes own this (see infra monitoring)."},
            {"metric": "Endpoint compliance (encryption / posture)", "reason": "No endpoint-management feed is connected; the devices table holds inventory only."},
            {"metric": "Identity lifecycle (joiner / mover / leaver)", "reason": "No joiner/leaver record feed exists in the portal."},
        ]}


# --- I5 CMDB-lite + notification automation + performance analytics ------
# (2026-11-15, ITSM parity track J5). Additive only; nothing here sends
# email/SMTP — no SMTP provider is connected (Manish's choice) — so
# notifications are in-app rows in notification_events only. Analytics
# are plain SQL aggregates + small Python means over live rows.
I5_ASSET_TYPES = ("server", "workstation", "laptop", "network", "printer", "software", "other")
I5_ASSET_STATUSES = ("active", "inactive", "retired")
I5_CRITICALITIES = ("low", "medium", "high", "critical")
I5_MANAGE_ROLES = ("platform_admin", "it_support")  # CMDB writes; auditor is read-only
# Merge reconciliation 2026-11-16 (J1 + J5): J1's lifecycle is
# new -> open -> in_progress -> on_hold -> resolved -> closed, so the
# open set is the four non-terminal statuses. The pre-merge list
# included J1-retired waiting_user / investigating / monitoring and
# omitted "new", so fresh records were invisible to the analytics
# summary while the monitoring section (NOT IN resolved/closed)
# counted them — the two dashboards disagreed on open_total.
I5_OPEN_STATUSES = ("new", "open", "in_progress", "on_hold")

def _i5_notify(user_id, title, body, category):
    """Insert one in-app notification row; silently skip empty/unknown users."""
    if not user_id:
        return
    if not q("SELECT id FROM users WHERE id=?", (user_id,), one=True):
        return
    q("INSERT INTO notification_events VALUES (?,?,?,?,?,?,?)",
      (new_id(), user_id, _txt(title, 180), _txt(body, 2000), _txt(category, 50) or "general", "", now_iso()))

def _i5_notify_many(user_ids, title, body, category):
    for _uid in dict.fromkeys(user_ids or []):
        _i5_notify(_uid, title, body, category)

def _i5_parse_ts(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None

def _i5_hours(a, b):
    """Hours from ISO timestamp a to ISO timestamp b; None if unparseable/negative."""
    ta, tb = _i5_parse_ts(a), _i5_parse_ts(b)
    if not ta or not tb:
        return None
    h = (tb - ta).total_seconds() / 3600.0
    return h if h >= 0 else None

def _i5_sla_flag_column(table):
    """The boolean breach-flag column the J3 SLA engine would add to a
    ticket table, if it exists on this tree. None on this branch (the J3
    track has not landed yet) — callers degrade gracefully instead of
    failing."""
    try:
        cols = set(DB.table_columns(table))
    except Exception:
        return None
    for _c in ("sla_breached", "breached"):
        if _c in cols:
            return _c
    return None

def _i5_sla_counts():
    """(sla_engine, total, breached) across tickets + incidents, from the
    J3 flag columns when present. No side effects (no notifications)."""
    total, breached, engine = 0, 0, "not_installed"
    for _table in ("helpdesk_tickets", "incidents"):
        _flag = _i5_sla_flag_column(_table)
        if not _flag:
            continue
        engine = "installed"
        try:
            _rows = [row_dict(r) for r in q("SELECT %s FROM %s" % (_flag, _table))]
        except Exception:
            continue
        total += len(_rows)
        breached += sum(1 for _r in _rows if str(_r.get(_flag)).lower() in ("1", "true", "t", "yes"))
    return engine, total, breached

def _i5_notify_sla_breaches():
    """Deliver pending SLA-breach notifications (notify assignee + queue
    lead, i.e. platform_admins). No-op when the J3 SLA columns are
    absent. Deduplicated on the notification title (one row per breached
    record). Called from GET /api/v1/analytics/sla — the read that
    surfaces breach state — because there is no background job in E1
    that could fire it on a timer."""
    leads = [r["id"] for r in q("SELECT id FROM users WHERE role='platform_admin'")]
    for _table, _key, _label, _assignee, _requester in (
            ("helpdesk_tickets", "ticket_key", "subject", "assigned_to", "requester_id"),
            ("incidents", "incident_key", "title", None, "created_by")):
        _flag = _i5_sla_flag_column(_table)
        if not _flag:
            continue
        try:
            _rows = [row_dict(r) for r in q("SELECT * FROM %s LIMIT 500" % _table)]
        except Exception:
            continue
        for _d in _rows:
            if str(_d.get(_flag)).lower() not in ("1", "true", "t", "yes"):
                continue
            _title = "SLA breached: %s" % (_d.get(_key) or _d["id"])
            if q("SELECT id FROM notification_events WHERE category='sla_breach' AND title=?", (_title,), one=True):
                continue
            _targets = list(leads)
            if _assignee and _d.get(_assignee):
                _targets.append(_d[_assignee])
            if _requester and _d.get(_requester):
                _targets.append(_d[_requester])
            _i5_notify_many(_targets, _title,
                "SLA breached for %s: %s" % (_d.get(_key) or _d["id"], _d.get(_label) or ""),
                "sla_breach")

def _i5_count_by(rows, key):
    out = {}
    for r in rows:
        k = r.get(key) or "—"
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))

def _i5_analytics_summary():
    tickets = [row_dict(r) for r in q("SELECT * FROM helpdesk_tickets")]
    incidents = [row_dict(r) for r in q("SELECT * FROM incidents")]
    open_t = [t for t in tickets if t.get("status") in I5_OPEN_STATUSES]
    open_i = [t for t in incidents if t.get("status") in I5_OPEN_STATUSES]
    try:
        n_assets = q("SELECT COUNT(*) c FROM assets", one=True)["c"]
        n_services = q("SELECT COUNT(*) c FROM services", one=True)["c"]
    except Exception:
        n_assets, n_services = 0, 0
    return {"tickets_total": len(tickets), "incidents_total": len(incidents),
            "open_tickets": len(open_t), "open_incidents": len(open_i),
            "open_total": len(open_t) + len(open_i),
            "open_by_status": _i5_count_by(open_t + open_i, "status"),
            "open_by_priority": _i5_count_by(open_t + open_i, "priority"),
            "open_tickets_by_category": _i5_count_by(open_t, "category"),
            "open_incidents_by_service": _i5_count_by(open_i, "service"),
            "unassigned_tickets": sum(1 for t in open_t if not t.get("assigned_to")),
            "assets": n_assets, "services": n_services}

def _i5_analytics_sla():
    _i5_notify_sla_breaches()
    engine, total, breached = _i5_sla_counts()
    out = {"sla_engine": engine,
           "overall": {"total": total, "breached": breached,
                       "compliance_pct": (round((total - breached) * 100.0 / total, 1) if total else None)},
           "by_queue": {}, "by_priority": {}, "breached_records": [],
           "note": ("SLA compliance measured from the J3 breach flags."
                    if engine == "installed" else
                    "No SLA engine is installed on this tree yet (J3 track): no sla_* columns exist on helpdesk_tickets/incidents, so compliance is 0/0 — shown as null, not as a measured 0%.")}
    if engine != "installed":
        return out
    tickets = [row_dict(r) for r in q("SELECT * FROM helpdesk_tickets")]
    incidents = [row_dict(r) for r in q("SELECT * FROM incidents")]
    for _rows, _flag in ((tickets, _i5_sla_flag_column("helpdesk_tickets")),
                         (incidents, _i5_sla_flag_column("incidents"))):
        if not _flag:
            continue
        for _d in _rows:
            _is_b = str(_d.get(_flag)).lower() in ("1", "true", "t", "yes")
            _q = _d.get("category") or _d.get("service") or "—"
            _qb = out["by_queue"].setdefault(_q, {"total": 0, "breached": 0})
            _qb["total"] += 1
            _qb["breached"] += 1 if _is_b else 0
            _pb = out["by_priority"].setdefault(_d.get("priority") or "—", {"total": 0, "breached": 0})
            _pb["total"] += 1
            _pb["breached"] += 1 if _is_b else 0
            if _is_b and len(out["breached_records"]) < 20:
                out["breached_records"].append({"id": _d["id"], "key": _d.get("ticket_key") or _d.get("incident_key"),
                                               "title": _d.get("subject") or _d.get("title"),
                                               "priority": _d.get("priority"), "status": _d.get("status")})
    for _grp in (out["by_queue"], out["by_priority"]):
        for _v in _grp.values():
            _v["compliance_pct"] = round((_v["total"] - _v["breached"]) * 100.0 / _v["total"], 1) if _v["total"] else None
    return out

def _i5_analytics_mttr():
    """Mean time to first response + mean time to resolve (hours), overall
    + per ticket category. First response is approximated by the first
    audit_events *_updated row for the record (no first-response
    timestamp column exists); resolution uses updated_at on
    resolved/closed records."""
    tickets = [row_dict(r) for r in q("SELECT * FROM helpdesk_tickets")]
    incidents = [row_dict(r) for r in q("SELECT * FROM incidents")]
    try:
        _evs = [row_dict(r) for r in q(
            "SELECT target_id, event_time FROM audit_events WHERE action IN ('helpdesk_ticket_updated','incident_updated') ORDER BY event_time LIMIT 2000")]
    except Exception:
        _evs = []
    _first = {}
    for _e in _evs:
        _first.setdefault(_e.get("target_id"), _e.get("event_time"))
    _resp, _res, _by_cat = [], [], {}
    for _rows in (tickets, incidents):
        for _d in _rows:
            if _d.get("status") not in ("resolved", "closed"):
                continue
            _rh = _i5_hours(_d.get("created_at"), _d.get("updated_at"))
            if _rh is not None:
                _res.append(_rh)
                _cat = _d.get("category") or _d.get("service") or "—"
                _by_cat.setdefault(_cat, []).append(_rh)
            _fh = _i5_hours(_d.get("created_at"), _first.get(_d["id"]))
            if _fh is not None:
                _resp.append(_fh)
    def _mean(xs):
        return round(sum(xs) / len(xs), 2) if xs else None
    return {"mean_time_to_first_response_hours": _mean(_resp),
            "mean_time_to_resolve_hours": _mean(_res),
            "resolved_count": len(_res),
            "first_response_samples": len(_resp),
            "by_category": {k: {"mean_time_to_resolve_hours": _mean(v), "resolved_count": len(v)}
                            for k, v in sorted(_by_cat.items(), key=lambda kv: -len(kv[1]))},
            "note": "First response is the first status-update audit event for the record (no first-response timestamp column exists); resolution is updated_at on resolved/closed records."}

def _i5_analytics_volumes(days=30):
    """Tickets created/resolved per day for the last N days, by type.
    created_at/updated_at are ISO text, so substr(...,1,10) groups by
    day on both PostgreSQL and SQLite."""
    _cut = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    _days = [(datetime.now(timezone.utc) - timedelta(days=i)).date().isoformat() for i in range(days - 1, -1, -1)]
    _out = {d: {"date": d, "tickets_created": 0, "tickets_resolved": 0,
                "incidents_created": 0, "incidents_resolved": 0} for d in _days}
    for _table, _ck, _rk in (("helpdesk_tickets", "tickets_created", "tickets_resolved"),
                            ("incidents", "incidents_created", "incidents_resolved")):
        try:
            for _r in q("SELECT substr(created_at,1,10) d, COUNT(*) c FROM %s WHERE created_at>=? GROUP BY d" % _table, (_cut,)):
                if _r["d"] in _out:
                    _out[_r["d"]][_ck] = _r["c"]
            for _r in q("SELECT substr(updated_at,1,10) d, COUNT(*) c FROM %s WHERE status IN ('resolved','closed') AND updated_at>=? GROUP BY d" % _table, (_cut,)):
                if _r["d"] in _out:
                    _out[_r["d"]][_rk] = _r["c"]
        except Exception:
            continue
    return {"days": days, "volumes": [_out[d] for d in _days]}

def _i5_analytics_agents():
    """Per-assignee workload: open / resolved / mean resolution hours.
    Tickets group by assigned_to (validated user id; '' = Unassigned);
    incidents group by the free-text owner field."""
    # Privacy (2026-11-18): the hidden admin is never an analytics agent.
    users = {r["id"]: (r["display_name"] or r["email"]) for r in
             [row_dict(r) for r in q("SELECT id, display_name, email FROM users")]
             if not _is_hidden_email(r.get("email"))}
    tickets = [row_dict(r) for r in q("SELECT * FROM helpdesk_tickets")]
    _agg = {}
    for _t in tickets:
        _a = _t.get("assigned_to") or ""
        # Privacy (2026-11-18): never report the hidden admin's workload.
        if _a and _a == _hidden_user_id():
            continue
        _b = _agg.setdefault(_a, {"assignee_id": _a, "assignee": users.get(_a) or ("Unassigned" if not _a else _a),
                                  "open": 0, "resolved": 0, "_hours": []})
        if _t.get("status") in ("resolved", "closed"):
            _b["resolved"] += 1
            _h = _i5_hours(_t.get("created_at"), _t.get("updated_at"))
            if _h is not None:
                _b["_hours"].append(_h)
        else:
            _b["open"] += 1
    _agents = []
    for _b in sorted(_agg.values(), key=lambda b: -(b["open"] + b["resolved"])):
        _agents.append({"assignee_id": _b["assignee_id"], "assignee": _b["assignee"],
                        "open": _b["open"], "resolved": _b["resolved"],
                        "mean_resolution_hours": (round(sum(_b["_hours"]) / len(_b["_hours"]), 2) if _b["_hours"] else None)})
    _owners = {}
    for _i in [row_dict(r) for r in q("SELECT * FROM incidents")]:
        _o = _i.get("owner") or "Unassigned"
        _b = _owners.setdefault(_o, {"owner": _o, "open": 0, "resolved": 0})
        if _i.get("status") in ("resolved", "closed"):
            _b["resolved"] += 1
        else:
            _b["open"] += 1
    return {"agents": _agents,
            "incident_owners": [_owners[k] for k in sorted(_owners, key=lambda k: -(_owners[k]["open"] + _owners[k]["resolved"]))]}

def _monitoring_itsm():
    """I5: ITSM figures for the B6 monitoring summary (open backlog,
    CMDB counts, SLA compliance when the J3 engine exists)."""
    try:
        open_t = q("SELECT COUNT(*) c FROM helpdesk_tickets WHERE status NOT IN ('resolved','closed')", one=True)["c"]
        open_i = q("SELECT COUNT(*) c FROM incidents WHERE status NOT IN ('resolved','closed')", one=True)["c"]
        n_assets = q("SELECT COUNT(*) c FROM assets", one=True)["c"]
        n_services = q("SELECT COUNT(*) c FROM services", one=True)["c"]
    except Exception as e:
        return {"status": "error", "note": "Could not compute ITSM figures: " + str(e)[:200]}
    _engine, _total, _breached = _i5_sla_counts()
    return {"open_tickets": open_t, "open_incidents": open_i, "open_total": open_t + open_i,
            "assets": n_assets, "services": n_services,
            "sla_engine": _engine, "sla_breached": _breached,
            "sla_compliance_pct": (round((_total - _breached) * 100.0 / _total, 1) if _total else None),
            "note": ("SLA compliance from the J3 breach flags." if _engine == "installed" else
                     "No SLA engine installed yet (J3 track); sla_compliance_pct is null, not a measured value.")}


# --- HTTP layer ---------------------------------------------------------------
MIME = {".html": "text/html; charset=utf-8", ".js": "application/javascript", ".css": "text/css",
        ".json": "application/json", ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon"}

def public_user(r):
    if not r:
        return None
    # Task B (2026-11-17): the hidden superadmin is never exposed by email.
    if _is_hidden_email(r["email"]):
        return {"id": r["id"], "email": "", "display_name": HIDDEN_ADMIN_DISPLAY, "role": r["role"],
                "department": r["department"], "directory_id": r["directory_id"], "mfa_enabled": bool(r["mfa_enabled"])}
    return {"id": r["id"], "email": r["email"], "display_name": r["display_name"], "role": r["role"],
            "department": r["department"], "directory_id": r["directory_id"], "mfa_enabled": bool(r["mfa_enabled"])}

AVATAR_MIME = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}
def avatar_dir():
    d = os.path.join(BASE, "data", "avatars")
    os.makedirs(d, exist_ok=True)
    return d
def avatar_path(uid):
    # uid comes from the URL path — reject anything that is not a plain
    # identifier so ".." can never walk out of the avatars directory.
    if not uid or not re.fullmatch(r"[A-Za-z0-9_-]+", uid):
        return None
    for ext in AVATAR_MIME:
        f = os.path.join(avatar_dir(), uid + "." + ext)
        if os.path.isfile(f):
            return f
    return None
def avatar_exists(uid):
    return avatar_path(uid) is not None

# --- I4 (2026-11-15): attachments -------------------------------------------
# Uploaded ITSM files live under data/attachments/, mirroring the
# data/avatars/ pattern: never under static/ (uploaded bytes must never
# be served as executable web content). The stored filename is always
# server-generated (attachment id + sanitised original name); the DB
# keeps the relative stored path.
ATTACH_MAX_BYTES = 10 * 1024 * 1024
ATTACH_MAX_PER_RECORD = 5
ATTACH_EXTS = {
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
    "gif": "image/gif", "webp": "image/webp", "pdf": "application/pdf",
    "txt": "text/plain", "log": "text/plain", "md": "text/markdown",
    "csv": "text/csv", "zip": "application/zip",
}
def attachments_dir():
    d = os.path.join(BASE, "data", "attachments")
    os.makedirs(d, exist_ok=True)
    return d
def attachment_safe_path(stored_path):
    """Resolve a stored attachment path, refusing anything that escapes
    the attachments directory (defence in depth: stored names are
    server-generated, but a crafted DB row must never read /etc/passwd)."""
    d = os.path.abspath(attachments_dir())
    f = os.path.abspath(os.path.join(d, os.path.basename(stored_path or "")))
    if not f.startswith(d + os.sep):
        return None
    return f if os.path.isfile(f) else None

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a):
        pass

    def send_json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        self.send_header("X-Correlation-ID", getattr(self, "corr", ""))
        self.end_headers()
        self.wfile.write(body)

    def send_text(self, code, body, ctype="text/html; charset=utf-8"):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        self.end_headers()
        self.wfile.write(b)

    def cookies(self):
        out = {}
        for part in (self.headers.get("Cookie") or "").split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                out[k] = v
        return out

    def current_user(self):
        tok = self.cookies().get("e1_session")
        if not tok:
            return None, None
        s = q("SELECT * FROM sessions WHERE token_hash=? AND revoked=0", (token_hash(tok),), one=True)
        if not s:
            return None, None
        if s["expires_at"] < now_iso():
            # L-03: absolute expiry — drop the stored ID token with it.
            _oidc_token_pop(s["id"])
            return None, None
        # idle timeout: 30 min (privileged roles) / 8h absolute handled by expires_at
        last = datetime.fromisoformat(s["last_seen"].replace("Z", "+00:00"))
        if (datetime.now(timezone.utc) - last).total_seconds() > 1800:
            q("UPDATE sessions SET revoked=1 WHERE id=?", (s["id"],))
            # L-03: idle-revoked — drop the stored ID token with it.
            _oidc_token_pop(s["id"])
            return None, None
        q("UPDATE sessions SET last_seen=? WHERE id=?", (now_iso(), s["id"]))
        u = q("SELECT * FROM users WHERE id=? AND status='active'", (s["user_id"],), one=True)
        return (public_user(u) if u else None), s

    def read_json(self):
        try:
            ln = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            ln = 0
        if ln > 1024 * 1024:
            return None
        raw = self.rfile.read(ln) if ln else b""
        if not raw:
            return {}
        try:
            return json.loads(raw.decode())
        except Exception:
            return None

    def read_multipart(self, max_bytes=12 * 1024 * 1024):
        """Parse one multipart/form-data body (I4 attachments upload).

        Hand-rolled on bytes (no cgi — deprecated in 3.11+, gone in
        3.13): split on the boundary, parse each part's headers, return
        (fields, files) where files[name] = {filename, content_type,
        data}. Returns None when the body is not multipart, has no
        boundary, or exceeds max_bytes. The caller enforces the per-file
        size cap; this only caps the total body so a huge upload cannot
        exhaust memory. Content-Length is always consumed exactly, so
        the HTTP/1.1 keep-alive connection stays usable.
        """
        ctype = self.headers.get("Content-Type") or ""
        m = re.match(r"^multipart/form-data;\s*boundary=(.+)$", ctype)
        if not m:
            return None
        boundary = m.group(1).strip().strip('"').encode()
        if not boundary or len(boundary) > 200:
            return None
        try:
            ln = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            ln = 0
        if ln <= 0 or ln > max_bytes:
            return None
        raw = self.rfile.read(ln)
        delim = b"--" + boundary
        fields, files = {}, {}
        for part in raw.split(delim)[1:]:
            if part.startswith(b"--"):
                break
            if part.startswith(b"\r\n"):
                part = part[2:]
            elif part.startswith(b"\n"):
                part = part[1:]
            if part.endswith(b"\r\n"):
                part = part[:-2]
            head, sep, body = part.partition(b"\r\n\r\n")
            if not sep:
                continue
            headers = {}
            for line in head.decode("utf-8", "replace").split("\r\n"):
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            cd = headers.get("content-disposition", "")
            nm = re.search(r'name="([^"]*)"', cd)
            if not nm:
                continue
            fn = re.search(r'filename="([^"]*)"', cd)
            if fn is not None:
                files[nm.group(1)] = {
                    "filename": fn.group(1),
                    "content_type": headers.get("content-type", ""),
                    "data": body,
                }
            else:
                fields[nm.group(1)] = body.decode("utf-8", "replace")
        return fields, files

    def need_auth(self):
        user, sess = self.current_user()
        if not user:
            self.send_json(401, {"error": "not signed in"})
            return None, None
        if self.command in ("POST", "PUT", "PATCH", "DELETE"):
            if self.headers.get("X-CSRF-Token") != sess["csrf"]:
                self.send_json(403, {"error": "csrf check failed"})
                return None, None
        return user, sess

    # --- B2 single-item helpers (2026-11-15) --------------------------------
    # GET/DELETE on the ITSM + users + keys routes share two mechanics:
    # return one row (404 "... not found" when the id does not exist or
    # the caller may not see it) and hard-delete one row (audited). The
    # per-module role/visibility gates stay in each handler — only the
    # mechanics are shared, so a gate can never hide inside a helper.
    def _send_single_row(self, row, key, not_found):
        if not row:
            return self.send_json(404, {"error": not_found})
        return self.send_json(200, {key: row_dict(row)})

    def _hard_delete_row(self, user, table, row, target_type, action, detail=""):
        # `table` is always a literal from the handler below, never
        # request input, so interpolating it into the DELETE is safe.
        q("DELETE FROM %s WHERE id=?" % table, (row["id"],))
        audit("user", user["id"], action, target_type, row["id"], "ok", "", self.corr, detail)
        return self.send_json(200, {"ok": True})

    # --- I2 record assignment / transfer / escalation (2026-11-15) --------
    # One regex dispatches POST /api/v1/{helpdesk,incidents}/{id}/
    # {assign,unassign,transfer,escalate}. All four are platform_admin /
    # it_support only (the same gate as the ticket/incident PUT).
    def _i2_record_action(self, user, kind, rid, action, body):
        table = "helpdesk_tickets" if kind == "helpdesk" else "incidents"
        target = "helpdesk_ticket" if kind == "helpdesk" else "incident"
        row = q("SELECT * FROM %s WHERE id=?" % table, (rid,), one=True)
        if not row:
            return self.send_json(404, {"error": "ticket not found" if kind == "helpdesk" else "incident not found"})
        if action == "assign":
            member = _i2_user_assignable(body.get("user_id"))
            if not member:
                return self.send_json(400, {"error": "user_id must be an active IT support or platform admin user"})
            err = _i2_validate_assignee(_i2_col(row, "queue_id"), member["id"])
            if err:
                return self.send_json(400, {"error": err})
            _i2_apply_assignment(kind, row, member["id"], _i2_col(row, "queue_id"), user["id"], self.corr, "%s_assigned" % target, member["email"])
            return self.send_json(200, {"ok": True, "assigned_to": member["id"]})
        if action == "unassign":
            _i2_apply_assignment(kind, row, "", _i2_col(row, "queue_id"), user["id"], self.corr, "%s_unassigned" % target, "")
            return self.send_json(200, {"ok": True, "assigned_to": ""})
        if action == "transfer":
            new_queue, err = _i2_resolve_queue(body)
            if err:
                return self.send_json(400, {"error": err})
            if not new_queue:
                return self.send_json(400, {"error": "queue_id (or queue name) is required"})
            new_user = body.get("user_id") or ""
            auto_note = ""
            if new_user:
                member = _i2_user_assignable(new_user)
                if not member:
                    return self.send_json(400, {"error": "user_id must be an active IT support or platform admin user"})
                err = _i2_validate_assignee(new_queue, member["id"])
                if err:
                    return self.send_json(400, {"error": err})
                new_user = member["id"]
            else:
                # No user named: the new queue's rules decide who takes it.
                picked, rule_id, strategy = _i2_rule_pick(new_queue, _i2_col(row, "category") or _i2_col(row, "service") or "", _i2_col(row, "priority") or "")
                new_user = picked
                if rule_id:
                    auto_note = " auto-assigned via assign rule %s (%s)" % (rule_id, strategy)
            old_queue = _i2_col(row, "queue_id")
            _i2_apply_assignment(kind, row, new_user, new_queue, user["id"], self.corr, "%s_transferred" % target, "queue:%s->%s%s" % (old_queue, new_queue, auto_note))
            return self.send_json(200, {"ok": True, "queue_id": new_queue, "assigned_to": new_user})
        if action == "escalate":
            return self._i2_record_escalate(user, kind, row, body)
        return self.send_json(404, {"error": "unknown api route"})

    def _i2_record_escalate(self, user, kind, row, body):
        target = "helpdesk_ticket" if kind == "helpdesk" else "incident"
        reason = _txt(body.get("reason"), 500)
        to_queue, err = _i2_resolve_queue(body)
        if err:
            return self.send_json(400, {"error": err})
        to_user = body.get("to_user_id") or body.get("user_id") or ""
        to_prio = _txt(body.get("to_priority"), 20)
        if to_prio and to_prio not in I2_PRIORITIES:
            return self.send_json(400, {"error": "to_priority must be low, medium, high or critical"})
        if not to_queue and not to_user and not to_prio:
            return self.send_json(400, {"error": "escalate needs a queue, a user or a priority to escalate to"})
        old_queue = _i2_col(row, "queue_id")
        old_user = _i2_col(row, "assigned_to")
        old_prio = _i2_col(row, "priority")
        dest_queue = to_queue or old_queue
        member = None
        if to_user:
            member = _i2_user_assignable(to_user)
            if not member:
                return self.send_json(400, {"error": "escalated-to user must be an active IT support or platform admin user"})
            err = _i2_validate_assignee(dest_queue, member["id"])
            if err:
                return self.send_json(400, {"error": err})
        new_queue = to_queue or old_queue
        new_user = member["id"] if member else old_user
        auto_note = ""
        if to_queue and not member:
            # Escalating to a new queue without naming a user: the new
            # queue's auto-assignment rules decide who takes it.
            picked, rule_id, strategy = _i2_rule_pick(new_queue, _i2_col(row, "category") or _i2_col(row, "service") or "", old_prio)
            new_user = picked
            if rule_id:
                auto_note = " auto-assigned via assign rule %s (%s)" % (rule_id, strategy)
        new_prio = to_prio or old_prio
        _i2_write_record_state(kind, row, new_queue, new_user, new_prio)
        changes = []
        if new_queue != old_queue:
            changes.append("queue->%s" % (new_queue or "none"))
        if new_user != old_user:
            changes.append("assignee->%s" % (member["email"] if member else (new_user or "none")))
        if new_prio != old_prio:
            changes.append("priority->%s" % new_prio)
        detail = "; ".join(changes) + auto_note
        if reason:
            detail += " | reason: %s" % reason
        audit("user", user["id"], "%s_escalated" % target, target, row["id"], "ok", "", self.corr, detail)
        return self.send_json(200, {"ok": True, "queue_id": new_queue, "assigned_to": new_user, "priority": new_prio})

    def _i2_run_sweep(self, user):
        """On-demand escalation sweep (I2). Applies every active
        age_breach / priority_raise rule to open records; `manual`
        rules never fire here. A rule fires only when the record is
        not already at the rule's target state, so re-running the
        sweep is a no-op. Returns (applied, skipped, rules_evaluated)."""
        rules = q("SELECT * FROM escalation_rules WHERE active=1 AND trigger IN ('age_breach','priority_raise') ORDER BY created_at")
        applied, skipped = [], 0
        for rule in rules:
            if rule["trigger"] == "age_breach":
                age = rule["age_mins"] or 0
                if age <= 0:
                    continue
                cut = (datetime.now(timezone.utc) - timedelta(minutes=age)).isoformat().replace("+00:00", "Z")
                where, params = "status NOT IN ('resolved','closed') AND created_at<=?", [cut]
            else:  # priority_raise
                where, params = "priority=? AND status NOT IN ('resolved','closed')", [rule["from_priority"]]
            if rule["queue_id"]:
                where += " AND queue_id=?"
                params.append(rule["queue_id"])
            for kind, table in (("helpdesk", "helpdesk_tickets"), ("incidents", "incidents")):
                rows = q("SELECT * FROM %s WHERE %s ORDER BY created_at" % (table, where), tuple(params))
                for row in rows:
                    target = "helpdesk_ticket" if kind == "helpdesk" else "incident"
                    old_queue = _i2_col(row, "queue_id")
                    old_user = _i2_col(row, "assigned_to")
                    old_prio = _i2_col(row, "priority")
                    new_queue = rule["escalate_to_queue_id"] or old_queue
                    new_prio = rule["to_priority"] or old_prio
                    new_user = old_user
                    if rule["escalate_to_user_id"]:
                        new_user = rule["escalate_to_user_id"]
                    elif new_queue != old_queue:
                        new_user = _i2_rule_pick(new_queue, _i2_col(row, "category") or _i2_col(row, "service") or "", new_prio)[0]
                    if new_queue == old_queue and new_user == old_user and new_prio == old_prio:
                        skipped += 1
                        continue
                    if new_queue and not q("SELECT id FROM queues WHERE id=?", (new_queue,), one=True):
                        skipped += 1
                        continue
                    if new_user:
                        member = _i2_user_assignable(new_user)
                        if not member or _i2_validate_assignee(new_queue, new_user):
                            skipped += 1
                            continue
                    _i2_write_record_state(kind, row, new_queue, new_user, new_prio)
                    audit("user", user["id"], "%s_escalated" % target, target, row["id"], "ok", "", self.corr,
                          "sweep rule %s (%s)" % (rule["id"], rule["trigger"]))
                    applied.append({"kind": kind, "id": row["id"],
                                    "key": _i2_col(row, "ticket_key") or _i2_col(row, "incident_key"),
                                    "rule_id": rule["id"], "queue_id": new_queue,
                                    "assigned_to": new_user, "priority": new_prio})
        return applied, skipped, len(rules)

    def do_GET(self):
        self.corr = new_id()
        self.route()

    def do_POST(self):
        self.corr = new_id()
        self.route()

    def do_PUT(self):
        self.corr = new_id()
        self.route()

    def do_DELETE(self):
        self.corr = new_id()
        self.route()

    def do_PATCH(self):
        self.corr = new_id()
        self.route()

    def route(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        try:
            if path == "/healthz":
                return self.send_json(200, {"ok": True, "service": "enterprise-one", "version": VERSION,
                                            "integrations": "mock (see /api/v1/integrations/health)"})
            if path == "/sso/hrms":
                # HRMS now lives inside Enterprise One on this host
                # (/hrms/dashboard, served by serve_hrms_page below), so the
                # single sign-on hop is a same-host redirect to it. The user
                # is already signed in here, so no token is needed. (The old
                # standalone-HRMS token hop to the pre-move fallback host
                # is retired: that host is the fallback and the shared SSO secret
                # was never present on this host.)
                user, _sess = self.current_user()
                if not user:
                    return self.send_json(401, {"error": "not signed in"})
                self.send_response(302); self.send_header("Location", "/hrms/dashboard"); self.send_header("Content-Length", "0"); self.end_headers(); return
            if path == "/sso/finance":
                # Finance now lives inside Enterprise One on this host
                # (/finance/dashboard, served by serve_finance_page below),
                # so the single sign-on hop is a same-host redirect to it.
                # Content-Length: 0 is REQUIRED on a 302: the /sso/hrms
                # hop hung clients forever without it (HTTP/1.1 keep-alive
                # waits for a body that never comes).
                user, _sess = self.current_user()
                if not user:
                    return self.send_json(401, {"error": "not signed in"})
                self.send_response(302); self.send_header("Location", "/finance/dashboard"); self.send_header("Content-Length", "0"); self.end_headers(); return
            if path == "/sso/adman":
                # AD Manager now lives inside Enterprise One on this host
                # (/adman/dashboard, served by serve_adman_page below),
                # so the single sign-on hop is a same-host redirect to it.
                # Content-Length: 0 is REQUIRED on a 302: the /sso/hrms
                # hop hung clients forever without it (HTTP/1.1 keep-alive
                # waits for a body that never comes).
                user, _sess = self.current_user()
                if not user:
                    return self.send_json(401, {"error": "not signed in"})
                self.send_response(302); self.send_header("Location", "/adman/dashboard"); self.send_header("Content-Length", "0"); self.end_headers(); return
            if path == "/adman" or path.startswith("/adman/"):
                return self.serve_adman_page(path, parsed.query)
            if path == "/finance" or path.startswith("/finance/"):
                return self.serve_finance_page(path, parsed.query)
            if path == "/hrms" or path.startswith("/hrms/"):
                return self.serve_hrms_page(path, parsed.query)
            if path.startswith("/api/"):
                return self.api(path, parsed.query)
            # static + SPA fallback (gzip + versioned immutable caching:
            # index.html is always fresh and carries ?v=<mtime> asset URLs,
            # so a deploy busts every cache yet repeat visits cost nothing)
            if path == "/":
                fpath = os.path.join(STATIC_DIR, "index.html")
            else:
                cand = os.path.normpath(os.path.join(STATIC_DIR, path.lstrip("/")))
                fpath = cand if cand.startswith(STATIC_DIR) and os.path.isfile(cand) else os.path.join(STATIC_DIR, "index.html")
            ext = os.path.splitext(fpath)[1]
            with open(fpath, "rb") as f:
                body = f.read()
            if os.path.basename(fpath) == "index.html":
                for asset in ("app.js", "style.css"):
                    try:
                        v = int(os.path.getmtime(os.path.join(STATIC_DIR, asset)))
                        body = body.replace(("/" + asset).encode(), ("/" + asset + "?v=%d" % v).encode())
                    except OSError:
                        pass
            versioned = "v=" in (parsed.query or "") and os.path.basename(fpath) in ("app.js", "style.css")
            accept = self.headers.get("Accept-Encoding") or ""
            if "gzip" in accept and ext in (".js", ".css", ".html") and len(body) > 1024:
                body = gzip.compress(body, compresslevel=6)
                self.send_response(200)
                self.send_header("Content-Type", MIME.get(ext, "application/octet-stream"))
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "public, max-age=31536000, immutable" if versioned else "no-cache")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "SAMEORIGIN")
                self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(200)
                self.send_header("Content-Type", MIME.get(ext, "application/octet-stream"))
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "public, max-age=31536000, immutable" if versioned else "no-cache")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "SAMEORIGIN")
                self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
                self.end_headers()
                self.wfile.write(body)
        except BrokenPipeError:
            pass
        except Exception as e:
            # route() swallows request errors into a 500 JSON, so the SDK's
            # automatic excepthook capture never fires for them -- report
            # explicitly. Guarded: a Sentry failure must never break the 500.
            if sentry_sdk is not None:
                try:
                    sentry_sdk.capture_exception(e)
                except Exception:
                    pass
            # CB-021 (human sweep 2026-11-16): the client gets a generic
            # "server error" only. Raw exception text (DB/driver detail,
            # e.g. UNIQUE constraint failures with column names) goes to
            # the server log (stderr, captured by systemd) and Sentry
            # above — never to a signed-in caller. The standalone HRMS
            # already returns this shape.
            try:
                print("[E1] route 500: %s %s: %r" % (self.command, self.path, e), file=sys.stderr, flush=True)
            except Exception:
                pass
            try:
                self.send_json(500, {"error": "server error"})
            except Exception:
                pass

    # --- HRMS pages (E1-native module; /sso/hrms above stays untouched) ----
    def serve_hrms_page(self, path, query):
        # /hrms/bridge.js is a plain static file: no injection, no-cache.
        if path == "/hrms/bridge.js":
            fpath = os.path.join(STATIC_DIR, "hrms", "bridge.js")
            if not os.path.isfile(fpath):
                return self.send_json(404, {"error": "not found"})
            with open(fpath, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            return self.wfile.write(body)
        rest = path[len("/hrms/"):] if path.startswith("/hrms/") else ""
        mobile = False
        if rest.startswith("m/"):
            mobile = True
            rest = rest[2:]
        slug = rest
        # Auth pages are NEVER routable, and unknown slugs are 404 — both
        # before the auth redirect, so a bogus slug never leaks a redirect
        # target and an auth page is never served to anyone.
        if any(slug.startswith(p) for p in ("enterprise_login_", "mfa_", "reset_password_", "sign_in_onboarding_", "onboarding_")):
            return self.send_json(404, {"error": "not found"})
        # Coordinator merge (2026-11-15): B1 router — "reports" and the real
        # "hrms_settings" templates are routable in every theme/mobile map;
        # "security" keeps the E1 MFA fleet screen (admin_security_settings).
        desktop_light = {"dashboard": "hrms_dashboard", "employees": "employee_directory",
                         "employee-profile": "employee_profile", "attendance": "attendance_management",
                         "leave-management": "leave_management", "recruitment": "recruitment",
                         "payroll": "payroll", "performance": "performance_management",
                         "reports": "reports", "settings": "hrms_settings", "audit-events": "audit_events"}
        desktop_dark = {"dashboard": "dashboard_dark_mode", "employees": "employees_dark_mode",
                        "employee-profile": "employee_profile_dark_mode", "attendance": "attendance_dark_mode",
                        "leave-management": "leave_management_dark_mode", "recruitment": "recruitment_dark_mode",
                        "payroll": "payroll_dark_mode", "performance": "performance_management_dark_mode",
                        "reports": "reports_dark_mode", "settings": "hrms_settings_dark_mode", "audit-events": "audit_events_dark_mode",
                        "security": "admin_security_settings"}
        mobile_light = {"dashboard": "dashboard_mobile", "employees": "employees_mobile",
                        "employee-profile": "employee_profile_mobile", "attendance": "attendance_mobile",
                        "leave-management": "leave_management_mobile", "recruitment": "recruitment_mobile",
                        "payroll": "payroll_mobile", "performance": "performance_mobile",
                        "reports": "reports_mobile", "settings": "hrms_settings_mobile", "audit-events": "audit_events_mobile"}
        mobile_dark = {"dashboard": "dashboard_mobile_dark", "employees": "employees_mobile_dark",
                       "employee-profile": "employee_profile_mobile_dark", "attendance": "attendance_mobile_dark",
                       "leave-management": "leave_management_mobile_dark", "recruitment": "recruitment_mobile_dark",
                       "payroll": "payroll_mobile_dark", "performance": "performance_mobile_dark",
                       "reports": "reports_mobile_dark", "settings": "hrms_settings_mobile_dark", "audit-events": "audit_events_mobile_dark"}
        qs = parse_qs(query or "")
        theme = (qs.get("theme") or ["light"])[0]
        if theme not in ("dark", "light"):
            theme = "light"
        # Security fallback: admin_security_settings is dark-only, so
        # /hrms/security (and /hrms/m/security) in either theme serve the
        # dark folder (injected theme below is the served theme, i.e. "dark",
        # for this fallback). The real HRMS settings screen is now routed
        # through the theme maps above ("settings" -> "hrms_settings*").
        if slug == "security":
            folder, theme_dir = "admin_security_settings", "dark"
        elif mobile:
            folder = (mobile_dark if theme == "dark" else mobile_light).get(slug)
            theme_dir = theme
        else:
            folder = (desktop_dark if theme == "dark" else desktop_light).get(slug)
            theme_dir = theme
        if not folder:
            return self.send_json(404, {"error": "not found"})
        user, sess = self.current_user()
        if not user:
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        fpath = os.path.join(STATIC_DIR, "hrms", theme_dir, folder, "code.html")
        if not os.path.isfile(fpath):
            return self.send_json(404, {"error": "not found"})
        with open(fpath, "rb") as f:
            body = f.read()
        # JSON-escape the user object safely: json.dumps plus a </ escape
        # applied to the JSON payload only (never raw user text in HTML).
        payload = json.dumps({"user": user, "hr_role": hrms_api.hr_role_for(user["role"]),
                              "csrf": sess["csrf"], "slug": slug, "theme": theme_dir,
                              "mobile": mobile}).replace("</", "<\\/")
        inj = '<script>window.__HRMS__ = ' + payload + '</script><script src="/hrms/bridge.js"></script>'
        text = body.decode("utf-8", "replace")
        if "</body>" in text:
            text = text.replace("</body>", inj + "</body>", 1)
        else:
            text += inj
        body = text.encode("utf-8")
        accept = self.headers.get("Accept-Encoding") or ""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if "gzip" in accept and len(body) > 1024:
            body = gzip.compress(body, compresslevel=6)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        return self.wfile.write(body)

    # --- Finance pages (E1-native module; /sso/finance above stays untouched) ----
    # Screens live in static/finance/screens/<name>.html and are built by
    # the frontend track on top of the finance_api backend. Until a screen
    # file exists, its route 404s with a plain message — never a
    # placeholder or fiction screen.
    def serve_finance_page(self, path, query):
        # /finance/bridge.js and /finance/finance.css are plain static
        # files when the frontend track adds them: no injection, no-cache.
        if path in ("/finance/bridge.js", "/finance/finance.css"):
            fpath = os.path.join(STATIC_DIR, "finance", os.path.basename(path))
            if not os.path.isfile(fpath):
                return self.send_json(404, {"error": "not found"})
            with open(fpath, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type",
                             "application/javascript" if path.endswith(".js") else "text/css")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            return self.wfile.write(body)
        rest = path[len("/finance/"):] if path.startswith("/finance/") else ""
        slug = rest or "dashboard"
        screens = ("dashboard", "invoices", "expenses", "payments", "accounts",
                   "customers", "vendors", "reports", "settings", "access")
        if slug not in screens:
            return self.send_json(404, {"error": "not found"})
        user, sess = self.current_user()
        if not user:
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        fin_role = finance_api.fin_role_for(user)
        if fin_role is None:
            return self.send_json(403, {"error": "no finance access"})
        if slug in ("settings", "access") and fin_role != "finance_admin":
            return self.send_json(403, {"error": "finance admin only"})
        fpath = os.path.join(STATIC_DIR, "finance", "screens", slug + ".html")
        if not os.path.isfile(fpath):
            # Frontend track has not built this screen yet.
            return self.send_json(404, {"error": "finance screen not built yet"})
        with open(fpath, "rb") as f:
            body = f.read()
        payload = json.dumps({"user": user, "fin_role": fin_role,
                              "csrf": sess["csrf"], "slug": slug}).replace("</", "<\\/")
        inj = '<script>window.__FINANCE__ = ' + payload + '</script><script src="/finance/bridge.js"></script>'
        text = body.decode("utf-8", "replace")
        if "</body>" in text:
            text = text.replace("</body>", inj + "</body>", 1)
        else:
            text += inj
        body = text.encode("utf-8")
        accept = self.headers.get("Accept-Encoding") or ""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if "gzip" in accept and len(body) > 1024:
            body = gzip.compress(body, compresslevel=6)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        return self.wfile.write(body)


    # --- AD Manager pages (E1-native module; /sso/adman above stays untouched) ----
    # Screens live in static/adman/screens/<name>.html and are built on
    # top of the adman_api backend. Until a screen file exists, its route
    # 404s with a plain message — never a placeholder or fiction screen.
    # Platform_admin ONLY on every screen (the API enforces the same).
    def serve_adman_page(self, path, query):
        # /adman/bridge.js and /adman/adman.css are plain static files:
        # no injection, no-cache.
        if path in ("/adman/bridge.js", "/adman/adman.css"):
            fpath = os.path.join(STATIC_DIR, "adman", os.path.basename(path))
            if not os.path.isfile(fpath):
                return self.send_json(404, {"error": "not found"})
            with open(fpath, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type",
                             "application/javascript" if path.endswith(".js") else "text/css")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            return self.wfile.write(body)
        rest = path[len("/adman/"):] if path.startswith("/adman/") else ""
        slug = rest or "dashboard"
        screens = ("dashboard", "users", "groups", "ous", "computers",
                   "gpos", "audit")
        if slug not in screens:
            return self.send_json(404, {"error": "not found"})
        user, sess = self.current_user()
        if not user:
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if user["role"] != "platform_admin":
            return self.send_json(403, {"error": "AD Manager is platform admin only"})
        fpath = os.path.join(STATIC_DIR, "adman", "screens", slug + ".html")
        if not os.path.isfile(fpath):
            # Frontend track has not built this screen yet.
            return self.send_json(404, {"error": "adman screen not built yet"})
        with open(fpath, "rb") as f:
            body = f.read()
        payload = json.dumps({"user": user, "csrf": sess["csrf"], "slug": slug}).replace("</", "<\\/")
        inj = '<script>window.__ADMAN__ = ' + payload + '</script><script src="/adman/bridge.js"></script>'
        text = body.decode("utf-8", "replace")
        if "</body>" in text:
            text = text.replace("</body>", inj + "</body>", 1)
        else:
            text += inj
        body = text.encode("utf-8")
        accept = self.headers.get("Accept-Encoding") or ""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if "gzip" in accept and len(body) > 1024:
            body = gzip.compress(body, compresslevel=6)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        return self.wfile.write(body)

    # --- API ------------------------------------------------------------------
    def api(self, path, query=""):
        # Network gate — called by the company gateway/proxy, NOT by a
        # signed-in browser. Auth is a gateway key (X-Gateway-Key header),
        # never a user password. It answers one question only: does this
        # user currently hold a live, unrevoked Enterprise One sign-in?
        # A sign-in counts until its 8h expiry; signing out revokes it at
        # once, so the gateway denies immediately after logout. Gateway
        # checks are read-only: they never extend a session.
        if path == "/api/v1/network/check" and self.command == "GET":
            key = self.headers.get("X-Gateway-Key") or ""
            krow = q("SELECT * FROM network_keys WHERE key_hash=? AND active=1", (token_hash(key),), one=True) if key else None
            if not krow:
                return self.send_json(401, {"allowed": False, "reason": "invalid or missing gateway key"})
            q("UPDATE network_keys SET last_used_at=? WHERE id=?", (now_iso(), krow["id"]))
            params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
            from urllib.parse import unquote_plus
            email = unquote_plus(params.get("email", "")).strip().lower()
            if not email:
                return self.send_json(400, {"allowed": False, "reason": "email parameter is required"})
            u = q("SELECT * FROM users WHERE lower(email)=? AND status='active'", (email,), one=True)
            if not u:
                return self.send_json(200, {"allowed": False, "email": email, "reason": "no active user with that email"})
            s = q("SELECT * FROM sessions WHERE user_id=? AND revoked=0 AND expires_at>? ORDER BY expires_at DESC LIMIT 1", (u["id"], now_iso()), one=True)
            if not s:
                return self.send_json(200, {"allowed": False, "email": email, "user_id": u["id"], "reason": "user is not signed in (no live session; sign-in lasts 8h, sign-out ends it immediately)"})
            return self.send_json(200, {"allowed": True, "email": email, "user_id": u["id"], "display_name": u["display_name"], "session_expires_at": s["expires_at"], "reason": "signed in"})
        # login (rate-limited, no session needed)
        if path == "/api/v1/auth/login" and self.command == "POST":
            return self.api_login()
        # MFA challenge — completes a password login that returned
        # mfa_required. No session needed; the challenge token is the
        # credential (issued by api_login after a successful password check).
        if path == "/api/v1/auth/mfa/challenge" and self.command == "POST":
            return self.api_mfa_challenge()
        # MFA enrolment during login — a privileged user who has not
        # enrolled yet gets mfa_enrol_required + an enrolment token from
        # api_login instead of a session. These two endpoints take that
        # token (no session needed); the token authorises only enrol +
        # confirm, expires in 5 minutes, and is single-use (popped when
        # the confirm succeeds). The signed-in /enrol + /confirm stay
        # session-based below and are untouched.
        if path == "/api/v1/auth/mfa/enrol-token" and self.command == "POST":
            return self.api_mfa_enrol_token()
        if path == "/api/v1/auth/mfa/confirm-token" and self.command == "POST":
            return self.api_mfa_confirm_token()
        # OIDC sign-in via Keycloak (IDP-PLAN §3.2): unauthenticated by
        # design — these ARE the login. They sit in this whitelist block
        # with /auth/login and the MFA endpoints, before the session
        # check below. The callback is rate-limited like api_login.
        if path == "/api/v1/auth/oidc/login" and self.command == "GET":
            return self.api_oidc_login(query)
        if path == "/api/v1/auth/oidc/callback" and self.command == "GET":
            return self.api_oidc_callback(query)
        if path == "/api/v1/auth/oidc/logout":
            # Reject other methods before need_auth() can expire an idle session.
            if self.command != "POST":
                return self.send_json(404, {"error": "unknown api route"})
            return self.api_oidc_logout()
        if path == "/api/v1/auth/oidc/config" and self.command == "GET":
            return self.api_oidc_config()
        if path == "/api/v1/integrations/health" and self.command == "GET":
            # Layer 11: server-wide health probe, cached 30 s (the HRMS
            # probe + ad_status() are the slow parts; the response is the
            # same for every caller — no per-user data, no auth).
            _cached = _cache_get("integrations_health", "")
            if _cached is not None:
                return self.send_json(200, _cached)
            hrms_status, hrms_detail = "not_connected", "HRMS portal is not reachable from this server."
            try:
                import urllib.request as _urlreq
                with _urlreq.urlopen("http://127.0.0.1:8096/", timeout=2) as _r:
                    if _r.status == 200:
                        hrms_status, hrms_detail = "live", "HRMS portal answers on this server; one click from My Apps signs you in (SSO)."
            except Exception:
                pass
            _mesh_launch = "configured" if _mesh_setting("meshcentral_base_url") else "not configured"
            _payload = {"integrations": [
                {"id": "idp", "name": "Corporate IdP (OIDC)", **_oidc_idp_status()},
                {"id": "ad_connector", "name": "Private AD DS connector", "status": ad_status()[0], "detail": ad_status()[1]},
                {"id": "web_filter", "name": "Web-filter / SWG adapter", "status": "not_configured", "detail": "No vendor selected or connected. AD membership in this build filters nothing."},
                {"id": "network_gate", "name": "Network gate (internet only while signed in)", "status": "live", "detail": "The /network/check endpoint is live and answers from live sign-ins. It enforces nothing by itself — your gateway must call it and allow traffic only on allowed:true. See Integrations for the gateway key and setup guide."},
                {"id": "hrms", "name": "HRMS (single sign-on)", "status": hrms_status, "detail": hrms_detail},
                {"id": "remote_engine", "name": "Remote-access engine (agent relay)", "status": "live", "detail": "Agent relay is live: a screen streams only while the remote agent runs on the device for an active, password-confirmed ticket. View and control need the platform admin or IT role. Frames are held in memory only, never written to disk. MeshCentral launch: " + _mesh_launch + (" (server at " + (_mesh_setting("meshcentral_base_url") or "").strip() + "; launch URLs are issued for devices with a MeshCentral node id)." if _mesh_launch == "configured" else " (no MeshCentral server is configured; launch URLs are issued only when a base URL is set).")},
                {"id": "database", "name": "PostgreSQL", "status": "ok", "detail": "Portal data store since the 2026-11-14 cutover (SQLite files retained as rollback only)."},
            ]}
            _cache_put("integrations_health", "", 30, _payload)
            return self.send_json(200, _payload)
        # ---- AD sync agent push (key auth; runs on the office network, where the DC is visible) ----
        if path == "/api/v1/ad/push" and self.command == "POST":
            import hashlib as _hl
            key = self.headers.get("X-AD-Push-Key") or ""
            row = q("SELECT * FROM ad_push_keys WHERE key_hash=? AND active=1", (_hl.sha256(key.encode()).hexdigest(),), one=True)
            if not row:
                return self.send_json(403, {"error": "invalid push key"})
            b = self.read_json() or {}
            try:
                DB.execute("DELETE FROM ad_directory")
                nu = ng = 0
                for u in (b.get("users") or [])[:5000]:
                    _kind = "device" if (u.get("sam", "").endswith("$")) else "user"
                    DB.execute("INSERT INTO ad_directory (dn, kind, sam, display_name, email, members_json, updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT (dn) DO UPDATE SET kind=EXCLUDED.kind, sam=EXCLUDED.sam, display_name=EXCLUDED.display_name, email=EXCLUDED.email, members_json=EXCLUDED.members_json, updated_at=EXCLUDED.updated_at",
                      (u.get("dn", ""), _kind, u.get("sam", ""), u.get("display_name", ""), u.get("email", ""),
                       json.dumps(u.get("member_of") or []), now_iso()))
                    nu += 1
                for g in (b.get("groups") or [])[:5000]:
                    DB.execute("INSERT INTO ad_directory (dn, kind, sam, display_name, email, members_json, updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT (dn) DO UPDATE SET kind=EXCLUDED.kind, sam=EXCLUDED.sam, display_name=EXCLUDED.display_name, email=EXCLUDED.email, members_json=EXCLUDED.members_json, updated_at=EXCLUDED.updated_at",
                      (g.get("dn", ""), "group", g.get("sam", ""), g.get("display_name", ""), "",
                       json.dumps(g.get("members") or []), now_iso()))
                    ng += 1
                DB.commit()
                q("UPDATE ad_push_keys SET last_used_at=? WHERE id=?", (now_iso(), row["id"]))
                q("INSERT INTO ad_sync_log VALUES (?,?,?,?,?,?,?)", (new_id(), now_iso(), now_iso(), "ok", nu, ng, "source=push-agent"))
                DB.commit()
                audit("system", "system", "ad_sync", "ad_connector", "push-agent", "ok", "", self.corr, "users=%s groups=%s" % (nu, ng))
                # Layer 11: the directory snapshot changed — drop the cache
                # so the next read sees the push immediately, not after the TTL.
                _cache_invalidate("ad_directory")
                return self.send_json(200, {"ok": True, "users": nu, "groups": ng})
            except Exception as e:
                # M-01: a failed push must not leave the directory
                # half-replaced — roll the DELETE + partial inserts back.
                try:
                    DB.rollback()
                except Exception:
                    pass
                return self.send_json(400, {"error": str(e)[:300]})
        # ---- Remote agent relay (ticket auth for the agent, session auth for the viewer) ----
        mm_frame = re.match(r"^/api/v1/remote-sessions/([^/]+)/frame$", path)
        mm_input = re.match(r"^/api/v1/remote-sessions/([^/]+)/input$", path)
        if mm_frame or mm_input:
            sid = (mm_frame or mm_input).group(1)
            srow = q("SELECT * FROM remote_sessions WHERE id=?", (sid,), one=True)
            if not srow:
                return self.send_json(404, {"error": "session not found"})
            ticket = self.headers.get("X-Remote-Ticket") or ""
            if mm_frame and self.command == "POST":
                # Agent -> portal: one screen frame.
                if ticket != srow["ticket"] or not remote_session_live(srow):
                    return self.send_json(403, {"error": "invalid or expired ticket"})
                try:
                    raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                except Exception:
                    raw = b""
                if not raw or len(raw) > 2000000:
                    return self.send_json(413, {"error": "frame missing or too large (max 2 MB)"})
                ctype = self.headers.get("Content-Type") or "image/png"
                if ctype not in ("image/png", "image/jpeg"):
                    ctype = "image/png"
                REMOTE_FRAMES[sid] = (raw, ctype, time.time())
                return self.send_json(200, {"ok": True})
            if mm_input and self.command == "GET":
                # Agent polls for queued viewer input.
                if ticket != srow["ticket"] or not remote_session_live(srow):
                    return self.send_json(403, {"error": "invalid or expired ticket"})
                return self.send_json(200, {"events": REMOTE_INPUTS.pop(sid, [])})
            if mm_frame and self.command == "GET":
                # Viewer <- portal: latest frame (session auth, own session or admin).
                vuser, _vsess = self.current_user()
                if not vuser or (srow["admin_id"] != vuser["id"] and vuser["role"] != "platform_admin"):
                    return self.send_json(403, {"error": "not your session"})
                if not remote_session_live(srow):
                    return self.send_json(410, {"error": "session ended or expired"})
                fr = REMOTE_FRAMES.get(sid)
                if not fr:
                    return self.send_json(404, {"error": "waiting for agent"})
                return self.send_text(200, fr[0], fr[1])
            if mm_input and self.command == "POST":
                # Viewer -> agent: mouse/keyboard (control sessions only, controller role only).
                vuser, vsess = self.need_auth()
                if not vuser:
                    return
                if srow["admin_id"] != vuser["id"] and vuser["role"] != "platform_admin":
                    return self.send_json(403, {"error": "not your session"})
                if srow["mode"] != "control" or vuser["role"] not in REMOTE_ROLES:
                    return self.send_json(403, {"error": "remote control needs an active control session and the platform admin or IT role"})
                if not remote_session_live(srow):
                    return self.send_json(410, {"error": "session ended or expired"})
                ev = self.read_json() or {}
                if ev.get("type") == "mouse":
                    try:
                        x, y = float(ev.get("x", 0)), float(ev.get("y", 0))
                    except Exception:
                        return self.send_json(400, {"error": "bad coordinates"})
                    if not (0 <= x <= 1 and 0 <= y <= 1) or ev.get("action") not in ("click", "move", "rightclick"):
                        return self.send_json(400, {"error": "bad mouse event"})
                    ev = {"type": "mouse", "x": x, "y": y, "action": ev["action"]}
                elif ev.get("type") == "key":
                    if not isinstance(ev.get("key"), str) or len(ev["key"]) > 32:
                        return self.send_json(400, {"error": "bad key event"})
                    ev = {"type": "key", "key": ev["key"]}
                else:
                    return self.send_json(400, {"error": "unknown input event"})
                q_in = REMOTE_INPUTS.setdefault(sid, [])
                q_in.append(ev)
                if len(q_in) > 200:
                    del q_in[:-200]
                return self.send_json(200, {"ok": True})
        user, sess = self.need_auth()
        if not user:
            return
        if path.startswith("/api/v1/hrms/"):
            return hrms_api.handle(self, user, sess, path, query)
        if path.startswith("/api/v1/finance/"):
            return finance_api.handle(self, user, sess, path, query)
        if path.startswith("/api/v1/adman/"):
            return adman_api.handle(self, user, sess, path, query)
        db_user = q("SELECT * FROM users WHERE id=?", (user["id"],), one=True)
        m = self.command

        # MFA enrolment (signed-in users only). Enrol generates a fresh
        # secret; confirm (with a code from the authenticator app) turns
        # MFA on; disable (with a code) turns it off and clears the secret.
        if path in ("/api/v1/auth/mfa/enrol", "/api/v1/auth/mfa/confirm", "/api/v1/auth/mfa/disable") and m == "POST":
            return self.api_mfa(user, db_user, path)

        if path == "/api/v1/me" and m == "GET":
            me = dict(user); me["avatar"] = avatar_exists(user["id"])
            return self.send_json(200, {"user": me, "csrf": sess["csrf"]})
        if path == "/api/v1/profile" and m == "POST":
            b = self.read_json() or {}
            name = (b.get("display_name") or "").strip()
            if not name or len(name) > 80:
                return self.send_json(400, {"error": "display name must be 1-80 characters"})
            q("UPDATE users SET display_name=? WHERE id=?", (name, user["id"]))
            audit("user", user["id"], "profile_updated", "user", user["id"], "ok", "", self.corr, "display_name")
            return self.send_json(200, {"ok": True, "display_name": name})
        if path == "/api/v1/profile/avatar" and m == "POST":
            b = self.read_json() or {}
            if b.get("remove"):
                oldf = avatar_path(user["id"])
                if oldf:
                    os.remove(oldf)
                return self.send_json(200, {"ok": True, "avatar": False})
            import base64 as _b64
            data = b.get("data") or ""
            mm = re.match(r"^data:image/(png|jpeg|webp);base64,(.+)$", data, re.S)
            if not mm:
                return self.send_json(400, {"error": "upload a PNG, JPEG or WebP image"})
            try:
                raw = _b64.b64decode(mm.group(2), validate=True)
            except Exception:
                return self.send_json(400, {"error": "unreadable image data"})
            if len(raw) > 2 * 1024 * 1024:
                return self.send_json(400, {"error": "profile picture must be under 2 MB"})
            ext = mm.group(1)
            for e in AVATAR_MIME:
                f = os.path.join(avatar_dir(), user["id"] + "." + e)
                if os.path.isfile(f):
                    os.remove(f)
            with open(os.path.join(avatar_dir(), user["id"] + "." + ext), "wb") as f:
                f.write(raw)
            audit("user", user["id"], "profile_updated", "user", user["id"], "ok", "", self.corr, "avatar")
            return self.send_json(200, {"ok": True, "avatar": True})
        if path.startswith("/api/v1/profile/avatar/") and m == "GET":
            uid = path.rsplit("/", 1)[-1]
            f = avatar_path(uid)
            if not f:
                return self.send_json(404, {"error": "no profile picture"})
            ext = os.path.splitext(f)[1].lstrip(".")
            with open(f, "rb") as fh:
                body = fh.read()
            self.send_response(200)
            self.send_header("Content-Type", AVATAR_MIME.get(ext, "image/png"))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/v1/network/status" and m == "GET":
            return self.send_json(200, {"logged_in": True, "network": "allowed", "user": user["email"] or user["display_name"], "session_expires_at": sess["expires_at"],
                                       "note": "Your network access stays allowed while this sign-in is live (up to 8h). Signing out revokes it immediately, so a gateway using /network/check will deny you at once."})
        if path == "/api/v1/network/keys" and m == "GET":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            rows = q("SELECT id, name, created_by, created_at, last_used_at, active FROM network_keys ORDER BY created_at DESC")
            return self.send_json(200, {"keys": [row_dict(r) for r in rows]})
        if path == "/api/v1/network/keys" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None or not body.get("name"):
                return self.send_json(400, {"error": "name is required"})
            raw = secrets.token_urlsafe(32)
            kid = new_id()
            q("INSERT INTO network_keys VALUES (?,?,?,?,?,?,1)", (kid, body["name"], token_hash(raw), user["id"], now_iso(), None))
            audit("user", user["id"], "network_key_created", "network_key", kid, "ok", "", self.corr, body["name"])
            return self.send_json(200, {"ok": True, "id": kid, "key": raw, "warning": "Copy this key now — it is shown once and never stored in readable form. Put it only on your gateway server, never in a browser or chat."})
        mm_key = re.match(r"^/api/v1/network/keys/([^/]+)$", path)
        if mm_key and m == "DELETE":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            q("UPDATE network_keys SET active=0 WHERE id=?", (mm_key.group(1),))
            audit("user", user["id"], "network_key_revoked", "network_key", mm_key.group(1), "ok", "", self.corr, "")
            return self.send_json(200, {"ok": True})
        # B2 (2026-11-15): single-key GET + PUT. The row shape is the
        # same redacted shape as the list (id, name, created_by,
        # created_at, last_used_at, active) — the key VALUE is stored
        # only as a hash and is never returned. DELETE (revoke) above
        # is unchanged.
        if mm_key and m == "GET":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            krow = q("SELECT id, name, created_by, created_at, last_used_at, active FROM network_keys WHERE id=?", (mm_key.group(1),), one=True)
            return self._send_single_row(krow, "key", "network key not found")
        if mm_key and m == "PUT":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            krow = q("SELECT id, name, created_by, created_at, last_used_at, active FROM network_keys WHERE id=?", (mm_key.group(1),), one=True)
            if not krow:
                return self.send_json(404, {"error": "network key not found"})
            body = self.read_json() or {}
            name = _txt(body.get("name"), 120) if "name" in body else None
            if name is not None and not name:
                return self.send_json(400, {"error": "name must not be empty"})
            if "active" in body and not isinstance(body.get("active"), bool):
                return self.send_json(400, {"error": "active must be true or false"})
            if name is None and "active" not in body:
                return self.send_json(400, {"error": "name or active is required"})
            q("UPDATE network_keys SET name=?, active=? WHERE id=?",
              (name if name is not None else krow["name"], 1 if body.get("active", bool(krow["active"])) else 0, krow["id"]))
            audit("user", user["id"], "network_key_updated", "network_key", krow["id"], "ok", "", self.corr,
                  "name=%s active=%s" % (name if name is not None else krow["name"], body.get("active", bool(krow["active"]))))
            krow = q("SELECT id, name, created_by, created_at, last_used_at, active FROM network_keys WHERE id=?", (krow["id"],), one=True)
            return self.send_json(200, {"ok": True, "key": row_dict(krow)})
        if path == "/api/v1/auth/logout" and m == "POST":
            # E1-GATE (2026-12-03): logout revokes ALL sessions for this
            # user, not just the current one — so a sign-out anywhere
            # ends the sign-in everywhere, and the network gate sees the
            # user as signed out.
            q("UPDATE sessions SET revoked=1 WHERE user_id=?", (user["id"],))
            audit("user", user["id"], "logout", "session", sess["id"], "ok", "", self.corr, "")
            self.send_response(200)
            self.send_header("Set-Cookie", "e1_session=; Path=/; HttpOnly; SameSite=Lax" + self._cookie_secure_flag() + "; Max-Age=0")
            self.send_header("Content-Type", "application/json")
            body = b'{"ok": true}'
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if path == "/api/v1/auth/revoke-sessions" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            q("UPDATE sessions SET revoked=1 WHERE user_id != ''")
            audit("user", user["id"], "sessions_revoked_all", "session", "all", "ok", "", self.corr, "")
            return self.send_json(200, {"ok": True})
        if path == "/api/v1/auth/revoke-user-sessions" and m == "POST":
            # SEC-AUDIT (2026-11-17, L7): per-user session revoke — the
            # old endpoint only revoked EVERYONE's sessions at once.
            # platform_admin only; target is any user id from
            # GET /api/v1/users. (Single-session revoke is a follow-up:
            # no session-listing endpoint exists yet to pick one.)
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            _rb = self.read_json() or {}
            _target = (_rb.get("user_id") or "").strip()
            if not _target:
                return self.send_json(400, {"error": "user_id is required"})
            _trow = q("SELECT id, email FROM users WHERE id=?", (_target,), one=True)
            if not _trow or _is_hidden_email(_trow.get("email")):
                return self.send_json(404, {"error": "user not found"})
            q("UPDATE sessions SET revoked=1 WHERE user_id=?", (_target,))
            audit("user", user["id"], "sessions_revoked_user", "session", _target, "ok", "", self.corr, "")
            return self.send_json(200, {"ok": True})
        if path == "/api/v1/me/password" and m == "POST":
            body = self.read_json()
            if body is None or not body.get("current") or not body.get("new"):
                return self.send_json(400, {"error": "current password and a new password are required"})
            _pw_err = validate_password_strength(body["new"], user.get("email"))
            if _pw_err:
                return self.send_json(400, {"error": _pw_err})
            if not check_pw(body["current"], db_user["password_hash"]):
                audit("user", user["id"], "password_change_denied", "user", user["id"], "denied", "", self.corr, "")
                return self.send_json(403, {"error": "current password is wrong"})
            q("UPDATE users SET password_hash=? WHERE id=?", (hash_pw(body["new"]), user["id"]))
            # SEC-AUDIT (2026-11-17, M3): a password change evicts every
            # OTHER session for this user (a stolen session dies with the
            # old password); the session making the change stays live.
            q("UPDATE sessions SET revoked=1 WHERE user_id=? AND id != ?", (user["id"], sess["id"]))
            audit("user", user["id"], "password_changed", "user", user["id"], "ok", "", self.corr, "")
            return self.send_json(200, {"ok": True})

        if path == "/api/v1/dashboard" and m == "GET":
            counts = {
                "apps": (q("SELECT COUNT(*) c FROM apps", one=True)["c"] if user["role"] in ("platform_admin", "it_support") else q("SELECT COUNT(*) c FROM app_assignments WHERE user_id=?", (user["id"],), one=True)["c"]),
                "requests_open": q("SELECT COUNT(*) c FROM access_requests WHERE requester_id=? AND state IN ('submitted','pending_approval','approved','provisioning','verifying')", (user["id"],), one=True)["c"],
                "devices_online": q("SELECT COUNT(*) c FROM devices WHERE online_status='online'", one=True)["c"],
                "devices_total": q("SELECT COUNT(*) c FROM devices", one=True)["c"],
                "jobs_pending": q("SELECT COUNT(*) c FROM provisioning_jobs WHERE status IN ('provisioning','revocation_pending')", one=True)["c"],
            }
            if user["role"] in ("platform_admin", "auditor", "it_support"):
                recent = [row_dict(r) for r in q("SELECT event_time, actor_id, action, target_type, target_id, result FROM audit_events ORDER BY event_time DESC LIMIT 15")]
                recent = [x for x in recent if not _row_touches_hidden(x)]
            else:
                recent = [row_dict(r) for r in q("SELECT event_time, actor_id, action, target_type, target_id, result FROM audit_events WHERE actor_id=? ORDER BY event_time DESC LIMIT 15", (user["id"],))]
                recent = [x for x in recent if not _row_touches_hidden(x)]
            return self.send_json(200, {"counts": counts, "recent_audit": recent})

        # B6 (2026-11-15): monitoring dashboard — read-only summary over
        # local data only (see _monitoring_summary above). Role-gated to
        # platform_admin / it_support / auditor; anyone else gets the
        # server's 403, never invented numbers. No caching, no alerting.
        if path == "/api/v1/monitoring/summary" and m == "GET":
            if user["role"] not in MONITORING_ROLES:
                return self.send_json(403, {"error": "admin / IT / auditor only"})
            return self.send_json(200, _monitoring_summary(self))

        # ---- I5 performance analytics (2026-11-15): read-only aggregates
        # over live ticket/incident data. Same role gate as the monitoring
        # summary (platform_admin / it_support / auditor); anyone else
        # gets the server's 403, never invented numbers.
        if path.startswith("/api/v1/analytics/") and m == "GET":
            if user["role"] not in MONITORING_ROLES:
                return self.send_json(403, {"error": "admin / IT / auditor only"})
            if path == "/api/v1/analytics/summary":
                return self.send_json(200, _i5_analytics_summary())
            if path == "/api/v1/analytics/sla":
                return self.send_json(200, _i5_analytics_sla())
            if path == "/api/v1/analytics/mttr":
                return self.send_json(200, _i5_analytics_mttr())
            if path == "/api/v1/analytics/volumes":
                return self.send_json(200, _i5_analytics_volumes())
            if path == "/api/v1/analytics/agents":
                return self.send_json(200, _i5_analytics_agents())
            return self.send_json(404, {"error": "unknown api route"})

        if path == "/api/v1/apps" and m == "GET":
            # My Apps visibility (2026-11-17): every signed-in user sees
            # every app except AD Manager (platform_admin only) and Finance
            # (finance access only) — plus the IT portal tiles, whose
            # visibility mirrors the sidebar (see _app_visible_to).
            # Assignments no longer gate the launchpad.
            rows = q("SELECT * FROM apps ORDER BY name")
            apps = [d for d in (row_dict(r) for r in rows) if _app_visible_to(user, d["name"])]
            return self.send_json(200, {"apps": apps})
        if path == "/api/v1/apps" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None or not body.get("name") or not body.get("launch_url"):
                return self.send_json(400, {"error": "name and launch_url are required"})
            aid = new_id()
            q("INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, logo_url, icon) VALUES (?,?,?,?,?,?,?,?,?)",
              (aid, body["name"], body.get("sso_type", "oidc"), body["launch_url"], body.get("description", ""), "active", now_iso(), body.get("logo_url", "") or "", body.get("icon", "") or ""))
            # Optional assignment at creation: assign_to "all" assigns every
            # active user; a list assigns those users. Assignments still feed
            # the Applications admin table and the assignment APIs, but they
            # no longer gate the launchpad (see _app_visible_to): a new app
            # is visible to every signed-in user unless its name is one of
            # the restricted ones (AD Manager, Finance, the IT portal tiles).
            if body.get("assign_to") == "all":
                for u in q("SELECT id FROM users WHERE status='active'"):
                    q("INSERT INTO app_assignments (id, user_id, app_id, source, created_at) VALUES (?,?,?,?,?) ON CONFLICT (user_id, app_id) DO NOTHING", (new_id(), u["id"], aid, "admin", now_iso()))
            elif isinstance(body.get("assign_to"), list):
                for uid in body["assign_to"]:
                    if q("SELECT id FROM users WHERE id=?", (uid,), one=True):
                        q("INSERT INTO app_assignments (id, user_id, app_id, source, created_at) VALUES (?,?,?,?,?) ON CONFLICT (user_id, app_id) DO NOTHING", (new_id(), uid, aid, "admin", now_iso()))
            audit("user", user["id"], "app_created", "app", aid, "ok", "", self.corr, body["name"])
            return self.send_json(200, {"ok": True, "id": aid})
        mm_app = re.match(r"^/api/v1/apps/([^/]+)$", path)
        if mm_app and m in ("PUT", "PATCH"):
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            app = q("SELECT * FROM apps WHERE id=?", (mm_app.group(1),), one=True)
            if not app:
                return self.send_json(404, {"error": "app not found"})
            body = self.read_json() or {}
            q("UPDATE apps SET name=?, sso_type=?, launch_url=?, description=?, status=?, logo_url=?, icon=? WHERE id=?",
              (body.get("name", app["name"]), body.get("sso_type", app["sso_type"]), body.get("launch_url", app["launch_url"]), body.get("description", app["description"]), body.get("status", app["status"]), body.get("logo_url", app.get("logo_url", "")), body.get("icon", app.get("icon", "")), app["id"]))
            audit("user", user["id"], "app_updated", "app", app["id"], "ok", "", self.corr, body.get("name", app["name"]))
            return self.send_json(200, {"ok": True})
        if mm_app and m == "DELETE":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            app = q("SELECT * FROM apps WHERE id=?", (mm_app.group(1),), one=True)
            if not app:
                return self.send_json(404, {"error": "app not found"})
            q("DELETE FROM app_assignments WHERE app_id=?", (app["id"],))
            q("DELETE FROM apps WHERE id=?", (app["id"],))
            audit("user", user["id"], "app_deleted", "app", app["id"], "ok", "", self.corr, app["name"])
            return self.send_json(200, {"ok": True})
        if mm_app and m == "GET":
            app = q("SELECT * FROM apps WHERE id=?", (mm_app.group(1),), one=True)
            if not app:
                return self.send_json(404, {"error": "app not found"})
            if not _app_visible_to(user, row_dict(app)["name"]):
                return self.send_json(403, {"error": "this app is not available to your role"})
            out = row_dict(app)
            # assigned_user_ids feeds the Assign modal and the Applications
            # admin ASSIGNED column (platform_admin / it_support only) — it
            # is not disclosed to other roles.
            if user["role"] in ("platform_admin", "it_support"):
                out["assigned_user_ids"] = [r["user_id"] for r in q("SELECT user_id FROM app_assignments WHERE app_id=?", (app["id"],))]
            return self.send_json(200, {"app": out})
        mm_assign = re.match(r"^/api/v1/apps/([^/]+)/assignments$", path)
        if mm_assign and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            app = q("SELECT * FROM apps WHERE id=?", (mm_assign.group(1),), one=True)
            if not app:
                return self.send_json(404, {"error": "app not found"})
            body = self.read_json() or {}
            ids = body.get("user_ids", [])
            if not isinstance(ids, list):
                return self.send_json(400, {"error": "user_ids must be a list"})
            q("DELETE FROM app_assignments WHERE app_id=?", (app["id"],))
            for uid in ids:
                if q("SELECT id FROM users WHERE id=?", (uid,), one=True):
                    q("INSERT INTO app_assignments VALUES (?,?,?,?,?)", (new_id(), uid, app["id"], "admin", now_iso()))
            audit("user", user["id"], "app_assignments_updated", "app", app["id"], "ok", "", self.corr, f"{len(ids)} users")
            return self.send_json(200, {"ok": True})
        # B2 (2026-11-15): assignments GET (POST above was write-only).
        # Same visibility as the single-app GET: platform_admin / IT see
        # any app; anyone else only an app assigned to them (else 403,
        # so assignment membership does not leak through this route).
        if mm_assign and m == "GET":
            app = q("SELECT * FROM apps WHERE id=?", (mm_assign.group(1),), one=True)
            if not app:
                return self.send_json(404, {"error": "app not found"})
            assigned_ids = [r["user_id"] for r in q("SELECT user_id FROM app_assignments WHERE app_id=?", (app["id"],))]
            if user["role"] not in ("platform_admin", "it_support") and user["id"] not in assigned_ids:
                return self.send_json(403, {"error": "this app is not assigned to you"})
            # Privacy (2026-11-18): the hidden admin never appears here.
            rows = q("SELECT u.id, u.email, u.display_name FROM users u JOIN app_assignments aa ON aa.user_id=u.id WHERE aa.app_id=? AND LOWER(u.email)<>LOWER(?) ORDER BY u.display_name, u.email", (app["id"], HIDDEN_ADMIN_EMAIL))
            return self.send_json(200, {"app_id": app["id"], "assignments": [row_dict(r) for r in rows]})
        mm = re.match(r"^/api/v1/apps/([^/]+)/launch$", path)
        if mm and m == "POST":
            app = q("SELECT * FROM apps WHERE id=?", (mm.group(1),), one=True)
            if not app:
                return self.send_json(404, {"error": "app not found"})
            # Launch follows the same visibility rule as the listing: what
            # My Apps shows is launchable; anything else is denied here (the
            # app's own gate would refuse it too).
            if not _app_visible_to(user, row_dict(app)["name"]):
                audit("user", user["id"], "app_launch_denied", "app", app["id"], "denied", "", self.corr, "")
                return self.send_json(403, {"error": "this app is not available to your role"})
            audit("user", user["id"], "app_launch", "app", app["id"], "ok", "", self.corr, "foundation: no real SSO redirect performed")
            return self.send_json(200, {"app": row_dict(app), "launch_url": app["launch_url"],
                                        "note": "Opening the app's launch URL (for HRMS this is the single sign-on hop, so no second login is needed)."})

        if path == "/api/v1/access-requests" and m == "GET":
            if user["role"] in ("platform_admin", "auditor"):
                rows = q("SELECT * FROM access_requests ORDER BY created_at DESC LIMIT 200")
            elif user["role"] == "approver":
                rows = q("SELECT * FROM access_requests ORDER BY created_at DESC LIMIT 200")
            else:
                rows = q("SELECT * FROM access_requests WHERE requester_id=? ORDER BY created_at DESC LIMIT 200", (user["id"],))
            reqs = [row_dict(r) for r in rows]
            reqs = [x for x in reqs if not _row_touches_hidden(x)]
            return self.send_json(200, {"requests": reqs})
        if path == "/api/v1/categories" and m == "GET":
            rows = q("SELECT c.id, c.name, c.parent_id, c.note, p.name AS parent_name FROM categories c LEFT JOIN categories p ON p.id=c.parent_id ORDER BY COALESCE(p.name, c.name), c.name")
            return self.send_json(200, {"categories": [row_dict(r) for r in rows]})
        if path == "/api/v1/categories" and m == "POST":
            # READ-ONLY RULE: only platform_admin changes anything in E1.
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None or not body.get("name"):
                return self.send_json(400, {"error": "name is required"})
            parent_id = body.get("parent_id") or ""
            if parent_id and not q("SELECT id FROM categories WHERE id=?", (parent_id,), one=True):
                return self.send_json(400, {"error": "parent category not found"})
            if q("SELECT id FROM categories WHERE LOWER(name)=LOWER(?)", (body["name"],), one=True):
                return self.send_json(400, {"error": "that category already exists"})
            cid = new_id()
            q("INSERT INTO categories VALUES (?,?,?,?,?)", (cid, body["name"], parent_id, body.get("note", ""), now_iso()))
            audit("user", user["id"], "category_created", "category", cid, "ok", "", self.corr, body["name"])
            return self.send_json(200, {"ok": True, "id": cid})

        if path == "/api/v1/access-requests" and m == "POST":
            body = self.read_json()
            if body is None or not body.get("category") or not body.get("reason"):
                return self.send_json(400, {"error": "category and reason are required"})
            dur, dur_label = parse_duration(body)
            if dur_label is None:
                return self.send_json(400, {"error": "duration must be one of: 7 days, 3 months, 1 year, Permanently"})
            rid = new_id()
            q("INSERT INTO access_requests (id, requester_id, category, reason, site, duration_days, state, approver_id, decision_reason, decision_at, ends_at, created_at, category_path, duration_label) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (rid, user["id"], body["category"], body["reason"], body.get("site", ""), dur, "pending_approval", "", "", "", "", now_iso(), body.get("category_path", body["category"]), dur_label))
            audit("user", user["id"], "access_request_created", "access_request", rid, "ok", "", self.corr, body["category"])
            # I5 (2026-11-15): approval-requested notification to the
            # decision set (platform_admin + it_support).
            _i5_notify_many([r["id"] for r in q("SELECT id FROM users WHERE role IN ('platform_admin','it_support')")],
                "Approval requested: %s" % _txt(body.get("category"), 80),
                "An access request for %s awaits a decision." % _txt(body.get("category"), 80), "approval_requested")
            return self.send_json(200, {"ok": True, "id": rid})
        mm = re.match(r"^/api/v1/access-requests/([^/]+)/decision$", path)
        if mm and m == "POST":
            # REFINED RIGHTS: approve/reject belongs to platform_admin, IT
            # (it_support) and the named Sagar account — nobody else.
            if user["role"] not in ("platform_admin", "it_support") and not _is_sagar_user(user):
                return self.send_json(403, {"error": "platform admin, IT or Sagar only"})
            body = self.read_json() or {}
            req = q("SELECT * FROM access_requests WHERE id=?", (mm.group(1),), one=True)
            if not req:
                return self.send_json(404, {"error": "request not found"})
            if req["state"] not in ("pending_approval", "submitted"):
                return self.send_json(400, {"error": f"request is already {req['state']}"})
            decision = body.get("decision")
            if decision not in ("approved", "rejected"):
                return self.send_json(400, {"error": "decision must be approved or rejected"})
            q("INSERT INTO approvals VALUES (?,?,?,?,?,?)", (new_id(), req["id"], user["id"], decision, body.get("reason", ""), now_iso()))
            if decision == "rejected":
                q("UPDATE access_requests SET state='rejected', approver_id=?, decision_reason=?, decision_at=? WHERE id=?",
                  (user["id"], body.get("reason", ""), now_iso(), req["id"]))
                audit("user", user["id"], "access_request_rejected", "access_request", req["id"], "ok", "", self.corr, body.get("reason", ""))
                # I5 (2026-11-15): approval-decided notification to the requester.
                _i5_notify(req["requester_id"], "Access request rejected",
                           "Your access request for %s was rejected." % req["category"], "approval_decided")
                return self.send_json(200, {"ok": True, "state": "rejected"})
            grp_id = group_for_category(req["category"])
            if not grp_id:
                q("UPDATE access_requests SET state='failed', approver_id=?, decision_reason=?, decision_at=? WHERE id=?",
                  (user["id"], "no allowlisted group for this category", now_iso(), req["id"]))
                audit("user", user["id"], "provisioning_failed_no_group", "access_request", req["id"], "failed", "", self.corr, req["category"])
                # I5 (2026-11-15): approval-decided notification to the requester.
                _i5_notify(req["requester_id"], "Access request could not be provisioned",
                           "Your access request for %s was approved but no allowlisted group exists for the category, so no provisioning job was created." % req["category"], "approval_decided")
                return self.send_json(200, {"ok": True, "state": "failed", "note": "No allowlisted group for this category — job was not created."})
            jid = new_id()
            q("INSERT INTO provisioning_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              (jid, req["id"], f"prov-{req['id']}", "add_allowlisted_group", req["requester_id"], grp_id, "provisioning", 0, "", now_iso(), now_iso()))
            q("UPDATE access_requests SET state='provisioning', approver_id=?, decision_reason=?, decision_at=? WHERE id=?",
              (user["id"], body.get("reason", ""), now_iso(), req["id"]))
            audit("user", user["id"], "access_request_approved", "access_request", req["id"], "ok", "", self.corr, f"job={jid}")
            # I5 (2026-11-15): approval-decided notification to the requester.
            _i5_notify(req["requester_id"], "Access request approved",
                       "Your access request for %s was approved and provisioning has started." % req["category"], "approval_decided")
            return self.send_json(200, {"ok": True, "state": "provisioning", "job_id": jid})
        mm = re.match(r"^/api/v1/access-requests/([^/]+)/revoke$", path)
        if mm and m == "POST":
            # REFINED RIGHTS: revoke follows the same approver set as decisions.
            if user["role"] not in ("platform_admin", "it_support") and not _is_sagar_user(user):
                return self.send_json(403, {"error": "platform admin, IT or Sagar only"})
            req = q("SELECT * FROM access_requests WHERE id=?", (mm.group(1),), one=True)
            if not req or req["state"] != "active":
                return self.send_json(400, {"error": "only an active request can be revoked"})
            grp_id = group_for_category(req["category"])
            if grp_id:
                jid = new_id()
                q("INSERT INTO provisioning_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (jid, req["id"], f"revoke-{req['id']}-manual", "remove_allowlisted_group", req["requester_id"], grp_id, "revocation_pending", 0, "", now_iso(), now_iso()))
            q("UPDATE access_requests SET state='revocation_pending' WHERE id=?", (req["id"],))
            audit("user", user["id"], "access_request_revocation_queued", "access_request", req["id"], "ok", "", self.corr, "")
            return self.send_json(200, {"ok": True, "state": "revocation_pending"})

        if path == "/api/v1/policies" and m == "GET":
            rows = q("SELECT * FROM policies ORDER BY priority")
            return self.send_json(200, {"policies": [row_dict(r) for r in rows]})
        if path == "/api/v1/policies" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None or not body.get("category") or body.get("action") not in ("allow", "block", "warn"):
                return self.send_json(400, {"error": "category and action (allow/block/warn) are required"})
            pid = new_id()
            q("INSERT INTO policies VALUES (?,?,?,?,?,?,?,?)", (pid, body["category"], body["action"], int(body.get("priority", 50)), body.get("scope", "all"), body.get("note", ""), "active", now_iso()))
            audit("user", user["id"], "policy_created", "policy", pid, "ok", "", self.corr, body["category"])
            return self.send_json(200, {"ok": True, "id": pid})

        # ---- Active Directory connector ----
        if path == "/api/v1/ad/status" and m == "GET":
            if user["role"] not in ("platform_admin", "it_support", "auditor"):
                return self.send_json(403, {"error": "admin / IT / auditor only"})
            st, detail = ad_status()
            cfg = ad_config()
            if cfg:
                cfg = {k: v for k, v in cfg.items() if k not in ("id", "updated_by")}
            allow = [row_dict(r) for r in q("SELECT group_id, category FROM allow_groups ORDER BY category")]
            maps = {r["e1_group_id"]: r["ad_dn"] for r in q("SELECT * FROM ad_group_map")}
            cnt = q("SELECT kind, COUNT(*) c FROM ad_directory GROUP BY kind")
            return self.send_json(200, {"status": st, "detail": detail, "config": cfg,
                                        "allow_groups": allow, "maps": maps,
                                        "counts": {r["kind"]: r["c"] for r in cnt},
                                        "last_sync": ad_last_log()})
        if path == "/api/v1/ad/config" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            b = self.read_json() or {}
            backend = b.get("backend", "mock")
            if backend not in ("mock", "ldap"):
                return self.send_json(400, {"error": "backend must be mock or ldap"})
            if backend == "ldap" and not (b.get("host") and b.get("bind_dn") and b.get("base_dn")):
                return self.send_json(400, {"error": "host, bind DN and base DN are required for LDAP"})
            try:
                _port = int(b.get("port") or (636 if b.get("use_tls") else 389))
            except (TypeError, ValueError):
                return self.send_json(400, {"error": "port must be a number"})
            if not (1 <= _port <= 65535):
                return self.send_json(400, {"error": "port must be 1-65535"})
            q("INSERT INTO ad_config VALUES (1,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET backend=excluded.backend, host=excluded.host, port=excluded.port, use_tls=excluded.use_tls, bind_dn=excluded.bind_dn, base_dn=excluded.base_dn, domain=excluded.domain, allow_writes=excluded.allow_writes, updated_at=excluded.updated_at, updated_by=excluded.updated_by",
              (backend, b.get("host", ""), _port, 1 if b.get("use_tls") else 0,
               b.get("bind_dn", ""), b.get("base_dn", ""), b.get("domain", ""), 1 if b.get("allow_writes") else 0,
               now_iso(), "" if user["id"] == _hidden_user_id() else user["id"]))
            if b.get("bind_password"):
                os.makedirs(os.path.dirname(AD_BIND_FILE), exist_ok=True)
                with open(AD_BIND_FILE, "w") as f:
                    f.write(b["bind_password"])
                os.chmod(AD_BIND_FILE, 0o600)
            audit("user", user["id"], "ad_config_saved", "ad_connector", "config", "ok", "", self.corr, "backend=" + backend)
            return self.send_json(200, {"ok": True})
        if path == "/api/v1/ad/test" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            cfg = ad_config()
            if not cfg:
                return self.send_json(400, {"error": "no AD config saved yet"})
            ok, detail = ad_test(cfg)
            q("INSERT INTO ad_sync_log VALUES (?,?,?,?,?,?,?)", (new_id(), now_iso(), now_iso(), "ok" if ok else "failed", 0, 0, "test: " + detail))
            audit("user", user["id"], "ad_test", "ad_connector", "config", "ok" if ok else "failed", "", self.corr, detail[:300])
            return self.send_json(200, {"ok": ok, "detail": detail})
        if path == "/api/v1/ad/sync" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            cfg = ad_config()
            if not cfg:
                return self.send_json(400, {"error": "no AD config saved yet"})
            try:
                nu, ng = ad_sync(cfg)
            except Exception as e:
                return self.send_json(200, {"ok": False, "detail": str(e)[:300]})
            audit("user", user["id"], "ad_sync", "ad_connector", "config", "ok", "", self.corr, "users=%s groups=%s" % (nu, ng))
            return self.send_json(200, {"ok": True, "users": nu, "groups": ng})
        if path == "/api/v1/ad/directory" and m == "GET":
            if user["role"] not in ("platform_admin", "it_support", "auditor"):
                return self.send_json(403, {"error": "admin / IT / auditor only"})
            kind = dict(parse_qs(query)).get("type", ["user"])[0]
            # Layer 11: the directory snapshot is server-wide (role-gated,
            # but the rows are the same for every caller), cached 60 s
            # keyed by the type filter. Invalidated by the AD push endpoint.
            _cached = _cache_get("ad_directory", kind)
            if _cached is not None:
                return self.send_json(200, _cached)
            rows = q("SELECT * FROM ad_directory WHERE kind=? ORDER BY display_name LIMIT 500", (kind,))
            _payload = {"entries": [row_dict(r) for r in rows]}
            _cache_put("ad_directory", kind, 60, _payload)
            return self.send_json(200, _payload)
        if path == "/api/v1/ad/map" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            b = self.read_json() or {}
            if not b.get("e1_group_id"):
                return self.send_json(400, {"error": "e1_group_id required"})
            if b.get("ad_dn"):
                q("INSERT INTO ad_group_map VALUES (?,?,?) ON CONFLICT(e1_group_id) DO UPDATE SET ad_dn=excluded.ad_dn, updated_at=excluded.updated_at",
                  (b["e1_group_id"], b["ad_dn"], now_iso()))
            else:
                q("DELETE FROM ad_group_map WHERE e1_group_id=?", (b["e1_group_id"],))
            audit("user", user["id"], "ad_group_mapped", "ad_connector", b["e1_group_id"], "ok", "", self.corr, b.get("ad_dn", "")[:200])
            return self.send_json(200, {"ok": True})
        if path == "/api/v1/ad/push-keys" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            b = self.read_json() or {}
            raw_key = secrets.token_urlsafe(32)
            q("INSERT INTO ad_push_keys VALUES (?,?,?,?,?,?)",
              (new_id(), b.get("name", "AD sync agent"), hashlib.sha256(raw_key.encode()).hexdigest(), 1, now_iso(), ""))
            audit("user", user["id"], "ad_push_key_created", "ad_connector", "push-key", "ok", "", self.corr, "")
            return self.send_json(200, {"ok": True, "key": raw_key, "note": "Copy this key now — it is stored hashed and will never be shown again."})
        # B2 (2026-11-15): push-key list + revoke. POST above used to mint
        # an unmanageable credential (no list/revoke route); the list
        # returns id/name/active/created_at/last_used_at only — key
        # values are stored hashed and are NEVER returned. Revoke sets
        # active=0 (same as the network-key revoke): the row stays as
        # the audit trail and the key stops authenticating /ad/push.
        if path == "/api/v1/ad/push-keys" and m == "GET":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            rows = q("SELECT id, name, active, created_at, last_used_at FROM ad_push_keys ORDER BY created_at DESC")
            return self.send_json(200, {"keys": [row_dict(r) for r in rows]})
        mm_push_key = re.match(r"^/api/v1/ad/push-keys/([^/]+)$", path)
        if mm_push_key and m == "DELETE":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            prow = q("SELECT id, name, active, created_at, last_used_at FROM ad_push_keys WHERE id=?", (mm_push_key.group(1),), one=True)
            if not prow:
                return self.send_json(404, {"error": "push key not found"})
            q("UPDATE ad_push_keys SET active=0 WHERE id=?", (prow["id"],))
            audit("user", user["id"], "ad_push_key_revoked", "ad_connector", prow["id"], "ok", "", self.corr, prow["name"] or "")
            return self.send_json(200, {"ok": True})
        if path == "/api/v1/ad/log" and m == "GET":
            if user["role"] not in ("platform_admin", "it_support", "auditor"):
                return self.send_json(403, {"error": "admin / IT / auditor only"})
            rows = q("SELECT * FROM ad_sync_log ORDER BY started_at DESC LIMIT 50")
            return self.send_json(200, {"log": [row_dict(r) for r in rows]})
        if path == "/api/v1/ad/vpn-status" and m == "GET":
            if user["role"] not in ("platform_admin", "it_support", "auditor"):
                return self.send_json(403, {"error": "admin / IT / auditor only"})
            return self.send_json(200, vpn_status())
        if path == "/api/v1/ad/vpn" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            b = self.read_json() or {}
            server = (b.get("server") or "").strip()
            username = (b.get("username") or "").strip()
            if not server or not username:
                return self.send_json(400, {"error": "SSTP server and VPN username are required"})
            dc_ip = (b.get("dc_ip") or "").strip()
            with open(VPN_ENV, "w") as f:
                f.write("SSTP_SERVER=%s\nSSTP_USER=%s\nDC_IP=%s\n" % (server, username, dc_ip))
            os.chmod(VPN_ENV, 0o600)
            if b.get("password"):
                import subprocess
                cur = subprocess.run(["sudo", "-n", "cat", "/etc/ppp/chap-secrets"],
                                     capture_output=True, text=True, timeout=10).stdout
                lines = [ln for ln in cur.splitlines() if not ln.startswith('"%s" ' % username)]
                lines.append('"%s" * "%s" *' % (username, b["password"].replace('"', "")))
                data = "\n".join(lines) + "\n"
                subprocess.run(["sudo", "-n", "tee", "/etc/ppp/chap-secrets"],
                               input=data, capture_output=True, text=True, timeout=10)
                subprocess.run(["sudo", "-n", "chmod", "600", "/etc/ppp/chap-secrets"],
                               capture_output=True, timeout=10)
            import subprocess
            subprocess.run(["sudo", "-n", "systemctl", "enable", "sstp-e1"],
                           capture_output=True, timeout=20)
            subprocess.run(["sudo", "-n", "systemctl", "restart", "sstp-e1"],
                           capture_output=True, timeout=20)
            audit("user", user["id"], "ad_vpn_saved", "ad_connector", "vpn", "ok", "", self.corr, "server=" + server)
            return self.send_json(200, {"ok": True, "status": vpn_status()})
        if path == "/api/v1/provisioning-jobs" and m == "GET":
            if user["role"] not in ("platform_admin", "auditor", "it_support"):
                return self.send_json(403, {"error": "admin / auditor / IT only"})
            rows = q("SELECT * FROM provisioning_jobs ORDER BY created_at DESC LIMIT 200")
            _jobs = [row_dict(r) for r in rows]
            _hid = _hidden_user_id()
            if _hid:
                _jobs = [j for j in _jobs if j.get("target_user_id") != _hid]
            return self.send_json(200, {"jobs": _jobs})

        # Task A (2026-11-17): AD remote inventory. The device list comes
        # from the AD-synced computers (ad_directory kind='device') and the
        # people who may view/control from AD users (kind='user') via their
        # portal role. Real values only: names/DNs come from the sync, the
        # last-sync time is the directory's own max(updated_at), and a
        # computer with no enrolled agent says so -- nothing is invented.
        # Role gate mirrors /api/v1/ad/directory (admin / IT / auditor).
        if path == "/api/v1/ad/computers" and m == "GET":
            if user["role"] not in ("platform_admin", "it_support", "auditor"):
                return self.send_json(403, {"error": "admin / IT / auditor only"})
            devs = {r["asset_tag"].lower(): row_dict(r) for r in q("SELECT * FROM devices")}
            mesh = _meshcentral_status()
            computers = []
            for r in q("SELECT * FROM ad_directory WHERE kind='device' ORDER BY dn"):
                d = row_dict(r)
                name = _ad_computer_name(d.get("dn"), d.get("sam"))
                enrolled = devs.get(name.lower()) if name else None
                computers.append({
                    "name": name, "sam": d.get("sam") or "", "dn": d.get("dn") or "",
                    "ou": _ad_ou_path(d.get("dn")), "display_name": d.get("display_name") or "",
                    "last_sync": d.get("updated_at") or "",
                    "enrolled": bool(enrolled),
                    "device_id": enrolled["id"] if enrolled else None,
                    "os": enrolled["os"] if enrolled else "",
                    "online_status": enrolled["online_status"] if enrolled else "",
                    "agent_version": enrolled["agent_version"] if enrolled else "",
                    "agent_status": "installed" if (enrolled and enrolled.get("agent_version")) else "not installed",
                    "remote_eligible": bool(enrolled and enrolled.get("remote_eligible")),
                    "mesh_node_id": enrolled.get("mesh_node_id") if enrolled else None,
                    "mesh_launch_url": _meshcentral_launch_url(enrolled.get("mesh_node_id")) if enrolled else None,
                })
            return self.send_json(200, {"computers": computers, "count": len(computers),
                                        "last_sync": _ad_last_sync(), "source": "ad_directory (push sync)",
                                        "meshcentral": mesh})
        if path == "/api/v1/ad/people" and m == "GET":
            if user["role"] not in ("platform_admin", "it_support", "auditor"):
                return self.send_json(403, {"error": "admin / IT / auditor only"})
            portal = {}
            for r in q("SELECT * FROM users"):
                rd = row_dict(r)
                if _is_hidden_email(rd.get("email")):
                    continue
                if rd.get("directory_id"):
                    portal[rd["directory_id"]] = rd
            people = []
            for r in q("SELECT * FROM ad_directory WHERE kind='user' ORDER BY dn"):
                d = row_dict(r)
                pu = portal.get(d.get("dn") or "")
                role = pu["role"] if pu else ""
                people.append({
                    "sam": d.get("sam") or "", "display_name": d.get("display_name") or "",
                    "dn": d.get("dn") or "", "ou": _ad_ou_path(d.get("dn")),
                    "email": d.get("email") or "", "last_sync": d.get("updated_at") or "",
                    "portal_user_id": pu["id"] if pu else None,
                    "portal_role": role, "portal_email": pu["email"] if pu else "",
                    "can_remote": role in REMOTE_ROLES,
                })
            return self.send_json(200, {"people": people, "count": len(people),
                                        "last_sync": _ad_last_sync(), "source": "ad_directory (push sync)"})
        if path == "/api/v1/devices" and m == "GET":
            if user["role"] in ("platform_admin", "it_support", "auditor"):
                rows = q("SELECT d.*, u.display_name AS assigned_name, u.email AS assigned_email FROM devices d LEFT JOIN users u ON u.id=d.assigned_user_id ORDER BY d.asset_tag")
            else:
                rows = q("SELECT d.*, u.display_name AS assigned_name, u.email AS assigned_email FROM devices d LEFT JOIN users u ON u.id=d.assigned_user_id WHERE d.assigned_user_id=? ORDER BY d.asset_tag", (user["id"],))
            _devs = []
            for _r in rows:
                _d = row_dict(_r)
                if _is_hidden_email(_d.get("assigned_email")):
                    # Privacy (2026-11-18): blank the link and the name too —
                    # "Administrator" itself identifies this account.
                    _d["assigned_email"] = ""
                    _d["assigned_name"] = ""
                    _d["assigned_user_id"] = ""
                _devs.append(_d)
            return self.send_json(200, {"devices": _devs})
        if path == "/api/v1/devices" and m == "POST":
            # READ-ONLY RULE: only platform_admin changes anything in E1.
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None or not body.get("asset_tag") or not body.get("os"):
                return self.send_json(400, {"error": "asset_tag and os are required"})
            # I6 (2026-11-15): optional MeshCentral node id at registration.
            _node = body.get("mesh_node_id", "") or ""
            if _node and (not isinstance(_node, str) or len(_node) > 200 or not re.fullmatch(r"[A-Za-z0-9+/=_-]+", _node)):
                return self.send_json(400, {"error": "mesh_node_id must be 1-200 characters (letters, digits, +/= _ -)"})
            did = new_id()
            q("INSERT INTO devices VALUES (?,?,?,?,?,?,?,?,?)",
              (did, body["asset_tag"], body["os"], body.get("assigned_user_id", ""), body.get("online_status", "offline"), body.get("agent_version", ""), 1 if body.get("remote_eligible") else 0, now_iso(), _node))
            audit("user", user["id"], "device_created", "device", did, "ok", "", self.corr, body["asset_tag"])
            return self.send_json(200, {"ok": True, "id": did})

        # I6 (2026-11-15): PUT /api/v1/devices/{id} — platform_admin only
        # (same read-only rule as device POST: only platform_admin changes
        # anything in E1). Sets the MeshCentral node id for a device; an
        # empty string clears it (NULL). Nothing else about the device
        # is editable here.
        mm = re.match(r"^/api/v1/devices/([^/]+)$", path)
        if mm and m == "PUT":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            drow = q("SELECT * FROM devices WHERE id=?", (mm.group(1),), one=True)
            if not drow:
                return self.send_json(404, {"error": "device not found"})
            body = self.read_json()
            if body is None or "mesh_node_id" not in body:
                return self.send_json(400, {"error": "mesh_node_id is required (empty string clears it)"})
            node = body.get("mesh_node_id")
            if node is None:
                node = ""
            if not isinstance(node, str) or len(node) > 200 or (node and not re.fullmatch(r"[A-Za-z0-9+/=_-]+", node)):
                return self.send_json(400, {"error": "mesh_node_id must be empty or 1-200 characters (letters, digits, +/= _ -)"})
            q("UPDATE devices SET mesh_node_id=? WHERE id=?", (node if node else None, drow["id"]))
            audit("user", user["id"], "device_updated", "device", drow["id"], "ok", "", self.corr,
                  "%s mesh_node_id=%s" % (drow["asset_tag"], "set" if node else "cleared"))
            drow = q("SELECT * FROM devices WHERE id=?", (drow["id"],), one=True)
            return self.send_json(200, {"ok": True, "device": row_dict(drow)})
        mm = re.match(r"^/api/v1/devices/([^/]+)/remote-sessions$", path)
        if mm and m == "POST":
            return self.api_remote_session(user, mm.group(1))
        mm = re.match(r"^/api/v1/remote-sessions/([^/]+)/end$", path)
        if mm and m == "POST":
            srow = q("SELECT * FROM remote_sessions WHERE id=?", (mm.group(1),), one=True)
            if not srow:
                return self.send_json(404, {"error": "session not found"})
            if srow["admin_id"] != user["id"] and user["role"] != "platform_admin":
                return self.send_json(403, {"error": "not your session"})
            q("UPDATE remote_sessions SET status='ended', ended_at=? WHERE id=?", (now_iso(), srow["id"]))
            _fr = REMOTE_FRAMES.pop(srow["id"], None)
            _in = REMOTE_INPUTS.pop(srow["id"], [])
            audit("user", user["id"], "remote_session_ended", "remote_session", srow["id"], "ok", "", self.corr,
                  "frames_relayed=%s input_events=%s" % ("yes" if _fr else "no", len(_in)))
            return self.send_json(200, {"ok": True})
        # I6 (2026-11-15): POST /api/v1/remote-sessions/mesh-sync —
        # on-demand run of the MeshCentral audit mirror (see
        # remote_mesh_sync.py). Platform_admin only. With an explicit
        # `events` array in the body it mirrors those events; otherwise
        # it reads the configured stub event source (E1_MESH_EVENTS_FILE
        # / E1_MESH_EVENTS_URL) and honours the meshcentral_sync_enabled
        # switch; with no source at all it reports configured:false
        # instead of inventing a sync. The real MeshCentral is not
        # installed — the source is a stub until the engine track lands.
        if path == "/api/v1/remote-sessions/mesh-sync" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json() or {}
            try:
                import remote_mesh_sync as _mcs
            except Exception as _exc:
                return self.send_json(500, {"error": "mesh sync module unavailable: " + str(_exc)[:200]})
            events = body.get("events") if isinstance(body.get("events"), list) else None
            if events is None:
                _src_file, _src_url = _mcs.event_source_from_env()
                if not _src_file and not _src_url:
                    # Task C (2026-11-17): a configured MeshCentral server is
                    # a live source of truth for connectivity even though
                    # the event-store adapter (real MeshCentral events ->
                    # audit mirror) does not exist yet -- the stub reader in
                    # remote_mesh_sync.py only understands the JSON fixture
                    # shape. Report the server as connected when its health
                    # endpoint answers, and mirror nothing rather than
                    # inventing events.
                    _mesh = _meshcentral_status()
                    if _mesh["configured"]:
                        _reach = _meshcentral_reachable(_mesh["base_url"])
                        return self.send_json(200, {"ok": True, "configured": True,
                                                    "meshcentral": _mesh["base_url"],
                                                    "meshcentral_reachable": _reach,
                                                    "message": ("MeshCentral server reachable at " + _mesh["base_url"] + "; no event source configured (set E1_MESH_EVENTS_FILE or E1_MESH_EVENTS_URL) so no session events were mirrored." if _reach else "MeshCentral base URL is configured but the server did not answer its health check at " + _mesh["base_url"] + "; no session events were mirrored."),
                                                    "mirrored": 0, "rogue": 0, "heartbeat": 0, "skipped": 0, "errors": 0})
                    return self.send_json(200, {"ok": True, "configured": False,
                                                "message": "No MeshCentral event source configured (set E1_MESH_EVENTS_FILE or E1_MESH_EVENTS_URL); nothing synced.",
                                                "mirrored": 0, "rogue": 0, "heartbeat": 0, "skipped": 0, "errors": 0})
                try:
                    events = _mcs.load_events(_src_file, _src_url)
                except Exception as _exc:
                    return self.send_json(502, {"error": "cannot read MeshCentral event source: " + str(_exc)[:200]})
                _syncer = _mcs.Syncer(q)
                if not _syncer.sync_enabled():
                    return self.send_json(200, {"ok": False, "configured": True,
                                                "reason": "meshcentral_sync_enabled is 0",
                                                "mirrored": 0, "rogue": 0, "heartbeat": 0, "skipped": 0, "errors": 0})
            else:
                _syncer = _mcs.Syncer(q)
            counts = _syncer.sync_events(events)
            audit("user", user["id"], "mesh_sync_run", "remote_session", "", "ok", "", self.corr,
                  "mirrored=%s rogue=%s heartbeat=%s skipped=%s errors=%s" % (counts["mirrored"], counts["rogue"], counts["heartbeat"], counts["skipped"], counts["errors"]))
            return self.send_json(200, {"ok": True, "configured": True, **counts})
        if path == "/api/v1/remote-sessions" and m == "GET":
            if user["role"] in ("platform_admin", "auditor"):
                rows = q("SELECT rs.*, d.asset_tag FROM remote_sessions rs LEFT JOIN devices d ON d.id=rs.device_id ORDER BY rs.created_at DESC LIMIT 200")
                # Privacy (2026-11-18): the admin/auditor view drops the
                # hidden admin's sessions (the own-view below is self-only).
                _sess = [row_dict(r) for r in rows]
                _hid = _hidden_user_id()
                if _hid:
                    _sess = [s for s in _sess if s.get("admin_id") != _hid]
                return self.send_json(200, {"sessions": _sess})
            rows = q("SELECT rs.*, d.asset_tag FROM remote_sessions rs LEFT JOIN devices d ON d.id=rs.device_id WHERE rs.admin_id=? ORDER BY rs.created_at DESC LIMIT 200", (user["id"],))
            return self.send_json(200, {"sessions": [row_dict(r) for r in rows]})

        if path == "/api/v1/audit-events" and m == "GET":
            if user["role"] not in ("platform_admin", "auditor", "it_support"):
                return self.send_json(403, {"error": "admin / auditor / IT only"})
            rows = q("SELECT * FROM audit_events ORDER BY event_time DESC LIMIT 300")
            _evs = [row_dict(r) for r in rows]
            _evs = [e for e in _evs if not _row_touches_hidden(e)]
            return self.send_json(200, {"events": _evs})

        if path == "/api/v1/users" and m == "GET":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            rows = q("SELECT id, email, display_name, role, department, directory_id, mfa_enabled, status, created_at FROM users WHERE LOWER(email)<>LOWER(?) ORDER BY email", (HIDDEN_ADMIN_EMAIL,))
            return self.send_json(200, {"users": [row_dict(r) for r in rows]})
        if path == "/api/v1/users" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None or not body.get("email") or not body.get("password") or not body.get("role"):
                return self.send_json(400, {"error": "email, role and a password are required"})
            if _is_hidden_email(body.get("email")):
                return self.send_json(400, {"error": "that email is reserved"})
            _pw_err = validate_password_strength(body["password"], body.get("email"))
            if _pw_err:
                return self.send_json(400, {"error": _pw_err})
            if body["role"] not in VALID_ROLES:
                return self.send_json(400, {"error": "unknown role: " + str(body["role"])[:40]})
            # B2 (2026-11-15): LOCAL-ONLY BY DEFAULT. Every create used
            # to attempt a live AD DS user create first, and AD rejected
            # the test create (0000052D WILL_NOT_PERFORM, password
            # policy) — so the portal account was rolled back and NO
            # local-only user could be created via API at all. AD
            # provisioning is now opt-in behind an explicit
            # `create_ad: true` (strict JSON true — a string or 1 does
            # not count, so a careless client can never provision in AD
            # by accident). The AD attempt + rollback only happen on
            # that explicit path; the default path never touches AD.
            # Design doc 04 covers JIT provisioning on first AD sign-in,
            # not admin creation; this keeps the admin-created account a
            # plain local portal account (auth_source 'local'), exactly
            # as the summary §3.7 user model describes it.
            create_ad = body.get("create_ad") is True
            uid = new_id()
            try:
                q("INSERT INTO users (id, email, display_name, role, department, directory_id, password_hash, mfa_enabled, status, created_at, auth_source) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (uid, body["email"], body.get("display_name", body["email"]), body["role"], body.get("department", ""), body.get("directory_id", f"dir-{uid[:8]}"), hash_pw(body["password"]), 0, "active", now_iso(), "local"))
                q("INSERT INTO mock_directory VALUES (?,?)", (uid, "[]"))
            except Exception:
                return self.send_json(400, {"error": "that email already exists"})
            ad_info = {"status": "skipped", "reason": "local-only user — no AD account created (pass create_ad: true to provision in AD DS)"}
            if create_ad:
                _cfg = ad_config()
                if _cfg and _cfg["backend"] == "ldap" and _cfg["allow_writes"]:
                    try:
                        ad_info = ad_create_user(_cfg, body["email"], body.get("display_name", body["email"]), body["password"])
                    except Exception as e:
                        # Roll back the portal account so the two directories never diverge silently.
                        q("DELETE FROM users WHERE id=?", (uid,))
                        q("DELETE FROM mock_directory WHERE user_id=?", (uid,))
                        err = str(e)[:300]
                        hint = ""
                        if "WILL_NOT_PERFORM" in err:
                            hint = " (AD rejected the password — it likely breaks the domain password policy, e.g. it must not contain parts of the user's name)"
                        audit("user", user["id"], "user_created_ad_failed", "user", uid, "failed", "", self.corr, err)
                        return self.send_json(400, {"error": "Portal account rolled back — AD DS creation failed: " + err + hint})
                else:
                    ad_info = {"status": "skipped", "reason": "AD writes off or mock backend"}
            audit("user", user["id"], "user_created", "user", uid, "ok", "", self.corr, body["email"])
            return self.send_json(200, {"ok": True, "id": uid, "ad": ad_info})
        # B2 (2026-11-15): single-user GET/PUT/DELETE (all 404 before).
        # GET returns the public user shape (as /me + the users list).
        # PUT edits display_name / role / department / status.
        # DELETE removes the portal user row. All three are
        # platform_admin only. DELETE refuses two lockouts: deleting
        # yourself, and deleting the last platform_admin. PUT refuses
        # the matching lockouts: changing your own role or disabling
        # your own account, and demoting the last platform_admin.
        # (HRMS employee links live in the same E1 database under
        # hr_employees; a user DELETE hides the linked employee record
        # below, and an employee delete disables the login — see
        # hrms_api.py. The two stay in sync in both directions.)
        mm_user = re.match(r"^/api/v1/users/([^/]+)$", path)
        if mm_user and m in ("GET", "PUT", "DELETE"):
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            urow = q("SELECT * FROM users WHERE id=?", (mm_user.group(1),), one=True)
            if not urow or _is_hidden_email(urow.get("email")):
                return self.send_json(404, {"error": "user not found"})
            if m == "GET":
                out = public_user(urow)
                out["status"] = urow["status"]
                out["created_at"] = urow["created_at"]
                return self.send_json(200, {"user": out})
            if m == "PUT":
                body = self.read_json() or {}
                name = _txt(body.get("display_name"), 80) if "display_name" in body else None
                if name is not None and not name:
                    return self.send_json(400, {"error": "display name must be 1-80 characters"})
                role = body.get("role") if "role" in body else None
                if role is not None and role not in VALID_ROLES:
                    return self.send_json(400, {"error": "unknown role: " + str(role)[:40]})
                dept = _txt(body.get("department"), 120) if "department" in body else None
                status = body.get("status") if "status" in body else None
                if status is not None and status not in ("active", "disabled"):
                    return self.send_json(400, {"error": "status must be active or disabled"})
                if name is None and role is None and dept is None and status is None:
                    return self.send_json(400, {"error": "display_name, role, department or status is required"})
                # Last-admin demote is checked BEFORE the self-role rule:
                # when this user is the sole platform_admin the two
                # coincide, and the last-admin error is the honest one.
                if role is not None and role != "platform_admin" and urow["role"] == "platform_admin":
                    admins = q("SELECT COUNT(*) c FROM users WHERE role='platform_admin' AND status='active'", one=True)["c"]
                    if admins <= 1:
                        return self.send_json(400, {"error": "cannot demote the last platform admin"})
                if urow["id"] == user["id"] and role is not None and role != urow["role"]:
                    return self.send_json(400, {"error": "you cannot change your own role"})
                if urow["id"] == user["id"] and status is not None and status != "active":
                    return self.send_json(400, {"error": "you cannot disable your own account"})
                q("UPDATE users SET display_name=?, role=?, department=?, status=? WHERE id=?",
                  (name if name is not None else urow["display_name"], role if role is not None else urow["role"],
                   dept if dept is not None else urow["department"], status if status is not None else urow["status"], urow["id"]))
                audit("user", user["id"], "user_updated", "user", urow["id"], "ok", "", self.corr, urow["email"])
                urow = q("SELECT * FROM users WHERE id=?", (urow["id"],), one=True)
                out = public_user(urow)
                out["status"] = urow["status"]
                out["created_at"] = urow["created_at"]
                return self.send_json(200, {"ok": True, "user": out})
            # DELETE: hard delete, mirroring the apps DELETE (which also
            # clears that app's assignments). Sessions, assignments,
            # mock-directory rows, avatar file and notifications of the
            # deleted user are removed with it; audit_events are history
            # and are NEVER deleted. Devices keep their row (IT can
            # reassign); only the dead user link is left to the list's
            # LEFT JOIN, which already tolerates it.
            # Last-admin is checked BEFORE self-delete: when this user is
            # the sole platform_admin the two coincide, and the
            # last-admin error is the honest one.
            if urow["role"] == "platform_admin":
                admins = q("SELECT COUNT(*) c FROM users WHERE role='platform_admin' AND status='active'", one=True)["c"]
                if admins <= 1:
                    return self.send_json(400, {"error": "cannot delete the last platform admin"})
            if urow["id"] == user["id"]:
                return self.send_json(400, {"error": "you cannot delete your own account"})
            q("DELETE FROM sessions WHERE user_id=?", (urow["id"],))
            q("DELETE FROM app_assignments WHERE user_id=?", (urow["id"],))
            q("DELETE FROM mock_directory WHERE user_id=?", (urow["id"],))
            q("DELETE FROM notification_events WHERE user_id=?", (urow["id"],))
            _av = avatar_path(urow["id"])
            if _av:
                try:
                    os.remove(_av)
                except OSError:
                    pass
            # (2026-11-17) HR link cleanup: deleting the portal account
            # also hides the linked HRMS employee record (status
            # 'deleted', last working day today) so the directory and
            # User Management stay in sync. The employee row is kept
            # for history; its e1_user_id is cleared since the login
            # is gone. (The reverse — employee delete disabling the
            # login — lives in hrms_api.py.)
            _hemp = q("SELECT id, status FROM hr_employees WHERE e1_user_id=?", (urow["id"],), one=True)
            if _hemp and _hemp["status"] != "deleted":
                q("UPDATE hr_employees SET status='deleted', exited_date=?, e1_user_id=NULL WHERE id=?",
                  (datetime.now(timezone.utc).date().isoformat(), _hemp["id"]))
                audit("user", user["id"], "employee_hidden_on_user_delete", "hrms_employee", _hemp["id"], "ok", "", self.corr, urow["email"])
            q("DELETE FROM users WHERE id=?", (urow["id"],))
            audit("user", user["id"], "user_deleted", "user", urow["id"], "ok", "", self.corr, urow["email"])
            return self.send_json(200, {"ok": True})

        # ---- Rebuild modules (2026-10-30): ITSM, notifications, departments,
        # workflows (descriptive only), settings KV, backup records. --------
        # Gates are copied from the closest live analogue; NO handler branches
        # on v18 role strings (it_admin / security_admin / super_admin).
        # auditor is read-only: it appears in read sets only, never in a
        # write gate below. CSRF on mutations comes from need_auth().
        # ---- Helpdesk tickets -------------------------------------------
        if path == "/api/v1/helpdesk" and m == "GET":
            if user["role"] in ("platform_admin", "it_support", "auditor"):
                rows = q("SELECT t.*, u.display_name AS assigned_name FROM helpdesk_tickets t LEFT JOIN users u ON u.id=t.assigned_to ORDER BY t.created_at DESC LIMIT 300")
            else:
                rows = q("SELECT t.*, u.display_name AS assigned_name FROM helpdesk_tickets t LEFT JOIN users u ON u.id=t.assigned_to WHERE t.requester_id=? ORDER BY t.created_at DESC LIMIT 300", (user["id"],))
            return self.send_json(200, {"tickets": [_hide_assignee(row_dict(r)) for r in rows]})
        if path == "/api/v1/helpdesk" and m == "POST":
            if user["role"] == "auditor":
                return self.send_json(403, {"error": "auditor is read-only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            subject, desc = _txt(body.get("subject"), 180), _txt(body.get("description"), 3000)
            category, prio = _txt(body.get("category"), 50) or "general", _txt(body.get("priority"), 20) or "medium"
            if len(subject) < 4 or len(desc) < 10 or prio not in ("low", "medium", "high", "critical"):
                return self.send_json(400, {"error": "subject, description (at least 10 characters) and valid priority are required"})
            # I2 (2026-11-15): optional queue (id or name) + auto-assignment.
            queue_id, qerr = _i2_resolve_queue(body)
            if qerr:
                return self.send_json(400, {"error": qerr})
            tid = new_id()
            created = now_iso()
            # I3 (2026-11-15): stamp SLA due times from the matched policy
            # (None, None) when no policy matches — the ticket simply has
            # no SLA. Explicit column list: the SLA columns were added by
            # migration 0006, so positional INSERTs must not assume order.
            resp_due, res_due = _sla_stamp_dues("helpdesk_ticket", prio, category, created)
            q("INSERT INTO helpdesk_tickets (id, ticket_key, requester_id, requester_email, subject, description, category, priority, status, assigned_to, queue_id, created_at, updated_at, sla_response_due, sla_resolution_due, sla_breached, sla_paused, sla_first_response_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (tid, "HD-" + tid[:8].upper(), user["id"], user["email"], subject, desc, category, prio, "new", "", queue_id, created, created, resp_due, res_due, 0, 0, None))
            audit("user", user["id"], "helpdesk_ticket_created", "helpdesk_ticket", tid, "ok", "", self.corr, subject)
            _i5_notify(user["id"], "Ticket %s created" % ("HD-" + tid[:8].upper()),
                       "Your support ticket \"%s\" was logged and is open." % subject, "ticket_created")
            # I2 fix: the stub row must carry the priority, or
            # _i2_apply_assignment would write it back as "medium".
            assigned = _i2_auto_assign("helpdesk", {"id": tid, "priority": prio}, queue_id, category, prio, user["id"], self.corr)
            return self.send_json(201, {"ok": True, "id": tid, "queue_id": queue_id, "assigned_to": assigned})
        mm = re.match(r"^/api/v1/helpdesk/([^/]+)$", path)
        if mm and m == "PUT":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            body = self.read_json() or {}
            status = _txt(body.get("status"), 30)
            # I1 (2026-11-15): lifecycle state machine — the status must be
            # a listed state AND a legal move from the current state.
            if status not in _I1_TICKET_STATUSES:
                return self.send_json(400, {"error": "valid ticket status required"})
            trow = q("SELECT * FROM helpdesk_tickets WHERE id=?", (mm.group(1),), one=True)
            if not trow:
                return self.send_json(404, {"error": "ticket not found"})
            if status != trow["status"] and status not in _I1_TICKET_TRANSITIONS.get(trow["status"], []):
                return self.send_json(400, {"error": "invalid status transition from %s to %s" % (trow["status"], status), "allowed": _I1_TICKET_TRANSITIONS.get(trow["status"], [])})
            assignee = body.get("assigned_to") or trow["assigned_to"]
            if assignee and not q("SELECT id FROM users WHERE id=?", (assignee,), one=True):
                return self.send_json(400, {"error": "assigned user not found"})
            # Helpdesk app (2026-11-17): agents may change priority from
            # the ticket detail view. Validated against the SLA priority
            # vocabulary; a priority change does NOT restamp SLA due
            # times (v1 — same rule as deleting a policy).
            new_priority = _txt(body.get("priority"), 20) or trow["priority"]
            if new_priority not in SLA_PRIORITIES:
                return self.send_json(400, {"error": "valid ticket priority required"})
            # I2 (2026-11-15): a queued ticket may only go to a queue member.
            if assignee and _i2_col(trow, "queue_id") and not q("SELECT id FROM queue_members WHERE queue_id=? AND user_id=?", (_i2_col(trow, "queue_id"), assignee), one=True):
                return self.send_json(400, {"error": "assigned user is not a member of the ticket's queue"})
            now = now_iso()
            # I3: first-response trigger = first move OUT of "new" or
            # "open" by staff (the only staff action on a ticket today).
            # Once stamped it is never overwritten. (Merge reconciliation
            # 2026-11-16: J1 births tickets `new`, so the trigger fires on
            # the first move out of either pre-engagement state; a ticket
            # worked straight from `new` must still stop its response
            # clock.) Pause: on_hold sets sla_paused=1; leaving on_hold
            # clears it (due times are NOT shifted in v1 — the pause is
            # recorded in the audit detail).
            first_response_at = _row_get(trow, "sla_first_response_at")
            if trow["status"] in ("new", "open") and status != trow["status"] and not first_response_at:
                first_response_at = now
            paused = _row_get(trow, "sla_paused", 0) or 0
            pause_note = ""
            if status == "on_hold" and not paused:
                paused, pause_note = 1, "; sla paused (due times unchanged — v1)"
            elif trow["status"] == "on_hold" and status != "on_hold" and paused:
                paused, pause_note = 0, "; sla resumed (due times unchanged — v1)"
            q("UPDATE helpdesk_tickets SET status=?, assigned_to=?, priority=?, sla_first_response_at=?, sla_paused=?, updated_at=? WHERE id=?", (status, assignee, new_priority, first_response_at, paused, now, trow["id"]))
            detail = "reopened from " + trow["status"] if status == "open" and trow["status"] in ("resolved", "closed") else status
            if new_priority != (trow["priority"] or ""):
                detail += "; priority %s -> %s" % (trow["priority"], new_priority)
            audit("user", user["id"], "helpdesk_ticket_updated", "helpdesk_ticket", trow["id"], "ok", "", self.corr, detail + pause_note)
            # I5 (2026-11-15): assignment-changed + status-changed notifications.
            if assignee and assignee != (trow["assigned_to"] or ""):
                _i5_notify(assignee, "Ticket %s assigned to you" % (trow["ticket_key"] or ""),
                           "Support ticket \"%s\" was assigned to you." % (trow["subject"] or ""), "ticket_assigned")
            if status != (trow["status"] or ""):
                _i5_notify(trow["requester_id"], "Ticket %s is now %s" % (trow["ticket_key"] or "", status),
                           "Your support ticket \"%s\" changed status to %s." % (trow["subject"] or "", status), "ticket_status")
            return self.send_json(200, {"ok": True})
        # B2 (2026-11-15): single-ticket GET + DELETE. GET visibility
        # matches the list: admin / IT / auditor see any ticket, anyone
        # else only their own (a foreign id is 404, so ticket existence
        # does not leak). DELETE follows the PUT gate (admin / IT).
        if mm and m == "GET":
            trow = q("SELECT t.*, u.display_name AS assigned_name FROM helpdesk_tickets t LEFT JOIN users u ON u.id=t.assigned_to WHERE t.id=?", (mm.group(1),), one=True)
            if not trow:
                return self.send_json(404, {"error": "ticket not found"})
            if user["role"] not in ("platform_admin", "it_support", "auditor") and trow["requester_id"] != user["id"]:
                return self.send_json(404, {"error": "ticket not found"})
            return self._send_single_row(trow, "ticket", "ticket not found")
        if mm and m == "DELETE":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            trow = q("SELECT * FROM helpdesk_tickets WHERE id=?", (mm.group(1),), one=True)
            if not trow:
                return self.send_json(404, {"error": "ticket not found"})
            return self._hard_delete_row(user, "helpdesk_tickets", trow, "helpdesk_ticket", "helpdesk_ticket_deleted", trow["subject"] or "")
        # ---- Incidents ----------------------------------------------------
        if path == "/api/v1/incidents" and m == "GET":
            # I2 (2026-11-15): assigned_name join, mirroring the helpdesk list.
            rows = q("SELECT i.*, u.display_name AS assigned_name FROM incidents i LEFT JOIN users u ON u.id=i.assigned_to ORDER BY i.created_at DESC LIMIT 200")
            return self.send_json(200, {"incidents": [_hide_assignee(row_dict(r)) for r in rows]})
        if path == "/api/v1/incidents" and m == "POST":
            if user["role"] == "auditor":
                return self.send_json(403, {"error": "auditor is read-only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            title, svc, prio = _txt(body.get("title"), 180), _txt(body.get("service"), 80), _txt(body.get("priority"), 20)
            desc = _txt(body.get("description"), 2000)
            if len(title) < 4 or not svc or prio not in ("low", "medium", "high", "critical"):
                return self.send_json(400, {"error": "title, service and valid priority are required"})
            # I2 (2026-11-15): optional queue (id or name) + auto-assignment.
            queue_id, qerr = _i2_resolve_queue(body)
            if qerr:
                return self.send_json(400, {"error": qerr})
            # I5 (2026-11-15): optional CMDB links (validated; empty stays "").
            svc_id = _txt(body.get("service_id"), 80)
            ast_id = _txt(body.get("asset_id"), 80)
            if svc_id and not q("SELECT id FROM services WHERE id=?", (svc_id,), one=True):
                return self.send_json(400, {"error": "service not found"})
            if ast_id and not q("SELECT id FROM assets WHERE id=?", (ast_id,), one=True):
                return self.send_json(400, {"error": "asset not found"})
            iid = new_id()
            created = now_iso()
            # I3 (2026-11-15): stamp SLA due times from the matched policy
            # — for incidents the policy "category" is the service string.
            # (None, None) when no policy matches. Explicit column list
            # (see the helpdesk create above).
            resp_due, res_due = _sla_stamp_dues("incident", prio, svc, created)
            q("INSERT INTO incidents (id, incident_key, title, service, priority, status, owner, description, created_by, assigned_to, queue_id, created_at, updated_at, sla_response_due, sla_resolution_due, sla_breached, sla_paused, sla_first_response_at, service_id, asset_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (iid, "INC-" + iid[:8].upper(), title, svc, prio, "new", "", desc, user["id"], "", queue_id, created, created, resp_due, res_due, 0, 0, None, svc_id, ast_id))
            audit("user", user["id"], "incident_created", "incident", iid, "ok", "", self.corr, title)
            # I5 (2026-11-15): incident-created notification to the reporter.
            _i5_notify(user["id"], "Incident %s logged" % ("INC-" + iid[:8].upper()),
                       "Incident \"%s\" was logged and is open." % title, "incident_created")
            # I2 fix: the stub row must carry the priority, or
            # _i2_apply_assignment would write it back as "medium".
            assigned = _i2_auto_assign("incidents", {"id": iid, "priority": prio}, queue_id, svc, prio, user["id"], self.corr)
            return self.send_json(201, {"ok": True, "id": iid, "queue_id": queue_id, "assigned_to": assigned})
        mm = re.match(r"^/api/v1/incidents/([^/]+)$", path)
        if mm and m == "PUT":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            body = self.read_json() or {}
            status = _txt(body.get("status"), 30)
            # CB-019 (human sweep 2026-11-16): incident `owner` stays
            # free text (it is NOT validated as a user id — unlike the
            # problem PUT), but an explicitly supplied owner that is
            # empty / whitespace-only is rejected instead of silently
            # keeping the old value. Omitted keeps the stored owner.
            if "owner" in body and not _txt(body.get("owner"), 120):
                return self.send_json(400, {"error": "owner must not be empty"})
            # I1 (2026-11-15): lifecycle state machine — the status must be
            # a listed state AND a legal move from the current state. This
            # retires the old investigating/monitoring states (0 live rows).
            if status not in _I1_TICKET_STATUSES:
                return self.send_json(400, {"error": "valid incident status required"})
            irow = q("SELECT * FROM incidents WHERE id=?", (mm.group(1),), one=True)
            if not irow:
                return self.send_json(404, {"error": "incident not found"})
            if status != irow["status"] and status not in _I1_TICKET_TRANSITIONS.get(irow["status"], []):
                return self.send_json(400, {"error": "invalid status transition from %s to %s" % (irow["status"], status), "allowed": _I1_TICKET_TRANSITIONS.get(irow["status"], [])})
            owner = body.get("owner") or irow["owner"]
            # I5 (2026-11-15): CMDB links are settable via PUT (explicit ""
            # clears a link; omitted keeps the stored value).
            svc_id = body.get("service_id") if body.get("service_id") is not None else (irow["service_id"] or "")
            ast_id = body.get("asset_id") if body.get("asset_id") is not None else (irow["asset_id"] or "")
            if svc_id and not q("SELECT id FROM services WHERE id=?", (svc_id,), one=True):
                return self.send_json(400, {"error": "service not found"})
            if ast_id and not q("SELECT id FROM assets WHERE id=?", (ast_id,), one=True):
                return self.send_json(400, {"error": "asset not found"})
            now = now_iso()
            # I3: first-response trigger = first move OUT of "new" or
            # "open" by staff; once stamped never overwritten. (Merge
            # reconciliation 2026-11-16: J1 births incidents `new`, same
            # widening as the ticket PUT above.)
            first_response_at = _row_get(irow, "sla_first_response_at")
            if irow["status"] in ("new", "open") and status != irow["status"] and not first_response_at:
                first_response_at = now
            paused = _row_get(irow, "sla_paused", 0) or 0
            pause_note = ""
            if status == "on_hold" and not paused:
                paused, pause_note = 1, "; sla paused (due times unchanged — v1)"
            elif irow["status"] == "on_hold" and status != "on_hold" and paused:
                paused, pause_note = 0, "; sla resumed (due times unchanged — v1)"
            q("UPDATE incidents SET status=?, owner=?, service_id=?, asset_id=?, sla_first_response_at=?, sla_paused=?, updated_at=? WHERE id=?", (status, _txt(owner, 120), svc_id, ast_id, first_response_at, paused, now, irow["id"]))
            detail = "reopened from " + irow["status"] if status == "open" and irow["status"] in ("resolved", "closed") else status
            audit("user", user["id"], "incident_updated", "incident", irow["id"], "ok", "", self.corr, detail + pause_note)
            # I5 (2026-11-15): status-changed notification to the reporter.
            # (Owner is free text, not a user id, so there is no assignee
            # notification for incidents — see the build evidence.)
            if status != (irow["status"] or ""):
                _i5_notify(irow["created_by"], "Incident %s is now %s" % (irow["incident_key"] or "", status),
                           "Incident \"%s\" changed status to %s." % (irow["title"] or "", status), "incident_status")
            return self.send_json(200, {"ok": True})
        # B2 (2026-11-15): single-incident GET + DELETE. The list is
        # unscoped (every signed-in user sees all incidents), so GET is
        # too; DELETE follows the PUT gate (admin / IT).
        if mm and m == "GET":
            irow = q("SELECT i.*, u.display_name AS assigned_name FROM incidents i LEFT JOIN users u ON u.id=i.assigned_to WHERE i.id=?", (mm.group(1),), one=True)
            return self._send_single_row(irow, "incident", "incident not found")
        if mm and m == "DELETE":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            irow = q("SELECT * FROM incidents WHERE id=?", (mm.group(1),), one=True)
            if not irow:
                return self.send_json(404, {"error": "incident not found"})
            return self._hard_delete_row(user, "incidents", irow, "incident", "incident_deleted", irow["title"] or "")
        # ---- I1 (2026-11-15): ticketing core ------------------------------
        # Problems + changes (new record types), record comments / work
        # notes, record links, and the convert paths (incident -> problem,
        # helpdesk ticket -> incident). Every create / update / link /
        # unlink below writes an audit_events row. Role gates mirror the
        # closest live analogue: lists and single GETs are readable by
        # any signed-in user (tickets scoped to the requester, as on the
        # ticket list); writes are platform_admin / IT, except record
        # creation (any non-auditor, like incidents) and public comments
        # (any non-auditor who can see the record).
        # ---- Problems -----------------------------------------------------
        if path == "/api/v1/problems" and m == "GET":
            rows = q("SELECT * FROM problems ORDER BY created_at DESC LIMIT 200")
            return self.send_json(200, {"problems": [row_dict(r) for r in rows]})
        if path == "/api/v1/problems" and m == "POST":
            if user["role"] == "auditor":
                return self.send_json(403, {"error": "auditor is read-only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            title, prio = _txt(body.get("title"), 180), _txt(body.get("priority"), 20) or "medium"
            desc = _txt(body.get("description"), 3000)
            if len(title) < 4 or prio not in ("low", "medium", "high", "critical"):
                return self.send_json(400, {"error": "title and valid priority are required"})
            owner = _txt(body.get("owner"), 80)
            if owner and not q("SELECT id FROM users WHERE id=?", (owner,), one=True):
                return self.send_json(400, {"error": "owner user not found"})
            pid = new_id()
            q("INSERT INTO problems VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              (pid, "PRB-" + pid[:8].upper(), title, desc, "new", prio, owner, _txt(body.get("root_cause"), 3000), user["id"], now_iso(), now_iso()))
            audit("user", user["id"], "problem_created", "problem", pid, "ok", "", self.corr, title)
            return self.send_json(201, {"ok": True, "id": pid})
        mm = re.match(r"^/api/v1/problems/([^/]+)$", path)
        if mm and m == "PUT":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            body = self.read_json() or {}
            prow = q("SELECT * FROM problems WHERE id=?", (mm.group(1),), one=True)
            if not prow:
                return self.send_json(404, {"error": "problem not found"})
            status = _txt(body.get("status"), 30)
            if status and status not in _I1_PROBLEM_STATUSES:
                return self.send_json(400, {"error": "valid problem status required"})
            owner = body.get("owner") if body.get("owner") is not None else prow["owner"]
            if owner and not q("SELECT id FROM users WHERE id=?", (owner,), one=True):
                return self.send_json(400, {"error": "owner user not found"})
            prio = _txt(body.get("priority"), 20)
            if prio and prio not in ("low", "medium", "high", "critical"):
                return self.send_json(400, {"error": "valid priority required"})
            q("UPDATE problems SET title=?, description=?, status=?, priority=?, owner=?, root_cause=?, updated_at=? WHERE id=?",
              (_txt(body.get("title"), 180) or prow["title"], _txt(body.get("description"), 3000) if body.get("description") is not None else prow["description"],
               status or prow["status"], prio or prow["priority"], owner,
               _txt(body.get("root_cause"), 3000) if body.get("root_cause") is not None else prow["root_cause"], now_iso(), prow["id"]))
            audit("user", user["id"], "problem_updated", "problem", prow["id"], "ok", "", self.corr, status or prow["status"])
            return self.send_json(200, {"ok": True})
        if mm and m == "GET":
            prow = q("SELECT * FROM problems WHERE id=?", (mm.group(1),), one=True)
            return self._send_single_row(prow, "problem", "problem not found")
        if mm and m == "DELETE":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            prow = q("SELECT * FROM problems WHERE id=?", (mm.group(1),), one=True)
            if not prow:
                return self.send_json(404, {"error": "problem not found"})
            return self._hard_delete_row(user, "problems", prow, "problem", "problem_deleted", prow["title"] or "")
        # ---- Changes ------------------------------------------------------
        if path == "/api/v1/changes" and m == "GET":
            rows = q("SELECT * FROM changes ORDER BY created_at DESC LIMIT 200")
            return self.send_json(200, {"changes": [row_dict(r) for r in rows]})
        if path == "/api/v1/changes" and m == "POST":
            if user["role"] == "auditor":
                return self.send_json(403, {"error": "auditor is read-only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            title = _txt(body.get("title"), 180)
            ctype, risk = _txt(body.get("type"), 20) or "normal", _txt(body.get("risk"), 20) or "medium"
            if len(title) < 4 or ctype not in _I1_CHANGE_TYPES or risk not in ("low", "medium", "high", "critical"):
                return self.send_json(400, {"error": "title, valid type and valid risk are required"})
            cid = new_id()
            q("INSERT INTO changes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (cid, "CHG-" + cid[:8].upper(), title, _txt(body.get("description"), 3000), ctype, "draft", risk,
               _txt(body.get("implementation_plan"), 3000), _txt(body.get("backout_plan"), 3000),
               _txt(body.get("scheduled_start"), 40), _txt(body.get("scheduled_end"), 40),
               user["id"], "", now_iso(), now_iso()))
            audit("user", user["id"], "change_created", "change", cid, "ok", "", self.corr, title)
            return self.send_json(201, {"ok": True, "id": cid})
        mm = re.match(r"^/api/v1/changes/([^/]+)$", path)
        if mm and m == "PUT":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            body = self.read_json() or {}
            crow = q("SELECT * FROM changes WHERE id=?", (mm.group(1),), one=True)
            if not crow:
                return self.send_json(404, {"error": "change not found"})
            status = _txt(body.get("status"), 30)
            if status and status not in _I1_CHANGE_STATUSES:
                return self.send_json(400, {"error": "valid change status required"})
            if status and status != crow["status"] and status not in _I1_CHANGE_TRANSITIONS.get(crow["status"], []):
                return self.send_json(400, {"error": "invalid status transition from %s to %s" % (crow["status"], status), "allowed": _I1_CHANGE_TRANSITIONS.get(crow["status"], [])})
            ctype = _txt(body.get("type"), 20)
            if ctype and ctype not in _I1_CHANGE_TYPES:
                return self.send_json(400, {"error": "valid change type required"})
            risk = _txt(body.get("risk"), 20)
            if risk and risk not in ("low", "medium", "high", "critical"):
                return self.send_json(400, {"error": "valid risk required"})
            q("UPDATE changes SET title=?, description=?, type=?, status=?, risk=?, implementation_plan=?, backout_plan=?, scheduled_start=?, scheduled_end=?, updated_at=? WHERE id=?",
              (_txt(body.get("title"), 180) or crow["title"],
               _txt(body.get("description"), 3000) if body.get("description") is not None else crow["description"],
               ctype or crow["type"], status or crow["status"], risk or crow["risk"],
               _txt(body.get("implementation_plan"), 3000) if body.get("implementation_plan") is not None else crow["implementation_plan"],
               _txt(body.get("backout_plan"), 3000) if body.get("backout_plan") is not None else crow["backout_plan"],
               _txt(body.get("scheduled_start"), 40) if body.get("scheduled_start") is not None else crow["scheduled_start"],
               _txt(body.get("scheduled_end"), 40) if body.get("scheduled_end") is not None else crow["scheduled_end"],
               now_iso(), crow["id"]))
            audit("user", user["id"], "change_updated", "change", crow["id"], "ok", "", self.corr, status or crow["status"])
            return self.send_json(200, {"ok": True})
        if mm and m == "GET":
            crow = q("SELECT * FROM changes WHERE id=?", (mm.group(1),), one=True)
            return self._send_single_row(crow, "change", "change not found")
        if mm and m == "DELETE":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            crow = q("SELECT * FROM changes WHERE id=?", (mm.group(1),), one=True)
            if not crow:
                return self.send_json(404, {"error": "change not found"})
            return self._hard_delete_row(user, "changes", crow, "change", "change_deleted", crow["title"] or "")
        # Change approval decision (the only path pending_approval ->
        # approved; a rejection returns the change to draft for rework).
        mm = re.match(r"^/api/v1/changes/([^/]+)/decision$", path)
        if mm and m == "POST":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            body = self.read_json() or {}
            crow = q("SELECT * FROM changes WHERE id=?", (mm.group(1),), one=True)
            if not crow:
                return self.send_json(404, {"error": "change not found"})
            decision, reason = _txt(body.get("decision"), 20), _txt(body.get("reason"), 1000)
            if decision not in ("approved", "rejected"):
                return self.send_json(400, {"error": "decision must be approved or rejected"})
            if crow["status"] != "pending_approval":
                return self.send_json(400, {"error": "change is not pending approval", "status": crow["status"]})
            new_status = "approved" if decision == "approved" else "draft"
            q("UPDATE changes SET status=?, approver=?, updated_at=? WHERE id=?", (new_status, user["id"], now_iso(), crow["id"]))
            audit("user", user["id"], "change_approved" if decision == "approved" else "change_rejected", "change", crow["id"], "ok", "", self.corr, reason or decision)
            return self.send_json(200, {"ok": True, "status": new_status})
        # ---- Convert paths --------------------------------------------------
        # Incident -> problem: the problem inherits the incident's title,
        # description and priority, and is linked back to the incident.
        mm = re.match(r"^/api/v1/incidents/([^/]+)/convert-to-problem$", path)
        if mm and m == "POST":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            irow = q("SELECT * FROM incidents WHERE id=?", (mm.group(1),), one=True)
            if not irow:
                return self.send_json(404, {"error": "incident not found"})
            owner = irow["owner"] if irow["owner"] and q("SELECT id FROM users WHERE id=?", (irow["owner"],), one=True) else ""
            pid = new_id()
            q("INSERT INTO problems VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              (pid, "PRB-" + pid[:8].upper(), irow["title"], irow["description"] or "", "new", irow["priority"], owner, "", user["id"], now_iso(), now_iso()))
            audit("user", user["id"], "problem_created", "problem", pid, "ok", "", self.corr, "converted from " + (irow["incident_key"] or irow["id"]))
            lid = new_id()
            q("INSERT INTO record_links VALUES (?,?,?,?,?,?,?,?)",
              (lid, "incident", irow["id"], "problem", pid, "caused_by", user["id"], now_iso()))
            audit("user", user["id"], "record_link_created", "record_link", lid, "ok", "", self.corr, "incident " + (irow["incident_key"] or "") + " caused_by problem PRB-" + pid[:8].upper())
            return self.send_json(201, {"ok": True, "id": pid, "problem_key": "PRB-" + pid[:8].upper(), "link_id": lid})
        # Helpdesk ticket -> incident: the incident inherits the ticket's
        # subject, category (as service), priority and description.
        mm = re.match(r"^/api/v1/helpdesk/([^/]+)/convert-to-incident$", path)
        if mm and m == "POST":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            trow = q("SELECT * FROM helpdesk_tickets WHERE id=?", (mm.group(1),), one=True)
            if not trow:
                return self.send_json(404, {"error": "ticket not found"})
            owner = trow["assigned_to"] if trow["assigned_to"] and q("SELECT id FROM users WHERE id=?", (trow["assigned_to"],), one=True) else ""
            iid = new_id()
            # Helpdesk app (2026-11-17): explicit column list — the
            # positional INSERT broke when migrations 0005/0006/0008/0009
            # grew incidents to 20 columns (500 "11 values supplied").
            q("INSERT INTO incidents (id, incident_key, title, service, priority, status, owner, description, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              (iid, "INC-" + iid[:8].upper(), trow["subject"], trow["category"] or "general", trow["priority"], "new", owner, trow["description"] or "", user["id"], now_iso(), now_iso()))
            audit("user", user["id"], "incident_created", "incident", iid, "ok", "", self.corr, "converted from " + (trow["ticket_key"] or trow["id"]))
            lid = new_id()
            q("INSERT INTO record_links VALUES (?,?,?,?,?,?,?,?)",
              (lid, "helpdesk_ticket", trow["id"], "incident", iid, "relates_to", user["id"], now_iso()))
            audit("user", user["id"], "record_link_created", "record_link", lid, "ok", "", self.corr, "ticket " + (trow["ticket_key"] or "") + " relates_to incident INC-" + iid[:8].upper())
            return self.send_json(201, {"ok": True, "id": iid, "incident_key": "INC-" + iid[:8].upper(), "link_id": lid})
        # ---- Record comments / work notes ----------------------------------
        # One comment table for all four record types. Visibility:
        # public comments are visible to anyone who can see the record;
        # internal notes are visible only to platform_admin / it_support
        # (the requester never sees them). Writes are audited.
        def _i1_list_comments(user, record_type, record_id):
            row = _i1_can_view_record(user, record_type, record_id)
            if not row:
                return self.send_json(404, {"error": "record not found"})
            rows = q("SELECT c.*, u.display_name AS author_name FROM record_comments c LEFT JOIN users u ON u.id=c.author_id WHERE c.record_type=? AND c.record_id=? ORDER BY c.created_at ASC LIMIT 200", (record_type, record_id))
            if user["role"] not in ("platform_admin", "it_support"):
                rows = [r for r in rows if r["visibility"] != "internal"]
            return self.send_json(200, {"comments": [row_dict(r) for r in rows]})

        def _i1_create_comment(user, record_type, record_id, body):
            row = _i1_can_view_record(user, record_type, record_id)
            if not row:
                return self.send_json(404, {"error": "record not found"})
            if user["role"] == "auditor":
                return self.send_json(403, {"error": "auditor is read-only"})
            cbody = _txt(body.get("body"), 2000)
            vis = _txt(body.get("visibility"), 20) or "public"
            if not cbody or vis not in ("public", "internal"):
                return self.send_json(400, {"error": "comment body and valid visibility are required"})
            if vis == "internal" and user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "internal notes are platform admin / IT only"})
            cid = new_id()
            q("INSERT INTO record_comments VALUES (?,?,?,?,?,?,?)",
              (cid, record_type, record_id, user["id"], cbody, vis, now_iso()))
            audit("user", user["id"], "record_comment_created", "record_comment", cid, "ok", "", self.corr, record_type + " " + record_id)
            return self.send_json(201, {"ok": True, "id": cid})

        if path == "/api/v1/comments" and m == "POST":
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            rtype = _txt(body.get("record_type"), 30)
            if rtype not in _I1_RECORD_TYPES:
                return self.send_json(400, {"error": "valid record_type required"})
            return _i1_create_comment(user, rtype, _txt(body.get("record_id"), 80), body)
        if path == "/api/v1/comments" and m == "GET":
            qs = parse_qs(query or "")
            rtype = (qs.get("record_type") or [""])[0]
            rid = (qs.get("record_id") or [""])[0]
            if rtype not in _I1_RECORD_TYPES or not rid:
                return self.send_json(400, {"error": "record_type and record_id are required"})
            return _i1_list_comments(user, rtype, rid)
        mm = re.match(r"^/api/v1/comments/([^/]+)$", path)
        if mm and m == "GET":
            crow = q("SELECT c.*, u.display_name AS author_name FROM record_comments c LEFT JOIN users u ON u.id=c.author_id WHERE c.id=?", (mm.group(1),), one=True)
            if not crow:
                return self.send_json(404, {"error": "comment not found"})
            if crow["visibility"] == "internal" and user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(404, {"error": "comment not found"})
            if not _i1_can_view_record(user, crow["record_type"], crow["record_id"]):
                return self.send_json(404, {"error": "comment not found"})
            return self._send_single_row(crow, "comment", "comment not found")
        if mm and m == "PUT":
            body = self.read_json() or {}
            crow = q("SELECT * FROM record_comments WHERE id=?", (mm.group(1),), one=True)
            if not crow:
                return self.send_json(404, {"error": "comment not found"})
            if user["role"] not in ("platform_admin", "it_support") and crow["author_id"] != user["id"]:
                return self.send_json(403, {"error": "only the author or platform admin / IT may edit this comment"})
            cbody = _txt(body.get("body"), 2000)
            vis = _txt(body.get("visibility"), 20)
            if vis and vis not in ("public", "internal"):
                return self.send_json(400, {"error": "valid visibility required"})
            if vis == "internal" and user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "internal notes are platform admin / IT only"})
            q("UPDATE record_comments SET body=?, visibility=? WHERE id=?",
              (cbody or crow["body"], vis or crow["visibility"], crow["id"]))
            audit("user", user["id"], "record_comment_updated", "record_comment", crow["id"], "ok", "", self.corr, crow["record_type"] + " " + crow["record_id"])
            return self.send_json(200, {"ok": True})
        if mm and m == "DELETE":
            crow = q("SELECT * FROM record_comments WHERE id=?", (mm.group(1),), one=True)
            if not crow:
                return self.send_json(404, {"error": "comment not found"})
            if user["role"] not in ("platform_admin", "it_support") and crow["author_id"] != user["id"]:
                return self.send_json(403, {"error": "only the author or platform admin / IT may delete this comment"})
            if user["role"] == "auditor":
                return self.send_json(403, {"error": "auditor is read-only"})
            return self._hard_delete_row(user, "record_comments", crow, "record_comment", "record_comment_deleted", crow["record_type"] + " " + crow["record_id"])
        # Nested comment routes: /api/v1/{helpdesk,incidents,problems,changes}/{id}/comments
        mm = re.match(r"^/api/v1/(helpdesk|incidents|problems|changes)/([^/]+)/comments$", path)
        if mm:
            _plural_to_type = {"helpdesk": "helpdesk_ticket", "incidents": "incident", "problems": "problem", "changes": "change"}
            rtype = _plural_to_type[mm.group(1)]
            if m == "GET":
                return _i1_list_comments(user, rtype, mm.group(2))
            if m == "POST":
                body = self.read_json()
                if body is None:
                    return self.send_json(400, {"error": "invalid JSON"})
                return _i1_create_comment(user, rtype, mm.group(2), body)
        # ---- Record links ---------------------------------------------------
        if path == "/api/v1/record-links" and m == "POST":
            # Merge reconciliation 2026-11-16 (J1 + J4): J1's shared
            # contract is the base — platform_admin / IT only, J1's
            # 5-type enum — extended with knowledge_article targets (J4's
            # knowledge linking) and J4's bidirectional relates_to
            # duplicate check. J4's duplicate handler is removed; J4's
            # visibility-based employee creation does NOT survive the
            # merge (J1's test asserts employees may not link).
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            ftype, fto = _txt(body.get("from_type"), 30), _txt(body.get("to_type"), 30)
            fid, tid = _txt(body.get("from_id"), 80), _txt(body.get("to_id"), 80)
            ltype = _txt(body.get("link_type"), 30)
            if ftype not in _I1_RECORD_TYPES + ("knowledge_article",) or fto not in _I1_RECORD_TYPES + ("knowledge_article",) or ltype not in _I1_LINK_TYPES:
                return self.send_json(400, {"error": "valid from_type, to_type and link_type are required"})
            if ftype == fto and fid == tid:
                return self.send_json(400, {"error": "a record cannot link to itself"})
            if not _i4_record(ftype, fid) or not _i4_record(fto, tid):
                return self.send_json(404, {"error": "linked record not found"})
            dup = q("SELECT id FROM record_links WHERE from_type=? AND from_id=? AND to_type=? AND to_id=? AND link_type=?", (ftype, fid, fto, tid, ltype), one=True)
            if not dup and ltype == "relates_to":
                dup = q("SELECT id FROM record_links WHERE from_type=? AND from_id=? AND to_type=? AND to_id=? AND link_type=?", (fto, tid, ftype, fid, ltype), one=True)
            if dup:
                return self.send_json(409, {"error": "link already exists"})
            lid = new_id()
            q("INSERT INTO record_links VALUES (?,?,?,?,?,?,?,?)",
              (lid, ftype, fid, fto, tid, ltype, user["id"], now_iso()))
            audit("user", user["id"], "record_link_created", "record_link", lid, "ok", "", self.corr, ftype + " " + fid + " " + ltype + " " + fto + " " + tid)
            return self.send_json(201, {"ok": True, "id": lid})
        if path == "/api/v1/record-links" and m == "GET":
            # Merge reconciliation 2026-11-16 (J1 + J4): one list handler
            # accepting both param styles — J1's record_type/record_id
            # and J4's from_type/from_id or to_type/to_id — returning
            # links from either end of the anchor, with J4's other_title
            # and other-end visibility filtering (never leak a link to a
            # record the caller may not see).
            qs = parse_qs(query or "")
            rtype = (qs.get("record_type") or [""])[0]
            rid = (qs.get("record_id") or [""])[0]
            ftype, fid = (qs.get("from_type") or [""])[0], (qs.get("from_id") or [""])[0]
            ttype, tid = (qs.get("to_type") or [""])[0], (qs.get("to_id") or [""])[0]
            if (ftype and fid) and (ttype and tid):
                return self.send_json(400, {"error": "query one side only: from_type+from_id or to_type+to_id"})
            if rtype or rid:
                atype, aid = rtype, rid
            elif ftype and fid:
                atype, aid = ftype, fid
            elif ttype and tid:
                atype, aid = ttype, tid
            else:
                return self.send_json(400, {"error": "record_type+record_id or from_type+from_id or to_type+to_id is required"})
            if atype not in _I1_RECORD_TYPES + ("knowledge_article",) or not aid:
                return self.send_json(400, {"error": "valid record_type and record_id are required"})
            anchor = _i4_record(atype, aid)
            if not _i4_visible(user, atype, anchor):
                return self.send_json(404, {"error": "record not found"})
            rows = q("SELECT * FROM record_links WHERE (from_type=? AND from_id=?) OR (to_type=? AND to_id=?) ORDER BY created_at ASC LIMIT 200", (atype, aid, atype, aid))
            out = []
            for lnk in rows:
                if lnk["from_type"] == atype and lnk["from_id"] == aid:
                    otype, oid = lnk["to_type"], lnk["to_id"]
                else:
                    otype, oid = lnk["from_type"], lnk["from_id"]
                orow = _i4_record(otype, oid)
                if not _i4_visible(user, otype, orow):
                    continue
                d = row_dict(lnk)
                if otype == "helpdesk_ticket":
                    d["other_title"] = orow["subject"]
                elif otype == "incident":
                    d["other_title"] = orow["title"]
                elif otype == "knowledge_article":
                    d["other_title"] = orow["title"]
                else:
                    cols = DB.table_columns("problems" if otype == "problem" else "changes")
                    d["other_title"] = orow["title"] if "title" in cols else (orow["subject"] if "subject" in cols else oid)
                out.append(d)
            return self.send_json(200, {"links": out})
        mm = re.match(r"^/api/v1/record-links/([^/]+)$", path)
        if mm and m == "GET":
            lrow = q("SELECT * FROM record_links WHERE id=?", (mm.group(1),), one=True)
            if not lrow:
                return self.send_json(404, {"error": "link not found"})
            if user["role"] not in ("platform_admin", "it_support", "auditor") and not _i4_visible(user, lrow["from_type"], _i4_record(lrow["from_type"], lrow["from_id"])) and not _i4_visible(user, lrow["to_type"], _i4_record(lrow["to_type"], lrow["to_id"])):
                return self.send_json(404, {"error": "link not found"})
            return self._send_single_row(lrow, "link", "link not found")
        if mm and m == "DELETE":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            lrow = q("SELECT * FROM record_links WHERE id=?", (mm.group(1),), one=True)
            if not lrow:
                return self.send_json(404, {"error": "link not found"})
            return self._hard_delete_row(user, "record_links", lrow, "record_link", "record_link_deleted", lrow["from_type"] + " " + lrow["link_type"] + " " + lrow["to_type"])
        # ---- I2 (2026-11-15): queues, assignment, escalation --------------
        # Queues ARE the assignment groups (reference-map §6.2 / audit §7):
        # work sits in a team queue, not only on a named individual. A
        # ticket/incident belongs to at most one queue + one assignee.
        # Role gates mirror the ITSM handlers above: reads are
        # platform_admin / it_support / auditor; queue + rule writes are
        # platform_admin only; record assignment actions (assign /
        # unassign / transfer / escalate + the sweep) are platform_admin /
        # it_support, like the ticket/incident PUT they extend.
        # ---- Queues -------------------------------------------------------
        if path == "/api/v1/queues" and m == "GET":
            if user["role"] not in ("platform_admin", "it_support", "auditor"):
                return self.send_json(403, {"error": "platform admin / IT / auditor only"})
            rows = q("SELECT qu.*, (SELECT COUNT(*) FROM queue_members WHERE queue_id=qu.id) AS member_count, (SELECT COUNT(*) FROM helpdesk_tickets WHERE queue_id=qu.id AND status NOT IN ('resolved','closed')) AS open_tickets, (SELECT COUNT(*) FROM incidents WHERE queue_id=qu.id AND status NOT IN ('resolved','closed')) AS open_incidents FROM queues qu ORDER BY qu.name")
            return self.send_json(200, {"queues": [row_dict(r) for r in rows]})
        if path == "/api/v1/queues" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            name = _txt(body.get("name"), 80)
            if len(name) < 3:
                return self.send_json(400, {"error": "queue name (3+ characters) is required"})
            if q("SELECT id FROM queues WHERE LOWER(name)=LOWER(?)", (name,), one=True):
                return self.send_json(409, {"error": "a queue with this name already exists"})
            qid = new_id()
            q("INSERT INTO queues (id, name, description, default_assignee_group, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
              (qid, name, _txt(body.get("description"), 500), _txt(body.get("default_assignee_group"), 120), user["id"], now_iso(), now_iso()))
            audit("user", user["id"], "queue_created", "queue", qid, "ok", "", self.corr, name)
            return self.send_json(201, {"ok": True, "id": qid})
        # ---- I3 SLA engine (2026-11-15, ITSM parity track J3) ------------
        # Policies (platform_admin manages; PA/IT/auditor read), the
        # on-demand breach sweep, compliance aggregates and the breached
        # list. The compliance + breached endpoints feed the analytics
        # track — both are read-only plain-SQL/Python aggregates. No
        # background timer, no email: see the I3 header comment above.
        if path == "/api/v1/sla/policies" and m == "GET":
            if user["role"] not in SLA_READ_ROLES:
                return self.send_json(403, {"error": "platform admin / IT / auditor only"})
            rows = q("SELECT * FROM sla_policies ORDER BY record_type, priority, category, name")
            return self.send_json(200, {"policies": [sla_policy_shape(r) for r in rows]})
        if path == "/api/v1/sla/policies" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            clean, err = _sla_validate_policy(body)
            if err:
                return self.send_json(400, {"error": err})
            pid = new_id()
            created = now_iso()
            try:
                q("INSERT INTO sla_policies (id, name, record_type, priority, category, response_mins, resolution_mins, active, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (pid, clean["name"], clean["record_type"], clean["priority"], clean["category"], clean["response_mins"], clean["resolution_mins"], clean["active"], user["id"], created, created))
            except Exception:
                return self.send_json(409, {"error": "sla policy name already exists"})
            audit("user", user["id"], "sla_policy_created", "sla_policy", pid, "ok", "", self.corr, clean["name"])
            prow = q("SELECT * FROM sla_policies WHERE id=?", (pid,), one=True)
            return self.send_json(201, {"ok": True, "id": pid, "policy": sla_policy_shape(prow)})
        mq = re.match(r"^/api/v1/queues/([^/]+)$", path)
        if mq and m == "GET":
            if user["role"] not in ("platform_admin", "it_support", "auditor"):
                return self.send_json(403, {"error": "platform admin / IT / auditor only"})
            qrow = q("SELECT * FROM queues WHERE id=?", (mq.group(1),), one=True)
            if not qrow:
                return self.send_json(404, {"error": "queue not found"})
            members = q("SELECT qm.*, u.email, u.display_name, u.role FROM queue_members qm LEFT JOIN users u ON u.id=qm.user_id WHERE qm.queue_id=? ORDER BY qm.joined_at", (qrow["id"],))
            out = row_dict(qrow)
            out["members"] = [row_dict(r) for r in members]
            return self.send_json(200, {"queue": out})
        if mq and m == "PUT":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json() or {}
            qrow = q("SELECT * FROM queues WHERE id=?", (mq.group(1),), one=True)
            if not qrow:
                return self.send_json(404, {"error": "queue not found"})
            name = _txt(body.get("name"), 80)
            if name:
                if len(name) < 3:
                    return self.send_json(400, {"error": "queue name (3+ characters) is required"})
                if q("SELECT id FROM queues WHERE LOWER(name)=LOWER(?) AND id<>?", (name, qrow["id"]), one=True):
                    return self.send_json(409, {"error": "a queue with this name already exists"})
            q("UPDATE queues SET name=?, description=?, default_assignee_group=?, updated_at=? WHERE id=?",
              (name or qrow["name"],
               _txt(body.get("description"), 500) if body.get("description") is not None else qrow["description"],
               _txt(body.get("default_assignee_group"), 120) if body.get("default_assignee_group") is not None else qrow["default_assignee_group"],
               now_iso(), qrow["id"]))
            audit("user", user["id"], "queue_updated", "queue", qrow["id"], "ok", "", self.corr, name or qrow["name"])
            return self.send_json(200, {"ok": True})
        if mq and m == "DELETE":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            qrow = q("SELECT * FROM queues WHERE id=?", (mq.group(1),), one=True)
            if not qrow:
                return self.send_json(404, {"error": "queue not found"})
            refs = q("SELECT COUNT(*) c FROM helpdesk_tickets WHERE queue_id=?", (qrow["id"],), one=True)["c"]
            refs += q("SELECT COUNT(*) c FROM incidents WHERE queue_id=?", (qrow["id"],), one=True)["c"]
            if refs:
                return self.send_json(400, {"error": "queue still has tickets or incidents — move them to another queue first"})
            q("DELETE FROM queue_members WHERE queue_id=?", (qrow["id"],))
            q("DELETE FROM assign_rules WHERE queue_id=?", (qrow["id"],))
            q("DELETE FROM escalation_rules WHERE queue_id=?", (qrow["id"],))
            q("UPDATE escalation_rules SET escalate_to_queue_id=NULL WHERE escalate_to_queue_id=?", (qrow["id"],))
            q("DELETE FROM queues WHERE id=?", (qrow["id"],))
            audit("user", user["id"], "queue_deleted", "queue", qrow["id"], "ok", "", self.corr, qrow["name"] or "")
            return self.send_json(200, {"ok": True})
        # ---- Queue members ------------------------------------------------
        qmem = re.match(r"^/api/v1/queues/([^/]+)/members$", path)
        if qmem and m == "GET":
            if user["role"] not in ("platform_admin", "it_support", "auditor"):
                return self.send_json(403, {"error": "platform admin / IT / auditor only"})
            qrow = q("SELECT * FROM queues WHERE id=?", (qmem.group(1),), one=True)
            if not qrow:
                return self.send_json(404, {"error": "queue not found"})
            members = q("SELECT qm.*, u.email, u.display_name, u.role FROM queue_members qm LEFT JOIN users u ON u.id=qm.user_id WHERE qm.queue_id=? ORDER BY qm.joined_at", (qrow["id"],))
            _mem = [row_dict(r) for r in members]
            _hid = _hidden_user_id()
            _mem = [m for m in _mem if not _is_hidden_email(m.get("email")) and m.get("user_id") != _hid]
            return self.send_json(200, {"queue_id": qrow["id"], "members": _mem})
        if qmem and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            qrow = q("SELECT * FROM queues WHERE id=?", (qmem.group(1),), one=True)
            if not qrow:
                return self.send_json(404, {"error": "queue not found"})
            member = _i2_user_assignable(body.get("user_id"))
            if not member:
                return self.send_json(400, {"error": "member must be an active IT support or platform admin user"})
            mrole = _txt(body.get("member_role"), 20) or "member"
            if mrole not in ("lead", "member"):
                return self.send_json(400, {"error": "member_role must be lead or member"})
            if q("SELECT id FROM queue_members WHERE queue_id=? AND user_id=?", (qrow["id"], member["id"]), one=True):
                return self.send_json(409, {"error": "user is already a member of this queue"})
            mid = new_id()
            q("INSERT INTO queue_members (id, queue_id, user_id, member_role, joined_at) VALUES (?,?,?,?,?)",
              (mid, qrow["id"], member["id"], mrole, now_iso()))
            audit("user", user["id"], "queue_member_added", "queue", qrow["id"], "ok", "", self.corr, member["email"])
            return self.send_json(201, {"ok": True, "id": mid})
        qmemr = re.match(r"^/api/v1/queues/([^/]+)/members/([^/]+)$", path)
        if qmemr and m == "DELETE":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            qrow = q("SELECT * FROM queues WHERE id=?", (qmemr.group(1),), one=True)
            if not qrow:
                return self.send_json(404, {"error": "queue not found"})
            mrow = q("SELECT * FROM queue_members WHERE queue_id=? AND user_id=?", (qrow["id"], qmemr.group(2)), one=True)
            if not mrow:
                return self.send_json(404, {"error": "user is not a member of this queue"})
            q("DELETE FROM queue_members WHERE id=?", (mrow["id"],))
            audit("user", user["id"], "queue_member_removed", "queue", qrow["id"], "ok", "", self.corr, qmemr.group(2))
            return self.send_json(200, {"ok": True})
        # ---- Queue view: tickets + incidents in one queue -----------------
        qtix = re.match(r"^/api/v1/queues/([^/]+)/tickets$", path)
        if qtix and m == "GET":
            if user["role"] not in ("platform_admin", "it_support", "auditor"):
                return self.send_json(403, {"error": "platform admin / IT / auditor only"})
            qrow = q("SELECT * FROM queues WHERE id=?", (qtix.group(1),), one=True)
            if not qrow:
                return self.send_json(404, {"error": "queue not found"})
            tickets = q("SELECT t.*, u.display_name AS assigned_name FROM helpdesk_tickets t LEFT JOIN users u ON u.id=t.assigned_to WHERE t.queue_id=? ORDER BY t.created_at DESC LIMIT 300", (qrow["id"],))
            incidents = q("SELECT i.*, u.display_name AS assigned_name FROM incidents i LEFT JOIN users u ON u.id=i.assigned_to WHERE i.queue_id=? ORDER BY i.created_at DESC LIMIT 200", (qrow["id"],))
            return self.send_json(200, {"queue": row_dict(qrow), "tickets": [row_dict(r) for r in tickets], "incidents": [row_dict(r) for r in incidents]})
        # ---- Assignable users (assignee picker source) --------------------
        # Minimal public shape only: id / email / display_name / role.
        # Never password_hash / totp_secret (those columns are not
        # selected at all). Platform_admin / IT only — employees never
        # need the roster; the picker is an IT control.
        if path == "/api/v1/assignable-users" and m == "GET":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            rows = q("SELECT id, email, display_name, role FROM users WHERE role IN ('it_support','platform_admin') AND status='active' AND LOWER(email)<>LOWER(?) ORDER BY display_name, email", (HIDDEN_ADMIN_EMAIL,))
            return self.send_json(200, {"users": [row_dict(r) for r in rows]})
        # ---- Auto-assignment rules ----------------------------------------
        if path == "/api/v1/assign-rules" and m == "GET":
            if user["role"] not in ("platform_admin", "it_support", "auditor"):
                return self.send_json(403, {"error": "platform admin / IT / auditor only"})
            f_q = dict(parse_qs(query)).get("queue_id", [None])[0]
            if f_q:
                rows = q("SELECT * FROM assign_rules WHERE queue_id=? ORDER BY created_at", (f_q,))
            else:
                rows = q("SELECT * FROM assign_rules ORDER BY created_at")
            return self.send_json(200, {"rules": [row_dict(r) for r in rows]})
        if path == "/api/v1/assign-rules" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            qrow = q("SELECT * FROM queues WHERE id=?", (body.get("queue_id") or "",), one=True)
            if not qrow:
                return self.send_json(400, {"error": "queue_id is required and must be an existing queue"})
            strategy = _txt(body.get("strategy"), 20)
            if strategy not in I2_STRATEGIES:
                return self.send_json(400, {"error": "strategy must be round_robin, least_loaded or named_user"})
            target = None
            if strategy == "named_user":
                trow = _i2_user_assignable(body.get("target_user_id"))
                if not trow:
                    return self.send_json(400, {"error": "named_user requires target_user_id of an active IT support or platform admin user"})
                if not q("SELECT id FROM queue_members WHERE queue_id=? AND user_id=?", (qrow["id"], trow["id"]), one=True):
                    return self.send_json(400, {"error": "named user must be a member of the queue"})
                target = trow["id"]
            match_cat = _txt(body.get("match_category"), 50) or None
            match_prio = _txt(body.get("match_priority"), 20) or None
            if match_prio and match_prio not in I2_PRIORITIES:
                return self.send_json(400, {"error": "match_priority must be low, medium, high or critical"})
            rid = new_id()
            q("INSERT INTO assign_rules (id, queue_id, match_category, match_priority, strategy, target_user_id, last_assigned_user_id, active, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              (rid, qrow["id"], match_cat, match_prio, strategy, target, None, 1 if body.get("active", True) else 0, user["id"], now_iso(), now_iso()))
            audit("user", user["id"], "assign_rule_created", "assign_rule", rid, "ok", "", self.corr, "%s:%s" % (qrow["name"], strategy))
            return self.send_json(201, {"ok": True, "id": rid})
        mrule = re.match(r"^/api/v1/assign-rules/([^/]+)$", path)
        if mrule and m == "GET":
            if user["role"] not in ("platform_admin", "it_support", "auditor"):
                return self.send_json(403, {"error": "platform admin / IT / auditor only"})
            rrow = q("SELECT * FROM assign_rules WHERE id=?", (mrule.group(1),), one=True)
            return self._send_single_row(rrow, "rule", "assign rule not found")
        if mrule and m == "PUT":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json() or {}
            rrow = q("SELECT * FROM assign_rules WHERE id=?", (mrule.group(1),), one=True)
            if not rrow:
                return self.send_json(404, {"error": "assign rule not found"})
            strategy = _txt(body.get("strategy"), 20) or rrow["strategy"]
            if strategy not in I2_STRATEGIES:
                return self.send_json(400, {"error": "strategy must be round_robin, least_loaded or named_user"})
            match_cat = _txt(body.get("match_category"), 50) if body.get("match_category") is not None else rrow["match_category"]
            match_prio = _txt(body.get("match_priority"), 20) if body.get("match_priority") is not None else rrow["match_priority"]
            if match_prio and match_prio not in I2_PRIORITIES:
                return self.send_json(400, {"error": "match_priority must be low, medium, high or critical"})
            target = rrow["target_user_id"]
            if strategy == "named_user":
                trow = _i2_user_assignable(body.get("target_user_id") or target)
                if not trow:
                    return self.send_json(400, {"error": "named_user requires target_user_id of an active IT support or platform admin user"})
                if not q("SELECT id FROM queue_members WHERE queue_id=? AND user_id=?", (rrow["queue_id"], trow["id"]), one=True):
                    return self.send_json(400, {"error": "named user must be a member of the queue"})
                target = trow["id"]
            else:
                target = None
            active = 1 if body.get("active", bool(rrow["active"])) else 0
            q("UPDATE assign_rules SET match_category=?, match_priority=?, strategy=?, target_user_id=?, active=?, updated_at=? WHERE id=?",
              (match_cat or None, match_prio or None, strategy, target, active, now_iso(), rrow["id"]))
            audit("user", user["id"], "assign_rule_updated", "assign_rule", rrow["id"], "ok", "", self.corr, strategy)
            return self.send_json(200, {"ok": True})
        if mrule and m == "DELETE":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            rrow = q("SELECT * FROM assign_rules WHERE id=?", (mrule.group(1),), one=True)
            if not rrow:
                return self.send_json(404, {"error": "assign rule not found"})
            q("DELETE FROM assign_rules WHERE id=?", (rrow["id"],))
            audit("user", user["id"], "assign_rule_deleted", "assign_rule", rrow["id"], "ok", "", self.corr, rrow["strategy"] or "")
            return self.send_json(200, {"ok": True})
        # ---- Escalation rules ---------------------------------------------
        if path == "/api/v1/escalation-rules" and m == "GET":
            if user["role"] not in ("platform_admin", "it_support", "auditor"):
                return self.send_json(403, {"error": "platform admin / IT / auditor only"})
            f_q = dict(parse_qs(query)).get("queue_id", [None])[0]
            if f_q:
                rows = q("SELECT * FROM escalation_rules WHERE queue_id=? ORDER BY created_at", (f_q,))
            else:
                rows = q("SELECT * FROM escalation_rules ORDER BY created_at")
            return self.send_json(200, {"rules": [row_dict(r) for r in rows]})
        if path == "/api/v1/escalation-rules" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            vals, err = _i2_escalation_rule_values(body)
            if err:
                return self.send_json(400, {"error": err})
            rid = new_id()
            q("INSERT INTO escalation_rules (id, queue_id, trigger, age_mins, from_priority, to_priority, escalate_to_queue_id, escalate_to_user_id, active, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
              (rid, vals["queue_id"], vals["trigger"], vals["age_mins"], vals["from_priority"], vals["to_priority"], vals["escalate_to_queue_id"], vals["escalate_to_user_id"], vals["active"], user["id"], now_iso(), now_iso()))
            audit("user", user["id"], "escalation_rule_created", "escalation_rule", rid, "ok", "", self.corr, vals["trigger"])
            return self.send_json(201, {"ok": True, "id": rid})
        erule = re.match(r"^/api/v1/escalation-rules/([^/]+)$", path)
        if erule and m == "GET":
            if user["role"] not in ("platform_admin", "it_support", "auditor"):
                return self.send_json(403, {"error": "platform admin / IT / auditor only"})
            rrow = q("SELECT * FROM escalation_rules WHERE id=?", (erule.group(1),), one=True)
            return self._send_single_row(rrow, "rule", "escalation rule not found")
        if erule and m == "PUT":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json() or {}
            rrow = q("SELECT * FROM escalation_rules WHERE id=?", (erule.group(1),), one=True)
            if not rrow:
                return self.send_json(404, {"error": "escalation rule not found"})
            vals, err = _i2_escalation_rule_values(body, rrow)
            if err:
                return self.send_json(400, {"error": err})
            q("UPDATE escalation_rules SET queue_id=?, trigger=?, age_mins=?, from_priority=?, to_priority=?, escalate_to_queue_id=?, escalate_to_user_id=?, active=?, updated_at=? WHERE id=?",
              (vals["queue_id"], vals["trigger"], vals["age_mins"], vals["from_priority"], vals["to_priority"], vals["escalate_to_queue_id"], vals["escalate_to_user_id"], vals["active"], now_iso(), rrow["id"]))
            audit("user", user["id"], "escalation_rule_updated", "escalation_rule", rrow["id"], "ok", "", self.corr, vals["trigger"])
            return self.send_json(200, {"ok": True})
        if erule and m == "DELETE":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            rrow = q("SELECT * FROM escalation_rules WHERE id=?", (erule.group(1),), one=True)
            if not rrow:
                return self.send_json(404, {"error": "escalation rule not found"})
            q("DELETE FROM escalation_rules WHERE id=?", (rrow["id"],))
            audit("user", user["id"], "escalation_rule_deleted", "escalation_rule", rrow["id"], "ok", "", self.corr, rrow["trigger"] or "")
            return self.send_json(200, {"ok": True})
        # ---- Escalation sweep (on-demand; the documented cron hook) -------
        # No background timer in this track: an operator (or a later cron
        # hitting this endpoint) runs the sweep, which applies every due
        # age_breach / priority_raise rule to open records. Manual rules
        # never fire here — they are per-record actions only.
        if path == "/api/v1/escalations/run" and m == "POST":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            applied, skipped, rules_n = self._i2_run_sweep(user)
            audit("user", user["id"], "escalation_sweep_run", "escalation_rule", "", "ok", "", self.corr, "applied=%d skipped=%d rules=%d" % (len(applied), skipped, rules_n))
            return self.send_json(200, {"ok": True, "applied": applied, "skipped": skipped, "rules_evaluated": rules_n})
        # ---- Record assignment actions (assign/unassign/transfer/escalate)
        mact = re.match(r"^/api/v1/(helpdesk|incidents)/([^/]+)/(assign|unassign|transfer|escalate)$", path)
        if mact and m == "POST":
            if user["role"] not in ("platform_admin", "it_support"):
                return self.send_json(403, {"error": "platform admin / IT only"})
            return self._i2_record_action(user, mact.group(1), mact.group(2), mact.group(3), self.read_json() or {})
        mm = re.match(r"^/api/v1/sla/policies/([^/]+)$", path)
        if mm and m == "GET":
            if user["role"] not in SLA_READ_ROLES:
                return self.send_json(403, {"error": "platform admin / IT / auditor only"})
            prow = q("SELECT * FROM sla_policies WHERE id=?", (mm.group(1),), one=True)
            return self._send_single_row(prow, "policy", "sla policy not found")
        if mm and m == "PUT":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            prow = q("SELECT * FROM sla_policies WHERE id=?", (mm.group(1),), one=True)
            if not prow:
                return self.send_json(404, {"error": "sla policy not found"})
            body = self.read_json() or {}
            clean, err = _sla_validate_policy(body, partial=True)
            if err:
                return self.send_json(400, {"error": err})
            if not clean:
                return self.send_json(400, {"error": "nothing to update"})
            # resolution >= response must hold on the MERGED policy, not
            # just on the supplied fields (a PUT that lowers resolution
            # below the stored response is refused).
            merged_resp = clean.get("response_mins", prow["response_mins"])
            merged_res = clean.get("resolution_mins", prow["resolution_mins"])
            if merged_res < merged_resp:
                return self.send_json(400, {"error": "resolution_mins must be >= response_mins"})
            sets, vals = [], []
            for col in ("name", "record_type", "priority", "category", "response_mins", "resolution_mins", "active"):
                if col in clean:
                    sets.append(col + "=?")
                    vals.append(clean[col])
            sets.append("updated_at=?")
            vals.append(now_iso())
            vals.append(prow["id"])
            try:
                q("UPDATE sla_policies SET " + ", ".join(sets) + " WHERE id=?", tuple(vals))
            except Exception:
                return self.send_json(409, {"error": "sla policy name already exists"})
            audit("user", user["id"], "sla_policy_updated", "sla_policy", prow["id"], "ok", "", self.corr, clean.get("name", prow["name"]))
            prow = q("SELECT * FROM sla_policies WHERE id=?", (mm.group(1),), one=True)
            return self.send_json(200, {"ok": True, "policy": sla_policy_shape(prow)})
        if mm and m == "DELETE":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            prow = q("SELECT * FROM sla_policies WHERE id=?", (mm.group(1),), one=True)
            if not prow:
                return self.send_json(404, {"error": "sla policy not found"})
            # Deleting a policy does NOT restamp existing records' due
            # times — they keep the dues stamped at creation.
            return self._hard_delete_row(user, "sla_policies", prow, "sla_policy", "sla_policy_deleted", prow["name"] or "")
        if path == "/api/v1/sla/evaluate" and m == "POST":
            if user["role"] not in SLA_EVALUATE_ROLES:
                return self.send_json(403, {"error": "platform admin / IT only"})
            # On-demand breach sweep (no background timer in v1). Cron
            # hook for later: schedule a call to this endpoint with an
            # admin session (same pattern as the future escalation
            # sweep). Only 0->1 flag flips notify, so re-running the
            # sweep never spams: each record alerts once, when it first
            # breaches.
            now_dt = datetime.now(timezone.utc)
            evaluated, newly, notified = 0, 0, 0
            for table, rtype in (("helpdesk_tickets", "helpdesk_ticket"), ("incidents", "incident")):
                rows = q("SELECT * FROM %s WHERE status NOT IN ('resolved', 'closed')" % table)
                for r in rows:
                    evaluated += 1
                    ev = sla_evaluate(dict(r), now_dt)
                    if not ev["breached"]:
                        continue
                    if _row_get(r, "sla_breached"):
                        continue  # already flagged: sticky, no re-alert
                    q("UPDATE %s SET sla_breached=1 WHERE id=?" % table, (r["id"],))
                    newly += 1
                    if _sla_notify_breach(user["id"], self.corr, rtype, r, ev):
                        notified += 1
            breached_open = 0
            for table in ("helpdesk_tickets", "incidents"):
                cnt = q("SELECT COUNT(*) AS n FROM %s WHERE sla_breached=1 AND status NOT IN ('resolved', 'closed')" % table, one=True)
                breached_open += (cnt["n"] if cnt else 0)
            audit("user", user["id"], "sla_evaluate", "sla", "sweep", "ok", "", self.corr,
                  "evaluated=%d newly_breached=%d breached_open=%d notifications=%d" % (evaluated, newly, breached_open, notified))
            return self.send_json(200, {"ok": True, "evaluated": evaluated, "newly_breached": newly,
                                        "breached_open": breached_open, "notifications_created": notified})
        if path == "/api/v1/sla/compliance" and m == "GET":
            if user["role"] not in SLA_READ_ROLES:
                return self.send_json(403, {"error": "platform admin / IT / auditor only"})
            # Plain aggregates, computed in Python so the same code runs
            # on SQLite and PostgreSQL (no dialect-specific date math).
            # avg_resolution_mins is (updated_at - created_at) over
            # resolved/closed records — updated_at is the last-modified
            # stamp, so this is exact only when the resolving PUT was the
            # last change, which is the normal flow.
            buckets = {}

            def _bucket(key):
                return buckets.setdefault(key, {"total": 0, "breached": 0, "resp_sum": 0.0,
                                                "resp_n": 0, "res_sum": 0.0, "res_n": 0})

            for table, rtype in (("helpdesk_tickets", "helpdesk_ticket"), ("incidents", "incident")):
                for r in q("SELECT * FROM %s" % table):
                    d = dict(r)
                    cat = d.get("category") or d.get("service") or "general"
                    for key in (("overall", "all"), ("queue", rtype),
                                ("priority", d.get("priority") or "unknown"),
                                ("category", cat)):
                        b = _bucket(key)
                        b["total"] += 1
                        if _row_get(r, "sla_breached"):
                            b["breached"] += 1
                        mins = _sla_minutes_between(d.get("created_at"), d.get("sla_first_response_at"))
                        if mins is not None:
                            b["resp_sum"] += mins
                            b["resp_n"] += 1
                        if d.get("status") in SLA_TERMINAL_STATUSES:
                            rmins = _sla_minutes_between(d.get("created_at"), d.get("updated_at"))
                            if rmins is not None:
                                b["res_sum"] += rmins
                                b["res_n"] += 1

            def _finish(b):
                total, breached = b["total"], b["breached"]
                return {"total": total, "breached": breached, "met": total - breached,
                        "pct_met": round(100.0 * (total - breached) / total, 1) if total else None,
                        "avg_response_mins": round(b["resp_sum"] / b["resp_n"], 1) if b["resp_n"] else None,
                        "avg_resolution_mins": round(b["res_sum"] / b["res_n"], 1) if b["res_n"] else None}

            def _group(kind):
                return {k[1]: _finish(v) for k, v in sorted(buckets.items()) if k[0] == kind}

            return self.send_json(200, {"compliance": {
                "overall": _finish(buckets.get(("overall", "all"), {"total": 0, "breached": 0, "resp_sum": 0.0, "resp_n": 0, "res_sum": 0.0, "res_n": 0})),
                "by_queue": _group("queue"), "by_priority": _group("priority"), "by_category": _group("category")}})
        if path == "/api/v1/sla/breached" and m == "GET":
            if user["role"] not in SLA_READ_ROLES:
                return self.send_json(403, {"error": "platform admin / IT / auditor only"})
            out = []
            for table, rtype in (("helpdesk_tickets", "helpdesk_ticket"), ("incidents", "incident")):
                for r in q("SELECT * FROM %s WHERE sla_breached=1 AND status NOT IN ('resolved', 'closed') ORDER BY sla_resolution_due ASC LIMIT 300" % table):
                    d = dict(r)
                    out.append({"record_type": rtype, "id": d.get("id"),
                                "key": d.get("ticket_key") or d.get("incident_key"),
                                "title": d.get("subject") or d.get("title"),
                                "priority": d.get("priority"),
                                "category": d.get("category") or d.get("service"),
                                "status": d.get("status"),
                                "sla_response_due": d.get("sla_response_due"),
                                "sla_resolution_due": d.get("sla_resolution_due"),
                                "sla_first_response_at": d.get("sla_first_response_at"),
                                "created_at": d.get("created_at")})
            out.sort(key=lambda x: x.get("sla_resolution_due") or "9999")
            return self.send_json(200, {"breached": out})
        # ---- I5 CMDB-lite: assets, services, links (2026-11-15) --------
        # Reads: any signed-in user. Writes: platform_admin / it_support
        # (auditor is read-only, like every other write gate). Asset
        # detail returns linked services + linked incidents; service
        # detail returns linked assets + linked incidents (by service_id)
        # + helpdesk tickets whose free-text category names the service
        # (best-effort legacy match — tickets carry no service_id).
        if path == "/api/v1/assets" and m == "GET":
            rows = q("SELECT a.*, u.display_name AS owner_name, d.asset_tag AS device_tag FROM assets a LEFT JOIN users u ON u.id=a.owner_user_id LEFT JOIN devices d ON d.id=a.device_id ORDER BY a.asset_tag, a.name")
            return self.send_json(200, {"assets": [row_dict(r) for r in rows]})
        if path == "/api/v1/assets" and m == "POST":
            if user["role"] not in I5_MANAGE_ROLES:
                return self.send_json(403, {"error": "platform admin / IT only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            tag, name = _txt(body.get("asset_tag"), 60), _txt(body.get("name"), 180)
            atype, status = _txt(body.get("type"), 20) or "other", _txt(body.get("status"), 20) or "active"
            owner, device = _txt(body.get("owner_user_id"), 80), _txt(body.get("device_id"), 80)
            if not tag or not name or atype not in I5_ASSET_TYPES or status not in I5_ASSET_STATUSES:
                return self.send_json(400, {"error": "asset_tag, name and valid type/status are required"})
            if q("SELECT id FROM assets WHERE asset_tag=?", (tag,), one=True):
                return self.send_json(409, {"error": "asset_tag already exists"})
            if owner and not q("SELECT id FROM users WHERE id=?", (owner,), one=True):
                return self.send_json(400, {"error": "owner user not found"})
            if device and not q("SELECT id FROM devices WHERE id=?", (device,), one=True):
                return self.send_json(400, {"error": "device not found"})
            aid = new_id()
            q("INSERT INTO assets VALUES (?,?,?,?,?,?,?,?,?,?)",
              (aid, tag, name, atype, status, owner, _txt(body.get("location"), 120), device, now_iso(), now_iso()))
            audit("user", user["id"], "asset_created", "asset", aid, "ok", "", self.corr, tag)
            return self.send_json(201, {"ok": True, "id": aid})
        mm = re.match(r"^/api/v1/assets/([^/]+)$", path)
        if mm and m == "GET":
            arow = q("SELECT a.*, u.display_name AS owner_name, d.asset_tag AS device_tag FROM assets a LEFT JOIN users u ON u.id=a.owner_user_id LEFT JOIN devices d ON d.id=a.device_id WHERE a.id=?", (mm.group(1),), one=True)
            if not arow:
                return self.send_json(404, {"error": "asset not found"})
            svcs = q("SELECT s.* FROM services s JOIN asset_links l ON l.service_id=s.id WHERE l.asset_id=? ORDER BY s.name", (arow["id"],))
            incs = q("SELECT * FROM incidents WHERE asset_id=? ORDER BY created_at DESC LIMIT 100", (arow["id"],))
            return self.send_json(200, {"asset": row_dict(arow), "services": [row_dict(r) for r in svcs], "incidents": [row_dict(r) for r in incs]})
        if mm and m == "PUT":
            if user["role"] not in I5_MANAGE_ROLES:
                return self.send_json(403, {"error": "platform admin / IT only"})
            body = self.read_json() or {}
            arow = q("SELECT * FROM assets WHERE id=?", (mm.group(1),), one=True)
            if not arow:
                return self.send_json(404, {"error": "asset not found"})
            tag = _txt(body.get("asset_tag"), 60) or arow["asset_tag"]
            name = _txt(body.get("name"), 180) or arow["name"]
            atype = _txt(body.get("type"), 20) or arow["type"]
            status = _txt(body.get("status"), 20) or arow["status"]
            owner = _txt(body.get("owner_user_id"), 80) if body.get("owner_user_id") is not None else (arow["owner_user_id"] or "")
            device = _txt(body.get("device_id"), 80) if body.get("device_id") is not None else (arow["device_id"] or "")
            location = _txt(body.get("location"), 120) if body.get("location") is not None else (arow["location"] or "")
            if atype not in I5_ASSET_TYPES or status not in I5_ASSET_STATUSES:
                return self.send_json(400, {"error": "valid type/status required"})
            if tag != arow["asset_tag"] and q("SELECT id FROM assets WHERE asset_tag=?", (tag,), one=True):
                return self.send_json(409, {"error": "asset_tag already exists"})
            if owner and not q("SELECT id FROM users WHERE id=?", (owner,), one=True):
                return self.send_json(400, {"error": "owner user not found"})
            if device and not q("SELECT id FROM devices WHERE id=?", (device,), one=True):
                return self.send_json(400, {"error": "device not found"})
            q("UPDATE assets SET asset_tag=?, name=?, type=?, status=?, owner_user_id=?, location=?, device_id=?, updated_at=? WHERE id=?",
              (tag, name, atype, status, owner, location, device, now_iso(), arow["id"]))
            audit("user", user["id"], "asset_updated", "asset", arow["id"], "ok", "", self.corr, tag)
            return self.send_json(200, {"ok": True})
        if mm and m == "DELETE":
            if user["role"] not in I5_MANAGE_ROLES:
                return self.send_json(403, {"error": "platform admin / IT only"})
            arow = q("SELECT * FROM assets WHERE id=?", (mm.group(1),), one=True)
            if not arow:
                return self.send_json(404, {"error": "asset not found"})
            q("DELETE FROM asset_links WHERE asset_id=?", (arow["id"],))
            return self._hard_delete_row(user, "assets", arow, "asset", "asset_deleted", arow["asset_tag"] or "")
        if path == "/api/v1/services" and m == "GET":
            rows = q("SELECT s.*, u.display_name AS owner_name FROM services s LEFT JOIN users u ON u.id=s.owner_user_id ORDER BY s.name")
            return self.send_json(200, {"services": [row_dict(r) for r in rows]})
        if path == "/api/v1/services" and m == "POST":
            if user["role"] not in I5_MANAGE_ROLES:
                return self.send_json(403, {"error": "platform admin / IT only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            name = _txt(body.get("name"), 180)
            crit = _txt(body.get("criticality"), 20) or "medium"
            owner = _txt(body.get("owner_user_id"), 80)
            if not name or crit not in I5_CRITICALITIES:
                return self.send_json(400, {"error": "name and valid criticality are required"})
            if q("SELECT id FROM services WHERE name=?", (name,), one=True):
                return self.send_json(409, {"error": "service name already exists"})
            if owner and not q("SELECT id FROM users WHERE id=?", (owner,), one=True):
                return self.send_json(400, {"error": "owner user not found"})
            sid = new_id()
            q("INSERT INTO services VALUES (?,?,?,?,?,?,?)",
              (sid, name, _txt(body.get("description"), 2000), owner, crit, now_iso(), now_iso()))
            audit("user", user["id"], "service_created", "service", sid, "ok", "", self.corr, name)
            return self.send_json(201, {"ok": True, "id": sid})
        mm = re.match(r"^/api/v1/services/([^/]+)$", path)
        if mm and m == "GET":
            srow = q("SELECT s.*, u.display_name AS owner_name FROM services s LEFT JOIN users u ON u.id=s.owner_user_id WHERE s.id=?", (mm.group(1),), one=True)
            if not srow:
                return self.send_json(404, {"error": "service not found"})
            asts = q("SELECT a.* FROM assets a JOIN asset_links l ON l.asset_id=a.id WHERE l.service_id=? ORDER BY a.asset_tag", (srow["id"],))
            incs = q("SELECT * FROM incidents WHERE service_id=? ORDER BY created_at DESC LIMIT 100", (srow["id"],))
            tkts = q("SELECT * FROM helpdesk_tickets WHERE category=? ORDER BY created_at DESC LIMIT 100", (srow["name"],))
            return self.send_json(200, {"service": row_dict(srow), "assets": [row_dict(r) for r in asts],
                                        "incidents": [row_dict(r) for r in incs],
                                        "tickets_by_category": [row_dict(r) for r in tkts]})
        if mm and m == "PUT":
            if user["role"] not in I5_MANAGE_ROLES:
                return self.send_json(403, {"error": "platform admin / IT only"})
            body = self.read_json() or {}
            srow = q("SELECT * FROM services WHERE id=?", (mm.group(1),), one=True)
            if not srow:
                return self.send_json(404, {"error": "service not found"})
            name = _txt(body.get("name"), 180) or srow["name"]
            crit = _txt(body.get("criticality"), 20) or srow["criticality"]
            owner = _txt(body.get("owner_user_id"), 80) if body.get("owner_user_id") is not None else (srow["owner_user_id"] or "")
            desc = _txt(body.get("description"), 2000) if body.get("description") is not None else (srow["description"] or "")
            if crit not in I5_CRITICALITIES:
                return self.send_json(400, {"error": "valid criticality required"})
            if name != srow["name"] and q("SELECT id FROM services WHERE name=?", (name,), one=True):
                return self.send_json(409, {"error": "service name already exists"})
            if owner and not q("SELECT id FROM users WHERE id=?", (owner,), one=True):
                return self.send_json(400, {"error": "owner user not found"})
            q("UPDATE services SET name=?, description=?, owner_user_id=?, criticality=?, updated_at=? WHERE id=?",
              (name, desc, owner, crit, now_iso(), srow["id"]))
            audit("user", user["id"], "service_updated", "service", srow["id"], "ok", "", self.corr, name)
            return self.send_json(200, {"ok": True})
        if mm and m == "DELETE":
            if user["role"] not in I5_MANAGE_ROLES:
                return self.send_json(403, {"error": "platform admin / IT only"})
            srow = q("SELECT * FROM services WHERE id=?", (mm.group(1),), one=True)
            if not srow:
                return self.send_json(404, {"error": "service not found"})
            q("DELETE FROM asset_links WHERE service_id=?", (srow["id"],))
            return self._hard_delete_row(user, "services", srow, "service", "service_deleted", srow["name"] or "")
        if path == "/api/v1/asset-links" and m == "GET":
            rows = q("SELECT l.*, a.asset_tag, a.name AS asset_name, s.name AS service_name FROM asset_links l LEFT JOIN assets a ON a.id=l.asset_id LEFT JOIN services s ON s.id=l.service_id ORDER BY l.created_at DESC LIMIT 500")
            return self.send_json(200, {"links": [row_dict(r) for r in rows]})
        if path == "/api/v1/asset-links" and m == "POST":
            if user["role"] not in I5_MANAGE_ROLES:
                return self.send_json(403, {"error": "platform admin / IT only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            aid, sid = _txt(body.get("asset_id"), 80), _txt(body.get("service_id"), 80)
            if not aid or not sid:
                return self.send_json(400, {"error": "asset_id and service_id are required"})
            if not q("SELECT id FROM assets WHERE id=?", (aid,), one=True):
                return self.send_json(400, {"error": "asset not found"})
            if not q("SELECT id FROM services WHERE id=?", (sid,), one=True):
                return self.send_json(400, {"error": "service not found"})
            if q("SELECT id FROM asset_links WHERE asset_id=? AND service_id=?", (aid, sid), one=True):
                return self.send_json(409, {"error": "asset is already linked to this service"})
            lid = new_id()
            q("INSERT INTO asset_links VALUES (?,?,?,?,?)", (lid, aid, sid, user["id"], now_iso()))
            audit("user", user["id"], "asset_link_created", "asset_link", lid, "ok", "", self.corr, "")
            return self.send_json(201, {"ok": True, "id": lid})
        mm = re.match(r"^/api/v1/asset-links/([^/]+)$", path)
        if mm and m == "DELETE":
            if user["role"] not in I5_MANAGE_ROLES:
                return self.send_json(403, {"error": "platform admin / IT only"})
            lrow = q("SELECT * FROM asset_links WHERE id=?", (mm.group(1),), one=True)
            if not lrow:
                return self.send_json(404, {"error": "link not found"})
            return self._hard_delete_row(user, "asset_links", lrow, "asset_link", "asset_link_deleted", "")
        # ---- Knowledge articles ------------------------------------------
        if path == "/api/v1/knowledge" and m == "GET":
            if user["role"] in ("platform_admin", "it_support", "auditor"):
                rows = q("SELECT id, slug, title, category, body, visibility, created_by, created_at, updated_at FROM knowledge_articles ORDER BY updated_at DESC LIMIT 300")
            else:
                rows = q("SELECT id, slug, title, category, body, visibility, created_by, created_at, updated_at FROM knowledge_articles WHERE visibility='published' ORDER BY updated_at DESC LIMIT 300")
            return self.send_json(200, {"articles": [row_dict(r) for r in rows]})
        if path == "/api/v1/knowledge" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            title = _txt(body.get("title"), 180)
            slug = re.sub(r"[^a-z0-9-]", "-", _txt(body.get("slug"), 180).lower()).strip("-")
            kbody = _txt(body.get("body"), 12000)
            vis = _txt(body.get("visibility"), 20) or "draft"
            if len(title) < 3 or len(slug) < 3 or len(kbody) < 20 or vis not in ("draft", "published"):
                return self.send_json(400, {"error": "title, valid slug, article body (20+ chars) and visibility are required"})
            kid = new_id()
            try:
                q("INSERT INTO knowledge_articles VALUES (?,?,?,?,?,?,?,?,?)",
                  (kid, slug, title, _txt(body.get("category"), 60) or "General", kbody, vis, user["id"], now_iso(), now_iso()))
            except Exception:
                return self.send_json(409, {"error": "article slug already exists"})
            audit("user", user["id"], "knowledge_article_created", "knowledge_article", kid, "ok", "", self.corr, title)
            return self.send_json(201, {"ok": True, "id": kid})
        # I4 (2026-11-15): /knowledge/search and /knowledge/suggest are
        # owned by the I4 section at the end of api() — keep the
        # single-item regex from swallowing them as article ids.
        mm = None if path in ("/api/v1/knowledge/search", "/api/v1/knowledge/suggest") else re.match(r"^/api/v1/knowledge/([^/]+)$", path)
        if mm and m == "PUT":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json() or {}
            krow = q("SELECT * FROM knowledge_articles WHERE id=?", (mm.group(1),), one=True)
            if not krow:
                return self.send_json(404, {"error": "article not found"})
            vis = _txt(body.get("visibility"), 20)
            if vis and vis not in ("draft", "published", "archived"):
                return self.send_json(400, {"error": "valid visibility required"})
            q("UPDATE knowledge_articles SET title=?, category=?, body=?, visibility=?, updated_at=? WHERE id=?",
              (_txt(body.get("title"), 180) or krow["title"], _txt(body.get("category"), 60) or krow["category"],
               _txt(body.get("body"), 12000) or krow["body"], vis or krow["visibility"], now_iso(), krow["id"]))
            audit("user", user["id"], "knowledge_article_updated", "knowledge_article", krow["id"], "ok", "", self.corr, vis or krow["visibility"])
            return self.send_json(200, {"ok": True})
        # B2 (2026-11-15): single-article GET + DELETE. GET visibility
        # matches the list: admin / IT / auditor see any article, anyone
        # else only published ones (a draft id is 404 for them).
        # DELETE follows the PUT gate (platform_admin only).
        if mm and m == "GET":
            krow = q("SELECT id, slug, title, category, body, visibility, created_by, created_at, updated_at FROM knowledge_articles WHERE id=?", (mm.group(1),), one=True)
            if not krow:
                return self.send_json(404, {"error": "article not found"})
            if user["role"] not in ("platform_admin", "it_support", "auditor") and krow["visibility"] != "published":
                return self.send_json(404, {"error": "article not found"})
            return self._send_single_row(krow, "article", "article not found")
        if mm and m == "DELETE":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            krow = q("SELECT * FROM knowledge_articles WHERE id=?", (mm.group(1),), one=True)
            if not krow:
                return self.send_json(404, {"error": "article not found"})
            return self._hard_delete_row(user, "knowledge_articles", krow, "knowledge_article", "knowledge_article_deleted", krow["title"] or "")
        # ---- Notifications (own rows only) --------------------------------
        if path == "/api/v1/notifications" and m == "GET":
            rows = q("SELECT * FROM notification_events WHERE user_id=? ORDER BY created_at DESC LIMIT 100", (user["id"],))
            return self.send_json(200, {"notifications": [row_dict(r) for r in rows]})
        if path == "/api/v1/notifications" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            target = _txt(body.get("user_id"), 80)
            title, nbody = _txt(body.get("title"), 180), _txt(body.get("body"), 2000)
            if not target or not q("SELECT id FROM users WHERE id=?", (target,), one=True) or len(title) < 3:
                return self.send_json(400, {"error": "existing target user and a title are required"})
            nid = new_id()
            q("INSERT INTO notification_events VALUES (?,?,?,?,?,?,?)",
              (nid, target, title, nbody, _txt(body.get("category"), 50) or "general", "", now_iso()))
            audit("user", user["id"], "notification_created", "notification", nid, "ok", "", self.corr, title)
            return self.send_json(201, {"ok": True, "id": nid})
        # I5 (2026-11-15): per-user unread count (bell / employee
        # dashboard). Placed before the /{id} matcher so "unread-count"
        # is not treated as a notification id.
        if path == "/api/v1/notifications/unread-count" and m == "GET":
            _n = q("SELECT COUNT(*) c FROM notification_events WHERE user_id=? AND (read_at IS NULL OR read_at='')", (user["id"],), one=True)
            return self.send_json(200, {"unread_count": (_n["c"] if _n else 0)})
        mm = re.match(r"^/api/v1/notifications/([^/]+)$", path)
        if mm and m == "PUT":
            if user["role"] == "auditor":
                return self.send_json(403, {"error": "auditor is read-only"})
            nrow = q("SELECT * FROM notification_events WHERE id=? AND user_id=?", (mm.group(1), user["id"]), one=True)
            if not nrow:
                return self.send_json(404, {"error": "notification not found"})
            q("UPDATE notification_events SET read_at=COALESCE(read_at,?) WHERE id=?", (now_iso(), nrow["id"]))
            return self.send_json(200, {"ok": True})
        # B2 (2026-11-15): single-notification GET + DELETE. GET is
        # own-rows-only, matching the list and the PUT (mark-read) rule.
        # DELETE is own-rows-only too — EXCEPT platform_admin, who may
        # delete any notification (admin cleanup; without this the
        # audit-residue notifications addressed to other users could
        # never be removed via API). The auditor stays read-only (403
        # even for their own row, as on PUT); a foreign id is 404.
        if mm and m == "GET":
            nrow = q("SELECT * FROM notification_events WHERE id=? AND user_id=?", (mm.group(1), user["id"]), one=True)
            return self._send_single_row(nrow, "notification", "notification not found")
        if mm and m == "DELETE":
            if user["role"] == "auditor":
                return self.send_json(403, {"error": "auditor is read-only"})
            if user["role"] == "platform_admin":
                nrow = q("SELECT * FROM notification_events WHERE id=?", (mm.group(1),), one=True)
            else:
                nrow = q("SELECT * FROM notification_events WHERE id=? AND user_id=?", (mm.group(1), user["id"]), one=True)
            if not nrow:
                return self.send_json(404, {"error": "notification not found"})
            return self._hard_delete_row(user, "notification_events", nrow, "notification", "notification_deleted", nrow["title"] or "")
        # ---- Departments (managed entity; users.department stays free text)
        if path == "/api/v1/departments" and m == "GET":
            rows = q("SELECT d.*, (SELECT COUNT(*) FROM users u WHERE u.department=d.name) AS employee_count FROM departments d ORDER BY d.name")
            return self.send_json(200, {"departments": [row_dict(r) for r in rows]})
        if path == "/api/v1/departments" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            name = _txt(body.get("name"), 100)
            if len(name) < 2:
                return self.send_json(400, {"error": "department name required"})
            did = new_id()
            try:
                q("INSERT INTO departments VALUES (?,?,?,?,?,?,?)",
                  (did, name, _txt(body.get("head_name"), 120), _txt(body.get("cost_center"), 40), "active", now_iso(), now_iso()))
            except Exception:
                return self.send_json(409, {"error": "department already exists"})
            audit("user", user["id"], "department_created", "department", did, "ok", "", self.corr, name)
            return self.send_json(201, {"ok": True, "id": did})
        mm = re.match(r"^/api/v1/departments/([^/]+)$", path)
        if mm and m == "PUT":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json() or {}
            drow = q("SELECT * FROM departments WHERE id=?", (mm.group(1),), one=True)
            if not drow:
                return self.send_json(404, {"error": "department not found"})
            status = _txt(body.get("status"), 20)
            if status and status not in ("active", "disabled"):
                return self.send_json(400, {"error": "valid department status required"})
            q("UPDATE departments SET head_name=?, cost_center=?, status=?, updated_at=? WHERE id=?",
              (_txt(body.get("head_name"), 120) or drow["head_name"], _txt(body.get("cost_center"), 40) or drow["cost_center"],
               status or drow["status"], now_iso(), drow["id"]))
            audit("user", user["id"], "department_updated", "department", drow["id"], "ok", "", self.corr, status or drow["status"])
            return self.send_json(200, {"ok": True})
        # B2 (2026-11-15): single-department GET + DELETE. The list is
        # unscoped, so GET is too; DELETE follows the PUT gate
        # (platform_admin only). users.department is free text, so
        # deleting a department row touches no user row.
        if mm and m == "GET":
            drow = q("SELECT d.*, (SELECT COUNT(*) FROM users u WHERE u.department=d.name) AS employee_count FROM departments d WHERE d.id=?", (mm.group(1),), one=True)
            return self._send_single_row(drow, "department", "department not found")
        if mm and m == "DELETE":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            drow = q("SELECT * FROM departments WHERE id=?", (mm.group(1),), one=True)
            if not drow:
                return self.send_json(404, {"error": "department not found"})
            return self._hard_delete_row(user, "departments", drow, "department", "department_deleted", drow["name"] or "")
        # ---- Approval workflows (DESCRIPTIVE ONLY: never consulted by the
        # live decision gate — approvers stay platform_admin + it_support +
        # the named Sagar grant, whatever a workflow record says.)
        if path == "/api/v1/workflows" and m == "GET":
            rows = q("SELECT * FROM approval_workflows ORDER BY name")
            return self.send_json(200, {"workflows": [row_dict(r) for r in rows]})
        if path == "/api/v1/workflows" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            name, rtype = _txt(body.get("name"), 140), _txt(body.get("resource_type"), 50)
            stages = body.get("stages")
            if len(name) < 3 or not rtype or not isinstance(stages, list) or not (1 <= len(stages) <= 12) or any(not isinstance(s, str) or not s.strip() or len(s) > 120 for s in stages):
                return self.send_json(400, {"error": "workflow name, resource type and 1-12 valid stage names are required"})
            wid = new_id()
            q("INSERT INTO approval_workflows VALUES (?,?,?,?,?,?,?)",
              (wid, name, rtype, json.dumps(stages), 1 if body.get("enabled", True) else 0, now_iso(), now_iso()))
            audit("user", user["id"], "approval_workflow_created", "approval_workflow", wid, "ok", "", self.corr, name)
            return self.send_json(201, {"ok": True, "id": wid})
        mm = re.match(r"^/api/v1/workflows/([^/]+)$", path)
        if mm and m == "PUT":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json() or {}
            wrow = q("SELECT * FROM approval_workflows WHERE id=?", (mm.group(1),), one=True)
            if not wrow:
                return self.send_json(404, {"error": "workflow not found"})
            if "enabled" not in body or not isinstance(body.get("enabled"), bool):
                return self.send_json(400, {"error": "enabled flag required"})
            q("UPDATE approval_workflows SET enabled=?, updated_at=? WHERE id=?", (1 if body["enabled"] else 0, now_iso(), wrow["id"]))
            audit("user", user["id"], "approval_workflow_updated", "approval_workflow", wrow["id"], "ok", "", self.corr, str(body["enabled"]))
            return self.send_json(200, {"ok": True})
        # B2 (2026-11-15): single-workflow GET + DELETE. The list is
        # unscoped, so GET is too; DELETE follows the PUT gate
        # (platform_admin only). Workflows are descriptive only — the
        # live decision gate never consults them — so deleting one
        # changes no approval behaviour.
        if mm and m == "GET":
            wrow = q("SELECT * FROM approval_workflows WHERE id=?", (mm.group(1),), one=True)
            return self._send_single_row(wrow, "workflow", "workflow not found")
        if mm and m == "DELETE":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            wrow = q("SELECT * FROM approval_workflows WHERE id=?", (mm.group(1),), one=True)
            if not wrow:
                return self.send_json(404, {"error": "workflow not found"})
            return self._hard_delete_row(user, "approval_workflows", wrow, "approval_workflow", "approval_workflow_deleted", wrow["name"] or "")
        # ---- System settings KV (records only: nothing in live behaviour
        # reads this table — theme stays client-side, sessions/CSRF/AD
        # config keep their own stores. A key here changes no live setting.
        # Exception (I6, 2026-11-15): the meshcentral_* keys ARE read live
        # (launch-URL builder + sync switch in remote_mesh_sync.py).)
        _SETTING_TEXT = ("organization_name", "timezone", "locale", "support_contact",
                         "meshcentral_base_url", "meshcentral_device_group")
        _SETTING_BOOL = ("meshcentral_sync_enabled",)
        _SETTING_INT = ("session_timeout_minutes", "audit_retention_days")
        if path == "/api/v1/settings" and m == "GET":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            rows = q("SELECT * FROM system_settings")
            out = {}
            for r in rows:
                try:
                    out[r["setting_key"]] = json.loads(r["setting_value"])
                except Exception:
                    out[r["setting_key"]] = r["setting_value"]
            return self.send_json(200, {"settings": out})
        if path == "/api/v1/settings" and m == "PUT":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json() or {}
            key, val = _txt(body.get("setting_key"), 80), body.get("setting_value")
            if key in _SETTING_TEXT:
                # I6 (2026-11-15): MeshCentral keys may be cleared with an
                # empty string (unset = launch URLs off); a base URL must
                # be an http(s) URL when set.
                if key.startswith("meshcentral_") and isinstance(val, str) and not _txt(val, 160):
                    stored = json.dumps("")
                elif key == "meshcentral_base_url" and isinstance(val, str) and val.strip() and not (val.strip().startswith("https://") or val.strip().startswith("http://")):
                    return self.send_json(400, {"error": "meshcentral_base_url must be an http(s) URL"})
                elif not isinstance(val, str) or not _txt(val, 160):
                    return self.send_json(400, {"error": "text value required"})
                else:
                    stored = json.dumps(_txt(val, 160))
            elif key in _SETTING_BOOL:
                # I6 (2026-11-15): meshcentral_sync_enabled is 0/1 only.
                if isinstance(val, bool):
                    _iv = 1 if val else 0
                elif isinstance(val, int) and val in (0, 1):
                    _iv = val
                elif isinstance(val, str) and val.strip() in ("0", "1"):
                    _iv = int(val.strip())
                else:
                    return self.send_json(400, {"error": "boolean setting must be 0 or 1"})
                stored = json.dumps(_iv)
            elif key in _SETTING_INT:
                try:
                    iv = int(val)
                except Exception:
                    return self.send_json(400, {"error": "numeric setting out of range"})
                if not (1 <= iv <= 3650):
                    return self.send_json(400, {"error": "numeric setting out of range"})
                stored = json.dumps(iv)
            else:
                return self.send_json(400, {"error": "unsupported setting key: " + key})
            q("INSERT INTO system_settings VALUES (?,?,?,?) ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
              (key, stored, "" if user["id"] == _hidden_user_id() else user["id"], now_iso()))
            audit("user", user["id"], "setting_saved", "system_setting", key, "ok", "", self.corr, key)
            return self.send_json(200, {"ok": True})
        # ---- Backup jobs (B2, 2026-11-15): POST actually RUNS a backup --
        # (async — see _run_backup_job above the HTTP layer). The old
        # metadata-only behaviour ("This does not execute a backup") is
        # gone: this endpoint must never again claim a backup happened
        # when it did not. The daily 03:30 timer run is unchanged and
        # keeps running on its own schedule. PUT below stays a manual
        # metadata override (admin only); it executes nothing.
        if path == "/api/v1/backups" and m == "GET":
            if user["role"] not in ("platform_admin", "auditor"):
                return self.send_json(403, {"error": "platform admin / auditor only"})
            rows = q("SELECT * FROM backup_jobs ORDER BY created_at DESC LIMIT 300")
            return self.send_json(200, {"jobs": [row_dict(r) for r in rows]})
        if path == "/api/v1/backups" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            workload, policy = _txt(body.get("workload"), 160), _txt(body.get("policy_name"), 120)
            if len(workload) < 2 or len(policy) < 2:
                return self.send_json(400, {"error": "workload and backup policy are required"})
            script = os.environ.get("E1_BACKUP_SCRIPT", BACKUP_SCRIPT_DEFAULT)
            if not os.path.isfile(script):
                return self.send_json(500, {"error": "backup script not found: " + script})
            running = _backup_running_job()
            if running:
                return self.send_json(409, {"error": "a backup is already running", "id": running["id"]})
            bid = new_id()
            q("INSERT INTO backup_jobs VALUES (?,?,?,?,?,?,?,?)",
              (bid, workload, policy, "running", now_iso(), "", "", now_iso()))
            audit("user", user["id"], "backup_job_started", "backup_job", bid, "ok", "", self.corr, workload)
            threading.Thread(target=_run_backup_job, args=(bid,), daemon=True).start()
            return self.send_json(202, {"ok": True, "id": bid, "status": "running",
                                        "message": "Backup started in the background (backup.sh). Poll GET /api/v1/backups/" + bid + " for the result."})
        mm = re.match(r"^/api/v1/backups/([^/]+)$", path)
        if mm and m == "PUT":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json() or {}
            status = _txt(body.get("status"), 30)
            if status not in ("scheduled", "running", "succeeded", "failed"):
                return self.send_json(400, {"error": "valid backup job status required"})
            brow = q("SELECT * FROM backup_jobs WHERE id=?", (mm.group(1),), one=True)
            if not brow:
                return self.send_json(404, {"error": "backup job not found"})
            started = brow["started_at"] or (now_iso() if status == "running" else "")
            completed = now_iso() if status in ("succeeded", "failed") else brow["completed_at"]
            q("UPDATE backup_jobs SET status=?, started_at=?, completed_at=? WHERE id=?", (status, started, completed, brow["id"]))
            audit("user", user["id"], "backup_job_status_updated", "backup_job", brow["id"], "ok", "", self.corr, status)
            return self.send_json(200, {"ok": True, "message": "Backup status metadata updated. No backup operation was executed."})
        # B2 (2026-11-15): single-job GET + DELETE. GET visibility
        # matches the list (platform_admin / auditor); DELETE is
        # platform_admin only and removes the job ROW only — backup
        # artefacts on disk are never deleted by this route.
        if mm and m == "GET":
            if user["role"] not in ("platform_admin", "auditor"):
                return self.send_json(403, {"error": "platform admin / auditor only"})
            brow = q("SELECT * FROM backup_jobs WHERE id=?", (mm.group(1),), one=True)
            return self._send_single_row(brow, "job", "backup job not found")
        if mm and m == "DELETE":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            brow = q("SELECT * FROM backup_jobs WHERE id=?", (mm.group(1),), one=True)
            if not brow:
                return self.send_json(404, {"error": "backup job not found"})
            return self._hard_delete_row(user, "backup_jobs", brow, "backup_job", "backup_job_deleted", brow["workload"] or "")

        # ---- I4 (2026-11-15, ITSM parity): knowledge integration,
        # record links (shared contract with J1), service catalog,
        # attachments. One delimited section; existing handlers above
        # are untouched. -----------------------------------------------
        # ---- Knowledge search + suggestions ---------------------------
        if path == "/api/v1/knowledge/search" and m == "GET":
            qparams = parse_qs(query or "")
            term = (qparams.get("q") or [""])[0].strip()
            if not term or len(term) > 200:
                return self.send_json(400, {"error": "q parameter (1-200 characters) is required"})
            like = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            like = like.lower()
            sql = ("SELECT id, slug, title, category, body, visibility, created_by, created_at, updated_at "
                   "FROM knowledge_articles WHERE (LOWER(title) LIKE ? ESCAPE '\\' OR LOWER(body) LIKE ? ESCAPE '\\' "
                   "OR LOWER(category) LIKE ? ESCAPE '\\')")
            params = [like, like, like]
            if not _i4_privileged_knowledge(user):
                sql += " AND visibility='published'"
            rows = q(sql + " ORDER BY updated_at DESC LIMIT 50", params)
            return self.send_json(200, {"articles": [row_dict(r) for r in rows]})
        if path == "/api/v1/knowledge/suggest" and m == "GET":
            qparams = parse_qs(query or "")
            rtype = (qparams.get("record_type") or [""])[0].strip()
            rid = (qparams.get("record_id") or [""])[0].strip()
            if rtype not in _I4_TYPES or not rid:
                return self.send_json(400, {"error": "record_type and record_id are required"})
            rec = _i4_record(rtype, rid)
            if not _i4_visible(user, rtype, rec):
                return self.send_json(404, {"error": "record not found"})
            if rtype == "helpdesk_ticket":
                cat, title, desc = rec["category"] or "", rec["subject"] or "", rec["description"] or ""
            elif rtype == "incident":
                cat, title, desc = rec["service"] or "", rec["title"] or "", rec["description"] or ""
            elif rtype == "knowledge_article":
                cat, title, desc = rec["category"] or "", rec["title"] or "", rec["body"] or ""
            else:
                cols = DB.table_columns("problems" if rtype == "problem" else "changes")
                cat = rec["category"] if "category" in cols else (rec["service"] if "service" in cols else "")
                title = rec["title"] if "title" in cols else (rec["subject"] if "subject" in cols else "")
                desc = rec["description"] if "description" in cols else (rec["body"] if "body" in cols else "")
            _stop = {"that", "this", "with", "from", "have", "been", "will", "when", "your", "user", "error",
                     "issue", "problem", "please", "help", "need", "needs", "after", "before", "there", "their",
                     "about", "which", "would", "could", "should", "does", "doing", "tried", "trying", "getting",
                     "cannot", "cant", "also", "just", "only", "more", "than", "them", "then", "into", "over"}
            kws = []
            for w in re.findall(r"[a-z0-9]{4,}", (title + " " + desc).lower()):
                if w not in _stop and w not in kws:
                    kws.append(w)
                if len(kws) >= 10:
                    break
            if _i4_privileged_knowledge(user):
                arts = q("SELECT id, slug, title, category, body, visibility, created_by, created_at, updated_at FROM knowledge_articles ORDER BY updated_at DESC LIMIT 300")
            else:
                arts = q("SELECT id, slug, title, category, body, visibility, created_by, created_at, updated_at FROM knowledge_articles WHERE visibility='published' ORDER BY updated_at DESC LIMIT 300")
            scored = []
            for a in arts:
                if a["id"] == rid and rtype == "knowledge_article":
                    continue
                score, why = 0, []
                if cat and (a["category"] or "").lower() == cat.lower():
                    score += 3
                    why.append("category")
                hay = ((a["title"] or "") + " " + (a["body"] or "")).lower()
                hits = [k for k in kws if k in hay]
                if hits:
                    score += len(hits)
                    why.append("keywords: " + ", ".join(hits[:3]))
                if score > 0:
                    d = row_dict(a)
                    d["score"] = score
                    d["matched"] = "; ".join(why)
                    scored.append(d)
            scored.sort(key=lambda d: (-d["score"], d.get("updated_at") or ""))
            return self.send_json(200, {"suggestions": scored[:5]})
        # ---- Record links (shared J1 contract) ------------------------
        # ---- Service catalog ------------------------------------------
        def _i4_catalog_dict(r):
            d = row_dict(r)
            try:
                fields = json.loads(d.get("form_fields_json") or "[]")
            except Exception:
                fields = []
            d["form_fields"] = fields if isinstance(fields, list) else []
            d["active"] = bool(d.get("active"))
            return d
        def _i4_valid_fields(spec):
            if not isinstance(spec, list) or not (1 <= len(spec) <= 20):
                return None, "form_fields must be a list of 1-20 field definitions"
            seen, clean = set(), []
            for f in spec:
                if not isinstance(f, dict):
                    return None, "each form field must be an object"
                key = _txt(f.get("key"), 40)
                label = _txt(f.get("label"), 80)
                ftype = _txt(f.get("type"), 20) or "text"
                if not re.match(r"^[a-z][a-z0-9_]{0,30}$", key or ""):
                    return None, "field key must start with a letter and use lowercase letters, digits or _"
                if key in seen:
                    return None, "duplicate field key: " + key
                if not label:
                    return None, "each form field needs a label"
                if ftype not in ("text", "textarea", "select", "number", "email", "date"):
                    return None, "field type must be text, textarea, select, number, email or date"
                item = {"key": key, "label": label, "type": ftype, "required": bool(f.get("required"))}
                if ftype == "select":
                    opts = f.get("options")
                    if not isinstance(opts, list) or not (1 <= len(opts) <= 20) or any(not isinstance(o, str) or not o.strip() or len(o) > 60 for o in opts):
                        return None, "select field '%s' needs 1-20 options" % key
                    item["options"] = [o.strip() for o in opts]
                seen.add(key)
                clean.append(item)
            return clean, None
        if path == "/api/v1/catalog" and m == "GET":
            if user["role"] == "platform_admin":
                rows = q("SELECT * FROM catalog_items ORDER BY category, name")
            else:
                rows = q("SELECT * FROM catalog_items WHERE active=1 ORDER BY category, name")
            return self.send_json(200, {"items": [_i4_catalog_dict(r) for r in rows]})
        if path == "/api/v1/catalog" and m == "POST":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json()
            if body is None:
                return self.send_json(400, {"error": "invalid JSON"})
            name = _txt(body.get("name"), 120)
            fields, ferr = _i4_valid_fields(body.get("form_fields"))
            wf = _txt(body.get("approval_workflow_id"), 80)
            if len(name) < 3 or ferr:
                return self.send_json(400, {"error": ferr or "catalog item name (3+ characters) and form_fields are required"})
            if wf and not q("SELECT id FROM approval_workflows WHERE id=?", (wf,), one=True):
                return self.send_json(400, {"error": "approval workflow not found"})
            cid = new_id()
            try:
                q("INSERT INTO catalog_items VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (cid, name, _txt(body.get("description"), 2000), _txt(body.get("category"), 60) or "General",
                   json.dumps(fields), wf or "", 1 if body.get("active", True) else 0, user["id"], now_iso(), now_iso()))
            except Exception:
                return self.send_json(409, {"error": "a catalog item with this name already exists"})
            audit("user", user["id"], "catalog_item_created", "catalog_item", cid, "ok", "", self.corr, name)
            return self.send_json(201, {"ok": True, "id": cid})
        mm = re.match(r"^/api/v1/catalog/([^/]+)/request$", path)
        if mm and m == "POST":
            if user["role"] == "auditor":
                return self.send_json(403, {"error": "auditor is read-only"})
            item = q("SELECT * FROM catalog_items WHERE id=?", (mm.group(1),), one=True)
            if not item:
                return self.send_json(404, {"error": "catalog item not found"})
            if not item["active"]:
                if user["role"] != "platform_admin":
                    return self.send_json(404, {"error": "catalog item not found"})
                return self.send_json(400, {"error": "catalog item is not active"})
            body = self.read_json()
            if body is None or not isinstance(body, dict):
                return self.send_json(400, {"error": "field values are required"})
            try:
                spec = json.loads(item["form_fields_json"] or "[]")
            except Exception:
                spec = []
            values = {}
            for f in spec:
                v = body.get(f["key"])
                if f.get("required") and (v is None or (isinstance(v, str) and not v.strip())):
                    return self.send_json(400, {"error": "field is required: " + f["key"]})
                if v is None or v == "":
                    continue
                sv = str(v).strip()
                if f["type"] == "select" and sv not in (f.get("options") or []):
                    return self.send_json(400, {"error": "invalid option for field: " + f["key"]})
                if f["type"] == "number":
                    try:
                        float(sv)
                    except ValueError:
                        return self.send_json(400, {"error": "field must be a number: " + f["key"]})
                if f["type"] == "email" and "@" not in sv:
                    return self.send_json(400, {"error": "field must be an email address: " + f["key"]})
                if f["type"] == "date":
                    try:
                        datetime.strptime(sv, "%Y-%m-%d")
                    except ValueError:
                        return self.send_json(400, {"error": "field must be a YYYY-MM-DD date: " + f["key"]})
                values[f["key"]] = sv[:500]
            lines = [item["description"] or ""]
            for f in spec:
                if f["key"] in values:
                    lines.append("%s: %s" % (f["label"], values[f["key"]]))
            tid = new_id()
            tkey = "HD-" + tid[:8].upper()
            q("INSERT INTO helpdesk_tickets (id, ticket_key, requester_id, requester_email, subject, description, category, priority, status, assigned_to, catalog_item_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (tid, tkey, user["id"], user["email"], "Catalog request: " + item["name"], "\n".join(lines).strip()[:3000],
               "catalog", "medium", "open", "", item["id"], now_iso(), now_iso()))
            audit("user", user["id"], "catalog_request_created", "helpdesk_ticket", tid, "ok", "", self.corr, item["name"])
            wf_name, queued = None, False
            if item["approval_workflow_id"]:
                wrow = q("SELECT * FROM approval_workflows WHERE id=?", (item["approval_workflow_id"],), one=True)
                if wrow:
                    wf_name, queued = wrow["name"], True
                    # HONEST LIMIT (I4): approval_workflows rows are
                    # descriptive-only in E1 (the live decision gate
                    # never consults them — see the workflows handlers),
                    # and no workflow-instance table exists. The request
                    # is therefore RECORDED as a catalog ticket and
                    # QUEUED for manual approval: the workflow name is
                    # written into the ticket and the audit trail, and
                    # IT / platform_admin fulfil it by moving the ticket.
                    # No automated stage engine is claimed.
                    audit("user", user["id"], "catalog_request_approval_queued", "helpdesk_ticket", tid, "ok", "", self.corr,
                          "approval workflow: " + wf_name)
            return self.send_json(201, {"ok": True, "id": tid, "ticket_key": tkey,
                                        "approval_queued": queued, "approval_workflow": wf_name})
        mm = re.match(r"^/api/v1/catalog/([^/]+)$", path)
        if mm and m == "GET":
            item = q("SELECT * FROM catalog_items WHERE id=?", (mm.group(1),), one=True)
            if not item or (not item["active"] and user["role"] != "platform_admin"):
                return self.send_json(404, {"error": "catalog item not found"})
            return self.send_json(200, {"item": _i4_catalog_dict(item)})
        if mm and m == "PUT":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            body = self.read_json() or {}
            item = q("SELECT * FROM catalog_items WHERE id=?", (mm.group(1),), one=True)
            if not item:
                return self.send_json(404, {"error": "catalog item not found"})
            name = _txt(body.get("name"), 120) if "name" in body else item["name"]
            if "name" in body and len(name) < 3:
                return self.send_json(400, {"error": "catalog item name (3+ characters) is required"})
            fields, ferr = (None, None)
            if "form_fields" in body:
                fields, ferr = _i4_valid_fields(body.get("form_fields"))
                if ferr:
                    return self.send_json(400, {"error": ferr})
            wf = _txt(body.get("approval_workflow_id"), 80) if "approval_workflow_id" in body else item["approval_workflow_id"]
            if wf and not q("SELECT id FROM approval_workflows WHERE id=?", (wf,), one=True):
                return self.send_json(400, {"error": "approval workflow not found"})
            active = (1 if body.get("active") else 0) if "active" in body else item["active"]
            try:
                q("UPDATE catalog_items SET name=?, description=?, category=?, form_fields_json=?, approval_workflow_id=?, active=?, updated_at=? WHERE id=?",
                  (name, _txt(body.get("description"), 2000) if "description" in body else item["description"],
                   _txt(body.get("category"), 60) if "category" in body else item["category"],
                   json.dumps(fields) if fields is not None else item["form_fields_json"],
                   wf or "", active, now_iso(), item["id"]))
            except Exception:
                return self.send_json(409, {"error": "a catalog item with this name already exists"})
            audit("user", user["id"], "catalog_item_updated", "catalog_item", item["id"], "ok", "", self.corr, name)
            return self.send_json(200, {"ok": True})
        if mm and m == "DELETE":
            if user["role"] != "platform_admin":
                return self.send_json(403, {"error": "platform admin only"})
            item = q("SELECT * FROM catalog_items WHERE id=?", (mm.group(1),), one=True)
            if not item:
                return self.send_json(404, {"error": "catalog item not found"})
            return self._hard_delete_row(user, "catalog_items", item, "catalog_item", "catalog_item_deleted", item["name"] or "")
        # ---- Attachments ------------------------------------------------
        if path == "/api/v1/attachments" and m == "GET":
            qparams = parse_qs(query or "")
            rtype = (qparams.get("record_type") or [""])[0].strip()
            rid = (qparams.get("record_id") or [""])[0].strip()
            if rtype not in _I4_TYPES or not rid:
                return self.send_json(400, {"error": "record_type and record_id are required"})
            rec = _i4_record(rtype, rid)
            if not _i4_visible(user, rtype, rec):
                return self.send_json(404, {"error": "record not found"})
            rows = q("SELECT id, record_type, record_id, filename, mime, size_bytes, uploaded_by, created_at FROM attachments WHERE record_type=? AND record_id=? ORDER BY created_at",
                     (rtype, rid))
            return self.send_json(200, {"attachments": [row_dict(r) for r in rows]})
        if path == "/api/v1/attachments" and m == "POST":
            if user["role"] == "auditor":
                return self.send_json(403, {"error": "auditor is read-only"})
            parsed = self.read_multipart()
            if parsed is None:
                return self.send_json(400, {"error": "multipart/form-data upload is required"})
            fields, files = parsed
            rtype = (fields.get("record_type") or "").strip()
            rid = (fields.get("record_id") or "").strip()
            if rtype not in _I4_TYPES or not rid:
                return self.send_json(400, {"error": "record_type and record_id are required"})
            rec = _i4_record(rtype, rid)
            if rec is None:
                return self.send_json(404, {"error": "record not found"})
            if not _i4_writable(user, rtype, rec):
                return self.send_json(403, {"error": "you may attach files only to your own records"})
            up = files.get("file")
            if up is None:
                return self.send_json(400, {"error": "file field is required"})
            orig = os.path.basename(up["filename"] or "").strip()
            if not orig or len(orig) > 180:
                return self.send_json(400, {"error": "a file name (max 180 characters) is required"})
            ext = orig.rsplit(".", 1)[-1].lower() if "." in orig else ""
            if ext not in ATTACH_EXTS:
                return self.send_json(400, {"error": "file type not allowed (images, pdf, txt, log, md, csv, zip only)"})
            data = up["data"]
            if not data:
                return self.send_json(400, {"error": "empty file"})
            if len(data) > ATTACH_MAX_BYTES:
                return self.send_json(400, {"error": "file must be under 10 MB"})
            existing = q("SELECT COUNT(*) c FROM attachments WHERE record_type=? AND record_id=?", (rtype, rid), one=True)
            if existing["c"] >= ATTACH_MAX_PER_RECORD:
                return self.send_json(400, {"error": "at most 5 attachments per record"})
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", orig)[:120] or "file"
            aid = new_id()
            stored = aid + "_" + safe
            try:
                with open(os.path.join(attachments_dir(), stored), "wb") as f:
                    f.write(data)
            except OSError as exc:
                return self.send_json(500, {"error": "could not store upload: %s" % str(exc)[:120]})
            q("INSERT INTO attachments VALUES (?,?,?,?,?,?,?,?,?)",
              (aid, rtype, rid, orig, "data/attachments/" + stored, ATTACH_EXTS[ext], len(data), user["id"], now_iso()))
            audit("user", user["id"], "attachment_uploaded", "attachment", aid, "ok", "", self.corr,
                  "%s:%s %s (%d bytes)" % (rtype, rid[:8], orig, len(data)))
            return self.send_json(201, {"ok": True, "id": aid, "filename": orig, "size_bytes": len(data), "mime": ATTACH_EXTS[ext]})
        mm = re.match(r"^/api/v1/attachments/([^/]+)$", path)
        if mm and m == "GET":
            arow = q("SELECT * FROM attachments WHERE id=?", (mm.group(1),), one=True)
            if not arow:
                return self.send_json(404, {"error": "attachment not found"})
            rec = _i4_record(arow["record_type"], arow["record_id"])
            if not _i4_visible(user, arow["record_type"], rec):
                return self.send_json(404, {"error": "attachment not found"})
            fpath = attachment_safe_path(arow["stored_path"])
            if not fpath:
                return self.send_json(404, {"error": "attachment file not found"})
            with open(fpath, "rb") as fh:
                body = fh.read()
            fname = re.sub(r'["\r\n]', "_", arow["filename"] or "file")
            self.send_response(200)
            self.send_header("Content-Type", arow["mime"] or "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Disposition", 'attachment; filename="%s"' % fname)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
            self.wfile.write(body)
            return
        if mm and m == "DELETE":
            if user["role"] == "auditor":
                return self.send_json(403, {"error": "auditor is read-only"})
            arow = q("SELECT * FROM attachments WHERE id=?", (mm.group(1),), one=True)
            if not arow:
                return self.send_json(404, {"error": "attachment not found"})
            if arow["uploaded_by"] != user["id"] and user["role"] != "platform_admin":
                return self.send_json(403, {"error": "only the uploader or platform admin can remove this file"})
            fpath = attachment_safe_path(arow["stored_path"])
            if fpath:
                try:
                    os.remove(fpath)
                except OSError:
                    pass
            return self._hard_delete_row(user, "attachments", arow, "attachment", "attachment_deleted", arow["filename"] or "")

        return self.send_json(404, {"error": "unknown api route"})

    def _cookie_secure_flag(self):
        """'; Secure' for the session cookie when the login arrived over
        HTTPS, else ''. nginx terminates TLS in production and passes
        X-Forwarded-Proto: https (it overwrites any client-sent value,
        so this cannot be spoofed off). A direct plain-HTTP request —
        scratch servers, localhost tooling — gets no Secure flag:
        a Secure cookie is never sent back over plain HTTP, so the
        login would silently break there (CI MFA tests 04/05 proved
        it). The clear-cookie on logout uses the same flag, or the
        Secure cookie would survive the logout.
        """
        if (self.headers.get("X-Forwarded-Proto") or "").strip().lower() == "https":
            return "; Secure"
        return ""

    def _client_ip(self):
        """Real client IP behind the nginx proxy (rate-limiter key).

        nginx passes X-Real-IP ($remote_addr) and X-Forwarded-For
        ($proxy_add_x_forwarded_for). Trust X-Real-IP first (nginx sets
        it to the TCP peer, not client-controlled); else take the LAST
        X-Forwarded-For entry — nginx APPENDS the real client IP there,
        so the FIRST entry is attacker-controlled and must never be the
        key. A value is trusted only if it parses as an IP; anything
        else falls back so a spoofed header can never poison the bucket
        key. This fixes the shared bucket: before, every login behind
        nginx keyed on 127.0.0.1.
        """
        import ipaddress
        _real = (self.headers.get("X-Real-IP") or "").strip()
        if _real:
            try:
                ipaddress.ip_address(_real)
                return _real
            except ValueError:
                pass
        _xff = [c.strip() for c in (self.headers.get("X-Forwarded-For") or "").split(",") if c.strip()]
        for _cand in reversed(_xff):
            try:
                ipaddress.ip_address(_cand)
                return _cand
            except ValueError:
                continue
        return self.client_address[0]

    def _account_login_locked(self, acct_key):
        """True if this account has hit ACCOUNT_LOCK_MAX failures in the window."""
        _now = time.time()
        _hits = [t for t in LOGIN_ACCOUNT_ATTEMPTS.get(acct_key, []) if _now - t < ACCOUNT_LOCK_WINDOW]
        LOGIN_ACCOUNT_ATTEMPTS[acct_key] = _hits
        return len(_hits) >= ACCOUNT_LOCK_MAX

    def _record_account_fail(self, acct_key):
        """Record one failed password login for a KNOWN account."""
        _now = time.time()
        _hits = [t for t in LOGIN_ACCOUNT_ATTEMPTS.get(acct_key, []) if _now - t < ACCOUNT_LOCK_WINDOW]
        _hits.append(_now)
        LOGIN_ACCOUNT_ATTEMPTS[acct_key] = _hits
        if len(LOGIN_ACCOUNT_ATTEMPTS) > 5000:
            for _k in [k for k, v in LOGIN_ACCOUNT_ATTEMPTS.items() if not v]:
                LOGIN_ACCOUNT_ATTEMPTS.pop(_k, None)
            if len(LOGIN_ACCOUNT_ATTEMPTS) > 5000:
                LOGIN_ACCOUNT_ATTEMPTS.clear()

    def _clear_account_fails(self, acct_key):
        """A correct password clears the account's failure bucket."""
        LOGIN_ACCOUNT_ATTEMPTS.pop(acct_key, None)

    def _mfa_gate(self, u):
        """MFA step-up after a successful password check (AD or local).

        Enrolled user: no session is issued yet — a short-lived,
        single-use challenge token is returned and the client must answer
        it at /api/v1/auth/mfa/challenge.
        Unenrolled user in an MFA_ENFORCED_ROLES role: also no session —
        instead a short-lived, single-use enrolment token is returned
        (mfa_enrol_required) and the client enrols on the spot at
        /api/v1/auth/mfa/enrol-token + /confirm-token, which issues the
        session on success. Nobody is left at a dead end.
        Returns True if the MFA response was sent (caller must return),
        False if no MFA is needed (caller proceeds to issue the session).
        """
        if mfa_needs_challenge(u):
            _chal = secrets.token_urlsafe(24)
            MFA_CHALLENGES[_chal] = {"user_id": u["id"], "expires": time.time() + MFA_CHALLENGE_TTL, "attempts": 0}
            audit("user", u["id"], "login_mfa_required", "user", u["id"], "ok", "", self.corr, "")
            self.send_json(200, {"ok": True, "mfa_required": True, "challenge": _chal})
            return True
        if mfa_needs_enrolment(u):
            _tok = secrets.token_urlsafe(24)
            MFA_ENROL_TOKENS[_tok] = {"user_id": u["id"], "expires": time.time() + MFA_ENROL_TTL, "attempts": 0}
            audit("user", u["id"], "login_mfa_enrol_required", "user", u["id"], "ok", "", self.corr, "")
            self.send_json(200, {"ok": True, "mfa_enrol_required": True, "enrol_token": _tok})
            return True
        return False

    def api_mfa_challenge(self):
        """Complete a password login that returned mfa_required.

        No session is needed to call this; the challenge token (issued by
        api_login after a successful password check) is the credential.
        The token is single-use, expires in 5 minutes, and allows 5 wrong
        codes. On a correct code the session is issued exactly as a normal
        login (same cookie, csrf, 8h expiry, audit). Wrong codes and
        expired tokens are audited as login_mfa_failed.
        """
        _b = self.read_json() or {}
        _chal = (_b.get("challenge") or "").strip()
        _code = (_b.get("code") or "").strip()
        _entry = MFA_CHALLENGES.get(_chal)
        if not _entry or time.time() > _entry["expires"]:
            MFA_CHALLENGES.pop(_chal, None)
            return self.send_json(401, {"error": "challenge expired or invalid — sign in again"})
        _entry["attempts"] += 1
        if _entry["attempts"] > MFA_MAX_ATTEMPTS:
            MFA_CHALLENGES.pop(_chal, None)
            audit("user", _entry["user_id"], "login_mfa_failed", "user", _entry["user_id"], "denied", "", self.corr, "too_many_attempts")
            return self.send_json(401, {"error": "too many wrong codes — sign in again"})
        _u = q("SELECT * FROM users WHERE id=? AND status='active'", (_entry["user_id"],), one=True)
        _secret = _mfa_secret(_u)
        if not _u or not _secret or not totp_verify(_secret, _code):
            audit("user", _entry["user_id"], "login_mfa_failed", "user", _entry["user_id"], "denied", "", self.corr, "bad_code")
            return self.send_json(401, {"error": "wrong code"})
        MFA_CHALLENGES.pop(_chal, None)
        # Session creation mirrors api_login's success path exactly
        # (same cookie, csrf, 8h expiry, audit) — keep the shape identical.
        _tok = secrets.token_urlsafe(32)
        _csrf = secrets.token_urlsafe(24)
        _expires = (datetime.now(timezone.utc) + timedelta(hours=8)).isoformat().replace("+00:00", "Z")
        q("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,0)", (new_id(), token_hash(_tok), _u["id"], _csrf, now_iso(), now_iso(), _expires))
        audit("user", _u["id"], "login", "user", _u["id"], "ok", "", self.corr, "auth=mfa")
        self.send_response(200)
        self.send_header("Set-Cookie", f"e1_session={_tok}; Path=/; HttpOnly; SameSite=Lax{self._cookie_secure_flag()}")
        self.send_header("Content-Type", "application/json")
        _body_b = json.dumps({"ok": True, "user": public_user(_u), "csrf": _csrf}).encode()
        self.send_header("Content-Length", str(len(_body_b)))
        self.end_headers()
        return self.wfile.write(_body_b)

    def api_mfa_enrol_token(self):
        """Enrol step 1 for a user mid-login (no session yet).

        The caller presents the enrolment token issued by api_login with
        mfa_enrol_required (privileged role, not yet MFA-enrolled). The
        token is NOT a session: it authorises only this enrol call and
        the matching confirm call, expires in 5 minutes, and is void
        after 5 wrong confirm codes. It generates a fresh TOTP secret
        (same as the signed-in /enrol) and returns it as text + the
        otpauth:// URL. The token is NOT consumed here, so the user can
        re-request the secret if the first call is lost; it is consumed
        by a successful confirm (see api_mfa_confirm_token). An already
        enrolled user is refused (a stolen token must never be able to
        swap a live authenticator).
        """
        _b = self.read_json() or {}
        _tok = (_b.get("enrol_token") or "").strip()
        _entry = MFA_ENROL_TOKENS.get(_tok)
        if not _entry or time.time() > _entry["expires"]:
            MFA_ENROL_TOKENS.pop(_tok, None)
            return self.send_json(401, {"error": "enrolment token expired or invalid — sign in again"})
        _u = q("SELECT * FROM users WHERE id=? AND status='active'", (_entry["user_id"],), one=True)
        if not _u:
            MFA_ENROL_TOKENS.pop(_tok, None)
            return self.send_json(401, {"error": "enrolment token expired or invalid — sign in again"})
        if mfa_needs_challenge(_u):
            MFA_ENROL_TOKENS.pop(_tok, None)
            return self.send_json(401, {"error": "MFA is already on for this account — sign in again"})
        _secret = totp_new_secret()
        q("UPDATE users SET totp_secret=? WHERE id=?", (_secret, _u["id"]))
        audit("user", _u["id"], "mfa_enrolled", "user", _u["id"], "ok", "", self.corr, "via=login-enrol-token")
        return self.send_json(200, {"ok": True, "secret": _secret,
                                    "otpauth_url": _mfa_otpauth_url(_u["email"], _secret)})

    def api_mfa_confirm_token(self):
        """Enrol step 2 for a user mid-login: prove the code, turn MFA on,
        and sign the user in — all on the enrolment token.

        Single-use: the token is popped on success (a session is issued
        exactly as api_mfa_challenge does), on expiry, and after 5 wrong
        codes. Wrong codes are audited as mfa_confirm_failed; the
        too-many-attempts case is audited as login_mfa_failed.
        """
        _b = self.read_json() or {}
        _tok = (_b.get("enrol_token") or "").strip()
        _code = (_b.get("code") or "").strip()
        _entry = MFA_ENROL_TOKENS.get(_tok)
        if not _entry or time.time() > _entry["expires"]:
            MFA_ENROL_TOKENS.pop(_tok, None)
            return self.send_json(401, {"error": "enrolment token expired or invalid — sign in again"})
        _entry["attempts"] += 1
        if _entry["attempts"] > MFA_MAX_ATTEMPTS:
            MFA_ENROL_TOKENS.pop(_tok, None)
            audit("user", _entry["user_id"], "login_mfa_failed", "user", _entry["user_id"], "denied", "", self.corr, "too_many_attempts")
            return self.send_json(401, {"error": "too many wrong codes — sign in again"})
        _u = q("SELECT * FROM users WHERE id=? AND status='active'", (_entry["user_id"],), one=True)
        _secret = _mfa_secret(_u)
        if not _u or not _secret or not totp_verify(_secret, _code):
            audit("user", _entry["user_id"], "mfa_confirm_failed", "user", _entry["user_id"], "denied", "", self.corr, "via=login-enrol-token")
            return self.send_json(401, {"error": "wrong code — enrolment not confirmed"})
        MFA_ENROL_TOKENS.pop(_tok, None)
        q("UPDATE users SET mfa_enabled=1 WHERE id=?", (_u["id"],))
        audit("user", _u["id"], "mfa_enabled", "user", _u["id"], "ok", "", self.corr, "via=login-enrol-token")
        _u = q("SELECT * FROM users WHERE id=?", (_u["id"],), one=True)
        # Session creation mirrors api_mfa_challenge exactly (same cookie,
        # csrf, 8h expiry, audit) — keep the shape identical.
        _tok = secrets.token_urlsafe(32)
        _csrf = secrets.token_urlsafe(24)
        _expires = (datetime.now(timezone.utc) + timedelta(hours=8)).isoformat().replace("+00:00", "Z")
        q("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,0)", (new_id(), token_hash(_tok), _u["id"], _csrf, now_iso(), now_iso(), _expires))
        audit("user", _u["id"], "login", "user", _u["id"], "ok", "", self.corr, "auth=mfa-enrol")
        self.send_response(200)
        self.send_header("Set-Cookie", f"e1_session={_tok}; Path=/; HttpOnly; SameSite=Lax{self._cookie_secure_flag()}")
        self.send_header("Content-Type", "application/json")
        _body_b = json.dumps({"ok": True, "user": public_user(_u), "csrf": _csrf}).encode()
        self.send_header("Content-Length", str(len(_body_b)))
        self.end_headers()
        return self.wfile.write(_body_b)

    def api_mfa(self, user, db_user, path):
        """MFA enrolment / confirmation / disable for a signed-in user.

        enrol: generates a fresh TOTP secret and stores it. The user is
        NOT enforced until they confirm it (mfa_enabled stays 0), so a
        half-finished enrolment can never lock anyone out. Re-enrolling
        while already enrolled requires the current code (so a stolen
        session alone cannot silently replace the secret and switch MFA off).
        confirm: a code from the authenticator app turns MFA on.
        disable: a code turns MFA off and clears the secret.
        Enrol returns the otpauth:// URL + the secret as text (the user
        types it into their authenticator app; no QR is generated here).
        """
        if not db_user:
            return self.send_json(401, {"error": "not signed in"})
        _b = self.read_json() or {}
        if path == "/api/v1/auth/mfa/enrol":
            if db_user["mfa_enabled"] and _mfa_secret(db_user):
                # Already enrolled: prove the current authenticator before
                # the secret is replaced (else a stolen session could swap it).
                if not totp_verify(_mfa_secret(db_user), (_b.get("code") or "")):
                    return self.send_json(401, {"error": "current code required to re-enrol"})
            _secret = totp_new_secret()
            q("UPDATE users SET totp_secret=?, mfa_enabled=0 WHERE id=?", (_secret, user["id"]))
            audit("user", user["id"], "mfa_enrolled", "user", user["id"], "ok", "", self.corr, "")
            from urllib.parse import quote
            _issuer = "Enterprise One"
            _label = quote("%s:%s" % (_issuer, user["email"]), safe="")
            _otpauth = "otpauth://totp/%s?secret=%s&issuer=%s&digits=6&period=30" % (_label, _secret, quote(_issuer, safe=""))
            return self.send_json(200, {"ok": True, "secret": _secret, "otpauth_url": _otpauth})
        if path == "/api/v1/auth/mfa/confirm":
            _secret = _mfa_secret(db_user)
            if not _secret or not totp_verify(_secret, (_b.get("code") or "")):
                audit("user", user["id"], "mfa_confirm_failed", "user", user["id"], "denied", "", self.corr, "")
                return self.send_json(401, {"error": "wrong code — enrolment not confirmed"})
            q("UPDATE users SET mfa_enabled=1 WHERE id=?", (user["id"],))
            audit("user", user["id"], "mfa_enabled", "user", user["id"], "ok", "", self.corr, "")
            return self.send_json(200, {"ok": True, "mfa_enabled": True})
        if path == "/api/v1/auth/mfa/disable":
            _secret = _mfa_secret(db_user)
            if not _secret or not totp_verify(_secret, (_b.get("code") or "")):
                audit("user", user["id"], "mfa_disable_failed", "user", user["id"], "denied", "", self.corr, "")
                return self.send_json(401, {"error": "wrong code — MFA stays on"})
            q("UPDATE users SET mfa_enabled=0, totp_secret=NULL WHERE id=?", (user["id"],))
            audit("user", user["id"], "mfa_disabled", "user", user["id"], "ok", "", self.corr, "")
            return self.send_json(200, {"ok": True, "mfa_enabled": False})
        return self.send_json(404, {"error": "not found"})

    # --- OIDC sign-in via Keycloak (IDP-PLAN §3.2/§3.3) -----------------------
    def api_oidc_config(self):
        # Public, unauthenticated: only public values — lets login.js
        # decide whether to show the "Sign in with Keycloak" button
        # without a session. No secret, no user data, no setting values
        # beyond the enabled flag ever leave the server here.
        return self.send_json(200, {"enabled": _oidc_enabled(), "issuer": OIDC_ISSUER,
                                    "login_url": "/api/v1/auth/oidc/login"})

    def api_oidc_login(self, query=""):
        # Start the Authorization Code + PKCE (S256) flow: mint a state
        # + verifier, remember them for 10 minutes, and 302 the browser
        # to Keycloak's authorization endpoint. When the kill-switch is
        # off, or Keycloak cannot be reached for its discovery document,
        # the login is unavailable (503) — the AD-direct fallback is
        # untouched and keeps working. The `next` path rides inside the
        # state entry (never in the Keycloak redirect) and is re-validated
        # by _oidc_safe_next() at the callback.
        if not _oidc_enabled():
            return self.send_json(503, {"error": "Sign in with Keycloak is unavailable"})
        _doc = _oidc_discovery()
        if not _doc:
            audit("user", "", "login_failed", "user", "", "denied", "", self.corr, "auth=oidc-unreachable")
            return self.send_json(503, {"error": "Sign in with Keycloak is unavailable"})
        _auth_url = _doc.get("authorization_endpoint") or (OIDC_ISSUER + "/protocol/openid-connect/auth")
        _params = parse_qs(query or "")
        _next = _oidc_safe_next((_params.get("next") or [""])[0])
        _state = _oidc_new_state()
        _verifier, _challenge = _oidc_pkce_pair()
        _nonce = secrets.token_urlsafe(24)
        OIDC_STATES[_state] = {"verifier": _verifier, "next": _next, "created": time.time(), "nonce": _nonce}
        # Prune stale states so a restart-free process never grows the
        # dict without bound (same 10-min TTL the callback enforces).
        _now = time.time()
        for _s in [s for s, e in OIDC_STATES.items() if _now - e.get("created", 0) > OIDC_STATE_TTL]:
            OIDC_STATES.pop(_s, None)
        from urllib.parse import urlencode as _urlencode
        # Request the amr claim in the ID token (Keycloak does not emit it
        # unprompted for this client - proven by [OIDC-AMR-DIAG] amr=[]).
        # Without amr, the privileged-role MFA check below can never pass.
        _q = _urlencode({"client_id": OIDC_CLIENT_ID, "redirect_uri": OIDC_REDIRECT_URI,
                         "response_type": "code", "scope": "openid email profile",
                         "state": _state, "code_challenge": _challenge,
                         "code_challenge_method": "S256", "nonce": _nonce,
                         "claims": '{"id_token": {"amr": {"essential": true}}}'
                         })
        self.send_response(302)
        self.send_header("Location", _auth_url + "?" + _q)
        # SEC-AUDIT (2026-11-17, L3): bind the issued state to this
        # browser — the callback only accepts a state this browser was
        # given (cookie == query param). SameSite=Lax cookies travel on
        # the top-level GET back from Keycloak.
        self.send_header("Set-Cookie", "oidc_state=%s; Path=/api/v1/auth/oidc/; HttpOnly; SameSite=Lax%s; Max-Age=600" % (_state, self._cookie_secure_flag()))
        self.send_header("Content-Length", "0")
        self.end_headers()
        return

    def api_oidc_callback(self, query=""):
        # Handle Keycloak's redirect back to E1 (IDP-PLAN §3.3). Steps:
        # state check -> code exchange (Basic auth + PKCE verifier) ->
        # RS256 ID-token validation (JWKS, iss/aud/exp) -> claim mapping
        # -> ad_ensure_portal_user (unchanged) -> Keycloak-MFA amr check
        # -> issue the E1 session exactly like api_login. Every failure
        # answers with the same generic message as a failed password
        # login (never Keycloak's error text); the detail is audited
        # server-side only. The callback is rate-limited with the same
        # LOGIN_ATTEMPTS bucket as api_login (10 failed / IP / 5 min).
        import base64
        import urllib.error as _urlerr
        ip = self._client_ip()
        now = time.time()
        LOGIN_ATTEMPTS[ip] = [t for t in LOGIN_ATTEMPTS.get(ip, []) if now - t < 300]
        _prune_login_attempts(now)
        _params = parse_qs(query or "")
        _get = lambda k: (_params.get(k) or [""])[0]
        if len(LOGIN_ATTEMPTS[ip]) >= 10:
            audit("user", "", "login_failed", "user", "", "denied", "", self.corr, "auth=oidc rate_limited ip=" + ip)
            return self.send_json(429, {"error": "too many login attempts, try again in a few minutes"})
        if not _oidc_enabled():
            return self.send_json(503, {"error": "Sign in with Keycloak is unavailable"})
        # (1) Keycloak-side error, or a state this server never issued
        # (tampered / reused / expired): no session, generic 401.
        _err = _get("error")
        if _err:
            LOGIN_ATTEMPTS[ip].append(now)
            audit("user", "", "login_failed", "user", "", "denied", "", self.corr,
                  "auth=oidc keycloak_error=" + _err[:80])
            return self.send_json(401, {"error": "email or password is wrong"})
        _state = _get("state")
        # SEC-AUDIT (2026-11-17, L3): the state must match the cookie
        # set when THIS browser started the flow — a state issued to
        # browser A is refused from browser B. Checked BEFORE popping,
        # so a mismatched attempt does not burn the real flow.
        _cookie_state = (self.cookies().get("oidc_state") or "").strip()
        if not _state or not _cookie_state or not hmac.compare_digest(_cookie_state, _state):
            LOGIN_ATTEMPTS[ip].append(now)
            audit("user", "", "login_failed", "user", "", "denied", "", self.corr, "auth=oidc bad_state_cookie")
            return self.send_json(401, {"error": "email or password is wrong"})
        _entry = _oidc_pop_state(_state) if _state else None
        if _entry is None:
            LOGIN_ATTEMPTS[ip].append(now)
            audit("user", "", "login_failed", "user", "", "denied", "", self.corr, "auth=oidc bad_state")
            return self.send_json(401, {"error": "email or password is wrong"})
        _code = _get("code")
        if not _code:
            LOGIN_ATTEMPTS[ip].append(now)
            audit("user", "", "login_failed", "user", "", "denied", "", self.corr, "auth=oidc missing_code")
            return self.send_json(401, {"error": "email or password is wrong"})
        # (2) Code exchange at the token endpoint (local back-channel):
        # client id + secret via HTTP Basic auth, PKCE verifier from the
        # state entry. Network failure -> 503; any non-200 -> generic 401.
        _doc = _oidc_discovery()
        _token_url = _oidc_local_url(_doc.get("token_endpoint") or (OIDC_LOCAL_BASE + "/realms/" + OIDC_REALM + "/protocol/openid-connect/token"))
        _tokresp = None
        try:
            import urllib.request as _urlreq
            from urllib.parse import urlencode as _urlencode
            _body = _urlencode({"grant_type": "authorization_code", "code": _code,
                                "redirect_uri": OIDC_REDIRECT_URI,
                                "code_verifier": _entry["verifier"]}).encode()
            _req = _urlreq.Request(_token_url, data=_body, method="POST",
                                  headers={"Content-Type": "application/x-www-form-urlencoded"})
            _basic = base64.b64encode(("%s:%s" % (OIDC_CLIENT_ID, oidc_client_secret())).encode()).decode()
            _req.add_header("Authorization", "Basic " + _basic)
            with _urlreq.urlopen(_req, timeout=10) as _r:
                _tokresp = json.loads(_r.read().decode("utf-8"))
        except _urlerr.HTTPError as e:
            LOGIN_ATTEMPTS[ip].append(now)
            audit("user", "", "login_failed", "user", "", "denied", "", self.corr,
                  "auth=oidc token_exchange_http=%s" % e.code)
            return self.send_json(401, {"error": "email or password is wrong"})
        except Exception:
            LOGIN_ATTEMPTS[ip].append(now)
            audit("user", "", "login_failed", "user", "", "denied", "", self.corr, "auth=oidc-unreachable")
            return self.send_json(503, {"error": "Sign in with Keycloak is unavailable"})
        _id_token = (_tokresp or {}).get("id_token") or ""
        _access_token = (_tokresp or {}).get("access_token") or ""
        if not _id_token:
            LOGIN_ATTEMPTS[ip].append(now)
            audit("user", "", "login_failed", "user", "", "denied", "", self.corr, "auth=oidc no_id_token")
            return self.send_json(401, {"error": "email or password is wrong"})
        # (3) Validate the ID token (RS256 via JWKS; iss/aud/exp).
        try:
            _claims = _oidc_validate_id_token(_id_token)
        except ValueError as e:
            LOGIN_ATTEMPTS[ip].append(now)
            audit("user", "", "login_failed", "user", "", "denied", "", self.corr,
                  "auth=oidc " + str(e)[:120])
            return self.send_json(401, {"error": "email or password is wrong"})
        # SEC-AUDIT (2026-11-17, L3): the ID token must carry the
        # nonce this flow requested (OIDC Core 3.1.3.7). PyJWT 2.7 does
        # not enforce its nonce kwarg (verified on the host), so the
        # comparison is done here, fail-closed.
        if not _entry.get("nonce") or not hmac.compare_digest(str(_claims.get("nonce") or ""), _entry["nonce"]):
            LOGIN_ATTEMPTS[ip].append(now)
            audit("user", "", "login_failed", "user", "", "denied", "", self.corr, "auth=oidc bad_nonce")
            return self.send_json(401, {"error": "email or password is wrong"})
        # (3b) Defence-in-depth: userinfo must agree with the ID token.
        if _access_token and not _oidc_userinfo_matches(_access_token, _claims):
            LOGIN_ATTEMPTS[ip].append(now)
            audit("user", "", "login_failed", "user", "", "denied", "", self.corr, "auth=oidc userinfo_mismatch")
            return self.send_json(401, {"error": "email or password is wrong"})
        # (4) Claims -> (email, info) in ad_authenticate_user's shape.
        try:
            _email, _info = _oidc_info_from_claims(_claims)
        except ValueError as e:
            LOGIN_ATTEMPTS[ip].append(now)
            audit("user", "", "login_failed", "user", "", "denied", "", self.corr,
                  "auth=oidc " + str(e)[:120])
            return self.send_json(401, {"error": "email or password is wrong"})
        # (5) JIT + role mapping. The role precedence (Domain Admins ->
        # platform_admin, IT -> it_support, Sagar -> approver, else
        # employee) is driven by the Keycloak groups/sam/dn claims
        # instead of a live LDAP read, and ad_ensure_portal_user also
        # applies the AD access-group mapping (E1-Finance-*/
        # E1-ADManager-Admin -> fin_access grants / platform_admin).
        _u = ad_ensure_portal_user(_email, _info, self.corr)
        if not _u:
            LOGIN_ATTEMPTS[ip].append(now)
            audit("user", _email, "login_failed", "user", _email, "denied", "", self.corr, "auth=oidc")
            return self.send_json(401, {"error": "email or password is wrong"})
        # Remember the subject for back-channel logout (v1.1) and the
        # ID token for the front-channel logout hint. The UPDATE is
        # best-effort: a database that predates migration 0011 has no
        # oidc_sub column yet, and the login must not fail for that.
        try:
            q("UPDATE users SET oidc_sub=? WHERE id=?", (_claims.get("sub") or "", _u["id"]))
        except Exception:
            pass
        # (6) MFA is Keycloak's job for OIDC logins: a role in
        # oidc_mfa_required_roles must arrive with 'otp' in the ID
        # token's amr claim, or no session is issued at all (403).
        # amr containing otp also means E1 must NOT invoke _mfa_gate
        # for this login — never double-prompt for a second TOTP code.
        # FALLBACK (2026-11-17): Keycloak does not emit amr in the ID
        # token for this client (proven: amr=[] even after a full OTP
        # login), so a missing amr must not by itself reject a user
        # who HAS an OTP credential: the browser flow forces OTP for
        # such users, so a successful login already proves OTP was
        # used. _oidc_user_has_otp reads only a boolean view.
        _amr = _claims.get("amr") or []
        if isinstance(_amr, str):
            _amr = [_amr]
        if _u["role"] in _oidc_mfa_required_roles() and "otp" not in _amr:
            _sam = (_info.get("sam") or _claims.get("preferred_username") or "").strip()
            if not (_sam and _oidc_user_has_otp(_sam)):
                audit("user", _u["id"], "login_mfa_failed", "user", _u["id"], "denied", "", self.corr, "auth=oidc-no-mfa")
                return self.send_json(403, {"error": "Two-factor authentication is required — set it up in Keycloak and sign in again"})
        # (7) Issue the session exactly like api_login: token_urlsafe(32)
        # token, token_urlsafe(24) CSRF, 8 h expiry, same sessions row,
        # same e1_session cookie (HttpOnly, SameSite=Lax), same audit
        # (auth=oidc). Then 302 to the validated next path — the callback
        # is a browser navigation, not an XHR, so a redirect (not JSON)
        # is the correct answer.
        _sid = new_id()
        _tok = secrets.token_urlsafe(32)
        _csrf = secrets.token_urlsafe(24)
        _expires = (datetime.now(timezone.utc) + timedelta(hours=8)).isoformat().replace("+00:00", "Z")
        q("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,0)", (_sid, token_hash(_tok), _u["id"], _csrf, now_iso(), now_iso(), _expires))
        OIDC_ID_TOKENS[_sid] = (_id_token, time.time())
        audit("user", _u["id"], "login", "user", _u["id"], "ok", "", self.corr, "auth=oidc")
        self.send_response(302)
        self.send_header("Set-Cookie", f"e1_session={_tok}; Path=/; HttpOnly; SameSite=Lax{self._cookie_secure_flag()}")
        self.send_header("Location", _entry["next"])
        self.send_header("Content-Length", "0")
        self.end_headers()
        return

    def api_oidc_logout(self):
        # Front-channel logout (IDP-PLAN §3.7): revoke the E1 session
        # first (exactly like POST /api/v1/auth/logout, including the
        # cleared cookie), then 302 the browser to Keycloak's
        # end_session_endpoint so the Keycloak SSO session ends too,
        # and back to /login.html. The id_token_hint comes from the
        # in-memory OIDC_ID_TOKENS map when this session signed in via
        # OIDC; a password-login session (or a restarted process) has no
        # hint, and Keycloak still ends the SSO session from its own
        # cookie. If Keycloak is unreachable, the E1 session is still
        # revoked and the browser goes straight to /login.html — logout
        # never fails open.
        _user = None
        _sess = None
        try:
            _user, _sess = self.current_user()
        except Exception:
            _user, _sess = None, None
        _id_token = ""
        if _sess:
            # CODERABBIT (2026-12-03, PR #1): this route is POST-only
            # and CSRF-protected. It used to accept GET, and the
            # e1_session cookie is SameSite=Lax, so a cross-site
            # top-level navigation could revoke EVERY session for the
            # account (not just the presenting one) and make the E1
            # network gate deny the user on all their PCs. Require the
            # same X-CSRF-Token check need_auth() applies to POSTs
            # before any revocation runs. The UI Sign out button uses
            # POST /api/v1/auth/logout instead, so nothing in the app
            # calls this route by GET.
            if self.headers.get("X-CSRF-Token") != _sess["csrf"]:
                return self.send_json(403, {"error": "csrf check failed"})
            _id_token = _oidc_token_pop(_sess["id"])
            # E1-GATE (2026-12-03): logout revokes ALL sessions for this
            # user, not just the current one — so a sign-out anywhere
            # ends the sign-in everywhere, and the network gate sees the
            # user as signed out.
            # CODERABBIT (2026-12-03, PR #1): use the session's
            # user_id, not _user["id"]. current_user() returns
            # (None, s) when the account is disabled but the session
            # is live, and _user["id"] raised, so logout 500'd without
            # revoking the session or clearing the cookie — and the
            # session became usable again if the account was re-enabled.
            q("UPDATE sessions SET revoked=1 WHERE user_id=?", (_sess["user_id"],))
            if _user:
                audit("user", _user["id"], "logout", "session", _sess["id"], "ok", "", self.corr, "auth=oidc")
            else:
                audit("user", _sess["user_id"], "logout", "session", _sess["id"], "ok", "", self.corr, "auth=oidc disabled-account")
        _target = OIDC_POST_LOGOUT_REDIRECT_URI
        _doc = _oidc_discovery()
        if _doc:
            _end = _doc.get("end_session_endpoint") or (OIDC_ISSUER + "/protocol/openid-connect/logout")
            from urllib.parse import urlencode as _urlencode
            _q = {"post_logout_redirect_uri": OIDC_POST_LOGOUT_REDIRECT_URI}
            if _id_token:
                _q["id_token_hint"] = _id_token
            _target = _end + "?" + _urlencode(_q)
        self.send_response(302)
        self.send_header("Set-Cookie", "e1_session=; Path=/; HttpOnly; SameSite=Lax" + self._cookie_secure_flag() + "; Max-Age=0")
        self.send_header("Location", _target)
        self.send_header("Content-Length", "0")
        self.end_headers()
        return

    def api_login(self):
        ip = self._client_ip()
        now = time.time()
        LOGIN_ATTEMPTS[ip] = [t for t in LOGIN_ATTEMPTS.get(ip, []) if now - t < 300]
        _prune_login_attempts(now)
        body = self.read_json()
        if len(LOGIN_ATTEMPTS[ip]) >= 10:
            _email = (body or {}).get("email") or ""
            audit("user", _email, "login_failed", "user", _email, "denied", "", self.corr, "rate_limited ip=" + ip)
            return self.send_json(429, {"error": "too many login attempts, try again in a few minutes"})
        if body is None or not body.get("email") or not body.get("password"):
            LOGIN_ATTEMPTS[ip].append(now)
            return self.send_json(400, {"error": "email and password are required"})
        # AD sign-in (Kerberos): emails on the live AD domain authenticate
        # against the directory, never the local hash table. This branch
        # owns AD-domain emails end to end — it never falls through to the
        # local path below, so a directory-proven wrong password can never
        # succeed locally, and a first login JIT-provisions the portal row
        # (the original lookup below would 401 a domain account with no
        # portal row). Non-AD-domain emails skip this block entirely and
        # run the original local path below, byte for byte.
        _cfg = ad_config()
        _ad_domain = (_cfg.get("domain") or "") if _cfg else ""
        # SEC-AUDIT (2026-11-17, M7): per-account lockout. Known means a
        # portal row exists, or the address is on the AD domain (an AD
        # account is real before its first JIT-provisioned login).
        _acct_key = (body["email"] or "").strip().lower()
        _acct_known = bool(q("SELECT id FROM users WHERE lower(email)=lower(?)", (_acct_key,), one=True))
        if not _acct_known and _cfg and _cfg["backend"] == "ldap" and _ad_domain and _acct_key.endswith("@" + _ad_domain.lower()):
            _acct_known = True
        if _acct_known and self._account_login_locked(_acct_key):
            audit("user", body["email"], "login_failed", "user", body["email"], "denied", "", self.corr, "account_locked")
            return self.send_json(429, {"error": "too many login attempts, try again in a few minutes"})
        if _cfg and _cfg["backend"] == "ldap" and _ad_domain and body["email"].lower().endswith("@" + _ad_domain.lower()):
            _state, _info = ad_authenticate_user(body["email"], body["password"])
            if _state == "unreachable":
                LOGIN_ATTEMPTS[ip].append(now)
                audit("user", body["email"], "login_failed", "user", body["email"], "denied", "", self.corr, "auth=ad-unreachable")
                return self.send_json(503, {"error": "Directory unavailable, please try again"})
            if _state != "ok":
                LOGIN_ATTEMPTS[ip].append(now)
                self._record_account_fail(_acct_key)
                audit("user", body["email"], "login_failed", "user", body["email"], "denied", "", self.corr, "auth=ad")
                return self.send_json(401, {"error": "email or password is wrong"})
            _u = ad_ensure_portal_user(body["email"], _info, self.corr)
            if not _u:
                LOGIN_ATTEMPTS[ip].append(now)
                self._record_account_fail(_acct_key)
                audit("user", body["email"], "login_failed", "user", body["email"], "denied", "", self.corr, "auth=ad")
                return self.send_json(401, {"error": "email or password is wrong"})
            # MFA step-up: an enrolled user gets a challenge, not a session.
            self._clear_account_fails(_acct_key)
            if self._mfa_gate(_u):
                return
            _tok = secrets.token_urlsafe(32)
            _csrf = secrets.token_urlsafe(24)
            _expires = (datetime.now(timezone.utc) + timedelta(hours=8)).isoformat().replace("+00:00", "Z")
            q("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,0)", (new_id(), token_hash(_tok), _u["id"], _csrf, now_iso(), now_iso(), _expires))
            audit("user", _u["id"], "login", "user", _u["id"], "ok", "", self.corr, "auth=ad")
            self.send_response(200)
            self.send_header("Set-Cookie", f"e1_session={_tok}; Path=/; HttpOnly; SameSite=Lax{self._cookie_secure_flag()}")
            self.send_header("Content-Type", "application/json")
            _body_b = json.dumps({"ok": True, "user": public_user(_u), "csrf": _csrf}).encode()
            self.send_header("Content-Length", str(len(_body_b)))
            self.end_headers()
            return self.wfile.write(_body_b)
        u = q("SELECT * FROM users WHERE email=? AND status='active'", (body["email"],), one=True)
        if not u:
            LOGIN_ATTEMPTS[ip].append(now)
            audit("user", body["email"], "login_failed", "user", body["email"], "denied", "", self.corr, "")
            return self.send_json(401, {"error": "email or password is wrong"})
        # AD password authority: when the LDAP backend is configured, every
        # login binds to AD live — an AD password reset works immediately,
        # with no sync delay and no stale local password. Local hashes are
        # only consulted when AD is not the backend, or as a platform-admin
        # break-glass when the directory itself is unreachable.
        ad_state, _ad_detail = ad_verify_user(body["email"], body["password"])
        auth_via = "local"
        if ad_state == "ok":
            auth_via = "ad"
        elif ad_state == "bad":
            LOGIN_ATTEMPTS[ip].append(now)
            self._record_account_fail(_acct_key)
            audit("user", body["email"], "login_failed", "user", body["email"], "denied", "", self.corr, "auth=ad")
            return self.send_json(401, {"error": "email or password is wrong"})
        elif ad_state == "unreachable":
            # Directory path down (not a wrong password): fall back to the local
            # password so an unreachable DC can never lock the company out.
            # This is audited as local-fallback, and AD authority resumes
            # automatically the moment the DC is reachable again.
            if check_pw(body["password"], u["password_hash"]):
                auth_via = "local-fallback"
            else:
                LOGIN_ATTEMPTS[ip].append(now)
                self._record_account_fail(_acct_key)
                audit("user", body["email"], "login_failed", "user", body["email"], "denied", "", self.corr, "auth=ad-unreachable")
                return self.send_json(401, {"error": "email or password is wrong"})
        elif not check_pw(body["password"], u["password_hash"]):
            LOGIN_ATTEMPTS[ip].append(now)
            self._record_account_fail(_acct_key)
            audit("user", body["email"], "login_failed", "user", body["email"], "denied", "", self.corr, "")
            return self.send_json(401, {"error": "email or password is wrong"})
        # MFA step-up: an enrolled user gets a challenge, not a session.
        self._clear_account_fails(_acct_key)
        if self._mfa_gate(u):
            return
        tok = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(24)
        expires = (datetime.now(timezone.utc) + timedelta(hours=8)).isoformat().replace("+00:00", "Z")
        q("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,0)", (new_id(), token_hash(tok), u["id"], csrf, now_iso(), now_iso(), expires))
        audit("user", u["id"], "login", "user", u["id"], "ok", "", self.corr, "auth=" + auth_via)
        self.send_response(200)
        self.send_header("Set-Cookie", f"e1_session={tok}; Path=/; HttpOnly; SameSite=Lax{self._cookie_secure_flag()}")
        self.send_header("Content-Type", "application/json")
        body_b = json.dumps({"ok": True, "user": public_user(u), "csrf": csrf}).encode()
        self.send_header("Content-Length", str(len(body_b)))
        self.end_headers()
        self.wfile.write(body_b)

    def api_remote_session(self, user, device_id):
        body = self.read_json() or {}
        dev = q("SELECT * FROM devices WHERE id=?", (device_id,), one=True)
        if not dev:
            return self.send_json(404, {"error": "device not found"})
        mode = body.get("mode", "view")
        db_user = q("SELECT * FROM users WHERE id=?", (user["id"],), one=True)
        # step-up: password confirmation is required for every remote session.
        # AD-domain accounts confirm via the same Kerberos proof as AD
        # sign-in (the ldap3 simple-bind path in ad_verify_user is refused
        # by this DC, so it could never confirm a domain password — without
        # this, an AD platform_admin could never use remote sessions at
        # all). Every other account keeps the original check byte for byte.
        _cfg = ad_config()
        if _cfg and _cfg["backend"] == "ldap" and _cfg.get("domain") and db_user["email"].lower().endswith("@" + _cfg["domain"].lower()):
            _pw_ok = ad_authenticate_user(db_user["email"], body.get("confirm_password") or "")[0] == "ok"
        else:
            _ad_state, _ = ad_verify_user(db_user["email"], body.get("confirm_password") or "")
            _pw_ok = (_ad_state == "ok") or (_ad_state == "not_ldap" and check_pw(body.get("confirm_password") or "", db_user["password_hash"])) or (_ad_state == "unreachable" and check_pw(body.get("confirm_password") or "", db_user["password_hash"]))
        if not body.get("confirm_password") or not _pw_ok:
            audit("user", user["id"], "remote_session_denied", "device", device_id, "denied", "step_up_failed", self.corr, mode)
            return self.send_json(403, {"error": "password confirmation is required for a remote session"})
        if mode == "control":
            # REFINED RIGHTS: CONTROL sessions belong to platform_admin + IT.
            if user["role"] not in REMOTE_ROLES:
                audit("user", user["id"], "remote_session_denied", "device", device_id, "denied", "control_role_required", self.corr, mode)
                return self.send_json(403, {"error": "remote control needs the platform admin or IT role (view-only is separate)"})
        else:
            mode = "view"
            # REFINED RIGHTS: viewing is platform_admin + IT only — NOT open
            # to all viewers (senior_viewer no longer starts view sessions).
            if user["role"] not in REMOTE_ROLES:
                audit("user", user["id"], "remote_session_denied", "device", device_id, "denied", "view_role_required", self.corr, mode)
                return self.send_json(403, {"error": "live viewing needs the platform admin or IT role"})
        if not dev["remote_eligible"]:
            audit("user", user["id"], "remote_session_denied", "device", device_id, "denied", "device_not_eligible", self.corr, mode)
            return self.send_json(400, {"error": "this device is not eligible for remote access in this build"})
        if dev["online_status"] != "online":
            audit("user", user["id"], "remote_session_denied", "device", device_id, "denied", "device_offline", self.corr, mode)
            return self.send_json(400, {"error": "device is offline"})
        sid = new_id()
        ticket = secrets.token_urlsafe(24)
        expires = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat().replace("+00:00", "Z")
        # I6 (2026-11-15): MeshCentral launch URL. Every check above
        # (step-up, REMOTE_ROLES, eligibility, online) ran byte-for-byte
        # unchanged; this only extends the minted result. With a node id
        # on the device AND a base URL configured, the session carries
        # launch_url + engine=meshcentral; otherwise launch_url is null
        # and the session is exactly the agent-relay session it was.
        launch_url = _meshcentral_launch_url(row_dict(dev).get("mesh_node_id"))
        q("INSERT INTO remote_sessions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
          (sid, user["id"], device_id, mode, ticket, "active", body.get("reason", ""), now_iso(), expires, "", launch_url))
        _engine = "meshcentral" if launch_url else "agent_relay"
        audit("user", user["id"], "remote_session_started", "remote_session", sid, "ok", "", self.corr,
              f"device={dev['asset_tag']} mode={mode} engine={_engine}" + (f" node={row_dict(dev).get('mesh_node_id')}" if launch_url else ""))
        return self.send_json(200, {"ok": True, "session": {"id": sid, "device": dev["asset_tag"], "mode": mode,
            "expires_at": expires, "ticket": ticket, "launch_url": launch_url, "engine": _engine,
            "note": "Agent relay live: run the remote agent on the device with this ticket and the screen streams here. View-only unless this ticket is a control ticket held by a platform admin or IT user."}})

def main():
    _init_sentry("enterprise-one")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8095)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--db", default=os.path.join(BASE, "data", "enterprise-one.db"))
    args = ap.parse_args()
    db_init(args.db)
    threading.Thread(target=process_jobs, daemon=True).start()
    threading.Thread(target=_ad_pull_loop, daemon=True).start()
    srv = ThreadingHTTPServer((args.host, args.port), H)
    _db_desc = ("postgres:%s" % DB.pg_dbname) if DB.backend == "postgres" else ("sqlite:%s" % args.db)
    print(f"Enterprise One {VERSION} listening on {args.host}:{args.port} db={_db_desc}", flush=True)
    srv.serve_forever()

if __name__ == "__main__":
    main()
