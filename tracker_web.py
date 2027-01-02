"""Browser view for tracker.py: python tracker.py serve

Serves one page on http://127.0.0.1:<port> (default 47321, env TRACKER_PORT). It
binds 127.0.0.1 unless hub mode is on: tracker-hub.json has the hub flag ("hub": true, written by Hub setup > Create
hub) or lists at least one machine when the server starts (`python tracker.py hub-serve`). Then it binds 0.0.0.0, and only /api/push, /api/moves, /api/prove and the read-only /all (with /api/all, its data) are
reachable from the network: POST /api/prove, where a sender asks this hub to prove it holds their pairing before it
sends its token; POST /api/push, where other machines send their snapshots, checked by its Bearer machine
token; GET /all, the sessions of every machine, by the viewer key or the cookie it sets. Any other request from the
network is answered 403, whatever its Host header. Requests from this machine are refused with another Host header, and
their POSTs need the per-run token in the page (/api/push its machine token instead). See README "Hub mode" for
set-up, the viewer key and the firewall. GET /api/setup gives the Hub setup screen its state (hub mode, the hub flag,
this machine's name, the Test-NetConnection check, the firewall line, the machines and the pending join codes; never a
token, hash, pairing code or join code). Only a GET /api/setup with the page token settles pending joins and asks the
firewall; without it the answer has the same keys, nothing is written or started and hub.firewall is null.
POST /api/hub/create and /api/hub/stop set and clear the hub flag and then
restart like Restart server; POST /api/hub/accept adds a machine from a pairing code, only while hub mode is on;
POST /api/hub/remove removes one; POST /api/hub/code makes a join code, only while hub mode is on (this machine's
name, its IPv4 addresses, the port and a one-time token, shown once in that answer and never logged; the joining
machine's first push binds it within 15 minutes) and POST /api/hub/cancel cancels a pending one. Like every page action
they answer only this machine, the POSTs with the page token.
The page reports its own trouble with POST /api/page-trouble (a freeze its watcher worker saw, an error of its own
script, a box open, a tab hidden or closed): fixed words and numbers only, at most 5 tracker.log lines a minute, and it
does not count as "the page did something". The status poll and the list request name their page (X-Tracker-Page), and the server loop
(Server.service_actions, no thread of its own) notes a visible page that has not asked for 3 minutes and waits for no
answer (PageWatch).
Reads the same files as `tracker.py list`, plus the sessions' transcripts for the links of artifacts they
published (and, after `tracker.py wsl-setup`, the same files of one WSL user through \\wsl.localhost,
unless the page's WSL box is unticked); the only writes are the Dismiss buttons, the row comments (POST /api/comment, tracker-comments.json), diff-warnings.json (warnings from watched Windows diff runs,
until dismissed), tracker-machine.json (this machine's id, label and time zone: created once at start, after the
port is bound, in the default Claude folder when it does not exist; Join hub, Leave hub, the pending-join upkeep and
the first-run choice change its "hubs", "hub_tokens", "hub_pending" and "setup_choice"; a hub's first proof adds to
its "hub_proven";
"hubs" and "profiles" are kept in tracker-machine.json, and tracker.py moves them there from tracker-config.json once;
Change Region in Settings (POST /api/timezone, like `tracker.py machine --timezone`) changes its
"timezone", the Region, and sets its "timezone_set" (chosen)), tracker-config.json through Settings on the page (read by
GET /api/config: the file's keys, a problem line, whether tracker-config.json.last exists, the defaults and the
Connections block, refused from the network also in hub mode; POST /api/config saves or removes one key;
POST /api/notify/mute mutes or unmutes one session or one project in "notify_mute", the server adding the row's
earlier ids after /clear; POST /api/config/reset: Reset to last swaps the file with tracker-config.json.last,
Reset to default writes tracker-config.default.json and keeps the Connections; POST /api/connections saves "hubs" or
"profiles" into tracker-machine.json, never showing or changing a hub token; each change keeps the file before it as
tracker-config.json.last), Session move in Settings (GET /api/session-move reads the three stored settings, POST
/api/session-move saves them as `tracker.py move-setup` does; refused from the network also in hub mode), in hub mode
through tracker_hub the latest snapshot of each machine (tracker-hub-snapshots.json: read at start, flushed on stop and
restart), while session move is set up a thread that reads the synced folder every 5 s for the page's "Moved out" rows
and keeps the history in session-moves.jsonl (tracker_history), where Move out, Take back and Move in are jobs of a
worker thread (tracker_moving; POST /api/session-move-out, -stop, -back and -in; GET /api/status carries them and
what waits to be moved in), with two or more profiles a worker thread that moves a session from one to another
(tracker_switch; POST /api/profile-move-look, /api/profile-move and /api/profile-move-stop; GET /api/status carries
its jobs as "switches"; needs no session move), the news of a move that a hub carries (tracker_news: a thread asks each hub, POST
/api/moves, which moves wait for this computer; on a hub /api/moves answers a machine's token with its own), POST
/api/session-move-look (Check now: reads the synced folder for one row that waits), the hub file
tracker-hub.json (the hub flag, machines added or removed on the page, join codes, and the machine
a token belongs to: machine_id, through tracker_hub under the lock file tracker-hub.lock) and the
note that tracker-config.json hides rows from /all (tracker-hub-exclude.txt, own_config), and Back up now (POST
/api/backup), which runs
`tracker.py backup`: git commits and pushes to the private backup repo. Clicking a folder (POST /api/open) opens
that session's own folder in File Explorer (os.startfile); Show diff (POST /api/diff) runs the diff command (docs/diff-provider.md; default `git pushdiff`) in that
session's own folder, or in a child repo of it that the server itself found: for a Windows session it opens the
unpushed changes in VS Code or IntelliJ; for a WSL session it opens a Windows Terminal tab (wt.exe, then wsl.exe)
running it there. For both the page sends only the row (and a repo name the server checks against its
own list), never a path. The diff buttons appear only where that command is installed (checked every 5 minutes, in WSL through
wsl.exe) and not turned off in tracker-config.json. Stop diff (POST /api/diff-stop) ends an open Windows
diff run of that row's repo: the process tree this server started for it, sparing every Windows GUI program
(the viewer). On Windows a thread looks at the live status files every second and, when a session has been
blocked on a permission prompt or idle after a question for "notify_after" seconds (default NOTIFY_AFTER), shows one
Windows notification through notify.ps1 (Windows PowerShell, CREATE_NO_WINDOW); the first one registers the app name under
HKCU\\Software\\Classes\\AppUserModelId\\ClaudeTracker.Sessions, and each due one checks the per-user URL scheme
HKCU\\Software\\Classes\\claude-tracker (rewritten when missing or different), whose command `tracker.py open-app`
(open_app, a separate process) starts the installed app's Start-menu shortcut. "notify": false in tracker-config.json turns this off.
GET /api/sessions carries "notify" for the page (the switch, notify_kinds, notify_mute and whether this is Windows); it
is never pushed.
It reads WSL only while the page's WSL box is ticked. The page is also an installable app (manifest, icons and a
service worker that caches nothing), whose taskbar icon shows how many sessions wait. Showing the page at start
(serve without --no-browser) starts that app's Start-menu shortcut when it is installed, else opens the browser
(show_page). Restart server on the page (POST /api/restart) starts one new `tracker.py serve --no-browser` after
this server has closed its port (restart_self, CREATE_NO_WINDOW, never detached). With hubs configured ("hubs" in
tracker-machine.json, or in tracker-config.json until the one-time move) and a token for a hub in tracker-machine.json
("hub_tokens"), the page server sends this
machine's snapshot to each such hub: a push thread, started at server start when a hub has a token here, or later
when Join hub (POST /api/hub/join) stores one (one per server run), on every OS, and joined before a restart, sends it at start, when it changed (checked every 30 s) and as a small heartbeat every 5 minutes,
and Sync now (POST /api/sync) sends it at once. Check connection (POST /api/check) sends each such hub a heartbeat (the
whole snapshot where the hub has none or an old one) and answers one line per hub within 12 s. GET /api/sessions then carries each hub's status ("hubs": host, last
contact, error and the token flag, never the URL or the token; also the sent and waiting counts), and GET /api/status,
the page's fast poll, carries the same list. Every such send goes through tracker_push.post to
that hub's URL and to nothing else, except that Join hub first sends one request through tracker_push.probe_hub to the
address the owner typed (a throwaway token, the body {}: no machine data). POST /api/hub/join stores the hub, a new
token and the pending join ("hub_pending" in tracker-machine.json: the creation time of the code, never the token) and
answers the pairing code, which no other answer, file or log line holds; every push tick, and every GET /api/setup
with the page token, clear the pending join once the hub accepts the token, and remove the hub and its token after the
hub's 401 past the code's 15 minutes plus the 2-minute clock allowance. Join hub also takes a join code made by the hub
(the whole line, or the hub's address and the code): it probes the line's addresses at once, sends one check push with
that token before it stores anything, and then stores the hub and token with no pending join and no code to paste back.
A join code whose check got no answer is stored as a waiting join instead, and while that code may still be accepted
(the 15 minutes plus the 2-minute allowance) GET /api/setup marks the hub "new_code" false and Join hub by its address
is refused, so no new code replaces the token that send carries; Leave hub stays. POST /api/hub/leave
removes a hub like `tracker.py hub --remove`; POST /api/setup-choice records the first-run choice ("setup_choice"),
which /api/sessions offers ("first_run") on a new install's first start until it is answered. GET /api/sessions and GET /api/setup carry the Region as stored ("timezone", "" when
there is none) and "timezone_set" (true only when a person, or the one seed, chose it); POST /api/timezone writes it
after tracker.valid_timezone accepts the name, never creates the file, needs the page token like every page action,
and with "seed": true writes only while the Region was not chosen (409 otherwise), which the page uses once on its
first load. With no tokened hub (and
no Join hub since the server started) there is no push thread and no connection. Nothing else
calls out, starts or ends a process, except one read-only firewall product query (Windows PowerShell, Security Center,
through tracker.firewall_line), run at most once per server run when the Hub setup screen of a hub is read with the
page token. Runs until log-off or the page's Stop server button (POST /api/stop). If a tracker page is already
running on the port, it just shows the page and exits.
"""
import base64
import contextlib
import datetime as dt
import hashlib
import io
import ipaddress
import itertools
import json
import os
import pathlib
import posixpath
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import tracker as t
import tracker_history
import tracker_move
import tracker_moving
import tracker_news
import tracker_pagelist
import tracker_push as tp
import tracker_snapshot as ts
import tracker_hub as th
import tracker_update as tu
import tracker_update_helper as h

DEFAULT_PORT = 47321
SETUP_ALREADY_HUB = "This machine is already a hub."
SETUP_CODE_NOT_HUB = ("Only a hub makes a join code: press Create hub on this machine first (if you just did, wait "
                      "for the restart).")
SETUP_CODE_MADE = ("Paste the line into Join hub on the joining machine (or type one of these addresses there and paste "
                   "the code): it starts sending at once, with nothing to paste back here. The code works once, "
                   f"within {th.PAIR_CODE_TTL // 60} minutes.")
SETUP_NOT_HUB = "This machine is not a hub."
SETUP_STAYS_ON = "Hub mode stays on while machines are listed here: Remove them to stop being a hub."
SETUP_CODE_CANCELLED = "Join code cancelled: it no longer works."
SETUP_NO_CODE = "No such join code: it was used, cancelled or has expired."
SETUP_NO_ADDRESS = ("This machine has no name or IPv4 address another machine could use: check its network "
                    "connection, then try again.")
SETUP_ACCEPT_NOT_HUB = ("Only a hub accepts a pairing code: press Create hub on this machine first (if you just did, "
                        "wait for the restart), then paste the code again.")
SETUP_TURN_OFF = " Restart the page server (Settings > Server > Restart server) to turn hub mode off."
SETUP_ERROR = "error, see tracker.log"
REGION_BAD_BODY = 'The request must be {"timezone": "<Area/City or UTC>"}.'
# the Settings routes' bad-body answers (05.1-04): fixed texts that quote nothing from the request
CONFIG_BAD_BODY = ('The request must be {"key": "<setting>", "value": <JSON>} or {"key": "<setting>", "remove": '
                   'true}, at most 10,000 bytes; nothing saved.')
MUTE_BAD_BODY = ('The request must be {"session": "<id>", "muted": true or false} or {"area": {"env": "windows" or '
                 '"wsl", "name": "<project>"}, "muted": true or false}; nothing saved.')
RESET_BAD_BODY = 'The request must be {"to": "last"} or {"to": "default"}; nothing changed.'
CONN_BAD_BODY = ('The request must be {"key": "hubs" or "profiles", "value": <JSON list>}, at most 10,000 bytes; '
                 'nothing saved.')
MOVE_BAD_BODY = ('The request must be {"folder": "<full path>", "projects": "<full path>", "personal": ["<label>"]}, '
                 'each one optional, at most 10,000 bytes; nothing saved.')
MOVE_EMPTY = "The synced folder and the projects folder cannot be empty; nothing saved."
MOVE_OUTSIDE = ("The page takes only a folder inside your home folder; nothing saved. For another one, run "
                "python tracker.py move-setup {option} \"<folder>\" in a terminal.")
MOVE_NOT_WINDOWS = "Session move works on Windows only; nothing saved."
REGION_SET = "Region set to {zone}."
REGION_SAME = "Region is already {zone}."
REGION_CHOSEN = "The Region was already chosen, so this browser's zone was not saved."
SETUP_BAD_ADDRESS = "Not a hub address: type the computer name that Hub setup on the hub shows, or http://<name>:<port>."
SETUP_NO_MACHINE = ("This machine has no usable tracker-machine.json: restart the page server (Settings > Server > Restart "
                    "server), then try again.")
SETUP_PROBE_PROBLEM = ("Cannot use {host} as a hub ({line}): check the name, that Hub setup on that machine says it "
                       "is a hub, and run the check it shows. Nothing was stored.")
SETUP_CHECK_FAILED = ("Could not check whether {host} can prove itself, so nothing was stored: try Join hub again in "
                      "a moment.")
SETUP_ALREADY_SENDING = "Already sending to {host}: Leave hub first."
SETUP_CODE_MESSAGE = ("Copy this code and paste it into Add a machine on {host} (Settings > Hubs) within "
                      "{minutes} minutes.")
SETUP_LEFT = "Left {host}: this machine no longer sends to it."
SETUP_NOT_SENDING = "This machine does not send to {host}."
SETUP_JOINED = "Sending to {host}: this machine's sessions are on its /all now and are sent every {every} seconds."
SETUP_CODE_SLOW = ("{host} has not answered yet. This machine keeps trying and Hub setup shows it as waiting: if the "
                   "join code was meant for it, it connects by itself; otherwise press Leave hub.")
SETUP_CODE_ON_ITS_WAY = ("The join code for {host} may still be on its way, so no new code is made yet. Wait for {host} "
                         "to accept it, or for the code to expire.")
SETUP_CODE_REFUSED = ("{host} did not accept this join code ({line}): make a new join code on the hub and try again. "
                      "Nothing was stored.")
SETUP_STILL_LISTED = ("{host} still lists this machine: on the hub, Remove its old entry (Settings, Hubs), then join "
                      "again with this code, or with a new one if it has expired. Nothing was stored.")
SETUP_NOT_SENT = "The join code was not sent: {line}. Nothing was stored."
RESTART_BUSY = {"error": "close the open diff viewer first (or press \u25a0 stop), then restart"}
PORT = int(os.environ.get("TRACKER_PORT") or DEFAULT_PORT)
TOKEN = secrets.token_urlsafe(16)
RUN = secrets.token_hex(8)   # names this server run (not a secret): a page from an earlier run reloads itself
PUSH = tp.PushState()   # the hubs' push state of this server process: a restart (a new process) starts empty
HUB = th.Hub()          # what other machines pushed here (hub mode); reads nothing until it is loaded
HUB_ON = False          # hub mode, decided once when the server starts: the bind address and the network routes
FIRST_RUN = False       # True while a brand-new install's first run offers the setup choice (set per run in _serve)
_pusher = {"thread": None, "stop": None}   # this run's push thread and its stop Event (replaced by each _serve)
_pusher_lock = threading.Lock()
_upkeep_lock = threading.Lock()   # pending_upkeep runs one call at a time (the push thread and a page GET)
_upkeep_seen = set()              # pending_upkeep's log-once memory
_NOREF = (("Referrer-Policy", "no-referrer"),)   # on every /all and /api/all answer: the address may hold ?key=
_NET_TIMEOUT = 60       # seconds a socket read or write may take while hub mode is on: an idle client is dropped
# Limits for a network client (never for one on this machine). A sender gives up on its own after 10 s without progress
# (tracker_push.REQUEST_TIMEOUT); a full 2 MB push inside _READ_TIME needs 35 KB/s.
_HEAD_TIME = 15         # seconds until the request line and the headers are in, however slowly they arrive
_READ_TIME = 60         # seconds until the whole request is in, counted from the connection
_HEAD_MAX = 65536       # bytes of request line and headers
_NET_MAX = 32           # network requests served at once, each with one thread and at most one push body (64 MB in all)
_NET_MAX_ADDR = 8       # of those from one address, so one laptop cannot keep the others out
_net_open = {}          # client address -> its network requests being served
_net_lock = threading.Lock()   # guards _net_open
_HUB_JOIN = 5           # seconds a closing server waits for pushes still being received
MOVES_JOIN = 2          # seconds a closing server waits for the reader of the session moves
MOVES = tracker_history.History()   # the lines that reader keeps; start_moves replaces it
MOVING = tracker_moving.Jobs()      # the Move out and Take back jobs; start_moves replaces it
SWITCHING = None                    # the moves between profiles (tracker_switch); start_switches makes it
NEWS = tracker_news.Poller()        # what the hubs tell about moves to this computer
SLOW_NOTE = tracker_pagelist.SlowNote()
_changes = itertools.count(1)       # numbers for Server.changed: something the page lists may be different now
MOVE_BUSY = {"error": "a session is being moved: wait until that is done, then try again"}
CHECK_WAIT = 15     # seconds "What happened?" waits for the synced folder
CHECK_SLOW = "the synced folder is answering slowly: try again in a moment"
MOVE_OFF = "session move is not set up here (Settings > Session move)"
SWITCH_OFF = "this needs two or more profiles in the settings"
SWITCH_BUSY = {"error": "a session is being copied to another profile: wait until that is done, then try again"}
UPDATE_BUSY = {"error": "an update is running: wait until it is done"}
UPDATES = None                        # this run's releases and updates (tracker_update.Updater); _serve makes it
_update_press = threading.Lock()      # two presses of Update now are one update
_FROZEN = {}                          # the page files as they were, while an update changes them
UPDATE_BODY = 'The request must be {"do": "check", "now", "now-all" or "later"}.'
_hub_state = {"busy": 0, "closed": False}   # pushes inside HUB.receive; closed: no more are let in
_hub_cv = threading.Condition()             # guards _hub_state


def iso(v):
    return v.isoformat() if isinstance(v, dt.datetime) else None


def _sort_groups(groups):
    """snapshot()'s order of each group, in place: newest first by the group's own time (shared with push_doc)."""
    for k in groups:
        field = {"running": "start", "parked": "marked", "done": "marked"}.get(k, "end")
        groups[k].sort(key=lambda i: i[field] or i["start"] or "", reverse=True)


def snapshot(show_all=False, wsl=True, local=True):
    """_snapshot() without waiting for large transcripts not read yet (t.deferring): their links come later."""
    with t.deferring():
        return _snapshot(show_all, wsl, local)


def _snapshot(show_all, wsl, local):
    """The page's data. local=False (the push) leaves out this machine's folder data: every item gets "repos" []
    and "diff" [], "diff_warnings" is [], and no diff or folder helper is called. "hubs" only when hubs are
    configured (D-24)."""
    rows, legacy, bad = t.collect(show_all=True, wsl=wsl)
    by_id = {r["id"]: r for r in rows}
    with t.timed("comments"):
        notes = read_comments()
    if local:
        cfg, memo, cmd, warns = t.wsl_config(), {}, diff_command(), diff_warnings()
    else:
        cfg, memo, cmd, warns = t.wsl_config(), {}, None, []

    def runs(local_dir_, rp):
        with t.timed("folders/Git"):
            return runs_of(local_dir_, rp, warns) if local else []

    def repos(cwd, host):
        """Diff buttons for a folder, worked out once per distinct folder per refresh (WSL stats are slow);
        none when the diff command is not installed for that host or is turned off."""
        if not local:
            return []
        if (cwd, host) not in memo:
            with t.timed("wsl" if host == "wsl" else "folders/Git"):
                memo[(cwd, host)] = repos_cached(local_dir(cwd, host, cfg)) \
                    if cwd and diff_installed(host, cfg, cmd) else []
        return memo[(cwd, host)]
    groups = {"running": [], "parked": [], "notparked": [], "done": []}
    for r in rows:
        if (r["hidden"] or r["entrypoint"] not in ("", "cli")) and not show_all:
            continue
        h = r.get("handoff") or {}
        with t.timed("wsl" if r["host"] == "wsl" else "transcripts"):
            sources = t.artifact_sources(by_id, r)
            typed = t.last_typed(sources)
            links = t.artifacts_of(sources)
        item = {"kind": "session", "id": r["id"], "name": r["name"], "cwd": r["cwd"], "state": r["state"],
                "start": iso(r["start"]), "end": iso(r["end"]), "marked": iso(r["intent_at"]),
                "end_reason": r["end_reason"], "mark": r["intent"], "next": h.get("next", ""), "pending": h.get("pending"),
                "handoff": h.get("file", ""), "resume": t.resume_cmd(r),
                # RES-01: no transcript, so no resume command ("resume" is ""); the page shows t.NO_CONVERSATION
                "no_conversation": bool(r.get("no_conversation")),
                "artifacts": links,
                # never exited, and typed after /park or /close; "typed": when the user last typed
                "aborted": bool(r.get("aborted")), "stale": t.is_stale(r, typed), "typed": iso(typed),
                "nothing_yet": bool(r.get("nothing_yet")),
                "headless": r["entrypoint"] not in ("", "cli"), "host": r["host"], "cost": r.get("cost"),
                # IDs it had before /clear that count on this row (not one resumed as a row of its own): pins
                # and comments made under them still show here
                "prev": list(r["owned"]),
                "comments": comments_of(notes, [r["id"]] + list(r["owned"])),
                "repos": repos(r["cwd"], r["host"]),
                "diff": runs(r["cwd"] if r["host"] != "wsl" else None, repos(r["cwd"], r["host"])),
                "earlier": t.earlier_ids(r),   # every ID it had before /clear, for the hides (tracker.is_hidden_row)
                # this machine's label and the row's profile label ("" with one source and for WSL rows); the
                # row's folder (source_dir) never leaves the server
                "machine": r.get("machine", ""), "profile": r.get("profile", "")}
        arrived = r.get("arrived")   # moved in and never started here: only then, as a hub a version behind expects
        if arrived and r["state"] != "running" and r["host"] != "wsl":
            item["arrived"] = {"from": arrived["from"], "at": iso(arrived["at"])}
        key ={"running": "running", "parked": "parked", "done": "done"}.get(r["state"], "notparked")
        groups[key].append(item)
    _sort_groups(groups)
    old = [{"kind": "legacy", "name": l.get("name"), "cwd": l.get("cwd"), "id": l.get("session_id") or "",
            "artifacts": t.artifacts_of([t.Source(t.transcript_of(l.get("session_id"), ""), None, t.legacy_id(l))]),
            "resume": t.legacy_resume(l), "batch": t.is_batch(l),
            "repos": repos(l.get("cwd") if isinstance(l.get("cwd"), str) else None, "windows"),
            "diff": runs(l.get("cwd") if isinstance(l.get("cwd"), str) else None,
                         repos(l.get("cwd") if isinstance(l.get("cwd"), str) else None, "windows"))}
           for l in legacy]
    sources, _ = t.profiles()
    out = {"generated": t.stamp(), "run": RUN, "groups": groups, "legacy": [o for o in old if not o["batch"]],
           "batch": [o for o in old if o["batch"]], "bad_lines": bad, "last_error": t.last_error(),
           "backup": t.last_backup(), "wsl": t.wsl_config() is not None, "areas": areas(),
           "version": ts.tracker_version(),
           "diff_warnings": warns, "machine": t.machine_label(),   # reads the machine file, never creates it
           # the profile labels in config order, only when two or more folders are read
           "profiles": [s["label"] for s in sources] if len(sources) > 1 else []}
    damaged = t.read_switches()[1]
    if damaged:   # said on the page and logged for a send; a send takes only rows, so it is never sent
        out["switches_problem"] = damaged
    if local:   # the page's pins and hides; never in a send, which takes only rows
        try:
            bad = []
            state = t.mark_state(t.read_marks(wsl=wsl, bad=bad))
            out["marks"] = {"pins": state["pin"], "hidden": state["hide"]}
        except OSError as e:
            bad = [str(e)]
        if bad:
            out["marks_problem"] = "\n".join(bad[:5])
            t.log(f"web marks: cannot read {t.MARKS_FILE}: {bad[0]}")
    hubs = t.hub_list()
    if hubs:   # D-24: host, last contact, error and a token flag per hub; never the URL or the token
        out["hubs"] = tp.hub_status(PUSH, hubs)
    mode = th.hub_mode()
    if HUB_ON or mode:   # restart: the hub file asks for another mode than this run started with
        out["hub"] = {"on": HUB_ON, "restart": mode != HUB_ON}
    return out


_push_seen = {}              # push_doc's log-once memory
_push_wsl = {}               # D-35: {"groups": {group: [WSL snapshot items]}} of the last build that read WSL
_push_wsl_lock = threading.Lock()   # taken only by push_doc (never by snapshot(), hub_status or a request)


