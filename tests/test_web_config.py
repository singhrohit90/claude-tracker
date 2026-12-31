"""Tests for plan 05.1-04 (NOTE-01, NOTE-02, NOTE-03, CFG-01, CFG-02, CFG-03): the page server's settings routes
(GET /api/config with its connections block, POST /api/config, POST /api/notify/mute, POST /api/config/reset,
POST /api/connections), the "notify" block of GET /api/sessions, the per-machine promise (no push, no hub write), the
page's Join and Leave writing no config, and the generic areas() example.
Run: python -m unittest discover -s tests -p "test_web_config.py"

Every test runs in its own temp TRACKER_HOME with HOME and USERPROFILE beside it, CLAUDE_CONFIG_DIR and TRACKER_BACKUP
removed; the host name is patched to office-laptop, and tracker.firewall_line and tracker_web.restart_self are
patched (no PowerShell, no child process). Every server listens on a free 127.0.0.1 port through the Server class,
never _serve, so no server-start step runs; a network caller is simulated by patching Handler._client_ip. Tokens
are made up and never put into a failure message. Every message text is written out here; none is read from the
modules.
Harness copied from tests/test_web_timezone.py with these changes: _T_STATE adds "_prev"; setUp also asserts the hub
and store paths inside the temp root (as tests/test_web_hub.py HubCase does) and sets tracker._prev to {};
tmp_files() lists every .tmp file under the temp home; new helpers config, baks, events and conn.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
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
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402
import tracker_check  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot
import tracker_web  # noqa: E402
import tracker_pack  # noqa: E402
import tracker_push as tp  # noqa: E402
import tracker_snapshot as ts  # noqa: E402
import tracker_hub as th  # noqa: E402

NET = "192.0.2.10"           # a documentation address: what a network client looks like to the gate
MID = "m-cfg-1"
HOST = "office-laptop"
FAKE_TOKEN = "t" * 43        # made up, never a real token
HOME_HUB = "http://home-desktop:47999"
U2 = "http://backup-desktop:47999"
FIXTURE = {"id": MID, "label": "office laptop", "timezone": "UTC", "new_install": False, "setup_choice": "single",
           "hub_tokens": {HOME_HUB: FAKE_TOKEN}}
FORBIDDEN = {"error": "forbidden"}
ERROR = "error, see tracker.log"
REAL_SERVER = tracker_web.Server

KEYS = ["notify", "notify_after", "notify_kinds", "notify_mute", "areas", "exclude_areas", "ignore", "ask_patterns",
        "ask_paragraphs", "diff"]
DEFAULTS = {"notify": True, "notify_after": 5, "notify_kinds": {"prompt": True, "question": True},
            "notify_mute": {"areas": [], "sessions": []}, "ask_patterns": ["default"], "ask_paragraphs": 1}
AREAS = [{"name": "alpha", "env": "windows", "folders": ["C:/code/alpha"]},
         {"name": "Büro", "env": "wsl", "folders": ["~/buero"]}]
OLD = {"areas": AREAS, "ignore": ["C:/skip"], "notify_after": 5, "x_custom": [1, {"y": "z"}]}   # before this phase
UNMOVED = {"hubs": [{"url": HOME_HUB}], **OLD}   # the same config before the one-time move (an upgraded sender)
MARK = "ZQ<b>9"
SID1 = "11111111-1111-4111-8111-111111111111"
SID2 = "22222222-2222-4222-8222-222222222222"
ALL_ON = {"on": True, "kinds": {"prompt": True, "question": True}, "mute": {"areas": [], "sessions": []},
          "windows": os.name == "nt"}
NO_CONN = {"hubs": None, "profiles": None, "from": {"hubs": "", "profiles": ""}, "problem": ""}

CONFIG_BAD_BODY = ('The request must be {"key": "<setting>", "value": <JSON>} or {"key": "<setting>", "remove": '
                   'true}, at most 10,000 bytes; nothing saved.')
PROBLEM_END = "Saves are refused until it is fixed; Reset to last or Reset to default replaces it."
BROKEN = ("tracker-config.json is not valid, so nothing was saved. Fix the file, or use Reset to last or Reset to "
          "default.")


def KEPT(key):
    return f"{key} is kept in tracker-machine.json; change it under Connections; nothing saved."


MUTE_BAD_BODY = ('The request must be {"session": "<id>", "muted": true or false} or {"area": {"env": "windows" or '
                 '"wsl", "name": "<project>"}, "muted": true or false}; nothing saved.')
RESET_BAD_BODY = 'The request must be {"to": "last"} or {"to": "default"}; nothing changed.'
FIRST = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
AFTER = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
MUTED = "Session muted: no notifications for it."
UNMUTED = "Session unmuted."
ALREADY = "Session already muted; nothing changed."
NOT_MUTED = "Session not muted; nothing changed."
P_MUTED = "Project muted: no notifications for its sessions."
P_UNMUTED = "Project unmuted."
MUTE_BAD = "Name one session or one project, and muted true or false; nothing saved."
MUTE_FULL = "notify_mute can hold at most 500 sessions; unmute one first; nothing saved."
NO_LAST = "There is no last backup (tracker-config.json.last) yet; nothing changed."
LAST_DONE = "Restored the last settings. Reset to last again undoes this."
DEFAULT_DONE = "Replaced the settings with the defaults. Reset to last undoes this."
DEFAULT_KEPT = ("Replaced the settings with the defaults, but kept areas, exclude_areas and ignore, so the projects "
                "and folders they exclude are still not sent to a hub. Reset to last undoes this.")
SAME = "The settings already are the defaults; nothing changed."
STOP = "Reset to default stopped, so the hub link and the work profiles are not lost: "
CONN_BAD_BODY = ('The request must be {"key": "hubs" or "profiles", "value": <JSON list>}, at most 10,000 bytes; '
                 'nothing saved.')
HUBS_RULE = ('hubs must be a list of {"url": "http://<host>:<port>"} entries with http:// or https:// addresses, '
             'each hub listed once')
PROFILES_RULE = ('profiles must be a list of {"dir": a full folder path, "label": 1 to 24 characters}, each label '
                 'and folder listed once')
ONLY_CONN = "Connections holds only hubs and profiles; nothing saved."
TWO = [{"url": HOME_HUB}, {"url": U2, "note": "Büro"}]
EXAMPLE = '{"name": "work", "env": "windows" | "wsl", "folders": ["C:/work/app", "~/github"]}'


# ---------------------------------------------------------------- fixture helpers (copies, frozen files untouched)

T0 = dt.datetime(2026, 11, 29, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
MS = int(T0.timestamp() * 1000)


def at(minutes):
    return (T0 + dt.timedelta(minutes=minutes)).isoformat()


def start(sid, m, pid=100, source="startup", cwd=r"C:\p", entry="cli"):
    return {"at": at(m), "event": "start", "session_id": sid, "source": source, "cwd": cwd,
            "pid": pid, "entrypoint": entry}


def end(sid, m, reason="prompt_input_exit", pid=100):
    return {"at": at(m), "event": "end", "session_id": sid, "reason": reason, "pid": pid}


def append_jsonl(file, rows):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "a", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def wire(doc):
    """The bytes tracker_push.post sends for a body."""
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def snap_of(*items):
    return {"groups": {"running": list(items), "parked": [], "notparked": [], "done": []}, "areas": []}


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


_T_STATE = ("_alias", "_prev", "_last_good", "_last_good_by", "_found", "_ask_files", "_ask_text", "_wsl_projects",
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


class ConfigCase(unittest.TestCase):
    """This machine (office laptop, MID) as a page server; personal = <tmp>/.claude (TRACKER_HOME); the host name,
    the firewall query and the restart are patched; module state (with tracker._prev) restored after each test."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.personal = os.path.join(self.tmp, ".claude")
        os.makedirs(self.personal)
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
        self.said = []
        self.patch(tracker_web, "HUB", th.Hub())
        self.patch(tracker_web, "HUB_ON", False)
        root = os.path.normcase(os.path.abspath(self.tmp))
        for p in (tracker.default_home(), tracker.machine_path(), tracker.shared_path("tracker-config.json"),
                  tracker.path("tracker.log"), th.hub_path(), th.store_path()):
            p = os.path.normcase(os.path.abspath(p))
            self.assertEqual(os.path.commonpath([p, root]), root, p)
        self.mfile = tracker.machine_path()
        self.machine()
        self.cfile = tracker.shared_path("tracker-config.json")
        self.last = self.cfile + ".last"
        write_json(self.cfile, {})
        self.port = free_port()
        self.restart = unittest.mock.Mock(side_effect=AssertionError("restart_self"))
        for name, value in (("PORT", self.port), ("already_running", lambda: False), ("notifier", lambda *a, **kw: None),
                            ("sweep_temp", lambda *a, **kw: None), ("say", self.said.append),
                            ("show_page", unittest.mock.Mock(side_effect=AssertionError("show_page"))),
                            ("restart_self", self.restart),
                            ("save_sent", lambda state: None),
                            ("_setup_firewall", {})):
            self.patch(tracker_web, name, value)
        host = unittest.mock.patch("socket.gethostname", return_value=HOST)
        host.start()
        self.addCleanup(host.stop)
        self.patch(tracker, "firewall_line", unittest.mock.Mock(return_value=None))

    def patch(self, target, name, value):
        p = unittest.mock.patch.object(target, name, value, create=True)
        p.start()
        self.addCleanup(p.stop)
        return p

    def machine(self, **over):
        """Write the FIXTURE (updated with over) as tracker-machine.json."""
        write_json(self.mfile, dict(FIXTURE, **over))

    def config(self, obj):
        """Write obj as tracker-config.json."""
        write_json(self.cfile, obj)

    def baks(self):
        """Sorted names of the dated copies tracker-config.json.bak-*."""
        return sorted(n for n in os.listdir(self.personal) if n.startswith("tracker-config.json.bak-"))

    def log(self):
        return read_text(os.path.join(self.personal, "tracker.log"))

    def files(self):
        """{relative path: bytes} of every file under personal except tracker.log."""
        out = {}
        for d, _, names in os.walk(self.personal):
            for n in names:
                p = os.path.join(d, n)
                rel = os.path.relpath(p, self.personal)
                if rel != "tracker.log":
                    out[rel] = read_bytes(p)
        return out

    def tmp_files(self):
        """Names of every .tmp file under personal."""
        found = []
        for d, _, names in os.walk(self.personal):
            found += [n for n in names if n.endswith(".tmp")]
        return found

    def events(self, *rows):
        append_jsonl(os.path.join(self.personal, "session-events.jsonl"), rows)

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
        return f"http://127.0.0.1:{self.port}"

    def net(self):
        """From now on every request comes from the network; stop() the result to go back to loopback."""
        p = unittest.mock.patch.object(tracker_web.Handler, "_client_ip", lambda handler: NET)
        p.start()
        self.addCleanup(p.stop)
        return p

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

    def sessions(self):
        """(status, parsed body) of GET /api/sessions."""
        return self.get("/api/sessions")

    def conn(self):
        """The connections block of GET /api/config."""
        status, answer = self.get("/api/config")
        self.assertEqual(status, 200, answer)
        return answer["connections"]

    def no_last(self):
        self.assertIs(os.path.exists(self.last), False)

    def status(self, pid, sid, **kw):
        """A live status file <personal>/sessions/<pid>.json (copied from tests/test_profiles.py)."""
        d = {"pid": pid, "sessionId": sid, "cwd": self.tmp, "name": f"n{pid}", "kind": "interactive",
             "entrypoint": "cli", "startedAt": MS, "statusUpdatedAt": MS, **kw}
        write_json(os.path.join(self.personal, "sessions", f"{pid}.json"), d)

    def alive(self):
        """tracker.live_sessions with every pid counted as running (as tests/test_web_profiles.py NotifierProfiles)."""
        real = tracker.live_sessions

        def fake(alive=None, wsl=None, **kw):
            return real(lambda pid, started: True, wsl, **kw)
        self.patch(tracker, "live_sessions", fake)

    def slow_config_writes(self):
        """tracker._write_config slowed by 0.3 s; returns {"calls", "running", "max"} (most writes at once)."""
        real = tracker._write_config
        lock = threading.Lock()
        n = {"calls": 0, "running": 0, "max": 0}

        def wrapper(*a, **kw):
            with lock:
                n["calls"] += 1
                n["running"] += 1
                n["max"] = max(n["max"], n["running"])
            try:
                time.sleep(0.3)
                return real(*a, **kw)
            finally:
                with lock:
                    n["running"] -= 1
        self.patch(tracker, "_write_config", wrapper)
        return n

    def refusing(self, *names):
        """Patch each tracker function in names to a Mock that raises AssertionError; returns them."""
        mocks = {}
        for name in names:
            mocks[name] = unittest.mock.Mock(side_effect=AssertionError(name))
            self.patch(tracker, name, mocks[name])
        return mocks


