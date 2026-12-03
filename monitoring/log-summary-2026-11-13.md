# E1 + HRMS log summary — 2026-11-13

Window: last 24 hours (since 2026-11-12T19:35:29+00:00 UTC). Generated 2026-11-13T19:35:29+00:00 UTC.

## Totals

- Total error lines: **12**
- journal_enterprise-one.service_errors: 0
- journal_enterprise-one.service_lines: 2
- journal_hrms.service_errors: 0
- journal_hrms.service_lines: 1
- nginx_crm_error_lines: 12
- nginx_crm_warn_lines: 0
- nginx_global_error_lines: 0
- nginx_global_warn_lines: 111

## Top errors (by normalized message)

### 1. x3 — [other-vhost] [error] <pid>: *<conn> connect() failed (111: Connection refused) while connecting to upstream, client: <ip>, server: crm.knkptravels.com, request: "GET /api/bookings/recent-updates HTTP/2.0", upstrea

- Sources: nginx:crm (other-vhost) x3
- Example:

```
2026/11/13 17:17:27 [error] 597181#597181: *209480 connect() failed (111: Connection refused) while connecting to upstream, client: 183.83.156.161, server: crm.knkptravels.com, request: "GET /api/bookings/recent-updates HTTP/2.0", upstream: "http://127.0.0.1:3040/api/bookings/recent-updates", host: "crm.knkptravels.com", referrer: "https://crm.knkptravels.com/bookings/new"
```

### 2. x2 — [other-vhost] [error] <pid>: *<conn> connect() failed (111: Connection refused) while connecting to upstream, client: <ip>, server: crm.knkptravels.com, request: "GET /api/database/health HTTP/2.0", upstream: "http

- Sources: nginx:crm (other-vhost) x2
- Example:

```
2026/11/13 17:17:27 [error] 597181#597181: *209480 connect() failed (111: Connection refused) while connecting to upstream, client: 183.83.156.161, server: crm.knkptravels.com, request: "GET /api/database/health HTTP/2.0", upstream: "http://127.0.0.1:3040/api/database/health", host: "crm.knkptravels.com", referrer: "https://crm.knkptravels.com/bookings/new"
```

### 3. x2 — [other-vhost] [error] <pid>: *<conn> connect() failed (111: Connection refused) while connecting to upstream, client: <ip>, server: crm.knkptravels.com, request: "GET /api/work/status HTTP/2.0", upstream: "http://<

- Sources: nginx:crm (other-vhost) x2
- Example:

```
2026/11/13 17:17:27 [error] 597181#597181: *209480 connect() failed (111: Connection refused) while connecting to upstream, client: 183.83.156.161, server: crm.knkptravels.com, request: "GET /api/work/status HTTP/2.0", upstream: "http://127.0.0.1:3040/api/work/status", host: "crm.knkptravels.com", referrer: "https://crm.knkptravels.com/bookings/new"
```

### 4. x2 — [other-vhost] [error] <pid>: *<conn> connect() failed (111: Connection refused) while connecting to upstream, client: <ip>, server: crm.knkptravels.com, request: "GET /api/breaks/status HTTP/2.0", upstream: "http:/

- Sources: nginx:crm (other-vhost) x2
- Example:

```
2026/11/13 17:17:27 [error] 597181#597181: *209480 connect() failed (111: Connection refused) while connecting to upstream, client: 183.83.156.161, server: crm.knkptravels.com, request: "GET /api/breaks/status HTTP/2.0", upstream: "http://127.0.0.1:3040/api/breaks/status", host: "crm.knkptravels.com", referrer: "https://crm.knkptravels.com/bookings/new"
```

### 5. x1 — [other-vhost] [error] <pid>: *<conn> connect() failed (111: Connection refused) while connecting to upstream, client: <ip>, server: crm.knkptravels.com, request: "GET /api/work/team HTTP/2.0", upstream: "http://<ip

- Sources: nginx:crm (other-vhost) x1
- Example:

```
2026/11/13 19:30:26 [error] 617510#617510: *224866 connect() failed (111: Connection refused) while connecting to upstream, client: 183.83.156.161, server: crm.knkptravels.com, request: "GET /api/work/team HTTP/2.0", upstream: "http://127.0.0.1:3040/api/work/team", host: "crm.knkptravels.com", referrer: "https://crm.knkptravels.com/bookings/edit/9eff0aa9-d28a-41fd-a68e-da8f15b2be01"
```

### 6. x1 — [other-vhost] [error] <pid>: *<conn> connect() failed (111: Connection refused) while connecting to upstream, client: <ip>, server: crm.knkptravels.com, request: "GET /api/breaks/active HTTP/2.0", upstream: "http:/

- Sources: nginx:crm (other-vhost) x1
- Example:

```
2026/11/13 19:30:26 [error] 617510#617510: *224866 connect() failed (111: Connection refused) while connecting to upstream, client: 183.83.156.161, server: crm.knkptravels.com, request: "GET /api/breaks/active HTTP/2.0", upstream: "http://127.0.0.1:3040/api/breaks/active", host: "crm.knkptravels.com", referrer: "https://crm.knkptravels.com/bookings/edit/9eff0aa9-d28a-41fd-a68e-da8f15b2be01"
```

### 7. x1 — [other-vhost] [error] <pid>: *<conn> connect() failed (111: Connection refused) while connecting to upstream, client: <ip>, server: crm.knkptravels.com, request: "GET /api/notifications HTTP/2.0", upstream: "http:/

- Sources: nginx:crm (other-vhost) x1
- Example:

```
2026/11/13 19:30:26 [error] 617510#617510: *224866 connect() failed (111: Connection refused) while connecting to upstream, client: 183.83.156.161, server: crm.knkptravels.com, request: "GET /api/notifications HTTP/2.0", upstream: "http://127.0.0.1:3040/api/notifications", host: "crm.knkptravels.com", referrer: "https://crm.knkptravels.com/bookings/edit/9eff0aa9-d28a-41fd-a68e-da8f15b2be01"
```

