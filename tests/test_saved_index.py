"""The saved index (tracker-index.db): one test per row of the design's corner-case table that applies to the index,
the kept links and titles, the backup's text copy and the background first read. Everything runs in temporary folders
through TRACKER_HOME; the server tests use a free port. Run: python -m unittest discover -s tests"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import tracker  # noqa: E402
import tracker_index as ti  # noqa: E402
import tracker_snapshot as ts  # noqa: E402
import backup_fixtures as bf  # noqa: E402

SID = "55555555-5555-5555-5555-555555555550"
SID2 = "55555555-5555-5555-5555-555555555551"
U1, U2 = "https://claude.ai/artifact/AAA111", "https://claude.ai/artifact/BBB222"
SECRET = "CONVERSATIONTEXT"


def publish(url, title, m=1):
    r = {"artifact_id": url[-6:], "url": url, "title": title, "version": f"v{m}"}
    return json.dumps({"type": "user", "timestamp": f"2026-11-29T10:{m:02d}:00.000Z", "toolUseResult": r}) + "\n"


def title_line(name):
    return '{"type":"custom-title","customTitle":"%s"}\n' % name


def chat(text=SECRET, size=0):
    return json.dumps({"type": "assistant", "message": {"content": text + "x" * size}}) + "\n"


def write(file, text, mode="w"):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, mode, encoding="utf-8", newline="") as f:
        f.write(text)


def forget():
    """What a restart of the process forgets."""
    tracker._artifacts.clear()
    tracker._found.clear()


class Home(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.home = os.path.join(self.root, ".claude")
        os.makedirs(self.home)
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "TRACKER_BACKUP")}
        env.update(bf.IDENT, TRACKER_HOME=self.home, HOME=self.root, USERPROFILE=self.root)
        p = unittest.mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        forget()
        self.addCleanup(forget)
        self.addCleanup(tracker.index_close)
        self.addCleanup(tracker.reader_stop)
        self.db = os.path.join(self.home, ti.FILE)
        self.f = os.path.join(self.home, "projects", "C--p", SID + ".jsonl")

    def links(self, file=None, sid=SID):
        return [a["title"] for a in tracker.artifacts_of([tracker.Source(self.f if file is None else file, None, sid)])]

    def restart(self):
        tracker.index_close()
        forget()
        tracker.index_open()

    def rows(self, sql):
        db = sqlite3.connect(self.db)
        try:
            return db.execute(sql).fetchall()
        finally:
            db.close()


class Reading(Home):
    def setUp(self):
        super().setUp()
        write(self.f, chat() + title_line("named") + publish(U1, "one"))
        tracker.index_open()
        self.assertEqual(self.links(), ["one"])

    def test_a_restart_reads_nothing_that_was_read(self):
        self.restart()
        real = open

        def no_transcripts(file, *a, **k):
            self.assertFalse(str(file).endswith(".jsonl"), file)
            return real(file, *a, **k)
        with unittest.mock.patch("builtins.open", no_transcripts):
            self.assertEqual(self.links(), ["one"])
            self.assertEqual(tracker.transcript_title(self.f), "named")

    def test_a_restart_reads_only_new_bytes(self):
        pos = self.rows("SELECT position FROM transcript")[0][0]
        write(self.f, publish(U2, "two", 2), "a")
        self.restart()
        real = json.loads
        seen = []
        with unittest.mock.patch.object(tracker.json, "loads", lambda s, *a, **k: seen.append(s) or real(s, *a, **k)):
            self.assertEqual(self.links(), ["two", "one"])
        self.assertEqual(len([s for s in seen if b"AAA111" in s]), 0)
        self.assertGreater(self.rows("SELECT position FROM transcript")[0][0], pos)

    def test_no_conversation_text_is_saved(self):
        tracker.index_close()
        with open(self.db, "rb") as f:
            self.assertNotIn(SECRET.encode(), f.read())
        self.assertEqual(len(self.rows("SELECT tail_hash FROM transcript")[0][0]), 32)

    def test_a_shorter_or_rewritten_file_is_read_again(self):
        write(self.f, publish(U2, "two", 2))
        self.restart()
        self.assertEqual(self.links(), ["two"])
        self.assertEqual(tracker.transcript_title(self.f), "")
        self.restart()
        self.assertEqual(self.links(), ["two"])

    def test_a_moved_file_is_read_at_its_new_place(self):
        new = os.path.join(self.home, "projects", "D--q", SID + ".jsonl")
        os.makedirs(os.path.dirname(new))
        os.replace(self.f, new)
        write(new, publish(U2, "two", 2), "a")
        self.restart()
        self.assertEqual(tracker.transcript_of(SID, self.f, [os.path.join(self.home, "projects")]), new)
        self.assertEqual(self.links(new), ["two", "one"])

    def test_a_deleted_conversation_keeps_its_links_and_title(self):
        os.remove(self.f)
        self.restart()
        self.assertEqual(self.links(""), ["one"])          # transcript_of found nothing
        self.assertEqual(self.links(self.f), ["one"])      # deleted between the search and the read
        self.assertEqual(tracker.transcript_title(self.f), "named")
        self.restart()                                     # and again: nothing dropped it from the file
        self.assertEqual(self.links(""), ["one"])

    def test_an_unreachable_wsl_file_shows_the_saved_links(self):
        real = os.stat

        def gone(p, *a, **k):
            if str(p).endswith(".jsonl"):
                raise OSError(53, "network path not found")
            return real(p, *a, **k)
        self.restart()
        with unittest.mock.patch.object(tracker.os, "stat", gone):
            self.assertEqual(self.links(), ["one"])
            self.assertEqual(tracker.transcript_title(self.f), "named")

    def test_a_delete_marker_still_applies_to_a_deleted_conversation(self):
        marker = {"type": "user", "timestamp": "2026-11-29T11:00:00.000Z", "mcpMeta": {},
                  "toolUseResult": [{"type": "text", "text": json.dumps({"deleted": True, "slug": U1[-6:]})}]}
        write(self.f, json.dumps(marker) + "\n", "a")
        self.assertEqual(self.links(), [])
        os.remove(self.f)
        self.restart()
        self.assertEqual(self.links(""), [])

    def test_new_reading_rules_read_again_and_show_the_old_links_meanwhile(self):
        with unittest.mock.patch.object(tracker, "RULES_VERSION", 2), \
                unittest.mock.patch.object(tracker, "INLINE_MAX", 0):
            self.restart()
            tracker.reader_start()
            hold = threading.Event()
            real = tracker._read_transcript
            with unittest.mock.patch.object(tracker, "_read_transcript",
                                            lambda f, st: hold.wait(10) and real(f, st)):
                with tracker.deferring():
                    self.assertEqual(self.links(), ["one"])
                self.assertIsNone(tracker.reading_progress())   # old links show, so nothing to count
                hold.set()
            wait(lambda: self.rows("SELECT rules FROM transcript") == [(2,)])


def wait(until, seconds=10):
    end = time.time() + seconds
    while not until():
        if time.time() > end:
            raise AssertionError("timed out")
        time.sleep(0.02)


class File(Home):
    def setUp(self):
        super().setUp()
        write(self.f, publish(U1, "one"))

    def logged(self):
        try:
            with open(os.path.join(self.home, "tracker.log"), encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def backup_copy(self, sessions):
        write(os.path.join(self.home, ti.EXPORT), ti.export_text(sessions))

    def test_a_damaged_file_is_set_aside_rebuilt_and_refilled_and_you_are_told(self):
        write(self.db, "this is not a database, " * 100)
        self.backup_copy({SID2: {"title": "old", "links": [{"url": U2, "title": "kept", "version": "v", "at": "a"}]}})
        tracker.index_open()
        aside = [n for n in os.listdir(self.home) if n.startswith(ti.FILE + ".damaged-")]
        self.assertEqual(len(aside), 1)
        with open(os.path.join(self.home, aside[0])) as f:
            self.assertTrue(f.read().startswith("this is not"))
        self.assertIn("damaged", tracker.index_notice())
        self.assertIn("damaged", self.logged())
        self.assertEqual(self.links("", SID2), ["kept"])
        self.assertEqual(self.links(), ["one"])
        self.restart()
        self.assertEqual((self.links("", SID2), tracker.index_notice()), (["kept"], ""))

    def test_a_newer_file_is_left_untouched(self):
        db = sqlite3.connect(self.db)
        db.execute("PRAGMA user_version = 99")
        db.close()
        with open(self.db, "rb") as f:
            before = f.read()
        tracker.index_open()
        self.assertEqual(self.links(), ["one"])     # from memory
        tracker.index_close()
        with open(self.db, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertIn("newer tracker", self.logged())

    def test_an_older_file_is_upgraded_in_place(self):
        db = sqlite3.connect(self.db)
        db.execute("CREATE TABLE older (x)")
        db.execute("INSERT INTO older VALUES (1)")
        db.commit()
        db.close()
        tracker.index_open()
        self.assertEqual(self.links(), ["one"])
        self.assertEqual(self.rows("PRAGMA user_version"), [(ti.SCHEMA,)])
        self.assertEqual(self.rows("SELECT x FROM older"), [(1,)])

    def test_a_busy_file_is_not_set_aside_and_is_saved_later(self):
        tracker.index_open()
        other = sqlite3.connect(self.db, isolation_level=None)
        other.execute("BEGIN EXCLUSIVE")
        try:
            self.assertEqual(self.links(), ["one"])
            write(self.f, publish(U2, "two", 2), "a")
            self.assertEqual(self.links(), ["two", "one"])
        finally:
            other.execute("ROLLBACK")
            other.close()
        self.assertEqual([n for n in os.listdir(self.home) if "damaged" in n], [])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM artifact"), [(0,)])
        tracker.index_close()   # the retry
        self.assertEqual(self.rows("SELECT COUNT(*) FROM artifact"), [(2,)])

    def test_two_openers_keep_each_others_files(self):
        a, b = ti.Index(self.db), ti.Index(self.db)
        a.open()
        b.open()
        state = {"size": 1, "mtime": 1, "pos": 1, "tail_len": 0, "tail": b"", "rules": 1, "title": "t", "found": []}
        a.save("a.jsonl", state)
        b.save("b.jsonl", state)
        self.assertEqual(sorted(ti.Index(self.db).open()), ["a.jsonl", "b.jsonl"])

    def test_a_full_disk_works_from_memory_and_logs_once(self):
        tracker.index_open()
        full = sqlite3.OperationalError("database or disk is full")
        with unittest.mock.patch.object(ti.Index, "_write", side_effect=full):
            self.assertEqual(self.links(), ["one"])
            write(self.f, publish(U2, "two", 2), "a")
            self.assertEqual(self.links(), ["two", "one"])
        self.assertEqual(self.logged().count("disk is full"), 1)
        self.assertEqual([n for n in os.listdir(self.home) if "damaged" in n], [])

    def test_a_process_killed_while_saving_leaves_the_last_complete_save(self):
        tracker.index_open()
        self.links()
        tracker.index_close()
        code = ("import os, sqlite3, sys; db = sqlite3.connect(sys.argv[1]); db.execute('PRAGMA cache_size=1'); "
                "db.execute('DELETE FROM artifact'); db.execute('UPDATE transcript SET title = ?', ('x' * 100000,)); "
                "os._exit(1)")
        subprocess.run([sys.executable, "-c", code, self.db], timeout=60)
        forget()
        tracker.index_open()
        self.assertEqual(self.links(""), ["one"])

    def test_text_sqlite_cannot_hold_is_replaced_not_dropped(self):
        write(self.f, publish(U1, "bad \udcff title"))
        tracker.index_open()
        self.links()
        self.restart()
        self.assertEqual(self.links(""), ["bad ? title"])

    @unittest.skipUnless(os.name == "nt", "\\\\server\\share names a network folder on Windows only")
    def test_a_network_folder_is_not_used(self):
        self.assertTrue(ti.network_path("\\\\server\\share\\x.db"))
        self.assertIsNone(ti.Index("\\\\wsl.localhost\\x\\y\\tracker-index.db").open())

    def test_hooks_commands_and_read_only_openers_never_make_the_file(self):
        hook = json.dumps({"hook_event_name": "SessionStart", "session_id": SID, "cwd": self.root,
                           "source": "startup"})
        for args, data in ((["hook"], hook), (["list", "--all"], "")):
            r = subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), *args], input=data.encode(),
                               capture_output=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
        tracker.index_hydrate()
        self.assertIsNone(ti.Index(self.db, writable=False).open())
        self.assertFalse(os.path.exists(self.db))

    def test_a_single_file_copy_lists_a_session_whose_conversation_is_gone(self):
        copy = os.path.join(self.root, "copy", "tracker.py")
        os.makedirs(os.path.dirname(copy))
        shutil.copyfile(os.path.join(ROOT, "tracker.py"), copy)
        os.remove(self.f)
        other = os.path.join(os.path.dirname(self.f), SID2 + ".jsonl")
        write(other, chat())
        write(os.path.join(self.home, "session-events.jsonl"),
              event(SID, "start", self.root, transcript=self.f) + event(SID2, "start", self.root, transcript=other))
        r = subprocess.run([sys.executable, copy, "list", "--all"], capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_file_that_cannot_be_read_does_not_keep_the_reading_going(self):
        big = os.path.join(os.path.dirname(self.f), SID2 + ".jsonl")
        write(big, chat(size=tracker.INLINE_MAX))
        tracker.index_open()
        tracker.reader_start()
        with unittest.mock.patch.object(tracker, "_read_transcript", side_effect=PermissionError):
            with tracker.deferring():
                self.links(big, SID2)
            wait(lambda: tracker.reading_progress() is None)
            with tracker.deferring():
                self.links(big, SID2)
            self.assertIsNone(tracker.reading_progress())

    def test_the_hub_gets_the_same_fields_as_before(self):
        self.assertEqual(ts.FORMAT, 1)
        self.assertEqual(len(ts.KEEP), 22)
        row = {"kind": "session", "id": SID, "artifacts": []}
        snap = {"groups": {"running": [row]}, "areas": [], "reading": {"done": 0, "total": 1}, "index_note": "x"}
        doc, _, problem = ts.make_doc(snap, {}, info={"id": "m1"})
        self.assertEqual(problem, "")
        self.assertEqual(sorted(doc), ["format", "machine", "rows", "version"])


class Background(Home):
    def test_large_files_wait_for_the_reader_and_count_down(self):
        big = [os.path.join(self.home, "projects", "C--p", s + ".jsonl") for s in (SID, SID2)]
        for f in big:
            write(f, publish(U1, "one") + chat(size=tracker.INLINE_MAX))
        small = os.path.join(self.home, "projects", "C--p", "small.jsonl")
        write(small, publish(U2, "small") + title_line("s"))
        tracker.index_open()
        tracker.reader_start()
        hold = threading.Event()
        real = tracker._read_transcript

        def slow(f, st):
            if f != small:
                hold.wait(10)
            return real(f, st)
        with unittest.mock.patch.object(tracker, "_read_transcript", slow):
            with tracker.deferring():
                self.assertEqual(self.links(small), ["small"])   # small: at once
                for f in big:
                    self.assertEqual(self.links(f), [])          # large: not waited for
            self.assertEqual(tracker.reading_progress(), {"done": 0, "total": 2})
            hold.set()
            wait(lambda: tracker.reading_progress() is None)
        wait(lambda: self.rows("SELECT COUNT(*) FROM transcript") == [(3,)])
        self.restart()
        tracker.reader_start()
        with tracker.deferring():
            self.assertEqual([self.links(f) for f in big], [["one"], ["one"]])
        self.assertIsNone(tracker.reading_progress())

    def test_outside_a_list_build_everything_is_read_at_once(self):
        write(self.f, publish(U1, "one") + chat(size=tracker.INLINE_MAX))
        tracker.reader_start()
        self.assertEqual(self.links(), ["one"])

    def test_a_title_read_for_an_unlisted_row_is_not_saved(self):
        write(self.f, title_line("ignored"))
        tracker.index_open()
        self.assertEqual(tracker.transcript_title(self.f), "ignored")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM transcript"), [(0,)])


def event(sid, event, cwd, **kw):
    return json.dumps(dict({"at": "2026-11-29T10:00:00+08:00", "session_id": sid, "event": event, "cwd": cwd,
                            "source": "startup"}, **kw)) + "\n"


class Server(Home):
    """The real page server: the design's "when I do X, I see Y" lines 1 and 2."""

    def serve(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "tracker.py"), "serve", "--no-browser"],
                                env=dict(os.environ, TRACKER_PORT=str(port)), stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)

        def stop():
            proc.kill()
            proc.wait(10)
        self.addCleanup(stop)
        base = f"http://127.0.0.1:{port}"

        def up():
            try:
                return urllib.request.urlopen(base + "/ping", timeout=1)
            except OSError:
                return None
        wait(up, 20)
        return base, stop

    def sessions(self, base):
        with urllib.request.urlopen(base + "/api/sessions?wsl=0", timeout=30) as r:
            d = json.load(r)
        return d, {i["id"]: i for g in d["groups"].values() for i in g}

    def test_links_at_once_after_a_restart_and_after_the_conversation_is_deleted(self):
        headless = os.path.join(os.path.dirname(self.f), SID2 + ".jsonl")   # not listed by default, unnamed
        write(headless, chat(size=2 * tracker.INLINE_MAX))
        write(os.path.join(self.home, "session-events.jsonl"),
              event(SID, "start", self.root, transcript=self.f) + event(SID, "end", self.root)
              + event(SID2, "start", self.root, transcript=headless, entrypoint="sdk-cli")
              + event(SID2, "end", self.root))
        write(self.f, publish(U1, "one") + title_line("named") + chat(size=3 * tracker.INLINE_MAX))
        base, stop = self.serve()
        got = []
        wait(lambda: got.append(self.sessions(base)) or got[-1][1][SID]["artifacts"], 30)
        wait(lambda: os.path.isfile(self.db) and self.rows("SELECT COUNT(*) FROM artifact") == [(1,)]
             and self.rows("SELECT COUNT(*) FROM transcript") == [(2,)])
        stop()   # killed: what was saved stays
        base, stop = self.serve()
        d, rows = self.sessions(base)
        self.assertNotIn("reading", d)
        self.assertEqual([a["title"] for a in rows[SID]["artifacts"]], ["one"])
        stop()
        os.remove(self.f)
        base, stop = self.serve()
        d, rows = self.sessions(base)
        self.assertEqual([a["title"] for a in rows[SID]["artifacts"]], ["one"])
        self.assertEqual(rows[SID]["name"], "named")


