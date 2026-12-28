---
description: Same as /close. Close this session for good - checks nothing is outstanding, then renames it "Done - <name>". "/done anyway" closes despite outstanding items. Then /exit.
argument-hint: "[anyway] [pin|hide] [comment]"
allowed-tools: Read({{RULES_READ}}), Bash({{TRACKER}} status:*), Bash({{TRACKER}} mark:*), Bash({{TRACKER}} intents:*), Bash({{TRACKER}} exclude:*), Bash({{TRACKER}} note:*), Bash(git status:*), Bash(git log:*)
---
Arguments: "$ARGUMENTS"

Status:
!`{{TRACKER}} status`

Read `{{RULES}}`, then:

1. Run the section D check and show its result.
2. If it is NOT YET and the first word of the arguments is not "anyway", change nothing and stop with "Not closed.
   Type /park to come back later, or /done anyway to close it for good."
3. Run `{{TRACKER}} mark done` with the Bash tool. If it prints ERROR, quote it and stop.
4. If there are arguments, run exactly this with the Bash tool, the arguments copied unchanged between the two
   marker lines (leave out a line of theirs that equals the marker). The marker lines start at the left margin:
```
{{TRACKER}} note close <<'TRACKER_NOTE_END'
$ARGUMENTS
TRACKER_NOTE_END
```
   It records a `pin` or `hide` and the comment (for example a ticket number) for the sessions page. If it prints
   ERROR or is refused, say so and do not try another way.
5. Show what it printed after "Page:", then end with "Closed. Safe to /exit." Never delete a HANDOFF file without a
   yes.
