"""Local Claude Code session tracker (README.md).

Commands:
  python tracker.py install [--profile <label>]   set this Windows machine up: hooks and the session commands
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
  python tracker.py open            open that page in the browser (when the server is running)
  python tracker.py open-app        open the installed app "Claude sessions" (else like open); run by a
                                    notification click through the claude-tracker: URL scheme
  python tracker.py backup          copy the three data files below into the backup clone, commit, push
  python tracker.py wsl-setup <distro> <user>   also track the Claude sessions of that WSL user (README)
  python tracker.py areas --suggest [--write]   propose project areas for the page from your past sessions
  python tracker.py asks [--test "<text>"]      sessions whose last reply asks you something; try a pattern
  python tracker.py status | mark park|done | intents | exclude <file>...
                                    used by the session commands /park, /close, /done, /can-close, /handoff

Data (all in ~/.claude, override the folder with env TRACKER_HOME):
  session-events.jsonl   start/end lines, written by the hook
  session-intent.jsonl   park/done lines, written by `mark` (/park, /close) and dismiss
  tracker-legacy.json    old Notion rows with no session ID, shown until parked or dismissed
  tracker.log            hook errors
  tracker-comments.json  comments on session rows, written by the page (POST /api/comment)
  tracker-config.json    your settings (optional): "areas" (page filters), "ignore" (folders never tracked),
                         "diff" (the diff button's command), "notify" (false: no Windows notifications),
                         "notify_after" (seconds before a notification),
                         "ask_patterns" (when a reply counts as asking you),
                         "profiles" (several Claude config folders, README "Profiles"),
                         "hubs" (where to send this machine's sessions) and
                         "exclude_areas" (areas never sent)
  tracker-machine.json   this machine's id, label and time zone, and "hub_tokens" (one token per hub, never in
                         tracker-config.json) and "hub_pending" (a Join hub from the page that the hub has not
                         accepted yet: hub address and code time, never the token), "setup_choice" (the answer to
                         the page's one-time first-run choice: single, create or join) and "new_install" (written
                         once when the file is created: true when none of the tracker's data files existed yet);
                         created by serve, install,
                         machine, hub --add or the page's Join hub; never backed up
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

Standard library only. There is no network unless you configure a hub (README "Hubs (v2)"): then the page server
sends this machine's snapshot to each hub in "hubs" that has a token here (tracker_push.py), and to nothing else.
The page server listens on the network only in hub mode (README "Hub mode": Create hub on the page, or at least one
machine added, decided when the server starts). Then other machines reach only POST /api/push, and with the viewer key the read-only
/all and /api/all.
The hook touches no other process and starts no child.
Only `backup` (a daily scheduled task, install-backup-task.ps1, or the page's Back up now button) runs git, which pushes to
your own private backup repo; its clone is ~/.claude/tracker-backup (env TRACKER_BACKUP overrides it).
"""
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
    """The Claude folders to read: ([{"dir", "label", "home"}, ...], problems). Never raises. Without a usable
    "profiles" list in the default folder's tracker-config.json, one source: home() with label "" (today)."""
    if cfg is None:
        cfg = read_config(os.path.join(default_home(), "tracker-config.json"))
    if not isinstance(cfg, dict):
        cfg = {}
    fallback = [{"dir": home(), "label": "", "home": True}]
    raw = cfg.get("profiles")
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
                      "tracker-wsl.json", "tracker-hub.json")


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
    """True when the page should offer the one-time first-run choice: hub mode off, no hub in tracker-config.json
    (cfg, when given, is used instead of reading the file), a usable machine file with no recorded choice, and a
    new install. Never raises; a choice that cannot be recorded is never offered."""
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
# "hubs" (a list of {"url"}) lives in the shared tracker-config.json; the tokens only in tracker-machine.json under
# "hub_tokens" ({url: token}), so a copied config never carries one. Nothing here opens a connection: the page server
# sends (tracker_push.py); this file only reads and writes the two JSON files.
# "hub_pending" in tracker-machine.json ({url: {"created": <UTC seconds>, "expired": <bool>}}) records a Join hub from
# the page that the hub has not accepted yet; it never holds the token. hub_store and hub_unstore are the bodies of
# `hub --add` and `hub --remove`, so the page and the CLI write the same files the same way.

HUB_USAGE = "usage: python tracker.py hub [--add <url> --token <token> | --remove <url>]"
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


def hubs_config(cfg=None):
    """(urls, problems): the normalised URLs of the shared config's "hubs" in config order, and why each skipped
    entry was skipped. Never raises."""
    try:
        if cfg is None:
            cfg = read_config()
        if not isinstance(cfg, dict):
            cfg = {}
        raw = cfg.get("hubs")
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


def hub_list(cfg=None):
    """[{"url", "host", "token"}] for each configured hub in config order; token None when this machine has none
    for it; "waiting": True is added for a page join no hub has accepted yet. [] when no hub is configured (then the machine file is not read). Never raises."""
    try:
        urls = hubs_config(cfg)[0]
        if not urls:
            return []
        info = read_machine()[0]   # one read for both: the tokens and the waiting joins come from the same file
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


def _write_config(file, cfg, existed):
    """Write the shared config (UTF-8, indent 2) through a unique temp file and os.replace, after a .bak-<time>
    copy of the old file when there was one. Returns "" or the error text."""
    import uuid
    tmp = os.path.join(os.path.dirname(file), f".tracker-config-{os.getpid()}-{uuid.uuid4().hex}.tmp")
    try:
        os.makedirs(os.path.dirname(file), exist_ok=True)
        if existed:
            shutil.copyfile(file, f"{file}.bak-{now_local():%Y%m%d-%H%M%S}")
        with open(tmp, "x", encoding="utf-8", newline="\n") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
            f.write("\n")
        _replace_retry(tmp, file)
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return str(e)
    return ""


