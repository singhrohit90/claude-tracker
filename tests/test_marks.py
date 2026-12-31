"""Pins, hides and comments given to /park and /close (v3.1): tracker.py note, the marks file, and that a hidden
session leaves neither in a send, this hub's own block, the phone view nor the MCP answers."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import test_mcp
import tracker
import tracker_snapshot as ts
import tracker_web as web


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patch = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.tmp, "CLAUDE_CODE_SESSION_ID": "s1"})
        patch.start()
        self.addCleanup(patch.stop)
        tracker._wsl_marks[:] = []

    def note(self, command, text):
        stdin = unittest.mock.Mock(buffer=io.BytesIO(text.encode("utf-8")))
        with unittest.mock.patch("sys.stdin", stdin), unittest.mock.patch("sys.stdout", io.StringIO()) as out:
            self.assertEqual(tracker.cmd_note([command]), 0)
        return out.getvalue().strip()

    def state(self):
        return tracker.mark_state(tracker.read_marks(wsl=False))


class Parsing(unittest.TestCase):
    def test_forms(self):
        for command, text, want in (
                ("park", "pin need to wrap this by today", ("pin", "need to wrap this by today")),
                ("park", "hide", ("hide", "")),
                ("park", "waiting for the vendor", ("", "waiting for the vendor")),
                ("park", "hide HANDOFF.md old experiment", ("hide", "old experiment")),
                ("park", "HANDOFF-x.md", ("", "")),
                ("park", "handoff-x.md later", ("", "later")),
                ("park", "see HANDOFF.md", ("", "see HANDOFF.md")),
                ("park", "please hide it", ("", "please hide it")),
                ("close", "anyway pin PROJ-1", ("pin", "PROJ-1")),
                ("close", "Anyway hide PROJ-1", ("hide", "PROJ-1")),
                ("close", "PROJ-1 anyway", ("", "PROJ-1 anyway")),
                ("park", "anyway", ("", "anyway"))):
            self.assertEqual(tracker.parse_note(command, text), want, (command, text))


class Templates(unittest.TestCase):
    def test_the_heredoc_lines_start_at_the_left_margin(self):
        """An indented end marker does not end the heredoc, and would be saved as part of the comment."""
        for name in ("park.md", "close.md", "done.md"):
            with open(os.path.join(ROOT, "commands", name), encoding="utf-8") as f:
                lines = f.read().splitlines()
            self.assertIn("TRACKER_NOTE_END", lines, name)
            self.assertFalse([x for x in lines if x.startswith((" ", "\t")) and x.strip() == "TRACKER_NOTE_END"], name)


class Note(Folder):
    def test_pin_hide_and_comment_are_recorded_and_kept(self):
        self.assertEqual(self.note("park", "pin first"), "Page: pinned, comment saved")
        self.assertEqual(self.note("park", "hide second"), "Page: hidden, comment saved")
        self.assertEqual(self.note("park", ""), "Page: nothing to note")
        self.assertEqual(self.state(), {"pin": ["session:s1"], "hide": ["session:s1"]})

    def test_quotes_and_dollars_arrive_unchanged(self):
        text = """vendor's "final" answer; $(echo no) `id`"""
        self.note("close", text + "\n")
        self.assertEqual([v["comment"] for v in tracker.read_marks(wsl=False)], [text])

    def test_a_long_comment_is_refused_but_the_pin_stays(self):
        self.assertIn("NOT saved", self.note("park", "pin " + "x" * 2001))
        self.assertEqual(self.state()["pin"], ["session:s1"])

    def test_the_comment_reaches_the_row_once_and_stays_deleted(self):
        self.note("close", "PROJ-7")
        web.take_comments(wsl=False)
        web.take_comments(wsl=False)
        self.assertEqual([x["text"] for x in web.read_comments()["s1"]], ["PROJ-7"])
        web._write_comments({})   # deleted on the page
        web.take_comments(wsl=False)
        self.assertEqual(web.read_comments(), {})


