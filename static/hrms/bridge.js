/* HRMS BRIDGE — wires static Stitch HRMS pages to real E1 HRMS APIs.
 *
 * Served by the E1 server only, after it injects (serve time only):
 *   <script>window.__HRMS__ = {user, hr_role, csrf, slug, theme, mobile}</script>
 * This file reads window.__HRMS__ and nothing else for identity/auth.
 * API base: /api/v1/hrms/ (cookie session auth; writes send X-CSRF-Token).
 * GETs need no CSRF. No localStorage is used for auth (or at all).
 * No user data, tokens, or CSRF values are ever logged to the console.
 * If any endpoint 404s/errors, the affected section keeps its static
 * content and only a generic console warning is emitted — never a crash,
 * never a blanked screen. All code paths are try/catch-wrapped.
 */
(function () {
  'use strict';
  // NOTE: init() is deliberately called at the END of this file, after all
  // config/function definitions below have run. Calling it here would be a
  // no-op, because the var assignments below would not have executed yet.

  /* ------------------------------------------------------------------ */
  /* Config / identity                                                   */
  /* ------------------------------------------------------------------ */
  var CFG = {};
  try { CFG = window.__HRMS__ || {}; } catch (_) { CFG = {}; }

  function slugFromUrl() {
    try {
      var p = window.location.pathname || '';
      var m = p.match(/\/hrms\/(?:m\/)?([^\/\?#]+)/);
      return m ? decodeURIComponent(m[1]) : '';
    } catch (_) { return ''; }
  }
  var SLUG = CFG.slug || slugFromUrl() || '';
  var THEME = CFG.theme || (function () {
    try {
      var t = new URLSearchParams(window.location.search).get('theme');
      return t === 'dark' ? 'dark' : 'light';
    } catch (_) { return 'light'; }
  })();
  var IS_DARK = THEME === 'dark';
  var IS_MOBILE = !!(CFG.mobile || (function () {
    try { return /\/hrms\/m\//.test(window.location.pathname || ''); } catch (_) { return false; }
  })());
  var USER = CFG.user || {};
  var ROLE = CFG.hr_role || USER.role || 'employee';
  var ROLE_LABELS = { hr_admin: 'HR Admin', manager: 'Manager', employee: 'Employee', auditor: 'Auditor' };
  var ROLE_LABEL = ROLE_LABELS[ROLE] || ROLE;
  var IS_AUDITOR = ROLE === 'auditor';
  var IS_HR_ADMIN = ROLE === 'hr_admin';
  var IS_MANAGER = ROLE === 'manager';

  var TITLES = {
    dashboard: 'Dashboard', employees: 'Employees', 'employee-profile': 'Employee Profile',
    attendance: 'Attendance', 'leave-management': 'Leave Management', recruitment: 'Recruitment',
    payroll: 'Payroll', performance: 'Performance', settings: 'Settings', reports: 'Reports',
    'audit-events': 'Audit Events'
  };
  // B1 (item 3): reports is a real routed screen now (templates under
  // static/hrms/*/reports*), so it joins the routed slugs.
  // T2-004 (sweep v2): Audit Events joins the routed slugs (read-only,
  // hr_admin-only screen; the API 403s everyone else).
  var NAV_SLUGS = ['dashboard', 'employees', 'employee-profile', 'attendance',
    'leave-management', 'recruitment', 'payroll', 'performance', 'settings', 'reports', 'audit-events'];

  function routeFor(slug) {
    var base = IS_MOBILE ? '/hrms/m/' + slug : '/hrms/' + slug;
    return IS_DARK ? base + '?theme=dark' : base;
  }

  /* Theme: honour the Enterprise One saved preference (localStorage "eo-theme",
     the same key the E1 topbar toggle uses) and offer a toggle on every HRMS
     screen. HRMS pages are separate static files served per-theme (?theme=),
     so switching theme means reloading the same screen with the other theme.
     The stored preference is applied on entry (one redirect at most) so HRMS
     opens in the theme the user already chose in Enterprise One. Theme only;
     localStorage is never used here for auth. */
  /* THEME-UNI (2026-11-17): theme preference key, versioned. Browsers
   * that toggled dark before this deploy hold the old "eo-theme"=dark;
   * that key is retired — only "eo-theme-v2" (set by an explicit toggle
   * after this deploy) can make a plain HRMS URL land on dark. A fresh
   * sign-in therefore lands on light, the server default, while a
   * deliberate dark choice still persists. */
  var THEME_KEY = 'eo-theme-v2';
  var THEME_KEY_OLD = 'eo-theme';
  function applyStoredTheme() {
    try {
      var params = new URLSearchParams(window.location.search || '');
      if (params.get('theme')) return false; // explicit theme in the URL wins
      var stored = null;
      try {
        stored = window.localStorage.getItem(THEME_KEY);
        if (stored == null) {
          /* First load after the deploy: no post-deploy choice exists,
           * so the default is light — record it so the old key is
           * never consulted again. */
          window.localStorage.setItem(THEME_KEY, 'light');
          window.localStorage.setItem(THEME_KEY_OLD, 'light');
          stored = 'light';
        }
      } catch (_) {}
      if (stored !== 'dark' || IS_DARK) return false; // nothing to do
      params.set('theme', 'dark');
      var q = params.toString();
      window.location.replace(window.location.pathname + (q ? '?' + q : '') + (window.location.hash || ''));
      return true;
    } catch (_) { return false; }
  }
  function applyThemeToggle() {
    try {
      /* HB-017 (human sweep 2026-11-16): the header's theme button
       * (title="Toggle theme") only toggled a CSS class on <html> and
       * did nothing visible — HRMS pages are separate static files
       * per theme, so switching theme means reloading with the other
       * ?theme=. Wire it to the same switch as the floating button
       * (its inline class-toggle still fires first; it is harmless
       * because the page reloads). */
      var switchTheme = function () {
        try {
          var next = IS_DARK ? 'light' : 'dark';
          /* THEME-UNI: a deliberate toggle writes the versioned key
           * (and mirrors the old key so the SPA shell stays in sync). */
          try { window.localStorage.setItem(THEME_KEY, next); window.localStorage.setItem(THEME_KEY_OLD, next); } catch (_) {}
          var params = new URLSearchParams(window.location.search || '');
          params.set('theme', next);
          window.location.href = window.location.pathname + '?' + params.toString() + (window.location.hash || '');
        } catch (_) {}
      };
      $$('button[title="Toggle theme"]').forEach(function (hb) {
        if (hb.dataset.rvcThemeWired) return;
        hb.dataset.rvcThemeWired = '1';
        hb.addEventListener('click', function (e) {
          try { e.preventDefault(); } catch (_) {}
          switchTheme();
        });
      });
      if (document.getElementById('hrms-theme-toggle')) return;
      var b = document.createElement('button');
      b.id = 'hrms-theme-toggle';
      b.type = 'button';
      b.setAttribute('aria-label', 'Toggle light/dark theme');
      b.title = 'Toggle light/dark theme';
      b.textContent = IS_DARK ? '\u2600' : '\u263e';
      b.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:99999;width:44px;height:44px;border-radius:50%;border:1px solid;font-size:20px;cursor:pointer;box-shadow:0 8px 24px rgba(0,0,0,.25);' +
        (IS_DARK ? 'background:#1f2937;color:#fde68a;border-color:#374151;' : 'background:#ffffff;color:#111827;border-color:#e5e7eb;');
      b.addEventListener('click', switchTheme);
      document.body.appendChild(b);
    } catch (_) {}
  }

  /* ------------------------------------------------------------------ */
  /* Small helpers                                                       */
  /* ------------------------------------------------------------------ */
  function $(sel, root) { try { return (root || document).querySelector(sel); } catch (_) { return null; } }
  function $$(sel, root) {
    try { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
    catch (_) { return []; }
  }
  function txt(el) { try { return (el.textContent || '').replace(/\s+/g, ' ').trim(); } catch (_) { return ''; } }
  /* RV-B (follow-up sweep): set an element's text by id, silently
   * skipping when the template has no such element. */
  function setTextById(id, text) {
    try { var el = document.getElementById(id); if (el) el.textContent = text; } catch (_) {}
  }
  /* RV-B (item a): "Showing … of … entries" footers. A template
   * with two <strong> children gets its range updated in place;
   * a plain span gets the whole line. Zero rows reads
   * "Showing 0 of 0 entries". */
  function setShowing(id, total) {
    try {
      var el = document.getElementById(id); if (!el) return;
      var strongs = el.querySelectorAll('strong');
      if (strongs.length >= 2) {
        if (total > 0) { strongs[0].textContent = '1 to ' + fmtNum(total); strongs[1].textContent = fmtNum(total); }
        else { el.textContent = 'Showing 0 of 0 entries'; }
      } else {
        el.textContent = 'Showing ' + fmtNum(total) + ' of ' + fmtNum(total) + ' entries';
      }
    } catch (_) {}
  }
  function fmtNum(n) {
    try { return Number(n).toLocaleString('en-IN'); } catch (_) { return String(n); }
  }
  function fmtMoney(n) {
    /* THEME-UNI E8: payroll KPIs showed one decimal (₹36,451.6) while
     * the tables and Finance show two. Always two fraction digits. */
    try { return '₹' + Number(n).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); } catch (_) { return String(n); }
  }
  function todayISO() {
    var d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  function currentMonth() { return todayISO().slice(0, 7); }
  /* Shift a "YYYY-MM" month string by delta months (attendance month
   * navigation: the Calendar View chevrons re-fetch month+-1). */
  function rvcShiftMonth(yyyymm, delta) {
    try {
      var parts = String(yyyymm || '').split('-');
      var d = new Date(parseInt(parts[0], 10), parseInt(parts[1], 10) - 1 + (delta || 0), 1);
      return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0');
    } catch (_) { return String(yyyymm || ''); }
  }
  /* Days in a "YYYY-MM" month (department rates use elapsed days:
   * the current month counts up to today, a past month counts all
   * its days). */
  function rvcDaysInMonth(yyyymm) {
    try {
      var parts = String(yyyymm || '').split('-');
      return new Date(parseInt(parts[0], 10), parseInt(parts[1], 10), 0).getDate();
    } catch (_) { return 30; }
  }
  /* RV-C (third real-values sweep): helpers for wiring the headline
   * counts and charts the first two sweeps left fictional. All names
   * are rvc-prefixed so they cannot collide with the I7 helpers
   * (noDataNote/renderDeptCharts/renderTrendChart) that arrive via
   * the ITSM merge. */
  function rvcEsc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
    });
  }
  function rvcNoData(msg) {
    return '<p style="color:inherit;opacity:.65;font-size:13px;line-height:1.5;margin:0;padding:12px 4px;">' + rvcEsc(msg) + '</p>';
  }
  /* "Oct 2026" for a "2026-10" month string. */
  function rvcMonthLabel(yyyymm) {
    try {
      var parts = String(yyyymm || '').split('-');
      if (parts.length < 2) return String(yyyymm || '');
      var names = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
      var m = parseInt(parts[1], 10);
      return (names[m - 1] || parts[1]) + ' ' + parts[0];
    } catch (_) { return String(yyyymm || ''); }
  }
  /* "Mon, 16 Nov 2026" for a Date (the dashboard / attendance
   * date pills use this format). */
  function rvcDateLong(d) {
    try {
      var wd = ['Sun','Mon','Tue','Wed','Thu','Fri','Sat'][d.getDay()];
      var mo = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][d.getMonth()];
      return wd + ', ' + d.getDate() + ' ' + mo + ' ' + d.getFullYear();
    } catch (_) { return ''; }
  }
  /* "Nov 16, 2026" (the dark attendance date input's format). */
  function rvcDateShort(d) {
    try {
      var mo = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][d.getMonth()];
      return mo + ' ' + d.getDate() + ', ' + d.getFullYear();
    } catch (_) { return ''; }
  }
  /* Next work anniversary for a "YYYY-MM-DD" joining date:
   * { title: "3-Year Work Anniversary", date: "15 January 2027
   * (in 2 months)" }. The anniversary is the next occurrence of
   * the joining month/day on or after today; the year count is
   * that year minus the joining year. */
  function rvcNextAnniv(joining) {
    try {
      var parts = String(joining || '').split('-');
      if (parts.length < 3) return { title: '—', date: '—' };
      var y0 = parseInt(parts[0], 10), m0 = parseInt(parts[1], 10) - 1, d0 = parseInt(parts[2], 10);
      var now = new Date();
      var yr = now.getFullYear();
      var ann = new Date(yr, m0, d0);
      if (ann < new Date(now.getFullYear(), now.getMonth(), now.getDate())) ann = new Date(yr + 1, m0, d0);
      var years = ann.getFullYear() - y0;
      var months = (ann.getFullYear() - now.getFullYear()) * 12 + (ann.getMonth() - now.getMonth());
      if (ann.getDate() < now.getDate()) months -= 0;
      var mo = ['January','February','March','April','May','June','July','August','September','October','November','December'][ann.getMonth()];
      var when = months <= 0 ? 'this month' : ('in ' + months + (months === 1 ? ' month' : ' months'));
      return { title: years + '-Year Work Anniversary', date: ann.getDate() + ' ' + mo + ' ' + ann.getFullYear() + ' (' + when + ')' };
    } catch (_) { return { title: '—', date: '—' }; }
  }
  /* Replace the avatar photo in the same row as `nameEl` with an
   * initials circle (the template's headshot is a stranger's
   * stock photo; the roster has no photos). */
  function rvcAvatarInitials(nameEl, name) {
    try {
      if (!nameEl) return;
      var node = nameEl;
      for (var i = 0; i < 4 && node; i++) {
        node = node.parentElement;
        if (!node) break;
        var img = node.querySelector ? node.querySelector('img') : null;
        if (img && img.parentElement) {
          var av = img.parentElement;
          av.innerHTML = '';
          av.style.display = 'flex';
          av.style.alignItems = 'center';
          av.style.justifyContent = 'center';
          var ini = document.createElement('span');
          ini.textContent = initialsOf(name);
          ini.style.fontWeight = '600';
          av.appendChild(ini);
          return;
        }
      }
    } catch (_) {}
  }
  /* ISO week label, e.g. "2026-W47" (the light attendance "Shift
   * Cycle" pill: the template's "2024-W43" was a stale week). */
  function rvcISOWeek(d) {
    try {
      var t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
      var day = (t.getUTCDay() + 6) % 7;
      t.setUTCDate(t.getUTCDate() - day + 3);
      var first = new Date(Date.UTC(t.getUTCFullYear(), 0, 4));
      var fday = (first.getUTCDay() + 6) % 7;
      first.setUTCDate(first.getUTCDate() - fday + 3);
      var w = 1 + Math.round((t - first) / (7 * 24 * 3600 * 1000));
      return t.getUTCFullYear() + '-W' + (w < 10 ? '0' + w : w);
    } catch (_) { return ''; }
  }
  /* "HH:MM" (24h) -> minutes since midnight; "" -> null. */
  function rvcMins(t) {
    try {
      if (!t) return null;
      var m = String(t).match(/(\d{1,2}):(\d{2})/);
      if (!m) return null;
      return parseInt(m[1], 10) * 60 + parseInt(m[2], 10);
    } catch (_) { return null; }
  }
  /* Late rule, derived from the attendance templates' own arithmetic
   * (09:30 -> "30m late", 09:45 -> "45m late", 10:15 -> "1h 15m late",
   * all vs a 09:00 start) and the card's own grace note (15 mins):
   * late once clock-in passes 09:15; the displayed lateness is vs 09:00. */
  function rvcLateMins(clockIn) {
    var mins = rvcMins(clockIn);
    if (mins == null || mins <= 9 * 60 + 15) return 0;
    return mins - 9 * 60;
  }
  /* Early-departure rule, from the templates' own arithmetic (16:00 ->
   * "2h early", 17:10 -> "50m early", 17:30 -> "30m early", all vs an
   * 18:00 end of day). */
  function rvcEarlyMins(clockOut) {
    var mins = rvcMins(clockOut);
    if (mins == null || mins >= 18 * 60) return 0;
    return 18 * 60 - mins;
  }
  function rvcDurText(mins) {
    try {
      mins = Math.round(mins);
      if (mins < 60) return mins + 'm';
      return Math.floor(mins / 60) + 'h ' + String(mins % 60).padStart(2, '0') + 'm';
    } catch (_) { return ''; }
  }
  /* Group employees by department: [{department, headcount, share}]. */
  function rvcByDept(emps) {
    /* THEME-UNI: one denominator everywhere — department counts use
     * ACTIVE employees only (4 today), matching the dashboard API
     * (which counts actives) instead of all 7 rows incl. exited. */
    try {
      var map = {}, order = [];
      (emps || []).filter(function (e) {
        return String((e && e.status) || 'active').toLowerCase() === 'active';
      }).forEach(function (e) {
        var d = (e && e.department) || 'Unassigned';
        if (!map[d]) { map[d] = 0; order.push(d); }
        map[d]++;
      });
      var total = 0;
      order.forEach(function (d) { total += map[d]; });
      return order.map(function (d) {
        return { department: d, headcount: map[d], share: total ? 100 * map[d] / total : 0 };
      }).sort(function (a, b) { return b.headcount - a.headcount; });
    } catch (_) { return []; }
  }
  /* Rebuild a donut chart from live segments. The template keeps its
   * own background track circle (r + stroke-width are read off it) and
   * its own segment colours (read off the existing data circles, in
   * order); only the arcs, the legend rows and the centre number are
   * rebuilt. segments: [{label, value, share}]. When the total is 0
   * the donut is emptied and the legend shows an honest note. */
  function rvcRenderDonut(svgEl, legendEl, centerEl, segments, emptyMsg) {
    try {
      if (!svgEl) return;
      var circles = svgEl.querySelectorAll('circle');
      if (!circles.length) return;
      var track = circles[0];
      var r = parseFloat(track.getAttribute('r') || '38');
      var sw = track.getAttribute('stroke-width') || '12';
      var C = 2 * Math.PI * r;
      var colors = [];
      for (var ci = 1; ci < circles.length; ci++) colors.push(circles[ci].getAttribute('stroke') || '#4d8eff');
      for (var cj = circles.length - 1; cj >= 1; cj--) circles[cj].remove();
      var total = 0;
      (segments || []).forEach(function (s) { total += (s && s.value) || 0; });
      if (centerEl) centerEl.textContent = fmtNum(total);
      if (!total) {
        if (legendEl) legendEl.innerHTML = rvcNoData(emptyMsg || 'No data yet.');
        return;
      }
      var off = 0, NS = 'http://www.w3.org/2000/svg';
      var rows = [];
      (segments || []).forEach(function (s, i) {
        var share = total ? 100 * ((s && s.value) || 0) / total : 0;
        if (share <= 0) return;
        var len = C * share / 100;
        var c = document.createElementNS(NS, 'circle');
        c.setAttribute('cx', track.getAttribute('cx') || '50');
        c.setAttribute('cy', track.getAttribute('cy') || '50');
        c.setAttribute('fill', 'none'); c.setAttribute('r', String(r));
        c.setAttribute('stroke', colors[i % colors.length]);
        c.setAttribute('stroke-width', sw);
        c.setAttribute('stroke-dasharray', len.toFixed(1) + ' ' + C.toFixed(1));
        c.setAttribute('stroke-dashoffset', String(-off.toFixed(1)));
        svgEl.appendChild(c);
        off += len;
        rows.push({ label: s.label, pct: share, color: colors[i % colors.length] });
      });
      if (legendEl) rvcRenderLegend(legendEl, rows);
    } catch (_) {}
  }
  /* Rebuild a legend list by cloning its own first row (so each
   * template keeps its exact styling): the dot span gets the live
   * colour, the label span the live label, the % span the live share.
   * Rows beyond the live list are dropped; an empty list shows the
   * honest note instead. */
  function rvcRenderLegend(legendEl, rows) {
    try {
      if (!legendEl) return;
      var kids = Array.prototype.slice.call(legendEl.children);
      if (!kids.length) return;
      var template = kids[0];
      while (legendEl.firstChild) legendEl.removeChild(legendEl.firstChild);
      if (!rows || !rows.length) {
        legendEl.innerHTML = rvcNoData('No data yet.');
        return;
      }
      rows.forEach(function (it) {
        var row = template.cloneNode(true);
        var spans = row.querySelectorAll('span');
        var dot = null, pct = null, label = null;
        spans.forEach(function (sp) {
          var cls = sp.className || '';
          var t = txt(sp);
          if (/rounded-full/.test(cls) && /w-2/.test(cls) && !dot) { dot = sp; return; }
          if (/^\d+(\.\d+)?%$/.test(t)) { pct = sp; return; }
          if (t && !label) label = sp;
        });
        if (dot) { try { dot.style.background = it.color; } catch (_) {} }
        if (label) {
          /* Set only the label's own text node — the span may also
           * hold the dot, which must survive. */
          var nodes = label.childNodes, doneLabel = false;
          for (var ni = nodes.length - 1; ni >= 0; ni--) {
            if (nodes[ni].nodeType === 3 && String(nodes[ni].nodeValue || '').trim()) {
              nodes[ni].nodeValue = it.label; doneLabel = true; break;
            }
          }
          if (!doneLabel) label.appendChild(document.createTextNode(it.label));
        }
        if (pct) pct.textContent = (Math.round(it.pct * 10) / 10) + '%';
        legendEl.appendChild(row);
      });
    } catch (_) {}
  }
  /* Replace the deepest element whose trimmed text equals oldText
   * (used when filling a cloned template card with live data — the
   * clone keeps the template's own classes). */
  function rvcReplaceDeepText(root, oldText, newText) {
    try {
      if (!root || !oldText) return;
      var els = root.querySelectorAll('*');
      for (var i = els.length - 1; i >= 0; i--) {
        var el = els[i];
        if (txt(el) === oldText) { el.textContent = newText; return; }
      }
    } catch (_) {}
  }
  /* Render a status summary (label + count + share bar) into a box,
   * using inline styles so it renders identically in both themes.
   * items: [{label, value, color}] — colour is a hex value. */
  function rvcRenderSummaryBars(box, items, emptyMsg) {
    try {
      if (!box) return;
      var total = 0;
      (items || []).forEach(function (it) { total += (it && it.value) || 0; });
      if (!total) {
        box.innerHTML = rvcNoData(emptyMsg || 'No records for this month yet.');
        return;
      }
      var max = 0;
      items.forEach(function (it) { if (it.value > max) max = it.value; });
      var html = '';
      items.forEach(function (it) {
        if (!it.value) return;
        var pct = max ? Math.round(100 * it.value / max) : 0;
        html += '<div style="display:flex;flex-direction:column;gap:4px;margin-bottom:12px;">' +
          '<div style="display:flex;justify-content:space-between;font-size:12px;">' +
          '<span style="opacity:.85;">' + rvcEsc(it.label) + '</span>' +
          '<span style="font-weight:600;">' + fmtNum(it.value) + '</span></div>' +
          '<div style="width:100%;height:8px;border-radius:9999px;background:rgba(128,128,128,.25);overflow:hidden;">' +
          '<div style="height:100%;border-radius:9999px;background:' + it.color + ';width:' + pct + '%"></div></div></div>';
      });
      box.innerHTML = html;
    } catch (_) {}
  }
  /* Rebuild a month calendar grid for the given "YYYY-MM" string.
   * dayStatus: {dayNumber: 'present'|'late'|'wfh'|'half'|'absent'}.
   * Today gets the template's highlighted circle; days with a row get
   * a small status dot (tertiary = on-time, error = late, primary =
   * offsite/WFH, secondary = half day). */
  function rvcRenderCalendar(gridEl, monthStr, dayStatus) {
    try {
      if (!gridEl) return;
      var parts = String(monthStr || '').split('-');
      var y = parseInt(parts[0], 10), m = parseInt(parts[1], 10) - 1;
      var first = new Date(y, m, 1);
      var daysInMonth = new Date(y, m + 1, 0).getDate();
      var prevDays = new Date(y, m, 0).getDate();
      var startDow = first.getDay();
      var today = new Date();
      var isThisMonth = today.getFullYear() === y && today.getMonth() === m;
      var dotColor = { present: '#4edea3', late: '#ffb4ab', wfh: '#4d8eff', half: '#d0bcff', absent: '#93000a' };
      var html = '';
      ['Sun','Mon','Tue','Wed','Thu','Fri','Sat'].forEach(function (d) {
        html += '<div class="py-1 text-outline font-label-sm text-label-sm">' + d + '</div>';
      });
      var cells = [];
      for (var i = startDow - 1; i >= 0; i--) cells.push({ n: prevDays - i, out: true });
      for (var dnum = 1; dnum <= daysInMonth; dnum++) cells.push({ n: dnum, out: false });
      while (cells.length % 7 !== 0) cells.push({ n: cells.length - daysInMonth - startDow + 1, out: true });
      cells.forEach(function (c) {
        var st = (!c.out && dayStatus) ? dayStatus[c.n] : null;
        if (!c.out && isThisMonth && c.n === today.getDate()) {
          html += '<div class="py-1.5 flex items-center justify-center" style="padding-top:.375rem;padding-bottom:.375rem;"><span class="w-6 h-6 rounded-full bg-primary-container text-on-primary-container font-bold flex items-center justify-center shadow-[0_0_8px_rgba(77,142,255,0.6)]" style="box-shadow:0 0 8px rgba(77,142,255,0.6);">' + c.n + '</span></div>';
        } else if (!c.out && st) {
          html += '<div class="py-1.5 text-on-surface flex flex-col items-center justify-center gap-0.5" style="padding-top:.375rem;padding-bottom:.375rem;gap:.125rem;"><span>' + c.n + '</span><span style="width:6px;height:6px;border-radius:9999px;background:' + (dotColor[st] || '#4edea3') + ';display:block;"></span></div>';
        } else if (c.out) {
          html += '<div class="py-1.5 text-outline" style="padding-top:.375rem;padding-bottom:.375rem;opacity:.4;">' + c.n + '</div>';
        } else {
          html += '<div class="py-1.5 text-on-surface" style="padding-top:.375rem;padding-bottom:.375rem;">' + c.n + '</div>';
        }
      });
      gridEl.innerHTML = html;
    } catch (_) {}
  }
  /* Format "HH:MM" (24h) as "10:15 AM" like the templates display. */
  function rvcClock12(t) {
    try {
      var mins = rvcMins(t);
      if (mins == null) return String(t || '');
      var h = Math.floor(mins / 60), m = mins % 60;
      var ap = h >= 12 ? 'PM' : 'AM';
      var h12 = h % 12; if (h12 === 0) h12 = 12;
      return h12 + ':' + String(m).padStart(2, '0') + ' ' + ap;
    } catch (_) { return String(t || ''); }
  }
  /* Rebuild a small monthly bar chart (I7 renderTrendSvg pattern):
   * months = [{label, values:[v0,v1,v2], has_data}]; colours are the
   * template's own series colours. Months with no data contribute
   * nothing; with no data at all the container shows an honest note. */
  function rvcRenderMonthBars(box, months, colors, emptyMsg) {
    try {
      if (!box) return;
      var anyData = (months || []).some(function (m) { return m && m.has_data; });
      if (!months || !months.length || !anyData) {
        box.innerHTML = rvcNoData(emptyMsg || 'No data yet.');
        return;
      }
      var gridStroke = IS_DARK ? '#3a4157' : '#E2E7FF';
      var labelFill = IS_DARK ? '#8c909f' : '#737686';
      var max = 0;
      months.forEach(function (m) {
        (m.values || []).forEach(function (v) { if (v > max) max = v; });
      });
      var rects = [], labels = [];
      months.forEach(function (m, i) {
        var cx = 49 + i * 45;
        (m.values || []).forEach(function (v, k) {
          var h = max ? Math.round(v / max * 70) : 0;
          rects.push('<rect fill="' + colors[k % colors.length] + '" height="' + h + '" rx="2" width="6" x="' + (cx - 9 + k * 8) + '" y="' + (90 - h) + '"></rect>');
        });
        labels.push('<text fill="' + labelFill + '" font-family="Inter" font-size="9" text-anchor="middle" x="' + cx + '" y="104">' + rvcEsc(m.label || '') + '</text>');
      });
      var top = max ? fmtNum(Math.round(max)) : '0';
      box.innerHTML =
        '<svg class="w-full h-full" fill="none" viewbox="0 0 320 120" xmlns="http://www.w3.org/2000/svg">' +
        '<line stroke="' + gridStroke + '" stroke-dasharray="3 3" stroke-width="1" x1="28" x2="310" y1="20" y2="20"></line>' +
        '<line stroke="' + gridStroke + '" stroke-dasharray="3 3" stroke-width="1" x1="28" x2="310" y1="55" y2="55"></line>' +
        '<line stroke="' + gridStroke + '" stroke-width="1" x1="28" x2="310" y1="90" y2="90"></line>' +
        '<text fill="' + labelFill + '" font-family="Inter" font-size="8" font-weight="500" x="5" y="23">' + rvcEsc(top) + '</text>' +
        '<text fill="' + labelFill + '" font-family="Inter" font-size="8" font-weight="500" x="14" y="93">0</text>' +
        rects.join('') + labels.join('') + '</svg>';
    } catch (_) {}
  }
  function fullName(p) {
    if (!p) return '';
    if (p.first_name || p.last_name) return ((p.first_name || '') + ' ' + (p.last_name || '')).trim();
    return p.name || p.display_name || p.email || '';
  }
  function firstNameOf() {
    var n = (USER.display_name || USER.name || '').trim();
    if (n) return n.split(/\s+/)[0];
    return (USER.email || '').split('@')[0] || '';
  }
  /* RV-18/RV-19 (real-values sweep): initials for the header/profile
   * avatar circles, mirroring the standalone HRMS initials() helper. */
  function initialsOf(n) {
    try {
      var parts = String(n || '').trim().split(/\s+/).filter(Boolean);
      if (!parts.length) return '—';
      return (parts[0].charAt(0) + (parts[1] ? parts[1].charAt(0) : '')).toUpperCase() || '—';
    } catch (_) { return '—'; }
  }

  /* Toast (also used for the reports message). */
  var toastEl = null;
  function toast(msg) {
    try {
      if (!toastEl) {
        toastEl = document.createElement('div');
        toastEl.setAttribute('role', 'status');
        toastEl.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:99999;' +
          'max-width:90vw;padding:12px 18px;border-radius:10px;font:14px/1.4 system-ui,sans-serif;' +
          'box-shadow:0 8px 30px rgba(0,0,0,.35);' +
          (IS_DARK ? 'background:#1f2937;color:#f9fafb;border:1px solid #374151;'
                   : 'background:#111827;color:#fff;border:1px solid #111827;');
        document.body.appendChild(toastEl);
      }
      toastEl.textContent = msg;
      toastEl.style.display = 'block';
      clearTimeout(toastEl._t);
      toastEl._t = setTimeout(function () { try { toastEl.style.display = 'none'; } catch (_) {} }, 4200);
    } catch (_) {}
  }
  function warn(section) { try { console.warn('[HRMS bridge] ' + section + ' unavailable; keeping static content'); } catch (_) {} }

  /* ------------------------------------------------------------------ */
  /* API                                                                 */
  /* ------------------------------------------------------------------ */
  /* CB-002 (human sweep 2026-11-16): api() used to throw a bare
   * "HTTP <status>" and discard the response body, so every failure
   * looked identical from the UI (HB-006). It now parses the body
   * first and throws the server's own error message (with .status),
   * mirroring the finance client (static/finance/bridge.js) and the
   * standalone client. Callers that still show a fixed string keep
   * doing so; the create/clock/edit paths surface e.message. */
  function api(path, opts) {
    opts = opts || {};
    var headers = { 'Accept': 'application/json' };
    var body = null;
    if (opts.body != null) {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(opts.body);
    }
    /* Writes send X-CSRF-Token even with no body. The token used to ride
     * only on the body branch, so a body-less DELETE (the employee
     * delete modal) 403d on the server's CSRF check — the first
     * body-less write this helper ever made (2026-11-17). */
    if ((opts.method || 'GET') !== 'GET') {
      try { headers['X-CSRF-Token'] = CFG.csrf; } catch (_) {}
    }
    return fetch('/api/v1/hrms/' + path, {
      method: opts.method || 'GET', headers: headers, body: body, credentials: 'same-origin'
    }).then(function (res) {
      return res.text().then(function (text) {
        var data = text;
        try { data = text ? JSON.parse(text) : null; } catch (_) { /* keep raw text */ }
        if (!res.ok) {
          var msg = (data && typeof data === 'object' && data.error) ||
            (typeof text === 'string' && text) || ('HTTP ' + res.status);
          var err = new Error(String(msg).slice(0, 300));
          err.status = res.status;
          throw err;
        }
        return data === null ? text : data;
      });
    });
  }
  /* P1 fix (2026-11-16): every HRMS list endpoint returns a NAMED
   * wrapper ({"employees": [...]}, {"runs": [...]}, {"balances": {...}}),
   * but apiList() unwrapped only bare arrays, .items and .data — so it
   * returned the wrapper object and every consumer coerced it to []
   * (directory / reports / payroll / attendance all rendered empty
   * while the APIs returned live data; leave balances also broke, as
   * applyLeaveBalances reads balances.SL/.CL/.EL off the object).
   * Unwrap the key named after the last path segment (query stripped;
   * covers employees/attendance/leaves/balances/reviews/candidates/
   * payslips/runs), or — when the segment name differs from the key
   * ("review-cycles" -> "cycles") — the single array-valued property.
   * Anything else passes through unchanged. */
  function apiList(path) {
    return api(path).then(function (d) {
      if (Array.isArray(d)) return d;
      if (d && Array.isArray(d.items)) return d.items;
      if (d && Array.isArray(d.data)) return d.data;
      if (d && typeof d === 'object') {
        var seg = String(path || '').split('?')[0].split('/').filter(function (s) { return s; }).pop();
        if (seg && d[seg] !== undefined) return d[seg];
        var arrs = [];
        for (var k in d) { if (Object.prototype.hasOwnProperty.call(d, k) && Array.isArray(d[k])) arrs.push(d[k]); }
        if (arrs.length === 1) return arrs[0];
      }
      return d;
    });
  }
  var empCache = null, meCache = null;
  function getEmployees() {
    if (empCache) return Promise.resolve(empCache);
    return apiList('employees').then(function (list) {
      empCache = Array.isArray(list) ? list : [];
      return empCache;
    });
  }
  function getMe() {
    if (meCache) return Promise.resolve(meCache);
    return api('me').then(function (d) { meCache = d || {}; return meCache; });
  }
  function employeeById(id) {
    if (!empCache || id == null) return null;
    return empCache.filter(function (e) { return String(e.id) === String(id); })[0] || null;
  }
  function employeeByEmail(email) {
    if (!empCache || !email) return null;
    var low = String(email).toLowerCase();
    return empCache.filter(function (e) { return String(e.email || '').toLowerCase() === low; })[0] || null;
  }
  function employeeByName(name) {
    if (!empCache || !name) return null;
    var low = String(name).trim().toLowerCase();
    return empCache.filter(function (e) { return fullName(e).toLowerCase() === low; })[0] || null;
  }
  function empsCacheLookup(name) {
    try {
      if (!empCache || !name) return null;
      var low = String(name).trim().toLowerCase();
      return empCache.filter(function (e) {
        return fullName(e).toLowerCase().indexOf(low) !== -1 || low.indexOf(fullName(e).toLowerCase()) !== -1;
      })[0] || null;
    } catch (_) { return null; }
  }
  function linkedEmployeeId(me) {
    try {
      if (!me) return null;
      return me.employee_id || me.employeeId || (me.employee && me.employee.id) ||
        (me.user && me.user.employee_id) || me.linked_employee_id || null;
    } catch (_) { return null; }
  }

  /* ------------------------------------------------------------------ */
  /* Generic DOM wiring                                                  */
  /* ------------------------------------------------------------------ */
  function findTextEl(pattern, root) {
    var els = $$('*', root || document);
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      if (el.children && el.children.length > 0) continue;
      var t = txt(el);
      if (t && pattern.test(t)) return el;
    }
    return null;
  }
  function findHeading(text) {
    var els = $$('h1,h2,h3,h4,div,span,p');
    var low = text.toLowerCase();
    for (var i = 0; i < els.length; i++) {
      var t = txt(els[i]);
      if (t && t.toLowerCase() === low) return els[i];
    }
    for (var j = 0; j < els.length; j++) {
      var t2 = txt(els[j]);
      if (t2 && t2.toLowerCase().indexOf(low) !== -1 && t2.length < 120) return els[j];
    }
    return null;
  }
  function sectionAfter(headingText) {
    try {
      var h = findHeading(headingText);
      if (!h) return null;
      var node = h;
      for (var i = 0; i < 5 && node; i++) {
        node = node.parentElement;
        if (!node) break;
        if (node.querySelector && (node.querySelector('table') || node.querySelector('ul') ||
            node.querySelectorAll('li').length > 0)) return node;
      }
      return h.parentElement || h;
    } catch (_) { return null; }
  }
  /* Replace a table's body rows with real data, header-aware.
   * Unmapped data cells become an em dash (never left as mock data);
   * action cells keep their original controls (wired separately). */
  function replaceTableRows(table, items, colMap, rowHook) {
    try {
      if (!table || !items) return false;
      var tbody = table.querySelector('tbody') || table;
      var allRows = $$('tr', tbody);
      if (!allRows.length) return false;
      var templateRow = allRows[0];
      if (allRows.length > 1 && $$('th', templateRow).length) templateRow = allRows[1];
      var headers = $$('thead th, thead td', table).map(function (th) { return txt(th); });
      if (!headers.length && $$('th', allRows[0]).length) headers = $$('th,td', allRows[0]).map(function (c) { return txt(c); });
      /* Month-nav lesson: showTableEmpty() replaces the tbody with a
       * single colspan placeholder row, destroying the template row.
       * A later render with rows would clone that 1-cell row and
       * every cell would read "—" (the October row was in the DOM
       * with the right data attributes but no visible cells). Rebuild
       * a per-header template row when the chosen template has fewer
       * cells than headers. */
      var templateCells = $$('td,th', templateRow);
      if (headers.length && templateCells.length < headers.length) {
        var freshRow = document.createElement('tr');
        for (var fi = 0; fi < headers.length; fi++) freshRow.appendChild(document.createElement('td'));
        templateRow = freshRow;
      }
      // Keep any header row (th cells); remove only other data rows.
      $$('tr', tbody).forEach(function (r) { if (r !== templateRow && !$$('th', r).length) r.remove(); });
      items.forEach(function (item) {
        var row = templateRow.cloneNode(true);
        var cells = $$('td,th', row);
        cells.forEach(function (cell, idx) {
          var header = headers[idx] || '';
          if (/action/i.test(header)) return;
          var matched = false;
          for (var key in colMap) {
            // "Employee ID" must not match the name mapping: an ID/code
            // header only matches a mapping that itself mentions id/code.
            if (/id|code/i.test(header) && !/id|code/i.test(key)) continue;
            if (new RegExp(key, 'i').test(header)) {
              var v = colMap[key](item);
              if (v !== undefined && v !== null) { cell.textContent = v; matched = true; }
              break;
            }
          }
          if (!matched && headers.length) cell.textContent = '—';
        });
        if (rowHook) { try { rowHook(row, item); } catch (_) {} }
        tbody.appendChild(row);
      });
      templateRow.remove();
      return true;
    } catch (_) { return false; }
  }
  function replaceListItems(container, items, renderText) {
    try {
      if (!container || !items) return false;
      var list = container.querySelector('ul') || container;
      var kids = Array.prototype.slice.call(list.children).filter(function (c) {
        return c.tagName && !/^(H1|H2|H3|H4)$/.test(c.tagName);
      });
      /* R3-5: a unify-created panel has an empty body (no template row
       * to clone) — build plain rows instead of silently returning. */
      if (!kids.length) {
        var ul = document.createElement('ul');
        ul.style.cssText = 'list-style:none;margin:0;padding:0;display:grid;gap:8px;';
        items.forEach(function (item) {
          var li = document.createElement('li');
          li.style.cssText = 'font-size:14px;';
          li.textContent = renderText(item);
          ul.appendChild(li);
        });
        list.appendChild(ul);
        return true;
      }
      var template = kids[0];
      kids.forEach(function (k) { k.remove(); });
      items.forEach(function (item) {
        var node = template.cloneNode(true);
        node.textContent = renderText(item);
        list.appendChild(node);
      });
      return true;
    } catch (_) { return false; }
  }
  function tableForHeading(headingText) {
    try {
      var sec = sectionAfter(headingText);
      if (sec) { var t = sec.querySelector('table'); if (t) return t; }
      return null;
    } catch (_) { return null; }
  }
  function firstTable() { try { return document.querySelector('table'); } catch (_) { return null; } }

  /* RV-01–RV-03, RV-07–RV-10 (real-values sweep): honest empty states.
   * sectionAfter() climbs ancestors until one contains ANY table/ul/li,
   * which can land on an unrelated ancestor (e.g. the KPI grid) and let
   * replaceListItems() destroy the wrong subtree. panelForHeading()
   * instead finds the card/section for a heading and its list/table
   * body: the element after the heading row, within three climbs, with
   * 2+ item children or a table. */
  function panelForHeading(headingText) {
    try {
      var h = findHeading(headingText);
      if (!h) return null;
      var node = h;
      for (var i = 0; i < 3 && node; i++) {
        node = node.parentElement;
        if (!node) break;
        var found = null;
        (function walk(el) {
          if (found) return;
          var kids = el.children || [];
          for (var k = 0; k < kids.length; k++) {
            if (found) return;
            var c = kids[k];
            if (c.contains && c.contains(h)) { walk(c); continue; }
            var after = false;
            try { after = !!(h.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_FOLLOWING); } catch (_) { after = true; }
            if (!after) continue;
            if (c.querySelector && c.querySelector('table')) { found = c; return; }
            if (c.children && c.children.length >= 2) { found = c; return; }
            /* T2-002 (sweep v2): the holidays wire replaces the template
             * panel's 2 placeholder <p>s with 1 live row, so on the next
             * unify pass the body was a 1-child <div> and the lookup
             * missed it — a duplicate panel was built. A 1-child <div>
             * whose single child is a <p> is a list body too (the
             * heading row, badge and View All link are never divs with
             * a <p> child). */
            if (c.tagName === 'DIV' && c.children && c.children.length === 1 && c.children[0].tagName === 'P') { found = c; return; }
          }
        })(node);
        if (found) return { heading: h, panel: node, body: found };
      }
      return null;
    } catch (_) { return null; }
  }
  /* A count badge next to a heading (e.g. "2 today", the "3" circle,
   * "3 items remaining"): the first leaf matching the pattern in the
   * heading's own header row (at most two climbs -- climbing further
   * would wander into neighbouring sections and match their numbers). */
  function headingBadge(h, pattern) {
    try {
      var node = h;
      for (var i = 0; i < 2 && node; i++) {
        node = node.parentElement;
        if (!node) break;
        /* FIX (light-KPI bug 2026-11-17): never search a page-level
         * scope. A panelSec-built panel's heading sits 2 climbs below
         * <main>, so an unfound badge here used to return the first
         * bare number on the whole page (the TOTAL WORKFORCE KPI).
         * A badge lives in the heading's own row or section — if it is
         * not found there, there is no badge to update. */
        if (node === document.body || node.tagName === 'MAIN') break;
        var els = $$('*', node).filter(function (el) {
          return el !== h && !(el.contains && el.contains(h)) && el.children.length === 0 && pattern.test(txt(el));
        });
        if (els.length) return els[0];
      }
      return null;
    } catch (_) { return null; }
  }
  /* Rename a section heading. findHeading() substring-matches can return
   * a container (e.g. the "Company Pulse" header row, whose text is
   * short enough to match) -- in that case rename the heading leaf
   * inside it, so the subtitle and buttons in the row survive. */
  function renamePanelHeading(sec, newText) {
    try {
      if (!sec || !sec.heading) return;
      var h = sec.heading;
      if (/^(H1|H2|H3|H4|SPAN)$/.test(h.tagName) && !h.querySelector('h1,h2,h3,h4')) {
        h.textContent = newText; return;
      }
      var inner = h.querySelector('h1,h2,h3,h4,span');
      if (inner) inner.textContent = newText;
      else h.textContent = newText;
    } catch (_) {}
  }
  /* RV-07–RV-10: one honest row in place of a table's fictional rows. */
  function showTableEmpty(table, message) {
    try {
      if (!table) return false;
      var cols = 1;
      try {
        var hs = table.querySelectorAll('thead th, thead td');
        if (hs.length) cols = hs.length;
        else { var fr = table.querySelector('tr'); if (fr) cols = fr.children.length || 1; }
      } catch (_) {}
      var tbody = table.querySelector('tbody') || table;
      $$('tr', tbody).forEach(function (r) { if (!$$('th', r).length) r.remove(); });
      var tr = document.createElement('tr');
      var td = document.createElement('td');
      td.colSpan = cols;
      td.textContent = message;
      td.style.cssText = 'padding:12px;font:14px system-ui,sans-serif;';
      tr.appendChild(td);
      tbody.appendChild(tr);
      return true;
    } catch (_) { return false; }
  }
  /* RV-01–RV-03: replace a dashboard section's list/table body with one
   * honest line (the heading and "View All" link stay). */
  function showSectionEmpty(sec, message) {
    try {
      if (!sec) return false;
      var body = sec.body || sec;
      var table = body.querySelector ? body.querySelector('table') : null;
      if (table) return showTableEmpty(table, message);
      while (body.firstChild) body.removeChild(body.firstChild);
      var p = document.createElement('p');
      p.textContent = message;
      p.style.cssText = 'padding:12px;font:14px system-ui,sans-serif;';
      body.appendChild(p);
      return true;
    } catch (_) { return false; }
  }
  /* RV-01: the "Upcoming Events" section is fictional meetings; the live
   * source is GET /api/v1/hrms/holidays (no role gate). Renames the
   * heading to "Upcoming Holidays", lists upcoming holidays, count badge
   * = live upcoming count, honest empty state when none. */
  function wireUpcomingHolidays() {
    return api('holidays').then(function (d) {
      try {
        var all = (d && d.holidays) || [];
        var today = todayISO();
        var upcoming = all.filter(function (hol) { return String(hol.date || '') >= today; })
          .sort(function (a, b) { return String(a.date || '').localeCompare(String(b.date || '')); });
        var sec = panelForHeading('Upcoming Events');
        if (!sec) return;
        renamePanelHeading(sec, 'Upcoming Holidays');
        /* T2-003 (sweep v2): the phone-light template panel has no
         * badge element at all. A bare-number badge counts too; only
         * when neither pattern finds one is a badge created — inside
         * the panel's own heading, the light-KPI-fix pattern (create
         * the span, hold the reference, never search <main>). */
        var badge = headingBadge(sec.heading, /^\d+\s+today$/i) || headingBadge(sec.heading, /^\d+$/);
        if (badge) badge.textContent = fmtNum(upcoming.length);
        else {
          badge = document.createElement('span');
          badge.className = IS_DARK
            ? 'px-2 py-0.5 rounded-full bg-surface-container-high text-primary font-label-sm text-label-sm'
            : 'font-label-sm text-label-sm px-2.5 py-1 rounded-full bg-surface-container text-on-surface font-semibold';
          badge.style.marginLeft = '8px';
          badge.textContent = fmtNum(upcoming.length);
          sec.heading.appendChild(badge);
        }
        if (!upcoming.length) { showSectionEmpty(sec, 'No upcoming holidays.'); return; }
        replaceListItems(sec.body, upcoming, function (hol) {
          /* T2-001 (sweep v2): the raw ISO date leaked here on dark
           * desktop / dark phone / phone light; the unify-built panel
           * already formats via fmtDayMonthYear. */
          var dt = hol.date || '';
          if (/^\d{4}-\d{2}-\d{2}/.test(dt)) dt = fmtDayMonthYear(dt);
          return (hol.name || 'Holiday') + ' — ' + dt;
        });
      } catch (_) { warn('holidays'); }
    }).catch(function () { warn('holidays'); });
  }

  /* T2-004 (sweep v2): the audit trail had an API but no UI. Minimal
   * read-only list — Time / Actor / Action / Target / Result, newest
   * first (the API's own order, 200 rows max). No new API, no writes,
   * no filters: the list is the whole surface. HR admin only in the
   * UI; the API 403s everyone else honestly. */
  function wireAuditEvents() {
    var tbody = document.getElementById('hrms-audit-rows');
    var empty = document.getElementById('hrms-audit-empty');
    function showMsg(msg) {
      if (tbody) tbody.innerHTML = '<tr><td colspan="5" style="padding:12px;font:14px system-ui,sans-serif;">' + msg + '</td></tr>';
      if (empty) { empty.textContent = msg; empty.style.display = ''; }
    }
    if (!IS_HR_ADMIN) { showMsg('Audit events are visible to HR admins only.'); return; }
    api('audit-events').then(function (d) {
      var rows = (d && d.events) || [];
      if (!rows.length) { showMsg('No audit events recorded yet.'); return; }
      if (empty) empty.style.display = 'none';
      if (!tbody) return;
      tbody.innerHTML = '';
      rows.forEach(function (ev) {
        var tr = document.createElement('tr');
        var t = String(ev.event_time || '');
        if (/^\d{4}-\d{2}-\d{2}/.test(t)) {
          var tm = t.slice(11, 16);
          t = fmtDayMonthYear(t.slice(0, 10)) + (tm ? ' ' + tm : '');
        }
        var target = [ev.target_type || '', ev.target_id || ''].join(' ').trim();
        [t, ev.actor_id || ev.actor_type || '—', ev.action || '—', target || '—', ev.result || '—'].forEach(function (v) {
          var td = document.createElement('td');
          td.textContent = v;
          td.style.cssText = 'padding:8px;border-bottom:1px solid #e5e7eb;vertical-align:top;';
          tr.appendChild(td);
        });
        tbody.appendChild(tr);
      });
    }).catch(function () { showMsg('Could not load audit events.'); });
  }

  /* Label-driven field lookup: Stitch inputs carry no name/id. */
  function fieldNearLabel(labelPattern, container) {
    try {
      var root = container || document;
      var labels = $$('label', root);
      for (var i = 0; i < labels.length; i++) {
        if (!labelPattern.test(txt(labels[i]))) continue;
        var lab = labels[i];
        var forId = lab.getAttribute && lab.getAttribute('for');
        if (forId) { var byId = document.getElementById(forId); if (byId) return byId; }
        var parent = lab.parentElement;
        if (parent) {
          var f = parent.querySelector('input,select,textarea');
          if (f) return f;
        }
        var sib = lab.nextElementSibling;
        while (sib) {
          if (/^(INPUT|SELECT|TEXTAREA)$/.test(sib.tagName)) return sib;
          var inner = sib.querySelector && sib.querySelector('input,select,textarea');
          if (inner) return inner;
          sib = sib.nextElementSibling;
        }
      }
      return null;
    } catch (_) { return null; }
  }
  function fieldValue(field) {
    try {
      if (!field) return '';
      if (field.tagName === 'SELECT') {
        var opt = field.options[field.selectedIndex];
        return opt ? (opt.textContent || '').trim() : field.value;
      }
      return (field.value || '').trim();
    } catch (_) { return ''; }
  }

  /* Human sweep 2026-11-16 helpers. */
  /* HB-004: fieldValue() returns the option TEXT for selects; a select
   * that must send a server key (manager_id, employment_type) needs its
   * .value. */
  function fieldSelectValue(field) {
    if (!field) return '';
    if (field.tagName === 'SELECT') return field.value == null ? '' : String(field.value).trim();
    return fieldValue(field);
  }
  /* HB-001: auto-suggested next employee code from the live roster
   * ("EMP-001" + 1 -> "EMP-002"; codes that do not match EMP-<n> are
   * ignored). The suggestion is editable in the modal. */
  function nextEmpCode(emps) {
    var max = 0;
    (emps || []).forEach(function (e) {
      var m = /EMP-(\d+)/i.exec(String(e.emp_code || ''));
      if (m && Number(m[1]) > max) max = Number(m[1]);
    });
    return 'EMP-' + String(max + 1).padStart(3, '0');
  }
  /* HB-004: the server employment-type vocabulary (hrms_api.py). The
   * templates used to offer fictional labels (Full-Time Regular /
   * Contractor / Consultant / ...) that the server never sees. */
  var EMPLOYMENT_TYPES = [
    { value: 'full_time', label: 'Full Time' },
    { value: 'part_time', label: 'Part Time' },
    { value: 'contract', label: 'Contract' },
    { value: 'intern', label: 'Internship' }
  ];
  function empTypeLabel(v) {
    var found = null;
    EMPLOYMENT_TYPES.forEach(function (t) { if (t.value === v) found = t.label; });
    return found || (v ? String(v) : '—');
  }
  /* HB-003: "15 Jan 2023" style dates from a YYYY-MM-DD value. */
  function fmtDayMonthYear(iso) {
    if (!iso) return '—';
    var p = String(iso).slice(0, 10).split('-');
    if (p.length !== 3) return String(iso);
    var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    var m = Number(p[1]);
    return Number(p[2]) + ' ' + (MON[m - 1] || p[1]) + ' ' + p[0];
  }
  function tenureText(iso) {
    if (!iso) return '';
    var p = String(iso).slice(0, 10).split('-');
    if (p.length !== 3) return '';
    var start = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
    var now = new Date();
    var months = (now.getFullYear() - start.getFullYear()) * 12 + (now.getMonth() - start.getMonth());
    if (months < 0) return '';
    var y = Math.floor(months / 12), m = months % 12;
    var out = '';
    if (y) out += y + 'y';
    if (m) out += (out ? ' ' : '') + m + 'm';
    return out || '0m';
  }
  /* REFIX 2026-11-17 (P1 FAIL 1): findValueSibling was CALLED by
   * setLabeledValueAll but never DEFINED (introduced by fix commit
   * 1b65610) — the first call threw ReferenceError, swallowed by
   * wireEmployeeProfile's catch, aborting the whole profile fill AND
   * wireProfileEditButtons. Given a label element, return the element
   * that carries its value: the next element sibling with non-empty
   * text (the profile templates pair label/value spans as siblings
   * inside one row div, e.g. <span>Department</span><span>HR</span>),
   * or an input/select/textarea sibling for form <label>s. Returns
   * null when no value sibling exists — callers must skip then, never
   * clobber the label's parent. */
  function findValueSibling(el) {
    if (!el) return null;
    try {
      var sib = el.nextElementSibling;
      while (sib) {
        if (/^(INPUT|SELECT|TEXTAREA)$/.test(sib.tagName)) return sib;
        if (txt(sib).trim() !== '') return sib;
        sib = sib.nextElementSibling;
      }
    } catch (_) {}
    return null;
  }
  /* HB-003: setLabeledValue() fills only the FIRST matching label, so
   * the profile hero got live values while the Work Information
   * section kept the template's fictional ones (Engineering / Senior
   * Software Engineer). This fills EVERY match. `emptyText` is the
   * honest fallback when there is no live value ("—" by default). */
  function setLabeledValueAll(pattern, value, emptyText) {
    var v = (value == null || String(value).trim() === '') ? (emptyText == null ? '—' : emptyText) : String(value);
    $$('label').forEach(function (el) {
      if (!pattern.test(txt(el))) return;
      /* REFIX: no value sibling -> skip. The old fallback
       * (el.parentElement) overwrote the label AND its container with
       * just the value. */
      var val = findValueSibling(el);
      if (val && val !== el) val.textContent = v;
    });
    $$('span,div').forEach(function (el) {
      if (el.children.length) return;
      if (!pattern.test(txt(el))) return;
      var val = findValueSibling(el) || (el.parentElement ? el.parentElement.querySelector('span:not(:first-child)') : null);
      if (val && val !== el) val.textContent = v;
    });
  }
  /* HB-003: hero meta rows are an icon span followed by a value span
   * (no label). Fill the value next to the given material symbol. */
  function setIconValue(icon, value) {
    var v = (value == null || String(value).trim() === '') ? '—' : String(value);
    $$('span').forEach(function (el) {
      if (txt(el) !== icon) return;
      var parent = el.parentElement;
      if (!parent) return;
      var kids = parent.querySelectorAll('span');
      for (var i = 0; i < kids.length; i++) {
        if (kids[i] !== el && txt(kids[i]).trim() !== '' && kids[i] !== el) {
          kids[i].textContent = v;
          return;
        }
      }
    });
  }
  /* CB-005: the directory templates used to carry an inline
   * onclick="handleSaveEmployee()" on the Save button (light closed
   * the modal with no save; dark never defined it, so the click
   * threw a ReferenceError). The templates no longer carry any
   * inline handler — the save is owned by wireAddEmployeeSave(),
   * wired from init() outside the list fetch. This global no-op
   * stays only as defence, in case an old cached template still
   * calls it. */
  window.handleSaveEmployee = function () {};
  function findButtonsExact(text) {
    return $$('button,a').filter(function (b) { return txt(b) === text; });
  }
  /* REFIX 2026-11-17 (P1 FAIL 1 + HB-001 partial): most Stitch
   * buttons carry a leading material-icon span ("person_add",
   * "edit", ...) before their label, so txt(button) is e.g.
   * "person_add Add Employee" / "edit Edit Profile" — an exact
   * text match NEVER fires on them. That is why the Add Employee
   * opener never got its prefill listener (code field stayed empty)
   * and why the profile "Edit Profile" hero button was never wired.
   * buttonLabel() strips a leading icon word so call sites can match
   * the visible label. */
  function buttonLabel(b) {
    try {
      var t = txt(b);
      var icon = b.querySelector && b.querySelector('.material-symbols-outlined');
      if (icon) {
        var iw = txt(icon);
        if (iw && t.toLowerCase().indexOf(iw.toLowerCase()) === 0) t = t.slice(iw.length).trim();
      }
      return t;
    } catch (_) { return txt(b); }
  }
  function findButtonsContaining(text) {
    var low = text.toLowerCase();
    return $$('button,a').filter(function (b) {
      var t = txt(b).toLowerCase();
      return t && t.indexOf(low) !== -1 && t.length < 80;
    });
  }
  function formContainerOf(btn) {
    try {
      var node = btn;
      for (var i = 0; i < 8 && node; i++) {
        node = node.parentElement;
        if (!node) break;
        if (node.querySelectorAll && node.querySelectorAll('input,select,textarea').length >= 2) return node;
      }
      return btn.closest ? (btn.closest('form') || btn.parentElement) : btn.parentElement;
    } catch (_) { return null; }
  }
  function setLabeledValue(labelPattern, value) {
    try {
      if (value === undefined || value === null || value === '') return false;
      var labels = $$('label,div,span,p,dt');
      for (var i = 0; i < labels.length; i++) {
        var el = labels[i];
        if (el.children && el.children.length > 0) continue;
        var t = txt(el);
        if (!labelPattern.test(t)) continue;
        var parent = el.parentElement;
        if (parent) {
          var sibs = Array.prototype.slice.call(parent.children);
          var idx = sibs.indexOf(el);
          for (var j = idx + 1; j < sibs.length; j++) {
            if (txt(sibs[j])) { sibs[j].textContent = String(value); return true; }
          }
        }
        var next = el.nextElementSibling;
        if (next && txt(next)) { next.textContent = String(value); return true; }
      }
      return false;
    } catch (_) { return false; }
  }

  /* ------------------------------------------------------------------ */
  /* Chrome: title, nav, header identity, seats badge, greeting          */
  /* ------------------------------------------------------------------ */
  function applyTitle() {
    try { if (TITLES[SLUG]) document.title = 'HRMS — ' + TITLES[SLUG]; } catch (_) {}
  }

  function openMoreMenu() {
    try {
      var existing = document.getElementById('hrms-more-menu');
      if (existing) { existing.remove(); return; }
      var items = [
        ['recruitment', 'Recruitment'], ['payroll', 'Payroll'], ['performance', 'Performance'],
        ['employee-profile', 'Employee Profile'], ['settings', 'Settings']
      ];
      /* T2-004 (sweep v2): Audit Events is hr_admin-only. */
      if (IS_HR_ADMIN) items.push(['audit-events', 'Audit Events']);
      var overlay = document.createElement('div');
      overlay.id = 'hrms-more-menu';
      overlay.style.cssText = 'position:fixed;inset:0;z-index:99998;display:flex;align-items:flex-end;justify-content:center;' +
        'background:rgba(0,0,0,.45);';
      var sheet = document.createElement('div');
      sheet.style.cssText = 'width:100%;max-width:480px;border-radius:16px 16px 0 0;padding:16px 16px 28px;' +
        (IS_DARK ? 'background:#1f2937;color:#f9fafb;' : 'background:#fff;color:#111827;');
      items.forEach(function (pair) {
        var a = document.createElement('a');
        a.href = routeFor(pair[0]);
        a.textContent = pair[1];
        a.style.cssText = 'display:block;padding:12px 8px;font:15px system-ui,sans-serif;text-decoration:none;' +
          (IS_DARK ? 'color:#f9fafb;border-bottom:1px solid #374151;' : 'color:#111827;border-bottom:1px solid #e5e7eb;');
        sheet.appendChild(a);
      });
      var rep = document.createElement('a');
      rep.href = routeFor('reports');
      rep.textContent = 'Reports';
      rep.style.cssText = 'display:block;padding:12px 8px;font:15px system-ui,sans-serif;text-decoration:none;' +
        (IS_DARK ? 'color:#f9fafb;border-bottom:1px solid #374151;' : 'color:#111827;border-bottom:1px solid #e5e7eb;');
      sheet.appendChild(rep);
      var close = document.createElement('button');
      close.type = 'button'; close.textContent = 'Close';
      close.style.cssText = 'display:block;width:100%;padding:12px 8px;margin-top:8px;font:15px system-ui,sans-serif;cursor:pointer;border-radius:8px;' +
        (IS_DARK ? 'background:#374151;color:#f9fafb;border:1px solid #4b5563;' : 'background:#f3f4f6;color:#111827;border:1px solid #e5e7eb;');
      close.addEventListener('click', function () { overlay.remove(); });
      sheet.appendChild(close);
      overlay.addEventListener('click', function (e) { if (e.target === overlay) overlay.remove(); });
      overlay.appendChild(sheet);
      document.body.appendChild(overlay);
    } catch (_) {}
  }

  /* ------------------------------------------------------------------ */
  /* Quick Action menu (header "+ Quick Action" button)                  */
  /* ------------------------------------------------------------------ */
  /* QA-001 (2026-11-17): the header button shipped in all 29 HRMS
   * templates with no id, no handler and no menu — a dead click
   * (browser-verified: DOM byte-identical after click, zero console
   * errors). It is wired here, in bridge.js, so one change covers
   * every template, theme and mobile variant. The menu mirrors the
   * standalone HRMS "Quick actions" card vocabulary. */
  var qaDocHandler = null, qaKeyHandler = null;

  function quickActionItems() {
    var items = [];
    if (IS_HR_ADMIN) {
      items.push({ icon: 'person_add', label: 'Add Employee', sub: 'Create a new employee record', act: 'add-employee' });
    }
    items.push({ icon: 'event_available', label: 'Clock In / Out', sub: 'Record today\u2019s attendance', act: 'attendance' });
    items.push({ icon: 'event_busy', label: 'Request Leave', sub: 'Apply for CL, SL or EL', act: 'leave' });
    items.push({ icon: 'credit_card', label: 'View Payroll', sub: 'Runs, payslips and finalisation', act: 'payroll' });
    return items;
  }

  function closeQuickActionMenu() {
    try {
      var m = document.getElementById('hrms-quick-menu');
      if (m) m.remove();
      var btn = document.getElementById('hrms-quick-action-btn');
      if (btn) btn.setAttribute('aria-expanded', 'false');
      if (qaDocHandler) { document.removeEventListener('click', qaDocHandler, true); qaDocHandler = null; }
      if (qaKeyHandler) { document.removeEventListener('keydown', qaKeyHandler, true); qaKeyHandler = null; }
    } catch (_) {}
  }

  /* Desktop route (no /m/ prefix): the mobile templates have no add
   * modal (light mobile employees has a dead #add-employee-btn, dark
   * has none) and no clock control (mobile attendance is read-only),
   * so the two actions that need those controls route to the desktop
   * screen, which is responsive and works at phone width. */
  function routeForDesktop(slug) {
    return IS_DARK ? '/hrms/' + slug + '?theme=dark' : '/hrms/' + slug;
  }

  function quickActionGo(item) {
    try {
      closeQuickActionMenu();
      if (item.act === 'add-employee') {
        if (SLUG === 'employees' && !IS_MOBILE) {
          // Already there: open the directory's own add modal now.
          var opener = document.getElementById('add-employee-btn');
          if (opener) { opener.click(); return; }
        }
        // Cross-page handoff: the employees screen opens the modal on
        // arrival (consumeQuickActionFlag, below). Desktop route: the
        // mobile employees template has no add modal.
        try { sessionStorage.setItem('hrms-qa', 'open-add'); } catch (_) {}
        window.location.href = routeForDesktop('employees');
        return;
      }
      var slug = item.act === 'attendance' ? 'attendance'
        : item.act === 'leave' ? 'leave-management' : 'payroll';
      /* Clock In / Out also needs the desktop screen: the mobile
       * attendance template has no clock control. */
      window.location.href = item.act === 'attendance' ? routeForDesktop('attendance') : routeFor(slug);
    } catch (_) {}
  }

  function quickActionRow(item) {
    var b = document.createElement('button');
    b.type = 'button';
    b.setAttribute('role', 'menuitem');
    b.style.cssText = 'display:flex;align-items:flex-start;gap:10px;width:100%;text-align:left;padding:10px 12px;' +
      'background:transparent;border:0;cursor:pointer;border-radius:8px;' +
      'font:14px system-ui,sans-serif;' + (IS_DARK ? 'color:#f9fafb;' : 'color:#111827;');
    b.addEventListener('mouseenter', function () { try { b.style.background = IS_DARK ? '#374151' : '#f3f4f6'; } catch (_) {} });
    b.addEventListener('mouseleave', function () { try { b.style.background = 'transparent'; } catch (_) {} });
    b.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); quickActionGo(item); });
    var ic = document.createElement('span');
    ic.className = 'material-symbols-outlined';
    ic.textContent = item.icon;
    /* Fixed-width icon slot: if the icon font fails to load, bridge's
     * symbol fallback hides the ligature with visibility:hidden, which
     * keeps its (wide) layout box — the fixed width + overflow clip
     * keep the label column full-width in that case too. */
    ic.style.cssText = 'font-size:20px;line-height:1.4;width:20px;flex:none;text-align:center;overflow:hidden;' + (IS_DARK ? 'color:#93c5fd;' : 'color:#2563eb;');
    var tx = document.createElement('span');
    tx.style.cssText = 'display:block;';
    var lb = document.createElement('span');
    lb.style.cssText = 'display:block;font-weight:600;';
    lb.textContent = item.label;
    var sb = document.createElement('span');
    sb.style.cssText = 'display:block;font-size:12px;' + (IS_DARK ? 'color:#9ca3af;' : 'color:#6b7280;');
    sb.textContent = item.sub;
    tx.appendChild(lb); tx.appendChild(sb);
    b.appendChild(ic); b.appendChild(tx);
    return b;
  }

  function openQuickActionMenu(btn) {
    try {
      closeQuickActionMenu();
      btn.setAttribute('aria-expanded', 'true');
      var items = quickActionItems();
      if (window.innerWidth < 640) {
        /* Narrow screens: bottom sheet, mirroring openMoreMenu(). */
        var overlay = document.createElement('div');
        overlay.id = 'hrms-quick-menu';
        overlay.setAttribute('role', 'menu');
        overlay.style.cssText = 'position:fixed;inset:0;z-index:99998;display:flex;align-items:flex-end;justify-content:center;background:rgba(0,0,0,.45);';
        var sheet = document.createElement('div');
        sheet.style.cssText = 'width:100%;max-width:480px;border-radius:16px 16px 0 0;padding:16px 16px 28px;' +
          (IS_DARK ? 'background:#1f2937;color:#f9fafb;' : 'background:#fff;color:#111827;');
        var title = document.createElement('div');
        title.textContent = 'Quick Action';
        title.style.cssText = 'font:600 15px system-ui,sans-serif;padding:4px 8px 10px;';
        sheet.appendChild(title);
        items.forEach(function (item) { sheet.appendChild(quickActionRow(item)); });
        var closeBtn = document.createElement('button');
        closeBtn.type = 'button'; closeBtn.textContent = 'Close';
        closeBtn.style.cssText = 'display:block;width:100%;padding:12px 8px;margin-top:8px;font:15px system-ui,sans-serif;cursor:pointer;border-radius:8px;' +
          (IS_DARK ? 'background:#374151;color:#f9fafb;border:1px solid #4b5563;' : 'background:#f3f4f6;color:#111827;border:1px solid #e5e7eb;');
        closeBtn.addEventListener('click', function () { closeQuickActionMenu(); });
        sheet.appendChild(closeBtn);
        overlay.addEventListener('click', function (e) { if (e.target === overlay) closeQuickActionMenu(); });
        overlay.appendChild(sheet);
        document.body.appendChild(overlay);
      } else {
        /* Desktop: dropdown anchored under the button (its parent is
         * the template's .relative wrapper). */
        var parent = btn.parentElement;
        if (parent) { try { parent.style.position = 'relative'; } catch (_) {} }
        var menu = document.createElement('div');
        menu.id = 'hrms-quick-menu';
        menu.setAttribute('role', 'menu');
        menu.style.cssText = 'position:absolute;top:calc(100% + 8px);right:0;z-index:99999;min-width:264px;' +
          'border-radius:12px;padding:6px;' +
          (IS_DARK ? 'background:#1f2937;color:#f9fafb;border:1px solid #374151;box-shadow:0 12px 32px rgba(0,0,0,.45);'
                   : 'background:#fff;color:#111827;border:1px solid #e5e7eb;box-shadow:0 12px 32px rgba(0,0,0,.18);');
        items.forEach(function (item) { menu.appendChild(quickActionRow(item)); });
        (parent || document.body).appendChild(menu);
      }
      qaDocHandler = function (e) {
        var m = document.getElementById('hrms-quick-menu');
        if (m && !m.contains(e.target) && e.target !== btn && !btn.contains(e.target)) closeQuickActionMenu();
      };
      document.addEventListener('click', qaDocHandler, true);
      qaKeyHandler = function (e) { if (e.key === 'Escape') closeQuickActionMenu(); };
      document.addEventListener('keydown', qaKeyHandler, true);
    } catch (_) {}
  }

  function wireQuickAction() {
    try {
      var btn = null;
      $$('button').forEach(function (b) {
        if (btn) return;
        var t = b.textContent || '';
        var al = b.getAttribute('aria-label') || '';
        /* Two template variants: the header button carries the text
         * "Quick Action"; the mobile dashboards carry an icon-only
         * "+" button with aria-label "Quick Action(s)". */
        if (t.indexOf('Quick Action') !== -1 || /quick actions?/i.test(al)) btn = b;
      });
      if (!btn || btn.dataset.qaWired) return;
      btn.dataset.qaWired = '1';
      btn.id = 'hrms-quick-action-btn';
      btn.setAttribute('aria-haspopup', 'true');
      btn.setAttribute('aria-expanded', 'false');
      /* QA-001: the header button hides below the sm breakpoint
       * (hidden sm:flex), so on phones it never rendered at all. Show
       * it at every width; on narrow screens collapse to the + icon
       * so the crowded phone header still fits. Icon spans get fixed
       * widths: with the icon font unloaded, the symbol fallback
       * hides the ligature with visibility:hidden, which keeps its
       * (wide) layout box and would otherwise blow the button out
       * past the viewport edge. */
      try {
        btn.classList.remove('hidden');
        btn.classList.add('flex');
        if (window.innerWidth < 640) {
          Array.prototype.forEach.call(btn.querySelectorAll('span'), function (sp) {
            var st = (sp.textContent || '').trim();
            if (st === 'Quick Action') { sp.style.display = 'none'; return; }
            if (sp.classList && sp.classList.contains('material-symbols-outlined')) {
              sp.style.width = '20px'; sp.style.overflow = 'hidden';
              sp.style.flex = 'none'; sp.style.textAlign = 'center';
            }
          });
        }
      } catch (_) {}
      btn.addEventListener('click', function (e) {
        e.preventDefault(); e.stopPropagation();
        if (document.getElementById('hrms-quick-menu')) { closeQuickActionMenu(); return; }
        openQuickActionMenu(btn);
      });
    } catch (_) {}
  }

  /* Cross-page handoff for the menu's Add Employee action: the
   * employees screen opens its own add modal on arrival (the modal
   * open is the template's inline handler on #add-employee-btn;
   * bridge only prefills it). Waits for bridge's prefill wiring
   * (dataset.rvcAddWired) so the modal opens prefilled, and clicks
   * anyway after ~6s so a slow list fetch never strands the action. */
  function consumeQuickActionFlag() {
    try {
      var flag = null;
      try { flag = sessionStorage.getItem('hrms-qa'); } catch (_) {}
      if (!flag) return;
      try { sessionStorage.removeItem('hrms-qa'); } catch (_) {}
      /* Desktop employees screen only: the mobile template has no
       * add modal (its #add-employee-btn is dead on light, absent on
       * dark), and quickActionGo routes the action to the desktop
       * screen, so this guard only fires on a stale/odd flag. */
      if (flag !== 'open-add' || SLUG !== 'employees' || IS_MOBILE) return;
      var tries = 0;
      var tick = function () {
        tries++;
        try {
          var opener = document.getElementById('add-employee-btn');
          if (opener && opener.offsetParent !== null && (opener.dataset.rvcAddWired || tries >= 24)) {
            opener.click();
            return;
          }
        } catch (_) {}
        if (tries < 24) setTimeout(tick, 250);
      };
      tick();
    } catch (_) {}
  }

  function applyNav() {
    try {
      var links = $$('a[data-path]');
      links.forEach(function (a) {
        try {
          var raw = a.getAttribute('data-path') || '';
          if (raw === 'more' || raw === 'more-menu') {
            a.setAttribute('href', '#');
            a.addEventListener('click', function (e) { e.preventDefault(); openMoreMenu(); });
            return;
          }
          // B1 (item 3): reports is a real screen now — the generic
          // branch below routes it; the old toast-only special case
          // is deleted with this edit.
          var slug = raw === 'leave' ? 'leave-management' : raw;
          if (NAV_SLUGS.indexOf(slug) !== -1) {
            a.setAttribute('href', routeFor(slug));
            if (slug === SLUG) a.setAttribute('aria-current', 'page');
          }
          // Any other data-path value (footer/legal links) is left untouched.
        } catch (_) {}
      });
      /* T2-004 (sweep v2): Audit Events has no template nav entry (the
       * templates predate it) — inject it into the sidebar nav that
       * holds Settings, hr_admin only; hide any template copy of the
       * link for everyone else. */
      try {
        $$('a[data-path="audit-events"]').forEach(function (a) {
          if (!IS_HR_ADMIN) a.style.display = 'none';
        });
        if (IS_HR_ADMIN && !document.querySelector('aside a[data-path="audit-events"]')) {
          var setLink = document.querySelector('a[data-path="settings"]');
          if (setLink && setLink.parentElement) {
            var au = document.createElement('a');
            au.setAttribute('data-path', 'audit-events');
            au.href = routeFor('audit-events');
            au.className = setLink.className;
            au.innerHTML = '<span class="material-symbols-outlined text-[20px]">history</span><span>Audit Events</span>';
            if (SLUG === 'audit-events') au.setAttribute('aria-current', 'page');
            setLink.parentElement.insertBefore(au, setLink.nextSibling);
          }
        }
      } catch (_) {}
      // Mobile screens with no nav at all: inject a compact top strip.
      if (!links.length && NAV_SLUGS.indexOf(SLUG) !== -1) {
        var nav = document.createElement('nav');
        nav.setAttribute('aria-label', 'HRMS');
        nav.style.cssText = 'display:flex;gap:4px;overflow-x:auto;padding:8px 10px;position:sticky;top:0;z-index:9990;' +
          'font:13px system-ui,sans-serif;white-space:nowrap;' +
          (IS_DARK ? 'background:#111827;color:#f9fafb;border-bottom:1px solid #374151;'
                   : 'background:#ffffff;color:#111827;border-bottom:1px solid #e5e7eb;');
        NAV_SLUGS.forEach(function (s) {
          if (s === 'audit-events' && !IS_HR_ADMIN) return;
          var a = document.createElement('a');
          a.href = routeFor(s);
          a.textContent = TITLES[s] || s;
          a.style.cssText = 'padding:8px 10px;border-radius:8px;text-decoration:none;' +
            (s === SLUG
              ? (IS_DARK ? 'background:#374151;color:#fff;font-weight:600;' : 'background:#111827;color:#fff;font-weight:600;')
              : (IS_DARK ? 'color:#d1d5db;' : 'color:#374151;'));
          nav.appendChild(a);
        });
        document.body.insertBefore(nav, document.body.firstChild);
      }
    } catch (_) {}
  }

  function applyChrome() {
    try {
      var walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, null);
      var nodes = [];
      var node;
      while ((node = walker.nextNode())) nodes.push(node);
      nodes.forEach(function (tn) {
        try {
          var v = tn.nodeValue || '';
          if (v.indexOf('Sarah Jenkins') !== -1) tn.nodeValue = v.replace(/Sarah Jenkins/g, USER.display_name || USER.name || 'User');
          else if (v.trim() === 'Chief People Officer') tn.nodeValue = ROLE_LABEL;
          if ((tn.nodeValue || '').indexOf('Good morning, Manish!') !== -1) {
            tn.nodeValue = tn.nodeValue.replace('Manish', firstNameOf() || 'there');
          }
        } catch (_) {}
      });
    } catch (_) {}
    /* RV-18/RV-19: templates now carry neutral placeholders ("—" name,
     * blank role, "Good day" greeting, "—" avatar/seats) with ids; fill
     * them from the live user here. The walker above stays as a fallback
     * for any template instance the id pass missed. */
    try {
      var nameEl = document.getElementById('hrms-user-name');
      if (nameEl) nameEl.textContent = USER.display_name || USER.name || USER.email || '—';
      var roleEl = document.getElementById('hrms-user-role');
      if (roleEl) roleEl.textContent = ROLE_LABEL;
      var avEl = document.getElementById('hrms-avatar');
      if (avEl) avEl.textContent = initialsOf(USER.display_name || USER.name || USER.email || '');
      var greetEl = document.getElementById('hrms-greeting');
      if (greetEl) {
        var fn = firstNameOf();
        var hr = new Date().getHours();
        var part = hr < 12 ? 'morning' : hr < 18 ? 'afternoon' : 'evening';
        var gtext = fn ? ('Good ' + part + ', ' + fn + '!') : 'Good day';
        var gdone = false;
        try {
          var gnodes = greetEl.childNodes;
          for (var gi = 0; gi < gnodes.length; gi++) {
            if (gnodes[gi].nodeType === 3 && (gnodes[gi].nodeValue || '').trim()) {
              gnodes[gi].nodeValue = ' ' + gtext + ' ';
              gdone = true; break;
            }
          }
        } catch (_) {}
        if (!gdone) greetEl.textContent = gtext;
      }
    } catch (_) {}
    /* RV-18: seats badge by id, from the live employee count. Only
     * fetched when a badge exists (auth screens have none). A failed
     * fetch leaves the honest "— Seats" placeholder in place. */
    try {
      var seatsEl = document.getElementById('hrms-seats-badge');
      if (seatsEl) {
        api('dashboard').then(function (d) {
          try {
            var c = d && d.counts && d.counts.employees;
            if (c != null) seatsEl.textContent = fmtNum(c) + ' Seats';
          } catch (_) {}
        }).catch(function () {});
      }
    } catch (_) {}
  }
  function applySeatsBadge(count) {
    try {
      if (count == null) return;
      var walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, null);
      var node;
      while ((node = walker.nextNode())) {
        try {
          var v = node.nodeValue || '';
          if (/(?:[\d,]+|—)\s*Seats/.test(v)) node.nodeValue = v.replace(/(?:[\d,]+|—)\s*Seats/, fmtNum(count) + ' Seats');
        } catch (_) {}
      }
    } catch (_) {}
  }

  /* ------------------------------------------------------------------ */
  /* Dashboard stat cards                                                */
  /* ------------------------------------------------------------------ */
  function updateStat(labelPattern, value) {
    try {
      if (value === undefined || value === null) return;
      var els = $$('*');
      for (var i = 0; i < els.length; i++) {
        var el = els[i];
        if (el.children && el.children.length > 0) continue;
        var t = txt(el);
        if (!t || !labelPattern.test(t) || t.length > 60) continue;
        var node = el;
        for (var d = 0; d < 5 && node; d++) {
          node = node.parentElement;
          if (!node) break;
          var nums = $$('*', node).filter(function (c) {
            return c.children.length === 0 && /^[\d,]+%?$/.test(txt(c)) && c !== el;
          });
          if (nums.length) {
            var best = nums[0];
            nums.forEach(function (c) {
              if (txt(c).replace(/[^0-9]/g, '').length > txt(best).replace(/[^0-9]/g, '').length) best = c;
            });
            best.textContent = fmtNum(value);
            return;
          }
        }
      }
    } catch (_) {}
  }

  /* ------------------------------------------------------------------ */
  /* Role gating (server enforces regardless)                            */
  /* ------------------------------------------------------------------ */
  var WRITE_BUTTON = /^(save|add|create|submit|approve|reject|process|launch|authorize|request|arm|execute|push|commit|flush)/i;
  function hideWriteButtons(scope) {
    try {
      $$('button,a', scope || document).forEach(function (b) {
        var t = txt(b);
        if (WRITE_BUTTON.test(t)) { b.style.display = 'none'; b.disabled = true; }
      });
    } catch (_) {}
  }
  function applyRoleGating() {
    try { if (IS_AUDITOR) hideWriteButtons(); } catch (_) {}
  }

  /* ------------------------------------------------------------------ */
  /* Leave balances (shared by profile + leave screens)                  */
  /* ------------------------------------------------------------------ */
  function applyLeaveBalances(balances) {
    try {
      function pick(label) {
        if (/sick/i.test(label)) return balances.SL;
        if (/casual|personal/i.test(label)) return balances.CL;
        if (/annual/i.test(label)) return balances.EL || balances.CL;
        if (/\bCL\b/.test(label)) return balances.CL;
        if (/\bSL\b/.test(label)) return balances.SL;
        if (/\bEL\b/.test(label)) return balances.EL;
        return null;
      }
      $$('*').forEach(function (el) {
        try {
          if (el.children.length > 0) return;
          var t = txt(el);
          if (!t || t.length > 60) return;
          if (!/(annual|sick|casual|personal|\bCL\b|\bSL\b|\bEL\b)/i.test(t)) return;
          var bal = pick(t);
          if (!bal) return;
          var node = el;
          for (var d = 0; d < 5 && node; d++) {
            node = node.parentElement;
            if (!node) break;
            var nums = $$('*', node).filter(function (c) {
              return c.children.length === 0 && /\d+\s*\/\s*\d+/.test(txt(c));
            });
            if (nums.length) { nums[0].textContent = bal.balance + ' / ' + bal.entitlement + ' Days Left'; return; }
            var days = $$('*', node).filter(function (c) {
              return c.children.length === 0 && /^\d+\s*days?$/i.test(txt(c));
            });
            if (days.length) { days[0].textContent = bal.balance + ' Days'; return; }
            /* THEME-UNI E5: the dark cards read "12 of 20 days" — the
             * same balance rewritten in their own format. */
            var ofDays = $$('*', node).filter(function (c) {
              return c.children.length === 0 && /^\d+\s*of\s*\d+\s*days?$/i.test(txt(c));
            });
            if (ofDays.length) { ofDays[0].textContent = bal.balance + ' of ' + bal.entitlement + ' days'; return; }
          }
        } catch (_) {}
      });
    } catch (_) {}
  }

  /* ------------------------------------------------------------------ */
  /* Dashboard charts — live data (I7, Phase 3 §5.1)                     */
  /* Dashboard date (§5.3) + icon-font fallback (§5.6)                   */
  /* ------------------------------------------------------------------ */
  function escHtml(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
    });
  }
  // Donut/bar palette per theme — the colours the static templates
  // already used, so the live charts look like the design.
  var DEPT_COLORS_LIGHT = ['#004ac6', '#6063ee', '#4648d4', '#632ecd', '#7d4ce7', '#2563eb', '#9333ea', '#0891b2'];
  var DEPT_COLORS_DARK = ['#4d8eff', '#d0bcff', '#4edea3', '#f59e0b', '#ec4899', '#64748b', '#38bdf8', '#a78bfa'];
  function deptColor(i) {
    var pal = IS_DARK ? DEPT_COLORS_DARK : DEPT_COLORS_LIGHT;
    return pal[i % pal.length];
  }
  var DONUT_C = 2 * Math.PI * 38; // r=38 circles in both dashboard donuts

  /* THEME-UNI E6: stale template dates. Any leaf text that is still
   * one of the hardcoded Stitch dates is rewritten to the live date /
   * month on every HRMS page (desktop + mobile): the mobile attendance
   * "Apr 22, 2025" spans have no id, the payroll "April 2025" month
   * label/select does, so the sweep covers both shapes. */
  function rvcFixStaleDates() {
    try {
      var now = new Date();
      var todayShort = rvcDateShort(now);
      var monthLabel = rvcMonthLabel(currentMonth());
      $$('*').forEach(function (el) {
        try {
          if (el.children.length > 0) return;
          var t = txt(el);
          if (t === 'Apr 22, 2025') { el.textContent = todayShort; return; }
          if (t === 'April 2025') { el.textContent = monthLabel; return; }
          if (t === 'November 2024' || t === 'November 2024 \u00b7 Team Schedule') { el.textContent = monthLabel + ' \u00b7 Team Schedule'; return; }
        } catch (_) {}
      });
      var payMonth = document.getElementById('hrms-pay-month');
      if (payMonth) payMonth.textContent = monthLabel;
      $$('select').forEach(function (sel) {
        try {
          Array.prototype.forEach.call(sel.options || [], function (o) {
            if (/April 2025/.test(o.textContent)) o.textContent = o.textContent.replace(/April 2025/g, monthLabel);
          });
        } catch (_) {}
      });
    } catch (_) {}
  }

  // I7 §5.3: the mobile + dark-desktop dashboards hardcoded
  // "Tue, 22 Apr 2025". Templates carry id="hrms-live-date" on that
  // span; fill it with the real current date, same format.
  function applyLiveDate() {
    try {
      var el = document.getElementById('hrms-live-date');
      if (!el) return;
      el.textContent = new Date().toLocaleDateString('en-GB', {weekday: 'short', day: '2-digit', month: 'short', year: 'numeric'});
    } catch (_) {}
  }

  // I7 §5.6: when the Material Symbols font is blocked (sandbox MITM,
  // offline, content blocker) every icon renders as its ligature word
  // ("group", "check_circle", ...), which also breaks the phone header
  // and bottom-nav layout. If the font is not actually available, hide
  // the ligature text (layout space is kept) instead of showing words.
  function applySymbolFontFallback() {
    try {
      if (!document.fonts || !document.fonts.check) return;
      var done = false;
      var check = function () {
        if (done) return;
        done = true;
        try {
          if (!document.fonts.check('16px "Material Symbols Outlined"')) {
            document.documentElement.classList.add('hrms-no-symbols');
            var st = document.createElement('style');
            st.textContent = '.hrms-no-symbols .material-symbols-outlined{visibility:hidden !important;}';
            document.head.appendChild(st);
          }
        } catch (_) {}
      };
      try {
        var p = document.fonts.load ? document.fonts.load('16px "Material Symbols Outlined"', 'group') : null;
        if (p && p.then) {
          var to = setTimeout(check, 2500);
          p.then(function () { clearTimeout(to); check(); }, function () { clearTimeout(to); check(); });
        } else { setTimeout(check, 800); }
      } catch (_) { setTimeout(check, 800); }
    } catch (_) {}
  }

  // Shared honest "no data yet" note for chart containers.
  function noDataNote(msg) {
    return '<p style="color:inherit;opacity:.65;font-size:13px;line-height:1.5;margin:0;padding:12px 4px;">' + escHtml(msg) + '</p>';
  }

  // I7 §5.1: rebuild the department charts from d.by_department
  // ([{department, headcount, share}], headcount desc). Containers
  // (ids added to the desktop dashboard templates):
  //   #hrms-dept-donut   — the donut <svg> (light + dark)
  //   #hrms-dept-legend  — the donut legend list (light + dark)
  //   #hrms-divisions-bar / #hrms-divisions-legend — light stacked bar
  //   #hrms-divisions    — dark headcount bar list
  // No active employees -> honest note, never invented rows.
  function renderDeptCharts(byDept, total) {
    try {
      var list = Array.isArray(byDept) ? byDept : [];
      var donut = document.getElementById('hrms-dept-donut');
      if (donut) {
        try {
          var circles = donut.querySelectorAll('circle');
          var sw = '12';
          if (circles.length) {
            sw = circles[0].getAttribute('stroke-width') || '12';
            for (var ci = 1; ci < circles.length; ci++) circles[ci].remove();
          }
          var off = 0;
          var NS = 'http://www.w3.org/2000/svg';
          list.forEach(function (dpt, i) {
            var len = DONUT_C * ((dpt && dpt.share) || 0) / 100;
            if (len <= 0) return;
            var c = document.createElementNS(NS, 'circle');
            c.setAttribute('cx', '50'); c.setAttribute('cy', '50');
            c.setAttribute('fill', 'none'); c.setAttribute('r', '38');
            c.setAttribute('stroke', deptColor(i));
            c.setAttribute('stroke-width', sw);
            c.setAttribute('stroke-dasharray', len.toFixed(1) + ' ' + DONUT_C.toFixed(1));
            c.setAttribute('stroke-dashoffset', String(-off.toFixed(1)));
            c.setAttribute('class', 'transition-all duration-500');
            donut.appendChild(c);
            off += len;
          });
        } catch (_) {}
      }
      var legend = document.getElementById('hrms-dept-legend');
      if (legend) {
        if (!list.length) {
          legend.innerHTML = noDataNote('No employees yet — the department breakdown will appear here.');
        } else {
          legend.innerHTML = list.map(function (dpt, i) {
            return '<div class="flex items-center justify-between gap-x-3 text-body-sm font-body-sm">' +
              '<span class="flex items-center gap-2"><span class="w-2.5 h-2.5 rounded-full" style="background:' + deptColor(i) + '"></span>' +
              '<span class="text-on-surface">' + escHtml(dpt.department) + '</span></span>' +
              '<span class="font-data-mono-md text-data-mono-md text-on-surface">' + Number(dpt.share).toFixed(1) + '%</span></div>';
          }).join('');
        }
      }
      var bar = document.getElementById('hrms-divisions-bar');
      if (bar) {
        if (!list.length) {
          bar.innerHTML = '';
        } else {
          bar.innerHTML = list.map(function (dpt, i) {
            return '<div class="h-full" style="width:' + Number(dpt.share).toFixed(1) + '%;background:' + deptColor(i) + '" title="' +
              escHtml(dpt.department) + ': ' + fmtNum(dpt.headcount) + '"></div>';
          }).join('');
        }
      }
      var barLegend = document.getElementById('hrms-divisions-legend');
      if (barLegend) {
        if (!list.length) {
          barLegend.innerHTML = noDataNote('No employees yet — division headcount will appear here.');
        } else {
          barLegend.innerHTML = list.map(function (dpt, i) {
            return '<div class="flex items-center gap-1.5"><span class="w-2 h-2 rounded-full" style="background:' + deptColor(i) + '"></span>' +
              '<span>' + escHtml(dpt.department) + ' (' + fmtNum(dpt.headcount) + ')</span></div>';
          }).join('');
          /* HB-016 (human sweep 2026-11-16): "Allocated" used to sum
           * the rounded per-division shares, so 33.3% x 3 read
           * "99.9% Allocated" for a fully-covered headcount. It is now
           * the live headcount share: sum of the division headcounts
           * over the dashboard total (100.0% when the full headcount
           * is shown). */
          var alloc = document.getElementById('hrms-allocated-label');
          if (alloc) {
            var shown = 0;
            list.forEach(function (dpt) { shown += Number(dpt.headcount) || 0; });
            var tot = (typeof total === 'number' && total > 0) ? total : shown;
            alloc.textContent = (tot ? (100 * shown / tot) : 0).toFixed(1) + '% Allocated';
          }
        }
      }
      var head = document.getElementById('hrms-divisions');
      if (head) {
        if (!list.length) {
          head.innerHTML = noDataNote('No employees yet — department headcount will appear here.');
        } else {
          var max = 0;
          list.forEach(function (dpt) { if (dpt.headcount > max) max = dpt.headcount; });
          head.innerHTML = list.map(function (dpt, i) {
            var w = max ? Math.round(100 * dpt.headcount / max) : 0;
            return '<div class="flex items-center gap-space-sm">' +
              '<span class="w-36 shrink-0 font-body-sm text-body-sm text-on-surface-variant truncate">' + escHtml(dpt.department) + '</span>' +
              '<div class="flex-1 h-2 bg-surface-container rounded-full overflow-hidden">' +
              '<div class="h-full rounded-full" style="width:' + w + '%;background:' + deptColor(i) + '"></div></div>' +
              '<span class="w-7 text-right font-data-mono text-data-mono font-semibold text-on-surface">' + fmtNum(dpt.headcount) + '</span></div>';
          }).join('');
        }
      }
    } catch (_) {}
  }

  // I7 §5.1: rebuild the attendance trend from d.attendance_trend
  // (6 months, {label, present, absent, leave, has_data, present_rate}).
  // Three container kinds, one per template family:
  //   #hrms-trend-line — light desktop SVG line chart (present_rate)
  //   #hrms-trend-bars — dark desktop div bars (present/absent/leave %)
  //   #hrms-trend-svg  — mobile SVG bar charts (present/absent/leave %)
  // A month with no rows contributes nothing; if no month has any rows
  // the chart shows an honest "no data yet" note, never invented bars.
  function renderTrendChart(trend) {
    try {
      var months = Array.isArray(trend) ? trend : [];
      var line = document.getElementById('hrms-trend-line');
      if (line) renderTrendLine(line, months);
      var bars = document.getElementById('hrms-trend-bars');
      if (bars) renderTrendBars(bars, months);
      var svg = document.getElementById('hrms-trend-svg');
      if (svg) renderTrendSvg(svg, months);
    } catch (_) {}
  }
  function renderTrendLine(box, months) {
    try {
      var anyData = months.some(function (m) { return m && m.has_data; });
      if (!months.length || !anyData) {
        box.innerHTML = noDataNote('No attendance data yet — clock-ins and approved leave will appear here once recorded.');
        return;
      }
      /* HB-016: the watermark is the highest REAL monthly present
       * rate, labelled with the month it belongs to ("100.0% High
       * Watermark (Oct)"). Months with no attendance rows are
       * skipped, so a zero-row month can no longer be implied. */
      var max = null, maxLabel = null;
      months.forEach(function (m) {
        if (m && typeof m.present_rate === 'number' && (max == null || m.present_rate > max)) {
          max = m.present_rate;
          maxLabel = m.month ? rvcMonthLabel(m.month) : null;
        }
      });
      var pts = [];
      months.forEach(function (m, i) {
        if (!m || typeof m.present_rate !== 'number') return;
        var x = months.length > 1 ? i * (600 / (months.length - 1)) : 300;
        pts.push([x, 110 - m.present_rate]);
      });
      var line = pts.map(function (p, i) { return (i ? 'L' : 'M') + p[0].toFixed(1) + ',' + p[1].toFixed(1); }).join(' ');
      var area = line && pts.length > 1 ? line + ' L' + pts[pts.length - 1][0].toFixed(1) + ',120 L' + pts[0][0].toFixed(1) + ',120 Z' : '';
      var dots = pts.map(function (p) {
        return '<circle cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1) + '" fill="#ffffff" r="4" stroke="#004ac6" stroke-width="2"></circle>';
      }).join('');
      var labels = months.map(function (m, i) {
        return '<span>' + escHtml(m.label || '') + (i === months.length - 1 ? ' (Curr)' : '') + '</span>';
      }).join('');
      box.innerHTML =
        '<div class="flex justify-between font-label-sm text-[11px] text-on-surface-variant">' +
        '<span>' + (max == null ? '—' : max.toFixed(1) + '% High Watermark' + (maxLabel ? ' (' + maxLabel + ')' : '')) + '</span>' +
        '<span>Live attendance rate</span></div>' +
        '<svg class="w-full h-36" preserveaspectratio="none" viewbox="0 0 600 120">' +
        '<line class="text-outline-variant/30" stroke="currentColor" stroke-dasharray="3 3" x1="0" x2="600" y1="20" y2="20"></line>' +
        '<line class="text-outline-variant/30" stroke="currentColor" stroke-dasharray="3 3" x1="0" x2="600" y1="60" y2="60"></line>' +
        '<line class="text-outline-variant/30" stroke="currentColor" stroke-dasharray="3 3" x1="0" x2="600" y1="100" y2="100"></line>' +
        '<defs><lineargradient id="areaGrad" x1="0" x2="0" y1="0" y2="1">' +
        '<stop offset="0%" stop-color="#004ac6" stop-opacity="0.25"></stop>' +
        '<stop offset="100%" stop-color="#004ac6" stop-opacity="0"></stop></lineargradient></defs>' +
        (area ? '<path d="' + area + '" fill="url(#areaGrad)"></path>' : '') +
        (line ? '<path d="' + line + '" fill="none" stroke="#004ac6" stroke-linecap="round" stroke-width="3"></path>' : '') +
        dots + '</svg>' +
        '<div class="flex justify-between font-label-sm text-label-sm text-on-surface-variant pt-space-xs px-2">' + labels + '</div>';
    } catch (_) {}
  }
  function renderTrendBars(box, months) {
    try {
      var anyData = months.some(function (m) { return m && m.has_data; });
      if (!months.length || !anyData) {
        box.innerHTML = noDataNote('No attendance data yet — clock-ins and approved leave will appear here once recorded.');
        return;
      }
      var cols = months.map(function (m) {
        var denom = ((m.present || 0) + (m.absent || 0) + (m.leave || 0));
        var ph = denom ? Math.round(100 * (m.present || 0) / denom) : 0;
        var ah = denom ? Math.round(100 * (m.absent || 0) / denom) : 0;
        var lh = denom ? Math.round(100 * (m.leave || 0) / denom) : 0;
        return '<div class="flex-1 flex flex-col items-center gap-1 h-full justify-end">' +
          '<div class="w-full flex items-end justify-center gap-1 h-36">' +
          '<div class="w-2 bg-tertiary rounded-t-sm" style="height:' + ph + '%"></div>' +
          '<div class="w-2 bg-error rounded-t-sm" style="height:' + ah + '%"></div>' +
          '<div class="w-2 bg-amber-400 rounded-t-sm" style="height:' + lh + '%"></div></div>' +
          '<span class="font-data-mono text-data-mono text-outline">' + escHtml(m.label || '') + '</span></div>';
      }).join('');
      box.innerHTML = '<div class="h-44 w-full flex items-end justify-between px-2 gap-2">' + cols + '</div>';
    } catch (_) {}
  }
  function renderTrendSvg(box, months) {
    try {
      var anyData = months.some(function (m) { return m && m.has_data; });
      if (!months.length || !anyData) {
        box.innerHTML = noDataNote('No attendance data yet — clock-ins and approved leave will appear here once recorded.');
        return;
      }
      var cols = IS_DARK ? ['#4d8eff', '#ffb4ab', '#d0bcff'] : ['#2563EB', '#BA1A1A', '#7D4CE7'];
      var gridStroke = IS_DARK ? '#3a4157' : '#E2E7FF';
      var labelFill = IS_DARK ? '#8c909f' : '#737686';
      var rects = [];
      var labels = [];
      months.forEach(function (m, i) {
        var denom = ((m.present || 0) + (m.absent || 0) + (m.leave || 0));
        var cx = 49 + i * 45;
        var vals = [m.present || 0, m.absent || 0, m.leave || 0];
        vals.forEach(function (v, k) {
          var h = denom ? Math.round(v / denom * 70) : 0;
          rects.push('<rect fill="' + cols[k] + '" height="' + h + '" rx="2" width="6" x="' + (cx - 9 + k * 8) + '" y="' + (90 - h) + '"></rect>');
        });
        labels.push('<text fill="' + labelFill + '" font-family="Inter" font-size="9" text-anchor="middle" x="' + cx + '" y="104">' + escHtml(m.label || '') + '</text>');
      });
      box.innerHTML =
        '<svg class="w-full h-full" fill="none" viewbox="0 0 320 120" xmlns="http://www.w3.org/2000/svg">' +
        '<line stroke="' + gridStroke + '" stroke-dasharray="3 3" stroke-width="1" x1="28" x2="310" y1="20" y2="20"></line>' +
        '<line stroke="' + gridStroke + '" stroke-dasharray="3 3" stroke-width="1" x1="28" x2="310" y1="55" y2="55"></line>' +
        '<line stroke="' + gridStroke + '" stroke-width="1" x1="28" x2="310" y1="90" y2="90"></line>' +
        '<text fill="' + labelFill + '" font-family="Inter" font-size="8" font-weight="500" x="5" y="23">100</text>' +
        '<text fill="' + labelFill + '" font-family="Inter" font-size="8" font-weight="500" x="10" y="58">50</text>' +
        '<text fill="' + labelFill + '" font-family="Inter" font-size="8" font-weight="500" x="14" y="93">0</text>' +
        rects.join('') + labels.join('') + '</svg>';
    } catch (_) {}
  }

  /* ------------------------------------------------------------------ */
  /* Per-screen wiring                                                   */
  /* ------------------------------------------------------------------ */

  /* THEME-UNI §5 (dashboard): unify the two dashboard designs.
   * Canonical bottom row, in this order, in BOTH themes:
   *   Recent Payroll Runs | Upcoming Holidays | Pending Approvals Queue
   * Panels that a template lacks are built here from the same live data
   * the other theme already shows; existing panels are only reordered
   * (within their shared parent, so grid layouts are not broken) and
   * the leave panel is renamed to the one canonical heading. Desktop
   * dark keeps its greeting as a subtitle under the executive heading;
   * mobile keeps the greeting layout (the de-facto mobile design). */
  function rvcUnifyDashboard(d, emps, leaves) {
    try {
      var runs = (d && d.recent_runs) || [];
      var pending = (leaves || []).filter(function (l) { return String(l.status || '').toLowerCase() === 'pending'; });
      /* Desktop dark: executive heading, greeting kept as subtitle. */
      if (!IS_MOBILE && IS_DARK) {
        try {
          var h1 = document.querySelector('h1');
          if (h1 && /^Good (morning|afternoon|evening)/i.test(txt(h1).trim())) {
            var greet = txt(h1).trim();
            h1.textContent = 'Executive Dashboard';
            var sub = document.createElement('p');
            sub.textContent = greet;
            sub.style.cssText = 'font-size:14px;opacity:.75;margin-top:4px;';
            if (h1.parentElement) h1.parentElement.insertBefore(sub, h1.nextSibling);
          }
        } catch (_) {}
      }
      var main = document.querySelector('main') || document.body;
      function panelSec(title) {
        var sec = panelForHeading(title);
        if (sec) return sec;
        var wrap = document.createElement('section');
        wrap.setAttribute('data-uni-panel', title);
        wrap.style.cssText = 'border-radius:12px;padding:16px;margin-top:16px;' +
          (IS_DARK ? 'background:#141d33;border:1px solid #2a3348;' : 'background:#fff;border:1px solid #e5e7eb;');
        var h = document.createElement('h2');
        h.textContent = title;
        h.style.cssText = 'font-size:16px;font-weight:600;margin:0 0 8px;';
        var body = document.createElement('div');
        wrap.appendChild(h);
        wrap.appendChild(body);
        main.appendChild(wrap);
        return { heading: h, panel: wrap, body: body };
      }
      /* Recent Payroll Runs (light's Company Pulse panel is renamed by
       * the dashboard wire already; build it only if truly absent). */
      try {
        /* R2-1: the panel may still carry its template name
       * ('Recent Activities' / 'Company Pulse') — the dashboard wire
       * renames+fills it later. Only build one when none exists. */
      var paySec = panelForHeading('Recent Payroll Runs') || panelForHeading('Recent Activities') || panelForHeading('Company Pulse');
        if (!paySec) {
          paySec = panelSec('Recent Payroll Runs');
          if (!runs.length) {
            showSectionEmpty(paySec, 'No recent payroll runs.');
          } else {
            replaceListItems(paySec.body, runs, function (r) {
              var rd = r.date || r.created_at || '';
              if (/^\d{4}-\d{2}-\d{2}/.test(String(rd))) rd = fmtDayMonthYear(rd);
              return [r.month || '', r.status || '', rd].filter(Boolean).join(' — ');
            });
          }
        }
      } catch (_) {}
      /* Upcoming Holidays (light desktop has no such panel at all). */
      try {
        /* R2-1: same — 'Upcoming Events' is the template name the
       * holidays wire renames+fills. */
      var holSec = panelForHeading('Upcoming Holidays') || panelForHeading('Upcoming Events');
        if (!holSec) {
          holSec = panelSec('Upcoming Holidays');
          api('holidays').then(function (hd) {
            try {
              var all = (hd && hd.holidays) || [];
              var today = todayISO();
              var upcoming = all.filter(function (hol) { return String(hol.date || '') >= today; })
                .sort(function (a, b) { return String(a.date || '').localeCompare(String(b.date || '')); });
              if (!upcoming.length) { showSectionEmpty(holSec, 'No upcoming holidays.'); return; }
              replaceListItems(holSec.body, upcoming, function (hol) {
                var dt = String(hol.date || '');
                if (/^\d{4}-\d{2}-\d{2}/.test(dt)) dt = fmtDayMonthYear(dt);
                return (hol.name || 'Holiday') + ' — ' + dt;
              });
              /* FIX (light-KPI bug 2026-11-17): this panel was just built
               * by panelSec, so it has no count badge of its own. Never
               * search for one with headingBadge() here: its 2-climb
               * search escapes a panelSec-built panel into <main> and
               * returns the first bare number on the page — the TOTAL
               * WORKFORCE KPI span — which this line then overwrote with
               * upcoming.length (1). Create the badge inside this
               * panel's own heading and write to that element only. */
              var hb = holSec.badge;
              if (!hb) {
                hb = document.createElement('span');
                hb.className = IS_DARK
                  ? 'px-2 py-0.5 rounded-full bg-surface-container-high text-primary font-label-sm text-label-sm'
                  : 'font-label-sm text-label-sm px-2.5 py-1 rounded-full bg-surface-container text-on-surface font-semibold';
                hb.style.marginLeft = '8px';
                holSec.heading.appendChild(hb);
                holSec.badge = hb;
              }
              hb.textContent = String(upcoming.length);
            } catch (_) {}
          }).catch(function () {});
        }
      } catch (_) {}
      /* Leave requests: one canonical heading in both themes. */
      try {
        var lvSec = panelForHeading('Leave Requests') || panelForHeading('Pending Approvals Queue') || panelForHeading('Pending Approvals');
        if (!lvSec) {
          lvSec = panelSec('Pending Approvals Queue');
          if (!pending.length) showSectionEmpty(lvSec, 'No leave requests pending.');
          else replaceListItems(lvSec.body, pending, function (l) {
            var e = null;
            (emps || []).forEach(function (x) { if (String(x.id) === String(l.employee_id)) e = x; });
            return (e ? fullName(e) : String(l.employee_id || '')) + ' — ' + (l.leave_type || '') + ' ' + (l.from_date || '') + ' to ' + (l.to_date || '');
          });
        } else {
          renamePanelHeading(lvSec, 'Pending Approvals Queue');
        }
        var lb = headingBadge(lvSec.heading, /^\d+$/) || headingBadge(lvSec.heading, /items remaining/i);
        if (lb) lb.textContent = /items remaining/i.test(txt(lb)) ? pending.length + ' items remaining' : String(pending.length);
      } catch (_) {}
      /* R8: the dashboard wire's payroll fill can mangle the Company
       * Pulse card (heading destroyed, stale "Loading…" placeholders
       * left, duplicate payroll row). Unify runs last: drop the stale
       * placeholders, keep the payroll row only inside the canonical
       * "Recent Payroll Runs" panel, and hide an orphaned card left
       * heading-less and empty. */
      try {
        var orphanCards = [];
        $$('*').forEach(function (el) {
          try {
            if (el.children.length > 0) return;
            var t = txt(el).trim();
            if (t === 'Loading…' || t === 'Live data will appear here.') {
              var oc = el;
              for (var d = 0; d < 6 && oc; d++) {
                oc = oc.parentElement;
                if (!oc) break;
                if (/rounded/.test(String(oc.className || '')) || oc.tagName === 'SECTION') break;
              }
              if (oc) orphanCards.push(oc);
              el.remove();
            }
          } catch (_) {}
        });
        var canon = panelForHeading('Recent Payroll Runs');
        var stray = null;
        $$('*').forEach(function (el) {
          try {
            if (el.children.length > 0) return;
            var t = txt(el).trim();
            if (!/^\d{4}-\d{2} — .+ — \d{1,2} \w{3} \d{4}$/.test(t)) return;
            var inside = canon && canon.panel && canon.panel.contains(el);
            if (inside) {
              if (stray) { stray.remove(); stray = null; }
              return;
            }
            if (stray) el.remove();
            else stray = el;
          } catch (_) {}
        });
        orphanCards.forEach(function (oc) {
          try {
            if (!oc.querySelector('h1,h2,h3') && (txt(oc).trim().length < 80)) oc.style.display = 'none';
          } catch (_) {}
        });
      } catch (_) {}
      /* Canonical order among siblings sharing a parent. */
      try {
        var order = ['Recent Payroll Runs', 'Upcoming Holidays', 'Pending Approvals Queue'];
        var secs = [];
        order.forEach(function (t) {
          var s = panelForHeading(t);
          if (s) secs.push(s);
        });
        /* Group by real parent element (object keys would coerce
         * distinct parents to the same string). */
        var groups = [];
        secs.forEach(function (s) {
          var par = s.panel && s.panel.parentElement;
          if (!par) return;
          var g = null;
          groups.forEach(function (gg) { if (gg.parent === par) g = gg; });
          if (!g) { g = { parent: par, items: [] }; groups.push(g); }
          g.items.push(s);
        });
        groups.forEach(function (g) {
          if (g.items.length < 2) return;
          g.items.slice().sort(function (a, b) {
            return order.indexOf(txt(a.heading).trim()) - order.indexOf(txt(b.heading).trim());
          }).forEach(function (s) { g.parent.appendChild(s.panel); });
        });
      } catch (_) {}
    } catch (_) {}
  }

  function wireDashboard() {
    return api('dashboard').then(function (d) {
      try {
        var counts = (d && d.counts) || {};
        updateStat(/total (employees|workforce)/i, counts.employees);
        updateStat(/present today/i, counts.present_today);
        updateStat(/pending (approvals|leaves)/i, counts.pending_leaves);
        updateStat(/departments/i, counts.departments);
        // Only counts the API actually returned — never derive others.
        // B1 (item 4): on_leave is live from /dashboard now. There is
        // NO open_positions source in the HRMS DB, so no such field
        // exists and the card was removed from the templates instead
        // of being fed an invented number.
        updateStat(/on leave/i, counts.on_leave);
        applySeatsBadge(counts.employees);
        /* RV-C (re-scan): the header date pill read "Tue, 22 Apr
         * 2025" on all three dashboards — a hardcoded stale date.
         * It now shows today's date. */
        setTextById('hrms-dash-date', rvcDateLong(new Date()));
        /* HB-015 (human sweep 2026-11-16): the dashboard never named
         * the company. It now shows the live company_name setting
         * (the same source the Settings screen shows); when the
         * setting is unset the element stays hidden instead of
         * showing a placeholder. */
        try {
          getMe().catch(function () { return {}; }).then(function (me) {
            var co = me && me.company;
            var el = document.getElementById('hrms-dash-company');
            if (el) {
              if (co && co !== 'My Company') el.textContent = co;
              else el.style.display = 'none';
            }
          });
        } catch (_) {}
        // B1 (item 4): the two remaining hardwired headcount spots in
        // the light dashboard — the "Primary Divisions (N Total
        // Headcount)" heading and the donut-centre "N Members" — are
        // updated here from the same live count (templates carry the
        // ids hrms-headcount-label / hrms-donut-total).
        try {
          var hc = document.getElementById('hrms-headcount-label');
          if (hc && counts.employees != null) hc.textContent = 'Primary Divisions (' + fmtNum(counts.employees) + ' Total Headcount)';
          var dn = document.getElementById('hrms-donut-total');
          if (dn && counts.employees != null) dn.textContent = fmtNum(counts.employees);
        } catch (_) {}
        // I7 (Phase 3 §5.1/§5.3): live department + trend charts and the
        // live date. Charts render from d.by_department /
        // d.attendance_trend, or an honest "no data yet" state — never
        // invented numbers. Each renderer is a no-op when its container
        // is absent (mobile dashboards have no department charts;
        // desktops have no SVG trend), so one call covers all four
        // dashboard templates.
        try { applyLiveDate(); } catch (_) {}
        try { renderDeptCharts(d.by_department, counts.employees); } catch (_) {}
        try { renderTrendChart(d.attendance_trend); } catch (_) {}
        /* RV-C (item g): the light dashboard's "Add Employee" button
         * had no id and no handler (dead). It now navigates to the
         * employee directory, whose Add Employee flow (modal + POST
         * /employees) is real. */
        try {
          var addEmp = document.getElementById('hrms-add-employee');
          /* HB-005: the Add Employee opener was visible to employee +
           * it_support seats (a dead end — only Save was hidden). */
          if (addEmp && !IS_HR_ADMIN) { addEmp.style.display = 'none'; }
          if (addEmp && !addEmp.dataset.rvcWired) {
            addEmp.dataset.rvcWired = '1';
            addEmp.addEventListener('click', function () {
              window.location.href = routeFor('employees');
            });
          }
        } catch (_) {}
        /* RV-B (item b): the export button used to fake a download
         * (the template's inline script showed "Downloaded!" and
         * saved nothing). It now builds a real CSV from live API
         * data fetched at click time and triggers a browser
         * download. */
        try {
          var exportBtn = document.getElementById('exportBtn');
          if (exportBtn && !exportBtn.dataset.rvExport) {
            exportBtn.dataset.rvExport = '1';
            exportBtn.addEventListener('click', function () {
              Promise.all([getEmployees().catch(function () { return []; }), apiList('leaves').catch(function () { return []; })])
                .then(function (parts) {
                  var emps = parts[0] || [];
                  var leaves = Array.isArray(parts[1]) ? parts[1] : [];
                  var byId = {};
                  emps.forEach(function (e) { byId[String(e.id)] = e; });
                  var csvCell = function (v) {
                    var s = String(v == null ? '' : v);
                    return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
                  };
                  var lines = [];
                  lines.push('HRMS dashboard export — generated ' + todayISO());
                  lines.push('Employees,' + (counts.employees != null ? counts.employees : emps.length));
                  lines.push('Present today,' + (counts.present_today != null ? counts.present_today : ''));
                  lines.push('Pending leaves,' + (counts.pending_leaves != null ? counts.pending_leaves : ''));
                  lines.push('Departments,' + (counts.departments != null ? counts.departments : ''));
                  lines.push('');
                  lines.push('Pending leave requests');
                  lines.push('Employee,Type,Start,End,Status');
                  leaves.filter(function (l) { return String(l.status || '').toLowerCase() === 'pending'; }).forEach(function (l) {
                    var e = byId[String(l.employee_id)];
                    lines.push([csvCell(e ? fullName(e) : l.employee_id), csvCell(l.leave_type), csvCell(l.from_date), csvCell(l.to_date), csvCell(l.status)].join(','));
                  });
                  lines.push('');
                  lines.push('Recent payroll runs');
                  lines.push('Month,Status');
                  (d.recent_runs || []).forEach(function (r) { lines.push([csvCell(r.month), csvCell(r.status)].join(',')); });
                  lines.push('');
                  lines.push('Employees');
                  lines.push('Emp code,Name,Department,Designation,Status');
                  emps.forEach(function (e) { lines.push([csvCell(e.emp_code), csvCell(fullName(e)), csvCell(e.department), csvCell(e.designation), csvCell(e.status)].join(',')); });
                  var blob = new Blob([lines.join('\r\n')], { type: 'text/csv' });
                  var url = URL.createObjectURL(blob);
                  var a = document.createElement('a');
                  a.href = url; a.download = 'hrms-dashboard-' + todayISO() + '.csv';
                  document.body.appendChild(a); a.click(); a.remove();
                  setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
                })
                .catch(function () { toast('Could not generate the export.'); });
            });
          }
        } catch (_) {}
        // RV-03: the live content here is payroll runs, so the heading
        // says so; with no runs the fictional entries are replaced by an
        // honest empty state instead of being left in place.
        var actSec = panelForHeading('Recent Activities') || panelForHeading('Company Pulse');
        if (actSec) {
          renamePanelHeading(actSec, 'Recent Payroll Runs');
          if (d && d.recent_runs && d.recent_runs.length) {
            replaceListItems(actSec.body, d.recent_runs, function (r) {
              if (typeof r === 'string') return r;
              /* THEME-UNI E1: the third element was a raw ISO timestamp
               * (2026-10-29T10:10:34.257246+00:00). Format it like the
               * rest of the app ("29 Oct 2026"). */
              var runDate = r.date || r.created_at || '';
              if (/^\d{4}-\d{2}-\d{2}/.test(String(runDate))) runDate = fmtDayMonthYear(runDate);
              return [r.month || r.title || r.name || r.label || '', r.status || '', runDate]
                .filter(Boolean).join(' — ');
            });
          } else {
            showSectionEmpty(actSec, 'No recent payroll runs.');
          }
        }
        return Promise.all([getEmployees().catch(function () { return []; }), apiList('leaves').catch(function () { return []; })])
          .then(function (parts) {
            try {
            var emps = parts[0] || [];
            var leaves = Array.isArray(parts[1]) ? parts[1] : [];
              /* R2-1: unify FIRST — the callback below returns early
               * when there are no pending leaves, so a call at its end
               * never runs (which is why the unify never landed). */
              try { rvcUnifyDashboard(d, emps, leaves); } catch (_) {}
            var pending = leaves.filter(function (l) { return String(l.status || '').toLowerCase() === 'pending'; });
              var byId = {};
              emps.forEach(function (e) { byId[String(e.id)] = e; });
              // RV-02: the queue heading is "Leave Requests" on three
              // dashboards and "Pending Approvals Queue" on the light
              // one (plus its #approvalsList). A bare "Pending
              // Approvals" lookup would match the light dashboard's
              // KPI label instead of the queue, so it is deliberately
              // not tried.
              var secQ = panelForHeading('Leave Requests') || panelForHeading('Pending Approvals Queue');
              if (!secQ && document.getElementById('approvalsList')) {
                var al = document.getElementById('approvalsList');
                secQ = { heading: null, panel: al.parentElement, body: al };
              }
              if (!secQ) return;
              // Keep any count badge next to the heading honest.
              try {
                if (secQ.heading) {
                  var qb = headingBadge(secQ.heading, /items remaining/i) || headingBadge(secQ.heading, /^\d+$/);
                  if (qb) {
                    qb.textContent = /items remaining/i.test(txt(qb))
                      ? pending.length + ' items remaining' : fmtNum(pending.length);
                  }
                }
              } catch (_) {}
              if (!pending.length) {
                showSectionEmpty(secQ, 'No leave requests pending.');
                return;
              }
              var table = secQ.body.querySelector ? secQ.body.querySelector('table') : null;
              if (table) {
                replaceTableRows(table, pending, {
                  'employee|name': function (l) { var e = byId[String(l.employee_id)]; return e ? fullName(e) : String(l.employee_id || ''); },
                  'leave|type|category': function (l) { return l.leave_type || ''; },
                  'date|duration': function (l) { return (l.from_date || '') + ' to ' + (l.to_date || ''); },
                  'status': function (l) { return l.status || ''; }
                }, function (row, l) {
                  // RV-02: live rows get live decisions (the template's
                  // inline handleAction() only faked an approval, and
                  // is removed from the template with this fix).
                  row.dataset.leaveId = l.id;
                  $$('button,a', row).forEach(function (b) {
                    try { b.removeAttribute('onclick'); } catch (_) {}
                    var label = b.getAttribute('title') || txt(b);
                    if (label !== 'Approve' && label !== 'Reject') return;
                    if (!(IS_HR_ADMIN || IS_MANAGER)) { b.style.display = 'none'; return; }
                    b.addEventListener('click', function (e) {
                      e.preventDefault(); e.stopPropagation();
                      api('leaves/' + encodeURIComponent(l.id) + '/decision', {
                        method: 'POST', body: { decision: label === 'Approve' ? 'approved' : 'rejected' }
                      }).then(function () { toast('Leave ' + (label === 'Approve' ? 'approved' : 'rejected') + '.'); window.location.reload(); })
                        .catch(function () { toast('Could not record the decision. Please try again.'); });
                    });
                  });
                });
              } else {
                replaceListItems(secQ.body, pending, function (l) {
                  var e = byId[String(l.employee_id)];
                  return (e ? fullName(e) : String(l.employee_id || '')) + ' — ' + (l.leave_type || '') +
                    ' ' + (l.from_date || '') + ' to ' + (l.to_date || '');
                });
              }
            } catch (_) {}
          });
      } catch (_) { warn('dashboard'); }
    }).catch(function () { warn('dashboard'); });
  }

  /* CB-005 (follow-up 2026-11-16): the Add Employee Save wiring
   * used to live inside wireEmployees()'s list-fetch .then, so if
   * GET /employees never resolved the Save button was never wired
   * — and the modal's inline handleSaveEmployee() just closed the
   * modal (light) or threw a ReferenceError (dark). This wires the
   * Save buttons ONCE, outside the list fetch (dataset guard, like
   * the other one-time wirings), from init() directly: it reads
   * only the modal's own fields, so it needs no roster. The modal
   * closes only after a successful save; a failure leaves it open
   * with the server's message. The roster-dependent prefill
   * (next code, department/manager selects) stays in wireEmployees.
   * wireEmployees() also calls this (idempotent) so a direct call
   * still wires Save. */
  function wireAddEmployeeSave() {
    var addModal = document.getElementById('add-modal');
    /* Save: "Save Employee" inside the modal only. */
    findButtonsExact('Save Employee').forEach(function (btn) {
      try {
        if (!btn.closest || !btn.closest('#add-modal')) return;
        var container = addModal || formContainerOf(btn);
        if (!IS_HR_ADMIN) { btn.style.display = 'none'; return; }
        if (btn.dataset.rvcSaveWired) return;
        btn.dataset.rvcSaveWired = '1';
        btn.addEventListener('click', function (e) {
          try {
            e.preventDefault();
            if (btn.disabled) return;
            var mgrSel2 = fieldNearLabel(/direct manager/i, container);
            var etSel2 = fieldNearLabel(/employment type/i, container);
            var payload = {
              emp_code: fieldValue(fieldNearLabel(/employee code/i, container)),
              first_name: fieldValue(fieldNearLabel(/first name/i, container)),
              last_name: fieldValue(fieldNearLabel(/last name/i, container)),
              email: fieldValue(fieldNearLabel(/work email/i, container)),
              phone: fieldValue(fieldNearLabel(/^phone$/i, container)),
              designation: fieldValue(fieldNearLabel(/job title|role/i, container)),
              department: fieldValue(fieldNearLabel(/department/i, container)),
              employment_type: fieldSelectValue(etSel2) || 'full_time',
              joining_date: fieldValue(fieldNearLabel(/start date/i, container))
            };
            var mgrVal = fieldSelectValue(mgrSel2);
            if (mgrVal) payload.manager_id = mgrVal;
            if (!payload.emp_code || !payload.first_name || !payload.last_name || !payload.email) {
              toast('Please fill in employee code, first name, last name and work email.'); return;
            }
            btn.disabled = true;
            api('employees', { method: 'POST', body: payload }).then(function () {
              toast('Employee added.');
              try { if (addModal) addModal.classList.add('hidden'); } catch (_) {}
              empCache = null;
              window.location.reload();
            }).catch(function (err) {
              btn.disabled = false;
              toast((err && err.message) || 'Could not add employee. Please try again.');
            });
          } catch (_) { try { btn.disabled = false; } catch (_) {} }
        });
      } catch (_) {}
    });
  }

  function wireEmployees() {
    return Promise.all([
      getEmployees().catch(function () { return []; }),
      apiList('leaves').catch(function () { return []; })
    ]).then(function (parts) {
      var emps = parts[0] || [];
      var leaves = Array.isArray(parts[1]) ? parts[1] : [];
      /* Employee delete (2026-11-17): deleted records stay in `emps`
       * (search + next-code need them) but are hidden from the
       * directory by default. Headline counts use the visible roster;
       * the "Active" badge counts status 'active' only (the old code
       * counted every row, so 3 exited test rows read as "Active"). */
      var visibleEmps = emps.filter(function (e) { return String(e.status || '').toLowerCase() !== 'deleted'; });
      var activeEmps = emps.filter(function (e) { return String(e.status || '').toLowerCase() === 'active'; });
      try {
        var table = firstTable();
        var done = false;
        if (table) {
          done = replaceTableRows(table, emps, {
            'employee|name': function (e) { return fullName(e); },
            'id|code': function (e) { return e.emp_code || String(e.id || ''); },
            'department': function (e) { return e.department || ''; },
            'title|designation|role': function (e) { return e.designation || ''; },
            'type|employment': function (e) { return e.employment_type || ''; },
            'status': function (e) { return e.status || ''; },
            'joined|joining|join date': function (e) { return e.joining_date || ''; },
            'manager': function (e) { var m = employeeById(e.manager_id); return m ? fullName(m) : ''; },
            'email': function (e) { return e.email || ''; },
            'phone': function (e) { return e.phone || ''; }
          }, function (row, e) {
            row.style.cursor = 'pointer';
            try { row.dataset.empId = String(e.id || ''); } catch (_) {}
            /* Employee delete (2026-11-17): a deleted record stays in
             * the DOM (search must still find it) but is hidden by
             * default — see apply() below — and shown dimmed when
             * revealed. */
            try {
              if (String(e.status || '').toLowerCase() === 'deleted') {
                row.dataset.deleted = '1';
                row.style.opacity = '0.65';
              }
            } catch (_) {}
            row.addEventListener('click', function () {
              var r = routeFor('employee-profile');
              window.location.href = r + (r.indexOf('?') !== -1 ? '&' : '?') + 'id=' + encodeURIComponent(e.id);
            });
            /* HB-002 (human sweep 2026-11-16): the ACTIONS column was
             * "—" for every row. An HR admin now gets an Edit button
             * that opens the edit form without leaving the directory.
             * T2-006 (sweep v2): no Edit on a deleted row (Delete is
             * already gated the same way) — a deleted record is
             * read-only. */
            try {
              if (IS_HR_ADMIN && String(e.status || '').toLowerCase() !== 'deleted') {
                var cells = row.querySelectorAll ? row.querySelectorAll('td') : [];
                var actCell = cells.length ? cells[cells.length - 1] : null;
                if (actCell && !actCell.querySelector('[data-hrms-edit]')) {
                  var eb = document.createElement('button');
                  eb.type = 'button';
                  eb.setAttribute('data-hrms-edit', '1');
                  eb.textContent = 'Edit';
                  eb.style.cssText = 'cursor:pointer;color:#004ac6;font-weight:600;background:none;border:0;padding:2px 6px;';
                  eb.addEventListener('click', function (ev) {
                    ev.preventDefault(); ev.stopPropagation();
                    openEmployeeEdit(e, emps);
                  });
                  actCell.textContent = '';
                  actCell.appendChild(eb);
                  /* Employee delete (2026-11-17): a Delete button next
                   * to Edit. Deleted rows show none (already deleted). */
                  if (String(e.status || '').toLowerCase() !== 'deleted') {
                    var db = document.createElement('button');
                    db.type = 'button';
                    db.setAttribute('data-hrms-delete', '1');
                    db.textContent = 'Delete';
                    db.style.cssText = 'cursor:pointer;color:#dc2626;font-weight:600;background:none;border:0;padding:2px 6px;';
                    db.addEventListener('click', function (ev) {
                      ev.preventDefault(); ev.stopPropagation();
                      openEmployeeDelete(e);
                    });
                    actCell.appendChild(db);
                  }
                }
              }
            } catch (_) {}
          });
        }
        /* THEME-UNI §5 (employees): the dark desktop table lacks the
         * Direct Manager column the light table has. Add the column
         * (header + one cell per row, from the live roster) so both
         * tables carry EMP code, department, title, status, joined
         * date AND direct manager. */
        try {
          var tblM = firstTable();
          if (tblM) {
            var headRow = tblM.querySelector('thead tr') || tblM.querySelector('tr');
            var hasMgr = false;
            if (headRow) {
              Array.prototype.forEach.call(headRow.children, function (c) {
                if (/manager/i.test(txt(c))) hasMgr = true;
              });
            }
            if (headRow && !hasMgr) {
              var th = document.createElement('th');
              th.textContent = 'Direct Manager';
              headRow.appendChild(th);
              Array.prototype.forEach.call(tblM.querySelectorAll('tbody tr'), function (row, ri) {
                var emp = emps[ri];
                var mgr = emp ? employeeById(emp.manager_id) : null;
                var td = document.createElement('td');
                td.textContent = mgr ? fullName(mgr) : '—';
                row.appendChild(td);
              });
            }
          }
        } catch (_) {}
        /* THEME-UNI §5 (employees): the light page has no Department
         * Distribution donut. Add the same live breakdown as a panel
         * (departments + shares over the 4 actives) so both themes
         * show the distribution. */
        try {
          if (!document.getElementById('hrms-emp-donut') && !document.getElementById('hrms-emp-dist-uni')) {
            var dist = rvcByDept(emps);
            if (dist.length) {
              var sec = document.createElement('section');
              sec.id = 'hrms-emp-dist-uni';
              sec.style.cssText = 'border-radius:12px;padding:16px;margin-top:16px;' +
                (IS_DARK ? 'background:#141d33;border:1px solid #2a3348;' : 'background:#fff;border:1px solid #e5e7eb;');
              var hh = document.createElement('h2');
              hh.textContent = 'Department Distribution';
              hh.style.cssText = 'font-size:16px;font-weight:600;margin:0 0 8px;';
              sec.appendChild(hh);
              dist.forEach(function (dp) {
                var row = document.createElement('div');
                row.style.cssText = 'display:flex;justify-content:space-between;padding:6px 0;font-size:14px;';
                var a = document.createElement('span'); a.textContent = dp.department;
                var b = document.createElement('span'); b.textContent = dp.headcount + ' (' + Number(dp.share).toFixed(1) + '%)';
                row.appendChild(a); row.appendChild(b); sec.appendChild(row);
              });
              var mn = document.querySelector('main') || document.body;
              mn.appendChild(sec);
            }
          }
        } catch (_) {}
        /* RV-C: the mobile employees list (#employee-list) has no
         * table — rebuild its cards live by cloning the template's
         * own first card and filling it with the real employee
         * (name, code, title • department, status, initials avatar).
         * The fictional sample people (Priya Sharma / Rohan Mehta /
         * Neha Verma / Amit Kumar) are replaced the same way, and the
         * filter tabs are rebuilt from the live departments. */
        try {
          var empList = document.getElementById('employee-list');
          if (empList) {
            var tmplCard = empList.querySelector('.employee-card');
            if (tmplCard) {
              var oldNameEl = tmplCard.querySelector('.employee-name') || null;
              var oldName = oldNameEl ? txt(oldNameEl) : '';
              var oldSub = '';
              tmplCard.querySelectorAll('span,p,h2').forEach(function (el) {
                if (!oldSub && / • /.test(txt(el))) oldSub = txt(el);
              });
              var oldStatus = '';
              tmplCard.querySelectorAll('span').forEach(function (el) {
                if (!oldStatus && /^(Active|On Leave|Probation|Terminated)$/.test(txt(el))) oldStatus = txt(el);
              });
              var oldCode = '';
              tmplCard.querySelectorAll('span').forEach(function (el) {
                if (!oldCode && /^EMP/i.test(txt(el))) oldCode = txt(el);
              });
              empList.innerHTML = '';
              if (!emps.length) {
                empList.innerHTML = rvcNoData('No employees yet.');
              } else {
                emps.forEach(function (e) {
                  var card = tmplCard.cloneNode(true);
                  card.dataset.dept = String(e.department || '').toLowerCase();
                  card.dataset.name = fullName(e).toLowerCase();
                  /* Employee delete (2026-11-17): deleted cards carry
                   * their haystack for search and start hidden; the
                   * tab/search handlers below reveal a match. */
                  card.dataset.hay = [fullName(e), e.email, e.emp_code, e.designation, e.department].join(' ').toLowerCase();
                  if (String(e.status || '').toLowerCase() === 'deleted') {
                    card.dataset.deleted = '1';
                    card.style.display = 'none';
                    card.style.opacity = '0.65';
                  }
                  rvcReplaceDeepText(card, oldName, fullName(e));
                  rvcReplaceDeepText(card, oldSub, (e.designation || '') + ' • ' + (e.department || ''));
                  rvcReplaceDeepText(card, oldStatus, e.status || '');
                  if (oldCode) rvcReplaceDeepText(card, oldCode, e.emp_code || '');
                  var img = card.querySelector('img');
                  if (img && img.parentElement) {
                    var av = img.parentElement;
                    av.innerHTML = '';
                    av.style.display = 'flex';
                    av.style.alignItems = 'center';
                    av.style.justifyContent = 'center';
                    var ini = document.createElement('span');
                    ini.textContent = initialsOf(fullName(e));
                    ini.style.fontWeight = '600';
                    av.appendChild(ini);
                  }
                  card.style.cursor = 'pointer';
                  card.addEventListener('click', function () {
                    var r = routeFor('employee-profile');
                    window.location.href = r + (r.indexOf('?') !== -1 ? '&' : '?') + 'id=' + encodeURIComponent(e.id);
                  });
                  /* Employee delete (2026-11-17): a Delete button on
                   * the card (HR admins only, never on deleted cards). */
                  if (IS_HR_ADMIN && String(e.status || '').toLowerCase() !== 'deleted') {
                    var mdel = document.createElement('button');
                    mdel.type = 'button';
                    mdel.setAttribute('data-hrms-delete', '1');
                    mdel.textContent = 'Delete';
                    mdel.style.cssText = 'position:absolute;top:8px;right:8px;z-index:2;cursor:pointer;color:#dc2626;font-weight:600;background:transparent;border:0;padding:2px 6px;font-size:12px;';
                    mdel.addEventListener('click', function (ev) {
                      ev.preventDefault(); ev.stopPropagation();
                      openEmployeeDelete(e);
                    });
                    card.style.position = 'relative';
                    card.appendChild(mdel);
                  }
                  empList.appendChild(card);
                });
              }
              /* Filter tabs (dark mobile): rebuild from live
               * departments; tapping one filters the list. */
              var tabsBox = document.getElementById('hrms-emp-filter-tabs');
              if (tabsBox) {
                var firstTab = tabsBox.querySelector('.filter-tab');
                tabsBox.innerHTML = '';
                var mkTab = function (label, dept, active) {
                  var b = document.createElement('button');
                  b.className = 'filter-tab px-3 py-1 rounded-full font-label-sm text-label-sm whitespace-nowrap ' +
                    (active ? 'bg-primary-container text-on-primary-container' : 'bg-surface-container text-on-surface-variant');
                  b.textContent = label;
                  b.dataset.dept = dept || '';
                  b.addEventListener('click', function () {
                    tabsBox.querySelectorAll('.filter-tab').forEach(function (t) {
                      t.className = 'filter-tab px-3 py-1 rounded-full font-label-sm text-label-sm whitespace-nowrap bg-surface-container text-on-surface-variant';
                    });
                    b.className = 'filter-tab px-3 py-1 rounded-full font-label-sm text-label-sm whitespace-nowrap bg-primary-container text-on-primary-container';
                    /* Employee delete (2026-11-17): deleted cards stay
                     * hidden unless the mobile search query matches
                     * them. */
                    var mq = document.getElementById('employee-search-input') || document.getElementById('employee-search');
                    var qq = mq ? (mq.value || '').toLowerCase() : '';
                    empList.querySelectorAll('.employee-card').forEach(function (c) {
                      var dm = (!dept || c.dataset.dept === dept);
                      var dh = (c.dataset.hay || '').indexOf(qq) !== -1;
                      c.style.display = (dm && (c.dataset.deleted !== '1' || (qq && dh))) ? '' : 'none';
                    });
                  });
                  tabsBox.appendChild(b);
                };
                mkTab('All (' + visibleEmps.length + ')', '', true);
                rvcByDept(visibleEmps).forEach(function (d) {
                  mkTab(d.department, d.department.toLowerCase(), false);
                });
              }
              /* Search box (mobile): filter the list by name.
               * Light uses #employee-search-input, dark #employee-search. */
              var mSearch = document.getElementById('employee-search-input') ||
                document.getElementById('employee-search');
              if (mSearch && !mSearch.dataset.rvcLive) {
                mSearch.dataset.rvcLive = '1';
                mSearch.addEventListener('input', function () {
                  var q = (mSearch.value || '').toLowerCase();
                  /* Employee delete (2026-11-17): same rule as the
                   * tabs — deleted cards show only on a matching
                   * query, within the active department tab. */
                  var at = tabsBox ? tabsBox.querySelector('.bg-primary-container') : null;
                  var ad = at ? (at.dataset.dept || '') : '';
                  empList.querySelectorAll('.employee-card').forEach(function (c) {
                    var dm = (!ad || c.dataset.dept === ad);
                    var dh = (c.dataset.hay || '').indexOf(q) !== -1;
                    c.style.display = (dm && (c.dataset.deleted !== '1' || (q && dh))) ? '' : 'none';
                  });
                });
              }
            }
          }
        } catch (_) {}
        if (!done && !document.getElementById('cards-view') && !document.getElementById('employee-list')) {
          var sec = sectionAfter('Employee Directory') || document.body;
          var cards = $$('div', sec).filter(function (c) { return txt(c).length < 400 && /EMP/i.test(txt(c)); });
          if (cards.length) {
            var parent = cards[0].parentElement;
            if (parent) {
              cards.forEach(function (c) { c.remove(); });
              /* Employee delete (2026-11-17): deleted records stay out
               * of this fallback rendering too (no search here). */
              visibleEmps.forEach(function (e) {
                var div = document.createElement('div');
                div.style.cssText = 'padding:10px 12px;cursor:pointer;';
                div.textContent = fullName(e) + ' — ' + (e.emp_code || '') + ' · ' + (e.department || '') +
                  ' · ' + (e.designation || '') + ' · ' + (e.status || '');
                div.addEventListener('click', function () {
                  var r = routeFor('employee-profile');
                  window.location.href = r + (r.indexOf('?') !== -1 ? '&' : '?') + 'id=' + encodeURIComponent(e.id);
                });
                parent.appendChild(div);
              });
            }
          }
        }
        try {
          var cardsView = document.getElementById('cards-view');
          if (cardsView) {
            cardsView.innerHTML = '';
            if (!emps.length) {
              cardsView.innerHTML = rvcNoData('No employees yet.');
            } else {
              emps.forEach(function (e) {
                var mgr = employeeById(e.manager_id);
                var card = document.createElement('div');
                card.className = 'p-space-lg rounded-xl bg-surface-container-lowest shadow-sm flex flex-col justify-between hover:shadow-md transition-all cursor-pointer';
                card.style.cursor = 'pointer';
                /* Employee delete (2026-11-17): deleted cards carry
                 * their id for apply() and start hidden; apply()
                 * reveals them on search/toggle. */
                try {
                  card.dataset.empId = String(e.id || '');
                  if (String(e.status || '').toLowerCase() === 'deleted') {
                    card.dataset.deleted = '1';
                    card.style.display = 'none';
                    card.style.opacity = '0.65';
                  }
                } catch (_) {}
                card.innerHTML =
                  '<div class="space-y-space-md"><div class="flex items-start justify-between">' +
                  '<div class="w-14 h-14 rounded-full bg-primary-container flex items-center justify-center font-headline-sm text-headline-sm text-on-primary-container font-semibold shrink-0">' + rvcEsc(initialsOf(fullName(e))) + '</div>' +
                  '<span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-surface-container-high text-primary font-label-sm text-label-sm font-semibold">' + rvcEsc(e.status || '') + '</span></div>' +
                  '<div><h3 class="font-headline-sm text-headline-sm text-on-surface font-semibold">' + rvcEsc(fullName(e)) + '</h3>' +
                  '<p class="font-body-md text-body-md text-on-surface-variant">' + rvcEsc(e.designation || '') + '</p>' +
                  '<span class="font-data-mono-md text-data-mono-md text-primary mt-1 block">#' + rvcEsc(e.emp_code || e.id || '') + '</span></div>' +
                  '<div class="space-y-1 font-body-sm text-body-sm text-on-surface-variant">' +
                  '<div class="flex items-center gap-1.5"><span class="material-symbols-outlined text-[16px]">badge</span><span>' + rvcEsc(e.department || '') + '</span></div>' +
                  '<div class="flex items-center gap-1.5"><span class="material-symbols-outlined text-[16px]">mail</span><span class="truncate">' + rvcEsc(e.email || '') + '</span></div>' +
                  '</div></div>' +
                  '<div class="mt-space-md pt-space-sm flex items-center justify-between text-on-surface-variant font-label-sm text-label-sm">' +
                  '<span>Reports to: ' + rvcEsc(mgr ? fullName(mgr) : '—') + '</span>' +
                  (IS_HR_ADMIN && String(e.status || '').toLowerCase() !== 'deleted' ? '<button type="button" data-hrms-edit-card="1" class="text-primary font-medium hover:underline">Edit</button>' : '') +
                  (IS_HR_ADMIN && String(e.status || '').toLowerCase() !== 'deleted' ? '<button type="button" data-hrms-delete-card="1" class="font-medium hover:underline" style="color:#dc2626;">Delete</button>' : '') +
                  '<span class="text-primary font-medium hover:underline">View File →</span></div>';
                card.addEventListener('click', function () {
                  var r = routeFor('employee-profile');
                  window.location.href = r + (r.indexOf('?') !== -1 ? '&' : '?') + 'id=' + encodeURIComponent(e.id);
                });
                var cardEdit = card.querySelector ? card.querySelector('[data-hrms-edit-card]') : null;
                if (cardEdit) cardEdit.addEventListener('click', function (ev) {
                  ev.preventDefault(); ev.stopPropagation();
                  openEmployeeEdit(e, emps);
                });
                var cardDel = card.querySelector ? card.querySelector('[data-hrms-delete-card]') : null;
                if (cardDel) cardDel.addEventListener('click', function (ev) {
                  ev.preventDefault(); ev.stopPropagation();
                  openEmployeeDelete(e);
                });
                cardsView.appendChild(card);
              });
            }
          }
        } catch (_) {}
        /* RV-B (item a): directory headline counts — live employee
         * count, replacing the template's "1,248". The "Showing"
         * footer counts the rows actually rendered. */
        /* THEME-UNI: "7 Active" was wrong (4 active, 3 exited).
         * Counts use the soft-delete branch's visible (non-deleted)
         * rows and its active subset. */
        setTextById('hrms-active-badge', fmtNum(visibleEmps.length) + ' Total \u00b7 ' + fmtNum(activeEmps.length) + ' Active');
        setTextById('hrms-total-staff', fmtNum(visibleEmps.length));
        setShowing('hrms-showing-entries', visibleEmps.length);
        /* RV-C (item a): the dark-desktop + mobile headline tiles —
         * total headcount, joiners this month, and the department
         * distribution donut (rebuilt live; the template's
         * Engineering/Sales/Finance/Marketing shares were fiction).
         * "New This Month" counts joining_date in the current month;
         * the old "+18%" trend badge is removed in the template (no
         * trend source). Onsite/Remote/Gender tiles are removed in
         * the template (no location or gender field exists). */
        var monthStr = currentMonth();
        var newThisMonth = visibleEmps.filter(function (e) {
          return String(e.joining_date || '').slice(0, 7) === monthStr;
        }).length;
        setTextById('hrms-emp-total', fmtNum(visibleEmps.length));
        setTextById('hrms-emp-new', fmtNum(newThisMonth));
        setTextById('hrms-emp-showing-total', fmtNum(visibleEmps.length));
        try {
          var shownTo = document.getElementById('hrms-emp-showing-to');
          if (shownTo) shownTo.textContent = fmtNum(Math.min(8, visibleEmps.length));
        } catch (_) {}
        try {
          var donutSvg = document.getElementById('hrms-emp-donut');
          var donutLegend = document.getElementById('hrms-emp-donut-legend');
          var donutCenter = document.getElementById('hrms-emp-donut-total');
          if (donutSvg || donutLegend || donutCenter) {
            rvcRenderDonut(donutSvg, donutLegend, donutCenter,
              rvcByDept(visibleEmps).map(function (d) { return { label: d.department, value: d.headcount, share: d.share }; }),
              'No employees yet — the department breakdown will appear here.');
          }
        } catch (_) {}
        /* RV-C (item d): directory "On Leave" card — approved leaves
         * covering today (the dashboard's definition), and the share
         * of the workforce that represents. */
        try {
          var todayStr = todayISO();
          var onLeave = leaves.filter(function (l) {
            return String(l.status || '').toLowerCase() === 'approved' &&
              String(l.from_date || '') <= todayStr && String(l.to_date || '') >= todayStr;
          }).length;
          setTextById('hrms-dir-onleave', fmtNum(onLeave));
          setTextById('hrms-dir-onleave-rate', visibleEmps.length ? (Math.round(100 * onLeave / visibleEmps.length * 10) / 10) + '% rate' : '—');
        } catch (_) {}
        /* RV-C: directory filters — the template selects were dead
         * controls with fictional options. The department list is
         * built from the live roster, the status list from the live
         * statuses, and both selects plus the search box actually
         * filter the rendered rows. */
        try { rvcWireDirectoryFilters(emps); } catch (_) {}
        /* RV-C: the dark employees "Export" button was dead. It now
         * downloads the live roster as CSV (same pattern as the
         * dashboard export). */
        try {
          var expBtn = document.getElementById('hrms-emp-export');
          if (expBtn && !expBtn.dataset.rvcExport) {
            expBtn.dataset.rvcExport = '1';
            expBtn.addEventListener('click', function () {
              try {
                var csvCell = function (v) {
                  var s = String(v == null ? '' : v);
                  return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
                };
                var lines = ['Emp code,Name,Department,Designation,Status,Joined,Email,Phone'];
                emps.forEach(function (e) {
                  lines.push([csvCell(e.emp_code), csvCell(fullName(e)), csvCell(e.department), csvCell(e.designation), csvCell(e.status), csvCell(e.joining_date), csvCell(e.email), csvCell(e.phone)].join(','));
                });
                var blob = new Blob([lines.join('\r\n')], { type: 'text/csv' });
                var url = URL.createObjectURL(blob);
                var a = document.createElement('a');
                a.href = url; a.download = 'hrms-employees-' + todayISO() + '.csv';
                document.body.appendChild(a); a.click(); a.remove();
                setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
              } catch (_) { toast('Could not generate the export.'); }
            });
          }
        } catch (_) {}
      } catch (_) {}
      /* HB-001/HB-004/HB-005/HB-006 (human sweep 2026-11-16): the Add
       * Employee flow, rebuilt. The old wiring (a) never sent
       * emp_code, so every save 400d; (b) attached the save handler
       * to the header "Add Employee" opener too (formContainerOf
       * climbs to a container with inputs), so opening the modal
       * also fired a save attempt; (c) dropped the manager choice
       * (options had no value) and offered fictional departments /
       * employment types; (d) showed the server's error only as a
       * generic toast. Save buttons are now selected by modal
       * containment, the opener only prefills the modal, the selects
       * are rebuilt from the live roster + the server employment
       * vocabulary, and failures surface the server's message. */
      try {
        var addModal = document.getElementById('add-modal');
        var rebuildAddModalSelects = function () {
          if (!addModal) return;
          try {
            var deptSel = fieldNearLabel(/department/i, addModal);
            if (deptSel && deptSel.tagName === 'SELECT') {
              var curDept = deptSel.value;
              deptSel.innerHTML = '';
              var d0 = document.createElement('option');
              d0.value = ''; d0.textContent = '—';
              deptSel.appendChild(d0);
              var seenDept = {};
              emps.forEach(function (e) {
                var d = (e.department || '').trim();
                if (!d || seenDept[d]) return;
                seenDept[d] = 1;
                var o = document.createElement('option');
                o.value = d; o.textContent = d;
                deptSel.appendChild(o);
              });
              if (curDept) deptSel.value = curDept;
            }
          } catch (_) {}
          try {
            var mgrSel = fieldNearLabel(/direct manager/i, addModal);
            if (mgrSel && mgrSel.tagName === 'SELECT') {
              var curMgr = mgrSel.value;
              mgrSel.innerHTML = '';
              var m0 = document.createElement('option');
              m0.value = ''; m0.textContent = '—';
              mgrSel.appendChild(m0);
              emps.forEach(function (e) {
                /* Employee delete (2026-11-17): a deleted person cannot
                 * be picked as a manager. */
                if (String(e.status || '').toLowerCase() === 'deleted') return;
                var o = document.createElement('option');
                o.value = String(e.id);
                o.textContent = fullName(e) + (e.designation ? ' (' + e.designation + ')' : '');
                mgrSel.appendChild(o);
              });
              if (curMgr) mgrSel.value = curMgr;
            }
          } catch (_) {}
          try {
            var etSel = fieldNearLabel(/employment type/i, addModal);
            if (etSel && etSel.tagName === 'SELECT') {
              var curEt = etSel.value;
              etSel.innerHTML = '';
              EMPLOYMENT_TYPES.forEach(function (t) {
                var o = document.createElement('option');
                o.value = t.value; o.textContent = t.label;
                etSel.appendChild(o);
              });
              if (curEt) etSel.value = curEt;
            }
          } catch (_) {}
        };
        /* The code this opener last suggested. On re-open, a field
         * still holding the previous suggestion is refreshed from the
         * live roster (so a reopen after a save shows the NEW next
         * code); a value the admin typed herself is left alone. */
        var _suggestedEmpCode = '';
        var prefillAddModal = function () {
          if (!addModal) return;
          try {
            var codeEl = fieldNearLabel(/employee code/i, addModal);
            if (codeEl && (!codeEl.value || codeEl.value === _suggestedEmpCode)) {
              /* Employee delete (2026-11-17): the next code comes from
               * the server (MAX over ALL rows, any status) so a deleted
               * employee's code is never suggested again. The local
               * MAX is only the instant fallback until the call lands. */
              codeEl.value = nextEmpCode(emps);
              _suggestedEmpCode = codeEl.value;
              /* T2-007 (sweep v2): next-code is hr_admin-only by design
               * (403 for emp/it seats) — it fired on every employees-page
               * load for seats that can never add. The local MAX
               * suggestion above is the instant fallback and is all a
               * non-admin seat ever needs. */
              if (IS_HR_ADMIN) {
                try {
                  api('employees/next-code').then(function (d) {
                    if (d && d.next_code && codeEl && (!codeEl.value || codeEl.value === _suggestedEmpCode)) {
                      codeEl.value = d.next_code;
                      _suggestedEmpCode = d.next_code;
                    }
                  }).catch(function () {});
                } catch (_) {}
              }
            }
            var dateEl = fieldNearLabel(/start date/i, addModal);
            if (dateEl && !dateEl.value) dateEl.value = todayISO();
          } catch (_) {}
          rebuildAddModalSelects();
        };
        prefillAddModal();
        /* Openers: "Add Employee" buttons OUTSIDE the modal. Non-HR
         * admins never see one (HB-005); HR admins get the
         * auto-suggested next employee code + today's start date.
         * REFIX 2026-11-17 (HB-001 partial): findButtonsExact('Add
         * Employee') NEVER matched — both directory openers carry a
         * "person_add" icon span, so their text is "person_add Add
         * Employee". The prefill listener was never attached and the
         * code field stayed empty (only the "e.g. EMP-004"
         * placeholder showed). Wire by id (#add-employee-btn, now
         * on both templates) plus buttonLabel() as fallback. */
        var addOpeners = [];
        var addBtnById = document.getElementById('add-employee-btn');
        if (addBtnById) addOpeners.push(addBtnById);
        $$('button').forEach(function (btn) {
          if (buttonLabel(btn) === 'Add Employee') addOpeners.push(btn);
        });
        addOpeners.forEach(function (btn) {
          try {
            if (btn.closest && btn.closest('#add-modal')) return;
            if (!IS_HR_ADMIN) { btn.style.display = 'none'; return; }
            if (btn.dataset.rvcAddWired) return;
            btn.dataset.rvcAddWired = '1';
            btn.addEventListener('click', function () { prefillAddModal(); });
          } catch (_) {}
        });
        /* CB-005: Save is wired by wireAddEmployeeSave() (called
         * from init(), outside the list fetch) — this call only
         * covers a direct wireEmployees() invocation; the dataset
         * guard makes the second call a no-op. */
        try { wireAddEmployeeSave(); } catch (_) {}
      } catch (_) {}
    }).catch(function () { warn('employees'); });
  }

  /* RV-C: directory filters (light directory search + selects, dark
   * employees status select). Options are rebuilt from the live
   * roster; typing/selecting filters the rendered table rows by the
   * employee behind each row (row.dataset.empId, set in the rowHook). */
  function rvcWireDirectoryFilters(emps) {
    try {
      var byId = {};
      emps.forEach(function (e) { byId[String(e.id)] = e; });
      var search = document.getElementById('directory-search') || document.getElementById('employee-table-search');
      var deptSel = null, statusSel = null;
      $$('select').forEach(function (s) {
        var label = s.getAttribute('aria-label') || '';
        if (/department/i.test(label)) deptSel = s;
        else if (/status/i.test(label)) statusSel = s;
      });
      if (!deptSel) {
        var sels = $$('select');
        if (sels.length >= 1 && /department/i.test(txt(sels[0].parentElement || sels[0]))) deptSel = sels[0];
      }
      if (!statusSel) {
        $$('select').forEach(function (s) {
          if (s !== deptSel && /active|status/i.test(txt(s))) statusSel = s;
        });
      }
      /* Dark template (2026-11-17): its filter selects carry no
       * aria-label, so find them by their OPTION values instead.
       * (The department select's options are the department names;
       * the status select's are the status names.) Without this the
       * department filter is never wired on dark desktop. */
      var deptSet = {}, statSet = {};
      emps.forEach(function (e) { if (e.department) deptSet[e.department] = 1; if (e.status) statSet[String(e.status).toLowerCase()] = 1; });
      if (!deptSel) {
        $$('select').forEach(function (s) {
          if (deptSel) return;
          var opts = $$('option', s).map(function (o) { return txt(o); });
          if (opts.some(function (o) { return !!deptSet[o]; })) deptSel = s;
        });
      }
      if (!statusSel) {
        $$('select').forEach(function (s) {
          if (statusSel) return;
          var opts = $$('option', s).map(function (o) { return txt(o).toLowerCase(); });
          if (opts.some(function (o) { return !!statSet[o]; })) statusSel = s;
        });
      }
      if (deptSel && !deptSel.dataset.rvcLive) {
        deptSel.dataset.rvcLive = '1';
        var depts = [];
        emps.forEach(function (e) { if (e.department && depts.indexOf(e.department) === -1) depts.push(e.department); });
        depts.sort();
        deptSel.innerHTML = '';
        var optAll = document.createElement('option');
        optAll.textContent = 'All Departments';
        deptSel.appendChild(optAll);
        depts.forEach(function (d) {
          var o = document.createElement('option');
          o.textContent = d;
          deptSel.appendChild(o);
        });
      }
      if (statusSel && !statusSel.dataset.rvcLive) {
        statusSel.dataset.rvcLive = '1';
        var stats = [];
        emps.forEach(function (e) { if (e.status && stats.indexOf(e.status) === -1) stats.push(e.status); });
        stats.sort();
        var first = statusSel.querySelector('option');
        statusSel.innerHTML = '';
        var oAll = document.createElement('option');
        oAll.textContent = first ? txt(first) : 'All Statuses';
        statusSel.appendChild(oAll);
        stats.forEach(function (st) {
          var o = document.createElement('option');
          o.textContent = st.charAt(0).toUpperCase() + st.slice(1);
          o.value = st;
          statusSel.appendChild(o);
        });
      }
      /* Employee delete (2026-11-17): deleted records are hidden by
       * default. The "Show deleted" toggle reveals them; a search
       * query that matches a deleted employee reveals that row even
       * without the toggle, and picking "Deleted" in the status
       * filter reveals them too. */
      var showDeleted = false;
      try {
        if (!document.getElementById('hrms-show-deleted')) {
          var tglHost = (search && search.parentElement) || (statusSel && statusSel.parentElement) || null;
          if (tglHost) {
            var tgl = document.createElement('label');
            tgl.style.cssText = 'display:inline-flex;align-items:center;gap:6px;font-size:13px;white-space:nowrap;cursor:pointer;margin-left:8px;';
            var tglBox = document.createElement('input');
            tglBox.type = 'checkbox';
            /* The id lives on the checkbox itself (not the label) so
             * its .checked state is directly readable. */
            tglBox.id = 'hrms-show-deleted';
            tglBox.addEventListener('change', function () { showDeleted = !!tglBox.checked; apply(); });
            tgl.appendChild(tglBox);
            tgl.appendChild(document.createTextNode('Show deleted'));
            tglHost.appendChild(tgl);
          }
        }
      } catch (_) {}
      var apply = function () {
        try {
          var q = search ? (search.value || '').toLowerCase() : '';
          var dept = deptSel ? (deptSel.value || '') : '';
          var stat = statusSel ? (statusSel.value || '') : '';
          var table = firstTable();
          var shown = 0;
          var isDel = function (e) { return String(e.status || '').toLowerCase() === 'deleted'; };
          var delHidden = function (e) { return isDel(e) && !showDeleted && !q && !/^deleted$/i.test(stat || ''); };
          if (table) {
            $$('tbody tr', table).forEach(function (row) {
              var e = byId[row.dataset.empId || ''];
              if (!e) { row.style.display = ''; return; }
              var hay = [fullName(e), e.email, e.emp_code, e.designation, e.department].join(' ').toLowerCase();
              var ok = true;
              if (q && hay.indexOf(q) === -1) ok = false;
              /* Guard (2026-11-17): only filter on a value that is a
               * real department/status. A misdetected select (the dark
               * template's "Status: All" first option, or a pagination
               * select) must never hide the whole directory — before
               * this guard, "Status: All" failed /^all/i and filtered
               * every row out on dark desktop. */
              if (dept && dept !== 'All Departments' && deptSet[dept] && e.department !== dept) ok = false;
              if (stat && !/all/i.test(stat) && statSet[String(stat).toLowerCase()] && String(e.status || '').toLowerCase() !== String(stat).toLowerCase()) ok = false;
              if (delHidden(e)) ok = false;
              row.style.display = ok ? '' : 'none';
              if (ok) shown++;
            });
          } else {
            /* Cards view (#cards-view, no table on this template):
             * the same rule — deleted cards hidden unless revealed. */
            try {
              var cv = document.getElementById('cards-view');
              if (cv) {
                Array.prototype.forEach.call(cv.children, function (card) {
                  var ce = byId[card.dataset ? (card.dataset.empId || '') : ''];
                  if (!ce) return;
                  var ch = [fullName(ce), ce.email, ce.emp_code, ce.designation, ce.department].join(' ').toLowerCase();
                  var cok = true;
                  if (q && ch.indexOf(q) === -1) cok = false;
                  if (dept && dept !== 'All Departments' && deptSet[dept] && ce.department !== dept) cok = false;
                  if (stat && !/all/i.test(stat) && statSet[String(stat).toLowerCase()] && String(ce.status || '').toLowerCase() !== String(stat).toLowerCase()) cok = false;
                  if (delHidden(ce)) cok = false;
                  card.style.display = cok ? '' : 'none';
                  if (cok) shown++;
                });
              }
            } catch (_) {}
          }
          if (table || document.getElementById('cards-view')) setShowing('hrms-showing-entries', shown);
        } catch (_) {}
      };
      if (search && !search.dataset.rvcLive) { search.dataset.rvcLive = '1'; search.addEventListener('input', apply); }
      if (deptSel && !deptSel.dataset.rvcLive2) { deptSel.dataset.rvcLive2 = '1'; deptSel.addEventListener('change', apply); }
      if (statusSel && !statusSel.dataset.rvcLive2) { statusSel.dataset.rvcLive2 = '1'; statusSel.addEventListener('change', apply); }
      /* Employee delete (2026-11-17): run once on load — otherwise
       * deleted rows stay visible until the user touches a filter,
       * because apply() was only wired to events. */
      try { apply(); } catch (_) {}
    } catch (_) {}
  }

  /* Employee delete (2026-11-17): confirm-before-delete modal. The
   * record is only hidden (status 'deleted'); search still finds it
   * with full history, and the code is never reused. The linked login
   * is deactivated. Guards (self / last platform admin) come from the
   * server as 400s and are shown in the modal. */
  function openEmployeeDelete(emp) {
    try {
      var old = document.getElementById('hrms-delete-modal');
      if (old) old.remove();
      var overlay = document.createElement('div');
      overlay.id = 'hrms-delete-modal';
      overlay.style.cssText = 'position:fixed;inset:0;z-index:99999;display:flex;align-items:center;justify-content:center;padding:16px;background:rgba(0,0,0,.45);';
      var box = document.createElement('div');
      box.style.cssText = 'width:100%;max-width:480px;border-radius:16px;padding:20px;' + (IS_DARK ? 'background:#1f2937;color:#f9fafb;' : 'background:#fff;color:#111827;');
      var nm = fullName(emp);
      var code = emp.emp_code || '';
      box.innerHTML =
        '<h3 style="margin:0 0 8px;font-size:18px;font-weight:700;">Delete employee?</h3>' +
        '<p style="margin:0 0 8px;">Delete <strong>' + rvcEsc(nm) + '</strong>' + (code ? ' (' + rvcEsc(code) + ')' : '') + '?</p>' +
        '<p style="margin:0 0 16px;font-size:14px;opacity:.85;">They will be removed from the Employees list and their login will be deactivated. The record is kept — search still finds it with the full history (joining date to last working day, payroll, attendance, leaves) — and the employee code ' + (code ? rvcEsc(code) : '—') + ' will never be reused.</p>' +
        '<p data-hrms-del-err style="display:none;margin:0 0 12px;color:#dc2626;font-size:14px;"></p>' +
        '<div style="display:flex;justify-content:flex-end;gap:8px;">' +
        '<button type="button" data-hrms-del-cancel style="padding:8px 14px;border-radius:8px;border:1px solid #d1d5db;background:transparent;cursor:pointer;">Cancel</button>' +
        '<button type="button" data-hrms-del-confirm style="padding:8px 14px;border-radius:8px;border:0;background:#dc2626;color:#fff;font-weight:600;cursor:pointer;">Delete</button>' +
        '</div>';
      overlay.appendChild(box);
      document.body.appendChild(overlay);
      var close = function () { try { overlay.remove(); } catch (_) {} };
      box.querySelector('[data-hrms-del-cancel]').addEventListener('click', close);
      overlay.addEventListener('click', function (ev) { if (ev.target === overlay) close(); });
      box.querySelector('[data-hrms-del-confirm]').addEventListener('click', function () {
        var btn = box.querySelector('[data-hrms-del-confirm]');
        var errEl = box.querySelector('[data-hrms-del-err]');
        btn.disabled = true;
        api('employees/' + emp.id, { method: 'DELETE' }).then(function () {
          toast('Employee deleted.');
          close();
          window.location.reload();
        }).catch(function (err) {
          btn.disabled = false;
          if (errEl) { errEl.style.display = ''; errEl.textContent = (err && err.message) || 'Could not delete employee.'; }
        });
      });
    } catch (_) {}
  }

  /* HB-002 (human sweep 2026-11-16): the employee edit form. There
   * was no edit UI anywhere on the E1 side ("Edit Profile" and the
   * section Edit buttons were silent no-ops, the directory ACTIONS
   * column was "—"). This builds a prefilled modal from the live
   * record and PUTs /employees/{id}; the modal stays open on a
   * failure and shows the server's message. Employee code cannot be
   * changed here (it is the record's identity; CB-008 locks the
   * link fields). Empty strings mean "no change" server-side, so
   * clearing a field leaves its stored value; picking "No manager"
   * likewise leaves the current manager (there is no way to unset a
   * manager through PUT today). */
  function openEmployeeEdit(emp, emps) {
    try {
      var old = document.getElementById('hrms-edit-modal');
      if (old) old.remove();
      var overlay = document.createElement('div');
      overlay.id = 'hrms-edit-modal';
      overlay.style.cssText = 'position:fixed;inset:0;z-index:99998;display:flex;align-items:center;justify-content:center;padding:16px;background:rgba(0,0,0,.45);';
      var box = document.createElement('div');
      box.style.cssText = 'width:100%;max-width:560px;max-height:90vh;overflow-y:auto;border-radius:16px;padding:20px;' + (IS_DARK ? 'background:#1f2937;color:#f9fafb;' : 'background:#fff;color:#111827;');
      var title = document.createElement('h2');
      title.style.cssText = 'font:600 18px system-ui,sans-serif;margin:0 0 4px;';
      title.textContent = 'Edit Employee — ' + fullName(emp);
      box.appendChild(title);
      var sub = document.createElement('p');
      sub.style.cssText = 'font:13px system-ui,sans-serif;opacity:.75;margin:0 0 16px;';
      sub.textContent = (emp.emp_code || '') + ' · Employee code cannot be changed here.';
      box.appendChild(sub);
      var form = document.createElement('div');
      var inputs = {};
      var fieldCss = 'width:100%;box-sizing:border-box;padding:9px 10px;border-radius:8px;border:1px solid #d1d5db;font:14px system-ui,sans-serif;' + (IS_DARK ? 'background:#111827;color:#f9fafb;border-color:#4b5563;' : '');
      var labelCss = 'display:block;font:600 13px system-ui,sans-serif;margin:10px 0 4px;';
      [
        { key: 'first_name', label: 'First Name *', value: emp.first_name || '' },
        { key: 'last_name', label: 'Last Name', value: emp.last_name || '' },
        { key: 'email', label: 'Work Email', value: emp.email || '', type: 'email' },
        { key: 'phone', label: 'Phone', value: emp.phone || '' },
        { key: 'designation', label: 'Job Title / Role', value: emp.designation || '' },
        { key: 'joining_date', label: 'Start Date', value: emp.joining_date || '', type: 'date' }
      ].forEach(function (f) {
        var lab = document.createElement('label');
        lab.style.cssText = labelCss;
        lab.textContent = f.label;
        var inp = document.createElement('input');
        inp.type = f.type || 'text';
        inp.value = f.value;
        inp.style.cssText = fieldCss;
        lab.appendChild(inp);
        form.appendChild(lab);
        inputs[f.key] = inp;
      });
      var mkSelect = function (label, key, options, current) {
        var lab = document.createElement('label');
        lab.style.cssText = labelCss;
        lab.textContent = label;
        var sel = document.createElement('select');
        sel.style.cssText = fieldCss;
        options.forEach(function (o) {
          var op = document.createElement('option');
          op.value = o.value; op.textContent = o.label;
          sel.appendChild(op);
        });
        sel.value = current || '';
        lab.appendChild(sel);
        form.appendChild(lab);
        inputs[key] = sel;
      };
      var deptOpts = [{ value: '', label: '—' }];
      var seenD = {};
      (emps || []).forEach(function (e) {
        var d = (e.department || '').trim();
        if (d && !seenD[d]) { seenD[d] = 1; deptOpts.push({ value: d, label: d }); }
      });
      if (emp.department && !seenD[(emp.department || '').trim()]) deptOpts.push({ value: emp.department, label: emp.department });
      mkSelect('Department', 'department', deptOpts, emp.department || '');
      var etOpts = EMPLOYMENT_TYPES.map(function (t) { return { value: t.value, label: t.label }; });
      if (emp.employment_type && !EMPLOYMENT_TYPES.some(function (t) { return t.value === emp.employment_type; })) {
        etOpts.push({ value: emp.employment_type, label: emp.employment_type });
      }
      mkSelect('Employment Type', 'employment_type', etOpts, emp.employment_type || 'full_time');
      var mgrOpts = [{ value: '', label: 'No manager' }];
      (emps || []).forEach(function (e) {
        if (String(e.id) === String(emp.id)) return;
        mgrOpts.push({ value: String(e.id), label: fullName(e) + (e.designation ? ' (' + e.designation + ')' : '') });
      });
      mkSelect('Direct Manager', 'manager_id', mgrOpts, emp.manager_id != null ? String(emp.manager_id) : '');
      box.appendChild(form);
      var err = document.createElement('p');
      err.style.cssText = 'font:13px system-ui,sans-serif;color:#dc2626;margin:12px 0 0;display:none;';
      box.appendChild(err);
      var row = document.createElement('div');
      row.style.cssText = 'display:flex;justify-content:flex-end;gap:8px;margin-top:16px;';
      var cancel = document.createElement('button');
      cancel.type = 'button'; cancel.textContent = 'Cancel';
      cancel.style.cssText = 'padding:9px 16px;border-radius:8px;border:1px solid #d1d5db;background:transparent;cursor:pointer;font:600 14px system-ui,sans-serif;';
      var save = document.createElement('button');
      save.type = 'button'; save.textContent = 'Save Changes';
      save.style.cssText = 'padding:9px 16px;border-radius:8px;border:0;background:#004ac6;color:#fff;cursor:pointer;font:600 14px system-ui,sans-serif;';
      row.appendChild(cancel); row.appendChild(save);
      box.appendChild(row);
      overlay.appendChild(box);
      overlay.addEventListener('click', function (e) { if (e.target === overlay) overlay.remove(); });
      cancel.addEventListener('click', function () { overlay.remove(); });
      save.addEventListener('click', function () {
        try {
          if (save.disabled) return;
          var payload = {};
          ['first_name', 'last_name', 'email', 'phone', 'designation', 'department', 'employment_type', 'joining_date', 'manager_id'].forEach(function (k) {
            var v = (inputs[k] && inputs[k].value != null) ? String(inputs[k].value).trim() : '';
            payload[k] = v;
          });
          if (!payload.first_name) {
            err.textContent = 'First name is required.';
            err.style.display = 'block';
            return;
          }
          save.disabled = true;
          api('employees/' + encodeURIComponent(emp.id), { method: 'PUT', body: payload }).then(function () {
            toast('Employee updated.');
            empCache = null;
            window.location.reload();
          }).catch(function (e2) {
            save.disabled = false;
            err.textContent = (e2 && e2.message) || 'Could not save changes. Please try again.';
            err.style.display = 'block';
          });
        } catch (_) { try { save.disabled = false; } catch (_) {} }
      });
      document.body.appendChild(overlay);
      try { if (inputs.first_name) inputs.first_name.focus(); } catch (_) {}
    } catch (_) {}
  }

  /* HB-002: wire the profile page's "Edit Profile" + section Edit
   * buttons to openEmployeeEdit. Non-HR-admin seats never see them.
   * REFIX 2026-11-17: match on buttonLabel(), not on raw txt() —
   * the hero button's text is "edit Edit Profile" (icon word +
   * label), which neither findButtonsExact('Edit Profile') nor the
   * old /^edit( edit)?$/ regex ever matched. */
  /* T2-006 (sweep v2): hide every template Edit button on a deleted
   * profile — same buttonLabel() selection as wireProfileEditButtons,
   * which only ever WIRED the buttons, leaving the template's 4 Edit
   * buttons visible and enabled on a deleted record (dead clicks). */
  function hideProfileEditButtons() {
    $$('button').forEach(function (b) {
      var t = buttonLabel(b);
      if (t === 'Edit Profile' || t === 'Edit') b.style.display = 'none';
    });
  }
  function wireProfileEditButtons(emp, emps) {
    var candidates = [];
    $$('button').forEach(function (b) {
      var t = buttonLabel(b);
      if (t === 'Edit Profile' || t === 'Edit') candidates.push(b);
    });
    candidates.forEach(function (b) {
      if (!IS_HR_ADMIN) { b.style.display = 'none'; return; }
      if (b.dataset.rvcEditWired) return;
      b.dataset.rvcEditWired = '1';
      b.addEventListener('click', function (e) {
        try { e.preventDefault(); } catch (_) {}
        openEmployeeEdit(emp, emps);
      });
    });
  }

  /* HB-014 (human sweep 2026-11-16): the attendance footer said
   * "Page 1 of 50" with 0 entries (the rows-per-page default leaking
   * into the page count). The page count now derives from the actual
   * entries and the selected rows-per-page; the page-number buttons
   * are rebuilt to match, and the pager chevrons are disabled — the
   * table shows the whole month at once, so there is no paging to do. */
  function renderAttPagination() {
    try {
      var perSel = document.getElementById('hrms-att-per-page');
      var per = perSel ? parseInt(perSel.value, 10) : 25;
      if (!per || per < 1) per = 25;
      var pages = _attTotal === 0 ? 1 : Math.ceil(_attTotal / per);
      var label = document.getElementById('hrms-att-page-label');
      if (label) label.textContent = 'Page 1 of ' + pages;
      var nums = document.getElementById('hrms-att-page-nums');
      if (nums) {
        nums.innerHTML = '';
        for (var p = 1; p <= pages; p++) {
          var b = document.createElement('button');
          b.type = 'button';
          b.textContent = String(p);
          b.disabled = true;
          b.title = 'The table shows the whole month at once';
          b.className = p === 1
            ? 'px-space-sm font-label-md text-label-md font-semibold text-on-surface'
            : 'px-space-sm py-1 font-label-md text-label-md text-on-surface-variant rounded';
          nums.appendChild(b);
        }
      }
      var pager = document.getElementById('hrms-att-pager');
      if (pager) {
        pager.querySelectorAll('button').forEach(function (pb) {
          if (pb.disabled) return;
          pb.disabled = true;
          pb.title = 'The table shows the whole month at once';
        });
      }
      if (perSel && !perSel.dataset.rvcLive) {
        perSel.dataset.rvcLive = '1';
        perSel.addEventListener('change', function () { renderAttPagination(); });
      }
    } catch (_) {}
  }

  function wireEmployeeProfile() {
    var params = {};
    try { params = new URLSearchParams(window.location.search); } catch (_) {}
    var idParam = params.get('id');
    /* HB-003: leave balance needs the employee's own leave requests
     * (pending count) and attendance rate needs this employee's rows
     * over the current + 5 prior months. */
    var _attMonths = (function () {
      var out = [], d = new Date();
      for (var k = 0; k < 6; k++) {
        out.push(d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2));
        d.setMonth(d.getMonth() - 1);
      }
      return out;
    })();
    return Promise.all([
      getEmployees().catch(function () { return []; }),
      getMe().catch(function () { return {}; }),
      apiList('leaves/balances').catch(function () { return null; }),
      apiList('reviews').catch(function () { return []; }),
      apiList('leaves').catch(function () { return []; }),
      Promise.all(_attMonths.map(function (mm) {
        return apiList('attendance?month=' + encodeURIComponent(mm)).catch(function () { return []; });
      }))
    ]).then(function (parts) {
      try {
        var emps = parts[0] || [], me = parts[1] || {}, balances = parts[2], reviews = parts[3] || [];
        var allLeaves = Array.isArray(parts[4]) ? parts[4] : [];
        var attMonths = parts[5] || [];
        var emp = null;
        if (idParam) emp = employeeById(idParam);
        if (!emp) {
          var linked = linkedEmployeeId(me);
          if (linked) emp = employeeById(linked);
        }
        if (!emp && USER.email) emp = employeeByEmail(USER.email);
        var nameEl = null;
        var heads = $$('h1,h2,h3');
        for (var i = 0; i < heads.length; i++) {
          var t = txt(heads[i]);
          if (t && !/employee profile|overview|personal details|work information|contact information|reporting structure/i.test(t) && t.length < 80) { nameEl = heads[i]; break; }
        }
        if (!emp) {
          /* T2-008 (sweep v2, regression of HB-003): the heading alone
           * was fixed but the rest of the template — fictional Priya
           * Sharma, Senior Software Engineer, Amit Kumar, 96% — stayed
           * visible. Hide the whole template profile and show ONLY the
           * honest state. Nav/sidebar stay (they live outside <main>). */
          var mainEl = document.querySelector('main');
          if (mainEl) mainEl.style.display = 'none';
          var note = document.createElement('div');
          note.id = 'hrms-no-profile';
          note.innerHTML = '<h1 style="font:600 20px system-ui,sans-serif;margin:0 0 8px">No employee record linked to this login</h1>' +
            '<p style="font:14px system-ui,sans-serif;margin:0">Your account has no employee record linked to it yet. Ask your HR admin to link your account to an employee record.</p>';
          if (mainEl && mainEl.parentNode) mainEl.parentNode.insertBefore(note, mainEl);
          else document.body.insertBefore(note, document.body.firstChild);
          return;
        }
        if (nameEl) nameEl.textContent = fullName(emp);
        // RV-19: profile headshot is an initials avatar (template
        // default is a neutral circle with "—").
        try {
          var pav = document.getElementById('hrms-profile-avatar');
          if (pav) pav.textContent = initialsOf(fullName(emp));
        } catch (_) {}
        /* HB-003 (human sweep 2026-11-16): every profile field is
         * wired to the live record. The old setLabeledValue() filled
         * only the FIRST matching label, so the hero pills got live
         * values while the Work Information section kept the
         * template's fictional ones (Engineering / Senior Software
         * Engineer). setLabeledValueAll fills EVERY match, and fields
         * with no live source get an honest "—" instead of the
         * template's invented text. */
        var mgr = employeeById(emp.manager_id);
        var code = emp.emp_code || emp.id || '';
        var empType = empTypeLabel(emp.employment_type);
        var joinedTxt = emp.joining_date ? fmtDayMonthYear(emp.joining_date) : '—';
        var tenure = tenureText(emp.joining_date);
        var joinedFull = emp.joining_date ? ('Joined ' + joinedTxt + (tenure ? ' (' + tenure + ')' : '')) : '—';
        setLabeledValueAll(/^(employee id|id)$/i, code);
        setLabeledValueAll(/^work email$/i, emp.email || '—');
        setLabeledValueAll(/^personal email$/i, '—');
        setLabeledValueAll(/^phone$/i, emp.phone || '—');
        setLabeledValueAll(/^primary mobile$/i, emp.phone || '—');
        setLabeledValueAll(/^(alternate phone|secondary \/ whatsapp)$/i, '—');
        setLabeledValueAll(/^department$/i, emp.department || '—');
        setLabeledValueAll(/^(job role|designation|title)$/i, emp.designation || '—');
        setLabeledValueAll(/^(date of joining|joined|joining date)$/i, joinedTxt);
        setLabeledValueAll(/^employment type$/i, empType);
        setLabeledValueAll(/^work location$/i, '—');
        setLabeledValueAll(/^(working model|work model|work mode)$/i, '—');
        setLabeledValueAll(/^probation( period| status)?$/i, '—');
        setLabeledValueAll(/^notice period$/i, '—');
        setLabeledValueAll(/^security clearance$/i, '—');
        setLabeledValueAll(/^timezone$/i, '—');
        setLabeledValueAll(/^languages$/i, '—');
        setLabeledValueAll(/^address$/i, emp.address || '—');
        setLabeledValueAll(/^(current residential address)$/i, emp.address || '—');
        setLabeledValueAll(/^(emergency contact)$/i, '—');
        setLabeledValueAll(/^(reporting manager|direct manager)$/i, mgr ? fullName(mgr) : 'No manager assigned');
        setLabeledValueAll(/^reports to$/i, mgr ? fullName(mgr) : '—');
        /* Employee delete (2026-11-17): a deleted record shows a
         * banner — hidden from the directory, kept for history. (The
         * banner is built before the LWD row so the mobile fallback
         * below can anchor under it.) */
        try {
          if (String(emp.status || '').toLowerCase() === 'deleted' && !document.getElementById('hrms-prof-deleted-banner')) {
            var bn = document.createElement('div');
            bn.id = 'hrms-prof-deleted-banner';
            bn.style.cssText = 'margin:12px 16px 0;padding:12px 16px;border-radius:12px;background:#fef2f2;color:#991b1b;border:1px solid #fecaca;font-size:14px;';
            bn.textContent = 'This employee was deleted' + (emp.exited_date ? ' on ' + fmtDayMonthYear(emp.exited_date) : '') + '. The record is hidden from the Employees list but kept for history — joining date to last working day, payroll, attendance and leaves below.';
            var mn = document.querySelector('main');
            if (mn) mn.insertBefore(bn, mn.firstChild);
          }
        } catch (_) {}
        /* Employee delete (2026-11-17): Last Working Day. The desktop
         * template has no LWD row, so one is injected after the Date of
         * Joining row (same label/value markup) when the record carries
         * an exited_date (exited or deleted). The mobile template has
         * no Date of Joining row, so the LWD line goes right under the
         * banner instead. */
        try {
          if (emp.exited_date) {
            var joinSpan = null;
            $$('span').forEach(function (sp) { if (!joinSpan && txt(sp) === 'Date of Joining') joinSpan = sp; });
            if (joinSpan) {
              var joinRow = joinSpan.parentElement;
              if (joinRow && !document.getElementById('hrms-prof-lwd-row')) {
                var lwdRow = joinRow.cloneNode(false);
                lwdRow.id = 'hrms-prof-lwd-row';
                var lwdLab = document.createElement('span');
                lwdLab.className = 'text-on-surface-variant';
                lwdLab.textContent = 'Last Working Day';
                var lwdVal = document.createElement('span');
                lwdVal.className = 'font-medium text-on-surface';
                lwdVal.textContent = fmtDayMonthYear(emp.exited_date);
                lwdRow.appendChild(lwdLab);
                lwdRow.appendChild(lwdVal);
                joinRow.parentElement.insertBefore(lwdRow, joinRow.nextSibling);
              }
            } else if (!document.getElementById('hrms-prof-lwd-row')) {
              var bn2 = document.getElementById('hrms-prof-deleted-banner');
              var lwdLine = document.createElement('div');
              lwdLine.id = 'hrms-prof-lwd-row';
              lwdLine.style.cssText = 'margin:8px 16px 0;font-size:14px;';
              lwdLine.textContent = 'Last Working Day: ' + fmtDayMonthYear(emp.exited_date);
              if (bn2 && bn2.parentElement) bn2.parentElement.insertBefore(lwdLine, bn2.nextSibling);
              else { var mn2 = document.querySelector('main'); if (mn2) mn2.insertBefore(lwdLine, mn2.firstChild); }
            }
          }
        } catch (_) {}
        /* Hero meta rows (icon + value, no label): mail / call /
         * location / calendar. */
        setIconValue('mail', emp.email || '—');
        setIconValue('call', emp.phone || '—');
        setIconValue('location_on', emp.address || '—');
        setIconValue('calendar_today', joinedFull);
        setIconValue('calendar_month', joinedFull);
        setIconValue('event_available', joinedFull);
        /* Hero title / code / subtitle (ids in the templates). */
        setTextById('hrms-prof-hero-title', emp.designation || '—');
        setTextById('hrms-prof-hero-code', code);
        setTextById('hrms-prof-hero-subtitle', emp.designation || '—');
        setTextById('hrms-prof-hero-dept', emp.department || '—');
        setTextById('hrms-prof-hero-emptype', empType);
        setTextById('hrms-prof-crumb-code', code);
        /* KPI cards (ids in the templates): experience has no source
         * in the HRMS record, so it reads "—" honestly; leave balance
         * is the live remaining days across CL/SL/EL; attendance is
         * the live present rate over the last 6 months of rows. */
        setTextById('hrms-prof-exp', '—');
        setTextById('hrms-prof-exp-sub', 'No experience on file');
        var pendingMine = allLeaves.filter(function (l) {
          return String(l.employee_id) === String(emp.id) && String(l.status || '').toLowerCase() === 'pending';
        }).length;
        var leaveTotal = null;
        if (balances && typeof balances === 'object' && !Array.isArray(balances)) {
          leaveTotal = 0;
          ['CL', 'SL', 'EL'].forEach(function (t) {
            if (balances[t] && typeof balances[t].balance === 'number') leaveTotal += balances[t].balance;
          });
        }
        setTextById('hrms-prof-leave', leaveTotal == null ? '—' : (leaveTotal + (leaveTotal === 1 ? ' Day' : ' Days')));
        setTextById('hrms-prof-leave-sub', pendingMine ? (pendingMine + (pendingMine === 1 ? ' pending approval' : ' pending approvals')) : 'No pending approvals');
        var attRows = [];
        attMonths.forEach(function (list) { if (Array.isArray(list)) attRows = attRows.concat(list); });
        var mineAtt = attRows.filter(function (r) { return String(r.employee_id) === String(emp.id); });
        var attPres = mineAtt.filter(function (r) { return r.status === 'present' || r.status === 'half'; }).length;
        var attAbs = mineAtt.filter(function (r) { return r.status === 'absent'; }).length;
        var attDen = attPres + attAbs;
        setTextById('hrms-prof-att', attDen ? (Math.round(100 * attPres / attDen) + '%') : '—');
        setTextById('hrms-prof-att-sub', attDen ? 'Present rate · last 6 months' : 'No attendance records yet');
        /* "YOU" badge: only on the viewer's own record (HB-003 showed
         * it on Amit while viewing as the admin test account). */
        try {
          var youBadge = document.getElementById('hrms-prof-you-badge');
          var isSelf = !!(me && me.employee && String(me.employee.id) === String(emp.id));
          if (youBadge) youBadge.style.display = isSelf ? '' : 'none';
        } catch (_) {}
        /* Edit affordances (HB-002): HR admins only. A deleted record
         * is read-only — no edit buttons (restore has no UI yet).
         * T2-006 (sweep v2): the old guard only SKIPPED the wiring, so
         * the template's Edit buttons stayed visible and enabled. */
        try {
          if (String(emp.status || '').toLowerCase() === 'deleted') hideProfileEditButtons();
          else wireProfileEditButtons(emp, emps);
        } catch (_) {}
        /* RV-C (re-scan): the reporting tree showed fictional people
         * (Amit Kumar as manager, Priya Sharma as the subject, Rohan /
         * Neha / Vikram as the squad, with invented "L6/L4/L2/L3"
         * levels and a "Sprint Pod A"). The template now ships
         * neutral placeholders with ids; they are filled here from
         * the live roster. The work-anniversary milestone is derived
         * from the subject's joining date. */
        try {
          var mgrName = mgr ? fullName(mgr) : null;
          var mn = document.getElementById('hrms-prof-mgr-name');
          if (mn) mn.textContent = mgrName || 'No manager assigned';
          var mt = document.getElementById('hrms-prof-mgr-title');
          if (mt) mt.textContent = mgr ? (mgr.designation || '') : '—';
          if (mgr) rvcAvatarInitials(mn, mgrName);
          var cn = document.getElementById('hrms-prof-cur-name');
          if (cn) cn.textContent = fullName(emp);
          var ct = document.getElementById('hrms-prof-cur-title');
          if (ct) ct.textContent = emp.designation || '';
          rvcAvatarInitials(cn, fullName(emp));
          var emBtn = document.getElementById('hrms-prof-mgr-email');
          if (emBtn && mgr && mgr.email) {
            emBtn.setAttribute('href', 'mailto:' + mgr.email);
            emBtn.setAttribute('aria-label', 'Email ' + mgrName);
          }
          var reports = emps.filter(function (e) { return String(e.manager_id || '') === String(emp.id); });
          var sqCount = document.getElementById('hrms-prof-squad-count');
          if (sqCount) sqCount.textContent = 'Direct Reports (' + reports.length + ')';
          var squad = document.getElementById('hrms-prof-squad');
          if (squad) {
            var tmplSq = squad.children[0] || null;
            if (tmplSq) {
              squad.innerHTML = '';
              if (!reports.length) {
                squad.innerHTML = rvcNoData('No direct reports.');
              } else {
                reports.forEach(function (r) {
                  var row = tmplSq.cloneNode(true);
                  var nm = fullName(r);
                  var sps = Array.prototype.filter.call(row.querySelectorAll('span'), function (el) {
                    return (el.className || '').indexOf('material-symbols') === -1 && txt(el).length > 0;
                  });
                  if (sps[0]) sps[0].textContent = nm;
                  if (sps[1]) sps[1].textContent = r.designation || '';
                  var im = row.querySelector('img');
                  if (im && im.parentElement) {
                    var av2 = im.parentElement;
                    av2.innerHTML = '';
                    av2.style.display = 'flex';
                    av2.style.alignItems = 'center';
                    av2.style.justifyContent = 'center';
                    var ini2 = document.createElement('span');
                    ini2.textContent = initialsOf(nm);
                    ini2.style.fontWeight = '600';
                    av2.appendChild(ini2);
                  }
                  squad.appendChild(row);
                });
              }
            }
          }
          var ann = rvcNextAnniv(emp.joining_date);
          setTextById('hrms-prof-milestone-title', ann.title);
          setTextById('hrms-prof-milestone-date', ann.date);
        } catch (_) {}
        if (balances && typeof balances === 'object' && !Array.isArray(balances)) applyLeaveBalances(balances);
        // RV-11: the rating box (id="hrms-profile-rating", template
        // default "— / 5") shows the live rating when one exists and an
        // honest "No reviews yet" when it does not. The id box is tried
        // first: setLabeledValue() on the light template would otherwise
        // overwrite the star icon next to the "Performance" label.
        var ratingBox = null;
        try { ratingBox = document.getElementById('hrms-profile-rating'); } catch (_) {}
        if (Array.isArray(reviews) && reviews.length) {
          var mine = reviews.filter(function (r) { return String(r.employee_id) === String(emp.id); });
          mine.sort(function (a, b) { return String(b.period || '').localeCompare(String(a.period || '')); });
          if (mine.length && mine[0].rating != null) {
            if (ratingBox) ratingBox.textContent = String(mine[0].rating) + ' / 5';
            else {
              setLabeledValue(/^performance$/i, String(mine[0].rating) + ' / 5');
              var ratingEl = findTextEl(/^\d+(\.\d+)?\s*\/\s*5$/, document.body);
              if (ratingEl) ratingEl.textContent = String(mine[0].rating) + ' / 5';
            }
          } else if (ratingBox) {
            ratingBox.textContent = 'No reviews yet';
          }
        } else if (ratingBox) {
          ratingBox.textContent = 'No reviews yet';
        }
        /* Employee delete (2026-11-17): full-history sections — payroll,
         * attendance (last 6 months), leave requests. Rendered for every
         * employee, so a deleted record found via search shows joining
         * date to last working day plus the complete history. */
        try {
          var mineLeaves = allLeaves.filter(function (l) { return String(l.employee_id) === String(emp.id); });
          api('employees/' + encodeURIComponent(emp.id) + '/payslips').then(function (d) {
            renderProfileHistory(emp, (d && d.payslips) || [], mineAtt, mineLeaves);
          }).catch(function () { renderProfileHistory(emp, [], mineAtt, mineLeaves); });
        } catch (_) {}
      } catch (_) {}
    }).catch(function () { warn('employee-profile'); });
  }

  /* Employee delete (2026-11-17): profile history sections. One card
   * per section (payroll / attendance / leaves), honest empty states.
   * Appended to <main>; the id guard keeps re-runs from doubling. */
  function renderProfileHistory(emp, payslips, attRows, leaves) {
    try {
      if (document.getElementById('hrms-prof-history')) return;
      var main = document.querySelector('main');
      if (!main) return;
      var wrap = document.createElement('div');
      wrap.id = 'hrms-prof-history';
      wrap.style.cssText = 'padding:0 16px 24px;display:flex;flex-direction:column;gap:16px;';
      var cardCls = 'bg-surface-container-lowest rounded-2xl shadow-sm p-space-md md:p-space-lg';
      var mkCard = function (title, sub) {
        var c = document.createElement('div');
        c.className = cardCls;
        var h = document.createElement('h2');
        h.className = 'font-headline-sm text-headline-sm text-on-surface';
        h.style.margin = '0 0 4px';
        h.textContent = title;
        c.appendChild(h);
        if (sub) {
          var s = document.createElement('p');
          s.style.cssText = 'margin:0 0 12px;font-size:13px;opacity:.75;';
          s.textContent = sub;
          c.appendChild(s);
        }
        return c;
      };
      var mkTable = function (heads, rows) {
        var t = document.createElement('table');
        t.style.cssText = 'width:100%;border-collapse:collapse;font-size:14px;';
        var thead = document.createElement('thead');
        var hr = document.createElement('tr');
        heads.forEach(function (hh) {
          var th = document.createElement('th');
          th.style.cssText = 'text-align:left;padding:6px 8px;border-bottom:1px solid rgba(0,0,0,.12);font-weight:600;';
          th.textContent = hh;
          hr.appendChild(th);
        });
        thead.appendChild(hr);
        t.appendChild(thead);
        var tb = document.createElement('tbody');
        rows.forEach(function (r) {
          var tr = document.createElement('tr');
          r.forEach(function (cell) {
            var td = document.createElement('td');
            td.style.cssText = 'padding:6px 8px;border-bottom:1px solid rgba(0,0,0,.06);';
            td.textContent = cell;
            tr.appendChild(td);
          });
          tb.appendChild(tr);
        });
        t.appendChild(tb);
        return t;
      };
      var noData = function (msg) {
        var p = document.createElement('p');
        p.style.cssText = 'margin:4px 0;font-size:14px;opacity:.75;';
        p.textContent = msg;
        return p;
      };
      /* Payroll history. */
      var pc = mkCard('Payroll history', 'Payslips for this employee, newest first.');
      if (payslips && payslips.length) {
        pc.appendChild(mkTable(['Month', 'Present days', 'Gross', 'Net'],
          payslips.map(function (p) {
            return [p.month || '—', String(p.present_days != null ? p.present_days : '—'),
              fmtMoney(p.gross), fmtMoney(p.net)];
          })));
      } else {
        pc.appendChild(noData('No payroll records for this employee.'));
      }
      wrap.appendChild(pc);
      /* Attendance history (last 6 months, newest first). */
      var ac = mkCard('Attendance history', 'Last 6 months.');
      var att = (attRows || []).slice().sort(function (a, b) { return String(b.date || '').localeCompare(String(a.date || '')); });
      if (att.length) {
        ac.appendChild(mkTable(['Date', 'Clock in', 'Clock out', 'Status'],
          att.slice(0, 60).map(function (r) {
            return [r.date ? fmtDayMonthYear(r.date) : '—', r.clock_in || '—', r.clock_out || '—', r.status || '—'];
          })));
        if (att.length > 60) ac.appendChild(noData('Showing the 60 most recent rows of ' + att.length + '.'));
      } else {
        ac.appendChild(noData('No attendance records in the last 6 months.'));
      }
      wrap.appendChild(ac);
      /* Leave requests. */
      var lc = mkCard('Leave requests', 'All leave requests for this employee, newest first.');
      var lvs = (leaves || []).slice().sort(function (a, b) { return String(b.from_date || '').localeCompare(String(a.from_date || '')); });
      if (lvs.length) {
        lc.appendChild(mkTable(['Type', 'From', 'To', 'Days', 'Status'],
          lvs.map(function (l) {
            return [l.leave_type || '—', l.from_date ? fmtDayMonthYear(l.from_date) : '—',
              l.to_date ? fmtDayMonthYear(l.to_date) : '—', String(l.days != null ? l.days : '—'), l.status || '—'];
          })));
      } else {
        lc.appendChild(noData('No leave requests for this employee.'));
      }
      wrap.appendChild(lc);
      main.appendChild(wrap);
    } catch (_) {}
  }

  /* Attendance month navigation state: the month wireAttendance is
   * currently showing (current month on load; the Calendar View
   * chevrons move it +-1). _attSeq drops stale renders when two
   * navigations race. */
  var _attViewMonth = null;
  var _attTotal = 0; /* rows in the currently viewed attendance month (HB-014) */
  var _attSeq = 0;
  function wireAttendance(viewMonth) {
    var month = viewMonth || currentMonth();
    var curM = currentMonth();
    _attViewMonth = month;
    var mySeq = ++_attSeq;
    /* RV-C (re-scan): the dark date input read "Apr 22, 2025", the
     * light "Today: Thursday, Oct 24, 2024" and "Shift Cycle
     * 2024-W43" were stale. All three now show the live date/week. */
    try {
      var _now = new Date();
      var _di = document.getElementById('hrms-att-date');
      if (_di) _di.value = rvcDateShort(_now);
      setTextById('hrms-att-today', 'Today: ' + rvcDateLong(_now));
      setTextById('hrms-att-cycle', 'Shift Cycle ' + rvcISOWeek(_now));
    } catch (_) {}
    /* Month navigation: the dark template's Calendar View chevrons
     * flank #hrms-att-cal-month and had no handler — the page was
     * stuck on the current month. Re-run the wiring for month+-1.
     * The light template has no month chevrons (week nav instead),
     * so this is a no-op there. Bound once (dataset guard) so
     * re-runs don't double-bind. */
    try {
      var calMonthEl = document.getElementById('hrms-att-cal-month');
      if (calMonthEl) {
        var bindMonthNav = function (btn, delta) {
          if (btn && btn.tagName === 'BUTTON' && !btn.dataset.rvcMonthNav) {
            btn.dataset.rvcMonthNav = '1';
            btn.title = delta < 0 ? 'Previous month' : 'Next month';
            btn.addEventListener('click', function (e) {
              try { e.preventDefault(); } catch (_) {}
              wireAttendance(rvcShiftMonth(_attViewMonth, delta));
            });
          }
        };
        bindMonthNav(calMonthEl.previousElementSibling, -1);
        bindMonthNav(calMonthEl.nextElementSibling, 1);
      }
    } catch (_) {}
    /* HB-012 (human sweep 2026-11-16): the LIGHT template has no
     * #hrms-att-cal-month — its "<"/">" buttons were dead and the Oct
     * 2026 row was unreachable in the default view. Wire them to the
     * same month +-1 re-fetch as the dark chevrons (the API is
     * month-scoped, so the buttons move months).
     * REFIX 2026-11-17 (P1 FAIL 2): the fix retitled the buttons to
     * "Previous month"/"Next month" but the old title-based binder
     * still searched for the OLD titles "Previous Week"/"Next Week" — it matched
     * nothing, so no handler was ever bound. Titles are display
     * strings, never identifiers: bind by id first
     * (#hrms-att-prev-month / #hrms-att-next-month, added to the
     * light template), then by position (the buttons flanking the
     * #hrms-att-range pill), and only last by the current title.
     * The dataset guard keeps the dark chevrons (already bound above,
     * with the same titles) from double-binding. */
    try {
      var bindMonthBtn = function (btn, delta) {
        if (btn && btn.tagName === 'BUTTON' && !btn.dataset.rvcMonthNav) {
          btn.dataset.rvcMonthNav = '1';
          btn.title = delta < 0 ? 'Previous month' : 'Next month';
          btn.addEventListener('click', function (e) {
            try { e.preventDefault(); } catch (_) {}
            wireAttendance(rvcShiftMonth(_attViewMonth, delta));
          });
        }
      };
      bindMonthBtn(document.getElementById('hrms-att-prev-month'), -1);
      bindMonthBtn(document.getElementById('hrms-att-next-month'), 1);
      var rangeEl = document.getElementById('hrms-att-range');
      if (rangeEl && rangeEl.parentElement) {
        bindMonthBtn(rangeEl.parentElement.previousElementSibling, -1);
        bindMonthBtn(rangeEl.parentElement.nextElementSibling, 1);
      }
      $$('button[title="Previous month"]').forEach(function (btn) { bindMonthBtn(btn, -1); });
      $$('button[title="Next month"]').forEach(function (btn) { bindMonthBtn(btn, 1); });
    } catch (_) {}
    return Promise.all([
      getEmployees().catch(function () { return []; }),
      apiList('attendance?month=' + encodeURIComponent(month)).catch(function () { return []; }),
      apiList('leaves').catch(function () { return []; }),
      /* Today-scoped cards (present-today, KPI cards, late/early
       * lists) always read the CURRENT month's rows, even when the
       * viewed month differs — flipping months must not zero them. */
      month === curM ? Promise.resolve(null) : apiList('attendance?month=' + encodeURIComponent(curM)).catch(function () { return []; })
    ]).then(function (parts) {
      /* Drop stale renders when two navigations race. */
      if (mySeq !== _attSeq) return;
      try {
        var emps = parts[0] || [], rows = Array.isArray(parts[1]) ? parts[1] : [];
        var leaves = Array.isArray(parts[2]) ? parts[2] : [];
        /* Current-month rows for the today-scoped cards (parts[3] is
         * null when the viewed month IS the current month). */
        var todayRowsAll = Array.isArray(parts[3]) ? parts[3] : rows;
        var byId = {};
        emps.forEach(function (e) { byId[String(e.id)] = e; });
        var table = firstTable();
        if (table && rows.length) {
          replaceTableRows(table, rows, {
            'employee|name': function (r) { var e = byId[String(r.employee_id)]; return e ? fullName(e) : String(r.employee_id || ''); },
            'date': function (r) { return r.date || ''; },
            'check[- ]?in|clock[- ]?in': function (r) { return r.clock_in || ''; },
            'check[- ]?out|clock[- ]?out': function (r) { return r.clock_out || ''; },
            /* RV-C: hours worked, computed live from clock-in/out
             * (the template's sample rows showed invented durations;
             * a row still in shift reads "In Shift"). */
            'hours': function (r) {
              var a = rvcMins(r.clock_in), b = rvcMins(r.clock_out);
              if (a == null) return '—';
              if (b == null) return 'In Shift';
              return rvcDurText(b - a);
            },
            /* RV-C: the light table's extra columns, all live. The
             * shift is the standard 09:00–18:00 workday the late
             * (09:00 + 15m grace) and early (18:00) rules are derived
             * from; overtime is clock-out past 18:00. The
             * authentication-node column has no source and stays '—'. */
            'department': function (r) { var e = byId[String(r.employee_id)]; return e ? (e.department || '') : ''; },
            'shift': function (r) { return '09:00 — 18:00'; },
            'overtime': function (r) {
              var b = rvcMins(r.clock_out);
              if (b == null || b <= 18 * 60) return '—';
              return '+' + rvcDurText(b - 18 * 60);
            },
            'status': function (r) { return r.status || ''; }
          }, function (row, r) {
            /* RV-C: carry the row's own data for the light table's
             * department/status filters. */
            try {
              row.dataset.empId = String(r.employee_id || '');
              row.dataset.attStatus = String(r.status || '');
              row.dataset.attClockIn = String(r.clock_in || '');
            } catch (_) {}
          });
        } else if (table) {
          // RV-07: no rows this month — say so, don't leave fiction.
          showTableEmpty(table, 'No attendance records for this month.');
        }
        /* RV-B (item a): attendance headline counts — live. Present
         * today counts this month's rows dated today with status
         * present/half (the dashboard's definition of present);
         * seats and the compliant rate are against the live
         * employee count. With no rows today the card reads 0. */
        var todayStr = todayISO();
        var presentToday = todayRowsAll.filter(function (r) { return r.date === todayStr && (r.status === 'present' || r.status === 'half'); }).length;
        var totalStaff = emps.length;
        setTextById('hrms-ontime-today', fmtNum(presentToday));
        setTextById('hrms-ontime-seats', '/ ' + fmtNum(totalStaff) + ' seats');
        setTextById('hrms-compliance-rate', totalStaff ? Math.round(presentToday / totalStaff * 100) + '% compliant rate' : '—');
        setShowing('hrms-showing-entries', rows.length);
        /* HB-014: page count derives from the actual entries. */
        _attTotal = rows.length;
        try { renderAttPagination(); } catch (_) {}
        /* RV-C: the five KPI cards (Present 252 / Absent 18 / On Leave
         * 12 / WFH 5 / Half Day 2 and their % badges) were fiction.
         * Counts come from today's rows + approved leaves covering
         * today; the % badge is each count's share of the live
         * headcount. Absent counts rows dated today with status
         * 'absent' — no endpoint ever writes that status, so the
         * live value is 0, not an inference. */
        var todayRows = todayRowsAll.filter(function (r) { return r.date === todayStr; });
        var countStatus = function (st) {
          return todayRows.filter(function (r) { return r.status === st; }).length;
        };
        var onLeaveToday = leaves.filter(function (l) {
          return String(l.status || '').toLowerCase() === 'approved' &&
            String(l.from_date || '') <= todayStr && String(l.to_date || '') >= todayStr;
        }).length;
        var pctOf = function (n) { return totalStaff ? Math.round(100 * n / totalStaff) + '%' : '—'; };
        setTextById('hrms-att-present', fmtNum(countStatus('present') + countStatus('half')));
        setTextById('hrms-att-present-pct', pctOf(countStatus('present') + countStatus('half')));
        setTextById('hrms-att-absent', fmtNum(countStatus('absent')));
        setTextById('hrms-att-absent-pct', pctOf(countStatus('absent')));
        setTextById('hrms-att-leave', fmtNum(onLeaveToday));
        setTextById('hrms-att-leave-pct', pctOf(onLeaveToday));
        setTextById('hrms-att-wfh', fmtNum(countStatus('wfh')));
        setTextById('hrms-att-wfh-pct', pctOf(countStatus('wfh')));
        setTextById('hrms-att-half', fmtNum(countStatus('half')));
        setTextById('hrms-att-half-pct', pctOf(countStatus('half')));
        setTextById('hrms-att-total', fmtNum(totalStaff) + ' Total');
        /* RV-C (item e): Late Arrivals + Early Departures — built
         * live from today's rows. Late = clock-in after 09:15 (the
         * template's own 15-minute grace); the badge shows the
         * lateness vs 09:00. Early = clock-out before 18:00. With
         * no rows today both cards say so honestly. */
        var lateList = document.getElementById('hrms-att-late-list');
        var earlyList = document.getElementById('hrms-att-early-list');
        var personRow = function (r, badgeText, badgeClass) {
          var e = byId[String(r.employee_id)];
          var name = e ? fullName(e) : String(r.employee_id || '');
          return '<div class="flex items-center justify-between p-space-xs rounded-lg hover:bg-surface-container transition-colors">' +
            '<div class="flex items-center gap-space-sm min-w-0">' +
            '<div class="w-9 h-9 rounded-full bg-surface-container-high flex items-center justify-center font-label-md text-on-surface font-semibold shrink-0">' + rvcEsc(initialsOf(name)) + '</div>' +
            '<div class="flex flex-col min-w-0"><span class="font-label-md text-label-md text-on-surface truncate">' + rvcEsc(name) + '</span>' +
            '<span class="font-data-mono text-[11px] text-outline">' + rvcEsc(e ? (e.emp_code || '') : '') + ' • ' + rvcEsc(rvcClock12(r.clock_in || r.clock_out)) + '</span></div></div>' +
            '<span class="px-2 py-0.5 rounded font-label-sm text-label-sm bg-surface-container ' + badgeClass + ' font-medium shrink-0">' + rvcEsc(badgeText) + '</span></div>';
        };
        try {
          if (lateList) {
            var late = todayRows.filter(function (r) { return r.clock_in && rvcLateMins(r.clock_in) > 0; })
              .sort(function (a, b) { return String(b.clock_in).localeCompare(String(a.clock_in)); });
            lateList.innerHTML = late.length
              ? late.map(function (r) { return personRow(r, rvcDurText(rvcLateMins(r.clock_in)) + ' late', 'text-error'); }).join('')
              : rvcNoData('No late arrivals today.');
          }
          if (earlyList) {
            var early = todayRows.filter(function (r) { return r.clock_out && rvcEarlyMins(r.clock_out) > 0; })
              .sort(function (a, b) { return String(a.clock_out).localeCompare(String(b.clock_out)); });
            earlyList.innerHTML = early.length
              ? early.map(function (r) { return personRow(r, rvcDurText(rvcEarlyMins(r.clock_out)) + ' early', 'text-secondary-fixed-dim'); }).join('')
              : rvcNoData('No early departures today.');
          }
        } catch (_) {}
        /* RV-C: Attendance Overview — the fictional daily bars (Apr
         * 2025) are replaced by the live month's status counts; the
         * subtitle names the live month. */
        try {
          var monthStart = month + '-01';
          var monthEnd = month + '-31';
          var monthPresent = rows.filter(function (r) { return r.status === 'present'; }).length;
          var monthHalf = rows.filter(function (r) { return r.status === 'half'; }).length;
          var monthWfh = rows.filter(function (r) { return r.status === 'wfh'; }).length;
          var monthAbsent = rows.filter(function (r) { return r.status === 'absent'; }).length;
          var monthLeave = leaves.filter(function (l) {
            return String(l.status || '').toLowerCase() === 'approved' &&
              String(l.to_date || '') >= monthStart && String(l.from_date || '') <= monthEnd;
          }).length;
          setTextById('hrms-att-overview-sub', rvcMonthLabel(month) + ' status counts');
          rvcRenderSummaryBars(document.getElementById('hrms-att-overview-chart'), [
            { label: 'Present', value: monthPresent, color: '#4edea3' },
            { label: 'Half Day', value: monthHalf, color: '#d0bcff' },
            { label: 'Work From Home', value: monthWfh, color: '#4d8eff' },
            { label: 'On Leave', value: monthLeave, color: '#adc6ff' },
            { label: 'Absent', value: monthAbsent, color: '#ffb4ab' }
          ], 'No attendance records for ' + rvcMonthLabel(month) + ' yet.');
        } catch (_) {}
        /* THEME-UNI §5 (attendance): the light page has no Calendar
         * View. Build the section (month label + grid with the ids the
         * render code below already targets) so the same calendar
         * renders in both themes. */
        try {
          if (!IS_MOBILE && !document.getElementById('hrms-att-cal-grid')) {
            var calSec = document.createElement('section');
            calSec.style.cssText = 'border-radius:12px;padding:16px;margin-top:16px;' +
              (IS_DARK ? 'background:#141d33;border:1px solid #2a3348;' : 'background:#fff;border:1px solid #e5e7eb;');
            var ch = document.createElement('h2');
            ch.textContent = 'Calendar View';
            ch.style.cssText = 'font-size:16px;font-weight:600;margin:0 0 8px;';
            var cm = document.createElement('div');
            cm.id = 'hrms-att-cal-month';
            cm.style.cssText = 'font-size:14px;font-weight:600;margin-bottom:8px;';
            var cg = document.createElement('div');
            cg.id = 'hrms-att-cal-grid';
            cg.className = 'grid grid-cols-7 gap-1 text-center font-data-mono text-[12px] my-auto';
            cg.style.cssText = 'display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:4px;text-align:center;font-size:12px;';
            calSec.appendChild(ch); calSec.appendChild(cm); calSec.appendChild(cg);
            var mnA = document.querySelector('main') || document.body;
            mnA.appendChild(calSec);
          }
        } catch (_) {}
        /* RV-C: Calendar View — the static April 2025 grid (day 22
         * highlighted) is rebuilt for the current month, with today
         * highlighted and days that have a row marked by status. */
        try {
          var dayStatus = {};
          rows.forEach(function (r) {
            try {
              var dn = parseInt(String(r.date || '').slice(8, 10), 10);
              if (!dn) return;
              var st = (r.clock_in && rvcLateMins(r.clock_in) > 0) ? 'late' : (r.status || 'present');
              if (!dayStatus[dn] || st === 'late') dayStatus[dn] = st;
            } catch (_) {}
          });
          setTextById('hrms-att-cal-month', rvcMonthLabel(month));
          rvcRenderCalendar(document.getElementById('hrms-att-cal-grid'), month, dayStatus);
        } catch (_) {}
        /* RV-C: Attendance by Department — the fictional 92/88/85/
         * 90/87% bars are rebuilt from live departments: monthly
         * rate = present rows this month ÷ (employees in the
         * department × elapsed days in the month). The fictional
         * "Org Target: 85.0%" / "All Units Compliant" footer is
         * replaced by the rate's definition. */
        try {
          /* Elapsed days in the VIEWED month: today for the current
           * month, all days for a past month (a past month's rate
           * used today's day-of-month, understating the denominator). */
          var todayDay = month === curM ? new Date().getDate() : rvcDaysInMonth(month);
          var deptRows = rvcByDept(emps).map(function (d) {
            var deptEmps = emps.filter(function (e) { return (e.department || 'Unassigned') === d.department; });
            var deptIds = {};
            deptEmps.forEach(function (e) { deptIds[String(e.id)] = true; });
            var present = rows.filter(function (r) {
              return deptIds[String(r.employee_id)] && (r.status === 'present' || r.status === 'half');
            }).length;
            var expected = deptEmps.length * todayDay;
            var rate = expected ? Math.round(100 * present / expected) : 0;
            return { label: d.department, value: rate, color: '#4d8eff' };
          });
          rvcRenderSummaryBars(document.getElementById('hrms-att-dept-bars'), deptRows,
            'No attendance records for ' + rvcMonthLabel(month) + ' yet.');
          var attFoot = document.getElementById('hrms-att-dept-foot');
          if (attFoot) attFoot.textContent = 'Monthly rate = present days ÷ (employees × elapsed days this month)';
        } catch (_) {}
        /* RV-C (light attendance): the same fiction in a different
         * layout — Late Arrivals 44 / 32 / 12, Early Departures 12 /
         * "8 authorized • 4 pending" / 42 mins, Unaccounted 16, the
         * 884/920 shift roster, the 480/310/260/198 department
         * headcounts, and the Oct 2024 date range. All wired live
         * here from the same sources as the dark page; the
         * department filter is rebuilt from the live roster and
         * both filters actually filter the table. */
        try {
          var lateRows = todayRows.filter(function (r) { return r.clock_in && rvcLateMins(r.clock_in) > 0; });
          var lateLe30 = lateRows.filter(function (r) { return rvcLateMins(r.clock_in) <= 30; }).length;
          var lateGt30 = lateRows.length - lateLe30;
          setTextById('hrms-att-late-count', fmtNum(lateRows.length));
          setTextById('hrms-att-late-le30', fmtNum(lateLe30));
          setTextById('hrms-att-late-gt30', fmtNum(lateGt30));
          var barA = document.getElementById('hrms-att-late-bar-a');
          var barB = document.getElementById('hrms-att-late-bar-b');
          if (barA) barA.style.width = (lateRows.length ? Math.round(100 * lateLe30 / lateRows.length) : 0) + '%';
          if (barB) barB.style.width = (lateRows.length ? Math.round(100 * lateGt30 / lateRows.length) : 0) + '%';
          var earlyRows = todayRows.filter(function (r) { return r.clock_out && rvcEarlyMins(r.clock_out) > 0; });
          setTextById('hrms-att-early-count', fmtNum(earlyRows.length));
          var avgShort = null;
          if (earlyRows.length) {
            var tot = 0;
            earlyRows.forEach(function (r) { tot += rvcEarlyMins(r.clock_out); });
            avgShort = Math.round(tot / earlyRows.length);
          }
          setTextById('hrms-att-early-avg', avgShort == null ? 'Avg. shortfall: —' : 'Avg. shortfall: ' + avgShort + ' mins');
          setTextById('hrms-att-absent-note', countStatus('absent') ? 'Requires HR follow-up' : 'No unaccounted absences today.');
          setTextById('hrms-att-shift-count', fmtNum(countStatus('present') + countStatus('half')) + ' / ' + fmtNum(totalStaff));
          setTextById('hrms-att-shift-pct', totalStaff ? Math.round(100 * (countStatus('present') + countStatus('half')) / totalStaff) + '% in station' : '—');
          setTextById('hrms-att-range', rvcMonthLabel(month));
          /* Department chart: one stacked row per live department —
           * Present / Late / Absent as shares of the month's
           * expected person-days. */
          var deptChart = document.getElementById('hrms-att-dept-chart');
          if (deptChart) {
            if (!emps.length) {
              deptChart.innerHTML = rvcNoData('No employees yet.');
            } else {
              var todayDay3 = month === curM ? new Date().getDate() : rvcDaysInMonth(month);
              var cHtml = '';
              rvcByDept(emps).forEach(function (d) {
                var dEmps = emps.filter(function (e) { return (e.department || 'Unassigned') === d.department; });
                var dIds = {};
                dEmps.forEach(function (e) { dIds[String(e.id)] = true; });
                var exp = dEmps.length * todayDay3;
                var pN = rows.filter(function (r) { return dIds[String(r.employee_id)] && (r.status === 'present' || r.status === 'half'); }).length;
                var lN = rows.filter(function (r) { return dIds[String(r.employee_id)] && r.clock_in && rvcLateMins(r.clock_in) > 0; }).length;
                var aN = rows.filter(function (r) { return dIds[String(r.employee_id)] && r.status === 'absent'; }).length;
                var pP = exp ? Math.round(100 * pN / exp * 10) / 10 : 0;
                var lP = exp ? Math.round(100 * lN / exp * 10) / 10 : 0;
                var aP = exp ? Math.round(100 * aN / exp * 10) / 10 : 0;
                cHtml += '<div><div class="flex items-center justify-between mb-1">' +
                  '<span class="font-label-md text-label-md text-on-surface font-medium">' + rvcEsc(d.department) + ' (' + fmtNum(dEmps.length) + ')</span>' +
                  '<span class="font-data-mono-md text-data-mono-md text-on-surface">' + pP + '% Present</span></div>' +
                  '<div class="w-full bg-surface-container h-3 rounded-full overflow-hidden flex">' +
                  '<div class="bg-primary h-full" style="width: ' + pP + '%;"></div>' +
                  '<div class="bg-secondary-container h-full" style="width: ' + lP + '%;"></div>' +
                  '<div class="bg-error h-full" style="width: ' + aP + '%;"></div></div></div>';
              });
              deptChart.innerHTML = cHtml;
            }
          }
          /* Department + status filters, using the row's own data
           * (dataset.attStatus / attClockIn, set in the rowHook). */
          try {
            var dFilter = document.getElementById('hrms-att-dept-filter');
            if (dFilter && !dFilter.dataset.rvcLive) {
              /* RV-C (re-scan): the old code APPENDED the live
               * departments to the template's fictional options
               * (Engineering / Sales & Marketing / Human Resources /
               * Finance & Legal on the dark template), so the fake
               * departments stayed selectable. Rebuild the list:
               * "All Departments" plus the live departments only. */
              dFilter.dataset.rvcLive = '1';
              dFilter.innerHTML = '';
              var d0 = document.createElement('option');
              d0.value = 'all'; d0.textContent = 'All Departments';
              dFilter.appendChild(d0);
              rvcByDept(emps).forEach(function (d) {
                var o = document.createElement('option');
                o.value = d.department; o.textContent = d.department;
                dFilter.appendChild(o);
              });
            }
            var sFilter = document.getElementById('hrms-att-status-filter');
            var applyAtt = function () {
              try {
                var dept = dFilter ? dFilter.value : 'all';
                var stat = sFilter ? sFilter.value : 'all';
                var table = firstTable();
                if (!table) return;
                $$('tbody tr', table).forEach(function (row) {
                  var e = byId[row.dataset.empId || ''];
                  var ok = true;
                  if (dept && dept !== 'all' && e && e.department !== dept) ok = false;
                  if (stat && stat !== 'all') {
                    var st = row.dataset.attStatus || '';
                    var ci = row.dataset.attClockIn || '';
                    if (stat === 'present') { if (!(st === 'present' || st === 'half')) ok = false; }
                    else if (stat === 'late') { if (!ci || rvcLateMins(ci) <= 0) ok = false; }
                    else if (stat === 'half') { if (st !== 'half') ok = false; }
                    else if (stat === 'absent') { if (st !== 'absent') ok = false; }
                  }
                  row.style.display = ok ? '' : 'none';
                });
              } catch (_) {}
            };
            if (dFilter && !dFilter.dataset.rvcLive2) { dFilter.dataset.rvcLive2 = '1'; dFilter.addEventListener('change', applyAtt); }
            if (sFilter && !sFilter.dataset.rvcLive2) { sFilter.dataset.rvcLive2 = '1'; sFilter.addEventListener('change', applyAtt); }
          } catch (_) {}
        } catch (_) {}
      } catch (_) {}
      try {
        findButtonsContaining('Mark Daily Attendance').forEach(function (btn) {
          if (btn.dataset.rvcLive) return;
          btn.dataset.rvcLive = '1';
          btn.addEventListener('click', function (e) {
            try {
              e.preventDefault();
              /* HB-013: one click = one clock POST. The old handler
               * double-fired — the clock POST's own failure fell
               * through to the .catch() fallback, which fired a SECOND
               * identical clock POST. The fallback now runs only when
               * the pre-check fetch fails; a clock failure surfaces
               * the server's own reason (e.g. "No employee record
               * linked to this login") instead of the generic toast.
               * The busy flag also stops a rapid double-click. */
              if (btn.dataset.rvcBusy) return;
              btn.dataset.rvcBusy = '1';
              var done = function () { try { delete btn.dataset.rvcBusy; } catch (_) {} };
              var clockOnce = function (action) {
                return api('attendance/clock', { method: 'POST', body: { action: action } }).then(function () {
                  done();
                  toast(action === 'in' ? 'Checked in.' : 'Checked out.');
                }).catch(function (err) {
                  done();
                  toast((err && err.message) || 'Could not record attendance. Please try again.');
                });
              };
              Promise.all([
                /* Always the CURRENT month: today's clock-in lives
                 * there, not in the viewed month. */
                apiList('attendance?month=' + encodeURIComponent(curM)),
                getMe().catch(function () { return {}; })
              ]).then(function (pair) {
                var rows2 = pair[0], me2 = pair[1] || {};
                var today = todayISO();
                var linked2 = linkedEmployeeId(me2);
                var mine = (Array.isArray(rows2) ? rows2 : []).filter(function (r) {
                  return r.date === today && (!linked2 || String(r.employee_id) === String(linked2));
                });
                var hasIn = mine.some(function (r) { return r.clock_in; });
                var hasOut = mine.some(function (r) { return r.clock_out; });
                var action = !hasIn ? 'in' : (!hasOut ? 'out' : 'in');
                clockOnce(action);
              }).catch(function () {
                clockOnce('in');
              });
            } catch (_) { try { delete btn.dataset.rvcBusy; } catch (_) {} }
          });
        });
      } catch (_) {}
      try {
        findButtonsExact('Authorize Correction').forEach(function (btn) {
          if (!IS_HR_ADMIN) { btn.style.display = 'none'; return; }
          if (btn.dataset.rvcLive) return;
          btn.dataset.rvcLive = '1';
          btn.addEventListener('click', function (e) {
            try {
              e.preventDefault();
              var container = formContainerOf(btn);
              var target = fieldValue(fieldNearLabel(/target personnel/i, container));
              var emp = employeeByName(target) || empsCacheLookup(target);
              var payload = {
                employee_id: emp ? emp.id : undefined,
                clock_in: fieldValue(fieldNearLabel(/adjusted check-in|check-in/i, container)),
                clock_out: fieldValue(fieldNearLabel(/adjusted check-out|check-out/i, container)),
                reason: fieldValue(fieldNearLabel(/reason/i, container))
              };
              if (!payload.employee_id) { toast('Could not match the target employee. Please check the name.'); return; }
              api('attendance/manual', { method: 'POST', body: payload }).then(function () {
                toast('Manual attendance entry saved.'); window.location.reload();
              }).catch(function () { toast('Could not save the manual entry. Please try again.'); });
            } catch (_) {}
          });
        });
      } catch (_) {}
        /* RV-C (mobile attendance): the phone page carries the same
         * fiction in a list layout — the check-ins feed, the Time
         * Exceptions items and the action badge. Rebuild the feed
         * live from the roster + today's rows (the same sources as
         * the desktop lists); the KPI ids and hrms-att-dept-bars
         * are already filled by the desktop blocks above. The
         * item's spans are addressed by position (name, sub, pill),
         * never by matching the shared '—' placeholder text. */
        try {
          var attList = document.getElementById('attendanceList');
          if (attList) {
            var tmplAtt = attList.children[0] || null;
            if (tmplAtt) {
              var rowByEmp = {};
              todayRows.forEach(function (r) { if (!rowByEmp[String(r.employee_id)]) rowByEmp[String(r.employee_id)] = r; });
              var onLeaveIds = {};
              leaves.forEach(function (l) {
                if (String(l.status || '').toLowerCase() === 'approved' &&
                  String(l.from_date || '') <= todayStr && String(l.to_date || '') >= todayStr) {
                  onLeaveIds[String(l.employee_id)] = true;
                }
              });
              var attOrder = emps.slice().sort(function (a, b) {
                var ra = rowByEmp[String(a.id)], rb = rowByEmp[String(b.id)];
                var ka = ra ? 0 : 1, kb = rb ? 0 : 1;
                if (ka !== kb) return ka - kb;
                var ta = ra ? String(ra.clock_in || '') : '', tb = rb ? String(rb.clock_in || '') : '';
                if (ta !== tb) return tb.localeCompare(ta);
                return fullName(a).localeCompare(fullName(b));
              });
              attList.innerHTML = '';
              if (!attOrder.length) {
                attList.innerHTML = rvcNoData('No employees yet.');
              } else {
                attOrder.forEach(function (e) {
                  var card = tmplAtt.cloneNode(true);
                  var sp = Array.prototype.filter.call(card.querySelectorAll('span'), function (el) {
                    return (el.className || '').indexOf('material-symbols') === -1;
                  });
                  var r = rowByEmp[String(e.id)];
                  var onLv = !!onLeaveIds[String(e.id)];
                  var stLabel = onLv ? 'On Leave' : (r ? ({ present: 'Present', half: 'Half Day', wfh: 'WFH', absent: 'Absent' }[String(r.status)] || String(r.status || '—')) : '—');
                  var subTxt = (r && r.clock_in) ? 'Check-in: ' + rvcClock12(r.clock_in) : (onLv ? 'On leave today' : 'Not checked in');
                  if (sp[0]) sp[0].textContent = fullName(e);
                  if (sp[1]) sp[1].textContent = subTxt;
                  if (sp.length > 2) sp[sp.length - 1].textContent = stLabel;
                  var img = card.querySelector('img');
                  if (img && img.parentElement) {
                    var av = img.parentElement;
                    av.innerHTML = '';
                    av.style.display = 'flex';
                    av.style.alignItems = 'center';
                    av.style.justifyContent = 'center';
                    var ini = document.createElement('span');
                    ini.textContent = initialsOf(fullName(e));
                    ini.style.fontWeight = '600';
                    av.appendChild(ini);
                  }
                  attList.appendChild(card);
                });
              }
            }
          }
          /* Time Exceptions (mobile): first late / first early arrival,
           * with the theme's own sub-line wording kept as a prefix. */
          var lateRowsM = todayRows.filter(function (r) { return r.clock_in && rvcLateMins(r.clock_in) > 0; })
            .sort(function (a, b) { return String(b.clock_in).localeCompare(String(a.clock_in)); });
          var earlyRowsM = todayRows.filter(function (r) { return r.clock_out && rvcEarlyMins(r.clock_out) > 0; })
            .sort(function (a, b) { return String(a.clock_out).localeCompare(String(b.clock_out)); });
          var fillExc = function (id, row, timeField, emptyName) {
            var item = document.getElementById(id);
            if (!item) return;
            var sp = Array.prototype.filter.call(item.querySelectorAll('span'), function (el) {
              return (el.className || '').indexOf('material-symbols') === -1;
            });
            var nameEl = sp[0], subEl = sp[1], badgeEl = sp[sp.length - 1];
            if (!row) {
              if (nameEl) nameEl.textContent = emptyName;
              if (subEl) subEl.textContent = '—';
              if (badgeEl) badgeEl.textContent = '—';
              return;
            }
            var e = byId[String(row.employee_id)];
            if (nameEl) nameEl.textContent = e ? fullName(e) : String(row.employee_id || '');
            if (subEl) {
              var prefix = txt(subEl).replace(/[0-9]{1,2}:[0-9]{2} [AP]M/g, '').replace(/—/g, '').trim();
              subEl.textContent = (prefix ? prefix + ' ' : '') + rvcClock12(row[timeField]);
            }
            if (badgeEl) {
              var mins = timeField === 'clock_in' ? rvcLateMins(row.clock_in) : rvcEarlyMins(row.clock_out);
              badgeEl.textContent = rvcDurText(mins) + (timeField === 'clock_in' ? ' late' : ' early');
            }
          };
          fillExc('hrms-att-m-late', lateRowsM[0] || null, 'clock_in', 'No late arrivals today.');
          fillExc('hrms-att-m-early', earlyRowsM[0] || null, 'clock_out', 'No early departures today.');
          var excBadge = document.getElementById('hrms-att-m-exc-count');
          if (excBadge) {
            var suf = txt(excBadge).replace(/^\d+/, '');
            excBadge.textContent = (lateRowsM.length + earlyRowsM.length) + suf;
          }
        } catch (_) {}
    }).catch(function () { warn('attendance'); });
  }


  /* R2-2: direct leave-balance rewrite.
   * applyLeaveBalances() scans LEAF elements for the type label, but
   * the balance cards' labels are not leaves: dark labels carry the
   * coloured-dot child span ("Annual Leave" is direct TEXT of a span
   * that also holds the dot), and light numbers are split across two
   * leaves ("14" + "/ 24 Days Left"). Worse, the walk-up from the
   * Leave Policy rows (whose labels ARE leaves) reached the shared
   * grid ancestor and rewrote the FIRST balance number it found —
   * the Annual card ended up showing another type's balance.
   * This rewrite matches cards by their DIRECT text (text nodes only,
   * element children ignored), then rewrites the value inside the
   * same card: dark "N of M days", light "N" + "/ M Days Left",
   * progress-bar widths, and the planned/used sub-lines (from the
   * live leaves list). Cards with no backing entitlement
   * (Maternity / Unpaid / Remote) are hidden. A row only counts as
   * a balance card when its container holds a value leaf — the
   * Leave Policy rows ("20 days per year") never qualify. */
  /* Replace matches inside an element's DIRECT text nodes only
   * (leaves a child icon/dot span untouched). Returns count replaced. */
  function rvcSetDirectText(el, re, repl) {
    var n = 0;
    try {
      var kids = el.childNodes || [];
      for (var i = 0; i < kids.length; i++) {
        var t = kids[i];
        if (t && t.nodeType === 3 && t.nodeValue && re.test(t.nodeValue)) {
          t.nodeValue = t.nodeValue.replace(re, repl);
          n++;
        }
      }
    } catch (_) {}
    return n;
  }
  function rvcHasDirectText(el, re) {
    try {
      var kids = el.childNodes || [];
      for (var i = 0; i < kids.length; i++) {
        var t = kids[i];
        if (t && t.nodeType === 3 && t.nodeValue && re.test(t.nodeValue)) return true;
      }
    } catch (_) {}
    return false;
  }
  function rvcDirectText(el) {
    var t = '';
    try {
      Array.prototype.forEach.call(el.childNodes || [], function (n) {
        if (n.nodeType === 3) t += n.textContent;
      });
    } catch (_) {}
    return t.replace(/\s+/g, ' ').trim();
  }
  function rvcApplyLeaveBalancesDirect(balByType, leaves) {
    try {
      var used = { CL: 0, SL: 0, EL: 0 }, pend = { CL: 0, SL: 0, EL: 0 };
      var yr = String(new Date().getFullYear());
      (leaves || []).forEach(function (l) {
        if (String(l.from_date || '').slice(0, 4) !== yr) return;
        var k = l.leave_type;
        if (used[k] == null) return;
        if (String(l.status || '').toLowerCase() === 'approved') used[k] += Number(l.days || 0);
        if (String(l.status || '').toLowerCase() === 'pending') pend[k] += Number(l.days || 0);
      });
      var typeOf = function (t) {
        if (/maternity|unpaid|remote/i.test(t)) return null;
        if (/annual|earned/i.test(t)) return 'EL';
        if (/sick/i.test(t)) return 'SL';
        if (/casual|personal/i.test(t)) return 'CL';
        return undefined;
      };
      $$('*').forEach(function (el) {
        try {
          /* Never touch <option> labels (the request form's Leave Type
           * select is already rebuilt live from the balances). */
          if (el.tagName === 'OPTION' || (el.closest && el.closest('select'))) return;
          var dt = rvcDirectText(el);
          if (!dt) return;
          if (!/^(paid\s+)?(annual|earned|sick|casual|personal|maternity|unpaid|remote)\b/i.test(dt)) return;
          var type = typeOf(dt);
          if (type === undefined) return;
          /* Find the card: walk up until an ancestor holds a value. */
          var card = null, valLeaf = null, splitNum = null, splitDen = null, ofSplit = null;
          var node = el;
          /* Never climb into a shared ancestor: accept an ancestor only
           * if it holds no type label of a DIFFERENT type (a balance card
           * holds one type; a policy panel/grid holds several). */
          for (var d = 0; d < 3 && node; d++) {
            node = node.parentElement;
            if (!node) break;
            var other = false;
            $$('*', node).forEach(function (c) {
              if (c === el) return;
              var ct2 = rvcDirectText(c);
              if (ct2 && /^(paid\s+)?(annual|earned|sick|casual|personal|maternity|unpaid|remote)\b/i.test(ct2)) {
                var t2 = typeOf(ct2);
                if (t2 !== undefined && t2 !== type) other = true;
              }
            });
            if (other) { node = null; break; }
            var cands = $$('*', node).filter(function (c) { return c.children.length === 0; });
            var ofD = null, slash = null, bare = null, den = null;
            cands.forEach(function (c) {
              var ct = txt(c).trim();
              if (!ofD && /^\d+\s*of\s*\d+\s*days?$/i.test(ct)) ofD = c;
              if (!slash && /^\d+\s*\/\s*\d+/.test(ct)) slash = c;
              if (!bare && /^\d+$/.test(ct)) bare = c;
              if (!den && /^\/\s*\d+/.test(ct)) den = c;
            });
            /* Mobile split values: the number is a direct text node
             * ("12 " + child "/ 20 days") — scan direct text too. */
            if (!bare) {
              $$('*', node).forEach(function (c) {
                if (!bare && rvcHasDirectText(c, /^\s*\d+\s*$/)) bare = c;
              });
            }
            if (!den) {
              $$('*', node).forEach(function (c) {
                if (!den && rvcHasDirectText(c, /^\s*\/\s*\d+/)) den = c;
              });
            }
            /* Light-mobile split form: number as direct text ("12 ")
             * plus a child span "of 20 days" — not a single leaf. */
            if (!ofSplit) {
              $$('*', node).forEach(function (c) {
                if (ofSplit) return;
                if (!rvcHasDirectText(c, /^\s*\d+\s*$/)) return;
                Array.prototype.forEach.call(c.children || [], function (ch) {
                  var cht = txt(ch).trim();
                  if (/^of\s+\d+\s*days?$/i.test(cht)) ofSplit = { numEl: c, ofEl: ch };
                });
              });
            }
            if (ofD || slash || (bare && den) || ofSplit) { card = node; valLeaf = ofD || slash; splitNum = bare; splitDen = den; break; }
          }
          if (!card) return; // e.g. a Leave Policy row — not a card.
          (function () {
            var wp = card.parentElement;
            if (!wp) return;
            var ow = false;
            $$('*', wp).forEach(function (c) {
              if (c === el) return;
              var ctw = rvcDirectText(c);
              if (ctw && /^(paid\s+)?(annual|earned|sick|casual|personal|maternity|unpaid|remote)\b/i.test(ctw)) {
                var tw = typeOf(ctw);
                if (tw !== undefined && tw !== type) ow = true;
              }
            });
            if (!ow) card = wp;
          })();
          if (type === null) {
            /* Hide the whole item, not just the label row: climb while
             * the parent holds no other type label (mobile item wrapper
             * holds row + progress bar; desktop card's parent is the
             * multi-type grid, so the climb stops at the card). */
            var hideEl = card;
            for (var u = 0; u < 2; u++) {
              var up = hideEl.parentElement;
              if (!up) break;
              var otherUp = false;
              $$('*', up).forEach(function (c) {
                if (c === el) return;
                var ct3 = rvcDirectText(c);
                if (ct3 && /^(paid\s+)?(annual|earned|sick|casual|personal|maternity|unpaid|remote)\b/i.test(ct3)) {
                  var t3 = typeOf(ct3);
                  if (t3 !== undefined && t3 !== type) otherUp = true;
                }
              });
              if (otherUp) break;
              hideEl = up;
            }
            hideEl.style.display = 'none';
            return;
          }
          var bal = (balByType && balByType[type]) || { balance: 0, entitlement: 0 };
          var b = Number(bal.balance || 0), e = Number(bal.entitlement || 0);
          if (valLeaf) {
            var vt = txt(valLeaf).trim();
            if (/^\d+\s*of\s*\d+\s*days?$/i.test(vt)) valLeaf.textContent = b + ' of ' + e + ' days';
            else if (/^\d+\s*\/\s*\d+/.test(vt)) valLeaf.textContent = vt.replace(/^\d+\s*\/\s*\d+/, b + ' / ' + e);
          }
          if (splitNum && splitDen && !valLeaf) {
            if (splitNum.children.length === 0) splitNum.textContent = String(b);
            else rvcSetDirectText(splitNum, /^\s*\d+/, String(b));
            if (splitDen.children.length === 0) splitDen.textContent = splitDen.textContent.replace(/^\/\s*\d+/, '/ ' + e);
            else rvcSetDirectText(splitDen, /^\/\s*\d+/, '/ ' + e);
          }
          if (ofSplit) {
            rvcSetDirectText(ofSplit.numEl, /^\s*\d+/, String(b));
            ofSplit.ofEl.textContent = 'of ' + e + ' days';
          }
          /* Progress bars: available/planned/taken by title on light,
           * single bar on dark. */
          try {
            var bars = card.querySelectorAll ? card.querySelectorAll('div[style*="width:"]') : [];
            Array.prototype.forEach.call(bars, function (bar) {
              var ttl = (bar.getAttribute('title') || '').toLowerCase();
              var pct = 0;
              if (/planned/.test(ttl)) pct = e ? 100 * (pend[type] || 0) / e : 0;
              else if (/taken|used/.test(ttl)) pct = e ? 100 * (used[type] || 0) / e : 0;
              else if (/available/.test(ttl) || !ttl) pct = e ? 100 * b / e : 0;
              else return;
              bar.style.width = pct.toFixed(1) + '%';
            });
          } catch (_) {}
          /* Planned/used sub-lines, from the live leaves list. */
          try {
            $$('*', card).forEach(function (c) {
              if (c.children.length === 0) {
                var ct = txt(c).trim();
                if (/^\d+\s+planned$/i.test(ct)) c.textContent = (pend[type] || 0) + ' planned';
                else if (/^\d+\s+used$/i.test(ct)) c.textContent = (used[type] || 0) + ' used';
                else if (/^\d+\s+days?\s+claimed/i.test(ct)) c.textContent = ct.replace(/^\d+/, String(used[type] || 0));
                else if (/^\d+\s+days?\s+logged/i.test(ct)) c.textContent = ct.replace(/^\d+/, String(used[type] || 0));
                else if (/^\d+\s+WFH used/i.test(ct)) c.textContent = ct.replace(/^\d+/, String(used[type] || 0));
              } else {
                /* Light sub-lines sit in a span with a dot child
                 * ("4 planned") — the number lives in a direct text
                 * node; rewrite only that node, keep the dot. */
                if (rvcHasDirectText(c, /^\s*\d+\s+planned\s*$/i)) rvcSetDirectText(c, /^\s*\d+/, String(pend[type] || 0));
                else if (rvcHasDirectText(c, /^\s*\d+\s+used\s*$/i)) rvcSetDirectText(c, /^\s*\d+/, String(used[type] || 0));
                else if (rvcHasDirectText(c, /^\s*\d+\s+days?\s+claimed/i)) rvcSetDirectText(c, /^\s*\d+/, String(used[type] || 0));
                else if (rvcHasDirectText(c, /^\s*\d+\s+days?\s+logged/i)) rvcSetDirectText(c, /^\s*\d+/, String(used[type] || 0));
                else if (rvcHasDirectText(c, /^\s*\d+\s+WFH used/i)) rvcSetDirectText(c, /^\s*\d+/, String(used[type] || 0));
              }
            });
          } catch (_) {}
        } catch (_) {}
      });
    } catch (_) {}
  }

  function wireLeave() {
    return Promise.all([
      getEmployees().catch(function () { return []; }),
      apiList('leaves').catch(function () { return []; }),
      apiList('leaves/balances').catch(function () { return null; }),
      /* THEME-UNI E5: /leaves/balances is per-employee and empty for
       * unlinked seats ({}), so the cards never updated. /settings
       * carries the real entitlement (CL 12 / SL 12 / EL 15) — fetch
       * it too and compute the aggregate balances below. */
      api('settings').catch(function () { return null; })
    ]).then(function (parts) {
      try {
        var emps = parts[0] || [], leaves = Array.isArray(parts[1]) ? parts[1] : [], balances = parts[2];
        var settings = parts[3] || null;
        var byId = {};
        emps.forEach(function (e) { byId[String(e.id)] = e; });
        var table = firstTable();
        if (table && !leaves.length) {
          // RV-08: no leaves on file — say so, don't leave fiction.
          showTableEmpty(table, 'No leave requests yet.');
        /* RV-C (re-scan): the dark month selector listed "Apr /
         * May / Jun 2025" and the light team-calendar header read
         * "November 2024 · Team Schedule" — stale months. The
         * selector now lists the months that have leave data plus
         * the current month; the calendar header shows the live
         * month. (The selector has no change handler — the table
         * always shows all leaves — a known limitation.) */
        try {
          var curM = todayISO().slice(0, 7);
          var lSel = document.getElementById('hrms-leave-month-select');
          if (lSel) {
            lSel.innerHTML = '';
            var seenL = {};
            leaves.forEach(function (l) {
              var m = String(l.from_date || '').slice(0, 7);
              if (/^\d{4}-\d{2}$/.test(m)) seenL[m] = 1;
            });
            seenL[curM] = 1;
            Object.keys(seenL).sort().reverse().forEach(function (m) {
              var o = document.createElement('option');
              o.value = m;
              o.textContent = rvcMonthLabel(m);
              if (m === curM) o.selected = true;
              lSel.appendChild(o);
            });
          }
          setTextById('hrms-leave-cal-month', rvcMonthLabel(curM) + ' · Team Schedule');
        } catch (_) {}
        }
        /* THEME-UNI E6: the month label above only ran when the table
         * was empty. Always show the live month (also fixes the dark
         * calendar title, which now carries the same id). */
        try { setTextById('hrms-leave-cal-month', rvcMonthLabel(curM) + ' · Team Schedule'); } catch (_) {}
        if (table && leaves.length) {
          replaceTableRows(table, leaves, {
            'employee|name': function (l) { var e = byId[String(l.employee_id)]; return e ? fullName(e) : String(l.employee_id || ''); },
            'leave|category|type': function (l) { return l.leave_type || ''; },
            'date|duration': function (l) { return (l.from_date || '') + ' to ' + (l.to_date || '') + (l.days != null ? ' (' + l.days + ' days)' : ''); },
            'status': function (l) { return l.status || ''; }
          }, function (row, l) {
            row.dataset.leaveId = l.id;
            var canDecide = IS_HR_ADMIN || IS_MANAGER;
            $$('button,a', row).forEach(function (b) {
              var t = txt(b);
              if (t === 'Approve' || t === 'Reject') {
                if (!canDecide) { b.style.display = 'none'; return; }
                /* RV-B (flag #2): strip the template's fake inline
                 * handler first (mirrors the dashboard handler), and
                 * send the API-required values — the old short forms
                 * 400d, and the old toast had a typo in "rejected". */
                b.removeAttribute('onclick');
                var dec = (t === 'Approve' ? 'approved' : 'rejected');
                b.addEventListener('click', function (e) {
                  e.preventDefault(); e.stopPropagation();
                  api('leaves/' + encodeURIComponent(l.id) + '/decision', {
                    method: 'POST', body: { decision: dec }
                  }).then(function () { toast('Leave ' + dec + '.'); window.location.reload(); })
                    .catch(function () { toast('Could not record the decision. Please try again.'); });
                });
              }
            });
          });
        }
        if (balances && typeof balances === 'object' && !Array.isArray(balances)) applyLeaveBalances(balances);
        /* THEME-UNI E4/E5: live leave KPIs, balances and counts.
         * The dark KPI cards (48/12/32/4) and filter chips, the light
         * "7 Pending / 3 Urgent Overlaps / Showing 4 of 7" badges and
         * both themes' balance cards were static template text.
         * Balances use the Reports computation: entitlement from
         * /settings (CL 12 / SL 12 / EL 15) minus APPROVED leave days
         * this year, summed across the roster. Cards with no backing
         * entitlement (Maternity / Unpaid / Remote) are hidden, not
         * left showing invented numbers. */
        try {
          var counts = { all: leaves.length, pending: 0, approved: 0, rejected: 0 };
          leaves.forEach(function (l) {
            var k = String(l.status || '').toLowerCase();
            if (counts[k] != null) counts[k]++;
          });
          var balEmpty = !balances || typeof balances !== 'object' || Object.keys(balances).length === 0;
          if (balEmpty) {
            var ent = (settings && settings.leave_entitlement) || { CL: 12, SL: 12, EL: 15 };
            var yr = String(new Date().getFullYear());
            var used = { CL: 0, SL: 0, EL: 0 };
            leaves.forEach(function (l) {
              if (String(l.status || '').toLowerCase() !== 'approved') return;
              if (String(l.from_date || '').slice(0, 4) !== yr) return;
              if (used[l.leave_type] != null) used[l.leave_type] += Number(l.days || 0);
            });
            var agg = {};
            ['CL', 'SL', 'EL'].forEach(function (k) {
              agg[k] = { entitlement: ent[k], used: used[k], balance: (ent[k] || 0) - used[k] };
            });
            applyLeaveBalances(agg);
          }
          /* R2-2: direct card rewrite (see above) — the leaf scan
           * cannot see these cards, so do it by direct text. Runs
           * whether balances came from the API or the aggregate. */
          try {
            var directBal = {};
            if (balances && typeof balances === 'object' && !Array.isArray(balances) && Object.keys(balances).length) directBal = balances;
            else if (typeof agg !== 'undefined' && agg) directBal = agg;
            if (directBal && Object.keys(directBal).length) rvcApplyLeaveBalancesDirect(directBal, leaves);
          } catch (_) {}
          /* KPI cards: find the card by its label, set its big number,
           * and clear the invented "vs last month" trend line. */
          var kpiMap = { 'TOTAL LEAVE REQUESTS': counts.all, 'TOTAL REQUESTS': counts.all, 'PENDING APPROVAL': counts.pending, 'PENDING': counts.pending, 'APPROVED': counts.approved, 'REJECTED': counts.rejected };
          $$('*').forEach(function (el) {
            try {
              if (el.children.length > 0) return;
              var t = txt(el).trim().toUpperCase();
              if (kpiMap[t] == null) return;
              var card = el;
              for (var d = 0; d < 5 && card; d++) {
                card = card.parentElement;
                if (!card) break;
                var big = $$('*', card).filter(function (c) {
                  return c.children.length === 0 && /^\d+$/.test(txt(c).trim()) &&
                    (String(c.className || '').indexOf('font-display-lg') !== -1 || String(c.className || '').indexOf('text-display') !== -1 ||
                     String(c.className || '').indexOf('font-headline-lg') !== -1 || String(c.className || '').indexOf('text-headline') !== -1 ||
                     String(c.className || '').indexOf('font-data-mono') !== -1 || String(c.className || '').indexOf('text-data-mono') !== -1);
                });
                if (big.length) {
                  big[0].textContent = String(kpiMap[t]);
                  /* R7: the trend lives in a sibling header row on mobile,
                   * not in the big-number container — clear over the KPI
                   * card root (highest ancestor without another KPI label). */
                  var kpiRoot = card;
                  for (var u = 0; u < 3; u++) {
                    var kup = kpiRoot.parentElement;
                    if (!kup) break;
                    var otherKpi = false;
                    $$('*', kup).forEach(function (c) {
                      if (c === el) return;
                      var t2 = txt(c).trim().toUpperCase();
                      if (c.children.length === 0 && kpiMap[t2] != null) otherKpi = true;
                    });
                    if (otherKpi) break;
                    kpiRoot = kup;
                  }
                  $$('*', kpiRoot).forEach(function (c) {
                    /* R2-3: the trend is a bare "%" leaf ("12%") with
                     * no "vs last month" text — clear both. */
                    if (c.children.length === 0 && (/vs last month/i.test(txt(c)) || /^\d+%$/.test(txt(c).trim()))) c.textContent = '';
                    /* The % sits in a text node of a span that also holds the
                     * arrow icon, so clear it directly. */
                    else if (c.children.length > 0) rvcSetDirectText(c, /^\s*\d+%\s*$/, ' ');
                  });
                  return;
                }
              }
            } catch (_) {}
          });
          /* Desktop filter chips "All (48) / Pending (12) ..." — live
           * counts, and they filter the table rows by status. */
          $$('button').forEach(function (c) {
            try {
              var m = /^(All|Pending|Approved|Rejected) \(\d+\)$/.exec(txt(c).trim());
              if (!m) return;
              var key = m[1].toLowerCase();
              c.textContent = m[1] + ' (' + counts[key] + ')';
              if (!c.dataset.uniFilter) {
                c.dataset.uniFilter = '1';
                c.addEventListener('click', function () {
                  try {
                    var tbl = firstTable();
                    if (!tbl) return;
                    Array.prototype.forEach.call(tbl.querySelectorAll('tbody tr'), function (row) {
                      var st = txt(row).toLowerCase();
                      var want = key === 'all' ? '' : key;
                      row.style.display = (!want || st.indexOf(want) !== -1) ? '' : 'none';
                    });
                  } catch (_) {}
                });
              }
            } catch (_) {}
          });
          /* Light page badges: "7 Pending", "3 Urgent Overlaps",
           * "Showing 4 of 7 pending requests". */
          $$('*').forEach(function (el) {
            try {
              if (el.children.length > 0) return;
              var t = txt(el).trim();
              if (/^\d+ Pending$/.test(t)) { el.textContent = counts.pending + ' Pending'; return; }
              if (/^\d+ Urgent Overlaps$/.test(t)) { if (!counts.pending) el.style.display = 'none'; return; }
              if (/^Showing \d+ of \d+ pending requests$/.test(t)) {
                el.textContent = 'Showing ' + counts.pending + ' of ' + counts.all + ' pending requests';
                return;
              }
            } catch (_) {}
          });
          /* R2-2: unbacked cards are hidden by the direct rewrite
           * above (type null) — the old leaf-based hide never fired. */
        } catch (_) {}
        /* RV-C: the request form's Covering Colleague select listed
         * fictional people (Marcus Vance / Devante Cole / Nina
         * Patel). The template now ships a single "—" option; it is
         * populated here from the live roster. */
        try {
          var coverSel = fieldNearLabel(/covering colleague/i);
          if (coverSel && coverSel.tagName === 'SELECT' && !coverSel.dataset.rvcLive) {
            coverSel.dataset.rvcLive = '1';
            coverSel.innerHTML = '';
            var c0 = document.createElement('option');
            c0.textContent = '—';
            coverSel.appendChild(c0);
            emps.forEach(function (e) {
              var o = document.createElement('option');
              o.textContent = fullName(e) + (e.designation ? ' (' + e.designation + ')' : '');
              coverSel.appendChild(o);
            });
          }
        } catch (_) {}
      } catch (_) {}
      /* RV-C (re-scan): the dark "Upcoming Leaves" panel had no
       * wire code at all (three fictional people, stale Apr 2025
       * dates). It now lists the approved leaves whose window has
       * not ended yet, or the honest empty state. */
      try {
        var upEl = document.getElementById('hrms-leave-upcoming');
        if (upEl) {
          var today = todayISO();
          var upcoming = leaves.filter(function (l) {
            return String(l.status || '').toLowerCase() === 'approved' && String(l.to_date || '') >= today;
          }).sort(function (a, b) { return String(a.from_date || '').localeCompare(String(b.from_date || '')); });
          if (!upcoming.length) {
            upEl.innerHTML = rvcNoData('No upcoming leaves.');
          } else {
            var uHtml = '';
            upcoming.forEach(function (l) {
              var e = byId[String(l.employee_id)];
              var nm = e ? fullName(e) : String(l.employee_id || '');
              uHtml += '<div class="flex items-center justify-between p-space-sm rounded-lg bg-surface-container-low">' +
                '<div class="flex items-center gap-space-sm min-w-0">' +
                '<div class="w-9 h-9 rounded-full bg-surface-container-high flex items-center justify-center font-label-md text-on-surface shrink-0">' +
                rvcEsc(initialsOf(nm)) + '</div>' +
                '<div class="flex flex-col min-w-0"><span class="font-label-md text-label-md text-on-surface truncate">' +
                rvcEsc(nm) + '</span><span class="font-body-sm text-body-sm text-on-surface-variant truncate">' +
                rvcEsc(l.leave_type || '') + ' • ' + rvcEsc(l.from_date || '') + ' – ' + rvcEsc(l.to_date || '') +
                '</span></div></div>' +
                '<span class="font-label-sm text-label-sm text-tertiary shrink-0">Approved</span></div>';
            });
            upEl.innerHTML = uHtml;
          }
        }
      } catch (_) {}
      /* RV-C (re-scan): the phone leave pages carried the same
       * fiction in card layout — four fictional request cards and
       * filter chips with invented counts ("All (48) / Pending
       * (12) / Approved (32) / Rejected (4)"). Rebuild the cards
       * live from the leaves (clone the neutral card, fill by
       * position, initials avatar) and wire each card's Approve /
       * Reject to the real decision API; the template's own
       * handlers only faked an approval with a toast. The chips
       * get live counts and actually filter the cards (the
       * template's chip handler only toggled the highlight). */
      try {
        var lvList = document.getElementById('request-list') || document.getElementById('leaveList');
        var curML = todayISO().slice(0, 7);
        setTextById('hrms-leave-month', rvcMonthLabel(curML));
        if (lvList) {
          var tmplLv = lvList.children[0] || null;
          if (tmplLv) {
            var isDarkLv = !!tmplLv.querySelector('h3');
            lvList.innerHTML = '';
            if (!leaves.length) {
              lvList.innerHTML = rvcNoData('No leave requests yet.');
            } else {
              leaves.forEach(function (l) {
                var card = tmplLv.cloneNode(true);
                var e = byId[String(l.employee_id)];
                var nm = e ? fullName(e) : String(l.employee_id || '');
                var st = String(l.status || '—');
                card.dataset.leaveId = l.id;
                card.dataset.status = st.toLowerCase();
                var days = (l.days != null ? l.days : '');
                if (isDarkLv) {
                  var h3 = card.querySelector('h3');
                  if (h3) h3.textContent = nm;
                  var sub = card.querySelector('p');
                  if (sub) sub.textContent = (e ? (e.designation || '') : '') + ' • ' + (e ? (e.department || '') : '');
                  var sp = Array.prototype.filter.call(card.querySelectorAll('span'), function (el) {
                    return (el.className || '').indexOf('material-symbols') === -1 && txt(el).length > 0;
                  });
                  if (sp[0]) sp[0].textContent = st;
                  if (sp[2]) sp[2].textContent = (l.leave_type || '') + (days !== '' ? ' (' + days + 'd)' : '');
                  if (sp[4]) sp[4].textContent = (l.from_date || '') + ' – ' + (l.to_date || '');
                  if (sp[5]) sp[5].textContent = l.reason || '—';
                } else {
                  var spL = Array.prototype.filter.call(card.querySelectorAll('span'), function (el) {
                    return (el.className || '').indexOf('material-symbols') === -1 && txt(el).length > 0;
                  });
                  if (spL[0]) spL[0].textContent = nm;
                  if (spL[1]) spL[1].textContent = (l.leave_type || '') + (days !== '' ? ' • ' + days + ' days' : '');
                  if (spL[2]) spL[2].textContent = st;
                  if (spL[3]) spL[3].textContent = (l.from_date || '') + ' - ' + (l.to_date || '');
                }
                var img = card.querySelector('img');
                if (img && img.parentElement) {
                  var av = img.parentElement;
                  av.innerHTML = '';
                  av.style.display = 'flex';
                  av.style.alignItems = 'center';
                  av.style.justifyContent = 'center';
                  var ini = document.createElement('span');
                  ini.textContent = initialsOf(nm);
                  ini.style.fontWeight = '600';
                  av.appendChild(ini);
                }
                var canDecide = IS_HR_ADMIN || IS_MANAGER;
                var btns = card.querySelectorAll('button');
                btns.forEach(function (b) {
                  var t = txt(b);
                  var isApprove = t.indexOf('check') !== -1;
                  var isReject = t.indexOf('close') !== -1;
                  if (!isApprove && !isReject) return;
                  if (st.toLowerCase() !== 'pending' || !canDecide) { b.style.display = 'none'; return; }
                  b.addEventListener('click', function (ev) {
                    ev.preventDefault(); ev.stopPropagation();
                    var dec = isApprove ? 'approved' : 'rejected';
                    api('leaves/' + encodeURIComponent(l.id) + '/decision', { method: 'POST', body: { decision: dec } })
                      .then(function () { toast('Leave ' + dec + '.'); window.location.reload(); })
                      .catch(function () { toast('Could not record the decision. Please try again.'); });
                  });
                });
                lvList.appendChild(card);
              });
            }
          }
          /* Filter chips: live counts, and they filter the cards. */
          try {
            var chips = Array.prototype.slice.call(document.querySelectorAll('.filter-chip'));
            if (chips.length) {
              var counts = { all: leaves.length, pending: 0, approved: 0, rejected: 0 };
              leaves.forEach(function (l) {
                var k = String(l.status || '').toLowerCase();
                if (counts[k] != null) counts[k]++;
              });
              chips.forEach(function (c) {
                var label = txt(c).replace(/\s*\(\d+\)\s*$/, '').trim().toLowerCase();
                var key = label === 'all' ? 'all' : (label === 'pending' ? 'pending' : (label === 'approved' ? 'approved' : (label === 'rejected' ? 'rejected' : null)));
                if (!key) return;
                c.textContent = (key === 'all' ? 'All' : key.charAt(0).toUpperCase() + key.slice(1)) + ' (' + counts[key] + ')';
                if (!c.dataset.rvcFilter) {
                  c.dataset.rvcFilter = '1';
                  c.addEventListener('click', function () {
                    var k2 = key;
                    Array.prototype.forEach.call(lvList.children, function (card) {
                      if (!card.dataset || !card.dataset.status) return;
                      card.style.display = (k2 === 'all' || card.dataset.status === k2) ? '' : 'none';
                    });
                  });
                }
              });
            }
          } catch (_) {}
        }
        /* Light mobile modal's Leave Type select: the template's
         * options ("Annual Leave (8 remaining)" etc.) were fictional
         * counts and non-API type labels. Rebuild from the live
         * balances (option values are the API keys EL/SL/CL). */
        try {
          var modal = document.getElementById('leaveModal');
          if (modal && balances && typeof balances === 'object') {
            var mSel = modal.querySelector('select');
            if (mSel && !mSel.dataset.rvcLive) {
              mSel.dataset.rvcLive = '1';
              mSel.innerHTML = '';
              [['EL', 'Earned Leave'], ['SL', 'Sick Leave'], ['CL', 'Casual Leave']].forEach(function (pair) {
                var b = balances[pair[0]];
                var rem = b ? b.balance : null;
                var o = document.createElement('option');
                o.value = pair[0];
                o.textContent = pair[1] + (rem != null ? ' (' + rem + ' remaining)' : '');
                mSel.appendChild(o);
              });
            }
          }
        } catch (_) {}
      } catch (_) {}
      try {
        var submitBtns = findButtonsExact('Submit Application').concat(findButtonsExact('Submit')).concat(findButtonsExact('Submit Request'));
        submitBtns.forEach(function (btn) {
          var container = formContainerOf(btn);
          if (!container || !container.querySelector('input,select,textarea')) return;
          btn.addEventListener('click', function (e) {
            try {
              e.preventDefault();
              var payload = {
                leave_type: fieldValue(fieldNearLabel(/leave type/i, container)),
                from_date: fieldValue(fieldNearLabel(/start date/i, container)),
                to_date: fieldValue(fieldNearLabel(/end date/i, container))
              };
              if (!payload.leave_type || !payload.from_date || !payload.to_date) {
                toast('Please choose a leave type and dates.'); return;
              }
              api('leaves', { method: 'POST', body: payload }).then(function () {
                toast('Time-off request submitted.'); window.location.reload();
              }).catch(function () { toast('Could not submit the request. Please try again.'); });
            } catch (_) {}
          });
        });
      } catch (_) {}
    }).catch(function () { warn('leave-management'); });
  }

  /* RV-C (re-scan): normalise a candidate's stage/status to one
   * of the funnel buckets. */
  function rvcStageBucket(c) {
    var s = String((c && (c.stage || c.status)) || '').toLowerCase();
    if (/interview/.test(s)) return 'interview';
    if (/offer/.test(s)) return 'offer';
    if (/hired|selected|joined|onboard/.test(s)) return 'hired';
    if (/screen/.test(s)) return 'screening';
    if (/reject|declin|withdraw/.test(s)) return 'rejected';
    return 'applied';
  }
  /* Rebuild the recruitment analytics histogram by cloning its own
   * first month group (so each template keeps its exact styling):
   * the 3 bars are Applications / Interviews / Hired for that
   * month, heights normalised to the max value across all months
   * and series. An empty list shows the honest note instead. */
  function rvcRenderRecAnalytics(box, months) {
    try {
      if (!box) return;
      var anyData = (months || []).some(function (m) { return m && m.has_data; });
      if (!months || !months.length || !anyData) {
        box.innerHTML = rvcNoData('No recruitment data yet.');
        return;
      }
      var kids = Array.prototype.slice.call(box.children);
      if (!kids.length) return;
      var tmpl = kids[0];
      var max = 0;
      months.forEach(function (m) {
        (m.values || []).forEach(function (v) { if (v > max) max = v; });
      });
      box.innerHTML = '';
      months.forEach(function (m) {
        var g = tmpl.cloneNode(true);
        /* The bars are the children of the "flex items-end" row in
         * the month group (dark uses inline style heights, light
         * uses Tailwind h-[N%] classes — an inline style.height
         * overrides either). */
        var barRow = null;
        var divs = g.querySelectorAll('div');
        for (var di = 0; di < divs.length; di++) {
          if ((divs[di].className || '').indexOf('flex items-end') !== -1) { barRow = divs[di]; break; }
        }
        var bars = barRow ? barRow.children : g.querySelectorAll('div[style*="height"]');
        (m.values || []).forEach(function (v, k) {
          if (bars[k]) bars[k].style.height = (max ? Math.round(v / max * 100) : 0) + '%';
        });
        var lab = g.querySelector('span');
        if (lab) lab.textContent = m.label || '';
        box.appendChild(g);
      });
    } catch (_) {}
  }
  /* Rebuild the mobile stacked sources bar by cloning its own
   * first segment (so each template keeps its exact styling):
   * each segment's width is the source's share of all candidates.
   * The legend is rebuilt by cloning its own first row. No
   * candidates -> the honest note instead. */
  function rvcRenderRecSourcesBar(barEl, legendEl, totalEl, segments, emptyMsg) {
    try {
      var total = 0;
      (segments || []).forEach(function (s) { total += (s && s.value) || 0; });
      if (totalEl) totalEl.textContent = fmtNum(total) + ' Total';
      if (!total) {
        if (barEl) barEl.innerHTML = rvcNoData(emptyMsg || 'No candidate sources yet.');
        if (legendEl) legendEl.innerHTML = rvcNoData(emptyMsg || 'No candidate sources yet.');
        return;
      }
      if (!barEl) {
        /* No stacked bar on this template (light mobile): rebuild
         * just the legend from the live segments. */
        if (legendEl) {
          var lk = Array.prototype.slice.call(legendEl.children);
          if (lk.length) {
            var lt0 = lk[0];
            while (legendEl.firstChild) legendEl.removeChild(legendEl.firstChild);
            (segments || []).forEach(function (s) {
              var share = total ? 100 * ((s && s.value) || 0) / total : 0;
              if (share <= 0) return;
              var row0 = lt0.cloneNode(true);
              var sps0 = Array.prototype.filter.call(row0.querySelectorAll('span'), function (el) {
                return (el.className || '').indexOf('material-symbols') === -1 && txt(el).length > 0;
              });
              if (sps0[0]) sps0[0].textContent = s.label;
              if (sps0[1]) sps0[1].textContent = Math.round(share) + '%';
              legendEl.appendChild(row0);
            });
          }
        }
        return;
      }
      var segs = Array.prototype.slice.call(barEl.children);
      if (!segs.length) return;
      var tmpl = segs[0];
      var colors = segs.map(function (el) { return (el.className || '').replace(/.*?(bg-\S+).*/, '$1'); });
      barEl.innerHTML = '';
      var rows = [];
      (segments || []).forEach(function (s, i) {
        var share = total ? 100 * ((s && s.value) || 0) / total : 0;
        if (share <= 0) return;
        var d = tmpl.cloneNode(true);
        d.style.width = share.toFixed(1) + '%';
        d.setAttribute('title', s.label + ' ' + Math.round(share) + '%');
        d.className = d.className.replace(/bg-\S+/, colors[i % colors.length] || 'bg-primary-container');
        barEl.appendChild(d);
        rows.push({ label: s.label, pct: share, color: '' });
      });
      if (legendEl) {
        var kids = Array.prototype.slice.call(legendEl.children);
        if (kids.length) {
          var lt = kids[0];
          while (legendEl.firstChild) legendEl.removeChild(legendEl.firstChild);
          rows.forEach(function (r, i) {
            var row = lt.cloneNode(true);
            var sps = Array.prototype.filter.call(row.querySelectorAll('span'), function (el) {
              return (el.className || '').indexOf('material-symbols') === -1 && txt(el).length > 0;
            });
            if (sps[0]) sps[0].textContent = r.label;
            if (sps[1]) sps[1].textContent = Math.round(r.pct) + '%';
            var dot = row.querySelector('span[class*="rounded-full"]');
            if (dot) dot.className = dot.className.replace(/bg-\S+/, colors[i % colors.length] || 'bg-primary-container');
            legendEl.appendChild(row);
          });
        }
      }
    } catch (_) {}
  }
  function wireRecruitment() {
    return apiList('candidates').then(function (cands) {
      try {
        var list = Array.isArray(cands) ? cands : [];
        var appsTable = tableForHeading('Recent Applications');
        if (appsTable && !list.length) {
          // RV-09: no candidates — say so, don't leave fiction.
          showTableEmpty(appsTable, 'No candidates yet.');
        }
        if (appsTable && list.length) {
          replaceTableRows(appsTable, list, {
            'candidate|name': function (c) { return c.name || ''; },
            'position': function (c) { return c.position || ''; },
            'department': function (c) { return c.department || ''; },
            'applied|date': function (c) { return c.applied_date || ''; },
            'status|stage': function (c) { return c.status || c.stage || ''; }
          });
        } else if (!appsTable && list.length) {
          var t = firstTable();
          if (t && list.length) {
            replaceTableRows(t, list, {
              'candidate|name': function (c) { return c.name || ''; },
              'position': function (c) { return c.position || ''; },
              'department': function (c) { return c.department || ''; },
              'applied|date': function (c) { return c.applied_date || ''; },
              'status|stage': function (c) { return c.status || c.stage || ''; }
            });
          }
        }
        var openTable = tableForHeading('Active Job Openings');
        if (openTable && !list.length) {
          // RV-09: openings are derived from candidates, so with no
          // candidates there are no open positions to show — and none
          // are invented.
          showTableEmpty(openTable, 'No open positions.');
        }
        if (openTable && list.length) {
          var grouped = {};
          list.forEach(function (c) {
            var key = (c.position || 'Unknown') + '|' + (c.department || '');
            if (!grouped[key]) grouped[key] = { position: c.position || '', department: c.department || '', count: 0 };
            grouped[key].count++;
          });
          var openings = Object.keys(grouped).map(function (k) { return grouped[k]; });
          replaceTableRows(openTable, openings, {
            'job title|title|position': function (o) { return o.position; },
            'department': function (o) { return o.department; },
            'applicant': function (o) { return String(o.count); },
            'status': function (o) { return 'Open'; }
          });
        }
        // RV-09: with no candidate backing the openings table now
        // shows "No open positions." (above) instead of its static rows.
        /* RV-C (re-scan): the KPI cards, funnel, sources donut and
         * analytics histogram showed fictional values (248
         * candidates, 12 open positions, LinkedIn 38%, Jan-Jun
         * bars). They are wired live here from the same candidate
         * list. */
        try {
          var total = list.length;
          var positions = {};
          var buckets = { screening: 0, interview: 0, offer: 0, hired: 0 };
          var bySource = {};
          var nowD = new Date();
          var months = [];
          for (var mi = 5; mi >= 0; mi--) {
            var d = new Date(nowD.getFullYear(), nowD.getMonth() - mi, 1);
            months.push({ y: d.getFullYear(), m: d.getMonth(), label: ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][d.getMonth()], values: [0, 0, 0], has_data: false });
          }
          list.forEach(function (c) {
            var pos = (c.position || '').trim();
            if (pos) positions[pos] = true;
            var b = rvcStageBucket(c);
            if (buckets[b] !== undefined) buckets[b]++;
            var s = (c.source || '').trim() || 'Not specified';
            bySource[s] = (bySource[s] || 0) + 1;
            var ad = String(c.applied_date || '').split('-');
            if (ad.length >= 2) {
              var ay = parseInt(ad[0], 10), am = parseInt(ad[1], 10) - 1;
              months.forEach(function (mo) {
                if (mo.y === ay && mo.m === am) {
                  mo.values[0]++;
                  if (b === 'interview') mo.values[1]++;
                  if (b === 'hired') mo.values[2]++;
                  mo.has_data = true;
                }
              });
            }
          });
          setTextById('hrms-rec-kpi-total', fmtNum(total));
          setTextById('hrms-rec-kpi-open', fmtNum(Object.keys(positions).length));
          /* THEME-UNI E7: the dark template's extra badges/copy were
           * static fiction ("5 Active", "5 of 12 postings", "Review All
           * 248 Inquiries", "+18.4%", "21 days"). Rewrite them from
           * the same live lists (all 0 today). */
          try {
            var openN = Object.keys(positions).length;
            $$('*').forEach(function (el) {
              try {
                /* "Conversion velocity +18.4%" is a text node of a
                 * non-leaf element — replace it directly. */
                if (el.children.length > 0) {
                  if (rvcHasDirectText(el, /18\.4%/)) rvcSetDirectText(el, /\+?18\.4%/, '—');
                  return;
                }
                var t = txt(el).trim();
                /* R2-4: "+18.4%" also sits inside the combined
                 * "Conversion velocity +18.4%" leaf — replace the
                 * substring wherever it appears. */
                if (/18\.4%/.test(t)) { el.textContent = t.replace(/\+?18\.4%/, '—'); return; }
                if (t === '5 Active') { el.textContent = openN + ' Active'; return; }
                if (/^Showing 5 of 12 job postings$/.test(t)) { el.textContent = 'Showing ' + openN + ' of ' + openN + ' job postings'; return; }
                if (/^Review All 248 Inquiries$/.test(t)) { el.textContent = 'Review All ' + total + ' Inquiries'; return; }
                if (/^\+18\.4%$/.test(t)) { el.textContent = '—'; return; }
                if (/^Average cycle: 21 days$/.test(t)) { el.textContent = 'Average cycle: —'; return; }
                if (/^Conversion velocity/.test(t)) { el.textContent = el.textContent.replace(/\+18\.4%/, '—'); return; }
              } catch (_) {}
            });
          } catch (_) {}
          /* R8 (E7, mobile templates): the mobile subtitle
           * "5 roles actively interviewing", the "4.0% Conversion" funnel
           * figure, and the three hardcoded job cards (48/32/28 apps)
           * are template fiction — wire them from the live lists. */
          try {
            var liveConv = total ? Math.round(100 * (buckets.hired || 0) / total) + '%' : '0%';
            $$('*').forEach(function (el) {
              try {
                if (rvcHasDirectText(el, /^\s*\d+\s+roles?\s+actively interviewing\s*$/)) {
                  rvcSetDirectText(el, /^\s*\d+/, String(openN));
                } else if (rvcHasDirectText(el, /4\.0%/)) {
                  rvcSetDirectText(el, /4\.0%/, liveConv);
                } else if (el.children.length === 0 && /^Conversion 4\.0%$/.test(txt(el).trim())) {
                  el.textContent = 'Conversion ' + liveConv;
                }
              } catch (_) {}
            });
            if (!openN) {
              var opSec = panelForHeading('Active Job Openings');
              if (opSec && opSec.panel) {
                var hidden = 0;
                $$('*', opSec.panel).forEach(function (el) {
                  try {
                    if (el.children.length > 0) return;
                    var t = txt(el).trim();
                    if (!/\d+\s+(apps|applicants)$/.test(t)) return;
                    var card = el;
                    for (var d = 0; d < 4 && card; d++) {
                      card = card.parentElement;
                      if (!card) break;
                      if (/Open/.test(txt(card)) && /rounded/.test(String(card.className || ''))) break;
                    }
                    if (card && card !== opSec.panel) { card.style.display = 'none'; hidden++; }
                  } catch (_) {}
                });
                if (hidden) {
                  var es = document.createElement('p');
                  es.textContent = 'No open positions yet.';
                  es.style.cssText = 'font-size:14px;opacity:.7;padding:4px 0;';
                  (opSec.body || opSec.panel).appendChild(es);
                }
              }
            }
          } catch (_) {}
          setTextById('hrms-rec-kpi-interview', fmtNum(buckets.interview));
          setTextById('hrms-rec-kpi-offers', fmtNum(buckets.offer));
          setTextById('hrms-rec-kpi-hired', fmtNum(buckets.hired));
          var pct = function (n) { return total ? Math.round(100 * n / total) + '%' : '0%'; };
          setTextById('hrms-rec-funnel-applied-count', fmtNum(total));
          setTextById('hrms-rec-funnel-applied-pct', total ? '100%' : '0%');
          setTextById('hrms-rec-funnel-screening-count', fmtNum(buckets.screening));
          setTextById('hrms-rec-funnel-screening-pct', pct(buckets.screening));
          setTextById('hrms-rec-funnel-interview-count', fmtNum(buckets.interview));
          setTextById('hrms-rec-funnel-interview-pct', pct(buckets.interview));
          setTextById('hrms-rec-funnel-offer-count', fmtNum(buckets.offer));
          setTextById('hrms-rec-funnel-offer-pct', pct(buckets.offer));
          setTextById('hrms-rec-funnel-hired-count', fmtNum(buckets.hired));
          setTextById('hrms-rec-funnel-hired-pct', pct(buckets.hired));
          var funnelSvg = document.getElementById('hrms-rec-funnel-svg');
          if (funnelSvg) funnelSvg.style.display = total ? '' : 'none';
          /* The mobile funnel uses progress bars: set each bar's
           * width to the stage's share (0% with no candidates). */
          ['applied', 'screening', 'interview', 'offer', 'hired'].forEach(function (st) {
            var bar = document.getElementById('hrms-rec-funnel-' + st + '-bar');
            if (!bar) return;
            var n = st === 'applied' ? total : buckets[st] || 0;
            bar.style.width = (total ? Math.round(100 * n / total) : 0) + '%';
          });
          /* The mobile sources section is a stacked bar, not a
           * donut — render it with its own renderer (the donut
           * call above is a no-op there because the ids are
           * absent). */
          rvcRenderRecSourcesBar(document.getElementById('hrms-rec-sources-bar'),
            document.getElementById('hrms-rec-sources-legend'),
            document.getElementById('hrms-rec-sources-total'), segs,
            'No candidate sources yet.');
          var segs = Object.keys(bySource).sort(function (a, b) { return bySource[b] - bySource[a]; })
            .map(function (k) { return { label: k, value: bySource[k] }; });
          rvcRenderDonut(document.getElementById('hrms-rec-sources-donut'),
            document.getElementById('hrms-rec-sources-legend'),
            document.getElementById('hrms-rec-sources-total'), segs,
            'No candidate sources yet.');
          rvcRenderRecAnalytics(document.getElementById('hrms-rec-analytics'), months);
        } catch (_) {}
      } catch (_) {}
      try {
        var createBtns = findButtonsExact('Create Job').concat(findButtonsExact('Add Candidate'));
        createBtns.forEach(function (btn) {
          var container = formContainerOf(btn);
          if (!container || !container.querySelector('input,select,textarea')) return; // header button, no form
          if (!(IS_HR_ADMIN || IS_MANAGER)) { btn.style.display = 'none'; return; }
          btn.addEventListener('click', function (e) {
            try {
              e.preventDefault();
              var payload = {
                name: fieldValue(fieldNearLabel(/candidate name|name/i, container)),
                email: fieldValue(fieldNearLabel(/email/i, container)),
                position: fieldValue(fieldNearLabel(/position|job title/i, container)),
                department: fieldValue(fieldNearLabel(/department/i, container))
              };
              if (!payload.name || !payload.position) { toast('Please fill in candidate name and position.'); return; }
              api('candidates', { method: 'POST', body: payload }).then(function () {
                toast('Candidate added.'); window.location.reload();
              }).catch(function () { toast('Could not add the candidate. Please try again.'); });
            } catch (_) {}
          });
        });
      } catch (_) {}
    }).catch(function () { warn('recruitment'); });
  }

  function wirePayroll() {
    try {
      var h = $$('h1') || $$('h2') || findHeading('Payroll');
      if (h && !document.getElementById('hrms-payroll-note')) {
        var note = document.createElement('p');
        note.id = 'hrms-payroll-note';
        note.textContent = 'Payroll figures are estimates, not filings — PF/ESI rates must be verified with a CA before a real payroll run.';
        note.style.cssText = 'padding:10px 12px;margin:10px 0;border-radius:8px;font:13px/1.5 system-ui,sans-serif;' +
          (IS_DARK ? 'background:#1f2937;color:#fde68a;border:1px solid #374151;' : 'background:#fef3c7;color:#92400e;border:1px solid #fde68a;');
        if (h.parentElement) h.parentElement.insertBefore(note, h.nextSibling);
        else h.insertAdjacentElement('afterend', note);
      }
    } catch (_) {}
    // B1 (item 5): /payroll/runs is 403 for employees now (run metadata
    // is HR data), so the runs list below would fail for them. An
    // employee instead gets their own payslips via /payslips/me and
    // sees only those — never another employee's slip.
    if (ROLE === 'employee') {
      return apiList('payslips/me').then(function (slips) {
        try {
          var pays = Array.isArray(slips) ? slips : [];
          var tables = $$('table');
          var runsTable = tableForHeading('Recent Payroll Runs');
          var payTable = null;
          tables.forEach(function (t) { if (t !== runsTable) payTable = t; });
          if (payTable && pays.length) {
            replaceTableRows(payTable, pays, {
              'employee|name': function () { return fullName({ first_name: firstNameOf() }) || (USER.display_name || USER.email || ''); },
              'month': function (p) { return p.month || ''; },
              'basic': function (p) { return fmtMoney(p.basic || 0); },
              'allowance': function (p) { return fmtMoney((p.hra || 0) + (p.special || 0) + (p.other_allow || 0)); },
              'deduction': function (p) { return fmtMoney((p.pf_emp || 0) + (p.esi_emp || 0) + (p.pt || 0) + (p.tds || 0)); },
              'net': function (p) { return fmtMoney(p.net || 0); },
              'gross': function (p) { return fmtMoney(p.gross || 0); },
              'status': function (p) { return p.status || '—'; }
            });
          } else if (!pays.length) {
            toast('No payslip found for you yet.');
          }
          /* RV-C (re-scan): same month-selector rebuild for the
           * employee seat, from the employee's own payslip months. */
          try {
            var mSelE = document.getElementById('hrms-pay-month-select');
            if (mSelE) {
              mSelE.innerHTML = '';
              var seenM = {};
              pays.forEach(function (p) { if (p.month) seenM[p.month] = 1; });
              Object.keys(seenM).sort().reverse().forEach(function (m, i) {
                var o = document.createElement('option');
                o.value = m;
                o.textContent = rvcMonthLabel(m) + (i === 0 ? ' (Active Cycle)' : '');
                mSelE.appendChild(o);
              });
              if (!Object.keys(seenM).length) {
                var o0e = document.createElement('option');
                o0e.textContent = 'No payroll runs yet';
                mSelE.appendChild(o0e);
              }
            }
          } catch (_) {}
        } catch (_) {}
      }).catch(function () { warn('payroll'); });
    }
    return apiList('payroll/runs').then(function (runs) {
      try {
        var list = Array.isArray(runs) ? runs : [];
        var runsTable = tableForHeading('Recent Payroll Runs');
        // Process Payroll is wired before the empty-runs early return:
        // with zero runs, creating the first run is exactly the use case.
        try {
          findButtonsContaining('Process Payroll').forEach(function (btn) {
            if (!IS_HR_ADMIN) { btn.style.display = 'none'; return; }
            btn.addEventListener('click', function (e) {
              try {
                e.preventDefault();
                api('payroll/runs', { method: 'POST', body: { month: currentMonth() } }).then(function () {
                  toast('Payroll run created for ' + currentMonth() + '.'); window.location.reload();
                }).catch(function () { toast('Could not start the payroll run. Please try again.'); });
              } catch (_) {}
            });
          });
        } catch (_) {}
        /* RV-C: per-run payslip totals. The runs table's "Total
         * Amount" and "Employees" columns were left as the template's
         * "—" by the earlier wiring (and the template's own ₹78L /
         * 287 sample rows were fiction) — they now show each run's
         * real gross total and payslip count. The same fetch feeds
         * the KPI cards, the component donut and the 6-month
         * trajectory, so every payroll number on the page comes from
         * one live source. */
        var slipFetches = list.map(function (r) {
          return apiList('payroll/runs/' + encodeURIComponent(r.id) + '/payslips').catch(function () { return []; });
        });
        return Promise.all(slipFetches).then(function (allSlips) {
          return getEmployees().catch(function () { return []; }).then(function (emps) {
            try {
              var slipMap = {};
              list.forEach(function (r, i) { slipMap[String(r.id)] = Array.isArray(allSlips[i]) ? allSlips[i] : []; });
              var runSum = function (r, fn) {
                var s = 0;
                (slipMap[String(r.id)] || []).forEach(function (p) { s += fn(p); });
                return s;
              };
              var runGross = function (r) { return runSum(r, function (p) { return Number(p.gross || 0); }); };
              var runDed = function (r) {
                return runSum(r, function (p) {
                  return Number(p.pf_emp || 0) + Number(p.esi_emp || 0) + Number(p.pt || 0) + Number(p.tds || 0);
                });
              };
              var runNet = function (r) { return runSum(r, function (p) { return Number(p.net || 0); }); };
              if (runsTable && list.length) {
                replaceTableRows(runsTable, list, {
                  'month': function (r) { return r.month || ''; },
                  /* RV-C: the light runs table abbreviates the
                   * headers to "Total" / "Emp" — the same keys must
                   * match both themes' headers. */
                  'total amount|amount|total': function (r) { return fmtMoney(runGross(r)); },
                  'employees|emp': function (r) { return String((slipMap[String(r.id)] || []).length); },
                  'status': function (r) { return r.status || ''; }
                });
              }
              setTextById('hrms-pay-ledger-count', fmtNum(emps.length));
              /* RV-C (re-scan): the desktop month selector listed
               * "April 2025 / March 2025 / February 2025 / January
               * 2025" — months with no payroll run. It now lists
               * only the months that have a run (latest first, marked
               * as the active cycle). The selector itself has no
               * change handler (the view always shows the latest
               * run) — that is a known limitation, not a value. */
              try {
                var mSel = document.getElementById('hrms-pay-month-select');
                if (mSel) {
                  mSel.innerHTML = '';
                  list.forEach(function (r, i) {
                    var o = document.createElement('option');
                    o.value = r.month || '';
                    o.textContent = rvcMonthLabel(r.month) + (i === 0 ? ' (Active Cycle)' : '');
                    mSel.appendChild(o);
                  });
                  if (!list.length) {
                    var o0 = document.createElement('option');
                    o0.textContent = 'No payroll runs yet';
                    mSel.appendChild(o0);
                  }
                }
              } catch (_) {}
              /* RV-C (mobile payroll): the phone page carries the same
               * fiction in a list layout — the payslip cards, the
               * month selector and the runs count. Rebuild the list
               * live from the latest run's payslips (net pay, the
               * payout, with the payslip's own status); wire each
               * card's download button to the real payslip PDF and
               * the search box to the live cards (the template's own
               * script captured the stale pre-rebuild cards). */
              try {
                var latestM = list.length ? list[0] : null;
                setTextById('hrms-pay-month', latestM && latestM.month ? rvcMonthLabel(latestM.month) : '—');
                setTextById('hrms-pay-runs-count', list.length + ' processed this cycle');
                var payList = document.getElementById('payslipList');
                if (payList) {
                  var tmplPay = payList.children[0] || null;
                  if (tmplPay) {
                    var paysM = latestM ? (slipMap[String(latestM.id)] || []) : [];
                    payList.innerHTML = '';
                    if (!paysM.length) {
                      payList.innerHTML = rvcNoData(latestM ? 'No payslips in this run.' : 'No payroll runs yet.');
                    } else {
                      paysM.forEach(function (p) {
                        var card = tmplPay.cloneNode(true);
                        var e = byId[String(p.employee_id)];
                        var nm = e ? fullName(e) : String(p.emp_code || p.employee_id || '');
                        card.dataset.name = nm.toLowerCase();
                        card.dataset.id = String(p.emp_code || '').toLowerCase();
                        card.dataset.dept = String(e ? (e.department || '') : '').toLowerCase();
                        var sp = Array.prototype.filter.call(card.querySelectorAll('span'), function (el) {
                          return (el.className || '').indexOf('material-symbols') === -1 && txt(el).length > 0;
                        });
                        if (sp[0]) sp[0].textContent = nm;
                        if (sp[1]) sp[1].textContent = p.emp_code || '';
                        if (sp[2]) sp[2].textContent = (e ? (e.designation || '') : '') + ' • ' + (e ? (e.department || '') : '');
                        if (sp[3]) sp[3].textContent = fmtMoney(p.net || 0);
                        if (sp[4]) sp[4].textContent = p.status || '—';
                        var img = card.querySelector('img');
                        if (img && img.parentElement) {
                          var av = img.parentElement;
                          av.innerHTML = '';
                          av.style.display = 'flex';
                          av.style.alignItems = 'center';
                          av.style.justifyContent = 'center';
                          var ini = document.createElement('span');
                          ini.textContent = initialsOf(nm);
                          ini.style.fontWeight = '600';
                          av.appendChild(ini);
                        }
                        var dl = card.querySelector('button');
                        if (dl) {
                          dl.addEventListener('click', function () {
                            window.location.href = '/api/v1/hrms/payslips/' + encodeURIComponent(p.id) + '/pdf';
                          });
                        }
                        payList.appendChild(card);
                      });
                    }
                  }
                  var paySearch = document.getElementById('employeeSearch');
                  if (paySearch && !paySearch.dataset.rvcLive) {
                    paySearch.dataset.rvcLive = '1';
                    paySearch.addEventListener('input', function () {
                      var q = (paySearch.value || '').toLowerCase().trim();
                      var vis = 0;
                      Array.prototype.forEach.call(payList.children, function (c) {
                        if (c.getAttribute('data-name') == null) return;
                        var hay = (c.dataset.name || '') + ' ' + (c.dataset.id || '') + ' ' + (c.dataset.dept || '');
                        var ok = !q || hay.indexOf(q) !== -1;
                        c.style.display = ok ? '' : 'none';
                        if (ok) vis++;
                      });
                      var nr = document.getElementById('noResults');
                      if (nr) {
                        if (!vis) { nr.classList.remove('hidden'); nr.classList.add('flex'); }
                        else { nr.classList.add('hidden'); nr.classList.remove('flex'); }
                      }
                    });
                  }
                  var payClear = document.getElementById('clearSearch');
                  if (payClear && paySearch && !payClear.dataset.rvcLive) {
                    payClear.dataset.rvcLive = '1';
                    payClear.addEventListener('click', function () {
                      paySearch.value = '';
                      paySearch.dispatchEvent(new Event('input'));
                      paySearch.focus();
                    });
                  }
                }
              } catch (_) {}
              if (!list.length) {
                /* No runs yet — honest states, never zeros dressed
                 * up as data. */
                setTextById('hrms-pay-total', '—');
                setTextById('hrms-pay-paid', '0 / ' + fmtNum(emps.length));
                setTextById('hrms-pay-paid-pct', '0% Reconciled');
                setTextById('hrms-pay-ded', '—');
                setTextById('hrms-pay-net', '—');
                rvcRenderDonut(document.getElementById('hrms-pay-donut'), document.getElementById('hrms-pay-donut-legend'), document.getElementById('hrms-pay-donut-total'), [], 'No payroll run yet — the component breakdown will appear after the first run.');
                setTextById('hrms-pay-donut-total', '—');
                var traj0 = document.getElementById('hrms-pay-trajectory');
                if (traj0) traj0.innerHTML = rvcNoData('No payroll runs yet — the trajectory will appear after the first run.');
                setTextById('hrms-pay-showing', 'Showing 0 of 0 active personnel records');
                return;
              }
              var latest = list[0];
              var pays = slipMap[String(latest.id)] || [];
              var gross = runGross(latest), ded = runDed(latest), net = runNet(latest);
              /* KPI cards: the template's ₹78,24,500 / ₹2,18,600 /
               * ₹76,05,900 and 287/287 were fiction. The trend
               * badges ("+12.4%" etc.) are removed in the template —
               * only one run exists, so there is no prior cycle to
               * compare against. Reconciled% = payslips ÷ employees. */
              setTextById('hrms-pay-total', fmtMoney(gross));
              setTextById('hrms-pay-paid', fmtNum(pays.length) + ' / ' + fmtNum(emps.length));
              setTextById('hrms-pay-paid-pct', emps.length ? Math.round(100 * pays.length / emps.length) + '% Reconciled' : '—');
              setTextById('hrms-pay-ded', fmtMoney(ded));
              setTextById('hrms-pay-net', fmtMoney(net));
              setTextById('hrms-pay-showing', pays.length ? ('Showing 1 to ' + fmtNum(pays.length) + ' of ' + fmtNum(pays.length) + ' active personnel records') : 'Showing 0 of 0 active personnel records');
              /* Component donut: the components of the latest run's
               * gross — Basic / HRA / Allowances (special + other) —
               * as shares of gross (59.7% / 23.9% / 13.7% live).
               * Deductions are NOT a component of gross, so they are
               * not a slice: adding them would inflate the donut's
               * total to gross + deductions, a quantity that is
               * neither gross nor net. Bonuses and Other are 0% (no
               * such payslip fields exist) and are omitted. The
               * center shows the gross as money (rvcRenderDonut
               * alone would write the bare count). */
              var sumField = function (f) { var s = 0; pays.forEach(function (p) { s += Number(p[f] || 0); }); return s; };
              var basic = sumField('basic'), hra = sumField('hra');
              var allow = sumField('special') + sumField('other_allow');
              setTextById('hrms-pay-donut-sub', rvcMonthLabel(latest.month || '') + ' Component Mix');
              rvcRenderDonut(document.getElementById('hrms-pay-donut'), document.getElementById('hrms-pay-donut-legend'), document.getElementById('hrms-pay-donut-total'), [
                { label: 'Basic Pay', value: basic },
                { label: 'HRA', value: hra },
                { label: 'Allowances', value: allow }
              ], 'No payslips in the latest run.');
              setTextById('hrms-pay-donut-total', fmtMoney(gross));
              /* Trajectory: the last six runs (oldest first), one
               * bar group per run month — gross, deductions, net.
               * Months with no run contribute nothing. */
              try {
                var last6 = list.slice(0, 6).reverse();
                var months = last6.map(function (r) {
                  return { label: (rvcMonthLabel(r.month || '').split(' ')[0] || ''), values: [runGross(r), runDed(r), runNet(r)], has_data: true };
                });
                rvcRenderMonthBars(document.getElementById('hrms-pay-trajectory'), months, ['#4d8eff', '#ffb4ab', '#4edea3'], 'No payroll runs yet — the trajectory will appear after the first run.');
              } catch (_) {}
              /* Ledger table: the latest run's payslips. */
              try {
                var byId = {};
                emps.forEach(function (e) { byId[String(e.id)] = e; });
                var tables = $$('table');
                var payTable = null;
                tables.forEach(function (t) { if (t !== runsTable) payTable = t; });
                if (payTable && pays.length) {
                  replaceTableRows(payTable, pays, {
                    'employee|name': function (p) { return fullName(p); },
                    'employee id|id': function (p) { return p.emp_code || String(p.employee_id || ''); },
                    'department': function (p) { var e = byId[String(p.employee_id)]; return e ? (e.department || '') : ''; },
                    'basic': function (p) { return fmtMoney(p.basic || 0); },
                    'allowance': function (p) { return fmtMoney((p.hra || 0) + (p.special || 0) + (p.other_allow || 0)); },
                    'deduction': function (p) { return fmtMoney((p.pf_emp || 0) + (p.esi_emp || 0) + (p.pt || 0) + (p.tds || 0)); },
                    'net': function (p) { return fmtMoney(p.net || 0); },
                    'gross': function (p) { return fmtMoney(p.gross || 0); },
                    /* RV-C: the payslip's own status (the ledger's
                     * Status column was '—' on both themes — the
                     * mapping was missing, not the data). */
                    'status': function (p) { return p.status || '—'; },
                    'status': function (p) { return p.status || '—'; }
                  }, function (row, p) {
                    try {
                      var cells = $$('td', row);
                      var headers = $$('thead th', payTable).map(function (th) { return txt(th); });
                      var actionCell = null;
                      cells.forEach(function (c, idx) { if (/action/i.test(headers[idx] || '')) actionCell = c; });
                      if (actionCell) {
                        var a = document.createElement('a');
                        a.href = '/api/v1/hrms/payslips/' + encodeURIComponent(p.id) + '/pdf';
                        a.textContent = 'Download';
                        a.style.cssText = 'font:13px system-ui,sans-serif;';
                        actionCell.appendChild(a);
                      }
                    } catch (_) {}
                  });
                }
                findButtonsContaining('Download Payslips').forEach(function (btn) {
                  btn.addEventListener('click', function (e) {
                    try {
                      e.preventDefault();
                      var mine = null;
                      if (USER.email) {
                        mine = pays.filter(function (p) {
                          var em = byId[String(p.employee_id)];
                          return em && String(em.email || '').toLowerCase() === String(USER.email).toLowerCase();
                        })[0];
                      }
                      // No fallback to another employee's payslip: if the
                      // viewer has no payslip in this run, say so.
                      if (mine) window.location.href = '/api/v1/hrms/payslips/' + encodeURIComponent(mine.id) + '/pdf';
                      else toast('No payslip found for you in this run.');
                    } catch (_) {}
                  });
                });
              } catch (_) {}
            } catch (_) {}
          });
        }).catch(function () { warn('payroll-payslips'); });
      } catch (_) {}
    }).catch(function () { warn('payroll'); });
  }

  function wirePerformance() {
    return Promise.all([
      getEmployees().catch(function () { return []; }),
      apiList('reviews').catch(function () { return []; }),
      apiList('review-cycles').catch(function () { return []; })
    ]).then(function (parts) {
      try {
        var emps = parts[0] || [], reviews = Array.isArray(parts[1]) ? parts[1] : [],
            cycles = Array.isArray(parts[2]) ? parts[2] : [];
        var byId = {};
        emps.forEach(function (e) { byId[String(e.id)] = e; });
        var tables = $$('table');
        var revTable = null;
        tables.forEach(function (t) {
          var hs = $$('thead th', t).map(function (th) { return txt(th); }).join(' ');
          if (/rating/i.test(hs)) revTable = t;
        });
        if (revTable) {
          if (reviews.length) {
            replaceTableRows(revTable, reviews, {
              'employee|name': function (r) { var e = byId[String(r.employee_id)]; return e ? fullName(e) : String(r.employee_id || ''); },
              'department': function (r) { var e = byId[String(r.employee_id)]; return e ? (e.department || '') : ''; },
              'period': function (r) { return r.period || ''; },
              'rating|avg': function (r) { return r.rating != null ? String(r.rating) : ''; },
              'status': function (r) { return r.status || ''; }
            });
          } else {
            // RV-10: no reviews — say so, don't leave fiction.
            showTableEmpty(revTable, 'No performance reviews yet.');
          }
        }
        var cycTable = tableForHeading('Ongoing Review Cycles');
        if (!cycTable) {
          tables.forEach(function (t) {
            var hs = $$('thead th', t).map(function (th) { return txt(th); }).join(' ');
            if (/cycle/i.test(hs)) cycTable = t;
          });
        }
        if (cycTable) {
          if (cycles.length) {
            replaceTableRows(cycTable, cycles, {
              'cycle name|name': function (c) { return c.name || ''; },
              'period': function (c) { return c.period || ''; },
              'type|frequency': function (c) { return c.frequency || ''; },
              'status': function (c) { return c.status || ''; }
            });
          } else {
            // RV-10: no review cycles — say so, don't leave fiction.
            showTableEmpty(cycTable, 'No review cycles yet.');
          }
        }
      } catch (_) {}
      /* RV-C: KPI cards + distribution donut + review status.
       * The template values (287 / 186 / 142 / 4.2 / 24 and the
       * 28/34/22/10/6% donut) were fiction. Total Employees = live
       * headcount; Goals Set has no data source, so the card is
       * removed in the template; Reviews Completed = reviews.length;
       * Average Rating = mean rating ("—" at 0 reviews); High
       * Performers = rating ≥ 4.0. The trend badges are removed in
       * the template (no prior-cycle source). The distribution donut
       * is rebuilt from live reviews bucketed 5/4/3/2/1; with 0
       * reviews it shows the honest note. The Review Status bar
       * chart has no per-month review source (reviews carry no
       * monthly series), so it shows the honest note until review
       * data exists — never a fabricated series. */
      try {
        var total = emps.length;
        var avg = null;
        if (reviews.length) {
          var sum = 0, n = 0;
          reviews.forEach(function (r) { if (r.rating != null) { sum += Number(r.rating); n++; } });
          if (n) avg = sum / n;
        }
        var high = reviews.filter(function (r) { return r.rating != null && Number(r.rating) >= 4; }).length;
        setTextById('hrms-perf-total', fmtNum(total));
        setTextById('hrms-perf-reviews', fmtNum(reviews.length));
        setTextById('hrms-perf-avg', avg == null ? '—' : (Math.round(avg * 10) / 10).toFixed(1));
        setTextById('hrms-perf-high', fmtNum(high));
        var buckets = [0, 0, 0, 0, 0];
        reviews.forEach(function (r) {
          var v = Math.round(Number(r.rating || 0));
          if (v >= 1 && v <= 5) buckets[5 - v]++;
        });
        rvcRenderDonut(document.getElementById('hrms-perf-donut'), document.getElementById('hrms-perf-donut-legend'), document.getElementById('hrms-perf-donut-total'), [
          { label: '5 - Excellent', value: buckets[0] },
          { label: '4 - Very Good', value: buckets[1] },
          { label: '3 - Good', value: buckets[2] },
          { label: '2 - Needs Improvement', value: buckets[3] },
          { label: '1 - Poor', value: buckets[4] }
        ], 'No performance reviews yet.');
        var rs = document.getElementById('hrms-perf-review-status');
        if (rs) rs.innerHTML = rvcNoData('No review data yet.');
        var filt = document.getElementById('hrms-perf-filter-all');
        if (filt) filt.textContent = 'All Active (' + fmtNum(total) + ')';
        /* RV-C (re-scan): the dark year selector listed "2025 /
         * 2024 / 2023" — years with no review data. It now lists
         * "All time" plus the years that actually have reviews. */
        try {
          var ySel = document.getElementById('hrms-perf-year-select');
          if (ySel) {
            ySel.innerHTML = '';
            var oAll = document.createElement('option');
            oAll.textContent = 'All time';
            ySel.appendChild(oAll);
            var seenY = {};
            reviews.forEach(function (r) {
              var y = String(r.period || '').slice(0, 4);
              if (/^\d{4}$/.test(y)) seenY[y] = 1;
            });
            Object.keys(seenY).sort().reverse().forEach(function (y) {
              var o = document.createElement('option');
              o.textContent = y + ' (Jan - Dec)';
              ySel.appendChild(o);
            });
          }
        } catch (_) {}
        /* RV-C: Top Performers was unwired — the template listed
         * five fictional people (Priya Sharma 4.8 etc.) with
         * stock headshots. The top five live reviews by rating
         * render here instead (initials circles, never external
         * photos); with no reviews it shows the honest note. */
        var topList = document.getElementById('hrms-perf-top-list');
        if (topList) {
          if (!reviews.length) {
            topList.innerHTML = rvcNoData('No performance reviews yet.');
          } else {
            var sorted = reviews.slice().sort(function (a, b) { return (Number(b.rating || 0) - Number(a.rating || 0)); }).slice(0, 5);
            var tHtml = '';
            sorted.forEach(function (r) {
              var e = byId[String(r.employee_id)];
              var nm = e ? fullName(e) : String(r.employee_id || '');
              var dp = e ? (e.department || '') : '';
              var rt = r.rating != null ? String(r.rating) : '—';
              tHtml += '<div style="display:flex;align-items:center;justify-content:space-between;padding:10px 0;border-bottom:1px solid rgba(128,128,128,.25);">' +
                '<div style="display:flex;align-items:center;gap:10px;min-width:0;">' +
                '<div style="width:36px;height:36px;border-radius:50%;background:#e0e7ff;color:#1e40af;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:13px;flex-shrink:0;">' + rvcEsc(initialsOf(nm)) + '</div>' +
                '<div style="min-width:0;"><div style="font-weight:600;font-size:14px;">' + rvcEsc(nm) + '</div>' +
                '<div style="font-size:12px;opacity:.7;">' + rvcEsc(dp) + '</div></div></div>' +
                '<span style="font-weight:700;font-size:14px;font-family:monospace;">' + rvcEsc(rt) + '</span></div>';
            });
            topList.innerHTML = tHtml;
          }
        }
        /* RV-C (mobile performance): the phone page's cycle card
         * names a fictional Q2 2025 cycle. Fill it from the latest
         * live review cycle (the API returns created_at DESC, so
         * cycles[0] is the newest) or the honest empty state;
         * progress is reviews ÷ employees. The light page carries
         * a separate pct element, which selects its 'N of M
         * Completed' wording; the dark page uses 'N / M (P%)'. */
        try {
          var cycM = cycles.length ? cycles[0] : null;
          setTextById('hrms-perf-m-cycle', cycM ? (cycM.name || '') : 'No review cycle yet.');
          setTextById('hrms-perf-m-cycle-dates', cycM ? ((cycM.period || '') + (cycM.frequency ? ' • ' + cycM.frequency : '')) : '—');
          setTextById('hrms-perf-m-cycle-status', cycM ? (cycM.status || '—') : '—');
          setTextById('hrms-perf-m-cycle-count', fmtNum(emps.length) + ' Employees');
          var pctM = emps.length ? Math.round(100 * reviews.length / emps.length) : 0;
          var progEl = document.getElementById('hrms-perf-m-progress');
          if (progEl) {
            progEl.textContent = document.getElementById('hrms-perf-m-progress-pct')
              ? fmtNum(reviews.length) + ' of ' + fmtNum(emps.length) + ' Completed'
              : fmtNum(reviews.length) + ' / ' + fmtNum(emps.length) + ' (' + pctM + '%)';
          }
          setTextById('hrms-perf-m-progress-pct', pctM + '%');
          var barM = document.getElementById('hrms-perf-m-progress-bar');
          if (barM) barM.style.width = pctM + '%';
        } catch (_) {}
      } catch (_) {}
      try {
        findButtonsExact('Launch Review Cycle').forEach(function (btn) {
          var container = formContainerOf(btn);
          if (!container || !container.querySelector('input,select,textarea')) return;
          if (!(IS_HR_ADMIN || IS_MANAGER)) { btn.style.display = 'none'; return; }
          btn.addEventListener('click', function (e) {
            try {
              e.preventDefault();
              var payload = {
                name: fieldValue(fieldNearLabel(/cycle name/i, container)),
                frequency: fieldValue(fieldNearLabel(/review frequency|frequency/i, container)),
                period: fieldValue(fieldNearLabel(/start date/i, container))
              };
              if (!payload.name) { toast('Please enter a cycle name.'); return; }
              api('review-cycles', { method: 'POST', body: payload }).then(function () {
                toast('Review cycle created.'); window.location.reload();
              }).catch(function () { toast('Could not create the review cycle. Please try again.'); });
            } catch (_) {}
          });
        });
      } catch (_) {}
    }).catch(function () { warn('performance'); });
  }

  /* B1 (item 6): REAL HRMS settings, wired to /api/v1/hrms/settings
   * (company name, PF ceiling, ESI ceiling). The old mock only
   * disabled the E1 admin MFA/fleet buttons served here by mistake;
   * the template is now a real HRMS settings form (see the
   * hrms_settings templates). hr_admin edits; every other role gets
   * the same values read-only (inputs disabled, Save hidden). The
   * E1 MFA/fleet screen itself is untouched on disk
   * (static/hrms/dark/admin_security_settings) — it is simply no
   * longer served under /hrms/settings; see the report for where it
   * can be re-exposed if the fleet screen is ever wanted. */
  function wireSettings() {
    return api('settings').then(function (s) {
      try {
        var vals = s || {};
        function fill(labelRe, value) {
          try {
            var f = fieldNearLabel(labelRe);
            if (f) f.value = (value == null ? '' : String(value));
          } catch (_) {}
        }
        fill(/company(\s+name)?/i, vals.company);
        fill(/pf(\s+ceiling)?/i, vals.pf_ceiling);
        fill(/esi(\s+ceiling)?/i, vals.esi_ceiling);
        var editable = IS_HR_ADMIN;
        try {
          $$('input,select,textarea').forEach(function (f) {
            if (!editable) f.disabled = true;
          });
        } catch (_) {}
        var saveBtns = findButtonsExact('Save Settings').concat(findButtonsExact('Save'));
        saveBtns.forEach(function (btn) {
          if (!editable) { btn.style.display = 'none'; return; }
          btn.addEventListener('click', function (e) {
            try {
              e.preventDefault();
              var container = formContainerOf(btn) || document;
              var payload = {
                company: fieldValue(fieldNearLabel(/company(\s+name)?/i, container)),
                pf_ceiling: fieldValue(fieldNearLabel(/pf(\s+ceiling)?/i, container)),
                esi_ceiling: fieldValue(fieldNearLabel(/esi(\s+ceiling)?/i, container))
              };
              api('settings', { method: 'POST', body: payload }).then(function () {
                toast('Settings saved.');
              }).catch(function () { toast('Could not save settings. Please try again.'); });
            } catch (_) {}
          });
        });
        if (!editable && !document.getElementById('hrms-settings-readonly')) {
          var h = $$('h1') || $$('h2') || findHeading('Settings');
          if (h) {
            var note = document.createElement('p');
            note.id = 'hrms-settings-readonly';
            note.textContent = 'Read-only — only an HR admin can change these settings.';
            note.style.cssText = 'padding:10px 12px;margin:10px 0;border-radius:8px;font:13px/1.5 system-ui,sans-serif;' +
              (IS_DARK ? 'background:#1f2937;color:#fde68a;border:1px solid #374151;' : 'background:#fef3c7;color:#92400e;border:1px solid #fde68a;');
            if (h.parentElement) h.parentElement.insertBefore(note, h.nextSibling);
            else h.insertAdjacentElement('afterend', note);
          }
        }
      } catch (_) {}
    }).catch(function () { warn('settings'); });
  }

  /* B1 (item 3): Reports screen — live data only, composed from the
   * existing /api/v1/hrms/* endpoints (no new aggregate endpoint was
   * needed). Sections: headcount by department, today's attendance
   * (present / absent / on leave), leave balances for the year, and
   * the payroll-run summary (read-only; 2026-10 FINAL labelled as
   * such). Figures are role-scoped by the API itself: an employee
   * sees only their own rows, and the payroll section tells them it
   * is HR-admin only instead of showing run metadata. */
  function wireReports() {
    var today = todayISO();
    var month = currentMonth();
    var year = String(new Date().getFullYear());
    function setText(id, text) {
      try { var el = document.getElementById(id); if (el) el.textContent = text; } catch (_) {}
    }
    function fillTable(id, items, colMap, rowHook) {
      try {
        var el = document.getElementById(id);
        if (!el) return false;
        var table = el.tagName === 'TABLE' ? el : el.querySelector('table');
        if (!table) return false;
        return replaceTableRows(table, items, colMap, rowHook);
      } catch (_) { return false; }
    }
    setText('hrms-reports-date', 'Live figures from the HRMS API — ' + today);
    var jobs = [
      getEmployees().catch(function () { return []; }),
      apiList('attendance?month=' + encodeURIComponent(month)).catch(function () { return []; }),
      apiList('leaves').catch(function () { return []; }),
      api('settings').catch(function () { return null; }),
      apiList('payroll/runs').catch(function () { return null; })
    ];
    return Promise.all(jobs).then(function (parts) {
      try {
        var emps = parts[0] || [];
        var att = Array.isArray(parts[1]) ? parts[1] : [];
        var leaves = Array.isArray(parts[2]) ? parts[2] : [];
        var settings = parts[3] || {};
        var runs = parts[4];
        var byId = {};
        emps.forEach(function (e) { byId[String(e.id)] = e; });
        // Headcount by department (active employees only).
        var deptCounts = {};
        emps.forEach(function (e) {
          if (String(e.status || 'active') !== 'active') return;
          var d = e.department || 'Unassigned';
          deptCounts[d] = (deptCounts[d] || 0) + 1;
        });
        var deptRows = Object.keys(deptCounts).sort().map(function (d) {
          return { department: d, count: deptCounts[d] };
        });
        fillTable('hrms-rep-headcount', deptRows, {
          'department': function (r) { return r.department; },
          'employees|headcount|count': function (r) { return String(r.count); }
        });
        setText('hrms-rep-headcount-total', 'Total: ' + fmtNum(emps.filter(function (e) {
          return String(e.status || 'active') === 'active';
        }).length) + ' active employees in ' + fmtNum(Object.keys(deptCounts).length) + ' departments');
        // Attendance today: present / absent / on leave.
        var attToday = att.filter(function (r) { return r.date === today; });
        var presentIds = {};
        attToday.forEach(function (r) {
          if (r.status === 'present' || r.status === 'half') presentIds[String(r.employee_id)] = true;
        });
        var onLeaveIds = {};
        leaves.forEach(function (l) {
          if (String(l.status) === 'approved' && l.from_date <= today && l.to_date >= today) onLeaveIds[String(l.employee_id)] = true;
        });
        var present = 0, onLeave = 0, absent = 0;
        var attRows = [];
        emps.forEach(function (e) {
          if (String(e.status || 'active') !== 'active') return;
          var row = attToday.filter(function (r) { return String(r.employee_id) === String(e.id); })[0];
          var st = onLeaveIds[String(e.id)] ? 'On leave' : (presentIds[String(e.id)] ? 'Present' : 'Absent');
          if (st === 'Present') present++;
          else if (st === 'On leave') onLeave++;
          else absent++;
          attRows.push({ employee: fullName(e), clock_in: row ? (row.clock_in || '—') : '—',
            clock_out: row ? (row.clock_out || '—') : '—', status: st });
        });
        fillTable('hrms-rep-attendance', attRows, {
          'employee|name': function (r) { return r.employee; },
          'check-in|clock in': function (r) { return r.clock_in; },
          'check-out|clock out': function (r) { return r.clock_out; },
          'status': function (r) { return r.status; }
        });
        setText('hrms-rep-attendance-summary',
          'Today ' + today + ': ' + present + ' present, ' + absent + ' absent, ' + onLeave + ' on leave');
        // Leave balances: approved days taken this year per employee
        // and type, against the entitlement from /settings.
        var ent = settings.leave_entitlement || { CL: 12, SL: 12, EL: 15 };
        var used = {};
        leaves.forEach(function (l) {
          if (String(l.status) !== 'approved') return;
          if (String(l.from_date || '').slice(0, 4) !== year && String(l.to_date || '').slice(0, 4) !== year) return;
          var key = String(l.employee_id);
          used[key] = used[key] || { CL: 0, SL: 0, EL: 0 };
          if (used[key][l.leave_type] != null) used[key][l.leave_type] += Number(l.days || 0);
        });
        var balRows = emps.filter(function (e) {
          return String(e.status || 'active') === 'active';
        }).map(function (e) {
          var u = used[String(e.id)] || { CL: 0, SL: 0, EL: 0 };
          return { employee: fullName(e),
            cl: (ent.CL - u.CL) + ' / ' + ent.CL, sl: (ent.SL - u.SL) + ' / ' + ent.SL,
            el: (ent.EL - u.EL) + ' / ' + ent.EL };
        });
        fillTable('hrms-rep-leaves', balRows, {
          'employee|name': function (r) { return r.employee; },
          'casual|\\bCL\\b': function (r) { return r.cl; },
          'sick|\\bSL\\b': function (r) { return r.sl; },
          'earned|annual|\\bEL\\b': function (r) { return r.el; }
        });
        setText('hrms-rep-leaves-note', 'Leave balances for ' + year + ' (balance / entitlement, approved leave only).');
        // Payroll runs: read-only summary. Employees get no run
        // metadata (403) — say so instead of showing an empty table.
        if (runs === null) {
          setText('hrms-rep-payroll-note', 'Payroll summary is available to HR admins, managers and auditors only.');
        } else {
          var runList = Array.isArray(runs) ? runs : [];
          var done = 0;
          var seq = Promise.resolve();
          var payRows = [];
          runList.forEach(function (run) {
            seq = seq.then(function () {
              return apiList('payroll/runs/' + encodeURIComponent(run.id) + '/payslips').catch(function () { return []; });
            }).then(function (slips) {
              var list = Array.isArray(slips) ? slips : [];
              var gross = 0, net = 0;
              list.forEach(function (p) { gross += Number(p.gross || 0); net += Number(p.net || 0); });
              payRows.push({ month: run.month, status: run.status + (String(run.status) === 'final' ? ' (FINAL)' : ''),
                count: String(list.length), gross: fmtMoney(gross), net: fmtMoney(net) });
              done++;
              if (done === runList.length) {
                fillTable('hrms-rep-payroll', payRows, {
                  'month': function (r) { return r.month; },
                  'status': function (r) { return r.status; },
                  'payslips|count': function (r) { return r.count; },
                  'gross': function (r) { return r.gross; },
                  'net': function (r) { return r.net; }
                });
              }
            });
          });
          if (!runList.length) setText('hrms-rep-payroll-note', 'No payroll runs yet.');
        }
      } catch (_) { warn('reports'); }
    }).catch(function () { warn('reports'); });
  }

  /* ------------------------------------------------------------------ */
  /* Init                                                                */
  /* ------------------------------------------------------------------ */
  function init() {
    try { if (applyStoredTheme()) return; } catch (_) {}
    try { applyTitle(); } catch (_) {}
    try { applyNav(); } catch (_) {}
    try { applyChrome(); } catch (_) {}
    try { wireQuickAction(); } catch (_) {}
    try { applyThemeToggle(); } catch (_) {}
    // I7 §5.6: hide Material Symbols ligature text when the icon font
    // itself failed to load (blocked CDN / offline). Runs on every HRMS
    // screen, not just dashboards.
    try { applySymbolFontFallback(); } catch (_) {}
    try { rvcFixStaleDates(); } catch (_) {}
    // Auth pages are never routed; if this script ever loads on one, the
    // slug will not be a known screen and nothing below runs.
    if (NAV_SLUGS.indexOf(SLUG) === -1) { try { applyRoleGating(); } catch (_) {} return; }
    try {
      if (SLUG === 'dashboard') { wireDashboard(); wireUpcomingHolidays(); }
      else if (SLUG === 'employees') { wireEmployees(); wireAddEmployeeSave(); }
      else if (SLUG === 'employee-profile') wireEmployeeProfile();
      else if (SLUG === 'attendance') wireAttendance();
      else if (SLUG === 'leave-management') wireLeave();
      else if (SLUG === 'recruitment') wireRecruitment();
      else if (SLUG === 'payroll') wirePayroll();
      else if (SLUG === 'performance') wirePerformance();
      else if (SLUG === 'settings') wireSettings();
      else if (SLUG === 'reports') wireReports();
      else if (SLUG === 'audit-events') wireAuditEvents();
    } catch (_) {}
    try { consumeQuickActionFlag(); } catch (_) {}
    try { applyRoleGating(); } catch (_) {}
    // Re-run the auditor backstop after async table rebuilds.
    try {
      setTimeout(function () { try { if (IS_AUDITOR) hideWriteButtons(); } catch (_) {} }, 1500);
    } catch (_) {}
  }

  // Compatibility shim for the previous 961-byte stub, which exposed
  // window.HRMS = {ctx, api}. Nothing in this file depends on it.
  try { window.HRMS = { ctx: CFG, api: api }; } catch (_) {}
  try { init(); } catch (e) { try { console.warn('[HRMS bridge] init failed'); } catch (_) {} }
})();
