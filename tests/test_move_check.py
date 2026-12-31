""""What happened?": every state, from `tracker.py session-check` and from the page's route."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import contextlib
import io
import json
import os
import sys
import threading
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import test_move_in as mi  # noqa: E402
import test_move_pack as mp  # noqa: E402
import tracker as t  # noqa: E402
import tracker_check as check  # noqa: E402
import tracker_move as move  # noqa: E402
import tracker_pack as pack  # noqa: E402
import tracker_web as web  # noqa: E402
from test_move_cut import Cut, files, kill  # noqa: E402
from test_moving import Killed  # noqa: E402

SID, OTHER, IDS = mp.SID, mp.OTHER, mp.IDS
THIRD = "c" * 32
NEVER = ("claim", "offer-", "arrived-", "landed", "record", ".json\"")


class Check(mp.Laptops):
    def setUp(self):
        super().setUp()
        windows = unittest.mock.patch.object(pack, "WINDOWS", True)
        windows.start()
        self.addCleanup(windows.stop)

    def one(self, sid=SID):
        before = self.everything()
        [a] = check.report([sid])
        self.assertEqual(self.everything(), before, "it changed something")
        words = " ".join([a["where"], a["what"], a["now"]])
        for word in NEVER:
            self.assertNotIn(word, words.lower())
        return a

    def says(self, where, *now, sid=SID, commands=()):
        a = self.one(sid)
        self.assertEqual(a["where"], where, a)
        for part in now:
            self.assertIn(part, a["what"] + " " + a["now"])
        self.assertEqual(a["commands"], [check.command(*c) for c in commands], a)
        return a

    def offer(self, to="B"):
        self.say("one")
        pack.move_out(SID, to=THIRD if to == "C" else IDS[to] if to else "", to_label="laptop " + to if to else "")

    def store(self):
        return move.FolderStateStore(self.shared)

    def record(self):
        return self.store().holder([SID])["record"]

    def pack_file(self):
        return os.path.join(self.shared, *self.record()["pack"].split("/"))

    def test_the_command_has_the_full_path_of_this_clone(self):
        self.assertEqual(check.command("session-check"), f'python "{check.TRACKER}" session-check')
        self.assertTrue(os.path.isabs(check.TRACKER) and os.path.isfile(check.TRACKER))

    def test_waiting_to_be_moved_in_there_and_here(self):
        self.offer()
        cancel, pull = ("move-out", "--cancel", SID), ("session-pull", SID)
        self.says("Waiting to be moved in on laptop B", "this computer moved it out on ", "press Take back",
                  commands=[cancel])
        self.on("B")
        self.says("Waiting to be moved in here", "laptop A moved it out", "Press Move in", commands=[pull])

    def test_offered_to_a_third_computer(self):
        self.offer(to="C")
        self.on("B")
        self.says("Waiting to be moved in on laptop C", "Nothing to do here")

    def test_the_pack_missing_or_not_whole(self):
        self.offer()
        path = self.pack_file()
        with open(path, "r+b") as f:
            f.truncate(10)
        self.says("Waiting to be moved in on laptop B", "not all here yet", commands=[("move-out", "--cancel", SID)])
        self.on("B")
        self.says("Waiting to be moved in here", "not all here yet", "Wait for your sync", commands=[
            ("session-pull", SID)])
        os.remove(path)
        self.says("Waiting to be moved in here", "is missing", commands=[("session-pull", SID)])

    def test_a_different_copy_here(self):
        self.offer()
        self.on("B")
        self.say("something else")
        self.says("Waiting to be moved in here, but a copy here does not match", self.transcript("B"),
                  "cannot be merged", commands=[("session-pull", SID)])

    def test_an_older_copy_here_is_no_problem(self):
        self.offer()
        self.on("B")
        pack.pull()
        self.say("two")
        pack.move_out(SID)
        self.on("A")
        self.says("Waiting to be moved in here", "Press Move in", commands=[("session-pull", SID)])

    def test_being_moved_in_by_another(self):
        self.offer(to="")
        self.assertEqual(self.store().claim(self.record(), THIRD), "ok")
        self.says(f"Being moved in on {THIRD[:8]}", "has not finished", "Wait")

    def test_arrived_and_taken_over(self):
        self.offer()
        self.on("B")
        pack.pull()
        a = self.one()
        self.assertEqual((a["where"], a["commands"]), ("On this computer", [t.resume_cmd(
            t.collect(show_all=True, wsl=False)[0][0])]))
        self.assertIn("Moved in from laptop A", a["what"])
        self.on("A")
        self.says("On laptop B", "Work on it there")

    def test_arrived_and_the_conversation_is_gone(self):
        self.offer()
        self.on("B")
        pack.pull()
        os.remove(self.transcript("B"))
        self.says("Arrived on this computer, but its conversation is not here now", "session-move-backup")

    def test_taken_back(self):
        self.offer()
        pack.cancel(SID)
        self.says("On this computer", "took it back", "Nothing to do")
        self.on("B")
        self.says("On laptop A", "took it back", "Work on it there")

    def test_taken_back_but_not_put_back(self):
        self.offer()
        self.assertTrue(self.store().cancel(self.record(), IDS["A"]))
        self.says("Taken back, but not put back", commands=[("move-out", "--cancel", SID)])
        pack.cancel(SID)
        self.assertEqual(self.resumable(), ["A"])

    def test_taken_back_after_a_round_trip_but_not_put_back(self):
        self.offer()
        self.on("B")
        pack.pull()
        self.say("two")
        pack.move_out(SID)
        self.assertTrue(self.store().cancel(self.record(), IDS["B"]))
        self.says("Taken back, but not put back", commands=[("move-out", "--cancel", SID)])

    def test_put_away_but_never_offered(self):
        self.say("one")
        with unittest.mock.patch.object(move.FolderStateStore, "offer", side_effect=Killed), \
                unittest.mock.patch.object(pack, "_bring_back", lambda kept, transcript: None), \
                unittest.mock.patch.object(pack, "_drop", lambda away: None), self.assertRaises(Killed):
            pack.move_out(SID)
        a = self.says("Put away on this computer, but never offered", "Take back",
                      commands=[("move-out", "--cancel", SID)])
        self.assertEqual(check.report(), [a])
        pack.cancel(SID)
        self.assertEqual(self.resumable(), ["A"])

    def test_put_away_by_something_else(self):
        """A note without the place it came from: the command to take it back would refuse, so it is not offered."""
        away = os.path.join(self.home("A"), pack.KEEP, "out-20260102-030405-" + SID[:8])
        mp.write(os.path.join(away, SID + ".jsonl"), "{}\n")
        mp.write(os.path.join(away, "moved.json"), json.dumps({"to": "somewhere", "at": "2026-01-02T03:04:05"}))
        a = self.says("Not known: it was moved out by something else", "other computers first")
        self.assertIn("on 2026-01-02 03:04", a["what"])
        self.assertEqual(check.report(), [a])
        with self.assertRaises(pack.Refused):
            pack.cancel(SID)

    def test_no_move_of_it(self):
        self.say("one")
        self.says("On this computer", "no move of it")
        self.says("Not known here", "Check the ID", sid=OTHER, commands=[("session-check", OTHER)])

    def test_still_syncing(self):
        self.offer()
        [offer] = files(self.shared, "offer-")
        mp.write(offer, "{")
        self.says("Not known yet", "up to date", commands=[("session-check", SID)])

    def test_split(self):
        self.offer(to="")
        record = self.record()
        for machine in (IDS["B"], THIRD):
            self.store()._act("claim", record, machine)
        self.says("Two copies may exist", "cannot be merged")

    def test_the_folder_away_or_not_set_up(self):
        self.offer()
        os.rename(self.shared, self.shared + ".gone")
        self.says("Not known", "is not there", "Settings > Session move", commands=[("session-check", SID)])
        [a] = check.report()
        self.assertEqual(a["commands"], [check.command("session-check")])

    def test_all_of_them_newest_first_and_the_command_line(self):
        self.assertEqual(check.text(check.report()), ["No session has been moved yet."])
        self.offer()
        self.say("two", sid=OTHER)
        with unittest.mock.patch.object(t, "stamp", lambda *a: "2099-01-01T00:00:00+00:00"):
            pack.move_out(OTHER)
        self.assertEqual([a["id"] for a in check.report()], [OTHER, SID])
        for args, ids in (([], [OTHER, SID]), ([SID.upper()], [SID])):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(t.main(["session-check", *args]), 0)
            for sid in ids:
                self.assertIn(sid, out.getvalue())
            self.assertIn("Where: Waiting to be moved in", out.getvalue())
        for bad in (["x"], ["--all"], [SID, OTHER]):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(t.main(["session-check", *bad]), 2)


class CutOff(Cut):
    """This computer started to move it in and was killed, at each step."""

    def says(self, *parts, commands):
        before = self.everything()
        [a] = check.report([SID])
        self.assertEqual(self.everything(), before)
        self.assertEqual(a["where"], "Being moved in on this computer, not finished", a)
        for part in parts:
            self.assertIn(part, a["what"] + " " + a["now"])
        self.assertEqual(a["commands"], [check.command(*c) for c in commands])

    pull, give_up = ("session-pull", SID), ("session-pull", "--release", SID)

    def test_before_the_conversation_arrived(self):
        self.killed(pack, "_last_shared")
        self.says("stopped before the conversation arrived", commands=[self.pull, self.give_up])

    def test_only_the_last_step_missing_then_continued(self):
        self.cut()
        self.says("Only telling the other computer is missing", "Nothing is lost", commands=[self.pull])
        self.say("I went on")
        self.says("gone on working", commands=[self.pull])

    def test_a_copy_that_does_not_match(self):
        self.cut()
        mp.write(self.transcript("B"), "another\n")
        self.says("not the one that was sent", self.transcript("B"), commands=[self.pull, self.give_up])

    def test_a_copy_that_nothing_speaks_for(self):
        self.cut()
        self.store().unland(self.record(), IDS["B"])
        self.says("nothing says that it is the one", "keep one", commands=[self.pull, self.give_up])

    def test_killed_after_arrived_before_the_row(self):
        self.killed(pack, "_list_here")
        [a] = check.report([SID])
        self.assertEqual((a["where"], a["commands"]), ("On this computer", [check.command(*self.pull)]))
        self.assertIn("not in the list yet", a["what"])


class Route(mi.Routes):
    """The page's button."""

    def ask(self, body, **kw):
        return self.call("/api/session-move-check", body, **kw)

    def test_the_answer_and_what_is_refused(self):
        self.offer()
        self.serve("B")
        self.until(lambda: self.moves()["incoming"])
        code, got = self.ask({"id": SID})
        self.assertEqual((code, got["answer"]["where"]), (200, "Waiting to be moved in here"))
        self.assertEqual(self.ask({"id": SID}, token="no")[0], 403)
        for body in ({"id": OTHER}, {"id": "../x"}, {"id": SID, "folder": "C:/"}, {}, []):
            self.assertEqual(self.ask(body)[0], 400, body)
        with unittest.mock.patch.object(web.Handler, "_client_ip", lambda h: "192.0.2.7"):
            self.assertEqual(self.ask({"id": SID})[0], 403)
        self.assertEqual(self.call("/api/session-move")[1]["check"], check.command("session-check"))
        for doc in (web.snapshot(), web._push_snap({})):
            self.assertNotIn("session-check", json.dumps(doc, default=str))

    def test_a_slow_folder_is_said_and_the_server_goes_on(self):
        self.offer()
        self.serve("B")
        self.until(lambda: self.moves()["incoming"])
        done = threading.Event()
        with unittest.mock.patch.object(web, "CHECK_WAIT", 0.2), \
                unittest.mock.patch.object(check, "report", lambda ids: done.wait(30) and []):
            self.assertEqual(self.ask({"id": SID}), (503, {"ok": False, "message": web.CHECK_SLOW}))
            self.assertTrue(self.moves())
            done.set()


for name in [n for n in dir(mi.Routes) if n.startswith("test_")]:
    setattr(Route, name, None)   # run once, in test_move_in.py

if __name__ == "__main__":
    unittest.main()
