"""Tests for plan 04.1-06 (SETUP-03, SETUP-05, SETUP-06, SETUP-07, SETUP-09): the sender side of Hub setup in the page
server: POST /api/hub/join (a pairing code made here, or a join code made by the hub), POST /api/hub/leave,
POST /api/setup-choice, the push thread started late, the pending join's upkeep and the first-run flag.
Run: python -m unittest discover -s tests -p "test_web_setup_join.py"

Every test runs in its own temp TRACKER_HOME with HOME and USERPROFILE beside it, CLAUDE_CONFIG_DIR and TRACKER_BACKUP
removed; the host name is patched to office-laptop, and tracker.firewall_line and tracker_web.restart_self are patched
(no PowerShell, no child process). Every server listens on a free 127.0.0.1 port; every hub is a fake on 127.0.0.1 or
a patched tp.post / tp.probe_hub / tp.pusher; the one child process is the hub of BothDirections, in its own home on
127.0.0.1. Tokens and codes are never put into a failure message.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import http.client
import http.server
import io
import json
import os
import re
import secrets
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
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot
import tracker_web  # noqa: E402
import tracker_push as tp  # noqa: E402
import tracker_hub as th  # noqa: E402

NET = "192.0.2.10"           # a documentation address: what a network client looks like to the gate
SEND_ID = "m-send-1"         # this machine, the sender
HOST = "office-laptop"
FORBIDDEN = {"error": "forbidden"}
BAD_BODY = {"error": "bad body"}
JOIN_KEYS = {"ok", "code", "host", "address", "valid_until", "message"}
JOINED_KEYS = {"ok", "host", "address", "message"}
HUB_ENTRY_KEYS = {"address", "host", "state", "last_ok", "error", "valid_until"}
ISO = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")
REAL_SERVER = tracker_web.Server
REAL_PROBE = tp.probe_hub
U = "http://office-laptop:47999"
V = "http://home-desktop:47999"
BAD_ADDRESS = "Not a hub address: type the computer name that Hub setup on the hub shows, or http://<name>:<port>."
NO_MACHINE = ("This machine has no usable tracker-machine.json: restart the page server (Settings > Server > Restart server), "
              "then try again.")


def NOT_USABLE(host, line):
    return (f"Cannot use {host} as a hub ({line}): check the name, that Hub setup on that machine says it is a hub, "
            "and run the check it shows. Nothing was stored.")


def JOINED(host):
    return (f"Sending to {host}: this machine's sessions are on its /all now and are sent every {tp.PUSH_EVERY} "
            "seconds.")


# ---------------------------------------------------------------- fixture helpers (copies, frozen files untouched)

def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def write_json(file, obj):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def read_text(file):
    if not os.path.exists(file):
        return ""
    with open(file, encoding="utf-8") as f:
        return f.read()


def read_json(file):
    with open(file, encoding="utf-8") as f:
        return json.load(f)


def patch_env(test, home, tmp):
    """This process's os.environ for one test: TRACKER_HOME = home, HOME = USERPROFILE = tmp, no CLAUDE_CONFIG_DIR
    or TRACKER_BACKUP; restored after the test."""
    env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": home, "HOME": tmp, "USERPROFILE": tmp})
    env.start()
    test.addCleanup(env.stop)
    os.environ.pop("CLAUDE_CONFIG_DIR", None)   # patch.dict puts them back
    os.environ.pop("TRACKER_BACKUP", None)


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


_T_STATE = ("_alias", "_last_good", "_last_good_by", "_found", "_ask_files", "_ask_text", "_wsl_projects",
            "_profile_projects")
_W_STATE = ("_repos_cache", "_diff_cache", "_page_wsl", "_refused", "_areas_seen", "_push_seen", "_push_wsl",
            "_hub_state", "_all_seen", "_setup_firewall")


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


def push_threads(baseline):
    """The live threads not in baseline whose name is exactly "tracker-push" (not the per-send "tracker-push-hub")."""
    return [x for x in threading.enumerate() if x.is_alive() and x not in baseline and x.name == "tracker-push"]


class FakeHub:
    """A hub on 127.0.0.1 (port 0) that records every request (method, path, Authorization, parsed body) and answers
    200 {"ok": true} to the Bearer token it was told to accept, else 401. token may be changed while it runs; None
    accepts nothing. status (an int) answers every request with that code."""

    def __init__(self, token=None, status=None):
        self.token = token
        self.status = status
        self.requests = []
        self.cond = threading.Condition()
        hub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self):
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
                       "body": body}
                with hub.cond:
                    hub.requests.append(rec)
                    hub.cond.notify_all()
                good = hub.token is not None and rec["auth"] == "Bearer " + hub.token
                code = hub.status if hub.status else (200 if good else 401)
                data = json.dumps({"ok": 200 <= code < 300}).encode("utf-8")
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
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def recorded(self):
        with self.cond:
            return list(self.requests)

    def tokens(self):
        """The Bearer tokens of the recorded requests, in order."""
        return [(r["auth"] or "")[len("Bearer "):] for r in self.recorded()]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class JoinCase(unittest.TestCase):
    """This machine ("office laptop", SEND_ID) as a page server with HUB_ON = hub_on; personal = <tmp>/.claude
    (TRACKER_HOME); the host name, the firewall query and the restart are patched; module state restored after each
    test."""
    hub_on = False

    def _proofs_only_on_this_machine(self):
        """Tests here name hubs that do not exist and fake the reachability check: the proof check must not look those
        names up. Only a fake hub on 127.0.0.1 is asked; anything else, and port 47999 (nothing listens), counts as an
        older hub."""
        kind, proves = tp.hub_kind, tp.hub_proves

        def local(url):
            return url.startswith("http://127.0.0.1:") and not url.endswith(":47999")
        self.patch(tp, "hub_kind", lambda url, timeout=None: kind(url, timeout) if local(url) else "old")
        self.patch(tp, "hub_proves", lambda url, token, timeout=None: local(url) and proves(url, token, timeout))

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.personal = os.path.join(self.tmp, ".claude")
        os.makedirs(self.personal)
        patch_env(self, self.personal, self.tmp)
        self.patch(tracker_web, "diff_installed", lambda *a, **kw: False)
        _save_state(self, tracker, _T_STATE)
        _save_state(self, tracker_web, _W_STATE)
        tracker._alias, tracker._last_good = {}, {}
        for cache in (tracker._last_good_by, tracker._found, tracker._ask_files, tracker._ask_text,
                      tracker_web._push_wsl, tracker_web._push_seen):
            cache.clear()
        tracker_web._page_wsl[0] = 0.0
        self.state = tp.PushState()
        self.patch(tracker_web, "PUSH", self.state)
        self.addCleanup(tp.join, self.state, None, 5)
        self.order, self.said, self.addrs = [], [], []
        self.recorded = []
        self.patch(tracker_web, "HUB", th.Hub())
        self.patch(tracker_web, "HUB_ON", self.hub_on)
        self._proofs_only_on_this_machine()
        root = os.path.normcase(os.path.abspath(self.tmp))
        for p in (tracker.default_home(), tracker.machine_path(), tracker.shared_path("tracker-config.json"),
                  tracker.path("tracker.log"), th.hub_path(), th.store_path()):
            p = os.path.normcase(os.path.abspath(p))
            self.assertEqual(os.path.commonpath([p, root]), root, p)
        self.machine()
        self.port = free_port()
        for name, value in (("PORT", self.port), ("already_running", lambda: False), ("notifier", lambda *a, **kw: None),
                            ("sweep_temp", lambda *a, **kw: None), ("say", self.said.append),
                            ("show_page", unittest.mock.Mock(side_effect=AssertionError("show_page"))),
                            ("restart_self", unittest.mock.Mock(side_effect=AssertionError("restart_self"))),
                            ("save_sent", lambda state: self.order.append("save")),
                            ("_setup_firewall", {}),
                            ("_pusher", {"thread": None, "stop": None}),
                            ("FIRST_RUN", False),
                            ("_upkeep_seen", set())):
            self.patch(tracker_web, name, value)
        host = unittest.mock.patch("socket.gethostname", return_value=HOST)
        host.start()
        self.addCleanup(host.stop)
        self.patch(tracker, "firewall_line", unittest.mock.Mock(return_value=None))
        self.addCleanup(self.stop_push)   # after the patches: it runs before they are undone
        self.baseline = set(threading.enumerate())

    def stop_push(self):
        holder = tracker_web._pusher
        if isinstance(holder.get("stop"), threading.Event):
            holder["stop"].set()
        if holder.get("thread") is not None:
            holder["thread"].join(5)

    def patch(self, target, name, value):
        p = unittest.mock.patch.object(target, name, value, create=True)
        p.start()
        self.addCleanup(p.stop)
        return p

    def machine(self):
        write_json(os.path.join(self.personal, "tracker-machine.json"),
                   {"id": SEND_ID, "label": "office laptop", "timezone": "UTC"})

    def machine_file(self):
        return os.path.join(self.personal, "tracker-machine.json")

    def config_file(self):
        return os.path.join(self.personal, "tracker-config.json")

    def log(self):
        return read_text(os.path.join(self.personal, "tracker.log"))

    def files(self):
        """{relative path: bytes} of every file under personal except tracker.log."""
        out = {}
        for folder, _, names in os.walk(self.personal):
            for n in names:
                p = os.path.join(folder, n)
                rel = os.path.relpath(p, self.personal)
                if rel == "tracker.log":
                    continue
                try:
                    with open(p, "rb") as f:
                        out[rel] = f.read()
                except OSError:
                    pass
        return out

    def in_files(self, text):
        """Is this text in any file under personal (tracker.log included)?"""
        needle = text.encode("utf-8")
        found = needle in self.log().encode("utf-8")
        return found or any(needle in data for data in self.files().values())

    def server(self):
        """An in-process page server on a free port (tracker_web.PORT patched to it, for the Host check)."""
        self.port = free_port()
        self.patch(tracker_web, "PORT", self.port)
        self.srv = REAL_SERVER(("127.0.0.1", self.port), tracker_web.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        srv = self.srv

        def stop():
            srv.shutdown()
            srv.server_close()
        self.addCleanup(stop)
        self.base = f"http://127.0.0.1:{self.port}"
        return self.base

    def net(self):
        """From now on every request comes from the network; stop() the result to go back to loopback."""
        p = unittest.mock.patch.object(tracker_web.Handler, "_client_ip", lambda handler: NET)
        p.start()
        self.addCleanup(p.stop)
        return p

    def raw(self, method, path, body=b"", headers=None, host=None):
        """One request with full control of Host: (status, body bytes). host None: the usual one; a str: that one."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            c.putrequest(method, path, skip_host=host is not None, skip_accept_encoding=True)
            if isinstance(host, str):
                c.putheader("Host", host)
            if body:
                c.putheader("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                c.putheader(k, v)
            c.endheaders()
            if body:
                c.send(body)
            r = c.getresponse()
            return r.status, r.read()
        except (OSError, http.client.BadStatusLine):
            return None, b""
        finally:
            c.close()

    def post(self, path, body=b"", token=tracker_web.TOKEN, host=None):
        """(status, parsed answer) of a POST; body: bytes as they are, anything else as JSON."""
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        headers = {} if token is None else {"X-Tracker-Token": token}
        status, text = self.raw("POST", path, data, headers, host)
        try:
            return status, json.loads(text.decode("utf-8", "replace"))
        except ValueError:
            return status, text

    def get(self, path, host=None, token=None):
        """(status, parsed body, text) of a GET; token: sent as X-Tracker-Token, None sends no header."""
        headers = {} if token is None else {"X-Tracker-Token": token}
        status, data = self.raw("GET", path, b"", headers, host)
        text = data.decode("utf-8", "replace")
        try:
            return status, json.loads(text), text
        except ValueError:
            return status, text, text

    def setup(self, token=tracker_web.TOKEN):
        """(status, body, text) of GET /api/setup, with the page token as the page sends it."""
        return self.get("/api/setup", token=token)

    def hubs(self):
        return self.setup()[1].get("hubs")

    def sessions(self):
        """(body, text) of GET /api/sessions."""
        _, body, text = self.get("/api/sessions")
        return body, text

    def fake_hub(self, **kw):
        hub = FakeHub(**kw)
        self.addCleanup(hub.close)
        return hub

    def recorder(self):
        """tracker_push.pusher stand-in: records its thread and args, then waits on the stop event (at most 10 s)."""
        rec = self.recorded

        def pusher(*args):
            me = threading.current_thread()
            rec.append({"thread": me, "name": me.name, "daemon": me.daemon, "args": args})
            args[0].wait(10)
        self.patch(tp, "pusher", pusher)
        return rec

    def join_recorder(self):
        """tracker_push.join stand-in: appends "push-join" to self.order and records its args."""
        calls = []

        def join(*args):
            self.order.append("push-join")
            calls.append(args)
            return True
        self.patch(tp, "join", join)
        return calls

    def allow_restart(self):
        self.patch(tracker_web, "restart_self", lambda: self.order.append("restart") or True)

    def probe_ok(self, delay=0):
        """tp.probe_hub patched to a Mock that sleeps delay and answers (True, "reachable")."""
        def probe(url, timeout=None):
            time.sleep(delay)
            return True, "reachable"
        mock = unittest.mock.Mock(side_effect=probe)
        self.patch(tp, "probe_hub", mock)
        return mock

    def stub(self, serve=None):
        order, addrs = self.order, self.addrs

        class Stub:
            def __init__(self, *a):
                addrs.append(a[0])
                order.append("bind")

            def serve_forever(self):
                order.append("serve")
                if serve:
                    serve(self)

            def server_close(self):
                order.append("close")
        return Stub

    def run_serve(self, serve=None):
        del self.order[:], self.addrs[:]
        with unittest.mock.patch.object(tracker_web, "Server", self.stub(serve)):
            return tracker_web._serve(["--no-browser"])

    def serve_live(self):
        """The real _serve in a daemon thread, its server forced onto 127.0.0.1; self.addrs holds what it asked for.
        Returns the list that receives _serve's return value."""
        addrs, servers, results = self.addrs, [], []

        class LoopServer(REAL_SERVER):
            def __init__(self, addr, handler):
                addrs.append(addr)
                super().__init__(("127.0.0.1", addr[1]), handler)
                servers.append(self)
        self.patch(tracker_web, "Server", LoopServer)
        self.serving = threading.Thread(target=lambda: results.append(tracker_web._serve(["--no-browser"])),
                                        daemon=True)
        self.serving.start()

        def stop():
            if self.serving.is_alive():
                for s in servers:
                    s.shutdown()
                self.serving.join(10)
        self.addCleanup(stop)
        self.base = f"http://127.0.0.1:{self.port}"

        def up():
            try:
                return call("GET", self.base + "/ping", timeout=2)[0] == 200
            except OSError:
                return False
        self.assertTrue(poll(up, 20))
        self.srv = servers[0]
        return results


# ---------------------------------------------------------------- Task 1: Join hub, tracer

class Tracer(JoinCase):
    def test_join_until_sending(self):
        self.patch(tp, "PUSH_EVERY", 0.3)
        hub = self.fake_hub()
        self.server()
        run0 = tracker_web.RUN
        before = int(time.time())
        status, answer = self.post("/api/hub/join", {"address": f"127.0.0.1:{hub.port}"})
        self.assertEqual(status, 200, answer)
        self.assertEqual(set(answer), JOIN_KEYS)
        self.assertIs(answer["ok"], True)
        self.assertEqual(answer["host"], "127.0.0.1")
        self.assertEqual(answer["address"], hub.url)
        fields, problem = th.read_pair_code(answer["code"])
        self.assertEqual(problem, "")
        self.assertEqual((fields["version"], fields["machine_id"], fields["label"]), (1, SEND_ID, "office laptop"))
        token, created = fields["token"], fields["created"]
        self.assertEqual(len(token), 43)
        self.assertTrue(before <= created <= int(time.time()))
        self.assertEqual(answer["valid_until"], tp.utc_iso(created + th.PAIR_CODE_TTL))
        self.assertEqual(answer["message"], "Copy this code and paste it into Add a machine on 127.0.0.1 "
                         f"(Settings > Hubs) within {th.PAIR_CODE_TTL // 60} minutes.")
        self.assertEqual(read_json(self.machine_file())["hubs"], [{"url": hub.url}])
        machine = read_json(self.machine_file())
        self.assertEqual(machine["hub_tokens"], {hub.url: token})
        self.assertEqual(machine["hub_pending"], {hub.url: {"created": created, "expired": False}})
        self.assertEqual(read_text(self.machine_file()).count(token), 1)
        self.assertFalse(any(answer["code"].encode() in data for data in self.files().values()))
        self.assertTrue(poll(lambda: len(push_threads(self.baseline)) == 1, 5))
        first = hub.recorded()[0]
        self.assertEqual((first["method"], first["path"], first["body"]), ("POST", "/api/push", {}))
        self.assertNotEqual(first["auth"], "Bearer " + token)
        self.assertTrue(poll(lambda: token in hub.tokens(), 5))
        status, body, text1 = self.setup()
        self.assertEqual(status, 200)
        [entry] = body["hubs"]
        self.assertEqual({k: entry[k] for k in ("address", "host", "state", "last_ok", "valid_until")},
                         {"address": hub.url, "host": "127.0.0.1", "state": "waiting", "last_ok": None,
                          "valid_until": answer["valid_until"]})
        self.assertIn(entry["error"], (None, "token refused (HTTP 401)"))
        hub.token = token   # the hub accepts it now
        self.assertTrue(poll(lambda: (self.hubs() or [{}])[0].get("state") == "sending", 5))
        status, body, text2 = self.setup()
        [entry] = body["hubs"]
        self.assertTrue(ISO.match(entry["last_ok"]), entry["last_ok"])
        self.assertIsNone(entry["error"])
        self.assertIsNone(entry["valid_until"])
        machine = read_json(self.machine_file())
        self.assertNotIn("hub_pending", machine)
        self.assertEqual(machine["hub_tokens"], {hub.url: token})
        self.assertEqual(len(push_threads(self.baseline)), 1)
        self.assertEqual(tracker_web.RUN, run0)
        self.assertIs(getattr(self.srv, "restart", False), False)
        log = self.log()
        for text in (text1, text2, self.sessions()[1], log, read_text(self.config_file())):
            self.assertFalse(token in text)
            self.assertFalse(answer["code"] in text)
        self.assertIn("hub: Join hub 127.0.0.1 from the page: pairing code made, valid until "
                      + answer["valid_until"], log)
        self.assertIn("hub: 127.0.0.1 accepted this machine", log)

    def test_unreachable_hub_stores_nothing(self):
        before = self.files()
        post = unittest.mock.Mock(side_effect=urllib.error.URLError(ConnectionRefusedError(10061, "refused")))
        self.patch(tp, "post", post)
        self.server()
        t0 = time.monotonic()
        status, answer = self.post("/api/hub/join", {"address": "office-laptop:47999"})
        self.assertLess(time.monotonic() - t0, 3)
        self.assertEqual((status, answer), (400, {"ok": False, "message": NOT_USABLE("office-laptop",
                                                                                     "not reachable")}))
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args[0][0], U)
        self.assertFalse(self.in_files(post.call_args[0][1]))
        self.assertEqual(self.files(), before)
        self.assertEqual(push_threads(self.baseline), [])
        self.assertEqual(self.hubs(), [])
        self.assertNotIn("pairing code made", self.log())


