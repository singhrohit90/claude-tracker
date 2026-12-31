"""Send counts: what a sending machine says is sent and waiting, and what the hub says of a machine that was away
(DESIGN-saved-index, build steps 4 and 5).
Run: python -m unittest discover -s tests -p "test_send_counts.py"

Most tests run the real sender against a real tracker_hub.Hub through a transport with an on/off switch and a clock
of its own. OverHttp uses a real hub process on 127.0.0.1, and Mixed runs the previous release of main against this
code in both directions. Every file is in a temp folder; no test binds 0.0.0.0, uses the default port or reads the
real ~/.claude.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import tracker  # noqa: E402
import tracker_hub as th  # noqa: E402
import tracker_index  # noqa: E402
import tracker_push as tp  # noqa: E402
from test_hub import LAN, NOW, Isolated, doc, row, wire  # noqa: E402
from test_hub_proof import HubProcess, ProofCase  # noqa: E402
from test_page_hubs import NODE, run_page  # noqa: E402

URL = "http://hub.example:47400"
PREVIOUS = "2bb332e"   # main before send counts: what a machine one version behind runs


def sessions(*names):
    return [row(id=f"s{n}", name=name) for n, name in enumerate(names, 1)]


class Pair(Isolated):
    """A sender and a hub. self.hub_up False: nothing reaches the hub. self.answers False: it takes the list and no
    answer comes back."""

    def setUp(self):
        super().setUp()
        tracker.ensure_machine()
        self.token, problem = th.add_machine("laptop")
        self.assertEqual(problem, "")
        self.hub, self.state = th.Hub(), tp.PushState()
        self.now, self.hub_up, self.answers, self.sent = NOW, True, True, []
        self.rows = sessions("one", "two", "three")
        self.addCleanup(tracker.index_close)
        self.addCleanup(tracker._artifacts.clear)
        tracker.index_open()

    def send(self, url, token, body):
        self.sent.append("beat" if body.get("heartbeat") else "full")
        if not self.hub_up:
            return None, "not reachable", "ConnectionRefusedError()"
        status, _ = self.hub.receive("Bearer " + token, wire(body), LAN, now=self.now)
        if not self.answers:
            return None, "not reachable", tp._SENT + "timeout()"
        return (status, None, "") if status < 300 else (status, f"HTTP {status}", "")

    def document(self):
        d = doc("m-sender", rows=[dict(r) for r in self.rows])
        return d, tp._digest(d), ""

    def hubs(self, **over):
        return [dict({"url": URL, "host": "hub.example", "token": self.token}, **over)]

    def tick(self, after=30, **over):
        self.now += after
        for th_ in tp.push_once(self.state, self.document, self.hubs(**over), lambda: self.now, self.send):
            th_.join(10)

    def status(self):
        return tp.hub_status(self.state, self.hubs())[0]

    def restart_sender(self):
        tracker.index_close()
        self.state = tp.PushState()
        tracker.index_open()

    def block(self):
        [b] = self.hub.view(now=self.now)
        return b

    def waiting(self, same, new, changed, removed):
        self.assertEqual(self.status().get("waiting"),
                         {"same": same, "new": new, "changed": changed, "removed": removed})


class Approval(Pair):
    def test_approval_3_disconnect_and_rename_shows_a_waiting_count_that_includes_it(self):
        self.tick()
        self.assertEqual(self.status()["sent"], {"count": 3, "at": tp.utc_iso(self.now)})
        self.assertNotIn("waiting", self.status())
        self.hub_up = False
        self.rows[1]["name"] = "renamed"
        self.tick()   # the next tick: within PUSH_EVERY of the rename
        self.assertLessEqual(tp.PUSH_EVERY + tp.REQUEST_TIMEOUT, 60)
        self.waiting(2, 0, 1, 0)
        self.assertEqual(self.status()["error"], "not reachable")

    def test_approval_4_reconnect_after_ten_minutes_shows_sent_and_back_changed(self):
        self.tick()
        self.hub_up = False
        self.rows[1]["name"] = "renamed"
        self.rows.append(row(id="s4", name="four"))
        del self.rows[0]
        self.tick()
        self.waiting(1, 1, 1, 1)
        self.hub_up = True
        self.tick(after=700)
        s = self.status()
        self.assertEqual((s["error"], s["sent"]["count"]), (None, 3))
        self.assertNotIn("waiting", s)
        self.assertEqual(self.block()["back"], {"at": tp.utc_iso(self.now), "new": 1, "changed": 1, "removed": 1})
        at = self.block()["back"]["at"]
        self.rows.append(row(id="s5", name="five"))
        self.tick()   # a later send does not overwrite them
        self.assertEqual(self.block()["back"], {"at": at, "new": 1, "changed": 1, "removed": 1})

    def test_approval_5_a_silent_machine_shows_its_sessions_and_time_never_a_pending_number(self):
        self.tick()
        seen = self.now
        self.now += 3600
        b = self.block()
        self.assertEqual((b["stale"], len(b["rows"]), b["last_contact"]), (True, 3, tp.utc_iso(seen)))
        self.assertNotIn("back", b)
        self.assertNotIn("waiting", b)
        [mid] = self.hub.gaps(now=self.now)
        self.assertEqual(self.hub.gaps(now=self.now)[mid], {"silent": True})


class HubSide(Pair):
    def test_the_gap_starts_at_ten_minutes_exactly(self):
        self.tick()
        self.rows[0]["name"] = "a"
        self.tick(after=th.STALE_AFTER - 1)
        self.assertNotIn("back", self.block())
        self.rows[0]["name"] = "b"
        self.tick(after=th.STALE_AFTER)
        self.assertEqual(self.block()["back"]["changed"], 1)

    def test_only_a_check_in_after_a_gap_says_nothing_changed(self):
        self.tick()
        self.tick(after=700)
        self.assertEqual(self.sent, ["full", "beat"])
        at = tp.utc_iso(self.now)
        self.assertEqual(self.block()["back"], {"at": at, "new": 0, "changed": 0, "removed": 0})
        self.rows[0]["name"] = "later"
        self.tick(after=th.BACK_SETTLE + 1)   # an ordinary change, after the gap was over
        self.assertEqual(self.block()["back"]["changed"], 0)

    def test_check_connection_checks_in_before_the_changed_list_arrives(self):
        self.tick()
        self.rows[0]["name"] = "changed while away"
        self.now += 700
        tp.check_now(self.state, self.document, self.hubs(), clock=lambda: self.now, send=self.send)
        self.assertEqual(self.sent[-1], "beat")   # Check connection sends the old list's hash
        at = tp.utc_iso(self.now)
        self.tick()
        self.assertEqual(self.block()["back"], {"at": at, "new": 0, "changed": 1, "removed": 0})

    def test_hub_restarts_and_reloads_its_counts(self):
        self.tick()
        self.rows.append(row(id="s4", name="four"))
        self.tick(after=700)
        want = self.block()["back"]
        self.hub = th.Hub()
        self.hub.load()
        self.assertEqual((self.block()["back"], len(self.block()["rows"])), (want, 4))

    def test_a_store_with_a_broken_back_still_loads(self):
        self.tick()
        with open(th.store_path(), encoding="utf-8") as f:
            data = json.load(f)
        for bad in (5, {"at": "x", "new": 1, "changed": 0, "removed": 0}, {"at": None}, {"new": -1}):
            next(iter(data["machines"].values()))["back"] = bad
            with open(th.store_path(), "w", encoding="utf-8") as f:
                json.dump(data, f)
            self.hub = th.Hub()
            self.assertEqual(len(self.block()["rows"]), 3)
            self.assertNotIn("back", self.block())

    def test_clocks_differ_each_side_times_with_its_own(self):
        self.tick()
        hub_now = self.now - 5000   # the hub's clock is far behind the sender's
        self.hub.receive("Bearer " + self.token, wire(self.document()[0]), LAN, now=hub_now)
        self.assertEqual(self.status()["sent"]["at"], tp.utc_iso(self.now))
        self.assertEqual(self.hub.view(now=hub_now)[0]["last_contact"], tp.utc_iso(hub_now))


    def test_wsl_not_read_since_a_sender_restart_is_not_removed_and_is_counted_when_it_returns(self):
        linux = row(id="w1", name="linux", host="wsl")
        self.rows.append(linux)
        self.tick()
        self.rows.pop()   # tracker_web._push_snap: none kept after a restart until the page reads WSL
        self.restart_sender()
        self.tick(after=700)
        at = tp.utc_iso(self.now)
        want = {"at": at, "new": 0, "changed": 0, "removed": 0, "wsl": 1}
        self.assertEqual(self.block()["back"], want)
        self.hub = th.Hub()   # the hub restarts: what it waits for is on its disk
        self.hub.load()
        self.assertEqual(self.block()["back"], want)
        self.tick(after=th.STALE_AFTER)   # a second gap, WSL still not read
        at = tp.utc_iso(self.now)
        self.assertEqual(self.block()["back"], dict(want, at=at))
        self.rows += [dict(linux, name="linux renamed"), row(id="w2", name="linux two", host="wsl")]
        self.tick(after=th.BACK_SETTLE + 1)   # the page is opened later
        self.assertEqual(self.block()["back"], {"at": at, "new": 1, "changed": 1, "removed": 0})


    def with_linux(self):
        linux = row(id="w1", name="linux", host="wsl")
        self.rows.append(linux)
        self.tick()
        self.restart_sender()
        self.rows.pop()   # WSL not read yet
        return linux

    def test_wsl_left_out_by_a_quick_restart_is_not_new_after_a_later_gap(self):
        linux = self.with_linux()
        self.tick()   # no gap
        self.assertNotIn("back", self.block())
        self.hub = th.Hub()   # what it waits for is on disk
        self.hub.load()
        self.tick(after=700)
        self.assertEqual(self.block()["back"]["wsl"], 1)
        self.rows.append(linux)
        self.tick()
        self.assertEqual(self.block()["back"], {"at": tp.utc_iso(self.now - 30), "new": 0, "changed": 0,
                                                "removed": 0})

    def test_wsl_seen_over_an_hour_after_the_return_only_drops_the_note(self):
        linux = self.with_linux()
        self.tick(after=700)
        at = tp.utc_iso(self.now)
        for _ in range(13):   # over an hour of check-ins, no gap
            self.tick(after=300)
        self.assertEqual(self.block()["back"]["wsl"], 1)
        self.rows.append(dict(linux, name="renamed much later"))
        self.tick()
        self.assertEqual(self.block()["back"], {"at": at, "new": 0, "changed": 0, "removed": 0})


class SenderSide(Pair):
    def saved_rows(self):
        db = sqlite3.connect(tracker.shared_path(tracker_index.FILE))
        try:
            return db.execute("SELECT COUNT(*) FROM sent").fetchone()[0]
        finally:
            db.close()

    def test_a_dropped_hub_leaves_no_saved_counts(self):
        self.tick()
        self.assertEqual(self.saved_rows(), 1)
        with open(tracker.shared_path("tracker-config.json"), "w", encoding="utf-8") as f:
            f.write("{}")   # read, and it lists no hub
        tp.push_once(self.state, self.document, [], lambda: self.now, self.send)
        self.assertEqual(self.saved_rows(), 0)

    def test_an_unreadable_hub_list_deletes_no_saved_counts(self):
        self.tick()
        for path in (tracker.machine_path(), tracker.shared_path("tracker-config.json")):
            before = b""
            if os.path.exists(path):
                with open(path, "rb") as f:
                    before = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write("{half a file")
            tp.push_once(self.state, self.document, [], lambda: self.now, self.send)
            self.assertEqual(self.saved_rows(), 1, path)
            if before:
                with open(path, "wb") as f:
                    f.write(before)
            else:
                os.remove(path)
            self.tick()

    def test_a_new_token_drops_the_old_token_s_counts(self):
        self.tick()
        self.token = "another-token"
        self.hub_up = False
        self.tick()
        self.assertEqual(self.saved_rows(), 0)

    def test_sync_now_records_what_the_hub_accepted(self):
        tp.sync_now(self.state, self.document, self.hubs(), clock=lambda: self.now, send=self.send)
        self.assertEqual(self.status()["sent"], {"count": 3, "at": tp.utc_iso(self.now)})
        self.hub_up = False
        self.rows.pop()
        tp.sync_now(self.state, self.document, self.hubs(), clock=lambda: self.now, send=self.send)
        self.waiting(2, 0, 0, 1)

    def test_a_session_listed_twice_counts_twice_as_the_hub_counts_it(self):
        self.rows.append(row(id="s1", name="one", host="wsl"))
        self.tick()
        self.assertEqual((self.status()["sent"]["count"], len(self.block()["rows"])), (4, 4))
        self.hub_up = False
        self.tick(after=tp.HEARTBEAT_AFTER)
        self.waiting(4, 0, 0, 0)
        self.rows[-1]["name"] = "the copy renamed"
        self.tick()
        self.waiting(3, 0, 1, 0)

    def test_an_index_busy_at_restart_shows_no_counts_until_it_reads(self):
        self.tick()
        self.restart_sender()
        self.hub_up = False
        holder = sqlite3.connect(tracker.shared_path(tracker_index.FILE))
        try:
            holder.execute("BEGIN EXCLUSIVE")
            with unittest.mock.patch.object(tracker_index, "BUSY_SECONDS", 0.05):
                self.tick()
            self.assertNotIn("waiting", self.status())
        finally:
            holder.close()
        self.tick()
        self.waiting(3, 0, 0, 0)

    def test_a_list_that_cannot_be_counted_is_still_accepted(self):
        self.tick()
        self.rows.pop()
        with unittest.mock.patch.object(tp, "count_changes", side_effect=ValueError("boom")):
            self.tick(after=700)
        self.assertEqual((self.status()["error"], len(self.block()["rows"])), (None, 2))
        self.assertNotIn("back", self.block())

    def test_connection_drops_and_no_answer_stays_waiting_and_is_sent_again_replacing(self):
        self.tick()
        self.answers = False
        self.rows.append(row(id="s4", name="four"))
        self.tick()
        s = self.status()
        self.assertEqual((s["unconfirmed"], s["waiting"]["new"], s["sent"]["count"]), (True, 1, 3))
        self.answers = True
        del self.rows[-1]   # the list is back to what was last confirmed, the hub holds the longer one
        self.tick()
        self.assertEqual(self.sent[-1], "full")
        self.assertEqual(len(self.block()["rows"]), 3)
        self.assertNotIn("unconfirmed", self.status())
        self.assertNotIn("waiting", self.status())

    def test_sender_restarts_while_disconnected_and_counts_survive(self):
        self.tick()
        self.hub_up = False
        self.rows.append(row(id="s4", name="four"))
        self.restart_sender()
        self.tick()
        self.waiting(3, 1, 0, 0)
        self.assertEqual(self.status()["sent"]["count"], 3)
        self.assertIsNone(self.status()["last_ok"])   # a saved record is no contact of this run
        self.assertFalse(tp.token_answer(self.state, URL, self.token)["accepted"])

    def test_after_a_restart_the_whole_list_is_still_sent_once(self):
        self.tick()
        self.restart_sender()
        self.tick()
        self.assertEqual(self.sent, ["full", "full"])

    def test_hub_loses_its_data_and_asks_for_everything(self):
        self.tick()
        os.remove(th.store_path())
        self.hub = th.Hub()
        self.tick(after=tp.HEARTBEAT_AFTER)   # the check-in: 409
        self.assertNotIn("sent", self.status())
        self.hub_up = False
        self.tick()
        self.waiting(0, 3, 0, 0)

    def test_machine_removed_then_joined_again_counts_all_as_waiting(self):
        self.tick()
        th.remove_machine("laptop")
        self.token = th.add_machine("laptop")[0]
        self.hub_up = False
        self.tick()
        self.waiting(0, 3, 0, 0)
        self.assertNotIn("sent", self.status())

    def test_wsl_page_not_opened_since_restart_counts_those_sessions_as_removed(self):
        self.rows.append(row(id="w1", name="linux", host="wsl"))
        self.tick()
        self.hub_up = False
        self.rows.pop()   # tracker_web._push_snap leaves WSL rows out until the page reads them
        self.restart_sender()
        self.tick()
        self.waiting(3, 0, 0, 1)

    def test_list_too_large_is_said_and_not_sent(self):
        with unittest.mock.patch.object(tp, "PUSH_MAX", 200), \
                unittest.mock.patch.object(tp, "_open", side_effect=AssertionError("connected")):
            self.assertEqual(tp.post(URL, self.token, self.document()[0]), (413, tp.TOO_LARGE, ""))
        self.assertEqual(tp.PUSH_MAX, th.PUSH_MAX)

    def test_a_waiting_join_records_nothing_and_shows_all_as_waiting(self):
        self.tick(waiting=True)
        self.assertNotIn("sent", self.status())
        self.hub_up = False
        self.tick(after=tp.HEARTBEAT_AFTER, waiting=True)
        self.waiting(0, 3, 0, 0)

    def test_a_snapshot_that_cannot_be_built_shows_no_counts(self):
        self.tick()
        tp.push_once(self.state, lambda: (None, None, "snapshot failed"), self.hubs(), lambda: self.now, self.send)
        self.assertEqual(self.status()["error"], "snapshot failed")
        self.assertNotIn("waiting", self.status())

    def test_the_index_keeps_no_address_and_no_token_and_older_trackers_still_read_it(self):
        self.tick()
        tracker.index_close()
        path = tracker.shared_path(tracker_index.FILE)
        db = sqlite3.connect(path)
        try:
            saved = repr(db.execute("SELECT * FROM sent").fetchall())
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
        finally:
            db.close()
        for secret in (URL, "hub.example", self.token):
            self.assertNotIn(secret, saved)

    def test_a_locked_index_never_stops_a_send_and_saves_later(self):
        holder = sqlite3.connect(tracker.shared_path(tracker_index.FILE))
        try:
            holder.execute("BEGIN EXCLUSIVE")
            with unittest.mock.patch.object(tracker_index, "BUSY_SECONDS", 0.05):
                self.tick()
            self.assertEqual(self.status()["sent"]["count"], 3)
        finally:
            holder.close()
        self.restart_sender()   # the flush at close saved it
        self.hub_up = False
        self.tick()
        self.assertEqual(self.status()["sent"]["count"], 3)

    def test_a_record_that_cannot_be_read_is_logged_once(self):
        self.tick()
        self.state.hubs[URL].record = {"count": 3}   # no time: as another program might leave it
        with unittest.mock.patch.object(tracker, "log") as log:
            for _ in range(3):
                self.assertNotIn("sent", self.status())
        self.assertEqual(log.call_count, 1)

    def test_without_a_saved_index_the_counts_work_from_memory(self):
        tracker.index_close()
        self.tick()
        self.hub_up = False
        self.rows.pop()
        self.tick()
        self.waiting(2, 0, 0, 1)


class OverHttp(ProofCase):
    def test_stop_the_hub_change_a_session_bring_it_back(self):
        hub = self.hub()
        token = hub.ask("add", "sender")
        state, rows = tp.PushState(), sessions("one", "two")
        mid = tracker.read_machine()[0]["id"]
        hubs = [{"url": hub.url, "host": "127.0.0.1", "token": token}]

        def build():
            d = doc(mid, rows=[dict(r) for r in rows])
            return d, tp._digest(d), ""

        def tick():
            for th_ in tp.push_once(state, build, hubs):
                th_.join(30)
            return tp.hub_status(state, hubs)[0]

        self.assertEqual(tick()["sent"]["count"], 2)
        hub.close()
        rows[0]["name"] = "renamed"
        self.assertEqual(tick()["waiting"], {"same": 1, "new": 0, "changed": 1, "removed": 0})


def previous_tree(test):
    """PREVIOUS's code in a temp folder, or a skip where this is not a clone that holds it."""
    try:
        r = subprocess.run(["git", "-C", ROOT, "archive", PREVIOUS], capture_output=True, timeout=60)
    except OSError:
        test.skipTest("no git")
    if r.returncode:
        test.skipTest("the previous commit is not in this clone")
    folder = tempfile.mkdtemp(prefix="tracker-previous-")
    test.addCleanup(shutil.rmtree, folder, True)
    with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tar:
        tar.extractall(folder, filter="data") if hasattr(tarfile, "data_filter") else tar.extractall(folder)
    for name, new in (("tracker_hub.py", "BACK_SETTLE"), ("tracker_index.py", "sent_load")):   # it is the old code
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            test.assertNotIn(new, f.read())
    return folder


