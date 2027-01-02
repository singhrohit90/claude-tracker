"""Move to another profile (tracker_switch, POST /api/profile-move*): real files in two temp profile folders, with the
session Claude Code would make from the copy written as it was seen on disk. Session move is not set up unless a test
sets it up; claude is never started, and "open" is a status file whose pid the test calls alive."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import contextlib
import datetime as dt
import glob
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import tracker as t  # noqa: E402
import tracker_history as history  # noqa: E402
import tracker_moving as moving  # noqa: E402
import tracker_pack as pack  # noqa: E402
import tracker_switch as switch  # noqa: E402
import tracker_web as web  # noqa: E402
from test_web import free_port  # noqa: E402


def uid(n):
    return str(uuid.UUID(int=n))


SID, NEW, NEWER, OTHER, EARLIER = (uid(n) for n in (1, 2, 3, 4, 5))
NAME = "Old name"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write(path, text, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode, encoding="utf-8", newline="\n") as f:
        f.write(text)
    return path


def lines(*items):
    return "".join(json.dumps(x) + "\n" for x in items)


class Killed(BaseException):
    """The server process ending in the middle of something."""


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.per = os.path.join(self.root, "per", ".claude")
        self.work = os.path.join(self.root, "work")
        self.proj = os.path.join(self.root, "proj")
        for d in (self.per, self.work, self.proj):
            os.makedirs(d)
        self.key = t.project_key(self.proj)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.per})
        env.start()
        self.addCleanup(env.stop)
        for name in ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_SESSION_ID"):
            os.environ.pop(name, None)
        self.machine()
        self.alive = set()
        for target, name, new in ((pack, "ALIVE", lambda pid, started: pid in self.alive),
                                  (pack, "WINDOWS", True), (pack, "claude_version", lambda: "2.1.358")):
            p = unittest.mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)
        self.now = time.time()
        self.switches = self.new_switches()
        self.session(self.per, SID)

    def machine(self, personal=("per",), profiles=True, **more):
        info = {"id": "a" * 32, "label": "pc", **more}
        if profiles:
            info["profiles"] = [{"dir": self.per, "label": "per"}, {"dir": self.work, "label": "work"}]
        if personal is not None:
            info["session_move"] = {"personal": list(personal), **info.get("session_move", {})}
        write(os.path.join(self.per, t.MACHINE_FILE), json.dumps(info))

    def new_switches(self):
        switches = switch.Switches(web.copy_comments, clock=lambda: self.now)
        switches.load()
        return switches

    # ---- files
    def talk(self, folder, sid):
        return os.path.join(folder, "projects", self.key, sid + ".jsonl")

    def events(self, folder, *items):
        write(os.path.join(folder, "session-events.jsonl"), lines(*items), "a")

    def event(self, sid, kind, pid=7, **more):
        return {"at": t.stamp(), "event": kind, "session_id": sid, "pid": pid, "cwd": self.proj, **more}

    def session(self, folder, sid, name=NAME, age=600):
        write(self.talk(folder, sid), lines(
            {"type": "custom-title", "customTitle": name, "sessionId": sid},
            {"type": "user", "cwd": self.proj, "timestamp": "2026-01-01T10:00:00Z", "message": {"content": "hello"}}))
        write(os.path.join(os.path.splitext(self.talk(folder, sid))[0], "subagents", "a.jsonl"), "{}\n")
        self.events(folder, self.event(sid, "start", source="startup", entrypoint="cli", name=name),
                    self.event(sid, "end", reason="prompt_input_exit"))
        self.quiet(folder, sid, age)

    def quiet(self, folder, sid, age=600):
        os.utime(self.talk(folder, sid), (time.time() - age,) * 2)

    def open(self, folder, sid, pid=7):
        self.alive.add(pid)
        write(os.path.join(folder, "sessions", f"{pid}.json"),
              json.dumps({"pid": pid, "sessionId": sid, "cwd": self.proj, "startedAt": int(time.time() * 1000)}))

    def close(self, pid=7):
        self.alive.discard(pid)

    def typed(self, folder, sid, text="more"):
        write(self.talk(folder, sid), lines({"type": "user", "timestamp": t.stamp(), "cwd": self.proj,
                                             "message": {"content": text}}), "a")

    def fork(self, folder, sid, new, name=NAME, marked=True, events=True, pid=50):
        """What Claude Code does after "Copy to <account>": a new session from the copy. marked=False: its lines keep
        the forkedFrom of an earlier fork, as they may on a second move."""
        old = [json.loads(x) for x in read(self.talk(folder, sid)).splitlines()]
        branch = name + " (Branch)"
        copied = [dict(x, forkedFrom={"sessionId": sid, "messageUuid": uid(99)}) if marked else x
                  for x in old if x["type"] == "user"]
        title = {"type": "custom-title", "customTitle": branch, "sessionId": new}
        agent = {"type": "agent-name", "agentName": branch, "sessionId": new}
        write(self.talk(folder, new), lines(title, agent, *copied, title, agent))
        write(os.path.join(os.path.splitext(self.talk(folder, new))[0], "custom-title.json"),
              json.dumps({"customTitle": branch, "by": "auto", "at": t.stamp()}))
        write(self.talk(folder, sid), lines({"type": "cost-state", "sessionId": sid}), "a")
        if events:
            self.events(folder, self.event(sid, "start", pid, source="resume", entrypoint="cli"),
                        self.event(sid, "end", pid, reason="resume"),
                        self.event(new, "start", pid, source="fork", entrypoint="cli", name=branch))

    # ---- what the page does
    def rows(self):
        return {(r["profile"], r["id"]): r for r in t.collect(show_all=True, wsl=False)[0]}

    def row(self, profile="per", sid=SID):
        return self.rows()[(profile, sid)]

    def press(self, sid=SID, profile="per", to="work", **kw):
        kw.setdefault("checked", True)
        return self.switches.press(self.row(profile, sid), to, **kw)

    def record(self, n=-1):
        return t.read_switches()[0][n]

    def view(self, switches=None):
        got = (switches or self.switches).view()
        return got[-1] if got else None

    def step(self, seconds=0):
        self.now += seconds
        self.switches.step()

    def ready(self, **kw):
        ok, message = self.press(**kw)
        self.assertTrue(ok, message)
        self.step()
        self.assertEqual(self.record()["state"], "ready", self.view())

    def moved(self, new=NEW, **kw):
        self.ready(**kw)
        self.fork(self.work, SID, new)
        self.step()
        self.assertEqual((self.record()["state"], self.record()["new_id"]), ("done", new))

    def hide(self, sid, mark="hide"):
        t.append_json(t.shared_path(t.MARKS_FILE), t.mark_line(mark, "session:" + sid, True))

    def marked(self, sid, mark="hide"):
        return "session:" + sid in t.mark_state(t.read_marks(wsl=False))[mark]

    def put_away(self, folder):
        return glob.glob(os.path.join(folder, pack.KEEP, "switch-*", "*.jsonl"))

    def temps(self):
        return glob.glob(os.path.join(self.work, "projects", "*", ".switch-*"))


class Steps(Base):
    def test_waits_until_closed_and_quiet_then_copies_and_gives_the_command(self):
        self.open(self.per, SID)
        before = read(self.talk(self.per, SID))
        self.assertEqual(self.press(), (True, "Moving to work"))
        self.step()
        self.assertEqual(self.view()["state"], "open")
        self.close()
        self.quiet(self.per, SID, 10)
        self.step()
        self.assertEqual(self.view()["state"], "quiet")
        self.assertFalse(os.path.exists(self.talk(self.work, SID)))
        self.quiet(self.per, SID)
        self.step()
        view = self.view()
        self.assertEqual((view["state"], view["profile"], view["to"], view["name"]), ("ready", "per", "work", NAME))
        self.assertIn(self.work, view["resume"])
        self.assertIn("claude --resume", view["resume"])
        self.assertEqual(read(self.talk(self.work, SID)), before)
        self.assertEqual(read(self.talk(self.per, SID)), before)   # the original is not touched
        self.assertTrue(os.path.isfile(os.path.join(self.work, "projects", self.key, SID, "subagents", "a.jsonl")))
        self.assertEqual(self.temps(), [])
        self.assertNotIn(("work", SID), self.rows())   # the copy is not a row

    def test_found_the_new_session_carries_and_puts_the_copy_away(self):
        self.hide(SID, "pin")
        web.comment({"kind": "session", "id": SID, "text": "PROJ-1", "wsl": False})
        self.moved()
        rec = self.record()
        self.assertEqual(sorted(rec["carried"]), sorted(switch.CARRY))
        self.assertEqual((rec["copy"], rec["before"]), ("away", []))
        self.assertTrue(self.marked(NEW, "pin"))
        self.assertFalse(self.marked(NEW))
        notes = web.read_comments()
        self.assertEqual([x["text"] for x in notes[NEW]], ["PROJ-1"])
        self.assertNotEqual(notes[NEW][0]["id"], notes[SID][0]["id"])
        self.assertFalse(os.path.exists(self.talk(self.work, SID)))
        self.assertEqual([os.path.basename(p) for p in self.put_away(self.work)], [SID + ".jsonl"])
        self.assertIsNone(self.view())
        rows = self.rows()
        self.assertEqual(sorted(k for k in rows), [("per", SID), ("work", NEW)])   # the copy's hook lines too
        self.assertEqual(rows[("work", NEW)]["name"], NAME)

    def test_repeating_a_carry_doubles_nothing(self):
        self.hide(SID, "pin")
        web.comment({"kind": "session", "id": SID, "text": "PROJ-1", "wsl": False})
        self.moved()
        rec = self.switches._records[-1]
        rec["carried"] = []
        marks = read(t.shared_path(t.MARKS_FILE))
        title = read(self.talk(self.work, NEW))
        self.step()
        self.assertEqual(len(web.read_comments()[NEW]), 1)
        self.assertEqual(read(t.shared_path(t.MARKS_FILE)), marks)
        self.assertEqual(read(self.talk(self.work, NEW)), title)

    def test_the_old_name_while_it_runs_and_the_title_once_it_is_closed(self):
        self.ready()
        self.open(self.work, NEW, 50)
        self.fork(self.work, SID, NEW)
        self.step()
        self.assertEqual(self.record()["carried"], ["hide", "pin", "comments"])
        self.assertIn(" (Branch)", t.transcript_facts(self.talk(self.work, NEW))[0])
        live = {NEW: {"id": NEW, "pid": 50, "cwd": self.proj, "name": NAME + " (Branch)", "derived": False,
                      "entrypoint": "cli", "started": t.now_local(), "host": "", "dir": self.work, "status": "busy",
                      "waiting_for": "", "since": None}}
        with unittest.mock.patch.object(t, "live_sessions", return_value=live):
            row = self.row("work", NEW)
            self.assertEqual((row["state"], row["name"]), ("running", NAME))
            live[NEW]["status"], live[NEW]["waiting_for"] = "waiting", "a permission"
            self.assertEqual(t.needs_you(wsl=None)[NEW]["name"], NAME)   # the notification's name too
        self.assertEqual(self.row("work", NEW)["name"], NAME)
        self.close(50)
        self.step(switch.OPEN_LOOK)
        self.assertEqual(t.transcript_facts(self.talk(self.work, NEW))[0], NAME)
        self.assertEqual(sorted(self.record()["carried"]), sorted(switch.CARRY))
        self.assertEqual(self.row("work", NEW)["name"], NAME)

    def test_named_by_its_first_message_as_claude_code_does(self):
        """Seen for real: the new session is called "<first message> (Branch)", whatever name the old one had."""
        for end in (" (Branch)", " (Branch 2)"):
            with self.subTest(end):
                self.setUp()
                self.ready()
                self.open(self.work, NEW, 50)
                self.fork(self.work, SID, NEW, name="Remember this word. Just say OK.")
                title = "Remember this word. Just say OK." + end
                write(self.talk(self.work, NEW),
                      lines({"type": "custom-title", "customTitle": title, "sessionId": NEW}), "a")
                self.step()
                self.assertEqual(self.row("work", NEW)["name"], NAME)
                self.close(50)
                self.step(switch.OPEN_LOOK)
                self.assertEqual(t.transcript_facts(self.talk(self.work, NEW))[0], NAME)
                self.assertEqual(self.row("work", NEW)["name"], NAME)

    def test_a_name_given_later_stays(self):
        self.ready()
        self.open(self.work, NEW, 50)
        self.fork(self.work, SID, NEW)
        self.step()
        write(self.talk(self.work, NEW), lines({"type": "custom-title", "customTitle": "mine", "sessionId": NEW}), "a")
        self.close(50)
        self.step(switch.OPEN_LOOK)
        self.assertEqual(t.transcript_facts(self.talk(self.work, NEW))[0], "mine")
        self.assertEqual(self.row("work", NEW)["name"], "mine")

    def test_found_by_the_transcript_alone_and_by_the_events_alone(self):
        for how in ({"events": False}, {"marked": False}):
            with self.subTest(**how):
                self.setUp()
                self.ready()
                self.fork(self.work, SID, NEW, **how)
                self.step()
                self.assertEqual(self.record()["new_id"], NEW)

    def test_an_id_that_was_there_before_the_copy_is_never_taken(self):
        self.session(self.work, OTHER)
        write(self.talk(self.work, OTHER), lines({"forkedFrom": {"sessionId": SID}}), "a")
        self.ready()
        self.events(self.work, self.event(SID, "end", 60, reason="resume"),
                    self.event(OTHER, "start", 60, source="fork"))
        self.step()
        self.assertEqual(self.record()["state"], "ready")

    def test_one_account_for_both_it_goes_on_under_the_same_id(self):
        self.ready()
        self.events(self.work, self.event(SID, "start", 50, source="resume", entrypoint="cli"))
        self.open(self.work, SID, 50)
        self.typed(self.work, SID)
        self.step()
        self.assertEqual(self.record()["state"], "ready")   # not while it is open: a fork may still come
        self.close(50)
        self.step(switch.READY_SOON)
        self.assertEqual((self.record()["state"], self.record()["new_id"]), ("done", SID))
        self.assertEqual(self.put_away(self.work), [])
        self.assertEqual(sorted(self.rows()), [("per", SID), ("work", SID)])

    def test_typed_in_the_copy_and_forked_the_copy_stays(self):
        self.ready()
        self.typed(self.work, SID)
        self.fork(self.work, SID, NEW)
        self.step()
        self.assertTrue(os.path.exists(self.talk(self.work, SID)))
        self.assertIn("left in work", self.view()["problems"][0])
        self.assertEqual(self.view()["state"], "note")
        self.assertEqual(self.switches.stop(SID, "per"), (True, "Closed"))
        self.assertIsNone(self.view())

    def test_the_original_changes_during_the_copy_and_it_waits_again(self):
        real = switch._copy_session

        def copy(rec, transcript, made):
            real(rec, transcript, made)
            self.typed(self.per, SID)
        self.press()
        with unittest.mock.patch.object(switch, "_copy_session", copy):
            self.step()
        self.assertEqual((self.record()["state"], os.path.exists(self.talk(self.work, SID))), ("wait", False))
        self.assertFalse(os.path.exists(os.path.splitext(self.talk(self.work, SID))[0]))
        self.quiet(self.per, SID)
        self.step()
        self.assertEqual(self.record()["state"], "ready")

    def test_undo_removes_only_what_the_copy_made(self):
        def someone_else(rec, transcript, made):   # a transcript of this ID appears there just before the copy's
            write(self.talk(self.work, SID), "theirs\n")
            raise FileExistsError("there already")
        self.press()
        with unittest.mock.patch.object(switch, "_copy_session", someone_else):
            self.step()
        self.assertEqual(self.record()["state"], "refused")
        self.assertEqual(read(self.talk(self.work, SID)), "theirs\n")

    def test_a_copy_that_waits_is_not_read_every_second(self):
        looks = []
        real = switch._new_id

        def look(rec, seen):
            looks.append(1)
            return real(rec, seen)
        self.ready()
        with unittest.mock.patch.object(switch, "_new_id", look):
            def after(seconds):
                del looks[:]
                self.step(seconds)
                return len(looks)
            self.assertEqual([after(0), after(1), after(1)], [1, 0, 1])
            self.assertEqual([after(switch.FRESH + 60), after(2), after(12), after(1)], [1, 0, 0, 1])
        self.assertEqual(self.switches.stop(SID, "per"), (True, "Taken back"))   # at once, whatever the pace

    def test_a_new_session_that_is_still_open_is_looked_at_every_few_seconds(self):
        self.ready()
        self.open(self.work, NEW, 50)
        self.fork(self.work, SID, NEW)
        self.step()
        self.close(50)
        self.step(1)
        self.assertNotIn("name", self.record()["carried"])
        self.step(switch.OPEN_LOOK)
        self.assertEqual(sorted(self.record()["carried"]), sorted(switch.CARRY))

    def test_not_after_clear_since_the_press(self):
        self.open(self.per, SID)
        self.press()
        self.events(self.per, self.event(SID, "end", reason="clear"),
                    self.event(OTHER, "start", source="clear", entrypoint="cli"))
        self.close()
        self.quiet(self.per, SID)
        self.step()
        self.assertEqual(self.record()["state"], "refused")
        self.assertIn("/clear", self.view()["problems"][0])
        self.assertFalse(os.path.exists(self.talk(self.work, SID)))

    def test_pressed_again_only_the_new_job_is_shown(self):
        real = switch._copy_session

        def copy(rec, transcript, made):
            real(rec, transcript, made)
            self.hide(SID)
        self.press()
        with unittest.mock.patch.object(switch, "_copy_session", copy):
            self.step()
        self.assertEqual(self.view()["state"], "refused")
        t.append_json(t.shared_path(t.MARKS_FILE), t.mark_line("hide", "session:" + SID, False, t.read_marks(wsl=False)))
        ok, message = self.press()
        self.assertTrue(ok, message)
        self.assertEqual([(x["id"], x["state"]) for x in self.switches.view()], [(SID, "checking")])

    def test_pressed_again_after_clear_the_old_refusal_goes(self):
        self.open(self.per, SID)
        self.press()
        self.events(self.per, self.event(SID, "end", reason="clear"),
                    self.event(OTHER, "start", source="clear", entrypoint="cli"))
        write(self.talk(self.per, OTHER), read(self.talk(self.per, SID)))
        self.close()
        self.quiet(self.per, SID)
        self.quiet(self.per, OTHER)
        self.step()
        self.assertEqual(self.view()["state"], "refused")
        ok, message = self.press(sid=OTHER)
        self.assertTrue(ok, message)
        self.assertEqual([x["id"] for x in self.switches.view()], [OTHER])

    def test_one_hour(self):
        self.open(self.per, SID)
        self.press()
        self.step(switch.WAIT_LIMIT + 1)
        self.assertEqual(self.view()["problems"], ["it was not closed within an hour"])
        self.assertEqual(self.switches.stop(SID, "per"), (True, "Closed"))
        self.assertEqual(t.read_switches()[0], [])

    def test_hold_for_restart(self):
        self.assertTrue(self.switches.hold())
        self.assertEqual(self.press(), (False, "the server is stopping: try again after it is back"))
        self.switches.release()
        self.press()
        held = []
        real = switch._copy_session

        def copy(rec, transcript, made):
            held.append(self.switches.hold())
            real(rec, transcript, made)
        with unittest.mock.patch.object(switch, "_copy_session", copy):
            self.step()
        self.assertEqual(held, [False])


class Refusals(Base):
    def refused(self, why, **kw):
        ok, message = self.press(**kw)
        self.assertFalse(ok)
        self.assertIn(why, message)
        self.assertEqual(t.read_switches()[0], [])

    def test_the_target(self):
        row = self.row()
        self.assertEqual(self.switches.press(row, "none", checked=True)[0], False)
        self.refused("in the profile per already", to="per")
        shutil.rmtree(self.work)
        self.assertEqual(self.switches.press(row, "work", checked=True),
                         (False, "the folder of the profile work is not there"))

    def test_already_there(self):
        self.session(self.work, SID)
        self.refused("already has this session")

    def test_only_the_session_folder_is_there(self):
        os.makedirs(os.path.splitext(self.talk(self.work, SID))[0])
        self.refused("already has this session")

    def test_not_a_session_that_can_be_moved(self):
        row = self.row()
        for change, why in (({"host": "wsl"}, "Windows session"), ({"entrypoint": "sdk-cli"}, "Windows session"),
                            ({"no_conversation": True}, "no saved conversation")):
            ok, message = self.switches.press(dict(row, **change), "work", checked=True)
            self.assertEqual((ok, why in message), (False, True), message)

    def test_hidden(self):
        self.hide(SID)
        self.refused("show it first")

    def test_hidden_under_an_earlier_id(self):
        self.events(self.per, self.event(EARLIER, "start", 9, source="startup"),
                    self.event(EARLIER, "end", 9, reason="clear"),
                    self.event(SID, "start", 9, source="clear"), self.event(SID, "end", 9, reason="prompt_input_exit"))
        self.hide(EARLIER)
        self.refused("show it first")

    def test_the_marks_cannot_be_read(self):
        row = self.row()
        write(t.shared_path(t.MARKS_FILE), "half\n")
        ok, message = self.switches.press(row, "work", checked=True)
        self.assertEqual((ok, "whether you hid" in message), (False, True), message)

    def test_hidden_while_it_waits(self):
        self.open(self.per, SID)
        self.press()
        self.hide(SID)
        self.close()
        self.step()
        self.assertEqual(self.view()["problems"], ["you hid this session: show it first"])
        self.assertFalse(os.path.exists(os.path.join(self.work, "projects")))

    def test_hidden_while_it_is_copied(self):
        real = switch._copy_session

        def copy(rec, transcript, made):
            real(rec, transcript, made)
            self.hide(SID)
        self.press()
        with unittest.mock.patch.object(switch, "_copy_session", copy):
            self.step()
        self.assertEqual((self.record()["state"], self.record()["copy"]), ("refused", "away"))
        self.assertFalse(os.path.exists(self.talk(self.work, SID)))

    def test_hidden_while_ready_the_new_one_is_hidden_too(self):
        self.ready()
        self.hide(SID)
        self.fork(self.work, SID, NEW)
        self.assertEqual(t.may_leave({"x": [self.row("work", NEW)]}, wsl=False)[0]["x"], [])
        self.step()
        self.assertTrue(self.marked(NEW))
        self.assertEqual(self.record()["carried"][0], "hide")

    def test_twice_and_one_move_at_a_time(self):
        self.open(self.per, SID)
        self.press()
        self.assertEqual(self.press(), (True, "Already started"))
        self.assertEqual(len(t.read_switches()[0]), 1)

    def test_one_profile(self):
        row = self.row()
        self.machine(profiles=False)
        self.assertIn("two or more profiles", self.switches.press(row, "work", checked=True)[1])

    def test_a_damaged_file_is_left_alone(self):
        row = self.row()
        write(t.shared_path(t.SWITCH_FILE), "half")
        switches = self.new_switches()
        ok, message = switches.press(row, "work", checked=True)
        self.assertEqual((ok, "damaged" in message), (False, True), message)
        switches.step()
        self.assertEqual(read(t.shared_path(t.SWITCH_FILE)), "half")

    def test_the_tick(self):
        row = self.row()
        for personal, to_personal, not_known in ((["per"], False, False), (["work"], True, False), ([], False, True),
                                                 (None, False, True), (["gone"], False, True)):
            with self.subTest(personal=personal):
                self.machine(personal=personal)
                self.assertEqual(switch.needs_check("work"), to_personal or not_known)
        self.machine(personal=("work",))
        ok, message = self.switches.press(row, "work")
        self.assertEqual((ok, message), (False, switch.CHECK_PRIVACY + ": tick the box"))


class TakeBack(Base):
    def test_while_it_waits(self):
        self.open(self.per, SID)
        self.press()
        self.assertEqual(self.switches.stop(SID, "per"), (True, "Stopped"))
        self.assertEqual(t.read_switches()[0], [])

    def test_once_the_copy_is_there(self):
        self.ready()
        self.events(self.work, self.event(SID, "start", 50, source="resume", entrypoint="cli"),
                    self.event(SID, "end", 50, reason="prompt_input_exit"))
        self.open(self.work, SID, 50)
        self.assertEqual(self.switches.stop(SID, "per")[0], False)   # open there
        self.close(50)
        self.assertEqual(self.switches.stop(SID, "per"), (True, "Taken back"))
        self.assertFalse(os.path.exists(self.talk(self.work, SID)))
        self.assertEqual(len(self.put_away(self.work)), 1)
        self.assertEqual(sorted(self.rows()), [("per", SID)])   # the hook lines left behind are no row
        self.assertIsNone(self.view())
        self.quiet(self.per, SID)
        self.ready()   # and it can be moved again

    def test_not_after_a_message_was_typed_there(self):
        self.ready()
        self.open(self.work, SID, 50)
        self.typed(self.work, SID)
        ok, message = self.switches.stop(SID, "per")
        self.assertEqual((ok, "was typed" in message), (False, True), message)
        self.assertTrue(os.path.exists(self.talk(self.work, SID)))

    def test_not_once_the_new_session_is_there(self):
        self.ready()
        self.fork(self.work, SID, NEW)
        ok, message = self.switches.stop(SID, "per")
        self.assertEqual((ok, "goes on" in message), (False, True), message)
        self.assertEqual((self.record()["state"], self.record()["new_id"]), ("done", NEW))

    def test_not_when_the_events_show_a_new_session_with_no_transcript_yet(self):
        self.ready()
        self.events(self.work, self.event(SID, "start", 50, source="resume", entrypoint="cli"),
                    self.event(SID, "end", 50, reason="resume"),
                    self.event(NEW, "start", 50, source="fork", entrypoint="cli"))
        ok, message = self.switches.stop(SID, "per")
        self.assertEqual((ok, "goes on" in message), (False, True), message)
        self.assertTrue(os.path.exists(self.talk(self.work, SID)))

    def never_written(self):
        """A new session was made from the copy and closed again before it wrote anything."""
        self.ready()
        self.events(self.work, self.event(SID, "start", 50, source="resume", entrypoint="cli"),
                    self.event(SID, "end", 50, reason="resume"),
                    self.event(NEW, "start", 50, source="fork", entrypoint="cli"),
                    self.event(NEW, "end", 50, reason="prompt_input_exit"))

    def test_once_such_a_session_is_closed_and_a_while_old(self):
        self.never_written()
        self.now += switch.FORK_GRACE + 1
        self.assertEqual(self.switches.stop(SID, "per"), (True, "Taken back"))
        self.assertEqual(self.record()["forks"], [NEW])
        write(self.talk(self.work, NEW), lines({"type": "user", "cwd": self.proj, "message": {"content": "x"}}))
        row = self.row("work", NEW)
        self.assertEqual(len(t.may_leave({"x": [row]}, wsl=False)[0]["x"]), 1)
        self.hide(SID)   # should it turn up after all, it is still what came from this one
        self.assertEqual(t.may_leave({"x": [row]}, wsl=False)[0]["x"], [])

    def test_not_while_such_a_session_runs(self):
        self.never_written()
        self.open(self.work, NEW, 50)
        self.now += switch.FORK_GRACE + 1
        ok, message = self.switches.stop(SID, "per")
        self.assertEqual((ok, "goes on" in message), (False, True), message)

    def test_not_while_a_session_new_since_the_copy_runs_there(self):
        self.ready()
        self.open(self.work, NEW, 50)
        ok, message = self.switches.stop(SID, "per")
        self.assertEqual((ok, "type /exit" in message), (False, True), message)
        self.close(50)
        self.assertEqual(self.switches.stop(SID, "per"), (True, "Taken back"))

    def test_not_while_a_session_whose_folder_is_not_known_runs_there(self):
        self.ready()
        self.open(self.work, NEW, 50)
        write(os.path.join(self.work, "sessions", "50.json"),
              json.dumps({"pid": 50, "sessionId": NEW, "startedAt": int(time.time() * 1000)}))
        ok, message = self.switches.stop(SID, "per")
        self.assertEqual((ok, "type /exit" in message), (False, True), message)

    def test_nothing_to_stop(self):
        self.assertEqual(self.switches.stop(OTHER, "per"), (False, "nothing is waiting for this session"))


class Crashes(Base):
    def killed(self, name, new):
        self.press()
        with unittest.mock.patch.object(switch, name, new), self.assertRaises(Killed):
            self.step()
        self.assertEqual(self.record()["state"], "work")
        self.switches = self.new_switches()
        self.assertEqual(self.view()["state"], "lost")

    def kill(self, *args, **kw):
        raise Killed

    def test_before_anything_was_copied(self):
        self.killed("_copy_session", self.kill)
        self.step()
        self.assertEqual(self.view()["problems"], ["the page server stopped during the copy"])

    def test_half_copied(self):
        real = shutil.copyfile

        def copyfile(a, b, **kw):
            real(a, b, **kw)
            if a == self.talk(self.per, SID):   # off Windows the session folder's files come through here too
                self.kill()

        def half(*args):
            with unittest.mock.patch.object(switch.shutil, "copyfile", copyfile):
                copy(*args)
        copy = switch._copy_session
        self.killed("_copy_session", half)
        self.assertEqual(len(self.temps()), 1)
        self.step()
        self.assertEqual((self.record()["state"], self.record()["copy"]), ("refused", "away"))
        self.assertEqual(os.listdir(os.path.join(self.work, "projects", self.key)), [])

    def test_the_whole_copy_is_there(self):
        real = switch._copy_session

        def then_die(*args):
            real(*args)
            self.kill()
        self.killed("_copy_session", then_die)
        self.step()
        self.assertEqual((self.record()["state"], self.view()["state"]), ("ready", "ready"))

    def test_found_but_not_carried(self):
        self.hide(SID, "pin")
        self.ready()
        self.fork(self.work, SID, NEW)
        with unittest.mock.patch.object(switch.Switches, "_carry", self.kill), self.assertRaises(Killed):
            self.step()
        self.switches = self.new_switches()
        self.step()
        self.assertTrue(self.marked(NEW, "pin"))
        self.assertEqual(len(self.put_away(self.work)), 1)

    def test_carried_but_not_put_away(self):
        self.ready()
        self.fork(self.work, SID, NEW)
        with unittest.mock.patch.object(switch, "_put_away_copy", self.kill), self.assertRaises(Killed):
            self.step()
        self.assertNotIn("away", self.record()["carried"])
        self.switches = self.new_switches()
        self.step()
        self.assertEqual(len(self.put_away(self.work)), 1)
        self.assertEqual(sorted(self.record()["carried"]), sorted(switch.CARRY))

    def test_windows_refuses_to_move_the_open_copy_and_it_is_tried_again(self):
        self.ready()
        self.fork(self.work, SID, NEW)
        with unittest.mock.patch.object(pack, "_put_away", side_effect=PermissionError("in use")):
            self.step()
        self.assertEqual((self.record()["state"], "away" in self.record()["carried"]), ("done", False))
        self.assertNotIn(("work", SID), self.rows())
        self.step(switch.RETRY + 1)
        self.assertEqual(len(self.put_away(self.work)), 1)


class Again(Base):
    def test_there_and_back_gives_a_third_id_by_either_clue(self):
        for how in ({}, {"marked": False}):
            with self.subTest(**how):
                self.setUp()
                self.moved()
                self.quiet(self.work, NEW)
                ok, message = self.press(sid=NEW, profile="work", to="per")
                self.assertTrue(ok, message)
                self.step()
                self.fork(self.per, NEW, NEWER, **how)
                self.step()
                self.assertEqual((self.record()["state"], self.record()["new_id"]), ("done", NEWER))
                rows = self.rows()
                self.assertEqual(sorted(rows), [("per", SID), ("per", NEWER), ("work", NEW)])
                self.assertEqual([r["name"] for r in rows.values()], [NAME] * 3)
                self.assertEqual(t.switched_from(NEWER, t.read_switches()[0]), {SID, NEW, NEWER})
                self.assertEqual(t.switched_from(SID, t.read_switches()[0]), {SID})

    def test_moved_again_before_the_title_was_written_back(self):
        self.ready()
        self.open(self.work, NEW, 50)
        self.fork(self.work, SID, NEW)
        self.step()
        rec = self.switches._records[-1]
        self.switches._set(rec, carried=rec["carried"] + ["name"])   # as if it could not be written
        self.close(50)
        self.step()
        self.quiet(self.work, NEW)
        self.press(sid=NEW, profile="work", to="per")
        self.step()
        self.fork(self.per, NEW, NEWER, name=NAME + " (Branch)")
        self.step()
        self.assertEqual(self.row("per", NEWER)["name"], NAME)

    def test_park_goes_on_with_the_same_handoff(self):
        write(os.path.join(self.proj, "HANDOFF.md"), f"Owner: {SID} ({NAME})\n")
        self.moved()
        with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.per, "CLAUDE_CODE_SESSION_ID": NEW}):
            got = t.session_status(self.proj)
        self.assertEqual(got["handoffs"][0]["owner"], "self")
        write(os.path.join(self.proj, "HANDOFF.md"), f"Owner: {NEW} ({NAME})\n")
        with unittest.mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": SID}):
            got = t.session_status(self.proj)
        self.assertEqual(got["handoffs"][0]["owner"], "other")


class WslMarks(Base):
    """WSL is set up and its marks were not read in this run: "not hidden" is not known."""

    def setUp(self):
        super().setUp()
        for kept in (t._wsl_marks, t._wsl_bad, t._wsl_seen):
            kept.clear()
            self.addCleanup(kept.clear)
        root = os.path.join(self.root, "linux")
        self.wsl = os.path.join(root, "home", "u", ".claude")
        write(os.path.join(self.per, "tracker-wsl.json"), json.dumps({"distro": "d", "user": "u", "root": root}))
        self.addCleanup(self.join)

    def join(self):
        if self.switches.reader:
            self.switches.reader.join(10)

    def leaves(self):
        return len(t.may_leave({"x": [self.row("work", NEW)]}, wsl=False)[0]["x"])

    def test_the_hide_is_settled_only_once_they_are_read(self):
        write(os.path.join(self.wsl, t.MARKS_FILE), lines(t.mark_line("hide", "session:" + SID, True)))
        release, began, real, reads = threading.Event(), threading.Event(), switch._read_marks, []

        def hang():
            reads.append(1)
            began.set()
            release.wait(30)
            real()
        self.addCleanup(release.set)
        with unittest.mock.patch.object(switch, "_read_marks", hang):
            self.ready()   # the press is not refused for it
            self.fork(self.work, SID, NEW)
            self.step()
            self.assertTrue(began.wait(10))
            self.step(switch.WSL_RETRY + 1)   # one read at a time
            self.assertEqual((self.record()["state"], "hide" in self.record()["carried"], len(reads)),
                             ("done", False, 1))
            self.assertEqual(self.leaves(), 0)
            release.set()
            self.join()
        self.step(switch.RETRY)
        self.assertIn("hide", self.record()["carried"])
        self.assertTrue(self.marked(NEW))
        self.assertEqual(self.leaves(), 0)

    def test_an_older_one_is_not_noted_once_the_copy_is_away(self):
        self.session(self.work, OTHER)   # there before the copy, and it says it was made from this session
        write(self.talk(self.work, OTHER), lines({"type": "user", "forkedFrom": {"sessionId": SID}}), "a")
        self.ready()
        self.fork(self.work, SID, NEW)
        self.step()
        self.join()
        self.assertEqual((self.record()["copy"], "hide" in self.record()["carried"]), ("away", False))
        self.step(switch.RETRY)
        self.assertEqual(self.record()["forks"], [])

    def restart(self):
        """A new server: WSL's marks are not read yet."""
        self.join()
        for kept in (t._wsl_marks, t._wsl_bad, t._wsl_seen):
            kept.clear()
        self.switches = self.new_switches()

    def both_leave(self):
        return [len(t.may_leave({"x": [self.row("work", i)]}, wsl=False)[0]["x"]) for i in (NEW, NEWER)]

    def test_a_hide_only_in_wsl_reaches_every_session_made_from_the_copy(self):
        write(os.path.join(self.wsl, t.MARKS_FILE), lines(t.mark_line("hide", "session:" + SID, True)))
        self.ready()
        self.fork(self.work, SID, NEW)
        self.fork(self.work, SID, NEWER, pid=60)
        self.restart()
        with unittest.mock.patch.object(switch, "_read_marks", lambda: None):
            self.step()
            self.join()
        self.assertEqual(self.both_leave(), [0, 0])
        self.step(switch.WSL_RETRY)
        self.join()
        self.step(switch.RETRY)
        self.assertIn("hide", self.record()["carried"])
        self.restart()
        self.assertEqual(self.both_leave(), [0, 0])

    def test_one_noted_late_is_kept_back_until_a_hide_only_in_wsl_reaches_it(self):
        write(os.path.join(self.wsl, t.MARKS_FILE), lines(t.mark_line("hide", "session:" + SID, True)))
        self.ready()
        self.join()
        self.fork(self.work, SID, NEW)
        self.open(self.work, NEW)
        self.step()
        self.assertEqual(("hide" in self.record()["carried"], self.marked(NEW)), (True, True))
        self.restart()
        self.fork(self.work, SID, NEWER, pid=60)
        with unittest.mock.patch.object(switch, "_read_marks", lambda: None):
            self.step(switch.OPEN_LOOK)
            self.join()
        self.assertEqual((self.both_leave(), "hide" in self.record()["carried"]), ([0, 0], False))
        self.step(switch.WSL_RETRY)
        self.join()
        self.step(switch.RETRY)
        self.assertEqual(("hide" in self.record()["carried"], self.marked(NEWER)), (True, True))
        self.restart()
        self.assertEqual(self.both_leave(), [0, 0])

    def test_the_same_id_goes_on_and_the_other_ones_hide_waits_for_wsl(self):
        write(os.path.join(self.wsl, t.MARKS_FILE), lines(t.mark_line("hide", "session:" + SID, True)))
        self.ready()
        self.fork(self.work, SID, NEW)
        os.remove(self.talk(self.work, NEW))
        self.typed(self.work, SID)
        self.restart()
        with unittest.mock.patch.object(switch, "_read_marks", lambda: None):
            self.step()
            self.join()
        self.assertEqual((self.record()["forks"], "hide" in self.record()["carried"]), ([NEW], False))
        self.step(switch.WSL_RETRY)
        self.join()
        self.step(switch.RETRY)
        self.assertEqual((self.marked(NEW), "hide" in self.record()["carried"]), (True, True))

    def test_a_hide_that_waits_for_wsl_blocks_nothing_and_move_out_says_why(self):
        shared = os.path.join(self.root, "shared")
        os.makedirs(shared)
        self.machine(session_move={"folder": shared})
        self.ready()
        self.fork(self.work, SID, NEW)
        self.step()
        self.join()
        self.assertNotIn("hide", self.record()["carried"])
        self.quiet(self.work, NEW)
        with self.assertRaisesRegex(pack.Refused, "WSL's hides cannot be read"):
            pack.check(NEW)
        ok, message = self.press(sid=NEW, profile="work", to="per")
        self.assertTrue(ok, message)

    def test_an_empty_id_comes_from_no_move(self):
        self.ready()
        self.assertEqual(t.switch_origins({"id": "", "source_dir": self.per}, t.read_switches()[0]), [])

    def test_a_read_that_fails_is_tried_again_after_a_minute(self):
        self.ready()
        self.fork(self.work, SID, NEW)
        self.step()
        self.join()
        first = self.switches.reader
        self.step(switch.RETRY)
        self.assertIs(self.switches.reader, first)
        self.assertEqual((self.leaves(), "hide" in self.record()["carried"]), (0, False))
        os.makedirs(self.wsl)
        self.step(switch.WSL_RETRY)
        self.join()
        self.assertIsNot(self.switches.reader, first)
        self.step(switch.RETRY)
        self.assertEqual((self.leaves(), "hide" in self.record()["carried"]), (1, True))


    def pass_over(self):
        """One pass of the worker as a new server does it: whether it started a read of WSL's marks."""
        self.join()
        self.switches.reader, self.switches._next_read = None, 0
        self.step()
        return self.switches.reader is not None

    def test_the_worker_reads_them_for_a_copy_that_waits(self):
        self.ready()
        self.assertTrue(self.pass_over())

    def test_and_for_a_refused_or_closed_move_with_the_copy_still_there(self):
        self.ready()
        for state in ("refused", "back"):
            with self.subTest(state=state):
                self.assertTrue(self.switches._set(self.switches._records[-1], state=state))
                self.assertTrue(self.pass_over())

    def test_not_for_a_move_without_a_copy(self):
        self.open(self.per, SID)
        self.assertTrue(self.press()[0])
        self.assertFalse(self.pass_over())   # it waits: nothing was copied
        self.close()
        self.step()
        self.assertTrue(self.switches.stop(SID, "per")[0])   # taken back
        self.assertFalse(self.pass_over())

    def test_once_they_are_read_an_unrelated_session_leaves(self):
        os.makedirs(self.wsl)
        self.ready()
        self.session(self.work, OTHER)

        def leaves():
            return len(t.may_leave({"x": [self.row("work", OTHER)]}, wsl=False)[0]["x"])
        t._wsl_seen.clear()   # as after a restart of the server
        self.assertEqual(leaves(), 0)
        self.assertTrue(self.pass_over())
        self.join()
        self.assertEqual(leaves(), 1)


