"""Tests for the sender against a hub that may have lost its snapshot (tracker_push.py; phase 3, plan 03-02): a 409
answer to a heartbeat, and check_now (Check connection).
Run: python -m unittest discover -s tests -p "test_push_check.py"

Every test runs against a local fake hub (an http.server on 127.0.0.1, port 0, that keeps the hash of the last full
push like a real hub) or an injected send, with time injected through the clock argument. TRACKER_HOME points into a
temp folder for the whole module and again per test, CLAUDE_CONFIG_DIR is removed. Nothing here reads or writes the
real ~/.claude or ~/.claude-work, and no test talks to a real hub. Tokens are made up.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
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
OLD = "c" * 64
TOKEN1 = "hub-token-one"
TOKEN2 = "hub-token-two"
WRONG = "wrong-token-0000"
URL_A = "http://127.0.0.1:1"            # recorder-only hubs: never connected to (send is injected)
URL_B = "http://127.0.0.1:2"
PROBLEM = 'exclude_areas: no area named "x"'
OK200 = (200, None, "")
R409 = (409, "HTTP 409", "HTTPError 409")   # what the real post returns for a 409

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


def build_ok():
    return make_doc(), DIGEST, ""


class Clock:
    """An injectable clock: returns .now."""

    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now


class Recorder:
    """A send stand-in: records (url, token, body) and answers with .answer: a (status, error, detail) tuple, or a
    callable that takes the body and returns one."""

    def __init__(self, answer=OK200):
        self.answer = answer
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, url, token, body):
        with self.lock:
            self.calls.append((url, token, body))
        return self.answer(body) if callable(self.answer) else self.answer

    def bodies(self):
        with self.lock:
            return [b for _, _, b in self.calls]


class FakeHub:
    """A local hub: records every request and, without a status override, answers like a real one: 401 for a wrong
    token; a full push 200, keeping .holds as its snapshot hash (.held); a heartbeat 204 when .held equals its hash,
    else 409. status answers every request with that code; gate (an Event) holds every answer back until set (at most
    10 s)."""

    def __init__(self, token, status=None, gated=False, holds=DIGEST):
        self.token = token
        self.status = status
        self.holds = holds
        self.held = None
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
                auth = self.headers.get("Authorization")
                end = time.monotonic()
                with hub.cond:
                    code = hub._code(auth, body)
                    hub.requests.append({"path": self.path, "method": self.command, "auth": auth, "body": body,
                                         "code": code, "start": start, "end": end})
                try:
                    self.send_response(code)
                    if code == 204:
                        self.end_headers()
                        return
                    out = json.dumps({"ok": 200 <= code < 300}).encode("utf-8")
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

    def _code(self, auth, body):
        if self.status is not None:
            return self.status
        if auth != "Bearer " + self.token:
            return 401
        if isinstance(body, dict) and body.get("heartbeat") is True:
            return 204 if self.held is not None and self.held == body.get("hash") else 409
        self.held = self.holds
        return 200

    def forget(self):
        """The hub's store file was deleted: it holds no snapshot of this machine."""
        with self.cond:
            self.held = None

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


def kinds(bodies):
    """["full", "heartbeat", ...] for a list of request bodies."""
    return ["heartbeat" if b.get("heartbeat") is True else "full" if "rows" in b else "?" for b in bodies]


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

    def tick(self, state, hubs, now=T0, send=None, build=build_ok):
        """One push_once tick at time now, its sends finished."""
        self.join_all(tp.push_once(state, build, hubs, clock=Clock(now), send=send))

    def run_check(self, *args, **kw):
        if not callable(getattr(tp, "check_now", None)):
            self.fail("tracker_push.check_now is missing")
        return tp.check_now(*args, **kw)

    def accepted_hub(self, now=T0):
        """(hub, state, hubs) after one full push answered 200 at now: the hub holds DIGEST."""
        hub, state = self.hub(TOKEN1), self.new_state()
        hubs = [hub_dict(hub, TOKEN1)]
        self.tick(state, hubs, now)
        self.assertEqual((state.hubs[hub.url].accepted, hub.held), (DIGEST, DIGEST))
        return hub, state, hubs


