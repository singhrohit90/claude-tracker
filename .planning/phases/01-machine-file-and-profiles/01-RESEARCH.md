# Phase 1: Machine file and profiles - Research

**Researched:** 2026-12-12
**Domain:** brownfield Python stdlib tracker (tracker.py / tracker_web.py / tracker_page.html): multi-folder data sources, machine identity file, page filters
**Confidence:** HIGH for the code map (every function and line read this session); MEDIUM for the design recommendations; LOW where marked `[ASSUMED]`

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

#### Compatibility (COMP-01)
- D-01: With no `"profiles"` in `tracker-config.json` and no machine file, `collect()`, `/api/sessions` and the page
  give the same rows and fields as `main` @ `8a54348` (new fields `machine`/`profile` may be added only if the
  existing suite passes unchanged); the existing suite (`python -m unittest discover -s tests`) passes unchanged on
  Windows and WSL.

#### Machine identity (MACH-01, MACH-02)
- D-02: On first run the tracker creates `tracker-machine.json` in the user's default Claude folder
  (`os.path.expanduser("~")/.claude`, NOT `CLAUDE_CONFIG_DIR`; `TRACKER_HOME` in tests) with `id` (random, e.g.
  `uuid4().hex`), `label` (default: the computer name) and `timezone` (IANA name, default from the system, settable
  once). It is never overwritten once present.
- D-03: `backup` never copies `tracker-machine.json`.
- D-04: `tracker.py machine [--label L] [--timezone Z]` shows and sets label and time zone; the id never changes.

#### Profiles (PROF-01 .. PROF-06)
- D-05: `tracker-config.json` (in the default folder) may hold
  `"profiles": [{"dir": "~/.claude", "label": "personal"}, {"dir": "~/.claude-work", "label": "work"}]`. Missing or
  empty = one profile, the default folder, label "" (today's behaviour).
- D-06: Invalid profile entries are reported by `selftest` and skipped; they never crash the page.
- D-07: `collect()` reads every Windows profile folder as a source like the default one today: events, intents,
  `sessions/*.json` (never `*.key`), `projects/` transcripts, costs, artifacts. WSL stays one source as today (one
  WSL profile).
- D-08: Every row carries `machine` (machine label), `profile` (profile label, "" with one profile) and keeps
  `host` ("" Windows / "wsl"). Session IDs from different profiles never merge.
- D-09: Writes for a row go to that row's own profile folder (dismiss / park intents written by the page; `mark`
  from a session already writes to its own `CLAUDE_CONFIG_DIR`). Comments and pins keep working.
- D-10: `tracker.py install` installs the hook and session commands into every configured profile folder;
  `install --profile <label>` for one; `uninstall` removes them from each; `selftest` checks each.
- D-11: PROF-06 is an owner check after merge (a real work-profile session: the hook fires under that profile's
  organisation-managed settings and the session appears on the page). Plans only prepare the steps for it, as a
  doc note; it is NOT a `checkpoint:human-action` in any plan.

#### Page (PAGE-01 .. PAGE-03)
- D-12: Sidebar sections **Machines** and **Profiles**, built with the existing `chips()` tick-box filter like Where
  and Project; each hidden while there is only one machine / one profile.
- D-13: The list's **Where** column becomes **Machine · profile**: the WIN / WSL tag with the profile label under
  it; with one machine and one profile it renders exactly as Where does today.
- D-14: Every visible cell stays inside `.list` at every width from 500 to 1700 px, both sides of each breakpoint
  (1464/1465, 1252/1253, 1235/1236, 990/991). The Chrome measurement is done by the lead after the wave; plans give
  a node/unit check of the CSS rules only.

#### Constraints
- D-15: Python standard library only. Tests: `python -m unittest discover -s tests` (`tests/test_tracker.py`,
  `tests/test_web.py`).
- D-16: Tests use temp folders via `TRACKER_HOME` and never read or write the real `~/.claude` or `~/.claude-work`.
- D-17: Public repo: no company name, work e-mail, server name or real session name in code, tests, plans or
  commits; use made-up labels ("personal", "work", "office laptop").
- D-18: The owner's live hooks run `tracker.py` from the main clone; all work happens in the worktree
  `.claude/worktrees/v2-flow` (branch `flow/v2-profiles`); nothing merges into `main` before v2.0.0.

### Claude's Discretion
- Internal structure of profile config parsing and source iteration in `tracker.py`.
- How the machine label default is obtained (e.g. `platform.node()` / `COMPUTERNAME`) and how the system IANA time
  zone is detected (fallback value when it cannot be detected).
- Exact CSS for the two-line Machine · profile cell, as long as D-13 and D-14 hold.
- Shape of the selftest output lines for profile checks.

### Deferred Ideas (OUT OF SCOPE)
- Greyed rows from other machines, sender's time, hub status footer: phases 2-3 and 5.
- Open unknown 1 (hooks firing under organisation-managed settings in the work profile): verified by the owner
  after merge (PROF-06).
- Open unknown 2 (office laptop Claude Code version): not checked in this phase.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| COMP-01 | No v2 settings = same rows/fields as `main` @ `8a54348`; existing suite passes unchanged | "Frozen strings and signatures" list; single-source code path; do not edit `tests/test_tracker.py` / `tests/test_web.py`; golden `list --json` diff against `git show 8a54348:tracker.py` |
| MACH-01 | `tracker-machine.json` created once in the default folder, never overwritten, never backed up | New resolver `default_home()`; create only in `_serve`, `install`, `machine`; `O_EXCL` create; `BACKUP_FILES` is an explicit list (already excludes it) |
| MACH-02 | `tracker.py machine [--label L] [--timezone Z]` | New `cmd_machine` + `main()` dispatch; stdlib `zoneinfo` cannot validate on Windows under `-I -S` (verified) -> shape check |
| PROF-01 | `"profiles"` list in `tracker-config.json`; missing/empty = today; invalid entries reported + skipped | `profiles()` parser returning `(sources, problems)`; selftest prints problems before the config block |
| PROF-02 | `collect()` reads every Windows profile folder; WSL stays one source | Per-source pipeline in `collect()`; `live_sessions()` called once with all dirs; `transcript_of`/`_ask_transcript` search all profile `projects/` |
| PROF-03 | Rows carry `machine`, `profile`, keep `host`; IDs from different profiles never merge | `fold()` per profile source; row fields contract below |
| PROF-04 | Writes go to the row's own profile folder; comments and pins keep working | Row field `source_dir`; `tracker_web.dismiss` and `tracker.cmd_dismiss` write `<source_dir>/session-intent.jsonl`; comments stay global (keyed by session id) |
| PROF-05 | `install` / `install --profile` / `uninstall` / `selftest` per profile | `cmd_install` loop over profile dirs reusing `add_hooks` + `install_commands`; new `cmd_uninstall`; selftest loop |
| PROF-06 | Owner check with a real work-profile session after merge | Doc note only (README "Profiles" section, steps listed in this file) |
| PAGE-01 | Sidebar Machines / Profiles via `chips()`, hidden with one | Existing rule `#side .sec:has(>.counts:empty){display:none}` hides an empty section for free |
| PAGE-02 | Where column becomes Machine · profile; one profile = exactly today | Second line only when more than one profile/machine; header text swapped at runtime (the literal `["env","Where"]` is pinned by a test) |
| PAGE-03 | No visible cell outside `.list` 500-1700 px | Width identity reproduced exactly for 1465 and 1253 (below); keep the Where track at 112 px; Python CSS-budget unit test |
</phase_requirements>

## Project Constraints (from CLAUDE.md)

- `CLAUDE.md` imports `LEARN.md` and says: release rules are in README "Release" (tag + CHANGELOG.md, no version file). A
  CHANGELOG "Unreleased" entry is the expected place for this change. [VERIFIED: CLAUDE.md]