class Memory(Base):
    def setUp(self):
        super().setUp()
        self.mine = os.path.join(self.per, "projects", self.key, "memory")
        self.theirs = os.path.join(self.work, "projects", self.key, "memory")
        for name, text in (("MEMORY.md", "- a\n- b\n"), ("new.md", "new\n"), ("same.md", "same\n"),
                           ("differs.md", "mine\n")):
            write(os.path.join(self.mine, name), text)
        for name, text in (("MEMORY.md", "- b\n- c\n"), ("same.md", "same\n"), ("differs.md", "theirs\n")):
            write(os.path.join(self.theirs, name), text)

    def test_only_when_asked(self):
        self.ready()
        self.assertFalse(os.path.exists(os.path.join(self.theirs, "new.md")))

    def test_copied_merged_or_kept(self):
        self.ready(memory=True)
        self.assertEqual(read(os.path.join(self.theirs, "new.md")), "new\n")
        self.assertEqual(read(os.path.join(self.theirs, "differs.md")), "theirs\n")
        self.assertEqual(read(os.path.join(self.theirs, "MEMORY.md")), "- b\n- c\n- a\n")
        kept = glob.glob(os.path.join(self.work, pack.KEEP, "switch-*", "MEMORY.md"))
        self.assertEqual([read(p) for p in kept], ["- b\n- c\n"])
        notes = " ".join(self.view()["problems"])
        self.assertIn("differs.md", notes)
        self.assertIn("copied: 2", notes)
        self.assertEqual(switch._copy_memory(self.record()), (0, ["differs.md"]))   # again changes nothing
        ok, message = self.switches.stop(SID, "per")
        self.assertEqual((ok, "Memory notes copied" in message), (True, True), message)
        self.assertTrue(os.path.exists(os.path.join(self.theirs, "new.md")))


