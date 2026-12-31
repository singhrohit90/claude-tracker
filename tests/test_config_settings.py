"""Tests for plan 05.1-03 (NOTE-01, NOTE-02, NOTE-03, CFG-01, CFG-02, CFG-03): the tracker.py config core.
That is config_state, set_config_key and the D-40 refusal of hubs and profiles, the validators and their selftest
lines, the defaults file, notify_kinds, notify_mute, notify_wanted, tracker._prev, set_notify_mute, reset_config with
the one-time move first, and the config lock.
Run: python -m unittest discover -s tests -p "test_config_settings.py"

Every test works in its own temp TRACKER_HOME, with HOME and USERPROFILE at the temp root and CLAUDE_CONFIG_DIR and
TRACKER_BACKUP removed; the files it touches are asserted to lie in there. CONFIG_DEFAULT_FILE is patched only to
temp paths (the repo copy is never edited). tracker's module state (with _prev) is saved and restored. No port is
opened, no server is started and subprocess.run is refused. Tokens are never put into a failure message. Every
message text is written out here; none is read from tracker.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import builtins
import copy
import datetime as dt
import io
import json
import os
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
import tracker_snapshot as ts  # noqa: E402
import tracker_web  # noqa: E402

HOST = "office-laptop"
MID = "a" * 32
HUB = "http://home-desktop:47999"
HUB2 = "http://office-laptop:47999"
HUB3 = "http://home-desktop:48000"
TOK = "tok-alpha-0001"
TOK2 = "tok-beta-0002"
SID1 = "11111111-1111-4111-8111-111111111111"
SID2 = "22222222-2222-4222-8222-222222222222"
SID3 = "33333333-3333-4333-8333-333333333333"
ROW = "44444444-4444-4444-8444-444444444444"
LIVE = "55555555-5555-4555-8555-555555555555"
FIRST = "66666666-6666-4666-8666-666666666666"
AFTER = "77777777-7777-4777-8777-777777777777"

KEYS = ["notify", "notify_after", "notify_kinds", "notify_mute", "areas", "exclude_areas", "ignore", "ask_patterns",
        "ask_paragraphs", "diff"]
DEFAULTS = {"notify": True, "notify_after": 5, "notify_kinds": {"prompt": True, "question": True},
            "notify_mute": {"areas": [], "sessions": []}, "ask_patterns": ["default"], "ask_paragraphs": 1}
AREAS = [{"name": "alpha", "env": "windows", "folders": ["C:/code/alpha"]},
         {"name": "Büro", "env": "wsl", "folders": ["~/buero"]}]
OLD = {"areas": AREAS, "ignore": ["C:/skip"], "notify_after": 5, "x_custom": [1, {"y": "z"}]}   # before this phase
UNMOVED = {"hubs": [{"url": HUB}], **OLD}   # the same config before the one-time move
MARK = "ZQ<b>9"

RULE = {
    "notify": "notify must be true or false",
    "notify_after": "notify_after must be a number from 0 to 3600",
    "notify_kinds": 'notify_kinds must be an object with only "prompt" and "question", each true or false',
    "notify_mute": ('notify_mute must be an object with only "areas" (a list of {"env": "windows" or "wsl", '
                    '"name": text}) and "sessions" (a list of at most 500 session ids)'),
    "areas": 'areas must be a list of {"name": text, "env": "windows" or "wsl", "folders": a list of folder texts}',
    "exclude_areas": "exclude_areas must be a list of names of areas in areas",
    "ignore": "ignore must be a list of texts",
    "ask_patterns": 'ask_patterns must be a list of regular expressions that compile, or "default"',
    "ask_paragraphs": "ask_paragraphs must be a whole number from 1 to 5",
    "diff": 'diff must be an object whose "command" is a text with only letters, digits, spaces and _ . : / -',
}
AREAS_EXCLUDE = ("areas would no longer hold every area exclude_areas names, so sending to hubs would stop; change "
                 "exclude_areas first")
PROBLEM_END = "Saves are refused until it is fixed; Reset to last or Reset to default replaces it."
BROKEN = ("tracker-config.json is not valid, so nothing was saved. Fix the file, or use Reset to last or Reset to "
          "default.")
NAME_BAD = "The setting name must be a non-empty text; nothing saved."
ARGS_BAD = "Give a value or remove, not both; nothing saved."


def KEPT(key):
    return f"{key} is kept in tracker-machine.json; change it under Connections; nothing saved."


MUTE_BAD = "Name one session or one project, and muted true or false; nothing saved."
MUTE_STORED_BAD = ("notify_mute in tracker-config.json is not valid, so nothing was saved. Fix it on the Settings "
                   "screen, or use a Reset.")
MUTE_FULL = "notify_mute can hold at most 500 sessions; unmute one first; nothing saved."
S_MUTED = "Session muted: no notifications for it."
S_UNMUTED = "Session unmuted."
S_ALREADY = "Session already muted; nothing changed."
S_NOT = "Session not muted; nothing changed."
P_MUTED = "Project muted: no notifications for its sessions."
P_UNMUTED = "Project unmuted."
P_ALREADY = "Project already muted; nothing changed."
P_NOT = "Project not muted; nothing changed."
RESET_BAD_TO = 'Reset needs "last" or "default"; nothing changed.'
RESET_NO_LAST = "There is no last backup (tracker-config.json.last) yet; nothing changed."
RESET_LAST_DONE = "Restored the last settings. Reset to last again undoes this."
RESET_DEFAULT_DONE = "Replaced the settings with the defaults. Reset to last undoes this."
RESET_SAME = "The settings already are the defaults; nothing changed."
STOP = "Reset to default stopped, so the hub link and the work profiles are not lost: "
STILL = "tracker-config.json still holds them and tracker-machine.json does not."
DEF_MISSING = "tracker-config.default.json is missing beside tracker.py"
DEF_PARSE = "tracker-config.default.json does not parse"
DEF_OBJECT = "tracker-config.default.json is not a JSON object"
DEF_VALUE = "tracker-config.default.json holds a value its key does not allow"


def write_json(file, obj):
    with open(file, "w", encoding="utf-8", newline="") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)


def read_bytes(file):
    with open(file, "rb") as f:
        return f.read()


def write_bytes(file, data):
    with open(file, "wb") as f:
        f.write(data)


def defaults_text():
    return (json.dumps(DEFAULTS, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


AREAS_CLEAN = tracker_web.areas({"areas": AREAS})


def prompt(**kw):
    """An entry shaped like needs_you() output for a permission prompt ("episode" None)."""
    return dict({"pid": 4242, "host": "", "cwd": "C:/code/alpha/app", "since": 1800000000.0, "name": "app",
                 "why": "waiting for you", "episode": None}, **kw)


def question(**kw):
    """The same for a reply that asks something (an "episode" text)."""
    return prompt(**dict({"why": "asks: Ready to merge?", "episode": "asks: Ready to merge?"}, **kw))


# Copied from tests/test_profiles.py (T0, MS, at, start, end, write_jsonl, _STATE, isolate_state) with _prev added.
T0 = dt.datetime(2026, 11, 29, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
MS = int(T0.timestamp() * 1000)


def at(minutes):
    return (T0 + dt.timedelta(minutes=minutes)).isoformat()


def start(sid, m, pid=100, source="startup", cwd=r"C:\p", entry="cli"):
    return {"at": at(m), "event": "start", "session_id": sid, "source": source, "cwd": cwd,
            "pid": pid, "entrypoint": entry}


def end(sid, m, reason="prompt_input_exit", pid=100):
    return {"at": at(m), "event": "end", "session_id": sid, "reason": reason, "pid": pid}


def write_jsonl(file, rows):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


_STATE = ("_alias", "_prev", "_last_good", "_last_good_by", "_found", "_ask_files", "_ask_text", "_wsl_projects",
          "_profile_projects")


def isolate_state(test):
    """Snapshot tracker's module state, restore it after the test, and start the test with it empty."""
    saved = {}
    for n in _STATE:
        if hasattr(tracker, n):
            v = getattr(tracker, n)
            saved[n] = (v, dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)

    def restore():
        for n, (obj, content) in saved.items():
            if isinstance(obj, dict):
                obj.clear()
                obj.update(content)
            elif isinstance(obj, list):
                obj[:] = content
            setattr(tracker, n, obj)
    test.addCleanup(restore)
    tracker._alias, tracker._last_good, tracker._prev = {}, {}, {}
    tracker._last_good_by.clear()
    tracker._found.clear()
    tracker._ask_files.clear()
    tracker._ask_text.clear()


