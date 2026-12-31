"""The news of a move that a hub carries (tracker_news), /api/moves, what a move means for the rows that leave a
computer, a Move in pressed before the synced folder has the offer, and Check now.
Run: python -m unittest discover -s tests -p "test_move_hub.py"

No test waits: clocks are injected. Two fake laptops as in test_move_pack.py, the hub as in test_web_hub.py."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import shutil
import sys
import threading
import time
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import test_move_pack as mp  # noqa: E402
import test_web_hub as wh  # noqa: E402
import tracker as t  # noqa: E402
import tracker_check  # noqa: E402
import tracker_cloud  # noqa: E402
import tracker_history as history  # noqa: E402
import tracker_mcp as mcp  # noqa: E402
import tracker_hub as th  # noqa: E402
import tracker_move as move  # noqa: E402
import tracker_moving as moving  # noqa: E402
import tracker_news as news  # noqa: E402
import tracker_pack as pack  # noqa: E402
import tracker_push as tp  # noqa: E402
import tracker_web as web  # noqa: E402
from test_tracker import end, start  # noqa: E402

SID, IDS = mp.SID, mp.IDS
OTHER_SID = "99999999-2222-3333-4444-555555555555"
ME = "a" * 32
AT = "2026-12-31T10:00:00+00:00"
LATER = "2026-12-31T11:00:00+00:00"


def offer(n=1, to=ME, ids=(SID,), **over):
    return dict({"offer": f"{n:032x}", "ids": list(ids), "name": "n", "from": "laptop B", "to": to, "at": AT}, **over)


def line(n=1, ids=(SID,), at=AT, parent=""):
    return {"offer": f"{n:032x}", "parent": parent, "ids": list(ids), "at": at}


class News(unittest.TestCase):
    def test_what_is_not_a_whole_offer_to_me_is_left_out(self):
        bad = [offer(to="c" * 32), offer(offer="x"), offer(ids=()), offer(ids=("../x",)), offer(ids=(SID,) * 21),
               offer(name=1), offer(**{"from": None}),
               offer(at="yesterday"), offer(at=None), "text", None]
        for v in bad:
            with self.subTest(v=v):
                self.assertEqual(news.clean([v], ME), [])
        extra = offer(path="C:/x", pack="p", command="rm")
        self.assertEqual(news.clean([extra], ME), [offer()], "nothing else is taken over")
        self.assertEqual(news.clean({"moves": 1}, ME), [])
        self.assertEqual(len(news.clean([offer(n) for n in range(50)], ME)), news.MAX_OFFERS)

    def test_an_offer_is_not_lost_for_its_name(self):
        """An older sender sends names as they are: they are made one short printable line, nothing else is."""
        joined = "x \U0001f469\u200d\U0001f4bb"
        for name, want in (("a\nb", "a b"), ("n" * 201, "n" * 200), (joined, "x \U0001f469 \U0001f4bb")):
            with self.subTest(name=name):
                got = news.clean([offer(name=name, **{"from": "f" * 101})], ME)
                self.assertEqual([(o["name"], o["from"]) for o in got], [(want, "f" * 100)])

    def test_the_sender_cleans_and_cuts_the_names(self):
        rows = {"parked": [{"id": SID, "name": "a\u200db" + "n" * 300}]}
        out = [{"offer": "1" * 32, "ids": [SID], "to": ME, "at": AT}]
        with unittest.mock.patch.object(t, "machine_label", lambda: "l\u200dl" + "f" * 200):
            [got] = news.offers_for(rows, out)
        self.assertEqual((got["name"], got["from"]), ("a b" + "n" * 197, "l l" + "f" * 97))

    def test_the_folders_word_counts(self):
        def got(folder=(), lines=(), heard=(offer(),)):
            return [(x["offer"][-1], x["hub"]) for x in news.incoming(list(folder), list(lines), list(heard))]
        self.assertEqual(got(), [("1", True)])
        here = {"id": SID, "ids": [SID], "offer": f"{1:032x}", "name": "n", "from": "b", "at": AT, "here": True}
        self.assertEqual(got(folder=[here], lines=[line()]), [("1", False)])
        self.assertEqual(got(lines=[line()]), [], "accepted or taken back: the folder knows the offer")
        self.assertEqual(got(lines=[line(2, parent=f"{1:032x}")]), [], "replaced")
        self.assertEqual(got(lines=[line(2, at=LATER)]), [], "older than what the folder says of the session")
        self.assertEqual(got(lines=[line(2, at="2026-12-30T10:00:00+00:00")]), [("1", True)])
        self.assertEqual(got(heard=[offer(1), offer(2, at=LATER)]), [("2", True)], "one row per session")

    def test_a_moved_session_is_shown_once(self):
        waiting = {"id": SID, "prev": [], "moving_to": "B", "resume": "", "state": "parked"}
        there = {"id": OTHER_SID, "prev": [SID], "resume": "claude -r x", "state": "parked"}
        stale = {"id": SID, "prev": [], "resume": "", "state": "parked"}   # an older sender's moved row
        self.assertEqual(news.shown_once([[waiting], [there]]), [[], [there]])
        self.assertEqual(news.shown_once([[waiting], [stale]]), [[waiting], [stale]])
        self.assertEqual(news.shown_once([[waiting], []]), [[waiting], []])

    def test_the_poller_asks_less_often_a_hub_that_does_not_answer_and_logs_once(self):
        now, asked, answers = [1000.0], [], [(403, None)]
        poller = news.Poller(clock=lambda: now[0], send=lambda url, token: (asked.append(now[0]), answers[0])[1])
        hubs = [{"url": "http://h", "host": "h", "token": "x"}]
        logged = []
        with unittest.mock.patch.object(t, "log", logged.append):
            for _ in range(2000):
                poller.step(hubs, ME)
                now[0] += 1
        gaps = [b - a for a, b in zip(asked, asked[1:])]
        self.assertEqual(gaps[:6], [10, 20, 40, 80, 160, 300])
        self.assertEqual(len(logged), 1)
        answers[0] = (200, {"moves": [offer(), offer(to="c" * 32)]})
        now[0] += 300
        poller.step(hubs, ME)
        self.assertEqual(poller.offers(), [offer()])
        del asked[:]
        for _ in range(11):
            now[0] += 1
            poller.step(hubs, ME)
        self.assertEqual(len(asked), 2, "every 5 s again")
        answers[0] = (None, None)
        for _ in range(news.FORGET + 400):
            now[0] += 1
            poller.step(hubs, ME)
        self.assertEqual(poller.offers(), [], "a hub not heard from for long is not believed")

    def test_a_hub_that_is_slow_to_answer_holds_nobody_up(self):
        asked, answer = threading.Event(), threading.Event()

        def slow(url, token):
            asked.set()
            answer.wait(10)
            return 200, {"moves": [offer()]}
        poller = news.Poller(send=slow)
        thread = threading.Thread(target=poller.step, args=([{"url": "u", "host": "h", "token": "x"}], ME))
        thread.start()
        self.assertTrue(asked.wait(10))
        got = []
        reader = threading.Thread(target=lambda: got.append(poller.offers()), daemon=True)
        reader.start()
        reader.join(5)
        self.assertEqual(got, [[]])
        answer.set()
        thread.join(10)
        self.assertEqual(poller.offers(), [offer()])

    def test_no_hub_no_token_or_a_join_not_proven_means_no_request(self):
        asked = []
        poller = news.Poller(send=lambda url, token: asked.append(url))
        poller.step([], ME)
        poller.step([{"url": "u", "host": "h", "token": None}, {"url": "v", "host": "h", "token": "x",
                                                               "waiting": True}], ME)
        self.assertEqual((asked, poller.offers()), ([], []))

    def test_the_push_thread_ticks_at_once_when_woken(self):
        state, stop, built = tp.PushState(), threading.Event(), []
        ticked = threading.Semaphore(0)

        def build():
            built.append(1)
            ticked.release()
            return None, None, "nothing"
        thread = threading.Thread(target=tp.pusher, args=(stop, state, build,
                                                          lambda: [{"url": "u", "host": "h", "token": "x"}]))
        with unittest.mock.patch.object(t, "log", lambda text: None), \
                unittest.mock.patch.object(tp, "WAKE_EVERY", 0.01):
            thread.start()
            self.assertTrue(ticked.acquire(timeout=10))
            state.wake.set()
            self.assertTrue(ticked.acquire(timeout=10), "not at the next 30 s tick")
            stop.set()
            thread.join(10)
        self.assertFalse(thread.is_alive())


class Cloud(unittest.TestCase):
    def state(self, *states):
        got = iter(states)
        with unittest.mock.patch.object(tracker_cloud, "_state", lambda p: next(got)), \
                unittest.mock.patch.object(tracker_cloud, "_expose", lambda: lambda: None), \
                unittest.mock.patch.object(tracker_cloud.os, "name", "nt"):
            return tracker_cloud.uploaded(["x"] * len(states))

    def test_uploaded_only_when_windows_says_so(self):
        self.assertIs(self.state(9, 0xb), True)
        self.assertIs(self.state(9, 1), False)
        self.assertIsNone(self.state(9, 0), "a plain file")
        self.assertIsNone(self.state(None, 9), "no answer")
        self.assertIsNone(self.state(8), "no placeholder")

    @unittest.skipUnless(os.name == "nt", "Windows cloud files")
    def test_windows_answers_for_a_plain_file(self):
        self.assertEqual(tracker_cloud._state(os.path.abspath(__file__)), 0)

    def test_an_error_says_nothing(self):
        with unittest.mock.patch.object(tracker_cloud, "_expose", side_effect=OSError), \
                unittest.mock.patch.object(tracker_cloud.os, "name", "nt"):
            self.assertIsNone(tracker_cloud.uploaded(["x"]))

    def test_cloud_only_is_read_from_the_attributes(self):
        def stat(attributes):
            got = type("Stat", (), {} if attributes is None else {"st_file_attributes": attributes})()
            with unittest.mock.patch.object(tracker_cloud.os, "stat", lambda path: got):
                return tracker_cloud.cloud_only("x")
        self.assertEqual([stat(a) for a in (0x400000, 0x1000, 0x20, 0, None)], [True, True, False, False, False])
        self.assertFalse(tracker_cloud.cloud_only(os.path.join(HERE, "not-there")))

    def test_a_plain_file_says_nothing(self):
        self.assertIsNone(tracker_cloud.uploaded([os.path.abspath(__file__)]))


class Route(wh.HubCase):
    """POST /api/moves, asked as tracker_news.ask does: the proof first, then the question on the same connection."""

    def setUp(self):
        super().setUp()
        self.other_id()
        self.base = self.server()
        self.sender_token, self.a, self.b = self.add("sender"), self.add("a"), self.add("b")
        for token, mid in ((self.a, "a" * 32), (self.b, "b" * 32)):
            self.push(token, mid)

    def push(self, token, mid, moves=None):
        doc = {"format": 1, "machine": {"id": mid, "label": "l"}, "version": "v", "rows": []}
        if moves is not None:
            doc["moves"] = moves
        self.assertEqual(tp.post(self.base, token, doc)[0], 200)

    def test_a_token_gets_only_its_own_machines_offers(self):
        self.push(self.sender_token, "c" * 32, [offer(1, "a" * 32), offer(2, "b" * 32), offer(3, "d" * 32),
                                                offer(4, "a" * 32, name="x\x1b")])
        cleaned = offer(4, "a" * 32, name="x")   # the control character goes, the offer stays
        self.assertEqual(news.ask(self.base, self.a), (200, {"moves": [offer(1, "a" * 32), cleaned]}))
        self.assertEqual(news.ask(self.base, self.b), (200, {"moves": [offer(2, "b" * 32)]}))
        self.push(self.sender_token, "c" * 32)   # no longer sent: gone
        self.assertEqual(news.ask(self.base, self.a), (200, {"moves": []}))

    def test_the_news_is_still_there_after_the_hub_restarts(self):
        self.push(self.sender_token, "c" * 32, [offer(1, "a" * 32)])
        self.hub.flush()
        self.restart_hub()
        self.assertEqual(news.ask(self.base, self.a), (200, {"moves": [offer(1, "a" * 32)]}))

    def test_a_removed_machine_gets_nothing(self):
        self.push(self.sender_token, "c" * 32, [offer(1, "a" * 32)])
        th.remove_machine("a")
        self.assertEqual(news.ask(self.base, self.a), (401, None))
        th.remove_machine("sender")
        self.assertEqual(news.ask(self.base, self.b), (200, {"moves": []}))

    def test_an_unbound_token_gets_nothing_and_is_not_bound_by_asking(self):
        token = self.add("new")
        self.assertEqual(news.ask(self.base, token), (200, {"moves": []}))
        self.assertIsNone(self.hub.machine_of("Bearer " + token))

    def test_from_the_network_and_its_limits(self):
        self.net()
        self.assertEqual(news.ask(self.base, self.a), (200, {"moves": []}))
        self.assertEqual(self.raw("POST", "/api/moves", b"{}", wh.bearer("no-such-token"))[0], 401)
        self.assertEqual(self.raw("POST", "/api/moves", b"{}", {})[0], 401)
        self.assertEqual(self.raw("POST", "/api/moves", b"x" * (tp.PROOF_MAX + 1), wh.bearer(self.a))[0], 413)
        self.assertEqual(self.raw("GET", "/api/moves", headers=wh.bearer(self.a))[0], 403)
        self.assertEqual(self.raw("POST", "/api/session-move-look", b'{"id": "x"}', wh.bearer(self.a))[0], 403)

    def test_an_older_hub_answers_403_to_a_path_it_does_not_have(self):
        self.net()
        reply = []
        self.assertEqual(tp.post(self.base, self.a, {}, path="/api/not-there", reply=reply)[0], 403)
        self.assertEqual(reply, [])


class Pages(wh.HubCase):
    """The hub's own page and /all."""

    def test_a_hub_reads_what_it_stored_and_all_shows_a_moved_session_once(self):
        self.other_id()
        self.server()
        a, b = self.add("a"), self.add("b")
        waiting = self.item(SID, state="parked", resume="", moving_to="laptop B")
        there = self.item(SID, state="parked")
        for token, mid, row in ((a, "a" * 32, waiting), (b, "b" * 32, None)):
            doc, _, _ = self.sender([row] if row else [self.item("s-b")], mid)()
            self.assertEqual(tp.post(self.base, token, dict(doc, moves=[offer(1, wh.HUB_ID)]))[0], 200)
        self.assertEqual(len(self.hub.moves_for(wh.HUB_ID)), 2, "the hub's own computer is in no list")
        self.assertEqual(self.hub.moves_for("a" * 32), [])
        self.assertEqual([(x["id"], x["hub"]) for x in web.heard_here()], [(SID, True)])
        shown = lambda: [(m["label"], r["id"], r.get("moving_to")) for m in self.api_all()["machines"]
                         for r in m["rows"] if r["id"] == SID]
        self.assertEqual(shown(), [("a", SID, "laptop B")])
        doc, _, _ = self.sender([there], "b" * 32)()
        self.assertEqual(tp.post(self.base, b, doc)[0], 200)
        self.assertEqual(shown(), [("b", SID, None)])

        def listed():
            answer = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": "list_sessions", "arguments": {}}}, ())["result"]
            return [(s["machine"], s.get("waiting_for_computer"))
                    for s in json.loads(answer["content"][0]["text"])["sessions"] if s["id"] == SID]
        self.assertEqual(listed(), [("b", None)])
        doc, _, _ = self.sender([self.item("s-b")], "b" * 32)()
        self.assertEqual(tp.post(self.base, b, doc)[0], 200)
        self.assertEqual(listed(), [("a", "laptop B")])


