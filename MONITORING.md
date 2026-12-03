# Enterprise One — Monitoring & Alerts (Layers 12 + 13)

Deployed 2026-11-13 on Contabo (169.58.147.238). Additive only: no
changes to `app.py`, `static/`, nginx config, or any service. No
service was restarted. No sign-ins, no DB writes, no messages sent.

## What is monitored

`monitor.py` probes every run (all stdlib Python, no dependencies):

| Probe | Target | Pass condition |
|---|---|---|
| `e1_healthz` | `https://enterprise.knkptravels.com/healthz` | HTTP 200 and body contains `"ok": true` |
| `e1_login` | `https://enterprise.knkptravels.com/login.html` | HTTP 200 |
| `hrms_root` | `http://127.0.0.1:8096/` | HTTP 200 and body contains `HRMS` (HRMS has no `/healthz` — every path serves the SPA login page, so the root page is the right probe) |
| `sstp_ppp0` | `ip link show ppp0` | interface exists and is UP |

A probe is a **failure** if the service is unreachable, returns
non-200 (or fails the body check), or takes over **10 seconds**.

## Schedule

- **Monitor:** systemd timer `enterprise-one-monitor.timer`, every
  5 minutes (`OnCalendar=*:0/5`, `Persistent=true`), runs
  `enterprise-one-monitor.service` as user `ubuntu`.
- **Log aggregation:** systemd timer
  `enterprise-one-log-aggregate.timer`, daily at **06:15 UTC**, runs
  `enterprise-one-log-aggregate.service` as `root` (needs journal +
  nginx-log read access).

Check status:

```bash
systemctl list-timers enterprise-one-monitor.timer enterprise-one-log-aggregate.timer
systemctl status enterprise-one-monitor.service   # last run result
tail -20 /srv/clients/enterprise-one/monitoring/metrics.log
```

Manual runs (no restart, no side effects beyond logs):

```bash
sudo -u ubuntu python3 /srv/clients/enterprise-one/monitor.py            # normal
sudo -u ubuntu python3 /srv/clients/enterprise-one/monitor.py --drill    # + known-bad port probe
python3 /srv/clients/enterprise-one/log-aggregate.py                      # daily summary now
python3 /srv/clients/enterprise-one/log-aggregate.py --hours 48          # other window
```

## Where things live (on Contabo)

| File | Purpose |
|---|---|
| `/srv/clients/enterprise-one/monitor.py` | Monitor + alert hook |
| `/srv/clients/enterprise-one/log-aggregate.py` | Daily log aggregation |
| `/srv/clients/enterprise-one/monitoring/metrics.log` | One JSON line per probe: `ts, service, url, status, latency_ms, ok, error`. Rotates past 10 MB (`metrics.log.1`) |
| `/srv/clients/enterprise-one/monitoring/alerts.log` | Every alert fired (FAILURE / STILL_FAILING / RECOVERY), plus delivery notes |
| `/srv/clients/enterprise-one/monitoring/state.json` | Rolling per-service state (ok/failing, since, last alert) |
| `/srv/clients/enterprise-one/monitoring/alert.conf` | Alert destination config (see below) |
| `/srv/clients/enterprise-one/monitoring/log-summary-YYYY-MM-DD.md` | Daily error summary |
| `/etc/systemd/system/enterprise-one-monitor.{service,timer}` | 5-min schedule |
| `/etc/systemd/system/enterprise-one-log-aggregate.{service,timer}` | Daily schedule |

## Alerting

Alert rules (in `monitor.py`):

- **FAILURE** on transition from OK to failing.
- **STILL_FAILING** once per hour while a service stays down
  (not on every 5-minute run).
- **RECOVERY** when a failing service responds again.

Delivery is pluggable via `monitoring/alert.conf` (`KEY=value`):

```ini
WEBHOOK_URL=https://hooks.example.com/services/XXXX   # POSTs a JSON payload
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USER=alerts@example.com
SMTP_PASS=
SMTP_FROM=alerts@example.com
SMTP_TO=owner@example.com
```

### ⚠️ Alert destination: NONE CONFIGURED — owner's choice

As deployed, `alert.conf` has every destination commented out.
Alerts are written **only** to `monitoring/alerts.log` and printed
to the service log — **nothing is sent to any person or service**.
To enable real notifications, the owner picks a destination
(webhook URL and/or SMTP mailbox) and fills it in; do not reuse
another service's credentials (e.g. the CRM SMTP) here.
Every alert line is tagged `NO DESTINATION CONFIGURED` until then.

## Log aggregation (Layer 12)

`log-aggregate.py` reads the last 24h of:

- `journalctl -u enterprise-one.service` and `-u hrms.service`
- `/home/crm/logs/nginx/error.log` — the enterprise vhost's
  `error_log`. **Note:** this file is shared with other vhosts, so
  lines are tagged `[enterprise]` (server
  `enterprise.knkptravels.com` or upstream `127.0.0.1:8095/8096`)
  vs `[other-vhost]`, and reported separately.
- `/var/log/nginx/error.log` (global nginx log)

Error lines (with `X-Correlation-ID` extracted where present) are
grouped by normalized message (timestamps, IPs, UUIDs, PIDs,
connection IDs and long numbers stripped), counted, and written to
`monitoring/log-summary-YYYY-MM-DD.md` with the top 20 groups, one
example line each, plus per-source totals.

First run (2026-11-13, last 24h): **12 error lines, 0 from E1/HRMS
themselves** — all 12 were CRM (`crm.knkptravels.com`) upstream
`connect() failed (111: Connection refused)` to `127.0.0.1:3040`
at 17:17 and 19:30 UTC, i.e. the CRM backend briefly refusing
connections; zero enterprise-scoped nginx errors, zero journal
errors (only service-start lines). The 111 global nginx warns are
routine `ssl_stapling` notices. The CRM upstream refusals are
outside this layer's scope — flagged here only as observed.

## Verification (2026-11-13)

- Manual monitor run: 4/4 probes OK (healthz 160 ms, login 40 ms,
  HRMS 20 ms, ppp0 25 ms), exit 0, no alerts.
- Failure drill (`--drill`, known-bad port `127.0.0.1:9`, no real
  service stopped): FAILURE alert written to `alerts.log`
  (`Connection refused`), exit 1; next normal run wrote a RECOVERY
  alert. Drill + recovery proven twice.
- Timer proven live: fired 20:35:02 CET, exit 0, appended 4 metric
  lines at 19:35:03 UTC.
- Log aggregation run manually: wrote
  `log-summary-2026-11-13.md` (see sample above).
- E1 login page still returns 200 after all work; `enterprise-one`,
  `hrms`, and `nginx` services all `active`, none restarted.
