"""Tests for plan 05.1-01 (CFG-02, CFG-03): the connection settings "hubs" (the hub list) and "profiles" (the work
profiles) kept in this machine's tracker-machine.json instead of tracker-config.json, the one-time move that takes
them there, and the one last backup tracker-config.json.last that every config write keeps.
Run: python -m unittest discover -s tests -p "test_connections.py"

Every test works in its own temp TRACKER_HOME (<root>/.claude), with HOME and USERPROFILE at the temp root and
CLAUDE_CONFIG_DIR and TRACKER_BACKUP removed, and asserts that the files it touches lie in there before it acts:
nothing here reads or writes the real ~/.claude. The work-profile runs remove TRACKER_HOME and point
CLAUDE_CONFIG_DIR at <root>/.claude-work, and assert that default_home() and home() lie inside the temp root first.
The host name is patched to office-laptop, no port is opened, nothing binds 0.0.0.0, and subprocess.run is refused
in-process (the CLI runs go through REAL_RUN, captured at import). Tokens are never put into a failure message.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import io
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

REAL_RUN = subprocess.run   # captured before any test patches subprocess.run

HOST = "office-laptop"
A = "http://office-laptop:47999"
B = "http://home-desktop:47999"
MID = "a" * 32
TA = "tok-alpha-0001"
TB = "tok-beta-0002"
TJ = "join-" + "q" * 34 + "0009"
C1, C2 = 1800000001, 1800000002
AREAS = [{"name": "work", "env": "windows", "folders": ["C:/work"]},
         {"name": "personal", "env": "windows", "folders": ["C:/personal"]}]
HUBS_RULE = ('hubs must be a list of {"url": "http://<host>:<port>"} entries with http:// or https:// addresses, '
             'each hub listed once')
PROFILES_RULE = ('profiles must be a list of {"dir": a full folder path, "label": 1 to 24 characters}, each label '
                 'and folder listed once')
ONLY_TWO = "Connections holds only hubs and profiles"


def ADD_LINE(u, last4):
    return f"Added {u} (token ****{last4}). Restart the page server (Settings > Server > Restart server) so it starts sending."


def write_json(file, obj):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8", newline="") as f:
        json.dump(obj, f, indent=1)


def write_text(file, text):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def read_bytes(file):
    with open(file, "rb") as f:
        return f.read()


def not_valid(file):
    return (f"{file} is not valid JSON (python tracker.py selftest says why). Fix it first, so its other settings "
            "are not lost; nothing written.")


class Home(unittest.TestCase):
    """Copied from tests/test_setup_tracker.py Home with these changes: no tracker_web port patch and no
    tracker_hub import; helpers for the SENDER and HUB states, backups, temp files, CLI subprocesses and the
    work-profile run."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.home = os.path.join(self.root, ".claude")
        self.work = os.path.join(self.root, ".claude-work")
        os.makedirs(self.home)
        os.makedirs(self.work)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home, "HOME": self.root,
                                                    "USERPROFILE": self.root})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)   # patch.dict puts them back
        os.environ.pop("TRACKER_BACKUP", None)
        for p in (tracker.default_home(), tracker.path("tracker.log"), tracker.machine_path(),
                  tracker.shared_path("tracker-config.json")):
            self.assert_inside(p)
        for target, kw in (("socket.gethostname", {"return_value": HOST}), ("platform.node", {"return_value": HOST})):
            m = unittest.mock.patch(target, **kw)
            m.start()
            self.addCleanup(m.stop)
        run = unittest.mock.patch.object(tracker.subprocess, "run",
                                         side_effect=AssertionError("subprocess.run in a test that did not stub it"))
        run.start()
        self.addCleanup(run.stop)
        self.mfile = tracker.machine_path()
        self.cfile = tracker.shared_path("tracker-config.json")

    def assert_inside(self, p):
        root = os.path.normcase(os.path.abspath(self.root))
        p = os.path.normcase(os.path.abspath(p))
        self.assertEqual(os.path.commonpath([p, root]), root, p)

    def call(self, *argv):
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            code = tracker.main(list(argv))
        return code, out.getvalue()

    def env(self):
        e = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "TRACKER_BACKUP")}
        e.update(TRACKER_HOME=self.home, HOME=self.root, USERPROFILE=self.root, PYTHONIOENCODING="utf-8")
        return e

    def cli(self, *argv, env=None):
        r = REAL_RUN([sys.executable, os.path.join(ROOT, "tracker.py"), *argv], env=env or self.env(),
                     capture_output=True, text=True, encoding="utf-8", timeout=120)
        return r.returncode, r.stdout

    def machine(self, **extra):
        write_json(self.mfile, dict({"id": MID, "label": "office laptop", "timezone": "UTC"}, **extra))

    def config(self, obj):
        write_json(self.cfile, obj)

    def read(self, file):
        with open(file, encoding="utf-8") as f:
            return json.load(f)

    def files(self, folder=None):
        return sorted(os.listdir(folder or self.home))

    def state(self, skip_log=False, folder=None):
        """Every file in the folder with its bytes: equal before and after means nothing was written or created."""
        folder = folder or self.home
        return {n: read_bytes(os.path.join(folder, n)) for n in self.files(folder)
                if not (skip_log and n == "tracker.log")}

    def log_text(self):
        p = tracker.path("tracker.log")
        return read_bytes(p).decode("utf-8", "replace") if os.path.exists(p) else ""

    def need(self, name):
        got = getattr(tracker, name, None)
        if got is None:
            self.fail(f"tracker.{name} is missing")
        return got

    def baks(self, folder=None):
        return [n for n in self.files(folder) if n.startswith("tracker-config.json.bak-")]

    def last(self, file=None):
        p = (file or self.cfile) + ".last"
        return read_bytes(p) if os.path.exists(p) else None

    def tmps(self, folder=None):
        return [n for n in self.files(folder) if n.endswith(".tmp")]

    def clear(self):
        for n in self.files():
            os.remove(os.path.join(self.home, n))

    def profs(self):
        return [{"dir": self.home, "label": "personal"}, {"dir": self.work, "label": "work"}]

    def sender(self, hubs=None, **machine):
        """The owner's sender before this phase: hubs, profiles and areas in the config, the token in the machine
        file. Returns the config bytes."""
        self.config({"hubs": hubs if hubs is not None else [{"url": A}], "profiles": self.profs(), "areas": AREAS})
        self.machine(**(machine or {"hub_tokens": {A: TA}}))
        return read_bytes(self.cfile)

    def hub_state(self):
        """The owner's hub before this phase: tracker-hub.json, profiles and areas in the config, no hubs."""
        write_text(os.path.join(self.home, "tracker-hub.json"), '{"hub": true, "machines": []}\n')
        self.config({"profiles": self.profs(), "areas": AREAS})
        self.machine()
        return read_bytes(self.cfile)

    def work_shell(self):
        env = {k: v for k, v in os.environ.items() if k not in ("TRACKER_HOME", "TRACKER_BACKUP")}
        env.update(CLAUDE_CONFIG_DIR=self.work, USERPROFILE=self.root, HOME=self.root, PYTHONIOENCODING="utf-8")
        return env

    def enter_work(self):
        p = unittest.mock.patch.dict(os.environ, self.work_shell(), clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.assertEqual(os.path.normcase(tracker.default_home()), os.path.normcase(self.home))
        self.assertEqual(os.path.normcase(tracker.home()), os.path.normcase(self.work))
        self.assert_inside(tracker.default_home())
        self.assert_inside(tracker.home())

    def slow(self):
        real = tracker._write_machine

        def slow_write(info):
            time.sleep(0.3)
            return real(info)
        m = unittest.mock.patch.object(tracker, "_write_machine", slow_write)
        m.start()
        self.addCleanup(m.stop)

    def together(self, *calls):
        out = {}

        def run(n, fn):
            out[n] = fn()
        threads = [threading.Thread(target=run, args=(n, fn)) for n, fn in enumerate(calls)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertFalse(any(t.is_alive() for t in threads))
        return [out.get(n) for n in range(len(calls))]

    def wrap(self, name):
        m = unittest.mock.Mock(wraps=getattr(tracker, name))
        p = unittest.mock.patch.object(tracker, name, m)
        p.start()
        self.addCleanup(p.stop)
        return m

    def hubs_of(self, hubs):
        """hub_list() / push_config() entries as (url, token) pairs; compare with assertTrue (tokens stay out of
        failure messages)."""
        return [(h["url"], h["token"]) for h in hubs]


# ---------------------------------------------------------------- Task 1: the tracer, the writer, readers, move

class Tracer(Home):
    def test_a_sender_hub_add_moves_and_writes_only_the_machine_file(self):
        before = self.sender()
        profiles_before = tracker.profiles()
        code, out = self.cli("hub", "--add", B, "--token", TB)
        self.assertEqual(self.read(self.mfile).get("hubs"), [{"url": A}, {"url": B}])
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [ADD_LINE(B, "0002")])
        m = self.read(self.mfile)
        self.assertEqual(list(m), ["id", "label", "timezone", "hub_tokens", "hubs", "profiles"])
        self.assertEqual(m["profiles"], self.profs())
        self.assertTrue(m["hub_tokens"] == {A: TA, B: TB})
        cfg = self.read(self.cfile)
        self.assertEqual(cfg, {"areas": AREAS})
        self.assertEqual(self.last(), before)
        self.assertEqual(len(self.baks()), 1)
        self.assertEqual(read_bytes(os.path.join(self.home, self.baks()[0])), before)
        self.assertEqual(self.tmps(), [])
        got_cfg, hubs, problem = tracker.push_config()
        self.assertEqual((got_cfg, problem), ({"areas": AREAS}, ""))
        self.assertTrue(self.hubs_of(hubs) == [(A, TA), (B, TB)])
        self.assertEqual(tracker.profiles(), profiles_before)
        state = self.state()
        code, out = self.cli("hub", "--add", B, "--token", TB)
        self.assertEqual((code, out.splitlines()), (0, [f"Already configured: {B}"]))
        self.assertEqual(self.state(), state)
        code, out = self.cli("hub", "--remove", B)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [f"Removed {B} from {self.mfile}.",
                                            f"Removed the token for {B} from {self.mfile}."])
        log = self.log_text()
        for key in ("hubs", "profiles"):
            self.assertEqual(log.count(f'connections: moved "{key}" from {self.cfile} to {self.mfile}'), 1, key)
        self.assertFalse(TA in log or TB in log)
        self.assertNotIn(A, log)
        self.assertNotIn(B, log)