class Notices(Base):
    def test_names_only_and_what_the_target_lacks(self):
        for folder, names in ((self.per, ("both", "mine")), (self.work, ("both",))):
            for n in names:
                write(os.path.join(folder, "skills", n, "SKILL.md"), "x")
                write(os.path.join(folder, "commands", "sub", n + ".md"), "x")
        secret = {"env": {"TOKEN": "hunter2"}}
        write(os.path.join(self.root, "per", ".claude.json"), json.dumps(
            {"mcpServers": {"user-server": secret}, "projects": {self.proj: {"mcpServers": {"here": secret}}}}))
        write(os.path.join(self.work, ".claude.json"), json.dumps({"mcpServers": {"user-server": {}}}))
        write(os.path.join(self.per, "settings.json"), json.dumps(
            {"env": {"K": "hunter2"}, "enabledPlugins": {"p@m": True, "off@m": False}}))
        write(os.path.join(self.per, "projects", self.key, "memory", "a.md"), "hunter2")
        self.hide(SID, "pin")
        got = switch.look(self.row(), "work", 2, 3)
        self.assertEqual(got["stays"], {"text": switch.STAYS, "artifacts": 3, "skills": ["mine"],
                                        "commands": ["sub:mine"], "mcp": ["here"], "plugins": ["p@m"]})
        self.assertEqual((got["comes"], got["memory"], got["cost"], got["check"]),
                         ({"pin": True, "comments": 2}, 1, [switch.COST], False))
        self.assertEqual(got["privacy"], "This chat will be in the account of work")
        self.assertNotIn("hunter2", json.dumps(got))
        self.assertEqual(t.read_switches()[0], [])   # reads only

    def test_a_long_chat(self):
        write(self.talk(self.per, SID), lines({"type": "user", "text": "x" * switch.LONG_BYTES}), "a")
        self.assertIn(switch.COST_LONG, switch.look(self.row(), "work", 0, 0)["cost"])
        write(self.talk(self.per, SID), '{"type":"user","isCompactSummary":true}\n', "a")
        self.assertEqual(switch.look(self.row(), "work", 0, 0)["cost"], [switch.COST])


