"""Tests for plan 05-01 (TZ-01, TZ-03): the Region's write and read in the page server: POST /api/timezone (a person's
save and the page's one seed), the top-level "timezone" and "timezone_set" of GET /api/sessions and GET /api/setup,
the push build, and the machine command.
Run: python -m unittest discover -s tests -p "test_web_timezone.py"

Every test runs in its own temp TRACKER_HOME with HOME and USERPROFILE beside it, CLAUDE_CONFIG_DIR and TRACKER_BACKUP
removed; the host name is patched to office-laptop, and tracker.firewall_line and tracker_web.restart_self are
patched (no PowerShell, no child process). Every server listens on a free 127.0.0.1 port, a network caller is
simulated by patching Handler._client_ip. Tokens are made up and never put into a failure message.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import http.client
import io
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
import tracker_snapshot as ts  # noqa: E402
import tracker_hub as th  # noqa: E402

NET = "192.0.2.10"           # a documentation address: what a network client looks like to the gate
MID = "m-tz-1"
HOST = "office-laptop"
FAKE_TOKEN = "t" * 43        # made up, never a real token
FIXTURE = {"id": MID, "label": "office laptop", "timezone": "UTC", "new_install": False, "setup_choice": "single",
           "hub_tokens": {"http://home-desktop:47999": FAKE_TOKEN}}
FORBIDDEN = {"error": "forbidden"}
INVALID = "The time zone must be an IANA name such as Asia/Singapore or UTC."
BAD_BODY = 'The request must be {"timezone": "<Area/City or UTC>"}.'
CHOSEN = "The Region was already chosen, so this browser's zone was not saved."
FLAGGED = dict(FIXTURE, timezone_set=True)   # the FIXTURE has no "timezone_set", like every existing file
ERROR = "error, see tracker.log"
USAGE = "usage: python tracker.py machine [--label <name>] [--timezone <Area/City>]"
REAL_SERVER = tracker_web.Server


def SET(zone):
    return f"Region set to {zone}."


def SAME(zone):
    return f"Region is already {zone}."


def SEED(zone):
    return {"timezone": zone, "seed": True}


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


def no_zone_data(names=()):
    """zoneinfo.available_timezones() patched, so no test depends on this machine's zone data."""
    try:
        import zoneinfo  # noqa: F401
    except ImportError:
        raise unittest.SkipTest("no zoneinfo (Python 3.8)")
    return unittest.mock.patch("zoneinfo.available_timezones", return_value=set(names))


def call(fn, *a):
    """(return value, captured stdout)."""
    out = io.StringIO()
    with unittest.mock.patch("sys.stdout", out):
        code = fn(*a)
    return code, out.getvalue()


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


class RegionCase(unittest.TestCase):
    """This machine (office laptop, MID) as a page server; personal = <tmp>/.claude (TRACKER_HOME); the host name,
    the firewall query and the restart are patched; module state restored after each test."""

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
        self.said = []
        self.patch(tracker_web, "HUB", th.Hub())
        self.patch(tracker_web, "HUB_ON", False)
        root = os.path.normcase(os.path.abspath(self.tmp))
        for p in (tracker.default_home(), tracker.machine_path(), tracker.shared_path("tracker-config.json"),
                  tracker.path("tracker.log")):
            p = os.path.normcase(os.path.abspath(p))
            self.assertEqual(os.path.commonpath([p, root]), root, p)
        self.mfile = tracker.machine_path()
        self.machine()
        write_json(os.path.join(self.personal, "tracker-config.json"), {})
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
        found = []
        for d, _, names in os.walk(self.personal):
            found += [n for n in names if n.startswith(".tracker-machine-") and n.endswith(".tmp")]
        return found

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

    def sessions(self):
        """(status, parsed body) of GET /api/sessions."""
        return self.get("/api/sessions")

    def setup(self):
        """(status, parsed body) of GET /api/setup."""
        return self.get("/api/setup")

    def spy_writer(self):
        """tracker._write_machine as a Mock that calls the real one."""
        spy = unittest.mock.Mock(wraps=tracker._write_machine)
        self.patch(tracker, "_write_machine", spy)
        return spy