# ---------------------------------------------------------------- Task 1 (direction A): the hub-made join line

class SendsAtOnce(JoinCase):
    def test_join_code_sends_at_once(self):
        self.patch(tp, "PUSH_EVERY", 0.3)
        T = secrets.token_urlsafe(32)
        hub = self.fake_hub(token=T)
        line = th.make_join_line(["127.0.0.1"], hub.port, T)
        self.server()
        status, answer = self.post("/api/hub/join", {"address": line})
        self.assertEqual(status, 200, answer)
        self.assertEqual(set(answer), JOINED_KEYS)
        self.assertEqual((answer["ok"], answer["host"], answer["address"], answer["message"]),
                         (True, "127.0.0.1", hub.url, JOINED("127.0.0.1")))
        first, second = hub.recorded()[:2]
        self.assertEqual((first["path"], first["body"]), ("/api/push", {}))
        self.assertNotEqual(first["auth"], "Bearer " + T)
        self.assertEqual((second["path"], second["auth"]), ("/api/push", "Bearer " + T))
        self.assertEqual(second["body"]["rows"], [])   # the bind push carries no session rows
        self.assertEqual(read_json(self.machine_file())["hubs"], [{"url": hub.url}])
        machine = read_json(self.machine_file())
        self.assertEqual(machine["hub_tokens"], {hub.url: T})
        self.assertNotIn("hub_pending", machine)
        self.assertEqual(read_text(self.machine_file()).count(T), 1)
        self.assertFalse(self.in_files(line))
        self.assertTrue(poll(lambda: len(push_threads(self.baseline)) == 1, 5))
        [entry] = self.hubs()
        self.assertEqual((entry["address"], entry["state"], entry["valid_until"]), (hub.url, "sending", None))
        self.assertIs(getattr(self.srv, "restart", False), False)
        for text in (self.setup()[2], self.sessions()[1], self.log()):
            self.assertFalse(T in text)
            self.assertFalse(line in text)
        self.assertIn("hub: joined 127.0.0.1 from the page with a join code", self.log())

    def test_join_code_check_that_times_out_stores_a_waiting_join(self):
        self.patch(tp, "PUSH_EVERY", 60)
        self.patch(tp, "probe_hub", lambda url, timeout=None: (True, "reachable"))
        slow = unittest.mock.Mock(return_value=[{"host": "127.0.0.1", "ok": False, "line": "no answer within 12 s",
                                                 "last_ok": None, "at": "x"}])
        self.patch(tp, "check_now", slow)
        self.recorder()
        T = secrets.token_urlsafe(32)
        line = th.make_join_line(["127.0.0.1"], 47999, T)
        self.server()
        status, answer = self.post("/api/hub/join", {"address": line})
        self.assertEqual(status, 200, answer)   # the late bind is not lost: the hub and token are stored, waiting
        url = "http://127.0.0.1:47999"
        self.assertEqual(read_json(self.machine_file())["hubs"], [{"url": url}])
        machine = read_json(self.machine_file())
        self.assertEqual(machine["hub_tokens"], {url: T})
        self.assertIs(machine["hub_pending"][url]["expired"], False)
        self.assertFalse(T in answer.get("message", "") or line in answer.get("message", ""))

    def test_join_code_with_missing_config_sends_no_rows(self):
        self.patch(tp, "PUSH_EVERY", 60)
        real = tracker_web.push_doc

        def with_a_row(cfg=None):
            doc, digest, problem = real(cfg)
            return dict(doc, rows=[{"id": "x"}]) if doc else doc, digest, problem
        self.patch(tracker_web, "push_doc", with_a_row)
        T = secrets.token_urlsafe(32)
        hub = self.fake_hub(token=T)
        line = th.make_join_line(["127.0.0.1"], hub.port, T)
        self.server()
        if os.path.exists(self.config_file()):
            os.remove(self.config_file())
        status, answer = self.post("/api/hub/join", {"address": line})
        self.assertEqual(status, 200, answer)
        for sent in hub.recorded():
            if sent["auth"] == "Bearer " + T:
                self.assertEqual(sent["body"]["rows"], [])


