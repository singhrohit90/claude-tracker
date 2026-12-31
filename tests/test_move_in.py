"""Move in on the page: what waits for this computer (tracker_history), the jobs (tracker_moving) and
the server's route. Two fake laptops as in test_move_pack.py; the waiting is done on a fake clock."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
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
import tracker_news as news  # noqa: E402
import tracker_pack as pack  # noqa: E402
import tracker_web as web  # noqa: E402
from test_moving import COMMAND_WORDS, Killed  # noqa: E402
from test_tracker import end, start  # noqa: E402
from test_web import free_port  # noqa: E402

SID, OTHER, IDS = mp.SID, mp.OTHER, mp.IDS
THIRD = "c" * 32
TERMINAL = ("--force", "--profile", "--release", "session-pull")


class Base(mp.Laptops):
    """Jobs on laptop B; laptop A sends."""

    def setUp(self):
        super().setUp()
        self.now = time.time()
        windows = unittest.mock.patch.object(pack, "WINDOWS", True)
        windows.start()
        self.addCleanup(windows.stop)
        self.history = history.History()
        self.jobs = None

    def new_jobs(self):
        self.jobs = moving.Jobs(self.history, clock=lambda: self.now)
        self.jobs.load()
        return self.jobs

    def offer(self, to="B", sid=SID, text="one"):
        """Move a session out of A; then be on B, with the folder read."""
        self.on("A")
        self.say(text, sid=sid)
        pack.move_out(sid, to=THIRD if to == "C" else IDS[to] if to else "", to_label="laptop " + to if to else "")
        self.on("B")
        if not self.jobs:
            self.new_jobs()
        return self.read()

    def read(self):
        history.read_moves(self.shared, self.history)
        return self.history.incoming

    def press(self, sid=SID, profile=""):
        entry = next(x for x in self.history.incoming if x["id"] == sid)
        return self.jobs.press_in(entry, profile)

    def view(self, sid=SID):
        return next((j for j in self.jobs.view() if j["id"] == sid), None)

    def state_of(self, sid=SID):
        j = self.view(sid)
        return j and j["state"]

    def step(self, seconds=moving.RETRY + 1):
        self.now += seconds
        self.jobs.step()

    def done(self, sid=SID):
        j = self.view(sid)
        self.assertEqual(j["state"], "note", j)
        self.assertIn(f'claude --resume "{sid}"', j["resume"])
        return j

    def problems(self, sid=SID):
        j = self.view(sid)
        self.assertEqual(j["state"], "refused", j)
        for p in j["problems"]:
            self.assertNotRegex(p, COMMAND_WORDS)
            for word in TERMINAL:
                self.assertNotIn(word, p)
        return "\n".join(j["problems"])

    def record(self):
        return move.FolderStateStore(self.shared).holder([SID])["record"]

    def pack_file(self):
        return os.path.join(self.shared, *self.record()["pack"].split("/"))


class Waiting(Base):
    def test_named_to_this_computer(self):
        [x] = self.offer()
        self.assertEqual((x["id"], x["from"], x["here"], x["name"]), (SID, "laptop A", True, self.record()["name"]))
        self.assertTrue(x["at"])
        self.assertEqual(self.press(), (True, "Moving in"))
        self.assertEqual(self.state_of(), "wait")
        self.jobs.step()
        j = self.done()
        self.assertEqual((j["to"], j["name"], j["at"]), ("laptop A", x["name"], x["at"]))
        self.assertIn(self.proj("B"), j["resume"])
        self.assertEqual((self.resumable(), self.state()[:2], self.packs()), (["B"], ("held", IDS["B"]), []))
        self.assertEqual(self.history.incoming, [])   # read again before the job changed
        self.assertTrue(self.jobs.stop(SID)[0])
        self.assertIsNone(self.view())

    def test_offered_to_anyone_and_never_to_the_sender(self):
        [x] = self.offer(to="")
        self.on("A")
        self.assertEqual(self.read(), [])
        self.on("B")
        self.assertEqual(self.read(), [x])

    def test_named_to_a_third_computer(self):
        self.assertEqual(self.offer(to="C"), [])

    def test_taken_back_or_claimed_by_another_is_not_shown(self):
        self.offer(to="")
        store = move.FolderStateStore(self.shared)
        self.assertEqual(store.claim(self.record(), THIRD), "ok")
        self.assertEqual(self.read(), [])
        store.release(self.record(), THIRD)
        self.assertEqual(len(self.read()), 1)
        self.on("A")
        pack.cancel(SID)
        self.on("B")
        self.assertEqual(self.read(), [])

    def test_the_pack_arrives_later_and_half_first(self):
        self.offer()
        path = self.pack_file()
        with open(path, "rb") as f:
            data = f.read()
        os.remove(path)
        [x] = self.read()
        self.assertFalse(x["here"])
        self.press()
        with unittest.mock.patch.object(pack, "pull", side_effect=AssertionError("read too early")):
            self.jobs.step()
            with open(path, "wb") as f:
                f.write(data[:len(data) // 2])
            self.step()
            self.assertEqual(self.state_of(), "wait")
            self.assertFalse(self.read()[0]["here"])
        self.assertEqual(self.state()[2], "")   # not claimed while it waits
        with open(path, "wb") as f:
            f.write(data)
        self.new_jobs()   # Restart server or a reboot
        self.assertEqual(self.state_of(), "wait")
        self.step()
        self.done()

    def test_it_never_arrives(self):
        self.offer()
        os.remove(self.pack_file())
        self.press()
        self.jobs.step()
        self.step(moving.ARRIVE_LIMIT - 100)
        self.assertEqual(self.state_of(), "wait")
        self.step(200)
        self.assertIn("did not arrive", self.problems())
        self.assertTrue(self.view()["again"])

    def test_damaged_or_still_syncing(self):
        self.offer()
        path = self.pack_file()
        with open(path, "rb") as f:
            data = f.read()
        with open(path, "wb") as f:
            f.write(b"x" * len(data))
        self.press()
        tries, real = [], pack.pull

        def counted(*args, **kw):
            tries.append(self.now)
            return real(*args, **kw)
        with unittest.mock.patch.object(pack, "pull", counted):
            for _ in range(400):
                if self.state_of() != "wait":
                    break
                self.step(5)
        self.assertIn("damaged or still syncing", self.problems())
        self.assertGreaterEqual(tries[-1] - tries[0], moving.DAMAGED_LIMIT)
        gaps = [b - a for a, b in zip(tries, tries[1:])]
        self.assertEqual((gaps[:4], max(gaps)), ([5, 10, 20, 40], moving.MAX_PAUSE))
        self.assertEqual((self.resumable(), self.state()[2]), ([], ""))
        with open(path, "wb") as f:
            f.write(data)
        self.assertTrue(self.press()[0])   # Try again
        self.jobs.step()
        self.done()

    def gone_while_waiting(self):
        self.offer(to="")
        os.remove(self.pack_file())
        self.press()
        self.jobs.step()

    def test_taken_back_while_waiting(self):
        self.gone_while_waiting()
        self.on("A")
        pack.cancel(SID)
        self.on("B")
        self.step()
        self.assertIn("taken back", self.problems())
        self.assertFalse(self.view()["again"])

    def test_taken_by_another_while_waiting(self):
        self.gone_while_waiting()
        self.assertEqual(move.FolderStateStore(self.shared).claim(self.record(), THIRD), "ok")
        self.step()
        self.assertIn("another computer has taken it", self.problems())
        self.assertFalse(self.view()["again"])

    def test_the_command_moved_it_in_meanwhile(self):
        self.offer()
        self.press()
        pack.pull(SID)
        self.jobs.step()
        self.assertEqual((self.state_of(), self.view()["resume"]), ("note", ""))

    def test_the_folder_offline(self):
        self.offer()
        lines = self.history.lines()
        os.rename(self.shared, self.shared + ".gone")
        with self.assertRaises(OSError):
            self.read()
        self.assertEqual((self.history.incoming, self.history.lines()), ([], lines))
        later = history.History()
        later.load()   # the old lines of the local file offer no button
        self.assertEqual((later.incoming, later.lines()), ([], lines))
        os.rename(self.shared + ".gone", self.shared)
        self.read()
        self.press()
        os.rename(self.shared, self.shared + ".gone")
        self.jobs.step()
        self.assertEqual(self.state_of(), "wait")
        os.rename(self.shared + ".gone", self.shared)
        self.step()
        self.done()

    def test_a_record_of_v3_2_0_without_a_time(self):
        self.offer()
        folder = os.path.join(self.shared, SID, "records")
        [name] = [n for n in os.listdir(folder) if n.startswith("offer-")]
        record = json.loads(mp.read(os.path.join(folder, name)))
        del record["at"]
        mp.write(os.path.join(folder, name), json.dumps(record))
        [x] = self.read()
        self.assertEqual(x["at"], "")
        self.press()
        self.jobs.step()
        self.done()


class Buttons(Base):
    def test_stop_and_pressed_twice(self):
        self.offer()
        os.remove(self.pack_file())
        self.press()
        self.assertEqual(self.press(), (True, "Already started"))
        self.jobs.step()
        self.assertEqual(self.jobs.stop(SID), (True, "Stopped"))
        self.step()
        self.assertEqual((self.view(), self.resumable(), self.state()[2]), (None, [], ""))
        self.assertEqual(len(self.read()), 1)   # still in the box

    def test_no_stop_or_restart_while_unpacking(self):
        self.offer()
        self.press()
        seen = []

        def unpacking(*args, **kw):
            seen.append((self.jobs.stop(SID)[0], self.jobs.hold(), self.state_of()))
            return ["head", "resume"]
        with unittest.mock.patch.object(pack, "pull", unpacking):
            self.jobs.step()
        self.assertEqual(seen, [(False, False, "work")])
        self.assertTrue(self.jobs.hold())

    def test_a_busy_lock_is_waited_for(self):
        self.offer()
        self.press()
        with unittest.mock.patch.object(pack, "pull", side_effect=pack.Busy("another move command is running")):
            self.jobs.step()
        self.assertEqual(self.state_of(), "wait")
        self.step()
        self.done()

    def test_two_at_once(self):
        self.offer(to="")
        self.offer(to="", sid=OTHER, text="two")
        self.assertCountEqual([x["id"] for x in self.history.incoming], [SID, OTHER])   # the same second: either order
        self.press()
        self.press(OTHER)
        self.jobs.step()
        self.done()
        self.done(OTHER)

    def test_uncommitted_changes_then_try_again(self):
        self.offer()
        source = os.path.join(self.proj("B"), "src", "app.py")
        mp.write(source, "changed\n")
        self.press()
        self.jobs.step()
        self.assertIn("uncommitted changes", self.problems())
        self.assertEqual((self.resumable(), self.state()[2]), ([], ""))
        self.git("checkout", "--", "src/app.py")
        self.assertTrue(self.press()[0])
        self.jobs.step()
        self.done()

    def test_the_project_folder_is_not_here(self):
        self.offer()
        for lap in "AB":   # both are on this disk: the path the sender had must not be found either
            os.rename(self.proj(lap), self.proj(lap) + ".gone")
        self.press()
        self.jobs.step()
        why = self.problems()
        self.assertIn("clone ", why)
        self.assertIn(os.path.join(self.root, "B", "src", "proj"), why)
        self.assertIn("remote", why)

    def test_an_older_claude_code(self):
        self.offer()
        self.version["B"] = "2.0.0"
        self.press()
        self.jobs.step()
        self.assertIn("run claude update", self.problems())

    def test_several_profiles_fit(self):
        profiles = [{"dir": self.home("B"), "label": "one"}, {"dir": os.path.join(self.root, "B", ".two"),
                                                              "label": "two"}]
        mp.bf.write_machine(self.home("B"), IDS["B"], profiles=profiles)
        self.offer()
        self.press()
        self.jobs.step()
        self.assertIn("choose one", self.problems())
        self.assertEqual(self.view()["choices"], ["one", "two"])
        self.new_jobs()
        self.assertEqual(self.view()["choices"], ["one", "two"])
        self.press(profile="nobody")   # the route refuses it; the move in does not take it either
        self.jobs.step()
        self.assertIn("no profile here fits", self.problems())
        self.press(profile="two")
        self.jobs.step()
        self.assertIn(".two", self.done()["resume"])
        self.assertTrue(pack.copies(SID, [{"dir": profiles[1]["dir"], "label": "two"}]))

    def test_what_the_owner_is_told(self):
        self.on("A")
        mp.write(os.path.join(self.proj(), "HANDOFF.md"), "from A\n")
        mp.write(os.path.join(self.proj(), ".env"), "x\n")
        mp.write(os.path.join(self.proj("B"), "HANDOFF.md"), "from B\n")
        self.offer()
        self.press()
        self.jobs.step()
        told = "\n".join(self.done()["problems"])
        self.assertIn("Changed on both computers", told)
        self.assertIn(".env (ignored by git)", told)
        self.assertNotIn("Moved in:", told)
        self.assertNotIn("Resume it", told)


class OldNote(Base):
    """The note of a finished move in stays until Close; a later offer of the same session takes its place."""

    def arrived(self):
        self.offer()
        self.press()
        self.jobs.step()
        return self.done()

    def test_the_note_of_the_current_arrival_stays(self):
        self.arrived()
        same = {"offer": self.jobs._jobs[SID]["offer"], "ids": [SID]}   # the folder or a hub still lists it
        self.jobs.drop_outdated([same, {"offer": "f" * 32, "ids": [OTHER]}])
        self.assertEqual(self.state_of(), "note")

    def test_a_new_offer_only_a_hub_has_told_of(self):
        self.arrived()
        heard = news.incoming([], [], [{"offer": "f" * 32, "ids": [SID], "name": "n", "from": "laptop A",
                                        "to": IDS["B"], "at": t.stamp()}])
        self.assertEqual([x["hub"] for x in heard], [True])
        self.jobs.drop_outdated(heard)
        self.assertIsNone(self.view())
        self.new_jobs()
        self.assertIsNone(self.view(), "gone after a restart too")

    def test_a_job_that_is_not_done_is_not_touched(self):
        self.offer()
        self.press()
        self.jobs.drop_outdated([{"offer": "f" * 32, "ids": [SID]}])
        self.assertEqual(self.state_of(), "wait")


class Kills(Base):
    def killed(self, patch_on, name):
        """The server ends at this call, with nothing cleaned up: a kill runs no handler."""
        def kill(*args, **kw):
            raise Killed
        self.offer()
        self.press()
        with unittest.mock.patch.object(patch_on, name, kill), unittest.mock.patch.object(pack, "_undo", kill), \
                self.assertRaises(Killed):
            self.jobs.step()
        self.new_jobs()
        self.assertEqual(self.state_of(), "lost")
        self.assertFalse(self.jobs.stop(SID)[0])

    def refused_then_in(self):
        self.jobs.step()
        self.assertIn("stopped during the move in", self.problems())
        self.assertFalse(self.view()["take_back"])
        self.assertEqual(len(self.read()), 1)   # still in the box, also over this computer's own claim
        self.assertTrue(self.press()[0])
        self.jobs.step()
        self.done()
        self.assertEqual((self.resumable(), self.state()[:2], self.packs()), (["B"], ("held", IDS["B"]), []))

    def test_before_the_claim(self):
        self.killed(move.FolderStateStore, "claim")
        self.assertEqual((self.state()[2], self.resumable()), ("", []))
        self.refused_then_in()

    def test_after_the_claim(self):
        self.killed(pack, "_last_shared")
        self.assertEqual((self.state()[2], self.resumable()), (IDS["B"], []))
        self.refused_then_in()

    def test_after_the_transcript_landed(self):
        self.killed(move.FolderStateStore, "arrived")
        self.assertEqual((self.state()[0], self.state()[2], self.resumable()), ("offered", IDS["B"], ["B"]))
        self.jobs.step()   # nothing is pressed: the records say that only the last step is missing
        self.assertIn("is finished now", self.done()["problems"][0])
        self.assertEqual((self.resumable(), self.state()[:2], self.packs()), (["B"], ("held", IDS["B"]), []))

    def test_after_arrived_before_the_pack_was_deleted(self):
        self.killed(pack, "_remove_pack")
        self.assertEqual((self.state()[0], len(self.packs())), ("held", 1))
        self.jobs.step()
        j = self.done()
        self.assertIn("stopped as it finished", j["problems"][0])
        self.assertEqual((self.resumable(), self.packs()), (["B"], []))


class File(Base):
    def test_a_file_written_by_part_2_and_damaged_entries(self):
        self.on("B")
        path = t.shared_path(moving.FILE)
        part2 = {"id": SID, "kind": "back", "to": "", "to_label": "", "ids": [SID], "after": [], "pressed": self.now,
                 "state": "wait", "checked": False, "take_back": False, "problems": []}
        good = dict(part2, id=OTHER, ids=[OTHER], kind="in", **moving.MORE)
        bad = [dict(good, id=THIRD), dict(good, to=IDS["A"]), dict(good, name="a\nb"), dict(good, resume=5),
               dict(good, choices="x"), dict(good, choices=["a\nb"]), dict(good, again=1), dict(good, offer=None)]
        mp.write(path, json.dumps({"jobs": bad + [part2, good]}))
        self.assertEqual([(j["id"], j["kind"]) for j in self.new_jobs().view()], [(SID, "back"), (OTHER, "in")])

    def test_a_long_list_of_things_to_tell_still_loads(self):
        self.offer()
        self.press()
        with unittest.mock.patch.object(pack, "pull", return_value=["head", *["x"] * 500, "resume"]):
            self.jobs.step()
        self.new_jobs()
        self.assertEqual(len(self.view()["problems"]), moving.MAX_LINES)


class Routes(Base):
    def setUp(self):
        super().setUp()
        self.stop = self.server = None
        for lap in "AB":
            self.on(lap)
            events = json.dumps(start(SID, 0, cwd=self.proj())) + "\n" + json.dumps(end(SID, 5)) + "\n"
            mp.write(os.path.join(self.home(lap), "session-events.jsonl"), events)
        self.addCleanup(self.shut)

    def serve(self, lap):
        """The page server of this laptop, after the other one's is gone with its threads."""
        self.shut()
        self.on(lap)
        port = free_port()
        self.stop = threading.Event()
        patches = [unittest.mock.patch.object(web, name, new) for name, new in (
            ("PORT", port), ("_pusher", {"thread": None, "stop": self.stop}), ("HUB_ON", False),
            ("MOVES", history.History()), ("MOVING", moving.Jobs()))]
        for p in patches:
            p.start()
        self.patches = patches
        self.server = web.Server(("127.0.0.1", port), web.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{port}"
        self.assertTrue(web.start_moves())

    def shut(self):
        if not self.server:
            return
        self.stop.set()
        web.MOVING.wake.set()
        self.server.shutdown()
        self.server.server_close()
        for name in ("moves", "moving", "news"):
            if web._pusher.get(name):
                web._pusher[name].join(20)
        for p in reversed(self.patches):
            p.stop()
        self.server = None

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

    def moves(self):
        return self.call("/api/status?wsl=0")[1]["moves"]

    def until(self, what):
        for _ in range(300):
            got = what()
            if got:
                return got
            time.sleep(0.1)
        self.fail(f"not reached: {self.moves()}")

    def rows(self, group):
        return [i for i in self.call("/api/sessions?wsl=0")[1]["groups"][group] if i["id"] == SID]

    def move_out(self, to):
        self.until(lambda: self.moves()["computers"])
        self.assertEqual(self.call("/api/session-move-out", {"id": SID, "to": IDS[to]})[0], 200)
        self.until(lambda: not self.moves()["jobs"])

    def move_in(self):
        self.until(lambda: self.moves()["incoming"])
        code, answer = self.call("/api/session-move-in", {"id": SID})
        self.assertEqual((code, answer["message"]), (200, "Moving in"))
        [job] = self.until(lambda: [j for j in self.moves()["jobs"] if j["state"] == "note"])
        self.assertIn(f'claude --resume "{SID}"', job["resume"])
        self.until(lambda: not self.moves()["incoming"])   # a read that began before the arrival may still land

    def test_from_the_press_to_the_resume_command_and_back(self):
        self.serve("B")   # its card first, so that A can choose it
        self.until(lambda: move.read_cards(self.shared, IDS["A"]))
        self.serve("A")
        self.say("one")
        self.move_out("B")
        self.assertEqual(len(self.rows("moved")), 1)
        look = "/api/session-move-look"
        self.assertEqual(self.call(look, {"id": SID}, token="wrong")[0], 403)
        for body in ({"id": OTHER}, {"id": "../x"}, {"id": SID, "path": "C:/x"}, {}):
            self.assertEqual(self.call(look, body)[0], 400, body)
        code, got = self.call(look, {"id": SID})
        self.assertEqual((code, sorted(got), got["lines"][0], got["sent"]),
                         (200, ["at", "lines", "ok", "sent"], "Nobody has accepted it yet", ""))
        self.serve("B")
        self.until(lambda: self.moves()["incoming"])
        [x] = self.moves()["incoming"]
        self.assertEqual(sorted(x), ["at", "from", "here", "hub", "id", "ids", "name"])
        self.assertEqual(self.call(look, {"id": SID})[1]["lines"], ["The offer has arrived", "The files are complete"])
        self.move_in()
        self.assertEqual(self.call("/api/session-move-stop", {"id": SID})[0], 200)   # Close
        self.say("two")
        self.move_out("A")
        self.serve("A")
        self.assertEqual(len(self.rows("moved")), 1)
        self.move_in()
        self.assertEqual(self.rows("moved"), [])   # the row left Moved out by itself
        [item] = [i for g in ("parked", "notparked", "running") for i in self.rows(g)]
        self.assertEqual(item["move_count"], 2)

    def test_moved_out_again_the_old_note_makes_way_for_the_new_offer(self):
        self.offer()
        self.serve("B")
        self.move_in()
        self.assertEqual([j["state"] for j in self.moves()["jobs"]], ["note"], "not read yet")
        self.shut()
        self.on("B")
        pack.move_out(SID, to=IDS["A"])
        self.on("A")
        pack.pull(SID)
        self.say("two")
        pack.move_out(SID, to=IDS["B"])
        self.serve("B")
        self.until(lambda: self.moves()["incoming"])
        self.assertEqual(self.moves()["jobs"], [])

    def test_what_is_refused(self):
        self.offer(to="C", sid=OTHER, text="two")
        self.offer()
        self.serve("B")
        self.until(lambda: self.moves()["incoming"])
        self.assertEqual(self.call("/api/session-move-in", {"id": SID}, token="no")[0], 403)
        for body in ({"id": OTHER}, {"id": "../x"}, {"id": SID, "folder": "C:/"}, {"id": SID, "profile": "nobody"},
                     {"id": SID, "profile": 5}, {"id": SID, "force": True}, []):
            self.assertEqual(self.call("/api/session-move-in", body)[0], 400, body)
        with unittest.mock.patch.object(web.Handler, "_client_ip", lambda h: "192.0.2.7"):
            self.assertEqual(self.call("/api/session-move-in", {"id": SID})[0], 403)
        self.assertEqual(web.MOVING.view(), [])

    def test_restart_and_stop_wait_and_nothing_is_sent(self):
        self.offer()
        self.serve("B")
        self.until(lambda: self.moves()["incoming"])
        unpacking, done = threading.Event(), threading.Event()

        def slow(*args, **kw):
            unpacking.set()
            done.wait(20)
            return ["head", "resume"]
        with unittest.mock.patch.object(pack, "pull", slow):
            self.call("/api/session-move-in", {"id": SID})
            self.assertTrue(unpacking.wait(30))
            for path in ("/api/restart", "/api/stop"):
                code, answer = self.call(path, {})
                self.assertEqual((code, answer["error"]), (409, web.MOVE_BUSY["error"]), path)
            self.assertEqual(self.call("/api/session-move-stop", {"id": SID})[0], 409)
            for doc in (web.snapshot(), web._push_snap({})):
                sent = json.dumps(doc, default=str)
                for word in ("laptop A", '"incoming"', "session-move"):
                    self.assertNotIn(word, sent)
            done.set()


if __name__ == "__main__":
    unittest.main()