class TracerHeartbeat409(PushCase):
    """The real post() against a local hub that lost its snapshot, or holds an older one."""

    def recover(self, lose):
        hub, state = self.hub(TOKEN1), self.new_state()
        hubs = [hub_dict(hub, TOKEN1)]
        self.tick(state, hubs, T0)
        e = state.hubs[hub.url]
        self.assertEqual((e.accepted, e.contact, e.error), (DIGEST, T0, None))
        self.tick(state, hubs, T0 + 300)
        self.assertEqual((e.accepted, e.contact, e.error), (DIGEST, T0 + 300, None))
        lose(hub)
        self.tick(state, hubs, T0 + 600)
        self.assertEqual([r["code"] for r in hub.recorded()], [200, 204, 409])
        self.assertEqual((e.accepted, e.contact, e.error, e.logged), (None, T0 + 300, None, None))
        self.assertEqual(self.log_lines("push:"), [])
        self.tick(state, hubs, T0 + 630)
        self.assertEqual((e.accepted, e.contact, e.error), (DIGEST, T0 + 630, None))
        reqs = hub.recorded()
        self.assertEqual([r["code"] for r in reqs], [200, 204, 409, 200])
        self.assertEqual(kinds([r["body"] for r in reqs]), ["full", "heartbeat", "heartbeat", "full"])
        self.assertEqual({(r["method"], r["path"], r["auth"]) for r in reqs},
                         {("POST", "/api/push", "Bearer " + TOKEN1)})
        self.assertEqual([r["body"]["hash"] for r in reqs[1:3]], [DIGEST, DIGEST])
        self.assertEqual(reqs[3]["body"], dict(make_doc(), sent=tp.utc_iso(T0 + 630)))
        self.assertEqual(self.log_lines("push:"), [])

    def test_store_lost_then_full_push(self):
        self.recover(lambda hub: hub.forget())

    def test_older_snapshot_then_full_push(self):
        self.recover(lambda hub: setattr(hub, "held", OLD))


class Heartbeat409Rules(PushCase):
    def accepted_state(self):
        """(recorder, state, hubs) after one full push answered 200 at T0."""
        rec, state, hubs = Recorder(), self.new_state(), [hub_dict(URL_A, TOKEN1)]
        self.tick(state, hubs, T0, rec)
        return rec, state, hubs

    def test_contact_and_log_after_a_failed_heartbeat(self):
        rec, state, hubs = self.accepted_state()
        e = state.hubs[URL_A]
        rec.answer = (None, "not reachable", "URLError(TimeoutError())")
        self.tick(state, hubs, T0 + 300, rec)
        self.assertEqual((e.accepted, e.contact, e.error), (DIGEST, T0, "not reachable"))
        self.assertEqual(len(self.log_lines("push: 127.0.0.1: not reachable")), 1)
        rec.answer = R409
        self.tick(state, hubs, T0 + 301, rec)
        self.assertEqual((e.accepted, e.contact, e.error, e.logged), (None, T0, None, None))
        self.assertEqual(self.log_lines("HTTP 409"), [])

    def test_no_error_on_the_page(self):
        rec, state, hubs = self.accepted_state()
        rec.answer = R409
        self.tick(state, hubs, T0 + 300, rec)
        self.assertEqual(tp.hub_status(state, hubs),
                         [{"host": "127.0.0.1", "last_ok": T0_ISO, "error": None, "token": True}])

    def test_one_send_per_409_tick(self):
        rec, state, hubs = self.accepted_state()
        rec.answer = R409
        self.tick(state, hubs, T0 + 300, rec)
        self.assertEqual(kinds(rec.bodies()), ["full", "heartbeat"])
        rec.answer = OK200
        self.tick(state, hubs, T0 + 330, rec)
        self.assertEqual(kinds(rec.bodies()), ["full", "heartbeat", "full"])

    def test_full_push_409_stays_an_error(self):
        rec, state, hubs = Recorder(R409), self.new_state(), [hub_dict(URL_A, TOKEN1)]
        self.tick(state, hubs, T0, rec)
        e = state.hubs[URL_A]
        self.assertEqual((e.accepted, e.contact, e.error), (None, None, "HTTP 409"))
        self.assertEqual(len(self.log_lines("push: 127.0.0.1: HTTP 409")), 1)
        self.tick(state, hubs, T0 + 30, rec)
        self.assertEqual(kinds(rec.bodies()), ["full", "full"])

    def test_changed_snapshot_409_keeps_the_accepted_hash(self):
        rec, state, hubs = self.accepted_state()
        rec.answer = R409
        self.tick(state, hubs, T0 + 30, rec, build=lambda: (make_doc(), DIGEST2, ""))
        e = state.hubs[URL_A]
        self.assertEqual(kinds(rec.bodies()), ["full", "full"])
        self.assertEqual((e.accepted, e.contact, e.error), (DIGEST, T0, "HTTP 409"))

    def test_sync_now_409_stays_an_error(self):
        state = self.new_state()
        res = tp.sync_now(state, build_ok, [hub_dict(URL_A, TOKEN1)], clock=Clock(T0), send=Recorder(R409))
        self.assertEqual(res, [{"host": "127.0.0.1", "ok": False, "error": "HTTP 409", "at": T0_ISO}])
        self.assertEqual(state.hubs[URL_A].error, "HTTP 409")


