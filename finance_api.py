#!/usr/bin/env python3
"""Enterprise One Finance backend module (E1-native, stdlib only).

Inbuilt Finance app for KNKP Travels Pvt. Ltd. (Manish, 2026-11-16):
invoices, expenses, vendor payments, bank/cash accounts, customers,
vendors, receivables/payables, P&L / cash-flow / outstanding reports,
settings and access grants. Stores everything in E1's own database
under fin_* tables and authenticates through E1 sessions (see app.py:
need_auth(), which already enforces the CSRF check for writes before
delegating here — this module deliberately does NOT re-check CSRF).

Integration pattern — follows hrms_api.py exactly: this module reads
the E1 app module from sys.modules (__main__/`app`) and uses its q(),
row_dict(), audit(), now_iso(), new_id(), DB and DB_LOCK. No new DB
connection, no new service, no new port.

Identity/role mapping (E1 role / grant -> finance role):
  platform_admin -> finance_admin (full: all CRUD, settings, grants, deletes)
  auditor        -> finance_auditor (read-only everything)
  fin_access finance_manager -> CRUD on invoices/expenses/payments/
                                customers/vendors/accounts; NO settings,
                                NO access grants, NO deletes of any kind
                                (CB-020, human sweep 2026-11-16: deletes
                                are finance-admin-only across all types)
  fin_access finance_viewer   -> read-only everything
  everyone else  -> 403 on every finance API

REAL VALUES ONLY (Manish): no seed/demo/sample rows anywhere. At first
boot every fin_* table is empty and every total is 0. Money is DOUBLE
PRECISION rupees (matches the payslips convention), rounded to 2dp on
output. Balances are always COMPUTED (opening + money in - money out),
never stored. Overdue is DERIVED at read time (sent/partially_paid +
due_date < today), never stored.

Atomicity: a payment is created and the invoice paid-total / expense
status updated in ONE transaction, and an invoice number is generated
and its sequence incremented in the same transaction as the invoice
insert. q() commits after every statement, so multi-statement work
goes through _atomic(), which executes on the app's DB handle under
DB_LOCK and commits once (rollback on any error). The same helper is
used for payment deletes (reverse the effect atomically).

Payroll link (READ-ONLY): the dashboard payroll line, the P&L payroll
line and GET /payroll read hr_payroll_runs + hr_payslips (final runs
only). This module NEVER writes to any hr_* table and never touches
the 2026-10 payroll run.

Payments are immutable in v1 except DELETE by finance_admin (audited);
deleting a payment reverses its effect on the invoice / expense.
Vendor payments in v1 pay an expense IN FULL (amount must equal the
expense amount); partial vendor payments are a v2 item.
"""
import re
import sys
from datetime import date, datetime
from urllib.parse import parse_qs

PREFIX = "/api/v1/finance"

# fin_settings defaults. The table holds overrides only; a fresh install
# has no fin_settings rows at all (real values only — nothing seeded).
SETTING_DEFAULTS = {
    "company_name": "KNKP Travels Pvt. Ltd.",
    "currency": "INR",
    "invoice_prefix": "INV",
    "fy_start_month": "4",
    "gstin": "",
}
SETTING_KEYS = tuple(SETTING_DEFAULTS.keys())

VENDOR_CATEGORIES = ("airline", "hotel", "transport", "office", "other")
PAY_METHODS = ("cash", "bank_transfer", "upi", "card", "cheque")
ACCOUNT_KINDS = ("bank", "cash")
INVOICE_STATUSES = ("draft", "sent", "paid", "partially_paid", "void")
FIN_ROLES = ("finance_manager", "finance_viewer")

SCHEMA = {
    "fin_accounts": """CREATE TABLE IF NOT EXISTS fin_accounts(
        id TEXT PRIMARY KEY, name TEXT UNIQUE, kind TEXT, opening_balance DOUBLE PRECISION DEFAULT 0,
        currency TEXT DEFAULT 'INR', is_active INTEGER DEFAULT 1, created_at TEXT, updated_at TEXT)""",
    "fin_customers": """CREATE TABLE IF NOT EXISTS fin_customers(
        id TEXT PRIMARY KEY, name TEXT, email TEXT, phone TEXT, address TEXT, gstin TEXT,
        created_at TEXT, updated_at TEXT)""",
    "fin_vendors": """CREATE TABLE IF NOT EXISTS fin_vendors(
        id TEXT PRIMARY KEY, name TEXT, category TEXT, email TEXT, phone TEXT, gstin TEXT,
        created_at TEXT, updated_at TEXT)""",
    "fin_invoices": """CREATE TABLE IF NOT EXISTS fin_invoices(
        id TEXT PRIMARY KEY, number TEXT UNIQUE, customer_id TEXT, issue_date TEXT, due_date TEXT,
        status TEXT, subtotal DOUBLE PRECISION, tax DOUBLE PRECISION DEFAULT 0, total DOUBLE PRECISION,
        notes TEXT, created_at TEXT, updated_at TEXT)""",
    "fin_invoice_items": """CREATE TABLE IF NOT EXISTS fin_invoice_items(
        id TEXT PRIMARY KEY, invoice_id TEXT, description TEXT, qty DOUBLE PRECISION,
        rate DOUBLE PRECISION, amount DOUBLE PRECISION, seq INTEGER DEFAULT 0)""",
    "fin_expenses": """CREATE TABLE IF NOT EXISTS fin_expenses(
        id TEXT PRIMARY KEY, expense_date TEXT, vendor_id TEXT, category TEXT, description TEXT,
        amount DOUBLE PRECISION, account_id TEXT, status TEXT, receipt_ref TEXT,
        created_at TEXT, updated_at TEXT)""",
    "fin_payments": """CREATE TABLE IF NOT EXISTS fin_payments(
        id TEXT PRIMARY KEY, kind TEXT, invoice_id TEXT, expense_id TEXT, account_id TEXT,
        amount DOUBLE PRECISION, pay_date TEXT, method TEXT, reference TEXT, created_at TEXT)""",
    "fin_settings": """CREATE TABLE IF NOT EXISTS fin_settings(
        key TEXT PRIMARY KEY, value TEXT)""",
    "fin_access": """CREATE TABLE IF NOT EXISTS fin_access(
        user_id TEXT PRIMARY KEY, fin_role TEXT, granted_by TEXT, created_at TEXT)""",
}

INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_fin_invoices_customer ON fin_invoices(customer_id)",
    "CREATE INDEX IF NOT EXISTS idx_fin_invoices_due ON fin_invoices(due_date)",
    "CREATE INDEX IF NOT EXISTS idx_fin_invoice_items_invoice ON fin_invoice_items(invoice_id)",
    "CREATE INDEX IF NOT EXISTS idx_fin_expenses_vendor ON fin_expenses(vendor_id)",
    "CREATE INDEX IF NOT EXISTS idx_fin_expenses_account ON fin_expenses(account_id)",
    "CREATE INDEX IF NOT EXISTS idx_fin_expenses_date ON fin_expenses(expense_date)",
    "CREATE INDEX IF NOT EXISTS idx_fin_payments_invoice ON fin_payments(invoice_id)",
    "CREATE INDEX IF NOT EXISTS idx_fin_payments_expense ON fin_payments(expense_id)",
    "CREATE INDEX IF NOT EXISTS idx_fin_payments_account ON fin_payments(account_id)",
    "CREATE INDEX IF NOT EXISTS idx_fin_payments_date ON fin_payments(pay_date)",
)
_schema_done = False


def _app():
    """E1 app module globals (q, row_dict, audit, now_iso, new_id, DB).

    app.py imports this module at top, so importing app back would be
    circular; instead read the already-loaded module from sys.modules.
    When run as `python3 app.py` that module is __main__; when imported
    as a library it is `app`."""
    for name in ("__main__", "app"):
        mod = sys.modules.get(name)
        if mod is not None and hasattr(mod, "q") and hasattr(mod, "audit"):
            return mod
    raise RuntimeError("finance_api: E1 app module (q/audit) not loaded")


