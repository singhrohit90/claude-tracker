"""The sessions page's Move out and Take back: jobs that the page server does by itself.

A Move out job waits until the session is closed and its transcript quiet, then calls tracker_pack.move_out, the same
function as the command; a Take back job calls tracker_pack.cancel. One thread does them one after the other. The page
only asks for a job and shows it.

The jobs are kept in session-moving.json, so they go on after a restart or a crash. A job that was at work when the
server ended is never done again by itself: the records in the synced folder say whether it finished.
"""
import contextlib
import json
import math
import threading
import time

import tracker as t
import tracker_history
import tracker_move

FILE = "session-moving.json"
WAIT_LIMIT = 3600   # an older press must not move a session the owner has gone on using
TICK = 1            # seconds between two looks at the waiting jobs
RETRY = 5           # seconds before another try after a refusal that can pass
MAX_FILE = 4 * 1024 ** 2
MAX_JOBS = 200


def _text(value, limit):
    return isinstance(value, str) and len(value) <= limit and value.isprintable()


def _ids(value):
    return isinstance(value, list) and len(value) <= 200 \
        and all(isinstance(i, str) and tracker_move._SESSION.fullmatch(i) for i in value)


def _usable(v):
    """True when v, an entry of the file, can be used."""
    if not (isinstance(v, dict) and isinstance(v.get("id"), str) and tracker_move._SESSION.fullmatch(v["id"])):
        return False
    to, pressed, problems = v.get("to"), v.get("pressed"), v.get("problems")
    return (v.get("kind") in ("move", "back") and v.get("state") in ("wait", "work", "refused", "note")
            and (t.valid_machine_id(to) if v["kind"] == "move" else to == "")
            and _text(v.get("to_label"), 100) and _ids(v.get("ids")) and _ids(v.get("after"))
            and type(pressed) in (int, float) and math.isfinite(pressed)
            and isinstance(v.get("checked"), bool) and isinstance(v.get("take_back"), bool)
            and isinstance(problems, list) and len(problems) <= 50
            and all(isinstance(p, str) and len(p) <= 5000 for p in problems))


