# Requirements: claude-tracker v2.0.0

**Defined:** 2026-12-12
**Core Value:** no v2 settings = v1.10.0 + #45 behaviour; every v2 feature is opt-in.

Source: `docs/v2-design.md` (decisions 1-11, section 6 build steps) and section 10 of the run's requirements.md.

## v1 Requirements (this milestone = v2.0.0)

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

### Snapshot and push (design step 2)

- [ ] **PUSH-01**: Push thread, hash gate, 5-min heartbeat, Sync now, `exclude_areas`, per-hub token (details
  decided in that run).

### Hub (design steps 3-4)

- [ ] **HUB-01**: `POST /api/push`, latest snapshot per machine, merged view `/all`, check connection; only a hub
  listens on the network and only for push + read-only view.
- [ ] **HUB-02**: `install-hub.ps1` firewall rule + tokens; uninstall removes them.

### Time zone and backup (design steps 5-6)

- [ ] **TZ-01**: Zone picker; sender's time on remote rows.
- [ ] **BAK-01**: Backup per machine (`machines/<id>/`), latest-only phone image.

## Out of Scope

| Feature | Reason |
|---------|--------|
| Rows of other machines on local pages | design section 8 |
| Notifications about other machines | decision 6 |
| Leader election | decision 9 |
| Several WSL profiles | not asked; WSL stays one source |
| Cloud hub | separate repo, section 9 |

## Traceability

| Requirement | Phase | Status |
|-------------|-------|--------|
| COMP-01 | Phase 1 | Pending |
| MACH-01 | Phase 1 | Pending |
| MACH-02 | Phase 1 | Pending |
| PROF-01 | Phase 1 | Pending |
| PROF-02 | Phase 1 | Pending |
| PROF-03 | Phase 1 | Pending |
| PROF-04 | Phase 1 | Pending |
| PROF-05 | Phase 1 | Pending |
| PROF-06 | Phase 1 | Pending |
| PAGE-01 | Phase 1 | Pending |
| PAGE-02 | Phase 1 | Pending |
| PAGE-03 | Phase 1 | Pending |
| PUSH-01 | Phase 2 | Pending |
| HUB-01 | Phase 3 | Pending |
| HUB-02 | Phase 4 | Pending |
| TZ-01 | Phase 5 | Pending |
| BAK-01 | Phase 6 | Pending |

**Coverage:** 17 total, 17 mapped, 0 unmapped.

---
*Requirements defined: 2026-12-12*
