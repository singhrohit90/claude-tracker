---
description: Park this session (come back later) - records it and saves a short HANDOFF. Then /exit.
argument-hint: "[handoff file to continue]"
allowed-tools: Read({{RULES_READ}}), Bash({{TRACKER}} status:*), Bash({{TRACKER}} mark:*), Bash({{TRACKER}} intents:*), Bash({{TRACKER}} exclude:*)
---
Parking this session. Arguments: "$ARGUMENTS"

Mark: !`{{TRACKER}} mark park`

Status:
!`{{TRACKER}} status`

If the Mark line starts with ERROR, quote it, say the session was not parked, and stop.

Otherwise read `{{RULES}}` and do section A (handoff).

End with this card and nothing after it:
```
PARKED  <session name>
- Hands off: <file> updated | created | taken over from <owner>
- Next step: <step 1>
- Resume: {{RESUME}}
Park complete. Safe to /exit.
```
