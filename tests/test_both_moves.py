"""Move to another profile and move to another computer, set up side by side in one made-up home: two profiles, a made-up
synced folder and a second computer ("laptop") with a folder of its own. Every state is made with the real functions,
and the server's workers are stepped by hand."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import contextlib
import datetime as dt
import glob
import json
import os
import threading
import types
import unittest
import unittest.mock
import zipfile

import test_switch as s
from test_switch import NEW, NEWER, OTHER, SID, pack, switch, t, web
import tracker_history as history
import tracker_mcp as mcp
import tracker_move as move
import tracker_moving as moving

A, B = "a" * 32, "b" * 32


class Both(s.Served):
    # the page as MovedRows reads it, without running its tests again
    snap, listed, usable, ended = s.MovedRows.snap, s.MovedRows.listed, s.MovedRows.usable, s.MovedRows.ended

    def setUp(self):
        super().setUp()
        self.shared = os.path.join(self.root, "shared")
        os.makedirs(self.shared)
        self.machine(session_move={"folder": self.shared})
        self.b = os.path.join(self.root, "b", ".claude")
        s.write(os.path.join(self.b, t.MACHINE_FILE), json.dumps(
            {"id": B, "label": "laptop", "session_move": {"folder": self.shared, "personal": ["per"],
                                                          "projects": self.root},
             "profiles": [{"dir": self.b, "label": "per"}, {"dir": os.path.join(self.root, "b", "work"),
                                                           "label": "work"}]}))
        os.makedirs(os.path.join(self.root, "b", "work"))
        move.write_card(self.shared, B, "laptop")
        web.MOVES.computers = move.read_cards(self.shared, A)
        self.jobs_here = moving.Jobs(web.MOVES, clock=lambda: self.now)
        idle = types.SimpleNamespace(is_alive=lambda: True, join=lambda *a: None)
        web._pusher.update({name: idle for name in ("moves", "moving", "news", "switching")})
        for name, new in (("MOVING", self.jobs_here), ("SWITCHING", self.switches)):
            p = unittest.mock.patch.object(web, name, new)
            p.start()
            self.addCleanup(p.stop)
        self.original = s.read(self.talk(self.per, SID))
        self.aged(self.per)

    def aged(self, folder):
        """Everything noted in that profile so far happened 10 minutes ago. A test does within one second what takes
        minutes, and what arrives is taken for the newer only with a later time."""
        events = os.path.join(folder, "session-events.jsonl")
        before = t.stamp(t.now_local() - dt.timedelta(minutes=10))
        s.write(events, s.lines(*(dict(json.loads(x), at=before) for x in s.read(events).splitlines())))

    # ---- the second computer
    @contextlib.contextmanager
    def on_laptop(self):
        home = os.path.dirname(self.b)
        with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.b, "HOME": home, "USERPROFILE": home}):
            t._found.clear()
            yield
        t._found.clear()

    def synced(self):
        history.read_moves(self.shared, web.MOVES)

    def accept(self, sid):
        with self.on_laptop():
            pack.pull(sid)
        self.synced()

    def come_back(self, sid):
        """The laptop moves it out to this computer again, and Move in is pressed on the page here."""
        with self.on_laptop():
            for f in glob.glob(os.path.join(self.root, "b", "*", "projects", "*", sid + ".jsonl")):
                os.utime(f, (os.path.getmtime(f) - 600,) * 2)
            pack.move_out(sid, to=A, to_label="pc")
        self.synced()
        self.assertEqual(self.call("/api/session-move-in", {"id": sid}), (200, {"ok": True, "message": "Moving in"}))
        self.jobs_here.step()
        [job] = [j for j in self.jobs_here.view() if j["id"] == sid]
        self.assertEqual(job["state"], "note", job)
        self.synced()

    # ---- what the page does
    def move_out(self, sid=SID, profile="per"):
        return self.call("/api/session-move-out", {"id": sid, "profile": profile, "to": B})

    def moved_out(self, sid=SID, profile="per"):
        code, answer = self.move_out(sid, profile)
        self.assertEqual(code, 200, answer)
        self.jobs_here.step()
        self.assertEqual(self.jobs_here.view(), [])

    def move_to(self, sid=SID, profile="per", to="work"):
        return self.call("/api/profile-move", {"id": sid, "profile": profile, "to": to, "checked": True})

    def profile_move(self, sid, src, dst, source, target, new):
        """sid goes to the other profile and is accepted there as new."""
        code, answer = self.move_to(sid, source, target)
        self.assertEqual(code, 200, answer)
        self.step()
        self.assertEqual(self.record()["state"], "ready", self.view())
        self.fork(dst, sid, new)
        self.step()
        self.assertEqual((self.record()["state"], self.record()["new_id"]), ("done", new))
        self.ended(dst, new)
        self.quiet(dst, new)

    def terminal(self, sid):
        """What move-out in a terminal answers before it does anything: "" when it would go on."""
        try:
            pack.check(sid)
        except pack.Refused as e:
            return str(e)
        return ""

    def offered(self):
        return [r["record"]["profile"] for r in pack.stores(pack.settings())[0].list()]

    def row_kinds(self):
        """{(profile, ID): (group, "computer" or "profile" or "", where it went)}."""
        out = {}
        for key, (group, i) in self.listed().items():
            gone = i.get("moved")
            out[key] = (group, ("profile" if "profile" in gone else "computer") if gone else "",
                        gone["to"] if gone else "")
        return out

    def kept(self, sid, text):
        """Every line of the conversation is still in one place: a transcript of any of the folders, or a pack."""
        want = [x for x in text.splitlines() if '"type": "user"' in x]
        self.assertTrue(want)
        found = [s.read(f) for f in glob.glob(os.path.join(self.root, "**", "*.jsonl"), recursive=True)
                 + glob.glob(os.path.join(self.per, "**", "*.jsonl"), recursive=True)
                 + glob.glob(os.path.join(self.b, "**", "*.jsonl"), recursive=True)
                 if os.path.basename(f) == sid + ".jsonl"]
        for z in glob.glob(os.path.join(self.shared, "**", "*.zip"), recursive=True):
            with zipfile.ZipFile(z) as opened:
                found += [opened.read(n).decode() for n in opened.namelist() if n.endswith(sid + ".jsonl")]
        self.assertTrue(any(all(x in have.splitlines() for x in want) for have in found), "the conversation is gone")

    def not_sent(self, *ids):
        """None of these leaves this computer for a hub."""
        t._found.clear()
        text = json.dumps(web.push_doc({})[0]["rows"])
        for i in ids:
            self.assertNotIn(i, text)


class Together(Both):
    def test_a_waiting_for_a_profile_it_is_not_moved_out(self):
        self.ready()
        words = "it waits to be accepted in work: take it back first"
        self.assertEqual(self.move_out(), (409, {"ok": False, "message": words}))
        self.assertEqual(self.terminal(SID), words)
        self.assertEqual(self.row_kinds()[("per", SID)], ("moved", "profile", "work"))
        self.assertEqual((self.jobs_here.view(), self.offered()), ([], []))
        self.kept(SID, self.original)
        self.hide(SID)
        self.not_sent(SID)

    def test_a_still_before_the_copy(self):
        self.open(self.per, SID)
        self.assertEqual(self.move_to()[0], 200)
        self.assertEqual(self.move_out(), (409, {"ok": False, "message":
                                                 "it is being moved to another profile: finish or stop that first"}))
        self.assertIn("it is being moved to the profile work", self.terminal(SID))
        self.assertEqual((self.jobs_here.view(), self.offered()), ([], []))

    def test_b_waiting_for_a_computer_until_taken_back(self):
        self.moved_out()
        self.assertEqual(self.row_kinds()[("per", SID)], ("moved", "computer", "laptop"))
        self.assertEqual(self.move_to(), (409, {"ok": False,
                                                "message": "it is offered to another computer: take it back first"}))
        self.assertEqual(t.read_switches()[0], [])
        self.kept(SID, self.original)
        self.assertEqual(self.call("/api/session-move-back", {"id": SID, "profile": "per"})[0], 200)
        self.jobs_here.step()
        self.synced()
        t._found.clear()   # the hook notes where a transcript is; the lines of this test do not
        self.assertEqual(self.row_kinds()[("per", SID)][1], "")
        self.kept(SID, self.original)
        self.assertEqual(self.terminal(SID), "")
        code, answer = self.move_out()
        self.assertEqual(code, 200, answer)
        self.assertTrue(self.jobs_here.stop(SID)[0])
        self.assertEqual(self.move_to()[0], 200)
        self.assertTrue(self.switches.stop(SID, "per")[0])
        self.hide(SID)
        self.not_sent(SID)
        self.assertEqual(self.move_to(), (409, {"ok": False, "message": "you hid this session: show it first"}))

    def test_c_moved_to_a_computer(self):
        self.moved_out()
        self.accept(SID)
        self.assertEqual(self.row_kinds()[("per", SID)], ("moved", "computer", "laptop"))
        with self.on_laptop():
            self.assertTrue(glob.glob(os.path.join(self.b, "work", "projects", "*", SID + ".jsonl"))
                            + glob.glob(os.path.join(self.b, "projects", "*", SID + ".jsonl")), "not on the laptop")
        code, answer = self.move_to()
        self.assertEqual(code, 409, answer)
        self.assertEqual(t.read_switches()[0], [])
        self.assertEqual(self.row_kinds()[("per", SID)], ("moved", "computer", "laptop"))
        self.assertNotEqual(self.terminal(SID), "")
        self.kept(SID, self.original)
        self.hide(SID)
        self.not_sent(SID)

    def test_d_moved_in_and_then_to_the_other_profile(self):
        self.moved_out()
        self.accept(SID)
        self.come_back(SID)
        self.assertIn("arrived", self.listed()[("per", SID)][1])
        arrived = s.read(self.talk(self.per, SID))
        self.profile_move(SID, self.per, self.work, "per", "work", NEW)
        rows = self.row_kinds()
        self.assertEqual(rows[("per", SID)], ("moved", "profile", "work"))
        self.assertEqual(rows[("work", NEW)][1], "")
        self.assertEqual(self.usable(), [("work", NEW)])
        for key in (("per", SID), ("work", NEW)):
            self.assertNotIn("arrived", self.listed()[key][1], key)
        self.assertEqual(self.move_out(NEW, "work")[0], 200)
        self.assertTrue(self.jobs_here.stop(NEW)[0])
        self.kept(SID, arrived)
        self.hide(SID)
        self.not_sent(SID, NEW)
        self.assertIn("you hid", self.terminal(NEW))

    def test_e_to_work_then_to_a_computer_and_back(self):
        self.profile_move(SID, self.per, self.work, "per", "work", NEW)
        there = s.read(self.talk(self.work, NEW))
        self.moved_out(NEW, "work")
        self.assertEqual(self.offered(), ["work"])
        self.assertEqual(self.row_kinds()[("work", NEW)], ("moved", "computer", "laptop"))
        self.accept(NEW)
        self.come_back(NEW)
        self.assertEqual(self.usable(), [("work", NEW)])
        self.assertEqual(self.row_kinds()[("per", SID)], ("moved", "profile", "work"))
        self.kept(NEW, there)
        self.kept(SID, self.original)
        self.hide(SID)
        self.not_sent(SID, NEW)
        self.assertIn("you hid", self.terminal(NEW))

    def test_f_to_work_and_back_to_personal_then_to_a_computer(self):
        self.profile_move(SID, self.per, self.work, "per", "work", NEW)
        self.profile_move(NEW, self.work, self.per, "work", "per", NEWER)
        there = s.read(self.talk(self.per, NEWER))
        self.aged(self.per)
        self.moved_out(NEWER, "per")
        self.assertEqual(self.offered(), ["work"])
        self.assertEqual(self.row_kinds()[("per", NEWER)], ("moved", "computer", "laptop"))
        self.accept(NEWER)
        self.come_back(NEWER)
        # it is work now, so it comes back into the work profile, not into the one it left from
        self.assertEqual(self.usable(), [("work", NEWER)], self.row_kinds())
        self.assertEqual([os.path.exists(self.talk(d, NEWER)) for d in (self.per, self.work)], [False, True])
        self.assertEqual(len([k for k in self.listed() if k[1] == NEWER]), 1, self.row_kinds())
        self.kept(NEWER, there)
        self.hide(SID)
        self.not_sent(SID, NEW, NEWER)

    def test_h_the_copy_being_made_holds_restart_and_not_the_other_job(self):
        self.session(self.per, OTHER, name="Second")
        self.open(self.per, SID)
        self.open(self.per, OTHER, pid=8)
        self.assertEqual(self.move_to()[0], 200)
        self.assertEqual(self.move_out(OTHER)[0], 200)
        self.step()
        self.jobs_here.step()
        self.assertEqual((self.record()["state"], [j["state"] for j in self.jobs_here.view()]), ("wait", ["open"]))
        self.close()
        self.close(8)
        self.quiet(self.per, OTHER)
        self.assertEqual(self.during(switch, "_copy_session", self.step, self.jobs_here.step), (409, web.SWITCH_BUSY))
        # only one move works on the disk at a time: the other one waited its turn, and gets it now
        self.assertEqual(self.record()["state"], "ready")
        self.assertNotEqual(self.jobs_here.view()[0]["state"], "refused")
        self.now += moving.RETRY + 1
        self.jobs_here.step()
        self.assertEqual(self.jobs_here.view(), [])
        self.assertEqual(self.row_kinds()[("per", SID)], ("moved", "profile", "work"))
        self.assertEqual(self.row_kinds()[("per", OTHER)], ("moved", "computer", "laptop"))

    def test_h_the_pack_being_made_holds_restart_and_not_the_other_job(self):
        self.session(self.per, OTHER, name="Second")
        self.open(self.per, SID)
        self.assertEqual(self.move_to()[0], 200)
        self.assertEqual(self.move_out(OTHER)[0], 200)
        self.step()
        self.close()
        self.assertEqual(self.during(pack, "_build", self.jobs_here.step, self.step), (409, web.MOVE_BUSY))
        self.assertEqual((self.jobs_here.view(), self.record()["state"]), ([], "wait"))
        self.now += switch.RETRY + 1
        self.step()
        self.assertEqual(self.record()["state"], "ready", self.view())
        self.assertEqual(self.row_kinds()[("per", OTHER)], ("moved", "computer", "laptop"))

    def during(self, module, name, worker, other):
        """The answer to Restart server while `worker` is inside module.name. `other` is run meanwhile: it must come
        back, and not wait for the one at work."""
        inside, go, real = threading.Event(), threading.Event(), getattr(module, name)

        def held(*a, **kw):
            inside.set()
            go.wait(30)
            return real(*a, **kw)

        with unittest.mock.patch.object(module, name, held):
            at_work = threading.Thread(target=worker, daemon=True)
            at_work.start()
            self.assertTrue(inside.wait(20), f"{name} was not reached")
            second = threading.Thread(target=other, daemon=True)
            second.start()
            second.join(20)
            self.assertFalse(second.is_alive(), "the other move waits for this one")
            answer = self.call("/api/restart", {})
            self.assertFalse(self.jobs_here.closed)   # a refused Restart holds nothing back
            go.set()
            at_work.join(60)
        return answer


class Said(Both):
    """What a refusal and Claude's answers say; what is refused does not change."""
    STOPPING = "the server is stopping: try again after it is back"

    def hold(self, update):
        """The jobs held as Stop holds them; with update also marked as Update now does, in its order (press_update)."""
        up = types.SimpleNamespace(updating="", view=lambda: None)
        p = unittest.mock.patch.object(web, "UPDATES", up)
        p.start()
        self.addCleanup(p.stop)
        self.assertIsNone(web.hold_jobs())
        self.addCleanup(web.release_jobs)
        if update:
            up.updating = "v9.9.9"

    def presses(self):
        """One session waits to be moved in, another is here: {name: the press of its button}."""
        self.session(self.per, OTHER, name="Second")
        self.moved_out()
        self.accept(SID)
        with self.on_laptop():
            for f in glob.glob(os.path.join(self.root, "b", "*", "projects", "*", SID + ".jsonl")):
                os.utime(f, (os.path.getmtime(f) - 600,) * 2)
            pack.move_out(SID, to=A, to_label="pc")
        self.synced()
        return {"move out": lambda: self.move_out(OTHER),
                "take back": lambda: self.call("/api/session-move-back", {"id": OTHER, "profile": "per"}),
                "move in": lambda: self.call("/api/session-move-in", {"id": SID}),
                "move to": lambda: self.move_to(OTHER)}

    def refused(self, update, words):
        presses = self.presses()
        self.hold(update)
        for name, press in presses.items():
            with self.subTest(name):
                self.assertEqual(press(), (409, {"ok": False, "message": words}))
        self.assertEqual((self.jobs_here.view(), t.read_switches()[0]), ([], []))

    def test_while_updating_the_moves_say_so(self):
        self.refused(True, web.UPDATE_BUSY["error"])

    def test_with_a_real_stop_the_moves_say_that(self):
        self.refused(False, self.STOPPING)

    def test_while_updating_another_reason_is_still_said(self):
        self.hide(SID)
        self.hold(True)
        self.assertEqual(self.move_to(), (409, {"ok": False, "message": "you hid this session: show it first"}))

    def test_back_up_now(self):
        self.assertTrue(web.BACKUP_LOCK.acquire(blocking=False))
        self.addCleanup(web.BACKUP_LOCK.release)
        self.assertEqual(self.call("/api/backup", {}),
                         (400, {"ok": False, "message": "a backup is already running"}))
        up = types.SimpleNamespace(updating="v9.9.9", view=lambda: None)
        with unittest.mock.patch.object(web, "UPDATES", up):
            self.assertEqual(self.call("/api/backup", {}),
                             (400, {"ok": False, "message": web.UPDATE_BUSY["error"]}))

    def answered(self, sid):
        """(waiting_for, resume_command) of Claude's answer about this row of the profile per."""
        def call(tool, **args):
            r = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {"name": tool, "arguments": args}}, ())["result"]
            return json.loads(r["content"][0]["text"])
        one = call("get_session", id=sid, profile="per")
        [listed] = [x for x in call("list_sessions", profile="per")["sessions"] if x["id"] == sid]
        self.assertEqual(listed.get("waiting_for"), one.get("waiting_for"))
        self.assertNotIn("waiting_for_computer", {**listed, **one})
        return one.get("waiting_for"), one["resume_command"]

    def test_claude_is_told_of_a_wait_for_a_profile(self):
        self.ready()
        self.assertEqual(self.answered(SID), ("work", "moved out: waiting to be accepted in work"))

    def test_claude_is_told_of_a_wait_for_a_computer(self):
        self.moved_out()
        self.assertEqual(self.answered(SID), ("laptop", "moved out: waiting to be accepted in laptop"))

    def test_claude_is_told_of_a_row_without_a_conversation_as_before(self):
        self.events(self.per, self.event(OTHER, "start", source="startup", entrypoint="cli"),
                    self.event(OTHER, "end", reason="prompt_input_exit"))
        self.assertEqual(self.answered(OTHER), (None, t.NO_CONVERSATION))


if __name__ == "__main__":
    unittest.main()