class Fixes(Base):
    """The second review's findings."""

    def resumed_earlier(self):
        """SID was EARLIER before /clear, and EARLIER was resumed later as a row of its own."""
        write(self.talk(self.per, EARLIER), lines({"type": "user", "cwd": self.proj, "message": {"content": "x"}}))
        self.events(self.per, self.event(EARLIER, "start", 9, source="startup"),
                    self.event(EARLIER, "end", 9, reason="clear"), self.event(SID, "start", 9, source="clear"),
                    self.event(SID, "end", 9, reason="prompt_input_exit"),
                    self.event(EARLIER, "start", 11, source="resume"),
                    self.event(EARLIER, "end", 11, reason="prompt_input_exit"))
        self.assertIn(EARLIER, self.row()["prev"])
        self.assertNotIn(EARLIER, self.row()["owned"])

    def test_hidden_under_an_earlier_id_resumed_on_its_own(self):
        self.resumed_earlier()
        self.hide(EARLIER)
        ok, message = self.press()
        self.assertEqual((ok, "show it first" in message), (False, True), message)

    def test_such_a_hide_made_while_it_waits(self):
        self.resumed_earlier()
        self.open(self.per, SID)
        self.press()
        self.hide(EARLIER)
        self.close()
        self.step()
        self.assertEqual(self.record()["state"], "refused")
        self.assertFalse(os.path.exists(self.talk(self.work, SID)))

    def test_such_a_hide_made_while_ready_reaches_the_new_one(self):
        self.resumed_earlier()
        self.ready()
        self.hide(EARLIER)
        self.fork(self.work, SID, NEW)
        self.assertEqual(t.may_leave({"x": [self.row("work", NEW)]}, wsl=False)[0]["x"], [])
        self.step()
        self.assertTrue(self.marked(NEW))

    def test_one_job_that_fails_does_not_stop_the_next(self):
        self.session(self.per, OTHER)
        self.press()
        self.press(sid=OTHER)
        real = switch.Switches._wait

        def wait(switches, rec):
            if rec["id"] == SID:
                raise TypeError("unexpected")
            real(switches, rec)
        with unittest.mock.patch.object(switch.Switches, "_wait", wait):
            self.step()
        self.assertEqual([x["state"] for x in t.read_switches()[0]], ["wait", "ready"])

    def test_event_lines_that_are_not_objects(self):
        self.ready()
        write(os.path.join(self.work, "session-events.jsonl"), '5\n[1]\n"x"\nnull\n', "a")
        self.assertEqual(t.fork_events(self.record()), {})
        got, _, bad = t.collect(show_all=True, wsl=False)   # the list itself, not only this job
        self.assertEqual((sorted(r["id"] for r in got), bad), ([SID], 4))

    def test_the_name_is_read_again_before_the_copy(self):
        def titled(name):
            write(self.talk(self.per, SID), lines({"type": "custom-title", "customTitle": name, "sessionId": SID}), "a")

        def parked():   # a session with no title of its own: the name given to /park
            write(self.talk(self.per, SID), lines({"type": "user", "cwd": self.proj, "message": {"content": "x"}}))
            write(os.path.join(self.per, "session-intent.jsonl"), lines(
                {"at": t.stamp(), "session_id": SID, "intent": "park", "name": "Parked name", "cwd": self.proj}), "a")
        for how, change, want in (("renamed", lambda: titled("Renamed"), "Renamed"),
                                  ("closed", lambda: titled("Done - " + NAME), "Done - " + NAME),
                                  ("parked", parked, "Parked name")):
            with self.subTest(how):
                self.setUp()
                t._found.clear()   # by ID: it still names the last round's transcript
                self.open(self.per, SID)
                self.press()
                change()
                self.close()
                self.quiet(self.per, SID)
                self.step()
                self.assertEqual(self.row()["name"], want)
                self.assertEqual((self.record()["state"], self.record()["name"]), ("ready", want))
                self.assertEqual(self.view()["name"], want)

    def test_a_done_name_without_its_prefix(self):
        write(self.talk(self.per, SID), lines({"type": "custom-title", "customTitle": "Done - Old name"}), "a")
        self.quiet(self.per, SID)
        self.ready()
        self.open(self.work, NEW, 50)
        self.fork(self.work, SID, NEW, name="Done - Old name")
        self.step()
        records = t.read_switches()[0]
        self.assertEqual(t.switch_name(NEW, "Old name (Branch)", records), "Old name")
        self.assertEqual(t.switch_name(NEW, "Done - Old name (Branch)", records), "Done - Old name")
        self.assertEqual(t.switch_name(NEW, "mine", records), "mine")
        with unittest.mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.work, "CLAUDE_CODE_SESSION_ID": NEW}):
            with unittest.mock.patch.object(t, "find_transcript", lambda sid: self.talk(self.work, NEW)):
                self.assertEqual(t.session_status(self.proj)["self"]["name"], "Old name")

    def test_one_id_is_listed_as_soon_as_typed_while_still_open(self):
        self.ready()
        self.events(self.work, self.event(SID, "start", 50, source="resume", entrypoint="cli"))
        self.open(self.work, SID, 50)
        self.assertNotIn(("work", SID), self.rows())
        self.typed(self.work, SID)
        self.assertEqual(sorted(self.rows()), [("per", SID), ("work", SID)])
        self.step()
        self.assertEqual(self.record()["state"], "ready")

    def test_a_renamed_label_while_it_waits(self):
        self.open(self.per, SID)
        self.press()
        info = {"id": "a" * 32, "label": "pc", "profiles": [{"dir": self.per, "label": "home"},
                                                           {"dir": self.work, "label": "job"}]}
        write(os.path.join(self.per, t.MACHINE_FILE), json.dumps(info))
        view = self.view()
        self.assertEqual((view["profile"], view["to"]), ("home", "job"))
        self.assertEqual((t.read_switches()[0][-1]["from"], t.read_switches()[0][-1]["to"]), ("home", "job"))
        self.assertEqual(self.switches.active([SID]), "job")
        ok, message = self.switches.press(self.row("home"), "job", checked=True)
        self.assertEqual((ok, message), (True, "Already started"))
        self.assertEqual(self.switches.stop(SID, "home"), (True, "Stopped"))

    def test_a_transcript_that_is_in_the_target_after_done(self):
        self.ready()
        self.typed(self.work, SID)
        self.fork(self.work, SID, NEW)
        self.step()
        self.assertIn("away", self.record()["carried"])
        self.assertIn(("work", SID), self.rows())   # left there, with what was typed in it

    def test_moved_in_there_later_under_the_old_id(self):
        self.moved()
        self.assertNotIn(("work", SID), self.rows())   # the hook lines alone
        write(self.talk(self.work, SID), read(self.talk(self.per, SID)))
        self.assertIn(("work", SID), self.rows())

    def test_a_copy_still_waiting_to_be_put_away_is_no_row(self):
        self.ready()
        self.fork(self.work, SID, NEW)
        with unittest.mock.patch.object(pack, "_put_away", side_effect=PermissionError("in use")):
            self.step()
        self.assertNotIn(("work", SID), self.rows())

    def test_the_row_under_the_old_id_over_there_is_hidden_by_a_hide_under_an_earlier_id(self):
        def one_account():
            self.events(self.work, self.event(SID, "start", 50, source="resume", entrypoint="cli"))
            self.typed(self.work, SID)
            self.step()

        def left_for_its_messages():
            self.typed(self.work, SID)
            self.fork(self.work, SID, NEW)
            self.step()
        for how in (one_account, left_for_its_messages):
            with self.subTest(how.__name__):
                self.setUp()
                t._found.clear()
                self.resumed_earlier()
                self.ready()
                how()
                self.assertEqual(self.record()["state"], "done")
                self.hide(EARLIER)   # also a hide made after the move is over
                left, hidden = t.may_leave({"x": [self.row("work", SID)]}, wsl=False)[:2]
                self.assertEqual((left["x"], len(hidden["x"])), ([], 1))
                os.remove(self.talk(self.per, SID))   # the original is gone: Move out finds one copy
                with self.assertRaisesRegex(pack.Refused, "you hid"):
                    switch.pack._was_work({"personal": ["per"]}, {"dir": self.work, "label": "work"},
                                               self.talk(self.work, SID), [SID])

    def test_moved_in_later_under_the_old_id_keeps_the_one_row_rule(self):
        self.moved()
        write(self.talk(self.work, SID), read(self.talk(self.per, SID)))
        self.typed(self.work, SID)
        self.events(self.work, self.event(SID, "start", source="moved"))
        switches = t.read_switches()[0]
        self.assertEqual(t._after_switches([], switches)[1], set())
        rows = [{"id": SID, "source_dir": self.work, "host": "", "prev": [], "name": NAME}]
        self.assertEqual(t._after_switches(rows, switches)[1], set())

    def test_a_restart_asked_for_while_the_copy_is_hashed(self):
        real, held = pack._sha, []

        def sha(path):
            if not held:
                held.append(self.switches.hold())
            return real(path)
        self.press()
        with unittest.mock.patch.object(pack, "_sha", sha):
            self.step()
        self.assertEqual((held, self.record()["state"]), ([True], "wait"))
        self.assertFalse(os.path.exists(self.talk(self.work, SID)))

    def test_the_damaged_file_is_said_on_the_page_in_claudes_answers_and_by_selftest(self):
        import io
        import tracker_mcp
        self.assertNotIn("switches_problem", web.snapshot(True, wsl=False))
        self.assertNotIn("moves_problem", tracker_mcp.list_sessions({}, []))
        write(t.shared_path(t.SWITCH_FILE), "half")
        self.assertIn("damaged", web.snapshot(True, wsl=False)["switches_problem"])
        self.assertIn("damaged", tracker_mcp.list_sessions({}, [])["moves_problem"])
        self.assertNotIn("switches_problem", json.dumps(web.push_doc({})[0]))
        with self.assertRaisesRegex(tracker_mcp.Refused, "damaged"):
            tracker_mcp.get_session({"id": OTHER}, [])
        out = io.StringIO()
        with unittest.mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.per}), \
                unittest.mock.patch("sys.stdout", out):
            code = t.cmd_selftest()
        self.assertEqual(code, 1)
        self.assertRegex(out.getvalue(), "FAIL.*session-switches.json is damaged")