# ---------------------------------------------------------------- Task 2: the holder, the upkeep, the refusals

BUILD = lambda: ({"format": 1, "machine": {}}, "d" * 64, "")   # noqa: E731
REFUSED = (401, "token refused (HTTP 401)", "")
NO_ANSWER = (None, "not reachable", "")
OK = (200, None, "")
JOIN_MALFORMED = ("This join code is not whole: copy the code or the whole line again from Make a join code on the "
                  "hub.")
JOIN_NEED_ADDRESS = ("A join code needs the hub's address: paste the whole line from Make a join code, or type the "
                     "hub's name and put the code in the Join code box.")
JOIN_TWO_CODES = "The line already holds its join code: leave the Join code box empty."
JOIN_WRONG_BOX = ("This is a pairing code made by Join hub: paste it into Add a machine on the hub, not into Join "
                  "hub.")


def ALREADY(host):
    return f"Already sending to {host}: Leave hub first."


def EXPIRED_LOG(host):
    return f"hub: the pairing code for {host} expired unaccepted, so {host} and its token were removed"


def REFUSED_CODE(host, line):
    return (f"{host} did not accept this join code ({line}): make a new join code on the hub and try again. "
            "Nothing was stored.")


def tok():
    return secrets.token_urlsafe(32)


def tick(url, token, at, answer):
    """One push tick for one hub at time `at`, the hub answering `answer`; the send threads are joined."""
    threads = tp.push_once(tracker_web.PUSH, BUILD, [{"url": url, "host": tracker.hub_host(url), "token": token}],
                           clock=lambda: at, send=lambda u, tk, body: answer)
    for x in threads:
        x.join(5)


def add_hub(url, token):
    """`tracker.py hub --add`, as the CLI does it (stdout captured): its exit code."""
    with redirect_stdout(io.StringIO()):
        return tracker.main(["hub", "--add", url, "--token", token])