class Tracer(RegionCase):
    def test_page_sets_the_region_and_the_push_carries_it(self):
        self.server()
        run0 = tracker_web.RUN
        before = self.files()
        status, answer = self.post("/api/timezone", {"timezone": "Europe/London"})
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer, {"ok": True, "timezone": "Europe/London", "message": SET("Europe/London")})
        got = read_json(self.mfile)
        self.assertEqual(got, dict(FIXTURE, timezone="Europe/London", timezone_set=True))
        self.assertEqual(list(got), list(FIXTURE) + ["timezone_set"])
        self.assertEqual(self.tmp_files(), [])
        after = self.files()
        for rel, data in after.items():
            if rel != os.path.basename(self.mfile):
                self.assertEqual(data, before.get(rel), rel)
        self.assertEqual(set(after), set(before))
        for where, (st, body) in (("sessions", self.sessions()), ("setup", self.setup())):
            self.assertEqual(st, 200, where)
            self.assertEqual(body.get("timezone"), "Europe/London", where)
            self.assertIs(body.get("timezone_set"), True, where)
        doc, _, problem = tracker_web.push_doc()
        self.assertEqual(problem, "")
        self.assertEqual(doc["machine"]["timezone"], "Europe/London")
        self.assertEqual(set(doc["machine"]), {"id", "label", "timezone"})
        self.assertEqual(tracker_web.RUN, run0)
        self.assertIs(getattr(self.srv, "restart", False), False)
        self.assertIs(self.restart.called, False)


