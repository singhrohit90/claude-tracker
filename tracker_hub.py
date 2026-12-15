"""The hub side of v2 (phase 3): which machines may push, what they pushed, and who may look.

This module never connects or listens; the page server (tracker_web.py) hands it requests, and the hub-serve command
calls its functions. Two data files, both in tracker.default_home(), each written through a temp file and os.replace, and
readable by the owner only on POSIX (0600):

tracker-hub.json, the hub file (indent 1):
    {"machines": [{"sha256": "<64 hex>", "label": "<label>", "machine_id": null or "<id>", "created": "<UTC time>"}],
     "viewer_key": "<key>"}
  A machine's token is never stored, only its SHA-256. "viewer_key" is absent until viewer_key() first runs.

tracker-hub-snapshots.json, the store: the latest snapshot of each machine, exactly as received:
    {"format": 1, "machines": {"<machine id>": {"doc": {...}, "hash": "<64 hex>", "received": "<UTC time>",
     "contact": "<UTC time>"}}}

Who writes what: the functions behind the CLI write only the hub file. Hub writes the store, and in the hub file only
the machine_id of one entry (a token's first full push binds it to that machine). The command line and the server are
two processes, so every change of the hub file is made under a lock the operating system holds on a third file,
tracker-hub.lock. That file is empty and is never deleted; the lock ends with the process that holds it, however it ends.

tracker-hub-exclude.txt, written by the server only, is there while this machine's tracker-config.json hides rows
("exclude_areas", "ignore") from /all: the path of that config file. When the config file is then missing, also at the
next start, the server knows that rows were hidden and shows none of its own (remember_exclusion, remembered_exclusion).

Times in files are tracker_push.utc_iso. The constants are read at call time, so tests patch them.
"""
import contextlib
import datetime
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import uuid

if os.name == "nt":
    import msvcrt
else:
    import fcntl

import tracker as t
import tracker_push as tp
import tracker_snapshot as ts

HUB_FILE = "tracker-hub.json"
LOCK_FILE = "tracker-hub.lock"
LOCK_WAIT = 5                 # seconds a change of the hub file waits for the lock; a sender waits 10 s for an answer
EXCLUDE_FILE = "tracker-hub-exclude.txt"
STORE_FILE = "tracker-hub-snapshots.json"
STORE_FORMAT = 1
PUSH_MAX = 2 * 1024 * 1024    # bytes of a push body; exactly this many are accepted
STALE_AFTER = 600             # seconds without contact before a machine is shown as stale
CONTACT_WRITE_EVERY = 60      # a heartbeat's last contact reaches the store file at most this often (seconds)
LOG_401_EVERY = 3600          # one log line per client address (and reason) in this many seconds
VIEW_COOKIE = "tracker_view"
VIEW_COOKIE_AGE = 2592000     # 30 days
# The row fields /api/all passes on. A literal on purpose: never derived from tracker_snapshot.KEEP.
ROW_KEYS = ("kind", "id", "name", "cwd", "state", "start", "end", "marked", "end_reason", "mark", "next", "pending",
            "handoff", "resume", "artifacts", "headless", "host", "cost", "prev", "machine", "profile", "asks",
            "group", "comments")

_ID_MAX = 128                 # characters of a machine id
_DEPTH_MAX = 64               # containers inside each other in a push body, which is itself level 1
_IO_TRIES = 10                # Windows refuses to open or replace a file another thread or process has open
_IO_WAIT = 0.05               # seconds between those tries
_EDIT_TRIES = 3               # writes of one hub file change before giving up
_KEY_SAFE = re.compile(r"[\x21\x23-\x2b\x2d-\x3a\x3c-\x5b\x5d-\x7e]+")   # the characters a cookie value may hold
KEY_PROBLEM = (f"The viewer key in {HUB_FILE} has characters a cookie cannot hold, so it is not used. Make a new one: "
               "python tracker.py hub-serve --viewer-key --new")
