# Roadmap: claude-tracker v2.0.0

Each phase is one design step of `docs/v2-design.md` section 6, one flow run, one PR into `v2`. `v2` merges to
`main` as v2.0.0 through `/release-ready` after phase 6.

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

## Phase 2: Snapshot and push
**Requirements:** PUSH-01

## Phase 3: Hub mode
**Requirements:** HUB-01

## Phase 4: Install covers the hub
**Requirements:** HUB-02

## Phase 5: Time zone display
**Requirements:** TZ-01

## Phase 6: Backup per machine, latest-only image
**Requirements:** BAK-01
