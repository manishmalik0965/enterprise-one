-- 0015_no_sidebar_tiles.sql
-- No-sidebar tiles (2026-11-18, Manish order): every sidebar page
-- becomes a launchable tile in My Apps, and the launchpad groups
-- tiles by the old sidebar group. The `group` column is added here
-- (quoted: GROUP is a reserved word in PostgreSQL) and by db_init
-- for fresh boots — migrate.py runs BEFORE the first boot of the new
-- code, so it never sees a duplicate column (same rule as 0014).
-- Runs on SQLite and PostgreSQL. Additive / idempotent: each INSERT
-- only fires when no row with that name exists (the apps table has
-- no UNIQUE on name, so ON CONFLICT cannot be used); the group
-- backfills only touch rows whose group is still missing; the HRMS
-- icon is set only when it is still empty. No other catalogue row
-- is touched. CORRECTION: the sidebar has 50 items (IT Server has
-- 28, not 27), so there are 41 new tiles here, 49 tiles in total
-- (50 items minus the My Apps launchpad itself) and 53 app rows.
ALTER TABLE apps ADD COLUMN "group" TEXT;
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '7af8adc7-ae0a-4e09-826c-9ecfb605feeb', 'Overview', 'portal', 'https://enterprise.knkptravels.com/?page=Overview', 'Your organization at a glance. Monitor the services, people and devices that keep work moving.', 'active', '2026-11-18T00:00:00Z', '⌂', 'Overview'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Overview');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '53657b73-e1be-4e0a-b2d7-44d70b2b5970', 'Web Access', 'portal', 'https://enterprise.knkptravels.com/?page=Web%20Access', 'Manage website categories, policy access and browsing controls.', 'active', '2026-11-18T00:00:00Z', '◎', 'Overview'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Web Access');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '6ea1b97f-f2aa-4ece-b1ae-183c8b710538', 'My Requests', 'portal', 'https://enterprise.knkptravels.com/?page=My%20Requests', 'Track your application and website access requests.', 'active', '2026-11-18T00:00:00Z', '▤', 'Overview'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='My Requests');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '1af0d602-5ca1-48e2-898d-66ba9fa1a35c', 'Service Catalog', 'portal', 'https://enterprise.knkptravels.com/?page=Service%20Catalog', 'Order IT services from the catalog. Each request becomes a support ticket; items with an approval workflow are queued for manual approval.', 'active', '2026-11-18T00:00:00Z', '▦', 'Overview'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Service Catalog');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '676975a0-ad41-41fe-93e0-26ad771cd5a5', 'Remote Support', 'portal', 'https://enterprise.knkptravels.com/?page=Remote%20Support', 'Support enrolled company devices through approved remote assistance sessions.', 'active', '2026-11-18T00:00:00Z', '⌘', 'IT Operations'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Remote Support');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '0ba2e629-a9b9-41ba-97b9-2f0067c7e53e', 'Device Management', 'portal', 'https://enterprise.knkptravels.com/?page=Device%20Management', 'Inventory, monitor and manage enrolled company endpoints.', 'active', '2026-11-18T00:00:00Z', '▣', 'IT Operations'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Device Management');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '0c2bae17-6f52-41bb-ae27-0748b1b0674b', 'Assets & Services', 'portal', 'https://enterprise.knkptravels.com/?page=Assets%20%26%20Services', 'CMDB-lite: asset inventory, service registry and their links, plus the tickets attached to each.', 'active', '2026-11-18T00:00:00Z', '▣', 'IT Operations'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Assets & Services');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '2e5405cb-a814-4dd1-aea7-c652d9bfed14', 'Software Management', 'portal', 'https://enterprise.knkptravels.com/?page=Software%20Management', 'Review installed software, versions, updates and deployment status.', 'active', '2026-11-18T00:00:00Z', '▧', 'IT Operations'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Software Management');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'af088cb8-43ed-479d-82f5-a6ff9f6fccb5', 'Security & Compliance', 'portal', 'https://enterprise.knkptravels.com/?page=Security%20%26%20Compliance', 'Monitor endpoint protection, encryption, vulnerabilities and compliance posture.', 'active', '2026-11-18T00:00:00Z', '◇', 'IT Operations'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Security & Compliance');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'd63a5305-cf53-480d-b988-88ca627e6b37', 'Performance Monitoring', 'portal', 'https://enterprise.knkptravels.com/?page=Performance%20Monitoring', 'Live ITSM performance from portal data: backlog, volumes, resolution times and SLA compliance. Latency percentiles have no data source.', 'active', '2026-11-18T00:00:00Z', '⌁', 'IT Operations'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Performance Monitoring');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'fd66645c-5317-497a-8d36-c4f8f6238063', 'Monitoring', 'portal', 'https://enterprise.knkptravels.com/?page=Monitoring', 'Live portal health from local data only: sign-ins, latency, queue depth, connectors, certificate, backups and database. Anything with no data source is shown as such.', 'active', '2026-11-18T00:00:00Z', '⌁', 'IT Operations'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Monitoring');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '13cf258d-0ff9-464d-b329-8d928e96b71f', 'Audit Logs & Activity', 'portal', 'https://enterprise.knkptravels.com/?page=Audit%20Logs%20%26%20Activity', 'Review security-relevant events and administrative changes.', 'active', '2026-11-18T00:00:00Z', '≋', 'IT Operations'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Audit Logs & Activity');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'd684b601-e854-4760-9dd4-2fb6e291120a', 'Reports & Analytics', 'portal', 'https://enterprise.knkptravels.com/?page=Reports%20%26%20Analytics', 'Build operational, access, device and compliance reports.', 'active', '2026-11-18T00:00:00Z', '▥', 'IT Operations'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Reports & Analytics');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'a5cbc2dc-8e04-4967-8730-529aaf3e8279', 'Applications', 'portal', 'https://enterprise.knkptravels.com/?page=Applications', 'Manage the enterprise application catalogue and access policies.', 'active', '2026-11-18T00:00:00Z', '▦', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Applications');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'eacbffa5-da6a-44b6-b2df-675471522f31', 'Access Requests', 'portal', 'https://enterprise.knkptravels.com/?page=Access%20Requests', 'Review and process employee access requests.', 'active', '2026-11-18T00:00:00Z', '⇧', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Access Requests');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'e7941e74-f6e1-42b6-811f-683e6270753f', 'User Management', 'portal', 'https://enterprise.knkptravels.com/?page=User%20Management', 'Manage employee identities, profiles and account lifecycle.', 'active', '2026-11-18T00:00:00Z', '♙', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='User Management');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '81f4ad14-74f4-4d4d-8006-dd4b0e3453c1', 'Departments', 'portal', 'https://enterprise.knkptravels.com/?page=Departments', 'Manage departments, teams and organizational structure.', 'active', '2026-11-18T00:00:00Z', '⌘', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Departments');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '87c87cd1-a2de-4382-a459-65f5a58594a3', 'Roles & Permissions', 'portal', 'https://enterprise.knkptravels.com/?page=Roles%20%26%20Permissions', 'Configure role-based access and module permissions.', 'active', '2026-11-18T00:00:00Z', '⚿', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Roles & Permissions');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '2f311d03-764d-4a23-96ad-c52a5e5818d3', 'Security Policies', 'portal', 'https://enterprise.knkptravels.com/?page=Security%20Policies', 'Manage authentication, session, device and access policies.', 'active', '2026-11-18T00:00:00Z', '◇', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Security Policies');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '8cfad93c-3ac3-4c88-a8ee-b3e1556b7ce7', 'Integrations', 'portal', 'https://enterprise.knkptravels.com/?page=Integrations', 'Configure identity, directory, endpoint and service connectors.', 'active', '2026-11-18T00:00:00Z', '⧉', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Integrations');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'ed8d3ad6-6794-4a1c-803a-c3dac7caf6cd', 'Directory', 'portal', 'https://enterprise.knkptravels.com/?page=Directory', 'Manage the Active Directory connector: status, sync, directory browser, group mapping, sync log and VPN.', 'active', '2026-11-18T00:00:00Z', '⧉', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Directory');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '370715be-5b66-4edd-b6c9-e0c8ddde6176', 'System Configuration', 'portal', 'https://enterprise.knkptravels.com/?page=System%20Configuration', 'Manage platform settings, environments and operational configuration.', 'active', '2026-11-18T00:00:00Z', '⚙', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='System Configuration');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '379c57a7-73c1-43d7-9bcc-630ec6a73bd8', 'Notifications', 'portal', 'https://enterprise.knkptravels.com/?page=Notifications', 'Review system alerts, approvals and employee announcements.', 'active', '2026-11-18T00:00:00Z', '♧', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Notifications');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'd8e7f1de-d539-4257-acf6-3812643c1498', 'Employee Profile', 'portal', 'https://enterprise.knkptravels.com/?page=Employee%20Profile', 'View employee details, assigned devices and application access.', 'active', '2026-11-18T00:00:00Z', '♙', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Employee Profile');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'abd3884b-2b48-4bc1-9d69-9cc184016ee7', 'Onboarding & Offboarding', 'portal', 'https://enterprise.knkptravels.com/?page=Onboarding%20%26%20Offboarding', 'Coordinate employee joiner, mover and leaver workflows.', 'active', '2026-11-18T00:00:00Z', '⇄', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Onboarding & Offboarding');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'e81f9d25-59d9-4553-ac9c-67008bf51874', 'Approval Workflows', 'portal', 'https://enterprise.knkptravels.com/?page=Approval%20Workflows', 'Design approval chains and automated provisioning steps.', 'active', '2026-11-18T00:00:00Z', '⑂', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Approval Workflows');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'efae8682-3bde-4359-a6d5-8a2cfa726687', 'Global Search', 'portal', 'https://enterprise.knkptravels.com/?page=Global%20Search', 'Search employees, devices, applications, tickets and policies.', 'active', '2026-11-18T00:00:00Z', '⌕', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Global Search');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'b03e3f8e-1f11-44ba-b7e9-0819a9eec21a', 'Backup & Recovery', 'portal', 'https://enterprise.knkptravels.com/?page=Backup%20%26%20Recovery', 'Monitor backup jobs, restore points and disaster recovery readiness.', 'active', '2026-11-18T00:00:00Z', '◫', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Backup & Recovery');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '0637f7c6-81a3-4257-9e88-c2194ea80336', 'API & Integration Logs', 'portal', 'https://enterprise.knkptravels.com/?page=API%20%26%20Integration%20Logs', 'Inspect API traffic, webhook events, connector health and sync history.', 'active', '2026-11-18T00:00:00Z', '⌘', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='API & Integration Logs');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '8c55df1f-f6ae-4ddf-b01c-8ef433f0c0c2', 'Helpdesk Ticket Details', 'portal', 'https://enterprise.knkptravels.com/?page=Helpdesk%20Ticket%20Details', 'Review ticket history, assignment, SLA and resolution details.', 'active', '2026-11-18T00:00:00Z', '▤', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Helpdesk Ticket Details');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '05ac936a-6e4d-4ebd-8def-b04f0fb5facc', 'Application Details', 'portal', 'https://enterprise.knkptravels.com/?page=Application%20Details', 'Inspect application configuration, access assignments and usage.', 'active', '2026-11-18T00:00:00Z', '▦', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Application Details');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'eefbe353-bfd8-4d51-a2c7-f35cbbc8f9f9', 'Website Activity & Category Analytics', 'portal', 'https://enterprise.knkptravels.com/?page=Website%20Activity%20%26%20Category%20Analytics', 'Review aggregated web-category policy activity and enforcement events.', 'active', '2026-11-18T00:00:00Z', '◎', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Website Activity & Category Analytics');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'd107a6fe-91bb-4b48-a70f-9cf907f76495', 'Device Live Viewing', 'portal', 'https://enterprise.knkptravels.com/?page=Device%20Live%20Viewing', 'Open an authorized support viewer for an enrolled managed device.', 'active', '2026-11-18T00:00:00Z', '▣', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Device Live Viewing');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'f94607aa-7a9c-4193-971c-69d862d99415', 'Executive Dashboard', 'portal', 'https://enterprise.knkptravels.com/?page=Executive%20Dashboard', 'A consolidated command centre for IT leadership.', 'active', '2026-11-18T00:00:00Z', '▥', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Executive Dashboard');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '467f30a0-c99f-4bd1-9e99-7dd64681fa18', 'System Health', 'portal', 'https://enterprise.knkptravels.com/?page=System%20Health', 'Platform health checks, dependencies and service status. Live numbers now live on the Monitoring screen (IT Operations).', 'active', '2026-11-18T00:00:00Z', '⌁', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='System Health');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '6de3a4d0-f5d2-4831-9369-9f64e95b331b', 'Session Management', 'portal', 'https://enterprise.knkptravels.com/?page=Session%20Management', 'Live sessions and revocation require a connected identity provider. No session telemetry is currently available.', 'active', '2026-11-18T00:00:00Z', '◷', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Session Management');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '552b3bf2-507f-4157-962a-fe845b56307b', 'Token Management', 'portal', 'https://enterprise.knkptravels.com/?page=Token%20Management', 'Secret values are never stored or displayed in this portal. Credential lifecycle management requires an approved secrets vault.', 'active', '2026-11-18T00:00:00Z', '⚿', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Token Management');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '6916e582-ec74-413d-ba37-a4a9d24e3360', 'Mobile Access', 'portal', 'https://enterprise.knkptravels.com/?page=Mobile%20Access', 'Employee mobile experience, device posture and mobile application access.', 'active', '2026-11-18T00:00:00Z', '▯', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Mobile Access');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'ccab67ba-55ed-40ca-a789-f156078fb9f4', 'Organization Settings', 'portal', 'https://enterprise.knkptravels.com/?page=Organization%20Settings', 'Edit the portal''s stored organization defaults and operating controls. These settings do not configure external identity or endpoint providers.', 'active', '2026-11-18T00:00:00Z', '⚙', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Organization Settings');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT 'fdc8e424-6a03-4aa1-bca4-ae57d19c37c7', 'Data Export', 'portal', 'https://enterprise.knkptravels.com/?page=Data%20Export', 'Prepare controlled exports with data minimization, authorization and audit requirements.', 'active', '2026-11-18T00:00:00Z', '⇩', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Data Export');
INSERT INTO apps (id, name, sso_type, launch_url, description, status, created_at, icon, "group")
SELECT '48799608-580e-4458-8957-29b990eba678', 'Incident Management', 'portal', 'https://enterprise.knkptravels.com/?page=Incident%20Management', 'Record and track IT incidents. Status changes are audited; external alerting and monitoring feeds are not connected.', 'active', '2026-11-18T00:00:00Z', '◇', 'IT Server'
WHERE NOT EXISTS (SELECT 1 FROM apps WHERE name='Incident Management');
-- Backfill the launchpad group on the pre-existing rows.
UPDATE apps SET "group"='IT Operations' WHERE name IN ('IT Support','IT Helpdesk','Problem Management','Change Management','Queues','SLA Policies','Knowledge Base') AND ("group" IS NULL OR "group"='');
UPDATE apps SET "group"='Company Applications' WHERE name='HRMS' AND ("group" IS NULL OR "group"='');
UPDATE apps SET icon='♙' WHERE name='HRMS' AND (icon IS NULL OR icon='');
UPDATE apps SET "group"='Company Applications' WHERE name IN ('Company Mail','Finance','Youtube','AD Manager') AND ("group" IS NULL OR "group"='');
