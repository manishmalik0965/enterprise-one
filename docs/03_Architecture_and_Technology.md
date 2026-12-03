# 3. Architecture and Technology

## 3.1 Logical architecture
Employee browser/mobile
→ Enterprise One frontend
→ Backend API / policy services
→ Corporate IdP for authentication
→ Integration adapters:
- App catalogue / SSO launch
- Web-filtering/SWG
- Private AD DS connector
- Remote-access engine
- Device management / endpoint inventory
- Monitoring, notification, audit

PostgreSQL stores Enterprise One metadata, request state, role assignments, and audit references. It should not become a shadow password database. Redis or a queue may support short-lived cache and background jobs. Secrets belong in a secrets manager or protected deployment secret store.

## 3.2 Suggested technology
- Frontend: Next.js + TypeScript.
- Backend: NestJS + TypeScript, or an equivalent well-supported framework.
- Database: PostgreSQL.
- Background jobs: a durable queue with retry/dead-letter handling.
- API contract: OpenAPI.
- Identity: corporate IdP using OIDC/OAuth 2.0; SAML for legacy compatible apps.
- Telemetry: OpenTelemetry; metrics and dashboards via Prometheus-compatible tooling and Grafana; centralized structured logs.
- Deployment: Docker/Compose for an initial controlled deployment; evaluate Kubernetes only if scale, availability, and team maturity justify it.
- Remote access: integrate a maintained enterprise remote-access engine instead of inventing a new screen-streaming protocol.
- Web filtering: provider adapter; exact vendor selection is an open decision.

## 3.3 Trust boundaries
1. Public browser ↔ portal edge: TLS, rate limits, secure cookies.
2. Portal ↔ IdP: trusted issuer, exact redirect URI allowlist, state/nonce checks.
3. Cloud/control plane ↔ private connector: connector-initiated outbound TLS/mTLS or approved private network, signed jobs, short expiry.
4. Connector ↔ AD DS: internal secure LDAP/Kerberos path and delegated rights only.
5. Admin browser ↔ remote access gateway: MFA, RBAC, short-lived session tickets.
6. Portal ↔ web-filtering provider: secret-managed API credentials and scoped permissions.

## 3.4 Deployment environments
- Development: mock IdP, mock AD DS adapter, simulated web-filter provider, test remote-access environment.
- Staging: isolated test directory and test devices; synthetic users; production-like performance tests.
- Production: approved identity, directory, web-filter, remote access and monitoring integrations; backups; incident runbooks; change control.

## 3.5 Key architectural rule
The portal is the control plane and launchpad. Actual apps, the IdP, the web-filtering system, and remote-access engine enforce their own security boundaries. Hiding an app tile is not authorization.