def _push_snap(cfg, keep=True, wsl=None):
    """The snapshot a push is made from, with the areas and "ignore" of cfg (the send's own read, not snapshot()'s).
    keep=False, for this machine's own rows on /all: without the WSL rows kept for the push, which are neither read nor changed.
    wsl: read WSL now or not (the MCP server); None: by the push's D-35 rule. Each item also gets "live", its status
    and since when (tracker.live_status), which no sender keeps."""
    fresh = time.time() - _page_wsl[0] < PAGE_WSL_FRESH if wsl is None else wsl
    snap = snapshot(False, wsl=fresh, local=False)
    status = t.live_status(wsl=fresh)
    asking = ts.asking(status)
    live = status.get("sessions") if isinstance(status, dict) else None
    live = live if isinstance(live, dict) else {}   # any other shape says nothing, as in ts.asking
    for items in snap["groups"].values():
        for i in items:
            e = live.get(i.get("id"))
            i["live"] = {"status": e.get("status"), "since": e.get("since"),
                         "owner": t._owners.get(i.get("id"))} if isinstance(e, dict) else None
            i["asks"] = i.get("id") in asking   # only this yes or no leaves the machine, never the question
    if keep:   # kept WSL rows keep the asks they were read with, so closing the page changes nothing
        groups = snap["groups"]
        if fresh:
            kept = {g: [i for i in items if i.get("host") == "wsl"] for g, items in groups.items()}
            with _push_wsl_lock:
                _push_wsl["groups"] = kept
        else:
            with _push_wsl_lock:
                kept = _push_wsl.get("groups") or {}
        merged = {g: [i for i in items if i.get("host") != "wsl"] + list(kept.get(g, []))
                  for g, items in groups.items()}
        _sort_groups(merged)
        snap["groups"] = merged
    pats = t.ignore_patterns(cfg)   # t.collect read the file by itself: it may have been missing at that moment
    if pats:
        snap["groups"] = {g: [i for i in items if not t.ignored(i.get("cwd"), pats)]
                          for g, items in snap["groups"].items()}
    # rows you hid never leave: the push, this hub's own block on /all and the MCP answers are all made from here
    snap["groups"], snap["user_hidden"], unread, unsure = t.may_leave(snap["groups"], wsl=fresh)
    if keep and (unread and fresh or unsure == "wsl"):   # the rows kept above were read, their hides were not
        with _push_wsl_lock:
            _push_wsl["groups"] = {}
    # what was moved out: "Waiting for X" until accepted, then only the other computer lists it
    snap["groups"] = switched_for_others(snap["groups"], t.read_switches()[0])
    try:
        snap["groups"] = tracker_news.for_others(snap["groups"], moved_lines())
        snap["offers"] = tracker_news.offers_for(snap["groups"], MOVES.outgoing)
    except Exception as e:
        t.log(f"push: moves: {type(e).__name__}")
    if unread:
        t.log(f"push: cannot read {t.MARKS_FILE}: {unread}")
        snap["marks_problem"] = f"cannot read {t.MARKS_FILE}, so nothing is shown or sent (see tracker.log)"
    if snap.get("switches_problem"):
        t.log(f"push: {snap['switches_problem']}")
    snap["areas"] = areas(cfg)
    return snap


def moved_lines():
    """The moves this computer knows of, from memory, else from its own file: never the synced folder."""
    lines = MOVES.lines()
    if lines:
        return lines
    stored = tracker_history.History()
    stored.load()
    return stored.lines()


OWN_TTL = 300        # seconds the rows that have an offer are kept for the questions of the other computer
OWN_RETRY = 30       # and after a build that failed
_own_news = {}       # machine id -> (the offers to it, built again after, the rows that have one)
_own_news_lock = threading.Lock()
_clock = time.monotonic


def _own_rows(cfg, mid, offers):
    """This computer's rows that have one of these offers, from a list built at most every OWN_TTL seconds: a
    question comes every 5 s, and building the whole list for each would keep the computer busy."""
    now, key = _clock(), tuple(sorted(o["offer"] for o in offers))
    with _own_news_lock:
        kept = _own_news.get(mid)
        if kept and kept[0] == key and now < kept[1]:
            return kept[2]
        try:
            ids = {o["ids"][0] for o in offers}
            snap = _push_snap(cfg, keep=False, wsl=False)   # only rows of Windows have news
            rows = {g: [i for i in items if i.get("host") != "wsl" and ids & {i.get("id"), *t.earlier_ids(i)}]
                    for g, items in snap["groups"].items()}
            _own_news[mid] = key, now + OWN_TTL, rows
        except Exception as e:
            t.log(f"web /api/moves: own offers failed: {type(e).__name__}")
            rows = {}
            _own_news[mid] = key, now + OWN_RETRY, rows
        return rows


def own_offers(mid):
    """This computer's news of its offers to the machine mid, when it is the hub that is asked: under the very rules
    of its own rows on /all. The rows are kept for a while (_own_rows), but what may leave is checked again for every
    question: a hide, an excluded or ignored folder, and marks or settings that cannot be read hold at once."""
    offers = [o for o in MOVES.outgoing if o["to"] == mid]
    if not offers:
        return []
    try:
        cfg, problem = own_config()
        if problem:
            return []
        rows = _own_rows(cfg, mid, offers)
        pats = t.ignore_patterns(cfg)
        rows = {g: [i for i in items if not t.ignored(i.get("cwd"), pats)] for g, items in rows.items()}
        groups, _, unread, _ = t.may_leave(rows, wsl=False)
        if unread:
            return []
        snap = {"groups": groups, "offers": tracker_news.offers_for(groups, offers), "areas": areas(cfg)}
        doc = ts.make_doc(snap, cfg)[0]
    except Exception as e:
        t.log(f"web /api/moves: own offers failed: {type(e).__name__}")
        return []
    return (doc or {}).get("moves", [])


def page_list(server, show_all, wsl):
    """The answer of GET /api/sessions, built in a thread of its own (tracker_pagelist.Lists)."""
    steps, start = {}, time.monotonic()

    def read(with_wsl):
        with t.timing(steps):
            with t.timed("comments"):
                take_comments(with_wsl)
            return snapshot(show_all, with_wsl)
    if wsl and t.wsl_config() is not None:   # a WSL that is starting must not hold up the Windows rows
        snap = server.wsl_lists.get(show_all, read)
        if snap.get("wsl_slow"):
            steps["wsl"] = max(steps.get("wsl", 0), server.wsl_lists.wait)
    else:
        snap = read(wsl)
    if start_moves():   # only here: never in snapshot(), so never in the push, /all or the MCP tools
        tracker_history.show(snap, MOVES)
    if start_switches():
        show_switches(snap)
    if FIRST_RUN and t.setup_choice() is None:   # a new install's first run offers the setup choice once
        snap["first_run"] = True
    snap.update(region())   # the Region as stored and whether it was chosen (D-06, D-23): not in snapshot()
    snap["notify"] = notify_state(t.read_config())   # per machine: not in snapshot(), so never in the push (D-02)
    # this server's own reading and saved index: not in snapshot(), so never in the push either
    reading, note = t.reading_progress(), t.index_notice()
    if reading:
        snap["reading"] = reading
    if note:
        snap["index_note"] = note
    SLOW_NOTE(time.monotonic() - start, steps)
    return snap


def heard_here():
    """The sessions that wait to be moved in here: the synced folder's, and those only a hub has told of."""
    info = t.read_machine()[0]
    heard = NEWS.offers()
    if HUB_ON and info:   # a hub needs no request: it reads what it stored
        heard = heard + HUB.moves_for(info["id"])
    return tracker_news.incoming(MOVES.incoming, MOVES.lines(), heard)


def news_hubs():
    """The hubs to ask about moves: none while session move is not set up here."""
    if not tracker_history.configured():
        return []
    return t.push_config()[1] or []


def push_doc(cfg=None):
    """The push's build callable (push thread and Sync now): (doc, digest, problem) of tracker_snapshot.make_doc over
    snapshot(False, local=False), the rows the page shows by default. cfg is the send's one read of
    tracker-config.json (t.push_config): the rows are filtered by its areas and exclude_areas, never by a second read;
    without cfg this call reads the file once itself. D-35: WSL is read only while the page with its
    WSL box ticked asked within PAGE_WSL_FRESH seconds (the notifier's rule); otherwise the WSL items kept from the
    last build that read WSL are sent (none before the first; kept in memory only, never across a restart). Fresh
    and stale builds go through the same merge and sort, so closing the page changes nothing. Never raises."""
    try:
        if cfg is None:
            cfg, _, problem = t.push_config()
            if cfg is None:
                return None, None, problem
        result = ts.make_doc(_push_snap(cfg), cfg)
    except Exception as e:
        if _push_seen.get("bad") != repr(e):   # once per new problem, not on every 30 s tick
            _push_seen["bad"] = repr(e)
            t.log(f"push: snapshot failed: {e!r}")
        return None, None, "snapshot failed, see tracker.log"
    _push_seen.pop("bad", None)
    return result


def push_reader():
    """(build, hubs) for the push thread (D-10): hubs() reads tracker-config.json once per tick (t.push_config; None
    when the file is missing or cannot be read, so the tick sends and prunes nothing) and build() filters the rows by
    that same read. Both run in the push thread, hubs() first (tracker_push.pusher), so no save can fall between."""
    box = [None]

    def hubs():
        pending_upkeep()   # first: a hub whose pairing code expired is gone before this tick reads (and sends to) it
        box[0], got, _ = t.push_config()
        if got:   # a comment given to /park is counted on the hub without the page open
            take_comments(wsl=False)
        return got

    def build():
        if box[0] is None:
            return None, None, t.CONFIG_UNREADABLE
        return push_doc(box[0])
    return build, hubs


def start_moves():
    """Start this run's reader of the session move records (tracker_history) and its worker of the Move out jobs
    (tracker_moving), each unless it runs; nothing when session move is not set up here. Called at start, after a save
    on the page and by the page's refresh (move-setup in a terminal). Only in a server run, whose stop ends the thread. Never raises."""
    global MOVES, MOVING
    try:
        if not tracker_history.configured():
            return False
        with _pusher_lock:
            if _pusher.get("stop") is None or _pusher["stop"].is_set():
                return False
            running = _pusher.get("moves")
            if running is None or not running.is_alive():
                MOVES = tracker_history.History()
                MOVES.load()   # the local file, so the history is there before the first read of the synced folder
                thread = threading.Thread(target=tracker_history.reader, args=(_pusher["stop"], MOVES),
                                          name="tracker-moves", daemon=True)
                thread.start()
                _pusher["moves"] = thread
            worker = _pusher.get("moving")
            if worker is None or not worker.is_alive():
                MOVING = tracker_moving.Jobs(MOVES)
                MOVING.load()
                thread = threading.Thread(target=MOVING.run, args=(_pusher["stop"],), name="tracker-moving",
                                          daemon=True)
                thread.start()
                _pusher["moving"], _pusher["jobs"] = thread, MOVING
            MOVING.history = MOVES
            MOVES.changed = PUSH.wake.set
            asker = _pusher.get("news")
            if asker is None or not asker.is_alive():
                thread = threading.Thread(target=tracker_news.run, args=(_pusher["stop"], NEWS, news_hubs),
                                          name="tracker-moves-news", daemon=True)
                thread.start()
                _pusher["news"] = thread
        return True
    except Exception as e:
        t.log(f"page server: session moves not read: {e!r}")
        return False


def start_switches():
    """Start this run's worker of the moves between profiles (tracker_switch), unless it runs; nothing with fewer than
    two profiles. Needs nothing of session move. Called beside start_moves. Never raises."""
    global SWITCHING
    try:
        if len(t.configured_profiles()) < 2:
            return False
        with _pusher_lock:
            if _pusher.get("stop") is None or _pusher["stop"].is_set():
                return False
            worker = _pusher.get("switching")
            if worker is None or not worker.is_alive():
                import tracker_switch   # here, not at the top, as tracker_pack
                SWITCHING = tracker_switch.Switches(copy_comments)
                SWITCHING.load()
                thread = threading.Thread(target=SWITCHING.run, args=(_pusher["stop"],), name="tracker-switching",
                                          daemon=True)
                thread.start()
                _pusher["switching"], _pusher["switches"] = thread, SWITCHING
        return True
    except Exception as e:
        t.log(f"page server: profile moves not started: {type(e).__name__}")
        return False


def switch_view():
    return SWITCHING.view() if SWITCHING else []


def hold_jobs():
    """For Restart and Stop: the answer that says why not, while a session is being packed or copied; else None, and
    nothing new is begun from here on (release_jobs)."""
    if UPDATES and UPDATES.updating:
        return UPDATE_BUSY
    if not MOVING.hold():
        return MOVE_BUSY
    if SWITCHING and not SWITCHING.hold():
        MOVING.release()
        return SWITCH_BUSY
    return None


def release_jobs():
    MOVING.release()
    if SWITCHING:
        SWITCHING.release()


def refusal(message):
    """A press that tracker_moving or tracker_switch refused, as it is said: Update now holds the jobs as Stop does
    (press_update), so while an update runs "the server is stopping" is said as what it is."""
    if UPDATES and UPDATES.updating and message.startswith("the server is stopping"):
        return UPDATE_BUSY["error"]
    return message


def name_status_profiles(status):
    """A move between profiles can leave one ID in two of them, and the status is by ID: say whose it is."""
    copied = {x["id"] for x in t.read_switches()[0] if x["copied_at"]}
    live = status.get("sessions") or {}
    if not copied.intersection(live):
        return
    labels = {t.norm(p["dir"]): p["label"] for p in t.profiles()[0]}
    for i in copied.intersection(live):
        host, folder = t._owners.get(i) or ("wsl", "")
        if host != "wsl":
            live[i] = dict(live[i], profile=labels.get(t.norm(folder), ""))


def show_switches(snap):
    """Put the moves between profiles on the page's snapshot, as tracker_history.show does those between computers: a
    row that waits to be accepted or has moved goes to the group "moved", with "moved"."profile" to tell it apart."""
    records = t.read_switches()[0]
    if not records:
        return
    came = {(x["to"], x["new_id"]): x for x in records if x["state"] == "done"}
    groups, gone = dict(snap["groups"]), []
    for name in [g for g in groups if g != "moved"]:
        stay = []
        for i in map(dict, groups[name]):
            ids = [i.get("id")] + list(i.get("earlier") or [])
            x = next((came[(i.get("profile"), n)] for n in ids if (i.get("profile"), n) in came), None)
            if x and i.get("host") != "wsl":
                i["switched_from"] = {"from": x["from"], "old_id": x["id"]}
            role, x = t.switch_role(i, records)
            if role in ("waiting", "moved"):
                i.pop("arrived", None)
                i.update(state="moved", resume="", no_conversation=False, aborted=False, stale=False,
                         moved={"to": x["to"], "at": x["copied_at"], "accepted": role == "moved",
                                "profile": x["from"], "id": x["id"], "new_id": x["new_id"]})
                gone.append(i)
                continue
            if role == "used" and x["state"] == "done":
                i["switched_to"] = {"to": x["to"], "at": x["copied_at"], "new_id": x["new_id"]}
            stay.append(i)
        groups[name] = stay
    if gone:   # "moves" shows the group and its tick, also without session move
        groups["moved"] = sorted(groups.get("moved", []) + gone, reverse=True,
                                 key=lambda i: tracker_history._when(i["moved"]["at"] or i.get("end")))
        snap["moves"] = True
    snap["groups"] = groups


def switched_for_others(groups, records):
    """groups ({name: rows}) as others may see them after the moves between profiles, as tracker_news.for_others does
    for those between computers: a moved session is left out (the profile it went to has its own row), one that waits
    says for which profile ("moving_to") and gives no command."""
    out = {}
    for group, rows in groups.items():
        out[group] = stay = []
        for item in rows:
            role, x = t.switch_role(item, records)
            if role == "waiting":
                item = dict(item, moving_to=x["to"], resume="")
            if role != "moved":
                stay.append(item)
    return out


def start_push():
    """Start this run's push thread (D-11) unless it runs: True when one is running after the call, False when this
    run is closing (its stop is set) or the start failed. At most one "tracker-push" thread per server run: the
    holder _pusher is replaced by each _serve, and the restart joins its thread, whoever started it. Never raises."""
    try:
        with _pusher_lock:
            if _pusher.get("stop") is None:
                _pusher["stop"] = threading.Event()
            if _pusher["stop"].is_set():
                return False
            running = _pusher.get("thread")
            if running is not None and running.is_alive():
                return True
            thread = threading.Thread(target=tp.pusher, args=(_pusher["stop"], PUSH) + push_reader(),
                                      name="tracker-push", daemon=True)
            thread.start()
            _pusher["thread"] = thread
            return True
    except Exception as e:
        t.log(f"page server: push thread not started: {e!r}")
        return False


def _pending():
    """t.pending_joins() for the screen and the join rules: {} when it cannot be read; never raises."""
    try:
        return t.pending_joins()
    except Exception:
        return {}


def _code_on_its_way(entry):
    """Is a join code still on its way to the hub of this pending_joins() entry (None: no entry)? Its check got no
    answer and the send goes on, so no new pairing code may replace the token that send carries (D-14). Until the
    code can no longer be accepted: the same deadline after which pending_upkeep expires a refused join."""
    return (entry is not None and not entry["expired"] and entry.get("join_code") is True
            and time.time() < entry["created"] + th.PAIR_CODE_TTL + th.PAIR_CODE_FUTURE)


def _upkeep_log(text):
    """One tracker.log line per distinct text for the whole run: the upkeep runs every tick and every GET."""
    if text not in _upkeep_seen:
        _upkeep_seen.add(text)
        t.log(text)


def pending_upkeep():
    """Settle the page joins the hub has not accepted yet (D-12), from what this run's pushes saw: a 2xx for the
    pending token clears the join (the hub and token stay). Runs first in every push tick, before Join hub and on a
    GET /api/setup with the page token, one call at a time; the join itself lives in tracker-machine.json, so a restart keeps it. Never raises, never logs a
    token."""
    try:
        with _upkeep_lock:
            pending = t.pending_joins()
            if not pending:
                return None
            tokens = t.hub_tokens()
            for url, entry in pending.items():
                token = tokens.get(url)
                if entry["expired"] or not token:
                    continue
                host = t.hub_host(url)
                # a half-finished expiry (or join): the hub left tracker-config.json but its token and waiting join
                # stayed, and no push entry is left to expire them. Finish it; the marker offers a new code.
                # Judged inside t.expire_pending, under the lock a join holds while it stores the hub.
                if url not in {h["url"] for h in (t.push_config()[1] or [])}:
                    before = t.pending_joins().get(url, {}).get("expired")
                    problem = t.expire_pending(url, created=entry["created"], only_unlisted=True)
                    if problem:
                        _upkeep_log(f"hub: pending join for {host}: {problem}")
                    elif before is False and t.pending_joins().get(url, {}).get("expired"):
                        t.log(f"hub: {host} was no longer configured, so its token and waiting join were removed")
                    continue
                answer = tp.token_answer(PUSH, url, token)
                if answer["accepted"]:
                    problem = t.clear_pending(url, created=entry["created"], token=token)
                    if problem:
                        _upkeep_log(f"hub: pending join for {host}: {problem}")
                    else:
                        t.log(f"hub: {host} accepted this machine")
                elif answer["refused_at"] is not None and \
                        answer["refused_at"] >= entry["created"] + th.PAIR_CODE_TTL + th.PAIR_CODE_FUTURE:
                    # the hub refuses a code older than PAIR_CODE_TTL on its own clock and PAIR_CODE_FUTURE covers
                    # clock skew: a 401 after that deadline means the code can no longer be accepted. Never on
                    # silence or any other answer: a hub that is switched off or restarting keeps the join.
                    problem = t.expire_pending(url, created=entry["created"])
                    if problem:
                        _upkeep_log(f"hub: pending join for {host}: {problem}")
                    else:
                        t.log(f"hub: the pairing code for {host} expired unaccepted, so {host} and its token "
                              "were removed")
    except Exception as e:   # the type only: a token may be in the message
        try:
            _upkeep_log(f"hub: pending join upkeep failed: {type(e).__name__}")
        except Exception:
            pass
    return None


_all_seen = {}   # own_block's log-once memory
_own_lock = threading.Lock()   # own_config runs one call at a time (request threads, the start, the owner's page)


def own_config():
    """(cfg, problem) for this machine's rows on /all, from one read of tracker-config.json. A file that never existed
    excludes nothing: ({}, ""). One that hid rows ("exclude_areas", "ignore") when it was last read and is missing now
    (an editor saving it, or deleted) is a problem, also when the server started meanwhile or another file would be read instead: the rows it
    hid must not appear. When another file is read, the remembered one must also parse; only when it is gone or cannot
    be opened (_remembered_read) and the file read is the one in default_home() (~/.claude moved) does that file
    decide. The hub's server calls this also
    at its start and for the owner's page, to remember that. One call at a time: a call holding an older config must
    not remove the note a call with a newer one just wrote."""
    with _own_lock:
        return _own_config()


def hidden_elsewhere(path, found, hiding):
    """Why the config read now (path; found: it exists) cannot stand in for hiding, the file that hid rows when it was
    last read (None: none did), or "". Reads only: own_config and the MCP server share this rule."""
    if not hiding:
        return ""
    other = t.norm(hiding) != t.norm(path)
    named = f" ({hiding} hid rows when it was last read)" if other else ""
    gone = t.CONFIG_MISSING + named
    if not found:
        return gone
    if other:
        # another file is read now (in a profile session a blank or broken default file makes shared_path()
        # read the profile's own one): the remembered file must itself be readable, or the rows it hid stay
        # hidden. One exception: the remembered file is gone or cannot be opened (another Windows user's
        # folder, a drive that is not ready) and the file read now is the one in default_home(), found and
        # valid: ~/.claude moved (a new laptop, another user name), and its file decides
        there, why = _remembered_read(hiding)
        if why:
            return why
        if there != "ok" and t.norm(path) != t.norm(os.path.join(t.default_home(), "tracker-config.json")):
            return gone if there == "gone" else t.CONFIG_UNREADABLE + named
    return ""


def _own_config():
    path = t.shared_path("tracker-config.json")
    cfg, problem, found = ts.shared_config(path)
    if problem:
        return None, problem
    noted = th.remembered_exclusion()
    why = hidden_elsewhere(path, found, noted or _all_seen.get("exclude"))
    if why:
        return None, why
    now = path if cfg.get("exclude_areas") or t.ignore_patterns(cfg) else None
    _all_seen["exclude"] = now   # in case the note cannot be written
    if now != noted:
        why = th.remember_exclusion(now)
        if why and not _all_seen.get("exclude_bad"):
            _all_seen["exclude_bad"] = True
            t.log(f"web /api/all: {th.EXCLUDE_FILE} cannot be written: {why}")
    return cfg, ""


