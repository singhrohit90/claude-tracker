"""Tests for plan 04.1-05 (SETUP-01, SETUP-02, SETUP-04, SETUP-05, SETUP-07, SETUP-09): the hub side of Hub setup in the
page server: GET /api/setup, POST /api/hub/create, /api/hub/stop, /api/hub/accept, /api/hub/remove, and the join-code
routes /api/hub/code and /api/hub/cancel.
Run: python -m unittest discover -s tests -p "test_web_setup_hub.py"

Every test runs in its own temp TRACKER_HOME with HOME and USERPROFILE beside it, CLAUDE_CONFIG_DIR and TRACKER_BACKUP
removed; the host name is patched to office-laptop, and tracker.firewall_line and tracker_web.restart_self are
patched (no PowerShell, no child process). Every server listens on a free 127.0.0.1 port, a network caller is
simulated by patching Handler._client_ip, and a _serve that asks for 0.0.0.0 gets a stub or a server forced onto
127.0.0.1. Tokens and codes are never put into a failure message.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import http.client
import io
import json
import os
import re
import secrets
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
import tracker_snapshot as ts  # noqa: E402
import tracker_hub as th  # noqa: E402

NET = "192.0.2.10"           # a documentation address: what a network client looks like to the gate
HUB_ID = "m-hub-1"           # this machine, the hub
SEND_ID = "m-send-1"         # the sending machine
HOST = "office-laptop"
CLOCK0 = 1796000000.0
FORBIDDEN = {"error": "forbidden"}
RESTARTING = {"ok": True, "message": "Restarting", "restart": True}
RESTART_BYTES = b'{"ok":true,"message":"Restarting"}'
RESTART_409 = {"error": "close the open diff viewer first (or press \u25a0 stop), then restart"}
REAL_FIREWALL_LINE = tracker.firewall_line
REAL_SERVER = tracker_web.Server
CODE_MADE = ("Paste the line into Join hub on the joining machine (or type one of these addresses there and paste "
             "the code): it starts sending at once, with nothing to paste back here. The code works once, within "
             f"{th.PAIR_CODE_TTL // 60} minutes.")


# ---------------------------------------------------------------- fixture helpers (copies, frozen files untouched)

def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def write_json(file, obj):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def write_bytes(file, data):
    with open(file, "wb") as f:
        f.write(data)


def read_text(file):
    if not os.path.exists(file):
        return ""
    with open(file, encoding="utf-8") as f:
        return f.read()


def read_bytes(file):
    with open(file, "rb") as f:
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


def wire(doc):
    """The bytes tracker_push.post sends for a body."""
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def snap_of(*items):
    return {"groups": {"running": list(items), "parked": [], "notparked": [], "done": []}, "areas": []}


def bearer(token):
    return {"Authorization": "Bearer " + token}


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


class SpyHub(th.Hub):
    """Appends "load" and "flush" to order."""

    def __init__(self, order):
        super().__init__()
        self.order = order

    def load(self):
        self.order.append("load")
        super().load()

    def flush(self, now=None):
        self.order.append("flush")
        super().flush(now)


class SetupCase(unittest.TestCase):
    """This machine ("home desktop", HUB_ID) as a page server with HUB_ON = hub_on; personal = <tmp>/.claude
    (TRACKER_HOME); the host name, the firewall query and the restart are patched; module state restored after each
    test."""
    hub_on = False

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
        self.patch(tracker_web, "HUB", SpyHub(self.order))
        self.patch(tracker_web, "HUB_ON", self.hub_on)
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
                            ("_setup_firewall", {})):
            self.patch(tracker_web, name, value)
        host = unittest.mock.patch("socket.gethostname", return_value=HOST)
        host.start()
        self.addCleanup(host.stop)
        self.firewall = unittest.mock.Mock(return_value=None)
        self.patch(tracker, "firewall_line", self.firewall)

    def patch(self, target, name, value):
        p = unittest.mock.patch.object(target, name, value, create=True)
        p.start()
        self.addCleanup(p.stop)
        return p

    def machine(self):
        write_json(os.path.join(self.personal, "tracker-machine.json"),
                   {"id": HUB_ID, "label": "home desktop", "timezone": "UTC"})

    def log(self):
        return read_text(os.path.join(self.personal, "tracker.log"))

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

    def raw(self, method, path, body=b"", headers=None, host=None, length=None):
        """One request with full control of Host and Content-Length: (status, headers, Set-Cookie values, body).
        host None: the usual one; a str: that one; False: none."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            c.putrequest(method, path, skip_host=host is not None, skip_accept_encoding=True)
            if isinstance(host, str):
                c.putheader("Host", host)
            if length is not None:
                c.putheader("Content-Length", length)
            elif body:
                c.putheader("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                c.putheader(k, v)
            c.endheaders()
            if body:
                c.send(body)
            r = c.getresponse()
            return (r.status, {k.lower(): v for k, v in r.getheaders()}, r.headers.get_all("Set-Cookie") or [],
                    r.read())
        except (OSError, http.client.BadStatusLine):
            return None, {}, [], b""
        finally:
            c.close()

    def post(self, path, body=b"", token=tracker_web.TOKEN, host=None):
        """(status, parsed answer) of a POST; body: bytes as they are, anything else as JSON."""
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        headers = {} if token is None else {"X-Tracker-Token": token}
        status, _, _, text = self.raw("POST", path, data, headers, host)
        try:
            return status, json.loads(text.decode("utf-8", "replace"))
        except ValueError:
            return status, text

    def get(self, path, headers=None, host=None):
        status, _, _, text = self.raw("GET", path, b"", headers or {}, host)
        try:
            return status, json.loads(text.decode("utf-8", "replace"))
        except ValueError:
            return status, text

    def setup(self, host=None, token=tracker_web.TOKEN):
        """(status, parsed body) of GET /api/setup, with the page token as the page sends it; None sends none."""
        headers = {} if token is None else {"X-Tracker-Token": token}
        return self.get("/api/setup", headers, host)

    def setup_text(self, token=tracker_web.TOKEN):
        headers = {} if token is None else {"X-Tracker-Token": token}
        return self.raw("GET", "/api/setup", headers=headers)[3].decode("utf-8", "replace")

    def allow_restart(self):
        self.patch(tracker_web, "restart_self", lambda: self.order.append("restart") or True)

    def record_join(self):
        order = self.order

        def join(*args):
            order.append("push-join")
            return True
        self.patch(tp, "join", join)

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
        """The real _serve in a daemon thread, its server forced onto 127.0.0.1; self.addrs holds what it asked for,
        self.results its return value, self.serving the thread."""
        addrs, servers, results = self.addrs, [], []
        self.results = results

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
        self.srv_list = servers

        def up():
            try:
                return call("GET", self.base + "/ping", timeout=2)[0] == 200
            except OSError:
                return False
        self.assertTrue(poll(up, 20))
        self.srv = servers[0]

    def item(self, sid, name="Check 1", **over):
        i = dict.fromkeys(ts.KEEP)
        i.update(kind="session", id=sid, name=name, cwd=os.path.join(self.tmp, "sub"), state="running",
                 start="2026-12-14T09:00:00+08:00", resume="claude --resume " + sid, headless=False, host="",
                 artifacts=[], cost=0.1 + 0.2, prev=[], comments=[], machine="office laptop", profile="personal",
                 asks=False)
        i.update(over)
        return i

    def sender(self, items, mid=SEND_ID, label="office laptop"):
        """A build callable as tracker_web.push_doc, for the machine mid."""
        return lambda: ts.make_doc(snap_of(*items), {}, info={"id": mid, "label": label, "timezone": "Europe/Paris"})

    def full(self, items=None, mid=SEND_ID, when=CLOCK0, label="office laptop"):
        """The bytes of a full push."""
        doc, digest, problem = self.sender(items or [self.item("s-a")], mid, label)()
        self.assertEqual(problem, "")
        return wire(dict(doc, sent=tp.utc_iso(when))), digest

    def push(self, token, mid=SEND_ID, label="office laptop"):
        """The status of one full push with this token."""
        return call("POST", self.base + "/api/push", self.full(mid=mid, label=label)[0], bearer(token))[0]

    def code(self, mid=SEND_ID, label="office laptop", created=None):
        """(pairing code, token) as the joining machine makes them; created now unless given."""
        token = secrets.token_urlsafe(32)
        made = int(time.time()) if created is None else created
        return th.make_pair_code(mid, label, token, made), token

    def all_labels(self):
        status, answer = call("GET", self.base + "/api/all")
        self.assertEqual(status, 200)
        return {m["id"]: m["label"] for m in answer["machines"]}


# ---------------------------------------------------------------- Task 1: Create hub, restart, join code

class Tracer(SetupCase):
    def test_create_hub_restarts_into_hub_mode(self):
        self.allow_restart()
        self.record_join()
        self.serve_live()
        self.assertEqual(self.addrs, [("127.0.0.1", self.port)])
        self.assertEqual(self.post("/api/hub/create"), (200, RESTARTING))
        self.serving.join(20)
        self.assertEqual(self.results, [0])
        self.assertEqual(self.order, ["push-join", "save", "restart"])
        self.assertEqual(self.log().count("page server restarting from the page"), 1)
        self.assertEqual(read_json(th.hub_path()), {"machines": [], "hub": True})
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            self.assertEqual(tracker.main(["hub-serve"]), 0)
        self.assertTrue(out.getvalue().splitlines()[0].startswith("Hub mode: on"))
        self.assertEqual(self.run_serve(), 0)
        self.assertEqual(self.addrs, [("0.0.0.0", self.port)])
        self.assertIs(tracker_web.HUB_ON, True)
        self.server()
        status, body = self.setup()
        self.assertEqual(status, 200)
        self.assertEqual(body["run"], tracker_web.RUN)
        hub = body["hub"]
        self.assertEqual((hub["on"], hub["flag"], hub["restart"]), (True, True, False))

    def test_restart_route_answers_unchanged(self):
        self.server()
        status, _, _, body = self.raw("POST", "/api/restart", b"", {"X-Tracker-Token": tracker_web.TOKEN})
        self.assertEqual(status, 200)
        self.assertEqual(body, RESTART_BYTES)
        self.assertIs(self.srv.restart, True)
        self.assertEqual(self.log().count("page server restarting from the page"), 1)
        self.server()
        with unittest.mock.patch.dict(tracker_web._runs, {"c:/repo": None}):
            status, _, _, body = self.raw("POST", "/api/restart", b"", {"X-Tracker-Token": tracker_web.TOKEN})
        self.assertEqual(status, 409)
        self.assertEqual(body, json.dumps(RESTART_409).encode())
        self.assertIs(getattr(self.srv, "restart", False), False)


class JoinCodeHub(SetupCase):
    hub_on = True

    def test_join_code_made_and_used_on_the_live_server(self):
        self.assertEqual(th.set_hub_flag(True), "")
        self.hub_patch = self.patch(tracker_web, "hub_addresses", lambda: (HOST, [NET]))
        self.server()
        hub = tracker_web.HUB
        status, made = self.post("/api/hub/code", {})
        self.assertEqual(status, 200)
        self.assertEqual(set(made), {"ok", "name", "ipv4", "port", "code", "line", "ref", "label", "valid_until",
                                     "message"})
        self.assertEqual((made["ok"], made["name"], made["ipv4"], made["port"], made["label"], made["message"]),
                         (True, HOST, [NET], self.port, "", CODE_MADE))
        fields, problem = th.read_join(made["line"])
        self.assertEqual(problem, "")
        self.assertEqual(fields["hosts"], [HOST, NET])
        self.assertEqual(fields["port"], self.port)
        token = fields["token"]
        self.assertEqual(made["code"], th.JOIN_CODE_PREFIX + token)
        entry = [e for e in read_json(th.hub_path())["machines"] if e.get("pending")][0]
        status, body = self.setup()
        self.assertEqual(body["codes"], [{"ref": made["ref"], "label": "", "created": entry["created"],
                                          "valid_until": made["valid_until"]}])
        self.assertEqual(body["hub"]["machines"], [])
        text = self.setup_text()
        self.assertFalse(token in text)
        self.assertFalse(made["code"] in text)
        self.assertFalse(made["line"] in text)
        self.assertEqual(self.push(token, label="home desktop"), 200)
        self.assertIs(tracker_web.HUB, hub)
        status, body = self.setup()
        self.assertEqual(body["codes"], [])
        self.assertEqual([(m["label"], m["bound"]) for m in body["hub"]["machines"]], [("home desktop", True)])
        self.assertEqual(self.all_labels().get(SEND_ID), "home desktop")
        self.assertEqual(self.push(token, mid="m-other", label="home desktop"), 403)
        log = self.log()
        self.assertIn(f"hub: join code made on the page (ref {made['ref']})", log)
        self.assertFalse(token in log)
        self.assertFalse(made["code"] in log)
        self.assertFalse(made["line"] in log)



# ---------------------------------------------------------------- Task 2: the hub block, Stop, join codes listed

ALREADY_HUB = "This machine is already a hub."
NOT_HUB = "This machine is not a hub."
STAYS_ON = "Hub mode stays on while machines are listed here: Remove them to stop being a hub."
PRODUCT_LINE = "Acme Guard runs the firewall here: no Windows rule is needed; run the check above"
HUB_KEYS = {"on", "flag", "restart", "name", "port", "address", "check", "firewall", "machines", "problem"}
MACHINE_KEYS = {"label", "created", "last_contact", "bound", "version"}
CODE_NOT_HUB = ("Only a hub makes a join code: press Create hub on this machine first (if you just did, wait "
                "for the restart).")
CODE_CANCELLED = "Join code cancelled: it no longer works."
NO_CODE = "No such join code: it was used, cancelled or has expired."
NO_ADDRESS = ("This machine has no name or IPv4 address another machine could use: check its network connection, "
              "then try again.")
CODE_KEYS = {"ref", "label", "created", "valid_until"}
BAD_BODY = {"error": "bad body"}


class SetupState(SetupCase):
    def test_not_a_hub_block(self):
        self.server()
        status, body = self.setup()
        self.assertEqual(status, 200)
        self.assertEqual(body["run"], tracker_web.RUN)
        self.assertEqual(body["hub"], {"on": False, "flag": False, "restart": False, "name": HOST, "port": self.port,
                                       "address": f"http://{HOST}:{self.port}",
                                       "check": f"Test-NetConnection {HOST} -Port {self.port}", "firewall": None,
                                       "machines": [], "problem": ""})
        self.assertIs(self.firewall.called, False)
        for name in (th.HUB_FILE, th.LOCK_FILE):
            self.assertFalse(os.path.exists(os.path.join(self.personal, name)))
        self.assertEqual(self.raw("GET", "/api/setup")[0], 200)   # no page token needed
        self.assertEqual(self.setup(host=f"evil.example:{self.port}"), (403, {"error": "host"}))

    def test_default_port_address(self):
        self.patch(tracker_web, "PORT", tracker_web.DEFAULT_PORT)
        hub = tracker_web.setup_state()["hub"]
        self.assertEqual(hub["address"], HOST)
        self.assertEqual(hub["check"], f"Test-NetConnection {HOST} -Port {tracker_web.DEFAULT_PORT}")
        self.patch(tracker_web, "PORT", 47999)
        hub = tracker_web.setup_state()["hub"]
        self.assertEqual(hub["address"], f"http://{HOST}:47999")

    def test_firewall_line_only_on_a_hub_and_cached(self):
        self.server()
        for _ in range(2):
            self.assertIsNone(self.setup()[1]["hub"]["firewall"])
        self.assertIs(self.firewall.called, False)
        self.assertEqual(th.set_hub_flag(True), "")
        self.firewall.return_value = PRODUCT_LINE
        for _ in range(3):
            self.assertEqual(self.setup()[1]["hub"]["firewall"], PRODUCT_LINE)
        self.assertEqual(self.firewall.call_args_list, [unittest.mock.call(self.port)])
        self.assertTrue(tracker_web._setup_firewall)
        self.assertEqual(self.run_serve(), 0)
        self.assertEqual(tracker_web._setup_firewall, {})
        self.firewall.side_effect = REAL_FIREWALL_LINE
        tracker_web._setup_firewall.clear()
        products = unittest.mock.Mock(return_value=["Acme Guard"])
        with unittest.mock.patch.object(tracker, "firewall_products", products):
            for _ in range(2):
                self.assertEqual(self.setup()[1]["hub"]["firewall"], PRODUCT_LINE if os.name == "nt" else None)
        self.assertLessEqual(products.call_count, 1)

    def test_machines_without_secrets(self):
        tracker_web.HUB_ON = True
        t1 = th.add_machine("office laptop")[0]
        code, t2 = self.code(label="work laptop")
        self.assertEqual(th.accept_code(code), ("work laptop", ""))
        key = th.viewer_key()[0]
        self.server()
        status, body = self.setup()
        text = self.setup_text()
        hub = body["hub"]
        listed = th.machine_list()[0]
        self.assertEqual([m["label"] for m in hub["machines"]], ["office laptop", "work laptop"])
        self.assertEqual([m["bound"] for m in hub["machines"]], [False, True])
        for m, e in zip(hub["machines"], listed):
            self.assertEqual(set(m), MACHINE_KEYS)
            self.assertEqual((m["created"], m["last_contact"]), (e["created"], e["last_contact"]))
        self.assertEqual(set(hub), HUB_KEYS)
        for secret in (tracker_web.TOKEN, t1, t2, th.token_hash(t1), th.token_hash(t2), key, code, "machine_id",
                       SEND_ID):
            self.assertFalse(secret in text)
        self.assertIsNone(re.search(r"[0-9a-f]{64}", text))

    def test_hub_file_problem_and_restart_flag(self):
        self.server()
        write_bytes(th.hub_path(), b"{")
        hub = self.setup()[1]["hub"]
        self.assertTrue(hub["problem"].startswith("tracker-hub.json cannot be read"))
        self.assertEqual((hub["machines"], hub["flag"], hub["restart"], hub["firewall"]), ([], False, False, None))
        os.remove(th.hub_path())
        tracker_web.HUB_ON = True
        self.assertIs(self.setup()[1]["hub"]["restart"], True)
        tracker_web.HUB_ON = False
        self.assertEqual(th.set_hub_flag(True), "")
        hub = self.setup()[1]["hub"]
        self.assertEqual((hub["restart"], hub["on"]), (True, False))


class FlagRoutes(SetupCase):
    def stat(self):
        return read_bytes(th.hub_path()), os.stat(th.hub_path()).st_mtime_ns

    def test_stop_keeps_machines(self):
        tracker_web.HUB_ON = True
        th.add_machine("office laptop")
        th.set_hub_flag(True)
        self.server()
        self.assertEqual(self.post("/api/hub/stop"), (200, RESTARTING))
        obj = read_json(th.hub_path())
        self.assertNotIn("hub", obj)
        self.assertEqual(len(obj["machines"]), 1)
        self.assertIs(th.hub_mode(), True)
        self.assertIs(self.srv.restart, True)
        self.assertIn("page server restarting from the page (Stop being a hub)", self.log())

    def test_nothing_to_change_no_restart(self):
        tracker_web.HUB_ON = True
        th.set_hub_flag(True)
        self.server()
        before = self.stat()
        self.assertEqual(self.post("/api/hub/create"), (200, {"ok": True, "message": ALREADY_HUB, "restart": False}))
        self.assertEqual(self.stat(), before)
        for name in (th.HUB_FILE, th.LOCK_FILE):
            if os.path.exists(os.path.join(self.personal, name)):
                os.remove(os.path.join(self.personal, name))
        tracker_web.HUB_ON = False
        self.assertEqual(self.post("/api/hub/stop"), (200, {"ok": True, "message": NOT_HUB, "restart": False}))
        for name in (th.HUB_FILE, th.LOCK_FILE):
            self.assertFalse(os.path.exists(os.path.join(self.personal, name)))
        tracker_web.HUB_ON = True
        th.add_machine("office laptop")
        before = self.stat()
        self.assertEqual(self.post("/api/hub/stop"), (200, {"ok": True, "message": STAYS_ON, "restart": False}))
        self.assertEqual(self.stat(), before)
        self.assertIs(getattr(self.srv, "restart", False), False)
        self.assertNotIn("restarting", self.log())
        os.remove(th.hub_path())
        tracker_web.HUB_ON = False
        self.assertEqual(th.set_hub_flag(True), "")
        self.server()
        self.assertEqual(self.post("/api/hub/create"), (200, RESTARTING))
        self.assertIs(self.srv.restart, True)

    def test_refusals_change_nothing(self):
        self.server()
        with unittest.mock.patch.dict(tracker_web._runs, {"c:/repo": None}):
            self.assertEqual(self.post("/api/hub/create"), (409, RESTART_409))
            self.assertFalse(os.path.exists(th.hub_path()))
            self.assertEqual(th.set_hub_flag(True), "")
            before = read_bytes(th.hub_path())
            self.assertEqual(self.post("/api/hub/stop"), (409, RESTART_409))
            self.assertEqual(read_bytes(th.hub_path()), before)
        write_bytes(th.hub_path(), b"{")
        status, answer = self.post("/api/hub/create")
        self.assertEqual(status, 400)
        self.assertIs(answer["ok"], False)
        self.assertTrue(answer["message"].startswith("tracker-hub.json cannot be read"))
        self.assertEqual(read_bytes(th.hub_path()), b"{")
        os.remove(th.hub_path())
        with unittest.mock.patch.object(th, "LOCK_WAIT", 0.3), th._hub_write_lock():
            status, answer = self.post("/api/hub/create")
        self.assertEqual(status, 400)
        self.assertIn("another process is changing it", answer["message"])
        self.assertFalse(os.path.exists(th.hub_path()))
        self.assertIs(getattr(self.srv, "restart", False), False)
        self.assertNotIn("restarting", self.log())

    def test_stop_hands_over_like_restart(self):
        self.assertEqual(th.set_hub_flag(True), "")
        self.allow_restart()
        self.record_join()
        self.serve_live()
        self.assertEqual(self.addrs, [("0.0.0.0", self.port)])
        self.assertIs(tracker_web.HUB_ON, True)
        self.assertEqual(self.post("/api/hub/stop"), (200, RESTARTING))
        self.serving.join(20)
        self.assertEqual(self.results, [0])
        self.assertEqual(self.order, ["load", "flush", "push-join", "save", "restart"])
        self.assertIs(th.hub_mode(), False)
        self.assertEqual(self.run_serve(), 0)
        self.assertEqual(self.addrs, [("127.0.0.1", self.port)])
        self.assertIs(tracker_web.HUB_ON, False)


class JoinCodeList(SetupCase):
    hub_on = True

    def setUp(self):
        super().setUp()
        self.hub_patch = self.patch(tracker_web, "hub_addresses", lambda: (HOST, [NET]))

    def pending(self):
        return [e for e in read_json(th.hub_path())["machines"] if e.get("pending")]

    def test_codes_listed_and_cancelled(self):
        tracker_web.HUB_ON = False
        self.server()
        self.assertEqual(self.setup()[1]["codes"], [])
        tracker_web.HUB_ON = True
        self.assertEqual(th.set_hub_flag(True), "")
        made = [self.post("/api/hub/code", body) for body in ({}, {"label": "spare"})]
        self.assertEqual([m[0] for m in made], [200, 200])
        made = [m[1] for m in made]
        status, body = self.setup()
        self.assertEqual([c["ref"] for c in body["codes"]], [m["ref"] for m in made])
        self.assertEqual([c["label"] for c in body["codes"]], ["", "spare"])
        for c in body["codes"]:
            self.assertEqual(set(c), CODE_KEYS)
        self.assertEqual(set(body["hub"]), HUB_KEYS)
        token = th.read_join(made[0]["line"])[0]["token"]
        self.assertEqual(self.post("/api/hub/cancel", {"ref": made[0]["ref"]}),
                         (200, {"ok": True, "message": CODE_CANCELLED}))
        self.assertEqual([c["ref"] for c in self.setup()[1]["codes"]], [made[1]["ref"]])
        self.assertEqual(self.post("/api/hub/cancel", {"ref": made[0]["ref"]}),
                         (400, {"ok": False, "message": NO_CODE}))
        for raw in (b"{}", b'{"ref": 5}', b"[" * 5000):
            self.assertEqual(self.post("/api/hub/cancel", raw), (400, BAD_BODY))
        self.assertEqual(self.push(token), 401)
        self.assertIn(f"hub: join code {made[0]['ref']} cancelled on the page", self.log())

    def test_code_refusals_and_hosts(self):
        self.server()
        for flag in (False, True):
            tracker_web.HUB_ON = False
            if flag:
                self.assertEqual(th.set_hub_flag(True), "")
            self.assertEqual(self.post("/api/hub/code", {}), (409, {"ok": False, "message": CODE_NOT_HUB}))
            self.assertEqual(th.pending_codes()[0], [])
        tracker_web.HUB_ON = True
        th.add_machine("office laptop")
        self.assertEqual(self.post("/api/hub/code", {"label": "Office Laptop"}),
                         (400, {"ok": False, "message": 'A machine labelled "Office Laptop" already exists.'}))
        self.assertEqual(self.post("/api/hub/code", {"label": "spare"})[0], 200)
        self.assertEqual(self.post("/api/hub/code", {"label": "SPARE"}),
                         (400, {"ok": False, "message": 'A machine labelled "SPARE" already exists.'}))
        status, answer = self.post("/api/hub/code", {"label": "a\tb"})
        self.assertEqual((status, answer),
                         (400, {"ok": False, "message": th.make_join_code(["x"], 1, label="a\tb")[1]}))
        for raw in ({"label": 5}, b"[]", b"x"):
            self.assertEqual(self.post("/api/hub/code", raw), (400, BAD_BODY))
        self.assertEqual(len(self.pending()), 1)
        self.patch(tracker_web, "hub_addresses", lambda: ("bad name", [NET]))
        status, answer = self.post("/api/hub/code", {})
        self.assertEqual(status, 200)
        self.assertEqual(th.read_join(answer["line"])[0]["hosts"], [NET])
        self.patch(tracker_web, "hub_addresses", lambda: ("bad name", []))
        self.assertEqual(self.post("/api/hub/code", {}), (400, {"ok": False, "message": NO_ADDRESS}))
        many = [f"192.0.2.{n}" for n in range(1, 21)]
        self.patch(tracker_web, "hub_addresses", lambda: (HOST, many))
        status, answer = self.post("/api/hub/code", {})
        self.assertEqual(status, 200)
        self.assertEqual(th.read_join(answer["line"])[0]["hosts"], [HOST] + many[:th.JOIN_HOSTS_MAX - 1])

    def test_hub_addresses_outbound_first_and_no_vethernet(self):
        self.hub_patch.stop()
        shown = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 0))
                 for a in ("172.22.96.1", "172.31.16.1", "10.0.0.5", "192.168.56.1")]
        with unittest.mock.patch("socket.getaddrinfo", return_value=shown), \
                unittest.mock.patch.object(tracker_web, "_virtual_ips", return_value=set()), \
                unittest.mock.patch.object(tracker_web, "_outbound_ip", return_value="10.0.0.5"):
            self.assertEqual(tracker_web.hub_addresses(), (HOST, ["10.0.0.5", "172.22.96.1", "172.31.16.1",
                                                                  "192.168.56.1"]))
        with unittest.mock.patch("socket.getaddrinfo", return_value=shown), \
                unittest.mock.patch.object(tracker_web, "_virtual_ips", return_value={"172.22.96.1", "172.31.16.1"}), \
                unittest.mock.patch.object(tracker_web, "_outbound_ip", return_value="10.0.0.5"):
            self.assertEqual(tracker_web.hub_addresses(), (HOST, ["10.0.0.5", "192.168.56.1"]))
        with unittest.mock.patch("socket.getaddrinfo", return_value=shown), \
                unittest.mock.patch.object(tracker_web, "_virtual_ips", return_value={"172.22.96.1", "10.0.0.5"}), \
                unittest.mock.patch.object(tracker_web, "_outbound_ip", return_value="172.22.96.1"):
            self.assertEqual(tracker_web.hub_addresses()[1][0], "172.22.96.1")   # the outbound address is never dropped
            self.assertIn("172.22.96.1", tracker_web.hub_addresses()[1])
        with unittest.mock.patch("socket.getaddrinfo", return_value=shown), \
                unittest.mock.patch.object(tracker_web, "_virtual_ips", return_value=set()), \
                unittest.mock.patch.object(tracker_web, "_outbound_ip", return_value=None):
            self.assertEqual(tracker_web.hub_addresses()[1][0], "172.22.96.1")   # no route known: the order stays
        everything = {"172.22.96.1", "172.31.16.1", "10.0.0.5", "192.168.56.1"}
        with unittest.mock.patch("socket.getaddrinfo", return_value=shown), \
                unittest.mock.patch.object(tracker_web, "_virtual_ips", return_value=everything), \
                unittest.mock.patch.object(tracker_web, "_outbound_ip", return_value=None):
            self.assertEqual(len(tracker_web.hub_addresses()[1]), 4)   # never drop them all

    def test_virtual_ips_from_ipconfig_text(self):
        text = ("Windows IP Configuration\r\n\r\nEthernet adapter Ethernet:\r\n\r\n"
                "   Connection-specific DNS Suffix  . :\r\n   IPv4 Address. . . . . . . . . . . : 10.0.0.5\r\n"
                "   Subnet Mask . . . . . . . . . . . : 255.255.255.0\r\n"
                "   Default Gateway . . . . . . . . . : 10.0.0.1\r\n\r\n"
                "Ethernet adapter vEthernet (WSL (Hyper-V firewall)):\r\n\r\n"
                "   IPv4 Address. . . . . . . . . . . : 172.22.96.1\r\n"
                "   Subnet Mask . . . . . . . . . . . : 255.255.240.0\r\n\r\n"
                "Ethernet adapter vEthernet (Default Switch):\r\n\r\n"
                "   IPv4 Address. . . . . . . . . . . : 172.31.16.1(Preferred) \r\n\r\n"
                "Wireless LAN adapter Wi-Fi:\r\n\r\n   IPv4 Address. . . . . . . . . . . : 192.168.1.20\r\n")
        self.assertEqual(tracker_web._vethernet_ips(text), {"172.22.96.1", "172.31.16.1"})
        self.assertEqual(tracker_web._vethernet_ips(""), set())
        with unittest.mock.patch.object(tracker_web.os, "name", "posix"), \
                unittest.mock.patch("subprocess.run", side_effect=AssertionError("ipconfig")):
            self.assertEqual(tracker_web._virtual_ips(), set())   # only Windows asks
        with unittest.mock.patch.object(tracker_web.os, "name", "nt"), \
                unittest.mock.patch("subprocess.run", side_effect=OSError):
            self.assertEqual(tracker_web._virtual_ips(), set())   # ipconfig failing leaves the list alone

    def test_vethernet_with_default_gateway_is_kept(self):
        text = ("Ethernet adapter vEthernet (External Switch):\r\n\r\n"
                "   IPv4 Address. . . . . . . . . . . : 10.0.0.5\r\n"
                "   Default Gateway . . . . . . . . . : 10.0.0.1\r\n\r\n"
                "Ethernet adapter vEthernet (Both Gateways):\r\n\r\n"
                "   IPv4 Address. . . . . . . . . . . : 10.0.1.5\r\n"
                "   Default Gateway . . . . . . . . . : fe80::1%12\r\n"
                "                                       10.0.1.1\r\n\r\n"
                "Ethernet adapter vEthernet (Default Switch):\r\n\r\n"
                "   IPv4 Address. . . . . . . . . . . : 172.31.16.1\r\n"
                "   Default Gateway . . . . . . . . . :\r\n\r\n"
                "Ethernet adapter vEthernet (WSL):\r\n\r\n"
                "   IPv4 Address. . . . . . . . . . . : 172.22.96.1\r\n\r\n"
                "Wireless LAN adapter Wi-Fi:\r\n\r\n   IPv4 Address. . . . . . . . . . . : 192.168.1.20\r\n"
                "   Default Gateway . . . . . . . . . : 192.168.1.1\r\n")
        self.assertEqual(tracker_web._vethernet_ips(text), {"172.31.16.1", "172.22.96.1"})

    def test_outbound_ip_sends_nothing(self):
        probe = unittest.mock.MagicMock()
        probe.__enter__.return_value = probe
        probe.getsockname.return_value = ("10.0.0.5", 51000)
        with unittest.mock.patch("socket.socket", return_value=probe):
            self.assertEqual(tracker_web._outbound_ip(), "10.0.0.5")
        probe.connect.assert_called_once_with(("192.0.2.1", 9))
        self.assertFalse(probe.send.called or probe.sendto.called)
        probe.getsockname.return_value = ("0.0.0.0", 0)
        with unittest.mock.patch("socket.socket", return_value=probe):
            self.assertIsNone(tracker_web._outbound_ip())
        with unittest.mock.patch("socket.socket", side_effect=OSError):
            self.assertIsNone(tracker_web._outbound_ip())

    def test_hub_addresses_without_loopback(self):
        self.hub_patch.stop()
        self.patch(tracker_web, "_virtual_ips", lambda: set())   # no ipconfig and no probe in this test
        self.patch(tracker_web, "_outbound_ip", lambda: None)
        def info(*addrs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 0)) for a in addrs]
        shown = info("127.0.0.1", "169.254.1.2", NET, NET, "198.51.100.7", "0.0.0.0")
        with unittest.mock.patch("socket.getaddrinfo", return_value=shown):
            self.assertEqual(tracker_web.hub_addresses(), (HOST, [NET, "198.51.100.7"]))
        with unittest.mock.patch("socket.getaddrinfo", side_effect=socket.gaierror), \
                unittest.mock.patch("socket.socket", side_effect=OSError):   # no route either: no fallback address
            self.assertEqual(tracker_web.hub_addresses(), (HOST, []))
        with unittest.mock.patch("socket.gethostname", side_effect=OSError):
            name, addrs = tracker_web.hub_addresses()
        self.assertEqual(name, "")


