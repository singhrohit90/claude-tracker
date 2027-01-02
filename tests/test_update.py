"""Updating the clone to a newer release (tracker_update, tracker_update_helper): made-up repos in temp folders and a
stand-in for GitHub's answer (update_fixtures). Nothing here asks the real GitHub or touches this checkout."""
import safe_home  # first: no test reaches the real ~/.claude
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import tracker as t  # noqa: E402
import tracker_backup  # noqa: E402
import tracker_update as u  # noqa: E402
import tracker_update_helper as h  # noqa: E402
from update_fixtures import ADDRESS, Repo, git, put, read  # noqa: E402

ROOT = os.path.dirname(HERE)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Names(unittest.TestCase):
    def test_only_a_plain_release_tag_counts(self):
        self.assertEqual(u.parse_tag("v3.10.0"), (3, 10, 0))
        for bad in ("3.4.0", "v3.4", "v3.4.0-rc1", "v3.4.0\n", " v3.4.0", "v3.4.0;x", "v3.4.0.1", "V3.4.0", None, 7):
            self.assertIsNone(u.parse_tag(bad), bad)

    def test_the_release_a_running_version_is_based_on(self):
        for version in ("v3.3.0", "v3.3.0 build 38 (abc1234)", "v3.3.0+unreleased", "v3.3.0+unreleased (abc1234)"):
            self.assertEqual(u.base_of(version), (3, 3, 0), version)
        for version in ("unknown", "unreleased", ""):
            self.assertIsNone(u.base_of(version), version)

    def test_only_a_github_address_of_the_clone_is_used(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            subprocess.run(["git", "init", "-q", d], check=True)
            for address, want in (("https://github.com/o/r.git", ("o", "r")), ("https://github.com/o/r", ("o", "r")),
                                  ("https://user@github.com/o/r.git", ("o", "r")), ("git@github.com:o/r.git", ("o", "r")),
                                  ("ssh://git@github.com/o/r.git", ("o", "r")), ("https://example.org/o/r.git", None),
                                  ("https://github.com.example.org/o/r", None), ("https://github.com/o/r/x", None),
                                  ("https://github.com/o/..", None), ("C:/folder/r.git", None)):
                git(d, "config", "remote.origin.url", address)
                self.assertEqual(u.origin(d), want, address)


class Ask(unittest.TestCase):
    """latest(): what is sent to GitHub and what of the answer is accepted."""

    def ask(self, result):
        seen = []

        def urlopen(req, timeout=None):
            seen.append((req.full_url, dict(req.header_items()), timeout))
            if isinstance(result, Exception):
                raise result
            return io.BytesIO(result)
        with unittest.mock.patch.object(u.urllib.request, "urlopen", urlopen):
            return u.latest("o", "r"), seen

    def test_one_question_with_a_plain_name_and_nothing_of_this_computer(self):
        got, seen = self.ask(b'{"tag_name": "v1.2.3"}')
        self.assertEqual(got, {"tag_name": "v1.2.3"})
        (url, headers, timeout), = seen
        self.assertEqual(url, "https://api.github.com/repos/o/r/releases/latest")
        self.assertEqual(headers, {"User-agent": "claude-tracker", "Accept": "application/vnd.github+json"})
        self.assertEqual(timeout, 15)

    def test_no_release_and_failures(self):
        def http(code):
            return urllib.error.HTTPError("u", code, "x", {}, None)
        self.assertIsNone(self.ask(http(404))[0])
        for result, part in ((http(403), "403"), (urllib.error.URLError("down"), "could not be reached"),
                             (TimeoutError(), "could not be reached"), (b"x" * (u.API_MAX + 1), "could not be read"),
                             (b"<html>", "could not be read"), (b"[1]", "could not be read"),
                             (b"[" * 100000, "could not be read")):
            with self.assertRaises(u.Refused) as e:
                self.ask(result)
            self.assertIn(part, str(e.exception))


class Look(Repo):
    def test_a_newer_release_is_offered_as_its_commit(self):
        commit = self.release()
        up = self.offered()
        self.assertEqual(up.offer, {"tag": "v1.1.0", "commit": commit, "breaks": False, "cannot": "",
                                    "url": "https://github.com/some-owner/some-repo/releases/tag/v1.1.0"})
        self.assertNotEqual(git(self.clone, "rev-parse", "v1.1.0"), commit)   # annotated: the tag's own id
        self.assertEqual((self.head(), up.note, bool(up.checked)), (self.old, "", True))

    def test_a_plain_tag_works_too(self):
        commit = self.release(annotated=False)
        self.assertEqual(self.offered().offer["commit"], commit)

    def test_what_is_not_offered(self):
        self.release()
        answer = self.answer
        for change in ({"tag_name": "v1.0.0"}, {"tag_name": "v0.9.0"}, {"prerelease": True}, {"draft": True},
                       {"tag_name": "v1.1.0-rc1"}, {"tag_name": "v1.1"}, {"tag_name": "v1.1.0;x"},
                       {"tag_name": None}):
            self.answer = dict(answer, **change)
            up = self.offered()
            self.assertEqual((up.offer, up.note), (None, u.NO_RELEASE), change)
        self.answer = None
        self.assertEqual(self.offered().note, u.NO_RELEASE)

    def test_a_build_past_the_release_is_not_offered_it(self):
        self.release()
        git(self.clone, "fetch", "-q", "origin", "main")
        git(self.clone, "merge", "-q", "--ff-only", "origin/main")
        self.assertIsNone(self.offered(version="v1.0.0 build 1 (abc1234)").offer)

    def test_a_tag_that_points_elsewhere_here_is_refused(self):
        self.release()
        git(self.clone, "tag", "v1.1.0", "HEAD")
        up = self.offered()
        self.assertIsNone(up.offer)
        self.assertIn("another commit than on origin", up.note)
        self.assertEqual(git(self.clone, "rev-parse", "v1.1.0^{commit}"), self.old)

    def test_a_tag_origin_does_not_have(self):
        self.answer = {"tag_name": "v9.0.0"}
        self.assertIn("origin has no tag v9.0.0", self.offered().note)

    def test_a_look_by_itself_says_nothing_when_it_fails(self):
        self.release()
        up = self.offered()

        def down(owner, repo):
            raise u.Refused("GitHub could not be reached (URLError).")
        up.get = down
        up.check()
        self.assertEqual((up.note, up.offer["tag"]), ("", "v1.1.0"))
        up.check(manual=True)
        self.assertEqual(up.note, "GitHub could not be reached (URLError).")

    def test_git_variables_do_not_reach_git(self):
        self.release()
        with unittest.mock.patch.dict(os.environ, {"GIT_DIR": self.root, "GIT_WORK_TREE": self.root}):
            self.assertEqual(self.offered().offer["tag"], "v1.1.0")
            env = h.git_env()
        self.assertEqual(sorted(k for k in env if k.startswith("GIT_")),
                         ["GIT_EDITOR", "GIT_TERMINAL_PROMPT"])
        self.assertEqual((env["GIT_TERMINAL_PROMPT"], env["GCM_INTERACTIVE"]), ("0", "never"))

    def test_git_runs_with_no_input_no_window_and_a_limit(self):
        with unittest.mock.patch.object(h.subprocess, "Popen") as popen:
            popen.return_value.communicate.return_value = ("", "")
            h.git("folder", "status")
        args, kw = popen.call_args
        self.assertEqual(args[0][:3], ["git", "-C", "folder"])
        self.assertEqual(kw["stdin"], subprocess.DEVNULL)
        self.assertNotIn("shell", kw)
        if os.name == "nt":
            self.assertEqual(kw["creationflags"], 0x08000000)
        else:
            self.assertTrue(kw["start_new_session"])
        popen.return_value.communicate.assert_called_once_with(timeout=120)


class MayUpdate(Repo):
    def why(self):
        return self.offered().offer["cannot"]

    def test_every_reason(self):
        self.release(files={"notes.txt": "two\n"})
        table = (("another branch", lambda: git(self.clone, "switch", "-q", "-c", "mine"), "on branch mine"),
                 ("detached", lambda: git(self.clone, "checkout", "-q", "v1.0.0"), "a pinned version"),
                 ("a changed file", lambda: put(os.path.join(self.clone, "notes.txt"), "mine\n"), "never overwritten"),
                 ("a staged file", lambda: (put(os.path.join(self.clone, "new.txt"), "x\n"),
                                            git(self.clone, "add", "new.txt")), "never overwritten"),
                 ("own commits", lambda: git(self.clone, "commit", "-q", "--allow-empty", "-m", "mine"),
                  "commits that v1.1.0 does not have"))
        for name, change, part in table:
            with self.subTest(name):
                change()
                self.assertIn(part, self.why())
                self.assertNotIn("\n", self.why())
                git(self.clone, "reset", "-q", "--hard")
                git(self.clone, "switch", "-q", "main")
                git(self.clone, "reset", "-q", "--hard", self.old)

    def test_untracked_files_are_fine(self):
        self.release()
        put(os.path.join(self.clone, "mine.txt"), "x\n")
        self.assertEqual(self.why(), "")

    def test_master_is_fine(self):
        self.release()
        git(self.clone, "branch", "-q", "-m", "master")
        self.assertEqual(self.why(), "")

    def test_a_worktree_is_not_a_clone_of_its_own(self):
        self.release()
        other = os.path.join(self.root, "worktree")
        git(self.clone, "worktree", "add", "-q", "-b", "master", other)
        up = u.Updater(other, "v1.0.0", get=lambda *a: self.answer)
        up.check(manual=True)
        self.assertIn("not a git clone of its own", up.offer["cannot"])


class Link(Repo):
    def test_the_link_version(self):
        for number, here, breaks, cannot in ((None, None, False, False), ("1\n", None, False, False),
                                             ("2\n", None, True, False), ("2\r\n", "2\n", False, False),
                                             ("1\n", "2\n", True, False), ("many\n", None, False, True),
                                             ("0\n", None, False, True)):
            with self.subTest(release=number, here=here):
                self.setUp()
                self.release(files={"link-version": number} if number else None)
                if here:
                    put(os.path.join(self.clone, "link-version"), here)
                up = self.offered()
                self.assertEqual((up.offer["breaks"], "link-version cannot be read" in up.offer["cannot"]),
                                 (breaks, cannot))

    def test_this_repo_says_one(self):
        self.assertEqual(u.link_here(ROOT), 1)


class Run(Repo):
    """The update without a page server (the command line): every step that can fail ends with the files as before."""

    def take(self, **kw):
        up = self.offered(**kw)
        return up.run(up.offer)

    def assertBefore(self):
        self.assertEqual((self.head(), self.status()), (self.old, ""))
        self.assertIn("VERSION, INSTALL, SELFTEST, WSL, SERVE = 'v1.0.0'", read(os.path.join(self.clone, "tracker.py")))

    def test_it_merges_the_checked_commit_installs_and_tests(self):
        commit = self.release()
        self.assertEqual(self.take(), (True, ""))
        self.assertEqual(self.head(), commit)
        self.assertEqual(self.steps(), ["selftest v1.0.0", "install v1.0.0", "install v1.1.0", "selftest v1.1.0"])
        s = u.read_state()
        self.assertEqual((s["step"], s["tag"], s["from"], s["to"], s["told"]), ("done", "v1.1.0", self.old, commit,
                                                                               False))

    def test_every_failing_step_ends_with_the_version_from_before(self):
        table = (("install", {"install": 1}, "install failed"),
                 ("a new FAIL", {"selftest": ["FAIL  broken now"]}, "FAIL  broken now"),
                 ("selftest crashes", {"selftest": None}, "does not run to its end"))
        for name, release, part in table:
            with self.subTest(name):
                self.setUp()
                self.release(**release)
                ok, message = self.take()
                self.assertFalse(ok)
                self.assertIn(part, message)
                self.assertIn("The version from before is in place.", message)
                self.assertBefore()
                self.assertEqual(self.steps()[-1], "install v1.0.0")
                s = u.read_state()
                self.assertEqual((s["step"], s["reason"], s["told"]), ("failed", message, False))

    def test_a_fail_that_was_there_before_does_not_stop_it(self):
        git(self.maker, "tag", "-d", "v1.0.0")
        self.commit("v1.0.0", selftest=["FAIL  3 lines unreadable"])
        git(self.maker, "push", "-q", "origin", "main")
        git(self.clone, "pull", "-q")
        commit = self.release(selftest=["FAIL  4 lines unreadable", "OK    fine"])
        self.assertTrue(self.take()[0])
        self.assertEqual(self.head(), commit)

    def test_git_refusing_an_untracked_file_keeps_it(self):
        self.release(files={"extra.txt": "theirs\n"})
        put(os.path.join(self.clone, "extra.txt"), "mine\n")
        ok, message = self.take()
        self.assertFalse(ok)
        self.assertIn("git did not take the new files", message)
        self.assertIn("extra.txt", message)
        self.assertBefore()
        self.assertEqual(read(os.path.join(self.clone, "extra.txt")), "mine\n")

    def test_a_file_changed_after_the_look_is_kept(self):
        self.release(files={"notes.txt": "two\n"})
        up = self.offered()
        put(os.path.join(self.clone, "notes.txt"), "mine\n")
        ok, message = up.run(up.offer)
        self.assertFalse(ok)
        self.assertIn("never overwritten", message)
        self.assertEqual((self.head(), read(os.path.join(self.clone, "notes.txt"))), (self.old, "mine\n"))

    def test_a_file_changed_during_the_update_is_not_overwritten_on_the_way_back(self):
        commit = self.release(files={"notes.txt": "two\n"}, install=1)
        real = h.set_up

        def set_up(clone, python, install, wsl, *before, **say):
            if h.head(clone) == commit:
                put(os.path.join(clone, "notes.txt"), "mine\n")
            return real(clone, python, install, wsl, *before, **say)
        with unittest.mock.patch.object(h, "set_up", set_up):
            ok, message = self.take()
        self.assertFalse(ok)
        self.assertIn("git reset --keep " + self.old[:12], message)
        self.assertEqual(read(os.path.join(self.clone, "notes.txt")), "mine\n")

    def test_a_tag_moved_since_the_look(self):
        self.release()
        up = self.offered()
        git(self.maker, "commit", "-q", "--allow-empty", "-m", "moved")
        git(self.maker, "tag", "-f", "-a", "-m", "v1.1.0", "v1.1.0")
        git(self.maker, "push", "-q", "-f", "origin", "main", "refs/tags/v1.1.0")
        ok, message = up.run(up.offer)
        self.assertFalse(ok)
        self.assertIn("another commit than on origin", message)
        self.assertBefore()

    def test_wsl_that_does_not_answer_does_not_fail_the_update(self):
        commit = self.release(wsl=1, selftest=["FAIL  WSL commands differ"])
        with unittest.mock.patch.object(u.Updater, "wsl_pair", staticmethod(lambda: ["Distro", "someone"])):
            ok, message = self.take()
        self.assertTrue(ok, message)
        self.assertEqual(message, "WSL was not updated. Run: python tracker.py wsl-setup Distro someone")
        self.assertEqual(self.head(), commit)
        self.assertIn("wsl-setup v1.1.0", self.steps())

    def test_one_update_at_a_time_and_none_during_a_backup(self):
        self.release()
        up = self.offered()
        with u.update_lock():
            self.assertEqual(up.run(up.offer), (False, u.BUSY_UPDATE))
        backup = os.path.join(self.root, "backup")
        os.makedirs(os.path.join(backup, ".git"))
        with tracker_backup.lock(backup):
            self.assertEqual(up.run(up.offer), (False, u.BUSY_BACKUP))
        self.assertBefore()
        self.assertEqual(self.steps(), [])

    def test_the_update_holds_the_backup_lock(self):
        backup = os.path.join(self.root, "backup")
        os.makedirs(os.path.join(backup, ".git"))
        self.release()
        held = []

        def set_up(*a):
            try:
                with tracker_backup.lock(backup):
                    held.append(False)
            except RuntimeError:
                held.append(True)
            return "", ""
        with unittest.mock.patch.object(h, "set_up", set_up):
            self.take()
        self.assertEqual(held, [True])

    def test_a_copy_that_is_no_clone_asks_and_fetches_nothing(self):
        self.release()
        shutil.rmtree(os.path.join(self.clone, ".git"), onerror=lambda f, p, e: (os.chmod(p, 0o700), f(p)))
        git(self.root, "init", "-q")   # the copy now lies inside another repo
        git(self.root, "remote", "add", "origin", ADDRESS)
        asked = []
        up = u.Updater(self.clone, "v1.0.0", get=lambda *a: asked.append(a) or self.answer)
        up.check(manual=True)
        self.assertEqual((up.offer, asked), (None, []))
        self.assertIn("not a git clone", up.note)

    def test_a_second_updater_leaves_the_first_ones_state_alone(self):
        self.release()
        up = self.offered()
        u.write_state({"step": "merge", "tag": "v1.1.0", "told": False})
        with u.update_lock():
            self.assertEqual(up.run(up.offer), (False, u.BUSY_UPDATE))
            up.later()
        self.assertEqual(u.read_state(), {"step": "merge", "tag": "v1.1.0", "told": False})

    def test_wsl_that_was_not_updated_is_said_with_the_done_word(self):
        u.write_state({"step": "done", "tag": "v1.1.0", "told": False, "note": "Run: x"})
        self.assertEqual(self.updater().view()["note_done"], "Run: x")

    def test_the_state_is_with_the_shared_files(self):
        with unittest.mock.patch.object(t, "shared_path", lambda name: os.path.join(self.root, name)):
            self.assertEqual(u.state_path(), os.path.join(self.root, u.STATE_FILE))

    def test_the_session_variables_do_not_reach_the_steps(self):
        with unittest.mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "x", "CLAUDE_PID": "1"}):
            env = h.step_env()
        self.assertFalse({"CLAUDE_CODE_SESSION_ID", "CLAUDE_PID"} & set(env))

    def test_install_runs_with_the_console_python(self):
        self.assertEqual(u.console_python(os.path.join("d", "pythonw.exe")), os.path.join("d", "python.exe"))
        self.assertEqual(u.console_python("/usr/bin/python3"), "/usr/bin/python3")


