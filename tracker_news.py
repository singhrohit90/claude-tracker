"""The news of a session move that a hub carries, so that the other computer shows it before the synced folder does.

The sender puts its waiting offers (moved out, not accepted, not taken back) beside the rows of the document it sends to
its hubs, and only those whose session has a row in it: what is hidden, ignored or not sent to hubs is in no news. A
computer asks its hubs for the offers made to it (Poller); a hub answers only with those of the asking machine. Everything
in the news is untrusted: it is shown, and a new offer in it drops the note of an earlier move in (tracker_moving), but a
move in takes its records and its files from the synced folder.

This module also holds what the moves mean for the rows that leave this computer (for_others), and keeps a session
that two machines list from being shown twice on /all and in Claude's answers (shown_once).
"""
import json
import re
import threading
import time

import tracker as t
import tracker_history
import tracker_move
import tracker_push as tp

MAX_OFFERS = 20
MAX_IDS = 20
EVERY = 5          # seconds between two questions to a hub
MAX_EVERY = 300    # and the most, for a hub that does not answer
FORGET = 600       # seconds a hub's last answer counts while it does not answer

_OFFER = re.compile(r"[0-9a-f]{32}")


def _text(v, limit):
    return isinstance(v, str) and len(v) <= limit and v.isprintable()


def _line(v, limit):
    """A name as one short printable line, as tracker_pack makes them: an offer is not lost for its name."""
    return "".join(c if c.isprintable() else " " for c in str(v)[:limit]).strip()


def clean(raw, to):
    """The well formed offers to the computer `to` in raw, which came from another computer."""
    out = []
    for v in raw[:MAX_OFFERS] if isinstance(raw, list) else []:
        if not isinstance(v, dict):
            continue
        ids, at = v.get("ids"), tracker_move.stamped(v.get("at"))
        if (isinstance(v.get("offer"), str) and _OFFER.fullmatch(v["offer"]) and v.get("to") == to and at
                and isinstance(ids, list) and 0 < len(ids) <= MAX_IDS
                and all(isinstance(i, str) and tracker_move._SESSION.fullmatch(i) for i in ids)
                and isinstance(v.get("name"), str) and _text(v.get("from"), 100)):
            out.append({"offer": v["offer"], "ids": list(ids), "name": _line(v["name"], 200),
                        "from": v["from"], "to": to, "at": at})
    return out


# ---------------------------------------------------------------- what leaves this computer

def for_others(groups, lines):
    """groups ({name: rows}) as others may see them after the moves in lines: a session another computer has accepted
    is left out, one that still waits says where to ("moving_to")."""
    info = t.read_machine()[0]
    if not info or not lines:
        return groups
    me = info["id"]
    name = tracker_history._labels(lines, me, t.machine_label())
    out = {}
    for group, rows in groups.items():
        out[group] = stay = []
        for item in rows:
            found = tracker_history._of_session([item["id"], *item["prev"]], lines) if item.get("host") != "wsl" else []
            move = tracker_history._moved_to(item, found, me) if found else None
            if move is None:
                stay.append(item)
            elif not move["accepted_by"]:
                folder = t.folder_name(item["cwd"], item["id"])
                if item["name"] == folder:   # as the page does it: the name the record gives
                    item = dict(item, name=t.pick_name(offered=move["name"], folder=folder))
                stay.append(dict(item, moving_to=(name(move["to"]) if move["to"] else "") or "another computer"))
    return out


def offers_for(groups, outgoing):
    """The news of the offers in outgoing (tracker_history) whose session has a row in groups, which hold only rows that
    may leave. Only IDs that the row carries."""
    out, label = [], _line(t.machine_label(), 100)
    for item in (i for rows in groups.values() for i in rows):
        if item.get("host") == "wsl":
            continue
        ids = {item.get("id"), *t.earlier_ids(item)}
        name = _line(item["name"], 200)
        out += [{"offer": o["offer"], "ids": [i for i in o["ids"] if i in ids][:MAX_IDS], "name": name,
                 "from": label, "to": o["to"], "at": o["at"]} for o in outgoing if o["ids"][0] in ids]
    return sorted(out, key=lambda o: o["offer"])


