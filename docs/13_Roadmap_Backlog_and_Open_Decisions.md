# 13. Roadmap, Backlog, and Open Decisions

## 13.1 Phased roadmap
### Phase 0 — Design and discovery
- Confirm IdP, existing mobile authentication, app inventory, device management, web-filter provider, remote-access provider, hosting, user count, legal/notice requirements.
- Agree roles, access matrix, performance budgets, retention, RPO/RTO.
- Build threat model and integration test plan.

### Phase 1 — Portal foundation
- Sign-in, session handling, app catalogue, user/group mapping, admin RBAC, audit.
- Integrate a small set of test apps with real SSO.
- Validate direct URL protection.

### Phase 2 — Requests and directory connector
- Employee requests, approvals, job queue, private connector in test AD DS.
- Group allowlist, idempotency, verification, expiry/revoke.
- Simulated web-filter adapter first; then vendor integration.

### Phase 3 — Device inventory and remote viewing
- Device inventory and health.
- Integrate maintained remote-access engine.
- Small senior-viewer role, view-only sessions, separate control privilege, no recording.
- Security review and audit/alert validation.

### Phase 4 — Performance and mobile token migration
- Browser performance budgets and load tests.
- Keep current mobile path until token migration passes pilot gates.
- Migrate using standard OIDC/OAuth flows and secure storage.

### Phase 5 — Production readiness
- Disaster recovery, runbooks, backups, monitoring, accessibility, penetration test, privacy review, phased rollout and rollback plan.

## 13.2 Priority backlog
P0: identity model, role matrix, app inventory, performance baseline, threat model, mock adapters.
P1: portal shell, app catalogue, SSO launch, audit.
P1: access request workflow and private connector test harness.
P1: device inventory and remote access integration design.
P2: web-category policy provider adapter and activity reports.
P2: mobile token migration.
P2: advanced analytics, notifications, optional Chrome Enterprise startup configuration.

## 13.3 Open decisions (must be answered before implementation)
1. Which corporate IdP is used today (Microsoft Entra ID, AD FS, Keycloak, other)?
2. Which AD DS version/domain/OU and lab environment will be used?
3. Which web-filter/SWG vendor is available and does it map AD groups?
4. Which remote access product is approved/licensed, or should candidates be evaluated?
5. What is the current mobile authentication flow and client type?
6. Expected users, concurrent users, apps, and geographic locations?
7. Where will the portal run, and what network path can the private connector use?
8. Which Chrome startup tabs are genuinely required? Use managed Chrome policy if startup tabs are needed.
9. Which IT roles should have broad device viewing/control scope, who approves IT role assignment, and what device boundaries apply?
10. What are the required audit retention, legal notice, RPO, and RTO?

## 13.4 Definition of done for design
- Stakeholders review and approve these requirements.
- Vendor choices and identity flows are documented.
- Threat model, role matrix, data dictionary, API contracts, and acceptance tests are approved.
- No production changes occur until a separate implementation plan, lab validation, and change approval are completed.