class ConfigHome(unittest.TestCase):
    """An existing, empty TRACKER_HOME (<root>/.claude) per test, the host name patched, every subprocess.run
    refused. Copied from Home of tests/test_setup_tracker.py, without the PORT patch, plus the config paths."""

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
        for p in (tracker.default_home(), tracker.machine_path(), tracker.shared_path("tracker-config.json"),
                  tracker.path("tracker.log")):
            self.assert_inside(p)
        for target, kw in (("socket.gethostname", {"return_value": HOST}), ("platform.node", {"return_value": HOST})):
            m = unittest.mock.patch(target, **kw)
            m.start()
            self.addCleanup(m.stop)
        run = unittest.mock.patch.object(tracker.subprocess, "run",
                                         side_effect=AssertionError("subprocess.run in a test that did not stub it"))
        run.start()
        self.addCleanup(run.stop)
        self.cfile = tracker.shared_path("tracker-config.json")
        self.last = self.cfile + ".last"
        self.mfile = tracker.machine_path()
        self.work = os.path.join(self.root, ".claude-work")
        os.makedirs(self.work)
        self.PROFS = [{"dir": self.home, "label": "personal"}, {"dir": self.work, "label": "work"}]

    def assert_inside(self, p):
        root = os.path.normcase(os.path.abspath(self.root))
        p = os.path.normcase(os.path.abspath(p))
        self.assertEqual(os.path.commonpath([p, root]), root, p)

    def need(self, name):
        got = getattr(tracker, name, None)
        if got is None:
            self.fail(f"tracker.{name} is missing")
        return got

    def call(self, *argv):
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            code = tracker.main(list(argv))
        return code, out.getvalue()

    def machine(self, **extra):
        write_json(self.mfile, dict({"id": MID, "label": "office laptop", "timezone": "UTC"}, **extra))

    def config(self, obj):
        write_json(self.cfile, obj)

    def read(self, file):
        with open(file, encoding="utf-8") as f:
            return json.load(f)

    def files(self):
        return sorted(os.listdir(self.home))

    def state(self, skip_log=False):
        """Every file in home with its bytes: equal before and after means nothing was written or created."""
        return {n: read_bytes(os.path.join(self.home, n)) for n in self.files()
                if os.path.isfile(os.path.join(self.home, n)) and not (skip_log and n == "tracker.log")}

    def baks(self):
        return [n for n in self.files() if n.startswith("tracker-config.json.bak-")]

    def tmp_files(self):
        return [n for n in self.files() if n.endswith(".tmp")]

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

    def sender(self):
        """The owner's sender before the one-time move; returns the config bytes."""
        self.config({"hubs": [{"url": HUB}], "profiles": self.PROFS, "areas": AREAS})
        self.machine(hub_tokens={HUB: TOK})
        return read_bytes(self.cfile)

    def hubs_seen(self):
        return [(h["url"], h["token"] == TOK) for h in tracker.hub_list()]

    def selftest(self, cfg):
        """selftest over cfg written as tracker-config.json (a str is written as it is): (exit code, output)."""
        if isinstance(cfg, str):
            write_bytes(self.cfile, cfg.encode("utf-8"))
        else:
            self.config(cfg)
        out = io.StringIO()
        with unittest.mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.home}), \
                unittest.mock.patch("sys.stdout", out):
            code = tracker.cmd_selftest()
        return code, out.getvalue()

    # /clear helpers, copied from Base of tests/test_profiles.py for this home
    def status(self, pid, sid, **kw):
        d = {"pid": pid, "sessionId": sid, "cwd": self.root, "name": f"n{pid}", "kind": "interactive",
             "entrypoint": "cli", "startedAt": MS, "statusUpdatedAt": MS, **kw}
        os.makedirs(os.path.join(self.home, "sessions"), exist_ok=True)
        write_json(os.path.join(self.home, "sessions", f"{pid}.json"), d)

    def alive_live_sessions(self):
        """tracker.live_sessions with every pid counted as running."""
        real = tracker.live_sessions

        def fake(alive=None, wsl=None, **kw):
            return real(lambda p, t: True, wsl, **kw)
        return unittest.mock.patch.object(tracker, "live_sessions", fake)

    def look(self):
        with self.alive_live_sessions():
            return tracker.collect(show_all=True, wsl=False)

    def events(self, *rows):
        write_jsonl(os.path.join(self.home, "session-events.jsonl"), list(rows))

    def wanted(self, live):
        cfg = tracker.read_config()
        return tracker.notify_wanted(prompt(), live, cfg, tracker_web.areas(cfg), tracker._alias, tracker._prev)

    def slow_config_writes(self):
        """Every tracker._write_config call takes 0.3 s more; counts the calls and how many run at once."""
        real = tracker._write_config
        lock = threading.Lock()
        n = {"calls": 0, "running": 0, "max": 0, "entered": threading.Event()}

        def slow(*a, **kw):
            with lock:
                n["calls"] += 1
                n["running"] += 1
                n["max"] = max(n["max"], n["running"])
            n["entered"].set()
            try:
                time.sleep(0.3)
                return real(*a, **kw)
            finally:
                with lock:
                    n["running"] -= 1
        m = unittest.mock.patch.object(tracker, "_write_config", slow)
        m.start()
        self.addCleanup(m.stop)
        return n

    def same(self, a, b):
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))

    def log_text(self):
        p = tracker.path("tracker.log")
        return read_bytes(p).decode("utf-8", "replace") if os.path.exists(p) else ""


class Tracer(ConfigHome):
    def test_a_page_save_keeps_the_old_file_as_last(self):
        self.config(UNMOVED)
        before = read_bytes(self.cfile)
        save = self.need("set_config_key")
        self.assertEqual(save("notify_after", 10), (True, "notify_after saved."))
        self.assertEqual(self.read(self.cfile), dict(UNMOVED, notify_after=10))
        self.assertEqual(list(self.read(self.cfile)), list(UNMOVED))
        self.assertEqual(read_bytes(self.last), before)
        self.assertEqual(self.baks(), [])
        self.assertEqual(self.tmp_files(), [])
        self.assertIs(os.path.exists(self.mfile), False)   # a page save never moves
        self.assertEqual(tracker.config_state(), {"config": dict(UNMOVED, notify_after=10), "problem": "",
                                                  "has_last": True, "defaults": DEFAULTS,
                                                  "keys": KEYS + ["x_custom"]})
        b1, l1 = read_bytes(self.cfile), read_bytes(self.last)
        ok, msg = save("notify_after", 99999)
        self.assertEqual((ok, msg), (False, RULE["notify_after"] + "; nothing saved."))
        self.assertNotIn("99999", msg)
        self.assertEqual(save("hubs", [{"url": HUB2}]), (False, KEPT("hubs")))
        self.assertEqual(save("profiles", remove=True), (False, KEPT("profiles")))
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (b1, l1))
        self.assertIs(os.path.exists(self.mfile), False)


class SetKey(ConfigHome):
    def test_order_and_other_keys_kept(self):
        self.config(OLD)
        save = self.need("set_config_key")
        self.assertEqual(save("notify_after", 7), (True, "notify_after saved."))
        self.assertEqual(list(self.read(self.cfile)), list(OLD))
        self.assertEqual(save("notify_kinds", {"prompt": False, "question": True}), (True, "notify_kinds saved."))
        self.assertEqual(list(self.read(self.cfile))[-1], "notify_kinds")
        self.assertEqual(save("ignore", remove=True), (True, "ignore removed; its default applies."))
        got = self.read(self.cfile)
        self.assertNotIn("ignore", got)
        self.assertEqual(list(got), ["areas", "notify_after", "x_custom", "notify_kinds"])
        self.assertEqual(got["x_custom"], OLD["x_custom"])
        self.assertEqual(got["notify_after"], 7)
        self.assertEqual(tracker.config_state()["keys"], KEYS + ["x_custom"])

    def test_same_value_and_absent_removal_write_nothing(self):
        self.config(OLD)
        save = self.need("set_config_key")
        w = unittest.mock.Mock(wraps=tracker._write_config)
        with unittest.mock.patch.object(tracker, "_write_config", w):
            self.assertEqual(save("notify_after", 5), (True, "notify_after already has that value; nothing changed."))
            self.assertEqual(save("x_absent", remove=True), (True, "x_absent is not set; nothing changed."))
            self.assertEqual(w.call_count, 0)
            self.assertIs(os.path.exists(self.last), False)
            self.assertEqual(save("notify_after", 9), (True, "notify_after saved."))
            l1 = read_bytes(self.last)
            self.assertEqual(save("notify_after", 9), (True, "notify_after already has that value; nothing changed."))
            self.assertEqual(read_bytes(self.last), l1)   # the one real backup is kept
            self.assertEqual(w.call_count, 1)
        self.config({"notify": 1})
        self.assertEqual(save("notify", True), (True, "notify saved."))   # the compare is type-strict
        self.assertEqual(self.read(self.cfile), {"notify": True})
        self.assertEqual(save("Notify", "yes"), (True, "Notify saved."))   # keys are case-sensitive
        self.assertEqual(self.read(self.cfile), {"notify": True, "Notify": "yes"})

    def test_a_broken_file_is_never_written(self):
        save = self.need("set_config_key")
        for content in (b"{", b'{"notify": tru', b"[1, 2]", b'"text"', b"[" * 100000, b'{"notify_after": NaN}'):
            name = repr(content[:20])
            write_bytes(self.cfile, content)
            st = tracker.config_state()
            self.assertIsNone(st["config"], name)
            self.assertIs(st["has_last"], False, name)
            self.assertEqual(st["keys"], KEYS, name)
            self.assertTrue(st["problem"].startswith("tracker-config.json "), name)
            self.assertTrue(st["problem"].endswith(PROBLEM_END), name)
            if content == b"[1, 2]":
                self.assertEqual(st["problem"], "tracker-config.json is not a JSON object. " + PROBLEM_END)
            self.assertEqual(save("notify_after", 10), (False, BROKEN), name)
            self.assertEqual(read_bytes(self.cfile), content, name)
            self.assertIs(os.path.exists(self.last), False, name)
            self.assertEqual(self.tmp_files(), [], name)
        os.remove(self.cfile)
        for content in (None, b"", b"  \n"):
            if content is not None:
                write_bytes(self.cfile, content)
            st = tracker.config_state()
            self.assertEqual((st["config"], st["problem"]), ({}, ""), repr(content))

    def test_the_shared_config_is_used(self):
        other = os.path.join(self.root, "shared")
        os.makedirs(other)
        with unittest.mock.patch.object(tracker, "shared_home", return_value=other):
            write_json(os.path.join(other, "tracker-config.json"), {"notify_after": 5})
            self.assertEqual(tracker.config_state()["config"], {"notify_after": 5})
            save = self.need("set_config_key")
            self.assertEqual(save("notify_after", 9), (True, "notify_after saved."))
            self.assertEqual(self.read(os.path.join(other, "tracker-config.json")), {"notify_after": 9})
            self.assertTrue(os.path.exists(os.path.join(other, "tracker-config.json.last")))
        self.assertIs(os.path.exists(os.path.join(self.home, "tracker-config.json")), False)

    def test_bad_key_and_arguments(self):
        save = self.need("set_config_key")
        for key in ("", "  ", 5, None):
            self.assertEqual(save(key, 1), (False, NAME_BAD), repr(key))
        self.assertEqual(save("notify"), (False, ARGS_BAD))
        self.assertEqual(save("notify", True, remove=True), (False, ARGS_BAD))
        self.assertIs(os.path.exists(self.cfile), False)