OLD_SENDER = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
import tracker_push as tp
url, token, mid = sys.argv[2:5]
state, rows = tp.PushState(), [{"kind": "session", "id": "s1", "name": "one"}]
hubs = [{"url": url, "host": "127.0.0.1", "token": token}]
def build():
    d = {"format": 1, "machine": {"id": mid, "label": "sender"}, "rows": [dict(r) for r in rows]}
    return d, tp._digest(d), ""
for n in range(3):
    if n == 1:
        rows.append({"kind": "session", "id": "s2", "name": "two"})
    for th in tp.push_once(state, build, hubs):
        th.join(30)
    print(json.dumps(tp.hub_status(state, hubs)[0]["error"]))
"""


class Mixed(ProofCase):
    """A sending machine may stay one version behind the hub, and a new one may send to an old hub."""

    def test_the_old_tracker_still_uses_an_index_that_holds_counts(self):
        old = previous_tree(self)
        path = os.path.join(self.home, "tracker-index.db")
        store = tracker_index.Index(path)
        store.open()
        store.sent_save("k", {"at": NOW, "count": 1, "sessions": {"s1": "x"}})
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import tracker_index as i; x = i.Index(sys.argv[2]);"
                " print(x.open() is not None, x.usable)")
        r = subprocess.run([sys.executable, "-c", code, old, path], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.split(), ["True", "True"], r.stderr)

    def test_old_sender_with_a_new_hub(self):
        old = previous_tree(self)
        hub = self.hub()
        token = hub.ask("add", "sender")
        r = subprocess.run([sys.executable, "-c", OLD_SENDER, old, hub.url, token, "m-old"], capture_output=True,
                           text=True, timeout=120)
        self.assertEqual((r.returncode, r.stdout.split()), (0, ["null", "null", "null"]), r.stderr)
        with open(os.path.join(self.hub_home, "tracker-hub-snapshots.json"), encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)["machines"]["m-old"]["doc"]["rows"]), 2)

    def test_new_sender_with_an_old_hub(self):
        old = previous_tree(self)
        with unittest.mock.patch("test_hub_proof.ROOT", old):
            hub = self.hub()
        token = hub.ask("add", "sender")
        state = tp.PushState()
        hubs = [{"url": hub.url, "host": "127.0.0.1", "token": token}]
        mid = tracker.read_machine()[0]["id"]
        for names in (("one",), ("one", "two")):
            d = doc(mid, rows=sessions(*names))
            for th_ in tp.push_once(state, lambda: (d, tp._digest(d), ""), hubs):
                th_.join(30)
            s = tp.hub_status(state, hubs)[0]
            self.assertEqual((s["error"], s["sent"]["count"]), (None, len(names)))
        [r] = tp.check_now(state, lambda: (d, tp._digest(d), ""), hubs)
        self.assertEqual((r["ok"], r["line"]), (True, tp.CHECK_OK))


@unittest.skipUnless(NODE, "node not installed")
class OnThePages(unittest.TestCase):
    def test_sidebar_and_settings_say_the_same(self):
        r = run_page(r"""
