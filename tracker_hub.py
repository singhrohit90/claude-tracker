"""The hub side of v2 (phase 3): which machines may push, what they pushed, and who may look.

This module never connects or listens; the page server (tracker_web.py) hands it requests, and the hub-serve command
calls its functions. Two data files, both in tracker.default_home(), each written through a temp file and os.replace, and
readable by the owner only on POSIX (0600):

tracker-hub.json, the hub file (indent 1):
    {"machines": [{"sha256": "<64 hex>", "label": "<label>", "machine_id": null or "<id>", "created": "<UTC time>"}],
     "viewer_key": "<key>", "hub": true}
  A machine's token is never stored, only its SHA-256. "viewer_key" is absent until viewer_key() first runs. "hub" is
  optional: Create hub writes it (set_hub_flag) and Stop being a hub removes it; hub mode is this flag or at least one
  machine, decided by the page server at its start. Keys this module does not know are kept by every write.

  A join code made on the hub (make_join_code) is a pending entry: {"sha256", "label": "<label>" or "", "machine_id":
  null, "created", "pending": true, "ref": "<8 hex>"}. It is never a machine (not in machine_list, no hub mode). The
  first push with its token binds the machine id, removes "pending" and "ref" and, with no label of its own, takes the
  sender's label; the code works once. A pending entry older than PAIR_CODE_TTL (or dated more than PAIR_CODE_FUTURE
  ahead) is refused and removed on the hub's clock at the next push, and cancel_join_code removes it by its ref. A file
  with no pending entry reads exactly as before.

Pairing codes: the joining machine makes a pairing code (make_pair_code: PAIR_CODE_PREFIX + base64url of compact JSON
with the machine id, label, token and creation time) and the hub reads and accepts it (read_pair_code, accept_code).
The code is never stored: the hub file gets the token's SHA-256 and the machine id of the code already bound, so the
running hub takes that machine's push at its next request, with no restart. A code is valid for PAIR_CODE_TTL seconds
on the hub's clock and works once. The join code is the hub's side of the same idea: the hub makes it (JOIN_CODE_PREFIX
+ token, or the whole line with the hub's addresses and port: make_join_line, read_join) and the joining machine uses it.

tracker-hub-snapshots.json, the store: the latest snapshot of each machine, exactly as received:
    {"format": 1, "machines": {"<machine id>": {"doc": {...}, "hash": "<64 hex>", "received": "<UTC time>",
     "contact": "<UTC time>"}}}
  A store that exists but cannot be read, or is not a store of this format, is not "never pushed": accept_code then
  keeps the entry already bound to the code's machine. Only no store file at all means never pushed.

Who writes what: the functions behind the CLI write only the hub file, and so do the page server's setup actions
(Create hub, Stop being a hub, Add a machine with a pairing code, Remove, Make a join code, Cancel). Hub writes the store,
and in the hub file only the machine_id of one entry (a token's first full push binds it to that machine; a join code's
entry also gets its label), and it removes an expired join code. The command line and the server are
two processes, so every change of the hub file is made under a lock the operating system holds on a third file,
tracker-hub.lock. That file is empty and is never deleted; the lock ends with the process that holds it, however it ends.

tracker-hub-exclude.txt, written by the server only, is there while this machine's tracker-config.json hides rows
("exclude_areas", "ignore") from /all: the path of that config file. When the config file is then missing, also at the
next start, the server knows that rows were hidden and shows none of its own (remember_exclusion, remembered_exclusion).

Times in files are tracker_push.utc_iso. The constants are read at call time, so tests patch them.
"""
import base64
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
import tracker_news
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
BACK_SETTLE = 90              # seconds after a check-in ended such a gap in which a full list still belongs to it
WSL_FOLD = 3600   # WSL rows listed again within this long after a return are counted into its "back"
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

# Pairing code (made by the joining machine, read by the hub) and join code (made by the hub), phase 4.1.
PAIR_CODE_VERSION = 1
PAIR_CODE_PREFIX = "ctpair-"
PAIR_CODE_MAX = 2048          # characters of a code after strip()
PAIR_CODE_TTL = 15 * 60       # seconds a code is valid, on the hub's clock; also the life of a join code
PAIR_CODE_FUTURE = 120        # seconds a code may be dated ahead of the hub's clock
JOIN_CODE_PREFIX = "ctjoin-"  # a join code is this prefix and the token
JOIN_LINE_PREFIX = "cthub-"   # the combined line: the hub's addresses, port and token in one text
JOIN_LINE_VERSION = 1
JOIN_LINE_MAX = 4096          # characters of a join line or code after strip()
JOIN_HOSTS_MAX = 16           # addresses in one join line
JOIN_FALLBACK_LABEL = "new machine"   # label of a join-code machine that sent none a label can hold
PAIR_MALFORMED = ("This is not a whole pairing code: copy the full line from Hub setup on the joining machine and "
                  "paste it here.")
JOIN_MALFORMED = ("This join code is not whole: copy the code or the whole line again from Make a join code on the "
                  "hub.")

