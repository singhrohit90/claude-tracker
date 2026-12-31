"""Tests for plan 05.1-06 (CFG-03): the page server start from the states users really have (a sender with hubs and
profiles in tracker-config.json, a hub with profiles, a brand-new home, a config from before this phase) runs the
one-time move of "hubs" and "profiles" into tracker-machine.json before the push thread starts, keeps pushing to the
same hub with the same token, writes nothing when there is nothing to move and never stops on a failing move; a page
Join from a brand-new home still pushes (D-38).
Run: python -m unittest discover -s tests -p "test_web_connections.py"

Every test runs in its own temp TRACKER_HOME (<tmp>/.claude) with HOME and USERPROFILE = <tmp>, CLAUDE_CONFIG_DIR and
TRACKER_BACKUP removed; the host name is patched to office-laptop. _serve runs in-process with a stub Server that
binds nothing; the only real requests go to a Server on a free 127.0.0.1 port. tp.post fails the test if called,
tp.sync_now and tp.probe_hub are patched where a test reaches them, and tp.pusher is a recorder wherever a push thread
can start. Every token is made up.

Harness copied from tests/test_web_setup_join.py (JoinCase), tests/test_web_profiles.py (ServeMachineFile's
ensure_machine wrapper) and tests/test_web_push.py (stub, run_serve) with these changes: the machine file is written
by each test, not by setUp; a work profile folder is made; tracker._prev is saved, emptied and restored with
tracker._alias; tp.post fails the test if called; the stub's server_close records nothing; run_serve also records the
one-time move ("move") and the push thread start ("push-start"), wrapping whatever those functions are at call time,
and does not clear the order.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import http.client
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

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot
import tracker_web  # noqa: E402
import tracker_push as tp  # noqa: E402
import tracker_hub as th  # noqa: E402

HOST = "office-laptop"
SEND_ID = "m-send-1"
HUB_ID = "m-hub-1"
HOME_HUB = "http://home-desktop:47999"
FAKE_TOKEN = "t" * 43
MARK = "ZQ<b>9"
AREAS = [{"name": "alpha", "env": "windows", "folders": ["C:/code/alpha"]},
         {"name": "Büro", "env": "wsl", "folders": ["~/buero"]}]
SENDER_MACHINE = {"id": SEND_ID, "label": "office laptop", "timezone": "UTC", "hub_tokens": {HOME_HUB: FAKE_TOKEN}}
HUB_MACHINE = {"id": HUB_ID, "label": "home desktop", "timezone": "UTC"}
REAL_SERVER = tracker_web.Server
MOVED = "connections: moved "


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
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "wb") as f:
        f.write(data)


def read_bytes(file):
    with open(file, "rb") as f:
        return f.read()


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


def poll(fn, deadline):
    """fn() until it is truthy or deadline seconds pass (0.05 s steps); its last value."""
    end_at = time.monotonic() + deadline
    while True:
        v = fn()
        if v or time.monotonic() >= end_at:
            return v
        time.sleep(0.05)


_T_STATE = ("_alias", "_last_good", "_last_good_by", "_found", "_ask_files", "_ask_text", "_wsl_projects",
            "_profile_projects", "_prev")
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


def pairs(hubs):
    """[(url, token)] of a hub list."""
    return [(h["url"], h["token"]) for h in hubs]


class ServeCase(unittest.TestCase):
    """This machine as a page server started by _serve with a stub Server; personal = <tmp>/.claude (TRACKER_HOME),
    work = <tmp>/.claude-work; the host name, the firewall query, the restart and the network are patched; module
    state restored after each test. The machine file and the config are written by each test."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.personal = os.path.join(self.tmp, ".claude")
        os.makedirs(self.personal)
        self.work = os.path.join(self.tmp, ".claude-work")
        os.makedirs(self.work)
        patch_env(self, self.personal, self.tmp)
        self.patch(tracker_web, "diff_installed", lambda *a, **kw: False)
        _save_state(self, tracker, _T_STATE)
        _save_state(self, tracker_web, _W_STATE)
        tracker._alias, tracker._last_good, tracker._prev = {}, {}, {}
        for cache in (tracker._last_good_by, tracker._found, tracker._ask_files, tracker._ask_text,
                      tracker_web._push_wsl, tracker_web._push_seen):
            cache.clear()
        tracker_web._page_wsl[0] = 0.0
        self.state = tp.PushState()
        self.patch(tracker_web, "PUSH", self.state)
        self.addCleanup(tp.join, self.state, None, 5)
        self.order, self.said = [], []
        self.recorded = []
        self.patch(tracker_web, "HUB", th.Hub())
        self.patch(tracker_web, "HUB_ON", False)
        root = os.path.normcase(os.path.abspath(self.tmp))
        for p in (tracker.default_home(), tracker.machine_path(), tracker.shared_path("tracker-config.json"),
                  tracker.path("tracker.log"), th.hub_path(), th.store_path()):
            p = os.path.normcase(os.path.abspath(p))
            self.assertEqual(os.path.commonpath([p, root]), root, p)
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
        self.patch(tp, "post", unittest.mock.Mock(side_effect=AssertionError("network")))
        self.profiles_value = [{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": "work"}]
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

    # files
    @property
    def mfile(self):
        return os.path.join(self.personal, "tracker-machine.json")

    @property
    def cfile(self):
        return os.path.join(self.personal, "tracker-config.json")

    def machine(self, obj):
        write_json(self.mfile, obj)

    def config(self, obj):
        data = json.dumps(obj, indent=2, ensure_ascii=False).encode("utf-8")
        write_bytes(self.cfile, data)
        return data

    def sender_config(self):
        return {"hubs": [{"url": HOME_HUB}], "profiles": self.profiles_value, "areas": AREAS}

    def sender(self):
        """The sender state from before this phase: hubs and profiles in tracker-config.json, the token in
        tracker-machine.json. Returns the config bytes."""
        data = self.config(self.sender_config())
        self.machine(SENDER_MACHINE)
        return data

    def baks(self):
        return sorted(n for n in os.listdir(self.personal) if n.startswith("tracker-config.json.bak-"))

    def kept(self):
        """{name: (bytes, st_mtime_ns)} of the config and machine files and their backups."""
        out = {}
        for n in os.listdir(self.personal):
            if n.startswith("tracker-config.json") or n.startswith("tracker-machine.json"):
                p = os.path.join(self.personal, n)
                out[n] = (read_bytes(p), os.stat(p).st_mtime_ns)
        return out

    def log(self):
        return read_text(os.path.join(self.personal, "tracker.log"))

    def lines(self, text):
        """The tracker.log lines that contain text."""
        return [line for line in self.log().splitlines() if text in line]

    # requests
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

    def recorder(self):
        """tracker_push.pusher stand-in: records its thread and args, then waits on the stop event (at most 10 s)."""
        rec = self.recorded

        def pusher(*args):
            me = threading.current_thread()
            rec.append({"thread": me, "name": me.name, "daemon": me.daemon, "args": args})
            args[0].wait(10)
        self.patch(tp, "pusher", pusher)
        return rec

    def probe_ok(self):
        """tp.probe_hub patched to a Mock that answers (True, "reachable")."""
        mock = unittest.mock.Mock(return_value=(True, "reachable"))
        self.patch(tp, "probe_hub", mock)
        self.patch(tp, "hub_kind", lambda url, timeout=None: "old")   # no connection to a made-up name
        self.patch(tp, "hub_proves", lambda url, token, timeout=None: False)
        return mock

    # the server start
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
        """One tracker_web._serve(["--no-browser"]) with the stub Server; ensure_machine, the one-time move and the
        push thread start (whatever they are now) append "machine", "move" and "push-start" to self.order, then
        call through. Returns _serve's result."""
        order = self.order

        def wrap(fn, step):
            def call(*a, **kw):
                order.append(step)
                return fn(*a, **kw)
            return call
        with unittest.mock.patch.object(tracker, "ensure_machine", wrap(tracker.ensure_machine, "machine")), \
                unittest.mock.patch.object(tracker, "migrate_connections",
                                           wrap(tracker.migrate_connections, "move")), \
                unittest.mock.patch.object(tracker_web, "start_push", wrap(tracker_web.start_push, "push-start")), \
                unittest.mock.patch.object(tracker_web, "Server", self.stub(serve)):
            return tracker_web._serve(["--no-browser"])


# ---------------------------------------------------------------- Task 1: tracer

class Tracer(ServeCase):
    def test_a_senders_server_start_moves_once_and_still_pushes(self):
        # 1. the sender state: both connections read from the config; a read moves nothing
        before = self.sender()
        self.recorder()
        sync = unittest.mock.Mock(side_effect=lambda state, build, hubs: [{"ok": True} for _ in hubs])
        self.patch(tp, "sync_now", sync)
        self.assertEqual(tracker.connection_state()["from"], {"hubs": "config", "profiles": "config"})
        cfg0, hubs0, problem0 = tracker.push_config()
        self.assertEqual(pairs(hubs0), [(HOME_HUB, FAKE_TOKEN)])
        self.assertEqual(problem0, "")
        self.assertEqual(read_bytes(self.cfile), before)

        # 2. one server start; Sync now while it serves
        self.assertEqual(self.run_serve(lambda stub: setattr(self, "synced",
                                                             (self.server(), self.post("/api/sync", b""))[1])), 0)

        # 3. the move: both values in the machine file, the config without them, its old bytes kept twice
        self.assertEqual(read_json(self.mfile).get("hubs"), [{"url": HOME_HUB}])
        self.assertEqual(read_json(self.mfile), dict(SENDER_MACHINE, hubs=[{"url": HOME_HUB}],
                                                     profiles=self.profiles_value))
        self.assertEqual(read_json(self.cfile), {"areas": AREAS})
        self.assertEqual(read_bytes(self.cfile + ".last"), before)
        self.assertEqual(len(self.baks()), 1)
        self.assertEqual(read_bytes(os.path.join(self.personal, self.baks()[0])), before)

        # 4. logged once per key, never the token
        self.assertEqual(len(self.lines(MOVED + '"hubs" from ')), 1, self.log())
        self.assertEqual(len(self.lines(MOVED + '"profiles" from ')), 1, self.log())
        self.assertNotIn(FAKE_TOKEN, self.log())

        # 5. the move runs after the bind and the machine file, before the push thread and the serve
        self.assertEqual(self.order[:2], ["bind", "machine"])
        self.assertLess(self.order.index("move"), self.order.index("push-start"))
        self.assertLess(self.order.index("push-start"), self.order.index("serve"))

        # 6. the push thread started once and reads the same hub and token
        self.assertTrue(poll(lambda: len(self.recorded) == 1, 5))
        rec = self.recorded[0]
        self.assertEqual(rec["name"], "tracker-push")
        self.assertIs(rec["args"][1], tracker_web.PUSH)
        self.assertEqual(pairs(rec["args"][3]()), [(HOME_HUB, FAKE_TOKEN)])

        # 7. Sync now reached the same hub with the same token
        self.assertEqual(self.synced, (200, {"ok": True, "hubs": [{"ok": True}]}))
        self.assertEqual(sync.call_count, 1)
        self.assertEqual(pairs(sync.call_args[0][2]), [(HOME_HUB, FAKE_TOKEN)])

        # 8. after the run: the readers take the machine file
        cfg, hubs, problem = tracker.push_config()
        self.assertEqual((cfg, problem), ({"areas": AREAS}, ""))
        self.assertEqual(pairs(hubs), [(HOME_HUB, FAKE_TOKEN)])
        self.assertEqual(tracker.connection_state(), {"hubs": [{"url": HOME_HUB}], "profiles": self.profiles_value,
                                                      "from": {"hubs": "machine", "profiles": "machine"},
                                                      "problem": ""})

        # 9. a second start moves nothing and writes nothing
        k0 = self.kept()
        moved = len(self.lines("connections: moved"))
        self.order.clear()
        self.assertEqual(self.run_serve(), 0)
        self.assertEqual(self.order, ["bind", "machine", "move", "push-start", "serve"])
        self.assertEqual(self.kept(), k0)
        self.assertEqual(len(self.baks()), 1)
        self.assertEqual(len(self.lines("connections: moved")), moved)


# ---------------------------------------------------------------- the other starting states

class ServerStart(ServeCase):
    def test_nothing_to_move_keeps_the_start_order(self):
        # a brand-new home: ensure_machine runs once, the move writes and logs nothing
        self.assertEqual(self.run_serve(), 0)
        self.assertEqual(self.order, ["bind", "machine", "move", "serve"])
        self.assertEqual(set(read_json(self.mfile)), {"id", "label", "timezone", "new_install"})
        self.assertFalse(os.path.exists(self.cfile))
        self.assertFalse(os.path.exists(self.cfile + ".last"))
        self.assertEqual(self.baks(), [])
        self.assertEqual(self.lines("connections:"), [])

        # a config from before this phase without hubs or profiles: both files keep their bytes and times
        self.machine(SENDER_MACHINE)
        self.config({"areas": AREAS, "notify_after": 5})
        k0 = self.kept()
        self.recorder()
        self.order.clear()
        self.assertEqual(self.run_serve(), 0)
        self.assertEqual(self.order, ["bind", "machine", "move", "serve"])
        self.assertEqual(self.kept(), k0)
        self.assertEqual(self.baks(), [])
        self.assertEqual(self.lines("connections:"), [])
        self.assertEqual(self.recorded, [])

    def test_a_failing_move_never_stops_the_server(self):
        before = self.sender()
        m0 = read_bytes(self.mfile)
        self.recorder()
        with unittest.mock.patch.object(tracker, "migrate_connections",
                                        unittest.mock.Mock(side_effect=RuntimeError(MARK))):
            self.assertEqual(self.run_serve(), 0)
        self.assertIn("serve", self.order)
        self.assertEqual(len([line for line in self.log().splitlines()
                              if line.endswith("page server: connections not moved: RuntimeError")]), 1, self.log())
        self.assertNotIn(MARK.lower(), self.log().lower())
        self.assertNotIn(FAKE_TOKEN, self.log())
        self.assertEqual(read_bytes(self.cfile), before)
        self.assertEqual(read_bytes(self.mfile), m0)
        self.assertTrue(poll(lambda: len(self.recorded) == 1, 5))
        self.assertEqual(pairs(self.recorded[0]["args"][3]()), [(HOME_HUB, FAKE_TOKEN)])

        # the real move with a machine file it cannot use: nothing written, the server still serves
        write_bytes(self.mfile, b"{")
        before = self.config(self.sender_config())
        self.order.clear()
        self.assertEqual(self.run_serve(), 0)
        self.assertIn("serve", self.order)
        self.assertEqual(read_bytes(self.cfile), before)
        self.assertEqual(read_bytes(self.mfile), b"{")
        self.assertFalse(os.path.exists(self.cfile + ".last"))
        self.assertEqual(self.baks(), [])
        self.assertTrue(self.lines("connections: not moved: Cannot read "), self.log())

    def test_a_hubs_server_start_moves_the_profiles(self):
        self.patch(th, "hub_mode", lambda: True)
        self.machine(HUB_MACHINE)
        before = self.config({"profiles": self.profiles_value, "areas": AREAS})
        self.assertEqual([s["label"] for s in tracker.profiles()[0]], ["personal", "work"])
        self.recorder()
        self.assertEqual(self.run_serve(), 0)
        self.assertIn("serve", self.order)
        self.assertEqual(read_json(self.mfile), dict(HUB_MACHINE, profiles=self.profiles_value))
        self.assertEqual(read_json(self.cfile), {"areas": AREAS})
        self.assertEqual(read_bytes(self.cfile + ".last"), before)
        self.assertEqual(len(self.baks()), 1)
        self.assertEqual(read_bytes(os.path.join(self.personal, self.baks()[0])), before)
        self.assertEqual(tracker.connection_state(), {"hubs": None, "profiles": self.profiles_value,
                                                      "from": {"hubs": "", "profiles": "machine"}, "problem": ""})
        self.assertEqual([s["label"] for s in tracker.profiles()[0]], ["personal", "work"])
        self.assertEqual(len(self.lines(MOVED + '"profiles" from ')), 1, self.log())
        self.assertEqual(self.lines(MOVED + '"hubs"'), [])
        self.assertEqual(self.recorded, [])


class FreshJoin(ServeCase):
    def test_a_page_join_from_a_fresh_home_still_pushes(self):
        self.probe_ok()
        self.recorder()
        self.assertEqual(self.run_serve(lambda stub: setattr(
            self, "joined", (self.server(), self.post("/api/hub/join", {"address": "home-desktop:47999"}))[1])), 0)
        self.assertEqual(self.joined[0], 200, self.joined)
        self.assertIs(self.joined[1]["ok"], True)
        self.assertEqual(self.joined[1]["address"], HOME_HUB)
        self.assertEqual(read_json(self.cfile), {})
        self.assertFalse(os.path.exists(self.cfile + ".last"))
        self.assertEqual(self.baks(), [])
        machine = read_json(self.mfile)
        self.assertEqual(machine["hubs"], [{"url": HOME_HUB}])
        token = machine["hub_tokens"][HOME_HUB]
        self.assertEqual(len(token), 43)
        cfg, hubs, problem = tracker.push_config()
        self.assertEqual((cfg, problem), ({}, ""))
        self.assertNotEqual(problem, tracker.CONFIG_MISSING)
        self.assertEqual(pairs(hubs), [(HOME_HUB, token)])
        self.assertTrue(poll(lambda: len(self.recorded) == 1, 5))
        self.assertFalse(any(token in line for line in self.log().splitlines()))


if __name__ == "__main__":
    unittest.main()
