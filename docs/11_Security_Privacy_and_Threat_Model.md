# 11. Security, Privacy, and Threat Model

## 11.1 Threats and mitigations
- Stolen admin session → MFA, short session lifetime, device/session revocation, step-up authentication.
- Unauthorized remote viewing → IT-role authorization, device scope, MFA, short-lived session tickets, immutable audit, alerting; do not restrict legitimate IT support arbitrarily.
- View permission accidentally enables control → enforce view-only mode in the remote engine, separate control role and test.
- Compromised connector → outbound-only trust, least privilege, allowlisted groups, signed/expiring jobs, kill switch, restricted host.
- Malicious/duplicate provisioning job → signature, expiry, approval reference, idempotency, allowlist, verification.
- Direct app URL bypass → app-level SSO/authz or access gateway, not portal tile hiding.
- API abuse → schema validation, rate limits, scopes, WAF where appropriate, secret rotation.
- Token theft → short TTL, secure storage, PKCE, no frontend secrets, revoke/rotate.
- Performance outage in integration → queues, bounded retries, circuit breakers, clear degraded status.
- Over-collection of employee activity → data minimization, category-level defaults, disclosed scope, access control, retention.
- Remote gateway exposed publicly → no raw VNC/RDP exposure, secure gateway, segmentation, patching.
- Privileged insider misuse → separation of duties, alerts, periodic access reviews, documented investigations.

## 11.2 Privacy guardrails
- Written company policy and employee notice before deploying device and web telemetry.
- Define legitimate purposes, data categories, access, retention, review process, and employee rights with qualified counsel/HR/security.
- Do not collect keystrokes, passwords, personal messages, or screen content as background telemetry.
- Live screen viewing can expose sensitive information; restrict to named senior admins and legitimate support/security purposes.
- Viewing without per-session consent prompt is a product requirement, not a blanket legal conclusion. Required notices or platform restrictions still apply.
- Use managed-device scope and avoid personal devices unless separately assessed, disclosed, and approved.
- Restrict who can query employee web activity; log every privileged search.
- Review applicable Indian law and any other jurisdictions where employees/devices are located before deployment.

## 11.3 Security release gate
No production rollout until: threat model reviewed, roles approved, connector least privilege verified, IdP and redirect URIs tested, secrets managed, remote view-only behavior tested, audit/alerting verified, privacy policy approved, backups and incident runbooks tested, and rollback rehearsed.
