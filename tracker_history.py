"""The history of session moves, for the sessions page: one line per move, which local rows have moved out, and what
waits for this computer (the page's "Moved in" section).

The lines are built from the records in the synced folder (tracker_move.py) by a thread of the page server, so that no
page request waits for a folder that may be slow or gone. They are also kept in session-moves.jsonl, so that the
history stays when the folder is offline or was cleaned. That file is only added to: a later line of the same offer
fills in what was blank, and nothing filled in is ever taken back.
"""
import datetime as dt
import threading

import tracker as t
import tracker_move

FILE = "session-moves.jsonl"
EVERY = 5   # seconds between two reads of the synced folder
_TEXT = ("parent", "name", "from", "from_label", "to", "to_label", "at", "accepted_by", "accepted_label",
         "accepted_at", "taken_back_at")
_ACCEPTED = ("accepted_by", "accepted_label", "accepted_at")
MAX_INCOMING = 50


def configured():
    """The synced folder of session move, "" when it is not set up here. Reads this computer's own settings only."""
    import tracker_pack   # here, not at the top, as in tracker_web
    info, _ = t.read_machine()
    s = info.get(tracker_pack.SETTING) if info else None
    folder = s.get("folder") if isinstance(s, dict) else None
    return folder if tracker_pack.WINDOWS and isinstance(folder, str) else ""


def _usable(v):
    """True when v, a line of the file, can be used."""
    return (isinstance(v, dict) and isinstance(v.get("offer"), str) and type(v.get("generation")) is int
            and isinstance(v.get("taken_back"), bool) and isinstance(v.get("ids"), list) and bool(v["ids"])
            and all(isinstance(i, str) for i in v["ids"])
            and all(isinstance(v.get(k), str) and len(v[k]) <= 200 and v[k].isprintable() for k in _TEXT))


def fold(old, new):
    """Two lines of one offer as one: what old has stays, new fills the blanks."""
    if old is None:
        return new
    out = dict(old, **{k: v for k, v in new.items() if v and not old.get(k)})
    if old["accepted_by"] and new["accepted_by"] != old["accepted_by"]:   # never the label or time of another computer
        out.update({k: old[k] for k in _ACCEPTED})
    return out


class History:
    """The lines in memory, by offer id."""

    def __init__(self):
        self.lock = threading.Lock()
        self._adding = threading.Lock()   # add() is used by the reader and by a job that has just moved
        self._lines, self._unsaved = {}, set()
        self.computers = []   # the other computers' cards: where a session can be moved out to
        self.incoming = []    # what this computer can move in, from the last read of the folder only, never the file
        self.outgoing = []    # its own offers that wait, from the last read of the folder that worked
        self.changed = None   # called when outgoing changes, so that the hubs hear of it at once

    def load(self):
        """Read the local file."""
        for v in t.read_jsonl(t.shared_path(FILE))[0]:
            if _usable(v):
                with self.lock:
                    self._lines[v["offer"]] = fold(self._lines.get(v["offer"]), v)

    def add(self, fresh):
        """Take in lines read from the synced folder, and append those that say something new to the file."""
        with self._adding:
            for v in fresh:
                with self.lock:
                    old = self._lines.get(v["offer"])
                    new = fold(old, v)
                    if new != old:
                        self._lines[v["offer"]] = new
                        self._unsaved.add(v["offer"])
            for offer in sorted(self._unsaved):
                t.append_json(t.shared_path(FILE), self._lines[offer])
                self._unsaved.discard(offer)

    def lines(self):
        with self.lock:
            return list(self._lines.values())


def cards(folder, history):
    """Write this computer's card, when it is new or has another name, and read the others'."""
    info, _ = t.read_machine()
    if not info or not t.valid_machine_id(info["id"]):
        return
    try:
        tracker_move.write_card(folder, info["id"], t.machine_label())
    finally:   # a folder that cannot be written is still read
        history.computers = tracker_move.read_cards(folder, info["id"])


def waiting_here(folder, holders):
    """The offers of these holder() answers that this computer may move in, oldest first."""
    import tracker_pack
    info, _ = t.read_machine()
    if not info:
        return []
    packs, out = tracker_move.FolderPackStore(folder), []
    for h in holders:
        if tracker_pack.may_take(h, info["id"]):
            r = h["record"]
            out.append({"id": r["ids"][0], "ids": r["ids"][:200], "offer": r["id"], "name": r["name"],
                        "from": r["from_label"], "at": tracker_move.stamped(r.get("at")),
                        "here": packs.size(r["pack"]) == r["size"]})
    return sorted(out, key=lambda x: (_when(x["at"]), x["offer"]))[:MAX_INCOMING]


def waiting_there(holders):
    """This computer's offers to a named computer that nobody has accepted or taken back."""
    info, _ = t.read_machine()
    if not info:
        return []
    return sorted(({"offer": h["record"]["id"], "ids": h["record"]["ids"], "to": h["record"]["to"],
                    "at": tracker_move.stamped(h["record"].get("at"))} for h in holders
                   if h["state"] == "offered" and h["record"]["from"] == info["id"] and h["record"]["to"]),
                  key=lambda o: o["offer"])


def read_moves(folder, history, seen=None):
    """One pass over the synced folder: what can be moved in here, and the lines of the history."""
    try:
        lines, holders = tracker_move.FolderStateStore(folder).read(seen)
    except OSError:
        history.incoming = []   # no button for what cannot be seen
        raise
    history.incoming = waiting_here(folder, holders)
    history.add(lines)   # first: a send started by the change below reads these
    waiting = waiting_there(holders)
    if waiting != history.outgoing:
        history.outgoing = waiting
        if history.changed:
            history.changed()


