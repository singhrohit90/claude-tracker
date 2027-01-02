"""The sessions page's "Move to <label>": a session goes to another Claude profile of this computer.

A job waits until the session is closed and quiet (the rule of Move out), copies its conversation into the other
profile's folder and gives the command that resumes it there. Claude Code then makes a new session from the copy, with a
new ID; the job finds it, carries the pin, comments, name and hide to it and puts the copy away. The original is never
changed. None of this needs session move: no synced folder and no other computer is involved.

The jobs are kept in session-switches.json, so they go on after a restart or a crash. tracker.py reads that file too
(read_switches), for the list and for what may leave this computer, so a record is saved before anything it says is
done. One thread does the jobs one after the other. The page only asks for one and shows it.
"""
import contextlib
import glob
import json
import os
import shutil
import threading
import time
import uuid

import tracker as t
import tracker_move
import tracker_moving
import tracker_pack as pack

WAIT_LIMIT = 3600          # an older press must not move a session the owner has gone on using
TICK = 1                   # seconds between two looks at the jobs
RETRY = 5                  # seconds before another try after something that can pass
# a copy waits for days sometimes, and each look reads files: often only while the owner is likely at it
FRESH = 600                # seconds after the copy in which it is looked at every READY_SOON
READY_SOON, READY_LATER = 2, 15
OPEN_LOOK = 5              # between two looks at a new session that is still open
MAX_RECORDS = 500          # done records stay: they are what marks a session as moved
FORK_GRACE = 30            # seconds a session made from a copy may take to show that it runs
WSL_RETRY = 60             # seconds between two tries to read WSL's marks for a job that waits for them
LONG_BYTES = 1024 ** 2     # transcript since the last compaction: above this the first answer there costs much
MAX_JSON = 16 * 1024 ** 2  # of a settings file of Claude Code
CARRY = ("hide", "pin", "comments", "name", "away")   # what is left to do once the new session is known
COMPACTED = (b'"isCompactSummary":true', b'"compact_boundary"')
NOT_USABLE = "Claude's earlier hidden reasoning. All messages and results are used; the original can still use it"
STAYS = "Artifacts, the connectors of the account, and running agents and timers stay with the original"
COST = "The first answer there reads the whole chat again"
COST_LONG = "This is a long chat: /handoff here and a new session there costs less"
CHECK_PRIVACY = "Check that this chat holds nothing that belongs to your company"


class Refused(Exception):
    pass


def _originals(rec):
    return glob.glob(os.path.join(glob.escape(rec["from_dir"]), "projects", glob.escape(rec["project"]),
                                  rec["id"] + ".jsonl"))


def _target(label):
    profiles = t.configured_profiles()
    if len(profiles) < 2:
        raise Refused("this needs two or more profiles in the settings")
    found = next((p for p in profiles if p["label"] == label), None)
    if not found:
        raise Refused("no profile here has that label: reload the page")
    if not os.path.isdir(found["dir"]):
        raise Refused(f"the folder of the profile {label} is not there")
    return found, profiles


def _find(row, to_label):
    """(the profile the row is in, the target, the transcript). Refused for what cannot be moved at all."""
    target, profiles = _target(to_label)
    if row.get("host") == "wsl" or row.get("entrypoint") not in ("", "cli"):
        raise Refused("only a Windows session you worked in can be moved")
    source = next((p for p in profiles if t.norm(p["dir"]) == t.norm(row["source_dir"])), None)
    if not source:
        raise Refused("the session's profile is not in the settings: reload the page")
    if source is target or t.norm(source["dir"]) == t.norm(target["dir"]):
        raise Refused(f"it is in the profile {to_label} already")
    found = pack.copies(row["id"], [source])
    if row.get("no_conversation") or not found:
        raise Refused("this session has no saved conversation")
    if len(found) > 1:
        raise Refused("there are several copies of this session here")
    return source, target, found[0][1]


def _ids_of(row, source):
    """The IDs whose comments and pin are this session's."""
    sid = row["id"]
    return list(dict.fromkeys([sid] + [i for i in row.get("owned") or [] if tracker_move._SESSION.fullmatch(i)]
                              + pack._earlier_ids(source["dir"], sid)))