- LEARN.md lessons that are directives for this phase [VERIFIED: LEARN.md]:
  - 2026-12-06 "selftest exited 0 ...": keep the overall result in a name no single check touches; test that a FAIL
    survives a later OK. (Applies to new per-profile selftest checks.)
  - 2026-12-06 "temp folder test ran in my WSL home": a guard must test the thing it protects; check where a test
    wrote. (Applies to every test that touches `~` expansion.)
  - 2026-12-10 "12 WSL test failures": no Windows-only `creationflags` on Linux, no Windows path separators in Linux
    paths; run the suite in WSL after each feature.
  - 2026-12-10 "A restart handed over one field of a state that has five": list every field a reader uses before
    changing a shared state (applies to `_alias`, `_last_good_by`, `_found`, `_ask_files`).
  - 2026-12-12 "A width check passed while 170 px ... was cut off": measure the invariant (every visible cell inside
    `.list`) across the whole range, both sides of every breakpoint.
  - 2026-12-05 "Reviews found what the design never asked": list the promises a feature touches (WSL box, "no
    Falcon", tracked WSL user) before coding.
- Global user rules relevant to plans: Python stdlib only; Windows default; commit messages via a file; no push unless
  asked (the `/flow` run pushes its own branch).

## Summary

The tracker resolves "its folder" in exactly three ways today, and the phase adds a fourth. `home()` (`tracker.py:65-68`)
is `TRACKER_HOME` or `CLAUDE_CONFIG_DIR` or `~/.claude`; every data read and write goes through `path(name)` on top of
it. `claude_dir()` (`:75-78`) ignores `TRACKER_HOME` and is used only by `install` and `selftest`. WSL is a second
folder reached through `wsl_config()["home"]` and is folded **together** with the Windows events in one `fold()` call.
Both resolvers are pinned by existing tests, so the new "default folder" for the machine file and the profile list
must be a new function (`default_home()`: `TRACKER_HOME`, else `expanduser("~")/.claude`), not a change to `home()`.

The real work is in `collect()` (`tracker.py:1713-1776`) plus the **live path** that does not go through `collect()`:
`live_sessions()` (`:1168`), `live_status()` (`:1236`), `needs_you()` (`:1250`), `_ask_transcript()` (`:1413`) and
`transcript_of()` (`:1529`) all read only `path("sessions")` / `path("projects")`. If only `collect()` learns about
profiles, work-profile rows appear but get no live State, no "asks you" and no notifications. Two module globals
(`_alias`, `_last_good_by`) are replaced wholesale on every `merge_live()` / `live_sessions()` call, so calling them
once per profile silently breaks /clear aliases and the half-written-file fallback.

No existing test asserts the exact key set of a row or of a `/api/sessions` item, so adding `machine`, `profile` and
an internal `source_dir` to rows is compatible with COMP-01. What *is* frozen: about 100 `assertIn(..., page)`
substrings in `tests/test_web.py` (three of them constrain this phase directly), the exact key sets of
`live_status()` and `last_backup()`, the signatures of `fold/merge_live/live_sessions/needs_you/live_status/
session_costs/transcript_of`, and the selftest output order (a later line containing the word "settings" breaks a test).

**Primary recommendation:** build a per-source pipeline in `collect()` whose single-source case (no `"profiles"`) is
byte-for-byte today's code path (one source = `home()` with WSL folded in), call `live_sessions()` once with every
profile's `sessions/` folder and partition the result, carry `source_dir` on each row for writes, create the machine
file only from `serve` / `install` / `machine`, and give every plan its own new test file so no two plans touch the
same file in a wave and the two existing test files stay untouched.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Profile list parsing + validation | `tracker.py` (data layer) | `selftest` output | Read by `collect`, `install`, `uninstall`, `selftest`; must never raise |
| Machine file create/read/edit | `tracker.py` | `tracker_web._serve` triggers create | One writer function; callers decide *when* |
| Reading each profile's events/intents/sessions/projects/costs | `tracker.py collect()` + live path | — | Same reader for CLI `list`, page, notifier, backup phone view |
| Row fields `machine` / `profile` / `source_dir` | `tracker.py collect()` | `tracker_web.snapshot()` copies the public two | Page never sees paths |
| Dismiss write target | `tracker_web.dismiss`, `tracker.cmd_dismiss` | — | Server looks up the row; page sends only id (+ profile) |
| Install / uninstall / selftest per profile | `tracker.py` | — | Windows only, like `install` today |
| Machines / Profiles filters, Machine · profile cell | `tracker_page.html` (browser) | — | Pure client rendering from snapshot JSON |
| Owner check of a real work session (PROF-06) | README doc note | owner after merge | D-11 |

## Standard Stack

### Core
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| Python | 3.10.11 on this machine; floor 3.8 (`cmd_selftest` checks `sys.version_info >= (3, 8)`, `tracker.py:1957`) | everything | D-15, existing code |
| `json`, `os`, `glob`, `re`, `shutil`, `datetime` | stdlib | config, data files, folder reads | already imported at `tracker.py:44-56` |
| `uuid` | stdlib (new import) | `uuid4().hex` machine id | D-02 |
| `platform` | stdlib (new import) | `platform.node()` for the default label | discretion area |
| `winreg` | stdlib, **Windows only** | `TimeZoneKeyName` for the default zone | import inside the function, guarded (`ImportError`/`OSError`): the suite also runs on Linux |
| `zoneinfo` | stdlib 3.9+, **no data on Windows without `tzdata`** | optional membership check only | import inside the function, guarded: absent on 3.8, empty under `-I -S` |
| `unittest`, `unittest.mock`, `tempfile` | stdlib | tests | existing suite |

### Supporting
| Tool | Version | Purpose | When to Use |
|------|---------|---------|-------------|
| node | v24.20.0 here | `node --check` of the page scripts (existing test, skips without node) | plan B per-commit check |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| shape check + CLDR table for zones | `tzdata` from PyPI | breaks D-15 (stdlib only) |
| per-profile `fold()` | one `fold()` with a `(profile, sid)` key | `fold`, `link_clear`, `merge_live`, `inherited_mark` all index `s[sid]`; the key change touches every one of them and their tests |

**Installation:** none (no packages).

## Code Map (where everything lives today)

All line numbers are from the worktree at `b948058` (= `8a54348` + planning docs). `tracker.py`, `tracker_web.py` and
every page/test range quoted below were opened with the Read tool this session; a few cross-references to other test
lines (named in the "Tests and isolation" list) were located by grep only.

### Folder resolution (`tracker.py`)

`tracker.py:65-78` [VERIFIED: tracker.py:65-78]:
```python
def home():
    """... TRACKER_HOME (tests), else Claude Code's own folder (CLAUDE_CONFIG_DIR or ~/.claude)."""
    return os.environ.get("TRACKER_HOME") or claude_dir()

def path(name):
    return os.path.join(home(), name)

def claude_dir():
    """Claude Code's own folder (settings.json, commands/): CLAUDE_CONFIG_DIR, else ~/.claude. Unlike home(),
    TRACKER_HOME does not move it."""
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
```
Pinned by `tests/test_tracker.py:899-906` (`ClaudeConfigDir`: `home()`, `path("sessions")`, `backup_dir()` follow
`CLAUDE_CONFIG_DIR` when `TRACKER_HOME` is unset) and `:977-984` (`test_tracker_home_does_not_move_the_install`).
**Do not change either function.** Add:
```python
def default_home():
    """The user's default Claude folder for the machine file and the profile list: TRACKER_HOME (tests), else
    ~/.claude. Never CLAUDE_CONFIG_DIR (a work-profile session must not get its own machine file)."""
    return os.environ.get("TRACKER_HOME") or os.path.join(os.path.expanduser("~"), ".claude")
```

Consumers of `path()` that matter here: hook writes `path("session-events.jsonl")` (`:243`); `cmd_mark` writes
`path("session-intent.jsonl")` (`:841`); `cmd_dismiss` writes `path("session-intent.jsonl")` (`:1919`);
`read_config()` reads `path("tracker-config.json")` (`:166-173`); `wsl_config()` reads `path("tracker-wsl.json")`
(`:297-309`); `find_transcript()` globs `path("projects")` (`:652-654`); `legacy_rows()`, comments, `tracker.log`.
Because the hook and `mark` use `path()`, a session started with `CLAUDE_CONFIG_DIR=~/.claude-work` already writes its
events and intents into `~/.claude-work` - the per-profile data the phase needs to read exists without any hook change
(T1 in requirements section 10 confirms `sessions/` and `projects/` land there too).

### Config (`tracker-config.json`)

- `read_config(file=None)` `tracker.py:166-173`: returns `{}` on missing/unreadable/non-dict. Called fresh on every use
  (no cache): `ignore_patterns()` `:198-200`, `_mark_asks` `:1448`, `cmd_asks` `:1477`, `tracker_web.notify_on`
  `:1288-1292`, `notify_after` `:1295-1299`, `_notify_once` `:1661`. So "reload" = next call; no reload mechanism to add.
- `tracker_web.areas()` `:112-139` re-reads the file itself on every `/api/sessions` (logs a bad file once).
- `cmd_selftest` `:1996-2023` validates the file.

### `collect()` `tracker.py:1713-1776` (the core change)

Flow today [VERIFIED: tracker.py:1713-1776]: read `path("session-events.jsonl")` and `path("session-intent.jsonl")`;
if `wsl_config()`: read the WSL pair, set `e["host"] = "wsl"` and map `transcript` through `wsl_path`, **append to the
same lists**; set global `_wsl_projects`; `s = fold(events, intents)`; `merge_live(s, live_sessions(wsl=cfg))`; legacy
rows fill missing `cwd`; compute `owner` (ids left by /clear), `want` per host, `costs = {"": session_costs(path(COST_DIR), ...), "wsl": ...}`;
build rows (skip hidden/ignored/headless unless `show_all`), set `r["owned"]`, `r["cost"]`, `r["wsl"]` for WSL rows,
`r["handoff"]`; filter legacy against `marked`. Returns `(rows, legacy, bad_count)`.

Session-id-keyed state that must not merge across profiles:
- `fold()` `:1030-1094` builds `s = {sid: rec}`; `link_clear()` `:1097-1110` links /clear pairs by `pid` and `host`.
- `merge_live()` `:1206-1233` looks up `s.get(sid)` and **replaces** the global `_alias` at the end (`_alias = alias`).
- `live_sessions()` `:1168-1203` returns `{sid: entry}` and **replaces** `_last_good` / `_last_good_by[bool(wsl)]`
  with only the files read in this call.
- `_found` `:1524` (sid -> transcript), `_ask_files` (`(host, sid)` -> transcript), `_titles`, `_artifacts` (by file).
- `owner` / `want` / `costs` inside `collect()`.
- `tracker_web.snapshot()` `by_id = {r["id"]: r for r in rows}` (`tracker_web.py:63`); `dismiss` `:146`, `comment`
  `:247`, `row_of` `:306-309` find a row by id only.
- Page: `key(i)` = `i.kind+":"+(i.id||i.name)` (`tracker_page.html:462`), pins, hidden, `live[id]`.
- `/api/status` `sessions` dict keyed by sid (`tracker.py:1244`).

### Live path (separate from `collect()`)

- `live_sessions(alive=claude_alive, wsl=None)` `:1168-1203`: globs `path("sessions")/*.json` (only `*.json`, so `.key`
  files are never opened - already PROF-02 compliant), plus WSL. Entries: `id, pid, started, name, cwd, status,
  derived, entrypoint, waiting_for, since, host`.
- `live_status(alive, wsl=True)` `:1236-1247` - the page polls it every 2 s; returns exactly
  `{"available", "unknown", "sessions": {sid: {"status","waitingFor","asks","since"}}}` - **key sets asserted** by
  `tests/test_tracker.py:1410-1412`.
- `needs_you(alive, wsl=None)` `:1250-1269` - the notifier (`tracker_web._notify_once` `:1669`).
- `_ask_transcript(sid, host, wsl)` `:1413-1421`: `base = wsl["home"]/projects if host else path("projects")`.
- `transcript_of(sid, known)` `:1529-1542`: searches `[path("projects")] + _wsl_projects`.

### Writes the page makes

Only two code paths write intents [VERIFIED: tracker_web.py:142-151, tracker.py:1917-1921]:
```python
# tracker_web.py:149
t.append_json(t.path("session-intent.jsonl"), {"at": t.stamp(), "session_id": r["id"], "intent": "done",
                                               "name": r["name"], "cwd": r["cwd"], "by": "dismiss"})
# tracker.py:1919
append_json(path("session-intent.jsonl"), {"at": stamp(), "session_id": r["id"], "intent": "done",
                                           "name": r["name"], "cwd": r["cwd"], "by": "dismiss"})
```
There is **no park endpoint** on the page; "park" intents come only from `cmd_mark` inside a session (already
profile-correct via `CLAUDE_CONFIG_DIR`). Note: a dismissed **WSL** row's intent is written to the **Windows** file
today, and works only because WSL and Windows events are folded together. Keep that for WSL rows.

Comments: `tracker-comments.json` in `path()` keyed by session id (`tracker_web.py:179-299`). Pins/hidden: browser
`localStorage` keyed by `key(i)`. Neither needs a profile change (D-09 "keep working").

### Install / selftest / backup / main

- `cmd_install(args)` `tracker.py:441-474`: refuses any argument (`if args: ... return 2`), refuses off Windows, refuses
  a clone path with a space; target `cd = claude_dir()`; `add_hooks(<cd>/settings.json, f"{q(py)} -I -S {repo}/tracker.py hook")`;
  `os.makedirs(<cd>/session-cost)`; `install_commands(cd, f"python {repo}/tracker.py", <cd>/tracker/session-rules.md, RESUME_WIN, COMMANDS)`.
- `add_hooks(settings, cmd)` `:402-438`: ours = hook commands ending with `"tracker.py hook"`; dated `.bak-` before change.
- `install_commands()` `:393-399` -> `write_owned()` `:375-390` (writes only changed files; a file without `MARK` gets a `.bak-<time>`).
- `MARK = "<!-- written by claude-tracker (tracker.py install / wsl-setup); edit the template in its repo -->"` `:344`.
- `COMMANDS = ("park.md", "close.md", "done.md", "can-close.md", "handoff.md", "sessions.md")` `:335`.
- **There is no `uninstall` command** (README "Uninstall" is manual steps) and **no `machine` command**:
  `main()` `:2331-2391` dispatches `hook, list, --all, --json, dismiss, lineage, selftest, backup, wsl-setup, install,
  areas, status, mark, intents, exclude, asks, open-app, open, serve`.
- `cmd_selftest()` `:1949-2026`: python version, data folder exists/writable, hooks in `claude_dir()/settings.json`
  pointing at this clone, session commands in `claude_dir()/commands`, env vars, event/intent counts, the config file
  block (`:1996-2023`), last hook error. Overall flag `ok` via `check()`.
- Backup: `BACKUP_FILES = ("session-events.jsonl", "session-intent.jsonl", "tracker-legacy.json", "tracker-comments.json")`
  `:2214`; `run_backup()` `:2227-2280` copies only those (plus WSL pair into `wsl/`, plus phone view). An explicit
  allow-list: `tracker-machine.json` is excluded without any code change; add a test that proves it.

### Page server (`tracker_web.py`)

- `snapshot(show_all, wsl)` `:61-106`: builds each item from explicit keys (`kind, id, name, cwd, state, start, end,
  marked, end_reason, mark, next, pending, handoff, resume, artifacts, headless, host, cost, prev, comments, repos,
  diff`); top-level `generated, run, groups, legacy, batch, bad_lines, last_error, backup, wsl, areas, diff_warnings`.
  New row fields do **not** reach the page unless added here.
- `Handler.do_GET` `:1190-1211` (`/api/sessions`, `/api/status`, `/ping`), `do_POST` `:1213-1266` (token check;
  `actions = {"/api/dismiss": dismiss, "/api/open": open_folder, "/api/diff": show_diff, "/api/diff-dismiss": ..., "/api/diff-stop": ..., "/api/comment": comment}`).
- `_serve(args)` `:1864-1905`: `already_running()` check, bind, `sweep_temp()`, notifier thread, `load_sent()`.
- `notifier()` `:1694-1709` calls `t.collect(...)` every `ALIAS_EVERY = 30` s just to refresh `_alias`.

### Page (`tracker_page.html`)

- Grid [VERIFIED: tracker_page.html:60]: `.line{display:grid;grid-template-columns:16px 14px minmax(160px,1.2fr) 112px 130px minmax(160px,2fr) 170px 44px 80px 64px 80px;`
  followed by `gap:10px;align-items:center;padding:8px 12px;` (`:61`). Column order (from `colHead`, `:705`):
  caret, dot, `namec` Session, `env` Where, `sig` State, `dirc` Project, `when`, `cmt`, `pend` Tasks, `cost`, `art`.
- Where cell CSS [VERIFIED: tracker_page.html:75]: `.env{padding-left:44px;display:flex;align-items:center;gap:5px;font-size:12px;color:var(--muted);white-space:nowrap}.logo{display:inline-flex}.env.wsl{color:var(--accent);font-weight:600}`
- Where cell build, inside `row(i)` `:588-595`: `const ev=el("span","env "+env(i));{const g=el("span","logo");g.innerHTML=env(i)==="wsl"?UBUNTU:WINLOGO;ev.append(g)}ev.append(env(i)==="wsl"?"WSL":"Windows");l.append(ev);`
- Breakpoints [VERIFIED: tracker_page.html:130-134]:
  - `@media (min-width:1253px) and (max-width:1464px){.line{grid-template-columns:16px 14px minmax(160px,1.2fr) 130px minmax(160px,2fr) 170px 44px 64px 80px}.line>.env,.line>.pend{display:none}}`
  - `@media (max-width:1252px){.line{grid-template-columns:16px 14px minmax(140px,1fr) 118px 120px 150px 40px 75px 60px 75px}.dirc{display:none}}`
  - `@media (max-width:1235px){#shell{display:block}#side{position:static;...}}`
  - `@media (max-width:990px){.line{grid-template-columns:16px 14px 1fr 110px 110px}.dirc,.pend,.cost,.art,.env,.cmt{display:none}}`
- Sidebar [VERIFIED: tracker_page.html:139-142]: sections `Views` (`#waits #pins #hids`), `State` (`#counts`), `Where`
  (`#envs`), `Project` (`#areas`). Rule `#side .sec:has(>.counts:empty){display:none}` (`:25`) hides a section whose
  `.counts` box is empty - this is how Where disappears without WSL, and how Machines/Profiles should disappear.
- Filters [VERIFIED: tracker_page.html:201-202, 216, 641]: `const ENVS=[["win","Windows"],["wsl","WSL"]];`,
  `function env(i){return i.host==="wsl"?"wsl":"win"}`, `const only=new Set(), onlyArea=new Set(), onlyEnv=new Set();  // empty = All`,
  `function inArea(i){return(!onlyEnv.size||onlyEnv.has(env(i)))&&(!onlyArea.size||onlyArea.has(area(i)))}`.
- `chips(box,sel,opts)` [VERIFIED: tracker_page.html:646-652]: `opts: [key,label,count(,env,off)]`; the chip with key
  `""` is **All** (`const on=k?sel.has(k):!sel.size`). A profile label of `""` therefore cannot be used as a chip key.
- `render()` `:665-702` calls `chips($("#envs"),onlyEnv,...)` only when WSL is present, else
  `onlyEnv.clear();$("#envs").replaceChildren()` - the exact pattern to copy for Machines/Profiles.
- Page state across a server restart: `savePageState()` / `restoreState()` `:184-191` persist `only, onlyArea,
  onlyEnv, ...` in `sessionStorage`. New filter sets must be added there too (LEARN 2026-12-09).
- `rowBody(i)` `:340` and the row's dismiss call `:634` send `{kind:"session",id:i.id}` (+ `wsl`).

### Tests and isolation

- `tests/test_tracker.py` (1724 lines) and `tests/test_web.py` (2479 lines); baseline run in
  `.planning/runs/20261212-1709-v2-profiles/baseline-gate.txt`: `Ran 305 tests in 202.067s` / `OK (skipped=1)`.
- Isolation pattern: `unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": tmp})` in `setUp`; install tests also
  set `CLAUDE_CONFIG_DIR` to the temp folder (`test_tracker.py:926`); the page server is a real subprocess
  `tracker.py serve --no-browser` with `env=dict(os.environ, TRACKER_HOME=d, TRACKER_PORT=str(free_port()))`
  (`test_web.py:52-53`). Every test path into `collect()`, `snapshot()` and `_serve()` runs under a patched
  `TRACKER_HOME` (checked: `test_tracker.py:678,693,709,750`; `test_web.py:53,782-1371,1591,1646,2263-2286`).
- WSL is faked with a temp "distro root" (`tracker-wsl.json` with `"root"`), `TRACKER_WSL_ROOT` for `wsl-setup`.
- `import tracker` via `sys.path.insert(0, ROOT)`; `tracker.PHONE_IMAGE = False` at module import of `test_tracker.py`.

## Frozen strings and signatures (COMP-01 guard list)

Plans may add code around these but must not change them. Each is asserted by the existing suite.

| What | Where asserted | Consequence for this phase |
|------|----------------|---------------------------|
| `'["namec","Session"],["env","Where"],["sig","State"],["dirc","Project"],["when","Last active"]'` | `test_web.py:515` | Keep the `colHead` array literal; swap the header text to "Machine · profile" at runtime only when more than one profile/machine |
| `".line>.env,.line>.pend{display:none}}"` and `"@media (min-width:1253px) and (max-width:1464px){.line{"` | `test_web.py:446-447` | At 1253-1464 px (most laptops) the Where/Machine · profile column is hidden; the sidebar filter is the only profile signal there (open question 3) |
| `"@media (max-width:990px){.line{grid-template-columns:16px 14px 1fr 110px 110px}"`, `"@media (max-width:1252px){.line{"`, `"@media (max-width:1235px){#shell{display:block}"` | `test_web.py:444-449` | Do not edit these rules' text; do not add a column |
| `'.dirc,.pend,.cost,.art,.env,.cmt{display:none}'` | `test_web.py:479` | Same |
| `"#side .sec:has(>.counts:empty){display:none}"`, sidebar order `waits < counts < areas`, `#side{flex:none;width:244px;...` | `test_web.py:437-443` | New sections go between Where and Project (or after Project); keep the order of the existing three |
| exactly 2 `<script>` blocks, both pass `node --check` | `test_web.py:263-273` | Put new JS in the main script, no third block |
| `set(live_status())=={"available","unknown","sessions"}`, per session `{"status","waitingFor","asks","since"}` | `test_tracker.py:1410-1412` | Do not add `profile` to `/api/status` |
| `last_backup()` exact dicts | `test_tracker.py:652-656` | Do not add keys to `last_backup()` |
| selftest: `out.split("settings")[-1]` must contain `"tracker-config.json"` for bad config | `test_tracker.py:290-294` | **No selftest line printed after the config block may contain the substring "settings"** (e.g. "settings.json"); print machine/profile lines before it |
| `live_sessions(alive)` positional, `merge_live(s, live)`, `fold(events, intents, alive=, now=, titles=)`, `session_costs(folder, ids)`, `transcript_of(sid, known)`, `needs_you(wsl=)`, `live_status(wsl=)` | `test_tracker.py:1420,1472-1497,43,676`; `test_web.py` mocks `needs_you` | Only add **keyword** parameters with defaults that reproduce today |
| `home()`, `path()`, `backup_dir()` follow `CLAUDE_CONFIG_DIR`; install not moved by `TRACKER_HOME` | `test_tracker.py:899-906,977-984` | New resolver, do not edit these |
| Install writes exactly one hook per event, `.bak-` handling, refuses space path, never overwrites unreadable settings | `test_tracker.py:939-1014` | Reuse `add_hooks`/`install_commands` per profile unchanged |

**Rule:** do not edit `tests/test_tracker.py` or `tests/test_web.py` in this phase; COMP-01 says the existing suite
passes *unchanged*. All new tests go in new files.

## Architecture Patterns

### System Architecture Diagram

```
 Claude Code session (any profile)                       tracker.py (CLI, the page server, the notifier)
 CLAUDE_CONFIG_DIR = <profile dir> or unset
   |  SessionStart/End hook  -> tracker.py hook  --->  <profile dir>/session-events.jsonl
   |  /park, /close          -> tracker.py mark  --->  <profile dir>/session-intent.jsonl
   |  Claude Code itself     ------------------->  <profile dir>/sessions/<pid>.json, projects/*/<id>.jsonl,
   |  status line            ------------------->  <profile dir>/session-cost/<id>.json
                                                              |
 default_home()/tracker-config.json "profiles" --> profiles() --> sources [{dir, label, home}]
 default_home()/tracker-machine.json -----------> machine_label()            |
                                                              v
                         live_sessions(dirs=all sources)  (ONE call)  --> entries tagged with "dir"
                                                              |
            for each source: read events+intents (+ WSL when home source) -> fold() -> merge_live(its entries)
                             -> owner/want/costs -> rows (+ machine, profile, source_dir)
                                                              |
                    +-----------------------------+-----------+------------------+
                    v                             v                              v
           tracker.py list / dismiss     tracker_web.snapshot()            needs_you()/live_status()
           (cmd_dismiss writes           -> /api/sessions (+machine,       -> notifier, /api/status
            <source_dir>/session-        profile, top-level profiles)        (key sets unchanged)
            intent.jsonl)                        |
                                                 v
                                   tracker_page.html: Machines/Profiles chips(),
                                   Where cell + profile line; POST /api/dismiss {id, profile}
                                                 |
                                                 v
                                   tracker_web.dismiss -> <row source_dir>/session-intent.jsonl

 Machine file is created only by: tracker.py machine | tracker.py install | tracker_web._serve (after bind)
```

### Data contract (fix this verbatim; plans in different waves code against it)

**Profile source** (internal, `tracker.py`):
```python
{"dir": "<absolute folder>", "label": "work", "home": True|False}   # home: this source's dir == home()
```
- No `"profiles"` (missing, not a list, empty, or every entry invalid): `[{"dir": home(), "label": "", "home": True}]`
  (exactly today, including `CLAUDE_CONFIG_DIR` behaviour).
- With profiles: one source per valid entry, `dir = os.path.abspath(os.path.expanduser(entry["dir"]))`,
  `home = norm(dir) == norm(default_home())` (`norm()` exists, `tracker.py:1680-1681`). Anchor on `default_home()`,
  **not** `home()`: `home()` follows `CLAUDE_CONFIG_DIR`, so `/sessions text` run inside a work session (`tracker.py list`
  with `CLAUDE_CONFIG_DIR=~/.claude-work`) would otherwise make the work folder the home source and drop WSL rows.
  The `home` source is the one WSL is folded with. See open question 4 for the other shared files.

**Row fields added by `collect()`** (every row, every source):
| Field | Value | Public (snapshot) |
|-------|-------|-------------------|
| `machine` | machine label (file's `label`, else the computed default; never creates the file) | yes |
| `profile` | source label; `""` with one profile; WSL rows: `""` (open question 2) | yes |
| `source_dir` | folder whose `session-intent.jsonl` receives writes for this row: the source `dir` for Windows rows; for WSL rows the `dir` of the source WSL is folded with (= `home()` with no profiles, today's behaviour) | **no** - never sent to the page |

**Snapshot additions** (`tracker_web.snapshot`): each session item gets `"machine"` and `"profile"`; top level gets
`"machine": "<label>"` and `"profiles": ["personal", "work"]` (labels of valid configured profiles; `[]` with none).
Legacy items get no new keys (the page treats missing as `""` / `data.machine`).

**POST bodies**: the page adds `profile:i.profile` to session bodies in `rowBody(i)` and the dismiss call; the server
matches `r["id"] == body["id"] and (body.get("profile") is None or r.get("profile") == body["profile"])`, so an
old page (no `profile`) still works.

### `tracker.py` core (plan A)

```python
def profiles(cfg=None):
    """(sources, problems). problems: human-readable strings for selftest; never raises."""
    raw = (read_config(os.path.join(default_home(), "tracker-config.json")) if cfg is None else cfg).get("profiles")
    if not raw:                       # missing, None, []: today's single folder
        return [{"dir": home(), "label": "", "home": True}], []
    if not isinstance(raw, list):
        return [{"dir": home(), "label": "", "home": True}], ['"profiles" must be a list; ignored']
    out, problems, seen_dirs, seen_labels = [], [], set(), set()
    for n, p in enumerate(raw, 1):
        # reject: not a dict, "dir"/"label" not non-empty str, label > LABEL_MAX chars or control chars,
        # duplicate label (case-insensitive) or duplicate dir (norm); report each as "profile N: why"
        ...
    return (out or [{"dir": home(), "label": "", "home": True}]), problems
```
- `collect()` per source: for the `home` source run **exactly today's code** (its events + intents, WSL appended to
  the same lists, `fold`, `merge_live`, costs from `home()` and WSL, handoff). For every other source: its own
  `read_jsonl(<dir>/session-events.jsonl)` and intents, its own `fold()`, its live entries, `session_costs(<dir>/session-cost, ...)`.
  Rows of all sources are concatenated; legacy rows are read once (from `home()`); `marked` is built over all.
  If no source is `home` (user listed only other folders), WSL is folded on its own and `home()` still supplies
  legacy rows, comments, wsl config; selftest prints an INFO line.
- `live_sessions(alive=claude_alive, wsl=None, dirs=None)`: `dirs=None` -> `[home()]` (today). Each entry gains an
  internal `"dir"` key (the profile folder it came from). **Call it once per `collect()` / `live_status()` / `needs_you()`
  with every source dir** and partition entries by `e["dir"]` (WSL entries go to the source that folds WSL).
- `merge_live(s, live)` per source, but accumulate aliases: after each call copy `_alias` into a local dict, set the
  global once at the end of `collect()`.
- `_ask_transcript`: for `host == ""` use `os.path.join(e_dir, "projects")` where `e_dir` is the entry's `dir`
  (pass it from `_mark_asks`, default `home()`); keep the cache key `(host, sid)`.
- `transcript_of`: search `[path("projects")] + _profile_projects + _wsl_projects` (new module global set by
  `collect()` like `_wsl_projects`).
- `live_status()` / `needs_you()`: pass every source dir to `live_sessions`; output key sets unchanged.
- `cmd_dismiss` `:1917-1921`: write to `os.path.join(r["source_dir"], "session-intent.jsonl")`.
- `resume_cmd(r)` `:1798-1805`: unchanged for `home` rows; for other profiles see open question 1.
- Machine file helpers (same plan, same file):
  - `MACHINE_FILE = "tracker-machine.json"`; `machine_path()` = `os.path.join(default_home(), MACHINE_FILE)`.
  - `read_machine()` -> `(info_or_None, problem)`; never writes.
  - `machine_label()` -> file label, else `default_label()`; used by `collect()` for every row.
  - `ensure_machine()` -> create once with `os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)`; `FileExistsError`
    = already present, do nothing; returns the info. Never rewrites an existing or unreadable file.
  - `default_label()`: `platform.node()` (equal to `socket.gethostname()` on this machine, checked) else
    `os.environ.get("COMPUTERNAME")` else `"this machine"`; cut to `LABEL_MAX`.
  - `cmd_machine(args)`: no args -> print id, label, timezone, file path (creating the file first, as "first run");
    `--label L`, `--timezone Z` -> validate, read, change, write `<file>.tmp` + `os.replace`; id kept; refuse when the
    file is unreadable ("fix or delete it; deleting it gives this machine a new id"). Add `"machine"` to `main()`.

**Where the machine file gets created (MACH-01 "first run"):** `tracker_web._serve()` after the port is bound,
`cmd_install`, and `cmd_machine`. **Never** in `collect()`, `hook`, `mark`, `selftest` or `backup`:
- `collect()` runs inside every CLI command and test; creating there writes to the real `~/.claude` from any code
  path that forgets `TRACKER_HOME` (D-16) and turns a read into a write.
- The hook and `mark` run under `CLAUDE_CONFIG_DIR` of a work session and inside WSL's own copy of `tracker.py`
  (`cmd_wsl_setup` copies `tracker.py` to the WSL user's `~/.claude/tracker/`, `tracker.py:503`): creating there would
  give WSL a second machine id.

### Time zone (MACH-01/02) - stdlib cannot do IANA on Windows

Verified this session on this Windows machine:
```
> python -I -S -c "import zoneinfo; zoneinfo.ZoneInfo('Asia/Singapore')"
ERR ZoneInfoNotFoundError('No time zone found with key Asia/Singapore')
> python -I -S -c "import zoneinfo; print(len(zoneinfo.available_timezones()))"
0
```
With site-packages enabled the same call works only because the third-party `tzdata` package happens to be installed
there. Python's docs say Windows has no system IANA database and `zoneinfo` falls back to the `tzdata` PyPI package
[CITED: docs.python.org/3/library/zoneinfo.html, tzdata.python.org]. D-15 (stdlib only) rules out depending on it.

Recommendation [ASSUMED - discretion area, confirm at approval]:
- **Detect:** Linux/WSL: `TZ` env if IANA-shaped; else `/etc/timezone`; else the part after `zoneinfo/` in
  `os.path.realpath("/etc/localtime")`. Windows: `winreg` read of
  `HKLM\SYSTEM\CurrentControlSet\Control\TimeZoneInformation` value `TimeZoneKeyName` (a Windows zone name; probed
  with `reg query` this session), mapped through a small built-in table of common Windows names to IANA. Build the
  table from the CLDR file, never from memory: `https://raw.githubusercontent.com/unicode-org/cldr/main/common/supplemental/windowsZones.xml`,
  `<mapZone other="..." territory="001" type="..."/>` rows [CITED: fetched this session; e.g.
  `<mapZone other="Singapore Standard Time" territory="001" type="Asia/Singapore"/>`,
  `<mapZone other="India Standard Time" territory="001" type="Asia/Calcutta"/>`]. CLDR uses some legacy ids
  (`Asia/Calcutta`), which are valid IANA links. Unknown name or any error -> `"UTC"`, and `machine` prints a hint to set it.
- **Validate `--timezone`:** shape regex such as `^(UTC|[A-Za-z_]+(/[A-Za-z0-9_+-]+){1,2})$`; additionally, when
  `zoneinfo.available_timezones()` is non-empty, require membership. Never import `tzdata`.
- Do not use `Etc/GMT±N` fallbacks: their sign is inverted relative to UTC offsets, an easy bug.

### `tracker.py` install / uninstall / selftest (plan C, wave 2)

- `cmd_install(args)`: accept `[]` or `["--profile", L]`. No profiles -> exactly today (`claude_dir()`). With profiles
  -> loop valid sources (or the one named), per folder: `add_hooks(<dir>/settings.json, same cmd)`,
  `os.makedirs(<dir>/session-cost)`, `install_commands(<dir>, run, <dir>/tracker/session-rules.md, RESUME_WIN, COMMANDS)`;
  print one line per profile; unknown label -> usage, exit 2; then `ensure_machine()`.
- `cmd_uninstall(args)` (new; Windows only like install): per folder remove hook entries whose command ends with
  `"tracker.py hook"` (dated `.bak-` first; drop emptied groups; keep other hooks and keys), delete
  `commands/<name>` only when the file contains `MARK`, delete `tracker/session-rules.md` when it contains `MARK`.
  Leave data files, `session-cost/` (cost data) and users' `.bak-` files; print what was kept. Add to `main()`.
- `cmd_selftest()`: keep every current line and order; **insert before the tracker-config block** (`:1996`):
  `OK/INFO/FAIL  machine: ...` and, with profiles, one line per problem from `profiles()` (`FAIL  profile 2: ...`) and
  the hook/commands checks per profile folder labelled with the profile. Reuse `check()` (it already keeps `ok` in the
  closure); do not reuse the name `ok` for a sub-result (LEARN 2026-12-06).

### `tracker_web.py` (plan D, wave 2)

- `snapshot()`: add `"machine": r.get("machine", "")`, `"profile": r.get("profile", "")` to each session item, and
  top-level `"machine"`, `"profiles"`.
- `dismiss(body)` `:142-151`: match id (+ profile when given), write `os.path.join(r["source_dir"], "session-intent.jsonl")`.
- `comment(body)` `:240-260`, `row_of(body)` `:302-314`: same optional profile match; comments file unchanged.
- `_serve()`: call `t.ensure_machine()` after the bind succeeds (inside `try`, log on failure, never stop the server).
- Notifications: no code change once `needs_you()` reads every profile (plan A); verify with a test that a waiting
  session in a second profile folder is notified.

### `tracker_page.html` (plan B, wave 1)

- Sidebar: `<div class="sec"><h2>Machines</h2><div class="counts" id="machines"></div></div>` and
  `<div class="sec"><h2>Profiles</h2><div class="counts" id="profiles"></div></div>` after Where, before Project.
- JS: `onlyMachine`, `onlyProfile` sets; `mach(i)` = `"m:"+(i.machine||data.machine||"")`, `prof(i)` = `"p:"+(i.profile||"")`
  (non-empty keys; `""` is reserved for All); extend `inArea(i)` with both. Decide visibility from server data, like
  `data.wsl` at `:681`: Profiles shown when `(data.profiles||[]).length>1`, Machines when the distinct machines in
  `data` are more than 1 (always 1 on a local page in phase 1). Else clear the set and empty the box (copy
  `:681-682`). Do **not** decide it from the rows currently on screen: a ticked filter would make its own section vanish.
  Label `""` shows as "WSL" (open question 2).
- Frozen neighbours: in `savePageState` insert the new sets before `open:` so `"openCmt:[...openCmt],drafts,"`
  (`test_web.py:478`) stays intact; nothing in the first 600 characters after `function colHead` may contain
  `class="row` (`test_web.py:518`).
- Where cell: when `multi` (more than one distinct profile or machine in `data`), append a second line
  `el("span","prof",i.profile||"")` and add class `two`; otherwise build the cell exactly as today.
  CSS, appended (not edited into existing rules): `.env.two{flex-wrap:wrap;row-gap:0}.env .prof{flex-basis:100%;min-width:0;overflow:hidden;text-overflow:ellipsis;font-size:11px;font-weight:400;color:var(--muted)}`.
  The label is set with `textContent` via `el()` - never `innerHTML` (labels come from a config file).
- Header: keep the literal array; after the loop, if `multi`, set the `.env` header span's text to
  "Machine · profile" and give it a class allowing two lines (`white-space:normal`) - "MACHINE · PROFILE" in 11 px
  uppercase is wider than the 68 px left after the 44 px padding.
- `savePageState`/`restoreState`: add `onlyMachine`, `onlyProfile`.
- Session dismiss body (`:634`) and `rowBody` (`:340`): add `profile:i.profile` for session rows.

### Width budget (PAGE-03) - the identity reproduces the breakpoints

Required window width = sum of visible track minimums + `10 px` x (visible tracks - 1) + `74` + sidebar `244` (only
at >= 1236 px) + `17` scrollbar gutter (`html{scrollbar-gutter:stable}`, `tracker_page.html:34`), where
74 = `.line` padding 24 + `.list` border 2 + `main` padding 48 (`main{padding:4px 24px 48px;...}` `:53`).

| Grid | Tracks (minimums) | Sum | Gaps | + 74 + 244 + 17 | Breakpoint in CSS |
|------|-------------------|-----|------|-----------------|-------------------|
| full (`:60`) | 16 14 160 112 130 160 170 44 80 64 80 | 1030 | 100 | **1465** | 1465 (`max-width:1464px`) |
| laptop (`:130`) | 16 14 160 130 160 170 44 64 80 | 838 | 80 | **1253** | 1253 |
| narrow (`:131`, sidebar beside) | 16 14 140 118 120 150 40 75 60 75 | 808 | 90 | **1233** | fits 1236-1252 |
| narrow (sidebar above, <= 1235) | same | 808 | 90 | 972 + 17 = **989** | fits 991-1235 |
| smallest (`:134`) | 16 14 1fr 110 110 (5 visible) | 250 + name | 40 | fits 500 | — |

The 1465 and 1253 results match the existing breakpoints exactly [VERIFIED: computed from tracker_page.html:53,60-61,130-134].
Consequences: **keep the Where track at 112 px** (any increase moves the 1465 breakpoint); fit the profile label in the
68 px under the tag with ellipsis; cap labels in `profiles()` (e.g. 24 characters) so long labels are cut, not
overflowing. The unit check (plan B) parses each `.line{grid-template-columns:...}` rule from the page, applies the
formula, and asserts each result is at most the lower edge of its range; it also asserts the `.env` track per grid
(112 px in the full grid at `:60`, 118 px in the `max-width:1252px` grid at `:131`; hidden in the laptop and
smallest grids) and that the `.prof` rule has `overflow:hidden` and `text-overflow:ellipsis`.

Note for the lead's Chrome check: `.list{overflow:hidden}` hides overflow silently and a cell's text can overflow its
own fixed track without moving the cell edge; measure both cell edges vs `.list` and `scrollWidth > clientWidth` of
`.env .prof` and the header.

## Plan split (no two plans in one wave edit the same file)

| Plan | Wave | Owns (only these files) | Requirements | New test file |
|------|------|------------------------|--------------|---------------|
| A: core profiles + machine file | 1 | `tracker.py` | COMP-01, MACH-01 (helpers, `machine` command), MACH-02, PROF-01 (parser), PROF-02, PROF-03, PROF-04 (`cmd_dismiss`) | `tests/test_profiles.py` |
| B: page | 1 | `tracker_page.html` | PAGE-01, PAGE-02, PAGE-03 (unit check) | `tests/test_page_profiles.py` (reads the file directly, no server) |
| C: install / uninstall / selftest | 2 | `tracker.py` | PROF-05, PROF-01 (selftest report), MACH-01 (create on install) | `tests/test_install_profiles.py` |
| D: page server | 2 | `tracker_web.py` | PROF-04 (page dismiss), PROF-03 (snapshot fields), MACH-01 (create on serve) | `tests/test_web_profiles.py` |
| E: docs | 2 | `README.md`, `CHANGELOG.md` | PROF-06 (owner-check note), MACH-02/PROF-05 usage | none (doc only) |

- Plan B depends only on the data contract above, so it runs in wave 1 beside A. Its per-commit gate is its own file
  plus `python -m unittest tests.test_web.Web` (run from the repo root with `tests` importable, or
  `python -m unittest discover -s tests -p test_web.py`), which holds every frozen page literal.
- Plan C and A both own `tracker.py`, so they are in different waves. Plan D needs A's row fields.
- Plan E needs the final command names (`machine`, `install --profile`, `uninstall`), so wave 2.
- After each wave: full suite on Windows; WSL run by the lead (`wsl -d Ubuntu-24.04` with the repo piped or copied, see
  the machine notes). The lead's Chrome width measurement runs after the wave containing B.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Writing hooks into a settings.json | a new JSON editor per profile | `add_hooks(settings, cmd)` (`tracker.py:402-438`) | Already handles backup, other hooks, bad shapes, moved clones |
| Writing command files | per-profile copy logic | `install_commands()` / `write_owned()` (`:375-399`) | MARK ownership, `.bak-` for users' files, no-op when unchanged |
| Atomic appends of intents | `open(..., "a")` | `append_json()` / `append_line()` (`:112-145`) | Windows O_APPEND emulation lost lines (documented in the docstring) |
| Path equality | string compare | `norm()` (`:1680-1681`) | case and separator differences on Windows |
| Sidebar filter UI | a new widget | `chips(box, sel, opts)` (`tracker_page.html:646`) + the `:has(>.counts:empty)` rule | D-12 requires it; hides empty sections for free |
| Machine id | timestamp/hostname based id | `uuid.uuid4().hex` | D-02; a copied config must not share an id |
| IANA zone data | a bundled database or `tzdata` dependency | shape check + small Windows-name table, `"UTC"` fallback | D-15 stdlib only |

## Common Pitfalls

### Pitfall 1: Calling `live_sessions()` or `merge_live()` once per profile
**What goes wrong:** `live_sessions` replaces `_last_good_by[bool(wsl)]` with only the files of that call, so the
"half-written file: use last value" fallback forgets the other profiles' files; `merge_live` replaces `_alias`, so
/clear aliases of every profile but the last vanish and `live_status` shows the wrong row as running.
**How to avoid:** one `live_sessions(..., dirs=all)` call, partition; accumulate aliases and assign the global once.
**Warning signs:** a /clear'd session in a non-last profile shows no State; flicker on a status file being rewritten.

### Pitfall 2: The live path not following `collect()`
**What goes wrong:** rows from `~/.claude-work` appear but never show running/waiting, never "asks you", never notify.
**How to avoid:** `live_status`, `needs_you`, `_ask_transcript`, `transcript_of` all take the profile dirs (plan A).
Test with a status file in the second profile's `sessions/`.

### Pitfall 3: `~` in tests expands to the real home
**What goes wrong:** a test config `{"dir": "~/.claude-work"}` reads the owner's real work profile (D-16 breach).
`os.path.expanduser` uses `USERPROFILE` on Windows and `HOME` on Linux.
**How to avoid:** tests use absolute temp dirs; the one test that checks `~` expansion patches **both** `USERPROFILE`
and `HOME` to a temp folder and asserts the resolved dir starts with that temp folder (LEARN 2026-12-06: the guard
tests the thing it protects).

### Pitfall 4: Creating the machine file from a read path
**What goes wrong:** `collect()` or `selftest` creating it writes into the real `~/.claude` from any path without
`TRACKER_HOME`, and the WSL copy of `tracker.py` would mint a second id.
**How to avoid:** create only in `_serve`, `install`, `machine` (above). Test: `collect()` and `cmd_selftest()` leave no
`tracker-machine.json` in a fresh `TRACKER_HOME`.

### Pitfall 5: Overwriting an unreadable machine file
**What goes wrong:** "repairing" a corrupt file changes the id (breaks phase 2 hub tokens).
**How to avoid:** `O_EXCL` create; edits refuse when the file is unreadable; selftest reports FAIL with the fix.

### Pitfall 6: selftest "settings" trap
**What goes wrong:** `test_wrong_shapes_fail_without_a_crash` splits the output on "settings" and expects the last
piece to name `tracker-config.json`; any new line after the config block that says "settings.json" breaks it.
**How to avoid:** print machine and profile lines before the config block (`tracker.py:1996`).

### Pitfall 7: Changing frozen page strings
**What goes wrong:** renaming `["env","Where"]`, editing a `@media` rule's text, or adding a third `<script>` fails
`test_web.py`. **How to avoid:** append new CSS rules; change header text at runtime.

### Pitfall 8: Empty-string chip keys
**What goes wrong:** `chips()` treats key `""` as All; a profile `""` (single profile, WSL rows) as a key makes the
"All" chip and that profile the same box. **How to avoid:** prefix keys (`"p:"`, `"m:"`).

### Pitfall 9: Dismissing a WSL row into the wrong file
**What goes wrong:** writing a WSL row's intent into WSL's folder (or a profile folder) instead of `home()` changes
v1 behaviour and, if WSL is not folded with that source, the dismiss has no effect.
**How to avoid:** WSL stays folded with the `home` source and WSL rows get that source's `dir` as `source_dir`
(= `home()` with no profiles, as today).

### Pitfall 10: Width creep
**What goes wrong:** widening the Where track by even 18 px moves the full-grid breakpoint from 1465 to 1483 and cuts
off Artifacts on 1465-1482 px windows (LEARN 2026-12-12). **How to avoid:** keep 112 px; ellipsis + label cap.

### Pitfall 11: Text not escaped
**What goes wrong:** a profile or machine label with markup injected through `innerHTML` (the Where cell already uses
`innerHTML` for the logo SVG). **How to avoid:** labels only via `el(tag, cls, text)` / `textContent`.

## Code Examples

### Per-source collect skeleton (plan A; names are the contract above)
```python
def collect(show_all=False, wsl=True):
    global _wsl_projects, _profile_projects, _alias
    srcs, _ = profiles()
    cfg = wsl_config() if wsl else None
    live = live_sessions(wsl=cfg, dirs=[s["dir"] for s in srcs])      # once: keeps _last_good_by whole
    wsl_src = next((s for s in srcs if s["home"]), None)                # WSL folds with the home() source, as today
    label = machine_label()
    rows, aliases, all_s = [], {}, []
    for src in srcs:
        events, bad_e = read_jsonl(os.path.join(src["dir"], "session-events.jsonl"))
        intents, bad_i = read_jsonl(os.path.join(src["dir"], "session-intent.jsonl"))
        if src is wsl_src and cfg:
            ...  # today's lines 1719-1725 unchanged
        s = fold(events, intents)
        merge_live(s, {k: e for k, e in live.items()
                       if (e["host"] == "wsl" and src is wsl_src) or (not e["host"] and e["dir"] == src["dir"])})
        aliases.update(_alias)
        ...  # today's owner / want / costs / rows loop, costs from src["dir"]
        for r in new_rows:
            r["machine"] = label
            r["profile"] = "" if r["host"] == "wsl" else src["label"]   # WSL rows: "" (contract; open question 2)
            r["source_dir"] = src["dir"]   # WSL rows fold with this source, so their dismiss goes here too
    _alias = aliases
    ...  # legacy once, as today
```
The single-source case must produce the same rows as today: assert it with the golden diff in Validation below.

### Machine file creation (plan A)
```python
def ensure_machine():
    p = machine_path()
    info = {"id": uuid.uuid4().hex, "label": default_label(), "timezone": system_timezone()}
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        return read_machine()[0]
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    return info
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| One Claude folder (`home()`) + optional WSL | List of profile folders, each a source | this phase | `collect()` and the live path take a list |
| No machine identity | `tracker-machine.json` (`id`, `label`, `timezone`) | this phase | Used by phase 2 push; local rows only show the label |
| Manual uninstall steps (README) | `tracker.py uninstall` | this phase | README "Uninstall" step 2-3 shrinks to a command |

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | Hooks of a session started with `CLAUDE_CONFIG_DIR` inherit that variable, so `tracker.py hook` and `mark` write into the profile folder | Code Map, PROF-06 | Work sessions would land in `~/.claude` with the wrong profile; owner check PROF-06 catches it |
| A3 | Windows-name -> IANA table + `"UTC"` fallback is acceptable for the default time zone | Time zone | Wrong default zone on an unmapped Windows zone until the owner runs `machine --timezone` |
| A4 | WSL rows get `profile == ""` | Data contract | Page Profiles filter treats WSL rows as "no profile" |
| A5 | The page server is normally started without `CLAUDE_CONFIG_DIR` (sessions.cmd / shortcut: `start "" pythonw "%~dp0tracker.py" serve`), so `home()` == `default_home()` there | Design | If the owner sets `CLAUDE_CONFIG_DIR` as a user variable, `home()` is that folder and the profile list must still come from `default_home()` |
| A6 | `uninstall` leaves `session-cost/` and data files in place | Plan C | Differs from README manual step 3, which deletes `session-cost`; owner may want it removed |
| A7 | Profile label cap of about 24 characters | Width budget | Longer labels are cut with an ellipsis |

## Open Questions

1. **Resume command for a non-default profile row.** `resume_cmd()` gives `cd "<cwd>"; claude --resume "<id>"`; under
   a different config folder Claude Code looks for the transcript in `~/.claude/projects` and will not find a
   work-profile session. The `/park` card uses `RESUME_WIN` too.
   - Recommendation: for rows whose source is not `home`, prefix `$env:CLAUDE_CONFIG_DIR = "<dir>"; ` (PowerShell,
     the README's default shell) and install `RESUME_WIN` with that prefix into that profile's commands. Ask the owner
     how he starts work sessions (a launcher or alias may already set it). Home rows unchanged (COMP-01).
2. **Profile label for WSL rows** (D-07 says one WSL profile; D-08 does not say its label). Recommendation: `""`,
   shown in the Profiles section as "WSL" only if WSL rows exist; the Where tag already says WSL.
3. **Machine · profile is hidden at 1253-1464 px** (frozen rule `.line>.env,.line>.pend{display:none}}`). On most
   laptops the profile label is never visible in the list; only the sidebar filter shows profiles. Recommendation:
   accept for phase 1 (frozen by COMP-01); raise at the approval brief.
4. **Which folder anchors the shared files when `CLAUDE_CONFIG_DIR` is set** (without `TRACKER_HOME`). `home()`
   follows `CLAUDE_CONFIG_DIR`, and README line 76 tells users who moved their folder to set it as a user variable.
   Today every shared file hangs off `home()`: `tracker-config.json`, `tracker-wsl.json`, `tracker-legacy.json`,
   `tracker-comments.json`, `tracker.log`, `diff-warnings.json`, `notify-sent.json`, `toast-icon.png`, the backup clone.
   A `tracker.py list` run from a work session (`/sessions text`) therefore reads the work folder's copies.
   - Recommendation for phase 1: with **no** profiles, change nothing (COMP-01). With profiles, read `"profiles"` from
     `default_home()/tracker-config.json`, compute the `home` source against `default_home()` (contract above), and
     leave every other shared file on `path()`; the page server normally runs without `CLAUDE_CONFIG_DIR`
     (`sessions.cmd`: `start "" pythonw "%~dp0tracker.py" serve`), where both are the same folder. Moving the other
     shared files to `default_home()` is a decision for the owner, not a silent change.
5. **Bare session-id keying vs D-08 "IDs never merge".** Per-profile `fold()` keeps rows apart, but these still key
   by the bare id and would merge two profiles' sessions with the same id: the single `live_sessions()` dict
   (`tracker.py:1192`, last file wins), `_found` (`:1524`), `_alias`, `tracker_web.snapshot` `by_id` (`:63`),
   comments (`tracker-comments.json` keyed by id), the page's `key(i)` (`tracker_page.html:462`), pins and hidden
   (`localStorage`), `live[id]` and `/api/status` `sessions` (frozen key set). Session ids are UUIDs, so a collision
   needs the same session resumed under two config folders. Recommendation: accept for phase 1 (changing the page
   keys would also orphan every existing pin and comment), state it in the approval brief, and add a test that two
   profiles with *different* ids never mix.
6. **Backup and other profiles.** `write_phone_view` (`tracker.py:2192`) builds from `collect(show_all=True)`, so once
   profiles exist, work-profile session names and paths go into the private backup repo's README and image, while the
   work profile's own event/intent files are **not** backed up (`BACKUP_FILES` is copied from `path()` only).
   Recommendation: leave backup layout to phase 6 (out of scope); ask the owner whether work rows may appear in the
   phone view meanwhile (if not, filter `profile` in `phone_groups`, plan A).
7. **"settable once" (D-02) vs "shows and sets" (D-04).** Read as "set at setup, not re-read on each push";
   `machine --timezone` may change it any time; the id never changes. Confirm at approval.
8. **A profile list without the default folder.** Recommendation: the list is authoritative; selftest prints
   `INFO  the default folder <dir> is not in "profiles": its sessions are not shown`.

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| Python | everything | yes | 3.10.11 | — |
| node | existing `test_page_script_parses` (skips without it) | yes | v24.20.0 | test skips |
| git | backup tests | yes | (used by suite) | — |
| `zoneinfo` IANA data under `-I -S` | time zone validation | **no** (0 zones, verified) | — | shape check + table |
| WSL Ubuntu-24.04 | COMP-01 "suite passes on WSL" | owner's machine; not probed in this session | — | lead runs it per the machine notes |

## Validation Architecture

`workflow.nyquist_validation` is `false` in `.planning/config.json`; this section is included because the caller asked.

### Test Framework
| Property | Value |
|----------|-------|
| Framework | `unittest` (stdlib), Python 3.10 |
| Config file | none |
| Quick run command | `python -m unittest discover -s tests -p "test_profiles.py"` (per plan: its own file) |
| Full suite command | `python -m unittest discover -s tests` (baseline 305 tests, about 200 s) |

### Phase Requirements -> Test Map
| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| COMP-01 | existing suite unchanged | regression | `python -m unittest discover -s tests` | yes |
| COMP-01 | single-source rows equal `main`'s minus new keys | golden diff | fixture `TRACKER_HOME` (ended sessions, pid 0, a fake WSL root); write the old file from `subprocess.run(["git", "show", "8a54348:tracker.py"], capture_output=True).stdout` (bytes, no shell redirect: avoids encoding/CRLF changes) into a temp folder; run both with `list --all --json`; compare after dropping `machine`, `profile`, `source_dir`. `skipUnless` the commit is reachable (a WSL copy without `.git` skips) | Wave 0 (plan A) |
| COMP-01 | `"profiles": []` and no key give identical rows | unit | in `test_profiles.py` | Wave 0 |
| MACH-01 | created once by `ensure_machine`, survives reruns, unreadable file never rewritten, `collect`/`selftest` create nothing | unit | `test_profiles.py` | Wave 0 |
| MACH-01 | backup never copies it | unit (temp bare repo, like `Backup` class) | `test_profiles.py` | Wave 0 |
| MACH-02 | `machine --label/--timezone`, id unchanged, bad zone refused | unit | `test_profiles.py` | Wave 0 |
| PROF-01 | invalid entries skipped + reported; `~` expansion with patched `USERPROFILE`/`HOME` | unit | `test_profiles.py`, `test_install_profiles.py` (selftest) | Wave 0 |
| PROF-02/03 | two temp profiles: rows from both with labels; `.key` never opened; costs and live status per profile; same id in two profiles gives two rows | unit | `test_profiles.py` | Wave 0 |
| PROF-04 | `cmd_dismiss` and `POST /api/dismiss` write into the row's own folder; WSL row still into `home()` | unit + in-process web | `test_profiles.py`, `test_web_profiles.py` | Wave 0 |
| PROF-05 | install all / `--profile` / uninstall / selftest per profile (Windows only, `skipUnless(os.name == "nt")`) | unit | `test_install_profiles.py` | Wave 0 |
| PROF-06 | owner check | manual, after merge | README steps | doc |
| PAGE-01/02 | sections and `.prof` second line present; frozen strings intact | static | `test_page_profiles.py` | Wave 0 |
| PAGE-03 | CSS budget formula per breakpoint; `.env` track 112 px; ellipsis rules | static unit | `test_page_profiles.py` | Wave 0 |
| PAGE-03 | Chrome measurement 500-1700 px | manual (lead) | — | after wave 1 |

### Sampling Rate
- Per task commit: the plan's own test file.
- Per wave merge: full suite on Windows; the lead runs it in WSL.
- Phase gate: full suite green on both, golden diff clean, Chrome width check done.

### Wave 0 Gaps
- [ ] `tests/test_profiles.py` - plan A
- [ ] `tests/test_page_profiles.py` - plan B
- [ ] `tests/test_install_profiles.py` - plan C
- [ ] `tests/test_web_profiles.py` - plan D
Each new file copies the existing header (`sys.path.insert(0, ROOT)`, `import tracker`) and sets `TRACKER_HOME` in
`setUp`; `test_page_profiles.py` reads `tracker_page.html` from disk (no server, no port).

## Security Domain

`security_enforcement` is not set in `.planning/config.json` (treated as enabled).

### Applicable ASVS Categories
| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | no | local page; existing per-run token on POSTs unchanged |
| V3 Session Management | no | — |
| V4 Access Control | yes | Page sends only id (+ profile label); server derives the write folder from its own rows (`source_dir`), never from the request |
| V5 Input Validation | yes | `profiles()` validates types, lengths, duplicates; `machine --label/--timezone` validated; POST `profile` compared as a string, never used as a path |
| V6 Cryptography | no | `uuid4` for an identifier, not a secret |

### Known Threat Patterns
| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Path from the request used for a write | Tampering | write path comes from `r["source_dir"]` of a row the server listed |
| Label markup in the page | Tampering / XSS | `el()`/`textContent` only |
| Copied config gives two machines one id | Spoofing (phase 2) | id lives in its own file, never backed up, never overwritten |
| Test writes into the real profile | Information disclosure / integrity | `TRACKER_HOME` + patched `USERPROFILE`/`HOME`; assert resolved dirs are under the temp folder |

## Package Legitimacy Audit

None: the phase installs no packages (Python standard library only, D-15). `tzdata` is explicitly **not** recommended.

## Sources

### Primary (HIGH confidence)
- `tracker.py`, `tracker_web.py`, `tracker_page.html`, `tests/test_tracker.py`, `tests/test_web.py`, `sessions.cmd`,
  `commands/sessions.md`, `README.md`, `LEARN.md`, `CLAUDE.md` - read this session (line numbers above).
- `.planning/phases/01-machine-file-and-profiles/01-CONTEXT.md`, `.planning/REQUIREMENTS.md`, `.planning/ROADMAP.md`,
  `.planning/STATE.md`, `.planning/runs/20261212-1709-v2-profiles/requirements.md` (sections 2, 3, 6, 10, open unknowns),
  `baseline-gate.txt`.
- Local probes: `python -I -S` zoneinfo (0 zones), `reg query ...TimeZoneInformation /v TimeZoneKeyName`,
  `platform.node() == socket.gethostname()`, `node --version`, `python --version`.

### Secondary (MEDIUM confidence)
- [zoneinfo docs](https://docs.python.org/3/library/zoneinfo.html) - Windows has no system IANA data; falls back to `tzdata`.
- [tzdata package](https://tzdata.python.org/) - first-party PyPI package (not to be used here).

- [CLDR windowsZones.xml](https://raw.githubusercontent.com/unicode-org/cldr/main/common/supplemental/windowsZones.xml) -
  fetched this session; `mapZone` rows with `other`, `territory`, `type`; the executor builds the table from it.

### Tertiary (LOW confidence)
- None beyond the `[ASSUMED]` rows in the Assumptions Log.

## Metadata

**Confidence breakdown:**
- Code map and frozen-string list: HIGH - every location read this session.
- Design (per-source pipeline, contract, creation points): MEDIUM - reasoned from the code, not yet executed.
- Width identity: HIGH for the arithmetic (reproduces 1465 and 1253 exactly); final check is the lead's Chrome run.
- Time zone approach: LOW/MEDIUM - limitation verified, the table and fallback are a recommendation.

**Research date:** 2026-12-12
**Valid until:** until the next commit that touches `tracker.py`, `tracker_web.py` or `tracker_page.html` on `flow/v2-profiles`