def _q(sql, params=(), one=False):
    return _app().q(sql, params, one=one)


def _rd(r):
    return _app().row_dict(r)


def _audit(h, user, action, target_type, target_id, detail=""):
    # target_type already carries the fin_ prefix (audit_events rows for
    # Finance filter on target_type LIKE 'fin_%').
    _app().audit("user", user["id"], action, target_type, target_id,
                 "ok", "", getattr(h, "corr", ""), detail[:500])


def ensure_schema():
    global _schema_done
    if _schema_done:
        return
    for ddl in SCHEMA.values():
        _q(ddl)
    for idx in INDEXES:
        _q(idx)
    _schema_done = True


class _BadRequest(Exception):
    pass


def _atomic(work):
    """Run work(ex) inside ONE transaction and commit once.

    ex(sql, params) executes on the app's DB handle and returns the
    cursor wrapper (fetchone()/fetchall() work on SELECTs). Any
    exception rolls the whole transaction back and propagates. Holds
    DB_LOCK for the duration, so a concurrent request cannot interleave
    (e.g. two invoice creates cannot take the same sequence number).
    """
    app = _app()
    with app.DB_LOCK:
        try:
            work(lambda sql, params=(): app.DB.execute(sql, params))
            app.DB.commit()
        except Exception:
            try:
                app.DB.rollback()
            except Exception:
                pass
            raise


def _body(h):
    b = h.read_json()
    if b is None:
        h.send_json(400, {"error": "invalid JSON body"})
        return None
    return b


# ---- small value helpers ---------------------------------------------------