class RegionWrite(RegionCase):
    def test_same_value_writes_nothing(self):
        self.server()
        w = self.spy_writer()
        self.assertEqual(self.post("/api/timezone", {"timezone": "UTC"}),
                         (200, {"ok": True, "timezone": "UTC", "message": SET("UTC")}))
        self.assertEqual(w.call_count, 1)
        self.assertEqual(read_json(self.mfile), FLAGGED)   # the stored value that only lacked the flag gets it
        b1 = read_bytes(self.mfile)
        self.assertEqual(self.post("/api/timezone", {"timezone": "UTC"}),
                         (200, {"ok": True, "timezone": "UTC", "message": SAME("UTC")}))
        self.assertEqual(w.call_count, 1)
        self.assertEqual(read_bytes(self.mfile), b1)
        self.assertEqual(self.post("/api/timezone", {"timezone": "Asia/Tokyo"}),
                         (200, {"ok": True, "timezone": "Asia/Tokyo", "message": SET("Asia/Tokyo")}))
        self.assertEqual(self.post("/api/timezone", {"timezone": "Asia/Tokyo"}),
                         (200, {"ok": True, "timezone": "Asia/Tokyo", "message": SAME("Asia/Tokyo")}))
        self.assertEqual(w.call_count, 2)
        self.assertEqual(tracker.set_timezone("Asia/Tokyo"), ("same", ""))
        self.assertEqual(tracker.set_timezone("UTC"), ("written", ""))
        self.assertEqual(read_json(self.mfile), FLAGGED)
        self.assertEqual(self.tmp_files(), [])

    def test_bad_bodies_write_nothing(self):
        self.server()
        w = self.spy_writer()
        b0 = read_bytes(self.mfile)
        for body in (b"", b"{", b"[]", b"null", b"5", b'"UTC"', b'{"timezone": 5}', b'{"timezone": null}',
                     b'{"timezone": ["UTC"]}', b'{"x": "UTC"}', b"[" * 5000):
            self.assertEqual(self.post("/api/timezone", body), (400, {"ok": False, "message": BAD_BODY}), body[:30])
        self.assertEqual(self.post("/api/timezone", {"timezone": ""}), (400, {"ok": False, "message": INVALID}))
        big = json.dumps({"timezone": "A" * 20000}).encode()
        h = object.__new__(tracker_web.Handler)
        self.assertEqual(h._set_timezone(big[:10000]), (400, {"ok": False, "message": BAD_BODY}))
        self.assertIn(self.post("/api/timezone", big)[0], (400, None))   # None: Windows reset the socket
        self.assertEqual(w.call_count, 0)
        self.assertEqual(read_bytes(self.mfile), b0)
        self.assertEqual(self.tmp_files(), [])

    def test_names_refused_without_echo(self):
        self.server()
        w = self.spy_writer()
        b0 = read_bytes(self.mfile)
        for zone in ("Asia", "+08:00", "../etc/passwd", "Asia/Singapore; x", " Asia/Tokyo", "Asia/Tokyo ",
                     "Asia/Tokyo\nforged", "Europe/Z\u00fcrich", "<b>x</b>", "Asia/<b>x</b>", "Asia/Tok yo"):
            self.assertEqual(self.post("/api/timezone", {"timezone": zone}),
                             (400, {"ok": False, "message": INVALID}), repr(zone))
        self.assertEqual(w.call_count, 0)
        self.assertEqual(read_bytes(self.mfile), b0)
        log = self.log()
        for text in ("forged", "Z\u00fcrich", "<b>", "passwd"):
            self.assertFalse(text in log, text)
        self.assertEqual(self.tmp_files(), [])

    def test_made_up_names_follow_valid_timezone(self):
        self.server()
        long = "A" * 200 + "/" + "B" * 200
        with no_zone_data():
            self.assertEqual(self.post("/api/timezone", {"timezone": "Mars/Base"}),
                             (200, {"ok": True, "timezone": "Mars/Base", "message": SET("Mars/Base")}))
            self.assertEqual(self.sessions()[1]["timezone"], "Mars/Base")
            self.assertEqual(self.post("/api/timezone", {"timezone": long})[0], 200)
            self.assertEqual(self.sessions()[1]["timezone"], long)
            self.assertEqual(self.setup()[1]["timezone"], long)
            self.assertEqual(read_json(self.mfile)["timezone"], long)
        self.machine()
        with no_zone_data({"UTC", "Asia/Singapore"}):
            self.assertEqual(self.post("/api/timezone", {"timezone": "Mars/Base"}),
                             (400, {"ok": False, "message": INVALID}))
            self.assertEqual(read_json(self.mfile), FIXTURE)
            self.assertEqual(self.post("/api/timezone", {"timezone": "Asia/Singapore"}),
                             (200, {"ok": True, "timezone": "Asia/Singapore", "message": SET("Asia/Singapore")}))
        self.assertEqual(self.tmp_files(), [])

    def test_no_machine_file_is_never_created(self):
        self.server()
        os.remove(self.mfile)
        status, answer = self.post("/api/timezone", {"timezone": "Asia/Tokyo"})
        self.assertEqual(status, 400)
        self.assertIs(answer["ok"], False)
        self.assertTrue(answer["message"].startswith("Cannot read "), answer)
        self.assertEqual(self.post("/api/timezone", {"timezone": "Mars Base"}),
                         (400, {"ok": False, "message": INVALID}))   # valid_timezone runs before the file is read
        self.assertIs(os.path.exists(self.mfile), False)
        self.assertEqual(self.tmp_files(), [])
        for content in (b"", b"{", b"[]", b'{"label": "x"}'):
            write_bytes(self.mfile, content)
            status, answer = self.post("/api/timezone", {"timezone": "Asia/Tokyo"})
            self.assertEqual(status, 400, content)
            self.assertTrue(answer["message"].startswith("Cannot read "), answer)
            self.assertEqual(read_bytes(self.mfile), content)
        self.machine()
        self.patch(tracker, "_write_machine", lambda info: "disk full")
        status, answer = self.post("/api/timezone", {"timezone": "Asia/Tokyo"})
        self.assertEqual(status, 400)
        self.assertTrue(answer["message"].startswith("Cannot write "), answer)
        self.assertTrue(answer["message"].endswith(": disk full"), answer)
        self.assertEqual(read_json(self.mfile), FIXTURE)
        self.assertEqual(self.tmp_files(), [])

    def test_other_body_keys_are_ignored(self):
        self.server()
        body = {"timezone": "Asia/Tokyo", "id": "m-other", "label": "<b>x</b>",
                "hub_tokens": {"http://home-desktop:47999": "y"}, "timezone_set": False}
        self.assertEqual(self.post("/api/timezone", body),
                         (200, {"ok": True, "timezone": "Asia/Tokyo", "message": SET("Asia/Tokyo")}))
        self.assertEqual(read_json(self.mfile), dict(FLAGGED, timezone="Asia/Tokyo"))   # a body never sets the flag
        self.assertEqual(self.tmp_files(), [])

    def test_two_saves_at_once_keep_every_key(self):
        self.server()
        real = tracker._write_machine
        lock = threading.Lock()
        state = {"calls": 0, "running": 0, "max": 0}

        def wrapper(info):
            with lock:
                state["calls"] += 1
                state["running"] += 1
                state["max"] = max(state["max"], state["running"])
            try:
                time.sleep(0.2)
                return real(info)
            finally:
                with lock:
                    state["running"] -= 1
        self.patch(tracker, "_write_machine", wrapper)
        gate = threading.Barrier(2)
        results = {}

        def save(zone):
            gate.wait(10)
            results[zone] = self.post("/api/timezone", {"timezone": zone})
        threads = [threading.Thread(target=save, args=(z,)) for z in ("Asia/Tokyo", "Europe/London")]
        for th_ in threads:
            th_.start()
        for th_ in threads:
            th_.join(15)
        for zone in ("Asia/Tokyo", "Europe/London"):
            self.assertEqual(results.get(zone), (200, {"ok": True, "timezone": zone, "message": SET(zone)}))
        self.assertEqual(state["calls"], 2)
        self.assertEqual(state["max"], 1)
        got = read_json(self.mfile)
        self.assertIn(got["timezone"], ("Asia/Tokyo", "Europe/London"))
        self.assertEqual(got, dict(FLAGGED, timezone=got["timezone"]))
        self.assertEqual(list(got), list(FIXTURE) + ["timezone_set"])
        self.assertEqual(self.sessions()[1]["timezone"], got["timezone"])
        self.assertEqual(self.tmp_files(), [])

    def test_an_exception_is_logged_by_type_only(self):
        self.server()
        self.patch(tracker, "set_timezone", unittest.mock.Mock(side_effect=RuntimeError("Asia/secret_zone_text")))
        self.assertEqual(self.post("/api/timezone", {"timezone": "Asia/Tokyo"}), (400, {"ok": False, "message": ERROR}))
        log = self.log()
        self.assertIn("web /api/timezone error: RuntimeError", log)
        self.assertFalse("secret_zone_text" in log)
        self.assertEqual(read_json(self.mfile), FIXTURE)
        self.assertEqual(self.tmp_files(), [])