class Laptops(mp.Laptops):
    def setUp(self):
        super().setUp()
        self.now = time.time()
        windows = unittest.mock.patch.object(pack, "WINDOWS", True)
        windows.start()
        self.addCleanup(windows.stop)
        for name, new in (("MOVES", history.History()), ("NEWS", news.Poller()), ("_all_seen", {}),
                          ("_push_wsl", {}), ("HUB_ON", False)):
            p = unittest.mock.patch.object(web, name, new)
            p.start()
            self.addCleanup(p.stop)
        mp.write(os.path.join(self.home("A"), "session-events.jsonl"),
                 json.dumps(start(SID, 0, cwd=self.proj("A"))) + "\n" + json.dumps(end(SID, 5)) + "\n")
        self.say("one", age=600)

    def move_out(self):
        self.on("A")
        pack.move_out(SID, to=IDS["B"], to_label="laptop B")

    def doc(self):
        """What laptop A sends, after its reader has read the folder."""
        self.on("A")
        history.read_moves(self.shared, web.MOVES)
        got, _, problem = web.ts.make_doc(web._push_snap({}), {})
        self.assertEqual(problem, "")
        return got

    def rows(self, doc):
        return [r for r in doc["rows"] if r["id"] == SID]

    def test_the_sender_says_it_is_moving_until_it_is_accepted_then_sends_no_row(self):
        woke = []
        web.MOVES.changed = lambda: woke.append(1)
        before = self.doc()
        self.assertEqual(("moves" in before, len(woke)), (False, 0))
        self.move_out()
        sent = self.doc()
        self.assertEqual(len(woke), 1)
        row = self.rows(sent)[0]
        self.assertEqual((row["moving_to"], row["resume"]), ("laptop B", ""))
        self.assertEqual(sorted(sent["moves"][0]), ["at", "from", "ids", "name", "offer", "to"])
        self.assertEqual((sent["moves"][0]["ids"], sent["moves"][0]["to"], sent["moves"][0]["from"]),
                         ([SID], IDS["B"], "laptop A"))
        self.assertEqual(sent["moves"][0]["name"], row["name"], "the name its row is sent under")
        text = json.dumps(sent["moves"])
        for private in (self.root, "packs", "personal", ".zip"):
            self.assertNotIn(private, text)
        self.assertEqual(news.clean(sent["moves"], IDS["B"]), sent["moves"])
        self.on("B")
        pack.pull(SID)
        accepted = self.doc()
        self.assertEqual((self.rows(accepted), "moves" in accepted, len(woke)), ([], False, 2))

    def test_a_take_back_ends_the_news(self):
        woke = []
        self.move_out()
        self.assertIn("moves", self.doc())
        web.MOVES.changed = lambda: woke.append(1)
        pack.cancel(SID)
        doc = self.doc()
        self.assertEqual(("moves" in doc, "moving_to" in self.rows(doc)[0], len(woke)), (False, False, 1))

    def test_a_move_in_pressed_before_the_folder_has_the_offer_waits_and_goes_on(self):
        self.move_out()
        sent = self.doc()["moves"]
        away = os.path.join(self.root, "not-synced")
        folder = os.path.join(self.shared, SID)
        shutil.move(folder, away)
        self.on("B")
        jobs = moving.Jobs(history.History(), clock=lambda: self.now)
        entry = news.incoming([], [], sent)[0]
        self.assertTrue(jobs.press_in(entry)[0])
        for _ in range(3):
            self.now += moving.RETRY + 1
            jobs.step()
            self.assertEqual(jobs.view()[0]["state"], "wait")
        again = moving.Jobs(history.History(), clock=lambda: self.now)
        again.load()
        self.assertEqual(again.view()[0]["state"], "wait", "it goes on after a restart")
        shutil.move(away, folder)
        self.now += moving.RETRY + 1
        jobs.step()
        self.assertEqual(jobs.view()[0]["state"], "note", jobs.view())
        self.assertTrue(os.path.exists(self.transcript("B")))

    def test_the_row_of_the_hub_and_of_the_folder_is_the_same_one(self):
        self.move_out()
        sent = self.doc()["moves"]
        self.on("B")
        store = history.History()
        history.read_moves(self.shared, store)
        folder, hub = store.incoming[0], news.incoming([], [], sent)[0]
        self.assertEqual((folder["id"], folder["offer"], folder["name"]), (hub["id"], hub["offer"], hub["name"]))
        both = news.incoming(store.incoming, store.lines(), sent)
        self.assertEqual([(x["id"], x["hub"]) for x in both], [(SID, False)])

    def test_a_job_saved_before_this_version_is_kept(self):
        self.on("B")
        jobs = moving.Jobs(history.History(), clock=lambda: self.now)
        jobs.press_in(dict(news.incoming([], [], [offer()])[0], hub=False))
        path = t.shared_path(moving.FILE)
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        for job in data["jobs"]:
            del job["heard"]
        mp.write(path, json.dumps(data))
        again = moving.Jobs(history.History())
        again.load()
        self.assertEqual([j["id"] for j in again.view()], [SID])

    def test_a_hub_that_names_the_offer_of_another_session_moves_nothing_in(self):
        self.move_out()
        sent = self.doc()["moves"]
        self.on("B")
        jobs = moving.Jobs(history.History(), clock=lambda: self.now)
        jobs.press_in(news.incoming([], [], [dict(sent[0], ids=[OTHER_SID])])[0])
        jobs.step()
        self.assertEqual(jobs.view()[0]["state"], "refused", jobs.view())
        self.assertFalse(os.path.exists(self.transcript("B")))

    def test_taken_back_meanwhile_ends_the_waiting_move_in(self):
        self.move_out()
        sent = self.doc()["moves"]
        away = os.path.join(self.root, "not-synced")
        folder = os.path.join(self.shared, SID)
        shutil.move(folder, away)
        self.on("B")
        jobs = moving.Jobs(history.History(), clock=lambda: self.now)
        jobs.press_in(news.incoming([], [], sent)[0])
        jobs.step()
        shutil.move(away, folder)
        self.on("A")
        pack.cancel(SID)
        self.on("B")
        self.now += moving.RETRY + 1
        jobs.step()
        self.assertEqual(jobs.view()[0]["state"], "refused")
        self.assertIn("taken back", jobs.view()[0]["problems"][0])

    def own(self):
        """What laptop A, as a hub, answers laptop B; how many session lists were built for it so far."""
        self.on("A")
        return web.own_offers(IDS["B"])

    def hub_on_a(self):
        self.move_out()
        self.doc()
        now, built = [1000.0], []
        real = web._push_snap
        for name, new in (("_own_news", {}), ("_clock", lambda: now[0]),
                          ("_push_snap", lambda *a, **kw: (built.append(1), real(*a, **kw))[1])):
            p = unittest.mock.patch.object(web, name, new)
            p.start()
            self.addCleanup(p.stop)
        return now, built

    def test_an_own_offer_that_waits_does_not_build_the_list_for_every_question(self):
        now, built = self.hub_on_a()
        for _ in range(13):   # 60 s of questions, one every 5 s
            self.assertEqual([o["ids"] for o in self.own()], [[SID]])
            now[0] += 5
        self.assertEqual(len(built), 1)
        now[0] += web.OWN_TTL
        self.own()
        self.assertEqual(len(built), 2)

    def test_a_hide_between_two_questions_holds_at_once(self):
        now, built = self.hub_on_a()
        self.assertEqual(len(self.own()), 1)
        t.append_json(t.shared_path(t.MARKS_FILE), {"id": "m1", "at": t.stamp(), "mark": "hide",
                                                    "key": f"session:{SID}", "on": True})
        now[0] += 5
        self.assertEqual((self.own(), len(built)), ([], 1))

    def test_an_excluded_area_and_marks_that_cannot_be_read_hold_at_once(self):
        now, built = self.hub_on_a()
        self.assertEqual(len(self.own()), 1)
        config = t.shared_path("tracker-config.json")
        mp.write(config, json.dumps({"areas": [{"name": "p", "env": "windows", "folders": [self.proj("A")]}],
                                     "exclude_areas": ["p"]}))
        self.assertEqual(self.own(), [])
        os.remove(config)
        self.assertEqual(self.own(), [], "the file that hid rows is gone")
        mp.write(config, "{}")
        self.assertEqual(len(self.own()), 1)
        mp.write(t.shared_path(t.MARKS_FILE), "not json\n")
        self.assertEqual((self.own(), len(built)), ([], 1))

    def test_check_now_of_a_pack_that_is_only_in_the_cloud(self):
        self.move_out()
        offer_id = move.FolderStateStore(self.shared).holder([SID])["record"]["id"]
        self.on("B")
        with unittest.mock.patch.object(tracker_cloud, "cloud_only", lambda path: path.endswith(".zip")):
            self.assertEqual(tracker_check.look([SID], offer_id),
                             ["The offer has arrived",
                              "The files are in the cloud, not yet on this computer: Move in downloads them"])

    def test_check_now(self):
        self.move_out()
        record = move.FolderStateStore(self.shared).holder([SID])["record"]
        offer_id = record["id"]
        with unittest.mock.patch.object(tracker_cloud, "uploaded", lambda paths: None):
            self.assertEqual(tracker_check.look([SID], offer_id), ["Nobody has accepted it yet"])
        for answer, word in ((True, "Uploaded"), (False, "Still uploading")):
            with unittest.mock.patch.object(tracker_cloud, "uploaded",
                                            lambda paths: answer if all(map(os.path.isfile, paths)) else None):
                self.assertEqual(tracker_check.look([SID], offer_id), ["Nobody has accepted it yet", word])
        self.on("B")
        self.assertEqual(tracker_check.look([SID], offer_id), ["The offer has arrived", "The files are complete"])
        ref = move.FolderPackStore(self.shared)._path(record["pack"])
        with open(ref, "r+b") as f:
            f.truncate(record["size"] - 1)
        self.assertIn("not complete", tracker_check.look([SID], offer_id)[1])
        os.remove(ref)
        self.assertEqual(tracker_check.look([SID], offer_id)[1], "The files have not arrived")
        self.assertEqual(tracker_check.look([SID], "f" * 32),
                         ["The offer has not arrived", "The files have not arrived"])


if __name__ == "__main__":
    unittest.main()