class PushHolder(JoinCase):
    def test_restart_joins_the_late_thread(self):
        self.recorder()
        calls = self.join_recorder()
        self.allow_restart()
        self.probe_ok()
        result = self.serve_live()   # no hub configured: no thread at start
        self.assertEqual(self.recorded, [])
        status, answer = self.post("/api/hub/join", {"address": "office-laptop:47999"})
        self.assertEqual(status, 200, answer)
        self.assertTrue(poll(lambda: len(self.recorded) == 1, 5))
        rec = self.recorded[0]
        self.assertEqual((rec["name"], rec["daemon"], len(rec["args"])), ("tracker-push", True, 4))
        self.assertIs(rec["args"][1], tracker_web.PUSH)
        late = rec["thread"]
        self.assertEqual(self.post("/api/restart")[0], 200)
        self.serving.join(20)
        self.assertFalse(self.serving.is_alive())
        self.assertEqual(result, [0])
        self.assertEqual(calls, [(tracker_web.PUSH, late, tp.PUSH_JOIN)])
        self.assertEqual(self.order, ["push-join", "save", "restart"])
        self.assertTrue(rec["args"][0].is_set())   # the holder's stop is the Event _serve set on its way out

    def test_tokened_start_then_join_keeps_one_thread(self):
        self.assertEqual(add_hub("http://127.0.0.1:9", tok()), 0)
        self.recorder()
        calls = self.join_recorder()
        self.allow_restart()
        self.probe_ok()
        self.serve_live()
        self.assertTrue(poll(lambda: len(self.recorded) == 1, 5))
        self.assertEqual(self.post("/api/hub/join", {"address": "office-laptop:47999"})[0], 200)
        time.sleep(0.3)
        self.assertEqual(len(self.recorded), 1)
        self.assertEqual(self.post("/api/restart")[0], 200)
        self.serving.join(20)
        self.assertEqual(calls, [(tracker_web.PUSH, self.recorded[0]["thread"], tp.PUSH_JOIN)])

    def test_two_joins_start_one_thread(self):
        self.recorder()
        self.probe_ok(delay=0.3)
        self.server()
        answers = []
        threads = [threading.Thread(target=lambda a=a: answers.append(self.post("/api/hub/join", {"address": a})[0]))
                   for a in ("office-laptop:47999", "home-desktop:47999")]
        for x in threads:
            x.start()
        for x in threads:
            x.join(15)
        self.assertEqual(answers, [200, 200])
        self.assertTrue(poll(lambda: len(self.recorded) == 1, 5))
        time.sleep(0.2)
        self.assertEqual(len(self.recorded), 1)
        self.assertEqual({h["url"] for h in read_json(self.machine_file())["hubs"]}, {U, V})
        machine = read_json(self.machine_file())
        self.assertEqual(set(machine["hub_tokens"]), {U, V})
        self.assertEqual(set(machine["hub_pending"]), {U, V})
        self.assertIs(tracker_web.start_push(), True)
        time.sleep(0.2)
        self.assertEqual(len(self.recorded), 1)

    def test_start_push_outside_serve(self):
        self.recorder()
        self.assertIs(tracker_web.start_push(), True)
        self.assertTrue(poll(lambda: len(self.recorded) == 1, 5))
        stop = tracker_web._pusher["stop"]
        self.assertIsInstance(stop, threading.Event)
        self.assertIs(stop, self.recorded[0]["args"][0])
        self.assertIs(tracker_web.start_push(), True)
        time.sleep(0.2)
        self.assertEqual(len(self.recorded), 1)
        stop.set()
        self.recorded[0]["thread"].join(5)
        self.assertFalse(self.recorded[0]["thread"].is_alive())
        self.assertIs(tracker_web.start_push(), False)
        time.sleep(0.2)
        self.assertEqual(len(self.recorded), 1)

    def test_each_run_starts_its_own_thread(self):
        self.assertEqual(add_hub("http://127.0.0.1:9", tok()), 0)
        rec = []

        def slow(*args):   # a send in flight: it ends 1.5 s after it starts, whatever its stop says
            rec.append({"thread": threading.current_thread(), "stop": args[0]})
            time.sleep(1.5)
        self.patch(tp, "pusher", slow)
        self.patch(tp, "PUSH_JOIN", 0.1)   # Stop waits this long for a send; this one outlasts it
        self.assertEqual(self.run_serve(), 0)
        self.assertEqual(len(rec), 1)
        seen = {}

        def check(stub):
            seen["second"] = poll(lambda: len(rec) == 2, 2)
            seen["first_alive"] = rec[0]["thread"].is_alive()
            seen["holder"] = dict(tracker_web._pusher)
        self.assertEqual(self.run_serve(check), 0)
        self.assertTrue(seen["second"])
        self.assertEqual(len(rec), 2)
        self.assertIsNot(rec[0]["thread"], rec[1]["thread"])
        self.assertIsNot(rec[0]["stop"], rec[1]["stop"])
        self.assertTrue(seen["first_alive"])
        self.assertIs(seen["holder"]["thread"], rec[1]["thread"])
        self.assertIs(tracker_web.start_push(), False)   # this run has ended
        time.sleep(0.2)
        self.assertEqual(len(rec), 2)
        for r in rec:
            r["thread"].join(5)


class Expiry(JoinCase):
    def test_deadline_rule(self):
        self.patch(th, "PAIR_CODE_TTL", 60)
        self.patch(th, "PAIR_CODE_FUTURE", 10)
        C = int(time.time())
        D = C + 70
        T1 = tok()
        self.assertEqual(tracker.hub_store(U, T1, pending=C), ("added", ""))
        self.server()
        tick(U, T1, D - 1, REFUSED)   # one second before the deadline
        tracker_web.pending_upkeep()
        self.assertEqual(tracker.pending_joins(), {U: {"created": C, "expired": False}})
        self.assertEqual(tracker.hub_tokens(), {U: T1})
        tick(U, T1, D + 600, NO_ANSWER)   # silence never expires a join
        tracker_web.pending_upkeep()
        self.assertEqual(tracker.pending_joins(), {U: {"created": C, "expired": False}})
        self.assertEqual(self.hubs(), [{"address": U, "host": "office-laptop", "state": "waiting", "last_ok": None,
                                        "error": "not reachable", "valid_until": tp.utc_iso(C + 60)}])
        wrapped = unittest.mock.Mock(wraps=tracker.expire_pending)
        self.patch(tracker, "expire_pending", wrapped)
        tick(U, T1, D, REFUSED)   # exactly at the deadline
        tracker_web.pending_upkeep()
        self.assertEqual(wrapped.call_args_list, [unittest.mock.call(U, created=C)])
        self.assertEqual(read_json(self.machine_file())["hubs"], [])
        self.assertEqual(read_json(self.machine_file())["hub_tokens"], {})
        self.assertEqual(tracker.pending_joins(), {U: {"created": C, "expired": True}})
        self.assertEqual(self.hubs(), [{"address": U, "host": "office-laptop", "state": "expired", "last_ok": None,
                                        "error": None, "valid_until": tp.utc_iso(C + 60)}])
        self.assertEqual(self.log().count(EXPIRED_LOG("office-laptop")), 1)
        tracker_web.pending_upkeep()
        self.assertEqual(self.log().count(EXPIRED_LOG("office-laptop")), 1)
        self.assertEqual(wrapped.call_count, 1)
        self.assertFalse(T1 in self.log())

    def test_accepted_clears_and_an_old_token_never_counts(self):
        C = int(time.time())
        T1, T2, T3 = tok(), tok(), tok()
        self.server()
        tracker.hub_store(U, T1, pending=C)
        tick(U, T1, C + 5, OK)
        tracker_web.pending_upkeep()
        tracker_web.pending_upkeep()
        machine = read_json(self.machine_file())
        self.assertNotIn("hub_pending", machine)
        self.assertEqual(machine["hub_tokens"], {U: T1})
        self.assertEqual(self.log().count("hub: office-laptop accepted this machine"), 1)
        self.assertEqual(self.hubs(), [{"address": U, "host": "office-laptop", "state": "sending",
                                        "last_ok": tp.utc_iso(C + 5), "error": None, "valid_until": None}])
        tracker.hub_store(V, T2, pending=C)
        tick(V, T2, C + 6, OK)
        tracker.hub_store(V, T3, pending=C + 1)   # Make a new code: the hub's 2xx was for the older token
        tracker_web.pending_upkeep()
        self.assertEqual(tracker.pending_joins()[V], {"created": C + 1, "expired": False})
        self.assertEqual([h["state"] for h in self.hubs() if h["address"] == V], ["waiting"])
        self.assertFalse(T1 in self.log() or T2 in self.log() or T3 in self.log())

    def test_upkeep_runs_first_in_each_tick(self):
        build, hubs = tracker_web.push_reader()
        C = int(time.time())
        T1, T2 = tok(), tok()
        tracker.hub_store(U, T1, pending=C)
        tick(U, T1, C + 5, OK)
        got = hubs()
        self.assertEqual([(h["url"], h["token"]) for h in got], [(U, T1)])
        self.assertNotIn("hub_pending", read_json(self.machine_file()))
        tracker.hub_store(V, T2, pending=C - 2000)
        tick(V, T2, int(time.time()), REFUSED)   # past this join's deadline with the real constants
        got = hubs()
        self.assertEqual([h["url"] for h in got], [U])
        self.assertIs(tracker.pending_joins()[V]["expired"], True)
        self.patch(tracker, "pending_joins", unittest.mock.Mock(side_effect=RuntimeError(T1)))
        self.assertIsNone(tracker_web.pending_upkeep())
        self.assertIsNone(tracker_web.pending_upkeep())
        self.assertIsInstance(hubs(), list)
        self.server()
        self.assertEqual(self.setup()[0], 200)
        log = self.log()
        self.assertEqual(log.count("hub: pending join upkeep failed: RuntimeError"), 1)
        self.assertFalse(T1 in log)

    def test_restart_keeps_the_pending_join_and_it_expires(self):
        self.patch(th, "PAIR_CODE_TTL", 2)
        self.patch(th, "PAIR_CODE_FUTURE", 0)
        hub = self.fake_hub()
        self.server()
        status, answer = self.post("/api/hub/join", {"address": hub.url})
        self.assertEqual(status, 200, answer)
        fields, _ = th.read_pair_code(answer["code"])
        created, token = fields["created"], fields["token"]
        self.assertTrue(poll(lambda: token in hub.tokens(), 5))
        self.stop_push()   # the run ends: its push thread stops
        fresh = tp.PushState()
        self.addCleanup(tp.join, fresh, None, 5)
        self.patch(tracker_web, "PUSH", fresh)   # what a new process starts with
        self.patch(tracker_web, "_pusher", {"thread": None, "stop": None})
        self.assertEqual(tracker.pending_joins(), {hub.url: {"created": created, "expired": False}})
        self.patch(tp, "PUSH_EVERY", 0.2)
        seen = []
        self.run_serve(lambda stub: seen.append(poll(
            lambda: tracker.pending_joins().get(hub.url, {}).get("expired") is True, 10)))
        self.assertEqual(seen, [True])
        self.assertEqual(read_json(self.machine_file())["hubs"], [])
        self.assertEqual(self.hubs(), [{"address": hub.url, "host": "127.0.0.1", "state": "expired", "last_ok": None,
                                        "error": None, "valid_until": tp.utc_iso(created + 2)}])
        status, again = self.post("/api/hub/join", {"address": hub.url})   # Make a new code
        self.assertEqual(status, 200, again)
        self.assertNotEqual(again["code"], answer["code"])
        self.assertEqual([h["state"] for h in self.hubs()], ["waiting"])
        self.assertEqual(read_json(self.machine_file())["hubs"], [{"url": hub.url}])


