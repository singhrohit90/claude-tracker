"""Session move: "What happened?" for a moved session, in plain words, for the page and `tracker.py session-check`.

For each session: where it is now, what happened last, and what to do (a button, or a PowerShell command with full
paths). It only reads: no record, lock, temporary file or computer card is written. When the records cannot tell, it
says so. The words never name the records: it is for someone who forgot how session move works.
"""
import datetime as dt
import glob
import os
import zipfile

import tracker as t
import tracker_cloud
import tracker_history
import tracker_move
import tracker_pack as tp

TRACKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tracker.py")
NOWHERE = "a computer that could not be told"


def command(*args):
    """A PowerShell command of this clone's tracker."""
    return " ".join(["python", t.quoted(TRACKER), *args])


def _when(text):
    at = tracker_move.stamped(text)
    return dt.datetime.fromisoformat(at).astimezone().strftime("%Y-%m-%d %H:%M") if at else ""


def _at(record):
    when = _when(record.get("at")) if record else ""
    return f" on {when}" if when else ""


def _answer(sid, name, where, what, now, commands=(), at=""):
    return {"id": sid, "name": name, "where": where, "what": what, "now": now,
            "commands": [command(*c) for c in commands], "at": tracker_move.stamped(at)}


def _sessions(store):
    """[(holder answer, records, IDs)] of every session the synced folder knows, also the ones taken back."""
    found = [(key, *store._read(key)) for key in store._folders()]
    out, seen = [], set()
    for key, records, _ in found:
        ids = {i for r in records if r["event"] == "offer" for i in r["ids"]} | {key}
        about = store._about(found, ids)
        keys = frozenset(k for k, _, _ in about)
        merged = store._merged(about)
        # no offer and nothing missing: a folder with no move in it
        if keys and keys not in seen and (merged["state"] == "unknown"
                                          or any(r["event"] == "offer" for _, f, _ in about for r in f)):
            seen.add(keys)
            every = [r for _, found_, _ in about for r in found_]
            ids |= {i for r in every if r["event"] == "offer" for i in r["ids"]}
            out.append((merged, every, ids))
    return out


def _versus_pack(packs, record, files):
    """The first of these copies that is not the start of what was sent, else "". None when that cannot be known."""
    sid = record["ids"][0]
    try:
        path = packs._path(record["pack"])
        if packs.size(record["pack"]) != record["size"] or tp._sha(path) != record["sha256"]:
            return None
        with zipfile.ZipFile(path) as z:
            for f in files:
                left = os.path.getsize(f)
                with open(f, "rb") as mine, z.open(f"session/{sid}.jsonl") as sent:
                    while left:
                        block = mine.read(min(left, 1 << 20))
                        got = b""
                        while len(got) < len(block):
                            part = sent.read(len(block) - len(got))
                            if not part:
                                break
                            got += part
                        if not block or got != block:
                            return f
                        left -= len(block)
        return ""
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        return None


class _Here:
    """What is on this computer."""

    def __init__(self, s, store, packs):
        self.s, self.store, self.packs = s, store, packs
        self.me, self.sources, self._rows = s["id"], t.profiles()[0], None

    def copies(self, ids):
        return [f for i in sorted(ids) for _, f in tp.copies(i, self.sources)]

    def put_away(self, ids):
        return [f for i in sorted(ids) for f in tp.put_away_copies(i, self.sources)]

    def resume(self, sid):
        """The row's resume command, "" when the session is not in the list."""
        if self._rows is None:
            with t.deferring():
                self._rows = {r["id"]: r for r in t.collect(show_all=True, wsl=False)[0]}
        r = self._rows.get(sid)
        return t.resume_cmd(r) if r else ""