_LABEL_PROBLEM = "A label is 1 to 24 characters, no control characters."

_hub_file_lock = threading.RLock()   # held for every read and write of the hub file in this process
_skips_logged = set()                # (hub file path, entry number) already logged as skipped; under _hub_file_lock


def _ok():
    return 200, {"ok": True}


def _bad_body():
    return 400, {"error": "bad body"}


def _no_token():
    return 401, {"error": "token"}


def _bound_elsewhere():
    return 403, {"error": "token bound to another machine"}


SAME_ID = "same machine id as this hub"   # tracker_push.SAME_ID is the same text: the sender shows what to do


def _same_id():
    return 403, {"error": SAME_ID}


def _send_full():
    return 409, {"error": "send a full push"}


def _too_large():
    return 413, {"error": "too large"}


def _not_writable():
    return 503, {"error": "hub file not writable"}


# ---------------------------------------------------------------- files

def hub_path():
    return os.path.join(t.default_home(), HUB_FILE)


def store_path():
    return os.path.join(t.default_home(), STORE_FILE)


def _read_text(path):
    """(text, ""); (None, "") when there is no file; (None, why) when it cannot be read. Never raises."""
    for left in range(_IO_TRIES - 1, -1, -1):
        try:
            with open(path, encoding="utf-8-sig") as f:
                return f.read(), ""
        except FileNotFoundError:
            return None, ""
        except PermissionError as e:   # another writer is replacing it (Windows), or it really is not ours to read
            if not left:
                return None, str(e)
            time.sleep(_IO_WAIT)
        except (OSError, ValueError) as e:
            return None, str(e)