class CutOff(Repo):
    """Ctrl+C, or a state that cannot be written, after the new files are there."""

    def ctrl_c_at(self, commit):
        real = h.set_up

        def set_up(clone, *args, **kw):
            if h.head(clone) == commit:
                raise KeyboardInterrupt
            return real(clone, *args, **kw)
        return unittest.mock.patch.object(h, "set_up", set_up)

    def test_ctrl_c_goes_back_and_is_passed_on(self):
        commit = self.release()
        up = self.offered()
        with self.ctrl_c_at(commit), self.assertRaises(KeyboardInterrupt):
            up.run(up.offer)
        s = u.read_state()
        self.assertEqual((self.head(), self.status(), s["step"]), (self.old, "", "failed"))
        self.assertIn("stopped", s["reason"])
        self.assertIn("The version from before is in place.", s["reason"])

    def test_ctrl_c_while_going_back(self):
        self.release(selftest=["FAIL  broken now"])
        up = self.offered()
        real = h.set_up

        def set_up(clone, *args, **kw):
            if h.head(clone) == self.old:
                raise KeyboardInterrupt
            return real(clone, *args, **kw)
        with unittest.mock.patch.object(h, "set_up", set_up), self.assertRaises(KeyboardInterrupt):
            up.run(up.offer)
        s = u.read_state()
        self.assertEqual((self.head(), s["step"], s["left"]), (self.old, "failed", "old"))
        self.assertIn("The version from before is in place.", s["reason"])
        self.assertIn("install may still be that of the new version", s["reason"])
        self.assertNotIn("nothing was changed", s["reason"])
        self.assertIsNone(u.unfinished(self.clone, 1))

    def test_ctrl_c_before_the_merge(self):
        self.release()
        up = self.offered()
        with unittest.mock.patch.object(u, "selftest", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            up.run(up.offer)
        s = u.read_state()
        self.assertEqual((self.head(), s["step"], s["left"]), (self.old, "failed", "old"))
        self.assertIn("The version from before is in place.", s["reason"])

    def test_the_command_says_what_is_left(self):
        commit = self.release()
        out = io.StringIO()
        with self.ctrl_c_at(commit), unittest.mock.patch("sys.stdout", out), \
                unittest.mock.patch("tracker_snapshot.running_version", lambda folder: "v1.0.0"):
            code = u.command(["--now"], clone=self.clone, get=lambda *a: self.answer, install=True)
        self.assertEqual((code, self.head()), (1, self.old), out.getvalue())
        self.assertIn("FAIL  stopped", out.getvalue())
        self.assertIn("The version from before is in place.", out.getvalue())

    def test_the_last_state_cannot_be_written(self):
        self.release()
        up = self.offered()
        real = u.write_state

        def write(data):
            if data.get("step") == "done":
                raise PermissionError("held")
            real(data)
        with unittest.mock.patch.object(u, "write_state", write):
            ok, message = up.run(up.offer)
        self.assertFalse(ok)
        self.assertEqual((self.head(), self.status()), (self.old, ""))
        self.assertIn("The version from before is in place.", message)
        self.assertNotIn("the files are those of", read(os.path.join(self.home, "tracker.log")))

    def test_the_helper_starts_the_old_server_also_when_it_cannot_write_the_state(self):
        commit = self.release()
        git(self.clone, "fetch", "-q", "origin", "main")
        git(self.clone, "merge", "-q", "--ff-only", commit)
        u.write_state({"step": "restart", "to": commit})
        spec = {"state": u.state_path(), "clone": self.clone, "from": self.old, "to": commit, "python": sys.executable,
                "install": False, "wsl": None, "old_pid": 0, "old_run": "old", "port": 1, "wait": 0,
                "log": os.path.join(self.home, "tracker.log")}
        started = []
        with unittest.mock.patch.object(h, "write_state", side_effect=PermissionError), \
                unittest.mock.patch.object(h, "ping", return_value=""), \
                unittest.mock.patch.object(h, "start_server", started.append):
            self.assertEqual(h.watch(spec, self.home), "went back")
        self.assertEqual((self.head(), len(started)), (self.old, 1))


class Finish(Repo):
    """The new files are there and the update to them did not finish: finishing it is offered, without GitHub."""

    def half(self, step="failed", selftest=(), **state):
        commit = self.release(selftest=selftest)
        git(self.clone, "fetch", "-q", "origin", "main")
        git(self.clone, "merge", "-q", "--ff-only", commit)
        u.write_state(dict({"step": step, "tag": "v1.1.0", "from": self.old, "to": commit, "url": "u",
                            "told": False, "left": "new", "merged": True}, **state))
        return commit

    def no_github(self):
        def get(*a):
            raise u.Refused("GitHub could not be reached (TimeoutError).")
        up = u.Updater(self.clone, "v1.1.0", get=get, install=True)
        up.check(manual=True)
        return up

    def test_it_is_offered_and_taking_it_finishes(self):
        commit = self.half()
        up = self.no_github()
        offer = up.view()["offer"]
        self.assertEqual((offer["tag"], offer["finish"], offer["cannot"], offer["url"]), ("v1.1.0", True, "", "u"))
        self.assertEqual(up.run(up.offer), (True, ""))
        self.assertEqual((self.head(), u.read_state()["step"]), (commit, "done"))
        self.assertIn("install v1.1.0", self.steps())

    def test_also_for_a_step_it_stopped_in(self):
        self.half("install")
        self.assertTrue(self.no_github().offer["finish"])
        with u.update_lock():
            self.assertIsNone(self.no_github().offer)

    def test_after_a_crash_as_the_next_server_shows_it(self):
        self.half("install")
        u.at_start(self.clone)
        up = self.no_github()
        view = up.view()
        self.assertEqual((view["offer"]["finish"], view["failed"]["tag"]), (True, "v1.1.0"))
        self.assertIn("Finish update", view["failed"]["reason"])
        self.assertNotIn("selftest", view["failed"]["reason"])
        up.later()   # one press puts away the word about it and the offer
        view = up.view()
        self.assertEqual((view["failed"], view["offer"]["later"]), (None, True))

    def test_a_finished_one_is_not_offered(self):
        self.half("done")
        self.assertIsNone(self.no_github().offer)

    def test_not_while_the_helper_goes_back(self):
        self.half("back", helper=os.getpid())
        self.assertIsNone(self.no_github().offer)

    def test_finishing_that_fails_goes_back_to_where_the_update_started(self):
        self.half(fails_before=[], selftest=["FAIL  broken now"])
        up = self.no_github()
        ok, message = up.run(up.offer)
        self.assertFalse(ok)
        self.assertIn("FAIL  broken now", message)
        self.assertIn("The version from before is in place.", message)
        self.assertEqual(self.head(), self.old)

    def test_without_a_start_to_go_back_to_the_files_stay(self):
        commit = self.half(selftest=["FAIL  broken now"], fails_before=[])
        aside = git(self.clone, "commit-tree", "HEAD^{tree}", "-m", "a commit that is not behind HEAD")
        u.write_state(dict(u.read_state(), **{"from": aside}))
        up = self.no_github()
        ok, message = up.run(up.offer)
        self.assertFalse(ok)
        self.assertIn("is not finished", message)
        self.assertEqual(self.head(), commit)
        self.assertTrue(up.offer["finish"])

    def test_a_changed_file_is_said(self):
        self.half()
        put(os.path.join(self.clone, "tracker.py"), "# mine\n")
        self.assertIn("never overwritten", self.no_github().offer["cannot"])

    def test_a_failure_that_left_the_new_files_turns_the_offer_into_finish(self):
        commit = self.release(files={"notes.txt": "two\n"}, install=1)
        up = self.offered()
        real = h.set_up

        def set_up(clone, *args, **kw):
            if h.head(clone) == commit:
                put(os.path.join(clone, "notes.txt"), "mine\n")   # reset --keep refuses
            return real(clone, *args, **kw)
        with unittest.mock.patch.object(h, "set_up", set_up):
            self.assertFalse(up.run(up.offer)[0])
        self.assertTrue(up.view()["offer"]["finish"])
        self.assertEqual(u.read_state()["fails_before"], [])

    def test_what_a_failed_update_leaves_in_the_state(self):
        commit = self.release(selftest=["FAIL  broken now"])
        up = self.offered()
        real = h.git

        def refused(clone, *args, **kw):
            if args[0] == "reset" and "--keep" in args:
                return subprocess.CompletedProcess(args, 1, "", "error: held")
            return real(clone, *args, **kw)
        with unittest.mock.patch.object(h, "git", refused):
            ok, message = up.run(up.offer)
        s = u.read_state()
        self.assertEqual((ok, self.head(), s["step"], s["left"], s["merged"]), (False, commit, "failed", "new", True))
        self.assertIn("The files are those of v1.1.0", message)
        self.assertIn("git reset --keep", message)
        self.assertNotIn("from before is in place", message)
        self.assertTrue(up.offer["finish"])

    def newer(self, **state):
        """half(), and then a release after the one that did not finish."""
        self.half(told=True, **state)
        commit = self.release("v1.2.0", files={"notes.txt": "three\n"})
        up = u.Updater(self.clone, "v1.1.0", get=lambda *a: self.answer, install=True)
        up.check(manual=True)
        return up, commit

    def shown(self, up):
        o = up.view()["offer"]
        return o["tag"], o["finish"], o["later"]

    def test_finishing_comes_first_until_it_is_put_away(self):
        up, commit = self.newer()
        self.assertEqual(self.shown(up), ("v1.1.0", True, False))
        self.assertTrue(up.later())
        up.check(manual=True)
        self.assertEqual(self.shown(up), ("v1.2.0", False, False))
        self.assertTrue(up.later())   # the newer one put away: finishing is shown again
        up.check(manual=True)
        self.assertEqual(self.shown(up), ("v1.1.0", True, False))

    def test_put_away_with_nothing_newer_or_no_github_it_stays_the_offer(self):
        self.half(told=True, later="v1.1.0")
        self.assertEqual(self.shown(self.no_github()), ("v1.1.0", True, True))
        up = u.Updater(self.clone, "v1.1.0", get=lambda *a: None, install=True)
        up.check(manual=True)
        self.assertEqual(self.shown(up), ("v1.1.0", True, True))

    def test_the_newer_one_can_be_taken(self):
        up, commit = self.newer(later="v1.1.0")
        self.assertEqual(up.run(up.offer), (True, ""))
        self.assertEqual((self.head(), u.read_state()["step"]), (commit, "done"))

    def test_a_newer_one_that_fails_goes_back_to_the_files_that_were_here(self):
        half = self.half(told=True, later="v1.1.0")
        self.release("v1.2.0", selftest=["FAIL  broken now"])
        up = u.Updater(self.clone, "v1.1.0", get=lambda *a: self.answer, install=True)
        up.check(manual=True)
        self.assertFalse(up.run(up.offer)[0])
        self.assertEqual(self.head(), half)

    def test_a_release_put_away_then_taken_and_cut_off_is_offered_to_finish(self):
        self.release()
        up = self.offered()
        self.assertTrue(up.later())
        with unittest.mock.patch.object(h, "set_up", side_effect=SystemExit), \
                unittest.mock.patch.object(h, "go_back", side_effect=SystemExit), self.assertRaises(SystemExit):
            up.run(up.offer)   # cut off: nothing says how it ended
        u.at_start(self.clone)
        self.release("v1.2.0", files={"notes.txt": "three\n"})
        up = u.Updater(self.clone, "v1.1.0", get=lambda *a: self.answer, install=True)
        up.check(manual=True)
        self.assertEqual(self.shown(up), ("v1.1.0", True, False))

    def test_a_refusal_does_not_keep_it_put_away(self):
        self.half(told=True, later="v1.1.0")
        up = self.no_github()
        with unittest.mock.patch.object(u, "backup_still", side_effect=u.Refused("a backup is running")):
            self.assertFalse(up.run(up.offer)[0])
        self.assertIsNone(u.read_state().get("later"))

    def test_a_failure_the_state_did_not_take_comes_before_an_older_done(self):
        self.release()
        up = self.offered()
        u.write_state({"step": "done", "tag": "v1.0.0", "told": False})
        with unittest.mock.patch.object(u, "write_state", side_effect=PermissionError("held")):
            self.assertFalse(up.run(up.offer)[0])
        view = up.view()
        self.assertEqual((view["failed"]["tag"], view["done"]), ("v1.1.0", ""))
        self.assertTrue(up.later())
        view = up.view()
        self.assertEqual((view["failed"], view["done"]), (None, "v1.0.0"))

    # C
    def test_killed_right_after_the_merge_a_finish_that_fails_goes_back(self):
        self.half("merge", merged=False, selftest=["FAIL  broken now"], fails_before=[])
        u.at_start(self.clone)
        up = self.no_github()
        self.assertFalse(up.run(up.offer)[0])
        self.assertEqual(self.head(), self.old)

    def test_merged_is_written_right_after_the_merge(self):
        self.release()
        up, seen, real = self.offered(), [], u.write_state

        def write(data):
            seen.append((data.get("step"), data.get("merged")))
            real(data)
        with unittest.mock.patch.object(u, "write_state", write):
            self.assertTrue(up.run(up.offer)[0])
        self.assertIn(("merge", True), seen)

    def test_after_a_clean_way_back_an_update_by_hand_is_not_called_unfinished(self):
        commit = self.release(selftest=["FAIL  broken now"])
        up = self.offered()
        self.assertFalse(up.run(up.offer)[0])
        self.assertEqual((self.head(), u.read_state()["left"]), (self.old, "old"))
        git(self.clone, "merge", "-q", "--ff-only", commit)
        self.assertIsNone(u.unfinished(self.clone, 1))
        u.at_start(self.clone)
        self.assertIsNone(self.no_github().offer)

    def test_an_update_to_files_already_here_is_refused(self):
        commit = self.release()
        up = self.offered()
        git(self.clone, "merge", "-q", "--ff-only", commit)
        before = self.steps()
        ok, message = up.run(up.offer)
        self.assertFalse(ok)
        self.assertIn("already on the files of v1.1.0", message)
        self.assertEqual((self.steps(), up.offer), (before, None))

    def test_the_command(self):
        commit = self.half()
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out), \
                unittest.mock.patch("tracker_snapshot.running_version", lambda folder: "v1.1.0"):
            self.assertEqual(u.command([], clone=self.clone, get=lambda *a: None, install=True), 0)
            self.assertIn("The update to v1.1.0 did not finish", out.getvalue())
            self.assertEqual(u.command(["--now"], clone=self.clone, get=lambda *a: None, install=True), 0)
        self.assertEqual((self.head(), u.read_state()["step"]), (commit, "done"), out.getvalue())


