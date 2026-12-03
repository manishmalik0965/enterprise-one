# Enterprise One remote agent

Runs on the company PC that IT is supporting. It streams that PC's screen to
the Enterprise One portal and, for control tickets only, executes the viewer's
mouse and keyboard input.

## How a session works

1. In Enterprise One → Remote Access, IT picks a device, a mode (view or
   control), a reason, and confirms their own password. The ticket lasts
   15 minutes and the whole session is audited.
2. On the target PC, run the agent with that session's id and ticket:
   `python3 agent.py --portal https://enterprise.blackgrass.xyz --session <id> --ticket <ticket>`
3. The screen appears in the portal's Remote Device Console. View tickets can
   only watch. Control tickets also need the Remote Controller role — the
   portal enforces that; a view ticket's clicks and keys are rejected.

## Requirements on the target PC

- Python 3, nothing else for a test: `python3 agent.py ... --demo` sends a
  synthetic test pattern instead of the real screen.
- Real screen: `pip install mss Pillow`
- Real mouse/keyboard: `pip install pynput`

## Security notes

- Frames live in the portal's memory only and are dropped when the session
  ends. Nothing is written to disk on either side.
- The ticket is single-session, 15 minutes, and password-confirmed at
  creation. Anyone without the ticket gets nothing from the relay endpoints.
- This agent makes no inbound port: it only calls out to the portal over
  HTTPS, so no VNC/RDP port is ever exposed on the PC.