class RegionRead(RegionCase):
    def test_sessions_and_setup_carry_the_raw_value(self):
        self.server()
        for stored in ("Asia/Singapore", "UTC", "Mars/Base", "<b>x</b>", "", "Asia/Tokyo\n"):
            self.machine(timezone=stored)
            for where, (status, body) in (("sessions", self.sessions()), ("setup", self.setup())):
                self.assertEqual(status, 200, where)
                self.assertEqual(body["timezone"], stored, where)
        for stored in (None, 5, ["UTC"], {"a": 1}):
            self.machine(timezone=stored)
            for where, (status, body) in (("sessions", self.sessions()), ("setup", self.setup())):
                self.assertEqual((status, body["timezone"]), (200, ""), (where, stored))
        info = dict(FIXTURE)
        del info["timezone"]
        write_json(self.mfile, info)
        self.assertEqual(self.sessions()[1]["timezone"], "")
        self.assertEqual(self.setup()[1]["timezone"], "")
        self.machine(timezone="Mars/Base")
        with no_zone_data({"UTC"}):
            self.assertEqual(ts.machine_block()["timezone"], "UTC")
        self.assertEqual(self.sessions()[1]["timezone"], "Mars/Base")
        self.assertTrue({"run", "hub", "codes", "hubs", "first_run", "choice"} <= set(self.setup()[1]))
        # the flag: a strict boolean
        self.machine()
        self.assertIs(self.sessions()[1]["timezone_set"], False)
        self.assertIs(self.setup()[1]["timezone_set"], False)
        self.machine(timezone_set=True)
        self.assertIs(self.sessions()[1]["timezone_set"], True)
        self.assertIs(self.setup()[1]["timezone_set"], True)
        for v in (1, "true", "yes", None, False, [], {}):
            self.machine(timezone_set=v)
            self.assertIs(self.sessions()[1]["timezone_set"], False, v)
            self.assertIs(self.setup()[1]["timezone_set"], False, v)
        self.machine(timezone="Mars/Base", timezone_set=True)
        for body in (self.sessions()[1], self.setup()[1]):
            self.assertEqual(body["timezone"], "Mars/Base")
            self.assertIs(body["timezone_set"], True)

    def test_no_usable_file_reads_as_empty(self):
        self.server()
        os.remove(self.mfile)
        for body in (self.sessions(), self.setup()):
            self.assertEqual(body[0], 200)
            self.assertEqual(body[1]["timezone"], "")
            self.assertIs(body[1]["timezone_set"], False)
        self.assertIs(os.path.exists(self.mfile), False)
        for content in (b"", b"{", b"[]", b'{"label": "x"}', b'{"label": "x", "timezone_set": true}'):
            write_bytes(self.mfile, content)
            for body in (self.sessions(), self.setup()):
                self.assertEqual(body[0], 200, content)
                self.assertEqual(body[1]["timezone"], "", content)
                self.assertIs(body[1]["timezone_set"], False, content)
            self.assertEqual(read_bytes(self.mfile), content)