def _hide_ids(row, source):
    """The IDs a hide counts under: every one it had before /clear, also one resumed later as a row of its own."""
    more = pack._earlier_ids(source["dir"], row["id"], resumed=True) + t.earlier_ids(row)
    return list(dict.fromkeys(_ids_of(row, source) + [i for i in more if tracker_move._SESSION.fullmatch(i)]))


def _in_target(rec):
    """Whether the target already has anything of this ID."""
    top = os.path.join(glob.escape(rec["to_dir"]), "projects")
    return bool(glob.glob(os.path.join(top, "*", rec["id"] + ".jsonl"))) \
        or os.path.lexists(os.path.splitext(t.switch_copy(rec))[0])


def _marks(ids):
    """As pack._marks, from WSL's lines as they were read last: nothing of a move waits for WSL."""
    try:
        return pack._marks(ids, wsl=False)[0]
    except pack.Refused as e:
        raise Refused(str(e)) from None


# ---------------------------------------------------------------- what the new session is

def _new_id(rec, seen):
    """The session Claude Code made from the copy, or "": never one that was there before the copy. The earliest of
    several. seen: {path: (size, time)} of the transcripts found to be no such session, not read again until they
    change."""
    events = t.fork_events(rec)
    found = []
    for sid, path in t.made_from_copy(rec, events, seen).items():
        if tracker_move._SESSION.fullmatch(sid):
            with contextlib.suppress(OSError):
                found.append((events.get(sid, float("inf")), os.stat(path).st_ctime, sid))
    return min(found)[2] if found else ""


def _open_in_target(rec, *ids):
    return any(i in ids for i, _ in pack.running([{"dir": rec["to_dir"]}]))


def _new_in_target(rec):
    """Whether a session runs in the target that may be the one made from the copy (tracker.switch_origins)."""
    return any(i != rec["id"] and any(not sure for _, sure in t.switch_origins(
        {"id": i, "cwd": cwd, "source_dir": rec["to_dir"]}, [rec])) for i, cwd in pack.running([{"dir": rec["to_dir"]}]))


def _read_marks():
    with contextlib.suppress(OSError):   # a damaged Windows file is said where the marks are used
        t.read_marks(bad=[])


# ---------------------------------------------------------------- the copy

def _temp(folder, sid):
    return os.path.join(folder, f".switch-{sid}-{uuid.uuid4().hex[:8]}.moving")


def _clear_temps(rec):
    folder = os.path.dirname(t.switch_copy(rec))
    for p in glob.glob(os.path.join(glob.escape(folder), f".switch-{rec['id']}-*.moving")):
        shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)


def _copy_session(rec, transcript, made):
    """The session folder first and the transcript last, each under a temporary name first: it is never half there.
    made gets each of the two once it is in place."""
    dest = t.switch_copy(rec)
    folder = os.path.dirname(dest)
    os.makedirs(folder, exist_ok=True)
    base = os.path.splitext(transcript)[0]
    if os.path.isdir(base) and not os.path.islink(base):
        temp = _temp(folder, rec["id"])
        os.mkdir(temp)
        for rel, p in pack._files(base):
            to = os.path.join(temp, *rel.split("/"))
            os.makedirs(os.path.dirname(to), exist_ok=True)
            shutil.copy2(p, to)
        pack._move(temp, os.path.splitext(dest)[0])
        made.append(os.path.splitext(dest)[0])
    temp = _temp(folder, rec["id"])
    shutil.copyfile(transcript, temp)
    pack._move(temp, dest)
    made.append(dest)


def _remove_copy(rec, made):
    """Take back what _copy_session made, and nothing else. Only for a copy nothing can have resumed."""
    _clear_temps(rec)
    for p in reversed(made):
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
        elif os.path.isfile(p):
            pack._patiently(os.remove, p)


def _memory_dir(profile_dir, cwd):
    """Claude Code keeps a project's memory under the top folder of its repo."""
    try:
        top = pack.git_top(cwd) or cwd
    except (pack.Refused, OSError):
        top = cwd
    return os.path.join(profile_dir, "projects", t.project_key(top), "memory")