class MoveOut(Base):
    """Move out to another computer, of a session that was moved between profiles."""

    def setUp(self):
        super().setUp()
        self.shared = os.path.join(self.root, "shared")
        os.makedirs(self.shared)
        self.machine(session_move={"folder": self.shared})

    def move_out(self, sid):
        pack.move_out(sid, to="b" * 32, to_label="laptop")
        s = pack.settings()
        return next(r["record"]["profile"] for r in pack.stores(s)[0].list() if sid in r["record"]["ids"])

    def test_not_while_the_new_session_of_a_copy_is_not_known(self):
        """From a work profile to a personal one, and nothing has looked for the new session yet."""
        self.session(self.work, OTHER)
        self.ready(sid=OTHER, profile="work", to="per")
        self.fork(self.per, OTHER, NEW)
        self.quiet(self.per, NEW)
        with self.assertRaisesRegex(pack.Refused, "copy"):
            self.move_out(NEW)

    def test_a_hide_under_an_earlier_id_resumed_on_its_own(self):
        Fixes.resumed_earlier(self)
        self.ready()
        self.fork(self.work, SID, NEW)
        self.hide(EARLIER)
        with self.assertRaisesRegex(pack.Refused, "session you hid"):
            pack.check(NEW)

    def refusal(self, sid=SID):
        try:
            pack.check(sid)
        except pack.Refused as e:
            return str(e)
        return ""

    def test_the_terminal_refuses_in_the_pages_words(self):
        """Waiting for the other profile, accepted there, and used here again: terminal and page say the same."""
        def page():
            return web.Handler._moved_away(self.row())

        self.ready()
        self.assertEqual(self.refusal(), "it waits to be accepted in work: take it back first")
        self.assertEqual(page(), self.refusal())
        with self.assertRaisesRegex(pack.Refused, "waits to be accepted"):
            self.move_out(SID)
        self.fork(self.work, SID, NEW)
        self.step()
        self.assertEqual(self.refusal(), "it moved to work: use its row there")
        self.assertEqual(page(), self.refusal())
        with self.assertRaisesRegex(pack.Refused, "moved to work"):
            self.move_out(SID)
        self.assertTrue(os.path.exists(self.talk(self.per, SID)))
        later = t.stamp(t.now_local() + dt.timedelta(seconds=30))
        self.events(self.per, dict(self.event(SID, "start", 61, source="resume", entrypoint="cli"), at=later),
                    dict(self.event(SID, "end", 61, reason="prompt_input_exit"), at=later))
        self.assertEqual((self.refusal(), page()), ("", ""))

    def test_moved_and_without_hook_lines_it_is_still_refused(self):
        self.moved()
        os.remove(os.path.join(self.per, "session-events.jsonl"))
        self.assertEqual(self.refusal(), "it moved to work: use its row there")

    def test_once_in_a_work_profile_it_moves_as_work(self):
        self.moved()
        self.quiet(self.work, NEW)
        self.press(sid=NEW, profile="work", to="per")
        self.step()
        self.fork(self.per, NEW, NEWER)
        self.step()
        self.quiet(self.per, NEWER)
        self.assertEqual(self.move_out(NEWER), "work")

    def test_never_moved_it_stays_personal(self):
        self.assertEqual(self.move_out(SID), "personal")

    AWAY = uid(7)

    def left_there(self):
        """A move from work to per that is over, with its copy still in the personal profile."""
        self.session(self.work, self.AWAY)
        self.ready(sid=self.AWAY, profile="work", to="per")
        self.assertTrue(self.switches._set(self.switches._records[-1], state="refused"))

    def unhooked(self, sid, **more):
        write(self.talk(self.per, sid), lines({"type": "user", "cwd": self.proj, "timestamp": "2026-01-01T10:00:00Z",
                                               "message": {"content": "older"}, **more}))
        self.quiet(self.per, sid)

    def test_a_copy_left_there_counts_only_for_what_could_come_from_it(self):
        self.left_there()
        self.unhooked(OTHER)
        self.assertEqual(self.move_out(OTHER), "personal")   # no hook line: its first line is older than the copy
        self.session(self.per, NEWER)
        with self.assertRaises(pack.Refused) as got:
            pack.check(NEWER)
        self.assertIn(t.switch_copy(self.record()), str(got.exception))

    def test_a_forked_conversation_without_hook_lines_could_be_from_it(self):
        self.left_there()
        self.unhooked(OTHER, forkedFrom={"sessionId": NEW})
        with self.assertRaisesRegex(pack.Refused, "made from a copy"):
            pack.check(OTHER)

    def test_once_nothing_of_the_copy_is_there_later_sessions_are_free(self):
        self.left_there()
        self.session(self.per, NEWER)
        with self.assertRaisesRegex(pack.Refused, "made from a copy"):
            pack.check(NEWER)
        os.remove(self.talk(self.per, self.AWAY))
        shutil.rmtree(os.path.splitext(self.talk(self.per, self.AWAY))[0])
        pack.check(NEWER)
        self.assertEqual(self.record()["copy"], "away")
        self.step()
        with open(t.shared_path(t.SWITCH_FILE), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["switches"][-1]["copy"], "away")

    def test_a_second_session_from_a_copy_of_work_moves_as_work(self):
        self.session(self.work, OTHER)
        self.ready(sid=OTHER, profile="work", to="per")
        self.fork(self.per, OTHER, NEW)
        self.fork(self.per, OTHER, NEWER, pid=60)
        self.step()
        second = ({NEW, NEWER} - {self.record()["new_id"]}).pop()
        self.quiet(self.per, second)
        self.assertEqual(self.move_out(second), "work")

    def test_the_refusals_name_the_move_that_causes_the_doubt_not_one_that_is_over(self):
        self.moved()   # to work, and over
        self.quiet(self.work, NEW)
        self.assertTrue(self.press(sid=NEW, profile="work", to="per")[0])
        self.step()   # the copy waits in per
        self.session(self.per, OTHER)   # it may be made from that copy
        with self.assertRaisesRegex(pack.Refused, "moved to per"):
            pack.check(OTHER)
        self.hide(SID)
        with self.assertRaisesRegex(pack.Refused, "continuation of a session you hid: let the move to per"):
            pack.check(OTHER)

    def test_not_while_a_move_between_profiles_is_on(self):
        self.open(self.per, SID)
        self.press()
        with self.assertRaisesRegex(pack.Refused, "moved to the profile work"):
            pack.check(SID)

    def test_the_records_cannot_be_read(self):
        write(t.shared_path(t.SWITCH_FILE), "half")
        with self.assertRaisesRegex(pack.Refused, "work profile"):
            pack.check(SID)

    def test_the_continuation_of_a_hidden_session(self):
        self.ready()
        self.fork(self.work, SID, NEW)
        self.hide(SID)
        with self.assertRaisesRegex(pack.Refused, "session you hid"):
            pack.check(NEW)

    def test_one_id_in_two_profiles_stays_refused_with_a_plain_reason(self):
        self.ready()
        self.typed(self.work, SID)
        self.step()
        with self.assertRaises(pack.Refused) as got:
            pack.check(SID)
        self.assertEqual(got.exception.problems,
                         ["it is in more than one profile here (per, work), so it cannot be moved out"])


