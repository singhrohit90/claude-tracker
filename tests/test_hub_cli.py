"""Tests for `areas --suggest` across profiles (AREA-01) and the `hub` command and readers (phase 2, plan 02-01).
Run: python -m unittest discover -s tests -p "test_hub_cli.py"

Every test works in its own temp folder: TRACKER_HOME and CLAUDE_CONFIG_DIR are patched in every test and every
subprocess, and the work-shell tests (no TRACKER_HOME) patch HOME and USERPROFILE to the temp folder and assert that
default_home() and home() are inside it before tracker code writes anything. Nothing here reads or writes the real
~/.claude or ~/.claude-work.
"""
import io
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot

MID = "a" * 32   # a machine id in test files (UUID-shaped ids are masked in tool output on this machine)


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


def ev(sid, cwd, host=""):
    e = {"event": "start", "session_id": sid, "cwd": cwd, "entrypoint": "cli"}
    return dict(e, host=host) if host else e


# ---------------------------------------------------------------- AREA-01: areas --suggest reads every profile

class AreasSuggestProfiles(unittest.TestCase):
    """`areas --suggest [--write]` from a work shell (no TRACKER_HOME, CLAUDE_CONFIG_DIR = the work folder)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.personal = os.path.join(self.tmp, ".claude")
        self.work = os.path.join(self.tmp, ".claude-work")
        for d in (self.personal, self.work):
            os.makedirs(d)
            self.assertTrue(inside(d, self.tmp))
        self.file = os.path.join(self.personal, "tracker-config.json")

    def work_shell(self):
        env = {k: v for k, v in os.environ.items() if k not in ("TRACKER_HOME", "TRACKER_BACKUP")}
        env.update(CLAUDE_CONFIG_DIR=self.work, USERPROFILE=self.tmp, HOME=self.tmp)
        return env

    def enter(self):
        p = unittest.mock.patch.dict(os.environ, self.work_shell(), clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.assertEqual(os.path.normcase(tracker.default_home()), os.path.normcase(self.personal))
        self.assertEqual(os.path.normcase(tracker.home()), os.path.normcase(self.work))

    def config(self, **kw):
        write_json(self.file, kw)

    def profiles(self, *order):
        dirs = {"personal": self.personal, "work": self.work}
        return [{"dir": dirs[n], "label": n} for n in order]

    def events(self, folder, *rows):
        write_jsonl(os.path.join(folder, "session-events.jsonl"), list(rows))

    def areas(self, file=None):
        with open(file or self.file, encoding="utf-8") as f:
            return json.load(f)["areas"]

    def run_areas(self):
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            code = tracker.cmd_areas(["--suggest", "--write"])
        return code, out.getvalue()

    def baks(self, folder):
        return [n for n in os.listdir(folder) if ".bak-" in n]

    def test_work_shell_write_covers_every_profile(self):
        hubs = [{"url": "http://office-laptop:47321"}]
        profs = self.profiles("personal", "work")
        self.config(profiles=profs, hubs=hubs, exclude_areas=["beta"])
        self.events(self.personal, ev("p1", "C:/code/alpha/one"), ev("p2", "C:/code/alpha/two"))
        self.events(self.work, ev("w1", "C:/jobs/beta/one"), ev("w2", "C:/jobs/beta/two"))
        self.enter()
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), "areas", "--suggest", "--write"],
                           env=self.work_shell(), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(self.file, encoding="utf-8") as f:
            cfg = json.load(f)
        firsts = {a["folders"][0] for a in cfg["areas"]}
        self.assertIn("C:/code/alpha", firsts, "the personal profile's sessions were not counted")
        self.assertIn("C:/jobs/beta", firsts)
        self.assertEqual(cfg["profiles"], profs)
        self.assertEqual(cfg["hubs"], hubs)
        self.assertEqual(cfg["exclude_areas"], ["beta"])
        self.assertFalse(os.path.exists(os.path.join(self.work, "tracker-config.json")))
        self.assertTrue(any(n.startswith("tracker-config.json.bak-") for n in os.listdir(self.personal)))

    def test_same_session_in_both_profiles_counts_once(self):
        self.config(profiles=self.profiles("personal", "work"))
        self.events(self.personal, ev("g1", "C:/code/gamma/one"), ev("d1", "C:/code/delta/one"))
        self.events(self.work, ev("g2", "C:/code/gamma/two"), ev("d1", "C:/code/delta/one"))
        self.enter()
        code, _ = self.run_areas()
        self.assertEqual(code, 0)
        areas = self.areas()
        self.assertEqual([a["folders"] for a in areas], [["C:/code/gamma"]])
        self.assertFalse(any("delta" in a["folders"][0] for a in areas))

    def test_missing_profile_folder_and_missing_events_add_nothing(self):
        gone = os.path.join(self.tmp, ".claude-gone")
        self.config(profiles=self.profiles("personal", "work") + [{"dir": gone, "label": "old"}])
        self.events(self.personal, ev("p1", "C:/code/alpha/one"), ev("p2", "C:/code/alpha/two"))
        self.enter()
        code, _ = self.run_areas()
        self.assertEqual(code, 0)
        self.assertEqual([a["folders"] for a in self.areas()], [["C:/code/alpha"]])
        self.assertFalse(os.path.exists(gone))

    def test_write_is_atomic(self):
        """review-1 #1: --write goes through a temp file and os.replace, so a reader (the push's exclude_areas)
        never sees the config blank or half-written; when the replace fails the old file is untouched."""
        self.config(profiles=self.profiles("personal"), exclude_areas=["alpha"],
                    hubs=[{"url": "http://office-laptop:47321"}])
        before = read_bytes(self.file)
        self.events(self.personal, ev("p1", "C:/code/alpha/one"), ev("p2", "C:/code/alpha/two"))
        self.enter()
        code, out = self.run_areas()   # first a write that works, so the second one has something to change
        self.assertEqual(code, 0, out)
        self.assertNotEqual(read_bytes(self.file), before)
        self.config(profiles=self.profiles("personal"), exclude_areas=["alpha"],
                    hubs=[{"url": "http://office-laptop:47321"}])
        with unittest.mock.patch.object(os, "replace", side_effect=OSError("disk full")):
            code, out = self.run_areas()
        self.assertEqual(read_bytes(self.file), before)
        self.assertNotEqual(code, 0)
        self.assertNotIn("Wrote", out)
        self.assertEqual([n for n in os.listdir(self.personal) if n.endswith(".tmp")], [])

    def test_no_events_anywhere_writes_nothing(self):
        self.config(profiles=self.profiles("personal", "work"))
        before = read_bytes(self.file)
        self.enter()
        code, text = self.run_areas()
        self.assertEqual(code, 0)
        self.assertIn("No folder has 2 or more", text)
        self.assertEqual(read_bytes(self.file), before)
        self.assertEqual(self.baks(self.personal), [])

    def test_no_profiles_reads_and_writes_only_the_work_folder(self):
        self.config(ignore=[])
        before = read_bytes(self.file)
        self.events(self.personal, ev("p1", "C:/code/alpha/one"), ev("p2", "C:/code/alpha/two"))
        self.events(self.work, ev("w1", "C:/jobs/beta/one"), ev("w2", "C:/jobs/beta/two"))
        self.enter()
        code, _ = self.run_areas()
        self.assertEqual(code, 0)
        self.assertEqual([a["folders"] for a in self.areas(os.path.join(self.work, "tracker-config.json"))],
                         [["C:/jobs/beta"]])
        self.assertEqual(read_bytes(self.file), before)
        self.assertEqual(self.baks(self.personal), [])

    def test_equal_counts_come_in_profiles_order_then_wsl(self):
        root = os.path.join(self.tmp, "wslroot")
        write_json(os.path.join(self.personal, "tracker-wsl.json"), {"distro": "D", "user": "u", "root": root})
        self.events(os.path.join(root, "home", "u", ".claude"), ev("x1", "/home/u/src/p"), ev("x2", "/home/u/src/q"))
        self.events(self.personal, ev("p1", "C:/code/alpha/one"), ev("p2", "C:/code/alpha/two"))
        self.events(self.work, ev("w1", "C:/jobs/beta/one"), ev("w2", "C:/jobs/beta/two"))
        self.config(profiles=self.profiles("personal", "work"))
        self.enter()
        code, _ = self.run_areas()
        self.assertEqual(code, 0)
        areas = self.areas()
        self.assertEqual([a["name"] for a in areas], ["alpha", "beta", "src"])
        self.assertEqual(areas[2]["env"], "wsl")
        self.config(profiles=self.profiles("work", "personal"))
        code, _ = self.run_areas()
        self.assertEqual(code, 0)
        self.assertEqual([a["name"] for a in self.areas()], ["beta", "alpha", "src"])


# ---------------------------------------------------------------- PUSH-01: hub readers and the hub command

A = "http://office-laptop:47321"
B = "http://office-laptop:47322"   # same host, another port
TA = "tok-alpha-0001"              # mask ****0001
TB = "tok-beta-0002"               # mask ****0002
SHORT = "abc1234"                  # 7 characters: mask ****
CRED = "http://" + "u:p" + "@x"    # a URL with a user name and password, built from parts
MUST = 'must be {"url": "http://<host>:<port>"}'
TOKEN_MSG = "The token must be 1 to 512 visible ASCII characters (no spaces)."


class HubUrl(unittest.TestCase):
    """hub_url, hub_host, valid_token, mask_token and the constants: pure functions, no files."""

    def test_normalises_and_is_idempotent(self):
        for raw, want in (("HTTP://Office-Laptop:47321/", A),
                          ("https://hub.example/tracker/", "https://hub.example/tracker"),
                          ("  http://127.0.0.1:8080  ", "http://127.0.0.1:8080"),
                          ("http://[::1]:47321", "http://[::1]:47321")):
            self.assertEqual(tracker.hub_url(raw), want, raw)
            self.assertEqual(tracker.hub_url(tracker.hub_url(raw)), want, raw)

    def test_rejects_every_other_shape_without_raising(self):
        for raw in ("file:///C:/x", "ftp://x", CRED, "http://x/?a=1", "http://x/#top", "http://x/?",
                    "office-laptop:47321", "", "   ", None, 5, "http://", "http:///x", "http://x:99999",
                    "http://x:port", "http://of fice", "http://x\t/", "http://x\n/y", "http://[::1"):
            self.assertIsNone(tracker.hub_url(raw), repr(raw))
        self.assertEqual(tracker.hub_url("http://x\n"), "http://x")   # a trailing one is removed by strip()

    def test_hub_host(self):
        self.assertEqual(tracker.hub_host(A), "office-laptop")
        self.assertEqual(tracker.hub_host("https://hub.example/tracker"), "hub.example")
        self.assertEqual(tracker.hub_host("http://[::1]:47321"), "::1")

    def test_valid_token(self):
        for s in ("a", "!", "~", "x" * 512, TA):
            self.assertTrue(tracker.valid_token(s), repr(s))
        for s in ("", "x" * 513, "a b", "a\tb", "a\r\nb", "t\u00f6k", None, 5, b"abc"):
            self.assertFalse(tracker.valid_token(s), repr(s))

    def test_mask_token(self):
        self.assertEqual(tracker.mask_token("abcdefgh"), "****efgh")
        self.assertEqual(tracker.mask_token(SHORT), "****")
        self.assertEqual(tracker.mask_token(""), "****")
        self.assertEqual(tracker.mask_token("y" * 511 + "z"), "****yyyz")

    def test_constants(self):
        self.assertEqual(tracker.HUB_TOKEN_MAX, 512)
        self.assertEqual(tracker.HUB_USAGE,
                         "usage: python tracker.py hub [--add <url> --token <token> | --remove <url>]")


class HubHome(unittest.TestCase):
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
        self.cfile = os.path.join(self.home, "tracker-config.json")

    def run_cli(self, *a):
        return subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), *a], env=self.env,
                              capture_output=True, text=True, encoding="utf-8")

    def call(self, *argv):
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            code = tracker.main(list(argv))
        return code, out.getvalue()

    def machine(self, **extra):
        write_json(self.mfile, dict({"id": MID, "label": "office laptop", "timezone": "UTC"}, **extra))

    def config(self, obj):
        write_json(self.cfile, obj)

    def files(self):
        return sorted(os.listdir(self.home))

    def state(self):
        """Every file in home with its bytes: equal before and after means nothing was written or created."""
        return {n: read_bytes(os.path.join(self.home, n)) for n in self.files()}

    def read(self, file):
        with open(file, encoding="utf-8") as f:
            return json.load(f)

    def baks(self):
        return [n for n in self.files() if n.startswith("tracker-config.json.bak-")]


class HubConfig(HubHome):
    """hubs_config, hub_tokens and hub_list: the readers 02-05 uses; they never create or write a file."""

    def test_hubs_config_empty_and_wrong_shapes(self):
        for cfg in ({}, {"hubs": None}, {"hubs": []}, [1]):
            self.assertEqual(tracker.hubs_config(cfg), ([], []), repr(cfg))
        self.assertEqual(tracker.hubs_config({"hubs": "x"}), ([], ['"hubs" must be a list; ignored']))

    def test_hubs_config_entries(self):
        cfg = {"hubs": [{"url": "HTTP://Office-Laptop:47321/"}, "http://b:2", {"url": 5}, {"x": 1},
                        {"url": "ftp://c"}, {"url": A}, {"url": "http://d:4"}]}
        self.assertEqual(tracker.hubs_config(cfg), (
            [A, "http://d:4"],
            ["hub 2: " + MUST, "hub 3: " + MUST, "hub 4: " + MUST,
             "hub 5: not an http:// or https:// address: ftp://c", "hub 6: " + A + " is listed twice"]))

    def test_hubs_config_reads_the_shared_config(self):
        self.config({"hubs": [{"url": A}]})
        self.assertEqual(tracker.hubs_config(), ([A], []))
        write_text(self.cfile, "{bad")
        self.assertEqual(tracker.hubs_config(), ([], []))

    def test_hub_tokens(self):
        self.assertEqual(tracker.hub_tokens(), {})
        self.assertFalse(os.path.exists(self.mfile))
        write_text(self.mfile, "{")
        self.assertEqual(tracker.hub_tokens(), {})
        for bad in ("x", [1]):
            self.machine(hub_tokens=bad)
            self.assertEqual(tracker.hub_tokens(), {})
        self.machine(hub_tokens={"HTTP://Office-Laptop:47321/": TA, "ftp://x": TA, "http://b:2": "has space",
                                 "http://c:3": 5, "http://d:4": TB})
        self.assertEqual(tracker.hub_tokens(), {A: TA, "http://d:4": TB})

    def test_hub_list(self):
        self.config({"hubs": [{"url": A}, {"url": B}]})
        self.machine(hub_tokens={A: TA})
        self.assertEqual(tracker.hub_list(), [{"url": A, "host": "office-laptop", "token": TA},
                                              {"url": B, "host": "office-laptop", "token": None}])
        self.config({"hubs": [{"url": B}, {"url": A}]})
        self.assertEqual(tracker.hub_list(), [{"url": B, "host": "office-laptop", "token": None},
                                              {"url": A, "host": "office-laptop", "token": TA}])
        write_text(self.mfile, "{")
        self.assertEqual([h["token"] for h in tracker.hub_list()], [None, None])
        self.assertEqual(tracker.hub_list({"hubs": [{"url": B}]}),
                         [{"url": B, "host": "office-laptop", "token": None}])

    def test_hub_list_without_hubs_reads_the_machine_file(self):
        self.config({"areas": []})
        m = unittest.mock.Mock(return_value=({"id": MID, "hub_tokens": {A: TA}}, ""))
        with unittest.mock.patch.object(tracker, "read_machine", m):
            self.assertEqual(tracker.hub_list(), [])
        m.assert_called()


class HubCommand(HubHome):
    """python tracker.py hub [--add <url> --token <token> | --remove <url>] (D-03..D-09)."""

    def test_add_list_remove_end_to_end(self):
        r = self.run_cli("hub")
        self.assertEqual(r.returncode, 0, "tracker.py hub did not exit 0")
        self.assertIn("No hubs configured", r.stdout)
        r = self.run_cli("hub", "--add", "HTTP://Office-Laptop:47321/", "--token", TA)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": A}])
        self.assertEqual(self.read(self.cfile), {})
        info = self.read(self.mfile)
        self.assertEqual(info["hub_tokens"], {A: TA})
        self.assertRegex(info["id"], "^[0-9a-f]{32}$")
        self.assertIn("label", info)
        self.assertIn("timezone", info)
        self.assertIn("Added " + A, r.stdout)
        self.assertIn("****0001", r.stdout)
        self.assertNotIn(TA, r.stdout)
        with open(self.cfile, encoding="utf-8") as f:
            self.assertNotIn(TA, f.read())
        r = self.run_cli("hub")
        self.assertIn(A + "  token ****0001", r.stdout.splitlines())
        self.assertNotIn(TA, r.stdout)
        self.assertEqual(tracker.hub_list(), [{"url": A, "host": "office-laptop", "token": TA}])
        r = self.run_cli("hub", "--remove", A)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.read(self.mfile)["hubs"], [])
        self.assertEqual(self.read(self.cfile), {})
        after = self.read(self.mfile)
        self.assertFalse(any(tracker.hub_url(k) == A for k in after.get("hub_tokens", {})))
        self.assertEqual([after[k] for k in ("id", "label", "timezone")],
                         [info[k] for k in ("id", "label", "timezone")])
        self.assertIn("No hubs configured", self.run_cli("hub").stdout)

    # ---- list

    def test_list_shows_masked_tokens_problems_and_orphan_tokens(self):
        self.config({"hubs": [{"url": A}, {"url": B}, "http://bare:1", {"url": "ftp://c"}]})
        self.machine(hub_tokens={A: TA, "http://z:9": TB})
        code, text = self.call("hub")
        self.assertEqual(code, 0)
        want = [A + "  token ****0001", B + "  no token", "skipped: hub 3: " + MUST,
                "skipped: hub 4: not an http:// or https:// address: ftp://c",
                "token without a hub in tracker-config.json: http://z:9 (remove it with: python tracker.py hub "
                "--remove http://z:9)"]
        lines = text.splitlines()
        self.assertEqual([l for l in lines if l in want], want)
        self.assertNotIn(TA, text)
        self.assertNotIn(TB, text)

    def test_list_short_token_shows_only_stars(self):
        self.config({"hubs": [{"url": A}]})
        self.machine(hub_tokens={A: SHORT})
        code, text = self.call("hub")
        self.assertEqual(code, 0)
        self.assertIn(A + "  token ****", text.splitlines())
        self.assertNotIn(SHORT, text)

    def test_list_without_machine_file_creates_none(self):
        self.config({"hubs": [{"url": A}, {"url": B}]})
        code, text = self.call("hub")
        self.assertEqual(code, 0)
        self.assertIn(A + "  no token", text.splitlines())
        self.assertIn(B + "  no token", text.splitlines())
        self.assertFalse(os.path.exists(self.mfile))

    def test_list_with_unreadable_machine_file(self):
        self.config({"hubs": [{"url": A}]})
        write_text(self.mfile, "{")
        before = read_bytes(self.mfile)
        code, text = self.call("hub")
        self.assertEqual(code, 0)
        self.assertTrue(any(l.startswith("Cannot read") and self.mfile in l for l in text.splitlines()), text)
        self.assertEqual(read_bytes(self.mfile), before)

    def test_list_with_bad_config(self):
        write_text(self.cfile, "{bad")
        code, text = self.call("hub")
        self.assertEqual(code, 0)
        self.assertIn("not valid JSON", text)
        self.assertIn("No hubs configured", text)

    # ---- usage and refusals: nothing is written

    def refused(self, argv, code, *texts):
        before = self.state()
        got, text = self.call("hub", *argv)
        self.assertEqual(got, code, f"{argv}: {text}")
        for t in texts:
            self.assertIn(t, text, argv)
        self.assertEqual(self.state(), before, argv)
        self.assertFalse(os.path.exists(self.mfile), argv)
        return text

    def test_bad_arguments_print_the_usage(self):
        for argv in (["--add", A], ["--token", TA], ["--add", A, "--token", TA, "--remove", A], ["--remove"],
                     ["--add"], ["--add", A, "--add", B, "--token", TA], ["--bogus"], ["list"]):
            self.refused(argv, 2, tracker.HUB_USAGE)

    def test_bad_url_and_bad_token_are_refused(self):
        self.config({"hubs": []})
        for url in ("ftp://x", "office-laptop:47321", CRED):
            self.refused(["--add", url, "--token", TA], 2, "http://", "https://")
        for tok in ("a b", "", "x" * 513, "t\u00f6k", "a\r\nb"):
            text = self.refused(["--add", A, "--token", tok], 2)
            self.assertEqual(text.strip(), TOKEN_MSG)
        self.refused(["--remove", "ftp://x"], 2)

    def test_a_config_that_does_not_parse_is_refused(self):
        for bad in ("{bad", "[1]"):
            write_text(self.cfile, bad)
            self.refused(["--add", A, "--token", TA], 1, "not valid JSON")
            self.refused(["--remove", A], 1, "not valid JSON")

    # ---- add

    def test_add_accepts_an_empty_object_config(self):
        self.config({})
        before = read_bytes(self.cfile)
        code, _ = self.call("hub", "--add", A, "--token", TA)
        self.assertEqual(code, 0)
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": A}])
        self.assertEqual(read_bytes(self.cfile), before)

    def test_add_creates_the_machine_file(self):
        code, _ = self.call("hub", "--add", A, "--token", TA)
        self.assertEqual(code, 0)
        info = self.read(self.mfile)
        self.assertRegex(info["id"], "^[0-9a-f]{32}$")
        self.assertTrue(info["label"])
        self.assertTrue(info["timezone"])
        self.assertEqual(info["hub_tokens"], {A: TA})

    def test_add_keeps_every_other_machine_key_and_its_order(self):
        self.machine(x2=1, hub_tokens={B: TB})
        code, _ = self.call("hub", "--add", A, "--token", TA)
        self.assertEqual(code, 0)
        info = self.read(self.mfile)
        self.assertEqual(list(info), ["id", "label", "timezone", "x2", "hub_tokens", "hubs"])
        self.assertEqual((info["id"], info["label"], info["timezone"], info["x2"]), (MID, "office laptop", "UTC", 1))
        self.assertEqual(info["hub_tokens"], {B: TB, A: TA})

    def test_add_keeps_every_other_config_entry_and_key(self):
        old = {"areas": [{"name": "w", "env": "windows", "folders": ["C:/w"]}], "ignore": ["x"],
               "exclude_areas": ["w"], "hubs": [{"url": B, "note": "keep"}, "junk"]}
        self.config(old)
        before = read_bytes(self.cfile)
        code, _ = self.call("hub", "--add", A, "--token", TA)
        self.assertEqual(code, 0)
        new = self.read(self.cfile)
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": B, "note": "keep"}, "junk", {"url": A}])
        self.assertEqual(new, {k: v for k, v in old.items() if k != "hubs"})
        self.assertEqual(len(self.baks()), 1)
        self.assertEqual(read_bytes(os.path.join(self.home, self.baks()[0])), before)

    def test_add_replaces_a_hubs_value_that_is_not_a_list(self):
        self.config({"hubs": 5})
        self.assertEqual(self.call("hub", "--add", A, "--token", TA)[0], 0)
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": A}])
        self.assertNotIn("hubs", self.read(self.cfile))

    def test_add_converts_a_bare_string_entry_in_place(self):
        self.config({"hubs": ["HTTP://Office-Laptop:47321"]})
        self.assertEqual(self.call("hub", "--add", A, "--token", TA)[0], 0)
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": A}])
        self.assertNotIn("hubs", self.read(self.cfile))

    # ---- idempotency

    def test_a_second_identical_add_writes_nothing(self):
        self.assertEqual(self.call("hub", "--add", A, "--token", TA)[0], 0)
        before = self.state()
        code, text = self.call("hub", "--add", A, "--token", TA)
        self.assertEqual(code, 0)
        self.assertIn("Already configured: " + A, text)
        self.assertEqual(self.state(), before)

    def test_a_new_token_for_the_same_url_replaces_the_old_one(self):
        self.assertEqual(self.call("hub", "--add", A, "--token", TA)[0], 0)
        cfg_before = read_bytes(self.cfile)
        code, text = self.call("hub", "--add", "HTTP://OFFICE-LAPTOP:47321/", "--token", TB)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": A}])
        self.assertEqual(read_bytes(self.cfile), cfg_before)
        self.assertEqual(self.read(self.mfile)["hub_tokens"], {A: TB})

    def test_add_collapses_hand_written_keys_for_one_url(self):
        self.config({"hubs": [{"url": A}]})
        self.machine(hub_tokens={"HTTP://Office-Laptop:47321/": TA})
        self.assertEqual(self.call("hub", "--add", A, "--token", TB)[0], 0)
        self.assertEqual(self.read(self.mfile)["hub_tokens"], {A: TB})

    def test_a_second_remove_writes_nothing(self):
        self.assertEqual(self.call("hub", "--add", A, "--token", TA)[0], 0)
        self.assertEqual(self.call("hub", "--remove", A)[0], 0)
        before = self.state()
        code, text = self.call("hub", "--remove", A)
        self.assertEqual(code, 0)
        self.assertIn("Not configured: " + A, text)
        self.assertEqual(self.state(), before)

    # ---- remove

    def test_remove_drops_every_spelling_and_keeps_the_rest(self):
        self.config({"hubs": [{"url": A}, "http://office-laptop:47321/", {"url": B}]})
        self.machine(hub_tokens={A: TA, B: TB})
        code, text = self.call("hub", "--remove", A)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": B}])
        info = self.read(self.mfile)
        self.assertEqual(info["hub_tokens"], {B: TB})
        self.assertEqual((info["id"], info["label"], info["timezone"]), (MID, "office laptop", "UTC"))
        lines = text.splitlines()
        self.assertFalse(any(self.cfile in l for l in lines), text)
        self.assertTrue(any(self.mfile in l for l in lines), text)
        self.assertNotIn(TA, text)

    def test_remove_only_a_token(self):
        self.config({"hubs": []})
        self.machine(hub_tokens={A: TA})
        before = read_bytes(self.cfile)
        self.assertEqual(self.call("hub", "--remove", A)[0], 0)
        self.assertEqual(self.read(self.mfile)["hub_tokens"], {})
        self.assertEqual(self.read(self.mfile)["hubs"], [])
        self.assertEqual(self.read(self.cfile), {})
        self.assertEqual(len(self.baks()), 1)
        self.assertEqual(read_bytes(os.path.join(self.home, self.baks()[0])), before)

    def test_remove_only_a_hub_entry_moves_it_first(self):
        self.config({"hubs": [{"url": A}]})
        self.assertEqual(self.call("hub", "--remove", A)[0], 0)
        self.assertEqual(self.read(self.mfile)["hubs"], [])

    def test_remove_with_unreadable_machine_file(self):
        self.config({"hubs": [{"url": A}]})
        write_text(self.mfile, "{")
        before = read_bytes(self.mfile)
        code, text = self.call("hub", "--remove", A)
        self.assertEqual(code, 1)
        self.assertEqual(self.read(self.cfile)["hubs"], [{"url": A}])
        self.assertTrue(any("Cannot read" in l and self.mfile in l for l in text.splitlines()), text)
        self.assertEqual(read_bytes(self.mfile), before)

    # ---- machine file safety

    def test_machine_label_keeps_the_tokens_and_no_output_shows_one(self):
        self.assertEqual(self.call("hub", "--add", A, "--token", TA)[0], 0)
        code, text = self.call("machine", "--label", "work laptop")
        self.assertEqual(code, 0)
        info = self.read(self.mfile)
        self.assertEqual(info["hub_tokens"], {A: TA})
        self.assertEqual(info["label"], "work laptop")
        self.assertNotIn(TA, text)
        self.assertNotIn(TA, self.call("machine")[1])
        self.assertNotIn(TA, self.call("hub", "--remove", A)[1])

    def test_add_with_unreadable_machine_file_writes_nothing(self):
        self.config({"hubs": []})
        write_text(self.mfile, "{")
        before = self.state()
        code, text = self.call("hub", "--add", A, "--token", TA)
        self.assertEqual(code, 1)
        self.assertTrue(any("Cannot read" in l and self.mfile in l for l in text.splitlines()), text)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.baks(), [])

    def test_a_non_ascii_config_stays_readable(self):
        with open(self.cfile, "w", encoding="utf-8") as f:
            json.dump({"areas": [{"name": "w\u00f6rk", "env": "windows", "folders": ["C:/w\u00f6rk"]}]}, f,
                      ensure_ascii=False)
        self.assertEqual(self.call("hub", "--add", A, "--token", TA)[0], 0)
        self.assertEqual(self.call("hub", "--remove", A)[0], 0)
        cfg = tracker.read_config()
        self.assertEqual(cfg["areas"][0]["name"], "w\u00f6rk")
        self.assertNotIn("hubs", cfg)
        self.assertEqual(self.read(self.mfile)["hubs"], [])

    def test_importing_tracker_loads_no_other_tracker_module(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import tracker; "
                "print(' '.join(sorted(m for m in sys.modules if m.startswith('tracker_'))))")
        r = subprocess.run([sys.executable, "-c", code, ROOT], env=self.env, capture_output=True, text=True,
                           encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "")

    @unittest.skipIf(os.name == "nt", "file modes are POSIX only")
    def test_machine_file_is_private_on_posix(self):
        self.assertEqual(self.call("hub", "--add", A, "--token", TA)[0], 0)
        self.assertEqual(stat.S_IMODE(os.stat(self.mfile).st_mode), 0o600)
        self.assertEqual(self.call("machine", "--label", "work laptop")[0], 0)
        self.assertEqual(stat.S_IMODE(os.stat(self.mfile).st_mode), 0o600)

    def test_a_failed_replace_writes_nothing_and_leaves_no_temp(self):
        self.config({"hubs": []})
        self.machine()
        before = self.state()
        with unittest.mock.patch("os.replace", side_effect=OSError("disk full")):
            code, text = self.call("hub", "--add", A, "--token", TA)
        self.assertEqual(code, 1)
        self.assertIn("Cannot write", text)
        self.assertEqual(self.state(), before)
        self.assertFalse(any(n.endswith(".tmp") for n in self.files()))

    def test_two_adds_at_once_leave_valid_files(self):
        self.config({})
        self.machine()
        codes = []
        with unittest.mock.patch("sys.stdout", io.StringIO()):
            ts = [threading.Thread(target=lambda a: codes.append(tracker.cmd_hub(a)), args=(a,))
                  for a in (["--add", A, "--token", TA], ["--add", B, "--token", TB])]
            for t in ts:
                t.start()
            for t in ts:
                t.join(30)
        self.assertEqual(len(codes), 2)
        for c in codes:
            self.assertIn(c, (0, 1))
        cfg, info = self.read(self.cfile), self.read(self.mfile)
        self.assertIsInstance(cfg, dict)
        self.assertEqual((info["id"], info["label"], info["timezone"]), (MID, "office laptop", "UTC"))
        for h in info.get("hubs", []):
            self.assertIn(h, ({"url": A}, {"url": B}))
        self.assertFalse(any(n.endswith(".tmp") for n in self.files()))
        tracker.hub_list()

    def test_no_hub_path_opens_a_connection(self):
        with unittest.mock.patch.object(socket.socket, "connect", side_effect=AssertionError) as c, \
                unittest.mock.patch.object(urllib.request.OpenerDirector, "open", side_effect=AssertionError) as o:
            self.assertEqual(self.call("hub")[0], 0)
            self.assertEqual(self.call("hub", "--add", A, "--token", TA)[0], 0)
            self.assertEqual(self.call("hub")[0], 0)
            tracker.hubs_config()
            tracker.hub_tokens()
            tracker.hub_list()
            self.assertEqual(self.call("hub", "--remove", A)[0], 0)
        c.assert_not_called()
        o.assert_not_called()

    def test_usage_text_names_the_hub_command(self):
        r = self.run_cli("nosuch")
        self.assertEqual(r.returncode, 2)
        self.assertIn("python tracker.py hub", r.stdout)
        self.assertIn("no network unless you configure a hub", " ".join(r.stdout.split()).lower())


# ---------------------------------------------------------------- D-26: README and CHANGELOG

def flat(s):
    return " ".join(s.split())


class DocsHubs(unittest.TestCase):
    """README "Hubs (v2)", the changed network promise, and CHANGELOG's Unreleased entry for the phase."""

    def read(self, name):
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            return f.read()

    def section(self, text, heading):
        lines = text.splitlines()
        self.assertTrue(any(line.startswith(heading) for line in lines), heading + " missing")
        start = next(i for i, line in enumerate(lines) if line.startswith(heading))
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
        return "\n".join(lines[start:end])

    def test_readme_hubs_section(self):
        s = flat(self.section(self.read("README.md"), "## Hubs (v2)"))
        for want in ("python tracker.py hub --add", "--token", "python tracker.py hub --remove", "python tracker.py hub",
                     '"hubs"', '"hub_tokens"', "tracker-machine.json", '"exclude_areas"', "Sync now", "heartbeat",
                     "no token", "Restart server", "https://", "session names, folders and resume commands",
                     # review-1 docs: the exact error and log texts the code uses
                     "tracker-config.json cannot be read, so exclude_areas cannot be applied", "token not sendable",
                     "snapshot failed, see tracker.log", "push: <host>: <error>[: <detail>]",
                     "push: snapshot failed: <repr>", "no answer within 12 s", "WSL box ticked"):
            self.assertIn(want, s)
        import tracker_push
        import tracker_snapshot
        self.assertEqual(tracker_snapshot._CONFIG_PROBLEM,
                         "tracker-config.json cannot be read, so exclude_areas cannot be applied")
        self.assertEqual(tracker_push._BUILD_FAILED, "snapshot failed, see tracker.log")
        self.assertEqual(f"{tracker_push.SYNC_WAIT:g}", "12")

    def test_readme_promise_and_links(self):
        text = self.read("README.md")
        self.assertIn("no network unless you configure a hub", flat(text).lower())
        for want in ("(#hubs-v2)", "tracker_push.py", "tracker_snapshot.py"):
            self.assertIn(want, text)
        self.assertIn("tracker_push.post", flat(self.section(text, "## Develop")))

    def test_changelog(self):
        text = self.read("CHANGELOG.md")
        lines = text.splitlines()
        self.assertEqual(next(l for l in lines if l.startswith("## ")), "## Unreleased")
        s = self.section(text, "## Unreleased")
        s = flat(s.split("\n## v")[0])
        for want in ("python tracker.py hub", "exclude_areas", "Sync now", "heartbeat", "areas --suggest",
                     "machine", "uninstall", "--profile", "profiles"):
            self.assertIn(want, s)


if __name__ == "__main__":
    unittest.main()
