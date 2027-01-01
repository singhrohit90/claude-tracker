"""A WSL that stops answering never holds up the Windows rows of the sessions page, wherever in a build it stops, and
holds no lock the push thread or a POST needs. Run: python -m unittest discover -s tests -p "test_wsl_hang.py"

The real code (web.page_list with a real Server, take_comments, collect, the marks) over temp folders, one as the WSL
root. The fake WSL counts every file access below that root and every start of wsl.exe; access number k hangs, for
every k a full build makes, in a new server's build and in a later one. While it hangs, the Windows rows must come,
nothing else may touch WSL, and a send, a comment and a pin must work."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import builtins
import contextlib
import datetime as dt
import glob
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import tracker  # noqa: E402
import tracker_history  # noqa: E402
import tracker_pagelist as pagelist  # noqa: E402
import tracker_switch  # noqa: E402
import tracker_web as web  # noqa: E402

WAIT = 0.15     # the patched WSL_WAIT
GIVE_UP = float(os.environ.get("TRACKER_TEST_GIVE_UP") or 15)    # seconds after which something counts as held up; a real hold-up never ends


def at(n):
    return (dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(minutes=n)).isoformat()


def uid(n):
    return f"{n:08x}-0000-4000-8000-000000000000"


class FakeWsl:
    def __init__(self, root):
        self.root = os.path.normcase(os.path.abspath(root))
        self.count, self.hang_at, self.seen = 0, 0, []
        self.release, self.hanging = threading.Event(), threading.Event()
        self.lock, self.local = threading.Lock(), threading.local()

    def access(self, what, path):
        with self.lock:
            self.count += 1
            n = self.count
            self.seen.append(f"{what} {path}")
        if n == self.hang_at:
            self.hanging.set()
            self.release.wait(60)

    def reset(self, hang_at=0):
        self.count, self.seen, self.hang_at = 0, [], hang_at

    def inside(self, path):
        if isinstance(path, int) or not isinstance(path, (str, bytes, os.PathLike)):
            return False
        return os.path.normcase(os.path.abspath(os.fsdecode(path))).startswith(self.root)

    def wrap(self, what, real, default=None):
        def call(path=default, *args, **kw):
            if getattr(self.local, "busy", False) or not self.inside(path):   # glob and walk list by themselves
                return real(path, *args, **kw)
            self.access(what, os.fsdecode(path)[len(self.root):])
            self.local.busy = True
            try:
                return real(path, *args, **kw)
            finally:
                self.local.busy = False
        return call

    def popen(self, real):
        fake = self

        class Popen(real):   # subprocess.run, call and check_output all start through this
            def __init__(self, argv, *args, **kw):
                name = os.path.basename(str(argv[0] if isinstance(argv, (list, tuple)) else argv)).lower()
                if name in ("wsl", "wsl.exe"):
                    fake.access("start", "wsl.exe")
                    raise FileNotFoundError("no program is started by this test")
                if name in ("git", "git.exe"):
                    raise FileNotFoundError("no program is started by this test")
                super().__init__(argv, *args, **kw)
        return Popen

    def patches(self):
        opened = self.wrap("open", builtins.open)
        wanted = [(os, "listdir", "."), (os, "scandir", "."), (os, "stat", None), (os, "walk", None),
                  (glob, "glob", None), (os.path, "exists", None), (os.path, "isdir", None),
                  (os.path, "isfile", None)]
        out = [unittest.mock.patch.object(m, n, self.wrap(n, getattr(m, n), d)) for m, n, d in wanted]
        out += [unittest.mock.patch.object(builtins, "open", opened), unittest.mock.patch.object(io, "open", opened),
                unittest.mock.patch.object(subprocess, "Popen", self.popen(subprocess.Popen))]
        return out


class Hang(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "win", ".claude")
        self.root = os.path.join(self.tmp, "wslroot")
        self.wsl = os.path.join(self.root, "home", "u", ".claude")
        self.proj = os.path.join(self.tmp, "proj")
        work = os.path.join(self.root, "work")
        for d in (self.home, self.wsl, self.proj, os.path.join(work, ".git")):
            os.makedirs(d)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home, "HOME": self.tmp,
                                                    "USERPROFILE": self.tmp})
        env.start()
        self.addCleanup(env.stop)
        self.write(os.path.join(self.home, "tracker-wsl.json"), {"distro": "d", "user": "u", "root": self.root})
        tracker.ensure_machine()
        # Windows: a parked session with a transcript, one whose transcript is searched for in every folder
        self.session(self.home, 1, self.proj, transcript=True)
        self.session(self.home, 2, self.proj)
        # WSL: a parked one with transcript, cost, HANDOFF, comment and repo; one without a transcript; a running one
        # that waits with a question; one whose transcript is only found by search; an old row's conversation
        self.session(self.wsl, 3, "/work", transcript=True)
        self.session(self.wsl, 4, "/work")
        self.session(self.wsl, 5, "/work", end=False, transcript=True)
        self.text(os.path.join(self.wsl, "projects", "p", uid(5) + ".jsonl"), json.dumps(
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "Shall I go on?"}]}}) + "\n")
        self.session(self.wsl, 6, "/work")
        self.text(os.path.join(self.wsl, "projects", "q", uid(6) + ".jsonl"), "{}\n")
        self.write(os.path.join(self.home, "tracker-legacy.json"),
                   [{"name": "old one", "cwd": self.proj, "session_id": uid(9)},
                    {"name": "old linux one", "cwd": self.proj, "session_id": uid(8)}])
        self.text(os.path.join(self.wsl, "projects", "p", uid(8) + ".jsonl"), "{}\n")
        self.write(os.path.join(self.wsl, "session-cost", uid(3) + ".json"), {"cost_usd": 1.5})
        self.text(os.path.join(work, "HANDOFF.md"), f"Owner: {uid(3)}\n\n## Next steps\n1. go\n")
        self.text(os.path.join(self.wsl, tracker.MARKS_FILE),
                  json.dumps({"at": at(50), "id": "c1", "key": "session:" + uid(3), "comment": "from wsl"}) + "\n")
        self.write(os.path.join(self.wsl, "sessions", "7.json"),
                   {"sessionId": uid(5), "pid": 7, "startedAt": 1767225900000, "cwd": "/work", "status": "idle",
                    "procStart": "99", "kind": "interactive"})
        self.text(os.path.join(self.root, "proc", "7", "stat"),
                  "7 (claude) " + " ".join(["S"] + ["0"] * 18 + ["99"]) + "\n")
        for p in (unittest.mock.patch.object(web, "MOVES", tracker_history.History()),
                  unittest.mock.patch.object(web, "diff_command", lambda: "git pushdiff")):
            p.start()
            self.addCleanup(p.stop)
        self.server = web.Server(("127.0.0.1", 0), web.Handler)
        self.addCleanup(self.server.server_close)

    def text(self, file, text):
        os.makedirs(os.path.dirname(file), exist_ok=True)
        with open(file, "a", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def write(self, file, value):
        self.text(file, json.dumps(value))

    def session(self, folder, n, cwd, transcript=False, end=True):
        sid, base = uid(n), {"session_id": uid(n), "cwd": cwd}
        lines = [dict(base, at=at(n), event="start", source="startup", pid=n)]
        if transcript:
            known = os.path.join(folder, "projects", "p", sid + ".jsonl")
            self.text(known, json.dumps({"type": "custom-title", "customTitle": f"title {n}"}) + "\n")
            lines[0]["transcript"] = "/home/u/.claude/projects/p/" + sid + ".jsonl" if folder == self.wsl else known
        if end:
            lines.append(dict(base, at=at(n + 10), event="end", reason="prompt_input_exit", pid=n))
        self.text(os.path.join(folder, "session-events.jsonl"), "".join(json.dumps(x) + "\n" for x in lines))
        self.text(os.path.join(folder, "session-intent.jsonl"),
                  json.dumps(dict(base, at=at(n + 9), intent="park", name=f"name {n}")) + "\n")

    def cold(self):
        """As in a new server: everything is looked up again."""
        for cache in (tracker._found, tracker._artifacts, web._repos_cache, web._diff_cache, tracker._last_good_by,
                      tracker._ask_files, tracker._ask_text):
            cache.clear()
        tracker._wsl_marks[:], tracker._wsl_bad[:], tracker._wsl_seen[:] = [], [], []

    def build(self, wsl):
        """page_list in a thread: the list, or None when it did not come."""
        got = []
        thread = threading.Thread(target=lambda: got.append(web.page_list(self.server, False, True)), daemon=True)
        thread.start()
        thread.join(GIVE_UP)
        return thread, got[0] if got else None

    def ids(self, snap):
        return {r["id"] for rows in snap["groups"].values() for r in rows}

    @contextlib.contextmanager
    def fake(self):
        fake = FakeWsl(self.root)
        patches = fake.patches()
        for p in patches:
            p.start()
        try:
            yield fake
        finally:
            fake.release.set()
            for thread in threading.enumerate():
                if thread.name == "tracker-wsl-list" or thread.name == "hung":
                    thread.join(20)
            for p in reversed(patches):
                p.stop()

    def within(self, work):
        """work() in a thread of its own; (finished in time, its result)."""
        got = []
        thread = threading.Thread(target=lambda: got.append(work()), name="other", daemon=True)
        thread.start()
        thread.join(GIVE_UP)
        return bool(got), got[0] if got else None

    def others(self):
        """What a send and the page's POSTs do, none of which reads WSL here."""
        with unittest.mock.patch.object(web, "start_moves", lambda: True):   # Move out and Take back
            row, ids = web.Handler._move_row(None, {"id": uid(1)})
            refused = web.Handler._move_row(None, {"id": uid(3)})[1]   # a WSL session
        self.assertEqual((row["id"], ids[0], refused[0]), (uid(1), uid(1), 400))
        self.assertIn("only a Windows session", refused[1]["message"])
        web.take_comments(wsl=False)
        web._push_snap({}, keep=False, wsl=False)
        said = web.comment({"kind": "session", "id": uid(1), "text": "hello", "wsl": False})
        pinned = web.set_marks({"set": [{"key": "session:" + uid(2), "mark": "pin", "on": True}]})
        return said[0], pinned[0]

    def every_access(self, warm):
        windows, linux = {uid(1), uid(2)}, {uid(n) for n in (3, 4, 5, 6)}
        k, total, hung, failures = 1, None, 0, []

        def prepare(fake):
            self.cold()
            self.server.wsl_lists = pagelist.Wsl(wait=30)
            _, good = self.build(True)
            self.assertEqual((self.ids(good), "wsl_slow" in good), (windows | linux, False))
            if not warm:
                self.cold()
            self.server.wsl_lists.wait = WAIT
        while total is None or k <= total:
            with self.fake() as fake:
                if total is None:
                    prepare(fake)
                    fake.reset()
                    self.build(True)
                    total = fake.count
                    fake.reset()
                prepare(fake)
                fake.reset(k)
                _, got = self.build(True)
                if not fake.hanging.is_set():
                    failures.append(f"{k}: never reached, {fake.count} accesses")
                else:
                    hung += 1
                    where = fake.seen[k - 1]
                    if got is None:
                        failures.append(f"{k}: held up at {where}")
                    elif not (got.get("wsl_slow") and windows | linux <= self.ids(got)):
                        failures.append(f"{k}: wsl_slow {got.get('wsl_slow')}, {len(self.ids(got))} rows at {where}")
                    done, said = self.within(self.others)
                    if not done:
                        failures.append(f"{k}: a send, comment or pin is held up at {where}")
                    elif said != (True, True):
                        failures.append(f"{k}: comment, pin {said} at {where}")
                    if fake.count > k:
                        failures.append(f"{k}: WSL touched again beside {where}: {fake.seen[k]}")
            k += 1
        if os.environ.get("TRACKER_TEST_SHOW"):
            print(f"\n{'warm' if warm else 'cold'}: {total} accesses, {hung} hung")
        self.assertGreater(total, 5, "the fake WSL saw too little to mean anything")
        self.assertEqual(failures, [], f"of {total} accesses")

    def test_the_windows_rows_come_wherever_wsl_stops_answering_a_new_server(self):
        self.every_access(warm=False)

    def test_the_windows_rows_come_wherever_wsl_stops_answering_a_later_build(self):
        self.every_access(warm=True)

    def test_a_move_between_profiles_never_waits_for_wsl(self):
        """Its routes and its job use the lines read last. Only "not hidden" is not settled from none: a thread of its
        own reads them, and until it has, the new session does not leave."""
        work = os.path.join(self.tmp, "win", "work")
        os.makedirs(work)
        file = tracker.machine_path()
        with open(file, encoding="utf-8") as f:
            info = json.load(f)
        info["profiles"] = [{"dir": self.home, "label": "per"}, {"dir": work, "label": "work"}]
        info["session_move"] = {"personal": ["per"]}
        with open(file, "w", encoding="utf-8") as f:
            json.dump(info, f)
        proj = os.path.join(self.home, "projects", tracker.project_key(self.proj))
        self.text(os.path.join(proj, uid(20) + ".jsonl"), json.dumps(
            {"type": "user", "cwd": self.proj, "message": {"content": "hello"}}) + "\n")
        self.session(self.home, 20, self.proj)
        os.utime(os.path.join(proj, uid(20) + ".jsonl"), (1767225600, 1767225600))
        now = [tracker_switch.time.time()]
        switches = tracker_switch.Switches(web.copy_comments, clock=lambda: now[0])
        handler = object.__new__(web.Handler)
        body = {"id": uid(20), "profile": "per", "to": "work"}

        def post(route, **more):
            return route(json.dumps(dict(body, **more)).encode())

        def work_done():
            got = [post(handler._switch_look)[0], post(handler._switch_press, checked=True)[0]]
            switches.step()
            got.append(tracker.read_switches()[0][-1]["state"])
            del body["to"]
            got.append(post(handler._switch_stop)[0])
            body["to"] = "work"
            got.append(post(handler._switch_press, checked=True)[0])
            switches.step()
            # Claude Code makes its new session of the copy: the job carries the marks and comments to it
            self.text(os.path.join(work, "projects", tracker.project_key(self.proj), uid(21) + ".jsonl"),
                      json.dumps({"forkedFrom": {"sessionId": uid(20)}}) + "\n")
            switches.step()
            got.append(tracker.read_switches()[0][-1]["carried"])
            return got
        with unittest.mock.patch.object(web, "SWITCHING", switches), \
                unittest.mock.patch.object(web, "start_switches", lambda: True), self.fake() as fake:
            self.cold()
            fake.reset(1)
            done, got = self.within(work_done)
            self.assertTrue(done)
            self.assertTrue(fake.hanging.wait(GIVE_UP))
            rest = [x for x in tracker_switch.CARRY if x != "hide"]
            self.assertEqual(got, [200, 200, "ready", 200, 200, rest])
            new = {"id": uid(21), "profile": "work", "source_dir": work, "host": "", "cwd": self.proj}
            done, left = self.within(lambda: tracker.may_leave({"x": [new]}, wsl=False)[0]["x"])
            self.assertEqual((done, left), (True, []))
            self.assertEqual(self.within(self.others), (True, (True, True)))
            self.assertEqual(len(fake.seen), 1, fake.seen)   # the one read, in its own thread
            fake.release.set()
            switches.reader.join(GIVE_UP)
            now[0] += tracker_switch.RETRY
            switches.step()
            self.assertIn("hide", tracker.read_switches()[0][-1]["carried"])
            self.assertEqual(tracker.may_leave({"x": [new]}, wsl=False)[0]["x"], [new])

    def test_a_status_poll_that_hangs_in_wsl_does_not_hold_up_one_without(self):
        with self.fake() as fake:
            self.cold()
            web.t.live_status(wsl=True)
            total = fake.count
        self.assertGreater(total, 2)
        for k in range(1, total + 1):
            with self.fake() as fake:
                self.cold()
                fake.reset(k)
                threading.Thread(target=lambda: tracker.live_status(wsl=True), name="hung", daemon=True).start()
                self.assertTrue(fake.hanging.wait(GIVE_UP), f"{k}: never reached")
                done, _ = self.within(lambda: tracker.live_status(wsl=False))
                self.assertTrue(done, f"{k}: held up beside {fake.seen[k - 1]}")

    def test_a_wsl_comment_is_taken_once_also_when_deleted_between_two_reads(self):
        self.cold()
        real, first = tracker.read_marks, []

        def read_marks(*args, **kw):
            lines = real(*args, **kw)
            if not first:   # between this read and the lock: another taker takes it, and you delete it
                first.append(1)

                def other():
                    web.take_comments()
                    return web.comment({"kind": "session", "id": uid(3), "delete": "c1"})[0]
                self.assertEqual(self.within(other), (True, True), "a lock is held while the marks are read")
            return lines
        with unittest.mock.patch.object(tracker, "read_marks", read_marks):
            web.take_comments()
        self.assertEqual(web.read_comments().get(uid(3), []), [])


if __name__ == "__main__":
    unittest.main()
