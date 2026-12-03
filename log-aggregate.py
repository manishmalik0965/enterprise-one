#!/usr/bin/env python3
"""Enterprise One + HRMS log aggregation (Layer 12).

Reads the last 24h of:
  - systemd journal for enterprise-one.service and hrms.service
  - nginx error logs: /home/crm/logs/nginx/error.log (the enterprise
    vhost's error_log; NOTE it is shared with other vhosts, so lines
    are split into enterprise-relevant vs other-vhost) and
    /var/log/nginx/error.log (global)

Extracts error lines (with X-Correlation-ID where present), groups
them by normalized message (timestamps / IDs / numbers stripped),
counts occurrences, and writes a daily Markdown summary to
monitoring/log-summary-YYYY-MM-DD.md.

Usage:
    python3 log-aggregate.py            # last 24h, writes today's file
    python3 log-aggregate.py --hours 48 # other window

Stdlib only. Read-only: never touches the live DB or any service.
"""
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
MON_DIR = os.path.join(BASE, "monitoring")

NGINX_LOGS = ["/home/crm/logs/nginx/error.log", "/var/log/nginx/error.log"]
SERVICES = ["enterprise-one.service", "hrms.service"]

# nginx error levels that count as errors (warn/notice are reported
# separately as a count only).
NGINX_ERROR_LEVELS = ("[error]", "[crit]", "[alert]", "[emerg]")
JOURNAL_ERROR_RE = re.compile(
    r"\b(error|traceback|exception|critical|failed|refused|denied|panic)\b"
    r"|\b5\d\d\b", re.IGNORECASE)
CORR_RE = re.compile(r"[Xx]-Correlation-[Ii][Dd][:=]\s*([A-Za-z0-9\-_]+)")
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
NUM_RE = re.compile(r"\b\d{4,}\b")
HEX_RE = re.compile(r"\b0x[0-9a-f]+\b", re.I)
NGINX_TS_RE = re.compile(r"^\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2} ")
JOURNAL_TS_RE = re.compile(
    r"^[A-Z][a-z]{2} \d{2} \d{2}:\d{2}:\d{2} \S+ \S+(?:\[\d+\])?: ")


def normalize(msg):
    """Strip timestamps, IDs, numbers so repeats group together."""
    m = NGINX_TS_RE.sub("", msg)
    m = JOURNAL_TS_RE.sub("", m)
    m = UUID_RE.sub("<uuid>", m)
    m = IP_RE.sub("<ip>", m)
    m = HEX_RE.sub("<hex>", m)
    m = re.sub(r"\*\d+", "*<conn>", m)          # nginx connection id
    m = re.sub(r"\d+#\d+", "<pid>", m)          # nginx pid
    m = NUM_RE.sub("<n>", m)
    m = re.sub(r"\s+", " ", m).strip()
    return m[:200]


def parse_args():
    hours = 24
    for i, a in enumerate(sys.argv[1:]):
        if a == "--hours" and i + 1 < len(sys.argv[1:]):
            hours = int(sys.argv[i + 2])
    return hours


def journal_lines(service, hours):
    try:
        out = subprocess.run(
            ["journalctl", "-u", service, "--since", "%d hours ago" % hours,
             "--no-pager", "-o", "short"],
            capture_output=True, text=True, timeout=60)
    except Exception as e:
        return [], "journalctl failed: %s" % e
    lines = [l for l in out.stdout.splitlines() if l.strip()]
    return lines, None


def nginx_lines(path, since_dt):
    """Read an nginx error log, keep lines from the last `since_dt`.

    Only the plain (current, unrotated) file is read; rotated .gz
    files are out of scope for the daily summary.
    """
    kept, warns = [], 0
    try:
        with open(path, errors="replace") as f:
            for line in f:
                line = line.rstrip("\n")
                if not line.strip():
                    continue
                m = re.match(r"(\d{4})/(\d{2})/(\d{2}) (\d{2}):(\d{2}):(\d{2})", line)
                if m:
                    dt = datetime(*map(int, m.groups()), tzinfo=timezone.utc)
                    if dt < since_dt:
                        continue
                if any(lvl in line for lvl in NGINX_ERROR_LEVELS):
                    kept.append(line)
                elif "[warn]" in line:
                    warns += 1
    except FileNotFoundError:
        return [], 0, "file not found: %s" % path
    except PermissionError:
        return [], 0, "permission denied: %s" % path
    return kept, warns, None