def _write_text(path, text, prefix):
    """Write text through a unique temp file in the same folder and os.replace; 0600 on POSIX. Returns "" or the
    error text; the previous file then stays as it was and no temp file stays behind."""
    tmp = os.path.join(os.path.dirname(path), f".{prefix}-{os.getpid()}-{uuid.uuid4().hex}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        for left in range(_IO_TRIES - 1, -1, -1):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:    # another reader has the target open (Windows)
                if not left:
                    raise
                time.sleep(_IO_WAIT)
        if os.name != "nt":
            os.chmod(path, 0o600)
    except (OSError, ValueError) as e:   # ValueError: text that UTF-8 cannot hold (a lone surrogate)
        try:
            os.remove(tmp)
        except OSError:
            pass
        return str(e)
    return ""


# ---------------------------------------------------------------- rows hidden by tracker-config.json

def _exclude_path():
    return os.path.join(t.default_home(), EXCLUDE_FILE)


def remembered_exclusion():
    """The config file that hid rows when it was last read, or None. A note that cannot be read stands for the usual
    file: some file hid rows."""
    text, why = _read_text(_exclude_path())
    if text is None and not why:
        return None
    return (text or "").strip() or os.path.join(t.default_home(), "tracker-config.json")


def remember_exclusion(path):
    """Note the config file that hides rows now; None: none does. Returns "" or the problem text."""
    if path is not None:
        return _write_text(_exclude_path(), path + "\n", "tracker-hub-exclude")
    try:
        os.remove(_exclude_path())
    except FileNotFoundError:
        pass
    except OSError as e:
        return str(e)
    return ""


# ---------------------------------------------------------------- the hub file

def token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _is_hash(s):
    return isinstance(s, str) and len(s) == 64 and all(c in "0123456789abcdef" for c in s)


def _text_or_none(v):
    return v if isinstance(v, str) and v else None


def _valid_entry(e):
    return isinstance(e, dict) and _is_hash(e.get("sha256")) and t.valid_label(e.get("label"))


def _raw_hub():
    """(object, problem): the hub file's JSON object as it is, "machines" always a list; a new empty one when there is
    no file. Each call parses the file again, so the caller may change the object."""
    with _hub_file_lock:
        text, why = _read_text(hub_path())
    if text is None and not why:
        return {"machines": []}, ""
    if not why:
        try:
            obj = json.loads(text)
            if not isinstance(obj, dict):
                why = "not a JSON object"
            elif not isinstance(obj.setdefault("machines", []), list):
                why = '"machines" is not a list'
            else:
                return obj, ""
        except (ValueError, RecursionError) as e:
            why = str(e)
    return None, f"{HUB_FILE} cannot be read: {why}"


def _write_hub(obj):
    """Returns "" or the problem text."""
    try:
        text = json.dumps(obj, ensure_ascii=False, indent=1) + "\n"
    except (ValueError, RecursionError) as e:
        why = str(e)
    else:
        with _hub_file_lock:
            why = _write_text(hub_path(), text, "tracker-hub")
    return f"{HUB_FILE} cannot be written: {why}" if why else ""


def read_hub():
    """(data, problem). data = {"machines": [{"sha256", "label", "machine_id", "created"}], "viewer_key"}, holding
    only the usable entries; a missing file reads as no machines and no key; (None, why) when the file cannot be used.
    Never writes."""
    obj, problem = _raw_hub()
    if problem:
        return None, problem
    machines = []
    for n, e in enumerate(obj["machines"], 1):
        if not _valid_entry(e):
            _log_skipped(n)
            continue
        created = e.get("created")
        machines.append({"sha256": e["sha256"], "label": e["label"], "machine_id": _text_or_none(e.get("machine_id")),
                         "created": created if isinstance(created, str) else None})
    return {"machines": machines, "viewer_key": _text_or_none(obj.get("viewer_key"))}, ""


def _log_skipped(n):
    with _hub_file_lock:
        if (hub_path(), n) not in _skips_logged:
            _skips_logged.add((hub_path(), n))
            t.log(f"hub: {HUB_FILE} entry {n} skipped: no valid sha256 or label")


def hub_mode():
    """True when the hub file lists at least one machine; a missing, empty or broken file is hub mode off."""
    data, _ = read_hub()
    return bool(data and data["machines"])


def _try_lock():
    """An open file descriptor holding the lock, or None while another process or thread holds it. OSError when the
    lock file cannot be opened."""
    path = os.path.join(t.default_home(), LOCK_FILE)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if os.name == "nt":
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)   # its first byte, which need not exist
        else:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not os.path.samestat(os.fstat(fd), os.stat(path)):   # deleted by hand: others lock a new file
                raise BlockingIOError
        return fd
    except OSError:
        os.close(fd)
        return None


@contextlib.contextmanager
def _hub_write_lock():
    """Hold the lock of every change to the hub file, between processes too. Gives "" or, after LOCK_WAIT seconds
    without it, the problem text: the caller then changes nothing."""
    fd, problem = None, ""
    deadline = time.monotonic() + LOCK_WAIT
    while fd is None and not problem:
        try:
            fd = _try_lock()
        except OSError as e:
            problem = f"{HUB_FILE} cannot be written: {e}"
        else:
            if fd is None and time.monotonic() >= deadline:
                problem = (f"{HUB_FILE} cannot be written: another process is changing it (waited {LOCK_WAIT:g} s); "
                           "nothing was changed, try again")
            elif fd is None:
                time.sleep(_IO_WAIT)
    try:
        yield problem
    finally:
        if fd is not None:
            try:
                if os.name == "nt":   # Windows frees a closed file's lock only some time later
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            finally:
                os.close(fd)


def _edit_hub(change, present):
    """Change the hub file: (outcome, problem). change(obj) edits the freshly read object and returns None, or returns
    an outcome to stop without writing. The lock is held from the read to the last check, so neither the CLI nor the
    server can write back an older copy over the other's change. A program that takes no lock (an editor) can still
    write in between, so after each write the file is read again, and the change is made again when present(obj) does
    not find it."""
    with _hub_write_lock() as problem, _hub_file_lock:
        if problem:
            return None, problem
        for _ in range(_EDIT_TRIES):
            obj, problem = _raw_hub()
            if problem:
                return None, problem
            outcome = change(obj)
            if outcome is not None:
                return outcome, ""
            problem = _write_hub(obj)
            if problem:
                return None, problem
            obj, problem = _raw_hub()
            if not problem and present(obj):
                return None, ""
    return None, f"{HUB_FILE} kept changing while it was written; try again"


