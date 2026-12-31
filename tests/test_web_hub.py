"""Tests for hub mode in the page server (tracker_web.py; phase 3, plan 03-07): the bind rule, the network gate,
POST /api/push, GET /all and /api/all, the viewer key, POST /api/check, the asks join, the store across start, stop
and restart, and the phase 2 sender against this hub end to end.
Run: python -m unittest discover -s tests -p "test_web_hub.py"

Every test runs in its own temp TRACKER_HOME, with HOME and USERPROFILE temp and CLAUDE_CONFIG_DIR and TRACKER_BACKUP
removed. Every server listens on 127.0.0.1 only; a network request is simulated by patching
tracker_web.Handler._client_ip. No test binds 0.0.0.0 or reads the real ~/.claude or ~/.claude-work.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import builtins
import copy
import datetime as dt
import http.client
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
import unittest.mock
import urllib.error
import urllib.parse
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

T0 = dt.datetime(2026, 11, 29, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
UTC_ISO = r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$"
WRONG = "wrong-token-0000"
NET = "192.0.2.10"           # a documentation address: what a network client looks like to the gate
HUB_ID = "m-hub-1"           # this machine, the hub
SEND_ID = "m-send-1"         # the sending machine
CLOCK0 = 1796000000.0
ALL_FILE = os.path.join(ROOT, "tracker_all.html")
BLOCK_KEYS = {"id", "label", "own", "sender_label", "timezone", "version", "last_contact", "received", "stale",
              "problem", "rows"}
FORBIDDEN = {"error": "forbidden"}
REAL_ALREADY_RUNNING = tracker_web.already_running


# ---------------------------------------------------------------- fixture helpers (copies, frozen files untouched)

def at(minutes):
    return (T0 + dt.timedelta(minutes=minutes)).isoformat()


def start(sid, m, pid=100, source="startup", cwd=r"C:\p", entry="cli"):
    return {"at": at(m), "event": "start", "session_id": sid, "source": source, "cwd": cwd,
            "pid": pid, "entrypoint": entry}


def end(sid, m, reason="prompt_input_exit", pid=100):
    return {"at": at(m), "event": "end", "session_id": sid, "reason": reason, "pid": pid}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def append_jsonl(file, rows):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "a", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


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


# module state that the other test files also use (one process runs every test file)
_T_STATE = ("_alias", "_last_good", "_last_good_by", "_found", "_ask_files", "_ask_text", "_wsl_projects",
            "_profile_projects")
_W_STATE = ("_repos_cache", "_diff_cache", "_page_wsl", "_refused", "_areas_seen", "_push_seen", "_push_wsl",
            "_hub_state", "_all_seen")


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


class HubCase(unittest.TestCase):
    """This machine ("home desktop", HUB_ID) as a page server with HUB_ON = hub_on and its own th.Hub(); personal =
    <tmp>/.claude (TRACKER_HOME); module state restored after each test."""
    hub_on = True

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.personal = os.path.join(self.tmp, ".claude")
        self.proj_a = os.path.join(self.tmp, "proj-a")
        self.proj_b = os.path.join(self.tmp, "proj-b")
        for d in (self.personal, self.proj_a, self.proj_b):
            os.makedirs(d)
        patch_env(self, self.personal, self.tmp)
        self.patch(tracker_web, "diff_installed", lambda *a, **kw: False)
        _save_state(self, tracker, _T_STATE)
        _save_state(self, tracker_web, _W_STATE)
        tracker._alias, tracker._last_good = {}, {}
        for cache in (tracker._last_good_by, tracker._found, tracker._ask_files, tracker._ask_text,
                      tracker_web._push_wsl, tracker_web._push_seen):
            cache.clear()
        tracker_web._page_wsl[0] = 0.0   # stale, as in a new server process
        self.state = tp.PushState()
        self.patch(tracker_web, "PUSH", self.state)
        self.addCleanup(tp.join, self.state, None, 5)
        self.hub = th.Hub()
        self.set_hub(self.hub)
        self.patch(tracker_web, "HUB_ON", self.hub_on)
        self.sent = []
        root = os.path.normcase(os.path.abspath(self.tmp))
        for p in (tracker.default_home(), tracker.machine_path(), tracker.shared_path("tracker-config.json"),
                  tracker.path("tracker.log"), th.hub_path(), th.store_path()):
            p = os.path.normcase(os.path.abspath(p))
            self.assertEqual(os.path.commonpath([p, root]), root, p)
        self.machine()

    def patch(self, target, name, value):
        p = unittest.mock.patch.object(target, name, value, create=True)
        p.start()
        self.addCleanup(p.stop)
        return p

    # files
    def config(self, **kw):
        write_json(os.path.join(self.personal, "tracker-config.json"), dict(kw, diff={"command": ""}))

    def machine(self, **extra):
        write_json(os.path.join(self.personal, "tracker-machine.json"),
                   {"id": HUB_ID, "label": "home desktop", "timezone": "UTC", **extra})

    def events(self, *rows, home=None):
        append_jsonl(os.path.join(home or self.personal, "session-events.jsonl"), rows)

    def own_sessions(self):
        self.events(start("wp-a", 0, cwd=self.proj_a), end("wp-a", 5),
                    start("wp-b", 10, cwd=self.proj_b), end("wp-b", 15))

    def log(self):
        return read_text(os.path.join(self.personal, "tracker.log"))

    # the hub
    def server(self):
        """An in-process page server on a free port (tracker_web.PORT patched to it, for the Host check)."""
        self.port = free_port()
        self.patch(tracker_web, "PORT", self.port)
        self.srv = tracker_web.Server(("127.0.0.1", self.port), tracker_web.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        srv = self.srv

        def stop():
            srv.shutdown()
            srv.server_close()
        self.addCleanup(stop)
        self.base = f"http://127.0.0.1:{self.port}"
        return self.base

    def set_hub(self, hub):
        self.patch(tracker_web, "HUB", hub)

    def restart_hub(self):
        """The hub as after a restart: a new Hub that has read the store file."""
        hub = th.Hub()
        hub.load()
        self.set_hub(hub)
        return hub

    def add(self, label="office laptop"):
        token, problem = th.add_machine(label)
        self.assertEqual(problem, "")
        return token

    def key(self):
        key, _, problem = th.viewer_key()
        self.assertEqual(problem, "")
        return key

    def other_id(self):
        """This one machine plays sender and hub: let the hub side take itself for another machine than HUB_ID."""
        self.patch(th, "own_machine_id", lambda: "m-other")

    def net(self):
        """From now on every request comes from the network; stop() the result to go back to loopback."""
        p = unittest.mock.patch.object(tracker_web.Handler, "_client_ip", lambda handler: NET)
        p.start()
        self.addCleanup(p.stop)
        return p

    def stored(self):
        return read_json(th.store_path())["machines"]

    def api_all(self):
        status, answer = call("GET", self.base + "/api/all")
        self.assertEqual(status, 200, answer)
        return answer

    def raw(self, method, path, body=b"", headers=None, host=None, length=None):
        """One request with full control of Host and Content-Length: (status, headers, Set-Cookie values, body).
        host None: the usual one; a str: that one; False: none. (None, {}, [], b"") when the connection is lost."""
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

    # the sending machine
    def item(self, sid, name="Überprüfung 試験", **over):
        i = dict.fromkeys(ts.KEEP)
        i.update(kind="session", id=sid, name=name, cwd=os.path.join(self.proj_a, "sub"), state="running",
                 start="2026-12-14T09:00:00+08:00", resume='claude --resume "%s"' % sid, headless=False, host="",
                 artifacts=[{"title": "report", "url": "https://claude.ai/public/artifacts/demo"}], cost=0.1 + 0.2,
                 prev=[], comments=[], machine="office laptop", profile="personal", asks=False)
        i.update(over)
        return i

    def sender(self, items, mid=SEND_ID):
        """A build callable as tracker_web.push_doc, for the machine mid."""
        return lambda: ts.make_doc(snap_of(*items), {}, info={"id": mid, "label": "office laptop",
                                                              "timezone": "Europe/Paris"})

    @staticmethod
    def hubs_for(base, token):
        return [{"url": base, "host": "127.0.0.1", "token": token}]

    def send(self, url, token, body):
        status, error, detail = tp.post(url, token, body)
        self.sent.append({"kind": "beat" if body.get("heartbeat") is True else "full", "status": status,
                          "error": error})
        return status, error, detail

    def tick(self, state, build, hubs, when):
        for t in tp.push_once(state, build, hubs, clock=lambda: when, send=self.send):
            t.join(15)
            self.assertFalse(t.is_alive())

    def full(self, items=None, mid=SEND_ID, when=CLOCK0):
        """The bytes of a full push and its digest."""
        doc, digest, problem = self.sender(items or [self.item("s-a")], mid)()
        self.assertEqual(problem, "")
        return wire(dict(doc, sent=tp.utc_iso(when))), digest


def bearer(token):
    return {"Authorization": "Bearer " + token}


# ---------------------------------------------------------------- Task 1: a push in, the merged list out

class Tracer(HubCase):
    def test_sender_push_reaches_all(self):
        base = self.server()
        token = self.add("office laptop")
        build = self.sender([self.item("s-a")])
        _, digest, problem = build()
        self.assertEqual(problem, "")
        self.tick(self.state, build, self.hubs_for(base, token), CLOCK0)
        self.assertIsNone(self.state.hubs[base].error)
        self.assertEqual(self.sent, [{"kind": "full", "status": 200, "error": None}])
        self.assertEqual(self.state.hubs[base].accepted, digest)
        self.assertEqual(self.stored()[SEND_ID]["hash"], digest)

        machines = self.api_all()["machines"]
        self.assertEqual(len(machines), 2)
        self.assertIs(machines[0]["own"], True)
        self.assertEqual(machines[0]["id"], HUB_ID)
        remote = machines[1]
        self.assertEqual((remote["id"], remote["label"], remote["own"], remote["stale"]),
                         (SEND_ID, "office laptop", False, False))
        self.assertEqual([r["name"] for r in remote["rows"]], ["Überprüfung 試験"])
        for row in remote["rows"]:
            self.assertEqual(list(row), list(th.ROW_KEYS))


class AllAnswer(HubCase):
    def test_own_block_first_and_shape(self):
        self.own_sessions()
        self.config()
        self.server()
        answer = self.api_all()
        self.assertEqual(set(answer), {"generated", "stale_after", "wsl_idle", "machines"})
        self.assertEqual(answer["stale_after"], 600)
        own = answer["machines"][0]
        self.assertEqual(set(own), BLOCK_KEYS)
        rows = own.pop("rows")
        self.assertEqual(own, {"id": HUB_ID, "label": "home desktop", "own": True, "sender_label": "home desktop",
                               "timezone": "UTC", "version": ts.tracker_version(), "last_contact": None,
                               "received": None, "stale": False, "problem": ""})
        self.assertEqual({r["id"] for r in rows}, {"wp-a", "wp-b"})
        for row in rows:
            self.assertEqual(list(row), list(th.ROW_KEYS))

    def test_wsl_idle_says_when_the_own_wsl_sessions_are_not_read(self):
        """Review 1 item 1 (behaviour approved as is, only the note is new): the hub's own WSL sessions are read only
        while its main page with the WSL box ticked asked within PAGE_WSL_FRESH seconds. wsl_idle is true when WSL
        is set up and that is not the case; /all polls never change it."""
        self.server()
        self.assertIs(self.api_all()["wsl_idle"], False)   # no WSL set up: nothing is missing
        root = os.path.join(self.tmp, "root")
        os.makedirs(os.path.join(root, "home", "u", ".claude", "sessions"))
        write_json(os.path.join(self.personal, "tracker-wsl.json"), {"distro": "D", "user": "u", "root": root})
        for page_at, idle in ((0.0, True), (time.time(), False),
                              (time.time() - tracker_web.PAGE_WSL_FRESH - 1, True)):
            with self.subTest(page_at=page_at):
                tracker_web._page_wsl[0] = page_at
                self.assertIs(self.api_all()["wsl_idle"], idle)
                self.assertEqual(tracker_web._page_wsl[0], page_at)

    def test_wsl_idle_only_for_this_machine(self):
        """Review 3 item 3: wsl_idle would tell a network viewer when the owner has the main page open (and that WSL
        is set up). Only a loopback request gets the key; a network viewer's answer leaves it out, and the page shows
        the note only for wsl_idle === true (WslNote.test_a_note_only_for_true: a missing key shows nothing)."""
        self.server()
        self.add()
        key = self.key()
        root = os.path.join(self.tmp, "root")
        os.makedirs(os.path.join(root, "home", "u", ".claude", "sessions"))
        write_json(os.path.join(self.personal, "tracker-wsl.json"), {"distro": "D", "user": "u", "root": root})
        for page_at in (0.0, time.time()):   # WSL not read now, then read now
            with self.subTest(page_at=page_at):
                tracker_web._page_wsl[0] = page_at
                self.assertIs(self.api_all()["wsl_idle"], page_at == 0.0)
                p = self.net()
                status, _, _, body = self.raw("GET", "/api/all?key=" + key)
                p.stop()
                self.assertEqual(status, 200)
                answer = json.loads(body)
                self.assertNotIn("wsl_idle", answer)
                self.assertEqual(set(answer), {"generated", "stale_after", "machines"})

    def test_own_id_in_store_not_listed(self):
        self.server()
        self.other_id()
        for label, mid in (("office laptop", SEND_ID), ("work", "m-send-2"), ("personal", HUB_ID)):
            status, _, _, body = self.raw("POST", "/api/push", self.full(mid=mid)[0], bearer(self.add(label)))
            self.assertEqual((status, json.loads(body)), (200, {"ok": True}))
        self.assertIn(HUB_ID, self.stored())
        machines = self.api_all()["machines"]
        self.assertEqual([m["id"] for m in machines], [HUB_ID, SEND_ID, "m-send-2"])
        self.assertEqual([m["own"] for m in machines], [True, False, False])

    def test_no_push_yet_only_own_block(self):
        self.server()
        machines = self.api_all()["machines"]
        self.assertEqual([m["id"] for m in machines], [HUB_ID])
        status, _, _, body = self.raw("GET", "/all")
        self.assertEqual(status, 200)
        self.assertEqual(body, read_bytes(ALL_FILE))
        self.assertFalse(os.path.exists(th.store_path()))

    def test_own_block_without_machine_file(self):
        self.own_sessions()
        os.remove(os.path.join(self.personal, "tracker-machine.json"))
        self.server()
        own = self.api_all()["machines"][0]
        self.assertEqual(set(own), BLOCK_KEYS)
        self.assertEqual((own["id"], own["problem"], own["rows"]), ("", ts.MACHINE_PROBLEM, []))

    def test_own_rows_follow_exclude_areas(self):
        self.own_sessions()
        self.config(areas=[{"name": "secret", "env": "windows", "folders": [self.proj_b]}],
                    exclude_areas=["secret"])
        self.server()
        self.assertEqual([r["id"] for r in self.api_all()["machines"][0]["rows"]], ["wp-a"])

    def test_own_rows_say_aborted_and_stale_as_other_machines_rows_do(self):
        self.own_sessions()
        self.server()
        real = tracker_web.ts.make_doc

        def flagged(*args, **kw):
            doc, digest, problem = real(*args, **kw)
            rows = {r["id"]: r for r in doc["rows"]}
            rows["wp-a"].update(aborted=True, stale=True)
            rows["wp-b"].update(aborted="yes")   # only true is true, as for another machine's row
            return doc, digest, problem
        self.patch(tracker_web.ts, "make_doc", flagged)
        rows = {r["id"]: r for r in self.api_all()["machines"][0]["rows"]}
        self.assertEqual((rows["wp-a"].get("aborted"), rows["wp-a"].get("stale")), (True, True))
        self.assertFalse({"aborted", "stale"} & set(rows["wp-b"]))

    def test_no_config_file_ever_excludes_nothing(self):
        self.own_sessions()
        self.server()
        own = self.api_all()["machines"][0]
        self.assertEqual((own["problem"], {r["id"] for r in own["rows"]}), ("", {"wp-a", "wp-b"}))
        self.assertEqual([n for n in os.listdir(self.personal) if n.startswith("tracker-hub")], [])

    def test_a_failing_own_snapshot_is_a_problem_logged_once(self):
        self.server()
        self.patch(tracker_web, "snapshot", unittest.mock.Mock(side_effect=RuntimeError("boom")))
        for _ in range(2):
            own = self.api_all()["machines"][0]
            self.assertEqual((own["problem"], own["rows"]), ("snapshot failed, see tracker.log", []))
        self.assertEqual(self.log().count("web /api/all: own rows failed:"), 1, self.log())

    def test_hub_off_answers_as_today(self):
        self.patch(tracker_web, "HUB_ON", False)
        self.server()
        token = self.add()
        not_found = {"error": "not found"}
        for path in ("/all", "/api/all"):
            self.assertEqual(call("GET", self.base + path), (404, not_found))
        body = self.full()[0]
        self.assertEqual(call("POST", self.base + "/api/push", body, bearer(token)), (403, FORBIDDEN))
        both = dict(bearer(token), **{"X-Tracker-Token": tracker_web.TOKEN})
        self.assertEqual(call("POST", self.base + "/api/push", body, both), (404, not_found))
        self.assertFalse(os.path.exists(th.store_path()))

    def test_all_page_on_loopback(self):
        self.server()
        status, headers, cookies, body = self.raw("GET", "/all")
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("text/html"))
        self.assertEqual(headers["referrer-policy"], "no-referrer")
        self.assertEqual(cookies, [])
        self.assertEqual(body, read_bytes(ALL_FILE))
        for secret in (tracker_web.TOKEN, tracker_web.RUN):
            self.assertNotIn(secret.encode(), body)
        self.assertEqual(self.raw("GET", "/api/all")[1]["referrer-policy"], "no-referrer")
        for path in ("/all", "/api/all"):
            self.assertEqual(self.raw("GET", path, host="evil.example:80")[0], 403)


class ConfigGone(HubCase):
    """tracker-config.json hid the rows of an area, and is now missing or half-saved."""

    def setUp(self):
        super().setUp()
        self.file = os.path.join(self.personal, "tracker-config.json")
        self.own_sessions()
        self.hide()

    def hide(self):
        self.config(areas=[{"name": "secret", "env": "windows", "folders": [self.proj_b]}],
                    exclude_areas=["secret"])

    def own(self):
        own = self.api_all()["machines"][0]
        return own["problem"], sorted(r["id"] for r in own["rows"])

    def test_missing_file_hides_the_own_rows_until_it_is_back(self):
        self.server()
        status = self.raw("POST", "/api/push", self.full()[0], bearer(self.add()))[0]
        self.assertEqual((status, self.own()), (200, ("", ["wp-a"])))
        os.remove(self.file)
        for _ in range(2):
            self.assertEqual(self.own(), (tracker.CONFIG_MISSING, []))
        self.assertEqual(len(self.api_all()["machines"][1]["rows"]), 1)   # other machines are still shown
        for text in (b"", b"{"):
            write_bytes(self.file, text)
            self.assertEqual(self.own(), (tracker.CONFIG_UNREADABLE, []))
        self.hide()
        self.assertEqual(self.own(), ("", ["wp-a"]))

    def test_a_server_started_while_the_file_is_missing(self):
        self.server()
        self.own()
        os.remove(self.file)
        tracker_web._all_seen.clear()   # a new server process remembers nothing
        self.assertEqual(self.own(), (tracker.CONFIG_MISSING, []))

    def test_a_save_between_two_reads(self):
        """An editor deletes and renames: the file is gone while the rows are being read."""
        self.server()
        real = tracker_web.snapshot

        def snapshot(*a, **kw):
            os.remove(self.file)
            return real(*a, **kw)
        self.patch(tracker_web, "snapshot", snapshot)
        self.assertEqual(self.own(), ("", ["wp-a"]))

    def test_ignored_folders_are_hidden_rows_too(self):
        """"ignore" hides rows as well, and the session list reads it from the file by itself, a second time."""
        self.config(ignore=[self.proj_b])
        self.server()
        self.assertEqual(self.own(), ("", ["wp-a"]))
        real, text = tracker_web.snapshot, read_bytes(self.file)

        def snapshot(*a, **kw):
            os.remove(self.file)
            try:
                return real(*a, **kw)
            finally:
                write_bytes(self.file, text)
        p = self.patch(tracker_web, "snapshot", snapshot)
        self.assertEqual(self.own(), ("", ["wp-a"]))
        self.assertEqual([r["id"] for r in tracker_web.push_doc()[0]["rows"]], ["wp-a"])   # a push as well
        p.stop()
        os.remove(self.file)
        self.assertEqual(self.own(), (tracker.CONFIG_MISSING, []))

    def test_an_exclusion_the_owner_took_back_is_forgotten(self):
        self.server()
        self.own()
        self.config()
        self.assertEqual(self.own(), ("", ["wp-a", "wp-b"]))
        os.remove(self.file)
        self.assertEqual(self.own(), ("", ["wp-a", "wp-b"]))

    def test_the_owners_page_is_enough_to_remember(self):
        self.server()
        self.assertEqual(call("GET", self.base + "/api/sessions")[0], 200)
        os.remove(self.file)
        self.assertEqual(self.own(), (tracker.CONFIG_MISSING, []))

    def test_another_config_file_does_not_replace_the_missing_one(self):
        """Without ~/.claude/tracker-config.json a server started in a profile folder reads that folder's file."""
        self.server()
        self.own()
        other = os.path.join(self.tmp, "other-config.json")
        write_json(other, {})
        real = tracker.shared_path
        self.patch(tracker, "shared_path", lambda name: other if name == "tracker-config.json" else real(name))
        os.remove(self.file)
        self.assertEqual(self.own(), (tracker.CONFIG_MISSING + f" ({self.file} hid rows when it was last read)", []))

    def test_a_moved_claude_folder_uses_the_default_homes_config(self):
        """Review 2 item 3: the note holds an absolute path; after ~/.claude moved (a new laptop, another Windows user)
        that path is gone, and the config in default_home() that parses is used, with its own excludes."""
        self.server()
        self.assertEqual(self.own(), ("", ["wp-a"]))
        gone = os.path.join(self.tmp, "old-user", ".claude", "tracker-config.json")
        self.assertEqual(th.remember_exclusion(gone), "")
        tracker_web._all_seen.clear()   # a new server process remembers nothing
        self.assertEqual(self.own(), ("", ["wp-a"]))
        self.assertEqual(th.remembered_exclusion(), self.file)   # the note now names the file in use
        self.assertEqual(th.remember_exclusion(gone), "")
        self.config()   # the default home's file hides nothing now: every own row shows
        self.assertEqual(self.own(), ("", ["wp-a", "wp-b"]))

    def test_a_moved_claude_folder_with_its_file_blank_or_missing(self):
        """The item 3 exception needs the default home's file found and parsed; otherwise the rows stay hidden."""
        self.server()
        self.own()
        gone = os.path.join(self.tmp, "old-user", ".claude", "tracker-config.json")
        self.assertEqual(th.remember_exclusion(gone), "")
        write_bytes(self.file, b"")
        self.assertEqual(self.own(), (tracker.CONFIG_UNREADABLE, []))
        os.remove(self.file)
        self.assertEqual(self.own(), (tracker.CONFIG_MISSING + f" ({gone} hid rows when it was last read)", []))
        self.assertEqual(th.remembered_exclusion(), gone)

    def test_parallel_calls_never_lose_a_newer_note(self):
        """Review 2 item 2: a request thread that read an older config (no exclusion) must not remove the note a
        thread with the newer config (exclusion again) relies on; own_config runs one call at a time."""
        self.assertEqual(tracker_web.own_config()[1], "")
        self.assertEqual(th.remembered_exclusion(), self.file)
        real, inside, go = th.remembered_exclusion, threading.Event(), threading.Event()

        def remembered():
            got = real()
            if threading.current_thread().name == "older":
                inside.set()
                go.wait(5)
            return got
        self.patch(th, "remembered_exclusion", remembered)
        self.config()   # the owner takes the exclusion back ...
        older = threading.Thread(target=tracker_web.own_config, name="older", daemon=True)
        older.start()
        self.assertTrue(inside.wait(5))
        self.hide()     # ... and puts it back while the older call is still running
        newer = threading.Thread(target=tracker_web.own_config, name="newer", daemon=True)
        newer.start()
        newer.join(0.5)
        go.set()
        older.join(5)
        newer.join(5)
        self.assertFalse(older.is_alive() or newer.is_alive())
        os.remove(self.file)
        self.assertEqual(tracker_web.own_config(), (None, tracker.CONFIG_MISSING))

    def test_a_blank_or_broken_remembered_file_is_not_replaced_by_another(self):
        """Review 2 item 1: in a profile session a blank or broken default file makes shared_path() read the profile's
        own file (simulated by patching shared_path, as TRACKER_HOME makes home() the default folder). The rows the
        remembered file hid stay hidden while it cannot be read."""
        self.server()
        self.assertEqual(self.own(), ("", ["wp-a"]))
        other = os.path.join(self.tmp, "other-config.json")
        write_json(other, {})
        real = tracker.shared_path
        self.patch(tracker, "shared_path", lambda name: other if name == "tracker-config.json" else real(name))
        for text in (b"", b"{"):
            with self.subTest(text=text):
                write_bytes(self.file, text)
                self.assertEqual(self.own(), (tracker.CONFIG_UNREADABLE, []))
        self.assertEqual(th.remembered_exclusion(), self.file)   # the note is kept

    def unreadable(self, path, error):
        """Every open of path raises error (another Windows user's folder, a drive that is not ready). builtins.open
        is patched, not the file's permissions: the read may sit in any module."""
        real, target = builtins.open, os.path.normcase(os.path.abspath(path))

        def fake(file, *a, **kw):
            if isinstance(file, str) and os.path.normcase(os.path.abspath(file)) == target:
                raise error
            return real(file, *a, **kw)
        return self.patch(builtins, "open", fake)

    def test_an_unreadable_remembered_file_and_the_default_homes_config(self):
        """Review 3 item 1: after a change to another Windows user the note names the old user's file, which exists but
        cannot be opened. Like a missing one: the valid config in default_home() decides, and the note is moved."""
        self.server()
        self.assertEqual(self.own(), ("", ["wp-a"]))
        old = os.path.join(self.tmp, "old-user", ".claude", "tracker-config.json")
        os.makedirs(os.path.dirname(old))
        write_json(old, {"exclude_areas": ["secret"]})
        for error in (PermissionError(13, "Permission denied"), OSError(21, "The device is not ready")):
            with self.subTest(error=error):
                p = self.unreadable(old, error)
                self.assertEqual(th.remember_exclusion(old), "")
                tracker_web._all_seen.clear()   # a new server process remembers nothing
                self.assertEqual(self.own(), ("", ["wp-a"]))
                self.assertEqual(th.remembered_exclusion(), self.file)   # the note now names the file in use
                p.stop()

    def test_an_unreadable_remembered_file_and_another_config(self):
        """Review 3 item 1: when the file read now is not the default home's, an unreadable remembered file keeps the
        rows hidden, and the message names it."""
        self.server()
        self.assertEqual(self.own(), ("", ["wp-a"]))
        other = os.path.join(self.tmp, "other-config.json")
        write_json(other, {})
        real = tracker.shared_path
        self.patch(tracker, "shared_path", lambda name: other if name == "tracker-config.json" else real(name))
        self.unreadable(self.file, PermissionError(13, "Permission denied"))
        self.assertEqual(self.own(), (tracker.CONFIG_UNREADABLE + f" ({self.file} hid rows when it was last read)",
                                      []))
        self.assertEqual(th.remembered_exclusion(), self.file)   # the note is kept

    def test_remembered_in_memory_when_the_note_cannot_be_written(self):
        self.server()
        real = os.replace

        def replace(src, dst):
            if "exclude" in os.path.basename(dst):
                raise OSError(28, "No space left on device")
            return real(src, dst)
        self.patch(os, "replace", replace)
        for _ in range(2):
            self.assertEqual(self.own(), ("", ["wp-a"]))
        self.assertEqual(self.log().count("No space left"), 1, self.log())
        os.remove(self.file)
        self.assertEqual(self.own(), (tracker.CONFIG_MISSING, []))


