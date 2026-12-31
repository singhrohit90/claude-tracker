"""How the page server gives the sessions page its list (GET /api/sessions) without keeping it blank.

Lists: the last finished list is kept in memory and given at once, marked "older", when a new one is not ready in time;
requests that come together share one build. A list from before something the page did is never given. Wsl: reading WSL
can block while WSL starts, so the Windows rows do not wait for it. SlowNote: one log line for a slow build.

A WSL read is shared only by requests that the page has done nothing between, and one runs at a time.

Only the page: a send to a hub, /all and the MCP tools build their own.
"""
import threading
import time

import tracker as t

WAIT = 1.5       # seconds before the last list is given instead
WSL_WAIT = 3     # seconds before the rows are given without a new read of WSL
SLOW = 5         # a build that takes longer is noted in the log
EVERY = 60       # at most one such note in this many seconds
_local = threading.local()   # .gen: of the list being built in this thread
STEPS = (("transcripts", "transcripts"), ("wsl", "WSL"), ("folders/Git", "folders/Git"), ("comments", "comments"))


class _Run:
    """One build, in a thread of its own. gen: what the page had done when it began."""

    def __init__(self, gen, seq, work, name):
        self.gen, self.seq, self.data, self.error = gen, seq, None, None
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._go, args=(work,), name=name, daemon=True)

    def _go(self, work):
        try:
            self.data = work(self)
        except Exception as e:
            self.error = e
        finally:
            self.done.set()


class Lists:
    def __init__(self, wait=WAIT):
        self.wait, self.lock = wait, threading.Lock()
        self._kept, self._running, self._seq = {}, {}, 0
        self._failed, self._logged = {}, {}   # key -> the run whose build failed last, and the error type logged

    def get(self, key, gen, build, have=""):
        """The list for key. build() makes a new one (a dict with "generated"). gen: changes with everything the page
        does, so that no list from before it is given. have: "generated" of the older list the page shows: the list
        that was built since is given without a new build. While the newest finished build of key has failed, no older list
        is given: the request waits for a build and raises its error."""
        def work(run):
            _local.gen = run.gen
            try:
                data = build()
            except Exception as e:
                what = type(e).__name__   # the type only: a message may hold a path
                with self.lock:
                    kept = self._kept.get(key)
                    if kept is None or kept.seq < run.seq:
                        self._failed[key] = max(run.seq, self._failed.get(key, 0))
                    said, self._logged[key] = self._logged.get(key), what
                if said != what:
                    t.log(f"web: the list could not be built: {what}")
                raise
            finally:
                with self.lock:
                    if self._running.get(key) is run:
                        del self._running[key]
            with self.lock:
                kept = self._kept.get(key)
                if kept is None or kept.seq < run.seq:
                    run.data = data
                    self._kept[key] = run
                if self._failed.get(key, 0) < run.seq:
                    self._failed.pop(key, None)
                    self._logged.pop(key, None)
            return data
        with self.lock:
            kept, run = self._kept.get(key), self._running.get(key)
            usable = kept if kept is not None and kept.gen == gen and key not in self._failed else None
            if have and usable and run is None and usable.data.get("generated") != have:
                return dict(usable.data)
            if run is None or run.gen != gen:
                self._seq += 1
                run = self._running[key] = _Run(gen, self._seq, work, "tracker-list")
                run.thread.start()
        if run.done.wait(self.wait if usable else None):
            if run.error:
                raise run.error
            return dict(run.data)
        return dict(usable.data, older=usable.data.get("generated"))


class Wsl:
    """build(wsl) makes a snapshot. When a read with WSL has been in one WSL step (tracker.timed "wsl") for wait
    seconds, it is left to finish on its own, and the snapshot is the one without WSL plus the WSL rows of the last
    read, marked "wsl_slow". A read that is slow elsewhere is waited for."""

    def __init__(self, wait=WSL_WAIT):
        self.wait, self.lock = wait, threading.Lock()
        self._running, self._rows = {}, {}

    def get(self, key, build, gen=None):
        """gen: as in Lists.get, by default that of the list being built in this thread. A read that began under another gen is not given, and none runs beside it."""
        gen = getattr(_local, "gen", 0) if gen is None else gen

        def work(run):
            data = build(True)
            rows = {g: [r for r in items if r.get("host") == "wsl"] for g, items in data["groups"].items()}
            with self.lock:
                self._rows[key] = rows
            return data
        while True:
            with self.lock:
                run = self._running.get(key)
                if run is None or run.done.is_set():
                    run = self._running[key] = _Run(gen, 0, work, "tracker-wsl-list")
                    run.thread.start()
            while not run.done.wait(min(0.1, self.wait / 5)):
                if t.wsl_seconds(run.thread.ident) >= self.wait:
                    return self._without(key, build)
            if run.gen == gen:
                break
        with self.lock:
            if self._running.get(key) is run:
                del self._running[key]   # its answer is given once: the next request reads again
        if run.error:
            raise run.error
        return run.data

    def _without(self, key, build):
        data = build(False)
        with self.lock:
            kept = self._rows.get(key) or {}
        for group, items in data["groups"].items():
            if kept.get(group):
                items.extend(dict(r) for r in kept[group])
                field = {"running": "start", "parked": "marked", "done": "marked"}.get(group, "end")
                items.sort(key=lambda i: i.get(field) or i.get("start") or "", reverse=True)
        data["wsl_slow"] = True
        return data


class SlowNote:
    """One log line with the seconds of each step (no names, no paths) for a build that took long."""

    def __init__(self, clock=time.monotonic, log=None):
        self.clock, self.log, self.last = clock, log or t.log, None
        self.lock = threading.Lock()

    def __call__(self, took, steps):
        if took <= SLOW:
            return
        with self.lock:
            if self.last is not None and self.clock() - self.last < EVERY:
                return
            self.last = self.clock()
        parts = [f"{label} {steps.get(key, 0):.1f}" for key, label in STEPS]
        parts.append(f"rest {max(0, took - sum(steps.get(k, 0) for k, _ in STEPS)):.1f}")
        self.log(f"web: the list took {took:.0f} s: " + ", ".join(parts))