def _copy_memory(rec):
    """(notes copied, names of notes kept as the target has them). Nothing of the target is lost: a MEMORY.md that gets
    lines added is kept first."""
    source, dest = (_memory_dir(rec[k], rec["cwd"]) for k in ("from_dir", "to_dir"))
    copied, kept = 0, []
    for rel, path in list(pack._files(source)):
        to = os.path.join(dest, *rel.split("/"))
        os.makedirs(dest, exist_ok=True)
        if not pack._within(os.path.dirname(to), dest):   # a link would lead out of the folder
            kept.append(rel)
            continue
        os.makedirs(os.path.dirname(to), exist_ok=True)
        temp = _temp(os.path.dirname(to), rec["id"])
        if not os.path.lexists(to):
            shutil.copyfile(path, temp)
            pack._move(temp, to)
            copied += 1
        elif os.path.islink(to) or not os.path.isfile(to):
            kept.append(rel)
        elif pack._sha(to) != pack._sha(path):
            if rel != "MEMORY.md":
                kept.append(rel)
                continue
            merged = pack._union(to, path)
            with open(temp, "x", encoding="utf-8", errors="surrogateescape", newline="") as f:
                f.write(merged)
            if pack._sha(temp) == pack._sha(to):   # it has every line already
                os.remove(temp)
                continue
            keep = os.path.join(rec["to_dir"], pack.KEEP, f"switch-{pack._stamp()}-{rec['id'][:8]}")
            os.makedirs(keep)
            shutil.copyfile(to, os.path.join(keep, "MEMORY.md"))
            pack._patiently(os.replace, temp, to)
            copied += 1
    return copied, kept


@pack._alone
def _put_away_copy(rec):
    """Move the copy under the old ID out of the list of the target profile; nothing is deleted."""
    dest = t.switch_copy(rec)
    if os.path.isfile(dest):
        away = os.path.join(rec["to_dir"], pack.KEEP, f"switch-{pack._stamp()}-{rec['id'][:8]}")
        os.makedirs(away)
        pack._put_away(dest, away)


# ---------------------------------------------------------------- the notices

def _json_at(path):
    try:
        with open(path, "rb") as f:
            v = json.loads(f.read(MAX_JSON))
    except (OSError, ValueError, RecursionError):
        return {}
    return v if isinstance(v, dict) else {}


def _keys(v):
    return {k for k in v if isinstance(k, str)} if isinstance(v, dict) else set()


def _inventory(folder, cwd):
    """Names (never values: these files hold secrets) of what a session finds in this profile."""
    skills = {os.path.basename(os.path.dirname(p))
              for p in glob.glob(os.path.join(glob.escape(folder), "skills", "*", "SKILL.md"))}
    top = os.path.join(folder, "commands")
    commands = {rel[:-3].replace("/", ":") for rel, _ in pack._files(top) if rel.endswith(".md")}
    # Claude Code's own folder has this file beside it, any other profile folder inside it
    beside = os.path.dirname(folder) if t.norm(folder) == t.norm(t.default_home()) else folder
    claude = _json_at(os.path.join(beside, ".claude.json"))
    mcp = _keys(claude.get("mcpServers"))
    projects = claude.get("projects")
    for k, v in (projects.items() if isinstance(projects, dict) else ()):
        if t.norm(k) == t.norm(cwd) and isinstance(v, dict):
            mcp |= _keys(v.get("mcpServers"))
    enabled = _json_at(os.path.join(folder, "settings.json")).get("enabledPlugins")
    plugins = {k for k, v in enabled.items() if v is True} if isinstance(enabled, dict) else set()
    return {"skills": skills, "commands": commands, "mcp": mcp, "plugins": plugins}


def needs_check(to_label):
    """Whether the owner must say that the chat holds nothing of their company: the target is a personal profile, or
    which profiles are personal is not known."""
    stored = pack.stored()
    known = any(p["personal"] for p in stored["profiles"]) and not stored["gone"]
    return not known or any(p["personal"] and p["label"] == to_label for p in stored["profiles"])


def _long(transcript):
    since = total = 0
    with open(transcript, "rb") as f:
        for line in f:
            total += len(line)
            if any(mark in line for mark in COMPACTED):
                since = total
    return total - since > LONG_BYTES