# ---------------------------------------------------------------- Task 1: a page save, the read and the notify block

class Tracer(ConfigCase):
    def test_a_page_save_reaches_the_file_the_read_and_the_sessions_block(self):
        self.config(OLD)
        self.machine(hubs=[{"url": HOME_HUB}])
        before = read_bytes(self.cfile)
        self.events(start("s-a", 0), end("s-a", 5))
        self.server()
        # 1. the save
        self.assertEqual(self.post("/api/config", {"key": "notify_after", "value": 10}),
                         (200, {"ok": True, "message": "notify_after saved."}))
        self.assertEqual(read_json(self.cfile), dict(OLD, notify_after=10))
        self.assertEqual(list(read_json(self.cfile)), list(OLD))
        self.assertEqual(read_bytes(self.last), before)
        self.assertEqual(self.baks(), [])
        self.assertEqual(self.tmp_files(), [])
        # 2. the read, with the connections block and nothing else of the machine file
        status, answer = self.get("/api/config")
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer, dict(tracker.config_state(), connections=tracker.connection_state()))
        self.assertEqual(answer, {"config": dict(OLD, notify_after=10), "problem": "", "has_last": True,
                                  "defaults": DEFAULTS, "keys": KEYS + ["x_custom"],
                                  "connections": {"hubs": [{"url": HOME_HUB}], "profiles": None,
                                                  "from": {"hubs": "machine", "profiles": ""}, "problem": ""}})
        text = self.raw("GET", "/api/config")[3].decode("utf-8")
        for secret in (MID, FAKE_TOKEN, "office laptop", "hub_tokens", "hub_pending", "setup_choice", "new_install"):
            self.assertNotIn(secret, text)
        # 3. the notify block of /api/sessions
        status, snap = self.sessions()
        self.assertEqual(status, 200, snap)
        self.assertEqual(snap["notify"], ALL_ON)
        # 4. the push never carries the notify settings (D-02)
        cfg = tracker.read_config()
        doc_a = tracker_web.push_doc(cfg)
        doc_b = tracker_web.push_doc(dict(cfg, notify=False, notify_kinds={"prompt": False, "question": True},
                                          notify_mute={"areas": [{"env": "windows", "name": "alpha"}],
                                                       "sessions": ["s-a"]}))
        self.assertEqual(doc_a, doc_b)
        self.assertEqual(doc_a[2], "")
        self.assertEqual(set(doc_a[0]), {"format", "machine", "version", "rows"})
        self.assertEqual([r["id"] for r in doc_a[0]["rows"]], ["s-a"])


