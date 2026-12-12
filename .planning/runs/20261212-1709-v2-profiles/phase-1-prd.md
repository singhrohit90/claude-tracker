## Phase 1: Machine file and profiles

**Goal:** the tracker reads several Claude profile folders on one machine, knows its own machine identity, and
the page filters and shows rows by machine and profile; with no v2 settings nothing changes.
**Requirements:** COMP-01, MACH-01, MACH-02, PROF-01, PROF-02, PROF-03, PROF-04, PROF-05, PROF-06, PAGE-01, PAGE-02, PAGE-03
**Success criteria:**
1. Existing suite passes unchanged on Windows and WSL (no profiles configured).
2. With two temp profile folders configured, `collect()` returns rows from both, each with its profile label;
   dismiss writes into the row's own folder.
3. `tracker-machine.json` is created once and survives reruns; `backup` never copies it.
4. `install` writes hook + commands into each profile folder; `uninstall` removes them.
5. Page: Machines / Profiles sections appear only with more than one; the Where column shows the profile label;
   no cell clipped from 500 to 1700 px.


## Requirements (phase 1)

### Compatibility

- [ ] **COMP-01**: With no `"profiles"` in `tracker-config.json` and no machine file, `collect()`, `/api/sessions`
  and the page give the same rows and fields as `main` @ `8a54348`; the existing suite passes unchanged on Windows
  and WSL.

### Machine identity

- [ ] **MACH-01**: On first run the tracker creates `tracker-machine.json` in the user's default Claude folder
  (`~/.claude`, i.e. `os.path.expanduser("~")/.claude`, NOT `CLAUDE_CONFIG_DIR`; `TRACKER_HOME` in tests) with
  `id` (random, e.g. `uuid4().hex`), `label` (default: the computer name) and `timezone` (IANA name, default from
  the system, settable once). It is never overwritten once present and never copied by `backup`.
- [ ] **MACH-02**: A command (`tracker.py machine [--label L] [--timezone Z]`) shows and sets label and time zone;
  the id never changes.

### Profiles

- [ ] **PROF-01**: `tracker-config.json` (in the default folder) may hold
  `"profiles": [{"dir": "~/.claude", "label": "personal"}, {"dir": "~/.claude-work", "label": "work"}]`. Missing or
  empty = one profile, the default folder, label empty (today). Invalid entries are reported by `selftest` and
  skipped, never crash the page.
- [ ] **PROF-02**: `collect()` reads every Windows profile folder as a source like the default one today: events,
  intents, `sessions/*.json` (never `*.key`), `projects/` transcripts, costs, artifacts. WSL stays one source as
  today (one WSL profile).
- [ ] **PROF-03**: Every row carries `machine` (machine label), `profile` (profile label, "" with one profile)
  and keeps `host` ("" Windows / "wsl"). Session IDs from different profiles never merge.
- [ ] **PROF-04**: Writes for a row go to that row's own profile folder (dismiss / park intents written by the
  page; `mark` from a session already writes to its own `CLAUDE_CONFIG_DIR`). Comments and pins keep working.
- [ ] **PROF-05**: `tracker.py install` installs the hook and session commands into every configured profile
  folder (`install --profile <label>` for one); `uninstall` removes them from each; `selftest` checks each.
- [ ] **PROF-06**: Verified with a real work-profile session (owner, after merge): the hook fires under that
  profile's organisation-managed settings and the session appears on the page (open unknown 1).

### Page

- [ ] **PAGE-01**: Sidebar sections **Machines** and **Profiles**, built with the existing `chips()` tick-box
  filter like Where and Project, each hidden while there is only one machine / one profile.
- [ ] **PAGE-02**: The list's **Where** column becomes **Machine · profile**: the WIN / WSL tag with the profile
  label under it; with one machine and one profile it renders exactly as Where does today.
- [ ] **PAGE-03**: Every visible cell stays inside `.list` at every width from 500 to 1700 px, both sides of each
  breakpoint (1464/1465, 1252/1253, 1235/1236, 990/991), measured in Chrome.


## Context the plans must keep (owner facts, requirements.md section 10)

- **Page parts the owner approved (demo 2, 2026-12-12), for build step 1 "page filters":**
  - sidebar sections **Machines** and **Profiles**, built with the existing tick-box filter `chips()` like
    Where and Project; each section is hidden while there is only one machine / one profile;
  - the list's existing **Where** column becomes **Machine · profile**: today's WIN / WSL tag, with the profile
    label under it; with one machine and one profile it shows exactly what Where shows today;
  - rows from another machine (hub view, step 3) are greyed, have no folder / diff buttons, only the copy-resume
    button, and Last active also shows the time at the sender ("09:10 at sender (UTC-5)");
  - hub status in the sidebar footer under the backup line ("Hub: reachable, last push 1 min ago"; a machine
    silent more than 10 min shown greyed) (steps 2-3).
- **Width budget:** the full row grid already needs a ~1465 px window (sidebar 244 px). Any column change must
  keep every visible cell inside `.list` at every width from 500 to 1700 px (measured in Chrome: each visible
  cell's right edge vs the `.list` right edge, on both sides of each `@media` breakpoint: 1464/1465, 1252/1253,
  1235/1236, 990/991). See LEARN.md entry 2026-12-12.
- **T1 result (passed, run on the current laptop):** with `CLAUDE_CONFIG_DIR` set, a session writes its
  `<pid>.json` to `<profile>/sessions/` and its transcript to `<profile>/projects/<folder>/<id>.jsonl`;
  `sessions/` also holds `<pid>.<hash>.key` files beside `<pid>.json` (read only `*.json`); a transcript
  appears only once the session has something to record.
- **Test isolation:** tests never read or write the real `~/.claude` or `~/.claude-work`; use temp folders.
- **Safety of the live install:** the owner's live hooks run `tracker.py` from the main clone; run work happens in
  a separate worktree, and nothing is merged into `main` before v2.0.0.
- **Public repo:** no company name, work e-mail, server name or real session name in code, tests, plans or
  commits; use made-up labels ("personal", "work", "office laptop").


## Open unknowns

1. The work profile loads organisation-managed settings (seen in `/status` during T1). Whether the tracker's
   hooks, installed into that profile's `settings.json` by `install`, actually fire there is untested. Verify in
   the build with a real work-profile session before step 1 is called done.
2. T1 ran on the current laptop, not the office laptop (same Claude Code version assumed).