def _about(here, h, records, ids, label):
    """The answer for one session the synced folder knows."""
    offers = {r["id"]: r for r in records if r["event"] == "offer"}
    newest = max(offers.values(), key=lambda r: (r["generation"], r.get("at", "")), default=None)
    state, head, me = h["state"], h["record"], here.me
    top = head or newest
    sid = top["ids"][0] if top else sorted(ids)[0]
    name = (top["name"] if top else "") or sid[:8]
    check = ("session-check", sid)

    def answer(where, what, now, commands=(), record=None):
        return _answer(sid, name, where, what, now, commands, (record or top or {}).get("at", ""))

    mine = here.copies(ids)
    listed = ", ".join(mine)
    if state == "unknown":
        return answer("Not known yet", "The synced folder does not hold all of its history here yet.",
                      "Wait until your sync program says the folder is up to date, then ask again. Change no files.",
                      [check])
    if state == "split":
        return answer("Two copies may exist",
                      "Two computers acted on it before they had synced with each other."
                      + (f" The copy on this computer: {listed}" if mine else " There is no copy on this computer."),
                      "Nothing is done by itself, and they cannot be merged: compare the copies and keep one.")

    cancel = ("move-out", "--cancel", sid)
    pull = ("session-pull", sid)
    back = [r for r in records if r["event"] == "cancel" and r["offer"] in offers
            and r["machine"] == offers[r["offer"]]["from"]
            and (not head or offers[r["offer"]]["generation"] > head["generation"])]
    back = max(back, key=lambda r: offers[r["offer"]]["generation"], default=None)

    if state == "offered":
        sender, to, claimed = head["from"], head["to"], h["claimed_by"]
        sent = f"{label(sender)} moved it out{_at(head)}."
        size = here.packs.size(head["pack"])
        pack = "" if size == head["size"] else \
            "The pack with its conversation is missing from the synced folder." if size is None else \
            "The pack with its conversation is not all here yet."
        if claimed == me:
            return _cut_off(here, h, answer, label, pack)
        if claimed:
            claim = next((r for r in records if r["event"] == "claim" and r["machine"] == claimed
                          and r["offer"] == head["id"]), None)
            return answer(f"Being moved in on {label(claimed)}",
                          f"{sent} {label(claimed)} started moving it in{_at(claim)} and has not finished.",
                          f"Wait. If it stays like this, open What happened? on {label(claimed)}.", record=claim)
        if sender == me:
            other = label(to) if to else "another computer"
            where = f"Waiting to be moved in on {other}"
            what = f"{sent} Nobody has moved it in yet, and it cannot be resumed here: its files are put away."
            if mine:
                what += f" But there is also a copy in this computer's list, do not resume it: {listed}"
            if pack:
                what += " " + pack + " Take back still works: your files are here."
            return answer(where, what, f"On {other}: press Move in on its row under Moved in, at the top of the page. Or, to "
                          "go on working here, press Take back in the row's details, or run this in PowerShell:",
                          [cancel])
        if to not in ("", me):
            return answer(f"Waiting to be moved in on {label(to)}", sent,
                          f"Nothing to do here: only {label(to)} can move it in. {label(sender)} can still take it "
                          "back.")
        if pack:
            return answer("Waiting to be moved in here", f"{sent} {pack}",
                          "Wait for your sync program, then press Move in on its row under Moved in, at the top of the page, "
                          "or run this in PowerShell:", [pull])
        files = mine + here.put_away(ids)
        differs = _versus_pack(here.packs, head, files) if files else ""
        if differs:
            return answer("Waiting to be moved in here, but a copy here does not match",
                          f"{sent} This copy on this computer has a newer or different version: {differs}",
                          "Move in refuses while that copy is there, and the two cannot be merged. To take the version "
                          "that was sent, move that file out of its folder yourself, then press Move in, or run:",
                          [pull])
        more = "" if differs == "" else " Whether the copy here matches could not be checked."
        return answer("Waiting to be moved in here", sent + more,
                      "Press Move in (Try again, if it was refused) on its row under Moved in, at the top of the page, or run "
                      "this in PowerShell:", [pull])

    if state == "held" and h["machine"] == me:
        arrival = next((r for r in records if r["event"] == "arrived" and r["offer"] == head["id"]
                        and r["machine"] == me), None)
        what = f"Moved in from {label(head['from'])}{_at(arrival)}."
        if mine:
            resume = here.resume(sid)
            if resume:
                out = answer("On this computer", what, "Resume it in PowerShell with this command:", record=arrival)
                out["commands"] = [resume]
                return out
            return answer("On this computer", what + " It is not in the list yet.",
                          "Run this in PowerShell: it adds it to the list. It may then say it was already moved in, "
                          "which is right.", [pull], record=arrival)
        if back and offers[back["offer"]]["from"] == me and here.put_away(ids):
            return answer("Taken back, but not put back",
                          f"{what} You moved it out again and took it back{_at(back)}, and its files were not put "
                          "back.",
                          "Run this in PowerShell to put them back:", [cancel], record=back)
        away = here.put_away(ids)
        return answer("Arrived on this computer, but its conversation is not here now", what,
                      "It may have been deleted or moved by hand. " +
                      (f"An older copy that was put away is here: {away[-1]}" if away else
                       "Look in your Claude folder under session-move-backup."), record=arrival)

    if state == "held":
        holder = label(h["machine"])
        arrival = next((r for r in records if r["event"] == "arrived" and r["offer"] == head["id"]
                        and r["machine"] == h["machine"]), None)
        what = f"{holder} moved it in{_at(arrival)}, from {label(head['from'])}."
        if back:
            what += f" It was moved out again and taken back{_at(back)}."
        if mine:
            what += f" There is also a copy on this computer, do not resume it: {listed}"
        return answer(f"On {holder}", what, f"Work on it there. To have it here, on {holder} press Move out on its row "
                      "and choose this computer.", record=arrival)

    # none: every move was taken back
    sender = offers[back["offer"]]["from"] if back and back["offer"] in offers else ""
    took = f"{label(sender) if sender else NOWHERE} moved it out and took it back{_at(back)}."
    if sender != me:
        return answer(f"On {label(sender) if sender else NOWHERE}", took, "Work on it there.", record=back)
    if mine:
        return answer("On this computer", took, "Nothing to do: it is in this computer's list.", record=back)
    if here.put_away(ids):
        return answer("Taken back, but not put back", took + " Its files were not put back.",
                      "Run this in PowerShell to put them back:", [cancel], record=back)
    return answer("Not on this computer", took,
                  "No copy is here. Look in your Claude folder under session-move-backup.", record=back)


