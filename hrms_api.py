#!/usr/bin/env python3
"""Enterprise One HRMS backend module (E1-native, stdlib only).

Mirrors the standalone HRMS (~/workspace/hrms-app/app.py) API shapes and
payroll maths, but stores everything in E1's own database under hr_*
tables and authenticates through E1 sessions (see app.py: need_auth(),
which already enforces the CSRF check for writes before delegating here
— this module deliberately does NOT re-check CSRF).

Identity/role mapping (E1 role -> HRMS role):
  platform_admin -> hr_admin
  manager        -> manager
  auditor        -> auditor (read-only: every write is 403, reads stay)
  everyone else  -> employee scope (own linked hr_employees row only)

Linked employee row: hr_employees.e1_user_id == E1 user id, else a
case-insensitive email match. HRMS audit rows go through E1's audit()
with target_type prefixed "hrms_" so GET audit-events can filter on it.

PII rule: employee-scope users see only their own row; managers see
team rows with bank_account, pan, aadhaar_last4, uan, esic_no, ifsc
stripped; auditors see rows with those same keys stripped. hr_admin
sees everything. No secrets are handled here: the only token this
module touches is the session CSRF value passed in by the caller, which
is never stored or logged.
"""
import calendar
import json
import re
import sys
from datetime import date, datetime
from urllib.parse import parse_qs

# ---- configurable statutory defaults (verify with a CA before real use) ----
PF_CEILING = 15000.0
ESI_CEILING = 21000.0
PT_SLABS = {
    "Delhi": 0, "Maharashtra": 200, "Karnataka": 200, "West Bengal": 200,
    "Gujarat": 200, "Telangana": 200, "Andhra Pradesh": 200, "Tamil Nadu": 0,
    "Uttar Pradesh": 0, "Haryana": 0, "Rajasthan": 0, "Madhya Pradesh": 0,
}
LEAVE_ENTITLEMENT = {"CL": 12, "SL": 12, "EL": 15}
SENSITIVE_KEYS = ("bank_account", "pan", "aadhaar_last4", "uan", "esic_no", "ifsc")
PREFIX = "/api/v1/hrms"

# DDL copied verbatim from ~/workspace/hrms_migrate.py SCHEMA, plus the one
# addition the Performance screen needs (see report): hr_review_cycles.
SCHEMA = {
    "hr_employees": """CREATE TABLE IF NOT EXISTS hr_employees(
        id TEXT PRIMARY KEY, user_id TEXT, emp_code TEXT UNIQUE, first_name TEXT,
        last_name TEXT, email TEXT, phone TEXT, department TEXT, designation TEXT,
        manager_id TEXT, joining_date TEXT, employment_type TEXT, status TEXT,
        dob TEXT, gender TEXT, pan TEXT, aadhaar_last4 TEXT, uan TEXT, esic_no TEXT,
        bank_account TEXT, ifsc TEXT, address TEXT, created_at TEXT, exited_date TEXT,
        e1_user_id TEXT)""",
    "hr_salary_structures": """CREATE TABLE IF NOT EXISTS hr_salary_structures(
        id TEXT PRIMARY KEY, employee_id TEXT, effective_from TEXT, basic REAL,
        hra REAL, special REAL, other_allow REAL, pf_applicable INTEGER,
        esi_applicable INTEGER, pt_state TEXT, active INTEGER)""",
    "hr_attendance": """CREATE TABLE IF NOT EXISTS hr_attendance(
        id TEXT PRIMARY KEY, employee_id TEXT, date TEXT, clock_in TEXT,
        clock_out TEXT, status TEXT, note TEXT)""",
    "hr_leaves": """CREATE TABLE IF NOT EXISTS hr_leaves(
        id TEXT PRIMARY KEY, employee_id TEXT, leave_type TEXT, from_date TEXT,
        to_date TEXT, days REAL, reason TEXT, status TEXT, approver_id TEXT,
        created_at TEXT)""",
    "hr_holidays": """CREATE TABLE IF NOT EXISTS hr_holidays(
        id TEXT PRIMARY KEY, date TEXT, name TEXT)""",
    "hr_payroll_runs": """CREATE TABLE IF NOT EXISTS hr_payroll_runs(
        id TEXT PRIMARY KEY, month TEXT UNIQUE, status TEXT, created_by TEXT,
        created_at TEXT, note TEXT)""",
    "hr_payslips": """CREATE TABLE IF NOT EXISTS hr_payslips(
        id TEXT PRIMARY KEY, run_id TEXT, employee_id TEXT, present_days REAL,
        lop_days REAL, basic REAL, hra REAL, special REAL, other_allow REAL,
        gross REAL, pf_emp REAL, pf_empr REAL, esi_emp REAL, esi_empr REAL,
        pt REAL, tds REAL, other_ded REAL, net REAL, breakup TEXT)""",
    "hr_settings": """CREATE TABLE IF NOT EXISTS hr_settings(
        key TEXT PRIMARY KEY, value TEXT)""",
    "hr_candidates": """CREATE TABLE IF NOT EXISTS hr_candidates(
        id TEXT PRIMARY KEY, name TEXT, email TEXT, phone TEXT, position TEXT,
        department TEXT, stage TEXT, status TEXT, source TEXT, applied_date TEXT,
        notes TEXT, created_at TEXT)""",
    "hr_reviews": """CREATE TABLE IF NOT EXISTS hr_reviews(
        id TEXT PRIMARY KEY, employee_id TEXT, reviewer_id TEXT, period TEXT,
        rating REAL, strengths TEXT, improvements TEXT, goals TEXT, status TEXT,
        created_at TEXT, updated_at TEXT)""",
    # ADDITION (not in the standalone schema or the migrate script): the
    # Performance screen has a cycle table, so cycles get their own table.
    "hr_review_cycles": """CREATE TABLE IF NOT EXISTS hr_review_cycles(
        id TEXT PRIMARY KEY, name TEXT, period TEXT, frequency TEXT,
        participants TEXT, status TEXT, created_at TEXT)""",
}
_schema_done = False


def _app():
    """E1 app module globals (q, row_dict, audit, now_iso, new_id).

    app.py imports this module at top, so importing app back would be
    circular; instead read the already-loaded module from sys.modules.
    When run as `python3 app.py` that module is __main__; when imported
    as a library it is `app`."""
    for name in ("__main__", "app"):
        mod = sys.modules.get(name)
        if mod is not None and hasattr(mod, "q") and hasattr(mod, "audit"):
            return mod
    raise RuntimeError("hrms_api: E1 app module (q/audit) not loaded")


def _q(sql, params=(), one=False):
    return _app().q(sql, params, one=one)


def _rd(r):
    return _app().row_dict(r)


def _audit(h, user, action, target_type, target_id, detail=""):
    _app().audit("user", user["id"], action, "hrms_" + target_type, target_id,
                 "ok", "", getattr(h, "corr", ""), detail[:500])


def ensure_schema():
    global _schema_done
    if _schema_done:
        return
    for ddl in SCHEMA.values():
        _q(ddl)
    _schema_done = True


def hr_role_for(e1_role):
    if e1_role == "platform_admin":
        return "hr_admin"
    if e1_role == "manager":
        return "manager"
    if e1_role == "auditor":
        return "auditor"
    return "employee"


def linked_employee(user):
    """The caller's own hr_employees row: e1_user_id match, else email."""
    row = _q("SELECT * FROM hr_employees WHERE e1_user_id=?", (user["id"],), one=True)
    if row:
        return _rd(row)
    if user.get("email"):
        row = _q("SELECT * FROM hr_employees WHERE lower(email)=lower(?)",
                 (user["email"],), one=True)
        if row:
            # B1 (item 2b): auto-link on first use. The email match used
            # to be looked up on every request but never persisted, so
            # the link stayed NULL forever. Persist e1_user_id the first
            # time a matching employee is found, so clock-in, leave
            # requests, balances and /payslips/me work from then on.
            # One UPDATE only, and only when the column is still NULL.
            if not row["e1_user_id"]:
                _q("UPDATE hr_employees SET e1_user_id=? WHERE id=?",
                   (user["id"], row["id"]))
                row = _q("SELECT * FROM hr_employees WHERE id=?",
                         (row["id"],), one=True)
            return _rd(row)
    return None