class Backup(Home):
    def setUp(self):
        super().setUp()
        self.remote = bf.make_remote(self.root)
        self.clone = bf.make_clone(self.remote, os.path.join(self.root, "clone"))
        os.environ["TRACKER_BACKUP"] = self.clone
        bf.write_machine(self.home, "m1")
        p = unittest.mock.patch.object(tracker, "write_phone_view", return_value=([], ""))
        p.start()
        self.addCleanup(p.stop)
        self.work, self.secret = os.path.join(self.root, "work"), os.path.join(self.root, "secret")
        write(os.path.join(self.home, "session-events.jsonl"),
              event(SID, "start", self.work) + event(SID2, "start", self.secret))
        self.f2 = os.path.join(self.home, "projects", "C--p", SID2 + ".jsonl")
        write(self.f, publish(U1, "one") + title_line("named") + chat())
        write(self.f2, publish(U2, "hidden") + title_line("secret name"))
        self.export = os.path.join(self.clone, "machines", "m1", ti.EXPORT)

    def read(self):
        tracker.index_open()
        for f, sid in ((self.f, SID), (self.f2, SID2)):
            tracker.artifacts_of([tracker.Source(f, None, sid)])
        tracker.index_close()

    def back_up(self):
        ok, msg = tracker.run_backup()
        self.assertTrue(ok, msg)
        return msg

    def exported(self):
        with open(self.export, encoding="utf-8") as f:
            return json.load(f)["sessions"]

    def test_links_and_titles_go_into_the_backup_as_text_without_paths(self):
        self.read()
        self.back_up()
        got = self.exported()
        self.assertEqual((got[SID]["title"], [a["title"] for a in got[SID]["links"]]), ("named", ["one"]))
        self.assertEqual(sorted(got), [SID, SID2])
        with open(self.export, encoding="utf-8") as f:
            text = f.read()
        for secret in (SECRET, "projects", "C--p", ".jsonl"):
            self.assertNotIn(secret, text)
        self.assertIn("machines/m1/" + ti.EXPORT, bf.remote_files(self.remote, "main"))
        self.assertEqual(self.back_up(), "backup: nothing changed, pushed")

    def test_without_an_index_nothing_is_added(self):
        self.back_up()
        self.assertFalse(os.path.exists(self.export))

    def test_excluded_areas_and_unlisted_sessions_are_left_out(self):
        config = os.path.join(self.home, "tracker-config.json")
        self.read()
        self.back_up()
        write(config, json.dumps({"areas": [{"name": "S", "env": "windows", "folders": [self.secret]}],
                                  "exclude_areas": ["S"]}))
        self.back_up()
        self.assertEqual(sorted(self.exported()), [SID, SID2])   # nothing is ever taken out
        os.remove(self.export)
        self.back_up()
        self.assertEqual(sorted(self.exported()), [SID])         # but an excluded one is not added
        write(config, json.dumps({"ignore": [self.secret]}))
        os.remove(self.export)
        self.back_up()
        self.assertEqual(sorted(self.exported()), [SID])

    def test_a_config_that_cannot_be_applied_leaves_the_copy_alone(self):
        self.read()
        self.back_up()
        before = self.exported()
        write(os.path.join(self.home, "tracker-config.json"), json.dumps({"exclude_areas": ["no such area"]}))
        self.assertIn(ti.EXPORT + " not updated", self.back_up())
        self.assertEqual(self.exported(), before)

    def test_a_rebuilt_index_never_drops_what_only_the_copy_has(self):
        self.read()
        self.back_up()
        os.remove(self.db)
        os.remove(self.f)
        forget()
        db = ti.Index(self.db)
        db.open()   # a new, empty index that has not loaded the copy
        self.back_up()
        self.assertEqual(sorted(self.exported()), [SID, SID2])

    def test_a_new_index_loads_the_backups_copy(self):
        self.read()
        self.back_up()
        os.remove(self.db)
        os.remove(self.f)
        forget()
        tracker.index_open()
        self.assertEqual(self.links(""), ["one"])
        self.assertEqual(tracker.transcript_title(self.f), "named")
        self.restart()
        self.assertEqual(self.links(""), ["one"])

    def test_a_bad_copy_is_neither_trusted_nor_overwritten(self):
        self.read()
        self.back_up()
        for bad in ("{ broken", json.dumps({"version": 9})):
            write(self.export, bad)
            self.assertIsNone(ti.read_export(self.export, tracker._url_ok))
        evil = {SID: {"title": 5, "links": [{"url": "javascript:x", "title": "t", "version": "v", "at": "a"}, 7]}}
        write(self.export, ti.export_text(evil))
        self.assertEqual(ti.read_export(self.export, tracker._url_ok), {SID: {"title": "", "links": []}})