class Lineage(Base):
    """One rule for "which moves does a row come from": every way a session goes on in the other profile, as itself and
    after /clear, with a hide on each ID. None may leave, and none may be moved out."""
    CONTINUED = uid(6)
    KINDS = ("new_id", "same_id", "left_typed", "not_yet_known")

    def setUp(self):
        super().setUp()
        self.shared = os.path.join(self.root, "shared")
        os.makedirs(self.shared)
        self.machine(session_move={"folder": self.shared})

    def goes_on(self, kind, sid, src, dst, source, target):
        """The move is pressed and the session goes on in the target: the ID of its row there."""
        self.ready(sid=sid, profile=source, to=target)
        if kind == "new_id":
            self.fork(dst, sid, NEW)
            self.step()
            return NEW
        if kind == "not_yet_known":
            self.fork(dst, sid, NEW)
            return NEW
        if kind == "same_id":
            self.events(dst, self.event(sid, "start", 50, source="resume", entrypoint="cli"))
        self.typed(dst, sid)
        if kind == "left_typed":
            self.fork(dst, sid, NEW)
        self.step()
        os.remove(self.talk(src, sid))   # with the original still here, Move out refuses for the two copies alone
        return sid

    def cleared(self, folder, sid):
        """sid goes on with /clear."""
        new = self.CONTINUED
        write(self.talk(folder, new), lines({"type": "user", "cwd": self.proj, "timestamp": t.stamp(),
                                             "message": {"content": "after"}}))
        self.events(folder, self.event(sid, "start", 60, source="resume", entrypoint="cli"),
                    self.event(sid, "end", 60, reason="clear"),
                    self.event(new, "start", 60, source="clear", entrypoint="cli"),
                    self.event(new, "end", 60, reason="prompt_input_exit"))
        return new

    def leaves(self, profile, sid):
        """Whether the row leaves this computer: as collect() has it, and as the page's item."""
        row = self.row(profile, sid)
        items = [i for rows in web._push_snap({}, keep=False, wsl=False)["groups"].values() for i in rows
                 if i["id"] == sid and i.get("profile") == profile]
        return bool(t.may_leave({"x": [row]}, wsl=False)[0]["x"]), bool(items)

    def move_out(self, folder, sid):
        self.quiet(folder, sid)
        pack.move_out(sid, to="b" * 32, to_label="laptop")
        return next(r["record"]["profile"] for r in pack.stores(pack.settings())[0].list()
                    if sid in r["record"]["ids"])

    def test_hidden_it_never_leaves_and_is_not_moved_out(self):
        for kind in self.KINDS:
            for clear in (False, True):
                for hide in ("original", "earlier", "new_row"):
                    with self.subTest(kind=kind, clear=clear, hide=hide):
                        self.setUp()
                        t._found.clear()
                        if hide == "earlier":
                            Fixes.resumed_earlier(self)
                        sid = self.goes_on(kind, SID, self.per, self.work, "per", "work")
                        if clear:
                            sid = self.cleared(self.work, sid)
                        self.hide({"original": SID, "earlier": EARLIER, "new_row": sid}[hide])
                        self.assertEqual(self.leaves("work", sid), (False, False))
                        self.quiet(self.work, sid)
                        with self.assertRaisesRegex(pack.Refused, "you hid"):
                            pack.check(sid)

    def test_from_work_it_is_never_moved_out_as_personal(self):
        for kind in self.KINDS:
            for clear in (False, True):
                with self.subTest(kind=kind, clear=clear):
                    self.setUp()
                    t._found.clear()
                    self.session(self.work, OTHER)
                    sid = self.goes_on(kind, OTHER, self.work, self.per, "work", "per")
                    if clear:
                        sid = self.cleared(self.per, sid)
                    try:
                        got = self.move_out(self.per, sid)
                    except pack.Refused as e:
                        got = str(e)
                    if os.environ.get("TRACKER_TEST_SHOW"):
                        print(kind, clear, got)
                    # packed as work, or refused because the move is not over or its new session is not known
                    self.assertRegex(got, "^work$|may be a session made from a copy|it is being moved to the profile")


