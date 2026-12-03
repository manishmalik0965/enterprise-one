/* FINANCE BRIDGE — wires the static Finance screens to the real E1
 * Finance APIs (/api/v1/finance/*).
 *
 * Served by the E1 server only, after it injects (serve time only):
 *   <script>window.__FINANCE__ = {user, fin_role, csrf, slug}</script>
 * This file reads window.__FINANCE__ and nothing else for identity/auth.
 * API base: /api/v1/finance/ (cookie session auth; writes send
 * X-CSRF-Token, the same header the E1 SPA uses). GETs need no CSRF.
 * No localStorage is used for auth (or at all). No user data, tokens,
 * or CSRF values are ever logged to the console.
 *
 * Roles (finance_api.fin_role_for): finance_admin (platform_admin,
 * full access), finance_manager (CRUD, no settings/access grants, no
 * invoice/account deletes), finance_auditor / finance_viewer
 * (read-only). Any API 403 renders an honest access-denied state.
 *
 * REAL VALUES ONLY: no sample/demo rows anywhere. Empty lists render
 * an honest "No data yet" state and every total starts at Rs 0.
 * Money: INR, 2dp, en-IN grouping.
 */
(function () {
  'use strict';

  /* ------------------------------------------------------------------ */
  /* Config / identity                                                   */
  /* ------------------------------------------------------------------ */
  var CFG = {};
  try { CFG = window.__FINANCE__ || {}; } catch (_) { CFG = {}; }
  var SLUG = CFG.slug || (function () {
    try {
      var m = (window.location.pathname || '').match(/\/finance\/([^\/\?#]+)/);
      return m ? decodeURIComponent(m[1]) : 'dashboard';
    } catch (_) { return 'dashboard'; }
  })();
  var USER = CFG.user || {};
  var ROLE = CFG.fin_role || '';
  var IS_ADMIN = ROLE === 'finance_admin';
  var IS_MANAGER = ROLE === 'finance_manager';
  var CAN_WRITE = IS_ADMIN || IS_MANAGER;
  var READ_ONLY = ROLE === 'finance_auditor' || ROLE === 'finance_viewer';
  var ROLE_LABELS = {
    finance_admin: 'Finance Admin',
    finance_manager: 'Finance Manager',
    finance_viewer: 'Finance Viewer',
    finance_auditor: 'Auditor (read-only)'
  };
  var ROLE_LABEL = ROLE_LABELS[ROLE] || ROLE || 'No finance access';

  /* ------------------------------------------------------------------ */
  /* Small helpers                                                       */
  /* ------------------------------------------------------------------ */
  function $(sel, root) { try { return (root || document).querySelector(sel); } catch (_) { return null; } }
  function $$(sel, root) {
    try { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
    catch (_) { return []; }
  }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  var INR = null;
  try { INR = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 2, maximumFractionDigits: 2 }); } catch (_) { INR = null; }
  function money(n) {
    var v = Number(n);
    if (!isFinite(v)) v = 0;
    if (INR) return INR.format(v);
    return '₹' + v.toFixed(2);
  }
  function num2(n) {
    var v = Number(n);
    if (!isFinite(v)) v = 0;
    try { return v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
    catch (_) { return v.toFixed(2); }
  }
  function todayISO() {
    var d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  function plusDaysISO(base, days) {
    var p = (base || todayISO()).split('-');
    var d = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]) + days);
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  function fyStartISO() {
    // Financial year starts in April (fin_settings fy_start_month default 4).
    var d = new Date();
    var y = d.getMonth() + 1 >= 4 ? d.getFullYear() : d.getFullYear() - 1;
    return y + '-04-01';
  }
  function fmtDate(s) { return s ? String(s).slice(0, 10) : '—'; }
  function queryParam(name) {
    try { return new URLSearchParams(window.location.search || '').get(name); }
    catch (_) { return null; }
  }

  /* ------------------------------------------------------------------ */
  /* API                                                                 */
  /* ------------------------------------------------------------------ */
  function ApiError(status, message) {
    var e = new Error(message || ('request failed (' + status + ')'));
    e.status = status;
    return e;
  }
  function api(path, opts) {
    opts = opts || {};
    var method = opts.method || 'GET';
    var headers = { 'Content-Type': 'application/json' };
    if (method !== 'GET' && CFG.csrf) headers['X-CSRF-Token'] = CFG.csrf;
    var init = { method: method, headers: headers, credentials: 'same-origin' };
    if (opts.body !== undefined && opts.body !== null) init.body = JSON.stringify(opts.body);
    return fetch('/api/v1/finance/' + path.replace(/^\//, ''), init).then(function (resp) {
      return resp.text().then(function (text) {
        var data = {};
        try { data = text ? JSON.parse(text) : {}; } catch (_) { data = {}; }
        if (resp.status < 200 || resp.status >= 300) {
          throw ApiError(resp.status, (data && data.error) || ('request failed (' + resp.status + ')'));
        }
        return data;
      });
    });
  }
  function apiUsers() {
    // E1 core endpoint (platform_admin only): full user list for the
    // access-grants picker. Not a finance endpoint.
    return fetch('/api/v1/users', { credentials: 'same-origin' }).then(function (resp) {
      return resp.text().then(function (text) {
        var data = {};
        try { data = text ? JSON.parse(text) : {}; } catch (_) { data = {}; }
        if (resp.status < 200 || resp.status >= 300) {
          throw ApiError(resp.status, (data && data.error) || ('request failed (' + resp.status + ')'));
        }
        return data;
      });
    });
  }

  /* ------------------------------------------------------------------ */
  /* Toast / modal / shared rendering                                    */
  /* ------------------------------------------------------------------ */
  var toastTimer = null;
  function toast(msg, isError) {
    var t = $('#fin-toast');
    if (!t) return;
    t.textContent = msg;
    t.className = 'fin-toast show' + (isError ? ' error' : '');
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.className = 'fin-toast'; }, 4000);
  }
  function showDenied(container, detail) {
    var host = container || $('#fin-content') || document.body;
    host.innerHTML =
      '<div class="fin-denied"><h2>You don\u2019t have access to Finance</h2>' +
      '<p>' + esc(detail || 'Your account has no Finance role. Ask a platform admin to grant you access.') + '</p>' +
      '<a class="fin-btn" href="/">Back to Enterprise One</a></div>';
  }
  function showError(container, err) {
    var host = container || $('#fin-content') || document.body;
    host.innerHTML = '<div class="fin-error">' + esc(err && err.message ? err.message : 'Something went wrong.') + '</div>';
  }
  function emptyState(text) {
    return '<p class="fin-empty">' + esc(text) + '</p>';
  }
  function statusBadge(inv) {
    var s = (inv && inv.derived_status) || (inv && inv.status) || '';
    var label = s === 'partially_paid' ? 'Partially paid' :
      s === 'overdue' ? 'Overdue' :
      s ? s.charAt(0).toUpperCase() + s.slice(1) : '—';
    return '<span class="fin-badge ' + esc(s) + '">' + esc(label) + '</span>';
  }
  function expenseBadge(status) {
    var label = status === 'recorded' ? 'Unpaid' : (status ? status.charAt(0).toUpperCase() + status.slice(1) : '—');
    return '<span class="fin-badge ' + esc(status || '') + '">' + esc(label) + '</span>';
  }
  function writeGuard() {
    if (!CAN_WRITE) { toast('Your Finance role is read-only.', true); return false; }
    return true;
  }

  function openModal(title, bodyHtml, submitLabel, onSubmit) {
    closeModal();
    var root = document.createElement('div');
    root.id = 'fin-modal-root';
    root.innerHTML =
      '<div class="fin-modal-backdrop" id="fin-modal-backdrop">' +
      '<div class="fin-modal" role="dialog" aria-modal="true">' +
      '<h2>' + esc(title) + '</h2>' +
      '<form class="fin-form" id="fin-modal-form" novalidate>' +
      '<div class="fin-form-error" id="fin-modal-error"></div>' +
      bodyHtml +
      '<div class="fin-modal-actions">' +
      '<button type="button" class="fin-btn ghost" id="fin-modal-cancel">Cancel</button>' +
      '<button type="submit" class="fin-btn primary" id="fin-modal-submit">' + esc(submitLabel || 'Save') + '</button>' +
      '</div></form></div></div>';
    document.body.appendChild(root);
    $('#fin-modal-cancel', root).addEventListener('click', closeModal);
    $('#fin-modal-backdrop', root).addEventListener('click', function (ev) {
      if (ev.target && ev.target.id === 'fin-modal-backdrop') closeModal();
    });
    $('#fin-modal-form', root).addEventListener('submit', function (ev) {
      ev.preventDefault();
      var errBox = $('#fin-modal-error', root);
      var btn = $('#fin-modal-submit', root);
      if (errBox) errBox.textContent = '';
      if (btn) btn.disabled = true;
      var done = function (errMsg) {
        if (btn) btn.disabled = false;
        if (errMsg) { if (errBox) errBox.textContent = errMsg; return; }
        closeModal();
      };
      try {
        var r = onSubmit(new FormData(ev.target), done);
        if (r && typeof r.then === 'function') {
          r.then(function () { done(null); }).catch(function (e) { done(e && e.message ? e.message : 'Save failed.'); });
        }
      } catch (e) { done(e && e.message ? e.message : 'Save failed.'); }
    });
    var first = $('input, select, textarea', root);
    if (first) { try { first.focus(); } catch (_) {} }
  }
  function closeModal() {
    var root = $('#fin-modal-root');
    if (root && root.parentNode) root.parentNode.removeChild(root);
  }
  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape') closeModal();
  });

  /* T3-001 (sweep v2, HB-010 pattern): styled in-app confirm modal.
   * Returns a Promise<boolean> — Esc / backdrop / Cancel resolve false,
   * the Confirm button resolves true. The old native window.confirm()
   * blocked the renderer (a CDP probe hung 8+ minutes on it) and looked
   * nothing like the app. All call sites now .then() on the promise. */
  function confirmDlg(msg) {
    return new Promise(function (resolve) {
      closeModal();
      var root = document.createElement('div');
      root.id = 'fin-confirm-root';
      root.innerHTML =
        '<div class="fin-modal-backdrop" id="fin-confirm-backdrop">' +
        '<div class="fin-modal" role="dialog" aria-modal="true">' +
        '<h2>Please confirm</h2><p>' + esc(msg) + '</p>' +
        '<div class="fin-modal-actions">' +
        '<button type="button" class="fin-btn ghost" id="fin-confirm-cancel">Cancel</button>' +
        '<button type="button" class="fin-btn primary" id="fin-confirm-ok">Confirm</button>' +
        '</div></div></div>';
      document.body.appendChild(root);
      var done = function (v) {
        try { document.removeEventListener('keydown', onKey, true); } catch (_) {}
        if (root.parentNode) root.parentNode.removeChild(root);
        resolve(v);
      };
      var onKey = function (ev) { if (ev.key === 'Escape') { ev.stopPropagation(); done(false); } };
      document.addEventListener('keydown', onKey, true);
      $('#fin-confirm-cancel', root).addEventListener('click', function () { done(false); });
      $('#fin-confirm-ok', root).addEventListener('click', function () { done(true); });
      $('#fin-confirm-backdrop', root).addEventListener('click', function (ev) {
        if (ev.target && ev.target.id === 'fin-confirm-backdrop') done(false);
      });
      var ok = $('#fin-confirm-ok', root);
      if (ok) ok.focus();
    });
  }

  /* ------------------------------------------------------------------ */
  /* Chrome: nav active state, role badge, admin-only links              */
  /* ------------------------------------------------------------------ */
  function initChrome() {
    $$('#fin-nav a[data-nav]').forEach(function (a) {
      if (a.getAttribute('data-nav') === SLUG) a.classList.add('active');
      if (a.hasAttribute('data-admin-only') && !IS_ADMIN) a.style.display = 'none';
    });
    var badge = $('#fin-role-badge');
    if (badge) badge.textContent = ROLE_LABEL;
    var u = $('#fin-user');
    if (u) {
      var name = USER.display_name || USER.email || '';
      u.textContent = name ? name + ' · ' + ROLE_LABEL : ROLE_LABEL;
    }
    if (READ_ONLY) {
      var note = $('#fin-readonly-note');
      if (note) note.hidden = false;
    }
  }

  /* ------------------------------------------------------------------ */
  /* Lookups (shared maps)                                               */
  /* ------------------------------------------------------------------ */
  function loadMaps() {
    return Promise.all([
      api('customers').catch(function () { return { customers: [] }; }),
      api('vendors').catch(function () { return { vendors: [] }; }),
      api('accounts').catch(function () { return { accounts: [] }; }),
      api('invoices').catch(function () { return { invoices: [] }; }),
      api('expenses').catch(function () { return { expenses: [] }; })
    ]).then(function (res) {
      var maps = { customers: {}, vendors: {}, accounts: {}, invoices: {}, expenses: {} };
      (res[0].customers || []).forEach(function (c) { maps.customers[c.id] = c; });
      (res[1].vendors || []).forEach(function (v) { maps.vendors[v.id] = v; });
      (res[2].accounts || []).forEach(function (a) { maps.accounts[a.id] = a; });
      (res[3].invoices || []).forEach(function (i) { maps.invoices[i.id] = i; });
      (res[4].expenses || []).forEach(function (e) { maps.expenses[e.id] = e; });
      maps.customerList = res[0].customers || [];
      maps.vendorList = res[1].vendors || [];
      maps.accountList = res[2].accounts || [];
      return maps;
    });
  }
  function customerName(maps, id) {
    if (!id) return '—';
    var c = maps.customers[id];
    return c ? c.name : '—';
  }
  function vendorName(maps, id) {
    if (!id) return '—';
    var v = maps.vendors[id];
    return v ? v.name : '—';
  }
  function accountName(maps, id) {
    if (!id) return '—';
    var a = maps.accounts[id];
    return a ? a.name : '—';
  }
  function methodLabel(m) {
    return { cash: 'Cash', bank_transfer: 'Bank transfer', upi: 'UPI', card: 'Card', cheque: 'Cheque' }[m] || m || '—';
  }
  function methodOptions(selected) {
    return ['cash', 'bank_transfer', 'upi', 'card', 'cheque'].map(function (m) {
      return '<option value="' + m + '"' + (m === selected ? ' selected' : '') + '>' + methodLabel(m) + '</option>';
    }).join('');
  }
  function accountOptions(maps, selected) {
    var opts = (maps.accountList || []).filter(function (a) { return a.is_active !== 0; }).map(function (a) {
      return '<option value="' + esc(a.id) + '"' + (a.id === selected ? ' selected' : '') + '>' + esc(a.name) + ' (' + esc(a.kind) + ')</option>';
    }).join('');
    return opts || '<option value="" disabled>No accounts yet — add one first</option>';
  }

  /* ------------------------------------------------------------------ */
  /* Dashboard                                                           */
  /* ------------------------------------------------------------------ */
  function renderDashboard() {
    var host = $('#fin-content');
    host.innerHTML = '<p class="fin-loading">Loading dashboard…</p>';
    return api('dashboard').then(function (d) {
      /* HB-015 (human sweep 2026-11-16): the Finance dashboard never
       * named the company. It now shows the live company_name setting
       * (the same source the Settings screen shows). */
      try {
        var co = document.getElementById('fin-company');
        if (co && d.company) co.textContent = d.company;
      } catch (_) {}
      return loadMaps().then(function (maps) {
        var payroll = d.latest_payroll || {};
        var invRows = (d.recent_invoices || []).map(function (inv) {
          return '<tr class="fin-rowlink" data-inv="' + esc(inv.id) + '">' +
            '<td><a href="/finance/invoices?id=' + esc(inv.id) + '">' + esc(inv.number) + '</a></td>' +
            '<td>' + esc(customerName(maps, inv.customer_id)) + '</td>' +
            '<td>' + fmtDate(inv.issue_date) + '</td>' +
            '<td class="num">' + money(inv.total) + '</td>' +
            '<td class="num">' + money(inv.balance) + '</td>' +
            '<td>' + statusBadge(inv) + '</td></tr>';
        }).join('');
        var expRows = (d.recent_expenses || []).map(function (e) {
          return '<tr><td>' + fmtDate(e.expense_date) + '</td>' +
            '<td>' + esc(e.description) + '</td>' +
            '<td>' + esc(e.category) + '</td>' +
            '<td>' + esc(vendorName(maps, e.vendor_id)) + '</td>' +
            '<td class="num">' + money(e.amount) + '</td>' +
            '<td>' + expenseBadge(e.status) + '</td></tr>';
        }).join('');
        host.innerHTML =
          '<div class="fin-grid cols4">' +
          statCard('Cash on hand', money(d.cash), 'Sum of active account balances') +
          statCard('Receivables', money(d.receivables), 'Issued invoices still unpaid') +
          statCard('Payables', money(d.payables), 'Recorded expenses still unpaid') +
          statCard('Overdue invoices', String(d.overdue_invoices || 0), money(d.overdue_amount) + ' overdue') +
          statCard('Income this month', money(d.income_mtd), esc(d.month || '')) +
          statCard('Expenses this month', money(d.expense_mtd), esc(d.month || '')) +
          statCard('Latest payroll', payroll.month ? money(payroll.gross_total) : money(0),
            payroll.month ? ('Final run ' + esc(payroll.month) + ' · ' + (payroll.payslip_count || 0) + ' payslips · read-only') : 'No final payroll run yet') +
          statCard('Net this month', money((d.income_mtd || 0) - (d.expense_mtd || 0)), 'Income minus expenses (excl. payroll)') +
          '</div>' +
          '<div class="fin-section"><div class="fin-card"><h2>Recent invoices</h2>' +
          ((d.recent_invoices || []).length ? tableWrap(
            '<table class="fin-table"><thead><tr><th>Invoice</th><th>Customer</th><th>Issued</th><th class="num">Total</th><th class="num">Balance</th><th>Status</th></tr></thead><tbody>' + invRows + '</tbody></table>') :
            emptyState('No invoices yet. Create your first invoice from the Invoices screen.')) +
          '<p><a href="/finance/invoices">View all invoices →</a></p></div></div>' +
          '<div class="fin-section"><div class="fin-card"><h2>Recent expenses</h2>' +
          ((d.recent_expenses || []).length ? tableWrap(
            '<table class="fin-table"><thead><tr><th>Date</th><th>Description</th><th>Category</th><th>Vendor</th><th class="num">Amount</th><th>Status</th></tr></thead><tbody>' + expRows + '</tbody></table>') :
            emptyState('No expenses yet. Record your first expense from the Expenses screen.')) +
          '<p><a href="/finance/expenses">View all expenses →</a></p></div></div>' +
          '<p class="small muted">Payroll figures come from HRMS final runs and are read-only here — Finance never changes payroll.</p>';
        $$('tr[data-inv]', host).forEach(function (tr) {
          tr.addEventListener('click', function (ev) {
            if (ev.target && ev.target.tagName === 'A') return;
            window.location.href = '/finance/invoices?id=' + encodeURIComponent(tr.getAttribute('data-inv'));
          });
        });
      });
    }).catch(function (err) {
      if (err && err.status === 403) showDenied(host);
      else showError(host, err);
    });
  }
  function statCard(label, value, sub) {
    return '<div class="fin-card fin-stat"><span>' + esc(label) + '</span><b>' + esc(value) + '</b>' +
      (sub ? '<span class="fin-stat-sub">' + sub + '</span>' : '') + '</div>';
  }
  function tableWrap(html) { return '<div class="fin-table-wrap">' + html + '</div>'; }

  /* ------------------------------------------------------------------ */
  /* Invoices (list + detail)                                            */
  /* ------------------------------------------------------------------ */
  var INVOICE_STATUSES = [
    ['all', 'All statuses'], ['draft', 'Draft'], ['sent', 'Sent'],
    ['paid', 'Paid'], ['partially_paid', 'Partially paid'],
    ['overdue', 'Overdue'], ['void', 'Void']
  ];

  function invoiceFormHtml(maps, inv) {
    var items = (inv && inv.items && inv.items.length) ? inv.items :
      [{ description: '', qty: 1, rate: 0 }];
    var itemRows = items.map(function (it) {
      return '<tr class="fin-item-row">' +
        '<td><input name="item_desc" value="' + esc(it.description) + '" placeholder="Description" required></td>' +
        '<td><input name="item_qty" type="number" min="0.01" step="0.01" value="' + esc(it.qty) + '" required></td>' +
        '<td><input name="item_rate" type="number" min="0" step="0.01" value="' + esc(it.rate) + '" required></td>' +
        '<td class="num fin-item-amount">' + money((it.qty || 0) * (it.rate || 0)) + '</td>' +
        '<td><button type="button" class="fin-link-btn danger fin-item-remove">Remove</button></td></tr>';
    }).join('');
    var custOpts = '<option value="">(No customer)</option>' + (maps.customerList || []).map(function (c) {
      return '<option value="' + esc(c.id) + '"' + (inv && inv.customer_id === c.id ? ' selected' : '') + '>' + esc(c.name) + '</option>';
    }).join('');
    return '' +
      '<label><span>Customer</span><select name="customer_id">' + custOpts + '</select>' +
      ((maps.customerList || []).length ? '' : '<span class="small muted">No customers yet — <a href="/finance/customers">add one first</a>, or leave blank.</span>') + '</label>' +
      '<div class="fin-form-row">' +
      '<label><span>Issue date</span><input name="issue_date" type="date" value="' + esc(inv ? inv.issue_date : todayISO()) + '" required></label>' +
      '<label><span>Due date</span><input name="due_date" type="date" value="' + esc(inv ? inv.due_date : plusDaysISO(todayISO(), 30)) + '" required></label>' +
      '</div>' +
      '<label><span>Line items</span></label>' +
      '<div class="fin-table-wrap"><table class="fin-items-table"><thead><tr><th>Description</th><th style="width:90px">Qty</th><th style="width:120px">Rate (₹)</th><th class="num" style="width:120px">Amount</th><th></th></tr></thead>' +
      '<tbody id="fin-items-body">' + itemRows + '</tbody></table></div>' +
      '<p><button type="button" class="fin-btn small" id="fin-item-add">+ Add line item</button></p>' +
      '<div class="fin-form-row">' +
      '<label><span>Tax (₹)</span><input name="tax" type="number" min="0" step="0.01" value="' + esc(inv ? inv.tax : 0) + '"></label>' +
      '<label><span>Notes</span><input name="notes" value="' + esc(inv ? (inv.notes || '') : '') + '" placeholder="Optional notes"></label>' +
      '</div>' +
      '<div class="fin-totals">' +
      '<div class="fin-total-row"><span>Subtotal</span><span id="fin-subtotal">' + money(inv ? inv.subtotal : 0) + '</span></div>' +
      '<div class="fin-total-row"><span>Tax</span><span id="fin-tax-view">' + money(inv ? inv.tax : 0) + '</span></div>' +
      '<div class="fin-total-row grand"><span>Total</span><span id="fin-total">' + money(inv ? inv.total : 0) + '</span></div>' +
      '</div>';
  }
  function wireInvoiceItems() {
    var body = $('#fin-items-body');
    if (!body) return;
    var form = $('#fin-modal-form');
    function recompute() {
      var sub = 0;
      $$('.fin-item-row', body).forEach(function (row) {
        var q = parseFloat($('input[name="item_qty"]', row).value) || 0;
        var r = parseFloat($('input[name="item_rate"]', row).value) || 0;
        var amt = Math.round(q * r * 100) / 100;
        sub += amt;
        var cell = $('.fin-item-amount', row);
        if (cell) cell.textContent = money(amt);
      });
      var tax = parseFloat($('input[name="tax"]', form).value) || 0;
      var st = $('#fin-subtotal'); if (st) st.textContent = money(sub);
      var tv = $('#fin-tax-view'); if (tv) tv.textContent = money(tax);
      var tt = $('#fin-total'); if (tt) tt.textContent = money(sub + tax);
    }
    body.addEventListener('input', recompute);
    body.addEventListener('click', function (ev) {
      if (ev.target && ev.target.classList.contains('fin-item-remove')) {
        var rows = $$('.fin-item-row', body);
        if (rows.length <= 1) { toast('An invoice needs at least one line item.', true); return; }
        var row = ev.target.closest('tr');
        if (row) row.parentNode.removeChild(row);
        recompute();
      }
    });
    var addBtn = $('#fin-item-add');
    if (addBtn) addBtn.addEventListener('click', function () {
      var tr = document.createElement('tr');
      tr.className = 'fin-item-row';
      tr.innerHTML = '<td><input name="item_desc" placeholder="Description" required></td>' +
        '<td><input name="item_qty" type="number" min="0.01" step="0.01" value="1" required></td>' +
        '<td><input name="item_rate" type="number" min="0" step="0.01" value="0" required></td>' +
        '<td class="num fin-item-amount">' + money(0) + '</td>' +
        '<td><button type="button" class="fin-link-btn danger fin-item-remove">Remove</button></td>';
      body.appendChild(tr);
      recompute();
    });
    var taxInput = $('input[name="tax"]', form);
    if (taxInput) taxInput.addEventListener('input', recompute);
  }
  function collectInvoiceItems(form) {
    var items = [];
    $$('.fin-item-row').forEach(function (row) {
      var desc = ($('input[name="item_desc"]', row).value || '').trim();
      var qty = parseFloat($('input[name="item_qty"]', row).value);
      var rate = parseFloat($('input[name="item_rate"]', row).value);
      if (!desc) throw new Error('Every line item needs a description.');
      if (!(qty > 0)) throw new Error('Line item quantities must be positive.');
      if (!(rate >= 0)) throw new Error('Line item rates must not be negative.');
      items.push({ description: desc, qty: qty, rate: rate });
    });
    if (!items.length) throw new Error('An invoice needs at least one line item.');
    return items;
  }
  function openInvoiceForm(maps, inv, onDone) {
    openModal(inv ? 'Edit invoice ' + inv.number : 'New invoice', invoiceFormHtml(maps, inv),
      inv ? 'Save changes' : 'Create invoice', function (fd) {
        var items;
        try { items = collectInvoiceItems($('#fin-modal-form')); } catch (e) { return Promise.reject(e); }
        var payload = {
          customer_id: fd.get('customer_id') || null,
          issue_date: fd.get('issue_date'),
          due_date: fd.get('due_date'),
          tax: parseFloat(fd.get('tax')) || 0,
          notes: (fd.get('notes') || '').trim(),
          items: items
        };
        var req = inv
          ? api('invoices/' + inv.id, { method: 'PUT', body: payload })
          : api('invoices', { method: 'POST', body: payload });
        return req.then(function (res) {
          toast(inv ? 'Invoice updated.' : ('Invoice created: ' + (res.number || '')));
          if (onDone) onDone(res);
        });
      });
    wireInvoiceItems();
  }

  function renderInvoices() {
    var host = $('#fin-content');
    var id = queryParam('id');
    if (id) { renderInvoiceDetail(host, id); return; }
    var status = queryParam('status') || 'all';
    host.innerHTML = '<p class="fin-loading">Loading invoices…</p>';
    Promise.all([api('invoices' + (status !== 'all' ? '?status=' + encodeURIComponent(status) : '')), loadMaps()])
      .then(function (res) {
        var list = res[0].invoices || [];
        var maps = res[1];
        var filterOpts = INVOICE_STATUSES.map(function (s) {
          return '<option value="' + s[0] + '"' + (s[0] === status ? ' selected' : '') + '>' + esc(s[1]) + '</option>';
        }).join('');
        var rows = list.map(function (inv) {
          return '<tr class="fin-rowlink" data-inv="' + esc(inv.id) + '">' +
            '<td><a href="/finance/invoices?id=' + esc(inv.id) + '">' + esc(inv.number) + '</a></td>' +
            '<td>' + esc(customerName(maps, inv.customer_id)) + '</td>' +
            '<td>' + fmtDate(inv.issue_date) + '</td>' +
            '<td>' + fmtDate(inv.due_date) + '</td>' +
            '<td class="num">' + money(inv.total) + '</td>' +
            '<td class="num">' + money(inv.paid_total) + '</td>' +
            '<td class="num">' + money(inv.balance) + '</td>' +
            '<td>' + statusBadge(inv) + '</td></tr>';
        }).join('');
        host.innerHTML =
          '<div class="fin-toolbar"><label class="small muted">Status <select id="fin-inv-filter">' + filterOpts + '</select></label>' +
          (CAN_WRITE ? '<button class="fin-btn primary" id="fin-inv-new">+ New invoice</button>' : '') +
          '</div>' +
          (list.length ? tableWrap(
            '<table class="fin-table"><thead><tr><th>Invoice</th><th>Customer</th><th>Issued</th><th>Due</th><th class="num">Total</th><th class="num">Paid</th><th class="num">Balance</th><th>Status</th></tr></thead><tbody>' + rows + '</tbody></table>') :
            emptyState('No invoices yet. ' + (CAN_WRITE ? 'Create your first invoice — invoice numbers are generated automatically.' : 'Nothing has been invoiced yet.')));
        $('#fin-inv-filter').addEventListener('change', function (ev) {
          var v = ev.target.value;
          window.location.href = '/finance/invoices' + (v === 'all' ? '' : '?status=' + encodeURIComponent(v));
        });
        $$('tr[data-inv]', host).forEach(function (tr) {
          tr.addEventListener('click', function (ev) {
            if (ev.target && ev.target.tagName === 'A') return;
            window.location.href = '/finance/invoices?id=' + encodeURIComponent(tr.getAttribute('data-inv'));
          });
        });
        var nb = $('#fin-inv-new');
        if (nb) nb.addEventListener('click', function () {
          if (!writeGuard()) return;
          openInvoiceForm(maps, null, function () { renderInvoices(); });
        });
      }).catch(function (err) {
        if (err && err.status === 403) showDenied(host);
        else showError(host, err);
      });
  }

  function renderInvoiceDetail(host, id) {
    host.innerHTML = '<p class="fin-loading">Loading invoice…</p>';
    Promise.all([api('invoices/' + encodeURIComponent(id)), api('payments?invoice_id=' + encodeURIComponent(id)), loadMaps()])
      .then(function (res) {
        var inv = res[0].invoice;
        var payments = res[1].payments || [];
        var maps = res[2];
        var canEdit = CAN_WRITE && (inv.status === 'draft' || inv.status === 'sent');
        var canSend = CAN_WRITE && inv.status === 'draft';
        var canVoid = CAN_WRITE && inv.status !== 'void' && (inv.paid_total || 0) <= 0;
        var canPay = CAN_WRITE && (inv.status === 'sent' || inv.status === 'partially_paid') && inv.balance > 0;
        var canDelete = IS_ADMIN && (inv.paid_total || 0) <= 0;
        /* T3-003 (sweep v2): a paid (or partially-paid) invoice has no
         * Edit/Void/Delete — the server 400s all three while payments
         * exist — so the detail used to end in a dead end with zero
         * buttons and no explanation. Say so, and point at the way out:
         * deleting the payments below reverses them and returns the
         * invoice to Sent, where those actions are available again. */
        var invNote = '';
        if ((inv.paid_total || 0) > 0 && !canEdit && !canVoid && !canDelete) {
          invNote = '<p style="margin:8px 0 0;font-size:13px;color:#6b7280;max-width:640px;">This invoice has payments recorded, so it can\u2019t be edited, voided or deleted while payments remain. Delete its payments below (each deletion reverses the payment) and the invoice returns to Sent, where those actions are available again.</p>';
        }
        var itemRows = (inv.items || []).map(function (it) {
          return '<tr><td>' + esc(it.description) + '</td><td class="num">' + num2(it.qty) + '</td><td class="num">' + money(it.rate) + '</td><td class="num">' + money(it.amount) + '</td></tr>';
        }).join('');
        var payRows = payments.map(function (p) {
          return '<tr><td>' + fmtDate(p.pay_date) + '</td><td>' + esc(methodLabel(p.method)) + '</td>' +
            '<td>' + esc(accountName(maps, p.account_id)) + '</td>' +
            '<td>' + esc(p.reference || '—') + '</td><td class="num">' + money(p.amount) + '</td></tr>';
        }).join('');
        host.innerHTML =
          '<p><a href="/finance/invoices">← All invoices</a></p>' +
          '<div class="fin-card"><div class="fin-page-head"><div><h1 style="font-size:20px">Invoice ' + esc(inv.number) + '</h1>' +
          '<p>' + statusBadge(inv) + ' &nbsp;Customer: ' + esc(customerName(maps, inv.customer_id)) +
          ' &nbsp;Issued ' + fmtDate(inv.issue_date) + ' · Due ' + fmtDate(inv.due_date) + '</p></div>' +
          '<div class="fin-actions">' +
          (canEdit ? '<button class="fin-btn" id="fin-inv-edit">Edit</button>' : '') +
          (canSend ? '<button class="fin-btn primary" id="fin-inv-send">Send</button>' : '') +
          (canVoid ? '<button class="fin-btn" id="fin-inv-void">Void</button>' : '') +
          (canPay ? '<button class="fin-btn primary" id="fin-inv-pay">Record payment</button>' : '') +
          (canDelete ? '<button class="fin-btn danger" id="fin-inv-delete">Delete</button>' : '') +
          '</div>' + invNote + '</div>' +
          '<dl class="fin-kv"><dt>Subtotal</dt><dd class="num">' + money(inv.subtotal) + '</dd>' +
          '<dt>Tax</dt><dd class="num">' + money(inv.tax) + '</dd>' +
          '<dt>Total</dt><dd class="num"><strong>' + money(inv.total) + '</strong></dd>' +
          '<dt>Paid</dt><dd class="num">' + money(inv.paid_total) + '</dd>' +
          '<dt>Balance</dt><dd class="num"><strong>' + money(inv.balance) + '</strong></dd>' +
          (inv.notes ? '<dt>Notes</dt><dd>' + esc(inv.notes) + '</dd>' : '') +
          '</dl></div>' +
          '<div class="fin-section"><div class="fin-card"><h2>Line items</h2>' +
          ((inv.items || []).length ? tableWrap(
            '<table class="fin-table"><thead><tr><th>Description</th><th class="num">Qty</th><th class="num">Rate</th><th class="num">Amount</th></tr></thead><tbody>' + itemRows + '</tbody></table>') :
            emptyState('This invoice has no line items.')) + '</div></div>' +
          '<div class="fin-section"><div class="fin-card"><h2>Payments</h2>' +
          (payments.length ? tableWrap(
            '<table class="fin-table"><thead><tr><th>Date</th><th>Method</th><th>Account</th><th>Reference</th><th class="num">Amount</th></tr></thead><tbody>' + payRows + '</tbody></table>') :
            emptyState('No payments recorded against this invoice yet.')) + '</div></div>';
        function reload() { renderInvoiceDetail(host, id); }
        var eb = $('#fin-inv-edit');
        if (eb) eb.addEventListener('click', function () {
          if (!writeGuard()) return;
          openInvoiceForm(maps, inv, reload);
        });
        var sb = $('#fin-inv-send');
        if (sb) sb.addEventListener('click', function () {
          if (!writeGuard()) return;
          api('invoices/' + inv.id + '/send', { method: 'POST', body: {} })
            .then(function () { toast('Invoice sent.'); reload(); })
            .catch(function (e) { toast(e.message, true); });
        });
        var vb = $('#fin-inv-void');
        if (vb) vb.addEventListener('click', function () {
          if (!writeGuard()) return;
          confirmDlg('Void invoice ' + inv.number + '? A void invoice no longer counts as income.').then(function (ok) {
            if (!ok) return;
            api('invoices/' + inv.id + '/void', { method: 'POST', body: {} })
              .then(function () { toast('Invoice voided.'); reload(); })
              .catch(function (e) { toast(e.message, true); });
          });
        });
        var pb = $('#fin-inv-pay');
        if (pb) pb.addEventListener('click', function () {
          if (!writeGuard()) return;
          openPaymentForm(maps, { kind: 'invoice_payment', invoice_id: inv.id, amount: inv.balance }, reload);
        });
        var db = $('#fin-inv-delete');
        if (db) db.addEventListener('click', function () {
          confirmDlg('Delete invoice ' + inv.number + '? This cannot be undone.').then(function (ok) {
            if (!ok) return;
            api('invoices/' + inv.id, { method: 'DELETE' })
              .then(function () { toast('Invoice deleted.'); window.location.href = '/finance/invoices'; })
              .catch(function (e) { toast(e.message, true); });
          });
        });
      }).catch(function (err) {
        if (err && err.status === 403) showDenied(host);
        else if (err && err.status === 404) host.innerHTML = '<div class="fin-error">Invoice not found.</div><p><a href="/finance/invoices">← All invoices</a></p>';
        else showError(host, err);
      });
  }

  /* ------------------------------------------------------------------ */
  /* Payments (shared record-payment form)                               */
  /* ------------------------------------------------------------------ */
  function openPaymentForm(maps, preset, onDone) {
    var isInvoice = preset.kind === 'invoice_payment';
    var fixed = !isInvoice; // v1: vendor payments pay the expense in full
    var title = isInvoice ? 'Record invoice payment' : 'Pay expense in full';
    var body =
      '<label><span>Account</span><select name="account_id">' + accountOptions(maps, preset.account_id) + '</select></label>' +
      '<div class="fin-form-row">' +
      '<label><span>Amount (₹)</span><input name="amount" type="number" min="0.01" step="0.01" value="' + esc(preset.amount) + '"' + (fixed ? ' readonly' : '') + ' required>' +
      (fixed ? '<span class="small muted">Vendor payments pay the expense in full (v1 rule).</span>' : '') + '</label>' +
      '<label><span>Payment date</span><input name="pay_date" type="date" value="' + todayISO() + '" required></label>' +
      '</div>' +
      '<div class="fin-form-row">' +
      '<label><span>Method</span><select name="method">' + methodOptions('bank_transfer') + '</select></label>' +
      '<label><span>Reference</span><input name="reference" placeholder="Optional reference"></label>' +
      '</div>';
    openModal(title, body, 'Record payment', function (fd) {
      var payload = {
        kind: preset.kind,
        account_id: fd.get('account_id'),
        amount: parseFloat(fd.get('amount')),
        pay_date: fd.get('pay_date'),
        method: fd.get('method'),
        reference: (fd.get('reference') || '').trim()
      };
      if (isInvoice) payload.invoice_id = preset.invoice_id;
      else payload.expense_id = preset.expense_id;
      if (!payload.account_id) return Promise.reject(new Error('Choose an account.'));
      if (!(payload.amount > 0)) return Promise.reject(new Error('Amount must be positive.'));
      return api('payments', { method: 'POST', body: payload }).then(function () {
        toast('Payment recorded.');
        if (onDone) onDone();
      });
    });
  }

  /* ------------------------------------------------------------------ */
  /* Expenses                                                            */
  /* ------------------------------------------------------------------ */
  var EXPENSE_CATEGORIES = ['airline', 'hotel', 'transport', 'office', 'meals', 'software', 'travel', 'other'];
  function expenseFormHtml(maps, exp) {
    var vOpts = '<option value="">(No vendor)</option>' + (maps.vendorList || []).map(function (v) {
      return '<option value="' + esc(v.id) + '"' + (exp && exp.vendor_id === v.id ? ' selected' : '') + '>' + esc(v.name) + '</option>';
    }).join('');
    var catOpts = EXPENSE_CATEGORIES.map(function (c) {
      return '<option value="' + c + '"' + (exp && exp.category === c ? ' selected' : '') + '>' + esc(c) + '</option>';
    }).join('');
    // An expense recorded with a category outside the fixed list keeps
    // its value when edited (the API accepts any category string).
    if (exp && exp.category && EXPENSE_CATEGORIES.indexOf(exp.category) < 0) {
      catOpts = '<option value="' + esc(exp.category) + '" selected>' + esc(exp.category) + '</option>' + catOpts;
    }
    var aOpts = '<option value="">(No account)</option>' + (maps.accountList || []).filter(function (a) { return a.is_active !== 0; }).map(function (a) {
      return '<option value="' + esc(a.id) + '"' + (exp && exp.account_id === a.id ? ' selected' : '') + '>' + esc(a.name) + '</option>';
    }).join('');
    return '' +
      '<div class="fin-form-row">' +
      '<label><span>Date</span><input name="expense_date" type="date" value="' + esc(exp ? exp.expense_date : todayISO()) + '" required></label>' +
      '<label><span>Category</span><select name="category">' + catOpts + '</select></label>' +
      '</div>' +
      '<label><span>Description</span><input name="description" value="' + esc(exp ? exp.description : '') + '" placeholder="What was this expense for?" required></label>' +
      '<div class="fin-form-row">' +
      '<label><span>Amount (₹)</span><input name="amount" type="number" min="0.01" step="0.01" value="' + esc(exp ? exp.amount : '') + '" required></label>' +
      '<label><span>Vendor</span><select name="vendor_id">' + vOpts + '</select></label>' +
      '</div>' +
      '<div class="fin-form-row">' +
      '<label><span>Account</span><select name="account_id">' + aOpts + '</select></label>' +
      '<label><span>Receipt ref</span><input name="receipt_ref" value="' + esc(exp ? (exp.receipt_ref || '') : '') + '" placeholder="Optional receipt reference"></label>' +
      '</div>';
  }
  function openExpenseForm(maps, exp, onDone) {
    openModal(exp ? 'Edit expense' : 'New expense', expenseFormHtml(maps, exp),
      exp ? 'Save changes' : 'Record expense', function (fd) {
        var payload = {
          expense_date: fd.get('expense_date'),
          category: fd.get('category'),
          description: (fd.get('description') || '').trim(),
          amount: parseFloat(fd.get('amount')),
          vendor_id: fd.get('vendor_id') || null,
          account_id: fd.get('account_id') || null,
          receipt_ref: (fd.get('receipt_ref') || '').trim()
        };
        if (!payload.description) return Promise.reject(new Error('Description is required.'));
        if (!(payload.amount > 0)) return Promise.reject(new Error('Amount must be positive.'));
        var req = exp
          ? api('expenses/' + exp.id, { method: 'PUT', body: payload })
          : api('expenses', { method: 'POST', body: payload });
        return req.then(function () {
          toast(exp ? 'Expense updated.' : 'Expense recorded.');
          if (onDone) onDone();
        });
      });
  }
  function renderExpenses() {
    var host = $('#fin-content');
    var status = queryParam('status') || 'all';
    host.innerHTML = '<p class="fin-loading">Loading expenses…</p>';
    Promise.all([api('expenses' + (status !== 'all' ? '?status=' + encodeURIComponent(status) : '')), loadMaps()])
      .then(function (res) {
        var list = res[0].expenses || [];
        var maps = res[1];
        var rows = list.map(function (e) {
          var canEdit = CAN_WRITE && e.status === 'recorded';
          var canPay = CAN_WRITE && e.status === 'recorded';
          // CB-020 (human sweep 2026-11-16): deletes are finance-admin
          // only server-side; the button follows the same gate.
          var canDelete = IS_ADMIN && e.status === 'recorded';
          return '<tr><td>' + fmtDate(e.expense_date) + '</td>' +
            '<td>' + esc(e.description) + '</td>' +
            '<td>' + esc(e.category) + '</td>' +
            '<td>' + esc(vendorName(maps, e.vendor_id)) + '</td>' +
            '<td>' + esc(accountName(maps, e.account_id)) + '</td>' +
            '<td>' + esc(e.receipt_ref || '—') + '</td>' +
            '<td class="num">' + money(e.amount) + '</td>' +
            '<td>' + expenseBadge(e.status) + '</td>' +
            '<td class="nowrap">' +
            (canPay ? '<button class="fin-link-btn" data-pay="' + esc(e.id) + '">Pay in full</button> ' : '') +
            (canEdit ? '<button class="fin-link-btn" data-edit="' + esc(e.id) + '">Edit</button> ' : '') +
            (canDelete ? '<button class="fin-link-btn danger" data-del="' + esc(e.id) + '">Delete</button>' : '') +
            '</td></tr>';
        }).join('');
        host.innerHTML =
          '<div class="fin-toolbar"><label class="small muted">Status <select id="fin-exp-filter">' +
          [['all', 'All'], ['recorded', 'Unpaid'], ['paid', 'Paid']].map(function (s) {
            return '<option value="' + s[0] + '"' + (s[0] === status ? ' selected' : '') + '>' + esc(s[1]) + '</option>';
          }).join('') + '</select></label>' +
          (CAN_WRITE ? '<button class="fin-btn primary" id="fin-exp-new">+ New expense</button>' : '') +
          '<span class="small muted">Vendor payments pay an expense in full (v1 rule).</span></div>' +
          (list.length ? tableWrap(
            '<table class="fin-table"><thead><tr><th>Date</th><th>Description</th><th>Category</th><th>Vendor</th><th>Account</th><th>Receipt</th><th class="num">Amount</th><th>Status</th><th></th></tr></thead><tbody>' + rows + '</tbody></table>') :
            emptyState('No expenses yet. ' + (CAN_WRITE ? 'Record your first expense.' : 'Nothing has been recorded yet.')));
        $('#fin-exp-filter').addEventListener('change', function (ev) {
          var v = ev.target.value;
          window.location.href = '/finance/expenses' + (v === 'all' ? '' : '?status=' + encodeURIComponent(v));
        });
        var nb = $('#fin-exp-new');
        if (nb) nb.addEventListener('click', function () {
          if (!writeGuard()) return;
          openExpenseForm(maps, null, renderExpenses);
        });
        var byId = {};
        list.forEach(function (e) { byId[e.id] = e; });
        $$('[data-pay]', host).forEach(function (b) {
          b.addEventListener('click', function () {
            if (!writeGuard()) return;
            var e = byId[b.getAttribute('data-pay')];
            openPaymentForm(maps, { kind: 'vendor_payment', expense_id: e.id, amount: e.amount, account_id: e.account_id }, renderExpenses);
          });
        });
        $$('[data-edit]', host).forEach(function (b) {
          b.addEventListener('click', function () {
            if (!writeGuard()) return;
            openExpenseForm(maps, byId[b.getAttribute('data-edit')], renderExpenses);
          });
        });
        $$('[data-del]', host).forEach(function (b) {
          b.addEventListener('click', function () {
            var e = byId[b.getAttribute('data-del')];
            confirmDlg('Delete expense "' + e.description + '"?').then(function (ok) {
              if (!ok) return;
              api('expenses/' + e.id, { method: 'DELETE' })
                .then(function () { toast('Expense deleted.'); renderExpenses(); })
                .catch(function (err) { toast(err.message, true); });
            });
          });
        });
      }).catch(function (err) {
        if (err && err.status === 403) showDenied(host);
        else showError(host, err);
      });
  }

  /* ------------------------------------------------------------------ */
  /* Payments list                                                       */
  /* ------------------------------------------------------------------ */
  function renderPayments() {
    var host = $('#fin-content');
    var kind = queryParam('kind') || 'all';
    host.innerHTML = '<p class="fin-loading">Loading payments…</p>';
    Promise.all([api('payments' + (kind !== 'all' ? '?kind=' + encodeURIComponent(kind) : '')), loadMaps()])
      .then(function (res) {
        var list = res[0].payments || [];
        var maps = res[1];
        var rows = list.map(function (p) {
          var against = p.kind === 'invoice_payment'
            ? (maps.invoices[p.invoice_id] ? maps.invoices[p.invoice_id].number : '—')
            : (maps.expenses[p.expense_id] ? maps.expenses[p.expense_id].description : '—');
          return '<tr><td>' + fmtDate(p.pay_date) + '</td>' +
            '<td>' + esc(p.kind === 'invoice_payment' ? 'Invoice payment' : 'Vendor payment') + '</td>' +
            '<td>' + esc(against) + '</td>' +
            '<td>' + esc(accountName(maps, p.account_id)) + '</td>' +
            '<td>' + esc(methodLabel(p.method)) + '</td>' +
            '<td>' + esc(p.reference || '—') + '</td>' +
            '<td class="num">' + money(p.amount) + '</td>' +
            '<td>' + (IS_ADMIN ? '<button class="fin-link-btn danger" data-del="' + esc(p.id) + '">Delete</button>' : '') + '</td></tr>';
        }).join('');
        host.innerHTML =
          '<div class="fin-toolbar"><label class="small muted">Type <select id="fin-pay-filter">' +
          [['all', 'All payments'], ['invoice_payment', 'Invoice payments'], ['vendor_payment', 'Vendor payments']].map(function (s) {
            return '<option value="' + s[0] + '"' + (s[0] === kind ? ' selected' : '') + '>' + esc(s[1]) + '</option>';
          }).join('') + '</select></label>' +
          '<span class="small muted">Payments are recorded from an invoice or an expense. Deleting a payment reverses it (finance admin only).</span></div>' +
          (list.length ? tableWrap(
            '<table class="fin-table"><thead><tr><th>Date</th><th>Type</th><th>Against</th><th>Account</th><th>Method</th><th>Reference</th><th class="num">Amount</th><th></th></tr></thead><tbody>' + rows + '</tbody></table>') :
            emptyState('No payments yet. Record a payment from an invoice or pay an expense in full.'));
        $('#fin-pay-filter').addEventListener('change', function (ev) {
          var v = ev.target.value;
          window.location.href = '/finance/payments' + (v === 'all' ? '' : '?kind=' + encodeURIComponent(v));
        });
        $$('[data-del]', host).forEach(function (b) {
          b.addEventListener('click', function () {
            confirmDlg('Delete this payment? Its effect on the invoice / expense is reversed.').then(function (ok) {
              if (!ok) return;
              api('payments/' + b.getAttribute('data-del'), { method: 'DELETE' })
                .then(function () { toast('Payment deleted.'); renderPayments(); })
                .catch(function (err) { toast(err.message, true); });
            });
          });
        });
      }).catch(function (err) {
        if (err && err.status === 403) showDenied(host);
        else showError(host, err);
      });
  }

  /* ------------------------------------------------------------------ */
  /* Accounts                                                            */
  /* ------------------------------------------------------------------ */
  function accountFormHtml(acc) {
    return '' +
      '<label><span>Name</span><input name="name" value="' + esc(acc ? acc.name : '') + '" placeholder="e.g. HDFC Current Account" required></label>' +
      '<div class="fin-form-row">' +
      '<label><span>Type</span><select name="kind">' +
      ['bank', 'cash'].map(function (k) {
        return '<option value="' + k + '"' + (acc && acc.kind === k ? ' selected' : '') + '>' + esc(k === 'bank' ? 'Bank' : 'Cash') + '</option>';
      }).join('') + '</select></label>' +
      '<label><span>Opening balance (₹)</span><input name="opening_balance" type="number" min="0" step="0.01" value="' + esc(acc ? acc.opening_balance : 0) + '"></label>' +
      '</div>' +
      '<div class="fin-form-row">' +
      '<label><span>Currency</span><input name="currency" value="' + esc(acc ? (acc.currency || 'INR') : 'INR') + '" maxlength="10"></label>' +
      (acc ? '<label><span>Status</span><select name="is_active"><option value="1"' + (acc.is_active !== 0 ? ' selected' : '') + '>Active</option><option value="0"' + (acc.is_active === 0 ? ' selected' : '') + '>Inactive</option></select></label>' : '') +
      '</div>' +
      '<p class="small muted">Balance = opening balance + money in − money out, computed live from payments. It is never stored.</p>';
  }
  function renderAccounts() {
    var host = $('#fin-content');
    host.innerHTML = '<p class="fin-loading">Loading accounts…</p>';
    api('accounts').then(function (res) {
      var list = res.accounts || [];
      var rows = list.map(function (a) {
        return '<tr><td>' + esc(a.name) + '</td>' +
          '<td>' + esc(a.kind === 'bank' ? 'Bank' : 'Cash') + '</td>' +
          '<td>' + esc(a.currency || 'INR') + '</td>' +
          '<td class="num">' + money(a.opening_balance) + '</td>' +
          '<td class="num"><strong>' + money(a.balance) + '</strong></td>' +
          '<td>' + (a.is_active !== 0 ? 'Active' : 'Inactive') + '</td>' +
          '<td class="nowrap">' +
          (CAN_WRITE ? '<button class="fin-link-btn" data-edit="' + esc(a.id) + '">Edit</button> ' : '') +
          (IS_ADMIN ? '<button class="fin-link-btn danger" data-del="' + esc(a.id) + '">Delete</button>' : '') +
          '</td></tr>';
      }).join('');
      host.innerHTML =
        '<div class="fin-toolbar">' +
        (CAN_WRITE ? '<button class="fin-btn primary" id="fin-acc-new">+ New account</button>' : '') +
        '<span class="small muted">Balances are computed from the opening balance and payments — never stored.</span></div>' +
        (list.length ? tableWrap(
          '<table class="fin-table"><thead><tr><th>Name</th><th>Type</th><th>Currency</th><th class="num">Opening</th><th class="num">Balance</th><th>Status</th><th></th></tr></thead><tbody>' + rows + '</tbody></table>') :
          emptyState('No accounts yet. ' + (CAN_WRITE ? 'Add your first bank or cash account.' : 'No accounts have been set up yet.')));
      var byId = {};
      list.forEach(function (a) { byId[a.id] = a; });
      var nb = $('#fin-acc-new');
      if (nb) nb.addEventListener('click', function () {
        if (!writeGuard()) return;
        openModal('New account', accountFormHtml(null), 'Create account', function (fd) {
          var payload = {
            name: (fd.get('name') || '').trim(),
            kind: fd.get('kind'),
            opening_balance: parseFloat(fd.get('opening_balance')) || 0,
            currency: (fd.get('currency') || 'INR').trim() || 'INR'
          };
          if (!payload.name) return Promise.reject(new Error('Name is required.'));
          return api('accounts', { method: 'POST', body: payload }).then(function () {
            toast('Account created.'); renderAccounts();
          });
        });
      });
      $$('[data-edit]', host).forEach(function (b) {
        b.addEventListener('click', function () {
          if (!writeGuard()) return;
          var a = byId[b.getAttribute('data-edit')];
          openModal('Edit account', accountFormHtml(a), 'Save changes', function (fd) {
            var payload = {
              name: (fd.get('name') || '').trim(),
              kind: fd.get('kind'),
              opening_balance: parseFloat(fd.get('opening_balance')) || 0,
              currency: (fd.get('currency') || 'INR').trim() || 'INR',
              is_active: parseInt(fd.get('is_active'), 10)
            };
            if (!payload.name) return Promise.reject(new Error('Name is required.'));
            return api('accounts/' + a.id, { method: 'PUT', body: payload }).then(function () {
              toast('Account updated.'); renderAccounts();
            });
          });
        });
      });
      $$('[data-del]', host).forEach(function (b) {
        b.addEventListener('click', function () {
          var a = byId[b.getAttribute('data-del')];
          confirmDlg('Delete account "' + a.name + '"? Accounts with payments or expenses cannot be deleted.').then(function (ok) {
            if (!ok) return;
            api('accounts/' + a.id, { method: 'DELETE' })
              .then(function () { toast('Account deleted.'); renderAccounts(); })
              .catch(function (err) { toast(err.message, true); });
          });
        });
      });
    }).catch(function (err) {
      if (err && err.status === 403) showDenied(host);
      else showError(host, err);
    });
  }

  /* ------------------------------------------------------------------ */
  /* Customers / vendors (shared party form)                             */
  /* ------------------------------------------------------------------ */
  function partyFormHtml(party, isVendor) {
    var cats = ['airline', 'hotel', 'transport', 'office', 'other'];
    return '' +
      '<label><span>Name</span><input name="name" value="' + esc(party ? party.name : '') + '" required></label>' +
      (isVendor ? '<label><span>Category</span><select name="category">' +
        cats.map(function (c) {
          return '<option value="' + c + '"' + (party && party.category === c ? ' selected' : '') + '>' + esc(c) + '</option>';
        }).join('') + '</select></label>' : '') +
      '<div class="fin-form-row">' +
      '<label><span>Email</span><input name="email" type="email" value="' + esc(party ? (party.email || '') : '') + '"></label>' +
      '<label><span>Phone</span><input name="phone" value="' + esc(party ? (party.phone || '') : '') + '"></label>' +
      '</div>' +
      '<label><span>GSTIN</span><input name="gstin" value="' + esc(party ? (party.gstin || '') : '') + '" maxlength="20" placeholder="15-character GSTIN"></label>' +
      (isVendor ? '' : '<label><span>Address</span><textarea name="address" rows="2">' + esc(party ? (party.address || '') : '') + '</textarea></label>');
  }
  function openPartyForm(kind, party, onDone) {
    var isVendor = kind === 'vendors';
    var base = '/api/v1/finance/' + kind;
    openModal((party ? 'Edit ' : 'New ') + (isVendor ? 'vendor' : 'customer'),
      partyFormHtml(party, isVendor), party ? 'Save changes' : 'Create', function (fd) {
        var payload = {
          name: (fd.get('name') || '').trim(),
          email: (fd.get('email') || '').trim(),
          phone: (fd.get('phone') || '').trim(),
          gstin: (fd.get('gstin') || '').trim()
        };
        if (isVendor) payload.category = fd.get('category');
        else payload.address = (fd.get('address') || '').trim();
        if (!payload.name) return Promise.reject(new Error('Name is required.'));
        var req = party
          ? api(kind + '/' + party.id, { method: 'PUT', body: payload })
          : api(kind, { method: 'POST', body: payload });
        return req.then(function () {
          toast((isVendor ? 'Vendor ' : 'Customer ') + (party ? 'updated.' : 'created.'));
          if (onDone) onDone();
        });
      });
  }
  function renderParties(kind) {
    var host = $('#fin-content');
    var isVendor = kind === 'vendors';
    var label = isVendor ? 'vendor' : 'customer';
    var Label = isVendor ? 'Vendor' : 'Customer';
    host.innerHTML = '<p class="fin-loading">Loading ' + label + 's…</p>';
    api(kind).then(function (res) {
      var list = res[kind] || [];
      var rows = list.map(function (p) {
        return '<tr><td>' + esc(p.name) + '</td>' +
          (isVendor ? '<td>' + esc(p.category || '—') + '</td>' : '') +
          '<td>' + esc(p.email || '—') + '</td>' +
          '<td>' + esc(p.phone || '—') + '</td>' +
          '<td>' + esc(p.gstin || '—') + '</td>' +
          (isVendor ? '' : '<td>' + esc(p.address || '—') + '</td>') +
          '<td class="nowrap">' +
          (CAN_WRITE ? '<button class="fin-link-btn" data-edit="' + esc(p.id) + '">Edit</button> ' : '') +
          (IS_ADMIN ? '<button class="fin-link-btn danger" data-del="' + esc(p.id) + '">Delete</button>' : '') +
          '</td></tr>';
      }).join('');
      var head = '<tr><th>Name</th>' + (isVendor ? '<th>Category</th>' : '') +
        '<th>Email</th><th>Phone</th><th>GSTIN</th>' + (isVendor ? '' : '<th>Address</th>') + '<th></th></tr>';
      host.innerHTML =
        '<div class="fin-toolbar">' +
        (CAN_WRITE ? '<button class="fin-btn primary" id="fin-party-new">+ New ' + label + '</button>' : '') +
        '</div>' +
        (list.length ? tableWrap('<table class="fin-table"><thead>' + head + '</thead><tbody>' + rows + '</tbody></table>') :
          emptyState('No ' + label + 's yet. ' + (CAN_WRITE ? 'Add your first ' + label + '.' : 'Nothing has been added yet.')));
      var byId = {};
      list.forEach(function (p) { byId[p.id] = p; });
      var nb = $('#fin-party-new');
      if (nb) nb.addEventListener('click', function () {
        if (!writeGuard()) return;
        openPartyForm(kind, null, function () { renderParties(kind); });
      });
      $$('[data-edit]', host).forEach(function (b) {
        b.addEventListener('click', function () {
          if (!writeGuard()) return;
          openPartyForm(kind, byId[b.getAttribute('data-edit')], function () { renderParties(kind); });
        });
      });
      $$('[data-del]', host).forEach(function (b) {
        b.addEventListener('click', function () {
          var p = byId[b.getAttribute('data-del')];
          var guard = isVendor ? 'Vendors with expenses cannot be deleted.' : 'Customers with invoices cannot be deleted.';
          confirmDlg('Delete ' + label + ' "' + p.name + '"? ' + guard).then(function (ok) {
            if (!ok) return;
            api(kind + '/' + p.id, { method: 'DELETE' })
              .then(function () { toast(Label + ' deleted.'); renderParties(kind); })
              .catch(function (err) { toast(err.message, true); });
          });
        });
      });
    }).catch(function (err) {
      if (err && err.status === 403) showDenied(host);
      else showError(host, err);
    });
  }

  /* ------------------------------------------------------------------ */
  /* Reports (P&L / cash flow / outstanding)                             */
  /* ------------------------------------------------------------------ */
  var REPORT_TABS = [['pnl', 'Profit & Loss'], ['cashflow', 'Cash Flow'], ['outstanding', 'Outstanding']];
  function renderReports() {
    var host = $('#fin-content');
    var tab = queryParam('tab') || 'pnl';
    if (REPORT_TABS.map(function (t) { return t[0]; }).indexOf(tab) < 0) tab = 'pnl';
    var from = queryParam('from') || fyStartISO();
    var to = queryParam('to') || todayISO();
    var tabsHtml = '<div class="fin-tabs">' + REPORT_TABS.map(function (t) {
      return '<button data-tab="' + t[0] + '"' + (t[0] === tab ? ' class="on"' : '') + '>' + esc(t[1]) + '</button>';
    }).join('') + '</div>';
    var toolbar = (tab === 'outstanding' ? '' :
      '<div class="fin-toolbar"><label class="small muted">From <input type="date" id="fin-rep-from" value="' + esc(from) + '"></label>' +
      '<label class="small muted">To <input type="date" id="fin-rep-to" value="' + esc(to) + '"></label>' +
      '<button class="fin-btn" id="fin-rep-run">Run report</button></div>');
    host.innerHTML = tabsHtml + toolbar + '<div id="fin-rep-body"><p class="fin-loading">Loading report…</p></div>';
    $$('[data-tab]', host).forEach(function (b) {
      b.addEventListener('click', function () {
        var q = '?tab=' + b.getAttribute('data-tab');
        if (b.getAttribute('data-tab') !== 'outstanding') q += '&from=' + encodeURIComponent(from) + '&to=' + encodeURIComponent(to);
        window.location.href = '/finance/reports' + q;
      });
    });
    var runBtn = $('#fin-rep-run');
    if (runBtn) runBtn.addEventListener('click', function () {
      var f = $('#fin-rep-from').value, t = $('#fin-rep-to').value;
      window.location.href = '/finance/reports?tab=' + tab + '&from=' + encodeURIComponent(f) + '&to=' + encodeURIComponent(t);
    });
    var body = $('#fin-rep-body');
    if (tab === 'pnl') renderPnl(body, from, to);
    else if (tab === 'cashflow') renderCashflow(body, from, to);
    else renderOutstanding(body);
  }
  function renderPnl(body, from, to) {
    api('reports/pnl?from=' + encodeURIComponent(from) + '&to=' + encodeURIComponent(to)).then(function (r) {
      var runRows = (r.payroll_runs || []).map(function (run) {
        return '<tr><td>Payroll — ' + esc(run.month) + '</td><td class="num">' + (run.payslip_count || 0) + ' payslips</td><td class="num">' + money(run.gross_total) + '</td></tr>';
      }).join('');
      body.innerHTML =
        '<div class="fin-card"><h2>Profit &amp; Loss · ' + esc(r.from) + ' to ' + esc(r.to) + '</h2>' +
        tableWrap('<table class="fin-table"><tbody>' +
        '<tr><td>Income (invoices issued, excl. void)</td><td class="num">' + (r.income_count || 0) + ' invoices</td><td class="num">' + money(r.income) + '</td></tr>' +
        '<tr><td>Expenses</td><td class="num">' + (r.expense_count || 0) + ' expenses</td><td class="num">− ' + money(r.expenses) + '</td></tr>' +
        '<tr><td>Payroll (HRMS final runs, read-only)</td><td class="num">' + (r.payroll_runs || []).length + ' runs</td><td class="num">− ' + money(r.payroll) + '</td></tr>' +
        '</tbody><tfoot><tr><td>Net</td><td></td><td class="num">' + money(r.net) + '</td></tr></tfoot></table>') +
        '</div>' +
        ((r.payroll_runs || []).length ? '<div class="fin-section"><div class="fin-card"><h2>Payroll runs in period</h2>' +
          tableWrap('<table class="fin-table"><thead><tr><th>Run</th><th class="num">Payslips</th><th class="num">Gross</th></tr></thead><tbody>' + runRows + '</tbody></table>') + '</div></div>' :
          '<p class="small muted" style="margin-top:12px">No final payroll runs in this period. Payroll figures come from HRMS and are read-only here.</p>');
    }).catch(function (err) {
      if (err && err.status === 403) showDenied(body);
      else showError(body, err);
    });
  }
  function renderCashflow(body, from, to) {
    api('reports/cashflow?from=' + encodeURIComponent(from) + '&to=' + encodeURIComponent(to)).then(function (r) {
      var accRows = (r.by_account || []).map(function (c) {
        return '<tr><td>' + esc(c.account_name) + '</td><td class="num">' + money(c.inflow) + '</td><td class="num">' + money(c.outflow) + '</td><td class="num">' + money(c.net) + '</td></tr>';
      }).join('');
      var methodRows = Object.keys(r.by_method || {}).sort().map(function (m) {
        var v = r.by_method[m];
        return '<tr><td>' + esc(methodLabel(m)) + '</td><td class="num">' + money(v.inflow) + '</td><td class="num">' + money(v.outflow) + '</td><td class="num">' + money((v.inflow || 0) - (v.outflow || 0)) + '</td></tr>';
      }).join('');
      body.innerHTML =
        '<div class="fin-grid cols3">' +
        statCard('Money in', money(r.inflow), esc(r.from) + ' to ' + esc(r.to)) +
        statCard('Money out', money(r.outflow), esc(r.from) + ' to ' + esc(r.to)) +
        statCard('Net cash flow', money(r.net), 'In minus out') +
        '</div>' +
        '<div class="fin-section"><div class="fin-card"><h2>By account</h2>' +
        ((r.by_account || []).length ? tableWrap(
          '<table class="fin-table"><thead><tr><th>Account</th><th class="num">In</th><th class="num">Out</th><th class="num">Net</th></tr></thead><tbody>' + accRows + '</tbody></table>') :
          emptyState('No payments in this period.')) + '</div></div>' +
        '<div class="fin-section"><div class="fin-card"><h2>By method</h2>' +
        (methodRows ? tableWrap(
          '<table class="fin-table"><thead><tr><th>Method</th><th class="num">In</th><th class="num">Out</th><th class="num">Net</th></tr></thead><tbody>' + methodRows + '</tbody></table>') :
          emptyState('No payments in this period.')) + '</div></div>';
    }).catch(function (err) {
      if (err && err.status === 403) showDenied(body);
      else showError(body, err);
    });
  }
  function agingTable(title, buckets, total, listRows, isRecv) {
    var order = ['current', '0-30', '31-60', '61-90', '90+'];
    var rows = order.map(function (b) {
      var cell = buckets[b] || { count: 0, amount: 0 };
      return '<tr><td>' + (b === 'current' ? 'Not yet due' : b + ' days') + '</td><td class="num">' + (cell.count || 0) + '</td><td class="num">' + money(cell.amount) + '</td></tr>';
    }).join('');
    return '<div class="fin-card"><h2>' + esc(title) + ' — ' + money(total) + '</h2>' +
      tableWrap('<table class="fin-table"><thead><tr><th>Age</th><th class="num">Count</th><th class="num">Amount</th></tr></thead><tbody>' + rows + '</tbody></table>') +
      (listRows || '') + '</div>';
  }
  function renderOutstanding(body) {
    Promise.all([api('reports/outstanding'), loadMaps()]).then(function (res) {
      var r = res[0];
      var maps = res[1];
      var recv = r.receivables || { total: 0, buckets: {}, invoices: [] };
      var pay = r.payables || { total: 0, buckets: {}, expenses: [] };
      var recvRows = (recv.invoices || []).map(function (inv) {
        return '<tr><td><a href="/finance/invoices?id=' + esc(inv.id) + '">' + esc(inv.number) + '</a></td>' +
          '<td>' + esc(customerName(maps, inv.customer_id)) + '</td>' +
          '<td>' + fmtDate(inv.due_date) + '</td>' +
          '<td class="num">' + (inv.days_overdue > 0 ? inv.days_overdue + ' days overdue' : 'Not due') + '</td>' +
          '<td class="num">' + money(inv.balance) + '</td></tr>';
      }).join('');
      var payRows = (pay.expenses || []).map(function (e) {
        return '<tr><td>' + fmtDate(e.expense_date) + '</td>' +
          '<td>' + esc(e.description) + '</td>' +
          '<td>' + esc(vendorName(maps, e.vendor_id)) + '</td>' +
          '<td class="num">' + (e.age_days > 0 ? e.age_days + ' days' : 'Today') + '</td>' +
          '<td class="num">' + money(e.amount) + '</td></tr>';
      }).join('');
      body.innerHTML =
        '<div class="fin-grid cols2">' +
        agingTable('Receivables', recv.buckets, recv.total,
          (recv.invoices || []).length ? '<div style="margin-top:12px">' + tableWrap(
            '<table class="fin-table"><thead><tr><th>Invoice</th><th>Customer</th><th>Due</th><th class="num">Age</th><th class="num">Balance</th></tr></thead><tbody>' + recvRows + '</tbody></table>') + '</div>'
            : emptyState('No outstanding receivables.')) +
        agingTable('Payables', pay.buckets, pay.total,
          (pay.expenses || []).length ? '<div style="margin-top:12px">' + tableWrap(
            '<table class="fin-table"><thead><tr><th>Date</th><th>Expense</th><th>Vendor</th><th class="num">Age</th><th class="num">Amount</th></tr></thead><tbody>' + payRows + '</tbody></table>') + '</div>'
            : emptyState('No unpaid expenses.')) +
        '</div>';
    }).catch(function (err) {
      if (err && err.status === 403) showDenied(body);
      else showError(body, err);
    });
  }

  /* ------------------------------------------------------------------ */
  /* Settings (finance_admin only — page itself is admin-gated)          */
  /* ------------------------------------------------------------------ */
  function renderSettings() {
    var host = $('#fin-content');
    if (!IS_ADMIN) { showDenied(host, 'Settings are for finance admins only.'); return; }
    host.innerHTML = '<p class="fin-loading">Loading settings…</p>';
    api('settings').then(function (res) {
      var s = res.settings || {};
      var months = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
      var fyOpts = months.map(function (m, i) {
        return '<option value="' + (i + 1) + '"' + (String(i + 1) === String(s.fy_start_month) ? ' selected' : '') + '>' + m + '</option>';
      }).join('');
      host.innerHTML =
        '<div class="fin-card" style="max-width:640px"><form class="fin-form" id="fin-settings-form" novalidate>' +
        '<div class="fin-form-error" id="fin-settings-error"></div>' +
        '<label><span>Company name</span><input name="company_name" value="' + esc(s.company_name || '') + '" required></label>' +
        '<label><span>GSTIN</span><input name="gstin" value="' + esc(s.gstin || '') + '" maxlength="15" placeholder="15-character GSTIN (optional)"></label>' +
        '<div class="fin-form-row">' +
        '<label><span>Invoice prefix</span><input name="invoice_prefix" value="' + esc(s.invoice_prefix || 'INV') + '" maxlength="10" required></label>' +
        '<label><span>Base currency</span><input name="currency" value="' + esc(s.currency || 'INR') + '" maxlength="3" required></label>' +
        '</div>' +
        '<label><span>Financial year starts</span><select name="fy_start_month">' + fyOpts + '</select></label>' +
        '<p class="small muted">Invoice numbers are generated as <strong>prefix-year-sequence</strong> (e.g. INV-2026-0001). Changing the prefix only affects new invoices.</p>' +
        '<div class="fin-modal-actions"><button type="submit" class="fin-btn primary">Save settings</button></div>' +
        '</form></div>';
      $('#fin-settings-form').addEventListener('submit', function (ev) {
        ev.preventDefault();
        var fd = new FormData(ev.target);
        var errBox = $('#fin-settings-error');
        if (errBox) errBox.textContent = '';
        var payload = {
          company_name: (fd.get('company_name') || '').trim(),
          gstin: (fd.get('gstin') || '').trim(),
          invoice_prefix: (fd.get('invoice_prefix') || '').trim(),
          currency: (fd.get('currency') || '').trim(),
          fy_start_month: String(fd.get('fy_start_month'))
        };
        api('settings', { method: 'PUT', body: payload }).then(function () {
          toast('Settings saved.');
        }).catch(function (err) {
          if (errBox) errBox.textContent = err.message;
        });
      });
    }).catch(function (err) {
      if (err && err.status === 403) showDenied(host, 'Settings are for finance admins only.');
      else showError(host, err);
    });
  }

  /* ------------------------------------------------------------------ */
  /* Access grants (finance_admin only — page itself is admin-gated)     */
  /* ------------------------------------------------------------------ */
  function renderAccess() {
    var host = $('#fin-content');
    if (!IS_ADMIN) { showDenied(host, 'Access grants are for finance admins only.'); return; }
    host.innerHTML = '<p class="fin-loading">Loading access grants…</p>';
    Promise.all([api('access'), apiUsers()]).then(function (res) {
      var grants = res[0].access || [];
      var users = res[1].users || [];
      var byId = {};
      users.forEach(function (u) { byId[u.id] = u; });
      function userLabel(id) {
        var u = byId[id];
        if (!u) return esc(id);
        return esc((u.display_name || u.email) + ' (' + u.email + ', ' + u.role + ')');
      }
      var rows = grants.map(function (g) {
        return '<tr><td>' + userLabel(g.user_id) + '</td>' +
          '<td>' + esc(g.fin_role === 'finance_manager' ? 'Finance Manager' : 'Finance Viewer') + '</td>' +
          '<td>' + userLabel(g.granted_by) + '</td>' +
          '<td>' + fmtDate(g.created_at) + '</td>' +
          '<td><button class="fin-link-btn danger" data-revoke="' + esc(g.user_id) + '">Revoke</button></td></tr>';
      }).join('');
      var grantedIds = {};
      grants.forEach(function (g) { grantedIds[g.user_id] = true; });
      var userOpts = users.map(function (u) {
        return '<option value="' + esc(u.id) + '">' + esc((u.display_name || u.email) + ' (' + u.email + ', ' + u.role + ')') + (grantedIds[u.id] ? ' — already granted' : '') + '</option>';
      }).join('');
      host.innerHTML =
        '<div class="fin-card"><h2>Current grants</h2>' +
        (grants.length ? tableWrap(
          '<table class="fin-table"><thead><tr><th>User</th><th>Finance role</th><th>Granted by</th><th>Granted</th><th></th></tr></thead><tbody>' + rows + '</tbody></table>') :
          emptyState('No Finance access grants yet. Grant your accountant Finance Manager access below.')) +
        '</div>' +
        '<div class="fin-section"><div class="fin-card" style="max-width:640px"><h2>Grant access</h2>' +
        '<form class="fin-form" id="fin-grant-form" novalidate>' +
        '<div class="fin-form-error" id="fin-grant-error"></div>' +
        '<label><span>User</span><select name="user_id">' + userOpts + '</select></label>' +
        '<label><span>Finance role</span><select name="fin_role">' +
        '<option value="finance_manager">Finance Manager — full CRUD except deletes (no settings, no grants, no deletes)</option>' +
        '<option value="finance_viewer">Finance Viewer — read-only</option>' +
        '</select></label>' +
        '<p class="small muted">Platform admins already have full Finance access and auditors are read-only — neither needs a grant. Granting an existing user again updates their role.</p>' +
        '<div class="fin-modal-actions"><button type="submit" class="fin-btn primary">Grant access</button></div>' +
        '</form></div></div>';
      $('#fin-grant-form').addEventListener('submit', function (ev) {
        ev.preventDefault();
        var fd = new FormData(ev.target);
        var errBox = $('#fin-grant-error');
        if (errBox) errBox.textContent = '';
        api('access', { method: 'POST', body: { user_id: fd.get('user_id'), fin_role: fd.get('fin_role') } })
          .then(function () { toast('Access granted.'); renderAccess(); })
          .catch(function (err) { if (errBox) errBox.textContent = err.message; });
      });
      $$('[data-revoke]', host).forEach(function (b) {
        b.addEventListener('click', function () {
          var uid = b.getAttribute('data-revoke');
          var u = byId[uid];
          confirmDlg('Revoke Finance access for ' + (u ? (u.display_name || u.email) : uid) + '?').then(function (ok) {
            if (!ok) return;
            api('access/' + encodeURIComponent(uid), { method: 'DELETE' })
              .then(function () { toast('Access revoked.'); renderAccess(); })
              .catch(function (err) { toast(err.message, true); });
          });
        });
      });
    }).catch(function (err) {
      if (err && err.status === 403) showDenied(host, 'Access grants are for finance admins only.');
      else showError(host, err);
    });
  }

  /* ------------------------------------------------------------------ */
  /* Init                                                                */
  /* ------------------------------------------------------------------ */
  var SCREENS = {
    dashboard: renderDashboard,
    invoices: renderInvoices,
    expenses: renderExpenses,
    payments: renderPayments,
    accounts: renderAccounts,
    customers: function () { renderParties('customers'); },
    vendors: function () { renderParties('vendors'); },
    reports: renderReports,
    settings: renderSettings,
    access: renderAccess
  };
  function init() {
    try { initChrome(); } catch (_) {}
    var host = $('#fin-content');
    if (!CFG.csrf && !CFG.user) {
      // No injected config (e.g. file opened directly): say so honestly.
      if (host) host.innerHTML = '<div class="fin-error">This screen must be opened from Enterprise One (sign in first).</div>';
      return;
    }
    var fn = SCREENS[SLUG];
    if (fn) { try { fn(); } catch (e) { if (host) showError(host, e); } }
    else if (host) { host.innerHTML = '<div class="fin-error">Unknown Finance screen.</div>'; }
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
