#!/usr/bin/env python3
"""Enterprise One + HRMS monitor (Layer 13).

Probes E1 healthz + login page, HRMS root, and the SSTP tunnel (ppp0)
every run. Writes one JSON line per probe to monitoring/metrics.log,
keeps rolling state in monitoring/state.json, and fires alerts on
transition to failure, once per hour while still failing, and on
recovery.

Alerting is pluggable via monitoring/alert.conf (WEBHOOK_URL and/or
SMTP_* keys). If no destination is configured, alerts are written to
monitoring/alerts.log and printed -- nothing is sent anywhere.

Usage:
    python3 monitor.py              # normal scheduled run
    python3 monitor.py --drill      # also probe a known-bad port
                                    # (127.0.0.1:9) to exercise the
                                    # failure + alert path. Never
                                    # touches a real service.

Stdlib only. No credentials, no sign-ins, no writes to the live DB.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
MON_DIR = os.path.join(BASE, "monitoring")
METRICS_LOG = os.path.join(MON_DIR, "metrics.log")
ALERTS_LOG = os.path.join(MON_DIR, "alerts.log")
STATE_FILE = os.path.join(MON_DIR, "state.json")
CONF_FILE = os.path.join(MON_DIR, "alert.conf")

TIMEOUT_S = 10            # probe failure threshold (task spec)
REALERT_INTERVAL_S = 3600  # re-alert once per hour while still failing
MAX_METRICS_BYTES = 10 * 1024 * 1024  # rotate metrics.log past 10 MB

PROBES = [
    {
        "service": "e1_healthz",
        "url": "https://enterprise.knkptravels.com/healthz",
        "expect_status": 200,
        "expect_body": '"ok": true',
    },
    {
        "service": "e1_login",
        "url": "https://enterprise.knkptravels.com/login.html",
        "expect_status": 200,
        "expect_body": None,
    },
    {
        # HRMS has no /healthz endpoint: every path serves the SPA
        # login page, so the root page (expect 200 + "HRMS") is the
        # correct probe.
        "service": "hrms_root",
        "url": "http://127.0.0.1:8096/",
        "expect_status": 200,
        "expect_body": "HRMS",
    },
]

DRILL_PROBE = {
    "service": "drill_bad_port",
    "url": "http://127.0.0.1:9/",
    "expect_status": 200,
    "expect_body": None,
}


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def probe_http(spec):
    """One HTTP probe. Returns dict with ok/status/latency_ms/reason."""
    started = time.monotonic()
    try:
        req = urllib.request.Request(spec["url"], headers={"User-Agent": "e1-monitor/1.0"})
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            body = resp.read(65536).decode("utf-8", "replace")
            status = resp.status
    except urllib.error.HTTPError as e:
        latency = int((time.monotonic() - started) * 1000)
        return {"service": spec["service"], "url": spec["url"], "status": e.code,
                "latency_ms": latency, "ok": False,
                "error": "HTTP %d (expected %d)" % (e.code, spec["expect_status"])}
    except Exception as e:  # unreachable / timeout / DNS / TLS
        latency = int((time.monotonic() - started) * 1000)
        return {"service": spec["service"], "url": spec["url"], "status": None,
                "latency_ms": latency, "ok": False,
                "error": "%s: %s" % (type(e).__name__, e)}
    latency = int((time.monotonic() - started) * 1000)
    if status != spec["expect_status"]:
        return {"service": spec["service"], "url": spec["url"], "status": status,
                "latency_ms": latency, "ok": False,
                "error": "HTTP %d (expected %d)" % (status, spec["expect_status"])}
    if latency > TIMEOUT_S * 1000:
        return {"service": spec["service"], "url": spec["url"], "status": status,
                "latency_ms": latency, "ok": False,
                "error": "slow: %d ms > %d ms" % (latency, TIMEOUT_S * 1000)}
    if spec["expect_body"] and spec["expect_body"] not in body:
        return {"service": spec["service"], "url": spec["url"], "status": status,
                "latency_ms": latency, "ok": False,
                "error": "body check failed: %r not in response" % spec["expect_body"]}
    return {"service": spec["service"], "url": spec["url"], "status": status,
            "latency_ms": latency, "ok": True, "error": None}


def probe_ppp0():
    """SSTP tunnel check: ppp0 interface must exist and be UP."""
    started = time.monotonic()
    try:
        out = subprocess.run(["ip", "link", "show", "ppp0"],
                             capture_output=True, text=True, timeout=10)
    except Exception as e:
        latency = int((time.monotonic() - started) * 1000)
        return {"service": "sstp_ppp0", "url": "ppp0",
                "status": None, "latency_ms": latency, "ok": False,
                "error": "%s: %s" % (type(e).__name__, e)}
    latency = int((time.monotonic() - started) * 1000)
    text = out.stdout or ""
    if out.returncode != 0 or "ppp0" not in text:
        return {"service": "sstp_ppp0", "url": "ppp0",
                "status": None, "latency_ms": latency, "ok": False,
                "error": "ppp0 interface missing: %s" % (out.stderr.strip() or text.strip())}
    if ",UP," not in text and "UP" not in text.split(":", 2)[-1][:40]:
        return {"service": "sstp_ppp0", "url": "ppp0",
                "status": None, "latency_ms": latency, "ok": False,
                "error": "ppp0 present but not UP: %s" % text.strip().splitlines()[0]}
    return {"service": "sstp_ppp0", "url": "ppp0",
            "status": 0, "latency_ms": latency, "ok": True, "error": None}


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(state):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)
    os.replace(tmp, STATE_FILE)


def load_conf():
    """alert.conf: KEY=value lines, # comments. Empty/missing = no dest."""
    conf = {}
    try:
        with open(CONF_FILE) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                v = v.strip().strip('"').strip("'")
                if v:
                    conf[k.strip()] = v
    except FileNotFoundError:
        pass
    return conf


