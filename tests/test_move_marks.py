"""The park or done mark of a session travels with it: two fake laptops as in test_move_pack.py, made-up
conversations and comments only."""
import json
import os
import sys
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import test_move_cut as mc  # noqa: E402
import test_move_pack as mp  # noqa: E402
import tracker as t  # noqa: E402
import tracker_move  # noqa: E402
import tracker_pack as pack  # noqa: E402
import tracker_web as web  # noqa: E402

SID = mp.SID
T1, T2 = "2026-03-01T10:00:00+00:00", "2026-03-02T10:00:00+00:00"
NOTE = "ab12cd34ef56ab78"


class Marks(mp.Laptops):
    def setUp(self):
        super().setUp()
        t._found.clear()
        self.say("one")
        self.event("A", event="start", source="startup", at="2026-03-01T09:00:00+00:00",
                   transcript=self.transcript("A"), cwd=self.proj("A"))
        self.event("A", event="end", at="2026-03-01T11:00:00+00:00")

    def on(self, lap):
        super().on(lap)
        t._found.clear()

    def event(self, lap, **line):
        t.append_json(os.path.join(self.home(lap), "session-events.jsonl"), dict({"session_id": SID, "pid": 0}, **line))

    def mark(self, intent="park", at=T1, comment="", note=NOTE):
        t.append_json(t.path("session-intent.jsonl"), {"at": at, "session_id": SID, "intent": intent, "name": "n",
                                                       "cwd": self.proj()})
        if comment:
            t.append_json(t.path(t.MARKS_FILE), {"at": at, "key": "session:" + SID, "comment": comment, "id": note})

    def row(self):
        [r] = [r for r in t.collect(show_all=True, wsl=False)[0] if r["id"] == SID]
        return r

    def comments(self):
        web.take_comments(False)
        return [c["text"] for c in web.read_comments().get(SID, [])]

    def stale(self):
        r = self.row()
        return t.is_stale(r, t.last_typed(t.artifact_sources({SID: r}, r)))

    def send(self):
        pack.move_out(SID)
        self.on("B")
        pack.pull()

    def age(self):
        os.utime(self.transcript(), (os.path.getmtime(self.transcript()) - 600,) * 2)

    def manifest(self, change):
        """Change what the pack's list says, on the way."""
        real = pack._build

        def build(path, items, manifest):
            change(manifest)
            real(path, items, manifest)
        return unittest.mock.patch.object(pack, "_build", build)

    def test_parked_arrives_parked_with_its_comment_and_time(self):
        self.mark(comment="go on with the tests")
        self.send()
        r = self.row()
        self.assertEqual((r["state"], r["intent_at"], self.stale()), ("parked", t.parse_time(T1), False))
        self.assertEqual(self.comments(), ["go on with the tests"])

    def test_done_arrives_done(self):
        self.mark("done")
        self.send()
        self.assertEqual(self.row()["state"], "done")

    def test_stale_stays_stale(self):
        self.mark()
        with open(self.transcript("A"), "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"type": "user", "timestamp": T2, "cwd": self.proj(),
                                "message": {"role": "user", "content": "after the park"}}) + "\n")
        os.utime(self.transcript("A"), (os.path.getmtime(self.transcript("A")) - 600,) * 2)
        self.assertTrue(self.stale())
        self.send()
        self.assertEqual((self.row()["state"], self.stale()), ("parked", True))

    def test_a_row_that_was_not_parked_does_not_arrive_parked(self):
        # done before a /clear closes that work, not what came after it (tracker.inherited_mark)
        before = "77777777-2222-3333-4444-555555555555"
        t.append_json(t.path("session-intent.jsonl"), {"at": T1, "session_id": before, "intent": "done", "name": "n"})
        self.send()
        self.assertEqual(self.row()["state"], "exited")

    def test_there_and_back_keeps_one_row_the_newest_mark_and_one_comment(self):
        self.mark(comment="first")
        self.send()
        self.comments()
        self.age()
        pack.move_out(SID, self.proj())
        self.on("A")
        pack.pull()
        self.assertEqual((self.row()["state"], self.comments()), ("parked", ["first"]))
        self.say("more")
        pack.move_out(SID)
        self.on("B")
        pack.pull()
        self.mark("done", T2, "second", "1234567812345678")
        self.age()
        pack.move_out(SID, self.proj())
        self.on("A")
        pack.pull()
        r = self.row()
        self.assertEqual((r["state"], r["intent_at"], self.comments()),
                         ("done", t.parse_time(T2), ["first", "second"]))

    def test_take_back_leaves_the_row_as_it_was(self):
        self.mark(comment="keep")
        before = (self.row()["state"], self.comments())
        pack.move_out(SID)
        pack.cancel(SID)
        self.assertEqual((self.row()["state"], self.comments()), before)

    def test_a_comment_deleted_on_the_page_does_not_travel(self):
        self.mark(comment="gone")
        self.comments()
        web.comment({"kind": "session", "id": SID, "delete": NOTE, "wsl": False})
        self.send()
        self.assertEqual((self.row()["state"], self.comments()), ("parked", []))

    def test_a_pack_without_the_field_is_taken(self):
        self.mark()
        with self.manifest(lambda m: m.pop("mark")):
            self.send()
        self.assertEqual(self.row()["state"], "exited")

    def test_bad_values_in_the_pack_write_nothing(self):
        self.mark(comment="fine")
        good = {"intent": "park", "at": T1, "comment": {"id": NOTE, "at": T1, "text": "x"}}
        bad = [5, dict(good, intent="hide"), dict(good, at="soon"), dict(good, at="0001-01-01T00:00:00+14:00"),
               dict(good, comment="x"), dict(good, comment=dict(good["comment"], id="../x")),
               dict(good, comment=dict(good["comment"], text="x" * 2001)),
               dict(good, comment=dict(good["comment"], text=7)),
               dict(good, comment=dict(good["comment"], at=None))]
        for value in bad:
            self.assertFalse(pack._mark_ok(value), value)
        with self.manifest(lambda m: m.update(mark=bad[1])):
            pack.move_out(SID)
        self.on("B")
        self.refused("park or done mark", pack.pull)
        self.assertFalse(os.path.exists(os.path.join(self.home("B"), "session-intent.jsonl")))

    def test_a_failed_move_in_leaves_no_mark(self):
        self.mark(comment="c")
        pack.move_out(SID)
        self.on("B")
        with unittest.mock.patch.object(pack, "_place", side_effect=OSError("no")):
            self.assertRaises(OSError, pack.pull)
        for name in ("session-intent.jsonl", t.MARKS_FILE):
            self.assertFalse(os.path.exists(os.path.join(self.home("B"), name)), name)

    def test_hidden_and_parked_stays_hidden(self):
        self.mark(comment="c")
        t.append_json(t.path(t.MARKS_FILE), t.mark_line("hide", "session:" + SID, True))
        self.send()
        rows = t.collect(show_all=True, wsl=False)[0]
        self.assertEqual(self.row()["state"], "parked")
        self.assertEqual(t.may_leave({"x": rows}, wsl=False)[0]["x"], [])

    def cut_at(self, owner, name):
        self.mark(comment="c")
        pack.move_out(SID)
        self.on("B")
        with unittest.mock.patch.object(owner, name, mc.kill), unittest.mock.patch.object(pack, "_undo", mc.kill), \
                self.assertRaises(mc.Killed):
            pack.pull()

    def once(self):
        self.assertEqual((self.row()["state"], self.comments()), ("parked", ["c"]))
        self.assertEqual(len(t.read_jsonl(os.path.join(self.home("B"), "session-intent.jsonl"))[0]), 1)

    def test_a_cut_off_move_in_gets_the_mark_once(self):
        self.cut_at(tracker_move.FolderStateStore, "arrived")
        pack.pull()
        self.once()

    def test_cut_off_after_it_had_arrived(self):
        self.cut_at(pack, "_list_here")
        self.refused("no session is waiting", pack.pull)   # nothing left to say, only what was missing is done
        self.once()

    def test_a_parked_session_with_its_window_closed_moves_without_the_exit_step(self):
        self.mark()
        self.assertEqual(pack.in_use(SID, [SID]), ("", 0))
        pack.move_out(SID)


if __name__ == "__main__":
    unittest.main()