class Page(Folder):
    def test_set_and_unset(self):
        k = {"key": "session:s1", "mark": "hide"}
        self.assertEqual(web.set_marks({"set": [dict(k, on=True)]})[0], True)
        self.assertEqual(self.state()["hide"], ["session:s1"])
        web.set_marks({"set": [dict(k, on=False)]})
        self.assertEqual(self.state()["hide"], [])

    def test_the_import_never_undoes_a_newer_change(self):
        web.set_marks({"set": [{"key": "session:s1", "mark": "pin", "on": False}]})
        web.set_marks({"import": {"pins": ["session:s1", "session:s2"], "hidden": ["legacy:old"]}})
        self.assertEqual(self.state(), {"pin": ["session:s2"], "hide": ["legacy:old"]})

    def line(self, name="", **v):
        tracker.append_json(os.path.join(self.tmp, name, tracker.MARKS_FILE), dict({"key": "session:s1"}, **v))

    def test_a_hide_in_wsl_counts_whatever_its_clock_says(self):
        cfg = {"home": os.path.join(self.tmp, "wsl"), "distro": "d", "user": "u", "root": self.tmp}
        os.mkdir(cfg["home"])
        hidden = lambda: tracker.mark_state(tracker.read_marks())["hide"]
        off = lambda: web.set_marks({"set": [{"key": "session:s1", "mark": "hide", "on": False}]})
        with unittest.mock.patch.object(tracker, "wsl_config", return_value=cfg):
            self.line("wsl", at="2099-01-01T00:00:00Z", id="ahead", mark="hide", on=True)
            self.assertEqual(hidden(), ["session:s1"])
            off()
            self.assertEqual(hidden(), [], "unhidden although the hide is stamped later")
            self.line("wsl", at="2001-01-01T00:00:00Z", id="behind", mark="hide", on=True)
            self.assertEqual(hidden(), ["session:s1"], "hidden again although the hide is stamped earlier")

    def test_lines_from_before_the_release_go_by_time(self):
        self.line(at="2026-12-28T10:00:00Z", mark="pin", on=True)
        self.line(at="2026-12-28T11:00:00Z", mark="pin", on=False)
        self.line(at="2026-12-28T10:00:00Z", mark="hide", on=False)
        self.line(at="2026-12-28T11:00:00Z", mark="hide", on=True)
        self.assertEqual(self.state(), {"pin": [], "hide": ["session:s1"]})
        web.set_marks({"set": [{"key": "session:s1", "mark": "hide", "on": False}]})
        self.assertEqual(self.state()["hide"], [])

    def test_odd_values_in_a_line_stop_nothing(self):
        for v in ({"taken": []}, {"mark": [], "on": True}, {"mark": "pin", "on": True, "key": {}}, {"mark": "hide"},
                  {"comment": "c", "id": "x", "at": "9999-12-31T23:59:59-23:00"},
                  {"mark": "hide", "on": False, "undoes": [[], 1]}):
            self.line(**v)
        web.take_comments(wsl=False)
        self.assertEqual([x["text"] for x in web.read_comments()["s1"]], ["c"])
        self.assertTrue(web.set_marks({"import": {"pins": ["session:s2"], "hidden": []}})[0])
        self.assertEqual(tracker.mark_state(tracker.read_marks(wsl=False, bad=[]))["pin"], ["session:s2"])

    def test_bad_requests_write_nothing(self):
        for body in ({}, {"set": "x"}, {"set": [{"key": "s1", "mark": "pin", "on": True}]},
                     {"set": [{"key": "session:s1", "mark": "star", "on": True}]}):
            self.assertEqual(web.set_marks(body)[0], False, body)
        self.assertEqual(tracker.read_marks(wsl=False), [])


def item(sid, prev=()):
    return {"kind": "session", "id": sid, "name": sid, "cwd": "", "host": "", "prev": list(prev), "comments": [],
            "state": "parked", "start": None, "end": None, "marked": None, "cost": None, "profile": ""}


