# Changelog

## v1.1.0 (2026-12-07)

- Windows diff runs are watched until the viewer closes. When git-pushdiff reports that the repo changed while
  the viewer was open (exit 3), its warning lines show in a red box at the top of the page and the diff button
  of every row of that repo turns red, until dismissed; kept across server restarts (`diff-warnings.json`).
  A red button points to the box instead of starting a diff. Issue #2.
- While a diff of a repo is open, every row of that repo reads "diff (open)" and another diff of it is refused.
- `docs/diff-provider.md` section 5 describes this (contract version 1; nothing for providers to change).
- README: git-pushdiff is public now (v1.0.0); install command added.

Tested on Windows 11 (WSL runs are not watched and did not change).

## v1.0.0 (2026-12-07)

First public release.

- Hooks record every Claude Code CLI session on Windows and in WSL (start, end, folder, name); no database,
  no account.
- A local page (`sessions.cmd`, http://127.0.0.1:47321/) lists sessions as Running, Parked, Not parked and
  Done, with resume commands, artifact links, folder buttons and filters by group, Windows/WSL and your own
  project areas.
- Session commands `/park`, `/can-close`, `/close`, `/done` and `/handoff` keep a HANDOFF.md and LEARN.md per
  project; installed by `python tracker.py install` (Windows) and `wsl-setup` (WSL).
- Settings in `tracker-config.json`: `areas` (with `tracker.py areas --suggest`), `ignore`, and `diff`.
- **diff** button for unpushed commits through a separate diff program (default git-pushdiff), shown only
  where it is installed; contract in `docs/diff-provider.md`.
- Optional daily backup to a private Git repo (`install-backup-task.ps1`), sign-in shortcuts, `selftest`.

Tested on Windows 11 and WSL 2 (Ubuntu 24.04).