class PushPath(HubCase):
    def setUp(self):
        super().setUp()
        self.server()
        self.token = self.add()

    def push(self, body, headers=None, **kw):
        status, _, _, answer = self.raw("POST", "/api/push", body, headers, **kw)
        return status, json.loads(answer) if answer else None

    def test_too_large_is_413_before_the_token(self):
        body = b" " * (th.PUSH_MAX + 1)
        # Hub.receive answers 413 too, but only with the whole body in memory: it must not get that far
        self.patch(self.hub, "receive", unittest.mock.Mock(side_effect=AssertionError("receive")))
        for headers in (bearer(self.token), {}):
            self.assertEqual(self.push(body, headers), (413, {"error": "too large"}))
        self.assertFalse(os.path.exists(th.store_path()))
        self.assertEqual(self.log(), "")

    def test_exactly_push_max_is_stored(self):
        body, digest = self.full()
        self.assertEqual(self.push(body.ljust(th.PUSH_MAX, b" "), bearer(self.token)), (200, {"ok": True}))
        self.assertEqual(self.stored()[SEND_ID]["hash"], digest)

    def test_beyond_the_drain_cap(self):
        self.patch(th, "PUSH_MAX", 1000)
        self.assertIn(self.push(b" " * 5000, bearer(self.token), length="5000")[0], (413, None))
        self.assertEqual(call("GET", self.base + "/ping")[0], 200)
        self.assertFalse(os.path.exists(th.store_path()))

    def test_content_length_missing_bad_or_negative(self):
        for length in (None, "abc", "-1"):
            for headers, want in (({}, (401, {"error": "token"})), (bearer(self.token), (400, {"error": "bad body"}))):
                t0 = time.monotonic()
                self.assertEqual(self.push(b"", headers, length=length), want, length)
                self.assertLess(time.monotonic() - t0, 5)

    def test_bearer_not_page_token(self):
        body = self.full()[0]
        self.assertEqual(self.push(body, {"X-Tracker-Token": tracker_web.TOKEN}), (401, {"error": "token"}))
        self.assertFalse(os.path.exists(th.store_path()))
        self.assertEqual(self.push(body, bearer(self.token)), (200, {"ok": True}))
        self.assertNotIn(self.token, self.log())
        self.assertNotIn(th.token_hash(self.token), self.log())

    def test_loopback_bad_host(self):
        self.assertEqual(self.push(self.full()[0], bearer(self.token), host="evil.example:80"), (403, FORBIDDEN))
        self.assertFalse(os.path.exists(th.store_path()))
        self.assertIsNone(th.read_hub()[0]["machines"][0]["machine_id"])

    def test_the_hub_gets_the_bytes_as_sent(self):
        body = b'{"format": 1,  "not": "a push", "n": 1.50}\r\n'
        with unittest.mock.patch.object(self.hub, "receive", return_value=(200, {"ok": True})) as receive:
            self.assertEqual(self.push(body, bearer(self.token))[0], 200)
        receive.assert_called_once_with("Bearer " + self.token, body, "127.0.0.1")

    def test_an_exception_is_500_and_logged_without_the_token(self):
        with unittest.mock.patch.object(self.hub, "receive", side_effect=RuntimeError("push boom")):
            self.assertEqual(self.push(b"{}", bearer(self.token)), (500, {"error": "error, see tracker.log"}))
        self.assertEqual(self.log().count("web /api/push error:"), 1)
        self.assertNotIn(self.token, self.log())