# ---------------------------------------------------------------- Task 3: accept, remove, the gate, the docstring

ACCEPT_NOT_HUB = ("Only a hub accepts a pairing code: press Create hub on this machine first (if you just did, wait "
                  "for the restart), then paste the code again.")
TURN_OFF = " Restart the page server (Settings > Server > Restart server) to turn hub mode off."
ERROR = "error, see tracker.log"


def ADDED(label):
    return f'Added "{label}": its sessions show on /all within {tp.PUSH_EVERY} seconds.'


def REMOVED(label):
    return f'Removed "{label}".'


def NO_MACHINE(label):
    return f'No machine labelled "{label}".'


def cli(*args):
    """(exit code, stdout) of tracker.main(["hub-serve", *args])."""
    out = io.StringIO()
    with unittest.mock.patch("sys.stdout", out):
        code = tracker.main(["hub-serve", *args])
    return code, out.getvalue()


class Accept(SetupCase):
    hub_on = True

    def test_accept_then_push_on_the_same_server(self):
        self.assertEqual(th.set_hub_flag(True), "")
        self.server()
        hub = tracker_web.HUB
        code, token = self.code()
        self.assertEqual(call("POST", self.base + "/api/push", self.full()[0], bearer(token)),
                         (401, {"error": "token"}))
        answer = self.post("/api/hub/accept", {"code": code})
        self.assertEqual(answer, (200, {"ok": True, "label": "office laptop", "message": ADDED("office laptop")}))
        entry = read_json(th.hub_path())["machines"][0]
        self.assertEqual((entry["machine_id"], entry["sha256"]), (SEND_ID, th.token_hash(token)))
        self.assertEqual(self.push(token), 200)
        self.assertIs(tracker_web.HUB, hub)
        self.assertEqual(self.all_labels().get(SEND_ID), "office laptop")
        log = self.log()
        self.assertIn('hub: machine "office laptop" added from a pairing code on the page', log)
        self.assertFalse(token in log)
        self.assertFalse(code in log)
        self.assertFalse(token in json.dumps(answer[1]))

    def test_accept_only_in_hub_mode(self):
        tracker_web.HUB_ON = False
        self.server()
        code, token = self.code()
        wrapped = unittest.mock.Mock(wraps=th.accept_code)
        self.patch(th, "accept_code", wrapped)
        for flag in (False, True):
            if flag:
                self.assertEqual(th.set_hub_flag(True), "")
            self.assertEqual(self.post("/api/hub/accept", {"code": code}),
                             (409, {"ok": False, "message": ACCEPT_NOT_HUB}))
        self.assertEqual(wrapped.call_count, 0)
        self.assertEqual(th.machine_list()[0], [])

    def test_refusals_and_bad_bodies(self):
        self.server()
        self.assertEqual(self.post("/api/hub/accept", {"code": "hello"}),
                         (400, {"ok": False, "message": th.PAIR_MALFORMED}))
        code, token = self.code()
        self.assertEqual(self.post("/api/hub/accept", {"code": code})[0], 200)
        self.assertEqual(self.post("/api/hub/accept", {"code": code}),
                         (400, {"ok": False, "message": th.PAIR_REUSED}))
        old, _ = self.code(mid="m-send-3", label="old laptop", created=int(time.time()) - th.PAIR_CODE_TTL - 5)
        status, answer = self.post("/api/hub/accept", {"code": old})
        self.assertEqual(status, 400)
        self.assertTrue(answer["message"].startswith("This pairing code has expired"))
        same, _ = self.code(mid="m-send-2", label="Office Laptop")
        self.assertEqual(self.post("/api/hub/accept", {"code": same}),
                         (400, {"ok": False, "message": 'A machine labelled "Office Laptop" already exists.'}))
        for raw in (b"", b"{", b"[]", b'{"code": 5}', b'{"text": "x"}', b"[" * 5000):
            self.assertEqual(self.post("/api/hub/accept", raw), (400, BAD_BODY))
        log = self.log()
        for secret in (token, code, old, same):
            self.assertFalse(secret in log)

    def test_unexpected_errors_log_the_type_only(self):
        self.server()
        code, token = self.code()
        with unittest.mock.patch.object(th, "accept_code", side_effect=ValueError(code)):
            self.assertEqual(self.post("/api/hub/accept", {"code": code}), (400, {"ok": False, "message": ERROR}))
        with unittest.mock.patch.object(th, "machine_list", side_effect=RuntimeError(token)):
            self.assertEqual(self.setup(), (500, {"error": ERROR}))
        log = self.log()
        self.assertIn("web /api/hub/accept error: ValueError", log)
        self.assertIn("web /api/setup error: RuntimeError", log)
        self.assertFalse(code in log)
        self.assertFalse(token in log)