class OldInstallProblem(Repo):
    """install already exits non-zero, for a reason that was there before the update."""

    GONE = [1, "profile work: folder C:/gone does not exist; skipped (start Claude Code once)", "Session commands already up to date."]

    def setUp(self):
        super().setUp()
        git(self.maker, "tag", "-d", "v1.0.0")
        self.commit("v1.0.0", install=self.GONE)
        git(self.maker, "push", "-q", "origin", "main")
        git(self.clone, "pull", "-q")
        self.old = self.head()

    def take(self):
        up = self.offered()
        return up.run(up.offer)

    def test_the_same_exit_as_before_is_a_note(self):
        commit = self.release(install=self.GONE)
        ok, message = self.take()
        self.assertTrue(ok, message)
        self.assertEqual(self.head(), commit)
        self.assertIn("folder C:/gone does not exist", message)
        self.assertNotIn("up to date", message)

    def test_another_exit_code_or_a_crash_still_fails(self):
        for name, install, part in (("another code", [2, "usage: x"], "usage: x"), ("a crash", None, "install failed")):
            with self.subTest(name):
                self.setUp()
                if install is None:
                    self.release(files={"tracker.py": "import sys\nif sys.argv[1] == 'install':\n"
                                        "    raise RuntimeError('broken')\n"}, stub=False)
                else:
                    self.release(install=install)
                ok, message = self.take()
                self.assertFalse(ok)
                self.assertIn(part, message)
                self.assertEqual(self.head(), self.old)

    def test_the_same_exit_code_for_another_problem_fails(self):
        self.release(install=[1, "tracker-config.json: cannot be read"])
        ok, message = self.take()
        self.assertFalse(ok)
        self.assertIn("tracker-config.json", message)
        self.assertEqual(self.head(), self.old)

    def test_going_back_does_not_call_it_left_to_do(self):
        self.release(install=self.GONE, selftest=["FAIL  broken now"])
        ok, message = self.take()
        self.assertFalse(ok)
        self.assertTrue(message.endswith("The version from before is in place."), message)

    def test_the_helper_is_told(self):
        self.release(install=self.GONE)
        specs = []
        with unittest.mock.patch.object(u, "start_helper", lambda spec: specs.append(spec) or self.root):
            up = self.offered()
            ok, message = up.run(up.offer, {"run": "r", "pid": 1, "port": 1, "python": sys.executable})
        self.assertTrue(ok, message)
        self.assertEqual(specs[0]["install_before"], [1, h.norm(self.GONE[1])])