# ---------------------------------------------------------------- Task 2: the network gate and the viewer key

class NetworkGate(HubCase):
    # every path a GET can reach on loopback, the push path, near misses of the three, and unknown ones
    GETS = ("/", "/index.html", "/api/sessions", "/api/sessions?wsl=0", "/api/status", "/ping", "/manifest.webmanifest",
            "/icon-192.png", "/icon-512.png", "/sw.js", "/api/push", "/all/", "/allx", "/ALL", "/%61ll", "/all;x",
            "/api/all/", "/api/allx", "/api", "/nothing", "http://127.0.0.1/api/sessions", "http://127.0.0.1/all", "*")
    POSTS = ("/api/sync", "/api/check", "/api/restart", "/api/stop", "/api/backup", "/api/dismiss", "/api/open",
             "/api/diff", "/api/diff-dismiss", "/api/diff-stop", "/api/comment", "/api/asks-test", "/api/pushx",
             "/api/push?x", "/api/push/", "/all", "/api/all", "/api/sessions", "/ping", "/", "/nothing")

    def with_key(self, path):
        """The path with the right viewer key, so only the path itself can be the reason for a refusal."""
        return path + ("&" if "?" in path else "?") + "key=" + self.key()

    def no_actions(self):
        """Every local action fails the test when it runs."""
        mocks = {}
        for target, names in ((tracker_web, ("backup", "dismiss", "open_folder", "show_diff", "dismiss_warning",
                                             "stop_diff", "comment", "asks_test", "snapshot", "page")),
                              (tp, ("sync_now", "check_now")), (self.srv, ("shutdown",)), (tracker, ("live_status",))):
            for name in names:
                mocks[name] = unittest.mock.Mock(side_effect=AssertionError(name))
                self.patch(target, name, mocks[name])
        return mocks

    def test_sessions_forbidden_to_the_network(self):
        base = self.server()
        self.net()
        status, answer = call("GET", base + "/api/sessions")
        self.assertEqual(status, 403)
        self.assertEqual(answer, FORBIDDEN)

    def test_every_get_route_403(self):
        self.server()
        mocks = self.no_actions()
        self.net()
        for path in self.GETS:
            for p in (path, self.with_key(path)):
                for host in (None, False, "hub.example:47321"):
                    with self.subTest(path=p.partition("key=")[0], host=host):
                        status, _, _, body = self.raw("GET", p, host=host, headers={
                            "X-Tracker-Token": tracker_web.TOKEN})
                        self.assertEqual((status, json.loads(body)), (403, FORBIDDEN))
        self.assertEqual([n for n, m in mocks.items() if m.called], [])
        self.assertEqual(tracker_web._page_wsl[0], 0.0)

    def test_every_post_action_403_and_nothing_runs(self):
        self.server()
        mocks = self.no_actions()
        net = self.net()
        headers = dict(bearer(self.add()), **{"X-Tracker-Token": tracker_web.TOKEN})
        for path in self.POSTS:
            with self.subTest(path=path):
                status, _, _, body = self.raw("POST", path, b"{}", headers)
                self.assertEqual((status, json.loads(body)), (403, FORBIDDEN))
        self.assertEqual([n for n, m in mocks.items() if m.called], [])
        self.assertFalse(getattr(self.srv, "restart", False))
        net.stop()
        self.assertEqual(call("GET", self.base + "/ping")[0], 200)

    def test_every_other_method_403(self):
        # on loopback the library's 501 stays
        self.server()
        mocks = self.no_actions()
        token, key = self.add(), self.key()
        net = self.net()
        methods = ("PUT", "DELETE", "PATCH", "OPTIONS", "HEAD", "TRACE", "CONNECT", "get", "FOO")
        for method in methods:
            for path in ("/api/push", "/all?key=" + key, "/api/all?key=" + key, "/api/sessions", "/api/stop"):
                with self.subTest(method=method, path=path.partition("?")[0]):
                    status, _, cookies, body = self.raw(method, path, b"{}", dict(
                        bearer(token), **{"X-Tracker-Token": tracker_web.TOKEN}))
                    self.assertEqual((status, cookies), (403, []))
                    if method != "HEAD":
                        self.assertEqual(json.loads(body), FORBIDDEN)
        self.assertEqual([n for n, m in mocks.items() if m.called], [])
        net.stop()
        for method in methods:
            self.assertEqual(self.raw(method, "/api/sessions")[0], 501, method)

    def test_three_paths_without_a_host_header(self):
        self.server()
        token, key = self.add(), self.key()
        self.net()
        for host in (False, "hub.example:47321"):
            self.assertEqual(self.raw("POST", "/api/push", self.full()[0], bearer(token), host=host)[0], 200)
            for path in ("/all", "/api/all"):
                self.assertEqual(self.raw("GET", path + "?key=" + key, host=host)[0], 200)
            self.assertEqual(self.raw("GET", "/api/sessions", host=host)[0], 403)
        self.assertIn(SEND_ID, self.stored())

    def test_hub_off_network_403(self):
        self.patch(tracker_web, "HUB_ON", False)
        self.server()
        token, key = self.add(), self.key()
        self.net()
        self.assertEqual(call("POST", self.base + "/api/push", self.full()[0], bearer(token)), (403, FORBIDDEN))
        for path in ("/all?key=", "/api/all?key="):
            self.assertEqual(call("GET", self.base + path + key), (403, FORBIDDEN))
        self.assertFalse(os.path.exists(th.store_path()))

    def half_request(self, timeout):
        c = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.addCleanup(c.close)
        c.sendall(b"GET /all HTTP/1.1\r\n")
        c.settimeout(timeout)
        return c

    def test_idle_network_client_dropped(self):
        self.patch(tracker_web, "_NET_TIMEOUT", 0.5)
        self.server()
        c = self.half_request(5)
        t0 = time.monotonic()
        try:
            got = c.recv(1024)
        except ConnectionError:
            got = b""
        self.assertEqual(got, b"")
        self.assertLess(time.monotonic() - t0, 3)
        self.assertEqual(call("GET", self.base + "/ping")[0], 200)
        tracker_web.HUB_ON = False   # the base's patch puts it back
        with self.assertRaises(socket.timeout):
            self.half_request(1.5).recv(1024)