class ConnectionKeys(ConfigHome):
    def test_hubs_and_profiles_are_refused_and_hidden(self):
        save = self.need("set_config_key")
        calls = [(lambda: save("hubs", []), "hubs"), (lambda: save("hubs", remove=True), "hubs"),
                 (lambda: save("profiles", self.PROFS), "profiles"),
                 (lambda: save("profiles", remove=True), "profiles")]

        def all_refused(label):
            for n, (fn, key) in enumerate(calls):
                self.assertEqual(fn(), (False, KEPT(key)), f"{label} call {n}")
        s0 = self.state()
        all_refused("empty home")
        self.assertEqual(self.state(), s0)
        self.sender()
        s1 = self.state()
        all_refused("sender")
        self.assertEqual(self.state(), s1)   # nothing moved, no .last, no .bak-
        self.assertEqual(tracker.config_state()["keys"], KEYS)
        self.assertEqual(tracker.config_state()["config"], self.read(self.cfile))
        write_bytes(self.cfile, b"{bad")
        s2 = self.state()
        all_refused("broken config")   # the D-40 check comes before the file is read
        self.assertEqual(self.state(), s2)
        self.assertEqual(tracker.validate_config_key("hubs", [], {}), KEPT("hubs"))
        self.assertEqual(tracker.validate_config_key("profiles", [], {}), KEPT("profiles"))


class Validate(ConfigHome):
    def test_every_key_accepts_its_shapes(self):
        v = tracker.validate_config_key
        cfg = {"areas": AREAS}
        good = [("notify", True), ("notify", False),
                ("notify_after", 0), ("notify_after", 5), ("notify_after", 2.5), ("notify_after", 3600),
                ("notify_kinds", {}), ("notify_kinds", {"prompt": False}),
                ("notify_kinds", {"prompt": True, "question": False}),
                ("notify_mute", {}), ("notify_mute", {"areas": []}), ("notify_mute", {"sessions": []}),
                ("notify_mute", {"areas": [{"env": "windows", "name": ""}, {"env": "wsl", "name": "Büro"}],
                                 "sessions": [SID1]}),
                ("notify_mute", {"areas": [], "sessions": [f"s{n}" for n in range(500)]}),
                ("areas", []), ("areas", AREAS), ("areas", [dict(AREAS[0], note="kept")]),
                ("exclude_areas", []), ("exclude_areas", ["alpha"]), ("exclude_areas", [" ALPHA "]),
                ("exclude_areas", ["Büro"]),
                ("ignore", []), ("ignore", ["C:/skip", "node_modules", ""]),
                ("ask_patterns", []), ("ask_patterns", ["default"]), ("ask_patterns", ["^Q:", "default"]),
                ("ask_paragraphs", 1), ("ask_paragraphs", 5),
                ("diff", {}), ("diff", {"command": ""}), ("diff", {"command": "   "}),
                ("diff", {"command": "git pushdiff"}),
                ("x_custom", None), ("x_custom", 0), ("x_custom", "text"), ("x_custom", [1, {"y": "z"}]),
                ("Notify", "yes")]
        for key, value in good:
            self.assertEqual(v(key, value, cfg), "", f"{key} {value!r}"[:200])
        self.assertEqual({k for k, _ in good} >= set(KEYS), True)

    def test_every_key_refuses_wrong_shapes_without_the_value(self):
        v = tracker.validate_config_key
        cfg = {"areas": AREAS}
        bad = [("notify", MARK), ("notify", 1), ("notify", None), ("notify", "off"),
               ("notify_after", -1), ("notify_after", 3601), ("notify_after", "5"), ("notify_after", True),
               ("notify_after", None), ("notify_after", MARK), ("notify_after", float("nan")),
               ("notify_kinds", []), ("notify_kinds", MARK), ("notify_kinds", {"prompt": MARK}),
               ("notify_kinds", {"prompt": 1}), ("notify_kinds", {"other": True}), ("notify_kinds", {MARK: True}),
               ("notify_mute", []), ("notify_mute", MARK), ("notify_mute", {"areas": [{"env": "mac", "name": MARK}]}),
               ("notify_mute", {"areas": [{"env": "wsl"}]}),
               ("notify_mute", {"areas": [{"env": "wsl", "name": MARK, "x": 1}]}),
               ("notify_mute", {"areas": [MARK]}), ("notify_mute", {"sessions": [""]}),
               ("notify_mute", {"sessions": [5]}), ("notify_mute", {"sessions": [MARK] * 501}),
               ("notify_mute", {MARK: []}),
               ("areas", {}), ("areas", MARK), ("areas", [MARK]),
               ("areas", [{"name": " ", "env": "windows", "folders": ["C:/a"]}]),
               ("areas", [{"name": MARK, "env": "mac", "folders": ["C:/a"]}]),
               ("areas", [{"name": MARK, "env": "windows", "folders": []}]),
               ("areas", [{"name": MARK, "env": "windows", "folders": ["", "C:/a"]}]),
               ("areas", [{"name": MARK, "env": "windows"}]),
               ("areas", [{"name": MARK, "env": "windows", "folders": [5]}]),
               ("exclude_areas", MARK), ("exclude_areas", [MARK]), ("exclude_areas", [""]), ("exclude_areas", [5]),
               ("ignore", MARK), ("ignore", [5]), ("ignore", [MARK, None]),
               ("ask_patterns", MARK), ("ask_patterns", ["(" + MARK]), ("ask_patterns", [""]), ("ask_patterns", [5]),
               ("ask_paragraphs", 0), ("ask_paragraphs", 6), ("ask_paragraphs", 3.0), ("ask_paragraphs", True),
               ("ask_paragraphs", "2"), ("ask_paragraphs", MARK),
               ("diff", MARK), ("diff", {"command": 5}), ("diff", {"command": "git pushdiff; " + MARK}),
               ("diff", {"command": MARK})]
        for key, value in bad:   # a plain loop: the first refused value that passes stops the test
            label = f"{key} {value!r}"[:200]
            msg = v(key, value, cfg)
            self.assertEqual(msg, RULE[key] + "; nothing saved.", label)
            self.assertTrue(msg.startswith(key), label)
            self.assertNotIn("zq", msg.lower(), label)

    def test_areas_save_rechecks_exclude_areas(self):
        v = tracker.validate_config_key
        save = self.need("set_config_key")
        refused = AREAS_EXCLUDE + "; nothing saved."
        self.config({"areas": AREAS, "exclude_areas": ["alpha"]})
        self.assertEqual(v("areas", [AREAS[1]], self.read(self.cfile)), refused)
        self.assertEqual(v("areas", AREAS + [{"name": "gamma", "env": "windows", "folders": ["C:/g"]}],
                           self.read(self.cfile)), "")
        self.assertEqual(v("areas", [AREAS[1]], {"areas": AREAS}), "")
        self.assertEqual(v("areas", AREAS, {"exclude_areas": MARK}), refused)
        b0 = read_bytes(self.cfile)
        self.assertEqual(save("areas", [AREAS[1]]), (False, refused))
        self.assertEqual(save("areas", remove=True), (False, refused))
        self.assertEqual(read_bytes(self.cfile), b0)
        self.assertEqual(save("exclude_areas", remove=True), (True, "exclude_areas removed; its default applies."))
        self.assertEqual(save("areas", remove=True), (True, "areas removed; its default applies."))

    def test_nan_and_infinity_are_refused_for_any_key(self):
        v = tracker.validate_config_key
        self.assertEqual(v("x_custom", float("nan"), {}),
                         "x_custom must be plain JSON, without NaN or Infinity; nothing saved.")
        self.assertEqual(v("x_custom", [1, {"y": float("inf")}], {}),
                         "x_custom must be plain JSON, without NaN or Infinity; nothing saved.")
        self.assertEqual(v("areas", [dict(AREAS[0], note=float("-inf"))], {}),
                         "areas must be plain JSON, without NaN or Infinity; nothing saved.")
        self.assertEqual(v("notify_after", float("nan"), {}), RULE["notify_after"] + "; nothing saved.")