class ConfigRoute(ConfigCase):
    def setUp(self):
        super().setUp()
        self.server()

    def test_bad_bodies_write_nothing(self):
        self.config(OLD)
        b0 = read_bytes(self.cfile)
        spy = unittest.mock.Mock(wraps=tracker.set_config_key)
        self.patch(tracker, "set_config_key", spy)
        bad = [b"", b"{", b"[]", b"null", b"5", b'"notify"', b"{}", b'{"value": 1}', b'{"key": 5, "value": 1}',
               b'{"key": null, "value": 1}', b'{"key": ["notify"], "value": 1}', b'{"key": "", "value": 1}',
               b'{"key": "   ", "value": 1}', b'{"key": "notify"}', b'{"key": "notify", "value": true, "remove": true}',
               b'{"key": "notify", "remove": false}', b'{"key": "notify", "remove": 1}',
               b'{"key": "notify", "remove": "yes"}', b"[" * 5000]
        for body in bad:
            self.assertEqual(self.post("/api/config", body), (400, {"ok": False, "message": CONFIG_BAD_BODY}),
                             body[:60])
        big = json.dumps({"key": "x_custom", "value": "A" * 20000}).encode()
        self.assertEqual(object.__new__(tracker_web.Handler)._set_config(big[:10000]),
                         (400, {"ok": False, "message": CONFIG_BAD_BODY}))
        self.assertIn(self.post("/api/config", big)[0], (400, None))
        self.assertEqual(spy.call_count, 0)
        self.assertEqual(read_bytes(self.cfile), b0)
        self.no_last()
        self.assertEqual(self.tmp_files(), [])

    def test_refused_values_and_their_messages(self):
        self.config(OLD)
        b0 = read_bytes(self.cfile)
        m0 = read_bytes(self.mfile)
        answers = []
        cases = [({"key": "notify_after", "value": 99999}, "notify_after must be a number from 0 to 3600; nothing saved."),
                 ({"key": "ask_paragraphs", "value": 9}, "ask_paragraphs must be a whole number from 1 to 5; nothing saved."),
                 ({"key": "notify", "value": MARK}, "notify must be true or false; nothing saved."),
                 ({"key": "hubs", "value": [{"url": "ftp://" + MARK}]}, KEPT("hubs")),
                 ({"key": "profiles", "remove": True}, KEPT("profiles")),
                 (b'{"key": "x_custom", "value": NaN}', "x_custom must be plain JSON, without NaN or Infinity; nothing saved.")]
        for body, text in cases:
            got = self.post("/api/config", body)
            answers.append(json.dumps(got[1]))
            self.assertEqual(got, (400, {"ok": False, "message": text}), text)
            self.assertEqual(read_bytes(self.cfile), b0)
            self.assertEqual(read_bytes(self.mfile), m0)
            self.no_last()
        for a in answers:
            self.assertNotIn(MARK.lower(), a.lower())
        self.assertNotIn(MARK.lower(), self.log().lower())
        self.assertEqual(self.post("/api/config", {"key": "notify_after", "value": 5}),
                         (200, {"ok": True, "message": "notify_after already has that value; nothing changed."}))
        self.no_last()
        self.assertEqual(self.post("/api/config", {"key": "x_custom", "value": None}),
                         (200, {"ok": True, "message": "x_custom saved."}))
        self.assertIn("x_custom", read_json(self.cfile))
        self.assertIsNone(read_json(self.cfile)["x_custom"])
        self.assertEqual(self.post("/api/config", {"key": "ignore", "remove": True}),
                         (200, {"ok": True, "message": "ignore removed; its default applies."}))
        self.assertEqual(self.post("/api/config", {"key": "ignore", "remove": True}),
                         (200, {"ok": True, "message": "ignore is not set; nothing changed."}))
        self.assertEqual(self.post("/api/config", {"key": "<b>k", "value": MARK}),
                         (200, {"ok": True, "message": "<b>k saved."}))

    def test_a_broken_file_is_shown_and_never_written(self):
        raw = b'{"notify": tru'
        write_bytes(self.cfile, raw)
        status, answer = self.get("/api/config")
        self.assertEqual(status, 200, answer)
        self.assertIsNone(answer["config"])
        self.assertIs(answer["has_last"], False)
        self.assertEqual(answer["keys"], KEYS)
        self.assertEqual(answer["defaults"], DEFAULTS)
        self.assertTrue(answer["problem"].startswith("tracker-config.json "), answer["problem"])
        self.assertTrue(answer["problem"].endswith(PROBLEM_END), answer["problem"])
        self.assertEqual(answer["connections"], NO_CONN)
        self.assertEqual(self.post("/api/config", {"key": "notify_after", "value": 10}),
                         (400, {"ok": False, "message": BROKEN}))
        self.assertEqual(read_bytes(self.cfile), raw)
        self.no_last()
        status, snap = self.sessions()
        self.assertEqual(status, 200, snap)
        self.assertEqual(snap["notify"], ALL_ON)

    def test_non_ascii_missing_blank_and_byte_copied_last(self):
        os.remove(self.cfile)
        status, answer = self.get("/api/config")
        self.assertEqual((status, answer["config"], answer["problem"]), (200, {}, ""))
        write_bytes(self.cfile, b"  \n")
        status, answer = self.get("/api/config")
        self.assertEqual((status, answer["config"], answer["problem"]), (200, {}, ""))
        os.remove(self.cfile)
        body = json.dumps({"key": "areas", "value": [{"name": "Büro", "env": "wsl", "folders": ["~/buero"]}]},
                          ensure_ascii=False).encode("utf-8")
        self.assertEqual(self.post("/api/config", body), (200, {"ok": True, "message": "areas saved."}))
        self.no_last()
        data = read_bytes(self.cfile)
        self.assertIn("Büro".encode("utf-8"), data)
        self.assertNotIn(b"\\u00fc", data)
        self.assertEqual(self.get("/api/config")[1]["config"]["areas"][0]["name"], "Büro")
        status, snap = self.sessions()
        self.assertEqual(status, 200, snap)
        self.assertIn("Büro", [a.get("name") for a in snap["areas"]])
        crlf = '{\r\n  "notify_after": 5,\r\n  "x_custom": "Büro"\r\n}\r\n'.encode("utf-8")
        write_bytes(self.cfile, crlf)
        self.assertEqual(self.post("/api/config", {"key": "notify_after", "value": 7}),
                         (200, {"ok": True, "message": "notify_after saved."}))
        self.assertEqual(read_bytes(self.last), crlf)
        self.assertEqual(read_json(self.cfile), {"notify_after": 7, "x_custom": "Büro"})


class SessionsNotify(ConfigCase):
    def test_the_block_follows_the_readers_and_stays_out_of_snapshot(self):
        off = ({"notify": False}, {"notify": 0}, {"notify": "off"}, {"notify": " NO "})
        on = ({}, {"notify": True}, {"notify": "yes"}, {"notify_kinds": {"question": False}}, [1])
        for cfg in off:
            self.assertIs(tracker_web.notify_switch(cfg), False, cfg)
        for cfg in on:
            self.assertIs(tracker_web.notify_switch(cfg), True, cfg)
        for cfg in off + on:
            if not isinstance(cfg, dict):
                continue
            self.assertEqual(tracker_web.notify_state(cfg),
                             {"on": tracker_web.notify_switch(cfg), "kinds": tracker.notify_kinds(cfg),
                              "mute": tracker.notify_mute(cfg), "windows": os.name == "nt"}, cfg)
            self.assertEqual(tracker_web.notify_on(cfg), os.name == "nt" and tracker_web.notify_switch(cfg), cfg)
        self.config({"notify": "off", "notify_kinds": {"question": False}})
        self.assertIs(tracker_web.notify_switch(), False)
        self.server()
        status, snap = self.sessions()
        self.assertEqual(status, 200, snap)
        self.assertEqual(snap["notify"], tracker_web.notify_state(tracker.read_config()))
        self.assertIs(snap["notify"]["on"], False)
        self.assertEqual(snap["notify"]["kinds"], {"prompt": True, "question": False})
        self.assertNotIn("notify", tracker_web.snapshot())


# ---------------------------------------------------------------- Task 2: mutes, resets, the gate, per machine

M = "/api/notify/mute"
R = "/api/config/reset"
BODIES = {"/api/config": {"key": "notify_after", "value": 10}, M: {"session": SID1, "muted": True},
          R: {"to": "default"}, "/api/connections": {"key": "hubs", "value": []}}


