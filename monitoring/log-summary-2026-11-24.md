# E1 + HRMS log summary — 2026-11-24

Window: last 24 hours (since 2026-11-23T05:15:02+00:00 UTC). Generated 2026-11-24T05:15:02+00:00 UTC.

## Totals

- Total error lines: **216**
- journal_enterprise-one.service_errors: 0
- journal_enterprise-one.service_lines: 20
- journal_hrms.service_errors: 3
- journal_hrms.service_lines: 27
- nginx_crm_error_lines: 213
- nginx_crm_warn_lines: 0
- nginx_global_error_lines: 0
- nginx_global_warn_lines: 52

## Top errors (by normalized message)

### 1. x211 — [enterprise] [error] <pid>: *<conn> FastCGI sent in stderr: "PHP message: PHP Warning: Undefined array key "REQUEST_SCHEME" in /srv/clients/itop/web/env-production/combodo-hybridauth/src/HybridAuthLoginExtension.p

- Sources: nginx:crm (enterprise) x211
- Example:

```
2026/11/24 00:20:26 [error] 2066257#2066257: *26332 FastCGI sent in stderr: "PHP message: PHP Warning:  Undefined array key "REQUEST_SCHEME" in /srv/clients/itop/web/env-production/combodo-hybridauth/src/HybridAuthLoginExtension.php on line 109" while reading response header from upstream, client: 127.0.0.1, server: enterprise.knkptravels.com, request: "GET /it/pages/UI.php HTTP/2.0", upstream: "fastcgi://127.0.0.1:17000", host: "enterprise.knkptravels.com"
```

### 2. x2 — [enterprise] [error] <pid>: *<conn> openat() "/home/crm/htdocs/enterprise.knkptravels.comindex.php" failed (2: No such file or directory), client: <ip>, server: enterprise.knkptravels.com, request: "GET /it//api/m

- Sources: nginx:crm (enterprise) x2
- Example:

```
2026/11/24 00:23:21 [error] 2066253#2066253: *26456 openat() "/home/crm/htdocs/enterprise.knkptravels.comindex.php" failed (2: No such file or directory), client: 104.22.195.35, server: enterprise.knkptravels.com, request: "GET /it//api/messages?uuid[bdd]=B5BD8AEE-DF26-7AF6-5DAC-752D1060AAB2&uuid[file]=04268A79-DF63-D912-30D7-65AB9584FC00&uuid[user]=1&callback=jQuery37102755647571430374_1795476200132&_=1795476200133 HTTP/2.0", host: "enterprise.knkptravels.com", referrer: "https://enterprise.knkptravels.com/it/pages/UI.php"
```

### 3. x1 — Traceback (most recent call last):

- Sources: hrms.service x1
- Example:

```
Nov 23 14:16:33 vmi3720526 python3[1765737]: Traceback (most recent call last):
```

### 4. x1 — psycopg2.OperationalError: connection to server at "<ip>", port <n> failed: Connection refused

- Sources: hrms.service x1
- Example:

```
Nov 23 14:16:33 vmi3720526 python3[1765737]: psycopg2.OperationalError: connection to server at "127.0.0.1", port 5432 failed: Connection refused
```

### 5. x1 — hrms.service: Failed with result 'exit-code'.

- Sources: hrms.service x1
- Example:

```
Nov 23 14:16:33 vmi3720526 systemd[1]: hrms.service: Failed with result 'exit-code'.
```

