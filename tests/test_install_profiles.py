"""Tests for the machine command, install / uninstall per profile and selftest per profile (phase 1, plan 01-03).
Run: python -m unittest discover -s tests -p "test_install_profiles.py"

Every test works in its own temp folder: TRACKER_HOME and CLAUDE_CONFIG_DIR are patched in every test and every
subprocess (HOME and USERPROFILE too where ~ is expanded), and each test asserts its target folders are inside its temp
folder before it installs or uninstalls anything. Nothing here reads or writes the real ~/.claude or ~/.claude-work.
The hub firewall-rule lookup that uninstall runs is stubbed in every test (plan 04-02, HUB-15, HUB-17): no test starts
PowerShell or looks at a real firewall rule.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import datetime as dt
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot

T0 = dt.datetime(2026, 11, 29, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
RULE_HINT = "Firewall rule: run .\\install-hub.ps1 -Remove in PowerShell as administrator"
KEPT = "Kept your data files, session-cost, tracker-machine.json and *.bak-* backups (README, Uninstall)."
MID = "a" * 32  # a machine id in test files (UUID-shaped ids are masked in tool output on this machine)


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


def write_jsonl(file, rows):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def write_json(file, obj):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def write_text(file, text):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def read_bytes(file):
    with open(file, "rb") as f:
        return f.read()


def inside(folder, tmp):
    return os.path.normcase(os.path.abspath(folder)).startswith(os.path.normcase(os.path.abspath(tmp)) + os.sep)


class TempHome(unittest.TestCase):
    """A temp folder with home = <tmp>/.claude (TRACKER_HOME) and cfg = <tmp>/cfg (CLAUDE_CONFIG_DIR)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, ".claude")
        self.cfg = os.path.join(self.tmp.name, "cfg")
        for d in (self.home, self.cfg):
            os.makedirs(d)
            self.assertTrue(inside(d, self.tmp.name))
        p = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home, "CLAUDE_CONFIG_DIR": self.cfg})
        p.start()
        self.addCleanup(p.stop)
        self.assertTrue(inside(tracker.default_home(), self.tmp.name))
        self.assertTrue(inside(tracker.claude_dir(), self.tmp.name))
        self.env = dict(os.environ, TRACKER_HOME=self.home, CLAUDE_CONFIG_DIR=self.cfg)
        self.mfile = os.path.join(self.home, tracker.MACHINE_FILE)

    def run_cli(self, *a, env=None):
        return subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), *a], env=env or self.env,
                              capture_output=True, text=True, encoding="utf-8")

    def call(self, fn, *a):
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            code = fn(*a)
        return code, out.getvalue()

    def machine_file(self):
        with open(self.mfile, encoding="utf-8") as f:
            return json.load(f)