_B64URL = re.compile(r"[A-Za-z0-9_-]+")
_TOKEN_FORM = re.compile(r"[A-Za-z0-9_-]{43,512}")   # as strong as secrets.token_urlsafe(32), which senders use
_HOST_FORM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,252}")
_REF_FORM = re.compile(r"[0-9a-f]{8}")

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


ALREADY_LISTED = "this machine is already listed on the hub"   # tracker_push.ALREADY_LISTED is the same text


def _already_listed():
    """Another entry of this hub holds the sender's machine id: it joined again while its old entry is still there."""
    return 403, {"error": ALREADY_LISTED}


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


def _parse_store(text):
    """(machines, "") for the text of a store of STORE_FORMAT, else (None, why). The one rule for a broken store: the
    running Hub and accept_code judge it the same way."""
    try:
        obj = json.loads(text)
    except (ValueError, RecursionError) as e:
        return None, str(e)
    if not isinstance(obj, dict) or type(obj.get("format")) is not int or obj["format"] != STORE_FORMAT \
            or not isinstance(obj.get("machines"), dict):
        return None, f"not a store of format {STORE_FORMAT}"
    return obj["machines"], ""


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


def _is_pending(e):
    return isinstance(e, dict) and e.get("pending") is True


def _valid_entry(e):
    """A usable hub file entry. A pending join-code entry may have the label "" (the label comes from the machine that
    uses the code), but only with no machine id and a ref of 8 lowercase hex digits."""
    if not isinstance(e, dict) or not _is_hash(e.get("sha256")):
        return False
    if _is_pending(e):
        ref = e.get("ref")
        return (e.get("machine_id") is None and isinstance(ref, str) and _REF_FORM.fullmatch(ref) is not None
                and (e.get("label") == "" or t.valid_label(e.get("label"))))
    return t.valid_label(e.get("label"))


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
    A pending join-code entry also has "pending": True and "ref"; no other entry has those keys, so a file from before
    join codes reads as it always did. The "hub" flag is never in the result (hub_flag reads it). Never writes."""
    obj, problem = _raw_hub()
    if problem:
        return None, problem
    machines = []
    for n, e in enumerate(obj["machines"], 1):
        if not _valid_entry(e):
            _log_skipped(n)
            continue
        created = e.get("created")
        entry = {"sha256": e["sha256"], "label": e["label"], "machine_id": _text_or_none(e.get("machine_id")),
                 "created": created if isinstance(created, str) else None}
        if _is_pending(e):
            entry["pending"] = True
            entry["ref"] = e["ref"]
        machines.append(entry)
    return {"machines": machines, "viewer_key": _text_or_none(obj.get("viewer_key"))}, ""


def _log_skipped(n):
    with _hub_file_lock:
        if (hub_path(), n) not in _skips_logged:
            _skips_logged.add((hub_path(), n))
            t.log(f"hub: {HUB_FILE} entry {n} skipped: no valid sha256 or label")


def hub_mode():
    """True when the hub flag is set (Create hub) or the hub file lists at least one machine (a pending join code is
    not one); a missing, empty or broken file is hub mode off."""
    if hub_flag():
        return True
    data, _ = read_hub()
    return bool(data and any(not e.get("pending") for e in data["machines"]))


def hub_flag():
    """True when the hub file has the top-level key "hub" set to true. A missing or broken file, and any other value, is
    False. Never writes."""
    obj, problem = _raw_hub()
    return not problem and obj.get("hub") is True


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
    return _valid_entry(e) and bool(e["label"].strip()) and e["label"].strip().casefold() == label.strip().casefold()


def add_machine(label, now=None):
    """(token, ""), or (None, problem). The token exists only in this return value: the file gets its SHA-256."""
    if not t.valid_label(label):
        return None, _LABEL_PROBLEM
    label = label.strip()
    token = tp.PROOF_TOKEN + secrets.token_urlsafe(32)   # this hub proves itself: never sent without a proof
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


def set_hub_flag(on):
    """"" or the problem text: set (Create hub) or clear (Stop being a hub) the "hub" flag, keeping every machine and
    every other key. Writes nothing when the file already is that way; clearing it with no hub file leaves no file."""
    on = bool(on)
    if not on and not os.path.lexists(hub_path()):
        return ""

    def change(obj):
        if on:
            if obj.get("hub") is True:
                return ""
            obj["hub"] = True
        else:
            if "hub" not in obj:
                return ""
            del obj["hub"]

    def present(obj):
        return (obj.get("hub") is True) if on else ("hub" not in obj)

    _, problem = _edit_hub(change, present)
    return problem


def machine_list():
    """(entries, problem): {"label", "machine_id", "created", "last_contact", "version"} per hub file entry, in file
    order. The last contact and the version the machine sends come from the store file. Never a token or its hash; writes neither file."""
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
        if e.get("pending"):   # a join code nobody has used yet is not a machine
            continue
        record = stored.get(e["machine_id"]) if isinstance(stored, dict) else None
        contact = record.get("contact") if isinstance(record, dict) else None
        doc = record.get("doc") if isinstance(record, dict) else None
        entries.append({"label": e["label"], "machine_id": e["machine_id"], "created": e["created"],
                        "last_contact": contact if isinstance(contact, str) else None,
                        "version": _str_or_empty(doc.get("version")) if isinstance(doc, dict) else ""})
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


# ---------------------------------------------------------------- pairing codes

def _utf8_ok(s):
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:   # a lone surrogate
        return False
    return True


def _id_ok(v):
    return isinstance(v, str) and 0 < len(v) <= _ID_MAX and _utf8_ok(v)


def _label_ok(v):
    return t.valid_label(v) and _utf8_ok(v)


def _token_ok(v):
    return isinstance(v, str) and _TOKEN_FORM.fullmatch(v) is not None


def _int_ok(v):
    return type(v) is int   # True and 1.0 are not


def _encode(obj):
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _decode(body):
    """The JSON value of a base64url body. Raises ValueError, RecursionError or TypeError. base64 skips characters
    outside its alphabet without a word, so the body is checked first."""
    if _B64URL.fullmatch(body) is None or len(body) % 4 == 1:
        raise ValueError("not base64url")
    raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
    return json.loads(raw.decode("utf-8"), parse_constant=_refuse_constant)


def make_pair_code(machine_id, label, token, created):
    """The pairing code the joining machine shows: PAIR_CODE_PREFIX + base64url (no padding) of compact JSON with the
    keys v, m, l, k, c (version, machine id, label, token, creation time in whole UTC seconds). ValueError names only
    the argument, never its value."""
    if not _id_ok(machine_id):
        raise ValueError("pairing code: bad machine id")
    if not _label_ok(label):
        raise ValueError("pairing code: bad label")
    if not _token_ok(token):
        raise ValueError("pairing code: bad token")
    if not _int_ok(created) or created < 0:
        raise ValueError("pairing code: bad creation time")
    return PAIR_CODE_PREFIX + _encode({"v": PAIR_CODE_VERSION, "m": machine_id, "l": label.strip(), "k": token,
                                       "c": created})


def read_pair_code(text, now=None):
    """(fields, ""), or (None, problem). fields = {"version", "machine_id", "label", "token", "created"}. A pasted
    code is untrusted: this never raises, and no problem holds the code or its token. The age is judged on this
    machine's clock: older than PAIR_CODE_TTL or more than PAIR_CODE_FUTURE ahead is refused."""
    now = time.time() if now is None else now
    try:
        if not isinstance(text, str):
            return None, PAIR_MALFORMED
        text = text.strip()
        if len(text) > PAIR_CODE_MAX or not text.startswith(PAIR_CODE_PREFIX):
            return None, PAIR_MALFORMED
        obj = _decode(text[len(PAIR_CODE_PREFIX):])
        if not isinstance(obj, dict) or not _int_ok(obj.get("v")):
            return None, PAIR_MALFORMED
        if obj["v"] != PAIR_CODE_VERSION:
            return None, PAIR_VERSION_PROBLEM
        m, label, k, c = obj.get("m"), obj.get("l"), obj.get("k"), obj.get("c")
        if not (_id_ok(m) and _label_ok(label) and _token_ok(k) and _int_ok(c)):
            return None, PAIR_MALFORMED
        if now - c > PAIR_CODE_TTL:
            return None, _expired_problem()
        if c - now > PAIR_CODE_FUTURE:
            return None, PAIR_FUTURE_PROBLEM
    except (ValueError, RecursionError, TypeError, OverflowError):
        return None, PAIR_MALFORMED
    return {"version": obj["v"], "machine_id": m, "label": label.strip(), "token": k, "created": c}, ""


