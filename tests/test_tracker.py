"""Unit tests for tracker.py. Run: python -m unittest discover -s tests"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import datetime as dt
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot (PhoneView turns it back on where tested)

T0 = dt.datetime(2026, 11, 29, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))


def at(minutes):
    return (T0 + dt.timedelta(minutes=minutes)).isoformat()


def start(sid, m, pid=100, source="startup", cwd=r"C:\p", entry="cli"):
    return {"at": at(m), "event": "start", "session_id": sid, "source": source, "cwd": cwd,
            "pid": pid, "entrypoint": entry}


def end(sid, m, reason="prompt_input_exit", pid=100):
    return {"at": at(m), "event": "end", "session_id": sid, "reason": reason, "pid": pid}


def intent(sid, m, kind, name="n", cwd=None):
    i = {"at": at(m), "session_id": sid, "intent": kind, "name": name}
    if cwd:
        i["cwd"] = cwd
    return i


def fold(events, intents=(), alive=True, now_min=120):
    return tracker.fold(events, list(intents), alive=lambda p, t: alive,
                        now=T0 + dt.timedelta(minutes=now_min), titles=lambda f: "")


class States(unittest.TestCase):
    def test_running_when_open_and_alive(self):
        self.assertEqual(fold([start("a", 0)])["a"]["state"], "running")

    def test_crashed_when_open_and_pid_gone(self):
        self.assertEqual(fold([start("a", 0)], alive=False)["a"]["state"], "crashed")

    def test_exited_when_ended_and_unmarked(self):
        self.assertEqual(fold([start("a", 0), end("a", 5)])["a"]["state"], "exited")

    def test_parked_and_done(self):
        ev = [start("a", 0), end("a", 5)]
        self.assertEqual(fold(ev, [intent("a", 4, "park")])["a"]["state"], "parked")
        self.assertEqual(fold(ev, [intent("a", 4, "park"), intent("a", 6, "done")])["a"]["state"], "done")
        self.assertEqual(fold(ev, [intent("a", 4, "done"), intent("a", 6, "park")])["a"]["state"], "parked")

    def test_resumed_parked_session_is_running(self):
        ev = [start("a", 0), end("a", 5), start("a", 30, pid=200, source="resume")]
        r = fold(ev, [intent("a", 4, "park")])["a"]
        self.assertEqual(r["state"], "running")
        self.assertEqual(r["pid"], 200)

    def test_parked_with_crash_is_parked(self):
        r = fold([start("a", 0)], [intent("a", 4, "park")], alive=False)["a"]
        self.assertEqual(r["state"], "parked")

    def test_no_pid_running_only_for_24h(self):
        ev = [start("a", 0, pid=0)]
        self.assertEqual(fold(ev, alive=None, now_min=60)["a"]["state"], "running")
        self.assertEqual(fold(ev, alive=None, now_min=25 * 60)["a"]["state"], "crashed")

    def test_intent_only_session_uses_intent_cwd(self):
        r = fold([], [intent("a", 0, "park", name="x", cwd=r"C:\q")])["a"]
        self.assertEqual((r["state"], r["cwd"], r["name"]), ("parked", r"C:\q", "x"))

    def test_cd_inside_session_does_not_move_it(self):
        moved = dict(end("a", 5), cwd="C:/moved")
        self.assertEqual(fold([start("a", 0, cwd="C:/p"), moved])["a"]["cwd"], "C:/p")
        self.assertEqual(fold([start("a", 0, cwd="C:/p"), start("a", 3, source="compact", cwd="C:/moved")])["a"]["cwd"],
                         "C:/p")
        self.assertEqual(fold([moved], [intent("a", 4, "park", cwd="C:/p")])["a"]["cwd"], "C:/p")
        self.assertEqual(fold([moved])["a"]["cwd"], "C:/moved")

    def test_name_is_the_newer_of_mark_and_start_with_done_kept(self):
        done = intent("a", 5, "done", name="Done - foo")
        self.assertEqual(fold([], [done])["a"]["name"], "Done - foo")
        first = dict(start("a", 0), name="foo")
        self.assertEqual(fold([first], [done])["a"]["name"], "Done - foo")
        self.assertEqual(fold([first, dict(start("a", 9), name="bar")], [done])["a"]["name"], "bar")
        self.assertEqual(tracker.base_name("Done - Foo"), "foo")

    def test_mixed_timestamp_formats(self):
        i = {"at": "2026-11-29T10:30:00+0800", "session_id": "a", "intent": "park", "name": "n"}
        self.assertEqual(fold([start("a", 0), end("a", 20)], [i])["a"]["state"], "parked")


class Clear(unittest.TestCase):
    def test_clear_links_old_id_and_hides_it(self):
        ev = [start("old", 0), end("old", 5, reason="clear"), start("new", 5, source="clear")]
        s = fold(ev, [intent("old", 3, "park", name="p")])
        self.assertTrue(s["old"]["hidden"])
        self.assertEqual(s["new"]["prev"], ["old"])
        self.assertEqual(s["new"]["intent_name"], "p")

    def test_clear_needs_same_pid(self):
        ev = [start("old", 0, pid=1), end("old", 5, reason="clear", pid=1), start("new", 5, pid=2, source="clear")]
        s = fold(ev)
        self.assertFalse(s["old"]["hidden"])
        self.assertEqual(s["new"]["prev"], [])


    def cleared(self, *more):
        return [start("a", 0), end("a", 5, reason="clear"), start("b", 5, source="clear"), *more]

    def test_resumed_old_id_comes_back_and_keeps_its_own_later_mark(self):
        ev = self.cleared(end("b", 9), start("a", 20, pid=7, source="resume"), end("a", 30, pid=7))
        s = fold(ev, [intent("a", 25, "park", name="later")])
        self.assertEqual((s["a"]["hidden"], s["a"]["state"]), (False, "parked"))
        self.assertEqual(s["b"]["state"], "exited")  # not parked by a mark made after the resume

    def test_mark_made_before_the_clear_survives_a_later_resume(self):
        ev = self.cleared(end("b", 9), start("a", 20, pid=7, source="resume"), end("a", 30, pid=7))
        s = fold(ev, [intent("a", 3, "park"), intent("a", 25, "done")])
        self.assertEqual((s["a"]["state"], s["b"]["state"]), ("done", "parked"))

    def test_close_then_clear_does_not_hide_the_new_work(self):
        s = fold(self.cleared(end("b", 9)), [intent("a", 3, "done")])
        self.assertEqual(s["b"]["state"], "exited")

    def test_newest_earlier_mark_wins(self):
        ev = self.cleared(end("b", 10, reason="clear"), start("c", 10, source="clear"), end("c", 20))
        s = fold(ev, [intent("a", 2, "park", name="first"), intent("b", 8, "park", name="second")])
        self.assertEqual(s["c"]["intent_name"], "second")
        s = fold(ev, [intent("a", 2, "park"), intent("b", 8, "done")])
        self.assertEqual(s["c"]["state"], "exited")

    def test_two_clears_in_a_row_keep_the_chain(self):
        ev = [start("a", 0), end("a", 5, reason="clear"), start("b", 5, source="clear"),
              end("b", 5.2, reason="clear"), start("c", 5.2, source="clear")]
        s = fold(ev)
        self.assertEqual(s["c"]["prev"], ["a", "b"])
        self.assertEqual([s[k]["hidden"] for k in "abc"], [True, True, False])

    def test_unknown_pid_never_links(self):
        ev = [start("a", 0, pid=0), end("a", 5, reason="clear", pid=0), start("b", 5, pid=0, source="clear")]
        self.assertEqual(fold(ev)["b"]["prev"], [])

    def test_new_id_keeps_the_folder_the_session_started_in(self):
        ev = [start("a", 0, cwd="C:/repo"), end("a", 5, reason="clear"),
              start("b", 5, source="clear", cwd="C:/repo/sub")]
        self.assertEqual(fold(ev)["b"]["cwd"], "C:/repo")


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.env = dict(os.environ, TRACKER_HOME=self.dir.name)

    def file(self, name, text=None):
        p = os.path.join(self.dir.name, name)
        if text is not None:
            with open(p, "w") as f:
                f.write(text)
        with open(p) as f:
            return f.read()

    def run_cli(self, *a):
        return subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), *a], env=self.env,
                              capture_output=True, text=True, encoding="utf-8")

    def test_dismiss_never_overwrites_an_unreadable_rows_file(self):
        for bad in ('[{"name": "v4.1 x"},', '{"name": "v4.1 x"}'):
            self.file("tracker-legacy.json", bad)
            self.assertEqual(self.run_cli("dismiss", "--batch").returncode, 1)
            self.assertEqual(self.file("tracker-legacy.json"), bad)
            self.assertEqual(self.run_cli("list").returncode, 0)

    def test_dismiss_batch_without_a_rows_file_creates_none(self):
        self.assertEqual(self.run_cli("dismiss", "--batch").returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "tracker-legacy.json")))

    def test_dismiss_by_name_ignores_the_hidden_id_before_clear(self):
        ev = [dict(start("aaaa", 0), name="setup"), end("aaaa", 5, reason="clear"),
              dict(start("bbbb", 5, source="clear"), name="setup"), end("bbbb", 9)]
        self.file("session-events.jsonl", "".join(json.dumps(e) + "\n" for e in ev))
        out = self.run_cli("dismiss", "setup")
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("bbbb", self.file("session-intent.jsonl"))

    def test_last_error_skips_normal_server_messages(self):
        self.file("tracker.log", "t1 hook error: boom\nt2 page server stopped from the page\n")
        out = self.run_cli("list").stdout
        self.assertIn("boom", out)
        self.assertNotIn("page server stopped", out)
        self.file("tracker.log", "t2 page server stopped from the page\n")
        self.assertNotIn("last hook error", self.run_cli("list").stdout)

    def test_open_reports_a_stopped_server_without_failing(self):
        with __import__("socket").socket() as s:
            s.bind(("127.0.0.1", 0))
            self.env["TRACKER_PORT"] = str(s.getsockname()[1])
        out = self.run_cli("open")
        self.assertEqual(out.returncode, 0)
        self.assertIn("not running", out.stdout)

    def test_title_is_reread_only_when_the_transcript_changes(self):
        p = os.path.join(self.dir.name, "t.jsonl")
        line = '{"type":"custom-title","customTitle":"%s"}\n'
        self.file("t.jsonl", line % "one")
        real, opened = open, []

        def spy(f, *a, **k):
            opened.append(f)
            return real(f, *a, **k)
        tracker.open = spy
        try:
            self.assertEqual([tracker.transcript_title(p) for _ in range(3)], ["one"] * 3)
            self.assertEqual(len(opened), 1)
            with real(p, "a") as f:
                f.write(line % "two")
            self.assertEqual(tracker.transcript_title(p), "two")
        finally:
            del tracker.open
        self.assertEqual(tracker.transcript_title(""), "")


class Hook(unittest.TestCase):
    def test_start_and_end_lines(self):
        env = {"CLAUDE_PID": "42", "CLAUDE_CODE_ENTRYPOINT": "cli"}
        s = tracker.hook_line({"hook_event_name": "SessionStart", "session_id": "a", "source": "resume",
                               "cwd": r"C:\p", "transcript_path": "t"}, env, T0)
        self.assertEqual((s["event"], s["source"], s["pid"], s["entrypoint"]), ("start", "resume", 42, "cli"))
        e = tracker.hook_line({"hook_event_name": "SessionEnd", "session_id": "a", "reason": "other",
                               "cwd": r"C:\p"}, env, T0)
        self.assertEqual((e["event"], e["reason"]), ("end", "other"))

    def test_ignored_folder_skipped_case_insensitive(self):
        h = {"hook_event_name": "SessionStart", "session_id": "a", "cwd": r"C:\x\Claude-Skills-Eval-Root-foo-1"}
        self.assertIsNotNone(tracker.hook_line(h, {}))   # nothing is ignored without settings
        ignore = tracker.ignore_patterns({"ignore": ["claude-skills-eval-root-*"]})
        self.assertIsNone(tracker.hook_line(h, {}, ignore=ignore))
        end = dict(h, hook_event_name="SessionEnd", reason="exit")   # a cd may move the folder; the end is kept
        self.assertEqual(tracker.hook_line(end, {}, ignore=ignore)["event"], "end")


class Settings(unittest.TestCase):
    def test_folder_rules(self):
        pats = tracker.ignore_patterns({"ignore": ["node_modules", "~/scratch", r"C:\Temp\eval-*", "", 5]})
        yes = ["c:/code/app/node_modules", "c:/code/node_modules/x", r"C:\Users\bob\scratch\a", "/home/u/scratch",
               "C:/temp/eval-12/s"]
        no = ["c:/code/node_modules2", "c:/users/bob/scratchpad", "/home/u/x/scratch", "c:/temp/other", ""]
        self.assertEqual([p for p in yes if not tracker.ignored(p, pats)], [])
        self.assertEqual([p for p in no if tracker.ignored(p, pats)], [])
        self.assertEqual(tracker.ignore_patterns({"ignore": "x"}), [])

    def test_read_config_tolerates_bad_files(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "c.json")
            self.assertEqual(tracker.read_config(f), {})
            for text, want in (("{", {}), ("[1]", {}), ('{"ignore": ["a"]}', {"ignore": ["a"]})):
                with open(f, "w", encoding="utf-8-sig") as fh:
                    fh.write(text)
                self.assertEqual(tracker.read_config(f), want)


class SelftestSettings(unittest.TestCase):
    def run_selftest(self, cfg_text):
        with tempfile.TemporaryDirectory() as d, \
                unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": d, "CLAUDE_CONFIG_DIR": d}):
            with open(os.path.join(d, "tracker-config.json"), "w") as f:
                f.write(cfg_text)
            out = io.StringIO()
            with unittest.mock.patch("sys.stdout", out):
                code = tracker.cmd_selftest()
            return code, out.getvalue()

    def test_an_earlier_fail_is_not_hidden_by_valid_settings(self):
        code, out = self.run_selftest('{"areas": [], "ignore": ["a", 5]}')
        self.assertIn("FAIL", out)                      # no hooks in an empty folder
        self.assertIn("settings: 0 areas, 1 ignored folders", out)
        self.assertEqual(code, 1)

    def test_wrong_shapes_fail_without_a_crash(self):
        for text in ('{"areas": 5}', '{"ignore": true}', '[1]', '{'):
            code, out = self.run_selftest(text)
            self.assertIn("tracker-config.json", out.split("settings")[-1] if "settings" in out else out)
            self.assertEqual(code, 1)


    def test_ask_paragraphs_is_checked(self):
        self.assertIn("OK    ask_paragraphs: 3", self.run_selftest('{"ask_paragraphs": 3}')[1])
        for bad in ("0", "9", '"x"', "true", "3.0"):
            self.assertIn("FAIL  ask_paragraphs must be a whole number from 1 to 5",
                          self.run_selftest('{"ask_paragraphs": %s}' % bad)[1], bad)

    def test_notify_after_is_checked(self):
        self.assertIn("OK    notify_after: 0 seconds", self.run_selftest('{"notify_after": 0}')[1])
        self.assertIn("FAIL  notify_after must be a number", self.run_selftest('{"notify_after": "5"}')[1])

    def test_bad_ask_pattern_fails_and_is_named(self):
        code, out = self.run_selftest('{"ask_patterns": ["^Q:", "("]}')
        self.assertIn("FAIL  ask_patterns: skipped (:", out)
        code, out = self.run_selftest('{"ask_patterns": ["^Q:"]}')
        self.assertIn("OK    ask_patterns: 1 patterns", out)


class SuggestAreas(unittest.TestCase):
    def ev(self, sid, cwd, host="", entry="cli"):
        e = {"event": "start", "session_id": sid, "cwd": cwd, "entrypoint": entry}
        return dict(e, host=host) if host else e

    def test_parents_with_two_sessions_narrow_first(self):
        tmp = tempfile.gettempdir()
        events = [self.ev("1", "C:/work/a"), self.ev("2", "C:/work/b"), self.ev("3", "C:/work/b"),
                  self.ev("3", "C:/work/b"),                                   # same session twice counts once
                  self.ev("4", "C:/work/deep/x/y"), self.ev("5", "C:/work/deep/x/z"),
                  self.ev("6", "C:/Users/bob"), self.ev("7", "C:/Users/bob"),  # a home folder is its own area
                  self.ev("8", "/home/u/src/p", host="wsl"), self.ev("9", "/home/u/src/q", host="wsl"),
                  self.ev("10", os.path.join(tmp, "t1")), self.ev("11", os.path.join(tmp, "t2")),  # temp: skipped
                  self.ev("12", "C:/once/a"),                                  # one session: no area
                  self.ev("13", "C:/batch/a", entry="sdk-cli"), self.ev("14", "C:/batch/b", entry="sdk-cli"),
                  dict(self.ev("15", "C:/once/a"), source="clear")]           # /clear is the same session
        got = [(a["name"], a["env"], a["folders"], a["sessions"]) for a in tracker.suggest_areas(events)]
        names = [g[0] for g in got]
        self.assertEqual(sorted(names), ["bob", "src", "work", "x"])
        self.assertLess(names.index("x"), names.index("work"))   # narrower first: the first match wins
        self.assertIn(("bob", "windows", ["~"], 2), got)
        self.assertIn(("src", "wsl", ["~/src"], 2), got)
        self.assertIn(("work", "windows", ["C:/work"], 3), got)

    def test_same_names_stay_unique(self):
        events = [self.ev(str(i), f"C:/{p}/src/{c}") for i, (p, c) in
                  enumerate((p, c) for p in "abc" for c in "xy")]
        names = [a["name"] for a in tracker.suggest_areas(events)]
        self.assertEqual(len(names), 3)
        self.assertEqual(len(set(names)), 3)

    def test_write_refuses_an_unreadable_file_and_first_write_has_no_backup(self):
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": d}), \
                unittest.mock.patch.object(tracker, "wsl_config", return_value=None), \
                unittest.mock.patch("sys.stdout"):
            with open(os.path.join(d, "session-events.jsonl"), "w") as f:
                for sid, cwd in (("1", "C:/w/a"), ("2", "C:/w/b")):
                    f.write(json.dumps(self.ev(sid, cwd)) + "\n")
            cfg = os.path.join(d, "tracker-config.json")
            self.assertEqual(tracker.cmd_areas(["--suggest", "--write"]), 0)
            self.assertEqual([n for n in os.listdir(d) if ".bak-" in n], [])
            with open(cfg, "w") as f:
                f.write('{"ignore": ["x"],}')
            self.assertEqual(tracker.cmd_areas(["--suggest", "--write"]), 1)
            with open(cfg) as f:
                self.assertEqual(f.read(), '{"ignore": ["x"],}')

    def test_cmd_writes_areas_keeps_ignore_and_backs_up(self):
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": d}), \
                unittest.mock.patch.object(tracker, "wsl_config", return_value=None):
            with open(os.path.join(d, "session-events.jsonl"), "w") as f:
                for sid, cwd in (("1", "C:/w/a"), ("2", "C:/w/b"), ("3", "C:/skip/a"), ("4", "C:/skip/b")):
                    f.write(json.dumps(self.ev(sid, cwd)) + "\n")
            cfg = os.path.join(d, "tracker-config.json")
            with open(cfg, "w") as f:
                json.dump({"ignore": ["C:/skip"], "areas": []}, f)
            with unittest.mock.patch("sys.stdout"):
                self.assertEqual(tracker.cmd_areas(["--suggest"]), 0)
                with open(cfg) as f:
                    self.assertEqual(json.load(f)["areas"], [])                # --suggest alone changes nothing
                self.assertEqual(tracker.cmd_areas(["--suggest", "--write"]), 0)
                self.assertEqual(tracker.cmd_areas(["--write"]), 2)
            with open(cfg) as f:
                self.assertEqual(json.load(f), {"ignore": ["C:/skip"],
                                                "areas": [{"name": "w", "env": "windows", "folders": ["C:/w"]}]})
            self.assertEqual(len([n for n in os.listdir(d) if n.startswith("tracker-config.json.bak-")]), 1)

    def test_bad_input_writes_nothing_and_exits_0(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, TRACKER_HOME=d)
            p = subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), "hook"], input=b"not json",
                               env=env, capture_output=True)
            self.assertEqual(p.returncode, 0)
            self.assertFalse(os.path.exists(os.path.join(d, "session-events.jsonl")))
            with open(os.path.join(d, "tracker.log")) as f:
                self.assertIn("hook error", f.read())

    def test_parallel_appends_lose_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, TRACKER_HOME=d)
            procs = []
            for i in range(30):
                payload = json.dumps({"hook_event_name": "SessionStart", "session_id": f"s{i}", "cwd": "C:\\p"})
                p = subprocess.Popen([sys.executable, "-I", "-S", os.path.join(ROOT, "tracker.py"), "hook"],
                                     stdin=subprocess.PIPE, env=env)
                procs.append((p, payload.encode()))
            for p, data in procs:
                p.communicate(data)
            rows, bad = tracker.read_jsonl(os.path.join(d, "session-events.jsonl"))
            self.assertEqual((len(rows), bad), (30, 0))


class Image(unittest.TestCase):
    def test_claude_exe_and_the_file_it_runs_from_after_an_update(self):
        self.assertTrue(tracker.is_claude_image(r"C:\Users\u\.local\bin\claude.exe"))
        self.assertTrue(tracker.is_claude_image(r"C:\Users\u\.local\bin\claude.exe.old.1796078507297.40972"))
        self.assertFalse(tracker.is_claude_image(r"C:\Windows\notepad.exe"))
        self.assertFalse(tracker.is_claude_image(r"C:\x\claude.exe.bak"))


def _row(sid, state, name=None, **kw):
    r = {"id": sid, "name": name or sid, "state": state, "start": T0, "end": None, "intent_at": None, "cwd": "C:\\p",
         "host": "", "hidden": False, "entrypoint": "cli", "handoff": None}
    r.update(kw)
    return r


class BackupLink(unittest.TestCase):
    """The page's "Last backup" text links to the backup repo's web page."""

    def test_web_url_of_each_address_form_never_keeps_a_login(self):
        for remote, url in (("https://github.com/o/r.git", "https://github.com/o/r"),
                            ("git@github.com:o/r.git", "https://github.com/o/r"),
                            ("ssh://git@github.com/o/r.git", "https://github.com/o/r"),
                            ("https://user:secret@github.com/o/r", "https://github.com/o/r"),
                            ("https://host.example:8443/o/r.git/", "https://host.example:8443/o/r"),
                            ("C:/x/y", ""), ("file:///x", ""), ("", ""), ("javascript:alert(1)", "")):
            self.assertEqual(tracker.web_url(remote), url, remote)

    def test_backup_url_reads_origin_from_the_clone_config(self):
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, {"TRACKER_BACKUP": d}):
            self.assertEqual(tracker.backup_url(), "")                            # no clone: no link
            os.makedirs(os.path.join(d, ".git"))
            with open(os.path.join(d, ".git", "config"), "w") as f:
                f.write('[core]\n\tbare = false\n[remote "upstream"]\n\turl = https://github.com/x/other.git\n'
                        '[remote "origin"]\n\turl = git@github.com:me/backup.git\n\tfetch = +refs/heads/*\n')
            self.assertEqual(tracker.backup_url(), "https://github.com/me/backup")   # origin, not another remote
            self.assertEqual(tracker.last_backup()["url"], "https://github.com/me/backup")


class PhoneView(unittest.TestCase):
    """Issue #34, the phone view per machine: machines/<id>/README.md holds the tables, the latest screenshot lives
    on the machine's own branch phone-view-<id>, and the top README.md is the index of machine folders."""

    def groups(self):
        rows = [_row("r1", "running", handoff={"next": "ship it | today"}),
                _row("p1", "parked", intent_at=T0 + dt.timedelta(hours=1)),
                _row("p2", "parked", intent_at=T0 + dt.timedelta(hours=2)),
                _row("e1", "exited", end=T0 + dt.timedelta(hours=3)), _row("c1", "crashed"),
                _row("d1", "done"), _row("h1", "running", entrypoint="sdk-cli"), _row("x1", "running", hidden=True),
                _row("w1", "running", host="wsl", name="<b>wsl</b>")]
        return tracker.phone_groups(rows)

    def test_only_running_and_parked(self):
        g = dict(self.groups())
        self.assertEqual([h for h, _ in self.groups()], ["Running", "Parked"])  # no ended, done or old rows
        self.assertEqual([i["id"] for i in g["Running"]], ["w1", "r1"])         # headless and hidden left out
        self.assertEqual([i["id"] for i in g["Parked"]], ["p2", "p1"])          # newest first
        self.assertEqual(g["Running"][0]["host"], "WSL")
        self.assertEqual(g["Parked"][0]["resume"], 'cd "C:\\p"; claude --resume "p2"')
        self.assertEqual(tracker.phone_groups([_row("e1", "exited")]), [])

    def test_comments_show_as_a_count_never_their_text(self):
        rows = [_row("r1", "running", prev=["r0", "rx"], owned=["r0"]), _row("p1", "parked")]
        g = tracker.phone_groups(rows, comments={"r1": 1, "r0": 2, "rx": 5})   # r0: an ID r1 had before /clear;
        # rx: one resumed later as a row of its own, whose comments count there only
        self.assertEqual([i["comments"] for _, items in g for i in items], [3, 0])
        md, (page, _) = tracker.phone_markdown(g), tracker.phone_html(g)
        self.assertIn("| r1 💬 3 |", md)
        self.assertIn("| p1 |", md)                                         # no bubble without comments
        self.assertIn('<span class="b">💬 3</span>', page)
        self.assertEqual(page.count('class="b"'), 1)
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": d}):
            with open(os.path.join(d, "tracker-comments.json"), "w", encoding="utf-8") as f:
                json.dump({"p1": [{"id": "a", "at": "x", "text": "secret plan"}]}, f)
            g = tracker.phone_groups(rows)                                  # read from the file by default
            self.assertEqual([i["comments"] for _, items in g for i in items], [0, 1])
            self.assertNotIn("secret plan", tracker.phone_markdown(g) + tracker.phone_html(g)[0])
            with open(os.path.join(d, "tracker-comments.json"), "w", encoding="utf-8") as f:
                f.write("{broken")
            self.assertEqual(tracker.comment_counts(), {})                  # never breaks the backup
            # the notes go to the backup repo
            self.assertIn("tracker-comments.json", [rel for _, rel in tracker.backup_sources()[0]])

    def test_rows_sort_by_moment_across_utc_offsets(self):
        utc = dt.timezone.utc
        win = _row("win", "running", start=dt.datetime(2026, 12, 10, 9, 30, tzinfo=T0.tzinfo))  # 01:30 UTC
        wsl = _row("wsl", "running", host="wsl", start=dt.datetime(2026, 12, 10, 2, 0, tzinfo=utc))  # later
        self.assertEqual([i["id"] for i in tracker.phone_groups([win, wsl])[0][1]], ["wsl", "win"])

    def test_markdown_has_tables_no_times_of_the_run_and_is_stable(self):
        L = "/../phone-view-m1/phone-view.png"
        md = tracker.phone_markdown(self.groups(), L)
        self.assertTrue(md.startswith(tracker.PHONE_MARK))
        self.assertIn(tracker.PHONE_IMAGE_MD.format(link=L), md)
        self.assertIn("![The sessions page in the dark theme](" + L + ")", md)
        self.assertIn("[Open the screenshot](" + L + ")", md)
        self.assertNotIn("<!-- phone-view ", md)                  # the digest lives in the image commit
        self.assertIn("## Running (2)", md)
        self.assertIn("ship it \\| today", md)                     # a | in text does not break the table
        self.assertIn("&lt;b>wsl&lt;/b>", md)                      # nor does HTML in a name
        self.assertIn("2026-11-29 ", md)                           # absolute local times
        self.assertNotIn(" ago", md)
        self.assertEqual(md, tracker.phone_markdown(self.groups(), L))
        bare = tracker.phone_markdown(self.groups())               # no image yet: no broken link
        for text in ("phone-view.png", "![", "Open the screenshot"):
            self.assertNotIn(text, bare)

    def test_html_is_escaped_has_no_controls_and_is_capped(self):
        page, h = tracker.phone_html(self.groups())
        self.assertIn("&lt;b&gt;wsl&lt;/b&gt;", page)
        for tag in ("<button", "<input", "<script", "<label"):
            self.assertNotIn(tag, page)
        self.assertEqual(h, tracker.PHONE_TOP + 2 * tracker.PHONE_HEAD + 4 * tracker.PHONE_ROW + 12)
        many = [("Parked", [{"name": f"s{n}", "host": "Windows", "state": "parked", "dot": "parked", "at": T0,
                             "next": "", "resume": "", "id": f"s{n}"} for n in range(200)])]
        page, h = tracker.phone_html(many)
        self.assertLessEqual(h, tracker.PHONE_MAX + 12)
        self.assertRegex(page, r"\d+ more sessions in the table below")

    def clone(self, tmp):
        remote, clone = os.path.join(tmp, "remote.git"), os.path.join(tmp, "clone")
        git = lambda *a: subprocess.run(["git", *a], capture_output=True, text=True, check=True).stdout
        git("-c", "init.defaultBranch=main", "init", "-q", "--bare", remote)   # a backup to an empty repo uses main
        git("clone", "-q", remote, clone)
        git("-C", clone, "config", "user.email", "t@example.invalid")
        git("-C", clone, "config", "user.name", "t")
        return remote, clone, git

    def backup(self, tmp, clone):
        rows = [_row("r1", "running"), _row("p1", "parked", intent_at=T0)]
        env = {"TRACKER_HOME": tmp, "TRACKER_BACKUP": clone}
        with open(os.path.join(tmp, "tracker-machine.json"), "w") as f:   # a backup needs the machine's id
            json.dump({"id": "m1"}, f)
        with unittest.mock.patch.dict(os.environ, env), \
                unittest.mock.patch.object(tracker, "collect", return_value=(rows, [], 0)):
            return tracker.run_backup()

    def fake_png(self, page, height, out):
        self.shots += 1
        with open(out, "wb") as f:
            f.write(b"png")
        return ""

    def test_backup_writes_the_view_once_and_commits_nothing_when_unchanged(self):
        self.shots = 0
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(tracker, "PHONE_IMAGE", True), \
                unittest.mock.patch.object(tracker, "phone_png", self.fake_png):
            remote, clone, git = self.clone(tmp)
            ok, msg = self.backup(tmp, clone)
            self.assertTrue(ok, msg)
            files = git("--git-dir", remote, "ls-tree", "-r", "--name-only", "HEAD").split()
            # the data files are under machines/<id>/ (only the safe settings file here, no session file); the image
            # lives on phone-view-m1, never in the data branch
            self.assertEqual(sorted(files), ["README.md", "machines/m1/README.md", "machines/m1/machine-settings.json"])
            self.assertEqual(git("--git-dir", remote, "ls-tree", "--name-only", "phone-view-m1").split(),
                             ["phone-view.png"])
            readme = git("--git-dir", remote, "show", "HEAD:machines/m1/README.md")
            self.assertIn("![The sessions page", readme)
            n = git("--git-dir", remote, "rev-list", "--count", "HEAD")
            ok, msg = self.backup(tmp, clone)
            self.assertEqual(msg, "backup: nothing changed, pushed")
            self.assertEqual(git("--git-dir", remote, "rev-list", "--count", "HEAD"), n)
            self.assertEqual(self.shots, 1)                      # Edge runs only when the page changed

    def test_a_failed_screenshot_still_backs_up_and_retries(self):
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(tracker, "PHONE_IMAGE", True):
            remote, clone, git = self.clone(tmp)
            with open(os.path.join(tmp, "session-events.jsonl"), "w") as f:
                f.write('{"a": 1}\n')
            with unittest.mock.patch.object(tracker, "phone_png", return_value="Edge took longer than 90 s"):
                ok, msg = self.backup(tmp, clone)
            self.assertTrue(ok, msg)
            self.assertIn("(phone view image skipped: Edge took longer than 90 s)", msg)
            self.assertIn("machines/m1/session-events.jsonl",
                          git("--git-dir", remote, "ls-tree", "-r", "--name-only", "HEAD"))
            # no image stored, so the next backup retries
            r = subprocess.run(["git", "-C", clone, "rev-parse", "-q", "--verify", "refs/tracker/phone-view"],
                               capture_output=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertNotIn("phone-view-m1", git("--git-dir", remote, "for-each-ref"))
            self.shots = 0
            with unittest.mock.patch.object(tracker, "phone_png", self.fake_png):
                self.backup(tmp, clone)
            self.assertEqual(self.shots, 1)
            ref = git("-C", clone, "rev-parse", "refs/tracker/phone-view")
            with open(os.path.join(tmp, "session-intent.jsonl"), "w") as f:
                f.write('{"b": 2}\n')
            with unittest.mock.patch.object(tracker, "phone_png", side_effect=PermissionError("[WinError 5] denied")), \
                    unittest.mock.patch.object(tracker, "phone_html", return_value=("<p>changed</p>", 100)), \
                    unittest.mock.patch.object(tracker, "phone_markdown", return_value=tracker.PHONE_MARK + "\nnew\n"):
                ok, msg = self.backup(tmp, clone)
            self.assertTrue(ok, msg)
            self.assertIn("(phone view image skipped: [WinError 5] denied)", msg)  # Edge cannot start:
            self.assertIn("new", git("--git-dir", remote, "show", "HEAD:machines/m1/README.md"))  # tables written
            self.assertEqual(git("-C", clone, "rev-parse", "refs/tracker/phone-view"), ref)  # the old image is kept
            with unittest.mock.patch.object(tracker, "write_phone_view", side_effect=RuntimeError("boom")):
                ok, msg = self.backup(tmp, clone)
            self.assertTrue(ok, msg)
            self.assertIn("(phone view skipped: boom)", msg)

    def test_a_readme_of_the_users_own_is_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote, clone, git = self.clone(tmp)
            with open(os.path.join(clone, "README.md"), "w") as f:
                f.write("my notes\n")
            ok, msg = self.backup(tmp, clone)
            self.assertTrue(ok, msg)
            self.assertEqual(msg.count("README.md was not written by claude-tracker"), 1)
            with open(os.path.join(clone, "README.md")) as f:
                self.assertEqual(f.read(), "my notes\n")
            self.assertTrue(os.path.isfile(os.path.join(clone, "machines", "m1", "README.md")))  # still written

    @unittest.skipUnless(os.name == "nt" and any(os.path.isfile(p) for p in tracker.EDGE), "needs Microsoft Edge")
    def test_real_edge_screenshot(self):
        page, h = tracker.phone_html(self.groups())
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "p.png")
            self.assertEqual(tracker.phone_png(page, h, out), "")
            with open(out, "rb") as f:
                head = f.read(24)
            self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(int.from_bytes(head[16:20], "big"), 2 * tracker.PHONE_W)  # twice the pixels


