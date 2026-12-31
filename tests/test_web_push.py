"""Tests for the push in the page server (tracker_web.py; phase 2, plan 02-05): push_doc, snapshot(local=False), the
"hubs" key of /api/sessions, POST /api/sync, the push thread in _serve and its join before a restart.
Run: python -m unittest discover -s tests -p "test_web_push.py"

Every test works in temp folders only: TRACKER_HOME, HOME and USERPROFILE point into a temp folder for the whole
module, in every in-process test and in every child process, and CLAUDE_CONFIG_DIR and TRACKER_BACKUP are removed.
Nothing here reads or writes the real ~/.claude or ~/.claude-work. Every hub is a local fake hub on 127.0.0.1 started
by the test, which checks the Bearer token; no test talks to a real hub or to a page server on the default port.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import datetime as dt
import http.client
import http.server
import json
import os
import re
import shutil
import socket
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
import tracker_web  # noqa: E402
import tracker_push as tp  # noqa: E402

T0 = dt.datetime(2026, 11, 29, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
UTC_ISO = r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$"
TOKEN5 = "hub-token-five"
WRONG = "wrong-token-0000"
# the 21 kept fields of a pushed row (D-17), written here, never imported from tracker_snapshot
KEPT = ("kind", "id", "name", "cwd", "state", "start", "end", "marked", "end_reason", "mark", "next", "pending",
        "handoff", "resume", "artifacts", "headless", "host", "cost", "prev", "machine", "profile")


# ---------------------------------------------------------------- fixture helpers (copies, frozen files untouched)

def at(minutes):
    return (T0 + dt.timedelta(minutes=minutes)).isoformat()


def start(sid, m, pid=100, source="startup", cwd=r"C:\p", entry="cli"):
    return {"at": at(m), "event": "start", "session_id": sid, "source": source, "cwd": cwd,
            "pid": pid, "entrypoint": entry}


def end(sid, m, reason="prompt_input_exit", pid=100):
    return {"at": at(m), "event": "end", "session_id": sid, "reason": reason, "pid": pid}


def intent(sid, m, kind, name="n", cwd=None):
    i = {"at": at(m), "session_id": sid, "intent": kind, "name": name}
    if cwd:
        i["cwd"] = cwd
    return i


def publish(url, title, m, **kw):
    r = {"artifact_id": "x", "url": url, "title": title, "version": f"v{m}", "seq": 1, **kw}
    return json.dumps({"type": "user", "timestamp": f"2026-11-29T10:{m:02d}:00.000Z", "toolUseResult": r}) + "\n"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def write_jsonl(file, rows):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def append_jsonl(file, rows):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "a", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def write_json(file, obj):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def write_text(file, text):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        f.write(text)


def read_text(file):
    if not os.path.exists(file):
        return ""
    with open(file, encoding="utf-8") as f:
        return f.read()


def child_env(home, tmp, **extra):
    """os.environ for a child process: TRACKER_HOME = home, HOME = USERPROFILE = tmp, never CLAUDE_CONFIG_DIR or
    TRACKER_BACKUP."""
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "TRACKER_BACKUP")}
    env["TRACKER_HOME"] = home
    env["HOME"] = env["USERPROFILE"] = tmp
    env.update(extra)
    return env


def patch_env(test, home, tmp):
    """This process's os.environ for one test: TRACKER_HOME = home, HOME = USERPROFILE = tmp, no CLAUDE_CONFIG_DIR
    or TRACKER_BACKUP; restored after the test."""
    env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": home, "HOME": tmp, "USERPROFILE": tmp})
    env.start()
    test.addCleanup(env.stop)
    os.environ.pop("CLAUDE_CONFIG_DIR", None)   # patch.dict puts them back
    os.environ.pop("TRACKER_BACKUP", None)


def assert_isolated(test, folder):
    """Before a test acts: every file the tracker would read or write lies inside its own temp folder (D-27)."""
    root = os.path.normcase(os.path.abspath(folder))
    for p in (tracker.default_home(), tracker.machine_path(), tracker.shared_path("tracker-config.json"),
              tracker.path("tracker.log")):
        p = os.path.normcase(os.path.abspath(p))
        test.assertEqual(os.path.commonpath([p, root]), root, p)


_MODULE_ENV = None
_MODULE_TMP = None


def setUpModule():
    global _MODULE_ENV, _MODULE_TMP
    _MODULE_TMP = tempfile.mkdtemp()
    home = os.path.join(_MODULE_TMP, ".claude")
    os.makedirs(home)
    _MODULE_ENV = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": home, "HOME": _MODULE_TMP,
                                                        "USERPROFILE": _MODULE_TMP})
    _MODULE_ENV.start()
    os.environ.pop("CLAUDE_CONFIG_DIR", None)
    os.environ.pop("TRACKER_BACKUP", None)


def tearDownModule():
    _MODULE_ENV.stop()
    shutil.rmtree(_MODULE_TMP, True)


# ---------------------------------------------------------------- the local fake hub and the test client

class FakeHub:
    """A hub on 127.0.0.1 (port 0) that records every request and answers 200 {"ok": true} to the expected Bearer
    token, else 401. status overrides the 200 answer (for 500); gate (an Event, waited at most 10 s) holds every
    answer back. Cleanup opens the gate, then shuts the server down."""

    def __init__(self, token, status=None, gate=None):
        self.token = token
        self.status = status
        self.gate = gate
        self.requests = []
        self.cond = threading.Condition()
        self.arrived = 0
        hub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self):
                # perf_counter, not monotonic: on Windows monotonic ticks every ~16 ms, so an answer and a restart
                # a few ms apart could read as the same time
                t0 = time.perf_counter()
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = 0
                raw = self.rfile.read(n) if n > 0 else b""   # read before any answer (no reset on Windows)
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else None
                except ValueError:
                    body = raw
                if self.path == "/api/prove":   # as a hub from before proofs answers a sender on the network
                    self.send_response(403)
                    self.send_header("Content-Length", "21")
                    self.end_headers()
                    self.wfile.write(b'{"error":"forbidden"}')
                    return
                rec = {"path": self.path, "method": self.command, "auth": self.headers.get("Authorization"),
                       "body": body, "start": t0, "end": None}
                with hub.cond:
                    hub.requests.append(rec)
                    hub.arrived += 1
                    hub.cond.notify_all()
                if hub.gate is not None:
                    hub.gate.wait(10)
                good = rec["auth"] == "Bearer " + hub.token
                code = (hub.status or 200) if good else 401
                data = json.dumps({"ok": 200 <= code < 300}).encode("utf-8")
                with hub.cond:
                    rec["end"] = time.perf_counter()
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass

            do_GET = do_POST = _answer

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def count(self):
        with self.cond:
            return len(self.requests)

    def recorded(self):
        with self.cond:
            return list(self.requests)

    def wait_arrived(self, n, timeout=5):
        deadline = time.monotonic() + timeout
        with self.cond:
            while self.arrived < n:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self.cond.wait(left)
            return True

    def close(self):
        if self.gate is not None:
            self.gate.set()
        self.server.shutdown()
        self.server.server_close()


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # no proxy for 127.0.0.1


def call(method, url, body=None, headers=None, timeout=30):
    """(status, parsed JSON or text); the body of an HTTPError is read too."""
    data = body if body is None or isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers=dict(headers or {}))
    try:
        with OPENER.open(req, timeout=timeout) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
        e.close()
    text = raw.decode("utf-8", "replace")
    try:
        return status, json.loads(text)
    except ValueError:
        return status, text


def poll(fn, deadline):
    """fn() until it is truthy or deadline seconds pass (0.05 s steps); its last value."""
    end_at = time.monotonic() + deadline
    while True:
        v = fn()
        if v or time.monotonic() >= end_at:
            return v
        time.sleep(0.05)


def rows_of(doc):
    return [r["id"] for r in doc["rows"]]


def items_of(snap):
    return [i for g in snap["groups"].values() for i in g]


# ---------------------------------------------------------------- a real page server (child process)

class RealServer(unittest.TestCase):
    """One real `tracker.py serve --no-browser` per test, personal = <tmp>/.claude (TRACKER_HOME)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.personal = os.path.join(self.tmp, ".claude")
        self.proj = os.path.join(self.tmp, "proj-t")
        for d in (self.personal, self.proj):
            os.makedirs(d)
        patch_env(self, self.personal, self.tmp)
        assert_isolated(self, self.tmp)
        write_jsonl(os.path.join(self.personal, "session-events.jsonl"),
                    [start("wp-t1", 0, cwd=self.proj), end("wp-t1", 5)])

    def hub(self, token, **kw):
        h = FakeHub(token, **kw)
        self.addCleanup(h.close)
        return h

    def serve(self, hubs, tokens):
        write_json(os.path.join(self.personal, "tracker-config.json"),
                   {"hubs": [{"url": u} for u in hubs], "diff": {"command": ""}})
        write_json(os.path.join(self.personal, "tracker-machine.json"),
                   {"id": "m-test-5", "label": "office laptop", "timezone": "UTC", "hub_tokens": dict(tokens)})
        port = free_port()
        self.base = f"http://127.0.0.1:{port}"
        proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "tracker.py"), "serve", "--no-browser"],
                                env=child_env(self.personal, self.tmp, TRACKER_PORT=str(port)),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def stop():
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(5)
        self.addCleanup(stop)   # added after the folder's and the hubs' cleanups, so it runs first
        for _ in range(100):
            try:
                with OPENER.open(self.base + "/ping", timeout=1):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            self.fail("the test page server never answered /ping")
        status, html = call("GET", self.base + "/")
        self.assertEqual(status, 200)
        self.html = html
        self.page_token = re.search(r'const TOKEN="([^"]+)"', html).group(1)

    def sessions(self):
        status, text = call("GET", self.base + "/api/sessions")
        self.assertEqual(status, 200)
        return text, json.dumps(text)

    def sync(self):
        return call("POST", self.base + "/api/sync", b"{}", {"X-Tracker-Token": self.page_token})

    def log(self):
        return read_text(os.path.join(self.personal, "tracker.log"))


