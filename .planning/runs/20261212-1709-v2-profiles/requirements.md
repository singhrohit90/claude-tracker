# claude-tracker v2.0.0: several machines, several profiles, one merged view

Status: design, agreed with the owner 2026-12-11. Not built. Branch `v2` in this repo; the Cloudflare part is a
separate repo, built last (section 9).

## 1. Why

The owner runs more Claude Code sessions on a second laptop, the **office laptop** (the **current laptop** slows down after a few sessions), and later
also a personal laptop. Each laptop runs both a work and a personal Claude profile. Today the tracker sees one
machine (plus its WSL), and one Claude folder. v2 must show every session from every machine and profile on one
page, without a cloud if needed.

## 2. Terms

- **Machine**: one laptop running the tracker. Has a random **machine ID** and a **label** ("office laptop").
- **Profile**: one Claude Code config folder on a machine (`~/.claude`, `~/.claude-work`, set per session with
  `CLAUDE_CONFIG_DIR`), with a label ("personal", "work"). WSL stays a source as today (machine + WSL).
- **Snapshot**: the list of rows one machine shows for itself (what the phone view already builds), plus the
  machine's ID, label, home time zone, tracker version and format version.
- **Hub**: a tracker server that also accepts snapshots from other machines and serves the merged view.
  Any machine can be a hub. The Cloudflare Worker (section 9) is the same thing in the cloud.

## 3. Decisions (2026-12-11)

1. **Same repo, v2.0.0** (major: new data layout and config), developed on branch `v2`; `main` keeps v1 working.
   Rejected: a new `claude-tracker-v2` repo (two installs would overwrite each other's hook and session commands,
   and every fix would be made twice).
2. **Nothing existing may break.** A machine with no v2 settings behaves exactly like v1.8.0: one profile, no
   push, no hub, same page, same tests passing. Every v2 feature is opt-in.
3. **Profiles are config folders**, not detected from an API key. Config:
   `"profiles": [{"dir": "~/.claude", "label": "personal"}, {"dir": "~/.claude-work", "label": "work"}]`.
   No `profiles` = today's single folder. `install` runs per profile (hook + session commands in each folder).
4. **Machine identity** lives in its own file `~/.claude/tracker-machine.json` (`id`, `label`, `timezone`), created
   on first run, never copied by backup or sync, so a copied config cannot make two machines share an ID.
5. **Time zone is set once per machine** (at setup, e.g. `Asia/Singapore`), not read on each push: a Singapore
   laptop travelling to the US still reports Singapore. Times are stored and sent in UTC; the page shows them in
   the viewer's browser zone, with a zone picker; a row from a machine in another zone also shows the sender's time.
6. **Notifications stay local**: each server notifies only about its own machine's sessions, as today. A hub never
   notifies about other machines; its page may show an "asks you" badge on their rows.
7. **No pulling down to local pages**: each local page shows its own machine (plus a link to the hub's merged
   page). Only hubs hold other machines' rows. Nothing syncs back.