def _shared_config_for_write():
    """(file, cfg, existed, problem) for a command that changes the shared config: a missing or blank file is {};
    a file that does not parse as a JSON object is a problem (nothing may be written over it)."""
    file = shared_path("tracker-config.json")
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
    except (OSError, ValueError):
        return file, None, True, bad
    if not isinstance(cfg, dict):
        return file, None, True, bad
    return file, cfg, True, ""


def _hub_show():
    file = shared_path("tracker-config.json")
    urls, problems = hubs_config()
    tokens = hub_tokens()
    for u in urls:
        print(f"{u}  token {mask_token(tokens[u])}" if u in tokens else f"{u}  no token")
    if not urls:
        print("No hubs configured. Add one with: python tracker.py hub --add <url> --token <token>")
    for p in problems:
        print(f"skipped: {p}")
    for u in tokens:
        if u not in urls:
            print(f"token without a hub in tracker-config.json: {u} (remove it with: python tracker.py hub --remove "
                  f"{u})")
    if _shared_config_for_write()[3]:
        print(f"{file} is not valid JSON (python tracker.py selftest says why): no hubs are read from it.")
    why = read_machine()[1]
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
    first spelling of a URL wins. {} for anything else. Never raises."""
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
        return out
    except Exception:
        return {}


def pending_joins():
    """{url: {"created": int UTC seconds, "expired": bool}}: the page joins the hub has not accepted yet, from
    tracker-machine.json "hub_pending" (never the token). {} when the file or the key is missing or unusable. Never
    creates or writes the file; never raises."""
    try:
        return _pending_of(read_machine()[0])
    except Exception:
        return {}


def _hub_store_core(u, token, pending):
    """The body of `hub --add` for a normalised URL and a valid token: (outcome, problem) as hub_store."""
    file, cfg, existed, bad = _shared_config_for_write()
    if bad:
        return None, bad
    p = machine_path()
    info = ensure_machine()
    why = ""
    for _ in range(5):   # another process may have created the file a moment ago and not finished writing it
        if info is not None:
            break
        time.sleep(0.05)
        info, why = read_machine()
    if info is None:
        return None, (f"Cannot read {p} ({why or 'cannot be created'}). Fix it, or delete it: python tracker.py "
                      "machine then creates a new file, which gives this machine a new id.")
    tokens = info["hub_tokens"] if isinstance(info.get("hub_tokens"), dict) else {}
    same = [k for k in tokens if hub_url(k) == u]
    raw_pending = info["hub_pending"] if isinstance(info.get("hub_pending"), dict) else {}
    same_pending = [k for k in raw_pending if hub_url(k) == u]
    hubs = cfg["hubs"] if isinstance(cfg.get("hubs"), list) else []
    present = any(_hub_entry_url(e) == u for e in hubs)
    token_set = same == [u] and tokens[u] == token
    want = None if pending is None else {"created": pending, "expired": False}
    if want is None:
        pending_ok = not same_pending
    else:
        pending_ok = same_pending == [u] and raw_pending[u] == want
    if present and token_set and pending_ok:
        return "already", ""
    if not (token_set and pending_ok):   # one token per machine per hub: older keys for this URL go
        new = dict(info)
        if not token_set:
            new["hub_tokens"] = dict({k: v for k, v in tokens.items() if k not in same}, **{u: token})
        if not pending_ok:
            left = {k: v for k, v in raw_pending.items() if k not in same_pending}
            if want is not None:
                left[u] = want
            if left:
                new["hub_pending"] = left
            else:
                new.pop("hub_pending", None)
        err = _write_machine(new)
        if err:
            return None, f"Cannot write {p}: {err}"
    if not present:
        hubs = list(hubs)
        for n, e in enumerate(hubs):
            if isinstance(e, str) and hub_url(e) == u:   # the design doc's bare-string shape, converted in place
                hubs[n] = {"url": u}
                break
        else:
            hubs.append({"url": u})
        err = _write_config(file, dict(cfg, hubs=hubs), existed)
        if err:
            return None, f"Cannot write {file}: {err}"
    return "added", ""


def hub_store(url, token, pending=None):
    """What `hub --add` writes, without printing: the URL into the shared config's "hubs", the token into
    tracker-machine.json "hub_tokens". Returns ("added" | "already", "") or (None, problem); a bad URL, token or
    pending writes nothing. With pending (the creation time of a join code, UTC seconds) a "hub_pending" entry
    {"created", "expired": False} is set for the page's Join hub; without it any "hub_pending" entry of this URL is
    dropped, so a token from a hub-made join code replaces a waiting page join. Never holds the token in a problem."""
    u = hub_url(url)
    if u is None:
        return None, _bad_hub_text(url)
    if not valid_token(token):
        return None, _BAD_TOKEN_TEXT
    if pending is not None and not _valid_created(pending):
        return None, _BAD_PENDING_TEXT
    with _machine_lock:
        return _hub_store_core(u, token, pending)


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
    if outcome == "already":
        print(f"Already configured: {u}")
        return 0
    print(f"Added {u} (token {mask_token(token)}). Restart the page server (Settings > Restart server) so it starts "
          "sending.")
    return 0


def _hub_remove_core(u, marker=None):
    """The body of `hub --remove` for a normalised URL: (lines, code, removed), the lines `hub --remove` prints, in
    order. marker None drops the URL's "hub_pending" entry; a dict sets it instead (an expired join)."""
    lines = []
    file, cfg, existed, bad = _shared_config_for_write()
    if bad:
        return [bad], 1, False
    removed, code = False, 0
    hubs = cfg.get("hubs")
    if isinstance(hubs, list):
        kept = [e for e in hubs if _hub_entry_url(e, bare=True) != u]
        if len(kept) != len(hubs):
            err = _write_config(file, dict(cfg, hubs=kept), existed)
            if err:
                return [f"Cannot write {file}: {err}"], 1, False
            lines.append(f"Removed {u} from {file}.")
            removed = True
    p = machine_path()
    info, why = read_machine()   # never ensure_machine: --remove creates no machine file
    if why:
        lines.append(f"Cannot read {p} ({why}): the token for {u} was not removed.")
        code = 1
    elif info is not None:
        tokens = info["hub_tokens"] if isinstance(info.get("hub_tokens"), dict) else None
        rest = {k: v for k, v in tokens.items() if hub_url(k) != u} if tokens is not None else None
        token_gone = rest is not None and len(rest) != len(tokens)
        raw_pending = info["hub_pending"] if isinstance(info.get("hub_pending"), dict) else {}
        same_pending = [k for k in raw_pending if hub_url(k) == u]
        new = dict(info)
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
        if token_gone or marker is not None or same_pending:
            err = _write_machine(new)
            if err:
                return lines + [f"Cannot write {p}: {err}"], 1, removed
            if token_gone:
                lines.append(f"Removed the token for {u} from {p}.")
                removed = True
            elif marker is None:
                lines.append(f"Removed the pending join for {u} from {p}.")
                removed = True
    if not removed and not code:
        lines.append(f"Not configured: {u}")
    return lines, code, removed