class NetworkLimits(HubCase):
    """What a client without a token can make the hub hold: no body, 64 KB of headers, a few connections, a short time."""

    def setUp(self):
        super().setUp()
        self.server()
        self.token = self.add()
        self.net_patch = self.net()

    def proof(self):
        nonce = "1" * 64
        data = json.dumps({"nonce": nonce, "tag": tp.sender_tag(tp.proof_key(self.token), nonce)}).encode()
        return f"POST /api/prove HTTP/1.1\r\nContent-Length: {len(data)}\r\n\r\n".encode() + data

    def answer(self, c):
        """One whole answer read off a kept connection; b"" when the hub closed it instead."""
        got = b""
        while True:
            head, sep, body = got.partition(b"\r\n\r\n")
            if sep:
                n = [int(x.split(b":")[1]) for x in head.split(b"\r\n") if x.startswith(b"Content-Length:")]
                if len(body) >= (n[0] if n else 0):
                    return got
            try:
                part = c.recv(1000)
            except ConnectionError:
                part = b""
            if not part:
                return got
            got += part

    def proved(self, c=None):
        """A network connection on which the hub has just proved itself, kept open for the push."""
        if c is None:
            c = self.connect()
        c.sendall(self.proof())
        got = self.answer(c)
        self.assertIn(b" 200 ", got.split(b"\r\n")[0])
        return c

    def test_a_proof_does_not_restart_the_time_of_the_whole_connection(self):
        self.limit("_READ_TIME", 2)
        t0 = time.monotonic()
        c = self.connect()
        time.sleep(1.2)
        self.proved(c)
        c.sendall(self.head(self.token, 1000))
        self.assertIsNotNone(self.drip(c, 5), "the connection outlived the time of a whole request")
        self.assertLess(time.monotonic() - t0, 2.8)

    def test_a_reused_connection_takes_a_second_proof(self):   # a proxy pools its connections to the hub
        c = self.proved()
        c.sendall(self.proof())
        self.assertTrue(self.answer(c).startswith(b"HTTP/1.1 200 "))

    def kept_after_a_push(self):
        """A proof, then a push that does not ask to close: the connection is still open."""
        c = self.proved()
        c.sendall(self.head(self.token, 2) + b"{}")
        self.assertTrue(self.answer(c).startswith(b"HTTP/1.1 "))
        return c

    def test_the_header_time_limit_holds_for_every_request_on_a_kept_connection(self):
        self.limit("_HEAD_TIME", 1)
        c = self.kept_after_a_push()
        c.sendall(b"POST /api/push HTTP/1.1\r\nX-A: ")
        took = self.drip(c, 4)
        self.assertIsNotNone(took, "the slow headers of a later request were not dropped")
        self.assertLess(took, 3)

    def test_the_header_size_limit_holds_for_every_request_on_a_kept_connection(self):
        self.limit("_HEAD_MAX", 2000)
        c = self.kept_after_a_push()
        try:
            c.sendall(b"POST /api/push HTTP/1.1\r\nContent-Length: 0\r\nX-A: " + b"a" * 12000 + b"\r\n\r\n")
        except ConnectionError:
            pass
        self.assertEqual(self.answer(c), b"")

    def test_a_push_follows_a_proof_on_the_same_connection(self):
        c = self.proved()
        c.sendall(self.head(self.token, 2) + b"{}")
        got = c.recv(1000)
        self.assertTrue(got.startswith(b"HTTP/1.1 "), got)
        self.assertNotIn(b" 401 ", got.split(b"\r\n")[0])

    def test_the_header_time_limit_holds_again_after_a_proof(self):
        self.limit("_HEAD_TIME", 1)
        c = self.proved()
        c.sendall(b"POST /api/push HTTP/1.1\r\nX-A: ")
        took = self.drip(c, 4)
        self.assertIsNotNone(took, "the slow headers after a proof were not dropped")
        self.assertLess(took, 3)

    def test_the_header_size_limit_holds_again_after_a_proof(self):
        self.limit("_HEAD_MAX", 2000)
        c = self.proved()
        try:
            c.sendall(b"POST /api/push HTTP/1.1\r\nContent-Length: 0\r\n" + b"X-A: " + b"a" * 4000 + b"\r\n\r\n")
            got = c.recv(1000)
        except ConnectionError:
            got = b""
        self.assertEqual(got, b"")

    def limit(self, name, value):
        self.patch(tracker_web, name, value)

    def connect(self, data=b""):
        c = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.addCleanup(c.close)
        c.sendall(data)
        return c

    def head(self, token, length):
        return (f"POST /api/push HTTP/1.1\r\nAuthorization: Bearer {token}\r\n"
                f"Content-Length: {length}\r\n\r\n").encode()

    def drip(self, c, seconds):
        """Send one byte every 0.1 s: how long the server kept the connection, or None when it still does."""
        t0 = time.monotonic()
        c.settimeout(0.1)
        while time.monotonic() - t0 < seconds:
            try:
                c.sendall(b"x")
                if c.recv(1000) == b"":
                    return time.monotonic() - t0
            except socket.timeout:
                pass
            except OSError:
                return time.monotonic() - t0
        return None

    def slots(self):
        return dict(getattr(tracker_web, "_net_open", {}))

    def test_the_body_of_an_unknown_token_is_not_kept(self):
        body = b" " * th.PUSH_MAX
        for headers in (bearer(WRONG), {}):
            tracemalloc.start()
            try:
                status, _, _, answer = self.raw("POST", "/api/push", body, headers)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            self.assertEqual((status, json.loads(answer)), (401, {"error": "token"}))   # not a reset connection
            self.assertLess(peak, th.PUSH_MAX // 4)
        self.assertEqual(self.log().count(f"hub: push refused from {NET}: unknown token"), 1)

    def test_a_token_removed_after_the_headers_is_still_401(self):
        self.patch(self.hub, "authorize", lambda *a: True)   # judged good from the headers, removed since
        self.assertEqual(th.remove_machine("office laptop"), (True, ""))
        status, _, _, answer = self.raw("POST", "/api/push", self.full()[0], bearer(self.token))
        self.assertEqual((status, json.loads(answer)), (401, {"error": "token"}))

    def test_headers_that_trickle_in_are_cut_off(self):
        self.limit("_HEAD_TIME", 1)
        took = self.drip(self.connect(b"GET /all HTTP/1.1\r\nX: "), 4)
        self.assertIsNotNone(took, "still open after 4 s")
        self.assertEqual(call("GET", self.base + "/ping")[0], 403)   # the server goes on

    def test_a_body_that_trickles_in_is_cut_off(self):
        self.limit("_READ_TIME", 1)
        for token in (self.token, WRONG):
            self.assertIsNotNone(self.drip(self.connect(self.head(token, 100000)), 4), "still open after 4 s")
        self.assertFalse(os.path.exists(th.store_path()))

    def test_headers_have_a_size_limit(self):
        for n, want in ((2, 401), (20, None)):
            got = self.raw("POST", "/api/push", b"", {f"X-{i}": "a" * 10000 for i in range(n)})[0]
            self.assertEqual(got, want, n)

    def test_a_slow_but_steady_sender_succeeds(self):
        body = self.full()[0].ljust(th.PUSH_MAX, b" ")
        c = self.connect(self.head(self.token, len(body)))
        for i in range(0, len(body), 65536):
            c.sendall(body[i:i + 65536])
            time.sleep(0.05)
        self.assertIn(b" 200 ", c.recv(1000))
        self.assertIn(SEND_ID, self.stored())

    def test_limits_leave_room_for_a_normal_sender(self):
        self.assertGreaterEqual(getattr(tracker_web, "_READ_TIME", 0), 3 * tp.REQUEST_TIMEOUT)

    def test_one_address_cannot_take_every_place(self):
        self.limit("_NET_MAX_ADDR", 3)
        self.patch(tracker_web.Handler, "_client_ip", lambda h: self.addr)
        self.addr = "192.0.2.10"
        held = [self.connect(b"GET /all") for _ in range(3)]
        self.assertTrue(poll(lambda: sum(self.slots().values()) == 3, 5), self.slots())
        for _ in range(3):
            self.assertIsNone(self.raw("GET", "/all")[0])
        self.assertEqual(self.log().count("too many network requests at once"), 1)
        self.addr = "192.0.2.11"   # another laptop
        self.assertEqual(self.raw("POST", "/api/push", self.full()[0], bearer(self.token))[0], 200)
        for c in held:
            c.close()
        self.assertTrue(poll(lambda: not self.slots(), 5), self.slots())
        self.addr = "192.0.2.10"
        self.assertEqual(self.raw("GET", "/all")[0], 401)

    def test_a_full_house_does_not_touch_the_owners_page(self):
        self.limit("_NET_MAX", 4)
        self.net_patch.stop()
        with unittest.mock.patch.object(tracker_web.Handler, "_client_ip",
                                        lambda h: f"192.0.2.{h.client_address[1] % 250}/{h.client_address[1]}"):
            held = [self.connect(b"GET /all") for _ in range(4)]
            self.assertTrue(poll(lambda: len(self.slots()) == 4, 5), self.slots())
            self.assertIsNone(self.raw("GET", "/all")[0])
        idle = [self.connect(b"GET /") for _ in range(10)]   # loopback clients take no place and have no limit
        self.assertEqual(call("GET", self.base + "/ping")[0], 200)
        self.assertEqual(call("GET", self.base + "/api/all")[0], 200)
        self.assertEqual(len(self.slots()), 4)
        for c in held + idle:
            c.close()
        self.assertTrue(poll(lambda: not self.slots(), 5), self.slots())

    def test_places_are_freed_however_a_request_ends(self):
        self.limit("_HEAD_TIME", 0.5)
        self.limit("_READ_TIME", 0.5)
        self.connect()                                          # says nothing
        self.connect(b"GET /a").close()                         # goes away
        self.connect(self.head(self.token, 5000) + b"{")        # stops in the body
        self.raw("GET", "/all")
        self.raw("PUT", "/all", b"{}")
        with unittest.mock.patch.object(self.hub, "receive", side_effect=RuntimeError("boom")):
            self.raw("POST", "/api/push", b"{}", bearer(self.token))
        self.assertTrue(poll(lambda: not self.slots(), 5), self.slots())


class ViewerKey(HubCase):
    def setUp(self):
        super().setUp()
        self.server()
        self.add()
        self.net_patch = self.net()

    def get(self, path, cookie=None):
        return self.raw("GET", path, headers={"Cookie": cookie} if cookie else None)

    def refused(self, path, cookie=None):
        status, headers, cookies, body = self.get(path, cookie)
        self.assertEqual((status, json.loads(body), cookies, headers.get("referrer-policy")),
                         (401, {"error": "viewer key"}, [], "no-referrer"), path)

    def test_key_then_cookie(self):
        key = self.key()
        status, headers, cookies, body = self.get("/all?key=" + key)
        self.assertEqual((status, headers["referrer-policy"]), (200, "no-referrer"))
        self.assertEqual(body, read_bytes(ALL_FILE))
        self.assertEqual(cookies, ["tracker_view=" + key + "; Max-Age=2592000; Path=/; HttpOnly; SameSite=Strict"])
        status, headers, cookies, body = self.get("/api/all", "tracker_view=" + key)
        self.assertEqual((status, cookies, headers["referrer-policy"]), (200, [], "no-referrer"))
        answer = json.loads(body)
        self.assertEqual(set(answer), {"generated", "stale_after", "machines"})   # no wsl_idle for the network
        self.assertEqual(set(answer["machines"][0]), BLOCK_KEYS)

    def test_missing_and_wrong_same_401(self):
        key = self.key()
        for path in ("/all", "/api/all"):
            self.refused(path)
            self.refused(path + "?key=")
            self.refused(path + "?key=" + WRONG)
            self.refused(path + "?key=" + key + "x")
            self.refused(path, "tracker_view=" + WRONG)
        self.assertNotIn(key, self.log())

    def test_new_key_refuses_old(self):
        old = self.key()
        self.assertEqual(self.get("/all?key=" + old)[0], 200)
        new, _, problem = th.viewer_key(new=True)
        self.assertEqual(problem, "")
        self.refused("/all?key=" + old)
        self.refused("/api/all", "tracker_view=" + old)
        self.assertEqual(self.get("/all?key=" + new)[0], 200)

    def test_no_key_or_broken_hub_file(self):
        def check():
            for path in ("/all", "/api/all"):
                self.refused(path)
                self.refused(path + "?key=")
                self.refused(path + "?key=None", "tracker_view=None")
        check()
        key = self.key()
        write_bytes(th.hub_path(), b"{")
        check()
        self.refused("/all?key=" + key)
        self.net_patch.stop()
        for path in ("/all", "/api/all"):
            self.assertEqual(self.get(path)[0], 200)

    def test_no_page_token_to_the_network(self):
        key = self.key()
        for path in ("/all?key=" + key, "/api/all?key=" + key, "/all", "/", "/index.html", "/ping", "/api/sessions"):
            _, headers, _, body = self.get(path)
            text = json.dumps(headers) + body.decode("utf-8")
            for secret in (tracker_web.TOKEN, tracker_web.RUN):
                self.assertNotIn(secret, text, path)

    def test_a_key_no_cookie_can_hold_is_no_key(self):
        """A key typed into the hub file by hand goes into a Set-Cookie header: one that would break out of it, or that
        the header cannot hold, lets nobody in and does not fail the request."""
        for bad in ("abc\r\nX-Injected: 1", "abc\nX-Injected: 1", "abc\rX", "clé", "試験", "\ud800", "a;b", "a,b", 'a"b',
                    "a\\b", "a b", " ab", "a\x00b", "a\x7fb"):
            hub = read_json(th.hub_path())
            hub["viewer_key"] = bad
            with open(th.hub_path(), "w", encoding="utf-8") as f:
                json.dump(hub, f)
            query = "?key=" + urllib.parse.quote(bad, errors="surrogatepass")
            with self.subTest(key=ascii(bad)):
                for path in ("/all", "/api/all"):
                    status, headers, cookies, body = self.get(path + query)
                    self.assertEqual((status, cookies), (401, []))
                    self.assertNotIn("x-injected", headers)
                    self.assertEqual(json.loads(body), {"error": "viewer key"})
        self.assertNotIn("request error", self.log())
        lines = [x for x in self.log().splitlines() if "viewer key" in x]
        self.assertEqual(len(lines), 1, lines)   # once, so a viewer cannot flood the log, and without the key
        self.assertNotIn("abc", lines[0])
        hub["viewer_key"] = "typed-by_hand.1~"
        write_json(th.hub_path(), hub)
        self.assertEqual(self.get("/all?key=typed-by_hand.1~")[0], 200)


class SessionsHubKey(HubCase):
    hub_on = False

    def hub_key(self):
        status, snap = call("GET", self.base + "/api/sessions")
        self.assertEqual(status, 200)
        return snap.get("hub", "absent")

    def test_hub_key_rules(self):
        self.server()
        self.assertEqual(self.hub_key(), "absent")
        self.key()   # a hub file with "machines": []
        self.assertEqual(read_json(th.hub_path())["machines"], [])
        self.assertEqual(self.hub_key(), "absent")
        self.add()
        self.assertEqual(self.hub_key(), {"on": False, "restart": True})
        tracker_web.HUB_ON = True
        self.assertEqual(self.hub_key(), {"on": True, "restart": False})
        self.assertEqual(th.remove_machine("office laptop"), (True, ""))
        self.assertEqual(self.hub_key(), {"on": True, "restart": True})

    def test_decided_once_while_running(self):
        self.server()
        token = self.add()
        self.assertEqual(call("GET", self.base + "/api/all")[0], 404)
        net = self.net()
        self.assertEqual(call("POST", self.base + "/api/push", self.full()[0], bearer(token)), (403, FORBIDDEN))
        net.stop()
        self.assertEqual(self.hub_key(), {"on": False, "restart": True})


# ---------------------------------------------------------------- Task 2: _serve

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


class ClockHub(SpyHub):
    """Its time is at, not the clock."""
    at = CLOCK0

    def receive(self, auth, raw, client, now=None):
        return super().receive(auth, raw, client, self.at if now is None else now)

    def flush(self, now=None):
        super().flush(self.at if now is None else now)


class ServeCase(HubCase):
    """_serve in-process; nothing opens a page, starts a process or pings the default port."""
    hub_on = False

    def setUp(self):
        super().setUp()
        self.order, self.said, self.addrs = [], [], []
        self.port = free_port()
        for name, value in (("PORT", self.port), ("already_running", lambda: False), ("notifier", lambda *a, **kw: None),
                            ("sweep_temp", lambda *a, **kw: None), ("say", self.said.append),
                            ("show_page", unittest.mock.Mock(side_effect=AssertionError("show_page"))),
                            ("restart_self", unittest.mock.Mock(side_effect=AssertionError("restart_self"))),
                            ("save_sent", lambda state: self.order.append("save"))):
            self.patch(tracker_web, name, value)
        self.set_hub(SpyHub(self.order))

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

    @staticmethod
    def restart(stub):
        stub.restart = True

    def allow_restart(self):
        self.patch(tracker_web, "restart_self", lambda: self.order.append("restart") or True)


class BindRule(ServeCase):
    def test_hub_off_binds_loopback_only(self):
        binds, real = [], socket.socket.bind

        def bind(sock, addr):
            binds.append(addr)
            return real(sock, addr)
        with unittest.mock.patch.object(socket.socket, "bind", bind), \
                unittest.mock.patch.object(tracker_web.Server, "serve_forever", lambda server: None):
            self.assertEqual(tracker_web._serve(["--no-browser"]), 0)
        self.assertEqual(binds, [("127.0.0.1", self.port)])
        self.assertIs(tracker_web.HUB_ON, False)
        self.assertEqual(self.order, [])
        for path in (th.hub_path(), th.store_path()):
            self.assertFalse(os.path.exists(path))

    def test_stub_address_both_modes(self):
        self.assertEqual(self.run_serve(), 0)
        self.assertEqual(self.addrs, [("127.0.0.1", self.port)])
        self.key()   # a hub file with "machines": []
        self.assertEqual(self.run_serve(), 0)
        self.assertEqual(self.addrs, [("127.0.0.1", self.port)])
        self.assertEqual(self.order, ["bind", "serve", "close"])
        write_bytes(th.hub_path(), b"{")   # a hub file that cannot be read is hub mode off
        self.assertEqual(self.run_serve(), 0)
        self.assertEqual(self.addrs, [("127.0.0.1", self.port)])
        self.assertNotIn("hub mode on", self.log())
        os.remove(th.hub_path())
        self.add()
        del self.said[:]
        self.assertEqual(self.run_serve(), 0)
        self.assertEqual(self.addrs, [("0.0.0.0", self.port)])
        self.assertIs(tracker_web.HUB_ON, True)
        self.assertEqual(self.order, ["bind", "load", "serve", "close", "flush"])
        self.assertTrue([s for s in self.said if f"http://127.0.0.1:{self.port}/" in s], self.said)
        self.assertEqual(self.log().count("page server: hub mode on: /api/push and /all are reachable from the network"
                                          f" on port {self.port}"), 1)


class OnePortOneServer(HubCase):
    """Two page servers must never share the port, also not one on 127.0.0.1 and one on every address. That pair cannot
    be tried here (no test binds 0.0.0.0): the option that forbids it is checked, and what it must not break."""

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_the_listening_socket_is_exclusive(self):
        self.server()
        self.assertNotEqual(self.srv.socket.getsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE), 0)
        self.assertEqual(self.srv.socket.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR), 0)

    @unittest.skipIf(os.name == "nt", "not on Windows")
    def test_posix_keeps_reuseaddr(self):
        self.server()
        self.assertNotEqual(self.srv.socket.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR), 0)

    def test_a_second_server_is_refused_and_a_restart_binds_at_once(self):
        self.server()
        with self.assertRaises(OSError):
            tracker_web.Server(("127.0.0.1", self.port), tracker_web.Handler)
        for _ in range(3):
            self.assertEqual(call("GET", self.base + "/ping")[0], 200)      # closed by both sides: TIME_WAIT
        half = socket.create_connection(("127.0.0.1", self.port), timeout=5)   # still being read when the server stops
        self.addCleanup(half.close)
        half.sendall(b"GET /ping HTTP/1.1\r\n")
        kept = socket.create_connection(("127.0.0.1", self.port), timeout=5)   # answered, never closed by the client
        self.addCleanup(kept.close)
        kept.sendall(f"GET /ping HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n\r\n".encode())
        self.assertIn(b"200", kept.recv(1000))
        self.srv.shutdown()
        self.srv.server_close()
        again = tracker_web.Server(("127.0.0.1", self.port), tracker_web.Handler)   # at the first try
        again.server_close()