8. **Push only on change**: hash the snapshot (as the phone view's hash gate does); send it when it changed, else a
   small heartbeat every 5 min so the hub knows the machine is up. A machine silent for 10 min is greyed out.
9. **Hubs: an ordered list, no election.** Config `"hubs": ["http://office-laptop:47321", "https://<cloud>"]`.
   A machine pushes to every reachable hub in the list (not just the first), on change and on a **Sync now**
   button. Two hubs cannot disagree: each machine owns its rows and a hub keeps only the latest snapshot per
   machine, so any hub that received the last push is correct. Rejected: automatic leader election (too much for
   2-3 owned laptops).
10. **Check connection**: the page shows, per hub, reachable or not and the time of the last good push; a button
    re-checks.
11. **Privacy**: push is off until a hub is configured; an `"exclude_areas"` setting keeps those sessions off
    every hub. The README's "no network" promise becomes "no network unless you configure a hub". The owner
    accepts that work session names and paths go to hubs.

## 4. Data and limits (measured 2026-12-11 on the current laptop)

- 15 days of use: 240 KB of event and intent files, so about 6 MB a year per machine.
- A hub keeps one snapshot per machine (tens of KB) plus heartbeats: under 10 MB a year.
- Cloudflare free tier: 100,000 requests a day; 3 machines pushing on change plus heartbeats and a page polling
  every 30 s is about 5,000 a day. No Claude usage is involved.
- Backup repo: `phone-view.png` (~500 KB) adds a copy to git history on each changed day (up to ~180 MB a year).
  Fix in v2: keep only the latest image (orphan branch for the image, force-pushed), and lay out the backup per
  machine: `machines/<id>/`.

## 5. Must be tried before building (owner; the **current laptop** is the one in use today, the **office laptop** is the second laptop, which will run the hub)

All commands are PowerShell. Write the result of each trial (pass, or the error text) as a comment on the v2
issue; the build session reads it there. T1 blocks build step 1; T2 and T3 only decide whether the local hub is
enough (section 9 covers the rest), so they do not block steps 1-2.

**T1. Two Claude profiles in separate folders (about 15 min, office laptop).**
1. Install Claude Code and sign in to your **personal** account as usual (`claude`, then `/login`). This uses the
   default folder `$env:USERPROFILE\.claude`. Exit with `/exit`.
2. In a **new** PowerShell window, point this window at a second folder and sign in to the **work** account:
   ```powershell
   $env:CLAUDE_CONFIG_DIR = "$env:USERPROFILE\.claude-work"
   claude
   ```
   then `/login` with the work account. Keep this window open.
3. In a third window (no `CLAUDE_CONFIG_DIR`), start `claude` again. Expected: still signed in to personal.
4. In each of the two open sessions, type one short prompt (for example `say hi`), then in a fourth window run:
   ```powershell
   Get-ChildItem "$env:USERPROFILE\.claude\projects", "$env:USERPROFILE\.claude-work\projects" -Recurse -Filter *.jsonl |
     Sort-Object LastWriteTime | Select-Object -Last 4 FullName, LastWriteTime
   Get-ChildItem "$env:USERPROFILE\.claude\sessions", "$env:USERPROFILE\.claude-work\sessions" -ErrorAction SilentlyContinue
   ```
5. Pass: each session's newest `.jsonl` transcript is under its own folder (`.claude` or `.claude-work`), each
   folder's `sessions` holds a `<pid>.json` for its own session, and after closing and reopening each window both
   accounts are still signed in. If the work session's files land in `.claude`, or one login signs the other out,
   T1 fails: write what you saw.

**T2. Reach the office laptop by name on every network (about 10 min, needs both laptops).**
The IP changes between networks, so the hub must be reached by name. Today's tracker listens on `127.0.0.1`
only, so this trial checks the name and the route now; the port itself is checked again after build step 3.
1. On the office laptop, find its name: `$env:COMPUTERNAME`.
2. On the current laptop, on **office LAN** (cable), run:
   ```powershell
   Test-NetConnection <office-laptop-name>
   ```
3. Repeat on **office Wi-Fi**, then from home on **VPN**.
4. Pass: `RemoteAddress` shows an address (the name resolved) all three times. `PingSucceeded : False` alone is
   not a failure (many laptops block ping). Fail: `Name resolution of <name> failed` on any network: write which
   network and the output.

**T3. A firewall rule for the hub is allowed (about 5 min, office laptop).**
1. On the office laptop, open PowerShell **as administrator** and run:
   ```powershell
   New-NetFirewallRule -DisplayName claude-tracker-hub -Direction Inbound -Protocol TCP -LocalPort 47321 -Action Allow
   Get-NetFirewallRule -DisplayName claude-tracker-hub | Select-Object DisplayName, Enabled, PrimaryStatus
   ```
2. Pass: the second command shows `Enabled True` and `PrimaryStatus OK`. If you cannot run
   PowerShell as administrator, or the rule shows a policy error, T3 fails: company policy decides, and the hub
   must be the cloud hub (section 9) or a VPN such as Tailscale, if allowed.
3. To undo: `Remove-NetFirewallRule -DisplayName claude-tracker-hub` (administrator).

After build step 3, repeat T2 with `Test-NetConnection <office-laptop-name> -Port 47321` on all three networks;
pass is `TcpTestSucceeded : True`.

## 6. Changes in this repo, in build order

1. **Machine file and profiles** (decisions 3, 4, 5): read every profile folder as a source, like WSL today; rows
   carry machine, profile and source; page filters for them. `install` per profile. Tests for v1 behaviour with no
   new settings.
2. **Snapshot and push** (8, 9, 11): a push thread in the page server next to the notifier; per-hub token; hash
   gate; heartbeat; Sync now; exclude areas. Standard library only (`urllib`).
3. **Hub mode** (7, 9, 10): `POST /api/push` with a per-machine token, latest snapshot per machine kept in a file
   under the hub's `~/.claude`; merged view at `/all`; check connection. This changes two design rules in README
   "Develop" (the server binds `127.0.0.1` and checks the Host header): only a machine configured as a hub listens
   on the network, and only for `/api/push` and the read-only merged view; every action endpoint (open folder,
   diff, stop, restart, backup) stays reachable from `127.0.0.1` only. Update those README rules in the same PR.
4. **Install covers the hub**: `install-hub.ps1` adds the firewall rule (needs admin) and prints the token for each
   machine; uninstall removes the rule.
5. **Time zone display** (5): zone picker, sender's time.
6. **Backup per machine and latest-only image** (section 4).

Each step is its own PR into `v2`; the full suite passes on Windows and WSL after each one; `v2` merges to `main`
as v2.0.0 through `/release-ready`.

## 7. Open questions for the owner

1. Is the office laptop on at all times (needed for it to be the main hub)? If not answered: assume yes.
2. Tokens: one token per machine (revocable one by one, recommended) or one shared token?
3. Should the hub keep history (snapshots over time) or only the latest per machine (recommended for now)?

## 8. Not in v2

Pulling other machines' rows into local pages, notifications about other machines, automatic leader election,
acting on another machine's session from the page (open folder, diff, stop): the page shows a copyable resume
command labelled with its machine instead.

## 9. Cloud hub (separate repo, after section 6)

`claude-tracker-cloud`: a Cloudflare Worker with the same `POST /api/push` and merged page as the local hub, D1
for one row per machine, Cloudflare Access (free Zero Trust plan) for the owner's login. The owner creates the
Cloudflare account and tokens (about 30 min, steps written then). Built only if the local hub's reach (section 5)
is not enough.

## 10. Added by the flow run 2026-12-12 (owner facts recorded outside this document)

Sources: HANDOFF.md section 6 (owner's choices on the demo page, 2026-12-12) and the owner's T1 result
(issue #39, comment 2026-12-12). Not new decisions.

- **Baseline is v1.10.0 + PR #45**, not v1.8.0: decision 2 means "a machine with no v2 settings behaves exactly
  like `main` at `8a54348`": sidebar filters, column header row, pins, comments, hide, clock time, all tests
  passing on Windows and WSL.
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