class SecondSession(Base):
    """A second session made from one copy (the resume command used in two windows) is tied to the original too."""

    def twice(self):
        self.fork(self.work, SID, NEW)
        self.fork(self.work, SID, NEWER, pid=60)

    def known(self):
        return {self.record()["new_id"], *self.record()["forks"]} - {""}

    def leaves(self, sid):
        return bool(t.may_leave({"x": [self.row("work", sid)]}, wsl=False)[0]["x"])

    def test_both_are_noted_when_the_move_is_done_and_a_later_hide_keeps_both_back(self):
        self.ready()
        self.twice()
        self.step()
        self.assertEqual((self.record()["state"], self.known()), ("done", {NEW, NEWER}))
        self.hide(SID)
        self.assertEqual((self.leaves(NEW), self.leaves(NEWER)), (False, False))

    def test_one_made_while_the_copy_is_still_there_is_noted_and_an_older_one_is_not(self):
        self.session(self.work, OTHER)   # there before the copy, and it says it was made from this session
        write(self.talk(self.work, OTHER), lines({"type": "user", "forkedFrom": {"sessionId": SID}}), "a")
        self.ready()
        self.fork(self.work, SID, NEW)
        self.open(self.work, NEW)
        self.step()
        self.assertEqual((self.record()["state"], self.record()["copy"], self.record()["forks"]), ("done", "there", []))
        self.fork(self.work, SID, NEWER, events=False)
        self.step(switch.OPEN_LOOK)
        self.assertEqual((self.record()["copy"], self.record()["forks"]), ("there", [NEWER]))
        self.close()
        self.step(switch.OPEN_LOOK)
        self.assertEqual((self.record()["copy"], self.record()["forks"], self.record()["before"]),
                         ("away", [NEWER], []))

    def test_one_made_just_before_the_copy_goes_away_is_noted(self):
        self.ready()
        self.fork(self.work, SID, NEW)
        self.open(self.work, NEW)
        self.step()
        self.fork(self.work, SID, NEWER, pid=60)
        self.close()
        self.step(switch.OPEN_LOOK)
        self.assertEqual((self.record()["copy"], self.record()["forks"]), ("away", [NEWER]))

    def test_the_same_id_goes_on_and_one_the_hook_lines_name_is_noted(self):
        self.ready()
        self.fork(self.work, SID, NEW)
        os.remove(self.talk(self.work, NEW))   # no conversation yet
        self.typed(self.work, SID)
        self.step()
        self.assertEqual((self.record()["new_id"], self.record()["forks"]), (SID, [NEW]))

    def test_one_made_between_the_last_pass_look_and_the_putting_away_is_noted(self):
        real = switch._put_away_copy

        def late(rec):
            self.fork(self.work, SID, NEWER, pid=60)
            real(rec)
        self.ready()
        self.fork(self.work, SID, NEW)
        with unittest.mock.patch.object(switch, "_put_away_copy", late):
            self.step()
        self.assertEqual((self.record()["copy"], self.record()["forks"]), ("away", [NEWER]))

    def carried(self):
        return sorted(self.record()["carried"])

    def test_one_noted_after_the_hide_was_carried_is_hidden_too(self):
        self.ready()
        self.hide(SID)
        self.fork(self.work, SID, NEW)
        self.open(self.work, NEW)
        self.step()
        self.assertIn("hide", self.carried())
        self.fork(self.work, SID, NEWER, pid=60)
        self.step(switch.OPEN_LOOK)
        self.assertEqual((self.marked(NEWER), "hide" in self.carried()), (True, True))

    def test_one_noted_as_the_copy_goes_away_opens_the_hide_again_and_it_is_settled(self):
        real = switch._put_away_copy

        def late(rec):
            self.fork(self.work, SID, NEWER, pid=60)
            real(rec)
        self.ready()
        self.hide(SID)
        self.fork(self.work, SID, NEW)
        with unittest.mock.patch.object(switch, "_put_away_copy", late):
            self.step()
        self.assertEqual((self.record()["forks"], "hide" in self.carried()), ([NEWER], False))
        self.step(switch.RETRY)
        self.assertEqual((self.marked(NEWER), self.carried()), (True, sorted(switch.CARRY)))

    def test_without_a_new_one_the_hide_is_not_opened_again(self):
        self.ready()
        self.hide(SID)
        self.fork(self.work, SID, NEW)
        self.fork(self.work, SID, NEWER, pid=60)
        self.open(self.work, NEW, pid=8)
        self.open(self.work, NEWER, pid=9)
        self.step()
        new = self.record()["new_id"]
        self.assertTrue(web.set_marks({"set": [{"key": "session:" + new, "mark": "hide", "on": False}]})[0])   # by hand
        for _ in range(3):
            self.step(switch.OPEN_LOOK)
        self.assertEqual((self.marked(new), "hide" in self.carried()), (False, True))

    def test_the_same_id_goes_on_and_the_other_one_is_hidden_too(self):
        self.ready()
        self.hide(SID)
        self.fork(self.work, SID, NEW)
        os.remove(self.talk(self.work, NEW))   # no conversation yet
        self.typed(self.work, SID)
        self.step()
        self.assertEqual((self.record()["new_id"], self.marked(NEW), self.carried()),
                         (SID, True, sorted(switch.CARRY)))
        self.assertTrue(os.path.isfile(self.talk(self.work, SID)))
        self.assertEqual(self.put_away(self.work), [])

    def test_an_unrelated_new_session_is_not_noted(self):
        self.ready()
        self.fork(self.work, SID, NEW)
        self.open(self.work, NEW)
        self.step()
        self.session(self.work, OTHER)
        self.hide(SID)
        self.close()
        self.step(switch.OPEN_LOOK)
        self.assertEqual((self.record()["copy"], self.record()["forks"]), ("away", []))
        self.assertTrue(self.leaves(OTHER))


