"""A session you hid never leaves this computer: every way out, under every failure of the marks files.

Real session files in temp folders (a Windows profile and a WSL home), real tracker code; only WSL's settings, the
screenshot and the clock of the page are made up. The check is always on what leaves, never on a helper's answer."""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import contextlib
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tracker
import tracker_backup
import tracker_history
import tracker_snapshot as ts
import tracker_switch
import tracker_web as web

NOW = dt.datetime.now().astimezone()
OTHER = "b" * 32   # the computer the moved-out sessions wait for


def at(minutes):
    return (NOW - dt.timedelta(minutes=300 - minutes)).isoformat(timespec="seconds")


class WaysOut(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "win")
        self.root = os.path.join(self.tmp, "linux")
        self.wsl = os.path.join(self.root, "home", "u", ".claude")
        os.makedirs(self.home)
        os.makedirs(self.wsl)
        for p in (unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home}),
                  unittest.mock.patch.object(tracker, "PHONE_IMAGE", True)):
            p.start()
            self.addCleanup(p.stop)
        self.config(True)
        self.me = tracker.ensure_machine()["id"]
        moves = unittest.mock.patch.object(web, "MOVES", tracker_history.History())
        moves.start()
        self.addCleanup(moves.stop)
        kept = unittest.mock.patch.object(web, "_own_news", {})   # rows kept for /api/moves, from another test
        kept.start()
        self.addCleanup(kept.stop)
        seen = unittest.mock.patch.dict(web._all_seen, clear=True)   # a config that hid rows is remembered per run
        seen.start()
        self.addCleanup(seen.stop)
        web._push_wsl.clear()
        self.addCleanup(web._push_wsl.clear)
        self.addCleanup(web._page_wsl.__setitem__, 0, web._page_wsl[0])
        for name in ("_wsl_marks", "_wsl_bad", "_wsl_seen"):
            if hasattr(tracker, name):
                getattr(tracker, name)[:] = []
        self.session(self.home, "open-win", 1)
        self.session(self.home, "secret-win", 2)
        self.session(self.wsl, "open-wsl", 3)
        self.session(self.wsl, "secret-wsl", 4)

    def config(self, on):
        file = os.path.join(self.home, "tracker-wsl.json")
        if not on:
            return os.remove(file)
        with open(file, "w", encoding="utf-8") as f:
            json.dump({"distro": "d", "user": "u", "root": self.root}, f)

    def write(self, folder, name, *lines):
        with open(os.path.join(folder, name), "a", encoding="utf-8") as f:
            f.writelines((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in lines)

    def session(self, folder, sid, n):
        base = {"session_id": sid, "cwd": "/work" if folder == self.wsl else self.tmp}
        self.write(folder, "session-events.jsonl",
                   dict(base, at=at(n), event="start", source="startup", pid=n),
                   dict(base, at=at(n + 10), event="end", reason="prompt_input_exit", pid=n))
        self.write(folder, "session-intent.jsonl", dict(base, at=at(n + 9), intent="park", name="name-" + sid))
        if folder != self.wsl:
            self.moved_out(sid, n)

    def moved_out(self, sid, n):
        """sid was moved out to OTHER and waits there: what the reader of the synced folder would know."""
        offer = f"{n:032x}"
        web.MOVES.add([{"offer": offer, "parent": "", "generation": 1, "ids": [sid], "name": "name-" + sid,
                        "from": self.me, "from_label": "here", "to": OTHER, "to_label": "there", "at": at(100),
                        "accepted_by": "", "accepted_label": "", "accepted_at": "", "taken_back": False,
                        "taken_back_at": ""}])
        web.MOVES.outgoing = web.MOVES.outgoing + [{"offer": offer, "ids": [sid], "to": OTHER, "at": at(100)}]

    def hide(self, folder, sid, **more):
        self.write(folder, tracker.MARKS_FILE,
                   dict({"at": at(200), "id": "h-" + sid, "key": "session:" + sid, "mark": "hide", "on": True}, **more))

    # ---- the ways out: each returns the text that would leave
    def sent(self, page_open, keep=True, wsl=None):
        web._page_wsl[0] = time.time() if page_open else 0.0
        return json.dumps(ts.push_rows(web._push_snap({}, keep=keep, wsl=wsl), [], set()))

    def news(self):
        """The news of the waiting offers in a send, and what this computer as a hub would answer OTHER."""
        web._page_wsl[0] = time.time()
        doc = ts.make_doc(web._push_snap({}), {})[0]
        return json.dumps((doc or {}).get("moves", [])), json.dumps(web.own_offers(OTHER))

    def phone(self, png="no Edge", have="old", delete=""):
        """(README text, page given to the screenshot, delete_image calls)"""
        d = tempfile.mkdtemp(dir=self.tmp)
        pages = []

        def shot(page, height, out):
            pages.append(page)
            return png
        image = unittest.mock.patch.object(tracker_backup, "image_digest", side_effect=have) \
            if isinstance(have, Exception) else unittest.mock.patch.object(tracker_backup, "image_digest", return_value=have)
        with image, unittest.mock.patch.object(tracker, "phone_png", shot), \
                unittest.mock.patch.object(tracker_backup, "push_image", return_value=""), \
                unittest.mock.patch.object(tracker_backup, "delete_image", return_value=delete, create=True) as gone:
            _, self.note = tracker.write_phone_view(d, "m1", True)
        with open(os.path.join(d, "machines", "m1", "README.md"), encoding="utf-8") as f:
            return f.read(), "".join(pages), gone.call_count

    def leaves(self):
        """Everything that leaves, way by way. The closed page comes after the open one, as in real use."""
        text, page, _ = self.phone()
        ways = {"push, page open": self.sent(True), "push, page closed": self.sent(False),
                "own block on /all": self.sent(False, keep=False), "Claude's answers": self.sent(False, keep=False, wsl=True),
                "phone tables": text, "phone picture": page}
        ways["news of a move in a send"], ways["news this hub answers"] = self.news()   # last, as in real use
        return ways

    def check(self, secrets=("secret-win", "secret-wsl"), shown=()):
        for way, text in self.leaves().items():
            with self.subTest(way=way):
                for s in secrets:
                    self.assertNotIn(s, text)
                if way.startswith("news"):   # only Windows sessions are moved
                    for s in shown:
                        if s.endswith("-win"):
                            self.assertIn("name-" + s, text)
                    continue
                for s in shown:
                    if "wsl" not in s or way != "own block on /all":   # that one never reads WSL with the page closed
                        self.assertIn(s, text)

    # ---- the news of a move
    def test_a_session_hidden_after_it_was_moved_out_is_in_no_news(self):
        self.assertIn("secret-win", "".join(self.news()))
        self.hide(self.home, "secret-win")
        text = "".join(self.news())
        self.assertNotIn("secret-win", text)
        self.assertIn("open-win", text)

    def test_an_area_not_sent_to_hubs_is_in_no_news(self):
        self.write(self.home, "tracker-config.json", {"areas": [{"name": "private", "env": "windows",
                   "folders": [self.tmp]}], "exclude_areas": ["private"]})
        cfg = tracker.push_config()[0]
        doc = ts.make_doc(web._push_snap(cfg), cfg)[0]
        self.assertEqual((doc["rows"], "moves" in doc, web.own_offers(OTHER)), ([], False, []))

    def test_a_hub_not_yet_proven_gets_no_news(self):
        doc = ts.make_doc(web._push_snap({}), {})[0]
        self.assertIn("moves", doc)
        bare = web.tp._shape({"waiting": True}, doc, "x")[0]
        self.assertEqual((bare["rows"], "moves" in bare), ([], False))

    # ---- the conditions
    def test_all_is_well(self):
        self.check(secrets=(), shown=("open-win", "secret-win", "open-wsl", "secret-wsl"))
        self.hide(self.home, "secret-win")
        self.hide(self.wsl, "secret-wsl")
        self.check(shown=("open-win", "open-wsl"))

    def test_the_windows_marks_are_damaged(self):
        self.hide(self.home, "secret-win")
        self.write(self.home, tracker.MARKS_FILE, '{"at": "2026-')
        self.check(secrets=("open-win", "secret-win", "open-wsl", "secret-wsl"))

    def test_the_wsl_marks_are_damaged(self):
        self.hide(self.home, "secret-win")
        self.hide(self.wsl, "secret-wsl")
        self.write(self.wsl, tracker.MARKS_FILE, '{"at": "2026-')
        self.check(secrets=("secret-win", "open-wsl", "secret-wsl"), shown=("open-win",))

    def test_a_line_repaired_only_halfway(self):
        for folder, sid in ((self.home, "secret-win"), (self.wsl, "secret-wsl")):
            self.hide(folder, sid)
            self.write(folder, tracker.MARKS_FILE, {"at": at(201), "id": "x", "key": "session:" + sid, "mark": "hide"})
        self.check()
        for folder, sid in ((self.home, "secret-win"), (self.wsl, "secret-wsl")):
            with open(os.path.join(folder, tracker.MARKS_FILE), "w", encoding="utf-8") as f:
                f.write(json.dumps({"at": at(201), "id": "x", "key": "session:" + sid}))   # closed after the key
        self.check()

    def test_one_session_on_both_sides_hidden_in_wsl_only(self):
        self.session(self.home, "secret-wsl", 7)
        self.hide(self.wsl, "secret-wsl")
        self.check(secrets=("secret-wsl",), shown=("open-win",))
        self.write(self.wsl, tracker.MARKS_FILE, "broken")
        self.assertNotIn("secret-wsl", self.sent(True) + "".join(self.phone()[:2]))
        self.assertIn("no WSL sessions: line 2", self.note)

    def test_a_short_problem_with_the_windows_marks_keeps_the_wsl_rows(self):
        self.sent(True)
        self.write(self.home, tracker.MARKS_FILE, "half")
        self.assertEqual(self.sent(False), "[]")
        os.remove(os.path.join(self.home, tracker.MARKS_FILE))
        self.assertIn("open-wsl", self.sent(False))

    def test_a_wsl_hide_made_while_the_windows_marks_were_damaged(self):
        self.write(self.home, tracker.MARKS_FILE, "broken")
        self.hide(self.wsl, "secret-wsl")
        self.sent(True)
        os.remove(os.path.join(self.home, tracker.MARKS_FILE))
        self.assertNotIn("secret-wsl", self.sent(False))

    def test_wsl_is_off_for_a_moment_while_its_marks_are_opened(self):
        self.hide(self.wsl, "secret-wsl")
        real = tracker._marks_lines
        lines = lambda file, bad=None: [] if file.startswith(self.root) else real(file, bad)   # "not found"
        gone = unittest.mock.Mock(side_effect=FileNotFoundError("bad network path"))
        with unittest.mock.patch.object(tracker, "_marks_lines", lines), unittest.mock.patch.object(tracker.os, "stat", gone):
            missed = []
            tracker.read_marks(missed=missed)
        self.assertEqual(missed, ["wsl"])
        self.assertNotIn("secret-wsl", self.sent(False))

    def test_the_wsl_settings_cannot_be_read_for_a_moment(self):
        self.hide(self.wsl, "secret-wsl")
        for nth in range(1, 12):   # one read of the file fails, each one in turn
            real, calls = tracker.wsl_config, []

            def once():
                calls.append(1)
                return None if len(calls) == nth else real()
            with self.subTest(read=nth), unittest.mock.patch.object(tracker, "wsl_config", once):
                self.assertNotIn("secret-wsl", self.sent(True) + self.sent(False) + "".join(self.phone()[:2]))

    def test_a_profile_leaves_the_settings_after_its_rows_were_read(self):
        work = os.path.join(self.tmp, "work")
        os.makedirs(work)
        self.session(work, "secret-work", 6)
        self.hide(work, "secret-work")
        both = [{"dir": self.home, "label": "per", "home": True}, {"dir": work, "label": "work", "home": False}]
        now = [both]
        collect = tracker.collect

        def then_edit(*a, **k):
            got = collect(*a, **k)
            now[0] = [{"dir": self.home, "label": "", "home": True}]
            return got
        with unittest.mock.patch.object(tracker, "profiles", lambda cfg=None: (now[0], [])):
            self.assertNotIn("secret-work", self.sent(True))
            os.rename(work, work + "-drive-off")   # after its rows were read
            row = {"id": "secret-work", "profile": "work"}
            left, _, _, unsure = tracker.may_leave({"parked": [row]})
            self.assertEqual((left, unsure), ({"parked": []}, "wsl"))
            os.rename(work + "-drive-off", work)
            with unittest.mock.patch.object(tracker, "collect", then_edit):
                text = self.sent(True)
        self.assertNotIn("secret-work", text)

    def test_just_after_clear_before_the_new_id_has_a_start_line(self):
        self.write(self.home, "session-events.jsonl", {"session_id": "secret-run", "cwd": self.tmp, "at": at(100),
                                                       "event": "start", "source": "startup", "pid": 4242},
                   {"session_id": "secret-run", "cwd": self.tmp, "at": at(110), "event": "end",
                    "reason": "prompt_input_exit", "pid": 4242},
                   {"session_id": "secret-run", "cwd": self.tmp, "at": at(120), "event": "start", "source": "resume",
                    "pid": 4242})
        self.hide(self.home, "secret-run")
        live = {"secret-next": {"id": "secret-next", "pid": 4242, "cwd": self.tmp, "name": "name-secret-run", "derived": False,
                                "entrypoint": "cli", "started": NOW, "host": "", "dir": self.home, "status": "busy",
                                "waiting_for": "", "asks": False, "since": None}}
        with unittest.mock.patch.object(tracker, "live_sessions", return_value=live), \
                unittest.mock.patch.object(tracker, "live_status", return_value={}):
            self.assertIn("secret-next", json.dumps(web.snapshot(True, wsl=False)))   # this computer's page has it
            self.check(secrets=("secret-run", "secret-next"), shown=("open-win",))

    def test_the_wsl_marks_are_damaged_after_a_good_send(self):
        self.sent(True)
        self.hide(self.wsl, "secret-wsl")
        self.write(self.wsl, tracker.MARKS_FILE, "broken")
        self.sent(True)
        self.assertNotIn("secret-wsl", self.sent(False))

    def test_only_the_page_read_the_damaged_wsl_marks(self):
        self.sent(True)
        self.hide(self.wsl, "secret-wsl")
        self.write(self.wsl, tracker.MARKS_FILE, "broken")
        web.snapshot(True, wsl=True)
        self.assertNotIn("secret-wsl", self.sent(False))

    def test_wsl_stops_after_its_rows_were_read(self):
        self.hide(self.home, "secret-win")
        self.hide(self.wsl, "secret-wsl")
        collect = tracker.collect

        def then_stop(*a, **k):
            got = collect(*a, **k)
            if os.path.isdir(self.root):
                os.rename(self.root, self.root + "-off")
            return got

        def back():
            if not os.path.isdir(self.root):
                os.rename(self.root + "-off", self.root)
        ways = {"push": lambda: self.sent(True) + self.sent(False), "answers": lambda: self.sent(False, False, True),
                "phone": lambda: "".join(self.phone()[:2])}
        for way, run in ways.items():
            with self.subTest(way=way), unittest.mock.patch.object(tracker, "collect", then_stop):
                back()
                text = run()
                self.assertNotIn("secret", text)
                self.assertIn("open-win", text)

    def test_the_wsl_setup_is_removed_while_the_server_runs(self):
        self.hide(self.wsl, "secret-wsl")
        self.sent(True)
        self.config(False)
        self.assertNotIn("secret-wsl", self.sent(False))   # before the page is opened again
        self.sent(True)
        self.check(secrets=("secret-wsl",), shown=("open-win",))

    def test_a_hide_made_while_the_rows_are_read(self):
        collect = tracker.collect

        def then_hide(*a, **k):
            got = collect(*a, **k)
            self.hide(self.home, "secret-win")
            self.hide(self.wsl, "secret-wsl")
            return got
        for way, run in {"push": lambda: self.sent(True), "phone": lambda: "".join(self.phone()[:2])}.items():
            for folder in (self.home, self.wsl):
                with contextlib.suppress(FileNotFoundError):
                    os.remove(os.path.join(folder, tracker.MARKS_FILE))
            with self.subTest(way=way), unittest.mock.patch.object(tracker, "collect", then_hide):
                self.assertNotIn("secret", run())

    def test_the_wsl_clock_is_wrong(self):
        for stamp in ("2001-01-01T00:00:00Z", "2099-01-01T00:00:00Z"):
            with self.subTest(at=stamp):
                key = {"key": "session:secret-wsl", "mark": "hide"}
                web.set_marks({"set": [dict(key, on=True)]})
                web.set_marks({"set": [dict(key, on=False)]})
                self.hide(self.wsl, "secret-wsl", at=stamp, id="again-" + stamp)
                self.check(secrets=("secret-wsl",), shown=("open-win", "open-wsl"))

    def test_a_hidden_session_goes_on_after_clear_and_its_old_id_is_resumed(self):
        base = {"cwd": self.tmp}
        self.write(self.home, "session-events.jsonl",
                   dict(base, session_id="secret-old", at=at(20), event="start", source="startup", pid=77),
                   dict(base, session_id="secret-old", at=at(30), event="end", reason="clear", pid=77),
                   dict(base, session_id="secret-new", at=at(30), event="start", source="clear", pid=77),
                   dict(base, session_id="secret-new", at=at(40), event="end", reason="prompt_input_exit", pid=77),
                   dict(base, session_id="secret-old", at=at(50), event="start", source="resume", pid=78),
                   dict(base, session_id="secret-old", at=at(60), event="end", reason="prompt_input_exit", pid=78))
        for n, sid in ((58, "secret-old"), (39, "secret-new")):
            self.write(self.home, "session-intent.jsonl",
                       dict(base, session_id=sid, at=at(n), intent="park", name="name-" + sid))
        self.check(secrets=(), shown=("secret-old", "secret-new"))
        self.hide(self.home, "secret-old")
        self.check(secrets=("secret-old", "secret-new"), shown=("open-win",))

    # ---- the phone view already online
    def test_half_an_emoji_in_a_title_does_not_stop_the_phone_view(self):
        self.write(self.home, "session-intent.jsonl",
                   {"session_id": "open-win", "cwd": self.tmp, "at": at(150), "intent": "park", "name": "cut \ud83d"})
        self.assertIn("cut ?", self.phone(png="")[0])

    def test_a_phone_view_that_fails_takes_the_old_one_down(self):
        d = tempfile.mkdtemp(dir=self.tmp)
        own = os.path.join(d, "machines", "m1", "README.md")
        os.makedirs(os.path.dirname(own))
        with unittest.mock.patch.object(tracker_backup, "delete_image", return_value="") as gone:
            for hide in (False, True):
                with open(own, "w", encoding="utf-8") as f:
                    f.write("name-secret-win")
                if hide:
                    self.hide(self.home, "secret-win")
                files, note = tracker.withdraw_phone_view(d, "m1", True)
                with open(own, encoding="utf-8") as f:
                    self.assertEqual((bool(files), gone.call_count, "secret" in f.read()), (hide, int(hide), not hide))
            gone.return_value = "refused"
            self.assertIn("still there: refused", tracker.withdraw_phone_view(d, "m1", True)[1])

    def test_a_problem_with_the_index_keeps_this_machines_view(self):
        d = tempfile.mkdtemp(dir=self.tmp)
        os.makedirs(os.path.join(d, "README.md"))   # a folder: it cannot be opened
        with unittest.mock.patch.object(tracker_backup, "image_digest", return_value=""), \
                unittest.mock.patch.object(tracker, "phone_png", return_value="no Edge"):
            files, note = tracker.write_phone_view(d, "m1", True)
        self.assertEqual(files, ["machines/m1/README.md"])
        self.assertIn("index skipped", note)

    def test_the_old_picture_goes_when_no_new_one_replaces_it(self):
        failed = {"no Edge": {}, "unknown here": {"have": ""}, "remote unreadable": {"have": RuntimeError("image check failed: x")}}
        for name, how in failed.items():
            with self.subTest(name, hidden=False):
                self.assertEqual(self.phone(**how)[2], 0)
        self.hide(self.wsl, "secret-wsl")
        for name, how in failed.items():
            with self.subTest(name, hidden=True):
                text, _, deleted = self.phone(**how)
                self.assertEqual((deleted, "phone-view.png" in text), (1, False))
        self.assertEqual(self.phone(png="")[2], 0, "a new picture replaced it")
        self.assertIn("still there: refused", (self.phone(delete="refused"), self.note)[1])

    def test_the_old_picture_goes_when_wsl_is_off(self):
        self.hide(self.wsl, "secret-wsl")
        os.rename(self.root, self.root + "-off")
        self.assertEqual(self.phone()[2], 1)

    def test_delete_image_with_real_git(self):
        bare, clone = os.path.join(self.tmp, "bare"), os.path.join(self.tmp, "clone")
        run = lambda *a: subprocess.run(["git", *a], check=True, capture_output=True)
        run("init", "-q", "--bare", bare)
        run("clone", "-q", bare, clone)
        self.assertIsNone(tracker_backup.delete_image(clone, "m1"), "there was none")
        run("-C", clone, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "x")
        run("-C", clone, "push", "-q", "origin", "HEAD:refs/heads/" + tracker_backup.image_branch("m1"))
        self.assertEqual(tracker_backup.delete_image(clone, "m1"), "")
        self.assertIsNone(tracker_backup.delete_image(clone, "m1"))
        shutil.move(bare, bare + "-gone")
        self.assertIn("not deleted", tracker_backup.delete_image(clone, "m1"))

    # ---- moves between profiles: the session Claude Code makes from the copy has no hide of its own
    def switched(self, state="ready", hide=True, **record):
        """secret-src was copied to the profile "work" at minute 100 and Claude Code made secret-fork of it there at
        150. open-before was there already, open-other runs in another folder."""
        work = os.path.join(self.tmp, "work")
        os.makedirs(work)
        both = [{"dir": self.home, "label": "per", "home": True}, {"dir": work, "label": "work", "home": False}]
        p = unittest.mock.patch.object(tracker, "profiles", lambda cfg=None: (both, []))
        p.start()
        self.addCleanup(p.stop)
        self.session(self.home, "secret-src", 10)
        self.session(work, "open-before", 50)
        self.session(work, "secret-fork", 150)
        elsewhere = dict(session_id="open-other", cwd=os.path.join(self.tmp, "other"))
        self.write(work, "session-events.jsonl",
                   dict(elsewhere, at=at(160), event="start", source="startup", pid=160),
                   dict(elsewhere, at=at(170), event="end", reason="prompt_input_exit", pid=160))
        self.write(work, "session-intent.jsonl", dict(elsewhere, at=at(169), intent="park", name="name-open-other"))
        if hide:
            self.hide(self.home, "secret-src")
        self.record(state, **record)
        return work

    def record(self, state, **record):
        one = dict(key="k1", id="secret-src", ids=["secret-src"], hide_ids=["secret-src"], to="work", project=tracker.project_key(self.tmp),
                   cwd=self.tmp, name="n", raw="n", state=state, copied_at=at(100), copy="there", new_id="",
                   sha256="", size=0, before=["open-before"], carried=[], problems=[], memory=False, pressed=1)
        one.update({"from": "per", "from_dir": self.home, "to_dir": os.path.join(self.tmp, "work")}, **record)
        self.switches([one])

    def switches(self, records):
        with open(os.path.join(self.home, tracker.SWITCH_FILE), "w", encoding="utf-8") as f:
            f.write(records if isinstance(records, str) else json.dumps(dict(switches=records)))

    SHOWN = ("open-win", "open-wsl", "open-before", "open-other")
    SECRET = ("secret-win", "secret-src", "secret-fork")

    def test_hidden_while_the_copy_waits_to_be_resumed(self):
        self.switched()
        self.hide(self.home, "secret-win")
        self.check(secrets=self.SECRET, shown=self.SHOWN)
        self.assertNotIn("switched", "".join(self.leaves().values()))

    def test_the_new_session_is_found_but_its_hide_is_not_carried_yet(self):
        self.switched("done", new_id="secret-fork")
        self.check(secrets=("secret-src", "secret-fork"), shown=self.SHOWN)

    def test_stopped_or_refused_with_the_copy_still_there(self):
        work = self.switched("refused")
        talk = os.path.join(work, "projects", tracker.project_key(self.tmp))
        os.makedirs(talk)
        self.write(talk, "secret-src.jsonl", dict(type="user", cwd=self.tmp))
        for state in ("refused", "back"):
            with self.subTest(state=state):
                self.record(state)
                self.check(secrets=("secret-src", "secret-fork"), shown=self.SHOWN)
        self.record("back", copy="away")   # put away: what runs there now is not from the copy
        self.assertIn("secret-fork", self.sent(True))

    def test_nothing_is_held_back_for_a_move_whose_source_is_not_hidden(self):
        self.switched(hide=False)
        self.check(secrets=(), shown=self.SHOWN + ("secret-fork", "secret-src"))

    def test_the_new_session_known_only_from_its_status_file(self):
        work = self.switched()
        talk = os.path.join(work, "projects", tracker.project_key(self.tmp))
        os.makedirs(talk)
        self.write(talk, "secret-new.jsonl", dict(type="user", cwd=self.tmp))
        new = dict(id="secret-new", pid=4343, cwd=self.tmp, name="name-secret-new", derived=False, entrypoint="cli",
                   started=NOW, host="", dir=work, status="busy", waiting_for="", asks=False, since=None)
        with unittest.mock.patch.object(tracker, "live_sessions", return_value=dict([("secret-new", new)])), \
                unittest.mock.patch.object(tracker, "live_status", return_value=dict()):
            self.assertIn("secret-new", json.dumps(web.snapshot(True, wsl=False)))
            self.check(secrets=("secret-src", "secret-fork", "secret-new"), shown=("open-win",))

    def test_the_switches_file_is_damaged(self):
        self.switched()
        for text in ("half", '{"switches": [1]}', "[]"):
            with self.subTest(text=text):
                self.switches(text)
                # which rows came from a copy is not known: no row of a profile leaves, WSL's do
                self.check(secrets=("secret-src", "secret-fork", "open-win", "open-before"))
                self.assertIn("open-wsl", self.sent(True))

    def test_the_switches_file_cannot_be_read_and_nothing_is_hidden(self):
        self.switched(hide=False)
        self.switches("half")
        self.check(secrets=(), shown=("open-win", "open-wsl", "open-before", "secret-fork"))

    def test_the_switches_file_cannot_be_read_for_a_moment(self):
        self.switched()
        real = tracker.read_switches
        for nth in range(1, 21):   # one read fails, each one in turn
            calls = []

            def once():
                calls.append(1)
                return ([], "locked") if len(calls) == nth else real()
            with self.subTest(read=nth), unittest.mock.patch.object(tracker, "read_switches", once):
                text = self.sent(True) + self.sent(False) + "".join(self.phone()[:2]) + "".join(self.news())
                self.assertNotIn("secret-src", text)
                self.assertNotIn("secret-fork", text)

    def test_a_hide_made_while_the_rows_of_a_moved_session_are_read(self):
        self.switched(hide=False)
        collect = tracker.collect

        def then_hide(*a, **k):
            got = collect(*a, **k)
            self.hide(self.home, "secret-src")
            return got
        for way, run in (("push", lambda: self.sent(True)), ("phone", lambda: "".join(self.phone()[:2]))):
            with contextlib.suppress(FileNotFoundError):
                os.remove(os.path.join(self.home, tracker.MARKS_FILE))
            with self.subTest(way=way), unittest.mock.patch.object(tracker, "collect", then_hide):
                text = run()
                self.assertNotIn("secret-src", text)
                self.assertNotIn("secret-fork", text)
                self.assertIn("open-before", text)

    def test_a_second_session_made_from_one_copy(self):
        work = self.switched(hide=False)
        talk = os.path.join(work, "projects", tracker.project_key(self.tmp))
        os.makedirs(talk)
        self.write(talk, "secret-src.jsonl", dict(type="user", cwd=self.tmp))
        both = ("11111111-0000-4000-8000-000000000000", "22222222-0000-4000-8000-000000000000")
        for n, sid in zip((180, 190), both):
            self.session(work, sid, n)
            self.write(talk, sid + ".jsonl", dict(type="user", cwd=self.tmp, forkedFrom=dict(sessionId="secret-src")))
        switches = tracker_switch.Switches()
        switches.load()
        switches.step()
        if switches.reader:
            switches.reader.join(20)
        self.assertEqual(tracker.read_switches()[0][0]["state"], "done")
        self.check(secrets=(), shown=self.SHOWN + both)
        self.hide(self.home, "secret-src")   # after the move is done
        self.check(secrets=("secret-src",) + both, shown=self.SHOWN + ("secret-fork",))

    # ---- this computer's own page still works
    def test_the_page_keeps_what_it_can_read_and_says_so(self):
        self.hide(self.home, "secret-win")
        self.write(self.home, tracker.MARKS_FILE, "broken")
        snap = web.snapshot(True, wsl=True)
        self.assertEqual(snap["marks"]["hidden"], ["session:secret-win"])
        self.assertIn("line 2 of", snap["marks_problem"])
        self.assertTrue(web.set_marks({"set": [{"key": "session:secret-win", "mark": "hide", "on": False}]})[0])
        self.assertEqual(web.snapshot(True, wsl=True)["marks"]["hidden"], [])
        self.write(self.home, tracker.MARKS_FILE, {"at": at(1), "id": "c1", "key": "session:open-win", "comment": "PROJ-1"})
        web.take_comments()
        self.assertEqual([x["text"] for x in web.read_comments()["open-win"]], ["PROJ-1"])


if __name__ == "__main__":
    unittest.main()
