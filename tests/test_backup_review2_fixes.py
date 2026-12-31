"""Fixes of the phase 6 review 2 findings (N1, N2, N3, N5, .planning/runs/20261221-1018-v2-backup/review-2.md).

N1 a tracker-config.json that is not UTF-8 (UTF-16 from Windows PowerShell 5, with or without a BOM) or cannot be
   read is skipped with a note, never a crash, and the rest of the backup still runs; any other exception inside
   run_backup still ends in one "backup failed: ..." line in tracker.log. N2 recover() removes a git lock file only
   when it is older than 2 x GIT_TIMEOUT; a younger one, or one Windows refuses to delete, is left and the run fails
   with a message naming it (no raw OS error text); the backup's git runs with gc.autoDetach=false. N3 every
   top-level .git/*.lock is recovered (ORIG_HEAD.lock, REBASE_HEAD.lock, AUTO_MERGE.lock), never the backup's own
   tracker-backup.lock. N5 the not-resumable texts the two pages repeat equal the Python constants, and the lines
   review 2 named fit in 120 columns. (N4 was accepted as it is.)

Isolation as in tests/test_backup_review1_fixes.py: temp folders through TRACKER_HOME, HOME and USERPROFILE, local
bare repos only; git options are set per command (-c) or in a test clone's own config, never globally.
Run: python -m unittest discover -s tests -p "test_backup_review2_fixes.py"
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import inspect
import json
import os
import subprocess
import sys
import time
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import tracker  # noqa: E402
import tracker_backup as tb  # noqa: E402
import backup_fixtures as bf  # noqa: E402
import test_backup_run as br  # noqa: E402

CFG = {"notify": False, "areas": [{"name": "café", "env": "windows", "folders": ["C:/demo"]}]}
RAW_OS_TEXT = ("WinError", "Errno")


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


def age(path, seconds):
    """Set the file's mtime (and atime) to `seconds` ago."""
    t = time.time() - seconds
    os.utime(path, (t, t))


def old():
    """Older than the age recover() leaves alone: 2 x GIT_TIMEOUT and a minute."""
    return 2 * tb.GIT_TIMEOUT + 60


class Run(br.Base):

    def first_backup(self):
        remote, clone, branch = self.repo(seed=True)
        bf.write_machine(self.personal, br.MID)
        self.events = os.path.join(self.personal, "session-events.jsonl")
        br.write_text(self.events, br.line("s1"))
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        return remote, clone, branch


# ---------------------------------------------------------------- N1


class N1Config(Run):

    def backup_with_config(self, data):
        remote, clone, branch = self.repo()
        bf.write_machine(self.personal, br.MID)
        br.write_text(os.path.join(self.personal, "session-events.jsonl"), br.line("s1"))
        br.write_bytes(os.path.join(self.personal, "tracker-config.json"), data)
        ok, msg = self.backup(clone)
        return remote, clone, branch, ok, msg

    def check_skipped(self, remote, clone, branch, ok, msg):
        self.assertTrue(ok, msg)
        self.assertIn(tracker.BACKUP_CONFIG_SKIPPED, msg)
        files = bf.remote_files(remote, branch)
        self.assertIn(br.EVENTS, files)                          # the rest of the backup still ran
        self.assertNotIn("machines/m1/tracker-config.json", files)
        self.assertFalse(os.path.exists(os.path.join(clone, "machines", "m1", "tracker-config.json")))
        self.assertIn("backup: ", br.log_text(self.personal))

    def test_a_utf16_config_with_a_bom_is_skipped_and_the_backup_runs(self):
        data = json.dumps(CFG, indent=2, ensure_ascii=False).encode("utf-16")   # BOM + UTF-16-LE, as PowerShell 5
        self.check_skipped(*self.backup_with_config(data))

    def test_a_utf16_config_without_a_bom_is_skipped_and_the_backup_runs(self):
        data = json.dumps(CFG, indent=2, ensure_ascii=False).encode("utf-16-le")
        self.check_skipped(*self.backup_with_config(data))

    def test_backup_config_of_a_file_that_cannot_be_read_is_none(self):
        folder = os.path.join(self.root, "a-folder")   # open() of a folder raises an OSError on every system
        os.makedirs(folder)
        self.assertIsNone(tracker.backup_config(folder))

    def test_backup_config_of_utf16_is_none(self):
        f = os.path.join(self.root, "c.json")
        br.write_bytes(f, json.dumps(CFG, ensure_ascii=False).encode("utf-16"))
        self.assertIsNone(tracker.backup_config(f))

    def test_any_other_exception_in_the_run_is_one_logged_failure_line(self):
        remote, clone, branch = self.repo()
        bf.write_machine(self.personal, br.MID)
        br.write_text(os.path.join(self.personal, "session-events.jsonl"), br.line("s1"))
        with unittest.mock.patch.object(tracker, "backup_sources", side_effect=TypeError("a made-up bug")):
            ok, msg = self.backup(clone)
        self.assertFalse(ok)
        self.assertTrue(msg.startswith("backup failed: "), msg)
        self.assertIn("a made-up bug", msg)
        self.assertIn("backup failed: ", br.log_text(self.personal))


# ---------------------------------------------------------------- N2


