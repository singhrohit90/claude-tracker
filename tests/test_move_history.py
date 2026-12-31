"""The history of session moves on the sessions page: the records' times, the table built from them, the local copy,
the "moved" rows, and the thread that reads the synced folder. Two fake laptops as in test_move_pack.py."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]
import backup_fixtures as bf  # noqa: E402
import test_move_pack as mp  # noqa: E402
import test_move_store as ms  # noqa: E402
import tracker as t  # noqa: E402
import tracker_history as history  # noqa: E402
import tracker_move as move  # noqa: E402
import tracker_pack as pack  # noqa: E402
import tracker_web as web  # noqa: E402
from test_tracker import end, start  # noqa: E402
from test_web import free_port  # noqa: E402

ONE, TWO, SID, OTHER, IDS = ms.ONE, ms.TWO, mp.SID, mp.OTHER, mp.IDS


def v320_valid(r):
    """_valid of tracker_move.py as released in v3.2.0: what a computer not yet updated does with a record."""
    def is_(pattern, v):
        return isinstance(v, str) and bool(re.fullmatch(pattern, v))

    def text(v, limit):
        return isinstance(v, str) and len(v) <= limit and v.isprintable()
    hex32 = r"[0-9a-f]{32}"
    if not isinstance(r, dict) or not is_(hex32, r.get("id")):
        return False
    event = r.get("event")
    if event == "offer":
        ids = r.get("ids")
        return (isinstance(ids, list) and bool(ids) and all(is_(move._SESSION.pattern, i) for i in ids)
                and (r.get("parent") == "" or is_(hex32, r.get("parent"))) and type(r.get("generation")) is int
                and r["generation"] >= 1 and r.get("route") in ("office", "home", "windows")
                and r.get("profile") in ("personal", "work") and t.valid_machine_id(r.get("from"))
                and (r.get("to") == "" or t.valid_machine_id(r.get("to")))
                and text(r.get("from_label"), 100) and text(r.get("to_label"), 100) and text(r.get("name"), 200)
                and is_(move._PACK_REF.pattern, r.get("pack")) and type(r.get("size")) is int and r["size"] >= 0
                and is_(r"[0-9a-f]{64}", r.get("sha256")))
    if event not in ("claim", "release", "arrived", "cancel"):
        return False
    if not (is_(hex32, r.get("offer")) and t.valid_machine_id(r.get("machine"))):
        return False
    return event != "release" or is_(hex32, r.get("claim"))


class Records(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "shared")
        self.store = move.FolderStateStore(self.root)

    def files(self):
        folder = os.path.join(self.root, ms.SID, "records")
        return {n: os.path.join(folder, n) for n in os.listdir(folder)}

    def edit(self, event, change):
        path = next(p for n, p in self.files().items() if n.startswith(event))
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        change(d)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f)

    def moved(self, label="laptop B", **kw):
        r = self.store.offer(ms.offer_of(self.store, **kw))
        self.store.claim(r, TWO)
        self.assertTrue(self.store.arrived(r, TWO, label))
        return r

    def test_every_new_record_has_a_time_that_v320_can_read(self):
        r = self.moved()
        self.two = self.store.offer(ms.offer_of(self.store, sender=TWO, parent=r["id"]))
        self.store.cancel(self.two, TWO)
        self.store.claim(r, TWO)
        records, bad = self.store._read(ms.SID)
        self.assertFalse(bad)
        self.assertEqual({x["event"] for x in records}, {"offer", "claim", "arrived", "cancel"})
        for x in records:
            self.assertIsNotNone(t.parse_time(x["at"]), x)
            self.assertRegex(x["at"], r"[+-]\d\d:\d\d$")
            self.assertTrue(v320_valid(x), x)
        self.assertEqual([x["label"] for x in records if x["event"] == "arrived"], ["laptop B"])

    def test_records_without_a_time_or_label_are_read(self):
        self.moved()
        for event in ("offer", "claim", "arrived"):
            self.edit(event, lambda d: (d.pop("at"), d.pop("label", None)))
        self.assertEqual(self.store.holder([ms.SID])["state"], "held")
        [line] = self.store.table()
        self.assertEqual((line["at"], line["accepted_by"], line["accepted_label"], line["accepted_at"]),
                         ("", TWO, "", ""))

    def test_a_wrong_time_or_label_is_rejected(self):
        self.moved()
        for event, key, value in (("offer", "at", 5), ("arrived", "at", "x" * 41), ("arrived", "label", ["x"]),
                                  ("arrived", "label", "x" * 101), ("claim", "at", None)):
            saved = {p: pathlib.Path(p).read_bytes() for p in self.files().values()}
            self.edit(event, lambda d: d.__setitem__(key, value))
            self.assertEqual(self.store.holder([ms.SID])["state"], "unknown", (event, key, value))
            for p, data in saved.items():
                pathlib.Path(p).write_bytes(data)

    def test_one_line_per_offer(self):
        r = self.moved(to=TWO)
        back = self.store.offer(ms.offer_of(self.store, sender=TWO, parent=r["id"]))
        self.assertTrue(self.store.cancel(back, TWO))
        lines = {x["offer"]: x for x in self.store.table()}
        first, second = lines[r["id"]], lines[back["id"]]
        self.assertEqual((first["from"], first["to"], first["accepted_by"], first["taken_back"]),
                         (ONE, TWO, TWO, False))
        self.assertEqual((second["to"], second["accepted_by"], second["accepted_at"], second["taken_back"]),
                         ("", "", "", True))
        self.assertTrue(second["taken_back_at"])

    def test_a_damaged_record_or_one_before_its_offer_leaves_the_rest(self):
        r = self.moved()
        with open(os.path.join(self.root, ms.SID, "records", f"cancel-{'b' * 32}.json"), "w") as f:
            f.write("{half")
        self.assertEqual([x["accepted_by"] for x in self.store.table()], [TWO])
        os.remove(self.files()[f"offer-{r['id']}.json"])
        self.assertEqual(self.store.table(), [])

    def test_a_folder_that_is_not_there_is_not_an_empty_one(self):
        with self.assertRaises(OSError):
            self.store.table()

    def test_a_record_read_before_is_not_read_again(self):
        self.moved()
        seen = {}
        first = self.store.table(seen)
        with unittest.mock.patch("builtins.open", side_effect=AssertionError("read again")):
            self.assertEqual(self.store.table(seen), first)


def line(offer="a" * 32, **more):
    return dict({"offer": offer, "parent": "", "generation": 1, "ids": [SID], "name": "s", "from": ONE,
                 "from_label": "laptop A", "to": "", "to_label": "", "at": "", "accepted_by": "", "accepted_label": "",
                 "accepted_at": "", "taken_back": False, "taken_back_at": ""}, **more)


class Copy(unittest.TestCase):
    """session-moves.jsonl."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.file = os.path.join(self.tmp.name, history.FILE)

    def lines(self):
        h = history.History()
        h.load()
        return h.lines()

    def test_what_was_accepted_is_never_blanked(self):
        h = history.History()
        done = line(accepted_by=TWO, accepted_label="laptop B", accepted_at="2026-12-30T10:00:00+08:00")
        h.add([done])
        h.add([line()])   # the arrived record not there this time
        h.add([line(accepted_by="3" * 32, accepted_label="other")])
        self.assertEqual((h.lines(), self.lines()), ([done], [done]))

    def test_a_line_that_says_nothing_new_is_not_written_again(self):
        h = history.History()
        h.add([line()])
        h.add([line()])
        h.add([line(accepted_by=TWO)])
        with open(self.file, encoding="utf-8") as f:
            self.assertEqual(len(f.read().splitlines()), 2)

    def test_lines_stay_when_the_folder_no_longer_has_them(self):
        h = history.History()
        h.add([line(), line("b" * 32)])
        h.add([])
        self.assertEqual(len(h.lines()), 2)
        self.assertEqual(len(self.lines()), 2)

    def test_a_damaged_line_is_skipped(self):
        with open(self.file, "w", encoding="utf-8") as f:
            f.write('{half\n5\n{"offer": "x"}\n' + json.dumps(line()) + "\n" + json.dumps(line(name=["x"])) + "\n")
        self.assertEqual(self.lines(), [line()])