class WriteConfig(Home):
    def test_last_is_a_byte_copy_and_a_first_write_has_none(self):
        self.assertEqual(tracker._write_config(self.cfile, {"areas": AREAS}, False, dated=False), "")
        self.assertIsNone(self.last())
        self.assertEqual(self.baks(), [])
        old = b"\xef\xbb\xbf{\r\n \"areas\": []\r\n}\r\n"
        with open(self.cfile, "wb") as f:
            f.write(old)
        new = {"areas": [{"name": "B\u00fcro", "env": "windows", "folders": ["C:/b"]}]}
        self.assertEqual(tracker._write_config(self.cfile, new, True, dated=False), "")
        self.assertEqual(self.last(), old)
        self.assertEqual(self.baks(), [])
        got = read_bytes(self.cfile)
        self.assertFalse(got.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r\n", got)
        self.assertEqual(got, (json.dumps(new, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        self.assertIn("B\u00fcro".encode("utf-8"), got)
        self.assertEqual(self.tmps(), [])

    def test_dated_writes_make_bak_and_last(self):
        self.config({"areas": []})
        old = read_bytes(self.cfile)
        self.assertEqual(tracker._write_config(self.cfile, {"areas": AREAS}, True), "")
        self.assertEqual(len(self.baks()), 1)
        self.assertEqual(read_bytes(os.path.join(self.home, self.baks()[0])), old)
        self.assertEqual(self.last(), old)
        current = read_bytes(self.cfile)
        self.assertEqual(tracker._write_config(self.cfile, {"areas": []}, True, dated=False), "")
        self.assertEqual(self.last(), current)
        self.assertEqual(len(self.baks()), 1)
        self.assertEqual(self.tmps(), [])

    def test_a_refused_last_stops_the_write(self):
        self.config({"areas": []})
        old = read_bytes(self.cfile)
        real = os.replace

        def refuse(target):
            def fake(src, dst):
                if os.path.normcase(str(dst)) == os.path.normcase(target):
                    raise PermissionError("refused by the test")
                return real(src, dst)
            return fake
        for target in (self.cfile + ".last", self.cfile):
            with unittest.mock.patch.object(tracker.os, "replace", refuse(target)), \
                    unittest.mock.patch.object(tracker.time, "sleep"):
                got = tracker._write_config(self.cfile, {"areas": AREAS}, True)
            self.assertIn("refused by the test", got, target)
            self.assertEqual(read_bytes(self.cfile), old, target)
            self.assertEqual(self.tmps(), [], target)


class Reader(Home):
    def test_the_machine_file_wins_in_both_directions(self):
        connection = self.need("connection")
        self.assertEqual(connection("hubs"), (None, ""))
        self.assertEqual(connection("profiles"), (None, ""))
        self.assertEqual(self.files(), [])
        self.config({"hubs": [{"url": A}]})
        self.assertEqual(connection("hubs"), ([{"url": A}], "config"))
        self.machine(hubs=[], hub_tokens={A: TA})
        self.assertEqual(connection("hubs"), ([], "machine"))
        self.assertEqual(tracker.hubs_config(), ([], []))
        self.assertEqual(tracker.hub_list(), [])
        self.assertEqual(tracker.push_config()[1], [])
        with_a = {"hubs": [{"url": A}]}
        self.assertEqual(tracker.hubs_config(with_a), ([], []))
        self.assertEqual(tracker.hub_list(with_a), [])
        self.config({"hubs": []})
        self.machine(hubs=[{"url": A}], hub_tokens={A: TA})
        self.assertEqual(connection("hubs"), ([{"url": A}], "machine"))
        self.assertTrue(self.hubs_of(tracker.hub_list()) == [(A, TA)])
        self.assertTrue(self.hubs_of(tracker.push_config()[1]) == [(A, TA)])
        self.config({"profiles": self.profs()})
        self.machine(profiles=[])
        self.assertEqual(tracker.profiles(), ([{"dir": tracker.home(), "label": "", "home": True}], []))
        write_text(self.mfile, "{bad")
        self.config({"hubs": [{"url": A}]})
        before = read_bytes(self.mfile)
        self.assertEqual(connection("hubs"), ([{"url": A}], "config"))
        self.assertEqual(tracker.hubs_config(), ([A], []))
        self.assertEqual(read_bytes(self.mfile), before)

    def test_hub_list_reads_the_machine_file_once(self):
        self.machine(hub_tokens={A: TA})
        m = self.wrap("read_machine")
        self.assertTrue(self.hubs_of(tracker.hub_list({"hubs": [{"url": A}]})) == [(A, TA)])
        self.assertEqual(m.call_count, 1)
        m.reset_mock()
        self.assertEqual(tracker.hub_list({"areas": []}), [])
        self.assertEqual(m.call_count, 1)
        self.machine(hubs=[{"url": A}], hub_tokens={A: TA})
        m.reset_mock()
        self.assertTrue(self.hubs_of(tracker.hub_list({"areas": []})) == [(A, TA)])
        self.assertEqual(m.call_count, 1)

    def test_connection_never_raises_or_writes(self):
        connection = self.need("connection")
        write_text(self.mfile, "[" * 100000)
        self.config({"hubs": [{"url": A}], "profiles": self.profs()})
        before = self.state()
        self.assertEqual(connection("hubs"), ([{"url": A}], "config"))
        self.assertEqual(connection("profiles"), (self.profs(), "config"))
        tracker.profiles()
        tracker.hubs_config()
        tracker.hub_list()
        tracker.push_config()
        self.assertEqual(self.state(), before)
        for text in ("{bad", "[" * 100000):
            write_text(self.cfile, text)
            before = self.state()
            self.assertEqual(connection("hubs"), (None, ""))
            self.assertEqual(connection("profiles"), (None, ""))
            self.assertEqual(self.state(), before)


class Move(Home):
    def test_the_sender_state_moves_once(self):
        migrate = self.need("migrate_connections")
        before = self.sender()
        lists, pushes, profs = tracker.hub_list(), tracker.push_config()[1:], tracker.profiles()
        self.assertEqual(migrate(), (["hubs", "profiles"], ""))
        m = self.read(self.mfile)
        self.assertEqual(list(m), ["id", "label", "timezone", "hub_tokens", "hubs", "profiles"])
        self.assertEqual([m["id"], m["label"], m["timezone"]], [MID, "office laptop", "UTC"])
        self.assertTrue(m["hub_tokens"] == {A: TA})
        self.assertEqual(m["hubs"], [{"url": A}])
        self.assertEqual(m["profiles"], self.profs())
        cfg = self.read(self.cfile)
        self.assertEqual(cfg, {"areas": AREAS})
        self.assertEqual(self.last(), before)
        self.assertEqual(len(self.baks()), 1)
        self.assertEqual(read_bytes(os.path.join(self.home, self.baks()[0])), before)
        self.assertTrue(tracker.hub_list() == lists)
        self.assertTrue(tracker.push_config()[1:] == pushes)
        self.assertEqual(tracker.profiles(), profs)
        log = self.log_text()
        for key in ("hubs", "profiles"):
            self.assertEqual(log.count(f'connections: moved "{key}" from {self.cfile} to {self.mfile}'), 1, key)
        state = self.state()
        self.assertEqual(migrate(), ([], ""))
        self.assertEqual(self.state(), state)

    def test_nothing_to_move_does_nothing(self):
        migrate = self.need("migrate_connections")
        calls = [self.wrap(n) for n in ("ensure_machine", "_write_machine", "_write_config")]
        self.assertEqual(migrate(), ([], ""))
        self.assertEqual(self.files(), [])
        self.config({"areas": AREAS})
        write_text(self.mfile, "{bad")
        before = self.state()
        self.assertEqual(migrate(), ([], ""))
        self.assertEqual(self.state(), before)
        self.clear()
        self.machine(hubs=[{"url": A}], profiles=[])
        self.config({"hubs": [{"url": B}], "profiles": self.profs(), "areas": AREAS})
        before = self.state()
        self.assertEqual(migrate(), ([], ""))
        self.assertEqual(self.state(), before)
        self.assertEqual([c.call_count for c in calls], [0, 0, 0])
        self.assertFalse(os.path.exists(tracker.path("tracker.log")))


class Writers(Home):
    def test_add_and_remove_write_the_machine_file_once(self):
        self.config({"areas": AREAS})
        self.machine()
        cbytes = read_bytes(self.cfile)
        wm, wc = self.wrap("_write_machine"), self.wrap("_write_config")
        self.assertEqual(tracker.hub_store(A, TA), ("added", ""))
        self.assertEqual((wm.call_count, wc.call_count), (1, 0))
        m = self.read(self.mfile)
        self.assertEqual(m["hubs"], [{"url": A}])
        self.assertTrue(m["hub_tokens"] == {A: TA})
        self.assertEqual(tracker.hub_store(A, TJ, pending=C1), ("added", ""))
        self.assertEqual((wm.call_count, wc.call_count), (2, 0))
        self.assertEqual(self.read(self.mfile)["hub_pending"], {A: {"created": C1, "expired": False}})
        self.assertEqual(tracker.hub_unstore(A), (True, ""))
        self.assertEqual((wm.call_count, wc.call_count), (3, 0))
        m = self.read(self.mfile)
        self.assertEqual(m["hubs"], [])
        self.assertEqual(m["hub_tokens"], {})
        self.assertNotIn("hub_pending", m)
        self.assertEqual(read_bytes(self.cfile), cbytes)
        self.assertIsNone(self.last())
        self.assertEqual(self.baks(), [])
        text = read_bytes(self.cfile).decode("utf-8")
        self.assertFalse(TA in text or TJ in text)

    def test_a_first_add_on_a_fresh_install_creates_an_empty_config(self):
        self.assertEqual(tracker.push_config(), (None, None, tracker.CONFIG_MISSING))
        code, out = self.call("hub", "--add", A, "--token", TA)
        self.assertEqual(code, 0)
        self.assertEqual(read_bytes(self.cfile), b"{}\n")
        self.assertIsNone(self.last())
        self.assertEqual(self.baks(), [])
        cfg, hubs, problem = tracker.push_config()
        self.assertEqual((cfg, problem), ({}, ""))
        self.assertTrue(self.hubs_of(hubs) == [(A, TA)])
        os.remove(self.cfile)
        self.assertEqual(tracker.hub_store(A, TA), ("already", ""))
        self.assertFalse(os.path.exists(self.cfile))
        mbytes = read_bytes(self.mfile)
        with unittest.mock.patch.object(tracker, "_write_config", return_value="disk full"):
            self.assertEqual(tracker.hub_store(B, TB), (None, f"Cannot write {self.cfile}: disk full"))
        self.assertEqual(read_bytes(self.mfile), mbytes)

    def test_argument_checks_come_before_the_move(self):
        self.sender()
        before = self.state()
        self.assertEqual(tracker.hub_store("ftp://x", TA)[0], None)
        self.assertEqual(tracker.hub_store(A, "bad token")[0], None)
        self.assertEqual(tracker.hub_store(A, TA, pending=-1)[0], None)
        self.assertEqual(tracker.hub_unstore("ftp://x")[0], False)
        self.assertTrue(tracker.expire_pending("ftp://x"))
        self.assertEqual(self.state(), before)
        self.assertEqual(self.call("hub", "--add", "ftp://x", "--token", TA)[0], 2)
        self.assertEqual(self.call("hub", "--remove", "ftp://x")[0], 2)
        self.assertEqual(self.call("hub", "--add", A)[0], 2)
        self.assertEqual(self.state(), before)

    def test_expire_moves_after_its_early_returns(self):
        self.sender(hubs=[{"url": A}, {"url": B}], hub_tokens={A: TA, B: TJ},
                    hub_pending={B: {"created": C1, "expired": False}})
        before = self.state()
        self.assertEqual(tracker.expire_pending(B, created=C2), "")
        self.assertEqual(self.state(), before)
        self.assertEqual(tracker.expire_pending(A), "")
        self.assertEqual(self.state(), before)
        self.assertEqual(tracker.expire_pending(B, created=C1, only_unlisted=True), "")
        m = self.read(self.mfile)
        self.assertEqual(m.get("hubs"), [{"url": A}, {"url": B}])
        self.assertEqual(m.get("profiles"), self.profs())
        self.assertTrue(m["hub_tokens"] == {A: TA, B: TJ})
        self.assertEqual(m["hub_pending"], {B: {"created": C1, "expired": False}})
        self.assertEqual(self.read(self.cfile), {"areas": AREAS})
        moved = read_bytes(self.cfile)
        self.assertEqual(tracker.expire_pending(B, created=C1), "")
        m = self.read(self.mfile)
        self.assertEqual(m["hubs"], [{"url": A}])
        self.assertTrue(m["hub_tokens"] == {A: TA})
        self.assertEqual(m["hub_pending"], {B: {"created": C1, "expired": True}})
        self.assertEqual(read_bytes(self.cfile), moved)


class HubList(Home):
    def test_list_names_the_file_the_hubs_came_from(self):
        z = "http://z:9"
        orphan = "token without a hub in {}: http://z:9 (remove it with: python tracker.py hub --remove http://z:9)"
        bad = f"{self.cfile} is not valid JSON (python tracker.py selftest says why): no hubs are read from it."
        self.machine(hubs=[{"url": A}], hub_tokens={A: TA, z: TB})
        write_text(self.cfile, "{bad")
        before = self.state()
        code, out = self.call("hub")
        lines = out.splitlines()
        self.assertEqual(code, 0)
        self.assertIn(orphan.format("tracker-machine.json"), lines)
        self.assertFalse(any("not valid JSON" in line for line in lines))
        self.assertEqual(self.state(), before)
        self.machine(hub_tokens={A: TA, z: TB})
        self.config({"hubs": [{"url": A}]})
        before = self.state()
        lines = self.call("hub")[1].splitlines()
        self.assertIn(orphan.format("tracker-config.json"), lines)
        self.assertEqual(self.state(), before)
        self.machine()
        write_text(self.cfile, "{bad")
        before = self.state()
        lines = self.call("hub")[1].splitlines()
        self.assertIn(bad, lines)
        self.assertEqual(self.state(), before)


# ---------------------------------------------------------------- Task 2: the Connections model and the move's edges

MARK = "ZQ<b>9"   # put into refused values: no answer may echo it


class ConnectionState(Home):
    def test_the_block_holds_only_the_two_keys_and_where_they_come_from(self):
        state = self.need("connection_state")
        self.assertEqual(state(), {"hubs": None, "profiles": None, "from": {"hubs": "", "profiles": ""},
                                   "problem": ""})
        self.assertEqual(self.files(), [])
        self.sender()
        self.assertEqual(state(), {"hubs": [{"url": A}], "profiles": self.profs(),
                                   "from": {"hubs": "config", "profiles": "config"}, "problem": ""})
        self.assertEqual(tracker.migrate_connections(), (["hubs", "profiles"], ""))
        self.assertEqual(state(), {"hubs": [{"url": A}], "profiles": self.profs(),
                                   "from": {"hubs": "machine", "profiles": "machine"}, "problem": ""})
        self.machine(hub_tokens={A: TA}, hub_pending={A: {"created": C1, "expired": False}}, setup_choice="join",
                     new_install=True, hubs=[{"url": A}], profiles=self.profs())
        got = state()
        self.assertEqual(list(got), ["hubs", "profiles", "from", "problem"])
        text = json.dumps(got, ensure_ascii=False)
        self.assertFalse(TA in text)
        for leak in (MID, "office laptop", "UTC", "created", "setup_choice", "new_install"):
            self.assertNotIn(leak, text)
        write_text(self.mfile, "{bad")
        self.config({"hubs": [{"url": A}]})
        got = state()
        self.assertEqual(got["problem"], tracker.read_machine()[1])
        self.assertTrue(got["problem"])
        self.assertEqual((got["hubs"], got["from"]["hubs"]), ([{"url": A}], "config"))


class ConnectionProblem(Home):
    def test_accepted_values(self):
        problem = self.need("connection_problem")
        for v in ([], [{"url": A}], [{"url": A, "note": "keep"}, {"url": B}], [{"url": "HTTPS://Office-Laptop:47999/"}]):
            self.assertEqual(problem("hubs", v), "", v)
        umlaut = [{"dir": self.home, "label": "personal"}, {"dir": self.work, "label": "w\u00f6rk"}]
        for v in ([], self.profs(), umlaut):
            self.assertEqual(problem("profiles", v), "", v)

    def test_refused_values_name_the_rule_not_the_value(self):
        problem = self.need("connection_problem")
        hubs = [None, 5, MARK, {"url": A}, [A], [MARK], [{"url": "ftp://" + MARK}], [{"url": 5}], [{"note": MARK}],
                [{"url": A}, {"url": "HTTP://Office-Laptop:47999/"}], [{"url": A, "note": float("nan")}]]
        profiles = [None, MARK, [{"dir": MARK, "label": "a"}], [{"dir": self.home, "label": ""}],
                    [{"dir": self.home, "label": "x" * 25}],
                    [{"dir": self.home, "label": "a"}, {"dir": self.work, "label": "A"}],
                    [{"dir": self.home, "label": "a"}, {"dir": self.home, "label": "b"}], [MARK]]
        got = []
        for v in hubs:
            got.append(problem("hubs", v))
            self.assertEqual(got[-1], HUBS_RULE, repr(v))
        for v in profiles:
            got.append(problem("profiles", v))
            self.assertEqual(got[-1], PROFILES_RULE, repr(v))
        for key in ("areas", "hub_tokens", "", 5, None, MARK):
            got.append(problem(key, []))
            self.assertEqual(got[-1], ONLY_TWO, repr(key))
        self.assertFalse(any(MARK.lower() in g.lower() for g in got))


class SetConnection(Home):
    def test_a_hubs_save_writes_only_the_machine_file(self):
        save = self.need("set_connection")
        self.config({"areas": AREAS})
        self.machine(hub_tokens={A: TA})
        cbytes = read_bytes(self.cfile)
        wm, wc = self.wrap("_write_machine"), self.wrap("_write_config")
        self.assertEqual(save("hubs", [{"url": A}]), (True, "hubs saved."))
        self.assertEqual((wm.call_count, wc.call_count), (1, 0))
        self.assertEqual(read_bytes(self.cfile), cbytes)
        self.assertIsNone(self.last())
        self.assertEqual(list(self.read(self.mfile)), ["id", "label", "timezone", "hub_tokens", "hubs"])
        self.assertTrue(self.hubs_of(tracker.push_config()[1]) == [(A, TA)])
        before = self.state()
        self.assertEqual(save("hubs", [{"url": A}]), (True, "hubs already has that value; nothing changed."))
        self.assertEqual(self.state(), before)
        self.assertEqual(save("hubs", [{"url": A, "note": "keep"}]), (True, "hubs saved."))
        before = self.state()
        self.assertEqual(save("hubs", [{"note": "keep", "url": A}]),
                         (True, "hubs already has that value; nothing changed."))
        self.assertEqual(self.state(), before)
        self.assertEqual(save("profiles", self.profs()), (True, "profiles saved."))
        self.assertEqual([p["label"] for p in tracker.profiles()[0]], ["personal", "work"])
        self.assertEqual(read_bytes(self.cfile), cbytes)

    def test_removing_a_hub_keeps_its_token(self):
        save = self.need("set_connection")
        self.config({"areas": AREAS})
        self.machine(hubs=[{"url": A}, {"url": B}], hub_tokens={A: TA, B: TB},
                     hub_pending={B: {"created": C1, "expired": False}})
        m = self.read(self.mfile)
        tokens, pending = json.dumps(m["hub_tokens"]), json.dumps(m["hub_pending"])
        self.assertEqual(save("hubs", [{"url": A}]), (True, "hubs saved."))
        m = self.read(self.mfile)
        self.assertTrue(json.dumps(m["hub_tokens"]) == tokens)
        self.assertEqual(json.dumps(m["hub_pending"]), pending)
        self.assertEqual([h["url"] for h in tracker.hub_list()], [A])
        lines = self.call("hub")[1].splitlines()
        self.assertIn(f"token without a hub in tracker-machine.json: {B} (remove it with: python tracker.py hub "
                      f"--remove {B})", lines)

    def test_bad_key_or_value_writes_nothing(self):
        save = self.need("set_connection")

        def refusals():
            for key in ("areas", "hub_tokens", "", 5, None):
                self.assertEqual(save(key, []), (False, ONLY_TWO + "; nothing saved."), repr(key))
            for key, value, rule in (("hubs", MARK, HUBS_RULE), ("hubs", [{"url": "ftp://" + MARK}], HUBS_RULE),
                                     ("profiles", [{"dir": MARK, "label": "a"}], PROFILES_RULE)):
                ok, text = save(key, value)
                self.assertEqual((ok, text), (False, rule + "; nothing saved."))
                self.assertNotIn(MARK.lower(), text.lower())
        refusals()
        self.assertEqual(self.files(), [])
        self.sender()
        before = self.state()
        refusals()
        self.assertEqual(self.state(), before)

    def test_the_move_runs_first_and_a_failed_move_stops_the_save(self):
        save = self.need("set_connection")
        before = self.sender()
        self.assertEqual(save("hubs", [{"url": A}, {"url": B}]), (True, "hubs saved."))
        m = self.read(self.mfile)
        self.assertEqual((m["hubs"], m["profiles"]), ([{"url": A}, {"url": B}], self.profs()))
        self.assertEqual(self.read(self.cfile), {"areas": AREAS})
        self.assertEqual(self.last(), before)
        self.clear()
        self.sender()
        state = self.state()
        with unittest.mock.patch.object(tracker, "_migrate_core", return_value=([], "Cannot write X: disk full")):
            self.assertEqual(save("hubs", [{"url": A}]), (False, "Cannot write X: disk full"))
        self.assertEqual(self.state(), state)
        self.clear()
        self.config({"areas": AREAS})
        write_text(self.mfile, "{bad")
        mbytes = read_bytes(self.mfile)
        ok, text = save("hubs", [])
        self.assertFalse(ok)
        self.assertTrue(text.startswith(f"Cannot read {self.mfile} ("), text)
        self.assertTrue(text.endswith("which gives this machine a new id."), text)
        self.assertEqual(read_bytes(self.mfile), mbytes)

    def test_a_hubs_save_on_a_fresh_install_creates_an_empty_config(self):
        save = self.need("set_connection")
        self.assertEqual(save("hubs", []), (True, "hubs saved."))
        self.assertEqual(self.read(self.mfile)["hubs"], [])
        self.assertFalse(os.path.exists(self.cfile))
        self.assertEqual(save("hubs", [{"url": A}]), (True, "hubs saved."))
        self.assertEqual(read_bytes(self.cfile), b"{}\n")
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": A}])
        self.clear()
        with unittest.mock.patch.object(tracker, "_write_config", return_value="disk full"):
            self.assertEqual(save("hubs", [{"url": A}]), (False, f"Cannot write {self.cfile}: disk full"))
        self.assertNotIn("hubs", self.read(self.mfile))
        self.assertFalse(os.path.exists(self.cfile))

    def test_two_saves_at_once_both_stick(self):
        save = self.need("set_connection")
        self.config({"areas": AREAS})
        self.machine()
        self.slow()
        r = self.together(lambda: save("hubs", [{"url": A}]), lambda: save("profiles", self.profs()))
        self.assertEqual(r, [(True, "hubs saved."), (True, "profiles saved.")])
        m = self.read(self.mfile)
        self.assertEqual((m["hubs"], m["profiles"]), ([{"url": A}], self.profs()))
        r = self.together(lambda: tracker.hub_store(B, TB), lambda: save("profiles", []))
        self.assertEqual(r, [("added", ""), (True, "profiles saved.")])
        m = self.read(self.mfile)
        self.assertEqual((m["hubs"], m["profiles"]), ([{"url": A}, {"url": B}], []))
        self.assertTrue(m["hub_tokens"] == {B: TB})


class MoveEdges(Home):
    def test_a_failed_config_write_leaves_both_files_holding_the_keys(self):
        before = self.sender()
        lists, pushes, profs = tracker.hub_list(), tracker.push_config()[1:], tracker.profiles()
        with unittest.mock.patch.object(tracker, "_write_config", return_value="disk full"):
            self.assertEqual(tracker.migrate_connections(),
                             (["hubs", "profiles"], f"Cannot write {self.cfile}: disk full"))
        m = self.read(self.mfile)
        self.assertEqual((m["hubs"], m["profiles"]), ([{"url": A}], self.profs()))
        self.assertEqual(read_bytes(self.cfile), before)
        self.assertIsNone(self.last())
        self.assertTrue(tracker.hub_list() == lists)
        self.assertTrue(tracker.push_config()[1:] == pushes)
        self.assertEqual(tracker.profiles(), profs)
        self.assertIn(f"connections: not moved: Cannot write {self.cfile}: disk full", self.log_text())
        self.assertEqual(tracker.migrate_connections(), ([], ""))
        self.assertEqual(read_bytes(self.cfile), before)

    def test_a_failed_machine_write_changes_nothing(self):
        self.sender()
        before = self.state()
        with unittest.mock.patch.object(tracker, "_write_machine", return_value="disk full"):
            self.assertEqual(tracker.migrate_connections(), ([], f"Cannot write {self.mfile}: disk full"))
        self.assertEqual(self.state(skip_log=True), before)
        self.assertTrue(self.hubs_of(tracker.hub_list()) == [(A, TA)])

    def test_a_config_that_does_not_parse_is_never_written(self):
        for text in ("{bad", "[1]", "[" * 100000):
            for with_machine in (False, True):
                self.clear()
                write_text(self.cfile, text)
                if with_machine:
                    self.machine()
                before = self.state()
                self.assertEqual(tracker.migrate_connections(), ([], not_valid(self.cfile)), text[:5])
                self.assertEqual(self.state(skip_log=True), before, text[:5])
                self.assertEqual(os.path.exists(self.mfile), with_machine)

    def test_the_machine_file_wins_and_the_copy_is_never_removed(self):
        self.machine(hubs=[], profiles=self.profs())
        self.config({"hubs": [{"url": A}], "profiles": [{"dir": self.work, "label": "work"}], "areas": AREAS})
        cbytes = read_bytes(self.cfile)
        self.assertEqual(tracker.migrate_connections(), ([], ""))
        self.assertEqual(read_bytes(self.cfile), cbytes)
        self.assertIsNone(self.last())
        self.assertEqual(tracker.hub_list(), [])
        self.assertEqual([p["label"] for p in tracker.profiles()[0]], ["personal", "work"])
        before = self.state()
        self.assertEqual(tracker.migrate_connections(), ([], ""))
        self.assertEqual(self.state(), before)
        self.machine(hubs=[{"url": A}], hub_tokens={A: TA})
        self.config({"hubs": []})
        self.assertTrue(self.hubs_of(tracker.hub_list()) == [(A, TA)])

    def test_two_moves_at_once_move_once(self):
        self.sender()
        self.slow()
        r = self.together(tracker.migrate_connections, tracker.migrate_connections)
        self.assertCountEqual(r, [([], ""), (["hubs", "profiles"], "")])
        self.assertEqual(len(self.baks()), 1)
        log = self.log_text()
        for key in ("hubs", "profiles"):
            self.assertEqual(log.count(f'connections: moved "{key}"'), 1, key)

    def test_the_hub_state_moves_profiles_only(self):
        self.hub_state()
        hub_file = os.path.join(self.home, "tracker-hub.json")
        hub_bytes = read_bytes(hub_file)
        self.assertEqual(tracker.migrate_connections(), (["profiles"], ""))
        m = self.read(self.mfile)
        self.assertEqual(m["profiles"], self.profs())
        self.assertNotIn("hubs", m)
        self.assertEqual(self.read(self.cfile), {"areas": AREAS})
        self.assertEqual(read_bytes(hub_file), hub_bytes)

    def test_values_move_unchanged(self):
        hubs = [{"url": "HTTP://Office-Laptop:47999/", "note": "B\u00fcro"}, "junk", 5]
        profs = [{"dir": os.path.join(self.root, "w\u00f6rk"), "label": "w\u00f6rk"}]
        self.config({"hubs": hubs, "profiles": profs})
        self.machine()
        self.assertEqual(tracker.migrate_connections(), (["hubs", "profiles"], ""))
        m = self.read(self.mfile)
        self.assertEqual((m["hubs"], m["profiles"]), (hubs, profs))
        self.assertIn("w\u00f6rk".encode("utf-8"), read_bytes(self.mfile))
        self.assertEqual(self.read(self.cfile), {})
        self.clear()
        self.config({"hubs": None, "profiles": []})
        self.machine()
        self.assertEqual(tracker.migrate_connections(), (["hubs", "profiles"], ""))
        m = self.read(self.mfile)
        self.assertEqual((m["hubs"], m["profiles"]), (None, []))
        if os.name != "nt":
            self.assertEqual(os.stat(self.mfile).st_mode & 0o777, 0o600)

    def test_an_unusable_machine_file_stops_a_move_with_something_to_move(self):
        for bad in ("{bad", json.dumps({"label": "office laptop"})):
            self.clear()
            self.config({"hubs": [{"url": A}], "profiles": self.profs(), "areas": AREAS})
            write_text(self.mfile, bad)
            before = self.state()
            moved, problem = tracker.migrate_connections()
            self.assertEqual(moved, [])
            self.assertTrue(problem.startswith(f"Cannot read {self.mfile} ("), problem)
            self.assertTrue(problem.endswith("which gives this machine a new id."), problem)
            self.assertEqual(self.state(skip_log=True), before)
            self.assertIn(f"connections: not moved: {problem}", self.log_text())
            self.assertEqual([h["url"] for h in tracker.hub_list()], [A])

    def test_hubs_from_a_non_default_home_move_to_the_default_machine_file(self):
        self.enter_work()
        work_cfg = os.path.join(self.work, "tracker-config.json")
        write_json(work_cfg, {"hubs": [{"url": A}], "areas": AREAS})
        self.machine(hub_tokens={A: TA})
        self.assertEqual(os.path.normcase(tracker.machine_path()), os.path.normcase(self.mfile))
        self.assertTrue(self.hubs_of(tracker.hub_list()) == [(A, TA)])
        self.assertEqual(tracker.migrate_connections(), (["hubs"], ""))
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": A}])
        self.assertNotIn("profiles", self.read(self.mfile))
        self.assertEqual(self.read(work_cfg), {"areas": AREAS})
        self.assertIsNotNone(self.last(work_cfg))
        self.assertTrue(self.hubs_of(tracker.hub_list()) == [(A, TA)])
        with unittest.mock.patch.dict(os.environ):
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
            self.assertEqual(os.path.normcase(tracker.home()), os.path.normcase(self.home))
            self.assertTrue(self.hubs_of(tracker.hub_list()) == [(A, TA)])


# ---------------------------------------------------------------- Task 3: profiles, install, selftest, single file

REPO = "C:/tools/claude-tracker"   # a made-up clone path for install (as tests/test_install_profiles.py)
FROM_CONFIG = "INFO  {}: read from tracker-config.json (moved to tracker-machine.json at the next page server start or install)"
FROM_MACHINE = "INFO  {}: read from tracker-machine.json"
IGNORED = "INFO  {0} in tracker-config.json is ignored: tracker-machine.json holds {0} (Reset to default removes the copy)"


def snapshot(root):
    """{relative path: bytes, or None for a folder} of everything under root."""
    got = {}
    for d, dirs, files in os.walk(root):
        for n in dirs:
            got[os.path.relpath(os.path.join(d, n), root)] = None
        for n in files:
            got[os.path.relpath(os.path.join(d, n), root)] = read_bytes(os.path.join(d, n))
    return got


def connection_lines(lines):
    return [line for line in lines if line.startswith(("INFO  hubs", "INFO  profiles"))]


class Profiles(Home):
    def hook(self, cwd, env):
        payload = json.dumps({"hook_event_name": "SessionStart", "session_id": "s-" + os.path.basename(cwd),
                              "cwd": cwd})
        r = REAL_RUN([sys.executable, "-I", "-S", os.path.join(ROOT, "tracker.py"), "hook"], input=payload,
                     env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(r.returncode, 0)

    def test_a_machine_profiles_value_wins_over_the_config(self):
        self.config({"profiles": self.profs()})
        self.machine(profiles=[])
        self.assertEqual(tracker.profiles(), ([{"dir": tracker.home(), "label": "", "home": True}], []))
        self.assertEqual(tracker.configured_profiles(), [])
        self.assertEqual(tracker.shared_home(), tracker.home())
        self.config({"profiles": []})
        self.machine(profiles=self.profs())
        self.assertEqual([p["label"] for p in tracker.configured_profiles()], ["personal", "work"])
        self.assertEqual([f["label"] for f in tracker._setup_folders()[0]], ["personal", "work"])

    def test_readers_and_hooks_never_create_the_machine_file(self):
        self.config({"hubs": [{"url": A}], "profiles": self.profs(), "areas": AREAS})
        before = read_bytes(self.cfile)
        tracker.profiles()
        tracker.configured_profiles()
        tracker.shared_home()
        tracker.hubs_config()
        tracker.hub_list()
        tracker.push_config()
        tracker.first_run_due(False)
        self.need("connection")("hubs")
        self.need("connection_state")()
        with unittest.mock.patch.object(tracker, "_repo", return_value=REPO), \
                unittest.mock.patch("sys.stdout", io.StringIO()):
            tracker.cmd_selftest()
        self.call("hub")
        self.hook(os.path.join(self.root, "proj"), self.env())
        self.assertFalse(os.path.exists(self.mfile))
        self.assertEqual(read_bytes(self.cfile), before)
        self.assertIsNone(self.last())
        self.assertEqual(self.baks(), [])

    def test_a_work_profile_run_reads_the_same_before_and_after_the_move(self):
        self.config({"profiles": self.profs(), "ignore": ["skipme"], "areas": AREAS})
        self.machine()
        self.enter_work()
        events = os.path.join(self.work, "session-events.jsonl")

        def run_hooks():
            for name in ("skipme", "proj"):
                self.hook(os.path.join(self.root, name), self.work_shell())
            with open(events, encoding="utf-8") as f:
                return [json.loads(line)["cwd"] for line in f if line.strip()]
        profs, shared = tracker.profiles(), tracker.shared_home()
        self.assertEqual(os.path.normcase(shared), os.path.normcase(self.home))
        self.assertEqual(run_hooks(), [os.path.join(self.root, "proj")])
        self.assertEqual(tracker.migrate_connections(), (["profiles"], ""))
        self.assertEqual(tracker.profiles(), profs)
        self.assertEqual(tracker.shared_home(), shared)
        self.assertEqual(run_hooks(), [os.path.join(self.root, "proj")] * 2)
        for n in ("tracker-machine.json", "tracker-config.json"):
            self.assertFalse(os.path.exists(os.path.join(self.work, n)), n)


@unittest.skipUnless(os.name == "nt", "install sets up Windows; on Linux it refuses")
class Install(Home):
    """Copied from tests/test_install_profiles.py ProfileFolders with these changes: this file's Home (personal =
    TRACKER_HOME = <root>/.claude, which is also claude_dir() here; work = <root>/.claude-work) and main() as there."""

    def main(self, *a):
        for d in (tracker.default_home(), tracker.claude_dir(), self.home, self.work):
            self.assert_inside(d)
        out = io.StringIO()
        with unittest.mock.patch.object(tracker, "_repo", return_value=REPO), \
                unittest.mock.patch("sys.stdout", out):
            code = tracker.main(list(a))
        return code, out.getvalue()

    def installed(self, folder):
        return (os.path.isfile(os.path.join(folder, "settings.json"))
                and os.path.isdir(os.path.join(folder, "commands")))

    def test_install_moves_the_profiles_and_says_so(self):
        self.config({"profiles": self.profs(), "areas": AREAS})
        before = read_bytes(self.cfile)
        code, out = self.main("install")
        self.assertEqual(code, 0, out)
        self.assertEqual([line for line in out.splitlines() if "Moved" in line],
                         [f"Moved profiles from tracker-config.json to {self.mfile}."])
        self.assertTrue(self.installed(self.home))
        self.assertTrue(self.installed(self.work))
        self.assertEqual(self.read(self.cfile), {"areas": AREAS})
        self.assertEqual(self.last(), before)
        snap = snapshot(self.root)
        code, out = self.main("install")
        self.assertEqual(code, 0, out)
        self.assertFalse(any("Moved" in line for line in out.splitlines()), out)
        self.assertEqual(snapshot(self.root), snap)

    def test_install_from_the_sender_state_moves_both(self):
        self.sender()
        code, out = self.main("install")
        self.assertIn(f"Moved hubs, profiles from tracker-config.json to {self.mfile}.", out.splitlines())
        self.assertTrue(self.hubs_of(tracker.hub_list()) == [(A, TA)])

    def test_a_move_problem_is_printed_and_the_exit_code_is_kept(self):
        write_text(self.cfile, "{bad")
        before = read_bytes(self.cfile)
        code, out = self.main("install")
        self.assertEqual(code, 0, out)
        self.assertIn(f"Not moved to {self.mfile}: {not_valid(self.cfile)}", out.splitlines())
        self.assertEqual(read_bytes(self.cfile), before)

    def test_profile_refusal_and_problem_prefix_name_the_machine_file(self):
        self.config({"areas": AREAS})
        code, out = self.main("install", "--profile", "work")
        self.assertEqual(code, 2)
        self.assertEqual(out.splitlines(), [
            f'install --profile needs "profiles" in {self.mfile} (Settings > Profiles), or in '
            f'{os.path.join(self.home, "tracker-config.json")} before the first install (README, Profiles)'])
        self.assertFalse(os.path.exists(self.mfile))
        self.machine(profiles=[{"dir": self.home, "label": "personal"}, {"dir": "relative", "label": "work"}])
        code, out = self.main("install")
        self.assertEqual(code, 1, out)
        self.assertTrue(any(line.startswith("tracker-machine.json: profile 2: ") for line in out.splitlines()), out)


class Selftest(Home):
    def selftest(self):
        out = io.StringIO()
        with unittest.mock.patch.object(tracker, "_repo", return_value=REPO), unittest.mock.patch("sys.stdout", out):
            tracker.cmd_selftest()
        return out.getvalue().splitlines()

    def test_where_each_key_is_read_from(self):
        before = self.sender()
        lines = self.selftest()
        for key in ("hubs", "profiles"):
            self.assertIn(FROM_CONFIG.format(key), lines)
        machine_at = next(n for n, line in enumerate(lines) if line.startswith('OK    machine "office laptop"'))
        settings_at = next(n for n, line in enumerate(lines) if "settings:" in line)
        self.assertEqual(lines[machine_at + 1:settings_at], [FROM_CONFIG.format("hubs"), FROM_CONFIG.format("profiles")])
        self.assertEqual(read_bytes(self.cfile), before)
        self.assertIsNone(self.last())
        self.assertEqual(tracker.migrate_connections(), (["hubs", "profiles"], ""))
        self.assertEqual(connection_lines(self.selftest()),
                         [FROM_MACHINE.format("hubs"), FROM_MACHINE.format("profiles")])
        self.machine(hubs=[], hub_tokens={A: TA})
        self.config({"hubs": [{"url": A}], "areas": AREAS})
        self.assertEqual(connection_lines(self.selftest()), [IGNORED.format("hubs")])
        self.machine(hubs=[], profiles=None)
        self.config({"areas": AREAS})
        self.assertEqual(connection_lines(self.selftest()), [])
        self.machine()
        self.config({"hubs": [], "profiles": None})
        self.assertEqual(connection_lines(self.selftest()), [])
        self.clear()
        self.config({"hubs": [{"url": A}]})
        before = read_bytes(self.cfile)
        self.assertEqual(connection_lines(self.selftest()), [FROM_CONFIG.format("hubs")])
        self.assertFalse(os.path.exists(self.mfile))
        self.assertEqual(read_bytes(self.cfile), before)

    def test_the_profile_problem_prefix_names_the_file(self):
        bad = [{"dir": self.home, "label": "personal"}, {"dir": "relative", "label": "work"}]
        self.machine(profiles=bad)
        self.config({"areas": AREAS})
        self.assertTrue(any(line.startswith("FAIL  tracker-machine.json: profile 2: ") for line in self.selftest()))
        self.machine()
        self.config({"profiles": bad})
        self.assertTrue(any(line.startswith("FAIL  tracker-config.json: profile 2: ") for line in self.selftest()))


class SingleFileCopy(Home):
    def test_a_copy_of_tracker_py_alone_reads_its_config(self):
        solo, data = os.path.join(self.root, "solo"), os.path.join(self.root, "data")
        os.makedirs(solo)
        os.makedirs(data)
        copy = os.path.join(solo, "tracker.py")
        shutil.copyfile(os.path.join(ROOT, "tracker.py"), copy)
        cfile = os.path.join(data, "tracker-config.json")
        write_json(cfile, {"hubs": [{"url": A}], "profiles": [{"dir": data, "label": "personal"},
                                                              {"dir": self.work, "label": "work"}], "areas": AREAS})
        before = read_bytes(cfile)
        env = dict(self.env(), TRACKER_HOME=data)

        def run(*argv):
            r = REAL_RUN([sys.executable, "-I", copy, *argv], env=env, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=120)
            return r.stdout.splitlines()
        lines = run("selftest")
        for key in ("hubs", "profiles"):
            self.assertIn(FROM_CONFIG.format(key), lines)
        self.assertIn(f"{A}  no token", run("hub"))
        self.assertFalse(os.path.exists(os.path.join(data, "tracker-machine.json")))
        self.assertEqual(read_bytes(cfile), before)
        self.assertFalse(any(n.endswith(".last") or ".bak-" in n for n in os.listdir(data)))


class DocString(unittest.TestCase):
    def test_the_docstring_names_the_new_home_and_the_last_backup(self):
        doc = tracker.__doc__
        self.assertIn("tracker-config.json.last", doc)
        lines = doc.splitlines()
        start = next(n for n, line in enumerate(lines) if line.startswith("  tracker-machine.json"))
        end = next(n for n, line in enumerate(lines) if line.startswith("  tracker-hub.json"))
        entry = "\n".join(lines[start:end])
        self.assertIn('"hubs"', entry)
        self.assertIn('"profiles"', entry)


if __name__ == "__main__":
    unittest.main()