PAIR_VERSION_PROBLEM = ("This pairing code comes from another version of the tracker: update the tracker on both "
                        "machines, then make a new code.")
PAIR_FUTURE_PROBLEM = ("This pairing code is dated in the future: check the date and time on both machines, then make "
                       "a new code.")
PAIR_OWN_PROBLEM = ("This code was made on this machine: make it in Hub setup on the joining machine, then paste it "
                    "here.")
PAIR_REUSED = "This pairing code was already used: make a new code on the joining machine."
PAIR_WRONG_BOX = ("This is a join code made by this hub: use it in Join hub on the joining machine, not in Add a "
                  "machine.")


def _expired_problem():
    return (f"This pairing code has expired (a code is valid for {PAIR_CODE_TTL // 60} minutes): make a new code on "
            "the joining machine.")


def _label_taken(label):
    return f'A machine labelled "{label}" already exists.'


def _never_pushed(mid):
    """True only when the hub knows it never heard from this machine id: there is no store file, or the store holds no
    snapshot for it. A store that cannot be read or parsed is unknown, which is not "never pushed"."""
    text, why = _read_text(store_path())
    if text is None:
        return not why   # "" is no file at all
    machines, _ = _parse_store(text)
    return machines is not None and mid not in machines


def accept_code(text, now=None):
    """(label, ""), or (None, problem). Adds the machine a pairing code describes, as add_machine would, but with the
    machine id of the code bound at once: the running hub reads the hub file at every push, so no restart is needed.
    Only a hub's page server calls this (its route checks hub mode). A code works once: its token's hash stays in the
    hub file."""
    now = time.time() if now is None else now
    if isinstance(text, str) and text.strip().startswith((JOIN_CODE_PREFIX, JOIN_LINE_PREFIX)):
        return None, PAIR_WRONG_BOX
    fields, problem = read_pair_code(text, now)
    if problem:
        return None, problem
    mid, label = fields["machine_id"], fields["label"]
    own = own_machine_id()
    if own is not None and own == mid:
        return None, PAIR_OWN_PROBLEM
    entry = {"sha256": token_hash(fields["token"]), "label": label, "machine_id": mid, "created": tp.utc_iso(now)}
    wrote = []   # set just before this call's append, so a retry after a failed read-back is not taken for a reuse

    def change(obj):
        found = _find(obj, entry["sha256"])
        if found is not None:
            return "" if wrote and found == entry else PAIR_REUSED
        for e in list(obj["machines"]):
            if _valid_entry(e) and e.get("machine_id") == mid:
                if _never_pushed(mid):   # an earlier code of the same machine nobody used: this code replaces it
                    obj["machines"].remove(e)
                    continue
                return (f'The joining machine is already on this hub as "{e["label"].strip()}": Remove it first, '
                        "then make a new code.")
        if any(_labelled(e, label) for e in obj["machines"]):
            return _label_taken(label)
        wrote.append(True)
        obj["machines"].append(entry)

    def present(obj):
        found = _find(obj, entry["sha256"])
        return found is not None and found.get("machine_id") == mid

    refused, problem = _edit_hub(change, present)
    problem = refused or problem
    return (None, problem) if problem else (label, "")