class HubDeniesCode(JoinCase):
    def test_code_refusals_store_nothing(self):
        probe = unittest.mock.Mock(wraps=REAL_PROBE)
        self.patch(tp, "probe_hub", probe)
        self.server()
        before = self.files()
        T = tok()
        line = th.make_join_line(["127.0.0.1"], 9, T)
        pair = th.make_pair_code("m-x", "x", tok(), int(time.time()))
        for body, expected in (({"address": "cthub-1.not-a-line"}, JOIN_MALFORMED),
                               ({"address": th.JOIN_CODE_PREFIX + T}, JOIN_NEED_ADDRESS),
                               ({"address": line, "code": th.JOIN_CODE_PREFIX + tok()}, JOIN_TWO_CODES),
                               ({"address": pair}, JOIN_WRONG_BOX)):
            self.assertEqual(self.post("/api/hub/join", body), (400, {"ok": False, "message": expected}))
        self.assertEqual(self.post("/api/hub/join", {"address": "office-laptop", "code": 5}), (400, BAD_BODY))
        probe.assert_not_called()
        self.assertEqual(self.files(), before)
        # none of the line's addresses is reachable: the first host and its line
        down = unittest.mock.Mock(return_value=(False, "not reachable"))
        self.patch(tp, "probe_hub", down)
        two = th.make_join_line(["office-laptop", "127.0.0.1"], 47999, T)
        self.assertEqual(self.post("/api/hub/join", {"address": two}),
                         (400, {"ok": False, "message": NOT_USABLE("office-laptop", "not reachable")}))
        self.assertEqual(self.files(), before)
        self.assertEqual(push_threads(self.baseline), [])
        # the hub refuses the token: nothing stored, and a waiting pairing-code join is kept
        hub = self.fake_hub()
        self.recorder()
        probe = unittest.mock.Mock(wraps=REAL_PROBE)
        self.patch(tp, "probe_hub", probe)
        self.assertEqual(self.post("/api/hub/join", {"address": hub.url})[0], 200)
        waiting = self.files()
        status, answer = self.post("/api/hub/join", {"address": th.make_join_line(["127.0.0.1"], hub.port, T)})
        self.assertEqual(status, 400)
        self.assertIs(answer["ok"], False)
        self.assertTrue(answer["message"].startswith("127.0.0.1 did not accept this join code ("), answer)
        self.assertIn("401", answer["message"])
        self.assertTrue(answer["message"].endswith("Nothing was stored."))
        self.assertEqual(self.files(), waiting)
        # a hub this machine already sends to: refused before any probe
        other = self.fake_hub()
        self.assertEqual(add_hub(other.url, tok()), 0)
        before = self.files()
        probe.reset_mock()
        self.assertEqual(self.post("/api/hub/join", {"address": th.make_join_line(["127.0.0.1"], other.port, T)}),
                         (400, {"ok": False, "message": ALREADY("127.0.0.1")}))
        probe.assert_not_called()
        self.assertEqual(self.files(), before)
        self.assertEqual(len(push_threads(self.baseline)), 1)   # only the recorder's, for the waiting join
        self.assertFalse(self.in_files(T))
        self.assertFalse(line in self.log())

    def test_probe_all_hosts_at_once(self):
        def probe(url, timeout=None):
            time.sleep(1.0)
            return (False, "not reachable") if "office-laptop" in url else (True, "reachable")
        mock = unittest.mock.Mock(side_effect=probe)
        self.patch(tp, "probe_hub", mock)
        check = unittest.mock.Mock(return_value=[{"host": "127.0.0.1", "ok": True, "line": "ok", "last_ok": None,
                                                  "at": "x"}])
        self.patch(tp, "check_now", check)
        self.recorder()
        self.server()
        T = tok()
        line = th.make_join_line(["office-laptop", "127.0.0.1", "127.0.0.1"], 47999, T)
        t0 = time.monotonic()
        status, answer = self.post("/api/hub/join", {"address": line})
        self.assertLess(time.monotonic() - t0, 1.8)
        self.assertEqual(status, 200, answer)
        self.assertEqual(sorted(c[0][0] for c in mock.call_args_list),
                         ["http://127.0.0.1:47999", "http://office-laptop:47999"])
        self.assertEqual(check.call_args[0][2], [{"url": "http://127.0.0.1:47999", "host": "127.0.0.1", "token": T,
                                                    "waiting": True}])
        self.assertEqual(read_json(self.machine_file())["hubs"], [{"url": "http://127.0.0.1:47999"}])
        self.assertEqual(tracker.hub_unstore("http://127.0.0.1:47999"), (True, ""))
        mock.side_effect = lambda url, timeout=None: (True, "reachable")   # both reachable: the line's first wins
        check.reset_mock()
        status, answer = self.post("/api/hub/join", {"address": line})
        self.assertEqual(status, 200, answer)
        self.assertEqual(check.call_args[0][2], [{"url": U, "host": "office-laptop", "token": T, "waiting": True}])


# ---------------------------------------------------------------- plan 07-06: a read without the token (D-12)

FIREWALL = "Acme Guard runs the firewall here: no Windows rule is needed; run the check above"


class SetupRead(JoinCase):
    def test_a_read_without_the_page_token_changes_nothing(self):
        self.assertEqual(th.set_hub_flag(True), "")
        firewall = tracker.firewall_line   # the Mock of setUp
        firewall.return_value = FIREWALL
        C = int(time.time())
        T1, T2 = tok(), tok()
        self.assertEqual(tracker.hub_store(U, T1, pending=C), ("added", ""))
        self.server()
        tick(U, T1, C + 5, OK)   # the hub accepted the token: the next upkeep would clear the join
        before = self.files()
        status, body, _ = self.setup(token=None)
        self.assertEqual(status, 200)
        self.assertEqual(tracker.pending_joins(), {U: {"created": C, "expired": False}})
        self.assertIsNone(body["hub"]["firewall"])
        self.assertEqual(firewall.call_count, 0)
        self.assertTrue(self.files() == before, "the read without a token changed a file")
        status, body, _ = self.setup()
        self.assertEqual(status, 200)
        self.assertEqual(tracker.pending_joins(), {})
        self.assertEqual(body["hub"]["firewall"], FIREWALL)
        self.assertEqual(firewall.call_count, 1)
        status, body, _ = self.setup(token=None)
        self.assertEqual(status, 200)
        self.assertIsNone(body["hub"]["firewall"])   # also when a line is already cached
        self.assertEqual(firewall.call_count, 1)
        # a direct call with no argument settles the join and names the line, as before
        self.assertEqual(tracker.hub_store(V, T2, pending=C), ("added", ""))
        tick(V, T2, C + 6, OK)
        state = tracker_web.setup_state()
        self.assertEqual(tracker.pending_joins(), {})
        self.assertEqual(state["hub"]["firewall"], FIREWALL)


