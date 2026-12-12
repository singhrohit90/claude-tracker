# Phase 1: Machine file and profiles - Plan Outline

**Phase:** 01-machine-file-and-profiles
**Plans:** 4 plans in 2 waves
**Mode:** chunked, outline-only (per-plan planners write each `01-NN-PLAN.md` from this outline)
**Sources:** 01-CONTEXT.md (D-01..D-22, A-01..A-08), 01-RESEARCH.md (code map, data contract, plan split),
01-PATTERNS.md, REQUIREMENTS.md, run requirements.md section 10.

| Plan ID | Objective | Wave | Depends On | Requirements |
|---------|-----------|------|------------|--------------|
| 01-01 | `tracker.py` core: `default_home()`, `profiles()` parser, machine-file helpers (read, label, time zone, create-once), per-source `collect()` with row fields `machine`/`profile`/`source_dir`, profile-aware live path (`live_sessions` once over all dirs, `live_status`, `needs_you`, `_ask_transcript`, `transcript_of`), `cmd_dismiss` into the row's folder, resume prefix for non-default profiles; no-profiles path byte-for-byte today | 1 | none | COMP-01, MACH-01, PROF-01, PROF-02, PROF-03, PROF-04 |
| 01-02 | `tracker_page.html`: sidebar Machines / Profiles sections via `chips()` (hidden with one), Where cell becomes Machine · profile (two lines only with more than one profile/machine), profile tag under the session name at 1253-1464 px with two or more profiles (A-03, gate 1), filter state saved across restarts, `profile` added to session POST bodies, CSS that keeps the 112 px Where track; static + CSS-budget unit check | 1 | none | COMP-01, PAGE-01, PAGE-02, PAGE-03 |
| 01-03 | `tracker.py` commands: `machine [--label L] [--timezone Z]`, `install` into every profile folder / `install --profile <label>`, new `uninstall`, `selftest` per profile + machine line + profile problems + default-folder INFO; README (Profiles section, machine/uninstall usage, PROF-06 owner-check steps) and CHANGELOG "Unreleased" | 2 | 01-01 | COMP-01, MACH-01, MACH-02, PROF-01, PROF-05, PROF-06 |
| 01-04 | `tracker_web.py`: snapshot items gain `machine`/`profile`, top level gains `machine`/`profiles`; `dismiss`/`comment`/`row_of` match id + optional `profile` and dismiss writes to the row's `source_dir`; `_serve` creates the machine file after the port is bound; notifier covers a second profile | 2 | 01-01 | COMP-01, MACH-01, PROF-02, PROF-03, PROF-04 |

Every phase REQ-ID is covered: COMP-01 (all four), MACH-01 (01-01, 01-03, 01-04), MACH-02 (01-03), PROF-01 (01-01,
01-03), PROF-02 (01-01, 01-04), PROF-03 (01-01, 01-04), PROF-04 (01-01, 01-04), PROF-05 (01-03), PROF-06 (01-03),
PAGE-01/02/03 (01-02).

## Files per plan

Every file each plan creates or edits (this is its `files_modified`, verbatim):

- **01-01:** `tracker.py`, `tests/test_profiles.py` (new)
- **01-02:** `tracker_page.html`, `tests/test_page_profiles.py` (new)
- **01-03:** `tracker.py`, `README.md`, `CHANGELOG.md`, `tests/test_install_profiles.py` (new)
- **01-04:** `tracker_web.py`, `tests/test_web_profiles.py` (new)

Overlap check (by hand; `wave-overlap-check.js` reads only `*-PLAN.md`, which do not exist yet):
- Wave 1: 01-01 {tracker.py, tests/test_profiles.py} and 01-02 {tracker_page.html, tests/test_page_profiles.py}:
  no shared file.
- Wave 2: 01-03 {tracker.py, README.md, CHANGELOG.md, tests/test_install_profiles.py} and 01-04 {tracker_web.py,
  tests/test_web_profiles.py}: no shared file.
- `tracker.py` is edited by 01-01 (wave 1) and 01-03 (wave 2) only; 01-03 depends on 01-01.

