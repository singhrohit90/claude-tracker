"""Tests for profiles and the machine file in the page server (tracker_web.py; phase 1, plan 01-04).
Run: python -m unittest discover -s tests -p "test_web_profiles.py"

Every test works in its own temp folder: TRACKER_HOME is patched in every in-process test and set in every
subprocess, CLAUDE_CONFIG_DIR is removed from both, and the profile folders are absolute temp paths. Nothing here
reads or writes the real ~/.claude or ~/.claude-work, and no test talks to a page server on the default port.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import datetime as dt
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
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

T0 = dt.datetime(2026, 11, 29, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
MS = int(T0.timestamp() * 1000)
INTENT_KEYS = {"at", "session_id", "intent", "name", "cwd", "by"}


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


def publish(url, title, m, **kw):
    r = {"artifact_id": "x", "url": url, "title": title, "version": f"v{m}", "seq": 1, **kw}
    return json.dumps({"type": "user", "timestamp": f"2026-11-29T10:{m:02d}:00.000Z", "toolUseResult": r}) + "\n"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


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
    with open(file, "w", encoding="utf-8") as f:
        f.write(text)


def read_lines(file):
    with open(file, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def read_bytes(file):
    with open(file, "rb") as f:
        return f.read()


def child_env(home, **extra):
    """os.environ for a child process: TRACKER_HOME = home, never CLAUDE_CONFIG_DIR or TRACKER_BACKUP."""
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "TRACKER_BACKUP")}
    env["TRACKER_HOME"] = home
    env.update(extra)
    return env


def items_of(snap):
    """Every session item of a snapshot, group by group."""
    return [i for g in snap["groups"].values() for i in g]


# ---------------------------------------------------------------- Task 1: a real page server over two profiles

class TracerServer(unittest.TestCase):
    """One real `tracker.py serve --no-browser` per test: personal = <tmp>/.claude (TRACKER_HOME, the default
    folder), work = <tmp>/.claude-work."""
    WORK = "work"
    MACHINE = "office laptop"
    MACHINE_ID = "0123456789abcdef0123456789abcdef"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.personal = os.path.join(self.tmp, ".claude")
        self.work = os.path.join(self.tmp, ".claude-work")
        self.proj_p = os.path.join(self.tmp, "proj-p")
        self.proj_w = os.path.join(self.tmp, "proj-w")
        for d in (self.personal, self.work, self.proj_p, self.proj_w):
            os.makedirs(d)
        write_jsonl(os.path.join(self.personal, "session-events.jsonl"),
                    [start("webp-p1", 0, cwd=self.proj_p), end("webp-p1", 5)])
        write_jsonl(os.path.join(self.work, "session-events.jsonl"),
                    [start("webp-w1", 10, cwd=self.proj_w), end("webp-w1", 15)])
        write_text(os.path.join(self.work, "projects", "p", "webp-w1.jsonl"),
                   publish("https://claude.ai/artifact/webp-w", "work page", 12))
        write_json(os.path.join(self.work, "session-cost", "webp-w1.json"), {"cost_usd": 1.5})
        write_json(os.path.join(self.personal, "tracker-legacy.json"), [{"name": "Old one", "cwd": self.tmp}])
        self.machine = os.path.join(self.personal, "tracker-machine.json")
        write_json(self.machine, {"id": self.MACHINE_ID, "label": self.MACHINE, "timezone": "UTC"})
        self.machine_bytes = read_bytes(self.machine)

    def two(self):
        return {"profiles": [{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": self.WORK}],
                "diff": {"command": ""}}

    def serve(self, config=None):
        """Write the config (two profiles unless given) and start the server; stopped before the folder goes."""
        write_json(os.path.join(self.personal, "tracker-config.json"), self.two() if config is None else config)
        port = free_port()
        self.base = f"http://127.0.0.1:{port}"
        proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "tracker.py"), "serve", "--no-browser"],
                                env=child_env(self.personal, TRACKER_PORT=str(port)),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def stop():
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(5)
        self.addCleanup(stop)   # added after the folder's cleanup, so it runs first
        for _ in range(100):
            try:
                with urllib.request.urlopen(self.base + "/ping", timeout=1):
                    return
            except OSError:
                time.sleep(0.1)
        self.fail("the test page server never answered /ping")

    def get(self, route):
        with urllib.request.urlopen(self.base + route, timeout=10) as r:
            return r.read().decode("utf-8")

    def sessions(self):
        return json.loads(self.get("/api/sessions"))

    def post(self, route, body):
        token = re.search(r'const TOKEN="([^"]+)"', self.get("/")).group(1)
        req = urllib.request.Request(self.base + route, method="POST",
                                     data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                     headers={"Content-Type": "application/json", "X-Tracker-Token": token})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8") or "{}")

    def test_one_session_id_in_two_folders_is_two_rows_with_one_set_of_comments(self):
        # a session copied from one folder to the other: the page must cope with two rows of one ID (#62)
        for folder, cwd in ((self.personal, self.proj_p), (self.work, self.proj_w)):
            with open(os.path.join(folder, "session-events.jsonl"), "a", encoding="utf-8") as f:
                f.write("".join(json.dumps(r) + "\n" for r in (start("webp-both", 20, cwd=cwd), end("webp-both", 25))))
        self.serve()
        both = lambda: [i for i in items_of(self.sessions()) if i["id"] == "webp-both"]
        self.assertEqual(sorted(i["profile"] for i in both()), ["personal", self.WORK])
        _, answer = self.post("/api/comment", {"kind": "session", "id": "webp-both", "profile": self.WORK, "text": "n"})
        self.assertEqual([[c["text"] for c in i["comments"]] for i in both()], [["n"], ["n"]])
        _, answer = self.post("/api/comment", {"kind": "session", "id": "webp-both", "profile": "personal",
                                               "delete": answer["comments"][0]["id"]})
        self.assertEqual((answer["ok"], [i["comments"] for i in both()]), (True, [[], []]))

    def test_snapshot_and_dismiss_reach_the_work_folder(self):
        # 05.1-06 (pitfall 16): the profiles are in tracker-machine.json, where the server start would move them
        write_json(self.machine, {"id": self.MACHINE_ID, "label": self.MACHINE, "timezone": "UTC",
                                  "profiles": self.two()["profiles"]})
        self.machine_bytes = read_bytes(self.machine)
        self.serve({"diff": {"command": ""}})
        snap = self.sessions()
        got = {i["id"]: i for i in items_of(snap)}
        self.assertTrue({"webp-p1", "webp-w1"} <= set(got), sorted(got))
        w, p = got["webp-w1"], got["webp-p1"]
        self.assertEqual((w.get("profile"), p.get("profile")), (self.WORK, "personal"))
        self.assertEqual((w.get("machine"), p.get("machine")), (self.MACHINE, self.MACHINE))
        self.assertEqual(snap.get("machine"), self.MACHINE)
        self.assertEqual(snap.get("profiles"), ["personal", self.WORK])
        # PROF-02: the work folder's transcripts and costs reach the page; the personal row gets neither
        self.assertEqual([a.get("title") for a in w["artifacts"]], ["work page"])
        self.assertEqual(w.get("cost"), 1.5)
        self.assertEqual((p["artifacts"], p.get("cost")), ([], None))
        for i in items_of(snap):
            self.assertNotIn("source_dir", i)
        self.assertTrue(snap["legacy"])
        for i in snap["legacy"] + snap["batch"]:
            self.assertNotIn("source_dir", i)
            self.assertNotIn("machine", i)
            self.assertNotIn("profile", i)
        status, answer = self.post("/api/dismiss", {"kind": "session", "id": "webp-w1", "profile": self.WORK})
        self.assertEqual((status, answer.get("ok")), (200, True), answer)
        lines = read_lines(os.path.join(self.work, "session-intent.jsonl"))
        self.assertEqual(len(lines), 1)
        self.assertEqual(set(lines[0]), INTENT_KEYS)
        self.assertEqual((lines[0]["session_id"], lines[0]["intent"], lines[0]["by"], lines[0]["cwd"]),
                         ("webp-w1", "done", "dismiss", self.proj_w))
        self.assertFalse(os.path.exists(os.path.join(self.personal, "session-intent.jsonl")))
        snap = self.sessions()
        done = {i["id"]: i for i in snap["groups"]["done"]}
        self.assertIn("webp-w1", done)
        self.assertEqual(done["webp-w1"].get("profile"), self.WORK)
        self.assertNotIn("webp-p1", done)
        self.assertEqual(read_bytes(self.machine), self.machine_bytes)

    def test_bad_profiles_config_still_answers_200(self):
        self.serve({"profiles": "x", "diff": {"command": ""}})
        with urllib.request.urlopen(self.base + "/api/sessions", timeout=10) as r:
            self.assertEqual(r.status, 200)
            snap = json.loads(r.read().decode("utf-8"))
        self.assertEqual(snap.get("profiles"), [])
        got = {i["id"]: i for i in items_of(snap)}
        self.assertIn("webp-p1", got)
        self.assertEqual(got["webp-p1"].get("profile"), "")
        self.assertNotIn("webp-w1", got)


class TracerServerNonAscii(TracerServer):
    WORK = "w\u00f6rk"
    MACHINE = "\u00f6" * 20 + " \U0001f9ea\u5de5\u4f5c"   # 24 code points

    def test_the_labels_are_24_code_points_or_fewer(self):
        self.assertEqual(len(self.MACHINE), 24)


# ---------------------------------------------------------------- Task 1: no profiles = the pre-v2 snapshot

def _git(*a):
    try:
        r = subprocess.run(["git", "-C", ROOT, *a], capture_output=True, text=True)
    except OSError:
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def _baseline():
    """The commit before v2 (8a54348) as seen from HEAD, or None when it cannot be
    found or equals HEAD."""
    head = _git("rev-parse", "HEAD")
    base = _git("merge-base", "HEAD", "8a54348b714e815dcbb9823a7865ab0463c46932")   # main before v2
    return base if head and base and base != head else None


SNAPSHOT_SCRIPT = ("import json, sys\n"
                   "sys.path.insert(0, sys.argv[1])\n"
                   "import tracker_web\n"
                   "print(json.dumps([tracker_web.snapshot(False, True), tracker_web.snapshot(True, True)],"
                   " default=str))\n")


class GoldenSnapshot(unittest.TestCase):
    """With no "profiles" and no machine file, snapshot() equals the pre-v2 one apart from the new keys."""

    @classmethod
    def setUpClass(cls):
        cls.base = _baseline()
        if not cls.base:
            raise unittest.SkipTest("no baseline commit (no git, commit 8a54348 missing, or HEAD is that commit)")
        cls.tmp = tempfile.mkdtemp()
        cls.code = os.path.join(cls.tmp, "old")
        os.makedirs(cls.code)
        for name in ("tracker.py", "tracker_web.py"):
            old = subprocess.run(["git", "-C", ROOT, "show", cls.base + ":" + name], capture_output=True)
            if old.returncode != 0 or not old.stdout:
                shutil.rmtree(cls.tmp, True)
                raise unittest.SkipTest(f"cannot read the baseline {name}")
            with open(os.path.join(cls.code, name), "wb") as f:
                f.write(old.stdout)
        cls.home = os.path.join(cls.tmp, ".claude")
        cls.fixture()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    @classmethod
    def fixture(cls):
        h, tmp = cls.home, cls.tmp
        proj = os.path.join(tmp, "proj")
        os.makedirs(proj)
        write_text(os.path.join(proj, "HANDOFF.md"), "Owner: webp-g2 (g2)\n## Next steps\n1. do the thing\n")
        write_jsonl(os.path.join(h, "session-events.jsonl"), [
            start("webp-g1", 0, pid=0, cwd=tmp), end("webp-g1", 5, pid=0),
            start("webp-g2", 10, pid=0, cwd=proj), end("webp-g2", 15, pid=0),
            start("webp-g3", 20, pid=0, cwd=tmp), end("webp-g3", 25, pid=0),
            start("webp-g4", 30, pid=41, cwd=tmp), end("webp-g4", 35, reason="clear", pid=41),
            start("webp-g5", 35, pid=41, source="clear", cwd=tmp), end("webp-g5", 40, pid=41)])
        write_jsonl(os.path.join(h, "session-intent.jsonl"), [
            intent("webp-g2", 16, "park", name="parked one"), intent("webp-g3", 26, "done", name="done one")])
        write_json(os.path.join(h, "session-cost", "webp-g1.json"), {"cost_usd": 0.5})
        for n in range(2, 6):   # RES-01: every row has a conversation (webp-g1's is written below)
            write_text(os.path.join(h, "projects", "p", f"webp-g{n}.jsonl"), "{}\n")
        write_text(os.path.join(h, "projects", "p", "webp-g1.jsonl"),
                   publish("https://claude.ai/artifact/webp-g", "golden page", 3))
        write_json(os.path.join(h, "tracker-legacy.json"),
                   [{"name": "Old one", "cwd": tmp}, {"name": "v4.1 batch", "cwd": tmp}])
        write_json(os.path.join(h, "tracker-comments.json"),
                   {"webp-g1": [{"id": "c1", "at": at(6), "text": "a note"}]})
        write_json(os.path.join(h, "tracker-config.json"),
                   {"areas": [{"name": "one", "env": "windows", "folders": [tmp]}], "diff": {"command": ""}})
        root = os.path.join(tmp, "root")
        wh = os.path.join(root, "home", "u", ".claude")
        write_json(os.path.join(h, "tracker-wsl.json"), {"distro": "D", "user": "u", "root": root})
        write_jsonl(os.path.join(wh, "session-events.jsonl"),
                    [start("webp-gx", 0, pid=77, cwd="/home/u/proj"), end("webp-gx", 5, pid=77)])

    def run_snapshot(self, codedir):
        r = subprocess.run([sys.executable, "-c", SNAPSHOT_SCRIPT, codedir], cwd=codedir,
                           env=child_env(self.home), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    @staticmethod
    def drop(snap):
        snap = {k: v for k, v in snap.items() if k not in ("generated", "run", "machine", "profiles", "version", "marks")}
        snap["groups"] = {g: [{k: v for k, v in i.items() if k not in
                               ("machine", "profile", "no_conversation", "earlier", "aborted", "stale", "typed",
                                "nothing_yet")}
                              for i in items]
                          for g, items in snap["groups"].items()}
        return snap

    def test_no_profiles_snapshot_equals_the_baseline(self):
        old = self.run_snapshot(self.code)
        new = self.run_snapshot(ROOT)
        ids = {i["id"] for i in items_of(old[1])}
        self.assertTrue({"webp-g1", "webp-g2", "webp-g3", "webp-gx"} <= ids, sorted(ids))   # the fixture is read
        self.assertTrue(old[0]["legacy"] and old[0]["batch"])
        self.assertTrue(any(i["host"] == "wsl" for i in items_of(old[1])))
        self.assertEqual([self.drop(s) for s in new], [self.drop(s) for s in old])
        self.assertFalse(os.path.exists(os.path.join(self.home, "tracker-machine.json")))


# ---------------------------------------------------------------- in-process base (Tasks 2 and 3)

# module state that the other test files also use (one process runs every test file)
_T_STATE = ("_alias", "_last_good", "_last_good_by", "_found", "_ask_files", "_ask_text", "_wsl_projects",
            "_profile_projects")
_W_STATE = ("_repos_cache", "_diff_cache", "_page_wsl", "_refused", "_areas_seen")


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


class InProcess(unittest.TestCase):
    """personal = <tmp>/.claude (TRACKER_HOME, the default folder), work = <tmp>/.claude-work; tracker and
    tracker_web module state restored after each test; no diff command looked up."""
    machine_written = False

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.personal = os.path.join(self.tmp, ".claude")
        self.work = os.path.join(self.tmp, ".claude-work")
        self.proj_p = os.path.join(self.tmp, "proj-p")
        self.proj_w = os.path.join(self.tmp, "proj-w")
        for d in (self.personal, self.work, self.proj_p, self.proj_w):
            os.makedirs(d)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.personal})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)   # patch.dict puts it back
        os.environ.pop("TRACKER_BACKUP", None)
        diff = unittest.mock.patch.object(tracker_web, "diff_installed", return_value=False)
        diff.start()
        self.addCleanup(diff.stop)
        _save_state(self, tracker, _T_STATE)
        _save_state(self, tracker_web, _W_STATE)
        tracker._alias, tracker._last_good = {}, {}
        tracker._last_good_by.clear()
        tracker._found.clear()
        tracker._ask_files.clear()
        tracker._ask_text.clear()

    def config(self, **kw):
        write_json(os.path.join(self.personal, "tracker-config.json"), dict(kw, diff={"command": ""}))

    def two(self, reverse=False, work_label="work"):
        p = [{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": work_label}]
        self.config(profiles=p[::-1] if reverse else p)

    def events(self, folder, *rows):
        write_jsonl(os.path.join(folder, "session-events.jsonl"), rows)

    def intents_of(self, folder):
        f = os.path.join(folder, "session-intent.jsonl")
        return read_lines(f) if os.path.exists(f) else []

    def machine_file(self, text):
        self.machine_written = True
        write_text(os.path.join(self.personal, "tracker-machine.json"), text)

    def wsl_root(self, sid="webp-l1"):
        root = os.path.join(self.tmp, "root")
        wh = os.path.join(root, "home", "u", ".claude")
        os.makedirs(os.path.join(wh, "sessions"))
        os.makedirs(os.path.join(root, "home", "u", "proj"))
        write_json(os.path.join(self.personal, "tracker-wsl.json"), {"distro": "D", "user": "u", "root": root})
        self.events(wh, start(sid, 0, pid=77, cwd="/home/u/proj"), end(sid, 5, pid=77))

    def snap(self):
        return tracker_web.snapshot(True, True)

    def items(self, snap=None):
        return items_of(snap or self.snap())

    def tearDown(self):
        # D-21: snapshot, dismiss, comment and row_of never create the machine file
        if not self.machine_written:
            self.assertFalse(os.path.exists(os.path.join(self.personal, "tracker-machine.json")))


class ProfilesFixture(InProcess):
    """personal: webp-s1 and webp-p1 (cwd proj-p); work: webp-s1 at the same times and webp-w1 (cwd proj-w)."""

    def setUp(self):
        super().setUp()
        self.events(self.personal, start("webp-s1", 0, cwd=self.proj_p), end("webp-s1", 5),
                    start("webp-p1", 10, cwd=self.proj_p), end("webp-p1", 15))
        self.events(self.work, start("webp-s1", 0, cwd=self.proj_w), end("webp-s1", 5),
                    start("webp-w1", 20, cwd=self.proj_w), end("webp-w1", 25))
        self.two()

    def state(self):
        """Every file of both folders with its bytes (only the files a dismiss or comment could write)."""
        out = {}
        for d in (self.personal, self.work):
            out[d] = sorted(os.listdir(d))
            for name in ("session-intent.jsonl", "tracker-comments.json"):
                f = os.path.join(d, name)
                out[(d, name)] = read_bytes(f) if os.path.exists(f) else None
        return out


class MatchByProfile(ProfilesFixture):
    def test_row_of_picks_the_row_of_the_named_profile(self):
        body = {"kind": "session", "id": "webp-s1"}
        self.assertEqual(tracker_web.row_of(dict(body, profile="work")), (self.proj_w, ""))
        self.assertEqual(tracker_web.row_of(dict(body, profile="personal")), (self.proj_p, ""))
        self.assertEqual(tracker_web.row_of(body), (self.proj_p, ""))                  # first in config order
        self.assertEqual(tracker_web.row_of(dict(body, profile=None)), (self.proj_p, ""))
        self.assertEqual(tracker_web.folder_of(dict(body, profile="work")), (self.proj_w, ""))

    def test_unknown_profile_finds_nothing(self):
        before = self.state()
        for bad in ("nope", "Work", 5, True, ["work"], {"a": 1}, self.work, "wörk"):
            body = {"kind": "session", "id": "webp-s1", "profile": bad}
            self.assertEqual(tracker_web.row_of(body), (None, ""), bad)
            self.assertEqual(tracker_web.comment(dict(body, text="x")), (False, "not found"), bad)
            self.assertEqual(tracker_web.dismiss(body), (False, "not found or still running"), bad)
        self.assertEqual(self.state(), before)

    def test_dismiss_writes_into_the_named_profiles_folder(self):
        ok, _ = tracker_web.dismiss({"kind": "session", "id": "webp-s1", "profile": "work"})
        self.assertTrue(ok)
        lines = self.intents_of(self.work)
        self.assertEqual(len(lines), 1)
        self.assertEqual(set(lines[0]), INTENT_KEYS)
        self.assertEqual((lines[0]["session_id"], lines[0]["intent"], lines[0]["by"], lines[0]["cwd"]),
                         ("webp-s1", "done", "dismiss", self.proj_w))
        self.assertFalse(os.path.exists(os.path.join(self.personal, "session-intent.jsonl")))
        rows = {(r["profile"], r["id"]): r for r in tracker.collect(show_all=True)[0]}
        self.assertEqual(rows[("work", "webp-s1")]["state"], "done")
        self.assertNotEqual(rows[("personal", "webp-s1")]["state"], "done")

    def test_body_without_profile_picks_the_first_profile_in_config_order(self):
        self.assertTrue(tracker_web.dismiss({"kind": "session", "id": "webp-s1"})[0])
        self.assertEqual([l["session_id"] for l in self.intents_of(self.personal)], ["webp-s1"])
        self.assertEqual(self.intents_of(self.work), [])
        self.two(reverse=True)
        self.assertTrue(tracker_web.dismiss({"kind": "session", "id": "webp-s1"})[0])
        self.assertEqual([l["session_id"] for l in self.intents_of(self.work)], ["webp-s1"])
        self.assertEqual(len(self.intents_of(self.personal)), 1)

    def test_comment_matches_the_profile(self):
        ok, msg = tracker_web.comment({"kind": "session", "id": "webp-w1", "profile": "work", "text": "check"})
        self.assertTrue(ok, msg)
        self.assertIn("check", [c.get("text") for c in msg["comments"]])
        with open(os.path.join(self.personal, "tracker-comments.json"), encoding="utf-8") as f:
            self.assertIn("webp-w1", json.load(f))
        self.assertFalse(os.path.exists(os.path.join(self.work, "tracker-comments.json")))
        w = next(i for i in self.items() if i["id"] == "webp-w1")
        self.assertIn("check", [c.get("text") for c in w["comments"]])
        self.assertEqual(tracker_web.comment({"kind": "session", "id": "webp-w1", "profile": "personal",
                                              "text": "no"}), (False, "not found"))
        ok, msg = tracker_web.comment({"kind": "session", "id": "webp-w1", "text": "again"})
        self.assertTrue(ok, msg)
        self.assertEqual([c.get("text") for c in msg["comments"]], ["check", "again"])

    def test_wsl_row_dismiss_goes_to_the_default_folder(self):
        self.wsl_root()
        item = next(i for i in self.items() if i["id"] == "webp-l1")
        self.assertEqual((item["host"], item.get("profile")), ("wsl", ""))
        ok, msg = tracker_web.dismiss({"kind": "session", "id": "webp-l1", "profile": ""})
        self.assertTrue(ok, msg)
        self.assertEqual([l["session_id"] for l in self.intents_of(self.personal)], ["webp-l1"])
        self.assertEqual(self.intents_of(self.work), [])
        rows = {r["id"]: r for r in tracker.collect(show_all=True)[0] if r["host"] == "wsl"}
        self.assertEqual(rows["webp-l1"]["state"], "done")

    def test_profile_match_is_exact_code_points(self):
        self.two(work_label="wörk")
        before = self.state()
        self.assertEqual(tracker_web.dismiss({"kind": "session", "id": "webp-w1", "profile": "wörk"}),
                         (False, "not found or still running"))
        self.assertEqual(self.state(), before)
        self.assertTrue(tracker_web.dismiss({"kind": "session", "id": "webp-w1", "profile": "wörk"})[0])
        self.assertEqual([l["session_id"] for l in self.intents_of(self.work)], ["webp-w1"])


def _keys_at_any_depth(v):
    if isinstance(v, dict):
        return set(v) | {k for x in v.values() for k in _keys_at_any_depth(x)}
    if isinstance(v, list):
        return {k for x in v for k in _keys_at_any_depth(x)}
    return set()


class SnapshotProfiles(ProfilesFixture):
    def test_two_profiles_top_level_items_and_order(self):
        snap = self.snap()
        self.assertEqual(snap.get("profiles"), ["personal", "work"])
        self.assertEqual(snap.get("machine"), tracker.default_label())
        s1 = [i for i in self.items(snap) if i["id"] == "webp-s1"]
        self.assertEqual([(i.get("profile"), i["cwd"]) for i in s1], [("personal", self.proj_p), ("work", self.proj_w)])
        group = next(g for g in snap["groups"].values() if any(i["id"] == "webp-s1" for i in g))
        self.assertEqual([i.get("profile") for i in group if i["id"] == "webp-s1"], ["personal", "work"])
        self.assertNotIn("source_dir", _keys_at_any_depth(json.loads(json.dumps(snap, default=str))))
        self.two(reverse=True)
        snap = self.snap()
        self.assertEqual(snap.get("profiles"), ["work", "personal"])
        group = next(g for g in snap["groups"].values() if any(i["id"] == "webp-s1" for i in g))
        self.assertEqual([i.get("profile") for i in group if i["id"] == "webp-s1"], ["work", "personal"])

    def test_a_missing_profile_folder_adds_nothing(self):
        self.config(profiles=[{"dir": self.personal, "label": "personal"},
                              {"dir": os.path.join(self.tmp, "missing"), "label": "work"}])
        snap = self.snap()
        self.assertEqual(snap.get("profiles"), ["personal", "work"])
        self.assertEqual({i.get("profile") for i in self.items(snap)}, {"personal"})

    def test_exactly_one_configured_profile(self):
        self.config(profiles=[{"dir": self.work, "label": "work"}])
        snap = self.snap()
        self.assertEqual(snap.get("profiles"), [])
        got = {i["id"]: i for i in self.items(snap)}
        self.assertEqual(set(got), {"webp-s1", "webp-w1"})
        self.assertEqual({i.get("profile") for i in got.values()}, {""})
        self.assertEqual(got["webp-s1"]["cwd"], self.proj_w)
        self.assertTrue(tracker_web.dismiss({"kind": "session", "id": "webp-w1", "profile": ""})[0])
        self.assertEqual([l["session_id"] for l in self.intents_of(self.work)], ["webp-w1"])
        self.assertEqual(self.intents_of(self.personal), [])

    def test_no_profiles(self):
        self.config()
        snap = self.snap()
        self.assertEqual(snap.get("profiles"), [])
        self.assertEqual(snap.get("machine"), tracker.default_label())
        got = {i["id"]: i for i in self.items(snap)}
        self.assertNotIn("webp-w1", got)
        self.assertEqual({i.get("profile") for i in got.values()}, {""})
        self.assertEqual({i.get("machine") for i in got.values()}, {tracker.default_label()})
        self.assertTrue(tracker_web.dismiss({"kind": "session", "id": "webp-p1", "profile": ""})[0])
        self.assertEqual(len(self.intents_of(self.personal)), 1)
        self.assertTrue(tracker_web.dismiss({"kind": "session", "id": "webp-s1"})[0])
        self.assertEqual([l["session_id"] for l in self.intents_of(self.personal)], ["webp-p1", "webp-s1"])
        self.assertEqual(self.intents_of(self.work), [])

    def test_malformed_profiles_never_break_the_snapshot(self):
        for bad in ("x", {}, [5], [{"dir": "relative", "label": "a"}], [{"dir": self.work, "label": ""}]):
            self.config(profiles=bad)
            snap = self.snap()
            json.dumps(snap, default=str)
            self.assertEqual(snap.get("profiles"), [], bad)
        self.config(profiles=[5, {"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": "work"}])
        self.assertEqual(self.snap().get("profiles"), ["personal", "work"])

    def test_machine_label_from_the_file(self):
        self.machine_file(json.dumps({"id": "0123456789abcdef0123456789abcdef", "label": "office laptop",
                                      "timezone": "UTC"}))
        snap = self.snap()
        self.assertEqual(snap.get("machine"), "office laptop")
        self.assertEqual({i.get("machine") for i in self.items(snap)}, {"office laptop"})

    def test_an_unreadable_machine_file_gives_the_default_label_and_keeps_its_bytes(self):
        self.machine_file("{")
        snap = self.snap()
        self.assertEqual(snap.get("machine"), tracker.default_label())
        self.assertEqual({i.get("machine") for i in self.items(snap)}, {tracker.default_label()})
        self.assertEqual(read_bytes(os.path.join(self.personal, "tracker-machine.json")), b"{")


# ---------------------------------------------------------------- Task 3: the machine file at server start

class ServeMachineFile(InProcess):
    """_serve in-process with a stub server: nothing binds a port, pings the default port or opens a page."""
    machine_written = True   # these tests are about creating it

    def setUp(self):
        super().setUp()
        self.order = []
        self.file = os.path.join(self.personal, "tracker-machine.json")
        for name, value in (("already_running", lambda: False), ("Server", self.stub()),
                            ("notifier", lambda *a, **kw: None), ("sweep_temp", lambda *a, **kw: None),
                            ("say", lambda *a, **kw: None),
                            ("show_page", unittest.mock.Mock(side_effect=AssertionError("show_page")))):
            p = unittest.mock.patch.object(tracker_web, name, value)
            p.start()
            self.addCleanup(p.stop)

    def stub(self, fail=False):
        order = self.order

        class Stub:
            def __init__(self, *a):
                if fail:
                    raise OSError("cannot bind")
                order.append("bind")

            def serve_forever(self):
                order.append("serve")

            def server_close(self):
                pass
        return Stub

    def log(self):
        f = os.path.join(self.personal, "tracker.log")
        if not os.path.exists(f):
            return ""
        with open(f, encoding="utf-8") as fh:
            return fh.read()

    def test_serve_creates_the_machine_file_after_the_bind(self):
        real = tracker.ensure_machine

        def ensure():
            self.order.append("machine")
            return real()
        with unittest.mock.patch.object(tracker, "ensure_machine", ensure):
            self.assertEqual(tracker_web._serve(["--no-browser"]), 0)
        self.assertTrue(os.path.exists(self.file))
        with open(self.file, encoding="utf-8") as f:
            info = json.load(f)
        self.assertEqual(set(info), {"id", "label", "timezone", "new_install"})
        self.assertRegex(info["id"], r"^[0-9a-f]{32}$")
        self.assertEqual(info["label"], tracker.default_label())
        self.assertTrue(tracker.valid_timezone(info["timezone"]))
        self.assertEqual(self.order, ["bind", "machine", "serve"])
        self.assertNotIn("tracker-machine.json", self.log())   # a successful creation logs nothing
        before = read_bytes(self.file)
        self.assertEqual(tracker_web._serve(["--no-browser"]), 0)   # a restart keeps it
        self.assertEqual(read_bytes(self.file), before)

    def test_an_existing_file_keeps_its_bytes(self):
        write_json(self.file, {"id": "0123456789abcdef0123456789abcdef", "label": "office laptop",
                               "timezone": "UTC"})
        before = read_bytes(self.file)
        self.assertEqual(tracker_web._serve(["--no-browser"]), 0)
        self.assertEqual(read_bytes(self.file), before)
        self.assertNotIn("tracker-machine.json", self.log())

    def test_an_unreadable_file_keeps_its_bytes_and_is_logged(self):
        write_text(self.file, "{")
        self.assertEqual(tracker_web._serve(["--no-browser"]), 0)
        self.assertEqual(read_bytes(self.file), b"{")
        self.assertEqual(len([l for l in self.log().splitlines() if "tracker-machine.json" in l]), 1, self.log())
        self.assertIn("serve", self.order)

    def test_a_failing_ensure_machine_never_stops_the_server(self):
        with unittest.mock.patch.object(tracker, "ensure_machine", side_effect=RuntimeError("boom")):
            self.assertEqual(tracker_web._serve(["--no-browser"]), 0)
        self.assertIn("serve", self.order)
        self.assertIn("boom", self.log())
        self.assertFalse(os.path.exists(self.file))

    def test_nothing_is_created_when_another_server_runs(self):
        with unittest.mock.patch.object(tracker_web, "already_running", lambda: True):
            self.assertEqual(tracker_web._serve(["--no-browser"]), 0)
        self.assertFalse(os.path.exists(self.file))
        self.assertEqual(self.order, [])

    def test_nothing_is_created_when_the_bind_fails(self):
        with unittest.mock.patch.object(tracker_web, "Server", self.stub(fail=True)), \
                unittest.mock.patch.object(tracker_web.time, "sleep", lambda s: None):
            with self.assertRaises(OSError):
                tracker_web._serve(["--no-browser"])
        self.assertFalse(os.path.exists(self.file))

    def test_four_starts_at_once_and_a_restart_make_one_file(self):
        import threading
        results, errors = [], []

        def run():
            try:
                results.append(tracker_web._serve(["--no-browser"]))
            except BaseException as e:   # noqa: B902 - any failure of a start counts
                errors.append(e)
        threads = [threading.Thread(target=run) for _ in range(4)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(30)
        self.assertEqual((results, errors), ([0, 0, 0, 0], []))
        self.assertEqual(os.listdir(self.personal).count("tracker-machine.json"), 1)
        with open(self.file, encoding="utf-8") as f:
            info = json.load(f)
        self.assertEqual(tracker.read_machine()[0]["id"], info["id"])
        before = read_bytes(self.file)
        self.assertEqual(tracker_web._serve(["--no-browser"]), 0)
        self.assertEqual(read_bytes(self.file), before)


class NotifierProfiles(InProcess):
    """_notify_once over two profiles: a waiting session in either folder is notified (D-20)."""

    def setUp(self):
        super().setUp()
        self.two()
        for folder, pid, sid, why in ((self.personal, 41, "webp-n1", "approve Bash"),
                                      (self.work, 42, "webp-n2", "approve Edit")):
            write_json(os.path.join(folder, "sessions", f"{pid}.json"),
                       {"pid": pid, "sessionId": sid, "cwd": self.tmp, "name": f"n{pid}", "kind": "interactive",
                        "entrypoint": "cli", "startedAt": MS, "statusUpdatedAt": MS, "status": "waiting",
                        "waitingFor": why})
        write_text(os.path.join(self.work, "sessions", "42.abc.key"), "k")
        patches = [unittest.mock.patch.object(tracker_web, "register_app", return_value=False),
                   unittest.mock.patch.object(tracker_web, "register_scheme", return_value=False)]
        if os.name != "nt":   # notify_on() is False off Windows; this test is about which sessions are due
            patches.append(unittest.mock.patch.object(tracker_web, "notify_on", lambda cfg=None: True))
        real = tracker.live_sessions

        def alive(alive=None, wsl=None, **kw):
            return real(lambda pid, started: True, wsl, **kw)
        patches.append(unittest.mock.patch.object(tracker, "live_sessions", alive))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        tracker_web._page_wsl[0] = 0.0

    def test_a_waiting_session_in_each_profile_is_notified(self):
        import builtins
        sent, opened, real_open = [], [], builtins.open

        def spy(file, *a, **kw):
            opened.append(str(file))
            return real_open(file, *a, **kw)
        with unittest.mock.patch("builtins.open", spy):
            shown = tracker_web._notify_once({}, send=lambda *a: sent.append(a))
        self.assertEqual(shown, 2)
        self.assertEqual({a[-1] for a in sent}, {"webp-n1", "webp-n2"})
        self.assertIn("approve Edit", next(a for a in sent if a[-1] == "webp-n2")[1])
        self.assertEqual([f for f in opened if f.endswith(".key")], [])


if __name__ == "__main__":
    unittest.main()
