# Network gate: internet only while signed in to Enterprise One

## The honest picture

A website cannot switch a computer's internet on or off. Internet is
controlled by the router / gateway / proxy that the computers route
through. So this portal is the **gatekeeper**, not the gate:

1. An employee signs in to Enterprise One (sign-in lasts 8 hours).
2. Your company gateway asks the portal, for that employee's email:
   `GET https://enterprise.blackgrass.xyz/api/v1/network/check?email=…`
   with header `X-Gateway-Key: <gateway key>`.
3. The portal answers `{"allowed": true}` only while the employee holds
   a live, unrevoked sign-in, otherwise `{"allowed": false}`.
4. The gateway allows traffic only on `allowed: true`.

Effects, exactly as requested:
- Signed in → internet works.
- Signed out → the next gateway check (within ~60 seconds with the
  Squid helper's default cache) denies, and internet stops.
- 8 hours after sign-in → the session expires, internet stops until
  the employee signs in again.
- An admin revoking all sessions, or revoking a gateway key, takes
  effect on the next check.

## Step 1 — create a gateway key (portal, platform admin only)

Integrations page → "Gateway keys" → Create gateway key → copy it
immediately (it is shown once, stored only as a hash). Put it only on
the gateway server. If it ever leaks, revoke it there and create a new
one — the old one stops working instantly.

## Step 2 — put the gateway in the path (pick one)

### Option A — Squid proxy (recommended, simplest on a Linux server)

1. Route all office traffic through Squid (set the proxy in DHCP /
   group policy / browser settings, and block direct outbound web
   traffic at the firewall so the proxy cannot be bypassed).
2. Install the helper:
   ```
   sudo cp squid_helper.py /usr/local/bin/squid_helper.py
   sudo chmod 700 /usr/local/bin/squid_helper.py
   sudo chown proxy:proxy /usr/local/bin/squid_helper.py
   ```
3. Give Squid the key (in /etc/environment for the Squid service, or
   a systemd EnvironmentFile readable only by root/proxy):
   ```
   E1_GATEWAY_KEY=<key from the portal>
   E1_CHECK_URL=https://enterprise.blackgrass.xyz/api/v1/network/check
   E1_CACHE_TTL=60
   ```
4. squid.conf (see the comment block at the top of squid_helper.py):
   ```
   external_acl_type e1 children-startup=1 ttl=60 %LOGIN /usr/local/bin/squid_helper.py
   acl e1_signed external e1
   http_access allow e1_signed
   http_access deny all
   ```
   Squid must authenticate users (basic auth, LDAP, or any auth whose
   login name is the employee's Enterprise One email) — the helper
   checks that email against the portal.
5. Test: sign in as an employee → browse works. Sign out → within a
   minute browsing stops. Sign in again → it works again.

### Option B — firewall / captive portal

Any firewall or captive portal that can call a REST endpoint per user
can use the same check: allow the session only while the check returns
`allowed: true`, re-checking at least every few minutes. The endpoint
and key are the same as above.

### Option C — per-PC agent (no central gateway)

A small agent on each PC polls the same endpoint for the PC's owner
and enables/disables the local firewall profile accordingly. This is
weaker (a user with local admin rights can stop the agent) — use it
only where there is no central gateway.

## What this does NOT do (yet)

- It does not create real company accounts: the portal still uses its
  local demo accounts. Before real employees use it, replace them with
  your real directory (the production gate in the design pack) and
  create one portal account per employee with their real work email.
- It does not filter *which* sites an employee may visit — that is the
  web-filter adapter, still not connected. This gate is all-or-nothing
  internet, on/off by sign-in state.
- The gateway key is a shared secret for the gateway, not per-user:
  protect the gateway server, rotate the key if it is ever exposed.
- If the portal itself is unreachable, the helper fails closed
  (denies). That is deliberate: an outage must not silently open the
  internet.
