"""Tests for the "asks" field of pushed rows (tracker_snapshot.py; v2 phase 3, plan 03-03: HUB-08, HUB-12, D-25).
Run: python -m unittest discover -s tests -p "test_push_asks.py"

A pushed row says whether its session asks you, as a bool; the question text never leaves the machine. Every test
works in its own temp folder: TRACKER_HOME is patched to it and CLAUDE_CONFIG_DIR is removed, and each test checks
that the machine file and the shared config resolve inside it before it runs. The file never touches ~/.claude or
~/.claude-work and opens no network connection. Names in fixtures are made up.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot
import tracker_snapshot as ts  # noqa: E402

# The 24 fields of a pushed row and the 21 kept fields of phase 2, written out here on purpose (never imported from
# tracker_snapshot or tracker_hub).
ROW_KEYS = ("kind", "id", "name", "cwd", "state", "start", "end", "marked", "end_reason", "mark", "next", "pending",
            "handoff", "resume", "artifacts", "headless", "host", "cost", "prev", "machine", "profile", "asks",
            "group", "comments")
PHASE2_KEEP = ("kind", "id", "name", "cwd", "state", "start", "end", "marked", "end_reason", "mark", "next",
               "pending", "handoff", "resume", "artifacts", "headless", "host", "cost", "prev", "machine", "profile")
QUESTIONS = ("Shall I push the branch?", "Darf ich pushen? 試験の確認")


def item(id, **over):
    """A group item with exactly the 24 keys tracker_web.snapshot() builds (no "asks"), every one set."""
    d = {"kind": "session", "id": id, "name": "session " + id, "cwd": "C:\\demo\\" + id, "state": "running",
         "start": "2026-12-13T09:00:00+08:00", "end": "2026-12-13T10:00:00+08:00",
         "marked": "2026-12-13T09:30:00+08:00", "end_reason": "exit", "mark": "park",
         "next": "write the summary", "pending": ["write tests"], "handoff": "HANDOFF.md",
         "resume": "claude --resume " + id, "artifacts": [{"title": "report", "url": "https://hub.example/a/1"}],
         "headless": False, "host": "", "cost": 1.25, "prev": ["s-old"],
         "comments": [{"text": "secret note one", "at": "2026-12-13T09:10:00+08:00"},
                      {"text": "secret note two", "at": "2026-12-13T09:20:00+08:00"}],
         "repos": ["D:/repo-only-path"], "diff": [{"name": "diff-only-entry"}],
         "machine": "office laptop", "profile": "personal"}
    d.update(over)
    return d


def snap_of(running=(), parked=(), notparked=(), done=(), areas=(), **extra):
    d = {"groups": {"running": list(running), "parked": list(parked), "notparked": list(notparked),
                    "done": list(done)},
         "legacy": [], "batch": [], "areas": list(areas)}
    d.update(extra)
    return d


def d31(doc):
    """The D-31 snapshot hash, recomputed here from its definition."""
    body = {k: v for k, v in doc.items() if k != "sent"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def asking(status):
    f = getattr(ts, "asking", None)
    return "tracker_snapshot.asking is missing" if f is None else f(status)


class Isolated(unittest.TestCase):
    """TRACKER_HOME = a fresh temp folder, CLAUDE_CONFIG_DIR removed; both restored afterwards."""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = os.path.realpath(td.name)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.tmp})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)   # patch.dict restores it on stop
        self.assertEqual(os.path.commonpath([os.path.realpath(tracker.machine_path()), self.tmp]), self.tmp)
        self.assertEqual(os.path.commonpath([os.path.realpath(tracker.shared_path("tracker-config.json")),
                                             self.tmp]), self.tmp)

    def machine(self):
        with open(os.path.join(self.tmp, "tracker-machine.json"), "w", encoding="utf-8") as f:
            json.dump({"id": "m-test-3", "label": "office laptop", "timezone": "Europe/Paris"}, f)

    def doc_of(self, snap, cfg=None):
        """(doc, digest) of a snap that must be sendable."""
        doc, digest, problem = ts.make_doc(snap, {} if cfg is None else cfg)
        self.assertEqual(problem, "")
        return doc, digest

    def rows_of(self, snap, cfg=None):
        return self.doc_of(snap, cfg)[0]["rows"]


# ---------------------------------------------------------------- task 1: asks on the row and in the hash

class AsksTracer(Isolated):
    def test_asks_reaches_the_document(self):
        self.machine()
        snap = snap_of(running=[item("s-a", asks=True)], parked=[item("s-b", state="parked")],
                       done=[item("s-c", state="done", profile="work", asks=False)])
        doc, digest, problem = ts.make_doc(snap, {})
        self.assertEqual(problem, "")
        self.assertEqual([r.get("asks") for r in doc["rows"]], [True, False, False])
        self.assertEqual([r["id"] for r in doc["rows"]], ["s-a", "s-b", "s-c"])
        for r in doc["rows"]:
            self.assertIs(type(r.get("asks")), bool)
        text = json.dumps(doc, separators=(",", ":"))
        self.assertEqual((text.count('"asks":true'), text.count('"asks":false')), (1, 2))
        self.assertEqual(digest, d31(doc))

    def test_row_keys_and_keep(self):
        self.assertEqual(ts.KEEP, PHASE2_KEEP + ("asks",))
        self.assertEqual(len(ts.KEEP), 22)
        self.machine()
        for i in (item("s-a", asks=True), {"kind": "session"}):
            row = self.rows_of(snap_of(running=[i]))[0]
            self.assertEqual(set(row), set(ROW_KEYS))
            self.assertEqual(len(row), 24)

    def test_only_true_is_true(self):
        self.machine()
        for value in (False, None, 0, 1, 1.0, "true", "True", "yes", "", [], [True], {"a": 1}):
            row = self.rows_of(snap_of(running=[item("s-a", asks=value)]))[0]
            self.assertIs(row.get("asks"), False, repr(value))
        self.assertIs(self.rows_of(snap_of(running=[item("s-a")]))[0].get("asks"), False)
        self.assertIs(self.rows_of(snap_of(running=[item("s-a", asks=True)]))[0].get("asks"), True)

    def test_question_text_never_leaves(self):
        self.machine()
        for text in QUESTIONS:
            doc, _ = self.doc_of(snap_of(running=[item("s-a", asks=text)]))
            self.assertIs(doc["rows"][0].get("asks"), False, text)
            self.assertNotIn(text, json.dumps(doc, ensure_ascii=False))


class AsksHash(Isolated):
    def test_flip_and_stability(self):
        self.machine()
        asking = self.doc_of(snap_of(running=[item("s-a", asks=True)]))[1]
        quiet = self.doc_of(snap_of(running=[item("s-a", asks=False)]))[1]
        missing = self.doc_of(snap_of(running=[item("s-a")]))[1]
        self.assertNotEqual(asking, quiet)
        self.assertEqual(quiet, missing)
        self.assertEqual(self.doc_of(snap_of(running=[item("s-a", asks=True)]))[1], asking)

    def test_upgrade_changes_the_hash_once(self):
        self.machine()
        snap = snap_of(running=[item("s-a")], parked=[item("s-b", state="parked")])
        doc, digest = self.doc_of(snap)
        old = dict(doc, rows=[{k: v for k, v in r.items() if k != "asks"} for r in doc["rows"]])   # phase 2 rows
        self.assertNotEqual(ts.snapshot_hash(old), digest)
        self.assertEqual(self.doc_of(snap)[1], digest)

    def test_same_id_two_profiles(self):
        self.machine()
        rows = self.rows_of(snap_of(running=[item("s-dup", asks=True)],
                                    done=[item("s-dup", profile="work", state="done")]))
        self.assertEqual([(r["id"], r["profile"], r.get("asks")) for r in rows],
                         [("s-dup", "personal", True), ("s-dup", "work", False)])

    def test_excluded_asking_row(self):
        self.machine()
        digests = []
        for asks in (True, False):
            doc, digest = self.doc_of(
                snap_of(running=[item("s-w", cwd="C:\\work\\a", asks=asks), item("s-o", cwd="C:\\demo\\b")],
                        areas=[{"name": "work", "env": "windows", "folders": ["C:\\work"]}]),
                {"exclude_areas": ["work"]})
            self.assertEqual([r["id"] for r in doc["rows"]], ["s-o"])
            digests.append(digest)
        self.assertEqual(digests[0], digests[1])


# ---------------------------------------------------------------- task 2: asking(status)

def status_like():
    """The shape tracker.live_status() returns."""
    return {"available": True, "unknown": 0, "sessions": {
        "s1": {"status": "idle", "waitingFor": "", "asks": QUESTIONS[0], "since": None},
        "s2": {"status": "idle", "waitingFor": "", "asks": "", "since": None},
        "s3": {"status": "busy", "waitingFor": "", "since": None}}}


IMPORT_CODE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
import tracker
before = set(sys.modules)
import tracker_snapshot
added = set(sys.modules) - before
print(json.dumps(sorted(m for m in added if m in ("tracker_web", "tracker_push", "tracker_hub"))))
"""