def shown_once(blocks):
    """blocks: the rows of each machine. A row that says "moving_to" is left out when another machine has that session
    (the news of the acceptance has not reached the sender yet)."""
    def ids(r):
        prev = r.get("prev") if isinstance(r.get("prev"), list) else []
        return {i for i in [r.get("id"), *prev] if isinstance(i, str)}

    def has(r):   # it can be worked on there; a moved row of an older sender cannot
        return not r.get("moving_to") and bool(r.get("resume") or r.get("resume_refused") or r.get("state") == "running")
    there = [set().union(*(ids(r) for r in rows if has(r))) for rows in blocks]
    return [[r for r in rows if not (r.get("moving_to") and any(ids(r) & other for n, other in enumerate(there)
                                                                 if n != here))]
            for here, rows in enumerate(blocks)]


# ---------------------------------------------------------------- what the receiving page lists

def incoming(folder, lines, heard):
    """The sessions that wait here: what the synced folder says (folder, History.incoming), and after it what only a
    hub has told (heard, clean()ed). The folder's word counts: news of an offer it knows, has seen replaced, or that
    is older than what it says of that session, is left out."""
    known = {x["offer"] for x in lines} | {x["parent"] for x in lines}
    out = [dict(x, hub=False) for x in folder]
    taken = {i for x in folder for i in x["ids"]}
    for o in sorted(heard, key=lambda o: (tracker_history._when(o["at"]), o["offer"]), reverse=True):
        ids = set(o["ids"])
        if o["offer"] in known or taken & ids or any(
                ids & set(x["ids"]) and tracker_history._when(x["at"]) > tracker_history._when(o["at"]) for x in lines):
            continue
        taken |= ids
        out.append({"id": o["ids"][0], "ids": o["ids"], "offer": o["offer"], "name": o["name"], "from": o["from"],
                    "at": o["at"], "here": False, "hub": True})
    return sorted(out, key=lambda x: (tracker_history._when(x["at"]), x["offer"]))


# ---------------------------------------------------------------- asking the hubs

def ask(url, token):
    """(status, answer) of one question to a hub, with the proof and connection rules of every send."""
    reply = []
    status = tp.post(url, token, {}, path=tp.MOVES_PATH, reply=reply)[0]
    try:
        return status, json.loads(reply[0].decode("utf-8")) if reply else None
    except (ValueError, RecursionError):
        return status, None


class Poller:
    """What each hub last told. step() asks the hubs that are due; a hub that does not answer as one is asked less
    often, and logged once until it does."""

    def __init__(self, clock=time.time, send=ask):
        self.clock, self.send = clock, send
        self.lock = threading.Lock()
        self._hubs = {}   # url -> {"token", "next", "every", "offers", "at", "logged"}

    def step(self, hubs, me):
        """hubs: the hub list of a send; one without a token, or a join no hub has accepted yet, is not asked."""
        live = {h["url"]: h for h in hubs if h.get("token") and not h.get("waiting")}
        with self.lock:
            for url in [u for u in self._hubs if u not in live]:
                del self._hubs[url]
        for url, h in live.items():
            with self.lock:
                s = self._hubs.get(url)
                if s is None or s["token"] != h["token"]:
                    s = self._hubs[url] = {"token": h["token"], "next": 0, "every": EVERY, "offers": [],
                                           "at": self.clock(), "logged": False}
            if self.clock() < s["next"]:
                continue
            status, answer = self.send(url, h["token"])
            now = self.clock()
            found = answer.get("moves") if isinstance(answer, dict) else None
            if status == 200 and isinstance(found, list):
                s.update(offers=clean(found, me), at=now, every=EVERY, logged=False)
            else:
                if not s["logged"]:
                    why = f"HTTP {status}" if status else "no answer"
                    t.log(f"moves: {h.get('host')} told nothing ({why}); it is asked less often")
                s.update(every=min(s["every"] * 2, MAX_EVERY), logged=True)
                if now - s["at"] >= FORGET:
                    s["offers"] = []
            s["next"] = now + s["every"]

    def offers(self):
        with self.lock:
            return [o for s in self._hubs.values() for o in s["offers"]]


def run(stop, poller, hubs):
    """The page server's thread. hubs(): the hubs to ask, [] when session move is not set up here."""
    last = ""
    while not stop.is_set():
        try:
            got = hubs()
            info = t.read_machine()[0]
            poller.step(got if info else [], info["id"] if info else "")
            last = ""
        except Exception as e:
            if type(e).__name__ != last:
                t.log(f"moves: hubs not asked: {type(e).__name__}")
            last = type(e).__name__
        stop.wait(1)