class Selftest(ConfigHome):
    def lines(self, cfg):
        return self.selftest(cfg)[1].splitlines()

    def test_new_keys_get_one_line_each(self):
        lines = self.lines({"notify": True, "notify_kinds": {"prompt": False},
                            "notify_mute": {"areas": [], "sessions": [SID1]}, "areas": AREAS,
                            "exclude_areas": ["alpha"], "diff": {"command": "git pushdiff"}})
        for want in ("OK    notify: on", "OK    notify_kinds: valid", "OK    notify_mute: valid",
                     "OK    exclude_areas: valid", "OK    diff: valid"):
            self.assertIn(want, lines)
        self.assertIn("OK    notify: off", self.lines({"notify": False}))
        code, out = self.selftest({"notify_kinds": {"prompt": "no"}, "notify_mute": [], "areas": AREAS,
                                   "exclude_areas": [MARK], "diff": {"command": MARK}, "hubs": ["ftp://x"]})
        lines = out.splitlines()
        for key in ("notify_kinds", "notify_mute", "exclude_areas", "diff"):
            self.assertIn("FAIL  " + RULE[key], lines)
        for start_ in ("OK    hubs", "FAIL  hubs", "OK    profiles", "FAIL  profiles"):
            self.assertFalse(any(l.startswith(start_) for l in lines), start_)
        self.assertNotIn("nothing saved", out)
        self.assertNotIn(MARK.lower(), out.lower())   # the marker, not "zq": a random temp folder name may hold it
        for value in ("off", 0, "no", "yes"):
            lines = self.lines({"notify": value})
            self.assertIn("INFO  notify is not true or false; the page saves true or false", lines, repr(value))
            self.assertFalse(any(l.startswith("FAIL  notify") for l in lines), repr(value))
        lines = self.lines({"notify_after": 5})
        for start_ in ("OK    notify:", "OK    notify_kinds", "OK    notify_mute", "OK    exclude_areas", "OK    diff"):
            self.assertFalse(any(l.startswith(start_) for l in lines), start_)

    def test_existing_lines_unchanged(self):
        lines = [l for l in self.lines({"notify_after": "5"}) if "notify_after" in l]
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("FAIL  notify_after must be a number from 0 to 3600, not "), lines)
        lines = [l for l in self.lines({"ask_paragraphs": 0}) if "ask_paragraphs" in l]
        self.assertEqual(len(lines), 1, lines)
        lines = [l for l in self.lines({"ask_patterns": ["^Q:", "("]}) if "ask_patterns" in l]
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("FAIL  ask_patterns: skipped (:"), lines)
        lines = self.lines({"areas": [{"name": "w", "env": "windows"}]})
        self.assertIn("OK    settings: 1 areas, 0 ignored folders", lines)
        self.assertFalse(any(l.startswith("FAIL  areas") for l in lines))
        lines = self.lines({"profiles": "x"})
        self.assertFalse(any(l.startswith("FAIL  profiles must") for l in lines))

    def test_a_missing_module_is_named_not_failed(self):
        v = tracker.validate_config_key
        with unittest.mock.patch.dict(sys.modules, {"tracker_snapshot": None, "tracker_web": None}):
            code, out = self.selftest({"areas": AREAS, "exclude_areas": ["alpha"], "diff": {"command": "git pushdiff"}})
            lines = out.splitlines()
            self.assertIn("INFO  exclude_areas: not checked by this copy of tracker.py (tracker_snapshot.py is not "
                          "beside it)", lines)
            self.assertIn("INFO  diff: not checked by this copy of tracker.py (tracker_web.py is not beside it)", lines)
            self.assertFalse(any(l.startswith(("FAIL  exclude_areas", "FAIL  diff")) for l in lines))
            self.assertNotIn("Traceback", out)
            self.assertEqual(v("exclude_areas", ["alpha"], {"areas": AREAS}),
                             "exclude_areas cannot be checked by this copy of tracker.py; nothing saved.")
            self.assertEqual(v("diff", {"command": "git pushdiff"}, {}),
                             "diff cannot be checked by this copy of tracker.py; nothing saved.")
            self.assertEqual(v("notify_after", 3601, {}), RULE["notify_after"] + "; nothing saved.")


class Readers(ConfigHome):
    def test_missing_or_malformed_reads_as_on_and_unmuted(self):
        kinds, mute = self.need("notify_kinds"), self.need("notify_mute")
        on = {"prompt": True, "question": True}
        for c in ({}, {"notify_kinds": None}, {"notify_kinds": {}}, {"notify_kinds": []},
                  {"notify_kinds": {"prompt": "no", "question": 0}}, "text", None):
            self.assertEqual(kinds(c), on, repr(c))
        self.assertEqual(kinds({"notify_kinds": {"prompt": False}}), {"prompt": False, "question": True})
        none = {"areas": [], "sessions": []}
        for c in ({}, {"notify_mute": None}, {"notify_mute": {}}, {"notify_mute": []},
                  {"notify_mute": {"areas": "x", "sessions": 5}}, None):
            self.assertEqual(mute(c), none, repr(c))
        got = mute({"notify_mute": {"areas": [{"env": "wsl", "name": "x", "extra": 1}, {"env": "mac", "name": "y"},
                                              {"name": "z"}, "w", {"env": "windows", "name": 5},
                                              {"env": "windows", "name": ""}],
                                    "sessions": [SID1, "", 5, None, SID2]}})
        self.assertEqual(got, {"areas": [{"env": "wsl", "name": "x"}, {"env": "windows", "name": ""}],
                               "sessions": [SID1, SID2]})


