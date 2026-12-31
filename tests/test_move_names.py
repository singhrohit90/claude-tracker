"""One session, one name: the same on the page, in the offer and on the computer it moved to. Two fake laptops as in
test_move_pack.py, made-up conversations only."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import functools
import json
import os
import sys
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import test_move_history as mh  # noqa: E402
import test_move_pack as mp  # noqa: E402
import tracker as t  # noqa: E402
import tracker_check as check  # noqa: E402
import tracker_history as history  # noqa: E402
import tracker_move as move  # noqa: E402
import tracker_pack as pack  # noqa: E402

SID = mp.SID


class Names(mh.Moved):
    def record(self, kind, value):
        key = {"ai-title": "aiTitle", "custom-title": "customTitle"}[kind]
        age = os.path.getmtime(self.transcript())
        with open(self.transcript(), "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"type": kind, key: value, "sessionId": SID}) + "\n")
        os.utime(self.transcript(), (age, age))

    def running(self, name, source):
        """The row's name while its window is open, with this name in Claude Code's status file."""
        status = mp.write(os.path.join(self.home(self.lap), "sessions", "4242.json"), json.dumps(
            {"sessionId": SID, "pid": 4242, "startedAt": 1_700_000_000_000, "name": name, "nameSource": source,
             "cwd": self.proj(), "kind": "interactive"}))
        live = functools.partial(t.live_sessions, alive=lambda pid, started: True)
        with unittest.mock.patch.object(t, "live_sessions", live):
            group, item = self.row()
        os.remove(status)
        self.assertEqual(group, "running")
        return item["name"]

    def restarted(self):
        """What a new page server knows: only its saved index."""
        t.index_close()
        t._artifacts.clear()
        t._found.clear()
        t.index_open()

    def incoming(self):
        h = history.History()
        history.read_moves(self.shared, h)
        return [x["name"] for x in h.incoming]

    def told(self):
        [answer] = check.report([SID])
        self.assertIn(answer["name"], check.text([answer])[0])
        return answer["name"]

    def stages(self, shown, live=None, source="auto"):
        """Every place the session's name appears, from the running window to Take back."""
        seen = {}
        if live:
            seen["running"] = self.running(live, source)
        seen["after /exit"] = self.row()[1]["name"]
        pack.move_out(SID)
        seen["offer"] = move.FolderStateStore(self.shared).holder([SID])["record"]["name"]
        seen["moved out, waiting"] = self.row()[1]["name"]
        seen["session-check there"] = self.told()
        self.restarted()
        seen["after a server restart"] = self.row()[1]["name"]
        self.on("B")
        [seen["waiting under Moved in"]] = self.incoming()
        seen["session-check here"] = self.told()
        seen["moved in"] = pack.pull()[0][len("Moved in: "):].split(" from ")[0]
        seen["row after it arrived"] = self.row()[1]["name"]
        self.on("A")
        group, item = self.row()
        self.assertEqual(group, "moved")
        seen["moved out, accepted"] = item["name"]
        self.on("B")
        pack.move_out(SID)
        seen["moved out again"] = self.row()[1]["name"]
        pack.cancel(SID)
        seen["after Take back"] = self.row()[1]["name"]
        self.on("B")
        t.append_json(os.path.join(self.home("B"), "session-events.jsonl"),
                      {"at": t.stamp(), "session_id": SID, "pid": 0, "event": "start", "source": "resume",
                       "cwd": self.proj(), "transcript": self.transcript()})
        seen["moved in and started"] = self.running("proj-12", "derived")
        self.assertEqual(seen, dict.fromkeys(seen, shown))

    def setUp(self):
        super().setUp()
        self.addCleanup(t._artifacts.clear)
        self.addCleanup(t.index_close)
        self.say("one")
        for lap in "AB":   # the hook names the transcript in its start line
            first = dict(mh.start(SID, 0, cwd=self.proj(lap)), transcript=os.path.join(
                self.project_dir(lap), SID + ".jsonl"))
            mp.write(os.path.join(self.home(lap), "session-events.jsonl"),
                     json.dumps(first) + "\n" + json.dumps(mh.end(SID, 5)) + "\n")
        t.index_open()

    def test_claudes_own_title(self):
        self.record("ai-title", "an earlier title")
        self.record("ai-title", "word memory game")
        self.stages("word memory game", live="word memory game")

    def test_your_name_comes_before_claudes_title(self):
        self.record("custom-title", "my name")
        self.record("ai-title", "claude says otherwise")
        self.stages("my name", live="my name", source="user")

    def test_renamed_after_it_started_with_another_name(self):
        with open(os.path.join(self.home("A"), "session-events.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(mh.start(SID, 6, cwd=self.proj(), source="resume"), name="old name")) + "\n")
            f.write(json.dumps(mh.end(SID, 7)) + "\n")
        self.record("custom-title", "new name")
        self.stages("new name")

    def test_done(self):
        self.record("custom-title", "Done - my fix")
        self.stages("Done - my fix")

    def test_no_name_at_all(self):
        self.stages("proj")

    def test_parking_keeps_claudes_title(self):
        self.record("ai-title", "word memory game")
        self.assertEqual(t.session_name(self.transcript())[0], "word memory game")

    def test_the_offers_name_comes_before_the_folder_name(self):
        self.record("ai-title", "word memory game")
        pack.move_out(SID)
        with unittest.mock.patch.object(t, "_saved_states", lambda *a, **k: []):   # nothing was ever read here
            self.assertEqual(self.row()[1]["name"], "word memory game")



for _name in dir(mh.Moved):   # its own tests run in their own file
    if _name.startswith("test_") and _name not in Names.__dict__:
        setattr(Names, _name, None)

if __name__ == "__main__":
    unittest.main()
