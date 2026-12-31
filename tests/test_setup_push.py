"""Tests for plan 04.1-03 (SETUP-03, SETUP-05): Join hub's reachability probe (probe_hub) and the per-token answer the
push thread saw (token_answer, HubEntry.refused_at), both in tracker_push.py.
Run: python -m unittest discover -s tests -p "test_setup_push.py"

Every server listens on 127.0.0.1 only (port 0 or a free port, never 0.0.0.0 or 47321). Each test's TRACKER_HOME is
its own temp folder and CLAUDE_CONFIG_DIR is removed; a test that starts a tracker page server also points HOME and
USERPROFILE there and removes TRACKER_BACKUP. "Not reachable" is tested by patching the transport, never with a
closed port (on some machines a closed local port times out instead of being refused). Tokens are made up.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import http.server
import json
import os
import shutil
import socket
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
import tracker_web  # noqa: E402
import tracker_push as tp  # noqa: E402
import tracker_hub as th  # noqa: E402

# copied from tests/test_push.py
T0 = 1797148800.0                      # 2026-12-13 08:00:00 UTC
DIGEST = "a" * 64
TOKEN1 = "hub-token-one"
TOKEN2 = "hub-token-two"
URL_A = "http://hub-a.example:47321"


def make_doc(rows=None):   # copied from tests/test_push.py
    return {"format": 1, "machine": {"id": "m-1", "label": "office laptop", "timezone": "UTC"},
            "version": "v0.0.0+test",
            "rows": [{"kind": "session", "id": "s-1", "name": "Wörk"}] if rows is None else rows}


class Clock:   # copied from tests/test_push.py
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


class Recorder:   # copied from tests/test_push.py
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


class FakeHub:   # copied from tests/test_push.py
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


def hub_dict(h, token=None):   # copied from tests/test_push.py
    """The hub-list entry for a FakeHub (or a plain URL), as t.hub_list() would give it."""
    url = h if isinstance(h, str) else h.url
    return {"url": url, "host": "127.0.0.1", "token": token}


class PushCase(unittest.TestCase):   # copied from tests/test_push.py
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
        for th_ in self.threads:
            th_.join(5)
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
        th_ = threading.Thread(target=target, args=args, kwargs=kw, daemon=True)
        self.threads.append(th_)
        th_.start()
        return th_

    def join_all(self, threads):
        for th_ in threads:
            th_.join(5)
            self.assertFalse(th_.is_alive())

    def log_lines(self, needle=""):
        try:
            with open(os.path.join(self.tmp, "tracker.log"), encoding="utf-8") as f:
                return [l for l in f if needle in l]
        except OSError:
            return []


def free_port():   # copied from tests/test_web_hub.py
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def probe(*args, **kw):
    """tp.probe_hub, or None before it exists (a test then fails on its assertion, not with AttributeError)."""
    fn = getattr(tp, "probe_hub", None)
    return None if fn is None else fn(*args, **kw)


def answer(*args, **kw):
    """tp.token_answer, or None before it exists."""
    fn = getattr(tp, "token_answer", None)
    return None if fn is None else fn(*args, **kw)


def log_text():
    """The text of this test's tracker.log ("" when absent)."""
    try:
        with open(tracker.path("tracker.log"), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def read_bytes(file):
    with open(file, "rb") as f:
        return f.read()


class ServerCase(PushCase):
    """PushCase plus a real tracker page server on 127.0.0.1 (hub mode on or off) with its own th.Hub()."""

    def setUp(self):
        super().setUp()
        os.environ["HOME"] = self.tmp   # PushCase's env patch restores all of these at teardown
        os.environ["USERPROFILE"] = self.tmp
        os.environ.pop("TRACKER_BACKUP", None)
        root = os.path.normcase(os.path.abspath(self.tmp))
        for p in (tracker.default_home(), tracker.machine_path(), tracker.shared_path("tracker-config.json"),
                  tracker.path("tracker.log"), th.hub_path(), th.store_path()):
            p = os.path.normcase(os.path.abspath(p))
            self.assertEqual(os.path.commonpath([p, root]), root, p)

    def patch(self, target, name, value):   # as HubCase.patch in tests/test_web_hub.py
        p = unittest.mock.patch.object(target, name, value, create=True)
        p.start()
        self.addCleanup(p.stop)
        return p

    def tracker_server(self, hub_on):
        """Start a page server on a free 127.0.0.1 port; returns its base URL."""
        with open(tracker.machine_path(), "w", encoding="utf-8") as f:
            json.dump({"id": "m-hub-1", "label": "home desktop", "timezone": "UTC"}, f)
        self.hub_obj = th.Hub()
        port = free_port()
        self.patch(tracker_web, "HUB_ON", hub_on)
        self.patch(tracker_web, "HUB", self.hub_obj)
        self.patch(tracker_web, "PORT", port)
        srv = tracker_web.Server(("127.0.0.1", port), tracker_web.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def stop():
            srv.shutdown()
            srv.server_close()
        self.addCleanup(stop)
        return f"http://127.0.0.1:{port}"


class Tracer(ServerCase):
    def test_probe_reaches_a_real_hub(self):
        token, problem = th.add_machine("office laptop")
        self.assertEqual(problem, "")
        hub_bytes = read_bytes(th.hub_path())
        base = self.tracker_server(True)
        seen = unittest.mock.Mock(wraps=self.hub_obj.authorize)
        self.hub_obj.authorize = seen
        result = probe(base)
        self.assertEqual(result, (True, "reachable"))
        self.assertEqual(seen.call_count, 1)
        auth = seen.call_args[0][0]
        self.assertTrue(auth.startswith("Bearer "))
        sent = auth[len("Bearer "):]
        self.assertGreaterEqual(len(sent), 43)
        self.assertNotEqual(sent, token)
        self.assertNotIn(sent, result[1])
        self.assertNotIn(sent, log_text())
        self.assertFalse(os.path.exists(tracker.shared_path("tracker-config.json")))
        self.assertEqual(read_bytes(th.hub_path()), hub_bytes)

    def test_refused_connection_is_not_reachable(self):
        err = urllib.error.URLError(ConnectionRefusedError(10061, "refused"))
        started = time.monotonic()
        with unittest.mock.patch.object(urllib.request.OpenerDirector, "open",
                                        unittest.mock.Mock(side_effect=err)) as op:
            result = probe("http://127.0.0.1:1")
        self.assertEqual(result, (False, "not reachable"))
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(op.call_count, 1)
        self.assertFalse(os.path.exists(tracker.shared_path("tracker-config.json")))


class DocString(unittest.TestCase):
    def test_names_the_probe(self):
        self.assertIn("probe_hub", tp.__doc__)


class ProbeAnswers(ServerCase):
    def test_other_answers(self):
        for status in (200, 403, 404, 500):
            hub = self.hub(TOKEN1, status=status)
            self.assertEqual(probe(hub.url), (False, f"answers HTTP {status}, not as a tracker hub"))
            sent = hub.recorded()
            self.assertEqual(len(sent), 1)
            self.assertEqual((sent[0]["method"], sent[0]["path"], sent[0]["body"]), ("POST", "/api/push", {}))

    def test_tracker_not_in_hub_mode(self):
        base = self.tracker_server(False)
        self.assertEqual(probe(base), (False, "answers HTTP 403, not as a tracker hub"))

    def test_redirect_not_followed(self):
        other = self.hub(TOKEN1)
        hub = self.hub(TOKEN1, status=302, location=other.url + "/api/push")
        self.assertEqual(probe(hub.url), (False, "answers HTTP 302, not as a tracker hub"))
        time.sleep(0.1)
        self.assertEqual(other.arrived, 0)

    def test_no_proxy(self):
        hub, proxy = self.hub(TOKEN1), self.hub(TOKEN1)
        with unittest.mock.patch.dict(os.environ, {"HTTP_PROXY": proxy.url, "http_proxy": proxy.url}):
            os.environ.pop("NO_PROXY", None)
            os.environ.pop("no_proxy", None)
            self.assertEqual(probe(hub.url), (True, "reachable"))
        self.assertEqual(len(hub.recorded()), 1)
        self.assertEqual(proxy.arrived, 0)

    def test_timeout(self):
        hub = self.hub(TOKEN1, gated=True)
        started = time.monotonic()
        self.assertEqual(probe(hub.url, timeout=0.5), (False, "not reachable"))
        self.assertLess(time.monotonic() - started, 3)
        started = time.monotonic()
        with unittest.mock.patch.object(tp, "PROBE_TIMEOUT", 0.5):
            self.assertEqual(probe(hub.url), (False, "not reachable"))
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(tp.PROBE_TIMEOUT, 5)

    def test_throwaway_token(self):
        hub = self.hub(TOKEN1)   # answers 200 only to TOKEN1
        with open(tracker.machine_path(), "w", encoding="utf-8") as f:
            json.dump({"id": "m-send-1", "label": "office laptop", "timezone": "UTC",
                       "hub_tokens": {hub.url: TOKEN1}}, f)
        log_before = log_text()
        self.assertEqual(probe(hub.url), (True, "reachable"))
        self.assertEqual(probe(hub.url), (True, "reachable"))
        sent = hub.recorded()
        self.assertEqual(len(sent), 2)
        tokens = []
        for r in sent:
            self.assertTrue(r["auth"].startswith("Bearer "))
            tokens.append(r["auth"][len("Bearer "):])
        a, b = tokens
        self.assertNotEqual(a, b)
        for x in (a, b):
            self.assertNotEqual(x, TOKEN1)
            self.assertGreaterEqual(len(x), 43)
        self.assertEqual(log_text(), log_before)

    def test_never_raises(self):
        with unittest.mock.patch.object(urllib.request.OpenerDirector, "open",
                                        unittest.mock.Mock(side_effect=AssertionError)) as op:
            for url in (None, "", "ftp://x", 42):
                self.assertEqual(probe(url), (False, "not reachable"))
            op.assert_not_called()
        with unittest.mock.patch.object(tp, "post", unittest.mock.Mock(side_effect=RuntimeError("boom"))):
            self.assertEqual(probe("http://127.0.0.1:1"), (False, "not reachable"))


def entry_field(state, url):
    return getattr(state.hubs[url], "refused_at", "missing")


class TokenAnswer(PushCase):
    def tick(self, state, hubs, now, send=None):
        threads = tp.push_once(state, lambda: (make_doc(), DIGEST, ""), hubs, clock=Clock(now), send=send)
        self.join_all(threads)

    def test_refused_then_accepted(self):
        hub = self.hub("other-token")   # answers 401 to TOKEN1
        state = self.new_state()
        hubs = [hub_dict(hub, TOKEN1)]
        self.tick(state, hubs, T0)
        self.assertEqual(entry_field(state, hub.url), T0)
        self.assertEqual(answer(state, hub.url, TOKEN1), {"accepted": False, "refused_at": T0})
        self.tick(state, hubs, T0 + 60)
        self.assertEqual(entry_field(state, hub.url), T0 + 60)
        self.assertEqual(answer(state, hub.url, TOKEN1), {"accepted": False, "refused_at": T0 + 60})
        hub.token = TOKEN1   # the hub accepted the code
        self.tick(state, hubs, T0 + 90)
        self.assertEqual(answer(state, hub.url, TOKEN1), {"accepted": True, "refused_at": None})
        self.assertIsNone(entry_field(state, hub.url))

    def test_other_failures_keep_refused_at(self):
        rec = Recorder((401, "token refused (HTTP 401)", "HTTPError 401"))
        state = self.new_state()
        hubs = [hub_dict(URL_A, TOKEN1)]
        self.tick(state, hubs, T0, rec)
        for result in ((None, "not reachable", ""), (500, "HTTP 500", ""), (403, "token refused (HTTP 403)", "")):
            rec.answer = result
            self.tick(state, hubs, T0 + 30, rec)
            self.assertEqual(answer(state, URL_A, TOKEN1), {"accepted": False, "refused_at": T0})

    def test_new_token_forgets(self):
        rec = Recorder()
        state = self.new_state()
        self.tick(state, [hub_dict(URL_A, TOKEN1)], T0, rec)
        self.assertEqual(answer(state, URL_A, TOKEN1), {"accepted": True, "refused_at": None})
        self.assertEqual(answer(state, URL_A, TOKEN2), {"accepted": False, "refused_at": None})
        rec = Recorder((401, "token refused (HTTP 401)", "HTTPError 401"))
        state = self.new_state()
        self.tick(state, [hub_dict(URL_A, TOKEN1)], T0, rec)
        self.assertEqual(entry_field(state, URL_A), T0)
        rec.answer = (None, "not reachable", "")
        self.tick(state, [hub_dict(URL_A, TOKEN2)], T0 + 30, rec)
        self.assertIsNone(entry_field(state, URL_A))
        self.assertEqual(answer(state, URL_A, TOKEN2), {"accepted": False, "refused_at": None})

    def test_unknown_url_creates_nothing(self):
        state = self.new_state()
        self.assertEqual(answer(state, URL_A, TOKEN1), {"accepted": False, "refused_at": None})
        self.assertNotIn(URL_A, state.hubs)

    def test_no_send_lock(self):
        rec = Recorder((401, "token refused (HTTP 401)", "HTTPError 401"))
        state = self.new_state()
        self.tick(state, [hub_dict(URL_A, TOKEN1)], T0, rec)
        lock = state.hubs[URL_A].send_lock
        self.assertTrue(lock.acquire(blocking=False))
        try:
            box = []
            th_ = self.start(lambda: box.append(answer(state, URL_A, TOKEN1)))
            th_.join(1)
            self.assertFalse(th_.is_alive())
            self.assertEqual(box, [{"accepted": False, "refused_at": T0}])
        finally:
            lock.release()

    def test_check_connection_counts(self):
        rec = Recorder((401, "token refused (HTTP 401)", "HTTPError 401"))
        state = self.new_state()
        hubs = [hub_dict(URL_A, TOKEN1)]
        build = lambda: (make_doc(), DIGEST, "")
        tp.check_now(state, build, hubs, clock=Clock(T0), send=rec)
        self.assertEqual(answer(state, URL_A, TOKEN1), {"accepted": False, "refused_at": T0})
        rec.answer = (200, None, "")
        tp.check_now(state, build, hubs, clock=Clock(T0 + 30), send=rec)
        self.assertEqual(answer(state, URL_A, TOKEN1), {"accepted": True, "refused_at": None})

    def test_status_keys_of_a_failed_send(self):
        rec = Recorder((401, "token refused (HTTP 401)", "HTTPError 401"))
        state = self.new_state()
        hubs = [hub_dict(URL_A, TOKEN1)]
        self.tick(state, hubs, T0, rec)
        status = tp.hub_status(state, hubs)
        self.assertEqual(len(status), 1)
        self.assertEqual(set(status[0]), {"host", "last_ok", "error", "token", "waiting"})   # counts after a failure
        self.assertNotIn(TOKEN1, "".join(self.log_lines()))


if __name__ == "__main__":
    unittest.main()