def _labelled(e, label):
    return _valid_entry(e) and e["label"].strip().casefold() == label.strip().casefold()


def add_machine(label, now=None):
    """(token, ""), or (None, problem). The token exists only in this return value: the file gets its SHA-256."""
    if not t.valid_label(label):
        return None, _LABEL_PROBLEM
    label = label.strip()
    token = secrets.token_urlsafe(32)
    entry = {"sha256": token_hash(token), "label": label, "machine_id": None,
             "created": tp.utc_iso(time.time() if now is None else now)}

    def change(obj):
        if present(obj):   # written by the try before, whose read-back failed
            return ""
        if any(_labelled(e, label) for e in obj["machines"]):
            return f'A machine labelled "{label}" already exists.'
        obj["machines"].append(entry)

    def present(obj):
        return _find(obj, entry["sha256"]) is not None

    refused, problem = _edit_hub(change, present)
    problem = refused or problem
    return (None, problem) if problem else (token, "")


def remove_machine(label):
    """(removed, problem). No entry with that label: (False, "") and nothing is written. The running server drops the
    machine's snapshot at its next push or view."""
    if not isinstance(label, str) or not os.path.lexists(hub_path()):   # no hub file: leave no lock file behind
        return False, ""

    def change(obj):
        kept = [e for e in obj["machines"] if not _labelled(e, label)]
        if len(kept) == len(obj["machines"]):
            return "no such machine"
        obj["machines"] = kept

    def present(obj):
        return not any(_labelled(e, label) for e in obj["machines"])

    missing, problem = _edit_hub(change, present)
    return not (missing or problem), problem


def machine_list():
    """(entries, problem): {"label", "machine_id", "created", "last_contact"} per hub file entry, in file order. The
    last contact comes from the store file. Never a token or its hash; writes neither file."""
    data, problem = read_hub()
    if problem:
        return [], problem
    text, _ = _read_text(store_path())
    try:
        store = json.loads(text or "")
    except (ValueError, RecursionError):
        store = None
    stored = store.get("machines") if isinstance(store, dict) else None
    entries = []
    for e in data["machines"]:
        record = stored.get(e["machine_id"]) if isinstance(stored, dict) else None
        contact = record.get("contact") if isinstance(record, dict) else None
        entries.append({"label": e["label"], "machine_id": e["machine_id"], "created": e["created"],
                        "last_contact": contact if isinstance(contact, str) else None})
    return entries, ""


def key_ok(key):
    """May this viewer key be used? The one rule for the page server and the command line: only characters a cookie can
    hold. A key this module makes always passes; one typed into the hub file by hand may not (a line break in it would
    start a response header of its own)."""
    return isinstance(key, str) and _KEY_SAFE.fullmatch(key) is not None


def viewer_key(new=False):
    """(key, created, problem): the key network viewers of /all need. Created on first use; new=True replaces it, which
    refuses the old key and every cookie holding it. A key the server does not take (key_ok) is KEY_PROBLEM, not given."""
    key = secrets.token_urlsafe(32)

    def change(obj):
        existing = _text_or_none(obj.get("viewer_key"))
        if existing and not new:
            return existing
        obj["viewer_key"] = key

    def present(obj):
        return obj.get("viewer_key") == key

    existing, problem = _edit_hub(change, present)
    if problem:
        return None, False, problem
    if existing:
        return (existing, False, "") if key_ok(existing) else (None, False, KEY_PROBLEM)
    return key, True, ""


