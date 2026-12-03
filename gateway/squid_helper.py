#!/usr/bin/env python3
"""Squid external_acl helper: allow internet only while the user is
signed in to Enterprise One.

How Squid uses it (squid.conf):
    external_acl_type e1 children-startup=1 ttl=60 %LOGIN /usr/local/bin/squid_helper.py
    acl e1_signed external e1
    http_access allow e1_signed
    http_access deny all

Protocol: Squid sends one line per lookup: "<id> <username>".
We answer "<id> OK" or "<id> ERR". The username must be the user's
Enterprise One email (configure Squid auth, e.g. basic_ldap_auth or a
local password file, with the same email as the login name).

Config via environment:
    E1_CHECK_URL  default https://enterprise.blackgrass.xyz/api/v1/network/check
    E1_GATEWAY_KEY  the gateway key created in the portal (Integrations page)
                    - keep this file readable only by the Squid user.
    E1_CACHE_TTL  seconds to cache a user's answer (default 60). A short
                  TTL is what makes sign-out cut access quickly: at most
                  TTL seconds after sign-out, the next lookup re-checks
                  and denies.

Security notes:
- The portal check is HTTPS-only; never point this at an http:// URL.
- This helper never sees user passwords. It only asks the portal
  "does this email hold a live sign-in?".
- Sign-in lasts 8 hours; after expiry the portal answers denied until
  the user signs in again. Signing out revokes immediately.
"""
import json
import os
import sys
import time
import urllib.request

CHECK_URL = os.environ.get("E1_CHECK_URL", "https://enterprise.blackgrass.xyz/api/v1/network/check")
GATEWAY_KEY = os.environ.get("E1_GATEWAY_KEY", "")
TTL = int(os.environ.get("E1_CACHE_TTL", "60"))

_cache = {}  # email -> (allowed, checked_at)


def check(email):
    now = time.time()
    hit = _cache.get(email)
    if hit and now - hit[1] < TTL:
        return hit[0]
    try:
        req = urllib.request.Request(
            CHECK_URL + "?email=" + urllib.parse.quote(email),
            headers={"X-Gateway-Key": GATEWAY_KEY},
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            allowed = bool(json.loads(r.read() or b"{}").get("allowed"))
    except Exception:
        # Fail closed: if the portal cannot be reached, deny rather
        # than letting traffic through unchecked.
        allowed = False
    _cache[email] = (allowed, now)
    return allowed


def main():
    if not GATEWAY_KEY:
        sys.stderr.write("squid_helper: E1_GATEWAY_KEY is not set\n")
    for line in sys.stdin:
        parts = line.strip().split()
        if len(parts) < 2:
            continue
        req_id, username = parts[0], parts[1]
        sys.stdout.write(f"{req_id} {'OK' if check(username) else 'ERR'}\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