class Moved(mp.Laptops):
    """What the page shows of a session's row on the computers it was moved between."""

    def setUp(self):
        super().setUp()
        for lap in "AB":
            with open(os.path.join(self.home(lap), "session-events.jsonl"), "w", encoding="utf-8") as f:
                f.write(json.dumps(start(SID, 0, cwd=self.proj(lap))) + "\n")
                f.write(json.dumps(end(SID, 5)) + "\n")

    def on(self, lap):
        super().on(lap)
        t._found.clear()   # one process for both laptops

    def snap(self):
        h = history.History()
        h.load()
        h.add(move.FolderStateStore(self.shared).table())
        snap = web.snapshot()
        history.apply(snap, h.lines())
        return snap

    def row(self, sid=SID):
        """(group, row)."""
        [found] = [(g, i) for g, items in self.snap()["groups"].items() for i in items if i["id"] == sid]
        return found

    def test_waiting_then_accepted(self):
        self.say("one")
        self.assertEqual(self.row()[0], "notparked")
        pack.move_out(SID)
        group, item = self.row()
        self.assertEqual((group, item["state"], item["resume"], item["no_conversation"]), ("moved", "moved", "", False))
        self.assertEqual((item["moved"]["to"], item["moved"]["accepted"], item["move_count"]), ("", False, 0))
        self.on("B")
        pack.pull()
        self.on("A")
        group, item = self.row()
        self.assertEqual((group, item["moved"]["to"], item["moved"]["accepted"], item["move_count"]),
                         ("moved", "laptop B", True, 1))
        self.assertIsNotNone(t.parse_time(item["moved"]["at"]))
        self.assertEqual([(m["from"], m["to"]) for m in item["moves"]], [("laptop A", "laptop B")])

    def test_out_and_back_twice_is_one_row(self):
        self.say("one")
        for turn, lap in enumerate("ABA"):
            self.on(lap)
            if turn:
                pack.pull(SID)
                self.assertNotEqual(self.row()[0], "moved", "it is here")
                self.say(str(turn))
            pack.move_out(SID)
        self.assertEqual(self.row()[1]["move_count"], 2)
        self.on("B")
        pack.pull(SID)
        self.on("A")
        group, item = self.row()
        self.assertEqual((group, item["move_count"], len(item["moves"])), ("moved", 3, 3))
        self.on("B")
        group, item = self.row()
        self.assertEqual((group != "moved", item["move_count"], "moved" in item), (True, 3, False))

    def test_a_later_move_elsewhere_leaves_the_row_on_what_this_computer_did(self):
        self.say("one")
        pack.move_out(SID)
        self.on("B")
        pack.pull()
        self.say("two")
        pack.move_out(SID)
        self.on("A")
        pack.pull(SID)
        self.say("three")
        pack.move_out(SID)   # nobody has accepted this one
        self.on("B")
        group, item = self.row()
        self.assertEqual((group, item["moved"]["to"], item["moved"]["accepted"]), ("moved", "laptop A", True))

    def test_a_time_that_is_not_the_trackers_own_is_not_used(self):
        for bad in ("1960-01-01T00:00:00", "9999-12-31T23:59:59", "2026-W53-3", "soon", "", None, 5):
            self.assertEqual(move.stamped(bad), "", bad)
        self.assertEqual(move.stamped("2026-12-30T10:00:00+08:00"), "2026-12-30T10:00:00+08:00")
        self.say("one")
        pack.move_out(SID)
        self.assertEqual(self.row()[1]["moves"][0]["at"][-6:-5] in "+-", True)
        h = history.History()
        h.add([line(ids=[SID], **{"from": IDS["A"], "at": "1960-01-01T00:00:00"})])
        snap = web.snapshot()
        history.apply(snap, h.lines())
        self.assertEqual(snap["groups"]["moved"][0]["moved"]["at"], "")

    def test_a_failure_leaves_the_plain_list(self):
        self.say("one")
        snap = web.snapshot()
        groups = json.loads(json.dumps(snap["groups"]))
        with unittest.mock.patch.object(history, "_moved_to", side_effect=ValueError("x")), \
                unittest.mock.patch.object(history, "_failed", ""), unittest.mock.patch.object(t, "log") as log:
            h = history.History()
            h.add([line(ids=[SID])])
            history.show(snap, h)
            history.show(snap, h)
        self.assertEqual((snap["groups"], "moves" in snap, log.call_count), (groups, False, 1))

    def test_taken_back(self):
        self.say("one")
        pack.move_out(SID)
        pack.cancel(SID)
        group, item = self.row()
        self.assertEqual((group, item["move_count"], item["moves"][0]["back"]), ("notparked", 0, True))
        self.assertTrue(item["resume"])

    def test_old_records_show_no_time(self):
        self.say("one")
        pack.move_out(SID)
        for d, _, names in os.walk(self.shared):
            for n in names:
                if n.endswith(".json"):
                    with open(os.path.join(d, n), encoding="utf-8") as f:
                        r = json.load(f)
                    r.pop("at")
                    mp.write(os.path.join(d, n), json.dumps(r))
        item = self.row()[1]
        self.assertEqual((item["moved"]["at"], item["moves"][0]["at"]), ("", ""))

    def test_a_renamed_computer_shows_its_new_name(self):
        self.say("one")
        pack.move_out(SID)
        self.on("B")
        pack.pull()
        bf.write_machine(self.home("B"), IDS["B"], "new name")
        self.say("two")
        pack.move_out(SID)
        self.on("A")
        pack.pull(SID)
        self.say("three")
        pack.move_out(SID)
        self.assertEqual([m["to"] for m in self.row()[1]["moves"]], ["new name", "laptop A", ""])

    def test_a_computer_nobody_named_is_its_short_id(self):
        self.say("one")
        name = history._labels([line(accepted_by=TWO)], ONE, "here")
        self.assertEqual((name(ONE), name(TWO), name("")), ("here", TWO[:8], ""))

    def test_an_offer_for_one_computer_names_it(self):
        store = move.FolderStateStore(self.shared)
        store.offer(dict(ms.offer_of(store, sender=IDS["A"], to=IDS["B"]), to_label="the other one"))
        self.assertEqual(self.row()[1]["moved"]["to"], "the other one")

    def test_an_earlier_conversation_from_before_clear_does_not_hide_the_move(self):
        with open(os.path.join(self.home("A"), "session-events.jsonl"), "w", encoding="utf-8") as f:
            for e in (start(OTHER, 0, pid=9, cwd=self.proj()), end(OTHER, 1, reason="clear", pid=9),
                      start(SID, 1, pid=9, source="clear", cwd=self.proj()), end(SID, 5, pid=9)):
                f.write(json.dumps(e) + "\n")
        self.say("before", sid=OTHER)
        self.say("one")
        pack.move_out(SID)
        self.assertTrue(os.path.isfile(self.transcript("A", OTHER)))
        group, item = self.row()
        self.assertEqual((group, item["resume"]), ("moved", ""))

    def test_the_folder_gone_after_a_good_read_keeps_the_rows(self):
        self.say("one")
        pack.move_out(SID)
        h, stop = history.History(), threading.Event()
        reads = []
        real = move.FolderStateStore.read

        def read(store, seen=None):
            try:
                return real(store, seen)
            finally:
                reads.append(1)
                if len(reads) == 1:
                    os.rename(self.shared, self.shared + ".gone")
                else:
                    stop.set()
        with unittest.mock.patch.object(move.FolderStateStore, "read", read), \
                unittest.mock.patch.object(pack, "WINDOWS", True):
            history.reader(stop, h, every=0.01)
        self.assertEqual((len(reads), len(h.lines())), (2, 1))
        snap = web.snapshot()
        history.apply(snap, h.lines())
        self.assertEqual([i["id"] for i in snap["groups"]["moved"]], [SID])

    def test_what_is_sent_or_built_elsewhere_has_no_moves(self):
        self.say("one")
        pack.move_out(SID)
        with unittest.mock.patch.object(web, "MOVES", history.History()):
            web.MOVES.add(move.FolderStateStore(self.shared).table())
            snap, doc = web.snapshot(), web._push_snap({})
        for s in (snap, doc):
            self.assertNotIn("moves", s)
            self.assertNotIn("moved", s["groups"])
            [item] = [i for i in s["groups"]["notparked"] if i["id"] == SID]
            self.assertNotIn("move_count", item)

    def test_no_thread_outside_a_server_run(self):
        bf.write_machine(self.home("A"), IDS["A"], session_move={"folder": self.shared})
        with unittest.mock.patch.object(web, "_pusher", {"thread": None, "stop": None}), \
                unittest.mock.patch.object(pack, "WINDOWS", True):
            self.assertFalse(web.start_moves())
            self.assertNotIn("moves", web._pusher)
            self.assertNotIn("moving", web._pusher)

    def test_the_thread_starts_only_when_set_up_and_stops(self):
        stop = threading.Event()
        with unittest.mock.patch.object(web, "_pusher", {"thread": None, "stop": stop}), \
                unittest.mock.patch.object(web, "MOVES", history.History()), \
                unittest.mock.patch.object(web, "MOVING", web.MOVING), \
                unittest.mock.patch.object(pack, "WINDOWS", True):
            bf.write_machine(self.home("A"), IDS["A"], session_move={})
            self.assertFalse(web.start_moves())
            self.assertNotIn("moves", web._pusher)
            bf.write_machine(self.home("A"), IDS["A"], session_move={"folder": self.shared})
            self.assertTrue(web.start_moves())
            thread = web._pusher["moves"]
            self.assertTrue(web.start_moves())
            self.assertIs(web._pusher["moves"], thread)
            stop.set()
            web.MOVING.wake.set()
            web._pusher["moving"].join(5)
            thread.join(5)
            web._pusher["news"].join(5)
            self.assertFalse(thread.is_alive())
            self.assertFalse(web._pusher["moving"].is_alive())
            self.assertFalse(web.start_moves())
        with unittest.mock.patch.object(pack, "WINDOWS", False):
            self.assertFalse(web.start_moves())