class TracerPush(RealServer):
    def test_server_pushes_on_start(self):
        hub = self.hub(TOKEN5)
        self.serve([hub.url], {hub.url: TOKEN5})
        poll(lambda: hub.count() >= 1, 20)
        reqs = hub.recorded()
        self.assertEqual(len(reqs), 1, "the server sent no push on start")
        req = reqs[0]
        self.assertEqual((req["method"], req["path"], req["auth"]), ("POST", "/api/push", "Bearer " + TOKEN5))
        body = req["body"]
        self.assertEqual(set(body), {"format", "machine", "version", "sent", "rows"})
        self.assertEqual(body["format"], 1)
        self.assertEqual(body["machine"], {"id": "m-test-5", "label": "office laptop", "timezone": "UTC"})
        self.assertRegex(body["sent"], UTC_ISO)
        self.assertEqual([r["id"] for r in body["rows"]], ["wp-t1"])
        self.assertEqual(body["rows"][0]["group"], "notparked")
        self.assertEqual(len(body["rows"][0]), 24)

        def last_ok():
            snap, _ = self.sessions()
            hubs = snap.get("hubs") or [{}]
            return snap if hubs[0].get("last_ok") else None
        snap = poll(last_ok, 10)
        self.assertTrue(snap, "/api/sessions never showed the hub's last contact")
        hubs = snap["hubs"]
        self.assertEqual(len(hubs), 1)
        self.assertEqual(set(hubs[0]), {"host", "last_ok", "error", "token", "sent"})
        self.assertEqual(hubs[0]["sent"]["count"], 1)
        self.assertEqual(hubs[0]["host"], "127.0.0.1")
        self.assertIsNone(hubs[0]["error"])
        self.assertIs(hubs[0]["token"], True)
        self.assertRegex(hubs[0]["last_ok"], UTC_ISO)
        _, text = self.sessions()
        self.assertNotIn(TOKEN5, text)
        self.assertNotIn(TOKEN5, call("GET", self.base + "/")[1])
        self.assertNotIn("push:", self.log())


# ---------------------------------------------------------------- in-process base

# module state that the other test files also use (one process runs every test file); copied from
# tests/test_web_profiles.py (frozen: copied, never imported)
_T_STATE = ("_alias", "_last_good", "_last_good_by", "_found", "_ask_files", "_ask_text", "_wsl_projects",
            "_profile_projects")
_W_STATE = ("_repos_cache", "_diff_cache", "_page_wsl", "_refused", "_areas_seen", "_push_seen", "_push_wsl")


def _save_state(test, module, names):
    saved = {}
    for n in names:
        if hasattr(module, n):
            v = getattr(module, n)
            saved[n] = (v, dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)

    def restore():
        for n, (obj, content) in saved.items():
            if isinstance(obj, dict):
                obj.clear()
                obj.update(content)
            elif isinstance(obj, list):
                obj[:] = content
            setattr(module, n, obj)
    test.addCleanup(restore)