def reader(stop, history, every=EVERY):
    """The page server's thread: reads the synced folder until stop is set. A folder that cannot be read keeps what was
    read before; an error is logged once (until another one comes) and never ends the thread."""
    folder, seen, last = "", {}, ""
    while True:
        try:
            now = configured()
            if now != folder:
                folder, seen = now, {}
            if folder:
                read_moves(folder, history, seen)
                cards(folder, history)
            else:
                history.computers, history.incoming, history.outgoing = [], [], []
            last = ""
        except Exception as e:
            if type(e).__name__ != last:
                t.log(f"session moves: not read: {type(e).__name__}")
            last = type(e).__name__
        if stop.wait(every):
            return


def _when(text):
    """A record's time for sorting; the oldest time when there is none that can be read."""
    at = tracker_move.stamped(text)
    return dt.datetime.fromisoformat(at) if at else dt.datetime.min.replace(tzinfo=dt.timezone.utc)


def _labels(lines, me, mine):
    """A function: a computer's id to its name. This computer by its name now, another by the newest name the records
    give it, else its shortened id."""
    named = sorted((( _when(x[at]), x[who], x[label]) for x in lines
                    for who, label, at in (("from", "from_label", "at"), ("to", "to_label", "at"),
                                           ("accepted_by", "accepted_label", "accepted_at")) if x[who] and x[label]))
    known = {who: label for _, who, label in named}
    known[me] = mine
    return lambda who: known.get(who) or who[:8]


def _of_session(ids, lines):
    """The lines of one session: those with one of these IDs, and with any ID those lines add."""
    ids, found, rest = set(ids), [], list(lines)
    while more := [x for x in rest if ids & set(x["ids"])]:
        found += more
        rest = [x for x in rest if x not in more]
        ids.update(i for x in more for i in x["ids"])
    return sorted(found, key=lambda x: (x["generation"], _when(x["at"]), x["offer"]))


def _moved_to(item, found, me):
    """This computer's own newest move of this row, when the session is not back here since; else None. A later move
    between other computers is in the row's history only."""
    live = [x for x in found if x["accepted_by"] or not x["taken_back"]]
    mine = [x for x in live if x["from"] == me]
    if not mine or item["state"] == "running":
        return None
    parents = {x["parent"] for x in live}
    head = max((x for x in live if x["offer"] not in parents), default=None,
               key=lambda x: (x["generation"], x["accepted_by"] == me, x["offer"]))
    own = max(mine, key=lambda x: (x["generation"], x["offer"]))
    # its transcript, not "no_conversation": after /clear an earlier conversation can still be here
    if not head or head["accepted_by"] == me or any(t.transcript_of(i, None) for i in (item["id"], own["ids"][0])):
        return None
    return own


def apply(snap, lines):
    """Put the moves on the page's snapshot: "moves" and "move_count" on each row that was moved, and the rows that are
    now elsewhere into the group "moved". Only GET /api/sessions calls this: a send to a hub, /all and the MCP tools
    take a moved session from tracker_news.for_others instead, and a hub one version behind would drop a row of a group it does not know. snap changes only when the
    whole of it worked."""
    info, _ = t.read_machine()
    me = info["id"] if info else ""
    name = _labels(lines, me, t.machine_label())
    groups, gone = {}, []
    for group, items in snap["groups"].items():
        stay = []
        for item in map(dict, items):
            found = _of_session([item["id"], *item["prev"]], lines) if item["host"] != "wsl" else []
            head = _moved_to(item, found, me) if found else None
            if found:
                item["moves"] = [{"from": name(x["from"]), "to": name(x["accepted_by"] or x["to"]),
                                  "at": tracker_move.stamped(x["at"]), "accepted": bool(x["accepted_by"]),
                                  "back": x["taken_back"] and not x["accepted_by"]} for x in found]
                item["move_count"] = sum(bool(x["accepted_by"]) for x in found)
            if item.get("arrived") and not item["arrived"]["from"]:   # moved in by a version that did not note it
                got = [x for x in found if x["accepted_by"] == me]
                if got:
                    item["arrived"] = dict(item["arrived"], **{"from": name(got[-1]["from"])})
            if head:
                item.pop("arrived", None)
                folder = t.folder_name(item["cwd"], item["id"])
                if item["name"] == folder:   # its conversation is not here and no name of it is known
                    item["name"] = t.pick_name(offered=head["name"], folder=folder)
                at = tracker_move.stamped(head["accepted_at"] or head["at"])
                item.update(state="moved", resume="", no_conversation=False, aborted=False, stale=False,
                            moved={"to": name(head["accepted_by"] or head["to"]),
                                   "at": at, "accepted": bool(head["accepted_by"])})
                gone.append(item)
            else:
                stay.append(item)
        groups[group] = stay
    groups["moved"] = sorted(gone, key=lambda i: _when(i["moved"]["at"] or i["end"]), reverse=True)
    snap.update(groups=groups, moves=True)


_failed = ""


def show(snap, history):
    """apply(), for a page request: a failure leaves the plain list, and is logged once."""
    global _failed
    try:
        apply(snap, history.lines())
        _failed = ""
    except Exception as e:
        if type(e).__name__ != _failed:
            t.log(f"session moves: not shown: {type(e).__name__}")
        _failed = type(e).__name__