class MuteRoute(ConfigCase):
    def test_session_and_project_mutes_through_the_route(self):
        self.config(OLD)
        self.server()
        col = unittest.mock.Mock(wraps=tracker.collect)
        self.patch(tracker, "collect", col)
        self.assertEqual(self.post(M, {"session": SID1, "muted": True}), (200, {"ok": True, "message": MUTED}))
        for area in ({"env": "windows", "name": "alpha"}, {"env": "wsl", "name": ""}):
            self.assertEqual(self.post(M, {"area": area, "muted": True}), (200, {"ok": True, "message": P_MUTED}))
        self.assertEqual(col.call_count, 1)
        mute = {"areas": [{"env": "windows", "name": "alpha"}, {"env": "wsl", "name": ""}], "sessions": [SID1]}
        got = read_json(self.cfile)
        self.assertEqual(got, dict(OLD, notify_mute=mute))
        self.assertEqual(list(got)[-1], "notify_mute")
        self.assertEqual(self.sessions()[1]["notify"]["mute"], mute)
        l1 = read_bytes(self.last)
        self.assertEqual(self.post(M, {"session": SID1, "muted": True}), (200, {"ok": True, "message": ALREADY}))
        self.assertEqual(read_bytes(self.last), l1)
        self.assertEqual(self.post(M, {"session": SID1, "muted": False}), (200, {"ok": True, "message": UNMUTED}))
        self.assertEqual(self.post(M, {"session": SID1, "muted": False}), (200, {"ok": True, "message": NOT_MUTED}))
        self.assertEqual(self.post(M, {"area": {"env": "windows", "name": " ALPHA"}, "muted": False}),
                         (200, {"ok": True, "message": P_UNMUTED}))
        self.assertEqual(self.baks(), [])
        self.assertEqual(self.tmp_files(), [])

    def test_prev_comes_from_the_server_rows_after_clear(self):
        self.alive()
        self.events(start(FIRST, 0, pid=66), end(FIRST, 5, reason="clear", pid=66),
                    start(AFTER, 5, pid=66, source="clear"))
        self.status(66, AFTER, status="waiting", waitingFor="approve Bash")
        self.server()
        status, snap = self.get("/api/sessions?all=1")
        self.assertEqual(status, 200, snap)
        items = [i for g in snap["groups"].values() for i in g if i.get("id") == AFTER]
        self.assertEqual([i.get("prev") for i in items], [[FIRST]])
        self.config({"notify_mute": {"areas": [], "sessions": [FIRST]}})
        b0 = read_bytes(self.cfile)
        self.assertEqual(self.post(M, {"session": AFTER, "muted": True}), (200, {"ok": True, "message": ALREADY}))
        self.assertEqual(read_bytes(self.cfile), b0)
        self.config({"notify_mute": {"areas": [], "sessions": [FIRST, SID2]}})
        self.assertEqual(self.post(M, {"session": AFTER, "muted": False, "prev": [SID2]}),
                         (200, {"ok": True, "message": UNMUTED}))
        self.assertEqual(read_json(self.cfile)["notify_mute"]["sessions"], [SID2])   # the body's prev is ignored
        self.config({"notify_mute": {"areas": [], "sessions": [FIRST]}})
        tracker._prev = {AFTER: [FIRST]}
        self.patch(tracker, "collect", unittest.mock.Mock(side_effect=RuntimeError(MARK)))
        self.assertEqual(self.post(M, {"session": AFTER, "muted": False}), (200, {"ok": True, "message": UNMUTED}))
        self.assertEqual(read_json(self.cfile)["notify_mute"]["sessions"], [])
        self.assertIn("web /api/notify/mute: rows not read: RuntimeError", self.log())
        self.assertNotIn(MARK.lower(), self.log().lower())

    def test_two_mutes_at_once_both_stick(self):
        self.config(OLD)
        self.server()
        n = self.slow_config_writes()
        gate = threading.Barrier(2)
        results = {}

        def mute(sid):
            gate.wait(10)
            results[sid] = self.post(M, {"session": sid, "muted": True})
        threads = [threading.Thread(target=mute, args=(s,)) for s in (SID1, SID2)]
        for th_ in threads:
            th_.start()
        for th_ in threads:
            th_.join(30)
            self.assertFalse(th_.is_alive())
        for sid in (SID1, SID2):
            self.assertEqual(results.get(sid), (200, {"ok": True, "message": MUTED}))
        self.assertEqual(sorted(read_json(self.cfile)["notify_mute"]["sessions"]), sorted([SID1, SID2]))
        self.assertEqual(n["max"], 1)
        self.assertEqual(self.tmp_files(), [])

    def test_bad_bodies_write_nothing(self):
        self.config(OLD)
        b0 = read_bytes(self.cfile)
        self.server()
        spy = unittest.mock.Mock(wraps=tracker.set_notify_mute)
        col = unittest.mock.Mock(wraps=tracker.collect)
        self.patch(tracker, "set_notify_mute", spy)
        self.patch(tracker, "collect", col)
        bad = [b"", b"{", b"[]", b"null", b"{}", b'{"muted": true}', b'{"session": "s1"}',
               b'{"session": "s1", "muted": "yes"}', b'{"session": "s1", "muted": 1}', b'{"session": "s1", "muted": null}',
               b'{"session": "s1", "area": {"env": "wsl", "name": ""}, "muted": true}', b'{"session": "", "muted": true}',
               b'{"session": 5, "muted": true}', b'{"session": ["s1"], "muted": true}',
               b'{"session": {"id": "s1"}, "muted": true}', b'{"area": "alpha", "muted": true}',
               b'{"area": ["wsl", ""], "muted": true}', b"[" * 5000]
        for body in bad:
            self.assertEqual(self.post(M, body), (400, {"ok": False, "message": MUTE_BAD_BODY}), body[:60])
        self.assertEqual(spy.call_count, 0)
        self.assertEqual(col.call_count, 0)
        for area in ({"env": "mac", "name": "x"}, {"env": "wsl"}):
            self.assertEqual(self.post(M, {"area": area, "muted": True}), (400, {"ok": False, "message": MUTE_BAD}))
        self.assertEqual(read_bytes(self.cfile), b0)
        self.no_last()
        self.config({"notify_mute": {"areas": [], "sessions": [f"s{n}" for n in range(500)]}})
        b1 = read_bytes(self.cfile)
        self.assertEqual(self.post(M, {"session": SID1, "muted": True}), (400, {"ok": False, "message": MUTE_FULL}))
        self.assertEqual(read_bytes(self.cfile), b1)
        self.no_last()


