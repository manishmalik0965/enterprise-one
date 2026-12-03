# 4. Identity, SSO, RBAC, and Sessions

## 4.1 Authentication
Use the company identity provider as the source of authentication. Prefer OIDC for modern apps and SAML for supported legacy apps. AD DS can be a directory source for an IdP but is not by itself a universal web SSO solution.

Validate issuer, audience, signature, state, nonce, redirect URI, token expiry, and authorized tenant. Require MFA for administrators and all remote-view/control roles.

## 4.2 Roles (illustrative)
- Employee: view assigned app catalogue, submit/track requests.
- Approver: approve requests within assigned scope.
- IT Support: full IT operational access, including live viewing of enrolled managed company devices, within the organization's IT access policy.
- Senior Remote Viewer: optional elevated/support role for broader device scope or additional sensitive actions; not the only role allowed to view screens.
- Remote Controller: separate role for interactive keyboard/mouse control.
- Security Auditor: read audit records, no provisioning changes.
- Platform Administrator: configure platform integrations; no automatic remote-view permission.
- Service Connector: machine identity with narrowly scoped API permissions.

IT must not be artificially blocked from legitimate operational tasks. Grant IT the access needed for its duties through clearly defined IT roles and device scope. Keep authentication, audit, and session safeguards active; separate remote control from viewing where operationally appropriate. Review privileged access periodically.

## 4.3 Session design
- Use secure, HttpOnly, SameSite cookies for browser sessions where appropriate.
- Avoid storing long-lived access or refresh tokens in localStorage.
- Apply CSRF protection where cookie-based state-changing requests are used.
- Set idle and absolute session timeouts; privileged sessions should be shorter.
- Re-authenticate with MFA for sensitive operations, role changes, and remote control.
- Provide global session revocation and logout.
- Log security events without logging credentials or raw tokens.

## 4.4 Direct URL protection
Every protected app must be configured to enforce authorization itself or sit behind an access gateway. Direct URLs must redirect through SSO and then enforce app permissions. If an app has no SSO/access-control support, use a suitable gateway or network restriction; the portal alone cannot protect it.