def line(ok, text, last_ok=None, at=T0_ISO):
    return {"host": "127.0.0.1", "ok": ok, "line": text, "last_ok": last_ok, "at": at}


class CheckNowLines(PushCase):
    def mixed_hubs(self):
        fakes = [self.hub(TOKEN1), self.hub(TOKEN2), self.hub(TOKEN1, status=403), self.hub(TOKEN1, status=500),
                 self.hub(TOKEN1)]
        return fakes, [hub_dict(h, tok) for h, tok in zip(fakes, (TOKEN1, WRONG, TOKEN1, TOKEN1, None))]

    def test_lines(self):
        fakes, hubs = self.mixed_hubs()
        build = unittest.mock.Mock(side_effect=build_ok)
        res = self.run_check(self.new_state(), build, hubs, clock=Clock(T0))
        self.assertEqual(res, [line(True, "reachable, token ok", T0_ISO),
                               line(False, "token refused (HTTP 401)"),
                               line(False, "token refused (HTTP 403)"),
                               line(False, "HTTP 500"),
                               line(False, "no token")])
        for r in res:
            self.assertIs(type(r["ok"]), bool)
            self.assertEqual(list(r), ["host", "ok", "line", "last_ok", "at"])
        self.assertEqual([h.arrived for h in fakes], [1, 1, 1, 1, 0])
        self.assertEqual(tp.CHECK_OK, "reachable, token ok")
        self.assertEqual(build.call_count, 1)

    def test_not_reachable(self):
        hubs = [hub_dict(URL_A, TOKEN1)]
        down = Recorder((None, "not reachable", "URLError(ConnectionRefusedError())"))
        raising = unittest.mock.Mock(side_effect=RuntimeError("no transport"))
        for send in (down, raising):
            res = self.run_check(self.new_state(), build_ok, hubs, clock=Clock(T0), send=send)
            self.assertEqual(res, [line(False, "not reachable")])

    def test_full_push_when_nothing_accepted(self):
        hub, state = self.hub(TOKEN1), self.new_state()
        res = self.run_check(state, build_ok, [hub_dict(hub, TOKEN1)], clock=Clock(T0))
        self.assertEqual(res, [line(True, tp.CHECK_OK, T0_ISO)])
        self.assertEqual([r["body"] for r in hub.recorded()], [dict(make_doc(), sent=T0_ISO)])
        self.assertEqual(state.hubs[hub.url].accepted, DIGEST)

    def test_full_push_after_a_token_change(self):
        rec, state = Recorder(), self.new_state()
        self.tick(state, [hub_dict(URL_A, TOKEN1)], T0, rec)
        self.assertEqual(state.hubs[URL_A].accepted, DIGEST)
        res = self.run_check(state, build_ok, [hub_dict(URL_A, TOKEN2)], clock=Clock(T0 + 1), send=rec)
        self.assertIs(res[0]["ok"], True)
        self.assertEqual(kinds(rec.bodies()), ["full", "full"])
        self.assertEqual([tok for _, tok, _ in rec.calls], [TOKEN1, TOKEN2])

    def test_heartbeat_when_accepted(self):
        hub, state, hubs = self.accepted_hub()
        res = self.run_check(state, lambda: (make_doc(), DIGEST2, ""), hubs, clock=Clock(T0 + 60))
        at = tp.utc_iso(T0 + 60)
        self.assertEqual(res, [line(True, "reachable, token ok", at, at)])
        reqs = hub.recorded()
        self.assertEqual([r["code"] for r in reqs], [200, 204])
        self.assertEqual(reqs[1]["body"], {"format": 1, "machine": make_doc()["machine"], "heartbeat": True,
                                           "hash": DIGEST, "sent": at})
        self.assertEqual(state.hubs[hub.url].accepted, DIGEST)

    def test_409_then_full_push_in_the_same_check(self):
        for held in (None, OLD):
            with self.subTest(held=held):
                hub, state, hubs = self.accepted_hub()
                hub.held = held
                res = self.run_check(state, build_ok, hubs, clock=Clock(T0 + 60))
                at = tp.utc_iso(T0 + 60)
                self.assertEqual(res, [line(True, "reachable, token ok", at, at)])
                reqs = hub.recorded()
                self.assertEqual([r["code"] for r in reqs], [200, 409, 200])
                self.assertEqual(kinds([r["body"] for r in reqs]), ["full", "heartbeat", "full"])
                self.assertEqual(state.hubs[hub.url].accepted, DIGEST)
                self.assertEqual(self.log_lines("push:"), [])

    def test_409_to_the_full_push_too(self):
        hub, state, hubs = self.accepted_hub()
        hub.status = 409
        res = self.run_check(state, build_ok, hubs, clock=Clock(T0 + 60))
        self.assertEqual(res, [line(False, "HTTP 409", T0_ISO, tp.utc_iso(T0 + 60))])
        self.assertTrue(tp.join(state, None, 3))
        self.assertEqual(kinds([r["body"] for r in hub.recorded()]), ["full", "heartbeat", "full"])
        e = state.hubs[hub.url]
        self.assertEqual((e.accepted, e.error), (None, "HTTP 409"))

    def test_last_ok_keeps_the_earlier_contact(self):
        hub, state, hubs = self.accepted_hub()
        hub.status = 500
        res = self.run_check(state, build_ok, hubs, clock=Clock(T0 + 60))
        self.assertEqual(res, [line(False, "HTTP 500", T0_ISO, tp.utc_iso(T0 + 60))])

    def test_order_when_second_answers_first(self):
        a, b = self.hub(TOKEN1, gated=True), self.hub(TOKEN2)
        state = self.new_state()
        self.later(0, lambda: self.release_after(a, b))
        res = self.run_check(state, build_ok, [dict(hub_dict(a, TOKEN1), host="hub-a"),
                                               dict(hub_dict(b, TOKEN2), host="hub-b")], wait=3, clock=Clock(T0))
        self.assertEqual([(r["host"], r["ok"]) for r in res], [("hub-a", True), ("hub-b", True)])
        self.assertLess(b.recorded()[0]["end"], a.recorded()[0]["end"])

    def test_two_hubs_same_host(self):
        a, b = self.hub(TOKEN1), self.hub(TOKEN2)
        state = self.new_state()
        res = self.run_check(state, build_ok, [hub_dict(a, TOKEN1), hub_dict(b, TOKEN1)], clock=Clock(T0))
        self.assertEqual([r["line"] for r in res], ["reachable, token ok", "token refused (HTTP 401)"])
        self.assertEqual(sorted(state.hubs), sorted([a.url, b.url]))

    def test_empty(self):
        state, build, send = self.new_state(), unittest.mock.Mock(), unittest.mock.Mock()
        before = threading.active_count()
        self.assertEqual(self.run_check(state, build, [], clock=Clock(T0), send=send), [])
        res = self.run_check(state, build, [hub_dict(URL_A, None), hub_dict(URL_B, None)], clock=Clock(T0),
                             send=send)
        self.assertEqual(res, [line(False, "no token")] * 2)
        build.assert_not_called()
        send.assert_not_called()
        self.assertEqual(threading.active_count(), before)
        self.assertEqual((state.hubs, state.inflight), ({}, []))

    def test_build_problem(self):
        a, b = self.hub(TOKEN1), self.hub(TOKEN1)
        state = self.new_state()
        hubs = [hub_dict(a, TOKEN1), hub_dict(b, TOKEN1)]
        for _ in range(2):
            res = self.run_check(state, lambda: (None, None, PROBLEM), hubs, clock=Clock(T0))
            self.assertEqual(res, [line(False, PROBLEM)] * 2)
        self.assertEqual([state.hubs[h.url].error for h in (a, b)], [PROBLEM] * 2)
        self.assertEqual(len(self.log_lines("push: 127.0.0.1: " + PROBLEM)), 2)

        def build():
            raise RuntimeError("bad snapshot")
        res = self.run_check(state, build, hubs, clock=Clock(T0))
        self.assertEqual([r["line"] for r in res], ["snapshot failed, see tracker.log"] * 2)
        self.assertEqual((a.arrived, b.arrived), (0, 0))

    def test_no_secret_in_results(self):
        fakes, hubs = self.mixed_hubs()
        state = self.new_state()
        text = json.dumps(self.run_check(state, build_ok, hubs, clock=Clock(T0)))

        def leaky(url, token, body):
            raise RuntimeError(f"cannot send {token}")
        text += json.dumps(self.run_check(self.new_state(), build_ok, hubs, clock=Clock(T0), send=leaky))
        for secret in [TOKEN1, TOKEN2, WRONG, "http://"] + [":" + h.url.rsplit(":", 1)[1] for h in fakes]:
            self.assertNotIn(secret, text)
        log = "".join(self.log_lines())
        self.assertIn("token refused (HTTP 401)", log)
        for secret in (TOKEN1, TOKEN2, WRONG):
            self.assertNotIn(secret, log)

    def test_threads(self):
        seen = []

        def send(url, token, body):
            seen.append(threading.current_thread())
            return OK200
        state = self.new_state()
        self.run_check(state, build_ok, [hub_dict(URL_A, TOKEN1), hub_dict(URL_B, TOKEN2)], clock=Clock(T0),
                       send=send)
        self.assertEqual([(th.name, th.daemon) for th in seen], [("tracker-push-check", True)] * 2)
        self.assertEqual(set(state.inflight), set(seen))