def _cut_off(here, h, answer, label, pack):
    """The answer when this computer started to move it in and has not finished."""
    head, me = h["record"], here.me
    sid = head["ids"][0]
    word, found, _ = tp.cut_off(here.store, head, me, here.sources)
    paths = ", ".join(f for _, f in found)
    where = "Being moved in on this computer, not finished"
    sent = f"{label(head['from'])} moved it out{_at(head)}. This computer started moving it in"
    pull, give_up = ("session-pull", sid), ("session-pull", "--release", sid)
    wait = " If a move in is still running here, wait for it."
    if word in ("same", "continued"):
        went_on = " You have gone on working in it since." if word == "continued" else ""
        return answer(where, f"{sent}, and the conversation is here. Only telling the other computer is missing."
                      + went_on,
                      "Nothing is lost and you can keep working. To finish, press Move in on its row under Moved in, at the "
                      "top of the page, or run this in PowerShell:" + wait, [pull])
    if word == "different":
        return answer(where, f"{sent}, but the conversation here is not the one that was sent: {paths}",
                      "Nothing is changed by itself. To take the version that was sent, move that file out of its "
                      "folder yourself and then press Move in. To give the move in up instead (so another computer "
                      "can do it), move the file out and run the second command.", [pull, give_up])
    what = f"{sent} and stopped before the conversation arrived."
    if found:
        what = (f"{sent} and stopped. A copy of the conversation is here, but nothing says that it is the one that was "
                f"sent: {paths}")
    if pack:
        what += " " + pack
    then = " If it then says that this computer has a newer version, that copy holds your work: keep one." \
        if found else ""
    return answer(where, what, "Press Try again, or Move in on its row under Moved in, at the top of the page, or run the "
                  "first command in PowerShell. To give it up, so that it can be moved in elsewhere, run the second."
                  + then + wait, [pull, give_up])


def _unrecorded(here, ids):
    """The answer for a session of this computer that the synced folder knows nothing about, None when there is
    nothing to say. ids: its current ID first."""
    sid = ids[0]
    away = here.put_away(ids)
    mine = here.copies(ids)
    if mine:
        return _answer(sid, sid[:8], "On this computer", "The synced folder has no move of it.",
                       "Nothing to do: it is in this computer's list. A move out that stopped early leaves it as it "
                       "was.")
    if away:
        stamp = os.path.basename(os.path.dirname(away[-1]))[4:19]
        try:
            at = dt.datetime.strptime(stamp, "%Y%m%d-%H%M%S").astimezone().isoformat(timespec="seconds")
        except ValueError:
            at = ""
        sid = os.path.basename(away[-1])[:-6]
        if not isinstance(tp._noted(os.path.dirname(away[-1])).get("transcript"), str):   # cancel() refuses it
            return _answer(sid, sid[:8], "Not known: it was moved out by something else",
                           f"Its files were put away{f' on {_when(at)}' if at else ''}, but not by this version of the "
                           "tracker, and the synced folder has no move of it. Another computer may have it.",
                           "Look for it on your other computers first and work on it there. Only when it is on none of "
                           f"them, use the copy that was put away here: {away[-1]}", at=at)
        return _answer(sid, sid[:8], "Put away on this computer, but never offered",
                       f"A move out put its files away{f' on {_when(at)}' if at else ''} and the synced folder has no "
                       "move of it, so no other computer can move it in.",
                       "Wait until your sync program says the folder is up to date. If this answer stays the same, "
                       "press Take back where the page offers it, or run this in PowerShell:",
                       [("move-out", "--cancel", sid)], at)
    return None