def _find(obj, sha256):
    """The hub file entry (the file's own object) of a token hash, or None."""
    return next((e for e in obj["machines"] if _valid_entry(e) and e["sha256"] == sha256), None)


# ---------------------------------------------------------------- who may look

def is_network(addr):
    """False only for a loopback client address; anything else, also what is no address at all, counts as network."""
    if not isinstance(addr, str):
        return True
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return True
    mapped = getattr(ip, "ipv4_mapped", None)   # ::ffff:127.0.0.1 is loopback, but its own is_loopback says no
    return not (ip if mapped is None else mapped).is_loopback


def _same_secret(a, b):
    try:
        return hmac.compare_digest(a.encode("utf-8", "surrogatepass"), b.encode("utf-8", "surrogatepass"))
    except (TypeError, ValueError):
        return False


def _view_cookies(header):
    """Every tracker_view value in a Cookie header. Split by hand: http.cookies loses the cookie after another
    cookie's unterminated quote, and keeps only the last of two with one name."""
    for part in header.split(";"):
        name, _, value = part.partition("=")
        if name.strip() == VIEW_COOKIE:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] == '"':
                value = value[1:-1]
            yield value


def viewer_ok(key, query, cookie_header):
    """(ok, set_cookie): may a network request with this query string and Cookie header see /all? A matching ?key= also
    gives the Set-Cookie value that lets the browser in without it."""
    if not isinstance(key, str) or not key:
        return False, None
    if isinstance(query, str):
        try:
            given = urllib.parse.parse_qs(query).get("key", [])
        except ValueError:
            given = []
        if any(_same_secret(key, v) for v in given):
            return True, f"{VIEW_COOKIE}={key}; Max-Age={VIEW_COOKIE_AGE}; Path=/; HttpOnly; SameSite=Strict"
    if isinstance(cookie_header, str) and any(_same_secret(key, v) for v in _view_cookies(cookie_header)):
        return True, None
    return False, None


# ---------------------------------------------------------------- receiving

def own_machine_id():
    """This machine's id, or None when its machine file is missing or cannot be used. Never raises."""
    try:
        info = t.read_machine()[0]
    except Exception:   # e.g. a file nested too deep for the JSON parser
        return None
    return info["id"] if info else None


def _entry_for(auth, machines):
    """The hub file entry whose token is in an Authorization header, or None. Every entry is compared, in constant
    time."""
    if not isinstance(auth, str):
        return None
    words = auth.split(None, 1)
    if len(words) != 2 or words[0].lower() != "bearer":
        return None
    try:
        digest = token_hash(words[1].strip())
    except ValueError:   # a lone surrogate
        return None
    found = None
    for e in machines:
        if hmac.compare_digest(digest, e["sha256"]) and found is None:
            found = e
    return found


def _refuse_constant(name):
    raise ValueError(name + " is not JSON")


def _is_one(v):
    return type(v) is int and v == 1   # True and 1.0 are not


def _too_deep(body):
    """Walks with its own stack, so no body can exhaust Python's. The cap keeps every stored document far from the depth
    at which json gives up, which differs between Python versions and call stacks."""
    stack = [(body, 1)]
    while stack:
        value, level = stack.pop()
        if level > _DEPTH_MAX:
            return True
        for v in value.values() if isinstance(value, dict) else value:
            if isinstance(v, (dict, list)):
                stack.append((v, level + 1))
    return False


def _parse_body(raw):
    """(body, digest, text) of a push; digest and text (the JSON for the store) are None for a heartbeat. Raises
    ValueError or RecursionError for a body the hub refuses (400). The body is returned as received, never changed."""
    body = json.loads(raw.decode("utf-8"), parse_constant=_refuse_constant)
    if not isinstance(body, dict) or not _is_one(body.get("format")):
        raise ValueError("format")
    if _too_deep(body):
        raise ValueError("nesting")
    machine = body.get("machine")
    mid = machine.get("id") if isinstance(machine, dict) else None
    if not isinstance(mid, str) or not 0 < len(mid) <= _ID_MAX:
        raise ValueError("machine")
    if body.get("heartbeat") is True:
        return body, None, None
    rows = body.get("rows")
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError("rows")
    return body, ts.snapshot_hash(body), _store_json(body)