class MachineCommand(TempHome):
    """tracker.py machine [--label L] [--timezone Z]: create, show and edit tracker-machine.json; the id never changes."""

    def test_tracer_create_show_set_and_label_reaches_rows(self):
        write_jsonl(os.path.join(self.home, "session-events.jsonl"), [start("inst-m1", 0), end("inst-m1", 5)])
        r = self.run_cli("machine")
        self.assertEqual(r.returncode, 0, "tracker.py machine did not exit 0")
        self.assertTrue(os.path.isfile(self.mfile))
        self.assertFalse(os.path.exists(os.path.join(self.cfg, tracker.MACHINE_FILE)))
        info = self.machine_file()
        self.assertRegex(info["id"], r"^[0-9a-f]{32}$")
        lines = r.stdout.splitlines()
        self.assertIn(f"id: {info['id']}", lines)
        self.assertIn(f"label: {info['label']}", lines)
        self.assertIn(f"time zone: {info['timezone']}", lines)
        self.assertIn(f"file: {self.mfile}", lines)
        first = info["id"]
        r = self.run_cli("machine", "--label", "office laptop", "--timezone", "Asia/Singapore")
        self.assertEqual(r.returncode, 0, r.stdout)
        info = self.machine_file()
        self.assertEqual((info["id"], info["label"], info["timezone"]), (first, "office laptop", "Asia/Singapore"))
        r = self.run_cli("list", "--all", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = json.loads(r.stdout)["sessions"]
        self.assertGreaterEqual(len(rows), 1)
        self.assertTrue(all(x["machine"] == "office laptop" for x in rows), rows)
        before = read_bytes(self.mfile)
        self.assertEqual(self.run_cli("machine").returncode, 0)
        self.assertEqual(read_bytes(self.mfile), before)

    REFUSED = (["--label", ""], ["--label", "   "], ["--label", "x" * 25], ["--label", "ö" * 25],
               ["--timezone", ""], ["--timezone", "Asia"], ["--timezone", "+08:00"], ["--timezone", "../etc/passwd"],
               ["--timezone", "Asia/Singapore; x"], ["--bogus"], ["--label"], ["--label", "a", "--label", "b"],
               ["x"], ["--label", "office laptop", "--timezone", "Asia"])

    def test_bad_values_and_arguments_write_nothing(self):
        for a in self.REFUSED:
            r = self.run_cli("machine", *a)
            self.assertEqual(r.returncode, 2, (a, r.stdout))
            self.assertFalse(os.path.exists(self.mfile), a)
        code, _ = self.call(tracker.cmd_machine, ["--label", "a\tb"])
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(self.mfile))
        write_text(self.mfile, json.dumps({"id": MID, "label": "x", "timezone": "UTC"}))
        before = read_bytes(self.mfile)
        for a in self.REFUSED + (["--label", "a\tb"],):
            code, _ = self.call(tracker.cmd_machine, list(a))
            self.assertEqual(code, 2, a)
            self.assertEqual(read_bytes(self.mfile), before, a)

    def test_zone_list_is_checked_when_there_is_one(self):
        try:
            import zoneinfo
        except ImportError:
            self.skipTest("no zoneinfo")
        with unittest.mock.patch.object(zoneinfo, "available_timezones", return_value={"UTC", "Asia/Singapore"}):
            self.assertEqual(self.call(tracker.cmd_machine, ["--timezone", "Asia/Nowhere"])[0], 2)
            self.assertFalse(os.path.exists(self.mfile))
            self.assertEqual(self.call(tracker.cmd_machine, ["--timezone", "Asia/Singapore"])[0], 0)
        self.assertEqual(self.machine_file()["timezone"], "Asia/Singapore")

    def test_an_unreadable_file_is_refused_and_kept(self):
        for text in ("", "{", "[]", '{"label": "x"}'):
            write_text(self.mfile, text)
            for a in ([], ["--label", "x"]):
                code, out = self.call(tracker.cmd_machine, a)
                self.assertEqual(code, 1, (text, a))
                self.assertIn(self.mfile, out)
                self.assertIn("new id", out)
                self.assertIn("delete", out)
                self.assertEqual(read_bytes(self.mfile), text.encode("utf-8"), (text, a))

    def test_a_file_with_an_id_and_bad_values_is_repaired(self):
        for info in ({"id": MID}, {"id": MID, "label": 5, "timezone": "+08:00"}):
            write_text(self.mfile, json.dumps(info))
            code, out = self.call(tracker.cmd_machine, [])
            self.assertEqual(code, 0)
            self.assertIn(f"id: {MID}", out.splitlines())
            code, out = self.call(tracker.cmd_machine, ["--label", "office laptop", "--timezone", "UTC"])
            self.assertEqual(code, 0, out)
            got = self.machine_file()
            self.assertEqual((got["id"], got["label"], got["timezone"]), (MID, "office laptop", "UTC"))

    def test_labels_count_characters_and_are_stripped(self):
        r = self.run_cli("machine", "--label", "ö" * 24)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("ö" * 24, read_bytes(self.mfile).decode("utf-8"))
        r = self.run_cli("machine")
        self.assertIn("label: " + "ö" * 24, r.stdout.splitlines())
        self.assertEqual(self.run_cli("machine", "--label", "  office laptop  ").returncode, 0)
        self.assertEqual(self.machine_file()["label"], "office laptop")
        self.assertEqual(self.run_cli("machine", "--label", " " + "y" * 24 + " ").returncode, 0)
        self.assertEqual(self.machine_file()["label"], "y" * 24)

    def test_the_same_value_writes_nothing_and_case_is_a_change(self):
        write_text(self.mfile, json.dumps({"id": MID, "label": "office laptop", "timezone": "UTC",
                                           "timezone_set": True}))
        before, mtime = read_bytes(self.mfile), os.stat(self.mfile).st_mtime_ns
        time.sleep(0.05)
        for a in (["--label", "office laptop"], ["--label", " office laptop "], ["--timezone", "UTC"]):
            self.assertEqual(self.call(tracker.cmd_machine, a)[0], 0)
            self.assertEqual(read_bytes(self.mfile), before)
            self.assertEqual(os.stat(self.mfile).st_mtime_ns, mtime)
        self.assertEqual(self.call(tracker.cmd_machine, ["--label", "Office Laptop"])[0], 0)
        self.assertEqual(self.machine_file()["label"], "Office Laptop")

    def test_flag_order_gives_identical_files_and_keeps_other_keys(self):
        files = []
        for n, a in enumerate((["--timezone", "UTC", "--label", "office laptop"],
                               ["--label", "office laptop", "--timezone", "UTC"])):
            d = os.path.join(self.tmp.name, f"o{n}")
            os.makedirs(d)
            f = os.path.join(d, tracker.MACHINE_FILE)
            write_text(f, json.dumps({"id": MID, "label": "x", "timezone": "UTC", "x2": 1}))
            with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": d}):
                self.assertEqual(self.call(tracker.cmd_machine, a)[0], 0)
            files.append(read_bytes(f))
        self.assertEqual(files[0], files[1])
        got = json.loads(files[0].decode("utf-8"))
        self.assertEqual(list(got), ["id", "label", "timezone", "x2", "timezone_set"])
        self.assertEqual((got["id"], got["label"], got["x2"]), (MID, "office laptop", 1))

    def test_a_failed_replace_keeps_the_file_and_leaves_no_tmp(self):
        write_text(self.mfile, json.dumps({"id": MID, "label": "x", "timezone": "UTC"}))
        before = read_bytes(self.mfile)
        with unittest.mock.patch("os.replace", side_effect=OSError("disk full")):
            code, _ = self.call(tracker.cmd_machine, ["--label", "office laptop"])
        self.assertEqual(code, 1)
        self.assertEqual(read_bytes(self.mfile), before)
        self.assertFalse(os.path.exists(self.mfile + ".tmp"))

    def test_two_machine_runs_at_once_share_one_id(self):
        cmd = [sys.executable, os.path.join(ROOT, "tracker.py"), "machine"]
        ps = [subprocess.Popen(cmd, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, encoding="utf-8") for _ in range(2)]
        outs = [(p.communicate(timeout=60), p.returncode) for p in ps]
        self.assertEqual(os.listdir(self.home), [tracker.MACHINE_FILE])
        mid = self.machine_file()["id"]
        for (out, err), code in outs:
            self.assertEqual(code, 0, err)
            self.assertIn(f"id: {mid}", out.splitlines())

    def test_the_default_folder_comes_from_home_not_claude_config_dir(self):
        user = os.path.join(self.tmp.name, "home")
        os.makedirs(user)
        env = {k: v for k, v in os.environ.items() if k != "TRACKER_HOME"}
        env.update(USERPROFILE=user, HOME=user, CLAUDE_CONFIG_DIR=self.cfg)
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(tracker.default_home(), os.path.join(user, ".claude"))
            self.assertEqual(self.call(tracker.cmd_machine, [])[0], 0)
        self.assertTrue(os.path.isfile(os.path.join(user, ".claude", tracker.MACHINE_FILE)))
        self.assertEqual(os.listdir(self.cfg), [])