class N2Locks(Run):

    def test_a_young_lock_is_left_and_the_run_fails_naming_it(self):
        remote, clone, branch = self.first_backup()
        idx = os.path.join(clone, ".git", "index.lock")
        br.write_bytes(idx, b"")                                  # just made: another git may hold it
        br.write_text(self.events, br.line("s1") + br.line("s1", "end"))
        ok, msg = self.backup(clone)
        self.assertFalse(ok, msg)
        self.assertTrue(msg.startswith("backup failed: "), msg)
        self.assertIn("index.lock", msg)
        for raw in RAW_OS_TEXT:
            self.assertNotIn(raw, msg)
        self.assertTrue(os.path.exists(idx))
        self.assertIn("backup failed: ", br.log_text(self.personal))

    def test_a_young_lock_under_refs_is_left_too(self):
        remote, clone, branch = self.repo(seed=True)
        ref = os.path.join(clone, ".git", "refs", "heads", branch + ".lock")
        br.write_bytes(ref, b"")
        with self.assertRaises(RuntimeError) as cm:
            tb.recover(clone)
        self.assertIn(branch + ".lock", str(cm.exception))
        self.assertTrue(os.path.exists(ref))

    def test_an_old_lock_is_removed_and_the_backup_works(self):
        remote, clone, branch = self.first_backup()
        idx = os.path.join(clone, ".git", "index.lock")
        br.write_bytes(idx, b"")
        age(idx, old())
        br.write_text(self.events, br.line("s1") + br.line("s1", "end"))
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        self.assertIn("index.lock", msg)
        self.assertFalse(os.path.exists(idx))

    def test_a_lock_that_cannot_be_deleted_is_named_without_the_os_text(self):
        remote, clone, branch = self.repo(seed=True)
        idx = os.path.join(clone, ".git", "index.lock")
        br.write_bytes(idx, b"")
        age(idx, old())
        real = os.remove

        def refuse(p, *a, **k):
            if os.path.basename(p) == "index.lock":
                raise PermissionError(13, "The process cannot access the file", p)
            return real(p, *a, **k)

        with unittest.mock.patch.object(tb.os, "remove", side_effect=refuse):
            with self.assertRaises(RuntimeError) as cm:
                tb.recover(clone)
        text = str(cm.exception)
        self.assertIn("index.lock", text)
        for raw in RAW_OS_TEXT:
            self.assertNotIn(raw, text)

    def test_the_backup_git_runs_with_gc_auto_detach_off(self):
        remote, clone, branch = self.repo()
        with unittest.mock.patch.object(tb.subprocess, "run", wraps=subprocess.run) as run:
            r = tb.git(clone, "config", "--get", "gc.autoDetach")
        self.assertEqual(run.call_args[0][0][:5], ["git", "-C", clone, "-c", "gc.autoDetach=false"])
        self.assertEqual(r.stdout.strip(), b"false")


# ---------------------------------------------------------------- N3


class N3RootLocks(Run):

    def test_root_pseudo_ref_locks_are_removed_but_never_the_backup_lock(self):
        remote, clone, branch = self.repo(seed=True)
        g = os.path.join(clone, ".git")
        names = ("ORIG_HEAD.lock", "REBASE_HEAD.lock", "AUTO_MERGE.lock")
        for n in names:
            br.write_bytes(os.path.join(g, n), b"")
            age(os.path.join(g, n), old())
        with tb.lock(clone):                                      # as run_backup: recover runs under the lock
            own = os.path.join(g, tb.LOCK_FILE)
            age(own, old())
            note = tb.recover(clone)
            self.assertTrue(os.path.exists(own))
        for n in names:
            self.assertFalse(os.path.exists(os.path.join(g, n)), n)
            self.assertIn(n, note)
        self.assertNotIn(tb.LOCK_FILE, note)

    def test_the_backup_lock_is_kept_by_a_full_run(self):
        remote, clone, branch = self.first_backup()
        own = os.path.join(clone, ".git", tb.LOCK_FILE)
        self.assertTrue(os.path.exists(own))
        age(own, old())
        br.write_text(self.events, br.line("s1") + br.line("s1", "end"))
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        self.assertTrue(os.path.exists(own))
        self.assertNotIn(tb.LOCK_FILE, msg)


# ---------------------------------------------------------------- N5


class N5Texts(unittest.TestCase):

    def test_the_pages_repeat_the_python_texts_exactly(self):
        for name in ("tracker_page.html", "tracker_all.html"):
            with self.subTest(page=name):
                src = read(name)   # assertTrue, so a failure does not print the whole file
                for text in (tracker.NO_CONVERSATION, tracker.NO_CONVERSATION_WHY):
                    self.assertTrue('"' + text + '"' in src, text)

    def test_the_lines_review_2_named_fit_in_120_columns(self):
        with open(os.path.join(HERE, "test_not_resumable.py"), encoding="utf-8") as f:
            long = [n for n, s in enumerate(f.read().splitlines(), 1) if len(s) > 120]
        self.assertEqual(long, [], "tests/test_not_resumable.py")
        src = inspect.getsource(tracker.run_backup).splitlines()
        self.assertEqual([s for s in src if len(s) > 120], [], "run_backup")


if __name__ == "__main__":
    unittest.main()