def look(row, to_label, comments, artifacts):
    """What the page shows before a move. Reads only; names and counts, never contents."""
    source, target, transcript = _find(row, to_label)
    ids = _ids_of(row, source)
    cwd = pack._session_folder(transcript) or row["cwd"]
    here, there = _inventory(source["dir"], cwd), _inventory(target["dir"], cwd)
    check = needs_check(to_label)
    return {"to": to_label, "name": row["name"],
            "comes": {"pin": "pin" in _marks(ids), "comments": comments},
            "memory": sum(1 for _ in pack._files(_memory_dir(source["dir"], cwd))),
            "not_usable": NOT_USABLE,
            "stays": {"text": STAYS, "artifacts": artifacts,
                      **{k: sorted(here[k] - there[k], key=str.casefold) for k in here}},
            "cost": [COST] + ([COST_LONG] if _long(transcript) else []),
            "privacy": CHECK_PRIVACY if check else f"This chat will be in the account of {to_label}",
            "check": check}


# ---------------------------------------------------------------- the jobs

class Switches:
    """The records, oldest first. state: wait (until closed), work (copying), ready (the owner resumes it there), done
    (moved; "carried" says what is still to do), refused, back (taken back). copy: "there" while the other profile may
    hold something that can be resumed. comments(ids, new_id): copies the comments, True when it is done.
    Only the worker thread calls step()."""

    def __init__(self, comments=lambda ids, new_id: True, clock=time.time):
        self.comments, self.clock = comments, clock
        self.lock = threading.Lock()     # guards the records, closed and the file
        self.acting = threading.Lock()   # one action on a record at a time: the worker's or a Stop
        self.wake = threading.Event()
        self.closed = False
        self.broken = ""
        self._records = []
        self._live = {}                  # by record key: what is not saved (phase, until, checked, not_before, lost)
        self.reader = None               # the thread that reads WSL's marks
        self._next_read = 0

    # -------- the file

    def load(self):
        found, problem = t.read_switches()
        with self.lock:
            if problem and problem != self.broken:
                t.log(f"profile moves: {problem}")
            self.broken = problem
            self._records = found
            self._live = {x["key"]: {"lost": True} for x in found if x["state"] == "work"}

    def _save(self):
        """False when that failed. A file that cannot be read now is left as it is. The lock is held."""
        problem = t.read_switches()[1]
        if problem:
            t.log(f"profile moves: not saved: {problem}")
            return False
        path = t.shared_path(t.SWITCH_FILE)
        try:
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"switches": self._records}, f)
            t._replace_retry(path + ".tmp", path)
        except OSError as e:
            t.log(f"profile moves: cannot write {t.SWITCH_FILE}: {type(e).__name__}")
            return False
        return True

    def _set(self, rec, **new):
        """Change a record, on disk too. False when it could not be saved."""
        with self.lock:
            rec.update(new)
            if rec["copy"] == "away":
                rec["before"] = []   # nothing can be made from the copy any more, so nothing asks for it
            return self._save()

    def _note(self, rec):
        return self._live.setdefault(rec["key"], {})

    def _forks(self, rec, new_id):
        """What else was made from the copy by now: saved with the state, so no session of it is ever unknown."""
        return t.switch_forks(rec, new_id, self._note(rec).setdefault("seen", {}))

    def _note_forks(self, rec, **more):
        """Note what else was made from the copy, in one write with more. One noted for the first time may have to be
        hidden, so a hide that was settled is open again (_carry)."""
        forks = self._forks(rec, rec["new_id"])
        if set(forks) - set(rec.get("forks") or ()):
            more["carried"] = [c for c in more.get("carried", rec["carried"]) if c != "hide"]
        if more or forks != rec.get("forks", []):
            self._set(rec, forks=forks, **more)

    # -------- what the page asks

    def _relabel(self):
        with self.lock:
            t.switch_labels(self._records)

    def active(self, ids):
        """The label of the profile a move of one of these IDs is going to, or "" when none is on its way."""
        self._relabel()
        with self.lock:
            return next((x["to"] for x in self._records if t.switch_active(x) and {x["id"], x["new_id"]} & set(ids)), "")

    def press(self, row, to_label, memory=False, checked=False):
        """(ok, message): a new job for this row of tracker.collect()."""
        try:
            return True, self._press(row, to_label, memory, checked)
        except (Refused, pack.Refused) as e:
            return False, str(e)

    def _press(self, row, to_label, memory, checked):
        self._relabel()
        source, target, transcript = _find(row, to_label)
        ids = _ids_of(row, source)
        hide_ids = _hide_ids(row, source)
        cwd = pack._session_folder(transcript) or row["cwd"]
        project = os.path.basename(os.path.dirname(transcript))
        if not cwd or t.project_key(cwd).casefold() != project.casefold() or not os.path.isdir(cwd):
            raise Refused("the session's folder is not known or not there, so it could not be resumed")
        rec = {"key": uuid.uuid4().hex, "id": row["id"], "ids": ids, "hide_ids": hide_ids, "from": source["label"],
               "from_dir": source["dir"], "to": target["label"], "to_dir": target["dir"], "project": project,
               "cwd": cwd, "name": row["name"], "raw": t.transcript_facts(transcript)[0] or row["name"],
               "state": "wait", "copied_at": "", "copy": "", "new_id": "", "sha256": "", "size": 0, "before": [],
               "memory": bool(memory), "carried": [], "problems": [], "forks": [], "pressed": self.clock(),
               "after": pack.continued_by(row["id"])}
        if _in_target(rec):
            raise Refused(f"the profile {to_label} already has this session")
        if "hide" in _marks(hide_ids):
            raise Refused("you hid this session: show it first")
        if needs_check(to_label) and not checked:
            raise Refused(f"{CHECK_PRIVACY}: tick the box")
        with self.lock:
            if self.closed:
                raise Refused("the server is stopping: try again after it is back")
            if self.broken:
                raise Refused(self.broken)
            for x in self._records:
                if t.switch_active(x) and {x["id"], x["new_id"]} & set(ids):
                    if x["state"] in ("wait", "work") and x["to"] == to_label:
                        return "Already started"
                    raise Refused("this session is being moved already: stop that first")
            before = list(self._records)
            self._records = [x for x in before
                             if x["copied_at"] or x["id"] not in ids or x["from"] != source["label"]]
            if len(self._records) >= MAX_RECORDS:
                self._records = before
                raise Refused(f"{t.SWITCH_FILE} is full")
            self._records.append(rec)
            if not self._save():
                self._records = before
                raise Refused(f"cannot write {t.SWITCH_FILE}, nothing started")
        self.wake.set()
        return "Moving to " + to_label

    def stop(self, sid, from_label):
        """(ok, message): Stop while it waits, Take back once the copy is there, or Close of a note or a refusal."""
        self._relabel()
        with self.lock:
            rec = self._latest(sid, from_label)
            if not rec:
                return False, "nothing is waiting for this session"
            if rec["state"] == "work":
                return False, "it is being copied now: too late to stop"
        with self.acting:
            try:
                return self._stop(rec)
            except (Refused, pack.Refused, OSError) as e:
                return False, str(e)

    def _latest(self, sid, from_label):
        return next((x for x in reversed(self._records) if x["id"] == sid and x["from"] == from_label), None)

    def _stop(self, rec):
        state = rec["state"]
        if state == "work":
            return False, "it is being copied now: too late to stop"
        if state == "ready":
            return self._take_back(rec)
        if state in ("wait", "refused") and not rec["copied_at"]:
            with self.lock:
                self._records = [x for x in self._records if x is not rec]
                self._save()
            return True, "Stopped" if state == "wait" else "Closed"
        self._set(rec, state="back" if state == "refused" else state, problems=[])
        return True, "Closed"

    def _take_back(self, rec):
        to = rec["to"]
        if _new_id(rec, {}):
            self._watch(rec)
            return False, f"it goes on as a new session in {to} already: nothing to take back"
        made = {i: at for i, at in t.fork_events(rec).items() if i != rec["id"] and i not in rec["before"]}
        # one without a conversation yet: while it runs, or has only just started, it may still write one
        if any(self.clock() - at < FORK_GRACE or _open_in_target(rec, i) for i, at in made.items()):
            return False, f"it goes on as a new session in {to} already: nothing to take back"
        if t.typed_in_copy(rec):
            return False, f"a message was typed in {to}, so the copy is not taken back"
        if _open_in_target(rec, rec["id"]):
            return False, f"the copy is open in {to}: type /exit there first"
        if _new_in_target(rec):   # it may be the one made from the copy, before anything shows it
            return False, f"a session started since the copy runs in {to} for this folder: type /exit there first"
        notes = [x for x in rec["problems"] if x.startswith("Memory notes")]
        _put_away_copy(rec)
        # noted: should one of them be written after all, it still comes from this session (tracker.switch_origins)
        self._set(rec, state="back", copy="away", problems=[], forks=sorted(made))
        return True, " ".join(["Taken back", *notes])

    def hold(self):
        """For Restart and Stop: False while a session is being copied; else nothing new is begun from here on."""
        with self.lock:
            if self._copying():
                return False
            self.closed = True
        return True

    def release(self):
        with self.lock:
            self.closed = False

    def close(self):
        """The server ends: nothing new is begun. True while a session is being copied."""
        with self.lock:
            self.closed = True
            copying = self._copying()
        self.wake.set()
        return copying

    def _copying(self):
        return any(x["state"] == "work" and not self._live.get(x["key"], {}).get("lost") for x in self._records)

    def view(self):
        """The jobs for the page: labels only, never a folder of a profile."""
        self._relabel()
        out = []
        with self.lock:
            for n, x in enumerate(self._records):
                # a later press for the session, also after /clear, is the one the page and Stop are about
                if any(y["from"] == x["from"] and x["id"] in y["ids"] for y in self._records[n + 1:]):
                    continue
                state, until, note = x["state"], 0, self._live.get(x["key"], {})
                if state == "back" or state == "done" and not x["problems"]:
                    continue
                if state == "wait":
                    state = note.get("phase") or ("quiet" if note.get("checked") else "checking")
                    until = note.get("until", 0) if state == "quiet" else 0
                elif state == "work" and note.get("lost"):
                    state = "lost"
                elif state == "done":
                    state = "note"
                one = {"id": x["id"], "profile": x["from"], "to": x["to"], "name": x["name"], "state": state,
                       "until": until, "problems": list(x["problems"]), "at": x["copied_at"], "new_id": x["new_id"]}
                if state == "ready":
                    one["resume"] = t.resume_cmd({"id": x["id"], "cwd": x["cwd"], "host": "", "source_dir": x["to_dir"],
                                                  "with_profiles": True})
                out.append(one)
        return out

    # -------- the worker

    def run(self, stop):
        while not stop.is_set():
            try:
                self.step()
            except Exception as e:
                t.log(f"profile moves: jobs: {type(e).__name__}")
            self.wake.wait(TICK)
            self.wake.clear()

    def step(self):
        """One pass over the jobs, in the order they were pressed."""
        if self.broken:
            self.load()
            if self.broken:
                return
        with self.lock:
            if [x for x in self._records if t.settle_switch(x)]:
                self._save()
            todo = [x for x in self._records if x["state"] in ("wait", "work", "ready")
                    or x["state"] == "done" and set(CARRY) - set(x["carried"])]
        for rec in todo:
            with self.acting:
                note = self._note(rec)
                with self.lock:
                    if self.closed or rec not in self._records or self.clock() < note.get("not_before", 0):
                        continue
                try:
                    self._act(rec)
                except pack.Busy:
                    note["not_before"] = self.clock() + RETRY
                except (Refused, pack.Refused, OSError) as e:
                    if rec["state"] == "wait":
                        self._set(rec, state="refused", problems=tracker_moving._lines([e]))
                    else:   # a copy is there or may be: look again, never guess
                        self._retry(rec, note, e)
                except Exception as e:   # one job's surprise must not stop the jobs after it
                    self._retry(rec, note, e)
        self._read_for_uncarried()

    def _read_for_uncarried(self):
        """While a move's hide is not settled and WSL's marks are not known, tracker.may_leave keeps back rows that may
        come from it. Only a done job reads them on its way, so they are read for the others here: also for a move that
        was refused or closed and has its copy there still."""
        with self.acting:
            with self.lock:
                waiting = not self.closed and any(map(t.switch_uncarried, self._records))
            if waiting and not t.wsl_marks_known():
                self._read_wsl()

    def _retry(self, rec, note, e):
        t.log(f"profile moves: {rec['state']}: {type(e).__name__}")
        note["not_before"] = self.clock() + RETRY

    def _act(self, rec):
        if rec["state"] == "wait":
            self._wait(rec)
        elif rec["state"] == "work":
            self._recover(rec)
        elif rec["state"] == "ready":
            self._watch(rec)
        elif rec["state"] == "done":
            self._carry(rec)

    def _wait(self, rec):
        if self.clock() - rec["pressed"] > WAIT_LIMIT:
            raise Refused("it was not closed within an hour")
        found = _originals(rec)
        if len(found) != 1:
            raise Refused("its conversation is not there any more")
        note = self._note(rec)
        changed = os.stat(found[0]).st_mtime
        if pack._never_ran(rec["from_dir"], rec["id"], found[0])[0]:
            changed = 0   # only its files were written just now
        # open in any profile counts, as for Move out
        note["phase"], note["until"] = pack._in_use(changed, set(rec["ids"]), t.profiles()[0])
        note["checked"] = True
        if not note["phase"]:
            # as for Move out: the press was for the conversation as it was, not for what /clear left behind
            later = set(pack.continued_by(rec["id"])) - set(rec.get("after") or ())
            if any(tracker_move._SESSION.fullmatch(i) for i in later):
                raise Refused(f"the session went on with /clear after you pressed Move to {rec['to']}: press it again "
                              "for the one you want")
            self._copy(rec, found[0])

    @pack._alone
    def _copy(self, rec, transcript):
        if "hide" in _marks(rec["hide_ids"]):
            raise Refused("you hid this session: show it first")
        if _in_target(rec):
            raise Refused(f"the profile {rec['to']} already has this session")
        if not os.path.isdir(rec["to_dir"]):
            raise Refused(f"the folder of the profile {rec['to']} is not there")
        before = os.stat(transcript)
        folder = os.path.dirname(t.switch_copy(rec))
        there = [n[:-6] for n in os.listdir(folder) if n.endswith(".jsonl")] if os.path.isdir(folder) else []
        made = []
        # renamed, parked or closed while it waited: the name as it is now
        name = t.shown_name(rec["from_dir"], rec["id"], transcript, rec["cwd"])
        for i in rec["ids"]:
            name = t.switch_name(i, name)
        raw = t.transcript_facts(transcript)[0] or name
        digest = pack._sha(transcript)
        with self.lock:   # one step: a Restart asked for now is refused, or nothing is begun
            if self.closed:
                return
            # on disk before the first file: from here on what is in the target counts as ours, and hides reach it
            as_was = dict(rec)
            rec.update(state="work", copy="there", copied_at=t.stamp(), size=before.st_size, sha256=digest,
                       before=there, name=name, raw=raw)
            if not self._save():
                rec.update(as_was)
                raise Refused(f"cannot write {t.SWITCH_FILE}, so nothing was started")
        try:
            _copy_session(rec, transcript, made)
            after = os.stat(transcript)
            if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns) \
                    or pack._sha(t.switch_copy(rec)) != rec["sha256"] \
                    or any(i in rec["ids"] for i, _ in pack.running(t.profiles()[0])):
                return self._undo(rec, made, state="wait", copied_at="")
            if "hide" in _marks(rec["hide_ids"]):
                return self._undo(rec, made, state="refused", problems=["you hid this session: show it first"])
            self._ready(rec)
        except Exception as e:
            t.log(f"profile moves: copy: {type(e).__name__}")
            self._undo(rec, made, state="refused",
                       problems=tracker_moving._lines([f"it failed: {type(e).__name__}: {e}"]))

    def _undo(self, rec, made, **new):
        try:
            _remove_copy(rec, made)
        except OSError as e:
            return self._set(rec, state="refused", problems=tracker_moving._lines(
                [*new.get("problems", []), f"the half-made copy could not be removed: {e}"]))
        self._set(rec, copy="away", **new)

    def _ready(self, rec):
        problems = []
        if rec["memory"]:
            copied, kept = _copy_memory(rec)
            if copied:
                problems.append(f"Memory notes copied: {copied}. They stay in {rec['to']} also if you take it back.")
            if kept:
                problems.append(f"Memory notes kept as {rec['to']} has them: {', '.join(kept)}")
        self._set(rec, state="ready", problems=tracker_moving._lines(problems))

    @pack._alone
    def _recover(self, rec):
        """The server ended during the copy. A whole copy is kept; a half-made one goes."""
        dest = t.switch_copy(rec)
        if not os.path.lexists(dest):
            # no transcript, so the session folder, if there, is the copy's: the target had nothing of this ID
            self._undo(rec, [os.path.splitext(dest)[0]], state="refused",
                       problems=["the page server stopped during the copy"])
        elif pack._starts_with(dest, rec["size"], rec["sha256"]):
            self._ready(rec)
        else:
            self._set(rec, state="refused", problems=[f"the page server stopped during the copy, and what is in "
                                                      f"{rec['to']} is not it: it is left as it is"])
        self._note(rec)["lost"] = False

    def _watch(self, rec):
        """The copy is there: has Claude Code made a session of it, or has it gone on under the same ID?"""
        new = _new_id(rec, self._note(rec).setdefault("seen", {}))
        if new:
            if self._set(rec, state="done", new_id=new, forks=self._forks(rec, new)):
                self._carry(rec)
        elif os.path.isfile(t.switch_copy(rec)) and t.typed_in_copy(rec) and not _open_in_target(rec, rec["id"]):
            # one account for both profiles: one ID in two of them, so there is nothing to carry or put away
            forks = self._forks(rec, rec["id"])
            carried = [c for c in CARRY if c != "hide" or not forks]   # what else was made of it may need the hide
            if self._set(rec, state="done", new_id=rec["id"], carried=carried, forks=forks) and forks:
                self._carry(rec)
        else:
            copied = t.parse_time(rec["copied_at"])
            fresh = copied and self.clock() - copied.timestamp() < FRESH
            self._note(rec)["not_before"] = self.clock() + (READY_SOON if fresh else READY_LATER)

    def _carry(self, rec):
        """Each thing once, safe to repeat: saved after each, and each looks first whether it is done."""
        known = t.wsl_marks_known()   # asked before the marks are read
        if rec["copy"] == "there":   # the resume command may have been used again; not once the copy is away
            self._note_forks(rec)
        for mark, ids in (("hide", rec["hide_ids"]), ("pin", rec["ids"])):
            if mark not in rec["carried"]:
                # unreadable: nothing is settled, so hides keep counting for the new one
                if mark in _marks(ids):
                    # a hide is for every session made from the copy: a hide only in WSL's file must reach them too
                    for sid in [rec["new_id"]] + (rec.get("forks", []) if mark == "hide" else []):
                        if mark not in _marks([sid]):
                            t.append_json(t.shared_path(t.MARKS_FILE), t.mark_line(mark, "session:" + sid, True))
                if mark == "hide" and not known:   # "not hidden" would be a guess: settled in a later pass
                    self._read_wsl()
                else:
                    self._done(rec, mark)
        if "comments" not in rec["carried"] and self.comments(rec["ids"], rec["new_id"]):
            self._done(rec, "comments")
        open_there = _open_in_target(rec, rec["id"], rec["new_id"])
        if "name" not in rec["carried"] and not open_there:
            self._rename(rec)
            self._done(rec, "name")
        if "away" not in rec["carried"]:
            if os.path.isfile(t.switch_copy(rec)) and t.typed_in_copy(rec):
                self._set(rec, problems=tracker_moving._lines(rec["problems"] + [
                    f"The copy under the old ID holds messages typed there, so it was left in {rec['to']}"]))
                self._done(rec, "away")
            elif not open_there:
                _put_away_copy(rec)
                # the last look: with the copy gone, no other session can be made from it
                self._note_forks(rec, copy="away")
                self._done(rec, "away")
        if open_there and set(CARRY) - set(rec["carried"]) <= {"name", "away"}:
            self._note(rec)["not_before"] = self.clock() + OPEN_LOOK
        elif "hide" not in rec["carried"]:
            self._note(rec)["not_before"] = self.clock() + RETRY

    def _read_wsl(self):
        """Read WSL's marks in a thread of its own, so that a WSL that hangs holds up nothing; one read at a time."""
        if self.reader and self.reader.is_alive() or self.clock() < self._next_read:
            return
        self._next_read = self.clock() + WSL_RETRY
        self.reader = threading.Thread(target=_read_marks, daemon=True)
        self.reader.start()

    def _done(self, rec, what):
        self._set(rec, carried=rec["carried"] + [what])

    @staticmethod
    def _rename(rec):
        """For Claude Code's own resume list: the old name again, unless a name was given meanwhile."""
        path = os.path.join(os.path.dirname(t.switch_copy(rec)), rec["new_id"] + ".jsonl")
        if rec["name"] and t.switch_name(rec["new_id"], t.transcript_facts(path)[0], [rec]) \
                != t.transcript_facts(path)[0]:
            t.append_json(path, {"type": "custom-title", "customTitle": rec["name"], "sessionId": rec["new_id"]})
            t.append_json(path, {"type": "agent-name", "agentName": rec["name"], "sessionId": rec["new_id"]})
