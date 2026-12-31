"""The document this machine pushes to each of its hubs (v2 phase 2, D-30).

    {"format": 1, "machine": {"id", "label", "timezone"}, "version": "<tracker_version()>", "rows": [...]}

The sender (tracker_push.py) stamps "sent" on it. Everything here is a pure function (except tracker_version(), which
asks git): no network, no file writes, and no import of the page server (tracker_web) or of the sender. The page server passes in what snapshot() built.

Hash (D-31): SHA-256 of the document without "sent", serialised with json.dumps(sort_keys=True,
separators=(",", ":"), ensure_ascii=False) and encoded as UTF-8.

Never sent: comment text (only the count, D-17), "repos" and "diff" (D-18), legacy and batch rows (D-19), and rows of
an area listed in "exclude_areas" (D-21); any doubt about "exclude_areas" stops the document (fail closed).

Each row carries "asks", a bool (True only for a session that asks you), never the question text (D-25);
asking(status) gives the asking session ids for the page server's join.
"""
import hashlib
import json
import math
import os
import re
import subprocess

import tracker as t

FORMAT = 1
MOVES_MAX = 20   # tracker_news.MAX_OFFERS; this module imports neither it nor the sender
GROUPS = ("running", "parked", "notparked", "done")
KEEP = ("kind", "id", "name", "cwd", "state", "start", "end", "marked", "end_reason", "mark", "next", "pending",
        "handoff", "resume", "artifacts", "headless", "host", "cost", "prev", "machine", "profile", "asks")
FLAGS = ("aborted", "stale")   # beside "state", which hubs a version behind keep reading as before
AREA_NAME_MAX = 40   # tracker_web.areas() cuts area names to this length
MACHINE_PROBLEM = "tracker-machine.json missing or unreadable (python tracker.py selftest)"
_CONFIG_PROBLEM = t.CONFIG_UNREADABLE

_version_cache = {}
_HERE = os.path.dirname(os.path.abspath(__file__))
_DESCRIBE = re.compile(r"(v\d+\.\d+\.\d+)-(\d+)-g([0-9a-f]{4,40})")


def area_re(folder, env):
    """Port of the page's areaRe (tracker_page.html): the folder itself or any folder below it, case-insensitive,
    "\\" as "/", a trailing "/" ignored; "~" and "~/x" mean any user's home folder. Ends in (/|\\Z), not (/|$):
    Python's $ also matches before a final newline, the page's JS $ does not."""
    s = folder.replace("\\", "/").rstrip("/").lower()
    if s == "~" or s.startswith("~/"):
        prefix, body = ("/home/[^/]+" if env == "wsl" else "[a-z]:/users/[^/]+"), s[1:]
    else:
        prefix, body = "", s
    return re.compile("^" + prefix + re.escape(body) + r"(/|\Z)")


def area_of(row, areas):
    """Port of the page's area() (D-22): the name of the first area in list order with the row's environment and a
    folder that is the row's cwd or a parent of it; None for the page's "Others". Malformed entries are skipped."""
    cwd = row.get("cwd")
    p = cwd.replace("\\", "/").lower() if isinstance(cwd, str) else ""
    env = "wsl" if row.get("host") == "wsl" else "windows"
    for a in areas:
        if not isinstance(a, dict) or not isinstance(a.get("name"), str) or not isinstance(a.get("folders"), list):
            continue
        if a.get("env") != env:
            continue
        if any(isinstance(f, str) and f and area_re(f, env).match(p) for f in a["folders"]):
            return a["name"]
    return None


def area_key(name):
    """How an area name and an exclude_areas entry are compared: the 40-character cut, stripped, case-folded."""
    return name[:AREA_NAME_MAX].strip().casefold()


def _area_names(areas):
    """The area_key of every usable entry of areas; other entries are skipped, never indexed."""
    return {area_key(a["name"]) for a in areas if isinstance(a, dict) and isinstance(a.get("name"), str)}


