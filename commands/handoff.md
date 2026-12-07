---
description: Mid-session checkpoint - update this session's HANDOFF in place, review all HANDOFF*.md and offer to merge extras (never deletes without a yes). /park already includes this.
allowed-tools: Read({{RULES_READ}}), Bash({{TRACKER}} status:*), Bash({{TRACKER}} mark:*), Bash({{TRACKER}} intents:*), Bash({{TRACKER}} exclude:*), Bash(git status:*), Bash(git log:*)
---
Status:
!`{{TRACKER}} status`

Read `{{RULES}}` section A, then:

1. List every HANDOFF file from the status: file, modified date, branch line, owner (self / none /
   other with owner_name and owner_last_mark), next steps, open questions, STALE flag (branch
   differs from the current branch, or older than 7 days).
2. Update this session's HANDOFF file in place following section A, rule A2 to pick it (never
   overwrite content that is still pending; nothing dropped silently). Line 1 is `self.owner_line`.
3. If there is more than one HANDOFF file: propose how to consolidate (which items move into which
   file, which file would be deleted) and show it as a diff. Write, merge or delete nothing until
   the user says yes. For a file owned by another session (owner `other`) the proposal names the
   owner, and only a yes that names that file allows it. Files are git-excluded, so a delete cannot be undone.
4. End with: "<n> HANDOFF files. Updated <file>. <merge proposal pending your yes | nothing to merge>."