def _money(v):
    try:
        return round(float(v or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _today():
    return date.today().isoformat()


def _this_month():
    return date.today().strftime("%Y-%m")


def _valid_date(s):
    if not isinstance(s, str):
        return False
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _req_str(b, field, maxn=200):
    v = b.get(field)
    if not isinstance(v, str) or not v.strip():
        raise _BadRequest("%s is required" % field)
    if len(v) > maxn:
        raise _BadRequest("%s is too long" % field)
    return v.strip()


def _opt_str(b, field, maxn=200):
    v = b.get(field)
    if v is None:
        return ""
    if not isinstance(v, str):
        raise _BadRequest("%s must be a string" % field)
    if len(v) > maxn:
        raise _BadRequest("%s is too long" % field)
    return v.strip()


def _req_money(b, field):
    v = b.get(field)
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise _BadRequest("%s must be a number" % field)
    if f < 0:
        raise _BadRequest("%s must not be negative" % field)
    return round(f, 2)


def _req_date(b, field):
    v = b.get(field)
    if not _valid_date(v):
        raise _BadRequest("%s must be a YYYY-MM-DD date" % field)
    return v


# ---- roles -----------------------------------------------------------------

def fin_role_for(user):
    """E1 role / fin_access grant -> finance role (None = no access)."""
    if user["role"] == "platform_admin":
        return "finance_admin"
    if user["role"] == "auditor":
        return "finance_auditor"
    row = _q("SELECT fin_role FROM fin_access WHERE user_id=?",
             (user["id"],), one=True)
    if row and row["fin_role"] in FIN_ROLES:
        return row["fin_role"]
    return None


def fin_setting(k, default=""):
    r = _q("SELECT value FROM fin_settings WHERE key=?", (k,), one=True)
    return r["value"] if r else default


def _all_settings():
    out = dict(SETTING_DEFAULTS)
    for r in _q("SELECT key, value FROM fin_settings"):
        if r["key"] in out:
            out[r["key"]] = r["value"]
    return out


# ---- derived values (computed, never stored) -------------------------------

def _invoice_paid_total(invoice_id):
    r = _q("SELECT COALESCE(SUM(amount),0) s FROM fin_payments "
           "WHERE invoice_id=? AND kind='invoice_payment'", (invoice_id,), one=True)
    return _money(r["s"] if r else 0)


def _invoice_view(inv, items=None):
    """One invoice row + items + derived paid/balance/overdue fields."""
    d = _rd(inv)
    if items is None:
        # ORDER BY seq: line items must come back in the order they were
        # entered. ids are random (new_id), so ORDER BY id sorted them
        # arbitrarily and test_07 flipped ~50% of runs (found by the
        # frontend track's scratch verification, 2026-11-16).
        items = [_rd(r) for r in _q(
            "SELECT * FROM fin_invoice_items WHERE invoice_id=? ORDER BY seq, id",
            (d["id"],))]
    d["items"] = items
    d["subtotal"] = _money(d.get("subtotal"))
    d["tax"] = _money(d.get("tax"))
    d["total"] = _money(d.get("total"))
    paid = _invoice_paid_total(d["id"])
    d["paid_total"] = paid
    d["balance"] = _money(d["total"] - paid)
    d["overdue"] = bool(d["status"] in ("sent", "partially_paid")
                        and d.get("due_date") and d["due_date"] < _today())
    d["derived_status"] = "overdue" if d["overdue"] else d["status"]
    return d


def _recompute_invoice_status(ex, invoice_id):
    """Set an invoice's stored status from its payments (inside a txn).

    Caller must already hold the transaction. Void invoices never move.
    """
    row = ex("SELECT total, status FROM fin_invoices WHERE id=?",
             (invoice_id,)).fetchone()
    if not row:
        return
    paid = ex("SELECT COALESCE(SUM(amount),0) s FROM fin_payments "
              "WHERE invoice_id=? AND kind='invoice_payment'",
              (invoice_id,)).fetchone()["s"] or 0
    total = float(row["total"] or 0)
    if row["status"] == "void":
        return
    if paid >= total - 1e-9 and total > 0:
        new = "paid"
    elif paid > 0:
        new = "partially_paid"
    elif row["status"] in ("sent", "partially_paid", "paid"):
        new = "sent"
    else:
        new = row["status"]
    ex("UPDATE fin_invoices SET status=?, updated_at=? WHERE id=?",
       (new, _app().now_iso(), invoice_id))


def _account_balance(account_id, opening):
    inn = _q("SELECT COALESCE(SUM(amount),0) s FROM fin_payments "
             "WHERE account_id=? AND kind='invoice_payment'",
             (account_id,), one=True)["s"]
    out = _q("SELECT COALESCE(SUM(amount),0) s FROM fin_payments "
             "WHERE account_id=? AND kind='vendor_payment'",
             (account_id,), one=True)["s"]
    return _money(opening) + _money(inn) - _money(out)


def _account_view(acc):
    d = _rd(acc)
    d["opening_balance"] = _money(d.get("opening_balance"))
    d["balance"] = _account_balance(d["id"], d["opening_balance"])
    return d


def _payroll_totals_for_month(month):
    """Read-only payroll totals for one YYYY-MM month (final runs only).

    Returns {run, gross, net, payslips} or None when no final run exists
    for the month. NEVER writes to hr_* tables."""
    run = _q("SELECT * FROM hr_payroll_runs WHERE month=? AND status='final'",
             (month,), one=True)
    if not run:
        return None
    slips = _q("SELECT p.*, e.first_name, e.last_name, e.emp_code "
               "FROM hr_payslips p LEFT JOIN hr_employees e "
               "ON e.id=p.employee_id WHERE p.run_id=? ORDER BY e.emp_code",
               (run["id"],))
    out = []
    gross = net = 0.0
    for s in slips:
        d = _rd(s)
        d["employee_name"] = ((d.get("first_name") or "") + " " +
                              (d.get("last_name") or "")).strip()
        d["gross"] = _money(d.get("gross"))
        d["net"] = _money(d.get("net"))
        gross += d["gross"]
        net += d["net"]
        out.append(d)
    return {"run": _rd(run), "gross": _money(gross), "net": _money(net),
            "payslips": out}


def _latest_final_payroll():
    run = _q("SELECT * FROM hr_payroll_runs WHERE status='final' "
             "ORDER BY month DESC LIMIT 1", one=True)
    if not run:
        return {"month": None, "gross_total": 0.0, "net_total": 0.0,
                "payslip_count": 0}
    t = _payroll_totals_for_month(run["month"])
    return {"month": run["month"], "gross_total": t["gross"],
            "net_total": t["net"], "payslip_count": len(t["payslips"])}


# ---- request handler -------------------------------------------------------

def handle(h, user, sess, path, query):
    """Serve one /api/v1/finance/* request. The caller (app.py api())
    has already run need_auth(), so the user is signed in and, for
    writes, the CSRF check has passed. Returns after sending a response.
    """
    ensure_schema()
    m = h.command
    role = fin_role_for(user)
    if role is None:
        return h.send_json(403, {"error": "no finance access"})
    # Read-only roles: every write is 403, before any other check.
    if m in ("POST", "PUT", "PATCH", "DELETE") and role in ("finance_auditor", "finance_viewer"):
        return h.send_json(403, {"error": "finance role is read-only"})
    rest = path[len(PREFIX):] or "/"
    qs = parse_qs(query or {})
    is_admin = (role == "finance_admin")

    def need_admin():
        if not is_admin:
            h.send_json(403, {"error": "finance admin only"})
            return False
        return True

    def bad(msg):
        return h.send_json(400, {"error": msg})

    # ---- dashboard ----
    if rest == "/dashboard" and m == "GET":
        totals = _dashboard_totals()
        recent_inv = [_invoice_view(inv) for inv in _q(
            "SELECT * FROM fin_invoices WHERE status!='void' "
            "ORDER BY created_at DESC LIMIT 5")]
        month = _this_month()
        income_mtd = _q("SELECT COALESCE(SUM(amount),0) s FROM fin_payments "
                        "WHERE kind='invoice_payment' AND substr(pay_date,1,7)=?",
                        (month,), one=True)["s"]
        expense_mtd = _q("SELECT COALESCE(SUM(amount),0) s FROM fin_expenses "
                         "WHERE substr(expense_date,1,7)=?", (month,), one=True)["s"]
        recent_exp = [_rd(r) for r in _q(
            "SELECT * FROM fin_expenses ORDER BY created_at DESC LIMIT 5")]
        for e in recent_exp:
            e["amount"] = _money(e.get("amount"))
        payroll = _latest_final_payroll()
        return h.send_json(200, {
            "company": fin_setting("company_name", SETTING_DEFAULTS["company_name"]),
            "cash": _money(totals["cash"]),
            "receivables": _money(totals["receivables"]),
            "payables": _money(totals["payables"]),
            "income_mtd": _money(income_mtd),
            "expense_mtd": _money(expense_mtd),
            "month": month,
            "latest_payroll": payroll,
            "overdue_invoices": totals["overdue_count"],
            "overdue_amount": _money(totals["overdue_amount"]),
            "recent_invoices": recent_inv,
            "recent_expenses": recent_exp,
        })

    # ---- payroll (read-only) ----
    if rest == "/payroll" and m == "GET":
        month = (qs.get("month") or [None])[0]
        if month is not None and not re.match(r"^\d{4}-\d{2}$", month):
            return bad("month must be YYYY-MM")
        if month is None:
            run = _q("SELECT month FROM hr_payroll_runs WHERE status='final' "
                     "ORDER BY month DESC LIMIT 1", one=True)
            month = run["month"] if run else None
        if month is None:
            return h.send_json(200, {"month": None, "run": None,
                                     "payslips": [], "totals": {"gross": 0.0, "net": 0.0, "employees": 0}})
        t = _payroll_totals_for_month(month)
        if t is None:
            return h.send_json(200, {"month": month, "run": None,
                                     "payslips": [], "totals": {"gross": 0.0, "net": 0.0, "employees": 0}})
        return h.send_json(200, {"month": month, "run": t["run"],
                                 "payslips": t["payslips"],
                                 "totals": {"gross": t["gross"], "net": t["net"],
                                            "employees": len(t["payslips"])}})

    # ---- reports ----
    if rest.startswith("/reports/") and m == "GET":
        return _reports(h, rest, qs)

    # ---- settings (finance_admin only) ----
    if rest == "/settings":
        if not is_admin:
            return h.send_json(403, {"error": "finance admin only"})
        if m == "GET":
            return h.send_json(200, {"settings": _all_settings()})
        if m == "PUT":
            b = _body(h)
            if b is None:
                return
            try:
                updates = _validate_settings(b)
            except _BadRequest as e:
                return bad(str(e))
            for k, v in updates.items():
                _q("INSERT INTO fin_settings (key, value) VALUES (?,?) "
                   "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value", (k, v))
            _audit(h, user, "settings_updated", "fin_settings", "settings",
                   ",".join(sorted(updates)))
            return h.send_json(200, {"ok": True, "settings": _all_settings()})
        return h.send_json(404, {"error": "not found"})

    # ---- access grants (platform_admin only) ----
    if rest == "/access" or re.match(r"^/access/[^/]+$", rest):
        if not is_admin:
            return h.send_json(403, {"error": "finance admin only"})
        if m == "GET" and rest == "/access":
            rows = [_rd(r) for r in _q("SELECT * FROM fin_access ORDER BY created_at")]
            return h.send_json(200, {"access": rows})
        if m == "POST" and rest == "/access":
            b = _body(h)
            if b is None:
                return
            try:
                uid = _req_str(b, "user_id", 100)
                frole = _req_str(b, "fin_role", 30)
            except _BadRequest as e:
                return bad(str(e))
            if frole not in FIN_ROLES:
                return bad("fin_role must be finance_manager or finance_viewer")
            if not _q("SELECT id FROM users WHERE id=?", (uid,), one=True):
                return h.send_json(404, {"error": "user not found"})
            _q("INSERT INTO fin_access (user_id, fin_role, granted_by, created_at) "
               "VALUES (?,?,?,?) ON CONFLICT (user_id) DO UPDATE SET "
               "fin_role=EXCLUDED.fin_role, granted_by=EXCLUDED.granted_by",
               (uid, frole, user["id"], _app().now_iso()))
            _audit(h, user, "access_granted", "fin_access", uid, frole)
            return h.send_json(200, {"ok": True, "user_id": uid, "fin_role": frole})
        if m == "DELETE":
            uid = None
            mm = re.match(r"^/access/([^/]+)$", rest)
            if mm:
                uid = mm.group(1)
            else:
                b = h.read_json()
                if isinstance(b, dict):
                    uid = b.get("user_id")
            if not uid:
                return bad("user_id is required")
            row = _q("SELECT * FROM fin_access WHERE user_id=?", (uid,), one=True)
            if not row:
                return h.send_json(404, {"error": "grant not found"})
            _q("DELETE FROM fin_access WHERE user_id=?", (uid,))
            _audit(h, user, "access_revoked", "fin_access", uid, row["fin_role"])
            return h.send_json(200, {"ok": True})
        return h.send_json(404, {"error": "not found"})

    # ---- accounts ----
    if rest == "/accounts":
        if m == "GET":
            return h.send_json(200, {"accounts": [_account_view(r) for r in
                                                 _q("SELECT * FROM fin_accounts ORDER BY name")]})
        if m == "POST":
            b = _body(h)
            if b is None:
                return
            try:
                name = _req_str(b, "name", 120)
                kind = _req_str(b, "kind", 20)
                opening = _req_money(b, "opening_balance") if b.get("opening_balance") is not None else 0.0
                currency = _opt_str(b, "currency", 10) or "INR"
            except _BadRequest as e:
                return bad(str(e))
            if kind not in ACCOUNT_KINDS:
                return bad("kind must be bank or cash")
            if _q("SELECT id FROM fin_accounts WHERE lower(name)=lower(?)", (name,), one=True):
                return bad("an account with that name already exists")
            aid = _app().new_id()
            now = _app().now_iso()
            _q("INSERT INTO fin_accounts VALUES (?,?,?,?,?,?,?,?)",
               (aid, name, kind, opening, currency, 1, now, now))
            _audit(h, user, "account_created", "fin_account", aid, name)
            return h.send_json(200, {"ok": True, "id": aid})
        return h.send_json(404, {"error": "not found"})
    mm = re.match(r"^/accounts/([^/]+)$", rest)
    if mm:
        acc = _q("SELECT * FROM fin_accounts WHERE id=?", (mm.group(1),), one=True)
        if not acc:
            return h.send_json(404, {"error": "account not found"})
        if m == "GET":
            return h.send_json(200, {"account": _account_view(acc)})
        if m == "PUT":
            b = _body(h)
            if b is None:
                return
            try:
                name = _req_str(b, "name", 120) if b.get("name") is not None else acc["name"]
                kind = _req_str(b, "kind", 20) if b.get("kind") is not None else acc["kind"]
                opening = _req_money(b, "opening_balance") if b.get("opening_balance") is not None else acc["opening_balance"]
                currency = _opt_str(b, "currency", 10) if b.get("currency") is not None else acc["currency"]
                active = b.get("is_active", acc["is_active"])
            except _BadRequest as e:
                return bad(str(e))
            if kind not in ACCOUNT_KINDS:
                return bad("kind must be bank or cash")
            if int(active) not in (0, 1):
                return bad("is_active must be 0 or 1")
            other = _q("SELECT id FROM fin_accounts WHERE lower(name)=lower(?) AND id!=?",
                       (name, acc["id"]), one=True)
            if other:
                return bad("an account with that name already exists")
            _q("UPDATE fin_accounts SET name=?, kind=?, opening_balance=?, currency=?, "
               "is_active=?, updated_at=? WHERE id=?",
               (name, kind, opening, currency, int(active), _app().now_iso(), acc["id"]))
            _audit(h, user, "account_updated", "fin_account", acc["id"], name)
            return h.send_json(200, {"ok": True})
        if m == "DELETE":
            if not is_admin:
                return h.send_json(403, {"error": "only finance admin deletes accounts"})
            if _q("SELECT id FROM fin_payments WHERE account_id=? LIMIT 1", (acc["id"],), one=True):
                return bad("account has payments and cannot be deleted")
            if _q("SELECT id FROM fin_expenses WHERE account_id=? LIMIT 1", (acc["id"],), one=True):
                return bad("account has expenses and cannot be deleted")
            _q("DELETE FROM fin_accounts WHERE id=?", (acc["id"],))
            _audit(h, user, "account_deleted", "fin_account", acc["id"], acc["name"])
            return h.send_json(200, {"ok": True})
        return h.send_json(404, {"error": "not found"})

    # ---- customers ----
    if rest == "/customers":
        if m == "GET":
            rows = [_rd(r) for r in _q("SELECT * FROM fin_customers ORDER BY name")]
            return h.send_json(200, {"customers": rows})
        if m == "POST":
            b = _body(h)
            if b is None:
                return
            try:
                vals = _party_fields(b, require_name=True)
            except _BadRequest as e:
                return bad(str(e))
            # T3-002 (sweep v2): a second customer with the same email is
            # a 409 with a readable message (the HRMS-employee precedent).
            # Duplicate NAMES stay allowed — same company, new contact.
            if vals["email"] and _q("SELECT id FROM fin_customers WHERE lower(email)=lower(?)",
                                    (vals["email"],), one=True):
                return h.send_json(409, {"error": "a customer with email %s already exists" % vals["email"]})
            cid = _app().new_id()
            now = _app().now_iso()
            _q("INSERT INTO fin_customers VALUES (?,?,?,?,?,?,?,?)",
               (cid, vals["name"], vals["email"], vals["phone"], vals["address"],
                vals["gstin"], now, now))
            _audit(h, user, "customer_created", "fin_customer", cid, vals["name"])
            return h.send_json(200, {"ok": True, "id": cid})
        return h.send_json(404, {"error": "not found"})
    mm = re.match(r"^/customers/([^/]+)$", rest)
    if mm:
        row = _q("SELECT * FROM fin_customers WHERE id=?", (mm.group(1),), one=True)
        if not row:
            return h.send_json(404, {"error": "customer not found"})
        if m == "GET":
            return h.send_json(200, {"customer": _rd(row)})
        if m == "PUT":
            b = _body(h)
            if b is None:
                return
            try:
                vals = _party_fields(b, require_name=False, base=_rd(row))
            except _BadRequest as e:
                return bad(str(e))
            # T3-002 (sweep v2): the duplicate-email 409 also applies on
            # update (excluding the row itself).
            if vals["email"] and _q("SELECT id FROM fin_customers WHERE lower(email)=lower(?) AND id<>?",
                                    (vals["email"], row["id"]), one=True):
                return h.send_json(409, {"error": "a customer with email %s already exists" % vals["email"]})
            _q("UPDATE fin_customers SET name=?, email=?, phone=?, address=?, gstin=?, "
               "updated_at=? WHERE id=?",
               (vals["name"], vals["email"], vals["phone"], vals["address"],
                vals["gstin"], _app().now_iso(), row["id"]))
            _audit(h, user, "customer_updated", "fin_customer", row["id"], vals["name"])
            return h.send_json(200, {"ok": True})
        if m == "DELETE":
            # CB-020 (human sweep 2026-11-16): ALL finance DELETEs are
            # finance-admin-only (the invoice/payment/account precedent).
            # A finance_manager could previously delete customers,
            # vendors and expenses.
            if not is_admin:
                return h.send_json(403, {"error": "only finance admin deletes customers"})
            if _q("SELECT id FROM fin_invoices WHERE customer_id=? LIMIT 1", (row["id"],), one=True):
                return bad("customer has invoices and cannot be deleted")
            _q("DELETE FROM fin_customers WHERE id=?", (row["id"],))
            _audit(h, user, "customer_deleted", "fin_customer", row["id"], row["name"])
            return h.send_json(200, {"ok": True})
        return h.send_json(404, {"error": "not found"})

    # ---- vendors ----
    if rest == "/vendors":
        if m == "GET":
            rows = [_rd(r) for r in _q("SELECT * FROM fin_vendors ORDER BY name")]
            return h.send_json(200, {"vendors": rows})
        if m == "POST":
            b = _body(h)
            if b is None:
                return
            try:
                vals = _party_fields(b, require_name=True)
                cat = _req_str(b, "category", 20) if b.get("category") is not None else "other"
            except _BadRequest as e:
                return bad(str(e))
            if cat not in VENDOR_CATEGORIES:
                return bad("category must be one of: " + ", ".join(VENDOR_CATEGORIES))
            vid = _app().new_id()
            now = _app().now_iso()
            _q("INSERT INTO fin_vendors VALUES (?,?,?,?,?,?,?,?)",
               (vid, vals["name"], cat, vals["email"], vals["phone"], vals["gstin"], now, now))
            _audit(h, user, "vendor_created", "fin_vendor", vid, vals["name"])
            return h.send_json(200, {"ok": True, "id": vid})
        return h.send_json(404, {"error": "not found"})
    mm = re.match(r"^/vendors/([^/]+)$", rest)
    if mm:
        row = _q("SELECT * FROM fin_vendors WHERE id=?", (mm.group(1),), one=True)
        if not row:
            return h.send_json(404, {"error": "vendor not found"})
        if m == "GET":
            return h.send_json(200, {"vendor": _rd(row)})
        if m == "PUT":
            b = _body(h)
            if b is None:
                return
            try:
                vals = _party_fields(b, require_name=False, base=_rd(row))
                cat = _req_str(b, "category", 20) if b.get("category") is not None else row["category"]
            except _BadRequest as e:
                return bad(str(e))
            if cat not in VENDOR_CATEGORIES:
                return bad("category must be one of: " + ", ".join(VENDOR_CATEGORIES))
            _q("UPDATE fin_vendors SET name=?, category=?, email=?, phone=?, gstin=?, "
               "updated_at=? WHERE id=?",
               (vals["name"], cat, vals["email"], vals["phone"],
                vals["gstin"], _app().now_iso(), row["id"]))
            _audit(h, user, "vendor_updated", "fin_vendor", row["id"], vals["name"])
            return h.send_json(200, {"ok": True})
        if m == "DELETE":
            # CB-020 (human sweep 2026-11-16): finance-admin-only, as
            # with invoices/payments/accounts.
            if not is_admin:
                return h.send_json(403, {"error": "only finance admin deletes vendors"})
            if _q("SELECT id FROM fin_expenses WHERE vendor_id=? LIMIT 1", (row["id"],), one=True):
                return bad("vendor has expenses and cannot be deleted")
            _q("DELETE FROM fin_vendors WHERE id=?", (row["id"],))
            _audit(h, user, "vendor_deleted", "fin_vendor", row["id"], row["name"])
            return h.send_json(200, {"ok": True})
        return h.send_json(404, {"error": "not found"})

    # ---- invoices ----
    if rest == "/invoices":
        if m == "GET":
            status = (qs.get("status") or [None])[0]
            cust = (qs.get("customer_id") or [None])[0]
            rows = _q("SELECT * FROM fin_invoices ORDER BY issue_date DESC, created_at DESC")
            out = []
            for inv in rows:
                v = _invoice_view(inv)
                if status and v["derived_status"] != status and v["status"] != status:
                    continue
                if cust and v.get("customer_id") != cust:
                    continue
                out.append(v)
            return h.send_json(200, {"invoices": out})
        if m == "POST":
            b = _body(h)
            if b is None:
                return
            try:
                inv, items = _validate_invoice_body(b)
            except _BadRequest as e:
                return bad(str(e))
            if inv["customer_id"] and not _q(
                    "SELECT id FROM fin_customers WHERE id=?", (inv["customer_id"],), one=True):
                return h.send_json(404, {"error": "customer not found"})
            app = _app()
            iid = app.new_id()
            now = app.now_iso()
            prefix = fin_setting("invoice_prefix", "INV")
            year = inv["issue_date"][:4]
            number_holder = {}

            def work(ex):
                seq_row = ex("SELECT value FROM fin_settings WHERE key='invoice_seq'").fetchone()
                seq = int(seq_row["value"]) if seq_row else 1
                number = "%s-%s-%04d" % (prefix, year, seq)
                number_holder["number"] = number
                ex("INSERT INTO fin_invoices VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                   (iid, number, inv["customer_id"], inv["issue_date"], inv["due_date"],
                    "draft", inv["subtotal"], inv["tax"], inv["total"], inv["notes"], now, now))
                for n, it in enumerate(items):
                    ex("INSERT INTO fin_invoice_items VALUES (?,?,?,?,?,?,?)",
                       (app.new_id(), iid, it["description"], it["qty"], it["rate"], it["amount"], n))
                ex("INSERT INTO fin_settings (key, value) VALUES ('invoice_seq', ?) "
                   "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value", (str(seq + 1),))

            try:
                _atomic(work)
            except _BadRequest as e:
                return bad(str(e))
            except Exception:
                return h.send_json(500, {"error": "could not create invoice"})
            _audit(h, user, "invoice_created", "fin_invoice", iid, number_holder.get("number", ""))
            return h.send_json(200, {"ok": True, "id": iid, "number": number_holder.get("number")})
        return h.send_json(404, {"error": "not found"})
    mm = re.match(r"^/invoices/([^/]+)/(send|void)$", rest)
    if mm and m == "POST":
        inv = _q("SELECT * FROM fin_invoices WHERE id=?", (mm.group(1),), one=True)
        if not inv:
            return h.send_json(404, {"error": "invoice not found"})
        action = mm.group(2)
        if action == "send":
            if inv["status"] != "draft":
                return bad("only a draft invoice can be sent")
            _q("UPDATE fin_invoices SET status='sent', updated_at=? WHERE id=?",
               (_app().now_iso(), inv["id"]))
            _audit(h, user, "invoice_sent", "fin_invoice", inv["id"], inv["number"])
            return h.send_json(200, {"ok": True, "status": "sent"})
        # void
        if inv["status"] == "void":
            return bad("invoice is already void")
        if _invoice_paid_total(inv["id"]) > 0:
            return bad("cannot void an invoice with payments")
        _q("UPDATE fin_invoices SET status='void', updated_at=? WHERE id=?",
           (_app().now_iso(), inv["id"]))
        _audit(h, user, "invoice_voided", "fin_invoice", inv["id"], inv["number"])
        return h.send_json(200, {"ok": True, "status": "void"})
    mm = re.match(r"^/invoices/([^/]+)$", rest)
    if mm:
        inv = _q("SELECT * FROM fin_invoices WHERE id=?", (mm.group(1),), one=True)
        if not inv:
            return h.send_json(404, {"error": "invoice not found"})
        if m == "GET":
            return h.send_json(200, {"invoice": _invoice_view(inv)})
        if m == "PUT":
            if inv["status"] not in ("draft", "sent"):
                return bad("only draft or sent invoices can be edited")
            b = _body(h)
            if b is None:
                return
            try:
                upd, items = _validate_invoice_body(b, base=_rd(inv))
            except _BadRequest as e:
                return bad(str(e))
            if upd["total"] < _invoice_paid_total(inv["id"]) - 1e-9:
                return bad("new total is below the amount already paid")
            if upd["customer_id"] and not _q(
                    "SELECT id FROM fin_customers WHERE id=?", (upd["customer_id"],), one=True):
                return h.send_json(404, {"error": "customer not found"})
            app = _app()

            def work(ex):
                ex("UPDATE fin_invoices SET customer_id=?, issue_date=?, due_date=?, "
                   "subtotal=?, tax=?, total=?, notes=?, updated_at=? WHERE id=?",
                   (upd["customer_id"], upd["issue_date"], upd["due_date"], upd["subtotal"],
                    upd["tax"], upd["total"], upd["notes"], app.now_iso(), inv["id"]))
                ex("DELETE FROM fin_invoice_items WHERE invoice_id=?", (inv["id"],))
                for n, it in enumerate(items):
                    ex("INSERT INTO fin_invoice_items VALUES (?,?,?,?,?,?,?)",
                       (app.new_id(), inv["id"], it["description"], it["qty"], it["rate"], it["amount"], n))

            _atomic(work)
            _audit(h, user, "invoice_updated", "fin_invoice", inv["id"], inv["number"])
            return h.send_json(200, {"ok": True})
        if m == "DELETE":
            if not is_admin:
                return h.send_json(403, {"error": "only finance admin deletes invoices"})
            if _invoice_paid_total(inv["id"]) > 0:
                return bad("invoice has payments and cannot be deleted")
            _q("DELETE FROM fin_invoice_items WHERE invoice_id=?", (inv["id"],))
            _q("DELETE FROM fin_invoices WHERE id=?", (inv["id"],))
            _audit(h, user, "invoice_deleted", "fin_invoice", inv["id"], inv["number"])
            return h.send_json(200, {"ok": True})
        return h.send_json(404, {"error": "not found"})

    # ---- expenses ----
    if rest == "/expenses":
        if m == "GET":
            status = (qs.get("status") or [None])[0]
            rows = _q("SELECT * FROM fin_expenses ORDER BY expense_date DESC, created_at DESC")
            out = []
            for r in rows:
                d = _rd(r)
                d["amount"] = _money(d.get("amount"))
                if status and d["status"] != status:
                    continue
                out.append(d)
            return h.send_json(200, {"expenses": out})
        if m == "POST":
            b = _body(h)
            if b is None:
                return
            try:
                vals = _validate_expense_body(b)
            except _BadRequest as e:
                return bad(str(e))
            if vals["vendor_id"] and not _q(
                    "SELECT id FROM fin_vendors WHERE id=?", (vals["vendor_id"],), one=True):
                return h.send_json(404, {"error": "vendor not found"})
            if vals["account_id"] and not _q(
                    "SELECT id FROM fin_accounts WHERE id=?", (vals["account_id"],), one=True):
                return h.send_json(404, {"error": "account not found"})
            eid = _app().new_id()
            now = _app().now_iso()
            _q("INSERT INTO fin_expenses VALUES (?,?,?,?,?,?,?,?,?,?,?)",
               (eid, vals["expense_date"], vals["vendor_id"], vals["category"],
                vals["description"], vals["amount"], vals["account_id"], "recorded",
                vals["receipt_ref"], now, now))
            _audit(h, user, "expense_created", "fin_expense", eid, vals["description"][:80])
            return h.send_json(200, {"ok": True, "id": eid})
        return h.send_json(404, {"error": "not found"})
    mm = re.match(r"^/expenses/([^/]+)$", rest)
    if mm:
        row = _q("SELECT * FROM fin_expenses WHERE id=?", (mm.group(1),), one=True)
        if not row:
            return h.send_json(404, {"error": "expense not found"})
        if m == "GET":
            d = _rd(row)
            d["amount"] = _money(d.get("amount"))
            return h.send_json(200, {"expense": d})
        if m == "PUT":
            if row["status"] != "recorded":
                return bad("only a recorded (unpaid) expense can be edited")
            b = _body(h)
            if b is None:
                return
            try:
                vals = _validate_expense_body(b, base=_rd(row))
            except _BadRequest as e:
                return bad(str(e))
            if vals["vendor_id"] and not _q(
                    "SELECT id FROM fin_vendors WHERE id=?", (vals["vendor_id"],), one=True):
                return h.send_json(404, {"error": "vendor not found"})
            if vals["account_id"] and not _q(
                    "SELECT id FROM fin_accounts WHERE id=?", (vals["account_id"],), one=True):
                return h.send_json(404, {"error": "account not found"})
            _q("UPDATE fin_expenses SET expense_date=?, vendor_id=?, category=?, description=?, "
               "amount=?, account_id=?, receipt_ref=?, updated_at=? WHERE id=?",
               (vals["expense_date"], vals["vendor_id"], vals["category"], vals["description"],
                vals["amount"], vals["account_id"], vals["receipt_ref"], _app().now_iso(), row["id"]))
            _audit(h, user, "expense_updated", "fin_expense", row["id"], vals["description"][:80])
            return h.send_json(200, {"ok": True})
        if m == "DELETE":
            # CB-020 (human sweep 2026-11-16): finance-admin-only, as
            # with invoices/payments/accounts.
            if not is_admin:
                return h.send_json(403, {"error": "only finance admin deletes expenses"})
            if row["status"] != "recorded":
                return bad("only a recorded (unpaid) expense can be deleted")
            _q("DELETE FROM fin_expenses WHERE id=?", (row["id"],))
            _audit(h, user, "expense_deleted", "fin_expense", row["id"], row["description"][:80])
            return h.send_json(200, {"ok": True})
        return h.send_json(404, {"error": "not found"})

    # ---- payments ----
    if rest == "/payments":
        if m == "GET":
            kind = (qs.get("kind") or [None])[0]
            inv = (qs.get("invoice_id") or [None])[0]
            exp = (qs.get("expense_id") or [None])[0]
            acc = (qs.get("account_id") or [None])[0]
            rows = _q("SELECT * FROM fin_payments ORDER BY pay_date DESC, created_at DESC")
            out = []
            for r in rows:
                d = _rd(r)
                d["amount"] = _money(d.get("amount"))
                if kind and d["kind"] != kind:
                    continue
                if inv and d.get("invoice_id") != inv:
                    continue
                if exp and d.get("expense_id") != exp:
                    continue
                if acc and d.get("account_id") != acc:
                    continue
                out.append(d)
            return h.send_json(200, {"payments": out})
        if m == "POST":
            b = _body(h)
            if b is None:
                return
            try:
                vals = _validate_payment_body(b)
            except _BadRequest as e:
                return bad(str(e))
            app = _app()
            pid = app.new_id()
            now = app.now_iso()
            # Reference checks (outside the txn; the txn itself only
            # writes, so a concurrent delete cannot slip a bad reference
            # past the balance check — the balance is re-checked inside).
            if vals["kind"] == "invoice_payment":
                inv = _q("SELECT * FROM fin_invoices WHERE id=?", (vals["invoice_id"],), one=True)
                if not inv:
                    return h.send_json(404, {"error": "invoice not found"})
                if inv["status"] == "void":
                    return bad("cannot pay a void invoice")
                if inv["status"] not in ("sent", "partially_paid"):
                    return bad("invoice must be sent before it can be paid")
            else:
                exp = _q("SELECT * FROM fin_expenses WHERE id=?", (vals["expense_id"],), one=True)
                if not exp:
                    return h.send_json(404, {"error": "expense not found"})
                if exp["status"] != "recorded":
                    return bad("expense is already paid")
                if abs(vals["amount"] - float(exp["amount"] or 0)) > 0.005:
                    return bad("vendor payment must equal the expense amount in full (v1)")
            if not _q("SELECT id FROM fin_accounts WHERE id=?", (vals["account_id"],), one=True):
                return h.send_json(404, {"error": "account not found"})

            def work(ex):
                # Re-check the balance inside the transaction: the
                # invoice could have been paid by a concurrent request.
                if vals["kind"] == "invoice_payment":
                    paid = ex("SELECT COALESCE(SUM(amount),0) s FROM fin_payments "
                              "WHERE invoice_id=? AND kind='invoice_payment'",
                              (vals["invoice_id"],)).fetchone()["s"] or 0
                    total = ex("SELECT total FROM fin_invoices WHERE id=?",
                               (vals["invoice_id"],)).fetchone()["total"]
                    if vals["amount"] > float(total or 0) - float(paid or 0) + 1e-9:
                        raise _BadRequest("payment exceeds the invoice balance")
                ex("INSERT INTO fin_payments VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (pid, vals["kind"], vals["invoice_id"], vals["expense_id"],
                    vals["account_id"], vals["amount"], vals["pay_date"],
                    vals["method"], vals["reference"], now))
                if vals["kind"] == "invoice_payment":
                    _recompute_invoice_status(ex, vals["invoice_id"])
                else:
                    ex("UPDATE fin_expenses SET status='paid', updated_at=? WHERE id=?",
                       (now, vals["expense_id"]))

            try:
                _atomic(work)
            except _BadRequest as e:
                return bad(str(e))
            except Exception:
                return h.send_json(500, {"error": "could not record payment"})
            _audit(h, user, "payment_created", "fin_payment", pid,
                   "%s %.2f" % (vals["kind"], vals["amount"]))
            return h.send_json(200, {"ok": True, "id": pid})
        return h.send_json(404, {"error": "not found"})
    mm = re.match(r"^/payments/([^/]+)$", rest)
    if mm:
        row = _q("SELECT * FROM fin_payments WHERE id=?", (mm.group(1),), one=True)
        if not row:
            return h.send_json(404, {"error": "payment not found"})
        if m == "GET":
            d = _rd(row)
            d["amount"] = _money(d.get("amount"))
            return h.send_json(200, {"payment": d})
        if m == "DELETE":
            if not is_admin:
                return h.send_json(403, {"error": "only finance admin deletes payments"})
            # Follow-up 2026-11-16: _q returns a sqlite3.Row on
            # SQLite (no .get) and a dict on PG. Convert once with
            # _rd before any .get, or payment DELETE 500s on SQLite
            # while live (PG) is unaffected.
            d = _rd(row)
            pid = d["id"]
            kind = d["kind"]
            inv_id = d.get("invoice_id")
            exp_id = d.get("expense_id")

            def work(ex):
                ex("DELETE FROM fin_payments WHERE id=?", (pid,))
                if kind == "invoice_payment" and inv_id:
                    _recompute_invoice_status(ex, inv_id)
                elif kind == "vendor_payment" and exp_id:
                    # Only un-pay an expense whose only payment this was.
                    left = ex("SELECT COUNT(*) c FROM fin_payments WHERE expense_id=?",
                              (exp_id,)).fetchone()["c"]
                    if not left:
                        ex("UPDATE fin_expenses SET status='recorded', updated_at=? WHERE id=?",
                           (_app().now_iso(), exp_id))

            _atomic(work)
            _audit(h, user, "payment_deleted", "fin_payment", pid,
                   "%s %.2f" % (kind, _money(d.get("amount"))))
            return h.send_json(200, {"ok": True})
        return h.send_json(404, {"error": "not found"})

    return h.send_json(404, {"error": "not found"})