class Backup(unittest.TestCase):
    def git(self, *a):
        return subprocess.run(["git", *a], capture_output=True, text=True, check=True).stdout

    def test_copies_commits_pushes_and_skips_when_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, remote, clone = (os.path.join(tmp, n) for n in ("home", "remote.git", "clone"))
            os.makedirs(home)
            with open(os.path.join(home, "tracker-machine.json"), "w") as f:   # a backup needs the machine's id
                json.dump({"id": "m1"}, f)
            self.git("-c", "init.defaultBranch=main", "init", "-q", "--bare", remote)
            self.git("clone", "-q", remote, clone)
            self.git("-C", clone, "config", "user.email", "t@example.invalid")
            self.git("-C", clone, "config", "user.name", "t")
            with open(os.path.join(home, "session-events.jsonl"), "w") as f:
                f.write('{"a": 1}\n')
            env = {"TRACKER_HOME": home, "TRACKER_BACKUP": clone}
            with unittest.mock.patch.dict(os.environ, env):
                self.assertEqual(tracker.cmd_backup(), 0)
                self.assertEqual(self.git("--git-dir", remote, "show", "HEAD:machines/m1/session-events.jsonl"),
                                 '{"a": 1}\n')
                n = self.git("--git-dir", remote, "rev-list", "--count", "HEAD")
                self.assertEqual(tracker.cmd_backup(), 0)  # nothing changed: no new commit
                self.assertEqual(self.git("--git-dir", remote, "rev-list", "--count", "HEAD"), n)
                with open(os.path.join(home, "session-intent.jsonl"), "w") as f:
                    f.write('{"b": 2}\n')
                self.assertEqual(tracker.cmd_backup(), 0)
                self.assertIn("machines/m1/session-intent.jsonl",
                              self.git("--git-dir", remote, "ls-tree", "-r", "--name-only", "HEAD"))
            with open(os.path.join(home, "tracker.log"), encoding="utf-8") as f:
                self.assertIn("backup: nothing changed, pushed", f.read())

    def test_no_clone_is_logged_and_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": tmp, "TRACKER_BACKUP": os.path.join(tmp, "x")}):
                self.assertEqual(tracker.cmd_backup(), 1)
                self.assertEqual(tracker.last_backup()["ok_at"], "")
                self.assertTrue(tracker.last_backup()["last"].startswith("backup failed: no clone"))
            with open(os.path.join(tmp, "tracker.log"), encoding="utf-8") as f:
                self.assertIn("backup failed: no clone", f.read())

    def test_last_backup_reads_the_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "tracker.log"), "w", encoding="utf-8") as f:
                f.write("2026-12-01T13:00:01+08:00 backup: committed a, pushed\n"
                        "2026-12-01T14:00:00+08:00 hook error: x\n"
                        "2026-12-02T13:00:02+08:00 backup failed: push failed\n")
            with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": tmp}):
                self.assertEqual(tracker.last_backup(), {"ok_at": "2026-12-01T13:00:01+08:00",
                                                         "last_at": "2026-12-02T13:00:02+08:00",
                                                         "last": "backup failed: push failed", "set": False, "url": ""})
            with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": os.path.join(tmp, "none")}):
                self.assertEqual(tracker.last_backup(), {"ok_at": "", "last_at": "", "last": "", "set": False, "url": ""})


