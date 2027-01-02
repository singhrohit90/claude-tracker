"""Local Claude Code session tracker (README.md).

Commands:
  python tracker.py install [--profile <label>] [--from <folder>|off]   set this Windows machine up: hooks and the session commands
                                    (also into every profile folder in "profiles", or only the one named)
  python tracker.py uninstall       remove the hook and the session commands again
  python tracker.py                 list running, parked and not-parked sessions
  python tracker.py list [--all] [--json]
  python tracker.py hook            SessionStart / SessionEnd hook (JSON on stdin)
  python tracker.py dismiss <name or session id prefix>
  python tracker.py lineage <session id>   IDs this session had before /clear
  python tracker.py selftest
  python tracker.py machine [--label L] [--timezone Z]   this machine's id, label and time zone
  python tracker.py hub [--add <url> --token <token> | --remove <url>]
                                    the hubs this machine sends its sessions to (README "Hubs (v2)")
  python tracker.py hub-serve [--add-machine <label> | --remove-machine <label> | --viewer-key [--new]]
                                    the machines that may send their sessions to this one, and the viewer key of
                                    /all (README "Hub mode")
  python tracker.py serve          browser page on http://127.0.0.1:47321 (tracker_web.py)
  python tracker.py mcp [--profile <label>]... [--wsl]   read-only MCP server on stdin/stdout, so an agent can ask about
                                    your sessions (README "Ask an agent")
  python tracker.py update [--now [--all]]   look for a newer release and say; --now takes it while the page server
                                    is stopped (--all: also one your other computers must take too) (README "Update")
  python tracker.py open            open that page in the browser (when the server is running)
  python tracker.py open-app        open the installed app "Claude sessions" (else like open); run by a
                                    notification click through the claude-tracker: URL scheme
  python tracker.py backup          copy this machine's data files below into machines/<id>/ of the backup clone,
                                    commit, push (README "Back up")
  python tracker.py wsl-setup <distro> <user>   also track the Claude sessions of that WSL user (README)
  python tracker.py areas --suggest [--write]   propose project areas for the page from your past sessions
  python tracker.py asks [--test "<text>"]      sessions whose last reply asks you something; try a pattern
  python tracker.py move-setup | move-out <session id> | session-pull [<session id>] | session-check [<session id>]
                                    carry a session to another computer through a synced folder (README "Move a
                                    session to another computer"; tracker_pack.py)
  python tracker.py status | mark park|done | intents | exclude <file>...
                                    used by the session commands /park, /close, /can-close, /handoff

Data (all in ~/.claude, override the folder with env TRACKER_HOME):
  session-events.jsonl   start/end lines, written by the hook
  session-intent.jsonl   park/done lines, written by `mark` (/park, /close) and dismiss
  tracker-legacy.json    old Notion rows with no session ID, shown until parked or dismissed
  tracker.log            hook errors
  update-state.json      the last update of the tracker: its step, the commits from and to, what went wrong, and the
                         release put away with Later (tracker_update.py); update.lock beside it is empty
  tracker-comments.json  comments on session rows, written by the page (POST /api/comment)
  tracker-index.db       what was read from the transcripts (paths, titles, artifact links; no conversation text),
                         and, with a hub, what each hub last accepted (send counts: fingerprints, no address);
                         written only by the page server (tracker_index.py, README "The saved index")
  tracker-config.json    your settings (optional): "areas" (page filters), "ignore" (folders never tracked),
                         "diff" (the diff button's command), "notify" (false: no Windows notifications),
                         "notify_after" (seconds before a notification),
                         "notify_kinds" (which kinds notify: a permission prompt, a question),
                         "notify_mute" (projects and sessions that never notify),
                         "ask_patterns" (when a reply counts as asking you) and
                         "exclude_areas" (areas never sent)
  tracker-config.json.last   the one last backup of the settings: the file's bytes before its latest change
                         (.bak-<time> copies are still made by the CLI writes and the one-time move); the page's
                         Reset to last swaps it back
  tracker-config.default.json   in the clone, beside tracker.py: what Reset to default on the page writes; it never
                         holds "hubs" or "profiles", which Reset to default keeps in tracker-machine.json
  tracker-machine.json   this machine's id, label and time zone, "hubs" (where to send this machine's sessions),
                         "profiles" (several Claude config folders, README "Profiles"); both read from
                         tracker-config.json until the one-time move at the next page server start, install or
                         hub change; and "hub_tokens" (one token per hub, never in
                         tracker-config.json), "hub_proven" (which pairings a hub has proved to
                         this machine; no token) and "hub_pending" (a Join hub from the page that the hub has not
                         accepted yet: hub address, code time and whether the code was a hub's join code, never the
                         token), "setup_choice" (the answer to
                         the page's one-time first-run choice: single, create or join) and "new_install" (written
                         once when the file is created: true when none of the tracker's data files existed yet);
                         created by serve, install,
                         machine, hub --add or the page's Join hub. A backup keeps only its id, label, time zone,
                         "hubs" (address and label) and "profiles", as machines/<id>/machine-settings.json;
                         "hub_tokens", "hub_pending", "hub_proven", "setup_choice" and "new_install" are never backed up
  tracker-hub.json       hub mode only: one entry per machine that may send here (label, SHA-256 of its token, the
                         machine id it is bound to), the viewer key and the "hub" flag. Written by hub-serve and by the
                         page's Hub setup (Create hub, Add a machine, Remove); the bound id by the page server. Never
                         backed up
  tracker-hub-snapshots.json   hub mode only: the latest snapshot of each sending machine, written only by the page
                         server
  tracker-hub.lock       hub mode only: empty; hub-serve and the page server lock it to change tracker-hub.json
  tracker-hub-exclude.txt   hub mode only: which tracker-config.json hides rows from /all; written by the page server
  tracker-wsl.json       {"distro": ..., "user": ...}, written by wsl-setup: also read that WSL user's ~/.claude
                         through \\wsl.localhost (event, intent and status files, /proc/<pid>/stat for liveness)
  sessions/<pid>.json    Claude Code's own live status per open session (read only; the .key files are never opened)
  projects/*/<id>.jsonl  Claude Code's transcripts (read only): session titles, links of published artifacts, and
                         the end of an idle session's last reply (does it ask you something?)
Each session's next step and pending count are read from the HANDOFF*.md in its folder whose
first line is "Owner: <session id> (...)".

Standard library only. There is no network unless you configure a hub (README "Hubs (v2)"), with one exception, below:
with a hub, the page server sends this machine's snapshot to each hub in "hubs" that has a token here
(tracker_push.py). The exception: in a clone whose origin is on github.com, the page server (and `update`) asks GitHub
for the newest release and fetches its tag; nothing about this computer or its sessions is sent (tracker_update.py;
TRACKER_UPDATE_CHECK=off stops the looking by itself).
The page server listens on the network only in hub mode (README "Hub mode": Create hub on the page, or at least one
machine added, decided when the server starts). Then other machines reach only POST /api/push, and with the viewer key the read-only
/all and /api/all.
The hook touches no other process and starts no child.
Only `backup` (a daily scheduled task, install-backup-task.ps1, or the page's Back up now button) runs git that pushes, to
your own private backup repo; its clone is ~/.claude/tracker-backup (env TRACKER_BACKUP overrides it). `move-out` and
`session-pull` run git in the session's own repo: they fetch from its origin, and session-pull switches and
fast-forwards the branch; neither commits or pushes.
"""
import contextlib
import datetime as dt
import glob
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

NO_PID_RUNNING_HOURS = 24
CLEAR_GAP_SECONDS = 30
START_TOLERANCE_SECONDS = 5


# ---------------------------------------------------------------- paths and small helpers

def home():
    """Where Claude Code's files (sessions/, projects/) and the tracker's data are read: TRACKER_HOME (tests),
    else Claude Code's own folder (CLAUDE_CONFIG_DIR or ~/.claude)."""
    return os.environ.get("TRACKER_HOME") or claude_dir()


def path(name):
    return os.path.join(home(), name)


def claude_dir():
    """Claude Code's own folder (settings.json, commands/): CLAUDE_CONFIG_DIR, else ~/.claude. Unlike home(),
    TRACKER_HOME does not move it."""
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def default_home():
    """The default profile folder, where tracker-config.json ("profiles") and tracker-machine.json live: TRACKER_HOME
    (tests), else ~/.claude. Never CLAUDE_CONFIG_DIR. With profiles, every shared settings and data file
    (shared_path()) is read here too, so a CLI, page server or hook run inside a work session finds the same ones."""
    return os.environ.get("TRACKER_HOME") or os.path.join(os.path.expanduser("~"), ".claude")


def shared_home():
    """The folder of the tracker's shared settings and data (tracker-config.json, tracker-wsl.json,
    tracker-legacy.json, tracker-comments.json): home(), as before, unless "profiles" is configured and home() is
    another folder (a run inside a work session): then default_home(). Session files, session-cost/, projects/,
    sessions/ and tracker.log stay per profile (path())."""
    h = home()
    if norm(h) == norm(default_home()):
        return h
    return default_home() if configured_profiles() else h


def shared_path(name):
    return os.path.join(shared_home(), name)


# ---------------------------------------------------------------- profiles (several Claude folders) and machine file

LABEL_MAX = 24   # characters (code points), not bytes
_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f]")


def valid_label(s):
    """A profile or machine label: text of 1 to LABEL_MAX characters after strip(), no control characters."""
    return isinstance(s, str) and 0 < len(s.strip()) <= LABEL_MAX and not _CONTROL.search(s)


def profiles(cfg=None):
    """The Claude folders to read: ([{"dir", "label", "home"}, ...], problems). Never raises. "profiles" is read from
    tracker-machine.json, else (until the one-time move, migrate_connections) from cfg or the default folder's
    tracker-config.json (connection). Without a usable list, one source: home() with label "" (today); a machine
    file "profiles": [] wins over a list in the config."""
    raw = connection("profiles", cfg)[0]
    fallback = [{"dir": home(), "label": "", "home": True}]
    if raw is None or raw == []:
        return fallback, []
    if not isinstance(raw, list):
        return fallback, ['"profiles" must be a list; ignored']
    out, problems, labels, dirs = [], [], set(), set()
    for n, p in enumerate(raw, 1):
        why = _profile_problem(p, labels, dirs)
        if why:
            problems.append(f"profile {n}: {why}")
            continue
        d = os.path.abspath(os.path.expanduser(p["dir"]))
        labels.add(p["label"].strip().casefold())
        dirs.add(norm(d))
        out.append({"dir": d, "label": p["label"].strip(), "home": norm(d) == norm(default_home())})
    return (out or fallback), problems


def configured_profiles():
    """profiles() when "profiles" names at least one usable folder, else [] (today's single folder)."""
    sources, _ = profiles()
    return sources if sources[0]["label"] else []


def _profile_problem(p, labels, dirs):
    if not isinstance(p, dict):
        return "not an object"
    d, label = p.get("dir"), p.get("label")
    if not isinstance(d, str) or not d.strip():
        return '"dir" must be a folder name'
    if _CONTROL.search(d) or '"' in d:
        return '"dir" has a control character or a double quote'
    if any(c in os.path.expanduser(d) for c in "$`"):   # they expand in the resume command's "..." (PowerShell)
        return '"dir" has a $ or a backtick'
    if not os.path.isabs(os.path.expanduser(d)):
        return f'"dir" must be a full path: {d}'
    if not valid_label(label):
        return f'"label" must be 1 to {LABEL_MAX} characters without control characters'
    if label.strip().casefold() in labels:
        return f'label "{label.strip()}" is used twice'
    if norm(os.path.abspath(os.path.expanduser(d))) in dirs:
        return f"folder {d} is listed twice"
    return ""


MACHINE_FILE = "tracker-machine.json"


def machine_path():
    return os.path.join(default_home(), MACHINE_FILE)


def default_label():
    """This machine's name, as a label: the computer name, else "this machine"."""
    import platform
    name = ""
    try:
        name = platform.node()
    except Exception:
        pass
    name = (name or os.environ.get("COMPUTERNAME") or "").strip()
    name = _CONTROL.sub("", name)[:LABEL_MAX].strip()
    return name or "this machine"


def read_machine():
    """(info, problem): the machine file's content when it is a dict with an id; (None, "") when there is no file;
    (None, why) when it cannot be used. Never writes."""
    p = machine_path()
    if not os.path.exists(p):
        return None, ""
    for left in range(_IO_TRIES - 1, -1, -1):
        try:
            with open(p, encoding="utf-8-sig") as f:
                info = json.load(f)
            break
        except PermissionError as e:   # a writer is replacing the file (Windows): wait a moment, as the writers do
            if not left:
                return None, f"{MACHINE_FILE} cannot be read: {e}"
            time.sleep(_IO_WAIT)
        except (OSError, ValueError) as e:
            return None, f"{MACHINE_FILE} cannot be read: {e}"
    if not isinstance(info, dict):
        return None, f"{MACHINE_FILE} is not a JSON object"
    if not isinstance(info.get("id"), str) or not info["id"]:
        return None, f'{MACHINE_FILE} has no "id"'
    return info, ""


def machine_label():
    """The machine file's label when it is usable, else default_label(). Never creates the file."""
    info, _ = read_machine()
    if info and valid_label(info.get("label")):
        return info["label"].strip()
    return default_label()


def ensure_machine():
    """Create tracker-machine.json once (id, label, time zone) and return its content, or None when it cannot be
    created or read. An existing file is never rewritten, readable or not (its id stays). Called only by install,
    the machine command and the page server, never by a read path such as collect(), list or backup.
    The content is written to a temp file first and then linked to the final name, which fails when that name
    exists; so a second process never sees an empty or half-written file while the first one creates it.
    "new_install" is true when none of the tracker's data files (TRACKER_DATA_FILES) existed when this created the
    file; it is written only at creation and never added to an existing file."""
    import uuid
    p = machine_path()
    folder = os.path.dirname(p)
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError as e:
        log(f"machine file: cannot create {folder}: {e}")
        return None
    if os.path.exists(p):
        return read_machine()[0]
    info = {"id": uuid.uuid4().hex, "label": default_label(), "timezone": system_timezone(),
            "new_install": not _has_tracker_data()}
    tmp = os.path.join(folder, f".tracker-machine-{os.getpid()}-{uuid.uuid4().hex}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except OSError as e:
        log(f"machine file: cannot create {p}: {e}")
        return None
    try:
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(info, f, indent=1, ensure_ascii=False)
        except OSError as e:
            log(f"machine file: cannot write {p}: {e}")
            return None
        try:
            os.link(tmp, p)   # atomic, and never replaces an existing file
        except FileExistsError:
            return read_machine()[0]
        except OSError:
            return _create_machine_in_place(p, info)   # a file system without hard links
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return info


def _create_machine_in_place(p, info):
    """The old way, for a folder where os.link fails: create with O_EXCL, then write. Another process can see the
    file empty or half-written for a moment, so a failed read of it is retried for up to about 1 s."""
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        for _ in range(20):
            got, why = read_machine()
            if got is not None or not why:
                return got
            time.sleep(0.05)
        return read_machine()[0]
    except OSError as e:
        log(f"machine file: cannot create {p}: {e}")
        return None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(info, f, indent=1, ensure_ascii=False)
    except OSError as e:
        log(f"machine file: cannot write {p}: {e}")
        return None
    return info


# The tracker's own data files: one of them in the default folder or in home() means the tracker was used before
# (D-03). install's own writes (settings.json, commands/, tracker/, session-cost/), tracker-config.json (it may be
# written before install, for "profiles"), Claude Code's files and tracker.log are not counted.
TRACKER_DATA_FILES = ("session-events.jsonl", "session-intent.jsonl", "tracker-legacy.json", "tracker-comments.json",
                      "session-marks.jsonl", "tracker-wsl.json", "tracker-hub.json")


def _has_tracker_data():
    """True when one of TRACKER_DATA_FILES exists in default_home() or home(). Only tests that a file exists; never
    opens one and never raises."""
    try:
        folders = []
        for d in (default_home(), home()):
            if d not in folders:
                folders.append(d)
        return any(os.path.exists(os.path.join(d, n)) for d in folders for n in TRACKER_DATA_FILES)
    except Exception:
        return False


def is_new_install(info):
    """Whether the first-run choice may be offered for this machine file's content: the machine file says
    "new_install": true (only JSON true), or FIRST_RUN_FOR_EXISTING_INSTALLS is True. A file without the key, or
    with any other value, counts as an existing install. The only place that decides which installs see it (D-03)."""
    if not isinstance(info, dict):
        return False
    return info.get("new_install") is True or FIRST_RUN_FOR_EXISTING_INSTALLS


# The owner's choice D-03: True also offers the first-run choice to existing single-machine installs that never answered.
FIRST_RUN_FOR_EXISTING_INSTALLS = False
SETUP_CHOICES = ("single", "create", "join")


def setup_choice():
    """The recorded answer to the page's first-run choice (one of SETUP_CHOICES), else None: a missing or unusable
    machine file, no answer or an unknown value. Reads the file on every call; never creates it; never raises."""
    try:
        info = read_machine()[0]
        got = info.get("setup_choice") if isinstance(info, dict) else None
        return got if isinstance(got, str) and got in SETUP_CHOICES else None
    except Exception:
        return None


def set_setup_choice(choice):
    """Record the answer in tracker-machine.json "setup_choice". Returns "" or a problem. Only a string of
    SETUP_CHOICES is written; the problem never echoes the input. Never creates the machine file. Every other key
    and its order stay; the value already stored writes nothing."""
    if not isinstance(choice, str) or choice not in SETUP_CHOICES:
        return f"The setup choice must be one of: {', '.join(SETUP_CHOICES)}."
    p = machine_path()
    with _machine_lock:   # the read-modify-write; calls nothing else that takes the lock
        info, why = read_machine()
        if info is None:
            return f"Cannot read {p} ({why or 'it does not exist'})."
        if info.get("setup_choice") == choice:
            return ""
        err = _write_machine(dict(info, setup_choice=choice))
    return f"Cannot write {p}: {err}" if err else ""


TIMEZONE_PROBLEM = "The time zone must be an IANA name such as Asia/Singapore or UTC."


def region_chosen(info):
    """True when the Region of a machine file (a dict) counts as chosen: "timezone_set" is the boolean true, or the
    file has no "timezone_set" entry (written before this version or by a new install) and holds a valid zone other
    than a first-run default: "UTC" (Windows) or this system's own zone (Linux/WSL, e.g. Etc/UTC), which ensure_machine
    writes. Only a person could have set any other zone. An entry that is present and not true is never chosen."""
    if not isinstance(info, dict):
        return False
    if "timezone_set" in info:
        return info["timezone_set"] is True
    zone = info.get("timezone")
    if not isinstance(zone, str) or zone == "UTC" or not valid_timezone(zone):
        return False
    try:
        return zone != system_timezone()
    except Exception:
        return True


def set_timezone(zone, seed=False):
    """Set the Region: tracker-machine.json "timezone". Returns (outcome, problem): outcome "written", "same",
    "chosen" or "" (a problem). A write also sets "timezone_set" to true, the mark that the Region was chosen. A seed
    (the page's first-load fill from the browser's zone) writes only while the Region was not chosen and returns
    "chosen" otherwise (see region_chosen: the mark is true, or a file without the mark holds a zone other than
    "UTC" and the system zone); the value already stored with the mark already true writes nothing ("same"). It is read inside the lock
    that guards the write. Never creates the machine file.
    Every other key and its order stay; the problem never echoes the input."""
    if not valid_timezone(zone):
        return "", TIMEZONE_PROBLEM
    p = machine_path()
    with _machine_lock:   # the read-modify-write; calls nothing else that takes the lock
        info, why = read_machine()
        if info is None:
            return "", f"Cannot read {p} ({why or 'it does not exist'})."
        if seed and region_chosen(info):
            return "chosen", ""
        if not seed and info.get("timezone_set") is True and info.get("timezone") == zone:
            return "same", ""
        err = _write_machine(dict(info, timezone=zone, timezone_set=True))
    return ("", f"Cannot write {p}: {err}") if err else ("written", "")


def first_run_due(hub_on, cfg=None):
    """True when the page should offer the one-time first-run choice: hub mode off, no hub in tracker-machine.json
    (else, until the one-time move, in tracker-config.json; cfg, when given, is used instead of reading that file), a
    usable machine file with no recorded choice, and a new install. Never raises; a choice that cannot be recorded
    is never offered."""
    try:
        if hub_on:
            return False
        if hubs_config(cfg)[0]:
            return False
        info, _ = read_machine()
        if info is None:
            return False
        if setup_choice() is not None:
            return False
        return bool(is_new_install(info))
    except Exception:
        return False


# ---------------------------------------------------------------- hubs (v2): where this machine sends its sessions
# "hubs" (a list of {"url"}) and "profiles" are kept in tracker-machine.json (CONNECTION_KEYS); until the one-time move
# (migrate_connections: at the next page server start, install or hub change) they are read from tracker-config.json
# (connection). The tokens live only in tracker-machine.json under "hub_tokens" ({url: token}), so a copied config
# never carries one. Nothing here opens a connection: the page server sends (tracker_push.py); this file only reads
# and writes the two JSON files.
# "hub_pending" in tracker-machine.json ({url: {"created": <UTC seconds>, "expired": <bool>}}) records a Join hub from
# the page that the hub has not accepted yet; a waiting entry made from a hub's join code also holds "join_code": true.
# It never holds the token. hub_store and hub_unstore are the bodies of `hub --add` and `hub --remove`, so the page and
# the CLI write the same files the same way.

CONNECTION_KEYS = ("hubs", "profiles")   # this order everywhere (selftest, the page's Connections block)
_UNREAD = object()   # connection()'s "info not given": None means "read, and no usable machine file"


def _connection_file(key):
    """The file a connection key is read from until the one-time move: "profiles" from the default folder's
    tracker-config.json, "hubs" from the shared one (the same file unless a run from a non-default home has no
    profiles). Never shared_path for "profiles": shared_path -> shared_home -> configured_profiles -> profiles ->
    connection would recurse."""
    if key == "profiles":
        return os.path.join(default_home(), "tracker-config.json")
    return shared_path("tracker-config.json")


def _same_connection(a, b):
    """True when two stored values are the same JSON (types strict, the order of an object's members free)."""
    try:
        return (json.dumps(a, sort_keys=True, ensure_ascii=False)
                == json.dumps(b, sort_keys=True, ensure_ascii=False))
    except Exception:
        return False


def connection(key, cfg=None, info=_UNREAD):
    """(value, source) of a connection key ("hubs" or "profiles"): from tracker-machine.json when it holds the key
    (any value, [] and null included: source "machine"), else from the config (source "config"): cfg when given,
    else the key's file (_connection_file); (None, "") when neither holds it. info is the machine file content a
    caller already read (read_machine()[0], may be None); not given, the file is read once here. Never raises, never
    writes and never creates a file."""
    try:
        if info is _UNREAD:
            try:
                info = read_machine()[0]
            except Exception:   # a file nested too deep, for example: no usable machine file
                info = None
        if isinstance(info, dict) and key in info:
            return info[key], "machine"
        if cfg is None:
            cfg = read_config(_connection_file(key))
        if isinstance(cfg, dict) and key in cfg:
            return cfg[key], "config"
        return None, ""
    except Exception:
        return None, ""


HUB_USAGE ="usage: python tracker.py hub [--add <url> --token <token> | --remove <url>]"
HUB_TOKEN_MAX = 512


def hub_url(url):
    """The normalised hub URL (scheme and host lower-cased, trailing / dropped), or None: only http:// or https://
    with a host, no user name or password, no query, no fragment, a valid port, no space or control character.
    Never raises."""
    try:
        if not isinstance(url, str):
            return None
        s = url.strip()
        if not s or _CONTROL.search(s) or any(c.isspace() for c in s) or "?" in s or "#" in s:
            return None
        parts = urllib.parse.urlsplit(s)
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc:
            return None
        parts.port   # raises ValueError for a port that is not a number from 0 to 65535
        return f"{scheme}://{parts.netloc.lower()}{parts.path.rstrip('/')}"
    except Exception:
        return None


_HOST_PORT = re.compile(r"((?:[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)|(?:\[[0-9A-Fa-f:.]+\]))(?::([0-9]{1,5}))?")


def hub_address(text, default_port):
    """The one function that turns what the owner types into a hub URL: a bare computer name (or IPv4 address, or
    bracketed IPv6 address) gets default_port, `name:port` keeps its port, text with :// goes through hub_url as
    given; None for anything else. default_port is a parameter (the page server's own), so no port is copied here.
    Never raises."""
    try:
        if not isinstance(default_port, int) or isinstance(default_port, bool) or not 1 <= default_port <= 65535:
            return None
        if not isinstance(text, str):
            return None
        s = text.strip()
        if not s:
            return None
        if "://" in s:
            return hub_url(s)
        m = _HOST_PORT.fullmatch(s)
        if not m:
            return None
        port = default_port if m.group(2) is None else int(m.group(2))
        if not 1 <= port <= 65535:
            return None
        return hub_url(f"http://{m.group(1)}:{port}")
    except Exception:
        return None


def hub_host(url):
    """A hub's display name: its host name (office-laptop for http://office-laptop:47321)."""
    try:
        return urllib.parse.urlsplit(url).hostname or url
    except Exception:
        return url


def valid_token(s):
    """A hub token: 1 to HUB_TOKEN_MAX visible ASCII characters (no space, control character or non-ASCII), so it
    is safe in an Authorization header."""
    return isinstance(s, str) and 0 < len(s) <= HUB_TOKEN_MAX and all("!" <= c <= "~" for c in s)


def mask_token(s):
    """How a token is shown: **** plus its last 4 characters, only **** for one under 8 characters."""
    return "****" + s[-4:] if len(s) >= 8 else "****"


def _hub_entry_url(entry, bare=False):
    """The normalised URL of a "hubs" entry {"url": ...} (with bare=True also of a bare string), else None."""
    if isinstance(entry, dict) and isinstance(entry.get("url"), str):
        return hub_url(entry["url"])
    if bare and isinstance(entry, str):
        return hub_url(entry)
    return None


def hubs_config(cfg=None, info=_UNREAD):
    """(urls, problems): the normalised URLs of "hubs" in list order, and why each skipped entry was skipped. "hubs"
    is read from tracker-machine.json (info: its content when the caller already read it), else, until the one-time
    move, from cfg or the shared tracker-config.json (connection). Never raises."""
    try:
        raw = connection("hubs", cfg, info)[0]
        if raw is None or raw == []:
            return [], []
        if not isinstance(raw, list):
            return [], ['"hubs" must be a list; ignored']
        urls, problems = [], []
        for n, entry in enumerate(raw, 1):
            if not isinstance(entry, dict) or not isinstance(entry.get("url"), str):
                problems.append(f'hub {n}: must be {{"url": "http://<host>:<port>"}}')
                continue
            u = hub_url(entry["url"])
            if u is None:
                problems.append(f"hub {n}: not an http:// or https:// address: {entry['url']}")
            elif u in urls:
                problems.append(f"hub {n}: {u} is listed twice")
            else:
                urls.append(u)
        return urls, problems
    except Exception:
        return [], []


def hub_urls_for_sure():
    """The configured hub URLs as a set, from a read that worked; None when the file that lists them is missing,
    unreadable or not in its shape, so that nothing is deleted on a guess. hub_list() gives [] for both. Never
    raises."""
    try:
        info = read_machine()[0]
        if info is None:
            return None
        if "hubs" not in info:   # before the one-time move the shared config lists them
            with open(shared_path("tracker-config.json"), encoding="utf-8-sig") as f:
                info = json.load(f)
        raw = info.get("hubs")
        if raw is not None and not isinstance(raw, list):
            return None
        return set(hubs_config(info=info)[0]) if raw else set()
    except Exception:
        return None


def hub_tokens():
    """{normalised url: token} from tracker-machine.json "hub_tokens"; {} when the file is missing or unusable.
    Keys that are not hub URLs and values that are not valid tokens are skipped; when two keys name one URL the
    first wins. Never creates or writes the file; never raises."""
    try:
        return _tokens_of(read_machine()[0])
    except Exception:
        return {}


def _tokens_of(info):
    """hub_tokens() from a machine file's content already read."""
    raw = info.get("hub_tokens") if isinstance(info, dict) else None
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in raw.items():
        u = hub_url(k)
        if u is not None and u not in out and valid_token(v):
            out[u] = v
    return out


def hub_proven(fingerprint):
    """Has a hub proved this pairing to this machine before ("hub_proven" in tracker-machine.json)? True or False,
    or None when the file is there and cannot say (unreadable, locked, damaged): not the same as never. Never
    raises."""
    info, why = _read_machine_safe()
    if why:
        return None
    seen = info.get("hub_proven", []) if info else []
    return fingerprint in seen if isinstance(seen, list) else None


def set_hub_proven(fingerprint):
    """Remember that a hub proved this pairing: "" or a problem. The fingerprint is of the pairing, not of an address,
    and is never a token or its hash. Nothing removes it: a new join makes a new token."""
    try:
        with _machine_lock:
            info, why = _usable_machine()
            if info is None:
                return why
            seen = info["hub_proven"] if isinstance(info.get("hub_proven"), list) else []
            if fingerprint in seen:
                return ""
            return _write_machine(dict(info, hub_proven=seen + [fingerprint]))
    except Exception as e:
        return type(e).__name__


def hub_list(cfg=None):
    """[{"url", "host", "token"}] for each configured hub in list order; token None when this machine has none
    for it; "waiting": True is added for a page join no hub has accepted yet. [] when no hub is configured. The hubs
    come from tracker-machine.json, else (until the one-time move) from cfg or the shared tracker-config.json; the
    machine file is read exactly once here, for the hubs, the tokens and the waiting joins. Never raises."""
    try:
        try:
            info = read_machine()[0]   # one read for all three: hubs, tokens and waiting joins come from one file
        except Exception:
            info = None
        urls = hubs_config(cfg, info)[0]
        if not urls:
            return []
        tokens = _tokens_of(info)
        waiting = {u for u, e in _pending_of(info).items() if not e["expired"]}
        out = []
        for u in urls:
            h = {"url": u, "host": hub_host(u), "token": tokens.get(u)}
            if hub_url(u) in waiting:
                h["waiting"] = True   # no hub has accepted this join yet: the push sends no session rows to it
            out.append(h)
        return out
    except Exception:
        return []


CONFIG_UNREADABLE = "tracker-config.json cannot be read, so exclude_areas cannot be applied"
CONFIG_MISSING = "tracker-config.json is missing, so exclude_areas cannot be applied"
_push_config_logged = set()   # push_config's log-once memory, cleared by a read that works


def push_config():
    """(cfg, hubs, problem) from ONE read of the shared config, for one send (a push tick or Sync now): the hub list
    and the areas + exclude_areas the rows are filtered by all come from this cfg, so a save between two reads
    (delete + rename, or a half-written file) cannot drop exclude_areas. While pushing, a missing, blank or broken
    file (or one that is not a JSON object) is (None, None, problem): nothing is sent and no hub's push state is
    pruned. The problem is logged once per distinct text until a read works. hub_list() and hubs_config() outside
    pushing are unchanged (there a missing file is no hubs). Never raises."""
    problem = CONFIG_UNREADABLE
    try:
        with open(shared_path("tracker-config.json"), encoding="utf-8-sig") as f:
            cfg = json.loads(f.read())
        if isinstance(cfg, dict):
            _push_config_logged.clear()
            return cfg, hub_list(cfg), ""
    except FileNotFoundError:
        problem = CONFIG_MISSING
    except Exception:
        pass
    try:
        if problem not in _push_config_logged:
            _push_config_logged.add(problem)
            log(f"push: {problem}")
    except Exception:
        pass
    return None, None, problem


_machine_lock = threading.Lock()   # one writer at a time in this process; not re-entrant: a function holding it
# never calls another one that takes it (a second process, such as the hub command, can still race: as before)
_config_lock = threading.Lock()    # one writer of tracker-config.json at a time in this process. Lock order:
# _machine_lock before _config_lock, never the reverse; neither is re-entrant, so a function holding one never calls
# another that takes the same lock; readers take no lock. A CLI write (areas --suggest --write) racing a page save
# runs in another process, so one of the two can be lost (last write wins).


_IO_TRIES = 10    # Windows refuses os.replace while another open of the target exists (a reader, a scanner)
_IO_WAIT = 0.05   # seconds between those tries


def _replace_retry(tmp, dst):
    """os.replace(tmp, dst), tried up to _IO_TRIES times while it is refused with PermissionError (Windows: another
    reader has dst open for a moment). The last refusal is raised."""
    for left in range(_IO_TRIES - 1, -1, -1):
        try:
            os.replace(tmp, dst)
            return
        except PermissionError:
            if not left:
                raise
            time.sleep(_IO_WAIT)


def _write_machine(info):
    """Write tracker-machine.json through a unique temp file and os.replace; 0600 on POSIX (it may hold hub
    tokens). Returns "" or the error text; the temp file never stays behind."""
    import uuid
    p = machine_path()
    tmp = os.path.join(os.path.dirname(p), f".tracker-machine-{os.getpid()}-{uuid.uuid4().hex}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(info, f, ensure_ascii=False, indent=1)
            f.write("\n")
        _replace_retry(tmp, p)
        if os.name != "nt":
            os.chmod(p, 0o600)
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return str(e)
    return ""


def _write_config(file, cfg, existed, dated=True):
    """Write a config file (UTF-8 without BOM, indent 2, LF) through a unique temp file and os.replace. The new
    content's temp file is written first. When there was an old file (existed), its bytes then become <file>.last, the
    one last backup, through a temp file and os.replace (replacing the previous .last); a failure there stops the write
    with the config unchanged. With dated (every CLI write and the move) a <file>.bak-<time> copy is made before that;
    the page's writes pass dated=False. When the config itself then cannot be replaced, the previous .last is put back
    (or removed when there was none), so Reset to last still restores the file from before the last change that
    happened. Takes no lock; callers never call it when nothing changed (that would destroy the one real .last). Returns
    "" or the error text; no temp file stays behind."""
    import uuid
    folder = os.path.dirname(file)
    last = f"{file}.last"
    tag = f"{os.getpid()}-{uuid.uuid4().hex}"
    tmp = os.path.join(folder, f".tracker-config-{tag}.tmp")
    last_tmp = os.path.join(folder, f".tracker-config-last-{tag}.tmp")
    back_tmp = os.path.join(folder, f".tracker-config-lastback-{tag}.tmp")
    old_last, last_was = b"", False   # the previous .last bytes, and whether there was one
    try:
        try:
            os.makedirs(folder, exist_ok=True)
            with open(tmp, "x", encoding="utf-8", newline="\n") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
                f.write("\n")
            if existed:
                shutil.copyfile(file, last_tmp)
                try:
                    with open(last, "rb") as f:
                        old_last, last_was = f.read(), True
                except FileNotFoundError:
                    pass
                if dated:
                    shutil.copyfile(file, f"{file}.bak-{now_local():%Y%m%d-%H%M%S}")
                _replace_retry(last_tmp, last)
        except OSError as e:
            return str(e)
        try:
            _replace_retry(tmp, file)
        except OSError as e:
            if existed:   # the config is unchanged: give .last back the bytes it had
                try:
                    if last_was:
                        with open(back_tmp, "xb") as f:
                            f.write(old_last)
                        _replace_retry(back_tmp, last)
                    else:
                        os.remove(last)
                except OSError:
                    pass
            return str(e)
        return ""
    finally:
        for t in (tmp, last_tmp, back_tmp):
            try:
                os.remove(t)
            except OSError:
                pass


def _shared_config_for_write(file=None):
    """(file, cfg, existed, problem) for a command that changes a config (file, default the shared
    tracker-config.json): a missing or blank file is {}; a file that does not parse as a JSON object (nesting too
    deep included) is a problem (nothing may be written over it)."""
    file = file or shared_path("tracker-config.json")
    existed = os.path.exists(file)
    bad = (f"{file} is not valid JSON (python tracker.py selftest says why). Fix it first, so its other settings "
           "are not lost; nothing written.")
    if not existed:
        return file, {}, False, ""
    try:
        with open(file, encoding="utf-8-sig") as f:
            text = f.read()
        if not text.strip():
            return file, {}, True, ""
        cfg = json.loads(text)
    except (OSError, ValueError, RecursionError):
        return file, None, True, bad
    if not isinstance(cfg, dict):
        return file, None, True, bad
    return file, cfg, True, ""


def _read_machine_safe():
    """read_machine(), with an exception (a file nested too deep, for example) as an unusable file."""
    try:
        return read_machine()
    except Exception as e:
        return None, f"{MACHINE_FILE} cannot be read: {type(e).__name__}"


def _usable_machine():
    """(info, "") from ensure_machine(), waiting a moment for a file another process is still writing; else
    (None, MACHINE_UNUSABLE text)."""
    p = machine_path()
    try:
        info = ensure_machine()
    except Exception:
        info = None
    why = ""
    for _ in range(5):   # another process may have created the file a moment ago and not finished writing it
        if info is not None:
            break
        time.sleep(0.05)
        info, why = _read_machine_safe()
    if info is None:
        return None, _machine_unusable(p, why)
    return info, ""


def _machine_unusable(p, why):
    return (f"Cannot read {p} ({why or 'cannot be created'}). Fix it, or delete it: python tracker.py machine then "
            "creates a new file, which gives this machine a new id.")


def _migrate_core(check=False):
    """The one-time move of "hubs" and "profiles" (CONNECTION_KEYS) from tracker-config.json into tracker-machine.json:
    (moved keys, problem). The caller holds _machine_lock. With check (no lock needed), nothing is written or created:
    ([], the problem the move would stop on before its first write, or ""). A key the machine file holds is never copied
    again and its config copy is never removed (the machine file wins). Nothing to move: nothing at all happens (no
    machine file created, no log line). The machine file is written first, in one write, values copied unchanged and new
    keys after the existing ones; only then, under _config_lock, each source config loses exactly the moved keys whose
    value is still the copied one (a dated write: .bak-<time> and .last). Never writes over a config that does not
    parse. Logs the moved key names and files only. Never raises."""
    moved = []
    try:
        info = _read_machine_safe()[0]
        need = [k for k in CONNECTION_KEYS if not (isinstance(info, dict) and k in info)]
        if not need:
            return [], ""
        sources, of = {}, {}   # norm(file) -> (file, cfg); key -> norm(file)
        for k in need:
            f = _connection_file(k)
            n = norm(f)
            if n not in sources:
                file, cfg, _, bad = _shared_config_for_write(f)
                if bad:
                    return [], bad
                sources[n] = (file, cfg)
            of[k] = n
        if not any(k in sources[of[k]][1] for k in need):
            return [], ""
        p = machine_path()
        if check:
            info, why = _read_machine_safe()
            return [], (_machine_unusable(p, why) if why else "")
        info, why = _usable_machine()
        if info is None:
            return [], why
        copy = [k for k in CONNECTION_KEYS if k in of and k not in info and k in sources[of[k]][1]]
        if not copy:
            return [], ""
        new = dict(info)
        for k in copy:
            new[k] = sources[of[k]][1][k]
        err = _write_machine(new)
        if err:
            return [], f"Cannot write {p}: {err}"
        moved = copy
        with _config_lock:
            for n, (file, _) in sources.items():
                keys = [k for k in moved if of[k] == n]
                if not keys:
                    continue
                _, cfg, existed, bad = _shared_config_for_write(file)
                if bad:
                    return moved, bad
                drop = [k for k in keys if k in cfg and _same_connection(cfg[k], new[k])]
                if not drop:
                    continue
                err = _write_config(file, {k: v for k, v in cfg.items() if k not in drop}, existed)
                if err:
                    return moved, f"Cannot write {file}: {err}"
        for k in moved:
            log(f'connections: moved "{k}" from {sources[of[k]][0]} to {p}')
        return moved, ""
    except Exception as e:
        return moved, f"Cannot move hubs and profiles: {type(e).__name__}"


def migrate_connections():
    """The one-time move (_migrate_core) under _machine_lock: (moved keys, problem). Run by install, the page server
    start and every hubs/profiles writer; never by a hook, selftest or a reader. A problem is logged as
    "connections: not moved: <problem>" (key names and paths only). Never raises."""
    with _machine_lock:
        moved, problem = _migrate_core()
    if problem:
        log(f"connections: not moved: {problem}")
    return moved, problem


def _move_before(key):
    """The one-time move (_migrate_core; the caller holds _machine_lock) before a write of tracker-machine.json that
    needs the connection key ("hubs" for a hub change): (stop, problem). A move problem stops the write only while the
    machine file lacks key, because the config that was not moved (one that does not parse, say) may still hold it;
    otherwise the write goes on, stop is "" and problem is still returned for a caller that prints it. Logs nothing:
    only migrate_connections logs a move problem."""
    problem = _migrate_core()[1]
    if not problem:
        return "", ""
    info = _read_machine_safe()[0]
    return ("" if isinstance(info, dict) and key in info else problem), problem


# The page's Connections block (Settings, Profiles and Hubs): its state, the check of a value, and the save.
CONNECTIONS_ONLY = "Connections holds only hubs and profiles"
_CONNECTION_RULES = {
    "hubs": ('hubs must be a list of {"url": "http://<host>:<port>"} entries with http:// or https:// addresses, '
             'each hub listed once'),
    "profiles": ('profiles must be a list of {"dir": a full folder path, "label": 1 to 24 characters}, each label '
                 'and folder listed once'),
}


def connection_state():
    """{"hubs", "profiles", "from": {"hubs", "profiles"}, "problem"}: the two connection values (None when neither
    file holds one), where each is read from ("machine", "config" or ""), and why the machine file cannot be used
    (read_machine's text, or ""). Built from those values only, so no token, pending join, id, label or time zone
    of the machine file can be in it. One machine read; never writes; never raises."""
    try:
        info, why = _read_machine_safe()
        out = {"hubs": None, "profiles": None, "from": {"hubs": "", "profiles": ""}, "problem": why or ""}
        for key in CONNECTION_KEYS:
            out[key], out["from"][key] = connection(key, info=info)
        return out
    except Exception as e:
        return {"hubs": None, "profiles": None, "from": {"hubs": "", "profiles": ""}, "problem": type(e).__name__}


def connection_problem(key, value):
    """"" when value may be saved as the connection key, else the key's rule text (never the value). hubs: a list of
    {"url": <text hub_url accepts>} (other members such as "note" allowed), each hub once after normalising; a bare
    string entry is refused, since the hub list skips it. profiles: a list whose every entry _profile_problem
    accepts, labels and folders each listed once. [] is allowed for both; a value plain JSON cannot hold (NaN,
    Infinity, nesting too deep) is refused. Another key: CONNECTIONS_ONLY. Never raises."""
    if not isinstance(key, str) or key not in CONNECTION_KEYS:
        return CONNECTIONS_ONLY
    rule = _CONNECTION_RULES[key]
    try:
        json.dumps(value, allow_nan=False)
        if not isinstance(value, list):
            return rule
        if key == "hubs":
            seen = set()
            for e in value:
                u = hub_url(e["url"]) if isinstance(e, dict) and isinstance(e.get("url"), str) else None
                if u is None or u in seen:
                    return rule
                seen.add(u)
            return ""
        labels, dirs = set(), set()
        for p in value:
            if _profile_problem(p, labels, dirs):
                return rule
            labels.add(p["label"].strip().casefold())
            dirs.add(norm(os.path.abspath(os.path.expanduser(p["dir"]))))
        return ""
    except Exception:
        return rule


PAGE_PROFILE_OUTSIDE = ("The page adds only profile folders inside your home folder; nothing saved. To use another "
                        "folder, edit tracker-machine.json.")


def _in_home(folder):
    """True when folder (a "dir" of "profiles") is the current user's home folder or inside it, with "..", symlinks,
    junctions and letter case resolved. A network (UNC) path counts only when the home folder itself is there. A folder
    not written inside the home folder is refused before anything looks at it, so no other share is contacted. Any
    error: False."""
    def inside(p, base):
        p, base = os.path.normcase(p), os.path.normcase(base)
        try:
            return os.path.commonpath([p, base]) == base
        except ValueError:   # another drive
            return False

    try:
        d, home_dir = os.path.expanduser(folder), os.path.expanduser("~")
        if not os.path.isabs(home_dir):
            return False
        d, home_dir, real_home = os.path.abspath(d), os.path.abspath(home_dir), os.path.realpath(home_dir)
        if not (inside(d, home_dir) or inside(d, real_home)):
            return False
        return inside(os.path.realpath(d), real_home)
    except Exception:
        return False


def page_profiles_problem(value):
    """Why the page may not save value as "profiles", or "". Every account on this computer can read the page's token,
    and a profile folder decides what the page lists, resumes and diffs, so from the page an entry is either already
    stored, unchanged, or names a folder inside the home folder. A value set_connection refuses anyway is left to it.
    Hand edits and set_connection itself are not limited."""
    if connection_problem("profiles", value):
        return ""
    stored = connection("profiles")[0]
    stored = stored if isinstance(stored, list) else []
    return "" if all(p in stored or _in_home(p["dir"]) for p in value) else PAGE_PROFILE_OUTSIDE


def set_connection(key, value):
    """Save one connection value ("hubs" or "profiles") into tracker-machine.json: (ok, message). Checks first (nothing
    written on a refusal), then, under _machine_lock, the one-time move (_move_before: its problem refuses only while
    the machine file lacks key); the stored value already equal writes nothing. Only that key changes (a new key goes
    last): "hub_tokens" and "hub_pending" are never touched, so removing a hub keeps its token. A non-empty hubs list on
    a fresh install first creates tracker-config.json as {}. Never prints and never logs a value."""
    if not isinstance(key, str) or key not in CONNECTION_KEYS:
        return False, CONNECTIONS_ONLY + "; nothing saved."
    bad = connection_problem(key, value)
    if bad:
        return False, bad + "; nothing saved."
    p = machine_path()
    with _machine_lock:
        stop = _move_before(key)[0]
        if stop:
            return False, stop
        info, why = _usable_machine()
        if info is None:
            return False, why
        if key in info and _same_connection(info[key], value):
            return True, f"{key} already has that value; nothing changed."
        if key == "hubs" and value:
            err = _create_empty_config()
            if err:
                return False, err
        err = _write_machine(dict(info, **{key: value}))
    if err:
        return False, f"Cannot write {p}: {err}"
    return True, f"{key} saved."


def _hub_show():
    file = shared_path("tracker-config.json")
    info, why = _read_machine_safe()   # one read: the hubs (machine first), the tokens and the problem line
    source = connection("hubs", info=info)[1]
    urls, problems = hubs_config(info=info)
    tokens = _tokens_of(info)
    for u in urls:
        print(f"{u}  token {mask_token(tokens[u])}" if u in tokens else f"{u}  no token")
    if not urls:
        print("No hubs configured. Add one with: python tracker.py hub --add <url> --token <token>")
    for p in problems:
        print(f"skipped: {p}")
    name = "tracker-config.json" if source == "config" else MACHINE_FILE
    for u in tokens:
        if u not in urls:
            print(f"token without a hub in {name}: {u} (remove it with: python tracker.py hub --remove {u})")
    if source != "machine" and _shared_config_for_write()[3]:
        print(f"{file} is not valid JSON (python tracker.py selftest says why): no hubs are read from it.")
    if why:
        print(f"Cannot read {machine_path()} ({why}): hub tokens are not shown and nothing is sent.")
    return 0


def _bad_hub_text(url):
    return f"Not a hub address: {url}. Use http://<host>:<port> or https://<host>, without a user name, a query or #."


def _bad_hub_address(url):
    print(_bad_hub_text(url))
    return 2


_BAD_TOKEN_TEXT = f"The token must be 1 to {HUB_TOKEN_MAX} visible ASCII characters (no spaces)."
_BAD_PENDING_TEXT = "pending must be the code's creation time in UTC seconds"


def _valid_created(n):
    """A pending join's creation time: a non-negative int (a bool is refused)."""
    return isinstance(n, int) and not isinstance(n, bool) and n >= 0


def _pending_of(info):
    """{normalised url: {"created", "expired"}} from a machine file's "hub_pending"; malformed entries skipped, the
    first spelling of a URL wins. A waiting entry whose "join_code" is true (nothing else counts) also gets
    "join_code": True. {} for anything else. Never raises."""
    try:
        raw = info.get("hub_pending") if isinstance(info, dict) else None
        if not isinstance(raw, dict):
            return {}
        out = {}
        for k, v in raw.items():
            u = hub_url(k)
            if u is None or u in out or not isinstance(v, dict):
                continue
            created, expired = v.get("created"), v.get("expired")
            if _valid_created(created) and isinstance(expired, bool):
                out[u] = {"created": created, "expired": expired}
                if v.get("join_code") is True and not expired:
                    out[u]["join_code"] = True
        return out
    except Exception:
        return {}


def pending_joins():
    """{url: {"created": int UTC seconds, "expired": bool}}: the page joins the hub has not accepted yet, from
    tracker-machine.json "hub_pending" (never the token); a waiting join stored as a hub's join code (hub_store) also
    has "join_code": True. {} when the file or the key is missing or unusable. Never creates or writes the file; never
    raises."""
    try:
        return _pending_of(read_machine()[0])
    except Exception:
        return {}


def _hub_store_core(u, token, pending, join_code=False):
    """The body of `hub --add` for a normalised URL and a valid token: (outcome, problem) as hub_store. The caller
    holds _machine_lock and has run the move. Writes only tracker-machine.json, in one write ("hubs", "hub_tokens"
    and "hub_pending" together); a first add on a fresh install first creates tracker-config.json as {} so the page
    server has a config to push with."""
    p = machine_path()
    info, why = _usable_machine()
    if info is None:
        return None, why
    tokens = info["hub_tokens"] if isinstance(info.get("hub_tokens"), dict) else {}
    same = [k for k in tokens if hub_url(k) == u]
    raw_pending = info["hub_pending"] if isinstance(info.get("hub_pending"), dict) else {}
    same_pending = [k for k in raw_pending if hub_url(k) == u]
    hubs = info["hubs"] if isinstance(info.get("hubs"), list) else []
    present = any(_hub_entry_url(e) == u for e in hubs)
    token_set = same == [u] and tokens[u] == token
    want = None if pending is None else {"created": pending, "expired": False}
    if want is not None and join_code:
        want["join_code"] = True
    if want is None:
        pending_ok = not same_pending
    else:
        pending_ok = same_pending == [u] and raw_pending[u] == want
    if present and token_set and pending_ok:
        return "already", ""
    new = dict(info)
    if not token_set:   # one token per machine per hub: older spellings of this URL go
        new["hub_tokens"] = dict({k: v for k, v in tokens.items() if k not in same}, **{u: token})
    if not pending_ok:
        left = {k: v for k, v in raw_pending.items() if k not in same_pending}
        if want is not None:
            left[u] = want
        if left:
            new["hub_pending"] = left
        else:
            new.pop("hub_pending", None)
    if not present:
        hubs = list(hubs)
        for n, e in enumerate(hubs):
            if isinstance(e, str) and hub_url(e) == u:   # the design doc's bare-string shape, converted in place
                hubs[n] = {"url": u}
                break
        else:
            hubs.append({"url": u})
        new["hubs"] = hubs   # a new entry of the file goes after the existing ones
        err = _create_empty_config()
        if err:
            return None, err
    err = _write_machine(new)
    if err:
        return None, f"Cannot write {p}: {err}"
    return "added", ""


def _create_empty_config():
    """A hub add on a fresh install: create the shared tracker-config.json as {} (no backup) when it does not exist,
    so push_config() finds a config and the page server sends. "" or "Cannot write <file>: <error>"."""
    file = shared_path("tracker-config.json")
    if os.path.exists(file):
        return ""
    with _config_lock:
        if os.path.exists(file):
            return ""
        err = _write_config(file, {}, False)
    return f"Cannot write {file}: {err}" if err else ""


def hub_store(url, token, pending=None, join_code=False):
    """What `hub --add` writes, without printing: the URL into "hubs" and the token into "hub_tokens", both in
    tracker-machine.json (after the one-time move of "hubs" and "profiles" there; _move_before: a move problem
    refuses only while the machine file has no "hubs"). Returns ("added" | "already", "")
    or (None, problem); a bad URL, token or pending writes nothing (checked before the move). With pending (the
    creation time of a join code, UTC seconds) a "hub_pending" entry {"created", "expired": False} is set for the
    page's Join hub; without it any "hub_pending" entry of this URL is dropped, so a token from a hub-made join code
    replaces a waiting page join. join_code (only with pending) marks the waiting join as made from a hub's join code
    ("join_code": true); a later store without it drops the mark. Never holds the token in a problem."""
    u = hub_url(url)
    if u is None:
        return None, _bad_hub_text(url)
    if not valid_token(token):
        return None, _BAD_TOKEN_TEXT
    if pending is not None and not _valid_created(pending):
        return None, _BAD_PENDING_TEXT
    with _machine_lock:
        stop = _move_before("hubs")[0]
        if stop:
            return None, stop
        return _hub_store_core(u, token, pending, join_code)


def _hub_add(raw, token):
    u = hub_url(raw)
    if u is None:
        return _bad_hub_address(raw)
    if not valid_token(token):
        print(_BAD_TOKEN_TEXT)
        return 2
    outcome, problem = hub_store(u, token)
    if outcome is None:
        print(problem)
        return 1
    note = _migrate_core(check=True)[1]   # a move problem that did not stop the add (hubs already moved)
    if note:
        print(f"hubs and profiles are not all moved yet: {note}")
    if outcome == "already":
        print(f"Already configured: {u}")
        return 0
    print(f"Added {u} (token {mask_token(token)}). Restart the page server (Settings > Server > Restart server) so it starts "
          "sending.")
    return 0


def _hub_remove_core(u, marker=None):
    """The body of `hub --remove` for a normalised URL: (lines, code, removed), the lines `hub --remove` prints, in
    order. The caller holds _machine_lock and has run the move. One write of tracker-machine.json drops the URL's
    "hubs" entries (bare strings too; "hubs" is touched only when it is a list naming the URL), its token and, with
    marker None, its "hub_pending" entry; a marker dict is set instead (an expired join). Never creates the file."""
    p = machine_path()
    info, why = _read_machine_safe()
    if why:
        return [f"Cannot read {p} ({why}): nothing was removed for {u}."], 1, False
    if info is None:
        return [f"Not configured: {u}"], 0, False
    lines, removed = [], False
    hubs = info.get("hubs")
    kept = None
    if isinstance(hubs, list):
        left_hubs = [e for e in hubs if _hub_entry_url(e, bare=True) != u]
        if len(left_hubs) != len(hubs):
            kept = left_hubs
    tokens = info["hub_tokens"] if isinstance(info.get("hub_tokens"), dict) else None
    rest = {k: v for k, v in tokens.items() if hub_url(k) != u} if tokens is not None else None
    token_gone = rest is not None and len(rest) != len(tokens)
    raw_pending = info["hub_pending"] if isinstance(info.get("hub_pending"), dict) else {}
    same_pending = [k for k in raw_pending if hub_url(k) == u]
    new = dict(info)
    if kept is not None:
        new["hubs"] = kept
    if token_gone:
        new["hub_tokens"] = rest
    if marker is not None or same_pending:
        left = {k: v for k, v in raw_pending.items() if k not in same_pending}
        if marker is not None:
            left[u] = marker
        if left:
            new["hub_pending"] = left
        else:
            new.pop("hub_pending", None)
    if kept is not None or token_gone or marker is not None or same_pending:
        err = _write_machine(new)
        if err:
            return [f"Cannot write {p}: {err}"], 1, False
        if kept is not None:
            lines.append(f"Removed {u} from {p}.")
            removed = True
        if token_gone:
            lines.append(f"Removed the token for {u} from {p}.")
            removed = True
        elif marker is None and same_pending:
            lines.append(f"Removed the pending join for {u} from {p}.")
            removed = True
    if not removed:
        lines.append(f"Not configured: {u}")
    return lines, 0, removed


def hub_unstore(url):
    """What `hub --remove` does, without printing: (removed, problem), after the one-time move (_move_before("hubs")).
    A non-empty problem means the removal did not finish."""
    u = hub_url(url)
    if u is None:
        return False, _bad_hub_text(url)
    with _machine_lock:
        stop = _move_before("hubs")[0]
        if stop:
            return False, stop
        lines, code, removed = _hub_remove_core(u)
    return removed, (lines[-1] if code else "")


def clear_pending(url, created=None, token=None):
    """Drop the pending join of a hub that accepted this machine (keeps the hub and its token): "" or a problem.
    With created and token, only the join made at that time and still holding that token: a newer join stored
    meanwhile (Make a new code) is left alone."""
    u = hub_url(url)
    if u is None:
        return _bad_hub_text(url)
    with _machine_lock:
        p = machine_path()
        info, why = read_machine()
        if why:
            return f"Cannot read {p} ({why})."
        if info is None or not isinstance(info.get("hub_pending"), dict):
            return ""
        raw = info["hub_pending"]
        if created is not None and _pending_of(info).get(u, {}).get("created") != created:
            return ""
        stored = info.get("hub_tokens")
        if token is not None and not (isinstance(stored, dict)
                                      and any(hub_url(k) == u and v == token for k, v in stored.items())):
            return ""
        left = {k: v for k, v in raw.items() if hub_url(k) != u}
        if len(left) == len(raw):
            return ""
        new = dict(info)
        if left:
            new["hub_pending"] = left
        else:
            new.pop("hub_pending", None)
        err = _write_machine(new)
        return f"Cannot write {p}: {err}" if err else ""


def expire_pending(url, created=None, only_unlisted=False):
    """The hub never accepted a waiting join: remove the hub and its token (as `hub --remove`) and keep the marker
    {"created", "expired": True}, so the page can offer Make a new code. Acts only on a waiting join, and with
    created only on the code made at that time. only_unlisted: act only when a readable tracker-config.json is there
    and the hub list (push_config) does not list the hub, judged inside the lock that a join holds while it stores
    the hub (so a join in the middle of storing is never taken for a finished expiry). The one-time move runs after
    the early returns and before that check (_move_before("hubs")). "" or a problem."""
    u = hub_url(url)
    if u is None:
        return _bad_hub_text(url)
    with _machine_lock:
        p = machine_path()
        info, why = _read_machine_safe()
        if why:
            return f"Cannot read {p} ({why})."
        entry = _pending_of(info).get(u)
        if entry is None or entry["expired"] or (created is not None and entry["created"] != created):
            return ""
        stop = _move_before("hubs")[0]
        if stop:
            return stop
        if only_unlisted:
            cfg, listed, _ = push_config()
            if cfg is None or any(h["url"] == u for h in listed):
                return ""
        lines, code, _ = _hub_remove_core(u, {"created": entry["created"], "expired": True})
        return lines[-1] if code else ""


def _hub_remove(raw):
    u = hub_url(raw)
    if u is None:
        return _bad_hub_address(raw)
    with _machine_lock:
        stop, problem = _move_before("hubs")
        lines, code, _ = ([stop], 1, False) if stop else _hub_remove_core(u)
        if problem and not stop:
            lines.insert(0, f"hubs and profiles are not all moved yet: {problem}")
    for line in lines:
        print(line)
    return code


def cmd_hub(args):
    """hub [--add <url> --token <token> | --remove <url>]: list the hubs this machine sends its sessions to (tokens
    masked), add one (URL to "hubs", token to "hub_tokens", both in tracker-machine.json) or remove one. Adding or
    removing first moves "hubs" and "profiles" from tracker-config.json into tracker-machine.json once
    (migrate_connections); the list never moves. Every value is checked before any file is written or created."""
    want = {}
    i = 0
    while i < len(args):
        flag = args[i]
        if flag not in ("--add", "--token", "--remove") or flag in want or i + 1 >= len(args):
            print(HUB_USAGE)
            return 2
        want[flag] = args[i + 1]
        i += 2
    if ("--add" in want and "--remove" in want) or (("--token" in want) != ("--add" in want)):
        print(HUB_USAGE)
        return 2
    if "--add" in want:
        return _hub_add(want["--add"], want["--token"])
    if "--remove" in want:
        return _hub_remove(want["--remove"])
    return _hub_show()


# hub-serve is the hub side: which machines may send their sessions to this one, and the viewer key of /all. It writes
# only tracker-hub.json, and only through tracker_hub's functions; the page server alone writes the store and the
# machine id a token is bound to. Nothing here opens a connection. firewall_products() (for the page's hub setup
# screen) starts one Windows PowerShell for a read-only Security Center query; it also opens no connection.

HUB_SERVE_USAGE = ("usage: python tracker.py hub-serve [--add-machine <label> | --remove-machine <label> | "
                   "--viewer-key [--new]]")
_HUB_SERVE_FLAGS = ("--add-machine", "--remove-machine", "--viewer-key", "--new")


def _stored_label(entries, label):
    """The label as the hub file has it, or None: the same comparison as tracker_hub's."""
    want = label.strip().casefold()
    return next((e["label"] for e in entries if e["label"].strip().casefold() == want), None)


def _hub_firewall_hint(port, windows):
    """The one firewall line `hub-serve --add-machine` prints (D-12): the script on Windows, the port elsewhere."""
    if windows:
        return "Firewall: run .\\install-hub.ps1 in PowerShell as administrator (once)"
    return f"Firewall: make TCP {port} reachable from the other machine (install-hub.ps1 is Windows only)"


_FIREWALL_ON = 0x1000   # the bit of Security Center's productState that says the product is on
_FIREWALL_QUERY = ("[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
                   "Get-CimInstance -Namespace root/SecurityCenter2 -ClassName FirewallProduct -ErrorAction Stop | "
                   "ForEach-Object { \"$($_.productState)`t$($_.displayName)\" }")


def firewall_products():
    """The firewall products Windows Security Center lists (other makers' firewalls, not Windows' own), at most 3,
    from one read-only query in Windows PowerShell (5 s limit, no window): [] when none, None when the query failed.
    Control characters and byte-order marks are removed, each name is cut to 80 characters, duplicates and names
    starting with Windows are dropped, and so are products whose productState does not say they are on (a disabled
    or expired firewall does not guard the port). Never raises."""
    exe = os.path.join(os.environ.get("SystemRoot") or "C:\\Windows", "System32", "WindowsPowerShell", "v1.0",
                       "powershell.exe")
    try:
        r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", _FIREWALL_QUERY], capture_output=True,
                           encoding="utf-8-sig", errors="replace", stdin=subprocess.DEVNULL, timeout=5,
                           creationflags=0x08000000 if os.name == "nt" else 0)
        if r.returncode != 0:
            return None
        names = []
        for line in (r.stdout or "").splitlines():
            state, tab, rest = line.replace("\ufeff", "").partition("\t")
            if tab:   # "<productState>\t<name>": only a product Security Center says is on is in charge
                try:
                    if not int(state.strip()) & _FIREWALL_ON:
                        continue
                except ValueError:
                    continue
                line = rest
            name = _CONTROL.sub("", line.replace("\ufeff", "")).strip()[:80].strip()
            if name and name not in names and not name.casefold().startswith("windows"):
                names.append(name)
        return names[:3]
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    except Exception:
        return None


def firewall_line(port, windows=None):
    """The firewall line of the hub's setup screen: on Windows the product that runs the firewall (then no Windows
    rule is needed) or the install-hub.ps1 line; None elsewhere, where nothing is run."""
    if windows is None:
        windows = os.name == "nt"
    if not windows:
        return None
    names = firewall_products()
    if names:
        return f"{', '.join(names)} runs the firewall here: no Windows rule is needed; run the check above"
    return _hub_firewall_hint(port, True)


def _hub_serve_add(th, label, name, port):
    first = not th.hub_mode()
    token, problem = th.add_machine(label)
    if problem:
        print(problem)
        if not valid_label(label):
            return 2
        if _stored_label(th.machine_list()[0], label) is not None:
            print(f'Remove it first: python tracker.py hub-serve --remove-machine "{label.strip()}"')
        return 1
    print(f'Added machine "{label.strip()}".')
    print("On the other laptop, run this once (the token is shown only now; if it is lost, remove this machine and "
          "add it again):")
    print(f"python tracker.py hub --add http://{name}:{port} --token {token}")
    print(f"The other laptop must reach this machine by the name {name}. Check there with: "
          f"Test-NetConnection {name} -Port {port}")
    print(_hub_firewall_hint(port, os.name == "nt"))
    if first:
        print("Restart the page server (Settings > Server > Restart server) to turn hub mode on.")
    return 0


def _hub_serve_remove(th, label):
    entries, problem = th.machine_list()
    shown = _stored_label(entries, label)
    removed = False
    if not problem:
        removed, problem = th.remove_machine(label)
    if problem:
        print(problem)
        return 1
    if not removed:
        print(f'No machine labelled "{label.strip()}".')
        return 0
    print(f"Removed {shown or label.strip()}.")
    if not th.hub_mode():
        print("Restart the page server (Settings > Server > Restart server) to turn hub mode off.")
    return 0


def _hub_serve_key(th, new, name, port):
    key, _, problem = th.viewer_key(new=new)
    if problem:
        print(problem)
        return 1
    print(f"Viewer key: {key}")
    print(f"Open the merged page on another laptop with: http://{name}:{port}/all?key="
          + urllib.parse.quote(key, safe=""))
    print(f"On this machine http://127.0.0.1:{port}/all needs no key.")
    if new:
        print("The old key and every browser that used it are refused from now on.")
    if not th.hub_mode():
        print("Hub mode is off: add a machine first (python tracker.py hub-serve --add-machine <label>), then Restart "
              "server.")
    return 0


def _hub_serve_list(th):
    entries, problem = th.machine_list()
    data, problem2 = th.read_hub()
    if problem or problem2:
        print(problem or problem2)
        return 1
    if entries:
        print(f"Hub mode: on ({len(entries)} machine{'' if len(entries) == 1 else 's'})")
    elif th.hub_mode():
        print("Hub mode: on (no machine added yet)")
    else:
        print("Hub mode: off (no machine added). Add one with: python tracker.py hub-serve --add-machine <label>")
    for e in entries:
        print(f"{e['label']}  machine {e['machine_id'] or 'not bound yet'}  last contact {e['last_contact'] or 'never'}")
    if not data["viewer_key"]:
        print("Viewer key: none (create it with --viewer-key)")
    elif th.key_ok(data["viewer_key"]):
        print("Viewer key: set (print it with --viewer-key)")
    else:
        print("Viewer key: not usable (make a new one with --viewer-key --new)")
    return 0


def cmd_hub_serve(args):
    """hub-serve: list the machines that may send here (never a token or its hash); --add-machine <label>: let one
    more send, printing its token once; --remove-machine <label>; --viewer-key [--new]: print or replace the key
    other machines need to read /all."""
    labelled = len(args) == 2 and args[0] in ("--add-machine", "--remove-machine") and args[1] not in _HUB_SERVE_FLAGS
    if not labelled and args not in ([], ["--viewer-key"], ["--viewer-key", "--new"], ["--new", "--viewer-key"]):
        print(HUB_SERVE_USAGE)
        return 2
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import socket
    import tracker_hub as th
    import tracker_web
    if not args:
        return _hub_serve_list(th)
    if args[0] == "--remove-machine":
        return _hub_serve_remove(th, args[1])
    name, port = socket.gethostname(), tracker_web.PORT
    if args[0] == "--add-machine":
        return _hub_serve_add(th, args[1], name, port)
    return _hub_serve_key(th, "--new" in args, name, port)


_TZ_NAME = re.compile(r"[A-Za-z_]+(/[A-Za-z0-9_+-]+){1,2}")


def valid_timezone(z):
    """True for "UTC" or an IANA zone name such as Asia/Singapore; checked against the zone list when this Python
    has one (zoneinfo; none on Windows without tzdata, which is never imported)."""
    if z == "UTC":
        return True
    if not isinstance(z, str) or not _TZ_NAME.fullmatch(z):
        return False
    try:
        import zoneinfo
        known = zoneinfo.available_timezones()
    except Exception:   # ImportError on Python 3.8, or unreadable zone data
        known = set()
    return not known or z in known


def system_timezone():
    """This system's IANA zone name, "UTC" when it cannot be found. Windows: always "UTC" (no Windows-to-IANA table
    is shipped; set the zone with `tracker.py machine --timezone <name>`)."""
    if sys.platform == "win32":
        return "UTC"
    try:
        return _posix_timezone() or "UTC"
    except Exception:
        return "UTC"


def _posix_timezone(root="/"):
    """The zone from TZ, <root>/etc/timezone or the <root>/etc/localtime link: the first valid one, else ""."""
    tries = [os.environ.get("TZ", "").lstrip(":")]
    try:
        with open(os.path.join(root, "etc", "timezone"), encoding="utf-8", errors="replace") as f:
            tries.append(f.readline().strip())
    except OSError:
        pass
    link = os.path.realpath(os.path.join(root, "etc", "localtime")).replace("\\", "/")
    if "zoneinfo/" in link:
        tries.append(link.split("zoneinfo/", 1)[1])
    return next((z for z in tries if z and valid_timezone(z)), "")


def now_local():
    return dt.datetime.now().astimezone()


def stamp(t=None):
    return (t or now_local()).isoformat(timespec="seconds")


_TZ_FIX = re.compile(r"([+-]\d{2})(\d{2})$")


def parse_time(s):
    """Parse the timestamps the writers use: 2026-11-29T16:00:13+0800, ...+08:00, ...Z."""
    if not s:
        return None
    s = s.strip().replace("Z", "+00:00")
    s = _TZ_FIX.sub(r"\1:\2", s)
    try:
        t = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    return t if t.tzinfo else t.astimezone()


_timing = threading.local()   # .into: {step: seconds} of the list being built in this thread


@contextlib.contextmanager
def timing(into):
    """Add the seconds of each timed() step of this thread to into."""
    before = getattr(_timing, "into", None), getattr(_timing, "busy", False)
    _timing.into, _timing.busy = into, False
    try:
        yield
    finally:
        _timing.into, _timing.busy = before


_in_wsl = {}   # thread id -> when the "wsl" step it is in began (also one inside another step)


def wsl_seconds(ident):
    """How long the thread ident has been in the WSL step it is in now; 0 when it is in none."""
    since = _in_wsl.get(ident)
    return 0 if since is None else time.monotonic() - since


@contextlib.contextmanager
def timed(step):
    """Count what is inside as step, when somebody is timing; a step inside a step counts as the outer one."""
    me = threading.get_ident()
    wsl = step == "wsl" and me not in _in_wsl
    if wsl:
        _in_wsl[me] = time.monotonic()
    into = getattr(_timing, "into", None)
    counted = into is not None and not _timing.busy
    if counted:
        _timing.busy, start = True, time.monotonic()
    try:
        yield
    finally:
        if counted:
            into[step] = into.get(step, 0) + time.monotonic() - start
            _timing.busy = False
        if wsl:
            _in_wsl.pop(me, None)


def log(msg):
    try:
        append_line(path("tracker.log"), (stamp() + " " + msg + "\n").encode("utf-8"))
    except OSError:
        pass


def append_line(file, data):
    """One atomic append. Python's O_APPEND on Windows is emulated by the C runtime (seek to the
    end, then write) and lost 13 of 200 lines with 40 writers in phase 0. A handle opened with only
    FILE_APPEND_DATA makes Windows itself append atomically."""
    os.makedirs(os.path.dirname(file), exist_ok=True)
    if os.name != "nt":
        fd = os.open(file, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
        return
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.WriteFile.argtypes = [wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD,
                              ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k32.CreateFileW(file, 0x4, 0x7, None, 4, 0x80, None)  # FILE_APPEND_DATA, share all, OPEN_ALWAYS
    if h is None or h == wintypes.HANDLE(-1).value:
        raise OSError(ctypes.get_last_error(), "CreateFileW failed", file)
    try:
        n = wintypes.DWORD(0)
        if not k32.WriteFile(h, data, len(data), ctypes.byref(n), None):
            raise OSError(ctypes.get_last_error(), "WriteFile failed", file)
    finally:
        k32.CloseHandle(h)


def append_json(file, obj):
    append_line(file, (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))


def read_jsonl(file):
    rows, bad = [], 0
    try:
        with open(file, "rb") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    v = json.loads(line)
                except (ValueError, RecursionError):
                    v = None
                if isinstance(v, dict):   # every reader asks a line for its keys
                    rows.append(v)
                else:
                    bad += 1
    except OSError:
        pass
    return rows, bad


# ---------------------------------------------------------------- settings (tracker-config.json)

def read_config(file=None):
    """The user's settings, {} when the file is missing or unreadable (the page and selftest report why)."""
    try:
        with open(file or shared_path("tracker-config.json"), encoding="utf-8-sig") as f:
            cfg = json.load(f)
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


_HOME_RE = "(?:[a-z]:/users/[^/]+|/home/[^/]+)"


def folder_re(pattern):
    """A folder setting as a regex for a lower-case, forward-slash path: the folder itself or anything below
    it; "~" or "~/..." is any user's home (Windows or WSL); "*" is any text within one folder name; a name
    without "/" (like "node_modules" or "eval-*") is a folder of that name anywhere."""
    s = pattern.strip().replace("\\", "/").rstrip("/").lower()
    home = s == "~" or s.startswith("~/")
    body = re.escape(s[1:] if home else s).replace("\\*", "[^/]*")
    start = _HOME_RE if home else ("" if "/" in s else "(?:.*/)?")
    return re.compile("^" + start + body + "(/|$)")


NOTIFY_AFTER = 5         # "notify_after" default: seconds a session must need you before the page server notifies
NOTIFY_AFTER_MAX = 3600


def notify_after_ok(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= NOTIFY_AFTER_MAX


def ignore_patterns(cfg=None):
    raw = (read_config() if cfg is None else cfg).get("ignore")
    return [folder_re(p) for p in raw if isinstance(p, str) and p.strip()] if isinstance(raw, list) else []


def ignored(cwd, pats):
    p = str(cwd or "").replace("\\", "/").rstrip("/").lower()
    return bool(p) and any(r.match(p) for r in pats)


# ---------------------------------------------------------------- settings from the page (Settings screen)
# The model behind the page's config routes: config_state (what the screen shows), set_config_key (one key saved or
# removed), set_notify_mute (the mute toggles) and reset_config (Reset to last, Reset to default). Every answer is
# (ok, message) with a fixed text that never quotes a value. Page writes hold _config_lock and write with
# _write_config(..., dated=False): the one .last backup is kept, no .bak-<time> copy is made. "hubs" and "profiles"
# are kept in tracker-machine.json (Settings, Profiles and Hubs), never saved here.

CONFIG_KEYS = ("notify", "notify_after", "notify_kinds", "notify_mute", "areas", "exclude_areas", "ignore",
               "ask_patterns", "ask_paragraphs", "diff")   # display order; never "hubs" or "profiles"
CONFIG_DEFAULT_FILE = "tracker-config.default.json"   # beside tracker.py: what Reset to default writes
CONFIG_RULES = {
    "notify": "notify must be true or false",
    "notify_after": "notify_after must be a number from 0 to 3600",
    "notify_kinds": 'notify_kinds must be an object with only "prompt" and "question", each true or false',
    "notify_mute": ('notify_mute must be an object with only "areas" (a list of {"env": "windows" or "wsl", '
                    '"name": text}) and "sessions" (a list of at most 500 session ids)'),
    "areas": 'areas must be a list of {"name": text, "env": "windows" or "wsl", "folders": a list of folder texts}',
    "exclude_areas": "exclude_areas must be a list of names of areas in areas",
    "ignore": "ignore must be a list of texts",
    "ask_patterns": 'ask_patterns must be a list of regular expressions that compile, or "default"',
    "ask_paragraphs": "ask_paragraphs must be a whole number from 1 to 5",
    "diff": 'diff must be an object whose "command" is a text with only letters, digits, spaces and _ . : / -',
}
AREAS_EXCLUDE = ("areas would no longer hold every area exclude_areas names, so sending to hubs would stop; change "
                 "exclude_areas first")
CONFIG_PROBLEM = ("tracker-config.json {}. Saves are refused until it is fixed; Reset to last or Reset to default "
                  "replaces it.")
CONFIG_PROBLEM_HELD = ("tracker-config.json {}. Saves and both Resets are refused until it is fixed by hand, since it "
                       "may still hold hubs or profiles that tracker-machine.json does not have.")
CONFIG_PROBLEM_EXCLUDE = ("tracker-config.json {}. Saves are refused until it is fixed; Reset to last replaces it. "
                          "Reset to default is refused, since the file may name exclude_areas or ignore.")
CONFIG_BROKEN = ("tracker-config.json is not valid, so nothing was saved. Fix the file, or use Reset to last or Reset "
                 "to default.")
DIFF_BY_HAND = ("diff is a command this computer runs, so it cannot be changed from the page: edit "
                "tracker-config.json; nothing saved.")
_MISSING = object()   # set_config_key's "no value given"
MUTE_SESSIONS_MAX = 500   # notify_mute "sessions" holds at most this many ids


def _kept_in_machine(key):
    """The answer for a config save of "hubs" or "profiles" (D-40)."""
    return f"{key} is kept in {MACHINE_FILE}; change it under Connections; nothing saved."


def _no_constant(name):
    raise ValueError(f"{name} is not plain JSON")


def _parse_config_text(text):
    """(object, "") or (None, why) for a config file's text: blank is {}; NaN, Infinity and nesting too deep do not
    parse; anything but an object is refused."""
    if not text.strip():
        return {}, ""
    try:
        cfg = json.loads(text, parse_constant=_no_constant)
    except json.JSONDecodeError as e:
        return None, f"does not parse (line {e.lineno}, column {e.colno})"
    except (ValueError, RecursionError):
        return None, "does not parse"
    if not isinstance(cfg, dict):
        return None, "is not a JSON object"
    return cfg, ""


def _config_for_page():
    """(file, cfg, existed, why) of the shared tracker-config.json for the page: a missing file is {} (not existed),
    a blank one {}; a file that cannot be read or does not parse as a plain JSON object gives cfg None and why. The
    file the Settings screen calls broken is exactly the file the page's saves refuse. Takes no lock."""
    file = shared_path("tracker-config.json")
    try:
        with open(file, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return file, {}, False, ""
    except OSError:
        return file, None, True, "cannot be read"
    try:
        text = raw.decode("utf-8-sig")
    except ValueError:
        return file, None, True, "does not parse"
    cfg, why = _parse_config_text(text)
    return file, cfg, True, why


def config_defaults():
    """(defaults, "") from tracker-config.default.json beside tracker.py, read now; ({}, problem) when it is
    missing, does not parse, is not an object or holds a value its key does not allow ("hubs" and "profiles"
    included). Never raises; takes no lock."""
    file = os.path.join(_repo(), CONFIG_DEFAULT_FILE)
    name = "tracker-config.default.json"   # the problems name the file, never the path (tests patch the path)
    try:
        with open(file, "rb") as f:
            raw = f.read()
    except OSError:
        return {}, f"{name} is missing beside tracker.py"
    try:
        text = raw.decode("utf-8-sig")
        obj = json.loads(text, parse_constant=_no_constant)
    except (ValueError, RecursionError):
        return {}, f"{name} does not parse"
    if not isinstance(obj, dict):
        return {}, f"{name} is not a JSON object"
    try:
        if any(validate_config_key(k, v, obj) for k, v in obj.items()):
            return {}, f"{name} holds a value its key does not allow"
    except Exception:
        return {}, f"{name} holds a value its key does not allow"
    return obj, ""


def _config_rule(key, value, cfg):
    """The CONFIG_RULES text when value is refused for key, else "" (also for a key without a rule). Never the text
    of the check it calls, which may quote the value. May raise ImportError (a single-file copy of tracker.py);
    never anything else."""
    rule = CONFIG_RULES.get(key) if isinstance(key, str) else None
    if rule is None:
        return ""
    cfg = cfg if isinstance(cfg, dict) else {}
    try:
        return "" if _rule_ok(key, value, cfg) else rule
    except ImportError:
        raise
    except Exception:
        return rule


def _text_list(v, blank_ok=True):
    return isinstance(v, list) and all(isinstance(x, str) and (blank_ok or x.strip()) for x in v)


def _rule_ok(key, v, cfg):
    """True when v passes key's rule (a key of CONFIG_RULES). exclude_areas and diff import tracker_snapshot and
    tracker_web here, never at module level (tracker_snapshot imports tracker)."""
    if key == "notify":
        return isinstance(v, bool)
    if key == "notify_after":
        return notify_after_ok(v)
    if key == "notify_kinds":
        return (isinstance(v, dict) and set(v) <= {"prompt", "question"}
                and all(isinstance(x, bool) for x in v.values()))
    if key == "notify_mute":
        if not isinstance(v, dict) or not set(v) <= {"areas", "sessions"}:
            return False
        areas, sessions = v.get("areas", []), v.get("sessions", [])
        return (isinstance(areas, list)
                and all(isinstance(a, dict) and set(a) == {"env", "name"} and a["env"] in ("windows", "wsl")
                        and isinstance(a["name"], str) for a in areas)
                and _text_list(sessions, blank_ok=False) and len(sessions) <= MUTE_SESSIONS_MAX)
    if key == "areas":
        return isinstance(v, list) and all(
            isinstance(a, dict) and isinstance(a.get("name"), str) and a["name"].strip()
            and a.get("env") in ("windows", "wsl") and _text_list(a.get("folders"), blank_ok=False)
            and len(a["folders"]) > 0 for a in v)
    if key == "exclude_areas":
        import tracker_snapshot   # first: a single-file copy then names tracker_snapshot.py
        import tracker_web
        return not tracker_snapshot.exclude_set(v, tracker_web.areas({"areas": cfg.get("areas")}))[1]
    if key == "ignore":
        return _text_list(v)
    if key == "ask_patterns":
        return isinstance(v, list) and not ask_patterns({"ask_patterns": v})[1]
    if key == "ask_paragraphs":
        return ask_paragraphs_ok(v)
    if key == "diff":
        import tracker_web
        cmd = v.get("command", "") if isinstance(v, dict) else None
        return isinstance(cmd, str) and (not cmd.strip() or bool(tracker_web.SAFE_CMD.fullmatch(cmd)))
    return True


def _areas_exclude_problem(areas, cfg):
    """True when areas would no longer hold every area the stored exclude_areas names (the push would stop).
    May raise ImportError."""
    ex = cfg.get("exclude_areas")
    if ex is None or ex == []:
        return False
    import tracker_snapshot
    import tracker_web
    return bool(tracker_snapshot.exclude_set(ex, tracker_web.areas({"areas": areas}))[1])


def validate_config_key(key, value, cfg):
    """"" when value may be saved as key, else "<rule>; nothing saved." (never the value). cfg is the current
    config (exclude_areas is checked against its areas, and a save of areas against its exclude_areas). "hubs" and
    "profiles" are answered with the pointer to Connections (D-40). An unknown key accepts any plain JSON value; NaN
    and Infinity are refused for every key."""
    if key in CONNECTION_KEYS:
        return _kept_in_machine(key)
    cfg = cfg if isinstance(cfg, dict) else {}
    try:
        rule = _config_rule(key, value, cfg)
        if rule:
            return rule + "; nothing saved."
        if key == "areas" and _areas_exclude_problem(value, cfg):
            return AREAS_EXCLUDE + "; nothing saved."
    except ImportError:
        return f"{key} cannot be checked by this copy of tracker.py; nothing saved."
    try:
        json.dumps(value, allow_nan=False)
    except (ValueError, RecursionError):
        return f"{key} must be plain JSON, without NaN or Infinity; nothing saved."
    except Exception:
        return f"{key} must be plain JSON, without NaN or Infinity; nothing saved."
    return ""


def config_state():
    """{"config", "problem", "has_last", "defaults", "keys"} for the Settings screen: the shared config (None when
    it is broken, with the problem), whether tracker-config.json.last exists, the defaults file's object and the
    keys to show (CONFIG_KEYS, then the file's other keys in file order; never "hubs" or "profiles"). One read;
    takes no lock and never writes. Only for a broken file are its bytes read once more and tracker-machine.json
    read, so the problem says which Resets will run (_broken_stops: the same rule reset_config applies)."""
    file, cfg, _, why = _config_for_page()
    keys = list(CONFIG_KEYS)
    problem = ""
    if cfg is not None:
        keys += [k for k in cfg if k not in CONFIG_KEYS and k not in CONNECTION_KEYS]
    else:
        held, excl = _broken_stops(_file_bytes(file)[0] or b"")
        problem = (CONFIG_PROBLEM_HELD if held else CONFIG_PROBLEM_EXCLUDE if excl else CONFIG_PROBLEM).format(why)
    return {"config": cfg, "problem": problem,
            "has_last": os.path.isfile(file + ".last"), "defaults": config_defaults()[0], "keys": keys}


def set_config_key(key, value=_MISSING, remove=False):
    """Save (value) or remove (remove=True) one key of the shared tracker-config.json from the page: (ok, message).
    Every other key keeps its value and place; a new key goes last. A refused value, "hubs" or "profiles", a broken
    file, the stored value again or the removal of an absent key write nothing. Read-modify-write under
    _config_lock; never runs the one-time move. Messages name the key, never the value."""
    if not isinstance(key, str) or not key.strip():
        return False, "The setting name must be a non-empty text; nothing saved."
    if (value is not _MISSING) == bool(remove):
        return False, "Give a value or remove, not both; nothing saved."
    if key in CONNECTION_KEYS:
        return False, _kept_in_machine(key)
    if key == "diff":   # the page runs this command: another local account that reads the page's token must not set it
        return False, DIFF_BY_HAND
    with _config_lock:
        file, cfg, existed, _ = _config_for_page()
        if cfg is None:
            return False, CONFIG_BROKEN
        if remove:
            if key not in cfg:
                return True, f"{key} is not set; nothing changed."
            if key == "areas":   # no areas at all breaks the push just like a bad save
                try:
                    if _areas_exclude_problem([], cfg):
                        return False, AREAS_EXCLUDE + "; nothing saved."
                except ImportError:
                    return False, f"{key} cannot be checked by this copy of tracker.py; nothing saved."
            new = {k: v for k, v in cfg.items() if k != key}
            done = f"{key} removed; its default applies."
        else:
            bad = validate_config_key(key, value, cfg)
            if bad:
                return False, bad
            if key in cfg and _same_connection(cfg[key], value):
                return True, f"{key} already has that value; nothing changed."
            new = dict(cfg)
            new[key] = value
            done = f"{key} saved."
        err = _write_config(file, new, existed, dated=False)
    if err:
        return False, f"Cannot write {file}: {err}"
    return True, done


# Which notifications the page server sends (05.1-06 applies notify_wanted after notify_due). Missing or malformed
# settings read as "every kind on, nothing muted", so a config from before these keys notifies as before.

def notify_kinds(cfg):
    """{"prompt": bool, "question": bool} from "notify_kinds": a member that is not a boolean reads True."""
    raw = cfg.get("notify_kinds") if isinstance(cfg, dict) else None
    raw = raw if isinstance(raw, dict) else {}
    return {k: raw[k] if isinstance(raw.get(k), bool) else True for k in ("prompt", "question")}


def notify_mute(cfg):
    """{"areas": [{"env", "name"}], "sessions": [id]} from "notify_mute", in stored order; malformed items are
    dropped (an area item needs env "windows" or "wsl" and a text name; a session a non-empty text)."""
    raw = cfg.get("notify_mute") if isinstance(cfg, dict) else None
    raw = raw if isinstance(raw, dict) else {}
    areas = raw.get("areas") if isinstance(raw.get("areas"), list) else []
    sessions = raw.get("sessions") if isinstance(raw.get("sessions"), list) else []
    return {"areas": [{"env": a["env"], "name": a["name"]} for a in areas
                      if isinstance(a, dict) and a.get("env") in ("windows", "wsl") and isinstance(a.get("name"), str)],
            "sessions": [s for s in sessions if isinstance(s, str) and s]}


def notify_wanted(entry, live_id, cfg, areas, alias, prev):
    """False when the notification of one needs_you() entry is switched off: its kind ("question" when it has an
    "episode", else "prompt") is off in notify_kinds; its project (the area of areas, tracker_web.areas(cfg), its
    cwd falls in, "" for Others, env from "host") is muted; or the session is muted: live_id, the row it shows on
    (alias, tracker._alias) or an id that row continued after /clear (prev, tracker._prev) is in notify_mute.
    Pure: reads no file, clock, os.name or module state, and changes none of its arguments."""
    import tracker_snapshot
    kind = "question" if entry.get("episode") is not None else "prompt"
    if not notify_kinds(cfg)[kind]:
        return False
    mute = notify_mute(cfg)
    env = "wsl" if entry.get("host") == "wsl" else "windows"
    key = tracker_snapshot.area_key(tracker_snapshot.area_of(entry, areas if isinstance(areas, list) else []) or "")
    if any(a["env"] == env and tracker_snapshot.area_key(a["name"]) == key for a in mute["areas"]):
        return False
    try:
        row = alias.get(live_id, live_id) if isinstance(alias, dict) else live_id
        earlier = prev.get(row) if isinstance(prev, dict) else None
    except TypeError:   # an id that cannot be a dict key
        row, earlier = live_id, None
    ids = [live_id, row] + [i for i in (earlier if isinstance(earlier, (list, tuple)) else ()) if isinstance(i, str)]
    return not any(i in mute["sessions"] for i in ids)


MUTE_BAD = "Name one session or one project, and muted true or false; nothing saved."
MUTE_STORED_BAD = ("notify_mute in tracker-config.json is not valid, so nothing was saved. Fix it on the Settings "
                   "screen, or use a Reset.")
MUTE_FULL = f"notify_mute can hold at most {MUTE_SESSIONS_MAX} sessions; unmute one first; nothing saved."


def set_notify_mute(session=None, area=None, muted=True, prev=()):
    """Mute (muted=True) or unmute one session (its row id) or one project ({"env": "windows" or "wsl", "name":
    area name, "" for that env's Others}) in "notify_mute": (ok, message). prev: the ids the row continued after
    /clear (tracker._prev, only with session): a mute is a no-op when the row id or one of them is already muted;
    an unmute removes the row id and every one of them. Project names compare as tracker_snapshot.area_key. A mute
    appends; an unmute keeps the rest in order; every other key keeps its value and place. Nothing is written when
    nothing changes, the file is broken or its notify_mute fails its rule. Under _config_lock, dated=False; never
    runs the one-time move. Messages never hold the id or the name."""
    if ((session is None) == (area is None) or not isinstance(muted, bool) or not isinstance(prev, (list, tuple))
            or not all(isinstance(i, str) and i for i in prev)):
        return False, MUTE_BAD
    if session is not None and not (isinstance(session, str) and session):
        return False, MUTE_BAD
    if area is not None and (prev or not isinstance(area, dict) or area.get("env") not in ("windows", "wsl")
                             or not isinstance(area.get("name"), str)):
        return False, MUTE_BAD
    try:
        import tracker_snapshot
        area_key = tracker_snapshot.area_key
    except ImportError:
        return False, "notify_mute cannot be checked by this copy of tracker.py; nothing saved."
    with _config_lock:
        file, cfg, existed, _ = _config_for_page()
        if cfg is None:
            return False, CONFIG_BROKEN
        stored = cfg.get("notify_mute", {})
        if "notify_mute" in cfg and _config_rule("notify_mute", stored, cfg):
            return False, MUTE_STORED_BAD
        areas, sessions = list(stored.get("areas", [])), list(stored.get("sessions", []))
        if session is not None:
            ids = [session] + list(prev)
            hit = [s for s in sessions if s in ids]
            what = "Session"
        else:
            env, name = area["env"], area["name"]
            hit = [a for a in areas if a["env"] == env and area_key(a["name"]) == area_key(name)]
            what = "Project"
        if muted:
            if hit:
                return True, f"{what} already muted; nothing changed."
            if session is not None:
                if len(sessions) >= MUTE_SESSIONS_MAX:
                    return False, MUTE_FULL
                sessions.append(session)
            else:
                areas.append({"env": env, "name": name})
        else:
            if not hit:
                return True, f"{what} not muted; nothing changed."
            if session is not None:
                sessions = [s for s in sessions if s not in ids]
            else:
                areas = [a for a in areas if a not in hit]
        new = dict(cfg)
        new["notify_mute"] = {"areas": areas, "sessions": sessions}
        err = _write_config(file, new, existed, dated=False)
    if err:
        return False, f"Cannot write {file}: {err}"
    if what == "Session":
        return True, "Session muted: no notifications for it." if muted else "Session unmuted."
    return True, "Project muted: no notifications for its sessions." if muted else "Project unmuted."


RESET_BAD_TO = 'Reset needs "last" or "default"; nothing changed.'
RESET_NO_LAST = "There is no last backup (tracker-config.json.last) yet; nothing changed."
RESET_LAST_DONE = "Restored the last settings. Reset to last again undoes this."
RESET_DEFAULT_DONE = "Replaced the settings with the defaults. Reset to last undoes this."
RESET_DEFAULT_KEPT = ("Replaced the settings with the defaults, but kept areas, exclude_areas and ignore, so the "
                      "projects and folders they exclude are still not sent to a hub. Reset to last undoes this.")
# kept by Reset to default while exclude_areas or ignore is in use: both keep rows off the hub (privacy)
RESET_KEEPS = ("areas", "exclude_areas", "ignore")
RESET_SAME = "The settings already are the defaults; nothing changed."
RESET_LAST_SAME = ("The last settings differ only in what a Reset keeps (areas, exclude_areas, ignore, diff); nothing "
                   "changed.")
RESET_STOPPED = "Reset to default stopped, so the hub link and the work profiles are not lost: "
RESET_LAST_STOPPED = "Reset to last stopped, so the hub link and the work profiles are not lost: "
RESET_STILL = "tracker-config.json still holds them and tracker-machine.json does not."
RESET_HELD = ("tracker-config.json does not parse and may still hold them, and tracker-machine.json does not. Fix it "
              "by hand first (python tracker.py selftest says where). Nothing changed.")
RESET_EXCLUDE_STOPPED = ("Reset to default stopped, so the projects in exclude_areas and the folders in ignore are "
                         "not sent to a hub: tracker-config.json does not parse and may name exclude_areas or "
                         "ignore. Fix it by hand (python tracker.py selftest says where), or use Reset to last. "
                         "Nothing changed.")


def _file_bytes(file):
    """(bytes, "") of a file, (None, "") when it does not exist, (None, error) when it cannot be read."""
    try:
        with open(file, "rb") as f:
            return f.read(), ""
    except FileNotFoundError:
        return None, ""
    except OSError as e:
        return None, str(e) or type(e).__name__


def _reset_write(file, new_bytes, last, last_bytes):
    """A reset's write: new_bytes become the config and last_bytes (the old config's bytes, or None when there was
    no config: then .last stays as it is) become .last. Both temp files are written first; the config is replaced,
    then .last; when .last fails the old config is put back, so the reset fails as a whole. (ok, error text or "");
    no temp file stays behind."""
    import uuid
    folder = os.path.dirname(file)
    tag = f"{os.getpid()}-{uuid.uuid4().hex}"
    tmp = os.path.join(folder, f".tracker-config-{tag}.tmp")
    last_tmp = os.path.join(folder, f".tracker-config-last-{tag}.tmp")
    back_tmp = os.path.join(folder, f".tracker-config-back-{tag}.tmp")

    def put(p, data):
        with open(p, "xb") as f:
            f.write(data)
    try:
        try:
            os.makedirs(folder, exist_ok=True)
            put(tmp, new_bytes)
            if last_bytes is not None:
                put(last_tmp, last_bytes)
            _replace_retry(tmp, file)
        except OSError as e:
            return False, f"Cannot write {file}: {e}; nothing changed."
        if last_bytes is None:
            return True, ""
        try:
            _replace_retry(last_tmp, last)
        except OSError as e:
            try:
                put(back_tmp, last_bytes)   # the old config's bytes
                _replace_retry(back_tmp, file)
            except OSError:
                return False, ("tracker-config.json was reset, but the old settings could not be kept in "
                               f"tracker-config.json.last: {e}")
            return False, f"Cannot write {last}: {e}; nothing changed."
        return True, ""
    finally:
        for t in (tmp, last_tmp, back_tmp):
            try:
                os.remove(t)
            except OSError:
                pass


def _old_config(old):
    """(cfg, broken) of a config's bytes (None: no file): cfg the parsed object or None; broken True only for bytes
    that are there, not blank, and do not parse as a JSON object."""
    if old is None:
        return None, False
    try:
        cfg = _parse_config_text(old.decode("utf-8-sig"))[0]
    except ValueError:
        cfg = None
    return cfg, not isinstance(cfg, dict)


def _unmoved(names):
    """The connection keys among names that tracker-machine.json does not hold (an unreadable machine file holds
    none), so the config may hold their only copy."""
    info = _read_machine_safe()[0]
    return [k for k in CONNECTION_KEYS if k in names and not (isinstance(info, dict) and k in info)]


def _broken_stops(raw):
    """What a config text that does not parse stops: (held, excl). held: the connection keys the text names (the
    quoted key name anywhere in the text, JSON \\uXXXX escapes read as their character) that tracker-machine.json
    does not hold: both Resets stop. excl: the text names "exclude_areas" or "ignore", so the defaults could send
    excluded rows to a hub: Reset to default stops. Bytes with a NUL or that are not UTF-8 (a UTF-16 file from
    Windows PowerShell 5.1) cannot be searched, so they count as naming every key. Never raises."""
    try:
        try:
            text = None if b"\x00" in raw else raw.decode("utf-8-sig")
        except ValueError:
            text = None
        if text is None:
            return _unmoved(CONNECTION_KEYS), True
        text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)
        return (_unmoved([k for k in CONNECTION_KEYS if f'"{k}"' in text]),
                '"exclude_areas"' in text or '"ignore"' in text)
    except Exception:
        return list(CONNECTION_KEYS), True


def _one_ending(why):
    """A move problem followed by " Nothing changed.": its own "; nothing written." ending dropped, so the answer
    has one ending."""
    w = why.rstrip()
    if w.endswith("; nothing written."):
        w = w[:-len("; nothing written.")] + "."
    return w + " Nothing changed."


def _keep_broken(file, old):
    """A reset is about to replace a config that does not parse: keep its bytes as <file>.bak-<time> too, since the
    next change replaces the one .last. (name of the copy, "") or ("", the refusal text)."""
    name = f"{os.path.basename(file)}.bak-{now_local():%Y%m%d-%H%M%S}"
    try:
        with open(os.path.join(os.path.dirname(file), name), "wb") as f:
            f.write(old)
    except OSError as e:
        return "", f"Cannot keep a copy of {file} that does not parse: {e}; nothing changed."
    return name, ""


def _kept_as(err, bak):
    """A reset write's error after the broken file was kept as bak: the answer names the copy instead of saying that
    nothing changed."""
    if not bak:
        return err
    if err.endswith("; nothing changed."):
        return err[:-len("; nothing changed.")] + f"; the old file was kept as {bak}."
    return err + f" The old file was kept as {bak}."


def _config_bytes(cfg):
    """cfg as the bytes of tracker-config.json (a lone surrogate, from a hand edit, is written as its escape)."""
    try:
        return (json.dumps(cfg, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    except UnicodeEncodeError:
        return (json.dumps(cfg, indent=2) + "\n").encode("ascii")


def _keeping_now(prev, cfg):
    """prev (the last settings) with what keeps sessions local, and the diff command, as cfg has them now: absent
    stays absent. "areas" too while "exclude_areas" is in use, since its folders and order decide what is excluded."""
    keys = ("exclude_areas", "ignore", "diff") + (("areas",) if cfg.get("exclude_areas") else ())
    out = {k: v for k, v in prev.items() if k not in keys or k in cfg}
    out.update({k: cfg[k] for k in keys if k in cfg})
    return out


def reset_config(to):
    """The page's resets: (ok, message). "last" swaps tracker-config.json and tracker-config.json.last byte for byte
    (a second press undoes the first; with no config the .last bytes become it and .last stays), except that
    "exclude_areas", "ignore" and "diff" (and "areas" while "exclude_areas" is in use) stay as they are now
    (_keeping_now; nothing else to restore: nothing written). "default" first
    runs the one-time move (migrate_connections, no lock held), then replaces the config with
    tracker-config.default.json's settings, keeping the old bytes as .last. Both are refused, with nothing written,
    while the config still holds "hubs" or "profiles" that tracker-machine.json lacks (_unmoved), so the hub link
    and the work profiles are never lost (for "last" the swap would leave their only copy in .last, which the next
    change replaces). "default" keeps "diff", and while "exclude_areas" or "ignore" is in use, "areas",
    "exclude_areas" and "ignore" are kept unchanged (RESET_KEEPS), so a reset never starts sending the excluded rows to a hub. Both are
    refused, with
    nothing written, while the move has a problem (for "last" only checked, never run: a move would replace .last),
    except for a config that does not parse: that one is reset, its bytes kept in .last and in a .bak-<time> copy,
    unless its text names "hubs" or "profiles" that tracker-machine.json lacks (both refused) or "exclude_areas" or
    "ignore" (Reset to default refused); text that is not UTF-8 counts as naming every key (_broken_stops). Equal
    to the defaults: nothing written. Besides the move, never writes tracker-machine.json."""
    if not isinstance(to, str) or to not in ("last", "default"):
        return False, RESET_BAD_TO
    if to == "default":
        defaults, problem = config_defaults()
        if problem:
            return False, problem + "; nothing changed."
        why = migrate_connections()[1]   # takes and releases _machine_lock; never called under _config_lock
    else:
        why = _migrate_core(check=True)[1]   # reads only, so no lock (a page writer never waits for _machine_lock)
    stopped = RESET_STOPPED if to == "default" else RESET_LAST_STOPPED
    with _config_lock:
        file = shared_path("tracker-config.json")
        last = file + ".last"
        old, err = _file_bytes(file)
        if err:
            return False, f"Cannot read {file}: {err}; nothing changed."
        cfg, broken = _old_config(old)
        if broken:   # the move cannot read it either: judged by what the text may hold (_broken_stops)
            held, excl = _broken_stops(old)
            if held:
                return False, stopped + RESET_HELD
            if excl and to == "default":
                return False, RESET_EXCLUDE_STOPPED
        elif why:
            return False, stopped + _one_ending(why)
        elif isinstance(cfg, dict) and _unmoved(cfg):   # for "last" too: the swap would leave the only copy in .last
            return False, stopped + RESET_STILL + " Nothing changed."
        if to == "last":
            saved, err = _file_bytes(last)
            if err:
                return False, f"Cannot read {last}: {err}; nothing changed."
            if saved is None:
                return False, RESET_NO_LAST
            bak, err = _keep_broken(file, old) if broken else ("", "")
            if err:
                return False, err
            new = saved
            prev = _old_config(saved)[0]
            if isinstance(cfg, dict) and prev is not None:
                merged = _keeping_now(prev, cfg)
                if not _same_connection(merged, prev):
                    if _same_connection(merged, cfg):
                        return True, RESET_LAST_SAME
                    new = _config_bytes(merged)
            ok, err = _reset_write(file, new, last, old)
            return (True, RESET_LAST_DONE) if ok else (False, _kept_as(err, bak))
        target, excluding = defaults, False
        if isinstance(cfg, dict):
            excluding = bool(cfg.get("exclude_areas") or cfg.get("ignore"))   # never send excluded rows to a hub
            keeps = ("diff",) + (RESET_KEEPS if excluding else ())
            target = dict(defaults, **{k: cfg[k] for k in keeps if k in cfg})
            if old is not None and _same_connection(cfg, target):
                return True, RESET_SAME
        bak, err = _keep_broken(file, old) if broken else ("", "")
        if err:
            return False, err
        ok, err = _reset_write(file, _config_bytes(target), last, old)
        if not ok:
            return False, _kept_as(err, bak)
        return True, RESET_DEFAULT_KEPT if excluding else RESET_DEFAULT_DONE


# ---------------------------------------------------------------- hook

def hook_line(hook, env, t=None, ignore=()):
    """The line to append for one hook call, or None to write nothing (no session ID, or a start in an ignored
    folder; an end is always written, because a cd inside the session moves the folder it reports)."""
    cwd = str(hook.get("cwd") or "")
    if hook.get("hook_event_name") == "SessionStart" and ignored(cwd, ignore):
        return None
    sid = hook.get("session_id")
    if not sid:
        return None
    name = hook.get("hook_event_name", "")
    try:
        pid = int(env.get("CLAUDE_PID") or 0)
    except ValueError:
        pid = 0
    line = {"at": stamp(t), "session_id": sid, "cwd": cwd, "pid": pid}
    if name == "SessionStart":
        line.update(event="start", source=hook.get("source", ""),
                    entrypoint=env.get("CLAUDE_CODE_ENTRYPOINT", ""),
                    transcript=hook.get("transcript_path", ""))
        if hook.get("session_title"):
            line["name"] = hook["session_title"]
    elif name == "SessionEnd":
        line.update(event="end", reason=hook.get("reason", ""))
    else:
        return None
    return line


def cmd_hook():
    try:
        raw = sys.stdin.buffer.read(1 << 20)
        line = hook_line(json.loads(raw or b"{}"), os.environ, ignore=ignore_patterns())
        if line:
            append_json(path("session-events.jsonl"), line)
    except Exception as e:  # a hook must never break the session
        log(f"hook error: {e!r}")
    return 0


# ---------------------------------------------------------------- liveness (list only)

def is_claude_image(path):
    """claude.exe, or the name Claude Code gives a running claude.exe when it updates itself:
    claude.exe.old.<time>.<pid>. Every session open during an update keeps running from that file."""
    name = re.split(r"[\\/]", str(path))[-1].lower()   # either separator: the same answer on every platform
    return name == "claude.exe" or name.startswith("claude.exe.old.")


def claude_alive(pid, started):
    """True when pid is a running claude.exe created no later than the session start.
    Opens that one process by id; never lists processes."""
    if not pid or os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    h = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = wintypes.DWORD()
        k32.GetExitCodeProcess(h, ctypes.byref(code))
        if code.value != 259:  # STILL_ACTIVE
            return False
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if not k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return False
        if not is_claude_image(buf.value):
            return False
        ft = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(h, *[ctypes.byref(x) for x in ft]):
            return True
        ticks = (ft[0].dwHighDateTime << 32) | ft[0].dwLowDateTime
        created = dt.datetime(1601, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(microseconds=ticks // 10)
        return started is None or created <= started + dt.timedelta(seconds=START_TOLERANCE_SECONDS)
    finally:
        k32.CloseHandle(h)


# ---------------------------------------------------------------- WSL

_WSL_NAME = re.compile(r"^[A-Za-z0-9._-]+$")


def wsl_registered(distro):
    """Whether this Windows user has a WSL distro of that name. Read from the registry: nothing is started."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Lxss") as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                with winreg.OpenKey(key, winreg.EnumKey(key, i)) as entry:
                    try:
                        name = winreg.QueryValueEx(entry, "DistributionName")[0]
                    except OSError:
                        continue
                    if str(name).lower() == distro.lower():
                        return True
    except OSError:
        pass
    return False


_wsl_roots = set()   # of every wsl_config() seen: what is below one is a file in WSL


def under_wsl(p):
    p = os.path.normcase(p) if p else ""
    return any(p.startswith(r) for r in list(_wsl_roots))


def at_path(p, step=None):
    """timed("wsl") around a touch of p when p is in WSL, which may not answer (tracker_pagelist.Wsl); else
    timed(step), if any. Put where a path is touched that may be on either side."""
    if under_wsl(p):
        return timed("wsl")
    return timed(step) if step else contextlib.nullcontext()


def wsl_config():
    """tracker-wsl.json (written by wsl-setup): {"distro": ..., "user": ...}, and "root" in tests only.
    None when there is none, so nothing reads WSL by default."""
    try:
        with open(shared_path("tracker-wsl.json"), encoding="utf-8") as f:
            c = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(c, dict) or not all(_WSL_NAME.match(str(c.get(k) or "")) for k in ("distro", "user")):
        return None
    root = c.get("root") or "\\\\wsl.localhost\\" + c["distro"]
    _wsl_roots.add(os.path.normcase(os.path.join(root, "")))
    return {"distro": c["distro"], "user": c["user"], "root": root,
            "home": os.path.join(root, "home", c["user"], ".claude")}


def wsl_path(cfg, p):
    """A Linux path of that distro as Windows reads it: /home/u/x -> \\\\wsl.localhost\\<distro>\\home\\u\\x."""
    if not cfg or not isinstance(p, str) or not p.startswith("/"):
        return p
    return os.path.join(cfg["root"], *[x for x in p.split("/") if x])


def wsl_alive(cfg, pid, proc_start):
    """True when the WSL process pid is claude and started at proc_start (the status file's procStart, which is
    field 22 of /proc/<pid>/stat, so a reused pid does not count). Reads that one file; never lists /proc."""
    if not cfg or not isinstance(pid, int) or pid <= 0 or proc_start in (None, ""):
        return False
    try:
        with open(os.path.join(cfg["root"], "proc", str(pid), "stat"), encoding="utf-8", errors="replace") as f:
            data = f.read(4096)
    except OSError:
        return False
    head, _, rest = data.rpartition(")")
    fields = rest.split()
    comm = head.partition("(")[2]
    return comm.startswith("claude") and len(fields) > 19 and fields[19] == str(proc_start)


COMMANDS = ("park.md", "close.md", "can-close.md", "handoff.md", "sessions.md")
WSL_COMMANDS = COMMANDS[:-1]  # WSL has no page to open: no /sessions
RETIRED = ("done.md",)  # earlier versions wrote these: install, wsl-setup and uninstall remove them
RESUME_WIN = 'cd "<folder>"; claude --resume "<session id>"'


def _repo():
    return os.path.dirname(os.path.abspath(__file__))


MARK = "<!-- written by claude-tracker 3 (tracker.py install / wsl-setup); edit the template, not this file -->"
# What v2 wrote. A file that ends with it is kept as a .bak before v3 replaces it; uninstall removes it too.
MARK_V2 = "<!-- written by claude-tracker (tracker.py install / wsl-setup); edit the template in its repo -->"
RULES_FILE = "session-rules.md"
SOURCE_KEY = "commands_from"   # tracker-machine.json: a folder whose files replace the built-in commands and rules
PLACEHOLDERS = ("{{TRACKER}}", "{{RULES}}", "{{RULES_READ}}", "{{RESUME}}")
# What a replacement session-rules.md must mention so the page and the counts keep working (README, "Your own
# commands"): the Owner line finds a session's HANDOFF, the two words find its sections.
RULES_WORDS = (("owner_line", "Owner:"), ("next step",), ("open question",))
BRACES = re.compile(r"(?<!\$)\{\{([^{}\n]*)\}\}")   # not ${{ ... }}, a CI expression


def unknown_placeholders(text):
    """The double-brace texts in a command file that are taken for a mistyped placeholder: any {{word}}, and a known
    name written differently ({{ tracker }}, {{Rules-Read}}, {{TRACKER2}}). Others are the command's own text."""
    names = {p.strip("{}") for p in PLACEHOLDERS}
    out = set()
    for m in BRACES.finditer(text):
        inner = m.group(1)
        near = re.sub(r"[\s-]+", "_", inner.strip().upper()).rstrip("0123456789")
        if m.group(0) not in PLACEHOLDERS and (re.fullmatch(r"[A-Za-z_]+", inner) or near in names):
            out.add(m.group(0))
    return sorted(out)


def read_rule(p):
    """The permission pattern that lets a command read file p without asking: ~/... under the home folder
    (Windows or Linux), else //<absolute path> (Claude Code's form for a path from the root)."""
    p = p.replace("\\", "/")
    home = os.path.expanduser("~").replace("\\", "/").rstrip("/")
    if p.lower().startswith(home.lower() + "/"):   # first: a home folder can be deeper than /home/<user>
        return "~/" + p[len(home) + 1:]
    if p.startswith("/home/") and p.count("/") >= 3:      # a WSL path rendered on Windows
        return "~/" + p.split("/", 3)[3]
    if len(p) > 1 and p[1] == ":":
        return "//" + p[0].lower() + p[2:]
    return "/" + p if p.startswith("/") else p


def render(text, run, rules, resume):
    """Fill a command template (commands/*.md, docs/session-rules.md): {{TRACKER}} is how this machine runs
    tracker.py, {{RULES}} where the session rules are installed, {{RESUME}} the resume line of the /park card.
    The result ends with MARK, so a later install knows the file is its own."""
    text = text.replace("{{TRACKER}}", run).replace("{{RULES}}", rules).replace("{{RESUME}}", resume)
    text = text.replace("{{RULES_READ}}", read_rule(rules))
    return text.rstrip("\n") + "\n\n" + MARK + "\n"


def _template(*parts):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), *parts), encoding="utf-8") as f:
        return f.read().replace("\r\n", "\n")


def command_source():
    """(folder, problem): the replacement folder saved in tracker-machine.json, "" when none is set. A machine
    file that cannot be read is a problem: falling back to the built-in files would replace the user's own."""
    info, why = read_machine()
    if why:
        return "", why
    value = info.get(SOURCE_KEY) if info else None
    if value is None or value == "":
        return "", ""
    if not isinstance(value, str):
        return "", f'"{SOURCE_KEY}" in {MACHINE_FILE} is not a folder path'
    return value, ""


def load_templates(folder=""):
    """({name: text}, names taken from folder, problem) for every command and the rules. A file of that name in
    folder replaces the built-in one; the rest stay built in. A folder that cannot be used is a problem, never a
    silent fall back to the built-in files."""
    texts, own = {}, []
    if folder:
        try:
            # Park.md is park.md; with both, the lower-case one wins (sorted last)
            present = {n.lower(): n for n in sorted(os.listdir(folder), key=lambda n: n == n.lower())}
        except OSError as e:
            return {}, [], f"cannot read the source folder {folder}: {e}"
    for name in COMMANDS + (RULES_FILE,):
        if not folder or name not in present:
            texts[name] = _template("docs" if name == RULES_FILE else "commands", name)
            continue
        file = os.path.join(folder, present[name])
        try:
            with open(file, encoding="utf-8-sig") as f:
                text = f.read().replace("\r\n", "\n")
        except (OSError, UnicodeError) as e:
            return {}, [], f"cannot read {file}: {e} (save it as UTF-8)"
        if not text.strip() or "\0" in text:
            return {}, [], f"{file} is empty or not a text file"
        unknown = unknown_placeholders(text)
        if unknown:
            return {}, [], f"{file} has a placeholder the tracker does not know: {', '.join(unknown)}"
        texts[name] = "\n".join(x for x in text.split("\n") if x not in (MARK, MARK_V2))
        own.append(name)
    if folder and not own:
        return {}, [], (f"the source folder {folder} has none of: {', '.join(COMMANDS + (RULES_FILE,))}. "
                        "Is it the right folder?")
    return texts, own, ""


# python or py (with any flags) running a tracker.py by path, quoted or not: not prose that only names a file
FIXED_PATH = re.compile(r"\bpy(?:thon[\w.]*)?(?:\.exe)?[\"']?(?:\s+-[\w.]+)*\s+(?:\"[^\"\n]*|'[^'\n]*|\S*)[\\/]tracker\.py")
MARK_CALLS = {"park.md": "park", "close.md": "done"}


def rules_warnings(texts, own):
    """What in the replacement files would stop sessions being tracked: a rules file without the contract's words,
    a park or close file that records nothing, a fixed path to tracker.py (a copy of an installed file)."""
    out = []
    if RULES_FILE in own:
        low = texts[RULES_FILE].lower()
        out += [f'WARNING: your {RULES_FILE} does not mention "{words[0]}"; the page may show no next step or count '
                '(README, "Your own commands")' for words in RULES_WORDS if not any(w.lower() in low for w in words)]
    for name in own:
        if name in MARK_CALLS and "{{TRACKER}} mark " + MARK_CALLS[name] not in texts[name]:
            out.append(f"WARNING: your {name} has no {{{{TRACKER}}}} mark {MARK_CALLS[name]}; the session is not "
                       'recorded (README, "Your own commands")')
        if FIXED_PATH.search(texts[name]):
            out.append(f"WARNING: your {name} has a fixed path to tracker.py (a copy of an installed file?); write "
                       "{{TRACKER}} instead, or it fails on other machines and in WSL")
    return out


def source_is_target(folder, more_homes=()):
    """A problem when folder is one of the folders install or wsl-setup write to: the files there would be
    overwritten with the filled-in text, and uninstall would delete them."""
    def norm(p):   # through junctions and links; \\wsl$ is the same share as \\wsl.localhost
        try:
            p = os.path.realpath(p)
        except OSError:
            p = os.path.abspath(p)
        return os.path.normcase(p).replace("\\\\wsl$\\", "\\\\wsl.localhost\\")
    homes = [s["dir"] for s in _setup_folders()[0]] + list(more_homes)
    wsl = wsl_config()
    if wsl:
        homes.append(wsl["home"])
    if norm(folder) in {norm(os.path.join(h, sub)) for h in homes for sub in ("commands", "tracker")}:
        return (f"the source folder {folder} is where the commands are installed: your files there would be "
                "overwritten. Move them to a folder of your own")
    return ""


def write_owned(files):
    """Write {path: text}. A file that differs and was not written by this major version's install (no MARK
    line: the user's own, or a v2 one) is kept as <name>.bak-<time> first. Returns the file names written."""
    written = []
    for dst, text in files.items():
        old = _read_lines(dst)
        if old is not None and "\n".join(old) == text.rstrip("\n"):
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if old is not None and MARK not in old:
            shutil.copyfile(dst, dst + ".bak-" + now_local().strftime("%Y%m%d-%H%M%S"))
        with open(dst + ".tmp", "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(dst + ".tmp", dst)
        written.append(os.path.basename(dst))
    return written


def command_files(texts, home_dir, run, rules_path, resume, names):
    """{path: text} of the session commands and the rules, filled in for one Claude folder."""
    files = {os.path.join(home_dir, "tracker", RULES_FILE): render(texts[RULES_FILE], run, rules_path, resume)}
    for n in names:
        files[os.path.join(home_dir, "commands", n)] = render(texts[n], run, rules_path, resume)
    return files


def install_commands(texts, home_dir, run, rules_path, resume, names):
    """The session commands and the rules they read, filled in for one machine (Windows or a WSL user)."""
    return write_owned(command_files(texts, home_dir, run, rules_path, resume, names))


def remove_retired(home_dir):
    """Delete the commands an earlier version installed and this one no longer has. A file without our MARK is the
    user's own and stays. Returns what to print, "" when there was nothing."""
    gone = []
    for n in RETIRED:
        f = os.path.join(home_dir, "commands", n)
        lines = _read_lines(f)
        if lines is not None and (MARK in lines or MARK_V2 in lines):
            os.remove(f)
            gone.append(n)
    return f"Removed {', '.join(gone)} (use /close). " if gone else ""


def differing(files):
    """The names of the files that are not installed as given."""
    out = []
    for dst, text in files.items():
        old = _read_lines(dst)
        if old is None or "\n".join(old) != text.rstrip("\n"):
            out.append(os.path.basename(dst))
    return out


def source_lines(folder, own, names):
    """What install says about where each file came from."""
    if not folder:
        return []
    return [f"  {n}: {'from ' + folder if n in own else 'built in'}" for n in names + (RULES_FILE,)]


def has_v2_files(home_dir, names):
    files = [os.path.join(home_dir, "commands", n) for n in names] + [os.path.join(home_dir, "tracker", RULES_FILE)]
    return any(MARK_V2 in (_read_lines(f) or []) for f in files)


V2_NOTE = ("These were the v2 commands. v3 ships basic ones; the old files are kept next to them as *.bak-* (they hold "
           "this machine's paths: do not use them as your own set). To use your own set, run install again with "
           '--from <folder> (README, "Your own commands").')
# A machine file that cannot be read may hold the saved source folder: say how to get it back.
SOURCE_CURE = ("Fix that file (deleting it loses this machine's id, label, hubs and profiles), then run this again; if "
               "you use your own commands, run python tracker.py install again with --from <folder>")


def wsl_render_args(home_w, distro, user):
    """(home, run, rules path, resume) of the commands inside WSL."""
    return (home_w, f"/usr/bin/python3 -I -S /home/{user}/.claude/tracker/tracker.py",
            f"/home/{user}/.claude/tracker/{RULES_FILE}",
            f'wsl -d {distro} -u {user} --cd "<folder>" -- bash -lic "claude --resume <session id>"   (PowerShell)')


def add_hooks(settings, cmd):
    """Make `cmd` the SessionStart and SessionEnd hook in a settings.json (dated backup first, other hooks
    kept). A hook running some other `tracker.py hook` (a moved clone, an older python) is replaced by `cmd`.
    Returns (changed events, error)."""
    try:
        with open(settings, encoding="utf-8-sig") as f:
            s = json.load(f)
        existed = True
    except FileNotFoundError:
        s, existed = {}, False
    except (OSError, ValueError) as e:
        return [], f"Cannot read {settings} ({e}); nothing changed. Fix that file first."
    if not isinstance(s, dict) or not isinstance(s.get("hooks", {}), dict):
        return [], f"{settings} is not the expected shape; nothing changed."
    added = []
    for ev in ("SessionStart", "SessionEnd"):
        groups = s.setdefault("hooks", {}).setdefault(ev, [])
        if not isinstance(groups, list):
            return [], f"{settings}: hooks.{ev} is not a list; nothing changed."
        ours = [h for g in groups if isinstance(g, dict) for h in g.get("hooks") or []
                if isinstance(h, dict) and str(h.get("command", "")).rstrip().endswith("tracker.py hook")]
        if not ours:
            groups.append({"hooks": [{"type": "command", "command": cmd, "timeout": 10}]})
            added.append(ev)
        elif any(h.get("command") != cmd for h in ours):
            for h in ours:
                h["command"] = cmd
            added.append(ev)
    if added:
        os.makedirs(os.path.dirname(settings), exist_ok=True)
        if existed:
            shutil.copyfile(settings, settings + ".bak-" + now_local().strftime("%Y%m%d-%H%M%S"))
        with open(settings + ".tmp", "w", encoding="utf-8", newline="\n") as f:
            json.dump(s, f, indent=2)
            f.write("\n")
        os.replace(settings + ".tmp", settings)
    return added, ""


def _setup_folders(label=None):
    """The Claude folders install, uninstall and selftest work on: (folders, problems, refusal). With no "profiles"
    configured one folder, claude_dir() (TRACKER_HOME does not move the setup), with label ""; otherwise the
    configured profiles in config order, or only the one whose label matches `label` (letter case ignored).
    refusal is a message for exit 2 (an unknown label, or a label with no profiles); the label is never a path.
    "profiles" is read from tracker-machine.json, else (until the one-time move) from the default folder's
    tracker-config.json."""
    sources, problems = profiles()
    configured = [s for s in sources if s["label"]]
    if not configured:
        if label is not None:
            return [], problems, (f'install --profile needs "profiles" in {machine_path()} (Settings > Profiles), '
                                  f'or in {os.path.join(default_home(), "tracker-config.json")} before the first '
                                  "install (README, Profiles)")
        return [{"dir": claude_dir(), "label": "", "home": True}], problems, ""
    if label is None:
        return configured, problems, ""
    want = label.strip().casefold()
    hit = [s for s in configured if s["label"].casefold() == want]
    if not hit:
        return [], problems, (f'unknown profile "{label.strip()}"; configured: '
                              + ", ".join(s["label"] for s in configured))
    return hit, problems, ""


def _profiles_source():
    """The file name the profile problems of install and selftest start with: where "profiles" is read from."""
    return MACHINE_FILE if connection("profiles")[1] == "machine" else "tracker-config.json"


def _hook_command(repo):
    py = sys.executable.replace("\\", "/")
    if os.path.basename(py).lower().startswith("pythonw"):
        py = py[: -len(os.path.basename(py))] + "python.exe"
    q = (lambda s: f'"{s}"' if any(c.isspace() for c in s) else s)
    return f"{q(py)} -I -S {repo}/tracker.py hook"


def _save_command_source(folder):
    """Save (or with "" forget) the replacement folder in tracker-machine.json. Returns "" or the problem."""
    info = ensure_machine()
    if info is None:
        return f"Cannot read or create {machine_path()}: run python tracker.py selftest"
    new = dict(info)
    if folder:
        new[SOURCE_KEY] = folder
    else:
        new.pop(SOURCE_KEY, None)
    if new == info:
        return ""
    err = _write_machine(new)
    return f"Cannot write {machine_path()}: {err}" if err else ""


def cmd_install(args):
    """install [--profile <label>] [--from <folder>|off]: set this Windows machine up: the start/end hook in
    settings.json and the session commands (/park, /close, /can-close, /handoff, /sessions) in commands/,
    filled in with this clone's path, in ~/.claude, or in every profile folder of "profiles" (or the one named). Also
    creates tracker-machine.json and moves "hubs" and "profiles" from tracker-config.json into it once
    (migrate_connections; a move problem is printed and keeps the exit code). --from saves a folder whose files
    replace the built-in commands and rules, for this and later runs and wsl-setup; --from off forgets it. Run it
    again after moving the clone, pulling a new version or changing that folder."""
    opts, i = {}, 0
    while i < len(args):
        flag = args[i]
        if flag not in ("--profile", "--from") or flag in opts or i + 1 >= len(args) or not args[i + 1].strip():
            print("usage: python tracker.py install [--profile <label>] [--from <folder>|off]")
            return 2
        opts[flag] = args[i + 1]
        i += 2
    if os.name != "nt":
        print("install sets up Windows. For WSL run, in Windows PowerShell: python tracker.py wsl-setup <distro> <user>")
        return 1
    repo = _repo().replace("\\", "/")
    if any(c.isspace() for c in repo):
        print(f"The clone is in a folder with a space ({repo}). Clone it to a path without spaces, "
              "for example C:/tools/claude-tracker, and run install from there.")
        return 1
    folders, problems, refusal = _setup_folders(opts.get("--profile"))
    if refusal:
        print(refusal)
        return 2
    given = opts.get("--from")
    if given is None:
        from_dir, why = command_source()
    else:
        from_dir, why = "" if given == "off" else os.path.abspath(given), ""
    if why:   # only the machine file's own problem reaches here
        why = f"{why}. {SOURCE_CURE}"
    if not why and from_dir:
        why = source_is_target(from_dir)
    if not why:
        texts, own, why = load_templates(from_dir)
    if not why and given is not None:
        why = _save_command_source(from_dir)
    if why:
        print(f"{why}\nNothing installed or changed.")
        return 1
    failed = bool(problems)
    source = _profiles_source()
    for p in problems:
        print(f"{source}: {p}")
    hook = _hook_command(repo)
    with_profiles = bool(folders[0]["label"])
    for src in folders:
        cd, pre = src["dir"], (f"profile {src['label']}: " if with_profiles else "")
        if with_profiles and not os.path.isdir(cd):
            print(f"{pre}folder {cd} does not exist; skipped (start Claude Code once with CLAUDE_CONFIG_DIR set to "
                  "it, then run install again)")
            failed = True
            continue
        settings = os.path.join(cd, "settings.json")
        added, err = add_hooks(settings, hook)
        if err:
            print(pre + err)
            failed = True
            continue
        os.makedirs(os.path.join(cd, COST_DIR), exist_ok=True)  # the status line saves session costs here if it exists
        rules = os.path.join(cd, "tracker", "session-rules.md").replace("\\", "/")
        resume = profile_prefix(cd) + RESUME_WIN if with_profiles else RESUME_WIN
        was_v2 = not from_dir and has_v2_files(cd, COMMANDS)
        written = install_commands(texts, cd, f"python {repo}/tracker.py", rules, resume, COMMANDS)
        retired = remove_retired(cd)
        if was_v2:
            print(pre + V2_NOTE)
        print(pre + (f"Wrote {', '.join(written)} to {os.path.join(cd, 'commands')} and {os.path.join(cd, 'tracker')}. "
                     if written else "Session commands already up to date. ")
              + retired
              + (f"Set the hook for {', '.join(added)} in {settings} (backup next to it). " if added
                 else "The hook was already there. ")
              + ("" if with_profiles else
                 "New Claude Code sessions are tracked from now on; restart open ones to include them."))
    for line in source_lines(from_dir, own, COMMANDS) + rules_warnings(texts, own):
        print(line)
    info = ensure_machine()
    if info is None:
        print(f"Cannot read {machine_path()}: run python tracker.py selftest")
    else:
        print(f'Machine "{info.get("label")}", time zone {info.get("timezone")} ({machine_path()}); '
              "change them with python tracker.py machine")
    moved, problem = migrate_connections()
    if moved:
        print(f"Moved {', '.join(moved)} from tracker-config.json to {machine_path()}.")
    if problem:
        print(f"Not moved to {machine_path()}: {problem}")
    if with_profiles:
        print("New Claude Code sessions are tracked from now on; restart open ones to include them.")
    try:   # an update that did not finish may just have been finished by hand
        import tracker_update
        tracker_update.installed(_repo(), 1 if failed else 0)
    except Exception as e:
        log(f"install: {type(e).__name__} noting it for the update")
    return 1 if failed else 0


def _drop_tracker_hooks(s):
    """Remove every SessionStart / SessionEnd hook running some `tracker.py hook` from settings dict s, and the
    groups and event lists this empties. Returns the number removed."""
    removed = 0
    hooks = s.get("hooks")
    for ev in ("SessionStart", "SessionEnd"):
        groups = hooks.get(ev) if isinstance(hooks, dict) else None
        if not isinstance(groups, list):
            continue
        keep = []
        for g in groups:
            hs = g.get("hooks") if isinstance(g, dict) else None
            if not isinstance(hs, list):
                keep.append(g)
                continue
            left = [h for h in hs if not (isinstance(h, dict)
                                          and str(h.get("command", "")).rstrip().endswith("tracker.py hook"))]
            removed += len(hs) - len(left)
            if left or not hs:
                g["hooks"] = left
                keep.append(g)
        if len(keep) != len(groups) or removed:
            if keep:
                hooks[ev] = keep
            elif groups:
                del hooks[ev]
    return removed


def _hub_firewall_rule_exists():
    """True when Windows has a firewall rule named claude-tracker-hub (made by install-hub.ps1). It only reads, with
    Get-NetFirewallRule in Windows PowerShell, for at most 5 s; any failure or timeout gives False."""
    exe = os.path.join(os.environ.get("SystemRoot") or "C:\\Windows", "System32", "WindowsPowerShell", "v1.0",
                       "powershell.exe")
    cmd = "if (Get-NetFirewallRule -DisplayName claude-tracker-hub -ErrorAction SilentlyContinue) { 'yes' }"
    try:
        r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True, text=True, errors="replace",
                           stdin=subprocess.DEVNULL, timeout=5, creationflags=0x08000000 if os.name == "nt" else 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and r.stdout.strip() == "yes"


def cmd_uninstall(args):
    """uninstall: remove what install wrote (the tracker.py hook entries in settings.json, the session commands and
    tracker/session-rules.md when they still hold the install mark) from ~/.claude or every profile folder. Keeps
    the data files, session-cost, tracker-config.json, tracker-machine.json and every *.bak-* backup. On Windows it
    ends by pointing to install-hub.ps1 -Remove when the hub's firewall rule exists."""
    if args:
        print("usage: python tracker.py uninstall")
        return 2
    if os.name != "nt":
        print("uninstall removes the Windows setup; in WSL remove the hook and the commands by hand (README, Uninstall).")
        return 1
    folders, problems, _ = _setup_folders()
    failed = bool(problems)
    for p in problems:
        print(f"{_profiles_source()}: {p}")
    with_profiles = bool(folders[0]["label"])
    for src in folders:
        cd, pre = src["dir"], (f"profile {src['label']}: " if with_profiles else "")
        if not os.path.isdir(cd):
            print(f"{pre}folder {cd} does not exist; nothing to remove")
            continue
        settings = os.path.join(cd, "settings.json")
        s, removed = None, 0
        if os.path.exists(settings):
            try:
                with open(settings, encoding="utf-8-sig") as f:
                    s = json.load(f)
                why = ""
                if not isinstance(s, dict):
                    why = "not a JSON object"
                elif not isinstance(s.get("hooks", {}), dict):
                    why = '"hooks" is not an object'
                elif any(not isinstance(s.get("hooks", {}).get(ev, []), list) for ev in ("SessionStart", "SessionEnd")):
                    why = "a hook event is not a list"
            except (OSError, ValueError) as e:
                why = str(e)
            if why:
                print(f"{pre}Cannot read {settings} ({why}); nothing changed in {cd}. Fix that file first.")
                failed = True
                continue
            removed = _drop_tracker_hooks(s)
            if removed:
                shutil.copyfile(settings, settings + ".bak-" + now_local().strftime("%Y%m%d-%H%M%S"))
                with open(settings + ".tmp", "w", encoding="utf-8", newline="\n") as f:
                    json.dump(s, f, indent=2)
                    f.write("\n")
                os.replace(settings + ".tmp", settings)
        print(f"{pre}removed the tracker hook from {settings}" if removed
              else f"{pre}no tracker hook in {settings}")
        gone = 0
        cmds = [os.path.join(cd, "commands", n) for n in COMMANDS + RETIRED]
        for f in cmds + [os.path.join(cd, "tracker", "session-rules.md")]:
            lines = _read_lines(f)
            if lines is not None and (MARK in lines or MARK_V2 in lines):
                os.remove(f)
                gone += f in cmds
        try:
            os.rmdir(os.path.join(cd, "tracker"))   # only when empty
        except OSError:
            pass
        print(f"{pre}removed {gone} session command files from {os.path.join(cd, 'commands')}")
    print("Kept your data files, session-cost, tracker-machine.json and *.bak-* backups (README, Uninstall).")
    if _hub_firewall_rule_exists():
        print("Firewall rule: run .\\install-hub.ps1 -Remove in PowerShell as administrator")
    return 1 if failed else 0


MACHINE_USAGE = "usage: python tracker.py machine [--label <name>] [--timezone <Area/City>]"


def cmd_machine(args):
    """machine [--label L] [--timezone Z]: show this machine's id, label and time zone (tracker-machine.json in the
    default folder, created here once if missing), or change the label and the time zone. The id never changes.
    --timezone also marks the Region as chosen ("timezone_set"), so the page never seeds over it."""
    want = {}
    i = 0
    while i < len(args):
        flag = args[i]
        if flag not in ("--label", "--timezone") or flag in want or i + 1 >= len(args):
            print(MACHINE_USAGE)
            return 2
        want[flag] = args[i + 1]
        i += 2
    if "--label" in want:
        if not valid_label(want["--label"]):
            print(f"The label must be 1 to {LABEL_MAX} characters, with no control characters.")
            return 2
        want["--label"] = want["--label"].strip()
    if "--timezone" in want and not valid_timezone(want["--timezone"]):
        print("The time zone must be an IANA name such as Asia/Singapore or UTC.")
        return 2
    p = machine_path()
    info = ensure_machine()
    why = ""
    for _ in range(5):   # another process may have created the file a moment ago and not finished writing it
        if info is not None:
            break
        time.sleep(0.05)
        info, why = read_machine()
    if info is None:
        print(f"Cannot read {p} ({why or 'cannot be created'}). Fix it, or delete it: python tracker.py machine "
              "then creates a new file, which gives this machine a new id.")
        return 1
    new = dict(info)
    if "--label" in want:
        new["label"] = want["--label"]
    if "--timezone" in want:
        new["timezone"] = want["--timezone"]
        new["timezone_set"] = True   # a chosen Region: the page's first-load seed never replaces it
    if new != info:
        err = _write_machine(new)   # same bytes as before; unique temp file, 0600 on POSIX (it may hold hub tokens)
        if err:
            print(f"Cannot write {p}: {err}")
            return 1
        info = new
    show = (lambda k: "" if info.get(k) is None else str(info.get(k)))
    print(f"id: {show('id')}")
    print(f"label: {show('label')}")
    print(f"time zone: {show('timezone')}")
    print(f"file: {p}")
    if not want:
        print('Change them with: python tracker.py machine --label "<name>" --timezone <Area/City>')
    return 0


def cmd_wsl_setup(args):
    """wsl-setup <distro> <user>: copy tracker.py to that user's ~/.claude/tracker/, add the start/end hook to their
    settings.json (dated backup first, existing hooks kept), and write tracker-wsl.json here. Run it again after
    tracker.py changes. wsl-setup off: stop reading WSL."""
    if args == ["off"]:
        try:
            os.remove(shared_path("tracker-wsl.json"))
        except FileNotFoundError:
            pass
        print("WSL sessions are no longer read. The hook in WSL stays; remove it from its settings.json if wanted.")
        return 0
    if len(args) != 2 or not all(_WSL_NAME.match(a) for a in args):
        print("usage: tracker.py wsl-setup <distro> <user>   e.g. wsl-setup Ubuntu-24.04 <your WSL user>   (or: wsl-setup off)")
        return 2
    distro, user = args
    cfg = {"distro": distro, "user": user}
    if os.environ.get("TRACKER_WSL_ROOT"):  # tests
        cfg["root"] = os.environ["TRACKER_WSL_ROOT"]
    home_w = os.path.join(cfg.get("root") or "\\\\wsl.localhost\\" + distro, "home", user, ".claude")
    # asked first: on a computer without WSL, only looking at \\wsl.localhost opens Windows' "install WSL" window
    if os.name == "nt" and "root" not in cfg and not wsl_registered(distro):
        print(f"This Windows user has no WSL distribution named {distro} (wsl -l -q lists them); nothing changed. "
              "A computer without WSL does not need wsl-setup.")
        return 1
    if not os.path.isdir(home_w):
        print(f"Not found: {home_w}. Start that WSL user once (wsl -d {distro} -u {user}) and run Claude Code there.")
        return 1
    settings = os.path.join(home_w, "settings.json")
    _, run, rules, resume = wsl_render_args(home_w, distro, user)
    from_dir, why = command_source()
    if why:
        why = f"{why}. {SOURCE_CURE}"
    else:
        why = source_is_target(from_dir, [home_w]) if from_dir else ""
        if not why:
            texts, own, why = load_templates(from_dir)
    if why:
        print(f"{why}\nNothing installed or changed.")
        return 1
    try:  # copy first, so the hook never points at a file that is not there
        os.makedirs(os.path.join(home_w, "tracker"), exist_ok=True)
        shutil.copyfile(os.path.abspath(__file__), os.path.join(home_w, "tracker", "tracker.py"))
    except OSError as e:
        print(f"Cannot copy tracker.py to {home_w}\\tracker: {e}. Nothing else changed.")
        return 1
    added, err = add_hooks(settings, run + " hook")
    if err:
        print(err)
        return 1
    with open(shared_path("tracker-wsl.json"), "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    cost_note = wsl_cost_dir(distro, user, home_w)
    was_v2 = not from_dir and has_v2_files(home_w, WSL_COMMANDS)
    commands = install_commands(texts, home_w, run, rules, resume, WSL_COMMANDS)
    retired = remove_retired(home_w)
    for line in ([V2_NOTE] if was_v2 else []) + source_lines(from_dir, own, WSL_COMMANDS) + rules_warnings(texts, own):
        print(line)
    print(f"Copied tracker.py to {home_w}\\tracker\\. "
          + (f"Wrote {', '.join(commands)} (/park, /close, /can-close, /handoff for WSL). " if commands
             else "WSL session commands already up to date. ")
          + retired
          + (f"Set the hook for {', '.join(added)} in {settings} (backup next to it). " if added
             else "The hook was already there. ")
          + cost_note
          + "Sessions started in WSL from now on show on the page; restart open WSL sessions to include them.")
    return 0


def wsl_cost_dir(distro, user, home_w):
    r"""Create ~/.claude/session-cost in WSL as <user> (a folder made through \wsl.localhost belongs to the
    distro's default user, and the status line running as <user> could not write to it). Returns a note."""
    folder = os.path.join(home_w, COST_DIR)
    try:
        if os.environ.get("TRACKER_WSL_ROOT"):  # tests: a plain folder stands in for the distro
            os.makedirs(folder, exist_ok=True)
        else:
            d = f"/home/{user}/.claude/{COST_DIR}"
            p = subprocess.run(["wsl", "-d", distro, "-u", user, "--", "sh", "-c", f'mkdir -p "{d}" && test -w "{d}"'],
                               capture_output=True, timeout=120)
            if p.returncode:
                return (f"{d} in WSL is not writable by {user} (session costs in WSL will not show; "
                        f"fix with: sudo chown {user} {d}). ")
    except (OSError, subprocess.SubprocessError):
        pass
    return "" if os.path.isdir(folder) else         f"Could not create {folder} (session costs in WSL will not show; create it as {user} with mkdir -p). "


# ---------------------------------------------------------------- areas --suggest

def suggest_areas(events, limit=8):
    """Project areas from past sessions: each session's folder counts for its parent folder (the folder itself
    when the parent is a home folder, a drive or the system root). Folders with 2 or more sessions become
    areas, most used first, a folder inside another listed before it (the first match wins on the page).
    events: hook lines, with "host": "wsl" on WSL ones."""
    temp = tempfile.gettempdir().replace("\\", "/").rstrip("/").lower()
    seen, count, env_of = set(), {}, {}
    for e in events:
        if e.get("event") != "start" or e.get("entrypoint") not in ("", "cli", None) or e.get("source") == "clear":
            continue
        cwd = str(e.get("cwd") or "").replace("\\", "/").rstrip("/")
        low, sid = cwd.lower(), e.get("session_id")
        if not cwd or (sid, low) in seen or low.startswith(temp + "/") or low.startswith("/tmp/") or low == temp:
            continue
        seen.add((sid, low))
        parent = cwd.rsplit("/", 1)[0]
        top = re.fullmatch(_HOME_RE + "|[a-z]:|/home|/|[a-z]:/users", parent.lower() or "/")
        folder = cwd if top else parent
        key = folder.lower()
        count[key] = count.get(key, 0) + 1
        env_of.setdefault(key, ("wsl" if e.get("host") == "wsl" else "windows", folder))
    picked = sorted((k for k, n in count.items() if n >= 2), key=lambda k: -count[k])[:limit]
    moved = True
    while moved:  # narrower before wider
        moved = False
        for i in range(len(picked)):
            for j in range(i + 1, len(picked)):
                if picked[j].startswith(picked[i] + "/"):
                    picked.insert(i, picked.pop(j))
                    moved = True
    out, names = [], set()
    for k in picked:
        env, folder = env_of[k]
        m = re.match(_HOME_RE, folder.lower())
        shown = "~" + folder[m.end():] if m else folder
        name = folder.rsplit("/", 1)[-1] or folder
        base, n = name, 1
        while name.lower() in names:  # unique, so the page's filter ids differ
            n += 1
            name = f"{base} ({env})" if n == 2 else f"{base} ({env} {n - 1})"
        names.add(name.lower())
        out.append({"name": name, "env": env, "folders": [shown], "sessions": count[k]})
    return out


def cmd_areas(args):
    """areas --suggest [--write]: propose "areas" for tracker-config.json from the recorded sessions of every
    profile in "profiles" (the same sources the page reads), plus WSL; --write writes the shared config, keeping
    every other key ("profiles", "hubs", "exclude_areas", ...)."""
    if not args or args[0] != "--suggest" or args[1:] not in ([], ["--write"]):
        print("usage: python tracker.py areas --suggest [--write]")
        return 2
    events = []
    for source in profiles()[0]:   # a folder that does not exist reads as no events; it is never created
        events += read_jsonl(os.path.join(source["dir"], "session-events.jsonl"))[0]
    cfg_w = wsl_config()
    if cfg_w:
        w, _ = read_jsonl(os.path.join(cfg_w["home"], "session-events.jsonl"))
        events += [dict(e, host="wsl") for e in w]
    file = shared_path("tracker-config.json")
    # _config_lock serialises config writes inside one process only (D-27). The page server is another process, so
    # a page save racing this write can lose one of the two (last write wins); no cross-process lock, by choice.
    with _config_lock:
        cfg = read_config(file)
        existed = os.path.exists(file)
        if existed and not cfg and args[1:] == ["--write"]:
            with open(file, encoding="utf-8-sig", errors="replace") as f:
                if f.read().strip():
                    print(f"{file} is not valid JSON (python tracker.py selftest says why). Fix it first, so its "
                          "other settings are not lost; nothing written.")
                    return 1
        ignore = ignore_patterns(cfg)
        found = suggest_areas([e for e in events if not ignored(e.get("cwd"), ignore)])
        if not found:
            print("No folder has 2 or more recorded sessions yet. Use Claude Code for a while, or write the areas "
                  f"by hand in {file} (README, Project areas).")
            return 0
        new = dict(cfg, areas=[{k: a[k] for k in ("name", "env", "folders")} for a in found])
        for a in found:
            print(f"  {a['name']:<24} {a['env']:<8} {a['folders'][0]}   ({a['sessions']} sessions)")
        if args[1:] != ["--write"]:
            print(f"\nProposed {file}:\n" + json.dumps(new, indent=2)
                  + "\n\nSave it with: python tracker.py areas --suggest --write   (or edit the file by hand; rename "
                  "or merge areas freely)")
            return 0
        err = _write_config(file, new, existed)   # temp file + os.replace: never seen blank or half-written
        if err:
            print(f"\nCould not write {file}: {err}. The old file is unchanged.")
            return 1
        print(f"\nWrote {file}" + (" (the old one is kept as .bak-<time>)" if existed else "")
              + ". The page shows the areas at its next refresh.")
    return 0


# ---------------------------------------------------------------- session commands
# status, mark, intents and exclude: what /park, /close, /can-close and /handoff run (commands/*.md,
# docs/session-rules.md), on Windows and in WSL alike.

_OWNER_ANY = re.compile(r"^Owner: ([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}) "
                        r"\((.*)\)\s*$")


def _git(d, *a):
    """git output, stripped, or None when git fails or is missing."""
    try:
        r = subprocess.run(["git", *a], cwd=d, capture_output=True, text=True, timeout=30,
                           creationflags=0x08000000 if os.name == "nt" else 0)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def find_transcript(sid):
    hits = glob.glob(os.path.join(glob.escape(path("projects")), "*", glob.escape(sid) + ".jsonl"))
    return hits[0] if hits else ""


def folder_name(cwd, sid):
    """What a session with no name at all is called: its folder's name."""
    return os.path.basename(str(cwd or "").rstrip("\\/")) or sid[:8]


def pick_name(own="", claude="", offered="", folder=""):
    """A session's one name. Everything that shows or carries a name goes by this order: the name you gave it
    (/rename, --name, /park), the title Claude Code made by itself, the name it was offered under (its conversation
    is not here), the folder's name."""
    return own or claude or offered or folder


def transcript_facts(file):
    """(the latest title you gave it, the first cwd, its timestamp, the latest title Claude Code made)."""
    title, cwd, started, claude = "", "", None, ""
    try:
        with open(file, "rb") as f:
            for line in f:
                if b'-title"' not in line and (cwd or b'"cwd"' not in line):
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(o, dict):
                    continue
                if o.get("type") == "custom-title" and o.get("customTitle"):
                    title = o["customTitle"]
                if o.get("type") == "ai-title" and isinstance(o.get("aiTitle"), str):
                    claude = o["aiTitle"] or claude
                if not cwd and o.get("cwd"):
                    cwd, started = o["cwd"], parse_time(o.get("timestamp"))
    except OSError:
        pass
    return title, cwd, started, claude


def row_of(claude, sid):
    """The session's row as the profile folder claude records it, or None; no transcript is read."""
    events, intents = (read_jsonl(os.path.join(claude, f))[0]
                       for f in ("session-events.jsonl", "session-intent.jsonl"))
    return fold(events, intents, alive=lambda p, s: None, titles=lambda f: "").get(sid)


def shown_name(claude, sid, transcript, cwd):
    """The name of the session's row, from the profile folder claude and its transcript."""
    r = row_of(claude, sid)
    cwd = r["cwd"] if r and r["cwd"] else cwd
    marked = r["name"] if r and r["name"] != folder_name(r["cwd"], sid) else ""
    own, _, _, made = transcript_facts(transcript)
    return pick_name(own or marked, made, folder=folder_name(cwd, sid))


def strip_done(name):
    while name.lower().startswith("done - "):
        name = name[7:]
    return name


def session_name(tr):
    """(name without "Done - ", folder): the session's title (pick_name), else <folder>-YYMMDD."""
    title, cwd, started, claude = transcript_facts(tr) if tr else ("", "", None, "")
    cwd = cwd or os.getcwd()
    name = strip_done(pick_name(title, claude))
    if name:
        return name, cwd
    folder = os.path.basename(cwd.replace("\\", "/").rstrip("/")) or "session"
    return folder + "-" + (started or now_local()).astimezone().strftime("%y%m%d"), cwd


def own_file_name(name, sid):
    slug = re.sub(r"[^a-z0-9]+", "-", strip_done(name).lower()).strip("-")
    if len(slug) > 30:
        slug = slug[:30].strip("-")
    return f"HANDOFF-{slug}-{sid[:8]}.md" if slug else f"HANDOFF-{sid[:8]}.md"


def parse_owner(lines):
    """(id, name, found) from an Owner line among the first 5 non-empty lines. An Owner line that does not
    parse gives ("", "unreadable Owner line", True): such a file is never taken over."""
    seen = 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        seen += 1
        if seen > 5:
            break
        if not line.lower().startswith("owner:"):
            continue
        m = _OWNER_ANY.match(line)
        return (m.group(1).lower(), m.group(2), True) if m else ("", "unreadable Owner line", True)
    return "", "", False


def last_mark(intents, sid):
    out = ""
    for i in intents:
        if str(i.get("session_id") or "").lower() == sid:
            t = parse_time(i.get("at"))
            out = f"{i.get('intent')} {t.astimezone().strftime('%Y-%m-%d %H:%M') if t else i.get('at')}"
    return out


def _read_lines(file):
    try:
        with open(file, encoding="utf-8", errors="replace") as f:
            return [line.rstrip("\r\n") for line in f]
    except OSError:
        return None


def _modified(file):
    try:
        return dt.datetime.fromtimestamp(os.stat(file).st_mtime).strftime("%Y-%m-%d %H:%M")
    except OSError:
        return ""


def session_status(d):
    sid = (os.environ.get("CLAUDE_CODE_SESSION_ID") or "").lower()
    me = None
    moved = read_switches()[0]
    # after a move between profiles the HANDOFF still names the old ID: it is this session's
    mine = switched_from(sid, moved)
    if sid:
        name, _ = session_name(find_transcript(sid))
        name = switch_name(sid, name, moved)
        me = {"id": sid, "name": name, "owner_line": f"Owner: {sid} ({name})", "own_file": own_file_name(name, sid)}
    out = {"self": me, "root": d, "git": None, "handoffs": [], "learn": {"exists": False},
           "claude_md": {"exists": False}}
    top = _git(d, "rev-parse", "--show-toplevel")
    if top:
        out["root"] = os.path.normpath(top)
        porcelain = _git(out["root"], "status", "--porcelain") or ""
        unpushed = _git(out["root"], "rev-list", "--count", "@{u}..HEAD")
        out["git"] = {"branch": _git(out["root"], "branch", "--show-current") or "",
                      "uncommitted": len(porcelain.splitlines()),
                      "unpushed": int(unpushed) if unpushed and unpushed.isdigit() else -1}
    root, intents = out["root"], None
    try:
        names = sorted(os.listdir(root))
    except OSError:
        names = []
    for n in names:
        p = os.path.join(root, n)
        if not n.lower().startswith("handoff") or not n.lower().endswith(".md") or os.path.isdir(p):
            continue
        lines = _read_lines(p) or []
        h = {"file": n, "modified": _modified(p), "branch_line": "",
             "next_steps": len(section_items(lines, "next step")),
             "open_questions": len(section_items(lines, "open question")), "owner": "none"}
        oid, oname, found = parse_owner(lines)
        if found:
            h.update(owner_id=oid, owner_name=oname, owner="other")
            if me and oid and oid in mine:
                h["owner"] = "self"
            elif oid:
                if intents is None:
                    intents = read_jsonl(path("session-intent.jsonl"))[0]
                h["owner_last_mark"] = last_mark(intents, oid)
        for line in lines:
            if line.strip().lower().startswith("owner:"):
                continue
            if "branch" in line.lower():
                b = line.strip()
                h["branch_line"] = b if len(b) <= 120 else b[:119] + "~"
                break
        out["handoffs"].append(h)
    out["handoffs"].sort(key=lambda h: h["modified"], reverse=True)
    lines = _read_lines(os.path.join(root, "LEARN.md"))
    if lines is not None:
        out["learn"] = {"exists": True, "modified": _modified(os.path.join(root, "LEARN.md")),
                        "entries": sum(1 for x in lines if x.startswith("## ")), "lines": len(lines)}
    lines = _read_lines(os.path.join(root, "CLAUDE.md"))
    if lines is not None:
        tracked = bool(top) and _git(root, "ls-files", "--error-unmatch", "CLAUDE.md") is not None
        out["claude_md"] = {"exists": True, "modified": _modified(os.path.join(root, "CLAUDE.md")),
                            "tracked": tracked, "imports_learn": any(x.strip() == "@LEARN.md" for x in lines)}
    return out


def cmd_status():
    print(json.dumps(session_status(os.getcwd()), indent=2, ensure_ascii=False))
    return 0


def cmd_mark(args):
    """mark park|done: rename this session (done: "Done - <name>") and append the intent line. Exit code 0
    always: a non-zero exit stops the slash command before Claude can explain the ERROR line."""
    intent = args[0] if len(args) == 1 else ""
    if intent not in ("park", "done"):
        print("usage: tracker.py mark park|done")
        return 0
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    if not sid:
        print("ERROR: CLAUDE_CODE_SESSION_ID is not set, so this session cannot be identified. Nothing changed.")
        return 0
    tr = find_transcript(sid)
    for _ in range(6):  # /park as the first message can come before the transcript exists
        if tr:
            break
        time.sleep(0.5)
        tr = find_transcript(sid)
    name, cwd = session_name(tr)
    name = switch_name(sid, name)
    new = "Done - " + name if intent == "done" else name
    note = ""
    try:
        if tr:  # what /rename writes: the resume list title and the prompt bar name
            append_json(tr, {"type": "custom-title", "customTitle": new, "sessionId": sid})
            append_json(tr, {"type": "agent-name", "agentName": new, "sessionId": sid})
        else:
            note = " (rename skipped: session file not written yet; run the command again after one message)"
    except OSError as e:
        print(f"ERROR: could not write the transcript: {e}. Nothing changed.")
        return 0
    at = stamp()
    try:
        append_json(path("session-intent.jsonl"), {"at": at, "session_id": sid, "intent": intent, "name": new,
                                                   "cwd": cwd})
    except OSError as e:
        print(f"ERROR: session renamed but intent not recorded: {e}")
        return 0
    word = "DONE. Session renamed to" if intent == "done" else "PARKED. Session name is"
    print(f'Marked {word} "{new}". Session ID {sid}. Folder {cwd}. At {at}{note}')
    return 0


# ---------------------------------------------------------------- pins, hides and comments from the commands

# one line per change: {"at", "id", "key", "mark": "pin"|"hide", "on": true}, the same with "on": false and "undoes"
# (the ids of the lines it takes back), a comment, or {"taken": comment id}
MARKS_FILE = "session-marks.jsonl"
MAX_NOTE = 2000                      # characters of a comment, as on the page
_wsl_marks = []                      # the WSL user's lines as last read, for a send that must not start WSL
_wsl_bad = []     # why WSL's marks file could not be read, the last time it was tried; empty when it could
_wsl_seen = []    # the WSL folder whose marks _wsl_marks holds: none until this process read them once


def wsl_marks_known(cfg=None):
    """Whether "no hide in WSL" can be told from "WSL's hides were not read": WSL is not set up, or its marks file was
    read in this run and the last try did not fail. Reads nothing of WSL."""
    cfg = cfg or wsl_config()
    return not cfg or _wsl_seen == [cfg["home"]] and not _wsl_bad


def _marks_lines(file, bad=None):
    """The lines of one marks file; none when there is no file. Any other failure to read it raises OSError, also
    a line that is not one of ours: a hide that cannot be read must not be taken for no hide. bad: a list that gets
    such lines as text instead."""
    out = []
    try:
        with open(file, "rb") as f:
            for n, line in enumerate(f, 1):
                if not line.strip():
                    continue
                try:
                    v = json.loads(line)
                except (ValueError, RecursionError):
                    v = None
                if not isinstance(v, dict) or "key" in v and "comment" not in v and not (
                        v.get("mark") in ("pin", "hide") and isinstance(v.get("on"), bool)
                        and isinstance(v["key"], str) and v["key"]):   # also a cut line closed by hand
                    e = (f"line {n} of {file} is damaged (or the file is not UTF-8): delete the line, then hide or pin "
                         "that session again")
                    if bad is None:
                        raise OSError(e)
                    bad.append(e)
                    continue
                out.append(v)
    except FileNotFoundError:
        pass
    return out


def _mark_time(v):
    try:
        at = parse_time(str(v.get("at") or ""))
        return at.timestamp() if at else 0
    except (ValueError, OverflowError, OSError):
        return 0


def read_marks(wsl=True, missed=None, bad=None, sources=None, cfg=None):
    """Every marks line of this machine (each profile folder and the WSL user), oldest first. wsl=False does not
    touch WSL and uses the lines read last. Raises OSError when a Windows file is there but cannot be read, or has a
    damaged line. bad: a list, for this computer's own page: it gets the damaged lines as text and the other lines are
    used. missed: a list that gets "wsl" when WSL's hides are not known: it is off, or its file could not be read the
    last time it was tried. sources, cfg: profiles()[0] and wsl_config() of the caller.
    What leaves this computer goes through may_leave, never through this alone."""
    sources = profiles()[0] if sources is None else sources
    cfg = cfg or wsl_config()
    folders = []
    for d in [default_home(), home()] + [s["dir"] for s in sources]:
        if norm(d) not in [norm(x) for x in folders]:
            folders.append(d)
    lines = [v for d in folders for v in _marks_lines(os.path.join(d, MARKS_FILE), bad)]
    got = None
    if cfg and wsl:
        file, here = os.path.join(cfg["home"], MARKS_FILE), []
        try:   # with WSL off, opening the file says "not found", as if there were no hides; listing its folder fails
            with timed("wsl"):
                there = MARKS_FILE in os.listdir(cfg["home"])
        except OSError:
            if missed is not None:
                missed.append("wsl")
        else:
            try:
                with timed("wsl"):
                    got = _marks_lines(file, here) if there else []
                    if there and not got:
                        os.stat(file)   # WSL went off after the listing
            except OSError as e:
                got, here = None, [str(e)]
            _wsl_bad[:] = here
            if not here:
                _wsl_marks[:] = got
                _wsl_seen[:] = [cfg["home"]]
    if cfg and _wsl_bad:
        if bad is not None:
            bad += _wsl_bad
        if missed is not None:
            missed.append("wsl")
    return sorted(lines + (_wsl_marks if got is None else got), key=_mark_time)


# ---------------------------------------------------------------- moves between profiles (what every reader needs)

# Written by tracker_switch, which the single-file WSL copy does not have; read here, by the list, by may_leave and by
# session_status. {"switches": [record, ...]}, oldest first.
SWITCH_FILE = "session-switches.json"
SWITCH_MAX = 8 * 1024 ** 2
SWITCH_STATES = ("wait", "work", "ready", "done", "refused", "back")
SWITCH_TEXTS = ("key", "id", "from", "from_dir", "to", "to_dir", "project", "cwd", "name", "raw", "state",
                "copied_at", "copy", "new_id", "sha256")
SWITCH_LISTS = ("ids", "hide_ids", "before", "carried", "problems")
# what Claude Code puts after the name of the session it makes from a copy; the name itself is the first message of the
# chat, also when the old session had another name
_BRANCH = re.compile(r" \(Branch(?: \d+)?\)\Z")
_SWITCH_ID = re.compile(r"[A-Za-z0-9-]{1,100}\Z")


def project_key(path):
    """The name of a folder's project folder in Claude Code: every character that is not a letter or digit as "-"
    (seen in trial T2)."""
    return "".join(c if c.isascii() and c.isalnum() else "-" * (2 if ord(c) > 0xFFFF else 1) for c in path)


def _switch_usable(v):
    return (isinstance(v, dict) and all(isinstance(v.get(k), str) for k in SWITCH_TEXTS)
            and all(isinstance(v.get(k), list) and all(isinstance(x, str) for x in v[k]) for k in SWITCH_LISTS)
            and v["state"] in SWITCH_STATES and bool(_SWITCH_ID.match(v["id"]))
            and (not v["new_id"] or bool(_SWITCH_ID.match(v["new_id"])))
            and type(v.get("pressed")) in (int, float) and math.isfinite(v["pressed"])
            and type(v.get("size")) is int and isinstance(v.get("memory"), bool)
            and isinstance(v.get("forks", []), list) and all(isinstance(x, str) for x in v.get("forks", [])))


def read_switches():
    """(records, problem). No file: none. Anything else that keeps the file from being read is a problem, never "no
    moves": what may leave this computer depends on it."""
    damaged = f"{SWITCH_FILE} is damaged or cannot be read"
    for left in range(_IO_TRIES - 1, -1, -1):
        try:
            with open(shared_path(SWITCH_FILE), "rb") as f:
                found = json.loads(f.read(SWITCH_MAX))["switches"]
            break
        except FileNotFoundError:
            return [], ""
        except PermissionError:   # a writer is replacing it (Windows)
            if not left:
                return [], damaged
            time.sleep(_IO_WAIT)
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            return [], damaged
    if not isinstance(found, list) or not all(map(_switch_usable, found)):
        return [], damaged
    for x in switch_labels(found):
        settle_switch(x)
    return found, ""


def switch_labels(records):
    """The records with the profile labels as they are now: one renamed since the press is known by its folder."""
    if records:
        labels = {norm(p["dir"]): p["label"] for p in profiles()[0] if p["label"]}
        for x in records:
            for side in ("from", "to"):
                x[side] = labels.get(norm(x[side + "_dir"]), x[side])
    return records


def switch_copy(x):
    """Where the copy of switch x in the other profile is, or would be."""
    return os.path.join(x["to_dir"], "projects", x["project"], x["id"] + ".jsonl")


def typed_in_copy(x):
    """Whether a message was typed in the copy: it is then a session of its own under the old ID."""
    typed, pending = "", ""
    try:
        with open(switch_copy(x), "rb") as f:
            f.seek(x["size"])
            for line in f:
                typed, pending = _typed_step(line, typed, pending)
                if typed:
                    return True
    except OSError:
        pass
    return False


def switch_uncarried(x):
    """The move x has reached the other profile and whether its new session is to be hidden is not settled yet."""
    return bool(x["copied_at"]) and "hide" not in x["carried"] \
        and (x["copy"] == "there" or bool(x["new_id"]) or bool(x.get("forks")))


def switch_active(x):
    """Whether the move x still stands in the way of another one. One that only waits for WSL's marks does not: its hide
    counts anyway (switch_origins), and there would be nothing to finish or stop."""
    return x["state"] in ("wait", "work", "ready") \
        or x["state"] == "done" and "hide" not in x["carried"] and wsl_marks_known()


def may_be_fork(row, x, dirs):
    """Whether the row could be a session Claude Code made from the copy of switch x that is not known yet: in its
    target folder and project, not there before the copy, and started after it. What is not known about a row counts
    for "could be". For switch_origins; the row and dirs as there."""
    folder = row.get("source_dir") or (dirs or {}).get(row.get("profile") or "")
    if row.get("host") == "wsl" or not folder or norm(folder) != norm(x["to_dir"]) \
            or {row.get("id"), *earlier_ids(row)} & set(x["before"]):
        return False
    project = row.get("project") or row.get("cwd") and project_key(str(row["cwd"]))
    if project and project.casefold() != x["project"].casefold():
        return False
    # the first start, where it is known: an older session that was resumed after the copy did not come from it
    start, copied = row.get("first") or row.get("start"), parse_time(x["copied_at"])
    start = parse_time(start) if isinstance(start, str) else start
    return not start or not copied or start >= copied - dt.timedelta(seconds=2)   # times are cut to whole seconds


def switch_origins(row, records, dirs=None):
    """The moves between profiles the row descends from, or may: [(record, sure)], back along every move. The one
    answer to this, for what may leave this computer and for Move out.
    row: "id", the earlier IDs it goes by ("prev", "after", "earlier"), "source_dir" (or "profile" with dirs:
    {label: folder}), "host", "cwd" or "project", "first" or "start"; what is not known may be left out.
    sure: its new session is known, or it is what the target holds under the old ID; else it may be a session made
    from a copy whose new session is not known."""
    found, todo = {}, [(row, True)]
    while todo:
        r, before = todo.pop()
        if r.get("host") == "wsl":
            continue
        ids = {r.get("id"), *earlier_ids(r)}
        folder = r.get("source_dir") or (dirs or {}).get(r.get("profile") or "")
        for n, x in enumerate(records):
            if not x["copied_at"]:
                continue
            if x["new_id"] and x["new_id"] != x["id"] and x["new_id"] in ids or ids.intersection(x.get("forks") or ()) \
                    or folder and x["id"] in ids and norm(folder) == norm(x["to_dir"]):
                sure = before
            elif not x["new_id"] and x["copy"] == "there" and may_be_fork(r, x, dirs):
                sure = False
            else:
                continue
            if n not in found or sure and not found[n][1]:
                found[n] = (x, sure)
                todo.append(({"id": x["id"], "prev": x["hide_ids"], "source_dir": x["from_dir"],
                              "project": x["project"]}, sure))
    return [found[n] for n in sorted(found)]


def hidden_source(origins, hidden):
    """Whether you hid a session one of these moves started from, under any of its IDs, whenever you did."""
    return any(f"session:{i}" in hidden for x, _ in origins for i in x["hide_ids"])


# ---- what Claude Code made from a copy

FORK_SECONDS = 10          # from the end of the resumed copy to the start of the session made from it
HEAD_LINES = 200           # lines of a transcript read to see what it was made from
HEAD_BYTES = 4 * 1024 ** 2


def transcript_head(path):
    """The first lines of a transcript, bounded; none when it cannot be read."""
    left = HEAD_BYTES
    try:
        with open(path, "rb") as f:
            for _ in range(HEAD_LINES):
                line = f.readline(left)
                left -= len(line)
                if not line:
                    return
                yield line
    except OSError:
        pass


def made_from(path, sid=""):
    """Whether the transcript says it was made from session sid, or from any session with no sid."""
    for line in transcript_head(path):
        if b'"forkedFrom"' in line:
            with contextlib.suppress(ValueError, RecursionError, AttributeError):
                got = json.loads(line).get("forkedFrom").get("sessionId")
                if got == sid or got and not sid:
                    return True
    return False


def fork_events(x):
    """{new ID: when} the target's hook lines show for the move x: the copy was resumed and, in the same process, a
    fork started."""
    copied = parse_time(x["copied_at"])
    if not copied:
        return {}
    events = read_jsonl(os.path.join(x["to_dir"], "session-events.jsonl"))[0]
    stamped = [(parse_time(e["at"]), e) for e in events if isinstance(e.get("at"), str)]
    stamped = [(at.timestamp(), e) for at, e in stamped if at and at.timestamp() >= copied.timestamp() - 2]
    out = {}
    for ended, e in stamped:
        if e.get("event") == "end" and e.get("session_id") == x["id"] and e.get("reason") == "resume":
            for started, s in stamped:
                if s.get("event") == "start" and s.get("source") == "fork" and s.get("pid") == e.get("pid") \
                        and -1 <= started - ended <= FORK_SECONDS and isinstance(s.get("session_id"), str):
                    out.setdefault(s["session_id"], started)
    return out


def made_from_copy(x, events, seen):
    """{ID: transcript} of the sessions in the target's project folder that were made from the copy of move x: named by
    the hook lines (events: fork_events(x)), or saying so themselves. Never the copy, nor one that was there before it.
    seen: {path: (size, time)} of the transcripts found to be no such session, not read again until they change."""
    out = {}
    folder = os.path.dirname(switch_copy(x))
    for path in glob.glob(os.path.join(glob.escape(folder), "*.jsonl")):
        sid = os.path.splitext(os.path.basename(path))[0]
        if sid == x["id"] or sid in x["before"] or not _SWITCH_ID.match(sid):
            continue
        with contextlib.suppress(OSError):
            stat = os.stat(path)
            as_read = (stat.st_size, stat.st_mtime_ns)
            if sid in events or seen.get(path) != as_read and made_from(path, x["id"]):
                out[sid] = path
            else:
                seen[path] = as_read
    return out


def switch_forks(x, new_id, seen):
    """The sessions made from the copy of move x besides its new session new_id: those noted already and those there
    are now, also one the hook lines show that has no conversation yet. For x["forks"] (switch_origins)."""
    events = fork_events(x)
    made = set(events) | set(made_from_copy(x, events, seen))
    return sorted(set(x.get("forks") or ()) | made - {x["id"], new_id, *x["before"]})


def settle_switch(x):
    """A move that is over with nothing of its copy there any more: what was made from the copy is noted ("forks") and
    no other session counts as maybe made from it. True when the record changed."""
    if x["state"] not in ("refused", "back") or x["copy"] != "there" or not os.path.isdir(x["to_dir"]):
        return False
    dest = switch_copy(x)
    if os.path.lexists(dest) or os.path.lexists(os.path.splitext(dest)[0]):
        return False
    x.update(forks=switch_forks(x, x["new_id"], {}), copy="away", before=[])
    return True


def switch_name(sid, name, records=None):
    """The name to show: the session Claude Code made from a copy gets a name of its own making that ends in "(Branch)",
    which is shown as the old name. A name given later stays. name may come with or without a leading "Done - ": it goes
    back the same way."""
    for x in read_switches()[0] if records is None else records:
        if x["new_id"] == sid and x["name"]:
            bare, old = strip_done(name), strip_done(x["name"])
            if _BRANCH.search(bare):
                return name[:len(name) - len(bare)] + old
    return name


def switch_role(row, records):
    """What a listed session is after the moves between profiles: (role, record). The one answer to this, for the rows
    of the page, the text list and what leaves this computer, and for the refusals of Move out and Move to.
    "waiting": copied to another profile and not accepted there; "moved": it goes on there; "used": the same, but it
    runs or was started here since the copy, so it is usable here too; "" (with None): an ordinary row.
    row: one of collect() or of the page: "id", "profile", "owned" or "prev", "state", "start", "host"."""
    if row.get("host") == "wsl":
        return "", None
    ids = {row.get("id"), *(row["owned"] if "owned" in row else row.get("prev") or ())}
    mine = [x for x in records if x["id"] in ids and x["from"] == row.get("profile") and x["copied_at"]
            and x["state"] in ("ready", "done")]
    # with the other profile gone from the settings, or its folder gone, nothing is listed there: this row is the one
    # left to use
    if not mine or not os.path.isdir(mine[-1]["to_dir"]) \
            or norm(mine[-1]["to_dir"]) not in {norm(p["dir"]) for p in profiles()[0]}:
        return "", None
    x, start = mine[-1], row.get("start")
    start = parse_time(start) if isinstance(start, str) else start
    copied = parse_time(x["copied_at"])
    if row.get("state") == "running" or start and copied and start > copied:
        return "used", x
    return "waiting" if x["state"] == "ready" else "moved", x


def switch_refusal(row, records):
    """Why a row is not moved out, or on, after a move to another profile: the one line the page and the terminal say;
    "" when nothing stands in the way."""
    role, x = switch_role(row, records)
    if role == "waiting":
        return f"it waits to be accepted in {x['to']}: take it back first"
    return f"it moved to {x['to']}: use its row there" if role == "moved" else ""


def switched_from(sid, records):
    """sid and every ID it went by in the profiles it was moved from (never the other way round)."""
    out = {sid}
    while True:
        more = {x["id"] for x in records if x["state"] == "done" and x["new_id"] in out} - out
        if not more:
            return out
        out |= more


def may_leave(groups, wsl=True):
    """The one check for everything that leaves this computer (a send, this hub's own block on /all, Claude's answers,
    the phone view). Call it after the rows were read, so a hide made meanwhile counts. groups: {name: [rows]}.
    Returns (groups that may leave, groups you hid, problem, unsure). problem: the marks cannot be read, so nothing
    may leave. Rows whose hides are not known are left out: WSL's when it is off, no longer set up or its file cannot
    be read, those of a profile that is not in the settings now, and what goes on from a move between profiles whose
    hide is not settled while WSL's marks are not known.
    unsure: "wsl" (some hides are not known), "hidden" (you hid something) or "": when not "", what was kept or drawn
    earlier may show a hidden session."""
    missed, none = [], {g: [] for g in groups}
    sources, cfg = profiles()[0], wsl_config()   # read once: the files can change between two reads
    # before the marks: a move between profiles that says its hide is written must find it there
    switches, unreadable = read_switches()
    try:
        hidden = set(mark_state(read_marks(wsl, missed, None, sources, cfg))["hide"])
    except OSError as e:
        return none, dict(none), str(e), "hidden"
    # a profile folder on a drive that went away reads as "no hides"
    labels = {""} | {s["label"] for s in sources if os.path.isdir(s["dir"])}
    dirs = {s["label"]: s["dir"] for s in sources}
    no_wsl = bool(missed) or not cfg
    # a session copied from WSL to Windows has its id on both sides, and the hide may be in WSL's file only
    both = {i for rows in groups.values() for r in rows if r.get("host") == "wsl"
            for i in [r.get("id")] + earlier_ids(r)} if no_wsl else set()
    unsettled = cfg and ("wsl" in missed or not wsl_marks_known(cfg)) and any(map(switch_uncarried, switches))

    def known(r):
        # with the moves between profiles unread, a row of a profile may be the new ID of a session you hid
        return not (no_wsl and r.get("host") == "wsl") and (r.get("profile") or "") in labels \
            and not both.intersection([r.get("id")] + earlier_ids(r)) \
            and not (unreadable and hidden and r.get("host") != "wsl" and r.get("profile")) \
            and not (unsettled and any(switch_uncarried(x) for x, _ in switch_origins(r, switches, dirs)))

    # a hide on the session a move started from counts for what goes on from it; no walk when there is none
    sourced = any(hidden_source([(x, True)], hidden) for x in switches if x["copied_at"])

    def out(r):
        return is_hidden_row(r, hidden) or sourced and hidden_source(switch_origins(r, switches, dirs), hidden)
    count = sum(map(len, groups.values()))
    groups = {g: [r for r in rows if known(r)] for g, rows in groups.items()}
    if sum(map(len, groups.values())) < count:
        missed.append("rows")
    return ({g: [r for r in rows if not out(r)] for g, rows in groups.items()},
            {g: [r for r in rows if out(r)] for g, rows in groups.items()}, "",
            "wsl" if missed else "hidden" if hidden else "")


def _mark_id(v):
    return str(v.get("id") or v.get("at") or "")


def mark_state(lines):
    """{"pin": [row keys], "hide": [row keys]} in force, the newest change last. An "off" line takes back the lines it
    names, not all older ones: WSL's clock can differ from Windows', so a time does not say what came first. Only a
    line without "undoes" (written before v3.1.0) goes by time."""
    on = {m: {k: True for k in d} for m, d in _marks_on(lines).items()}
    return {m: list(d) for m, d in on.items()}


def _marks_on(lines):
    """{"pin"|"hide": {row key: [ids of its lines in force]}}, the newest change last."""
    rows = [v for v in lines if v.get("mark") in ("pin", "hide") and isinstance(v.get("key"), str) and v["key"]]
    gone = {(v["mark"], v["key"], i) for v in rows if v.get("on") is not True and isinstance(v.get("undoes"), list)
            for i in v["undoes"] if isinstance(i, str)}
    on = {"pin": {}, "hide": {}}
    for v in rows:
        d, k = on[v["mark"]], v["key"]
        if v.get("on") is True:
            if (v["mark"], k, _mark_id(v)) not in gone:
                d[k] = d.pop(k, []) + [_mark_id(v)]
        elif not isinstance(v.get("undoes"), list):
            d.pop(k, None)
    return on


def mark_line(mark, key, on, lines=()):
    """A new line for the marks file. lines: what is there now, for on=False."""
    v = {"at": stamp(), "id": os.urandom(8).hex(), "key": key, "mark": mark, "on": on}
    return v if on else dict(v, undoes=_marks_on(lines)[mark].get(key, []))


def is_hidden_row(row, hidden):
    """Whether a session row is hidden by you: under its id, or any id it had before /clear, also one that was resumed
    as a row of its own. A page item has those as "earlier", a row of collect() as "prev" and "after"."""
    return any(f"session:{i}" in hidden for i in [row.get("id")] + earlier_ids(row))


def earlier_ids(row):
    return list(row.get("earlier") or []) + list(row.get("prev") or []) + list(row.get("after") or [])


def parse_note(command, text):
    """(mark, comment) of the arguments of /park or /close: [anyway] (close only) [pin|hide]
    [HANDOFF*.md] (park only) [comment]. mark is "pin", "hide" or ""."""
    rest = text.strip()

    def take(wanted):
        nonlocal rest
        words = rest.split(None, 1)
        if words and wanted(words[0]):
            rest = words[1] if len(words) > 1 else ""
            return words[0]
        return ""
    if command == "close":
        take(lambda w: w.lower() == "anyway")
    mark = take(lambda w: w.lower() in ("pin", "hide")).lower()
    if command == "park":
        take(lambda w: re.fullmatch(r"HANDOFF[\w.-]*\.md", w, re.IGNORECASE) is not None)
    return mark, rest.strip()


def cmd_note(args):
    """note park|close: record the pin, hide and comment given to /park or /close. The arguments come on standard
    input, never on the command line. Exit code 0 always, as for mark."""
    if len(args) != 1 or args[0] not in ("park", "close"):
        print("usage: tracker.py note park|close   (the arguments of the command on standard input)")
        return 0
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    if not sid:
        print("ERROR: CLAUDE_CODE_SESSION_ID is not set, so this session cannot be identified. Nothing noted.")
        return 0
    mark, comment = parse_note(args[0], sys.stdin.buffer.read().decode("utf-8-sig", "replace"))
    base = {"at": stamp(), "key": f"session:{sid}"}
    said = []
    try:
        if mark:
            append_json(path(MARKS_FILE), mark_line(mark, base["key"], True))
            said.append("pinned" if mark == "pin" else "hidden")
        if len(comment) > MAX_NOTE:
            said.append(f"comment NOT saved: longer than {MAX_NOTE} characters")
        elif comment:
            append_json(path(MARKS_FILE), dict(base, comment=comment, id=os.urandom(8).hex()))
            said.append("comment saved")
    except OSError as e:
        print(f"ERROR: not noted: {e}")
        return 0
    print("Page: " + (", ".join(said) if said else "nothing to note"))
    return 0


def cmd_intents():
    latest = {}
    for i in read_jsonl(path("session-intent.jsonl"))[0]:
        if isinstance(i, dict) and i.get("session_id"):
            latest[i["session_id"]] = i
    out = []
    for i in latest.values():
        row = {k: i.get(k, "") for k in ("at", "session_id", "intent", "name", "cwd")}
        if not row["cwd"]:
            tr = find_transcript(row["session_id"])
            row["cwd"] = transcript_facts(tr)[1] if tr else ""
        out.append(row)
    out.sort(key=lambda r: parse_time(r["at"]) or dt.datetime.min.replace(tzinfo=dt.timezone.utc), reverse=True)
    for r in out:
        print(json.dumps(r, ensure_ascii=False, separators=(",", ":")))
    if not out:
        print("NO_INTENTS")
    return 0


def cmd_exclude(names):
    """exclude <file>...: add each name to the repo's .git/info/exclude unless listed (Claude's file tools
    treat .git/ as protected)."""
    d = os.getcwd()
    top = _git(d, "rev-parse", "--show-toplevel")
    if not top:
        print("SKIPPED: not a git repo")
        return 0
    git_dir = _git(top, "rev-parse", "--git-common-dir")  # a worktree's own git dir has no info/exclude git reads
    if not git_dir:
        print("ERROR: git rev-parse --git-common-dir failed")
        return 0
    file = os.path.join(git_dir if os.path.isabs(git_dir) else os.path.join(top, git_dir), "info", "exclude")
    have = {x.strip() for x in (_read_lines(file) or [])}
    add = []
    for n in names:
        n = n.strip().replace("\\", "/")
        if n and n not in have and "/" + n not in have:
            add.append(n)
            have.add(n)
    if not add:
        print("OK: already excluded")
        return 0
    try:
        os.makedirs(os.path.dirname(file), exist_ok=True)
        prefix = ""
        if os.path.isfile(file) and os.path.getsize(file):
            with open(file, "rb") as f:
                f.seek(-1, 2)
                prefix = "" if f.read(1) == b"\n" else "\n"
        with open(file, "a", encoding="utf-8", newline="\n") as f:
            f.write(prefix + "\n".join(add) + "\n")
    except OSError as e:
        print(f"ERROR: {e}")
        return 0
    print("OK: excluded " + ", ".join(add))
    return 0


# ---------------------------------------------------------------- HANDOFF

_HEADING = re.compile(r"^(#+)\s")
_ITEM = re.compile(r"^\s*([-*]|\d+\.)\s+")
_TOP_ITEM = re.compile(r"^([-*]|\d+\.)\s+(.*)")
_NONE = re.compile(r"(?i)^\s*([-*]|\d+\.)\s+(none|nothing|n/a)\b")
# A finished item left in the list. At the start: "Done 2026-12-08: ...", "Done: ...", "Done.", "Done - ...",
# "**Done** ..." (bold or italic, any text after), "[x] ...", or a check mark; the whole item struck out
# ("~~...~~"); or "(done)" or a check mark at the end. A plain "Done" must be a marker (followed by ":", ".", a date,
# "- " or nothing), so "Done criteria for X" and "Done 2 of 5" stay open.
_CHECK = "✅✔✓☑"
_DONE_HEAD = re.compile(r"(?i)^\s*([-*]|\d+\.)\s+(?:\*{1,2}|_{1,2})?\s*(?:\[x\]|[" + _CHECK + r"]"
                        r"|(?P<em>\*{1,2}|_{1,2})done(?P=em)"
                        r"|done\b(?=\s*(?:\*{1,2}|_{1,2})?\s*(?:[:.—–]|\(?\d{4}-\d{2}|-\s|$)))")
_DONE_STRUCK = re.compile(r"^\s*([-*]|\d+\.)\s+~~.*~~\s*$")
_DONE_TAIL = re.compile(r"(?i)(\(done\)|[" + _CHECK + r"]\ufe0f?)\s*$")
_DONE_HEADING = re.compile(r"(?i)^#+\s*(done|completed|finished)(\s+(items|steps|work|tasks))?\s*:?\s*$")
_EMPTY_BOX = re.compile(r"^\s*([-*]|\d+\.)\s+\[ \]\s*$")
_OPEN_BOX = re.compile(r"^\[ \]\s*")


def is_done(line):
    return bool(_DONE_HEAD.match(line) or _DONE_STRUCK.match(line) or _DONE_TAIL.search(line))
_OWNER = re.compile(r"^Owner: ([0-9a-fA-F-]{36}) \((.*)\)\s*$")


def section_items(lines, pat):
    """Same rule as status: list items under the first heading containing pat, without finished ones (_DONE)."""
    pat, inside, found, level, items = pat.lower(), False, False, 0, []
    skip_head = None  # level of a "### Done" subheading inside the section: its items are finished
    done_indent = None  # indent of the last finished item: its deeper detail lines are finished too
    for line in lines:
        m = _HEADING.match(line)
        if m:
            done_indent = None
            if inside and len(m.group(1)) <= level:
                inside = False
            if not found and pat in line.lower():
                inside, found, level, skip_head = True, True, len(m.group(1)), None
                continue
            if inside:
                if skip_head is not None and len(m.group(1)) <= skip_head:
                    skip_head = None
                if skip_head is None and _DONE_HEADING.search(line):
                    skip_head = len(m.group(1))
            continue
        if not inside or skip_head is not None or not _ITEM.match(line):
            continue
        indent = len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())
        if done_indent is not None and indent > done_indent:
            continue
        done_indent = None
        if is_done(line):
            done_indent = indent
        elif not _NONE.match(line) and not _EMPTY_BOX.match(line):
            items.append(line)
    return items


def _whole_item(lines, item):
    """The text of the list item `item` (one of `lines`) with the indented lines it wraps onto, as one line.
    Ends at a blank line, a sub-item, a heading, a code fence or a line that is not indented."""
    i = next(n for n, line in enumerate(lines) if line is item)
    parts = [_TOP_ITEM.match(item).group(2).strip()]
    for line in lines[i + 1:]:
        text = line.strip()
        if not text or not line[0].isspace() or _ITEM.match(line) or text.startswith(("```", "~~~")):
            break
        parts.append(text)
    return _OPEN_BOX.sub("", " ".join(parts))


def _handoff_files(cwd):
    """[(file, owner ID in lower case, lines)] of the HANDOFF*.md in cwd that have an Owner line, by file name."""
    out = []
    if not cwd or not os.path.isdir(cwd):
        return out
    for f in sorted(glob.glob(os.path.join(cwd, "*.md"))):
        if not os.path.basename(f).lower().startswith("handoff"):
            continue
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        m = _OWNER.match(lines[0]) if lines else None
        if m:
            out.append((f, m.group(1).lower(), lines))
    return out


def handoff_for(cwd, sids, memo=None):
    """The HANDOFF*.md in cwd whose Owner line names one of sids: (file, next step, pending). memo: a dict that
    keeps each folder's files for the other rows of one collect."""
    files = memo.get(cwd) if memo is not None else None
    if files is None:
        files = _handoff_files(cwd)
        if memo is not None:
            memo[cwd] = files
    sids = {s.lower() for s in sids}
    for f, owner, lines in files:
        if owner not in sids:
            continue
        steps = section_items(lines, "next step")
        questions = section_items(lines, "open question")
        first = next((_whole_item(lines, s) for s in steps if _TOP_ITEM.match(s)), "")
        return {"file": f, "next": first, "pending": len(steps) + len(questions)}
    return None


# ---------------------------------------------------------------- fold

def transcript_title(file):
    """A transcript's title, or '': pick_name of transcript_names."""
    return pick_name(*transcript_names(file))


def transcript_names(file):
    """(the latest title you gave it (/rename or -n), the latest title Claude Code made), "" for none. When the file
    cannot be read (Claude Code deleted the conversation, WSL is off) or still waits for the background reader: the
    titles last read, if any."""
    if not file:
        return "", ""
    try:
        state = _transcript_state(file)
    except (OSError, TypeError, ValueError):
        state = None
    saved = [state] if state else _saved_states("", _sid_of(file)) if isinstance(file, str) else []
    return tuple(next((s[k] for s in reversed(saved) if s.get(k)), "") for k in ("title", "ai"))


def blank_rec(sid):
    return {"id": sid, "cwd": "", "pid": 0, "entrypoint": "", "name": "", "transcript": "", "first": None,
            "start": None, "end": None, "end_reason": "", "intent": "", "intent_at": None,
            "intent_name": "", "name_at": None, "names": [], "prev": [], "hidden": False,
            "marks": [], "starts": [], "links": [], "host": "", "hooked": False, "arrived": None}


def fold(events, intents, alive=claude_alive, now=None, titles=transcript_title):
    """Build one record per session from the event and intent lines."""
    now = now or now_local()
    s, drifted = {}, {}

    def rec(sid):
        return s.setdefault(sid, blank_rec(sid))

    for e in sorted(events, key=lambda e: parse_time(e.get("at")) or now):
        sid, t = e.get("session_id"), parse_time(e.get("at"))
        if not sid or not t:
            continue
        r = rec(sid)
        # Only a real start names the session's folder; a `cd` inside the session shifts the
        # cwd that end, compact and clear events report.
        if e.get("cwd"):
            if e.get("event") == "start" and e.get("source") in ("startup", "resume", "moved"):
                r["cwd"] = e["cwd"]
            else:
                drifted.setdefault(sid, e["cwd"])
        if e.get("host"):
            r["host"] = e["host"]
        if e.get("event") == "start":
            r["hooked"] = True   # the hook wrote a start line: without one and without a transcript it is no session
            r["first"] = r["first"] or t
            r["start"], r["pid"] = t, e.get("pid") or 0
            r["entrypoint"] = e.get("entrypoint") or r["entrypoint"]
            r["transcript"] = e.get("transcript") or r["transcript"]
            if e.get("name"):
                r["name"], r["name_at"] = e["name"], t
                r["names"].append(e["name"])
            # moved in and not started here since: {"at", "from"}, else None
            if e.get("source") == "moved":
                r["arrived"] = {"at": t, "from": str(e.get("from") or "")[:100]}
            elif e.get("source") in ("startup", "resume", "clear"):
                r["arrived"] = None
            if e.get("source") == "clear":
                link_clear(s, r, t)
            elif e.get("source") == "moved":   # session move's arrival line (tracker_pack._list_here)
                r["moved_in"], r["hidden"] = True, False
            elif e.get("source") in ("startup", "resume"):
                r["starts"].append(t)
                r["hidden"] = False  # an ID left with /clear and resumed is a session of its own again
        elif e.get("event") == "end":
            r["end"], r["end_reason"] = t, e.get("reason", "")
            r["pid"] = r["pid"] or e.get("pid") or 0

    for i in intents:
        sid, t = i.get("session_id"), parse_time(i.get("at"))
        if not sid or not t or i.get("intent") not in ("park", "done"):
            continue
        r = rec(sid)
        r["marks"].append((t, i["intent"], i.get("name") or ""))
        if i.get("by") == "dismiss" and r["arrived"] and t >= r["arrived"]["at"]:
            r["arrived"] = None   # dealt with here
        if r["intent_at"] is None or t >= r["intent_at"]:
            r["intent"], r["intent_at"] = i["intent"], t
            r["intent_name"] = i.get("name") or ""
        if i.get("cwd") and not r["cwd"]:
            r["cwd"] = i["cwd"]

    for r in s.values():
        r["cwd"] = r["cwd"] or drifted.get(r["id"], "")
        if not r["marks"]:
            m = inherited_mark(s, r)
            if m:
                r["intent_at"], r["intent"], r["intent_name"] = m
        r["state"] = state_of(r, alive, now)
        # the newer of the /park or /close name and the name at the last start, as the title bar has it
        r["names"].append(r["intent_name"])
        if r["name_at"] and r["intent_at"] and r["name_at"] > r["intent_at"]:
            r["intent_name"] = ""
        r["name"] = r["intent_name"] or r["name"] or titles(r["transcript"]) or folder_name(r["cwd"], r["id"])
    return s


def link_clear(s, new, t):
    """/clear ends one ID and starts another in the same process; link them."""
    if not new["pid"]:
        return
    old = [o for o in s.values()
           if o is not new and not o["hidden"] and o["end_reason"] == "clear" and o["end"] and o["pid"] == new["pid"]
           and o["host"] == new["host"]
           and 0 <= (t - o["end"]).total_seconds() <= CLEAR_GAP_SECONDS]
    if old:
        o = max(old, key=lambda o: o["end"])
        o["hidden"] = True
        new["prev"] = o["prev"] + [o["id"]]
        new["links"] = o["links"] + [(o["id"], t)]
        new["cwd"] = new["cwd"] or o["cwd"]


def resumed_after(o, linked):
    """When an ID left with /clear at `linked` was resumed as a session of its own, or None."""
    return min((t for t in o["starts"] if t > linked), default=None)


def inherited_mark(s, r):
    """The park mark a session continued after /clear takes over: the newest one of the IDs before it.
    A done mark from before the /clear closed that work, not the work after it. Marks made after an
    earlier ID was resumed belong to that ID alone."""
    for sid, linked in reversed(r["links"]):
        o = s.get(sid)
        if not o:
            continue
        resumed = resumed_after(o, linked)
        marks = [m for m in o["marks"] if resumed is None or m[0] < resumed]
        if marks:
            m = max(marks, key=lambda m: m[0])
            return m if m[1] == "park" or m[0] >= linked else None
    return None


def state_of(r, alive, now):
    open_start = r["start"] and (r["end"] is None or r["end"] < r["start"])
    if open_start:
        if r.get("host"):
            live = False  # a WSL session is running only while its status file is live (merge_live)
        else:
            live = alive(r["pid"], r["start"]) if r["pid"] else None
        if live is None:
            live = (now - r["start"]).total_seconds() < NO_PID_RUNNING_HOURS * 3600
        if live:
            return "running"
    if r["intent"] == "done":
        return "done"
    if r["intent"] == "park":
        return "parked"
    return "exited" if not open_start else "crashed"


# ---------------------------------------------------------------- live status

STATUSES = ("busy", "idle", "waiting")
_last_good = {}  # status file -> last readable content, used for one unreadable read (callers with and without
                 # WSL each keep their own: the page and the notifier read at the same time)
_last_good_by = {}
_alias = {}      # session ID in a status file -> ID of the row that shows it (after /clear)
_owners = {}     # row ID -> (host, folder) of the status file behind it, set by live_status: two folders can hold one
                 # ID, and only the owner's row has that status (the MCP server)
_prev = {}       # row ID -> the IDs that row continued after /clear (its "prev"), set by collect beside _alias; a
                 # muted row stays muted after /clear (notify_wanted)


def from_ms(v):
    try:
        return dt.datetime.fromtimestamp(v / 1000, dt.timezone.utc).astimezone()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def live_sessions(alive=claude_alive, wsl=None, dirs=None):
    """Claude Code's status files of sessions whose process is running: {session id: entry}.
    wsl: wsl_config(), to read that WSL user's status files too. dirs: the profile folders to read (default
    [home()]); each entry's "dir" is the folder its file was in."""
    global _last_good
    out, good = {}, {}
    ignore = ignore_patterns()
    files = [(f, "", d) for d in ([home()] if dirs is None else dirs)
             for f in glob.glob(os.path.join(glob.escape(os.path.join(d, "sessions")), "*.json"))]
    if wsl:
        with timed("wsl"):
            files += [(f, "wsl", wsl["home"])
                      for f in glob.glob(os.path.join(glob.escape(os.path.join(wsl["home"], "sessions")), "*.json"))]
    for f, host, folder in files:
        try:
            with timed("wsl" if host else "sessions"), open(f, encoding="utf-8") as fh:
                d = good[f] = json.load(fh)
        except (OSError, ValueError):
            d = _last_good_by.get(bool(wsl), _last_good).get(f)  # half-written: last value for one read
        if not isinstance(d, dict):
            continue
        sid, pid, started = d.get("sessionId"), d.get("pid"), from_ms(d.get("startedAt"))
        if not isinstance(sid, str) or not sid or not isinstance(pid, int) or not started:
            continue
        if ignored(d.get("cwd"), ignore):
            continue
        with timed("wsl" if host else "sessions"):
            running = wsl_alive(wsl, pid, d.get("procStart")) if host else alive(pid, started)
        if running is not True:
            continue
        if sid in out and out[sid]["started"] >= started:
            continue
        kind = d.get("kind") or "interactive"
        st = d.get("status") if d.get("status") in STATUSES else None
        out[sid] = {"id": sid, "pid": pid, "started": started, "name": str(d.get("name") or ""),
                    "cwd": str(d.get("cwd") or ""), "status": st,
                    "derived": d.get("nameSource") == "derived",
                    "entrypoint": str(d.get("entrypoint") or "cli") if kind == "interactive" else str(kind),
                    "waiting_for": str(d.get("waitingFor") or "") if st == "waiting" else "",
                    "since": from_ms(d.get("statusUpdatedAt")), "host": host, "dir": folder}
    _last_good = _last_good_by[bool(wsl)] = good
    return out


def merge_live(s, live):
    """A session with a live status file is running, whatever the event lines say."""
    global _alias
    _alias = _merge_live(s, live)


def _may_go_on(o):
    """Whether a new ID in o's process can be o after /clear: o has not ended since its last start (its end_reason may
    be an earlier exit's), or /clear ended it just now."""
    if not o["end"] or o["start"] and o["start"] > o["end"]:
        return True
    return o["end_reason"] == "clear" and (now_local() - o["end"]).total_seconds() <= CLEAR_GAP_SECONDS


def _merge_live(s, live):
    """merge_live without setting _alias: returns the /clear aliases it found."""
    alias = {}
    for sid, e in live.items():
        r = s.get(sid)
        if r and r["hidden"]:  # ended by /clear, the file may still hold the old ID
            new = next((n for n in s.values() if sid in n["prev"] and n["pid"] == e["pid"]
                        and n["host"] == e.get("host", "")), None)
            if new:
                alias[sid] = new["id"]
                r = new
            else:
                r["hidden"] = False
        if not r:
            r = s[sid] = blank_rec(sid)
            r.update(cwd=e["cwd"], name=e["name"] or os.path.basename(e["cwd"].rstrip("\\/")) or sid[:8],
                     first=e["started"], host=e.get("host", ""))
            # just after /clear the status file can have the new ID before the hook wrote its start line: until then
            # a hide on the session that ran in this process counts for it (only for hides: is_hidden_row)
            r["after"] = [i for o in s.values() if o is not r and o["pid"] and o["pid"] == e["pid"]
                          and o["host"] == r["host"] and _may_go_on(o) for i in o["prev"] + [o["id"]]]
        r["cwd"] = r["cwd"] or e["cwd"]
        if e["name"] and not e["derived"]:  # what the window's title bar shows now, /rename included
            r["names"].append(r["name"])
            r["name"], r["live_name"] = e["name"], True
        r["entrypoint"] = r["entrypoint"] or e["entrypoint"]
        if r.get("state") != "running":
            if not r["start"] or (r["end"] and r["end"] >= r["start"]):
                r["start"] = e["started"]
            r["state"], r["pid"] = "running", e["pid"]
    return alias


def _profile_dirs():
    """The folders of the configured profiles, or None when none are configured (then every live call keeps
    today's arguments)."""
    sources, _ = profiles()
    if len(sources) == 1 and not sources[0]["label"]:
        return None
    return [src["dir"] for src in sources]


def _live_sessions(alive, wsl):
    """One live_sessions() call over every profile folder; dirs= only when profiles are configured."""
    dirs = _profile_dirs()
    return live_sessions(alive, wsl) if dirs is None else live_sessions(alive, wsl, dirs=dirs)


def live_status(alive=claude_alive, wsl=True):
    """What the page polls every 2 s: no event files, no HANDOFF; of transcripts only the end of an idle session's,
    and only when it changed (mark_asks). wsl=False: leave WSL alone (reading it starts WSL when it is stopped)."""
    cfg = wsl_config() if wsl else None
    live = [e for e in _live_sessions(alive, cfg).values() if e["entrypoint"] == "cli"]
    mark_asks(live, cfg)
    global _owners
    _owners = {_alias.get(e["id"], e["id"]): (e["host"], e["dir"]) for e in live}
    known = [e for e in live if e["status"]]
    return {"available": bool(known) or not live, "unknown": len(live) - len(known),
            "sessions": {_alias.get(e["id"], e["id"]): {"status": e["status"], "waitingFor": e["waiting_for"],
                                                        "asks": e["asks"],
                                                        "since": e["since"].isoformat() if e["since"] else None}
                         for e in live}}


def needs_you(alive=claude_alive, wsl=None):
    """Interactive sessions that need the user now, for the page server's notifications:
    {session id: {"pid", "name", "cwd", "host", "why", "since", "episode"}}: blocked on a permission prompt (status
    "waiting"), or idle after a reply that asks something (mark_asks). This is the one place that decides it.
    "episode" tells two questions of one session apart: the question itself, as the status file can be rewritten
    while idle (a /rename); a permission prompt has none, for the same reason. wsl: wsl_config() to include that WSL user, else None."""
    out = {}
    live = [e for e in _live_sessions(alive, wsl).values() if e["entrypoint"] == "cli"]
    mark_asks(live, wsl)
    switches = read_switches()[0]
    for e in live:
        if e["status"] == "waiting":
            why, episode = e["waiting_for"] or "waiting for you", None
        elif e["asks"]:
            why, episode = "asks: " + one_line(e["asks"], 120), "asks: " + e["asks"]
        else:
            continue
        out[e["id"]] = {"pid": e["pid"], "host": e["host"], "cwd": e["cwd"], "since": e["since"],
                        "name": switch_name(e["id"], e["name"], switches)
                                or os.path.basename(e["cwd"].rstrip("\\/")) or e["id"][:8],
                        "why": why, "episode": episode}
    return out


# ---------------------------------------------------------------- asks you (issue #14)

# A reply asks something when its last paragraph matches one of "ask_patterns" in tracker-config.json (regular
# expressions, case-insensitive, ^ and $ at each line). Without that key: the paragraph ends with "?"
# (markdown such as **...?** or `...?` allowed after it); "default" in the list stands for that rule.
# "ask_paragraphs": N (1 to 5, default 1; issue #26) tests each of the last N paragraphs on its own, newest first,
# so a question followed by a short list ("Files changed: ...") still counts.
DEFAULT_ASK = r"\?[ \t*_`)\]]*\Z"   # on the same line: a "?" before a closing ``` fence does not count
ASK_CHUNK = 65536             # the transcript is read backwards in pieces of this size,
ASK_MAX = 4 * 1024 * 1024     # never more than this from its end (one line can be 300 KB)
ASK_FIND_AGAIN = 30           # seconds before looking again for a transcript that was not there
_ask_re = {}                  # pattern -> (compiled or None, error)
_ask_logged = set()           # bad patterns already named in tracker.log
ASK_PARAGRAPHS_MAX = 5        # "ask_paragraphs" upper bound; reply_end keeps this many paragraphs
_ask_text = {}                # transcript -> ((size, mtime), last ASK_PARAGRAPHS_MAX paragraphs of the last reply, or "")
_ask_files = {}               # (host, session ID) -> (transcript or "", when searched)
_TURN_LINE = re.compile(rb'"type"\s*:\s*"(?:assistant|user)"')   # cheap test before parsing a line
_ask_lock = threading.RLock()   # mark_asks runs in the notifier and in the page's request threads
_ask_wsl_lock = threading.RLock()   # its calls that read WSL, which may not answer: they must not hold up the others
_LOCAL_CMD = ("<command-name>", "<command-message>", "<command-args>", "<local-command-")


def ask_patterns(cfg=None):
    """([(pattern, compiled)], [(pattern, why it is skipped)]) from "ask_patterns"; the default when it is
    missing or not a list (then also named as skipped)."""
    raw = (read_config() if cfg is None else cfg).get("ask_patterns", [DEFAULT_ASK])
    good, bad = [], []
    if not isinstance(raw, list):
        bad.append(("ask_patterns", "must be a list of texts; the default is used"))
        raw = [DEFAULT_ASK]
    for p in raw:
        if not isinstance(p, str) or not p:
            bad.append((repr(p), "not a text"))
            continue
        p = DEFAULT_ASK if p == "default" else p
        if p not in _ask_re:
            try:
                _ask_re[p] = (re.compile(p, re.I | re.M), "")
            except re.error as e:
                _ask_re[p] = (None, str(e))
        rx, err = _ask_re[p]
        if rx:
            good.append((p, rx))
        else:
            bad.append((p, err))
    return good, bad


def ask_paragraphs_ok(v):
    return isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= ASK_PARAGRAPHS_MAX


def ask_paragraphs(cfg=None):
    """How many of the last paragraphs are tested ("ask_paragraphs"): 1 when missing or not a whole number from 1
    to ASK_PARAGRAPHS_MAX (selftest names a bad value)."""
    v = (read_config() if cfg is None else cfg).get("ask_paragraphs", 1)
    return v if ask_paragraphs_ok(v) else 1


_FENCE = re.compile(r"^[ \t]*(```|~~~)(?!.*\1)", re.M)   # a fence line; not ```inline code``` at a line start


def last_paragraphs(text, n):
    """The last n paragraphs (text between blank lines) of text, newest first. With n > 1 a fenced code block with
    blank lines inside stays one paragraph, so a "?" in its code never looks like a question on its own (#26
    review); with n = 1 the split is exactly the old one (last_paragraph), so nothing changes until
    "ask_paragraphs" is set."""
    parts = []
    for x in re.split(r"\n\s*\n", str(text or "").strip()):
        if n > 1 and parts and len(_FENCE.findall(parts[-1])) % 2:   # inside an open fence: still the same block
            parts[-1] += "\n\n" + x
        elif x.strip():
            parts.append(x)
    parts = [x.strip() for x in parts if x.strip()]
    return parts[::-1][:max(n, 0)]


def last_paragraph(text):
    return next(iter(last_paragraphs(text, 1)), "")


def one_line(text, n):
    s = " ".join(str(text).split())
    return s if len(s) <= n else s[:n - 1] + "\u2026"


def asks_match(text, pats, n=1):
    """(pattern, paragraph) for the first match among the last n paragraphs of text, newest paragraph first, or
    None."""
    for para in last_paragraphs(text, n):
        for p, rx in pats:
            if rx.search(para):
                return p, para
    return None


def _turn_end(line):
    """What one transcript line says about how the last turn ended, read from the end backwards: the reply's
    text, "" (the turn did not end on a reply: a tool call, an interruption, the user typed), or None (says
    nothing: metadata, thinking, a local command such as /rename, a line still being written)."""
    if not _TURN_LINE.search(line):
        return None
    try:
        o = json.loads(line)
    except ValueError:
        return None
    if not isinstance(o, dict) or o.get("isSidechain") or o.get("isMeta"):
        return None
    m = o.get("message")
    c = m.get("content") if isinstance(m, dict) else None
    if o.get("type") == "assistant":
        blocks = [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []
        if any(b.get("type") in ("tool_use", "server_tool_use") for b in blocks):
            return ""
        texts = [b.get("text") for b in blocks if b.get("type") == "text" and isinstance(b.get("text"), str)]
        return texts[-1] if texts else (c if isinstance(c, str) else None)
    if o.get("type") == "user":
        if isinstance(c, str) and c.lstrip().startswith(_LOCAL_CMD):
            return None
        return ""
    return None


def last_reply(file):
    """The text of the reply that ended the last turn, or "": reads the transcript backwards from its end, at
    most ASK_MAX bytes."""
    with open(file, "rb") as f:
        pos = f.seek(0, 2)
        stop, tail = max(0, pos - ASK_MAX), b""
        while pos > stop:
            n = min(ASK_CHUNK, pos - stop)
            pos -= n
            f.seek(pos)
            lines = (f.read(n) + tail).split(b"\n")
            tail = lines.pop(0) if pos > 0 else b""   # may be the end of a longer line: wait for its start
            for line in reversed(lines):
                v = _turn_end(line)
                if v is not None:
                    return v
    return ""


def _ask_transcript(sid, host, wsl, folder=None):
    """folder: the profile folder of a Windows session (default home())."""
    base = os.path.join(wsl["home"], "projects") if host else os.path.join(folder or home(), "projects")
    f, when = _ask_files.get((host, sid), ("", None))
    if when is None or (f and not os.path.isfile(f)) or (not f and time.monotonic() - when > ASK_FIND_AGAIN):
        hits = glob.glob(os.path.join(glob.escape(base), "*", glob.escape(sid) + ".jsonl")) \
            if re.fullmatch(r"[A-Za-z0-9-]{1,100}", sid) else []
        f = hits[0] if hits else ""
        _ask_files[(host, sid)] = (f, time.monotonic())
    return f


def reply_end(file):
    """The last ASK_PARAGRAPHS_MAX paragraphs of the last reply in a transcript, oldest first, joined by a blank line
    (so asks_match splits them again; a change of "ask_paragraphs" needs no new read). Read again only when the
    file changed."""
    st = os.stat(file)
    stat = (st.st_size, st.st_mtime_ns)
    seen = _ask_text.get(file)
    if seen and seen[0] == stat:
        return seen[1]
    text = "\n\n".join(reversed(last_paragraphs(last_reply(file), ASK_PARAGRAPHS_MAX)))   # whole blocks; n=1 re-splits
                                                                                            # to the old last paragraph
    _ask_text[file] = (stat, text)
    return text


def mark_asks(entries, wsl=None, cfg=None):
    """Sets e["asks"] on live_sessions() entries: the paragraph of the reply that matches "ask_patterns" (among the
    last "ask_paragraphs") when the session is idle, else "". Bad patterns are skipped and named once in
    tracker.log."""
    with _ask_wsl_lock if wsl else _ask_lock:
        _mark_asks(entries, wsl, cfg)


def _mark_asks(entries, wsl, cfg):
    cfg = read_config() if cfg is None else cfg   # once: both settings from the same version of the file
    pats, bad = ask_patterns(cfg)
    n = ask_paragraphs(cfg)
    for p, why in bad:
        if p not in _ask_logged:
            _ask_logged.add(p)
            log(f"ask_patterns: skipped {p}: {why}")
    keep = set()
    for e in entries:
        e["asks"] = ""
        if e.get("status") != "idle" or not pats or (e.get("host") and not wsl):
            continue
        # after /clear the status file may still hold the old ID: read the transcript of the row that shows it
        sid = _alias.get(e["id"], e["id"])
        keep.add((e.get("host") or "", sid))
        try:
            f = _ask_transcript(sid, e.get("host") or "", wsl, e.get("dir"))
            para = reply_end(f) if f else ""
        except OSError:
            continue   # locked or gone for a moment: not asking this time
        hit = asks_match(para, pats, n) if para else None
        if hit:
            e["asks"] = hit[1]
    for k in set(_ask_files) - keep:   # ended sessions: forget them (the server runs for weeks)
        _ask_text.pop(_ask_files.pop(k, ("",))[0], None)


def cmd_asks(args):
    """asks: the patterns in use and the sessions that ask now. asks --test "<text>": which pattern matches."""
    cfg = read_config()
    pats, bad = ask_patterns(cfg)
    n = ask_paragraphs(cfg)
    for p, why in bad:
        print(f"SKIPPED  {p}: {why}")
    if args[:1] == ["--test"]:
        if len(args) != 2:
            print('usage: tracker.py asks --test "<text>"')
            return 2
        hit = asks_match(args[1], pats, n)
        tested = last_paragraphs(args[1], n)
        if hit:
            print(f"match: {hit[0]}" + (f" (paragraph: {one_line(hit[1], 80)!r})" if n > 1 else ""))
        elif len(tested) > 1:
            print(f"no match (last {len(tested)} paragraphs: " + " | ".join(repr(one_line(x, 80)) for x in tested) + ")")
        else:   # one paragraph tested: with n > 1 a whole code block, so name what was tested
            print(f"no match (last paragraph: {one_line(tested[0] if tested else '', 80)!r})")
        return 0 if hit else 1
    if args:
        print('usage: tracker.py asks [--test "<text>"]')
        return 2
    print("patterns: " + (", ".join(p for p, _ in pats) or "none (asks is off)"))
    if n > 1:
        print(f"tested: the last {n} paragraphs of each reply (ask_paragraphs)")
    wsl = wsl_config()
    collect(wsl=bool(wsl))   # sets the /clear aliases, so a cleared session's new transcript is read
    dirs = _profile_dirs()
    live = live_sessions(wsl=wsl) if dirs is None else live_sessions(wsl=wsl, dirs=dirs)
    live = [e for e in live.values() if e["entrypoint"] == "cli"]
    mark_asks(live, wsl)
    asking = [e for e in live if e["asks"]]
    for e in asking:
        print(f"asks  {e['name'] or os.path.basename(e['cwd'].rstrip(chr(92) + '/'))}: {one_line(e['asks'], 100)}")
    if not asking:
        print("no session asks you now")
    return 0


# ---------------------------------------------------------------- artifact links

_ARTIFACT_URL = re.compile(r"https://claude\.ai/(code/)?artifact/[A-Za-z0-9_-]+")
_SID = re.compile(r"[0-9a-fA-F-]{36}")
# A user entry that is not the user typing: output of a local command, a background task, another agent, an Esc.
_NOT_TYPED = ("<task-notification", "<agent-message", "<teammate-message", "<bash-stdout", "<bash-stderr",
              "[Request interrupted")
_COMMAND_NAME = re.compile(r"<command-name>/?([^<\s]+)</command-name>")
_OWN_COMMANDS = {c[:-3] for c in COMMANDS + RETIRED}   # /park, /close and the tracker's other commands
_USER_ENTRY = re.compile(rb'"type":\s*"(?:user|queued_command)"')


def _typed_step(line, typed, pending):
    """(typed, pending) after one transcript line. typed: when the user last typed something here (the entry's own
    time, "" never). pending: the time of a slash command still waiting for a reply: /exit, /model and other local
    commands get none, so they never count."""
    if b'"tool_result"' in line:   # most of a transcript, and never typed: not parsed
        return typed, pending
    user = _USER_ENTRY.search(line)
    if not user and not (pending and (b'"assistant"' in line or b"<local-command-" in line)):
        return typed, pending
    try:
        o = json.loads(line)
    except (ValueError, RecursionError):
        return typed, pending
    if not isinstance(o, dict) or o.get("isSidechain") or o.get("isMeta"):
        return typed, pending
    q = o.get("attachment") if isinstance(o.get("attachment"), dict) else {}
    if q.get("type") == "queued_command":   # typed while Claude was busy, or a task's or another agent's message
        if q.get("isMeta") or q.get("commandMode") not in (None, "prompt"):
            return typed, pending
        o = {"type": "user", "timestamp": o.get("timestamp"), "origin": q.get("origin") or o.get("origin"),
             "message": {"content": q.get("prompt")}}
    m = o.get("message") if isinstance(o.get("message"), dict) else {}
    if o.get("type") == "assistant":
        return (typed, pending) if not pending or m.get("model") == "<synthetic>" else (pending, "")
    if o.get("type") == "system":
        return typed, "" if "<local-command-" in str(o.get("content")) else pending
    if o.get("type") != "user" or o.get("isCompactSummary") or o.get("isVisibleInTranscriptOnly"):
        return typed, pending
    origin = o.get("origin")
    if isinstance(origin, dict) and origin.get("kind") not in (None, "human"):
        return typed, pending
    at, c = o.get("timestamp"), m.get("content")
    blocks = [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []
    s = c if isinstance(c, str) else "".join(str(b.get("text") or "") for b in blocks if b.get("type") == "text")
    s = s.lstrip()
    if s.startswith("<local-command-"):
        return typed, ""
    if not isinstance(at, str) or s.startswith(_NOT_TYPED) or not (s or any(b.get("type") == "image" for b in blocks)):
        return typed, pending
    if s.startswith(("<command-name>", "<command-message>")):
        name = _COMMAND_NAME.search(s)
        return typed, "" if not name or name.group(1).split(":")[-1] in _OWN_COMMANDS else at
    return at, ""


# What was read from each transcript, by path: {"size", "mtime" (when read), "pos" (bytes read), "tail_len", "tail" (a
# hash of the last of those bytes, never the bytes), "rules", "title" (the one you gave), "ai" (Claude Code's), "found" (publishes and delete markers), "typed",
# "pending" (_typed_step), "saved"}.
# Transcripts are large, so only added bytes are read. The page server saves this in tracker-index.db (tracker_index),
# and a state stays when its file is gone, so its links and title are kept.
def _sid_of(path):
    """The session ID a state belongs to (as tracker_index.sid_of, which a single-file copy does not have)."""
    name = path[len("backup:"):] if path.startswith("backup:") else os.path.basename(path)
    return name[:-6] if name.lower().endswith(".jsonl") else name


class _States(dict):
    """{path: state}, with the paths of each session ID kept beside it, so finding a session's states does not go
    through all of them. Written with [], setdefault and clear only."""

    def __init__(self):
        super().__init__()
        self.by_sid, self.lock = {}, threading.Lock()
        self.loaded = None   # what the read-only reader last loaded (index_hydrate)

    def __setitem__(self, path, state):
        with self.lock:
            super().__setitem__(path, state)
            sid = _sid_of(path)
            if path not in self.by_sid.get(sid, ()):
                self.by_sid[sid] = self.by_sid.get(sid, ()) + (path,)   # a new tuple: safe to read meanwhile

    def setdefault(self, path, state):
        if path not in self:
            self[path] = state
        return self[path]

    def clear(self):
        with self.lock:
            super().clear()
            self.by_sid.clear()
            self.loaded = None


_artifacts = _States()
TAIL_BYTES = 1024
RULES_VERSION = 3   # raise it when _read_transcript reads more or differently: files are read again, old links show
_store = None       # the page server's tracker_index.Index; None in every other process (nothing is saved)
_reader = None      # the page server's background _Reader; None everywhere else (every read happens at once)
_defer = threading.local()   # .budget: this thread may leave large unread files to the _Reader (deferring())
INLINE_MAX = 1024 * 1024          # a file with more unread bytes than this waits for the background reader
INLINE_BUDGET = 8 * 1024 * 1024   # and so does any file once one list build has read this much by itself
READER_JOIN = 5                   # seconds a closing server waits for the reader
READER_WAITS = 250                # 0.02 s waits the reader gives a list build, every GIVE_WAY_LINES lines, at most
GIVE_WAY_LINES = 200
_builds, _builds_lock = 0, threading.Lock()   # list builds (deferring()) running now
_parsing, _awaited = {}, {}   # path -> its lock (one parse at a time), how many threads wait for it


# session ID -> (transcript or "", when searched, the projects folders searched); a search looks in every one
_found = {}
_wsl_projects = []  # the WSL projects folder while WSL is read and that folder can be read (set by collect)
_mine = threading.local()   # of this thread's last collect: .wsl_projects, .no_wsl (it was asked to leave WSL alone)


def wsl_dirs():
    """_wsl_projects as this thread's own last collect saw it: a build beside it cannot put WSL back into one that
    leaves it alone."""
    return getattr(_mine, "wsl_projects", _wsl_projects)
FIND_AGAIN_SECONDS = 300


class TranscriptIndex:
    """Every transcript in the projects folders dirs, for one collect: one listing of the folders, made at the first
    search. One glob per ID lists and probes every project folder again, which with hundreds of folders took most of
    a page load. Finds what the glob finds, in the same order of dirs; not shared between threads."""

    def __init__(self, dirs):
        self.dirs, self._found = dirs, {}

    def _list(self, folder):
        names = {}
        try:
            with at_path(folder, "transcripts"), os.scandir(folder) as projects:
                for d in projects:
                    if d.name.startswith("."):   # "*" skips hidden names
                        continue
                    try:
                        with os.scandir(d.path) as files:
                            for f in files:
                                if os.path.normcase(f.name).endswith(".jsonl"):
                                    names.setdefault(os.path.normcase(f.name), d.path)
                    except OSError:   # a file beside the project folders, or a folder that cannot be listed
                        continue
        except OSError:
            pass
        return names

    def hits(self, sid):
        name = sid + ".jsonl"
        for folder in self.dirs:
            if folder not in self._found:
                self._found[folder] = self._list(folder)
            project = self._found[folder].get(os.path.normcase(name))
            if project:
                return [os.path.join(project, name)]
        return []


def transcript_of(sid, known, dirs=None, index=None):
    """The transcript of a session: the path its start event gave, else found by ID in dirs (default: the projects
    folders the last collect saw; collect passes its own, so a concurrent collect cannot change them). A miss is
    looked up again after FIND_AGAIN_SECONDS, or at once when a projects folder is searched that was not then (WSL
    back, RES-01). In a thread whose last collect left WSL alone, a path in WSL is not touched and counts as not
    found."""
    if dirs is None:
        dirs = [path("projects")] + _profile_projects + wsl_dirs()
    off = getattr(_mine, "no_wsl", False) and not any(under_wsl(d) for d in dirs)
    if known and not (off and under_wsl(known)):
        with at_path(known, "transcripts"):
            if os.path.isfile(known):
                return known
    if not isinstance(sid, str) or not _SID.fullmatch(sid):
        return ""
    e = _found.get(sid) or ("", None)
    f, when_found = e[0], e[1]
    searched = e[2] if len(e) > 2 else None
    if off and under_wsl(f):
        return ""
    with at_path(f, "transcripts"):
        gone = bool(f) and not os.path.isfile(f)
    if when_found is None or gone or \
            (not f and (time.monotonic() - when_found > FIND_AGAIN_SECONDS
                        or (searched is not None and any(d not in searched for d in dirs)))):
        if index:
            hits = index.hits(sid)
        else:
            hits = []
            for p in dirs:
                with at_path(p, "transcripts"):
                    hits += glob.glob(os.path.join(glob.escape(p), "*", sid + ".jsonl"))
        f = hits[0] if hits else ""
        _found[sid] = (f, time.monotonic(), tuple(dirs))
    return f


# tracker_page.html and tracker_all.html (/all) repeat both texts as plain JavaScript strings, so the files still work
# when opened as they are; tests/test_backup_review2_fixes.py checks that the three copies stay equal.
NO_CONVERSATION = "not resumable (no saved conversation)"
NOTHING_YET = "nothing to resume yet"   # running, and its first message is not written
NO_CONVERSATION_WHY = ("Claude Code has no saved conversation for this session: it ended before its first message, "
                       "or its conversation was deleted (cleanupPeriodDays).")
_seen_running = set()   # ids a collect saw running: their remembered transcript miss is dropped once they stop


def resume_target(r, known, dirs, wsl_readable, index=None):
    """(the id to resume, no_conversation) of a row. The id is the row's own when it has a transcript, else the
    newest id of r["prev"] (the ids it had before /clear) that has one. no_conversation is True when none of them
    has one: `claude --resume` would say the session does not exist (an id with only an end line, a session closed
    before its first message, or a conversation Claude Code deleted after cleanupPeriodDays). Never for a running row
    (its transcript is written with the first message) nor for a WSL row while WSL's projects folder cannot be read
    (wsl_readable False); those keep their own id. known: {id: the transcript path its start event gave}; dirs: the
    projects folders to search; index: their TranscriptIndex, shared by the rows of one collect."""
    if r.get("state") == "running" or (r.get("host") == "wsl" and not wsl_readable):
        return r.get("id"), False
    earlier = [i for i in reversed(r.get("prev") or []) if isinstance(i, str) and _SID.fullmatch(i)]
    for i in [r.get("id")] + earlier:   # an earlier id goes into a command line: only a plain id
        if transcript_of(i, known.get(i) or "", dirs, index):
            return i, False
    return r.get("id"), True


def _transcript_state(file):
    with at_path(file):
        return _state_of(file)


def _state_of(file):
    """The state of a transcript, read now as far as needed. Inside deferring(), with the background reader running,
    a file with much to read is queued instead and the state as it was returns (None: never read). Raises OSError."""
    st = os.stat(file)
    seen = _artifacts.get(file)
    old = bool(seen) and seen["rules"] == RULES_VERSION
    if old and seen["size"] == st.st_size and seen["mtime"] == st.st_mtime_ns:
        return seen
    reader, budget = _reader, getattr(_defer, "budget", None)
    if reader is not None and budget is not None:
        unread = st.st_size - (seen["pos"] if old else 0)
        unread = st.st_size if unread < 0 else unread
        if unread > INLINE_MAX or unread > budget:
            # a re-read shows the old links meanwhile: not counted on the page
            queued = reader.add(file, not seen)
            unread_now = getattr(_defer, "unread", None)
            if queued and not seen and unread_now is not None:
                unread_now.add(file)   # collect: this row's title is not known yet
            return seen
        _defer.budget = budget - unread
    return _read_once(file, st)


def _read_once(file, st):
    """_read_transcript, one thread per file at a time; a thread that waited takes what the other one read."""
    with _builds_lock:
        lock = _parsing.setdefault(file, threading.Lock())
        _awaited[file] = _awaited.get(file, 0) + 1
    try:
        with lock:
            with _builds_lock:
                _awaited[file] -= 1   # holds it now; what is left in _awaited waits for it
            seen = _artifacts.get(file)
            if seen and (seen["size"], seen["mtime"], seen["rules"]) == (st.st_size, st.st_mtime_ns, RULES_VERSION):
                return seen
            return _read_transcript(file, st)
    finally:
        with _builds_lock:
            if not _awaited.get(file):
                _awaited.pop(file, None)


def _read_transcript(file, st):
    """Read the added lines of a transcript (all of it when it is not the file read before): every artifact publish in
    order, the latest custom title and when the user last typed."""
    seen = _artifacts.get(file)
    if not seen or seen["rules"] != RULES_VERSION:
        seen = {"pos": 0, "tail_len": 0, "tail": None, "title": "", "found": []}
    done, title, ai = seen["pos"], seen["title"], seen.get("ai") or ""
    typed, pending = seen.get("typed") or "", seen.get("pending") or ""
    found = list(seen["found"])  # the remembered state changes only after a complete read
    with open(file, "rb") as f:
        if done:
            f.seek(done - seen["tail_len"])
            if st.st_size < done or hashlib.sha256(f.read(seen["tail_len"])).digest() != seen["tail"]:
                done, title, ai, found, typed, pending = 0, "", "", [], "", ""  # not the file read before
                f.seek(0)
        background = threading.current_thread().name == "tracker-reader"
        for n, line in enumerate(f):
            if background and not n % GIVE_WAY_LINES:
                _give_way(file)
            if not line.endswith(b"\n"):
                break  # still being written; read it next time
            done += len(line)
            if b'"custom-title"' in line[:80]:
                try:
                    o = json.loads(line)
                    name = o.get("customTitle") if isinstance(o, dict) else None
                    title = name if name and isinstance(name, str) else title
                except (ValueError, RecursionError):
                    pass
                continue
            if b'"ai-title"' in line[:80]:
                try:
                    o = json.loads(line)
                    name = o.get("aiTitle") if isinstance(o, dict) else None
                    ai = name if name and isinstance(name, str) else ai
                except (ValueError, RecursionError):
                    pass
                continue
            typed, pending = _typed_step(line, typed, pending)
            if b'"toolUseResult"' not in line or not (b'"artifact_id"' in line or b'"mcpMeta"' in line):
                continue
            try:
                o = json.loads(line)
            except (ValueError, RecursionError):  # RecursionError: deeply nested text in some tool's result
                continue
            r = o.get("toolUseResult") if isinstance(o, dict) else None
            meta = o.get("mcpMeta") if isinstance(o, dict) else None
            if isinstance(r, dict) and "artifact_id" in r:  # Claude's own artifact tool; artifact_id is the slug
                slug = r["artifact_id"] if isinstance(r["artifact_id"], str) else None
            elif isinstance(meta, dict):
                # The claude-artifacts MCP server: its JSON is the first text block (as seen in real transcripts),
                # or mcpMeta.structuredContent for a tool that returns one. Only a publish (publish_files,
                # publish_version, edit_version, create_from_type) puts the page's link in mcpMeta.url; a
                # read_artifact does not. A delete answers {"deleted": true, "slug": ...}: kept as a marker, and
                # artifacts_of drops that slug from every source (also a page an earlier ID or the built-in tool
                # published).
                sc = meta.get("structuredContent")
                try:
                    r = sc if isinstance(sc, dict) else json.loads(r[0].get("text") or "") \
                        if isinstance(r, list) and r and isinstance(r[0], dict) else None
                except (ValueError, TypeError, RecursionError):
                    continue
                if not isinstance(r, dict):
                    continue
                slug = r.get("slug") if isinstance(r.get("slug"), str) else None
                if r.get("deleted") is True:
                    if slug:
                        found.append({"deleted": slug})
                    continue
                if meta.get("url") != r.get("url"):
                    continue
            else:
                continue
            url = r.get("url")
            if not isinstance(url, str) or not _ARTIFACT_URL.fullmatch(url) or not r.get("version"):
                continue
            a = {"url": url, "title": str(r.get("title") or "(no title)"), "version": str(r["version"]),
                 "at": str(o.get("timestamp") or "")}
            if slug:
                a["slug"] = slug
            found.append(a)
        n = min(done, TAIL_BYTES)
        f.seek(done - n)
        tail = hashlib.sha256(f.read(n)).digest()
    state = {"size": st.st_size, "mtime": st.st_mtime_ns, "pos": done, "tail_len": n, "tail": tail,
             "rules": RULES_VERSION, "title": title, "ai": ai, "found": found, "typed": typed, "pending": pending,
             "saved": False}
    _artifacts[file] = state
    return state


def _keep(file, state):
    """Save the state of a listed row's transcript (the page server only). A title read for a row that is never listed,
    such as one in an ignored folder, stays in memory: only artifacts_of calls this."""
    store = _store
    if store is not None and not state["saved"]:
        state["saved"] = True
        store.save(file, state)


def _keep_title(file):
    """Save the transcript of a row collect() returns (never one of an ignored folder), so a restart does not read it
    again, also for a headless or hidden row whose links are never asked for."""
    if _store is None or not file:
        return
    state, reader = _artifacts.get(file), _reader
    if state:
        _keep(file, state)
    if reader is not None:
        reader.want(file)


def _saved_states(file="", sid=""):
    """The states remembered for a session whose transcript cannot be read: of this path, else of any path of its ID
    (oldest first, as tracker_index.entries orders them), what files held before what the backup's text copy said."""
    one = _artifacts.get(file)
    if one:
        return [one]
    if not (file or sid):
        return []
    got = [(p, _artifacts.get(p)) for p in _artifacts.by_sid.get(sid or _sid_of(file), ())]
    got = [(p, s) for p, s in got if s]
    got = [(p, s) for p, s in got if not p.startswith("backup:")] or got
    return [s for _, s in sorted(got, key=lambda x: (x[1]["mtime"] or 0, x[0]))]


@contextlib.contextmanager
def deferring():
    """In this block, with the background reader running, large unread transcripts do not hold up the caller."""
    global _builds
    before = getattr(_defer, "budget", None)
    if before is None:
        _defer.budget = INLINE_BUDGET
        with _builds_lock:
            _builds += 1
    try:
        yield
    finally:
        _defer.budget = before
        if before is None:
            with _builds_lock:
                _builds -= 1


def _give_way(file):
    """The background reader waits while a list is being built, so a reply is not slowed by the reading; not while
    someone waits for the file it is reading."""
    for _ in range(READER_WAITS):
        if not _builds or _awaited.get(file):
            return
        time.sleep(0.02)


class _Reader:
    """The one background reader: transcripts a list build would have waited for, one at a time, each saved when it is
    read, so a stopped server resumes where it was."""

    def __init__(self):
        self.queue, self.keep, self.new, self.counted, self.failed = [], set(), set(), set(), {}
        self.current, self.total, self.done = None, 0, 0
        self.stop, self.cv = False, threading.Condition()
        self.thread = threading.Thread(target=self.run, name="tracker-reader", daemon=True)

    def add(self, file, new, keep=False):
        """Queue a file; False when it is not queued."""
        with self.cv:
            if time.monotonic() - self.failed.get(file, -FIND_AGAIN_SECONDS) < FIND_AGAIN_SECONDS:
                return False   # it could not be read a moment ago
            if file != self.current and file not in self.queue:
                self.queue.append(file)
                if new:
                    self.new.add(file)
                self.cv.notify()
            if keep:
                self._keep_it(file)
            return True

    def want(self, file):
        """A listed row has this transcript: save it when it is read, if it is waiting here."""
        with self.cv:
            if file == self.current or file in self.queue:
                self._keep_it(file)

    def _keep_it(self, file):
        self.keep.add(file)
        # counted on the page: a file never read that a row shows. Not one that only grew, nor one read for a title
        # that is never saved (an ignored folder's)
        if file in self.new and file not in self.counted:
            self.counted.add(file)
            self.total += 1

    def progress(self):
        with self.cv:
            return {"done": self.done, "total": self.total} if self.done < self.total else None

    def run(self):
        while True:
            with self.cv:
                while not (self.stop or self.queue):
                    self.cv.wait()
                if self.stop:
                    return
                file = self.current = self.queue.pop(0)
            state = None
            saved = (_artifacts.get(file) or {}).get("saved")   # a saved file that grew, or read by older rules
            try:
                st = os.stat(file)
                state = _artifacts.get(file)
                if not state or (state["size"], state["mtime"], state["rules"]) != (st.st_size, st.st_mtime_ns,
                                                                                     RULES_VERSION):
                    state = _read_once(file, st)
            except OSError:
                self.failed[file] = time.monotonic()   # gone or locked: asked again after FIND_AGAIN_SECONDS
            except Exception as e:
                self.failed[file] = time.monotonic()
                log(f"reading a transcript failed: {type(e).__name__}")
            with self.cv:   # keep is read and current cleared together: a row asking meanwhile is not lost
                self.current = None
                keep = saved or file in self.keep
                self.new.discard(file)
                if file in self.counted:
                    self.counted.discard(file)
                    self.done += 1
                if not self.queue:
                    self.total = self.done = 0
            if keep and state:
                _keep(file, state)


_reader_lock = threading.Lock()   # several servers of one process (tests) may start and stop it at once


def reader_start():
    global _reader
    with _reader_lock:
        if _reader is None:
            r = _Reader()
            r.thread.start()
            _reader = r   # only a started thread is ever seen: reader_stop joins it


def reader_stop():
    global _reader
    with _reader_lock:
        r, _reader = _reader, None
    if r is not None:
        with r.cv:
            r.stop = True
            r.cv.notify()
        r.thread.join(READER_JOIN)


def reading_progress():
    """{"done", "total"} while the background reader still reads files never read before, else None."""
    r = _reader
    return r.progress() if r is not None else None


def _url_ok(url):
    return isinstance(url, str) and bool(_ARTIFACT_URL.fullmatch(url))


def _export_files():
    """The text copies a saved index can be filled from, the one that counts first: this machine's own folder of the
    backup clone, then one put into the shared data folder by hand (README, Back up, Restore)."""
    import tracker_index
    files = [shared_path(tracker_index.EXPORT)]
    info = read_machine()[0]
    if info and valid_machine_id(info["id"]):
        files.insert(0, os.path.join(backup_dir(), "machines", info["id"], tracker_index.EXPORT))
    return files


def _load_saved(states, store=None, refresh=False):
    """Put saved states into memory (never over what this run read), then what the text copies know of sessions no
    transcript state covers, added to what was saved from a copy before. refresh (the read-only reader): a saved state
    newer than the one in memory, or than one loaded earlier, replaces it."""
    import tracker_index
    for p, s in (states or {}).items():
        have = _artifacts.get(p)
        newer = have is not None and (s["mtime"] or 0, s["pos"]) > (have["mtime"] or 0, have["pos"])
        if have is None or refresh and (have["saved"] or newer):
            _artifacts[p] = dict(s, saved=True)
    real = {_sid_of(p) for p in list(_artifacts) if not p.startswith(tracker_index.BACKUP)}
    copies = {}
    for file in _export_files():   # the one that counts first
        for sid, e in (tracker_index.read_export(file, _url_ok) or {}).items():
            copies[sid] = tracker_index.merge(e, copies[sid]) if sid in copies else e
    loaded = {}
    for sid, e in copies.items():
        if sid in real:
            continue
        key = tracker_index.BACKUP + sid
        have = _artifacts.get(key)
        if have:
            e = tracker_index.merge({"title": have["title"], "links": have["found"]}, e)
            if (e["title"], e["links"]) == (have["title"], have["found"]):
                continue
        s = tracker_index.backup_states({sid: e}, RULES_VERSION)[key]
        _artifacts[key] = dict(s, saved=True)
        loaded[key] = s
    if store is not None:
        store.save_many(loaded)


def index_open():
    """The page server's saved index: load it and save to it from now on. Without it (damaged, newer, no
    tracker_index.py) everything works from memory. Never raises."""
    global _store
    try:
        import tracker_index
        store = tracker_index.Index(shared_path(tracker_index.FILE), True, log)
        states = store.open()
        _store = store
        _load_saved(states, store)
    except Exception as e:
        log(f"saved index: not used: {type(e).__name__}: {e}")


def index_hydrate():
    """The saved index for a process that must write nothing (the MCP server): read it, save nothing. Called for
    every request: newer saved states replace older ones, and unchanged files are not read again."""
    try:
        import tracker_index
        db = shared_path(tracker_index.FILE)
        now = []
        for file in [db] + _export_files():
            try:
                st = os.stat(file)
                now.append((file, st.st_mtime_ns, st.st_size))
            except OSError:
                now.append((file, None, None))
        if now == _artifacts.loaded:
            return
        states = tracker_index.Index(db, False).open()
        _load_saved(states, refresh=True)
        if states is not None or now[0][1] is None:   # a locked database is asked again
            _artifacts.loaded = now
    except Exception:
        pass


def index_close():
    global _store
    store, _store = _store, None
    if store is not None:
        store.flush()


def index_notice():
    store = _store
    return store.notice if store is not None else ""


class Source(tuple):
    """(transcript, until) with the session ID as .sid, under which its links are saved."""

    def __new__(cls, file, until, sid):
        self = super().__new__(cls, (file, until))
        self.sid = sid
        return self


def artifact_sources(s, r):
    """(transcript, until) of a session and of the IDs it had before /clear, each a Source. What an earlier ID
    published after it was resumed belongs to that ID alone."""
    out = [Source(transcript_of(r["id"], r.get("transcript")), None, r["id"])]
    for sid, linked in r.get("links") or []:
        o = s.get(sid)
        out.append(Source(transcript_of(sid, o["transcript"] if o else ""), resumed_after(o, linked) if o else None,
                          sid))
    return out


def last_typed(sources):
    """When the user last typed something in these artifact_sources, as a time, or None (never, no transcript, not
    read yet). What was typed in an earlier ID after it was resumed belongs to that ID alone."""
    out = None
    for source in sources:
        (f, until), state = source, None
        if f:
            try:
                state = _transcript_state(f)
                if state is None:
                    reader = _reader
                    if reader is not None:
                        reader.add(f, False, keep=True)
                else:
                    _keep(f, state)
            except FileNotFoundError:
                pass
            except OSError:
                state = _artifacts.get(f)
        at = parse_time(state.get("typed")) if state else None
        if at and not (until and at >= until) and (out is None or at > out):
            out = at
    return out


def is_stale(r, typed):
    """Parked or done, and the user typed something after that mark: the HANDOFF is not the latest."""
    return r["state"] in ("parked", "done") and bool(typed and r["intent_at"] and typed > r["intent_at"])


def artifacts_of(sources):
    """Artifacts published in these (transcript, until) sources, newest first, one per link, without the pages deleted
    in any of them. For a Source whose transcript cannot be read (no path, deleted, WSL off, not read yet): the links
    saved for its session."""
    out, read, gone = {}, [], set()
    for source in sources:
        (f, until), sid = source, getattr(source, "sid", "")
        state = None
        if f:
            try:
                state = _transcript_state(f)
                if state is None:
                    reader = _reader
                    if reader is not None:
                        reader.add(f, False, keep=True)   # queued: saved once the reader has it
                else:
                    _keep(f, state)
            except FileNotFoundError:
                pass
            except OSError:  # locked for a moment: show what was read before
                state = _artifacts.get(f)
        got = [state] if state else _saved_states(f, sid) if sid else []
        found = [a for s in got for a in s["found"]]
        read.append((found, until))
        gone.update(a["deleted"] for a in found if "deleted" in a)
    for found, until in read:
        for a in found:
            if "deleted" in a or a.get("slug") in gone:
                continue
            t = parse_time(a["at"]) if until else None
            if t and t >= until:
                continue
            if a["url"] not in out or a["at"] >= out[a["url"]]["at"]:
                out[a["url"]] = {k: a[k] for k in ("url", "title", "version", "at")}
    return sorted(out.values(), key=lambda a: a["at"], reverse=True)


# ---------------------------------------------------------------- list

def legacy_rows(strict=False):
    """The old Notion rows. strict (before writing the file back): raise when it exists but cannot be
    read, so a failed read is never saved as an empty list."""
    try:
        with open(shared_path("tracker-legacy.json"), encoding="utf-8") as f:
            rows = json.load(f)
        if not isinstance(rows, list):
            raise ValueError("not a list")
        return rows
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        if strict:
            raise
        return []


def legacy_id(l):
    sid = l.get("session_id")
    return sid if isinstance(sid, str) else ""


def base_name(n):
    """For matching only: lower case, without a leading "Done - "."""
    return re.sub(r"^(done - )+", "", (n or "").lower())


def norm(p):
    return os.path.normcase(os.path.normpath(p or "")).rstrip("\\/")


COST_DIR = "session-cost"


def session_costs(folder, ids):
    """{session id: USD} for the given ids, from <claude dir>/session-cost/<id>.json, which the status line writes
    (status-line repo, saveCost) when that folder exists: Claude Code's own estimate at list price, as the status
    line shows it. Claude Code starts it again at 0 with /clear, which also starts a new session id. The folder is
    listed once and only files of the given ids are opened."""
    out = {}
    try:
        there = {n[:-5] for n in os.listdir(folder) if n.endswith(".json")}  # one listing, no failed opens
    except OSError:
        return out
    for sid in there.intersection(ids):
        if not _SID.match(sid):
            continue
        try:
            with open(os.path.join(folder, sid + ".json"), encoding="utf-8") as f:
                v = json.load(f).get("cost_usd")
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0:
                out[sid] = float(v)
        except (OSError, ValueError, AttributeError):
            pass
    return out


_SID = re.compile(r"^[A-Za-z0-9-]{1,100}$")


_profile_projects = []  # the projects folders of configured profiles other than home() (set by collect)


def collect(show_all=False, wsl=True):
    """(rows, legacy rows, unreadable lines) of every profile folder (profiles()), source by source in config order.
    Each row also gets "machine", "profile" ("" with one source and for WSL rows) and "source_dir" (the folder
    whose files it came from; WSL rows: the folder WSL is folded with)."""
    global _wsl_projects, _profile_projects, _alias, _prev
    sources, _ = profiles()
    cfg = wsl_config() if wsl else None
    # A glob of an unreachable \\wsl.localhost folder finds nothing without an error: the WSL projects folder is
    # searched, and WSL rows are labelled NO_CONVERSATION, only while it can be read; a miss remembered while it
    # could not is looked up again once it can (transcript_of compares the folders searched). The folders are this
    # call's own values, passed down: the page, the notifier and a backup can collect at the same time.
    wp = os.path.join(cfg["home"], "projects") if cfg else ""
    with timed("wsl"):
        wsl_projects = [wp] if wp and os.path.isdir(wp) else []
    _wsl_projects = _mine.wsl_projects = wsl_projects
    _mine.no_wsl = not wsl
    if len(sources) == 1 and not sources[0]["label"]:   # no profiles configured: today's call
        live = live_sessions(wsl=cfg)
    else:
        live = live_sessions(wsl=cfg, dirs=[src["dir"] for src in sources])   # once over every folder
    profile_projects = [os.path.join(src["dir"], "projects") for src in sources if norm(src["dir"]) != norm(home())]
    _profile_projects = profile_projects
    dirs = [path("projects")] + profile_projects + wsl_projects
    with timed("transcripts"):
        find = (dirs, bool(wsl_projects), TranscriptIndex(dirs))   # (dirs, wsl_readable, index)
    handoffs = {}   # folder -> its HANDOFF files, read once however many rows share the folder
    fold_src = next((src for src in sources if src["home"]), sources[0])   # WSL is read together with this one
    label = machine_label()
    old = legacy_rows()
    ignore = ignore_patterns()
    rows, folded, aliases, bad = [], [], {}, 0
    unread_before, _defer.unread = getattr(_defer, "unread", None), set()   # transcripts queued for a title
    for src in sources:
        w = cfg if src is fold_src else None
        mine = live if len(sources) == 1 else {k: e for k, e in live.items()
                                               if (e["host"] == "wsl" and w) or (not e["host"] and e["dir"] == src["dir"])}
        s, got, b, alias = _collect_source(src["dir"], w, mine, old, show_all, ignore, find, handoffs)
        folded.append(s)
        aliases.update(alias)
        bad += b
        for r in got:
            r["machine"] = label
            r["profile"] = src["label"] if len(sources) > 1 and r["host"] != "wsl" else ""
            r["source_dir"] = src["dir"]
            if sources[0]["label"]:   # without profiles a row keeps today's keys (list --json)
                r["with_profiles"] = True
        rows += got
    unread, _defer.unread = _defer.unread, unread_before
    switches = read_switches()[0]
    rows, both = _after_switches(rows, switches)
    rows = _one_row_of_moved_in(rows, both)
    # a folder with a row still named by the folder because its transcript waits for the reader: which of its old rows
    # that row replaces is not known yet, so none of them is listed until it is read
    waiting = {norm(r["cwd"]) for s in folded for r in s.values() if r["transcript"] in unread
               and r["name"] == folder_name(r["cwd"], r["id"])}
    for r in rows:   # in the page server: save what fold read for a title, also of rows the page does not show
        _keep_title(r["transcript"])
    _alias = aliases
    _prev = {r["id"]: list(r["prev"]) for s in folded for r in s.values() if not r["hidden"] and r["prev"]}
    # an old Notion row is replaced as soon as the tracker has seen the same session (name + folder)
    marked = {(norm(r["cwd"]), base_name(n)) for s in folded for r in s.values() for n in r["names"] + [r["name"]]}
    legacy = [l for l in old
              if not l.get("dismissed") and not any(legacy_id(l) in s for s in folded)
              and not ignored(l.get("cwd"), ignore) and norm(l.get("cwd")) not in waiting
              and (norm(l.get("cwd")), base_name(l.get("name"))) not in marked]
    return rows, legacy, bad


def _after_switches(rows, switches):
    """(rows, IDs that are a session in two profiles on purpose) as the moves between profiles leave them: the copy
    Claude Code asked to be resumed, and what is left of it, is not a row unless it is a session of its own; the session
    made from it goes by the old name."""
    gone, both = {}, set()
    for x in switches:
        if x["copied_at"]:
            gone[(norm(x["to_dir"]), x["id"])] = x   # the latest of the moves of this session to that folder

    def listed(r):
        x = gone.get((norm(r["source_dir"]), r["id"]))
        if not x or r["host"] == "wsl":
            return True
        if x["new_id"] == x["id"] or x["state"] == "ready" and typed_in_copy(x):
            both.add(r["id"])
            return True
        # done and the copy dealt with: a transcript there now was left for its messages, or moved in later
        put_away = x["state"] == "done" and "away" in x["carried"]
        if not put_away and (x["state"] in ("work", "ready", "done") or x["copy"] == "there"):
            return False
        # put away or taken back: the lines Claude Code's hooks left are not a row
        if not os.path.isfile(switch_copy(x)):
            return False
        if put_away and x["copy"] == "there":   # left there, not one that moved in later
            both.add(r["id"])
        return True
    rows = [r for r in rows if listed(r)]
    for r in rows:
        if r["host"] != "wsl":
            for i in [r["id"]] + r["prev"]:
                r["name"] = switch_name(i, r["name"], switches)
    return rows, both


def _one_row_of_moved_in(rows, both=()):
    """A session that moved in may have an older row in another profile folder: only the one started last stays.
    both: IDs that live in two profiles on purpose."""
    moved, best = {r["id"] for r in rows if r.get("moved_in") and r["host"] != "wsl"} - set(both), {}
    for r in rows:
        i = r["id"]
        if i in moved and r["host"] != "wsl" and (i not in best or (r["start"] or r["first"] or now_local()) >
                                                  (best[i]["start"] or best[i]["first"] or now_local())):
            best[i] = r
    return [r for r in rows if r["host"] == "wsl" or r["id"] not in moved or r is best[r["id"]]]


def _collect_source(folder, cfg, live, old, show_all, ignore, find=None, handoffs=None):
    """One profile folder's (sessions by id, rows, unreadable lines, /clear aliases); cfg: wsl_config() when WSL is
    read together with this folder, else None; find: (projects folders, WSL projects readable) of this collect, for
    the transcript lookups (default: the last collect's folders)."""
    if find is None:
        find = ([path("projects")] + _profile_projects + wsl_dirs(), bool(wsl_dirs()))
    events, bad_e = read_jsonl(os.path.join(folder, "session-events.jsonl"))
    intents, bad_i = read_jsonl(os.path.join(folder, "session-intent.jsonl"))
    if cfg:
        with timed("wsl"):
            w_events, b1 = read_jsonl(os.path.join(cfg["home"], "session-events.jsonl"))
            w_intents, b2 = read_jsonl(os.path.join(cfg["home"], "session-intent.jsonl"))
        for e in w_events:
            e["host"] = "wsl"
            if isinstance(e.get("transcript"), str):
                e["transcript"] = wsl_path(cfg, e["transcript"])
        events, intents, bad_e, bad_i = events + w_events, intents + w_intents, bad_e + b1, bad_i + b2
    s = fold(events, intents)
    alias = _merge_live(s, live)
    for l in old:  # a legacy row for a known session only supplies a missing folder
        r = s.get(legacy_id(l))
        if r and not r["cwd"]:
            r["cwd"] = l.get("cwd") or ""
    # Each id left by /clear is counted on one row: the newest session that continued it (a hidden id can sit in
    # several rows' prev when it was resumed and cleared again); an id with a row of its own counts there.
    owner = {}
    for r in sorted(s.values(), key=lambda r: r["start"].timestamp() if r["start"] else 0):
        if not r["hidden"]:
            for i in r["prev"]:
                if i in s and s[i]["hidden"]:
                    owner[i] = r["id"]
    want = {"": set(), "wsl": set()}
    for r in s.values():
        want["wsl" if r["host"] == "wsl" else ""].update([r["id"]] + r["prev"])
    costs = {"": session_costs(os.path.join(folder, COST_DIR), want[""]),
             "wsl": {}}
    with timed("wsl"):
        if cfg:
            costs["wsl"] = session_costs(os.path.join(cfg["home"], COST_DIR), want["wsl"])
        # a WSL session with no end line cannot be told aborted while its status files cannot be read
        wsl_status = bool(cfg) and os.path.isdir(os.path.join(cfg["home"], "sessions"))
    rows = []
    for r in s.values():
        if r["hidden"] and not show_all:
            continue
        if ignored(r["cwd"], ignore):
            continue
        readable = r["host"] != "wsl" or find[1]   # WSL's projects folder, for a transcript lookup
        if r["state"] == "running" and not (_found.get(r["id"]) or ("x",))[0]:
            _found.pop(r["id"], None)   # written with the first message: a remembered miss is looked up again
        with timed("wsl" if r["host"] == "wsl" else "transcripts"):
            found = transcript_of(r["id"], r["transcript"], find[0], *find[2:]) if readable else ""
        unwritten = readable and not found
        # A window without a conversation (such as the `claude -r` list) is not a session
        if unwritten and not (r["hooked"] or r["marks"] or r["intent"] or r["hidden"] or r.get("after")):
            continue
        headless = r["entrypoint"] not in ("", "cli")
        if headless and not show_all:
            continue
        if not r.get("live_name"):   # a /rename made after it started is newer than the start or /park name
            with timed("wsl" if r["host"] == "wsl" else "transcripts"):
                own = transcript_names(found or r["transcript"])[0]
            if own and own != r["name"]:
                r["names"].append(r["name"])
                r["name"] = own
        # The session plus the ids it continued after /clear, each counted on one row only: an id left by /clear
        # (hidden) is added here and gets no cost of its own; one resumed later has its own row and is not added.
        own = costs["wsl" if r["host"] == "wsl" else ""]
        # "owned": the earlier ids whose comments (and pins on the page) this row shows, by the same rule
        r["owned"] = [i for i in r["prev"] if i not in s or owner.get(i) == r["id"]]
        ids = [] if r["hidden"] else [r["id"]] + r["owned"]
        parts = [own[i] for i in ids if i in own]
        r["cost"] = round(sum(parts), 4) if parts else None
        if r["host"] == "wsl":
            r["wsl"] = {"distro": cfg["distro"], "user": cfg["user"]} if cfg else None
        if r["state"] in ("parked", "exited", "crashed", "running"):
            local = wsl_path(cfg, r["cwd"]) if r["host"] == "wsl" and cfg else r["cwd"]
            with timed("wsl" if r["host"] == "wsl" else "folders/Git"):
                r["handoff"] = handoff_for(local, [r["id"]] + r["prev"], handoffs)
        # RES-01: a miss remembered while the session ran (before its first message) is out of date once it stops
        key = (r["host"], r["id"])
        if r["state"] == "running":
            _seen_running.add(key)
        elif key in _seen_running:
            _seen_running.discard(key)
            e = _found.get(r["id"])   # get and pop: another collect may drop the same entry at the same time
            if e and not e[0]:
                _found.pop(r["id"], None)
        known = {i: (s[i]["transcript"] if i in s else "") for i in [r["id"]] + r["prev"]}
        r["resume_id"], r["no_conversation"] = resume_target(r, known, *find)
        r["nothing_yet"] = bool(unwritten) and r["state"] == "running"
        # aborted: the newest start has no end and the process is gone (crash, reboot, closed window)
        r["aborted"] = bool(r["start"] and (r["end"] is None or r["end"] < r["start"]) and r["state"] != "running"
                            and (r["host"] != "wsl" or wsl_status))
        rows.append(r)
    return s, rows, bad_e + bad_i, alias


_BATCH = re.compile(r"^v\d+\.\d+")


def is_batch(l):
    return bool(_BATCH.match(l.get("name") or ""))


def legacy_resume(l):
    """An old Notion row has no folder of its own. With profiles, its conversation file says where it is saved;
    without one (no session ID, or no transcript) it counts as the default folder's: those rows are older than
    profiles. A WSL conversation, and every row without profiles, gets no prefix."""
    target = l.get("session_id") or l.get("name")
    cmd = cd_and_resume(l.get("cwd"), target)
    if not configured_profiles():
        return cmd
    f = transcript_of(legacy_id(l), "")   # <folder>/projects/<project>/<id>.jsonl
    saved = os.path.dirname(os.path.dirname(os.path.dirname(f))) if f else default_home()
    if norm(os.path.join(saved, "projects")) in [norm(p) for p in wsl_dirs()]:
        return cmd
    return profile_prefix(saved) + cmd


def save_legacy(rows):
    tmp = shared_path("tracker-legacy.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=1, ensure_ascii=False)
    os.replace(tmp, shared_path("tracker-legacy.json"))


# What a resume command puts in quotes (a folder, a session id or an old row's name) is data: inside "..." PowerShell
# and bash still run $(...) and more. A text with such a character is written as a single-quoted literal instead.
_PS_DQUOTES = "\u201c\u201d\u201e"                  # PowerShell ends a "..." at these too
_PS_SQUOTES = "'\u2018\u2019\u201a\u201b"           # and reads each of these as a single quote
_PS_EXPANDS = '$`"' + _PS_DQUOTES
_SH_EXPANDS = '$`"\\!' + _PS_DQUOTES


def is_posix_folder(folder):
    """True for a folder whose resume command is pasted into bash (a Linux path), else into PowerShell."""
    return folder.startswith("/") and not folder.startswith("//")


def quoted(text, posix=False):
    """text as one quoted argument of a PowerShell (posix: bash) command: "text", as ever, unless it holds a character
    the shell would act on there."""
    text = str(text)
    # a last \ would escape the closing " when the command is pasted into bash, so such a text is single-quoted
    if not text.endswith("\\") and not any(c in text for c in (_SH_EXPANDS if posix else _PS_EXPANDS)):
        return f'"{text}"'
    if posix:
        return "'" + text.replace("'", "'\"'\"'") + "'"
    return "'" + re.sub(f"([{_PS_SQUOTES}])", r"\1\1", text) + "'"


def cd_and_resume(folder, target):
    """cd "<folder>"; claude --resume "<target>", without the cd when there is no folder."""
    posix = is_posix_folder(str(folder)) if folder else os.name != "nt"
    target = str(target).replace('"', "")   # a " would split a native program's argument when PowerShell passes it on
    cmd = f"claude --resume {quoted(target, posix)}"
    return f"cd {quoted(folder, posix)}; {cmd}" if folder else cmd


# The command shapes resume_cmd and legacy_resume print, and nothing else: a hub shows a copy button for a command
# another machine sent only when it has one of them (is_resume_command).
def _arg_shapes(no_dquote):
    """(PowerShell, bash) patterns of one quoted argument. no_dquote: it goes to a native program (claude, wsl.exe),
    whose command line a " would split, so it may hold none."""
    d = '"' if no_dquote else ""
    # no \ before the closing ": bash, where this command may be pasted, would read on past it
    ps = (rf'(?:"(?!-)[^$`"{_PS_DQUOTES}]*(?<!\\)"'
          rf"|'(?!-)(?:[^{_PS_SQUOTES}{d}]|" + "|".join(c * 2 for c in _PS_SQUOTES) + ")*')")
    # bash: the command may be pasted into PowerShell by mistake, so no literal holds a quote that would end it there
    part = rf"[^{_PS_SQUOTES}{d}]*"
    sh = (rf'(?:"(?!-)[^$`"\\!{_PS_DQUOTES}]*"'
          rf"""|'(?!-){part}'(?:"'"'{part}')*)""")
    return ps, sh


_PS_CD, _SH_CD = _arg_shapes(False)        # cd and $env: are read by the shell itself
_PS_ARG, _SH_ARG = _arg_shapes(True)
_PS_DIR = r"(?![\"'][\\/]{2})" + _PS_CD    # never a network folder as Claude Code's settings folder
_NAME = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
_CMD_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_RESUME_SHAPES = None


def is_resume_command(text):
    """True when text is a resume command as this tracker builds it (resume_cmd, legacy_resume), on one line and
    without control characters."""
    global _RESUME_SHAPES
    if not isinstance(text, str) or _CMD_CONTROL.search(text):
        return False
    if _RESUME_SHAPES is None:
        prefix = (rf"(?:{re.escape(CLEAR_CONFIG_DIR)}|\$env:CLAUDE_CONFIG_DIR = {_PS_DIR}; )?")
        folder_sh = r"(?=[\"']/(?!/))" + _SH_CD
        _RESUME_SHAPES = [re.compile(p) for p in (
            rf"{prefix}(?:cd {_PS_CD}; )?claude --resume {_PS_ARG}",
            rf"{prefix}cd {folder_sh}; claude --resume {_SH_ARG}",
            rf"{prefix}claude --resume {_SH_ARG}",
            rf'wsl -d {_NAME} -u {_NAME}(?: --cd {_PS_ARG})? -- bash -lic "claude --resume {_NAME}"')]
    return any(p.fullmatch(text) for p in _RESUME_SHAPES)


def config_dir_prefix(d):
    """PowerShell that makes claude use the profile folder d (profiles() rejects a folder with a double quote, a $ or
    a backtick)."""
    return f"$env:CLAUDE_CONFIG_DIR = {quoted(d)}; "


# The variable config_dir_prefix sets stays in the PowerShell window: a later resume of a default folder's session
# pasted there would look in that other folder.
CLEAR_CONFIG_DIR = "Remove-Item Env:CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue; "


def profile_prefix(d):
    """What goes before a PowerShell resume command of a session saved in folder d, with profiles configured: the
    default folder clears CLAUDE_CONFIG_DIR, any other folder sets it."""
    return CLEAR_CONFIG_DIR if norm(d) == norm(default_home()) else config_dir_prefix(d)


def resume_cmd(r):
    """The command that resumes the row's session: its "resume_id" (set by collect: after /clear the newest earlier
    id with a conversation, when the row's own id has none), else its id; "" for a row with no conversation
    (RES-01), which cannot be resumed: the places that print it show NO_CONVERSATION instead. "" also while a running
    session has no transcript yet (NOTHING_YET)."""
    if r.get("no_conversation") or r.get("nothing_yet"):
        return ""
    sid = r.get("resume_id") or r["id"]
    w = r.get("wsl")
    if r.get("host") == "wsl" and w:  # claude is on PATH only in a login shell there
        # the folder is read by PowerShell here, not by bash; one with a double quote would split into more wsl.exe
        # options on the way, so it gets no --cd
        cd = f' --cd {quoted(r["cwd"])}' if r["cwd"] and '"' not in r["cwd"] else ""
        return f'wsl -d {w["distro"]} -u {w["user"]}{cd} -- bash -lic "claude --resume {sid}"'
    # With profiles, the folder the session is saved in decides (profile_prefix), against default_home() only, so
    # a run from a work shell prints the same command as any other. Without profiles, home() (CLAUDE_CONFIG_DIR)
    # is the one folder and gets no prefix.
    src = r.get("source_dir")
    pre = ""
    if src and r.get("host") != "wsl":
        if r.get("with_profiles"):
            pre = profile_prefix(src)
        elif norm(src) not in (norm(default_home()), norm(home())):
            pre = config_dir_prefix(src)
    return pre + cd_and_resume(r["cwd"], sid)


def when(t):
    if not t:
        return ""
    t = t.astimezone()
    return t.strftime("%H:%M") if t.date() == now_local().date() else t.strftime("%d %b %H:%M")


def cmd_list(args):
    show_all = "--all" in args or "all" in args
    rows, legacy, bad = collect(show_all)
    index_hydrate()   # read-only: only what was added to a transcript since the page server last read it is read
    by_id = {r["id"]: r for r in rows}
    if "--json" in args:
        out = [{k: (v.isoformat() if isinstance(v, dt.datetime) else v) for k, v in r.items()
                if v or k not in ("arrived", "live_name")} for r in rows]   # those two only when they say something
        print(json.dumps({"sessions": out, "legacy": legacy}, indent=1, default=str))
        return 0
    groups = [("RUNNING", ["running"]), ("PARKED", ["parked"]),
              ("NOT PARKED (ended without /park or /close)", ["exited", "crashed"])]
    if show_all:
        groups.append(("DONE", ["done"]))
    key = lambda r: r["start"] or r["intent_at"] or r["end"] or dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    switches = read_switches()[0]
    for title, states in groups:
        g = sorted((r for r in rows if r["state"] in states), key=key, reverse=True)
        print(f"{title} ({len(g)})")
        for r in g:
            if r["state"] == "running":
                info = f"since {when(r['start'])}"
            elif r["state"] in ("parked", "done"):
                stale = is_stale(r, last_typed(artifact_sources(by_id, r)))
                word = {"parked": "Park (stale)", "done": "Done (stale)"}[r["state"]] if stale else r["state"]
                info = f"{word} {when(r['intent_at'])}"
            elif r["state"] == "exited":
                info = f"exited {when(r['end'])}"
            else:
                info = f"no exit recorded (crash or reboot) since {when(r['start'])}"
            if r["aborted"] and r["state"] != "crashed":   # crashed already says so below
                info += ", aborted"
            h = r.get("handoff")
            if h:
                info += f", {h['pending']} pending"
            print(f"  {r['name']}   {r['cwd'] or '(folder unknown)'}   {info}")
            if h and h["next"] and r["state"] != "running":
                print(f"      next:   {h['next'][:160]}")
            role, x = switch_role(r, switches)
            if role == "moved":
                print(f"      moved to the profile {x['to']}")
            elif role == "waiting":
                print(f"      waiting for the profile {x['to']}: take it back on the page")
            elif r["state"] != "running":
                print(f"      resume: {resume_cmd(r) or NO_CONVERSATION}")
        print()
    if legacy:
        batch = [l for l in legacy if is_batch(l)]
        rest = [l for l in legacy if not is_batch(l)]
        print(f"OLD NOTION ROWS ({len(legacy)})  - resume and /park or /close them, or: tracker.py dismiss <name>")
        for l in rest:
            print(f"  {l.get('name')}   {l.get('cwd')}")
            print(f"      resume: {legacy_resume(l)}")
        if batch:
            print(f"  + {len(batch)} skill batch sessions (v4.x ...), shown with --all; "
                  f"tracker.py dismiss --batch hides them")
            if show_all:
                for l in batch:
                    print(f"    {l.get('name')}   resume: {legacy_resume(l)}")
        print()
    done = sum(1 for r in rows if r["state"] == "done")
    foot = [] if show_all else [f"{done} done hidden (--all shows them)"]
    if bad:
        foot.append(f"{bad} unreadable lines skipped")
    err = last_error()
    if err:
        foot.append(f"last hook error: {err}")
    if foot:
        print("; ".join(foot))
    return 0


def last_error():
    """The newest "hook error" line of tracker.log. With profiles, each profile's hook logs into its own folder:
    every profile folder's log (and home()'s) is read, and the newest line is prefixed with its profile label."""
    folders = [(home(), "")]
    for src in configured_profiles():
        if norm(src["dir"]) == norm(home()):
            folders[0] = (home(), src["label"])
        else:
            folders.append((src["dir"], src["label"]))
    best, best_t = "", None
    for d, label in folders:
        try:
            with open(os.path.join(d, "tracker.log"), encoding="utf-8", errors="replace") as f:
                lines = [l for l in f.read().splitlines() if "hook error" in l]
        except OSError:
            continue
        if not lines:
            continue
        t = parse_time(lines[-1].split(" ", 1)[0])
        if not best or (t and (best_t is None or t > best_t)):
            best, best_t = (label + ": " if label else "") + lines[-1], t
    return best


_PAGE_TROUBLE = re.compile(r"(\S+) page: (?:froze for |answers again |error |an open page stopped ).*")


def last_page_trouble():
    """The newest line of tracker.log, not older than 7 days, about the sessions page itself (it froze, had an error
    or stopped asking), else None. The page server writes them (tracker_web.PageWatch)."""
    try:
        with open(path("tracker.log"), encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        m = _PAGE_TROUBLE.fullmatch(line)
        at = m and parse_time(m[1])
        if at:
            return line if (now_local() - at).days < 7 else None
    return None


# ---------------------------------------------------------------- dismiss, lineage, selftest

def cmd_dismiss(args):
    if not args:
        print("usage: tracker.py dismiss <name or session id prefix>")
        return 2
    rows, legacy, _ = collect(show_all=True)
    if args == ["--batch"]:
        names = {(l.get("name"), l.get("session_id")) for l in legacy if is_batch(l)}
        try:
            all_rows = legacy_rows(strict=True)
        except (OSError, ValueError) as e:
            print(f"Cannot read tracker-legacy.json ({e}). Nothing changed.")
            return 1
        for l in all_rows:
            if (l.get("name"), l.get("session_id")) in names:
                l["dismissed"] = stamp()
        if names:
            save_legacy(all_rows)
        print(f"Dismissed {len(names)} skill batch rows.")
        return 0
    q = " ".join(args).strip().lower()
    hits = [r for r in rows if r["state"] != "running" and (r["intent"] != "done" or r["arrived"])
            and (r["id"].lower().startswith(q) or (not r["hidden"] and r["name"].lower() == q))]
    leg = [l for l in legacy if (l.get("name") or "").lower() == q]
    if len(hits) + len(leg) != 1:
        print(f"{len(hits) + len(leg)} matches for {q!r}; give the full name or a longer session id.")
        for r in hits:
            print(f"  {r['id']}  {r['name']}  {r['cwd']}")
        for l in leg:
            print(f"  (old Notion row)  {l.get('name')}  {l.get('cwd')}")
        return 1
    if hits:
        r = hits[0]
        # into the folder the row was read from (its own profile; WSL rows: the folder WSL is read with)
        append_json(os.path.join(r.get("source_dir") or home(), "session-intent.jsonl"),
                    {"at": stamp(), "session_id": r["id"], "intent": "done", "name": r["name"], "cwd": r["cwd"],
                     "by": "dismiss"})
        how = "already done: it is no longer under Moved in" if r["intent"] == "done" else "marked done"
        print(f"Dismissed {r['name']} ({how}). Undo: resume it and /park.")
    else:
        try:
            all_rows = legacy_rows(strict=True)
        except (OSError, ValueError) as e:
            print(f"Cannot read tracker-legacy.json ({e}). Nothing changed.")
            return 1
        for l in all_rows:
            if (l.get("name") or "").lower() == q and not l.get("dismissed"):
                l["dismissed"] = stamp()
                break
        save_legacy(all_rows)
        print(f"Dismissed old Notion row {leg[0].get('name')}.")
    return 0


def cmd_lineage(args):
    """Print the session IDs this session had before /clear, one per line (oldest first)."""
    if not args:
        return 2
    events, _ = read_jsonl(path("session-events.jsonl"))
    s = fold(events, [], alive=lambda p, t: None, titles=lambda f: "")
    r = s.get(args[0])
    for sid in (r["prev"] if r else []):
        print(sid)
    return 0


# the status words of selftest; in a terminal each has its colour
STATUS_COLOURS = {"OK": "32", "INFO": "33", "WARN": "38;5;208", "WARNING": "38;5;208", "FAIL": "31"}


def _console_mode(new=None):
    """The mode of the Windows console behind stdout, or with new, set it. None or False when the call is refused."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetStdHandle.argtypes, k32.GetStdHandle.restype = [wintypes.DWORD], wintypes.HANDLE
    k32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetConsoleMode.restype = wintypes.BOOL
    k32.SetConsoleMode.argtypes, k32.SetConsoleMode.restype = [wintypes.HANDLE, wintypes.DWORD], wintypes.BOOL
    h = k32.GetStdHandle(-11)   # standard output
    if new is not None:
        return bool(k32.SetConsoleMode(h, new))
    mode = wintypes.DWORD()
    return mode.value if k32.GetConsoleMode(h, ctypes.byref(mode)) else None


def _start_colour():
    """(colour, mode): whether to colour the status words, and the console mode to put back afterwards (None: nothing
    was changed). Colour only in a terminal, without NO_COLOR and TERM=dumb; a Windows console also needs virtual
    terminal processing, which an old one has off."""
    try:
        if not sys.stdout.isatty() or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
            return False, None
        if sys.platform != "win32":
            return True, None
        mode = _console_mode()
        if mode is None:
            return False, None
        if mode & 4:   # ENABLE_VIRTUAL_TERMINAL_PROCESSING
            return True, None
        return (True, mode) if _console_mode(mode | 4) else (False, None)
    except Exception:   # no isatty, a closed stream, no kernel32: plain text
        return False, None


def cmd_selftest():
    colour, mode = _start_colour()

    def say(word, text):
        """One status line: the word, padded to 6 characters outside its colour, then the text."""
        shown = f"\x1b[{STATUS_COLOURS[word]}m{word}\x1b[0m" if colour else word
        print(shown + " " * (6 - len(word)) + text)

    try:
        return _selftest(say)
    finally:
        if mode is not None:
            with contextlib.suppress(Exception):
                sys.stdout.flush()   # the codes must reach the console while it still reads them
            with contextlib.suppress(Exception):
                _console_mode(mode)


def _selftest(say):
    ok = True

    def check(cond, good, bad):
        nonlocal ok
        say("OK" if cond else "FAIL", good if cond else bad)
        ok = ok and cond

    check(sys.version_info >= (3, 8), f"python {sys.version.split()[0]}", "python 3.8 or newer needed")
    check(os.path.isdir(home()), f"data folder {home()}", f"data folder missing: {home()}")
    try:
        probe = path(".tracker-write-test")
        with open(probe, "w") as f:
            f.write("x")
        os.remove(probe)
        check(True, "data folder writable", "")
    except OSError as e:
        check(False, "", f"data folder not writable: {e}")
    mine = _repo().replace("\\", "/") + "/tracker.py"

    def setup_checks(folder, prefix, hint):
        """The hook and the session commands in one Claude folder."""
        try:
            with open(os.path.join(folder, "settings.json"), encoding="utf-8-sig") as f:
                hooks = json.load(f).get("hooks", {})
            hooks = hooks if isinstance(hooks, dict) else {}
        except (OSError, ValueError, AttributeError):
            hooks = {}
        for ev in ("SessionStart", "SessionEnd"):
            groups = hooks.get(ev, [])
            cmds = [str(h.get("command", "")) for g in (groups if isinstance(groups, list) else [])
                    if isinstance(g, dict) for h in g.get("hooks") or [] if isinstance(h, dict)]
            cmds = [c for c in cmds if os.path.normcase(c.rstrip()).endswith(os.path.normcase(mine + " hook"))]
            exe = cmds[0].split('"')[1] if cmds and cmds[0].startswith('"') else (cmds[0].split()[0] if cmds else "")
            has = bool(cmds) and os.path.isfile(exe)
            check(has, f"{prefix}{ev} hook installed for this clone",
                  f"{prefix}{ev} hook missing, pointing elsewhere, or its python is gone: {hint}")
        names = COMMANDS if os.name == "nt" else WSL_COMMANDS
        if from_dir:   # a replacement need not mention tracker.py: compare with what install would write now
            rules = os.path.join(folder, "tracker", RULES_FILE).replace("\\", "/")
            resume = profile_prefix(folder) + RESUME_WIN if prefix else RESUME_WIN
            old = differing(command_files(texts, folder, f"python {_repo()}/tracker.py".replace("\\", "/"),
                                          rules, resume, names))
            check(not old, f"{prefix}session commands match {from_dir}",
                  f"{prefix}installed commands differ from {from_dir} ({', '.join(old)}): {hint}")
            return
        stale = []
        for n in names:
            # fine when it names this clone's tracker.py, or install wrote it and it names none (WSL, your own set)
            body = "\n".join(_read_lines(os.path.join(folder, "commands", n)) or [])
            ours = MARK in body or MARK_V2 in body
            if os.path.normcase(mine) not in os.path.normcase(body) and (not ours or FIXED_PATH.search(body)):
                stale.append(n)
        check(not stale and os.path.isfile(os.path.join(folder, "tracker", "session-rules.md")),
              f"{prefix}session commands installed for this clone",
              f"{prefix}session commands missing or pointing elsewhere ({', '.join(stale) or 'session-rules.md'}): "
              + hint)

    from_dir, why = command_source()
    texts = {}
    if from_dir and not why:
        texts, own, why = load_templates(from_dir)
    if why:   # the machine file's own problem is reported below; here only the source folder's
        if from_dir:
            check(False, "", why)
        from_dir = ""
    elif from_dir:
        for line in rules_warnings(texts, own):
            say("WARNING", line[len("WARNING"):])   # the line's own first word, coloured
    folders, problems, _ = _setup_folders()
    source = _profiles_source() if problems else ""
    for p in problems:
        check(False, "", f"{source}: " + p)
    if not folders[0]["label"]:
        setup_checks(claude_dir(), "", "run python tracker.py install")
    else:
        if not any(s["home"] for s in folders):
            say("INFO", f'the default folder {default_home()} is not in "profiles": its sessions are not shown')
        for s in folders:
            d, pre = s["dir"], f"profile {s['label']}: "
            if not os.path.isdir(d):
                check(False, "", f"{pre}folder {d} does not exist")
                continue
            ev_n, bad_ev = read_jsonl(os.path.join(d, "session-events.jsonl"))
            in_n, bad_in = read_jsonl(os.path.join(d, "session-intent.jsonl"))
            say("INFO", f"{pre}{d}, {len(ev_n)} event lines, {len(in_n)} intent lines, {bad_ev + bad_in} unreadable")
            setup_checks(d, pre, f'run python tracker.py install --profile "{s["label"]}"')
    wsl = wsl_config() if os.name == "nt" and from_dir else None
    if wsl and not os.path.isdir(wsl["home"]):
        say("INFO", f"WSL commands not checked: {wsl['home']} cannot be read")
    elif wsl:   # WSL gets the folder's files only through wsl-setup, run on Windows
        old = differing(command_files(texts, *wsl_render_args(wsl["home"], wsl["distro"], wsl["user"]),
                                      WSL_COMMANDS))
        check(not old, f"WSL session commands match {from_dir}",
              f"WSL commands differ from {from_dir} ({', '.join(old)}): run python tracker.py wsl-setup "
              f"{wsl['distro']} {wsl['user']}")
    for v in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_PID"):
        if v in os.environ:
            say("OK", f"{v} is set")
        else:
            say("INFO", f"{v} not set (normal outside a Claude Code shell)")
    events, bad_e = read_jsonl(path("session-events.jsonl"))
    intents, bad_i = read_jsonl(path("session-intent.jsonl"))
    say("INFO", f"{len(events)} event lines, {len(intents)} intent lines, {bad_e + bad_i} unreadable")
    info, why = read_machine()   # never creates the file
    mp = machine_path()
    if info is None and not why:
        say("INFO", f'no machine file yet ({mp}); rows show "{machine_label()}" until the page server, install or '
            "python tracker.py machine creates it")
    elif info is None:
        check(False, "", f"machine file {mp} is unreadable ({why}): fix it, or delete it and run "
              "python tracker.py machine (this machine then gets a new id and loses its label, hubs and profiles; if "
              "you use your own commands, run install --from <folder> again)")
    else:
        label, zone = info.get("label"), info.get("timezone")
        check(valid_label(label) and valid_timezone(zone), f'machine "{label}", time zone {zone}',
              f"machine file {mp}: label or time zone not valid: run python tracker.py machine "
              '--label "<name>" --timezone <Area/City>')
    for key in CONNECTION_KEYS:   # where "hubs" and "profiles" are read from; never moves, never writes
        value, src = connection(key, info=info)
        if src == "machine" and value not in ([], None):
            say("INFO", f"{key}: read from {MACHINE_FILE}")
        elif src == "config" and value not in ([], None):
            say("INFO", f"{key}: read from tracker-config.json (moved to {MACHINE_FILE} at the next page server "
                "start or install)")
        try:
            copy = read_config(_connection_file(key)).get(key) if src == "machine" else None
        except Exception:   # a config nested too deep: the settings check below reports it
            copy = None
        if copy not in ([], None):
            say("INFO", f"{key} in tracker-config.json is ignored: {MACHINE_FILE} holds {key} (Reset to default "
                "removes the copy)")
    sfile = shared_path(SWITCH_FILE)
    if os.path.exists(sfile):
        records, problem = read_switches()
        check(not problem, f"{SWITCH_FILE}: {len(records)} moves between profiles", f"{problem}: {sfile}")
    cfile = shared_path("tracker-config.json")
    if os.path.exists(cfile):
        try:
            with open(cfile, encoding="utf-8-sig") as f:
                c = json.load(f)
            obj = isinstance(c, dict)
            c = c if obj else {}
            areas, ign = c.get("areas", []), c.get("ignore", [])
            shapes = isinstance(areas, list) and isinstance(ign, list)
            check(obj and shapes, f"settings: {len(areas) if shapes else 0} areas, "
                  f"{len(ignore_patterns(c)) if shapes else 0} ignored folders",
                  f"{cfile}: " + ("not a JSON object" if not obj else '"areas" and "ignore" must be lists'))
            if obj and "notify_after" in c:
                v = c["notify_after"]
                check(notify_after_ok(v), f"notify_after: {v} seconds",
                      f"notify_after must be a number from 0 to {NOTIFY_AFTER_MAX}, not {v!r}; {NOTIFY_AFTER} is used")
            if obj and "ask_paragraphs" in c:
                v = c["ask_paragraphs"]
                check(ask_paragraphs_ok(v), f"ask_paragraphs: {v}",
                      f"ask_paragraphs must be a whole number from 1 to {ASK_PARAGRAPHS_MAX}, not {v!r}; 1 is used")
            if obj and "ask_patterns" in c:
                pats, bad = ask_patterns(c)
                check(not bad, f"ask_patterns: {len(pats)} patterns",
                      "ask_patterns: skipped " + "; ".join(f"{p}: {why}" for p, why in bad))
            for key in ("notify", "notify_kinds", "notify_mute", "exclude_areas", "diff"):   # the page's rules
                if not obj or key not in c:
                    continue
                v = c[key]
                if key == "notify":   # any other value is still honoured by the reader: not a fault
                    if isinstance(v, bool):
                        check(True, f"notify: {'on' if v else 'off'}", "")
                    else:
                        say("INFO", "notify is not true or false; the page saves true or false")
                    continue
                try:
                    rule = _config_rule(key, v, c)
                except ImportError as e:   # the single-file WSL copy has no tracker_snapshot.py / tracker_web.py
                    mod = e.name or ("tracker_snapshot" if key == "exclude_areas" else "tracker_web")
                    say("INFO", f"{key}: not checked by this copy of tracker.py ({mod}.py is not beside it)")
                    continue
                check(not rule, f"{key}: valid", rule)
        except (OSError, ValueError) as e:
            check(False, "", f"{cfile} not readable, so no areas and nothing ignored: {e}")
    else:
        say("INFO", "no tracker-config.json (no project areas; python tracker.py areas --suggest proposes some)")
    err = last_error()
    if err:   # a warning, not a failure
        say("WARN", f"last hook error: {err}")
    else:
        say("OK", "no hook errors logged")
    trouble = last_page_trouble()
    if trouble:
        say("INFO", f"last page trouble: {trouble}")
    return 0 if ok else 1


# ---------------------------------------------------------------- phone view (written by the backup, issue #34)
# Each backup writes machines/<id>/README.md (this machine's Markdown tables) and the top README.md (the index of
# machine folders) into the backup clone, so the GitHub phone app shows the sessions, and pushes a dark screenshot
# from headless Edge to the machine's own orphan branch phone-view-<id> (latest only: one commit, force-pushed; the
# data branch never holds an image). Nothing in them depends on when the backup runs, so a day with no change makes
# no commit; Edge (about 20 s) runs only when the screenshot's page changed.

PHONE_MARK = "<!-- written by claude-tracker backup (phone view); each backup replaces this file -->"
# the image lines of a machine README; OQ6: if GitHub does not show the inline image, drop its line here
PHONE_IMAGE_MD = "![The sessions page in the dark theme]({link})\n\n[Open the screenshot]({link})"
PHONE_IMAGE = True  # tests turn the screenshot off
EDGE = (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")
PHONE_W, PHONE_TOP, PHONE_HEAD, PHONE_ROW, PHONE_MAX = 430, 52, 36, 50, 4000  # CSS px; rows have a fixed height
PHONE_GROUPS = (("running", "Running"), ("parked", "Parked"))  # only these (owner, 2026-12-10); headings as the page
PHONE_CSS = """*{box-sizing:border-box;margin:0}body{background:#0f1218;color:#e6e9ef;width:430px;
font:14px/1.3 "Segoe UI",system-ui,sans-serif}h1{height:52px;padding:14px 14px 0;font-size:20px}
h2{height:36px;padding:13px 14px 0;font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:#98a2b3}
h2 span{font-weight:400}.r{height:50px;padding:7px 14px 0;border-top:1px solid #262c38;background:#171b23}
.r p{display:flex;gap:8px;align-items:center;white-space:nowrap;overflow:hidden}
.n{flex:1;overflow:hidden;text-overflow:ellipsis;font-weight:600}.t{color:#98a2b3;font-size:12px}
.r p.s{display:block;margin-top:3px;color:#98a2b3;font-size:12px;text-overflow:ellipsis}
.d{width:8px;height:8px;border-radius:50%;flex:none;background:#98a2b3}.d.running{background:#12b76a}
.d.parked{background:#f79009}
.d.aborted{background:#d92d20}
.b{flex:none;background:#7c95ff;color:#fff;border-radius:999px;padding:0 7px;font-size:11px;font-weight:600}
.more{height:50px;padding:16px 14px 0;color:#98a2b3;font-size:12px}"""


def _phone_at(v):
    return v.astimezone().strftime("%Y-%m-%d %H:%M") if isinstance(v, dt.datetime) else ""


def comment_counts():
    """{session id: number of comments} from the page's tracker-comments.json ({} when missing or unreadable)."""
    try:
        with open(shared_path("tracker-comments.json"), encoding="utf-8") as f:
            c = json.load(f)
    except (OSError, ValueError, RecursionError):
        return {}
    return {k: len(v) for k, v in c.items() if isinstance(v, list)} if isinstance(c, dict) else {}


def phone_groups(rows, comments=None):
    """Running and Parked sessions only (headless and hidden rows left out; ended, done and old rows stay in the
    data backup but not in the phone view) as [(heading, items)], empty groups dropped, newest first as the page
    sorts them; ties broken by id, so the same data gives the same text. comments: {session id: count} (default
    comment_counts()); the phone view shows only how many comments a row has, never their text."""
    if comments is None:
        comments = comment_counts()
    if _store is None:
        index_hydrate()
    by_id = {r["id"]: r for r in rows}
    switches = read_switches()[0]
    g = {k: [] for k, _ in PHONE_GROUPS}
    for r in rows:
        k = r["state"]
        if r.get("hidden") or r.get("entrypoint") not in ("", "cli") or k not in g:
            continue
        role, x = switch_role(r, switches)
        if role == "moved":   # the profile it went to has its own row
            continue
        stale = k == "parked" and is_stale(r, last_typed(artifact_sources(by_id, r)))
        state = ("Park (stale)" if stale else k) + (", aborted" if r.get("aborted") else "")
        if role == "waiting":
            state = "waiting for " + x["to"]
        g[k].append({"name": r["name"] or r["id"], "host": "WSL" if r.get("host") == "wsl" else "Windows",
                     "state": state, "dot": "aborted" if r.get("aborted") else k,
                     "at": (r["start"] if k == "running" else r["intent_at"]) or r["start"],
                     "next": (r.get("handoff") or {}).get("next") or "",
                     "resume": "" if role == "waiting" else resume_cmd(r), "id": r["id"],
                     "no_conversation": bool(r.get("no_conversation")), "nothing_yet": bool(r.get("nothing_yet")),
                     "comments": sum(comments.get(i, 0) for i in [r["id"]] + list(r.get("owned") or []))})
    for k in g:
        # by the moment, not the text: Windows and WSL events can carry different UTC offsets
        g[k].sort(key=lambda i: (i["at"].timestamp() if isinstance(i["at"], dt.datetime) else 0, i["id"]),
                  reverse=True)
    return [(h, g[k]) for k, h in PHONE_GROUPS if g[k]]


def _md(s):  # one table cell of plain text
    return " ".join(str(s).split()).replace("|", "\\|").replace("<", "&lt;")


def _md_code(s):  # one table cell holding a command
    s = " ".join(str(s).split()).replace("`", "'").replace("|", "\\|")
    return f"`{s}`" if s else ""


def _why_no_resume(i):
    return NO_CONVERSATION if i.get("no_conversation") else NOTHING_YET if i.get("nothing_yet") else ""


def _bubble(i):  # the comment count after a name: " 💬 2", or "" (the text stays out of the phone view)
    return f" 💬 {i['comments']}" if i.get("comments") else ""


def phone_markdown(groups, link=""):
    """The README.md of one machine's folder in the backup repo (machines/<id>/README.md). link: the image's path
    relative to the repo (/../phone-view-<id>/phone-view.png), "" while no image of this machine is on the remote
    (no broken link)."""
    out = [PHONE_MARK, "", "# Claude sessions", "",
           "Written by each claude-tracker backup; the latest commit's time says when.", ""]
    if link:
        out += [PHONE_IMAGE_MD.format(link=link), ""]
    for h, items in groups:
        out += [f"## {h} ({len(items)})", "", "| Name | Host | State | Time | Next step | Resume |",
                "|---|---|---|---|---|---|"]
        out += [f"| {_md(i['name'])}{_bubble(i)} | {i['host']} | {i['state']} | {_phone_at(i['at'])} | {_md(i['next'])} | "
                f"{_md_code(i['resume']) or _why_no_resume(i)} |" for i in items]
        out.append("")
    if not groups:
        out.append("No sessions to show.")
    return "\n".join(out).rstrip("\n") + "\n"


def phone_html(groups):
    """A standalone dark page for the screenshot, and its height in CSS px (at most PHONE_MAX: past that the page
    ends with 'N more sessions in the table below')."""
    from html import escape as esc
    parts, y, shown, total = [], PHONE_TOP, 0, sum(len(items) for _, items in groups)
    for h, items in groups:
        if y + PHONE_HEAD + 2 * PHONE_ROW > PHONE_MAX:
            break
        parts.append(f"<h2>{esc(h)} <span>{len(items)}</span></h2>")
        y += PHONE_HEAD
        for i in items:
            if y + 2 * PHONE_ROW > PHONE_MAX:  # keep room for the "more" line
                break
            sub = " · ".join(x for x in (i["host"], i["state"], " ".join(i["next"].split())) if x)
            bubble = f'<span class="b">{_bubble(i).strip()}</span>' if i.get("comments") else ""
            parts.append(f'<div class="r"><p><b class="d {i["dot"]}"></b><span class="n">{esc(i["name"])}</span>{bubble}'
                         f'<span class="t">{esc(_phone_at(i["at"]))}</span></p><p class="s">{esc(sub)}</p></div>')
            y += PHONE_ROW
            shown += 1
    if shown < total:
        parts.append(f'<div class="more">{total - shown} more sessions in the table below</div>')
        y += PHONE_ROW
    if not total:
        parts.append('<div class="more">No sessions to show.</div>')
        y += PHONE_ROW
    page = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Claude sessions</title><style>'
            + PHONE_CSS + "</style></head><body><h1>Claude sessions</h1>" + "".join(parts) + "</body></html>\n")
    return page, y + 12


def phone_png(page, height, out):
    """Screenshot page (HTML text) with headless Microsoft Edge into the file out, at twice the pixels so it is
    sharp on a phone. Returns "" when done, else why not. Edge starts without a window, ends within 90 s
    (its whole process tree is killed after that), and uses a throwaway profile so an open Edge is not touched."""
    import urllib.parse
    edge = next((p for p in EDGE if os.path.isfile(p)), None) if os.name == "nt" else None
    if not edge:
        return "Microsoft Edge not found"
    tmp = tempfile.mkdtemp(prefix="tracker-phone-")
    try:
        src, png = os.path.join(tmp, "phone-view.html"), os.path.join(tmp, "phone-view.png")
        with open(src, "w", encoding="utf-8", errors="replace") as f:   # a title cut inside an emoji
            f.write(page)
        url = "file:///" + urllib.parse.quote(src.replace("\\", "/"), safe="/:")
        p = subprocess.Popen([edge, "--headless", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=2",
                              "--user-data-dir=" + os.path.join(tmp, "profile"), "--screenshot=" + png,
                              f"--window-size={PHONE_W},{height}", url],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
        try:
            p.wait(timeout=90)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, timeout=30,
                           creationflags=0x08000000)
            return "Edge took longer than 90 s"
        if not os.path.isfile(png) or not os.path.getsize(png):
            return f"Edge made no image (exit code {p.returncode})"
        shutil.copyfile(png, out)
        return ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def withdraw_phone_view(d, mid, remote_has):
    """The phone view failed: when you have hidden sessions, an older one must not go on showing them. Empties this
    machine's README and deletes the image. Returns (files changed, note)."""
    import tracker_backup
    own = os.path.join(d, "machines", mid, "README.md")
    if not may_leave({})[3]:
        return [], ""
    gone = tracker_backup.delete_image(d, mid) if PHONE_IMAGE and remote_has else ""
    note = f" (an old image may show a hidden session and is still there: {gone})" if gone else ""
    if not os.path.isfile(own):
        return [], note
    with open(own, "w", encoding="utf-8", newline="\n") as f:
        f.write(phone_markdown(phone_groups([]), ""))
    return ["machines/" + mid + "/README.md"], note


def write_phone_view(d, mid, remote_has):
    """The phone view of machine mid in the backup clone d. Returns (files, note): files are data-branch paths only
    (machines/<mid>/README.md, and README.md when the index was written); the image never enters the data branch.

    machines/<mid>/README.md gets the tables (phone_markdown) and, while this machine's image is on the remote, the
    PHONE_IMAGE_MD lines linking /../phone-view-<mid>/phone-view.png. The screenshot is made only when the page
    changed (its sha256 differs from the digest tracker_backup.image_digest reads), into a temp folder outside the
    clone, and pushed with tracker_backup.push_image to phone-view-<mid> (latest only), only when remote_has (the
    remote has the data branch; on an empty repo run_backup calls again after its first push). A failed screenshot,
    a refused image push or a remote that cannot be read keeps the old image (and its lines), adds
    " (phone view image skipped: <reason>)" and still writes the tables; the next backup tries again. With sessions you
    hid, or with WSL off, it takes the old image away instead: that one may still show them.

    The top README.md is rewritten as the index of machine folders (backup_index_markdown) when it is missing or
    holds PHONE_MARK; a README.md the owner wrote (in any encoding) is left alone with the note
    " (index skipped: the backup repo's README.md was not written by claude-tracker)". run_backup writes
    machine-settings.json first, so the index lists this machine."""
    import tracker_backup
    own_rel = "machines/" + mid + "/README.md"
    own = os.path.join(d, "machines", mid, "README.md")
    left, _, problem, unsure = may_leave({"": collect(show_all=True)[0]})
    note_hidden = f" (phone view shows no sessions: cannot read {MARKS_FILE}: {problem})" if problem else ""
    if not problem and _wsl_bad and wsl_config():
        note_hidden = f" (phone view shows no WSL sessions: {_wsl_bad[0]})"
    groups = phone_groups(left[""])
    link = "/../" + tracker_backup.image_branch(mid) + "/" + tracker_backup.IMAGE_FILE
    lines, note, why = False, "", ""
    if PHONE_IMAGE and remote_has:   # never before the data branch exists: run_backup's second pass adds the image
        page, height = phone_html(groups)
        digest = hashlib.sha256(page.encode("utf-8", "replace")).hexdigest()
        try:
            have = tracker_backup.image_digest(d, mid)
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:   # the remote cannot be read: no Edge
            why = str(e) if isinstance(e, RuntimeError) else f"image check failed: {str(e) or type(e).__name__}"
            note = f" (phone view image skipped: {why})"
            try:   # the lines stay as the README has them, so an unreachable remote never flips it
                with open(own, encoding="utf-8", errors="replace") as f:
                    lines = PHONE_IMAGE_MD.format(link=link) in f.read().replace("\r\n", "\n")
            except OSError:
                lines = False
        else:
            lines = bool(have)   # the old image stays on the remote whatever this run's screenshot does
            if have != digest:
                tmp = tempfile.mkdtemp(prefix="tracker-phone-")   # outside the clone: the image is never a data file
                try:
                    out = os.path.join(tmp, tracker_backup.IMAGE_FILE)
                    try:  # a failed screenshot (Edge cannot start, a copy fails) must still leave the tables written
                        why = phone_png(page, height, out)
                    except Exception as e:
                        why = str(e) or type(e).__name__
                    if not why:   # a refused push keeps the old image and IMAGE_REF; the next backup tries again
                        why = tracker_backup.push_image(d, mid, out, digest)
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
                if why:
                    note = f" (phone view image skipped: {why})"
                else:
                    lines = True
        if why and unsure:   # no new image, and an old one may show a hidden session: whoever pushed it
            lines, gone = False, tracker_backup.delete_image(d, mid)
            if gone is not None:
                note += (f" (an old image may show a hidden session and is still there: {gone})" if gone else
                         " (the old image was removed: it could show a hidden session)")
    os.makedirs(os.path.dirname(own), exist_ok=True)
    with open(own, "w", encoding="utf-8", errors="replace", newline="\n") as f:
        f.write(phone_markdown(groups, link if lines else ""))
    files = [own_rel]
    top = os.path.join(d, "README.md")
    try:   # read with replacement: a README in another encoding is the owner's, never a crash
        with open(top, encoding="utf-8", errors="replace") as f:
            old = f.read()
    except FileNotFoundError:
        old = ""
    except OSError as e:   # this machine's view is written: only the index waits for the next backup
        return files, note + f" (index skipped: {e})" + note_hidden
    if not old or PHONE_MARK in old:
        try:
            text = backup_index_markdown(backup_index_entries(d))
            with open(top, "w", encoding="utf-8", errors="replace", newline="\n") as f:
                f.write(text)
        except OSError as e:
            return files, note + f" (index skipped: {e})" + note_hidden
        files.append("README.md")
    else:
        note += " (index skipped: the backup repo's README.md was not written by claude-tracker)"
    return files, note + note_hidden


# ---------------------------------------------------------------- backup (optional, README "Back up")

def backup_dir():
    """The backup clone: in the default profile folder, so that a shell with CLAUDE_CONFIG_DIR set (a resumed work
    session) finds the same one as the daily task. Its log lines go beside it (backup_log)."""
    return os.environ.get("TRACKER_BACKUP") or os.path.join(default_home(), "tracker-backup")


# the allow-listed copy of tracker-machine.json in machines/<id>/ (safe_machine_settings); never named
# tracker-machine.json, so a copied clone can never be mistaken for a machine file
MACHINE_SETTINGS = "machine-settings.json"
BACKUP_NO_ID = ("this machine has no id yet (tracker-machine.json); start the sessions page once or run: "
                "python tracker.py machine")
BACKUP_BAD_ID = "the machine id in tracker-machine.json cannot be a folder name"
_MACHINE_ID = re.compile(r"[0-9A-Za-z][0-9A-Za-z_-]{0,63}")


def valid_machine_id(s):
    """True for a machine id that makes machines/<id>/ a safe folder and phone-view-<id> a valid ref: ASCII letters
    and digits, then also _ and -, at most 64 characters. Anything else (a path, a dot, a non-str) is False."""
    return isinstance(s, str) and _MACHINE_ID.fullmatch(s) is not None


def machine_for_backup():
    """(info, "") with the whole machine file content, or (None, why). Reads with read_machine() only: a backup never
    creates or rewrites the machine file (it refuses instead), so no id is made up on a read path. No file or no id
    -> BACKUP_NO_ID; an unreadable or non-object file -> read_machine()'s own reason; an id that cannot be a folder
    name -> BACKUP_BAD_ID. why has no "backup failed: " prefix (run_backup adds it). Never raises."""
    try:
        info, why = read_machine()
    except Exception as e:   # a file nested too deep raises RecursionError out of json
        return None, f"{MACHINE_FILE} cannot be read: {type(e).__name__}"
    if info is None:
        if not why or why == f'{MACHINE_FILE} has no "id"':
            return None, BACKUP_NO_ID
        return None, why
    if not valid_machine_id(info.get("id")):
        return None, BACKUP_BAD_ID
    return info, ""


def backup_folder_problem():
    """Why this process must not back up, or "". Without "profiles" the sessions are read from Claude Code's own folder
    (CLAUDE_CONFIG_DIR), but the clone and the machine id are the default folder's. A folder moved there for good (the
    default one holds no sessions) is backed up; when the default folder holds sessions too, this is a shell for another
    account, and its sessions must not go under this machine. No "backup failed: " prefix."""
    if os.environ.get("TRACKER_HOME") or norm(claude_dir()) == norm(default_home()) or configured_profiles():
        return ""
    if not any(os.path.isfile(os.path.join(default_home(), n))
               for n in ("session-events.jsonl", "session-intent.jsonl")):
        return ""
    return (f"CLAUDE_CONFIG_DIR is {claude_dir()}, but {default_home()} holds sessions too, so nothing was backed up; "
            "list both folders as profiles (README, Profiles), or run it without CLAUDE_CONFIG_DIR if those "
            "sessions are the ones to back up")


def profile_folder(label):
    """The folder name of a non-root profile under machines/<id>/profiles/: "<slug>-<hash6>". slug: the label
    lower-cased, every character outside [a-z0-9._-] made a -, - and . stripped from both ends, cut to 24 characters
    (lower() can make a label longer) and stripped again, "profile" when empty; hash6: the first 6 hex of the sha256
    of the casefolded label. Depends on the label only, never on list order; the hash keeps labels that slug alike
    apart, and a raw label (.., con, a trailing dot) can never become the folder name itself. A label with a lone
    surrogate (a hand edit) hashes too ("surrogatepass"); every other label gives the same bytes as plain UTF-8."""
    slug = re.sub(r"[^a-z0-9._-]", "-", str(label).lower()).strip("-.")[:24].strip("-.") or "profile"
    return f"{slug}-{hashlib.sha256(str(label).casefold().encode('utf-8', 'surrogatepass')).hexdigest()[:6]}"


def backup_sources():
    """(files, wsl): two lists of (source_abs_path, rel), rel a POSIX path relative to machines/<id>/ of the backup
    clone. The root profile (the default folder, else the first, as collect() picks it) gives the two session files
    at the top; every other profile, in profiles() order, gives them under profiles/<profile_folder(label)>/; then
    tracker-comments.json, tracker-legacy.json and tracker-config.json from shared_path() (run_backup writes the last
    one through backup_config, never as a copy). wsl: the WSL user's two
    session files as wsl/<name> when wsl_config() is set up, else []. Every candidate is listed whether it exists
    or not (the copier skips a missing one); nothing is created or opened here beyond what profiles() and
    wsl_config() read. The order is stable."""
    names = ("session-events.jsonl", "session-intent.jsonl", MARKS_FILE)
    sources, _ = profiles()
    root = next((s for s in sources if s["home"]), sources[0])
    files = [(os.path.join(root["dir"], n), n) for n in names]
    for src in sources:
        if src is not root:
            files += [(os.path.join(src["dir"], n), f"profiles/{profile_folder(src['label'])}/{n}") for n in names]
    files += [(shared_path(n), n) for n in ("tracker-comments.json", "tracker-legacy.json", "tracker-config.json")]
    w = wsl_config()
    wsl = [(os.path.join(w["home"], n), "wsl/" + n) for n in names] if w else []
    return files, wsl


BACKUP_CONFIG_SKIPPED = " (tracker-config.json not backed up: it cannot be read or does not parse as UTF-8 JSON)"


def backup_config(file):
    """What the backup writes as machines/<id>/tracker-config.json: a new dict of only the tracker's own settings
    (CONFIG_KEYS, in the file's order), never "hubs" or "profiles" (a hub address may carry a login; until the
    one-time move they can still be in this file) nor an unknown key. A blank file is {}. None when the file cannot be
    read, is not UTF-8 (UTF-16 from Windows PowerShell 5's Out-File or >, with or without a BOM) or does not parse as
    a JSON object: the caller copies nothing (never the raw bytes) and the rest of the backup goes on. Never raises."""
    try:
        with open(file, encoding="utf-8-sig") as f:
            text = f.read()
        if not text.strip():
            return {}
        cfg = json.loads(text)
    except (OSError, ValueError, RecursionError):   # UnicodeDecodeError is a ValueError
        return None
    if not isinstance(cfg, dict):
        return None
    return {k: v for k, v in cfg.items() if k in CONFIG_KEYS}


def _backup_json(obj):
    """The text of a JSON file of the backup clone: indent 2, non-ASCII characters as they are, a final newline. When
    UTF-8 cannot hold that text (a lone surrogate, left by a hand edit), every non-ASCII character is written as an
    escape instead: the JSON value is the same, so nothing is dropped."""
    text = json.dumps(obj, indent=2, ensure_ascii=False)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = json.dumps(obj, indent=2)
    return text + "\n"


def safe_machine_settings(info):
    """The content of machines/<id>/MACHINE_SETTINGS: a new dict built from an allow-list, never a copy of the
    machine file with keys deleted. Keys, in this order: "id" (as given; the caller passes machine_for_backup()'s
    dict, whose id is valid), "label" (stripped, when valid_label), "timezone" (when a text), "hubs" (each entry
    with a usable address: {"url": the normalised URL} plus "label" when the entry's label is valid_label; an
    address with a login, a query or a scheme other than http(s) drops the entry) and "profiles" ({"dir", "label"}
    of each entry whose dir and label are texts). hubs and profiles are read with connection(), so a machine before
    the one-time move backs up the values it uses; an empty list is left out. Nothing else can appear: no
    hub_tokens, hub_pending, setup_choice, timezone_set, new_install or unknown key, no other member of a hubs or
    profiles entry. Never reads tracker-hub.json, never writes, never raises on a value of the wrong type."""
    info = info if isinstance(info, dict) else {}
    out = {"id": info.get("id")}
    if valid_label(info.get("label")):
        out["label"] = info["label"].strip()
    if isinstance(info.get("timezone"), str):
        out["timezone"] = info["timezone"]
    hubs, raw = [], connection("hubs", info=info)[0]
    for e in raw if isinstance(raw, list) else []:
        url = _hub_entry_url(e)
        if url:
            hub = {"url": url}
            if valid_label(e.get("label")):
                hub["label"] = e["label"].strip()
            hubs.append(hub)
    if hubs:
        out["hubs"] = hubs
    profs, raw = [], connection("profiles", info=info)[0]
    for e in raw if isinstance(raw, list) else []:
        if isinstance(e, dict) and isinstance(e.get("dir"), str) and isinstance(e.get("label"), str):
            profs.append({"dir": e["dir"], "label": e["label"]})
    if profs:
        out["profiles"] = profs
    return out


def backup_index_entries(d):
    """[(id, label), ...] of the machine folders in the backup clone d, sorted by (label.casefold(), id): a folder
    machines/<name>/ counts when name passes valid_machine_id and it holds MACHINE_SETTINGS; its label is the file's
    label (stripped) when valid_label and the file's id equals the folder name, else "" (also for a file that
    cannot be read). No machines folder, or no d: []. Never raises; two machines that see one tree get the same
    list, whatever order the folders were written in."""
    base = os.path.join(d, "machines") if isinstance(d, str) else ""
    try:
        names = os.listdir(base) if base else []   # listdir, not glob: a [ in the clone path is not a pattern
    except OSError:
        return []
    out = []
    for name in names:
        f = os.path.join(base, name, MACHINE_SETTINGS)
        if not valid_machine_id(name) or not os.path.isfile(f):
            continue
        label = ""
        try:
            with open(f, encoding="utf-8-sig") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and data.get("id") == name and valid_label(data.get("label")):
                label = data["label"].strip()
        except (OSError, ValueError, RecursionError):
            pass
        out.append((name, label))
    return sorted(out, key=lambda e: (e[1].casefold(), e[0]))


def _md_link_text(s):
    """Plain text as the text of a Markdown link: a backslash before \\, `, *, _, [ and ] (so a ] in a label cannot
    end the link), then _md (white space, | and <)."""
    return _md(re.sub(r"([\\`*_\[\]])", r"\\\1", str(s)))


def backup_index_markdown(entries):
    """The top README.md of the backup repo: PHONE_MARK, a heading, one line, then one link per machine to
    machines/<id>/ with its label (the id when the label is empty), or a fixed line when there is none. Only links
    and labels: no time, no image, nothing that differs per machine or per run, so two machines that see one tree
    write the same bytes. write_phone_view rewrites it only when it is missing or holds PHONE_MARK (a README the
    owner wrote is left alone)."""
    lines = [PHONE_MARK, "", "# Claude sessions", "",
             "Each machine backs up into its own folder. Open one to see that machine's sessions.", ""]
    lines += ([f"- [{_md_link_text(label or mid)}](machines/{mid}/)" for mid, label in entries]
              or ["No machine has backed up here yet."])
    return "\n".join(lines) + "\n"


def cmd_backup():
    ok, msg = run_backup()
    print(msg)
    return 0 if ok else 1


def backup_log_file():
    """tracker.log of the default profile folder: where a backup writes its result and last_backup reads it,
    whichever profile the shell or page server runs in."""
    return os.path.join(default_home(), "tracker.log")


def backup_log(msg):
    try:
        append_line(backup_log_file(), (stamp() + " " + msg + "\n").encode("utf-8"))
    except OSError:
        pass


def links_export(old_file):
    """(text, note) for the backup's copy of the saved links and titles (old_file: the copy the clone has); text is
    None when that copy is to stay as it is. It holds session IDs, titles and links, no paths and no conversation text.
    Only sessions the list shows are added or updated, never one in an "exclude_areas" project or an "ignore" folder or
    of a profile that is no longer configured. Nothing is ever taken out of the copy, and an entry is merged with what
    the index knows, never replaced by it: the copy can be the only other place a deleted conversation's links are,
    and a rebuilt or half-read index must not drop them."""
    import tracker_index
    states = tracker_index.Index(shared_path(tracker_index.FILE), False, log).open()
    if states is None:
        return None, f" ({tracker_index.EXPORT} not updated: the saved index cannot be read)"
    old = tracker_index.read_export(old_file, _url_ok)
    if old is None:
        return None, f" ({tracker_index.EXPORT} not updated: the backup's copy cannot be read)"
    import tracker_snapshot as ts
    cfg, problem, _ = ts.shared_config()
    areas, excluded_names = [], set()
    if not problem and cfg.get("exclude_areas"):
        import tracker_web
        areas = tracker_web.areas(cfg)
        excluded_names, problem = ts.exclude_set(cfg.get("exclude_areas"), areas)
    if problem:
        return None, f" ({tracker_index.EXPORT} not updated: exclude_areas cannot be applied)"
    rows, legacy, _ = collect(show_all=True)
    listed = [([r["id"]] + r["prev"], r["cwd"], r["host"]) for r in rows]
    listed += [([legacy_id(l)], l.get("cwd"), "") for l in legacy if legacy_id(l)]
    allowed, excluded = {}, set()
    ignore = ignore_patterns(cfg)   # this cfg, checked above: collect() reads its own, {} when that read fails
    for ids, cwd, host in listed:
        name = ts.area_of({"cwd": cwd, "host": host}, areas) if excluded_names else None
        if ignored(cwd, ignore) or name is not None and ts.area_key(name) in excluded_names:
            excluded.update(ids)
        else:
            allowed.update(dict.fromkeys(ids, host))
    out = dict(old)
    read = {_sid_of(p) for p in states if not p.startswith(tracker_index.BACKUP)}
    for sid, e in tracker_index.entries(states).items():
        if sid in allowed and sid not in excluded:
            e = dict(e, host="wsl") if allowed[sid] == "wsl" else e
            if sid in out:   # an entry the index only has from an older copy does not rename the clone's
                e = tracker_index.merge(out[sid], e) if sid in read else tracker_index.merge(e, out[sid])
            out[sid] = e
    if not out and not os.path.isfile(old_file):
        return None, ""
    return tracker_index.export_text(out), ""


def run_backup():
    """Back up this machine into machines/<id>/ of the backup clone, commit what changed and push. Returns (ok,
    message).

    Under the clone's lock (one backup at a time: the scheduled task and Back up now) it first undoes git lock files,
    a rebase or a merge a killed run left, picks the data branch (a clone with no commit yet takes the remote's, else
    main: tracker_backup.data_branch), then syncs with the remote data branch before any file is written (other
    machines back up into the same repo; a commit of an earlier run that clashed with theirs is set aside, so the
    reset can never discard a file of this run). It then copies every configured profile's session files (the
    default folder's at the top of machines/<id>/, every other profile's under profiles/<profile_folder(label)>/),
    the WSL user's session files under wsl/ (skipped with a note, not failed, when WSL cannot be reached),
    tracker-comments.json and tracker-legacy.json as they are, and tracker-config.json's own settings only
    (backup_config: never "hubs" or "profiles"; a file that cannot be read or does not parse as UTF-8 JSON is not
    copied, with a note; a lone surrogate escape is kept: that file is then written with ASCII escapes,
    _backup_json); a missing source is skipped, never created (backup_sources). It writes
    machines/<id>/machine-settings.json from the allow-list (safe_machine_settings: never a token or a pending join)
    and the phone view, stages only the files it wrote (never a folder, never another machine's folder or an old
    top-level file) and pushes through tracker_backup (one rebase and retry when another machine pushed first, never
    forced). The phone view's image goes to the machine's own branch phone-view-<id>; on an empty
    repo it is pushed only after the first push made the data branch, and a second commit then adds the README image
    lines (its push failing is a note: the commit goes out with the next backup). A machine without a usable id is
    refused and its machine file is never created; a missing tracker_backup.py (a single-file copy) and a clone not
    on a branch are refused too. Every result is one "backup: ..." or "backup failed: ..." line in
    backup_log_file(), also for an exception nobody expected, since the scheduled task has no window; last_backup()
    reads it back for the page."""
    d = backup_dir()
    if not os.path.isdir(os.path.join(d, ".git")):
        msg = (f"backup failed: no clone at {d}; set it up with: git clone <your private repo URL> \"{d}\" "
               "(README, Back up)")
        backup_log(msg)
        return False, msg
    try:
        import tracker_backup   # beside tracker.py; imported here so a single-file copy still runs everything else
    except ImportError:
        msg = "backup failed: tracker_backup.py is missing beside tracker.py"
        backup_log(msg)
        return False, msg
    why = backup_folder_problem()
    if why:
        backup_log("backup failed: " + why)
        return False, "backup failed: " + why
    info, why = machine_for_backup()   # never ensure_machine(): a backup never creates the machine file
    if info is None:
        msg = "backup failed: " + why
        backup_log(msg)
        return False, msg
    mid = info["id"]
    top = os.path.join(d, "machines", mid)
    files, note, view_note = [], "", ""   # note: recover, sync, config, WSL notes in that order; view_note: phone view

    def copy(src, rel):
        if os.path.isfile(src):
            dst = os.path.join(top, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
            files.append(f"machines/{mid}/{rel}")

    def copy_config(src, rel):   # only the tracker's own settings, never a raw copy (it may hold "hubs" logins)
        if not os.path.isfile(src):
            return ""
        cfg = backup_config(src)
        if cfg is None:
            return BACKUP_CONFIG_SKIPPED
        text = _backup_json(cfg)   # built first: a failure never leaves a cut file behind
        dst = os.path.join(top, *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        files.append(f"machines/{mid}/{rel}")
        return ""

    try:
        with tracker_backup.lock(d):   # one backup per clone at a time; another holder raises BUSY
            note = tracker_backup.recover(d)   # git lock files, a rebase or a merge a killed run left
            branch = tracker_backup.data_branch(d)   # a clone with no commit yet takes the remote's branch
            if branch is None:
                raise RuntimeError("the backup clone is not on a branch")
            # before any file is written: a set-aside resets the clone to the remote branch
            remote_has, synced = tracker_backup.sync(d, branch)   # remote_has False: an empty repo (no data branch)
            note += synced
            sources, wsl = backup_sources()
            for src, rel in sources:
                if rel == "tracker-config.json":
                    note += copy_config(src, rel)
                else:
                    copy(src, rel)
            try:   # skipped, not failed, when WSL cannot be reached
                for src, rel in wsl:
                    copy(src, rel)
            except OSError as e:
                note += f" (WSL files skipped: {e})"
            os.makedirs(top, exist_ok=True)
            text = _backup_json(safe_machine_settings(info))
            with open(os.path.join(top, MACHINE_SETTINGS), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            files.append(f"machines/{mid}/{MACHINE_SETTINGS}")
            try:   # the saved links and titles, as text; a failure here never stops the data backup
                if os.path.isfile(shared_path("tracker-index.db")):
                    import tracker_index
                    dst = os.path.join(top, tracker_index.EXPORT)
                    text, why_not = links_export(dst)
                    note += why_not
                    if text is not None:
                        with open(dst + ".tmp", "w", encoding="utf-8", newline="\n") as f:
                            f.write(text)
                        _replace_retry(dst + ".tmp", dst)
                        files.append(f"machines/{mid}/{tracker_index.EXPORT}")
            except Exception as e:
                note += f" (saved links not backed up: {type(e).__name__})"
            viewed = False
            try:
                more, view_note = write_phone_view(d, mid, remote_has)
                files += more
                viewed = True
            except Exception as e:  # any failure of the phone view must leave the data backup to go on
                view_note = f" (phone view skipped: {e})"
                try:
                    more, gone = withdraw_phone_view(d, mid, remote_has)
                    files += more
                    view_note += gone
                except Exception as e2:
                    view_note += f" (an older one may show a hidden session: {e2})"
            stamp = "backup " + now_local().isoformat(timespec="seconds")
            changed = tracker_backup.commit(d, files, stamp)
            pushed = tracker_backup.push(d, branch)
            if not remote_has and pushed and viewed and PHONE_IMAGE:
                try:   # an empty repo: the image only now that the data branch exists, then its README lines
                    more, view_note = write_phone_view(d, mid, True)
                    if more and tracker_backup.commit(d, more, stamp):
                        pushed = tracker_backup.push(d, branch)
                except Exception as e:  # the data is on the remote; a leftover commit goes out with the next push
                    view_note = f" (phone view skipped: {e})"
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        backup_log(f"backup failed: {e}")
        return False, f"backup failed: {e}"
    except Exception as e:  # a bug must still leave its line in tracker.log: the scheduled task has no window
        msg = f"backup failed: {type(e).__name__}: {e}"
        backup_log(msg)
        return False, msg
    done = ("committed " + changed) if changed else "nothing changed"
    if pushed:
        done += ", " + pushed
    msg = "backup: " + done + note + view_note
    backup_log(msg)
    return True, msg


def web_url(remote):
    """The web page of a git remote address, for a link: https://host/owner/repo from an https or ssh address
    (any login in it dropped, ".git" removed); "" for anything else (a local path, a file:// address)."""
    r = (remote or "").strip()
    m = re.match(r"^(?:ssh://)?[\w.-]+@([\w.-]+)[:/](?:\d+/)?([\w.-]+/[\w.-]+?)(?:\.git)?/?$", r)
    if not m:
        m = re.match(r"^https?://(?:[^@/]*@)?([\w.-]+(?::\d+)?)/([\w./-]+?)(?:\.git)?/?$", r)
    return f"https://{m.group(1)}/{m.group(2)}" if m else ""


def backup_url():
    """The backup repo's web page, from origin in the clone's .git/config (read as a file: no git process on
    every page refresh), or ""."""
    try:
        with open(os.path.join(backup_dir(), ".git", "config"), encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return ""
    m = re.search(r'\[remote "origin"\][^\[]*?^\s*url\s*=\s*(\S+)', text, re.M)
    return web_url(m.group(1)) if m else ""


def last_backup():
    """From backup_log_file(): the time of the last good backup and the last attempt, for the page, and the backup
    repo's web page. {"ok_at": iso or "", "last_at": iso or "", "last": message or "", "set": bool, "url": str}"""
    out = {"ok_at": "", "last_at": "", "last": "", "set": os.path.isdir(os.path.join(backup_dir(), ".git")),
           "url": backup_url()}
    try:
        with open(backup_log_file(), encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return out
    for line in lines:
        at, _, msg = line.partition(" ")
        if not (msg.startswith("backup: ") or msg.startswith("backup failed: ")):
            continue
        out["last_at"], out["last"] = at, msg
        if msg.startswith("backup: "):
            out["ok_at"] = at
    return out


def _not_running():
    return ("The sessions page is not running. Start it by double-clicking "
            + os.path.join(os.path.dirname(os.path.abspath(__file__)), "sessions.cmd")
            + " (or the claude-session-tracker shortcut in the Start menu).")


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cmd, args = (argv[0], argv[1:]) if argv else ("list", [])
    if cmd == "hook":
        return cmd_hook()
    if cmd in ("list", "--all", "--json"):
        return cmd_list(args if cmd == "list" else argv)
    if cmd == "dismiss":
        return cmd_dismiss(args)
    if cmd == "lineage":
        return cmd_lineage(args)
    if cmd == "selftest":
        return cmd_selftest()
    if cmd == "backup":
        return cmd_backup()
    if cmd == "wsl-setup":
        return cmd_wsl_setup(args)
    if cmd == "install":
        return cmd_install(args)
    if cmd == "machine":
        return cmd_machine(args)
    if cmd == "hub":
        return cmd_hub(args)
    if cmd == "hub-serve":
        return cmd_hub_serve(args)
    if cmd == "uninstall":
        return cmd_uninstall(args)
    if cmd == "areas":
        return cmd_areas(args)
    if cmd == "status":
        return cmd_status()
    if cmd == "mark":
        return cmd_mark(args)
    if cmd == "note":
        return cmd_note(args)
    if cmd == "intents":
        return cmd_intents()
    if cmd == "exclude":
        return cmd_exclude(args)
    if cmd == "asks":
        return cmd_asks(args)
    if cmd == "open-app":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        try:   # usually under pythonw (the URL scheme): nothing can be shown, so errors go to tracker.log
            import tracker_web
            done = tracker_web.open_app()
        except Exception as e:
            log(f"notifications: open-app: {e!r}")
            return 1
        if done:
            print(done)
            return 0
        print(_not_running())
        return 1
    if cmd == "update":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        try:   # the single-file WSL copy has no tracker_update.py
            import tracker_update
            import tracker_web
        except ImportError as e:
            print(f"update: {e.name} is missing beside tracker.py; run it from the clone", file=sys.stderr)
            return 1
        return tracker_update.command(args, running=tracker_web.already_running)
    if cmd == "open":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import tracker_web
        if tracker_web.already_running():
            import webbrowser
            webbrowser.open(f"http://127.0.0.1:{tracker_web.PORT}/")
            print(f"Opened http://127.0.0.1:{tracker_web.PORT}/ in your browser.")
            return 0
        print(_not_running())
        return 0
    if cmd == "mcp":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        try:   # the single-file WSL copy has no tracker_mcp.py
            import tracker_mcp
        except ImportError as e:
            print(f"mcp: {e.name} is missing beside tracker.py; run it from the clone", file=sys.stderr)
            return 1
        return tracker_mcp.serve(args)
    if cmd in ("move-setup", "move-out", "session-pull", "session-check"):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        try:   # the single-file WSL copy has no tracker_pack.py
            import tracker_pack
        except ImportError as e:
            print(f"{cmd}: {e.name} is missing beside tracker.py; run it from the clone", file=sys.stderr)
            return 1
        return tracker_pack.main(cmd, args)
    if cmd == "serve":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import tracker_web
        return tracker_web.serve(args)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