const at = ago_iso(120), lines = [];
const see = (extra) => { showSnap(snapOf({ hubs: [hub("office-laptop", extra)] }));
  setupOpen = true; setSec = "hubs"; setupData = { hub: {}, hubs: [{ address: "http://office-laptop:47321",
    host: "office-laptop", state: "sending", last_ok: null, error: null }] }; renderSetup();
  const walk = e => [e, ...e.walk()].map(x => x.textContent || "");
  lines.push([hubLines()[0].text, walk(box("setup")).find(t => t.startsWith("Sending to office-laptop:")) || ""]); };
see({ last_ok: at, sent: { count: 190, at } });
see({ error: "not reachable", sent: { count: 190, at },
      waiting: { same: 184, new: 2, changed: 1, removed: 0 } });
see({ error: "not reachable", unconfirmed: true, waiting: { same: 0, new: 3, changed: 0, removed: 0 } });
return lines;
""")
        want = ["190 sessions sent · 2 min ago",
                "not reachable · 184 up to date · waiting: 2 new, 1 changed, 0 removed",
                "not reachable · sent, not confirmed · 0 up to date · waiting: 3 new, 0 changed, 0 removed"]
        self.assertEqual([side for side, _ in r], ["office-laptop: " + w for w in want])
        for (_, settings), w in zip(r, want):
            self.assertIn("Sending to office-laptop: " + w, settings)

    def test_an_older_server_shows_todays_text(self):
        r = run_page(r"""