def _store_json(doc):
    """doc as JSON text the store file can hold. ValueError for an infinite number (1e999 parses to one) and for text
    UTF-8 cannot hold."""
    text = json.dumps(doc, ensure_ascii=False, allow_nan=False)
    text.encode("utf-8")
    return text


def _epoch(s):
    """A time from the store file as epoch seconds; ValueError when it is not one utc_iso can write back."""
    when = datetime.datetime.fromisoformat(s) if isinstance(s, str) else None
    if when is None or when.tzinfo is None:
        raise ValueError("not a time with a zone")
    try:
        seconds = when.timestamp()
        tp.utc_iso(seconds)
    except (OverflowError, OSError) as e:
        raise ValueError(str(e))
    return seconds


class _Record:
    """The latest snapshot of one machine. doc is never changed after it is stored."""

    def __init__(self, doc, text, digest, received, contact):
        self.doc = doc
        self.text = text            # doc as JSON, made once, so writing the store never serialises it again
        self.hash = digest
        self.received = received    # epoch seconds
        self.contact = contact


def _str_or_empty(v):
    return v if isinstance(v, str) else ""


def _view_row(row):
    """A pushed row as viewers of /all may see it: the known fields only, "asks" a plain bool."""
    out = {k: row.get(k) for k in ROW_KEYS}
    out["asks"] = row.get("asks") is True
    return out


