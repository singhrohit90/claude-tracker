# Session rules for /park, /can-close, /close, /done, /handoff

These are the basic rules built into claude-tracker. To use your own, see the README, "Your own commands". The
section letters are what the commands ask for.

Read by those commands (`~/.claude/commands/*.md`, written by `tracker.py install` or `wsl-setup`). Run
tracker.py with the Bash tool exactly as `{{TRACKER}} <args>` (no `cd` or other commands chained in the same
call), so the commands' pre-approved permission matches. `{{TRACKER}} status` prints the facts used below
(git and the HANDOFF files with their pending counts) for the current folder's repo root. Run `git status` and
`git log` the same plain way (no `-C`), and read files with the Read tool, so nothing asks for permission.

## A. Handoff (used by /park and /handoff)

1. A HANDOFF is a `HANDOFF*.md` file in the repo root. `status` → `handoffs` lists them, each with `owner`:
   `self` (line 1 is this session's Owner line), `none` or `other`. `status` → `self` gives this session's
   `owner_line` and `own_file`.
2. The file to write, first match wins, without asking:
   a. the HANDOFF file the command arguments name as their first word, or as the word right after `pin` or `hide`
      (if its owner is `other`, say "taken over from <owner_name>"); a file named later is part of a comment;
   b. this session's own file (owner `self`; the newest if several);
   c. `HANDOFF.md` if there is no HANDOFF file, else `self.own_file`.
3. Never change or delete any other HANDOFF file. If writing is refused, or the file's Owner line changed since you
   ran `status` (two sessions parked at once), leave it and write `self.own_file`.
4. Read the file first. Line 1 is `self.owner_line` exactly as `status` printed it, then the date and branch,
   then the structure in section E. Every next step and open question already there stays, or moves under
   `## Done` with how it was checked. Any other section of the file that section E has no heading for stays, unchanged,
   after `## Done`. Nothing is dropped silently.
5. Keep the file out of git: `{{TRACKER}} exclude <file>`.

## D. Outstanding check (used by /can-close and /close)

An item is **saved** (the next session will find it) or **unsaved** (lost or broken by `/exit`). Count:

1. next steps and open questions not yet completed in this session's HANDOFF (saved), and work, decisions or
   questions from this conversation that no HANDOFF holds (unsaved);
2. uncommitted files and unpushed commits (saved only if the HANDOFF names them). `git.unpushed` is -1 when the
   branch has no upstream: count what `git log --oneline HEAD --not --remotes` lists (a repo with no remote is only
   mentioned, not counted);
3. background tasks of this session still running (unsaved).

The session counts as already parked when the latest line for `self.id` in `{{TRACKER}} intents` has
`"intent":"park"` and no work was done and no file changed since its `at` time.

The first line of the reply is exactly one of these (`/close` keys on `GOOD` and `NOT YET`):

```
🟢 **GOOD TO CLOSE**
🟡 **NOT YET: <N> items, all saved in <file(s)>. Safe to exit.**
🟡 **NOT YET: <N> items, all saved in <file(s)>. Park to save the session, then exit.**
🔴 **NOT YET: <N> items, <U> not saved.**
```

Then one line per item, unsaved ones first. The last line is `Next: <exact command(s) to type>`:
- nothing to count: `GOOD TO CLOSE`, `Next: /close`;
- all saved and already parked: "Safe to exit", `Next: /exit`;
- all saved, not parked: "Park to save the session", `Next: /park, then /exit`;
- something unsaved: the red line, `Next: /park, then /exit`. `/park` cannot save a running background task: with
  one running, the line is `Next: wait for the task or stop it, then /park and /exit`.

## E. HANDOFF structure

Write it for a session with no context, under these markdown headings. The words `Next steps` and `Open
questions` are how the sessions page finds and counts the items.

```
## Goal
## Current state
## Next steps
## Open questions
## Done
```