def _remembered_read(path):
    """(state, problem) of the remembered config file, from one read: ("ok", "") when it parses to a JSON object,
    ("gone", "") when it does not exist, ("unreadable", "") when it exists but cannot be opened or read (OSError:
    access denied, a drive that is not ready), and ("broken", CONFIG_UNREADABLE) when it is blank or not valid JSON
    (ts.shared_config's rule, which does not tell an OSError from a broken file)."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
    except FileNotFoundError:
        return "gone", ""
    except OSError:
        return "unreadable", ""
    except ValueError:   # not UTF-8: the file is there and broken
        return "broken", t.CONFIG_UNREADABLE
    try:
        cfg = json.loads(text) if text.strip() else None
    except (ValueError, RecursionError):
        cfg = None
    return ("ok", "") if isinstance(cfg, dict) else ("broken", t.CONFIG_UNREADABLE)


def own_block():
    """This machine's block of /api/all, built live and never from the store. Its rows go through make_doc like a
    push, so viewers see what a hub would get: exclude_areas applies, and any doubt about it shows no rows
    (own_config)."""
    info = t.read_machine()[0]
    label = t.machine_label()
    try:
        cfg, problem = own_config()
        doc = None
        if not problem:
            doc, _, problem = ts.make_doc(_push_snap(cfg, keep=False), cfg)
        _all_seen.pop("bad", None)
    except Exception as e:
        if _all_seen.get("bad") != repr(e):   # once per new problem, not on every 30 s poll of every viewer
            _all_seen["bad"] = repr(e)
            t.log(f"web /api/all: own rows failed: {e!r}")
        doc, problem = None, "snapshot failed, see tracker.log"
    return {"id": info["id"] if info else "", "label": label, "own": True, "sender_label": label,
            "timezone": doc["machine"]["timezone"] if doc else "UTC",
            "version": doc["version"] if doc else ts.tracker_version(),
            "last_contact": None, "received": None, "stale": False, "problem": problem or "",
            "rows": [dict({k: r.get(k) for k in th.ROW_KEYS}, **{k: True for k in ts.FLAGS if r.get(k) is True},
                          **({"moving_to": r["moving_to"]} if r.get("moving_to") else {}))
                     for r in doc["rows"]] if doc and not problem else []}


def wsl_idle():
    """True when this machine has WSL set up (tracker-wsl.json) and its WSL sessions are not read now: the main page
    with its WSL box ticked has not asked within PAGE_WSL_FRESH seconds (_push_snap's rule), so /all has none of
    them. Approved as is (review 1 item 1); the page only says so."""
    return time.time() - _page_wsl[0] >= PAGE_WSL_FRESH and t.wsl_config() is not None


def all_answer(network=False):
    """GET /api/all: this machine first, then every machine that pushed here. wsl_idle: wsl_idle(), only for a
    loopback request (network False): it would tell a network viewer when the owner has the main page open, and that
    WSL is set up (review 3 item 3). The page shows its note only for wsl_idle === true, so no key shows nothing."""
    own = own_block()
    answer = {"generated": t.stamp(), "stale_after": th.STALE_AFTER}
    if not network:
        answer["wsl_idle"] = wsl_idle()
    answer["machines"] = [own] + HUB.view(skip=own["id"] or None)
    once = tracker_news.shown_once([m["rows"] for m in answer["machines"]])
    for machine, rows in zip(answer["machines"], once):
        machine["rows"] = rows
    return answer


_areas_seen = {}


def areas(cfg=None):
    """The page's project-area filters, from ~/.claude/tracker-config.json (optional, never committed):
    {"areas": [{"name": "work", "env": "windows" | "wsl", "folders": ["C:/work/app", "~/github"]}, ...]}.
    A session belongs to the first area with a folder that is its folder or a parent of it; "~/" is any user's
    home folder. Without the file the page groups only by Windows / WSL ("Others"). With cfg (a config already
    read, such as a push's one read) the file is not read."""
    if cfg is not None:
        raw = cfg.get("areas") if isinstance(cfg, dict) else None
    else:
        p = t.shared_path("tracker-config.json")
        try:
            with open(p, encoding="utf-8-sig") as f:
                raw = json.load(f).get("areas")
        except FileNotFoundError:
            return []
        except (OSError, ValueError, AttributeError) as e:
            if _areas_seen.get("bad") != repr(e):  # once per new problem, not on every 30 s refresh
                _areas_seen["bad"] = repr(e)
                t.log(f"web: tracker-config.json not read, so no project areas: {e!r}")
            return []
        _areas_seen.pop("bad", None)
    out = []
    for a in raw if isinstance(raw, list) else []:
        if not isinstance(a, dict) or not isinstance(a.get("name"), str) or not a["name"].strip() \
                or a.get("env") not in ("windows", "wsl"):
            continue
        if not isinstance(a.get("folders"), list):
            continue
        folders = [f for f in a["folders"] if isinstance(f, str) and f.strip()]
        if folders:
            out.append({"name": a["name"][:40], "env": a["env"], "folders": folders})
    return out


def _find_row(rows, body):
    """The first row with the body's id and, when the body names a profile (a str), that profile label; None when
    there is none. A body without "profile" (or null) matches on the id alone, in profiles() order. The profile is
    only compared, never used to pick a folder or build a path."""
    want = body.get("profile")
    if want is not None and not isinstance(want, str):
        return None
    return next((r for r in rows if r["id"] == body.get("id")
                 and (want is None or r.get("profile", "") == want)), None)


def dismiss(body):
    kind = body.get("kind")
    if kind == "session":
        with t.deferring():
            rows, _, _ = t.collect(show_all=True)
        r = _find_row(rows, body)
        if r and r["state"] != "running":   # the line written below needs the real name: read this one transcript now
            title = t.transcript_title(r["transcript"])
            if title and title != r["name"]:
                with t.deferring():
                    r = _find_row(t.collect(show_all=True)[0], body)
        if not r or r["state"] == "running":
            return False, "not found or still running"
        # into the folder the row was read from (its own profile; WSL rows: the folder WSL is read with), taken
        # from the server's own row, never from the request
        t.append_json(os.path.join(r.get("source_dir") or t.home(), "session-intent.jsonl"),
                      {"at": t.stamp(), "session_id": r["id"], "intent": "done", "name": r["name"], "cwd": r["cwd"],
                       "by": "dismiss"})
        return True, f"dismissed {r['name']}"
    try:
        rows = t.legacy_rows(strict=True)
    except (OSError, ValueError) as e:
        t.log(f"web dismiss: cannot read tracker-legacy.json: {e!r}")
        return False, "cannot read the old rows file, nothing changed"
    if kind == "legacy":
        for l in rows:
            if not l.get("dismissed") and l.get("name") == body.get("name") and \
                    (l.get("session_id") or "") == (body.get("id") or ""):
                l["dismissed"] = t.stamp()
                t.save_legacy(rows)
                return True, f"dismissed {l.get('name')}"
        return False, "not found"
    if kind == "batch":
        n = 0
        for l in rows:
            if not l.get("dismissed") and t.is_batch(l):
                l["dismissed"] = t.stamp()
                n += 1
        if n:
            t.save_legacy(rows)
        return True, f"dismissed {n} batch rows"
    return False, "unknown kind"


# ---------------------------------------------------------------- comments on rows (the page's 💬)

COMMENTS_FILE = "tracker-comments.json"   # {session id: [{"id", "at", "text"}, ...]}, oldest first
MAX_COMMENT = 2000                         # characters; the page also keeps the request body under 9,000 bytes
_comments_lock = threading.Lock()          # every read and write of COMMENTS_FILE (Windows cannot replace a file
                                           # being read)
_comments_change = threading.Lock()        # one add or delete at a time: read, change, write


def read_comments(strict=False):
    """The comments file as a dict ({} when there is none), with only well-formed comments. An unreadable or
    malformed file is logged and read as {} for the list, or raises ValueError with strict (a write must never
    replace notes it could not read). strict returns the file as it is, entries this version does not understand
    included, so a write keeps them."""
    with _comments_lock:
        try:
            with open(t.shared_path(COMMENTS_FILE), encoding="utf-8") as f:
                c = json.load(f)
            if not isinstance(c, dict):
                raise ValueError("not a JSON object")
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, RecursionError) as e:
            t.log(f"web comments: cannot read {COMMENTS_FILE}: {e!r}")
            if strict:
                raise ValueError(str(e)) from None
            return {}
    return c if strict else _clean(c)


def _clean(c):
    return {k: [x for x in v if _usable(x)] for k, v in c.items() if isinstance(k, str) and isinstance(v, list)}


def _usable(x):
    """A comment the page can show, edit and delete: a dict with a string text and a non-empty string id. Others
    (a hand edit, a later version) stay in the file untouched."""
    return isinstance(x, dict) and isinstance(x.get("text"), str) and isinstance(x.get("id"), str) and x["id"] != ""


def _replace(tmp, dst, tries=10):
    """os.replace, retried for about 2 s: on Windows it fails while another program (the backup copying the file)
    has it open. False when it never succeeded (tmp removed)."""
    for n in range(tries):
        try:
            os.replace(tmp, dst)
            return True
        except PermissionError:
            if n == tries - 1:
                break
            time.sleep(0.2)
    try:
        os.remove(tmp)
    except OSError:
        pass
    return False


def comments_of(c, ids):
    """A row's comments: those made under its ID and under the IDs it had before /clear, oldest first."""
    return sorted((x for i in ids for x in c.get(i, [])), key=lambda x: str(x.get("at") or ""))


def comment(body):
    """POST /api/comment {kind: "session", id, text} adds a comment to that session's row; {kind, id, edit: <comment
    id>, text} replaces one's text (and stamps "edited"); {kind, id, delete: <comment id>} removes one for good (the
    page asks first). Only rows the tracker lists (the page sends the row, as for diff); returns the row's comments."""
    if body.get("kind") != "session" or not isinstance(body.get("id"), str):
        return False, "comments are for session rows only"
    with t.deferring():
        rows, _, _ = t.collect(show_all=True, wsl=body.get("wsl") is not False)
    r = _find_row(rows, body)   # comments stay keyed by the bare id in the default folder's file
    if not r:
        return False, "not found"
    ids = [r["id"]] + list(r["owned"])
    for k in ("edit", "delete"):
        if k in body and not (isinstance(body[k], str) and body[k]):
            return False, "bad comment id"
    text, gone, edited = body.get("text"), body.get("delete"), body.get("edit")
    if gone is None and (not isinstance(text, str) or not text.strip()):
        return False, "empty comment"
    if gone is None and len(text) > MAX_COMMENT:
        return False, f"too long: at most {MAX_COMMENT} characters"
    with _comments_change:
        return _change_comments(r, ids, text, gone, edited)


def _change_comments(r, ids, text, gone, edited=None):
    try:
        c = read_comments(strict=True)
    except ValueError:
        return False, f"cannot read {COMMENTS_FILE}, nothing changed (see tracker.log)"
    if any(i in c and not isinstance(c[i], list) for i in ids):
        t.log(f"web comments: {COMMENTS_FILE} has a non-list entry for {r['name']}; nothing changed")
        return False, f"cannot read this row's entry in {COMMENTS_FILE}, nothing changed (see tracker.log)"
    mine = lambda i: [x for x in c.get(i, []) if _usable(x)]
    if gone is not None:
        hit = next((i for i in ids for x in mine(i) if x.get("id") == gone), None)
        if hit is None:
            return False, "comment not found"
        c[hit] = [x for x in c[hit] if not (isinstance(x, dict) and x.get("id") == gone)]
        if not c[hit]:
            del c[hit]
        msg = "comment deleted"
    elif edited is not None:
        x = next((x for i in ids for x in mine(i) if x.get("id") == edited), None)
        if x is None:
            return False, "comment not found"
        if x["text"] == text.strip():
            return True, {"message": "no change", "comments": comments_of(_clean(c), ids)}
        x["text"], x["edited"] = text.strip(), t.stamp()
        msg = "comment edited"
    else:
        c.setdefault(r["id"], []).append({"id": secrets.token_hex(4), "at": t.stamp(), "text": text.strip()})
        msg = "comment added"
    if not _write_comments(c):
        t.log(f"web comments: {COMMENTS_FILE} stayed busy; {msg.split()[1]} on {r['name']} not saved")
        return False, f"{COMMENTS_FILE} is in use (a backup?): nothing changed, try again"
    t.log(f"web comments: {msg} on {r['name']}")
    return True, {"message": msg, "comments": comments_of(_clean(c), ids)}


def _write_comments(c):
    with _comments_lock:
        tmp = t.shared_path(COMMENTS_FILE + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=1)
        return _replace(tmp, t.shared_path(COMMENTS_FILE))


def copy_comments(ids, new_id):
    """The comments of a session moved to another profile, for its new ID: copies with IDs of their own (the original
    keeps its ones), each once. False when they could not be written."""
    take_comments(wsl=False)
    with _comments_change:
        try:
            c = read_comments(strict=True)
        except ValueError:
            return False
        mine = c.setdefault(new_id, [])
        if not isinstance(mine, list):
            return False
        have = {x.get("id") for x in mine if isinstance(x, dict)}
        added = []
        for x in [x for i in ids if isinstance(c.get(i), list) for x in c[i] if _usable(x)]:
            new = hashlib.sha256(f"{new_id}:{x['id']}".encode()).hexdigest()[:8]
            if new not in have:
                added.append(dict(x, id=new))
        mine += added
        return not added or _write_comments(c)


def take_comments(wsl=True):
    """Copy the comments given to /park and /close (MARKS_FILE) into the comments file, each one once: a "taken"
    line records it, so one you delete on the page does not come back. Never raises. WSL is read before the lock, as
    it may not answer; "taken" is looked at again under it, in this computer's own files."""
    def new_in(lines, taken):
        return [v for v in lines if isinstance(v.get("comment"), str) and isinstance(v.get("id"), str)
                and str(v.get("key")).startswith("session:") and v["id"] not in taken]

    def taken_in(lines):
        return {v["taken"] for v in lines if isinstance(v.get("taken"), str)}
    try:
        lines = t.read_marks(wsl=wsl, bad=[])
        if not new_in(lines, taken_in(lines)):
            return
        with _comments_change:
            new = new_in(lines, taken_in(t.read_marks(wsl=False, bad=[])))
            if not new:
                return
            c = read_comments(strict=True)
            for v in new:
                entry = c.setdefault(v["key"][len("session:"):], [])
                if not isinstance(entry, list):
                    continue
                if not any(isinstance(x, dict) and x.get("id") == v["id"] for x in entry):
                    entry.append({"id": v["id"], "at": v.get("at"), "text": v["comment"]})
            if _write_comments(c):
                for v in new:
                    t.append_json(t.shared_path(t.MARKS_FILE), {"at": t.stamp(), "taken": v["id"]})
    except Exception as e:   # the page and every send call this: one odd line must not stop them
        t.log(f"web comments: cannot take the command comments: {e!r}")


def set_marks(body):
    """POST /api/mark {"set": [{"key", "mark": "pin"|"hide", "on"}]} records the page's pins and hides;
    {"import": {"pins": [keys], "hidden": [keys]}} takes over a browser's old lists, only for keys with no line yet."""
    entries, old = body.get("set"), body.get("import")
    ok_key = lambda k: isinstance(k, str) and 0 < len(k) <= 600 and ":" in k
    try:
        lines = []
        if isinstance(old, dict) or isinstance(entries, list) and any(
                isinstance(e, dict) and e.get("on") is False for e in entries):
            lines = t.read_marks(wsl=body.get("wsl") is not False, bad=[])
        if isinstance(old, dict):
            have = {(v["mark"], v["key"]) for v in lines
                    if isinstance(v.get("mark"), str) and isinstance(v.get("key"), str)}
            entries = [{"key": k, "mark": m, "on": True}
                       for m, name in (("pin", "pins"), ("hide", "hidden"))
                       for k in (old.get(name) if isinstance(old.get(name), list) else [])
                       if ok_key(k) and (m, k) not in have]
        if not isinstance(entries, list) or len(entries) > 700 or not all(
                isinstance(e, dict) and ok_key(e.get("key")) and e.get("mark") in ("pin", "hide")
                and isinstance(e.get("on"), bool) for e in entries):
            return False, "bad request"
        for e in entries:
            t.append_json(t.shared_path(t.MARKS_FILE), t.mark_line(e["mark"], e["key"], e["on"], lines))
    except OSError as e:
        t.log(f"web mark: {e!r}")
        return False, "not saved, see tracker.log"
    return True, "saved"


def row_of(body):
    """(folder as recorded, host) of the row the page clicked, looked up in the tracker's own rows so the page can
    only name a folder one of its sessions ran in; (None, "") when there is no such row. Old Notion rows are host
    "windows". WSL is read only when the page's WSL box is ticked (body "wsl"), as for the list itself."""
    with t.deferring():
        rows, legacy, _ = t.collect(show_all=True, wsl=body.get("wsl") is not False)
    if body.get("kind") == "session":
        r = _find_row(rows, body)   # id, and the profile when the page sends one
        return (r["cwd"], r["host"]) if r else (None, "")
    if body.get("kind") == "legacy":
        cwd = next((l.get("cwd") for l in legacy if l.get("name") == body.get("name")
                    and (l.get("session_id") or "") == (body.get("id") or "")), None)
        return cwd, "windows"
    return None, ""


def _checked(cwd):
    if not isinstance(cwd, str) or not cwd:
        return None, "folder unknown"
    if not os.path.isdir(cwd):
        return None, f"folder not found: {cwd}"
    return cwd, ""


def folder_of(body):
    """The folder of the row the page clicked, as Windows opens it, or (None, why)."""
    cwd, host = row_of(body)
    if host == "wsl":
        cfg = t.wsl_config()
        if not cfg:
            return None, "WSL not set up"
        cwd = t.wsl_path(cfg, cwd)
    return _checked(cwd)


# CREATE_NO_WINDOW. Never DETACHED_PROCESS (see HANDOFF: no spawnDetached). 0 off Windows: there Python accepts
# only 0 for creationflags (the tests also run in WSL).
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
PLAN_TIMEOUT = 30


MAX_CHILDREN = 200      # a folder with more entries is not searched for child repos (a home folder, a drive)
REPOS_TTL = 300         # seconds a folder's repos are remembered across page refreshes
_repos_cache = {}


def repos_of(path, stop=None):
    """Where a diff can run for a session folder, with os.path only (no git):
    [""] when the folder itself is a repo (a .git dir or file, so worktrees count); else the sorted names of its
    child folders that are repos (a workspace folder), so a repo further up (a dotfiles home) does not hide them;
    else [""] when a parent folder is a repo (stop: the last parent looked at, for tests); else []."""
    try:
        if not path or not os.path.isdir(path):
            return []
        p = os.path.abspath(path)
        if os.path.exists(os.path.join(p, ".git")):
            return [""]
        names = os.listdir(p)
        if len(names) <= MAX_CHILDREN:
            kids = sorted(n for n in names
                          if os.path.isdir(os.path.join(p, n)) and os.path.exists(os.path.join(p, n, ".git")))
            if kids:
                return kids
        top = os.path.abspath(stop) if stop else None
        while p != top:
            parent = os.path.dirname(p)
            if parent == p:
                break
            p = parent
            if os.path.exists(os.path.join(p, ".git")):
                return [""]
        return []
    except OSError:
        return []


def repos_cached(path):
    """repos_of, remembered for REPOS_TTL seconds: /api/sessions refreshes every 30 s over every row, and a
    \\wsl.localhost or network folder costs a round trip per check."""
    now = time.monotonic()
    hit = _repos_cache.get(path)
    if hit and now - hit[0] < REPOS_TTL:
        return hit[1]
    r = repos_of(path)
    _repos_cache[path] = (now, r)
    return r


_diff_cache = {}
_refused = [None]       # the last refused diff.command logged, so a bad value is logged once, not every refresh
DEFAULT_DIFF = "git pushdiff"
SAFE_CMD = re.compile(r"[A-Za-z0-9_.:/ -]+")  # a ; quote or \ would be split or eaten by wt.exe / bash
CHECK_RETRY = 60        # seconds before a check that could not run is tried again


def diff_command():
    """The diff provider command (docs/diff-provider.md): tracker-config.json "diff": {"command": "..."}, default
    "git pushdiff"; "" turns the diff buttons off. A value with characters other than letters, digits, space and
    _ . : / - is refused (logged once) and turns them off, so it can be passed to wt.exe and bash -lc unquoted."""
    c = t.read_config().get("diff")
    cmd = c.get("command", DEFAULT_DIFF) if isinstance(c, dict) else DEFAULT_DIFF
    if not isinstance(cmd, str) or (cmd.strip() and not SAFE_CMD.fullmatch(cmd)):
        if _refused[0] != repr(cmd):
            _refused[0] = repr(cmd)
            t.log(f"web diff: diff.command in tracker-config.json refused: {cmd!r}")
        return ""
    return " ".join(cmd.split())


def _presence(cmd):
    """The shell test for "is the diff command installed", and the command's words: for `git <sub>` a git alias
    <sub> or a git-<sub> program; otherwise the first word as a program."""
    w = cmd.split()
    if len(w) == 2 and w[0] == "git":
        return f"git config --get alias.{w[1]} >/dev/null || command -v git-{w[1]} >/dev/null", w
    return f"command -v {w[0]} >/dev/null", w


def win_argv(cmd):
    """The command as Windows starts it, or None when it cannot start: `git <sub>` as is; any other first word
    must resolve on PATH to an .exe or .com (no shell is used, so a .cmd, .bat or .ps1 cannot run)."""
    w = cmd.split()
    if len(w) == 2 and w[0] == "git":
        return w
    found = shutil.which(w[0])
    if not found or os.path.splitext(found)[1].lower() not in (".exe", ".com"):
        return None
    return [found] + w[1:]


def diff_installed(host, cfg=None, cmd=None):
    """Whether the diff command (diff_command(), or cmd) exists for this host (Windows, or the tracked WSL user);
    see _presence and win_argv. Remembered for REPOS_TTL seconds. When the check itself fails (WSL slow to start,
    git missing) the answer is True, remembered for CHECK_RETRY seconds, so a hiccup never hides a button and
    is not retried for every folder; the click then says why."""
    cmd = diff_command() if cmd is None else cmd
    if not cmd:
        return False
    key = (host, (cfg or {}).get("distro"), (cfg or {}).get("user"), cmd)
    now = time.monotonic()
    hit = _diff_cache.get(key)
    if hit and now < hit[0]:
        return hit[1]
    check, w = _presence(cmd)
    try:
        if host == "wsl":
            if not cfg:
                return False
            p = subprocess.run(["wsl.exe", "-d", cfg["distro"], "-u", cfg["user"], "--", "bash", "-lc", check],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=NO_WINDOW, timeout=20)
            ok = p.returncode == 0
        elif len(w) == 2 and w[0] == "git":
            ok = bool(shutil.which(f"git-{w[1]}")) or subprocess.run(
                ["git", "config", "--get", f"alias.{w[1]}"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=10).returncode == 0
        else:
            ok = win_argv(cmd) is not None
    except (subprocess.TimeoutExpired, OSError) as e:
        t.log(f"web diff: cannot check for {cmd} ({host}): {e!r}")
        _diff_cache[key] = (now + CHECK_RETRY, True)
        return True
    _diff_cache[key] = (now + REPOS_TTL, ok)
    return ok


def not_installed(cmd=None):
    """The message for a click when the diff command is missing or turned off."""
    cmd = diff_command() if cmd is None else cmd
    if not cmd:
        return 'diff is turned off (tracker-config.json, "diff")'
    return f"{cmd} is not installed, so there is no diff (README: Show diff)"


def local_dir(cwd, host, cfg=None):
    """A row's folder as Windows reads it; None for a WSL row when WSL is not set up."""
    if host != "wsl":
        return cwd
    cfg = cfg if cfg is not None else t.wsl_config()
    return t.wsl_path(cfg, cwd) if cfg and isinstance(cwd, str) else None


def _plan(argv, cwd=None):
    """Run the diff command's `--plan` with a real time limit: the git alias runs sh (and wsl.exe runs a
    whole Linux side), which keeps the pipes open after the first process is killed, so on timeout the whole
    process tree is ended (taskkill /T) before the output is collected."""
    p = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    try:
        out, err = p.communicate(timeout=PLAN_TIMEOUT)
    except subprocess.TimeoutExpired:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=10)
        p.communicate(timeout=10)
        raise
    return subprocess.CompletedProcess(p.args, p.returncode, out, err)


def _plan_says(p):
    """("go", stdout line 1), ("stop", message) or ("fail", log text) for a finished plan run."""
    out = [x for x in (p.stdout or "").splitlines() if x.strip()]
    err = [x for x in (p.stderr or "").splitlines() if x.strip()]
    own = [x for x in out if x.startswith("pushdiff:")]  # a login shell's .profile may print first
    if p.returncode == 0 and any("nothing to show" in x for x in own):
        return "stop", "nothing to show: no unpushed commits"
    if p.returncode == 0 and own:
        return "go", own[0]
    hints = [x.strip() for x in err if x[:1].isspace()]
    if p.returncode == 2 and hints:
        return "stop", "nothing opened: no remote branch to compare with. " + \
            " / ".join(" ".join(h.split()) for h in hints)
    if p.returncode == 1 and any("is not a git command" in x for x in err):
        return "stop", not_installed()
    if p.returncode == 127:
        return "stop", "a program the diff needs was not found: " + (err[-1].strip() if err else "exit 127")
    if p.returncode == 1 and err:
        return "stop", err[-1]
    return "fail", f"plan exit {p.returncode}: {err[-1:] or out[-1:]}"


# wt.exe re-joins its arguments into wsl.exe's command line; a quote or a control character in a folder name
# could then split it into extra wsl.exe options, so such folders are refused for the terminal diff.
UNSAFE = '"\r\n\t\x00'


def wt_escape(s):
    """wt.exe splits its command line at every ';', even inside quotes."""
    return s.replace(";", "\\;")


_runs = {}               # repo folder (folder_key) -> the process of a Windows diff run still open, or None while
_runs_lock = threading.Lock()   # its plan runs (reserved); this server only
_started = {}            # folder key -> time its Windows real run started (for git_locks); under _runs_lock
STOP_EXIT = 0x5354      # exit code the stop gives the processes it ends: _watch reads it as "stopped from the page"
_warn_lock = threading.Lock()   # every read and write of WARN_FILE (Windows cannot replace a file being read)
WARN_FILE = "diff-warnings.json"   # warnings kept across server restarts until dismissed
TEMP_PREFIX = "tracker-diff-"


def folder_key(path):
    """One key per repo folder, whichever row it was clicked from."""
    return os.path.normcase(os.path.abspath(path))


def diff_warnings():
    """Stored warnings: [{"id", "key", "name", "folder", "at", "lines"}], oldest first; [] when none. Entries
    without a str id and key and a list of lines are skipped."""
    with _warn_lock:
        try:
            with open(t.path(WARN_FILE), encoding="utf-8") as f:
                w = json.load(f)
        except (OSError, ValueError):
            return []
    if not isinstance(w, list):
        return []
    return [x for x in w if isinstance(x, dict) and isinstance(x.get("id"), str) and
            isinstance(x.get("key"), str) and isinstance(x.get("lines"), list)]


def _change_warnings(change):
    """Read, change (a function of the list) and save the warnings under one lock; returns change's result."""
    with _warn_lock:
        try:
            with open(t.path(WARN_FILE), encoding="utf-8") as f:
                w = json.load(f)
            w = w if isinstance(w, list) else []
        except (OSError, ValueError):
            w = []
        result = change(w)
        tmp = t.path(WARN_FILE) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(w, f, indent=1)
        for attempt in range(5):   # an antivirus or indexer may hold the file for a moment
            try:
                os.replace(tmp, t.path(WARN_FILE))
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.2)
        return result


def warning_lines(stderr):
    """The provider's warning block from a run's stderr: `pushdiff: WARNING:` lines and the indented lines
    under them (lists, a restore command); other lines are dropped."""
    out, inside = [], False
    for x in stderr.splitlines():
        if x.startswith("pushdiff: WARNING:"):
            out.append(x[len("pushdiff: "):])
            inside = True
        elif inside and x[:1].isspace() and x.strip():
            out.append(x.rstrip())
        else:
            inside = False
    return out


def _watch(proc, errfile, fkey, name, where):
    """Wait for a Windows real run (it lasts as long as the viewer is open), then keep its result: exit 3 with
    warning lines is stored for the page until dismissed; any other non-zero exit is logged."""
    try:
        code = proc.wait()
        try:
            with open(errfile, encoding="utf-8", errors="replace") as f:
                err = f.read()
        except OSError:
            err = ""
        lines = warning_lines(err)
        if code == STOP_EXIT:
            t.log(f"web diff: run in {where} stopped from the page (exit {code})")
        elif code == 3 and lines:
            t.log(f"web diff: WARNING from {where}: " + " | ".join(lines))
            _change_warnings(lambda w: w.append({"id": secrets.token_hex(6), "key": fkey, "name": name,
                                                 "folder": where, "at": t.stamp(), "lines": lines}))
        elif code:
            t.log(f"web diff: run in {where} ended with exit {code}: {err.strip().splitlines()[-1:]}")
    except Exception as e:
        t.log(f"web diff: watching the run in {where} failed: {e!r}")
    finally:
        try:
            os.remove(errfile)
        except OSError:
            pass   # a viewer that inherited the handle still holds it; sweep_temp removes it later
        with _runs_lock:
            _runs.pop(fkey, None)
            _started.pop(fkey, None)