# ---------------------------------------------------------------- plan 07-06: a join code with no answer (D-14)

SLOW_URL = "http://127.0.0.1:47999"
SLOW_ADDRESS = {"address": "127.0.0.1:47999"}   # the same hub typed by its address
ON_ITS_WAY = ("The join code for 127.0.0.1 may still be on its way, so no new code is made yet. Wait for 127.0.0.1 to "
              "accept it, or for the code to expire.")


class SlowJoin(JoinCase):
    """A base without tests: a join line for 127.0.0.1 whose check got no answer, so the route itself stored a waiting
    join with the line's token (self.token). self.probe is the patched probe; no push thread runs."""

    def slow_join(self, port=47999):
        self.probe = self.probe_ok()
        self.patch(tp, "check_now", unittest.mock.Mock(return_value=[
            {"host": "127.0.0.1", "ok": False, "line": "no answer within 12 s", "last_ok": None, "at": "x"}]))
        self.recorder()
        self.token = tok()
        self.server()
        status, _ = self.post("/api/hub/join", {"address": th.make_join_line(["127.0.0.1"], port, self.token)})
        self.assertEqual(status, 200)


class LateSend(SlowJoin):
    def test_the_late_send_lands_after_a_refused_new_code(self):
        self.slow_join()
        make = unittest.mock.Mock(wraps=th.make_pair_code)
        self.patch(th, "make_pair_code", make)
        probes = self.probe.call_count
        before = self.files()
        status, answer = self.post("/api/hub/join", SLOW_ADDRESS)
        self.assertEqual(status, 400)   # first: a 200 answer holds a new pairing code
        self.assertEqual(answer, {"ok": False, "message": ON_ITS_WAY})
        self.assertEqual(self.probe.call_count, probes)
        self.assertEqual(make.call_count, 0)
        self.assertTrue(self.files() == before, "the refused request changed a file")
        tick(SLOW_URL, self.token, int(time.time()), OK)   # the late send lands
        status, body, _ = self.setup()
        self.assertEqual(status, 200)
        self.assertTrue(tracker.hub_tokens() == {SLOW_URL: self.token}, "the stored token is not the join code's")
        self.assertEqual(tracker.pending_joins(), {})
        self.assertEqual([h["state"] for h in body["hubs"]], ["sending"])


class JoinCodeWindow(SlowJoin):
    """How long no new code is made: until the stored time plus PAIR_CODE_TTL + PAIR_CODE_FUTURE (60 + 30 s here), or
    until the join is expired or the hub left. Stored ages stand in for waiting."""

    def stored(self, age, **kw):
        """A waiting join for SLOW_URL made age seconds ago, stored with kw."""
        self.patch(th, "PAIR_CODE_TTL", 60)
        self.patch(th, "PAIR_CODE_FUTURE", 30)
        self.probe = self.probe_ok()
        self.recorder()
        self.server()
        self.assertEqual(tracker.hub_store(SLOW_URL, tok(), pending=int(time.time()) - age, **kw), ("added", ""))

    def entry(self):
        [entry] = self.hubs()
        return entry

    def refused(self):
        status, answer = self.post("/api/hub/join", SLOW_ADDRESS)
        self.assertEqual(status, 400)
        self.assertEqual(answer, {"ok": False, "message": ON_ITS_WAY})

    def new_pairing_code(self):
        status, answer = self.post("/api/hub/join", SLOW_ADDRESS)
        self.assertEqual(status, 200)
        self.assertTrue(set(answer) == JOIN_KEYS, "the answer is not a pairing code's")

    def test_marked_past_valid_until_while_the_hub_may_still_accept(self):
        self.stored(75, join_code=True)
        entry = self.entry()
        self.assertIs(entry.get("new_code"), False)
        self.assertEqual(entry["state"], "waiting")
        self.refused()

    def test_a_new_code_again_after_the_window(self):
        self.stored(95, join_code=True)
        self.assertEqual(set(self.entry()), HUB_ENTRY_KEYS)
        self.new_pairing_code()

    def test_an_expired_join_offers_a_new_code(self):
        self.stored(75, join_code=True)
        self.assertEqual(tracker.expire_pending(SLOW_URL), "")
        entry = self.entry()
        self.assertEqual(entry["state"], "expired")
        self.assertNotIn("new_code", entry)
        self.new_pairing_code()

    def test_a_wait_without_the_mark_is_as_before(self):
        self.stored(10)   # a pairing code's wait, or one stored by an earlier version
        self.assertNotIn("new_code", self.entry())
        self.new_pairing_code()

    def test_a_restart_keeps_the_refusal(self):
        self.slow_join()
        fresh = tp.PushState()   # what a new process starts with
        self.addCleanup(tp.join, fresh, None, 5)
        self.patch(tracker_web, "PUSH", fresh)
        self.assertIs(self.entry().get("new_code"), False)
        self.refused()

    def test_leave_hub_stays_and_join_hub_works_after_it(self):
        self.slow_join()
        self.assertEqual(self.post("/api/hub/leave", {"address": SLOW_URL}),
                         (200, {"ok": True, "message": LEFT("127.0.0.1")}))
        self.new_pairing_code()

    def test_a_second_join_code_is_still_accepted(self):
        real = tp.check_now
        hub = self.fake_hub()
        self.slow_join(hub.port)   # the wait is for this hub
        self.patch(tp, "check_now", real)
        hub.token = tok()
        line = th.make_join_line(["127.0.0.1"], hub.port, hub.token)
        self.assertEqual(self.post("/api/hub/join", {"address": line})[0], 200)
        self.assertEqual(tracker.pending_joins(), {})
        self.assertTrue(tracker.hub_tokens() == {hub.url: hub.token}, "the second code's token is not stored")


# ---------------------------------------------------------------- Task 3: Leave, rules, first run, gate, docstring

def LEFT(host):
    return f"Left {host}: this machine no longer sends to it."


def NOT_SENDING(host):
    return f"This machine does not send to {host}."


BAD_CHOICE = "The setup choice must be one of: single, create, join."
BAD_BODIES = (b"", b"{", b"[]", b"[" * 5000)


class Leave(JoinCase):
    def test_leaving_drops_the_saved_counts(self):
        """Also after a restart, when no send of this run knows the hub."""
        self.recorder()
        self.probe_ok()
        self.server()
        self.assertEqual(self.post("/api/hub/join", {"address": "office-laptop:47999"})[0], 200)
        name = tp._record_key(U, tracker.hub_tokens()[U])
        tracker.index_open()
        self.addCleanup(tracker.index_close)
        tracker._store.sent_save(name, {"at": 1.0, "count": 1, "sessions": {"s": "x"}})
        self.assertEqual(self.post("/api/hub/leave", {"address": U})[0], 200)
        self.assertIsNone(tracker._store.sent_load(name))

    def test_leave_route(self):
        self.recorder()
        self.probe_ok()
        self.server()
        self.assertEqual(self.post("/api/hub/join", {"address": "office-laptop:47999"})[0], 200)
        token = tracker.hub_tokens()[U]
        self.assertEqual(self.post("/api/hub/leave", {"address": U}),
                         (200, {"ok": True, "message": LEFT("office-laptop")}))
        self.assertEqual(read_json(self.machine_file())["hubs"], [])
        machine = read_json(self.machine_file())
        self.assertEqual(machine["hub_tokens"], {})
        self.assertNotIn("hub_pending", machine)
        self.assertEqual(self.hubs(), [])
        self.assertEqual(self.post("/api/hub/leave", {"address": U}),
                         (400, {"ok": False, "message": NOT_SENDING("office-laptop")}))
        self.assertEqual(self.post("/api/hub/leave", {"address": "office laptop"}),
                         (400, {"ok": False, "message": BAD_ADDRESS}))
        for body in BAD_BODIES + (b'{"address": 5}',):
            self.assertEqual(self.post("/api/hub/leave", body), (400, BAD_BODY))
        tracker.hub_store(U, tok(), pending=int(time.time()))   # an expired join: only its marker is left
        tracker.expire_pending(U)
        self.assertIs(tracker.pending_joins()[U]["expired"], True)
        self.assertEqual(self.post("/api/hub/leave", {"address": U}),
                         (200, {"ok": True, "message": LEFT("office-laptop")}))
        self.assertEqual(tracker.pending_joins(), {})
        self.patch(tracker, "hub_unstore", lambda url: (True, "Cannot read x (y)."))
        self.assertEqual(self.post("/api/hub/leave", {"address": U}),
                         (400, {"ok": False, "message": "Cannot read x (y)."}))
        self.assertIn("hub: left office-laptop from the page", self.log())
        self.assertFalse(token in self.log())

    def test_cli_both_ways_sender_side(self):
        self.recorder()
        self.probe_ok()
        self.server()
        self.assertEqual(self.post("/api/hub/join", {"address": U})[0], 200)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(tracker.main(["hub", "--remove", U]), 0)   # a page join removed on the command line
        self.assertEqual(self.hubs(), [])
        self.assertEqual(add_hub(U, tok()), 0)   # added on the command line, left on the page
        [entry] = self.hubs()
        self.assertEqual((entry["address"], entry["host"], entry["state"]), (U, "office-laptop", "sending"))
        self.assertEqual(self.post("/api/hub/leave", {"address": U})[0], 200)
        out = io.StringIO()
        with redirect_stdout(out):
            tracker.main(["hub"])
        self.assertFalse(any(line.strip().startswith(U) for line in out.getvalue().splitlines()), out.getvalue())
        self.assertEqual(self.post("/api/hub/join", {"address": V})[0], 200)   # a waiting join, then `hub --add`
        self.assertEqual(add_hub(V, tok()), 0)
        self.assertEqual([h["state"] for h in self.hubs() if h["address"] == V], ["sending"])
        self.assertEqual(tracker.pending_joins(), {})