class ResetRoute(ConfigCase):
    def test_reset_to_last_and_to_default(self):
        self.config(dict(OLD, ignore=[]))   # an ignore pattern keeps areas and ignore (review 2, finding A)
        m0 = (read_bytes(self.mfile), os.stat(self.mfile).st_mtime_ns)
        self.server()
        self.assertEqual(self.post(R, {"to": "last"}), (400, {"ok": False, "message": NO_LAST}))
        a = read_bytes(self.cfile)
        self.assertEqual(self.post("/api/config", {"key": "notify_after", "value": 10})[0], 200)
        b = read_bytes(self.cfile)
        self.assertEqual(self.post(R, {"to": "last"}), (200, {"ok": True, "message": LAST_DONE}))
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (a, b))
        self.assertEqual(self.post(R, {"to": "default"}), (200, {"ok": True, "message": DEFAULT_DONE}))
        self.assertEqual(read_json(self.cfile), DEFAULTS)
        status, answer = self.get("/api/config")
        self.assertEqual((status, answer["config"], answer["has_last"]), (200, DEFAULTS, True))
        status, snap = self.sessions()
        self.assertEqual((status, snap["notify"], snap["areas"]), (200, ALL_ON, []))
        self.assertEqual(self.post(R, {"to": "default"}), (200, {"ok": True, "message": SAME}))
        self.assertEqual((read_bytes(self.mfile), os.stat(self.mfile).st_mtime_ns), m0)
        self.assertEqual(self.baks(), [])
        self.machine(hubs=[], profiles=[])   # nothing left to move: a broken file may be reset (review 1, finding 4)
        raw = b"\xef\xbb\xbf{\r\n \"notify\": tru"
        write_bytes(self.cfile, raw)
        self.assertEqual(self.post("/api/config", {"key": "notify_after", "value": 10}),
                         (400, {"ok": False, "message": BROKEN}))
        self.assertEqual(self.post(R, {"to": "default"}), (200, {"ok": True, "message": DEFAULT_DONE}))
        self.assertEqual(read_bytes(self.last), raw)
        self.assertEqual([read_bytes(os.path.join(self.personal, n)) for n in self.baks()], [raw])
        self.assertEqual(self.post(R, {"to": "last"}), (200, {"ok": True, "message": LAST_DONE}))
        self.assertEqual(read_bytes(self.cfile), raw)
        status, answer = self.get("/api/config")
        self.assertEqual((status, answer["config"]), (200, None))
        self.assertTrue(answer["problem"].startswith("tracker-config.json "), answer["problem"])
        log = self.log()
        self.assertIn("page server: Reset to default from the page: " + DEFAULT_DONE, log)
        self.assertIn("page server: Reset to last from the page: " + LAST_DONE, log)
        self.assertNotIn("There is no last backup", log)

    def test_reset_to_default_keeps_the_connections(self):
        self.config(UNMOVED)
        s0 = read_bytes(self.cfile)
        self.server()
        self.assertEqual(self.post(R, {"to": "default"}), (200, {"ok": True, "message": DEFAULT_KEPT}))
        self.assertEqual(read_json(self.cfile), dict(DEFAULTS, areas=AREAS, ignore=OLD["ignore"]))   # review 2, A
        self.assertEqual(read_json(self.last), OLD)
        baks = self.baks()
        self.assertEqual(len(baks), 1)
        self.assertEqual(read_bytes(os.path.join(self.personal, baks[0])), s0)
        m = read_json(self.mfile)
        self.assertEqual(m["hubs"], [{"url": HOME_HUB}])
        self.assertEqual({k: v for k, v in m.items() if k != "hubs"}, FIXTURE)
        kept = {"hubs": [{"url": HOME_HUB}], "profiles": None, "from": {"hubs": "machine", "profiles": ""},
                "problem": ""}
        self.assertEqual(self.conn(), kept)
        self.assertEqual([(h["url"], h["token"]) for h in tracker.push_config()[1]], [(HOME_HUB, FAKE_TOKEN)])
        self.assertEqual(self.post(R, {"to": "last"}), (200, {"ok": True, "message": LAST_DONE}))
        self.assertEqual(read_json(self.cfile), OLD)
        self.assertEqual(self.conn(), kept)
        self.config(UNMOVED)
        write_bytes(self.mfile, b"{bad")
        f0 = self.files()
        status, answer = self.post(R, {"to": "default"})
        self.assertEqual(status, 400, answer)
        self.assertIs(answer["ok"], False)
        self.assertTrue(answer["message"].startswith(STOP), answer["message"])
        self.assertTrue(answer["message"].endswith("Nothing changed."), answer["message"])
        self.assertEqual(self.files(), f0)

    def test_bad_bodies_write_nothing(self):
        self.config(OLD)
        self.server()
        f0 = self.files()
        spy = unittest.mock.Mock(wraps=tracker.reset_config)
        self.patch(tracker, "reset_config", spy)
        for body in (b"", b"{", b"[]", b"null", b"{}", b'{"to": 5}', b'{"to": null}', b'{"to": "Last"}',
                     b'{"to": "sideways"}', b'{"to": ["last"]}', b"[" * 5000):
            self.assertEqual(self.post(R, body), (400, {"ok": False, "message": RESET_BAD_BODY}), body[:60])
        self.assertEqual(spy.call_count, 0)
        self.assertEqual(self.files(), f0)


class Gate(ConfigCase):
    def test_network_foreign_host_and_token_are_refused(self):
        self.server()
        mocks = self.refusing("config_state", "connection_state", "set_config_key", "set_notify_mute", "reset_config",
                              "set_connection", "migrate_connections", "_write_config", "_write_machine", "collect")
        f0 = self.files()
        for hub_on in (False, True):
            self.patch(tracker_web, "HUB_ON", hub_on)
            p = self.net()
            for host in (None, False, f"hub.example:{self.port}"):
                for path, body in BODIES.items():
                    self.assertEqual(self.post(path, body, host=host), (403, FORBIDDEN), (hub_on, host, path))
                self.assertEqual(self.get("/api/config", host=host), (403, FORBIDDEN), (hub_on, host))
            p.stop()
            for path, body in BODIES.items():
                self.assertEqual(self.post(path, body, token=None)[0], 403, path)
                self.assertEqual(self.post(path, body, token="not-the-page-token")[0], 403, path)
                self.assertEqual(self.post(path, body, host=f"evil.example:{self.port}")[0], 403, path)
            self.assertEqual(self.get("/api/config", host=f"evil.example:{self.port}")[0], 403)
        for name, mock in mocks.items():
            self.assertEqual(mock.call_count, 0, name)
        self.assertEqual(self.files(), f0)
        self.assertEqual(self.get("/ping")[0], 200)

    def test_an_exception_is_logged_by_type_only(self):
        boom = RuntimeError(MARK + " " + FAKE_TOKEN)
        for name in ("config_state", "set_config_key", "set_notify_mute", "reset_config"):
            self.patch(tracker, name, unittest.mock.Mock(side_effect=boom))
        self.config(OLD)
        b0 = read_bytes(self.cfile)
        self.server()
        self.assertEqual(self.get("/api/config"), (500, {"error": ERROR}))
        for path in ("/api/config", M, R):
            self.assertEqual(self.post(path, BODIES[path]), (400, {"ok": False, "message": ERROR}), path)
        log = self.log()
        for line in ("web /api/config error: RuntimeError", "web /api/notify/mute error: RuntimeError",
                     "web /api/config/reset error: RuntimeError"):
            self.assertIn(line, log)
        self.assertNotIn(MARK.lower(), log.lower())
        self.assertFalse(FAKE_TOKEN in log)
        self.assertEqual(read_bytes(self.cfile), b0)


class PerMachine(ConfigCase):
    def test_a_push_into_a_hub_never_writes_the_config(self):
        self.patch(tracker_web, "HUB_ON", True)
        self.config(OLD)
        c0 = read_bytes(self.cfile)
        self.server()
        token, problem = th.add_machine("office laptop")
        self.assertEqual(problem, "")
        mocks = self.refusing("_write_config", "set_config_key", "set_notify_mute", "reset_config", "set_connection",
                              "migrate_connections")
        row = dict.fromkeys(ts.KEEP)
        row.update(kind="session", id="s-send", name="n", cwd=r"C:\p", state="running", start=at(0), host="", prev=[],
                   comments=[], machine="office laptop", profile="personal", asks=False, cost=0.1)
        doc, digest, problem = ts.make_doc(snap_of(row), dict(OLD, notify=False,
                                                              notify_kinds={"prompt": False, "question": False},
                                                              notify_mute={"areas": [], "sessions": ["s-send"]}),
                                           info={"id": "m-send-1", "label": "office laptop", "timezone": "UTC"})
        self.assertEqual(problem, "")
        self.assertEqual(set(doc), {"format", "machine", "version", "rows"})
        status, _, _, body = self.raw("POST", "/api/push", wire(dict(doc, sent=tp.utc_iso(time.time()))),
                                      {"Authorization": "Bearer " + token})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"ok": True})
        self.assertEqual(read_bytes(self.cfile), c0)
        self.no_last()
        for name, mock in mocks.items():
            self.assertEqual(mock.call_count, 0, name)
        self.assertIn("m-send-1", read_json(th.store_path())["machines"])
        status, _, _, text = self.raw("GET", "/api/all")
        self.assertEqual(status, 200)
        self.assertEqual(set(json.loads(text)), {"generated", "stale_after", "wsl_idle", "machines"})
        for word in ("notify_kinds", "notify_mute", "connections"):
            self.assertNotIn(word, text.decode("utf-8"))


# ---------------------------------------------------------------- Task 3: Connections, Join and Leave, the docstrings

