# claude-tracker v2.0.0

## What This Is

claude-tracker is a local page (Python standard library, `tracker.py` + `tracker_web.py` + `tracker_page.html`)
that lists every Claude Code session on one laptop and its WSL: running, parked, ended, with cost, folder, diff,
pins and comments. v2.0.0 extends it to several Claude profiles per machine and several machines, merged on a
hub. Full design: `docs/v2-design.md`; build copy with owner facts: `.planning/runs/20261212-1709-v2-profiles/requirements.md`.

## Core Value

A machine with no v2 settings behaves exactly like v1.10.0 + PR #45 (`main` @ `8a54348`); every v2 feature is opt-in.

## Requirements

### Validated

- ✓ Single machine + WSL session list, sidebar filters, pins, comments, hide, notifications, backup, phone view — v1.10.0

### Active

See `.planning/REQUIREMENTS.md`.

### Out of Scope

- Pulling other machines' rows into local pages — design section 8
- Notifications about other machines — design decision 6
- Automatic hub leader election — design decision 9
- Acting on another machine's session (open folder, diff, stop) — design section 8
- Cloudflare hub — separate repo `claude-tracker-cloud`, design section 9

## Context

- Existing code: `tracker.py` (2395 lines: hook, `collect()`, install, backup), `tracker_web.py` (1911: page
  server, notifier, phone view), `tracker_page.html` (827: the page). Tests: `tests/test_tracker.py`,
  `tests/test_web.py`, `python -m unittest discover -s tests` (~305 tests).
- Today one "source" = one Claude folder: Windows (`home()` = `TRACKER_HOME` or `CLAUDE_CONFIG_DIR` or `~/.claude`)
  plus optional WSL (`tracker-wsl.json`); `collect()` tags WSL rows `host="wsl"`; the page shows it in the Where column.
- The hook writes to `home()`, so a session started with `CLAUDE_CONFIG_DIR=~/.claude-work` already writes its
  events into `~/.claude-work`; `install` already writes into `claude_dir()`.
- The owner's live hooks run `tracker.py` from the main clone; v2 work happens in the worktree
  `.claude/worktrees/v2-flow` on `flow/v2-profiles` (base `v2`).

## Constraints

- **Stack**: Python standard library only; no new dependency.
- **Compatibility**: no v2 settings = v1.10.0 behaviour and the full existing suite passes unchanged (Windows + WSL).
- **Tests**: temp folders only (`TRACKER_HOME`, temp profile dirs); never the real `~/.claude` / `~/.claude-work`.
- **Public repo**: no company name, work e-mail, server names or real session names anywhere.
- **Page width**: every visible cell inside `.list` from 500 to 1700 px (LEARN.md 2026-12-12).
- **README Develop design rules** hold (hook writes one line, starts no process; server binds 127.0.0.1, Host
  check, per-run token).

## Key Decisions

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| Same repo, v2.0.0 on branch `v2` | two installs would clash | — Pending |
| Profiles are config folders listed in `tracker-config.json` `"profiles"` | no API-key detection | — Pending |
| Machine identity in its own file, never backed up | copied config must not share an ID | — Pending |
| One flow run per design step; this run = step 1 | one phase per session of planning | — Pending |

---
*Last updated: 2026-12-12 after flow run 20261212-1709-v2-profiles start*