def link_employees_by_email():
    """B1 (item 2a/2c): one-time linking, run by the admin endpoint
    below. Matches every still-unlinked hr_employees row to the E1
    users row with the same email (case-insensitive) and persists
    e1_user_id. Idempotent: only rows with e1_user_id NULL are
    touched, and rows whose email matches no E1 user are skipped
    (they need an E1 account with that email first, or a manual
    e1_user_id assignment — the function never invents a link).
    Returns [{employee_id, emp_code, user_id, email}, ...] linked."""
    linked = []
    for e in _q("SELECT * FROM hr_employees WHERE e1_user_id IS NULL"):
        d = _rd(e)
        if not d.get("email"):
            continue
        u = _q("SELECT id FROM users WHERE lower(email)=lower(?) AND status='active'",
               (d["email"],), one=True)
        if not u:
            continue
        _q("UPDATE hr_employees SET e1_user_id=? WHERE id=?", (u["id"], d["id"]))
        linked.append({"employee_id": d["id"], "emp_code": d.get("emp_code"),
                       "user_id": u["id"], "email": d["email"]})
    return linked


def can_manage(hr_role, me_emp, emp):
    if hr_role == "hr_admin":
        return True
    if hr_role == "manager":
        return bool(me_emp and emp and emp.get("manager_id") == me_emp["id"])
    return False


def strip_sensitive(d):
    if d is None:
        return None
    out = dict(d)
    for k in SENSITIVE_KEYS:
        out.pop(k, None)
    return out


def scope_employee(d, hr_role, me_emp):
    """Apply the PII/visibility rule to one employee dict (or None)."""
    if d is None:
        return None
    if hr_role == "hr_admin":
        return d
    if hr_role in ("manager", "auditor"):
        return strip_sensitive(d)
    return d  # employee scope only ever receives its own row


def setting(k, default=""):
    r = _q("SELECT value FROM hr_settings WHERE key=?", (k,), one=True)
    return r["value"] if r else default


def set_setting(k, v):
    _q("INSERT INTO hr_settings (key, value) VALUES (?,?) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value", (k, v))


# ---- payslip PDF: copied verbatim from standalone (stdlib only) ----
def _pdf_esc(t):
    t = str(t).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return t.encode("latin-1", "replace").decode("latin-1")


def _pdf_money(v):
    try:
        return "Rs. %s" % format(float(v or 0), ",.2f")
    except Exception:
        return "Rs. 0.00"


def make_payslip_pdf(company, emp, p):
    lines = []
    lines.append((company, 18, True, False))
    lines.append(("Payslip", 15, True, False))
    lines.append(("", 10, False, False))
    ename = ((emp["first_name"] + " " + emp["last_name"]) if emp else "Employee")
    lines.append(("Employee: %s (%s)" % (ename, emp["emp_code"] if emp else ""), 11, False, False))
    lines.append(("Department: %s | Designation: %s" % (emp["department"] if emp else "", emp["designation"] if emp else ""), 11, False, False))
    lines.append(("Month: %s | Present: %s days | LOP: %s days" % (p["month"], p["present_days"], p["lop_days"]), 11, False, False))
    lines.append(("", 10, False, False))
    lines.append(("Earnings", 12, True, False))
    for label, key in (("Basic", "basic"), ("HRA", "hra"), ("Special allowance", "special"), ("Other allowances", "other_allow")):
        lines.append((label, 11, False, False)); lines.append((_pdf_money(p[key]), 11, False, True))
    lines.append(("Gross pay", 11, True, False)); lines.append((_pdf_money(p["gross"]), 11, True, True))
    lines.append(("", 10, False, False))
    lines.append(("Deductions", 12, True, False))
    for label, key in (("Provident Fund (employee)", "pf_emp"), ("ESI (employee)", "esi_emp"), ("Professional Tax", "pt"), ("TDS (estimate)", "tds"), ("Other deductions", "other_ded")):
        lines.append((label, 11, False, False)); lines.append((_pdf_money(p[key]), 11, False, True))
    lines.append(("", 10, False, False))
    lines.append(("Net pay", 13, True, False)); lines.append((_pdf_money(p["net"]), 13, True, True))
    lines.append(("", 10, False, False))
    lines.append(("Note: TDS is an estimate, not a filing. PF/ESI rates must be verified", 9, False, False))
    lines.append(("with a CA before a real payroll run.", 9, False, False))
    ops = ["BT"]
    y = 800
    i = 0
    while i < len(lines):
        text, size, bold, right = lines[i]
        font = "F2" if bold else "F1"
        if not right and i + 1 < len(lines) and lines[i + 1][3]:
            amt, asize, abold, _ = lines[i + 1]
            afont = "F2" if abold else "F1"
            w = len(amt) * 0.556 * asize
            ops.append("/%s %d Tf 48 %d Td (%s) Tj" % (font, size, y, _pdf_esc(text)))
            ops.append("/%s %d Tf %.1f %d Td (%s) Tj" % (afont, asize, 547 - w, y, _pdf_esc(amt)))
            i += 2
        else:
            ops.append("/%s %d Tf 48 %d Td (%s) Tj" % (font, size, y, _pdf_esc(text)))
            i += 1
        y -= 16 if size <= 11 else 20
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")
    objs = []
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += ("%d 0 obj\n" % n).encode() + body + b"\nendobj\n"
    xref_pos = len(out)
    out += ("xref\n0 %d\n" % (len(objs) + 1)).encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += ("%010d 00000 n \n" % off).encode()
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref_pos)).encode()
    return bytes(out)


# ---- payroll maths: copied exactly from standalone, hr_ tables ----
def tds_estimate_new_regime(monthly_gross):
    annual = monthly_gross * 12 - 75000
    if annual <= 0:
        return 0.0
    slabs = [(400000, 0.0), (800000, 0.05), (1200000, 0.10), (1600000, 0.15), (2000000, 0.20), (2400000, 0.25), (float("inf"), 0.30)]
    tax, prev = 0.0, 0.0
    for limit, rate in slabs:
        if annual > prev:
            tax += (min(annual, limit) - prev) * rate
            prev = limit
        else:
            break
    return round(tax * 1.04 / 12, 2)


def compute_pay(employee_id, month, lop_override=None, tds_override=None, other_ded=0.0):
    y, m = int(month[:4]), int(month[5:7])
    mdays = calendar.monthrange(y, m)[1]
    sundays = sum(1 for d in range(1, mdays + 1) if date(y, m, d).weekday() == 6)
    hol = _q("SELECT COUNT(*) c FROM hr_holidays WHERE substr(date,1,7)=?", (month,), one=True)["c"]
    working = mdays - sundays - hol
    att = _q("SELECT status, COUNT(*) c FROM hr_attendance WHERE employee_id=? AND substr(date,1,7)=? GROUP BY status", (employee_id, month))
    present = sum(r["c"] * (0.5 if r["status"] == "half" else 1.0) for r in att if r["status"] in ("present", "half"))
    s = _q("SELECT * FROM hr_salary_structures WHERE employee_id=? AND active=1 ORDER BY effective_from DESC LIMIT 1", (employee_id,), one=True)
    if not s:
        return None
    paid = 0.0
    for lv in _q("SELECT * FROM hr_leaves WHERE employee_id=? AND status='approved'", (employee_id,)):
        d0 = max(date.fromisoformat(lv["from_date"]), date(y, m, 1))
        d1 = min(date.fromisoformat(lv["to_date"]), date(y, m, mdays))
        if d1 >= d0:
            paid += (d1 - d0).days + 1
    lop = lop_override if lop_override is not None else max(0.0, working - present - paid)
    payable_days = max(0.0, mdays - lop)
    factor = payable_days / mdays if mdays else 0
    basic = round(s["basic"] * factor, 2)
    hra = round(s["hra"] * factor, 2)
    special = round(s["special"] * factor, 2)
    other = round(s["other_allow"] * factor, 2)
    gross = round(basic + hra + special + other, 2)
    # CB-017 backstop (port of the standalone fix): settings POST
    # now rejects non-numeric ceilings, but a bad value stored
    # before this fix must not 500 every payroll draft. Fall back
    # to the documented defaults instead of raising.
    try:
        pf_ceiling = float(setting("pf_ceiling", str(PF_CEILING)))
        esi_ceiling = float(setting("esi_ceiling", str(ESI_CEILING)))
    except (TypeError, ValueError):
        pf_ceiling, esi_ceiling = PF_CEILING, ESI_CEILING
    pf_wage = min(basic, pf_ceiling) if s["pf_applicable"] else 0.0
    pf_emp = round(pf_wage * 0.12, 2)
    pf_empr = round(min(pf_wage * 0.0833, 1250) + pf_wage * 0.0367 + pf_wage * 0.005 + pf_wage * 0.005, 2) if pf_wage else 0.0
    esi_emp = round(gross * 0.0075, 2) if (s["esi_applicable"] and gross <= esi_ceiling) else 0.0
    esi_empr = round(gross * 0.0325, 2) if (s["esi_applicable"] and gross <= esi_ceiling) else 0.0
    pt = PT_SLABS.get(s["pt_state"] or "Delhi", 0)
    tds = tds_override if tds_override is not None else tds_estimate_new_regime(gross)
    net = round(gross - pf_emp - esi_emp - pt - tds - other_ded, 2)
    return {"present_days": present, "lop_days": lop, "working_days": working, "paid_leave_days": paid,
            "basic": basic, "hra": hra, "special": special, "other_allow": other, "gross": gross,
            "pf_emp": pf_emp, "pf_empr": pf_empr, "esi_emp": esi_emp, "esi_empr": esi_empr,
            "pt": pt, "tds": tds, "other_ded": other_ded, "net": net,
            "pf_wage": pf_wage, "tds_note": "New-regime estimate only — verify with a CA."}