C = "/api/connections"


class ConnectionsRoute(ConfigCase):
    def test_a_hubs_save_lands_in_the_machine_file_and_the_push_reads_it(self):
        self.config(OLD)
        c0 = read_bytes(self.cfile)
        self.server()
        self.assertEqual(self.post(C, {"key": "hubs", "value": TWO}), (200, {"ok": True, "message": "hubs saved."}))
        m = read_json(self.mfile)
        self.assertEqual(m["hubs"], TWO)
        self.assertEqual({k: v for k, v in m.items() if k != "hubs"}, FIXTURE)
        self.assertIn("Büro".encode("utf-8"), read_bytes(self.mfile))
        self.assertEqual(read_bytes(self.cfile), c0)
        self.no_last()
        self.assertEqual(self.baks(), [])
        cfg, hubs, problem = tracker.push_config()
        self.assertEqual(problem, "")
        self.assertEqual([(h["url"], h["token"]) for h in hubs], [(HOME_HUB, FAKE_TOKEN), (U2, None)])
        self.assertEqual(self.conn(), {"hubs": TWO, "profiles": None, "from": {"hubs": "machine", "profiles": ""},
                                       "problem": ""})
        text = self.raw("GET", "/api/config")[3].decode("utf-8")
        self.assertFalse(FAKE_TOKEN in text)
        self.assertNotIn(MID, text)
        m1 = (read_bytes(self.mfile), os.stat(self.mfile).st_mtime_ns)
        self.assertEqual(self.post(C, {"key": "hubs", "value": TWO}),
                         (200, {"ok": True, "message": "hubs already has that value; nothing changed."}))
        self.assertEqual((read_bytes(self.mfile), os.stat(self.mfile).st_mtime_ns), m1)
        self.assertEqual(self.post(C, {"key": "hubs", "value": [TWO[1]]}), (200, {"ok": True, "message": "hubs saved."}))
        self.assertEqual(read_json(self.mfile)["hubs"], [TWO[1]])
        self.assertTrue(read_json(self.mfile)["hub_tokens"] == {HOME_HUB: FAKE_TOKEN})   # A-7: the token is kept
        self.assertEqual(self.post(C, {"key": "hubs", "value": []}), (200, {"ok": True, "message": "hubs saved."}))
        self.assertEqual(tracker.push_config()[1], [])
        self.assertEqual(read_bytes(self.cfile), c0)

    def test_a_sender_reads_from_the_config_until_the_first_save_moves_it(self):
        self.config(UNMOVED)
        s0 = read_bytes(self.cfile)
        m0 = read_bytes(self.mfile)
        self.server()
        status, answer = self.get("/api/config")
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["connections"], {"hubs": [{"url": HOME_HUB}], "profiles": None,
                                                 "from": {"hubs": "config", "profiles": ""}, "problem": ""})
        self.assertNotIn("hubs", answer["keys"])
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.mfile)), (s0, m0))
        self.assertEqual(self.post(C, {"key": "hubs", "value": [{"url": HOME_HUB}, {"url": U2}]}),
                         (200, {"ok": True, "message": "hubs saved."}))
        self.assertEqual(read_json(self.mfile)["hubs"], [{"url": HOME_HUB}, {"url": U2}])
        self.assertEqual(read_json(self.cfile), OLD)
        baks = self.baks()
        self.assertEqual(len(baks), 1)
        self.assertEqual(read_bytes(os.path.join(self.personal, baks[0])), s0)
        self.assertEqual(read_bytes(self.last), s0)
        self.assertTrue(read_json(self.mfile)["hub_tokens"] == {HOME_HUB: FAKE_TOKEN})
        self.assertEqual(self.conn()["from"], {"hubs": "machine", "profiles": ""})
        work = os.path.join(self.tmp, ".claude-work")
        os.makedirs(work)
        profs = [{"dir": self.personal, "label": "personal"}, {"dir": work, "label": "wörk"}]
        c1, l1, k1 = read_bytes(self.cfile), read_bytes(self.last), self.baks()
        self.assertEqual(self.post(C, {"key": "profiles", "value": profs}),
                         (200, {"ok": True, "message": "profiles saved."}))
        self.assertEqual(read_json(self.mfile)["profiles"], profs)
        conn = self.conn()
        self.assertEqual(conn["profiles"], profs)
        self.assertEqual(conn["from"], {"hubs": "machine", "profiles": "machine"})
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last), self.baks()), (c1, l1, k1))

    def test_bad_bodies_refusals_and_errors_write_nothing(self):
        self.config(OLD)
        self.server()
        f0 = self.files()
        answers = []

        def post(body):
            got = self.post(C, body)
            answers.append(json.dumps(got[1]) if not isinstance(got[1], bytes) else got[1].decode("utf-8", "replace"))
            return got
        spy = unittest.mock.Mock(wraps=tracker.set_connection)
        self.patch(tracker, "set_connection", spy)
        for body in (b"", b"{", b"[]", b"null", b"5", b"{}", b'{"value": []}', b'{"key": 5, "value": []}',
                     b'{"key": null, "value": []}', b'{"key": ["hubs"], "value": []}', b'{"key": "hubs"}',
                     b'{"key": "hubs", "remove": true}', b'{"key": "hubs", "value": [], "remove": true}', b"[" * 5000):
            self.assertEqual(post(body), (400, {"ok": False, "message": CONN_BAD_BODY}), body[:60])
        big = json.dumps({"key": "hubs", "value": [{"url": "http://h:1", "note": "A" * 20000}]}).encode()
        self.assertEqual(object.__new__(tracker_web.Handler)._set_connection(big[:10000]),
                         (400, {"ok": False, "message": CONN_BAD_BODY}))
        self.assertIn(self.post(C, big)[0], (400, None))
        self.assertEqual(spy.call_count, 0)
        self.assertEqual(post({"key": "hub_tokens", "value": {}}), (400, {"ok": False, "message": ONLY_CONN}))
        for body in ({"key": "hubs", "value": [{"url": "ftp://" + MARK}]}, {"key": "hubs", "value": None},
                     {"key": "hubs", "value": [HOME_HUB]}, b'{"key": "hubs", "value": NaN}'):
            self.assertEqual(post(body), (400, {"ok": False, "message": HUBS_RULE + "; nothing saved."}), body)
        self.assertEqual(post({"key": "profiles", "value": [{"dir": "relative/" + MARK, "label": "x"}]}),
                         (400, {"ok": False, "message": PROFILES_RULE + "; nothing saved."}))
        self.assertEqual(self.files(), f0)
        write_bytes(self.mfile, b"{bad")
        f1 = self.files()
        status, answer = self.get("/api/config")
        self.assertEqual((status, answer["config"], answer["connections"]["hubs"]), (200, OLD, None))
        self.assertNotEqual(answer["connections"]["problem"], "")
        status, answer = post({"key": "hubs", "value": [{"url": HOME_HUB}]})
        self.assertEqual(status, 400, answer)
        self.assertTrue(answer["message"].startswith("Cannot read "))
        self.assertEqual(self.files(), f1)
        self.machine()
        self.patch(tracker, "set_connection", unittest.mock.Mock(side_effect=RuntimeError(MARK + " " + FAKE_TOKEN)))
        self.assertEqual(post({"key": "hubs", "value": []}), (400, {"ok": False, "message": ERROR}))
        log = self.log()
        self.assertIn("web /api/connections error: RuntimeError", log)
        for a in answers:
            self.assertNotIn(MARK.lower(), a.lower())
        self.assertNotIn(MARK.lower(), log.lower())
        self.assertFalse(FAKE_TOKEN in log)


