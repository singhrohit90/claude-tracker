---
description: Park this session (come back later) - records it and saves a short HANDOFF. Then /exit.
argument-hint: "[pin|hide] [handoff file to continue] [comment]"
allowed-tools: Read({{RULES_READ}}), Bash({{TRACKER}} status:*), Bash({{TRACKER}} mark:*), Bash({{TRACKER}} intents:*), Bash({{TRACKER}} exclude:*), Bash({{TRACKER}} note:*)
---
Parking this session. Arguments: "$ARGUMENTS"

Mark: !`{{TRACKER}} mark park`

Status:
!`{{TRACKER}} status`

If the Mark line starts with ERROR, quote it, say the session was not parked, and stop.

Otherwise, if there are arguments, first run exactly this with the Bash tool, the arguments copied unchanged between
the two marker lines (leave out a line of theirs that equals the marker):
```
{{TRACKER}} note park <<'TRACKER_NOTE_END'
$ARGUMENTS
TRACKER_NOTE_END
```
It records a leading `pin` or `hide` and the comment for the sessions page. If it prints ERROR or is refused, say so
in the card and do not try another way. The session stays parked.

Then read `{{RULES}}` and do section A (handoff).

End with this card and nothing after it:
```
PARKED  <session name>
- Hands off: <file> updated | created | taken over from <owner>
- Next step: <step 1>
- Page: <what note printed after "Page:"> (leave the line out if there were no arguments)
- Resume: {{RESUME}}
Park complete. Safe to /exit.
```