class InProc(unittest.TestCase):
    """personal = <tmp>/.claude (TRACKER_HOME); projects proj-p, proj-x, proj-y; module state restored after each
    test; a fresh tracker_web.PUSH; no diff command looked up; no WSL read and nothing kept, as in a new server."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.personal = os.path.join(self.tmp, ".claude")
        self.proj_p = os.path.join(self.tmp, "proj-p")
        self.proj_x = os.path.join(self.tmp, "proj-x")
        self.proj_y = os.path.join(self.tmp, "proj-y")
        for d in (self.personal, self.proj_p, self.proj_x, self.proj_y):
            os.makedirs(d)
        patch_env(self, self.personal, self.tmp)
        diff = unittest.mock.patch.object(tracker_web, "diff_installed", return_value=False)
        diff.start()
        self.addCleanup(diff.stop)
        _save_state(self, tracker, _T_STATE)
        _save_state(self, tracker_web, _W_STATE)
        tracker._alias, tracker._last_good = {}, {}
        tracker._last_good_by.clear()
        tracker._found.clear()
        tracker._ask_files.clear()
        tracker._ask_text.clear()
        if isinstance(getattr(tracker_web, "_push_wsl", None), dict):
            tracker_web._push_wsl.clear()
        if isinstance(getattr(tracker_web, "_push_seen", None), dict):
            tracker_web._push_seen.clear()
        tracker_web._page_wsl[0] = 0.0   # stale, as in a new server process
        self.state = tp.PushState()
        p = unittest.mock.patch.object(tracker_web, "PUSH", self.state, create=True)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(tp.join, self.state, None, 5)   # runs after every fake hub's cleanup (added later)
        assert_isolated(self, self.tmp)

    # files
    def config(self, **kw):
        write_json(os.path.join(self.personal, "tracker-config.json"), dict(kw, diff={"command": ""}))

    def machine(self, tokens=None):
        info = {"id": "m-test-5", "label": "office laptop", "timezone": "UTC"}
        if tokens is not None:
            info["hub_tokens"] = dict(tokens)
        write_json(os.path.join(self.personal, "tracker-machine.json"), info)

    def events(self, *rows, home=None):
        append_jsonl(os.path.join(home or self.personal, "session-events.jsonl"), rows)

    def intents(self, *rows, home=None):
        append_jsonl(os.path.join(home or self.personal, "session-intent.jsonl"), rows)

    def comments(self, mapping):
        write_json(os.path.join(self.personal, "tracker-comments.json"), mapping)

    def log(self):
        return read_text(os.path.join(self.personal, "tracker.log"))

    def hub(self, token, **kw):
        h = FakeHub(token, **kw)
        self.addCleanup(h.close)
        return h

    def server(self):
        """An in-process page server on a free port (tracker_web.PORT patched to it, for the Host check)."""
        port = free_port()
        p = unittest.mock.patch.object(tracker_web, "PORT", port)
        p.start()
        self.addCleanup(p.stop)
        srv = tracker_web.Server(("127.0.0.1", port), tracker_web.Handler)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()

        def stop():
            srv.shutdown()
            srv.server_close()
        self.addCleanup(stop)
        self.port = port
        self.base = f"http://127.0.0.1:{port}"
        return self.base

    def post_sync(self, body=b"junk", headers=None):
        h = {"X-Tracker-Token": tracker_web.TOKEN}
        h.update(headers or {})
        h = {k: v for k, v in h.items() if v is not None}
        return call("POST", self.base + "/api/sync", body, h, timeout=30)

    def sessions(self):
        status, snap = call("GET", self.base + "/api/sessions")
        self.assertEqual(status, 200)
        return snap

    def wsl_home(self):
        root = os.path.join(self.tmp, "root")
        wh = os.path.join(root, "home", "u", ".claude")
        os.makedirs(os.path.join(wh, "sessions"))
        os.makedirs(os.path.join(root, "home", "u", "proj"))
        write_json(os.path.join(self.personal, "tracker-wsl.json"), {"distro": "D", "user": "u", "root": root})
        return wh


# ---------------------------------------------------------------- Task 1: push_doc and snapshot(local=False)

class PushDocument(InProc):
    def test_local_false_calls_no_diff_helper(self):
        self.machine()
        self.config()
        self.events(start("wp-s", 0, cwd=self.proj_p), end("wp-s", 5))
        write_json(os.path.join(self.personal, "tracker-legacy.json"), [{"name": "old one", "cwd": self.proj_y}])
        mocks = {n: unittest.mock.Mock(side_effect=AssertionError(n))
                 for n in ("repos_cached", "diff_installed", "diff_command", "diff_warnings", "runs_of")}
        with unittest.mock.patch.multiple(tracker_web, **mocks):
            snap = tracker_web.snapshot(False, True, local=False)
        for n, m in mocks.items():
            self.assertFalse(m.called, n)
        items = items_of(snap)
        self.assertEqual([i["id"] for i in items], ["wp-s"])
        self.assertTrue(snap["legacy"])
        for i in items + snap["legacy"] + snap["batch"]:
            self.assertEqual((i["repos"], i["diff"]), ([], []))
        self.assertEqual(snap["diff_warnings"], [])

    def test_hubs_key_only_when_configured(self):
        self.machine({"http://hub.example:8443": TOKEN5})
        self.config()
        self.assertNotIn("hubs", tracker_web.snapshot())
        self.config(hubs=[])
        self.assertNotIn("hubs", tracker_web.snapshot())
        self.config(hubs=[{"url": "http://office-laptop:47321"}, {"url": "http://hub.example:8443"}])
        snap = tracker_web.snapshot()
        hubs = snap["hubs"]
        self.assertEqual([h["host"] for h in hubs], ["office-laptop", "hub.example"])
        self.assertEqual(hubs[0], {"host": "office-laptop", "last_ok": None, "error": None, "token": False})
        self.assertIs(hubs[1]["token"], True)
        text = json.dumps(snap, default=str)
        for s in (TOKEN5, ":47321", ":8443"):
            self.assertNotIn(s, text)
        self.assertEqual(self.state.inflight, [])

    def fixture(self):
        """One /clear chain wp-a -> wp-b -> wp-c (parked, cost, two artifacts, one comment), a headless session
        wp-h and a legacy row, all in proj-p."""
        self.machine()
        self.config()
        p = self.proj_p
        self.events(start("wp-a", 0, pid=300, cwd=p), end("wp-a", 5, reason="clear", pid=300),
                    start("wp-b", 5, pid=300, source="clear", cwd=p), end("wp-b", 6, reason="clear", pid=300),
                    start("wp-c", 6, pid=300, source="clear", cwd=p), end("wp-c", 20, pid=300),
                    start("wp-h", 30, pid=301, cwd=p, entry="sdk-cli"), end("wp-h", 31, pid=301))
        self.intents(intent("wp-c", 21, "park", name="report five", cwd=p))
        write_json(os.path.join(self.personal, "session-cost", "wp-c.json"), {"cost_usd": 1.5})
        write_text(os.path.join(self.personal, "projects", "p", "wp-c.jsonl"),
                   publish("https://claude.ai/artifact/wp-five-1", "page one", 22)
                   + publish("https://claude.ai/artifact/wp-five-2", "page two", 22))
        self.comments({"wp-c": [{"id": "c1", "at": at(23), "text": "secret note five"}]})
        write_json(os.path.join(self.personal, "tracker-legacy.json"), [{"name": "legacy row five", "cwd": self.tmp}])

    def test_push_doc_rows_follow_the_page_default(self):
        self.fixture()
        doc, digest, problem = tracker_web.push_doc()
        self.assertEqual(problem, "")
        self.assertEqual(rows_of(doc), ["wp-c"])
        everything = [i["id"] for i in items_of(tracker_web.snapshot(True, True))]
        for sid in ("wp-a", "wp-b", "wp-h"):
            self.assertIn(sid, everything)
        item = next(i for i in items_of(tracker_web.snapshot(False, True)) if i["id"] == "wp-c")
        row = doc["rows"][0]
        self.assertEqual(row, dict({k: item[k] for k in KEPT}, group="parked", comments=1, asks=False))
        self.assertEqual(len(row), 24)
        self.assertIs(type(row["comments"]), int)
        self.assertEqual(row["prev"], ["wp-a", "wp-b"])
        self.assertEqual(len(row["artifacts"]), 2)
        self.assertEqual((row["cost"], row["group"], row["name"]), (1.5, "parked", "report five"))
        text = json.dumps(doc, ensure_ascii=False)
        self.assertNotIn("secret note five", text)
        self.assertNotIn("legacy row five", text)
        for r in doc["rows"]:
            self.assertNotIn("repos", r)
            self.assertNotIn("diff", r)

    def test_digest_stable_over_unchanged_fixture(self):
        self.fixture()
        doc1, d1, p1 = tracker_web.push_doc()
        doc2, d2, p2 = tracker_web.push_doc()
        self.assertEqual((p1, p2), ("", ""))
        self.assertEqual(d1, d2)
        self.assertEqual(doc1, doc2)

    def test_push_doc_failure_is_a_problem_logged_once(self):
        self.machine()
        self.config()
        failed = (None, None, "snapshot failed, see tracker.log")

        def lines():
            return [l for l in self.log().splitlines() if "push: snapshot failed" in l]
        with unittest.mock.patch.object(tracker_web, "snapshot", side_effect=RuntimeError("boom")):
            self.assertEqual(tracker_web.push_doc(), failed)
            self.assertEqual(tracker_web.push_doc(), failed)
        self.assertEqual(len(lines()), 1, self.log())
        with unittest.mock.patch.object(tracker_web, "snapshot", side_effect=RuntimeError("other")):
            self.assertEqual(tracker_web.push_doc(), failed)
        self.assertEqual(len(lines()), 2, self.log())
        self.assertEqual(tracker_web.push_doc()[2], "")
        with unittest.mock.patch.object(tracker_web, "snapshot", side_effect=RuntimeError("boom")):
            self.assertEqual(tracker_web.push_doc(), failed)
        self.assertEqual(len(lines()), 3, self.log())


class PushWslRule(InProc):
    """D-35: the push reads WSL only while the page with its WSL box ticked asked within PAGE_WSL_FRESH seconds;
    otherwise it sends the WSL rows kept from the last fresh build (none before the first)."""

    def setUp(self):
        super().setUp()
        self.wh = self.wsl_home()
        self.machine()
        self.config()
        self.events(start("wp-w", 0, cwd=self.proj_p), end("wp-w", 5))
        self.events(start("wp-l1", 10, pid=77, cwd="/home/u/proj"), end("wp-l1", 15, pid=77), home=self.wh)
        p = unittest.mock.patch.object(tracker, "collect", wraps=tracker.collect)
        self.collect = p.start()
        self.addCleanup(p.stop)

    def fresh(self):
        tracker_web._page_wsl[0] = time.time()

    def stale(self):
        tracker_web._page_wsl[0] = time.time() - tracker_web.PAGE_WSL_FRESH - 1

    def build(self):
        self.collect.reset_mock()
        doc, digest, problem = tracker_web.push_doc()
        self.assertEqual(problem, "")
        return doc, digest

    def read_wsl(self):
        calls = self.collect.call_args_list
        self.assertTrue(calls, "the build never called tracker.collect")
        seen = set()
        for c in calls:
            seen.add(bool(c.kwargs["wsl"] if "wsl" in c.kwargs else c.args[1]))
        self.assertEqual(len(seen), 1, calls)
        return seen.pop()

    @staticmethod
    def by_id(doc):
        return {r["id"]: r for r in doc["rows"]}

    def change_wsl(self):
        self.intents(intent("wp-l1", 20, "park", name="linux renamed", cwd="/home/u/proj"), home=self.wh)
        self.events(start("wp-l2", 30, pid=78, cwd="/home/u/proj"), end("wp-l2", 35, pid=78), home=self.wh)

    def test_no_earlier_wsl_read_sends_windows_rows_only(self):
        doc, _ = self.build()
        self.assertEqual(rows_of(doc), ["wp-w"])
        self.assertFalse([r for r in doc["rows"] if r["host"] == "wsl"])
        self.assertIs(self.read_wsl(), False)

    def test_fresh_page_reads_wsl(self):
        self.fresh()
        doc, _ = self.build()
        rows = self.by_id(doc)
        self.assertEqual(set(rows), {"wp-w", "wp-l1"})
        self.assertEqual(rows["wp-l1"]["host"], "wsl")
        self.assertIs(self.read_wsl(), True)
        kept = tracker_web._push_wsl["groups"]
        self.assertIn("wp-l1", [i["id"] for i in kept[rows["wp-l1"]["group"]]])

    def test_stale_page_sends_kept_rows_without_reading_wsl(self):
        self.fresh()
        doc1, d1 = self.build()
        self.stale()
        doc, d = self.build()
        self.assertIs(self.read_wsl(), False)
        self.assertEqual(d, d1)
        self.assertEqual(doc, doc1)
        old_name = self.by_id(doc1)["wp-l1"]["name"]
        self.change_wsl()
        self.stale()
        doc, d = self.build()
        self.assertIs(self.read_wsl(), False)
        rows = self.by_id(doc)
        self.assertEqual(rows["wp-l1"]["name"], old_name)
        self.assertNotIn("wp-l2", rows)
        self.assertEqual(d, d1)

    def test_next_fresh_read_replaces_kept_rows(self):
        self.fresh()
        _, d1 = self.build()
        self.change_wsl()
        self.fresh()
        doc3, d3 = self.build()
        self.assertIs(self.read_wsl(), True)
        rows = self.by_id(doc3)
        self.assertEqual(rows["wp-l1"]["name"], "linux renamed")
        self.assertIn("wp-l2", rows)
        self.assertNotEqual(d3, d1)
        self.stale()
        doc, d = self.build()
        self.assertIs(self.read_wsl(), False)
        self.assertEqual((doc, d), (doc3, d3))
        os.remove(os.path.join(self.personal, "tracker-wsl.json"))
        self.fresh()
        self.assertEqual(rows_of(self.build()[0]), ["wp-w"])
        self.stale()
        self.assertEqual(rows_of(self.build()[0]), ["wp-w"])

    def test_kept_rows_follow_exclude_areas(self):
        areas = [{"name": "linux", "env": "wsl", "folders": ["/home/u/proj"]}]
        self.config(areas=areas)
        self.fresh()
        self.assertIn("wp-l1", self.by_id(self.build()[0]))
        self.config(areas=areas, exclude_areas=["linux"])
        self.stale()
        doc, _ = self.build()
        self.assertIs(self.read_wsl(), False)
        self.assertNotIn("wp-l1", self.by_id(doc))
        self.assertIn("wp-w", self.by_id(doc))
        self.config(areas=areas)
        self.stale()
        self.assertIn("wp-l1", self.by_id(self.build()[0]))


# ---------------------------------------------------------------- Task 2: POST /api/sync and the status while sending

class SyncEndpoint(InProc):
    def setUp(self):
        super().setUp()
        self.events(start("wp-s", 0, cwd=self.proj_p), end("wp-s", 5))
        self.server()

    def test_no_hubs_then_tokenless_then_tokened(self):
        hub = self.hub(TOKEN5)
        self.machine()
        self.config()
        status, body = self.post_sync()
        self.assertEqual(status, 400)
        self.assertEqual(body, {"ok": False, "message": "no hubs configured", "hubs": []})

        self.config(hubs=[{"url": hub.url}])
        status, body = self.post_sync()
        self.assertEqual(status, 200)
        self.assertIs(body["ok"], False)
        self.assertEqual(len(body["hubs"]), 1)
        res = body["hubs"][0]
        self.assertEqual((res["host"], res["ok"], res["error"]), ("127.0.0.1", False, "no token"))
        self.assertRegex(res["at"], UTC_ISO)
        self.assertEqual(hub.count(), 0)
        self.assertEqual(self.sessions()["hubs"],
                         [{"host": "127.0.0.1", "last_ok": None, "error": None, "token": False}])

        self.machine({hub.url: TOKEN5})
        status, body = self.post_sync()
        self.assertEqual(status, 200)
        self.assertIs(body["ok"], True)
        res = body["hubs"][0]
        self.assertIs(res["ok"], True)
        self.assertIs(type(res["status"]), int)
        self.assertEqual(res["status"], 200)
        self.assertRegex(res["at"], UTC_ISO)
        reqs = hub.recorded()
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0]["auth"], "Bearer " + TOKEN5)
        self.assertEqual(rows_of(reqs[0]["body"]), ["wp-s"])

        status, body = self.post_sync()   # nothing changed: the hash is ignored, a second full push
        self.assertEqual((status, body["ok"]), (200, True))
        reqs = hub.recorded()
        self.assertEqual(len(reqs), 2)
        self.assertIn("rows", reqs[1]["body"])
        h = self.sessions()["hubs"][0]
        self.assertRegex(h["last_ok"], UTC_ISO)
        self.assertIsNone(h["error"])
        self.assertIs(h["token"], True)

    def test_order_and_ok_rule(self):
        a = self.hub(TOKEN5)
        b = self.hub(TOKEN5)
        self.machine({a.url: TOKEN5})
        self.config(hubs=[{"url": b.url}, {"url": a.url}])
        status, body = self.post_sync()
        self.assertEqual(status, 200)
        self.assertEqual([(r["ok"], r.get("error")) for r in body["hubs"]], [(False, "no token"), (True, None)])
        self.assertIs(body["ok"], True)
        self.assertEqual(b.count(), 0)
        a.status = 500
        status, body = self.post_sync()
        self.assertEqual(status, 200)
        self.assertEqual(body["hubs"][1]["ok"], False)
        self.assertEqual(body["hubs"][1]["error"], "HTTP 500")
        self.assertIs(body["ok"], False)

    def test_forbidden(self):
        hub = self.hub(TOKEN5)
        self.machine({hub.url: TOKEN5})
        self.config(hubs=[{"url": hub.url}])
        for headers in ({"X-Tracker-Token": None}, {"X-Tracker-Token": "not-the-page-token"},
                        {"Host": f"evil.example:{self.port}"}):
            status, body = self.post_sync(headers=headers)
            self.assertEqual((status, body), (403, {"error": "forbidden"}), headers)
        self.assertEqual(hub.count(), 0)

    def test_an_exception_is_400_and_logged(self):
        hub = self.hub(TOKEN5)
        self.machine({hub.url: TOKEN5})
        self.config(hubs=[{"url": hub.url}])
        with unittest.mock.patch.object(tp, "sync_now", side_effect=RuntimeError("boom")):
            status, body = self.post_sync()
        self.assertEqual(status, 400)
        self.assertEqual(body, {"ok": False, "message": "error, see tracker.log", "hubs": []})
        self.assertEqual(len([l for l in self.log().splitlines() if "boom" in l]), 1, self.log())
        self.assertEqual(hub.count(), 0)


class StatusWhileSending(InProc):
    def test_sessions_answers_while_a_send_holds_the_lock(self):
        self.events(start("wp-s", 0, cwd=self.proj_p), end("wp-s", 5))
        hub = self.hub(TOKEN5, gate=threading.Event())
        self.machine({hub.url: TOKEN5})
        self.config(hubs=[{"url": hub.url}])
        self.server()
        threads = tp.push_once(tracker_web.PUSH, tracker_web.push_doc, tracker.hub_list())
        self.assertTrue(hub.wait_arrived(1))
        self.assertTrue(tracker_web.PUSH.hubs[hub.url].send_lock.locked())
        t0 = time.monotonic()
        snap = self.sessions()
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertEqual(snap["hubs"], [{"host": "127.0.0.1", "last_ok": None, "error": None, "token": True}])
        hub.gate.set()
        for th in threads:
            th.join(10)
        self.assertRegex(self.sessions()["hubs"][0]["last_ok"], UTC_ISO)


class RealServer401(RealServer):
    def test_wrong_token_shown_and_logged_once(self):
        hub = self.hub(TOKEN5)
        self.serve([hub.url], {hub.url: WRONG})
        refused = "token refused (HTTP 401)"

        def shown():
            snap, _ = self.sessions()
            return (snap.get("hubs") or [{}])[0].get("error") == refused
        self.assertTrue(poll(shown, 20), "/api/sessions never showed the refused token")
        answers = []
        for _ in range(2):
            before = hub.count()
            status, body = self.sync()
            self.assertEqual(status, 200)
            self.assertIs(body["ok"], False)
            res = body["hubs"][0]
            self.assertEqual((res["host"], res["ok"], res["error"]), ("127.0.0.1", False, refused))
            self.assertRegex(res["at"], UTC_ISO)
            self.assertGreater(hub.count(), before)
            answers.append(json.dumps(body))
        reqs = hub.recorded()
        self.assertGreaterEqual(len(reqs), 3)
        for r in reqs:
            self.assertEqual(r["auth"], "Bearer " + WRONG)
        log = self.log()
        self.assertEqual(len([l for l in log.splitlines() if f"push: 127.0.0.1: {refused}" in l]), 1, log)
        _, text = self.sessions()
        for where in [log, text] + answers:
            self.assertNotIn(WRONG, where)


# ---------------------------------------------------------------- Task 3: the push thread in _serve and the restart

def push_threads(baseline):
    return [th for th in threading.enumerate()
            if th.is_alive() and th not in baseline and th.name.startswith("tracker-push")]


class ServeLifecycle(InProc):
    """_serve in-process with a stub server: nothing binds a port, pings the default port or opens a page."""

    def setUp(self):
        super().setUp()
        self.order = []
        order = self.order

        def notifier(stop, *a, **kw):
            stop.wait(5)
            order.append("notifier-end")

        for name, value in (("already_running", lambda: False), ("sweep_temp", lambda *a, **kw: None),
                            ("say", lambda *a, **kw: None),
                            ("show_page", unittest.mock.Mock(side_effect=AssertionError("show_page"))),
                            ("restart_self", unittest.mock.Mock(side_effect=AssertionError("restart_self"))),
                            ("notifier", notifier), ("save_sent", lambda state: order.append("save"))):
            p = unittest.mock.patch.object(tracker_web, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.machine()
        self.recorded = []

    def stub(self, serve=None):
        order = self.order

        class Stub:
            def __init__(self, *a):
                order.append("bind")

            def serve_forever(self):
                order.append("serve")
                if serve:
                    serve(self)

            def server_close(self):
                pass
        return Stub

    def run_serve(self, serve=None):
        self.baseline = set(threading.enumerate())
        with unittest.mock.patch.object(tracker_web, "Server", self.stub(serve)):
            return tracker_web._serve(["--no-browser"])

    def no_network(self):
        """The D-25 seam: the only outbound function and the two lower urllib layers fail the test if called."""
        mocks = []
        for target, attr in ((tp, "post"), (urllib.request.OpenerDirector, "open"),
                             (http.client.HTTPConnection, "connect")):
            m = unittest.mock.Mock(side_effect=AssertionError(attr))
            p = unittest.mock.patch.object(target, attr, m)
            p.start()
            self.addCleanup(p.stop)
            mocks.append(m)
        return mocks

    def recorder(self):
        """tracker_push.pusher stand-in: records its thread and args, then waits on the stop event (at most 5 s)."""
        rec = self.recorded

        def pusher(*args):
            th = threading.current_thread()
            rec.append({"name": th.name, "daemon": th.daemon, "args": args, "thread": th})
            args[0].wait(5)
        p = unittest.mock.patch.object(tp, "pusher", pusher)
        p.start()
        self.addCleanup(p.stop)

    def join_recorder(self, raises=None):
        calls, order = [], self.order

        def join(*args):
            order.append("push-join")
            calls.append(args)
            if raises:
                raise raises
            return True
        p = unittest.mock.patch.object(tp, "join", join)
        p.start()
        self.addCleanup(p.stop)
        return calls

    def restart_on_serve(self, stub):
        stub.restart = True

    def expected(self, *steps):
        """The order list: the notifier runs only on Windows."""
        return [s for s in steps if os.name == "nt" or s != "notifier-end"]

    def check_no_thread_no_call(self):
        mocks = self.no_network()
        seen = []
        self.assertEqual(self.run_serve(lambda stub: seen.append(push_threads(self.baseline))), 0)
        self.assertEqual(seen, [[]])
        self.assertEqual(push_threads(self.baseline), [])
        for m in mocks:
            self.assertFalse(m.called)

    def test_no_hubs_no_thread_no_call(self):
        self.config()
        self.check_no_thread_no_call()
        self.config(hubs=[])
        self.check_no_thread_no_call()

    def test_tokenless_hub_no_thread_no_call(self):
        self.config(hubs=[{"url": "http://office-laptop:47321"}])
        self.machine()
        self.check_no_thread_no_call()

    def test_tokened_hub_starts_the_push_thread(self):
        self.config(hubs=[{"url": "http://127.0.0.1:9"}])
        self.machine({"http://127.0.0.1:9": TOKEN5})
        mocks = self.no_network()
        self.recorder()
        self.assertEqual(self.run_serve(), 0)
        self.assertEqual(len(self.recorded), 1)
        rec = self.recorded[0]
        rec["thread"].join(5)
        self.assertEqual((rec["name"], rec["daemon"]), ("tracker-push", True))
        args = rec["args"]
        self.assertIs(args[1], tracker_web.PUSH)
        self.assertIs(args[1], self.state)
        self.assertEqual(len(args), 4)   # (stop, state, build, hubs): one config read per tick (review-2 #2)
        self.assertTrue(callable(args[2]) and callable(args[3]))
        self.assertIsInstance(args[0], threading.Event)
        self.assertTrue(args[0].is_set())
        for m in mocks:
            self.assertFalse(m.called)

    def test_unreadable_config_keeps_the_push_state(self):
        """review-1 #3: a tick that finds tracker-config.json half-written or blank (an editor mid-save) neither
        sends nor prunes, so no hub loses its accepted hash and contact, and no second full push follows."""
        url = "http://127.0.0.1:9"
        self.config(hubs=[{"url": url}])
        self.machine({url: TOKEN5})
        self.no_network()
        self.recorder()
        self.assertEqual(self.run_serve(), 0)
        self.recorded[0]["thread"].join(5)
        hubs_fn = self.recorded[0]["args"][3]   # the hub list callable the server hands to the push thread
        state, sent = tp.PushState(), []

        def send(u, token, body):
            sent.append(u)
            return 200, None, ""

        def tick(now):
            for th in tp.push_once(state, lambda: ({"format": 1, "machine": {}}, "d" * 64, ""), hubs_fn(),
                                   clock=lambda: now, send=send):
                th.join(5)
        tick(1000.0)
        self.assertEqual(sent, [url])
        with open(os.path.join(self.personal, "tracker-machine.json"), encoding="utf-8") as f:
            # the server start moved the hub list into tracker-machine.json (CFG-03)
            self.assertEqual(json.load(f).get("hubs"), [{"url": url}])
        cfg = os.path.join(self.personal, "tracker-config.json")
        for broken in ('{"hubs": [{"url": "http://127.0', "", "  \n"):
            with open(cfg, "w", encoding="utf-8") as f:
                f.write(broken)
            tick(1010.0)
            self.assertIn(url, state.hubs, repr(broken))
            self.assertEqual((state.hubs[url].accepted, state.hubs[url].contact), ("d" * 64, 1000.0), repr(broken))
        self.config(hubs=[{"url": url}])
        tick(1020.0)
        self.assertEqual(sent, [url])   # unchanged snapshot, recent contact: nothing sent again
        # the hub list lives in tracker-machine.json now: a config write no longer removes it (D-35)
        ok, msg = tracker.set_connection("hubs", [])
        self.assertTrue(ok, msg)
        tick(1030.0)
        self.assertNotIn(url, state.hubs)   # a config read fine with the hub removed still prunes

    def test_missing_config_keeps_the_push_state(self):
        """review-2 #3: a tick that finds tracker-config.json missing (an editor that saves by delete + rename) sends
        nothing and prunes nothing, and logs the problem once, not on every tick."""
        url = "http://127.0.0.1:9"
        self.config(hubs=[{"url": url}])
        self.machine({url: TOKEN5})
        self.no_network()
        self.recorder()
        self.assertEqual(self.run_serve(), 0)
        self.recorded[0]["thread"].join(5)
        hubs_fn = self.recorded[0]["args"][3]
        state, sent = tp.PushState(), []

        def send(u, token, body):
            sent.append(u)
            return 200, None, ""

        def tick(now):
            for th in tp.push_once(state, lambda: ({"format": 1, "machine": {}}, "d" * 64, ""), hubs_fn(),
                                   clock=lambda: now, send=send):
                th.join(5)
        tick(1000.0)
        self.assertEqual(sent, [url])
        os.remove(os.path.join(self.personal, "tracker-config.json"))
        for now in (1010.0, 1020.0):
            tick(now)
            self.assertIn(url, state.hubs)
            self.assertEqual((state.hubs[url].accepted, state.hubs[url].contact), ("d" * 64, 1000.0))
        self.assertEqual(sent, [url])
        self.assertEqual(len([l for l in self.log().splitlines() if "tracker-config.json is missing" in l]), 1,
                         self.log())

    def config_gap(self):
        """From the build's snapshot() on, tracker-config.json is gone: the gap of a delete + rename save that falls
        after the send read the hub list."""
        cfg, real = os.path.join(self.personal, "tracker-config.json"), tracker_web.snapshot

        def snapshot(*a, **kw):
            if os.path.exists(cfg):
                os.remove(cfg)
            return real(*a, **kw)
        p = unittest.mock.patch.object(tracker_web, "snapshot", snapshot)
        p.start()
        self.addCleanup(p.stop)

    def excluded_fixture(self):
        hub = self.hub(TOKEN5)
        self.config(areas=[{"name": "personal", "env": "windows", "folders": [self.proj_x]}],
                    exclude_areas=["personal"], hubs=[{"url": hub.url}])
        self.machine({hub.url: TOKEN5})
        self.events(start("wp-x", 0, cwd=self.proj_x), end("wp-x", 5),
                    start("wp-y", 10, cwd=self.proj_y), end("wp-y", 15))
        return hub

    def test_tick_config_gap_keeps_exclude_areas(self):
        """review-2 #2: the tick's hub list and the areas + exclude_areas its rows are filtered by come from one read,
        so a delete + rename save between reads never sends an excluded area's rows."""
        hub = self.excluded_fixture()
        self.recorder()
        self.assertEqual(self.run_serve(), 0)
        self.recorded[0]["thread"].join(5)
        build_fn, hubs_fn = self.recorded[0]["args"][2], self.recorded[0]["args"][3]
        hubs = hubs_fn()
        self.config_gap()
        for th in tp.push_once(tp.PushState(), build_fn, hubs):
            th.join(10)
        bodies = [r["body"] for r in hub.recorded()]
        self.assertEqual([rows_of(b) for b in bodies], [["wp-y"]])

    def test_sync_config_gap_keeps_exclude_areas(self):
        """review-2 #2 for Sync now: one read gives the hub list and the exclusion."""
        hub = self.excluded_fixture()
        self.server()
        self.config_gap()
        status, body = self.post_sync()
        self.assertEqual(status, 200, body)
        self.assertEqual([rows_of(r["body"]) for r in hub.recorded()], [["wp-y"]])

    def test_a_failing_push_start_never_stops_the_server(self):
        with unittest.mock.patch.object(tracker, "hub_list", side_effect=RuntimeError("boom")):
            self.assertEqual(self.run_serve(), 0)
        self.assertIn("serve", self.order)
        self.assertIn("push thread not started", self.log())
        self.assertIn("boom", self.log())

    def tokened_restart(self, raises=None):
        self.config(hubs=[{"url": "http://127.0.0.1:9"}])
        self.machine({"http://127.0.0.1:9": TOKEN5})
        self.recorder()
        calls = self.join_recorder(raises)
        order = self.order
        p = unittest.mock.patch.object(tracker_web, "restart_self", lambda: order.append("restart") or True)
        p.start()
        self.addCleanup(p.stop)
        p = unittest.mock.patch.object(tp, "PUSH_JOIN", 7)
        p.start()
        self.addCleanup(p.stop)
        self.assertEqual(self.run_serve(self.restart_on_serve), 0)
        for rec in self.recorded:
            rec["thread"].join(5)
        return calls

    def test_restart_order(self):
        calls = self.tokened_restart()
        self.assertEqual(self.order, self.expected("bind", "serve", "notifier-end", "push-join", "save", "restart"))
        self.assertEqual(len(calls), 1)
        state, thread, timeout = calls[0]
        self.assertIs(state, tracker_web.PUSH)
        self.assertEqual(thread.name, "tracker-push")
        self.assertIs(thread, self.recorded[0]["thread"])
        self.assertEqual(timeout, 7)

    def test_join_raising_still_saves_and_restarts(self):
        self.tokened_restart(RuntimeError("join boom"))
        self.assertEqual(self.order, self.expected("bind", "serve", "notifier-end", "push-join", "save", "restart"))
        self.assertIn("join boom", self.log())

    def test_restart_without_push_thread_still_joins(self):
        self.config()
        calls = self.join_recorder()
        order = self.order
        with unittest.mock.patch.object(tracker_web, "restart_self", lambda: order.append("restart") or True), \
                unittest.mock.patch.object(tp, "PUSH_JOIN", 7):
            self.assertEqual(self.run_serve(self.restart_on_serve), 0)
        self.assertEqual(calls, [(tracker_web.PUSH, None, 7)])
        self.assertEqual(self.order, self.expected("bind", "serve", "notifier-end", "push-join", "save", "restart"))

    def saved_after(self, restart):
        hub, _ = self.gated_hub_serve(0.3, restart)
        for th_ in self.push_threads:
            th_.join(5)
        tracker.index_open()
        self.addCleanup(tracker.index_close)
        return tracker._store.sent_load(tp._record_key(hub.url, TOKEN5))

    def test_a_send_in_flight_at_stop_is_saved(self):
        self.assertTrue(self.saved_after(False))

    def test_a_send_in_flight_at_restart_is_saved(self):
        self.assertTrue(self.saved_after(True))

    def test_stop_says_it_waits_for_a_send(self):
        said = []
        with unittest.mock.patch.object(tracker_web, "say", said.append):
            self.gated_hub_serve(0.3, False)
        self.assertIn("Sends to the hub are finishing", "\n".join(said))

    def test_a_second_ctrl_c_while_waiting_still_closes_the_index(self):
        closed = []
        real = tracker.index_close
        with unittest.mock.patch.object(tp, "join", side_effect=KeyboardInterrupt), \
                unittest.mock.patch.object(tracker, "index_close", lambda: (closed.append(1), real())):
            self.assertEqual(self.run_serve(), 0)
        self.assertEqual(closed, [1])

    def gated_hub_serve(self, open_after, restart=True):
        """A real pusher and post to a gated fake hub; serve_forever returns once the start push has arrived."""
        self.events(start("wp-s", 0, cwd=self.proj_p), end("wp-s", 5))
        hub = self.hub(TOKEN5, gate=threading.Event())
        self.machine({hub.url: TOKEN5})
        self.config(hubs=[{"url": hub.url}])
        times = {}

        def serve(stub):
            self.assertTrue(hub.wait_arrived(1, 10))
            if open_after is not None:
                timer = threading.Timer(open_after, hub.gate.set)
                self.addCleanup(timer.cancel)
                timer.start()
            self.push_threads = [x for x in threading.enumerate() if x.name.startswith("tracker-push")]
            stub.restart = restart
            times["served"] = time.perf_counter()

        def restarted():
            times["restart"] = time.perf_counter()
            return True
        with unittest.mock.patch.object(tracker_web, "restart_self", restarted):
            self.assertEqual(self.run_serve(serve), 0)
        return hub, times

    def test_in_flight_send_ends_before_restart(self):
        hub, times = self.gated_hub_serve(0.3)
        reqs = hub.recorded()
        self.assertEqual(len(reqs), 1)
        self.assertIsNotNone(reqs[0]["end"])
        self.assertLess(reqs[0]["end"], times["restart"])
        self.assertIsNotNone(tracker_web.PUSH.hubs[hub.url].accepted)

    def test_restart_not_stalled_by_a_silent_hub(self):
        with unittest.mock.patch.object(tp, "PUSH_JOIN", 0.5):
            hub, times = self.gated_hub_serve(None)
        self.assertLess(times["restart"] - times["served"], 1.5)
        self.assertFalse(hub.gate.is_set())