class PageWrites(ConfigCase):
    def setUp(self):
        super().setUp()
        self.patch(tp, "probe_hub", lambda url, timeout=None: (True, "reachable"))
        self.patch(tp, "hub_kind", lambda url, timeout=None: "old")   # no connection to a made-up name
        self.patch(tp, "hub_proves", lambda url, token, timeout=None: False)
        self.patch(tracker_web, "start_push", lambda: True)

    def test_join_and_leave_write_no_config(self):
        self.config(OLD)
        c0 = read_bytes(self.cfile)
        self.server()
        w = unittest.mock.Mock(wraps=tracker._write_config)
        self.patch(tracker, "_write_config", w)
        status, answer = self.post("/api/hub/join", {"address": "backup-desktop:47999"})
        self.assertEqual((status, answer.get("ok")), (200, True), answer.get("message"))
        status, answer = self.post("/api/hub/leave", {"address": U2})
        self.assertEqual((status, answer.get("ok")), (200, True), answer.get("message"))
        self.patch(tracker_web.Handler, "_probe_all", staticmethod(lambda urls, token: (urls[0], "reachable")))
        self.patch(tp, "check_now", lambda *a, **kw: [{"ok": True}])
        got = object.__new__(tracker_web.Handler)._join_with_code({"hosts": ["backup-desktop"], "port": 47999,
                                                                    "token": "j" * 43})
        self.assertEqual(got[0], 200, got[1].get("message"))
        self.assertEqual(w.call_count, 0)
        self.assertEqual(read_bytes(self.cfile), c0)
        self.no_last()
        self.assertEqual(self.baks(), [])
        self.assertEqual(read_json(self.mfile)["hubs"], [{"url": U2}])
        self.assertTrue(tracker.hub_tokens()[U2] == "j" * 43)

    def test_from_a_sender_the_first_join_moves_once(self):
        self.config(UNMOVED)
        s0 = read_bytes(self.cfile)
        self.server()
        status, answer = self.post("/api/hub/join", {"address": "backup-desktop:47999"})
        self.assertEqual((status, answer.get("ok")), (200, True), answer.get("message"))
        self.assertEqual(read_json(self.mfile)["hubs"], [{"url": HOME_HUB}, {"url": U2}])
        self.assertEqual(read_json(self.cfile), OLD)
        baks = self.baks()
        self.assertEqual(len(baks), 1)
        self.assertEqual(read_bytes(os.path.join(self.personal, baks[0])), s0)
        self.assertEqual(read_bytes(self.last), s0)
        k1, l1 = self.baks(), read_bytes(self.last)
        status, answer = self.post("/api/hub/leave", {"address": U2})
        self.assertEqual((status, answer.get("ok")), (200, True), answer.get("message"))
        self.assertEqual(self.baks(), k1)
        self.assertEqual(read_bytes(self.last), l1)
        self.assertEqual(read_json(self.mfile)["hubs"], [{"url": HOME_HUB}])
        self.assertTrue(tracker.hub_tokens() == {HOME_HUB: FAKE_TOKEN})


class PageProfileFolders(ConfigCase):
    """Every account on this computer can read the page's token, so the page adds only folders inside the home folder
    (here self.tmp); folders already stored and unchanged stay, and tracker.set_connection is not limited."""

    def setUp(self):
        super().setUp()
        self.outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.outside, True)
        self.work = os.path.join(self.tmp, ".claude-work")
        os.makedirs(self.work)
        self.server()

    def save(self, *folders, **over):
        value = [{"dir": d, "label": "p%d" % n} for n, d in enumerate(folders)]
        return self.post(C, {"key": "profiles", "value": over.get("value", value)})

    def refused(self, folder):
        before = read_bytes(self.mfile)
        status, answer = self.save(self.work, folder)
        self.assertEqual((status, answer["ok"]), (400, False), folder)
        self.assertIn("inside your home folder", answer["message"])
        self.assertEqual(read_bytes(self.mfile), before)

    def test_inside_the_home_folder_is_saved(self):
        folders = [self.tmp, self.work, os.path.join("~", ".claude-new")]
        if os.name == "nt":
            folders.append(self.work.upper() + "\\x")
        for d in folders:
            with self.subTest(d=d):
                self.assertEqual(self.save(d)[0], 200)

    def test_outside_folders_are_refused(self):
        for d in (self.outside, os.path.join(self.tmp, "..", os.path.basename(self.outside)),
                  "//server.invalid/share/.claude", "\\\\server.invalid\\share\\.claude", self.tmp + "-sibling"):
            with self.subTest(d=d):
                if not os.path.isabs(os.path.expanduser(d)):
                    continue   # "//server..." on some systems: the rule for "dir" refuses it
                self.refused(d)

    def test_a_link_inside_the_home_folder_that_leads_outside_is_refused(self):
        link = os.path.join(self.tmp, "link")
        try:
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(self.outside, link)
                self.addCleanup(os.rmdir, link)   # the junction, not the folder it points to
            else:
                os.symlink(self.outside, link)
        except (OSError, AttributeError) as e:
            self.skipTest("cannot make a link: %s" % e)
        self.refused(link)
        self.refused(os.path.join(link, "sub"))

    def test_a_stored_outside_folder_stays_while_another_row_changes(self):
        kept = {"dir": self.outside, "label": "kept"}
        self.machine(profiles=[kept])
        value = [kept, {"dir": self.work, "label": "work"}]
        self.assertEqual(self.save(value=value)[0], 200)
        self.assertEqual(read_json(self.mfile)["profiles"], value)
        for changed in ({"dir": self.outside, "label": "renamed"}, {"dir": self.outside + "-b", "label": "kept"}):
            with self.subTest(changed=changed):
                self.assertEqual(self.save(value=[changed])[0], 400)
                self.assertEqual(read_json(self.mfile)["profiles"], value)

    @unittest.skipUnless(os.name == "nt", "UNC paths are Windows paths")
    def test_a_home_folder_on_a_share_holds_its_own_folders_only(self):
        home = r"\\server.invalid\homes\me"
        with unittest.mock.patch.dict(os.environ, {"USERPROFILE": home}), \
                unittest.mock.patch("os.path.realpath", lambda p: p):   # nothing here touches the network
            self.assertTrue(tracker._in_home(home + r"\.claude-work"))
            self.assertTrue(tracker._in_home("~/.claude-work"))
            for other in (r"\\server.invalid\homes\them", r"\\other.invalid\homes\me\x", self.outside):
                self.assertFalse(tracker._in_home(other), other)
        mapped = {r"H:\me": home, r"H:\me\x": home + r"\x", r"H:\me\link": r"\\other.invalid\s"}
        with unittest.mock.patch.dict(os.environ, {"USERPROFILE": r"H:\me"}), \
                unittest.mock.patch("os.path.realpath", lambda p: mapped.get(p, p)):
            self.assertTrue(tracker._in_home(r"H:\me\x"))
            self.assertFalse(tracker._in_home(r"H:\me\link"))

    def test_the_tracker_function_itself_is_not_limited(self):
        self.assertIs(tracker.set_connection("profiles", [{"dir": self.outside, "label": "x"}])[0], True)


# ---------------------------------------------------------------- Session move in Settings

S = "/api/session-move"
MOVE_BAD_BODY = ('The request must be {"folder": "<full path>", "projects": "<full path>", "personal": ["<label>"]}, '
                 'each one optional, at most 10,000 bytes; nothing saved.')
MOVE_EMPTY = "The synced folder and the projects folder cannot be empty; nothing saved."
MOVE_NOT_WINDOWS = "Session move works on Windows only; nothing saved."
SAVED = (200, {"ok": True, "message": "Saved."})


