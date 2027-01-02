# Changelog

## v3.4.0 (2027-01-03)

Tested on Windows 11; the whole test suite run in WSL (Ubuntu 24.04), its full run on Windows not finished at the release. A
move between two profiles was tested with real sessions; the update button with made-up releases only: this is the first
release that has it.

- New: **Update from the page.** A bar says **New software is available** with the version; **Update now** merges the
  release, runs `install`, `wsl-setup` and `selftest`, and restarts the page server. Anything that fails puts the
  version from before back, your changed files are never overwritten, and an update that did not finish is offered as
  **Finish update**. The bar says which version's files are there. **⚙ Settings > Server** has the running
  version and **Check now**; `python tracker.py update [--now]` does the same from a terminal. A release that changes
  how computers talk to each other says **Update all your computers together** and asks twice (the new file
  `link-version`). The page server now asks GitHub for the newest release every 6 hours
  (`TRACKER_UPDATE_CHECK=off` stops it). From v3.3.0 or older, update once by hand ([Update](README.md#update)).
- New: **Move to** another [profile](README.md#move-a-session-to-another-profile) on the same computer, on a session's
  opened row: it says what comes along, what stays behind, what it costs and whose account the chat will be in, copies
  the conversation, and follows it to the new session Claude Code makes, with its name, pin and comments. As for another
  computer, it is under **Moved out** and **Moved in** until accepted there (**Take back** until then), and afterwards only
  the new row can be used. The original conversation is not changed. A session you hid is refused. A session that was ever in a
  work profile goes to another computer as work. Windows only; needs two or more profiles and no session move set-up.
- Claude's tracker answers: `waiting_for_computer` is now `waiting_for`, as it can also name a profile.

## v3.3.0 (2027-01-01)

Tested on Windows 11; test suite also run in WSL (Ubuntu 24.04). Moving a session was tested in both directions between two
real laptops.

- Changed: an opened row on the sessions page is shorter. The next step (or what a move did, or the state) and the
  buttons share the first line; the moves and the folder, session ID and times are folded; **Copy session id** is a
  small copy button beside the ID; a row's comments show when it is opened, and the comment box is one line until used.
  The session name gets more room in the list.
- New: the sessions page notes its own trouble in `tracker.log`: a freeze (with the step it was in), an error of its
  script (type and line:column only) and a page that stopped asking without being closed. `selftest` shows the newest
  of the last 7 days. See README, Troubleshooting, "The page is blank or stuck".
- Fix: a session that moved in and was never started here no longer shows a "Started" time.
- Fix: the sessions page is no longer blank while the first list is read: it says so, and for how long. A list that
  is slow to build no longer holds the page up: the last one is shown, marked with its time, until the new one is
  ready. A WSL that is slow to answer no longer holds up the Windows rows. A build over 5 s is noted in `tracker.log`.
- New: with a hub, a session moved out shows under **Moved in** on the other computer at once (**On its way from**),
  before the synced folder has it. **Move in** can be pressed right away: it waits for the files, and after 10 minutes
  says that the sync program may be paused. A hub now also receives, while a move waits, the offer's ID, the session's
  IDs and name, the sending computer's name, the receiving computer's ID and the time; never for a session you hid or do
  not send to hubs. Update the hub as well: an older one accepts the list and tells nobody.
- New: **Check now** on every row that waits: it reads the synced folder at once and says what has arrived, or, on the
  sending computer, whether Windows says it is uploaded.
- Fix: a moved session is listed once on **All machines** and in Claude's answers, on the computer that has it.
- Removed: `/done`, which did the same as `/close`. Run `install` (and `wsl-setup`) again: it deletes the installed
  `done.md` when the tracker wrote it. A `done.md` in your own commands folder is no longer used.
- Fix: a session that was parked or closed arrives on the other computer with that mark, its time and the comment given
  to `/park` or `/close`.
- New: on a row that is moving out, **type /exit in its window** and the countdown stand out in colour.
- Fix: a session keeps one name on its row, under **Moved out**, under **Moved in**, in `session-check` and on the
  other computer: the name you gave it, else the title Claude Code made for it, else its folder's name. `/park` and
  `/close` keep that title too.
- New: in a terminal, `selftest` colours its status words: OK green, INFO yellow, WARN amber, FAIL red
  (`NO_COLOR` turns this off). The last hook error is now a `WARN` line (before: `INFO`).
- New: an aborted session (it never exited: crash, restart or closed window) has a red dot, also when it was parked or
  done, and **🔴 Aborted** under **Views** lists them from every group. Point at a dot to read what its colour means.
- New: **Park (stale)** and **Done (stale)** say that you typed something after the last `/park` or `/close`.
- Fix: a window with no conversation (such as the `claude -r` list) is no longer listed as a session, and a session
  whose first message is not written yet shows **nothing to resume yet** instead of a command that cannot work.
- After this update the page reads your saved conversations once more (in the background), to find when you last typed.
- New, Windows: the session move settings (synced folder, projects folder, personal profiles) can be read and saved
  in **⚙ Settings** > **Session move**.
- New, Windows: a session moved to another computer is listed under **Moved out** (tick **moved out** for the accepted
  ones) with where it went under **State** and when under **Last active**, and an opened row shows its moves. The history is kept in `session-moves.jsonl`.
- New, Windows: **Move out** on a row moves the session to the computer you choose: the page server waits for `/exit`
  and two quiet minutes, then packs it, or lists every reason why not. **Take back** undoes a move nobody has accepted.
  Update the tracker on the receiving computer and open its page once, so that it can be chosen.
- New, Windows: a **Moved in** section, first in the list, shows the sessions moved out to this computer. **Move in** on
  the row waits for the files to sync, moves the session in and gives the resume command, or lists every reason why not.
- New, Windows: a session that arrived is in the list at once, with its resume command, and stays under **Moved in**
  until you start it here. Until then you can move it out again at once.
- New, Windows: **What happened?** on a moved row or a refused move, and `python tracker.py session-check`, say where
  the session is, what happened last and what to do, with the command to copy.
- Fix: a move in that was stopped after the conversation was put in place is finished by the next `session-pull`,
  **Move in** (or the page server, for one started on the page), also when you have resumed the session meanwhile
  (before: "NEWER version").

## v3.2.0 (2026-12-29)

Tested on Windows 11; test suite also run in WSL (Ubuntu 24.04). The move was tested between two simulated computers,
not yet between two real ones.

- New, Windows: move a session to another computer through a synced folder, with its history, memory and notes:
  `move-setup`, `move-out <session id>` and `session-pull` (README "Move a session to another computer"). Off until you
  run `move-setup`.
- A moved session stays pinned or hidden.

## v3.1.0 (2026-12-29)

Tested on Windows 11; test suite also run in WSL (Ubuntu 24.04).

- `/park`, `/close` and `/done` take `pin` or `hide` and a comment, for example `/close PROJ-123`.
- A hidden session now stays on its computer: not sent to a hub, not on **All machines**, not in the phone view or
  Claude's tracker answers.
- Pins and hides moved from the browser to `~/.claude/session-marks.jsonl`, which the backup includes. **After
  updating, open the sessions page once on each computer:** your old pins and hides are taken over then; until then
  hidden sessions are still sent.
- When `session-marks.jsonl` cannot be read or a line in it is damaged, nothing is sent and the page says so.
- The phone view's old screenshot is removed when a new one cannot be made and you have hidden sessions.
- Going back to v3.0.0 shows no pins or hides; they are back when you return.
- Run `python tracker.py install` (and `wsl-setup`) after updating, for the new commands.
- Fix: on a computer without WSL, `wsl-setup` no longer opens Windows' "install WSL" window; it says there is no
  such distribution and changes nothing.
- Fix: **Next step** shows the whole step when it wraps onto more lines in the HANDOFF, not only its first line.

## v3.0.0 (2026-12-28)

Tested on Windows 11; test suite also run in WSL (Ubuntu 24.04).

- **Breaking:** the built-in session commands are basic. `/park` records the session and keeps a short HANDOFF;
  `/close`, `/done`, `/can-close` and `/handoff` are short to match. No LEARN.md journal, CLAUDE.md rules or HANDOFF
  merge proposals, and no open pull request check (`gh`). Before running `install` or `wsl-setup`, read README "Update".
- New: `install --from <folder>` replaces the built-in commands and rules with your own, file by file, for every
  profile and WSL (README "Your own commands"). `selftest` says when the installed files differ from that folder.
- New: a v2 command file is kept as `*.bak-*` when v3 replaces it.
- New: `install` refuses a source folder it writes to or one with a mistyped placeholder, and warns about a command
  file that records nothing or names a fixed `tracker.py` path.

## v2.1.0 (2026-12-27)

Tested on Windows 11; test suite also run in WSL (Ubuntu 24.04).

After `git pull`, restart the server (README [Update](README.md#update)). With a hub, update the hub first, then each
sending laptop.

- New: a sending machine's hub line, in the sidebar and in Settings > Hubs, says how many sessions the hub accepted
  and when, and after a failed send how many are up to date and how many wait (new, changed, removed). The counts
  survive a restart (README "How sending works"). A list over 2 MB now says `list too large to send`.
- New: on a hub, a machine not heard for 10 minutes says how many sessions the hub holds and from what time, and one
  that comes back says what it brought (**All machines** and Settings > Hubs). WSL sessions a machine has not read
  again since its restart are said to be not listed, not removed. Nothing sent between machines changed, so a machine
  one version behind keeps working.
- Fix: **Stop server** and Ctrl+C wait, up to 15 s, for a send to a hub that is still running, and say so.
- New: the foot of the sidebar (under the title in a short window) shows the version that is running, such as
  `v2.0.1 build 14 (abc1234)` (release,
  commits since it, commit). A hub shows each machine's in **Settings > Hubs** and on **All machines**; a machine not
  yet updated shows the release heading it sends, and keeps working (README "Update").
- Fix: when one session is listed twice (a copy in WSL and one in a Windows profile), each row now opens on its own:
  one click opens the second row while the first is open, and its **Add comment** button takes one click.
- New: a saved index, `~/.claude/tracker-index.db` (README "The saved index"). A restarted page server reads only
  what was added to conversations since, and shows the artifact links at once.
- Artifact links and titles of conversations Claude Code has deleted now stay on their rows. With a backup, they are
  also written to `machines/<id>/tracker-links.json` in your private backup repo (no conversation text, no paths).
- On the first start the page no longer waits for large conversations: the **Artifacts** heading shows
  `reading n of m` while they are read.
- Page: the top row's ticks and Settings sit together at the right edge, with no gap between them.
- Page: **Sync now** is also in Settings > Hubs, beside **Leave hub**. The sidebar's result reads `sent just now`.
- Page: the sidebar's hub line and its buttons appear and go as soon as you join or leave a hub.
- Hub: Settings > Hubs > Machines shows each machine's session count and its latest contact (no longer up to a minute
  behind), with a **Refresh** button. A hub cannot ask a machine to send; press **Sync now** on that machine.
- Security: a hub now proves it holds the pairing before a laptop sends its token or session list. Before, both went to
  whatever answered at the hub's saved name or address. No new code to type: existing pairings keep working. **Update
  the hub first, then each sending laptop**; a link is protected once both are updated (README "The hub proves
  itself").
- A sender says `not your hub` when the answerer cannot prove itself, and sends it nothing. Exception: a pairing made
  before this version, until your hub has proved it once, still sends to an answerer that replies as an older hub does.
- Join hub stores nothing when it cannot tell whether the hub does proofs; nothing is sent while
  `tracker-machine.json` cannot be read to check for an earlier proof; a proxy that closes the connection after the
  proof gets its own message (over `https://`, the same certificate at the same address is accepted again).
- New: `python tracker.py mcp`, a read-only MCP server, so Claude Code can answer "what is waiting for me?" or "what
  did I park without a handoff?" for this computer. Nothing is registered until you run the `claude mcp add` line
  (README "Ask an agent (MCP)"). It never returns comment or question text, and leaves out `exclude_areas` projects.
  A registration limited with `--profile` sees WSL sessions only with `--wsl`.
- New: on a hub, the MCP server answers for every machine that sends to it, with a `machine` filter and two new tools,
  `machines` (last contact, stale or not) and `waiting_everywhere`. It only reads what the hub saved. From another
  machine it knows which sessions ask a question, not which are blocked on a prompt (README "On a hub: all machines").
- Page: the sidebar counts follow your other choices. Each number counts the sessions that pass the ticks of every other
  section, and an option at 0 is dimmed.
- The top bar and the list are laid out the same on the main page and on **All machines**, so switching pages does not
  move them. The bar starts with this machine's name (also in the tab title) or **All machines**, and the way back reads
  **← This machine (name)**.
- **All machines** has a **⚙ Settings** button on the computer it runs on; it opens the main page with Settings open.
- Fix: the **Dismiss** question says what Dismiss does, instead of "Hide … from the list?".
- Fix: a deleted comment no longer stays on screen when one session is listed twice (a copy in WSL and one in a
  Windows profile). Adding and editing had the same fault, and one of the two rows could show the other's details.
- Fix: a comment changed in one window or tab shows in the others at once.
- Fix: ticking **🙈 Hidden** lists only the hidden rows, as **Pinned** and **Waiting for me** do, on the main page and
  on **All machines**. Before, it added them to the whole list.
- The search box finds a session by its ID or the ID's first characters, also an ID from before `/clear`, on the main
  page and on **All machines**.
- Faster: with many sessions and project folders, the first list after a server start or a few idle minutes takes less
  time. It can still take several seconds when the transcripts are large.

## v2.0.1 (2026-12-24)

- Security: from the page, a new or changed profile folder must be inside your home folder.
  Before, another account on the same computer could add a folder of its own as a profile. Listed folders you do not
  change stay. To add another folder, edit `tracker-machine.json`.
- Settings screen: the browser asks before a reload or closing the tab while typed text is not saved or a code shown once is on screen.
  After a server restart the page waits with its reload until Settings is closed or you press F5.
- Settings screen: **Retry** when the settings cannot be read.
- The mute bell (🔕) on a row changes as soon as you click it, and changes back with a message if saving fails.

## v2.0.0 (2026-12-24)

Tested on Windows 11; test suite also run in WSL (Ubuntu 24.04).

After `git pull`, follow README [Update](README.md#update), including **Coming from v1.10.0** if you use the backup.

- Page: **⚙ Settings > Projects** edits each project on a card (name, Windows or WSL, folders, mute, **Don't send to
  hubs**; a card is one line until clicked) and **Profiles** edits each profile on a row, instead of JSON. Renaming a project keeps its mute and its hub
  exclusion, and a change that would send more to a hub asks first. The JSON boxes are under **Advanced**.
- Page: **⚙ Settings** opens one screen directly, with no menu first, and its sections on the left: Display,
  Notifications, Projects, Profiles, Hubs, Server and Advanced. Settings have plain names (the name in the file is
  shown beside each), **Save** sits beside its box, the screen takes the keyboard focus, Escape closes it and a redraw
  keeps the section, the typed text and the focus (README "Settings screen").
- Page: the whole Views menu shows over the list; a hub that is not reachable says its name may point to an old
  address; **Use this browser's zone** saves the current zone name (for example `Asia/Kolkata`).
- All machines page: the copy button is no longer cut off on narrow windows.
- Profiles: with `"profiles"` set, the default folder's resume command starts with
  `Remove-Item Env:CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue; `. Before, pasting it into a PowerShell window
  after a work resume looked in the work folder and failed. Run `python tracker.py install` for the `/park` cards.
  An old Notion row whose conversation is saved in a work folder now resumes with that folder.
- Hub setup: after a join code the hub has not answered (not in time, such as a push it took and did not answer within
  10 s, or the connection dropped before the answer), no new code is offered or made until that code can no longer be
  accepted, so a late send still connects this machine. A second join code that gets no answer does not replace the
  first one's token.
- Hub: an old pairing code can no longer replace a machine while `tracker-hub-snapshots.json` cannot be read.
- Hub setup: `GET /api/setup` without the page token writes nothing to the tracker's data files and asks Windows
  nothing.
- Security: the diff command (`diff`) is now only shown in **⚙ Settings**; change it in `tracker-config.json`.
- Security: a folder name with a character the shell acts on inside double quotes (such as `$` or a backtick) is now
  written in single quotes in resume commands, so pasting one cannot run it.
- Security: `/all` shows a copy button only for a sent text that is a resume command as the tracker writes it.
- Settings: a change under **Advanced** that may send more to a hub (a shorter `exclude_areas` or `ignore`, or a
  folder taken out of an excluded project) asks first.
- Hub setup: joining again while the hub still lists this machine now says to Remove the old entry on the hub, not to
  make a new join code. A join code that was never sent is no longer reported as refused.
- Backup: the clone is always `~/.claude/tracker-backup`, also in a shell with `CLAUDE_CONFIG_DIR` set, and backup
  results go to `~/.claude/tracker.log`. If your clone is elsewhere, move it there.
- All machines page: a **← This machine** link leads back to the main page when the page is opened on this machine.
- Page: the Profiles section splits **WSL** from **No profile**; Hub setup keeps the focused button or selected code
  when it redraws; a text too long to save says so.
- `uninstall` names the file a bad profile entry is in.
- Settings: **Reset to last** and **Reset to default** keep `diff`; Reset to last also keeps `exclude_areas` and
  `ignore` as they are now (and `areas` while `exclude_areas` is in use), so a Reset never sends more to a hub.
- Security: the confirm before more is sent to a hub also sees a parent such as `C:\Users` or `/home`, and does not
  treat two users' home folders as one.
- Security: a resume command whose double-quoted text ends in a backslash is written in single quotes, and `/all`
  shows `not copyable` for a sent command it does not accept.
- Backup: without `profiles`, nothing is backed up when `CLAUDE_CONFIG_DIR` points at another folder and `~/.claude`
  holds sessions too.
- Page: the settings stay usable when reading them again fails or a confirm is cancelled; Hub setup keeps the focus
  after a button that runs a request.
- Hub setup: a join that could not connect is no longer reported as a refused code.
- Backup: a lone surrogate escape in `tracker-config.json` no longer fails it.
- Hub setup: the label box of **Make a join code** shows `Optional label, e.g. study laptop`.
- Hub: the merged page `/all` now looks and works like the main page: filters in a sidebar, a done box, a search box, a
  theme choice, column names, the Windows and Ubuntu logos, row details, Expand all and folding groups; you can
  hide and pin rows (kept in this browser only), and **Last active** switches between "2 h ago" (the default), Clock
  time and Both. It is still read-only.
- Page: the sidebar footer is two groups, the backup and the hub controls. It stays in view only in a window at least
  1236 pixels wide and 800 tall, and scrolls with the filters otherwise.
- Hubs: a push to a hub that has not accepted this machine yet carries the document with no session rows: the
  machine id, name, time zone, tracker version and an empty row list. README said before that it carried only the
  name and a heartbeat.
- Page, `python tracker.py`, `/all` and the phone view: a session that is not running and has no conversation file
  (opened and closed before its first message, an id Claude Code ended without starting it, such as `claude mcp
  list` run inside a session or a failed `claude --resume`, or a conversation Claude Code deleted after
  `cleanupPeriodDays`) is labelled **not resumable (no saved conversation)** and shows no resume command, since
  `claude --resume` cannot find it. The row is never hidden and its session id still shows. A row continued after
  `/clear` resumes the newest earlier id that has a conversation, and is labelled only when none has. A running
  session is never labelled, nor a WSL session while WSL cannot be read (README "The page").
- Page: **⚙ Settings** shows every setting of this machine's `tracker-config.json`, with its value, its
  default and when a change takes effect, and saves one key at a time; a value the tracker does not accept is refused
  with a plain message and nothing is written. Its Notifications section switches Windows notifications, each kind
  (✋ a permission prompt, ❓ a question; `notify_kinds`) and the delay, and mutes projects (Others and Others (WSL)
  included) and sessions (`notify_mute`); each session row has a 🔕 that mutes it, and a mute stays on the row after
  `/clear`. These settings are per machine and never sent to a hub. **Reset to last** puts back
  `tracker-config.json.last`, the one copy the tracker keeps of the file before each change (the CLI also keeps its
  dated `.bak-<time>` copies); **Reset to default** writes the clone's `tracker-config.default.json`, keeping
  `areas`, `exclude_areas` and `ignore` while `exclude_areas` or `ignore` is in use, so a reset never sends the
  excluded projects or folders to a hub. Each asks first. Both Resets stop while tracker-config.json holds `hubs` or
  `profiles` that `tracker-machine.json` lacks. A file that does not parse is also kept as `.bak-<time>` by a Reset;
  both Resets stop while such a file names `hubs` or `profiles` that `tracker-machine.json` lacks, and Reset to
  default while it names `exclude_areas` or `ignore` (a file that is not UTF-8, such as UTF-16, counts as naming
  every key).
  `hubs` (the hub list) and `profiles` (the work profiles) now live in `tracker-machine.json`, shown in the section
  **Connections (never reset)**: moved once from `tracker-config.json` (at the next page server start, `install` or
  change of either, keeping the old file as `.bak-<time>` and `.last`), and never changed by either Reset (README
  "The page", "Notifications and the taskbar app", "Hubs (v2)").
- Page: **Change Region** (**⚙ Settings > Display**) sets this machine's time zone
  (`timezone` in `tracker-machine.json`, the value `python tracker.py machine --timezone` sets) from a list, a typed
  zone name, country or major city (`India`, `Delhi`, `Beijing`) or **Use this browser's zone**. Every time on `/` is
  shown in it, with daylight saving per date; the footer names it, and shows UTC with the reason when it is empty or
  unknown. It saves with no reload, and the next push carries it. The first page load sets it from the
  browser's zone when nobody chose one, so a Windows machine does not switch to UTC (README "This machine").
- `/all`: times are in the viewing browser's time zone, and the footer says it is the browser's, beside the hub's
  Region (`hub's Region: Asia/Singapore`); a sender's time shows with its city when its clock differs, with the full
  zone and UTC offset in the tooltip.
- Page: **⚙ Settings > Hubs** connects machines with no terminal. On the hub, **Create hub** turns hub mode on
  and restarts the page server; on the other machine, **Join hub** with the hub's computer name checks that it
  answers, adds it, starts sending at once and shows a one-line pairing code with **Copy**; pasted into **Add a
  machine** on the hub, the code adds that machine with no restart, and its sessions show on `/all` within 30 s
  (README "Hub mode", "Hubs (v2)").
- The pairing code holds a new token of the joining machine, works once and expires after 15 minutes on the hub's
  clock. A reused, expired, future-dated or malformed code is refused with a plain message. It is shown only in the
  Join hub answer, never saved or logged, and the hub keeps only the token's SHA-256.
- Hub setup on a hub shows the name to type, the `Test-NetConnection` check for the other machine and, on Windows,
  one firewall line (a named security product, or the `install-hub.ps1` command), from a read-only PowerShell lookup
  of the Windows Security Center firewall products, once per server run.
- **Remove** (hub side) and **Leave hub** (sender side) do what `hub-serve --remove-machine` and `hub --remove` do,
  either way round. **Stop being a hub** clears the hub flag. Hub mode is now on when `tracker-hub.json` has the hub
  flag (`"hub": true`, written by Create hub) or lists a machine, and `hub-serve` then shows
  `Hub mode: on (no machine added yet)` for a hub with no machine.
- While a join waits, Hub setup shows the Waiting line, then Sending. A code the hub has not accepted when it expires
  removes that hub and its token again and offers **Make a new code**. `tracker-machine.json` keeps the waiting join
  under `hub_pending` (never the token), so a restart keeps it.
- First start: a brand-new install asks once, **Just this machine**, **Create hub** or **Join hub**. The answer is kept
  as `setup_choice` in `tracker-machine.json`, which also records `new_install` when it is created.
- The other direction: on the hub, **Make a join code** shows the computer name, its IPv4 addresses, the port, a
  one-time join code and one line holding all of them, each with Copy. Pasted into **Join hub** (the whole line, or an
  address and the code in the Join code box), it checks the token with one push, then stores the hub and token and
  sends at once, with nothing to paste back. The code works once, within 15 minutes on the hub's clock; pending codes
  are listed with **Cancel**; the hub keeps only the token's SHA-256 in `tracker-hub.json`; an expired code is refused
  and removed.
- `install-hub.ps1`: when another security product runs the firewall (the new rule reads back as not enforced,
  `CategoryDisabled`), it names the product, prints the `Test-NetConnection` check for the other machine and
  carries on instead of stopping with the policy message. Any other failed read-back still stops.
- Page: the Project section, when split into Windows and WSL, is left-aligned like the other sidebar sections
  (it was centred).
- Profiles: a `"profiles"` list (in `tracker-machine.json`, see the Settings bullet above) names several Claude Code config folders (for example
  personal and work). The list, the page, notifications and "asks you" read every profile folder, and rows carry
  their profile label. Without `"profiles"` nothing changes. With profiles, the shared settings and data
  (`tracker-config.json`, `tracker-wsl.json`, old Notion rows, comments) are always read from `~/.claude`, also
  from a work session, and "last hook error" shows the newest error of any profile, after its label.
- Page: Machines and Profiles sections in the sidebar and the profile label in the Where column
  (Machine · profile), shown only with more than one profile. Dismiss writes into the row's own folder.
- A work row's resume command starts with `$env:CLAUDE_CONFIG_DIR = "<folder>"; `, on the page and on the
  `/park` card of that profile.
- `tracker-machine.json` holds this machine's id, label and time zone. It is created once by the page server,
  `install` or `python tracker.py machine`, and its id never changes; a backup keeps only its safe part, as
  `machine-settings.json` (see the Backup bullet below);
  `python tracker.py machine --label` / `--timezone` change the label and the time zone.
- `install` sets up every profile folder; `install --profile <label>` sets up one. The new
  `python tracker.py uninstall` removes the hook and the session commands again and keeps your data. `selftest`
  checks each profile and prints one line about the machine file.
- `python tracker.py areas --suggest` (and `--write`) counts the sessions of every profile, also when run from a
  work session, and `--write` keeps your other settings.
- Hubs (README "Hubs (v2)"): `"hubs"` (in `tracker-machine.json`, see the Settings bullet above) lists where this machine sends its sessions; each
  hub's token is kept only in `tracker-machine.json` under `"hub_tokens"`. `python tracker.py hub` lists them
  (tokens masked), `python tracker.py hub --add <url> --token <token>` adds one and `hub --remove <url>` removes one.
- The page server sends this machine's sessions to each hub with a token: at start, when the list changed (checked
  every 30 s), and a heartbeat every 5 minutes otherwise. With no hub nothing is sent. Never sent: comment text
  (only their number), the diff button's repo data, old Notion rows, and sessions the page does not show by
  default, such as headless runs.
- The push thread starts when a hub has a token when the page server starts, or when Join hub on the page stores one;
  while it runs, hub changes apply within 30 s. A hub added with `hub --add` while no push thread runs still needs
  Restart server (Sync now uses it at once).
- WSL sessions are read only while the page, with its WSL box ticked, asked in the last 3 minutes; otherwise they
  are sent as last read. Right after a start or Restart server no WSL rows are sent until the page asks again.
- Page: **Sync now** (answers within 12 s of the click, the time to build the list included; a slower build
  finishes in the background, is not sent by that click, and a second click meanwhile answers busy) and one
  status line per hub (last contact,
  not reachable, no token, or the error, such as `snapshot failed, see tracker.log` or `token not sendable`) in
  the sidebar footer, shown only when hubs are configured. `tracker.log` gets `push: <host>: <error>[: <detail>]`
  once per distinct error per hub until it accepts a send again, and `push: snapshot failed: <repr>`.
- `"exclude_areas"` in `tracker-config.json` keeps the sessions of those project areas off every hub. Each send
  takes the hub list, the areas and `exclude_areas` from one read of the file. A `tracker-config.json` that is
  missing or cannot be read (also a blank one) during a send stops all sending, as
  `tracker-config.json is missing, so exclude_areas cannot be applied` (or `... cannot be read, ...`, logged once),
  and keeps each hub's push state.
- `areas --suggest --write` writes `tracker-config.json` through a temp file, so it is never seen half-written.
- README: the tracker now promises no network unless you configure a hub.
- Hub mode (README "Hub mode"): this machine can collect the session lists of your other machines.
  `python tracker.py hub-serve --add-machine <label>` adds one and prints its token once, inside the command to run on
  that machine; `hub-serve --remove-machine <label>` removes one; `hub-serve` lists them, never with a token. The
  tokens' SHA-256 hashes and the viewer key are in `tracker-hub.json`, the received lists in
  `tracker-hub-snapshots.json`.
- The page server listens on the network only in hub mode, which is decided when it starts (Restart server applies a
  change). Other machines then reach only `POST /api/push` and, with the viewer key, `/all` and `/api/all`; everything
  else answers them 403. Without hub mode nothing changes.
- New read-only page `/all` in hub mode: the sessions of every machine, this one's first, with a Machines filter, the
  "asks you" badge and Copy resume. A machine with no contact for 10 minutes is greyed. From another machine it needs
  the viewer key: `hub-serve --viewer-key` prints it with the link, and `--viewer-key --new` replaces it, which refuses
  the old key and every browser that used it.
- A hub answers a push with 200 (stored), 204 (unchanged heartbeat), 400 (bad body), 401 (unknown token, logged once
  per address per hour), 403 (the token is bound to another machine), 409 (send the full list), 413 (above 2 MB) or
  503 (the token's first binding could not be written).
- A machine whose `tracker-machine.json` is a copy of the hub's is refused (403, `same machine id as this hub`, one
  line per hour in `tracker.log`), because `/all` could not show it. Its Check connection and status line say so; the
  fix is in README, Troubleshooting.
- `hub-serve` and the page server change `tracker-hub.json` one at a time (a lock on `tracker-hub.lock`), so a removed
  machine stays removed. `hub-serve` says when it could not get the lock within 5 s, and then changes nothing.
- Limits for requests from the network: 64 KB of headers within 15 s, 60 s for a whole request, 8 at once from one
  address and 32 in all. A push's token is checked before its body is read, and the body of a refused push is not kept.
- When `exclude_areas` or `ignore` hid rows and `tracker-config.json` is now missing, blank or broken, `/all` shows
  none of this machine's rows and says why, also after a restart (`tracker-hub-exclude.txt` remembers it).
- Windows: the page server takes its port exclusively, so a server started before hub mode was turned on and one
  started after it cannot run side by side.
- `hub-serve --viewer-key` prints a viewer key only when the page server takes it; for a hand-typed key that a cookie
  cannot hold it says to run `--viewer-key --new`.
- `/all` offers no Copy resume for a command with a control character or a line break in it, and says so on the row.
- `/all`: the State column shows its whole text at every window width, on two lines where it does not fit on one.
- A hub that answers a heartbeat with 409 gets the full list at the next send, and no error is shown.
- Page: **Check connection** next to Sync now tests each hub and its token (`reachable, token ok`,
  `token refused (HTTP 401)`, `not reachable`); in hub mode an All machines link opens `/all`, and a note says when a
  hub mode change waits for Restart server.
- Rows sent to a hub carry `asks`, whether the session asks you something: yes or no, never the question. This changes
  every list once, so each hub gets one full list after the update.
- Hub mode: `install-hub.ps1` (Windows, as administrator) adds the hub's firewall rule `claude-tracker-hub` (inbound
  TCP on the hub's port or `-Port`, Domain and Private networks only), adds machines with `-AddMachine`, and warns
  when a network is Public. `-Remove` removes the rule. `hub-serve --add-machine` and `uninstall` now point to it
  instead of printing firewall commands.
- Backup (README "Back up"): each machine backs up into its own folder `machines/<id>/` of the backup repo: the
  session files of every configured profile (other profiles under `profiles/`), the WSL files under `wsl/`, the row
  comments, the old Notion rows, the tracker's own settings from `tracker-config.json` (never its `hubs` or
  `profiles`, which may hold a hub login before the one-time move; a file that cannot be read or does not parse as
  UTF-8 JSON, such as a UTF-16 one, is not copied, with a note) and `machine-settings.json` (the id, label, time zone, `hubs` and `profiles`; never a token, a join code,
  `hub_pending` or anything from `tracker-hub.json`). A machine with no id yet is refused with
  `backup failed: this machine has no id yet ...`, and the backup never creates the machine file.
- Backup: the phone view is per machine (`machines/<id>/README.md`), and its screenshot lives on the branch
  `phone-view-<id>`, which keeps only the latest one, so the repo no longer grows by one image per changed day. The
  top `README.md` lists the machines with their labels; one that claude-tracker did not write is left alone.
- Backup: several machines can share one backup repo. A push refused because another machine pushed first is rebased
  and pushed once more, never forced; when both changed the same file the run fails once and the next backup writes
  the files again. Every machine backs up to one branch: a fresh clone of an empty repo takes the repo's branch, or
  `main` when it has none, never its own git's default name. One backup runs at a time per clone, and git lock files
  older than 4 minutes or a rebase left by a killed run are undone first; a younger lock file is left alone and the
  run fails naming it (README Troubleshooting). The backup's git runs its automatic gc in the foreground
  (`gc.autoDetach=false`), so no git it started outlives the run.
- Backup: files an earlier version wrote at the top of the backup repo are left as they are. The new restore steps
  copy from `machines\<id>\` and never copy `machine-settings.json` onto another laptop (only back onto the same
  machine, as `tracker-machine.json`).
- `install-backup-task.ps1`: the daily backup task may now run for 10 minutes (it was 5); re-run
  `install-backup-task.ps1` to get it.

## v1.10.0 (2026-12-12)

Tested on Windows 11; test suite also run in WSL (Ubuntu 24.04).

- Page: the filters moved from the top of the page into a sidebar on the left (#43): Views (✋ Waiting for me,
  📌 Pinned, 🙈 Hidden), State (the groups), Where (Windows / WSL) and Project (areas). They work as before (tick
  boxes, **All**); in a window narrower than about 1030 pixels the sidebar sits above the list. The **⋯** after
  VIEWS opens ❓ patterns, Unpin all and Unhide all (#44). The last backup and **Back up now** stay in view at the
  bottom of the sidebar.
- Page: one **⚙ Settings ▾** menu replaces the Light / System / Dark switch and **Server ▾**: Theme, Last active,
  Restart server and Stop server (#43, #44).
- Page: press **/** or **Ctrl+E** to jump to the search box, **Esc** to clear it (#43).
- Page: column names above each group's rows: Session, Where, State, Project, Last active, Tasks, Cost, Artifacts
  (#44). In the Project column ⧉ before the folder copies the resume command (not while the session runs);
  Artifacts shows ↗ and a count.
- Page: hide a row with 🙈 after its name, or **Hide** in its details (#44). Hidden rows are kept in this browser
  and leave the list, counts and totals; tick **🙈 Hidden** to see them, greyed. It only hides them on this screen.
- Page: Last active can show how long ago, the clock time, or both: click the column name, or Settings (#44).
- Page: **Expand all** and **Collapse all** are one button (#44).
- Page: the "Last backup ..." text links to the backup repo's page, built from the backup clone's `origin`
  address (SSH addresses become their `https://` page; a login in the address is never shown) (#42).
- README: how to go back to a release's look (`git checkout v1.10.0`, then Restart server).
- Page: no list column is cut off at laptop widths any more: from about 1253 to 1464 pixels wide Where and Tasks
  drop out (they still show in a wider window), and the narrower layouts start earlier (release review).

## v1.9.0 (2026-12-12)

Tested on Windows 11; test suite also run in WSL (Ubuntu 24.04).

- Page: pin a row with the 📌 before its name to show it first in its group; a "📌 Pinned" chip shows only
  pinned rows and "Unpin all" clears them. Pins are kept in the browser, not on the server (#40).
  A pin stays on its row after `/clear` (the row takes a new session ID).
- Page: comments on session rows (💬) (#41). Expand a row and click **💬 Add comment**; Enter adds it
  (Shift+Enter for a new line). Each comment has **edit** and **delete** links (delete asks first); a row with
  comments shows a **💬 N** bubble, and the search box finds words in them. Comments are kept by the page server
  in `~/.claude/tracker-comments.json` and stay on the row after `/clear`; the backup copies that file, and the
  phone view shows only the **💬 N** count, never the text.
- Page: an expanded row whose folder holds several repos shows one **Show diff ▾ n** button with the same menu
  as the row's **diff ▾ n**, instead of one button per repo (#41).

## v1.8.0 (2026-12-10)

Tested on Windows 11; test suite also run in WSL (Ubuntu 24.04).

- Backup: each backup also writes a phone view into the backup repo: `README.md` showing a dark screenshot
  (`phone-view.png`, made by Microsoft Edge running hidden) and then the same rows as tables, so the GitHub app on
  a phone shows your Running and Parked sessions (#34). Ended and done sessions and the old Notion rows stay in
  the data files only. If you already back up, the phone view starts with your next backup and includes each
  session's next step and resume command; to keep it out, put your own `README.md` in the backup repo (README,
  "Back up (optional)").
- Page: artifacts published with the claude-artifacts MCP server's tools (`publish_files`, `publish_version`,
  `edit_version`) now show on the session's row, as those from Claude's own artifact tool did; a page the same
  session deleted with `delete_artifact` drops off again. Before, a session that published only that way showed
  none.
- Page: a small copy button beside each artifact link in a row's details copies the link.

## v1.7.0 (2026-12-10)

Tested on Windows 11; test suite also run in WSL (Ubuntu 24.04).

- Page: a Light / System / Dark switch in the header, beside the done / headless checkboxes (and WSL, when set
  up). System, the default and how the page behaved until now, follows the browser's light/dark mode, which by
  default is the Windows setting. Light or Dark is saved in this browser only (clearing site data resets it to
  System) and applied before the page first draws. Checkboxes and scrollbars now follow the theme too.
- Page: the expand arrow is a drawn chevron that turns smoothly, and a row's details slide open and closed at
  the same speed (no animation when Windows Settings > Accessibility > Visual effects > Animation effects is off).
  Redrawing a long list stays as fast as before, and a click right after a row opens or closes is not dropped.

## v1.6.1 (2026-12-10)

Tested on Windows 11.

- Page: an open row's details and buttons line up with the session name.

## v1.6.0 (2026-12-10)

Tested on Windows 11 and WSL 2 (Ubuntu 24.04).

- Fixes from the release review: **Restart server** is refused (with the reason) while a diff viewer is open,
  since a new server could not stop it or record its warnings; on a `TRACKER_PORT` other than 47321 a
  notification click opens the page on that port instead of the app; a ticked area that was removed from
  tracker-config.json no longer hides every session; without WSL the area filters show no WSL line; after a
  restart, focus in the search box delays the page's reload by 10 s at most; a URL-scheme failure is logged once.
- The test suite passes in WSL too: off Windows the page server no longer passes Windows-only
  `creationflags` (it made `/api/sessions` fail on Linux), and Windows-only tests are skipped there.
- Page layout: the header and the list share one centred column (up to 1600 px); the area filters are split
  into a Windows line and a WSL line, so same-named folders are told apart; chips with a count of 0, and the areas
  of an environment not chosen, are dimmed; a row's single diff button no longer shows a long repo name;
  the tools on the right are three rows (expand, collapse and search; done, headless and WSL; backup and Server).
- With the taskbar app installed, `sessions.cmd` and the `claude-session-tracker` Start-menu shortcut open the app window (or bring it to
  the front) instead of a browser tab; without the app they open the browser as before. Issue #24.
- Page: the **Stop server** button is now a **Server ▾** menu with **Restart server** (new POST `/api/restart`):
  the server starts a new copy of itself from the clone's current code once it has closed its port, and the open
  page or app window reloads by itself. Issue #25.
- New setting `"ask_paragraphs": N` (1-5, default 1): each of the last N paragraphs of a reply is tested for a
  question, newest first, so a question followed by a short list ("Files changed: ...") is still marked ❓; the
  panel and `asks --test` show which paragraph matched. Issue #26.
- Page: a **❓ patterns** chip opens a read-only panel with the `ask_patterns` in use, the skipped ones with the
  reason, and a box to test a reply, with the same result as `tracker.py asks --test` (new POST
  `/api/asks-test`). Issue #19.
- Notifications show the app icon and tell a prompt from a question: title `✋ <session>` or `❓ <session>`,
  then the reason or the full question (markdown marks removed, cut at a word near 120 characters, no longer
  cut short before), and the folder on its own small line. The icon is written to `toast-icon.png` in the data
  folder. Issue #18.
- A notification click opens the installed taskbar app "Claude sessions" (its window, not a browser tab); without
  the app it opens the page in the browser as before. The server registers a per-user URL scheme
  `claude-tracker:` (`HKCU\Software\Classes\claude-tracker`) that runs the new `python tracker.py open-app`,
  which finds the app's Start-menu shortcut at run time. Issue #17.
- The installed app keeps one window: a launch brings the open one to the front (`launch_handler`
  `focus-existing` in the manifest). Issue #17.
- A page left open across a server restart reloads itself once the new server answers, instead of keeping the
  "Server stopped" message and stale buttons until F5.

## v1.5.0 (2026-12-09)

- **❓ asks you**: a session that is idle after a reply ending with a question is highlighted and counted like
  one waiting on a permission prompt (until its row is clicked), and gets a notification after `notify_after` seconds (default 5).
  What counts as a question is a list of regular expressions, `ask_patterns` in `tracker-config.json`
  (default: the last paragraph ends with `?`); `python tracker.py asks [--test "<text>"]` shows the matches,
  and `selftest` names an invalid pattern. Only the end of the transcript is read, and only when it changed.
  Issue #14.
- Notification delay: `"notify_after": <seconds>` in `tracker-config.json` (default 5, `0` at once); the server
  looks every second.
- Windows notifications: the page server shows one notification when a session has been stuck on a permission
  prompt for `notify_after` seconds, default 5 (name, what it waits for, folder; a click opens the page), also with no browser open.
  Sent as an important notification, so it comes through Do not disturb once claude-session-tracker is a
  priority app. The first one registers the app name under `HKCU\Software\Classes\AppUserModelId`. Off with
  `"notify": false` in `tracker-config.json`. New file `notify.ps1`. Issue #15.
- The page is an installable app (manifest, icons, a service worker that caches nothing): pinned to the
  taskbar, its icon shows how many sessions wait while its window is open. Issue #15.

## v1.4.2 (2026-12-09)

- `/park` and `/close` (session rules B6): a learning for all projects is proposed for the right global rules
  file. When `~/.claude/CLAUDE.md` imports a `CLAUDE.md` from another folder (a stub a sync tool writes, such as
  claude-config's), the stub is never edited, also when it has drifted: the line goes to `<folder>/CLAUDE.md`, or
  `<folder>/CLAUDE.<platform>.md` for a one-platform rule, and `/config-sync` is offered afterwards where the
  user has it. Without such an import, `~/.claude/CLAUDE.md` itself, as before. A proposal still waiting for a
  yes shows on the `/park` and `/close` card, which then does not say "Safe to /exit". Issue #7.

## v1.4.1 (2026-12-08)

- Page, `/can-close`, `/handoff`: a HANDOFF item marked finished (`Done 2026-..:`, `Done:`, `**Done**`, `[x]`,
  ✅/✔, `(done)`, struck out whole), its detail lines and items under a `### Done` subheading no longer count
  as pending or show as the next step; an open `[ ]` step shows without its box. A HANDOFF that kept 7 done steps showed "11 pending"
  for 4 open items.

## v1.4.0 (2026-12-08)

- Page: each row shows the session's cost and each group heading the total of its shown rows: the cost your
  Claude Code status line shows, saved by the [status-line](https://github.com/singhrohit90/status-line) script
  v1.1.0+ to `~/.claude/session-cost/` (which `install` and `wsl-setup` now create). A session split by `/clear`
  shows the sum of its parts. Tested on Windows 11 (Chrome).

## v1.3.1 (2026-12-08)

- Page: a session's new name (`/rename`, or the name `/park` or `/close` gives) shows in place at the next
  refresh, also while you are using the list; search and the row's buttons use it. Tested on Windows 11 (Chrome).

## v1.3.0 (2026-12-08)

- Page: what a row says (status text, dot colour, pending count, live label, diff buttons) updates in place at
  once, also while you are using the list; a session that exits or parks shows it straight away.
- Page: only changes that move rows wait, and for less: while a button is pressed, text is selected, a repo menu
  is open, the pointer is on the new **N changes waiting: show** button, or the pointer is over the list or header
  and moved, scrolled or typed in the last 10 s. They show at once when the tab is hidden, when the pointer leaves
  the list, after 10 s of a still pointer, from that button, or with a search or filter change. Replaces v1.1.1's
  2-minute cap and keyboard-focus hold; keyboard focus now returns to the same button after a refresh.
- Page: a click on the list, header or warnings within half a second of them moving is dropped, with a note to
  click again; so is the first click after rows moved under a pointer that has not moved since.
- Tested on Windows 11 (Chrome).

## v1.2.0 (2026-12-08)

- Page: a **■ stop** button next to an open Windows diff (and next to an open repo in a repo menu) ends the
  diff program, so a diff of many files stops opening one tab after another. The file already in the viewer
  stays open and the viewer itself is never closed (Windows GUI programs are spared). A stopped diff
  does not check whether the repo changed while it was open and may leave the diff tool's temp copies behind;
  a git lock file it leaves (stop pressed while git still fetches) is named on the page.
  WSL diffs have no stop button (they run in a terminal tab): after one is started, the same spot shows
  "⌨ q / Ctrl+C in terminal" as a reminder until clicked or the page is reloaded. Tested on Windows 11 (Chrome, VS Code).

## v1.1.1 (2026-12-08)

- Page: a click no longer lands on a row that just moved (issue #3). The 30 s refresh waits while the pointer is
  over a row, a heading, the header or the warnings box, a button is pressed, text is selected, a repo menu is
  open or a control in the list has keyboard focus; the new list shows within a second after that, and a
  resting pointer or keyboard focus holds it for at most 2 minutes. Status labels and diff buttons keep updating
  in place meanwhile. With "Waiting for me" ticked the list still updates as soon as the waiting set changes.
- A slow diff reply, a session ending or a "waiting" change no longer rebuilds the list under the pointer; an
  older list reply can no longer replace a newer one.

Tested on Windows 11 (Chrome).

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
