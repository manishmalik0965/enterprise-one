# 6. Private AD DS Connector Specification (Option B)

## 6.1 Purpose
A connector service runs inside the private company network and performs tightly controlled directory tasks after an approved Enterprise One workflow. It is not a general-purpose remote shell or arbitrary LDAP proxy.

## 6.2 Network design
- Connector initiates outbound TLS/mTLS connection to the control plane or approved message broker.
- No inbound public connection to domain controllers.
- Do not expose LDAP/LDAPS, SMB, WinRM, RDP, or connector admin ports publicly.
- Connector talks to AD DS over approved internal secure protocols.
- Pin/validate service identity and certificates; rotate credentials and certificates.

## 6.3 Service identity and permissions
- Use a dedicated service identity, not a Domain Admin account.
- Delegate read rights for only the required OUs/attributes.
- Delegate write rights only on a named allowlist of groups and only for membership operations required by the workflow.
- Block changes to privileged groups, protected admin accounts, domain admins, and arbitrary OUs.
- Store credentials in a protected OS/service secret store and rotate them.

## 6.4 Job contract
Each task should contain:
- `job_id`, `idempotency_key`, `issued_at`, `expires_at`, `request_id`
- actor/approver references and approval decision reference
- target user immutable directory identifier
- operation: `read_user`, `add_allowlisted_group`, `remove_allowlisted_group`, `verify_membership`
- allowlisted group identifier, not a free-form distinguished name from a user
- correlation ID and policy/provider action reference
- signed envelope or authenticated transport metadata

Connector validation:
1. Authenticate the control plane.
2. Validate signature/certificate and expiry.
3. Reject duplicate job IDs/idempotency keys already completed.
4. Re-check approval and allowed operation.
5. Resolve target user from immutable ID; never trust display name alone.
6. Confirm group is on local allowlist.
7. Apply only the requested scoped operation.
8. Read back membership and verify result.
9. Return structured status and audit event.
10. Retry transient failures with bounded exponential backoff; send persistent failures to dead-letter handling.

## 6.5 Suggested connector states
`received → validated → executing → verifying → succeeded`
Failure states: `rejected`, `retry_wait`, `failed`, `expired`, `duplicate`.

## 6.6 Synchronization
Read only the attributes needed for app assignments and requests. Prefer immutable object IDs/SIDs for identity matching. Define a delta-sync cursor, full-reconciliation schedule, disabled-account handling, deleted-user handling, and conflict resolution. Do not copy passwords or unnecessary personal attributes into Enterprise One.

## 6.7 Audit and emergency stop
Log actor, approver, target user ID, group ID, operation, job ID, before/after state, result, timestamp, connector identity, and correlation ID. Protect logs from tampering. Provide a connector kill switch and certificate/key revocation procedure. Do not log secrets.

## 6.8 Failure safety
If AD DS is unreachable, queue/retry safe jobs and report pending/failure. If provider policy sync fails after group change, either execute a defined compensating rollback or keep the request in a clearly visible incomplete state and alert an operator. The rollback decision must be explicit per integration and tested.
