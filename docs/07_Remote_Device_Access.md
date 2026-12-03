# 7. Remote Device Access and Live Screen Viewing

## 7.1 Scope
Enterprise One integrates a maintained remote-access engine. It does not implement its own VNC protocol. Initial scope should be company-managed Windows devices; add macOS/Linux after support, agent, and policy tests.

## 7.2 Roles and access
- IT Support: can view live screens of enrolled managed company devices as part of IT duties.
- Senior Remote Viewer: optional elevated role for broader or more sensitive device scope; IT screen viewing is not restricted to this group alone.
- Remote Controller: separate, narrower permission for keyboard/mouse control.
- Auditor: reads session audit records, not live screens.
- Platform Administrator: does not automatically receive view/control rights.

Require authentication, role-based authorization, short-lived session tickets, rate limits, session limits, and periodic entitlement reviews. Do not impose an arbitrary senior-only restriction on legitimate IT work. Scope device access according to assigned IT responsibilities.

## 7.3 Viewing behavior
- No per-session employee consent prompt is planned for viewing appropriately enrolled managed company devices, subject to applicable law, company policy, required employee notice, and platform constraints.
- Do not add hidden installation, stealth persistence, bypasses of OS security, or covert access to unmanaged/personal devices.
- Where supported, display a clear session indicator on the admin console and maintain transparent company device policy.
- Viewing is live only; no screen recording, screenshots, or keystroke capture as a standard feature.
- Session audit includes administrator, device, start/end, ticket/reason where required, permission mode, and outcome.
- Viewer must be view-only; keyboard/mouse input is disabled at the remote-access engine level, not merely hidden in the UI.

## 7.4 Security architecture
Browser → Enterprise One API → remote-access gateway → short-lived session → endpoint agent.
Prefer relay/gateway or outbound device connections. Do not expose VNC/RDP ports to the public internet. Use strong transport encryption, per-session authorization, certificate management, patching, and network segmentation.

## 7.5 Operational requirements
- Inventory records include device ID, assigned user, OS, agent version, last check-in, online status, support status, and remote-access eligibility.
- Block sessions to unregistered devices.
- Expire session tickets quickly and prevent reuse.
- Re-check authorization at session start; terminate sessions after role removal or device offboarding.
- Alert on unusual viewing volume, repeated denied attempts, or out-of-hours access where company policy defines it.
- Keep audit data separate from session media; do not store session media when recording is disabled.
- Maintain a break-glass process with strong MFA, reason, alerting, and retrospective review.

## 7.6 Acceptance tests
- An authorized IT Support user can view an enrolled managed device within their assigned IT scope.
- IT viewing is available according to assigned IT scope; unauthorized non-IT roles are denied.
- Viewer cannot send keyboard/mouse input.
- Removing the role blocks new sessions and terminates/revokes sessions according to the engine's capabilities.
- Expired or replayed session tickets fail.
- Offline or unenrolled device cannot be viewed.
- Session start/end and denial events appear in audit.
- No recording artifacts are created by the standard viewing path.