class Remove(SetupCase):
    hub_on = True

    def test_stop_then_remove_last_machine_keeps_the_stop(self):
        th.add_machine("work laptop")
        self.assertEqual(th.set_hub_flag(True), "")
        self.server()
        with unittest.mock.patch.object(self.srv, "shutdown"):   # the restart Stop asks for must not end this server
            self.assertEqual(self.post("/api/hub/stop"), (200, RESTARTING))
            time.sleep(0.2)
        self.assertIs(th.hub_flag(), False)
        self.assertEqual(self.post("/api/hub/remove", {"label": "work laptop"}),
                         (200, {"ok": True, "message": REMOVED("work laptop") + TURN_OFF}))
        self.assertIs(th.hub_flag(), False)   # Remove never sets the flag: the earlier Stop stands
        self.assertIs(th.hub_mode(), False)

    def test_remove_route(self):
        t1 = th.add_machine("office laptop")[0]
        th.add_machine("work laptop")
        self.server()
        self.assertEqual(self.post("/api/hub/remove", {"label": "office laptop"}),
                         (200, {"ok": True, "message": REMOVED("office laptop")}))
        self.assertEqual(self.push(t1, mid="m-office"), 401)
        self.assertEqual(self.post("/api/hub/remove", {"label": "office laptop"}),
                         (400, {"ok": False, "message": NO_MACHINE("office laptop")}))
        self.assertEqual(self.post("/api/hub/remove", {"label": "work laptop"}),
                         (200, {"ok": True, "message": REMOVED("work laptop") + TURN_OFF}))
        for raw in (b"{}", b'{"label": 5}', b"[" * 5000):
            self.assertEqual(self.post("/api/hub/remove", raw), (400, BAD_BODY))
        self.assertIn('hub: machine "office laptop" removed on the page', self.log())


