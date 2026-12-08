---
description: Close this session for good - checks nothing is outstanding, renames to "Done - <name>", final LEARN entry. "/close anyway" closes despite outstanding items. Then /exit.
argument-hint: "[anyway]"
allowed-tools: Read({{RULES_READ}}), Bash({{TRACKER}} status:*), Bash({{TRACKER}} mark:*), Bash({{TRACKER}} intents:*), Bash({{TRACKER}} exclude:*), Bash(git status:*), Bash(git log:*), Bash(gh pr list:*)
---
Arguments: "$ARGUMENTS"

Status:
!`{{TRACKER}} status`

Read `{{RULES}}`, then:

1. Run the section D check and show its result.
2. If it is NOT YET and the arguments do not contain "anyway", change nothing and stop with:
   - every item saved: "Not closed: the work is not finished but is saved. Type /park (or /exit if
     already parked) to come back later, or /close anyway to close it for good."
   - some item not saved: "Not closed. Save or resolve the items above, or type /close anyway."
3. Run `{{TRACKER}} mark done` with the Bash tool. If it
   prints ERROR, quote it and stop.
4. Section B (LEARN.md): add the final entries for this session, if any.
5. Only this session's HANDOFF files count here (owner `self`, or owner `none` that this
   conversation updated or completed); never offer to delete another session's file. If those
   files have nothing pending, end the card with the question "Delete <file(s)>? They are
   git-excluded, so a delete cannot be undone." Do not delete in this turn. If items are pending,
   keep the files and say so.
6. End with:
```
CLOSED  Done - <session name>
- Outstanding at close: none | <n> items (closed anyway)
- Learn: LEARN.md +<n> entries | nothing new
- HANDOFF: kept (<n> pending) | delete? (answer yes to delete)
- Global rule: proposed for <full path>, answer yes to write it | written to <full path> (offer /config-sync) | none
Closed. Safe to /exit.
```
When a global rule is still waiting for a yes, end the card with "Closed. Answer the global rule proposal
before /exit, or it is not written." instead of the last line.
