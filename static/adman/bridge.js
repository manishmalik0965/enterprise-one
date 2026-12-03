/* AD MANAGER BRIDGE — wires the static AD Manager screens to the real
 * E1 AD Manager APIs (/api/v1/adman/*).
 *
 * UI (v2, 2026-11-17): the screens use the HRMS dashboard design
 * system — the same fixed sidebar, header (search, theme toggle, Quick
 * Action, bell, profile chip), KPI cards, tables, badges and buttons
 * as the HRMS Employees list, on the HRMS stylesheets
 * (/hrms-light.css / /hrms-dark.css). Light is the default theme; the
 * theme boot script in each screen shell picks ?theme= or the saved
 * "eo-theme" preference before paint, and the header toggle flips it.
 * Dark keeps the exact same layout.
 *
 * Served by the E1 server only, after it injects (serve time only):
 *   <script>window.__ADMAN__ = {user, csrf, slug}</script>
 * This file reads window.__ADMAN__ and nothing else for identity/auth.
 * API base: /api/v1/adman/ (cookie session auth; writes send
 * X-CSRF-Token, the same header the E1 SPA uses). GETs need no CSRF.
 * No localStorage is used for auth (or at all — localStorage holds
 * only the "eo-theme" preference). No user data, tokens, or CSRF
 * values are ever logged to the console.
 *
 * Access: platform_admin ONLY (the server 403s everyone else, and this
 * bridge renders an honest access-denied state on a 403).
 *
 * REAL VALUES ONLY: every list shows live AD data (or, when live LDAP
 * is unreachable, the labelled ad_directory snapshot — the source
 * badge on each screen says which). No sample/demo rows anywhere.
 * Passwords: a generated password is shown ONCE in the result box
 * after a create/reset and is never stored anywhere.
 *
 * Confirm-before-delete: every delete goes through window.confirm()
 * showing the full DN and the consequence; the server also refuses
 * protected objects (built-ins, svc-*, the DC object, the default
 * GPOs, the four real employees) with a 400.
 *
 * Blocked operations: computer rename and force-change-at-next-logon
 * are blocked by the svc-e1 delegation (measured 2026-11-17 — see
 * the Dashboard permissions matrix). Group / OU / GPO creation were
 * unblocked the same evening, when Manish granted svc-e1 Full
 * Control at the domain root (verified live with disposable
 * fixtures, 0 residue). The buttons call the real endpoints; the
 * server returns the real AD error (INSUFF_ACCESS_RIGHTS) with
 * ad_blocked=true, and this bridge renders it as a "blocked by AD
 * permissions" notice instead of a generic failure.
 *
 * Group Policy settings editor (v3, 2026-11-17): the GPO screen
 * lists GPOs with version and link status and opens a per-GPO
 * editor (Computer / User tabs, searchable Administrative Templates
 * tree, wallpaper, managed bookmarks, browser lockdown, proxy and a
 * SYSVOL files panel). All writes go through the real settings /
 * files APIs and are verified by the server re-reading SYSVOL.
 */
