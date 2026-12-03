# 5. Web Category Policies and Access Requests

## 5.1 Admin capabilities
- Create policies for category: allow, block, warn, or time-limit where provider supports it.
- Assign policy to a user, AD DS group, device group, or department.
- Set priority, business reason, approver, start/end time, and exception scope.
- Preview conflicts and show effective policy before publishing.
- Emergency deny policy takes precedence over ordinary allow rules.
- Use an explicit, documented conflict-resolution order; high-risk categories should not be accidentally allowed by a broad rule.
- View policy changes, sync status, affected users, and rollback action.

## 5.2 Employee request form
Fields: category, business reason, requested duration, relevant application/site if needed, manager, and acknowledgement of company policy. Do not allow the employee to pick arbitrary AD groups.

Example request states:
`draft → submitted → pending_approval → approved → provisioning → verifying → active`
Other states: `rejected`, `failed`, `expired`, `revocation_pending`, `revoked`, `cancelled`.

## 5.3 Enforcement integration
AD DS group membership is an input to policy only if the selected web-filter provider is configured to map that group to a category policy. AD DS itself does not filter websites. The provider adapter must support the required identity/group mapping and policy propagation; otherwise use the provider's supported API or endpoint agent.

## 5.4 Activity visibility and privacy
Prefer category-level events: destination/domain or category, allow/block decision, policy ID, timestamp, device/user identifier, and bytes/session metadata if supported and justified. A domain event does not prove a person watched a video or played a game.

Search query text and clicked search results are not universally visible. HTTPS, application design, browser privacy controls, and TLS encryption limit what network systems can see. TLS inspection or browser extensions require separate security, legal, and employee-notice review. Default to category/domain-level metadata, not private messages, keystrokes, passwords, or page content.

## 5.5 Expiry and revocation
Every temporary grant has an end time. A scheduler creates an idempotent revocation job, connector removes the scoped membership, provider updates effective policy, and the system verifies removal. If a dependency fails, show `revocation_pending` and alert; do not report success falsely.