def stop_diff(body):
    """POST /api/diff-stop {kind, id/name, repo}: end the open Windows diff run of that row's repo (the provider's
    process tree, sparing the viewer window: stop_tree). The file already in the viewer stays open there."""
    cwd, host = row_of(body)
    if host == "wsl":
        return False, "a WSL diff runs in its Windows Terminal tab: stop it there (Ctrl+C)"
    local, why = _checked(local_dir(cwd, host))
    if not local:
        return False, why
    repo = body.get("repo") or ""
    if repo not in repos_of(local):
        return False, f"not a repo here: {repo}"
    fkey = folder_key(os.path.join(local, repo) if repo else local)
    with _runs_lock:
        proc = _runs.get(fkey)
        if fkey not in _runs:
            return False, "no diff of this repo is open"
        if proc is None:
            return False, "the diff is still starting: try again in a moment"
        if proc.poll() is not None:
            return False, "the diff has already ended"
        since = _started.get(fkey, 0)
    try:
        ended, failed = stop_tree(proc.pid)
    except OSError as e:
        ended, failed = [], [proc.pid]
        t.log(f"web diff: stop failed in {fkey}: {e!r}")
    if not ended or ended[0] != proc.pid:   # the provider itself must be ended, or the run goes on
        if proc.poll() is not None:
            return False, "the diff has already ended"
        t.log(f"web diff: could not stop the run in {fkey} ({len(ended)} process(es) ended)")
        return False, "could not stop the diff, see tracker.log"
    for _ in range(30):   # let _watch see the end, so the next list no longer shows it open
        with _runs_lock:
            if fkey not in _runs:
                break
        time.sleep(0.1)
    locks = git_locks(fkey, since)
    t.log(f"web diff: stopped from the page in {fkey} ({len(ended)} process(es) ended"
          + (f", {len(failed)} could not be: {failed}" if failed else "")
          + (f"; lock files left: {locks}" if locks else "") + ")")
    msg = "diff stopped; the file already open in the viewer stays open"
    if failed:
        msg = f"diff stopped, but {len(failed)} of its process(es) could not be ended: more files may open"
    if locks:
        msg += (f". git was interrupted and left {', '.join(locks)} in .git: once no git command is running in"
                " that repo, delete it (git refuses to run while it is there)")
    return not failed, msg


def git_locks(folder, since):
    """Lock files (*.lock) in the repo's git folder written since the run started: left by a git process the stop
    ended mid-write. Relative to the git folder; [] when there is none or it cannot be read."""
    gd = os.path.join(folder, ".git")
    try:
        if os.path.isfile(gd):   # a worktree or submodule: ".git" names the real folder
            with open(gd, encoding="utf-8") as f:
                line = f.read().strip()
            if not line.startswith("gitdir:"):
                return []
            gd = os.path.normpath(os.path.join(folder, line[7:].strip()))
        out = []
        for d, dirs, files in os.walk(gd):
            dirs[:] = [x for x in dirs if x not in ("objects", "lfs", "modules", "worktrees")]
            for name in files:
                f = os.path.join(d, name)
                if name.endswith(".lock") and os.path.getmtime(f) >= since - 2:
                    out.append(os.path.relpath(f, gd).replace("\\", "/"))
        return sorted(out)
    except OSError:
        return []


def _procs():
    """{pid: parent pid} of every process (Toolhelp snapshot; opens no process)."""
    import ctypes
    from ctypes import wintypes

    class PE(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]
    k = ctypes.windll.kernel32
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return {}
    out, e = {}, PE()
    e.dwSize = ctypes.sizeof(PE)
    try:
        ok = k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            out[e.th32ProcessID] = e.th32ParentProcessID
            ok = k.Process32NextW(snap, ctypes.byref(e))
    finally:
        k.CloseHandle(snap)
    return out


def _created(pid):
    import ctypes
    from ctypes import wintypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = wintypes.HANDLE
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return 0
    try:
        c, x, kt, ut = (wintypes.FILETIME() for _ in range(4))
        if not k.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(x), ctypes.byref(kt), ctypes.byref(ut)):
            return 0
        return (c.dwHighDateTime << 32) | c.dwLowDateTime
    finally:
        k.CloseHandle(h)


def _windowed():
    """Pids that own a visible top-level window."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    found = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(h, _):
        if u.IsWindowVisible(h):
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            found.add(pid.value)
        return True
    u.EnumWindows(each, 0)
    return found


def stop_tree(root, procs=None, created=None, spare=None, kill=None):
    """End the diff provider's process tree from pid root, parents first. Returns (ended, failed): the pids ended
    and those that should have been but could not be. ([], []) when root was not running at the first look.

    - Spared, with all their children: every Windows GUI program other than root (one that shows a window, or
      whose .exe is built as a GUI app, as VS Code and IntelliJ are, even before their window shows). The
      provider may have started the user's editor, which must survive.
    - A process is known by its pid and start time, because pids are reused: a child counts only if it started
      after its parent, and before any newer process that took the parent's pid. A process whose start time
      cannot be read is not ended (failed), and nothing below it is followed.
    - Looks again up to 3 times for children started meanwhile; ended processes keep linking their children.
    - Start times and the GUI check are read only for processes of this tree, not for every process."""
    procs_of = procs or _procs
    created = created or _created
    spare = spare or _spared
    kill = kill or _kill
    ended, failed, nodes, spared = [], [], [], set()
    for n in range(3):
        ps, made = procs_of(), {}

        def now(pid):                       # start time of whoever holds pid in this look; None when gone
            if pid not in ps:
                return None
            if pid not in made:
                made[pid] = created(pid)
            return made[pid]
        if n == 0:
            if root not in ps:
                return [], []
            if not now(root):
                return [], [root]
            nodes.append((root, made[root]))
        found, todo, seen = [], list(nodes), set(nodes)
        while todo:
            pid, start = todo.pop(0)
            cur = now(pid)
            if cur == start and (pid, start) not in spared and pid not in ended and pid not in failed:
                if pid != root and pid in spare({pid}):
                    spared.add((pid, start))
                    continue
                found.append((pid, start))
            elif (pid, start) in spared:
                continue
            newer = cur if cur not in (None, start) else None   # pid now held by a newer process
            for c, ppid in ps.items():
                if ppid != pid or c == pid:
                    continue
                cs = now(c)
                if not cs:
                    if c not in failed:
                        failed.append(c)   # cannot tell whose child it is, or end it safely
                    continue
                if cs < start or (newer is not None and cs >= newer) or (c, cs) in seen:
                    continue
                seen.add((c, cs))
                nodes.append((c, cs))
                todo.append((c, cs))
        if not found:
            break
        for pid, start in found:
            if kill(pid, start):
                ended.append(pid)
            elif pid == root:
                return ended, [root]   # the provider was not ended: stop_diff reports a failure
            else:
                failed.append(pid)
    if spared:
        t.log(f"web diff: stop left {len(spared)} GUI process(es) running (the viewer)")
    return ended, failed


def _spared(pids):
    """The pids in pids that are Windows GUI programs: they own a visible window, or their .exe is a GUI app."""
    gui = {pid for pid in pids if _gui_exe(pid)}
    rest = set(pids) - gui
    return gui | (rest & _windowed()) if rest else gui


def _gui_exe(pid):
    """True when the process's .exe is built for the Windows GUI subsystem (PE header Subsystem 2); False for
    console programs (git, sh, bash) and when it cannot be read."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = wintypes.HANDLE
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        if not k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return False
        path = buf.value
    finally:
        k.CloseHandle(h)
    if os.path.basename(path).lower() == "conhost.exe":
        return False   # the console host of a console program: a GUI .exe, but part of the provider's run
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
        pe = int.from_bytes(head[0x3C:0x40], "little")
        if head[:2] != b"MZ" or head[pe:pe + 4] != b"PE\0\0":
            return False
        return int.from_bytes(head[pe + 24 + 68:pe + 24 + 70], "little") == 2   # IMAGE_SUBSYSTEM_WINDOWS_GUI
    except (OSError, ValueError):
        return False