class JoinRules(JoinCase):
    def test_join_refusals_store_nothing(self):
        probe = unittest.mock.Mock(wraps=REAL_PROBE)
        self.patch(tp, "probe_hub", probe)
        self.server()
        before = self.files()
        for address in ("office laptop", "", "ftp://x"):
            self.assertEqual(self.post("/api/hub/join", {"address": address}),
                             (400, {"ok": False, "message": BAD_ADDRESS}))
        for body in BAD_BODIES + (b'{"address": 5}', b'{"x": "a"}'):
            self.assertEqual(self.post("/api/hub/join", body), (400, BAD_BODY))
        probe.assert_not_called()
        self.assertEqual(self.files(), before)
        hub = self.fake_hub(status=200)
        self.assertEqual(self.post("/api/hub/join", {"address": hub.url}),
                         (400, {"ok": False, "message": NOT_USABLE("127.0.0.1",
                                                                   "answers HTTP 200, not as a tracker hub")}))
        self.assertEqual(self.files(), before)
        other = self.fake_hub()
        self.assertEqual(add_hub(other.url, tok()), 0)
        before = self.files()
        probe.reset_mock()
        self.assertEqual(self.post("/api/hub/join", {"address": other.url}),
                         (400, {"ok": False, "message": ALREADY("127.0.0.1")}))
        probe.assert_not_called()
        self.assertEqual(self.files(), before)
        os.remove(self.machine_file())
        before = self.files()
        self.assertEqual(self.post("/api/hub/join", {"address": "office-laptop:47999"}),
                         (400, {"ok": False, "message": NO_MACHINE}))
        probe.assert_not_called()
        self.assertEqual(self.files(), before)
        self.assertFalse(os.path.exists(self.machine_file()))
        self.assertEqual(push_threads(self.baseline), [])

    def test_bare_name_and_make_a_new_code(self):
        self.patch(tracker_web, "DEFAULT_PORT", 47999)
        probe = self.probe_ok()
        self.recorder()
        self.assertEqual(tracker.set_setup_choice("single"), "")
        self.server()
        status, first = self.post("/api/hub/join", {"address": "Office-Laptop"})
        self.assertEqual(status, 200, first)
        self.assertEqual(first["address"], U)
        probe.assert_called_once_with(U)
        self.assertEqual(read_json(self.machine_file())["hubs"], [{"url": U}])
        old, _ = th.read_pair_code(first["code"])
        status, second = self.post("/api/hub/join", {"address": U})   # Make a new code while the first one waits
        self.assertEqual(status, 200, second)
        self.assertNotEqual(second["code"], first["code"])
        new, _ = th.read_pair_code(second["code"])
        self.assertNotEqual(new["token"], old["token"])
        machine = read_json(self.machine_file())
        self.assertEqual(machine["hub_tokens"], {U: new["token"]})
        self.assertGreaterEqual(machine["hub_pending"][U]["created"], old["created"])
        self.assertFalse(self.in_files(old["token"]))
        self.assertEqual(tracker.setup_choice(), "single")
        self.assertTrue(poll(lambda: len(self.recorded) == 1, 5))
        time.sleep(0.2)
        self.assertEqual(len(self.recorded), 1)


class FirstRun(JoinCase):
    DATA_FILES = ("session-events.jsonl", "session-intent.jsonl", "tracker-legacy.json", "tracker-comments.json",
                  "tracker-wsl.json", "tracker-hub.json")

    def brand_new(self):
        os.remove(self.machine_file())
        for name in self.DATA_FILES:
            self.assertFalse(os.path.exists(os.path.join(self.personal, name)), name)

    def test_first_run_wired_at_start(self):
        first = unittest.mock.Mock(wraps=tracker.first_run_due)
        self.patch(tracker, "first_run_due", first)
        self.brand_new()
        seen = []
        self.assertEqual(self.run_serve(lambda stub: seen.append(tracker_web.FIRST_RUN)), 0)
        self.assertEqual(seen, [True])
        self.assertEqual(first.call_args_list, [unittest.mock.call(False)])
        self.assertIs(tracker_web.FIRST_RUN, False)
        th.add_machine("office laptop")   # hub mode on
        first.reset_mock()
        seen = []
        self.assertEqual(self.run_serve(lambda stub: seen.append(tracker_web.FIRST_RUN)), 0)
        self.assertEqual(self.addrs, [("0.0.0.0", self.port)])
        self.assertEqual(seen, [False])
        self.assertEqual(first.call_args_list, [unittest.mock.call(True)])
        self.assertIs(tracker_web.FIRST_RUN, False)

    def test_sessions_carry_first_run_until_a_choice(self):
        self.brand_new()
        seen = []
        self.assertEqual(self.run_serve(lambda stub: seen.append(tracker_web.FIRST_RUN)), 0)
        self.assertEqual(seen, [True])   # the run created the machine file of a new install
        before = read_json(self.machine_file())
        self.patch(tracker_web, "FIRST_RUN", True)   # the state of that run
        self.server()
        body, _ = self.sessions()
        self.assertIs(body["first_run"], True)
        _, setup, _ = self.setup()
        self.assertEqual((setup["first_run"], setup["choice"]), (True, None))
        self.assertEqual(self.post("/api/setup-choice", {"choice": "single"}), (200, {"ok": True}))
        self.assertEqual(read_json(self.machine_file()), dict(before, setup_choice="single"))
        self.assertNotIn("first_run", self.sessions()[0])
        _, setup, _ = self.setup()
        self.assertEqual((setup["first_run"], setup["choice"]), (False, "single"))
        seen = []
        self.assertEqual(self.run_serve(lambda stub: seen.append(tracker_web.FIRST_RUN)), 0)
        self.assertEqual(seen, [False])   # the recorded choice
        self.patch(tracker_web, "FIRST_RUN", False)
        write_json(self.machine_file(), before)
        self.assertNotIn("first_run", self.sessions()[0])

    def test_choice_values_and_bad_bodies(self):
        self.server()
        for choice in ("create", "join"):
            self.assertEqual(self.post("/api/setup-choice", {"choice": choice}), (200, {"ok": True}))
            self.assertEqual(tracker.setup_choice(), choice)
        self.assertEqual(self.post("/api/setup-choice", {"choice": "other"}),
                         (400, {"ok": False, "message": BAD_CHOICE}))
        for body in BAD_BODIES + (b'{"choice": 5}', b'{"x": "single"}'):
            self.assertEqual(self.post("/api/setup-choice", body), (400, BAD_BODY))
        os.remove(self.machine_file())
        status, answer = self.post("/api/setup-choice", {"choice": "single"})
        self.assertEqual(status, 400)
        self.assertTrue(answer["message"].startswith("Cannot read "), answer)
        self.assertFalse(os.path.exists(self.machine_file()))
        self.machine()   # no choice recorded
        self.probe_ok()
        self.recorder()
        self.assertEqual(self.post("/api/hub/join", {"address": "office-laptop:47999"})[0], 200)
        self.assertEqual(tracker.setup_choice(), "join")


class NetworkGate(JoinCase):
    hub_on = True

    def test_network_and_foreign_callers_403(self):
        self.server()
        before = self.files()
        mocks = []
        for target, name in ((tracker, "hub_store"), (tracker, "hub_unstore"), (tracker, "set_setup_choice"),
                             (tp, "probe_hub"), (tracker_web, "start_push")):
            mock = unittest.mock.Mock(side_effect=AssertionError(name))
            self.patch(target, name, mock)
            mocks.append(mock)
        routes = (("/api/hub/join", {"address": "office-laptop:47999"}), ("/api/hub/leave", {"address": U}),
                  ("/api/setup-choice", {"choice": "single"}))
        net = self.net()
        for path, body in routes:
            for host in (None, f"127.0.0.1:{self.port}", f"hub.example:{self.port}"):
                self.assertEqual(self.post(path, body, host=host), (403, FORBIDDEN), path)
        net.stop()
        for path, body in routes:
            self.assertEqual(self.post(path, body, token=None), (403, FORBIDDEN), path)
            self.assertEqual(self.post(path, body, token="wrong"), (403, FORBIDDEN), path)
            self.assertEqual(self.post(path, body, host=f"evil.example:{self.port}"), (403, FORBIDDEN), path)
        for mock in mocks:
            self.assertEqual(mock.call_count, 0)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.get("/ping")[0], 200)