BUSY = "busy: another send to this hub is still running"


class CheckNowWait(PushCase):
    def stuck_build(self):
        """(build, go, builds): a build that blocks until go is set (at most 2 s) and records its thread."""
        go, builds = threading.Event(), []
        self.addCleanup(go.set)

        def build():
            builds.append(threading.current_thread())
            go.wait(2)
            return build_ok()
        return build, go, builds

    def test_wait_boundary(self):
        a, b = self.hub(TOKEN1, gated=True), self.hub(TOKEN1)
        state = self.new_state()
        t0 = time.monotonic()
        res = self.run_check(state, build_ok, [hub_dict(a, TOKEN1), hub_dict(b, TOKEN1)], wait=0.5,
                             clock=Clock(T0))
        self.assertLess(time.monotonic() - t0, 1.5)
        self.assertEqual(res, [line(False, "no answer within 0.5 s"), line(True, tp.CHECK_OK, T0_ISO)])
        a.gate.set()
        e = state.hubs[a.url]
        self.wait_for(lambda: e.accepted == DIGEST and e.contact is not None, timeout=3,
                      msg="the late send did not record")
        c = self.hub(TOKEN1, gated=True)
        with unittest.mock.patch.object(tp, "SYNC_WAIT", 0.4):
            res = self.run_check(self.new_state(), build_ok, [hub_dict(c, TOKEN1)], clock=Clock(T0))
        self.assertEqual(res[0]["line"], "no answer within 0.4 s")
        self.assertEqual(f"{tp.SYNC_WAIT:g}", "12")

    def test_wait_covers_the_build(self):
        a = self.hub(TOKEN1, gated=True)

        def slow_build():
            time.sleep(1.0)
            return build_ok()
        t0 = time.monotonic()
        res = self.run_check(self.new_state(), slow_build, [hub_dict(a, TOKEN1)], wait=1.2, clock=Clock(T0))
        self.assertLess(time.monotonic() - t0, 1.9)
        self.assertEqual(res[0]["line"], "no answer within 1.2 s")

    def test_build_uses_the_whole_wait(self):
        b, state = self.hub(TOKEN1), self.new_state()

        def slower_build():
            time.sleep(0.8)
            return build_ok()
        t0 = time.monotonic()
        res = self.run_check(state, slower_build, [hub_dict(b, TOKEN1), hub_dict(URL_A, None)], wait=0.4,
                             clock=Clock(T0))
        self.assertLess(time.monotonic() - t0, 1.1)
        self.assertEqual(res, [line(False, "no answer within 0.4 s"), line(False, "no token")])
        self.wait_for(lambda: not any(th.is_alive() for th in state.abandoned))
        time.sleep(0.3)
        self.assertEqual(b.arrived, 0)
        self.assertEqual(state.inflight, [])

    def test_build_hangs_then_busy(self):
        a, state = self.hub(TOKEN1), self.new_state()
        build, go, builds = self.stuck_build()
        hubs = [hub_dict(a, TOKEN1), hub_dict(URL_A, None)]
        t0 = time.monotonic()
        res = self.run_check(state, build, hubs, wait=0.3, clock=Clock(T0))
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertEqual(res, [line(False, "no answer within 0.3 s"), line(False, "no token")])
        res = self.run_check(state, build, hubs, wait=0.3, clock=Clock(T0))
        self.assertEqual(res, [line(False, BUSY), line(False, "no token")])
        self.assertEqual(tp.sync_now(state, build, hubs, wait=0.3, clock=Clock(T0))[0]["error"], BUSY)
        self.assertEqual([(th.name, th.daemon) for th in builds], [("tracker-push-build", True)])
        self.assertEqual((state.hubs, state.inflight), ({}, []))
        go.set()
        builds[0].join(2)
        self.assertFalse(builds[0].is_alive())
        self.assertEqual(a.arrived, 0)   # the abandoned build's result is never sent
        res = self.run_check(state, build, hubs, wait=3, clock=Clock(T0))
        self.assertIs(res[0]["ok"], True)
        self.assertEqual(len(builds), 2)

    def test_busy_after_a_sync_build_hangs(self):
        state, hubs = self.new_state(), [hub_dict(URL_A, TOKEN1)]
        build, _, builds = self.stuck_build()
        res = tp.sync_now(state, build, hubs, wait=0.3, clock=Clock(T0), send=Recorder())
        self.assertEqual(res[0]["error"], "no answer within 0.3 s")
        second = unittest.mock.Mock(side_effect=build_ok)
        res = self.run_check(state, second, hubs, wait=0.3, clock=Clock(T0), send=Recorder())
        self.assertEqual(res, [line(False, BUSY)])
        second.assert_not_called()
        self.assertEqual(len(builds), 1)

    def test_409_after_the_deadline(self):
        rec, state, hubs = Recorder(), self.new_state(), [hub_dict(URL_A, TOKEN1)]
        self.tick(state, hubs, T0, rec)

        def late_409(body):
            if body.get("heartbeat") is True:
                time.sleep(0.5)
                return R409
            return OK200
        rec.answer = late_409
        t0 = time.monotonic()
        res = self.run_check(state, build_ok, hubs, wait=0.3, clock=Clock(T0 + 60), send=rec)
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertEqual(res, [line(False, "no answer within 0.3 s", T0_ISO, tp.utc_iso(T0 + 60))])
        self.assertTrue(tp.join(state, None, 3))
        self.assertEqual(kinds(rec.bodies()), ["full", "heartbeat"])
        e = state.hubs[URL_A]
        self.assertEqual((e.accepted, e.contact, e.error), (None, T0, None))
        self.tick(state, hubs, T0 + 90, rec)
        self.assertEqual(kinds(rec.bodies()), ["full", "heartbeat", "full"])