def hub_unstore(url):
    """What `hub --remove` does, without printing: (removed, problem). A non-empty problem means the removal did not
    finish, even when removed is True (the hub left the config but the machine file could not be read)."""
    u = hub_url(url)
    if u is None:
        return False, _bad_hub_text(url)
    with _machine_lock:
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
    created only on the code made at that time. only_unlisted: act only when a readable tracker-config.json does not
    list the hub, judged inside the lock that a join holds while it stores the hub (so a join in the middle of
    storing is never taken for a finished expiry). "" or a problem."""
    u = hub_url(url)
    if u is None:
        return _bad_hub_text(url)
    with _machine_lock:
        p = machine_path()
        info, why = read_machine()
        if why:
            return f"Cannot read {p} ({why})."
        entry = _pending_of(info).get(u)
        if entry is None or entry["expired"] or (created is not None and entry["created"] != created):
            return ""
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
        lines, code, _ = _hub_remove_core(u)
    for line in lines:
        print(line)
    return code


def cmd_hub(args):
    """hub [--add <url> --token <token> | --remove <url>]: list the hubs this machine sends its sessions to (tokens
    masked), add one (URL to the shared config's "hubs", token to tracker-machine.json "hub_tokens") or remove one.
    Every value is checked before any file is written or created."""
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
        print("Restart the page server (Settings > Restart server) to turn hub mode on.")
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
        print("Restart the page server (Settings > Restart server) to turn hub mode off.")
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
                    rows.append(json.loads(line))
                except ValueError:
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


COMMANDS = ("park.md", "close.md", "done.md", "can-close.md", "handoff.md", "sessions.md")
WSL_COMMANDS = COMMANDS[:-1]  # WSL has no page to open: no /sessions
RESUME_WIN = 'cd "<folder>"; claude --resume "<session id>"'


def _repo():
    return os.path.dirname(os.path.abspath(__file__))


MARK = "<!-- written by claude-tracker (tracker.py install / wsl-setup); edit the template in its repo -->"


def read_rule(p):
    """The permission pattern that lets a command read file p without asking: ~/... under the home folder
    (Windows or Linux), else //<absolute path> (Claude Code's form for a path from the root)."""
    p = p.replace("\\", "/")
    home = os.path.expanduser("~").replace("\\", "/").rstrip("/")
    if p.startswith("/home/") and p.count("/") >= 3:      # a WSL path rendered on Windows
        return "~/" + p.split("/", 3)[3]
    if p.lower().startswith(home.lower() + "/"):
        return "~/" + p[len(home) + 1:]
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


def write_owned(files):
    """Write {path: text}. A file that differs and was not written by an install before (no MARK line) is
    kept as <name>.bak-<time> first. Returns the file names written."""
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


def install_commands(home_dir, run, rules_path, resume, names):
    """The session commands and the rules they read, filled in for one machine (Windows or a WSL user)."""
    files = {os.path.join(home_dir, "tracker", "session-rules.md"):
             render(_template("docs", "session-rules.md"), run, rules_path, resume)}
    for n in names:
        files[os.path.join(home_dir, "commands", n)] = render(_template("commands", n), run, rules_path, resume)
    return write_owned(files)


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
    refusal is a message for exit 2 (an unknown label, or a label with no profiles); the label is never a path."""
    sources, problems = profiles()
    configured = [s for s in sources if s["label"]]
    if not configured:
        if label is not None:
            return [], problems, (f'install --profile needs "profiles" in '
                                  f'{os.path.join(default_home(), "tracker-config.json")} (README, Profiles)')
        return [{"dir": claude_dir(), "label": "", "home": True}], problems, ""
    if label is None:
        return configured, problems, ""
    want = label.strip().casefold()
    hit = [s for s in configured if s["label"].casefold() == want]
    if not hit:
        return [], problems, (f'unknown profile "{label.strip()}"; configured: '
                              + ", ".join(s["label"] for s in configured))
    return hit, problems, ""


def _hook_command(repo):
    py = sys.executable.replace("\\", "/")
    if os.path.basename(py).lower().startswith("pythonw"):
        py = py[: -len(os.path.basename(py))] + "python.exe"
    q = (lambda s: f'"{s}"' if any(c.isspace() for c in s) else s)
    return f"{q(py)} -I -S {repo}/tracker.py hook"


def cmd_install(args):
    """install [--profile <label>]: set this Windows machine up: the start/end hook in settings.json and the session
    commands (/park, /close, /done, /can-close, /handoff, /sessions) in commands/, filled in with this clone's path,
    in ~/.claude, or in every profile folder of "profiles" (or the one named). Also creates tracker-machine.json.
    Run it again after moving the clone or pulling a new version."""
    if not (args == [] or (len(args) == 2 and args[0] == "--profile" and args[1].strip())):
        print("usage: python tracker.py install [--profile <label>]")
        return 2
    if os.name != "nt":
        print("install sets up Windows. For WSL run, in Windows PowerShell: python tracker.py wsl-setup <distro> <user>")
        return 1
    repo = _repo().replace("\\", "/")
    if any(c.isspace() for c in repo):
        print(f"The clone is in a folder with a space ({repo}). Clone it to a path without spaces, "
              "for example C:/tools/claude-tracker, and run install from there.")
        return 1
    folders, problems, refusal = _setup_folders(args[1] if args else None)
    if refusal:
        print(refusal)
        return 2
    failed = bool(problems)
    for p in problems:
        print(f"tracker-config.json: {p}")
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
        resume = RESUME_WIN if src["home"] else config_dir_prefix(cd) + RESUME_WIN
        written = install_commands(cd, f"python {repo}/tracker.py", rules, resume, COMMANDS)
        print(pre + (f"Wrote {', '.join(written)} to {os.path.join(cd, 'commands')} and {os.path.join(cd, 'tracker')}. "
                     if written else "Session commands already up to date. ")
              + (f"Set the hook for {', '.join(added)} in {settings} (backup next to it). " if added
                 else "The hook was already there. ")
              + ("" if with_profiles else
                 "New Claude Code sessions are tracked from now on; restart open ones to include them."))
    info = ensure_machine()
    if info is None:
        print(f"Cannot read {machine_path()}: run python tracker.py selftest")
    else:
        print(f'Machine "{info.get("label")}", time zone {info.get("timezone")} ({machine_path()}); '
              "change them with python tracker.py machine")
    if with_profiles:
        print("New Claude Code sessions are tracked from now on; restart open ones to include them.")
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
        print(f"tracker-config.json: {p}")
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
        cmds = [os.path.join(cd, "commands", n) for n in COMMANDS]
        for f in cmds + [os.path.join(cd, "tracker", "session-rules.md")]:
            lines = _read_lines(f)
            if lines is not None and MARK in lines:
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
    if not os.path.isdir(home_w):
        print(f"Not found: {home_w}. Start that WSL user once (wsl -d {distro} -u {user}) and run Claude Code there.")
        return 1
    settings = os.path.join(home_w, "settings.json")
    run = f"/usr/bin/python3 -I -S /home/{user}/.claude/tracker/tracker.py"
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
    resume = f'wsl -d {distro} -u {user} --cd "<folder>" -- bash -lic "claude --resume <session id>"   (PowerShell)'
    commands = install_commands(home_w, run, f"/home/{user}/.claude/tracker/session-rules.md", resume, WSL_COMMANDS)
    print(f"Copied tracker.py to {home_w}\\tracker\\. "
          + (f"Wrote {', '.join(commands)} (/park, /close, /done, /can-close, /handoff for WSL). " if commands
             else "WSL session commands already up to date. ")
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
    cfg = read_config(file)
    existed = os.path.exists(file)
    if existed and not cfg and args[1:] == ["--write"]:
        with open(file, encoding="utf-8-sig", errors="replace") as f:
            if f.read().strip():
                print(f"{file} is not valid JSON (python tracker.py selftest says why). Fix it first, so its other "
                      "settings are not lost; nothing written.")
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
              + "\n\nSave it with: python tracker.py areas --suggest --write   (or edit the file by hand; rename or"
              " merge areas freely)")
        return 0
    err = _write_config(file, new, existed)   # temp file + os.replace: a reader never sees it blank or half-written
    if err:
        print(f"\nCould not write {file}: {err}. The old file is unchanged.")
        return 1
    print(f"\nWrote {file}" + (" (the old one is kept as .bak-<time>)" if existed else "")
          + ". The page shows the areas at its next refresh.")
    return 0


# ---------------------------------------------------------------- session commands
# status, mark, intents and exclude: what /park, /close, /done, /can-close and /handoff run (commands/*.md,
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


def transcript_facts(file):
    """The latest custom title, and the first cwd and its timestamp."""
    title, cwd, started = "", "", None
    try:
        with open(file, "rb") as f:
            for line in f:
                if b'"custom-title"' not in line and (cwd or b'"cwd"' not in line):
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(o, dict):
                    continue
                if o.get("type") == "custom-title" and o.get("customTitle"):
                    title = o["customTitle"]
                if not cwd and o.get("cwd"):
                    cwd, started = o["cwd"], parse_time(o.get("timestamp"))
    except OSError:
        pass
    return title, cwd, started


def strip_done(name):
    while name.lower().startswith("done - "):
        name = name[7:]
    return name


def session_name(tr):
    """(name without "Done - ", folder): the custom title, else <folder>-YYMMDD."""
    title, cwd, started = transcript_facts(tr) if tr else ("", "", None)
    cwd = cwd or os.getcwd()
    name = strip_done(title)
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
    if sid:
        name, _ = session_name(find_transcript(sid))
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
            if me and oid and oid == me["id"]:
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


def handoff_for(cwd, sids):
    """The HANDOFF*.md in cwd whose Owner line names one of sids: (file, next step, pending)."""
    if not cwd or not os.path.isdir(cwd):
        return None
    sids = {s.lower() for s in sids}
    for f in sorted(glob.glob(os.path.join(cwd, "*.md"))):
        if not os.path.basename(f).lower().startswith("handoff"):
            continue
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        m = _OWNER.match(lines[0]) if lines else None
        if not m or m.group(1).lower() not in sids:
            continue
        steps = section_items(lines, "next step")
        questions = section_items(lines, "open question")
        first = ""
        for s in steps:
            t = _TOP_ITEM.match(s)
            if t:
                first = _OPEN_BOX.sub("", t.group(2).strip())
                break
        return {"file": f, "next": first, "pending": len(steps) + len(questions)}
    return None


# ---------------------------------------------------------------- fold

_titles = {}  # transcript -> (size, mtime, title); transcripts are large, read one again only when it changed


def transcript_title(file):
    """Latest custom title (/rename or -n) in a transcript, or ''."""
    title = ""
    try:
        st = os.stat(file)
        key = (st.st_size, st.st_mtime_ns)
        if _titles.get(file, ())[:2] == key:
            return _titles[file][2]
        with open(file, "rb") as f:
            for line in f:
                if b'"custom-title"' in line[:80]:
                    try:
                        title = json.loads(line).get("customTitle") or title
                    except ValueError:
                        pass
        _titles[file] = key + (title,)
    except (OSError, TypeError, ValueError):
        pass
    return title


def blank_rec(sid):
    return {"id": sid, "cwd": "", "pid": 0, "entrypoint": "", "name": "", "transcript": "", "first": None,
            "start": None, "end": None, "end_reason": "", "intent": "", "intent_at": None,
            "intent_name": "", "name_at": None, "names": [], "prev": [], "hidden": False,
            "marks": [], "starts": [], "links": [], "host": ""}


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
            if e.get("event") == "start" and e.get("source") in ("startup", "resume"):
                r["cwd"] = e["cwd"]
            else:
                drifted.setdefault(sid, e["cwd"])
        if e.get("host"):
            r["host"] = e["host"]
        if e.get("event") == "start":
            r["first"] = r["first"] or t
            r["start"], r["pid"] = t, e.get("pid") or 0
            r["entrypoint"] = e.get("entrypoint") or r["entrypoint"]
            r["transcript"] = e.get("transcript") or r["transcript"]
            if e.get("name"):
                r["name"], r["name_at"] = e["name"], t
                r["names"].append(e["name"])
            if e.get("source") == "clear":
                link_clear(s, r, t)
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
        r["name"] = (r["intent_name"] or r["name"] or titles(r["transcript"])
                     or os.path.basename(r["cwd"].rstrip("\\/")) or r["id"][:8])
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
        files += [(f, "wsl", wsl["home"])
                  for f in glob.glob(os.path.join(glob.escape(os.path.join(wsl["home"], "sessions")), "*.json"))]
    for f, host, folder in files:
        try:
            with open(f, encoding="utf-8") as fh:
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
        if (wsl_alive(wsl, pid, d.get("procStart")) if host else alive(pid, started)) is not True:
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
        r["cwd"] = r["cwd"] or e["cwd"]
        if e["name"] and not e["derived"]:  # what the window's title bar shows now, /rename included
            r["names"].append(r["name"])
            r["name"] = e["name"]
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
    for e in live:
        if e["status"] == "waiting":
            why, episode = e["waiting_for"] or "waiting for you", None
        elif e["asks"]:
            why, episode = "asks: " + one_line(e["asks"], 120), "asks: " + e["asks"]
        else:
            continue
        out[e["id"]] = {"pid": e["pid"], "host": e["host"], "cwd": e["cwd"], "since": e["since"],
                        "name": e["name"] or os.path.basename(e["cwd"].rstrip("\\/")) or e["id"][:8],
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
    with _ask_lock:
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
# transcript -> (size and time when read, bytes read, the last of those bytes, publishes);
# transcripts are large, so only added bytes are read
_artifacts = {}
TAIL_BYTES = 1024
_artifacts_lock = threading.Lock()


_found = {}  # session ID -> (transcript or "", when searched); a search looks in every project folder
_wsl_projects = []  # the WSL projects folder while WSL is read (set by collect)
FIND_AGAIN_SECONDS = 300


def transcript_of(sid, known):
    """The transcript of a session: the path its start event gave, else found by ID."""
    if known and os.path.isfile(known):
        return known
    if not isinstance(sid, str) or not _SID.fullmatch(sid):
        return ""
    f, when_found = _found.get(sid, ("", None))
    if when_found is None or (f and not os.path.isfile(f)) or \
            (not f and time.monotonic() - when_found > FIND_AGAIN_SECONDS):
        hits = [h for p in [path("projects")] + _profile_projects + _wsl_projects
                for h in glob.glob(os.path.join(glob.escape(p), "*", sid + ".jsonl"))]
        f = hits[0] if hits else ""
        _found[sid] = (f, time.monotonic())
    return f


def _read_artifacts(file):
    """Every artifact publish in a transcript, in order."""
    st = os.stat(file)
    stat = (st.st_size, st.st_mtime_ns)
    seen = _artifacts.get(file)
    if seen and seen[0] == stat:
        return seen[3]
    _, done, tail, found = seen or (None, 0, b"", [])
    found = list(found)  # the remembered state changes only after a complete read
    with open(file, "rb") as f:
        f.seek(done - len(tail))
        if st.st_size < done or f.read(len(tail)) != tail:  # not the file read before: start over
            done, found = 0, []
            f.seek(0)
        for line in f:
            if not line.endswith(b"\n"):
                break  # still being written; read it next time
            done += len(line)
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
        tail = f.read(n)
    _artifacts[file] = (stat, done, tail, found)
    return found


def artifact_sources(s, r):
    """(transcript, until) of a session and of the IDs it had before /clear. What an earlier ID published
    after it was resumed belongs to that ID alone."""
    out = [(transcript_of(r["id"], r["transcript"]), None)]
    for sid, linked in r["links"]:
        o = s.get(sid)
        out.append((transcript_of(sid, o["transcript"] if o else ""), resumed_after(o, linked) if o else None))
    return out


def artifacts_of(sources):
    """Artifacts published in these (transcript, until) sources, newest first, one per link, without the pages
    deleted in any of them."""
    out, read, gone = {}, [], set()
    with _artifacts_lock:
        for f, until in sources:
            if not f:
                continue
            try:
                found = _read_artifacts(f)
            except FileNotFoundError:
                _artifacts.pop(f, None)
                continue
            except OSError:  # locked for a moment: show what was read before
                found = _artifacts[f][3] if f in _artifacts else []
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
    global _wsl_projects, _profile_projects, _alias
    sources, _ = profiles()
    cfg = wsl_config() if wsl else None
    _wsl_projects = [os.path.join(cfg["home"], "projects")] if cfg else []
    if len(sources) == 1 and not sources[0]["label"]:   # no profiles configured: today's call
        live = live_sessions(wsl=cfg)
    else:
        live = live_sessions(wsl=cfg, dirs=[src["dir"] for src in sources])   # once over every folder
    _profile_projects = [os.path.join(src["dir"], "projects") for src in sources if norm(src["dir"]) != norm(home())]
    fold_src = next((src for src in sources if src["home"]), sources[0])   # WSL is read together with this one
    label = machine_label()
    old = legacy_rows()
    ignore = ignore_patterns()
    rows, folded, aliases, bad = [], [], {}, 0
    for src in sources:
        w = cfg if src is fold_src else None
        mine = live if len(sources) == 1 else {k: e for k, e in live.items()
                                               if (e["host"] == "wsl" and w) or (not e["host"] and e["dir"] == src["dir"])}
        s, got, b, alias = _collect_source(src["dir"], w, mine, old, show_all, ignore)
        folded.append(s)
        aliases.update(alias)
        bad += b
        for r in got:
            r["machine"] = label
            r["profile"] = src["label"] if len(sources) > 1 and r["host"] != "wsl" else ""
            r["source_dir"] = src["dir"]
        rows += got
    _alias = aliases
    # an old Notion row is replaced as soon as the tracker has seen the same session (name + folder)
    marked = {(norm(r["cwd"]), base_name(n)) for s in folded for r in s.values() for n in r["names"] + [r["name"]]}
    legacy = [l for l in old
              if not l.get("dismissed") and not any(legacy_id(l) in s for s in folded)
              and not ignored(l.get("cwd"), ignore)
              and (norm(l.get("cwd")), base_name(l.get("name"))) not in marked]
    return rows, legacy, bad


def _collect_source(folder, cfg, live, old, show_all, ignore):
    """One profile folder's (sessions by id, rows, unreadable lines, /clear aliases); cfg: wsl_config() when WSL is
    read together with this folder, else None."""
    events, bad_e = read_jsonl(os.path.join(folder, "session-events.jsonl"))
    intents, bad_i = read_jsonl(os.path.join(folder, "session-intent.jsonl"))
    if cfg:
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
             "wsl": session_costs(os.path.join(cfg["home"], COST_DIR), want["wsl"]) if cfg else {}}
    rows = []
    for r in s.values():
        if r["hidden"] and not show_all:
            continue
        if ignored(r["cwd"], ignore):
            continue
        headless = r["entrypoint"] not in ("", "cli")
        if headless and not show_all:
            continue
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
            r["handoff"] = handoff_for(local, [r["id"]] + r["prev"])
        rows.append(r)
    return s, rows, bad_e + bad_i, alias


_BATCH = re.compile(r"^v\d+\.\d+")


def is_batch(l):
    return bool(_BATCH.match(l.get("name") or ""))


def legacy_resume(l):
    target = l.get("session_id") or l.get("name")
    return f'cd "{l.get("cwd")}"; claude --resume "{target}"' if l.get("cwd") else f'claude --resume "{target}"'


def save_legacy(rows):
    tmp = shared_path("tracker-legacy.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=1, ensure_ascii=False)
    os.replace(tmp, shared_path("tracker-legacy.json"))


def config_dir_prefix(d):
    """PowerShell that makes claude use the profile folder d (profiles() rejects a folder with a double quote, a $ or
    a backtick, which would end or expand inside the "...")."""
    return '$env:CLAUDE_CONFIG_DIR = "' + d + '"; '


def resume_cmd(r):
    w = r.get("wsl")
    if r.get("host") == "wsl" and w:  # claude is on PATH only in a login shell there
        cd = f' --cd "{r["cwd"]}"' if r["cwd"] else ""
        return f'wsl -d {w["distro"]} -u {w["user"]}{cd} -- bash -lic "claude --resume {r["id"]}"'
    # a row of a profile folder other than the default one resumes with that folder as Claude's config folder.
    # Without profiles, home() (CLAUDE_CONFIG_DIR) is the one folder and gets none, as before; with profiles it is
    # decided against default_home() only, so a run from a work shell prints the same command as any other.
    src = r.get("source_dir")
    skip = src and (norm(src) == norm(default_home()) or (norm(src) == norm(home()) and not configured_profiles()))
    pre = config_dir_prefix(src) if src and r.get("host") != "wsl" and not skip else ""
    if r["cwd"]:
        return pre + f'cd "{r["cwd"]}"; claude --resume "{r["id"]}"'
    return pre + f'claude --resume "{r["id"]}"'


def when(t):
    if not t:
        return ""
    t = t.astimezone()
    return t.strftime("%H:%M") if t.date() == now_local().date() else t.strftime("%d %b %H:%M")


def cmd_list(args):
    show_all = "--all" in args or "all" in args
    rows, legacy, bad = collect(show_all)
    if "--json" in args:
        out = [{k: (v.isoformat() if isinstance(v, dt.datetime) else v) for k, v in r.items()} for r in rows]
        print(json.dumps({"sessions": out, "legacy": legacy}, indent=1, default=str))
        return 0
    groups = [("RUNNING", ["running"]), ("PARKED", ["parked"]),
              ("NOT PARKED (ended without /park or /close)", ["exited", "crashed"])]
    if show_all:
        groups.append(("DONE", ["done"]))
    key = lambda r: r["start"] or r["intent_at"] or r["end"] or dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    for title, states in groups:
        g = sorted((r for r in rows if r["state"] in states), key=key, reverse=True)
        print(f"{title} ({len(g)})")
        for r in g:
            if r["state"] == "running":
                info = f"since {when(r['start'])}"
            elif r["state"] == "parked":
                info = f"parked {when(r['intent_at'])}"
            elif r["state"] == "done":
                info = f"done {when(r['intent_at'])}"
            elif r["state"] == "exited":
                info = f"exited {when(r['end'])}"
            else:
                info = f"no exit recorded (crash or reboot) since {when(r['start'])}"
            h = r.get("handoff")
            if h:
                info += f", {h['pending']} pending"
            print(f"  {r['name']}   {r['cwd'] or '(folder unknown)'}   {info}")
            if h and h["next"] and r["state"] != "running":
                print(f"      next:   {h['next'][:160]}")
            if r["state"] != "running":
                print(f"      resume: {resume_cmd(r)}")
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
    hits = [r for r in rows if r["state"] != "running" and r["intent"] != "done"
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
        print(f"Dismissed {r['name']} (marked done). Undo: resume it and /park.")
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


def cmd_selftest():
    ok = True

    def check(cond, good, bad):
        nonlocal ok
        print(("OK    " if cond else "FAIL  ") + (good if cond else bad))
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
        stale = [n for n in names if os.path.normcase(mine)
                 not in os.path.normcase("\n".join(_read_lines(os.path.join(folder, "commands", n)) or []))]
        check(not stale and os.path.isfile(os.path.join(folder, "tracker", "session-rules.md")),
              f"{prefix}session commands installed for this clone",
              f"{prefix}session commands missing or pointing elsewhere ({', '.join(stale) or 'session-rules.md'}): "
              + hint)

    folders, problems, _ = _setup_folders()
    for p in problems:
        check(False, "", "tracker-config.json: " + p)
    if not folders[0]["label"]:
        setup_checks(claude_dir(), "", "run python tracker.py install")
    else:
        if not any(s["home"] for s in folders):
            print(f'INFO  the default folder {default_home()} is not in "profiles": its sessions are not shown')
        for s in folders:
            d, pre = s["dir"], f"profile {s['label']}: "
            if not os.path.isdir(d):
                check(False, "", f"{pre}folder {d} does not exist")
                continue
            ev_n, bad_ev = read_jsonl(os.path.join(d, "session-events.jsonl"))
            in_n, bad_in = read_jsonl(os.path.join(d, "session-intent.jsonl"))
            print(f"INFO  {pre}{d}, {len(ev_n)} event lines, {len(in_n)} intent lines, {bad_ev + bad_in} unreadable")
            setup_checks(d, pre, f'run python tracker.py install --profile "{s["label"]}"')
    for v in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_PID"):
        if v in os.environ:
            print(f"OK    {v} is set")
        else:
            print(f"INFO  {v} not set (normal outside a Claude Code shell)")
    events, bad_e = read_jsonl(path("session-events.jsonl"))
    intents, bad_i = read_jsonl(path("session-intent.jsonl"))
    print(f"INFO  {len(events)} event lines, {len(intents)} intent lines, {bad_e + bad_i} unreadable")
    info, why = read_machine()   # never creates the file
    mp = machine_path()
    if info is None and not why:
        print(f'INFO  no machine file yet ({mp}); rows show "{machine_label()}" until the page server, install or '
              "python tracker.py machine creates it")
    elif info is None:
        check(False, "", f"machine file {mp} is unreadable ({why}): fix it, or delete it and run "
              "python tracker.py machine (this machine then gets a new id)")
    else:
        label, zone = info.get("label"), info.get("timezone")
        check(valid_label(label) and valid_timezone(zone), f'machine "{label}", time zone {zone}',
              f"machine file {mp}: label or time zone not valid: run python tracker.py machine "
              '--label "<name>" --timezone <Area/City>')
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
        except (OSError, ValueError) as e:
            check(False, "", f"{cfile} not readable, so no areas and nothing ignored: {e}")
    else:
        print("INFO  no tracker-config.json (no project areas; python tracker.py areas --suggest proposes some)")
    err = last_error()
    print(f"INFO  last hook error: {err}" if err else "OK    no hook errors logged")
    return 0 if ok else 1


# ---------------------------------------------------------------- phone view (written by the backup, issue #34)
# Each backup also writes README.md (Markdown tables) and phone-view.png (a dark screenshot from headless Edge) into
# the backup clone, so the GitHub phone app shows the sessions. Nothing in them depends on when the backup runs, so
# a day with no change makes no commit; Edge (about 20 s) runs only when the screenshot's page changed.

PHONE_MARK = "<!-- written by claude-tracker backup (phone view); each backup replaces this file -->"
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
.d.parked{background:#f79009}.b{flex:none;background:#7c95ff;color:#fff;border-radius:999px;padding:0 7px;font-size:11px;font-weight:600}.more{height:50px;padding:16px 14px 0;color:#98a2b3;font-size:12px}"""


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
    g = {k: [] for k, _ in PHONE_GROUPS}
    for r in rows:
        k = r["state"]
        if r.get("hidden") or r.get("entrypoint") not in ("", "cli") or k not in g:
            continue
        g[k].append({"name": r["name"] or r["id"], "host": "WSL" if r.get("host") == "wsl" else "Windows",
                     "state": k, "dot": k, "at": (r["start"] if k == "running" else r["intent_at"]) or r["start"],
                     "next": (r.get("handoff") or {}).get("next") or "", "resume": resume_cmd(r), "id": r["id"],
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


def _bubble(i):  # the comment count after a name: " 💬 2", or "" (the text stays out of the phone view)
    return f" 💬 {i['comments']}" if i.get("comments") else ""


def phone_markdown(groups, digest="", image=False):
    """README.md for the backup repo. digest: the hash of the page phone-view.png was made from."""
    out = [PHONE_MARK] + ([f"<!-- phone-view {digest} -->"] if digest else []) + ["", "# Claude sessions", "",
           "Written by each claude-tracker backup; the latest commit's time says when.", ""]
    if image:
        out += ["![The sessions page in the dark theme](phone-view.png)", ""]
    for h, items in groups:
        out += [f"## {h} ({len(items)})", "", "| Name | Host | State | Time | Next step | Resume |",
                "|---|---|---|---|---|---|"]
        out += [f"| {_md(i['name'])}{_bubble(i)} | {i['host']} | {i['state']} | {_phone_at(i['at'])} | {_md(i['next'])} | "
                f"{_md_code(i['resume'])} |" for i in items]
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
        with open(src, "w", encoding="utf-8") as f:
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


def write_phone_view(d):
    """Write README.md, and phone-view.png when its page changed, into the backup clone d. Returns (files, note).
    A README.md not written by the tracker is left alone. A failed screenshot keeps the old image and the old hash,
    so the next backup tries again."""
    readme, png = os.path.join(d, "README.md"), os.path.join(d, "phone-view.png")
    try:
        with open(readme, encoding="utf-8") as f:
            old = f.read()
    except FileNotFoundError:
        old = ""
    if old and PHONE_MARK not in old:
        return [], " (phone view skipped: the backup repo's README.md was not written by claude-tracker)"
    groups = phone_groups(collect(show_all=True)[0])
    page, height = phone_html(groups)
    digest = hashlib.sha256(page.encode("utf-8")).hexdigest()
    m = re.search(r"<!-- phone-view ([0-9a-f]{64}) -->", old)
    have, note = (m.group(1) if m else ""), ""
    if digest != have or not os.path.isfile(png):
        try:  # a failed screenshot (Edge cannot start, a copy fails) must still leave the tables written
            why = phone_png(page, height, png) if PHONE_IMAGE else "-"
        except Exception as e:
            why = str(e) or type(e).__name__
        if why:
            digest = have
            if why != "-":
                note = f" (phone view image skipped: {why})"
    image = os.path.isfile(png)
    with open(readme, "w", encoding="utf-8", newline="\n") as f:
        f.write(phone_markdown(groups, digest if image else "", image))
    return ["README.md"] + (["phone-view.png"] if image else []), note


# ---------------------------------------------------------------- backup (optional, README "Back up")

BACKUP_FILES = ("session-events.jsonl", "session-intent.jsonl", "tracker-legacy.json", "tracker-comments.json")


def backup_dir():
    return os.environ.get("TRACKER_BACKUP") or path("tracker-backup")


def cmd_backup():
    ok, msg = run_backup()
    print(msg)
    return 0 if ok else 1


def run_backup():
    """Copy the data files into the backup clone, commit when they changed, and push (also an earlier
    commit whose push failed). Returns (ok, message). Every result goes to tracker.log, since the scheduled
    task has no window; last_backup() reads it back for the page."""
    d = backup_dir()
    if not os.path.isdir(os.path.join(d, ".git")):
        msg = f"backup failed: no clone at {d}; set it up with: git clone <your private repo URL> \"{d}\" (README, Back up)"
        log(msg)
        return False, msg

    def git(*a):
        return subprocess.run(["git", "-C", d, *a], capture_output=True, text=True, timeout=120,
                              creationflags=0x08000000 if os.name == "nt" else 0)  # CREATE_NO_WINDOW

    try:
        src_of = lambda f: shared_path(f) if f in ("tracker-legacy.json", "tracker-comments.json") else path(f)
        files = [f for f in BACKUP_FILES if os.path.isfile(src_of(f))]
        for f in files:
            shutil.copyfile(src_of(f), os.path.join(d, f))
        note, cfg = "", wsl_config()
        if cfg:  # skipped, not failed, when WSL cannot be reached
            try:
                for f in ("session-events.jsonl", "session-intent.jsonl"):
                    src = os.path.join(cfg["home"], f)
                    if os.path.isfile(src):
                        os.makedirs(os.path.join(d, "wsl"), exist_ok=True)
                        shutil.copyfile(src, os.path.join(d, "wsl", f))
                        files.append("wsl/" + f)
            except OSError as e:
                note = f" (WSL files skipped: {e})"
        try:
            more, why = write_phone_view(d)
            files, note = files + more, note + why
        except Exception as e:  # any failure of the phone view must leave the data backup to go on
            note += f" (phone view skipped: {e})"
        if files:
            git("add", "--", *files)
        if git("diff", "--cached", "--quiet").returncode == 0:
            done = "nothing changed"
        else:
            changed = ", ".join(git("diff", "--cached", "--name-only").stdout.split())
            r = git("commit", "-q", "-m", "backup " + now_local().isoformat(timespec="seconds"))
            if r.returncode:
                raise RuntimeError("commit failed: " + (r.stderr or r.stdout).strip()[:300])
            done = "committed " + changed
        if git("rev-parse", "-q", "--verify", "HEAD").returncode == 0:
            r = git("push", "-q", "origin", "HEAD")
            if r.returncode:
                raise RuntimeError(done + "; push failed: " + r.stderr.strip()[:300])
            done += ", pushed"
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        log(f"backup failed: {e}")
        return False, f"backup failed: {e}"
    log("backup: " + done + note)
    return True, "backup: " + done + note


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
    """From tracker.log: the time of the last good backup and the last attempt, for the page, and the backup
    repo's web page. {"ok_at": iso or "", "last_at": iso or "", "last": message or "", "set": bool, "url": str}"""
    out = {"ok_at": "", "last_at": "", "last": "", "set": os.path.isdir(os.path.join(backup_dir(), ".git")),
           "url": backup_url()}
    try:
        with open(path("tracker.log"), encoding="utf-8", errors="replace") as f:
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
    if cmd == "serve":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import tracker_web
        return tracker_web.serve(args)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