def main():
    hours = parse_args()
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    os.makedirs(MON_DIR, exist_ok=True)

    groups = defaultdict(lambda: {"count": 0, "example": "", "sources": Counter(),
                                  "corr_ids": set(), "first": None, "last": None})
    totals = Counter()
    notes = []
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    for svc in SERVICES:
        lines, err = journal_lines(svc, hours)
        if err:
            notes.append(err)
            continue
        totals["journal_%s_lines" % svc] = len(lines)
        for line in lines:
            if JOURNAL_ERROR_RE.search(line):
                key = normalize(line)
                g = groups[key]
                g["count"] += 1
                g["sources"][svc] += 1
                if not g["example"]:
                    g["example"] = line.strip()
                m = CORR_RE.search(line)
                if m:
                    g["corr_ids"].add(m.group(1))
        totals["journal_%s_errors" % svc] = sum(
            g["sources"][svc] for g in groups.values())

    for path in NGINX_LOGS:
        label = "crm" if "home/crm" in path else "global"
        lines, warns, err = nginx_lines(path, since)
        if err:
            notes.append(err)
            continue
        totals["nginx_%s_error_lines" % label] = len(lines)
        totals["nginx_%s_warn_lines" % label] = warns
        for line in lines:
            # The enterprise vhost shares /home/crm/logs/nginx/error.log
            # with other vhosts: tag lines by server/upstream.
            if "enterprise.knkptravels.com" in line or "127.0.0.1:8095" in line \
                    or "127.0.0.1:8096" in line:
                scope = "enterprise"
            else:
                scope = "other-vhost"
            key = "[%s] %s" % (scope, normalize(line))
            g = groups[key]
            g["count"] += 1
            g["sources"]["nginx:%s (%s)" % (label, scope)] += 1
            if not g["example"]:
                g["example"] = line.strip()
            m = CORR_RE.search(line)
            if m:
                g["corr_ids"].add(m.group(1))

    out_path = os.path.join(MON_DIR, "log-summary-%s.md" % today)
    total_errors = sum(g["count"] for g in groups.values())
    ranked = sorted(groups.items(), key=lambda kv: -kv[1]["count"])

    with open(out_path, "w") as f:
        f.write("# E1 + HRMS log summary — %s\n\n" % today)
        f.write("Window: last %d hours (since %s UTC). Generated %s UTC.\n\n"
                % (hours, since.isoformat(timespec="seconds"), now_iso))
        f.write("## Totals\n\n")
        f.write("- Total error lines: **%d**\n" % total_errors)
        for k in sorted(totals):
            f.write("- %s: %d\n" % (k, totals[k]))
        f.write("\n")
        if notes:
            f.write("## Notes\n\n")
            for n in notes:
                f.write("- %s\n" % n)
            f.write("\n")
        f.write("## Top errors (by normalized message)\n\n")
        if not ranked:
            f.write("No error lines found in the window. Services are quiet.\n")
        for i, (key, g) in enumerate(ranked[:20], 1):
            srcs = ", ".join("%s x%d" % (s, c) for s, c in g["sources"].most_common())
            f.write("### %d. x%d — %s\n\n" % (i, g["count"], key))
            f.write("- Sources: %s\n" % srcs)
            if g["corr_ids"]:
                f.write("- X-Correlation-ID(s): %s\n"
                        % ", ".join(sorted(g["corr_ids"])[:5]))
            f.write("- Example:\n\n```\n%s\n```\n\n" % g["example"][:1000])
        if len(ranked) > 20:
            f.write("_%d further distinct errors omitted (see counts above)._\n"
                    % (len(ranked) - 20))

    print("window: last %d hours" % hours)
    for k in sorted(totals):
        print("  %s: %d" % (k, totals[k]))
    print("total error lines: %d, distinct normalized errors: %d"
          % (total_errors, len(ranked)))
    for key, g in ranked[:10]:
        print("  x%-4d %s" % (g["count"], key))
    print("wrote %s" % out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