class CheckNowShared(PushCase):
    def test_busy_when_the_lock_stays_held(self):
        a, state = self.hub(TOKEN1), self.new_state()
        lock = state.entry(a.url, TOKEN1).send_lock
        lock.acquire()
        try:
            t0 = time.monotonic()
            res = self.run_check(state, build_ok, [hub_dict(a, TOKEN1)], wait=0.3, clock=Clock(T0))
            self.assertLess(time.monotonic() - t0, 1.3)
        finally:
            lock.release()
        self.assertEqual(res, [line(False, BUSY)])
        time.sleep(0.3)
        self.assertEqual(a.arrived, 0)

    def test_waits_for_a_tick(self):
        a, state = self.hub(TOKEN1, gated=True), self.new_state()
        hubs = [hub_dict(a, TOKEN1)]
        tick = tp.push_once(state, build_ok, hubs, clock=Clock(T0))
        self.wait_arrived(a, 1)
        out = []
        th = self.start(lambda: out.append(self.run_check(state, build_ok, hubs, wait=3, clock=Clock(T0))))
        time.sleep(0.1)
        self.assertEqual(a.arrived, 1)
        a.gate.set()
        th.join(5)
        self.join_all(tick)
        reqs = a.recorded()
        self.assertEqual([r["code"] for r in reqs], [200, 204])
        self.assertEqual(kinds([r["body"] for r in reqs]), ["full", "heartbeat"])
        self.assertLessEqual(reqs[0]["end"], reqs[1]["start"])
        self.assertEqual(out, [[line(True, tp.CHECK_OK, T0_ISO)]])

    def test_check_and_sync_together(self):
        a, state = self.hub(TOKEN1, gated=True), self.new_state()
        hubs = [hub_dict(a, TOKEN1)]
        self.later(0.3, a.gate.set)
        check, sync = [], []
        ths = [self.start(lambda: check.append(self.run_check(state, build_ok, hubs, wait=3, clock=Clock(T0)))),
               self.start(lambda: sync.append(tp.sync_now(state, build_ok, hubs, wait=3, clock=Clock(T0))))]
        self.join_all(ths)
        reqs = sorted(a.recorded(), key=lambda r: r["start"])
        self.assertEqual(len(reqs), 2)
        self.assertLessEqual(reqs[0]["end"], reqs[1]["start"])
        self.assertEqual(check[0][0]["line"], "reachable, token ok")
        self.assertIs(sync[0][0]["ok"], True)