REPO = "C:/tools/claude-tracker"
HOOK_END = f" -I -S {REPO}/tracker.py hook"
OLD_HOOK = "C:/old/python.exe -I -S C:/old/place/tracker.py hook"


def snapshot(root):
    """{relative path: bytes, or None for a folder} of everything under root."""
    got = {}
    for d, dirs, files in os.walk(root):
        for n in dirs:
            got[os.path.relpath(os.path.join(d, n), root)] = None
        for n in files:
            got[os.path.relpath(os.path.join(d, n), root)] = read_bytes(os.path.join(d, n))
    return got


def hook_cmds(settings, ev):
    with open(settings, encoding="utf-8") as f:
        s = json.load(f)
    return [str(h.get("command")) for g in s.get("hooks", {}).get(ev, []) for h in g.get("hooks", [])]


class ProfileFolders(unittest.TestCase):
    """personal = <root>/.claude (TRACKER_HOME), work = <root>/.claude-work, third = <root>/cfg (CLAUDE_CONFIG_DIR)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.layout("r0")

    def layout(self, name, profiles="default", data=None):
        self.root = os.path.join(self.tmp.name, name)
        self.personal = os.path.join(self.root, ".claude")
        self.work = os.path.join(self.root, ".claude-work")
        self.third = os.path.join(self.root, "cfg")
        for d in (self.personal, self.work, self.third):
            os.makedirs(d)
            self.assertTrue(inside(d, self.tmp.name))
        self.data = data and os.path.join(self.root, data)
        if self.data:
            os.makedirs(self.data)
        p = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.data or self.personal,
                                                  "CLAUDE_CONFIG_DIR": self.third})
        p.start()
        self.addCleanup(p.stop)
        self.assertTrue(inside(tracker.default_home(), self.tmp.name))
        self.assertTrue(inside(tracker.claude_dir(), self.tmp.name))
        if profiles == "default":
            profiles = [{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": "work"}]
        if profiles is not None:
            self.config(profiles)

    def config(self, profiles, **more):
        cfg = dict(more)
        if profiles != "missing":
            cfg["profiles"] = profiles
        write_json(os.path.join(tracker.default_home(), "tracker-config.json"), cfg)

    def main(self, *a, repo=REPO):
        for d in (tracker.default_home(), tracker.claude_dir(), self.personal, self.work, self.third):
            self.assertTrue(inside(d, self.tmp.name), "a target folder is outside the temp folder")
        out = io.StringIO()
        with unittest.mock.patch.object(tracker, "_repo", return_value=repo), \
                unittest.mock.patch("sys.stdout", out):
            code = tracker.main(list(a))
        return code, out.getvalue()

    def read(self, *parts):
        with open(os.path.join(*parts), encoding="utf-8") as f:
            return f.read()

    def assert_installed(self, folder):
        settings = os.path.join(folder, "settings.json")
        for ev in ("SessionStart", "SessionEnd"):
            ours = [c for c in hook_cmds(settings, ev) if c.rstrip().endswith("tracker.py hook")]
            self.assertEqual(len(ours), 1, (folder, ev))
            self.assertTrue(ours[0].endswith(HOOK_END), ours[0])
        for n in tracker.COMMANDS:
            self.assertTrue(os.path.isfile(os.path.join(folder, "commands", n)), n)
        self.assertTrue(os.path.isfile(os.path.join(folder, "tracker", "session-rules.md")))
        self.assertTrue(os.path.isdir(os.path.join(folder, tracker.COST_DIR)))

    def assert_bare(self, folder):
        self.assertFalse(os.path.exists(os.path.join(folder, "settings.json")), folder)
        self.assertFalse(os.path.exists(os.path.join(folder, "commands")), folder)

    def baks(self):
        return [p for p in snapshot(self.root) if ".bak-" in p]


@unittest.skipUnless(os.name == "nt", "install sets up Windows; on Linux it refuses")
class InstallProfiles(ProfileFolders):
    """install writes the hook and the session commands into every profile folder, or the one --profile names."""

    def test_two_profiles_get_the_hook_and_the_commands(self):
        code, out = self.main("install")
        self.assertTrue(os.path.isfile(os.path.join(self.work, "settings.json")), "work has no settings.json")
        self.assertEqual(code, 0, out)
        self.assert_installed(self.personal)
        self.assert_installed(self.work)
        self.assert_bare(self.third)
        self.assertTrue(os.path.isfile(os.path.join(self.personal, tracker.MACHINE_FILE)))
        self.assertFalse(os.path.exists(os.path.join(self.work, tracker.MACHINE_FILE)))
        park = self.read(self.work, "commands", "park.md")
        self.assertIn(f'- Resume: $env:CLAUDE_CONFIG_DIR = "{self.work}"; cd "<folder>"; claude --resume '
                      '"<session id>"', park)
        self.assertIn(self.work.replace("\\", "/") + "/tracker/session-rules.md", park)
        park = self.read(self.personal, "commands", "park.md")
        self.assertIn('- Resume: Remove-Item Env:CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue; cd "<folder>"; '
                      'claude --resume "<session id>"', park)
        self.assertNotIn("$env:CLAUDE_CONFIG_DIR", park)
        lines = out.splitlines()
        first = (lambda s: next(i for i, x in enumerate(lines) if s in x))
        self.assertLess(first("profile personal"), first("profile work"))

    def test_a_second_install_changes_nothing(self):
        self.assertEqual(self.main("install")[0], 0)
        before = snapshot(self.root)
        self.assertEqual(self.main("install")[0], 0)
        self.assertEqual(snapshot(self.root), before)

    def test_another_clones_hook_is_replaced_and_other_keys_kept(self):
        other = {"type": "command", "command": "other"}
        write_json(os.path.join(self.work, "settings.json"),
                   {"hooks": {"SessionStart": [{"hooks": [other, {"type": "command", "command": OLD_HOOK}]}]}, "x": 1})
        self.assertEqual(self.main("install")[0], 0)
        self.assert_installed(self.work)
        settings = os.path.join(self.work, "settings.json")
        self.assertEqual(hook_cmds(settings, "SessionStart")[0], "other")
        self.assertEqual(json.loads(self.read(settings))["x"], 1)

    def test_profile_flag_installs_one_folder(self):
        code, out = self.main("install", "--profile", "work")
        self.assertEqual(code, 0, out)
        self.assert_installed(self.work)
        self.assert_bare(self.personal)
        self.assertTrue(os.path.isfile(os.path.join(self.personal, tracker.MACHINE_FILE)))
        before = snapshot(self.work)
        self.assertEqual(self.main("install")[0], 0)
        self.assertEqual(snapshot(self.work), before)
        self.assert_installed(self.personal)

    def test_profile_flag_matches_labels_with_casefold(self):
        for n, label in enumerate(("WÖRK", " wörk ")):
            self.layout(f"c{n}", None)
            self.config([{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": "wörk"}])
            code, out = self.main("install", "--profile", label)
            self.assertEqual(code, 0, out)
            self.assert_installed(self.work)
            self.assert_bare(self.personal)
            self.assertIn("wörk", out)

    def test_refusals_write_nothing(self):
        cases = ((["--profile", "nosuch"], REPO, 2, "default"), (["--profile"], REPO, 2, "default"),
                 (["--profile", "work", "extra"], REPO, 2, "default"), (["--bogus"], REPO, 2, "default"),
                 ([], "C:/My Tools/claude-tracker", 1, "default"), (["--profile", "work"], REPO, 2, "missing"))
        for n, (a, repo, want, profiles) in enumerate(cases):
            self.layout(f"x{n}", profiles if profiles != "missing" else None)
            if profiles == "missing":
                self.config("missing")
            code, out = self.main("install", *a, repo=repo)
            self.assertEqual(code, want, (a, out))
            for d in (self.personal, self.work, self.third):
                self.assert_bare(d)
                self.assertFalse(os.path.exists(os.path.join(d, tracker.MACHINE_FILE)), (a, d))

    def test_no_profiles_installs_into_claude_dir_as_today(self):
        for n, profiles in enumerate(("missing", None, [])):
            self.layout(f"n{n}", None, data="data")
            self.config(profiles)
            code, out = self.main("install")
            self.assertEqual(code, 0, out)
            self.assert_installed(self.third)
            self.assert_bare(self.personal)
            self.assert_bare(self.work)
            self.assertFalse(os.path.exists(os.path.join(self.data, "settings.json")))
            self.assertIn('- Resume: cd "<folder>"; claude --resume "<session id>"',
                          self.read(self.third, "commands", "park.md"))
            self.assertNotIn("CLAUDE_CONFIG_DIR", self.read(self.third, "commands", "park.md"))
            self.assertNotIn("profile ", out)
            self.assertTrue(os.path.isfile(os.path.join(self.data, tracker.MACHINE_FILE)))

    def test_one_profile_that_is_not_the_default_folder(self):
        self.config([{"dir": self.work, "label": "work"}])
        self.assertEqual(self.main("install")[0], 0)
        self.assert_installed(self.work)
        self.assert_bare(self.personal)
        self.assert_bare(self.third)
        self.assertIn("$env:CLAUDE_CONFIG_DIR", self.read(self.work, "commands", "park.md"))

    def test_a_missing_profile_folder_is_reported_and_not_created(self):
        nope = os.path.join(self.root, "nope")
        self.config([{"dir": self.personal, "label": "personal"}, {"dir": nope, "label": "work"}])
        code, out = self.main("install")
        self.assertEqual(code, 1)
        self.assert_installed(self.personal)
        self.assertFalse(os.path.exists(nope))
        self.assertIn("work", out)

    def test_bad_entries_are_reported_and_the_good_ones_installed(self):
        self.config([{"dir": self.personal, "label": "personal"}, {"dir": "relative", "label": "x"}, "junk"])
        code, out = self.main("install")
        self.assertEqual(code, 1)
        self.assert_installed(self.personal)
        self.assertIn("profile 2:", out)
        self.assertIn("profile 3:", out)

    def test_an_unreadable_settings_file_skips_that_profile_only(self):
        self.config([{"dir": self.work, "label": "work"}, {"dir": self.personal, "label": "personal"}])
        write_text(os.path.join(self.work, "settings.json"), "{")
        code, out = self.main("install")
        self.assertEqual(code, 1)
        self.assertEqual(self.read(self.work, "settings.json"), "{")
        self.assertFalse(os.path.exists(os.path.join(self.work, "commands")))
        self.assert_installed(self.personal)


class InstallRefusals(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": os.path.join(self.tmp.name, "h"),
                                                  "CLAUDE_CONFIG_DIR": os.path.join(self.tmp.name, "c")})
        p.start()
        self.addCleanup(p.stop)
        self.assertTrue(inside(tracker.default_home(), self.tmp.name))
        self.assertTrue(inside(tracker.claude_dir(), self.tmp.name))

    def test_a_bad_argument_creates_no_machine_file(self):
        with unittest.mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(tracker.cmd_install(["--bogus"]), 2)
        self.assertFalse(os.path.exists(tracker.machine_path()))

    @unittest.skipIf(os.name == "nt", "Linux only")
    def test_off_windows_install_and_uninstall_read_no_profiles(self):
        with unittest.mock.patch.object(tracker, "profiles") as m, unittest.mock.patch("sys.stdout", io.StringIO()), \
                unittest.mock.patch.object(tracker, "_hub_firewall_rule_exists", create=True) as rule:
            self.assertEqual(tracker.cmd_install([]), 1)
            self.assertEqual(tracker.cmd_uninstall([]), 1)
        m.assert_not_called()
        rule.assert_not_called()
        self.assertFalse(os.path.exists(tracker.machine_path()))


class FirewallRuleLookup(unittest.TestCase):
    """_hub_firewall_rule_exists runs on every platform here with subprocess.run patched: no PowerShell starts."""

    @staticmethod
    def done(returncode, stdout):
        return subprocess.CompletedProcess(["x"], returncode, stdout, "")

    def lookup(self, **run):
        with unittest.mock.patch.object(tracker.subprocess, "run", **run) as m:
            return tracker._hub_firewall_rule_exists(), m

    def test_rule_found(self):
        with unittest.mock.patch.dict(os.environ, {"SystemRoot": "C:\\Win"}):
            found, m = self.lookup(return_value=self.done(0, "yes\r\n"))
        self.assertIs(found, True)
        m.assert_called_once()
        argv, kw = m.call_args.args[0], m.call_args.kwargs
        self.assertEqual(argv[0], os.path.join("C:\\Win", "System32", "WindowsPowerShell", "v1.0", "powershell.exe"))
        self.assertIn("-NoProfile", argv)
        self.assertIn("-NonInteractive", argv)
        self.assertIn("Get-NetFirewallRule -DisplayName claude-tracker-hub", argv[-1])
        self.assertEqual(re.findall(r"[A-Za-z]+-NetFirewallRule", " ".join(argv)), ["Get-NetFirewallRule"])
        self.assertEqual(kw["timeout"], 5)
        self.assertEqual(kw["creationflags"], 0x08000000 if os.name == "nt" else 0)

    def test_rule_missing(self):
        found, m = self.lookup(return_value=self.done(0, ""))
        self.assertIs(found, False)
        m.assert_called_once()

    def test_failed_exit(self):
        found, m = self.lookup(return_value=self.done(1, "yes\r\n"))
        self.assertIs(found, False)
        m.assert_called_once()

    def test_timeout(self):
        found, m = self.lookup(side_effect=subprocess.TimeoutExpired("powershell.exe", 5))
        self.assertIs(found, False)
        m.assert_called_once()

    def test_undecodable_output(self):
        err = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
        found, m = self.lookup(side_effect=err)
        self.assertIs(found, False)
        m.assert_called_once()

    def test_decodes_with_replace(self):
        found, m = self.lookup(return_value=self.done(0, "yes\r\n"))
        self.assertEqual(m.call_args.kwargs.get("errors"), "replace")

    def test_no_powershell(self):
        for err in (FileNotFoundError(2, "not found"), OSError(13, "denied")):
            with self.subTest(err=type(err).__name__):
                found, m = self.lookup(side_effect=err)
                self.assertIs(found, False)
                m.assert_called_once()


@unittest.skipUnless(os.name == "nt", "uninstall removes the Windows setup; on Linux it refuses")
class Uninstall(ProfileFolders):
    """uninstall removes the tracker hook and the files install wrote from each profile folder, and keeps the rest."""

    ORIGINAL = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "other"}]}]}, "x": 1}

    def setUp(self):
        super().setUp()
        p = unittest.mock.patch.object(tracker, "_hub_firewall_rule_exists", return_value=False, create=True)
        self.rule = p.start()
        self.addCleanup(p.stop)

    def test_firewall_rule_hint(self):
        hub = os.path.join(tracker.default_home(), "tracker-hub.json")
        write_json(hub, {"machines": []})
        kept = read_bytes(hub)
        self.rule.return_value = True
        code, out = self.main("uninstall")
        self.assertEqual(out.splitlines()[-1], RULE_HINT)
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count(RULE_HINT), 1)
        self.rule.assert_called_once_with()
        self.assertEqual(read_bytes(hub), kept)

    def test_no_rule_no_hint(self):
        code, out = self.main("uninstall")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines()[-1], KEPT)
        self.assertNotIn("install-hub", out)
        self.rule.assert_called_once_with()

    def test_hint_keeps_the_exit_code(self):
        self.rule.return_value = True
        write_text(os.path.join(self.work, "settings.json"), "{")
        code, out = self.main("uninstall")
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[-1], RULE_HINT)

    def test_a_second_uninstall_prints_the_hint_again(self):
        self.rule.return_value = True
        self.assertEqual(self.main("install")[0], 0)
        self.assertEqual(self.main("uninstall")[0], 0)
        before = snapshot(self.root)
        code, out = self.main("uninstall")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines()[-1], RULE_HINT)
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(self.rule.call_count, 2)

    def test_install_then_uninstall_round_trip(self):
        write_json(os.path.join(self.personal, "settings.json"), self.ORIGINAL)
        write_text(os.path.join(self.personal, "commands", "mine.md"), "mine")
        self.assertEqual(self.main("install")[0], 0)
        kept = []
        for d in (self.personal, self.work):
            for n in ("session-events.jsonl", "session-intent.jsonl",
                      os.path.join(tracker.COST_DIR, "inst-u1.json")):
                write_text(os.path.join(d, n), "{}\n")
                kept.append(os.path.join(d, n))
        kept += [os.path.join(self.personal, n) for n in ("tracker-config.json", tracker.MACHINE_FILE)]
        kept.append(os.path.join(self.personal, "commands", "mine.md"))
        third = snapshot(self.third)
        code, out = self.main("uninstall")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(self.read(self.personal, "settings.json")), self.ORIGINAL)
        for d in (self.personal, self.work):
            for ev in ("SessionStart", "SessionEnd"):
                self.assertFalse([c for c in hook_cmds(os.path.join(d, "settings.json"), ev)
                                  if c.rstrip().endswith("tracker.py hook")])
            left = os.listdir(os.path.join(d, "commands")) if os.path.isdir(os.path.join(d, "commands")) else []
            self.assertFalse(set(left) & set(tracker.COMMANDS), left)
            self.assertFalse(os.path.exists(os.path.join(d, "tracker", "session-rules.md")))
            self.assertTrue(any(n.startswith("settings.json.bak-") for n in os.listdir(d)), d)
        for f in kept:
            self.assertTrue(os.path.isfile(f), f)
        self.assertEqual(snapshot(self.third), third)

    def test_a_users_own_command_file_is_kept(self):
        self.assertEqual(self.main("install")[0], 0)
        write_text(os.path.join(self.personal, "commands", "park.md"), "my own park")
        self.assertEqual(self.main("uninstall")[0], 0)
        self.assertEqual(self.read(self.personal, "commands", "park.md"), "my own park")

    def test_install_and_uninstall_remove_the_old_done_command_but_not_a_users_own(self):
        old = os.path.join(self.personal, "commands", "done.md")
        for command in ("install", "uninstall"):
            for mark in (tracker.MARK, tracker.MARK_V2):
                write_text(old, "old text\n\n" + mark + "\n")
                code, out = self.main(command)
                self.assertEqual(code, 0, out)
                self.assertFalse(os.path.exists(old), (command, mark))
                if command == "install":
                    self.assertIn("Removed done.md (use /close).", out)
            write_text(old, "my own done")
            code, out = self.main(command)
            self.assertNotIn("Removed done.md", out)
            self.assertEqual(self.read(self.personal, "commands", "done.md"), "my own done")

    def test_a_second_uninstall_changes_nothing(self):
        self.assertEqual(self.main("install")[0], 0)
        self.assertEqual(self.main("uninstall")[0], 0)
        before = snapshot(self.root)
        self.assertEqual(self.main("uninstall")[0], 0)
        self.assertEqual(snapshot(self.root), before)

    def test_an_argument_is_refused(self):
        self.assertEqual(self.main("install")[0], 0)
        before = snapshot(self.root)
        self.assertEqual(self.main("uninstall", "x")[0], 2)
        self.assertEqual(snapshot(self.root), before)
        self.rule.assert_not_called()

    def test_an_unreadable_settings_file_leaves_that_profile_alone(self):
        self.config([{"dir": self.work, "label": "work"}, {"dir": self.personal, "label": "personal"}])
        self.assertEqual(self.main("install")[0], 0)
        write_text(os.path.join(self.work, "settings.json"), "{")
        code, out = self.main("uninstall")
        self.assertEqual(code, 1)
        self.assertEqual(self.read(self.work, "settings.json"), "{")
        for n in tracker.COMMANDS:
            self.assertTrue(os.path.isfile(os.path.join(self.work, "commands", n)), n)
        self.assertFalse(set(os.listdir(os.path.join(self.personal, "commands"))) & set(tracker.COMMANDS))
        self.assertFalse(hook_cmds(os.path.join(self.personal, "settings.json"), "SessionStart"))

    def test_a_bad_profile_names_the_file_it_is_in(self):
        self.config(None)
        write_json(os.path.join(tracker.default_home(), tracker.MACHINE_FILE),
                   {"id": "m-1", "label": "x", "profiles": [{"dir": self.personal, "label": "personal"}, {"dir": 5}]})
        _, out = self.main("uninstall")
        self.assertIn(f"{tracker.MACHINE_FILE}: ", out)
        self.assertNotIn("tracker-config.json: ", out)

    def test_another_clones_hook_is_removed(self):
        write_json(os.path.join(self.personal, "settings.json"),
                   {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": OLD_HOOK}]}]}})
        self.assertEqual(self.main("uninstall")[0], 0)
        self.assertEqual(hook_cmds(os.path.join(self.personal, "settings.json"), "SessionStart"), [])

    def test_no_profiles_uninstalls_claude_dir(self):
        self.layout("n0", None, data="data")
        self.assertEqual(self.main("install")[0], 0)
        self.assertEqual(self.main("uninstall")[0], 0)
        for ev in ("SessionStart", "SessionEnd"):
            self.assertEqual(hook_cmds(os.path.join(self.third, "settings.json"), ev), [])
        self.assertFalse(os.path.exists(os.path.join(self.third, "tracker", "session-rules.md")))
        for n in tracker.COMMANDS:
            self.assertFalse(os.path.exists(os.path.join(self.third, "commands", n)))
        self.assertEqual(os.listdir(self.data), [tracker.MACHINE_FILE])

    def test_a_folder_never_set_up_is_left_alone(self):
        before = snapshot(self.root)
        code, out = self.main("uninstall")
        self.assertEqual(code, 0, out)
        self.assertEqual(snapshot(self.root), before)


class SelftestBase(unittest.TestCase):
    """personal = <tmp>/.claude (TRACKER_HOME and CLAUDE_CONFIG_DIR), work = <tmp>/.claude-work."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.personal = os.path.join(self.tmp.name, ".claude")
        self.work = os.path.join(self.tmp.name, ".claude-work")
        for d in (self.personal, self.work):
            os.makedirs(d)
            self.assertTrue(inside(d, self.tmp.name))
        p = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.personal, "CLAUDE_CONFIG_DIR": self.personal})
        p.start()
        self.addCleanup(p.stop)
        self.assertTrue(inside(tracker.default_home(), self.tmp.name))
        self.assertTrue(inside(tracker.claude_dir(), self.tmp.name))
        self.mfile = os.path.join(self.personal, tracker.MACHINE_FILE)

    def fake_setup(self, folder):
        """What install writes, on every platform: the hook for this clone, the session commands and the rules."""
        exe = sys.executable
        exe = f'"{exe}"' if " " in exe else exe
        mine = tracker._repo().replace("\\", "/") + "/tracker.py"
        cmd = {"hooks": [{"type": "command", "command": f"{exe} -I -S {mine} hook"}]}
        write_json(os.path.join(folder, "settings.json"), {"hooks": {"SessionStart": [cmd], "SessionEnd": [cmd]}})
        for n in tracker.COMMANDS:
            write_text(os.path.join(folder, "commands", n), f"run python {mine} status\n")
        write_text(os.path.join(folder, "tracker", "session-rules.md"), "rules\n")

    def selftest(self, cfg):
        if cfg != "missing":
            write_text(os.path.join(self.personal, "tracker-config.json"),
                       cfg if isinstance(cfg, str) else json.dumps(cfg, ensure_ascii=False))
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            code = tracker.cmd_selftest()
        self.assertFalse(os.path.exists(self.mfile + ".tmp"))
        return code, out.getvalue()

    def good_machine(self, **kv):
        info = {"id": MID, "label": "office laptop", "timezone": "UTC"}
        info.update(kv)
        write_json(self.mfile, info)

    def two(self, work_first=False, work_label="work"):
        p, w = {"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": work_label}
        return {"profiles": [w, p] if work_first else [p, w]}