# ---------------------------------------------------------------- join codes made on the hub

JOIN_NEED_ADDRESS = ("A join code needs the hub's address: paste the whole line from Make a join code, or type the "
                     "hub's name and put the code in the Join code box.")
JOIN_TWO_CODES = "The line already holds its join code: leave the Join code box empty."
JOIN_WRONG_BOX = ("This is a pairing code made by Join hub: paste it into Add a machine on the hub, not into Join "
                  "hub.")


def valid_join_host(text):
    """A host name or address a join line can hold: letters, digits, dot, hyphen, underscore, 1 to 253 characters."""
    return isinstance(text, str) and _HOST_FORM.fullmatch(text) is not None


def _hosts_ok(v):
    return isinstance(v, list) and 0 < len(v) <= JOIN_HOSTS_MAX and all(valid_join_host(h) for h in v)


def _port_ok(v):
    return _int_ok(v) and 0 < v < 65536


def make_join_line(hosts, port, token):
    """The combined line: JOIN_LINE_PREFIX + base64url (no padding) of compact JSON {"v", "a" hosts, "p" port, "k"
    token}. ValueError names only the argument."""
    if not _hosts_ok(hosts):
        raise ValueError("join line: bad hosts")
    if not _port_ok(port):
        raise ValueError("join line: bad port")
    if not _token_ok(token):
        raise ValueError("join line: bad token")
    line = JOIN_LINE_PREFIX + _encode({"v": JOIN_LINE_VERSION, "a": hosts, "p": port, "k": token})
    if len(line) > JOIN_LINE_MAX:
        raise ValueError("join line: too long")
    return line


def _read_line(line):
    """The fields of a join line, or None. Never raises."""
    try:
        if len(line) > JOIN_LINE_MAX:
            return None
        obj = _decode(line[len(JOIN_LINE_PREFIX):])
        if not isinstance(obj, dict) or not _int_ok(obj.get("v")) or obj["v"] != JOIN_LINE_VERSION:
            return None
        hosts, port, token = obj.get("a"), obj.get("p"), obj.get("k")
        if not (_hosts_ok(hosts) and _port_ok(port) and _token_ok(token)):
            return None
    except (ValueError, RecursionError, TypeError, OverflowError):
        return None
    return {"hosts": hosts, "port": port, "token": token}


def read_join(address, code=""):
    """What the joining machine's two boxes hold: (fields, "") for a join line (fields = {"hosts", "port", "token"}) or
    an address with a join code (port None), (None, "") for a plain address with no code (the joining machine then makes
    a pairing code), or (None, problem). Never raises; no problem holds the text or the token."""
    code = "" if code is None else code
    if not isinstance(address, str) or not isinstance(code, str):
        return None, JOIN_MALFORMED
    address, code = address.strip(), code.strip()
    if not address and code.startswith(JOIN_LINE_PREFIX):   # the whole line pasted in the right box, the left one empty
        address, code = code, ""
    if address.startswith(PAIR_CODE_PREFIX) or code.startswith(PAIR_CODE_PREFIX):
        return None, JOIN_WRONG_BOX
    if address.startswith(JOIN_LINE_PREFIX):
        fields = _read_line(address)
        if fields is None or len(code) > JOIN_LINE_MAX:
            return None, JOIN_MALFORMED
        if code and code != JOIN_CODE_PREFIX + fields["token"]:
            return None, JOIN_TWO_CODES
        return fields, ""
    if address.startswith(JOIN_CODE_PREFIX):
        return None, JOIN_NEED_ADDRESS
    if not code:
        return None, ""
    token = code[len(JOIN_CODE_PREFIX):]
    if not code.startswith(JOIN_CODE_PREFIX) or not _token_ok(token):
        return None, JOIN_MALFORMED
    return {"hosts": [address], "port": None, "token": token}, ""