class ProblemLine(unittest.TestCase):
    def test_the_line_that_names_it(self):
        for out, part in (("profile work: folder C:/gone does not exist; skipped (start Claude Code once)\nHook set.", "does not exist"),
                          ("tracker-machine.json: a profile has no folder\nHook set.", "has no folder"),
                          ("Cannot read x/settings.json (bad); nothing changed. Fix it.\nWrote.", "Cannot read"),
                          ("the folder y is a target\nNothing installed or changed.", "is a target"),
                          ("something else\nthe last", "the last")):
            with self.subTest(part):
                self.assertIn(part, h.problem_line(out, ""))
        self.assertEqual(h.problem_line("x", "Traceback:\nValueError: y"), "ValueError: y")


class HalfMerged(Repo):
    """git writes files before it moves HEAD: a merge that failed or was killed leaves some new ones behind."""

    def setUp(self):
        super().setUp()
        self.new = self.release(files={"notes.txt": "two\n", "extra.txt": "added\n"})
        git(self.clone, "fetch", "-q", "origin", "main")

    def back(self):
        return h.go_back(self.clone, self.old, self.new, sys.executable, False, None)[0]

    def all_files(self):
        return git(self.clone, "status", "--porcelain")

    def write(self, name, text):
        with open(os.path.join(self.clone, name), "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def test_the_new_files_are_put_back(self):
        self.write("notes.txt", "two\n")
        self.write("extra.txt", "added\n")
        self.assertEqual(self.back(), "")
        self.assertEqual((self.all_files(), read(os.path.join(self.clone, "notes.txt"))), ("", "one\n"))
        self.assertFalse(os.path.exists(os.path.join(self.clone, "extra.txt")))

    def test_a_file_git_had_removed_but_not_yet_written_is_restored(self):
        os.remove(os.path.join(self.clone, "notes.txt"))
        self.assertEqual(h.files_are(self.clone, self.old, self.new), "mixed")
        self.assertEqual(self.back(), "")
        self.assertEqual(read(os.path.join(self.clone, "notes.txt")), "one\n")
        self.assertEqual(h.files_are(self.clone, self.old, self.new), "old")

    def test_when_git_cannot_say_which_files_are_new_nothing_is_run(self):
        with unittest.mock.patch.object(h, "changed", lambda *a: None), unittest.mock.patch.object(h, "set_up") as ran:
            detail, setup = h.go_back(self.clone, self.old, self.new, sys.executable, True, None)
        self.assertIn("git cannot say", detail)
        self.assertIsNone(setup)
        ran.assert_not_called()

    def test_also_when_the_index_has_them(self):
        git(self.clone, "checkout", "-q", self.new, "--", "notes.txt", "extra.txt")
        self.assertEqual((self.back(), self.all_files()), ("", ""))

    def test_with_windows_line_ends(self):
        git(self.clone, "config", "core.autocrlf", "true")
        self.write("notes.txt", "two\r\n")
        self.assertEqual(self.back(), "")
        with open(os.path.join(self.clone, "notes.txt"), "rb") as f:
            self.assertEqual(f.read(), b"one\r\n")

    def test_what_is_neither_is_left_and_named(self):
        self.write("notes.txt", "mine\n")
        self.write("extra.txt", "added\n")
        left = self.back()
        self.assertIn("Left as found", left)
        self.assertIn("notes.txt", left)
        self.assertEqual(h.files_are(self.clone, self.old, self.new), "mixed")
        self.assertEqual(read(os.path.join(self.clone, "notes.txt")), "mine\n")
        self.assertFalse(os.path.exists(os.path.join(self.clone, "extra.txt")))

    def test_a_file_of_yours_where_git_refused_the_merge_is_not_called_mixed(self):
        self.write("extra.txt", "mine\n")
        self.assertEqual(self.back(), "")
        self.assertEqual(read(os.path.join(self.clone, "extra.txt")), "mine\n")

    def test_a_lock_git_left_is_named_and_kept(self):
        self.write("notes.txt", "two\n")
        lock = os.path.join(self.clone, ".git", "index.lock")
        put(lock, "")
        left = self.back()
        self.assertIn("index.lock", left)
        self.assertTrue(os.path.isfile(lock))
        self.assertEqual(read(os.path.join(self.clone, "notes.txt")), "one\n")


class Lock(Repo):
    def test_it_is_freed_before_the_file_is_closed(self):
        done = []
        real_close = os.close
        with unittest.mock.patch.object(u, "_unlock", lambda fd: done.append("unlock"), create=True), \
                unittest.mock.patch.object(u.os, "close", lambda fd: done.append("close") or real_close(fd)):
            with u.update_lock():
                pass
        self.assertEqual(done, ["unlock", "close"])

    def test_one_that_was_not_obtained_is_not_freed(self):
        done = []
        with u.update_lock():
            with unittest.mock.patch.object(u, "_unlock", done.append, create=True), self.assertRaises(u.Refused):
                with u.update_lock():
                    pass
        self.assertEqual(done, [])


class Later(Repo):
    def test_later_hides_the_offer_until_the_next_release(self):
        self.release()
        up = self.offered()
        up.later()
        self.assertTrue(up.view()["offer"]["later"])
        self.assertTrue(self.offered().view()["offer"]["later"])   # also for the next server run
        self.release("v1.2.0")
        self.assertFalse(self.offered().view()["offer"]["later"])

    def test_the_word_about_an_update_is_said_until_it_is_put_away(self):
        u.write_state({"step": "done", "tag": "v1.1.0", "told": False})
        up = self.updater()
        self.assertEqual((up.view()["done"], up.view()["done"]), ("v1.1.0", "v1.1.0"))
        up.later()
        self.assertEqual(up.view()["done"], "")

    def test_a_failure_put_away_takes_the_offer_with_it(self):
        self.release()
        up = self.offered()
        u.write_state({"step": "failed", "tag": "v1.1.0", "reason": "why", "url": "u", "told": False})
        self.assertEqual(up.view()["failed"], {"tag": "v1.1.0", "reason": "why", "url": "u"})
        up.later()
        self.assertEqual((up.view()["failed"], up.view()["offer"]["later"]), (None, True))

    def test_a_state_file_that_is_nonsense(self):
        put(u.state_path(), "[1")
        self.assertEqual(self.updater().view()["failed"], None)


class AtStart(Repo):
    """The state an update left, as the next page server finds it."""

    def start(self, step, **more):
        u.write_state({"step": step, "tag": "v1.1.0", "from": self.old, "to": "f" * 40, **more})
        u.at_start(self.clone)
        return u.read_state()

    def test_after_the_restart(self):
        s = self.start("restart", to=self.old)
        self.assertEqual((s["step"], s["told"]), ("done", False))
        s = self.start("restart")
        self.assertEqual(s["step"], "failed")

    def test_a_crash_says_which_step_and_what_is_here(self):
        commit = self.release()
        git(self.clone, "fetch", "-q", "origin", "main")
        for step in ("checking", "merge", "install", "selftest", "back"):
            with self.subTest(step):
                s = self.start(step, to=commit)
                self.assertEqual((s["step"], s["left"]), ("failed", "old"))
                self.assertIn(f'during the step "{step}"', s["reason"])
                self.assertIn("The version from before is in place.", s["reason"])
        self.assertEqual(self.head(), self.old)
        git(self.clone, "merge", "-q", "--ff-only", commit)
        s = self.start("install", to=commit, merged=True)
        self.assertIn("The files are those of v1.1.0", s["reason"])
        self.assertIn("Press Finish update", s["reason"])
        s = self.start("install")   # a commit nobody has
        self.assertEqual(s["left"], "unknown")
        self.assertIn("cannot be told", s["reason"])

    def test_a_crash_inside_the_merge_says_that_files_are_mixed(self):
        commit = self.release(files={"notes.txt": "two\n"})
        git(self.clone, "fetch", "-q", "origin", "main")
        put(os.path.join(self.clone, "notes.txt"), "two\n")
        s = self.start("merge", to=commit)
        self.assertEqual(s["left"], "mixed")
        self.assertIn("The files are mixed", s["reason"])
        self.assertEqual(read(os.path.join(self.clone, "notes.txt")), "two\n")   # it only says

    def test_what_cannot_be_written_is_handed_back(self):
        u.write_state({"step": "install", "tag": "v1.1.0", "from": self.old, "to": "f" * 40})
        with unittest.mock.patch.object(u, "write_state", side_effect=PermissionError):
            said = u.at_start(self.clone)
        self.assertEqual(said["tag"], "v1.1.0")
        self.assertIn('during the step "install"', said["reason"])

    def test_an_update_still_going_on_is_left_alone(self):
        with u.update_lock():
            self.assertEqual(self.start("install")["step"], "install")
        self.assertEqual(self.start("back", helper=os.getpid())["step"], "back")

    def test_a_finished_one_stays(self):
        for step in ("done", "failed"):
            self.assertEqual(self.start(step)["step"], step)


PINGS = '''
import http.server
class P(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers()
        self.wfile.write(json.dumps({"app": "claude-tracker", "run": "new"}).encode())
    def log_message(self, *a):
        pass
http.server.HTTPServer(("127.0.0.1", int(os.environ["TRACKER_PORT"])), P).serve_forever()
'''


class Helper(Repo):
    """The process that waits for the new page server, run as the server runs it: from a temp folder."""

    def setUp(self):
        super().setUp()
        self.new = self.release(files={"notes.txt": "two\n"})
        git(self.clone, "fetch", "-q", "origin", "main")
        self.port = free_port()
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_PORT": str(self.port)})
        env.start()
        self.addCleanup(env.stop)
        self.server = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
        self.addCleanup(self.end_server)
        u.write_state({"step": "merge", "tag": "v1.1.0", "from": self.old, "to": self.new})

    def end_server(self):
        if self.server.poll() is None:
            self.server.stdin.close()
            self.server.wait(30)

    def start(self, wait=2):
        spec = {"clone": self.clone, "state": u.state_path(), "from": self.old, "to": self.new,
                "python": sys.executable, "server_python": sys.executable, "install": True, "wsl": None,
                "port": self.port, "old_run": "old", "old_pid": self.server.pid, "wait": wait,
                "log": os.path.join(self.home, "tracker.log"), "restart_log": os.path.join(self.home, "restart.log")}
        self.folder = u.start_helper(spec)
        self.assertNotIn(os.path.normcase(self.clone), os.path.normcase(self.folder))

    def merge(self, step="restart"):
        git(self.clone, "merge", "-q", "--ff-only", self.new)
        u.write_state(dict(u.read_state(), step=step))

    def ended(self, limit=180):   # only bounds a failure: a start can take seconds on a busy computer
        end = time.monotonic() + limit
        while os.path.exists(self.folder) and time.monotonic() < end:
            time.sleep(0.1)
        self.assertFalse(os.path.exists(self.folder), "the helper did not end")
        return read(os.path.join(self.home, "tracker.log"))

    def went_back(self):
        log = self.ended()
        s = u.read_state()
        self.assertEqual((self.head(), self.status(), s["step"]), (self.old, "", "failed"), log)
        self.assertIn("did not start within", s["reason"])
        end = time.monotonic() + 120
        while "serve v1.0.0" not in self.steps() and time.monotonic() < end:
            time.sleep(0.1)
        self.assertEqual(self.steps()[-2:], ["install v1.0.0", "serve v1.0.0"])

    def test_no_new_server_puts_the_old_one_back_and_starts_it(self):
        self.start()
        self.merge()
        time.sleep(3)
        self.assertEqual(self.head(), self.new)   # the old server is still there: nothing is done yet
        self.end_server()
        self.went_back()

    def test_a_new_server_that_hangs_is_ended(self):
        self.start()
        self.merge()
        hung = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        self.addCleanup(lambda: (hung.poll() is None and hung.kill(), hung.wait(30)))
        put(os.path.join(self.folder, h.PID_FILE), str(hung.pid))
        self.end_server()
        self.went_back()
        self.assertIsNotNone(hung.wait(30))

    def test_a_new_server_that_answers(self):
        self.start(wait=30)
        self.merge()
        new = subprocess.Popen([sys.executable, "-c", "import json, os\n" + PINGS])
        self.addCleanup(lambda: (new.kill(), new.wait(30)))
        self.end_server()
        self.assertIn("the new version answers", self.ended())
        self.assertEqual((self.head(), u.read_state()["step"]), (self.new, "restart"))

    def test_a_state_that_cannot_be_read_for_a_moment_is_looked_at_again(self):
        self.start()
        put(u.state_path(), "")
        time.sleep(2)
        self.assertTrue(os.path.exists(self.folder))
        u.write_state({"step": "failed", "to": self.new})
        self.assertIn("ended by the server", self.ended())

    def test_a_new_server_that_answers_counts_while_the_old_one_still_ends(self):
        self.start(wait=30)
        self.merge()
        new = subprocess.Popen([sys.executable, "-c", "import json, os\n" + PINGS])
        self.addCleanup(lambda: (new.kill(), new.wait(30)))
        self.assertIn("the new version answers", self.ended(120))   # the old server's process is still there
        self.assertEqual(self.head(), self.new)

    def test_what_a_server_wrote_before_it_ended_is_read(self):
        spec = {"state": u.state_path(), "to": self.new, "old_pid": 1, "old_run": "old", "port": 1, "wait": 30}

        def ends(pid):   # it writes its last step and ends, at the moment it is asked about
            u.write_state(dict(u.read_state(), step="restart"))
            return False
        with unittest.mock.patch.object(h, "alive", ends), \
                unittest.mock.patch.object(h, "ping", side_effect=["", "new"]):
            self.assertEqual(h.watch(spec, self.home), "the new version answers")

    def test_a_state_file_missing_for_one_look_does_not_end_the_helper(self):
        spec = {"state": u.state_path(), "to": self.new, "old_pid": 1, "old_run": "old", "port": 1, "wait": 30}
        looks = []

        def alive(pid):
            looks.append(pid)
            if len(looks) == 1:
                os.remove(u.state_path())
                return True
            u.write_state({"step": "restart", "to": self.new})
            return False
        with unittest.mock.patch.object(h, "alive", alive), unittest.mock.patch.object(h, "ping", return_value="new"):
            self.assertEqual(h.watch(spec, self.home), "the new version answers")

    def test_a_state_file_that_is_gone_ends_the_helper(self):
        self.start()
        os.remove(u.state_path())
        self.assertIn("the state is gone", self.ended(120))

    def test_a_failure_the_old_server_dealt_with(self):
        self.start()
        u.write_state(dict(u.read_state(), step="failed"))
        self.assertIn("ended by the server", self.ended())
        self.assertEqual(self.steps(), [])

    def test_a_server_that_ends_during_the_update_is_not_guessed_at(self):
        self.start()
        self.merge(step="install")
        self.end_server()
        self.assertIn("left as it is", self.ended())
        self.assertEqual((self.head(), self.steps()), (self.new, []))


class Command(Repo):
    def run_command(self, *args, running=lambda: False, version="v1.0.0"):
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out), unittest.mock.patch("tracker_snapshot.running_version",
                                                                         lambda folder: version):
            code = u.command(list(args), clone=self.clone, get=lambda *a: self.answer, running=running, install=True)
        return code, out.getvalue()

    def test_it_says_and_changes_nothing(self):
        self.release()
        code, out = self.run_command()
        self.assertEqual(code, 0, out)
        for part in ("this computer runs v1.0.0", "New software is available: v1.1.0",
                     "releases/tag/v1.1.0", "python tracker.py update --now"):
            self.assertIn(part, out)
        self.assertEqual(self.head(), self.old)
        self.answer = None
        self.assertEqual(self.run_command(), (0, out.split("INFO")[0] + "INFO  this computer runs v1.0.0\nOK    "
                                              + u.NO_RELEASE + "\n"))

    def test_now(self):
        commit = self.release()
        code, out = self.run_command("--now")
        self.assertEqual((code, self.head()), (0, commit), out)
        self.assertIn("OK    Updated to v1.1.0. Restart open Claude Code sessions", out)

    def test_now_with_a_page_server_running_is_refused(self):
        self.release()
        code, out = self.run_command("--now", running=lambda: True)
        self.assertEqual((code, self.head()), (1, self.old))
        self.assertIn("press Update now on the sessions page", out)

    def test_a_release_that_breaks_the_link_wants_all(self):
        commit = self.release(files={"link-version": "2\n"})
        code, out = self.run_command("--now")
        self.assertEqual((code, self.head()), (1, self.old), out)
        self.assertIn("Update all your computers together", out)
        self.assertEqual(self.run_command("--now", "--all")[0], 0)
        self.assertEqual(self.head(), commit)

    def test_failures_exit_1(self):
        self.release(install=1)
        code, out = self.run_command("--now")
        self.assertEqual(code, 1)
        self.assertIn("FAIL  install failed", out)
        git(self.clone, "switch", "-q", "-c", "mine")
        self.assertEqual(self.run_command("--now")[0], 1)

    def test_other_words(self):
        self.assertEqual(self.run_command("now")[0], 2)