class SelftestProfiles(SelftestBase):
    """selftest checks the hook and the session commands in each profile folder and reports profile problems."""

    def test_a_profile_not_set_up_fails(self):
        self.fake_setup(self.personal)
        code, out = self.selftest(self.two())
        self.assertTrue(any(x.startswith("FAIL  profile work: ") for x in out.splitlines()),
                        "no FAIL line for profile work")
        self.assertEqual(code, 1)

    def test_two_profiles_set_up_pass_and_show_their_counts(self):
        self.fake_setup(self.personal)
        self.fake_setup(self.work)
        write_jsonl(os.path.join(self.work, "session-events.jsonl"), [start("inst-s1", 0), end("inst-s1", 1)])
        self.good_machine()
        code, out = self.selftest(self.two())
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        for label in ("personal", "work"):
            for what in ("SessionStart hook", "SessionEnd hook", "session commands"):
                self.assertTrue(any(x.startswith(f"OK    profile {label}: {what}") for x in lines), (label, what))
        info = [x for x in lines if x.startswith("INFO  profile work: ")]
        self.assertEqual(len(info), 1, lines)
        self.assertIn(self.work, info[0])
        self.assertIn("2 event lines", info[0])

    def test_an_earlier_fail_survives_later_oks(self):
        self.fake_setup(self.personal)
        self.good_machine()
        code, out = self.selftest(self.two(work_first=True))
        self.assertEqual(code, 1)

    def test_a_missing_profile_folder_fails(self):
        self.fake_setup(self.personal)
        os.rmdir(self.work)
        code, out = self.selftest(self.two())
        self.assertIn(f"FAIL  profile work: folder {self.work} does not exist", out.splitlines())
        self.assertEqual(code, 1)

    def test_profiles_are_checked_in_config_order(self):
        self.fake_setup(self.personal)
        self.fake_setup(self.work)
        lines = self.selftest(self.two(work_first=True))[1].splitlines()
        w = [i for i, x in enumerate(lines) if "profile work:" in x]
        p = [i for i, x in enumerate(lines) if "profile personal:" in x]
        self.assertTrue(w and p)
        self.assertLess(max(w), min(p))

    def test_bad_entries_are_reported(self):
        self.fake_setup(self.personal)
        code, out = self.selftest({"profiles": [{"dir": self.personal, "label": "personal"},
                                                {"dir": "relative", "label": "x"},
                                                {"dir": self.work, "label": "Personal"}]})
        fails = [x for x in out.splitlines() if x.startswith("FAIL  ")]
        two = next(i for i, x in enumerate(fails) if "profile 2:" in x)
        three = next(i for i, x in enumerate(fails) if "profile 3:" in x)
        self.assertLess(two, three)
        self.assertEqual(code, 1)

    def test_profiles_that_is_not_a_list(self):
        self.fake_setup(self.personal)
        code, out = self.selftest({"profiles": "x"})
        lines = out.splitlines()
        self.assertTrue(any(x.startswith("FAIL  ") and '"profiles" must be a list; ignored' in x for x in lines))
        self.assertFalse([x for x in lines if x.startswith(("OK    profile ", "FAIL  profile "))])
        self.assertEqual(code, 1)

    def test_odd_values_never_raise(self):
        for v in (5, {}, [1], [{"dir": 5}], [{"dir": os.path.join(self.tmp.name, "a\u0000b"), "label": "x"}]):
            code, out = self.selftest({"profiles": v})
            self.assertIn(code, (0, 1), v)

    def test_no_profiles_prints_no_profile_line(self):
        self.fake_setup(self.personal)
        for cfg in ({"profiles": []}, {"profiles": None}, "missing"):
            if cfg == "missing":
                os.remove(os.path.join(self.personal, "tracker-config.json"))
            out = self.selftest(cfg)[1]
            self.assertNotIn("profile ", out, cfg)
            self.assertNotIn("is not in", out, cfg)

    def test_the_default_folder_left_out_is_reported(self):
        self.fake_setup(self.work)
        out = self.selftest({"profiles": [{"dir": self.work, "label": "work"}]})[1]
        self.assertIn(f'INFO  the default folder {self.personal} is not in "profiles": its sessions are not shown',
                      out.splitlines())
        out = self.selftest(self.two())[1]
        self.assertNotIn("is not in", out)

    def test_a_non_ascii_label_is_printed_unchanged(self):
        self.fake_setup(self.personal)
        self.fake_setup(self.work)
        out = self.selftest(self.two(work_label="wörk"))[1]
        self.assertTrue(any(x.startswith("OK    profile wörk: ") for x in out.splitlines()), out)

    def test_the_settings_trap_still_holds(self):
        cfg = self.two()
        cfg["areas"] = 5
        code, out = self.selftest(cfg)
        self.assertIn("tracker-config.json", out.split("settings")[-1])
        self.assertEqual(code, 1)