class CliBothWays(SetupCase):
    hub_on = True

    def test_page_added_cli_removed(self):
        self.assertEqual(th.set_hub_flag(True), "")
        self.server()
        code, token = self.code()
        self.assertEqual(self.post("/api/hub/accept", {"code": code})[0], 200)
        status, out = cli("--remove-machine", "office laptop")
        self.assertEqual(status, 0)
        self.assertIn("Removed office laptop.", out)
        self.assertEqual(self.setup()[1]["hub"]["machines"], [])
        self.assertEqual(self.push(token), 401)

    def test_cli_added_page_removed(self):
        self.assertEqual(th.set_hub_flag(True), "")
        self.server()
        status, out = cli("--add-machine", "office laptop")
        self.assertEqual(status, 0)
        token = re.search(r"hub --add \S+ --token (\S+)", out).group(1)
        machines = self.setup()[1]["hub"]["machines"]
        self.assertEqual([(m["label"], m["bound"]) for m in machines], [("office laptop", False)])
        self.assertEqual(self.post("/api/hub/remove", {"label": "office laptop"})[0], 200)
        self.assertFalse([ln for ln in cli()[1].splitlines() if ln.startswith("office laptop")])
        self.assertEqual(self.push(token), 401)


class SetupReadWithoutToken(SetupCase):
    def test_the_same_answer_without_the_firewall_line(self):
        self.assertEqual(th.set_hub_flag(True), "")
        self.firewall.return_value = PRODUCT_LINE
        self.server()
        answers = [self.setup(token=token) for token in (None, "wrong")]
        for status, without in answers:
            self.assertEqual(status, 200)
            self.assertIsNone(without["hub"]["firewall"])
        self.assertEqual(self.firewall.call_count, 0)
        status, full = self.setup()
        self.assertEqual(status, 200)
        self.assertEqual(full["hub"]["firewall"], PRODUCT_LINE)
        for _, without in answers:
            self.assertEqual(set(without), set(full))
            self.assertEqual(set(without["hub"]), set(full["hub"]))
        status, after = self.setup(token=None)
        self.assertEqual(status, 200)
        self.assertIsNone(after["hub"]["firewall"])
        self.assertEqual(self.firewall.call_count, 1)