Never in any plan's list (D-19 and run rules): `tests/test_tracker.py`, `tests/test_web.py`, `tests/__init__.py`,
any conftest or shared test-helper module, `commands/*.md`, `sessions.cmd`. Each new test file copies the small
header and event helpers it needs (`sys.path.insert(0, ROOT)`, `import tracker`, `tracker.PHONE_IMAGE = False`,
`start/end/intent` from `tests/test_tracker.py:1-38`) instead of importing them.

## Contract

Wave-1 and wave-2 plans are planned and executed without seeing each other's code. These names, shapes and rules are
fixed; a per-plan planner may add private helpers but must not rename or reshape anything below.

### Symbols 01-01 adds to `tracker.py` (01-03 and 01-04 call them)

| Symbol | Shape / behaviour |
|--------|-------------------|
| `default_home()` | `TRACKER_HOME`, else `os.path.join(os.path.expanduser("~"), ".claude")`; never `CLAUDE_CONFIG_DIR` (D-22). `home()`, `path()`, `claude_dir()` are unchanged. |
| `LABEL_MAX` | 24; label length counted in characters (Python `len`, code points), not bytes. |
| `valid_label(s)` | True for a `str` that is non-empty after `strip()`, at most `LABEL_MAX` characters, no control characters. Used by `profiles()` and by 01-03's `machine --label`. |
| `profiles(cfg=None)` | Returns `(sources, problems)`; never raises. Reads `"profiles"` from `default_home()/tracker-config.json` (via `read_config(file)`) unless `cfg` (a dict) is given. Source = `{"dir": <absolute folder>, "label": <str>, "home": <bool>}`. Missing / `None` / `[]` / not a list / every entry invalid -> `[{"dir": home(), "label": "", "home": True}]` (today, incl. `CLAUDE_CONFIG_DIR`). Valid entry: dict with `valid_label(label)` and non-empty str `dir`; `dir = os.path.abspath(os.path.expanduser(entry["dir"]))`; `home = norm(dir) == norm(default_home())`. Rejected (reported as `"profile N: <why>"`, N 1-based, skipped): not a dict, bad dir, bad label, duplicate label (case-insensitive), duplicate dir (`norm`). Not a list -> problem `'"profiles" must be a list; ignored'`. Sources keep config order. |
| `MACHINE_FILE`, `machine_path()` | `"tracker-machine.json"`; `os.path.join(default_home(), MACHINE_FILE)`. |
| `default_label()` | `platform.node()`, else `COMPUTERNAME`, else `"this machine"`; cut to `LABEL_MAX`. |
| `system_timezone()` | IANA name of the system zone: Linux `TZ` / `/etc/timezone` / `realpath("/etc/localtime")`; Windows always `"UTC"` (gate 1 "no download": no zone table; set with `machine --timezone`); any failure -> `"UTC"`. `zoneinfo` imported inside the function, guarded. |
| `valid_timezone(z)` | `"UTC"` or an IANA-shaped name (shape regex per research); additionally a member of `zoneinfo.available_timezones()` when that set is non-empty. Never imports `tzdata`. Used by `system_timezone()` output and 01-03's `machine --timezone`. |
| `read_machine()` | `(info_or_None, problem)`; never writes. `(None, "")` when the file is absent; `(None, "<why>")` when unreadable / not a dict / missing `id`. |
| `ensure_machine()` | Creates the file once with `os.open` with flags `O_WRONLY`, `O_CREAT` and `O_EXCL`: `{"id": uuid.uuid4().hex, "label": default_label(), "timezone": system_timezone()}`; `FileExistsError` -> leaves the file as it is and returns `read_machine()[0]`; never rewrites an existing or unreadable file. Returns the info dict or `None`. Called only by 01-03 (`install`, `machine`) and 01-04 (`_serve`, after bind) (D-21). |
| `machine_label()` | File `label` when readable, else `default_label()`; never creates the file. |
| `config_dir_prefix(d)` | `'$env:CLAUDE_CONFIG_DIR = "<d>"; '` (A-01). Used by `resume_cmd` for non-home Windows rows and by 01-03 for the `/park` card template in non-default profile folders. |
| `live_sessions(alive=claude_alive, wsl=None, dirs=None)` | `dirs=None` -> `[home()]` (today). Each entry gains internal `"dir"`. Called once per `collect()` / `live_status()` / `needs_you()` over every source dir (D-20). Existing signatures stay; only keyword params with today-reproducing defaults are added. |

