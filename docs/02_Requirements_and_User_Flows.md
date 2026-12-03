# 2. Requirements and User Flows

## 2.1 Functional requirements
- FR-001: Employee authenticates through the configured corporate IdP.
- FR-002: Portal shows only apps available to the signed-in user.
- FR-003: App launches use OIDC/OAuth 2.0, SAML, or a supported vendor integration as appropriate.
- FR-004: Direct access to protected apps is denied unless the app or gateway independently validates identity and authorization.
- FR-005: Employee can submit a web-category access request with reason and requested duration.
- FR-006: Approver can approve/reject with a reason.
- FR-007: Approved requests create a controlled provisioning job, not an unrestricted directory command.
- FR-008: Private connector validates the job and changes only allowlisted AD DS group membership.
- FR-009: Web-filtering integration applies the corresponding category policy; AD DS membership alone is not web filtering.
- FR-010: System verifies the resulting state before marking a request active.
- FR-011: Temporary access expires and is revoked automatically.
- FR-012: Device inventory displays enrollment, OS, online state, last contact, and support status.
- FR-013: Authorized IT personnel can start live screen viewing of enrolled managed devices; access is granted through the IT access model, not limited to a small senior-only group.
- FR-014: Remote control is a distinct capability with its own policy and audit trail; the company may grant it broadly to IT roles or restrict it according to its approved operational model.
- FR-015: Screen recording and keystroke capture are disabled by default and are not required features.
- FR-016: Audit records capture important authentication, policy, provisioning, and remote-session events.
- FR-017: Performance telemetry measures portal navigation, app launch, API latency, and browser startup behavior.
- FR-018: Existing mobile access remains supported until the token transition passes release gates.
- FR-019: Admins can revoke sessions and remove access.
- FR-020: System degrades safely when a downstream integration is unavailable.

## 2.2 Non-functional requirements
- Security: least privilege, MFA for privileged roles, TLS, secrets manager, secure cookie/session design.
- Performance: meet the budgets in document 08; do not promise zero latency.
- Reliability: retries with limits, queues, idempotency keys, clear job status.
- Privacy: transparent company-device policy, data minimization, role-based visibility, retention rules.
- Accessibility: keyboard navigation, screen-reader labels, readable contrast.
- Maintainability: documented APIs, integration adapters, automated tests, versioned configuration.
- Observability: metrics, logs, traces, alerts, correlation IDs.
- Portability: containerized services where appropriate; avoid premature Kubernetes unless scale/operations require it.

## 2.3 User flow — sign-in and app launch
1. User opens Enterprise One.
2. Portal redirects to corporate IdP.
3. IdP authenticates user and returns a validated sign-in response.
4. Portal resolves roles and app assignments.
5. User clicks an app tile.
6. Portal redirects to the app's supported SSO endpoint or access gateway.
7. App/gateway independently checks identity and authorization.
8. Failed authorization shows a helpful error and creates a security event.

## 2.4 User flow — web category request
1. Employee selects a category, purpose, and requested end date.
2. System checks policy and whether the category is requestable.
3. Correct manager/security approver receives a task.
4. On approval, a provisioning job is queued.
5. Connector checks job signature, expiry, user, group allowlist, and idempotency.
6. Connector updates approved AD DS membership.
7. Web-filtering adapter synchronizes/applies the rule.
8. System verifies policy propagation.
9. Request becomes active only after verification; otherwise it remains pending/failed with a reason.
10. At expiry, a revocation job removes temporary membership and verifies the resulting policy.

## 2.5 User flow — live screen view
1. Authorized IT staff member signs in with MFA.
2. Administrator selects an enrolled, online managed device.
3. Backend checks current role, device scope, session limits, and policy.
4. Remote-access engine creates a short-lived session.
5. Viewer opens with view-only rights; no employee consent prompt is planned for viewing, subject to policy/legal requirements.
6. Audit records start, end, actor, target device, reason/ticket where configured, and result.
7. Session expires or administrator disconnects.
8. Remote-control permission is checked independently if a control session is requested.

## 2.6 Out-of-scope
- Continuous screen recording or keylogging.
- Covert access to personal/unmanaged devices.
- Universal extraction of search queries or private app content.
- Unrestricted arbitrary AD DS group changes.
- Exposing LDAP, RDP, or VNC ports directly to the public internet.
- Guaranteeing instant loading for every external website or app.
