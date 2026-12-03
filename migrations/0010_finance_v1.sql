-- 0010_finance_v1.sql
-- Enterprise One Finance app (v1) for KNKP Travels Pvt. Ltd. (Manish, 2026-11-16).
-- Data model per ~/workspace/enterprise-one-finance/FEATURE-MAP.md §2.
-- Plain DDL that runs on BOTH backends (SQLite + PostgreSQL): CREATE
-- TABLE IF NOT EXISTS / CREATE INDEX IF NOT EXISTS only. No seed/demo
-- rows: at first boot every fin_* table is empty (REAL VALUES ONLY).
-- Money is DOUBLE PRECISION rupees (matches the payslips convention).
-- Balances are computed, never stored; overdue is derived at read time.
-- The same DDL lives in finance_api.py SCHEMA (ensure_schema) so a
-- database that predates this migration still gets the tables; the
-- migration is the deploy-time record of the change.
-- Numbering verified 2026-11-16 against the bare mirror: the highest
-- migration on any branch is 0004 (the six ITSM branches, to be
-- renumbered 0004-0009 by the ITSM merge), so 0010 is the next free.
CREATE TABLE IF NOT EXISTS fin_accounts(
  id TEXT PRIMARY KEY, name TEXT UNIQUE, kind TEXT,
  opening_balance DOUBLE PRECISION DEFAULT 0, currency TEXT DEFAULT 'INR',
  is_active INTEGER DEFAULT 1, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS fin_customers(
  id TEXT PRIMARY KEY, name TEXT, email TEXT, phone TEXT, address TEXT,
  gstin TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS fin_vendors(
  id TEXT PRIMARY KEY, name TEXT, category TEXT, email TEXT, phone TEXT,
  gstin TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS fin_invoices(
  id TEXT PRIMARY KEY, number TEXT UNIQUE, customer_id TEXT,
  issue_date TEXT, due_date TEXT, status TEXT,
  subtotal DOUBLE PRECISION, tax DOUBLE PRECISION DEFAULT 0,
  total DOUBLE PRECISION, notes TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS fin_invoice_items(
  id TEXT PRIMARY KEY, invoice_id TEXT, description TEXT,
  qty DOUBLE PRECISION, rate DOUBLE PRECISION, amount DOUBLE PRECISION,
  seq INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS fin_expenses(
  id TEXT PRIMARY KEY, expense_date TEXT, vendor_id TEXT, category TEXT,
  description TEXT, amount DOUBLE PRECISION, account_id TEXT,
  status TEXT, receipt_ref TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS fin_payments(
  id TEXT PRIMARY KEY, kind TEXT, invoice_id TEXT, expense_id TEXT,
  account_id TEXT, amount DOUBLE PRECISION, pay_date TEXT, method TEXT,
  reference TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS fin_settings(
  key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS fin_access(
  user_id TEXT PRIMARY KEY, fin_role TEXT, granted_by TEXT, created_at TEXT);
CREATE INDEX IF NOT EXISTS idx_fin_invoices_customer ON fin_invoices(customer_id);
CREATE INDEX IF NOT EXISTS idx_fin_invoices_due ON fin_invoices(due_date);
CREATE INDEX IF NOT EXISTS idx_fin_invoice_items_invoice ON fin_invoice_items(invoice_id);
CREATE INDEX IF NOT EXISTS idx_fin_expenses_vendor ON fin_expenses(vendor_id);
CREATE INDEX IF NOT EXISTS idx_fin_expenses_account ON fin_expenses(account_id);
CREATE INDEX IF NOT EXISTS idx_fin_expenses_date ON fin_expenses(expense_date);
CREATE INDEX IF NOT EXISTS idx_fin_payments_invoice ON fin_payments(invoice_id);
CREATE INDEX IF NOT EXISTS idx_fin_payments_expense ON fin_payments(expense_id);
CREATE INDEX IF NOT EXISTS idx_fin_payments_account ON fin_payments(account_id);
CREATE INDEX IF NOT EXISTS idx_fin_payments_date ON fin_payments(pay_date);