### Row fields (every row from `collect()`, every source)

| Field | Value | Sent to the page |
|-------|-------|------------------|
| `machine` | `machine_label()` | yes (01-04 copies it into the snapshot item) |
| `profile` | source label; `""` with one profile; WSL rows `""` (A-02) | yes |
| `source_dir` | the source's `dir` for Windows rows; for WSL rows the `dir` of the source WSL is folded with (the `home` source; `home()` with no profiles = today) | never as a field of its own, never taken from a request (internal; used for writes). The folder does appear inside the `resume` string of non-home rows (A-01). |
| `host`, `id`, every existing field | unchanged | unchanged |

Rows of all sources are concatenated in `profiles()` order, each source's rows in today's order; `bad_count` is the
sum over sources; legacy rows are read once from `home()`. `resume_cmd(r)` is unchanged for home-source and WSL rows;
a Windows row whose source is not `home` gets `config_dir_prefix(r["source_dir"])` in front (A-01).

### One source vs several (pinned)

- **No profiles configured** = `profiles()` returned only the fallback source (label `""`, the only case where a
  source label is empty). Then `collect()` is today's code path, and 01-03's `install`, `uninstall` and `selftest`
  target `claude_dir()` exactly as today (the frozen test `test_tracker_home_does_not_move_the_install` pins that
  `TRACKER_HOME` does not move the install). Never loop over the fallback source's `home()` for install.
- **Exactly one valid configured profile** (e.g. one entry labelled "work"): rows read that entry's `dir`, but
  every row's `profile` is `""` and the snapshot's top-level `profiles` is `[]` (D-08: `""` with one profile);
  `install`/`uninstall`/`selftest` target that entry's `dir`. 01-01 owns this as the PROF-03 single-element edge
  row.
- **Two or more valid profiles**: rows carry their source label; top-level `profiles` lists the labels in config
  order.

### Snapshot (`/api/sessions`, built by 01-04, read by 01-02)

- Each session item: existing keys plus `"machine": r.get("machine", "")` and `"profile": r.get("profile", "")`.
  Never `source_dir`. Legacy items get no new keys.
- Top level: existing keys plus `"machine": t.machine_label()` and `"profiles": [labels of the valid configured
  sources]` when there are two or more, else `[]` (no profiles, or exactly one).
- `/api/status` and `live_status()` key sets are unchanged (frozen); no `profile` there.

### POST bodies (sent by 01-02, matched by 01-04)

- The page adds `profile: i.profile` to session bodies built by `rowBody(i)` and to the dismiss body; legacy bodies
  are unchanged.
- The server finds a row with `r["id"] == body.get("id") and (body.get("profile") is None or r.get("profile") ==
  body["profile"])` in `dismiss`, `comment` and `row_of`. A body without `profile` matches as today, so 01-04 does
  not depend on 01-02. `profile` is compared as a string, never used as a path.