class ImportIsolation(PushCase):
    def test_child_import(self):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        env["TRACKER_HOME"] = self.tmp
        code = ("import sys, threading, tracker_push; "
                "print(*(m in sys.modules for m in ('tracker_web', 'tracker_snapshot', 'tracker_hub')), "
                "threading.active_count())")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split(), ["False", "False", "False", "1"])


class RefusedForTheMachineId(unittest.TestCase):
    """post() and the body of a 403: one known text becomes a fixed line, nothing else of the answer is used."""

    def answer(self, raw):
        class Answer(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                if self.path == "/api/prove":   # as a hub from before proofs answers a sender on the network
                    self.rfile.read(int(self.headers["Content-Length"]))
                    self.send_response(403)
                    self.send_header("Content-Length", "21")
                    self.end_headers()
                    self.wfile.write(b'{"error":"forbidden"}')
                    return
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(403)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            return tp.post(f"http://127.0.0.1:{srv.server_address[1]}", TOKEN1, {"a": 1})[:2]
        finally:
            srv.shutdown()
            srv.server_close()

    def test_only_the_known_text_changes_the_line(self):
        self.assertEqual(self.answer(b'{"error": "same machine id as this hub"}'),
                         (403, "refused (HTTP 403): this machine has the same machine id as the hub, see README "
                               "Troubleshooting"))
        for raw in (b"", b"{", b"[]", b"5", b'{"error": "run this command"}', b'{"error": ["same"]}', b"\xff",
                    b"[" * 100000, b'{"error": "token bound to another machine"}'):
            self.assertEqual(self.answer(raw), (403, "token refused (HTTP 403)"), raw[:30])


if __name__ == "__main__":
    unittest.main()