class ConfigAtStart(ServeCase):
    def test_the_start_remembers_an_exclusion(self):
        self.add()
        self.own_sessions()
        self.config(areas=[{"name": "secret", "env": "windows", "folders": [self.proj_b]}], exclude_areas=["secret"])
        self.assertEqual(self.run_serve(), 0)   # nobody asked for /all in this run
        os.remove(os.path.join(self.personal, "tracker-config.json"))
        own = tracker_web.own_block()
        self.assertEqual((own["problem"], own["rows"]), (tracker.CONFIG_MISSING, []))


class Lifecycle(ServeCase):
    def test_flush_before_restart_even_when_join_raises(self):
        self.add()
        self.allow_restart()
        for raises in (None, RuntimeError("join boom")):
            def join(*args):
                self.order.append("push-join")
                if raises:
                    raise raises
                return True
            with unittest.mock.patch.object(tp, "join", join):
                self.assertEqual(self.run_serve(self.restart), 0)
            self.assertEqual(self.order, ["bind", "load", "serve", "close", "flush", "push-join", "save", "restart"])

    def test_a_failing_flush_still_restarts(self):
        self.add()
        self.allow_restart()
        self.patch(tracker_web.HUB, "flush", unittest.mock.Mock(side_effect=RuntimeError("flush boom")))
        self.assertEqual(self.run_serve(self.restart), 0)
        self.assertEqual(self.order[-1], "restart")
        self.assertEqual(self.log().count("page server: hub store not saved:"), 1)

    def test_flush_on_stop_and_ctrl_c(self):
        self.add()

        def ctrl_c(stub):
            raise KeyboardInterrupt
        for serve in (None, ctrl_c):
            self.assertEqual(self.run_serve(serve), 0)
            self.assertEqual(self.order, ["bind", "load", "serve", "close", "flush"])

    def test_hub_off_no_load_no_flush(self):
        self.allow_restart()
        self.assertEqual(self.run_serve(self.restart), 0)
        self.assertEqual(self.order, ["bind", "serve", "close", "save", "restart"])

    def test_restart_carries_last_contact(self):
        token = self.add()
        doc, digest, _ = self.sender([self.item("s-a")])()
        before = ClockHub([])
        self.assertEqual(before.receive("Bearer " + token, wire(dict(doc, sent=tp.utc_iso(CLOCK0))), "127.0.0.1")[0],
                         200)
        hub = ClockHub(self.order)
        self.set_hub(hub)
        addrs, servers, contacts, results = [], [], [], []

        class LoopServer(tracker_web.Server):
            """The real server, forced onto 127.0.0.1; records the address _serve asked for."""

            def __init__(self, addr, handler):
                addrs.append(addr)
                super().__init__(("127.0.0.1", addr[1]), handler)
                servers.append(self)
        self.patch(tracker_web, "Server", LoopServer)

        def contact():
            return self.stored()[SEND_ID]["contact"]

        def restart_self():
            contacts.append(contact())
            return True
        self.patch(tracker_web, "restart_self", restart_self)
        serving = threading.Thread(target=lambda: results.append(tracker_web._serve(["--no-browser"])), daemon=True)
        serving.start()

        def stop():
            if serving.is_alive():
                for s in servers:
                    s.shutdown()
                serving.join(10)
        self.addCleanup(stop)
        self.base = f"http://127.0.0.1:{self.port}"

        def up():
            try:
                return call("GET", self.base + "/ping", timeout=2)[0] == 200
            except OSError:
                return False
        self.assertTrue(poll(up, 20))
        self.assertEqual(self.order, ["load"])

        def beat(when):
            hub.at = when
            return call("POST", self.base + "/api/push", wire(tp.heartbeat_body(doc, digest, when)), bearer(token))[0]
        self.assertEqual(beat(CLOCK0 + 10), 204)
        self.assertEqual(beat(CLOCK0 + 30), 204)
        self.assertNotEqual(contact(), tp.utc_iso(CLOCK0 + 30))   # pending: the file is written once a minute
        self.assertEqual(call("POST", self.base + "/api/restart", b"", {"X-Tracker-Token": tracker_web.TOKEN})[0], 200)
        serving.join(20)
        self.assertEqual(results, [0])
        self.assertEqual(contacts, [tp.utc_iso(CLOCK0 + 30)])
        self.assertEqual(addrs, [("0.0.0.0", self.port)])

    def test_close_waits_for_a_running_push(self):
        tracker_web.HUB_ON = True
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        class SlowHub(th.Hub):
            def receive(self, *args, **kw):
                entered.set()
                release.wait(10)
                return super().receive(*args, **kw)
        self.set_hub(SlowHub())
        self.server()
        token = self.add()
        body, _ = self.full()
        answers, closed = [], []
        push = threading.Thread(target=lambda: answers.append(self.raw("POST", "/api/push", body, bearer(token))[0]))
        push.start()
        self.assertTrue(entered.wait(5))
        t0 = time.monotonic()
        self.assertIs(tracker_web._hub_close(0.2), False)
        self.assertLess(time.monotonic() - t0, 1)
        closer = threading.Thread(target=lambda: closed.append(tracker_web._hub_close(5)))
        closer.start()
        closer.join(0.3)
        self.assertTrue(closer.is_alive())
        release.set()
        closer.join(3)
        push.join(5)
        self.assertEqual((closed, answers), ([True], [200]))
        entered.clear()
        status, _, _, answer = self.raw("POST", "/api/push", body, bearer(token))
        self.assertEqual((status, json.loads(answer)), (503, {"error": "hub stopping"}))
        self.assertFalse(entered.is_set())

    def test_already_running_guard(self):
        self.patch(tracker_web, "already_running", REAL_ALREADY_RUNNING)
        self.patch(urllib.request, "_opener", OPENER)   # no proxy for 127.0.0.1
        tracker_web.HUB_ON = True
        self.server()
        self.add()
        never = unittest.mock.Mock(side_effect=AssertionError("a second server"))
        self.patch(tracker_web, "Server", never)
        for hub_mode in (True, False):
            if not hub_mode:
                th.remove_machine("office laptop")
            del self.said[:]
            self.assertIs(th.hub_mode(), hub_mode)
            self.assertEqual(tracker_web._serve(["--no-browser"]), 0)
            self.assertTrue(self.said[0].startswith("Already running"), self.said)
        self.assertFalse(never.called)


