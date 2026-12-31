"""The sessions page while its list is slow: it says so, the server gives the last list at once, and a slow build
(or a WSL that is starting) is noted. Run: python -m unittest discover -s tests -p "test_page_wait.py"

No test waits for long: the builds are held by events and the clocks are injected."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import contextlib
import json
import os
import sys
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import tracker as t  # noqa: E402
import tracker_pagelist as pagelist  # noqa: E402
import tracker_web as web  # noqa: E402
from test_page_settings import NODE, run_page  # noqa: E402


class Builds:
    """A build that the test lets finish: each call returns {"generated": n} once allowed."""

    def __init__(self):
        self.n, self.go, self.started = 0, threading.Semaphore(0), threading.Semaphore(0)

    def __call__(self):
        self.n += 1
        n = self.n
        self.started.release()
        if not self.go.acquire(timeout=10):
            raise AssertionError("never let finish")
        return {"generated": str(n)}


class Lists(unittest.TestCase):
    def setUp(self):
        self.build, self.lists = Builds(), pagelist.Lists(wait=0.05)

    def get(self, gen=0, have="", key="k"):
        return self.lists.get(key, gen, self.build, have)

    def done(self, key="k"):
        for thread in threading.enumerate():
            if thread.name == "tracker-list":
                thread.join(10)

    def first(self):
        self.build.go.release()
        self.assertEqual(self.get(), {"generated": "1"})

    def test_the_first_list_is_waited_for(self):
        got = []
        thread = threading.Thread(target=lambda: got.append(self.get()))
        thread.start()
        self.assertTrue(self.build.started.acquire(timeout=10))
        thread.join(0.2)
        self.assertEqual(got, [], "there is no older list to give")
        self.build.go.release()
        thread.join(10)
        self.assertEqual(got, [{"generated": "1"}])

    def test_a_slow_build_gives_the_last_list_marked_and_is_shared(self):
        self.first()
        self.assertEqual(self.get(), {"generated": "1", "older": "1"})
        self.assertEqual(self.get(have="1"), {"generated": "1", "older": "1"})
        self.assertEqual(self.build.n, 2, "one build for all who ask meanwhile")
        self.build.go.release()
        self.done()
        self.assertEqual(self.get(have="1"), {"generated": "2"}, "the page that has the old one gets the fresh one")
        self.assertEqual(self.build.n, 2, "and no build starts for it")

    def test_after_a_change_no_older_list_is_given(self):
        self.first()
        self.get()                       # a build from before the change is on its way
        self.assertTrue(self.build.started.acquire(timeout=10))
        self.assertTrue(self.build.started.acquire(timeout=10))
        got = []
        thread = threading.Thread(target=lambda: got.append(self.get(gen=1)))
        thread.start()
        self.assertTrue(self.build.started.acquire(timeout=10), "it does not join the older build")
        thread.join(0.2)
        self.assertEqual(got, [])
        self.build.go.release(2)
        thread.join(10)
        self.assertEqual(got, [{"generated": "3"}])
        self.done()
        self.assertEqual(self.lists._kept["k"].data, {"generated": "3"}, "an older build never replaces a newer")

    def test_a_failed_build_raises_for_who_waits_and_the_next_asks_again(self):
        def broken():
            raise OSError("boom")
        with self.assertRaises(OSError):
            self.lists.get("k", 0, broken)
        self.first()

    def test_a_build_that_always_fails_late_is_logged_once_and_raised_by_the_next_request(self):
        self.first()
        error = [OSError("C:/a/private/folder")]

        def broken():
            self.assertTrue(self.build.go.acquire(timeout=10))
            if error[0]:
                raise error[0]
            return {"generated": "9"}
        log = []
        with unittest.mock.patch.object(t, "log", log.append):
            self.assertEqual(self.lists.get("k", 0, broken), {"generated": "1", "older": "1"}, "not known to fail yet")
            self.build.go.release()
            self.done()
            self.assertEqual(log, ["web: the list could not be built: OSError"])
            for _ in range(2):   # as before the list was kept: each request waits and raises
                self.build.go.release()
                with self.assertRaises(OSError):
                    self.lists.get("k", 0, broken, have="1")
            self.assertEqual(len(log), 1, "once until the error changes")
            error[0] = ValueError("other")
            self.build.go.release()
            with self.assertRaises(ValueError):
                self.lists.get("k", 0, broken)
            self.assertEqual(log[1:], ["web: the list could not be built: ValueError"])
            error[0] = None
            self.build.go.release()
            self.assertEqual(self.lists.get("k", 0, broken), {"generated": "9"})
            self.assertEqual(self.lists.get("k", 0, broken), {"generated": "9", "older": "9"}, "all is normal again")
            error[0] = OSError("again")
            self.build.go.release()
            self.done()
            self.assertEqual(len(log), 3, "logged anew after a good build")


class Slow(unittest.TestCase):
    def test_one_line_with_the_seconds_of_each_step_at_most_once_a_minute(self):
        now, lines = [0.0], []
        note = pagelist.SlowNote(clock=lambda: now[0], log=lines.append)
        note(4.9, {"wsl": 4.0})
        note(9.0, {"wsl": 4.0, "transcripts": 3.0})
        note(9.0, {})
        now[0] = 61
        note(6.0, {"folders/Git": 1.25})
        self.assertEqual(lines, ["web: the list took 9 s: transcripts 3.0, WSL 4.0, folders/Git 0.0, comments 0.0, rest 2.0",
                                 "web: the list took 6 s: transcripts 0.0, WSL 0.0, folders/Git 1.2, comments 0.0, rest 4.8"])

    def test_a_step_inside_a_step_counts_once(self):
        now, got = [0.0], {}
        with unittest.mock.patch.object(t.time, "monotonic", lambda: now[0]), t.timing(got):
            with t.timed("wsl"):
                now[0] += 2
                with t.timed("folders/Git"):
                    now[0] += 3
        self.assertEqual(got, {"wsl": 5})
        with t.timed("wsl"):   # nobody times: nothing happens
            pass


class Wsl(unittest.TestCase):
    """WSL is slow to answer: the Windows rows do not wait for it. Only a WSL step (tracker.timed) counts."""

    def setUp(self):
        self.gate, self.in_wsl, self.calls = threading.Event(), threading.Semaphore(0), []
        self.gate.set()
        self.addCleanup(self.join)
        self.addCleanup(self.gate.set)

    def join(self):
        for thread in threading.enumerate():
            if thread.name == "tracker-wsl-list":
                thread.join(10)

    def snap(self, wsl):
        rows = [{"id": "win", "host": "", "start": "2"}] + ([{"id": "lin", "host": "wsl", "start": "1"}] if wsl else [])
        return {"generated": "g", "groups": {"parked": rows}}

    def build(self, wsl):
        self.calls.append(wsl)
        if wsl:
            with t.timed("wsl"):
                self.in_wsl.release()
                self.assertTrue(self.gate.wait(10))
        return self.snap(wsl)

    def ids(self, got):
        return [r["id"] for r in got["groups"]["parked"]]

    def test_the_rows_of_the_last_read_and_a_note(self):
        wsl = pagelist.Wsl(wait=0.05)
        first = wsl.get("k", self.build)
        self.assertEqual((self.ids(first), "wsl_slow" in first), (["win", "lin"], False))
        self.gate.clear()
        for gen in (0, 0, 1, 2):
            slow = wsl.get("k", self.build, gen)
            self.assertEqual((self.ids(slow), slow["wsl_slow"]), (["win", "lin"], True))
        self.assertEqual(self.calls.count(True), 2, "one read at a time, also after the page did something")

    def test_no_earlier_read_means_no_wsl_rows_yet(self):
        self.gate.clear()
        slow = pagelist.Wsl(wait=0.05).get("k", self.build)
        self.assertEqual((self.ids(slow), slow["wsl_slow"]), (["win"], True))

    def test_a_slow_windows_part_is_waited_for(self):
        def build(wsl):
            self.calls.append(wsl)
            with t.timed("wsl"):
                pass
            with t.timed("transcripts"):
                time.sleep(0.4)
            return self.snap(wsl)
        got = pagelist.Wsl(wait=0.05).get("k", build)
        self.assertEqual(("wsl_slow" in got, self.calls), (False, [True]))

    def test_a_read_that_began_before_the_page_did_something_is_not_shared(self):
        wsl, got, state = pagelist.Wsl(wait=30), {}, {"hidden": False}
        self.gate.clear()

        def build(with_wsl):
            seen = state["hidden"]
            self.build(with_wsl)
            return {"generated": "g", "hidden": seen, "groups": {}}
        old = threading.Thread(target=lambda: got.update(old=wsl.get("k", build, 0)))
        old.start()
        self.assertTrue(self.in_wsl.acquire(timeout=10))
        state["hidden"] = True
        new = threading.Thread(target=lambda: got.update(new=wsl.get("k", build, 1)))
        new.start()
        new.join(0.3)
        self.assertEqual(self.calls, [True], "no second read beside the first")
        self.gate.set()
        old.join(10)
        new.join(10)
        self.assertEqual((got["old"]["hidden"], got["new"]["hidden"]), (False, True))


class Server(unittest.TestCase):
    """GET /api/sessions of a real page server: after anything the page does, no list from before it."""

    def test_an_older_list_until_the_page_does_something(self):
        build, n = Builds(), iter(range(100))
        server = web.Server(("127.0.0.1", 0), web.Handler)
        server.lists = pagelist.Lists(wait=0.05)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]

        def call(path, data=None):
            r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
                                       headers={"X-Tracker-Token": web.TOKEN} if data is not None else {})
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=20) as got:
                return json.loads(got.read())
        with unittest.mock.patch.object(web, "PORT", port), \
                unittest.mock.patch.object(web, "page_list", lambda s, show_all, wsl: build()):
            build.go.release()
            self.assertEqual(call("/api/sessions?wsl=0"), {"generated": "1"})
            self.assertEqual(call("/api/sessions?wsl=0"), {"generated": "1", "older": "1"})
            before = server.changed
            with contextlib.suppress(urllib.error.HTTPError):
                call("/api/session-move-stop", b"{}")   # refused or not, it was asked of the page
            self.assertGreater(server.changed, before + 1, "before the action and before its answer")
            got = []
            thread = threading.Thread(target=lambda: got.append(call("/api/sessions?wsl=0")))
            thread.start()
            thread.join(0.3)
            self.assertEqual(got, [])
            build.go.release(5)
            thread.join(20)
            self.assertEqual(got, [{"generated": "3"}])


@unittest.skipUnless(NODE, "node not installed")
class Page(unittest.TestCase):
    def test_it_says_it_is_reading_and_counts_when_it_takes_long(self):
        got = run_page("""return (async () => {
let done; route("/api/sessions", () => new Promise(r => done = r));
const text = () => box("main").textContent, out = [];
const real = Date.now; let at = real(); Date.now = () => at;
load(); await settle(); out.push(text());
at += 4000; await fireEvery(1000); out.push(text());
at += 8000; await fireEvery(1000); out.push(text());
done(answer(200, snapOf())); await settle(); out.push(text().includes("Reading your sessions"));
await fireEvery(1000); out.push(text().includes("taking longer"));
Date.now = real; return out;})();""")
        self.assertEqual(got[:3], ["Reading your sessions…", "Reading your sessions…",
                                   "This is taking longer than usual (12 s)…"])
        self.assertEqual(got[3:], [False, False])

    def test_a_failed_first_load_says_so_in_the_list(self):
        got = run_page("""return (async () => {
route("/api/sessions", () => Promise.resolve(answer(500, {})));
await load(); await settle(); fire(1000); await settle(); return box("main").textContent;})();""")
        self.assertIn("Your sessions could not be read", got)

    def test_an_older_list_says_from_when_and_the_fresh_one_is_asked_for_soon(self):
        got = run_page("""return (async () => {
serveRows(snapOf({ older: T0, generated: T0 })); await load(); await settle();
const out = [box("diffwarn").textContent.includes("refreshing")];
serveRows(snapOf({ generated: T1, wsl_slow: true })); fire(2000); await settle();
out.push(calls.map(c => c[0]).filter(u => u.startsWith("/api/sessions")).pop().includes("have="),
  box("diffwarn").textContent.includes("refreshing"), box("diffwarn").textContent.includes("WSL is slow"));
return out;})();""")
        self.assertEqual(got, [True, True, False, True])


if __name__ == "__main__":
    unittest.main()