class SelftestMachine(SelftestBase):
    """selftest prints one machine line, before the tracker-config block, and never creates the machine file."""

    def setUp(self):
        super().setUp()
        self.fake_setup(self.personal)

    def lines(self):
        code, out = self.selftest({"ignore": []})
        return code, out.splitlines()

    def test_no_machine_file_is_info_and_is_not_created(self):
        code, lines = self.lines()
        m = [i for i, x in enumerate(lines) if "machine" in x]
        self.assertEqual(len(m), 1, lines)
        self.assertTrue(lines[m[0]].startswith("INFO  "))
        cfg = next(i for i, x in enumerate(lines) if "settings:" in x)
        self.assertLess(m[0], cfg)
        self.assertFalse(os.path.exists(self.mfile))

    def test_a_valid_file_is_ok(self):
        self.good_machine(timezone="Asia/Singapore")
        code, lines = self.lines()
        self.assertTrue(any(x.startswith("OK    ") and "office laptop" in x and "Asia/Singapore" in x
                            for x in lines), lines)
        self.assertEqual(code, 0, lines)

    def test_an_unreadable_file_fails(self):
        write_text(self.mfile, "{")
        code, lines = self.lines()
        self.assertTrue(any(x.startswith("FAIL  ") and self.mfile in x for x in lines), lines)
        self.assertEqual(code, 1)
        self.assertEqual(read_bytes(self.mfile), b"{")

    def test_bad_values_fail_with_the_fix(self):
        for kv in ({"timezone": "+08:00"}, {"label": ""}):
            self.good_machine(**kv)
            code, lines = self.lines()
            self.assertTrue(any(x.startswith("FAIL  ") and "python tracker.py machine" in x for x in lines), kv)
            self.assertEqual(code, 1)


