"""Session move: where a session's pack is kept and which computer holds the session.

Used by tracker_pack.py (move-out, session-pull). Two interfaces, so that a later backend (a private GitHub repo,
a local folder for WSL) adds classes and the commands do not change:

- a PackStore keeps the pack (one zip);
- a StateStore keeps the records that say who offered, claimed and received it.

The classes below use a folder that a sync program copies between computers. Layout:

    <root>/<key>/records/<event>-<32 hex>.json    one file per action, written once and never edited
    <root>/<key>/packs/<32 hex>.zip
    <root>/machines/<machine id>.json          a computer that can receive: its id and name (the page's Move out)

<key> is the session's oldest ID. A "landed" record (landed-<32 hex>.json) says that a move in has put every other file in place and is about to put the
conversation there: its size and SHA-256. It never changes who holds a session, so it is read on its own (landing):
a missing, damaged or unknown one is nothing, and the versions that do not know the name skip it.

Order comes from each offer naming the offer before it, never from clocks. A
synced folder cannot lock: two computers that act before it has synced are reported as "split", not prevented.
Everything read back is untrusted: it is checked, and a record that cannot be read makes the session "unknown",
because it may still be syncing.
"""
import contextlib
import datetime
import glob
import json
import os
import re
import shutil
import uuid

import tracker

_HEX32 = re.compile(r"[0-9a-f]{32}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_SESSION = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_RECORD = re.compile(r"(offer|claim|release|arrived|cancel)-([0-9a-f]{32})\.json")
_LANDED = re.compile(r"landed-([0-9a-f]{32})\.json")   # not in _RECORD: see the module's first words
_PACK_REF = re.compile(r"([0-9a-f-]{36})/packs/([0-9a-f]{32})\.zip")
ROUTES = ("office", "home", "windows")
PROFILES = ("personal", "work")
MAX_RECORD = 64 * 1024  # bytes; a longer record file is not one of ours
_LABEL = 100
_NAME = 200
_AT = 40
CARDS = "machines"   # not a session ID, so no reader of the records (also v3.2.0) takes it for a session
MAX_CARD = 4096
MAX_CARDS = 50


def _is(pattern, value):
    return isinstance(value, str) and bool(pattern.fullmatch(value))


def _text(value, limit):
    return isinstance(value, str) and len(value) <= limit and value.isprintable()


def _number(value, low):
    return type(value) is int and value >= low


def _valid(r):
    """True when r is a whole, well formed record of its event."""
    if not isinstance(r, dict) or not _is(_HEX32, r.get("id")):
        return False
    if "at" in r and not _text(r["at"], _AT):   # none in records written by v3.2.0; only shown, never for order
        return False
    event = r.get("event")
    if event == "offer":
        ids = r.get("ids")
        return (isinstance(ids, list) and bool(ids) and all(_is(_SESSION, i) for i in ids)
                and (r.get("parent") == "" or _is(_HEX32, r.get("parent")))
                and _number(r.get("generation"), 1) and r.get("route") in ROUTES and r.get("profile") in PROFILES
                and tracker.valid_machine_id(r.get("from"))
                and (r.get("to") == "" or tracker.valid_machine_id(r.get("to")))
                and _text(r.get("from_label"), _LABEL) and _text(r.get("to_label"), _LABEL)
                and _text(r.get("name"), _NAME) and _is(_PACK_REF, r.get("pack"))
                and _number(r.get("size"), 0) and _is(_SHA256, r.get("sha256")))
    if event not in ("claim", "release", "arrived", "cancel", "landed"):
        return False
    if not (_is(_HEX32, r.get("offer")) and tracker.valid_machine_id(r.get("machine"))):
        return False
    if event == "arrived" and "label" in r and not _text(r["label"], _LABEL):
        return False
    if event == "landed" and not (_number(r.get("size"), 1) and _is(_SHA256, r.get("sha256"))):
        return False
    return event not in ("release", "landed") or _is(_HEX32, r.get("claim"))


def _load(path):
    """What a record file holds, None when it cannot be read or is too long to be one of ours."""
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_RECORD + 1)
        return json.loads(data.decode("utf-8")) if len(data) <= MAX_RECORD else None
    except (OSError, ValueError, RecursionError):
        return None