class Wanted(ConfigHome):
    def w(self, *args):
        return self.need("notify_wanted")(*args)

    def test_kinds(self):
        w = self.w
        self.assertIs(w(prompt(), SID1, {}, AREAS_CLEAN, {}, {}), True)
        self.assertIs(w(question(), SID1, {}, AREAS_CLEAN, {}, {}), True)
        cfg = {"notify_kinds": {"prompt": False}}
        self.assertEqual((w(prompt(), SID1, cfg, AREAS_CLEAN, {}, {}), w(question(), SID1, cfg, AREAS_CLEAN, {}, {})),
                         (False, True))
        cfg = {"notify_kinds": {"question": False}}
        self.assertEqual((w(prompt(), SID1, cfg, AREAS_CLEAN, {}, {}), w(question(), SID1, cfg, AREAS_CLEAN, {}, {})),
                         (True, False))
        cfg = {"notify_kinds": {"prompt": False, "question": False}}
        self.assertEqual((w(prompt(), SID1, cfg, AREAS_CLEAN, {}, {}), w(question(), SID1, cfg, AREAS_CLEAN, {}, {})),
                         (False, False))

    def test_project_mute(self):
        def m(*items, sessions=None):
            c = {"notify_mute": {"areas": list(items)}}
            if sessions is not None:
                c["notify_mute"]["sessions"] = sessions
            return c

        def w(entry, cfg):
            return self.w(entry, SID1, cfg, AREAS_CLEAN, {}, {})
        no_cwd = prompt()
        del no_cwd["cwd"]
        alpha = m({"env": "windows", "name": "alpha"})
        self.assertIs(w(prompt(), alpha), False)
        self.assertIs(w(prompt(host="wsl", cwd="/home/dev/buero/x"), alpha), True)
        self.assertIs(w(prompt(), m({"env": "windows", "name": " ALPHA"})), False)
        others = m({"env": "windows", "name": ""})
        self.assertIs(w(prompt(cwd="C:/elsewhere"), others), False)
        self.assertIs(w(no_cwd, others), False)
        self.assertIs(w(prompt(), others), True)
        self.assertIs(w(prompt(host="wsl", cwd="/srv/x"), others), True)
        self.assertIs(w(prompt(host="wsl", cwd="/srv/x"), m({"env": "wsl", "name": ""})), False)
        self.assertIs(w(question(host="wsl", cwd="/home/dev/buero/x"), m({"env": "wsl", "name": "Büro"})), False)
        self.assertIs(w(prompt(), m({"env": "wsl", "name": "alpha"})), True)
        self.assertIs(w(prompt(), m({"env": "windows", "name": "alpha"}, sessions=[])), False)

    def test_session_mute_and_alias(self):
        w = self.w
        cfg = {"notify_mute": {"sessions": [ROW]}}
        self.assertIs(w(prompt(), LIVE, cfg, AREAS_CLEAN, {}, {}), True)
        self.assertIs(w(prompt(), LIVE, cfg, AREAS_CLEAN, {LIVE: ROW}, {}), False)
        self.assertIs(w(prompt(), ROW, cfg, AREAS_CLEAN, {}, {}), False)
        self.assertIs(w(prompt(), LIVE, cfg, AREAS_CLEAN, {}, {LIVE: [ROW]}), False)
        self.assertIs(w(prompt(), SID3, cfg, AREAS_CLEAN, {SID3: LIVE}, {LIVE: [ROW]}), False)
        self.assertIs(w(prompt(), LIVE, cfg, AREAS_CLEAN, {}, {SID3: [ROW]}), True)
        self.assertIs(w(prompt(), LIVE, cfg, AREAS_CLEAN, {}, {LIVE: "x"}), True)
        self.assertIs(w(prompt(), LIVE, cfg, AREAS_CLEAN, {}, None), True)
        self.assertIs(w(prompt(), LIVE, {"notify_mute": {"areas": [{"env": "windows", "name": "alpha"}],
                                                         "sessions": []}}, AREAS_CLEAN, {}, {}), False)

    def test_pure(self):
        w = self.need("notify_wanted")
        e, cfg, areas, alias, prev = (prompt(), {"notify_kinds": {"question": False},
                                                 "notify_mute": {"areas": [{"env": "wsl", "name": ""}],
                                                                 "sessions": [SID3]}},
                                      AREAS_CLEAN, {LIVE: ROW}, {ROW: [SID3]})
        copies = copy.deepcopy((e, cfg, areas, alias, prev))
        want = w(e, LIVE, cfg, areas, alias, prev)
        self.assertIs(want, False)   # SID3 is in ROW's prev
        with unittest.mock.patch.object(builtins, "open", unittest.mock.Mock(side_effect=AssertionError("open"))), \
                unittest.mock.patch.object(tracker.time, "time", unittest.mock.Mock(side_effect=AssertionError("t"))):
            got = w(e, LIVE, cfg, areas, alias, prev)
        self.assertIs(got, want)
        for name in ("nt", "posix"):
            with unittest.mock.patch.object(os, "name", name):
                got = w(e, LIVE, cfg, areas, alias, prev)
            self.assertIs(got, want, name)
        self.assertEqual((e, cfg, areas, alias, prev), copies)

    def test_a_config_from_before_notifies_as_today(self):
        for it in (OLD, {"hubs": [{"url": HUB}], "profiles": self.PROFS, "areas": AREAS}):
            self.config(it)
            cfg = tracker.read_config()
            for make in (prompt, question):
                for kw in ({}, {"cwd": "C:/elsewhere"}, {"host": "wsl", "cwd": "/home/dev/buero/x"},
                           {"host": "wsl", "cwd": "/srv/x"}):
                    self.assertIs(self.w(make(**kw), SID1, cfg, tracker_web.areas(cfg), {}, {}), True,
                                  f"{make.__name__} {kw}")
        self.config(OLD)
        self.assertEqual(tracker.config_state()["config"], OLD)
        self.assertEqual(tracker.config_state()["keys"], KEYS + ["x_custom"])


class ClearPrev(ConfigHome):
    def setUp(self):
        super().setUp()
        isolate_state(self)
        tracker._prev = {}

    def test_collect_keeps_the_earlier_ids_of_a_row(self):
        self.need("notify_wanted")
        self.events(start(FIRST, 0, pid=66))
        self.status(66, FIRST, status="waiting", waitingFor="permission")
        self.look()
        self.assertEqual(tracker._prev, {})
        self.config({"notify_mute": {"areas": [], "sessions": [FIRST]}})
        self.assertIs(self.wanted(FIRST), False)
        self.events(start(FIRST, 0, pid=66), end(FIRST, 5, reason="clear", pid=66),
                    start(AFTER, 5, pid=66, source="clear"))   # /clear; the status file still holds FIRST
        rows = self.look()[0]
        self.assertEqual(tracker._alias, {FIRST: AFTER})
        self.assertEqual(tracker._prev, {AFTER: [FIRST]})
        shown = [r for r in rows if not r["hidden"]]   # show_all=True also returns the hidden FIRST record
        self.assertEqual([(r["id"], r["prev"]) for r in shown], [(AFTER, [FIRST])])
        self.assertIs(self.wanted(FIRST), False)
        self.status(66, AFTER, status="waiting", waitingFor="permission")
        self.look()
        self.assertEqual(tracker._alias, {})
        self.assertEqual(tracker._prev, {AFTER: [FIRST]})
        self.assertIs(self.wanted(AFTER), False)
        self.config({"notify_mute": {"areas": [], "sessions": []}})
        self.assertIs(self.wanted(AFTER), True)