class SelftestGolden(unittest.TestCase):
    """With no profiles and no machine file, selftest prints the baseline's lines plus at most one machine line."""

    def git(self, *a):
        return subprocess.run(["git", "-C", ROOT, *a], capture_output=True)

    def test_no_profiles_output_matches_the_baseline(self):
        base = None
        for ref in ("8a54348b714e815dcbb9823a7865ab0463c46932",):   # main before v2
            r = self.git("merge-base", "HEAD", ref)
            if r.returncode == 0:
                base = r.stdout.decode().strip()
                break
        head = self.git("rev-parse", "HEAD")
        if not base or head.returncode != 0 or head.stdout.decode().strip() == base:
            self.skipTest("no baseline to compare with")
        old = self.git("show", f"{base}:tracker.py")
        if old.returncode != 0:
            self.skipTest("baseline tracker.py not readable")
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "old"))
            data = os.path.join(tmp, "data")
            with open(os.path.join(tmp, "old", "tracker.py"), "wb") as f:
                f.write(old.stdout)
            write_json(os.path.join(data, "tracker-config.json"), {"ignore": ["x"]})
            write_jsonl(os.path.join(data, "session-events.jsonl"), [start("inst-g1", 0)])
            env = dict(os.environ, TRACKER_HOME=data, CLAUDE_CONFIG_DIR=data)
            runs = [subprocess.run([sys.executable, os.path.join(d, "tracker.py"), "selftest"], env=env,
                                   capture_output=True, text=True, encoding="utf-8")
                    for d in (os.path.join(tmp, "old"), ROOT)]
            self.assertFalse(os.path.exists(os.path.join(data, tracker.MACHINE_FILE)))
        old_lines, new_lines = (r.stdout.splitlines() for r in runs)
        for name in tracker.RETIRED:   # commands removed since the baseline
            old_lines = [x.replace(name + ", ", "") for x in old_lines]
        self.assertFalse([x for x in old_lines if "machine" in x])
        kept = [x for x in new_lines if "machine" not in x]
        self.assertEqual(kept, old_lines)
        self.assertLessEqual(len(new_lines) - len(kept), 1)
        self.assertEqual(runs[0].returncode, runs[1].returncode)