class Hub:
    """The pushed snapshots of one server run. lock guards everything; the public methods take it, the private ones
    expect it to be held. Hub() itself reads nothing."""

    def __init__(self):
        self.lock = threading.Lock()
        self._records = {}          # machine id -> _Record
        self._loaded = False
        self._written = None        # time of this run's last store write
        self._pending = False       # memory holds something newer than the file
        self._logged = set()        # kinds of failure logged since the last success of that kind
        self._refused = {}          # (client address, reason) -> time of its last log line
        self._own = None            # this machine's id as last read, kept while its file cannot be read

    def _log_once(self, kind, text):
        """Log a failure once until the next success of its kind. Keyed by the kind, not the text: an OSError names the
        temp file, so each one reads differently."""
        if kind not in self._logged:
            self._logged.add(kind)
            t.log(text)

    def load(self):
        """Read the store file. A missing or broken one starts empty: the senders then push in full again."""
        with self.lock:
            try:
                self._load()
            except Exception as e:
                self._store_unreadable(repr(e))

    def _store_unreadable(self, why):
        self._log_once("store read", f"hub: {STORE_FILE} cannot be read, starting empty: {why}")

    def _load(self):
        self._loaded = True
        self._records = {}
        self._written = None
        self._pending = False
        text, why = _read_text(store_path())
        if text is None:
            if why:
                self._store_unreadable(why)
            return
        try:
            obj = json.loads(text)
        except (ValueError, RecursionError) as e:
            self._store_unreadable(str(e))
            return
        if not isinstance(obj, dict) or type(obj.get("format")) is not int or obj["format"] != STORE_FORMAT \
                or not isinstance(obj.get("machines"), dict):
            self._store_unreadable(f"not a store of format {STORE_FORMAT}")
            return
        for mid, m in obj["machines"].items():
            if not isinstance(m, dict) or not isinstance(m.get("doc"), dict) or not _is_hash(m.get("hash")):
                continue
            try:
                mid.encode("utf-8")
                self._records[mid] = _Record(m["doc"], _store_json(m["doc"]), m["hash"], _epoch(m.get("received")),
                                             _epoch(m.get("contact")))
            except (ValueError, RecursionError):
                continue

    def _write_store(self, now):
        """A failed write keeps everything in memory, pending for the next one."""
        parts = []
        for mid, r in self._records.items():
            parts.append(f'{json.dumps(mid, ensure_ascii=False)}: {{"doc": {r.text}, "hash": {json.dumps(r.hash)}, '
                         f'"received": {json.dumps(tp.utc_iso(r.received))}, '
                         f'"contact": {json.dumps(tp.utc_iso(r.contact))}}}')
        text = f'{{"format": {STORE_FORMAT}, "machines": {{{", ".join(parts)}}}}}\n'
        why = _write_text(store_path(), text, "tracker-hub-snapshots")
        if why:
            self._pending = True
            self._log_once("store write", f"hub: {STORE_FILE} cannot be written: {why}")
            return
        self._logged.discard("store write")
        self._written = now
        self._pending = False

    def flush(self, now=None):
        """Write a last contact (or a snapshot whose write failed) that is newer than the store file. Writes nothing
        when nothing is pending or this Hub never loaded."""
        with self.lock:
            try:
                if self._loaded and self._pending:
                    self._write_store(time.time() if now is None else now)
            except Exception as e:
                self._log_once("store write", f"hub: {STORE_FILE} cannot be written: {e!r}")

    def _refresh(self, now):
        """The machines of a fresh read of the hub file, after dropping every snapshot no entry is bound to: a removed
        machine is gone at the next push or view. None, and nothing dropped, when the hub file cannot be read."""
        data, problem = read_hub()
        if problem:
            self._log_once("hub read", "hub: " + problem)
            return None
        self._logged.discard("hub read")
        bound = {e["machine_id"] for e in data["machines"]}
        gone = [mid for mid in self._records if mid not in bound]
        for mid in gone:
            del self._records[mid]
        if gone:
            self._write_store(now)
        return data["machines"]

    def authorize(self, auth, client, now=None):
        """May the sender of this Authorization header push here? Asked before its body is read; a no is logged like
        receive's own 401. receive checks again: the hub file may have changed since. Never raises."""
        with self.lock:
            try:
                return self._sender(auth, client, time.time() if now is None else now)[0] is not None
            except Exception as e:
                self._log_once("receive error", f"hub: receive error: {e!r}")
                return False

    def _sender(self, auth, client, now):
        """(entry, machines): the hub file entry of this token, None (and a log line) when no entry has it, and the
        machines of the same read."""
        if not self._loaded:   # never write a store that drops machines this Hub has not read
            self._load()
        machines = self._refresh(now)
        entry = _entry_for(auth, machines or [])
        if entry is None:
            self._log_refused(client, now, "unknown token")
        return entry, machines

    def receive(self, auth, raw, client, now=None):
        """Answer one push: (status, answer); answer is a dict, or None for 204. Never raises. The checks come in a
        fixed order: 413 size, 401 token, 400 body, 403 this hub's own id, 403 binding, then 409 / 204 (heartbeat) or
        503 / 200 (full push)."""
        if not isinstance(raw, (bytes, bytearray)):
            raw = b""
        if len(raw) > PUSH_MAX:
            return _too_large()
        with self.lock:
            try:
                return self._receive(auth, raw, client, time.time() if now is None else now)
            except Exception as e:
                self._log_once("receive error", f"hub: receive error: {e!r}")
                return _bad_body()

    def _receive(self, auth, raw, client, now):
        entry, machines = self._sender(auth, client, now)
        if entry is None:
            return _no_token()
        try:
            body, digest, text = _parse_body(raw)
        except (ValueError, RecursionError):
            return _bad_body()
        mid = body["machine"]["id"]
        self._own = own_machine_id() or self._own
        if mid == self._own:   # a copy of this machine's ~/.claude: /all shows this id live, never from the store
            self._log_refused(client, now, f'"{entry["label"]}" sends this hub\'s own machine id (a copied '
                                           f'{t.MACHINE_FILE}?); see README, Troubleshooting')
            return _same_id()
        if entry["machine_id"] not in (None, mid) or any(e is not entry and e["machine_id"] == mid for e in machines):
            return _bound_elsewhere()
        if digest is None:
            return self._heartbeat(entry, mid, body.get("hash"), now)
        if entry["machine_id"] is None:
            refused = self._bind(entry["sha256"], mid)
            if refused:
                return refused
        self._records[mid] = _Record(body, text, digest, now, now)
        self._write_store(now)
        return _ok()

    def _log_refused(self, client, now, why):
        """One line per address and reason per LOG_401_EVERY, so neither a machine on the network nor a sender that
        tries again every 30 s can flood the log. Never the token."""
        self._refused = {k: at for k, at in self._refused.items() if now - at < LOG_401_EVERY}
        if (str(client), why) not in self._refused:
            self._refused[(str(client), why)] = now
            t.log(f"hub: push refused from {client}: {why}")

    def _heartbeat(self, entry, mid, digest, now):
        record = self._records.get(mid)
        if entry["machine_id"] != mid or record is None or not isinstance(digest, str) or digest != record.hash:
            return _send_full()
        record.contact = now
        if self._written is None or now - self._written >= CONTACT_WRITE_EVERY:
            self._write_store(now)
        else:
            self._pending = True
        return 204, None

    def _bind(self, sha256, mid):
        """Bind this token's hub file entry to mid, judged on the file as it is now: None, or the answer that refuses
        the push."""
        def change(obj):
            entry = _find(obj, sha256)
            if entry is None:
                return _no_token()
            claimed = any(e is not entry and _valid_entry(e) and e.get("machine_id") == mid for e in obj["machines"])
            bound = _text_or_none(entry.get("machine_id"))
            if claimed or bound not in (None, mid):
                return _bound_elsewhere()
            if bound == mid:
                return "bound"
            entry["machine_id"] = mid

        def present(obj):
            entry = _find(obj, sha256)
            return entry is not None and entry.get("machine_id") == mid

        outcome, problem = _edit_hub(change, present)
        if problem:
            why = problem[len(HUB_FILE) + 1:]
            if why.startswith("cannot be written: "):
                why = why[len("cannot be written: "):]
            self._log_once("bind write", f"hub: {HUB_FILE} cannot be written: {why}")
            return _not_writable()
        if outcome not in (None, "bound"):
            return outcome
        self._logged.discard("bind write")
        return None

    def view(self, now=None, skip=None):
        """The remote machine blocks of /api/all, ordered by label; skip = a machine id to leave out (this machine's
        own, shown live). Never raises."""
        with self.lock:
            try:
                return self._view(time.time() if now is None else now, skip)
            except Exception as e:
                self._log_once("receive error", f"hub: receive error: {e!r}")
                return []

    def _view(self, now, skip):
        if not self._loaded:
            self._load()
        labels = {}
        for e in self._refresh(now) or []:
            labels.setdefault(e["machine_id"], e["label"])
        blocks = []
        for mid, r in self._records.items():
            if mid == skip:
                continue
            machine = r.doc.get("machine")
            machine = machine if isinstance(machine, dict) else {}
            sender_label = _str_or_empty(machine.get("label"))
            rows = r.doc.get("rows")
            blocks.append({
                "id": mid,
                "label": labels.get(mid) or sender_label or mid,   # no hub label only while the hub file is unreadable
                "own": False,
                "sender_label": sender_label,
                "timezone": _str_or_empty(machine.get("timezone")),
                "version": _str_or_empty(r.doc.get("version")),
                "last_contact": tp.utc_iso(r.contact),
                "received": tp.utc_iso(r.received),
                "stale": now - r.contact >= STALE_AFTER,
                "problem": "",
                "rows": [_view_row(x) for x in rows if isinstance(x, dict)] if isinstance(rows, list) else []})
        blocks.sort(key=lambda b: (b["label"].casefold(), b["id"]))
        return blocks
