# Enterprise One — Documentation Pack
**Version:** 0.1 (Design draft)  
**Status:** For review before implementation  
**Audience:** Product owner, IT, security, developers, operations  
**Language:** Beginner-friendly

## What this is
Enterprise One is a central employee portal and IT administration platform. Employees sign in once and open approved company applications. IT manages app access, web-category rules, device inventory, and approved support workflows from one place.

This pack defines the intended design. It is **not** proof that any feature is already implemented or connected to a real Active Directory, identity provider, web-filtering provider, or remote-access system.

## Read in this order
1. `01_Product_Brief_and_Glossary.md`
2. `02_Requirements_and_User_Flows.md`
3. `03_Architecture_and_Technology.md`
4. `04_Identity_SSO_RBAC_and_Sessions.md`
5. `05_Web_Category_Access_Requests.md`
6. `06_Private_ADDS_Connector.md`
7. `07_Remote_Device_Access.md`
8. `08_Performance_and_Browser_Experience.md`
9. `09_Token_and_Mobile_Transition.md`
10. `10_Data_API_and_Audit.md`
11. `11_Security_Privacy_and_Threat_Model.md`
12. `12_Testing_Operations_and_Recovery.md`
13. `13_Roadmap_Backlog_and_Open_Decisions.md`

## Important design commitments
- Do not expose domain controllers or raw VNC ports to the public internet.
- The AD DS connector runs inside the private company network and initiates an authenticated outbound connection to the control plane.
- IT staff have the live screen-viewing access needed for their duties on enrolled managed company devices; access is assigned through IT roles and device scope, not restricted to senior administrators only. No per-session employee consent prompt is planned for viewing managed company devices, subject to law, company policy, notice, and platform requirements.
- Remote control is a separate permission and is more restricted than viewing.
- Screen recording and keystroke logging are out of scope and disabled by default.
- Do not claim universal visibility into every app or every device. Coverage depends on enrollment, agent support, permissions, connectivity, and product integrations.
- Fast performance is an engineering target, not a guarantee that every third-party site will open instantly. The system must not route all browsing through a slow portal proxy.
- Current mobile access remains supported while a staged token-based authentication capability is introduced. Never put long-lived secrets in browser storage or source code.
- Any real production connection to AD DS, identity systems, web filters, or endpoints must be separately authorized, tested in a lab, and reviewed before rollout.
