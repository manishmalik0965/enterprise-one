# 9. Current Mobile Access and Planned Token Transition

## 9.1 Goal
Keep the current supported mobile experience working while introducing a secure token-based API/session design. The exact current mobile mechanism is not yet specified, so migration must begin with discovery rather than assuming a token format or client.

## 9.2 Recommended design
- Use the corporate IdP and standard OIDC/OAuth 2.0 flows.
- For native mobile apps, use Authorization Code Flow with PKCE in the system browser, not an embedded password form.
- API access tokens should be short-lived and audience-scoped.
- Refresh-token rotation/reuse detection may be used if supported by the IdP and client architecture.
- Keep tokens in OS-protected secure storage (Keychain/Keystore) for native apps.
- For browser portal sessions, prefer secure HttpOnly cookies or the IdP's supported browser session; do not place long-lived secrets in localStorage.
- Never hard-code production tokens, signing keys, client secrets, or API keys in frontend code, app bundles, repositories, or logs.
- Use least-privilege scopes and validate issuer, audience, signature, expiry, and permissions on every API.
- Support revocation, logout, key rotation, and token expiry.
- Do not invent a custom JWT format or use a static token as a substitute for user authentication.

## 9.3 Staged migration
1. Inventory the current mobile authentication flow and all API clients.
2. Add a versioned authentication adapter and test IdP configuration in staging.
3. Add token validation to APIs while retaining the current mobile path behind a controlled compatibility layer.
4. Migrate one test client and verify refresh/expiry/logout/revocation.
5. Roll out to a pilot group and monitor auth errors and latency.
6. Migrate remaining clients; set a published deprecation date.
7. Disable the old path only after adoption metrics and rollback readiness meet the release gate.

## 9.4 Acceptance tests
- Expired, malformed, wrong-audience, wrong-issuer, and revoked tokens are rejected.
- Tokens and secrets never appear in logs.
- Mobile sign-in and refresh work on supported OS versions.
- Logout revokes or invalidates sessions according to IdP capabilities.
- Old and new flows coexist during the approved migration window.
- Performance remains within target budgets.