HOLDS = '''import subprocess, sys, time
g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdout=sys.stdout, stderr=sys.stderr)
open("grandchild.pid", "w").write(str(g.pid))
time.sleep(float(sys.argv[1]))
'''


class Limits(unittest.TestCase):
    """A step's time limit holds, and ends what the step started, also when a grandchild keeps the output open."""

    def test_a_grandchild_that_holds_the_output(self):
        for name, child_waits in (("the child waits", 60), ("the child has ended", 0)):
            with self.subTest(name):
                folder = tempfile.mkdtemp(prefix="tracker-update-test-")
                self.addCleanup(shutil.rmtree, folder, True)
                put(os.path.join(folder, "tracker.py"), HOLDS)
                pid_file = os.path.join(folder, "grandchild.pid")
                self.addCleanup(lambda f=pid_file: os.path.isfile(f) and h.stop(int(read(f))))
                start = time.monotonic()
                code, out, err = h.tracker(folder, sys.executable, [str(child_waits)], timeout=3)
                self.assertEqual(code, -1)
                self.assertLess(time.monotonic() - start, 35)
                if os.name != "nt" or child_waits:   # Windows cannot find a grandchild whose parent has ended
                    end = time.monotonic() + 10
                    while h.alive(int(read(pid_file))) and time.monotonic() < end:
                        time.sleep(0.1)
                    self.assertFalse(h.alive(int(read(pid_file))), "the grandchild still runs")