class DocString(unittest.TestCase):
    def test_docstring_names_join(self):
        for phrase in ("/api/hub/join", "/api/hub/leave", "/api/setup-choice", "probe_hub", "Join hub",
                       "no push thread", "tracker_push.post", "/api/setup", "join code"):
            self.assertIn(phrase, tracker_web.__doc__)


# ---------------------------------------------------------------- Task 3: both directions against a real hub

HUB_CHILD = r"""
import json, os, socket, sys, threading
root, port = sys.argv[1], int(sys.argv[2])
sys.path.insert(0, root)
import tracker
tracker.PHONE_IMAGE = False
socket.gethostname = lambda: "home-desktop"
tracker.firewall_line = lambda *a, **kw: None
import tracker_hub as th
import tracker_web as w
if tracker.read_machine()[0] is None:
    sys.exit("no machine file")
th.set_hub_flag(True)
w.PORT = port
w.HUB = th.Hub()
w.HUB_ON = True
w.hub_addresses = lambda: ("127.0.0.1", [])
server = w.Server(("127.0.0.1", port), w.Handler)
print(json.dumps({"address": server.server_address[0], "token": w.TOKEN}), flush=True)
threading.Thread(target=server.serve_forever, daemon=True).start()
sys.stdin.read()
server.shutdown()
"""


class BothDirections(JoinCase):
    """The sender in this process, the hub a child process in its own home: both directions end to end."""

    def setUp(self):
        super().setUp()
        self.patch(tp, "PUSH_EVERY", 0.3)
        self.server()

    def start_hub(self, pre=None):
        """(hub url, hub page token, hub home). pre(port) runs with TRACKER_HOME = the hub home, before the start."""
        home = os.path.join(self.tmp, "hub", ".claude")
        self.hub_home = home
        os.makedirs(home)
        write_json(os.path.join(home, "tracker-machine.json"), {"id": "m-hub-1", "label": "home desktop",
                                                                "timezone": "UTC"})
        port = free_port()
        self.hub_port = port
        if pre is not None:
            with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": home}):
                pre(port)
        env = dict(os.environ, TRACKER_HOME=home, HOME=os.path.join(self.tmp, "hub"),
                   USERPROFILE=os.path.join(self.tmp, "hub"))
        env.pop("CLAUDE_CONFIG_DIR", None)
        env.pop("TRACKER_BACKUP", None)
        err = open(os.path.join(self.tmp, "hub-child.err"), "w")
        self.addCleanup(err.close)
        child = subprocess.Popen([sys.executable, "-c", HUB_CHILD, ROOT, str(port)], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=err, env=env, text=True)

        def end():
            try:
                child.stdin.close()
            except OSError:
                pass
            try:
                child.wait(10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
            child.stdout.close()
        self.addCleanup(end)
        info = json.loads(child.stdout.readline())
        self.assertTrue(info["address"].startswith("127.0.0.1"), info["address"])
        self.hub_url = f"http://127.0.0.1:{port}"
        self.hub_token = info["token"]
        self.assertTrue(poll(lambda: self.hub_get("/ping")[0] == 200, 15))
        return self.hub_url

    def hub_post(self, path, body):
        return call("POST", self.hub_url + path, body, {"X-Tracker-Token": self.hub_token})

    def hub_get(self, path):
        try:
            return call("GET", self.hub_url + path, timeout=5)
        except OSError:
            return None, None

    def hub_file(self):
        return read_json(os.path.join(self.hub_home, "tracker-hub.json"))

    def hub_log(self):
        return read_text(os.path.join(self.hub_home, "tracker.log"))

    def hub_machines(self):
        return {m["id"]: m["label"] for m in self.hub_get("/api/all")[1]["machines"]}

    def no_secret_in_logs(self, *secrets_):
        logs = self.log() + self.hub_log()
        for s in secrets_:
            self.assertFalse(s in logs)

    def test_hub_made_code_end_to_end(self):
        self.start_hub()
        status, made = self.hub_post("/api/hub/code", {})
        self.assertEqual((status, made["label"]), (200, ""))
        status, answer = self.post("/api/hub/join", {"address": f"127.0.0.1:{self.hub_port}", "code": made["code"]})
        self.assertEqual(status, 200, answer)
        self.assertEqual(set(answer), JOINED_KEYS)
        self.assertEqual(answer["message"], JOINED("127.0.0.1"))
        _, setup = self.hub_get("/api/setup")   # with no further step on the hub
        self.assertEqual(setup["codes"], [])
        self.assertEqual([(m["label"], m["bound"]) for m in setup["hub"]["machines"]], [("office laptop", True)])
        self.assertEqual(self.hub_machines().get(SEND_ID), "office laptop")
        [entry] = self.hub_file()["machines"]
        self.assertEqual(entry["machine_id"], SEND_ID)
        self.assertNotIn("pending", entry)
        self.assertTrue(poll(lambda: (self.hubs() or [{}])[0].get("state") == "sending", 5))
        self.assertEqual(read_json(self.machine_file())["hubs"], [{"url": self.hub_url}])
        self.assertNotIn("hub_pending", read_json(self.machine_file()))
        self.assertEqual(tracker.setup_choice(), "join", self.log()[-500:])
        self.no_secret_in_logs(made["code"], made["line"], made["code"][len(th.JOIN_CODE_PREFIX):])

    def test_pairing_code_end_to_end(self):
        self.start_hub()
        status, answer = self.post("/api/hub/join", {"address": f"127.0.0.1:{self.hub_port}"})
        self.assertEqual(status, 200, answer)
        self.assertEqual(set(answer), JOIN_KEYS)
        status, added = self.hub_post("/api/hub/accept", {"code": answer["code"]})
        self.assertEqual((status, added["label"]), (200, "office laptop"))
        self.assertTrue(poll(lambda: (self.hubs() or [{}])[0].get("state") == "sending", 10))
        self.assertTrue(poll(lambda: SEND_ID in self.hub_machines(), 10))
        self.assertNotIn("hub_pending", read_json(self.machine_file()))
        token = th.read_pair_code(answer["code"])[0]["token"]
        self.no_secret_in_logs(answer["code"], token)

    def test_used_expired_and_cancelled_codes_refused(self):
        old = {}

        def pre(port):
            made, problem = th.make_join_code(["127.0.0.1"], port, label="old",
                                              now=time.time() - th.PAIR_CODE_TTL - 5)
            self.assertEqual(problem, "")
            old.update(made)
        self.start_hub(pre)
        start = "127.0.0.1 did not accept this join code ("

        def refused(line):
            status, answer = self.post("/api/hub/join", {"address": line})
            self.assertEqual(status, 400, answer)
            self.assertTrue(answer["message"].startswith(start), answer)
            self.assertTrue(answer["message"].endswith("Nothing was stored."), answer)

        def nothing_stored():
            self.assertEqual(read_json(self.machine_file()).get("hubs", []), [])
            self.assertEqual(read_json(self.machine_file()).get("hub_tokens", {}), {})
        refused(old["line"])   # expired: the hub removes it from its file at that push
        self.assertNotIn(old["ref"], [e.get("ref") for e in self.hub_file()["machines"]])
        self.assertIn("hub: push refused from 127.0.0.1: expired join code", self.hub_log())
        self.assertFalse(os.path.exists(self.machine_file()) and read_json(self.machine_file()).get("hubs"))
        _, used = self.hub_post("/api/hub/code", {})   # used: another machine now holds the line
        self.assertEqual(self.post("/api/hub/join", {"address": used["line"]})[0], 200)
        self.assertEqual(self.post("/api/hub/leave", {"address": self.hub_url})[0], 200)
        write_json(self.machine_file(), {"id": "m-send-2", "label": "office laptop", "timezone": "UTC"})
        refused(used["line"])
        nothing_stored()
        _, cancelled = self.hub_post("/api/hub/code", {})   # cancelled before it was used
        self.assertEqual(self.hub_post("/api/hub/cancel", {"ref": cancelled["ref"]})[0], 200)
        refused(cancelled["line"])
        nothing_stored()
        _, setup = self.hub_get("/api/setup")
        self.assertEqual([m["label"] for m in setup["hub"]["machines"]], ["office laptop"])   # from the used code
        self.assertEqual(setup["codes"], [])
        self.no_secret_in_logs(old["line"], used["line"], cancelled["line"], used["code"], cancelled["code"])


if __name__ == "__main__":
    unittest.main()
