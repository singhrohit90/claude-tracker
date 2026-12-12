# Phase 1: Machine file and profiles - Context

**Gathered:** 2026-12-12
**Status:** Ready for planning
**Source:** PRD Express Path (.planning/runs/20261212-1709-v2-profiles/phase-1-prd.md)

<domain>
## Phase Boundary

The tracker reads several Claude profile folders (config folders such as `~/.claude` and `~/.claude-work`) on one
machine, knows its own machine identity (`tracker-machine.json`), and the page filters and shows rows by machine
and profile. With no v2 settings (no `"profiles"` in `tracker-config.json`, no machine file yet) nothing changes
compared with `main` (v1.10.0 + #45). Out of scope: snapshot/push, hub mode, hub install, time zone display,
backup layout (phases 2-6).

</domain>

<decisions>
## Implementation Decisions

### Compatibility (COMP-01)
- D-01: With no `"profiles"` in `tracker-config.json` and no machine file, `collect()`, `/api/sessions` and the page
  give the same rows and fields as `main` @ `8a54348` (new fields `machine`/`profile` may be added only if the
  existing suite passes unchanged); the existing suite (`python -m unittest discover -s tests`) passes unchanged on
  Windows and WSL.

### Machine identity (MACH-01, MACH-02)
- D-02: On first run the tracker creates `tracker-machine.json` in the user's default Claude folder
  (`os.path.expanduser("~")/.claude`, NOT `CLAUDE_CONFIG_DIR`; `TRACKER_HOME` in tests) with `id` (random, e.g.
  `uuid4().hex`), `label` (default: the computer name) and `timezone` (IANA name, default from the system, settable
  once). It is never overwritten once present.
- D-03: `backup` never copies `tracker-machine.json`.
- D-04: `tracker.py machine [--label L] [--timezone Z]` shows and sets label and time zone; the id never changes.

### Profiles (PROF-01 .. PROF-06)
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

### Page (PAGE-01 .. PAGE-03)
- D-12: Sidebar sections **Machines** and **Profiles**, built with the existing `chips()` tick-box filter like Where
  and Project; each hidden while there is only one machine / one profile.
- D-13: The list's **Where** column becomes **Machine · profile**: the WIN / WSL tag with the profile label under
  it; with one machine and one profile it renders exactly as Where does today.
- D-14: Every visible cell stays inside `.list` at every width from 500 to 1700 px, both sides of each breakpoint
  (1464/1465, 1252/1253, 1235/1236, 990/991). The Chrome measurement is done by the lead after the wave; plans give
  a node/unit check of the CSS rules only.

### Constraints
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

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Design
- `docs/v2-design.md` — sections 2 (terms), 3 (decisions 2-5), 6 step 1 (this phase), 8 (not in v2)
- `.planning/runs/20261212-1709-v2-profiles/requirements.md` — full requirements, section 10 owner facts, open unknowns
- `.planning/REQUIREMENTS.md`, `.planning/ROADMAP.md` — phase 1 requirement IDs and success criteria

### Code
- `tracker.py` — `collect()`, config loading, install/uninstall/selftest, backup, intents/dismiss writes
- `tracker_web.py` — `/api/sessions`, page server, write endpoints (dismiss / park)
- `tracker_page.html` — sidebar `chips()` filters (Where, Project), list grid, `@media` breakpoints
- `tests/test_tracker.py`, `tests/test_web.py` — existing suite and `TRACKER_HOME` temp-folder pattern

### Lessons
- `LEARN.md` — 2026-12-12 width-check entry (measure every visible cell), 2026-12-10 WSL test failures
  (`creationflags`, path separators), 2026-12-06 test isolation

</canonical_refs>

<specifics>
## Specific Ideas

- T1 result (passed): with `CLAUDE_CONFIG_DIR` set, a session writes `<pid>.json` to `<profile>/sessions/` and its
  transcript to `<profile>/projects/<folder>/<id>.jsonl`; `sessions/` also holds `<pid>.<hash>.key` files beside
  `<pid>.json` (read only `*.json`); a transcript appears only once the session has something to record.
- Width budget: the full row grid already needs a ~1465 px window (sidebar 244 px).
- Owner-approved page parts for later steps (hub view greyed rows, sender time, hub status in footer) are NOT in
  this phase.

</specifics>

<deferred>
## Deferred Ideas

- Greyed rows from other machines, sender's time, hub status footer: phases 2-3 and 5.
- Open unknown 1 (hooks firing under organisation-managed settings in the work profile): verified by the owner
  after merge (PROF-06).
- Open unknown 2 (office laptop Claude Code version): not checked in this phase.

</deferred>

---

*Phase: 01-machine-file-and-profiles*
*Context gathered: 2026-12-12 via PRD Express Path*
