# Diff provider contract

The page's **diff** button does not contain any diff code. It runs a separate program, the *diff provider*, and
reads only what this page describes. Any program that meets this contract works; nothing else about it matters
to the tracker. The default provider is [git-pushdiff](https://github.com/singhrohit90/git-pushdiff), which meets
this contract as of its commit `bcd9eae`. The two are released separately: a change on either side that keeps
this contract needs no change on the other.

Contract version 1 (claude-tracker 1.0.0). Addition in claude-tracker 1.1.0, nothing for providers to change:
the tracker reads the Windows real run's exit 3 (section 5). Addition in claude-tracker 1.2.0, nothing for
providers to change: the page's **■ stop** may end a Windows real run's process tree (section 5).

## 1. Choosing the provider

`tracker-config.json` (in `~/.claude`, or in `CLAUDE_CONFIG_DIR` when that is set):

```json
{ "diff": { "command": "git pushdiff" } }
```

- No `"diff"` key: `git pushdiff`.
- `"command": ""`: the diff buttons are turned off.
- The command may hold only letters, digits, spaces and `_ . : / -`. Anything else (a `;`, a quote, a `\`) is
  refused and turns the buttons off, with one `web diff:` line in `tracker.log`; the reason is that the command
  is passed unquoted to Windows Terminal and to `bash -lc`. Write a Windows path with `/` and no spaces
  (`C:/tools/mydiff.exe`); such a path works for Windows rows only.
- On Windows the command runs without a shell: `git <name>` as is, any other first word must be found on PATH
  as an `.exe` or `.com` (a `.cmd`, `.bat` or `.ps1` cannot run, so it counts as not installed).
- The same command is used for Windows rows and for WSL rows. For a WSL row it runs inside WSL as the user set
  up with `tracker.py wsl-setup`, through a login shell (`bash -lc`), so it must be installed there too.

## 2. When the button shows

A row gets a diff button when both hold:

1. The row's folder is a git repo, or holds git repos one level down (one button per child repo), or is inside
   one. This is checked with the file system only (a `.git` folder or file).
2. The command is installed for that row's side, checked at most every 5 minutes:
   - `git <name>` (two words, first `git`): a git alias `<name>` in the global or system git config (the check
     runs outside any repo, so an alias set only in a repo's config or an `includeIf` file is not seen) or a
     program `git-<name>` on PATH;
   - anything else: its first word is a program on PATH (`command -v` in WSL; on Windows an `.exe` or `.com`).

If the check itself cannot run (WSL slow to start, git missing), the button stays and the check is tried again
after a minute; a click then reports the real problem.

## 3. What the tracker runs

For a click on a row whose folder is `<repo>` (the session's folder, or the child repo picked):

| Step | Windows row | WSL row |
|---|---|---|
| Plan | `<command> --plan`, working folder `<repo>`, no window, stdin empty, 30 s limit (the whole process tree is ended after it) | `wsl.exe -d <distro> -u <user> --cd <repo> -- bash -lc "<command> --plan"`, same limits |
| Real run, only when the plan said "go" | `<command>` in `<repo>`, no window, not waited on, output discarded | a new Windows Terminal tab: `wsl.exe ... --cd <repo> -- bash -lc "<command>; exec bash"` |

The tracker passes no other arguments and sets no environment variables. A WSL folder name holding `"`, a tab,
CR, LF or NUL is refused before anything runs.

## 4. What the plan run must print

The tracker reads only lines that start with `pushdiff:` on stdout (a login shell's own output before them is
ignored), the exit code, and stderr.

| Exit | Output | The page shows |
|---|---|---|
| 0 | a stdout line `pushdiff: nothing to show` (checked first; it may follow the plan line) | "nothing to show: no unpushed commits"; nothing starts |
| 0 | first `pushdiff:` stdout line, any text, for example `pushdiff: windows \| branch main \| origin/main...HEAD \| 2 file(s) \| viewer vscode` | "Opening diff: " and that line; the real run starts |
| 0 | no `pushdiff:` line | "diff failed, see tracker.log" |
| 1 | one or more stderr lines | the last non-empty stderr line |
| 1 | stderr contains `is not a git command` (git's own message for a missing alias) | "`<command>` is not installed" |
| 2 | indented stderr lines (starting with a space): hints | "nothing opened: no remote branch to compare with." and the hints joined with ` / ` |
| 127 | anything (the shell could not find a program: the provider's script or one it calls) | "a program the diff needs was not found: " and the last stderr line |
| none | the command could not be started (not found at click time) | "`<command>` is not installed" |
| other | anything | "diff failed, see tracker.log"; the log has the exit code and last line |

Other stdout or stderr lines (notes, warnings) are ignored. The plan run may fetch, but must finish within 30 s.

## 5. The real run

- Windows: the provider opens its own viewer and may block for as long as the viewer is open. The tracker does
  not wait in the request: a background thread waits for the run. stdout is discarded; stderr goes to a temp
  file (not a pipe, since a viewer that outlives the provider could keep a pipe open), deleted afterwards.
  It needs no terminal. From the click until the run ends, the repo's folder is taken: every row of that repo
  reads "diff (open)" and another click on it, from any row, is refused ("a diff of this repo is still open:
  close its viewer first").
- Windows, when the run ends:
  - exit 3 with `pushdiff: WARNING:` lines on stderr: those lines, with the indented lines under each (lists, a
    restore command), are shown in a red box at the top of the page, whatever the filters, and the button of
    every row of that repo turns red, until **Dismiss** is pressed (a red button does not start a diff; it points
    to the box). They are kept in `diff-warnings.json` in the tracker's
    folder, so a server restart keeps them, and logged in `tracker.log`;
  - exit 3 without such lines, or any other non-zero exit (for git-pushdiff: 130 interrupted, a viewer's own
    code): one `web diff:` line in `tracker.log`, nothing on the page;
  - exit 0: nothing.
  - If the page server stops while a viewer is open, that run's result is not seen.
- Windows, stopped from the page (**■ stop**): the tracker ends the provider's process tree from the process it
  started, parents first, sparing every Windows GUI program (a process with a visible window, or whose .exe is built as a GUI app) and
  its children (the viewer). Each process is ended with exit code 0x5354 only if it is still the one first seen
  (same start time).
  The provider gets no signal, so no cleanup or exit-3 check runs; an exit of 0x5354 is logged as stopped and
  no warning is kept (a run that exits on its own just before keeps its result). A process whose start time
  cannot be read, or that cannot be ended, is reported on the page and in `tracker.log`. A git command ended
  mid-write can leave a `*.lock` file in the repo's git folder: the page names any written since the run
  started, for the user to delete once no git command runs there. The tree is followed by parent process id,
  so a process whose parent has already exited (common with Git Bash's `sh`) is not reached; a provider whose
  per-file loop runs in such a process would keep going. A planned improvement is to start the run in a
  Windows job object, which holds every process it starts. A provider that later offers its own clean stop (for git-pushdiff, a planned
  `git pushdiff --stop`) can replace this as a contract change (section 6).
- WSL: it runs in an interactive Windows Terminal tab and may use a pager; the tab stays open afterwards
  (`exit` closes it). The tracker does not watch it (git-pushdiff's WSL runs only page a diff and cannot change
  the repo, so they never exit 3).
- A provider that never exits 3 needs nothing of this section.

## 6. Changing the contract

- A provider change that keeps sections 2 to 5 needs nothing here.
- A change to anything above (a new exit code the page should explain, a new install form, a new output line
  the page should read) is agreed first: the provider's owner describes it, the tracker changes `tracker_web.py`
  (`diff_command`, `_presence`, `_plan_says`, `show_diff`), its tests (`tests/test_web.py`, class `ShowDiff`) and
  this page in one change, and this page's contract version goes up.