def append_alert_log(line):
    with open(ALERTS_LOG, "a") as f:
        f.write(line + "\n")


def send_webhook(conf, payload):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(conf["WEBHOOK_URL"], data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        resp.read(1024)
    return "webhook %s" % conf["WEBHOOK_URL"]


def send_smtp(conf, subject, body):
    import smtplib
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["From"] = conf.get("SMTP_FROM", conf["SMTP_USER"])
    msg["To"] = conf["SMTP_TO"]
    msg["Subject"] = subject
    msg.set_content(body)
    host = conf.get("SMTP_HOST", "localhost")
    port = int(conf.get("SMTP_PORT", "587"))
    with smtplib.SMTP(host, port, timeout=15) as s:
        s.starttls()
        if conf.get("SMTP_USER"):
            s.login(conf["SMTP_USER"], conf.get("SMTP_PASS", ""))
        s.send_message(msg)
    return "smtp %s:%d -> %s" % (host, port, conf["SMTP_TO"])


def alert(kind, service, reason, result):
    """Fire an alert (failure / recovery / still-failing reminder).

    kind: 'FAILURE', 'RECOVERY', or 'STILL_FAILING'.
    Always records to alerts.log; additionally POSTs to a webhook
    and/or sends SMTP mail ONLY if configured in alert.conf.
    """
    ts = now_iso()
    line = "%s %s service=%s reason=%s status=%s latency_ms=%s" % (
        ts, kind, service, reason,
        result.get("status"), result.get("latency_ms"))
    append_alert_log(line)
    print(line)
    conf = load_conf()
    payload = {"ts": ts, "kind": kind, "service": service, "reason": reason,
               "status": result.get("status"), "latency_ms": result.get("latency_ms"),
               "url": result.get("url")}
    sent = []
    if conf.get("WEBHOOK_URL"):
        try:
            sent.append(send_webhook(conf, payload))
        except Exception as e:
            err = "%s %s webhook FAILED service=%s error=%s" % (ts, kind, service, e)
            append_alert_log(err)
            print(err)
    if conf.get("SMTP_TO"):
        try:
            sent.append(send_smtp(conf, "[E1 %s] %s: %s" % (kind, service, reason),
                                  json.dumps(payload, indent=2)))
        except Exception as e:
            err = "%s %s smtp FAILED service=%s error=%s" % (ts, kind, service, e)
            append_alert_log(err)
            print(err)
    if not conf.get("WEBHOOK_URL") and not conf.get("SMTP_TO"):
        note = "%s %s service=%s NO DESTINATION CONFIGURED -- alert logged locally only (see monitoring/alert.conf)" % (ts, kind, service)
        append_alert_log(note)
        print(note)
    elif sent:
        note = "%s %s service=%s sent via: %s" % (ts, kind, service, "; ".join(sent))
        append_alert_log(note)
        print(note)


def rotate_metrics_if_needed():
    try:
        if os.path.getsize(METRICS_LOG) > MAX_METRICS_BYTES:
            os.replace(METRICS_LOG, METRICS_LOG + ".1")
    except FileNotFoundError:
        pass


def main():
    drill = "--drill" in sys.argv
    os.makedirs(MON_DIR, exist_ok=True)
    rotate_metrics_if_needed()
    state = load_state()
    now = time.time()
    specs = list(PROBES)
    if drill:
        specs.append(DRILL_PROBE)
    results = []
    for spec in specs:
        results.append(probe_http(spec))
    results.append(probe_ppp0())

    with open(METRICS_LOG, "a") as f:
        for r in results:
            rec = {"ts": now_iso(), "service": r["service"], "url": r["url"],
                   "status": r["status"], "latency_ms": r["latency_ms"],
                   "ok": r["ok"], "error": r["error"]}
            f.write(json.dumps(rec) + "\n")

    for r in results:
        svc = r["service"]
        prev = state.get(svc, {})
        prev_ok = prev.get("ok", True)  # first run: assume previously OK
        if not r["ok"]:
            if prev_ok:
                alert("FAILURE", svc, r["error"], r)
                state[svc] = {"ok": False, "since": now_iso(), "last_alert_ts": now}
            elif now - prev.get("last_alert_ts", 0) >= REALERT_INTERVAL_S:
                alert("STILL_FAILING", svc, r["error"], r)
                state[svc]["last_alert_ts"] = now
            else:
                state[svc] = {"ok": False, "since": prev.get("since", now_iso()),
                              "last_alert_ts": prev.get("last_alert_ts", 0)}
        else:
            if not prev_ok:
                alert("RECOVERY", svc, "service is responding again", r)
            state[svc] = {"ok": True, "since": now_iso(), "last_alert_ts": 0}

    # Services in state that were not probed this run (e.g. the
    # drill_bad_port probe, which only exists with --drill): if one
    # was failing, record its recovery and drop it, so a synthetic
    # failure cannot linger as "still failing" forever.
    probed = {r["service"] for r in results}
    for svc in list(state):
        if svc not in probed:
            if not state[svc].get("ok", True):
                alert("RECOVERY", svc, "probe not present in this run (drill ended)",
                      {"service": svc, "url": "", "status": None, "latency_ms": 0})
            del state[svc]
    save_state(state)

    n_fail = sum(1 for r in results if not r["ok"])
    print("%s monitor run done: %d probes, %d failing" % (now_iso(), len(results), n_fail))
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