class Defaults(ConfigHome):
    def test_defaults_file_reads_like_an_empty_config(self):
        self.assertIs(os.path.exists(self.mfile), False)
        d, problem = tracker.config_defaults()
        self.assertEqual(problem, "")
        self.assertEqual(d, DEFAULTS)
        self.assertEqual(list(d), list(DEFAULTS))
        with open(os.path.join(ROOT, "tracker-config.default.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), DEFAULTS)
        readers = [("ask_patterns", tracker.ask_patterns), ("ask_paragraphs", tracker.ask_paragraphs),
                   ("ignore_patterns", tracker.ignore_patterns), ("hubs_config", tracker.hubs_config),
                   ("profiles", lambda c: tracker.profiles(c)), ("notify_kinds", self.need("notify_kinds")),
                   ("notify_mute", self.need("notify_mute")), ("areas", tracker_web.areas),
                   ("exclude_set", lambda c: ts.exclude_set(c.get("exclude_areas"), tracker_web.areas(c)))]
        for name, reader in readers:
            self.assertEqual(reader(dict(d)), reader({}), name)
        for key in d:
            self.assertIn(key, tracker.CONFIG_KEYS)
            self.assertEqual(tracker.validate_config_key(key, d[key], d), "", key)
        for key in ("areas", "exclude_areas", "ignore", "diff", "hubs", "profiles"):
            self.assertNotIn(key, d)
        self.assertIs(os.path.exists(self.mfile), False)

    def test_missing_or_broken_defaults_file(self):
        p = os.path.join(self.root, "defaults.json")
        with unittest.mock.patch.object(tracker, "CONFIG_DEFAULT_FILE", p):
            self.assertEqual(tracker.config_defaults(), ({}, DEF_MISSING))
            write_bytes(p, b"{")
            self.assertEqual(tracker.config_defaults(), ({}, DEF_PARSE))
            write_json(p, [1])
            self.assertEqual(tracker.config_defaults(), ({}, DEF_OBJECT))
            for obj in ({"notify_after": "x"}, dict(DEFAULTS, hubs=[]), dict(DEFAULTS, profiles=[])):
                write_json(p, obj)
                self.assertEqual(tracker.config_defaults(), ({}, DEF_VALUE), repr(obj))
            self.assertEqual(tracker.config_state()["defaults"], {})


class Mute(ConfigHome):
    def keeps_old(self):
        got = self.read(self.cfile)
        self.assertEqual(list(got)[:len(OLD)], list(OLD))
        self.assertEqual({k: got[k] for k in OLD}, OLD)
        return got

    def test_append_order_and_idempotent(self):
        self.config(OLD)
        mute = self.need("set_notify_mute")
        self.assertEqual(mute(session=SID1), (True, S_MUTED))
        self.assertEqual(self.read(self.cfile), dict(OLD, notify_mute={"areas": [], "sessions": [SID1]}))
        self.assertEqual(list(self.read(self.cfile))[-1], "notify_mute")
        self.assertEqual(mute(session=SID2), (True, S_MUTED))
        self.assertEqual(mute(area={"env": "windows", "name": "alpha"}), (True, P_MUTED))
        self.assertEqual(mute(area={"env": "wsl", "name": ""}), (True, P_MUTED))
        self.assertEqual(mute(area={"env": "wsl", "name": "Büro"}), (True, P_MUTED))
        got = self.keeps_old()
        self.assertEqual(got["notify_mute"], {"areas": [{"env": "windows", "name": "alpha"}, {"env": "wsl", "name": ""},
                                                        {"env": "wsl", "name": "Büro"}],
                                              "sessions": [SID1, SID2]})
        self.assertIn("Büro".encode("utf-8"), read_bytes(self.cfile))
        self.assertEqual(self.baks(), [])
        l1 = read_bytes(self.last)
        w = unittest.mock.Mock(wraps=tracker._write_config)
        with unittest.mock.patch.object(tracker, "_write_config", w):
            self.assertEqual(mute(session=SID1), (True, S_ALREADY))
            self.assertEqual(mute(area={"env": "windows", "name": " ALPHA"}), (True, P_ALREADY))
            self.assertEqual(w.call_count, 0)
            self.assertEqual(read_bytes(self.last), l1)
            self.assertEqual(mute(session=SID1, muted=False), (True, S_UNMUTED))
            self.assertEqual(self.read(self.cfile)["notify_mute"]["sessions"], [SID2])
            self.assertEqual(mute(session=SID1, muted=False), (True, S_NOT))
            self.assertEqual(w.call_count, 1)
            self.assertEqual(mute(area={"env": "windows", "name": "Alpha "}, muted=False), (True, P_UNMUTED))
            self.assertEqual(self.read(self.cfile)["notify_mute"]["areas"],
                             [{"env": "wsl", "name": ""}, {"env": "wsl", "name": "Büro"}])
            self.assertEqual(mute(area={"env": "windows", "name": "alpha"}, muted=False), (True, P_NOT))
            self.assertEqual(w.call_count, 2)
        self.keeps_old()
        self.assertEqual(self.baks(), [])
        self.config({"notify_mute": {"areas": [{"env": "windows", "name": "alpha"}, {"env": "windows", "name": "Alpha"},
                                               {"env": "wsl", "name": "alpha"}], "sessions": []}})
        self.assertEqual(mute(area={"env": "windows", "name": "alpha"}, muted=False), (True, P_UNMUTED))
        self.assertEqual(self.read(self.cfile)["notify_mute"]["areas"], [{"env": "wsl", "name": "alpha"}])
        self.assertIs(os.path.exists(self.mfile), False)   # a mute never moves

    def test_cap_and_bad_arguments(self):
        mute = self.need("set_notify_mute")
        self.config({"notify_mute": {"areas": [], "sessions": [f"s{n}" for n in range(500)]}})
        b0 = read_bytes(self.cfile)
        self.assertEqual(mute(session=SID1), (False, MUTE_FULL))
        self.assertEqual(read_bytes(self.cfile), b0)
        self.assertEqual(mute(session="s0", muted=False), (True, S_UNMUTED))
        self.assertEqual(mute(session=SID1), (True, S_MUTED))   # the 500th
        self.assertEqual(len(self.read(self.cfile)["notify_mute"]["sessions"]), 500)
        bad = [{}, {"session": SID1, "area": {"env": "wsl", "name": ""}}, {"session": ""}, {"session": 5},
               {"area": {"env": "mac", "name": "x"}}, {"area": {"env": "wsl"}}, {"area": {"env": "wsl", "name": 5}},
               {"area": "alpha"}, {"session": SID2, "muted": "yes"}, {"session": SID2, "muted": 1},
               {"session": SID2, "muted": None}, {"session": SID2, "prev": "x"}, {"session": SID2, "prev": [""]},
               {"session": SID2, "prev": [5]}, {"session": SID2, "prev": None},
               {"area": {"env": "wsl", "name": ""}, "prev": [SID1]}]
        for kw in bad:
            before = read_bytes(self.cfile)
            self.assertEqual(mute(**kw), (False, MUTE_BAD), repr(kw))
            self.assertEqual(read_bytes(self.cfile), before, repr(kw))

    def test_broken_or_invalid_file_writes_nothing(self):
        mute = self.need("set_notify_mute")
        write_bytes(self.cfile, b'{"notify": tru')
        self.assertEqual(mute(session=SID1), (False, BROKEN))
        self.assertEqual(read_bytes(self.cfile), b'{"notify": tru')
        self.assertIs(os.path.exists(self.last), False)
        self.config({"notify_mute": {"areas": "x"}})
        b0 = read_bytes(self.cfile)
        self.assertEqual(mute(session=SID1), (False, MUTE_STORED_BAD))
        self.assertEqual(read_bytes(self.cfile), b0)
        self.assertIs(os.path.exists(self.last), False)
        os.remove(self.cfile)
        self.assertEqual(mute(session=SID1), (True, S_MUTED))
        self.assertEqual(self.read(self.cfile), {"notify_mute": {"areas": [], "sessions": [SID1]}})
        self.assertIs(os.path.exists(self.last), False)
        self.assertEqual(self.tmp_files(), [])


class ClearMute(ConfigHome):
    def setUp(self):
        super().setUp()
        isolate_state(self)
        tracker._prev = {}

    def test_a_muted_row_stays_muted_after_clear_and_unmute_lifts_it(self):
        mute = self.need("set_notify_mute")
        self.events(start(FIRST, 0, pid=66))
        self.status(66, FIRST, status="waiting", waitingFor="permission")
        self.look()
        self.assertIs(self.wanted(FIRST), True)
        self.assertEqual(mute(session=FIRST, prev=tracker._prev.get(FIRST, [])), (True, S_MUTED))
        self.assertIs(self.wanted(FIRST), False)
        self.events(start(FIRST, 0, pid=66), end(FIRST, 5, reason="clear", pid=66),
                    start(AFTER, 5, pid=66, source="clear"))   # /clear; the status file still holds FIRST
        self.look()
        self.assertEqual(tracker._prev, {AFTER: [FIRST]})
        self.assertIs(self.wanted(FIRST), False)
        self.status(66, AFTER, status="waiting", waitingFor="permission")
        self.look()
        self.assertIs(self.wanted(AFTER), False)
        w = unittest.mock.Mock(wraps=tracker._write_config)
        with unittest.mock.patch.object(tracker, "_write_config", w):
            self.assertEqual(mute(session=AFTER, prev=tracker._prev[AFTER]), (True, S_ALREADY))
            self.assertEqual(w.call_count, 0)
        self.assertEqual(mute(session=AFTER, muted=False, prev=tracker._prev[AFTER]), (True, S_UNMUTED))
        self.assertEqual(self.read(self.cfile)["notify_mute"]["sessions"], [])
        self.assertIs(self.wanted(AFTER), True)   # the next blocking is notified
        self.status(66, FIRST, status="waiting", waitingFor="permission")
        self.look()
        self.assertIs(self.wanted(FIRST), True)
        self.config({"notify_mute": {"areas": [], "sessions": [SID1, SID2, SID3]}})
        self.assertEqual(mute(session=ROW, muted=False, prev=[SID1, SID3]), (True, S_UNMUTED))
        self.assertEqual(self.read(self.cfile)["notify_mute"]["sessions"], [SID2])
        self.assertEqual(mute(session=ROW, muted=False, prev=[SID1]), (True, S_NOT))


class Reset(ConfigHome):
    def reset(self, to):
        return self.need("reset_config")(to)

    def test_reset_to_last_swaps_and_undoes(self):
        self.config(OLD)
        a = read_bytes(self.cfile)
        self.assertEqual(tracker.set_config_key("notify_after", 10), (True, "notify_after saved."))
        b = read_bytes(self.cfile)
        self.assertEqual(self.reset("last"), (True, RESET_LAST_DONE))
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (a, b))
        self.assertEqual(self.reset("last"), (True, RESET_LAST_DONE))   # a second press undoes the first
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (b, a))
        self.assertEqual(self.baks(), [])
        self.assertIs(tracker.config_state()["has_last"], True)
        os.remove(self.cfile)
        self.assertEqual(self.reset("last")[0], True)
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (a, a))
        self.assertEqual(self.tmp_files(), [])

    def test_reset_to_default_replaces_the_whole_config(self):
        self.config(dict(OLD, exclude_areas=[], ignore=[],   # else kept: test_notify_review*; "diff" is always kept
                         notify_mute={"areas": [{"env": "windows", "name": "alpha"}], "sessions": [SID1]}))
        x = read_bytes(self.cfile)
        self.assertEqual(self.reset("default"), (True, RESET_DEFAULT_DONE))
        self.assertEqual(read_bytes(self.cfile), defaults_text())
        self.assertEqual(read_bytes(self.last), x)
        self.assertEqual(self.baks(), [])
        self.assertEqual(self.reset("default"), (True, RESET_SAME))
        self.assertEqual(read_bytes(self.last), x)
        self.config(dict(reversed(list(DEFAULTS.items()))))
        c2, l2 = read_bytes(self.cfile), read_bytes(self.last)
        self.assertEqual(self.reset("default"), (True, RESET_SAME))
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (c2, l2))
        self.config(dict(DEFAULTS, notify=1))   # 1 is not true: replaced
        self.assertEqual(self.reset("default"), (True, RESET_DEFAULT_DONE))
        self.assertEqual(self.read(self.cfile), DEFAULTS)
        os.remove(self.cfile)
        os.remove(self.last)
        self.assertEqual(self.reset("default"), (True, RESET_DEFAULT_DONE))
        self.assertEqual(self.read(self.cfile), DEFAULTS)
        self.assertIs(os.path.exists(self.last), False)
        self.assertIs(os.path.exists(self.mfile), False)   # nothing to move: the move did nothing at all
        self.assertEqual(self.tmp_files(), [])

    def test_broken_config_is_reset_and_kept(self):
        raw = b'\xef\xbb\xbf{\r\n "hubs": [{"url": "http://home-desktop:47999"}],\r\n "notify": tru'
        self.machine(hubs=[{"url": HUB}], profiles=[])   # nothing left to move (else refused: review 1, finding 4)
        m0 = read_bytes(self.mfile)
        write_bytes(self.cfile, raw)
        self.assertEqual(self.reset("default"), (True, RESET_DEFAULT_DONE))
        self.assertEqual(read_bytes(self.last), raw)
        self.assertEqual(self.read(self.cfile), DEFAULTS)
        self.assertEqual(self.reset("last"), (True, RESET_LAST_DONE))
        self.assertEqual(read_bytes(self.cfile), raw)
        self.assertIsNone(tracker.config_state()["config"])
        self.assertEqual(read_bytes(self.mfile), m0)
        self.assertEqual([read_bytes(os.path.join(self.home, n)) for n in self.baks()], [raw])

    def test_refusals_write_nothing(self):
        self.machine(hub_tokens={HUB: TOK})
        m0 = (read_bytes(self.mfile), os.stat(self.mfile).st_mtime_ns)
        self.config(dict(OLD, ignore=[]))   # an ignore pattern keeps areas and ignore (review 2, finding A)
        s0 = self.state()
        self.assertEqual(self.reset("last"), (False, RESET_NO_LAST))
        self.assertEqual(self.state(), s0)
        for to in ("sideways", None, "Last"):
            self.assertEqual(self.reset(to), (False, RESET_BAD_TO), repr(to))
            self.assertEqual(self.state(), s0)
        p = os.path.join(self.root, "defaults.json")
        for content, problem in ((None, DEF_MISSING), (b"{", DEF_PARSE), (b'{"notify_after": "x"}', DEF_VALUE)):
            if content is not None:
                write_bytes(p, content)
            with unittest.mock.patch.object(tracker, "CONFIG_DEFAULT_FILE", p):
                self.assertEqual(self.reset("default"), (False, problem + "; nothing changed."))
            self.assertEqual(self.state(), s0, problem)
        self.assertEqual(self.reset("default"), (True, RESET_DEFAULT_DONE))
        self.assertEqual(self.reset("last"), (True, RESET_LAST_DONE))
        self.assertEqual((read_bytes(self.mfile), os.stat(self.mfile).st_mtime_ns), m0)