class Hidden(Folder):
    def snap(self):
        rows = [item("s1"), item("s2"), item("s3", prev=["old"])]
        with unittest.mock.patch.object(web, "snapshot", return_value={"groups": {"parked": rows}}), \
                unittest.mock.patch.object(tracker, "live_status", return_value={}):
            return web._push_snap({}, keep=False, wsl=False)

    def test_a_hidden_row_is_in_no_send(self):
        self.note("park", "hide")
        web.set_marks({"set": [{"key": "session:old", "mark": "hide", "on": True}]})
        snap = self.snap()
        self.assertEqual([r["id"] for r in ts.push_rows(snap, [], set())], ["s2"])
        self.assertEqual([i["id"] for i in snap["user_hidden"]["parked"]], ["s1", "s3"])

    def test_marks_that_cannot_be_read_send_nothing(self):
        os.mkdir(os.path.join(self.tmp, tracker.MARKS_FILE))   # a folder where the file should be
        snap = self.snap()
        self.assertEqual(ts.push_rows(snap, [], set()), [])
        with unittest.mock.patch.object(ts, "machine_block", return_value={}):
            doc, _, problem = ts.make_doc(snap, {})
        self.assertIsNone(doc)
        self.assertIn(tracker.MARKS_FILE, problem)

    def test_a_damaged_line_sends_nothing(self):
        self.note("park", "hide")
        file = os.path.join(self.tmp, tracker.MARKS_FILE)
        with open(file, encoding="utf-8") as f:
            text = f.read()
        with open(file, "w", encoding="utf-16") as f:   # as PowerShell 5 saves it
            f.write(text)
        snap = self.snap()
        self.assertEqual(ts.push_rows(snap, [], set()), [])
        self.assertIn(tracker.MARKS_FILE, snap["marks_problem"])

    def test_the_marks_file_is_backed_up(self):
        files, _ = tracker.backup_sources()
        self.assertIn(tracker.MARKS_FILE, [rel for _, rel in files])


class Phone(Folder):
    def tables(self):
        d = os.path.join(self.tmp, "clone")
        rows = [{"id": i, "owned": [], "name": "name-" + i, "state": "parked", "intent_at": None, "start": None,
                 "end": None, "host": "", "hidden": False, "cwd": "", "entrypoint": "cli", "handoff": None} for i in ("s1", "s2")]
        with unittest.mock.patch.object(tracker, "collect", return_value=(rows, [], 0)):
            _, note = tracker.write_phone_view(d, "m1", False)
        with open(os.path.join(d, "machines", "m1", "README.md"), encoding="utf-8") as f:
            return f.read(), note

    def test_a_hidden_row_is_not_in_the_phone_view(self):
        self.note("park", "hide")
        text, note = self.tables()
        self.assertIn("name-s2", text)
        self.assertNotIn("name-s1", text)
        self.assertNotIn("cannot read", note)

    def test_marks_that_cannot_be_read_show_no_session(self):
        os.mkdir(os.path.join(self.tmp, tracker.MARKS_FILE))
        text, note = self.tables()
        self.assertNotIn("name-s", text)
        self.assertIn("cannot read", note)


class AgentAnswers(test_mcp.Home):
    def hide(self, sid):
        web.set_marks({"set": [{"key": "session:" + sid, "mark": "hide", "on": True}], "wsl": False})

    def test_a_hidden_session_is_left_out_and_counted(self):
        self.hide(test_mcp.PARKED)
        got = self.call("list_sessions")
        self.assertNotIn(test_mcp.PARKED, [s["id"] for s in got["sessions"]])
        self.assertEqual(got["left_out_hidden"], 1)

    def test_a_hidden_session_of_an_excluded_area_is_not_counted(self):
        self.hide(test_mcp.EXCLUDED)
        self.assertNotIn("left_out_hidden", self.call("list_sessions"))

    def test_no_rows_when_the_marks_cannot_be_read(self):
        os.mkdir(os.path.join(self.tmp, tracker.MARKS_FILE))
        self.assertIn(tracker.MARKS_FILE, self.call("list_sessions"))

    def test_no_rows_when_the_wsl_marks_cannot_be_read(self):
        """Never "nothing waits for you" with WSL's rows silently left out."""
        home = os.path.join(self.tmp, "root", "home", "u", ".claude")
        os.makedirs(home)
        with open(os.path.join(home, tracker.MARKS_FILE), "w", encoding="utf-8") as f:
            f.write("broken\n")
        with open(os.path.join(self.tmp, "tracker-wsl.json"), "w", encoding="utf-8") as f:
            json.dump({"distro": "D", "user": "u", "root": os.path.join(self.tmp, "root")}, f)
        self.addCleanup(tracker._wsl_bad.clear)
        self.assertIn("cannot read the WSL user's", self.call("waiting_for_me"))

    def test_a_hidden_waiting_session_still_notifies_and_its_click_finds_it(self):
        self.live("waiting", waiting_for="a permission prompt")
        self.hide(test_mcp.OPEN)
        self.assertIn(test_mcp.OPEN, tracker.needs_you())   # what notifications are made from
        row = next(r for r in tracker.collect(show_all=True)[0] if r["id"] == test_mcp.OPEN)
        self.assertFalse(row["hidden"])   # the click skips only rows left by /clear


if __name__ == "__main__":
    unittest.main()