# ---- request handler ----
EMP_FIELDS = ["first_name", "last_name", "email", "phone", "department", "designation",
              "manager_id", "joining_date", "employment_type", "dob", "gender", "pan",
              "aadhaar_last4", "uan", "esic_no", "bank_account", "ifsc", "address"]
# CB-008 (human sweep 2026-11-16): e1_user_id is deliberately NOT in
# EMP_FIELDS any more — the E1-user link is set once (auto-link on
# first use, or POST /admin/link-employees) and must not be re-pointed
# by an employee PUT. A PUT that tries to set it is ignored.
SAL_FIELDS = ["basic", "hra", "special", "other_allow", "pt_state"]

# CB-006 (follow-up 2026-11-16): server-side validation for the
# employee create path. Same email shape as the standalone HRMS
# (EMAIL_RE) and the same ceiling rule as the standalone settings
# POST (CB-017: numeric, >= 0, <= 1,000,000).
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_CEILING = 1000000.0
# T4-001/002/004 (sweep v2, port of the standalone HRMS validators):
# names cap at 100 chars, dates are bounded (no future, no absurd past),
# angle brackets are rejected (stored markup is an XSS accident waiting
# for one unescaped render, even though every current render escapes).
MAX_NAME_LEN = 100
EARLIEST_JOINING = date(1950, 1, 1)
EARLIEST_DOB = date(1900, 1, 1)


def _valid_name(v, field):
    """Port of standalone _require_name/_opt_name: a supplied name must
    be at most 100 characters and must not contain < or >. Returns the
    (already stripped) value. Raises ValueError with a clear message."""
    s = v if isinstance(v, str) else ("" if v is None else str(v))
    if len(s) > MAX_NAME_LEN:
        raise ValueError("%s must be at most %d characters" % (field, MAX_NAME_LEN))
    if "<" in s or ">" in s:
        raise ValueError("%s must not contain < or >" % field)
    return s


def _valid_date_str(v, field, earliest=None):
    """CB-006: a supplied joining_date/dob must be a real YYYY-MM-DD
    date. Returns the stripped string, or None when absent/blank.
    Raises ValueError with a clear message on a bad date.
    T4-002 (port of the standalone _valid_date): no future date, and no
    date before `earliest` (joining 1950, dob 1900) — absurd past dates
    are rejected, not stored."""
    s = _txt_or_none(v)
    if s is None:
        return None
    try:
        d = date.fromisoformat(s)
    except ValueError:
        raise ValueError("%s must be a valid date (YYYY-MM-DD)" % field)
    if d > date.today():
        raise ValueError("%s cannot be in the future" % field)
    if earliest and d < earliest:
        raise ValueError("%s is too far in the past" % field)
    return s


def _ceiling_num(value, label):
    """CB-017 (port of the standalone HRMS _ceiling_num): a PF/ESI
    ceiling must be a number >= 0 and <= MAX_CEILING. Raises
    ValueError with a clear message otherwise."""
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ValueError("%s is required" % label)
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise ValueError("%s must be a number" % label)
    if n < 0:
        raise ValueError("%s cannot be negative" % label)
    if n > MAX_CEILING:
        raise ValueError("%s looks too large (maximum %s)" % (label, format(MAX_CEILING, ",.0f")))
    return n


def _txt_or_none(v):
    """Trimmed string, or None when absent/blank (CB-008: an empty
    string means 'no change', never NULL the stored value)."""
    if v is None:
        return None
    if isinstance(v, str):
        v = v.strip()
        return v if v else None
    return v