# ---------------------------------------------------------------- Task 3: Check connection

class CheckEndpoint(HubCase):
    def check(self, headers=None):
        return call("POST", self.base + "/api/check", b"",
                    {"X-Tracker-Token": tracker_web.TOKEN} if headers is None else headers)

    def test_check_lines_against_this_hub(self):
        base = self.server()
        self.other_id()
        token = self.add("home desktop")
        self.config(hubs=[{"url": base}])
        self.machine(hub_tokens={base: token})
        t0 = time.monotonic()
        status, answer = self.check()
        self.assertEqual(status, 200)
        self.assertLess(time.monotonic() - t0, 12)
        self.assertEqual(set(answer), {"ok", "hubs"})
        self.assertIs(answer["ok"], True)
        self.assertEqual(len(answer["hubs"]), 1)
        item = answer["hubs"][0]
        self.assertEqual(set(item), {"host", "ok", "line", "last_ok", "at"})
        self.assertEqual((item["ok"], item["line"]), (True, tp.CHECK_OK))
        self.assertRegex(item["last_ok"], UTC_ISO)

        self.machine(hub_tokens={base: WRONG})
        status, answer = self.check()
        self.assertEqual((status, answer["ok"]), (200, False))
        self.assertEqual(answer["hubs"][0]["line"], tp.UNKNOWN_HUB)
        self.assertIn(HUB_ID, self.stored())   # its push to itself is kept, and shown only as the live block
        self.assertEqual([(m["id"], m["own"]) for m in self.api_all()["machines"]], [(HUB_ID, True)])
        self.assertNotIn(token, self.log())
        self.assertNotIn(WRONG, self.log())

    def test_a_copy_of_the_hubs_claude_folder_gets_a_line_to_act_on(self):
        base = self.server()
        token = self.add("new laptop")
        self.config(hubs=[{"url": base}])
        self.machine(hub_tokens={base: token})   # the sender's machine file holds the hub's id, as after a copy
        status, answer = self.check()
        self.assertEqual((status, answer["ok"]), (200, False))
        self.assertEqual(answer["hubs"][0]["line"], "refused (HTTP 403): this machine has the same machine id as the "
                                                    "hub, see README Troubleshooting")
        self.assertIsNone(th.read_hub()[0]["machines"][0]["machine_id"])
        self.assertFalse(os.path.exists(th.store_path()))
        self.assertNotIn(token, self.log())

    def test_no_hubs_or_no_config_is_400(self):
        self.server()
        self.config()
        self.assertEqual(self.check(), (400, {"ok": False, "message": "no hubs configured", "hubs": []}))
        os.remove(os.path.join(self.personal, "tracker-config.json"))
        self.assertEqual(self.check(), (400, {"ok": False, "message": tracker.CONFIG_MISSING, "hubs": []}))

    def test_forbidden_without_page_token(self):
        self.server()
        self.config(hubs=[{"url": self.base}])
        self.machine(hub_tokens={self.base: WRONG})
        never = unittest.mock.Mock(side_effect=AssertionError("check_now"))
        self.patch(tp, "check_now", never)
        self.assertEqual(self.check({}), (403, FORBIDDEN))
        self.assertEqual(self.check({"X-Tracker-Token": tracker_web.TOKEN, "Host": "evil.example:80"}),
                         (403, FORBIDDEN))
        self.assertFalse(never.called)

    def test_exception_is_400_and_logged(self):
        self.server()
        self.config(hubs=[{"url": self.base}])
        self.machine(hub_tokens={self.base: WRONG})
        self.patch(tp, "check_now", unittest.mock.Mock(side_effect=RuntimeError("check boom")))
        self.assertEqual(self.check(), (400, {"ok": False, "message": "error, see tracker.log", "hubs": []}))
        self.assertEqual(self.log().count("web /api/check error:"), 1)

    def test_glue_and_ok_rule(self):
        self.server()
        urls = ["http://127.0.0.1:9", "http://hub.example:47321"]
        self.config(hubs=[{"url": u} for u in urls])
        calls, oks = [], []

        def check_now(*args):
            calls.append(args)
            return [{"host": h["host"], "ok": ok, "line": "", "last_ok": None, "at": ""}
                    for h, ok in zip(args[2], oks)]
        self.patch(tp, "check_now", check_now)
        for tokens, results, want in (({urls[0]: WRONG}, [True, False], True), ({urls[0]: WRONG}, [False, False], False),
                                      ({u: WRONG for u in urls}, [True, False], False),
                                      ({u: WRONG for u in urls}, [True, True], True), ({}, [False, False], False)):
            self.machine(hub_tokens=tokens)
            oks[:] = results
            status, answer = self.check()
            self.assertEqual((status, answer["ok"]), (200, want), tokens)
            self.assertEqual([h["ok"] for h in answer["hubs"]], results)
        state, build, hubs = calls[0]
        self.assertIs(state, tracker_web.PUSH)
        self.assertEqual(build()[2], "")
        self.assertEqual([h["url"] for h in hubs], urls)


