---
description: Mid-session checkpoint - update this session's HANDOFF file.
allowed-tools: Read({{RULES_READ}}), Bash({{TRACKER}} status:*), Bash({{TRACKER}} exclude:*)
---
Status:
!`{{TRACKER}} status`

Read `{{RULES}}` section A and update this session's HANDOFF file. End with "Updated <file>."
