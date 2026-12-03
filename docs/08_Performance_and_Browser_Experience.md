# 8. Performance, Chrome Tabs, and Browser Experience

## 8.1 Honest target
The goal is a fast portal and low-overhead app launch. No architecture can guarantee that every external site or app opens instantly: network distance, the user's device, DNS, third-party services, authentication redirects, extensions, and the target app itself all affect speed. The design must avoid adding avoidable delays.

## 8.2 Important distinction: opening tabs
A normal website cannot reliably force Chrome to open arbitrary tabs in the background without browser/user permission; pop-up blockers may prevent it. The portal should launch an app when the employee clicks its tile. If a managed Chrome deployment needs approved startup tabs, configure them through enterprise browser policy, not by abusing pop-ups.

## 8.3 Performance principles
- Do not proxy all employee web traffic through the portal backend.
- App tiles should use redirects to each app's supported SSO endpoint; the portal should not sit in the data path for every page.
- Use SSO to reduce repeated login prompts, not to bypass app authorization.
- Keep the initial portal bundle small; lazy-load admin-only modules.
- Use code splitting, compressed assets, caching headers, image optimization, and CDN/static hosting where appropriate.
- Avoid synchronous calls to AD DS or web-filter providers during page rendering. Use cached, scoped app assignments and background sync.
- Use database indexes, connection pooling, pagination, bounded queries, and background jobs.
- Use short timeouts and circuit breakers for downstream services; show a graceful status instead of freezing the portal.
- Measure before adding Redis or complex infrastructure. Cache only data with clear invalidation rules.
- Avoid browser extensions unless necessary, reviewed, signed, and deployed by enterprise policy.
- Monitor browser-side Core Web Vitals and API spans, but do not collect sensitive page content.

## 8.4 Initial measurable budgets (targets to validate, not guarantees)
At representative office-network/device conditions:
- Portal shell: p75 Largest Contentful Paint ≤ 2.5 seconds.
- Portal navigation interaction: p75 Interaction to Next Paint ≤ 200 ms.
- Portal backend API: p95 ≤ 300 ms for ordinary metadata requests, excluding external IdP/provider calls.
- App tile click to first navigation response: p95 ≤ 1.0 second for portal-controlled redirect processing, excluding third-party login/app startup.
- No long synchronous directory or web-filter calls on the critical page render path.
- Initial portal JS target: ≤ 250 KB compressed where practical; measure actual bundle.
- Error budget: define availability SLO after expected user count and deployment topology are known.

## 8.5 Browser/app launch design
1. Employee signs in once through the IdP.
2. Portal renders app tiles from cached/quickly queried assignments.
3. Clicking a tile triggers a direct redirect to the app's supported SSO flow.
4. App/gateway validates the identity and policy.
5. The portal reports launch errors with correlation IDs and support guidance.

Do not automatically open a large number of tabs after sign-in: it increases startup time, memory use, and can trigger browser blocking. Offer a user-configurable “open selected apps” action. If company policy requires a small set of startup pages, configure Chrome Enterprise policies on managed devices.

## 8.6 Load and performance testing
Test cold and warm browser sessions, normal and peak concurrent users, slow links, IdP latency, provider outage, AD DS outage, mobile access, and large app catalogues. Use real-user monitoring with privacy safeguards. Track p50/p75/p95, not only averages. Reject a release if the portal becomes materially slower than the agreed baseline.