class NetworkGate(SetupCase):
    hub_on = True

    def test_network_and_foreign_callers_403(self):
        self.assertEqual(th.set_hub_flag(True), "")
        self.server()
        code, token = self.code()
        before = read_bytes(th.hub_path())
        mocks = [self.patch(th, name, unittest.mock.Mock(side_effect=AssertionError(name)))
                 for name in ("set_hub_flag", "accept_code", "remove_machine")]
        mocks.append(self.patch(tracker_web.Handler, "_restart", unittest.mock.Mock(side_effect=AssertionError("r"))))
        mocks = [m.new for m in mocks]
        posts = (("/api/hub/create", {}), ("/api/hub/stop", {}), ("/api/hub/accept", {"code": code}),
                 ("/api/hub/remove", {"label": "office laptop"}))
        net = self.net()
        for host in (None, False, f"hub.example:{self.port}"):
            for headers in ({}, {"X-Tracker-Token": tracker_web.TOKEN}):
                self.assertEqual(self.get("/api/setup", headers, host), (403, FORBIDDEN))
        for path, body in posts:
            self.assertEqual(self.post(path, body), (403, FORBIDDEN))
        net.stop()
        for path, body in posts:
            for kw in ({"token": None}, {"token": "wrong-token-0000"}, {"host": f"evil.example:{self.port}"}):
                self.assertEqual(self.post(path, body, **kw)[0], 403)
        for m in mocks:
            self.assertEqual(m.call_count, 0)
        self.assertIs(self.firewall.called, False)
        self.assertEqual(read_bytes(th.hub_path()), before)
        self.assertIs(getattr(self.srv, "restart", False), False)
        self.assertEqual(self.get("/ping")[0], 200)