def report(ids=()):
    """The answers for the sessions that go by one of these IDs, else for every session that was moved, newest first."""
    ids = [i.lower() for i in ids]
    first = ids[0] if ids else ""
    again = [("session-check", first)] if first else [("session-check",)]
    try:
        s = tp.settings()
        store, packs = tp.stores(s)
        here = _Here(s, store, packs)
        sessions = _sessions(store)
    except (tp.Refused, OSError) as e:
        why = str(e) if isinstance(e, tp.Refused) else f"the synced folder cannot be read ({type(e).__name__})"
        return [_answer(first, first[:8], "Not known", why[:1].upper() + why[1:] + ".",
                        "Make the synced folder available (start your sync program, connect the drive, or set it in "
                        "Settings > Session move), then ask again:", again)]
    lines = tracker_move._lines([r for _, records, _ in sessions for r in records])
    named = tracker_history._labels(lines, s["id"], s["label"])

    def label(who):
        return "this computer" if who == s["id"] else named(who)

    if ids:
        sessions = [x for x in sessions if set(ids) & x[2]]
    out = []
    for h, records, known in sessions:
        out.append(_about(here, h, records, known, label))
    if ids and not out:
        one = _unrecorded(here, ids)
        out = [one or _answer(first, first[:8], "Not known here", "No move of it is known to this computer, and it is "
                              "not in this computer's list.", "Check the ID. If it was just moved from another "
                              "computer, wait for your sync program, then ask again:", again)]
    if not ids:
        known = {i for _, _, x in sessions for i in x}
        for source in here.sources:
            pattern = os.path.join(glob.escape(source["dir"]), tp.KEEP, "out-*", "*.jsonl")
            for f in glob.glob(pattern):
                sid = os.path.basename(f)[:-6]
                if sid not in known and tracker_move._SESSION.fullmatch(sid) and not here.copies([sid]):
                    known.add(sid)
                    out.append(_unrecorded(here, [sid]))
    return sorted(out, key=lambda a: (tracker_history._when(a["at"]), a["id"]), reverse=True)


def _size(n):
    return f"{n / 1024 ** 2:.1f} MB" if n >= 1024 ** 2 else f"{n // 1024} KB"


def look(ids, offer):
    """Check now: what the synced folder holds of this offer now, in short sentences, for the computer that sent it or
    the one that waits for it. Records are read; a pack is never opened, only its size and Windows' cloud state are
    asked, so that nothing is downloaded. Raises tracker_pack.Refused and OSError when the folder cannot be used."""
    s = tp.settings()
    store, packs = tp.stores(s)
    line = next((x for x in store.table() if x["offer"] == offer), None)
    h = store.holder(line["ids"] if line else ids)
    record = h["record"] if h["record"] and h["record"]["id"] == offer else None
    if line and line["from"] == s["id"]:
        if line["accepted_by"]:
            return ["It has been moved in on " + (line["accepted_label"] or "another computer")]
        if line["taken_back"]:
            return ["It was taken back"]
        out = ["Nobody has accepted it yet"]
        if record:
            key = record["pack"].split("/")[0]
            up = tracker_cloud.uploaded([packs._path(record["pack"]),
                                         os.path.join(s["folder"], key, "records", f"offer-{offer}.json")])
            if up is not None:
                out.append("Uploaded" if up else "Still uploading")
        return out
    if not line:
        return ["The offer has not arrived", "The files have not arrived"]
    if line["taken_back"] and not line["accepted_by"]:
        return ["It was taken back on the computer that sent it"]
    if line["accepted_by"] not in ("", s["id"]):
        return ["Another computer has moved it in"]
    out = ["The offer has arrived"]
    if record:
        size = packs.size(record["pack"])
        out.append("The files have not arrived" if size is None
                   else "The files are in the cloud, not yet on this computer: Move in downloads them"
                   if tracker_cloud.cloud_only(packs._path(record["pack"]))
                   else "The files are complete" if size == record["size"]
                   else f"The files are not complete: {_size(size)} of {_size(record['size'])}")
    return out


def text(answers):
    """The lines `tracker.py session-check` prints."""
    out = []
    for a in answers:
        out += [""] if out else []
        out += [f"{a['name']}  ({a['id']})" if a["id"] else "Session move", f"  Where: {a['where']}",
                f"  What happened: {a['what']}", f"  What to do: {a['now']}"]
        out += [f"    {c}" for c in a["commands"]]
    return out or ["No session has been moved yet."]