class ResetConnections(ConfigHome):
    def test_reset_to_default_moves_first_and_keeps_the_connections(self):
        reset = self.need("reset_config")
        c0 = self.sender()
        m0 = self.read(self.mfile)
        hubs0 = self.hubs_seen()
        self.assertEqual(hubs0, [(HUB, True)])
        prof0 = tracker.profiles()
        self.assertEqual(reset("default"), (True, RESET_DEFAULT_DONE))
        info = self.read(self.mfile)
        self.assertEqual(list(info), ["id", "label", "timezone", "hub_tokens", "hubs", "profiles"])
        for k in ("id", "label", "timezone"):
            self.assertEqual(info[k], m0[k], k)
        self.assertTrue(info["hub_tokens"] == m0["hub_tokens"])   # compared without printing the token
        self.assertEqual(info["hubs"], [{"url": HUB}])
        self.assertEqual(info["profiles"], self.PROFS)
        self.assertEqual(read_bytes(self.cfile), defaults_text())
        self.assertEqual(json.loads(read_bytes(self.last)), {"areas": AREAS})
        self.assertEqual(len(self.baks()), 1)
        self.assertEqual(read_bytes(os.path.join(self.home, self.baks()[0])), c0)
        self.assertEqual(self.tmp_files(), [])
        self.assertEqual(self.hubs_seen(), hubs0)
        self.assertEqual(tracker.profiles(), prof0)
        self.assertFalse(TOK in self.log_text())
        m1 = read_bytes(self.mfile)
        self.assertEqual(reset("last"), (True, RESET_LAST_DONE))
        self.assertEqual(self.read(self.cfile), {"areas": AREAS})
        self.assertEqual(read_bytes(self.mfile), m1)
        self.assertEqual(self.hubs_seen(), hubs0)

    def test_a_failed_move_stops_reset_to_default(self):
        reset = self.need("reset_config")
        self.sender()
        s0 = self.state()
        with unittest.mock.patch.object(tracker, "migrate_connections", return_value=([], "Cannot write X: disk full")):
            self.assertEqual(reset("default"), (False, STOP + "Cannot write X: disk full Nothing changed."))
        self.assertEqual(self.state(), s0)
        with unittest.mock.patch.object(tracker, "migrate_connections", return_value=([], "")):
            self.assertEqual(reset("default"), (False, STOP + STILL + " Nothing changed."))
        self.assertEqual(self.state(), s0)
        self.machine(hubs=[{"url": HUB}], hub_tokens={HUB: TOK})
        self.config({"profiles": self.PROFS, "areas": AREAS})
        s1 = self.state()
        with unittest.mock.patch.object(tracker, "migrate_connections", return_value=([], "")):
            self.assertEqual(reset("default"), (False, STOP + STILL + " Nothing changed."))
        self.assertEqual(self.state(), s1)
        self.config({"hubs": [{"url": HUB}], "profiles": self.PROFS, "areas": AREAS})
        write_bytes(self.mfile, b"{bad")
        s2 = self.state(skip_log=True)
        ok, msg = reset("default")
        self.assertIs(ok, False)
        self.assertTrue(msg.startswith(STOP + "Cannot read "), msg)
        self.assertTrue(msg.endswith("which gives this machine a new id. Nothing changed."), msg)
        self.assertEqual(self.state(skip_log=True), s2)

    def test_an_ignored_copy_is_hidden_and_dropped(self):
        reset = self.need("reset_config")
        c0 = self.sender()
        hubs0 = self.hubs_seen()
        self.assertEqual(tracker.migrate_connections(), (["hubs", "profiles"], ""))
        self.assertEqual(reset("last"), (True, RESET_LAST_DONE))
        self.assertEqual(read_bytes(self.cfile), c0)
        self.assertEqual(tracker.config_state()["keys"], KEYS)
        self.assertEqual(tracker.config_state()["config"], json.loads(c0))
        self.assertEqual(self.hubs_seen(), hubs0)   # the machine file wins
        s1 = self.state()
        self.assertEqual(tracker.set_config_key("hubs", []), (False, KEPT("hubs")))
        self.assertEqual(self.state(), s1)
        m1 = (read_bytes(self.mfile), os.stat(self.mfile).st_mtime_ns)
        self.assertEqual(reset("default"), (True, RESET_DEFAULT_DONE))
        self.assertEqual(self.read(self.cfile), DEFAULTS)
        self.assertEqual(read_bytes(self.last), c0)
        self.assertEqual((read_bytes(self.mfile), os.stat(self.mfile).st_mtime_ns), m1)
        self.assertEqual(self.hubs_seen(), hubs0)


class ResetFailure(ConfigHome):
    def test_a_failed_replace_leaves_whole_files(self):
        reset = self.need("reset_config")
        self.config(dict(OLD, ignore=[]))   # an ignore pattern keeps areas and ignore (review 2, finding A)
        write_json(self.last, {"notify_after": 7})
        c0, l0 = read_bytes(self.cfile), read_bytes(self.last)
        real = os.replace

        def refusing(refuse):
            def fake(src, dst):
                if refuse(dst):
                    raise PermissionError(13, "Access is denied")
                return real(src, dst)
            return unittest.mock.patch.object(os, "replace", fake)
        sleep = unittest.mock.patch.object(tracker.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)
        with refusing(lambda d: self.same(d, self.cfile)):
            ok, msg = reset("last")
        self.assertIs(ok, False)
        self.assertTrue(msg.startswith("Cannot write ") and msg.endswith("; nothing changed."), msg)
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (c0, l0))
        self.assertEqual(self.tmp_files(), [])
        with refusing(lambda d: self.same(d, self.last)):
            ok, msg = reset("last")
        self.assertIs(ok, False)
        self.assertTrue(msg.startswith("Cannot write ") and msg.endswith("; nothing changed."), msg)
        self.assertEqual((read_bytes(self.cfile), read_bytes(self.last)), (c0, l0))
        self.assertEqual(self.tmp_files(), [])
        done = []

        def third(d):
            if self.same(d, self.last):
                return True
            if self.same(d, self.cfile):
                if done:
                    return True
                done.append(d)
            return False
        with refusing(third):
            ok, msg = reset("default")
        self.assertIs(ok, False)
        self.assertTrue(msg.startswith("tracker-config.json was reset, but the old settings could not be kept in "
                                       "tracker-config.json.last: "), msg)
        self.assertEqual(self.read(self.cfile), DEFAULTS)
        self.assertEqual(read_bytes(self.last), l0)
        self.assertEqual(self.tmp_files(), [])


