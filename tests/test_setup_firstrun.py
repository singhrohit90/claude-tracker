"""Tests for plan 04.1-04 (SETUP-06): the data behind the one-time first-run choice: the brand-new-install signal
written when the machine file is created, the D-03 constant, first_run_due, and the recorded setup choice.
Run: python -m unittest discover -s tests -p "test_setup_firstrun.py"

Every test works in its own temp TRACKER_HOME, with HOME and USERPROFILE beside it and CLAUDE_CONFIG_DIR and
TRACKER_BACKUP removed, and asserts that the files it touches lie in there: nothing here reads or writes the real
~/.claude. The host name is patched to office-laptop, no connection is opened, no server is started and no process runs
(subprocess.run is patched in every test). Tokens are never put into a failure message.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import io
import json
import os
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
import tracker_hub as th  # noqa: E402
import tracker_snapshot as ts  # noqa: E402

HOST = "office-laptop"
A = "http://office-laptop:47999"
MID = "a" * 32
TJ = "join-" + "q" * 34 + "0009"   # 43 characters
C1 = 1800000001
DATA_FILES = ("session-events.jsonl", "session-intent.jsonl", "tracker-legacy.json", "tracker-comments.json",
              "tracker-wsl.json", "tracker-hub.json")
CHOICE_PROBLEM = "The setup choice must be one of: single, create, join."


class Home(unittest.TestCase):
    """An existing, empty TRACKER_HOME (<root>/.claude) per test; host name patched; no process runs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.home = os.path.join(self.root, ".claude")
        os.makedirs(self.home)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home, "HOME": self.root,
                                                    "USERPROFILE": self.root})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)   # patch.dict puts them back
        os.environ.pop("TRACKER_BACKUP", None)
        for p in (tracker.default_home(), tracker.home(), th.hub_path(), tracker.path("tracker.log"),
                  tracker.machine_path(), tracker.shared_path("tracker-config.json")):
            self.assert_inside(p)
        for target, value in (("socket.gethostname", HOST), ("platform.node", HOST)):
            patch = unittest.mock.patch(target, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        run = unittest.mock.patch.object(tracker.subprocess, "run", side_effect=AssertionError("subprocess.run in a test"))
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

    def machine(self, **extra):
        self.assert_inside(self.mfile)
        info = {"id": MID, "label": "office laptop", "timezone": "UTC", **extra}
        with open(self.mfile, "w", encoding="utf-8", newline="") as f:
            json.dump(info, f, indent=1)

    def config(self, obj):
        self.assert_inside(self.cfile)
        with open(self.cfile, "w", encoding="utf-8", newline="") as f:
            json.dump(obj, f, indent=1)

    def read(self, file):
        with open(file, encoding="utf-8") as f:
            return json.load(f)

    def raw(self, file):
        with open(file, "rb") as f:
            return f.read()

    def write(self, name, text):
        p = os.path.join(self.home, name)
        self.assert_inside(p)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return p

    def log_text(self):
        p = tracker.path("tracker.log")
        if not os.path.exists(p):
            return ""
        with open(p, encoding="utf-8") as f:
            return f.read()

    def need(self, name):
        got = getattr(tracker, name, None)
        if got is None:
            self.fail(f"tracker.{name} is missing")
        return got


class Tracer(Home):
    def test_new_install_choice_once(self):
        info = tracker.ensure_machine()
        self.assertIs(info.get("new_install"), True)
        self.assertEqual(list(info), ["id", "label", "timezone", "new_install"])
        self.assertEqual(self.read(self.mfile), info)
        self.assertEqual(info["label"], HOST)
        due = self.need("first_run_due")
        self.assertIs(due(False), True)
        self.assertIs(due(True), False)
        self.assertIsNone(self.need("setup_choice")())
        self.assertEqual(self.need("set_setup_choice")("single"), "")
        self.assertEqual(list(self.read(self.mfile)), ["id", "label", "timezone", "new_install", "setup_choice"])
        self.assertEqual(self.read(self.mfile), dict(info, setup_choice="single"))
        self.assertIs(due(False), False)
        self.assertEqual(tracker.setup_choice(), "single")
        before = self.raw(self.mfile)
        self.assertEqual(tracker.ensure_machine(), dict(info, setup_choice="single"))
        self.assertEqual(self.raw(self.mfile), before)
        self.assertEqual(self.log_text(), "")

    def test_existing_data_file_means_not_new(self):
        events = self.write("session-events.jsonl", '{"event": "start"}\n')
        before = self.raw(events)
        info = tracker.ensure_machine()
        self.assertIs(info.get("new_install"), False)
        self.assertIs(self.read(self.mfile)["new_install"], False)
        self.assertIs(self.need("first_run_due")(False), False)
        self.assertEqual(self.raw(events), before)

    def test_without_hard_links_the_key_is_written(self):
        with unittest.mock.patch("os.link", side_effect=OSError("not supported")):
            info = tracker.ensure_machine()
        self.assertIs(info.get("new_install"), True)
        self.assertIs(self.read(self.mfile)["new_install"], True)
        self.assertEqual([n for n in os.listdir(self.home) if "machine" in n], ["tracker-machine.json"])


class Existing(Home):
    def test_constant_true_asks_existing_single_machine_installs(self):
        self.machine()   # no "new_install": an install from before this change
        with unittest.mock.patch.object(tracker, "FIRST_RUN_FOR_EXISTING_INSTALLS", True, create=True):
            self.assertIs(tracker.first_run_due(False), True)
            self.assertIs(tracker.is_new_install(self.read(self.mfile)), True)
            for odd in (None, "x", []):
                self.assertIs(tracker.is_new_install(odd), False)
            self.assertIs(tracker.first_run_due(True), False)
            self.config({"hubs": [{"url": A}]})
            self.assertIs(tracker.first_run_due(False), False)
            os.remove(self.cfile)
        self.assertIs(getattr(tracker, "FIRST_RUN_FOR_EXISTING_INSTALLS", None), False)
        self.assertIs(tracker.first_run_due(False), False)
        self.assertIs(tracker.is_new_install(self.read(self.mfile)), False)
        self.assertIs(tracker.is_new_install(None), False)

    def test_each_tracker_data_file_marks_an_existing_install(self):
        for n, name in enumerate(DATA_FILES):
            with self.subTest(name):
                sub = os.path.join(self.root, f"d{n}")
                os.makedirs(sub)
                file = os.path.join(sub, name)
                with open(file, "w", encoding="utf-8", newline="") as f:
                    f.write('{"event": "start"}\n' if name.endswith(".jsonl") else "{}")
                with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": sub}):
                    self.assert_inside(tracker.machine_path())
                    before = self.raw(file)
                    self.assertIs(tracker.ensure_machine()["new_install"], False)
                    self.assertIs(tracker.first_run_due(False), False)
                    self.assertEqual(self.raw(file), before)

    def test_install_leftovers_and_claude_files_do_not_count(self):
        work = os.path.join(self.root, ".claude-work")
        os.makedirs(work)
        self.write("settings.json", "{}")
        self.write(os.path.join("commands", "park.md"), "park")
        self.write(os.path.join("tracker", "session-rules.md"), "rules")
        self.write(os.path.join("session-cost", "s1.json"), "{}")
        self.write(os.path.join("projects", "p", "s1.jsonl"), "{}\n")
        self.write(os.path.join("sessions", "1.json"), "{}")
        self.write("tracker.log", "one line\n")
        self.write(".tracker-machine-1-x.tmp", "{}")
        self.config({"profiles": [{"dir": self.home, "label": "personal"}, {"dir": work, "label": "work"}],
                     "notify": False})
        self.assertIs(tracker.ensure_machine()["new_install"], True)
        self.assertIs(tracker.first_run_due(False), True)

    def test_a_data_file_in_the_claude_folder_counts(self):
        work = os.path.join(self.root, ".claude-work")
        os.makedirs(work)
        with unittest.mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": work}):
            os.environ.pop("TRACKER_HOME")
            for p in (tracker.default_home(), tracker.home(), tracker.machine_path()):
                self.assert_inside(p)
            self.assertNotEqual(tracker.home(), tracker.default_home())
            with open(os.path.join(work, "session-events.jsonl"), "w", encoding="utf-8", newline="") as f:
                f.write('{"event": "start"}\n')
            self.assertIs(tracker.ensure_machine()["new_install"], False)
            self.assertTrue(os.path.exists(os.path.join(self.root, ".claude", "tracker-machine.json")))
            self.assertFalse(os.path.exists(os.path.join(work, "tracker-machine.json")))

    def test_a_file_without_the_key_is_existing_and_never_rewritten(self):
        self.machine()
        before = self.raw(self.mfile)
        self.assertEqual(tracker.ensure_machine(), self.read(self.mfile))
        self.assertEqual(self.raw(self.mfile), before)
        self.assertNotIn("new_install", self.read(self.mfile))
        self.assertIs(tracker.is_new_install(self.read(self.mfile)), False)
        self.assertIs(tracker.first_run_due(False), False)


class NotDue(Home):
    def test_hub_choice_or_unusable_machine_file_is_never_due(self):
        self.machine(new_install=True)
        self.assertIs(tracker.first_run_due(False), True)
        self.config({"hubs": [{"url": A}]})
        self.assertIs(tracker.first_run_due(False), False)
        self.assertIs(tracker.first_run_due(False, cfg={}), True)   # the given cfg is used, not the file
        os.remove(self.cfile)
        self.assertIs(tracker.first_run_due(False, cfg={"hubs": [{"url": A}]}), False)
        self.assertIs(tracker.first_run_due(True), False)
        self.machine(new_install=True, setup_choice="create")
        self.assertIs(tracker.first_run_due(False), False)
        os.remove(self.mfile)
        self.assertIs(tracker.first_run_due(False), False)
        self.assertFalse(os.path.exists(self.mfile))
        with open(self.mfile, "w", encoding="utf-8", newline="") as f:
            f.write("{")
        self.assertIs(tracker.first_run_due(False), False)
        self.assertEqual(self.raw(self.mfile), b"{")

    def test_odd_values_never_raise(self):
        for v in (1, "true", None, [], {}):
            with self.subTest(new_install=v):
                self.machine(new_install=v)
                self.assertIs(tracker.is_new_install(self.read(self.mfile)), False)
                self.assertIs(tracker.first_run_due(False), False)
        for c in (5, [], {"a": 1}, "bogus", "Single", "", True):
            with self.subTest(setup_choice=c):
                self.machine(new_install=True, setup_choice=c)
                self.assertIsNone(tracker.setup_choice())
                self.assertIs(tracker.first_run_due(False), True)
        self.machine(new_install=True)
        self.config({"hubs": "x"})
        self.assertIs(tracker.first_run_due(False), True)


class MachineLock(Home):
    def test_choice_and_join_at_once_keep_both(self):
        self.machine(new_install=True)
        self.config({})
        real = tracker._write_machine

        def slow_write(info):   # every tracker-machine.json write takes 0.3 s, so two unlocked writers overlap
            time.sleep(0.3)
            return real(info)
        results = {}
        calls = (lambda: tracker.set_setup_choice("join"), lambda: tracker.hub_store(A, TJ, pending=C1))

        def run(n, fn):
            results[n] = fn()
        with unittest.mock.patch.object(tracker, "_write_machine", slow_write):
            threads = [threading.Thread(target=run, args=(n, fn)) for n, fn in enumerate(calls)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(30)
        self.assertFalse(any(t.is_alive() for t in threads))
        info = self.read(self.mfile)
        self.assertEqual((info.get("setup_choice"), info.get("hub_tokens")), ("join", {A: TJ}))
        self.assertEqual(info["hub_pending"], {A: {"created": C1, "expired": False}})
        self.assertIs(info["new_install"], True)
        self.assertEqual(results[0], "")
        self.assertEqual(results[1], ("added", ""))
        self.assertEqual([n for n in os.listdir(self.home) if n.endswith(".tmp")], [])
        self.assertNotIn(TJ, self.log_text())


class Choice(Home):
    def test_each_choice_is_recorded_and_read_fresh(self):
        self.assertEqual(tracker.SETUP_CHOICES, ("single", "create", "join"))
        self.machine(new_install=True)
        for c in tracker.SETUP_CHOICES:
            self.assertEqual(tracker.set_setup_choice(c), "")
            self.assertEqual(self.read(self.mfile)["setup_choice"], c)
            self.assertEqual(tracker.setup_choice(), c)
        self.machine(new_install=True, setup_choice="create")   # a hand edit is read at once
        self.assertEqual(tracker.setup_choice(), "create")

    def test_bad_choice_is_refused_and_writes_nothing(self):
        self.machine(new_install=True)
        before = self.raw(self.mfile)
        for v in ("Single", " single", "single ", "", None, 1, True, ["single"], {"c": "single"}, "x" * 5000):
            with self.subTest(v=repr(v)[:20]):
                got = tracker.set_setup_choice(v)
                self.assertEqual(got, CHOICE_PROBLEM)
                self.assertNotIn("x" * 50, got)
        self.assertEqual(self.raw(self.mfile), before)

    def test_file_problems_are_plain_problems(self):
        got = tracker.set_setup_choice("single")   # (a) no machine file
        self.assertTrue(got.startswith("Cannot read "), got)
        self.assertIn(self.mfile, got)
        self.assertFalse(os.path.exists(self.mfile))
        self.assertIsNone(tracker.setup_choice())
        with open(self.mfile, "w", encoding="utf-8", newline="") as f:   # (b) unreadable
            f.write("{")
        got = tracker.set_setup_choice("single")
        self.assertTrue(got.startswith("Cannot read "), got)
        self.assertEqual(self.raw(self.mfile), b"{")
        self.assertIsNone(tracker.setup_choice())
        self.machine(new_install=True)   # (c) the write fails
        before = self.raw(self.mfile)
        with unittest.mock.patch.object(tracker, "_write_machine", return_value="disk full"):
            self.assertEqual(tracker.set_setup_choice("single"), f"Cannot write {self.mfile}: disk full")
        self.assertEqual(self.raw(self.mfile), before)

    def test_same_choice_again_writes_nothing_and_keeps_every_key(self):
        tokens, pending = {A: TJ}, {A: {"created": C1, "expired": False}}
        self.machine(new_install=False, x2=1, hub_tokens=tokens, hub_pending=pending)
        keys = ["id", "label", "timezone", "new_install", "x2", "hub_tokens", "hub_pending", "setup_choice"]
        self.assertEqual(tracker.set_setup_choice("join"), "")
        got = self.read(self.mfile)
        self.assertEqual(list(got), keys)
        self.assertEqual({k: v for k, v in got.items() if k != "setup_choice"},
                         {"id": MID, "label": "office laptop", "timezone": "UTC", "new_install": False, "x2": 1,
                          "hub_tokens": tokens, "hub_pending": pending})
        before = self.raw(self.mfile)
        with unittest.mock.patch.object(tracker, "_write_machine", wraps=tracker._write_machine) as write:
            self.assertEqual(tracker.set_setup_choice("join"), "")
            write.assert_not_called()
        self.assertEqual(self.raw(self.mfile), before)
        self.assertEqual(tracker.set_setup_choice("create"), "")
        got = self.read(self.mfile)
        self.assertEqual(list(got), keys)
        self.assertEqual(got["setup_choice"], "create")


class Unchanged(Home):
    def test_machine_command_and_pushed_machine_block(self):
        self.machine(new_install=True, setup_choice="single")
        code, out = self.call("machine")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [
            f"id: {MID}", "label: office laptop", "time zone: UTC", f"file: {self.mfile}",
            'Change them with: python tracker.py machine --label "<name>" --timezone <Area/City>'])
        self.assertEqual(self.call("machine", "--label", "home desktop")[0], 0)
        got = self.read(self.mfile)
        self.assertEqual(list(got), ["id", "label", "timezone", "new_install", "setup_choice"])
        self.assertIs(got["new_install"], True)
        self.assertEqual(got["setup_choice"], "single")
        self.assertEqual(ts.machine_block(), {"id": MID, "label": "home desktop", "timezone": "UTC"})


if __name__ == "__main__":
    unittest.main()