def _kill(pid, made):
    """End pid with STOP_EXIT if it is still the process created at made; True when it was ended."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = wintypes.HANDLE
    h = k.OpenProcess(0x1001, False, pid)  # PROCESS_TERMINATE | PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        c, x, kt, ut = (wintypes.FILETIME() for _ in range(4))
        if not k.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(x), ctypes.byref(kt), ctypes.byref(ut)):
            return False
        if not made or ((c.dwHighDateTime << 32) | c.dwLowDateTime) != made:
            return False   # the pid now belongs to another process
        return bool(k.TerminateProcess(h, STOP_EXIT))
    finally:
        k.CloseHandle(h)


def sweep_temp(max_age=86400):
    """Remove stderr files of diff runs older than a day (left by a viewer holding them, or a server restart)."""
    d = tempfile.gettempdir()
    try:
        names = [n for n in os.listdir(d) if n.startswith(TEMP_PREFIX) and n.endswith(".txt")]
    except OSError:
        return
    for n in names:
        f = os.path.join(d, n)
        try:
            if time.time() - os.path.getmtime(f) > max_age:
                os.remove(f)
        except OSError:
            pass


def runs_of(local, repos, warns):
    """{"running": [repo, ...], "warnings": [repo, ...]} for one Windows row whose folder is local, for the page;
    warns is diff_warnings(), read once per refresh."""
    if not local:
        return {"running": [], "warnings": []}
    keys = {r: folder_key(os.path.join(local, r) if r else local) for r in repos}
    warned = {w["key"] for w in warns}
    with _runs_lock:
        running = [r for r, k in keys.items() if k in _runs]
    return {"running": sorted(running), "warnings": sorted(r for r, k in keys.items() if k in warned)}


def dismiss_warning(body):
    """POST /api/diff-dismiss {"id"}: forget one stored warning (the page shows it until then)."""
    wid = body.get("id")

    def drop(w):
        keep = [x for x in w if not (isinstance(x, dict) and x.get("id") == wid)]
        gone = len(w) - len(keep)
        w[:] = keep
        return gone
    if not isinstance(wid, str) or not wid or not _change_warnings(drop):
        return False, "no warning to dismiss"
    t.log(f"web diff: warning {wid} dismissed")
    return True, "warning dismissed"


def show_diff(body):
    """Show diff: `<diff command> --plan` in the session's folder (or the clicked child repo) decides; only when
    there is something to show does the real `<diff command>` start, not waited on. Windows rows run it hidden (it
    opens its own viewer); WSL rows run it in a Windows Terminal tab in that folder. Contract: docs/diff-provider.md."""
    if UPDATES and UPDATES.updating:   # the restart at its end would lose the run's stop and warnings
        return False, UPDATE_BUSY["error"]
    cwd, host = row_of(body)
    cfg = t.wsl_config() if host == "wsl" else None
    if host == "wsl" and not cfg:
        t.log("web diff: WSL not set up")
        return False, "WSL not set up"
    local, why = _checked(local_dir(cwd, host, cfg))
    if not local:
        t.log(f"web diff: {why}")
        return False, why
    cmd = diff_command()
    if not diff_installed(host, cfg):
        t.log(f"web diff: not installed or turned off ({host}): {cmd!r}")
        return False, not_installed(cmd)
    repo = body.get("repo") or ""
    repos = repos_of(local)
    if repo not in repos:
        why = "no git repository in this folder" if not repos else f"not a repo here: {repo}"
        t.log(f"web diff: {why} ({local})")
        return False, why
    if host == "wsl":
        linux = posixpath.join(cwd, repo) if repo else cwd
        if any(c in linux for c in UNSAFE):
            t.log(f"web diff: refused, unsafe characters in {linux!r}")
            return False, f"this folder name cannot be passed to Windows Terminal: run {cmd} in WSL"
        argv, run_cwd, where = ["wsl.exe", "-d", cfg["distro"], "-u", cfg["user"], "--cd", linux, "--", "bash",
                                "-lc", f"{cmd} --plan"], None, f"{cfg['distro']}:{linux}"
    else:
        run_cwd = os.path.join(local, repo) if repo else local
        base = win_argv(cmd)
        if not base:
            t.log(f"web diff: cannot start {cmd!r} on Windows (not on PATH as an .exe)")
            return False, not_installed(cmd)
        argv, where = base + ["--plan"], run_cwd
        fkey = folder_key(run_cwd)
        with _runs_lock:
            if UPDATES and UPDATES.updating:
                return False, UPDATE_BUSY["error"]
            if fkey in _runs:
                return False, "a diff of this repo is still open: close its viewer first"
            _runs[fkey] = None
        held = [True]
        try:
            return _diff_run(host, cfg, cmd, argv, run_cwd, where, base, None, None, repo, fkey, held)
        finally:
            if held[0]:
                with _runs_lock:
                    _runs.pop(fkey, None)
    return _diff_run(host, cfg, cmd, argv, run_cwd, where, None, linux, cwd, repo, None, [False])


def _diff_run(host, cfg, cmd, argv, run_cwd, where, base, linux, cwd, repo, fkey, held):
    """The plan run, then the real run (show_diff's second half). held[0] is set False once a watch thread owns
    the reserved folder fkey (Windows)."""
    try:
        p = _plan(argv, run_cwd)
    except FileNotFoundError as e:
        t.log(f"web diff: plan failed in {where}: {e!r}")
        return False, not_installed(cmd)
    except (subprocess.TimeoutExpired, OSError) as e:
        t.log(f"web diff: plan failed in {where}: {e!r}")
        return False, "diff failed, see tracker.log"
    what, msg = _plan_says(p)
    if what == "fail":
        t.log(f"web diff: {msg} in {where}")
        return False, "diff failed, see tracker.log"
    if what == "stop":
        t.log(f"web diff: {msg} ({where})")
        return False, msg
    if host == "wsl":
        wt = shutil.which("wt.exe")
        name = repo or os.path.basename(cwd.rstrip("/")) or cwd
        run = [wt, "-w", "0", "new-tab", "--title", wt_escape(f"diff {name}"), "--suppressApplicationTitle",
               "wsl.exe", "-d", wt_escape(cfg["distro"]), "-u", wt_escape(cfg["user"]), "--cd", wt_escape(linux),
               "--", "bash", "-lc",
               f"{cmd}\\; exec bash"]
        start_cwd = None
    else:
        wt, run, start_cwd = True, base, run_cwd
    errfile = None
    try:
        if not wt:
            raise FileNotFoundError("wt.exe")
        if host == "wsl":
            with _runs_lock:   # an update may have started while the plan ran
                if UPDATES and UPDATES.updating:
                    return False, UPDATE_BUSY["error"]
                subprocess.Popen(run, cwd=start_cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        else:
            # Windows: stderr goes to a file, not a pipe (a viewer that outlives the provider would keep a pipe
            # open), and a daemon thread waits for the run, which lasts as long as the viewer is open.
            fd, errfile = tempfile.mkstemp(prefix=TEMP_PREFIX, suffix=".txt")
            with os.fdopen(fd, "wb") as ef:
                proc = subprocess.Popen(run, cwd=start_cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=ef, creationflags=NO_WINDOW)
            name = repo or os.path.basename(run_cwd.rstrip("\\/")) or run_cwd
            with _runs_lock:
                _runs[fkey] = proc
                _started[fkey] = time.time()
            try:
                threading.Thread(target=_watch, args=(proc, errfile, fkey, name, where), daemon=True).start()
            except RuntimeError as e:   # no thread: the run goes on unwatched, the folder is freed
                t.log(f"web diff: cannot watch the run in {where}: {e!r}")
                return True, msg
            held[0] = False
            errfile = None
    except FileNotFoundError as e:
        if host == "wsl":
            t.log(f"web diff: Windows Terminal not found: {e!r}")
            return False, f"Windows Terminal not found: run {cmd} in your WSL terminal"
        t.log(f"web diff: cannot start {cmd} in {where}: {e!r}")
        return False, "diff failed, see tracker.log"
    except OSError as e:
        t.log(f"web diff: cannot start {cmd} in {where}: {e!r}")
        return False, "diff failed, see tracker.log"
    finally:
        if errfile:
            try:
                os.remove(errfile)
            except OSError:
                pass
    t.log(f"web diff: started in {where}: {msg}")
    return True, msg


def _explorer_windows():
    """Handles of the visible File Explorer windows (class CabinetWClass). Lists windows, not processes."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    found = []
    buf = ctypes.create_unicode_buffer(64)

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(h, _):
        if u.IsWindowVisible(h) and u.GetClassNameW(h, buf, 64) and buf.value == "CabinetWClass":
            found.append(h)
        return True
    u.EnumWindows(each, 0)
    return found


def _title(h):
    import ctypes
    buf = ctypes.create_unicode_buffer(512)
    ctypes.windll.user32.GetWindowTextW(h, buf, 512)
    return buf.value


def _to_front(before, cwd):
    """The page server runs in the background, so Windows opens File Explorer behind the browser. Wait up to 3 s
    for a new File Explorer window, or (Windows 11 reuses windows and tabs) one whose title is the folder's name,
    and switch to it, as Alt+Tab does."""
    import ctypes
    name = os.path.basename(cwd.rstrip("\\/")) or cwd
    for n in range(30):
        time.sleep(0.1)
        wins = _explorer_windows()
        pick = [h for h in wins if h not in before]
        if not pick and n >= 5:
            pick = [h for h in wins if _title(h).rsplit(" - ", 1)[0] in (name, cwd)]
        if pick:
            _activate(pick[0])
            return True
    return False


def _activate(h):
    """Bring window h to the front. A background process may not do that on its own, so share input with the
    window in front (the browser) for the moment of the switch: the usual AttachThreadInput way."""
    import ctypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    if u.IsIconic(h):
        u.ShowWindow(h, 9)  # SW_RESTORE
    fg = u.GetForegroundWindow()
    them, me = u.GetWindowThreadProcessId(fg, None), k.GetCurrentThreadId()
    joined = bool(them and them != me and u.AttachThreadInput(me, them, True))
    try:
        u.BringWindowToTop(h)
        u.SetForegroundWindow(h)
    finally:
        if joined:
            u.AttachThreadInput(me, them, False)


def open_folder(body):
    cwd, why = folder_of(body)
    if not cwd:
        return False, why
    before = set()
    if os.name == "nt":
        try:
            before = set(_explorer_windows())
        except Exception as e:
            t.log(f"web open: cannot list windows: {e!r}")
    os.startfile(cwd)
    if os.name == "nt":
        threading.Thread(target=_safe_front, args=(before, cwd), daemon=True).start()
    return True, f"opened {cwd}"


def _safe_front(before, cwd):
    try:
        _to_front(before, cwd)
    except Exception as e:
        t.log(f"web open: cannot bring the window to the front: {e!r}")


def asks_test(text):
    """The page's ❓ patterns panel (issue #19): the ask_patterns in use, the skipped ones with the reason, and
    which one matches among the last "ask_paragraphs" paragraphs of text (#26); the same answer as `tracker.py asks
    --test`. "match" is the pattern or None, "paragraph" the matching paragraph (else the last one), "tested" the
    paragraphs tested, newest first. Settings are read now, so a change to tracker-config.json shows at the next
    test."""
    cfg = t.read_config()   # once: both settings from the same version of the file
    pats, bad = t.ask_patterns(cfg)
    n = t.ask_paragraphs(cfg)
    hit = t.asks_match(text, pats, n)
    return {"patterns": [p for p, _ in pats], "skipped": [[p, why] for p, why in bad], "paragraphs": n,
            "match": hit[0] if hit else None, "paragraph": hit[1] if hit else t.last_paragraph(text),
            "tested": t.last_paragraphs(text, n)}


BACKUP_LOCK = threading.Lock()


def backup():
    if not BACKUP_LOCK.acquire(blocking=False):   # an update holds it too
        return False, UPDATE_BUSY["error"] if UPDATES and UPDATES.updating else "a backup is already running"
    try:
        return t.run_backup()
    finally:
        BACKUP_LOCK.release()


def _hub_close(timeout=None):
    """Let no more pushes in (they are answered 503) and wait for the ones being received, so that nothing is written
    after the flush that follows; server_close() does not wait for request threads. False when one is still running
    after timeout (_HUB_JOIN) seconds."""
    with _hub_cv:
        _hub_state["closed"] = True
        return _hub_cv.wait_for(lambda: _hub_state["busy"] == 0, _HUB_JOIN if timeout is None else timeout)


def _net_enter(addr):
    """Take a place for a network request; False when none is free."""
    with _net_lock:
        if _net_open.get(addr, 0) >= _NET_MAX_ADDR or sum(_net_open.values()) >= _NET_MAX:
            return False
        _net_open[addr] = _net_open.get(addr, 0) + 1
        return True


def _net_leave(addr):
    with _net_lock:
        _net_open[addr] -= 1
        if not _net_open[addr]:
            del _net_open[addr]


class _NetReader(io.RawIOBase):
    """What a network client sends, with a limit on the whole time: a socket timeout alone starts again with every byte
    that arrives. First the limits of the request line and headers; body() moves on to those of the whole request."""

    def __init__(self, sock):
        self._sock = sock
        self._start = time.monotonic()
        self.head()

    def head(self):
        """The limits of a request line and headers, for each request of the connection. The time of the whole
        connection still counts from its start: a kept connection gets no new one."""
        self._until = min(time.monotonic() + _HEAD_TIME, self._start + _READ_TIME)
        self._room = _HEAD_MAX   # bytes that may still arrive; None: no limit (the caller knows how much it reads)

    def body(self):
        self._until, self._room = self._start + _READ_TIME, None

    def readable(self):
        return True

    def readinto(self, b):
        left = self._until - time.monotonic()
        if left <= 0:
            raise socket.timeout("request too slow")
        if self._room is not None:
            if not self._room:
                raise ConnectionAbortedError("headers too large")
            b = memoryview(b)[:self._room]
        self._sock.settimeout(min(left, _NET_TIMEOUT))
        try:
            n = self._sock.recv_into(b)
        finally:
            self._sock.settimeout(_NET_TIMEOUT)   # for the answer: one send has this long in all
        if self._room is not None:
            self._room -= n
        return n


def restart_now(server, note=""):
    """The one way a running server restarts itself, the jobs held (hold_jobs): _serve starts the new one once this
    one has closed its port."""
    t.log("page server restarting from the page" + note)
    server.restart = True
    threading.Thread(target=server.shutdown, daemon=True).start()


def press_update(server, up, confirmed):
    """(code, answer) of Update now. The update itself runs on a thread; this answers at once. confirmed: the second
    press, for a release that the other computers must take too."""
    with _update_press:
        def no(message, **more):
            return 409, dict({"ok": False, "message": message, "update": up.view()}, **more)
        if up.updating:
            return no(tu.BUSY_UPDATE)
        if not up.offer or up.offer["cannot"]:   # nothing known yet, or it may have been put right since
            up.check(manual=True)
        offer = up.offer
        if not offer:
            return no(up.note or tu.NO_RELEASE)
        if offer["cannot"]:
            return no(offer["cannot"])
        if offer["breaks"] and not confirmed:
            return no(tu.BREAKS, confirm=True)
        # Lock order, everywhere: _update_press, the jobs (hold_jobs), BACKUP_LOCK, _runs_lock. Nothing that holds
        # _runs_lock takes another of them.
        busy = hold_jobs()
        if busy:
            return no(busy["error"])
        if not BACKUP_LOCK.acquire(blocking=False):
            release_jobs()
            return no(tu.BUSY_BACKUP)
        with _runs_lock:   # looked at and claimed in one: show_diff asks again under this lock
            running = bool(_runs)
            if not running:
                up.updating = offer["tag"]
        if running:
            BACKUP_LOCK.release()
            release_jobs()
            return no(RESTART_BUSY["error"])
        server.changed = next(_changes)
    answer = {"ok": True, "message": "Updating", "update": up.view()}
    try:
        threading.Thread(target=_update_run, args=(server, up, offer), daemon=True).start()
    except RuntimeError as e:
        t.log(f"update: cannot start: {type(e).__name__}")
        up.updating = ""
        BACKUP_LOCK.release()
        release_jobs()
        return 409, {"ok": False, "message": "the update could not be started: see tracker.log", "update": up.view()}
    return 200, answer


def _update_run(server, up, offer):
    ok = False
    try:
        # the page of this run, until it ends or the files are back
        _FROZEN.update(page=page(), all=all_page(), ps1=notify_script())
        ok, _ = up.run(offer, {"run": RUN, "pid": os.getpid(), "port": PORT, "python": pythonw() or sys.executable})
    except Exception as e:
        t.log(f"update: {type(e).__name__}")
    finally:
        BACKUP_LOCK.release()
        if ok:
            restart_now(server, f" to update to {offer['tag']}")   # the jobs stay held, as for Restart server
        else:
            # from the files, asked now: the state may not have taken how it ended
            ran, now = up.started, h.head(up.clone)
            if ran == offer["commit"] and now == up.before != ran and h.files_are(up.clone, now, ran) == "old":
                # finishing went back under a run of the newer code: the next one is on the files there are
                restart_now(server, " after going back")
            else:
                # else this run keeps its own page: the files are not those its code was started from
                if (h.files_are(up.clone, up.before or ran, ran) == "new" if ran == offer["commit"]
                        else h.files_are(up.clone, ran, offer["commit"]) == "old"):
                    _FROZEN.clear()
                up.updating = ""
                release_jobs()
                server.changed = next(_changes)


class Handler(BaseHTTPRequestHandler):
    """A request from a network client (th.is_network: any address that is not loopback) is refused with 403 before
    anything else is looked at, its Host header included, unless it is POST /api/push, GET /all or GET /api/all while
    hub mode is on: _push, _viewer. parse_request refuses the methods that have no do_ function, do_GET and do_POST
    the rest."""
    server_version = "tracker"

    def handle_one_request(self):
        if self._net_reader is not None:
            self._net_reader.head()
        super().handle_one_request()

    def setup(self):
        if HUB_ON:
            self.timeout = _NET_TIMEOUT
        super().setup()
        self._net_reader = None
        if th.is_network(self._client_ip()):
            self.rfile.close()
            self._net_reader = _NetReader(self.connection)
            self.rfile = io.BufferedReader(self._net_reader)

    def handle(self):
        """A network request is served only when a place is free, else its connection is closed unread. Requests from
        this machine take no place, so the network cannot keep the owner from the page."""
        if self._net_reader is None:
            return super().handle()
        addr = self._client_ip()
        if not _net_enter(addr):
            if not _all_seen.get("busy"):   # once per run: a flood must not fill the log
                _all_seen["busy"] = True
                t.log(f"web: too many network requests at once, one from {addr} closed unanswered (at most "
                      f"{_NET_MAX_ADDR} per address, {_NET_MAX} in all; logged once per run)")
            return None
        try:
            return super().handle()
        finally:
            _net_leave(addr)

    def parse_request(self):
        if not super().parse_request():
            return False
        if self._net_reader is not None:
            self._net_reader.body()
        if self.command in ("GET", "POST") or not th.is_network(self._client_ip()):
            return True   # on loopback another method gets the library's 501
        self._refuse()
        return False      # answered

    def log_message(self, *a):
        pass

    def _host_ok(self):
        return self.headers.get("Host", "") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def _client_ip(self):
        return self.client_address[0]

    def _send(self, code, body, ctype="application/json", headers=()):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        if self.command == "POST" and getattr(self, "_bumps", False):
            self.server.changed = next(_changes)
        self.send_response(code)
        self.send_header("Content-Type", ctype if ctype.startswith("image/") else ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def _refuse(self):
        """403, after reading the body (see do_POST)."""
        try:
            n = min(max(int(self.headers.get("Content-Length") or 0), 0), 10000)
        except ValueError:
            n = 0
        if n:
            self.rfile.read(n)
        self._send(403, '{"error":"forbidden"}')

    def _viewer(self, query):
        """(ok, set_cookie) of th.viewer_ok for this network request. Without a usable hub file there is no key and
        nobody gets in. Nor with a key th.key_ok refuses; the answer is the same 401."""
        data, _ = th.read_hub()
        key = data["viewer_key"] if data else None
        if key and not th.key_ok(key):
            if not _all_seen.get("key"):   # once per run: a viewer must not be able to flood the log
                _all_seen["key"] = True
                t.log("web: " + th.KEY_PROBLEM)
            key = None
        return th.viewer_ok(key, query, self.headers.get("Cookie"))

    def _all_get(self, route, headers=()):
        """Answer GET /all (the page as it is on disk: it holds no token) or GET /api/all; the caller has decided
        that this client may see them."""
        try:
            code, ctype = 200, "text/html" if route == "/all" else "application/json"
            body = all_page() if route == "/all" else json.dumps(all_answer(th.is_network(self._client_ip())))
        except Exception as e:
            t.log(f"web {route} error: {e!r}")
            code, ctype, body, headers = 500, "application/json", '{"error":"error, see tracker.log"}', ()
        self._send(code, body, ctype, _NOREF + tuple(headers))

    def _drain(self, n):
        """Read and drop n bytes of body: on Windows, closing a socket with unread data resets the connection, and the
        client would not see the answer."""
        while n > 0:
            got = len(self.rfile.read(min(n, 65536)))
            n = n - got if got else 0

    def _push(self, network):
        """POST /api/push: a snapshot or heartbeat from another machine. Its size, Host and Bearer token are judged
        from the headers, so the body of a push that is refused for one of them is dropped, never kept; HUB.receive
        then checks the token again with the body. The page token is never asked here (a sender has none). The Host
        is checked only on loopback (DNS rebinding): a sender on the network uses this machine's name."""
        try:
            n = max(int(self.headers.get("Content-Length") or 0), 0)   # a negative read would wait for the client
        except ValueError:
            n = 0
        if n > th.PUSH_MAX:
            if n <= 2 * th.PUSH_MAX:
                self._drain(n)
            else:
                self.close_connection = True
            return self._send(413, '{"error":"too large"}')
        if not network and not self._host_ok():
            self._drain(n)
            return self._send(403, '{"error":"forbidden"}')
        if not HUB.authorize(self.headers.get("Authorization"), self._client_ip()):
            self._drain(n)
            return self._send(401, '{"error":"token"}')
        raw = self.rfile.read(n) if n else b""
        with _hub_cv:
            closed = _hub_state["closed"]
            if not closed:
                _hub_state["busy"] += 1
        if closed:
            return self._send(503, '{"error":"hub stopping"}')
        try:
            status, answer = HUB.receive(self.headers.get("Authorization"), raw, self._client_ip())
        except Exception as e:
            t.log(f"web /api/push error: {e!r}")
            status, answer = 500, {"error": "error, see tracker.log"}
        finally:
            with _hub_cv:
                _hub_state["busy"] -= 1
                _hub_cv.notify_all()
        self._send(status, b"" if status == 204 else json.dumps(answer))

    def _moves(self, network):
        """POST /api/moves: a machine asks which session moves wait for it. Judged like a push, and answered only with
        the offers to the machine its token is bound to."""
        try:
            n = max(int(self.headers.get("Content-Length") or 0), 0)
        except ValueError:
            n = 0
        if n > tp.PROOF_MAX:
            self.close_connection = True
            self._drain(min(n, 65536))
            return self._send(413, '{"error":"too large"}')
        self._drain(n)   # the body says nothing: the token says who asks
        if not network and not self._host_ok():
            return self._send(403, '{"error":"forbidden"}')
        auth = self.headers.get("Authorization")
        if not HUB.authorize(auth, self._client_ip()):
            return self._send(401, '{"error":"token"}')
        with _hub_cv:
            closed = _hub_state["closed"]
            if not closed:
                _hub_state["busy"] += 1
        if closed:
            return self._send(503, '{"error":"hub stopping"}')
        try:
            mid = HUB.machine_of(auth)
            offers = HUB.moves_for(mid) + tracker_news.clean(own_offers(mid), mid) if mid else []
            status, answer = 200, {"moves": offers[:tracker_news.MAX_OFFERS]}
        except Exception as e:
            t.log(f"web /api/moves error: {type(e).__name__}")
            status, answer = 500, {"error": "error, see tracker.log"}
        finally:
            with _hub_cv:
                _hub_state["busy"] -= 1
                _hub_cv.notify_all()
        self._send(status, json.dumps(answer))

    def _prove(self, network):
        """POST /api/prove: a sender asks this hub to prove it holds their pairing before it sends its token. After a
        proof the connection stays open for the push. A proxy may reuse it for later proofs and pushes; the time limit
        of the connection (_NetReader) still counts from its start."""
        try:
            n = max(int(self.headers.get("Content-Length") or 0), 0)
        except ValueError:
            n = 0
        if n > tp.PROOF_MAX:
            self.close_connection = True
            self._drain(min(n, 65536))
            return self._send(413, '{"error":"too large"}')
        raw = self.rfile.read(n) if n else b""
        if not network and not self._host_ok():
            return self._send(403, '{"error":"host"}')
        with _hub_cv:   # it may write (an expired join code): counted like a push, so none lands after the flush
            closed = _hub_state["closed"]
            if not closed:
                _hub_state["busy"] += 1
        if closed:
            return self._send(503, '{"error":"hub stopping"}')
        try:
            status, answer = HUB.prove(raw, self._client_ip())
        finally:
            with _hub_cv:
                _hub_state["busy"] -= 1
                _hub_cv.notify_all()
        if status == 200 and self.request_version == "HTTP/1.1":
            self.protocol_version = "HTTP/1.1"
            self.close_connection = False
        self._send(status, json.dumps(answer))

    def do_GET(self):
        ours = (self.headers.get("X-Tracker-Token") == TOKEN and self._host_ok()   # a page of this run
                and not th.is_network(self._client_ip()))
        with self.server.pagewatch.asking(self.headers.get("X-Tracker-Page") if ours else None):
            self._get()

    def _get(self):
        route, _, query = self.path.partition("?")
        if th.is_network(self._client_ip()):
            if not HUB_ON or route not in ("/all", "/api/all"):
                return self._refuse()
            ok, cookie = self._viewer(query)
            if not ok:   # one answer for a missing and a wrong key
                return self._send(401, '{"error":"viewer key"}', headers=_NOREF)
            return self._all_get(route, (("Set-Cookie", cookie),) if cookie else ())
        if not self._host_ok():
            return self._send(403, '{"error":"host"}')
        if route in ("/", "/index.html"):
            return self._send(200, page().replace("__TOKEN__", TOKEN).replace("__RUN__", RUN), "text/html")
        if HUB_ON and route in ("/all", "/api/all"):
            return self._all_get(route)
        wsl = "wsl=0" not in query.split("&")
        if wsl and route in ("/api/sessions", "/api/status"):
            _page_wsl[0] = time.time()   # the WSL box is ticked: notifications may read WSL too
        if route == "/manifest.webmanifest":
            return self._send(200, MANIFEST, "application/manifest+json")
        if route in ("/icon-192.png", "/icon-512.png"):
            return self._send(200, icon_png(int(route[6:9])), "image/png")
        if route == "/sw.js":
            return self._send(200, SERVICE_WORKER, "text/javascript")
        if route == "/api/sessions":
            if HUB_ON:
                own_config()   # only to remember that rows are hidden from /all
            server, show_all = self.server, "all=1" in query.split("&")
            # what the page did, and a move job that went on by itself: no list from before it is given
            gen = (server.changed, tuple((j["id"], j["state"]) for j in MOVING.view() + switch_view()))
            have = urllib.parse.parse_qs(query).get("have", [""])[0]
            snap = server.lists.get((show_all, wsl), gen, lambda: page_list(server, show_all, wsl), have)
            return self._send(200, json.dumps(snap, default=str))
        if route == "/api/status":
            status = t.live_status(wsl=wsl)
            try:   # the hub lines too, as this poll is the fast one: a failed send shows within seconds
                hubs = t.hub_list()
                if hubs:
                    status = dict(status, hubs=tp.hub_status(PUSH, hubs))
            except Exception as e:
                t.log(f"web /api/status error: {type(e).__name__}")
            if start_moves():   # only on this route: never in the push, /all or the MCP tools
                waiting = heard_here()
                MOVING.drop_outdated(waiting)
                incoming = [{k: x[k] for k in ("id", "ids", "name", "from", "at", "here", "hub")} for x in waiting]
                status = dict(status, moves={"computers": MOVES.computers, "jobs": MOVING.view(),
                                             "incoming": incoming})
            if start_switches():
                name_status_profiles(status)
                status = dict(status, switches=SWITCHING.view())
            # this computer's own page only, as the update routes are
            if UPDATES and self._host_ok() and self.headers.get("X-Tracker-Token") == TOKEN:
                status = dict(status, update=UPDATES.view())
            return self._send(200, json.dumps(status))
        if self.path == "/ping":
            return self._send(200, json.dumps({"app": "claude-tracker", "run": RUN}))
        # the Hub setup screen's one state read (D-05), never a secret. It answers without the page token too, but only
        # a read with it settles pending joins and asks the firewall: any page in this browser can send a plain GET.
        if route == "/api/setup":
            try:
                return self._send(200, json.dumps(setup_state(self.headers.get("X-Tracker-Token") == TOKEN)))
            except Exception as e:   # the type only
                t.log(f"web /api/setup error: {type(e).__name__}")
                return self._send(500, '{"error":"error, see tracker.log"}')
        if route == "/api/config":   # the Settings screen's read (D-08, D-39): loopback only, also in hub mode
            try:
                return self._send(200, json.dumps(dict(t.config_state(), connections=t.connection_state())))
            except Exception as e:   # the type only
                t.log(f"web /api/config error: {type(e).__name__}")
                return self._send(500, '{"error":"error, see tracker.log"}')
        if route == "/api/session-move":   # the Session move section's read: loopback only, also in hub mode
            try:
                import tracker_pack   # here, not at the top: the single-file WSL copy has no tracker_pack.py
                import tracker_check
                return self._send(200, json.dumps(dict(tracker_pack.stored(),
                                                       check=tracker_check.command("session-check"))))
            except Exception as e:   # the type only
                t.log(f"web /api/session-move error: {type(e).__name__}")
                return self._send(500, '{"error":"error, see tracker.log"}')
        self._send(404, '{"error":"not found"}')

    # ---- Hub setup routes (04.1-05): behind the network, Host and page-token checks of do_POST
    SETUP_POSTS = {"/api/hub/create": "_hub_create", "/api/hub/stop": "_hub_stop", "/api/hub/code": "_hub_code",
                   "/api/hub/cancel": "_hub_cancel", "/api/hub/accept": "_hub_accept",
                   "/api/hub/remove": "_hub_remove", "/api/hub/join": "_hub_join", "/api/hub/leave": "_hub_leave",
                   "/api/setup-choice": "_setup_choice", "/api/timezone": "_set_timezone",
                   "/api/config": "_set_config", "/api/notify/mute": "_set_mute",
                   "/api/config/reset": "_reset_config", "/api/connections": "_set_connection",
                   "/api/session-move": "_set_move", "/api/session-move-out": "_move_out",
                   "/api/session-move-stop": "_move_stop", "/api/session-move-back": "_move_back",
                   "/api/session-move-in": "_move_in", "/api/session-move-check": "_move_check",
                   "/api/session-move-look": "_move_look", "/api/profile-move-look": "_switch_look",
                   "/api/profile-move": "_switch_press", "/api/profile-move-stop": "_switch_stop",
                   "/api/update": "_update"}

    def _restart(self, change=None, note=""):
        """(code, answer) of a restart request, shared by Restart server and the hub flag routes. An open diff run
        refuses first, before change() writes anything; change() returns (code, answer), and an answer without
        "restart": true is the answer as it is (no restart). Otherwise the restart flag is set and the server is shut
        down (before the reply is sent: a reply that fails to send must not leave the flag for a later Stop)."""
        if _runs:   # open diff runs live only in this process: a new one would lose their stop and warnings
            return 409, RESTART_BUSY
        busy = hold_jobs()   # a pack or a copy being made must not be cut off
        if busy:
            return 409, busy
        if change is not None:
            restarting = False
            try:
                code, answer = change()
                restarting = code == 200 and answer.get("restart") is True
            finally:
                if not restarting:
                    release_jobs()
            if not restarting:
                return code, answer
        restart_now(self.server, note)
        return 200, {"ok": True, "message": "Restarting", "restart": True}

    def _update(self, raw):
        """Check now, Update now, Later: {"do": <one of four words>}. Nothing else of the request is used: the release
        is the one this server found itself."""
        body = self._body(raw)
        do = body.get("do") if body is not None and len(body) == 1 else None
        if do not in ("check", "now", "now-all", "later"):
            return 400, {"ok": False, "message": UPDATE_BODY}
        up = UPDATES
        if up is None:
            return 409, {"ok": False, "message": "updates are not available in this run"}
        if do == "check":
            up.check(manual=True)
            return 200, {"ok": True, "message": up.note, "update": up.view()}
        if do == "later":
            if not up.later():
                return 409, {"ok": False, "message": tu.BUSY_UPDATE, "update": up.view()}
            return 200, {"ok": True, "message": "", "update": up.view()}
        return press_update(self.server, up, do == "now-all")

    def _setup_post(self, raw):
        try:
            code, answer = getattr(self, self.SETUP_POSTS[self.path])(raw)
        except Exception as e:   # the type only: the body may hold a code or a token
            t.log(f"web {self.path} error: {type(e).__name__}")
            code, answer = 400, {"ok": False, "message": SETUP_ERROR}
        self._send(code, json.dumps(answer))

    @staticmethod
    def _body(raw, empty_ok=False):
        """The JSON object of a body, or None."""
        try:
            body = json.loads(raw or (b"{}" if empty_ok else b""))
        except (ValueError, RecursionError):   # RecursionError: a deeply nested body such as "[[[[..."
            return None
        return body if isinstance(body, dict) else None

    def _hub_create(self, raw):
        def change():
            before = th.hub_flag()
            problem = th.set_hub_flag(True)
            if problem:
                return 400, {"ok": False, "message": problem}
            if not before or th.hub_mode() != HUB_ON:
                return 200, {"ok": True, "message": "Restarting", "restart": True}
            return 200, {"ok": True, "message": SETUP_ALREADY_HUB, "restart": False}
        return self._restart(change, " (Create hub)")

    def _hub_stop(self, raw):
        def change():
            before = th.hub_flag()
            problem = th.set_hub_flag(False)
            if problem:
                return 400, {"ok": False, "message": problem}
            if before or th.hub_mode() != HUB_ON:
                return 200, {"ok": True, "message": "Restarting", "restart": True}
            return 200, {"ok": True, "message": SETUP_STAYS_ON if th.hub_mode() else SETUP_NOT_HUB, "restart": False}
        return self._restart(change, " (Stop being a hub)")

    def _hub_code(self, raw):
        """Make a join code (D-19): only while this run is a hub. The code and the line exist only in this answer."""
        if not HUB_ON:
            return 409, {"ok": False, "message": SETUP_CODE_NOT_HUB}
        body = self._body(raw, True)
        if body is None or not isinstance(body.get("label", ""), str):
            return 400, {"error": "bad body"}
        name, ipv4 = hub_addresses()
        named = [name] if th.valid_join_host(name) else []
        hosts = (named + ipv4)[:th.JOIN_HOSTS_MAX]
        if not hosts:
            return 400, {"ok": False, "message": SETUP_NO_ADDRESS}
        ipv4 = hosts[len(named):]
        made, problem = th.make_join_code(hosts, PORT, body.get("label", ""))
        if problem:
            return 400, {"ok": False, "message": problem}
        t.log(f"hub: join code made on the page (ref {made['ref']})")
        return 200, {"ok": True, "name": name, "ipv4": ipv4, "port": PORT, "code": made["code"], "line": made["line"],
                     "ref": made["ref"], "label": made["label"], "valid_until": made["valid_until"],
                     "message": SETUP_CODE_MADE}

    def _hub_accept(self, raw):
        """Add a machine from a pairing code (D-13, D-14): only a hub of this run. The body, the code and the token
        are never logged or echoed; the running HUB reads the hub file at the next push, so no restart."""
        if not HUB_ON:
            return 409, {"ok": False, "message": SETUP_ACCEPT_NOT_HUB}
        body = self._body(raw)
        if body is None or not isinstance(body.get("code"), str):
            return 400, {"error": "bad body"}
        label, problem = th.accept_code(body["code"])
        if problem:
            return 400, {"ok": False, "message": problem}
        t.log(f'hub: machine "{label}" added from a pairing code on the page')
        return 200, {"ok": True, "label": label,
                     "message": f'Added "{label}": its sessions show on /all within {tp.PUSH_EVERY} seconds.'}

    def _hub_remove(self, raw):
        """Remove a machine by label: the function `hub-serve --remove-machine` calls (D-16)."""
        body = self._body(raw)
        if body is None or not isinstance(body.get("label"), str):
            return 400, {"error": "bad body"}
        label = body["label"].strip()
        removed, problem = th.remove_machine(body["label"])
        if problem:
            return 400, {"ok": False, "message": problem}
        if not removed:
            return 400, {"ok": False, "message": f'No machine labelled "{label}".'}
        t.log(f'hub: machine "{label}" removed on the page')
        return 200, {"ok": True, "message": f'Removed "{label}".' + (SETUP_TURN_OFF if HUB_ON and not th.hub_mode()
                                                                    else "")}

    def _hub_cancel(self, raw):
        """Cancel a pending join code by its ref (D-21). Not tied to HUB_ON: a code left from an earlier run can
        still be cancelled."""
        body = self._body(raw)
        if body is None or not isinstance(body.get("ref"), str):
            return 400, {"error": "bad body"}
        cancelled, problem = th.cancel_join_code(body["ref"])
        if problem:
            return 400, {"ok": False, "message": problem}
        if not cancelled:
            return 400, {"ok": False, "message": SETUP_NO_CODE}
        t.log(f"hub: join code {body['ref']} cancelled on the page")
        return 200, {"ok": True, "message": SETUP_CODE_CANCELLED}

    # ---- Join hub (04.1-06): this machine becomes a sender
    @staticmethod
    def _sending_to(url):
        """Does this machine send to url with an accepted token (a hub in the config, a token here, no waiting join)?"""
        waiting = {u for u, e in _pending().items() if not e["expired"]}
        return url in t.hubs_config()[0] and url in t.hub_tokens() and url not in waiting

    def _hub_join(self, raw):
        """Join hub (D-11, D-12, D-20). An address alone: probe it, make a pairing code, store the hub, a new token
        and the pending join at once, start sending, answer the code (it exists only in this answer). A join line
        made by the hub, or an address plus its join code: check the token with one push, then store and send."""
        body = self._body(raw)
        if body is None or not isinstance(body.get("address"), str) or not isinstance(body.get("code", ""), str):
            return 400, {"error": "bad body"}
        fields, problem = th.read_join(body["address"], body.get("code", ""))
        if problem:
            return 400, {"ok": False, "message": problem}
        if fields is not None:
            return self._join_with_code(fields)
        url = t.hub_address(body["address"], DEFAULT_PORT)   # DEFAULT_PORT is read here, never copied
        if url is None:
            return 400, {"ok": False, "message": SETUP_BAD_ADDRESS}
        host = t.hub_host(url)
        pending_upkeep()   # a join the hub has accepted is cleared first: Make a new code never replaces its token
        if self._sending_to(url):
            return 400, {"ok": False, "message": SETUP_ALREADY_SENDING.format(host=host)}
        if _code_on_its_way(_pending().get(url)):
            return 400, {"ok": False, "message": SETUP_CODE_ON_ITS_WAY.format(host=host)}
        info = t.read_machine()[0]
        if info is None:
            return 400, {"ok": False, "message": SETUP_NO_MACHINE}
        ok, line = tp.probe_hub(url)
        if not ok:
            return 400, {"ok": False, "message": SETUP_PROBE_PROBLEM.format(host=host, line=line)}
        # for a hub that does proofs, the token is one that is never sent without a proof
        kind = tp.hub_kind(url)
        if kind is None:   # not the same as an older hub: a token made now could be sent without a proof later
            return 400, {"ok": False, "message": SETUP_CHECK_FAILED.format(host=host)}
        token = (tp.PROOF_TOKEN if kind == "proves" else "") + secrets.token_urlsafe(32)
        created = int(time.time())
        try:   # made before anything is stored, so a failure leaves nothing
            code = th.make_pair_code(info["id"], t.machine_label(), token, created)
        except ValueError:
            return 400, {"ok": False, "message": SETUP_NO_MACHINE}
        _, problem = t.hub_store(url, token, pending=created)
        if problem:
            return 400, {"ok": False, "message": problem}
        start_push()   # False only while this run closes: the next run starts the thread, the hub has a token now
        self._record_join()
        valid_until = tp.utc_iso(created + th.PAIR_CODE_TTL)
        t.log(f"hub: Join hub {host} from the page: pairing code made, valid until {valid_until}")
        return 200, {"ok": True, "code": code, "host": host, "address": url, "valid_until": valid_until,
                     "message": SETUP_CODE_MESSAGE.format(host=host, minutes=th.PAIR_CODE_TTL // 60)}

    @staticmethod
    def _probe_all(urls, token):
        """(url, "reachable") for the first url, in the line's order, that answers like a hub, else (None, the first
        url's probe line). When several answer, one that proves it made this token goes first. All are probed at the
        same time within one shared deadline of about one probe timeout, so a line of unreachable addresses cannot hold
        the request for one timeout each. When none that answered has proved itself by then, the proofs still running
        get one more such time, so a slow hub is not passed over for a fast other tracker. Never raises."""
        results = [None] * len(urls)
        proven = [False] * len(urls)

        def probe(i, u):
            try:
                results[i] = tp.probe_hub(u)
                if len(urls) > 1 and results[i][0]:
                    proven[i] = tp.hub_proves(u, token)
            except Exception:
                results[i] = (False, "not reachable")
        workers = [threading.Thread(target=probe, args=(i, u), name="tracker-probe", daemon=True)
                   for i, u in enumerate(urls)]
        for w in workers:
            w.start()
        deadline = time.monotonic() + tp.PROBE_TIMEOUT + 1
        for w in workers:
            w.join(max(0.0, deadline - time.monotonic()))
        deadline = time.monotonic() + tp.PROBE_TIMEOUT + 1
        for i, w in enumerate(workers):
            while (w.is_alive() and results[i] is not None and results[i][0] and not any(proven)
                   and time.monotonic() < deadline):
                w.join(0.05)
        reachable = [u for u, r in zip(urls, list(results)) if r is not None and r[0]]
        if reachable:
            return next((u for u, ok in zip(urls, list(proven)) if ok), reachable[0]), "reachable"
        first = results[0]
        return None, first[1] if first is not None else "no answer"

    @staticmethod
    def _record_join():
        """A join answers the first-run choice: "join" is recorded when none is, so an expired join never brings the
        choice back. A problem is logged once and never changes the join's answer."""
        if t.setup_choice() is None:
            problem = t.set_setup_choice("join")
            if problem:
                _upkeep_log(f"hub: setup choice not recorded: {problem}")

    def _hub_leave(self, raw):
        """Leave hub (D-16): what `tracker.py hub --remove` does, through the same function."""
        body = self._body(raw)
        if body is None or not isinstance(body.get("address"), str):
            return 400, {"error": "bad body"}
        url = t.hub_address(body["address"], DEFAULT_PORT)
        if url is None:
            return 400, {"ok": False, "message": SETUP_BAD_ADDRESS}
        host = t.hub_host(url)
        token = next((h["token"] for h in t.hub_list() if h["url"] == url), None)
        removed, problem = t.hub_unstore(url)
        if problem:   # a problem is a failure even when removed is True
            return 400, {"ok": False, "message": problem}
        if not removed:
            return 400, {"ok": False, "message": SETUP_NOT_SENDING.format(host=host)}
        tp.forget(PUSH, url, token)
        t.log(f"hub: left {host} from the page")
        return 200, {"ok": True, "message": SETUP_LEFT.format(host=host)}

    def _setup_choice(self, raw):
        """Record the answer to the first-run choice (D-15): "single", "create" or "join"."""
        body = self._body(raw)
        if body is None or not isinstance(body.get("choice"), str):
            return 400, {"error": "bad body"}
        problem = t.set_setup_choice(body["choice"])
        if problem:
            return 400, {"ok": False, "message": problem}
        return 200, {"ok": True}

    def _set_timezone(self, raw):
        """Set the Region (D-07): {"timezone": "<Area/City or UTC>"}, plus "seed": true for the page's first-load fill
        (D-23: refused with 409 once the Region was chosen); answers carry only a zone that passed."""
        body = self._body(raw)
        if body is None or not isinstance(body.get("timezone"), str):
            return 400, {"ok": False, "message": REGION_BAD_BODY}
        if "seed" in body and body["seed"] is not True:   # only the boolean true is a seed
            return 400, {"ok": False, "message": REGION_BAD_BODY}
        zone = body["timezone"]
        seed = body.get("seed") is True
        outcome, problem = t.set_timezone(zone, seed=seed)
        if problem:
            return 400, {"ok": False, "message": problem}
        if outcome == "chosen":
            return 409, {"ok": False, "message": REGION_CHOSEN}
        if outcome == "written":   # one plain line per change; the zone passed valid_timezone, so it is safe to log
            if seed:
                t.log(f"page server: Region set to {zone} from the browser's zone (first page load)")
            else:
                t.log(f"page server: Region set to {zone} from the page")
        text = REGION_SAME if outcome == "same" else REGION_SET
        return 200, {"ok": True, "timezone": zone, "message": text.format(zone=zone)}

    # ---- Settings (05.1-04): every write goes through the tracker function that owns the file and its lock
    def _set_config(self, raw):
        """Save or remove one key of tracker-config.json (D-09): {"key": <setting>, "value": <JSON>} or {"key":
        <setting>, "remove": true}. The answer is set_config_key's own message; nothing is logged (P4-4)."""
        body = self._body(raw)
        if (body is None or not isinstance(body.get("key"), str) or not body["key"].strip()
                or ("value" in body) == ("remove" in body) or ("remove" in body and body["remove"] is not True)):
            return 400, {"ok": False, "message": CONFIG_BAD_BODY}
        if "remove" in body:
            ok, msg = t.set_config_key(body["key"], remove=True)
        else:
            ok, msg = t.set_config_key(body["key"], value=body["value"])
        return (200 if ok else 400), {"ok": ok, "message": msg}

    def _set_mute(self, raw):
        """Mute or unmute one session or one project (D-10): {"session": <row id>, "muted": bool} or {"area": {"env",
        "name"}, "muted": bool}. A session's earlier ids after /clear come from the server's rows (_row_prev),
        never from the body (D-06); a project gets none. The answer is set_notify_mute's own message."""
        body = self._body(raw)
        if (body is None or not isinstance(body.get("muted"), bool) or ("session" in body) == ("area" in body)
                or ("session" in body and not (isinstance(body["session"], str) and body["session"]))
                or ("area" in body and not isinstance(body["area"], dict))):
            return 400, {"ok": False, "message": MUTE_BAD_BODY}
        if "session" in body:
            s = body["session"]
            ok, msg = t.set_notify_mute(session=s, muted=body["muted"], prev=_row_prev(s))
        else:
            ok, msg = t.set_notify_mute(area=body["area"], muted=body["muted"])
        return (200 if ok else 400), {"ok": ok, "message": msg}

    def _reset_config(self, raw):
        """Reset to last or Reset to default (D-11): {"to": "last"} or {"to": "default"}. One fixed log line when it
        was done; the answer is reset_config's own message."""
        body = self._body(raw)
        to = body.get("to") if body is not None else None
        if not isinstance(to, str) or to not in ("last", "default"):
            return 400, {"ok": False, "message": RESET_BAD_BODY}
        ok, msg = t.reset_config(to)
        if ok:
            t.log(f"page server: Reset to {to} from the page: {msg}")
        return (200 if ok else 400), {"ok": ok, "message": msg}

    def _set_connection(self, raw):
        """Save "hubs" or "profiles" into tracker-machine.json (D-39): {"key": <text>, "value": <JSON>}, no "remove".
        set_connection checks the key and the value, runs the one-time move first and never touches the hub tokens
        (A-7); the answer is its own message. A new or changed profile folder must be inside the home folder
        (page_profiles_problem)."""
        body = self._body(raw)
        if body is None or not isinstance(body.get("key"), str) or "value" not in body or "remove" in body:
            return 400, {"ok": False, "message": CONN_BAD_BODY}
        why = t.page_profiles_problem(body["value"]) if body["key"] == "profiles" else ""
        ok, msg = (False, why) if why else t.set_connection(body["key"], body["value"])
        return (200 if ok else 400), {"ok": ok, "message": msg}

    def _set_move(self, raw):
        """Save the session move settings: {"folder", "projects", "personal"}, each one optional (absent: left as
        stored). tracker_pack.setup checks and writes them, and its refusal is the answer. An empty path is refused
        here: setup would store it, and neither it nor move-setup is meant to clear a folder."""
        import tracker_pack
        if not tracker_pack.WINDOWS:
            return 400, {"ok": False, "message": MOVE_NOT_WINDOWS}
        body = self._body(raw)
        if body is None or len(raw) >= 10000 or set(body) - {"folder", "projects", "personal"}:
            return 400, {"ok": False, "message": MOVE_BAD_BODY}
        paths = [body[k] for k in ("folder", "projects") if k in body]
        personal = body.get("personal", [])
        if not (all(isinstance(p, str) for p in paths) and isinstance(personal, list)
                and all(isinstance(p, str) and p for p in personal)):
            return 400, {"ok": False, "message": MOVE_BAD_BODY}
        if not all(p.strip() for p in paths):
            return 400, {"ok": False, "message": MOVE_EMPTY}
        # as for profile folders: another account on this computer can reach the page, and must not choose where whole
        # conversations are written, or the folder a moved session is opened in
        now = tracker_pack.stored()
        for k in ("folder", "projects"):
            if k in body and body[k] != now[k] and os.path.isabs(body[k]) and not t._in_home(body[k]):
                return 400, {"ok": False, "message": MOVE_OUTSIDE.format(option="--" + k)}
        try:
            tracker_pack.setup(body.get("folder"), body.get("projects"), body.get("personal"))
        except tracker_pack.Refused as e:
            return 400, {"ok": False, "message": str(e)}
        start_moves()
        start_switches()
        return 200, {"ok": True, "message": "Saved."}

    # ---- Move out and Take back (tracker_moving): the request only asks, the worker does the work
    def _move_row(self, body):
        """(the Windows session row of body["id"], its IDs), or (None, the answer that says why not). The row and its
        folder are the server's own; nothing else of the request is used."""
        if not start_moves():
            return None, (400, {"ok": False, "message": MOVE_OFF})
        r, answer = Handler._listed_row(body)[:2]
        return r, answer

    @staticmethod
    def _listed_row(body):
        """(row, its IDs, every row), or (None, the answer that says why not, [])."""
        sid = body.get("id")
        if not (isinstance(sid, str) and tracker_move._SESSION.fullmatch(sid)):
            return None, (400, {"ok": False, "message": MOVE_BAD_BODY}), []
        with t.deferring():   # without WSL, which a move never needs and which may hang
            rows, _, _ = t.collect(show_all=True, wsl=False)
        r = _find_row(rows, body)
        if not r:   # also a WSL session
            return None, (400, {"ok": False, "message": "that session is not in the list: reload the page (only a "
                                                        "Windows session you worked in can be moved)"}), []
        if r["entrypoint"] not in ("", "cli"):
            return None, (400, {"ok": False, "message": "only a Windows session you worked in can be moved"}), []
        return r, [r["id"]] + [i for i in r["owned"] if tracker_move._SESSION.fullmatch(i)], rows

    def _move_out(self, raw):
        body = self._body(raw)
        if body is None or set(body) - {"id", "profile", "to"}:
            return 400, {"ok": False, "message": MOVE_BAD_BODY}
        r, ids = self._move_row(body)
        if r is None:
            return ids
        why = self._moved_away(r)
        if why:
            return 409, {"ok": False, "message": why}
        if r.get("no_conversation"):
            return 400, {"ok": False, "message": "this session has no saved conversation"}
        to = next((c for c in MOVES.computers if c["id"] == body.get("to")), None)   # never this computer's own
        if not to:
            return 400, {"ok": False, "message": "that computer is not known here: reload the page"}
        start_switches()
        if SWITCHING and SWITCHING.active(ids):
            return 409, {"ok": False, "message": "it is being moved to another profile: finish or stop that first"}
        ok, message = MOVING.press("move", ids, to["id"], to["label"])
        return 200 if ok else 409, {"ok": ok, "message": refusal(message)}

    def _move_back(self, raw):
        body = self._body(raw)
        if body is None or set(body) - {"id", "profile"}:
            return 400, {"ok": False, "message": MOVE_BAD_BODY}
        r, ids = self._move_row(body)
        if r is None:
            return ids
        ok, message = MOVING.press("back", ids)
        return 200 if ok else 409, {"ok": ok, "message": refusal(message)}

    @staticmethod
    def _moved_away(r):
        """Why a row that waits to be accepted in another profile, or has moved there, is not moved again; else ""."""
        return t.switch_refusal(r, t.read_switches()[0])

    # ---- Move to another profile (tracker_switch): as above, the request only asks
    def _switch_body(self, raw, more=()):
        """(body, None) of a profile move request, else (None, the answer). Nothing in it is a path."""
        body = self._body(raw)
        if body is None or set(body) - {"id", "profile", *more} or not isinstance(body.get("profile"), str) \
                or not (isinstance(body.get("id"), str) and tracker_move._SESSION.fullmatch(body["id"])) \
                or "to" in more and not isinstance(body.get("to"), str) \
                or not all(isinstance(body.get(k, False), bool) for k in ("memory", "checked")):
            return None, (400, {"ok": False, "message": MOVE_BAD_BODY})
        if not start_switches():
            return None, (400, {"ok": False, "message": SWITCH_OFF})
        return body, None

    def _switch_look(self, raw):
        body, answer = self._switch_body(raw, ("to",))
        if not body:
            return answer
        r, ids, rows = self._listed_row(body)
        if r is None:
            return ids
        why = self._moved_away(r)
        if why:
            return 409, {"ok": False, "message": why}
        import tracker_pack
        import tracker_switch
        with t.deferring():
            links = t.artifacts_of(t.artifact_sources({x["id"]: x for x in rows}, r))
        comments = len(comments_of(read_comments(), [r["id"]] + list(r["owned"])))
        try:
            got = tracker_switch.look(r, body["to"], comments, len(links))
        except (tracker_switch.Refused, tracker_pack.Refused) as e:
            return 409, {"ok": False, "message": str(e)}
        return 200, dict(got, ok=True)

    def _switch_press(self, raw):
        body, answer = self._switch_body(raw, ("to", "memory", "checked"))
        if not body:
            return answer
        r, ids, _ = self._listed_row(body)
        if r is None:
            return ids
        why = self._moved_away(r)
        if why:
            return 409, {"ok": False, "message": why}
        if MOVING.busy(ids):
            return 409, {"ok": False, "message": "another move of this session is waiting: stop it first"}
        if any(set(x["ids"]) & set(ids) and not x["accepted_by"] and not x["taken_back"] for x in moved_lines()):
            return 409, {"ok": False, "message": "it is offered to another computer: take it back first"}
        ok, message = SWITCHING.press(r, body["to"], body.get("memory", False), body.get("checked", False))
        return 200 if ok else 409, {"ok": ok, "message": refusal(message)}

    def _switch_stop(self, raw):
        body, answer = self._switch_body(raw)
        if not body:
            return answer
        ok, message = SWITCHING.stop(body["id"], body["profile"])
        return 200 if ok else 409, {"ok": ok, "message": message}

    def _move_in(self, raw):
        body = self._body(raw)
        if body is None or set(body) - {"id", "profile"}:
            return 400, {"ok": False, "message": MOVE_BAD_BODY}
        if not start_moves():
            return 400, {"ok": False, "message": MOVE_OFF}
        offer = next((x for x in heard_here() if x["id"] == body.get("id")), None)   # only what the server sees
        if not offer:
            return 400, {"ok": False, "message": "that session is not waiting here: reload the page"}
        profile = body.get("profile", "")
        if profile != "" and profile not in [p["label"] for p in t.profiles()[0]]:
            return 400, {"ok": False, "message": "no profile here has that label: reload the page"}
        ok, message = MOVING.press_in(offer, profile)
        return 200 if ok else 409, {"ok": ok, "message": refusal(message)}

    def _move_check(self, raw):
        """"What happened?" (tracker_check) for a row, an incoming session or a job that the server knows. It only
        reads, in a thread of its own: a synced folder that hangs must not hold the request for ever."""
        body = self._body(raw)
        sid = body.get("id") if body else None
        if body is None or set(body) - {"id", "profile"} or not (isinstance(sid, str)
                                                                 and tracker_move._SESSION.fullmatch(sid)):
            return 400, {"ok": False, "message": MOVE_BAD_BODY}
        if not start_moves():
            return 400, {"ok": False, "message": MOVE_OFF}
        import tracker_check   # here, not at the top, as tracker_pack
        with t.deferring():
            r = _find_row(t.collect(show_all=True, wsl=False)[0], body)
        ids = [r["id"]] + [i for i in r["owned"] if tracker_move._SESSION.fullmatch(i)] if r else [sid]
        known = [i for x in MOVES.lines() + MOVES.incoming for i in x["ids"]] + [j["id"] for j in MOVING.view()]
        if not r and sid not in known:
            return 400, {"ok": False, "message": "that session is not in the list: reload the page"}
        found = []

        def look():
            try:
                found.extend(tracker_check.report(ids)[:1])
            except Exception as e:   # the type only
                t.log(f"web /api/session-move-check error: {type(e).__name__}")
        worker = threading.Thread(target=look, name="tracker-check", daemon=True)
        worker.start()
        worker.join(CHECK_WAIT)
        if not found:
            slow = worker.is_alive()
            return 503 if slow else 500, {"ok": False, "message": CHECK_SLOW if slow else "error, see tracker.log"}
        return 200, {"ok": True, "answer": found[0]}

    def _move_look(self, raw):
        """"Check now" for a row that waits to be moved, in either direction: the synced folder is read at once, in a
        thread of its own, as "What happened?" does. Only the session ID comes from the page."""
        body = self._body(raw)
        sid = body.get("id") if body else None
        if body is None or set(body) - {"id"} or not (isinstance(sid, str) and tracker_move._SESSION.fullmatch(sid)):
            return 400, {"ok": False, "message": MOVE_BAD_BODY}
        if not start_moves():
            return 400, {"ok": False, "message": MOVE_OFF}
        entry = next((x for x in heard_here() if x["id"] == sid), None)
        out = [x for x in MOVES.lines() if sid in x["ids"] and not x["accepted_by"] and not x["taken_back"]]
        if entry:
            offer, ids = entry["offer"], entry["ids"]
        elif MOVING.offer_of(sid):
            offer, ids = MOVING.offer_of(sid), [sid]
        elif out:
            line = max(out, key=lambda x: x["generation"])
            offer, ids = line["offer"], line["ids"]
        else:
            return 400, {"ok": False, "message": "that session does not wait to be moved: reload the page"}
        info = t.read_machine()[0]
        told = NEWS.offers() + (HUB.moves_for(info["id"]) if HUB_ON and info else [])
        sent = next((o["at"] for o in told if o["offer"] == offer), "")
        import tracker_check   # here, not at the top, as tracker_pack
        import tracker_pack
        found = []

        def look():
            try:
                with contextlib.suppress(OSError):   # the row follows what was just read
                    tracker_history.read_moves(tracker_history.configured(), MOVES)
                found.append((True, tracker_check.look(ids, offer)))
            except tracker_pack.Refused as e:
                found.append((False, str(e)))
            except OSError as e:
                found.append((False, f"the synced folder cannot be read ({type(e).__name__})"))
            except Exception as e:   # the type only
                t.log(f"web /api/session-move-look error: {type(e).__name__}")
        worker = threading.Thread(target=look, name="tracker-look", daemon=True)
        worker.start()
        worker.join(CHECK_WAIT)
        if not found:
            slow = worker.is_alive()
            return 503 if slow else 500, {"ok": False, "message": CHECK_SLOW if slow else "error, see tracker.log"}
        ok, got = found[0]
        if not ok:
            return 200, {"ok": False, "message": got}
        return 200, {"ok": True, "lines": got, "at": t.stamp(), "sent": sent}

    def _move_stop(self, raw):
        body = self._body(raw)
        sid = body.get("id") if body else None
        if body is None or set(body) - {"id"} or not (isinstance(sid, str) and tracker_move._SESSION.fullmatch(sid)):
            return 400, {"ok": False, "message": MOVE_BAD_BODY}
        if not start_moves():
            return 400, {"ok": False, "message": MOVE_OFF}
        ok, message = MOVING.stop(sid)
        return 200 if ok else 409, {"ok": ok, "message": message}

    def _join_with_code(self, fields):
        """Direction A (D-20): the hub made the token. Candidates are the line's addresses; the check push runs BEFORE
        anything is stored. The line, the code and the token go into no log line and no answer."""
        urls = []
        for h in fields["hosts"]:
            u = t.hub_address(h, fields["port"] or DEFAULT_PORT)
            if u is not None and u not in urls:
                urls.append(u)
        if not urls:
            return 400, {"ok": False, "message": SETUP_BAD_ADDRESS}
        pending_upkeep()
        for u in urls:
            if self._sending_to(u):
                return 400, {"ok": False, "message": SETUP_ALREADY_SENDING.format(host=t.hub_host(u))}
        if t.read_machine()[0] is None:
            return 400, {"ok": False, "message": SETUP_NO_MACHINE}
        url, line = self._probe_all(urls, fields["token"])
        if url is None:
            return 400, {"ok": False, "message": SETUP_PROBE_PROBLEM.format(host=t.hub_host(urls[0]), line=line)}
        host, token = t.hub_host(url), fields["token"]
        cfg, _, problem = t.push_config()
        if cfg is None:
            if problem != t.CONFIG_MISSING:
                return 400, {"ok": False, "message": problem}
            cfg = {}
        unanswered = []   # set when the push left and got no answer: the hub may take it and use up the code (D-14)

        sent = []   # set when a push was tried at all: without it the hub never saw the code

        def send(*args):
            result = tp.post(*args)
            if result[0] is not None or tp.sent_unanswered(result):   # a connect that failed never showed the code
                sent.append(True)
            if tp.sent_unanswered(result):
                unanswered.append(True)
            return result
        [r] = tp.check_now(PUSH, lambda: push_doc(cfg), [{"url": url, "host": host, "token": token, "waiting": True}],
                           send=send)   # no rows in the bind push
        slow = not r.get("ok") and (bool(unanswered) or str(r.get("line", "")).startswith("no answer within"))
        if not r.get("ok") and not slow:
            if not sent:
                message = SETUP_NOT_SENT.format(line=r.get("line"))
            elif r.get("line") == tp.LISTED_LINE:
                message = SETUP_STILL_LISTED.format(host=host)
            else:
                message = SETUP_CODE_REFUSED.format(host=host, line=r.get("line"))
            return 400, {"ok": False, "message": message}
        # an unanswered code must not replace a token the hub may hold: an earlier join code still on its way, or one
        # accepted while this check was out. An answered check (above) replaces either.
        if slow and self._sending_to(url):
            return 400, {"ok": False, "message": SETUP_ALREADY_SENDING.format(host=host)}
        if slow and _code_on_its_way(_pending().get(url)):
            return 400, {"ok": False, "message": SETUP_CODE_ON_ITS_WAY.format(host=host)}
        # a send that is still running can reach the hub after this answer and use up the code: store the hub and
        # the token as a waiting join, so the late success is not lost (the upkeep settles it as for Join hub)
        _, problem = t.hub_store(url, token, pending=int(time.time()) if slow else None, join_code=True)
        if problem:
            return 400, {"ok": False, "message": problem}
        start_push()
        self._record_join()
        t.log(f"hub: joined {host} from the page with a join code" + (" (no answer yet, waiting)" if slow else ""))
        return 200, {"ok": True, "host": host, "address": url,
                     "message": (SETUP_CODE_SLOW.format(host=host) if slow
                                 else SETUP_JOINED.format(host=host, every=tp.PUSH_EVERY))}

    def do_POST(self):
        self._bumps = False
        network = th.is_network(self._client_ip())
        if HUB_ON and self.path == tp.PROOF_PATH:
            return self._prove(network)
        if HUB_ON and self.path == "/api/push":
            return self._push(network)
        if HUB_ON and self.path == tp.MOVES_PATH:
            return self._moves(network)
        if network:
            return self._refuse()
        # Read the body before any answer: on Windows, closing a socket with unread data resets the connection,
        # so a refused request would reach the client as "connection reset" instead of 403.
        try:
            n = min(max(int(self.headers.get("Content-Length") or 0), 0), 10000)
        except ValueError:
            n = 0
        raw = self.rfile.read(n) if n else b""
        if not self._host_ok() or self.headers.get("X-Tracker-Token") != TOKEN:
            return self._send(403, '{"error":"forbidden"}')
        if self.path == "/api/page-trouble":   # before the bump below: nothing listed changes, so no new build
            try:
                ok = self.server.pagewatch.report(json.loads(raw))
            except (ValueError, RecursionError):
                ok = False
            return self._send(200 if ok else 400, json.dumps({"ok": ok}))
        # before the action and again before its answer (_send): a list built meanwhile may not show it
        self._bumps = True
        self.server.changed = next(_changes)
        if self.path == "/api/restart":   # issue #25: _serve starts the new server once this one has closed its port
            code, answer = self._restart()
            return self._send(code, '{"ok":true,"message":"Restarting"}' if code == 200 else json.dumps(answer))
        if self.path == "/api/stop":
            busy = hold_jobs()
            if busy:
                return self._send(409, json.dumps(busy))
            t.log("page server stopped from the page")
            self.server.restart = False
            self._send(200, '{"ok":true,"message":"Server stopped"}')
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        if self.path == "/api/backup":
            try:
                ok, msg = backup()
            except Exception as e:
                t.log(f"web backup error: {e!r}")
                ok, msg = False, "error, see tracker.log"
            return self._send(200 if ok else 400, json.dumps({"ok": ok, "message": msg}))
        if self.path == "/api/sync":   # Sync now (D-23): a full push to every hub with a token here; body ignored
            try:
                cfg, hubs, problem = t.push_config()   # one read: the hub list and the exclusion (review-2 #2)
                if cfg is None:
                    code, answer = 400, {"ok": False, "message": problem, "hubs": []}
                elif not hubs:
                    code, answer = 400, {"ok": False, "message": "no hubs configured", "hubs": []}
                else:
                    results = tp.sync_now(PUSH, lambda: push_doc(cfg), hubs)   # one result per hub, in hub order
                    mine = [r for h, r in zip(hubs, results) if h.get("token")]
                    code, answer = 200, {"ok": bool(mine) and all(r.get("ok") is True for r in mine),
                                         "hubs": results}
            except Exception as e:
                t.log(f"web /api/sync error: {e!r}")
                code, answer = 400, {"ok": False, "message": "error, see tracker.log", "hubs": []}
            return self._send(code, json.dumps(answer))
        if self.path == "/api/check":   # Check connection (D-29): one line per hub; body ignored
            try:
                cfg, hubs, problem = t.push_config()
                if cfg is None:
                    code, answer = 400, {"ok": False, "message": problem, "hubs": []}
                elif not hubs:
                    code, answer = 400, {"ok": False, "message": "no hubs configured", "hubs": []}
                else:
                    results = tp.check_now(PUSH, lambda: push_doc(cfg), hubs)   # one result per hub, in hub order
                    mine = [r for h, r in zip(hubs, results) if h.get("token")]
                    code, answer = 200, {"ok": bool(mine) and all(r.get("ok") is True for r in mine),
                                         "hubs": results}
            except Exception as e:
                t.log(f"web /api/check error: {e!r}")
                code, answer = 400, {"ok": False, "message": "error, see tracker.log", "hubs": []}
            return self._send(code, json.dumps(answer))
        if self.path == "/api/asks-test":
            try:
                body = json.loads(raw)
            except (ValueError, RecursionError):   # RecursionError: a deeply nested body such as "[[[[..."
                body = None
            if not isinstance(body, dict) or not isinstance(body.get("text"), str):
                return self._send(400, '{"error":"bad body"}')
            try:
                return self._send(200, json.dumps(asks_test(body["text"])))
            except Exception as e:
                t.log(f"web asks-test error: {e!r}")
                return self._send(500, '{"error":"error, see tracker.log"}')
        if self.path in self.SETUP_POSTS:
            return self._setup_post(raw)
        actions = {"/api/dismiss": dismiss, "/api/open": open_folder, "/api/diff": show_diff,
                   "/api/diff-dismiss": dismiss_warning, "/api/diff-stop": stop_diff, "/api/comment": comment,
                   "/api/mark": set_marks}
        if self.path not in actions:
            return self._send(404, '{"error":"not found"}')
        action = actions[self.path]
        try:
            ok, msg = action(json.loads(raw or b"{}"))
        except Exception as e:
            t.log(f"web {self.path} error: {e!r}")
            ok, msg = False, "error"
        self._send(200 if ok else 400, json.dumps({"ok": ok, **msg} if isinstance(msg, dict) else {"ok": ok, "message": msg}))


# ---------------------------------------------------------------- Hub setup (04.1-05)

def hub_addresses():
    """(this machine's name, its IPv4 addresses): what another machine can use to reach this hub. Loopback,
    link-local and unspecified addresses are left out, repeats too; the address of the default outbound route comes
    first; on Windows the addresses of vEthernet adapters without a default gateway (WSL, Hyper-V internal switches)
    are left out, but never the outbound one and never all of them; when the name gives none, the address a route to a documentation address would leave from;
    never raises."""
    try:
        name = socket.gethostname()
    except OSError:
        return "", []
    found = []
    try:
        for info in socket.getaddrinfo(name, None, socket.AF_INET):
            try:
                ip = ipaddress.ip_address(info[4][0])
            except ValueError:
                continue
            if ip.version == 4 and not (ip.is_loopback or ip.is_link_local or ip.is_unspecified) \
                    and str(ip) not in found:
                found.append(str(ip))
    except (OSError, UnicodeError):
        pass
    out = _outbound_ip()
    if not found:   # many Linux hosts resolve their name to 127.0.1.1 only: ask the routing table instead
        if out:
            found.append(out)
    else:
        virtual = _virtual_ips()
        real = [a for a in found if a == out or a not in virtual]
        found = real or found
        if out in found:
            found.remove(out)
            found.insert(0, out)
    return name, found


def _outbound_ip():
    """The IPv4 address the default route leaves from, or None: a UDP connect to a documentation address sends no
    packet, and getsockname then names the local side. Loopback, link-local and unspecified answers are None."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            own = probe.getsockname()[0]
        ip = ipaddress.ip_address(own)
    except (OSError, ValueError):
        return None
    if ip.version == 4 and not (ip.is_loopback or ip.is_link_local or ip.is_unspecified):
        return str(ip)
    return None


def _vethernet_ips(text):
    """The IPv4 addresses `ipconfig` lists under adapters named vEthernet (Hyper-V / WSL virtual switches) that have no
    default gateway: internal and NAT switches (WSL, Default Switch) have none, while an external switch carries the
    real LAN address and its gateway, so it is kept. An adapter heading is an unindented line ending in ":"; its
    address lines hold "IPv4" (the word is not translated); a gateway is a "Default Gateway" line with a value, or the
    address lines under it (English `ipconfig` is assumed: in another language no gateway is found and the adapter is
    dropped as before)."""
    out, ips, gateway, in_gw, virtual = set(), [], False, False, False
    for line in text.splitlines() + ["end:"]:
        if line.strip() and not line[0].isspace():
            if virtual and not gateway:
                out.update(ips)
            virtual = line.rstrip().endswith(":") and re.search(r"\bvEthernet\b", line) is not None
            ips, gateway, in_gw = [], False, False
        elif virtual and "IPv4" in line:
            in_gw = False
            m = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", line.partition(":")[2])
            if m:
                ips.append(m.group(1))
        elif virtual and "Default Gateway" in line:
            in_gw = True
            gateway = gateway or bool(line.partition(":")[2].strip())
        elif virtual and in_gw and re.fullmatch(r"\s+[0-9A-Fa-f:.%]+\s*", line):
            gateway = True
        else:
            in_gw = False
    return out


def _virtual_ips():
    """The addresses of this machine's vEthernet adapters, read from `ipconfig` (Windows only); an empty set when it
    cannot be read, so the list is then only ordered."""
    if os.name != "nt":
        return set()
    try:
        done = subprocess.run(["ipconfig"], capture_output=True, timeout=5, creationflags=NO_WINDOW)
        return _vethernet_ips(done.stdout.decode("latin-1", "replace"))
    except (OSError, subprocess.SubprocessError):
        return set()


_setup_firewall = {}   # port -> the firewall line: asked once per server run (emptied at each _serve start)
_setup_lock = threading.Lock()


def _setup_firewall_line():
    """The firewall line of the hub screen (04.1-02's t.firewall_line), once per run and port: concurrent first GETs
    start one query. A query that timed out stays cached until Restart server."""
    with _setup_lock:
        if PORT not in _setup_firewall:
            _setup_firewall[PORT] = t.firewall_line(PORT)
        return _setup_firewall[PORT]


def setup_hubs():
    """The "hubs" list of GET /api/setup (D-05, D-12): this machine as a sender. state is "sending" (a token here and
    no waiting join), "waiting" (a waiting join: valid_until is when its code stops working), "no token" (listed with
    no token here) or "expired" (a join the hub never accepted: the hub and token are already removed). Configured
    hubs in config order, then expired joins by URL. A waiting entry whose join code may still be accepted also has
    "new_code": False (no new code for it, D-14); the key is never there otherwise. Never a token or a code."""
    hubs = t.hub_list()
    pending = _pending()
    out = []
    for h, s in zip(hubs, tp.hub_status(PUSH, hubs)):
        entry = pending.get(h["url"])
        waiting = bool(h["token"]) and entry is not None and not entry["expired"]
        out.append({"address": h["url"], "host": h["host"],
                    "state": "no token" if not h["token"] else "waiting" if waiting else "sending",
                    "last_ok": s["last_ok"], "error": s["error"],
                    "valid_until": tp.utc_iso(entry["created"] + th.PAIR_CODE_TTL) if waiting else None})
        if waiting and _code_on_its_way(entry):
            out[-1]["new_code"] = False
    configured = {h["url"] for h in hubs}
    for url in sorted(pending):
        if pending[url]["expired"] and url not in configured:
            out.append({"address": url, "host": t.hub_host(url), "state": "expired", "last_ok": None, "error": None,
                        "valid_until": tp.utc_iso(pending[url]["created"] + th.PAIR_CODE_TTL)})
    return out


def region():
    """{"timezone", "timezone_set"} for the page GETs (D-06, D-23): the machine file's "timezone" exactly as stored
    when it is a str, else ""; "timezone_set" true when t.region_chosen(info) (the boolean true, or a file with no mark and a zone other than UTC and the system zone). Never raises, never
    writes."""
    try:
        info = t.read_machine()[0]
        zone = info.get("timezone") if isinstance(info, dict) else None
        chosen = t.region_chosen(info)
        return {"timezone": zone if isinstance(zone, str) else "", "timezone_set": chosen}
    except Exception:
        return {"timezone": "", "timezone_set": False}


def setup_state(effects=True):
    """The answer of GET /api/setup: never a token, a hash, a pairing code or the viewer key. effects false (a read
    without the page token) writes nothing and starts nothing: pending joins are not settled and "firewall" is None."""
    if effects:
        pending_upkeep()
    choice = t.setup_choice()
    entries, problem = th.machine_list()
    machines = [{"label": e["label"], "created": e["created"], "last_contact": e["last_contact"],
                 "bound": e["machine_id"] is not None, "version": e["version"]} for e in entries]
    held = HUB.latest() if HUB_ON else {}   # what arrived here is newer than the store file
    gaps = HUB.gaps() if HUB_ON else {}
    for m, e in zip(machines, entries):
        if e["machine_id"] in held:
            m["last_contact"], m["sessions"], m["version"] = held[e["machine_id"]]
            m.update(gaps.get(e["machine_id"], {}))
    try:
        name = socket.gethostname()
    except OSError:
        name = ""
    on = HUB_ON or th.hub_mode()
    return {"run": RUN,
            "hub": {"on": HUB_ON, "flag": th.hub_flag(), "restart": th.hub_mode() != HUB_ON, "name": name,
                    "port": PORT, "address": name if PORT == DEFAULT_PORT else f"http://{name}:{PORT}",
                    "check": f"Test-NetConnection {name} -Port {PORT}",
                    "firewall": _setup_firewall_line() if on and effects else None, "machines": machines,
                    "problem": problem},
            "codes": th.pending_codes()[0], "hubs": setup_hubs(), "first_run": bool(FIRST_RUN and choice is None),
            "choice": choice, **region()}


# ---------------------------------------------------------------- notifications and the installable app (#15)

APP_ID = "ClaudeTracker.Sessions"   # Windows app ID of the notifications
APP_NAME = "claude-session-tracker"  # the name Windows shows on them
MANIFEST_NAME = "Claude sessions"    # the installed app's name, also its Start-menu shortcut "<name>.lnk"
NOTIFY_LOOK = 1        # seconds between looks at the status files (and over \\wsl.localhost while the page's WSL box
                       # is ticked); transcripts are read only when they changed
NOTIFY_AFTER = t.NOTIFY_AFTER   # default seconds a session must need you ("notify_after"); answered at once: none
NOTIFY_RETRY = 15      # seconds before a notification that failed is tried again (notify_after if longer)
NOTIFY_FORGET = 5      # seconds a session must be gone from needs_you() before its notification is forgotten
PAGE_WSL_FRESH = 180   # WSL is read only while the page, with its WSL box ticked, asked within this many seconds
                       # (a hidden app window may poll only once a minute)
ALIAS_EVERY = 30       # seconds between the notifier's refreshes of the /clear aliases (tracker.collect)
_page_wsl = [0.0]      # time of the page's last request with the WSL box ticked


NOTIFY_OFF = (False, 0, "false", "off", "no", "0")


def notify_switch(cfg=None):
    """The "notify" switch of tracker-config.json without the OS check: on unless it says false (also 0, "false",
    "off", "no"; any case, spaces ignored). cfg None reads the file; a cfg that is not an object counts as {}."""
    cfg = t.read_config() if cfg is None else cfg
    v = (cfg if isinstance(cfg, dict) else {}).get("notify", True)
    return (v.strip().lower() if isinstance(v, str) else v) not in NOTIFY_OFF


def notify_on(cfg=None):
    """Notifications are on unless tracker-config.json says "notify": false (also 0, "false", "off", "no"; any
    case). Windows only."""
    return os.name == "nt" and notify_switch(cfg)


def notify_after(cfg=None):
    """Seconds a session must need you before it is notified: "notify_after" in tracker-config.json, a number from
    0 to t.NOTIFY_AFTER_MAX; NOTIFY_AFTER when missing or invalid (selftest names an invalid one)."""
    v = (t.read_config() if cfg is None else cfg).get("notify_after", NOTIFY_AFTER)
    return v if t.notify_after_ok(v) else NOTIFY_AFTER


def notify_state(cfg):
    """The "notify" block of GET /api/sessions (D-12): the page's copy of the switch, the kinds and the mutes of
    this machine, and whether it is Windows; never in snapshot() or the push (D-02)."""
    return {"on": notify_switch(cfg), "kinds": t.notify_kinds(cfg), "mute": t.notify_mute(cfg),
            "windows": os.name == "nt"}


def _row_prev(session):
    """The ids the row `session` continued after /clear (D-06): the record "prev" of the first shown row with that
    id among this request's own t.collect rows, else t._prev (the last collect's memory). Only non-empty texts, in
    order. Never read from a request; a collect error logs its type only and uses t._prev."""
    prev = None
    try:
        with t.deferring():
            rows = t.collect(show_all=True, wsl=time.time() - _page_wsl[0] < PAGE_WSL_FRESH)[0]
        row = next((r for r in rows if r.get("id") == session and not r.get("hidden")), None)
        if row is not None:
            prev = row.get("prev")
    except Exception as e:
        t.log(f"web /api/notify/mute: rows not read: {type(e).__name__}")
    if prev is None:
        prev = t._prev.get(session, []) if isinstance(t._prev, dict) else []
    return [i for i in (prev if isinstance(prev, (list, tuple)) else []) if isinstance(i, str) and i]


def register_app():
    """Register APP_ID under HKCU with its display name, which Windows needs to show the notifications under that
    name. Writes only that key, and only when it is missing or differs."""
    import winreg
    key = "Software\\Classes\\AppUserModelId\\" + APP_ID
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            if winreg.QueryValueEx(k, "DisplayName")[0] == APP_NAME:
                return False
    except OSError:
        pass
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
    return True


SCHEME = "claude-tracker"   # per-user URL scheme a notification click launches (claude-tracker:open), #17
_scheme_failed = [None]     # the last scheme failure logged (_scheme_log)
_scheme_ok = [False]        # register_scheme() succeeded in this server run: toast() then uses the scheme


def pythonw(executable=None):
    """pythonw.exe next to the running Python, or None when there is none."""
    pyw = os.path.join(os.path.dirname(executable or sys.executable), "pythonw.exe")
    return pyw if os.path.isfile(pyw) else None


def scheme_command(executable=None):
    """The command the scheme runs: "<pythonw.exe>" "<clone>\\tracker.py" open-app, or None when there is no
    pythonw.exe next to the running Python. No %1: any web page can launch a claude-tracker: link, so the
    command takes no input from it."""
    pyw = pythonw(executable)
    if not pyw:
        return None
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tracker.py")
    return f'"{pyw}" "{script}" open-app'


def _scheme_log(msg):
    """A scheme failure, logged once per server run until the message changes (it is retried per notification)."""
    if _scheme_failed[0] != msg:
        _scheme_failed[0] = msg
        t.log(msg)


def register_scheme(command=None):
    """Register SCHEME under HKCU\\Software\\Classes, writing only when the key is missing or its command differs.
    Returns True when the key has the right command afterwards (kept in _scheme_ok for toast()); a failure is
    logged and returns False, and the notification then opens the http URL."""
    _scheme_ok[0] = False
    cmd = scheme_command() if command is None else command
    if not cmd:
        _scheme_log("notifications: no pythonw.exe, scheme not registered")
        return False
    key = "Software\\Classes\\" + SCHEME
    try:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key + "\\shell\\open\\command") as k:
                got_cmd = winreg.QueryValueEx(k, "")[0]
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                got = (winreg.QueryValueEx(k, "")[0], winreg.QueryValueEx(k, "URL Protocol")[0])
            same = got_cmd == cmd and got == ("URL:" + MANIFEST_NAME, "")
        except OSError:
            same = False
        if not same:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "URL:" + MANIFEST_NAME)
                winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + "\\shell\\open\\command") as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, cmd)
            t.log(f"notifications: registered the URL scheme {SCHEME} (HKCU\\{key}): {cmd}")
    except Exception as e:
        _scheme_log(f"notifications: cannot register the URL scheme {SCHEME}: {e!r}")
        return False
    _scheme_ok[0] = True
    return True


START_MENU = ("Microsoft\\Windows\\Start Menu\\Programs\\Chrome Apps", "Microsoft\\Windows\\Start Menu\\Programs")


def read_shortcut(lnk):
    """What step 3 of #17 needs from a .lnk, read from its bytes (no COM, no child process): (is an installed web
    app, i.e. its arguments hold --app-id=; browser "chrome", "edge" or None from its target). Tests replace it."""
    try:
        with open(lnk, "rb") as f:
            raw = f.read(1 << 20)
    except OSError:
        return False, None
    # ANSI (the target in LinkInfo) and UTF-16 at both byte offsets (StringData strings need not be even-aligned)
    text = "\n".join((raw.decode("latin-1"), raw.decode("utf-16-le", "replace"),
                      raw[1:].decode("utf-16-le", "replace"))).lower()
    browser = "chrome" if "chrome_proxy.exe" in text else "edge" if "msedge_proxy.exe" in text else None
    return "--app-id=" in text, browser


def default_browser():
    """"chrome", "edge" or None: the ProgId of the http UserChoice under HKCU. Tests replace it."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Software\\Microsoft\\Windows\\Shell\\Associations\\"
                            "UrlAssociations\\http\\UserChoice") as k:
            prog = str(winreg.QueryValueEx(k, "ProgId")[0])
    except Exception:
        return None
    return "chrome" if prog.startswith("ChromeHTML") else "edge" if prog.startswith("MSEdgeHTM") else None


USER_DATA = {"chrome": ("Google", "Chrome", "User Data"), "edge": ("Microsoft", "Edge", "User Data")}


def app_installed(lnk, browser, local=None):
    """False only when the shortcut's app is known to be gone: a shortcut left behind after the app was uninstalled
    still starts, but the browser then shows nothing (owner's check, 2026-12-10). The app's --app-id and
    --profile-directory come from the .lnk bytes; an installed app has the folder <User Data>\\<profile>\\Web
    Applications\\Manifest Resources\\<app id> (Chrome and Edge alike). True when that cannot be told (no app id
    read, no browser data folder): then the shortcut is tried as before. Never raises."""
    try:
        with open(lnk, "rb") as f:
            raw = f.read(1 << 20)
        text = "\n".join((raw.decode("latin-1"), raw.decode("utf-16-le", "replace"),
                          raw[1:].decode("utf-16-le", "replace")))
        app = re.search(r"--app-id=([a-p]{32})", text)
        if not app:
            return True
        prof = re.search(r'--profile-directory=("[^"\x00\n]*"|[^\s\x00]+)', text)
        prof = prof.group(1).strip('"') if prof else "Default"
        local = local or os.environ.get("LOCALAPPDATA") or ""
        bases = [os.path.join(local, *USER_DATA[b]) for b in ([browser] if browser in USER_DATA else USER_DATA)]
        bases = [b for b in bases if local and os.path.isdir(b)]
        if not bases:
            return True
        return any(os.path.isdir(os.path.join(b, prof, "Web Applications", "Manifest Resources", app.group(1)))
                   for b in bases)
    except Exception:
        return True


def find_app(read=read_shortcut, default=default_browser, appdata=None, installed=app_installed):
    """The installed app's Start-menu shortcut ("<MANIFEST_NAME>.lnk" whose arguments hold --app-id=, and whose app
    is still installed: app_installed), looked up now, never stored: its path, or None (not installed). With both
    a Chrome and an Edge one, the default browser's; when that cannot be told, Chrome's."""
    base = appdata or os.environ.get("APPDATA") or ""
    found = {}
    for d in START_MENU:
        p = os.path.join(base, d, MANIFEST_NAME + ".lnk")
        if base and os.path.isfile(p):
            app, browser = read(p)
            if app and installed(p, browser):
                found.setdefault(browser, p)
            elif app:
                t.log(f"app shortcut {p} is left over: its app is not installed; the browser is used")
    if len(found) <= 1:
        return next(iter(found.values()), None)
    return found.get(default()) or found.get("chrome") or next(iter(found.values()))


def open_app(start=None, find=find_app, running=None, browse=webbrowser.open):
    """tracker.py open-app, run by the claude-tracker: scheme (a notification click), usually under pythonw: start
    the installed app's shortcut from this process (it has the click's right to bring a window to the front), else
    open the page in the browser like `open`. Returns a line for the console."""
    lnk = find() if PORT == DEFAULT_PORT else None   # the app always loads the default port
    if lnk:
        try:
            (start or os.startfile)(lnk)
            return f"Started {lnk}."
        except OSError as e:   # a shortcut left behind by an uninstalled browser: open the page instead
            t.log(f"notifications: open-app: cannot start {lnk}: {e!r}")
    url = f"http://127.0.0.1:{PORT}/"
    if (running or already_running)():
        browse(url)
        return f"Opened {url} in your browser."
    t.log("notifications: open-app: server not running")
    return None


def show_page(url, find=find_app, start=None, browse=webbrowser.open, port=None):
    """serve without --no-browser (the Start-menu shortcut, sessions.cmd; issue #24): start the installed app's
    shortcut when there is one, else open url in the browser; returns "app" or "browser". Unlike open_app it never
    asks already_running(): while this server is starting, the port is bound but not answering yet. The app always
    loads the default port it was installed from, so on another TRACKER_PORT the browser opens url instead. Never
    raises: a failed open must not stop the server. Whether the app window comes to the front is checked on screen
    (issue #24 step 4), not here."""
    try:
        lnk = find() if (PORT if port is None else port) == DEFAULT_PORT else None
        if lnk:
            try:
                (start or os.startfile)(lnk)
                return "app"
            except (OSError, AttributeError) as e:   # a shortcut left behind by an uninstalled browser; no startfile
                t.log(f"serve: cannot start {lnk}: {e!r}")
    except Exception as e:
        t.log(f"serve: cannot look for the app: {e!r}")
    try:
        browse(url)
    except Exception as e:
        t.log(f"serve: cannot open the browser: {e!r}")
    return "browser"


def _plain(s, n):
    """One line of at most n characters, without control characters."""
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[:n - 1] + "\u2026"


_MD_CODE = re.compile(r"(`+)(.+?)\1", re.S)                                  # `code`: kept as written
_MD_LINK = re.compile(r"\[([^\]\n]+)\]\((?:[^()\s]|\([^()\s]*\))+\)")           # [text](link), also link_(x)
_MD_LINE = re.compile(r"^\s{0,3}(?:#{1,6}\s+|>\s?)", re.M)                       # heading and quote marks
_MD_PAIR = re.compile(r"(?<![\w*~])(\*\*|\*|~~)(?=[\w(\[\"'*])(.+?)(?<=\S)\1(?![\w*~])")   # **bold**, *it*, ~~x~~
# only as pairs that open on a word: 2*3*4, 2**3, **kwargs and *.log,*.tmp stay; underscores are never marks here (__init__.py, snake_case)


def _no_markdown(s):
    """s without markdown marks: the text of code spans and links, no bold, italic, strike, heading or quote marks."""
    spans = []

    def keep(m):
        spans.append(m.group(2).strip())
        return f"\ue000{len(spans) - 1}\ue001"
    s = _MD_CODE.sub(keep, s)      # out of the way first: the other rules never touch code (`*.log`)
    s = _MD_LINE.sub("", _MD_LINK.sub(r"\1", s))
    for _ in range(2):             # ***both*** is two pairs
        s = _MD_PAIR.sub(r"\2", s)
    return re.sub("\ue000(\\d+)\ue001", lambda m: spans[int(m.group(1))], s)


def _cut_word(s, n):
    """s cut to at most n characters at a word boundary, with … when cut."""
    if len(s) <= n:
        return s
    cut = s[:n - 1]
    space = cut.rfind(" ")
    if space >= n // 2:    # a single very long word is cut inside it
        cut = cut[:space]
    return cut.rstrip(" ,;:-") + "…"


def toast_text(entry):
    """(title, line 2, attribution) of the notification for one tracker.needs_you() entry (#18):
    a prompt   "✋ <name>" / its reason / "<folder>";
    a question "❓ <name>" / the full question without markdown marks, cut at a word near 120 characters / "<folder>".
    A WSL folder starts with "WSL "; a folder longer than 120 characters keeps its end (the project's name)."""
    pre, cwd = "WSL " if entry.get("host") else "", str(entry.get("cwd") or "")
    n = 120 - len(pre)
    where = pre + (cwd if len(cwd) <= n else "\u2026" + cwd[-(n - 1):])
    ep = entry.get("episode")
    if ep:
        q = ep[len("asks: "):] if ep.startswith("asks: ") else ep
        q = " ".join(_no_markdown(q).split()) or "asks you something"
        return f"❓ {entry['name']}", _cut_word(q, 120), where
    return f"✋ {entry['name']}", entry.get("why") or "waiting for you", where


_icon_failed = [False]      # toast_icon() already logged a failure in this server run


def toast_icon():
    """file:/// URI of the app icon for a notification, written to the data folder when missing or different;
    None when it cannot be written (the notification then shows without it; logged once per server run)."""
    p, data = t.path("toast-icon.png"), icon_png(64)
    try:
        with open(p, "rb") as f:
            same = f.read() == data
    except OSError:            # missing or unreadable: write it
        same = False
    try:
        if not same:
            with open(p, "wb") as f:
                f.write(data)
    except OSError as e:
        if not _icon_failed[0]:
            t.log(f"notifications: cannot write {p}: {e!r}; shown without the icon")
        _icon_failed[0] = True
        return None
    _icon_failed[0] = False
    return pathlib.Path(os.path.abspath(p)).as_uri()


def notify_script():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "notify.ps1"), encoding="utf-8-sig") as f:
        return f.read()


