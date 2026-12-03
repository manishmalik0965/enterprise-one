# 12. Testing, Operations, and Recovery

## 12.1 Test layers
- Unit: policy resolution, expiry calculations, role checks, token validation.
- Integration: IdP, AD DS connector, web-filter adapter, remote-access engine, notifications.
- Contract: OpenAPI schemas and provider adapter responses.
- End-to-end: sign-in → app launch; request → approval → provisioning → verify → expiry.
- Security: access-control matrix, session fixation, CSRF, token misuse, replayed connector job, privilege escalation.
- Performance: cold/warm browser, concurrent sign-ins, app catalogue rendering, API latency, mobile auth.
- Resilience: IdP/provider/AD DS outage, queue backlog, connector offline, retry storms, database failover.
- Privacy: verify no recording artifacts or keylogging, role-limited activity search, retention deletion.

## 12.2 Monitoring dashboard
Show:
- Portal availability and latency.
- Sign-in success/failure and IdP latency.
- App launch redirect latency and failure counts.
- API p50/p95/p99.
- Queue depth, job age, retries, dead-letter count.
- AD DS connector heartbeat and last successful sync.
- Web-filter provider sync latency and policy verification failures.
- Remote session start failures, denied attempts, unusual volume.
- Device online/agent version distribution.
- Database saturation, memory, CPU, disk, certificate expiry, backup age.

Do not place passwords, tokens, private query contents, or screen images into observability logs.

## 12.3 Incident runbooks
- Connector compromise: disable connector identity/certificate, stop job consumption, preserve audit, investigate, rotate credentials, validate directory changes.
- Unauthorized remote view: terminate sessions, revoke role/tickets, preserve metadata audit, notify security lead, follow incident policy.
- Web policy sync failure: pause new grants if needed, show pending state, alert owner, retry boundedly, reconcile effective policy.
- Token signing/IdP incident: disable affected clients/keys as appropriate, revoke sessions, rotate keys with staged validation.
- Portal performance regression: compare release baseline, disable noncritical feature flags, rollback deployment, preserve telemetry.
- Database failure: restore from tested backups and reconcile queued jobs idempotently.

## 12.4 Backup and recovery
Set RPO/RTO targets after business impact analysis. Back up database/configuration and audit data according to approved retention. Test restores in staging. Keep secrets outside database backups where feasible and protect backups with encryption and access control. Reconcile integrations after recovery rather than blindly replaying every job.