class Asking(Isolated):
    MS = 1796893200000   # a fixed time for the status files

    def test_table(self):
        none = frozenset()
        cases = [(status_like(), frozenset({"s1"})),
                 ({"sessions": {"s4": {"asks": QUESTIONS[1]}}}, frozenset({"s4"}))]
        cases += [(s, none) for s in (None, [], "x", 5, {}, {"available": True}, {"sessions": None},
                                      {"sessions": []}, {"sessions": "x"})]
        cases += [({"sessions": {"a": None, "b": "Ok?", "c": ["Ok?"], "d": 5, "e": {"asks": "Ok?"}}},
                   frozenset({"e"})),
                  ({"sessions": {"a": {"asks": True}, "b": {"asks": 1}, "c": {"asks": ["Ok?"]},
                                 "d": {"asks": {"q": "Ok?"}}, "e": {"asks": None}, "f": {"asks": ""}, "g": {}}},
                   none)]
        for status, want in cases:
            got = asking(status)
            self.assertEqual(got, want, repr(status))
            self.assertIs(type(got), frozenset, repr(status))

    def test_pure(self):
        status = status_like()
        before = copy.deepcopy(status)
        first, second = asking(status), asking(status)
        self.assertIs(type(first), frozenset)
        self.assertEqual(first, second)
        self.assertEqual(status, before)

    def put(self, pid, status):
        """A status file as Claude Code writes it."""
        with open(os.path.join(self.tmp, "sessions", f"{pid}.json"), "w", encoding="utf-8") as f:
            json.dump({"pid": pid, "sessionId": f"s{pid}", "cwd": "C:/p", "name": f"n{pid}", "kind": "interactive",
                       "entrypoint": "cli", "startedAt": self.MS, "statusUpdatedAt": self.MS, "status": status}, f)

    def reply(self, pid, text):
        """A transcript: a typed "go", the reply, and the metadata lines Claude Code writes after it."""
        d = os.path.join(self.tmp, "projects", "C--p")
        os.makedirs(d, exist_ok=True)
        lines = ({"type": "user", "message": {"role": "user", "content": "go"}},
                 {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}},
                 {"type": "system", "subtype": "turn_duration"},
                 {"type": "last-prompt", "lastPrompt": "x?"})
        with open(os.path.join(d, f"s{pid}.jsonl"), "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(x, separators=(",", ":")) + "\n" for x in lines))

    def test_real_live_status_shape(self):
        for name in ("_last_good", "_last_good_by", "_alias", "_ask_text", "_ask_files", "_ask_logged"):
            p = unittest.mock.patch.object(tracker, name, type(getattr(tracker, name))())
            p.start()
            self.addCleanup(p.stop)
        os.mkdir(os.path.join(self.tmp, "sessions"))
        for pid, status, text in ((1, "idle", "Merged.\n\n" + QUESTIONS[0]), (2, "idle", "Done. Tests pass."),
                                  (3, "busy", QUESTIONS[0])):
            self.put(pid, status)
            self.reply(pid, text)
        live = tracker.live_status(lambda p, t: True, wsl=False)
        self.assertEqual(set(live["sessions"]), {"s1", "s2", "s3"})
        self.assertEqual(asking(live), frozenset({"s1"}))
        self.assertEqual(asking(tracker.live_status(lambda p, t: False, wsl=False)), frozenset())

    def test_import_graph_no_hub(self):
        env = dict(os.environ, TRACKER_HOME=self.tmp)
        env.pop("CLAUDE_CONFIG_DIR", None)
        r = subprocess.run([sys.executable, "-c", IMPORT_CODE, ROOT], capture_output=True, text=True, env=env,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [])


if __name__ == "__main__":
    unittest.main()