# ---- body validators -------------------------------------------------------

def _party_fields(b, require_name, base=None):
    base = base or {}
    if require_name or b.get("name") is not None:
        name = _req_str(b, "name", 120) if (require_name or b.get("name") is not None) else base.get("name", "")
    else:
        name = base.get("name", "")
    if require_name and not name:
        raise _BadRequest("name is required")
    return {
        "name": name,
        "email": _opt_str(b, "email", 200) if b.get("email") is not None else base.get("email", ""),
        "phone": _opt_str(b, "phone", 40) if b.get("phone") is not None else base.get("phone", ""),
        "address": _opt_str(b, "address", 500) if b.get("address") is not None else base.get("address", ""),
        "gstin": _opt_str(b, "gstin", 20) if b.get("gstin") is not None else base.get("gstin", ""),
    }


def _validate_invoice_body(b, base=None):
    base = base or {}
    customer_id = b.get("customer_id", base.get("customer_id"))
    if customer_id is not None and not isinstance(customer_id, str):
        raise _BadRequest("customer_id must be a string")
    issue_date = b.get("issue_date", base.get("issue_date"))
    due_date = b.get("due_date", base.get("due_date"))
    if not _valid_date(issue_date):
        raise _BadRequest("issue_date must be a YYYY-MM-DD date")
    if not _valid_date(due_date):
        raise _BadRequest("due_date must be a YYYY-MM-DD date")
    if due_date < issue_date:
        raise _BadRequest("due_date must not be before issue_date")
    raw_items = b.get("items")
    if raw_items is None and base:
        raw_items = None  # PUT without items keeps existing items
    if raw_items is None and not base:
        raise _BadRequest("items are required")
    items = []
    subtotal = 0.0
    if raw_items is not None:
        if not isinstance(raw_items, list) or not raw_items:
            raise _BadRequest("items must be a non-empty list")
        for it in raw_items:
            if not isinstance(it, dict):
                raise _BadRequest("each item must be an object")
            desc = _req_str(it, "description", 300)
            try:
                qty = float(it.get("qty"))
                rate = float(it.get("rate"))
            except (TypeError, ValueError):
                raise _BadRequest("item qty and rate must be numbers")
            if qty <= 0 or rate < 0:
                raise _BadRequest("item qty must be positive and rate not negative")
            amount = round(qty * rate, 2)
            items.append({"description": desc, "qty": qty, "rate": round(rate, 2), "amount": amount})
            subtotal += amount
    else:
        # PUT without items: keep existing items and subtotal.
        existing = [_rd(r) for r in _q(
            "SELECT * FROM fin_invoice_items WHERE invoice_id=? ORDER BY seq, id", (base["id"],))]
        for it in existing:
            items.append({"description": it["description"], "qty": float(it["qty"]),
                          "rate": float(it["rate"]), "amount": float(it["amount"])})
            subtotal += float(it["amount"])
    subtotal = round(subtotal, 2)
    tax = _req_money(b, "tax") if b.get("tax") is not None else _money(base.get("tax"))
    return ({
        "customer_id": customer_id or None,
        "issue_date": issue_date,
        "due_date": due_date,
        "subtotal": subtotal,
        "tax": tax,
        "total": round(subtotal + tax, 2),
        "notes": _opt_str(b, "notes", 1000) if b.get("notes") is not None else base.get("notes", ""),
    }, items)


