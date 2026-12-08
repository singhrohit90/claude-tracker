---
description: Park this session (come back later) - one step that writes HANDOFF and LEARN (and CLAUDE.md rules). Then /exit.
argument-hint: "[handoff file to continue]"
allowed-tools: Read({{RULES_READ}}), Bash({{TRACKER}} status:*), Bash({{TRACKER}} mark:*), Bash({{TRACKER}} intents:*), Bash({{TRACKER}} exclude:*)
---
Parking this session. Arguments: "$ARGUMENTS"

Mark: !`{{TRACKER}} mark park`

Status:
!`{{TRACKER}} status`

If the Mark line starts with ERROR, quote it, say the session was not parked, and stop.

Otherwise first say exactly: "Parking: updating HANDOFF and LEARN. Wait for 'Park complete' before /exit."
Then read `{{RULES}}` and do, in order:
1. Section A (handoff). A file named in the arguments is the target (rule A2a).
2. Section B (LEARN.md and CLAUDE.md).

End with this card and nothing after it:
```
PARKED  <session name>
- Working dir: <folder>
- Hands off: <file> updated <date time> (was <old date>; <n> carried, <n> completed) | created | taken over from <owner>
- Other handoffs: <file (date, branch, owner + last mark, n pending, STALE)> - to continue it here: /park <file> | none
- Learn: LEARN.md +<n> entries | nothing new; CLAUDE.md +<n> lines | unchanged
- Global rule: proposed for <full path>, answer yes to write it | written to <full path> (offer /config-sync) | none
- Pending: <n> next steps, <n> open questions
- Next step: <step 1>
- Git: <branch>, <n> uncommitted, <n> unpushed | not a git repo
- Resume: {{RESUME}}
Park complete. Safe to /exit.
```
When a global rule is still waiting for a yes, end the card with "Park complete. Answer the global rule
proposal before /exit, or it is not written." instead of the last line.
