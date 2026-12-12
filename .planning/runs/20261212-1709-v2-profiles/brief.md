# Approval brief: v2-profiles  (run 20261212-1709-v2-profiles)

## 1. What will be built
The tracker reads several Claude profile folders on one laptop (e.g. personal `~/.claude` and work
`~/.claude-work`), each row shows which profile it came from, and the page gets Machines / Profiles filters.
The laptop gets an identity file (`tracker-machine.json`: id, label, time zone). `install` / `uninstall` /
`selftest` cover every profile. With no `"profiles"` setting nothing changes. Touches tracker.py, tracker_web.py,
tracker_page.html, README, CHANGELOG; 4 new test files (existing tests untouched).

Size: 4 plans, 2 waves, about 3.5 hours (basis: 45 min per wave + 2 h review, from run 20261116-0328 (MTA-10047); no earlier run here)
This run: phase 1 of 6. Later runs: phase 2 "snapshot and push", 3 "hub mode", 4 "hub install", 5 "time zone display", 6 "backup per machine".
Research: run (2 open unknowns). Planning took 2 h 05 min.

Verification gate (must pass, output saved under .planning/runs/20261212-1709-v2-profiles/):
- `python -m unittest discover -s tests` on Windows (baseline gate: exit 0, 305 tests, `baseline-gate.txt`)
- the same in WSL on a fresh clone of the pushed `flow/v2-profiles` branch
- page widths 500-1700 px measured in Chrome after wave 2 (lead)

## 2. Assumptions I made
- PROF-03: WSL rows get profile "" (WSL stays one source).
- PROF-03: page keys, pins, comments stay keyed by session id (ids are unique across profiles; rows kept apart per profile in `fold()`).
- PROF-04: a page action with no profile in it goes to the first profile in config order.
- PROF-05: `install` skips a profile folder that does not exist; new `uninstall` is Windows-only and keeps `session-cost/`.
- A-01: resume command of a work-profile row starts with `$env:CLAUDE_CONFIG_DIR = "<dir>"; ` (also in its /park card).
- A-06: work rows can appear in the private backup's phone view until phase 6.
- A-07/A-08: `machine --timezone` can be changed any time; the profile list is authoritative (selftest INFO if it leaves out ~/.claude).

## 3. What could go wrong
- checker: 1 of 3 rounds used, 0 blockers. INFO: plan 01-01 task 1 is heavy (wave 1).
- INFO: 3 "same as main" tests compare against `git merge-base HEAD main` and skip after the merge or in a clone without `main` (wave 1-2).
- Checker did not run architecture / research-question / pattern dimensions.

## 4. Could not be decided (one disposition each)
| # | item | in one sentence | who | when | how long | done looks like |
|---|---|---|---|---|---|---|
| 1 | Profile on laptop screens | **Must decide now, user's call**: at 1253-1464 px (most laptops) the Where column is hidden today, so the plan shows the profile only in the sidebar there. Recommended: when there are 2+ profiles, show the profile as a small tag under the session name at those widths (and change the one test that pins today's rule). | you | in your reply | 1 min | reply says "tag" or "sidebar only" |
| 2 | Time zone table download | **Must decide now, user's call**: plan 01-01 downloads the Windows-to-IANA zone table from the Unicode CLDR repo on GitHub to guess the zone. Recommended: no download; zone starts as "UTC" until you set it once with `python tracker.py machine --timezone Asia/Singapore` (zones are only used in phase 5). | you | in your reply | 1 min | reply says "no download" or "download ok" |
| 3 | T1 reopen check | **Must decide now, no data**: your `/status` screenshots show the same session IDs as before step 6, so they may be from the original windows. Did you close both windows and start `claude` fresh before `/status`? If not: redo T1 step 6. | you | before approve | 5 min | "yes, reopened" or the new `/status` accounts |
| 4 | Hook under work managed settings | **Park until step "wave 2 merged"**: README note gets the check; you run one work-profile session after the merge. | you, after merge | when wave 2 merges | 5 min | the session shows on the page with profile "work" |

## 5. Deliberately left for later (what, why, trigger)
| # | item | in one sentence | who | when | how long | done looks like |
|---|---|---|---|---|---|---|
| 1 | Tokens, hub mode, "greyed", phone-view hash, exclude_areas | defined in phase 2-3 runs (goldfish findings 2-6); not needed for profiles | Claude | phase 2 run start | -- | that run's requirements name them |
| 2 | T1 on the office laptop | same Claude Code; re-run only if profiles misbehave there | nobody now; back when the office laptop shows no work rows | -- | -- | -- |

The words, plainly: **profile** = one Claude settings folder (personal or work); **wave** = a group of plans built in parallel; **IANA zone** = a name like `Asia/Singapore`.

## 6. Task list with waves
| Wave | Plan | Module | Depends on | Parallel with |
|---|---|---|---|---|
| 1 | 01-01 | tracker.py core: profiles, machine file, collect per profile | -- | 01-02 |
| 1 | 01-02 | tracker_page.html: Machines / Profiles filters, Machine · profile cell | -- | 01-01 |
| 2 | 01-03 | tracker.py commands: machine, install/uninstall/selftest per profile, README, CHANGELOG | 01-01 | 01-04 |
| 2 | 01-04 | tracker_web.py: profile in rows, actions write to the row's folder | 01-01 | 01-03 |

## 7. Spec review (goldfish)
Report: .planning/runs/20261212-1709-v2-profiles/comprehension_report.md (13 findings, 51 s)
| # | finding | disposition |
|---|---|---|
| 1 | baseline v1.8.0 vs v1.10.0 | **Fixed in the spec**: COMP-01 |
| 7 | config / machine file location | **Fixed in the spec**: PROF-01, MACH-01 |
| 8 | "source" undefined | **Fixed in the spec**: PROJECT.md Context |
| 2-6 | tokens, hub mode, greyed, phone view, exclude_areas | **Accepted as is**: phase 2-3 scope, section 5 row 1 |
| 12 | T1 ran on the current laptop | **Accepted as is**: open unknown 2, section 5 row 2 |
4 more accepted as is (9-11, 13: existing terms, later phases), see the report.

Reply "approve" to start, or change any disposition or requirement in one message.