class Locks(ConfigHome):
    def test_two_saves_and_two_mutes_at_once_stick(self):
        mute = self.need("set_notify_mute")
        self.config({})
        self.machine()
        n = self.slow_config_writes()
        r = self.together(lambda: tracker.set_config_key("notify_after", 10),
                          lambda: tracker.set_config_key("ask_paragraphs", 2))
        self.assertEqual([x[0] for x in r], [True, True])
        self.assertEqual(self.read(self.cfile), {"notify_after": 10, "ask_paragraphs": 2})
        r = self.together(lambda: mute(session=SID1), lambda: mute(session=SID2))
        self.assertEqual([x[0] for x in r], [True, True])
        self.assertEqual(sorted(self.read(self.cfile)["notify_mute"]["sessions"]), sorted([SID1, SID2]))
        r = self.together(lambda: tracker.set_config_key("notify_after", 20), lambda: tracker.hub_store(HUB, TOK))
        self.assertIs(r[0][0], True)
        self.assertEqual(r[1], ("added", ""))
        got = self.read(self.cfile)
        self.assertEqual(got["notify_after"], 20)
        self.assertNotIn("hubs", got)
        self.assertEqual(self.read(self.mfile)["hubs"], [{"url": HUB}])
        self.assertTrue(self.read(self.mfile)["hub_tokens"].get(HUB) == TOK)
        self.assertEqual(n["max"], 1)
        self.assertEqual(self.tmp_files(), [])

    def test_a_page_save_racing_the_move_or_a_first_hub_add_loses_nothing(self):
        self.sender()
        n = self.slow_config_writes()
        r = self.together(lambda: tracker.set_config_key("notify_after", 12), tracker.migrate_connections)
        self.assertEqual(r[0], (True, "notify_after saved."))
        self.assertEqual(r[1], (["hubs", "profiles"], ""))
        self.assertEqual(self.read(self.cfile), {"areas": AREAS, "notify_after": 12})
        info = self.read(self.mfile)
        self.assertEqual((info["hubs"], info["profiles"]), ([{"url": HUB}], self.PROFS))
        os.remove(self.cfile)
        n["entered"].clear()
        r = self.together(lambda: tracker.set_config_key("ask_paragraphs", 3),
                          lambda: (n["entered"].wait(5), tracker.hub_store(HUB2, TOK2))[1])
        self.assertEqual(r[0], (True, "ask_paragraphs saved."))
        self.assertEqual(r[1], ("added", ""))
        self.assertEqual(self.read(self.cfile), {"ask_paragraphs": 3})
        self.assertEqual([h["url"] for h in self.read(self.mfile)["hubs"]], [HUB, HUB2])
        os.remove(self.cfile)
        n["entered"].clear()
        r = self.together(lambda: tracker.set_config_key("ask_paragraphs", 4),
                          lambda: (n["entered"].wait(5),
                                   tracker.set_connection("hubs", [{"url": HUB}, {"url": HUB2}, {"url": HUB3}]))[1])
        self.assertIs(r[0][0], True)
        self.assertEqual(r[1], (True, "hubs saved."))
        self.assertEqual(self.read(self.cfile), {"ask_paragraphs": 4})
        self.assertEqual(n["max"], 1)
        self.assertEqual(self.tmp_files(), [])

    def test_a_reset_and_a_mute_at_once(self):
        mute = self.need("set_notify_mute")
        reset = self.need("reset_config")
        self.config(dict(OLD, ignore=[]))   # an ignore pattern keeps areas and ignore (review 2, finding A)
        real = tracker._replace_retry
        entered = threading.Event()
        held = []

        def slow_replace(tmp, dst):
            if not held and self.same(dst, self.cfile):
                held.append(tracker._config_lock.locked())
                entered.set()
                time.sleep(0.3)
            return real(tmp, dst)
        out = {}

        def run_r():
            out["r"] = reset("default")

        def run_m():
            out["entered"] = entered.wait(5)
            out["m"] = mute(session=SID1)
        with unittest.mock.patch.object(tracker, "_replace_retry", slow_replace):
            threads = [threading.Thread(target=run_r), threading.Thread(target=run_m)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(30)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertIs(out["entered"], True)
        self.assertEqual(held, [True])
        self.assertIs(out["r"][0], True)
        self.assertEqual(out["m"], (True, S_MUTED))
        self.assertEqual(self.read(self.cfile), dict(DEFAULTS, notify_mute={"areas": [], "sessions": [SID1]}))

    def test_lock_rules(self):
        mute = self.need("set_notify_mute")
        reset = self.need("reset_config")
        out = {}

        def readers():
            out["a"] = (tracker.config_state(), tracker.read_config(), tracker.config_defaults(),
                        tracker.notify_kinds(tracker.read_config()), tracker.notify_mute(tracker.read_config()))

        def writers():
            out["b"] = (tracker.set_config_key("notify_after", 11), mute(session=SID3), reset("last"))
        tracker._config_lock.acquire()
        try:
            t = threading.Thread(target=readers)
            t.start()
            t.join(5)
            self.assertFalse(t.is_alive(), "a reader waited for _config_lock")
        finally:
            tracker._config_lock.release()
        self.config(OLD)
        tracker._machine_lock.acquire()
        try:
            t = threading.Thread(target=writers)
            t.start()
            t.join(10)
            self.assertFalse(t.is_alive(), "a page writer waited for _machine_lock")
        finally:
            tracker._machine_lock.release()
        self.assertEqual((out["b"][0][0], out["b"][1][0]), (True, True))
        self.assertIs(tracker._config_lock.acquire(blocking=False), True)
        try:
            self.assertIs(tracker._config_lock.acquire(blocking=False), False)   # not re-entrant
        finally:
            tracker._config_lock.release()
        self.config(OLD)
        seen = []
        real_move, real_replace = tracker.migrate_connections, tracker._replace_retry

        def move():
            seen.append(("move", tracker._config_lock.locked(), tracker._machine_lock.locked()))
            return real_move()

        def replace(tmp, dst):
            if self.same(dst, self.cfile):
                seen.append(("replace", tracker._machine_lock.locked()))
            return real_replace(tmp, dst)
        with unittest.mock.patch.object(tracker, "migrate_connections", move), \
                unittest.mock.patch.object(tracker, "_replace_retry", replace):
            self.assertIs(reset("default")[0], True)
        self.assertEqual(seen[0], ("move", False, False))
        replaces = [s for s in seen if s[0] == "replace"]
        self.assertTrue(replaces)
        self.assertTrue(all(s == ("replace", False) for s in replaces), seen)


class AreasWrite(ConfigHome):
    def test_areas_write_holds_the_lock_and_keeps_dated_copies(self):
        ev = [{"event": "start", "session_id": sid, "cwd": cwd, "entrypoint": "cli"}
              for sid, cwd in (("1", "C:/w/a"), ("2", "C:/w/b"))]
        write_jsonl(os.path.join(self.home, "session-events.jsonl"), ev)
        self.config({"ignore": ["C:/skip"], "notify_after": 7})
        b1 = read_bytes(self.cfile)
        real = tracker._write_config
        held = []
        entered = threading.Event()

        def wrapped(*a, **kw):
            held.append(tracker._config_lock.locked())
            entered.set()
            time.sleep(0.3)
            return real(*a, **kw)
        areas = [{"name": "w", "env": "windows", "folders": ["C:/w"]}]
        with unittest.mock.patch.object(tracker, "wsl_config", return_value=None), \
                unittest.mock.patch.object(tracker, "_write_config", wrapped), \
                unittest.mock.patch("sys.stdout", io.StringIO()):
            r = self.together(lambda: tracker.cmd_areas(["--suggest", "--write"]),
                              lambda: (entered.wait(5), tracker.set_config_key("notify_after", 9))[1])
        self.assertEqual(r, [0, (True, "notify_after saved.")])
        self.assertEqual(held, [True, True])
        self.assertEqual(self.read(self.cfile), {"ignore": ["C:/skip"], "notify_after": 9, "areas": areas})
        self.assertEqual(len(self.baks()), 1)   # cmd_areas keeps its dated copy; the page save makes none
        self.assertEqual(read_bytes(os.path.join(self.home, self.baks()[0])), b1)
        self.assertEqual(json.loads(read_bytes(self.last)), {"ignore": ["C:/skip"], "notify_after": 7, "areas": areas})
        self.assertIs(os.path.exists(self.mfile), False)


class DocString(unittest.TestCase):
    def test_docstring_names_the_new_keys_and_files(self):
        for name in ("notify_kinds", "notify_mute", "tracker-config.json.last", "tracker-config.default.json"):
            self.assertIn(name, tracker.__doc__)


if __name__ == "__main__":
    unittest.main()