def toast(title, line2, attribution, tag, run=subprocess.run):
    """Show one Windows notification through notify.ps1 (Windows PowerShell 5.1, text in environment variables,
    never on the command line), with the app icon when it can be written. Raises OSError when it fails."""
    ps = os.path.join(os.environ.get("SystemRoot") or "C:\\Windows", "System32", "WindowsPowerShell", "v1.0",
                      "powershell.exe")
    # sent as -EncodedCommand, not -File: a machine's execution policy (Group Policy) or a downloaded file's
    # mark would block a script file, not a command
    script = base64.b64encode((_FROZEN.get("ps1") or notify_script()).encode("utf-16-le")).decode("ascii")
    env = dict(os.environ, CT_APP=APP_ID, CT_TITLE=_plain(title, 120), CT_BODY=_plain(line2, 240),
               CT_ATTR=_plain(attribution, 120), CT_TAG=_plain(tag, 64),
               CT_URL=SCHEME + ":open" if _scheme_ok[0] and PORT == DEFAULT_PORT else f"http://127.0.0.1:{PORT}/")
    # the app always loads DEFAULT_PORT, and open-app runs without this server's TRACKER_PORT
    env.pop("CT_ICON", None)   # never one inherited from the server's own environment
    icon = toast_icon()
    if icon:
        env["CT_ICON"] = icon
    try:
        r = run([ps, "-NoProfile", "-NonInteractive", "-EncodedCommand", script], env=env,
                stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW,
                timeout=30)
    except subprocess.TimeoutExpired:
        raise OSError("notify.ps1 timed out") from None
    if r.returncode != 0:
        raise OSError(f"notify.ps1 exit {r.returncode}: {_plain(r.stdout or r.stderr, 300)}")


