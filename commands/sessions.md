---
description: Open my Claude sessions page in the browser (running, parked with next step and resume command, ended without /park). "/sessions text" prints the list here instead. Changes nothing.
allowed-tools: Bash({{TRACKER}} list:*), Bash({{TRACKER}} open:*)
---
Arguments: $ARGUMENTS

If the arguments contain "text", run `{{TRACKER}} list`
and show its output in a code block, nothing else.
Otherwise run `{{TRACKER}} open` and reply with the one
line it prints and nothing else. Do not start the page server
yourself; the user starts it with `sessions.cmd` or the
claude-session-tracker shortcut. Change nothing.