class Cost(unittest.TestCase):
    def test_a_session_split_by_clear_adds_its_parts_and_bad_files_are_skipped(self):
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": d}):
            with open(os.path.join(d, "session-events.jsonl"), "w") as f:
                for e in (start("a", 0), end("a", 5, reason="clear"), start("b", 5, source="clear"), end("b", 9),
                          start("c", 20, pid=5), end("c", 30, pid=5)):
                    f.write(json.dumps(e) + "\n")
            folder = os.path.join(d, "session-cost")
            os.makedirs(folder)
            for name, body in (("a.json", {"cost_usd": 1.25}), ("b.json", {"cost_usd": 0.5}),
                               ("c.json", {"cost_usd": "lots"}), ("x.json", [1])):
                with open(os.path.join(folder, name), "w") as f:
                    json.dump(body, f)
            with open(os.path.join(folder, "d.json"), "w") as f:
                f.write("{broken")
            with open(os.path.join(folder, "e.json"), "w") as f:
                f.write('{"cost_usd": Infinity}')  # Python reads it; the page's JSON could not carry it
            self.assertEqual(tracker.session_costs(folder, ["a", "b", "c", "d", "e", "x", "../a", "none"]),
                             {"a": 1.25, "b": 0.5})
            rows = {r["id"]: r for r in tracker.collect(show_all=True, wsl=False)[0]}
            self.assertEqual(rows["b"]["cost"], 1.75)  # a + b: the same window before and after /clear
            self.assertIsNone(rows["a"]["cost"])  # the hidden id left by /clear: counted on b only
            self.assertIsNone(rows["c"]["cost"])

    def test_an_id_resumed_after_clear_is_counted_on_its_own_row_only(self):
        ev = [start("a", 0), end("a", 5, reason="clear"), start("b", 5, source="clear"), end("b", 9),
              start("a", 20, pid=7, source="resume"), end("a", 30, pid=7)]
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": d}):
            with open(os.path.join(d, "session-events.jsonl"), "w") as f:
                f.write("".join(json.dumps(e) + "\n" for e in ev))
            os.makedirs(os.path.join(d, "session-cost"))
            for sid, v in (("a", 4.0), ("b", 0.5)):
                with open(os.path.join(d, "session-cost", sid + ".json"), "w") as f:
                    json.dump({"cost_usd": v}, f)
            rows = {r["id"]: r for r in tracker.collect(show_all=True, wsl=False)[0]}
            self.assertEqual((rows["a"]["cost"], rows["b"]["cost"]), (4.0, 0.5))
            # comments and pins follow the same rule: a's stay on a's own row, not also on b's
            self.assertEqual((rows["a"]["owned"], rows["b"]["prev"], rows["b"]["owned"]), ([], ["a"], []))

    def test_an_id_cleared_twice_is_counted_once_on_the_newest_row(self):
        ev = [start("a", 0), end("a", 5, reason="clear"), start("b", 5, source="clear"), end("b", 9),
              start("a", 20, pid=7, source="resume"), end("a", 30, reason="clear", pid=7),
              start("c", 30, pid=7, source="clear")]
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": d}):
            with open(os.path.join(d, "session-events.jsonl"), "w") as f:
                f.write("".join(json.dumps(e) + "\n" for e in ev))
            os.makedirs(os.path.join(d, "session-cost"))
            for sid, v in (("a", 4.0), ("b", 0.5), ("c", 1.0)):
                with open(os.path.join(d, "session-cost", sid + ".json"), "w") as f:
                    json.dump({"cost_usd": v}, f)
            rows = {r["id"]: r for r in tracker.collect(show_all=True, wsl=False)[0]}
            self.assertEqual((rows["b"]["cost"], rows["c"]["cost"]), (0.5, 5.0))  # 5.5 in all, as spent


