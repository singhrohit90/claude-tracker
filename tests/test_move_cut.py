"""A move in that was cut off: the landed record, the finish from the records, and the row on arrival."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import re
import sys
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import test_move_pack as mp  # noqa: E402
import tracker as t  # noqa: E402
import tracker_mcp  # noqa: E402
import tracker_move as move  # noqa: E402
import tracker_pack as pack  # noqa: E402
import tracker_web as web  # noqa: E402
from test_move_in import Base  # noqa: E402
from test_moving import Killed  # noqa: E402

SID, OTHER, IDS = mp.SID, mp.OTHER, mp.IDS
THIRD = "c" * 32
OLD_RECORD = r"(offer|claim|release|arrived|cancel)-([0-9a-f]{32})\.json"   # as v3.2.0 reads the folder


def kill(*args, **kw):
    raise Killed


def files(shared, start):
    return [os.path.join(d, n) for d, _, names in os.walk(shared) for n in names if n.startswith(start)]


class Cut(mp.Laptops):
    """session-pull on laptop B, killed."""

    def setUp(self):
        super().setUp()
        windows = unittest.mock.patch.object(pack, "WINDOWS", True)
        windows.start()
        self.addCleanup(windows.stop)
        self.there()

    def killed(self, owner, name, new=kill, **kw):
        with unittest.mock.patch.object(owner, name, new), unittest.mock.patch.object(pack, "_undo", kill), \
                self.assertRaises(Killed):
            pack.pull(**kw)

    def cut(self):
        """Killed when only "arrived" and what follows was missing."""
        self.killed(move.FolderStateStore, "arrived")

    def store(self):
        return move.FolderStateStore(self.shared)

    def record(self):
        return self.store().holder([SID])["record"]

    def rows(self):
        return [r for r in t.collect(show_all=True, wsl=False)[0] if r["id"] == SID]

    def row(self):
        [r] = self.rows()
        return r

    def events(self):
        return t.read_jsonl(os.path.join(self.home("B"), "session-events.jsonl"))[0]

    def items(self):
        return [i for items in web.snapshot(wsl=False)["groups"].values() for i in items]

    def finished(self, lines):
        self.assertTrue(lines[0].startswith("Moved in: "), lines)
        self.assertIn(f'claude --resume "{SID}"', lines[-1])
        self.assertIn(self.proj("B"), lines[-1])
        self.assertEqual((self.state()[:2], self.packs(), self.resumable()), (("held", IDS["B"]), [], ["B"]))
        self.assertEqual(self.row()["state"], "exited")


class Finish(Cut):
    def test_the_next_session_pull_finishes_it(self):
        self.cut()
        self.finished(pack.pull())

    def test_a_locked_transcript_does_not_stop_another_move_in(self):
        self.cut()
        self.on("A")
        self.say("other", sid=mp.OTHER)
        pack.move_out(mp.OTHER, to=IDS["B"])
        self.on("B")
        real = pack._starts_with

        def locked(path, *args):
            if path.endswith(SID + ".jsonl"):
                raise PermissionError(13, "in use", path)
            return real(path, *args)

        def of_the_locked():
            found = [os.path.join(d, n) for d, _, names in os.walk(os.path.join(self.shared, SID)) for n in names]
            found.append(self.transcript("B"))
            out = {}
            for f in found:
                with open(f, "rb") as fh:
                    out[f] = fh.read()
            return out
        before = of_the_locked()
        with unittest.mock.patch.object(pack, "_starts_with", locked):
            said = self.refused("cannot be finished", pack.pull, SID)
            self.assertIn("PermissionError", said)
            lines = pack.pull(mp.OTHER)
            self.assertTrue(lines[0].startswith("Moved in: "), lines)
            self.assertTrue(os.path.exists(self.transcript("B", mp.OTHER)))
            self.refused("cannot be finished", pack.pull)   # nothing else waits
        self.assertEqual(of_the_locked(), before)
        self.assertIn("is finished now", pack.pull(SID)[1])

    def test_resumed_and_continued_meanwhile(self):
        self.cut()
        self.say("I went on")
        lines = pack.pull(SID)
        self.assertIn("is finished now", lines[1])
        self.assertEqual((self.state()[:2], self.packs()), (("held", IDS["B"]), []))
        self.assertIn("I went on", mp.read(self.transcript("B")))

    def test_open_now(self):
        self.cut()
        mp.write(os.path.join(self.home("B"), "sessions", "7.json"),
                 json.dumps({"pid": 7, "sessionId": SID, "cwd": self.proj("B"), "startedAt": 1}))
        self.alive.add(7)
        self.assertIn("is finished now", pack.pull(SID)[1])
        self.assertEqual(self.events(), [])   # it was started here: the hook makes its row

    def test_killed_between_the_record_and_the_transcript(self):
        real = pack._place

        def at_the_transcript(src, dest):
            if dest.endswith(SID + ".jsonl"):
                raise Killed
            real(src, dest)
        self.killed(pack, "_place", at_the_transcript)
        self.assertEqual((len(files(self.shared, "landed-")), self.resumable(), self.state()[0]), (1, [], "offered"))
        self.assertIsNone(pack.finish([SID]))
        self.finished(pack.pull())   # over its own claim

    def test_killed_after_arrived(self):
        self.killed(pack, "_list_here")
        self.assertEqual((self.state()[0], len(self.packs()), self.events()), ("held", 1, []))
        self.refused("already moved it in", pack.pull, SID)
        self.assertEqual((self.packs(), self.row()["state"]), ([], "exited"))

    def test_killed_after_the_row(self):
        self.killed(pack, "_remove_pack")
        self.refused("already moved it in", pack.pull, SID)
        self.assertEqual((self.packs(), len(self.events())), ([], 2))

    def test_the_pack_is_gone(self):
        self.cut()
        for path in files(self.shared, ""):
            if path.endswith(".zip"):
                os.remove(path)
        lines = pack.pull(SID)
        self.assertEqual(self.state()[:2], ("held", IDS["B"]))
        self.assertIn("could not be worked out", lines[-2])   # the two laptops keep the project in other folders
        self.assertNotIn("cd ", lines[-1])

    def test_a_copy_that_is_not_what_was_sent(self):
        self.cut()
        with open(self.transcript("B"), "r+b") as f:
            f.write(b"X")
        before = self.everything()
        self.refused("not the one that was sent", pack.pull, SID)
        self.refused("not the one that was sent", pack.pull)
        self.refused("not the one that was sent", pack.release, SID)
        self.assertEqual(self.everything(), before)

    def test_a_shorter_copy_and_two_copies(self):
        self.cut()
        data = mp.read(self.transcript("B"))
        mp.write(self.transcript("B"), data[:10])
        self.refused("not the one that was sent", pack.pull, SID)
        mp.write(self.transcript("B"), data)
        mp.write(os.path.join(self.home("B"), "projects", "other", SID + ".jsonl"), data)
        self.refused("not the one that was sent", pack.pull, SID)
        self.assertEqual(self.state()[0], "offered")

    def test_another_waiting_session_is_not_held_up(self):
        self.on("A")
        self.say("two", sid=OTHER)
        pack.move_out(OTHER)
        self.on("B")
        self.killed(move.FolderStateStore, "arrived", sid=SID)
        mp.write(self.transcript("B"), "another\n")
        self.assertIn("Moved in", pack.pull()[0])
        self.assertEqual(self.store().holder([OTHER])["state"], "held")

    def test_a_released_claim_makes_the_record_void(self):
        self.cut()
        self.assertIn("Released", pack.release(SID)[0])
        self.assertIsNone(self.store().landing(self.record(), IDS["B"]))
        self.assertEqual(self.store().claim(self.record(), IDS["B"]), "ok")
        mp.write(self.transcript("B"), "anything\n")
        self.assertIsNone(pack.finish([SID]))
        self.assertEqual(self.state()[0], "offered")

    def test_release_of_a_session_you_went_on_with_names_the_finish(self):
        self.cut()
        self.say("more")
        self.refused(f"session-pull {SID}, which finishes", pack.release, SID)
        pack.pull(SID)
        self.refused("not moving that session in", pack.release, SID)

    def test_a_move_in_that_failed_leaves_no_record(self):
        real = os.remove

        def remove(p, **kw):
            if str(p) == self.transcript("B"):
                raise PermissionError("in use")
            real(p, **kw)
        with unittest.mock.patch.object(move.FolderStateStore, "arrived", side_effect=OSError("x")), \
                unittest.mock.patch.object(os, "remove", remove), unittest.mock.patch.object(pack.time, "sleep"):
            self.refused("session-pull --release", pack.pull)
        self.assertEqual((files(self.shared, "landed-"), self.resumable()), ([], ["B"]))
        self.assertIsNone(pack.finish([SID]))
        self.assertEqual(self.state()[0], "offered")

    def test_an_old_copy_here(self):
        pack.pull()
        self.say("two")
        pack.move_out(SID)
        self.on("A")
        pack.pull()
        self.say("three")
        pack.move_out(SID)
        self.on("B")   # its copy of the first round is put away, none is resumable
        self.cut()
        self.finished(pack.pull())


class Records(Cut):
    def answers(self):
        store = self.store()
        return store.holder([SID]), store.list(), store.table()

    def test_the_old_versions_answer_the_same_with_it_there(self):
        old = unittest.mock.patch.object(move, "_RECORD", re.compile(OLD_RECORD))
        self.cut()
        new = self.answers()
        with old:
            with_it = self.answers()
        [path] = files(self.shared, "landed-")
        os.remove(path)
        self.assertEqual(self.answers(), new)
        with old:
            self.assertEqual(self.answers(), with_it)
        self.assertEqual(with_it, new)

    def test_without_its_offer_it_says_nothing(self):
        self.cut()
        for path in files(self.shared, "offer-") + files(self.shared, "claim-"):
            os.remove(path)
        self.assertEqual(self.store().holder([SID])["state"], "none")

    def test_damaged_and_huge_ones_are_nothing(self):
        self.cut()
        [path] = files(self.shared, "landed-")
        good = json.loads(mp.read(path))
        before = self.answers()
        for bad in ("", "{", "[1]", "[" * 60000, json.dumps(dict(good, size=0)), json.dumps(dict(good, size=-1)),
                    json.dumps(dict(good, sha256="x")), json.dumps(dict(good, claim="x")),
                    json.dumps(dict(good, machine=THIRD)), json.dumps(dict(good, id=THIRD)),
                    json.dumps(dict(good, event="arrived")), json.dumps(dict(good, pad="x" * move.MAX_RECORD))):
            mp.write(path, bad)
            self.assertIsNone(self.store().landing(self.record(), IDS["B"]), bad[:60])
            self.assertEqual(self.answers(), before)
            self.assertIsNone(pack.finish([SID]))

    def test_a_size_beyond_the_file_is_read_no_further(self):
        self.cut()
        [path] = files(self.shared, "landed-")
        mp.write(path, json.dumps(dict(json.loads(mp.read(path)), size=10 ** 15)))
        self.refused("not the one that was sent", pack.pull, SID)

    def test_no_path_and_no_name_in_it(self):
        self.cut()
        [path] = files(self.shared, "landed-")
        self.assertEqual(sorted(json.loads(mp.read(path))),
                         ["at", "claim", "event", "id", "machine", "offer", "sha256", "size"])


class Row(Cut):
    def test_new_here(self):
        lines = pack.pull()
        r = self.row()
        self.assertEqual((r["state"], r["end_reason"], r["cwd"]), ("exited", "moved_in", self.proj("B")))
        self.assertEqual(lines[-1], "Resume it (PowerShell): " + t.resume_cmd(r))
        self.assertFalse(r["no_conversation"])
        self.assertFalse(r["aborted"] or r["nothing_yet"])

    def test_the_name_is_kept(self):
        pack.pull()
        with open(self.transcript("B"), "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"type": "custom-title", "customTitle": "Done - my fix", "sessionId": SID}) + "\n")
        self.say("two")
        pack.move_out(SID)
        self.on("A")
        pack.pull()
        self.assertEqual(self.row()["name"], "Done - my fix")   # what the row said on the other computer

    def test_a_name_that_is_not_in_the_conversation_comes_from_the_offer(self):
        for path in files(self.shared, "offer-"):
            offer = json.loads(mp.read(path))
            with open(path, "w", encoding="utf-8") as f:
                json.dump(dict(offer, name="Done - named elsewhere"), f)
        pack.pull()
        self.assertEqual(self.row()["name"], "named elsewhere")

    def test_it_had_a_row_and_moves_on_again(self):
        pack.pull()
        self.say("two")
        pack.move_out(SID)
        self.on("A")
        t.append_json(t.path("session-events.jsonl"), {"at": "2026-01-01T10:00:00+00:00", "session_id": SID,
                                                       "cwd": "elsewhere", "pid": 0, "event": "start",
                                                       "source": "startup"})
        t.append_json(t.path("session-intent.jsonl"), {"at": "2026-01-01T11:00:00+00:00", "session_id": SID,
                                                       "intent": "park", "name": "parked name"})
        pack.pull()
        r = self.row()
        self.assertEqual((r["state"], r["cwd"]), ("parked", self.proj("A")))

    def test_started_after_it_arrived_the_row_is_the_hooks(self):
        self.cut()
        t.append_json(t.path("session-events.jsonl"), {"at": t.stamp(), "session_id": SID, "cwd": self.proj("B"),
                                                       "pid": 7, "event": "start", "source": "resume"})
        pack.pull()
        self.assertEqual([e["source"] for e in self.events()], ["resume"])

    def test_hidden(self):
        self.on("A")
        pack.cancel(SID)
        t.append_json(t.shared_path(t.MARKS_FILE), t.mark_line("hide", "session:" + SID, True))
        self.there()
        pack.pull()
        self.row()
        items = [i for i in self.items() if i["id"] == SID]
        self.assertEqual(len(items), 1)
        self.assertEqual(t.may_leave({"x": items}, wsl=False)[0].get("x"), [])

    def test_the_row_is_a_normal_one(self):
        pack.pull()
        [item] = self.items()
        t.append_json(t.path("session-events.jsonl"), {"at": t.stamp(), "session_id": OTHER, "cwd": "x", "pid": 0,
                                                       "event": "start", "source": "startup"})
        other = next(i for i in self.items() if i["id"] == OTHER)
        self.assertEqual(sorted(set(item) - {"arrived"}), sorted(other))
        self.assertTrue(tracker_mcp._REASON.fullmatch(item["end_reason"]))

    def test_two_profiles_keep_one_row(self):
        two = os.path.join(self.root, "B", ".two")
        mp.bf.write_machine(self.home("B"), IDS["B"], "laptop B", session_move={
            "folder": self.shared, "projects": os.path.join(self.root, "B", "src"), "personal": []},
            profiles=[{"dir": self.home("B"), "label": "one"}, {"dir": two, "label": "two"}])
        t.append_json(os.path.join(two, "session-events.jsonl"),
                      {"at": "2026-01-01T10:00:00+00:00", "session_id": SID, "cwd": self.proj("B"), "pid": 0,
                       "event": "start", "source": "startup"})
        pack.pull(profile="one")
        r = self.row()
        self.assertEqual((r["profile"], r["end_reason"]), ("one", "moved_in"))


class Jobs(Base):
    """The page's Move in, its server killed."""

    def killed(self, owner, name):
        self.offer()
        self.press()
        with unittest.mock.patch.object(owner, name, kill), unittest.mock.patch.object(pack, "_undo", kill), \
                self.assertRaises(Killed):
            self.jobs.step()
        self.new_jobs()

    def pressed_again(self):
        self.jobs.stop(SID)
        self.jobs._jobs.clear()   # closed by the owner
        self.read()
        self.press()
        self.jobs.step()

    def test_resumed_and_continued_then_the_server_starts(self):
        self.killed(move.FolderStateStore, "arrived")
        self.say("I went on")
        self.jobs.step()
        self.assertIn("is finished now", self.done()["problems"][0])
        self.assertEqual((self.state()[:2], self.packs()), (("held", IDS["B"]), []))

    def test_a_copy_that_is_not_what_was_sent_is_said_once(self):
        self.killed(move.FolderStateStore, "arrived")
        mp.write(self.transcript("B"), "another\n")
        self.jobs.step()
        self.assertIn("not the one that was sent", self.problems())
        self.assertTrue(self.press()[0])
        self.jobs.step()
        self.assertIn("not the one that was sent", self.problems())

    def test_move_in_finishes_it_without_the_pack(self):
        self.killed(move.FolderStateStore, "arrived")
        entry = list(self.read())
        os.remove(self.pack_file())
        self.jobs._jobs.clear()
        self.history.incoming = entry
        self.press()
        self.jobs.step()
        self.assertEqual(self.state_of(), "note")
        self.assertEqual(self.state()[:2], ("held", IDS["B"]))

    def test_move_in_finishes_what_was_resumed(self):
        self.killed(move.FolderStateStore, "arrived")
        self.say("I went on")
        self.pressed_again()
        self.assertEqual(self.state_of(), "note")


if __name__ == "__main__":
    unittest.main()