showSnap(snapOf({ hubs: [hub("office-laptop", { last_ok: ago_iso(120) })] }));
return hubLines()[0].text;
""")
        self.assertEqual(r, "office-laptop: last contact 2 min ago")

    def test_wsl_sessions_not_listed_are_said(self):
        r = run_page(r"""
const at = "2020-03-04T10:42:00+00:00";
return [hubSeen(false, { at, new: 0, changed: 0, removed: 0, wsl: 2 }),
  hubSeen(false, { at, new: 1, changed: 0, removed: 0, wsl: 1 })];
""")
        self.assertRegex(r[0], r" · nothing else changed · 2 WSL sessions not listed$")
        self.assertRegex(r[1], r" · brought 1 new, 0 changed, 0 removed · 1 WSL session not listed$")

    def test_the_main_page_tells_hub_times_in_the_region_zone(self):
        r = run_page(r"""
const at = "2020-03-04T10:42:00+00:00", out = [];
for (const z of ["Pacific/Kiritimati", "Pacific/Honolulu"]) { setRegion(z); const d = new Date(at);
  out.push([hubTime(at), d.toLocaleDateString([], { day: "numeric", month: "short", timeZone: z }) + " " +
    d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", timeZone: z })]); }
return out;
""")
        for got, want in r:
            self.assertEqual(got, want)

    def test_the_hub_lines_and_one_copy_of_their_words(self):
        def shared(name):
            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                text = f.read()
            start = text.index("// What a hub says of one machine:")
            return text[start:text.index('" not listed":"")}', start)]
        self.assertEqual(shared("tracker_page.html"), shared("tracker_all.html"))
        r = run_page(r"""
const at = "2020-03-04T10:42:00+00:00";
return [hubSeen(true, null, 190, at), hubSeen(false, { at, new: 2, changed: 1, removed: 0 }),
  hubSeen(false, { at, new: 0, changed: 0, removed: 0 }), hubSeen(false, undefined, 5, at)];
""")
        self.assertRegex(r[0], r"^190 sessions as of .*10:42.* · changes since then unknown$")
        self.assertRegex(r[1], r"^back .*10:42.* · brought 2 new, 1 changed, 0 removed$")
        self.assertRegex(r[2], r"^back .*10:42.* · nothing changed$")
        self.assertEqual(r[3], "")


if __name__ == "__main__":
    unittest.main()