class Jobs:
    """The jobs by session ID. state: wait, work (packing, or taking back), refused, note (done, with something to
    say). Only the worker thread calls step()."""
    KEPT = ("id", "kind", "to", "to_label", "ids", "after", "pressed", "state", "checked", "take_back", "problems")

    def __init__(self, history=None, clock=time.time):
        self.history, self.clock = history, clock
        self.lock = threading.Lock()   # guards the jobs, their states, closed and the file
        self.wake = threading.Event()
        self.closed = False            # the server is stopping: nothing new is begun
        self._jobs = {}

    # -------- the file

    def load(self):
        try:
            with open(t.shared_path(FILE), "rb") as f:
                found = json.loads(f.read(MAX_FILE))["jobs"]
            if not isinstance(found, list):
                raise ValueError
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as e:
            t.log(f"session moves: {FILE} not read: {type(e).__name__}")
            return
        with self.lock:
            for v in found[:MAX_JOBS]:
                if _usable(v):
                    job = {k: v[k] for k in self.KEPT}
                    job["pressed"] = min(job["pressed"], self.clock())   # a clock set back must not lengthen the hour
                    if job["state"] == "work":
                        job["lost"] = True   # the server ended during it
                    self._jobs[job["id"]] = job

    def _save(self):
        """Write the jobs; False when that failed. The lock is held."""
        data = {"jobs": [{k: j[k] for k in self.KEPT} for j in self._jobs.values()]}
        path = t.shared_path(FILE)
        try:
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(data, f)
            t._replace_retry(path + ".tmp", path)
        except OSError as e:
            t.log(f"session moves: cannot write {FILE}: {type(e).__name__}")
            return False
        return True

    # -------- what the page asks

    def press(self, kind, ids, to="", to_label=""):
        """(ok, message): a new job for the row whose ID is ids[0] and whose earlier IDs follow."""
        sid = ids[0]
        with self.lock:
            if self.closed:
                return False, "the server is stopping: try again after it is back"
            old = [j for j in self._jobs.values() if j["id"] in ids]
            busy = next((j for j in old if j["state"] in ("wait", "work")), None)
            if busy:
                if busy["kind"] == kind and busy["to"] == to:
                    return True, "Already started"
                return False, "another move of this session is waiting: stop it first"
            if len(self._jobs) - len(old) >= MAX_JOBS:
                return False, "too many moves at once"
            before = dict(self._jobs)
            for j in old:
                del self._jobs[j["id"]]
            self._jobs[sid] = {"id": sid, "kind": kind, "to": to, "to_label": to_label, "ids": list(ids), "after": [],
                               "pressed": self.clock(), "state": "wait", "checked": False, "take_back": False,
                               "problems": []}
            if not self._save():
                self._jobs = before
                return False, "cannot write " + FILE + ", nothing started"
        self.wake.set()
        return True, "Moving out to " + to_label if kind == "move" else "Taking back"

    def stop(self, sid):
        """(ok, message): Stop, or Close of a refusal."""
        with self.lock:
            job = self._jobs.get(sid)
            if not job:
                return False, "nothing is waiting for this session"
            if job["state"] == "work":   # also one cut off by a restart: its Take back must not be forgotten
                return False, "it is being moved now: too late to stop"
            del self._jobs[sid]
            self._save()
        return True, "Stopped" if job["state"] == "wait" else "Closed"

    def _packing(self):
        return any(j["state"] == "work" and not j.get("lost") for j in self._jobs.values())

    def hold(self):
        """For Restart and Stop: False while a session is being packed; else nothing new is begun from here on. Under
        one lock with the start of a pack, so none can start a moment later."""
        with self.lock:
            if self._packing():
                return False
            self.closed = True
        return True

    def release(self):
        with self.lock:
            self.closed = False

    def close(self):
        """The server ends, whatever is going on: nothing new is begun. True while a session is being packed."""
        with self.lock:
            self.closed = True
            packing = self._packing()
        self.wake.set()
        return packing

    def view(self):
        """The jobs for the page."""
        out = []
        with self.lock:
            for j in self._jobs.values():
                state, until = j["state"], 0
                if state == "wait":
                    state = "checking" if not j["checked"] else j.get("phase", "")
                    until = j.get("until", 0) if state == "quiet" else 0
                    state = state or ("checking" if j["kind"] == "back" else "quiet")
                elif state == "work":
                    state = "lost" if j.get("lost") else "work"
                out.append({"id": j["id"], "kind": j["kind"], "to": j["to_label"], "to_id": j["to"], "state": state,
                            "until": until, "problems": list(j["problems"]), "take_back": j["take_back"]})
        return out

    # -------- the worker

    def run(self, stop):
        while not stop.is_set():
            try:
                self.step()
            except Exception as e:
                t.log(f"session moves: jobs: {type(e).__name__}")
            self.wake.wait(TICK)
            self.wake.clear()

    def step(self):
        """One pass over the jobs, in the order they were pressed."""
        with self.lock:
            todo = sorted((j for j in self._jobs.values() if j["state"] in ("wait", "work")),
                          key=lambda j: j["pressed"])
        for job in todo:
            with self.lock:
                if self.closed or self._jobs.get(job["id"]) is not job:
                    continue
            try:
                if job.get("lost"):
                    self._recover(job)
                elif job["kind"] == "back":
                    self._take_back(job)
                else:
                    self._move(job)
            except Exception as e:
                import tracker_pack   # here, not at the top, as in tracker_web
                if isinstance(e, tracker_pack.Busy) or job.get("lost"):
                    job["not_before"] = self.clock() + RETRY   # lost: look again once the records can be read
                elif isinstance(e, tracker_pack.Refused):
                    self._refuse(job, e.problems)
                else:
                    t.log(f"session moves: {job['kind']}: {e!r}")
                    self._refuse(job, [f"it failed: {type(e).__name__}: {e}"])

    def _refuse(self, job, problems):
        import tracker_pack
        stranded = False
        with contextlib.suppress(Exception):   # put away but not offered: only cancel() brings it back
            sources = t.profiles()[0]
            stranded = bool(tracker_pack.put_away_copies(job["id"], sources)) \
                and not tracker_pack.copies(job["id"], sources)
        lines = ["".join(c if c.isprintable() or c == "\n" else " " for c in str(p))[:5000] for p in problems[:50]]
        self._set(job, state="refused", problems=lines, take_back=stranded, lost=False)

    def _set(self, job, **new):
        with self.lock:
            if self._jobs.get(job["id"]) is job:
                job.update(new)
                self._save()

    def _end(self, job, notes=()):
        """A job that is done: the history is read first, so the row is under Moved out when the job goes."""
        with contextlib.suppress(Exception):
            folder = tracker_history.configured()
            if folder and self.history:
                self.history.add(tracker_move.FolderStateStore(folder).table())
        with self.lock:
            if self._jobs.get(job["id"]) is job:
                if notes:
                    job.update(state="note", problems=list(notes), lost=False)
                else:
                    del self._jobs[job["id"]]
                self._save()

    def _begin(self, job):
        """Mark the job as at work, on disk first: a server that ends from here on never does it again."""
        with self.lock:
            if self.closed or self._jobs.get(job["id"]) is not job:
                return False
            job["state"] = "work"
            if self._save():
                return True
            job.update(state="refused", problems=[f"cannot write {FILE}, so nothing was started"])
        return False

    def _move(self, job):
        import tracker_pack
        if self.clock() - job["pressed"] > WAIT_LIMIT:
            return self._refuse(job, ["it was not closed within an hour"])
        if self.clock() < job.get("not_before", 0):
            return
        if not job["checked"]:   # at once, so that nobody waits two minutes to hear a reason
            every = tracker_pack.check(job["id"])
            self._set(job, ids=list(dict.fromkeys(job["ids"] + every)), checked=True,
                      after=[i for i in tracker_pack.continued_by(job["id"]) if tracker_move._SESSION.fullmatch(i)])
        job["phase"], job["until"] = tracker_pack.in_use(job["id"], job["ids"])
        if job["phase"]:
            return
        later = set(tracker_pack.continued_by(job["id"])) - set(job["after"])
        if any(tracker_move._SESSION.fullmatch(i) for i in later):
            return self._refuse(job, ["the session went on with /clear after you pressed Move out: press Move out "
                                      "again for the one you want"])
        if not self._begin(job):
            return
        try:
            lines = tracker_pack.move_out(job["id"], to=job["to"], to_label=job["to_label"])
        except (tracker_pack.Used, tracker_pack.Busy):   # used or opened again, or the command is at work: wait on
            job["phase"], job["until"] = tracker_pack.in_use(job["id"], job["ids"])
            job["not_before"] = self.clock() + RETRY
            return self._set(job, state="wait")
        # what the command prints that matters after the fact
        self._end(job, [x for x in lines
                        if x == tracker_pack.UNREAD_WSL or x.startswith("The pack could not be deleted")])

    def _take_back(self, job):
        import tracker_pack
        if self.clock() < job.get("not_before", 0):
            return
        store = tracker_pack.stores(tracker_pack.settings())[0]
        sid = next((i for i in job["ids"] if store.holder([i])["state"] != "none"), job["id"])
        if not self._begin(job):
            return
        try:
            lines = tracker_pack.cancel(sid)
        except tracker_pack.Busy:
            job["not_before"] = self.clock() + RETRY
            return self._set(job, state="wait")
        self._end(job, [x for x in lines if x.startswith("The pack could not be deleted")])

    def _recover(self, job):
        """The server ended while this job was at work. Raises while the records cannot be read."""
        import tracker_pack
        if self.clock() < job.get("not_before", 0):
            return
        s = tracker_pack.settings()
        h = tracker_pack.stores(s)[0].holder(job["ids"])
        here = tracker_pack.copies(job["id"], t.profiles()[0])
        if h["state"] == "unknown":   # the folder is still syncing
            job["not_before"] = self.clock() + RETRY
            return
        r = h["record"]
        if job["kind"] == "move":
            done = not here and h["state"] in ("offered", "held") and r["from"] == s["id"] and r["to"] == job["to"]
        else:
            done = bool(here) and h["state"] != "offered"
        if done:
            return self._end(job)
        self._refuse(job, ["the page server stopped during the " + ("move" if job["kind"] == "move" else "take back")])