class RegionGate(RegionCase):
    def test_network_and_foreign_callers_403(self):
        self.server()
        b0 = read_bytes(self.mfile)
        setter = unittest.mock.Mock(side_effect=AssertionError("set_timezone"))
        writer = unittest.mock.Mock(side_effect=AssertionError("_write_machine"))
        self.patch(tracker, "set_timezone", setter)
        self.patch(tracker, "_write_machine", writer)
        bodies = ({"timezone": "Asia/Tokyo"}, SEED("Asia/Tokyo"))
        for hub_on in (False, True):
            self.patch(tracker_web, "HUB_ON", hub_on)
            net = self.net()
            for host in (None, False, f"hub.example:{self.port}"):
                for body in bodies:
                    self.assertEqual(self.post("/api/timezone", body, host=host), (403, FORBIDDEN), (hub_on, host))
                self.assertEqual(self.get("/api/sessions", host=host)[0], 403)
                self.assertEqual(self.get("/api/setup", host=host)[0], 403)
            net.stop()
            for body in bodies:
                self.assertEqual(self.post("/api/timezone", body, token=None)[0], 403)
                self.assertEqual(self.post("/api/timezone", body, token="not-the-page-token")[0], 403)
                self.assertEqual(self.post("/api/timezone", body, host=f"evil.example:{self.port}")[0], 403)
        self.assertEqual(setter.call_count, 0)
        self.assertEqual(writer.call_count, 0)
        self.assertEqual(read_bytes(self.mfile), b0)
        self.assertEqual(self.get("/ping")[0], 200)