def stamped(text):
    """A record's time in the tracker's own form (ISO with offset, seconds), "" for anything else: it is untrusted, and
    a time without an offset or out of range can raise where it is converted."""
    try:
        at = datetime.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return ""
    return at.isoformat(timespec="seconds") if at.tzinfo else ""


def _lines(records):
    """One line per offer of these records: who sent it where, who received it, whether it was taken back."""
    out = {r["id"]: {"offer": r["id"], "parent": r["parent"], "generation": r["generation"], "ids": r["ids"],
                     "name": r["name"], "from": r["from"], "from_label": r["from_label"], "to": r["to"],
                     "to_label": r["to_label"], "at": stamped(r.get("at")), "accepted_by": "", "accepted_label": "",
                     "accepted_at": "", "taken_back": False, "taken_back_at": ""}
           for r in records if r["event"] == "offer"}
    for r in sorted((r for r in records if r["event"] in ("arrived", "cancel") and r["offer"] in out),
                    key=lambda r: (r["machine"], r["id"])):   # received twice (a split): one of them is shown
        line = out[r["offer"]]
        if r["event"] == "arrived" and not line["accepted_by"]:
            line.update(accepted_by=r["machine"], accepted_label=r.get("label", ""), accepted_at=stamped(r.get("at")))
        elif r["event"] == "cancel" and r["machine"] == line["from"]:
            line.update(taken_back=True, taken_back_at=stamped(r.get("at")))
    return list(out.values())


def _session_ids(ids):
    """The IDs in lower case. ValueError for anything that is not a session ID: looking for it would find nothing,
    and "never offered" means free to give."""
    out = [i.lower() if isinstance(i, str) else i for i in ids]
    if not out or not all(_is(_SESSION, i) for i in out):
        raise ValueError(f"not session IDs: {ids!r}")
    return out


def _card(path, machine):
    """{"id", "label"} of a computer's card, None when it is not a well formed card of that computer."""
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_CARD + 1)
        c = json.loads(data.decode("utf-8")) if len(data) <= MAX_CARD else None
    except (OSError, ValueError, RecursionError):
        return None
    if isinstance(c, dict) and c.get("id") == machine and _text(c.get("label"), _LABEL) and c["label"].strip():
        return {"id": machine, "label": c["label"]}
    return None