def _validate_expense_body(b, base=None):
    base = base or {}
    expense_date = b.get("expense_date", base.get("expense_date"))
    if not _valid_date(expense_date):
        raise _BadRequest("expense_date must be a YYYY-MM-DD date")
    category = b.get("category", base.get("category"))
    if not isinstance(category, str) or not category.strip():
        raise _BadRequest("category is required")
    description = b.get("description", base.get("description"))
    if not isinstance(description, str) or not description.strip():
        raise _BadRequest("description is required")
    amount = _req_money(b, "amount") if b.get("amount") is not None else _money(base.get("amount"))
    if amount <= 0:
        raise _BadRequest("amount must be positive")
    vendor_id = b.get("vendor_id", base.get("vendor_id"))
    account_id = b.get("account_id", base.get("account_id"))
    return {
        "expense_date": expense_date,
        "vendor_id": vendor_id or None,
        "category": category.strip()[:80],
        "description": description.strip()[:500],
        "amount": amount,
        "account_id": account_id or None,
        "receipt_ref": _opt_str(b, "receipt_ref", 120) if b.get("receipt_ref") is not None else base.get("receipt_ref", ""),
    }


def _validate_payment_body(b):
    kind = b.get("kind")
    if kind not in ("invoice_payment", "vendor_payment"):
        raise _BadRequest("kind must be invoice_payment or vendor_payment")
    amount = _req_money(b, "amount")
    if amount <= 0:
        raise _BadRequest("amount must be positive")
    pay_date = _req_date(b, "pay_date")
    method = _req_str(b, "method", 20)
    if method not in PAY_METHODS:
        raise _BadRequest("method must be one of: " + ", ".join(PAY_METHODS))
    account_id = b.get("account_id")
    if not isinstance(account_id, str) or not account_id:
        raise _BadRequest("account_id is required")
    invoice_id = b.get("invoice_id") if kind == "invoice_payment" else None
    expense_id = b.get("expense_id") if kind == "vendor_payment" else None
    if kind == "invoice_payment" and not invoice_id:
        raise _BadRequest("invoice_id is required for invoice payments")
    if kind == "vendor_payment" and not expense_id:
        raise _BadRequest("expense_id is required for vendor payments")
    return {
        "kind": kind,
        "invoice_id": invoice_id,
        "expense_id": expense_id,
        "account_id": account_id,
        "amount": amount,
        "pay_date": pay_date,
        "method": method,
        "reference": _opt_str(b, "reference", 120),
    }