# ---------------------------------------------------------------- Task 3: "asks you" on pushed and own rows

QUESTION = "Shall I go on?"


class AsksJoin(HubCase):
    def setUp(self):
        super().setUp()
        self.sessions, self.wsl_read = {}, []

        def live_status(*args, wsl=True, **kw):
            self.wsl_read.append(wsl)
            return {"available": True, "unknown": 0, "sessions": self.sessions}
        self.patch(tracker, "live_status", live_status)
        self.config()

    @staticmethod
    def status(asks):
        return {"status": "idle", "waitingFor": None, "asks": asks, "since": None}

    def push_doc(self):
        doc, digest, problem = tracker_web.push_doc()
        self.assertEqual(problem, "")
        return {r["id"]: r["asks"] for r in doc["rows"]}, digest, doc

    def test_push_doc_rows_carry_asks(self):
        self.own_sessions()
        self.sessions.update({"wp-a": self.status(QUESTION), "wp-b": self.status("")})
        asks, _, doc = self.push_doc()
        self.assertEqual(asks, {"wp-a": True, "wp-b": False})
        self.assertNotIn(QUESTION, json.dumps(doc, ensure_ascii=False))
        self.assertEqual(self.wsl_read, [False])
        tracker_web._page_wsl[0] = time.time()
        self.push_doc()
        self.assertEqual(self.wsl_read, [False, True])

    def test_a_real_push_stores_asks(self):
        self.own_sessions()
        self.sessions.update({"wp-a": self.status(QUESTION)})
        base = self.server()
        self.other_id()
        token = self.add("home desktop")
        self.tick(self.state, tracker_web.push_doc, self.hubs_for(base, token), CLOCK0)
        self.assertEqual(self.sent, [{"kind": "full", "status": 200, "error": None}])
        rows = self.stored()[HUB_ID]["doc"]["rows"]
        self.assertEqual({r["id"]: r["asks"] for r in rows}, {"wp-a": True, "wp-b": False})
        self.assertNotIn(QUESTION, read_text(th.store_path()))

    def test_kept_wsl_rows_keep_their_asks(self):
        root = os.path.join(self.tmp, "root")
        wsl_home = os.path.join(root, "home", "u", ".claude")
        os.makedirs(os.path.join(wsl_home, "sessions"))
        write_json(os.path.join(self.personal, "tracker-wsl.json"), {"distro": "D", "user": "u", "root": root})
        self.events(start("wp-l1", 10, pid=77, cwd="/home/u/proj"), end("wp-l1", 15, pid=77), home=wsl_home)
        self.sessions["wp-l1"] = self.status(QUESTION)
        tracker_web._page_wsl[0] = time.time()
        asks, d1, _ = self.push_doc()
        self.assertEqual(asks, {"wp-l1": True})
        self.sessions.clear()
        tracker_web._page_wsl[0] = 0.0
        asks, d2, _ = self.push_doc()
        self.assertEqual((asks, d2), ({"wp-l1": True}, d1))

        self.server()
        status, snap = call("GET", self.base + "/api/sessions")
        self.assertEqual(status, 200)
        items = [i for g in snap["groups"].values() for i in g]
        self.assertEqual([i["id"] for i in items], ["wp-l1"])
        self.assertNotIn("asks", items[0])
        tracker_web._page_wsl[0] = 0.0
        own = self.api_all()["machines"][0]
        self.assertEqual((own["problem"], own["rows"]), ("", []))   # built live: no WSL rows kept for the push
        self.assertEqual([i["id"] for g in tracker_web._push_wsl["groups"].values() for i in g], ["wp-l1"])

    def test_own_block_asks_and_no_side_effects(self):
        self.own_sessions()
        self.sessions["wp-a"] = self.status(QUESTION)
        self.server()
        self.add()
        for page_at in (0.0, time.time()):
            tracker_web._page_wsl[0] = page_at
            before = (list(tracker_web._page_wsl), copy.deepcopy(tracker_web._push_wsl))
            answer = self.api_all()
            self.assertEqual({r["id"]: r["asks"] for r in answer["machines"][0]["rows"]}, {"wp-a": True, "wp-b": False})
            self.assertNotIn(QUESTION, json.dumps(answer))
            self.assertEqual((list(tracker_web._page_wsl), tracker_web._push_wsl), before)