NOTIFY_TRIES = 3        # attempts per blocking when showing the notification fails


def notify_due(blocked, now, state, after=NOTIFY_AFTER, wsl_read=True):
    """Which blocked sessions get a notification now: [(key, entry)]. blocked: tracker.needs_you().
    One notification per blocking: a key (session ID, pid[, episode]) stays while the session stays blocked, also when its
    status file is rewritten meanwhile, and is dropped once it has been gone for NOTIFY_FORGET seconds; one that
    comes back sooner with the same status time was a glitch (a locked file) and is not notified again. Due once the blocking has
    lasted `after` seconds, counted from the status file's statusUpdatedAt when first seen (else from first
    seen), so a session already blocked on a prompt when the server starts gets one at once; a question asked
    before the server started gets none. A prompt key that stays present but changes both its status time and its
    reason after it was notified is a new prompt (answered and blocked again between two looks). wsl_read=False:
    WSL was not read this time, so WSL keys are kept, not aged out. state, kept between calls: {"first": {key:
    start}, "sent": {keys}, "fails": {key: count}, "started": time of the first call, "gone": {key: since when},
    "since": {key: (status time, reason)}, "host": {key: host}}."""
    first, sent = state.setdefault("first", {}), state.setdefault("sent", set())
    fails, started = state.setdefault("fails", {}), state.setdefault("started", now)
    gone, was, hosts = state.setdefault("gone", {}), state.setdefault("since", {}), state.setdefault("host", {})
    keys, due = set(), []
    for sid, e in blocked.items():
        key = (sid, e.get("pid")) + ((e["episode"],) if e.get("episode") else ())
        keys.add(key)
        since = e["since"].timestamp() if e.get("since") else None
        old = was.get(key)
        back = gone.pop(key, None) is not None
        if old is not None and ((back and old[0] != since) or        # answered, then blocked again
                                (key in sent and not e.get("episode") and old[0] != since and old[1] != e.get("why"))):
            first.pop(key, None)
            sent.discard(key)
            fails.pop(key, None)
        was[key], hosts[key] = (since, e.get("why")), e.get("host") or ""
        if key not in first:
            first[key] = min(now, since) if since is not None else now
            if e.get("episode") and first[key] < started:
                sent.add(key)   # a question asked before the server started (sign-in): idle ones pile up overnight
        if key not in sent and now - first[key] >= after:
            sent.add(key)
            due.append((key, e))
    for k in (set(first) | sent | set(fails)) - keys:
        if hosts.get(k) and not wsl_read:
            continue   # WSL not read now (page closed or box unticked): not gone
        if now - gone.setdefault(k, now) >= NOTIFY_FORGET:
            for d in (first, fails, gone, was, hosts):
                d.pop(k, None)
            sent.discard(k)
    return due


