# claude-tracker

When you run many Claude Code sessions at once, it is easy to lose track: which one is waiting for your
answer, which one you meant to come back to, and what the next step there was. claude-tracker keeps that list
for you, locally, for Claude Code CLI sessions on Windows and in WSL.

It shows, on a page at `http://127.0.0.1:47321/`:

- which sessions are **running**, which are **waiting for you**, and which have a new reply;
- which sessions you **parked** to come back to later (see `/park` below), each with its next step and the
  command to resume it;
- which sessions **ended without /park or /close**, so nothing is forgotten;
- for each session: its folder (one click opens it), links to its artifacts (pages Claude published on
  claude.ai from that session), and a
  **diff** button for commits not pushed yet.

It also adds commands you type inside a Claude Code session to leave it safely: `/park`, `/can-close`,
`/close`, `/handoff`, plus `/sessions` to open the page. Claude itself carries them out, which is why
some take a minute.

**What it touches.** Two Claude Code *hooks* (commands Claude Code runs when a session starts and ends) append
one line each to a file in your `.claude` folder. The page reads those files, Claude Code's own status files,
and the sessions' transcripts (for titles and artifact links). `/park` and `/close` rename the session the
same way `/rename` does. No database, no account, and no network unless you configure a hub
([Hubs (v2)](#hubs-v2)), except that a clone from GitHub looks for a newer release ([Update](#update);
`TRACKER_UPDATE_CHECK=off` stops it). The page server listens on the network only in hub mode ([Hub mode](#hub-mode)).
Other network use, all optional: the daily backup pushes to a private Git repo of yours; the
**diff** button and `git pushdiff` fetch from your remotes; with a hub configured, the page server sends this machine's session list to that hub;
in hub mode, other machines send their session lists to this machine's page server, and browsers with the viewer
key read its `/all` page.

**Contents:** [Requirements](#requirements) · [Install on Windows](#install-on-windows) ·
[Using it](#using-it) · [The page](#the-page) ·
[Notifications](#notifications-and-the-taskbar-app-windows) · [Add WSL](#add-wsl-optional) ·
[Project areas](#project-areas-optional) · [Ask an agent](#ask-an-agent-mcp) · [Hubs (v2)](#hubs-v2) · [Hub mode](#hub-mode) ·
[Profiles](#profiles-optional) · [Back up](#back-up-optional) · [Update](#update) · [Uninstall](#uninstall) · [Files](#files) · [Troubleshooting](#troubleshooting) · [Develop](#develop) · [Release](#release)

## Requirements

- Windows 10 or 11, with the [Claude Code CLI](https://github.com/anthropics/claude-code)
  (`claude`) installed, signed in and run at least once.
- Python 3.8 or newer on the PATH as `python` and `pythonw` (standard library only, nothing to `pip install`).
  The python.org installer with "Add python.exe to PATH" ticked is enough. The Microsoft Store shortcut is not.
- [Git for Windows](https://git-scm.com/download/win). The optional backup also needs `git config --global user.name` / `user.email` set.
- Optional: Chrome or Edge (for the taskbar app), WSL 2 (to track sessions you run in a Linux distro;
  `wsl --install` in an admin PowerShell, then restart), Windows Terminal (for diffs of WSL repos),
  [git-pushdiff](https://github.com/singhrohit90/git-pushdiff) with VS Code or IntelliJ (for the **diff** button),
  the GitHub CLI `gh` (for [releases](#release)).

Platforms: Windows, and WSL added from Windows ([Add WSL](#add-wsl-optional)). `install` and `uninstall` refuse to
run anywhere else. Where this README says Linux, it means WSL or the tests; the one mention of macOS is a home-folder
form (`/Users/<user>`) that a hub recognises in excluded paths.

Commands below are for PowerShell unless a line says otherwise. Replace every `<...>`, brackets included.

## Install on Windows

About 10 minutes.

1. **Check Python.**
   ```powershell
   python --version
   (Get-Command pythonw).Source
   ```
   The first line must print `Python 3.8` or newer; the second a path that is **not** under `WindowsApps`.
   If either fails, install Python from python.org with "Add python.exe to PATH" ticked. If a `WindowsApps`
   path still wins, turn the Python entries off in Settings > Apps > Advanced app settings > App execution
   aliases. Then open a new PowerShell window.

2. **Clone the repo** to a folder whose path has **no spaces** (`install` refuses one, because the installed
   commands use the path as is):
   ```powershell
   git clone https://github.com/singhrohit90/claude-tracker.git C:\tools\claude-tracker
   cd C:\tools\claude-tracker
   ```
   Any folder works; `C:\tools\claude-tracker` is only an example. Keep the clone where it is: the hooks,
   commands and shortcuts point at it (see [Update](#update) if you move it).

3. **Install the hooks and commands.**
   ```powershell
   python tracker.py install
   ```
   This does two things in your `$env:USERPROFILE\.claude` folder (Claude Code's folder; if you moved it with
   `CLAUDE_CONFIG_DIR`, the tracker follows, except the [backup](#back-up-optional) clone; set it as a user variable
   so the page server sees it too):
   - sets the `SessionStart` and `SessionEnd` hooks in `settings.json` to run `tracker.py hook`. A dated backup
     `settings.json.bak-<time>` is made first; your other hooks and settings are kept. A `tracker.py hook`
     from an earlier install (a clone you moved, an older Python) is pointed at this clone and Python.
   - writes `/park`, `/close`, `/can-close`, `/handoff` and `/sessions` to `commands\`, and the rules
     they follow to `tracker\session-rules.md`. These files end with a `written by claude-tracker` line. A
     command or rules file of yours with the same name (no such line), or one from v2, is kept as
     `<name>.bak-<time>`.

   The hook only appends one line to `session-events.jsonl` and exits: no network, no other process.
   With `"profiles"` set ([Profiles](#profiles-optional)), install writes the same into every profile folder.

4. **Check it works.**
   ```powershell
   python tracker.py selftest
   ```
   No line may say `FAIL`. Each line starts with `OK` (fine), `INFO` (information), `WARN` (worth a look, not a
   failure) or `FAIL`, in green, yellow, amber and red in a terminal (set `NO_COLOR` to turn the colours off). Then:
   - In a new terminal, in an empty folder, start a test session (`-n` sets its name; accept the folder-trust
     question):
     ```powershell
     mkdir $env:TEMP\setup-test; cd $env:TEMP\setup-test; claude -n setup-test
     ```
   - Back in PowerShell, run `python tracker.py`: `setup-test` is listed under RUNNING.
   - In the test session type `/can-close`. Within a minute it answers with a line such as
     `🟢 GOOD TO CLOSE` and ends with `Next: ...`, without asking for permission to run `tracker.py`.
   - Type `/exit` there and run `python tracker.py` again: it moved to NOT PARKED (the page calls this group
     "Ended without /park or /close").
   - Remove it from the list: `python tracker.py dismiss setup-test`.

   Sessions that were already open before step 3 show under Running, but their end is not recorded, so they
   vanish instead of moving on. `/exit` each one and resume it with `claude --resume <id>`.

5. **Open the page.** Double-click `sessions.cmd` in the clone. It starts the page server (no window stays
   open) and opens `http://127.0.0.1:47321/` in your browser, or the taskbar app once it is installed
   ([below](#notifications-and-the-taskbar-app-windows)). The server listens on `127.0.0.1` only
   (unless you turn on [hub mode](#hub-mode)), uses about 25 MB, and runs until you sign out or choose **⚙ Settings > Server > Stop server** on the page (**Restart server** there
   starts it again with the clone's current code). **Stop server** and Ctrl+C first wait, up to 15 s, for a send to a
   hub that is still running. On a brand-new install the page first asks once: **Just this
   machine**, **Create hub** or **Join hub** ([Hubs (v2)](#hubs-v2)). If no page opens, see
   [Troubleshooting](#troubleshooting). In Claude Code, `/sessions` opens the page
   while the server runs.

   Optional: shortcuts named `claude-session-tracker`, one in the Startup folder (starts the server when you
   sign in, without a browser window) and one in the Start menu (opens the page):
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\install-shortcuts.ps1
   ```
   (`-ExecutionPolicy Bypass` applies to this one run; Windows blocks `.ps1` files by default.)

## Using it

### Leaving a session

Type these inside a Claude Code session. A HANDOFF is the file in your project where `/park` saves the goal
and next steps (more below).

```text
while working:    /handoff  = checkpoint the HANDOFF (optional; /park does it too)
not sure?         /can-close -> its last line says what to type
come back later:  /park -> wait for "Park complete" -> /exit
finished:         /close -> /exit        (/close anyway closes with items still open)
see sessions:     /sessions  (opens the page; /sessions text prints the list here)
```

The built-in commands are basic: they record the session and keep a short HANDOFF. For a richer set, or your own
way of working, replace them ([Your own commands](#your-own-commands)).

Files these commands write in your project's folder (the git repo root, or the current folder outside git):

- **HANDOFF.md**: what a new session needs to continue the work, under the headings Goal, Current state, Next steps,
  Open questions and Done. Line 1 says which session owns it: `Owner: <session id> (<session name>)`.

HANDOFF files are added to the repo's `.git/info/exclude`, so they are not committed by accident.

Claude Code may ask before the commands edit these files; that is normal. A permission prompt to run
`tracker.py status`, `mark`, `intents` or `exclude` is not (see [Troubleshooting](#troubleshooting)).

| Command | What it does |
|---|---|
| `/park` | Marks the session parked, updates its HANDOFF (pending items are never dropped), and prints a card with the next step and the resume command. |
| `/can-close` | Read-only check of what is still open: HANDOFF items, uncommitted or unpushed work, running background tasks, and work or questions from this conversation that no HANDOFF holds. Each is saved (it survives `/exit`) or not. The first line is the verdict (below); the last line is `Next: <what to type>`. |
| `/close` | The same check. If anything is open it stops. Otherwise it renames the session `Done - <name>` and marks it done. `/close anyway` closes regardless. |
| `/handoff` | Updates this session's HANDOFF file. |
| `/sessions` | Opens the page. `/sessions text` prints the list in Claude instead. |

**Pin, hide and comment from the session.** `/park` and `/close` also take `pin` or `hide` and a comment,
all optional:

```
/park pin need to wrap this by today
/park hide HANDOFF.md old experiment
/park waiting for the vendor
/close PROJ-123
/close anyway pin github #61, finished in a follow-up
```

`anyway` (close and done) and `pin` / `hide` count only as the first words, in that order; a HANDOFF file name
(park) only right after them. Everything else is the comment (at most 2000 characters), which appears on the row
like one you typed. A `/close` that stops at `NOT YET` records nothing. To find the session that closed a ticket,
tick **Done** and search the page for the number (also tick **🙈 Hidden** if you hid it). A comment stays on this
computer and in your backup; a hub gets only the number of comments. To unpin, unhide, edit or delete, use the page.

| `/can-close` first line | Meaning | Type next |
|---|---|---|
| 🟢 `GOOD TO CLOSE` | nothing open | `/close` |
| 🟡 `NOT YET: N items, all saved in HANDOFF.md. Safe to exit.` | open work, all written down, already parked | `/exit` |
| 🟡 `NOT YET: N items, all saved in HANDOFF.md. Park to save the session, then exit.` | open work, all written down, not parked yet | `/park`, then `/exit` |
| 🔴 `NOT YET: N items, U not saved.` | something would be lost | save it (usually `/park`), then `/exit` |

**Which HANDOFF a session writes.** `/park` updates the file this session owns and never touches another
session's file unless you name it: `/park HANDOFF.md` takes that file over. With no file of its own it writes
`HANDOFF.md`, or `HANDOFF-<name>-<id8>.md` (`<id8>`: the first 8 characters of the session id) when other HANDOFF
files already exist.

**Resume a parked session** with the command on its card or on the page, for example
`cd "C:\work\app"; claude --resume "<session id>"`.

### Your own commands

Put your files in one folder and point the installer at it once:

```powershell
cd C:\tools\claude-tracker
python tracker.py install --from C:\path\to\my-commands
python tracker.py wsl-setup <distro> <linux-user>    # only if you use WSL
```

A file there named `park.md`, `close.md`, `can-close.md`, `handoff.md`, `sessions.md` or
`session-rules.md` replaces the built-in one of that name. The others stay built in, and `install` says which it
used. The folder is remembered (in `tracker-machine.json`) for every profile and for WSL; `install --from off` goes
back to the built-in files. **Edit the files in your folder, never the installed copies**, then run `install` (and
`wsl-setup`) again; `selftest` says when they differ. If the folder cannot be read, or a file in it is empty, not
UTF-8 or has an unknown placeholder, or if it is a folder `install` writes to (such as `.claude\commands`), `install`
stops and changes nothing. It warns about a file with a fixed path to `tracker.py` (a copy of an installed file) and
about a `park.md` or `close.md` without its `mark` call.

These files become commands Claude Code runs with the permissions they list, so use only a folder you trust.

**Start from the built-in files:** copy [commands/](commands) and [docs/session-rules.md](docs/session-rules.md) from
the clone into your folder and edit the copies. A command file is an ordinary Claude Code custom command: a header
with `description` and `allowed-tools` (the permissions), then the text. `$ARGUMENTS` is what you typed after the
command, and a line with `` !`...` `` runs that program and puts its output in the text.

**What your files must keep** so that sessions stay tracked:

- `/park` and `/close` record with `{{TRACKER}} mark park` or `{{TRACKER}} mark done`: a command in the
  file, not a hook.
- Line 1 of a HANDOFF is `self.owner_line` exactly as `status` prints it.
- Next steps and open questions are list items under markdown headings (`##`) that contain `Next steps` and
  `Open questions`. `install` warns when your `session-rules.md` does not mention these.
- Placeholders filled in at install: `{{TRACKER}}` (how to run `tracker.py`), `{{RULES}}` (path of the installed rules
  file), `{{RULES_READ}}` (the same path as written in a `Read(...)` permission) and `{{RESUME}}` (the command that
  resumes this session).
- Run `tracker.py` as `{{TRACKER}} <args>` with nothing chained before or after, or the permission does not match.
- The built-in commands ask your `session-rules.md` for **section A** (which HANDOFF to write and how) and **section D**
  (the outstanding check, whose first line holds `GOOD` or `NOT YET`; `/close` acts on it). If you replace
  only the rules file, keep both.
- Commands you can use: `status`, `mark`, `note`, `intents`, `exclude`. `note park` or `note close` takes the
  command's arguments on standard input (never on the command line) and records `pin`, `hide` and the comment. `status` prints `self` (`id`, `owner_line`,
  `own_file`), `git`, `handoffs` (`file`, `modified`, `branch_line`, `next_steps`, `open_questions`, `owner`,
  `owner_name`, and `owner_last_mark` on another session's file), `learn` and `claude_md` (facts about `LEARN.md` and
  `CLAUDE.md`, for your own rules; the built-in ones do not use them). `exclude` takes file names. `mark` prints a line
  starting with `ERROR` when it fails. `intents` prints one JSON line per session (`session_id`, `intent`, `at`,
  `name`, `cwd`), or `NO_INTENTS`.

In WSL, `tracker.py` itself is a copy that changes only when you run `wsl-setup`.

### From the command line

```powershell
python tracker.py                      # running, parked and not-parked sessions
python tracker.py list --all           # also done ones and headless runs (--json for machine-readable)
python tracker.py dismiss <name or id> # hide a session from the lists (it moves to Done)
python tracker.py lineage <id>         # earlier IDs of a session that used /clear
python tracker.py areas --suggest      # propose project areas for the page (Project areas)
python tracker.py asks                 # sessions whose last reply asks you something (--test "<text>" to try a pattern)
python tracker.py update               # is there a newer release? (--now takes it, Update)
python tracker.py open                 # open the page if the server runs
python tracker.py open-app             # open the taskbar app's window (Notifications and the taskbar app), else like open
python tracker.py machine              # this machine's id, label and time zone (This machine)
python tracker.py machine --label "office laptop" --timezone Asia/Singapore   # change the label and time zone
python tracker.py hub                  # the hubs this machine sends its sessions to, tokens masked (Hubs (v2))
python tracker.py hub --add http://office-laptop:47321 --token <token>   # add a hub and this machine's token (Hubs (v2))
python tracker.py hub --remove http://office-laptop:47321                # remove a hub and its token (Hubs (v2))
python tracker.py mcp                  # read-only server for an agent; Claude Code starts it (Ask an agent)
python tracker.py serve                # run the page server in this window (--no-browser: do not open the page)
python tracker.py hub-serve            # on a hub: list machines; add or remove one, viewer key (Hub mode)
python tracker.py backup               # back up now, as the daily task does (Back up)
python tracker.py move-out <id>        # pack a session for another computer (Move a session to another computer)
python tracker.py session-pull         # move a waiting session in (Move a session to another computer)
python tracker.py session-check        # what happened to the moved sessions, and what to do (What happened?)
python tracker.py uninstall            # remove the hook and the session commands (Uninstall)
```

## The page

| Group | Means |
|---|---|
| Moved in | Windows, with [session move](#move-a-session-to-another-computer) set up or two or more profiles: first in the list, only while it has rows. A session [copied to another profile](#move-a-session-to-another-profile) and not accepted there says **Waiting: move in from <profile>** and gives the steps. From another computer: **Waiting: move in from <computer>**, with **Move in** on the row, or **Moved in from <computer>** for one that arrived and was not started here yet (also a parked or closed one). **Last active** is when it was moved out, or when it arrived |
| Running | Claude Code is open for that session. Status: working, ✋ waiting for you (a permission prompt), asks you (❓, see below), new reply, idle |
| Parked | `/park` was typed, then the window was closed. Shows the next step and a resume command |
| Ended without /park or /close | The window was closed without either (`python tracker.py` calls it NOT PARKED) |
| Moved out | Windows, with [session move](#move-a-session-to-another-computer) set up or two or more profiles: the session is on another computer or in another profile now. **State** says **Moved to <computer or profile>**, or **Waiting for <computer or profile>** while it is not accepted; **Last active** is when it was moved (blank when no time was recorded). Those waiting always show; the others once the **moved out** checkbox is ticked. No resume command: it cannot be resumed here |
| Done | `/close` was typed, or the row was dismissed. Not shown until the **done** checkbox is ticked |

- **The dot** before a row says how the session stands; point at it to read it. Green: running. Yellow: parked. Grey:
  done, or ended with `/exit` without `/park` or `/close`. **Red: aborted**: it never exited (crash, restart or closed
  window), in whatever group it is: a parked or done session stays in its group and only its dot turns red. The
  **🔴 Aborted** tick box under **Views** lists the aborted sessions of every group, Done too (also with **done** not
  ticked, and in folded groups), newest activity first within each group, so that after a restart you can resume them
  one by one; a resumed session leaves it. Its number leaves out rows with no saved conversation and hidden rows. A WSL
  session is not marked while WSL's status files cannot be read.
- **Park (stale)** / **Done (stale)**: you typed something after the newest `/park` or `/close` of the session, so its
  HANDOFF is not the latest. Tool results, summaries, task notifications, other agents' messages, commands that get no
  reply (such as `/exit`) and the tracker's own commands do not count. A session with no saved conversation is never
  called stale, and one whose large conversation is still being read is called stale once it has been.
- A window with no conversation, such as the list `claude -r` shows, is not a session: it gets no row. A new session
  whose first message is not written yet is listed, with **nothing to resume yet** instead of a resume command.

- **not resumable (no saved conversation)**: a session that is not running and has no conversation file (its
  transcript in Claude Code's `projects` folder) cannot be resumed; `claude --resume <id>` would say the session does
  not exist. Such a row stays in its group but shows this label instead of a resume command: no **Copy resume
  command** button and no copy icon (a ⊘ instead, with the label when you point at it); its session id still shows.
  It happens when a session was opened and closed before its first message, and when
  Claude Code deleted the conversation: it deletes conversations older than `cleanupPeriodDays` (a setting in its
  `settings.json`, 30 days unless you set it), so raise that setting to keep old sessions resumable. A row continued
  after `/clear` whose newest id has no file resumes the newest earlier id that has one, and is labelled only when
  none has. A running session is never labelled (see **nothing to resume yet** above), nor a WSL session
  while WSL's `projects` folder cannot be read. `python tracker.py` prints
  `resume: not resumable (no saved conversation)` for such a row, and `/all` and the phone view (the copy of this
  list that a [backup](#back-up-optional) makes readable on GitHub) show the label in place of the command.
- **❓ asks you**: the session is idle and its last reply ends with a question ("Shall I push?"), so it waits for
  your answer as much as a permission prompt does. It is highlighted and counted like ✋, until you click
  the row; then it shows **❓ asked** and is no longer counted, so a question you chose to skip does not stay in
  the count (the click only changes the page; each question still gives one notification). Hover over it to read
  the question. What counts as a question: see **ask_patterns** under [Project areas](#project-areas-optional).
- **N pending** on a row: the open items in that session's HANDOFF file, under "Next steps" and "Open questions".
  Items marked finished are not counted and never shown as the next step: `Done 2026-..:`, `Done:` or
  `**Done**` at the start (not "Done criteria ..." or "Done 2 of 5"), `[x]`, a check mark (✅ ✔ ✓ ☑) at the
  start or end, `(done)` at the end, an item struck out whole (`~~...~~`), the indented lines under such an
  item, and items under a subheading that is just `Done`, `Completed` or `Finished`; "None" and an empty `[ ]`
  are not counted either.- **Cost** (optional). Each row shows the session's cost and each group heading the total of its shown rows,
  the same figure as the cost in your Claude Code status line: Claude Code's own estimate at list price (on a
  Pro or Max subscription it is not your bill). It adds up across `--resume`, and a session split by `/clear`
  shows the sum of its parts. It needs the [status-line](https://github.com/singhrohit90/status-line) script
  (v1.1.0 or newer) as your status line: it saves the cost to `~/.claude/session-cost/`, which `install` and
  `wsl-setup` create. Sessions with no status line (headless runs, sessions before this was set up) show none.
- **Filters** in the sidebar on the left (above the list in a window narrower than about 1236 pixels): under
  **Views** "✋ Waiting for me", "🔴 Aborted", "📌 Pinned" and "🙈 Hidden" (the **⋯** after VIEWS opens **❓ patterns**,
  **Unpin all** and **Unhide all**); under **State** the groups; under
  **Where** Windows / WSL (shown once WSL is set up or has sessions); under **Machines** and **Profiles** (each shown
  with more than one); under **Project** the project areas (see
  below; Windows areas, then WSL areas, and filters with no sessions are dimmed). Each filter is a tick box, and
  several can be ticked; **All** clears the others. Each filter's number counts the sessions that pass the ticks of all
  the other sections, so it shows what ticking it would add to your choice (the search text counts for none, and the
  ✋ count in the tab title and on the app icon always counts every session); an option at 0 is dimmed and can still be
  ticked or unticked. The bottom of the sidebar holds two groups, each shown only when it
  has something to show: the backup (last backup, **Back up now**) and the hub controls (**All machines**, the restart
  note, the last send to each hub, **Sync now**, **Check connection**). In a window at least 1236 pixels wide and 800
  pixels tall they stay in view while the sidebar scrolls; in a narrower or shorter one they scroll with the filters,
  below them. Under them is the running version, or under the title in a window less than 800 pixels tall ([Which version is running](#update)). **Expand all** (it reads **Collapse all** while every shown row is open), the search box, the done / headless /
  WSL boxes and **⚙ Settings** stay in the bar above the list, which starts with this machine's name (its label,
  [This machine](#this-machine)); the tab or window title ends with the same name. Press **/** (when not typing in a box) or
  **Ctrl+E** to jump to the search box; **Esc** there clears it. In a normal Chrome tab Ctrl+E may go to the
  address bar instead, so use /. The box finds words in a session's name, folder and comments, and a session by its
  ID: type all of it or its first characters (an ID it had before `/clear` works too).
  Ticking the **headless** checkbox also shows `claude -p` runs (Claude Code run by scripts, with no window) and the session IDs a
  session leaves behind when you type `/clear`. Click a group heading to collapse it. A session that just
  ended stays in Running for 4 s with "exiting…", "parking…" or "closing…". The live status (working, ✋, ❓,
  new reply) updates every 2 s; the full list every 30 s. What a row says updates in place at the next 30 s refresh: its name (after `/rename`), status text ("running, 5 min ago", "exited just now"), dot
  colour, pending count, live label and diff buttons. Only changes that move rows (a session changing group,
  a new or removed row) wait while you are using the list, so a click never lands on a row that just moved:
  while a button is pressed, text is selected, a repo menu is open or a comment box has the cursor, while the
  pointer rests on the
  **N changes waiting: show** button at the bottom, and while the pointer is over the list, the bar above it or
  the sidebar (a row, a heading, the red warnings box, a filter) and you moved it, scrolled or typed in the last 10 s. They show at
  once when the tab is hidden, within a second of the pointer leaving the list, bar and sidebar, after 10 s of a still
  pointer, or when you click that button (it reads "list updated: show" when only the order changed). Searching,
  a filter or Expand/Collapse all also shows them. A click on the list, bar, sidebar or warnings within half a second
  of them moving is dropped with a note to click again, and so is the first click after rows moved under a
  pointer that has not moved since.
  With **Waiting for me** ticked, the list updates as soon as a session starts or stops waiting (unless a button
  is pressed, text is selected, a repo menu is open or a comment box has the cursor).
- **Pin (📌).** Point at a row and click the 📌 before its name to pin it: it then shows first in its own group
  (Parked, Ended without /park or /close, ...; in Running, before the rows waiting for you), with the 📌 always
  visible. Click it again to unpin. The **📌 Pinned** tick box shows only pinned rows, and **Unpin all** (in the **⋯** menu after VIEWS, shown while
  anything is pinned; asks first) clears every pin. Pins and hides are kept by the page server in
  `~/.claude/session-marks.jsonl` ([Files](#files)), so every browser shows the same ones; the phone view does not
  show pins. A pin stays on its row after `/clear`, and when its row leaves the list (Done unticked, WSL off)
  it shows again when the row comes back. **After updating from 3.0, open the page once:** that browser's old pins
  and hides are taken over then, and until then a session you had hidden is still sent to a hub.
- **Columns.** Each group's rows sit under column names: Session, Where, State (the live status: working, ✋, ❓, new reply; for a moved session, where it is), Project, Last active, Tasks (the
  **N pending** count), Cost
  and Artifacts (in a narrower window some columns drop out with their names: between about 1253 and 1465 pixels Where and Tasks,
  below about 1253 pixels Project, and below about 990 pixels more). In the Project column the ⧉ before
  the folder copies the session's resume command (not while it runs) and a click on the folder opens it in File Explorer; **diff**
  follows the folder. **Artifacts** shows ↗ and how many pages the session published; open the row for the links.
  **Last active** shows how long ago (default), the clock time, or both: click the column name, or choose in
  **⚙ Settings > Display > Last active** (saved in this browser). Past a day it always shows the date and time.
- **Hide (🙈).** Point at a row and click the 🙈 after its name (or **🙈 Hide** in its details, shown when you click the row) to take it off the
  list: it leaves the counts, the cost totals and **Expand all** too. Tick **🙈 Hidden** in the sidebar to list only
  the hidden rows, greyed, with 👁 to unhide one; **Unhide all** (in the **⋯** menu; asks first) shows them all again. Hidden rows are kept
  like pins, and the tick is not saved, so a reload hides them again. **A hidden session never leaves this
  computer as a session:** it is not sent to a hub, not shown on a hub's **All machines** page, left out of the
  phone view, and left out of Claude's tracker answers (which say how many). Your backup still holds it. A hidden
  session that waits for you still counts in ✋ Waiting for me on this page, is listed when that is ticked, and
  still notifies you here (mute it with 🔕 to stop that). If the marks file cannot be read, or a line in it is
  damaged, nothing is sent (for the WSL user's file: no WSL session), and the page names the line. Hiding a session also hides the ones it went on
  as after `/clear`. A
  `/park hide` typed in WSL takes effect when WSL is next read (the page open with its **WSL** box ticked).
- **Mute (🔕).** Point at a session row and click the 🔕 after its name (tooltip **No notifications for this
  session**) to stop its Windows notifications; click it again to unmute. See
  [Notifications](#notifications-and-the-taskbar-app-windows).
- **The opened row.** Click a row to open it. The first line says what matters, with the buttons beside it (under it in
  a narrow window): the next step, or for a session that just moved in what was known of it on the other computer
  (**Was parked on** / **done on**), or else its state; under it when it started, ended and was parked. One button is
  filled (**Copy resume command**, or **Copy rename to Done** for a running one); **🙈 Hide** and **Dismiss** are plain.
  Then, where there are any: the **Move in note**, comments, artifact links, and a move that nobody has accepted yet.
  Two folded lines hold the rest: **Moved N times, last …** (the moves, newest first, and **What happened?**) and
  **Folder, session ID and times** (folder, HANDOFF, resume command, session ID with a small copy button, and the full
  times). A fold you opened stays open while the page refreshes.
- **Comments (💬).** Notes of your own on a session, for example what you were testing in it. Expand the row (click it):
  its comments are there; on a row without any, click **💬 Add comment**. Then type in the box (one line until you use it) and press Enter (Shift+Enter for a
  new line) or click **Add comment**;
  each comment shows when it was added, with small **edit** and **delete** links: edit changes the text in
  place (save with Enter, cancel with Esc; the comment then says "edited"), delete asks first and removes
  it for good, also in your other windows and tabs. A row with comments shows a
  **💬 N** bubble after its status time; point at it to read the last comment, click it to open the comments.
  The search box also finds words in comments. Up to 2,000 characters each. Comments are kept by the page
  server in `~/.claude/tracker-comments.json` (Files), so every browser and the app window show them; they stay
  on the row after `/clear`. Text typed but not added stays in the box when the list refreshes. A session
  listed twice (a copy in WSL and one in a Windows profile) shows the same comments on both rows, and each row
  opens and closes on its own. Not on old
  rows imported from Notion by an earlier version (`tracker-legacy.json`), which have no session ID.
- **Folder (📂).** Click a row's folder path to open it in File Explorer (brought to the front). WSL folders
  open through `\\wsl.localhost\<distro>`.
- **diff.** Shows what a repo has committed and not pushed. A row gets a **diff** button when its folder is a
  git repo (or inside one). A folder holding several repos gets one **diff ▾ n** button with a menu of them (an expanded row shows
  the same menu as **Show diff ▾ n**).
  A folder with no repo gets none. Windows repos open as a side-by-side diff in VS Code or IntelliJ; WSL repos
  open a new Windows Terminal tab (`q` quits the diff, `exit` closes the tab). The server first runs
  the diff command with `--plan` (30 s limit) and starts the diff only when something is ahead; otherwise the
  page says why nothing opened. The viewer appears after about 10 s, because both runs fetch first.
  While a Windows diff is open its button reads **diff (open)** and a red **■ stop** button appears next to it
  (in a repo menu, next to that repo). **■ stop** ends the diff program, so no more files open; the file already
  in the viewer stays open, and the viewer itself (VS Code, IntelliJ) is never closed: the stop spares every Windows GUI program. A stopped diff does not
  check whether the repo changed while it was open (no red box), and may leave the diff tool's temp copies of
  the files behind. Pressed in the first seconds, while git still fetches, it can leave a `.lock` file in the
  repo's `.git` folder; the page then names it, and git refuses to run there until you delete it (do that once
  no git command is running in that repo). A Git Bash shell whose parent has already exited cannot be traced
  from the diff, so it is not ended: for git-pushdiff that is only the shell waiting on the open file, which
  exits when you close that tab. A WSL diff has no stop button: it runs in its own Windows Terminal tab (named
  "diff <repo>"), so after you start one, the same spot shows **⌨ q / Ctrl+C in terminal** as a reminder: press
  `q` (or Ctrl+C) in that tab to end the diff, then `exit` to close it. Click the note to hide it; a page reload
  also clears it.
  The diff itself comes from a separate program, by default
  [git-pushdiff](https://github.com/singhrohit90/git-pushdiff). Install it in Git Bash (Windows rows), and again
  in WSL for WSL rows:
  ```bash
  git clone https://github.com/singhrohit90/git-pushdiff.git && cd git-pushdiff && sh install.sh
  ```
  The button appears only where that program is installed (checked every 5 minutes, so reload a
  few minutes after installing it); without it the rest of the page works the same. To use another program, or
  to turn the buttons off, set `"diff": {"command": "..."}` in `tracker-config.json`
  ([Project areas](#project-areas-optional) shows where that file is); any program that follows
  [docs/diff-provider.md](docs/diff-provider.md) works. The command runs on this computer, so the page shows `diff`
  but cannot change it: edit the file.
  On Windows the page watches each diff until its viewer closes: if the repo changed meanwhile (git-pushdiff
  then exits 3), a red box at the top of the page shows its warning until you dismiss it.
- **⚙ Settings** (in the bar above the list, after the checkboxes) opens the [Settings screen](#settings-screen):
  the colour theme, **Last active**, notifications, projects, profiles, hubs ([Hub mode](#hub-mode),
  [Hubs (v2)](#hubs-v2)) and the server's **Restart server** and **Stop server**. The theme **System** (the default)
  follows the browser's light/dark mode, which by default is the Windows setting; Light or Dark is saved in this
  browser only. Opening or closing a row slides its details, with no animation when Windows animation effects are off.
- **Artifacts:** a row's details list the pages that session published on claude.ai, with Claude's own artifact
  tool or the claude-artifacts MCP server's publish tools, newest first, each with a small copy-link button. A page
  the same session deleted (`delete_artifact`) drops off.
- **Back up now** and the last backup time appear once a backup is set up (below).
- The page is served to `127.0.0.1` only; in [hub mode](#hub-mode) other machines reach only the push endpoint and
  the read-only `/all`. Its buttons send a token that changes each time the server starts,
  so a page left open reloads itself once it sees the restarted server (within 30 s, or 1 s after **Stop
  server**; at once when you switch back to it).

### Settings screen

- **The screen.** **⚙ Settings** opens one screen above the list, with its sections on the left (in a row above the
  content in a narrow window). One section shows at a time. **Close**, **⚙ Settings** again or Escape closes it, and
  asks first when something typed is not saved. It says **Nothing here is sent to a hub.**: each machine has its own
  settings. The browser also asks before a reload or closing the tab while typed text is not saved, or a code that is
  shown only once is on screen. After a server restart the page does not reload itself while either is there: copy it,
  then close Settings or press F5. If the
  settings cannot be read, **Retry** reads them again.
- **Display**: the colour theme and **Last active**, both kept in this browser, and this machine's time zone with
  **Change Region**, which opens the Region control ([This machine](#this-machine)). The Region is kept in
  `tracker-machine.json`, which neither Reset changes.
- **Notifications**: the switches and mutes of [Notifications](#notifications-and-the-taskbar-app-windows).
- **Projects**: one card per project of `areas` ([Project areas](#project-areas-optional)) with its name, Windows or
  WSL, its folders (one per line), **Mute**, **Don't send to hubs** (`exclude_areas`), **Save** and **Remove**, a card
  to add one, and the mutes of sessions in no project. A card is one line until you click it: the name, and **not sent
  to hubs**, **muted** or **not saved** where that applies. Renaming a project keeps its mute and its hub exclusion (the
  change is saved in a few steps, and no step sends what was excluded). Anything that would send more to a hub asks
  first, and a project that is not sent to a hub cannot be removed while it is ticked. A new project goes last: the
  first project that holds a folder wins. The text boxes under **Advanced** ask too, before a change to `areas`,
  `exclude_areas` or `ignore` that may send more to a hub.
- **Profiles**: one row per profile (folder and label) with **Save** and **Remove**, and a row to add one. The page
  only adds folders inside your home folder, because other accounts on this computer can use
  the page too. A folder that is already listed stays as long as you do not change its row. For another folder, edit
  `tracker-machine.json`.
- **Hubs**: **⚙ Settings > Hubs** holds Hub setup and the hub list as text (**Connections**, below); the profile list as text is under
  **Advanced**.
- **Session move** (Windows): the synced folder, the projects folder and the personal profiles of
  [Move a session](#move-a-session-to-another-computer), with one **Save**. Moving a session is done
  on its row, or in a terminal.
- **Server**: **Restart server** and **Stop server** (which asks first).
- **Advanced**: every other one, the project and profile settings as text (folded; open and in full when a
  hand-edited file has a shape the cards cannot show), and the two Resets.
- **Each setting** on the screen has a plain name, one line of explanation and its name in the file, and shows
  its value, its default (from `tracker-config.default.json`) and when a change takes effect: **at the next refresh**, or **Not used by the tracker** for a key the tracker does not know, which is kept
  as it is. True or false and numbers have plain controls; lists and objects are edited as JSON in a box, with
  **Save**. **Remove** takes a key out of the file, so its default applies. `diff` is only shown (above), and a text
  too long to send from the page is refused with a message.
- **Connections (never reset)**: `hubs` (under **Hubs**) and `profiles` (under **Profiles**), kept in `tracker-machine.json`; see [Hubs (v2)](#hubs-v2)
  (Connections) and [Profiles](#profiles-optional). They are not among the keys above, and a `hubs` or `profiles`
  typed there is refused. Hub tokens are never shown on this screen.
- **A refused value.** A value the tracker does not accept is refused with a message that names the key and the
  rule, for example `ask_paragraphs must be a whole number from 1 to 5; nothing saved.` Nothing is written, and what
  was typed stays in the box. The page and `python tracker.py selftest` check with the same rules.
- **Reset to last** puts back the settings from before the tracker's last change, from `tracker-config.json.last`
  ([Files](#files)), and keeps the replaced file as the new last copy, so a second **Reset to last** undoes the
  first: `Restored the last settings. Reset to last again undoes this.` `exclude_areas`, `ignore` and `diff` stay as
  they are now, and `areas` too while `exclude_areas` is in use, so it never starts sending excluded sessions to a
  hub or changes the diff command (a file that does not parse has nothing to keep). When the last copy differs only in
  those, nothing changes. With no last copy yet the button is off and
  the panel says **No last backup yet: the first change makes one.** Only one last copy is kept, replaced at each
  change from the page or the CLI; the CLI's `areas --suggest --write` also keeps its dated `.bak-<time>` copies.
  While tracker-config.json still holds `hubs` or `profiles` that `tracker-machine.json` lacks, it stops with
  nothing changed (`Reset to last stopped, so the hub link and the work profiles are not lost: tracker-config.json
  still holds them and tracker-machine.json does not. Nothing changed.`), since the swap would leave their only copy
  in the last backup; Reset to default stops the same way.
- **Reset to default** writes `tracker-config.default.json` as the whole file:
  `Replaced the settings with the defaults. Reset to last undoes this.` It removes every key without a default,
  such as `areas`, and every mute, but keeps `diff`. While `exclude_areas` names an area or `ignore` holds a pattern, `areas`,
  `exclude_areas` and `ignore` are kept as they are, so the projects and folders they exclude are still not sent to a
  hub: `Replaced the settings with the defaults, but kept areas, exclude_areas and ignore, so the projects and
  folders they exclude are still not sent to a hub. Reset to last undoes this.`
  **The hub link and the work profiles (Connections) are kept.**: when `hubs` or `profiles` are still in
  tracker-config.json it moves them first ([Hubs (v2)](#hubs-v2), Moved once), and when that move cannot finish it
  stops with nothing changed.
- **Asking first.** Each Reset asks first. **Replace the settings with the defaults?** names the keys Reset to
  default removes and says the Connections are kept (and `areas`, `exclude_areas` and `ignore`, while
  `exclude_areas` names an area or `ignore` holds a pattern); Cancel changes nothing.
- **A broken file.** If `tracker-config.json` does not parse, the panel shows why, ending with
  `Saves are refused until it is fixed; Reset to last or Reset to default replaces it.` Saves are refused, both
  Resets still work, and **The text that cannot be read becomes the last backup when you use a Reset.** It is also
  kept as `tracker-config.json.bak-<time>`, since the next change replaces the last backup. The Region and
  Connections sections still show. Two cases stop a Reset, with nothing changed (a file that does not parse is never
  moved, so the tracker looks only for the quoted key names in its text, reading `\uXXXX` escapes; a file that is not
  UTF-8, such as one saved as UTF-16 by Windows PowerShell 5.1, counts as naming every key):
  - The text names `"hubs"` or `"profiles"` and `tracker-machine.json` does not hold that key (for example
    `profiles` on a machine that never moved one): the file may hold the only copy, so the panel ends with
    `Saves and both Resets are refused until it is fixed by hand, since it may still hold hubs or profiles that
    tracker-machine.json does not have.` and both Resets stop, starting
    `Reset to last stopped, so the hub link and the work profiles are not lost:` (or
    `Reset to default stopped, ...`). Fix the file by hand (`python tracker.py selftest` says where). A key already
    in `tracker-machine.json`, such as `hubs` after the move, stops nothing.
  - The text names `"exclude_areas"` or `"ignore"`: the defaults would send the projects and folders it may exclude
    to a hub, so the panel ends with `Saves are refused until it is fixed; Reset to last replaces it. Reset to
    default is refused, since the file may name exclude_areas or ignore.` Reset to default stops with `Reset to
    default stopped, so the projects in exclude_areas and the folders in ignore are not sent to a hub:
    tracker-config.json does not parse and may name exclude_areas or ignore. Fix it by hand (python tracker.py
    selftest says where), or use Reset to last. Nothing changed.` Reset to last still works.

  If a Reset cannot write the file after it kept the `.bak-<time>` copy, its message names that copy:
  `...; the old file was kept as tracker-config.json.bak-<time>.`

### The saved index

The page server saves what it has read from Claude Code's transcripts in `~/.claude/tracker-index.db` (SQLite, part of
Python; one file, also with several profiles), so a restart reads only what was added since.

- **What is in it:** for each transcript it read for a listed row: its path, session ID, size and time, how far it was
  read, a hash of the last 1024 bytes before that point (a fingerprint, not the bytes), its title (`/rename`) and its
  artifact links (address, title, version, time). **No conversation text.** With a hub it also keeps, per pairing, when
  that hub last accepted the list and one fingerprint per session (no address, no token), for
  [the sent and waiting counts](#how-sending-works).
- **Deleted conversations:** Claude Code deletes conversations after `cleanupPeriodDays`. Their artifact links and
  titles stay in this file and on their rows, so treat it as data to keep, not as a cache. A conversation deleted
  before the tracker ever read it cannot be recovered. While WSL cannot be reached, saved links show too.
- **First start:** large conversations are read beside the page, which does not wait; the **Artifacts** heading says
  `reading 40 of 190` until that is done (a narrow window has no Artifacts column, so it shows nothing). Stopping the
  server keeps what was read. A row not yet read can show its folder name instead of its title for a moment, and a hub
  gets its links with a later send.
- **Who opens it:** the page server writes it; the MCP server and the backup only read it. Hooks and the other
  commands never open it. A tracker inside WSL has its own. It is not used on a network share.
- **If something is wrong:** a damaged file is renamed to `tracker-index.db.damaged-<time>` (never deleted), a new one
  is built, links are loaded back from the backup's copy, and the foot of the page says so. A file written by a newer
  tracker is left untouched. When it cannot be saved (disk full, locked), the tracker works from memory and says so
  once in `tracker.log`.
- **Backup:** with a [backup](#back-up-optional), links and titles go to `machines/<id>/tracker-links.json` as text;
  the database itself is never copied.

## Notifications and the taskbar app (Windows)

You do not need to keep the page open to see that a session needs you.

- **Notifications.** When a session has been stuck on a permission prompt (✋) for 5 seconds, or has
  been idle for 5 seconds after a reply that asks you something (❓), the page server shows a Windows
  notification with the app icon: the session's name after ✋ (a prompt) or ❓ (a question), what it waits for
  or the question, and its folder in small text (`WSL ` before a WSL folder). A question is shown in full up to
  about 120 characters, cut at a word, without markdown marks such as `**` or `` ` ``:

  ```
  ✋ my-project-261208                    ❓ my-project-261208
  approve Bash                           Shall I push the branch now?
  C:\work\my-project                     WSL /home/me/my-project
  ```

  The icon is written to `toast-icon.png` in `~/.claude` (see Files); if that fails, the notification comes without it. Click it (or
  **Open tracker**): with the taskbar app installed (below), that opens its window or brings it to the front;
  without it, the page opens in your default browser. (The click runs `tracker.py open-app` through the URL scheme
  `claude-tracker:`, which the server registers for your user when it shows a notification.) One notification each time a session gets stuck; a prompt you answer within 5 seconds
  gives none (the delay is the `notify_after` setting). Sessions already waiting on a prompt when the server starts get one too; a question asked before
  it started (overnight, before sign-in) gets none, but still shows ❓ on the page. It works with no browser open, as long
  as the page server runs: install the Startup shortcut (Install step 5), or double-click `sessions.cmd` after each
  sign-in. WSL sessions are included only while the page is open with its **WSL** box ticked (and for 3 minutes
  after). A notification that fails to show is tried again after 15 s (or `notify_after`, if longer), at most 3
  attempts in all (`notifications:` lines in `tracker.log`).
- **Taskbar app.** In Chrome or Edge, open the page and choose **Install** (the icon at the right of the address
  bar, or the menu: Chrome: Cast, save and share > Install page as app; Edge: Apps > Install this site as an app).
  Keep the proposed name **Claude sessions**: the tracker finds the app by that name, and if it is renamed,
  notification clicks and the shortcut open the browser instead. Pin it to the taskbar. While its window is
  open, also minimised, the taskbar icon shows how many sessions wait, the same number as the page title's
  `(n)`. With the window closed there is no number, but the notifications still come. Once the app is installed,
  `sessions.cmd` and the Start-menu shortcut `claude-session-tracker` open the app window (or bring it to the
  front) instead of a browser tab (on the default port only: the app always loads port 47321, so with another
  `TRACKER_PORT` the browser opens); `python tracker.py open` still opens the browser.

One-time Windows setup (Windows 11 names; on Windows 10 these are Focus assist and its Priority list, not tested):
1. The first notification registers the name **claude-session-tracker** for your user (registry key
   `HKCU\Software\Classes\AppUserModelId\ClaudeTracker.Sessions`). Windows then asks once whether to
   **allow important notifications** from claude-session-tracker (Windows' name for notifications that may show
   during Do not disturb): choose **Allow**.
2. **Do not disturb should not hide these.** It is meant to stop people interrupting you, not to hide a session
   that cannot go on without you. Settings > System > Notifications > **Set priority notifications** > **Add
   apps** > claude-session-tracker. The notifications are sent as important ones, which then come through.
3. Settings > System > Notifications must be on, with claude-session-tracker allowed.

**Choose what notifies you.** These settings belong to this machine: each machine decides for itself, and they are
never sent to a hub or taken from one. On the page, **⚙ Settings > Notifications** shows them
([Settings screen](#settings-screen)), which says **Takes effect at once**: every change counts within a
second, with no restart.
- **Windows notifications**: all on or off (`notify`). Off: nothing notifies.
- **Notify when**: **✋ a permission prompt** and **❓ a question**, each on or off (`notify_kinds`).
- **After** n **seconds** (`notify_after`: 0 to 3600, default 5; the server checks every second, so `0` notifies
  within a second).
- **Projects**: every project area, then **Others** and **Others (WSL)** (the sessions in no area), each with
  **Mute** / **Muted**. A muted project's sessions never notify, also a session that is not muted itself
  (`notify_mute`).
- **Muted sessions**: the sessions muted on their row, each with **Unmute**.

More about these:
- **The row mute.** To mute one session, point at its row and click the 🔕 after its name (tooltip **No
  notifications for this session**). A muted row keeps its 🔕 shown, and a click unmutes it.
- **After `/clear`.** A mute stays on the row after `/clear`, like a pin: the row's earlier session ids count too,
  and **Unmute** clears all of them. Old Notion rows and skill batch rows have no 🔕.
- **No replay.** A session that starts waiting while it or its project is muted, or while its kind is off, is not
  notified later, not even after you unmute it or switch the kind back on. The next time it waits, it is.
- **Off Windows** the section says **Notifications show on Windows only** and still saves.
- **Upgrades.** A `tracker-config.json` from before this version, with no `notify_kinds` and no `notify_mute`,
  notifies exactly as before.
- **In the file instead:** `"notify": false`, `"notify_after": <seconds>`, and `notify_kinds` / `notify_mute` as in
  [Project areas](#project-areas-optional). Mutes live in this file, so a copy of it carries them, and Reset to
  default clears them.

## Add WSL (optional)

Track the Claude Code sessions of one Linux user in a WSL 2 distro on the same page, tagged **WSL**. Windows
reads that user's `~/.claude` through `\\wsl.localhost\<distro>`; nothing is synced and no second server runs.

1. In WSL, install Claude Code and run `claude` once as a regular (not root) user whose home is
   `/home/<linux-user>`, so `~/.claude` exists. Distro and user names may hold letters, digits, `.`, `_` and `-`
   (anything else prints the usage line). Windows must offer `\\wsl.localhost` (Windows 11, or Windows 10 with a
   current WSL from the Microsoft Store; check with `Test-Path \\wsl.localhost\<distro>`). WSL needs
   `python3` at `/usr/bin/python3` (Ubuntu and Debian have it).
2. In PowerShell, from the clone (find the distro name with `wsl -l -v`):
   ```powershell
   python tracker.py wsl-setup <distro> <linux-user>
   ```
   For example `python tracker.py wsl-setup Ubuntu-24.04 alex`. It copies `tracker.py` to that user's
   `~/.claude/tracker/`, sets the same start/end hook in their `~/.claude/settings.json` (backup first, other
   hooks kept), writes `/park`, `/close`, `/can-close` and `/handoff` for WSL (not `/sessions`), and
   records the distro and user in `$env:USERPROFILE\.claude\tracker-wsl.json`.
3. Check it, inside WSL (a bash command):
   ```bash
   /usr/bin/python3 ~/.claude/tracker/tracker.py selftest
   ```
   No line may say `FAIL`. Then start `claude -n wsl-test` in WSL: the page lists it under Running, tagged WSL.
4. Restart other open WSL sessions so the hook runs for them.

If step 2 says there is no WSL distribution of that name, the name is wrong (`wsl -l -q` lists them) or WSL is not
installed; skip this section on such a computer. If it says `Not found: \\wsl.localhost\...`, the user name is wrong,
or Claude Code was never run as that user. Run `wsl-setup` again after each [Update](#update). `python tracker.py wsl-setup off` stops
reading WSL; the hook inside WSL stays until you remove it ([Uninstall](#uninstall)).

Notes:
- A WSL session counts as running when Claude Code's status file is there and that process (its
  `/proc/<pid>/stat` start time) still runs. This is read as a file; nothing is started inside WSL.
- The **WSL** box in the bar above the list (shown once set up) stops the page's refreshes from reading WSL while
  unticked. While it is ticked, the page keeps WSL running, because reading `\\wsl.localhost` starts a stopped
  distro. Dismiss and Back up now still read WSL once.
- Resume commands shown for WSL rows are PowerShell commands, for example
  `wsl -d <distro> -u <linux-user> --cd "/home/<linux-user>/project" -- bash -lic "claude --resume <id>"`.

## Profiles (optional)

A profile is a Claude Code config folder that you use by setting `CLAUDE_CONFIG_DIR`, for example a work login
in `$env:USERPROFILE\.claude-work` next to your personal `$env:USERPROFILE\.claude`. To track several, list them
on the page under **⚙ Settings > Profiles**, one row each (or as text under **Advanced**, **Profiles as text**, the profile part of
**Connections (never reset)**), which keeps them in
`~/.claude/tracker-machine.json` (always the default folder, also when `CLAUDE_CONFIG_DIR` is set):

```json
"profiles": [{"dir": "~/.claude", "label": "personal"}, {"dir": "~/.claude-work", "label": "work"}]
```

They may also be listed in `~/.claude/tracker-config.json`, in the same form, before the first install, when there
is no page yet; `install` moves them to `tracker-machine.json` (see [Hubs (v2)](#hubs-v2), **Moved once**).

- No `"profiles"`, or `[]`, keeps the single folder as before.
- Each entry needs an absolute or `~` folder and a label of 1 to 24 characters. Labels must differ (letter case
  ignored), and folders too. A folder name with `"`, `$` or a backtick is not allowed (it would break the
  PowerShell resume command). An invalid entry is skipped, and `selftest` reports it.
- The list is complete: leave `~/.claude` out and its sessions are not shown (`selftest` says so).
- WSL stays one source; its rows have no profile label.
- The shared files stay in the default folder `~/.claude`: `tracker-config.json` (with `"ignore"` and `"areas"`),
  `tracker-machine.json` (with `"profiles"` and `"hubs"`), `tracker-wsl.json`, `tracker-legacy.json` and `tracker-comments.json`. The list, the page server and the hook
  read them there also when they run inside a work session (`CLAUDE_CONFIG_DIR` set). Each profile folder keeps
  its own session files, `session-cost`, transcripts and `tracker.log`.
- Each profile's hook logs its errors in that profile's own `tracker.log`; the "last hook error" under the list and
  on the page is the newest of them, after its profile label (`work: <time> hook error: ...`).

Then run `python tracker.py install` (every profile; a profile folder must already exist, so start Claude Code
once with `CLAUDE_CONFIG_DIR` set to it first) or `python tracker.py install --profile work` (only that one).
With `"profiles"` set, the folder a session is saved in decides its resume command (the project never does),
wherever the command is shown, `/park` card included. A work folder's starts with
`$env:CLAUDE_CONFIG_DIR = "<folder>"; `. That variable stays set in the PowerShell window, so the default folder's
starts with `Remove-Item Env:CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue; `, and either can be pasted into any
window. An old Notion row with no conversation file counts as the default folder's. WSL rows, and everything without
`"profiles"`, have no prefix. A folder name that holds a character the shell would act on inside double quotes (such
as `$` or a backtick) is written in single quotes, so that pasting the command only changes folder. After changing `"profiles"`, run `install` again for the `/park` cards.
`python tracker.py uninstall` removes the setup from every profile.

On the page, the Machines and Profiles sections of the sidebar and the profile label under the Windows / WSL tag
in the Where column appear only with more than one profile (that column is hidden from about 1253 to 1464 pixels
wide, as Where is today). Dismiss writes into the row's own folder; comments and pins work as before.

### This machine

`~/.claude/tracker-machine.json` holds this machine's id, label and time zone, and also the hub list `hubs` and the
work profiles `profiles` ([Hubs (v2)](#hubs-v2)), and the folder of [your own commands](#your-own-commands)
(`commands_from`; if you delete the file, run `install --from <folder>` again). The page server, `install` or
`python tracker.py machine` create it; the id never changes. The label starts as the computer name, and the time
zone as `"UTC"` on Windows (the system zone on Linux). `python tracker.py machine --label "office laptop"` and
`--timezone Asia/Singapore` change them. A backup never copies this file itself: it writes only the id, label, time
zone, `hubs` and `profiles` into `machines/<id>/machine-settings.json` ([Back up](#back-up-optional); never
`hub_tokens` or `hub_pending`). Deleting the file gives this machine a new id. Deleting it also drops `hubs` and
`profiles` here: copy them out first from **⚙ Settings**, **Connections (never reset)** under **Hubs** and, for the
profiles, **Advanced** (or read them in that backup file), and save them there again afterwards. Never copy `machine-settings.json` onto another laptop:
two machines would share one id.

On the page, **⚙ Settings > Display**, button **Change Region**, shows and changes the time zone
(the Region): pick a zone from the list, type a country or a major city (`India`, `Delhi`, `Beijing`) or a zone name
such as `Europe/London`, or press **Use this browser's zone**. A name that is not a zone, or one this browser cannot show, is
refused and nothing is written. Every time on the page is shown in the Region, and the footer names it
(`times in this machine's Region (Asia/Singapore)`); an empty or unknown Region shows UTC, and the footer says why.

The first page load sets the Region from the browser's zone when nobody chose one, so a Windows machine does not
switch to UTC after this update. From this version on, a save with **Change Region** or `python tracker.py machine
--timezone` counts as a choice, and the browser never changes the Region after that. A machine file with no such
mark (from before this version, or new) counts as chosen when it holds a zone other than `UTC` and other than the
system's own zone (Linux and WSL start from it), so the first page load never replaces a zone set with `machine
--timezone`. A file holding `UTC` or the system zone with no mark is filled from the browser once. The Region
stays changeable with **Change Region**.

### Check a work profile

Do this once with a real work session, after setting up `"profiles"`:

1. `python tracker.py install`, then `python tracker.py selftest`: no `FAIL`, and the `profile work:` lines say the
   hook and the commands are installed.
2. In a new PowerShell window:
   ```powershell
   $env:CLAUDE_CONFIG_DIR = "$env:USERPROFILE\.claude-work"
   mkdir $env:TEMP\work-test; cd $env:TEMP\work-test; claude -n work-test
   ```
   Accept the folder-trust question.
3. In the first window, `python tracker.py` lists work-test under RUNNING. On the page, the sidebar's Profiles
   section shows work (tick it to see only work rows); in a window wider than about 1465 pixels the row also shows
   work under its Windows tag (that column is hidden from about 1253 to 1464 pixels). And
   `Get-Content "$env:USERPROFILE\.claude-work\session-events.jsonl" -Tail 1` shows its start line.
4. In the work session, `/park`: no permission prompt for tracker.py, and the card's Resume line starts with
   `$env:CLAUDE_CONFIG_DIR`. `/exit`, and the row moves to Parked; `python tracker.py dismiss work-test` removes it.
5. If work-test shows under RUNNING but step 3 finds no start line, the work profile's organisation-managed
   settings did not run your hooks: the session is listed only while it runs (from Claude Code's own status file)
   and its end is not recorded. Keep the selftest output and that result before relying on profile tracking.

## Project areas (optional)

The built-in sidebar filters are the same for everyone: Views (✋ Waiting for me, 🔴 Aborted, 📌 Pinned, 🙈 Hidden), State
and Where (Windows / WSL); the Project filters come from your config.
Your own settings go in one file, `$env:USERPROFILE\.claude\tracker-config.json`, which is not in the repo:

- **areas**: extra filter buttons by where a session's folder is, for example "work" and "personal";
- **ignore**: folders whose sessions are never tracked, for example throwaway test folders.
- **diff**: which program the **diff** button runs (default `git pushdiff`; `{"command": ""}` turns the button off), see
  [docs/diff-provider.md](docs/diff-provider.md).
- **notify**: `true` (the default) or `false` switches every Windows notification on or off (see
  [Notifications](#notifications-and-the-taskbar-app-windows)); the Settings screen saves `true` or `false`.
- **notify_after**: seconds a session must need you before it is notified (0 to 3600, default 5, `0` at once;
  any other value uses 5 and `selftest` says FAIL).
- **notify_kinds**: which kinds of waiting notify, each `true` or `false`; a missing member is on. Example:
  `"notify_kinds": {"prompt": true, "question": false}`: ✋ permission prompts still notify, ❓ questions do not.
- **notify_mute**: the projects and sessions that never notify. Example:
  `"notify_mute": {"areas": [{"env": "windows", "name": "work"}, {"env": "wsl", "name": ""}], "sessions": ["<session id>"]}`
  mutes the project `work`, every WSL session in no area (`"name": ""` is that env's **Others**) and one session.
  It holds at most 500 sessions. It is usually set with the 🔕 on a row and the **Projects** list of the
  [Settings screen](#settings-screen), not by hand.
- **ask_patterns**: when a reply counts as asking you (❓ on the page, and a notification). A list of regular
  expressions, tried on the last paragraph (the text after the last blank line) of the session's last reply only (a `?` in earlier text or in code
  above it does not count; see **ask_paragraphs** below to test more), case-insensitive, with `^` and `$` at the start and end of each line. Without
  this setting: the last paragraph ends with `?` (bold or code marks after it allowed). Setting it replaces
  that default, so keep `"default"` in your list if you still want it; `[]` turns asking off. Example:
  ```json
  "ask_patterns": ["default", "^\\**Question:", "^Shall I\\b", "^Should I\\b"]
  ```
  In JSON each backslash is written twice. A change counts at the page's next status update (2 seconds), with
  no restart. A pattern that is not a valid regular expression, or an entry that is not text, is skipped and
  named once in `tracker.log` and by `selftest` (a value that is not a list falls back to the default). Try a
  pattern before saving it:
  ```powershell
  python tracker.py asks --test "Question: which site first"
  ```
  It prints `match: <pattern>` (exit code 0; `default` shows as its regular expression) or
  `no match (last paragraph: '...')` (exit code 1), after a `SKIPPED` line for each bad pattern. With
  `ask_paragraphs` above 1 it prints `match: <pattern> (paragraph: '...')` or
  `no match (last 3 paragraphs: '...' | '...' | '...')`, newest first.
  `python tracker.py asks` prints the patterns in use and the sessions asking now (also ones you clicked on the
  page; with WSL set up it reads WSL too, which starts the distro if it is stopped).
  On the page, **❓ patterns** in the **⋯** menu after VIEWS opens a panel with the same information:
  the patterns in use, the skipped ones with the reason, and a box to paste a reply and test it, with the same
  result as `asks --test`. The panel only reads; change the patterns in `tracker-config.json` or on the
  [Settings screen](#settings-screen).
- **ask_paragraphs**: how many of the last paragraphs of a reply are tested, each on its own, newest first: a
  whole number from 1 to 5, default 1. Claude often asks and then adds a short list ("Files changed: ...",
  "Not done yet: ..."); each such block is a paragraph of its own, so `"ask_paragraphs": 3` still finds a question
  two blocks up. The matching paragraph is what the row and the notification show. The cost: a reply that quotes
  a question and then answers it can be marked ❓ too. Another value uses 1 and `selftest` says FAIL.
  To try several paragraphs, paste the reply into the **❓ patterns** panel on the page, or in PowerShell write a
  blank line as `` `n`n ``: `python tracker.py asks --test "Shall I push?`n`nFiles changed: a.py"`.
- **exclude_areas**: areas whose sessions are never sent to a hub; see [Hubs (v2)](#hubs-v2).

**Not in this file any more: `hubs` and `profiles`.** The hub list (`hubs`, where this machine sends its sessions,
see [Hubs (v2)](#hubs-v2)) and the work profiles (`profiles`, see [Profiles](#profiles-optional)) are no longer keys
of this file: they live in this machine's `tracker-machine.json` and are changed under **⚙ Settings**, in the
sections **Profiles** and **Hubs**. An older file that still holds them is moved once (see
[Hubs (v2)](#hubs-v2)).

**Let the tracker propose the areas.** It looks at the folders your past sessions ran in and proposes one area
per folder used two or more times:
```powershell
python tracker.py areas --suggest            # shows the proposal, changes nothing
python tracker.py areas --suggest --write    # saves it (the old file is kept as .bak-<time> and as tracker-config.json.last)
```
Then rename, merge or delete areas by editing the file. You can also ask Claude in any session, for example
"set up my tracker areas, one for work and one for my own projects": it can run the command and edit the file
with you.

**Or write the file by hand:**
```json
{
  "areas": [
    {"name": "work", "env": "windows", "folders": ["C:/work"]},
    {"name": "personal", "env": "windows", "folders": ["C:/code", "~/projects"]},
    {"name": "linux", "env": "wsl", "folders": ["~/src"]}
  ],
  "ignore": ["node_modules", "~/scratch", "C:/temp/eval-*"],
  "notify": true,
  "notify_after": 5,
  "ask_patterns": ["default"],
  "ask_paragraphs": 1
}
```
Every setting is optional; leave out the ones you do not need. If the file does not exist, create it with
Notepad (`notepad $env:USERPROFILE\.claude\tracker-config.json`). It must be one valid JSON object, as above: a
file that does not parse is ignored as a whole, and `python tracker.py selftest` says why.

- Each area becomes a filter button. `env` is `windows` or `wsl`. `folders` is a list of folders whose sessions
  (in them or below them) belong to the area; upper and lower case are the same. `~/` means the home folder of
  any user (`C:/Users/<name>` on Windows, `/home/<name>` in WSL).
- The first matching area wins, so list a narrower folder before a wider one.
- Sessions in no area go to **Others** (Windows) or **Others (WSL)**. Without areas there are only those two,
  and the page shows the `areas --suggest` hint next to them.
- `ignore` uses the same folder rules, plus: `*` stands for any text within one folder name, and a name without
  `/` (like `node_modules`) matches a folder of that name anywhere. The hook does not write the start of an
  ignored session, and the page does not show it. Its end line is still written (one short line), because a
  session can move to another folder after it starts. The page applies your Windows `ignore` to WSL sessions too; to stop WSL
  writing them, put the same `ignore` in the WSL user's `~/.claude/tracker-config.json`.
- An entry without a name, a valid `env` or a `folders` list is ignored. If the file is not valid JSON, the
  page shows no areas, `selftest` says so, and `tracker.log` says why. Changes show at the next refresh.

**Defaults.** A key that is not in the file uses its default. The clone's `tracker-config.default.json` holds every
key that has one:
`{"notify": true, "notify_after": 5, "notify_kinds": {"prompt": true, "question": true}, "notify_mute": {"areas": [], "sessions": []}, "ask_patterns": ["default"], "ask_paragraphs": 1}`.
It is what **Reset to default** on the [Settings screen](#settings-screen) writes as the whole file. The other keys,
`areas`, `exclude_areas`, `ignore` and `diff`, are not in it, so Reset to default removes them, except that it keeps
`diff`, and keeps
`areas`, `exclude_areas` and `ignore` unchanged while `exclude_areas` names an area or `ignore` holds a pattern (so
the excluded projects and folders are still not sent to a hub); it also clears every mute. `hubs` and `profiles` are never in it and Reset to default keeps them, because
they live in `tracker-machine.json`. The settings can also be changed on the page, in **⚙ Settings**,
and the tracker keeps the file as it was before its last change as `tracker-config.json.last` ([Files](#files)).

## Ask an agent (MCP)

Claude Code can ask the tracker, without opening the page. Ask "what is waiting for me?" or "what did I park without a
handoff?". `python tracker.py mcp` is a small [MCP](https://modelcontextprotocol.io) server that Claude Code starts
itself. It only reads. It opens no port and writes no tracker data. The page server does not need to run.

Nothing is registered until you do it. Run this once (PowerShell; `<clone>` is the full path of your clone):

```powershell
claude mcp add --scope user claude-tracker -- python "<clone>\tracker.py" mcp
```

Then open a new Claude Code session. `/mcp` lists `claude-tracker` as connected. Claude Code asks before it uses a
tool the first time. To remove it: `claude mcp remove --scope user claude-tracker`. To change a registration (for
example to add `--profile`), remove it first: `claude mcp add` refuses a name that already exists.

With [profiles](#profiles-optional), register once in each profile and limit each one to its own sessions with
`--profile <label>` (you may give it more than once). Without `--profile` a session in one profile can read the
others. Example for a work profile:

```powershell
$env:CLAUDE_CONFIG_DIR = "$env:USERPROFILE\.claude-work"
claude mcp add --scope user claude-tracker -- python "<clone>\tracker.py" mcp --profile work
Remove-Item Env:CLAUDE_CONFIG_DIR
```

A profile's registration is removed the same way: set `CLAUDE_CONFIG_DIR` to that profile's folder first, then run
`claude mcp remove --scope user claude-tracker`.

A registration with `--profile` leaves out WSL sessions, since they belong to no profile. Add `--wsl` to the one
registration that should also see them. Example, the personal profile also sees WSL:

```powershell
claude mcp add --scope user claude-tracker -- python "<clone>\tracker.py" mcp --profile personal --wsl
```

| Tool | What it answers |
| --- | --- |
| `list_sessions` | The sessions, newest first. Filters: `state`, `project`, `profile`, on a hub `machine` |
| `get_session` | One session, with its resume command and artifacts |
| `waiting_for_me` | Running sessions blocked on a prompt, or idle after a question |
| `parked_without_handoff` | Parked sessions with no HANDOFF file |
| `stale_sessions` | Running sessions idle for more than `hours` (default 24) |
| `machine_info` | Machine label, time zone, version, profiles and counts. On a hub with `machine`: another machine's |
| `machines` | On a hub: every machine, its last contact, whether it is stale, and its session counts |
| `waiting_everywhere` | On a hub: the sessions on every machine that wait for you |

A session in an answer has `aborted: true` when it never exited, and `handoff_stale: true` when you typed after its
last `/park` or `/close` ([The page](#the-page)); neither is there otherwise.

### On a hub: all machines

Register the server on the [hub](#hub-mode) machine and the same tools answer for every machine that sends to it. Ask
"what is waiting for me on all machines?". Each session says which `machine` it is on, and the `machine` filter takes
a machine's name or id. The server reads what the hub already saved. It asks the other machines nothing and changes
nothing on them. On a machine that is not a hub, `machines`, `waiting_everywhere` and `machine` say so.

- A machine is stale after 10 minutes without contact, as on **All machines**. The hub saves a contact at most once a
  minute, so the answer can call a machine stale up to a minute before the page does. With the page server stopped,
  nothing arrives and every other machine turns stale.
- Another machine sends only whether a running session asks a question. A session blocked on a permission prompt there
  is not listed as waiting, and `stale_sessions` covers this computer only. A machine that runs a first version of
  hubs does not send the question flag either; the answer names it.
- A machine whose list the hub has not saved, or that never sent one, is listed as stale with no last contact. When
  the saved lists cannot be read, `stale` is empty (not known). When two machines have one name, give the `machine`
  filter the id that `machines` lists.
- Another machine's row is left out when its folder is in any excluded area, Windows or WSL, and the answer counts it
  as `left_out_excluded`. A folder written `~/...` matches in any user's home, on Windows, Linux or macOS; another path
  matches only the same path. What a machine leaves out itself never arrives.
- `--profile` matches the profile label each row carries. A machine with one Claude folder sends no label, so its rows
  are left out of a `--profile` registration. So is a row whose folder is missing while `exclude_areas` is set. The
  answer counts both as `left_out_unknown`. WSL rows of other machines need `--wsl`, as here.

What to know:

- The answers leave out headless runs, old Notion rows and the old IDs a session left behind with `/clear`. Rows you
  hid with 🙈 are left out, and the answer says how many (`left_out_hidden`).
- A question you already clicked on the page still counts as waiting: the page keeps that click in the browser.
- A list holds 50 sessions, or up to 100 with `limit`, and fewer when long texts would make the answer too big. It
  says how many were left out. A list cuts long names, folders and next steps; `get_session` gives more of them.
- Comment text, question text, tokens and join codes are never returned. Comments are only counted.
- Projects in `exclude_areas` are left out. If that list cannot be read, no session rows are returned.
- Names, folders, next steps and artifact titles are text written by sessions. The agent is told to treat them as
  data, not as instructions.
- What the agent reads goes to the model, like anything else in that session.
- From Windows the server also reads your WSL sessions after `wsl-setup`. Reading them starts WSL if it is stopped.
  A registration with `--profile` reads WSL only with `--wsl`. `machine_info` says whether WSL sessions are included.
  `exclude_areas` applies to them too.
- A running session that reports no status cannot be told as waiting or idle. The answer says how many there are.
- Do not register the copy of `tracker.py` that `wsl-setup` put in WSL: it has no server beside it.
- It covers this computer only, unless it is a hub.

## Hubs (v2)

A *hub* is another tracker that collects the session lists of several machines, for example your office laptop
collecting the sessions of your home laptop too. The hub is a tracker in [hub mode](#hub-mode). This section is the
sending side: the page server sends this machine's session list to each hub you configure. With no hub configured
nothing changes: no push thread starts and no connection is opened. **Join hub** connects once, to the address you
typed, only when you press it.

"v2" means hubs came with version 2.0.0, so both machines need that version or newer. Each sending machine must be
able to reach the hub over the network (the same office network or a VPN, say); the hub never connects to a sender.

### Set up from the page

The other machine must be a hub first: **Create hub** on its Hub setup screen, open its firewall, and check that this
machine reaches it (steps 1 to 4 under [Hub mode](#hub-mode), Set up from the page).

1. On this machine, choose **⚙ Settings > Hubs**, type the hub's name as its Hub setup screen shows it
   (`office-laptop`, which means port 47321, or `http://office-laptop:47400` for another port) and press **Join hub**.
2. The page checks that the hub answers, makes this machine's own token, adds the hub, starts sending at once with no
   restart, and shows a one-line pairing code with **Copy** and the line
   `Copy this code and paste it into Add a machine on office-laptop (Settings > Hubs) within 15 minutes.`
   Paste it into **Add a machine** on the hub.
3. Until the hub accepts it, Hub setup shows `Waiting for office-laptop to accept this machine (code valid until hh:mm)`,
   then `Sending to office-laptop` with the last contact, and this machine's sessions show on the hub's `/all` within
   30 s. While the hub has not accepted, a push to it carries the document with no session rows (the machine id,
   name, time zone, tracker version and an empty row list), so a mistyped name that reaches some other web server
   learns nothing about your sessions.

If the hub cannot be used, nothing is stored, and the page says
`Cannot use office-laptop as a hub (not reachable): check the name, that Hub setup on that machine says it is a hub, and run the check it shows. Nothing was stored.` If the hub answers but the check of whether it can prove itself fails, Join hub says
`Could not check whether office-laptop can prove itself, so nothing was stored: try Join hub again in a moment.`
A hub this machine already sends to is answered with `Already sending to office-laptop: Leave hub first.`

A code the hub has not accepted when it expires (15 minutes, judged by the hub's answer) removes that hub and its
token again, as `hub --remove` does, and Hub setup offers **Make a new code**: it joins again with the same name. A
hub that never answers (switched off) keeps the Waiting line with the hub's error, plus **Make a new code** and
**Leave hub**. **Leave hub** stops sending to that hub, the same as `hub --remove`, and either removes what the other
added. After a join code, **Make a new code** appears only once that code can no longer be accepted (below).

**Or use a join code from the hub.** Paste the whole `cthub-` line from the hub's **Make a join code** into the right
box of Join hub (the **Join code** box) and leave the left box empty (the left box takes it too), or type one of the
addresses it shows in the left box and paste the shorter `ctjoin-` code in the right box, and press **Join
hub**. The page checks the hub, sends one push with that code's token before it stores anything, and answers
`Sending to office-laptop: this machine's sessions are on its /all now and are sent every 30 seconds.` There is
nothing to paste back on the hub. A code that is not whole is answered with
`This join code is not whole: copy the code or the whole line again from Make a join code on the hub.` and a pairing
code typed into Join hub with
`This is a pairing code made by Join hub: paste it into Add a machine on the hub, not into Join hub.` A used, expired
or cancelled code gives `office-laptop did not accept this join code (<why>): make a new join code on the hub and try again. Nothing was stored.`
A code that never reached the hub (no connection) gives
`The join code was not sent: not reachable. Nothing was stored.`
A hub that still lists this machine (after **Leave hub**, or a new join code for a hub whose address changed) gives
`office-laptop still lists this machine: on the hub, Remove its old entry (Settings, Hubs), then join again ...`.
Pick the pairing code above when the hub's owner pastes, and the join code when everything should be done on this
machine.

When the join code's check is sent and the hub does not answer it in time (10 s for the push, 12 s for the whole
check), or the connection drops before the answer, the page says
`office-laptop has not answered yet. This machine keeps trying and Hub setup shows it as waiting: if the join code was meant for it, it connects by itself; otherwise press Leave hub.`
While that code may still be accepted (about 17 minutes: the code's 15, plus 2 for a clock that runs ahead), Hub setup
shows `Waiting for office-laptop to accept this machine: the join code may still be on its way to office-laptop`, with
the hub's error in brackets when there is one, and **Leave hub**, with no **Make a new code**. Pressing **Join hub**
with the hub's name then is answered with
`The join code for office-laptop may still be on its way, so no new code is made yet. Wait for office-laptop to accept it, or for the code to expire.`
After that a new code is offered again. Before that, a second join code whose check gets no answer either is answered
the same way and the first code's token is kept; one that the hub accepts connects as usual.

**First start.** On a brand-new install the page asks once: **Just this machine** (the normal page, nothing is
sent), **Create hub** or **Join hub** (Hub setup). The answer is kept as `setup_choice` in `tracker-machine.json`.
Installs from before this version are not asked.

### From the command line

**Set one up.** On the hub, `python tracker.py hub-serve --add-machine "home desktop"` creates a token for this machine
and prints the exact command to run here:
```powershell
python tracker.py hub --add http://office-laptop:47321 --token <token>
```
and on this machine (the sender, not the hub) click **Restart server** once (Settings > Server > Restart server), so
its page server starts sending. The page server
starts its push thread when a hub has a token at the moment it starts, or when Join hub on the page stores one.
While that thread runs, later adds, removes and token changes apply within 30 s, with no restart. A hub added with
`hub --add` while no push thread runs needs **Restart server** for the 30 s sending; **Sync now** uses a new hub at
once.
`python tracker.py hub` lists each hub, as
`http://office-laptop:47321  token ****abcd` or `http://office-laptop:47321  no token`, plus any entry it skips and
why. `python tracker.py hub --remove http://office-laptop:47321` removes the hub and its token.

### How sending works

**Where it is stored.**
- The hub list, `"hubs": [{"url": "http://office-laptop:47321"}]`, in `~/.claude/tracker-machine.json`. There is
  one hub list per machine, in the default folder's file, also when the page server runs inside a work profile
  (`CLAUDE_CONFIG_DIR` set).
- A join made on the page also keeps the waiting join under `"hub_pending"` in `tracker-machine.json` (the hub
  address, the code's creation time and whether it expired; never the token) until the hub accepts it. A waiting join
  that began with a hub's join code that got no answer also records `join_code`.
- The token only in `~/.claude/tracker-machine.json`, under `"hub_tokens"`. That file belongs to this laptop, the
  token is never backed up (a backup keeps only the allow-listed part of the file, as `machine-settings.json`), and
  on Linux / WSL the file is readable only by you. A hub listed without a token here (one typed under
  Connections, or one that came with an older `tracker-config.json` copied from another laptop and was moved here)
  shows as `no token`, and nothing is sent to it until you add a token on this machine.

**Moved once.** Older versions kept `hubs` and `profiles` in `tracker-config.json`. They are moved once to
`tracker-machine.json`, with the same values: at the next page server start, at `install`, or at the first change of
either (Join hub, Leave hub, `hub --add`, `hub --remove`, a Connections save, Reset to default). The file from before
the move is kept as `tracker-config.json.bak-<time>` and as `tracker-config.json.last` ([Files](#files)).
- Until the move they are read from `tracker-config.json`, so the hub link keeps working. Claude Code's hooks only
  read them and never move them.
- While `tracker-config.json` does not parse, nothing is moved and the file is not changed: fix it first
  (`python tracker.py selftest` says why). A change of the hub list (Join hub, Leave hub, `hub --add`,
  `hub --remove`, a Connections save) still works meanwhile once `hubs` is in `tracker-machine.json` (a `profiles`
  save once `profiles` is), and `hub --add` and `hub --remove` print the move problem; before that the change is
  refused, since the broken file may still hold the value.
- A copy left in `tracker-config.json` after the move (for example when Reset to last puts back a file from before
  it) is ignored: the value in `tracker-machine.json` counts, and `python tracker.py selftest` names the ignored copy.
- `python tracker.py selftest` also says where each of the two is read from.

**Connections (never reset).** **⚙ Settings** on the page shows them under **Connections (never reset)**, `hubs` in
**Hubs** and `profiles` under **Advanced** (**Profiles as text**), as JSON, each with **Save** and the line saying when a change counts: for `hubs`
**Takes effect at the next push** (with no push thread running, **Restart server**, as after `hub --add`), for
`profiles` **Takes effect after Restart server**.
- Each shows where it is read from. One still in tracker-config.json says **Still read from tracker-config.json**
  until the next save there or the next page server start moves it.
- Neither Reset changes them: they are this machine's latest values only, with no `.last` copy; the backup repo
  keeps them in `machine-settings.json` ([Back up](#back-up-optional)).
- **Removing a hub here keeps its token**; **Leave hub in Hub setup removes both**. Hub tokens are kept in
  `tracker-machine.json` and **never shown here**. **Hub setup** stays the guided way to join or leave a hub.

**Rules.**
- A hub address is `http://` or `https://`, with no user name, query or `#`. A trailing `/` is dropped, and the
  host name (`office-laptop`) is the hub's display name. **Join hub** also takes just the computer name
  (`office-laptop` becomes `http://office-laptop:47321`).
- A token is 1 to 512 visible ASCII characters with no spaces. There is one token per machine per hub, so the hub
  can revoke one laptop at a time. It is shown as `****` plus its last 4 characters (only `****` when it is shorter
  than 8 characters), never whole.
- An `http://` hub gets the token and your session list unencrypted: use a network you trust, or `https://` through your own TLS proxy (the hub itself serves only `http://`). Neither
  is sent before the hub has proved itself (below).

**The hub proves itself.** A hub's name or address can point somewhere else later (an old DNS record, an address a
VPN hands to another computer). So before each send, this machine asks the answerer to prove that it holds this
pairing: it sends a fresh random number, and the hub answers with a signature (HMAC) over it, keyed on the SHA-256 of
the token, which only the two of them can make. The token and the list follow only after a correct answer, on the same
connection. There is no new code to type, and the proof does not depend on the address, so the same hub reached over
VPN, the office network or an IP address still proves itself.
- Anything else answering there gets neither the token nor the list: the hub's status line says `not your hub`, or
  `HTTP <code>` for an error status (400 or higher); nothing is sent in either case. The
  one exception is a token made before this version that your hub has not proved yet (below).
- A join code made by an updated hub is accepted only by a hub that proves itself.
- **Update the hub first, then each sending laptop.** With only one of the two updated, sending works as before and is
  not protected yet. A sender updated before its hub still gets protected by itself once the hub is updated.
- Once a hub has proved a pairing to this machine (or the pairing was made with an updated hub), an answer without proof
  is never accepted for it again. `hub_proven` in `tracker-machine.json` remembers this; it holds no token.
- **If you put an older tracker back on the hub**, the sender says `not your hub (it gave no proof) ...`. To accept it:
  on the sender press **Leave hub**, on the hub **Remove** the laptop's old entry, then join again. The new pairing
  starts without the memory of the proof.
- **The exception:** a token made before this version is still sent, with the list, without proof to an answerer that
  replies exactly as an older hub does, until your hub has proved that pairing once. Join again after updating both if
  you want a token that never is.
- A proxy between the two must keep the connection open after the proof (keep-alive). Over `https://` the tracker may
  open a second connection, only to the same address showing the same certificate; otherwise the status line says the
  hub closed the connection, and nothing is sent.
- Limits: the list still travels unencrypted over `http://`, so someone who can watch the network can read it and the
  token. A machine that relays the question to your real hub while posing as it would pass the proof.

**What is sent, and when.** Once when the page server starts, then whenever the list changed (checked every 30 s),
and a small heartbeat every 5 minutes otherwise. **Sync now**, at the bottom of the sidebar and beside **Leave hub**
in Settings > Hubs, sends to every hub at once; the sidebar shows the result per hub for 10 s. It always answers within 12 s of the click, the time to build the list included. A
build that takes longer (for example a slow WSL read) finishes in the background but is not sent by that click:
each hub shows `no answer within 12 s`, and the next 30 s check sends. A second click while that build still runs
shows `busy: another send to this hub is still running`. Next to Sync now is one status line per hub: `office-laptop: last contact 2 min ago`,
`office-laptop: not reachable`, `office-laptop: no token`, or the error. Other errors you may see:
- `snapshot failed, see tracker.log`: the session list could not be built; `tracker.log` has the reason.
- `token not sendable`: a safety check before sending. A token that breaks the rules above normally shows as
  `no token` instead.
- `tracker-config.json cannot be read, so exclude_areas cannot be applied`: see "Keep an area off every hub".

**The news of a move.** While a session you [moved out](#move-out-on-the-page) to another computer waits there, the
list you send also holds, for each such move: the offer's ID, the session's IDs, its name, this computer's name, the ID
of the computer it goes to, and the time of the move. No path, pack name, profile or folder. Nothing is added when no
move waits. A move, a take back and an acceptance are sent at once, not at the next 30 s check. It follows the rules of
the session list: a session you hid, one in an ignored folder or in a project with **Don't send to hubs** is never
named, and the session is then found through the synced folder only. Its row in the list says which computer it waits
for, and once that computer has accepted it, the row is no longer sent.

**Asking for news.** A computer with [session move](#move-a-session-to-another-computer) set up also asks each hub it
has a token for, every 5 s, which moves wait for it: one `POST /api/moves` with its token, after the same proof as a
send, with no proxy and no redirect. The hub answers only with the moves to the computer that token belongs to. A hub
that does not answer, or runs an older tracker, is asked less often (up to every 5 minutes) and `tracker.log` says so
once. With session move not set up, or no hub, nothing is asked. A hub that is itself the receiving computer asks
nobody: it reads what it stored. What a hub says is only shown: a move in takes its records and files from the synced
folder, as before.

**Sent and waiting.** A record is one session, and there is no queue: each send is the whole current list. Once a hub
has accepted a list, its line in the sidebar and in Settings > Hubs says `office-laptop: 190 sessions sent · 2 min ago`
(the time of its last answer, a check-in included). After a send that failed it says what the hub still has right and
what waits, against the last list it accepted:
`office-laptop: not reachable · 184 up to date · waiting: 2 new, 1 changed, 0 removed`.

- A running session whose cost moved counts as changed. A change shows with the next 30 s check, and a hub that does
  not answer takes up to 10 s more to count as failed.
- `sent, not confirmed`: the list left and no answer came. The whole list is sent again, which replaces what the hub
  has and never adds a second copy.
- The counts survive a restart of the page server (they are kept in [the saved index](#the-saved-index)), and start
  again after **Leave hub** and a new join: everything is waiting.
- WSL sessions count as removed in this line after a restart until the page reads them again (WSL box ticked), as the
  list then does not hold them. The hub does not call them removed (below).
- `list too large to send`: the list is over the 2 MB a hub takes (about 2000 sessions), so nothing is sent.

**Check connection**, next to Sync now, tests each hub and its token at once. It sends a heartbeat to every hub with a
token, or the full list to a hub that has not accepted one since the page server started, or that answers 409. Like
Sync now it answers within 12 s. For 10 s it shows one line per hub, with that hub's last contact when there is one:
- `reachable, token ok`;
- `not your hub: it could not prove it, so nothing was sent`: something else answers at the hub's address, or redirects (save the hub's address as it is served, for
  example `https://`);
- `not your hub (it gave no proof), so nothing was sent; ...`: the answerer is an older tracker or poses as one
  (see "The hub proves itself");
- `not your hub, or the hub no longer lists this machine (HTTP 401): nothing was sent`: an updated tracker answers and
  does not hold this pairing: another hub, a machine you removed, or a pairing code the hub has not accepted yet;
- `your hub proved itself but closed the connection, ...`: a proxy between the two closes it (above);
- `tracker-machine.json cannot be read, so it is not known whether this hub proved itself before: ...`;
- `token refused (HTTP 401)`: an older hub does not know this token;
- `token refused (HTTP 403)`: the token is bound to another machine;
- `refused (HTTP 403): the hub still lists this machine, Remove its old entry on the hub first`: this machine joined
  again with a new token; **Remove** the old entry in the hub's Hub setup;
- `refused (HTTP 403): this machine has the same machine id as the hub, see README Troubleshooting`: this machine's
  `tracker-machine.json` is a copy of the hub's ([Troubleshooting](#troubleshooting));
- `not reachable`, `no token`, `HTTP <n>` for any other answer, or one of the errors above.

Only this machine's own page can ask for it (`POST /api/check`).

**When the hub lost the list.** A hub that has no copy of this machine's list, or another one than the last accepted
(for example after its store file was deleted), answers a heartbeat with HTTP 409. The page server then sends the full
list at its next send, and shows no error.

Errors are written to `tracker.log` as `push: <host>: <error>[: <detail>]`; the detail, when there is one, is the
Python error behind it (for example the network error). Each distinct error is written once per hub, until that
hub accepts a send again (an HTTP 2xx answer); a new detail alone (a timeout instead of a refused connection) adds
no line. A list that could not be built is written as `push: snapshot failed: <repr>` (the Python error), once for
each new error. The connection is direct (proxy settings are not used, a redirect is not followed, 10 s timeout).
Nothing is sent while `tracker-machine.json` is missing or unreadable.

**What the hub sees.** This machine's id, label and time zone, the tracker version, and the session rows the page
shows by default (Running, Parked, Not parked, Done). So session names, folders and resume commands go to the hub,
plus each row's state, times, next step, pending tasks, HANDOFF, artifact links, cost, Windows / WSL, profile and
the number of comments, and whether the session asks you something, as yes or no only, never the question. (The
version that added this yes or no sends each hub one full list after the update.) Never sent: this machine's settings (`tracker-config.json`, with the notification switches and mutes), comment text, the diff button's repo data, old Notion rows (legacy and batch
rows), and the sessions the page does not show by default (for example headless runs). WSL sessions are read only
while the page, with its WSL box ticked, asked for the list in the last 3 minutes, the same rule the notifications
follow, so a closed page never wakes the WSL distro; otherwise the hub gets the WSL rows as last read. Right after
the page server starts (also after Restart server) no WSL rows are sent until the page, with the WSL box ticked,
asks again.

**Keep an area off every hub.** `"exclude_areas": ["personal"]` in `tracker-config.json` keeps the sessions of
those [project areas](#project-areas-optional) (the page's own area match) off every hub, and their changes do not
count as a change. Names compare ignoring upper and lower case. A name that matches no area, or a value that is not
a list of names, stops all sending until it is fixed; each hub's status line says why.

Each send (every 30 s check, and each Sync now) reads `tracker-config.json` once, and takes the areas and
`exclude_areas` from that one read, so a save in between (an editor that saves by deleting and renaming the file)
cannot turn `exclude_areas` off. It takes the hub list from `tracker-machine.json` (or from that same read while the
list is still in tracker-config.json). When that read finds the file missing, blank, half-saved or not valid
JSON, nothing is sent to any hub, and each hub keeps its last contact and push state; `tracker.log` gets
`push: tracker-config.json is missing, so exclude_areas cannot be applied` (or `... cannot be read, ...`) once
until a read works again, and Sync now answers with that text. Once the hub list is in `tracker-machine.json`, the
page still shows Sync now and the hub status lines, and Sync now answers with that text; while the list is still in
`tracker-config.json`, the page cannot read it either and hides them until the file is back. Outside sending (the page's areas,
`python tracker.py hub`) a missing file still means "no settings".

## Hub mode

Hub mode makes this machine a hub: it accepts the session lists other machines send ([Hubs (v2)](#hubs-v2)) and
shows them, together with its own, on the read-only page `/all`. Hub mode is on when `~/.claude/tracker-hub.json`
has the hub flag (set by **Create hub** on Hub setup) or lists at least one machine; the page server checks that once,
when it starts. With hub mode off nothing changes: the
server is reachable from this machine only.

The examples use a hub named `office-laptop` and a second machine, "home desktop".

### Set up from the page

1. On the hub, choose **⚙ Settings > Hubs** (Hub setup) and press **Create hub**. The page server restarts in hub mode
   the same way as **Restart server** (refused while a diff viewer is open), and the page reloads and opens Hub
   setup again.
2. Hub setup now shows the name the other machine types, `office-laptop` (`http://office-laptop:47400` when this
   page server runs on another `TRACKER_PORT`), the check for the other machine
   (`Test-NetConnection office-laptop -Port 47321`, step 4) and, on Windows, one firewall line. When that line says
   `<product> runs the firewall here: no Windows rule is needed; run the check above`, skip step 3. Otherwise it says
   `Firewall: run .\install-hub.ps1 in PowerShell as administrator (once)`. On Linux and WSL there is no firewall
   line.
3. On a Windows hub, open the firewall: in PowerShell as administrator, run this once from your clone (add
   `-Port <port>` when the page server runs on another port; **Firewall** below):
   ```powershell
   cd C:\tools\claude-tracker
   powershell -NoProfile -ExecutionPolicy Bypass -File .\install-hub.ps1
   ```
4. On the other machine, check that it reaches the hub; `TcpTestSucceeded : True` is a pass:
   ```powershell
   Test-NetConnection office-laptop -Port 47321
   ```
5. On the other machine, press **Join hub** with the name `office-laptop` ([Hubs (v2)](#hubs-v2)) and copy the pairing
   code its page shows.
6. On the hub, paste the code into **Add a machine**. The machine is added with no restart:
   `Added "home desktop": its sessions show on /all within 30 seconds.`

A code that cannot be used is refused with a plain message, and nothing changes. The hub says
`This is not a whole pairing code: copy the full line from Hub setup on the joining machine and paste it here.` for a
code that is not whole,
`This pairing code has expired (a code is valid for 15 minutes): make a new code on the joining machine.` for one
older than 15 minutes (on the hub's clock),
`This pairing code is dated in the future: check the date and time on both machines, then make a new code.` for one
made ahead of the hub's clock, and
`This pairing code was already used: make a new code on the joining machine.` for a second paste (a code works once).
Until this machine is a hub it says
`Only a hub accepts a pairing code: press Create hub on this machine first (if you just did, wait for the restart), then paste the code again.`
It also refuses, in words, a label already used on this hub and a machine that is already on it. The code carries the
joining machine's token, so paste it only into **Add a machine** on the hub: the hub keeps only the SHA-256 of the
token, and the code is never saved or logged.

Hub setup lists the machines with their last contact and the number of sessions received, and updates the list by
itself while it is open. **Refresh** reads it again at once; it shows what the hub already has, because a hub cannot
ask a machine to send (press **Sync now** on that machine). Each machine also has **Remove**: the same as
`hub-serve --remove-machine`, so a machine added on the page can be removed from the command line and the other way
round. **Stop being a hub** clears the hub flag and restarts the page server the same way. The machines stay listed
until you remove them, and while one is listed hub mode stays on:
`Hub mode stays on while machines are listed here: Remove them to stop being a hub.`
Remove never sets the hub flag, so it cannot undo an earlier **Stop being a hub**: removing the last machine of a
running hub answers with `Restart the page server (Settings > Server > Restart server) to turn hub mode off.` A machine that
became a hub the old way (`hub-serve --add-machine`, no hub flag) and has no machines shows
`A restart turns hub mode off unless you press Create hub.` with **Create hub** and **Restart server** buttons.

**Or let the hub make the code.** On the hub, press **Make a join code** (with an optional label for the joining
machine; the empty box shows the sample `Optional label, e.g. study laptop`, which is never sent). Hub setup shows this computer's name, its IPv4 addresses (for example `192.0.2.10`, never written as a
URL; the address of the default route comes first, and on Windows the virtual `vEthernet` adapters without a default gateway (WSL, Hyper-V internal switches) are left out; an
external Hyper-V switch with a gateway stays), the port, and first, as the main item, the `cthub-` line that holds all of them, labelled
`Paste this whole line into Join hub on the other machine (right box), leave the left box empty`; then, smaller, the
`ctjoin-` code, labelled `Or type one of the addresses above in the left box and paste this code in the right box`.
Each has **Copy**; Hub setup also says until when the code works. It says
`Paste the line into Join hub on the joining machine (or type one of these addresses there and paste the code): it starts sending at once, with nothing to paste back here. The code works once, within 15 minutes.`
The code works once, within 15 minutes on the hub's clock, and the hub keeps only its SHA-256. Pending codes are
listed with their expiry and **Cancel**. Treat the line like a password until it is used, and **Cancel** a code you
shared by mistake. A join code pasted into Add a machine is answered with
`This is a join code made by this hub: use it in Join hub on the joining machine, not in Add a machine.`
Pick the pairing code (steps 5 and 6) when the hub's owner pastes, and the join code when everything should be done
on the joining machine.

### From the command line

**Turn it on.**
1. On the hub:
   ```powershell
   python tracker.py hub-serve --add-machine "home desktop"
   ```
   It prints the command for the other machine, with that machine's token in it. The token is shown only this once:
   if it is lost, or someone else saw it, remove the machine and add it again.
2. On the other machine, run the printed command:
   ```powershell
   python tracker.py hub --add http://office-laptop:47321 --token <token>
   ```
   and restart its page server once, as [Hubs (v2)](#hubs-v2) says.
3. On the hub, choose **⚙ Settings > Server > Restart server**. Until then its page shows
   `Hub mode changes after Settings > Server > Restart server`.
4. On a Windows hub, open the firewall once: in PowerShell as administrator, from your clone (add `-Port <port>` for
   another port; **Firewall** below):
   ```powershell
   cd C:\tools\claude-tracker
   powershell -NoProfile -ExecutionPolicy Bypass -File .\install-hub.ps1
   ```
5. On the other machine, check that it reaches the hub by name; `TcpTestSucceeded : True` is a pass:
   ```powershell
   Test-NetConnection office-laptop -Port 47321
   ```
   **Check connection** on its page then also checks the token.

### How a hub works

Once hub mode is on, adding or removing a machine works at once, with no restart. A label is 1 to 24 characters with
no control characters, and unique on the hub, ignoring upper and lower case and outer spaces. `hub-serve` and the page
server change `tracker-hub.json` one at a time. When `hub-serve` cannot get its turn within 5 s it says so
(`another process is changing it`) and changes nothing: run it again.

**Firewall.** A Windows hub needs one firewall rule, `claude-tracker-hub`, and `install-hub.ps1` in the clone sets
it up. When Hub setup shows the `install-hub.ps1` line, or at step 4 of the command line, open PowerShell as
administrator, go to the clone and run it:
```powershell
cd C:\tools\claude-tracker
powershell -NoProfile -ExecutionPolicy Bypass -File .\install-hub.ps1
```
(`-ExecutionPolicy Bypass` applies to this one run, and the `cd` is needed because an administrator window starts
in `C:\Windows\System32`.) The script removes any older rule with that name first: Windows keeps both, and one made
earlier without `-Profile` would leave the port open on Public networks. It then adds one rule, inbound TCP on the
hub's port, for Domain and Private networks only. It reads the rule back and prints
`Firewall rule claude-tracker-hub: TCP 47321, Domain+Private, enabled`. Running it again is safe: it leaves one rule.
If another security product runs the firewall on that machine, Windows keeps the rule but does not use it; the
script then names the product, carries on and prints a `Test-NetConnection` line to run from the other machine,
because only that check shows whether the port is open.

Without `-AddMachine` it sets up only the rule. In place of step 1, the script can also add the machine:
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install-hub.ps1 -AddMachine "home desktop"
```
With `-AddMachine` it adds each machine through `python tracker.py hub-serve --add-machine`, as step 1 does, and prints
each token and `hub --add` command. To add another machine later, run it again with that label. A label that already
exists is reported and the script exits 1; the rule is set up anyway. It ends with the machine list, and when it turned
hub mode on, it says to choose **Restart server**.

The script uses port 47321, or `TRACKER_PORT` as the administrator window sees it. Pass `-Port` when the page server
runs on another `TRACKER_PORT`:
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install-hub.ps1 -Port 47400
```
Started from a window that is not run as administrator, the script changes nothing and prints the command to run in
one. When it says that company policy may block the rule, the rule could not be added or is not active: ask whoever
manages the laptop, or make another machine the hub.

The rule opens the port on networks Windows marks Domain or Private, never on a Public one (a cafe, a
hotel). `Get-NetConnectionProfile` shows the mark of the network you are on (`NetworkCategory`). When a connected
network is marked Public, the script says so and how to mark it Private (Settings > Network > your connection >
Network profile type); it never changes it itself. Mark a network Private only if you trust it, such as your home or
office network.

By hand, without the script (an older clone, or a policy that blocks scripts), in PowerShell as administrator. The
first line removes an older rule with the same name; if there is none, it prints an error that no rule was found,
and that is fine:
```powershell
Remove-NetFirewallRule -DisplayName claude-tracker-hub
New-NetFirewallRule -DisplayName claude-tracker-hub -Direction Inbound -Protocol TCP -LocalPort 47321 -Action Allow -Profile Domain,Private
```
To undo it, from the clone as administrator:
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install-hub.ps1 -Remove
```
It removes the rule and keeps your machines and hub files. Without the script, run the first line of the block above.
On Windows, the first start in hub mode may also show a firewall prompt for Python.

**Machines.** `python tracker.py hub-serve` lists them in the order they were added, and never shows a token or the
viewer key:
```
Hub mode: on (1 machine)
home desktop  machine not bound yet  last contact never
Viewer key: none (create it with --viewer-key)
```
`python tracker.py hub-serve --remove-machine "home desktop"` removes one: its token is refused from then on, and its
rows leave `/all`. A hub made with **Create hub** and no machine yet shows `Hub mode: on (no machine added yet)`, and
Hub setup lists the same machines, each with **Remove**.

**One token, one machine.** The first full list sent with a token binds that token to the sending machine's id. The
same token from another machine is refused with HTTP 403 (`token bound to another machine`), which that machine shows
as `token refused (HTTP 403)`. A laptop that got a new machine id must be removed and added again. A laptop that joins
again with a new token while its old entry is still listed is refused too, until you **Remove** the old entry.

**What other machines can reach.** Only `POST /api/push` and `POST /api/moves` (which moves wait for the asking
machine), with a machine's token, `POST /api/prove` (a sender asks
the hub to prove it holds their pairing; it answers only for a token it knows), and `GET /all` and `GET /api/all`,
with the viewer key. Everything else answers them 403: the main page, its session list `/api/sessions`, and every
button's action. On the hub itself the pages at `http://127.0.0.1:47321` work as before. On the hub, only
`http://127.0.0.1:47321/all` needs no key: `http://office-laptop:47321/all` opened on the hub itself is a network
request and needs the viewer key.

Limits for requests from the network, so that a machine without a token cannot tie up the hub: 64 KB of headers, which
must arrive within 15 s; 60 s for a whole connection, the proof and the push with its body included (2 MB at 35 KB/s); 8 requests at once from one
address and 32 in all. A connection above a limit is closed without an answer; a sender then shows `not reachable` and
tries again within 30 s. `tracker.log` gets `web: too many network requests at once ...` the first time after a start. The body
of a push with an unknown token is never kept. Requests from the hub itself have no such limit and are not counted.

**The merged page `/all`.** While hub mode is on, the **All machines** link at the bottom of the main page's sidebar
opens it. It has the main page's layout: filters in a sidebar, and the list beside it. Opened on the hub itself, it
has a **← This machine (name)** link back to the main page, and a **⚙ Settings** button that opens the main page with
its Settings screen open. Someone who opens `/all` from another computer gets neither. The bar above the list is laid
out as on the main page and starts with **All machines**.
- The groups are those of the main page. In each group pinned rows come first, then this machine's own rows, read
  live, then each other machine's rows, under the label you gave it with `--add-machine`.
- Own rows in an area listed in `"exclude_areas"` ([Hubs (v2)](#hubs-v2)) are hidden on `/all` too, as are sessions in
  an `"ignore"` folder. While the `tracker-config.json` that hid them is missing, blank or not valid JSON (an editor
  saving it, or a deleted file), `/all` shows none of this machine's rows, and the reason instead:
  `tracker-config.json is missing, so exclude_areas cannot be applied` (or `... cannot be read, ...`). The other machines' rows stay. If you deleted the file on purpose, create it
  again with `{}` in it. A machine that never had the file hides nothing. When the message names a path, that is the
  file that hid the rows; after `~/.claude` moved (a new laptop, another Windows user), so that this file is gone or
  cannot be opened, a valid `~/.claude/tracker-config.json` is used instead, with its own `exclude_areas`.
- This machine's own WSL sessions are on `/all` only while its main page, with the WSL box ticked, asked for the list in
  the last 3 minutes, so that a viewer never starts the WSL distro. While they are not read, `/all` opened on this
  machine says so in one line at the top of the list (`WSL sessions are not listed now`). A viewer on another machine
  gets no such line, but sees this machine's WSL rows come and go with it, so `/all` does show other machines roughly
  when the main page is open here.
- The sidebar is on the left in a window at least 1236 pixels wide, and above the list in a narrower one. It holds,
  under **Views**, "📌 Pinned", "🙈 Hidden" and "❓ Asks you"; under **State** the groups (**Done** only while the done
  box is ticked, which starts unticked); under **Where** Windows and WSL (shown when a WSL row is listed); under
  **Machines** every machine, also one without rows; under **Profiles** the profile names (shown with two or more).
  Several boxes can be ticked. Under State, Where, Machines and Profiles a tick shows only what is ticked, and **All**
  clears the ticks of its section. The numbers follow the other sections' ticks as on the main page. Under Views, "Pinned", "Asks you" and "Hidden" show only
  those rows (hidden ones greyed).
- Above the list are **Expand all** (it reads **Collapse all** while every shown row is open), a search box for the
  session name, folder and ID (all of it or its first characters, also an ID from before `/clear`; **/** or
  **Ctrl+E** jumps to it, **Esc** clears it), the done box, a theme choice
  (**Light**, **System**, **Dark**) and, on this computer only, **⚙ Settings**.
- The columns are named **Session**, **Machine · profile**, **State**, **Project** (the folder), **Last active**,
  **Tasks**, **Cost** and **Artifacts**; a row also shows its number of comments and its **Copy resume** button. Which
  columns show depends on the window width; Session, Machine · profile, State, Last active and Copy resume always do.
  A click on a group heading folds the group. A click on a row opens its details: next step, folder, resume command,
  session id, HANDOFF, the times it started, ended and was marked, and its artifact links (only `https` links to
  claude.ai).
- A row can be hidden or pinned, as on the main page, and **Unhide all** and **Unpin all** under Views ask first. This
  is kept only in this browser, under `all-hidden` and `all-pins`, and folded groups under `all-shut`: apart from the
  main page's own lists, and other viewers do not see them. The theme choice is kept under `theme`, the main page's own
  key, so in the hub's own browser it is one choice for both pages.
- **Last active** shows how long ago by default (past a day, the date and time). A click on the column name steps to
  **Clock time**, then **Both**, then back. The sender's time (below) stays beside it, and the artifact times in the
  details always say how long ago. The choice is kept under `timefmt`, the main page's own key, so like the theme it
  is one choice for both pages in the hub's own browser.
- A row whose session asks you something has the ❓ asks you badge. There are no notifications about other machines.
- A machine with no contact for 10 minutes is greyed, with `190 sessions as of 10:42 · changes since then unknown`:
  what the hub holds and from when. A hub cannot know what waits on a machine it does not hear.
- When a machine is heard again after 10 minutes or more, it says `back 10:54 · brought 2 new, 1 changed, 0 removed`
  (the first list after the gap against the one before it), or `back 10:54 · nothing changed`, until its next such gap.
  A hub that was itself off that long says this of every machine. Both lines are also under Settings > Hubs >
  Machines, where times are in this machine's Region like the page's other times; **All machines** uses your browser's
  time zone.
- `nothing else changed · 3 WSL sessions not listed`: the list that came back holds no WSL sessions, as happens when
  the sender restarted and its page has not read WSL yet. They are not counted as removed. When a list holds WSL
  sessions again within an hour of the machine's return, they are compared with those from before and added to the
  line; later only the `not listed` words go. The hub cannot tell this from WSL being switched off, so the words then
  stay.
- The page is read-only: nothing on it runs anything on any machine. The one button that hands over a command is Copy
  resume. Its button shows the machine to run it on, `⧉ home desktop`, and its tooltip starts
  `Copy resume (home desktop)`. A sent text that is not a resume command as the tracker writes it gets no button, and shows `not copyable`.
  A command that holds a control character
  or a line break shows `Not copyable: it has a control character` instead, because many terminals run a pasted line
  break at once; point at it to see the command.
- Not on `/all`, and why:
  - a Project filter: project areas are each machine's own, and a sent row holds only its folder;
  - waiting for a permission prompt, and the live status: they are not sent, only "asks you" is;
  - search in comment text, and comment text and editing: only the number of comments is sent;
  - headless runs: they are not sent;
  - the WSL box, Settings and the ❓ patterns panel: they change the machine that runs the page;
  - open folder, diff and stop, restart, dismiss and mute: they act on a machine;
  - Copy session id, Copy rename to Done and the artifact Copy link button: Copy resume is the only copy button (the
    text in the details can be selected);
  - the Views ⋯ menu: left out of this page, with Unhide all and Unpin all as buttons under Views.
- The list reloads every 30 s. Times are in the viewing browser's time zone; the footer says which is which
  (`times in your browser's zone (Europe/London) · hub's Region: Asia/Singapore`). A row from a machine whose clock
  shows another time also shows that machine's time and city (`14:05 London`), with its full zone and UTC offset when
  you point at it.

**Viewer key.** To open `/all` from another machine, print the key on the hub:
```powershell
python tracker.py hub-serve --viewer-key
```
The first run creates the key; later runs print the same one, with the link `http://office-laptop:47321/all?key=<key>`.
Open that link once in each browser. It sets a cookie (30 days, HttpOnly, SameSite=Strict), and the page removes the key
from the address bar. Afterwards the cookie alone lets that browser in. Without a valid key or cookie the answer is
HTTP 401; a page that was already open then shows `Viewer key needed`.

`python tracker.py hub-serve --viewer-key --new` replaces the key. The old key and every browser that used it are
refused at once: an open page shows `Viewer key needed` at its next refresh. The key is kept as plain text in
`tracker-hub.json`, so that it can be printed again. A key you type into that file yourself may hold only visible ASCII
characters, without `"`, `,`, `;` and `\`; another one lets nobody in, and `--viewer-key` then says to make a new one
instead of printing it.

**What a push is answered.**

| Answer | Meaning |
|---|---|
| 200 | The list is stored |
| 204 | A heartbeat: nothing changed, the last contact is updated |
| 400 | The body is not a valid list or heartbeat |
| 401 | Missing or unknown token. `tracker.log` gets `hub: push refused from <address>: unknown token`, once per address per hour |
| 403 | `token bound to another machine` |
| 403 | `this machine is already listed on the hub`: another entry holds the sender's machine id. Remove that entry on the hub |
| 403 | `forbidden`: the push came over the loopback address, but under a name other than `127.0.0.1` or `localhost` |
| 403 | `same machine id as this hub`: the sender has a copy of the hub's `tracker-machine.json`. Nothing is stored, and the token stays free. `tracker.log` gets `hub: push refused from <address>: "<label>" sends this hub's own machine id ...`, once per address per hour |
| 409 | The hub has no copy of this machine's list, or another one: the sender sends the full list next |
| 413 | The body is larger than 2 MB |
| 500 | An error in the hub; `tracker.log` has `web /api/push error: ...` |
| 503 | `hub file not writable`: the hub could not write a token's first binding to `tracker-hub.json`; nothing is stored. Or `hub stopping`: its page server is stopping or restarting |

After any answer but 200 and 204 the sender tries again at its next 30 s check. While `tracker-hub.json` cannot be
read, every push and every viewer from the network gets 401 (`tracker.log`: `hub: tracker-hub.json cannot be read: ...`),
and a page server started then starts with hub mode off.

**The store.** `~/.claude/tracker-hub-snapshots.json` keeps the latest list of each machine and nothing older. Only the
page server writes it, the last contact at most once a minute; the [agent server](#ask-an-agent-mcp) only reads it. If it is deleted or broken, the hub starts empty and
each machine sends its full list again after its next heartbeat (409). While the file is there but cannot be read, or
is not a store the tracker wrote, the hub does not take a listed machine for one that never pushed: a new pairing code
of that machine is refused until you **Remove** it, for "home desktop" with
`The joining machine is already on this hub as "home desktop": Remove it first, then make a new code.`

**Unencrypted.** The hub itself speaks only plain `http://`, so tokens, the viewer key and the session lists travel
unencrypted. An `https://` hub address works only if you put your own TLS proxy in front of the hub. Without one, use
hub mode only on a network you trust.

**Turn hub mode off.** On Hub setup, **Remove** each machine, then press **Stop being a hub**; or, from the command
line, `--remove-machine` each one, then **Restart server**. The server then listens on `127.0.0.1` only again. Then, if you like, remove the firewall rule (`install-hub.ps1 -Remove`, see **Firewall** above) and delete `tracker-hub.json`,
`tracker-hub.lock`, `tracker-hub-exclude.txt` and `tracker-hub-snapshots.json`.

## Move a session to another profile

With two or more [profiles](#profiles-optional), a session can go on in another one on the same computer, with its
history: personal to work and back. Windows only, from the page. It needs no synced folder and no session move set-up.

Open a row and press **Move to** and the profile's label. The panel says what the move means before anything happens:

| | |
|---|---|
| **Comes along** | The conversation with its subagent and tool files, its name, its pin and your comments. The project's memory notes only if you tick their box: a note the other profile lacks is copied, `MEMORY.md` gets the missing lines, any other note that differs there is left as it is and named |
| **Not usable there** | Claude's earlier hidden reasoning. All messages and results are used |
| **Stays behind** | Artifacts, the account's connectors, running agents and timers; and the skills, commands, MCP servers and plugins the other profile does not have, by name |
| **Cost** | The first answer there reads the whole chat again. For a long one, `/handoff` and a new session there cost less |
| **Privacy** | Which account the chat will be in. Into a personal profile, or when [session move](#move-a-session-to-another-computer) does not say which profiles are personal, you tick that the chat holds nothing of your company |

Then press **Move to** in the panel. It goes as a move to another computer does: the session waits to be accepted,
then it has moved.

1. While the session is open its row says to type `/exit` in its window; then it waits 2 quiet minutes. **Stop** ends
   the wait. A session not closed within an hour, or cleared with `/clear` meanwhile, is not moved.
2. Once copied, the row is under **Moved out** (**Waiting for** the profile), with **Take back** in its details. A new
   row under **Moved in** (**Waiting: move in from** your profile) gives the command to run in PowerShell.
3. In Claude Code, on the screen **This session belongs to another account**, choose **Copy to …**. It makes a new
   session with a new ID. The tracker finds it and gives it the old name, pin and comments: the move is accepted. With
   no such screen (both profiles use one account) the session keeps its ID, and the move is accepted when you close it.

- **Until it is accepted** you can **Take back**: nothing typed in the copy, no new session made from it, and no session
  started since running there for the same folder (memory notes that were copied stay). A new session closed before it
  wrote a conversation does not stop it, half a minute after its start.
- **Once accepted** there is no Take back. The old row stays under **Moved out** (**Moved to** the profile, shown with
  the **moved out** box ticked) and offers no resume command, Move out, Move to, Hide or Dismiss. The new row says
  **Moved from** and has every action, so you can move it again, also back.
- **If you use the old session again** (it runs, or was started after the copy), it is an ordinary row again with
  **Moved to** the profile: there are two versions now.
- The original conversation is never changed. The copy Claude Code asked you to resume is put into
  `session-move-backup` in that profile's folder; nothing is deleted.
- A session you hid is refused: show it first. A hide also counts for what goes on from that session in another
  profile, under any ID it had, also a hide you make after the move: after hiding the old row, the new one stays on this
  page but is sent to no hub and no phone view either, until you show the first.
- A hub, the phone view and Claude's tracker answers list a moved session once, on its new row; while it waits, on the
  old one as **Waiting for** the profile.
- With WSL set up, a move waits for one read of WSL's hides before it settles the new session's; until then the new
  session is sent to no hub and no phone view.
- A session that was ever in a work profile goes to [another computer](#move-a-session-to-another-computer) as work,
  also from a personal profile. **Move out** refuses one that was moved between profiles, or may have been, while it or
  where it came from is hidden; and a personal one that may have come from a copy whose new session is not known. It
  names the move to finish, or the left copy to remove. With one account for both profiles, the session is in two
  profiles under one ID, and **Move out** refuses it.
- Not offered for WSL and headless sessions and one without a saved conversation.
- While a move is prepared or runs, to a profile or to another computer (the panel or the choice of computers is open,
  or the move waits or works), the row's resume command, **Move out**, **Move to**, **Hide** and **Dismiss** are greyed
  out: **Cancel** or **Stop** it first.
- The waiting goes on after **Restart server** or a restart of the computer. **Restart server** and **Stop server** are
  refused while a session is copied. Nothing else of these moves is sent to a hub or another computer.

## Move a session to another computer

Carry one Claude Code session to another Windows computer and resume it there with its history, through a folder a sync
program keeps on both. Windows only, from the page ([Move out](#move-out-on-the-page), [Move in](#move-in-on-the-page))
or a terminal.

**The pack holds the whole conversation**, with anything that was printed in it, keys included. Use only a folder you
would trust with that. It is deleted when the session has arrived. A session you pinned or hid
stays pinned or hidden; one you unhid on the other computer stays hidden here until you unhide it here too.

A session keeps one name on both computers: the one you gave it (`/rename`, `--name`), else the title Claude Code made
for it, else its folder's name.

**Set up once on each computer** (PowerShell, in the clone). `--folder` must exist; `--projects` is where your clones are;
`--personal` names a [profile](#profiles-optional) that is personal, every other one counts as work (`--personal none`: all of them).
The same three settings can also be read and saved on the page, in **⚙ Settings** > **Session move**; there a new
folder must be inside your home folder. The command takes any folder:

```powershell
python tracker.py move-setup --folder "C:\path\to\synced\claude-moves" --projects "C:\path\to\projects" --personal personal
```

### Move out on the page

With the set-up done on both computers, open a row and press **Move out**, then the computer it goes to. A computer is
offered once its updated tracker has had its page open: each writes a small card (its ID and name) into
`machines/` in the synced folder. The page server then does the rest, also with the page closed:

- While the session is open the row says to type `/exit` in its window; the tracker never closes a window. After the
  exit it counts down the 2 quiet minutes and moves the session by itself. **Stop** ends the wait, until packing begins.
- What waiting cannot fix (the same reasons as `move-out`, such as uncommitted changes) is said at once, one reason per
  line, with **Try again** and **Close**.
- A session not closed within an hour of the press is not moved.
- The waiting goes on after **Restart server** or a restart of the computer. A move cut off by the server ending is
  never run a second time by itself. **Restart server** and **Stop server** are refused while a session is packed.
- A row under **Moved out** that no computer has accepted has **Take back**, the same as `move-out --cancel`.

Only one computer can move the session in: the one you chose.

### Move in on the page

While another computer has moved a session out to this one, it has a row under **Moved in**, first in the list.
When a [hub](#hubs-v2) has told of the move before the synced folder brought it, the row says **On its way from** that
computer; once the folder has it, **Waiting: move in from**. It stays one row. **Move in** can be pressed at once in
both states: the job then waits (**Moving in: the files have not arrived yet (sent 2 min ago)**, with **Stop**) and goes
on by itself. When the files have not come 10 minutes after the move, the row adds: **Your sync program may be paused:
open it, or restart it, on both computers.** If the sender takes it back meanwhile, the job says so and ends.
The row says
**Waiting: move in from** that computer, when it was moved out (under **Last active**), and **Move in** on the row. The
section has the same columns, search and project and profile filters as the others. A session offered from a terminal
is for any computer and is shown too; one for another computer is not. **Arriving** means the pack is not all here yet:
the button works already. A session never comes in by itself.

- After the press the server does the rest, also with the page closed: **Moving in: waiting for the files** (with
  **Stop**), then **Moving in now**. After that the session has its own row, with the resume command; what the move in
  has to say (notes changed on both computers or replaced, files left behind, a pack that could not be deleted) is in
  its opened details as **Move in note**, until **Close** or until you start the session here. The opened row says
  **Moved in** with the time; the arrival is not shown as an end.
- It waits up to 24 hours for the pack. A pack of the right size with the wrong content may still be syncing: it is
  looked at again for 15 minutes before it is refused.
- A refusal (the same as `session-pull`'s) lists its reasons, with **Try again** and **Close**; after **Close** the
  session stays under **Moved in**. When several profiles fit, there is one button per profile. An offer taken back or taken by
  another computer has no **Try again**. There is no way to force an older Claude Code from the page: run
  `claude update`.
- A move in cut off by the server ending is finished by itself when only its last step was missing (see **Stopped at
  the last step?** below). Otherwise it is never run a second time by itself: **Try again**. **Restart server** and
  **Stop server** are refused while it unpacks.
- A session that arrived stays under **Moved in** (**Moved in from** that computer), with its resume command and **Move
  out**, until it is started here; then it is under **Running** and follows the usual rules. A parked or closed one is
  listed there too: its opened row says **Was parked on** (or **done on**) that computer, with the comment. **Dismiss**
  also takes it out of the section. Until it has run here it can be moved out again at once, with no `/exit` and no
  2 minutes of waiting.
- What waits is read by the page server from the synced folder; before that, a hub may have told of it (see
  [How sending works](#how-sending-works)). A hidden session stays hidden.
- On **All machines** and in Claude's tracker answers a moved session is listed once, on the computer that has it: while
  it waits, on the sender as **Waiting for** that computer; once accepted, on the receiver only (a receiver that sends to
  no hub is then not listed there). There are no move buttons there.

### Check now

Every row that waits has **Check now**: under **Moved in**, and under **Moved out** while no computer has accepted. It
reads the synced folder at once and answers in the row, with the time of the look:
- on the receiving computer: whether the offer has arrived and whether the files are complete (or how much of them is
  here), and when the move was sent, if a hub told it;
- on the sending computer: **Nobody has accepted it yet**, with **Uploaded** or **Still uploading** when Windows can
  tell (sync programs that use Windows cloud files). For a plain file or another sync program it says
  nothing about uploading.

It never downloads a pack that is only in the cloud, and it starts and restarts no program.

### What happened?

A moved row, opened, has **What happened?**, and so does a refused **Move out**, **Take back** or **Move in**. It says
where the session is, what happened last, and what to do: a button, or a PowerShell command with a **Copy** button. It
only reads. When it cannot tell (still syncing, folder away, two copies), it says that instead of guessing.

The same in a terminal, also with the page server off; **⚙ Settings** > **Session move** shows the command with the
full path of your clone, ready to copy. Without an ID it answers for every moved session, newest first:

```powershell
python "C:\path\to\claude-tracker\tracker.py" session-check
python "C:\path\to\claude-tracker\tracker.py" session-check <session id>
```

### Move it from a terminal

1. On the computer you leave: `/exit` the session and wait 2 minutes. The session ID is on its row of the page.
   ```powershell
   python tracker.py move-out <session id>
   ```
   It refuses, and lists everything at once, while the repo has uncommitted or untracked files, a commit on any branch
   that is not pushed, a stash, or unfinished work in another worktree: the source code travels through git, not in the
   pack.
2. Wait until the sync program is done, on both computers.
3. On the other computer, with the repo cloned (or press **Move in** [on its page](#move-in-on-the-page)):
   ```powershell
   python tracker.py session-pull
   ```
   It brings the repo to the session's branch (fast-forward only) and prints the resume command.

| Travels | Stays |
|---|---|
| The conversation and its subagent and tool files | Source code (through git) |
| The project's memory | `.claude/settings.json` and `settings.local.json` |
| `HANDOFF*.md`, `LEARN.md`, `CLAUDE.md`, `CLAUDE.local.md`, `.gsd`, when git does not track them | Other ignored files such as `.env`: named, not copied |

- **One copy.** After `move-out` the session cannot be resumed on the old computer: its files are in
  `~/.claude/session-move-backup/out-...` (never deleted by the tracker). `move-out --cancel <session id>` puts them
  back while no other computer has taken the session.
- **A note or memory changed on both computers** since the last move: yours stays, the other version is saved beside it
  and both are named. Changed on one side only, the changed one is used.
- **A split.** A synced folder cannot lock. When two computers act before it has synced, the session is reported as
  `SPLIT` and nothing is changed; keep one copy, they cannot be merged.
- **Stopped half way?** Run `session-pull <session id>` again, or `session-pull --release <session id>` to give it up.
  `session-pull --list` shows every moved session; [`session-check`](#what-happened) says what to do.
- **Stopped at the last step?** Just before the conversation is put in place, the synced folder is told that only that
  is left, with the conversation's size and fingerprint. The next `session-pull` or **Move in** then
  finishes the move in from that (one started on the page: the page server does it when it starts), also when you have
  resumed and gone on working meanwhile. A conversation that is not what was sent is left alone and named; `--release`
  refuses it too.
- **Refused** as well: a newer copy here, another profile kind, an older Claude Code (`--force` moves it in anyway), a
  repo with uncommitted changes, and a session run from a git worktree.
- **The record on the page** of the computer you left: the row is under **Moved out** (see [The page](#the-page)).
  Opening a row that was moved shows how often and from where to where. On the other computer the row is there once the
  session has arrived.
  The page reads the synced folder every 5 seconds and keeps what it saw in `session-moves.jsonl`, so the history stays
  when the folder is offline. A hub is told of the move (see [How sending works](#how-sending-works)). A parked or done mark travels
  with the session, with its time and the comment given to `/park` or `/close`; other comments and the cost stay on the
  old computer.
- **Known limits.** After a split you settled by deleting one copy, the session cannot be moved again. A note you deleted
  on one computer can come back with a later move. When a note differed on both computers and you did not merge it, the
  next move back can replace yours; the replaced file is named and kept.

## Back up (optional)

A backup keeps a daily copy of the tracker's data in a **private** Git repo of your own. Each machine writes only its
own folder `machines/<id>/` in that repo (`<id>` is this machine's id, see [This machine](#this-machine)), so several
machines can back up into one repo. One backup copies into `machines/<id>/`:

- the session files `session-events.jsonl`, `session-intent.jsonl` and `session-marks.jsonl` of every configured profile
  ([Profiles](#profiles-optional)): the default folder's at the top of `machines/<id>/` (with a profile list that
  leaves the default folder out, the first profile's), and each other profile's under
  `machines/<id>/profiles/<folder>/`, where `<folder>` is the profile's label made safe for a folder name, a dash and
  6 more characters;
- with WSL set up, the WSL user's session files under `machines/<id>/wsl/` (`wsl/session-events.jsonl`,
  `wsl/session-intent.jsonl`, `wsl/session-marks.jsonl`);
- `tracker-comments.json` (your row comments, so a comment deleted or lost after a backup can be got back from the
  repo's history), `tracker-legacy.json` (the old Notion rows) and `tracker-config.json` with the tracker's own
  settings only (never `hubs` or `profiles`, which an older file may still hold, with a hub login in an address; a
  file that cannot be read or does not parse as UTF-8 JSON, such as one Windows PowerShell 5 saved as UTF-16, is not
  copied, and the `backup:` line says so; a lone surrogate escape anywhere in the file, also in a profile or hub
  label, does not fail the backup: the values are kept and the backup's file is written with ASCII escapes);
- `tracker-links.json`, once [the saved index](#the-saved-index) exists: each listed session's ID, title and artifact
  links, also of conversations Claude Code has since deleted; no folder paths and no conversation text. Sessions of
  profiles that are no longer configured, in `ignore` folders or in `exclude_areas` projects are not added or updated.
  Nothing is taken out of the file: what the index knows is added to a session's entry, and a session added before
  you excluded it stays (delete its entry in the backup repo by hand if it must go). When `exclude_areas` cannot be applied or the index cannot be read, the file is left as it
  was and the `backup:` line says so;
- `machine-settings.json`, the safe part of `tracker-machine.json`, built fresh from a fixed list of keys: `id`,
  `label`, `timezone`, `hubs` (the address and label of each hub) and `profiles` (each profile's `dir` and `label`).
  It never holds `hub_tokens`, `hub_pending`, a hub token, a join code or anything from `tracker-hub.json`; a restore
  copies it back only onto the same machine (see **Restore** below).

The session files and `tracker-legacy.json` are all the tracker needs to rebuild its lists. A source file that does
not exist is skipped, never created, and a backup commits only the files it wrote. The backup holds session names,
folder paths, next steps and resume commands, so the repo must stay private. To set it up:

1. Create an empty **private** repo, for example on GitHub (do not let it add a README: the backup writes its own).
   Do not make it public. Git must be able to push to it without asking (for example, you pushed to GitHub from this
   laptop before, so the login is saved; if not, clone the empty repo once by hand and sign in when Git asks).
2. In PowerShell, from the clone:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\install-backup-task.ps1 -Repo https://github.com/<you>/<your-private-repo>.git
   ```
   It clones that repo to `$env:USERPROFILE\.claude\tracker-backup`, creates the scheduled task
   `claude-tracker-backup` (every day at 13:00, or at the next chance if the laptop was off; Windows stops a run
   that takes more than 10 minutes), and runs one backup right away. The last line should start with `backup:`;
   `backup failed: ...` says what to fix ([Troubleshooting](#troubleshooting)). A machine with no id yet is refused
   with `backup failed: this machine has no id yet ...`: open the sessions page once, or run
   `python tracker.py machine`, then back up again (the backup never makes an id itself). A task made by an earlier
   version stops a run after 5 minutes: run this step again (no `-Repo` needed once the clone exists) to get the
   10 minutes.
   Without `profiles`, if `CLAUDE_CONFIG_DIR` points at another folder while `$env:USERPROFILE\.claude` holds
   sessions too, nothing is backed up (`backup failed: CLAUDE_CONFIG_DIR is ...`): list both folders in
   [Profiles](#profiles-optional), or run it without the variable if `~\.claude` holds the sessions to back up.
3. Check: `Get-ScheduledTask -TaskName claude-tracker-backup` shows `Ready`. Each run adds a `backup: ...` line
   to `tracker.log`, and the page shows the last backup (red if it failed) and a **Back up now** button. Click
   the "Last backup ..." text to open the backup repo's page (the phone view) in the browser; it is built from the
   clone's `origin` address, without any login in it.

**Several machines in one repo.** Run step 2 on each machine with the same `-Repo`. Each machine writes only its own
`machines/<id>/` folder and its own screenshot branch `phone-view-<id>`. All machines back up to one branch: a clone
of an empty repo takes the branch another machine already made (the repo's default branch, else `main`), or `main`
when there is none yet, whatever its own git would name it. When another machine pushed first, the
backup rebases its commit onto that machine's backup and pushes once more; the push is never forced, so no machine
can overwrite another's backup. When two machines changed the same file at the same moment (normally the top
`README.md`), the run fails once with `backup failed: another machine changed the same file; ...` and the next backup
writes this machine's files again. One backup runs at a time in one clone: when the daily task and **Back up now**
meet, the second is refused with `backup failed: another backup is running` and changes nothing.

**Phone view.** Each backup also writes `machines/<id>/README.md`, so opening the repo in the GitHub app (or on
github.com) on your phone shows this machine's Running and Parked sessions: a dark screenshot in the page's style (no
buttons or filters) with an **Open the screenshot** link under it, for a viewer that shows no picture, then the same
rows as tables (name, Windows or WSL, state, time, next step, resume command) you can search and copy from. A row with
comments shows only how many (**💬 N**), never their text. Only sessions from Claude Code windows appear (no
headless runs, no dismissed rows); ended and done sessions and the old Notion rows (`tracker-legacy.json`) stay in
the data files only. Times are the laptop's local time, never "x min ago", so a day with no change adds no
commit: the latest commit's time is when the content last changed. The phone view includes each session's next step
from its HANDOFF file and its resume command, so keep the backup repo private.

**The screenshot.** The image `phone-view.png` is not committed with the data files: it lives on its own branch
`phone-view-<id>`, which holds only the latest screenshot. A new screenshot replaces the old one there, so the repo
no longer grows by one image per changed day. GitHub lists these branches; leave them (a deleted one is made again
by the next backup). The screenshot is made by Microsoft Edge running hidden (about 20 s; stopped after 90 s), only
when the page changed. If Edge is missing or fails, or the image cannot be pushed, the `backup:` line (in
`tracker.log` and on the page) ends with `(phone view image skipped: ...)`; the tables are still current, the
previous screenshot stays and may be out of date, and the next backup tries again.

**The list of machines.** The top `README.md` of the repo lists every machine that backs up there: a link to its
folder `machines/<id>/` with its label (its id when it has no label). If the repo already has a top `README.md` that
claude-tracker did not write, that file is left alone and the `backup:` line says
`README.md was not written by claude-tracker`; each machine's own `machines/<id>/README.md` is still written. Delete
or rename that file to get the list, or keep it there to keep the list out.

**Backups from an earlier version.** An earlier version wrote its files at the top level of the backup repo
(`session-events.jsonl`, `session-intent.jsonl`, `tracker-legacy.json`, `tracker-comments.json`, `wsl/`,
`phone-view.png`). They are left as they are (the repo's history keeps them too) and are no longer updated; new
backups go to `machines/<id>/`. The restore below covers both.

HANDOFF files (and any `LEARN.md`) are not backed up; they live in each project folder (only their next step appears in the
phone view).

The restore below uses the default folder `$env:USERPROFILE\.claude`; with `CLAUDE_CONFIG_DIR` set, restore the data
files into that folder. The backup clone itself is always `$env:USERPROFILE\.claude\tracker-backup`, and backup
results go to `$env:USERPROFILE\.claude\tracker.log`.

**Restore on a new laptop** (it replaces any data files already there):
1. Do steps 1 and 2 of [Install on Windows](#install-on-windows).
2. Get the backup, and set `$b` to the folder of the machine to restore. Find its `<id>` in the list of the top
   `README.md`, or by the `label` in each folder's `machine-settings.json`:
   ```powershell
   git clone https://github.com/<you>/<your-private-repo>.git "$env:USERPROFILE\.claude\tracker-backup"
   $b = "$env:USERPROFILE\.claude\tracker-backup\machines\<id>"
   ```
3. Copy the data files into place:
   ```powershell
   Copy-Item "$b\session-*.jsonl" "$env:USERPROFILE\.claude\"
   Copy-Item "$b\tracker-comments.json" "$env:USERPROFILE\.claude\"
   Copy-Item "$b\tracker-legacy.json" "$env:USERPROFILE\.claude\"
   Copy-Item "$b\tracker-config.json" "$env:USERPROFILE\.claude\"
   Copy-Item "$b\tracker-links.json" "$env:USERPROFILE\.claude\"
   ```
   `tracker-links.json` is there only if the old laptop had one; the page server loads it into its saved index at
   its next start.
   With profiles, copy each other profile's files into that profile's folder (the folder name in the backup starts
   with the profile's label; `machine-settings.json` lists the profiles with their folders):
   `Copy-Item "$b\profiles\<folder>\session-*.jsonl" "<that profile's folder>\"`
4. Only when this is the same machine (its disk was replaced or Windows reinstalled, and no other machine uses its
   id), put its id, label, time zone, `hubs` and `profiles` back now, before step 5 makes a new id:
   ```powershell
   Copy-Item "$b\machine-settings.json" "$env:USERPROFILE\.claude\tracker-machine.json"
   ```
   The hub tokens are not in the backup: on each hub, **Remove** this machine (the hub refuses a machine it already
   holds), then, once this machine's page runs (after step 5), press **Join hub** here again. On another laptop
   skip this step (see below).
5. Continue the install at step 3.
6. Recreate the daily task (no `-Repo` needed, the clone exists):
   `powershell -NoProfile -ExecutionPolicy Bypass -File .\install-backup-task.ps1`
7. WSL, after `wsl-setup`:
   `Copy-Item "$b\wsl\session-*.jsonl" "\\wsl.localhost\<distro>\home\<linux-user>\.claude\"`

Never copy `machine-settings.json` onto another laptop: two machines would then share one id, and a hub would mix
or refuse their rows. On another laptop only read it: enter its `hubs` and `profiles` in
**⚙ Settings**, **Profiles** and **Hubs**, with each `dir` changed to that laptop's folders. The new
laptop gets its own id and backs up into a new `machines/<id>/` folder.

Which session a [move to another profile](#move-a-session-to-another-profile) came from is only in
`session-switches.json`, which is not in the backup. So a session that you moved to another profile and hid only
afterwards may no longer be hidden in its new profile after a restore, and can be sent to a hub and shown in the phone
view. Hide it in the new profile too: after step 5, before you join a hub and before step 6, which backs up at once. The
mark that a session was once in a work profile is lost in the same way, so such a session, now in a personal profile,
moves to another computer as a personal one.

A backup made before this version has no `machines` folder; restore it with the old two lines instead of steps 2, 3
and 7 (the clone command of step 2 first):
```powershell
Copy-Item "$env:USERPROFILE\.claude\tracker-backup\*.json*" "$env:USERPROFILE\.claude\"
Copy-Item "$env:USERPROFILE\.claude\tracker-backup\wsl\*.json*" "\\wsl.localhost\<distro>\home\<linux-user>\.claude\"
```

Then `python tracker.py list --all` shows your parked and done sessions again.

## Update

**From the page.** When a newer release is out, a bar at the top of the list says **New software is available** with
its version. **Update now** takes it: the tracker merges the release, runs `install` (and `wsl-setup` when this computer
tracks WSL) and `selftest`, and restarts the page server; the page reloads by itself. **What's new** opens the release on
GitHub, **Later** hides the bar until the next release, and **⚙ Settings > Server** shows the running version, when it
last looked, and **Check now**. Every computer is offered every release, and updates only when you press the button on
it. Restart open Claude Code sessions afterwards.

- **Looking.** The page server asks `api.github.com` for the newest release of the clone's own `origin`, soon after its
  start and every 6 hours, and fetches that release's tag. No token, computer name or user name is sent. Only a clone
  whose origin is on github.com looks; set `TRACKER_UPDATE_CHECK=off` to stop the looking by itself (**Check now**
  still looks).
- **When it will not update** the bar says why in one line: the copy is not a git clone of its own, it is on another
  branch than `main` or `master` or on a pinned version, a file of the tracker was changed, or it has commits of its own.
  Your files are never overwritten. A copy with no `.git` at all (a downloaded ZIP, for example) gets no bar: only
  **Check now** in Settings says why.
- **It waits** while a diff viewer is open, a session is being moved or copied, or a backup runs; and while it updates,
  those and **Restart server** and **Stop server** wait. A scheduled backup that starts while an update is installing
  does not wait: it is skipped (`backup failed: another backup is running` in `tracker.log`), and the next one runs as
  usual.
- **When something fails** (the merge, `install`, a new `FAIL` line of `selftest`, or the new page server not
  answering within 60 seconds, or Ctrl+C) the version from before is put back. The bar says what failed and which files
  are there now: the version from before, the new version, or mixed. A `FAIL` line that was there before does not
  count, and neither does an `install` that already reported the same problem (same exit code and same line) before
  the update. A file that is neither the old nor the new version is left as it is and named.
- **An update that did not finish** (the computer was shut down, or the old files could not be put back) is said, with
  the step it stopped in. When the new files are there, the bar and `python tracker.py update` offer **Finish update**,
  also without a connection to GitHub; if that fails too, it goes back to the version the update started from.
  Otherwise `python tracker.py selftest` shows what is left to do. After **Later** on it, a newer release, when there
  is one, is offered at the next look (or with **Check now**), and **Later** on that one brings the unfinished update
  back at the next look. An update that you completed by hand may still show "did not finish" until you
  press **Finish update** or **Later**.
- **Update all your computers together:** the bar says so when a release changes how computers talk to each other (the
  number in the file `link-version`), and asks a second time.

From a terminal, `python tracker.py update` looks and says, and `python tracker.py update --now` does the same update
while the page server is stopped (`--all` for a release that every computer must take).

The commands below do the same by hand, and are the way from a version without the button (v3.3.0 and older).

**From v2 to v3 the built-in commands became basic.** `install` and `wsl-setup` replace the v2 commands and rules
file with them; each old file is kept next to the new one as `<name>.bak-<time>`. Your `LEARN.md`, `CLAUDE.md` and
HANDOFF files are not touched by the install; the basic `/park` keeps a HANDOFF's other sections. If you have your
own set of commands, get it ready first: after `git pull`, run `python tracker.py install --from <folder>` instead of
plain `install` below ([Your own commands](#your-own-commands)). Restart open Claude Code sessions, because their old
command text would read the new rules. To keep the v2 behaviour, stay on v2.1.0 (`git checkout v2.1.0`, then the same
install steps; it ignores a saved `--from` folder).

With a hub, update the hub machine first, then each sending machine ([How sending works](#how-sending-works), "The hub
proves itself").

```powershell
cd C:\tools\claude-tracker      # your clone
git pull
python tracker.py install       # refreshes the commands and the hook (in every profile folder, if any)
python tracker.py wsl-setup <distro> <linux-user>   # only if you use WSL
python tracker.py selftest
```
Then restart the page server: choose **⚙ Settings > Server > Restart server** on the page; the page reloads by itself when
the new server answers. From a version before 1.10.0 use **Server ▾ > Restart server**; from one without that
menu, press **Stop server** once and
double-click `sessions.cmd` (or use the Start-menu shortcut). Open Claude Code sessions keep the old command text
until restarted.

**Which version is running:** the foot of the sidebar shows it (under the title in a window less than 800 px tall),
such as `v2.0.1 build 14 (abc1234)`: the last release, the commits since it, and the commit (from git; the tracker has no version file). The page server works it
out when it starts, so after `git pull` it shows the old one until **Restart server**. A clone without release tags
shows the newest [CHANGELOG.md](CHANGELOG.md) heading and the commit (`git fetch --tags` brings the tags); a copy
that is not a git checkout shows the heading alone, such as `v2.0.1+unreleased`. On a hub, **⚙ Settings > Hubs**
shows beside each machine the version it last sent, and **All machines** shows it under the machine's name in the
sidebar. A machine on an older version shows only the heading. Hub and senders need not run the same version.

**Coming from v1.10.0:** if you use the backup, run `install-backup-task.ps1` once more (no `-Repo` needed): the task
gets a 10-minute limit. The next backup writes into `machines/<id>/` in the backup repo, and its top `README.md`
becomes a list of machines, with each machine's picture in its folder ([Back up](#back-up-optional)). The clone is
now always `$env:USERPROFILE\.claude\tracker-backup`; if yours is in another folder because `CLAUDE_CONFIG_DIR` is set,
move it there first. If you moved the folder with `CLAUDE_CONFIG_DIR` and `$env:USERPROFILE\.claude` still holds
old session files, list both folders in [Profiles](#profiles-optional), or the backup stops with `backup failed:
CLAUDE_CONFIG_DIR is ...`. Settings are now one screen, **⚙ Settings**.

**After moving the clone or upgrading Python,** run the same steps from the new place, and run
`install-shortcuts.ps1` and `install-backup-task.ps1` again if you use them: they also store both paths.
`selftest` reports a hook whose Python or clone is gone.

**Pin a version or go back:** every release has a tag (`v1.0.0`, ...; see [CHANGELOG.md](CHANGELOG.md)).
`git fetch --tags` then `git checkout v1.0.0` instead of `git pull`, followed by the same install steps;
`git checkout main` and `git pull` return to the latest. For example, to get the page as v1.10.0 shows it (sidebar,
column names, ⚙ Settings) back after a later version changed the look:

```powershell
cd C:\tools\claude-tracker      # your clone
git fetch --tags
git checkout v1.10.0            # Git says "detached HEAD": expected, you are on that release
python tracker.py install
python tracker.py wsl-setup <distro> <linux-user>   # only if you use WSL
python tracker.py selftest
```
Then restart the server from the page you have open now (it is still the later version): **Restart server** in
its menu (**⚙ Settings ▾** in 1.10.0). Close any open diff viewer first: Restart server is refused while one is
open. If you cannot find it, press **Stop server** and double-click `sessions.cmd`. The page reloads in the old
look. Your comments and settings are kept: they live in the browser and in `~/.claude`, not in the clone. Pins and
hidden rows: a release before v3.1.0 shows none of them, and they are back when you return to the latest. A setting added after that release is ignored by it until you return to the latest.

v3.3.0 and older do not read `session-switches.json`, the only place that says which session a
[move to another profile](#move-a-session-to-another-profile) came from. So a session that you moved to another profile
and hid only afterwards may not be hidden in its new profile with such a version, and can be sent to a hub: hide it in
the new profile too, before you go back. The mark that a session was once in a work profile is lost in the same way, so
such a version moves it from a personal profile to another computer as a personal one.

To use another port than 47321, set it for your user:
`[Environment]::SetEnvironmentVariable('TRACKER_PORT', '47400', 'User')`. Sign out and in again.

## Uninstall

Run the commands from your clone (`cd C:\tools\claude-tracker`), and delete the clone only at the end.

1. On a machine that sends to a hub, leave the hub first: **⚙ Settings > Hubs > Leave hub**, or
   `python tracker.py hub --remove <hub address>`. Then, on the hub, **Remove** this machine.
2. Choose **⚙ Settings > Server > Stop server** on the page.
3. Run `python tracker.py uninstall`. It removes the `tracker.py hook` entries from `settings.json` (dated backup
   first) and the files `install` wrote, from `$env:USERPROFILE\.claude` or every profile folder, and keeps your
   other hooks, your own command files, `*.bak-*` backups, `session-cost` and the data files. When it names a
   `settings.json` it cannot read, fix that file and run it again, or do step 4 by hand. On Windows, when the hub's
   firewall rule is still there, it ends with
   `Firewall rule: run .\install-hub.ps1 -Remove in PowerShell as administrator` (see step 7).
4. By hand instead of step 3: in `$env:USERPROFILE\.claude\settings.json`, under `"hooks"`, in `SessionStart` and
   `SessionEnd`, delete each entry whose `command` ends with `tracker.py hook`, for example
   `{"hooks": [{"type": "command", "command": "<python.exe> -I -S <clone>/tracker.py hook", "timeout": 10}]}`.
   Check the file is still valid: `Get-Content $env:USERPROFILE\.claude\settings.json | ConvertFrom-Json`.
   Then delete `park.md`, `close.md`, `can-close.md`, `handoff.md` and `sessions.md` from
   `$env:USERPROFILE\.claude\commands\` (rename back any `<name>.bak-<time>` of yours), and the folder
   `$env:USERPROFILE\.claude\tracker\`. Delete `$env:USERPROFILE\.claude\session-cost\` too if you want (the
   status line stops saving costs once that folder is gone).
5. If you use them, remove the shortcuts and the backup task:
   ```powershell
   Remove-Item "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\claude-session-tracker.lnk", "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\claude-session-tracker.lnk"
   Unregister-ScheduledTask -TaskName claude-tracker-backup
   ```
6. Remove the notifications' app name and URL scheme:
   ```powershell
   Remove-Item -Recurse "HKCU:\Software\Classes\AppUserModelId\ClaudeTracker.Sessions" -ErrorAction SilentlyContinue
   Remove-Item -Recurse "HKCU:\Software\Classes\claude-tracker" -ErrorAction SilentlyContinue
   ```
   If you installed the taskbar app **Claude sessions**, uninstall it (in its window: the menu > Uninstall). If you
   added claude-session-tracker to Settings > System > Notifications > Set priority notifications, remove it there.
7. If you added the firewall rule for [hub mode](#hub-mode), remove it in PowerShell as administrator, from the clone:
   ```powershell
   cd C:\tools\claude-tracker
   powershell -NoProfile -ExecutionPolicy Bypass -File .\install-hub.ps1 -Remove
   ```
   Without the script, use the by-hand undo under [Hub mode](#hub-mode), **Firewall**.
8. If you registered the [agent server](#ask-an-agent-mcp), remove it: `claude mcp remove --scope user claude-tracker`.
   For a registration in a profile, set `CLAUDE_CONFIG_DIR` to that profile's folder first
   ([Ask an agent](#ask-an-agent-mcp)).
9. If you set another port ([Update](#update)), remove the variable:
   `[Environment]::SetEnvironmentVariable('TRACKER_PORT', $null, 'User')`.
10. WSL, if set up: run `python tracker.py wsl-setup off`. Inside WSL, delete the `tracker.py hook` entries from
    `~/.claude/settings.json` as in step 4, then (bash):
    ```bash
    rm ~/.claude/commands/{park,close,done,can-close,handoff}.md; rm -r ~/.claude/tracker ~/.claude/session-cost
    ```
11. Delete the clone. If you want no trace, also delete these from `$env:USERPROFILE\.claude`:
   `session-events.jsonl`, `session-intent.jsonl`, `session-marks.jsonl`, `tracker-legacy.json`, `tracker.log`, `tracker-config.json`,
   `tracker-config.json.last`, `tracker-config.json.bak-*`, `tracker-comments.json`, `session-switches.json`, `tracker-wsl.json`, `tracker-machine.json`, `tracker-hub.json`, `tracker-hub.lock`, `tracker-hub-exclude.txt`, `tracker-hub-snapshots.json`, `diff-warnings.json`, `toast-icon.png`, `restart.log`, `notify-sent.json`, `tracker-index.db` (also `tracker-index.db.damaged-*`; it holds the artifact links of conversations Claude Code has deleted), `tracker-links.json`, `tracker-backup\` and `settings.json.bak-*`. With profiles, the same data
   files (`session-events.jsonl`, `session-intent.jsonl`, `session-marks.jsonl`, `session-cost\`) also exist in each profile folder.
   Do **not** delete `sessions\` or `projects\`: they are Claude Code's own (your session history).

These are left too, if you want them gone: in each profile folder `tracker.log` and `settings.json.bak-*`; any
`<name>.bak-<time>` command files; in WSL `session-events.jsonl`, `session-intent.jsonl`, `session-marks.jsonl`, `tracker.log` and
`settings.json.bak-*` in `~/.claude`; the `HANDOFF*.md` and `LEARN.md` files in your projects (and the `@LEARN.md`
line in a `CLAUDE.md`, both left from v2 or your own commands); and your private backup repo on its server.

Check: `tracker.py hook` no longer appears in `settings.json`, and a new session says `/park` is unknown.

## Files

`~/.claude` means `$env:USERPROFILE\.claude` on Windows and `/home/<linux-user>/.claude` in WSL. Paths without
`~/.claude` are in the clone. With [profiles](#profiles-optional), each profile folder holds its own
`session-events.jsonl`, `session-intent.jsonl`, `session-cost/`, `tracker.log` (its hook errors), `settings.json` and
`commands/`, while
`tracker-config.json` and `tracker-machine.json` stay in `~/.claude`.

| Path | What |
|---|---|
| `~/.claude/session-events.jsonl` | Start and end lines, written by the hook |
| `~/.claude/session-intent.jsonl` | Park and done marks (`/park`, `/close`, dismiss) |
| `~/.claude/tracker-legacy.json` | Old rows with no session ID (from an earlier version; most installs have none) |
| `~/.claude/tracker.log` | Hook errors, backup results, page actions (`web diff:`, `web dismiss:` ...), config problems |
| `~/.claude/tracker-comments.json` | Windows only: your comments on session rows (💬 on the page, Windows and WSL rows), by session ID; written by the page server |
| `~/.claude/session-switches.json` | [Moves between profiles](#move-a-session-to-another-profile): the jobs and which session went where, with the names, IDs and folders; kept, as it is what says **Moved to**; not in the backup |
| `~/.claude/session-marks.jsonl` | Pins, hides and the comments given to `/park` and `/close`; one line per change, only added to |
| `~/.claude/tracker-index.db` | [The saved index](#the-saved-index): what was read from the transcripts (paths, titles, artifact links; no conversation text), written by the page server |
| `~/.claude/tracker-links.json` | Only when you copied it there during a restore: saved titles and links to load at the next start |
| `~/.claude/diff-warnings.json` | Windows only: warnings from diff runs (the repo changed while the viewer was open), until dismissed on the page |
| `~/.claude/toast-icon.png` | Windows only: the notifications' icon, written by the page server |
| `~/.claude/update-state.json`, `update.lock` | The last [update](#update): its step, the commits from and to, what went wrong, and the release put away with **Later**; the lock is empty |
| `~/.claude/restart.log` | Errors of the server that **Restart server** started (empty when it started fine) |
| `~/.claude/notify-sent.json` | The notifications' state (what was shown, what is waiting), handed to the next run during a restart, then removed |
| `~/.claude/session-cost/<id>.json` | Each session's cost, saved by the status-line script (created empty by `install` / `wsl-setup`) |
| `~/.claude/tracker-config.json` | Your settings: `areas`, `ignore`, `diff`, `notify`, `notify_after`, `notify_kinds`, `notify_mute`, `ask_patterns`, `ask_paragraphs`, `exclude_areas` (all optional; shown and changed in **⚙ Settings**) |
| `~/.claude/tracker-config.json.last` | The settings as they were before the tracker's last change of `tracker-config.json`: a save, a mute or a Reset on the page, the one-time move of `hubs` and `profiles`, or `areas --suggest --write`. One copy, replaced at each change and only when something changed. **Reset to last** swaps the two files, so a second Reset to last undoes the first. The one-time move and the CLI's `areas --suggest --write` also keep a dated `tracker-config.json.bak-<time>` copy |
| `~/.claude/tracker-machine.json` | This machine's id, label and time zone ([This machine](#this-machine)), `hub_tokens` ([Hubs (v2)](#hubs-v2)), the hub list `hubs` and the work profiles `profiles`; also `hub_pending` (a Join hub waiting for the hub: hub address, code creation time, expired, and `join_code` for a join code that got no answer; never the token), `setup_choice` (the first-start answer: single, create or join) and `new_install` (written once when the file is created: true when no tracker data file existed yet); created by the page server, `install`, `python tracker.py machine` or `hub --add`; backed up only in part, as `machines/<id>/machine-settings.json` (id, label, time zone, `hubs`, `profiles`; never `hub_tokens`, `hub_pending`, `setup_choice` or `new_install`), so deleting it drops `hubs` and `profiles` here (copy them from Connections (never reset) first) |
| `~/.claude/session-moves.jsonl` | The history of [moved sessions](#move-a-session-to-another-computer), written by the page server while session move is set up: per move the session IDs and name, from and to which computer, and when. Only added to; not in the backup |
| `~/.claude/session-moving.json` | The page's **Move out**, **Take back** and [**Move in**](#move-in-on-the-page) jobs that wait, were refused or have something to say, so that they survive a restart; session IDs, the other computer and the reasons, and for a move in the session's name and resume command; not in the backup |
| `~/.claude/session-move-backup/` | [Moved sessions](#move-a-session-to-another-computer): what was put away or replaced (in each profile folder), and which notes came from which computer (`landed.json`); the settings are `session_move` in `tracker-machine.json`, which the backup leaves out of its `machine-settings.json` |
| `~/.claude/tracker-hub.json` | [Hub mode](#hub-mode) only: the machines that may send here (label, SHA-256 of the token, the machine id it is bound to), the viewer key, the hub flag (`"hub": true`, set by Create hub, cleared by Stop being a hub) and pending join codes (label, SHA-256, creation time and a short ref, never the token; removed when used, cancelled or expired); written by `python tracker.py hub-serve` and by the page server (Create hub, Stop being a hub, Add a machine, Remove, Make a join code, Cancel and the bound id); never backed up; on Linux / WSL readable only by you |
| `~/.claude/tracker-hub.lock` | [Hub mode](#hub-mode) only: an empty file that `hub-serve` and the page server lock while they change `tracker-hub.json`; never deleted by the tracker, and no harm when it stays |
| `~/.claude/tracker-hub-exclude.txt` | [Hub mode](#hub-mode) only, while `exclude_areas` or `ignore` is in use: the path of the `tracker-config.json` that hides rows, so that `/all` shows none of this machine's rows when that file is missing; written and removed by the page server |
| `~/.claude/tracker-hub-snapshots.json` | [Hub mode](#hub-mode) only: the latest session list of each sending machine, written by the page server; never backed up; on Linux / WSL readable only by you |
| `~/.claude/tracker-wsl.json` | Windows only: which WSL distro and user to read (written by `wsl-setup`) |
| `~/.claude/tracker/session-rules.md` | The rules the session commands follow (written by `install` / `wsl-setup`) |
| `~/.claude/tracker-backup/` | Windows only: clone of your private backup repo (optional). This machine writes `machines/<id>/` there (the data files, `machine-settings.json` and its phone view `README.md`); the top `README.md` lists the machines; the screenshot is on the branch `phone-view-<id>`; `.git\tracker-backup.lock` keeps two backups from running at once |
| `~/.claude/sessions/<pid>.json` | Claude Code's own live status (read only; the `.key` files are never opened) |
| `~/.claude/projects/*/<id>.jsonl` | Claude Code's transcripts: read for titles and artifact links; `/park` and `/close` append the title lines `/rename` writes |
| `tracker.py` | Hook, installer, session list, the commands' helper (`status`, `mark`, `intents`, `exclude`) |
| `tracker-config.default.json` | The default settings: what **Reset to default** writes as the whole `tracker-config.json` ([Project areas](#project-areas-optional), Defaults); it never holds `hubs` or `profiles` |
| `tracker_web.py`, `tracker_page.html`, `tracker_all.html` | Page server, the page, and the merged page `/all` of [hub mode](#hub-mode) |
| `tracker_mcp.py` | The read-only server for an agent, `python tracker.py mcp` ([Ask an agent](#ask-an-agent-mcp)); stdin and stdout only |
| `tracker_index.py` | [The saved index](#the-saved-index): the SQLite file and the backup's text copy of its links and titles |
| `tracker_snapshot.py` | Builds the snapshot sent to hubs ([Hubs (v2)](#hubs-v2)); no network |
| `tracker_push.py` | Sends the snapshot to each hub with a token: the only code that connects to a hub, with Join hub's one reachability check |
| `tracker_hub.py` | The hub side ([Hub mode](#hub-mode)): the hub flag, the pairing code (made and read there), tokens, the stored lists, the answer to each push; opens no connection |
| `tracker_backup.py` | The backup's git steps for `python tracker.py backup`: the lock, the sync before writing, the commit of only the files it wrote, the push with one rebase and retry (never forced) and the screenshot branch `phone-view-<id>`; talks only to the backup clone's `origin` |
| `tracker_update.py`, `tracker_update_helper.py` | [Update](#update): looking for a release, whether this copy may take it, the update and going back; the helper runs from a temp folder during an update |
| `link-version` | One number: computers with different numbers cannot send to a hub or move sessions between them ([Release](#release)) |
| `tracker_history.py` | The page's history of moves and its **Moved out** rows: reads the records in the synced folder in the background |
| `tracker_moving.py` | The page's **Move out**, **Take back** and **Move in**: the waiting jobs and the thread that runs them |
| `tracker_switch.py` | [Moving a session to another profile](#move-a-session-to-another-profile): the waiting jobs, the copy, the new session and the thread that runs them |
| `tracker_move.py`, `tracker_pack.py` | [Moving a session](#move-a-session-to-another-computer): the records and packs in the synced folder; `move-out` and `session-pull` |
| `tracker_pagelist.py` | How the page server gives the page its list: the last one at once while a new one is slow to build, the Windows rows while WSL is slow to answer, and a line in `tracker.log` for a build over 5 s |
| `tracker_news.py` | The [news of a move](#how-sending-works) a hub carries: what is sent, asked and shown, and the rows of a moved session on **All machines** |
| `tracker_cloud.py` | Whether Windows says a file is uploaded, for [Check now](#check-now); never opens the file |
| `tracker_check.py` | [What happened?](#what-happened): the answer for a moved session, on the page and in `session-check`; only reads |
| `commands/*.md`, `docs/session-rules.md` | Templates for the session commands and their rules (`install` and `wsl-setup` fill in `{{TRACKER}}`, `{{RULES}}`, `{{RULES_READ}}`, `{{RESUME}}`) |
| `docs/diff-provider.md` | What the **diff** button runs and reads: the contract any diff program must meet |
| `sessions.cmd`, `install-shortcuts.ps1` | Start the server; create the sign-in and Start-menu shortcuts |
| `install-backup-task.ps1` | Create the daily backup task |
| `install-hub.ps1` | Windows, as administrator: the [hub mode](#hub-mode) firewall rule (`-Port`), new machines (`-AddMachine`), or removing the rule (`-Remove`) |
| `notify.ps1` | Shows one Windows notification for the page server (Windows PowerShell 5.1) |
| `HKCU\Software\Classes\AppUserModelId\ClaudeTracker.Sessions` | Windows registry: the notifications' app name, written by the page server on its first notification |
| `HKCU\Software\Classes\claude-tracker` | Windows registry: the URL scheme a notification click launches (runs `pythonw tracker.py open-app`), written by the page server when a notification is due and the key is missing or different |

Environment variables: `TRACKER_PORT` the page's port, in [hub mode](#hub-mode) also the port other machines use. The tracker reads Claude Code's folder from
`CLAUDE_CONFIG_DIR` like Claude Code does. (`TRACKER_HOME`, `TRACKER_BACKUP` and `TRACKER_WSL_ROOT` exist for the tests.) `python tracker.py serve --no-browser` starts the server without
opening a browser.

## Troubleshooting

- **"running scripts is disabled on this system":** run the `.ps1` file as shown, with
  `powershell -NoProfile -ExecutionPolicy Bypass -File .\<script>.ps1`.
- **`python` opens the Microsoft Store, or `pythonw` is under `WindowsApps`:** see install step 1.
- **No notification:** look for `notifications:` lines in `tracker.log` (a company policy may block PowerShell
  scripts or notifications), check Settings > System > Notifications (on, claude-session-tracker allowed, Do
  not disturb as above), and that the page server is running (started, or restarted after an update). A prompt answered within `notify_after` (5)
  seconds gives none by design.
- **The app window shows the browser's offline page:** it was reloaded while the server was stopped; starting the
  server brings that window to the front but does not reload it. Press F5 in it.
- **After Restart server the page stays unreachable:** read `~/.claude/restart.log` (the new server's errors,
  for example after a `git pull` that needs `python tracker.py install`), fix the cause, then double-click
  `sessions.cmd`.
- **A question is not shown as ❓ (or a plain reply is):** run `python tracker.py asks --test "<the last
  paragraph>"` to see which pattern matches, and adjust `ask_patterns` (Project areas). Only the last
  paragraph of the last reply counts, or the last N with `ask_paragraphs`; a question above a list needs
  `ask_paragraphs` (Project areas).
- **A session open in a window is not under Running:** check its status file exists in
  `$env:USERPROFILE\.claude\sessions\`. A session started before `install` shows but its end is not recorded;
  restart it.
- **Nothing is tracked at all:** run `python tracker.py selftest` and read `tracker.log`. A hook whose Python or
  clone was moved fails before tracker.py runs, so the log stays empty; `selftest` reports it, and
  `python tracker.py install` fixes it.
- **`/park` or `/can-close` is unknown, or asks to run `tracker.py status|mark|note|intents|exclude`:** run
  `python tracker.py install` again from the clone, then start a new session (open sessions keep the old
  command text). A prompt to edit a HANDOFF file is normal.
- **`install` says the clone path has a space:** move the clone to a path without spaces and run it there.
- **`wsl-setup` says `Not found`, or that there is no such distribution:** see [Add WSL](#add-wsl-optional), step 2.
- **`backup failed: ...` in `tracker.log` or red on the page:** the text after it says what to fix.
  `no clone at ...`: step 2 of [Back up](#back-up-optional) was not run. `commit failed: ...`: Git has no
  `user.name` / `user.email`. `fetch failed: ...` or `push failed: ...`: Git cannot reach the repo or log in to it
  without asking. `tracker_backup.py is missing beside tracker.py`: run the backup from the clone (a single-file
  copy, such as the one in WSL, cannot back up). `the machine id in tracker-machine.json cannot be a folder name`:
  the file was edited by hand; put back the id it had. `the backup clone is not on a branch`: in
  `~/.claude/tracker-backup` run `git switch <branch>`. `the backup repo has several branches and none is named
  main`: the clone has no commit yet and cannot tell which branch to use; run `git switch <the backup branch>` there.
  A run that Git or Windows stopped half way can leave a lock file such as `.git/index.lock`; the next backup removes
  it once it is older than 4 minutes, and its `backup:` line ends with `(git lock files a stopped backup left were
  removed: ...)`. Fix it and press **Back up now**.
- **`backup failed: git may still be running in the backup clone ...`:** a git lock file there (named at the end) is
  less than 4 minutes old, so a git may still use it: one you run in `~/.claude/tracker-backup`, or one a run started
  that has not ended. Nothing was changed. Wait a few minutes and press **Back up now**.
- **`backup failed: a git lock file in the backup clone cannot be deleted: ...`:** another program (an editor, a
  Git window, a virus scanner) has that file open. Close it, or delete the file by hand when no git runs in the
  clone, and press **Back up now**.
- **`backup failed: this machine has no id yet ...`:** the machine file `tracker-machine.json` has no id yet; the
  backup never makes one itself. Open the sessions page once, or run `python tracker.py machine`, then press
  **Back up now**.
- **`backup failed: another machine changed the same file; ...`:** two machines that back up into one repo changed
  the same file (normally the top `README.md`) between this run's start and its push. Nothing was forced or lost:
  the next backup sets this run's commit aside and writes the files again, and its `backup:` line says so.
- **`backup failed: another backup is running`:** the daily task and **Back up now** ran at the same time in one
  clone; the second changed nothing. Try again in a minute.
- **Page not reachable, or `sessions.cmd` opens nothing:** run `python tracker.py serve` in PowerShell to see
  the error (or look for `serve failed` in `tracker.log`). If port 47321 is in use, set `TRACKER_PORT`
  ([Update](#update)). **⚙ Settings > Server > Stop server** keeps it stopped until you start it again (or the next sign-in, with the
  Startup shortcut).
- **`this machine has the same machine id as the hub` on a machine that sends to a hub, and its rows are not on `/all`:**
  its `~/.claude` was copied from the hub, `tracker-machine.json` included, so both have one id. The copy also holds the
  hub's own files, which would make that machine a second hub that accepts the real hub's tokens and viewer key. On
  that machine delete `tracker-machine.json`, `tracker-hub.json`, `tracker-hub-snapshots.json`, `tracker-hub.lock` and
  `tracker-hub-exclude.txt` in `~/.claude` (the last three may not be there), then press **⚙ Settings > Server > Restart
  server** on its page so it stops being a hub. `tracker-machine.json` also holds this machine's `hubs` and `profiles`.
  A backup made while the two machines shared one id went into one `machines/<id>/` folder, so its
  `machine-settings.json` may be the hub's: copy them from **⚙ Settings**, **Connections (never reset)** in **Profiles** and **Hubs**, first,
  and save the profiles there again afterwards (the hub comes back with the `hub --add` or Join hub that follows).
  Then run the `python tracker.py hub --add ... --token ...` command from
  the hub again (or Join hub again on the page): it creates `tracker-machine.json` with a new id. The hub has not used up the token; if you no longer have it, remove the
  machine on the hub and add it again (`hub-serve`). If the message is on the hub itself, the hub is in its own hub
  list: `python tracker.py hub --remove <its address>`.
- **Add a machine refuses the pairing code:** the message says why. For a code that is expired, already used or not
  whole, press **Make a new code** on the joining machine and paste the new one. For `Only a hub accepts a pairing
  code`, press **Create hub** on the hub first and wait for the restart.
- **`not reachable` for a hub (or Join hub's `Cannot use <hub> as a hub (not reachable)`), or `/all` does not open from another machine:** on the hub, check that hub mode is on (its
  page has the **All machines** link; if not, **Restart server**), that the firewall rule is there, and that
  `Get-NetConnectionProfile` says `Private` or `DomainAuthenticated`: on a `Public` network the rule keeps the port
  closed. From the other machine, `Test-NetConnection <hub name> -Port 47321` must say `TcpTestSucceeded : True`.
- **Page buttons say "Server was restarted":** reload the page (it normally reloads itself within 30 s).
- **No diff button:** the diff program is not installed for that row's side (Windows or WSL), it is turned off
  (`"diff": {"command": ""}`), or the folder is not a git repo. For git-pushdiff check that
  `git config --global --get alias.pushdiff` prints something, then reload after 5 minutes.
- **A red box "the repo changed while its diff was open":** on Windows the repo changed (a commit, staged or
  deleted files, new files) while the diff viewer was open. Read its lines (they may name a restore command),
  check `git status` in that repo, then press **Dismiss**.
- **diff (open) and a second click is refused:** that repo's diff viewer is still open; close its windows or
  tabs in VS Code or IntelliJ, or press **■ stop** next to it (Windows) to open no more files.
- **diff says "nothing opened" or "diff failed":** read the message; details are in `tracker.log` (`web diff:`
  lines). Check `git pushdiff --plan` works in that folder.
- **The page is blank or stuck:** read `~/.claude/tracker.log` (`python tracker.py selftest` shows the newest of
  these lines from the last 7 days). The page writes them itself, so look there before reloading again.

| The log says | What it was | What to do |
|---|---|---|
| `page: froze for 14 s so far while drawing the list (the server is fine: this was the page)` | The page's own code held the browser up | Note the step named; if it comes back, report it with this line |
| `page: answers again after 23 s` | The freeze above ended by itself | Nothing |
| `page: error TypeError at 1204:17` | The page's script failed at that line and column of the page | Press F5; report it with this line and the tracker version |
| `page: an open page stopped asking 3 minutes ago without being closed: ...` | The browser froze, crashed or was ended, or the computer slept | Close the tab or the browser and open the page again |
| `web: the list took 9 s: ...` | The server was slow to build the list (not the page) | See which part took long in that line |
| `Page server not reachable` on the page, none of the above in the log | The server is not running or not answering | See "Page not reachable, or `sessions.cmd` opens nothing" above |

  The log holds no session names, folders or addresses in these lines. A page paused at a breakpoint in the browser's
  developer tools for over 10 seconds may be noted as a freeze.

## Develop

- Tests: from the clone, `python tests/run_parallel.py` (several files at a time, much faster) or
  `python -m unittest discover -s tests` on Windows; on Linux or in WSL, from a clone there,
  `bash tests/wsl.sh`. Some tests start a local server on a free port. The result starts with `OK`, usually
  `OK (skipped=N)`: a page test needs Node.js, and some tests run only on Windows or only on Linux.
- Describe each user-visible change in CHANGELOG.md under `## Unreleased`.
- The pages (`tracker_page.html`, and `tracker_all.html` for `/all`) are read on every request; changes to the
  Python files need a server restart.
- After changing `commands/*.md` or `docs/session-rules.md`, run `python tracker.py install` (and `wsl-setup`)
  to install them.
- Design rules:
  - the hook writes one line and starts no process (on laptops with endpoint security every process launch can
    take a second, and PowerShell several);
  - the page server binds `127.0.0.1` unless hub mode is on; then only `/api/push`, `/api/moves` and the read-only `/all` are
    reachable from the network, plus `POST /api/prove` (a sender asks the hub to prove their pairing) (`/all` with its data, `/api/all`, behind the viewer key), and every other path answers a
    network request with 403 before any routing;
  - for a request from `127.0.0.1` the page server checks the Host header, and a per-run token on every POST except
    `/api/push` and `/api/moves` (which need a machine's token) and `/api/prove` (which answers only for a token the hub knows), and takes only a row's ID from the page (the server looks up the folder itself; for diff also a repo name, checked
    against the repos it finds in that folder; for a comment also its text, and for an edit or delete the comment's ID; the text is stored as text and
    never run);
  - child processes start with `CREATE_NO_WINDOW`, never detached; a notification starts one Windows
    PowerShell (`notify.ps1`, run as `-EncodedCommand`, text in environment variables only), and only when a session is blocked; `uninstall` starts one Windows
    PowerShell for a read-only lookup of the hub's firewall rule (at most 5 s); on a hub the page server starts one
    Windows PowerShell for a read-only lookup of the firewall products (Windows Security Center) the first time Hub
    setup is read by the page in a server run (at most 5 s); a `GET /api/setup` without the page token writes nothing to
    the tracker's data files and starts nothing; Make a join code looks up this machine's own addresses with
    `socket.getaddrinfo` of its name;
    **Restart server** starts one `tracker.py serve --no-browser` the same way, after the old server has closed its port;
    an update also starts git, `tracker.py install` / `wsl-setup` / `selftest`, and one helper (a copy of
    `tracker_update_helper.py` in a temp folder) that waits for the restarted server, all without a window;
  - the agent server (`tracker_mcp.py`) only reads: it opens no port, writes no tracker data, sends nothing but
    protocol messages to stdout, and answers from the rows a push would send, so there is no second rule;
  - an update ([Update](#update)) asks only `api.github.com` about the clone's own `origin` and runs git only on that
    remote, with argument lists, no shell, no prompt and no `GIT_*` variables; of the answer only a tag of the form
    `vN.N.N` is used, the checked commit is merged fast-forward only, and going back uses `git reset --keep`;
    `POST /api/update` takes one of four fixed words; the helper imports nothing from the clone, and the running server
    loads every tracker module before the files change; tests use made-up repos in temp folders, never the real GitHub;
  - the service worker caches nothing (the page holds a per-run token);
  - the diff button knows only [docs/diff-provider.md](docs/diff-provider.md); a change to what it runs or reads
    changes that page, `tracker_web.py` and the `ShowDiff` tests together;
  - apart from git and the look for a release, only `tracker_push.post` connects out, only to a hub in `"hubs"` with a token on this machine, directly (no
    proxy, no redirect, 10 s timeout); it also connects once to the address typed into Join hub (a check with a
    throwaway token, 5 s timeout, before anything is stored); the push thread starts at server start or when Join hub
    stores a token (one per server run, joined before a restart); with no tokened hub and no Join hub the page server
    starts no push thread and opens no connection; while session move is set up a second thread asks those same hubs for
    [news of a move](#how-sending-works), through the same `tracker_push.post`; `tracker_hub.py` decides every answer of a hub and never connects out; tests use a fake or test hub on
    `127.0.0.1`, never a real one, and simulate a network client by patching `Handler._client_ip`;
  - the backup (`python tracker.py backup`, the daily task, **Back up now**) runs every git command through
    `tracker_backup.git` (no window, never a prompt) and talks only to the backup clone's `origin`; the data branch
    is never forced (only this machine's `phone-view-<id>` is force-pushed); it stages only the files it wrote and
    never writes a token, a join code or `tracker-hub.json`; its tests use local bare repos in temp folders only;
  - `move-out` and `session-pull`, and the page's **Move out** and **Move in** (`POST /api/session-move-...`, this computer only, with the page token; a move in takes only a session ID the server itself lists as incoming and a profile label it has, never a path), run git in the session's own repo (fetch, and on arrival a switch and a fast-forward; no commit, no push, no clone); whatever fails, the session can be resumed in at most one place; a pack is untrusted: a fixed list of places, folders worked out here, nothing in it run; the tests use temp folders and local bare repos only;
  - the session commands pre-approve only `tracker.py status`, `mark`, `intents`, `exclude` (`list`, `open`
    for `/sessions`), plus `git status` and `git log` for the check, and reading
    `session-rules.md`; `install`, `backup` and the
    rest of tracker.py still ask.

## Release

Versions follow semantic versioning, `vMAJOR.MINOR.PATCH`:
- **major:** a change that needs action from users: a renamed or removed command, setting or file, or a new
  version of [docs/diff-provider.md](docs/diff-provider.md)'s contract;
- **minor:** a new feature, setting or page element that needs no action;
- **patch:** a fix with no new behaviour.

**`link-version`** holds one whole number. Raise it only when a tracker with the new number cannot work with one on the
old number (sends to a hub, or the packs of a session move), whatever the version number does; raise it in the change
that breaks the link, and say in CHANGELOG.md what stops working until all computers are updated. The update button
reads it from the release's tag and then says **Update all your computers together**. A release also keeps
`tracker.py serve`'s `/ping` answer: the helper of the version before waits for it.

The version lives in the git tag and in [CHANGELOG.md](CHANGELOG.md) only (no version file). To release
(needs push rights, `git config --global user.name` / `user.email`, and the [GitHub CLI](https://cli.github.com) `gh`
after `gh auth login`):
0. Start from an up-to-date `main` with nothing uncommitted (`git switch main`, `git pull`, `git status`), then run
   the tests ([Develop](#develop)) and `python tracker.py selftest`.
1. On a new branch, rename `## Unreleased` in CHANGELOG.md to `## vX.Y.Z (YYYY-MM-DD)` and commit. Keep that heading
   format: the version shown on the page is read from it when git has no release tag. Changes reach `main` through pull
   requests: open one, merge it, then `git switch main` and `git pull`. The next change after the release adds a new
   `## Unreleased` heading above it.
2. Tag and push only that tag (PowerShell):
   ```powershell
   git tag -a vX.Y.Z -m "vX.Y.Z"
   git push origin vX.Y.Z
   ```
3. Save that section's text (without its heading) to a file outside the repo, then publish it from the file
   (passing it inline with `--notes "..."` breaks in PowerShell, where `` ` `` is the escape character):
   ```powershell
   gh release create vX.Y.Z --title "vX.Y.Z" --notes-file <file>
   ```

## License

MIT, see [LICENSE](LICENSE).