class Guard(unittest.TestCase):
    """safe_home: a git write aimed at the checkout under test is refused, whatever folder the command names."""

    def test_which_commands_count_as_a_write_to_the_checkout(self):
        inside = os.path.join(ROOT, "tests")
        writes = ((["git", "-C", ROOT, "fetch", "origin"], None), (["git", "merge", "--ff-only", "x"], ROOT),
                  (["git", "-C", inside, "-c", "a.b=c", "reset", "--keep", "x"], None),
                  (["git", "-C", ROOT, "tag", "v9.9.9"], None),
                  (["git", "--git-dir", os.path.join(ROOT, ".git"), "update-ref", "refs/x", "HEAD"], None))
        reads = ((["git", "-C", ROOT, "rev-parse", "HEAD"], None), (["git", "status"], ROOT),
                 (["git", "-C", tempfile.gettempdir(), "fetch"], None), ([sys.executable, "fetch"], ROOT),
                 (["git", "init", "-q", os.path.join(tempfile.gettempdir(), "x")], ROOT))
        for table, want in ((writes, True), (reads, False)):
            for args, cwd in table:
                for form in (args, subprocess.list2cmdline(args)):   # Windows hands the hook one string
                    self.assertEqual(safe_home.git_write_to_checkout(form, cwd), want, form)

    def test_a_real_command_is_refused(self):
        with unittest.mock.patch.dict(os.environ, {"TRACKER_TEST_REFUSED": ""}):
            with self.assertRaises(PermissionError):   # only lists: harmless should the guard ever not fire
                subprocess.run(["git", "-C", ROOT, "tag", "--list"], capture_output=True)
        subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True)


if __name__ == "__main__":
    unittest.main()