def _validate_settings(b):
    updates = {}
    for k in SETTING_KEYS:
        if k not in b:
            continue
        v = b[k]
        if not isinstance(v, str):
            raise _BadRequest("%s must be a string" % k)
        v = v.strip()
        if k == "company_name" and not (1 <= len(v) <= 120):
            raise _BadRequest("company_name must be 1-120 characters")
        if k == "currency" and not re.match(r"^[A-Z]{3}$", v):
            raise _BadRequest("currency must be a 3-letter code")
        if k == "invoice_prefix" and not re.match(r"^[A-Z0-9-]{1,10}$", v):
            raise _BadRequest("invoice_prefix must be 1-10 characters (A-Z, 0-9, -)")
        if k == "fy_start_month":
            try:
                n = int(v)
            except ValueError:
                raise _BadRequest("fy_start_month must be 1-12")
            if not 1 <= n <= 12:
                raise _BadRequest("fy_start_month must be 1-12")
            v = str(n)
        if k == "gstin" and len(v) > 15:
            raise _BadRequest("gstin must be at most 15 characters")
        updates[k] = v
    if not updates:
        raise _BadRequest("no recognised setting keys")
    return updates


# ---- dashboard / reports helpers -------------------------------------------

def _dashboard_totals():
    """Authoritative dashboard sums over ALL open invoices / expenses."""
    cash = 0.0
    for a in _q("SELECT * FROM fin_accounts WHERE is_active=1"):
        cash += _account_balance(a["id"], a["opening_balance"])
    receivables = 0.0
    overdue_count = 0
    overdue_amount = 0.0
    # Only ISSUED invoices (sent / partially_paid) count as receivables;
    # drafts have not been issued and paid invoices have no balance.
    for inv in _q("SELECT * FROM fin_invoices WHERE status IN ('sent','partially_paid')"):
        v = _invoice_view(inv)
        if v["balance"] > 0:
            receivables += v["balance"]
            if v["overdue"]:
                overdue_count += 1
                overdue_amount += v["balance"]
    payables = _q("SELECT COALESCE(SUM(amount),0) s FROM fin_expenses WHERE status='recorded'",
                  one=True)["s"]
    return {"cash": _money(cash), "receivables": _money(receivables),
            "payables": _money(payables), "overdue_count": overdue_count,
            "overdue_amount": _money(overdue_amount)}


