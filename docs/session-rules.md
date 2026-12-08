# Session rules for /park, /can-close, /close, /handoff

Read by those commands (`~/.claude/commands/*.md`, written by `tracker.py install` or `wsl-setup`
from the templates in the claude-tracker repo). Run tracker.py with the Bash tool exactly as
`{{TRACKER}} <args>` (no `cd` or other commands chained in the same call), so the commands'
pre-approved permission matches.
`{{TRACKER}} status` prints the facts used below (git, HANDOFF files with pending counts,
LEARN.md, CLAUDE.md) for the current folder's repo root.

## A. Handoff (used by /park)

1. Files: every `HANDOFF*.md` in the repo root, any case (`HANDOFF.md`, `handoff-x.md`), from
   `status` → `handoffs`. Each has `owner`: `self` (line 1 is this session's Owner line),
   `none` (no Owner line, older files) or `other` (another session's; `owner_name` and
   `owner_last_mark` say whose and when it last parked or closed). `status` → `self` gives this
   session's `owner_line` and `own_file`. If `self` is null (no session ID), treat every file as
   `other` and use only rule 2a.
2. Target file, first match wins. Never ask a question here (an answer in a follow-up turn
   loses the command's permissions):
   a. The command arguments name a file: that file. If its owner is `other`, this is a takeover:
      say "taken over from <owner_name>" in the card. (How the user continues an old session's
      work in a new session.)
   b. A file with owner `self`. If several, the newest; list the rest.
   c. Exactly one file with owner `none` whose goal matches this session's task (goal, not
      branch alone): take it over.
   d. Otherwise this session's own file: `HANDOFF.md` if no HANDOFF file exists, else
      `status` → `self.own_file`.
   Never write, merge, rename or delete any file other than the target. List each other file in
   the card with date, branch line, owner name and last mark, and pending count; flag it STALE if
   its branch differs from the current branch or it is older than 7 days. For `other` and
   `none` files add "to continue it here: /park <file>".
3. Before writing, read the target file. Tell the user in one line what the old file still had
   pending ("Previous HANDOFF (2026-11-07) had 4 next steps, 3 open questions").
4. Update it in place with the 8-point structure in section E. Line 1 is `self.owner_line` exactly as `status` printed it (replacing any old
   Owner line); then today's date and the current branch. Keep file paths, commands, error
   strings and ticket IDs verbatim. No narrative.
4a. Same-time writes: if Edit or Write refuses because the file changed since it was read, or
   a new file now exists, read it again once. If line 1 is still this session's Owner line (or
   the file is the one chosen in 2a or 2c and has no new Owner line), re-apply. Otherwise leave
   that file and write `self.own_file` instead (rule 2d). Never retry onto a file another session
   just took.
5. Invariant (also for a takeover): every next step and open question from the old file either
   - moves to "Completed items and how they were verified" (with how), or
   - stays in Next steps / Open questions, reworded only if this session changed it.
   Nothing is dropped silently. No section may contradict another (a step listed as done must not
   also be pending; a decision must not contradict a constraint). Re-read the result once to check.
6. Step 1 of Next steps must be executable without asking the user anything.
7. Git-exclude the HANDOFF files and LEARN.md with `{{TRACKER}} exclude <file>...` (it adds
   them to `.git/info/exclude`, skips names already there and prints SKIPPED outside git).
   Do not edit `.git/info/exclude` yourself; it is a protected file.

## B. LEARN.md (used by /park and /close)

Purpose: the user's journal of issues met and lessons learned, to grow as a developer and architect.

1. File: `LEARN.md` in the repo root. Oldest entry at the top, append new entries at the bottom.
   Git-exclude it with `{{TRACKER}} exclude LEARN.md` (section A step 7).
