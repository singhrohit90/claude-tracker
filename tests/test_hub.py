"""Tests for tracker_hub.py, the hub side of the push (phase 3, plan 03-01): the hub file, the store, receiving a push,
the merged view, the viewer key and the network predicate.
Run: python -m unittest discover -s tests -p "test_hub.py"

Every test runs in its own temp TRACKER_HOME, with HOME and USERPROFILE also temp and CLAUDE_CONFIG_DIR and
TRACKER_BACKUP removed. No test opens a network connection or reads the real ~/.claude or ~/.claude-work.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import hashlib
import io
import json
import os
import socket
import stat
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
import tracker_snapshot as ts  # noqa: E402
import tracker_push as tp  # noqa: E402

try:
    import tracker_hub as th  # noqa: E402
except ModuleNotFoundError as e:
    if e.name != "tracker_hub":
        raise
    th = None

NOW = 1796000000.0   # a fixed time in 2026
UTC_ISO = r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$"
SECRET_43 = r"^[A-Za-z0-9_-]{43}$"
WRONG = "wrong-token-0000"
LAN = "192.0.2.10"
ROW_KEYS_EXPECTED = ("kind", "id", "name", "cwd", "state", "start", "end", "marked", "end_reason", "mark", "next",
                     "pending", "handoff", "resume", "artifacts", "headless", "host", "cost", "prev", "machine",
                     "profile", "asks", "group", "comments")

OK = (200, {"ok": True})
BAD = (400, {"error": "bad body"})
NO_TOKEN = (401, {"error": "token"})
ELSEWHERE = (403, {"error": "token bound to another machine"})
LISTED = (403, {"error": "this machine is already listed on the hub"})
RESEND = (409, {"error": "send a full push"})


def api(name, fallback):
    """tracker_hub.<name>, or a stand-in returning fallback while it does not exist, so a test written first fails on
    its planned assertion and not on an import or attribute error."""
    if hasattr(th, name):
        return getattr(th, name)
    return lambda *a, **k: fallback


def row(**over):
    """One row as a phase 2 sender pushes it: 23 keys, no "asks"."""
    r = {"kind": "session", "id": "s-a", "name": "Überprüfung 試験", "cwd": "C:/demo/project", "state": "running",
         "start": "2026-12-14T09:00:00+08:00", "end": None, "marked": None, "end_reason": None, "mark": None,
         "next": None, "pending": ["write tests"], "handoff": None, "resume": 'claude --resume "s-a"',
         "artifacts": [{"title": "report", "url": "https://claude.ai/public/artifacts/demo"}], "headless": False,
         "host": "", "cost": 0.1 + 0.2, "prev": [], "machine": "office laptop", "profile": "personal",
         "group": "running", "comments": 2}
    r.update(over)
    return r


def doc(mid="m-test-1", label="office laptop", version="v0.0.0", rows=None, **over):
    d = {"format": 1, "machine": {"id": mid, "label": label, "timezone": "Europe/Paris"}, "version": version,
         "sent": "2026-12-14T08:00:00+00:00", "rows": [row()] if rows is None else rows}
    d.update(over)
    return d


def wire(d):
    """The sender's exact bytes (tracker_push.post)."""
    return json.dumps(d, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def beat(d, h, now):
    return wire(tp.heartbeat_body(d, h, now))


def flip(h):
    """h with its last character replaced by another hex digit."""
    return h[:-1] + ("0" if h[-1] != "0" else "1")


def read_bytes(p):
    with open(p, "rb") as f:
        return f.read()


def read_json(p):
    return json.loads(read_bytes(p).decode("utf-8"))


def log_text():
    p = tracker.path("tracker.log")
    return read_bytes(p).decode("utf-8") if os.path.exists(p) else ""


class Isolated(unittest.TestCase):
    def setUp(self):
        self.use_fresh_home()

    def use_fresh_home(self):
        """Point this process at a new temp TRACKER_HOME and prove that the hub's files lie inside it (D-34)."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.home = os.path.join(self.tmp, ".claude")
        os.makedirs(self.home)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home, "HOME": self.tmp,
                                                    "USERPROFILE": self.tmp})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)   # patch.dict puts them back
        os.environ.pop("TRACKER_BACKUP", None)
        root = os.path.normcase(os.path.abspath(self.tmp))
        for p in (tracker.default_home(), os.path.join(tracker.default_home(), "tracker-hub.json"),
                  os.path.join(tracker.default_home(), "tracker-hub-snapshots.json"), tracker.path("tracker.log")):
            p = os.path.normcase(os.path.abspath(p))
            self.assertEqual(os.path.commonpath([p, root]), root, p)


class Tracer(Isolated):
    def test_push_store_reload_heartbeat(self):
        before = api("hub_mode", None)()
        token, problem = api("add_machine", (None, "tracker_hub.add_machine is missing"))("office laptop")
        self.assertEqual(problem, "")
        self.assertRegex(token, "^" + tp.PROOF_TOKEN + SECRET_43[1:])
        self.assertIs(before, False)
        self.assertIs(th.hub_mode(), True)

        d = doc()
        self.assertEqual(th.Hub().receive("Bearer " + token, wire(d), LAN, now=NOW), OK)
        self.assertEqual(read_json(th.store_path()), {"format": 1, "machines": {"m-test-1": {
            "doc": json.loads(wire(d)), "hash": ts.snapshot_hash(d), "received": tp.utc_iso(NOW),
            "contact": tp.utc_iso(NOW)}}})

        machines = read_json(th.hub_path())["machines"]
        self.assertEqual([m["machine_id"] for m in machines], ["m-test-1"])
        for text in (read_bytes(th.hub_path()).decode("utf-8"), read_bytes(th.store_path()).decode("utf-8"),
                     log_text()):
            self.assertNotIn(token, text)

        hub = th.Hub()
        hub.load()
        h = ts.snapshot_hash(d)
        self.assertEqual(hub.receive("Bearer " + token, beat(d, h, NOW + 60), LAN, now=NOW + 60), (204, None))
        self.assertEqual(hub.receive("Bearer " + token, beat(d, flip(h), NOW + 61), LAN, now=NOW + 61), RESEND)

    def test_constants(self):
        self.assertEqual((th.HUB_FILE, th.STORE_FILE, th.STORE_FORMAT),
                         ("tracker-hub.json", "tracker-hub-snapshots.json", 1))
        self.assertEqual((th.PUSH_MAX, th.STALE_AFTER, th.CONTACT_WRITE_EVERY, th.LOG_401_EVERY),
                         (2097152, 600, 60, 3600))
        self.assertEqual((th.VIEW_COOKIE, th.VIEW_COOKIE_AGE), ("tracker_view", 2592000))
        self.assertEqual(th.ROW_KEYS, ROW_KEYS_EXPECTED)
        self.assertEqual(th.hub_path(), os.path.join(tracker.default_home(), "tracker-hub.json"))
        self.assertEqual(th.store_path(), os.path.join(tracker.default_home(), "tracker-hub-snapshots.json"))

    def test_token_hash(self):
        for t in ("tok-1", "é-token"):
            self.assertEqual(th.token_hash(t), hashlib.sha256(t.encode("utf-8")).hexdigest())
            self.assertRegex(th.token_hash(t), r"^[0-9a-f]{64}$")


LABEL_PROBLEM = "A label is 1 to 24 characters, no control characters."
REAL_REPLACE = os.replace


class HubCase(Isolated):
    """Short names for what most tests do."""

    def add(self, label):
        token, problem = th.add_machine(label)
        self.assertEqual(problem, "")
        return token

    def push(self, hub, token, d, now=NOW):
        return hub.receive("Bearer " + token, wire(d), LAN, now=now)

    def beat(self, hub, token, d, now, h=None):
        return hub.receive("Bearer " + token, beat(d, h or ts.snapshot_hash(d), now), LAN, now=now)

    def entries(self):
        return read_json(th.hub_path())["machines"]

    def bound(self):
        return {e["label"]: e["machine_id"] for e in self.entries()}

    def stored(self):
        return read_json(th.store_path())["machines"]

    def write_hub(self, data):
        with open(th.hub_path(), "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))

    def temp_files(self):
        return [n for n in os.listdir(self.home) if n.endswith(".tmp")]


def state_of(p):
    """The bytes and change time of a file, None when it does not exist."""
    return (read_bytes(p), os.stat(p).st_mtime_ns) if os.path.exists(p) else None


def run_together(*jobs):
    """Run the callables in threads released at the same moment; their results, in order."""
    barrier = threading.Barrier(len(jobs))
    results = [None] * len(jobs)

    def work(i, job):
        barrier.wait(20)
        try:
            results[i] = job()
        except Exception as e:
            results[i] = e
    threads = [threading.Thread(target=work, args=(i, j), daemon=True) for i, j in enumerate(jobs)]
    for x in threads:
        x.start()
    for x in threads:
        x.join(60)
    return results


class Labels(HubCase):
    def test_label_rules(self):
        for bad in ("", "   ", None, 5, "x" * 25, "é" * 25, "a\tb", "a\x7fb"):
            with self.subTest(label=bad):
                self.assertEqual(th.add_machine(bad), (None, LABEL_PROBLEM))
        self.assertEqual(os.listdir(self.home), [])
        for good in ("x" * 24, "é" * 24, " padded "):
            self.add(good)
        self.assertEqual([e["label"] for e in self.entries()], ["x" * 24, "é" * 24, "padded"])

    def test_casefold_collision(self):
        self.add("Office")
        before = state_of(th.hub_path())
        self.assertEqual(th.add_machine(" office "), (None, 'A machine labelled "office" already exists.'))
        self.assertEqual(state_of(th.hub_path()), before)
        self.add("Office 2")
        self.assertEqual(api("remove_machine", (False, "missing"))(" OFFICE "), (True, ""))
        self.assertEqual([e["label"] for e in self.entries()], ["Office 2"])

    def test_non_ascii_round_trip(self):
        self.add("Büro 試験")
        self.assertIn("Büro 試験".encode("utf-8"), read_bytes(th.hub_path()))
        entries, problem = api("machine_list", ([], "missing"))()
        self.assertEqual(([e["label"] for e in entries], problem), (["Büro 試験"], ""))


class HubFile(HubCase):
    def test_missing_and_empty(self):
        self.assertEqual(th.read_hub(), ({"machines": [], "viewer_key": None}, ""))
        self.assertIs(th.hub_mode(), False)
        self.assertEqual(api("machine_list", None)(), ([], ""))
        self.assertEqual(api("remove_machine", None)("x"), (False, ""))
        self.assertEqual(os.listdir(self.home), [])
        self.write_hub('{"machines": []}')
        self.assertIs(th.hub_mode(), False)
        self.write_hub("{}")
        self.assertEqual(th.read_hub(), ({"machines": [], "viewer_key": None}, ""))

    def test_broken_file_refused(self):
        deep = '{"machines": ' + "[" * 100000 + "]" * 100000 + "}"
        for text in ("{", "[]", '{"machines": 5}', b"\xff\xfe\x00", deep):
            with self.subTest(text=text[:20]):
                self.write_hub(text)
                before = state_of(th.hub_path())
                data, problem = th.read_hub()
                self.assertIsNone(data)
                self.assertTrue(problem.startswith("tracker-hub.json cannot be read: "), problem)
                self.assertIs(th.hub_mode(), False)
                self.assertEqual(th.add_machine("office laptop"), (None, problem))
                self.assertEqual(api("viewer_key", None)(), (None, False, problem))
                self.assertEqual(api("viewer_key", None)(new=True), (None, False, problem))
                self.assertEqual(api("remove_machine", None)("office laptop"), (False, problem))
                self.assertEqual(api("machine_list", (None, None))()[1], problem)
                self.assertEqual(state_of(th.hub_path()), before)

    def test_invalid_entries_skipped_and_logged_once(self):
        good = {"sha256": th.token_hash("t-1"), "label": "office laptop", "machine_id": 5, "created": None}
        self.write_hub(json.dumps({"machines": [good, {"sha256": "nothex", "label": "x"}, "text",
                                                {"sha256": th.token_hash("t-2"), "label": ""}]}))
        for _ in range(2):
            data, problem = th.read_hub()
            self.assertEqual(problem, "")
            self.assertEqual(data["machines"], [dict(good, machine_id=None)])
        for n in (2, 3, 4):
            line = f"hub: tracker-hub.json entry {n} skipped: no valid sha256 or label"
            self.assertEqual(log_text().count(line), 1, line)
        self.assertNotIn("entry 1 ", log_text())

    def test_add_keeps_other_keys(self):
        first = {"sha256": th.token_hash("t-1"), "label": "office laptop", "machine_id": "m-1", "created": "x",
                 "extra": [1]}
        self.write_hub(json.dumps({"machines": [first, "text"], "viewer_key": "vk-test", "note": "kept"}))
        token, problem = th.add_machine("home desktop", now=NOW)
        self.assertEqual(problem, "")
        self.assertEqual(read_json(th.hub_path()), {
            "machines": [first, "text", {"sha256": th.token_hash(token), "label": "home desktop", "machine_id": None,
                                         "created": tp.utc_iso(NOW)}],
            "viewer_key": "vk-test", "note": "kept"})

    def test_machine_list_reads_store_never_writes(self):
        token = self.add("office laptop")
        self.add("home desktop")
        self.assertEqual(self.push(th.Hub(), token, doc("m-1")), OK)
        created = [e["created"] for e in self.entries()]
        before = state_of(th.hub_path()), state_of(th.store_path())
        listing = api("machine_list", None)
        expected = [{"label": "office laptop", "machine_id": "m-1", "created": created[0],
                     "last_contact": tp.utc_iso(NOW), "version": doc("m-1")["version"]},
                    {"label": "home desktop", "machine_id": None, "created": created[1], "last_contact": None, "version": ""}]
        self.assertEqual(listing(), (expected, ""))
        self.assertEqual((state_of(th.hub_path()), state_of(th.store_path())), before)
        text = json.dumps(listing())
        for secret in [token] + [e["sha256"] for e in self.entries()]:
            self.assertNotIn(secret, text)
        for broken in (b"{", b"[]", b'{"machines": []}', b'{"machines": {"m-1": 5}}',
                       b'{"machines": {"m-1": {"contact": 5}}}'):
            with open(th.store_path(), "wb") as f:
                f.write(broken)
            self.assertIsNone(listing()[0][0]["last_contact"], broken)
        os.remove(th.store_path())
        self.assertIsNone(listing()[0][0]["last_contact"])
        self.assertFalse(os.path.exists(th.store_path()))

    def test_replace_failure_keeps_file(self):
        self.add("office laptop")
        before = state_of(th.hub_path())
        with unittest.mock.patch.object(os, "replace", side_effect=OSError(28, "No space left on device")):
            token, problem = th.add_machine("home desktop")
        self.assertIsNone(token)
        self.assertTrue(problem.startswith("tracker-hub.json cannot be written: "), problem)
        self.assertEqual(state_of(th.hub_path()), before)
        self.assertEqual(self.temp_files(), [])

        calls = []

        def busy_twice(src, dst):
            calls.append(dst)
            if len(calls) <= 2:
                raise PermissionError(13, "Access is denied")
            return REAL_REPLACE(src, dst)
        with unittest.mock.patch.object(os, "replace", busy_twice):
            self.add("home desktop")
        self.assertEqual(len(calls), 3)
        self.assertEqual([e["label"] for e in self.entries()], ["office laptop", "home desktop"])
        self.assertEqual(self.temp_files(), [])

    def test_text_utf8_cannot_hold_is_a_problem_not_a_crash(self):
        token, problem = th.add_machine("a\ud800")
        self.assertIsNone(token)
        self.assertTrue(problem.startswith("tracker-hub.json cannot be written: "), problem)
        self.assertFalse(os.path.exists(th.hub_path()))
        self.assertEqual(self.temp_files(), [])

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_posix_mode_0600(self):
        token = self.add("office laptop")
        self.assertEqual(self.push(th.Hub(), token, doc("m-1")), OK)
        for p in (th.hub_path(), th.store_path()):
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600, p)


class Binding(HubCase):
    def test_copied_token_cannot_overwrite_another_machine(self):
        hub, token = th.Hub(), self.add("office laptop")
        first = doc("m-1")
        self.assertEqual(self.push(hub, token, first), OK)
        before = state_of(th.hub_path())
        self.assertEqual(self.push(hub, token, doc("m-2", version="v9"), NOW + 1), ELSEWHERE)
        self.assertEqual(list(self.stored()), ["m-1"])
        self.assertEqual(self.stored()["m-1"]["doc"], first)
        self.assertEqual(state_of(th.hub_path()), before)

    def test_machine_id_claimed_by_second_token(self):
        hub, t1, t2 = th.Hub(), self.add("office laptop"), self.add("home desktop")
        first = doc("m-1")
        self.assertEqual(self.push(hub, t1, first), OK)
        self.assertEqual(self.push(hub, t2, doc("m-1", version="v9"), NOW + 1), LISTED)
        self.assertEqual(self.bound(), {"office laptop": "m-1", "home desktop": None})
        self.assertEqual(self.stored()["m-1"]["doc"], first)

    def test_heartbeat_never_binds(self):
        hub, t1, t2 = th.Hub(), self.add("office laptop"), self.add("home desktop")
        self.assertEqual(self.beat(hub, t1, doc("m-1"), NOW), RESEND)
        self.assertEqual(self.bound(), {"office laptop": None, "home desktop": None})
        self.assertEqual(self.push(hub, t1, doc("m-1")), OK)
        self.assertEqual(self.beat(hub, t2, doc("m-1"), NOW + 1), LISTED)
        self.assertEqual(self.beat(hub, t1, doc("m-2"), NOW + 1), ELSEWHERE)
        self.assertEqual(self.bound(), {"office laptop": "m-1", "home desktop": None})

    def test_bind_race_one_winner(self):
        for n in range(10):
            with self.subTest(round=n):
                for p in (th.hub_path(), th.store_path()):
                    if os.path.exists(p):
                        os.remove(p)
                hub, t1, t2 = th.Hub(), self.add("office laptop"), self.add("home desktop")
                d = doc("m-same")
                got = run_together(lambda: self.push(hub, t1, d), lambda: self.push(hub, t2, d))
                self.assertEqual(sorted(got, key=lambda a: a[0]), [OK, LISTED])
                self.assertEqual(sorted(str(v) for v in self.bound().values()), ["None", "m-same"])

    def test_two_machines_bind_in_parallel(self):
        hub, t1, t2 = th.Hub(), self.add("office laptop"), self.add("home desktop")
        got = run_together(lambda: self.push(hub, t1, doc("m-1")), lambda: self.push(hub, t2, doc("m-2")))
        self.assertEqual(got, [OK, OK])
        self.assertEqual(self.bound(), {"office laptop": "m-1", "home desktop": "m-2"})


class Removal(HubCase):
    def two_machines(self):
        hub, t1, t2 = th.Hub(), self.add("office laptop"), self.add("home desktop")
        self.assertEqual(self.push(hub, t1, doc("m-1")), OK)
        self.assertEqual(self.push(hub, t2, doc("m-2", label="home desktop")), OK)
        return hub, t1, t2

    def test_removed_machine_dropped_on_next_receive(self):
        hub, t1, t2 = self.two_machines()
        store = state_of(th.store_path())
        self.assertEqual(api("remove_machine", None)(" OFFICE LAPTOP "), (True, ""))
        self.assertEqual(state_of(th.store_path()), store)   # the CLI never writes the store (D-06)
        self.assertEqual(self.beat(hub, t2, doc("m-2", label="home desktop"), NOW + 1), (204, None))
        self.assertEqual(list(self.stored()), ["m-2"])
        self.assertEqual(self.push(hub, t1, doc("m-1"), NOW + 2), NO_TOKEN)
        self.assertEqual(list(self.stored()), ["m-2"])

    def test_unreadable_hub_file_drops_nothing(self):
        hub, t1, t2 = self.two_machines()
        good = read_bytes(th.hub_path())
        store = state_of(th.store_path())
        self.write_hub("{")
        for n in (1, 2):
            self.assertEqual(self.beat(hub, t2, doc("m-2", label="home desktop"), NOW + n), NO_TOKEN)
        self.assertEqual(state_of(th.store_path()), store)
        self.assertEqual(sorted(self.stored()), ["m-1", "m-2"])
        self.assertEqual(log_text().count("hub: tracker-hub.json cannot be read"), 1)
        self.write_hub(good)    # readable again: both machines are still there, and a new failure is logged again
        self.assertEqual(self.beat(hub, t1, doc("m-1"), NOW + 3), (204, None))
        self.write_hub("{")
        self.assertEqual(self.beat(hub, t1, doc("m-1"), NOW + 4), NO_TOKEN)
        self.assertEqual(log_text().count("hub: tracker-hub.json cannot be read"), 2)

    def test_missing_hub_file_drops_all(self):
        hub, t1, _ = self.two_machines()
        os.remove(th.hub_path())
        self.assertEqual(self.push(hub, t1, doc("m-1"), NOW + 1), NO_TOKEN)
        self.assertEqual(self.stored(), {})
        self.assertFalse(os.path.exists(th.hub_path()))

    def test_remove_no_match_no_write(self):
        self.add("office laptop")
        before = state_of(th.hub_path())
        for label in ("nobody", "", None, 5):
            self.assertEqual(api("remove_machine", None)(label), (False, ""))
        self.assertEqual(state_of(th.hub_path()), before)


def racing_replace(competitor, times):
    """os.replace as another process would spoil it: that process read the hub file before this write and replaces it
    right after with its own version of the old content, for the first `times` writes."""
    left = [times]

    def replace(src, dst):
        if os.path.basename(dst) != "tracker-hub.json":
            return REAL_REPLACE(src, dst)
        old = read_json(dst)
        REAL_REPLACE(src, dst)
        if left[0] > 0:
            left[0] -= 1
            with open(dst, "w", encoding="utf-8") as f:
                f.write(json.dumps(competitor(old)))
    return unittest.mock.patch.object(os, "replace", replace)


class WriteRace(HubCase):
    def test_cli_add_survives_server_bind(self):
        self.add("office laptop")

        def bind_first(old):
            old["machines"][0]["machine_id"] = "m-9"
            return old
        with racing_replace(bind_first, 1):
            token = self.add("home desktop")
        self.assertEqual(self.bound(), {"office laptop": "m-9", "home desktop": None})
        self.assertEqual(self.entries()[1]["sha256"], th.token_hash(token))

    def test_server_bind_survives_cli_add(self):
        token = self.add("office laptop")

        def add_second(old):
            old["machines"].append({"sha256": th.token_hash("t-9"), "label": "home desktop", "machine_id": None,
                                    "created": None})
            return old
        with racing_replace(add_second, 1):
            self.assertEqual(self.push(th.Hub(), token, doc("m-1")), OK)
        self.assertEqual(self.bound(), {"office laptop": "m-1", "home desktop": None})

    def test_claim_by_another_entry_during_the_bind_is_403(self):
        token = self.add("office laptop")

        def claim(old):
            old["machines"].append({"sha256": th.token_hash("t-9"), "label": "home desktop", "machine_id": "m-1",
                                    "created": None})
            return old
        with racing_replace(claim, 1):
            self.assertEqual(self.push(th.Hub(), token, doc("m-1")), LISTED)
        self.assertEqual(self.bound(), {"office laptop": None, "home desktop": "m-1"})
        self.assertFalse(os.path.exists(th.store_path()))

    def test_removal_during_the_bind_is_401(self):
        token = self.add("office laptop")

        def remove(old):
            old["machines"] = []
            return old
        with racing_replace(remove, 1):
            self.assertEqual(self.push(th.Hub(), token, doc("m-1")), NO_TOKEN)
        self.assertEqual(self.entries(), [])
        self.assertFalse(os.path.exists(th.store_path()))

    def test_failed_read_back_does_not_lose_the_token(self):
        real, calls = th._read_text, []

        def unreadable_once(path):
            calls.append(path)
            return (None, "Access is denied") if len(calls) == 2 else real(path)
        with unittest.mock.patch.object(th, "_read_text", unreadable_once):
            token = self.add("office laptop")
        self.assertEqual([e["sha256"] for e in self.entries()], [th.token_hash(token)])

    def test_gives_up_after_three_tries(self):
        token = self.add("office laptop")
        with racing_replace(lambda old: old, 99):
            self.assertEqual(th.add_machine("home desktop"),
                             (None, "tracker-hub.json kept changing while it was written; try again"))
            self.assertEqual(self.push(th.Hub(), token, doc("m-1")), (503, {"error": "hub file not writable"}))
        self.assertEqual(self.bound(), {"office laptop": None})
        self.assertFalse(os.path.exists(th.store_path()))


# A page server whose first push from "home desktop" is being bound: it stops just before it replaces the hub file,
# says so, and goes on when it gets a line.
BINDING_SERVER = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
import tracker_hub as th
real = os.replace
def replace(src, dst):
    if os.path.basename(dst) == th.HUB_FILE:
        print("writing", flush=True)
        sys.stdin.readline()
    real(src, dst)
os.replace = replace
raw = sys.stdin.readline().encode("utf-8")
print(th.Hub().receive("Bearer " + sys.argv[2], raw, "192.0.2.10")[0], flush=True)
"""


class TwoProcesses(HubCase):
    """The command line and the page server change the hub file at the same time (two real processes)."""

    def setUp(self):
        super().setUp()
        self.office = self.add("office laptop")
        token = self.add("home desktop")
        self.child = subprocess.Popen([sys.executable, "-c", BINDING_SERVER, ROOT, token], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, text=True)   # inherits this test's TRACKER_HOME
        self.addCleanup(self.end)
        self.child.stdin.write(json.dumps(doc("m-home")) + "\n")
        self.child.stdin.flush()
        self.assertEqual(self.child.stdout.readline().strip(), "writing")

    def end(self):
        self.child.kill()
        self.child.wait()
        self.child.stdin.close()
        self.child.stdout.close()

    def go_on(self):
        self.child.stdin.write("\n")
        self.child.stdin.flush()
        return self.child.stdout.readline().strip()

    def short_wait(self):
        p = unittest.mock.patch.object(th, "LOCK_WAIT", 0.3, create=True)
        p.start()
        self.addCleanup(p.stop)

    def test_a_removed_machine_stays_removed(self):
        results = []
        remove = threading.Thread(target=lambda: results.append(th.remove_machine("office laptop")), daemon=True)
        remove.start()
        remove.join(0.5)   # old code: done by now, and undone by the write that follows
        self.assertEqual(self.go_on(), "200")
        remove.join(10)
        self.assertEqual(results, [(True, "")])
        self.assertEqual(self.bound(), {"home desktop": "m-home"})

    def test_a_command_that_cannot_get_the_lock_says_so_and_changes_nothing(self):
        self.short_wait()
        before = read_bytes(th.hub_path())
        for args in (["--remove-machine", "office laptop"], ["--add-machine", "work"], ["--viewer-key"]):
            out = io.StringIO()
            with unittest.mock.patch("sys.stdout", out):
                code = tracker.main(["hub-serve"] + args)
            self.assertEqual(code, 1, args)
            self.assertIn("tracker-hub.json cannot be written: another process is changing it", out.getvalue())
            self.assertIn("nothing was changed", out.getvalue())
            self.assertNotIn("Removed", out.getvalue())
            self.assertEqual(read_bytes(th.hub_path()), before)
        # those three waiters took nothing from the process that holds the lock: it still holds it, and finishes
        self.assertEqual(th.remove_machine("office laptop")[0], False)
        self.assertEqual(self.go_on(), "200")
        self.child.wait(10)
        self.assertEqual(th.remove_machine("office laptop"), (True, ""))
        self.assertEqual(self.bound(), {"home desktop": "m-home"})

    def test_a_push_that_cannot_get_the_lock_is_503(self):
        self.short_wait()
        hub = th.Hub()
        self.assertEqual(self.push(hub, self.office, doc("m-work")), (503, {"error": "hub file not writable"}))
        self.assertEqual(log_text().count("another process is changing it"), 1)
        self.assertEqual(self.bound(), {"office laptop": None, "home desktop": None})

    def test_a_killed_holder_blocks_nobody(self):
        self.child.kill()
        self.child.wait()
        t0 = time.monotonic()
        self.assertEqual(th.remove_machine("office laptop"), (True, ""))
        self.assertLess(time.monotonic() - t0, 2)
        self.assertEqual(self.bound(), {"home desktop": None})


class ViewerKey(HubCase):
    def test_create_once_then_same(self):
        viewer_key = api("viewer_key", (None, False, "missing"))
        k, created, problem = viewer_key()
        self.assertEqual((created, problem), (True, ""))
        self.assertRegex(k, SECRET_43)
        self.assertEqual(read_json(th.hub_path()), {"machines": [], "viewer_key": k})
        self.assertIs(th.hub_mode(), False)
        before = state_of(th.hub_path())
        self.assertEqual(viewer_key(), (k, False, ""))
        self.assertEqual(state_of(th.hub_path()), before)
        self.add("office laptop")
        machines = self.entries()
        k2, created, problem = viewer_key(new=True)
        self.assertEqual((created, problem), (True, ""))
        self.assertNotEqual(k2, k)
        self.assertEqual(read_json(th.hub_path()), {"machines": machines, "viewer_key": k2})
        self.assertFalse(os.path.exists(th.store_path()))

    def test_viewer_ok_table(self):
        ok = api("viewer_ok", None)
        k = "Abc-123_xyZ"
        cookie = "tracker_view=" + k + "; Max-Age=2592000; Path=/; HttpOnly; SameSite=Strict"
        for q in ("key=" + k, "a=1&key=" + k, "key=wrong&key=" + k):
            self.assertEqual(ok(k, q, None), (True, cookie), q)
        for c in ("tracker_view=" + k, "a=1; tracker_view=" + k + "; b=2", 'tracker_view="' + k + '"',
                  'x="unterminated; tracker_view=' + k, "a:b=1; tracker_view=" + k,
                  "tracker_view=other; tracker_view=" + k):
            self.assertEqual(ok(k, "", c), (True, None), c)
        self.assertEqual(ok(k, "key=wrong", "tracker_view=" + k), (True, None))
        self.assertEqual(ok(k, "key=wrong", "tracker_view=wrong"), (False, None))
        for q in ("key=" + k + "x", "key=" + k[:-1], "key=" + k.swapcase(), "key=", "", None, "KEY=" + k):
            self.assertEqual(ok(k, q, None), (False, None), q)
        for c in ("garbage;;;===", "tracker_view=" + k + "x", "tracker_view=" + k[:-1],
                  "tracker_view=" + k.swapcase(), "Tracker_View=" + k, "tracker_view=", "", None):
            self.assertEqual(ok(k, "", c), (False, None), c)
        self.assertEqual(ok(k, "key=é", "tracker_view=é"), (False, None))
        self.assertEqual(ok(k, "key=\ud800", "tracker_view=\ud800"), (False, None))
        for none in (None, ""):
            self.assertEqual(ok(none, "key=", "tracker_view="), (False, None))
            self.assertEqual(ok(none, "key=None", "tracker_view=None"), (False, None))
        self.assertIs(ok("é-key", "key=%C3%A9-key", None)[0], True)

    def test_new_key_refuses_old(self):
        viewer_key = api("viewer_key", (None, False, "missing"))
        old, new = viewer_key()[0], viewer_key(new=True)[0]
        self.assertIsNotNone(old)
        self.assertEqual(th.viewer_ok(new, "key=" + old, "tracker_view=" + old), (False, None))
        self.assertEqual(th.read_hub()[0]["viewer_key"], new)

    def test_key_not_logged(self):
        viewer_key = api("viewer_key", (None, False, "missing"))
        for k in (viewer_key()[0], viewer_key(new=True)[0]):
            self.assertIsNotNone(k)
            th.viewer_ok(k, "key=" + k, "tracker_view=" + k)
            th.viewer_ok(k, "key=" + k + "x", "tracker_view=" + k + "x")
            self.assertNotIn(k, log_text())


class ClientAddress(Isolated):
    def test_is_network_table(self):
        is_network = api("is_network", None)
        for a in ("127.0.0.1", "127.5.6.7", "::1", "::ffff:127.0.0.1"):
            self.assertIs(is_network(a), False, a)
        for a in (LAN, "::ffff:192.0.2.10", "fe80::1", "0.0.0.0", "", None, "not-an-ip", "localhost", 2130706433,
                  b"127.0.0.1", "127.0.0.1 ", "127.1"):
            self.assertIs(is_network(a), True, a)


LARGE = (413, {"error": "too large"})
NOT_WRITABLE = (503, {"error": "hub file not writable"})
BLOCK_KEYS = {"id", "label", "own", "sender_label", "timezone", "version", "last_contact", "received", "stale",
              "problem", "rows"}


def view(hub, **k):
    return getattr(hub, "view", lambda **_: "Hub.view is missing")(**k)


def flush(hub, **k):
    return getattr(hub, "flush", lambda **_: "Hub.flush is missing")(**k)


def spliced(text, mid="m-1"):
    """A full push whose one row has the JSON text `text` as its "next" field."""
    whole = wire(doc(mid, rows=[row(next="@@")]))
    assert whole.count(b'"@@"') == 1
    return whole.replace(b'"@@"', text.encode("utf-8"))


def nested(level):
    """A full push whose deepest container is at `level`: the body is level 1, rows 2, the row 3, its field 4."""
    return spliced("[" * (level - 3) + "]" * (level - 3))


def failing_replace(name):
    """os.replace failing, as Windows does it, for every write of the file `name`; the text names the temp file."""
    def replace(src, dst):
        if os.path.basename(dst) == name:
            raise OSError(13, "Access is denied", src, None, dst)
        return REAL_REPLACE(src, dst)
    return unittest.mock.patch.object(os, "replace", replace)


class Ready(HubCase):
    """A hub with one machine, "office laptop", whose token is self.token; not bound yet."""

    def setUp(self):
        super().setUp()
        self.token = self.add("office laptop")
        self.hub = th.Hub()

    def send(self, raw, now=NOW, hub=None):
        return (hub or self.hub).receive("Bearer " + self.token, raw, LAN, now=now)

    def assert_nothing_kept(self):
        self.assertEqual(self.bound(), {"office laptop": None})
        self.assertFalse(os.path.exists(th.store_path()))
        self.assertEqual(view(self.hub, now=NOW), [])
        self.assertEqual(view(th.Hub(), now=NOW), [])


class PushRules(Ready):
    def test_size_limit_comes_first(self):
        big = b" " * (th.PUSH_MAX + 1)
        self.assertEqual(self.hub.receive(None, big, LAN, now=NOW), LARGE)
        self.assertEqual(self.send(big), LARGE)
        self.assertEqual(log_text(), "")

    def test_exactly_push_max_is_parsed(self):
        body = wire(doc("m-1"))
        body += b" " * (th.PUSH_MAX - len(body))
        self.assertEqual(len(body), 2097152)
        self.assertEqual(self.send(body + b" "), LARGE)
        self.assert_nothing_kept()
        self.assertEqual(self.send(body), OK)
        self.assertEqual(self.stored()["m-1"]["doc"], doc("m-1"))

    def test_order_of_faults(self):
        self.assertEqual(self.hub.receive(None, b"x" * (th.PUSH_MAX + 1), LAN, now=NOW), LARGE)
        self.assertEqual(self.hub.receive(None, b"{", LAN, now=NOW), NO_TOKEN)
        self.assertEqual(self.send(b"{"), BAD)
        self.assertEqual(self.send(wire(doc("m-1"))), OK)
        self.assertEqual(self.send(wire(doc("m-2", rows="x"))), BAD)
        self.assertEqual(self.send(wire(doc("m-2"))), ELSEWHERE)

    def test_401_forms(self):
        body = wire(doc("m-1"))
        for auth in (None, "", "Basic abc", "Basic " + self.token, self.token, "Bearer", "Bearer   ",
                     "Bearer " + WRONG, "Bearer " + self.token + "x", "Bearer " + self.token + " x",
                     "Bearer " + self.entries()[0]["sha256"], "Bearer \ud800", 5, b"Bearer x"):
            with self.subTest(auth=auth):
                self.assertEqual(self.hub.receive(auth, body, LAN, now=NOW), NO_TOKEN)
        self.assert_nothing_kept()
        for scheme in ("bearer ", "BEARER "):
            self.assertEqual(self.hub.receive(scheme + self.token, body, LAN, now=NOW), OK)

    def test_401_logged_once_per_address_per_hour(self):
        line = "hub: push refused from 192.0.2.10: unknown token"
        other = "hub: push refused from 192.0.2.11: unknown token"

        def refuse(client, now):
            self.assertEqual(self.hub.receive("Bearer " + WRONG, b"{}", client, now=now), NO_TOKEN)
            return log_text().count(line), log_text().count(other)
        self.assertEqual(refuse(LAN, NOW), (1, 0))
        self.assertEqual(refuse("192.0.2.11", NOW + 1), (1, 1))
        self.assertEqual(refuse(LAN, NOW + 3599), (1, 1))
        self.assertEqual(refuse(LAN, NOW + 3600), (2, 1))
        self.assertEqual(refuse("192.0.2.11", NOW + 3600), (2, 1))
        self.assertEqual(refuse("192.0.2.11", NOW + 3601), (2, 2))
        self.hub.receive("Bearer " + self.token + "x", b"{}", "192.0.2.12", now=NOW)
        for secret in (WRONG, th.token_hash(WRONG), self.token, th.token_hash(self.token)):
            self.assertNotIn(secret, log_text())

    def test_unknown_token_changes_nothing(self):
        d = doc("m-1")
        self.assertEqual(self.send(wire(d)), OK)
        before = state_of(th.hub_path()), state_of(th.store_path())
        for raw in (wire(doc("m-1", version="v9")), wire(doc("m-2")), beat(d, ts.snapshot_hash(d), NOW + 90)):
            self.assertEqual(self.hub.receive("Bearer " + WRONG, raw, LAN, now=NOW + 90), NO_TOKEN)
        self.assertEqual((state_of(th.hub_path()), state_of(th.store_path())), before)
        self.assertEqual(view(self.hub, now=NOW + 91)[0]["last_contact"], tp.utc_iso(NOW))


class OwnMachineId(Ready):
    """A laptop set up from a copy of the hub's ~/.claude has the hub's own machine id: /all could never show it."""
    SAME = (403, {"error": "same machine id as this hub"})

    def machine(self, text):
        with open(tracker.machine_path(), "w", encoding="utf-8") as f:
            f.write(text)

    def test_refused_not_bound_not_stored_and_logged_once(self):
        self.machine(json.dumps({"id": "m-hub", "label": "home desktop"}))
        d = doc("m-hub")
        for n in range(3):
            self.assertEqual(self.send(wire(d), NOW + n), self.SAME)
            self.assertEqual(self.beat(self.hub, self.token, d, NOW + n), self.SAME)
        self.assert_nothing_kept()
        lines = [x for x in log_text().splitlines() if "machine id" in x]
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("192.0.2.10", lines[0])
        self.assertIn('"office laptop"', lines[0])
        self.assertIn("README", lines[0])
        self.send(wire(d), NOW + 3600)
        self.assertEqual(log_text().count("machine id"), 2)
        self.assertNotIn(self.token, log_text())
        # with an id of its own the same token works: nothing has to be removed and added again
        self.assertEqual(self.send(wire(doc("m-new")), NOW + 3601), OK)
        self.assertEqual(self.bound(), {"office laptop": "m-new"})

    def test_other_machines_accepted_whatever_the_hubs_machine_file_is(self):
        for text in (None, "", "{", "[]", "{}", '{"id": 5}', "[" * 100000):
            with self.subTest(text=(text or "")[:5]):
                self.use_fresh_home()
                token = self.add("office laptop")
                if text is not None:
                    self.machine(text)
                self.assertEqual(self.push(th.Hub(), token, doc("m-1")), OK)
                self.assertEqual(self.bound(), {"office laptop": "m-1"})

    def test_the_id_is_remembered_while_the_file_cannot_be_read(self):
        self.machine(json.dumps({"id": "m-hub"}))
        self.assertEqual(self.send(wire(doc("m-hub"))), self.SAME)
        self.machine("{")
        self.assertEqual(self.send(wire(doc("m-hub"))), self.SAME)
        self.assert_nothing_kept()

    def test_the_token_is_judged_first(self):
        self.machine(json.dumps({"id": "m-hub"}))
        self.assertEqual(self.hub.receive("Bearer " + WRONG, wire(doc("m-hub")), LAN, now=NOW), NO_TOKEN)

    def test_the_sender_knows_the_same_text(self):
        self.assertEqual(getattr(th, "SAME_ID", 1), getattr(tp, "SAME_ID", 2))   # two modules, no shared import


class BadBody(Ready):
    def test_shapes_table(self):
        good = wire(doc("m-1"))

        def without(key):
            d = doc("m-1")
            del d[key]
            return wire(d)
        bodies = {
            "not UTF-8": b"\xff\xfe{}", "UTF-16": good.decode("utf-8").encode("utf-16"),
            "UTF-8 BOM": b"\xef\xbb\xbf" + good, "empty": b"", "not JSON": b"{", "list": b"[1]", "string": b'"x"',
            "null": b"null", "format '1'": wire(doc("m-1", format="1")), "format true": wire(doc("m-1", format=True)),
            "format 2": wire(doc("m-1", format=2)), "format 1.0": wire(doc("m-1", format=1.0)),
            "no format": without("format"), "no machine": without("machine"),
            "machine text": wire(doc("m-1", machine="m")), "no id": wire(doc("m-1", machine={})),
            "id empty": wire(doc("")), "id number": wire(doc(5)), "id 129": wire(doc("x" * 129)),
            "no rows": without("rows"), "rows text": wire(doc("m-1", rows="x")), "row 5": wire(doc("m-1", rows=[5])),
            "row after a good one": wire(doc("m-1", rows=[row(), None])),
            "lone surrogate": spliced('"\\ud800"'), "lone surrogate in the id": wire(doc("@@")).replace(
                b"@@", b"\\ud800"),
            "100000 deep": nested(100000), "65 deep": nested(65),
            "65 deep in objects": spliced('{"a":' * 62 + "1" + "}" * 62),
        }
        for number in ("NaN", "Infinity", "-Infinity", "1e999", "-1e999"):
            bodies[number] = spliced(number)
        for name, raw in bodies.items():
            with self.subTest(body=name):
                self.assertEqual(self.send(raw), BAD)
                self.assert_nothing_kept()
        self.assertEqual(log_text(), "")   # each was refused by a rule, not by the last-resort except

    def test_limits_accepted(self):
        self.assertEqual(self.send(nested(64)), OK)
        self.assertEqual(self.stored()["m-1"]["doc"], json.loads(nested(64)))
        self.use_fresh_home()
        self.token = self.add("office laptop")
        self.assertEqual(self.send(wire(doc("x" * 128)), hub=th.Hub()), OK)
        self.assertEqual(list(self.stored()), ["x" * 128])

    def test_near_parse_limit_never_raises(self):
        def parses(n):
            try:
                json.loads("[" * n + "]" * n)
                return True
            except RecursionError:
                return False
        low, high = 1, 200000   # low parses; high does not, or is deep enough anyway
        while high - low > 1:
            mid = (low + high) // 2
            low, high = (mid, high) if parses(mid) else (low, mid)
        for depth in range(max(low - 60, 70), low + 2):
            self.assertEqual(self.send(spliced("[" * depth + "]" * depth)), BAD, depth)
        self.assert_nothing_kept()
        self.assertEqual(log_text(), "")

    def test_hash_failure_is_400(self):
        with unittest.mock.patch.object(ts, "snapshot_hash", side_effect=RecursionError):
            self.assertEqual(self.send(wire(doc("m-1"))), BAD)
        self.assert_nothing_kept()

    def test_precision_hash_matches_sender(self):
        future = row(id="s-c", future={"x": 1})
        d = doc("m-1", rows=[row(), row(id="s-b", cost=10 ** 30), future])
        self.assertEqual(self.send(wire(d)), OK)
        stored = self.stored()["m-1"]
        self.assertEqual(stored["hash"], ts.snapshot_hash(d))
        self.assertEqual(stored["doc"], json.loads(wire(d)))
        self.assertIs(type(stored["doc"]["rows"][1]["cost"]), int)
        self.assertEqual(stored["doc"]["rows"][2], future)
        self.assertNotIn("asks", stored["doc"]["rows"][2])


class Heartbeat(Ready):
    def test_equal_hash_204_contact_only(self):
        d = doc("m-1")
        self.assertEqual(self.send(wire(d)), OK)
        self.assertEqual(self.beat(self.hub, self.token, d, NOW + 30), (204, None))
        block, = view(self.hub, now=NOW + 31)
        self.assertEqual((block["received"], block["last_contact"]), (tp.utc_iso(NOW), tp.utc_iso(NOW + 30)))

    def test_variants_409(self):
        d = doc("m-1")
        h = ts.snapshot_hash(d)
        self.assertEqual(self.beat(self.hub, self.token, d, NOW), RESEND)
        self.assertEqual(self.bound(), {"office laptop": None})
        self.assertEqual(self.send(wire(d)), OK)
        self.assertEqual(self.beat(self.hub, self.token, d, NOW + 1, flip(h)), RESEND)
        missing = tp.heartbeat_body(d, h, NOW + 1)
        del missing["hash"]
        for body in (missing, dict(missing, hash=5), dict(missing, hash=None), dict(missing, hash=[h])):
            self.assertEqual(self.send(wire(body), NOW + 1), RESEND)
        self.assertEqual(view(self.hub, now=NOW + 2)[0]["last_contact"], tp.utc_iso(NOW))
        os.remove(th.store_path())
        hub = th.Hub()
        hub.load()
        self.assertEqual(self.beat(hub, self.token, d, NOW + 2), RESEND)

    def test_heartbeat_flag_must_be_true(self):
        body = tp.heartbeat_body(doc("m-1"), "x", NOW)
        self.assertEqual(self.send(wire(dict(body, heartbeat="true"))), BAD)
        self.assertEqual(self.send(wire(dict(body, heartbeat=1))), BAD)
        d = doc("m-1", heartbeat=1)
        self.assertEqual(self.send(wire(d)), OK)
        self.assertEqual(self.stored()["m-1"]["hash"], ts.snapshot_hash(d))

    def test_only_latest_kept(self):
        for n, v in enumerate(("v1", "v2")):
            self.assertEqual(self.send(wire(doc("m-1", version=v)), NOW + n), OK)
        self.assertEqual([(k, m["doc"]["version"]) for k, m in self.stored().items()], [("m-1", "v2")])


class StoreFile(Ready):
    def write_store(self, data):
        with open(th.store_path(), "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))

    def bind_by_hand(self, *mids):
        """A hub file whose machine n has the token "t-n" and is bound to mids[n]."""
        self.write_hub(json.dumps({"machines": [{"sha256": th.token_hash(f"t-{n}"), "label": f"machine {n}",
                                                 "machine_id": mid, "created": None} for n, mid in enumerate(mids)]}))

    def test_contact_written_once_a_minute(self):
        d = doc("m-1")

        def contact_after(seconds):
            self.assertEqual(self.beat(self.hub, self.token, d, NOW + seconds), (204, None))
            return self.stored()["m-1"]["contact"]
        self.assertEqual(self.send(wire(d)), OK)
        self.assertEqual(contact_after(30), tp.utc_iso(NOW))
        self.assertEqual(contact_after(59), tp.utc_iso(NOW))
        self.assertEqual(contact_after(60), tp.utc_iso(NOW + 60))
        self.assertEqual(contact_after(70), tp.utc_iso(NOW + 60))
        self.assertIsNone(flush(self.hub, now=NOW + 75))
        self.assertEqual(self.stored()["m-1"]["contact"], tp.utc_iso(NOW + 70))
        self.assertEqual(self.stored()["m-1"]["received"], tp.utc_iso(NOW))
        before = state_of(th.store_path())
        flush(self.hub, now=NOW + 76)
        self.assertEqual(state_of(th.store_path()), before)

    def test_flush_writes_nothing_without_load_or_pending(self):
        self.assertIsNone(flush(th.Hub()))
        self.hub.load()
        self.assertIsNone(flush(self.hub))
        self.assertFalse(os.path.exists(th.store_path()))

    def test_load_twice_same_and_round_trip(self):
        t2 = self.add("home desktop")
        d1, d2 = doc("m-1"), doc("m-2", label="home desktop", version="v1")
        self.assertEqual(self.send(wire(d1)), OK)
        self.assertEqual(self.push(self.hub, t2, d2, NOW + 1), OK)
        self.assertEqual(self.beat(self.hub, self.token, d1, NOW + 70), (204, None))
        first = self.stored()
        hub = th.Hub()
        hub.load()
        seen = view(hub, now=NOW + 80)
        hub.load()
        self.assertEqual(view(hub, now=NOW + 80), seen)
        self.assertEqual(view(self.hub, now=NOW + 80), seen)
        self.assertEqual([b["last_contact"] for b in seen], [tp.utc_iso(NOW + 1), tp.utc_iso(NOW + 70)])
        self.assertEqual(self.push(hub, t2, d2, NOW + 1), OK)    # the new Hub writes back what it loaded
        self.assertEqual(self.stored(), first)

    def test_missing_store_starts_empty(self):
        self.hub.load()
        self.assertEqual(view(self.hub, now=NOW), [])
        self.assertEqual(log_text(), "")
        self.assertFalse(os.path.exists(th.store_path()))

    def test_broken_store_logged_once(self):
        for data in ("{", "[]", '{"format": 2, "machines": {}}', '{"format": true, "machines": {}}',
                     '{"format": 1, "machines": []}', b"\xff", "[" * 100000):
            with self.subTest(store=data[:40]):
                self.use_fresh_home()
                self.bind_by_hand("m-1")
                self.write_store(data)
                hub = th.Hub()
                hub.load()
                hub.load()
                self.assertEqual(view(hub, now=NOW), [])
                self.assertEqual(log_text().count(
                    "hub: tracker-hub-snapshots.json cannot be read, starting empty: "), 1)
                self.assertEqual(self.beat(hub, "t-0", doc("m-1"), NOW), RESEND)

    def test_bad_entries_skipped(self):
        d = doc("m-good")
        good = {"doc": d, "hash": ts.snapshot_hash(d), "received": tp.utc_iso(NOW), "contact": tp.utc_iso(NOW)}
        bad = {"doc": dict(good, doc="x"), "hash": dict(good, hash="nothex"),
               "received": dict(good, received="yesterday"), "no-zone": dict(good, contact="2026-12-14T08:00:00"),
               "year-1": dict(good, contact="0001-01-01T00:00:00+14:00"), "no-contact": dict(good, contact=None),
               "number": 5, "infinite": dict(good, doc=dict(d, version=float("inf")))}
        self.bind_by_hand("m-good", *bad)
        self.write_store(json.dumps({"format": 1, "machines": dict(bad, **{"m-good": good})}))
        self.hub.load()
        self.assertEqual([b["id"] for b in view(self.hub, now=NOW)], ["m-good"])
        self.assertEqual(self.beat(self.hub, "t-0", d, NOW + 60), (204, None))
        self.assertEqual(list(self.stored()), ["m-good"])

    def test_store_write_failure_answers_200(self):
        self.assertEqual(self.send(wire(doc("m-1"))), OK)
        before = state_of(th.store_path())
        second = doc("m-1", version="v2")
        with failing_replace("tracker-hub-snapshots.json"):
            self.assertEqual(self.send(wire(doc("m-1", version="v1")), NOW + 1), OK)
            self.assertEqual(self.send(wire(second), NOW + 2), OK)
            self.assertEqual(self.beat(self.hub, self.token, second, NOW + 3), (204, None))
            self.assertEqual([b["version"] for b in view(self.hub, now=NOW + 4)], ["v2"])
        self.assertEqual(log_text().count("hub: tracker-hub-snapshots.json cannot be written: "), 1)
        self.assertEqual(state_of(th.store_path()), before)
        self.assertEqual(self.temp_files(), [])
        flush(self.hub, now=NOW + 5)    # what could not be written is still pending
        self.assertEqual(self.stored()["m-1"]["doc"], second)
        self.assertEqual(self.stored()["m-1"]["contact"], tp.utc_iso(NOW + 3))

    def test_bind_write_failure_503(self):
        with failing_replace("tracker-hub.json"):
            for n in range(2):
                self.assertEqual(self.send(wire(doc("m-1")), NOW + n), NOT_WRITABLE)
        self.assert_nothing_kept()
        self.assertEqual(log_text().count("hub: tracker-hub.json cannot be written: "), 1)
        self.assertEqual(self.temp_files(), [])

    def test_auto_load(self):
        t2 = self.add("home desktop")
        self.assertEqual(self.send(wire(doc("m-1"))), OK)
        hub = th.Hub()
        self.assertEqual(self.push(hub, t2, doc("m-2")), OK)
        self.assertEqual(sorted(self.stored()), ["m-1", "m-2"])
        self.assertEqual([b["id"] for b in view(hub, now=NOW)], ["m-2", "m-1"])
        self.assertEqual([b["id"] for b in view(th.Hub(), now=NOW)], ["m-2", "m-1"])


class MergedView(Ready):
    def test_block_shape(self):
        self.assertEqual(self.send(wire(doc("m-1", label="sender name"))), OK)
        block, = view(self.hub, now=NOW + 10)
        self.assertEqual(set(block), BLOCK_KEYS)
        self.assertEqual({k: v for k, v in block.items() if k != "rows"}, {
            "id": "m-1", "label": "office laptop", "own": False, "sender_label": "sender name",
            "timezone": "Europe/Paris", "version": "v0.0.0", "last_contact": tp.utc_iso(NOW),
            "received": tp.utc_iso(NOW), "stale": False, "problem": ""})
        self.assertRegex(block["last_contact"], UTC_ISO)
        self.assertEqual(self.send(wire(doc("m-1", version=5, machine={"id": "m-1", "label": [], "timezone": None}))),
                         OK)
        block, = view(self.hub, now=NOW + 10)
        self.assertEqual((block["sender_label"], block["timezone"], block["version"]), ("", "", ""))

    def test_stale_boundary(self):
        self.assertEqual(self.send(wire(doc("m-1"))), OK)
        self.assertEqual([view(self.hub, now=NOW + s)[0]["stale"] for s in (0, 599, 600)], [False, False, True])

    def test_order_skip_same_label(self):
        self.use_fresh_home()
        hub = th.Hub()
        for n, label in enumerate(("beta", "Alpha", "alpha 2")):
            self.assertEqual(self.push(hub, self.add(label), doc(f"m-{n}")), OK)
        blocks = view(hub, now=NOW)
        self.assertEqual([(b["label"], b["id"], b["sender_label"]) for b in blocks],
                         [("Alpha", "m-1", "office laptop"), ("alpha 2", "m-2", "office laptop"),
                          ("beta", "m-0", "office laptop")])
        self.assertEqual([b["label"] for b in view(hub, now=NOW, skip="m-0")], ["Alpha", "alpha 2"])

    def test_rows_whitelist_and_asks(self):
        asks = [True, "true", 1, None, False]
        rows = [row(asks=a, repos=["C:/x"], secret="do-not-show") for a in asks]
        rows += [row(secret="do-not-show"), {"id": "s-z"}]
        self.assertEqual(self.send(wire(doc("m-1", rows=rows))), OK)
        block, = view(self.hub, now=NOW)
        for r in block["rows"]:
            self.assertEqual(tuple(r), ROW_KEYS_EXPECTED)
        self.assertEqual([r["asks"] for r in block["rows"]], [True] + [False] * 6)
        self.assertEqual(block["rows"][6], dict(dict.fromkeys(ROW_KEYS_EXPECTED), id="s-z", asks=False))
        self.assertEqual(block["rows"][5], dict(row(), asks=False))
        self.assertNotIn("do-not-show", json.dumps(view(self.hub, now=NOW)))
        self.assertIn("do-not-show", json.dumps(self.stored()))   # stored as received, filtered on the way out

    def test_non_dict_rows_skipped(self):
        for rows, ids in ((["x", 5, {"id": "s-1"}], ["s-1"]), ("text", []), (None, [])):
            with self.subTest(rows=rows):
                self.use_fresh_home()
                self.assertEqual(self.push(th.Hub(), self.add("office laptop"), doc("m-1")), OK)
                store = read_json(th.store_path())
                store["machines"]["m-1"]["doc"]["rows"] = rows
                with open(th.store_path(), "w", encoding="utf-8") as f:
                    json.dump(store, f)
                block, = view(th.Hub(), now=NOW)
                self.assertEqual([r["id"] for r in block["rows"]], ids)

    def test_removed_machine_vanishes(self):
        t2 = self.add("home desktop")
        self.assertEqual(self.send(wire(doc("m-1"))), OK)
        self.assertEqual(self.push(self.hub, t2, doc("m-2")), OK)
        self.assertEqual(th.remove_machine("office laptop"), (True, ""))
        self.assertEqual([b["id"] for b in view(self.hub, now=NOW)], ["m-2"])
        self.assertEqual(list(self.stored()), ["m-2"])

    def test_unreadable_hub_file_falls_back_to_sender_label(self):
        self.assertEqual(self.send(wire(doc("m-1", label="sender name"))), OK)
        self.write_hub("{")
        self.assertEqual([(b["id"], b["label"]) for b in view(self.hub, now=NOW)], [("m-1", "sender name")])
        self.assertEqual(list(self.stored()), ["m-1"])


class Parallel(HubCase):
    def test_two_machines_push_from_two_threads(self):
        hub, t1, t2 = th.Hub(), self.add("office laptop"), self.add("home desktop")

        def twenty(token, mid):
            return [self.push(hub, token, doc(mid, version=f"v{n}"), NOW + n) for n in range(1, 21)]
        got = run_together(lambda: twenty(t1, "m-1"), lambda: twenty(t2, "m-2"))
        self.assertEqual(got, [[OK] * 20, [OK] * 20])
        self.assertEqual({k: m["doc"]["version"] for k, m in self.stored().items()}, {"m-1": "v20", "m-2": "v20"})
        self.assertEqual([b["id"] for b in view(hub, now=NOW)], ["m-2", "m-1"])

    def test_view_never_sees_half_stored(self):
        hub, token = th.Hub(), self.add("office laptop")
        done = threading.Event()

        def write():
            try:
                return [self.push(hub, token, doc("m-1", version=f"v{n}", rows=[row(name=f"r{n}-{c}") for c in "abc"]),
                                  NOW + n) for n in range(30)]
            finally:
                done.set()

        def read():
            seen = []
            while not done.is_set() or len(seen) < 50:
                seen.append(view(hub, now=NOW))
            return seen
        answers, seen = run_together(write, read)
        self.assertEqual(answers, [OK] * 30)
        self.assertIsInstance(seen, list, seen)
        blocks = [b for blocks in seen for b in blocks]
        self.assertTrue(blocks)
        for b in blocks:
            self.assertEqual([r["name"] for r in b["rows"]], [f"r{b['version'][1:]}-{c}" for c in "abc"])


class OpensNothing(Ready):
    def test_import_does_not_load_page_server(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import tracker_hub; "
                "print('tracker_web' in sys.modules)")
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "TRACKER_BACKUP")}
        out = subprocess.run([sys.executable, "-c", code, ROOT], env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=60).stdout
        self.assertEqual(out.decode().strip(), "False")

    def test_no_socket_used(self):
        mocks = []
        for owner, name in ((socket.socket, "connect"), (socket.socket, "bind"), (socket.socket, "listen"),
                            (socket, "create_connection")):
            p = unittest.mock.patch.object(owner, name, side_effect=AssertionError("network used"))
            mocks.append(p.start())
            self.addCleanup(p.stop)
        d = doc("m-1")
        self.assertEqual(self.send(wire(d)), OK)
        self.assertEqual(self.beat(self.hub, self.token, d, NOW + 1), (204, None))
        self.assertEqual(len(view(self.hub, now=NOW)), 1)
        self.assertEqual(len(th.machine_list()[0]), 1)
        self.add("home desktop")
        k = th.viewer_key()[0]
        self.assertIs(th.viewer_ok(k, "key=" + k, None)[0], True)
        self.assertIs(th.is_network(LAN), True)
        self.assertEqual([m.call_count for m in mocks], [0, 0, 0, 0])

    def test_never_raises(self):
        for auth in (5, None, "Bearer " + self.token):
            for raw in (None, "text", bytearray(b"{"), 5):
                status, answer = self.hub.receive(auth, raw, None, now=NOW)
                self.assertEqual((status, answer), BAD if auth not in (5, None) else NO_TOKEN)
        self.assertEqual(view(self.hub, skip=5), [])
        os.mkdir(th.store_path())
        hub = th.Hub()
        self.assertIsNone(hub.load())
        self.assertIsNone(flush(hub))
        self.assertEqual(th.viewer_ok(object(), 5, 5), (False, None))
        self.assertEqual(th.viewer_ok("k", 5, 5), (False, None))
        self.assertIs(th.is_network(object()), True)

    def test_unexpected_error_is_400_logged_once_and_releases_the_lock(self):
        with unittest.mock.patch.object(ts, "snapshot_hash", side_effect=KeyError("boom")):
            for _ in range(2):
                self.assertEqual(self.send(wire(doc("m-1"))), BAD)
        self.assertEqual(log_text().count("hub: receive error: KeyError('boom')"), 1)
        self.assertEqual(self.send(wire(doc("m-1"))), OK)
        self.assertEqual(view(self.hub, now="soon"), [])
        self.assertEqual(len(view(self.hub, now=NOW)), 1)


if __name__ == "__main__":
    unittest.main()