- `dismiss` writes `{"at", "session_id", "intent": "done", "name", "cwd", "by": "dismiss"}` (today's dict) with
  `append_json(os.path.join(r["source_dir"], "session-intent.jsonl"), ...)`. The write folder comes from the server's
  own row, never from the request.

### Page keys (01-02 only)

- Chip keys are prefixed and never empty: `"m:" + (i.machine || data.machine || "")`, `"p:" + (i.profile || "")`
  (`chips()` treats key `""` as All). Profile `""` is shown as "WSL" when WSL rows exist (A-02).
- Visibility comes from server data, never from the rows on screen: Profiles when `(data.profiles || []).length > 1`;
  Machines when the distinct machines in `data` are more than one (always one on a local page in phase 1).
- "multi" (two-line Machine · profile cell, header text swapped at runtime) = Profiles or Machines would show.
- Profile tag (A-03, changed at gate 1): when `(data.profiles || []).length > 1`, a row whose `profile` is non-empty
  gets `.ptag` with text `i.profile` (never the machine part) beside `.name` inside a `.nmw` box in the name cell;
  the elements are created only then (no new DOM with 0-1 profiles) and the CSS shows them only at 1253-1464 px
  (a new bare `.ptag` rule plus a new @media block; the frozen laptop rule is untouched).

## Notes

### Ownership of shared things

- `main()` dispatch in `tracker.py`: 01-01 adds no command. 01-03 adds `machine` and `uninstall` and the
  `install --profile <label>` argument.
- Machine file: helpers and `ensure_machine()` live in 01-01; creation points are 01-03 (`install`, `machine`) and
  01-04 (`_serve` after bind, inside try/except + log, never stopping the server). `collect`, the hook, `mark`,
  `selftest`, `backup` never create it (D-21). Edits by `machine --label/--timezone` (01-03) rewrite the file
  through `<file>.tmp` + `os.replace`, keep `id`, and refuse when the file is unreadable; "never overwritten" means
  never re-created or replaced with a new id.
- 01-01 proves its MACH-01 truths (created once, survives reruns, unreadable file never rewritten, `collect` creates
  nothing) by calling `ensure_machine()` directly; the user-facing creation points arrive in wave 2 (01-03, 01-04),
  so 01-01 must not add a creation point of its own to satisfy a reachability check.
- 01-03 calls `ensure_machine()` in `install` only after every existing refusal check has passed (argument check,
  off-Windows refusal, space-in-path refusal). Checked against the frozen suite: `InstallOffWindows`
  (`tests/test_tracker.py:909-914`, Linux) calls `cmd_install([])` without patching `TRACKER_HOME`, so creating the
  file before the off-Windows refusal would write into the real `~/.claude` (D-16). The Windows `Install` class
  (`:918-933`) patches `TRACKER_HOME` and `CLAUDE_CONFIG_DIR`; its `listdir` asserts only look for `.bak-` names,
  so a machine file in its temp folder breaks nothing.
- `selftest` profile/machine lines belong to 01-03 and are printed before the tracker-config block
  (`tracker.py:1996`): no line after that block may contain "settings" (`test_tracker.py:290-294`). Reuse `check()`;
  never reuse the name `ok` for a sub-result (LEARN 2026-12-06).
- Backup: `BACKUP_FILES` already excludes the machine file; 01-01 adds the test that proves `backup` never copies it
  (D-03).
- README.md and CHANGELOG.md: 01-03 only. Its CHANGELOG "Unreleased" entry describes the whole phase (profiles,
  machine file, `machine`, `install --profile`, `uninstall`, page filters, dismiss into the row's folder) from this
  contract. No version bump, no tag (release rules: README "Release").

### Decision owners (D-xx, A-xx)

| Item | Plan(s) |
|------|---------|
| D-01 | all four (each keeps its no-profiles path identical; full suite unchanged) |
| D-02 | 01-01 (helpers), 01-03 / 01-04 (creation points) |
| D-03, D-05, D-07, D-20, D-22 | 01-01 |
| D-04, D-10, D-11 | 01-03 |
| D-06 | 01-01 (`profiles()` never raises, skips bad entries), 01-03 (selftest reports them), 01-04 (snapshot with a bad profiles config still answers 200) |
| D-08 | 01-01 (row fields, per-source `fold`), 01-04 (snapshot fields) |
| D-09 | 01-01 (`cmd_dismiss`), 01-04 (page dismiss; comments and pins keep working) |
| D-12, D-13, D-14 | 01-02 |
| D-15..D-19 | all four |
| D-21 | 01-01 (`collect` never creates), 01-03 (`install`/`machine` create; `selftest` never creates), 01-04 (`_serve` creates) |
| A-01 | 01-01 (`resume_cmd`, `config_dir_prefix`); 01-03 installs `RESUME_WIN` with the same prefix into non-default profile folders' commands (research open question 1 recommendation; listed for the approval brief) |
| A-02 | 01-01 (WSL `profile` ""), 01-02 ("WSL" chip label) |
| A-03 | 01-02 (cell hidden at 1253-1464 px, frozen rule untouched; with 2+ profiles a `.ptag` profile tag under the session name in that range only, gate 1) |
| A-04 | 01-01 (`"profiles"` from `default_home()`; every other shared file stays on `path()`) |
| A-05 | 01-01 (per-profile `fold`; test: two profiles with different ids never mix), 01-04 (lookups stay keyed by id + optional profile) |
| A-06 | no plan (phase 6); work rows may appear in the backup phone view meanwhile |
| A-07 | 01-01 (zone from the system at creation), 01-03 (`machine --timezone` changes it any time; id never changes) |
| A-08 | 01-03 (selftest `INFO` line when the profile list leaves out the default folder) |

### Suggested task split (tracer first, then expansion; per-plan planner may refine)

- **01-01** (heaviest plan): (1) tracer: `default_home`, `valid_label`, `profiles()`, `read_machine`/`default_label`/
  `machine_label`, per-source `collect()` with the three row fields, `cmd_dismiss` into `source_dir`, proven by two
  temp profile folders through `tracker.py list --json` and `dismiss`; (2) live path: `live_sessions(dirs=)` once +
  partition, alias accumulation, `live_status`, `needs_you`, `_ask_transcript`, `transcript_of`, resume prefix;
  (3) machine file create-once: `system_timezone`, `valid_timezone`, `ensure_machine`, backup-excludes test,
  golden no-profiles diff. If the per-plan planner finds this over the context budget, it reports to the lead
  instead of adding a wave.
- **01-02:** (1) tracer: Profiles section + Machine · profile two-line cell + filter in `inArea` driven by
  `data.profiles`, plus the profile tag under the session name at 1253-1464 px (A-03, gate 1); (2) Machines section, `savePageState`/`restoreState`, `profile` in POST bodies, header swap;
  (3) CSS-budget unit check per grid + frozen-literal guard.
- **01-03:** (1) tracer: `machine` command (show creates the file; `--label`, `--timezone`; id kept; bad value
  refused, exit 2); (2) `install` per profile / `--profile` / unknown label exit 2 / `ensure_machine`, `uninstall`
  (Windows only like `install`); (3) `selftest` per profile + machine line + INFO line, README + CHANGELOG +
  PROF-06 owner-check steps.
- **01-04:** (1) tracer: snapshot `machine`/`profile` + `POST /api/dismiss {id, profile}` writes into the second
  profile's `session-intent.jsonl` (real `tracker.py serve --no-browser` subprocess, as `test_web.py:40-60`);
  (2) `comment`/`row_of` match, `ensure_machine` in `_serve`, notifier test for a waiting session in a second
  profile, bad profiles config still serves.

### COMP-01 golden diff (01-01): no pinned hash

Research's golden test used `git show 8a54348:tracker.py`; the run rules forbid a commit hash in a test or a
committed result file. Resolve the baseline at run time: `git merge-base HEAD main` (falls back to `origin/main`;
today it resolves to the baseline commit), read the old `tracker.py` with `git show <base>:tracker.py` as bytes,
and `skipUnless` git and the ref are available (a WSL copy without `.git` skips) and the merge-base differs from
`HEAD` (after `v2` merges into `main` the two are equal and the diff would compare the file with itself, so the
test skips). Do not use tag `v1.10.0`: it
points before PR #45, not at the baseline. Compare `list --all --json` rows after dropping `machine`, `profile`,
`source_dir`.

### Verify commands (all from the repo root)

- `tests/` has no `__init__.py`: run one file with `python -m unittest discover -s tests -p "test_profiles.py"`
  (likewise `test_page_profiles.py`, `test_install_profiles.py`, `test_web_profiles.py`).
- Frozen guards per plan: tracker.py plans also run `python -m unittest discover -s tests -p "test_tracker.py"`;
  page and web plans run `python -m unittest discover -s tests -p "test_web.py"` (holds every frozen page literal).
- Plan-level gate (COMP-01): `python -m unittest discover -s tests` (baseline: `Ran 305 tests`, `OK (skipped=1)`,
  about 200 s). The lead runs the WSL suite after each wave.
- Every `<automated>` verify gets a `<fails_when>` sibling (for example: non-zero exit, or `FAILED` in the
  unittest summary).
- `install`/`uninstall` tests are `skipUnless(os.name == "nt")` (install refuses off Windows); `machine`,
  `profiles()`, `collect()` tests run on both platforms. No `creationflags`, no Windows separators in Linux paths
  (LEARN 2026-12-10).

### Test isolation and prohibitions (every plan; author into `must_haves.prohibitions`)

- Tests never read or write the real `~/.claude` or `~/.claude-work`: `TRACKER_HOME` (and `CLAUDE_CONFIG_DIR` for
  install tests) patched to a temp folder; profile dirs are absolute temp paths; the one `~`-expansion test patches
  both `USERPROFILE` and `HOME` and asserts the resolved dir is under the temp folder (LEARN 2026-12-06).
- Never open `sessions/*.key` (only `sessions/*.json` are read; 01-01 tests a `.key` file is never opened).
- Never re-create or replace an existing `tracker-machine.json`; `backup` never copies it.
- No company name, work e-mail, server name or real session name anywhere: labels "personal", "work",
  "office laptop" only (D-17).
- Frozen literals and signatures (RESEARCH "Frozen strings and signatures") are not edited; page CSS is appended,
  header text swapped at runtime, no third `<script>` block.

### Edge-coverage rows (01-EDGE-COVERAGE.json): one primary plan per requirement

| Requirement rows | Primary plan |
|------------------|--------------|
| COMP-01 concurrency | 01-01 (one `live_sessions` call, aliases assigned once; `O_EXCL` makes parallel creation safe) |
| MACH-01 empty, encoding | 01-01 (absent / empty / non-dict file; label length in characters) |
| MACH-02 adjacency, empty, encoding, ordering | 01-03 |
| PROF-01 empty, encoding | 01-01 (missing / `[]` / `null`; case-insensitive duplicate labels, `norm` duplicate dirs, `LABEL_MAX` in characters) |
| PROF-02 adjacency, empty, ordering; PROF-03 adjacency, empty, encoding, ordering | 01-01 (same id in two profiles gives two rows; empty profile folder gives no rows and no error; rows in `profiles()` order) |
| PROF-04 unclassified | 01-04 (page dismiss); 01-01 cites it for `cmd_dismiss` |
| PROF-05 adjacency, empty, encoding, ordering; PROF-06 adjacency, empty, ordering | 01-03 (PROF-06 rows that do not apply to a doc note stay as flagged assumptions) |
| PAGE-01, PAGE-02, PAGE-03 rows | 01-02 |

### Other notes for per-plan planners

- Threat IDs: 01-01 `T-01-01..09`, 01-02 `T-01-10..19`, 01-03 `T-01-20..29`, 01-04 `T-01-30..39`. Every plan
  keeps the reserved `T-01-SC` row; no package is installed (D-15), so its disposition is `accept` with that reason.
- No `checkpoint:*` task in any plan (`autonomous: true`): PROF-06 is a README note for the owner after merge
  (D-11), and the PAGE-03 Chrome measurement is the lead's.
- PAGE-03 Chrome check timing: the two-line cell only shows real profile labels once 01-04 sends `profile` in the
  snapshot, so the lead's 500-1700 px measurement with profiles is meaningful after wave 2 (or after wave 1 against
  a stubbed `/api/sessions`). 01-02's unit check: per grid, sum of visible track minimums + 10 px gaps + 74 + 244
  (at >= 1236 px) + 17 is at most the lower edge of its range; `.env` track 112 px in the full grid; `.prof` has
  `overflow:hidden` and `text-overflow:ellipsis`; `.ptag` is hidden by the cascade outside 1253-1464 px and shown at
  1253 and 1464, has ellipsis, `min-width:0` and `max-width:100%`, and the name cell with the tag adds no track.
- Existing `test_web.py` server tests will now leave a `tracker-machine.json` in their temp `TRACKER_HOME`; 01-04
  checks no existing test lists that folder's contents before relying on it.
- Labels reach the page only through `el()` / `textContent`, never `innerHTML` (01-02).

## OUTLINE COMPLETE