def exclude_set(raw, areas):
    """(keys, problem) for the "exclude_areas" value. Any problem means nothing is sent (fail closed)."""
    if raw is None or raw == []:
        return set(), ""
    if not isinstance(raw, list):
        return set(), '"exclude_areas" must be a list of area names'
    known = _area_names(areas if isinstance(areas, list) else [])
    keys = set()
    for n, name in enumerate(raw, 1):
        if not isinstance(name, str) or not name.strip():
            return set(), f"exclude_areas: entry {n} is not an area name"
        if area_key(name) not in known:
            return set(), f'exclude_areas: no area named "{name}"'
        keys.add(area_key(name))
    return keys, ""


def push_rows(snap, areas, keys):
    """The session rows of snapshot()'s four groups, in group order, whitelisted to KEEP plus group and comments."""
    rows = []
    groups = snap.get("groups") if isinstance(snap, dict) else None
    groups = groups if isinstance(groups, dict) else {}
    areas = areas if isinstance(areas, list) else []
    for g in GROUPS:
        items = groups.get(g)
        for i in items if isinstance(items, list) else []:
            if not isinstance(i, dict) or i.get("kind") != "session":
                continue
            if keys:   # D-21: an excluded row never leaves the machine and never changes the hash
                name = area_of(i, areas)
                if name is not None and area_key(name) in keys:
                    continue
            row = {k: i.get(k) for k in KEEP}
            row["group"] = g
            row["comments"] = len(i["comments"]) if isinstance(i.get("comments"), list) else 0
            row["cost"] = _cost(row["cost"])
            row["asks"] = i.get("asks") is True   # D-25: a bool only; a question text becomes False and stays here
            row.update({k: True for k in FLAGS if i.get(k) is True})   # sent only when true
            if isinstance(i.get("moving_to"), str):   # moved out and not accepted yet: sent only then
                row["moving_to"] = i["moving_to"]
            rows.append(row)
    return rows


def asking(status):
    """The session ids that ask you, from the dict t.live_status() returns; the page server joins them, not this
    module. Any other shape gives an empty set."""
    sessions = status.get("sessions") if isinstance(status, dict) else None
    if not isinstance(sessions, dict):
        return frozenset()
    return frozenset(sid for sid, e in sessions.items()
                     if isinstance(e, dict) and isinstance(e.get("asks"), str) and e["asks"])