def _parse_period(qs):
    """?from&to (YYYY-MM-DD); defaults to the current financial year."""
    frm = (qs.get("from") or [None])[0]
    to = (qs.get("to") or [None])[0]
    today = date.today()
    if to is None:
        to = today.isoformat()
    if frm is None:
        try:
            fy_start = int(fin_setting("fy_start_month", "4"))
        except ValueError:
            fy_start = 4
        fy_year = today.year if today.month >= fy_start else today.year - 1
        frm = "%04d-%02d-01" % (fy_year, fy_start)
    if not _valid_date(frm) or not _valid_date(to):
        raise _BadRequest("from/to must be YYYY-MM-DD dates")
    if frm > to:
        raise _BadRequest("from must not be after to")
    return frm, to


def _aging_bucket(age_days):
    if age_days <= 0:
        return "current"
    if age_days <= 30:
        return "0-30"
    if age_days <= 60:
        return "31-60"
    if age_days <= 90:
        return "61-90"
    return "90+"


def _reports(h, rest, qs):
    try:
        frm, to = _parse_period(qs)
    except _BadRequest as e:
        return h.send_json(400, {"error": str(e)})
    today = date.today()
    if rest == "/reports/pnl":
        income = _q("SELECT COALESCE(SUM(total),0) s, COUNT(*) c FROM fin_invoices "
                    "WHERE status IN ('sent','paid','partially_paid') "
                    "AND issue_date>=? AND issue_date<=?",
                    (frm, to), one=True)
        expenses = _q("SELECT COALESCE(SUM(amount),0) s, COUNT(*) c FROM fin_expenses "
                      "WHERE expense_date>=? AND expense_date<=?", (frm, to), one=True)
        payroll = 0.0
        runs = []
        for r in _q("SELECT * FROM hr_payroll_runs WHERE status='final' "
                    "AND month>=? AND month<=? ORDER BY month",
                    (frm[:7], to[:7])):
            t = _payroll_totals_for_month(r["month"])
            payroll += t["gross"]
            runs.append({"month": r["month"], "gross_total": t["gross"],
                         "net_total": t["net"], "payslip_count": len(t["payslips"])})
        income_v = _money(income["s"])
        expenses_v = _money(expenses["s"])
        payroll_v = _money(payroll)
        return h.send_json(200, {
            "from": frm, "to": to,
            "income": income_v, "income_count": income["c"],
            "expenses": expenses_v, "expense_count": expenses["c"],
            "payroll": payroll_v, "payroll_runs": runs,
            "net": _money(income_v - expenses_v - payroll_v),
        })
    if rest == "/reports/cashflow":
        inn = _q("SELECT account_id, method, COALESCE(SUM(amount),0) s FROM fin_payments "
                 "WHERE kind='invoice_payment' AND pay_date>=? AND pay_date<=? "
                 "GROUP BY account_id, method", (frm, to))
        out = _q("SELECT account_id, method, COALESCE(SUM(amount),0) s FROM fin_payments "
                 "WHERE kind='vendor_payment' AND pay_date>=? AND pay_date<=? "
                 "GROUP BY account_id, method", (frm, to))
        accounts = {a["id"]: a["name"] for a in _q("SELECT * FROM fin_accounts")}
        by_account = {}
        by_method = {}
        total_in = total_out = 0.0
        for r in inn:
            amt = _money(r["s"])
            total_in += amt
            cell = by_account.setdefault(r["account_id"], {"account_id": r["account_id"],
                        "account_name": accounts.get(r["account_id"], r["account_id"]),
                        "inflow": 0.0, "outflow": 0.0})
            cell["inflow"] = _money(cell["inflow"] + amt)
            mm = by_method.setdefault(r["method"], {"inflow": 0.0, "outflow": 0.0})
            mm["inflow"] = _money(mm["inflow"] + amt)
        for r in out:
            amt = _money(r["s"])
            total_out += amt
            cell = by_account.setdefault(r["account_id"], {"account_id": r["account_id"],
                        "account_name": accounts.get(r["account_id"], r["account_id"]),
                        "inflow": 0.0, "outflow": 0.0})
            cell["outflow"] = _money(cell["outflow"] + amt)
            mm = by_method.setdefault(r["method"], {"inflow": 0.0, "outflow": 0.0})
            mm["outflow"] = _money(mm["outflow"] + amt)
        for cell in by_account.values():
            cell["net"] = _money(cell["inflow"] - cell["outflow"])
        return h.send_json(200, {
            "from": frm, "to": to,
            "inflow": _money(total_in), "outflow": _money(total_out),
            "net": _money(total_in - total_out),
            "by_account": sorted(by_account.values(), key=lambda c: c["account_name"]),
            "by_method": by_method,
        })
    if rest == "/reports/outstanding":
        buckets = ("current", "0-30", "31-60", "61-90", "90+")
        recv = {b: {"count": 0, "amount": 0.0} for b in buckets}
        recv_total = 0.0
        recv_list = []
        for inv in _q("SELECT * FROM fin_invoices "
                      "WHERE status IN ('sent','partially_paid')"):
            v = _invoice_view(inv)
            if v["balance"] <= 0:
                continue
            age = (today - datetime.strptime(v["due_date"], "%Y-%m-%d").date()).days if v.get("due_date") else 0
            bucket = _aging_bucket(age)
            recv[bucket]["count"] += 1
            recv[bucket]["amount"] = _money(recv[bucket]["amount"] + v["balance"])
            recv_total += v["balance"]
            recv_list.append({"id": v["id"], "number": v["number"],
                              "customer_id": v.get("customer_id"), "due_date": v.get("due_date"),
                              "balance": v["balance"], "days_overdue": age,
                              "bucket": bucket, "derived_status": v["derived_status"]})
        pay = {b: {"count": 0, "amount": 0.0} for b in buckets}
        pay_total = 0.0
        pay_list = []
        for r in _q("SELECT * FROM fin_expenses WHERE status='recorded'"):
            d = _rd(r)
            age = (today - datetime.strptime(d["expense_date"], "%Y-%m-%d").date()).days if d.get("expense_date") else 0
            bucket = _aging_bucket(age)
            amt = _money(d.get("amount"))
            pay[bucket]["count"] += 1
            pay[bucket]["amount"] = _money(pay[bucket]["amount"] + amt)
            pay_total += amt
            pay_list.append({"id": d["id"], "expense_date": d.get("expense_date"),
                             "vendor_id": d.get("vendor_id"), "category": d.get("category"),
                             "description": d.get("description"), "amount": amt,
                             "age_days": age, "bucket": bucket})
        return h.send_json(200, {
            "receivables": {"total": _money(recv_total), "buckets": recv,
                            "invoices": recv_list},
            "payables": {"total": _money(pay_total), "buckets": pay,
                         "expenses": pay_list},
        })
    return h.send_json(404, {"error": "not found"})