class Served(Base):
    """A page server on this test's folders, with session move not set up."""

    def setUp(self):
        super().setUp()
        self.machine(personal=None)
        port = free_port()
        self.stop = threading.Event()
        for name, new in (("PORT", port), ("_pusher", {"thread": None, "stop": self.stop}), ("HUB_ON", False),
                          ("MOVES", history.History()), ("MOVING", moving.Jobs()), ("SWITCHING", None)):
            p = unittest.mock.patch.object(web, name, new)
            p.start()
            self.addCleanup(p.stop)
        self.server = web.Server(("127.0.0.1", port), web.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{port}"

        def shut():
            self.stop.set()
            if web.SWITCHING:
                web.SWITCHING.wake.set()
            self.server.shutdown()
            self.server.server_close()
            if web._pusher.get("switching"):
                web._pusher["switching"].join(20)
        self.addCleanup(shut)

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

    def body(self, **more):
        return {"id": SID, "profile": "per", "to": "work", **more}

    def jobs(self):
        return self.call("/api/status?wsl=0")[1]["switches"]

class Routes(Served):
    """The page's routes, with session move not set up."""

    def test_look_press_status_stop(self):
        code, got = self.call("/api/profile-move-look", self.body())
        self.assertEqual((code, got["name"], got["check"]), (200, NAME, True))
        self.assertEqual(self.call("/api/profile-move", self.body())[0], 409)   # the box is not ticked
        self.open(self.per, SID)
        code, got = self.call("/api/profile-move", self.body(checked=True, memory=False))
        self.assertEqual((code, got["message"]), (200, "Moving to work"))
        jobs = self.jobs()
        self.assertEqual([(j["id"], j["profile"], j["to"]) for j in jobs], [(SID, "per", "work")])
        self.assertNotIn(json.dumps(self.work)[1:-1], json.dumps(jobs))   # labels only, no folder
        self.assertEqual(self.call("/api/profile-move-stop", {"id": SID, "profile": "per"})[0], 200)
        self.assertEqual(self.jobs(), [])

    def test_what_is_refused(self):
        self.assertEqual(self.call("/api/profile-move", self.body(), token="no")[0], 403)
        for body in (self.body(to=1), self.body(profile=None), self.body(id="../x"), self.body(folder="C:/"),
                     self.body(checked="yes"), {"id": SID, "to": "work"}, self.body(id=OTHER), []):
            self.assertEqual(self.call("/api/profile-move", body)[0], 400, body)
        self.assertEqual(self.call("/api/profile-move-stop", self.body())[0], 400)   # "to" is not for a stop
        with unittest.mock.patch.object(web.Handler, "_client_ip", lambda h: "192.0.2.7"):
            for path in ("/api/profile-move-look", "/api/profile-move", "/api/profile-move-stop"):
                self.assertEqual(self.call(path, self.body())[0], 403)
        self.assertEqual(t.read_switches()[0], [])

    def test_not_while_another_move_waits_or_it_is_offered(self):
        with unittest.mock.patch.object(web.MOVING, "busy", lambda ids: True):
            self.assertIn("another move", self.call("/api/profile-move", self.body(checked=True))[1]["message"])
        offered = [{"ids": [SID], "accepted_by": "", "taken_back": False}]
        with unittest.mock.patch.object(web, "moved_lines", lambda: offered):
            self.assertIn("offered", self.call("/api/profile-move", self.body(checked=True))[1]["message"])

    def test_the_rows_say_where_it_went_and_nothing_of_it_is_sent(self):
        self.moved()
        groups = self.call("/api/sessions?wsl=0&all=1")[1]["groups"]
        items = {(i["profile"], i["id"]): i for g in groups.values() for i in g}
        self.assertEqual((items[("per", SID)]["moved"]["to"], items[("per", SID)]["moved"]["new_id"]), ("work", NEW))
        self.assertEqual(items[("work", NEW)]["switched_from"], {"from": "per", "old_id": SID})
        sent = json.dumps(web.push_doc({})[0])
        self.assertIn(NEW, sent)
        self.assertNotIn("switched", sent)

    def test_the_live_status_of_one_id_in_two_profiles_says_whose_it_is(self):
        self.ready()
        self.typed(self.work, SID)
        live = {SID: {"id": SID, "pid": 50, "cwd": self.proj, "name": NAME, "derived": False, "entrypoint": "cli",
                      "started": t.now_local(), "host": "", "dir": self.work, "status": "busy", "waiting_for": "",
                      "asks": "", "since": None}}
        with unittest.mock.patch.object(t, "live_sessions", return_value=live):
            got = self.call("/api/status?wsl=0")[1]["sessions"][SID]
        self.assertEqual((got["status"], got["profile"]), ("busy", "work"))

    def test_restart_and_stop_wait_for_a_copy(self):
        self.jobs()
        with unittest.mock.patch.object(web.SWITCHING, "hold", lambda: False):
            for path in ("/api/restart", "/api/stop"):
                self.assertEqual(self.call(path, {}), (409, web.SWITCH_BUSY))
        self.assertFalse(web.MOVING.closed)   # the other hold was given back



class RowRole(Base):
    """tracker.switch_role, the one answer to what a row is after the moves: every record state x how it was used."""

    def record_of(self, state, copied="2026-03-01T10:00:00+00:00", **more):
        return {"id": SID, "from": "per", "to": "work", "to_dir": self.work, "state": state, "copied_at": copied,
                "new_id": "", **more}

    def row_of(self, use="not used", **more):
        start = "2026-03-01T11:00:00+00:00" if use == "used again" else "2026-03-01T09:00:00+00:00"
        return {"id": SID, "profile": "per", "prev": [], "host": "", "start": start,
                "state": "running" if use == "running" else "exited", **more}

    def test_every_state_and_use(self):
        want = {"wait": ("", "", ""), "work": ("", "", ""), "ready": ("waiting", "used", "used"),
                "done": ("moved", "used", "used"), "refused": ("", "", ""), "back": ("", "", "")}
        self.assertEqual(sorted(want), sorted(t.SWITCH_STATES))
        for state, roles in want.items():
            for use, role in zip(("not used", "used again", "running"), roles):
                copied = "" if state in ("wait", "work") else "2026-03-01T10:00:00+00:00"
                got = t.switch_role(self.row_of(use), [self.record_of(state, copied)])[0]
                self.assertEqual(got, role, (state, use))

    def test_which_record_counts(self):
        done, ready = self.record_of("done"), self.record_of("ready")
        later = [self.record_of("back"), self.record_of("refused"), self.record_of("wait", "")]
        for x in later:
            self.assertEqual(t.switch_role(self.row_of(), [done, x]), ("moved", done))
        self.assertEqual(t.switch_role(self.row_of(), [done, ready]), ("waiting", ready))

    def test_only_the_row_it_was_moved_from(self):
        x = self.record_of("done", new_id=SID)   # one account: the same ID in the other profile
        self.assertEqual(t.switch_role(self.row_of(), [x])[0], "moved")
        for other in (self.row_of(profile="work"), self.row_of(id=OTHER), self.row_of(host="wsl", profile="")):
            self.assertEqual(t.switch_role(other, [x])[0], "", other)
        self.assertEqual(t.switch_role(self.row_of(id=OTHER, prev=[SID]), [x])[0], "moved")   # after /clear
        self.machine(profiles=False)   # the profile is no longer in the settings: its rows are not listed
        self.assertEqual(t.switch_role(self.row_of(), [x])[0], "")
        self.machine()
        shutil.rmtree(self.work)   # nothing is listed there then: this row is the one left to use
        self.assertEqual(t.switch_role(self.row_of(), [x])[0], "")


class MovedRows(Served):
    """What the page, the refusals and everything that leaves make of a moved session. Session move is set up here."""

    def setUp(self):
        super().setUp()
        self.shared = os.path.join(self.root, "shared")
        os.makedirs(self.shared)
        self.machine(session_move={"folder": self.shared})

    def snap(self):
        return self.call("/api/sessions?wsl=0&all=1")[1]

    def listed(self):
        """{(profile, ID): (group, item)} of the page."""
        return {(i["profile"], i["id"]): (g, i) for g, items in self.snap()["groups"].items() for i in items}

    def usable(self):
        return sorted(k for k, (g, _) in self.listed().items() if g != "moved")

    def sent(self):
        doc = web.push_doc({})[0]
        return {r["id"]: r for r in doc["rows"]}

    def ended(self, folder, sid):
        """The new session is closed again: without this line it counts as running where no process is looked at."""
        self.events(folder, self.event(sid, "end", 50, reason="prompt_input_exit"))

    def use_again(self, sid=SID):
        later = t.stamp(t.now_local() + dt.timedelta(seconds=30))
        self.events(self.per, dict(self.event(sid, "start", 61, source="resume", entrypoint="cli"), at=later),
                    dict(self.event(sid, "end", 61, reason="prompt_input_exit"), at=later))

    def test_1_before_the_copy_it_stays_in_its_group(self):
        self.open(self.per, SID)
        self.assertTrue(self.press()[0])
        self.assertEqual(self.listed()[("per", SID)][0], "notparked")
        self.assertFalse(self.snap()["groups"]["moved"])

    def test_2_copied_it_is_under_moved_out_and_waits(self):
        self.ready()
        group, item = self.listed()[("per", SID)]
        self.assertEqual((group, item["state"], item["resume"]), ("moved", "moved", ""))
        moved = dict(item["moved"])
        self.assertTrue(moved.pop("at"))
        self.assertEqual(moved, {"to": "work", "accepted": False, "profile": "per", "id": SID, "new_id": ""})
        self.assertTrue(self.snap()["moves"])
        self.assertNotIn("switched_to", item)
        view = self.switches.view()[0]
        self.assertTrue(view["at"])
        row = self.sent()[SID]
        self.assertEqual((row["moving_to"], row["resume"]), ("work", ""))
        self.assertNotIn(row["group"], ("moved",))

    def test_3_accepted_it_is_moved_and_the_new_one_is_ordinary(self):
        self.moved()
        group, item = self.listed()[("per", SID)]
        self.assertEqual((group, item["moved"]["accepted"], item["moved"]["new_id"]), ("moved", True, NEW))
        group, new = self.listed()[("work", NEW)]
        self.assertNotEqual(group, "moved")
        self.assertEqual(new["switched_from"], {"from": "per", "old_id": SID})
        self.assertTrue(new["resume"])
        sent = self.sent()
        self.assertEqual(sorted(sent), [NEW])
        self.assertNotIn("switched", json.dumps(sent))

    def test_4_moved_back_only_the_third_is_usable(self):
        self.moved()
        self.ended(self.work, NEW)
        self.quiet(self.work, NEW)
        self.assertEqual(self.call("/api/profile-move", {"id": NEW, "profile": "work", "to": "per",
                                                         "checked": True})[0], 200)
        self.assertTrue(self.until(lambda: web.SWITCHING.view() and web.SWITCHING.view()[-1]["state"] == "ready"))
        self.switches.load()
        self.fork(self.per, NEW, NEWER)
        self.ended(self.per, NEWER)
        self.assertTrue(self.until(lambda: t.read_switches()[0][-1]["state"] == "done"))
        self.assertEqual(self.usable(), [("per", NEWER)])
        rows = self.listed()
        self.assertEqual((rows[("work", NEW)][1]["moved"]["to"], rows[("per", SID)][1]["moved"]["to"]),
                         ("per", "work"))

    def until(self, done):
        end = time.time() + 20
        while time.time() < end:
            if web.SWITCHING:
                web.SWITCHING.wake.set()
            if done():
                return True
            time.sleep(0.05)
        return False

    def test_5_used_again_it_is_ordinary_with_where_it_went(self):
        self.moved()
        self.use_again()
        group, item = self.listed()[("per", SID)]
        self.assertNotEqual(group, "moved")
        self.assertEqual((item["switched_to"]["to"], item["switched_to"]["new_id"]), ("work", NEW))
        self.assertTrue(item["resume"])
        self.assertIn(SID, self.sent())

    def test_5_running_it_is_never_under_moved_out(self):
        self.moved()
        self.open(self.per, SID)
        live = {SID: {"id": SID, "pid": 7, "cwd": self.proj, "name": NAME, "derived": False, "entrypoint": "cli",
                      "started": t.now_local(), "host": "", "dir": self.per, "status": "busy", "waiting_for": "",
                      "asks": "", "since": None}}
        with unittest.mock.patch.object(t, "live_sessions", return_value=live):
            self.assertEqual(self.listed()[("per", SID)][0], "running")

    def test_6_taken_back_it_is_ordinary(self):
        self.ready()
        self.assertTrue(self.switches.stop(SID, "per")[0])
        group, item = self.listed()[("per", SID)]
        self.assertEqual((group, "switched_to" in item), ("notparked", False))
        self.assertTrue(item["resume"])

    def test_7_the_note_says_which_row_is_the_new_one(self):
        write(os.path.join(switch._memory_dir(self.per, self.proj), "a.md"), "x")
        self.moved(memory=True)
        view = web.SWITCHING.view() if web.SWITCHING else self.switches.view()
        self.assertEqual((view[0]["state"], view[0]["new_id"], view[0]["to"]), ("note", NEW, "work"))

    def refusals(self, profile="per", sid=SID):
        """The message of Move out, Move to and the look before it."""
        body = {"id": sid, "profile": profile}
        got = [self.call("/api/session-move-out", dict(body, to="b" * 32)),
               self.call("/api/profile-move", dict(body, to="work", checked=True)),
               self.call("/api/profile-move-look", dict(body, to="work"))]
        self.assertEqual([code for code, _ in got], [409, 409, 409], got)
        return {x["message"] for _, x in got}

    def test_refused_while_it_waits(self):
        self.ready()
        self.assertEqual(self.refusals(), {"it waits to be accepted in work: take it back first"})

    def test_refused_once_moved(self):
        self.moved()
        self.assertEqual(self.refusals(), {"it moved to work: use its row there"})

    def test_hidden_after_the_move_it_stays_hidden_and_is_listed_for_the_hidden_view(self):
        self.moved()
        self.hide(SID)
        self.assertEqual(self.listed()[("per", SID)][0], "moved")
        self.assertIn(SID, self.snap()["marks"]["hidden"][0])
        self.assertEqual(self.sent(), {})

    def parked(self):
        t.append_json(os.path.join(self.per, "session-intent.jsonl"),
                      {"at": t.stamp(), "session_id": SID, "intent": "park", "name": NAME, "cwd": self.proj})

    def phone(self):
        groups = t.phone_groups(t.collect(show_all=True, wsl=False)[0])
        return {i["id"]: (i["state"], bool(i["resume"])) for _, items in groups for i in items}

    def test_the_phone_view_while_it_waits(self):
        self.parked()
        self.ready()
        self.assertEqual(self.phone()[SID], ("waiting for work", False))

    def test_the_phone_view_leaves_a_moved_one_out(self):
        self.parked()
        self.moved()
        self.assertNotIn(SID, self.phone())
        self.use_again()
        self.assertTrue(self.phone()[SID][1])

    def test_the_page_builders_leave_the_snapshot_they_were_given_as_it_was(self):
        """A list that took long can be handed to page_list twice."""
        self.moved()
        snap = t_snap = web.snapshot(True, False)
        before = json.dumps(t_snap, default=str)
        first = dict(snap)
        web.show_switches(first)
        self.assertEqual(json.dumps(snap, default=str), before)
        again = dict(snap)
        web.show_switches(again)
        self.assertEqual([i["id"] for i in again["groups"]["moved"]], [SID])

    def test_the_text_list_gives_no_command_for_a_moved_one(self):
        self.moved()
        self.ended(self.work, NEW)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            t.cmd_list([])
        self.assertIn("moved to the profile work", out.getvalue())
        self.assertEqual(out.getvalue().count("resume:"), 1)


if __name__ == "__main__":
    unittest.main()