def _cost(v):
    """A finite number or None: NaN and infinity are not JSON, and True/False are not costs. Ints pass unchecked
    (always finite; math.isfinite overflows on very large ones)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and math.isfinite(v):
        return v
    return None


def machine_block(info=None):
    """{"id", "label", "timezone"} of this machine, or None without a usable machine file. Never creates it."""
    if info is None:
        info = t.read_machine()[0]
    if not isinstance(info, dict) or not isinstance(info.get("id"), str) or not info["id"]:
        return None
    tz = info.get("timezone")
    return {"id": info["id"], "label": t.machine_label(), "timezone": tz if t.valid_timezone(tz) else "UTC"}


def tracker_version(file=None):
    """The version of the running code, such as "v2.0.1 build 14 (abc1234)": the last release tag, the commits since
    it and the short commit, from git (there is no version file). Worked out once per process, so it stays that of the
    code that was started when the files are pulled later: each server calls it at its start. With an explicit file,
    that file is read as CHANGELOG.md on every call."""
    if file is None:
        if "v" not in _version_cache:
            _version_cache["v"] = running_version(_HERE)
        return _version_cache["v"]
    return _read_version(file)


def running_version(folder):
    """tracker_version() of the copy in folder, worked out now. A git copy with no release tag gives the CHANGELOG
    text and the commit; a copy that is not a git checkout, or without a working git, the CHANGELOG text alone."""
    described = _describe(folder)
    m = _DESCRIBE.fullmatch(described)
    if m:
        return f"{m.group(1)} build {m.group(2)} ({m.group(3)})"
    text = _read_version(os.path.join(folder, "CHANGELOG.md"))
    return f"{text} ({described})" if re.fullmatch(r"[0-9a-f]{4,40}", described) else text


def _describe(folder):
    """git describe of folder's own checkout: "v2.0.1-14-gabc1234", only the commit when no release tag is reachable,
    "" without git. A folder with no .git of its own is not asked: git would answer for a repository around it."""
    if not os.path.exists(os.path.join(folder, ".git")):   # a folder in a clone, a file in a worktree
        return ""
    other = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")}
    try:
        r = subprocess.run(["git", "-C", folder, "describe", "--tags", "--long", "--always", "--abbrev=7",
                            "--match", "v[0-9]*"], stdin=subprocess.DEVNULL, capture_output=True, env=other,
                           timeout=5, creationflags=0x08000000 if os.name == "nt" else 0)   # CREATE_NO_WINDOW
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    return r.stdout.decode("ascii", "replace").strip() if r.returncode == 0 else ""


def _read_version(file):
    """The version CHANGELOG.md names: the first "## vX.Y.Z" heading, "+unreleased" when "## Unreleased" comes first;
    "unreleased" with no release heading; "unknown" when the file cannot be read."""
    try:
        with open(file, encoding="utf-8-sig") as f:
            text = f.read()
    except (OSError, ValueError):
        return "unknown"
    unreleased = False
    for line in text.splitlines():
        if re.match(r"## Unreleased\b", line):
            unreleased = True
            continue
        m = re.match(r"## (v\d+\.\d+\.\d+)\b", line)
        if m:
            return m.group(1) + ("+unreleased" if unreleased else "")
    return "unreleased"


def snapshot_hash(doc):
    return hashlib.sha256(json.dumps({k: v for k, v in doc.items() if k != "sent"}, sort_keys=True,
                                     separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def shared_config(path=None):
    """(cfg, problem, found) from the shared tracker-config.json (or path), the file tracker_web.areas() reads. Unlike
    t.read_config() a broken file (also one that exists but is blank, or is not a JSON object) is a problem, not {},
    so exclude_areas is never dropped silently; only a missing file is "no config". Never writes."""
    p = path or t.shared_path("tracker-config.json")
    try:
        with open(p, encoding="utf-8-sig") as f:
            text = f.read()
    except FileNotFoundError:
        return {}, "", False
    except (OSError, ValueError):
        return {}, _CONFIG_PROBLEM, True
    if not text.strip():   # exists but blank, e.g. mid-save: exclude_areas cannot be decided, so fail closed
        return {}, _CONFIG_PROBLEM, True
    try:
        cfg = json.loads(text)
    except (ValueError, RecursionError):
        return {}, _CONFIG_PROBLEM, True
    if not isinstance(cfg, dict):
        return {}, _CONFIG_PROBLEM, True
    return cfg, "", True


def make_doc(snap, cfg=None, info=None):
    """(doc, digest, problem): the document without "sent" and its D-31 hash, or (None, None, why). Never raises on
    a malformed snap or cfg; a row value JSON cannot encode gives "snapshot not sendable"."""
    if not isinstance(snap, dict):
        snap = {}
    areas = snap.get("areas")
    areas = areas if isinstance(areas, list) else []
    problem = ""
    if cfg is None:
        cfg, problem, found = shared_config()
        if not found and areas:   # the file changed between snapshot()'s areas() read and this one
            problem = _CONFIG_PROBLEM
    if not isinstance(cfg, dict):
        cfg = {}
    keys, why = exclude_set(cfg.get("exclude_areas"), areas)
    problem = problem or why or snap.get("marks_problem") or ""
    machine = machine_block(info)
    if machine is None:
        return None, None, MACHINE_PROBLEM
    if problem:
        return None, None, problem
    doc = {"format": FORMAT, "machine": machine, "version": tracker_version(), "rows": push_rows(snap, areas, keys)}
    # the news of waiting moves (tracker_news), only of sessions whose row is sent; absent when there is none
    here = {r["id"] for r in doc["rows"] if r.get("host") != "wsl"}
    moves = [o for o in snap.get("offers") or [] if o["ids"] and o["ids"][0] in here][:MOVES_MAX]
    if moves:
        doc["moves"] = moves
    try:
        digest = snapshot_hash(doc)
    except (TypeError, ValueError, RecursionError):   # e.g. an object() or a list nested too deep in a row
        return None, None, "snapshot not sendable"
    return doc, digest, ""