def _join_expired(entry, now):
    """Is this pending entry past its life on this machine's clock? An unreadable creation time counts as expired."""
    try:
        created = _epoch(entry.get("created"))
    except ValueError:
        return True
    return now - created > PAIR_CODE_TTL or created - now > PAIR_CODE_FUTURE


def make_join_code(hosts, port, label="", now=None):
    """(made, ""), or (None, problem). Writes a pending entry (the token's SHA-256, the label or "", no machine id) and
    returns {"code", "line", "ref", "label", "created", "valid_until"}; the code and the line hold the token and exist
    only in this return value. The first push with the token binds the machine id and ends pending. Expired pending
    entries are dropped in the same write."""
    now = time.time() if now is None else now
    token = tp.PROOF_TOKEN + secrets.token_urlsafe(32)   # the joining machine sends it only to a proven hub
    try:
        line = make_join_line(hosts, port, token)
    except ValueError as e:
        return None, str(e)
    if not isinstance(label, str) or (label != "" and not t.valid_label(label)):
        return None, _LABEL_PROBLEM
    label = label.strip()
    entry = {"sha256": token_hash(token), "label": label, "machine_id": None, "created": tp.utc_iso(now),
             "pending": True, "ref": secrets.token_hex(4)}

    def change(obj):
        if _find(obj, entry["sha256"]) is not None:   # written by the try before, whose read-back failed
            return ""
        obj["machines"] = [e for e in obj["machines"] if not (_is_pending(e) and _join_expired(e, now))]
        if label and any(_labelled(e, label) for e in obj["machines"]):
            return _label_taken(label)
        refs = {e.get("ref") for e in obj["machines"] if _is_pending(e)}
        while entry["ref"] in refs:
            entry["ref"] = secrets.token_hex(4)
        obj["machines"].append(entry)

    def present(obj):
        return _find(obj, entry["sha256"]) is not None

    refused, problem = _edit_hub(change, present)
    problem = refused or problem
    if problem:
        return None, problem
    return {"code": JOIN_CODE_PREFIX + token, "line": line, "ref": entry["ref"], "label": label,
            "created": entry["created"], "valid_until": tp.utc_iso(now + PAIR_CODE_TTL)}, ""


def cancel_join_code(ref):
    """(cancelled, problem): remove the join code with this ref while it is still pending. A used code (its machine is
    on the hub), an unknown ref and a missing hub file are (False, ""), and a missing file gets no lock file."""
    if not isinstance(ref, str) or not ref or not os.path.lexists(hub_path()):
        return False, ""

    def hit(e):
        return _valid_entry(e) and _is_pending(e) and e.get("ref") == ref

    def change(obj):
        kept = [e for e in obj["machines"] if not hit(e)]
        if len(kept) == len(obj["machines"]):
            return "no such code"
        obj["machines"] = kept

    def present(obj):
        return not any(hit(e) for e in obj["machines"])

    missing, problem = _edit_hub(change, present)
    return not (missing or problem), problem


def pending_codes(now=None):
    """([{"ref", "label", "created", "valid_until"}], problem): every join code not yet used or expired, in file order.
    Never a token or a hash; writes nothing."""
    now = time.time() if now is None else now
    data, problem = read_hub()
    if problem:
        return [], problem
    codes = []
    for e in data["machines"]:
        if e.get("pending") and not _join_expired(e, now):
            codes.append({"ref": e["ref"], "label": e["label"], "created": e["created"],
                          "valid_until": tp.utc_iso(_epoch(e["created"]) + PAIR_CODE_TTL)})
    return codes, ""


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


def _free_label(obj, label):
    """The label a join-code machine gets: the sender's own (stripped) when it is a valid label, else
    JOIN_FALLBACK_LABEL; on a clash with a label on the hub (case-insensitive) the first free one of "<label> 2",
    "<label> 3", ... with the label cut so that the whole fits t.LABEL_MAX."""
    base = label.strip() if _label_ok(label) else JOIN_FALLBACK_LABEL
    used = {e["label"].strip().casefold() for e in obj["machines"] if _valid_entry(e) and e["label"].strip()}
    n = 1
    while True:
        suffix = f" {n}" if n > 1 else ""
        candidate = base[:t.LABEL_MAX - len(suffix)].rstrip() + suffix
        if candidate.casefold() not in used:
            return candidate
        n += 1