class ExcludeEndToEnd(InProc):
    def test_changing_an_excluded_row_sends_nothing(self):
        hub = self.hub(TOKEN5)
        self.config(areas=[{"name": "personal", "env": "windows", "folders": [self.proj_x]}],
                    exclude_areas=["personal"], hubs=[{"url": hub.url}])
        self.machine({hub.url: TOKEN5})
        self.events(start("wp-x", 0, cwd=self.proj_x), end("wp-x", 5),
                    start("wp-y", 10, cwd=self.proj_y), end("wp-y", 15))
        now = [1_000_000.0]

        def tick():
            for th in tp.push_once(tracker_web.PUSH, tracker_web.push_doc, tracker.hub_list(), clock=lambda: now[0]):
                th.join(10)

        tick()
        reqs = hub.recorded()
        self.assertEqual(len(reqs), 1)
        rows = reqs[0]["body"]["rows"]
        self.assertIn("wp-y", [r["id"] for r in rows])
        self.assertNotIn("wp-x", [r["id"] for r in rows])
        self.assertNotIn(self.proj_x, [r["cwd"] for r in rows])
        self.assertIn("wp-x", [i["id"] for i in items_of(tracker_web.snapshot(False, True))])

        self.intents(intent("wp-x", 20, "park", name="excluded renamed", cwd=self.proj_x))
        self.comments({"wp-x": [{"id": "c1", "at": at(21), "text": "a note"}]})
        now[0] += 30
        tick()
        self.assertEqual(hub.count(), 1)

        self.intents(intent("wp-y", 22, "park", name="kept renamed", cwd=self.proj_y))
        now[0] += 30
        tick()
        reqs = hub.recorded()
        self.assertEqual(len(reqs), 2)
        rows = {r["id"]: r for r in reqs[-1]["body"]["rows"]}
        self.assertEqual(rows["wp-y"]["name"], "kept renamed")
        self.assertNotIn("wp-x", rows)


class DocString(unittest.TestCase):
    def test_docstring_names_the_push(self):
        for phrase in ("tracker_push.post", "/api/sync", "no push thread"):
            self.assertIn(phrase, tracker_web.__doc__)


if __name__ == "__main__":
    unittest.main()