class RegionSeed(RegionCase):
    def test_a_seed_fills_an_unset_region_once(self):
        self.server()
        self.assertIs(self.sessions()[1]["timezone_set"], False)
        self.assertIs(self.setup()[1]["timezone_set"], False)
        w = self.spy_writer()
        self.assertEqual(self.post("/api/timezone", SEED("Asia/Tokyo")),
                         (200, {"ok": True, "timezone": "Asia/Tokyo", "message": SET("Asia/Tokyo")}))
        got = read_json(self.mfile)
        self.assertEqual(got, dict(FLAGGED, timezone="Asia/Tokyo"))
        self.assertEqual(list(got), list(FIXTURE) + ["timezone_set"])
        for body in (self.sessions()[1], self.setup()[1]):
            self.assertEqual(body["timezone"], "Asia/Tokyo")
            self.assertIs(body["timezone_set"], True)
        b1 = read_bytes(self.mfile)
        self.assertEqual(self.post("/api/timezone", SEED("Europe/London")), (409, {"ok": False, "message": CHOSEN}))
        self.assertEqual(w.call_count, 1)
        self.assertEqual(read_bytes(self.mfile), b1)
        self.machine()
        self.assertEqual(self.post("/api/timezone", SEED("UTC")),
                         (200, {"ok": True, "timezone": "UTC", "message": SET("UTC")}))
        self.assertEqual(read_json(self.mfile), FLAGGED)   # a seed of the stored value adds the flag
        for v in (1, "true", "yes", None, False):
            self.machine(timezone_set=v)
            self.assertEqual(self.post("/api/timezone", SEED("Asia/Tokyo"))[0], 200, v)
            self.assertIs(read_json(self.mfile)["timezone_set"], True, v)
        self.assertEqual(self.tmp_files(), [])

    def test_a_seed_after_a_person_is_refused(self):
        self.server()
        self.assertEqual(self.post("/api/timezone", {"timezone": "Europe/London"})[0], 200)
        w = self.spy_writer()
        b0 = read_bytes(self.mfile)
        for zone in ("Asia/Tokyo", "Europe/London"):
            self.assertEqual(self.post("/api/timezone", SEED(zone)), (409, {"ok": False, "message": CHOSEN}))
        self.assertEqual(w.call_count, 0)
        self.assertEqual(read_bytes(self.mfile), b0)
        for body in (self.sessions()[1], self.setup()[1]):
            self.assertEqual(body["timezone"], "Europe/London")
            self.assertIs(body["timezone_set"], True)
        self.machine(timezone="Asia/Singapore", timezone_set=True)   # as `machine --timezone` leaves it
        b1 = read_bytes(self.mfile)
        self.assertEqual(self.post("/api/timezone", SEED("Asia/Tokyo")), (409, {"ok": False, "message": CHOSEN}))
        self.assertEqual(w.call_count, 0)
        self.assertEqual(read_bytes(self.mfile), b1)
        self.assertEqual(self.tmp_files(), [])

    def test_seed_refusals_and_bad_seed_values(self):
        self.server()
        w = self.spy_writer()
        b0 = read_bytes(self.mfile)
        for v in (False, 1, 0, "true", None, [], {}):
            self.assertEqual(self.post("/api/timezone", {"timezone": "Asia/Tokyo", "seed": v}),
                             (400, {"ok": False, "message": BAD_BODY}), v)
        for body in ({"seed": True}, {"timezone": 5, "seed": True}, {"timezone": None, "seed": True}):
            self.assertEqual(self.post("/api/timezone", body), (400, {"ok": False, "message": BAD_BODY}), body)
        for zone in ("Mars Base", "", "../etc/passwd"):
            self.assertEqual(self.post("/api/timezone", SEED(zone)), (400, {"ok": False, "message": INVALID}), zone)
        self.assertEqual(w.call_count, 0)
        self.assertEqual(read_bytes(self.mfile), b0)
        os.remove(self.mfile)
        status, answer = self.post("/api/timezone", SEED("Asia/Tokyo"))
        self.assertEqual(status, 400)
        self.assertTrue(answer["message"].startswith("Cannot read "), answer)
        self.assertIs(os.path.exists(self.mfile), False)
        for content in (b"", b"{", b"[]"):
            write_bytes(self.mfile, content)
            status, answer = self.post("/api/timezone", SEED("Asia/Tokyo"))
            self.assertEqual(status, 400, content)
            self.assertTrue(answer["message"].startswith("Cannot read "), answer)
            self.assertEqual(read_bytes(self.mfile), content)
        self.assertEqual(self.tmp_files(), [])

    def test_a_seed_never_overwrites_a_person(self):
        self.server()
        real = tracker._write_machine
        entered = threading.Event()
        lock = threading.Lock()
        written = []
        state = {"running": 0, "max": 0}

        def wrapper(info):
            entered.set()
            with lock:
                written.append(info["timezone"])
                state["running"] += 1
                state["max"] = max(state["max"], state["running"])
            try:
                time.sleep(0.2)
                return real(info)
            finally:
                with lock:
                    state["running"] -= 1
        self.patch(tracker, "_write_machine", wrapper)
        # round 1: a person's save and a seed released together
        gate = threading.Barrier(2)
        results = {}

        def person():
            gate.wait(10)
            results["person"] = self.post("/api/timezone", {"timezone": "Europe/London"})

        def seed():
            gate.wait(10)
            results["seed"] = self.post("/api/timezone", SEED("Asia/Tokyo"))
        threads = [threading.Thread(target=person), threading.Thread(target=seed)]
        for th_ in threads:
            th_.start()
        for th_ in threads:
            th_.join(15)
        self.assertEqual(results["person"], (200, {"ok": True, "timezone": "Europe/London",
                                                   "message": SET("Europe/London")}))
        self.assertIn(results["seed"][0], (200, 409))
        self.assertEqual(state["max"], 1)
        self.assertEqual(written, ["Europe/London"] if results["seed"][0] == 409 else ["Asia/Tokyo", "Europe/London"])
        self.assertEqual(read_json(self.mfile), dict(FLAGGED, timezone="Europe/London"))
        # round 2: the seed arrives while the person's write is inside the lock
        self.machine()
        written.clear()
        entered.clear()
        results.clear()

        def seed_late():
            results["entered"] = entered.wait(5)
            results["seed"] = self.post("/api/timezone", SEED("Asia/Tokyo"))
        def person_alone():
            results["person"] = self.post("/api/timezone", {"timezone": "Europe/London"})
        a = threading.Thread(target=person_alone)
        b = threading.Thread(target=seed_late)
        a.start()
        b.start()
        a.join(15)
        b.join(15)
        self.assertIs(results["entered"], True)
        self.assertEqual(results["person"], (200, {"ok": True, "timezone": "Europe/London",
                                                   "message": SET("Europe/London")}))
        self.assertEqual(results["seed"], (409, {"ok": False, "message": CHOSEN}))
        self.assertEqual(written, ["Europe/London"])
        self.assertEqual(read_json(self.mfile), dict(FLAGGED, timezone="Europe/London"))
        self.assertEqual(self.sessions()[1]["timezone"], "Europe/London")
        self.assertEqual(self.tmp_files(), [])