def link(url, title, m=1):
    return {"url": url, "title": title, "version": "v", "at": f"2026-11-29T10:{m:02d}:00.000Z"}


def state(title="", links=(), mtime=1):
    return {"size": mtime, "mtime": mtime, "pos": mtime, "tail_len": 0, "tail": b"", "rules": tracker.RULES_VERSION,
            "title": title, "found": list(links)}


class Review(Home):
    """The findings of the code review of the first version of the saved index."""

    def setUp(self):
        super().setUp()
        self.clone = os.path.join(self.root, "clone")
        os.environ["TRACKER_BACKUP"] = self.clone
        bf.write_machine(self.home, "m1")
        self.export = os.path.join(self.clone, "machines", "m1", ti.EXPORT)
        self.hand = os.path.join(self.home, ti.EXPORT)
        self.events = os.path.join(self.home, "session-events.jsonl")
        self.work = os.path.join(self.root, "work")
        self.f2 = os.path.join(os.path.dirname(self.f), SID2 + ".jsonl")

    def saved(self, path, s):
        db = ti.Index(self.db)
        db.open()
        db.save(path, s)

    def test_the_backup_copy_is_merged_with_the_index_never_replaced_by_it(self):
        write(self.events, event(SID, "start", self.work, transcript=self.f))
        write(self.export, ti.export_text({SID: {"title": "named", "links": [link(U1, "one"), {"deleted": "gone"}]}}))
        self.saved(self.f, state("", [link(U2, "two", 2)]))   # a rebuilt index knows less
        text = tracker.links_export(self.export)[0]
        got = json.loads(text)["sessions"][SID]
        self.assertEqual(got["title"], "named")
        self.assertEqual(sorted(a.get("title", "deleted") for a in got["links"]), ["deleted", "one", "two"])
        write(self.export, text)
        self.assertEqual(tracker.links_export(self.export)[0], text)   # and no new commit every time

    def copies(self):
        """A text copy of three sessions, and an opened writable index that records its transactions."""
        sids = [SID[:-1] + c for c in "123"]
        write(self.export, ti.export_text({s: {"title": "t" + s[-1], "links": [link(U1, "one")]} for s in sids}))
        db = ti.Index(self.db)
        db.open()
        sql, connect = [], db._connect

        def traced():
            c = connect()
            c.set_trace_callback(sql.append)
            return c
        db._connect = traced
        return db, sql

    def titles(self):
        return sorted(s["title"] for s in ti.Index(self.db, False).open().values())

    def test_the_loaded_copies_are_saved_in_one_transaction(self):
        db, sql = self.copies()
        tracker._load_saved({}, db)
        self.assertEqual([s.split()[0] for s in sql if s.split()[0] in ("BEGIN", "COMMIT")], ["BEGIN", "COMMIT"])
        self.assertEqual(self.titles(), ["t1", "t2", "t3"])

    def test_a_failed_save_of_the_loaded_copies_keeps_all_of_them_for_later(self):
        db, _ = self.copies()
        write_one, calls = ti.Index._write, []

        def fails_second(conn, path, s):
            calls.append(path)
            if len(calls) == 2:
                raise sqlite3.OperationalError("database is locked")
            write_one(conn, path, s)
        with unittest.mock.patch.object(ti.Index, "_write", staticmethod(fails_second)):
            tracker._load_saved({}, db)
        self.assertEqual(self.titles(), [])
        db.flush()
        self.assertEqual(self.titles(), ["t1", "t2", "t3"])

    def test_the_clones_copy_counts_over_one_left_from_a_restore(self):
        write(self.hand, ti.export_text({SID2: {"title": "stale", "links": [link(U1, "one")]}}))
        tracker.index_open()   # before the clone was there: the hand-placed copy is saved
        write(self.export, ti.export_text({SID2: {"title": "new", "links": [link(U1, "one"), link(U2, "two", 2)]}}))
        write(self.events, event(SID2, "start", self.work))
        got = json.loads(tracker.links_export(self.export)[0])["sessions"][SID2]   # before the server reloads
        self.assertEqual((got["title"], sorted(a["title"] for a in got["links"])), ("new", ["one", "two"]))
        self.restart()
        self.assertEqual(self.links("", SID2), ["two", "one"])
        self.assertEqual(tracker.transcript_title(self.f2), "new")
        self.restart()
        self.assertEqual(self.links("", SID2), ["two", "one"])

    def test_the_export_ignores_by_the_same_config_it_read(self):
        secret, sid3 = os.path.join(self.root, "secret"), SID[:-1] + "9"
        write(self.events, event(SID, "start", self.work) + event(SID2, "start", secret))
        write(os.path.join(self.home, "tracker-legacy.json"),
              json.dumps([{"name": "old", "session_id": sid3, "cwd": secret}]))
        for sid in (SID, SID2, sid3):
            self.saved(os.path.join(os.path.dirname(self.f), sid + ".jsonl"), state("t", [link(U1, "one")]))
        write(os.path.join(self.home, "tracker-config.json"), json.dumps({"ignore": [secret]}))
        with unittest.mock.patch.object(tracker, "read_config", lambda file=None: {}):   # mid-save for collect()
            text = tracker.links_export(self.export)[0]
        self.assertEqual(sorted(json.loads(text)["sessions"]), [SID])

    def held_reader(self):
        """A started reader that holds every file it takes until the returned event is set."""
        real, go = tracker._read_transcript, threading.Event()
        parsed = []   # files parsed on any other thread

        def read(f, st):
            if threading.current_thread().name == "tracker-reader":
                go.wait(10)
            else:
                parsed.append(f)
            return real(f, st)
        p = unittest.mock.patch.object(tracker, "_read_transcript", read)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(go.set)
        tracker.reader_start()
        return parsed, go

    def big_sessions(self):
        for f in (self.f, self.f2):
            write(f, title_line("named " + f[-7]) + chat(size=tracker.INLINE_MAX))
        write(self.events, event(SID, "start", self.work, transcript=self.f) + event(SID, "end", self.work)
              + event(SID2, "start", self.work, transcript=self.f2) + event(SID2, "end", self.work))

    def test_the_page_actions_do_not_parse_large_transcripts(self):
        import tracker_web as web
        self.big_sessions()
        parsed, _ = self.held_reader()
        body = {"kind": "session", "id": SID, "wsl": False}
        self.assertEqual(web.row_of(body), (self.work, ""))
        web._row_prev(SID)
        with unittest.mock.patch.object(tracker, "notify_wanted", lambda *a: True), \
                unittest.mock.patch.object(tracker, "notify_mute", lambda cfg: {"areas": [], "sessions": ["x"]}):
            web._notify_filter([((SID, ""), {})], {}, None)
        self.assertTrue(web.comment(dict(body, text="hello"))[0])
        self.assertEqual(parsed, [])

    def test_dismiss_writes_the_real_name_and_parses_only_that_transcript(self):
        import tracker_web as web
        self.big_sessions()
        parsed, _ = self.held_reader()
        ok, msg = web.dismiss({"kind": "session", "id": SID2})
        self.assertEqual((ok, msg), (True, "dismissed named " + self.f2[-7]))
        self.assertLessEqual(set(parsed), {self.f2})

    def test_one_transcript_is_never_parsed_twice_at_once(self):
        write(self.f, publish(U1, "one") + title_line("named"))
        real, go, started = tracker._read_transcript, threading.Event(), threading.Event()
        running, most = [], []

        def slow(f, st):
            running.append(f)
            most.append(len(running))
            started.set()
            go.wait(5)
            try:
                return real(f, st)
            finally:
                running.pop()
        tracker.reader_start()
        with unittest.mock.patch.object(tracker, "_read_transcript", slow), \
                unittest.mock.patch.object(tracker, "INLINE_MAX", 0):
            with tracker.deferring():
                self.links()
            self.assertTrue(started.wait(5))
            got = []
            other = threading.Thread(target=lambda: got.append(tracker.transcript_title(self.f)))
            other.start()
            time.sleep(0.3)
            go.set()
            other.join(5)
        self.assertEqual((got, max(most)), (["named"], 1))

    def test_the_reader_does_not_give_way_to_a_list_build_while_its_file_is_waited_for(self):
        write(self.f, title_line("named") + chat() * 5)
        entered, leave = threading.Event(), threading.Event()

        def build():
            with tracker.deferring():
                entered.set()
                leave.wait(20)
        other = threading.Thread(target=build)
        other.start()
        self.addCleanup(other.join, 5)
        self.addCleanup(leave.set)
        self.assertTrue(entered.wait(5))
        with unittest.mock.patch.object(tracker, "INLINE_MAX", 0), \
                unittest.mock.patch.object(tracker, "GIVE_WAY_LINES", 1), \
                unittest.mock.patch.object(tracker, "READER_WAITS", 500):   # 10 s a line
            tracker.reader_start()
            with tracker.deferring():
                self.links()
            time.sleep(0.2)
            began = time.time()
            self.assertEqual(tracker.transcript_title(self.f), "named")
            self.assertLess(time.time() - began, 5)

    def test_an_unreadable_source_does_not_scan_every_saved_state(self):
        for n in range(200):
            tracker._artifacts[os.path.join(self.root, "p", f"{n}.jsonl")] = state()
        tracker._artifacts[self.f] = state("", [link(U1, "one")])
        real, calls = ti.sid_of, []
        with unittest.mock.patch.object(ti, "sid_of", lambda p: calls.append(p) or real(p)):
            self.assertEqual(self.links(os.path.join(self.root, "nowhere", SID + ".jsonl")), ["one"])
        self.assertLess(len(calls), 10)
        tracker._artifacts.clear()
        self.assertEqual(self.links(""), [])

    def test_the_title_of_a_deleted_conversation_is_the_newest_one(self):
        old = os.path.join(self.root, "a", SID + ".jsonl")
        new = os.path.join(self.root, "b", SID + ".jsonl")
        tracker._artifacts[new] = state("new name", mtime=2)
        tracker._artifacts[old] = state("old name", mtime=1)
        self.assertEqual(ti.entries(dict(tracker._artifacts))[SID]["title"], "new name")
        self.assertEqual(tracker.transcript_title(old), "new name")
        self.assertEqual(tracker.transcript_title(os.path.join(self.root, "c", SID + ".jsonl")), "new name")

    def test_replaced_old_rows_do_not_come_back_while_titles_are_unread(self):
        other = os.path.join(self.root, "other")
        write(self.f, title_line("named") + chat(size=tracker.INLINE_MAX))
        write(self.events, event(SID, "start", self.work, transcript=self.f) + event(SID, "end", self.work))
        write(os.path.join(self.home, "tracker-legacy.json"),
              json.dumps([{"name": "named", "cwd": self.work}, {"name": "else", "cwd": self.work},
                          {"name": "named", "cwd": other}]))
        _, go = self.held_reader()
        kept = lambda: [(l["name"], l["cwd"]) for l in tracker.collect(show_all=True, wsl=False)[1]]
        with tracker.deferring():
            self.assertEqual(kept(), [("named", other)])   # which of the folder's rows are replaced is not known yet
        go.set()
        wait(lambda: tracker.reading_progress() is None and self.f in tracker._artifacts)
        with tracker.deferring():
            self.assertEqual(kept(), [("else", self.work), ("named", other)])

    def test_the_read_only_reader_takes_newer_states_and_skips_an_unchanged_file(self):
        self.saved(self.f, state("first", [link(U1, "one")]))
        tracker.index_hydrate()
        self.assertEqual(self.links(""), ["one"])
        real, opened = ti.Index.open, []
        with unittest.mock.patch.object(ti.Index, "open", lambda i: opened.append(1) or real(i)):
            tracker.index_hydrate()
        self.assertEqual(opened, [])
        self.saved(self.f, state("second", [link(U1, "one"), link(U2, "two", 2)], mtime=2))   # the page server
        tracker.index_hydrate()
        self.assertEqual(self.links(""), ["two", "one"])


if __name__ == "__main__":
    unittest.main()
