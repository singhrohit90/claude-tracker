"""A session that moved in and was never started here: the row says so, and it can be moved on at once. Two fake
laptops as in test_move_pack.py, made-up conversations only."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import contextlib
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import test_move_history as mh  # noqa: E402
import test_move_pack as mp  # noqa: E402
import tracker as t  # noqa: E402
import tracker_pack as pack  # noqa: E402
import tracker_snapshot as hub_rows  # noqa: E402

SID = mp.SID


class Arrived(mh.Moved):
    def there(self):
        """One session, moved from A and in on B, where nothing has run it."""
        self.say("one")
        pack.move_out(SID)
        self.on("B")
        pack.pull()

    def event(self, **line):
        t.append_json(os.path.join(self.home(self.lap), "session-events.jsonl"),
                      dict({"session_id": SID, "pid": 0, "at": t.stamp()}, **line))

    def start(self, source="resume"):
        self.event(event="start", source=source, cwd=self.proj(), transcript=self.transcript())

    def arrived(self):
        return self.row()[1].get("arrived")

    def test_it_says_where_it_came_from_and_when(self):
        self.say("one")
        self.assertIsNone(self.arrived(), "a session that never moved")
        pack.move_out(SID)
        self.on("B")
        pack.pull()
        got = self.arrived()
        self.assertEqual(got["from"], "laptop A")
        self.assertIsNotNone(t.parse_time(got["at"]))

    def test_until_it_is_started_here(self):
        self.there()
        self.start()
        self.assertIsNone(self.arrived())
        self.event(event="end")
        self.assertIsNone(self.arrived(), "once it has run it follows the normal rules")

    def test_dealt_with_by_dismiss(self):
        self.there()
        t.append_json(t.path("session-intent.jsonl"), {"at": t.stamp(), "session_id": SID, "intent": "done",
                                                       "name": "n", "cwd": self.proj(), "by": "dismiss"})
        self.assertIsNone(self.arrived())

    def test_a_done_one_can_be_dismissed_from_the_command_line(self):
        self.say("one")
        t.append_json(t.path("session-intent.jsonl"), {
            "at": t.stamp(), "session_id": SID, "intent": "done", "name": "n", "cwd": self.proj()})
        pack.move_out(SID)
        self.on("B")
        pack.pull()
        self.assertIsNotNone(self.arrived())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(t.cmd_dismiss([SID]), 0, out.getvalue())
        self.assertIn("already done", out.getvalue())
        group, item = self.row()
        self.assertEqual((group, item.get("arrived")), ("done", None))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(t.cmd_dismiss([SID]), 1, "nothing is left to dismiss")

    def test_one_that_arrived_with_an_earlier_version(self):
        self.there()
        f = os.path.join(self.home("B"), "session-events.jsonl")
        lines = [json.loads(x) for x in mp.read(f).splitlines()]
        for x in lines:
            x.pop("from", None)   # an earlier version did not note the computer on the start line
        mp.write(f, "".join(json.dumps(x) + "\n" for x in lines))
        t._found.clear()
        self.assertEqual(self.arrived()["from"], "laptop A")

    def test_moved_out_again_at_once(self):
        self.there()
        self.assertEqual(pack.in_use(SID, [SID]), ("", 0), "only its files were just written")
        pack.move_out(SID)   # no --folder, no wait and no /exit
        group, item = self.row()
        self.assertEqual((group, item.get("arrived")), ("moved", None))
        self.assertEqual([(m["from"], m["to"]) for m in item["moves"]][0], ("laptop A", "laptop B"))
        self.on("A")
        pack.pull(SID)
        self.assertEqual(self.arrived()["from"], "laptop B")
        self.assertEqual([(m["from"], m["to"]) for m in self.row()[1]["moves"]],
                         [("laptop A", "laptop B"), ("laptop B", "laptop A")])

    def test_the_time_of_a_move_nobody_has_accepted(self):
        self.say("one")
        pack.move_out(SID)
        out = self.row()[1]["moved"]
        self.assertFalse(out["accepted"])
        self.assertIsNotNone(t.parse_time(out["at"]), "when it was moved out")

    def test_into_a_second_profile(self):
        two = os.path.join(self.root, "B", ".two")
        mp.bf.write_machine(self.home("B"), mp.IDS["B"], "laptop B", session_move={
            "folder": self.shared, "projects": os.path.join(self.root, "B", "src"), "personal": []},
            profiles=[{"dir": self.home("B"), "label": "one"}, {"dir": two, "label": "two"}])
        t.append_json(os.path.join(two, "session-events.jsonl"),
                      {"at": "2026-01-01T10:00:00+00:00", "session_id": "0" * 36, "cwd": self.proj("B"), "pid": 0,
                       "event": "start", "source": "startup"})
        self.say("one")
        pack.move_out(SID)
        self.on("B")
        pack.pull(profile="two")
        item = self.row()[1]
        self.assertEqual((item["profile"], item["arrived"]["from"]), ("two", "laptop A"))
        pack.move_out(SID)   # at once, out of that profile
        self.assertEqual(self.row()[0], "moved")

    def test_one_that_ran_here_still_waits(self):
        self.there()
        self.start()
        self.say("two", age=1)
        self.event(event="end")
        self.assertEqual(pack.in_use(SID, [SID])[0], "quiet")
        self.refused("changed in the last 2 minutes", pack.move_out, SID)

    def test_one_that_wrote_without_a_start_line_waits_too(self):
        self.there()
        later = os.path.getmtime(self.transcript()) + 30
        os.utime(self.transcript(), (later, later))
        self.assertEqual(pack.in_use(SID, [SID])[0], "quiet")

    def test_parked_and_done_arrivals_keep_their_group_and_say_arrived(self):
        for intent, group in (("park", "parked"), ("done", "done")):
            with self.subTest(intent):
                self.setUp()
                self.say("one")
                t.append_json(t.path("session-intent.jsonl"), {
                    "at": t.stamp(), "session_id": SID, "intent": intent, "name": "n", "cwd": self.proj()})
                pack.move_out(SID)
                self.on("B")
                pack.pull()
                got, item = self.row()   # the group and state a hub a version behind knows; the page lists it elsewhere
                self.assertEqual((got, item["arrived"]["from"], item["mark"]), (group, "laptop A", intent))
                self.assertTrue(item["resume"])

    def test_the_field_goes_to_a_hub_only_when_there_is_something_to_say(self):
        self.there()
        self.assertNotIn("arrived", hub_rows.KEEP + hub_rows.FLAGS, "a hub has no use for it")
        self.start()
        self.assertNotIn("arrived", self.row()[1])


for _name in dir(mh.Moved):   # its own tests run in their own file
    if _name.startswith("test_") and _name not in Arrived.__dict__:
        setattr(Arrived, _name, None)

if __name__ == "__main__":
    unittest.main()