class RegionChosenOldFile(RegionCase):
    """Review 1, finding 2: a machine file without "timezone_set" counts as chosen when it holds a valid zone other
    than the first-run default "UTC" (a person set it with `machine --timezone` before this version)."""

    def test_old_file_with_a_set_zone_is_chosen_and_never_seeded(self):
        self.server()
        self.machine(timezone="Europe/London")
        b0 = read_bytes(self.mfile)
        for body in (self.sessions()[1], self.setup()[1]):
            self.assertEqual(body["timezone"], "Europe/London")
            self.assertIs(body["timezone_set"], True)
        w = self.spy_writer()
        self.assertEqual(self.post("/api/timezone", SEED("Asia/Singapore")), (409, {"ok": False, "message": CHOSEN}))
        self.assertEqual(w.call_count, 0)
        self.assertEqual(read_bytes(self.mfile), b0)
        self.assertEqual(self.tmp_files(), [])

    def test_old_file_holding_utc_or_nothing_usable_is_still_seeded(self):
        self.server()
        for zone in ("UTC", "", "Mars Base", 5, None):
            self.machine(timezone=zone)
            self.assertIs(self.sessions()[1]["timezone_set"], False, zone)
            self.assertIs(self.setup()[1]["timezone_set"], False, zone)
            self.assertEqual(self.post("/api/timezone", SEED("Asia/Tokyo"))[0], 200, zone)
            self.assertEqual(read_json(self.mfile), dict(FLAGGED, timezone="Asia/Tokyo"), zone)

    def test_a_present_key_that_is_not_true_is_not_chosen_whatever_the_zone(self):
        self.server()
        self.machine(timezone="Europe/London", timezone_set=False)
        self.assertIs(self.sessions()[1]["timezone_set"], False)
        self.assertEqual(self.post("/api/timezone", SEED("Asia/Tokyo"))[0], 200)

    def test_linux_first_run_zone_without_the_flag_is_still_seeded(self):
        """Review 2: on Linux/WSL the first-run zone is the system's own (Etc/UTC, America/New_York), not "UTC"; a file
        without the flag that still holds it was never chosen by a person, so the page seed fills it."""
        self.server()
        for system in ("Etc/UTC", "America/New_York"):
            self.patch(tracker, "system_timezone", lambda z=system: z)
            self.machine(timezone=system)
            self.assertIs(tracker.region_chosen(read_json(self.mfile)), False, system)
            self.assertIs(self.sessions()[1]["timezone_set"], False, system)
            self.assertIs(self.setup()[1]["timezone_set"], False, system)
            self.assertEqual(self.post("/api/timezone", SEED("Asia/Tokyo"))[0], 200, system)
            self.assertEqual(read_json(self.mfile), dict(FLAGGED, timezone="Asia/Tokyo"), system)

    def test_linux_zone_other_than_the_system_one_stays_chosen(self):
        self.server()
        self.patch(tracker, "system_timezone", lambda: "Etc/UTC")
        self.machine(timezone="Europe/London")
        self.assertIs(self.sessions()[1]["timezone_set"], True)
        self.assertEqual(self.post("/api/timezone", SEED("Asia/Tokyo")), (409, {"ok": False, "message": CHOSEN}))
        self.machine(timezone="Etc/UTC", timezone_set=True)   # a person chose the system zone: the flag wins
        self.assertIs(self.sessions()[1]["timezone_set"], True)
        self.assertEqual(self.post("/api/timezone", SEED("Asia/Tokyo"))[0], 409)

    def test_a_failing_system_zone_lookup_never_breaks_the_read(self):
        self.patch(tracker, "system_timezone", unittest.mock.Mock(side_effect=OSError("boom")))
        self.assertIs(tracker.region_chosen({"timezone": "Europe/London"}), True)
        self.assertIs(tracker.region_chosen({"timezone": "UTC"}), False)

    def test_a_person_save_of_the_stored_zone_still_sets_the_flag(self):
        self.server()
        self.machine(timezone="Europe/London")
        self.assertEqual(self.post("/api/timezone", {"timezone": "Europe/London"})[0], 200)
        self.assertEqual(read_json(self.mfile), dict(FLAGGED, timezone="Europe/London"))