class _Record:
    """The latest snapshot of one machine. doc is never changed after it is stored."""

    def __init__(self, doc, text, digest, received, contact):
        self.doc = doc
        self.text = text            # doc as JSON, made once, so writing the store never serialises it again
        self.hash = digest
        self.received = received    # epoch seconds
        self.contact = contact
        # What the machine brought back after its latest gap of STALE_AFTER or more, kept until the next one:
        # {"at", "new", "changed", "removed", "check_in"[, "wsl"]}; check_in: only a check-in has come so far;
        # "wsl": how many WSL rows the list it speaks of did not hold.
        self.back = None
        # row_prints of the WSL rows of the last list that held any, while the lists since hold none; else None
        self.wsl = None


def _split(doc):
    """(row_prints of the doc's other rows, row_prints of its WSL rows)."""
    rows = doc.get("rows")
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    return (tp.row_prints([r for r in rows if r.get("host") != "wsl"]),
            tp.row_prints([r for r in rows if r.get("host") == "wsl"]))


def _join_prints(a, b):
    """Two row_prints as one."""
    return {sid: ",".join(sorted(x for x in (a.get(sid), b.get(sid)) if x)) for sid in a.keys() | b.keys()}


def _unread_wsl(old, new, pending):
    """_Record.wsl once the doc new follows old, whose _Record.wsl was pending: a doc with no WSL rows may only mean
    that the sender has not read WSL (its page not opened since it restarted), so what was there is kept."""
    try:
        if _split(new)[1]:
            return None
        return _split(old)[1] or pending or None
    except Exception as e:
        t.log(f"hub: counts: {e!r}")
        return pending


def _back(at, old, new, pending=None, check_in=False):
    """_Record.back for a machine heard again at `at`: the session rows of its doc new against those of old, and of
    pending (old's _Record.wsl). None when they cannot be counted: a count must never refuse a push. WSL rows that
    new does not hold are not counted as removed: "wsl" says how many."""
    try:
        (was, was_wsl), (now, now_wsl) = _split(old), _split(new)
        was_wsl = was_wsl or pending or {}
        if now_wsl:
            was, now = _join_prints(was, was_wsl), _join_prints(now, now_wsl)
        n = tp.count_changes(was, now)
        back = {"at": at, "new": n["new"], "changed": n["changed"], "removed": n["removed"], "check_in": check_in}
        if was_wsl and not now_wsl:
            back["wsl"] = sum(len(v.split(",")) for v in was_wsl.values())
    except Exception as e:
        t.log(f"hub: counts: {e!r}")
        return None
    return back


def _wsl_back(back, pending, new, now):
    """back, which has a "wsl" note, once the doc new may hold WSL rows again: within WSL_FOLD of the return they are
    counted into it against pending; later they are ordinary changes and only the note goes."""
    try:
        rows = _split(new)[1]
        if not rows:
            return back
        out = {k: v for k, v in back.items() if k != "wsl"}
        if pending and now - back["at"] <= WSL_FOLD:
            n = tp.count_changes(pending, rows)
            for k in ("new", "changed", "removed"):
                out[k] += n[k]
    except Exception as e:
        t.log(f"hub: counts: {e!r}")
        return back
    return out


def _stored_wsl(v):
    """_Record.wsl from the store file's "wsl", None for anything else."""
    return v if isinstance(v, dict) and v and all(isinstance(x, str) for x in v.values()) else None


def _stored_back(v):
    """_Record.back from the store file's "back", None for anything else."""
    try:
        if not all(type(v[k]) is int and v[k] >= 0 for k in ("new", "changed", "removed")):
            return None
        back = {"at": _epoch(v["at"]), "new": v["new"], "changed": v["changed"], "removed": v["removed"],
                "check_in": v.get("check_in") is True}
        if type(v.get("wsl")) is int and v["wsl"] > 0:
            back["wsl"] = v["wsl"]
        return back
    except (TypeError, KeyError, ValueError, AttributeError):
        return None


def _back_out(back):
    """_Record.back as the pages get it."""
    out = {k: v for k, v in back.items() if k != "check_in"}
    return dict(out, at=tp.utc_iso(back["at"]))


def _back_stored(back):
    """_Record.back as the store file holds it."""
    return dict(back, at=tp.utc_iso(back["at"]))


def _str_or_empty(v):
    return v if isinstance(v, str) else ""


def _view_row(row):
    """A pushed row as viewers of /all may see it: the known fields only, "asks" a plain bool. /all copies "resume"
    into a terminal, so a text that is not a resume command as this tracker builds it becomes None ("" stays: no
    conversation)."""
    out = {k: row.get(k) for k in ROW_KEYS}
    out["asks"] = row.get("asks") is True
    out.update({k: True for k in ts.FLAGS if row.get(k) is True})
    to = row.get("moving_to")
    if isinstance(to, str) and to:   # "Waiting for <to>" on /all
        out["moving_to"] = "".join(c if c.isprintable() else " " for c in to[:100])
    if out["resume"] != "" and not t.is_resume_command(out["resume"]):
        if out["resume"] is not None:
            out["resume_refused"] = True   # /all says so instead of leaving the cell blank
        out["resume"] = None
    return out


