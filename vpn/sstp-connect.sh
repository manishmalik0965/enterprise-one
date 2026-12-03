#!/bin/bash
# Enterprise One permanent SSTP link to the office network.
# Runs as root via the sstp-e1 systemd service (auto-restart on failure, enabled at boot).
# Server/user/DC IP come from /srv/clients/enterprise-one/vpn.env (0600, written by E1).
# The VPN password lives ONLY in /etc/ppp/chap-secrets (root-only) — never in argv, never in vpn.env.
set -u
ENV=/srv/clients/enterprise-one/vpn.env
[ -f "$ENV" ] || { echo "e1-sstp: no vpn.env yet — fill the Permanent link card in Enterprise One."; exit 0; }
set -a
# shellcheck disable=SC1090
. "$ENV"
set +a
[ -n "${SSTP_SERVER:-}" ] && [ -n "${SSTP_USER:-}" ] || { echo "e1-sstp: vpn.env incomplete"; exit 0; }
if ! grep -q "^\"$SSTP_USER\"[[:space:]]" /etc/ppp/chap-secrets 2>/dev/null; then
  echo "e1-sstp: no chap-secrets entry for $SSTP_USER — save the VPN card again."
  exit 0
fi
# nodefaultroute: only office traffic uses the tunnel; the VPS's other traffic is untouched.
# persist/maxfail 0: pppd redials forever on drop. systemd Restart=on-failure is the second backstop.
exec sstpc --log-level 3 --log-stderr --cert-warn --user "$SSTP_USER" "$SSTP_SERVER" \
  usepeerdns require-mschap-v2 noauth nodefaultroute persist maxfail 0 holdoff 5 ipparam e1-sstp
