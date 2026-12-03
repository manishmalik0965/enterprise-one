# 1. Product Brief and Beginner Glossary

## 1.1 Product vision
Enterprise One provides one secure front door for employees and one controlled operations console for IT. It combines:
- Single sign-on (SSO) launchpad for approved business applications.
- Application catalogue and access requests.
- Web-category policy requests and enforcement integrations.
- Private Active Directory Domain Services (AD DS) connector for approved user/group operations.
- Device inventory and live remote support access.
- Operational health, audit trails, alerts, and reporting.
- Mobile-friendly current access, with a planned migration to token-based authentication.

## 1.2 What Enterprise One is not
It is not itself a magic lock for every app. Each protected app must use the company identity provider, SSO, an access gateway, or network controls. Otherwise a user may still reach the app directly.
It is not a universal spy tool. Device and web visibility depend on lawful, disclosed, supported endpoint and network integrations.
It is not a replacement for AD DS, an identity provider, endpoint management, a web security gateway, or a remote-access engine. It coordinates those systems.

## 1.3 Beginner glossary
- **Portal:** The main website employees open to find company tools.
- **Authentication:** Checking who you are, usually with a password, MFA, or passkey.
- **Authorization:** Checking what you are allowed to do.
- **SSO:** Sign in once, then open compatible applications without repeatedly entering credentials.
- **Identity provider (IdP):** The system that signs users in and issues identity assertions/tokens, such as Microsoft Entra ID or another corporate IdP.
- **AD DS:** Microsoft Active Directory Domain Services; stores directory accounts, computers, and groups. It does not by itself filter websites.
- **Group:** A named set of users or devices used to assign access or policy.
- **Connector/agent:** A small service that securely links Enterprise One to a private or managed system.
- **API:** A defined way for software systems to exchange requests and responses.
- **Access token:** A short-lived credential presented to an API to prove the caller has certain rights.
- **Refresh token:** A credential used to obtain a new access token. It must be protected carefully and may be unavailable in some browser-only flows.
- **VNC:** A family of remote desktop protocols/tools for viewing or controlling a screen. VNC alone is not a complete enterprise security design.
- **Web filtering/SWG:** A secure web gateway or equivalent product that applies allow/block rules to web destinations.
- **Audit log:** A protected record of security-relevant actions.
- **Latency:** The delay between asking for something and seeing the result.
- **SLO:** A measurable reliability/performance goal.
- **Idempotency:** Repeating the same request does not accidentally perform the action twice.
- **MFA:** Multi-factor authentication, such as a password plus an authenticator or security key.

## 1.4 Primary personas
1. Employee: opens apps, requests access, sees request status.
2. Approver/manager: approves or rejects eligible access requests.
3. IT support: has full IT operational access, including live screen viewing of enrolled managed company devices. Remote control remains governed by its own authorization and audit policy.
4. Senior remote-view administrator: small, named group allowed to view managed device screens.
5. Remote-control administrator: separately authorized subset or role for interactive control.
6. Security auditor: reads audit and compliance records without changing access.
7. Platform administrator: configures integrations and policies; does not automatically receive remote-screen privileges.

## 1.5 Success criteria
- Employees can sign in through the corporate IdP and launch compatible apps.
- Direct access to protected apps is blocked unless the user is authorized through app/gateway enforcement.
- Access requests have traceable approval, provisioning, verification, expiry, and revocation.
- AD DS changes are limited to allowlisted groups and delegated permissions.
- Senior screen viewing is restricted, authenticated, auditable, and not recorded by default.
- Browser startup and portal navigation meet agreed performance budgets under representative test conditions.
- Mobile remains functional during migration to a token-based design.