class MoveRoute(ConfigCase):
    def setUp(self):
        super().setUp()
        self.patch(tracker_pack, "WINDOWS", True)   # the same answers in WSL
        self.synced, self.projects, self.work = (os.path.join(self.tmp, n) for n in ("synced", "projects", "work"))
        for d in (self.synced, self.projects, self.work):
            os.makedirs(d)
        self.server()

    def two(self, **over):
        self.machine(profiles=[{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": "work"}],
                     **over)

    def read(self, **over):
        want = {"windows": True, "problem": "", "folder": "", "projects": "", "missing": False, "gone": [],
                "profiles": [], "check": tracker_check.command("session-check")}
        self.assertEqual(self.get(S), (200, dict(want, **over)))

    def profile_list(self, *personal):
        return [{"label": x, "personal": x in personal} for x in ("personal", "work")]

    def test_not_set_up_then_saved_and_read_back(self):
        self.two()
        self.read(profiles=self.profile_list())
        body = {"folder": self.synced + os.sep, "projects": self.projects, "personal": ["Personal"]}
        self.assertEqual(self.post(S, body), SAVED)
        self.assertEqual(read_json(self.mfile)["session_move"],
                         {"folder": os.path.normpath(self.synced), "projects": os.path.normpath(self.projects),
                          "personal": ["Personal"]})
        self.read(folder=os.path.normpath(self.synced), projects=os.path.normpath(self.projects),
                  profiles=self.profile_list("personal"))
        self.assertEqual(self.post(S, {"personal": []}), SAVED)   # what is not sent stays
        self.read(folder=os.path.normpath(self.synced), projects=os.path.normpath(self.projects),
                  profiles=self.profile_list())
        for secret in (MID, FAKE_TOKEN, "hub_tokens"):
            self.assertNotIn(secret, self.raw("GET", S)[3].decode("utf-8"))

    def test_one_unlabelled_profile_a_missing_folder_and_a_label_that_is_gone(self):
        gone = os.path.join(self.tmp, "not there")
        self.machine(session_move={"folder": gone, "projects": 5, "personal": ["old", 7]})
        self.read(folder=gone, missing=True, gone=["old"])
        self.assertEqual(self.post(S, {"personal": []}), SAVED)   # the missing folder is not checked again
        self.assertEqual(read_json(self.mfile)["session_move"]["folder"], gone)
        self.machine(session_move="nonsense")
        self.read()

    def test_refusals_are_setups_own_text_and_change_nothing(self):
        self.two()
        m0 = read_bytes(self.mfile)
        gone = os.path.join(self.tmp, "not there")
        cases = [({"folder": gone}, f"{gone} is not an existing folder with a full path"),
                 ({"folder": self.synced, "projects": "projects"},
                  "projects is not an existing folder with a full path"),
                 ({"folder": self.synced, "personal": ["home"]}, 'no profile is labelled "home" here'),
                 ({"folder": ""}, MOVE_EMPTY), ({"folder": self.synced, "projects": "  "}, MOVE_EMPTY)]
        for body, text in cases:
            self.assertEqual(self.post(S, body), (400, {"ok": False, "message": text}), body)
            self.assertEqual(read_bytes(self.mfile), m0, body)

    def test_a_machine_file_that_cannot_be_used_or_written(self):
        self.two()
        m0 = read_bytes(self.mfile)
        body = {"folder": self.synced}
        with unittest.mock.patch.object(tracker, "_write_machine", return_value="disk full"):
            self.assertEqual(self.post(S, body),
                             (400, {"ok": False, "message": f"cannot write {self.mfile}: disk full"}))
        with unittest.mock.patch.object(tracker, "ensure_machine", return_value=None):
            self.assertEqual(self.post(S, body),
                             (400, {"ok": False, "message": f"cannot read or create {self.mfile}"}))
        self.assertEqual(read_bytes(self.mfile), m0)
        write_bytes(self.mfile, b"{")
        status, answer = self.get(S)
        self.assertEqual(status, 200, answer)
        self.assertTrue(answer["problem"])
        self.assertEqual(self.post(S, body)[0], 400)
        self.assertEqual(read_bytes(self.mfile), b"{")

    def test_a_new_folder_outside_the_home_folder_is_refused(self):
        outside = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside, True)
        self.two()
        m0 = read_bytes(self.mfile)
        for key in ("folder", "projects"):
            for d in (outside, os.path.join(self.tmp, "..", os.path.basename(outside)), "//server.invalid/share"):
                self.assertEqual(self.post(S, {key: d}), (400, {
                    "ok": False, "message": tracker_web.MOVE_OUTSIDE.format(option="--" + key)}), (key, d))
        self.assertEqual(read_bytes(self.mfile), m0)
        tracker_pack.setup(outside, outside)   # the command is not limited, and what it stored stays
        self.assertEqual(self.post(S, {"folder": outside, "projects": outside, "personal": ["work"]}), SAVED)
        self.read(folder=outside, projects=outside, profiles=self.profile_list("work"))

    def test_bad_bodies_write_nothing(self):
        self.two()
        m0 = read_bytes(self.mfile)
        spy = unittest.mock.Mock(side_effect=AssertionError("setup"))
        self.patch(tracker_pack, "setup", spy)
        bad = [b"", b"{", b"[]", b"null", b"5", b'"x"', b"[" * 5000, b'{"other": 1}', b'{"folder": 5}',
               b'{"folder": null}', b'{"projects": ["a"]}', b'{"personal": "work"}', b'{"personal": null}',
               b'{"personal": [1]}', b'{"personal": [""]}', b'{"folder": "a", "session_move": {}}']
        for body in bad:
            self.assertEqual(self.post(S, body), (400, {"ok": False, "message": MOVE_BAD_BODY}), body[:60])
        big = b'{"personal": []}' + b" " * 20000
        self.assertEqual(object.__new__(tracker_web.Handler)._set_move(big[:10000]),
                         (400, {"ok": False, "message": MOVE_BAD_BODY}))
        self.assertIn(self.post(S, big)[0], (400, None))
        self.assertEqual(spy.call_count, 0)
        self.assertEqual(read_bytes(self.mfile), m0)

    def test_not_windows_reads_and_saves_nothing(self):
        self.patch(tracker_pack, "WINDOWS", False)
        m0 = read_bytes(self.mfile)
        self.read(windows=False)
        self.assertEqual(self.post(S, {"folder": self.synced}), (400, {"ok": False, "message": MOVE_NOT_WINDOWS}))
        self.assertEqual(read_bytes(self.mfile), m0)

    def test_network_foreign_host_and_no_token_are_refused(self):
        self.patch(tracker_pack, "setup", unittest.mock.Mock(side_effect=AssertionError("setup")))
        self.patch(tracker_pack, "stored", unittest.mock.Mock(side_effect=AssertionError("stored")))
        body = {"folder": self.synced}
        for hub_on in (False, True):
            self.patch(tracker_web, "HUB_ON", hub_on)
            p = self.net()
            self.assertEqual(self.post(S, body), (403, FORBIDDEN), hub_on)
            self.assertEqual(self.get(S), (403, FORBIDDEN), hub_on)
            p.stop()
            self.assertEqual(self.post(S, body, token=None), (403, FORBIDDEN))
            self.assertEqual(self.post(S, body, token="not-the-page-token"), (403, FORBIDDEN))
            self.assertEqual(self.post(S, body, host=f"evil.example:{self.port}"), (403, FORBIDDEN))
            self.assertEqual(self.get(S, host=f"evil.example:{self.port}")[0], 403)
        self.assertEqual((tracker_pack.setup.call_count, tracker_pack.stored.call_count), (0, 0))

    def test_an_exception_is_logged_by_type_only(self):
        boom = RuntimeError(MARK)
        for name in ("setup", "stored"):
            self.patch(tracker_pack, name, unittest.mock.Mock(side_effect=boom))
        self.assertEqual(self.get(S), (500, {"error": ERROR}))
        self.assertEqual(self.post(S, {}), (400, {"ok": False, "message": ERROR}))
        self.assertIn("web /api/session-move error: RuntimeError", self.log())
        self.assertNotIn(MARK.lower(), self.log().lower())


class DocString(unittest.TestCase):
    def test_areas_example_is_generic_and_the_routes_are_named(self):
        doc = tracker_web.areas.__doc__
        self.assertTrue(EXAMPLE in doc, "the generic areas() example is missing")
        self.assertEqual(doc.count('"name":'), 1)
        for phrase in ("/api/config", "/api/notify/mute", "/api/config/reset", "/api/connections", "/api/session-move",
                       "notify_kinds",
                       "notify_mute", "Reset to last", "Reset to default", "tracker-config.json.last",
                       '"hubs" and "profiles" are kept in tracker-machine.json'):
            self.assertTrue(phrase in tracker_web.__doc__, phrase)


if __name__ == "__main__":
    unittest.main()
