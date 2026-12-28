---
description: Same as /close. Close this session for good - checks nothing is outstanding, then renames it "Done - <name>". "/done anyway" closes despite outstanding items. Then /exit.
argument-hint: "[anyway]"
allowed-tools: Read({{RULES_READ}}), Bash({{TRACKER}} status:*), Bash({{TRACKER}} mark:*), Bash({{TRACKER}} intents:*), Bash({{TRACKER}} exclude:*), Bash(git status:*), Bash(git log:*)
---
Arguments: "$ARGUMENTS"

Status:
!`{{TRACKER}} status`

Read `{{RULES}}`, then:

1. Run the section D check and show its result.
2. If it is NOT YET and the arguments do not contain "anyway", change nothing and stop with "Not closed. Type
   /park to come back later, or /done anyway to close it for good."
3. Run `{{TRACKER}} mark done` with the Bash tool. If it prints ERROR, quote it and stop.
4. End with "Closed. Safe to /exit." Never delete a HANDOFF file without a yes.