class Hub:
    """The pushed snapshots of one server run. lock guards everything; the public methods take it, the private ones
    expect it to be held. Hub() itself reads nothing.
    Hub(readonly=True) is for a reader beside the running server (the MCP server): only view() is used, it writes
    nothing, and "problem" is True after a view that could not tell what the other machines sent."""

    def __init__(self, readonly=False):
        self.readonly = readonly
        self.problem = False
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
        self.problem = True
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
        machines, why = _parse_store(text)
        if machines is None:
            self._store_unreadable(why)
            return
        for mid, m in machines.items():
            if not isinstance(m, dict) or not isinstance(m.get("doc"), dict) or not _is_hash(m.get("hash")):
                self.problem = True
                continue
            try:
                mid.encode("utf-8")
                self._records[mid] = _Record(m["doc"], _store_json(m["doc"]), m["hash"], _epoch(m.get("received")),
                                             _epoch(m.get("contact")))
                self._records[mid].back = _stored_back(m.get("back"))
                self._records[mid].wsl = _stored_wsl(m.get("wsl"))
            except (ValueError, RecursionError):
                self.problem = True
                continue

    def _write_store(self, now):
        """A failed write keeps everything in memory, pending for the next one."""
        if self.readonly:
            return
        parts = []
        for mid, r in self._records.items():
            back = "" if r.back is None else \
                f', "back": {json.dumps(_back_stored(r.back))}'
            if r.wsl:
                back += f', "wsl": {json.dumps(r.wsl)}'
            parts.append(f'{json.dumps(mid, ensure_ascii=False)}: {{"doc": {r.text}, "hash": {json.dumps(r.hash)}, '
                         f'"received": {json.dumps(tp.utc_iso(r.received))}, '
                         f'"contact": {json.dumps(tp.utc_iso(r.contact))}{back}}}')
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
        if entry is not None and _is_pending(entry) and _join_expired(entry, now):
            self._drop_pending(entry["sha256"])
            self._log_refused(client, now, "expired join code")   # never the token
            return None, machines
        if entry is None:
            self._log_refused(client, now, "unknown token")
        return entry, machines

    def prove(self, raw, client, now=None):
        """Answer a sender's POST /api/prove {"nonce", "tag"}: (200, {"proof"}) when one entry's token hash made the
        tag, which shows this hub holds that pairing; 401 otherwise, an expired join code included. Never raises."""
        try:
            body = json.loads(raw.decode("utf-8"))
            nonce, tag = body["nonce"], body["tag"]
            if not (_is_hash(nonce) and _is_hash(tag)):
                return _bad_body()
        except (ValueError, TypeError, KeyError, RecursionError):
            return _bad_body()
        now = time.time() if now is None else now
        with self.lock:
            try:
                if not self._loaded:
                    self._load()
                found = None
                for e in self._refresh(now) or []:
                    key = bytes.fromhex(e["sha256"])
                    if _same_secret(tag, tp.sender_tag(key, nonce)) and found is None:
                        found = e, key
                if found is None:
                    self._log_refused(client, now, "unknown token")
                    return _no_token()
                entry, key = found
                if _is_pending(entry) and _join_expired(entry, now):
                    self._drop_pending(entry["sha256"])
                    self._log_refused(client, now, "expired join code")
                    return _no_token()
                return 200, {"proof": tp.hub_proof(key, nonce)}
            except Exception as e:
                self._log_once("receive error", f"hub: receive error: {e!r}")
                return _bad_body()

    def _drop_pending(self, sha256):
        """Remove an expired join-code entry, only while it is still pending. A failed write is logged once; the push
        is refused either way."""
        def change(obj):
            entry = _find(obj, sha256)
            if entry is None or not _is_pending(entry):
                return "gone"
            obj["machines"] = [e for e in obj["machines"] if e is not entry]

        def present(obj):
            entry = _find(obj, sha256)
            return entry is None or not _is_pending(entry)

        _, problem = _edit_hub(change, present)
        if problem:
            self._log_once("expiry write", f"hub: {problem}")
        else:
            self._logged.discard("expiry write")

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
        if entry["machine_id"] not in (None, mid):
            return _bound_elsewhere()
        other = next((e for e in machines if e is not entry and e["machine_id"] == mid), None)
        if other is not None:
            self._log_refused(client, now, f'this machine is already listed as "{other.get("label")}": Remove that '
                                           'entry on this hub, then join again')
            return _already_listed()
        if digest is None:
            return self._heartbeat(entry, mid, body.get("hash"), now)
        if entry["machine_id"] is None:
            machine = body["machine"]
            refused = self._bind(entry["sha256"], mid, machine.get("label"))
            if refused:
                return refused
        old = self._records.get(mid)
        self._records[mid] = _Record(body, text, digest, now, now)
        if old is not None:
            back = old.back
            if now - old.contact >= STALE_AFTER:
                back = _back(now, old.doc, body, old.wsl)
            elif back and back["check_in"] and now - back["at"] <= BACK_SETTLE:   # Check connection checked in first
                back = _back(back["at"], old.doc, body, old.wsl)
            elif back and back.get("wsl"):   # the sender may read WSL again
                back = _wsl_back(back, old.wsl, body, now)
            self._records[mid].back = back
            self._records[mid].wsl = _unread_wsl(old.doc, body, old.wsl)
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
        gap = now - record.contact >= STALE_AFTER
        if gap:
            record.back = _back(now, record.doc, record.doc, record.wsl, True)
        record.contact = now
        if gap or self._written is None or now - self._written >= CONTACT_WRITE_EVERY:
            self._write_store(now)
        else:
            self._pending = True
        return 204, None

    def _bind(self, sha256, mid, label=None):
        """Bind this token's hub file entry to mid, judged on the file as it is now: None, or the answer that refuses
        the push. A pending join-code entry also ends pending and, with no label of its own, takes the sender's label
        (label) in the same write."""
        def change(obj):
            entry = _find(obj, sha256)
            if entry is None:
                return _no_token()
            claimed = any(e is not entry and _valid_entry(e) and e.get("machine_id") == mid for e in obj["machines"])
            bound = _text_or_none(entry.get("machine_id"))
            if bound not in (None, mid):
                return _bound_elsewhere()
            if claimed:
                return _already_listed()
            if bound == mid:
                return "bound"
            entry["machine_id"] = mid
            if _is_pending(entry):
                entry.pop("pending", None)
                entry.pop("ref", None)
                if not entry.get("label"):
                    entry["label"] = _free_label(obj, label)

        def present(obj):
            entry = _find(obj, sha256)
            return (entry is not None and entry.get("machine_id") == mid and not _is_pending(entry)
                    and bool(entry.get("label")))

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

    def machine_of(self, auth):
        """The machine id this token is bound to, None for an unknown or unbound one (a join code not yet used)."""
        with self.lock:
            try:
                entry = _entry_for(auth, (read_hub()[0] or {}).get("machines", []))
                return None if entry is None or _is_pending(entry) else entry["machine_id"]
            except Exception as e:
                self._log_once("receive error", f"hub: receive error: {e!r}")
                return None

    def moves_for(self, mid, now=None):
        """The news of the offers made to the machine mid, from the stored lists of the machines listed here
        (tracker_news.clean: what they sent is untrusted). mid: the machine a token is bound to, or this hub's own,
        which is in no list; who may ask is decided by the caller. Never raises."""
        with self.lock:
            try:
                if not self._loaded:
                    self._load()
                listed = {e["machine_id"] for e in self._refresh(time.time() if now is None else now) or []}
                if not mid:
                    return []
                found = [o for sender, r in self._records.items() if sender != mid and sender in listed
                         for o in tracker_news.clean(r.doc.get("moves"), mid)]
                return found[:tracker_news.MAX_OFFERS]
            except Exception as e:
                self._log_once("receive error", f"hub: receive error: {e!r}")
                return []

    def latest(self):
        """{machine id: (last contact, number of session rows, version)} as held in memory, for the hub's Machines list: the
        store file gets a heartbeat's contact at most every CONTACT_WRITE_EVERY seconds. Reads and writes no file.
        Never raises."""
        with self.lock:
            try:
                return {mid: (tp.utc_iso(r.contact), len(r.doc["rows"]) if isinstance(r.doc.get("rows"), list) else 0,
                              _str_or_empty(r.doc.get("version")))
                        for mid, r in self._records.items()}
            except Exception as e:
                self._log_once("receive error", f"hub: receive error: {e!r}")
                return {}

    def gaps(self, now=None):
        """{machine id: the keys for the hub's Machines list that depend on time}: "silent" True when not heard for
        STALE_AFTER, "back" after a gap. Reads and writes no file. Never raises."""
        now = time.time() if now is None else now
        with self.lock:
            try:
                out = {}
                for mid, r in self._records.items():
                    got = {"silent": True} if now - r.contact >= STALE_AFTER else {}
                    if r.back is not None:
                        got["back"] = _back_out(r.back)
                    out[mid] = got
                return out
            except Exception as e:
                self._log_once("receive error", f"hub: receive error: {e!r}")
                return {}

    def view(self, now=None, skip=None):
        """The remote machine blocks of /api/all, ordered by label; skip = a machine id to leave out (this machine's
        own, shown live). Never raises."""
        with self.lock:
            try:
                return self._view(time.time() if now is None else now, skip)
            except Exception as e:
                self.problem = True
                self._log_once("receive error", f"hub: receive error: {e!r}")
                return []

    def _view(self, now, skip):
        if not self._loaded:
            self._load()
        labels = {}
        entries = self._refresh(now)
        if entries is None and self.readonly:   # a removed machine could not be told from a listed one
            self.problem = True
            return []
        for e in entries or []:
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
            if r.back is not None:
                blocks[-1]["back"] = _back_out(r.back)
            if self.readonly:   # a first-version sender sends no "asks": _view_row cannot tell that from False
                blocks[-1]["no_asks"] = isinstance(rows, list) and any(isinstance(x, dict) and "asks" not in x
                                                                       for x in rows)
        blocks.sort(key=lambda b: (b["label"].casefold(), b["id"]))
        return blocks