class Wsl(unittest.TestCase):
    """A fake distro root in a temp folder stands in for \\\\wsl.localhost\\<distro>."""
    SID = "33333333-3333-3333-3333-333333333333"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.win = os.path.join(self.tmp.name, "win")
        self.root = os.path.join(self.tmp.name, "root")
        self.wh = os.path.join(self.root, "home", "u", ".claude")
        os.makedirs(os.path.join(self.wh, "sessions"))
        os.makedirs(self.win)
        os.makedirs(os.path.join(self.root, "home", "u", "proj"))
        with open(os.path.join(self.win, "tracker-wsl.json"), "w") as f:
            json.dump({"distro": "D", "user": "u", "root": self.root}, f)
        with open(os.path.join(self.wh, "session-events.jsonl"), "w") as f:
            f.write(json.dumps(start(self.SID, 0, pid=77, cwd="/home/u/proj")) + "\n")
        with open(os.path.join(self.wh, "sessions", "77.json"), "w") as f:
            json.dump({"pid": 77, "sessionId": self.SID, "cwd": "/home/u/proj", "startedAt": 1796392440084,
                       "procStart": "555", "kind": "interactive", "entrypoint": "cli", "status": "idle",
                       "name": "w"}, f)
        self.set_proc("claude", "555")
        with open(os.path.join(self.root, "home", "u", "proj", "HANDOFF.md"), "w") as f:
            f.write(f"Owner: {self.SID} (w)\n## Next steps\n1. do the thing\n")
        self.env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.win})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def set_proc(self, comm, start_ticks):
        d = os.path.join(self.root, "proc", "77")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "stat"), "w") as f:
            f.write(f"77 ({comm}) " + " ".join(["S"] + ["0"] * 18 + [start_ticks] + ["0"] * 5))

    def row(self, wsl=True):
        rows, _, _ = tracker.collect(show_all=True, wsl=wsl)
        return next((r for r in rows if r["id"] == self.SID), None)

    def test_windows_ignore_hides_a_wsl_session_from_the_page(self):
        self.assertIsNotNone(self.row())
        with open(os.path.join(self.win, "tracker-config.json"), "w") as f:
            json.dump({"ignore": ["~/proj"]}, f)
        self.assertIsNone(self.row())

    def test_running_wsl_session_with_handoff_and_resume(self):
        r = self.row()
        self.assertEqual((r["state"], r["host"], r["cwd"]), ("running", "wsl", "/home/u/proj"))
        self.assertEqual(r["handoff"]["next"], "do the thing")
        self.assertEqual(tracker.resume_cmd(r),
                         f'wsl -d D -u u --cd "/home/u/proj" -- bash -lic "claude --resume {self.SID}"')
        self.assertEqual(tracker.live_status()["sessions"][self.SID]["status"], "idle")

    def test_dead_or_reused_pid_is_not_running(self):
        self.set_proc("claude", "556")  # same pid, started at another time
        self.assertEqual(self.row()["state"], "crashed")
        self.set_proc("bash", "555")
        self.assertEqual(self.row()["state"], "crashed")
        os.remove(os.path.join(self.root, "proc", "77", "stat"))
        self.assertEqual(self.row()["state"], "crashed")
        self.assertEqual(tracker.live_status()["sessions"], {})

    def test_wsl_off_reads_nothing_there(self):
        self.assertIsNone(self.row(wsl=False))
        self.assertEqual(tracker.live_status(wsl=False)["sessions"], {})
        os.remove(os.path.join(self.win, "tracker-wsl.json"))
        self.assertIsNone(self.row())

    def test_asks_reads_the_wsl_transcript_only_with_wsl_on(self):
        tracker._ask_text.clear(); tracker._ask_files.clear()
        d = os.path.join(self.wh, "projects", "-home-u-proj")
        os.makedirs(d)
        with open(os.path.join(d, self.SID + ".jsonl"), "w") as f:
            f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Ship it?"}]}})
                    + "\n")
        self.assertEqual(tracker.live_status()["sessions"][self.SID]["asks"], "Ship it?")
        e = {"id": self.SID, "status": "idle", "host": "wsl"}
        tracker.mark_asks([e], None)                       # WSL box unticked: no WSL read
        self.assertEqual(e["asks"], "")

    def test_cost_comes_from_the_hosts_own_cost_folder(self):
        def save(folder, sid, v):
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, sid + ".json"), "w") as f:
                json.dump({"session_id": sid, "cost_usd": v, "at": "x"}, f)
        self.assertIsNone(self.row()["cost"])
        save(os.path.join(self.win, "session-cost"), self.SID, 9.0)  # same id on Windows: not this row's
        self.assertIsNone(self.row()["cost"])
        save(os.path.join(self.wh, "session-cost"), self.SID, 2.5)
        self.assertEqual(self.row()["cost"], 2.5)
        self.assertIsNone(self.row(wsl=False))

    def test_same_pid_on_windows_and_wsl_is_not_a_clear(self):
        s = fold([start("a", 0, pid=77), end("a", 5, reason="clear", pid=77),
                  dict(start("b", 5.05, pid=77, source="clear"), host="wsl")])
        self.assertFalse(s["a"]["hidden"])
        self.assertEqual(s["b"]["prev"], [])

    def test_setup_adds_the_hook_once_and_keeps_others(self):
        os.remove(os.path.join(self.win, "tracker-wsl.json"))
        settings = os.path.join(self.wh, "settings.json")
        with open(settings, "w") as f:
            json.dump({"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "other"}]}]}, "x": 1}, f)
        old_done = os.path.join(self.wh, "commands", "done.md")   # an earlier version's /done
        os.makedirs(os.path.dirname(old_done), exist_ok=True)
        with open(old_done, "w", encoding="utf-8") as f:
            f.write("old\n\n" + tracker.MARK + "\n")
        with unittest.mock.patch.dict(os.environ, {"TRACKER_WSL_ROOT": self.root}):
            for _ in range(2):
                with unittest.mock.patch("sys.stdout"):
                    self.assertEqual(tracker.cmd_wsl_setup(["D", "u"]), 0)
        with open(settings) as f:
            s = json.load(f)
        cmd = "/usr/bin/python3 -I -S /home/u/.claude/tracker/tracker.py hook"
        self.assertEqual([h["command"] for g in s["hooks"]["SessionStart"] for h in g["hooks"]], ["other", cmd])
        self.assertEqual([h["command"] for g in s["hooks"]["SessionEnd"] for h in g["hooks"]], [cmd])
        self.assertEqual(s["x"], 1)
        self.assertEqual(len([f for f in os.listdir(self.wh) if f.startswith("settings.json.bak-")]), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.wh, "tracker", "tracker.py")))
        self.assertEqual(tracker.wsl_config()["home"], self.wh)
        self.assertFalse(os.path.exists(old_done))
        for n in tracker.WSL_COMMANDS:
            with open(os.path.join(self.wh, "commands", n), encoding="utf-8") as f:
                text = f.read()
            self.assertNotIn("cc-sessions", text)
            self.assertNotIn("C:/", text)
            self.assertNotIn("{{", text)
        with open(os.path.join(self.wh, "commands", "park.md"), encoding="utf-8") as f:
            park = f.read()
        self.assertIn("!`/usr/bin/python3 -I -S /home/u/.claude/tracker/tracker.py mark park`", park)
        self.assertIn('wsl -d D -u u --cd "<folder>" -- bash -lic', park)
        with open(os.path.join(self.wh, "tracker", "session-rules.md"), encoding="utf-8") as f:
            self.assertNotIn("cc-sessions", f.read())

    @unittest.skipUnless(os.name == "nt", "the registry check is Windows only")
    def test_setup_never_looks_for_a_distro_windows_does_not_have(self):
        """Looking at the WSL share on a computer without WSL opens Windows' install window."""
        looked = []
        with unittest.mock.patch.dict(os.environ), \
                unittest.mock.patch.object(tracker, "wsl_registered", return_value=False), \
                unittest.mock.patch.object(tracker.os.path, "isdir", side_effect=lambda p: looked.append(p)), \
                unittest.mock.patch("sys.stdout", io.StringIO()) as out:
            os.environ.pop("TRACKER_WSL_ROOT", None)
            self.assertEqual(tracker.cmd_wsl_setup(["D", "u"]), 1)
        self.assertEqual(looked, [])
        self.assertIn("no WSL distribution named D", out.getvalue())

    def test_setup_keeps_a_users_own_command_file(self):
        os.makedirs(os.path.join(self.wh, "commands"))
        with open(os.path.join(self.wh, "commands", "park.md"), "w") as f:
            f.write("my own park")
        with unittest.mock.patch.dict(os.environ, {"TRACKER_WSL_ROOT": self.root}), unittest.mock.patch("sys.stdout"):
            self.assertEqual(tracker.cmd_wsl_setup(["D", "u"]), 0)
        baks = [f for f in os.listdir(os.path.join(self.wh, "commands")) if f.startswith("park.md.bak-")]
        self.assertEqual(len(baks), 1)
        with open(os.path.join(self.wh, "commands", baks[0])) as f:
            self.assertEqual(f.read(), "my own park")

    def test_setup_never_overwrites_an_unreadable_settings_file(self):
        settings = os.path.join(self.wh, "settings.json")
        with open(settings, "w") as f:
            f.write("{")
        with unittest.mock.patch.dict(os.environ, {"TRACKER_WSL_ROOT": self.root}), unittest.mock.patch("sys.stdout"):
            self.assertEqual(tracker.cmd_wsl_setup(["D", "u"]), 1)
            self.assertEqual(tracker.cmd_wsl_setup(["D", "u; rm"]), 2)
        with open(settings) as f:
            self.assertEqual(f.read(), "{")

    def test_setup_sets_no_hook_when_the_copy_fails(self):
        with unittest.mock.patch.dict(os.environ, {"TRACKER_WSL_ROOT": self.root}), unittest.mock.patch("sys.stdout"),                 unittest.mock.patch("shutil.copyfile", side_effect=PermissionError("denied")):
            self.assertEqual(tracker.cmd_wsl_setup(["D", "u"]), 1)
        self.assertFalse(os.path.exists(os.path.join(self.wh, "settings.json")))

    def test_setup_reads_a_settings_file_with_a_bom(self):
        settings = os.path.join(self.wh, "settings.json")
        with open(settings, "w", encoding="utf-8-sig") as f:
            json.dump({"x": 1}, f)
        with unittest.mock.patch.dict(os.environ, {"TRACKER_WSL_ROOT": self.root}), unittest.mock.patch("sys.stdout"):
            self.assertEqual(tracker.cmd_wsl_setup(["D", "u"]), 0)
        with open(settings, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["x"], 1)

    def test_backup_takes_the_wsl_files(self):
        remote, clone = os.path.join(self.tmp.name, "remote.git"), os.path.join(self.tmp.name, "clone")
        git = lambda *a: subprocess.run(["git", *a], capture_output=True, text=True, check=True).stdout
        git("-c", "init.defaultBranch=main", "init", "-q", "--bare", remote)   # a backup to an empty repo uses main
        git("clone", "-q", remote, clone)
        git("-C", clone, "config", "user.email", "t@example.invalid")
        git("-C", clone, "config", "user.name", "t")
        with open(os.path.join(self.win, "tracker-machine.json"), "w") as f:   # a backup needs the machine's id
            json.dump({"id": "m1"}, f)
        with unittest.mock.patch.dict(os.environ, {"TRACKER_BACKUP": clone}):
            ok, msg = tracker.run_backup()
        self.assertTrue(ok, msg)
        self.assertIn(self.SID, git("--git-dir", remote, "show", "HEAD:machines/m1/wsl/session-events.jsonl"))


