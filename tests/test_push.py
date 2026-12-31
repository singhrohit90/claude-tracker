"""Tests for the push transport and threads (tracker_push.py; phase 2, plan 02-03).
Run: python -m unittest discover -s tests -p "test_push.py"

Every test runs against a local fake hub (an http.server on 127.0.0.1, port 0) that records each request and checks
the Bearer token, with time injected through the clock argument. TRACKER_HOME points into a temp folder for the whole
module and again per test (the log tests read that folder's tracker.log), CLAUDE_CONFIG_DIR is removed. Nothing here
reads or writes the real ~/.claude or ~/.claude-work, and no test talks to a real hub. Tokens are made up.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import http.client
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot
import tracker_push as tp  # noqa: E402

T0 = 1797148800.0                      # 2026-12-13 08:00:00 UTC
T0_ISO = "2026-12-13T08:00:00+00:00"
DIGEST = "a" * 64
DIGEST2 = "b" * 64
TOKEN1 = "hub-token-one"
TOKEN2 = "hub-token-two"
WRONG = "wrong-token-0000"

_MODULE_ENV = None
_MODULE_TMP = None


def setUpModule():
    global _MODULE_ENV, _MODULE_TMP
    _MODULE_TMP = tempfile.mkdtemp(prefix="tracker-push-")
    _MODULE_ENV = unittest.mock.patch.dict(os.environ)
    _MODULE_ENV.start()
    os.environ["TRACKER_HOME"] = _MODULE_TMP
    os.environ.pop("CLAUDE_CONFIG_DIR", None)


def tearDownModule():
    _MODULE_ENV.stop()
    shutil.rmtree(_MODULE_TMP, ignore_errors=True)


def make_doc(rows=None):
    return {"format": 1, "machine": {"id": "m-1", "label": "office laptop", "timezone": "UTC"},
            "version": "v0.0.0+test",
            "rows": [{"kind": "session", "id": "s-1", "name": "Wörk"}] if rows is None else rows}


class Clock:
    """An injectable clock: returns .now, or the next value of a list while it lasts."""

    def __init__(self, now=T0, seq=None):
        self.now = now
        self.seq = list(seq or [])
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if self.seq:
            self.now = self.seq.pop(0)
        return self.now


class Recorder:
    """A send stand-in: records (url, token, body) and answers with .answer (status, error, detail)."""

    def __init__(self, answer=(200, None, "")):
        self.answer = answer
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, url, token, body):
        with self.lock:
            self.calls.append((url, token, body))
        return self.answer

    def bodies(self, url=None):
        with self.lock:
            return [b for u, _, b in self.calls if url is None or u == url]


class FakeHub:
    """A local hub: records every request (path, method, headers, JSON body, start and end times) and answers 200
    when the Authorization header is 'Bearer <token>', else 401. status/location override the answer; gate (an
    Event) holds every answer back until set (at most 10 s)."""

    def __init__(self, token, status=None, location=None, gated=False):
        self.token = token
        self.status = status
        self.location = location
        self.gate = threading.Event()
        if not gated:
            self.gate.set()
        self.cond = threading.Condition()
        self.arrived = 0
        self.requests = []
        hub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _handle(self):
                start = time.monotonic()
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    raw = self.rfile.read(n) if n else b""
                except (OSError, ValueError):
                    raw = b""
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else None
                except ValueError:
                    body = None
                if self.path == "/api/prove":   # as a hub from before proofs answers a sender on the network
                    self.send_response(403)
                    self.send_header("Content-Length", "21")
                    self.end_headers()
                    self.wfile.write(b'{"error":"forbidden"}')
                    return
                with hub.cond:
                    hub.arrived += 1
                    hub.cond.notify_all()
                hub.gate.wait(10)
                end = time.monotonic()
                with hub.cond:
                    hub.requests.append({
                        "path": self.path, "method": self.command,
                        "auth": self.headers.get("Authorization"),
                        "ctype": self.headers.get("Content-Type"),
                        "agent": self.headers.get("User-Agent"),
                        "body": body, "start": start, "end": end})
                if hub.status is not None:
                    code = hub.status
                else:
                    code = 200 if self.headers.get("Authorization") == "Bearer " + hub.token else 401
                out = json.dumps({"ok": 200 <= code < 300}).encode("utf-8")
                try:
                    self.send_response(code)
                    if hub.location:
                        self.send_header("Location", hub.location)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(out)))
                    self.end_headers()
                    self.wfile.write(out)
                except OSError:
                    pass

            do_GET = do_POST = do_PUT = _handle

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def recorded(self):
        with self.cond:
            return list(self.requests)

    def close(self):
        self.gate.set()
        try:
            self.server.shutdown()
            self.server.server_close()
        except OSError:
            pass


def hub_dict(h, token=None):
    """The hub-list entry for a FakeHub (or a plain URL), as t.hub_list() would give it."""
    url = h if isinstance(h, str) else h.url
    return {"url": url, "host": "127.0.0.1", "token": token}


class PushCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tracker-push-t-")
        self.env = unittest.mock.patch.dict(os.environ)
        self.env.start()
        os.environ["TRACKER_HOME"] = self.tmp
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        self.hubs, self.states, self.threads, self.timers = [], [], [], []
        self.addCleanup(self._teardown)
        self.assertTrue(os.path.abspath(tracker.path("tracker.log")).startswith(os.path.abspath(self.tmp)))

    def _teardown(self):
        # in order: open every gate, join every push thread and test thread, close servers, end the patch
        for tm in self.timers:
            tm.cancel()
        for h in self.hubs:
            h.gate.set()
        for s in self.states:
            tp.join(s, None, 5)
        for th in self.threads:
            th.join(5)
        for h in self.hubs:
            h.close()
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def hub(self, token=TOKEN1, **options):
        h = FakeHub(token, **options)
        self.hubs.append(h)
        return h

    def new_state(self):
        s = tp.PushState()
        self.states.append(s)
        return s

    def start(self, target, *args, **kw):
        th = threading.Thread(target=target, args=args, kwargs=kw, daemon=True)
        self.threads.append(th)
        th.start()
        return th

    def later(self, seconds, fn):
        tm = threading.Timer(seconds, fn)
        tm.daemon = True
        self.timers.append(tm)
        tm.start()
        return tm

    def release_after(self, held, first):
        """Let held answer once first has answered: a fixed delay is too short on a busy computer."""
        deadline = time.monotonic() + 2.5
        while not first.recorded() and time.monotonic() < deadline:
            time.sleep(0.01)
        held.gate.set()

    def wait_arrived(self, hub, n, timeout=3):
        deadline = time.monotonic() + timeout
        with hub.cond:
            while hub.arrived < n:
                left = deadline - time.monotonic()
                if left <= 0:
                    self.fail(f"hub saw {hub.arrived} requests, expected {n}")
                hub.cond.wait(left)

    def wait_for(self, cond, timeout=3, msg="condition not met"):
        deadline = time.monotonic() + timeout
        while not cond():
            if time.monotonic() > deadline:
                self.fail(msg)
            time.sleep(0.02)

    def join_all(self, threads):
        for th in threads:
            th.join(5)
            self.assertFalse(th.is_alive())

    def log_lines(self, needle=""):
        try:
            with open(os.path.join(self.tmp, "tracker.log"), encoding="utf-8") as f:
                return [l for l in f if needle in l]
        except OSError:
            return []


class TracerPush(PushCase):
    def test_one_full_push(self):
        hub = self.hub(TOKEN1)
        state = self.new_state()
        doc = make_doc()
        hubs = [hub_dict(hub, TOKEN1)]
        threads = tp.push_once(state, lambda: (doc, DIGEST, ""), hubs, clock=lambda: T0)
        self.assertEqual(len(threads), 1)
        self.assertEqual(threads[0].name, "tracker-push-hub")
        self.join_all(threads)
        reqs = hub.recorded()
        self.assertEqual(len(reqs), 1)
        r = reqs[0]
        self.assertEqual(r["method"], "POST")
        self.assertEqual(r["path"], "/api/push")
        self.assertEqual(r["auth"], "Bearer " + TOKEN1)
        self.assertEqual(r["ctype"], "application/json; charset=utf-8")
        self.assertEqual(r["agent"], "claude-tracker")
        self.assertEqual(r["body"], dict(doc, sent=T0_ISO))
        self.assertEqual(r["body"]["rows"][0]["name"], "Wörk")
        e = state.hubs[hub.url]
        self.assertEqual(e.accepted, DIGEST)
        self.assertEqual(e.contact, T0)
        self.assertIsNone(e.error)

    def test_utc_iso(self):
        self.assertEqual(tp.utc_iso(1797148800.9), T0_ISO)
        self.assertIsNone(tp.utc_iso(None))


URL_A = "http://127.0.0.1:1"            # recorder-only hubs: never connected to (send is injected)
URL_B = "http://127.0.0.1:2"
PROBLEM = 'exclude_areas: no area named "x"'


class TickRules(PushCase):
    def tick(self, state, build, hubs, clock, send):
        threads = tp.push_once(state, build, hubs, clock=clock, send=send)
        self.join_all(threads)
        return threads

    def test_heartbeat_boundary(self):
        rec, clock, state = Recorder(), Clock(T0), self.new_state()
        doc = make_doc()
        hubs = [hub_dict(URL_A, TOKEN1)]
        self.tick(state, lambda: (doc, DIGEST, ""), hubs, clock, rec)
        self.assertEqual(len(rec.calls), 1)
        self.assertIn("rows", rec.calls[0][2])
        e = state.hubs[URL_A]
        self.assertEqual((e.accepted, e.contact), (DIGEST, T0))
        clock.now = T0 + 299
        self.tick(state, lambda: (doc, DIGEST, ""), hubs, clock, rec)
        self.assertEqual(len(rec.calls), 1)
        clock.now = T0 + 300
        self.tick(state, lambda: (doc, DIGEST, ""), hubs, clock, rec)
        self.assertEqual(len(rec.calls), 2)
        self.assertEqual(rec.calls[1][2], {"format": 1, "machine": doc["machine"], "heartbeat": True,
                                           "hash": DIGEST, "sent": tp.utc_iso(T0 + 300)})
        self.assertEqual((e.accepted, e.contact), (DIGEST, T0 + 300))   # a 2xx heartbeat moves contact only
        clock.now = T0 + 310
        self.tick(state, lambda: (doc, DIGEST2, ""), hubs, clock, rec)
        self.assertEqual(len(rec.calls), 3)
        self.assertIn("rows", rec.calls[2][2])
        self.assertEqual(e.accepted, DIGEST2)

    def test_heartbeat_body(self):
        doc = make_doc()
        b = tp.heartbeat_body(doc, "h", 1797148800.0)
        self.assertEqual(b, {"format": 1, "machine": doc["machine"], "heartbeat": True, "hash": "h",
                             "sent": T0_ISO})
        self.assertNotIn("rows", b)
        self.assertNotIn("version", b)

    def test_failed_full_push_retries(self):
        rec, clock, state = Recorder((500, "HTTP 500", "HTTPError 500")), Clock(T0), self.new_state()
        hubs = [hub_dict(URL_A, TOKEN1)]
        self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, clock, rec)
        e = state.hubs[URL_A]
        self.assertEqual((e.accepted, e.contact, e.error), (None, None, "HTTP 500"))
        clock.now = T0 + 30
        self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, clock, rec)
        self.assertEqual(len(rec.calls), 2)
        self.assertIn("rows", rec.calls[1][2])

    def test_failed_heartbeat_keeps_state(self):
        rec, clock, state = Recorder(), Clock(T0), self.new_state()
        hubs = [hub_dict(URL_A, TOKEN1)]
        self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, clock, rec)
        rec.answer = (None, "not reachable", "URLError(timeout)")
        clock.now = T0 + 300
        self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, clock, rec)
        e = state.hubs[URL_A]
        self.assertTrue(rec.calls[1][2]["heartbeat"])
        self.assertEqual((e.accepted, e.contact, e.error), (DIGEST, T0, "not reachable"))
        clock.now = T0 + 301
        self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, clock, rec)
        self.assertEqual(len(rec.calls), 3)
        self.assertTrue(rec.calls[2][2]["heartbeat"])

    def test_log_once(self):
        rec, clock, state = Recorder((500, "HTTP 500", "detail one")), Clock(T0), self.new_state()
        hubs = [hub_dict(URL_A, TOKEN1)]
        for _ in range(3):
            self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, clock, rec)
        self.assertEqual(len(rec.calls), 3)
        self.assertEqual(len(self.log_lines("push: 127.0.0.1: HTTP 500")), 1)
        self.assertTrue(self.log_lines("push: 127.0.0.1: HTTP 500: detail one"))
        rec.answer = (500, "HTTP 500", "detail two")   # same error, another detail: not logged again (D-14)
        self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, clock, rec)
        self.assertEqual(len(self.log_lines("push: 127.0.0.1: HTTP 500")), 1)
        rec.answer = (200, None, "")
        self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, clock, rec)
        rec.answer = (500, "HTTP 500", "detail one")
        self.tick(state, lambda: (make_doc(), DIGEST2, ""), hubs, clock, rec)
        self.assertEqual(len(self.log_lines("push: 127.0.0.1: HTTP 500")), 2)
        self.assertFalse(self.log_lines(TOKEN1))

    def test_log_once_per_distinct_error_until_a_2xx(self):
        """review-1 #4: a hub that alternates between failures logs each distinct error text once, whatever the
        detail (timeout, refused, DNS), until its next 2xx."""
        rec, clock, state = Recorder(), Clock(T0), self.new_state()
        hubs = [hub_dict(URL_A, TOKEN1)]
        answers = [(None, "not reachable", "URLError(TimeoutError())"),
                   (None, "not reachable", "URLError(ConnectionRefusedError())"),
                   (500, "HTTP 500", "HTTPError 500")] * 3
        for a in answers:
            rec.answer = a
            self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, clock, rec)
        self.assertEqual(len(rec.calls), 9)
        self.assertEqual(len(self.log_lines("push: 127.0.0.1: not reachable")), 1)
        self.assertEqual(len(self.log_lines("push: 127.0.0.1: HTTP 500")), 1)
        rec.answer = (200, None, "")
        self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, clock, rec)
        rec.answer = answers[1]
        self.tick(state, lambda: (make_doc(), DIGEST2, ""), hubs, clock, rec)
        self.assertEqual(len(self.log_lines("push: 127.0.0.1: not reachable")), 2)

    def test_log_once_with_a_flapping_build_problem(self):
        """A build problem that comes and goes, with the hub not reachable in between: each error once."""
        rec, clock, state = Recorder((None, "not reachable", "URLError(TimeoutError())")), Clock(T0), self.new_state()
        hubs = [hub_dict(URL_A, TOKEN1)]
        for _ in range(3):
            self.assertEqual(tp.push_once(state, lambda: (None, None, PROBLEM), hubs, clock=clock, send=rec), [])
            self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, clock, rec)
        self.assertEqual(len(rec.calls), 3)
        self.assertEqual(len(self.log_lines("push: 127.0.0.1: " + PROBLEM)), 1)
        self.assertEqual(len(self.log_lines("push: 127.0.0.1: not reachable")), 1)
        self.assertEqual(state.hubs[URL_A].error, "not reachable")

    def test_log_empty_detail(self):
        rec, state = Recorder((502, "HTTP 502", "")), self.new_state()
        self.tick(state, lambda: (make_doc(), DIGEST, ""), [hub_dict(URL_A, TOKEN1)], Clock(T0), rec)
        lines = self.log_lines("push: 127.0.0.1: HTTP 502")
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].rstrip("\n").endswith("push: 127.0.0.1: HTTP 502"), lines[0])

    def test_clock_precision(self):
        rec, state = Recorder(), self.new_state()
        clock = Clock(seq=[T0, T0 + 5])
        self.tick(state, lambda: (make_doc(), DIGEST, ""), [hub_dict(URL_A, TOKEN1)], clock, rec)
        self.assertEqual(rec.calls[0][2]["sent"], T0_ISO)
        self.assertEqual(state.hubs[URL_A].contact, T0 + 5)
        self.assertEqual(clock.calls, 2)
        self.assertRegex(rec.calls[0][2]["sent"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")

    def test_two_hubs_same_host(self):
        a, b = self.hub(TOKEN1), self.hub(TOKEN2)
        state = self.new_state()
        hubs = [hub_dict(a, TOKEN1), hub_dict(b, TOKEN1)]   # b expects another token: 401
        self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, Clock(T0), None)
        ea, eb = state.hubs[a.url], state.hubs[b.url]
        self.assertIsNot(ea, eb)
        self.assertEqual((ea.accepted, ea.contact, ea.error), (DIGEST, T0, None))
        self.assertEqual((eb.accepted, eb.contact, eb.error), (None, None, "token refused (HTTP 401)"))

    def test_no_tokened_hub_no_work(self):
        for hubs in ([], [hub_dict(URL_A, None)], [hub_dict(URL_A, "")]):
            build, send, state = unittest.mock.Mock(), unittest.mock.Mock(), self.new_state()
            self.assertEqual(tp.push_once(state, build, hubs, clock=Clock(T0), send=send), [])
            build.assert_not_called()
            send.assert_not_called()
            self.assertEqual(state.hubs, {})
        before = threading.active_count()
        with unittest.mock.patch.object(urllib.request.OpenerDirector, "open",
                                        unittest.mock.Mock(side_effect=AssertionError)) as op, \
                unittest.mock.patch.object(http.client.HTTPConnection, "connect",
                                           unittest.mock.Mock(side_effect=AssertionError)) as co:
            state = self.new_state()
            self.assertEqual(tp.push_once(state, lambda: (make_doc(), DIGEST, ""), [hub_dict(URL_A, None)]), [])
            op.assert_not_called()
            co.assert_not_called()
        self.assertEqual(threading.active_count(), before)

    def test_zero_rows_full_push(self):
        rec, state = Recorder(), self.new_state()
        self.tick(state, lambda: (make_doc(rows=[]), DIGEST, ""), [hub_dict(URL_A, TOKEN1)], Clock(T0), rec)
        self.assertEqual(len(rec.calls), 1)
        self.assertEqual(rec.calls[0][2]["rows"], [])

    def test_slow_hub_does_not_delay_another(self):
        a, b = self.hub(TOKEN1, gated=True), self.hub(TOKEN1)
        state = self.new_state()
        hubs = [hub_dict(a, TOKEN1), hub_dict(b, TOKEN1)]
        with unittest.mock.patch.object(tp, "REQUEST_TIMEOUT", 1.0):
            t0 = time.monotonic()
            threads = tp.push_once(state, lambda: (make_doc(), DIGEST, ""), hubs, clock=Clock(T0))
            self.assertLess(time.monotonic() - t0, 0.2)
            self.wait_for(lambda: len(b.recorded()) == 1, timeout=0.5, msg="hub B not sent within 0.5 s")
            self.assertEqual(a.recorded(), [])
            self.join_all(threads)
        self.assertEqual(state.hubs[a.url].error, "not reachable")
        self.assertIsNone(state.hubs[a.url].accepted)
        self.assertEqual(state.hubs[b.url].accepted, DIGEST)

    def test_held_lock_skips_and_queues_nothing(self):
        rec, state = Recorder(), self.new_state()
        hubs = [hub_dict(URL_A, TOKEN1), hub_dict(URL_B, TOKEN1)]
        lock = state.entry(URL_A, TOKEN1).send_lock
        lock.acquire()
        try:
            self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, Clock(T0), rec)
        finally:
            lock.release()
        self.assertEqual([u for u, _, _ in rec.calls], [URL_B])
        time.sleep(0.3)
        self.assertEqual(len(rec.calls), 1)

    def test_token_change_full_push(self):
        rec, clock, state = Recorder(), Clock(T0), self.new_state()
        self.tick(state, lambda: (make_doc(), DIGEST, ""), [hub_dict(URL_A, TOKEN1)], clock, rec)
        clock.now = T0 + 30
        self.tick(state, lambda: (make_doc(), DIGEST, ""), [hub_dict(URL_A, TOKEN2)], clock, rec)
        self.assertEqual(len(rec.calls), 2)
        self.assertEqual(rec.calls[1][1], TOKEN2)
        self.assertIn("rows", rec.calls[1][2])

    def test_token_change_during_send(self):
        hub = self.hub(TOKEN1, status=200, gated=True)
        state = self.new_state()
        build = lambda: (make_doc(), DIGEST, "")   # noqa: E731
        first = tp.push_once(state, build, [hub_dict(hub, TOKEN1)], clock=Clock(T0))
        self.wait_arrived(hub, 1)
        self.join_all(tp.push_once(state, build, [hub_dict(hub, TOKEN2)], clock=Clock(T0 + 30)))
        self.assertEqual(hub.arrived, 1)                    # skipped: the old-token send holds the lock
        hub.gate.set()
        self.join_all(first)
        self.join_all(tp.push_once(state, build, [hub_dict(hub, TOKEN2)], clock=Clock(T0 + 60)))
        reqs = hub.recorded()
        self.assertEqual(len(reqs), 2)
        self.assertEqual(reqs[1]["auth"], "Bearer " + TOKEN2)
        self.assertIn("rows", reqs[1]["body"])

    def test_prune(self):
        rec, state = Recorder(), self.new_state()
        self.tick(state, lambda: (make_doc(), DIGEST, ""),
                  [hub_dict(URL_A, TOKEN1), hub_dict(URL_B, TOKEN1)], Clock(T0), rec)
        self.tick(state, lambda: (make_doc(), DIGEST, ""), [hub_dict(URL_A, TOKEN1)], Clock(T0), rec)
        self.assertNotIn(URL_B, state.hubs)
        self.assertIn(URL_A, state.hubs)

    def test_build_problem(self):
        rec, state = Recorder(), self.new_state()
        hubs = [hub_dict(URL_A, TOKEN1), hub_dict(URL_B, TOKEN1)]
        for _ in range(2):
            self.assertEqual(tp.push_once(state, lambda: (None, None, PROBLEM), hubs, clock=Clock(T0), send=rec),
                             [])
        self.assertEqual(rec.calls, [])
        self.assertEqual(state.hubs[URL_A].error, PROBLEM)
        self.assertEqual(state.hubs[URL_B].error, PROBLEM)
        self.assertEqual(len(self.log_lines("push: 127.0.0.1: " + PROBLEM)), 2)   # once per hub

    def test_build_raises(self):
        rec, state = Recorder(), self.new_state()
        hubs = [hub_dict(URL_A, TOKEN1)]

        def build():
            raise RuntimeError("bad snapshot")
        for _ in range(2):
            self.assertEqual(tp.push_once(state, build, hubs, clock=Clock(T0), send=rec), [])
        self.assertEqual(rec.calls, [])
        self.assertEqual(state.hubs[URL_A].error, "snapshot failed, see tracker.log")
        self.assertEqual(len(self.log_lines("push: RuntimeError(")), 1)

    def test_build_problem_cleared(self):
        rec, clock, state = Recorder(), Clock(T0), self.new_state()
        hubs = [hub_dict(URL_A, TOKEN1)]
        self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, clock, rec)
        tp.push_once(state, lambda: (None, None, PROBLEM), hubs, clock=clock, send=rec)
        self.assertEqual(state.hubs[URL_A].error, PROBLEM)
        clock.now = T0 + 30
        self.tick(state, lambda: (make_doc(), DIGEST, ""), hubs, clock, rec)
        self.assertEqual(len(rec.calls), 1)                 # nothing to send
        self.assertIsNone(state.hubs[URL_A].error)


class D29Sequence(PushCase):
    def test_success_sequence(self):
        hub = self.hub(TOKEN1)
        state, clock = self.new_state(), Clock(T0)
        hubs = [hub_dict(hub, TOKEN1)]

        def tick(digest):
            self.join_all(tp.push_once(state, lambda: (make_doc(), digest, ""), hubs, clock=clock))
        tick(DIGEST)
        self.assertEqual(len(hub.recorded()), 1)
        clock.now = T0 + 30
        tick(DIGEST)
        self.assertEqual(len(hub.recorded()), 1)
        clock.now = T0 + 300
        tick(DIGEST)
        reqs = hub.recorded()
        self.assertEqual(len(reqs), 2)
        self.assertTrue(reqs[1]["body"]["heartbeat"])
        self.assertEqual(reqs[1]["body"]["hash"], DIGEST)
        clock.now = T0 + 330
        tick(DIGEST2)
        reqs = hub.recorded()
        self.assertEqual(len(reqs), 3)
        self.assertIn("rows", reqs[2]["body"])
        self.assertEqual(state.hubs[hub.url].accepted, DIGEST2)

    def test_wrong_token_logged_once(self):
        hub = self.hub(TOKEN2)
        state, clock = self.new_state(), Clock(T0)
        for i in range(3):
            clock.now = T0 + 30 * i
            self.join_all(tp.push_once(state, lambda: (make_doc(), DIGEST, ""), [hub_dict(hub, WRONG)],
                                       clock=clock))
        reqs = hub.recorded()
        self.assertEqual(len(reqs), 3)
        self.assertTrue(all(r["auth"] == "Bearer " + WRONG for r in reqs))
        self.assertEqual(state.hubs[hub.url].error, "token refused (HTTP 401)")
        self.assertEqual(len(self.log_lines("push: 127.0.0.1: token refused (HTTP 401)")), 1)
        self.assertFalse(self.log_lines(WRONG))


class _StubAnswer:
    def __init__(self):
        self.status = 200
        self.asked = []
        self.closed = False

    def read(self, n=-1):
        self.asked.append(n)
        return b"{}"

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class PostTransport(PushCase):
    def assertNoToken(self, result, token):
        _, error, detail = result
        self.assertNotIn(token, error or "")
        self.assertNotIn(token, detail or "")

    def test_not_http(self):
        with unittest.mock.patch.object(urllib.request.OpenerDirector, "open",
                                        unittest.mock.Mock(side_effect=AssertionError)) as op:
            for url in ("file:///x", "ftp://x", "", None):
                self.assertEqual(tp.post(url, TOKEN1, {"a": 1}), (None, "not an http address", ""))
            op.assert_not_called()

    def test_token_not_sendable(self):
        with unittest.mock.patch.object(urllib.request.OpenerDirector, "open",
                                        unittest.mock.Mock(side_effect=AssertionError)) as op:
            for token in ("hub token", "hub-token\nX-Evil: 1", "", None):
                self.assertEqual(tp.post("http://127.0.0.1:1", token, {"a": 1}), (None, "token not sendable", ""))
            op.assert_not_called()

    def test_http_errors(self):
        for code, error in ((401, "token refused (HTTP 401)"), (403, "token refused (HTTP 403)"), (500, "HTTP 500")):
            hub = self.hub(TOKEN1, status=code)
            r = tp.post(hub.url, TOKEN1, {"a": 1})
            self.assertEqual(r[:2], (code, error))
            self.assertTrue(r[2])
            self.assertNoToken(r, TOKEN1)

    def test_success(self):
        hub = self.hub(TOKEN1)
        self.assertEqual(tp.post(hub.url, TOKEN1, {"a": "é"}), (200, None, ""))
        self.assertEqual(hub.recorded()[0]["body"], {"a": "é"})

    def test_no_redirect(self):
        for code in (302, 307):
            other = self.hub(TOKEN1)
            hub = self.hub(TOKEN1, status=code, location=other.url + "/api/push")
            r = tp.post(hub.url, TOKEN1, {"a": 1})
            self.assertEqual(r[:2], (code, f"HTTP {code}"))
            self.assertNoToken(r, TOKEN1)
            time.sleep(0.1)
            self.assertEqual(other.arrived, 0)

    def test_no_proxy(self):
        hub, proxy = self.hub(TOKEN1), self.hub(TOKEN1)
        with unittest.mock.patch.dict(os.environ, {"HTTP_PROXY": proxy.url, "http_proxy": proxy.url}):
            for k in ("NO_PROXY", "no_proxy"):
                os.environ.pop(k, None)
            r = tp.post(hub.url, TOKEN1, {"a": 1})
        self.assertEqual(r, (200, None, ""))
        self.assertEqual(len(hub.recorded()), 1)
        self.assertEqual(hub.recorded()[0]["method"], "POST")
        self.assertEqual(proxy.arrived, 0)

    def test_timeout(self):
        hub = self.hub(TOKEN1, gated=True)
        t0 = time.monotonic()
        r = tp.post(hub.url, TOKEN1, {"a": 1}, timeout=0.5)
        self.assertLess(time.monotonic() - t0, 3)
        self.assertEqual(r[:2], (None, "not reachable"))
        self.assertNoToken(r, TOKEN1)
        with unittest.mock.patch.object(tp, "REQUEST_TIMEOUT", 0.5):
            t0 = time.monotonic()
            r = tp.post(hub.url, TOKEN1, {"a": 1})
            self.assertLess(time.monotonic() - t0, 3)
        self.assertEqual(r[:2], (None, "not reachable"))

    def test_refused(self):
        err = urllib.error.URLError(ConnectionRefusedError(10061, "refused"))
        with unittest.mock.patch.object(urllib.request.OpenerDirector, "open",
                                        unittest.mock.Mock(side_effect=err)):
            r = tp.post("http://127.0.0.1:1", TOKEN1, {"a": 1})
        self.assertEqual(r[:2], (None, "not reachable"))
        self.assertTrue(r[2])
        self.assertNoToken(r, TOKEN1)

    def test_nan_not_sendable(self):
        with unittest.mock.patch.object(urllib.request.OpenerDirector, "open",
                                        unittest.mock.Mock(side_effect=AssertionError)) as op:
            r = tp.post("http://127.0.0.1:1", TOKEN1, {"cost": float("nan")})
            op.assert_not_called()
        self.assertEqual(r[:2], (None, "snapshot not sendable"))
        self.assertNoToken(r, TOKEN1)

    def test_answer_cap(self):
        stub = _StubAnswer()
        with unittest.mock.patch.object(urllib.request.OpenerDirector, "open",
                                        unittest.mock.Mock(return_value=stub)), \
                unittest.mock.patch.object(tp, "_open", return_value=(unittest.mock.Mock(), "")), \
                unittest.mock.patch.object(tp, "_challenge", return_value="old"):   # an older hub: the plain send
            self.assertEqual(tp.post("http://127.0.0.1:1", TOKEN1, {"a": 1}), (200, None, ""))
        self.assertTrue(stub.asked)
        self.assertTrue(all(0 <= n <= 65536 for n in stub.asked), stub.asked)
        self.assertTrue(stub.closed)

    def test_scrub(self):
        self.assertEqual(tp._scrub("x " + TOKEN1, TOKEN1), "x ****")
        self.assertEqual(tp._scrub("abc", ""), "abc")
        self.assertEqual(tp._scrub("abc", None), "abc")


class PusherLoop(PushCase):
    def run_pusher(self, rec, hubs, every, clock=None, build=None):
        stop, state = threading.Event(), self.new_state()
        self.addCleanup(stop.set)
        build = build or (lambda: (make_doc(), DIGEST, ""))
        th = self.start(tp.pusher, stop, state, build, hubs, every=every, clock=clock or Clock(T0), send=rec)
        return stop, state, th

    def test_first_tick_before_wait_and_stop(self):
        rec = Recorder()
        stop, _, th = self.run_pusher(rec, lambda: [hub_dict(URL_A, TOKEN1)], every=60)
        self.wait_for(lambda: len(rec.calls) == 1, timeout=2, msg="no push within 2 s")
        stop.set()
        th.join(2)
        self.assertFalse(th.is_alive())

    def test_unchanged_digest_one_push(self):
        rec = Recorder()
        calls = []

        def hubs():
            calls.append(1)
            return [hub_dict(URL_A, TOKEN1)]
        stop, _, th = self.run_pusher(rec, hubs, every=0.05)
        time.sleep(0.4)
        stop.set()
        th.join(2)
        self.assertGreater(len(calls), 2)          # hubs re-read every tick
        self.assertEqual(len(rec.calls), 1)

    def test_error_logged_once(self):
        rec = Recorder()
        n = [0]

        def hubs():
            n[0] += 1
            if n[0] <= 3:
                raise RuntimeError("boom")
            return [hub_dict(URL_A, TOKEN1)]
        stop, _, th = self.run_pusher(rec, hubs, every=0.05)
        self.wait_for(lambda: len(rec.calls) == 1, timeout=2, msg="loop did not recover")
        stop.set()
        th.join(2)
        self.assertEqual(len(self.log_lines("push: RuntimeError('boom')")), 1)

    def test_stop_set_before_start(self):
        stop, state = threading.Event(), self.new_state()
        stop.set()
        hubs, build = unittest.mock.Mock(), unittest.mock.Mock()
        tp.pusher(stop, state, build, hubs, every=0.05)
        hubs.assert_not_called()
        build.assert_not_called()


class SyncNow(PushCase):
    def build_counter(self, digest=DIGEST):
        calls = []

        def build():
            calls.append(1)
            return make_doc(), digest, ""
        return build, calls

    def test_results_in_order(self):
        a, b, c = self.hub(TOKEN1), self.hub(TOKEN2), self.hub(TOKEN1)
        state = self.new_state()
        build, calls = self.build_counter()
        hubs = [hub_dict(a, TOKEN1), hub_dict(b, TOKEN2), hub_dict(c, None)]
        res = tp.sync_now(state, build, hubs, clock=Clock(T0))
        self.assertEqual(res, [
            {"host": "127.0.0.1", "ok": True, "status": 200, "at": T0_ISO},
            {"host": "127.0.0.1", "ok": True, "status": 200, "at": T0_ISO},
            {"host": "127.0.0.1", "ok": False, "error": "no token", "at": T0_ISO}])
        for r in res[:2]:
            self.assertIs(type(r["status"]), int)
        self.assertEqual(len(calls), 1)
        for h in (a, b):
            reqs = h.recorded()
            self.assertEqual(len(reqs), 1)
            self.assertEqual(reqs[0]["body"]["sent"], T0_ISO)
            self.assertIn("rows", reqs[0]["body"])
            e = state.hubs[h.url]
            self.assertEqual((e.accepted, e.contact), (DIGEST, T0))
        self.assertEqual(c.arrived, 0)

    def test_ignores_hash(self):
        a = self.hub(TOKEN1)
        state = self.new_state()
        build, _ = self.build_counter()
        self.join_all(tp.push_once(state, build, [hub_dict(a, TOKEN1)], clock=Clock(T0)))
        self.assertEqual(state.hubs[a.url].accepted, DIGEST)
        res = tp.sync_now(state, build, [hub_dict(a, TOKEN1)], clock=Clock(T0 + 1))
        self.assertTrue(res[0]["ok"])
        reqs = a.recorded()
        self.assertEqual(len(reqs), 2)
        self.assertIn("rows", reqs[1]["body"])

    def test_no_tokened_hub(self):
        state, build = self.new_state(), unittest.mock.Mock()
        before = threading.active_count()
        res = tp.sync_now(state, build, [hub_dict(URL_A, None), hub_dict(URL_B, None)], clock=Clock(T0))
        self.assertEqual(res, [{"host": "127.0.0.1", "ok": False, "error": "no token", "at": T0_ISO}] * 2)
        build.assert_not_called()
        self.assertEqual(threading.active_count(), before)
        self.assertEqual(state.inflight, [])

    def test_build_problem(self):
        a, b = self.hub(TOKEN1), self.hub(TOKEN1)
        state = self.new_state()
        hubs = [hub_dict(a, TOKEN1), hub_dict(b, TOKEN1)]
        for _ in range(2):
            res = tp.sync_now(state, lambda: (None, None, PROBLEM), hubs, clock=Clock(T0))
            self.assertEqual(res, [{"host": "127.0.0.1", "ok": False, "error": PROBLEM, "at": T0_ISO}] * 2)
        self.assertEqual(state.hubs[a.url].error, PROBLEM)
        self.assertEqual(state.hubs[b.url].error, PROBLEM)
        self.assertEqual(len(self.log_lines("push: 127.0.0.1: " + PROBLEM)), 2)
        self.assertEqual((a.arrived, b.arrived), (0, 0))

        def build():
            raise RuntimeError("bad snapshot")
        res = tp.sync_now(state, build, hubs, clock=Clock(T0))
        self.assertEqual([r["error"] for r in res], ["snapshot failed, see tracker.log"] * 2)

    def test_order_when_second_answers_first(self):
        a, b = self.hub(TOKEN1, gated=True), self.hub(TOKEN1)
        state = self.new_state()
        self.later(0, lambda: self.release_after(a, b))
        build, _ = self.build_counter()
        res = tp.sync_now(state, build, [hub_dict(a, TOKEN1), hub_dict(b, TOKEN1)], wait=3, clock=Clock(T0))
        self.assertEqual([r["ok"] for r in res], [True, True])
        self.assertLess(b.recorded()[0]["end"], a.recorded()[0]["end"])

    def test_wait_boundary(self):
        a, b = self.hub(TOKEN1, gated=True), self.hub(TOKEN1)
        state = self.new_state()
        build, _ = self.build_counter()
        hubs = [hub_dict(a, TOKEN1), hub_dict(b, TOKEN1)]
        t0 = time.monotonic()
        res = tp.sync_now(state, build, hubs, wait=1.5, clock=Clock(T0))
        self.assertLess(time.monotonic() - t0, 2.5)
        self.assertEqual(res[0], {"host": "127.0.0.1", "ok": False, "error": "no answer within 1.5 s",
                                  "at": T0_ISO})
        self.assertTrue(res[1]["ok"])
        a.gate.set()
        e = state.hubs[a.url]
        self.wait_for(lambda: e.accepted == DIGEST and e.contact is not None, timeout=3,
                      msg="the late send did not record")
        c = self.hub(TOKEN1, gated=True)
        with unittest.mock.patch.object(tp, "SYNC_WAIT", 0.4):
            res = tp.sync_now(self.new_state(), build, [hub_dict(c, TOKEN1)], clock=Clock(T0))
        self.assertEqual(res[0]["error"], "no answer within 0.4 s")
        self.assertEqual(f"{tp.SYNC_WAIT:g}", "12")

    def test_wait_covers_the_build(self):
        """review-1 #2 (D-23): the wait counts from the call, so a slow build (WSL read through \\\\wsl.localhost)
        leaves only the rest of it for the sends."""
        a = self.hub(TOKEN1, gated=True)

        def slow_build():
            time.sleep(1.0)
            return make_doc(), DIGEST, ""
        t0 = time.monotonic()
        res = tp.sync_now(self.new_state(), slow_build, [hub_dict(a, TOKEN1)], wait=1.2, clock=Clock(T0))
        self.assertLess(time.monotonic() - t0, 1.9)
        self.assertEqual(res[0]["error"], "no answer within 1.2 s")

    def test_build_uses_the_whole_wait(self):
        """A build that takes the whole wait: every tokened hub answers "no answer within <wait> s" (never "busy"),
        and nothing is sent; the next tick sends."""
        b = self.hub(TOKEN1)
        state = self.new_state()

        def slower_build():
            time.sleep(0.8)
            return make_doc(), DIGEST, ""
        t0 = time.monotonic()
        res = tp.sync_now(state, slower_build, [hub_dict(b, TOKEN1), hub_dict(URL_A, None)], wait=0.4,
                          clock=Clock(T0))
        self.assertLess(time.monotonic() - t0, 1.1)
        self.assertEqual(res, [{"host": "127.0.0.1", "ok": False, "error": "no answer within 0.4 s", "at": T0_ISO},
                               {"host": "127.0.0.1", "ok": False, "error": "no token", "at": T0_ISO}])
        time.sleep(0.3)
        self.assertEqual(b.arrived, 0)
        self.assertEqual(state.inflight, [])

    def test_answers_within_the_wait_while_the_build_hangs(self):
        """review-2 #1 (D-23): Sync now answers within its wait even when the build hangs (a stuck WSL read); the
        build goes on in a daemon thread "tracker-push-build", its result is never sent by that Sync, and a second
        Sync while it still runs answers busy without starting another build."""
        a = self.hub(TOKEN1)
        state = self.new_state()
        go = threading.Event()
        self.addCleanup(go.set)
        builds = []

        def stuck_build():
            builds.append(threading.current_thread())
            go.wait(2)
            return make_doc(), DIGEST, ""
        hubs = [hub_dict(a, TOKEN1), hub_dict(URL_A, None)]
        t0 = time.monotonic()
        res = tp.sync_now(state, stuck_build, hubs, wait=0.3, clock=Clock(T0))
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertEqual(res, [{"host": "127.0.0.1", "ok": False, "error": "no answer within 0.3 s", "at": T0_ISO},
                               {"host": "127.0.0.1", "ok": False, "error": "no token", "at": T0_ISO}])
        res = tp.sync_now(state, stuck_build, hubs, wait=0.3, clock=Clock(T0))
        self.assertEqual(res[0]["error"], "busy: another send to this hub is still running")
        self.assertEqual(len(builds), 1)
        self.assertEqual((builds[0].name, builds[0].daemon), ("tracker-push-build", True))
        self.assertEqual(state.inflight, [])
        go.set()
        builds[0].join(2)
        time.sleep(0.2)
        self.assertEqual(a.arrived, 0)   # the abandoned build's result is never sent
        res = tp.sync_now(state, stuck_build, hubs, wait=3, clock=Clock(T0))
        self.assertIs(res[0]["ok"], True)
        self.assertEqual(len(builds), 2)

    def test_busy(self):
        a = self.hub(TOKEN1)
        state = self.new_state()
        build, _ = self.build_counter()
        lock = state.entry(a.url, TOKEN1).send_lock
        lock.acquire()
        try:
            t0 = time.monotonic()
            res = tp.sync_now(state, build, [hub_dict(a, TOKEN1)], wait=0.3, clock=Clock(T0))
            self.assertLess(time.monotonic() - t0, 1.3)
        finally:
            lock.release()
        self.assertEqual(res[0]["error"], "busy: another send to this hub is still running")
        time.sleep(0.3)
        self.assertEqual(a.arrived, 0)

    def test_sync_and_tick_never_overlap(self):
        a = self.hub(TOKEN1, gated=True)
        state = self.new_state()
        build, _ = self.build_counter()
        hubs = [hub_dict(a, TOKEN1)]
        tick = tp.push_once(state, build, hubs, clock=Clock(T0))
        self.wait_arrived(a, 1)
        out = []
        th = self.start(lambda: out.append(tp.sync_now(state, build, hubs, wait=3, clock=Clock(T0))))
        time.sleep(0.1)
        a.gate.set()
        th.join(5)
        self.join_all(tick)
        reqs = a.recorded()
        self.assertEqual(len(reqs), 2)
        self.assertLessEqual(reqs[0]["end"], reqs[1]["start"])
        self.assertTrue(out[0][0]["ok"])

    def test_two_syncs_at_once(self):
        a = self.hub(TOKEN1, gated=True)
        state = self.new_state()
        build, _ = self.build_counter()
        hubs = [hub_dict(a, TOKEN1)]
        self.later(0.3, a.gate.set)
        out = []
        ths = [self.start(lambda: out.append(tp.sync_now(state, build, hubs, wait=3, clock=Clock(T0))))
               for _ in range(2)]
        for th in ths:
            th.join(5)
        reqs = sorted(a.recorded(), key=lambda r: r["start"])
        self.assertEqual(len(reqs), 2)
        self.assertTrue(all("rows" in r["body"] for r in reqs))
        self.assertLessEqual(reqs[0]["end"], reqs[1]["start"])
        self.assertEqual([r[0]["ok"] for r in out], [True, True])


class HubStatus(PushCase):
    def test_status_items(self):
        ua, ub, uc, ud = (f"http://127.0.0.1:4700{i}" for i in range(1, 5))
        state = self.new_state()

        def send(url, token, body):
            return (200, None, "") if url == ua else (401, "token refused (HTTP 401)", "HTTPError 401")
        self.join_all(tp.push_once(state, lambda: (make_doc(), DIGEST, ""),
                                   [hub_dict(ua, TOKEN1), hub_dict(ub, TOKEN2)], clock=Clock(T0), send=send))
        old = state.entry(uc, TOKEN1)
        old.contact, old.error = T0, "HTTP 500"
        hubs = [hub_dict(ua, TOKEN1), hub_dict(ub, TOKEN2), hub_dict(uc, None), hub_dict(ud, TOKEN1)]
        res = tp.hub_status(state, hubs)
        self.assertEqual([list(item)[:4] for item in res], [["host", "last_ok", "error", "token"]] * 4)
        rows = len(make_doc()["rows"])
        self.assertEqual(res, [
            {"host": "127.0.0.1", "last_ok": T0_ISO, "error": None, "token": True,
             "sent": {"count": rows, "at": T0_ISO}},
            {"host": "127.0.0.1", "last_ok": None, "error": "token refused (HTTP 401)", "token": True,
             "waiting": {"same": 0, "new": rows, "changed": 0, "removed": 0}},
            {"host": "127.0.0.1", "last_ok": None, "error": None, "token": False},
            {"host": "127.0.0.1", "last_ok": None, "error": None, "token": True}])
        text = json.dumps(res)
        for secret in (TOKEN1, TOKEN2, ":4700"):
            self.assertNotIn(secret, text)
        self.assertNotIn(ud, state.hubs)

    def test_does_not_wait_for_a_send(self):
        a = self.hub(TOKEN1, gated=True)
        state = self.new_state()
        tp.push_once(state, lambda: (make_doc(), DIGEST, ""), [hub_dict(a, TOKEN1)], clock=Clock(T0))
        self.wait_arrived(a, 1)
        self.assertTrue(state.hubs[a.url].send_lock.locked())
        out = []
        th = self.start(lambda: out.append(tp.hub_status(state, [hub_dict(a, TOKEN1), hub_dict(URL_B, TOKEN1)])))
        th.join(0.5)
        self.assertFalse(th.is_alive())
        self.assertEqual(out[0][0]["last_ok"], None)
        self.assertEqual(sorted(state.hubs), [a.url])


class JoinBounded(PushCase):
    def test_bounded(self):
        a = self.hub(TOKEN1, gated=True)
        state = self.new_state()
        tp.push_once(state, lambda: (make_doc(), DIGEST, ""), [hub_dict(a, TOKEN1)], clock=Clock(T0))
        self.wait_arrived(a, 1)
        t0 = time.monotonic()
        self.assertFalse(tp.join(state, None, 0.3))
        self.assertLess(time.monotonic() - t0, 1.3)
        a.gate.set()
        self.assertTrue(tp.join(state, None, 5))
        done = threading.Thread(target=lambda: None)
        done.start()
        done.join()
        self.assertTrue(tp.join(state, done, 1))
        self.assertTrue(tp.join(tp.PushState(), None, 1))
        self.assertFalse(tp.join(state, threading.current_thread(), 0.1))   # RuntimeError caught

    def test_pusher_and_sends(self):
        a = self.hub(TOKEN1, gated=True)
        stop, state = threading.Event(), self.new_state()
        self.addCleanup(stop.set)
        th = self.start(tp.pusher, stop, state, lambda: (make_doc(), DIGEST, ""), lambda: [hub_dict(a, TOKEN1)],
                        every=60, clock=Clock(T0))
        self.wait_arrived(a, 1)
        stop.set()
        self.later(0.2, a.gate.set)
        self.assertTrue(tp.join(state, th, 5))
        self.assertFalse(th.is_alive())
        self.assertEqual(state.hubs[a.url].accepted, DIGEST)

    def test_inflight_drops_finished(self):
        rec, state, clock = Recorder(), self.new_state(), Clock(T0)
        for i in range(3):
            clock.now = T0 + 300 * i
            self.join_all(tp.push_once(state, lambda: (make_doc(), DIGEST, ""), [hub_dict(URL_A, TOKEN1)],
                                       clock=clock, send=rec))
        clock.now = T0 + 900
        last = tp.push_once(state, lambda: (make_doc(), DIGEST, ""), [hub_dict(URL_A, TOKEN1)],
                            clock=clock, send=rec)
        self.join_all(last)
        self.assertTrue(set(state.inflight) <= set(last))
        self.assertLessEqual(len(state.inflight), len(last))


class ImportIsolation(PushCase):
    def test_child_import(self):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        env["TRACKER_HOME"] = self.tmp
        code = ("import sys, threading, tracker_push; "
                "print('tracker_web' in sys.modules, 'tracker_snapshot' in sys.modules, threading.active_count())")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split(), ["False", "False", "1"])


if __name__ == "__main__":
    unittest.main()