class AsksFromStatusFiles(HubCase):
    def test_a_question_in_a_transcript_reaches_the_store_as_true(self):
        """Nothing about the question is faked: status files and transcripts as Claude Code writes them, the real
        live_status, push_doc and post. Only the check that a session's process is alive is replaced."""
        real = tracker.live_status
        self.patch(tracker, "live_status", lambda wsl=True: real(lambda pid, started: True, wsl=wsl))
        self.config()
        ms = 1796893200000
        for pid, text in ((1, "Merged.\n\n" + QUESTION), (2, "Done. Tests pass.")):
            sid = f"s{pid}"
            self.events(start(sid, pid, pid=pid, cwd=self.proj_a))
            write_json(os.path.join(self.personal, "sessions", f"{pid}.json"),
                       {"pid": pid, "sessionId": sid, "cwd": self.proj_a, "name": sid, "kind": "interactive",
                        "entrypoint": "cli", "startedAt": ms, "statusUpdatedAt": ms, "status": "idle"})
            append_jsonl(os.path.join(self.personal, "projects", "p", sid + ".jsonl"), [
                {"type": "user", "message": {"role": "user", "content": "go"}},
                {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}])
        base = self.server()
        self.other_id()
        token = self.add("home desktop")
        self.tick(self.state, tracker_web.push_doc, self.hubs_for(base, token), CLOCK0)
        self.assertEqual(self.sent, [{"kind": "full", "status": 200, "error": None}])
        rows = self.stored()[HUB_ID]["doc"]["rows"]
        self.assertEqual({r["id"]: r["asks"] for r in rows}, {"s1": True, "s2": False})
        self.assertNotIn(QUESTION, read_text(th.store_path()))


# ---------------------------------------------------------------- Task 3: the phase 2 sender against this hub

class EndToEnd(HubCase):
    def setUp(self):
        super().setUp()
        self.server()
        self.token = self.add("office laptop")
        self.hubs = self.hubs_for(self.base, self.token)
        self.sending = tp.PushState()
        self.addCleanup(tp.join, self.sending, None, 5)

    def rows(self, name="Überprüfung 試験"):
        return [self.item("s-a", name), self.item("s-b", name="second", cost=10 ** 30)]

    def at(self, when, build, hubs=None):
        self.tick(self.sending, build, hubs or self.hubs, when)

    def entry(self):
        return self.sending.hubs[self.base]

    def kinds(self):
        return [(s["kind"], s["status"]) for s in self.sent]

    def test_store_deleted_then_409_then_full_push(self):
        build = self.sender(self.rows())
        digest = build()[1]
        self.at(CLOCK0, build)
        self.assertEqual(self.stored()[SEND_ID]["hash"], digest)
        contact = CLOCK0 + tp.HEARTBEAT_AFTER
        self.at(contact, build)
        self.assertEqual(self.kinds(), [("full", 200), ("beat", 204)])
        os.remove(th.store_path())
        self.restart_hub()
        self.at(CLOCK0 + 2 * tp.HEARTBEAT_AFTER, build)
        self.assertEqual((self.entry().accepted, self.entry().error, self.entry().contact), (None, None, contact))
        self.at(CLOCK0 + 2 * tp.HEARTBEAT_AFTER + 30, build)
        self.assertEqual(self.kinds(), [("full", 200), ("beat", 204), ("beat", 409), ("full", 200)])
        self.assertEqual(self.stored()[SEND_ID]["hash"], digest)
        self.assertEqual(len(self.stored()[SEND_ID]["doc"]["rows"]), 2)

    def test_older_snapshot_then_409_then_full_push(self):
        self.at(CLOCK0, self.sender(self.rows()))
        old = read_bytes(th.store_path())
        build = self.sender(self.rows("renamed"))
        digest = build()[1]
        self.at(CLOCK0 + 30, build)
        self.assertEqual(self.stored()[SEND_ID]["hash"], digest)
        write_bytes(th.store_path(), old)
        self.restart_hub()
        self.at(CLOCK0 + 30 + tp.HEARTBEAT_AFTER, build)
        self.at(CLOCK0 + 60 + tp.HEARTBEAT_AFTER, build)
        self.assertEqual(self.kinds(), [("full", 200), ("full", 200), ("beat", 409), ("full", 200)])
        self.assertEqual(self.stored()[SEND_ID]["hash"], digest)

    def test_wrong_token_401_logged_once(self):
        for when in (CLOCK0, CLOCK0 + 30):
            self.at(when, self.sender(self.rows()), self.hubs_for(self.base, WRONG))
            self.assertEqual(self.entry().error, tp.UNKNOWN_HUB)
        self.assertEqual(self.kinds(), [("full", 401), ("full", 401)])
        self.assertEqual(self.log().count("hub: push refused from 127.0.0.1: unknown token"), 1)
        for secret in (WRONG, self.token, th.token_hash(WRONG), th.token_hash(self.token)):
            self.assertNotIn(secret, self.log())

    def test_token_bound_elsewhere_403(self):
        build = self.sender(self.rows())
        self.at(CLOCK0, build)
        other = tp.PushState()
        self.addCleanup(tp.join, other, None, 5)
        self.tick(other, self.sender(self.rows("other"), mid="m-send-2"), self.hubs, CLOCK0 + 30)
        self.assertEqual(self.kinds(), [("full", 200), ("full", 403)])
        self.assertEqual(other.hubs[self.base].error, "token refused (HTTP 403)")
        self.assertEqual(set(self.stored()), {SEND_ID})
        self.assertEqual(self.stored()[SEND_ID]["hash"], build()[1])

    def test_removed_machine_vanishes(self):
        build = self.sender(self.rows())
        self.at(CLOCK0, build)
        self.assertEqual([m["id"] for m in self.api_all()["machines"]], [HUB_ID, SEND_ID])
        self.assertEqual(th.remove_machine("office laptop"), (True, ""))
        self.assertEqual([m["id"] for m in self.api_all()["machines"]], [HUB_ID])
        self.assertEqual(self.stored(), {})
        self.at(CLOCK0 + tp.HEARTBEAT_AFTER, build)   # unchanged rows: the next thing it sends is a heartbeat
        self.assertEqual(self.kinds(), [("full", 200), ("beat", 401)])


class Drift(unittest.TestCase):
    def test_row_keys_match_keep(self):
        # the hub's literal list of row fields against the fields a sender pushes
        self.assertEqual(set(th.ROW_KEYS), set(ts.KEEP) | {"group", "comments"})
        self.assertEqual(len(th.ROW_KEYS), 24)


class DocString(unittest.TestCase):
    def test_docstring_phrases(self):
        for phrase in ("tracker_push.post", "/api/sync", "no push thread", "unless hub mode is on", "/api/push", "/all",
                       "/api/check", 'README "Hub mode"'):
            self.assertIn(phrase, tracker_web.__doc__)


if __name__ == "__main__":
    unittest.main()
