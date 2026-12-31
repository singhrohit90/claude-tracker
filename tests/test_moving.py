"""The page's Move out and Take back: the jobs (tracker_moving), the cards of the computers, and the server's routes.
Two fake laptops as in test_move_pack.py; the hour passes on a fake clock and "quiet" by the transcript's time."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import re
import sys
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import test_move_pack as mp  # noqa: E402
import tracker as t  # noqa: E402
import tracker_history as history  # noqa: E402
import tracker_move as move  # noqa: E402
import tracker_moving as moving  # noqa: E402
import tracker_pack as pack  # noqa: E402
import tracker_web as web  # noqa: E402
from test_tracker import end, start  # noqa: E402
from test_web import free_port  # noqa: E402

SID, OTHER, IDS = mp.SID, mp.OTHER, mp.IDS
# words that only fit a command typed in a terminal: no reason shown on the page may hold them
COMMAND_WORDS = re.compile(r"python|tracker\.py|run (this|the same command) again|--folder|--cancel|move-setup")


class Killed(BaseException):
    """The server process ending in the middle of something."""


class Base(mp.Laptops):
    def setUp(self):
        super().setUp()
        self.now = time.time()
        self.history = history.History()
        self.jobs = self.new_jobs()
        windows = unittest.mock.patch.object(pack, "WINDOWS", True)
        windows.start()
        self.addCleanup(windows.stop)

    def new_jobs(self):
        jobs = moving.Jobs(self.history, clock=lambda: self.now)
        jobs.load()
        return jobs

    def press(self, sid=SID, to="B"):
        return self.jobs.press("move", [sid], IDS[to], "laptop " + to)

    def view(self, sid=SID, jobs=None):
        return next((j for j in (jobs or self.jobs).view() if j["id"] == sid), None)

    def state_of(self, sid=SID, jobs=None):
        j = self.view(sid, jobs)
        return j and j["state"]

    def open_it(self, sid=SID, pid=7):
        mp.write(os.path.join(self.home("A"), "sessions", f"{pid}.json"),
                 json.dumps({"pid": pid, "sessionId": sid, "cwd": self.proj("A")}))
        self.alive.add(pid)

    def close_it(self, age=600, sid=SID):
        self.alive.clear()
        os.utime(self.transcript("A", sid), (time.time() - age,) * 2)

    def later(self, seconds=moving.RETRY + 1):
        self.now += seconds
        self.jobs.step()

    def problems(self, sid=SID):
        j = self.view(sid)
        self.assertEqual(j["state"], "refused", j)
        for p in j["problems"]:
            self.assertNotRegex(p, COMMAND_WORDS)
        return "\n".join(j["problems"])

    def record(self):
        return move.FolderStateStore(self.shared).holder([SID])["record"]


class Waiting(Base):
    def test_open_then_exit_then_quiet_then_moved(self):
        self.say("one", age=0)
        self.open_it()
        self.assertEqual(self.press(), (True, "Moving out to laptop B"))
        self.assertEqual(self.state_of(), "checking")
        self.jobs.step()
        self.assertEqual(self.state_of(), "open")
        self.close_it(age=0)
        self.jobs.step()
        view = self.view()
        self.assertEqual(view["state"], "quiet")
        self.assertAlmostEqual(view["until"], time.time() + pack.QUIET_SECONDS, delta=15)
        self.assertEqual(self.resumable(), ["A"])
        self.close_it()
        self.jobs.step()
        self.assertIsNone(self.view())
        self.assertEqual((self.resumable(), self.state()), ([], ("offered", IDS["A"], "")))
        self.assertEqual((self.record()["to"], self.record()["to_label"]), (IDS["B"], "laptop B"))
        [line] = self.history.lines()   # read at once, before the job went
        self.assertEqual(line["to"], IDS["B"])
        store = move.FolderStateStore(self.shared)
        self.assertEqual(store.claim(self.record(), "c" * 32), "taken")
        self.assertEqual(store.claim(self.record(), IDS["B"]), "ok")

    def test_used_again_during_the_countdown(self):
        self.say("one", age=0)
        self.press()
        self.jobs.step()
        self.assertEqual(self.state_of(), "quiet")
        self.open_it()
        self.jobs.step()
        self.assertEqual(self.state_of(), "open")
        self.assertEqual((self.resumable(), self.state()[0]), (["A"], "none"))

    def test_opened_again_while_it_is_packed_it_waits_again(self):
        self.say("one")
        real = pack._build

        def build(*args):
            real(*args)
            self.open_it()
        self.press()
        with unittest.mock.patch.object(pack, "_build", build):
            self.jobs.step()
        self.assertEqual(self.state_of(), "open")
        self.assertEqual((self.resumable(), self.state()[0], self.packs()), (["A"], "none", []))
        self.close_it()
        self.later()
        self.assertEqual(self.state()[0], "offered")

    def test_a_busy_lock_is_waited_for(self):
        self.say("one")
        self.press()
        with unittest.mock.patch.object(pack, "move_out", side_effect=pack.Busy("another move command is running")):
            self.jobs.step()
        self.assertEqual(self.state_of(), "quiet")
        self.later()
        self.assertIsNone(self.view())

    def test_one_hour(self):
        self.say("one", age=0)
        self.open_it()
        self.press()
        self.jobs.step()
        self.later(3601)
        self.assertIn("not closed within an hour", self.problems())
        self.close_it()
        self.later()
        self.assertEqual(self.resumable(), ["A"])

    def test_stop(self):
        self.say("one", age=0)
        self.press()
        self.jobs.step()
        self.assertEqual(self.jobs.stop(SID), (True, "Stopped"))
        self.close_it()
        self.jobs.step()
        self.assertEqual((self.view(), self.resumable()), (None, ["A"]))
        self.assertFalse(self.jobs.stop(SID)[0])

    def test_no_stop_restart_or_stop_server_once_packing(self):
        self.say("one")
        seen = []

        def packing(*args, **kw):
            seen.append((self.jobs.stop(SID)[0], self.jobs.hold(), self.state_of()))
            return []
        self.press()
        with unittest.mock.patch.object(pack, "move_out", packing):
            self.jobs.step()
        self.assertEqual(seen, [(False, False, "work")])
        self.assertTrue(self.jobs.hold())
        self.assertFalse(self.press()[0])   # nothing new while the server stops

    def test_nothing_is_begun_once_held(self):
        self.say("one")
        self.press()
        self.assertTrue(self.jobs.hold())
        self.jobs.step()
        self.assertEqual(self.resumable(), ["A"])

    def test_two_sessions_one_after_the_other(self):
        self.say("one")
        self.say("two", sid=OTHER)
        self.press()
        self.now += 1
        self.press(OTHER)
        order, real = [], pack.move_out

        def noted(sid, **kw):
            order.append((sid, [j["state"] for j in self.jobs.view()].count("work")))
            return real(sid, **kw)
        with unittest.mock.patch.object(pack, "move_out", noted):
            self.jobs.step()
        self.assertEqual((order, self.jobs.view()), ([(SID, 1), (OTHER, 1)], []))

    def test_the_same_session_twice(self):
        self.say("one", age=0)
        self.press()
        self.assertEqual(self.press(), (True, "Already started"))
        self.assertFalse(self.press(to="A")[0])
        self.assertFalse(self.jobs.press("back", [SID])[0])
        # after /clear the row has another ID, with this one among its earlier ones
        self.assertFalse(self.jobs.press("move", [OTHER, SID], "c" * 32, "c")[0])
        self.assertEqual(len(self.jobs.view()), 1)

    def test_cleared_while_it_waits(self):
        self.say("one", age=0)
        self.open_it()
        events = os.path.join(self.home("A"), "session-events.jsonl")
        mp.write(events, json.dumps(start(SID, 0, pid=7, cwd=self.proj())) + "\n")
        self.press()
        self.jobs.step()
        with open(events, "a", encoding="utf-8") as f:
            for e in (end(SID, 1, reason="clear", pid=7), start(OTHER, 1, pid=7, source="clear", cwd=self.proj())):
                f.write(json.dumps(e) + "\n")
        self.say("two", sid=OTHER, age=0)
        self.close_it()
        self.jobs.step()
        self.assertIn("/clear", self.problems())
        self.assertEqual(self.resumable(), ["A"])


class Refusals(Base):
    def test_refused_at_once_with_every_reason_then_try_again(self):
        self.commit("src/new.py", "x\n", push=False)
        mp.write(os.path.join(self.proj(), "src", "app.py"), "changed\n")
        self.say("one", age=0)
        self.open_it()   # still open: the owner hears it now, not after /exit and two minutes
        self.press()
        self.jobs.step()
        why = self.problems()
        self.assertEqual(len(self.view()["problems"]), 2)
        self.assertIn("uncommitted changes", why)
        self.assertIn("not pushed", why)
        self.git("checkout", "--", "src/app.py")
        self.git("push", "--no-verify", "-q", "origin", "HEAD")
        self.close_it()
        self.assertTrue(self.press()[0])
        self.jobs.step()
        self.assertEqual((self.view(), self.state()[0]), (None, "offered"))

    def test_the_folder_offline_while_waiting_and_at_the_move(self):
        self.say("one", age=0)
        self.press()
        self.jobs.step()
        os.rename(self.shared, self.shared + ".gone")
        self.jobs.step()
        self.assertEqual(self.state_of(), "quiet")
        self.close_it()
        self.jobs.step()
        self.assertIn("is not there", self.problems())
        self.assertEqual((self.resumable(), os.path.exists(self.shared)), (["A"], False))

    def test_a_reason_of_the_move_itself(self):
        self.say("one", age=0)
        self.press()
        self.jobs.step()
        mp.write(os.path.join(self.proj(), "late.txt"), "x\n")
        self.close_it()
        self.jobs.step()
        self.assertIn("late.txt", self.problems())

    def test_the_reasons_hold_no_command(self):
        def why(fn, *args):
            with self.assertRaises(pack.Refused) as e:
                fn(*args)
            for p in e.exception.problems:
                self.assertNotRegex(p, COMMAND_WORDS)
        why(pack.check, OTHER)   # not in the list
        why(pack.check, "nonsense")
        self.say("one")
        why(pack.move_out, SID, os.path.join(self.root, "nowhere"))
        os.rename(self.proj(), self.proj() + ".gone")
        why(pack.check, SID)   # the folder is gone
        unclear = pack._unclear("unknown")
        self.assertNotRegex(unclear.problems[0], COMMAND_WORDS)
        for personal, folder in ((["gone"], self.shared), ([], "")):
            mp.bf.write_machine(self.home("A"), IDS["A"], "laptop A",
                                session_move={"folder": folder, "personal": personal})
            why(pack.check, SID)

    def test_to_must_be_another_computer(self):
        self.say("one")
        for to in (IDS["A"], "../x"):
            self.refused("not another computer", pack.move_out, SID, "", to)
        self.assertEqual(self.resumable(), ["A"])

    def test_what_could_not_be_read_from_wsl_is_still_said(self):
        self.say("one")
        self.press()
        with unittest.mock.patch.object(pack, "move_out", return_value=["Moved out", pack.UNREAD_WSL]):
            self.jobs.step()
        self.assertEqual((self.state_of(), self.view()["problems"]), ("note", [pack.UNREAD_WSL]))
        self.assertTrue(self.jobs.stop(SID)[0])


class Restarts(Base):
    def killed(self, patch_on, name, new):
        self.say("one")
        self.press()
        with unittest.mock.patch.object(patch_on, name, new), self.assertRaises(Killed):
            self.jobs.step()
        self.jobs = self.new_jobs()
        self.assertEqual(self.state_of(), "lost")
        self.assertFalse(self.jobs.stop(SID)[0])   # what it left must not be forgotten
        self.assertTrue(self.jobs.hold())   # nothing is being packed: a restart is allowed
        self.jobs.release()

    def test_waiting_jobs_go_on(self):
        self.say("one", age=0)
        self.press()
        self.jobs.step()
        self.jobs = self.new_jobs()
        self.close_it()
        self.jobs.step()
        self.assertEqual((self.view(), self.state()[0]), (None, "offered"))

    def test_killed_before_the_offer_it_is_not_run_again(self):
        def kill(*args, **kw):
            raise Killed
        self.killed(pack, "move_out", kill)
        with unittest.mock.patch.object(pack, "move_out", side_effect=AssertionError("run again")):
            self.jobs.step()
        self.assertIn("the page server stopped during the move", self.problems())
        self.assertEqual((self.resumable(), self.view()["take_back"]), (["A"], False))

    def test_killed_after_the_offer_it_is_done(self):
        real = pack.move_out

        def kill(sid, **kw):
            real(sid, **kw)
            raise Killed
        self.killed(pack, "move_out", kill)
        self.jobs.step()
        self.assertEqual((self.view(), self.state()[0]), (None, "offered"))

    def test_the_folder_away_after_a_kill_it_looks_again_later(self):
        real = pack.move_out

        def kill(sid, **kw):
            real(sid, **kw)
            raise Killed
        self.killed(pack, "move_out", kill)
        os.rename(self.shared, self.shared + ".gone")
        self.jobs.step()
        self.assertEqual(self.state_of(), "lost")
        os.rename(self.shared + ".gone", self.shared)
        self.later()
        self.assertIsNone(self.view())

    def test_killed_after_the_copy_was_put_away_take_back_brings_it(self):
        def kill(store, record):   # a kill runs no clean-up, so undo move_out's
            raise Killed
        with unittest.mock.patch.object(pack, "_bring_back", lambda kept, transcript: None), \
                unittest.mock.patch.object(pack, "_drop", lambda away: None):
            self.killed(move.FolderStateStore, "offer", kill)
        self.assertEqual(self.resumable(), [])
        self.jobs.step()
        self.assertIn("stopped during the move", self.problems())
        self.assertTrue(self.view()["take_back"])
        self.assertTrue(self.jobs.press("back", [SID])[0])
        self.jobs.step()
        self.assertEqual((self.view(), self.resumable()), (None, ["A"]))

    def test_a_damaged_file(self):
        path = t.shared_path(moving.FILE)
        for text in ("{not json", "[1]", '{"jobs": 5}', ""):
            mp.write(path, text)
            self.assertEqual(self.new_jobs().view(), [], text)
        good = {"id": SID, "kind": "move", "to": IDS["B"], "to_label": "b", "ids": [SID], "after": [],
                "pressed": self.now, "state": "wait", "checked": False, "take_back": False, "problems": []}
        bad = [dict(good, id="../x"), dict(good, to=""), dict(good, state="moving"), dict(good, pressed="now"),
               dict(good, pressed=float("nan")), dict(good, ids=["x"]), dict(good, to_label="a\nb"),
               dict(good, problems=[5]), dict(good, kind="delete"), 5, None]
        mp.write(path, json.dumps({"jobs": bad + [dict(good, id=OTHER, ids=[OTHER], extra=1)]}))
        self.assertEqual([j["id"] for j in self.new_jobs().view()], [OTHER])

    def test_an_unwritable_file_starts_nothing(self):
        self.say("one")
        os.makedirs(t.shared_path(moving.FILE))
        self.assertFalse(self.press()[0])
        self.assertEqual(self.jobs.view(), [])


class TakeBack(Base):
    def test_take_back(self):
        self.say("one")
        pack.move_out(SID, to=IDS["B"], to_label="laptop B")
        self.assertEqual(self.jobs.press("back", [SID]), (True, "Taking back"))
        self.jobs.step()
        self.assertEqual((self.view(), self.resumable(), self.state()[0]), (None, ["A"], "none"))
        self.assertTrue(self.history.lines()[0]["taken_back"])

    def test_take_back_when_the_other_computer_has_it(self):
        self.say("one")
        pack.move_out(SID)
        self.assertEqual(move.FolderStateStore(self.shared).claim(self.record(), IDS["B"]), "ok")
        self.jobs.press("back", [SID])
        self.jobs.step()
        self.assertIn("moving it in now", self.problems())
        self.assertEqual(self.resumable(), [])


class Cards(Base):
    def card(self, name, text):
        mp.write(os.path.join(self.shared, move.CARDS, name), text)

    def test_write_and_read(self):
        history.cards(self.shared, self.history)
        path = os.path.join(self.shared, move.CARDS, IDS["A"] + ".json")
        first = os.stat(path).st_mtime_ns
        os.utime(path, ns=(first - 10 ** 10,) * 2)
        history.cards(self.shared, self.history)
        self.assertEqual(os.stat(path).st_mtime_ns, first - 10 ** 10)   # not written again
        self.assertEqual(self.history.computers, [])                    # never this computer's own
        mp.bf.write_machine(self.home("A"), IDS["A"], "new name")
        history.cards(self.shared, self.history)
        self.assertEqual(move.read_cards(self.shared, IDS["B"]), [{"id": IDS["A"], "label": "new name"}])

    def test_bad_cards_are_left_out(self):
        good = json.dumps({"id": IDS["B"], "label": "laptop B", "at": "x"})
        self.card(IDS["B"] + ".json", good)
        self.card("c" * 32 + ".json", good)   # the name does not match the id
        self.card("d" * 32 + ".json", "{")
        self.card("e" * 32 + ".json", json.dumps({"id": "e" * 32, "label": "x" * 101}))
        self.card("f" * 32 + ".json", json.dumps({"id": "f" * 32, "label": "a\nb"}))
        self.card("g" * 32 + ".json", json.dumps({"id": "g" * 32, "label": "ok", "pad": "x" * 5000}))
        self.card("h" * 32 + ".json", json.dumps({"id": "h" * 32, "label": "  "}))
        self.card("notes.txt", "x")
        self.assertEqual(move.read_cards(self.shared, IDS["A"]), [{"id": IDS["B"], "label": "laptop B"}])

    def test_no_folder_is_made_when_the_synced_folder_is_away(self):
        gone = self.shared + ".gone"
        move.write_card(gone, IDS["A"], "a")
        self.assertFalse(os.path.exists(gone))

    def test_the_cards_folder_is_not_a_session(self):
        store = move.FolderStateStore(self.shared)
        self.say("one")
        move.write_card(self.shared, IDS["B"], "laptop B")
        self.card("x.json", "junk")
        self.assertEqual((store.list(), store.table()), ([], []))
        pack.move_out(SID)
        self.assertEqual([h["key"] for h in store.list()], [SID])
        self.assertEqual((store.holder([SID])["state"], store.key_for([SID]), len(store.table())), ("offered", SID, 1))


class Routes(Base):
    def setUp(self):
        super().setUp()
        port = free_port()
        self.stop = threading.Event()
        for name, new in (("PORT", port), ("_pusher", {"thread": None, "stop": self.stop}), ("HUB_ON", False),
                          ("MOVES", history.History()), ("MOVING", moving.Jobs())):
            p = unittest.mock.patch.object(web, name, new)
            p.start()
            self.addCleanup(p.stop)
        move.write_card(self.shared, IDS["B"], "laptop B")
        mp.write(os.path.join(self.home("A"), "session-events.jsonl"),
                 json.dumps(start(SID, 0, cwd=self.proj())) + "\n" + json.dumps(end(SID, 5)) + "\n")
        self.say("one", age=0)
        self.server = web.Server(("127.0.0.1", port), web.Handler)
        serving = threading.Thread(target=self.server.serve_forever, daemon=True)
        serving.start()
        self.base = f"http://127.0.0.1:{port}"

        def shut():
            self.stop.set()
            web.MOVING.wake.set()
            self.server.shutdown()
            self.server.server_close()
            for name in ("moves", "moving", "news"):
                if web._pusher.get(name):
                    web._pusher[name].join(20)
        self.addCleanup(shut)
        self.assertTrue(web.start_moves())
        for _ in range(100):
            if web.MOVES.computers:
                break
            time.sleep(0.05)

    def call(self, path, body=None, token=None):
        data = None if body is None else json.dumps(body).encode()
        headers = {} if body is None else {"X-Tracker-Token": web.TOKEN if token is None else token}
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + path, data=data, headers=headers,
                                                               method="GET" if body is None else "POST"),
                                        timeout=20) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def move(self, **kw):
        return self.call("/api/session-move-out", dict({"id": SID, "to": IDS["B"]}, **kw))

    def test_press_status_stop(self):
        code, answer = self.move()
        self.assertEqual((code, answer["message"]), (200, "Moving out to laptop B"))
        moves = self.call("/api/status?wsl=0")[1]["moves"]
        self.assertEqual(moves["computers"], [{"id": IDS["B"], "label": "laptop B"}])
        self.assertEqual([(j["id"], j["to"]) for j in moves["jobs"]], [(SID, "laptop B")])
        self.assertEqual(self.call("/api/session-move-stop", {"id": SID})[0], 200)
        self.assertEqual(self.call("/api/status?wsl=0")[1]["moves"]["jobs"], [])

    def test_what_is_refused(self):
        self.assertEqual(self.call("/api/session-move-out", {"id": SID, "to": IDS["B"]}, token="no")[0], 403)
        for body in ({"id": SID, "to": IDS["A"]}, {"id": SID, "to": "c" * 32}, {"id": OTHER, "to": IDS["B"]},
                     {"id": "../x", "to": IDS["B"]}, {"id": SID, "to": IDS["B"], "label": "evil"},
                     {"id": SID, "to": IDS["B"], "folder": "C:/"}, []):
            self.assertEqual(self.call("/api/session-move-out", body)[0], 400, body)
        with unittest.mock.patch.object(web.Handler, "_client_ip", lambda h: "192.0.2.7"):
            for path in ("/api/session-move-out", "/api/session-move-stop", "/api/session-move-back"):
                self.assertEqual(self.call(path, {"id": SID, "to": IDS["B"]})[0], 403)
        self.assertEqual(web.MOVING.view(), [])

    def test_restart_and_stop_wait_for_a_pack(self):
        packing, done = threading.Event(), threading.Event()

        def slow(*args, **kw):
            packing.set()
            done.wait(20)
            return []
        self.say("two")
        with unittest.mock.patch.object(pack, "move_out", slow):
            self.move()
            self.assertTrue(packing.wait(30))
            for path in ("/api/restart", "/api/stop"):
                code, answer = self.call(path, {})
                self.assertEqual((code, answer["error"]), (409, web.MOVE_BUSY["error"]), path)
            self.assertEqual(self.call("/api/session-move-stop", {"id": SID})[0], 409)
            done.set()

    def test_from_the_press_to_the_moved_row(self):
        self.say("one")   # closed and quiet
        [item] = [i for i in self.call("/api/sessions?wsl=0")[1]["groups"]["notparked"] if i["id"] == SID]
        self.assertTrue(item["resume"])   # read before the move, as by an open page
        self.assertEqual(self.move()[0], 200)
        for _ in range(300):
            if not self.call("/api/status?wsl=0")[1]["moves"]["jobs"]:
                break
            time.sleep(0.2)
        [item] = self.call("/api/sessions?wsl=0")[1]["groups"]["moved"]
        self.assertEqual((item["id"], item["resume"], item["moved"]["to"], item["moved"]["accepted"]),
                         (SID, "", "laptop B", False))

    def test_the_job_is_in_nothing_that_is_sent(self):
        self.move()
        for doc in (web.snapshot(), web._push_snap({})):
            self.assertNotIn("laptop B", json.dumps(doc, default=str))
            self.assertNotIn("moving", doc)


if __name__ == "__main__":
    unittest.main()
