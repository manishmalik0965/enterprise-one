# Enterprise One AD sync agent

Use this when Enterprise One's server cannot reach your domain controller
directly (the usual case: the DC name only resolves on the office network).
Instead of the server pulling from AD, this agent runs where AD is visible
and pushes the user/group list to Enterprise One.

## Setup

1. In Enterprise One → AD Integration, press **Create sync-agent key** and
   copy the key shown once.
2. On the domain controller (or any domain-joined PC), save `agent.ps1`
   and run it in PowerShell:
   `powershell -ExecutionPolicy Bypass -File agent.ps1 -PushKey "PASTE_KEY_HERE"`
3. Schedule it with Task Scheduler (e.g. every 30 minutes) to keep the
   directory snapshot fresh.

## What it does and does not do

- DOES: push the AD user list (name, account, email, group memberships)
  and group list into Enterprise One's directory snapshot, which is what
  the AD Integration page shows.
- DOES NOT: send any password, change anything in AD, or grant logins.
  Passwords still check against AD live whenever the server can reach the
  DC; while it cannot, logins fall back to the local password (audited),
  and a wrong password never falls back.
- If the push key ever leaks, create a new one — old keys stay valid until
  revoked, so treat the key like a password.