@unittest.skipUnless(os.name == "nt", "session move is Windows only")
class Server(unittest.TestCase):
    def test_the_page_gets_the_moved_row_and_stop_ends_the_server(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            home, shared = os.path.join(d, "home"), os.path.join(d, "shared")
            os.makedirs(shared)
            bf.write_machine(home, ONE, "laptop A", session_move={"folder": shared})
            with open(os.path.join(home, "session-events.jsonl"), "w", encoding="utf-8") as f:
                f.write(json.dumps(start(SID, 0, cwd=d)) + "\n" + json.dumps(end(SID, 5)) + "\n")
            store = move.FolderStateStore(shared)
            store.offer(ms.offer_of(store))
            port = free_port()
            env = dict(os.environ, TRACKER_HOME=home, TRACKER_PORT=str(port))
            env.pop("CLAUDE_CONFIG_DIR", None)
            proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "tracker.py"), "serve", "--no-browser"],
                                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            base = f"http://127.0.0.1:{port}"
            try:
                snap = {}
                for _ in range(150):
                    try:
                        with urllib.request.urlopen(base + "/api/sessions?wsl=0", timeout=5) as r:
                            snap = json.loads(r.read())
                        if snap["groups"].get("moved"):
                            break
                    except OSError:
                        pass
                    time.sleep(0.1)
                self.assertEqual([i["id"] for i in snap["groups"]["moved"]], [SID])
                self.assertTrue(os.path.isfile(os.path.join(home, history.FILE)))

                def get(path, timeout=2):
                    try:
                        with urllib.request.urlopen(base + path, timeout=timeout) as r:
                            return r.read().decode()
                    except OSError:
                        return ""

                def post(path):
                    token = re.search(r'const TOKEN="([^"]+)"', get("/")).group(1)
                    urllib.request.urlopen(urllib.request.Request(base + path, data=b"", method="POST",
                                           headers={"X-Tracker-Token": token}), timeout=5).close()
                run = get("/ping")
                post("/api/restart")
                self.assertEqual(proc.wait(15), 0)
                for _ in range(150):
                    if get("/ping") not in ("", run):
                        break
                    time.sleep(0.1)
                self.assertNotIn(get("/ping"), ("", run), "no new run")
                self.assertEqual([i["id"] for i in json.loads(get("/api/sessions?wsl=0", 60))["groups"]["moved"]], [SID])
                post("/api/stop")   # the server the restart started
                for _ in range(100):
                    if not get("/ping"):
                        break
                    time.sleep(0.1)
                self.assertEqual(get("/ping"), "")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(5)


if __name__ == "__main__":
    unittest.main()