class ReadRule(unittest.TestCase):
    def test_patterns(self):
        home = os.path.expanduser("~").replace("\\", "/")
        self.assertEqual(tracker.read_rule(home + "/.claude/tracker/r.md"), "~/.claude/tracker/r.md")
        self.assertEqual(tracker.read_rule("/home/alex/.claude/tracker/r.md"), "~/.claude/tracker/r.md")
        self.assertEqual(tracker.read_rule(r"D:\cfg\tracker\r.md"), "//d/cfg/tracker/r.md")


class ClaudeConfigDir(unittest.TestCase):
    def test_data_and_sessions_follow_claude_config_dir_but_not_the_backup_clone(self):
        env = {k: v for k, v in os.environ.items() if k not in ("TRACKER_HOME", "TRACKER_BACKUP")}
        env["CLAUDE_CONFIG_DIR"] = os.path.join("D:", os.sep, "cfg")
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(tracker.home(), env["CLAUDE_CONFIG_DIR"])
            self.assertEqual(tracker.path("sessions"), os.path.join(env["CLAUDE_CONFIG_DIR"], "sessions"))
            self.assertEqual(tracker.backup_dir(), os.path.join(os.path.expanduser("~"), ".claude", "tracker-backup"))


@unittest.skipIf(os.name == "nt", "Linux only")
class InstallOffWindows(unittest.TestCase):
    def test_install_refuses_and_points_to_wsl_setup(self):
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            self.assertEqual(tracker.cmd_install([]), 1)
        self.assertIn("wsl-setup <distro> <user>", out.getvalue())


