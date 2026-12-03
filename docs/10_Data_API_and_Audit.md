# 10. Data Model, API Contracts, and Audit

## 10.1 Core entities
- `User`: internal ID, directory immutable ID, display name, department reference, account status, timestamps.
- `Device`: ID, asset tag, assigned user ID, OS, enrollment status, agent version, last check-in, remote eligibility.
- `Application`: ID, name, launch URL, SSO type, owner, status, support link.
- `AppAssignment`: user/group/application references, source, validity interval.
- `AccessRequest`: requester, category, reason, requested interval, state, approver, decision timestamp.
- `Approval`: request ID, approver ID, decision, reason, timestamp.
- `ProvisioningJob`: job ID, request ID, idempotency key, action, target immutable user ID, allowlisted group ID, status, retry count.
- `CategoryPolicy`: policy ID, category, action, priority, target scope, start/end, provider reference, version.
- `RemoteSessionAudit`: session ID, admin ID, device ID, mode (`view`/`control`), start/end, reason/ticket reference, result, correlation ID. Store no screen content.
- `AuditEvent`: actor, action, target, timestamp, result, correlation ID, minimal before/after metadata.
- `IntegrationHealth`: integration ID, status, last success, latency, last error code.
- `TokenClient`: registered client ID, allowed grant/redirect configuration, scopes, status; never store plaintext bearer tokens.

## 10.2 Example API shape (illustrative, not implemented)
- `GET /api/v1/apps`
- `POST /api/v1/access-requests`
- `GET /api/v1/access-requests/{id}`
- `POST /api/v1/access-requests/{id}/decision`
- `GET /api/v1/devices`
- `POST /api/v1/devices/{id}/remote-sessions` — senior viewer role required
- `POST /api/v1/remote-sessions/{id}/end`
- `GET /api/v1/audit-events`
- `GET /api/v1/integrations/health`

All state-changing endpoints require authentication, authorization, input validation, rate limits, audit events, and idempotency where retries are possible. Remote session endpoints must issue short-lived tickets and never expose raw endpoint credentials.

## 10.3 Audit event fields
`event_id`, `timestamp`, `actor_type`, `actor_id`, `action`, `target_type`, `target_id`, `result`, `reason_code`, `correlation_id`, `source_service`, and limited before/after state. Never store passwords, raw access/refresh tokens, session cookies, private key material, or screen recordings.

## 10.4 Retention
Retention duration must be set by policy and legal review. Use separate retention periods for security events, access-request records, device metadata, and remote-session metadata. Restrict audit search access and log access to the logs themselves. Support export for approved audits.