2. Add one entry per real issue or lesson from this session since the last entry (check the
   file's last entry date; do not repeat lessons already there). If nothing qualifies, add nothing
   and say "LEARN: nothing new".
3. Entry format:
   ```
   ## YYYY-MM-DD - <short title>   (session: <session name>)
   - Issue: what went wrong or was hard
   - Cause: the root cause, not the symptom
   - Fix: what solved it (commands, paths verbatim)
   - Lesson: the developer or architect takeaway, one or two sentences
   ```
4. Import: if `status` → `claude_md.imports_learn` is false, add a line `@LEARN.md` at the end of
   the project CLAUDE.md only when CLAUDE.md is missing or not tracked by git
   (`claude_md.tracked` false). When this run created CLAUDE.md (`claude_md.exists` was false), also
   git-exclude it (`{{TRACKER}} exclude CLAUDE.md`), so it is not committed by accident. Never exclude a
   CLAUDE.md the user wrote: it may be meant for a commit. In a repo where CLAUDE.md is
   committed, do not add it; say so in the card. (A missing import target is silently skipped by Claude Code, verified 2026-11-25.)
5. When LEARN.md passes 300 lines, suggest moving the oldest entries to `LEARN-<year>.md` (not
   imported). Never move or delete without a yes.
6. Durable repo rules (build commands, conventions) go into the project CLAUDE.md, as a short
   rule under a fitting heading; show the diff and write it only with a yes. Learnings for all projects are
   proposed for the user's global rules: the line, the file it goes into (full path) and the diff, written
   only with a yes. Pick the file from the user memory Claude Code loaded at session start
   (`~/.claude/CLAUDE.md`, or `$CLAUDE_CONFIG_DIR/CLAUDE.md`); it is already in context, so do not read it again:
   - If it imports (`@<path>`) a file named `CLAUDE.md` from another folder, that folder holds the global
     rules and the user memory file is a stub a sync tool writes. Never propose editing the stub, even when it
     holds other lines (those are drift for the sync tool to clear). Propose the line for `<folder>/CLAUDE.md`
     when it holds on every platform, else for `<folder>/CLAUDE.<platform>.md` (such as `CLAUDE.windows.md` or
     `CLAUDE.wsl.md`), also when this machine does not import that file. Resolve a relative or `~` import
     against the folder of the user memory file. If the target file does not exist, say so; do not create it.
   - Otherwise (no such import), propose the line for the user memory file itself.
   After a global file is written, offer `/config-sync` if it is one of the user's commands (it commits the
   change and brings it to the user's other machines). A proposal still waiting for a yes is named on the
   card (`/park`, `/close`), and the card then does not say "Safe to /exit".

## C. Where session state lives

Session state is local: marks in `~/.claude/session-intent.jsonl` (`{{TRACKER}} mark`), starts
and ends in `~/.claude/session-events.jsonl`, shown on the tracker page (`/sessions`).

## D. Outstanding check (used by /can-close and /close)

The check answers one question for the user: "what do I type now?" Each item is either
**saved** (it survives `/exit` and the next session will find it) or **unsaved** (it is lost or
broken by `/exit`).

Count an item for each of:
1. HANDOFF next steps and open questions that this conversation has not completed, counted only
   in this session's HANDOFF files: files with `status` → `handoffs[].owner` = `self`, or files
   with owner `none` that this conversation updated or completed items in. A file this
   conversation only read does not count. Read the file itself, not only the counts. Quote each
   item short. Saved: written in the file. Unsaved: work, decisions or findings from this
   conversation that the file does not yet hold (judge from the conversation). An item marked
   finished in the file is not outstanding: `Done 2026-..:`, `Done:`, `**Done**`, `[x]`, a check
   mark (✅ ✔ ✓ ☑) at the start or end, `(done)` at the end, the whole item struck out (`~~...~~`),
   its indented detail lines, and items under a subheading that is just `Done`, `Completed` or
   `Finished` (the same rule as `status` counts and the tracker page). "Done 2 of 5" is progress,
   not finished.
2. Uncommitted files (`git.uncommitted` > 0): name them (`git status --short`). Saved if the
   HANDOFF's Current state names them; else unsaved.
3. Unpushed commits (`git.unpushed` > 0), or a branch with no upstream that has commits not on
   the default branch. Saved if the HANDOFF names the branch and says it is unpushed; else
   unsaved. A repo with no remote at all is not an item; mention it under Notes.
4. An open pull request for the current branch: `gh pr list --head <branch> --state open`
   (skip if gh is missing or not a GitHub repo; say so). Saved if the HANDOFF names the PR.
5. Background tasks or agents of this session still running: always unsaved (`/exit` stops them).
6. Questions you asked the user in this session that were never answered: saved only if written
   under the HANDOFF's Open questions.

Already parked: run `{{TRACKER}} intents` and find
this session's ID (`status` → `self.id`). It counts as already parked when its latest line has
`"intent":"park"` and nothing in this conversation changed after that `at` time (no new work,
edits, decisions or answers).

Not blocking, listed under "Notes": no LEARN entry since the session's work started; STALE
HANDOFF files; every other HANDOFF file, one line each
(`handoff-x.md: 3 pending, not this session's (owner <name>)`).

Reply format. The first line is exactly one of these, in bold with its colour marker in front so
it stands out (after the marker the words stay `GOOD`/`NOT YET`, because `/close` keys on them):
```
🟢 **GOOD TO CLOSE**
🟡 **NOT YET: <N> items, all saved in <file(s)>. Safe to exit.**
🟡 **NOT YET: <N> items, all saved in <file(s)>. Park to save the session, then exit.**
🔴 **NOT YET: <N> items, <U> not saved.**
```
- `GOOD TO CLOSE`: no items. Next: `/close`.
- `all saved ... Safe to exit`: every item saved and already parked. Next: `/exit`. Notes must
  start with `Parked at <HH:MM> (from tracker.py intents); nothing changed since.` so the user
  sees why exit is safe. This holds whatever ran in between (`/park` then `/can-close`, or
  `/can-close`, `/park`, `/can-close`).
- `all saved ... Park to save`: every item saved, not parked yet (or changed since). Next: `/park`, then `/exit`.
  Notes say which: `Not parked yet.` or `Parked at <HH:MM>; changed since: <what>.`
- `<U> not saved`: list the unsaved items first, under `Not saved:`, each with how to save
  it (`/park` writes HANDOFF items, answers and decisions; git items need a commit or a HANDOFF
  line; running tasks must finish or be stopped). Then the saved items under `Saved:`.

For the "all saved" verdicts, list the saved items one line each, short.
Format: `1. <what> - <how to resolve>`. Then Notes if any. The last line is always
`Next: <exact command(s) to type>`. No other text.

## E. HANDOFF structure (rule A4)

Write the HANDOFF as a handoff for a session with zero context, under these 8 numbered headings:
1. Goal and definition of done.
2. Current state: what works, what is broken, branch, uncommitted changes.
3. Decisions made, each with the reason and alternatives rejected.
4. Dead ends: what was tried and failed, and why. Mark them "do not retry".
5. For each completed item: how it was verified, or "not verified".
6. Next steps in order. Step 1 must be executable without asking the user anything.
7. Open questions that need user input.
8. Constraints and preferences the user stated in the session.
Keep verbatim: file paths, function names, commands, error strings, ticket IDs. Drop: chronological
narrative, raw tool output, and anything already recorded in CLAUDE.md.