class CliAndLog(RegionCase):
    def test_a_page_change_is_logged_once(self):
        self.server()
        self.assertEqual(self.post("/api/timezone", {"timezone": "Asia/Tokyo"})[0], 200)
        line = "page server: Region set to Asia/Tokyo from the page"

        def count():
            return len([l for l in self.log().splitlines() if l.endswith(line)])
        self.assertEqual(count(), 1)
        self.assertEqual(self.post("/api/timezone", {"timezone": "Asia/Tokyo"})[1]["message"], SAME("Asia/Tokyo"))
        self.assertEqual(count(), 1)
        self.assertEqual(self.post("/api/timezone", {"timezone": "Mars Base"})[0], 400)
        self.assertFalse("Mars Base" in self.log())
        self.assertEqual(self.post("/api/timezone", SEED("Europe/London"))[0], 409)
        self.assertFalse("Europe/London" in self.log())
        self.machine()   # the FIXTURE, no flag
        self.assertEqual(self.post("/api/timezone", SEED("Europe/London"))[0], 200)
        seed_line = "page server: Region set to Europe/London from the browser's zone (first page load)"
        lines = self.log().splitlines()
        self.assertEqual(len([l for l in lines if l.endswith(seed_line)]), 1)
        self.assertEqual(len([l for l in lines if l.endswith("page server: Region set to Europe/London from the page")]),
                         0)

    def test_cli_still_works_after_a_page_save(self):
        self.server()
        self.assertEqual(self.post("/api/timezone", {"timezone": "Asia/Tokyo"})[0], 200)
        code, out = call(tracker.main, ["machine", "--timezone", "Europe/London"])
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [f"id: {MID}", "label: office laptop", "time zone: Europe/London",
                                            f"file: {self.mfile}"])
        self.assertEqual(read_json(self.mfile), dict(FLAGGED, timezone="Europe/London"))
        self.assertEqual(self.sessions()[1]["timezone"], "Europe/London")   # no restart
        self.assertEqual(self.post("/api/timezone", {"timezone": "Asia/Tokyo"}),
                         (200, {"ok": True, "timezone": "Asia/Tokyo", "message": SET("Asia/Tokyo")}))
        b0 = read_bytes(self.mfile)
        self.assertEqual(call(tracker.main, ["machine", "--timezone", "Mars Base"]), (2, INVALID + "\n"))
        self.assertEqual(self.post("/api/timezone", {"timezone": "Mars Base"})[1]["message"], INVALID)
        self.assertEqual(read_bytes(self.mfile), b0)
        self.assertEqual(call(tracker.main, ["machine", "--timezone"]), (2, USAGE + "\n"))
        code, out = call(tracker.main, ["machine"])
        self.assertEqual(code, 0)
        self.assertIn("time zone: Asia/Tokyo", out.splitlines())

    def test_cli_sets_the_flag(self):
        self.server()
        self.assertIs(self.sessions()[1]["timezone_set"], False)
        self.assertIs(self.setup()[1]["timezone_set"], False)
        four = [f"id: {MID}", "label: office laptop", "time zone: UTC", f"file: {self.mfile}"]
        code, out = call(tracker.main, ["machine", "--timezone", "UTC"])   # the value already stored
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), four)
        self.assertEqual(read_json(self.mfile), FLAGGED)
        self.assertEqual(list(read_json(self.mfile)), list(FIXTURE) + ["timezone_set"])
        for body in (self.sessions()[1], self.setup()[1]):
            self.assertEqual(body["timezone"], "UTC")
            self.assertIs(body["timezone_set"], True)
        b1 = read_bytes(self.mfile)
        self.assertEqual(self.post("/api/timezone", SEED("Asia/Tokyo")), (409, {"ok": False, "message": CHOSEN}))
        self.assertEqual(read_bytes(self.mfile), b1)
        w = self.spy_writer()
        self.assertEqual(call(tracker.main, ["machine", "--timezone", "UTC"]), (0, "\n".join(four) + "\n"))
        self.assertEqual(w.call_count, 0)
        self.assertEqual(read_bytes(self.mfile), b1)
        self.machine()   # no flag
        self.assertEqual(call(tracker.main, ["machine", "--label", "home desktop"])[0], 0)
        self.assertFalse("timezone_set" in read_json(self.mfile))
        b2 = read_bytes(self.mfile)
        self.assertEqual(call(tracker.main, ["machine"])[0], 0)
        self.assertEqual(read_bytes(self.mfile), b2)   # only --timezone chooses the Region


class DocString(unittest.TestCase):
    def test_docstring_names_the_region_route(self):
        for phrase in ("/api/timezone", "Region", "timezone_set"):
            self.assertIn(phrase, tracker_web.__doc__)


if __name__ == "__main__":
    unittest.main()