def _notify_filter(due, cfg, wsl):
    """The due entries ([(key, entry)] of notify_due) that may be shown, in due order (D-04): t.notify_wanted with
    this look's config, the page's project areas (areas(cfg)) and the tracker's /clear ids (t._alias, t._prev, read
    now). The ones held back were already marked sent by notify_due, so they are never shown later, also after an
    unmute (D-05, A-1), while the session's next blocking is notified as usual. A session muted before /clear is
    held back at once: when an entry would be shown while a session is muted, one t.collect (the page's own, with
    this look's WSL rule) refreshes t._alias and t._prev, so the row's newest id and the ids it continued come from
    the same collect, without waiting for the notifier's 30-second collect or a page refresh (D-06); it runs at most
    once per look, and when it fails one type-only line is logged and the first pass stands. On any other error the
    whole due list is returned and one type-only line is logged, so an error never hides a notification."""
    try:
        zones = areas(cfg)

        def wanted(entries):
            return [(key, e) for key, e in entries if t.notify_wanted(e, key[0], cfg, zones, t._alias, t._prev)]
        kept = wanted(due)
        if kept and t.notify_mute(cfg)["sessions"]:
            try:
                with t.deferring():
                    t.collect(show_all=True, wsl=wsl is not None)
            except Exception as x:
                t.log(f"notifications: /clear ids not refreshed: {type(x).__name__}")
            else:
                kept = wanted(kept)
        return kept
    except Exception as x:
        t.log(f"notifications: filter error: {type(x).__name__}")
        return due


def _notify_once(state, send=toast, now=None):
    """One look: notify the sessions that are due. Returns how many notifications were shown. A notification that
    fails is logged and tried again after NOTIFY_RETRY seconds (notify_after if longer), up to NOTIFY_TRIES times; it never stops the
    others."""
    cfg = t.read_config()
    now = time.time() if now is None else now
    if not notify_on(cfg):
        for k in state.get("first", {}):   # not watched while off: on again, compare as if each had been gone
            state.setdefault("gone", {}).setdefault(k, now)
        return 0   # what was shown is kept: on again, a prompt still waiting is not notified again
    after = notify_after(cfg)
    wsl = t.wsl_config() if now - _page_wsl[0] < PAGE_WSL_FRESH else None
    due = notify_due(t.needs_you(wsl=wsl), now, state, after, wsl_read=bool(wsl))
    # after notify_due, so what is held back stays handled (D-05); before the registry calls, so a look with nothing to
    # show touches no registry key
    if due:
        due = _notify_filter(due, cfg, wsl)
    if due and not state.get("registered"):
        try:
            if register_app():
                t.log(f"notifications: registered the app name {APP_NAME} (HKCU\\Software\\Classes\\AppUserModelId\\{APP_ID})")
            state["registered"] = True
        except OSError as e:
            t.log(f"notifications: cannot register the app name: {e!r}")
    if due:
        register_scheme()   # each time: a registry read, written only when missing or changed (an uninstall, a
                            # failure last time); a failure is logged and the http URL is used
    shown = 0
    for key, e in due:
        try:
            send(*toast_text(e), key[0])
            shown += 1
        except Exception as x:
            n = state["fails"][key] = state["fails"].get(key, 0) + 1
            t.log(f"notifications: {e['name']}: {x!r}" + (", giving up" if n >= NOTIFY_TRIES else ", will retry"))
            if n < NOTIFY_TRIES:
                state["sent"].discard(key)
                state["first"][key] = now + max(0, NOTIFY_RETRY - after)   # due again in NOTIFY_RETRY (or after) s
    return shown


def notifier(stop, look=NOTIFY_LOOK, state=None):
    """The page server's notification thread: looks every NOTIFY_LOOK seconds until stop is set. An error is logged once
    (until a different one comes), never ends the thread."""
    state = {} if state is None else state   # _serve's dict: seeded after a restart, saved before one
    last, aliased = None, 0.0
    while not stop.wait(look):
        try:
            if time.time() - aliased >= ALIAS_EVERY:   # with the page closed nobody else refreshes them
                aliased = time.time()
                with t.deferring():
                    t.collect(wsl=time.time() - _page_wsl[0] < PAGE_WSL_FRESH)
            _notify_once(state)
            last = None
        except Exception as e:
            if repr(e) != last:
                t.log(f"notifications: {e!r}")
            last = repr(e)


MANIFEST = json.dumps({
    "name": MANIFEST_NAME, "short_name": MANIFEST_NAME, "start_url": "/", "scope": "/",
    "display": "standalone", "background_color": "#f6f7f9", "theme_color": "#3b5bdb",
    # a launch (Start menu, a notification click through open-app) brings the open window to the front instead
    # of opening another one (#17)
    "launch_handler": {"client_mode": "focus-existing"},
    "icons": [{"src": f"/icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png", "purpose": "any"}
              for n in (192, 512)]})
# The service worker only makes the page installable. It caches nothing: the page holds a per-run token, and a
# cached copy would break every button after a server restart.
SERVICE_WORKER = ("self.addEventListener('install', () => self.skipWaiting());\n"
                  "self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));\n")
_icons = {}


def icon_png(size):
    """The app icon as PNG bytes: a white ring on the page's accent blue (drawn here, no image file)."""
    if size not in _icons:
        import struct
        import zlib
        c, outer, inner = (size - 1) / 2, size * 0.30, size * 0.18
        raw = bytearray()
        for y in range(size):
            raw.append(0)
            for x in range(size):
                d = ((x - c) ** 2 + (y - c) ** 2) ** 0.5
                raw += b"\xff\xff\xff" if inner <= d <= outer else b"\x3b\x5b\xdb"

        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        _icons[size] = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
                        + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))
    return _icons[size]


# ---------------------------------------------------------------- the page's own freezes and errors (PageWatch)
PAGE_STEPS = {"start": "while starting", "list": "while reading the list", "draw": "while drawing the list",
              "status": "while showing the live status", "moves": "while showing the session moves",
              "search": "while searching", "settings": "while drawing Settings", "idle": "between its named steps"}
PAGE_ERRORS = ("Error", "TypeError", "RangeError", "ReferenceError", "SyntaxError", "URIError", "AbortError",
               "SecurityError", "QuotaExceededError", "InvalidStateError", "NotFoundError", "NotAllowedError",
               "DataCloneError")   # as ERRS in tracker_page.html
PAGE_SILENT = 180   # seconds a visible page may not ask before it is noted
PAGE_LINES = 5      # lines a minute, so that no page can fill the log
PAGE_GAP = 30       # seconds without a look: the server loop itself did not run, so this computer slept
PAGE_KEPT = 50      # open pages remembered
_PAGE_ID = re.compile(r"[a-z0-9]{1,16}")


class PageWatch:
    """What the open pages report, and which of them stopped asking. Every log line is made here from fixed words and
    checked numbers: no text of a request reaches tracker.log."""

    def __init__(self, clock=time.time, log=None):
        self.clock, self.log = clock, log
        self.lock = threading.Lock()
        self.pages = {}   # page id -> (time of its last status poll, visible), oldest poll first
        self.gone = {}    # ids closed or already noted: a late poll does not bring one back
        self.busy = {}    # page id -> its requests being answered now: a page waiting for the server is not silent
        self.written, self.full = [], False
        self.looked = clock()

    def _write(self, text):
        now = self.clock()
        self.written = [x for x in self.written if 0 <= now - x < 60]
        if len(self.written) < PAGE_LINES:
            self.written.append(now)
            self.full = False
        elif self.full:
            return
        else:
            self.full, text = True, "page: more left out"
        (self.log or t.log)(text)

    def _drop(self, page):
        self.pages.pop(page, None)
        self.gone[page] = True
        while len(self.gone) > 200:
            del self.gone[next(iter(self.gone))]

    def asked(self, header):
        """A request of a page with this run's token: header "<page id> v" (visible) or "h" (hidden). The id, or
        None when nothing was noted."""
        page, _, seen = (header or "").partition(" ")
        if not _PAGE_ID.fullmatch(page) or seen not in ("v", "h"):
            return
        with self.lock:
            if page in self.gone:
                return
            self.pages.pop(page, None)
            self.pages[page] = (self.clock(), seen == "v")
            while len(self.pages) > PAGE_KEPT:
                del self.pages[next(iter(self.pages))]
        return page

    @contextlib.contextmanager
    def asking(self, header):
        """Around the answer to a page's request: the page is not silent while it waits, and its 3 minutes count from
        the answer. What it said meanwhile (hidden, closed) stays."""
        page = self.asked(header)
        if page:
            with self.lock:
                self.busy[page] = self.busy.get(page, 0) + 1
        try:
            yield
        finally:
            if page:
                with self.lock:
                    self.busy[page] -= 1
                    if not self.busy[page]:
                        del self.busy[page]
                    if page in self.pages:
                        self.pages[page] = (self.clock(), self.pages[page][1])

    def report(self, body):
        """One POST /api/page-trouble body. False, and nothing written, unless every field it needs is right."""
        def number(key):
            v = body.get(key)
            return v if type(v) is int and 0 <= v <= 10 ** 7 else None   # type(): True is not a number here

        def word(key, known):
            v = body.get(key)
            return v if isinstance(v, str) and v in known else None

        if not isinstance(body, dict):
            return False
        page, kind = body.get("page"), word("kind", ("froze", "again", "error", "hidden", "bye"))
        if not isinstance(page, str) or not _PAGE_ID.fullmatch(page) or kind is None:
            return False
        text = None
        if kind == "froze":
            s, step = number("seconds"), word("step", PAGE_STEPS)
            if s is None or step is None:
                return False
            text = f"page: froze for {s} s so far {PAGE_STEPS[step]} (the server is fine: this was the page)"
        elif kind == "again":
            s = number("seconds")
            if s is None:
                return False
            text = f"page: answers again after {s} s"
        elif kind == "error":
            name, line, col = word("type", PAGE_ERRORS), number("line"), number("col")
            if name is None or line is None or col is None:
                return False
            text = f"page: error {name} at {line}:{col}"
        with self.lock:
            if kind == "bye":
                self._drop(page)
            elif kind == "hidden":
                if page in self.pages:
                    self.pages[page] = (self.pages[page][0], False)
            else:
                self._write(text)
        return True

    def check(self):
        """Called by the server loop, which runs at least every half second: note each visible page that has not asked
        for PAGE_SILENT seconds, once. After the computer slept (the clock jumped) every page is forgotten: the ones
        still there ask again by themselves."""
        now = self.clock()
        with self.lock:
            gap = now - self.looked
            if 0 <= gap < 5:
                return
            self.looked = now
            if not 0 <= gap <= PAGE_GAP:
                self.pages.clear()
                return
            for page, (last, visible) in list(self.pages.items()):
                if visible and page not in self.busy and now - last >= PAGE_SILENT:
                    self._drop(page)
                    self._write("page: an open page stopped asking 3 minutes ago without being closed: the browser "
                                "froze or was ended, or the computer slept")


class Server(ThreadingHTTPServer):
    # SO_REUSEADDR on Windows would let a second server bind the port of a running one.
    allow_reuse_address = os.name != "nt"

    def __init__(self, *args, **kwargs):
        self.lists, self.wsl_lists = tracker_pagelist.Lists(), tracker_pagelist.Wsl()
        self.changed = 0
        self.pagewatch = PageWatch()
        super().__init__(*args, **kwargs)

    def service_actions(self):
        """serve_forever calls this on every turn (at least every half second): no thread of its own is needed."""
        super().service_actions()
        try:
            self.pagewatch.check()
        except Exception as e:   # never ends the server loop
            t.log(f"page server: page check failed: {type(e).__name__}")

    def server_bind(self):
        """Windows also lets one program bind 127.0.0.1 and another 0.0.0.0 on the same port: a server from before hub
        mode and one from after it would both run. SO_EXCLUSIVEADDRUSE refuses that, whichever comes first."""
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        """A request that failed: a page that went away (reload, closed window) is normal and says nothing; anything
        else goes to tracker.log, not to stderr (under pythonw there is none, and after a restart it is
        restart.log)."""
        e = sys.exc_info()[1]
        if not isinstance(e, (ConnectionError, TimeoutError)):
            t.log(f"page server: request error: {e!r}")


def already_running():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/ping", timeout=1) as r:
            return b"claude-tracker" in r.read()
    except Exception:
        return False


def say(msg):
    """print, but safe under pythonw (double-click), where there is no console and sys.stdout is None."""
    if sys.stdout is not None:
        try:
            print(msg)
        except Exception:
            pass


NOTIFY_SENT_FILE = "notify-sent.json"   # shown notifications, handed from a restarting server to the next run
RESTART_LOG = "restart.log"             # stderr of the server a restart started (an import error after git pull)
NOTIFY_SENT_FRESH = 60                  # seconds: an older hand-over file (a crash between the two) is ignored
NOTIFY_JOIN = 40                        # seconds a restart waits for the notification thread to finish a look


def _key_ok(k):
    """A notifier key from the hand-over file: (session ID, pid[, episode]) of plain values."""
    return isinstance(k, list) and 2 <= len(k) <= 3 and all(isinstance(x, (str, int)) or x is None for x in k)


def save_sent(state):
    """Before a restart: the notifier's state (what was shown, when each was first seen, the status times and
    hosts, the run's start), so the new run continues it: nothing is shown twice, a question still waiting for
    notify_after keeps its timer, and an answered-then-blocked-again prompt is still told apart. The notifier
    has stopped (joined) before this is called. Never raises."""
    try:
        first, was, hosts = dict(state.get("first", {})), dict(state.get("since", {})), dict(state.get("host", {}))
        data = {"started": state.get("started"), "sent": [list(k) for k in list(state.get("sent", ()))],
                "first": [[list(k), v] for k, v in first.items()],
                "since": [[list(k), list(v)] for k, v in was.items()],
                "host": [[list(k), v] for k, v in hosts.items()]}
        with open(t.path(NOTIFY_SENT_FILE), "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception as e:
        t.log(f"page server restart: cannot keep the notification state: {e!r}")


def load_sent():
    """At start: the notifier's state handed over by a restart within NOTIFY_SENT_FRESH seconds, else {}; the file
    is removed either way. A malformed entry is skipped; a malformed file gives {}. Never raises."""
    p = t.path(NOTIFY_SENT_FILE)
    try:
        fresh = time.time() - os.path.getmtime(p) < NOTIFY_SENT_FRESH
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
        finally:
            os.remove(p)   # read once, also when it is not valid JSON
        if not fresh or not isinstance(d, dict):
            return {}
        num = (int, float)
        pairs = lambda name: [x for x in d.get(name) or [] if isinstance(x, list) and len(x) == 2 and _key_ok(x[0])]  # noqa: E731
        state = {"sent": {tuple(k) for k in d.get("sent") or [] if _key_ok(k)},
                 "first": {tuple(k): v for k, v in pairs("first") if isinstance(v, num) and not isinstance(v, bool)},
                 "since": {tuple(k): tuple(v) for k, v in pairs("since") if isinstance(v, list) and len(v) == 2
                           and (v[0] is None or isinstance(v[0], num)) and (v[1] is None or isinstance(v[1], str))},
                 "host": {tuple(k): v for k, v in pairs("host") if isinstance(v, str)}}
        if isinstance(d.get("started"), num) and not isinstance(d.get("started"), bool):
            state["started"] = d["started"]   # questions first seen in the old run are not "asked before the start"
        return state
    except FileNotFoundError:
        return {}
    except Exception as e:
        t.log(f"page server: cannot read {NOTIFY_SENT_FILE}: {e!r}")
        return {}


def restart_self(popen=None):
    """Restart server (issue #25): start `tracker.py serve --no-browser` from this clone, after this server has
    closed its port (a new serve exits at once while the old one still answers /ping). Design rule: child processes
    start with CREATE_NO_WINDOW, never detached; a Windows child keeps running after its parent exits. No env=: the
    child inherits TRACKER_HOME and TRACKER_PORT. Its stderr goes to RESTART_LOG in the data folder, so an error in
    pulled code that stops it before it can log is still written down; once running, request errors go to
    tracker.log (Server.handle_error), so the file stays empty after a good start. Never raises."""
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tracker.py")
    py = (pythonw() if os.name == "nt" else None) or sys.executable
    extra = {"creationflags": NO_WINDOW} if os.name == "nt" else {}
    try:
        with open(t.path(RESTART_LOG), "w", encoding="utf-8") as err:   # the child keeps its own copy of the handle
            (popen or subprocess.Popen)([py, script, "serve", "--no-browser"], stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=err, close_fds=True, **extra)
        return True
    except Exception as e:
        t.log(f"page server restart failed: {e!r}")
        return False


def serve(args):
    try:
        return _serve(args)
    except Exception as e:
        t.log(f"serve failed: {e!r}")
        say(f"serve failed: {e!r}")
        return 1


def start_updates(stop):
    """This run's Updater: notes what an update that was under way came to, and looks for releases."""
    global UPDATES
    clone = os.path.dirname(os.path.abspath(__file__))
    try:
        UPDATES = tu.Updater(clone, ts.tracker_version())
        UPDATES.unsaved = tu.at_start(clone)
        UPDATES.offer = tu.unfinished(clone, UPDATES.link)   # needs no look, which may be off or fail
        if tu.looks_by_itself():
            threading.Thread(target=UPDATES.loop, args=(stop,), daemon=True).start()
    except Exception as e:   # never keeps the page from starting
        t.log(f"page server: updates not available: {type(e).__name__}")


def _serve(args):
    global HUB_ON, FIRST_RUN, _pusher, UPDATES
    _setup_firewall.clear()   # the hub screen asks the firewall once per run
    HUB_ON = th.hub_mode()   # once, before the bind: a machine added or removed later needs a restart
    ts.tracker_version()   # now, so it names the code that was started: a later pull changes the files, not this run
    _hub_state["closed"] = False
    host = "0.0.0.0" if HUB_ON else "127.0.0.1"
    url = f"http://127.0.0.1:{PORT}/"
    for attempt in range(5):
        if already_running():
            if "--no-browser" not in args:
                say(f"Already running: {url} (opened in the {show_page(url)})")
            else:
                say(f"Already running: {url}")
            return 0
        try:
            server = Server((host, PORT), Handler)
            break
        except OSError:  # another server is just starting, or the old one is just stopping
            if attempt == 4:
                raise
            time.sleep(1)
    # this run's stop Event and push holder, made once the port is ours (an early return above must not replace the
    # holder of a run that is live in this process); the notifier, Join hub's push thread and the restart share them
    stop = threading.Event()
    with _pusher_lock:
        _pusher = {"thread": None, "stop": stop}
        run = _pusher
    # only the server that owns the port creates the machine file (O_EXCL; an existing one is never rewritten)
    try:
        if t.ensure_machine() is None:
            why = t.read_machine()[1]
            if why:   # an unusable file; when it could not be created, ensure_machine has logged why
                t.log(f"page server: {why} (left as it is; see `tracker.py selftest`)")
    except Exception as e:
        t.log(f"page server: cannot create {t.MACHINE_FILE}: {e!r}")
    # the one-time move of "hubs" and "profiles" from tracker-config.json into tracker-machine.json (D-34), before the
    # push thread starts so the hub link keeps working (every push reads through the fallback before, during and after
    # it, D-33). It logs its own lines, does nothing when there is nothing to move, takes its own lock and never stops
    # the server.
    try:
        t.migrate_connections()
    except Exception as e:
        t.log(f"page server: connections not moved: {type(e).__name__}")
    sweep_temp()
    t.index_open()     # the saved links and titles, before the first request; hooks and commands never open it
    t.reader_start()   # large transcripts not read yet are read beside the requests
    if HUB_ON:
        HUB.load()
        own_config()
        text = f"hub mode on: /api/push and /all are reachable from the network on port {PORT}"
        t.log("page server: " + text)
        say(text[0].upper() + text[1:])
    say(f"Claude sessions page: {url}  (runs until log-off, Settings > Server > Stop server on the page, or Ctrl+C;"
        " Settings > Server > Restart server restarts it)")
    if "--no-browser" not in args:
        say(f"Opened in the {show_page(url)}.")
    state = load_sent()
    watcher = None
    if os.name == "nt":
        watcher = threading.Thread(target=notifier, args=(stop,), kwargs={"state": state}, daemon=True)
        watcher.start()
    # the push thread (D-10), on every OS, at start only when a hub has a token here (D-09, D-25), and later when Join
    # hub stores one (start_push): at most one per run, in this run's holder. A hub added by the command line is used
    # by Sync now at once and by the push thread after Restart server.
    push_state = PUSH
    try:
        if any(h.get("token") for h in t.hub_list()):
            start_push()
    except Exception as e:
        t.log(f"page server: push thread not started: {e!r}")
    start_moves()
    start_switches()
    try:   # the first-run choice (D-15) is decided once per run, after the machine file exists
        FIRST_RUN = bool(t.first_run_due(HUB_ON))
    except Exception as e:
        FIRST_RUN = False
        t.log(f"page server: first-run check failed: {type(e).__name__}")
    start_updates(stop)   # last: a start that got here has loaded, so an update counts as done
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        FIRST_RUN = False   # no later run or test inherits it
        stop.set()
        server.server_close()
        if run.get("moves"):
            run["moves"].join(MOVES_JOIN)   # a read of a folder that hangs is left behind (a daemon thread)
        if run.get("news"):
            run["news"].join(MOVES_JOIN)   # a hub that is slow to answer is left behind (a daemon thread)
        if run.get("moving"):
            packing = run["jobs"].close()   # a pack being made (Ctrl+C) is finished first; a second Ctrl+C ends it
            with contextlib.suppress(KeyboardInterrupt):
                run["moving"].join(None if packing else MOVES_JOIN)
        if run.get("switching"):
            copying = run["switches"].close()   # as a pack: a copy is finished first
            with contextlib.suppress(KeyboardInterrupt):
                run["switching"].join(None if copying else MOVES_JOIN)
        t.reader_stop()
        if HUB_ON:   # on every way out, and before restart_self: the new server reads the store at its start
            try:
                _hub_close()
                HUB.flush()
            except Exception as e:
                t.log(f"page server: hub store not saved: {e!r}")
        if not getattr(server, "restart", False):   # Stop: a send in flight ends and is saved before the index closes
            try:
                _join_sends(run, push_state, "page server")
            except KeyboardInterrupt:   # a second Ctrl+C: stop waiting
                pass
            finally:
                t.index_close()
    if getattr(server, "restart", False):
        try:
            if watcher:
                watcher.join(NOTIFY_JOIN)   # let a look (and a toast) in progress finish before its state is saved
            _join_sends(run, push_state, "page server restart")
            t.index_close()   # after the join, so what a send in flight got is saved; before restart_self
            save_sent(state)
        finally:
            if UPDATES and UPDATES.helper_dir:   # the helper learns which process it waits for
                restart_self(popen=UPDATES.restarting())
            else:
                restart_self()
    UPDATES = None   # no later run or test inherits it
    return 0


def _join_sends(run, push_state, who):
    """Wait, at most PUSH_JOIN s, for this run's push thread and every send in flight; stop must be set. Also with no
    push thread: Sync now sends may be in flight. Never raises."""
    try:
        with _pusher_lock:   # stop is set: no thread can start now; the one that did (at start or by Join hub)
            pusher = run["thread"]   # is the one joined
        with push_state.lock:
            sending = any(th.is_alive() for th in push_state.inflight)
        if sending:
            say(f"Sends to the hub are finishing (up to {tp.PUSH_JOIN:g} s)...")
        tp.join(push_state, pusher, tp.PUSH_JOIN)
    except Exception as e:
        t.log(f"{who}: push sends not joined: {e!r}")


def page():
    """The page template (tracker_page.html next to this file), read on each request."""
    if "page" in _FROZEN:
        return _FROZEN["page"]
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tracker_page.html"), encoding="utf-8") as f:
        return f.read()


def all_page():
    """The merged page (tracker_all.html next to this file) as bytes, read on each request and served unchanged."""
    if "all" in _FROZEN:
        return _FROZEN["all"]
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tracker_all.html"), "rb") as f:
        return f.read()