class DocsProfiles(unittest.TestCase):
    """README and CHANGELOG describe profiles, the machine file and the new commands."""

    def text(self, name):
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            return f.read()

    def section(self, text, heading):
        lines = text.splitlines()
        i = next(n for n, x in enumerate(lines) if x.startswith(heading))
        j = next((n for n in range(i + 1, len(lines)) if lines[n].startswith("## ")), len(lines))
        return "\n".join(lines[i:j])

    def test_readme(self):
        t = self.text("README.md")
        for s in ("python tracker.py machine", "python tracker.py uninstall", "install --profile", '"profiles"',
                  "tracker-machine.json"):
            self.assertIn(s, t)
        prof = self.section(t, "## Profiles")
        for s in ("CLAUDE_CONFIG_DIR", "selftest", "session-events.jsonl", "organisation-managed"):
            self.assertIn(s, prof)

    def test_changelog(self):
        t = self.text("CHANGELOG.md")
        heads = [x for x in t.splitlines() if x.startswith("## ")]
        lines = t.splitlines()
        i = lines.index("## v2.0.0 (2026-12-24)")
        j = next((n for n in range(i + 1, len(lines)) if lines[n].startswith("## v")), len(lines))
        part = "\n".join(lines[i:j])
        for s in ("machine", "uninstall", "--profile", "profiles"):
            self.assertIn(s, part)


if __name__ == "__main__":
    unittest.main()