def _salary_num(v, field):
    """Parse one salary number (CB-008/CB-007: garbage must 400 BEFORE
    any row is written, never ValueError mid-write). Blank/None -> 0.
    T4-003 (port of the standalone _salary_num): negative is a 400."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return 0.0
    try:
        n = float(v)
    except (TypeError, ValueError):
        raise ValueError("%s must be a number" % field)
    if n < 0:
        raise ValueError("%s cannot be negative" % field)
    return n


def _body(h):
    b = h.read_json()
    if b is None:
        h.send_json(400, {"error": "invalid JSON body"})
        return None
    return b


def handle(h, user, sess, path, query):
    """Serve one /api/v1/hrms/* request. The caller (app.py api()) has
    already run need_auth(), so the user is signed in and, for writes,
    the CSRF check has passed. Returns after sending a response."""
    ensure_schema()
    m = h.command
    hr_role = hr_role_for(user["role"])
    # Auditor rule: read-only — every write is 403, before any other check.
    if m in ("POST", "PUT", "PATCH", "DELETE") and hr_role == "auditor":
        return h.send_json(403, {"error": "auditor is read-only"})
    rest = path[len(PREFIX):] or "/"
    me_emp = linked_employee(user)
    qs = parse_qs(query or {})

    def salary_of(eid):
        return _rd(_q("SELECT * FROM hr_salary_structures WHERE employee_id=? AND active=1 ORDER BY effective_from DESC LIMIT 1", (eid,), one=True))

    # ---- me / dashboard ----
    if rest == "/me" and m == "GET":
        return h.send_json(200, {"user": user, "hr_role": hr_role, "csrf": sess["csrf"],
                                 "employee": me_emp, "company": setting("company_name", "My Company")})
    # B1 (item 2c): one-time employee linking, hr_admin only. Runs
    # link_employees_by_email() (email match, idempotent) and reports
    # exactly which rows were linked, so the run is reviewable in the
    # audit trail. This is the ONLY sanctioned bulk-link path — never
    # a manual DB edit from a shell.
    if rest == "/admin/link-employees" and m == "POST":
        if hr_role != "hr_admin":
            return h.send_json(403, {"error": "HR admin only"})
        linked = link_employees_by_email()
        _audit(h, user, "employees_linked", "employee", "by-email",
               "%d linked" % len(linked))
        return h.send_json(200, {"ok": True, "linked": linked, "count": len(linked)})
    if rest == "/dashboard" and m == "GET":
        emps = _q("SELECT * FROM hr_employees WHERE status='active'")
        today = date.today().isoformat()
        att_today = _q("SELECT COUNT(*) c FROM hr_attendance WHERE date=? AND status IN ('present','half')", (today,), one=True)["c"]
        pend = _q("SELECT COUNT(*) c FROM hr_leaves WHERE status='pending'", one=True)["c"]
        # B1 (item 4): on_leave is live — distinct employees with an
        # approved leave covering today. open_positions is deliberately
        # NOT returned: no open-positions source exists in the HRMS DB,
        # so the dashboard card is removed instead of inventing a number.
        on_leave = _q("SELECT COUNT(DISTINCT employee_id) c FROM hr_leaves WHERE status='approved' AND from_date<=? AND to_date>=?", (today, today), one=True)["c"]
        runs = _q("SELECT * FROM hr_payroll_runs ORDER BY month DESC LIMIT 3")
        # I7 (Phase 3 §5.1): live department breakdown + attendance trend
        # for the dashboard charts. by_department is the same
        # headcount-by-department the Reports screen already serves (via
        # /employees); here it is aggregated server-side so the charts
        # can consume it directly. Shares are real (headcount/total,
        # 1 decimal); no invented rows, no "Others" bucket.
        total = len(emps)
        dept_counts = {}
        for e in emps:
            dep = (e["department"] or "Unassigned").strip() or "Unassigned"
            dept_counts[dep] = dept_counts.get(dep, 0) + 1
        by_department = [{"department": dep, "headcount": c,
                          "share": round(100.0 * c / total, 1) if total else 0.0}
                         for dep, c in sorted(dept_counts.items(), key=lambda kv: (-kv[1], kv[0]))]
        # attendance_trend: last 6 calendar months ending with the current
        # month. present/absent count real hr_attendance rows by status;
        # leave counts distinct employee-days on approved leave overlapping
        # the month. A month with no rows at all reports has_data False and
        # present_rate None — the frontend renders an honest "no data yet"
        # state for it, never an invented number.
        today_d = date.today()
        months = []
        _y, _m = today_d.year, today_d.month
        for _ in range(6):
            months.append((_y, _m))
            _m -= 1
            if _m == 0:
                _m = 12
                _y -= 1
        months.reverse()
        att_rows = _q("SELECT date, status FROM hr_attendance")
        leave_days = set()
        for lv in _q("SELECT employee_id, from_date, to_date FROM hr_leaves WHERE status='approved'"):
            try:
                _d0 = date.fromisoformat((lv["from_date"] or "")[:10])
                _d1 = date.fromisoformat((lv["to_date"] or "")[:10])
            except ValueError:
                continue
            if (_d1 - _d0).days > 370 or _d1 < _d0:
                continue
            _d = _d0
            while _d <= _d1:
                leave_days.add((lv["employee_id"], _d.isoformat()))
                _d = date.fromordinal(_d.toordinal() + 1)
        trend = []
        for (_yy, _mm) in months:
            _key = "%04d-%02d" % (_yy, _mm)
            _present = sum(1 for r in att_rows if (r["date"] or "")[:7] == _key and r["status"] in ("present", "half"))
            _absent = sum(1 for r in att_rows if (r["date"] or "")[:7] == _key and r["status"] == "absent")
            _leave = sum(1 for (_eid, _dstr) in leave_days if _dstr[:7] == _key)
            _denom = _present + _absent + _leave
            trend.append({"month": _key, "label": calendar.month_abbr[_mm],
                          "present": _present, "absent": _absent, "leave": _leave,
                          "has_data": _denom > 0,
                          "present_rate": round(100.0 * _present / _denom, 1) if _denom else None})
        return h.send_json(200, {"counts": {"employees": len(emps), "present_today": att_today, "pending_leaves": pend,
                                            "departments": len({e["department"] for e in emps}),
                                            "on_leave": on_leave},
                                   "by_department": by_department,
                                   "attendance_trend": trend,
                                   "recent_runs": [_rd(r) for r in runs]})

    # ---- employees ----
    if rest == "/employees" and m == "GET":
        rows = _q("SELECT * FROM hr_employees ORDER BY emp_code")
        out = []
        for e in rows:
            d = _rd(e)
            if hr_role == "employee" and (not me_emp or d["id"] != me_emp["id"]):
                continue
            if hr_role == "manager" and me_emp and d["manager_id"] != me_emp["id"] and d["id"] != me_emp["id"]:
                continue
            if hr_role == "manager" and not me_emp:
                continue
            d = scope_employee(d, hr_role, me_emp)
            d["salary"] = salary_of(e["id"])
            out.append(d)
        return h.send_json(200, {"employees": out})
    if rest == "/employees" and m == "POST":
        if hr_role != "hr_admin":
            return h.send_json(403, {"error": "HR admin only"})
        b = _body(h)
        if b is None:
            return
        # CB-010 (follow-up 2026-11-16): the server required set is
        # emp_code + first_name + last_name + email — the same four
        # the Add Employee modal requires client-side (bridge.js).
        # Values are stripped, so a whitespace-only value is missing,
        # not stored.
        emp_code = _txt_or_none(b.get("emp_code"))
        first_name = _txt_or_none(b.get("first_name"))
        last_name = _txt_or_none(b.get("last_name"))
        email = _txt_or_none(b.get("email"))
        _missing = [f for f, v in (("emp_code", emp_code), ("first_name", first_name),
                                   ("last_name", last_name), ("email", email)) if not v]
        if _missing:
            return h.send_json(400, {"error": "%s %s required" % (
                ", ".join(_missing), "is" if len(_missing) == 1 else "are")})
        # CB-006: email shape is enforced server-side (the client
        # requires it, the server used to store anything), and a
        # duplicate email is a 409 — two employees sharing one work
        # email made the E1-user link ambiguous (linked_employee
        # picks whichever row the query returns first).
        if not EMAIL_RE.match(email):
            return h.send_json(400, {"error": "email address is not valid (expected name@example.com)"})
        if _q("SELECT id FROM hr_employees WHERE lower(email)=lower(?)", (email,), one=True):
            return h.send_json(409, {"error": "an employee with email %s already exists" % email})
        # HB-001: a duplicate employee code is a 409 with a clear
        # message, never a bare 500 from the UNIQUE constraint.
        if _q("SELECT id FROM hr_employees WHERE emp_code=?", (emp_code,), one=True):
            return h.send_json(409, {"error": "an employee with code %s already exists" % emp_code})
        # T4-001/004: names cap at 100 chars, no angle brackets.
        try:
            first_name = _valid_name(first_name, "First name")
            last_name = _valid_name(last_name, "Last name")
        except ValueError as e:
            return h.send_json(400, {"error": str(e)})
        # CB-006: joining_date / dob must be real dates when given,
        # and a manager_id must name a real employee.
        # T4-002: bounded — no future, joining not before 1950, dob
        # not before 1900 (standalone _valid_date, verbatim).
        try:
            joining_date = _valid_date_str(b.get("joining_date"), "joining_date", EARLIEST_JOINING)
            dob = _valid_date_str(b.get("dob"), "dob", EARLIEST_DOB)
        except ValueError as e:
            return h.send_json(400, {"error": str(e)})
        manager_id = _txt_or_none(b.get("manager_id"))
        if manager_id and not _q("SELECT id FROM hr_employees WHERE id=?", (manager_id,), one=True):
            return h.send_json(400, {"error": "manager not found"})
        # CB-007 (partial): salary numbers are parsed BEFORE the
        # employee insert, so a non-numeric amount 400s with no orphan
        # employee row left behind.
        try:
            sal = {f: _salary_num(b.get(f), f) for f in ("basic", "hra", "special", "other_allow")}
        except ValueError as e:
            return h.send_json(400, {"error": str(e)})
        app = _app()
        eid = app.new_id()
        # CB-006: e1_user_id / user_id are NOT client-settable on
        # create — both stay NULL here. Linking has its own endpoint
        # (/admin/link-employees, by email) and linked_employee()
        # auto-links on first use; a POST must never re-point an
        # employee record at an arbitrary E1 user id.
        _q("INSERT INTO hr_employees VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
           (eid, None, emp_code, first_name, last_name, email, _txt_or_none(b.get("phone")) or "",
            _txt_or_none(b.get("department")) or "", _txt_or_none(b.get("designation")) or "", manager_id, joining_date or "", _txt_or_none(b.get("employment_type")) or "full_time",
            "active", dob or "", _txt_or_none(b.get("gender")) or "", _txt_or_none(b.get("pan")) or "", _txt_or_none(b.get("aadhaar_last4")) or "", _txt_or_none(b.get("uan")) or "", _txt_or_none(b.get("esic_no")) or "",
            _txt_or_none(b.get("bank_account")) or "", _txt_or_none(b.get("ifsc")) or "", _txt_or_none(b.get("address")) or "", app.now_iso(), None, None))
        _q("INSERT INTO hr_salary_structures VALUES (?,?,?,?,?,?,?,?,?,?,?)",
           (app.new_id(), eid, joining_date or date.today().isoformat(), sal["basic"], sal["hra"],
            sal["special"], sal["other_allow"], 1, 1, b.get("pt_state", "Delhi"), 1))
        _audit(h, user, "employee_created", "employee", eid, emp_code)
        return h.send_json(200, {"ok": True, "id": eid})
    if rest == "/employees/next-code" and m == "GET":
        # Next employee code (2026-11-17): the server is the authority.
        # MAX over ALL hr_employees rows, any status — a deleted (or
        # exited) employee's code is never suggested again. The
        # directory's client-side MAX would reuse it once the row is
        # hidden from the list. The POST 409 on duplicate emp_code is
        # the backstop for a hand-typed code.
        if hr_role != "hr_admin":
            return h.send_json(403, {"error": "HR admin only"})
        _max = 0
        for _r in _q("SELECT emp_code FROM hr_employees"):
            _mm = re.match(r"(?i)EMP-(\d+)", str(_r["emp_code"] or ""))
            if _mm:
                _max = max(_max, int(_mm.group(1)))
        return h.send_json(200, {"next_code": "EMP-%03d" % (_max + 1)})
    mm_emp = re.match(r"^/employees/([^/]+)$", rest)
    if mm_emp and m == "GET":
        emp = _q("SELECT * FROM hr_employees WHERE id=?", (mm_emp.group(1),), one=True)
        if not emp:
            return h.send_json(404, {"error": "employee not found"})
        d = _rd(emp)
        if hr_role == "employee" and (not me_emp or d["id"] != me_emp["id"]):
            return h.send_json(403, {"error": "not your record"})
        if hr_role == "manager" and me_emp and d["manager_id"] != me_emp["id"] and d["id"] != me_emp["id"]:
            return h.send_json(403, {"error": "not your team member"})
        if hr_role == "manager" and not me_emp:
            return h.send_json(403, {"error": "not your team member"})
        d = scope_employee(d, hr_role, me_emp)
        d["salary"] = salary_of(emp["id"])
        return h.send_json(200, {"employee": d})
    if mm_emp and m in ("PATCH", "PUT"):
        if hr_role != "hr_admin":
            return h.send_json(403, {"error": "HR admin only"})
        emp = _q("SELECT * FROM hr_employees WHERE id=?", (mm_emp.group(1),), one=True)
        if not emp:
            return h.send_json(404, {"error": "employee not found"})
        b = _body(h)
        if b is None:
            return
        # CB-008 (human sweep 2026-11-16):
        #  * an empty string means "no change" for optional fields —
        #    it must never NULL a stored value (the old `b[f] or None`
        #    cleared first_name/email/joining_date on a blank edit);
        #  * an explicitly blanked first_name is a 400, not a NULL;
        #  * e1_user_id is not in EMP_FIELDS any more, so a PUT cannot
        #    re-point the E1-user link (linking is via /admin/link-employees
        #    only); any e1_user_id key in the body is ignored.
        if "first_name" in b and _txt_or_none(b.get("first_name")) is None:
            return h.send_json(400, {"error": "first_name must not be empty"})
        sets, args = [], []
        for f in EMP_FIELDS:
            if f not in b:
                continue
            v = _txt_or_none(b[f])
            if v is None:
                continue  # empty string = no change
            # T4-001/002/004 (sweep v2): PATCH validates exactly as
            # create does — name cap + no < >, bounded dates.
            try:
                if f in ("first_name", "last_name"):
                    v = _valid_name(v, "First name" if f == "first_name" else "Last name")
                elif f == "joining_date":
                    v = _valid_date_str(v, "joining_date", EARLIEST_JOINING)
                elif f == "dob":
                    v = _valid_date_str(v, "dob", EARLIEST_DOB)
            except ValueError as e:
                return h.send_json(400, {"error": str(e)})
            sets.append(f + "=?")
            args.append(v)
        if sets:
            _q("UPDATE hr_employees SET " + ",".join(sets) + " WHERE id=?", tuple(args) + (emp["id"],))
        # Salary history grows ONLY when a salary value actually
        # changes: the old code deactivated + re-inserted on every PUT
        # that merely mentioned a salary key (even pt_state alone, even
        # unchanged values), and parsed the numbers only after the old
        # row was already dead. Numbers are validated first; a no-op
        # PUT still returns 200 (unchanged behaviour).
        if any(f in b for f in SAL_FIELDS):
            cur = salary_of(emp["id"]) or {}
            try:
                new_sal = {}
                for f in ("basic", "hra", "special", "other_allow"):
                    if f in b and _txt_or_none(b.get(f)) is not None:
                        new_sal[f] = _salary_num(b.get(f), f)
                    else:
                        new_sal[f] = float(cur.get(f) or 0)
                new_pt = _txt_or_none(b.get("pt_state"))
                if new_pt is None:
                    new_pt = cur.get("pt_state") or "Delhi"
            except ValueError as e:
                return h.send_json(400, {"error": str(e)})
            changed = (
                any(new_sal[f] != float(cur.get(f) or 0) for f in new_sal)
                or new_pt != (cur.get("pt_state") or "Delhi")
            )
            if changed:
                _q("UPDATE hr_salary_structures SET active=0 WHERE employee_id=?", (emp["id"],))
                _q("INSERT INTO hr_salary_structures VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   (_app().new_id(), emp["id"], date.today().isoformat(), new_sal["basic"], new_sal["hra"],
                    new_sal["special"], new_sal["other_allow"],
                    1, 1, new_pt, 1))
        _audit(h, user, "employee_updated", "employee", emp["id"])
        return h.send_json(200, {"ok": True})
    if mm_emp and m == "DELETE":
        # Employee delete (2026-11-17, Manish's order): SOFT delete.
        # The record is hidden from the directory (status 'deleted')
        # but KEPT for history — search still finds it with the full
        # record (joining date to last working day, payroll, attendance,
        # leaves). The linked E1 login is DISABLED (login stops working;
        # its sessions are dropped too). The emp_code is never reused:
        # GET /employees/next-code takes the MAX over ALL rows, any
        # status, so a deleted code is permanently skipped.
        # Guards (standalone CB-016 pattern): cannot delete yourself;
        # cannot delete the last active platform admin.
        if hr_role != "hr_admin":
            return h.send_json(403, {"error": "HR admin only"})
        emp = _q("SELECT * FROM hr_employees WHERE id=?", (mm_emp.group(1),), one=True)
        if not emp:
            return h.send_json(404, {"error": "employee not found"})
        if emp["status"] == "deleted":
            return h.send_json(200, {"ok": True, "already": True})
        # Resolve the linked E1 login: by e1_user_id first, else by
        # email (the same two keys linked_employee() uses).
        _linked = None
        if emp.get("e1_user_id"):
            _linked = _q("SELECT * FROM users WHERE id=?", (emp["e1_user_id"],), one=True)
        if not _linked and emp.get("email"):
            _linked = _q("SELECT * FROM users WHERE lower(email)=lower(?)", (emp["email"],), one=True)
        if _linked:
            if _linked["id"] == user["id"]:
                return h.send_json(400, {"error": "cannot delete your own employee record — it would deactivate your login"})
            if _linked["role"] == "platform_admin":
                _n_admin = _q("SELECT COUNT(*) c FROM users WHERE role='platform_admin' AND status='active'", one=True)["c"]
                if _n_admin <= 1:
                    return h.send_json(400, {"error": "cannot delete the last active platform admin — create another platform admin first"})
        _q("UPDATE hr_employees SET status='deleted', exited_date=? WHERE id=?", (date.today().isoformat(), emp["id"]))
        _login_disabled = False
        if _linked and _linked["status"] == "active":
            _q("UPDATE users SET status='disabled' WHERE id=?", (_linked["id"],))
            _q("DELETE FROM sessions WHERE user_id=?", (_linked["id"],))
            _login_disabled = True
        _audit(h, user, "employee_deleted", "employee", emp["id"], emp["emp_code"])
        return h.send_json(200, {"ok": True, "login_disabled": _login_disabled})
    mm_restore = re.match(r"^/employees/([^/]+)/restore$", rest)
    if mm_restore and m == "POST":
        if hr_role != "hr_admin":
            return h.send_json(403, {"error": "HR admin only"})
        emp = _q("SELECT * FROM hr_employees WHERE id=?", (mm_restore.group(1),), one=True)
        if not emp:
            return h.send_json(404, {"error": "employee not found"})
        _q("UPDATE hr_employees SET status='active', exited_date=NULL WHERE id=?", (emp["id"],))
        # The delete disabled the linked login; restore re-enables it
        # (standalone mirror). A login deleted outright stays gone.
        if emp.get("e1_user_id"):
            _linked = _q("SELECT id FROM users WHERE id=?", (emp["e1_user_id"],), one=True)
            if not _linked:
                # The portal account was deleted while the employee was
                # hidden (the user-delete reverse sync skips already
                # deleted records), so the link dangles at a gone user.
                # Clear it so a future account with the same email can
                # link by email again (link-employees only touches
                # rows with e1_user_id NULL). Found live 2026-11-17.
                _q("UPDATE hr_employees SET e1_user_id=NULL WHERE id=?", (emp["id"],))
            else:
                _q("UPDATE users SET status='active' WHERE id=? AND status='disabled'", (emp["e1_user_id"],))
        _audit(h, user, "employee_rejoined", "employee", emp["id"], emp["emp_code"])
        return h.send_json(200, {"ok": True})

    # ---- attendance ----
    if rest == "/attendance" and m == "GET":
        month = (qs.get("month") or [date.today().strftime("%Y-%m")])[0]
        rows = _q("SELECT * FROM hr_attendance WHERE substr(date,1,7)=? ORDER BY date DESC", (month,))
        # B1 (item 1, P0): an employee-scoped caller with NO linked
        # record sees NOTHING. The old `if hr_role == "employee" and
        # me_emp:` skipped filtering entirely when me_emp was None, so
        # an unlinked employee saw every row. Same rule for a manager
        # with no linked record (their team is undefined).
        if hr_role == "employee":
            if not me_emp:
                return h.send_json(200, {"attendance": []})
            rows = [r for r in rows if r["employee_id"] == me_emp["id"]]
        elif hr_role == "manager" and not me_emp:
            return h.send_json(200, {"attendance": []})
        return h.send_json(200, {"attendance": [_rd(r) for r in rows]})
    if rest == "/attendance/clock" and m == "POST":
        if not me_emp:
            return h.send_json(400, {"error": "no employee record linked to this login"})
        b = _body(h)
        if b is None:
            return
        today = date.today().isoformat()
        now_t = datetime.now().strftime("%H:%M")
        row = _q("SELECT * FROM hr_attendance WHERE employee_id=? AND date=?", (me_emp["id"], today), one=True)
        if b.get("action") == "in":
            if row:
                return h.send_json(400, {"error": "already clocked in today"})
            _q("INSERT INTO hr_attendance VALUES (?,?,?,?,?,?,?)", (_app().new_id(), me_emp["id"], today, now_t, "", "present", ""))
        else:
            if not row:
                return h.send_json(400, {"error": "clock in first"})
            _q("UPDATE hr_attendance SET clock_out=? WHERE id=?", (now_t, row["id"]))
        _audit(h, user, "attendance_" + str(b.get("action", "")), "attendance", me_emp["id"])
        return h.send_json(200, {"ok": True})
    if rest == "/attendance/manual" and m == "POST":
        if hr_role != "hr_admin":
            return h.send_json(403, {"error": "HR admin only"})
        b = _body(h)
        if b is None:
            return
        if not b.get("employee_id") or not b.get("date"):
            return h.send_json(400, {"error": "employee_id and date are required"})
        _q("INSERT INTO hr_attendance VALUES (?,?,?,?,?,?,?)", (_app().new_id(), b["employee_id"], b["date"], b.get("clock_in", ""), b.get("clock_out", ""), b.get("status", "present"), b.get("note", "")))
        _audit(h, user, "attendance_manual", "attendance", b["employee_id"])
        return h.send_json(200, {"ok": True})

    # ---- leaves ----
    if rest == "/leaves" and m == "GET":
        rows = _q("SELECT * FROM hr_leaves ORDER BY created_at DESC")
        # B1 (item 1, P0): same unlinked-sees-nothing rule as attendance.
        if hr_role == "employee":
            if not me_emp:
                return h.send_json(200, {"leaves": []})
            rows = [r for r in rows if r["employee_id"] == me_emp["id"]]
        elif hr_role == "manager" and not me_emp:
            return h.send_json(200, {"leaves": []})
        return h.send_json(200, {"leaves": [_rd(r) for r in rows]})
    if rest == "/leaves/balances" and m == "GET":
        if not me_emp:
            return h.send_json(200, {"balances": {}})
        yr = str(date.today().year)
        out = {}
        for t, ent in LEAVE_ENTITLEMENT.items():
            used = _q("SELECT COALESCE(SUM(days),0) s FROM hr_leaves WHERE employee_id=? AND leave_type=? AND status='approved' AND substr(from_date,1,4)=?", (me_emp["id"], t, yr), one=True)["s"]
            out[t] = {"entitlement": ent, "used": used, "balance": ent - used}
        return h.send_json(200, {"balances": out})
    if rest == "/leaves" and m == "POST":
        if not me_emp:
            return h.send_json(400, {"error": "no employee record linked to this login"})
        b = _body(h)
        if b is None:
            return
        try:
            d0, d1 = date.fromisoformat(b["from_date"]), date.fromisoformat(b["to_date"])
        except Exception:
            return h.send_json(400, {"error": "from_date and to_date must be YYYY-MM-DD"})
        if d1 < d0:
            return h.send_json(400, {"error": "to_date is before from_date"})
        days = (d1 - d0).days + 1
        lid = _app().new_id()
        _q("INSERT INTO hr_leaves VALUES (?,?,?,?,?,?,?,?,?,?)", (lid, me_emp["id"], b["leave_type"], b["from_date"], b["to_date"], days, b.get("reason", ""), "pending", "", _app().now_iso()))
        _audit(h, user, "leave_requested", "leave", lid, b["leave_type"])
        return h.send_json(200, {"ok": True, "id": lid, "days": days})
    mm = re.match(r"^/leaves/([^/]+)/decision$", rest)
    if mm and m == "POST":
        if hr_role not in ("hr_admin", "manager"):
            return h.send_json(403, {"error": "manager or HR admin only"})
        lv = _q("SELECT * FROM hr_leaves WHERE id=?", (mm.group(1),), one=True)
        if not lv:
            return h.send_json(404, {"error": "leave not found"})
        emp = _rd(_q("SELECT * FROM hr_employees WHERE id=?", (lv["employee_id"],), one=True))
        if not can_manage(hr_role, me_emp, emp):
            return h.send_json(403, {"error": "not your team member"})
        b = _body(h)
        if b is None:
            return
        dec = b.get("decision")
        if dec not in ("approved", "rejected"):
            return h.send_json(400, {"error": "decision must be approved or rejected"})
        _q("UPDATE hr_leaves SET status=?, approver_id=? WHERE id=?", (dec, user["id"], lv["id"]))
        _audit(h, user, "leave_" + dec, "leave", lv["id"])
        return h.send_json(200, {"ok": True, "state": dec})

    # ---- payroll / payslips ----
    if rest == "/payroll/runs" and m == "GET":
        # B1 (item 5): run metadata is HR business data, not employee
        # data — employees see only their own payslips/balances.
        if hr_role == "employee":
            return h.send_json(403, {"error": "HR admin, manager or auditor only"})
        return h.send_json(200, {"runs": [_rd(r) for r in _q("SELECT * FROM hr_payroll_runs ORDER BY month DESC")]})
    if rest == "/payroll/runs" and m == "POST":
        if hr_role != "hr_admin":
            return h.send_json(403, {"error": "HR admin only"})
        b = _body(h)
        if b is None:
            return
        month = b.get("month")
        if not re.match(r"^\d{4}-\d{2}$", month or ""):
            return h.send_json(400, {"error": "month must be YYYY-MM"})
        if _q("SELECT id FROM hr_payroll_runs WHERE month=?", (month,), one=True):
            return h.send_json(400, {"error": "a payroll run already exists for that month"})
        app = _app()
        rid = app.new_id()
        _q("INSERT INTO hr_payroll_runs VALUES (?,?,?,?,?,?)", (rid, month, "draft", user["id"], app.now_iso(), ""))
        made = 0
        for e in _q("SELECT * FROM hr_employees WHERE status='active'"):
            c = compute_pay(e["id"], month)
            if not c:
                continue
            _q("INSERT INTO hr_payslips VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (app.new_id(), rid, e["id"], c["present_days"], c["lop_days"], c["basic"], c["hra"], c["special"], c["other_allow"], c["gross"],
                c["pf_emp"], c["pf_empr"], c["esi_emp"], c["esi_empr"], c["pt"], c["tds"], c["other_ded"], c["net"], json.dumps(c)))
            made += 1
        _audit(h, user, "payroll_draft", "payroll_run", rid, "%s %s payslips" % (month, made))
        return h.send_json(200, {"ok": True, "id": rid, "payslips": made})
    mm = re.match(r"^/payroll/runs/([^/]+)/finalize$", rest)
    if mm and m == "POST":
        if hr_role != "hr_admin":
            return h.send_json(403, {"error": "HR admin only"})
        run = _q("SELECT * FROM hr_payroll_runs WHERE id=?", (mm.group(1),), one=True)
        if not run:
            return h.send_json(404, {"error": "payroll run not found"})
        _q("UPDATE hr_payroll_runs SET status='final' WHERE id=?", (mm.group(1),))
        _audit(h, user, "payroll_finalized", "payroll_run", mm.group(1))
        return h.send_json(200, {"ok": True})
    mm = re.match(r"^/payroll/runs/([^/]+)/payslips$", rest)
    if mm and m == "GET":
        rows = _q("""SELECT p.*, e.first_name, e.last_name, e.emp_code FROM hr_payslips p
                     JOIN hr_employees e ON e.id=p.employee_id WHERE p.run_id=?""", (mm.group(1),))
        # B1 (item 1, P0): THE LEAK. The old `if hr_role == "employee"
        # and me_emp:` skipped filtering when the employee had no
        # linked record, returning ALL payslips with full salary
        # detail. An unlinked employee now gets a 403 with a clear
        # reason instead of everyone else's pay; a linked employee
        # gets only their own slip(s).
        if hr_role == "employee":
            if not me_emp:
                return h.send_json(403, {"error": "no employee record linked to this login"})
            rows = [r for r in rows if r["employee_id"] == me_emp["id"]]
        if hr_role == "manager":
            # SEC-AUDIT (2026-11-17, H1): the P0 fix above had no
            # manager branch, so ANY manager read every payslip in the
            # run. Match the sibling GET /employees/{id}/payslips rule:
            # a manager sees their own slip plus their direct reports';
            # an unlinked manager gets the same 403 as an unlinked
            # employee. hr_admin / auditor keep full access (auditor
            # read access is by design — Track B F6, needs Manish's
            # explicit word to change).
            if not me_emp:
                return h.send_json(403, {"error": "no employee record linked to this login"})
            _team = {r["id"] for r in _q("SELECT id FROM hr_employees WHERE manager_id=?", (me_emp["id"],))}
            _team.add(me_emp["id"])
            rows = [r for r in rows if r["employee_id"] in _team]
        return h.send_json(200, {"payslips": [_rd(r) for r in rows]})
    if rest == "/payslips/me" and m == "GET":
        if not me_emp:
            return h.send_json(200, {"payslips": []})
        rows = _q("""SELECT p.*, r.month FROM hr_payslips p JOIN hr_payroll_runs r ON r.id=p.run_id
                     WHERE p.employee_id=? ORDER BY r.month DESC""", (me_emp["id"],))
        return h.send_json(200, {"payslips": [_rd(r) for r in rows]})
    mm_epslips = re.match(r"^/employees/([^/]+)/payslips$", rest)
    if mm_epslips and m == "GET":
        # One employee's payroll history, for the profile page (a deleted
        # employee's slips stay readable). Same scoping as GET
        # /employees/{id}: hr_admin sees all; a manager sees their team;
        # an employee sees only their own record.
        emp = _q("SELECT * FROM hr_employees WHERE id=?", (mm_epslips.group(1),), one=True)
        if not emp:
            return h.send_json(404, {"error": "employee not found"})
        if hr_role == "employee" and (not me_emp or emp["id"] != me_emp["id"]):
            return h.send_json(403, {"error": "not your record"})
        if hr_role == "manager" and me_emp and emp["manager_id"] != me_emp["id"] and emp["id"] != me_emp["id"]:
            return h.send_json(403, {"error": "not your team member"})
        if hr_role == "manager" and not me_emp:
            return h.send_json(403, {"error": "not your team member"})
        rows = _q("""SELECT p.*, r.month FROM hr_payslips p JOIN hr_payroll_runs r ON r.id=p.run_id
                     WHERE p.employee_id=? ORDER BY r.month DESC""", (emp["id"],))
        return h.send_json(200, {"payslips": [_rd(r) for r in rows]})
    mm = re.match(r"^/payslips/([^/]+)/pdf$", rest)
    if mm and m == "GET":
        prow = _q("SELECT p.*, r.month FROM hr_payslips p JOIN hr_payroll_runs r ON r.id=p.run_id WHERE p.id=?", (mm.group(1),), one=True)
        if not prow:
            return h.send_json(404, {"error": "payslip not found"})
        erow = _q("SELECT * FROM hr_employees WHERE id=?", (prow["employee_id"],), one=True)
        # Standalone rule, mirrored exactly: hr_admin or the owner only.
        # (A manager or auditor asking for someone else's payslip gets 403.)
        if hr_role != "hr_admin" and not (me_emp and me_emp["id"] == prow["employee_id"]):
            return h.send_json(403, {"error": "not your payslip"})
        pdf = make_payslip_pdf(setting("company_name", "My Company"), erow, prow)
        fname = "payslip-%s-%s.pdf" % (prow["month"], erow["emp_code"] if erow else "emp")
        h.send_response(200)
        h.send_header("Content-Type", "application/pdf")
        h.send_header("Content-Disposition", 'attachment; filename="%s"' % fname)
        h.send_header("Content-Length", str(len(pdf)))
        h.end_headers()
        h.wfile.write(pdf)
        return

    # ---- holidays / settings / audit-events ----
    if rest == "/holidays" and m == "GET":
        return h.send_json(200, {"holidays": [_rd(r) for r in _q("SELECT * FROM hr_holidays ORDER BY date")]})
    if rest == "/settings" and m == "GET":
        # B1 (item 5): payroll ceilings are HR config, not employee
        # data. (leave_entitlement is exposed read-only here so the
        # Reports screen can show real leave balances without a new
        # endpoint; the values are the same constants as LEAVE_ENTITLEMENT.)
        if hr_role == "employee":
            return h.send_json(403, {"error": "HR admin, manager or auditor only"})
        return h.send_json(200, {"company": setting("company_name", "My Company"),
                                 "pf_ceiling": setting("pf_ceiling", str(PF_CEILING)),
                                 "esi_ceiling": setting("esi_ceiling", str(ESI_CEILING)),
                                 "leave_entitlement": dict(LEAVE_ENTITLEMENT)})
    # CB-017 (follow-up 2026-11-16, port of the standalone HRMS
    # fix): PF/ESI ceilings are validated server-side before they
    # are stored — a non-numeric or negative value used to be
    # stored happily and then 500 the next payroll draft when
    # compute_pay() did float() on it.
    if rest == "/settings" and m == "POST":
        if hr_role != "hr_admin":
            return h.send_json(403, {"error": "HR admin only"})
        b = _body(h)
        if b is None:
            return
        if b.get("company"):
            set_setting("company_name", b["company"])
        for key, label in (("pf_ceiling", "PF wage ceiling"), ("esi_ceiling", "ESI wage ceiling")):
            if b.get(key) is None:
                continue
            if isinstance(b.get(key), str) and b.get(key).strip() == "":
                continue  # blank = no change
            try:
                set_setting(key, str(_ceiling_num(b.get(key), label)))
            except ValueError as e:
                return h.send_json(400, {"error": str(e)})
        _audit(h, user, "settings_updated", "settings", "hrms")
        return h.send_json(200, {"ok": True})
    if rest == "/audit-events" and m == "GET":
        # Read-only roles keep their reads: hr_admin plus auditor here
        # (auditor already reads E1 audit-events in the main app).
        if hr_role not in ("hr_admin", "auditor"):
            return h.send_json(403, {"error": "HR admin only"})
        rows = _q("SELECT * FROM audit_events WHERE target_type LIKE 'hrms_%' ORDER BY event_time DESC LIMIT 200")
        # Privacy (2026-11-18): drop rows touching the hidden admin.
        _evs = [_rd(r) for r in rows]
        _evs = [e for e in _evs if not _app()._row_touches_hidden(e)]
        return h.send_json(200, {"events": _evs})

    # ---- candidates (recruitment; no standalone API — shapes follow the
    # employees pattern; applicant contact details stay HR/manager-only) ----
    if rest == "/candidates" and m == "GET":
        if hr_role == "employee":
            return h.send_json(403, {"error": "HR admin or manager only"})
        rows = _q("SELECT * FROM hr_candidates ORDER BY created_at DESC")
        out = []
        for r in rows:
            d = _rd(r)
            if hr_role == "auditor":
                d.pop("phone", None)
                d.pop("email", None)
            out.append(d)
        return h.send_json(200, {"candidates": out})
    if rest == "/candidates" and m == "POST":
        if hr_role != "hr_admin":
            return h.send_json(403, {"error": "HR admin only"})
        b = _body(h)
        if b is None:
            return
        if not b.get("name"):
            return h.send_json(400, {"error": "name is required"})
        app = _app()
        cid = app.new_id()
        _q("INSERT INTO hr_candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
           (cid, b["name"], b.get("email", ""), b.get("phone", ""), b.get("position", ""), b.get("department", ""),
            b.get("stage", "applied"), b.get("status", "active"), b.get("source", ""), b.get("applied_date", date.today().isoformat()),
            b.get("notes", ""), app.now_iso()))
        _audit(h, user, "candidate_created", "candidate", cid, b["name"])
        return h.send_json(200, {"ok": True, "id": cid})
    mm = re.match(r"^/candidates/([^/]+)$", rest)
    if mm and m == "PATCH":
        if hr_role != "hr_admin":
            return h.send_json(403, {"error": "HR admin only"})
        cand = _q("SELECT * FROM hr_candidates WHERE id=?", (mm.group(1),), one=True)
        if not cand:
            return h.send_json(404, {"error": "candidate not found"})
        b = _body(h)
        if b is None:
            return
        sets, args = [], []
        for f in ("name", "email", "phone", "position", "department", "stage", "status", "source", "applied_date", "notes"):
            if f in b:
                sets.append(f + "=?")
                args.append(b[f] or None)
        if sets:
            _q("UPDATE hr_candidates SET " + ",".join(sets) + " WHERE id=?", tuple(args) + (cand["id"],))
        _audit(h, user, "candidate_updated", "candidate", cand["id"])
        return h.send_json(200, {"ok": True})

    # ---- review cycles (Performance screen cycle table) ----
    if rest == "/review-cycles" and m == "GET":
        return h.send_json(200, {"cycles": [_rd(r) for r in _q("SELECT * FROM hr_review_cycles ORDER BY created_at DESC")]})
    if rest == "/review-cycles" and m == "POST":
        if hr_role != "hr_admin":
            return h.send_json(403, {"error": "HR admin only"})
        b = _body(h)
        if b is None:
            return
        if not b.get("name"):
            return h.send_json(400, {"error": "name is required"})
        app = _app()
        cyc = app.new_id()
        parts = b.get("participants")
        if not isinstance(parts, str):
            parts = json.dumps(parts) if parts is not None else ""
        _q("INSERT INTO hr_review_cycles VALUES (?,?,?,?,?,?,?)",
           (cyc, b["name"], b.get("period", ""), b.get("frequency", ""), parts, b.get("status", "draft"), app.now_iso()))
        _audit(h, user, "review_cycle_created", "review_cycle", cyc, b["name"])
        return h.send_json(200, {"ok": True, "id": cyc})

    # ---- reviews (performance; no standalone API — same scoping pattern) ----
    if rest == "/reviews" and m == "GET":
        rows = _q("SELECT * FROM hr_reviews ORDER BY created_at DESC")
        # B1 (item 1): same unlinked-sees-nothing rule — a manager
        # with no linked record has no team, so they see nothing
        # instead of every review (the old code fell through to the
        # unfiltered return for that case).
        if hr_role == "employee":
            if not me_emp:
                rows = []
            else:
                rows = [r for r in rows if r["employee_id"] == me_emp["id"]]
        elif hr_role == "manager":
            if not me_emp:
                rows = []
            else:
                team = {e["id"] for e in _q("SELECT id FROM hr_employees WHERE manager_id=?", (me_emp["id"],))}
                team.add(me_emp["id"])
                rows = [r for r in rows if r["employee_id"] in team or r["reviewer_id"] == me_emp["id"]]
        return h.send_json(200, {"reviews": [_rd(r) for r in rows]})
    if rest == "/reviews" and m == "POST":
        if hr_role not in ("hr_admin", "manager"):
            return h.send_json(403, {"error": "HR admin or manager only"})
        b = _body(h)
        if b is None:
            return
        if not b.get("employee_id"):
            return h.send_json(400, {"error": "employee_id is required"})
        emp = _rd(_q("SELECT * FROM hr_employees WHERE id=?", (b["employee_id"],), one=True))
        if not emp:
            return h.send_json(404, {"error": "employee not found"})
        if not can_manage(hr_role, me_emp, emp):
            return h.send_json(403, {"error": "not your team member"})
        app = _app()
        rid = app.new_id()
        _q("INSERT INTO hr_reviews VALUES (?,?,?,?,?,?,?,?,?,?,?)",
           (rid, b["employee_id"], b.get("reviewer_id") or user["id"], b.get("period", ""), float(b["rating"]) if b.get("rating") is not None else None,
            b.get("strengths", ""), b.get("improvements", ""), b.get("goals", ""), b.get("status", "draft"), app.now_iso(), app.now_iso()))
        _audit(h, user, "review_created", "review", rid)
        return h.send_json(200, {"ok": True, "id": rid})
    mm = re.match(r"^/reviews/([^/]+)$", rest)
    if mm and m == "PATCH":
        if hr_role not in ("hr_admin", "manager"):
            return h.send_json(403, {"error": "HR admin or manager only"})
        rev = _q("SELECT * FROM hr_reviews WHERE id=?", (mm.group(1),), one=True)
        if not rev:
            return h.send_json(404, {"error": "review not found"})
        emp = _rd(_q("SELECT * FROM hr_employees WHERE id=?", (rev["employee_id"],), one=True))
        if not can_manage(hr_role, me_emp, emp):
            return h.send_json(403, {"error": "not your team member"})
        b = _body(h)
        if b is None:
            return
        sets, args = [], []
        for f in ("period", "rating", "strengths", "improvements", "goals", "status", "reviewer_id"):
            if f in b:
                sets.append(f + "=?")
                args.append(b[f] if f != "rating" or b[f] is None else float(b[f]))
        if sets:
            sets.append("updated_at=?")
            args.append(_app().now_iso())
            _q("UPDATE hr_reviews SET " + ",".join(sets) + " WHERE id=?", tuple(args) + (rev["id"],))
        _audit(h, user, "review_updated", "review", rev["id"])
        return h.send_json(200, {"ok": True})

    return h.send_json(404, {"error": "unknown hrms api route"})