def write_card(root, machine, label):
    """Say that this computer is here, under this name. Nothing is written when the card already says so, or when the
    synced folder is not there (it must not be made: it may be a drive that is away)."""
    label = "".join(c for c in label if c.isprintable())[:_LABEL].strip()
    if not tracker.valid_machine_id(machine) or not label or not os.path.isdir(root):
        return
    folder = os.path.join(root, CARDS)
    path = os.path.join(folder, machine + ".json")
    if _card(path, machine) == {"id": machine, "label": label}:
        return
    with contextlib.suppress(FileExistsError):
        os.mkdir(folder)
    tmp = f"{path}.{uuid.uuid4().hex}.part"
    try:
        with open(tmp, "x", encoding="utf-8", newline="\n") as f:
            json.dump({"id": machine, "label": label, "at": tracker.stamp()}, f, ensure_ascii=False)
        tracker._replace_retry(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def read_cards(root, me):
    """The other computers with a card, by name. A bad card is left out."""
    folder = os.path.join(root, CARDS)
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    found = [_card(os.path.join(folder, n), n[:-5]) for n in names
             if n.endswith(".json") and n[:-5] != me and tracker.valid_machine_id(n[:-5])]
    return sorted([c for c in found if c][:MAX_CARDS], key=lambda c: (c["label"].casefold(), c["id"]))


def _copy(src, dst):
    """Copy src to dst through a .part file, so a half written dst is never seen under its own name."""
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    tmp = f"{dst}.{uuid.uuid4().hex}.part"
    try:
        shutil.copyfile(src, tmp)
        tracker._replace_retry(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


class FolderPackStore:
    """The pack in a synced folder. The caller checks a fetched pack's size and sha256 against its record."""

    def __init__(self, root):
        self.root = root

    def _path(self, ref):
        m = _PACK_REF.fullmatch(ref) if isinstance(ref, str) else None
        if not m or not _SESSION.fullmatch(m.group(1)):
            raise ValueError(f"not a pack reference: {ref!r}")
        return os.path.join(self.root, m.group(1), "packs", m.group(2) + ".zip")

    def new_ref(self, key):
        """The name a pack will get: the caller notes it down before save, so that a pack left by a crash is found."""
        return f"{key}/packs/{uuid.uuid4().hex}.zip"

    def save(self, key, pack_path, ref=""):
        ref = ref or self.new_ref(key)
        _copy(pack_path, self._path(ref))
        return ref

    def fetch(self, ref, dest_path):
        _copy(self._path(ref), dest_path)

    def size(self, ref):
        """The size of the pack as it is here, None when it is not. Nothing is read: with a sync program that can start
        a download."""
        try:
            return os.stat(self._path(ref)).st_size
        except (OSError, ValueError):
            return None

    def remove(self, ref):
        """Delete the pack, and what a save that was killed left of it."""
        path = self._path(ref)
        for p in [path, *glob.glob(glob.escape(path) + ".*.part")]:
            try:
                os.remove(p)
            except FileNotFoundError:
                pass


class FolderStateStore:
    """The records in a synced folder. holder() answers with a dict:

    state       none (never offered, or every offer was cancelled), offered, held, split, unknown
    record      the newest offer (offered, held), else None
    machine     held: the computer that has the session. offered: the computer that sent it
    claimed_by  offered: the computer that is moving it in, else ""
    """

    atomic_claim = False

    def __init__(self, root):
        self.root = root

    # -------- reading

    def _folders(self):
        try:
            names = os.listdir(self.root)
        except FileNotFoundError:
            return []
        return sorted(n for n in names if _SESSION.fullmatch(n) and os.path.isdir(os.path.join(self.root, n)))

    def _read(self, key, seen=None):
        """(records, False), or (records that could be read, True) when one of them could not. seen: {path: record} of
        those read before, which are not read again: a record is written once."""
        folder = os.path.join(self.root, key, "records")
        records, bad = [], False
        try:
            names = os.listdir(folder)
        except FileNotFoundError:
            return records, bad
        for name in sorted(names):
            m = _RECORD.fullmatch(name)
            if not m:
                continue
            path = os.path.join(folder, name)
            r = seen.get(path) if seen is not None else None
            if r is None:
                r = _load(path)
            if _valid(r) and (r["event"], r["id"]) == m.groups():
                records.append(r)
                if seen is not None:
                    seen[path] = r
            else:
                bad = True
        return records, bad

    def _find(self, ids):
        """[(key, records, bad)] of every folder that is about one of these session IDs."""
        ids = set(_session_ids(ids))
        return self._about(((key, *self._read(key)) for key in self._folders()), ids)

    @staticmethod
    def _about(found, ids):
        return [(key, records, bad) for key, records, bad in found
                if key in ids or any(r["event"] == "offer" and ids & set(r["ids"]) for r in records)]

    @staticmethod
    def _state(records, bad):
        def answer(state, record=None, machine="", claimed_by=""):
            return {"state": state, "record": record, "machine": machine, "claimed_by": claimed_by,
                    "generation": record["generation"] if record else 0, "route": record["route"] if record else ""}

        by = {e: [r for r in records if r["event"] == e] for e in ("offer", "claim", "release", "arrived", "cancel")}
        offers = {r["id"]: r for r in by["offer"]}
        if bad or any(r["offer"] not in offers for e in ("claim", "arrived", "cancel") for r in by[e]) \
                or any(o["parent"] and o["parent"] not in offers for o in offers.values()):
            return answer("unknown")
        cancelled = {r["offer"] for r in by["cancel"] if r["machine"] == offers[r["offer"]]["from"]}
        released = {(r["claim"], r["machine"]) for r in by["release"]}
        claims, arrivals = {}, {}
        for r in by["claim"]:
            if (r["id"], r["machine"]) not in released:
                claims.setdefault(r["offer"], set()).add(r["machine"])
        for r in by["arrived"]:
            arrivals.setdefault(r["offer"], set()).add(r["machine"])
        # taken back on one computer while another moved it in, or received twice: two copies may exist
        if any(claims.get(i) or arrivals.get(i) for i in cancelled) or any(len(m) > 1 for m in arrivals.values()):
            return answer("split")
        active = {i: o for i, o in offers.items() if i not in cancelled}
        if not active:
            return answer("none")
        parents = {o["parent"] for o in active.values()}
        heads = [o for i, o in active.items() if i not in parents]
        if len(heads) != 1:
            return answer("split" if heads else "unknown")
        head = heads[0]
        if arrivals.get(head["id"]):
            return answer("held", head, next(iter(arrivals[head["id"]])))
        claiming = claims.get(head["id"], set())
        if len(claiming) > 1:
            return answer("split")
        return answer("offered", head, head["from"], next(iter(claiming), ""))

    def holder(self, ids):
        return self._merged(self._find(ids))

    def _merged(self, found):
        return self._state([r for _, records, _ in found for r in records], any(bad for _, _, bad in found))

    def list(self):
        """The holder() answer of every session that has a newest offer, plus its split and unknown ones."""
        return self._answers([(key, *self._read(key)) for key in self._folders()])

    def _answers(self, found):
        out, seen = [], set()
        for key, records, _ in found:
            ids = {i for r in records if r["event"] == "offer" for i in r["ids"]} | {key}
            h = self._merged(self._about(found, ids))
            mark = h["record"]["id"] if h["record"] else key
            if mark not in seen and h["state"] != "none":
                seen.add(mark)
                out.append(dict(h, key=key))
        return out

    def table(self, seen=None):
        """One line per offer (_lines), from the records that can be read now."""
        return self.read(seen)[0]

    def read(self, seen=None):
        """(table(), list()) from one pass over the records. OSError when the folder itself cannot be listed, which is
        not the same as "no moves"."""
        found = []
        for key in sorted(os.listdir(self.root)):
            if _SESSION.fullmatch(key):
                try:
                    found.append((key, *self._read(key, seen)))
                except OSError:
                    pass
        return [x for _, records, _ in found for x in _lines(records)], self._answers(found)

    # -------- writing

    def key_for(self, ids):
        """The folder these session IDs belong in: the one that already has them, else the oldest ID."""
        found = self._find(ids)
        return found[0][0] if found else _session_ids(ids)[-1]

    def _write(self, key, record):
        if not _valid(record) or not _SESSION.fullmatch(key):
            raise ValueError("not a well formed record")
        folder = os.path.join(self.root, key, "records")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{record['event']}-{record['id']}.json")
        tmp = f"{path}.part"
        with open(tmp, "x", encoding="utf-8", newline="\n") as f:
            json.dump(record, f, ensure_ascii=False, indent=1)
        tracker._replace_retry(tmp, path)

    def offer(self, record):
        """Offer a session. record holds ids (current first), parent ("" for a first move, else the id of the newest
        offer), route, profile, from, from_label, to, to_label, name, pack, size and sha256. Returns the stored
        offer, or None when parent is not the newest, or the session is not this sender's to give."""
        h = self.holder(record["ids"])
        newest = h["record"]["id"] if h["record"] else ""
        if h["state"] not in ("none", "held") or record["parent"] != newest:
            return None
        if h["state"] == "held" and h["machine"] != record["from"]:
            return None
        stored = dict(record, event="offer", id=uuid.uuid4().hex, generation=h["generation"] + 1, at=tracker.stamp())
        self._write(self.key_for(record["ids"]), stored)
        return stored

    def _act(self, event, record, machine, **more):
        r = dict(more, event=event, id=uuid.uuid4().hex, offer=record["id"], machine=machine, at=tracker.stamp())
        self._write(self.key_for(record["ids"]), r)

    def _newest(self, record):
        h = self.holder(record["ids"])
        return h if h["record"] and h["record"]["id"] == record["id"] else None

    def claim(self, record, machine):
        """Reserve the offer so that no other computer takes it: "ok" or "taken"."""
        h = self._newest(record)
        if not h or h["state"] != "offered":
            return "taken"
        if h["claimed_by"]:
            return "ok" if h["claimed_by"] == machine else "taken"
        if h["record"]["to"] not in ("", machine):
            return "taken"
        self._act("claim", record, machine)
        h = self._newest(record)
        if h and h["claimed_by"] == machine:
            return "ok"
        self.release(record, machine)
        return "taken"

    def release(self, record, machine):
        """Give up a claim that did not arrive. False when there is none, or it already arrived."""
        records = self._of(record)
        if any(r["event"] == "arrived" and r["machine"] == machine for r in records):
            return False
        mine = self._claims(records, machine)
        for claim in mine:
            self._act("release", record, machine, claim=claim)
        return bool(mine)

    def _of(self, record):
        """The records that are about this offer."""
        return [r for _, found, _ in self._find(record["ids"]) for r in found if r.get("offer") == record["id"]]

    @staticmethod
    def _claims(records, machine):
        """The ids of this computer's claims among these records that are not released."""
        gone = {r["claim"] for r in records if r["event"] == "release" and r["machine"] == machine}
        return [r["id"] for r in records if r["event"] == "claim" and r["machine"] == machine and r["id"] not in gone]

    def _landings(self, record, machine):
        """(path, record) of this computer's well formed landed records of this offer."""
        for key, _, _ in self._find(record["ids"]):
            folder = os.path.join(self.root, key, "records")
            for name in sorted(os.listdir(folder)):
                m = _LANDED.fullmatch(name)
                r = _load(os.path.join(folder, name)) if m else None
                if _valid(r) and (r["event"], r["id"]) == ("landed", m.group(1)) \
                        and (r["offer"], r["machine"]) == (record["id"], machine):
                    yield os.path.join(folder, name), r

    def landing(self, record, machine):
        """The landed record of this computer's claim on this offer that still counts, else None. A released claim
        makes it void."""
        claims = set(self._claims(self._of(record), machine))
        return next((r for _, r in self._landings(record, machine) if r["claim"] in claims), None)

    def landed(self, record, machine, size, sha256):
        """Say that only the conversation, these bytes, is still to be put in place. Nothing without a claim."""
        claims = self._claims(self._of(record), machine)
        if claims:
            self._act("landed", record, machine, claim=claims[-1], size=size, sha256=sha256)
        return bool(claims)

    def unland(self, record, machine):
        """Take back landed(): the move in failed and is being undone."""
        for path, _ in list(self._landings(record, machine)):
            os.remove(path)

    def arrived(self, record, machine, label=""):
        """Say the session landed. Call only after the unpacked transcript is verified. False without a claim, also
        when another computer received it first: the caller must then take its unpacked copy away again."""
        h = self._newest(record)
        if h and h["state"] == "held":
            return h["machine"] == machine
        if not h or h["claimed_by"] != machine:
            return False
        self._act("arrived", record, machine, label=label)
        return True

    def cancel(self, record, machine):
        """The sender takes back an offer nobody has claimed."""
        h = self._newest(record)
        if not h or h["state"] != "offered" or h["claimed_by"] or h["record"]["from"] != machine:
            return False
        self._act("cancel", record, machine)
        return True
