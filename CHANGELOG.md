# Changelog

## v1.1.0 (not released yet)

- Windows diff runs are watched until the viewer closes. When git-pushdiff reports that the repo changed while
  the viewer was open (exit 3), its warning lines show in a red box at the top of the page and the row's diff
  button turns red, until dismissed; kept across server restarts (`diff-warnings.json`). Issue #2.
- A second diff of the same repo while its viewer is open is refused; the button reads "diff (open)".
- `docs/diff-provider.md` section 5 describes this (contract version 1; nothing for providers to change).
- README: git-pushdiff is public now (v1.0.0); install command added.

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