(function () {
  'use strict';

  /* ------------------------------------------------------------------ */
  /* Config / identity                                                   */
  /* ------------------------------------------------------------------ */
  var CFG = {};
  try { CFG = window.__ADMAN__ || {}; } catch (_) { CFG = {}; }
  var SLUG = CFG.slug || (function () {
    try {
      var m = (window.location.pathname || '').match(/\/adman\/([^\/\?#]+)/);
      return m ? decodeURIComponent(m[1]) : 'dashboard';
    } catch (_) { return 'dashboard'; }
  })();
  var USER = CFG.user || {};
  var CSRF = CFG.csrf || '';

  /* ------------------------------------------------------------------ */
  /* Small helpers                                                       */
  /* ------------------------------------------------------------------ */
  function $(sel, root) { try { return (root || document).querySelector(sel); } catch (_) { return null; } }
  function $$(sel, root) {
    try { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
    catch (_) { return []; }
  }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>\"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function toast(msg, isErr) {
    var t = $('#adm-toast');
    if (!t) return;
    t.textContent = msg;
    t.className = 'adm-toast show' + (isErr ? ' err' : '');
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { t.className = 'adm-toast'; }, 7000);
  }
  function showError(msg) {
    var c = $('#adm-content');
    if (c) c.innerHTML = '<div class="adm-notice err">' + esc(msg) + '</div>';
  }
  /* HRMS-style status badge. "Unknown" is a neutral grey badge — the
   * value is honest (the directory genuinely has no value), never red. */
  function badge(text, kind) {
    var cls = 'adm-badge-off';
    if (kind === 'ok') cls = 'adm-badge-ok';
    else if (kind === 'warn') cls = 'adm-badge-warn';
    else if (kind === 'err') cls = 'adm-badge-err';
    else if (kind === 'info') cls = 'adm-badge-info';
    return '<span class="adm-badge ' + cls + '">' + esc(text) + '</span>';
  }
  function sourceBadge(source, note) {
    var live = source === 'live-ldap';
    var html = badge(live ? 'Live LDAP' : 'Snapshot fallback', live ? 'ok' : 'warn');
    if (note) html += ' <span class="muted small">' + esc(note) + '</span>';
    return html;
  }
  function setTierSource(source) {
    var el = $('#adm-tier-src');
    if (!el) return;
    el.textContent = source === 'live-ldap' ? 'Live LDAP' : 'Snapshot';
  }
  function pillFor(cond, yes, no) {
    return cond ? badge(yes, 'ok')
                : badge(no, 'off');
  }
  function initialsOf(name) {
    var parts = String(name || '').trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return '?';
    var a = parts[0].charAt(0);
    var b = parts.length > 1 ? parts[parts.length - 1].charAt(0) : '';
    return (a + b).toUpperCase();
  }
  function avatarHtml(name) {
    return '<span class="adm-avatar">' + esc(initialsOf(name)) + '</span>';
  }

  /* ------------------------------------------------------------------ */
  /* Theme (HRMS pattern: ?theme= wins, else saved "eo-theme", else      */
  /* light). The boot script in each shell already applied the theme     */
  /* before paint; this keeps the toggle in sync.                        */
  /* ------------------------------------------------------------------ */
  function currentTheme() {
    try {
      var q = new URLSearchParams(window.location.search).get('theme');
      if (q === 'light' || q === 'dark') return q;
      var t = window.localStorage.getItem('eo-theme');
      if (t === 'light' || t === 'dark') return t;
    } catch (_) {}
    return 'light';
  }
  function applyTheme(t) {
    if (t !== 'light' && t !== 'dark') t = 'light';
    try { document.documentElement.className = t; } catch (_) {}
    var l = $('#adm-theme-css');
    if (l) l.href = t === 'dark' ? '/hrms-dark.css' : '/hrms-light.css';
    try { window.localStorage.setItem('eo-theme', t); } catch (_) {}
  }

  /* ------------------------------------------------------------------ */
  /* Chrome (sidebar + header)                                           */
  /* ------------------------------------------------------------------ */
  function chrome() {
    /* BROWSER-PROOF FIX (2026-11-17): apply the theme once at startup.
     * The shell boot script swaps the theme stylesheet before paint, but
     * until the boot-order fix it ran before the <link> existed, so a
     * fresh dark load kept the LIGHT stylesheet (html.dark + light
     * tokens: white cards/sidebar, dark text on the dark page
     * background). The toggle alone cannot be the only swap path — a
     * reload, a fresh navigation, or a cached old shell must land on
     * the right stylesheet too. Harmless when the boot already ran
     * (same theme, same href). */
    applyTheme(currentTheme());
    var name = USER.display_name || USER.email || '';
    var av = $('#adm-avatar');
    if (av) av.textContent = initialsOf(name);
    var un = $('#adm-user-name');
    if (un) un.textContent = name || '—';
    var ur = $('#adm-user-role');
    if (ur) ur.textContent = 'Platform Admin';
    /* Theme toggle. */
    var tt = $('#adm-theme-toggle');
    if (tt) tt.addEventListener('click', function () {
      applyTheme(currentTheme() === 'dark' ? 'light' : 'dark');
    });
    /* Quick Action menu. */
    var qa = $('#adm-quick-action');
    var qm = $('#adm-quick-menu');
    if (qa && qm) {
      qa.addEventListener('click', function (e) {
        e.stopPropagation();
        qm.classList.toggle('hidden');
      });
      document.addEventListener('click', function (e) {
        if (!qm.classList.contains('hidden') && !qm.contains(e.target)) qm.classList.add('hidden');
      });
      document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') qm.classList.add('hidden');
      });
    }
    /* Mobile sidebar. */
    var sb = $('#adm-sidebar');
    var bd = $('#adm-mobile-backdrop');
    var open = $('#adm-sidebar-open');
    var close = $('#adm-sidebar-close');
    function showSb(show) {
      if (!sb) return;
      if (show) {
        sb.classList.remove('-translate-x-full');
        if (bd) bd.classList.remove('hidden');
      } else {
        sb.classList.add('-translate-x-full');
        if (bd) bd.classList.add('hidden');
      }
    }
    if (open) open.addEventListener('click', function () { showSb(true); });
    if (close) close.addEventListener('click', function () { showSb(false); });
    if (bd) bd.addEventListener('click', function () { showSb(false); });
    /* Header search filters the rows of the current list, client-side. */
    var gs = $('#adm-global-search');
    if (gs) gs.addEventListener('input', function () { filterRows(gs.value); });
  }
  /* Filter visible table rows in #adm-content by text; updates the
   * "Showing X of Y" counts. The header search is a filter, not a
   * server query — the full list is already on the page. */
  function filterRows(q) {
    q = String(q || '').trim().toLowerCase();
    var total = 0, shown = 0;
    $$('#adm-content tbody tr').forEach(function (tr) {
      total++;
      var hit = !q || tr.textContent.toLowerCase().indexOf(q) !== -1;
      tr.style.display = hit ? '' : 'none';
      if (hit) shown++;
    });
    $$('[data-adm-count]').forEach(function (el) {
      var t = parseInt(el.getAttribute('data-adm-count'), 10);
      if (!isNaN(t)) el.textContent = 'Showing ' + shown + ' of ' + t;
    });
  }
  /* Page-action button in the header row (e.g. "Add user" scrolls to
   * the create form on the current screen). */
  function setPageAction(label, targetId) {
    var wrap = $('#adm-page-actions');
    if (!wrap) return;
    wrap.innerHTML = '<button class="flex items-center gap-space-xs px-space-md py-2 bg-primary text-on-primary hover:bg-primary-container rounded-lg font-label-md text-label-md shadow-md transition-all active:scale-[0.985]" type="button" id="adm-page-action-btn"><span class="material-symbols-outlined text-[18px]">add</span><span>' + esc(label) + '</span></button>';
    var b = $('#adm-page-action-btn');
    if (b) b.addEventListener('click', function () {
      var el = targetId ? $(targetId) : null;
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        var inp = el.querySelector('input, select');
        if (inp) { try { inp.focus(); } catch (_) {} }
      }
    });
  }

  /* ------------------------------------------------------------------ */
  /* API                                                                 */
  /* ------------------------------------------------------------------ */
  function api(method, path, body) {
    var opts = { method: method, credentials: 'same-origin',
                 headers: { 'Content-Type': 'application/json' } };
    if (method !== 'GET' && CSRF) opts.headers['X-CSRF-Token'] = CSRF;
    if (body !== undefined && body !== null) opts.body = JSON.stringify(body);
    return fetch('/api/v1/adman' + path, opts).then(function (r) {
      return r.json().catch(function () { return { error: 'bad response' }; })
        .then(function (d) { return { status: r.status, ok: r.ok, data: d }; });
    });
  }
  /* Multipart POST (GPO file upload): FormData sets its own
   * Content-Type (with boundary), so only the CSRF header is sent. */
  function apiUpload(path, formData) {
    var headers = {};
    if (CSRF) headers['X-CSRF-Token'] = CSRF;
    return fetch('/api/v1/adman' + path, {
      method: 'POST', credentials: 'same-origin', headers: headers, body: formData
    }).then(function (r) {
      return r.json().catch(function () { return { error: 'bad response' }; })
        .then(function (d) { return { status: r.status, ok: r.ok, data: d }; });
    });
  }
  function apiErr(res) {
    var d = res.data || {};
    return d.error || ('request failed (HTTP ' + res.status + ')');
  }
  /* Render an API failure honestly: AD permission refusals get the
   * "blocked" wording, everything else the raw error text. */
  function renderFailure(res, what) {
    var d = res.data || {};
    var msg = what + ' failed: ' + apiErr(res);
    if (d.ad_blocked) {
      msg = what + ' is BLOCKED by AD permissions: ' + apiErr(res) +
        ' — svc-e1 lacks the delegation for this operation. ' +
        'Manish can grant it on the DC; nothing in E1 can work around it.';
    }
    toast(msg, true);
    return msg;
  }
  /* A mutation result box: shows ok / error plus a once-only generated
   * password when the server returned one. */
  function resultBox(res, what) {
    var d = res.data || {};
    if (!res.ok || d.ok === false) return '<div class="adm-notice err">' + esc(renderFailure(res, what)) + '</div>';
    var html = '<div class="adm-notice ok">' + esc(what + ' — done.') +
      (d.dn ? ' <span class="mono">' + esc(d.dn) + '</span>' : '') +
      (d.note ? '<br>' + esc(d.note) : '') +
      (d.force_change_error ? '<br>Force-change error: ' + esc(d.force_change_error) : '') +
      (d.never_expires_error ? '<br>Never-expires error: ' + esc(d.never_expires_error) : '') +
      (d.never_expires_applied ? '<br>Password never expires: applied.' : '') +
      '</div>';
    if (d.password) {
      html += '<div class="adm-notice"><strong>Generated password (shown once only — record it now, it is not stored):</strong> ' +
        '<span class="mono">' + esc(d.password) + '</span><br><span class="small">' +
        esc(d.password_note || '') + '</span></div>';
    }
    return html;
  }
  function confirmDelete(kind, dn) {
    return window.confirm('Delete this ' + kind + ' from Active Directory?\n\n' + dn +
      '\n\nThis cannot be undone. The object is deleted from the DC, not just hidden here.');
  }

  /* ------------------------------------------------------------------ */
  /* Shared list helpers (HRMS directory look)                           */
  /* ------------------------------------------------------------------ */
  /* Card wrapper for a list: title + source badge on the left, count on
   * the right, table below. */
  function listCard(title, sourceHtml, countText, innerHtml) {
    return '<div class="bg-surface-container-lowest rounded-2xl shadow-sm p-space-md md:p-space-lg">' +
      '<div class="adm-list-head"><h2>' + esc(title) + ' ' + (sourceHtml || '') + '</h2>' +
      '<span class="adm-count" data-adm-count="' + countText + '">Showing ' + countText + ' of ' + countText + '</span></div>' +
      innerHtml + '</div>';
  }
  function tableHtml(heads, rowsHtml) {
    return '<div class="adm-table-wrap"><table class="adm-table"><thead><tr>' +
      heads.map(function (h) { return '<th>' + esc(h) + '</th>'; }).join('') +
      '</tr></thead><tbody>' + rowsHtml + '</tbody></table></div>';
  }
  function loadList(kind, render) {
    var c = $('#adm-content');
    api('GET', '/directory?type=' + encodeURIComponent(kind)).then(function (res) {
      if (!res.ok) { showError('Could not load ' + kind + ': ' + apiErr(res)); return; }
      render(res.data.entries || [], res.data.source, res.data.note, c);
    }).catch(function (e) { showError('Could not load ' + kind + ': ' + e.message); });
  }
  function ouOptions(ous, selected) {
    var opts = (ous || []).map(function (o) {
      return '<option value="' + esc(o.dn) + '"' + (o.dn === selected ? ' selected' : '') + '>' + esc(o.dn) + '</option>';
    }).join('');
    return opts;
  }
  function bindForm(formId, fn) {
    var f = $(formId);
    if (!f) return;
    f.addEventListener('submit', function (e) {
      e.preventDefault();
      var btn = f.querySelector('button[type="submit"]');
      if (btn) btn.disabled = true;
      Promise.resolve().then(fn).catch(function (err) { toast(String(err && err.message || err), true); })
        .then(function () { if (btn) btn.disabled = false; });
    });
  }
  function formVal(form, name) {
    var el = form.querySelector('[name="' + name + '"]');
    return el ? el.value : '';
  }
  function cardHtml(title, sub, innerHtml) {
    return '<div class="bg-surface-container-lowest rounded-2xl shadow-sm p-space-md md:p-space-lg">' +
      '<h2 class="font-headline-sm text-headline-sm text-on-surface" style="margin:0 0 4px">' + esc(title) + '</h2>' +
      (sub ? '<p class="font-body-sm text-body-sm text-on-surface-variant" style="margin:0 0 12px">' + esc(sub) + '</p>' : '') +
      innerHtml + '</div>';
  }

  /* ------------------------------------------------------------------ */
  /* Dashboard                                                           */
  /* ------------------------------------------------------------------ */
  function renderDashboard() {
    var c = $('#adm-content');
    /* T1-002 (sweep v2): the counts arrive from live LDAP, so the page
     * shows what it is waiting on instead of a bare "Loading…". */
    c.innerHTML = '<p class="adm-loading">Contacting the directory — counting users, groups, OUs, computers and policies…</p>';
    api('GET', '/status').then(function (res) {
      if (!res.ok) {
        if (res.status === 403) { showError('AD Manager is platform admin only.'); return; }
        showError('Could not load AD status: ' + apiErr(res)); return;
      }
      var d = res.data;
      var counts = d.counts || {};
      var sources = d.sources || {};
      var vpn = d.vpn || {};
      setTierSource(sources.users);
      var html = '';
      html += '<div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-space-md" style="margin-bottom:16px">';
      html += kpi('AD status', esc(d.ad_status || '—'), esc(d.ad_detail || ''), 'dns');
      html += kpi('Users', counts.users != null ? counts.users : '—', srcNote(sources.users), 'group');
      html += kpi('Groups', counts.groups != null ? counts.groups : '—', srcNote(sources.groups), 'groups');
      html += kpi('OUs', counts.ous != null ? counts.ous : '—', srcNote(sources.ous), 'account_tree');
      html += kpi('Computers', counts.computers != null ? counts.computers : '—', srcNote(sources.computers), 'computer');
      html += kpi('Group Policies', counts.gpos != null ? counts.gpos : '—', srcNote(sources.gpos), 'policy');
      html += '</div>';
      html += cardHtml('Connection', '', '<p style="margin:0"><strong>Directory:</strong> ' + esc((d.config && d.config.host) || '—') +
        ' &nbsp; <strong>Domain:</strong> ' + esc((d.config && d.config.domain) || '—') +
        ' &nbsp; <strong>Base DN:</strong> <span class="mono">' + esc((d.config && d.config.base_dn) || '—') + '</span>' +
        ' &nbsp; <strong>Bind account:</strong> <span class="mono">' + esc((d.config && d.config.bind_dn) || '—') + '</span></p>' +
        '<p style="margin:8px 0 0"><strong>SSTP tunnel:</strong> ' + esc(vpnStatusText(vpn)) + '</p>');
      html += '<div style="height:16px"></div>';
      html += cardHtml('What svc-e1 can and cannot do (measured live 2026-11-17)',
        'Probed against disposable fixtures that the probes created and deleted themselves. Blocked operations need a delegation change on the DC — nothing in E1 can grant it.',
        tableHtml(['Operation', 'From E1', 'Evidence'],
          (d.permissions || []).map(function (p) {
            var b = p.works === true ? badge('Works', 'ok')
              : p.works === false ? badge('Blocked', 'err')
              : badge('Unproven', 'warn');
            return '<tr><td><span class="mono">' + esc(p.operation) + '</span></td><td>' + b + '</td><td>' + esc(p.evidence || '') + '</td></tr>';
          }).join('')));
      html += '<div style="height:16px"></div>';
      html += '<div class="adm-notice"><strong>SYSVOL:</strong> ' + esc((d.sysvol && d.sysvol.note) || '') + '</div>';
      c.innerHTML = html;
    }).catch(function (e) { showError('Could not load AD status: ' + e.message); });

    function kpi(label, value, sub, icon) {
      return '<div class="bg-surface-container-lowest rounded-xl p-space-lg shadow-sm flex flex-col justify-between">' +
        '<div class="flex items-start justify-between"><span class="font-label-sm text-label-sm text-on-surface-variant" style="text-transform:uppercase;letter-spacing:.04em">' + esc(label) + '</span>' +
        '<span class="w-9 h-9 rounded-lg bg-primary-container text-on-primary-container flex items-center justify-center flex-none"><span class="material-symbols-outlined text-[20px]">' + icon + '</span></span></div>' +
        '<div style="font-size:32px;line-height:1.1;font-weight:700;margin-top:8px">' + value + '</div>' +
        '<div class="font-body-sm text-body-sm text-on-surface-variant" style="margin-top:2px">' + sub + '</div></div>';
    }
    function srcNote(s) {
      if (!s) return '';
      return s === 'live-ldap' ? 'live LDAP' : esc(String(s));
    }
    function vpnStatusText(v) {
      if (!v || typeof v !== 'object') return '—';
      if (v.error) return 'error: ' + v.error;
      var bits = [];
      if (v.tunnel_up !== undefined) bits.push('tunnel ' + (v.tunnel_up ? 'up' : 'down'));
      if (v.dc_reachable !== undefined) bits.push('DC ' + (v.dc_reachable ? 'reachable' : 'unreachable'));
      if (v.local_ip) bits.push('local ' + v.local_ip);
      if (v.dc_host) bits.push('DC ' + v.dc_host);
      return bits.join(' · ') || JSON.stringify(v);
    }
  }

  /* ------------------------------------------------------------------ */
  /* Users                                                               */
  /* ------------------------------------------------------------------ */
  function renderUsers() {
    var c = $('#adm-content');
    setPageAction('Add user', '#adm-user-create');
    c.innerHTML = '<div id="adm-result"></div>' +
      cardHtml('Create user', '', '<form class="adm-form" id="adm-user-create">' +
      '<label>Display name<input name="display_name" required maxlength="100" placeholder="e.g. Anika Sharma"></label>' +
      '<label>Email<input name="email" type="email" maxlength="200" placeholder="anika@knkptravels.com"></label>' +
      '<label>Logon name (optional)<input name="sam" maxlength="20" placeholder="derived from email"></label>' +
      '<label>Parent OU<select name="parent_dn" required data-parent-kind="user" data-default="CN=Users,DC=Knkptravels,DC=com"><option value="">Loading\u2026</option></select></label>' +
      '<label>Password (optional — generated if blank)<input name="password" type="password" autocomplete="new-password" minlength="8"></label>' +
      '<label class="check"><input type="checkbox" name="force_change"> Force change at next logon</label>' +
      '<label class="check"><input type="checkbox" name="never_expires"> Password never expires</label>' +
      '<button class="adm-btn adm-btn-primary" type="submit">Create user</button>' +
      '</form>') +
      '<div style="height:16px"></div>' +
      '<div id="adm-list"><p class="adm-loading">Loading&hellip;</p></div>';
    bindForm('#adm-user-create', function () {
      var f = $('#adm-user-create');
      var body = { display_name: formVal(f, 'display_name'), email: formVal(f, 'email'),
                   sam: formVal(f, 'sam'), parent_dn: formVal(f, 'parent_dn'),
                   password: formVal(f, 'password'),
                   force_change: !!f.querySelector('[name="force_change"]').checked,
                   never_expires: !!f.querySelector('[name="never_expires"]').checked };
      return api('POST', '/users', body).then(function (res) {
        $('#adm-result').innerHTML = resultBox(res, 'Create user');
        if (res.ok && res.data && res.data.ok) { f.reset(); f.querySelector('[name="parent_dn"]').value = 'CN=Users,DC=Knkptravels,DC=com'; renderUsersList(); }
      });
    });
    fillAllParentSelects();
    renderUsersList();

    function renderUsersList() {
      api('GET', '/directory?type=users').then(function (res) {
        if (!res.ok) { $('#adm-list').innerHTML = '<div class="adm-notice err">' + esc(apiErr(res)) + '</div>'; return; }
        setTierSource(res.data.source);
        var rows = res.data.entries || [];
        if (!rows.length) { $('#adm-list').innerHTML = listCard('Users', sourceBadge(res.data.source, res.data.note), 0, '<p class="adm-empty">No users found.</p>'); return; }
        var html = rows.map(function (u) {
          var name = u.display_name || u.sam || '';
          return '<tr><td><div style="display:flex;align-items:center;gap:10px">' + avatarHtml(name) +
            '<div><div class="adm-cell-main">' + esc(name) + '</div>' +
            '<div class="adm-cell-sub">' + esc(u.email || '') + '</div></div></div></td>' +
            '<td class="mono">' + esc(u.sam || '') + '</td>' +
            '<td>' + pillFor(u.enabled === true, 'Enabled', u.enabled === false ? 'Disabled' : 'Unknown') + '</td>' +
            '<td class="mono small">' + esc(u.parent_dn || '') + '</td>' +
            '<td><div class="adm-row-actions">' +
            '<button class="adm-act" data-act="reset" data-dn="' + esc(u.dn) + '">Reset password</button>' +
            '<button class="adm-act" data-act="toggle" data-dn="' + esc(u.dn) + '" data-enabled="' + (u.enabled ? '1' : '0') + '">' + (u.enabled ? 'Disable' : 'Enable') + '</button>' +
            '<button class="adm-act" data-act="rename" data-dn="' + esc(u.dn) + '">Rename</button>' +
            '<button class="adm-act" data-act="move" data-dn="' + esc(u.dn) + '">Move</button>' +
            '<button class="adm-act adm-act-danger" data-act="delete" data-dn="' + esc(u.dn) + '">Delete</button>' +
            '</div></td></tr>';
        }).join('');
        $('#adm-list').innerHTML = listCard('Users', sourceBadge(res.data.source, res.data.note), rows.length,
          tableHtml(['Employee', 'Logon', 'Status', 'Parent', 'Actions'], html));
        $$('#adm-list [data-act]').forEach(function (btn) {
          btn.addEventListener('click', function () { userAction(btn); });
        });
      });
    }
    function userAction(btn) {
      var act = btn.getAttribute('data-act');
      var dn = btn.getAttribute('data-dn');
      btn.disabled = true;
      var done = function () { btn.disabled = false; renderUsersList(); };
      if (act === 'reset') {
        openResetModal(dn, btn, done);
      } else if (act === 'toggle') {
        var enable = btn.getAttribute('data-enabled') !== '1';
        api('POST', '/users/set-enabled', { dn: dn, enabled: enable })
          .then(function (res) {
            if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, enable ? 'Enable user' : 'Disable user');
            else toast((enable ? 'Enabled ' : 'Disabled ') + dn);
            done();
          });
      } else if (act === 'rename') {
        var name = window.prompt('New name (CN) for\n' + dn + '\n\nThe logon name (sAMAccountName) is unchanged.', '');
        if (!name) { btn.disabled = false; return; }
        api('POST', '/users/rename', { dn: dn, new_cn: name })
          .then(function (res) {
            if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, 'Rename user');
            else toast('Renamed to ' + res.data.dn);
            done();
          });
      } else if (act === 'move') {
        loadOuList().then(function () {
          if (_admOuListFailed || !_admOuList || !_admOuList.length) {
            toast('Could not load OUs from the server \u2014 reload the page to retry', true);
            btn.disabled = false;
            return;
          }
          openPickerModal({
            title: 'Move user',
            subtitle: dn,
            selectLabel: 'Destination OU',
            submitLabel: 'Move',
            showFilter: false,
            options: [{ value: '', label: 'Select a destination\u2026' }].concat(_admParentOptionList('user')),
            onCancel: function () { btn.disabled = false; },
            onPick: function (dest, close) {
              close();
              api('POST', '/move', { dn: dn, new_parent_dn: dest })
                .then(function (res) {
                  if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, 'Move user');
                  else toast('Moved to ' + res.data.dn);
                  done();
                });
            }
          });
        });
      } else if (act === 'delete') {
        if (!confirmDelete('user', dn)) { btn.disabled = false; return; }
        api('POST', '/users/delete', { dn: dn })
          .then(function (res) {
            if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, 'Delete user');
            else toast('Deleted ' + dn);
            done();
          });
      }
    }

    /* Reset-password modal: real on-page dialog (no window.prompt/confirm).
     * Both password fields blank = server generates a password, shown once
     * by resultBox. The two checkboxes conflict with each other. */
    function closeResetModal() {
      var old = document.getElementById('adm-reset-modal');
      if (old && old.parentNode) old.parentNode.removeChild(old);
    }
    function openResetModal(dn, btn, done) {
      closeResetModal();
      var overlay = document.createElement('div');
      overlay.className = 'adm-modal-overlay';
      overlay.id = 'adm-reset-modal';
      overlay.innerHTML =
        '<div class="adm-modal" role="dialog" aria-modal="true" aria-labelledby="adm-rp-title">' +
        '<h3 id="adm-rp-title">Reset password</h3>' +
        '<p class="adm-modal-user mono">' + esc(dn) + '</p>' +
        '<p class="adm-modal-hint">Leave both password fields blank for a server-generated password (shown once).</p>' +
        '<form class="adm-form adm-modal-form" id="adm-rp-form" novalidate>' +
        '<label>New password<span class="adm-pw-wrap"><input id="adm-rp-pw" name="password" type="password" autocomplete="new-password"><button type="button" class="adm-btn adm-pw-toggle" data-target="adm-rp-pw">Show</button></span></label>' +
        '<label>Confirm password<span class="adm-pw-wrap"><input id="adm-rp-pw2" name="password_confirm" type="password" autocomplete="new-password"><button type="button" class="adm-btn adm-pw-toggle" data-target="adm-rp-pw2">Show</button></span></label>' +
        '<button type="button" class="adm-btn" id="adm-rp-generate">Generate strong password</button>' +
        '<label class="check"><input type="checkbox" id="adm-rp-fc"> User must change password at next logon</label>' +
        '<label class="check"><input type="checkbox" id="adm-rp-ne"> Password never expires</label>' +
        '<div class="adm-modal-error" id="adm-rp-err" hidden></div>' +
        '<div class="adm-modal-actions"><button type="button" class="adm-btn" id="adm-rp-cancel">Cancel</button>' +
        '<button type="submit" class="adm-btn adm-btn-primary">Reset password</button></div>' +
        '</form></div>';
      document.body.appendChild(overlay);
      var form = overlay.querySelector('#adm-rp-form');
      var pwInput = overlay.querySelector('#adm-rp-pw');
      var pw2Input = overlay.querySelector('#adm-rp-pw2');
      var fcBox = overlay.querySelector('#adm-rp-fc');
      var neBox = overlay.querySelector('#adm-rp-ne');
      var errBox = overlay.querySelector('#adm-rp-err');
      function showErr(msg) {
        if (msg) { errBox.textContent = msg; errBox.hidden = false; }
        else { errBox.textContent = ''; errBox.hidden = true; }
      }
      function validate() {
        var pw = pwInput.value, pw2 = pw2Input.value;
        if (fcBox.checked && neBox.checked) return 'These two options conflict \u2014 choose one.';
        if (pw !== pw2) return 'Passwords do not match.';
        if (pw) {
          if (pw.length < 8) return 'Password must be at least 8 characters.';
          var classes = 0;
          if (/[A-Z]/.test(pw)) classes++;
          if (/[a-z]/.test(pw)) classes++;
          if (/[0-9]/.test(pw)) classes++;
          if (/[^A-Za-z0-9]/.test(pw)) classes++;
          if (classes < 3) return 'Password must meet 3 of 4 character classes (upper-case, lower-case, digit, symbol).';
        }
        return '';
      }
      function genPassword() {
        var upper = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
        var lower = 'abcdefghijklmnopqrstuvwxyz';
        var digits = '0123456789';
        var symbols = '!@#$%^&*+-=?';
        var all = upper + lower + digits + symbols;
        var rnd = new Uint32Array(16);
        window.crypto.getRandomValues(rnd);
        var chars = [upper[rnd[0] % upper.length], lower[rnd[1] % lower.length],
                     digits[rnd[2] % digits.length], symbols[rnd[3] % symbols.length]];
        var i, j, tmp;
        for (i = 4; i < 16; i++) chars.push(all[rnd[i] % all.length]);
        for (i = chars.length - 1; i > 0; i--) {
          j = rnd[i] % (i + 1);
          tmp = chars[i]; chars[i] = chars[j]; chars[j] = tmp;
        }
        return chars.join('');
      }
      function close(cancelled) {
        if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
        document.removeEventListener('keydown', onKey);
        if (cancelled) btn.disabled = false;
      }
      function onKey(e) { if (e.key === 'Escape') close(true); }
      document.addEventListener('keydown', onKey);
      overlay.addEventListener('click', function (e) { if (e.target === overlay) close(true); });
      overlay.querySelector('#adm-rp-cancel').addEventListener('click', function () { close(true); });
      overlay.querySelectorAll('.adm-pw-toggle').forEach(function (t) {
        t.addEventListener('click', function () {
          var input = overlay.querySelector('#' + t.getAttribute('data-target'));
          var show = input.type === 'password';
          input.type = show ? 'text' : 'password';
          t.textContent = show ? 'Hide' : 'Show';
        });
      });
      overlay.querySelector('#adm-rp-generate').addEventListener('click', function () {
        var pw = genPassword();
        pwInput.value = pw; pw2Input.value = pw;
        showErr(validate());
      });
      fcBox.addEventListener('change', function () { showErr(validate()); });
      neBox.addEventListener('change', function () { showErr(validate()); });
      pwInput.addEventListener('input', function () { if (!errBox.hidden) showErr(validate()); });
      pw2Input.addEventListener('input', function () { if (!errBox.hidden) showErr(validate()); });
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        var msg = validate();
        if (msg) { showErr(msg); return; }
        var body = { dn: dn, force_change: fcBox.checked, never_expires: neBox.checked };
        if (pwInput.value) body.password = pwInput.value;
        close(false);
        api('POST', '/users/reset-password', body)
          .then(function (res) { $('#adm-result').innerHTML = resultBox(res, 'Reset password'); done(); });
      });
      pwInput.focus();
    }
  }

  /* ------------------------------------------------------------------ */
  /* Groups                                                              */
  /* ------------------------------------------------------------------ */
  function renderGroups() {
    var c = $('#adm-content');
    setPageAction('Add group', '#adm-group-create');
    c.innerHTML = '<div id="adm-result"></div>' +
      cardHtml('Create group', '', '<form class="adm-form" id="adm-group-create">' +
      '<label>Name<input name="name" required maxlength="100" placeholder="e.g. Sales Team"></label>' +
      '<label>Logon name (optional)<input name="sam" maxlength="20"></label>' +
      '<label>Scope<select name="scope"><option value="global">Global security</option><option value="domain_local">Domain local security</option><option value="universal">Universal security</option></select></label>' +
      '<label>Parent OU<select name="parent_dn" required data-parent-kind="group" data-default="CN=Users,DC=Knkptravels,DC=com"><option value="">Loading\u2026</option></select></label>' +
      '<button class="adm-btn adm-btn-primary" type="submit">Create group</button>' +
      '</form>') +
      '<div style="height:16px"></div>' +
      '<div id="adm-list"><p class="adm-loading">Loading&hellip;</p></div>';
    bindForm('#adm-group-create', function () {
      var f = $('#adm-group-create');
      return api('POST', '/groups', { name: formVal(f, 'name'), sam: formVal(f, 'sam'),
        scope: formVal(f, 'scope'), parent_dn: formVal(f, 'parent_dn') }).then(function (res) {
        $('#adm-result').innerHTML = resultBox(res, 'Create group');
        if (res.ok && res.data && res.data.ok) renderGroupsList();
      });
    });
    fillAllParentSelects();
    renderGroupsList();

    function renderGroupsList() {
      api('GET', '/directory?type=groups').then(function (res) {
        if (!res.ok) { $('#adm-list').innerHTML = '<div class="adm-notice err">' + esc(apiErr(res)) + '</div>'; return; }
        setTierSource(res.data.source);
        var rows = res.data.entries || [];
        if (!rows.length) { $('#adm-list').innerHTML = listCard('Groups', sourceBadge(res.data.source, res.data.note), 0, '<p class="adm-empty">No groups found.</p>'); return; }
        var html = rows.map(function (g, i) {
          return '<tr><td><div style="display:flex;align-items:center;gap:10px">' + avatarHtml(g.sam || '') +
            '<div><div class="adm-cell-main mono">' + esc(g.sam || '') + '</div></div></div></td>' +
            '<td>' + (g.member_count != null ? g.member_count : '—') +
            ' <button class="adm-act" data-act="members" data-i="' + i + '">Show</button>' +
            '<div id="adm-members-' + i + '" hidden></div></td>' +
            '<td class="mono small">' + esc(g.parent_dn || '') + '</td>' +
            '<td><div class="adm-row-actions">' +
            '<button class="adm-act" data-act="add" data-dn="' + esc(g.dn) + '">Add member</button>' +
            '<button class="adm-act" data-act="remove" data-dn="' + esc(g.dn) + '">Remove member</button>' +
            '<button class="adm-act adm-act-danger" data-act="delete" data-dn="' + esc(g.dn) + '">Delete</button>' +
            '</div></td></tr>';
        }).join('');
        $('#adm-list').innerHTML = listCard('Groups', sourceBadge(res.data.source, res.data.note), rows.length,
          tableHtml(['Group', 'Members', 'Parent', 'Actions'], html));
        window._admGroups = rows;
        $$('#adm-list [data-act]').forEach(function (btn) {
          btn.addEventListener('click', function () { groupAction(btn); });
        });
      });
    }
    function groupAction(btn) {
      var act = btn.getAttribute('data-act');
      var dn = btn.getAttribute('data-dn');
      if (act === 'members') {
        var g = window._admGroups[+btn.getAttribute('data-i')];
        var box = $('#adm-members-' + btn.getAttribute('data-i'));
        if (!box) return;
        box.hidden = !box.hidden;
        if (!box.hidden) {
          box.innerHTML = (g.members || []).length
            ? '<ul class="small">' + g.members.map(function (m) { return '<li class="mono">' + esc(m) + '</li>'; }).join('') + '</ul>' +
              (g.members_truncated ? '<p class="small muted">List truncated at 200 members.</p>' : '')
            : '<p class="small muted">No members.</p>';
        }
        return;
      }
      btn.disabled = true;
      var done = function () { btn.disabled = false; renderGroupsList(); };
      if (act === 'add' || act === 'remove') {
        loadMemberLists().then(function (lists) {
          var opts = [];
          lists.users.forEach(function (u) {
            opts.push({ value: u.dn, label: (u.display_name || u.sam || u.dn) + (u.sam ? ' (' + u.sam + ')' : ''), group: 'Users' });
          });
          lists.groups.forEach(function (g) {
            opts.push({ value: g.dn, label: (g.sam || g.dn) + (g.member_count != null ? ' \u2014 ' + g.member_count + ' members' : ''), group: 'Groups' });
          });
          lists.computers.forEach(function (c) {
            opts.push({ value: c.dn, label: (c.sam || c.display_name || c.dn) + (c.os ? ' \u2014 ' + c.os : ''), group: 'Computers' });
          });
          if (!opts.length) {
            toast('Could not load users / groups / computers from the server \u2014 reload the page to retry', true);
            btn.disabled = false;
            return;
          }
          openPickerModal({
            title: act === 'add' ? 'Add member' : 'Remove member',
            subtitle: dn,
            selectLabel: 'Member',
            submitLabel: act === 'add' ? 'Add member' : 'Remove member',
            showFilter: true,
            filterPlaceholder: 'Filter by name, logon or DN\u2026',
            options: opts,
            onCancel: function () { btn.disabled = false; },
            onPick: function (member, close) {
              close();
              api('POST', '/groups/' + (act === 'add' ? 'add-member' : 'remove-member'), { group_dn: dn, member_dn: member })
                .then(function (res) {
                  if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, act === 'add' ? 'Add member' : 'Remove member');
                  else toast(act === 'add' ? 'Member added.' : 'Member removed.');
                  done();
                });
            }
          });
        });
      } else if (act === 'delete') {
        if (!confirmDelete('group', dn)) { btn.disabled = false; return; }
        api('POST', '/groups/delete', { dn: dn })
          .then(function (res) {
            if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, 'Delete group');
            else toast('Deleted ' + dn);
            done();
          });
      }
    }
  }

  /* ------------------------------------------------------------------ */
  /* OUs                                                                 */
  /* ------------------------------------------------------------------ */
  function renderOus() {
    var c = $('#adm-content');
    setPageAction('Add OU', '#adm-ou-create');
    c.innerHTML = '<div id="adm-result"></div>' +
      '<div class="adm-notice">OU creation is currently <strong>blocked</strong> by AD permissions (svc-e1 gets INSUFF_ACCESS_RIGHTS at the domain root and under OU=KNKP / OU=Admin). Moving objects between <em>existing</em> OUs works. The form below calls the real endpoint.</div>' +
      cardHtml('Create OU', '', '<form class="adm-form" id="adm-ou-create">' +
      '<label>Name<input name="name" required maxlength="100" placeholder="e.g. Support"></label>' +
      '<label>Parent OU<select name="parent_dn" required data-parent-kind="ou" data-default="DC=Knkptravels,DC=com"><option value="">Loading\u2026</option></select></label>' +
      '<button class="adm-btn adm-btn-primary" type="submit">Create OU</button>' +
      '</form>') +
      '<div style="height:16px"></div>' +
      '<div id="adm-list"><p class="adm-loading">Loading&hellip;</p></div>';
    bindForm('#adm-ou-create', function () {
      var f = $('#adm-ou-create');
      return api('POST', '/ous', { name: formVal(f, 'name'), parent_dn: formVal(f, 'parent_dn') }).then(function (res) {
        $('#adm-result').innerHTML = resultBox(res, 'Create OU');
        if (res.ok && res.data && res.data.ok) renderOusList();
      });
    });
    fillAllParentSelects();
    renderOusList();

    function renderOusList() {
      api('GET', '/directory?type=ous').then(function (res) {
        if (!res.ok) { $('#adm-list').innerHTML = '<div class="adm-notice err">' + esc(apiErr(res)) + '</div>'; return; }
        setTierSource(res.data.source);
        var rows = res.data.entries || [];
        if (!rows.length) { $('#adm-list').innerHTML = listCard('Organizational Units', sourceBadge(res.data.source, res.data.note), 0, '<p class="adm-empty">No OUs found (OU lists need live LDAP).</p>'); return; }
        var html = rows.map(function (o) {
          var linked = (o.linked_gpos || []).map(function (lg) {
            return '<div><span class="mono small">' + esc(lg.dn) + '</span> (flags ' + lg.flags + ') ' +
              '<button class="adm-act" data-act="unlink" data-ou="' + esc(o.dn) + '" data-gpo="' + esc(lg.dn) + '">Unlink</button></div>';
          }).join('') || '<span class="muted">none</span>';
          return '<tr><td class="mono">' + esc(o.dn) + '</td>' +
            '<td class="mono small">' + esc(o.parent_dn || '') + '</td>' +
            '<td>' + linked + '</td>' +
            '<td><div class="adm-row-actions">' +
            '<button class="adm-act" data-act="rename" data-dn="' + esc(o.dn) + '">Rename</button>' +
            '<button class="adm-act adm-act-danger" data-act="delete" data-dn="' + esc(o.dn) + '">Delete</button>' +
            '</div></td></tr>';
        }).join('');
        $('#adm-list').innerHTML = listCard('Organizational Units', sourceBadge(res.data.source, res.data.note), rows.length,
          tableHtml(['OU', 'Parent', 'Linked GPOs', 'Actions'], html));
        $$('#adm-list [data-act]').forEach(function (btn) {
          btn.addEventListener('click', function () { ouAction(btn); });
        });
      });
    }
    function ouAction(btn) {
      var act = btn.getAttribute('data-act');
      var dn = btn.getAttribute('data-dn');
      btn.disabled = true;
      var done = function () { btn.disabled = false; renderOusList(); };
      if (act === 'unlink') {
        api('POST', '/gpos/unlink', { ou_dn: btn.getAttribute('data-ou'), gpo_dn: btn.getAttribute('data-gpo') })
          .then(function (res) {
            if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, 'Unlink GPO');
            else toast('GPO unlinked.');
            done();
          });
      } else if (act === 'rename') {
        var name = window.prompt('New name for\n' + dn, '');
        if (!name) { btn.disabled = false; return; }
        api('POST', '/ous/rename', { dn: dn, new_cn: name })
          .then(function (res) {
            if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, 'Rename OU');
            else toast('Renamed to ' + res.data.dn);
            done();
          });
      } else if (act === 'delete') {
        if (!confirmDelete('OU (must be empty)', dn)) { btn.disabled = false; return; }
        api('POST', '/ous/delete', { dn: dn })
          .then(function (res) {
            if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, 'Delete OU');
            else toast('Deleted ' + dn);
            done();
          });
      }
    }
  }

  /* ------------------------------------------------------------------ */
  /* Computers                                                           */
  /* ------------------------------------------------------------------ */
  function renderComputers() {
    var c = $('#adm-content');
    setPageAction('Add computer', '#adm-computer-create');
    c.innerHTML = '<div id="adm-result"></div>' +
      cardHtml('Add computer', '', '<form class="adm-form" id="adm-computer-create">' +
      '<label>Computer name (max 15 chars)<input name="name" required maxlength="15" placeholder="e.g. SALES-08"></label>' +
      '<label>Parent OU<select name="parent_dn" required data-parent-kind="computer" data-default="CN=Computers,DC=Knkptravels,DC=com"><option value="">Loading\u2026</option></select></label>' +
      '<label>Password (optional — generated if blank)<input name="password" type="password" autocomplete="new-password" minlength="8"></label>' +
      '<button class="adm-btn adm-btn-primary" type="submit">Add computer</button>' +
      '</form><p class="small muted">The generated password is shown once — record it, it is needed to join the machine to the domain. Renaming a computer is blocked by AD permissions.</p>') +
      '<div style="height:16px"></div>' +
      cardHtml('BitLocker recovery key', 'Look up the recovery key stored in Active Directory for a PC, by name. The key is read live from AD — if none is stored yet, it says so.', '<form class="adm-form" id="adm-bitlocker-lookup">' +
      '<label>PC name<input name="pc" required maxlength="15" placeholder="e.g. MARKETING-1"></label>' +
      '<button class="adm-btn adm-btn-primary" type="submit">Look up key</button>' +
      '</form><div id="adm-bitlocker-result" style="margin-top:12px"></div>') +
      '<div style="height:16px"></div>' +
      cardHtml('LAPS password', 'Look up the Windows LAPS local admin password stored in Active Directory for a PC, by name. The password is read live from AD — if none is stored yet, it says so.', '<form class="adm-form" id="adm-laps-lookup">' +
      '<label>PC name<input name="pc" required maxlength="15" placeholder="e.g. MARKETING-1"></label>' +
      '<button class="adm-btn adm-btn-primary" type="submit">Look up password</button>' +
      '</form><div id="adm-laps-result" style="margin-top:12px"></div>') +
      '<div style="height:16px"></div>' +
      '<div id="adm-list"><p class="adm-loading">Loading&hellip;</p></div>';
    bindForm('#adm-computer-create', function () {
      var f = $('#adm-computer-create');
      return api('POST', '/computers', { name: formVal(f, 'name'), parent_dn: formVal(f, 'parent_dn'),
        password: formVal(f, 'password') }).then(function (res) {
        $('#adm-result').innerHTML = resultBox(res, 'Add computer');
        if (res.ok && res.data && res.data.ok) { f.reset(); f.querySelector('[name="parent_dn"]').value = 'CN=Computers,DC=Knkptravels,DC=com'; renderComputersList(); }
      });
    });
    bindForm('#adm-bitlocker-lookup', function () {
      return lookupBitlocker(formVal($('#adm-bitlocker-lookup'), 'pc'));
    });
    bindForm('#adm-laps-lookup', function () {
      return lookupLaps(formVal($('#adm-laps-lookup'), 'pc'));
    });
    fillAllParentSelects();
    renderComputersList();

    /* BitLocker recovery key lookup (2026-11-20): GET /bitlocker?pc=NAME,
     * live LDAP only. Shows the key newest first, or an honest "none
     * stored yet" — never an invented key. */
    function lookupBitlocker(pcName) {
      var box = $('#adm-bitlocker-result');
      var name = String(pcName || '').trim();
      if (!name) { if (box) box.innerHTML = '<div class="adm-notice err">Enter a PC name.</div>'; return Promise.resolve(); }
      if (box) box.innerHTML = '<p class="adm-loading">Looking up&hellip;</p>';
      return api('GET', '/bitlocker?pc=' + encodeURIComponent(name)).then(function (res) {
        if (!box) return;
        if (!res.ok || !res.data || res.data.ok === false) {
          box.innerHTML = '<div class="adm-notice err">' + esc('BitLocker lookup failed: ' + apiErr(res)) + '</div>';
          return;
        }
        var d = res.data;
        var keys = d.keys || [];
        var html = '<div class="adm-notice ok">BitLocker recovery key for <span class="mono">' + esc(d.computer || name) + '</span>' +
          (d.computer_dn ? ' <span class="mono small">' + esc(d.computer_dn) + '</span>' : '') + '</div>';
        if (!keys.length) {
          html += '<p class="adm-empty">No BitLocker recovery key is stored in AD for this PC yet — BitLocker has not backed a key up, or it is not enabled on the PC.</p>';
        } else {
          var rows = keys.map(function (k) {
            return '<tr><td class="mono">' + esc(k.password || '') + '</td>' +
              '<td class="mono small">' + esc(k.guid || '') + '</td>' +
              '<td class="mono small">' + esc(k.created || '') + '</td></tr>';
          }).join('');
          html += tableHtml(['Recovery password', 'Recovery GUID', 'Stored'], rows);
          if (keys.length > 1) html += '<p class="small muted">Newest first — the top row is the current key.</p>';
        }
        box.innerHTML = html;
      });
    }

    /* LAPS local admin password lookup (2026-11-21): GET /laps?pc=NAME,
     * live LDAP only. Shows the account, password and expiry, or an
     * honest "none stored yet" — never an invented password. */
    function lookupLaps(pcName) {
      var box = $('#adm-laps-result');
      var name = String(pcName || '').trim();
      if (!name) { if (box) box.innerHTML = '<div class="adm-notice err">Enter a PC name.</div>'; return Promise.resolve(); }
      if (box) box.innerHTML = '<p class="adm-loading">Looking up&hellip;</p>';
      return api('GET', '/laps?pc=' + encodeURIComponent(name)).then(function (res) {
        if (!box) return;
        if (!res.ok || !res.data || res.data.ok === false) {
          box.innerHTML = '<div class="adm-notice err">' + esc('LAPS lookup failed: ' + apiErr(res)) + '</div>';
          return;
        }
        var d = res.data;
        var html = '<div class="adm-notice ok">LAPS password for <span class="mono">' + esc(d.computer || name) + '</span>' +
          (d.computer_dn ? ' <span class="mono small">' + esc(d.computer_dn) + '</span>' : '') + '</div>';
        if (d.note) html += '<p class="adm-empty">' + esc(d.note) + '</p>';
        if (!d.password) {
          html += '<p class="adm-empty">No LAPS password is stored in AD for this PC yet — Windows LAPS has not backed a password up, or it is not enabled on the PC.</p>';
        } else {
          var rows = '<tr><td class="mono">' + esc(d.password || '') + '</td>' +
            '<td class="mono small">' + esc(d.account || '') + '</td>' +
            '<td class="mono small">' + esc(d.expires || '') + '</td>' +
            '<td class="mono small">' + esc(d.source || '') + '</td></tr>';
          html += tableHtml(['Password', 'Account', 'Expires', 'Stored in'], rows);
        }
        box.innerHTML = html;
      });
    }

    function renderComputersList() {
      api('GET', '/directory?type=computers').then(function (res) {
        if (!res.ok) { $('#adm-list').innerHTML = '<div class="adm-notice err">' + esc(apiErr(res)) + '</div>'; return; }
        setTierSource(res.data.source);
        var rows = res.data.entries || [];
        if (!rows.length) { $('#adm-list').innerHTML = listCard('Computers', sourceBadge(res.data.source, res.data.note), 0, '<p class="adm-empty">No computers found.</p>'); return; }
        var html = rows.map(function (pc) {
          var name = (pc.sam || '').replace(/\$$/, '');
          var os = pc.os ? esc(pc.os) : badge('Unknown', 'off');
          return '<tr><td><div style="display:flex;align-items:center;gap:10px">' + avatarHtml(name) +
            '<div><div class="adm-cell-main mono">' + esc(pc.sam || '') + '</div>' +
            '<div class="adm-cell-sub">' + esc(pc.display_name || '') + '</div></div></div></td>' +
            '<td>' + pillFor(pc.enabled === true, 'Enabled', pc.enabled === false ? 'Disabled' : 'Unknown') + '</td>' +
            '<td>' + os + '</td>' +
            '<td class="mono small">' + esc(pc.parent_dn || '') + '</td>' +
            '<td><div class="adm-row-actions">' +
            '<button class="adm-act" data-act="toggle" data-dn="' + esc(pc.dn) + '" data-enabled="' + (pc.enabled ? '1' : '0') + '">' + (pc.enabled ? 'Disable' : 'Enable') + '</button>' +
            '<button class="adm-act" data-act="bitlocker" data-pc="' + esc(name) + '">BitLocker key</button>' +
            '<button class="adm-act" data-act="laps" data-pc="' + esc(name) + '">LAPS password</button>' +
            '<button class="adm-act" data-act="rename" data-dn="' + esc(pc.dn) + '">Rename</button>' +
            '<button class="adm-act" data-act="move" data-dn="' + esc(pc.dn) + '">Move</button>' +
            '<button class="adm-act adm-act-danger" data-act="delete" data-dn="' + esc(pc.dn) + '">Delete</button>' +
            '</div></td></tr>';
        }).join('');
        $('#adm-list').innerHTML = listCard('Computers', sourceBadge(res.data.source, res.data.note), rows.length,
          tableHtml(['Computer', 'Status', 'OS', 'Parent', 'Actions'], html));
        $$('#adm-list [data-act]').forEach(function (btn) {
          btn.addEventListener('click', function () { pcAction(btn); });
        });
      });
    }
    function pcAction(btn) {
      var act = btn.getAttribute('data-act');
      var dn = btn.getAttribute('data-dn');
      if (act === 'bitlocker') {
        var pcName = btn.getAttribute('data-pc') || '';
        var inp = document.querySelector('#adm-bitlocker-lookup [name="pc"]');
        if (inp) inp.value = pcName;
        var card = $('#adm-bitlocker-lookup');
        if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
        lookupBitlocker(pcName);
        return;
      }
      if (act === 'laps') {
        var pcName = btn.getAttribute('data-pc') || '';
        var inp = document.querySelector('#adm-laps-lookup [name="pc"]');
        if (inp) inp.value = pcName;
        var card = $('#adm-laps-lookup');
        if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
        lookupLaps(pcName);
        return;
      }
      btn.disabled = true;
      var done = function () { btn.disabled = false; renderComputersList(); };
      if (act === 'toggle') {
        var enable = btn.getAttribute('data-enabled') !== '1';
        api('POST', '/computers/set-enabled', { dn: dn, enabled: enable })
          .then(function (res) {
            if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, enable ? 'Enable computer' : 'Disable computer');
            else toast((enable ? 'Enabled ' : 'Disabled ') + dn);
            done();
          });
      } else if (act === 'rename') {
        var name = window.prompt('New name (CN) for\n' + dn + '\n\nNote: computer rename is currently BLOCKED by AD permissions.', '');
        if (!name) { btn.disabled = false; return; }
        api('POST', '/computers/rename', { dn: dn, new_cn: name })
          .then(function (res) {
            if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, 'Rename computer');
            else toast('Renamed to ' + res.data.dn);
            done();
          });
      } else if (act === 'move') {
        loadOuList().then(function () {
          if (_admOuListFailed || !_admOuList || !_admOuList.length) {
            toast('Could not load OUs from the server \u2014 reload the page to retry', true);
            btn.disabled = false;
            return;
          }
          openPickerModal({
            title: 'Move computer',
            subtitle: dn,
            selectLabel: 'Destination OU',
            submitLabel: 'Move',
            showFilter: false,
            options: [{ value: '', label: 'Select a destination\u2026' }].concat(_admParentOptionList('computer')),
            onCancel: function () { btn.disabled = false; },
            onPick: function (dest, close) {
              close();
              api('POST', '/move', { dn: dn, new_parent_dn: dest })
                .then(function (res) {
                  if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, 'Move computer');
                  else toast('Moved to ' + res.data.dn);
                  done();
                });
            }
          });
        });
      } else if (act === 'delete') {
        if (!confirmDelete('computer', dn)) { btn.disabled = false; return; }
        api('POST', '/computers/delete', { dn: dn })
          .then(function (res) {
            if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, 'Delete computer');
            else toast('Deleted ' + dn);
            done();
          });
      }
    }
  }

  /* ------------------------------------------------------------------ */
  /* Group Policy — list + settings editor (v3, 2026-11-17)             */
  /*                                                                     */
  /* List: GET /list?type=gpos (falls back to /directory?type=gpos      */
  /* while the backend branch is landing). Editor: GET/POST             */
  /* /gpos/{guid}/settings, GET/POST /gpos/{guid}/files, GET /admx.     */
  /* Every state change goes through those real endpoints — no stub     */
  /* or mock data source. If an endpoint 404s (backend not deployed    */
  /* yet) the editor says so honestly instead of faking a save.         */
  /*                                                                     */
  /* Registry paths in the catalog below are real ADMX-backed policy    */
  /* paths, verified against the ADMX behaviour (see the per-entry       */
  /* comments). Fewer correct entries beat many guessed ones.           */
  /*                                                                     */
  /* Delegation (verified live 2026-11-17): svc-e1 now holds Full       */
  /* Control at the domain root, so GPO create / link / unlink work;    */
  /* the two default GPOs stay read-only in this UI and are refused     */
  /* by the server for delete / settings writes.                        */
  /* ------------------------------------------------------------------ */
  var DOMAIN_ROOT_DN = 'DC=Knkptravels,DC=com';
  var WP_KEY = 'Software\\Microsoft\\Windows\\CurrentVersion\\Policies\\System';
  var WP_LOCK_KEY = 'Software\\Microsoft\\Windows\\CurrentVersion\\Policies\\ActiveDesktop';
  var CHROME_KEY = 'Software\\Policies\\Google\\Chrome';
  var EDGE_KEY = 'Software\\Policies\\Microsoft\\Edge';
  var PROXY_KEY = 'Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings';
  /* ------------------------------------------------------------------ */
  /* DN dropdowns (2026-11-18): pick an existing object from the       */
  /* server instead of typing a DN. OU / GPO / member lists are         */
  /* fetched once per page load and cached; every option comes from     */
  /* live LDAP — nothing here invents an OU, GPO or member. The        */
  /* parent-container selects and the link form are populated by        */
  /* fillAllParentSelects() / fillGpoLinkSelects(); the move,          */
  /* group-member and GPO row link/unlink actions use the on-page      */
  /* picker modal below (no window.prompt / confirm in these flows).   */
  /* ------------------------------------------------------------------ */
  var _admOuList = null;       /* cached OU entries, or [] on failure */
  var _admOuListFailed = false;
  var _admGpoList = null;
  var _admGpoListFailed = false;
  var _admMemberLists = null;  /* {users, groups, computers} */
  var _admMemberListsFailed = false;

  function _admListEntries(kind) {
    /* GET /list?type=<kind>, falling back to /directory?type=<kind>. */
    return api('GET', '/list?type=' + kind).then(function (res) {
      if (res.status === 404) return api('GET', '/directory?type=' + kind);
      return res;
    }).then(function (res) {
      if (!res.ok) throw new Error(apiErr(res));
      return res.data.entries || [];
    });
  }
  function loadOuList() {
    if (_admOuList) return Promise.resolve(_admOuList);
    if (_admOuListFailed) return Promise.resolve([]);
    return _admListEntries('ous').then(function (entries) {
      _admOuList = entries;
      return entries;
    }).catch(function () { _admOuListFailed = true; return []; });
  }
  function loadGpoList() {
    if (_admGpoList) return Promise.resolve(_admGpoList);
    if (_admGpoListFailed) return Promise.resolve([]);
    return _admListEntries('gpos').then(function (entries) {
      _admGpoList = entries;
      return entries;
    }).catch(function () { _admGpoListFailed = true; return []; });
  }
  function loadMemberLists() {
    if (_admMemberLists) return Promise.resolve(_admMemberLists);
    if (_admMemberListsFailed) return Promise.resolve({ users: [], groups: [], computers: [] });
    return Promise.all([_admListEntries('users'), _admListEntries('groups'), _admListEntries('computers')])
      .then(function (lists) {
        _admMemberLists = { users: lists[0], groups: lists[1], computers: lists[2] };
        return _admMemberLists;
      }).catch(function () { _admMemberListsFailed = true; return { users: [], groups: [], computers: [] }; });
  }
  function _admOuPathLabel(o) {
    /* "Sales / KNKP" — the OU chain, so nested OUs are distinguishable. */
    var parts = String(o.dn || '').split(',').filter(function (p) { return /^OU=/i.test(p); });
    return parts.map(function (p) { return p.slice(3); }).join(' / ') || (o.name || o.dn || '');
  }
  function _admParentOptionList(kind) {
    /* [{value, label}] for a parent-container picker. kind: 'user' |
     * 'group' | 'ou' | 'computer' | 'link'. The domain root is always
     * offered; CN=Users for user/group, CN=Computers for computer.
     * 'link' and 'ou' offer only the domain root + OUs (a GPO links
     * to an OU or the domain root, never to a container). */
    var list = [];
    if (kind === 'user' || kind === 'group') {
      var usersDn = 'CN=Users,' + DOMAIN_ROOT_DN;
      list.push({ value: usersDn, label: 'Users container (' + usersDn + ')' });
    }
    if (kind === 'computer') {
      var compDn = 'CN=Computers,' + DOMAIN_ROOT_DN;
      list.push({ value: compDn, label: 'Computers container (' + compDn + ')' });
    }
    list.push({ value: DOMAIN_ROOT_DN, label: 'Domain root (' + DOMAIN_ROOT_DN + ')' });
    (_admOuList || []).forEach(function (o) {
      list.push({ value: o.dn, label: _admOuPathLabel(o) + ' (' + o.dn + ')' });
    });
    return list;
  }
  function _admParentOptions(kind, selectedDn) {
    /* <option> HTML for a parent-container picker. */
    var def = selectedDn || (kind === 'ou' ? DOMAIN_ROOT_DN
      : kind === 'computer' ? 'CN=Computers,' + DOMAIN_ROOT_DN
      : kind === 'link' ? '' : 'CN=Users,' + DOMAIN_ROOT_DN);
    var out = '';
    if (kind === 'link') out += '<option value="">Select an OU\u2026</option>';
    _admParentOptionList(kind).forEach(function (o) {
      out += '<option value="' + esc(o.value) + '"' + (o.value === def ? ' selected' : '') + '>' + esc(o.label) + '</option>';
    });
    return out;
  }
  function _admGpoOptions(selectedDn) {
    var out = '<option value="">Select a GPO\u2026</option>';
    (_admGpoList || []).forEach(function (g) {
      var label = g.display_name || g.displayName || g.guid || g.dn || '';
      out += '<option value="' + esc(g.dn || '') + '"' + ((g.dn || '') === selectedDn ? ' selected' : '') + '>' + esc(label) + '</option>';
    });
    return out;
  }
  function fillAllParentSelects() {
    /* Populate every parent-DN <select> on this screen from the OU
     * list (fetching first if needed). A failed fetch leaves an
     * honest inline error in the select instead of an empty list. */
    var sels = document.querySelectorAll('select[data-parent-kind]');
    for (var i = 0; i < sels.length; i++) {
      (function (sel) {
        var kind = sel.getAttribute('data-parent-kind');
        var def = sel.getAttribute('data-default') || '';
        loadOuList().then(function () {
          if (_admOuListFailed || !_admOuList || !_admOuList.length) {
            sel.innerHTML = '<option value="">Could not load OUs from the server \u2014 reload the page to retry</option>';
            return;
          }
          sel.innerHTML = _admParentOptions(kind, def);
          if (def) sel.value = def;
        });
      })(sels[i]);
    }
  }
  function fillGpoLinkSelects() {
    /* Populate the link-form OU + GPO dropdowns. */
    var ouSel = document.querySelector('#adm-gpo-link select[name="ou_dn"]');
    var gpoSel = document.querySelector('#adm-gpo-link select[name="gpo_dn"]');
    if (ouSel) {
      loadOuList().then(function () {
        if (_admOuListFailed || !_admOuList || !_admOuList.length) {
          ouSel.innerHTML = '<option value="">Could not load OUs from the server \u2014 reload the page to retry</option>';
          return;
        }
        ouSel.innerHTML = _admParentOptions('link', '');
      });
    }
    if (gpoSel) {
      loadGpoList().then(function () {
        if (_admGpoListFailed || !_admGpoList || !_admGpoList.length) {
          gpoSel.innerHTML = '<option value="">Could not load GPOs from the server \u2014 reload the page to retry</option>';
          return;
        }
        gpoSel.innerHTML = _admGpoOptions('');
      });
    }
  }
  function closePickerModal() {
    var old = document.getElementById('adm-picker-modal');
    if (old && old.parentNode) old.parentNode.removeChild(old);
  }
  function openPickerModal(cfg) {
    /* On-page picker modal (no window.prompt/confirm). cfg:
     * {title, subtitle, options:[{value, label, group}], showFilter,
     *  filterPlaceholder, selectLabel, submitLabel, onPick(value, close),
     *  onCancel()}. Options with a `group` render under an <optgroup>.
     * The filter narrows by label or value. The submit button IS the
     * confirmation — there is no separate confirm step. */
    closePickerModal();
    var overlay = document.createElement('div');
    overlay.className = 'adm-modal-overlay';
    overlay.id = 'adm-picker-modal';
    function optionsHtml(list) {
      return list.map(function (o) {
        return '<option value="' + esc(o.value) + '">' + esc(o.label) + '</option>';
      }).join('');
    }
    function groupedHtml(list) {
      var gs = {};
      var order = [];
      list.forEach(function (o) {
        var g = o.group || '';
        if (!gs[g]) { gs[g] = []; order.push(g); }
        gs[g].push(o);
      });
      return order.map(function (g) {
        var inner = optionsHtml(gs[g]);
        return g ? '<optgroup label="' + esc(g) + '">' + inner + '</optgroup>' : inner;
      }).join('');
    }
    overlay.innerHTML =
      '<div class="adm-modal" role="dialog" aria-modal="true">' +
      '<h3>' + esc(cfg.title) + '</h3>' +
      (cfg.subtitle ? '<p class="adm-modal-user mono">' + esc(cfg.subtitle) + '</p>' : '') +
      '<form class="adm-form adm-modal-form" id="adm-picker-form" novalidate>' +
      (cfg.showFilter ? '<label>' + esc(cfg.filterPlaceholder || 'Filter') +
        '<input id="adm-picker-filter" type="text" autocomplete="off" placeholder="' +
        esc(cfg.filterPlaceholder || 'Type to filter\u2026') + '"></label>' : '') +
      '<label>' + esc(cfg.selectLabel || 'Select') +
      '<select id="adm-picker-select" required>' + groupedHtml(cfg.options || []) + '</select></label>' +
      '<div class="adm-modal-error" id="adm-picker-err" hidden></div>' +
      '<div class="adm-modal-actions"><button type="button" class="adm-btn" id="adm-picker-cancel">Cancel</button>' +
      '<button type="submit" class="adm-btn adm-btn-primary">' + esc(cfg.submitLabel || 'Select') + '</button></div>' +
      '</form></div>';
    document.body.appendChild(overlay);
    var form = overlay.querySelector('#adm-picker-form');
    var select = overlay.querySelector('#adm-picker-select');
    var errBox = overlay.querySelector('#adm-picker-err');
    var allOptions = cfg.options || [];
    function showErr(msg) {
      if (msg) { errBox.textContent = msg; errBox.hidden = false; }
      else { errBox.textContent = ''; errBox.hidden = true; }
    }
    if (cfg.showFilter) {
      var filter = overlay.querySelector('#adm-picker-filter');
      filter.addEventListener('input', function () {
        var q = filter.value.trim().toLowerCase();
        var filtered = allOptions.filter(function (o) {
          return !q || String(o.label || '').toLowerCase().indexOf(q) !== -1 ||
            String(o.value || '').toLowerCase().indexOf(q) !== -1;
        });
        select.innerHTML = filtered.length ? groupedHtml(filtered) : '<option value="">No matches</option>';
      });
    }
    overlay.querySelector('#adm-picker-cancel').addEventListener('click', function () {
      closePickerModal();
      if (cfg.onCancel) cfg.onCancel();
    });
    overlay.addEventListener('click', function (e) {
      if (e.target === overlay) {
        closePickerModal();
        if (cfg.onCancel) cfg.onCancel();
      }
    });
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var v = select.value;
      if (!v) { showErr('Select an option first.'); return; }
      showErr('');
      cfg.onPick(v, closePickerModal);
    });
  }


  /* kind: "toggle" (Enabled writes onData, Disabled writes offData or
   * removes the value when offData is "delete"), "text" (REG_SZ),
   * "number" (REG_DWORD), "choice" (REG_DWORD from a fixed list),
   * "list" (REG_MULTI_SZ, one value per line). Not Configured always
   * removes the value. For DWORD toggles Disabled writes 0 — that is
   * what the ADMX does (Disabled is an explicit value, Not Configured
   * is the absence of one). */
  var GPO_CATALOG = [
    /* --- Machine: Windows Update (WindowsUpdate.admx) --- */
    { id: 'm-auoptions', scope: 'machine', cat: 'Windows Update',
      name: 'Configure Automatic Updates',
      desc: 'How Windows Update downloads and installs updates. "Automatically download and schedule installation" is the usual company choice.',
      key: 'Software\\Policies\\Microsoft\\Windows\\WindowsUpdate\\AU', valueName: 'AUOptions',
      type: 'REG_DWORD', kind: 'choice', offData: 'delete',
      choices: [{ v: 2, label: 'Notify before download' },
                { v: 3, label: 'Automatically download, notify to install' },
                { v: 4, label: 'Automatically download and schedule installation' },
                { v: 5, label: 'Allow local admin to choose' }] },
    { id: 'm-noautoreboot', scope: 'machine', cat: 'Windows Update',
      name: 'No auto-restart with logged-on users',
      desc: 'Windows will not automatically restart the computer while users are signed in after updates install.',
      key: 'Software\\Policies\\Microsoft\\Windows\\WindowsUpdate\\AU', valueName: 'NoAutoRebootWithLoggedOnUsers',
      type: 'REG_DWORD', kind: 'toggle', onData: 1, offData: 0 },
    { id: 'm-schedtime', scope: 'machine', cat: 'Windows Update',
      name: 'Scheduled install time (hour)',
      desc: 'Hour of day (0–23) for a scheduled Automatic Updates installation. Only applies when "Automatically download and schedule installation" is chosen above.',
      key: 'Software\\Policies\\Microsoft\\Windows\\WindowsUpdate\\AU', valueName: 'ScheduledInstallTime',
      type: 'REG_DWORD', kind: 'number', offData: 'delete', min: 0, max: 23 },
    { id: 'm-wuserver', scope: 'machine', cat: 'Windows Update',
      name: 'Intranet update service (WSUS server)',
      desc: 'URL of the internal WSUS server, e.g. http://wsus.knkptravels.com:8530. Leave Not Configured to use Microsoft Update.',
      key: 'Software\\Policies\\Microsoft\\Windows\\WindowsUpdate', valueName: 'WUServer',
      type: 'REG_SZ', kind: 'text', offData: 'delete', placeholder: 'http://wsus.knkptravels.com:8530' },
    { id: 'm-disablewuaccess', scope: 'machine', cat: 'Windows Update',
      name: 'Remove access to all Windows Update features',
      desc: 'Blocks access to Windows Update (Settings and the web site) on the computer. Use with care — users cannot check for updates at all.',
      key: 'Software\\Policies\\Microsoft\\Windows\\WindowsUpdate', valueName: 'DisableWindowsUpdateAccess',
      type: 'REG_DWORD', kind: 'toggle', onData: 1, offData: 0 },
    /* --- Machine: Windows Components --- */
    { id: 'm-consumer', scope: 'machine', cat: 'Windows Components',
      name: 'Turn off Microsoft consumer experiences',
      desc: 'Stops Windows suggesting third-party apps and content (e.g. suggested apps on Start) on company computers.',
      key: 'Software\\Policies\\Microsoft\\Windows\\CloudContent', valueName: 'DisableWindowsConsumerFeatures',
      type: 'REG_DWORD', kind: 'toggle', onData: 1, offData: 0 },
    { id: 'm-notoast', scope: 'machine', cat: 'Start Menu and Taskbar',
      name: 'Turn off toast notifications',
      desc: 'Hides toast (pop-up) notifications from apps on the computer.',
      key: 'Software\\Policies\\Microsoft\\Windows\\CurrentVersion\\PushNotifications', valueName: 'NoToastApplicationNotification',
      type: 'REG_DWORD', kind: 'toggle', onData: 1, offData: 0 },
    /* --- Machine: browser lockdown (Chrome.admx / Edge admx) --- */
    { id: 'm-chrome-safesearch', scope: 'machine', cat: 'Browser lockdown',
      name: 'Chrome: Force SafeSearch',
      desc: 'Forces SafeSearch on Google Search in Chrome. Needs the Chrome administrative templates in the Central Store to apply.',
      key: CHROME_KEY, valueName: 'ForceSafeSearch',
      type: 'REG_DWORD', kind: 'toggle', onData: 1, offData: 0 },
    { id: 'm-edge-safesearch', scope: 'machine', cat: 'Browser lockdown',
      name: 'Edge: Force SafeSearch',
      desc: 'Forces SafeSearch on Bing in Edge. Needs the Edge administrative templates in the Central Store to apply.',
      key: EDGE_KEY, valueName: 'ForceSafeSearch',
      type: 'REG_DWORD', kind: 'toggle', onData: 1, offData: 0 },
    /* --- User: System (System.admx) --- */
    { id: 'u-taskmgr', scope: 'user', cat: 'System',
      name: 'Remove Task Manager',
      desc: 'Removes Task Manager (Ctrl+Shift+Esc and the taskbar menu) for the user.',
      key: 'Software\\Microsoft\\Windows\\CurrentVersion\\Policies\\System', valueName: 'DisableTaskMgr',
      type: 'REG_DWORD', kind: 'toggle', onData: 1, offData: 0 },
    { id: 'u-regtools', scope: 'user', cat: 'System',
      name: 'Prevent access to registry editing tools',
      desc: 'Blocks regedit and regedt32 for the user. The user is also stopped from running .reg files silently.',
      key: 'Software\\Microsoft\\Windows\\CurrentVersion\\Policies\\System', valueName: 'DisableRegistryTools',
      type: 'REG_DWORD', kind: 'toggle', onData: 1, offData: 0 },
    { id: 'u-cmd', scope: 'user', cat: 'System',
      name: 'Prevent access to the command prompt',
      desc: 'Blocks cmd.exe for the user. Batch scripts (.bat / .cmd) still run — this only blocks the interactive prompt.',
      key: 'Software\\Policies\\Microsoft\\Windows\\System', valueName: 'DisableCMD',
      type: 'REG_DWORD', kind: 'toggle', onData: 1, offData: 0 },
    /* --- User: Start Menu and Taskbar / Control Panel --- */
    { id: 'u-norun', scope: 'user', cat: 'Start Menu and Taskbar',
      name: 'Remove Run menu from Start Menu',
      desc: 'Removes the Run command from the Start menu (Win+R still works unless the command prompt is also blocked).',
      key: 'Software\\Microsoft\\Windows\\CurrentVersion\\Policies\\Explorer', valueName: 'NoRun',
      type: 'REG_DWORD', kind: 'toggle', onData: 1, offData: 0 },
    { id: 'u-nocontrolpanel', scope: 'user', cat: 'Control Panel',
      name: 'Prohibit access to Control Panel and PC settings',
      desc: 'Blocks Control Panel and the Settings app for the user.',
      key: 'Software\\Microsoft\\Windows\\CurrentVersion\\Policies\\Explorer', valueName: 'NoControlPanel',
      type: 'REG_DWORD', kind: 'toggle', onData: 1, offData: 0 }
  ];
  /* Desktop Wallpaper style (Policies key, REG_SZ — the ADMX mapping):
   * 0 Center, 1 Tile, 2 Stretch, 3 Fit, 4 Fill, 5 Span. (The
   * Control Panel\Desktop key uses a different numbering — do not mix
   * them up.) */
  var WP_STYLES = [
    { v: '0', label: 'Center' }, { v: '1', label: 'Tile' },
    { v: '2', label: 'Stretch' }, { v: '3', label: 'Fit' },
    { v: '4', label: 'Fill' }, { v: '5', label: 'Span' }
  ];
  /* RestoreOnStartup (Chrome / Edge policy docs): 0 open the New Tab
   * page, 1 restore the last session, 4 open a list of URLs, 5 open a
   * list of URLs and restore the last session. */
  var STARTUP_CHOICES = [
    { v: 0, label: 'Open the New Tab page' },
    { v: 1, label: 'Restore the last session' },
    { v: 4, label: 'Open a list of URLs' },
    { v: 5, label: 'Open a list of URLs and restore the last session' }
  ];
  /* Registry value-type names (as used in GPO_CATALOG and in the
   * wallpaper / bookmark / homepage / proxy builders) -> the numeric
   * codes the settings API validates (adman_api.py _API_REG_TYPES).
   * The editor used to POST the string names and every save failed
   * with 400 ("entry type must be one of 1, 2, 3, 4, 7, 11"), so
   * buildScopePayload normalises every entry through
   * gpoRegTypeNum() (see want()) before it reaches the wire — no
   * POST to the settings endpoint may carry a string type. */
  var GPO_REG_TYPE_NUMBERS = {
    'REG_SZ': 1, 'REG_EXPAND_SZ': 2, 'REG_BINARY': 3, 'REG_DWORD': 4,
    'REG_MULTI_SZ': 7, 'REG_QWORD': 11
  };
  function gpoRegTypeNum(t) {
    if (typeof t === 'number') return t;
    var n = GPO_REG_TYPE_NUMBERS[String(t == null ? '' : t).trim().toUpperCase()];
    return n != null ? n : t;
  }

  /* Verified-settings text (2026-11-18): the save response carries
   * verified.settings as an ARRAY of {key, valueName, type, data}
   * entries — interpolating that array raw rendered
   * "[object Object],[object Object],..." in the success notice.
   * Format each entry as key\valueName (TYPE) and never stringify
   * an object, so the notice stays legible. */
  function gpoRegTypeName(t) {
    if (typeof t === 'string') return t;
    var names = { 1: 'REG_SZ', 2: 'REG_EXPAND_SZ', 3: 'REG_BINARY',
      4: 'REG_DWORD', 7: 'REG_MULTI_SZ', 11: 'REG_QWORD' };
    return names[t] || ('REG_' + t);
  }
  function gpoVerifiedValueText(v) {
    if (Array.isArray(v)) {
      if (!v.length) return '0 settings verified';
      return v.length + ' setting' + (v.length === 1 ? '' : 's') + ' verified (' +
        v.map(function (e) {
          if (e && typeof e === 'object') {
            return (e.key || '') + '\\' + (e.valueName || '') +
              (e.type != null ? ' (' + gpoRegTypeName(e.type) + ')' : '');
          }
          return String(e);
        }).join('; ') + ')';
    }
    if (v && typeof v === 'object') return JSON.stringify(v);
    return String(v);
  }

  /* Editor state (one GPO open at a time). */
  var GPO_ED = null;

  function gpoEntryKey(key, valueName) {
    return String(key || '').toLowerCase() + '\u0000' + String(valueName || '').toLowerCase();
  }
  function gpoEntryMap(entries) {
    var m = {};
    (entries || []).forEach(function (e) {
      if (e && e.key && e.valueName) m[gpoEntryKey(e.key, e.valueName)] = e;
    });
    return m;
  }
  function gpoEntryVal(map, key, valueName) {
    var e = map[gpoEntryKey(key, valueName)];
    return e ? e.data : undefined;
  }
  function gpoVerParts(g) {
    var vn = parseInt(g.versionNumber != null ? g.versionNumber : g.version, 10);
    if (isNaN(vn)) return { raw: null, user: null, computer: null };
    return {
      raw: vn,
      user: g.userVersion != null ? +g.userVersion : (vn & 0xffff),
      computer: g.computerVersion != null ? +g.computerVersion : ((vn >> 16) & 0xffff)
    };
  }
  function gpoVerLabel(g) {
    var p = gpoVerParts(g);
    if (p.raw == null) return '—';
    return 'v' + p.computer + '.' + p.user + ' (' + p.raw + ')';
  }
  function fmtSize(n) {
    n = +n;
    if (isNaN(n) || n < 0) return '—';
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
    return (n / (1024 * 1024)).toFixed(1) + ' MB';
  }
  function isValidUrl(s) {
    return /^https?:\/\/[^\/\s]+\.[^\/\s]+/i.test(String(s || '').trim());
  }

  /* ---------------------------------------------------------------- */
  /* GPO list                                                          */
  /* ---------------------------------------------------------------- */
  function renderGpos() {
    var c = $('#adm-content');
    setPageAction('Create GPO', '#adm-gpo-create');
    c.innerHTML = '<div id="adm-result"></div>' +
      '<div class="adm-notice">Create a GPO, link it to an OU (or the domain root) and open it to edit its settings. ' +
      'Settings are written to the GPO\'s SYSVOL files by the server and verified by re-reading them. ' +
      'The two default GPOs are read-only and cannot be deleted or edited here.</div>' +
      cardHtml('Create Group Policy object', '', '<form class="adm-form" id="adm-gpo-create">' +
      '<label>Display name<input name="display_name" required maxlength="100" placeholder="e.g. Company Policies"></label>' +
      '<button class="adm-btn adm-btn-primary" type="submit">Create GPO</button>' +
      '</form>') +
      '<div style="height:16px"></div>' +
      cardHtml('Link a GPO to an OU', '', '<form class="adm-form" id="adm-gpo-link">' +
      '<label>OU<select name="ou_dn" required><option value="">Loading OUs\u2026</option></select></label>' +
      '<label>GPO<select name="gpo_dn" required><option value="">Loading GPOs\u2026</option></select></label>' +
      '<label class="check"><input type="checkbox" name="enforced"> Enforced</label>' +
      '<label class="check"><input type="checkbox" name="disabled"> Disabled</label>' +
      '<button class="adm-btn adm-btn-primary" type="submit">Link GPO</button>' +
      '</form><p class="small muted">Tip: link at the domain root — <span class="mono">DC=Knkptravels,DC=com</span> — to apply a GPO to the whole domain.</p>') +
      '<div style="height:16px"></div>' +
      '<div id="adm-list"><p class="adm-loading">Loading&hellip;</p></div>';
    bindForm('#adm-gpo-create', function () {
      var f = $('#adm-gpo-create');
      return api('POST', '/gpos', { display_name: formVal(f, 'display_name') }).then(function (res) {
        $('#adm-result').innerHTML = resultBox(res, 'Create GPO');
        if (res.ok && res.data && res.data.ok) { f.reset(); renderGposList(); }
      });
    });
    bindForm('#adm-gpo-link', function () {
      var f = $('#adm-gpo-link');
      return api('POST', '/gpos/link', { ou_dn: formVal(f, 'ou_dn'), gpo_dn: formVal(f, 'gpo_dn'),
        enforced: !!f.querySelector('[name="enforced"]').checked,
        disabled: !!f.querySelector('[name="disabled"]').checked }).then(function (res) {
        $('#adm-result').innerHTML = resultBox(res, 'Link GPO');
        if (res.ok && res.data && res.data.ok) renderGposList();
      });
    });
    fillGpoLinkSelects();
    renderGposList();

    /* GET /list?type=gpos (new backend) with a fallback to the old
     * /directory?type=gpos. Link status comes from linked_ous when the
     * backend sends it, otherwise it is derived from the OU list's
     * gPLink values (real data either way). */
    function renderGposList() {
      var listBox = $('#adm-list');
      api('GET', '/list?type=gpos').then(function (res) {
        if (res.status === 404) return api('GET', '/directory?type=gpos');
        return res;
      }).then(function (res) {
        if (!res.ok) { listBox.innerHTML = '<div class="adm-notice err">' + esc(apiErr(res)) + '</div>'; return; }
        if (res.data.source) setTierSource(res.data.source);
        var rows = (res.data.entries || []).map(function (g) { return normGpo(g, {}); });
        api('GET', '/directory?type=ous').then(function (ores) {
          if (ores.ok) {
            var byGpo = {};
            (ores.data.entries || []).forEach(function (o) {
              (o.linked_gpos || []).forEach(function (lg) {
                var k = String(lg.dn || '').toLowerCase();
                if (!byGpo[k]) byGpo[k] = [];
                if (byGpo[k].indexOf(o.dn) === -1) byGpo[k].push(o.dn);
              });
            });
            rows.forEach(function (g) {
              if (!g.linked_ous.length) g.linked_ous = normLinkedOus(byGpo[g.dn.toLowerCase()] || []);
            });
          }
          renderGposRows(rows, res.data);
        }).catch(function () { renderGposRows(rows, res.data); });
      }).catch(function (e) { listBox.innerHTML = '<div class="adm-notice err">' + esc(e.message) + '</div>'; });
    }
    /* BROWSER-PROOF FIX (2026-11-17): linked_ous entries from the list
     * API are OBJECTS ({dn, name} — see _gpo_linked_ous in adman_api.py),
     * not plain strings, so rendering an entry raw produced
     * "[object Object]" in the Linked to column (and in the Unlink
     * prompt). The OU-derived fallback path pushes plain DN strings,
     * so both forms occur — normalise defensively everywhere a
     * linked OU is displayed or used as a DN. */
    function linkedOuText(e) {
      if (typeof e === 'string') return e;
      if (e && typeof e === 'object') return e.dn || e.name || e.ou || '';
      return e == null ? '' : String(e);
    }
    function normLinkedOus(list) {
      return (list || []).map(linkedOuText).filter(function (s) { return !!s; });
    }
    function normGpo(g, linkedMap) {
      var guid = g.guid || '';
      var dn = g.dn || (guid ? 'CN=' + guid + ',CN=Policies,CN=System,' + DOMAIN_ROOT_DN : '');
      return {
        display_name: g.display_name || g.displayName || '',
        guid: guid, dn: dn,
        sysvol_path: g.sysvol_path || g.sysvolPath || '',
        versionNumber: (g.versionNumber != null ? g.versionNumber : g.version),
        userVersion: g.userVersion, computerVersion: g.computerVersion,
        is_default: !!(g.is_default || g.isDefault),
        linked_ous: normLinkedOus(g.linked_ous || g.linkedOus || linkedMap[dn.toLowerCase()] || [])
      };
    }
    function renderGposRows(rows, data) {
      window._admGpos = rows;
      var listBox = $('#adm-list');
      var srcHtml = data.source ? sourceBadge(data.source, data.note) : '';
      if (!rows.length) {
        listBox.innerHTML = listCard('Group Policies', srcHtml, 0,
          '<p class="adm-empty">No GPOs found (GPO lists need live LDAP).</p>');
        return;
      }
      var html = rows.map(function (g, i) {
        var linked = normLinkedOus(g.linked_ous);
        var linkCell = linked.length
          ? '<div>' + badge(linked.length + (linked.length === 1 ? ' link' : ' links'), 'ok') + '</div>' +
            linked.slice(0, 2).map(function (dn) { return '<div class="mono small" style="word-break:break-all">' + esc(dn) + '</div>'; }).join('') +
            (linked.length > 2 ? '<div class="small muted">and ' + (linked.length - 2) + ' more&hellip;</div>' : '')
          : '<span class="muted small">Not linked</span>';
        return '<tr><td><div class="adm-cell-main">' + esc(g.display_name || '') + '</div>' +
          (g.is_default ? ' ' + badge('Default', 'off') : '') +
          '<div class="adm-cell-sub mono">' + esc(g.guid || '') + '</div>' +
          (g.sysvol_path ? '<div class="adm-cell-sub mono" style="word-break:break-all">' + esc(g.sysvol_path) + '</div>' : '') + '</td>' +
          '<td class="nowrap mono small">' + esc(gpoVerLabel(g)) + '</td>' +
          '<td>' + linkCell + '</td>' +
          '<td><div class="adm-row-actions">' +
          '<button class="adm-act" data-act="open" data-i="' + i + '">Open</button>' +
          '<button class="adm-act" data-act="link" data-i="' + i + '">Link</button>' +
          (linked.length ? '<button class="adm-act" data-act="unlink" data-i="' + i + '">Unlink</button>' : '') +
          (g.is_default ? '<span class="muted small">Protected</span>'
            : '<button class="adm-act adm-act-danger" data-act="delete" data-dn="' + esc(g.dn) + '">Delete</button>') +
          '</div></td></tr>';
      }).join('');
      listBox.innerHTML = listCard('Group Policies', srcHtml, rows.length,
        tableHtml(['Name', 'Version', 'Linked to', 'Actions'], html));
      $$('#adm-list [data-act]').forEach(function (btn) {
        btn.addEventListener('click', function () { gpoRowAction(btn); });
      });
    }
    function gpoRowAction(btn) {
      var act = btn.getAttribute('data-act');
      var i = +btn.getAttribute('data-i');
      var g = (window._admGpos || [])[i];
      if (act === 'open') { if (g) openGpoEditor(g); return; }
      if (act === 'link') {
        if (!g) return;
        btn.disabled = true;
        loadOuList().then(function () {
          if (_admOuListFailed || !_admOuList || !_admOuList.length) {
            toast('Could not load OUs from the server \u2014 reload the page to retry', true);
            btn.disabled = false;
            return;
          }
          openPickerModal({
            title: 'Link GPO',
            subtitle: (g.display_name || g.guid) + '  \u2014  ' + g.dn,
            selectLabel: 'OU to link to',
            submitLabel: 'Link GPO',
            showFilter: false,
            options: [{ value: '', label: 'Select an OU\u2026' }].concat(_admParentOptionList('link')),
            onCancel: function () { btn.disabled = false; },
            onPick: function (ou, close) {
              close();
              api('POST', '/gpos/link', { ou_dn: ou, gpo_dn: g.dn }).then(function (res) {
                if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, 'Link GPO');
                else toast('Linked to ' + ou);
                renderGposList();
              });
            }
          });
        });
        return;
      }
      if (act === 'unlink') {
        if (!g) return;
        var linked = normLinkedOus(g.linked_ous);
        if (!linked.length) return;
        btn.disabled = true;
        /* The modal's Unlink button IS the confirmation — no
         * window.confirm. The OU is picked from the GPO's actual
         * links (never typed). */
        openPickerModal({
          title: 'Unlink GPO',
          subtitle: (g.display_name || g.guid) + '  \u2014  ' + g.dn,
          selectLabel: 'OU to unlink from',
          submitLabel: 'Unlink',
          showFilter: false,
          options: linked.map(function (d) {
            return { value: d, label: linkedOuText(d) };
          }),
          onCancel: function () { btn.disabled = false; },
          onPick: function (ouDn, close) {
            close();
            api('POST', '/gpos/unlink', { ou_dn: ouDn, gpo_dn: g.dn }).then(function (res) {
              if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, 'Unlink GPO');
              else toast('GPO unlinked from ' + ouDn);
              renderGposList();
            });
          }
        });
        return;
      }
      if (act === 'delete') {
        var dn = btn.getAttribute('data-dn');
        if (!confirmDelete('Group Policy object (the SYSVOL files, if any, are NOT deleted by this)', dn)) return;
        btn.disabled = true;
        api('POST', '/gpos/delete', { dn: dn }).then(function (res) {
          if (!res.ok || (res.data && res.data.ok === false)) renderFailure(res, 'Delete GPO');
          else toast('Deleted ' + dn);
          renderGposList();
        });
      }
    }
  }

  /* ---------------------------------------------------------------- */
  /* GPO settings editor                                               */
  /* ---------------------------------------------------------------- */
  function openGpoEditor(row) {
    var c = $('#adm-content');
    c.innerHTML = '<p class="adm-loading">Loading settings for ' + esc(row.display_name || row.guid) + '&hellip;</p>';
    api('GET', '/gpos/' + encodeURIComponent(row.guid) + '/settings').then(function (res) {
      if (!res.ok) {
        var msg = res.status === 404
          ? 'The GPO settings API is not deployed yet (GET /gpos/' + row.guid + '/settings returned 404). The GPO list still works; the editor will be available once the settings backend lands.'
          : 'Could not load GPO settings: ' + apiErr(res);
        c.innerHTML = '<button class="adm-btn" type="button" id="gpo-back-top">&larr; Back to Group Policies</button>' +
          '<div style="height:12px"></div><div class="adm-notice err">' + esc(msg) + '</div>';
        var b = $('#gpo-back-top');
        if (b) b.addEventListener('click', function () { renderGpos(); });
        return;
      }
      var d = res.data || {};
      GPO_ED = {
        row: row, guid: row.guid, displayName: d.displayName || row.display_name || '',
        isDefault: !!row.is_default,
        settings: d,
        base: { machine: gpoEntryMap(d.machine), user: gpoEntryMap(d.user) },
        scope: 'machine', search: '', files: [], filesError: '', admx: null, admxError: '',
        notice: '', saving: false, model: null, snap: ''
      };
      GPO_ED.model = buildGpoModel(GPO_ED);
      GPO_ED.snap = JSON.stringify(GPO_ED.model);
      renderGpoEditor();
      loadGpoFiles();
      loadGpoAdmx();
    }).catch(function (e) {
      c.innerHTML = '<div class="adm-notice err">' + esc('Could not load GPO settings: ' + e.message) + '</div>';
    });
  }
  function loadGpoFiles() {
    if (!GPO_ED) return;
    api('GET', '/gpos/' + encodeURIComponent(GPO_ED.guid) + '/files').then(function (res) {
      if (!GPO_ED) return;
      if (!res.ok) {
        GPO_ED.filesError = res.status === 404
          ? 'The GPO files API is not deployed yet.'
          : apiErr(res);
      } else {
        GPO_ED.files = (res.data && res.data.files) || [];
        GPO_ED.filesError = '';
      }
      renderGpoFiles();
    }).catch(function (e) { if (GPO_ED) { GPO_ED.filesError = e.message; renderGpoFiles(); } });
  }
  function loadGpoAdmx() {
    if (!GPO_ED) return;
    api('GET', '/admx').then(function (res) {
      if (!GPO_ED) return;
      if (!res.ok) {
        GPO_ED.admxError = res.status === 404
          ? 'ADMX status is not available yet — the settings API has not been deployed.'
          : apiErr(res);
      } else {
        GPO_ED.admx = res.data || {};
        GPO_ED.admxError = '';
      }
      renderGpoAdmx();
    }).catch(function (e) { if (GPO_ED) { GPO_ED.admxError = e.message; renderGpoAdmx(); } });
  }

  /* Build the editable model from the server's current entries. */
  function buildGpoModel(ed) {
    var m = { entries: {}, wp: null, bm: null, net: null, proxy: null };
    GPO_CATALOG.forEach(function (e) {
      var v = gpoEntryVal(ed.base[e.scope], e.key, e.valueName);
      m.entries[e.id] = entryState(e, v);
    });
    /* Wallpaper (User). */
    var wpPath = gpoEntryVal(ed.base.user, WP_KEY, 'Wallpaper');
    var wpStyle = gpoEntryVal(ed.base.user, WP_KEY, 'WallpaperStyle');
    var wpLock = gpoEntryVal(ed.base.user, WP_LOCK_KEY, 'NoChangingWallpaper');
    m.wp = {
      state: wpPath !== undefined ? 'enabled' : (wpLock !== undefined && +wpLock === 1 ? 'disabled' : 'notconfigured'),
      path: wpPath !== undefined ? String(wpPath) : '',
      style: wpStyle !== undefined ? String(wpStyle) : '4',
      prevent: wpLock !== undefined && +wpLock === 1
    };
    /* Managed bookmarks (Machine, Chrome + Edge). */
    m.bm = {
      chrome: bmState(gpoEntryVal(ed.base.machine, CHROME_KEY, 'ManagedBookmarks')),
      edge: bmState(gpoEntryVal(ed.base.machine, EDGE_KEY, 'ManagedFavorites')),
      sameEdge: false
    };
    /* Homepage + startup (Machine, Chrome + Edge). */
    m.net = {
      chrome: netState(ed.base.machine, CHROME_KEY),
      edge: netState(ed.base.machine, EDGE_KEY)
    };
    /* Proxy (User). */
    var pe = gpoEntryVal(ed.base.user, PROXY_KEY, 'ProxyEnable');
    m.proxy = {
      state: pe === undefined ? 'notconfigured' : (+pe === 1 ? 'enabled' : 'disabled'),
      server: gpoEntryVal(ed.base.user, PROXY_KEY, 'ProxyServer') || '',
      override: gpoEntryVal(ed.base.user, PROXY_KEY, 'ProxyOverride') || ''
    };
    return m;
  }
  function entryState(e, v) {
    if (v === undefined) return { state: 'notconfigured', data: defaultEntryData(e) };
    if (e.kind === 'toggle') {
      if (String(v) === String(e.onData)) return { state: 'enabled', data: undefined };
      if (e.offData !== 'delete' && String(v) === String(e.offData)) return { state: 'disabled', data: undefined };
      return { state: (+v === 0 ? 'disabled' : 'enabled'), data: undefined };
    }
    return { state: 'enabled', data: v };
  }
  function defaultEntryData(e) {
    if (e.kind === 'number') return e.min != null ? e.min : 0;
    if (e.kind === 'choice') return e.choices && e.choices.length ? e.choices[0].v : 0;
    if (e.kind === 'list') return [];
    return '';
  }
  function bmState(v) {
    if (v === undefined) return { state: 'notconfigured', rows: [] };
    var rows = [];
    try {
      var arr = JSON.parse(String(v));
      if (Array.isArray(arr)) rows = arr.filter(function (r) { return r && r.name && r.url; })
        .map(function (r) { return { name: String(r.name), url: String(r.url) }; });
    } catch (_) { rows = []; }
    return { state: 'enabled', rows: rows };
  }
  function netState(map, key) {
    var home = gpoEntryVal(map, key, 'HomepageLocation');
    var ntp = gpoEntryVal(map, key, 'HomepageIsNewTabPage');
    var startup = gpoEntryVal(map, key, 'RestoreOnStartup');
    var urls = gpoEntryVal(map, key, 'RestoreOnStartupURLs');
    var any = home !== undefined || ntp !== undefined || startup !== undefined || urls !== undefined;
    return {
      state: any ? 'enabled' : 'notconfigured',
      home: home !== undefined ? String(home) : '',
      isNtp: ntp !== undefined && +ntp === 1,
      startup: startup !== undefined ? +startup : 0,
      urls: Array.isArray(urls) ? urls.map(String) : []
    };
  }
  function gpoDirty() {
    return !!GPO_ED && JSON.stringify(GPO_ED.model) !== GPO_ED.snap;
  }

  /* --- editor rendering --- */
  function renderGpoEditor() {
    var ed = GPO_ED;
    if (!ed) return;
    var c = $('#adm-content');
    var s = ed.settings || {};
    var ver = gpoVerLabel({
      versionNumber: s.versionNumber != null ? s.versionNumber : ed.row.versionNumber,
      userVersion: s.userVersion != null ? s.userVersion : ed.row.userVersion,
      computerVersion: s.computerVersion != null ? s.computerVersion : ed.row.computerVersion });
    var html = '';
    html += '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:12px">' +
      '<button class="adm-btn" type="button" data-gpo="back">&larr; Back to Group Policies</button>' +
      '<span class="adm-badge ' + (ed.isDefault ? 'adm-badge-off' : 'adm-badge-info') + '">' +
      (ed.isDefault ? 'Default GPO — read-only' : 'Group Policy') + '</span>' +
      '<span class="small muted">Version ' + esc(ver) + '</span>' +
      '<span class="small muted mono" style="word-break:break-all">' + esc(ed.guid) + '</span></div>';
    html += '<h2 class="font-headline-sm text-headline-sm text-on-surface" style="margin:0 0 4px">' +
      esc(ed.displayName || ed.guid) + '</h2>';
    html += '<p class="font-body-sm text-body-sm text-on-surface-variant" style="margin:0 0 16px">Edit this GPO\'s settings. ' +
      'Changes are saved to SYSVOL by the server and verified by re-reading the files.</p>';
    if (ed.isDefault) {
      html += '<div class="adm-notice"><strong>Read-only:</strong> this is one of the two default GPOs (Default Domain Policy / Default Domain Controllers Policy). ' +
        'Its settings are shown for reference only and cannot be changed from Enterprise One.</div>';
    }
    if (ed.notice) html += '<div class="adm-notice ok">' + ed.notice + '</div>';
    if (s.machine_pol_exists === false || s.user_pol_exists === false) {
      html += '<div class="adm-notice">' +
        (s.machine_pol_exists === false ? 'No Machine Registry.pol exists yet — saving Machine settings will create it. ' : '') +
        (s.user_pol_exists === false ? 'No User Registry.pol exists yet — saving User settings will create it.' : '') +
        (s.gpt_ini_version != null ? ' GPT.INI version: ' + esc(String(s.gpt_ini_version)) + '.' : '') + '</div>';
    }
    /* Scope tabs. */
    html += '<div class="adm-tabs" role="tablist">' +
      '<button type="button" role="tab" data-gpo="tab" data-scope="machine" class="' + (ed.scope === 'machine' ? 'active' : '') + '">Computer Configuration' + (scopeDirty('machine') ? ' •' : '') + '</button>' +
      '<button type="button" role="tab" data-gpo="tab" data-scope="user" class="' + (ed.scope === 'user' ? 'active' : '') + '">User Configuration' + (scopeDirty('user') ? ' •' : '') + '</button>' +
      '</div>';
    html += '<div id="gpo-scope-machine"' + (ed.scope === 'machine' ? '' : ' hidden') + '>' +
      gpoScopeHtml('machine') + '</div>';
    html += '<div id="gpo-scope-user"' + (ed.scope === 'user' ? '' : ' hidden') + '>' +
      gpoScopeHtml('user') + '</div>';
    /* Files panel (both scopes). */
    html += '<div style="height:16px"></div>' +
      cardHtml('GPO files (SYSVOL)', 'Files stored in this GPO\'s SYSVOL folder. Uploads go here too.',
        '<div id="gpo-files"><p class="adm-loading">Loading files&hellip;</p></div>');
    /* Sticky save bar. */
    html += '<div class="adm-savebar">' +
      '<span class="adm-dirty" data-gpo-dirty>' + (gpoDirty() ? '● Unsaved changes' : 'No unsaved changes') + '</span>' +
      '<span style="flex:1"></span>' +
      '<button class="adm-btn" type="button" data-gpo="discard"' + (gpoDirty() && !ed.isDefault ? '' : ' disabled') + '>Discard changes</button>' +
      '<button class="adm-btn adm-btn-primary" type="button" data-gpo="save"' + (ed.isDefault || ed.saving ? ' disabled' : '') + '>' +
      (ed.saving ? 'Saving…' : 'Save ' + (ed.scope === 'machine' ? 'Computer' : 'User') + ' settings') + '</button>' +
      '</div>';
    c.innerHTML = html;
    renderGpoFiles();
    renderGpoAdmx();
    bindGpoEditor(c);
  }
  function scopeDirty(scope) {
    if (!GPO_ED) return false;
    try {
      var cur = JSON.stringify(scopeModel(GPO_ED.model, scope));
      var old = JSON.parse(GPO_ED.snap);
      return cur !== JSON.stringify(scopeModel(old, scope));
    } catch (_) { return false; }
  }
  function scopeModel(m, scope) {
    var out = { entries: {} };
    GPO_CATALOG.forEach(function (e) { if (e.scope === scope) out.entries[e.id] = m.entries[e.id]; });
    if (scope === 'machine') { out.bm = m.bm; out.net = m.net; }
    if (scope === 'user') { out.wp = m.wp; out.proxy = m.proxy; }
    return out;
  }

  function gpoScopeHtml(scope) {
    var ed = GPO_ED;
    var dis = ed.isDefault ? ' disabled' : '';
    var html = '';
    if (scope === 'user') html += gpoWallpaperHtml(dis);
    if (scope === 'machine') html += gpoBookmarksHtml(dis);
    html += gpoInternetHtml(scope, dis);
    html += '<div style="height:16px"></div>' +
      cardHtml('Administrative Templates',
        'Searchable settings from the built-in Administrative Templates. Each setting is stored as the registry value shown under its name.',
        '<div style="margin-bottom:12px"><input class="adm-input" id="gpo-tree-search" type="search" placeholder="Search settings, e.g. task manager, wallpaper, updates…" value="' + esc(ed.search) + '" style="width:100%;max-width:420px"></div>' +
        '<div id="gpo-tree">' + gpoTreeHtml(scope) + '</div>');
    return html;
  }
  function segHtml(group, state, dis) {
    var states = [['enabled', 'Enabled'], ['disabled', 'Disabled'], ['notconfigured', 'Not Configured']];
    return '<div class="adm-seg" role="group">' + states.map(function (st) {
      return '<button type="button" data-gpo="seg" data-group="' + esc(group) + '" data-state="' + st[0] + '"' +
        (state === st[0] ? ' class="active"' : '') + dis + '>' + st[1] + '</button>';
    }).join('') + '</div>';
  }
  function regLine(key, valueName, type) {
    return '<div class="mono small muted" style="word-break:break-all">' + esc(key) + ' \\ ' + esc(valueName) + ' (' + esc(type) + ')</div>';
  }

  /* --- Wallpaper section (User scope) --- */
  function gpoWallpaperHtml(dis) {
    var ed = GPO_ED;
    var wp = ed.model.wp;
    /* Path/style are only meaningful while Enabled; the "prevent
     * changing" checkbox still applies while Disabled (it writes
     * NoChangingWallpaper = 1), but never while Not Configured. */
    var disVal = dis + (wp.state === 'enabled' ? '' : ' disabled');
    var disPrevent = dis + (wp.state === 'notconfigured' ? ' disabled' : '');
    var html = cardHtml('Desktop Wallpaper — ' + (ed.displayName || ed.guid),
      'Sets the desktop wallpaper for every user this GPO applies to, and can stop users changing it. The image must live in this GPO\'s SYSVOL folder — upload it here and the UNC path is filled in for you.',
      segHtml('wp', wp.state, dis) +
      '<div data-gpo-val="wp"' + (wp.state === 'enabled' ? '' : ' hidden') + '>' +
      '<label class="adm-field">Wallpaper image (UNC path)<input class="adm-input" type="text" data-gpo-field="wp-path" value="' + esc(wp.path) + '" placeholder="\\\\knkptravels.com\\SysVol\\knkptravels.com\\Policies\\{GUID}\\User\\wallpaper.jpg"' + disVal + '></label>' +
      '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:8px 0">' +
      '<input type="file" id="gpo-wp-file" accept="image/*" style="display:none"' + disVal + '>' +
      '<button class="adm-btn" type="button" data-gpo="wp-upload"' + disVal + '>Upload wallpaper image…</button>' +
      '<span class="small muted">JPG, PNG or BMP. Uploaded to this GPO\'s User folder in SYSVOL.</span></div>' +
      '<div id="gpo-wp-uploaded" class="small"></div>' +
      '<label class="adm-field">Wallpaper style<select class="adm-input" data-gpo-field="wp-style"' + disVal + '>' +
      WP_STYLES.map(function (s) { return '<option value="' + s.v + '"' + (wp.style === s.v ? ' selected' : '') + '>' + s.label + '</option>'; }).join('') +
      '</select></label></div>' +
      '<label class="adm-check"><input type="checkbox" data-gpo-field="wp-prevent"' + (wp.prevent ? ' checked' : '') + disPrevent + '> Prevent users changing the wallpaper <span class="small muted">(NoChangingWallpaper = 1)</span></label>' +
      regLine(WP_KEY, 'Wallpaper / WallpaperStyle', 'REG_SZ') +
      regLine(WP_LOCK_KEY, 'NoChangingWallpaper', 'REG_DWORD'));
    return html;
  }

  /* --- Bookmarks section (Machine scope) --- */
  function gpoBookmarksHtml(dis) {
    var ed = GPO_ED;
    var bm = ed.model.bm;
    var inner = '<div id="gpo-admx"><p class="adm-loading small">Checking Central Store ADMX status…</p></div>';
    inner += gpoBookmarkListHtml('chrome', 'Chrome — ManagedBookmarks', dis);
    inner += '<label class="adm-check"><input type="checkbox" data-gpo-field="bm-same"' + (bm.sameEdge ? ' checked' : '') + dis + '> Use the same list for Edge</label>';
    if (!bm.sameEdge) inner += gpoBookmarkListHtml('edge', 'Edge — ManagedFavorites', dis);
    inner += regLine(CHROME_KEY, 'ManagedBookmarks', 'REG_SZ (JSON)') +
      regLine(EDGE_KEY, 'ManagedFavorites', 'REG_SZ (JSON)');
    return cardHtml('Managed bookmarks — ' + (ed.displayName || ed.guid),
      'Bookmarks pushed to Chrome (ManagedBookmarks) and Edge (ManagedFavorites) on every computer this GPO applies to. The bookmark list comes from Manish — add the names and URLs here.',
      inner);
  }
  function gpoBookmarkListHtml(browser, title, dis) {
    var ed = GPO_ED;
    var list = ed.model.bm[browser];
    var disVal = dis + (list.state === 'enabled' ? '' : ' disabled');
    var rows = list.rows.map(function (r, i) {
      return '<div class="adm-bm-row">' +
        '<input class="adm-input" type="text" placeholder="Name" value="' + esc(r.name) + '" data-gpo-field="bm-' + browser + '-name" data-i="' + i + '"' + disVal + '>' +
        '<input class="adm-input" type="url" placeholder="https://…" value="' + esc(r.url) + '" data-gpo-field="bm-' + browser + '-url" data-i="' + i + '"' + disVal + '>' +
        '<button class="adm-btn" type="button" data-gpo="bm-del" data-browser="' + browser + '" data-i="' + i + '" title="Remove bookmark"' + disVal + '>✕</button></div>';
    }).join('');
    return '<div style="margin-top:12px"><div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">' +
      '<strong>' + esc(title) + '</strong>' + segHtml('bm-' + browser, list.state, dis) + '</div>' +
      '<div data-gpo-val="bm-' + browser + '"' + (list.state === 'enabled' ? '' : ' hidden') + '>' +
      (rows || '<p class="small muted">No bookmarks yet — add the first one below.</p>') +
      '<button class="adm-btn" type="button" data-gpo="bm-add" data-browser="' + browser + '"' + disVal + '>+ Add bookmark</button></div></div>';
  }
  function renderGpoAdmx() {
    var box = $('#gpo-admx');
    if (!box || !GPO_ED) return;
    var ed = GPO_ED;
    if (ed.admxError) { box.innerHTML = '<div class="adm-notice">' + esc(ed.admxError) + '</div>'; return; }
    if (!ed.admx) return;
    var a = ed.admx;
    var lines = [];
    lines.push('<strong>Central Store:</strong> ' + (a.exists ? 'found' : 'not found') + (a.path ? ' — <span class="mono small" style="word-break:break-all">' + esc(a.path) + '</span>' : ''));
    lines.push('<strong>Chrome ADMX:</strong> ' + (a.chrome_admx ? 'installed' : 'not installed'));
    lines.push('<strong>Edge ADMX:</strong> ' + (a.edge_admx ? 'installed' : 'not installed'));
    var note = '';
    if (a.exists === false) note = 'The Central Store (PolicyDefinitions) was not found — Chrome and Edge policies will not apply until the ADMX files are installed on the domain controller.';
    else if (!a.chrome_admx || !a.edge_admx) note = 'The ' + (!a.chrome_admx ? 'Chrome' : '') + (!a.chrome_admx && !a.edge_admx ? ' and ' : '') + (!a.edge_admx ? 'Edge' : '') + ' administrative template' + ((!a.chrome_admx && !a.edge_admx) ? 's are' : ' is') + ' not installed in the Central Store. The values below are still saved in the GPO, but the browser will ignore them until its ADMX files are added.';
    box.innerHTML = '<div class="adm-notice' + (note ? '' : ' ok') + '">' + lines.join('<br>') +
      (note ? '<br>' + esc(note) : '') + '</div>';
  }

  /* --- Internet enforcement section --- */
  function gpoInternetHtml(scope, dis) {
    var ed = GPO_ED;
    var inner = '';
    if (scope === 'machine') {
      inner += gpoBrowserNetHtml('chrome', 'Chrome', dis);
      inner += gpoBrowserNetHtml('edge', 'Edge', dis);
    } else {
      var p = ed.model.proxy;
      var disVal = dis + (p.state === 'enabled' ? '' : ' disabled');
      inner += '<div style="margin-top:12px"><div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">' +
        '<strong>Proxy</strong>' + segHtml('proxy', p.state, dis) + '</div>' +
        '<div data-gpo-val="proxy"' + (p.state === 'enabled' ? '' : ' hidden') + '>' +
        '<label class="adm-field">Proxy server<input class="adm-input" type="text" data-gpo-field="proxy-server" value="' + esc(p.server) + '" placeholder="proxy.knkptravels.com:8080"' + disVal + '></label>' +
        '<label class="adm-field">Bypass proxy for (semicolon-separated)<input class="adm-input" type="text" data-gpo-field="proxy-override" value="' + esc(p.override) + '" placeholder="*.knkptravels.com;10.0.0.0/8"' + disVal + '></label></div>' +
        regLine(PROXY_KEY, 'ProxyEnable / ProxyServer / ProxyOverride', 'REG_DWORD / REG_SZ') + '</div>';
    }
    return cardHtml('Internet enforcement — browser lockdown',
      'This section locks the browser down: it forces the homepage, the startup pages and SafeSearch, and (User scope) the proxy. ' +
      'It does NOT block websites — true site blocking needs a web filter, which is a separate decision.',
      inner);
  }
  function gpoBrowserNetHtml(browser, label, dis) {
    var ed = GPO_ED;
    var n = ed.model.net[browser];
    var key = browser === 'chrome' ? CHROME_KEY : EDGE_KEY;
    /* Homepage/startup fields are only meaningful while Enabled;
     * the homepage URL also stays disabled while "New Tab page" is
     * on (it is ignored then, same silent-drop trap). */
    var disVal = dis + (n.state === 'enabled' ? '' : ' disabled');
    var disHome = disVal + (n.isNtp ? ' disabled' : '');
    var html = '<div style="margin-top:12px"><div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">' +
      '<strong>' + esc(label) + ' homepage &amp; startup</strong>' + segHtml('net-' + browser, n.state, dis) + '</div>' +
      '<div data-gpo-val="net-' + browser + '"' + (n.state === 'enabled' ? '' : ' hidden') + '>' +
      '<label class="adm-check"><input type="checkbox" data-gpo-field="net-' + browser + '-ntp"' + (n.isNtp ? ' checked' : '') + disVal + '> Homepage is the New Tab page (ignores the URL below)</label>' +
      '<label class="adm-field">Homepage URL<input class="adm-input" type="url" data-gpo-field="net-' + browser + '-home" value="' + esc(n.home) + '" placeholder="https://www.knkptravels.com"' + disHome + '></label>' +
      '<label class="adm-field">On startup<select class="adm-input" data-gpo-field="net-' + browser + '-startup"' + disVal + '>' +
      STARTUP_CHOICES.map(function (s) { return '<option value="' + s.v + '"' + (n.startup === s.v ? ' selected' : '') + '>' + s.label + '</option>'; }).join('') +
      '</select></label>' +
      '<div data-gpo-val="net-' + browser + '-urls"' + ((n.startup === 4 || n.startup === 5) ? '' : ' hidden') + '>' +
      '<label class="adm-field">Startup URLs (one per line)<textarea class="adm-input" rows="3" data-gpo-field="net-' + browser + '-urls"' + disVal + '>' + esc(n.urls.join('\n')) + '</textarea></label></div>' +
      regLine(key, 'HomepageLocation / HomepageIsNewTabPage / RestoreOnStartup / RestoreOnStartupURLs', 'REG_SZ / REG_DWORD / REG_MULTI_SZ') +
      '</div></div>';
    return html;
  }

  /* --- Administrative Templates tree --- */
  function gpoTreeHtml(scope) {
    var ed = GPO_ED;
    var q = (ed.search || '').trim().toLowerCase();
    var entries = GPO_CATALOG.filter(function (e) { return e.scope === scope; });
    var cats = [];
    entries.forEach(function (e) {
      if (cats.indexOf(e.cat) === -1) cats.push(e.cat);
    });
    var out = '';
    cats.forEach(function (cat) {
      var list = entries.filter(function (e) { return e.cat === cat; })
        .filter(function (e) {
          return !q || (e.name + ' ' + e.desc + ' ' + e.cat).toLowerCase().indexOf(q) !== -1;
        });
      if (!list.length) return;
      out += '<div class="adm-cat">' + esc(cat) + '</div>';
      list.forEach(function (e) { out += gpoSettingHtml(e); });
    });
    if (!out) out = '<p class="adm-empty">No settings match "' + esc(ed.search) + '".</p>';
    return out;
  }
  function gpoSettingHtml(e) {
    var ed = GPO_ED;
    var st = ed.model.entries[e.id];
    var dis = ed.isDefault ? ' disabled' : '';
    /* Value fields are only editable while the setting is Enabled.
     * In any other state the save payload ignores the staged value
     * (Not Configured removes it, Disabled writes offData), so an
     * editable field there let typed values silently vanish on
     * save while the dirty dot claimed there were changes. */
    var disVal = dis + (st.state === 'enabled' ? '' : ' disabled');
    var html = '<div class="adm-setting" data-gpo-setting="' + esc(e.id) + '">' +
      '<div class="adm-setting-head"><div><div class="adm-cell-main">' + esc(e.name) + '</div>' +
      '<div class="small muted">' + esc(e.desc) + '</div>' +
      regLine(e.key, e.valueName, e.type) + '</div>' +
      segHtml('entry:' + e.id, st.state, dis) + '</div>';
    if (e.kind !== 'toggle') {
      html += '<div class="adm-setting-val" data-gpo-val="entry:' + e.id + '"' + (st.state === 'enabled' ? '' : ' hidden') + '>' +
        gpoValueEditorHtml(e, st.data, disVal) + '</div>';
    }
    html += '</div>';
    return html;
  }
  function gpoValueEditorHtml(e, data, dis) {
    if (e.kind === 'text') {
      return '<input class="adm-input" type="text" data-gpo-field="entry:' + esc(e.id) + '" value="' + esc(data == null ? '' : data) + '" placeholder="' + esc(e.placeholder || '') + '"' + dis + '>';
    }
    if (e.kind === 'number') {
      return '<input class="adm-input" type="number" data-gpo-field="entry:' + esc(e.id) + '" value="' + esc(data == null ? '' : data) + '"' +
        (e.min != null ? ' min="' + e.min + '"' : '') + (e.max != null ? ' max="' + e.max + '"' : '') + dis + '>';
    }
    if (e.kind === 'choice') {
      var opts = (e.choices || []).map(function (ch) {
        return '<option value="' + ch.v + '"' + (data != null && +data === +ch.v ? ' selected' : '') + '>' + esc(ch.label) + '</option>';
      }).join('');
      if (data != null && !(e.choices || []).some(function (ch) { return +ch.v === +data; })) {
        opts = '<option value="' + esc(data) + '" selected>Current value: ' + esc(data) + '</option>' + opts;
      }
      return '<select class="adm-input" data-gpo-field="entry:' + esc(e.id) + '"' + dis + '>' + opts + '</select>';
    }
    if (e.kind === 'list') {
      var val = Array.isArray(data) ? data.join('\n') : String(data == null ? '' : data);
      return '<textarea class="adm-input" rows="3" data-gpo-field="entry:' + esc(e.id) + '"' + dis + '>' + esc(val) + '</textarea>';
    }
    return '';
  }

  /* --- GPO files panel --- */
  function renderGpoFiles() {
    var box = $('#gpo-files');
    if (!box || !GPO_ED) return;
    var ed = GPO_ED;
    if (ed.filesError) {
      box.innerHTML = '<div class="adm-notice">' + esc(ed.filesError) + '</div>';
      return;
    }
    if (!ed.files.length) {
      box.innerHTML = '<p class="adm-empty">No files in this GPO\'s SYSVOL folder yet. Upload a wallpaper image above, or add files from a domain machine.</p>';
      return;
    }
    var html = ed.files.map(function (f) {
      return '<tr><td><div class="adm-cell-main">' + esc(f.name || '') + '</div></td>' +
        '<td>' + esc(f.scope || '') + '</td>' +
        '<td class="nowrap">' + esc(fmtSize(f.size)) + '</td>' +
        '<td class="mono small" style="word-break:break-all">' + esc(f.unc_path || '') + '</td></tr>';
    }).join('');
    box.innerHTML = tableHtml(['File', 'Scope', 'Size', 'SYSVOL path (UNC)'], html);
  }

  /* --- editor events (delegated on #adm-content) --- */
  /* Listeners live on the container itself, so they survive the
   * innerHTML re-renders — attach them exactly once. */
  function bindGpoEditor(c) {
    if (c._gpoBound) return;
    c._gpoBound = true;
    c.addEventListener('click', function (e) {
      var t = e.target && e.target.closest ? e.target.closest('[data-gpo]') : null;
      if (!t || !GPO_ED) return;
      var act = t.getAttribute('data-gpo');
      if (act === 'back') { GPO_ED = null; renderGpos(); return; }
      if (act === 'tab') {
        GPO_ED.scope = t.getAttribute('data-scope');
        renderGpoEditor();
        return;
      }
      if (act === 'seg') {
        if (GPO_ED.isDefault || t.disabled) return;
        setGpoSeg(t.getAttribute('data-group'), t.getAttribute('data-state'));
        return;
      }
      if (act === 'save') { saveGpoScope(); return; }
      if (act === 'discard') {
        if (!window.confirm('Discard all unsaved changes to this GPO?')) return;
        GPO_ED.model = buildGpoModel(GPO_ED);
        GPO_ED.snap = JSON.stringify(GPO_ED.model);
        renderGpoEditor();
        return;
      }
      if (act === 'wp-upload') {
        var f = $('#gpo-wp-file');
        if (f) f.click();
        return;
      }
      if (act === 'bm-add') { bmAdd(t.getAttribute('data-browser')); return; }
      if (act === 'bm-del') { bmDel(t.getAttribute('data-browser'), +t.getAttribute('data-i')); return; }
    });
    c.addEventListener('input', function (e) {
      var t = e.target;
      if (!t || !GPO_ED) return;
      if (t.id === 'gpo-tree-search') {
        GPO_ED.search = t.value;
        var tree = $('#gpo-tree');
        if (tree) tree.innerHTML = gpoTreeHtml(GPO_ED.scope);
        return;
      }
      var field = t.getAttribute ? t.getAttribute('data-gpo-field') : null;
      if (field) gpoFieldInput(field, t);
    });
    c.addEventListener('change', function (e) {
      var t = e.target;
      if (!t || !GPO_ED) return;
      if (t.id === 'gpo-wp-file') { uploadWallpaper(t); return; }
      var field = t.getAttribute ? t.getAttribute('data-gpo-field') : null;
      if (field) gpoFieldInput(field, t);
    });
  }
  function setGpoSeg(group, state) {
    var ed = GPO_ED;
    var m = ed.model;
    if (group.indexOf('entry:') === 0) {
      var id = group.slice(6);
      if (m.entries[id]) m.entries[id].state = state;
    } else if (group === 'wp') m.wp.state = state;
    else if (group === 'bm-chrome') m.bm.chrome.state = state;
    else if (group === 'bm-edge') m.bm.edge.state = state;
    else if (group === 'net-chrome') m.net.chrome.state = state;
    else if (group === 'net-edge') m.net.edge.state = state;
    else if (group === 'proxy') m.proxy.state = state;
    if (state === 'notconfigured') {
      /* Not Configured means "remove this value": drop the staged
       * value as well, so the dirty indicator cannot claim a change
       * that the save would silently discard (the value box is
       * being hidden anyway, so a full re-render costs no focus). */
      if (group.indexOf('entry:') === 0) {
        var ent = null;
        GPO_CATALOG.forEach(function (e) { if (e.id === group.slice(6)) ent = e; });
        if (ent && m.entries[ent.id]) m.entries[ent.id].data = defaultEntryData(ent);
      } else if (group === 'wp') { m.wp.path = ''; m.wp.style = '4'; m.wp.prevent = false; }
      else if (group === 'bm-chrome') m.bm.chrome.rows = [];
      else if (group === 'bm-edge') m.bm.edge.rows = [];
      else if (group === 'net-chrome' || group === 'net-edge') {
        var nb = group === 'net-chrome' ? 'chrome' : 'edge';
        m.net[nb].home = ''; m.net[nb].isNtp = false; m.net[nb].startup = 0; m.net[nb].urls = [];
      }
      else if (group === 'proxy') { m.proxy.server = ''; m.proxy.override = ''; }
      renderGpoEditor();
      return;
    }
    /* Update the segmented buttons + value editors in place (no full
     * re-render, so text fields keep focus). */
    $$('#adm-content [data-gpo="seg"][data-group="' + group + '"]').forEach(function (b) {
      if (b.getAttribute('data-state') === state) b.classList.add('active');
      else b.classList.remove('active');
    });
    var val = $('#adm-content [data-gpo-val="' + group + '"]');
    if (val) val.hidden = state !== 'enabled';
    syncGpoValDisabled(group, state);
    updateDirtyUI();
  }
  /* Enable/disable a group's value fields in place (used by
   * setGpoSeg when the state changes without a full re-render, so
   * switching to Enabled re-enables them at once). Value fields are
   * only editable while their group is Enabled — in any other state
   * the server ignores them, so leaving them editable lets typed
   * values silently vanish on save. */
  function syncGpoValDisabled(group, state) {
    var on = state === 'enabled';
    var box = $('#adm-content [data-gpo-val="' + group + '"]');
    if (box) {
      box.querySelectorAll('input, select, textarea, button').forEach(function (el) {
        el.disabled = !on;
      });
      /* Homepage URL stays disabled while "New Tab page" is on. */
      if (group.indexOf('net-') === 0) {
        var nb = group.slice(4);
        var home = box.querySelector('[data-gpo-field="net-' + nb + '-home"]');
        if (home && GPO_ED.model.net[nb].isNtp) home.disabled = true;
      }
    }
    if (group === 'wp') {
      var prev = $('#adm-content [data-gpo-field="wp-prevent"]');
      if (prev) prev.disabled = state === 'notconfigured';
    }
  }
  function gpoFieldInput(field, el) {
    var ed = GPO_ED;
    if (!ed || ed.isDefault) return;
    var m = ed.model;
    if (field.indexOf('entry:') === 0) {
      var id = field.slice(6);
      var ent = null;
      GPO_CATALOG.forEach(function (e) { if (e.id === id) ent = e; });
      if (!ent || !m.entries[id]) return;
      /* Defence in depth for the disabled fields above: input from
       * a group that is not Enabled must never reach the model, or
       * the dirty dot would fire for a value the save drops. */
      if (m.entries[id].state !== 'enabled') return;
      if (ent.kind === 'number') m.entries[id].data = el.value === '' ? '' : +el.value;
      else if (ent.kind === 'choice') m.entries[id].data = +el.value;
      else if (ent.kind === 'list') m.entries[id].data = String(el.value).split(/\r?\n/).map(function (s) { return s.trim(); }).filter(Boolean);
      else m.entries[id].data = el.value;
    } else if (field === 'wp-path') { if (m.wp.state !== 'enabled') return; m.wp.path = el.value; }
    else if (field === 'wp-style') { if (m.wp.state !== 'enabled') return; m.wp.style = el.value; }
    else if (field === 'wp-prevent') { if (m.wp.state === 'notconfigured') return; m.wp.prevent = !!el.checked; }
    else if (field === 'bm-same') {
      m.bm.sameEdge = !!el.checked;
      renderGpoEditor();
      return;
    } else if (field.indexOf('bm-') === 0) {
      var parts = field.split('-');
      var browser = parts[1];
      var which = parts[2];
      var i = +el.getAttribute('data-i');
      if (!m.bm[browser] || m.bm[browser].state !== 'enabled') return;
      if (m.bm[browser] && m.bm[browser].rows[i]) m.bm[browser].rows[i][which] = el.value;
    } else if (field.indexOf('net-') === 0) {
      var np = field.split('-');
      var nb = np[1];
      var nwhat = np.slice(2).join('-');
      if (!m.net[nb] || m.net[nb].state !== 'enabled') return;
      if (nwhat === 'ntp') {
        m.net[nb].isNtp = !!el.checked;
        var home = $('#adm-content [data-gpo-field="net-' + nb + '-home"]');
        if (home) home.disabled = !!el.checked;
      } else if (nwhat === 'home') m.net[nb].home = el.value;
      else if (nwhat === 'startup') {
        m.net[nb].startup = +el.value;
        var urls = $('#adm-content [data-gpo-val="net-' + nb + '-urls"]');
        if (urls) urls.hidden = !(m.net[nb].startup === 4 || m.net[nb].startup === 5);
      } else if (nwhat === 'urls') {
        m.net[nb].urls = String(el.value).split(/\r?\n/).map(function (s) { return s.trim(); }).filter(Boolean);
      }
    } else if (field === 'proxy-server') { if (m.proxy.state !== 'enabled') return; m.proxy.server = el.value; }
    else if (field === 'proxy-override') { if (m.proxy.state !== 'enabled') return; m.proxy.override = el.value; }
    updateDirtyUI();
  }
  function updateDirtyUI() {
    var d = $('[data-gpo-dirty]');
    if (d) d.textContent = gpoDirty() ? '● Unsaved changes' : 'No unsaved changes';
    var disc = $('#adm-content [data-gpo="discard"]');
    if (disc) disc.disabled = !gpoDirty() || (GPO_ED && GPO_ED.isDefault);
    var tabBtns = $$('#adm-content [data-gpo="tab"]');
    tabBtns.forEach(function (b) {
      var sc = b.getAttribute('data-scope');
      b.textContent = (sc === 'machine' ? 'Computer Configuration' : 'User Configuration') + (scopeDirty(sc) ? ' •' : '');
    });
  }
  function bmAdd(browser) {
    if (!GPO_ED || GPO_ED.isDefault) return;
    var list = GPO_ED.model.bm[browser];
    if (!list) return;
    list.rows.push({ name: '', url: '' });
    renderGpoEditor();
    var rows = $$('#adm-content [data-gpo-field="bm-' + browser + '-name"]');
    var last = rows[rows.length - 1];
    if (last) { try { last.focus(); } catch (_) {} }
  }
  function bmDel(browser, i) {
    if (!GPO_ED || GPO_ED.isDefault) return;
    var list = GPO_ED.model.bm[browser];
    if (!list || !list.rows[i]) return;
    list.rows.splice(i, 1);
    renderGpoEditor();
  }
  function uploadWallpaper(input) {
    var ed = GPO_ED;
    if (!ed || !input.files || !input.files.length) return;
    var file = input.files[0];
    if (file.type && file.type.indexOf('image/') !== 0 &&
        !/\.(jpe?g|png|bmp|gif)$/i.test(file.name)) {
      toast('That file does not look like an image — choose a JPG, PNG, BMP or GIF.', true);
      input.value = '';
      return;
    }
    var box = $('#gpo-wp-uploaded');
    if (box) box.textContent = 'Uploading ' + file.name + '…';
    var fd = new FormData();
    fd.append('file', file);
    fd.append('scope', 'user');
    fd.append('name', file.name);
    apiUpload('/gpos/' + encodeURIComponent(ed.guid) + '/files', fd).then(function (res) {
      input.value = '';
      if (!res.ok || (res.data && res.data.ok === false)) {
        renderFailure(res, 'Upload wallpaper');
        if (box) box.textContent = '';
        return;
      }
      var unc = (res.data && res.data.unc_path) || '';
      if (unc) {
        ed.model.wp.path = unc;
        var pathInput = $('#adm-content [data-gpo-field="wp-path"]');
        if (pathInput) pathInput.value = unc;
        var wpVal = $('#adm-content [data-gpo-val="wp"]');
        if (wpVal) wpVal.hidden = false;
        if (ed.model.wp.state !== 'enabled') setGpoSeg('wp', 'enabled');
        updateDirtyUI();
      }
      if (box) box.innerHTML = 'Uploaded: <span class="mono">' + esc(unc || file.name) + '</span><br>' +
        '<span class="muted">Save the User settings below to apply this wallpaper path.</span>';
      toast('Uploaded ' + file.name + ' to SYSVOL.');
      loadGpoFiles();
    }).catch(function (e) {
      input.value = '';
      toast('Upload failed: ' + e.message, true);
      if (box) box.textContent = '';
    });
  }

  /* --- build the settings POST for one scope --- */
  function buildScopePayload(scope) {
    var ed = GPO_ED;
    var base = ed.base[scope];
    var m = ed.model;
    var set = [];
    var remove = [];
    var errors = [];
    function want(key, valueName, type, data) {
      /* Normalise string type names to the numeric codes the API
       * validates — every set entry in every builder flows through
       * here, so this is the single point that keeps string types
       * off the wire. It also makes the unchanged check below work:
       * the server returns numeric types, so comparing a string
       * type against it would never match and every save would
       * re-send every value. */
      type = gpoRegTypeNum(type);
      var k = gpoEntryKey(key, valueName);
      var cur = base[k];
      if (data === undefined) {
        if (cur) remove.push({ key: key, valueName: valueName });
        return;
      }
      var same = cur && cur.type === type && String(cur.data) === String(data) &&
        JSON.stringify(cur.data) === JSON.stringify(data);
      if (!same) set.push({ key: key, valueName: valueName, type: type, data: data });
    }
    GPO_CATALOG.forEach(function (e) {
      if (e.scope !== scope) return;
      var st = m.entries[e.id];
      if (!st) return;
      if (st.state === 'notconfigured') { want(e.key, e.valueName, e.type, undefined); return; }
      if (st.state === 'disabled') {
        if (e.offData === 'delete') want(e.key, e.valueName, e.type, undefined);
        else want(e.key, e.valueName, e.type, e.offData);
        return;
      }
      /* Enabled. */
      if (e.kind === 'toggle') { want(e.key, e.valueName, e.type, e.onData); return; }
      if (e.kind === 'text') {
        var tv = String(st.data == null ? '' : st.data).trim();
        if (!tv) { errors.push(e.name + ': enter a value.'); return; }
        want(e.key, e.valueName, e.type, tv);
        return;
      }
      if (e.kind === 'number') {
        var nv = +st.data;
        if (st.data === '' || isNaN(nv)) { errors.push(e.name + ': enter a number.'); return; }
        if ((e.min != null && nv < e.min) || (e.max != null && nv > e.max)) {
          errors.push(e.name + ': must be between ' + e.min + ' and ' + e.max + '.');
          return;
        }
        want(e.key, e.valueName, e.type, nv);
        return;
      }
      if (e.kind === 'choice') { want(e.key, e.valueName, e.type, +st.data); return; }
      if (e.kind === 'list') {
        var arr = Array.isArray(st.data) ? st.data : [];
        if (!arr.length) { errors.push(e.name + ': add at least one value.'); return; }
        want(e.key, e.valueName, e.type, arr);
      }
    });
    if (scope === 'user') {
      /* Wallpaper. */
      var wp = m.wp;
      if (wp.state === 'notconfigured') {
        want(WP_KEY, 'Wallpaper', 'REG_SZ', undefined);
        want(WP_KEY, 'WallpaperStyle', 'REG_SZ', undefined);
        want(WP_LOCK_KEY, 'NoChangingWallpaper', 'REG_DWORD', undefined);
      } else {
        if (wp.state === 'enabled') {
          var p = String(wp.path || '').trim();
          if (!p) { errors.push('Desktop Wallpaper: enter a wallpaper path or upload an image.'); }
          else if (!/^\\\\[^\\]+\\/.test(p) && !/^[A-Za-z]:\\/.test(p)) {
            errors.push('Desktop Wallpaper: the path must be a UNC path (\\\\server\\share\\…) or a local path (C:\\…).');
          } else {
            want(WP_KEY, 'Wallpaper', 'REG_SZ', p);
            want(WP_KEY, 'WallpaperStyle', 'REG_SZ', String(wp.style));
          }
        } else {
          want(WP_KEY, 'Wallpaper', 'REG_SZ', undefined);
          want(WP_KEY, 'WallpaperStyle', 'REG_SZ', undefined);
        }
        if (wp.prevent) want(WP_LOCK_KEY, 'NoChangingWallpaper', 'REG_DWORD', 1);
        else want(WP_LOCK_KEY, 'NoChangingWallpaper', 'REG_DWORD', undefined);
      }
      /* Proxy. */
      var px = m.proxy;
      if (px.state === 'notconfigured') {
        want(PROXY_KEY, 'ProxyEnable', 'REG_DWORD', undefined);
        want(PROXY_KEY, 'ProxyServer', 'REG_SZ', undefined);
        want(PROXY_KEY, 'ProxyOverride', 'REG_SZ', undefined);
      } else if (px.state === 'disabled') {
        want(PROXY_KEY, 'ProxyEnable', 'REG_DWORD', 0);
        want(PROXY_KEY, 'ProxyServer', 'REG_SZ', undefined);
        want(PROXY_KEY, 'ProxyOverride', 'REG_SZ', undefined);
      } else {
        var srv = String(px.server || '').trim();
        if (!srv) { errors.push('Proxy: enter a proxy server (host:port).'); }
        else {
          want(PROXY_KEY, 'ProxyEnable', 'REG_DWORD', 1);
          want(PROXY_KEY, 'ProxyServer', 'REG_SZ', srv);
          var ov = String(px.override || '').trim();
          if (ov) want(PROXY_KEY, 'ProxyOverride', 'REG_SZ', ov);
          else want(PROXY_KEY, 'ProxyOverride', 'REG_SZ', undefined);
        }
      }
    }
    if (scope === 'machine') {
      /* Managed bookmarks. */
      ['chrome', 'edge'].forEach(function (browser) {
        var key = browser === 'chrome' ? CHROME_KEY : EDGE_KEY;
        var vn = browser === 'chrome' ? 'ManagedBookmarks' : 'ManagedFavorites';
        var list = m.bm[browser];
        if (browser === 'edge' && m.bm.sameEdge) {
          if (m.bm.chrome.state === 'enabled') {
            var rows = validBookmarkRows(m.bm.chrome.rows, errors, 'Chrome');
            if (rows) want(key, vn, 'REG_SZ', JSON.stringify(rows));
          } else {
            want(key, vn, 'REG_SZ', undefined);
          }
          return;
        }
        if (list.state !== 'enabled') { want(key, vn, 'REG_SZ', undefined); return; }
        var okRows = validBookmarkRows(list.rows, errors, browser === 'chrome' ? 'Chrome' : 'Edge');
        if (okRows) want(key, vn, 'REG_SZ', JSON.stringify(okRows));
      });
      /* Homepage + startup. */
      ['chrome', 'edge'].forEach(function (browser) {
        var key = browser === 'chrome' ? CHROME_KEY : EDGE_KEY;
        var n = m.net[browser];
        var label = browser === 'chrome' ? 'Chrome' : 'Edge';
        if (n.state !== 'enabled') {
          want(key, 'HomepageLocation', 'REG_SZ', undefined);
          want(key, 'HomepageIsNewTabPage', 'REG_DWORD', undefined);
          want(key, 'RestoreOnStartup', 'REG_DWORD', undefined);
          want(key, 'RestoreOnStartupURLs', 'REG_MULTI_SZ', undefined);
          return;
        }
        if (n.isNtp) {
          want(key, 'HomepageIsNewTabPage', 'REG_DWORD', 1);
          want(key, 'HomepageLocation', 'REG_SZ', undefined);
        } else {
          var home = String(n.home || '').trim();
          if (!home) { errors.push(label + ': enter a homepage URL or choose the New Tab page.'); }
          else if (!isValidUrl(home)) { errors.push(label + ': the homepage URL does not look valid (needs http:// or https://).'); }
          else {
            want(key, 'HomepageIsNewTabPage', 'REG_DWORD', 0);
            want(key, 'HomepageLocation', 'REG_SZ', home);
          }
        }
        want(key, 'RestoreOnStartup', 'REG_DWORD', n.startup);
        if (n.startup === 4 || n.startup === 5) {
          var urls = (n.urls || []).map(function (u) { return String(u).trim(); }).filter(Boolean);
          if (!urls.length) { errors.push(label + ': add at least one startup URL.'); }
          else if (urls.some(function (u) { return !isValidUrl(u); })) {
            errors.push(label + ': every startup URL must start with http:// or https://.');
          } else want(key, 'RestoreOnStartupURLs', 'REG_MULTI_SZ', urls);
        } else {
          want(key, 'RestoreOnStartupURLs', 'REG_MULTI_SZ', undefined);
        }
      });
    }
    return { set: set, remove: remove, errors: errors };
  }
  function validBookmarkRows(rows, errors, label) {
    var clean = [];
    var bad = false;
    (rows || []).forEach(function (r, i) {
      var name = String(r.name || '').trim();
      var url = String(r.url || '').trim();
      if (!name && !url) return;
      if (!name) { errors.push(label + ' bookmarks: row ' + (i + 1) + ' is missing a name.'); bad = true; return; }
      if (!isValidUrl(url)) { errors.push(label + ' bookmarks: "' + name + '" needs a valid http(s) URL.'); bad = true; return; }
      clean.push({ name: name, url: url });
    });
    if (bad) return null;
    if (!clean.length) { errors.push(label + ' bookmarks: add at least one bookmark.'); return null; }
    return clean;
  }
  function saveGpoScope() {
    var ed = GPO_ED;
    if (!ed || ed.isDefault || ed.saving) return;
    var scope = ed.scope;
    var payload = buildScopePayload(scope);
    if (payload.errors.length) { toast(payload.errors[0], true); return; }
    if (!payload.set.length && !payload.remove.length) {
      /* Nothing to write: the scope already matches the server, so
       * the editor state is the only thing out of sync (e.g. a
       * group switched to a state whose values were never set).
       * Snap this scope to the model so the dirty dot clears
       * instead of claiming changes a save would silently drop. */
      if (!scopeDirty(scope)) { toast('No changes to save for this scope.'); return; }
      try {
        var snapObj = JSON.parse(GPO_ED.snap);
        var curScope = scopeModel(GPO_ED.model, scope);
        Object.keys(curScope.entries || {}).forEach(function (eid) { snapObj.entries[eid] = curScope.entries[eid]; });
        if (curScope.bm) snapObj.bm = curScope.bm;
        if (curScope.net) snapObj.net = curScope.net;
        if (curScope.wp) snapObj.wp = curScope.wp;
        if (curScope.proxy) snapObj.proxy = curScope.proxy;
        GPO_ED.snap = JSON.stringify(snapObj);
      } catch (_) { /* snap untouched; the toast below still says nothing was written */ }
      toast('Nothing to write — this scope already matches the server.');
      renderGpoEditor();
      return;
    }
    ed.saving = true;
    renderGpoEditor();
    api('POST', '/gpos/' + encodeURIComponent(ed.guid) + '/settings',
      { scope: scope, set: payload.set, remove: payload.remove }).then(function (res) {
      ed.saving = false;
      if (!res.ok || (res.data && res.data.ok === false)) {
        renderFailure(res, 'Save ' + scope + ' settings');
        renderGpoEditor();
        return;
      }
      var d = res.data || {};
      var ver = gpoVerLabel({ versionNumber: d.versionNumber, userVersion: d.userVersion, computerVersion: d.computerVersion });
      var verifiedLine = 'SYSVOL verified: the server re-read Registry.pol, GPT.INI and the AD versionNumber after saving.';
      if (d.verified) {
        var bits = [];
        Object.keys(d.verified).forEach(function (k) { bits.push(k + ': ' + gpoVerifiedValueText(d.verified[k])); });
        if (bits.length) verifiedLine = 'SYSVOL verified — ' + bits.join(' · ');
      }
      ed.notice = '<strong>Saved.</strong> New version ' + esc(ver) + '.<br>' + esc(verifiedLine);
      toast('Saved ' + scope + ' settings — version ' + ver);
      /* Re-read the server state so the editor shows what is really
       * in the GPO now (not what we think we wrote). */
      api('GET', '/gpos/' + encodeURIComponent(ed.guid) + '/settings').then(function (r2) {
        if (r2.ok && GPO_ED === ed) {
          ed.settings = r2.data || {};
          ed.base = { machine: gpoEntryMap(ed.settings.machine), user: gpoEntryMap(ed.settings.user) };
          ed.model = buildGpoModel(ed);
          ed.snap = JSON.stringify(ed.model);
        }
        if (GPO_ED === ed) renderGpoEditor();
      }).catch(function () { if (GPO_ED === ed) renderGpoEditor(); });
    }).catch(function (e) {
      ed.saving = false;
      toast('Save failed: ' + e.message, true);
      if (GPO_ED === ed) renderGpoEditor();
    });
  }

  /* ------------------------------------------------------------------ */
  /* Audit log                                                           */
  /* ------------------------------------------------------------------ */
  function renderAudit() {
    var c = $('#adm-content');
    api('GET', '/audit').then(function (res) {
      if (!res.ok) { showError('Could not load audit log: ' + apiErr(res)); return; }
      var rows = res.data.events || [];
      if (!rows.length) {
        c.innerHTML = '<p class="adm-empty">No AD Manager actions recorded yet. Every create, reset, rename, move and delete — ok or failed — is recorded here.</p>';
        return;
      }
      var html = rows.map(function (e) {
        return '<tr><td class="nowrap small">' + esc(e.event_time || '') + '</td>' +
          '<td class="mono small">' + esc(e.action || '') + '</td>' +
          '<td class="mono small">' + esc(e.target_id || '') + '</td>' +
          '<td>' + (e.result === 'ok' ? badge('ok', 'ok') : badge(e.result || '', 'err')) + '</td>' +
          '<td class="small">' + esc(e.detail || '') + '</td></tr>';
      }).join('');
      c.innerHTML = listCard('Audit log', '', rows.length,
        tableHtml(['Time', 'Action', 'Target', 'Result', 'Detail'], html));
    }).catch(function (e) { showError('Could not load audit log: ' + e.message); });
  }

  /* ------------------------------------------------------------------ */
  /* Boot                                                                */
  /* ------------------------------------------------------------------ */
  chrome();
  var renderers = {
    dashboard: renderDashboard, users: renderUsers, groups: renderGroups,
    ous: renderOus, computers: renderComputers, gpos: renderGpos, audit: renderAudit
  };
  var render = renderers[SLUG];
  if (render) render();
  else showError('Unknown AD Manager screen: ' + SLUG);
})();