@unittest.skipUnless(os.name == "nt", "install sets up Windows; on Linux it refuses (InstallOffWindows)")
class Install(unittest.TestCase):
    """tracker.py install: hooks and session commands for this Windows machine, filled in with the clone's path."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, ".claude")
        os.makedirs(self.home)
        p = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home, "CLAUDE_CONFIG_DIR": self.home})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def run_install(self, repo="C:/tools/claude-tracker"):
        with unittest.mock.patch.object(tracker, "_repo", return_value=repo), unittest.mock.patch("sys.stdout"):
            return tracker.cmd_install([])

    def read(self, *parts):
        with open(os.path.join(self.home, *parts), encoding="utf-8") as f:
            return f.read()

    def test_tells_the_update_that_it_ran(self):
        with unittest.mock.patch("tracker_update.installed") as told:
            self.assertEqual(self.run_install(), 0)
        told.assert_called_once_with("C:/tools/claude-tracker", 0)

    def test_writes_commands_rules_and_hooks_once(self):
        for _ in range(2):
            self.assertEqual(self.run_install(), 0)
        s = json.loads(self.read("settings.json"))
        for ev in ("SessionStart", "SessionEnd"):
            cmds = [h["command"] for g in s["hooks"][ev] for h in g["hooks"]]
            self.assertEqual(len(cmds), 1)
            self.assertTrue(cmds[0].endswith(" -I -S C:/tools/claude-tracker/tracker.py hook"), cmds[0])
        for n in tracker.COMMANDS:
            text = self.read("commands", n)
            self.assertNotIn("{{", text)
            self.assertNotIn("cc-sessions", text)
        park = self.read("commands", "park.md")
        self.assertIn("!`python C:/tools/claude-tracker/tracker.py mark park`", park)
        self.assertIn("Bash(python C:/tools/claude-tracker/tracker.py mark:*)", park)
        self.assertNotIn("tracker.py:*)", park)   # install, backup, dismiss still ask
        self.assertIn("allowed-tools: Read(~/", park)   # the rules file is read without a prompt
        self.assertIn('- Resume: cd "<folder>"; claude --resume "<session id>"', park)
        rules = self.read("tracker", "session-rules.md")
        self.assertIn("`python C:/tools/claude-tracker/tracker.py <args>`", rules)
        self.assertIn("## E. HANDOFF structure", rules)
        self.assertIn(self.home.replace("\\", "/") + "/tracker/session-rules.md", park)

    def test_a_tracker_hook_pointing_elsewhere_is_replaced_and_other_settings_kept(self):
        old = "C:/Python310/python.exe -I -S C:/old/place/tracker.py hook"
        other = {"type": "command", "command": "other"}
        with open(os.path.join(self.home, "settings.json"), "w") as f:
            json.dump({"hooks": {"SessionStart": [{"hooks": [other, {"type": "command", "command": old}]}]}, "x": 1}, f)
        self.assertEqual(self.run_install(), 0)
        s = json.loads(self.read("settings.json"))
        start = [h["command"] for g in s["hooks"]["SessionStart"] for h in g["hooks"]]
        self.assertEqual(start[0], "other")
        self.assertEqual(len(start), 2)
        self.assertTrue(start[1].endswith(" -I -S C:/tools/claude-tracker/tracker.py hook"), start[1])
        self.assertEqual(len(s["hooks"]["SessionEnd"]), 1)
        self.assertEqual(s["x"], 1)
        self.assertTrue(any(f.startswith("settings.json.bak-") for f in os.listdir(self.home)))

    def test_tracker_home_does_not_move_the_install(self):
        data = os.path.join(self.tmp.name, "data")
        os.makedirs(data)
        with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": data}):
            self.assertEqual(self.run_install(), 0)
        self.assertTrue(os.path.isfile(os.path.join(self.home, "settings.json")))
        self.assertFalse(os.path.exists(os.path.join(data, "settings.json")))
        self.assertFalse(os.path.exists(os.path.join(data, "commands")))

    def test_a_users_file_that_mentions_tracker_py_is_still_backed_up(self):
        os.makedirs(os.path.join(self.home, "commands"))
        with open(os.path.join(self.home, "commands", "park.md"), "w") as f:
            f.write("my own park, it runs python tracker.py list")
        self.assertEqual(self.run_install(), 0)
        self.assertEqual(len([f for f in os.listdir(os.path.join(self.home, "commands"))
                              if f.startswith("park.md.bak-")]), 1)
        self.assertEqual(self.run_install(), 0)   # its own file now: no second backup
        self.assertEqual(len([f for f in os.listdir(os.path.join(self.home, "commands"))
                              if f.startswith("park.md.bak-")]), 1)

    def test_a_users_own_command_file_is_backed_up(self):
        os.makedirs(os.path.join(self.home, "commands"))
        with open(os.path.join(self.home, "commands", "park.md"), "w") as f:
            f.write("my own park")
        self.assertEqual(self.run_install(), 0)
        baks = [f for f in os.listdir(os.path.join(self.home, "commands")) if f.startswith("park.md.bak-")]
        self.assertEqual(len(baks), 1)

    def test_a_clone_path_with_a_space_is_refused(self):
        self.assertEqual(self.run_install("C:/My Tools/claude-tracker"), 1)
        self.assertFalse(os.path.exists(os.path.join(self.home, "settings.json")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "commands")))

    def test_an_unreadable_settings_file_is_never_overwritten(self):
        with open(os.path.join(self.home, "settings.json"), "w") as f:
            f.write("{")
        self.assertEqual(self.run_install(), 1)
        self.assertEqual(self.read("settings.json"), "{")


class SessionCommands(unittest.TestCase):
    """status, mark, intents and exclude: what the session commands run."""
    SID = "44444444-4444-4444-4444-444444444444"
    OTHER = "55555555-5555-5555-5555-555555555555"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(self.home, "projects", "p"))
        os.makedirs(self.repo)
        self.tr = os.path.join(self.home, "projects", "p", self.SID + ".jsonl")
        with open(self.tr, "w") as f:
            f.write(json.dumps({"cwd": self.repo, "timestamp": "2026-12-05T01:00:00Z"}) + "\n"
                    + json.dumps({"type": "custom-title", "customTitle": "Done - my work"}) + "\n")
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        with open(os.path.join(self.repo, "HANDOFF.md"), "w") as f:
            f.write(f"Owner: {self.SID} (my work)\n# x, branch main\n## Next steps\n1. a\n2. b\n## Open questions\n- none\n")
        with open(os.path.join(self.repo, "HANDOFF-other.md"), "w") as f:
            f.write(f"Owner: {self.OTHER} (theirs)\n## Next steps\n1. c\n")
        with open(os.path.join(self.repo, "LEARN.md"), "w") as f:
            f.write("# LEARN\n## one\n## two\n")
        with open(os.path.join(self.home, "session-intent.jsonl"), "w") as f:
            f.write(json.dumps(intent(self.OTHER, 0, "park")) + "\n")
        self.env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home, "CLAUDE_CODE_SESSION_ID": self.SID})
        self.env.start()
        self.cwd = os.getcwd()
        os.chdir(self.repo)

    def tearDown(self):
        os.chdir(self.cwd)
        self.env.stop()
        self.tmp.cleanup()

    def run_cmd(self, fn, *a):
        import io
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            self.assertEqual(fn(*a), 0)
        return out.getvalue()

    def test_status(self):
        s = json.loads(self.run_cmd(tracker.cmd_status))
        self.assertEqual(s["self"], {"id": self.SID, "name": "my work", "owner_line": f"Owner: {self.SID} (my work)",
                                     "own_file": f"HANDOFF-my-work-{self.SID[:8]}.md"})
        self.assertEqual(s["git"]["uncommitted"], 3)
        self.assertEqual(s["git"]["unpushed"], -1)
        h = {x["file"]: x for x in s["handoffs"]}
        self.assertEqual((h["HANDOFF.md"]["owner"], h["HANDOFF.md"]["next_steps"], h["HANDOFF.md"]["open_questions"],
                          h["HANDOFF.md"]["branch_line"]), ("self", 2, 0, "# x, branch main"))
        self.assertEqual((h["HANDOFF-other.md"]["owner"], h["HANDOFF-other.md"]["owner_name"]), ("other", "theirs"))
        self.assertTrue(h["HANDOFF-other.md"]["owner_last_mark"].startswith("park 2026-11-29"))
        self.assertEqual((s["learn"]["entries"], s["claude_md"]), (2, {"exists": False}))

    def test_mark_renames_and_records(self):
        out = self.run_cmd(tracker.cmd_mark, ["done"])
        self.assertTrue(out.startswith('Marked DONE. Session renamed to "Done - my work"'), out)
        with open(self.tr) as f:
            last = [json.loads(x) for x in f.read().splitlines()[-2:]]
        self.assertEqual([x.get("customTitle") or x.get("agentName") for x in last], ["Done - my work"] * 2)
        lines = self.run_cmd(tracker.cmd_intents).splitlines()
        self.assertEqual([json.loads(x)["session_id"] for x in lines], [self.SID, self.OTHER])
        self.assertEqual(json.loads(lines[0])["cwd"], self.repo)

    def test_mark_without_session_id_changes_nothing(self):
        with unittest.mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": ""}):
            self.assertTrue(self.run_cmd(tracker.cmd_mark, ["park"]).startswith("ERROR:"))
        self.assertEqual(len(tracker.read_jsonl(os.path.join(self.home, "session-intent.jsonl"))[0]), 1)

    def test_exclude(self):
        self.assertEqual(self.run_cmd(tracker.cmd_exclude, ["HANDOFF.md", "LEARN.md"]).strip(),
                         "OK: excluded HANDOFF.md, LEARN.md")
        self.assertEqual(self.run_cmd(tracker.cmd_exclude, ["HANDOFF.md"]).strip(), "OK: already excluded")
        wt = os.path.join(self.home, "wt")
        subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                        "--allow-empty", "-m", "x"], check=True)
        subprocess.run(["git", "-C", self.repo, "worktree", "add", "-q", wt], check=True)
        os.chdir(wt)
        self.assertEqual(self.run_cmd(tracker.cmd_exclude, ["W.md"]).strip(), "OK: excluded W.md")
        with open(os.path.join(wt, "W.md"), "w") as f:
            f.write("x")
        st = subprocess.run(["git", "status", "--porcelain"], cwd=wt, capture_output=True, text=True).stdout
        self.assertNotIn("W.md", st)   # git reads excludes from the common dir, not the worktree's
        os.chdir(self.repo)
        os.chdir(self.home)
        self.assertEqual(self.run_cmd(tracker.cmd_exclude, ["x"]).strip(), "SKIPPED: not a git repo")


class Handoff(unittest.TestCase):
    def test_reads_owner_next_step_and_pending(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "HANDOFF.md"), "w") as f:
                f.write("Owner: 0ae344dc-948c-4d83-b57e-e98ba41a88dd (x)\n# Handoff\n## Next steps\n"
                        "1. Do the first thing\n   detail\n2. Second\n## Open questions\n- Q1\n## 8. Other\n- no\n")
            with open(os.path.join(d, "handoff-other.md"), "w") as f:
                f.write("Owner: 11111111-1111-1111-1111-111111111111 (y)\n## Next steps\n1. x\n")
            h = tracker.handoff_for(d, ["0AE344DC-948c-4d83-b57e-e98ba41a88dd"])
            self.assertEqual((h["next"], h["pending"]), ("Do the first thing detail", 3))
            self.assertIsNone(tracker.handoff_for(d, ["22222222-2222-2222-2222-222222222222"]))

    def test_next_step_keeps_its_wrapped_lines(self):
        for body, want in (("1. List each call,\n   and which\n   to drop.\n2. Second\n", "List each call, and which to drop."),
                           ("- [ ] open a\n  box\n\n  a later paragraph\n", "open a box"),
                           ("1. Run it\n   - a sub-item\n     more of it\n", "Run it"),
                           ("1. Run it\n   ```\n   cmd\n   ```\n", "Run it"),
                           ("1. Run it\nplain text after the list\n", "Run it"),
                           ("1. Run it\n## Open questions\n", "Run it")):
            with tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, "HANDOFF.md"), "w", encoding="utf-8") as f:
                    f.write("Owner: 0ae344dc-948c-4d83-b57e-e98ba41a88dd (x)\n## Next steps\n" + body)
                h = tracker.handoff_for(d, ["0ae344dc-948c-4d83-b57e-e98ba41a88dd"])
                self.assertEqual(h["next"], want, body)

    def test_finished_items_are_not_pending_or_the_next_step(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "HANDOFF.md"), "w", encoding="utf-8") as f:
                f.write("Owner: 0ae344dc-948c-4d83-b57e-e98ba41a88dd (x)\n## Next steps\n"
                        "1. Done 2026-12-08: shipped\n2. **Done**: also\n3. Real work\n- [x] ticked\n- [ ] open box\n"
                        "- ~~dropped~~\n- ✅ checked\n- Donegal trip\n## Open questions\n- done: answered\n- Q1\n")
            h = tracker.handoff_for(d, ["0ae344dc-948c-4d83-b57e-e98ba41a88dd"])
            self.assertEqual((h["next"], h["pending"]), ("Real work", 4))  # Real work, open box, Donegal, Q1

    def test_finished_markers_details_and_done_subheadings(self):
        for line, done in (("- Done: z", True), ("- **[x]** b", True), ("- Ship (done)", True), ("- Ship ✅", True),
                           ("- Done - shipped", True), ("2. ~~old plan~~ new plan: run it", False),
                           ("- Done criteria for Y", False), ("- Done-ness check", False),
                           ("- Done by Friday, or slip?", False), ("- **Done** shipped X", True),
                           ("- __Done__ shipped", True), ("- *Done*: x", True), ("- Ship ✅️", True),
                           ("- Ship it ✓", True), ("- Ship it ☑", True), ("- Done (2026-12-08) x", True),
                           ("- Done 2 of 5, finish rest", False), ("- Done 3/7 migrations", False),
                           ("- Done (partly): x", False), ("- **Donegal** trip", False)):
            self.assertEqual(tracker.is_done(line), done, line)
        lines = ["## Next steps", "1. Done 2026-12-07: shipped X", "   - verified by test_a", "   - PR #5 merged",
                 "2. [ ] write tests", "   - detail of an open step", "### Done", "- finished thing",
                 "## Open questions", "- Q"]
        self.assertEqual(tracker.section_items(lines, "next step"), ["2. [ ] write tests", "   - detail of an open step"])
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "HANDOFF.md"), "w", encoding="utf-8") as f:
                f.write("Owner: 0ae344dc-948c-4d83-b57e-e98ba41a88dd (x)\n" + "\n".join(lines) + "\n")
            h = tracker.handoff_for(d, ["0ae344dc-948c-4d83-b57e-e98ba41a88dd"])
            self.assertEqual((h["next"], h["pending"]), ("write tests", 3))  # the box is not shown
        odd = ["## Next steps", "### Not done yet", "1. Real work", "### Done", "- old",
               "### Phase 2 (after X is done)", "- later", "  - Done: a", "\t- detail", "- [ ]", "- b"]
        self.assertEqual(tracker.section_items(odd, "next step"), ["1. Real work", "- later", "- b"])


class Live(unittest.TestCase):
    MS = int(T0.timestamp() * 1000)

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        os.mkdir(os.path.join(self.dir.name, "sessions"))
        old = os.environ.get("TRACKER_HOME")
        os.environ["TRACKER_HOME"] = self.dir.name
        self.addCleanup(lambda: os.environ.pop("TRACKER_HOME") if old is None
                        else os.environ.__setitem__("TRACKER_HOME", old))
        tracker._last_good, tracker._alias = {}, {}
        tracker._last_good_by.clear()

    def put(self, pid, text=None, **kw):
        d = {"pid": pid, "sessionId": f"s{pid}", "cwd": "C:/p", "name": f"n{pid}", "kind": "interactive",
             "entrypoint": "cli", "startedAt": self.MS, "statusUpdatedAt": self.MS, **kw}
        with open(os.path.join(self.dir.name, "sessions", f"{pid}.json"), "w") as f:
            f.write(json.dumps(d) if text is None else text)

    def status(self):
        return tracker.live_status(lambda p, t: True)

    def test_needs_you_is_waiting_interactive_sessions_only(self):
        self.put(1, status="waiting", waitingFor="approve Bash")
        self.put(2, status="idle")
        self.put(3, status="busy")
        self.put(4, status="waiting", kind="bg")                      # not an interactive session
        self.put(5, status="waiting", name="", cwd="C:/work/proj/")   # no name: the folder's name
        self.put(6, status="waiting", cwd="C:/skip/x")
        with open(os.path.join(self.dir.name, "tracker-config.json"), "w") as f:
            json.dump({"ignore": ["C:/skip"]}, f)
        got = tracker.needs_you(lambda p, t: True)
        self.assertEqual(set(got), {"s1", "s5"})
        self.assertEqual((got["s1"]["name"], got["s1"]["why"], got["s1"]["pid"], got["s1"]["host"]),
                         ("n1", "approve Bash", 1, ""))
        self.assertEqual((got["s5"]["name"], got["s5"]["why"]), ("proj", "waiting for you"))
        self.assertEqual(got["s1"]["since"], tracker.from_ms(self.MS))
        self.assertEqual(tracker.needs_you(lambda p, t: False), {})   # not running: nothing

    # ---- asks you (#14)

    def reply(self, sid, *lines, folder="C--p", tail=True):
        """A transcript for sid; each line a dict, or a str for raw text. tail: the metadata Claude Code writes
        after a reply (turn_duration and friends)."""
        d = os.path.join(self.dir.name, "projects", folder)
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, sid + ".jsonl")
        out = [x if isinstance(x, str) else json.dumps(x, separators=(",", ":")) for x in lines]
        if tail:
            out += [json.dumps({"type": "system", "subtype": "turn_duration"}, separators=(",", ":")),
                    json.dumps({"type": "last-prompt", "lastPrompt": "x?"}, separators=(",", ":"))]
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("\n".join(out) + "\n")
        return f

    @staticmethod
    def said(text, kind="text"):
        block = {"type": kind, kind: text} if kind != "tool_use" else {"type": "tool_use", "name": "Bash"}
        return {"type": "assistant", "message": {"role": "assistant", "content": [block]}}

    @staticmethod
    def typed(text):
        return {"type": "user", "message": {"role": "user", "content": text}}

    def config(self, **kw):
        with open(os.path.join(self.dir.name, "tracker-config.json"), "w") as f:
            json.dump(kw, f)

    def setup_asks(self):
        tracker._ask_text.clear()
        tracker._ask_files.clear()
        tracker._ask_logged.clear()

    def test_asks_default_rule_last_paragraph_ends_with_question(self):
        self.setup_asks()
        q = "Merged.\n\nShall I fast-forward local main and start /release-ready?"
        for pid, st, text in ((1, "idle", q), (2, "idle", "Done. Tests pass, nothing pending."),
                              (3, "busy", q), (4, "idle", "Which one?**"), (5, "waiting", q)):
            self.put(pid, status=st)
            self.reply(f"s{pid}", self.typed("go"), self.said("thinking", "thinking"), self.said(text))
        got = self.status()["sessions"]
        self.assertEqual({k: v["asks"] for k, v in got.items()},
                         {"s1": "Shall I fast-forward local main and start /release-ready?", "s2": "", "s3": "",
                          "s4": "Which one?**", "s5": ""})
        ny = tracker.needs_you(lambda p, t: True)
        self.assertEqual(set(ny), {"s1", "s4", "s5"})
        self.assertEqual(ny["s1"]["why"], "asks: Shall I fast-forward local main and start /release-ready?")
        self.assertEqual(ny["s1"]["episode"], "asks: Shall I fast-forward local main and start /release-ready?")
        self.assertIsNone(ny["s5"]["episode"])               # a permission prompt has none

    EXAMPLE = "The PR will say Refs #14 rather than closing it.\n\nMay I push the branch and open the PR?\n\nFiles changed:\n- commands/shared/create-issue-temp.md (new)\n\nNot done yet:\n- Push and PR: waiting for your yes."   # issue #26: the question is the 3rd paragraph from the end

    def test_ask_paragraphs_finds_a_question_above_a_trailing_list(self):
        pats = tracker.ask_patterns({})[0]
        for n in (1, 2):
            self.assertIsNone(tracker.asks_match(self.EXAMPLE, pats, n), n)
        self.assertEqual(tracker.asks_match(self.EXAMPLE, pats, 3),
                         (tracker.DEFAULT_ASK, "May I push the branch and open the PR?"))
        self.assertEqual(tracker.asks_match("Old?\n\nNew?\n\nlist", pats, 3)[1], "New?")   # newest wins
        self.assertEqual(tracker.last_paragraphs("a\n\nb\n\nc", 5), ["c", "b", "a"])
        # a fenced block with a blank line inside stays one paragraph: its "?" is code, not a question
        code = "Here is the query I ran:\n\n```sql\nSELECT * FROM t WHERE id = ?\n\nORDER BY id\n```"
        self.assertIsNone(tracker.asks_match(code, pats, 3))
        self.assertEqual(len(tracker.last_paragraphs(code, 5)), 2)
        # with n = 1 the split is the old one; ```inline``` at a line start is no fence
        odd = "```npm test``` first.\n\nShall I go?\n\nDone."
        self.assertEqual(tracker.last_paragraph(odd), "Done.")
        self.assertEqual(tracker.last_paragraphs(odd, 3), ["Done.", "Shall I go?", "```npm test``` first."])
        self.assertEqual(tracker.last_paragraph(code), "ORDER BY id\n```")

    def test_ask_paragraphs_setting_falls_back_to_1(self):
        for v in (0, 9, "x", True, 3.0, None):
            self.assertEqual(tracker.ask_paragraphs({"ask_paragraphs": v}), 1, v)
        self.assertEqual(tracker.ask_paragraphs({}), 1)
        self.assertEqual(tracker.ask_paragraphs({"ask_paragraphs": 3}), 3)

    def test_ask_paragraphs_change_needs_no_new_transcript_read(self):
        self.setup_asks()
        self.put(1, status="idle")
        self.reply("s1", self.said(self.EXAMPLE))
        self.assertEqual(self.status()["sessions"]["s1"]["asks"], "")
        with unittest.mock.patch.object(tracker, "last_reply", side_effect=AssertionError("read again")):
            self.config(ask_paragraphs=3)
            self.assertEqual(self.status()["sessions"]["s1"]["asks"], "May I push the branch and open the PR?")
            ny = tracker.needs_you(lambda p, t: True)
            self.assertEqual(ny["s1"]["episode"], "asks: May I push the branch and open the PR?")

    def test_asks_command_with_ask_paragraphs(self):
        self.setup_asks()
        self.config(ask_paragraphs=3)
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            self.assertEqual(tracker.main(["asks", "--test", self.EXAMPLE]), 0)
            self.assertEqual(tracker.main(["asks", "--test", "One.\n\nTwo.\n\nThree."]), 1)
            self.assertEqual(tracker.main(["asks", "--test", "Done, pushed."]), 1)
        self.assertIn("match: " + tracker.DEFAULT_ASK + " (paragraph: 'May I push the branch and open the PR?')",
                      out.getvalue())
        self.assertIn("no match (last 3 paragraphs: 'Three.' | 'Two.' | 'One.')", out.getvalue())
        self.assertIn("no match (last paragraph: 'Done, pushed.')", out.getvalue())
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):   # one whole code block tested: that is what is named
            self.assertEqual(tracker.main(["asks", "--test", "```sql\nSELECT 1\n\nORDER BY id\n```"]), 1)
        self.assertIn("no match (last paragraph: '```sql SELECT 1 ORDER BY id ```')", out.getvalue())

    def test_question_inside_a_closing_code_fence_does_not_count(self):
        pats = tracker.ask_patterns({})[0]
        self.assertIsNone(tracker.asks_match("The query:\n\n```sql\nSELECT * FROM t WHERE id = ?\n```", pats))
        self.assertTrue(tracker.asks_match("Merge it?**", pats))
        self.assertTrue(tracker.asks_match("Run `make`?", pats))

    def test_asks_question_only_in_earlier_text_does_not_count(self):
        self.setup_asks()
        self.put(1, status="idle")
        self.reply("s1", self.said("Is it right? Yes.\n\n```\nwhy?\n```\n\nAll done, merged."))
        self.assertEqual(self.status()["sessions"]["s1"]["asks"], "")

    def test_how_the_turn_ended(self):
        self.setup_asks()
        q = self.said("Go ahead?")
        cases = {
            "tool call after the text": ([q, self.said("", "tool_use")], ""),
            "user typed after it": ([q, self.typed("yes")], ""),
            "interrupted": ([q, self.typed("[Request interrupted by user]")], ""),
            "local command after it": ([q, self.typed("<command-name>/rename</command-name>"),
                                        self.typed("<local-command-stdout>ok</local-command-stdout>")], "Go ahead?"),
            "meta and sidechain lines": ([q, dict(self.typed("note"), isMeta=True),
                                          dict(self.said("Sub?"), isSidechain=True)], "Go ahead?"),
            "half-written last line": ([q, '{"type":"assistant","message":{"content":[{"type":"text","text":"Ok.'],
                                       "Go ahead?"),
            "no reply yet": ([self.typed("hi")], ""),
        }
        for name, (lines, want) in cases.items():
            with self.subTest(name):
                f = self.reply("s1", *lines, tail=not name.startswith("half"))
                self.assertEqual(tracker.last_paragraph(tracker.last_reply(f)), want)

    def test_custom_pattern_takes_effect_on_the_next_poll(self):
        self.setup_asks()
        self.put(1, status="idle")
        self.reply("s1", self.said("Report ready.\n\nQuestion: which site goes first"))
        self.assertEqual(self.status()["sessions"]["s1"]["asks"], "")            # default: no "?"
        self.config(ask_patterns=["^Question:", r"^Shall I\b"])
        self.assertEqual(self.status()["sessions"]["s1"]["asks"], "Question: which site goes first")
        self.config(ask_patterns=[])                                             # empty list: off
        self.assertEqual(self.status()["sessions"]["s1"]["asks"], "")

    def test_invalid_pattern_is_skipped_and_logged_once(self):
        self.setup_asks()
        self.put(1, status="idle")
        self.reply("s1", self.said("Q: deploy now"))
        self.config(ask_patterns=["(", 5, "^Q:"])
        with unittest.mock.patch.object(tracker, "log") as log:
            self.assertEqual(self.status()["sessions"]["s1"]["asks"], "Q: deploy now")
            self.status()
        self.assertEqual(len(log.call_args_list), 2)                           # "(" and 5, once each
        self.assertIn("ask_patterns: skipped (", log.call_args_list[0][0][0])
        pats, bad = tracker.ask_patterns({"ask_patterns": "^Q:"})              # not a list: default, named
        self.assertEqual([p for p, _ in pats], [tracker.DEFAULT_ASK])
        self.assertEqual(bad[0][0], "ask_patterns")

    def test_default_token_and_clear_alias_and_forgetting(self):
        self.setup_asks()
        self.config(ask_patterns=["default", "^Q:"])
        self.assertEqual([p for p, _ in tracker.ask_patterns()[0]], [tracker.DEFAULT_ASK, "^Q:"])
        self.put(1, status="idle")
        self.reply("s1", self.said("Shall I push?"))                     # before /clear
        self.reply("s1b", self.said("Pushed."))                          # after /clear, file still says s1
        tracker._alias = {"s1": "s1b"}
        self.assertEqual(self.status()["sessions"]["s1b"]["asks"], "")
        tracker._alias = {}
        self.assertEqual(self.status()["sessions"]["s1"]["asks"], "Shall I push?")
        self.assertIn(("", "s1"), tracker._ask_files)
        os.remove(os.path.join(self.dir.name, "sessions", "1.json"))    # ended
        self.status()
        self.assertEqual((tracker._ask_files, tracker._ask_text), ({}, {}))

    def test_huge_transcript_reads_only_its_end(self):
        self.setup_asks()
        big = json.dumps({"type": "attachment", "data": "x" * 300000})      # one line larger than a read piece
        f = self.reply("s1", self.said("Old question?"), *([big] * 15), self.said("New question?"), big)
        self.assertEqual(tracker.last_reply(f), "New question?")
        f = self.reply("s1", self.said("Old question?"), *([big] * 15))     # over ASK_MAX of metadata after it
        self.assertGreater(os.path.getsize(f), tracker.ASK_MAX)
        self.assertEqual(tracker.last_reply(f), "")                         # gave up: never reads it all

    def test_unchanged_transcript_is_not_read_again(self):
        self.setup_asks()
        self.put(1, status="idle")
        f = self.reply("s1", self.said("Ok?"))
        with unittest.mock.patch.object(tracker, "last_reply", wraps=tracker.last_reply) as lr:
            self.status()
            self.status()
            self.assertEqual(lr.call_count, 1)
            with open(f, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(self.typed("yes")) + "\n")
            self.assertEqual(self.status()["sessions"]["s1"]["asks"], "")
            self.assertEqual(lr.call_count, 2)

    def test_asks_command(self):
        self.setup_asks()
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            self.assertEqual(tracker.main(["asks", "--test", "Done.\n\nShall I push?"]), 0)
            self.assertEqual(tracker.main(["asks", "--test", "Done, pushed."]), 1)
            self.assertEqual(tracker.main(["asks", "--test"]), 2)
        self.assertIn("match: " + tracker.DEFAULT_ASK, out.getvalue())
        self.assertIn("no match (last paragraph: 'Done, pushed.')", out.getvalue())
        self.put(1, status="idle")
        self.reply("s1", self.said("Shall I push?"))
        out, real = io.StringIO(), tracker.live_sessions
        with unittest.mock.patch("sys.stdout", out), \
                unittest.mock.patch.object(tracker, "live_sessions", lambda wsl=None: real(lambda p, t: True, wsl)):
            tracker.main(["asks"])
        self.assertIn("asks  n1: Shall I push?", out.getvalue())

    def test_waiting_and_exact_keys(self):
        self.put(1, status="waiting", waitingFor="permission prompt")
        self.put(2, status="idle", waitingFor="stale")
        st = self.status()
        self.assertEqual(set(st), {"available", "unknown", "sessions"})
        self.assertEqual(st["sessions"]["s1"]["waitingFor"], "permission prompt")
        self.assertEqual(set(st["sessions"]["s1"]), {"status", "waitingFor", "asks", "since"})
        self.assertEqual(st["sessions"]["s2"]["waitingFor"], "")

    def test_dead_reused_or_unverifiable_pid_is_ignored(self):
        self.put(1, status="idle")
        for v in (False, None):
            self.assertEqual(tracker.live_status(lambda p, t: v)["sessions"], {})
        seen = []
        tracker.live_sessions(lambda p, t: seen.append(t))
        self.assertEqual(seen, [T0])  # always checked against the file's own start time

    def test_no_status_unknown_status_and_availability(self):
        self.assertTrue(self.status()["available"])
        self.put(1)
        self.put(2, status="dancing")
        st = self.status()
        self.assertEqual((st["available"], st["unknown"]), (False, 2))
        self.assertIsNone(st["sessions"]["s2"]["status"])
        self.put(3, status="busy")
        self.assertTrue(self.status()["available"])

    def test_half_written_file_keeps_last_value_once(self):
        self.put(1, status="waiting", waitingFor="input needed")
        self.status()
        self.put(1, text='{"pid": 1, "sess')
        self.assertEqual(self.status()["sessions"]["s1"]["status"], "waiting")
        self.assertEqual(self.status()["sessions"], {})

    def test_bad_shapes_headless_and_ignored_are_skipped(self):
        with open(os.path.join(self.dir.name, "tracker-config.json"), "w") as f:
            json.dump({"ignore": ["claude-skills-eval-root-*"]}, f)
        self.put(1, text="[1]")
        self.put(2, startedAt="x")
        self.put(3, status="idle", entrypoint="sdk-cli")
        self.put(4, status="idle", kind="background")
        self.put(5, status="idle", cwd="C:/T/Claude-Skills-Eval-Root-1")
        self.assertEqual(self.status()["sessions"], {})

    def test_key_files_never_opened(self):
        self.put(1, status="idle")
        with open(os.path.join(self.dir.name, "sessions", "1.abc.key"), "w") as f:
            f.write("{}")
        real, opened = open, []

        def spy(f, *a, **k):
            opened.append(str(f))
            return real(f, *a, **k)
        tracker.open = spy
        try:
            self.status()
        finally:
            del tracker.open
        self.assertEqual([os.path.basename(f) for f in opened if not f.endswith(("tracker-wsl.json", "tracker-config.json"))], ["1.json"])

    def test_duplicate_id_newest_wins(self):
        self.put(1, sessionId="x", status="idle", startedAt=self.MS + 9000)
        self.put(2, sessionId="x", status="busy")
        self.assertEqual(self.status()["sessions"]["x"]["status"], "idle")

    def live(self):
        return tracker.live_sessions(lambda p, t: True)

    def test_session_without_start_event_gets_a_running_row(self):
        self.put(1, status="idle")
        s = fold([])
        tracker.merge_live(s, self.live())
        self.assertEqual((s["s1"]["state"], s["s1"]["name"], s["s1"]["cwd"], s["s1"]["start"]),
                         ("running", "n1", "C:/p", T0))

    def test_running_row_shows_the_title_bar_name(self):
        self.put(1, status="idle", name="Done - kept", nameSource="user")
        s = fold([], [intent("s1", 1, "park", name="kept", cwd="C:/p")])
        tracker.merge_live(s, self.live())
        self.assertEqual(s["s1"]["name"], "Done - kept")
        self.assertIn("kept", s["s1"]["names"])

    def test_live_beats_parked_and_keeps_name_and_folder(self):
        self.put(1, status="idle", cwd="C:/moved", name="other", nameSource="derived")
        s = fold([], [intent("s1", 1, "park", name="kept", cwd="C:/p")])
        tracker.merge_live(s, self.live())
        self.assertEqual((s["s1"]["state"], s["s1"]["name"], s["s1"]["cwd"]), ("running", "kept", "C:/p"))

    def test_old_id_after_clear_maps_to_the_new_row(self):
        self.put(100, sessionId="a", status="waiting", waitingFor="input needed")
        s = fold([start("a", 0), end("a", 5, reason="clear"), start("b", 5, source="clear")])
        tracker.merge_live(s, self.live())
        self.assertTrue(s["a"]["hidden"])
        self.assertEqual(list(self.status()["sessions"]), ["b"])


def publish(url, title, m, **kw):
    r = {"artifact_id": "x", "url": url, "title": title, "version": f"v{m}", "seq": 1, **kw}
    return json.dumps({"type": "user", "timestamp": f"2026-11-29T10:{m:02d}:00.000Z", "toolUseResult": r}) + "\n"


U1, U2 = "https://claude.ai/artifact/AAA111", "https://claude.ai/code/artifact/bbb222-bb22"


class Artifacts(unittest.TestCase):
    SID = "33333333-3333-3333-3333-333333333330"

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        old = os.environ.get("TRACKER_HOME")
        os.environ["TRACKER_HOME"] = self.dir.name
        self.addCleanup(lambda: os.environ.pop("TRACKER_HOME") if old is None
                        else os.environ.__setitem__("TRACKER_HOME", old))
        os.makedirs(os.path.join(self.dir.name, "projects", "C--p"))
        tracker._found.clear()
        tracker._artifacts.clear()
        self.f = os.path.join(self.dir.name, "projects", "C--p", self.SID + ".jsonl")

    def add(self, text, mode="a"):
        with open(self.f, mode, encoding="utf-8", newline="") as f:
            f.write(text)

    def titles(self):
        return [a["title"] for a in tracker.artifacts_of([(self.f, None)])]

    def test_newest_first_and_republish_updates_the_line(self):
        self.add(publish(U1, "one", 1) + publish(U2, "two", 2))
        self.assertEqual(self.titles(), ["two", "one"])
        self.add(publish(U1, "one again", 3))
        a = tracker.artifacts_of([(self.f, None)])
        self.assertEqual([(x["title"], x["version"]) for x in a], [("one again", "v3"), ("two", "v2")])
        self.assertEqual(set(a[0]), {"url", "title", "version", "at"})

    def test_only_publish_results_with_claude_ai_links(self):
        self.add(publish("https://evil.example/artifact/A", "x", 1) + publish("javascript:alert(1)", "x", 2)
                 + publish("https://claude.ai.evil.example/artifact/A", "x", 3)
                 + publish("https://claude.ai/artifact/A?x=1", "x", 4) + publish(U1, "no version", 5, version="")
                 + publish(["https://claude.ai/artifact/A"], "bad url type", 6)
                 + json.dumps({"toolUseResult": {"quickstart": {"artifact_id": 1, "t": U1}}}) + "\n"
                 + json.dumps({"toolUseResult": f'"artifact_id" {U1}'}) + "\n"
                 + '{"toolUseResult": "artifact_id" claude.ai/ broken\n')
        self.assertEqual(self.titles(), [])
        self.add(publish(U1, "<b>ok</b>", 9))
        self.assertEqual(self.titles(), ["<b>ok</b>"])

    def mcp(self, tool_json, m, link=True):
        """A result line of the claude-artifacts MCP server: JSON in the first text block, the link in mcpMeta
        only for a publish or edit."""
        meta = {"_meta": {"io.modelcontextprotocol/serverInfo": {"name": "artifacts"}}}
        if link:
            meta.update(url=tool_json.get("url"), title=tool_json.get("title"))
        return json.dumps({"type": "user", "timestamp": f"2026-11-29T11:{m:02d}:00.000Z", "mcpMeta": meta,
                           "toolUseResult": [{"type": "text", "text": json.dumps(tool_json)},
                                             {"type": "text", "text": "Once this session's watch connects..."}]}) + "\n"

    def test_mcp_publish_counts_a_read_does_not_and_a_delete_removes(self):
        pub = lambda url, title, v, slug: {"slug": slug, "title": title, "url": url, "version": v, "history": [v]}
        self.add(self.mcp(pub(U1, "task list", "1-a", "s1"), 1)                              # publish_files
                 + self.mcp(pub(U1, "task list v2", "2-b", "s1") | {"appliedOver": "1-a"}, 2)  # edit_version
                 + self.mcp(pub(U2, "demo", "1-c", "s2"), 3)
                 + self.mcp({"slug": "s9", "title": "someone's", "url": "https://claude.ai/artifact/CCC",
                             "version": "9", "owned_by_user": False}, 4, link=False))         # read_artifact
        a = tracker.artifacts_of([(self.f, None)])
        self.assertEqual([(x["title"], x["version"]) for x in a], [("demo", "1-c"), ("task list v2", "2-b")])
        self.assertEqual(set(a[0]), {"url", "title", "version", "at"})
        self.add(self.mcp({"deleted": True, "slug": "s2"}, 5, link=False))                 # delete_artifact
        self.assertEqual(self.titles(), ["task list v2"])

    def test_deeply_nested_tool_output_does_not_break_the_page(self):
        deep = "[" * 5000 + "]" * 5000
        self.add(json.dumps({"type": "user", "mcpMeta": {"url": U1}, "toolUseResult": [{"type": "text", "text": deep}]})
                 + "\n" + '{"toolUseResult": 1, "mcpMeta": ' + deep + "}\n" + publish(U1, "ok", 3))
        self.assertEqual(self.titles(), ["ok"])                       # no RecursionError out of artifacts_of

    def test_structured_content_form_and_create_from_type(self):
        sc = {"slug": "s3", "title": "from a type", "url": U2, "version": "1-x"}
        line = json.dumps({"type": "user", "timestamp": "2026-11-29T12:00:00.000Z",
                           "mcpMeta": {"url": U2, "structuredContent": sc}, "toolUseResult": json.dumps(sc)}) + "\n"
        self.add(line)
        self.assertEqual(self.titles(), ["from a type"])

    def test_a_delete_reaches_other_transcripts_and_built_in_publishes(self):
        other = os.path.join(self.dir.name, "projects", "C--p", "earlier.jsonl")
        with open(other, "w", encoding="utf-8") as f:                        # the ID before /clear
            f.write(publish(U1, "built-in page", 1, artifact_id="aaaa-1111")
                    + self.mcp({"slug": "s2", "title": "mcp page", "url": U2, "version": "1"}, 2))
        self.add(self.mcp({"deleted": True, "slug": "aaaa-1111"}, 3, link=False)
                 + self.mcp({"deleted": True, "slug": "s2"}, 4, link=False))
        self.assertEqual(tracker.artifacts_of([(self.f, None), (other, None)]), [])
        self.assertEqual([a["title"] for a in tracker.artifacts_of([(other, None)])], ["mcp page", "built-in page"])

    def test_partial_last_line_is_read_once_complete(self):
        line = publish(U1, "one", 1)
        self.add(line[:40])
        self.assertEqual(self.titles(), [])
        self.add(line[40:])
        self.assertEqual(self.titles(), ["one"])

    def test_shrunk_or_missing_file(self):
        self.add(publish(U1, "one", 1) + publish(U2, "two", 2))
        self.titles()
        self.add(publish(U2, "new", 3), mode="w")
        self.assertEqual(self.titles(), ["new"])
        os.remove(self.f)
        self.assertEqual(self.titles(), [])

    def test_only_added_bytes_are_read(self):
        self.add(publish(U1, "one", 1) + " " * 5000 + "\n")
        self.titles()
        with open(self.f, "r+b") as f:  # change the part already read; a full reread would lose it
            f.write(b" " * 20)
        self.add(publish(U2, "two", 2))
        self.assertEqual(self.titles(), ["two", "one"])

    def test_earlier_ids_after_clear_are_merged(self):
        g = self.f + "2"
        with open(g, "w") as f:
            f.write(publish(U1, "older", 1))
        self.add(publish(U1, "newer", 5) + publish(U2, "two", 2))
        self.assertEqual([a["title"] for a in tracker.artifacts_of([(g, None), (self.f, None)])], ["newer", "two"])

    def test_rewritten_and_regrown_file_is_read_again(self):
        self.add(publish(U1, "one", 1))
        self.titles()
        self.add(publish(U2, "a much longer title than the first", 2) + publish(U2, "new", 3), mode="w")
        self.assertEqual(self.titles(), ["new"])

    def test_rewritten_file_of_the_same_size_is_read_again(self):
        self.add(publish(U1, "one", 1))
        self.titles()
        self.add(publish(U1, "two", 1), mode="w")
        os.utime(self.f, (1, 1))
        self.assertEqual(self.titles(), ["two"])

    def test_locked_file_keeps_the_links_already_read(self):
        self.add(publish(U1, "one", 1))
        self.titles()
        self.add(publish(U2, "two", 2))

        def locked(*a, **kw):
            raise PermissionError("locked")
        tracker.open = locked
        try:
            self.assertEqual(self.titles(), ["one"])
        finally:
            del tracker.open
        self.assertEqual(self.titles(), ["two", "one"])

    def test_publishes_after_the_cut_belong_to_the_resumed_session(self):
        self.add(publish(U1, "one", 1) + publish(U1, "one again", 8) + publish(U2, "later", 9))
        cut = dt.datetime(2026, 11, 29, 10, 5, tzinfo=dt.timezone.utc)
        self.assertEqual([a["title"] for a in tracker.artifacts_of([(self.f, cut)])], ["one"])
        self.assertEqual(self.titles(), ["later", "one again"])

    def test_sources_use_recorded_paths_and_cut_at_the_resume(self):
        g = os.path.join(self.dir.name, "elsewhere.jsonl")
        open(g, "w").close()
        ev = [dict(start("a", 0), transcript=g), end("a", 5, reason="clear"),
              dict(start("b", 5, source="clear"), transcript=self.f)]
        self.add("{}\n")
        s = fold(ev)
        self.assertEqual(tracker.artifact_sources(s, s["b"]), [(self.f, None), (g, None)])
        s = fold(ev + [dict(start("a", 20, pid=7, source="resume"), transcript=g)])
        self.assertEqual(tracker.artifact_sources(s, s["b"]), [(self.f, None), (g, T0 + dt.timedelta(minutes=20))])
        self.assertEqual(tracker.artifact_sources(s, s["a"]), [(g, None)])

    def test_malformed_session_id_finds_nothing(self):
        for bad in (5, ["x"], {"a": 1}, None, True):
            self.assertEqual(tracker.transcript_of(bad, ""), "")

    def test_search_result_is_remembered(self):
        calls, real = [], tracker.glob.glob
        # only this session's searches count: a page thread left by another test may search for its own rows
        tracker.glob.glob = lambda *a: (self.SID in str(a) and calls.append(a)) or real(*a)
        try:
            for _ in range(3):
                self.assertEqual(tracker.transcript_of(self.SID, ""), "")
            self.assertEqual(len(calls), 1)
            self.add("{}\n")
            tracker._found[self.SID] = ("", tracker.time.monotonic() - 301)
            for _ in range(3):
                self.assertNotEqual(tracker.transcript_of(self.SID, ""), "")
            self.assertEqual(len(calls), 2)
            os.remove(self.f)
            self.assertEqual(tracker.transcript_of(self.SID, ""), "")
        finally:
            tracker.glob.glob = real

    def test_transcript_found_by_id_or_path(self):
        self.add("{}\n")
        self.assertEqual(os.path.normcase(tracker.transcript_of(self.SID, "")), os.path.normcase(self.f))
        self.assertEqual(tracker.transcript_of("x", self.f), self.f)
        self.assertEqual(tracker.transcript_of("*", ""), "")
        self.assertEqual(tracker.transcript_of(self.SID.replace("0", "1"), "C:/gone.jsonl"), "")


class EndToEnd(unittest.TestCase):
    def test_list_dismiss_and_legacy(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, TRACKER_HOME=d)
            with open(os.path.join(d, "session-events.jsonl"), "w") as f:
                f.write(json.dumps(start("aaaa1111", 0, cwd=d)) + "\n" + json.dumps(end("aaaa1111", 5)) + "\n")
            with open(os.path.join(d, "tracker-legacy.json"), "w") as f:
                json.dump([{"name": "Old one", "cwd": r"C:\old", "resume": 'claude --resume "Old one"'}], f)
            run = lambda *a: subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), *a], env=env,
                                            capture_output=True, text=True, encoding="utf-8")
            out = run("list").stdout
            self.assertIn("NOT PARKED (ended without /park or /close) (1)", out)
            self.assertIn("OLD NOTION ROWS (1)", out)
            self.assertEqual(run("dismiss", "aaaa").returncode, 0)
            self.assertEqual(run("dismiss", "Old", "one").returncode, 0)
            out = run("list").stdout
            self.assertIn("NOT PARKED (ended without /park or /close) (0)", out)
            self.assertNotIn("OLD NOTION ROWS", out)
            self.assertIn("1 done hidden", out)


if __name__ == "__main__":
    unittest.main()