class DocString(unittest.TestCase):
    def test_docstring_names_setup(self):
        for phrase in ("/api/setup", "/api/hub/create", "/api/hub/accept", "/api/hub/remove", "/api/hub/code",
                       "join code", "hub flag", "firewall product query", "unless hub mode is on"):
            self.assertIn(phrase, tracker_web.__doc__)


class JoinCodeGate(SetupCase):
    hub_on = True

    def setUp(self):
        super().setUp()
        self.patch(tracker_web, "hub_addresses", lambda: (HOST, [NET]))

    def test_join_code_routes_refuse_the_network(self):
        self.assertEqual(th.set_hub_flag(True), "")
        self.server()
        ref = self.post("/api/hub/code", {})[1]["ref"]
        before = read_bytes(th.hub_path())
        mocks = [self.patch(th, name, unittest.mock.Mock(side_effect=AssertionError(name))).new
                 for name in ("make_join_code", "cancel_join_code")]
        posts = (("/api/hub/code", {}), ("/api/hub/cancel", {"ref": ref}))
        net = self.net()
        for path, body in posts:
            self.assertEqual(self.post(path, body), (403, FORBIDDEN))
        net.stop()
        for path, body in posts:
            for kw in ({"token": None}, {"token": "wrong-token-0000"}, {"host": f"evil.example:{self.port}"}):
                self.assertEqual(self.post(path, body, **kw)[0], 403)
        for m in mocks:
            self.assertEqual(m.call_count, 0)
        self.assertEqual(read_bytes(th.hub_path()), before)

    def test_join_code_machine_removed_both_ways_and_old_file(self):
        self.assertEqual(th.set_hub_flag(True), "")
        self.server()
        made = [self.post("/api/hub/code", {"label": label})[1] for label in ("home desktop", "work laptop")]
        tokens = [th.read_join(m["line"])[0]["token"] for m in made]
        self.assertEqual(self.push(tokens[0], label="home desktop"), 200)
        self.assertEqual(self.push(tokens[1], mid="m-send-2", label="work laptop"), 200)
        self.assertEqual(cli("--remove-machine", "home desktop")[0], 0)
        self.assertEqual(self.post("/api/hub/remove", {"label": "work laptop"})[0], 200)
        self.assertEqual(self.push(tokens[0], label="home desktop"), 401)
        self.assertEqual(self.push(tokens[1], mid="m-send-2", label="work laptop"), 401)
        self.assertEqual(self.setup()[1]["hub"]["machines"], [])
        for name in (th.HUB_FILE, th.LOCK_FILE):
            if os.path.exists(os.path.join(self.personal, name)):
                os.remove(os.path.join(self.personal, name))
        old = [{"label": label, "sha256": th.token_hash(secrets.token_urlsafe(32)), "machine_id": None,
                "created": tp.utc_iso(time.time())} for label in ("first laptop", "second laptop")]
        write_json(th.hub_path(), {"machines": old})
        self.assertEqual(cli()[1].splitlines()[0], "Hub mode: on (2 machines)")
        self.assertEqual(self.post("/api/hub/code", {})[0], 200)
        self.assertEqual(cli()[1].splitlines()[0], "Hub mode: on (2 machines)")
        status, body = self.setup()
        self.assertEqual([m["label"] for m in body["hub"]["machines"]], ["first laptop", "second laptop"])
        self.assertEqual(len(body["codes"]), 1)
        self.assertEqual(read_json(th.hub_path())["machines"][:2], old)
