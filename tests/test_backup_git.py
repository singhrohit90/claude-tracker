"""Tests for the backup's git steps (tracker_backup.py; phase 6, plan 06-01) and the shared backup fixtures.
Run: python -m unittest discover -s tests -p "test_backup_git.py"

Every test runs the real git against local bare repos made in its own temp folder (tests/backup_fixtures.py): no
network remote. TRACKER_HOME points into a temp folder for the whole module, CLAUDE_CONFIG_DIR, GIT_DIR,
GIT_WORK_TREE and GIT_INDEX_FILE are removed and a made-up git identity is set, so nothing here reads or writes the
real ~/.claude and no test opens a port. Machine ids are made up (m1, m2).
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import backup_fixtures as bf  # noqa: E402

try:
    import tracker_backup as tb  # noqa: E402
except ImportError:
    tb = None

M1 = "machines/m1/session-events.jsonl"
M2 = "machines/m2/session-events.jsonl"

_MODULE_ENV = None
_MODULE_TMP = None


def setUpModule():
    global _MODULE_ENV, _MODULE_TMP
    _MODULE_TMP = tempfile.mkdtemp(prefix="tracker-backup-git-")
    _MODULE_ENV = unittest.mock.patch.dict(os.environ)
    _MODULE_ENV.start()
    os.environ["TRACKER_HOME"] = _MODULE_TMP
    for name in ("CLAUDE_CONFIG_DIR", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        os.environ.pop(name, None)
    os.environ.update(bf.IDENT)


def tearDownModule():
    _MODULE_ENV.stop()
    shutil.rmtree(_MODULE_TMP, ignore_errors=True)


class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(prefix="tracker-backup-")
        self.addCleanup(td.cleanup)
        self.tmp = os.path.realpath(td.name)

    def inside(self, path):
        """Fail unless path is inside this test's temp folder."""
        p = os.path.normcase(os.path.realpath(path))
        self.assertEqual(os.path.commonpath([p, os.path.normcase(self.tmp)]), os.path.normcase(self.tmp),
                         "a repo outside the test's temp folder")
        return path

    def need(self, *names):
        if tb is None:
            self.fail("tracker_backup.py is missing")
        for name in names:
            if not hasattr(tb, name):
                self.fail("tracker_backup.%s is missing" % name)

    def clone(self, remote, name):
        return bf.make_clone(remote, self.inside(os.path.join(self.tmp, name)))

    def repo(self, seed=True, name="clone"):
        """(remote, clone, branch): a bare remote (seeded with README.md "base" by another machine when seed) and a
        clone of it; the branch name is read from the clone."""
        remote = self.inside(bf.make_remote(self.tmp))
        if seed:
            bf.push_from_other(remote, self.tmp, {"README.md": "base\n"})
        clone = self.clone(remote, name)
        return remote, clone, bf.branch_of(clone)

    def write(self, clone, rel, text):
        path = os.path.join(clone, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return path

    def head(self, d, ref="HEAD"):
        return bf.run_git("-C", d, "rev-parse", "--verify", ref).strip()

    def has_ref(self, d, ref):
        return subprocess.run(["git", "-C", d, "rev-parse", "-q", "--verify", ref],
                              capture_output=True).returncode == 0

    def status(self, d):
        return bf.run_git("-C", d, "status", "--porcelain")

    def rebase_dirs(self, d):
        return [n for n in ("rebase-merge", "rebase-apply") if os.path.exists(os.path.join(d, ".git", n))]

    def recorder(self):
        """Wrap tb.git, so the git calls the module makes are listed (the real git still runs)."""
        return unittest.mock.patch.object(tb, "git", wraps=tb.git)

    def calls(self, mock, verb):
        return [c.args for c in mock.call_args_list if verb in c.args]

    def pushes(self, mock):
        return self.calls(mock, "push")

    def blob(self, remote, spec):
        return subprocess.run(["git", "--git-dir", remote, "cat-file", "blob", spec],
                              capture_output=True, check=True).stdout

    def png(self, data, name="shot.png"):
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def move_away(self, remote):
        for wait in (0.2, 0.5, 1, 2, 4, 0):   # Windows: a scanner may hold a file in it for a moment
            try:
                return os.rename(remote, remote + ".gone")
            except PermissionError:
                if not wait:
                    raise
                time.sleep(wait)


class Tracer(Base):
    def test_a_written_file_is_committed_and_pushed(self):
        self.need()
        remote, d, b = self.repo(seed=False)
        self.write(d, M1, '{"a": 1}\n')
        with tb.lock(d):
            self.assertEqual(tb.recover(d), "")
            self.assertEqual(tb.current_branch(d), b)
            self.assertEqual(tb.sync(d, b), (False, ""))
            self.assertEqual(tb.commit(d, [M1], "backup t1"), M1)
            self.assertEqual(tb.push(d, b), "pushed")
        self.assertEqual(bf.remote_files(remote, "refs/heads/" + b), [M1])
        self.assertEqual(bf.remote_text(remote, "refs/heads/%s:%s" % (b, M1)), '{"a": 1}\n')
        with tb.lock(d):
            self.assertEqual(tb.commit(d, [M1], "backup t2"), "")
            self.assertEqual(tb.push(d, b), "pushed")
            self.assertEqual(bf.remote_count(remote, "refs/heads/" + b), 1)
            self.assertEqual(tb.sync(d, b), (True, ""))


class GitHelper(Base):
    def test_git_runs_windowless_and_never_prompts(self):
        self.need("git", "GIT_TIMEOUT")
        remote, d, b = self.repo(seed=False)
        r = tb.git(d, "-c", "alias.e=!env", "e")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsInstance(r.stdout, bytes)
        lines = r.stdout.decode("utf-8", errors="replace").splitlines()
        for want in ("GIT_TERMINAL_PROMPT=0", "GCM_INTERACTIVE=0", "GIT_EDITOR=true"):
            self.assertIn(want, lines)
        with unittest.mock.patch.object(tb.subprocess, "run", wraps=subprocess.run) as run:
            r = tb.git(d, "var", "GIT_EDITOR")
        self.assertEqual(run.call_count, 1)
        args, kw = run.call_args
        self.assertEqual(args[0], ["git", "-C", d, "-c", "gc.autoDetach=false", "var", "GIT_EDITOR"])
        self.assertEqual(tb.GIT_TIMEOUT, 120)
        self.assertEqual(kw["timeout"], 120)
        self.assertEqual(kw["creationflags"], 0x08000000 if os.name == "nt" else 0)
        self.assertIsInstance(r.stdout, bytes)
        self.assertEqual(r.stdout.strip(), b"true")

    def test_the_module_and_fixtures_load_only_the_standard_library(self):
        code = (
            "import json, sys\n"
            "sys.path[:0] = [sys.argv[1], sys.argv[2]]\n"
            "before = set(sys.modules)\n"
            "import tracker_backup, backup_fixtures\n"
            "added = sorted(m for m in set(sys.modules) - before\n"
            "               if m.split('.')[0] not in sys.stdlib_module_names\n"
            "               and m not in ('tracker_backup', 'backup_fixtures'))\n"
            "own = ('tracker', 'tracker_web', 'tracker_hub', 'tracker_push', 'tracker_snapshot')\n"
            "print(json.dumps([added, sorted(m for m in own if m in sys.modules)]))\n"
        )
        r = subprocess.run([sys.executable, "-I", "-S", "-c", code, ROOT, HERE], cwd=ROOT,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1]), [[], []])


class Lock(Base):
    def test_a_second_backup_is_refused_while_one_runs(self):
        self.need("lock", "BUSY", "LOCK_FILE")
        self.assertEqual(tb.BUSY, "another backup is running")
        self.assertEqual(tb.LOCK_FILE, "tracker-backup.lock")
        remote, d, b = self.repo()
        with tb.lock(d):
            self.assertTrue(os.path.exists(os.path.join(d, ".git", "tracker-backup.lock")))
            with self.assertRaises(RuntimeError) as cm:
                with tb.lock(d):
                    self.fail("a second lock was taken")
            self.assertEqual(str(cm.exception), tb.BUSY)
        with tb.lock(d):
            pass
        self.assertEqual(self.status(d), "")

    def test_the_lock_is_freed_when_the_body_raises(self):
        self.need("lock")
        remote, d, b = self.repo()
        with self.assertRaises(ValueError):
            with tb.lock(d):
                raise ValueError("the body failed")
        with tb.lock(d):
            pass

    def _kill(self, p):
        if p.poll() is None:
            p.kill()
        p.wait(30)
        p.stdout.close()

    def test_a_lock_held_by_another_process_is_freed_when_it_is_killed(self):
        self.need("lock", "BUSY")
        remote, d, b = self.repo()
        code = (
            "import sys, time\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import tracker_backup\n"
            "with tracker_backup.lock(sys.argv[2]):\n"
            "    print('held', flush=True)\n"
            "    time.sleep(120)\n"
        )
        p = subprocess.Popen([sys.executable, "-c", code, ROOT, d], cwd=ROOT,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.addCleanup(self._kill, p)   # runs before the temp folder's cleanup (last in, first out)
        self.assertEqual(p.stdout.readline().strip(), b"held")
        with self.assertRaises(RuntimeError) as cm:
            with tb.lock(d):
                self.fail("the lock was taken while another process held it")
        self.assertEqual(str(cm.exception), tb.BUSY)
        p.kill()
        p.wait(30)
        deadline = time.monotonic() + 10
        while True:
            try:
                with tb.lock(d):
                    break
            except RuntimeError:
                if time.monotonic() > deadline:
                    self.fail("the lock of a killed process was not freed within 10 s")
                time.sleep(0.1)


class Commit(Base):
    def test_only_the_listed_files_are_staged(self):
        self.need("commit")
        remote, d, b = self.repo()
        self.write(d, "stray.txt", "a file the user dropped here\n")
        self.write(d, "README.md", "base\nchanged by hand\n")
        self.write(d, M1, '{"a": 1}\n')
        before = self.head(d)
        self.assertEqual(tb.commit(d, [M1], "backup t1"), M1)
        self.assertEqual(self.head(d, "HEAD~1"), before)
        changed = bf.run_git("-C", d, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").split()
        self.assertEqual(changed, [M1])
        lines = self.status(d).splitlines()
        self.assertIn("?? stray.txt", lines)
        self.assertIn(" M README.md", lines)

    def test_nothing_to_commit_returns_empty_and_an_unborn_push_does_nothing(self):
        self.need("commit", "push")
        remote, d, b = self.repo()
        self.assertEqual(tb.commit(d, [], "backup t1"), "")
        self.assertEqual(tb.commit(d, ["README.md"], "backup t2"), "")
        self.assertEqual(bf.run_git("-C", d, "rev-list", "--count", "HEAD").strip(), "1")
        empty = self.inside(bf.make_remote(self.tmp, "empty.git"))
        d2 = self.clone(empty, "clone2")
        self.assertEqual(tb.push(d2, bf.branch_of(d2)), "")
        self.assertEqual(bf.run_git("--git-dir", empty, "for-each-ref", "refs/heads"), "")

    def test_a_leftover_index_lock_is_reported(self):
        self.need("commit")
        remote, d, b = self.repo()
        self.write(d, M1, '{"a": 1}\n')
        leftover = os.path.join(d, ".git", "index.lock")
        open(leftover, "w").close()
        with self.assertRaises(RuntimeError) as cm:
            tb.commit(d, [M1], "backup t1")
        self.assertTrue(str(cm.exception).startswith("commit failed: "), str(cm.exception))
        os.remove(leftover)
        self.assertEqual(tb.commit(d, [M1], "backup t1"), M1)


class Fixtures(Base):
    def test_make_remote_and_make_clone_stay_local(self):
        remote = bf.make_remote(self.tmp)
        self.assertEqual(remote, os.path.join(self.tmp, "remote.git"))
        self.assertEqual(bf.run_git("--git-dir", remote, "rev-parse", "--is-bare-repository").strip(), "true")
        clone = bf.make_clone(remote, os.path.join(self.tmp, "clone"))
        self.assertEqual(clone, os.path.join(self.tmp, "clone"))
        url = bf.run_git("-C", clone, "config", "--get", "remote.origin.url").strip()
        self.assertNotIn("://", url)
        self.assertEqual(os.path.normcase(os.path.abspath(url)), os.path.normcase(remote))
        self.inside(url)
        self.assertEqual(bf.branch_of(clone), bf.run_git("-C", clone, "symbolic-ref", "--short", "HEAD").strip())

    def test_write_machine_keeps_every_other_key(self):
        home = os.path.join(self.tmp, "home")
        path = bf.write_machine(home, "m1")
        self.assertEqual(path, os.path.join(home, "tracker-machine.json"))
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"id": "m1"})
        old = {"label": "old desk", "id": "m0", "profiles": [{"dir": "p", "label": "work"}], "later_key": 5}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(old, f)
        bf.write_machine(home, "m2", label="desk", timezone="UTC")
        with open(path, "rb") as f:
            raw = f.read()
        self.assertNotIn(b"\r\n", raw)
        obj = json.loads(raw.decode("utf-8"))
        self.assertEqual(list(obj), ["label", "id", "profiles", "later_key", "timezone"])
        self.assertEqual(obj, {"label": "desk", "id": "m2", "profiles": [{"dir": "p", "label": "work"}],
                               "later_key": 5, "timezone": "UTC"})
        bf.write_machine(home, "m1")   # no label given: the label stays
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["label"], "desk")

    def test_push_from_other_and_the_remote_readers(self):
        remote = bf.make_remote(self.tmp)
        text = "caf\u00e9 \u2713 \u65e5\u672c\n"
        tip = bf.push_from_other(remote, self.tmp, {"README.md": "base\n", "machines/m2/notes.txt": text},
                                 message="first other")
        self.assertEqual(bf.run_git("--git-dir", remote, "rev-parse", "HEAD").strip(), tip)
        self.assertEqual(bf.remote_files(remote), ["README.md", "machines/m2/notes.txt"])
        self.assertEqual(bf.remote_text(remote, "HEAD:machines/m2/notes.txt"), text)
        self.assertEqual(bf.remote_count(remote, "HEAD"), 1)
        self.assertEqual(bf.run_git("--git-dir", remote, "log", "-1", "--format=%s", "HEAD").strip(), "first other")
        tip2 = bf.push_from_other(remote, self.tmp, {"machines/m2/more.txt": "more\n"})
        self.assertNotEqual(tip2, tip)
        self.assertEqual(bf.run_git("--git-dir", remote, "rev-parse", "HEAD").strip(), tip2)
        self.assertEqual(bf.remote_count(remote, "HEAD"), 2)
        self.assertEqual(bf.run_git("--git-dir", remote, "log", "-1", "--format=%s", "HEAD").strip(),
                         "other machine")

    def test_seed_v1_pushes_the_v1_layout_byte_for_byte(self):
        remote = bf.make_remote(self.tmp)
        readme = "# Backup \u2713\n\nmade up\n"
        got = bf.seed_v1(remote, self.tmp, readme)
        self.assertEqual(sorted(got), sorted([
            "session-events.jsonl", "session-intent.jsonl", "tracker-legacy.json", "tracker-comments.json",
            "wsl/session-events.jsonl", "phone-view.png", "README.md"]))
        for rel, data in got.items():
            with self.subTest(rel=rel):
                self.assertEqual(self.blob(remote, "HEAD:" + rel), data)
        self.assertTrue(got["phone-view.png"].startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIn(b"\x00", got["phone-view.png"])
        self.assertEqual(got["README.md"], readme.encode("utf-8"))
        self.assertEqual(sorted(bf.remote_files(remote)), sorted(got))

    def test_remote_blobs_reads_every_ref_and_work_files_skips_git(self):
        remote, d, b = self.repo()
        side = self.clone(remote, "side")
        self.write(side, "side.txt", "only on the side branch\n")
        bf.run_git("-C", side, "add", "--", "side.txt")
        bf.run_git("-C", side, "-c", "commit.gpgSign=false", "commit", "--no-verify", "-q", "-m", "side")
        bf.run_git("-C", side, "push", "--no-verify", "-q", "origin", "HEAD:refs/heads/side")
        self.assertNotIn("side.txt", bf.remote_files(remote, "refs/heads/" + b))
        blobs = bf.remote_blobs(remote)
        self.assertIn(b"only on the side branch\n", blobs)
        self.assertIn(b"base\n", blobs)
        files = bf.work_files(d)
        self.assertEqual(files, [os.path.join(d, "README.md")])
        for f in files:
            self.assertTrue(os.path.isabs(f))
            self.assertNotIn(os.sep + ".git" + os.sep, f)


HERE_TEXT = "base changed here\n"
OTHER_TEXT = "base changed by another machine\n"


class Clash(Base):
    """Helpers for a clone whose own commit and another machine's commit change the same README line."""

    def own_readme_commit(self, d):
        self.write(d, "README.md", HERE_TEXT)
        self.assertEqual(tb.commit(d, ["README.md"], "backup here"), "README.md")
        return self.head(d)

    def tracked(self, d, ref="HEAD"):
        return bf.run_git("-C", d, "ls-tree", "-r", "--name-only", ref).splitlines()

    def is_ancestor(self, remote, older, newer):
        return subprocess.run(["git", "--git-dir", remote, "merge-base", "--is-ancestor", older, newer],
                              capture_output=True).returncode == 0

    def image(self, remote, mid="m1"):
        return self.blob(remote, "refs/heads/phone-view-%s:phone-view.png" % mid)

    def remote_tip(self, remote, b):
        return bf.run_git("--git-dir", remote, "rev-parse", "refs/heads/" + b).strip()

    def no_force(self, args):
        for a in args:
            self.assertFalse(a.startswith("--force") or a in ("-f", "--mirror", "--delete") or a.startswith("+"),
                             "a forcing push argument: %r" % (args,))


class PushRace(Clash):
    def test_a_refused_push_is_rebased_and_pushed_once(self):
        self.need("sync", "commit", "push")
        remote, a, b = self.repo(name="a")
        other = self.clone(remote, "b")
        seed = bf.remote_count(remote, "refs/heads/" + b)
        self.write(a, M1, '{"m": 1}\n')
        self.assertEqual(tb.commit(a, [M1], "backup a"), M1)
        self.assertEqual(tb.push(a, b), "pushed")
        a_tip = self.head(a)
        self.write(other, M2, '{"m": 2}\n')
        self.assertEqual(tb.commit(other, [M2], "backup b"), M2)
        with self.recorder() as m:
            try:
                got = tb.push(other, b)
            except RuntimeError as e:
                self.fail("push raised: " + str(e))
        self.assertEqual(got, "pushed after rebasing onto another machine's backup")
        files = bf.remote_files(remote, "refs/heads/" + b)
        self.assertIn(M1, files)
        self.assertIn(M2, files)
        self.assertTrue(self.is_ancestor(remote, a_tip, self.remote_tip(remote, b)))
        self.assertEqual(bf.remote_count(remote, "refs/heads/" + b), seed + 2)
        pushes = self.pushes(m)
        self.assertEqual(len(pushes), 2)
        for args in pushes:
            self.assertIn("HEAD:refs/heads/" + b, args)
            self.no_force(args)
        fetches = self.calls(m, "fetch")
        self.assertTrue(fetches)
        for args in fetches:
            self.assertIn("+refs/heads/%s:refs/remotes/origin/%s" % (b, b), args)

    def test_a_same_line_change_stops_is_undone_and_raises(self):
        self.need("sync", "commit", "push", "CONFLICT", "SET_ASIDE")
        self.assertEqual(tb.CONFLICT, "another machine changed the same file; the rebase stopped and was undone; "
                                      "the next backup writes this machine's files again")
        remote, d, b = self.repo()
        other = bf.push_from_other(remote, self.tmp, {"README.md": OTHER_TEXT})
        own = self.own_readme_commit(d)
        with self.assertRaises(RuntimeError) as cm:
            tb.push(d, b)
        self.assertEqual(str(cm.exception), tb.CONFLICT)
        self.assertEqual(self.rebase_dirs(d), [])
        self.assertEqual(tb.current_branch(d), b)
        self.assertEqual(self.status(d), "")
        self.assertEqual(self.head(d), own)
        self.assertEqual(self.remote_tip(remote, b), other)
        self.assertEqual(tb.sync(d, b), (True, tb.SET_ASIDE))
        self.write(d, "README.md", HERE_TEXT)
        self.assertEqual(tb.commit(d, ["README.md"], "backup again"), "README.md")
        self.assertEqual(tb.push(d, b), "pushed")
        self.assertEqual(bf.remote_text(remote, "refs/heads/%s:README.md" % b), HERE_TEXT)

    def test_a_push_that_fails_for_another_reason_is_not_rebased(self):
        self.need("commit", "push")
        remote, d, b = self.repo()
        self.write(d, M1, '{"m": 1}\n')
        self.assertEqual(tb.commit(d, [M1], "backup t1"), M1)
        before = self.head(d)
        self.move_away(remote)
        with self.recorder() as m:
            with self.assertRaises(RuntimeError) as cm:
                tb.push(d, b)
        self.assertTrue(str(cm.exception).startswith("push failed: "), str(cm.exception))
        self.assertEqual(self.calls(m, "rebase"), [])
        self.assertEqual(self.head(d), before)


class Sync(Clash):
    def test_an_unborn_branch_takes_the_remote_branch(self):
        self.need("sync", "commit", "push", "current_branch")
        remote = self.inside(bf.make_remote(self.tmp))
        d = self.clone(remote, "clone")
        b = bf.branch_of(d)
        other = bf.push_from_other(remote, self.tmp, {M2: '{"m": 2}\n'})
        self.assertEqual(tb.sync(d, b), (True, ""))
        self.assertEqual(tb.current_branch(d), b)
        self.assertEqual(self.head(d), other)
        self.assertIn(M2, self.tracked(d))
        self.write(d, M1, '{"m": 1}\n')
        self.assertEqual(tb.commit(d, [M1], "backup t1"), M1)
        self.assertEqual(tb.push(d, b), "pushed")
        files = bf.remote_files(remote, "refs/heads/" + b)
        self.assertIn(M1, files)
        self.assertIn(M2, files)

    def test_a_clashing_unpushed_commit_is_set_aside(self):
        self.need("sync", "commit", "push", "SET_ASIDE", "UNPUSHED_REF")
        self.assertEqual(tb.SET_ASIDE, " (an unpushed backup that clashed with another machine's was set aside; "
                                       "this run writes the files again)")
        self.assertEqual(tb.UNPUSHED_REF, "refs/tracker/unpushed")
        remote, d, b = self.repo()
        own = self.own_readme_commit(d)
        other = bf.push_from_other(remote, self.tmp, {"README.md": OTHER_TEXT})
        self.assertEqual(tb.sync(d, b), (True, tb.SET_ASIDE))
        self.assertEqual(self.head(d, tb.UNPUSHED_REF), own)
        self.assertEqual(self.head(d), self.head(d, "refs/remotes/origin/" + b))
        self.assertEqual(self.head(d), other)
        self.assertEqual(self.rebase_dirs(d), [])
        self.assertEqual(self.status(d), "")
        self.write(d, M1, '{"m": 1}\n')
        self.assertEqual(tb.commit(d, [M1], "backup again"), M1)
        self.assertEqual(tb.push(d, b), "pushed")
        self.assertEqual(tb.sync(d, b), (True, ""))

    def test_a_local_commit_that_does_not_clash_is_rebased(self):
        self.need("sync", "commit", "push", "UNPUSHED_REF")
        remote, d, b = self.repo()
        self.write(d, M1, '{"m": 1}\n')
        self.assertEqual(tb.commit(d, [M1], "backup t1"), M1)
        other = bf.push_from_other(remote, self.tmp, {M2: '{"m": 2}\n'})
        self.assertEqual(tb.sync(d, b), (True, ""))
        self.assertEqual(self.head(d, "HEAD~1"), self.head(d, "refs/remotes/origin/" + b))
        self.assertEqual(self.head(d, "HEAD~1"), other)
        tree = self.tracked(d)
        self.assertIn(M1, tree)
        self.assertIn(M2, tree)
        self.assertFalse(self.has_ref(d, tb.UNPUSHED_REF))
        self.assertEqual(tb.push(d, b), "pushed")

    def test_only_the_data_branch_is_fetched(self):
        self.need("sync")
        remote, d, b = self.repo()
        side = self.clone(remote, "side")
        self.write(side, "image.txt", "another machine's image branch\n")
        bf.run_git("-C", side, "add", "--", "image.txt")
        bf.run_git("-C", side, "-c", "commit.gpgSign=false", "commit", "--no-verify", "-q", "-m", "image")
        bf.run_git("-C", side, "push", "--no-verify", "-q", "origin", "HEAD:refs/heads/phone-view-m2")
        side_tip = self.head(side)
        with self.recorder() as m:
            self.assertEqual(tb.sync(d, b), (True, ""))
        self.assertFalse(self.has_ref(d, "refs/remotes/origin/phone-view-m2"))
        self.assertNotEqual(subprocess.run(["git", "-C", d, "cat-file", "-e", side_tip],
                                           capture_output=True).returncode, 0)
        fetches = self.calls(m, "fetch")
        self.assertTrue(fetches)
        for args in fetches:
            self.assertEqual([a for a in args if "refs/" in a], ["+refs/heads/%s:refs/remotes/origin/%s" % (b, b)])
        self.assertEqual(self.calls(m, "pull"), [])

    def test_a_fetch_failure_that_is_not_an_empty_remote_raises(self):
        self.need("sync")
        remote, d, b = self.repo()
        self.move_away(remote)
        with self.assertRaises(RuntimeError) as cm:
            tb.sync(d, b)
        self.assertTrue(str(cm.exception).startswith("fetch failed: "), str(cm.exception))


class Recover(Clash):
    def stopped(self, verb):
        """A clone whose `git <verb> origin/<b>` stopped on a clash, as a killed run would leave it: (d, b, own)."""
        remote, d, b = self.repo()
        own = self.own_readme_commit(d)
        bf.push_from_other(remote, self.tmp, {"README.md": OTHER_TEXT})
        bf.run_git("-C", d, "fetch", "-q", "origin")
        r = tb.git(d, "-c", "commit.gpgSign=false", verb, "origin/" + b)
        self.assertNotEqual(r.returncode, 0)
        return d, b, own

    def test_a_stopped_rebase_left_by_a_killed_run_is_undone(self):
        self.need("recover", "REBASE_UNDONE", "git")
        self.assertEqual(tb.REBASE_UNDONE, " (a rebase left by an earlier backup was undone)")
        d, b, own = self.stopped("rebase")
        self.assertTrue(self.rebase_dirs(d))
        self.assertEqual(tb.recover(d), tb.REBASE_UNDONE)
        self.assertEqual(self.rebase_dirs(d), [])
        self.assertEqual(tb.current_branch(d), b)
        self.assertEqual(self.head(d), own)
        self.assertEqual(self.status(d), "")

    def test_an_empty_planted_rebase_folder_is_removed(self):
        self.need("recover", "REBASE_UNDONE")
        remote, d, b = self.repo()
        before = self.head(d)
        for name in ("rebase-merge", "rebase-apply"):
            with self.subTest(name=name):
                os.mkdir(os.path.join(d, ".git", name))
                self.assertEqual(tb.recover(d), tb.REBASE_UNDONE)
                self.assertEqual(self.rebase_dirs(d), [])
                self.assertEqual(self.head(d), before)
                self.assertEqual(tb.current_branch(d), b)

    def test_a_stopped_merge_is_aborted(self):
        self.need("recover", "MERGE_UNDONE", "git")
        self.assertEqual(tb.MERGE_UNDONE, " (a merge left by an earlier backup was undone)")
        d, b, own = self.stopped("merge")
        self.assertTrue(os.path.exists(os.path.join(d, ".git", "MERGE_HEAD")))
        self.assertEqual(tb.recover(d), tb.MERGE_UNDONE)
        self.assertFalse(os.path.exists(os.path.join(d, ".git", "MERGE_HEAD")))
        self.assertEqual(self.head(d), own)
        self.assertEqual(self.status(d), "")


class Branch(Base):
    def test_a_detached_head_gives_none_and_an_unborn_branch_its_name(self):
        self.need("current_branch")
        empty = self.inside(bf.make_remote(self.tmp, "empty.git"))
        fresh = self.clone(empty, "fresh")
        self.assertEqual(tb.current_branch(fresh), bf.branch_of(fresh))
        remote, d, b = self.repo()
        self.assertEqual(tb.current_branch(d), b)
        bf.run_git("-C", d, "checkout", "-q", "--detach")
        self.assertIsNone(tb.current_branch(d))


PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"   # made-up image bytes: a PNG signature and a NUL


class ImageBranch(Clash):
    def subject(self, remote, ref):
        return bf.run_git("--git-dir", remote, "log", "-1", "--format=%s", ref).strip()

    def test_three_images_leave_one_commit_and_one_blob(self):
        self.need("push_image", "image_digest", "image_branch")
        self.assertEqual(tb.image_branch("m1"), "phone-view-m1")
        self.assertEqual(tb.IMAGE_FILE, "phone-view.png")
        remote, d, b = self.repo()
        data_count = bf.remote_count(remote, "refs/heads/" + b)
        shots = [PNG + b"first image", PNG + b"second image", PNG + b"third image"]
        for i, data in enumerate(shots, 1):
            self.assertEqual(tb.push_image(d, "m1", self.png(data, "shot%d.png" % i), "d%d" % i), "")
        ref = "refs/heads/phone-view-m1"
        self.assertEqual(bf.remote_count(remote, ref), 1)
        self.assertEqual(self.subject(remote, ref), "phone view d3")
        self.assertEqual(bf.run_git("--git-dir", remote, "ls-tree", "--name-only", ref).splitlines(),
                         ["phone-view.png"])
        self.assertEqual(self.image(remote), shots[2])
        blobs = bf.remote_blobs(remote)
        self.assertIn(shots[2], blobs)
        self.assertNotIn(shots[0], blobs)
        self.assertNotIn(shots[1], blobs)
        self.assertEqual(bf.remote_count(remote, "refs/heads/" + b), data_count)

    def test_two_machines_keep_their_own_images(self):
        self.need("push_image")
        remote, a, b = self.repo(name="a")
        other = self.clone(remote, "b")
        a1, b1, a2 = PNG + b"a1", PNG + b"b1", PNG + b"a2"
        self.assertEqual(tb.push_image(a, "m1", self.png(a1, "a1.png"), "a1"), "")
        self.assertEqual(tb.push_image(other, "m2", self.png(b1, "b1.png"), "b1"), "")
        self.assertEqual(tb.push_image(a, "m1", self.png(a2, "a2.png"), "a2"), "")
        self.assertEqual(self.image(remote, "m1"), a2)
        self.assertEqual(self.image(remote, "m2"), b1)
        self.assertEqual(bf.remote_count(remote, "refs/heads/phone-view-m1"), 1)
        self.assertEqual(bf.remote_count(remote, "refs/heads/phone-view-m2"), 1)

    def test_png_bytes_round_trip_and_the_data_branch_is_untouched(self):
        self.need("push_image", "IMAGE_REF")
        self.assertEqual(tb.IMAGE_REF, "refs/tracker/phone-view")
        remote, d, b = self.repo()
        bf.run_git("-C", d, "config", "core.autocrlf", "true")
        self.write(d, M1, '{"staged": 1}\n')
        bf.run_git("-C", d, "add", "--", M1)
        self.write(d, "README.md", "base\nnot staged\n")
        self.write(d, "stray.txt", "untracked\n")

        def state():
            return (self.head(d), bf.run_git("-C", d, "symbolic-ref", "HEAD"),
                    bf.run_git("-C", d, "ls-files", "-s"), self.status(d))

        before = state()
        self.assertEqual(len(before[3].splitlines()), 3)
        data = b"\r\nline one\r\nline two\r\n"
        self.assertEqual(tb.push_image(d, "m1", self.png(data), "rt"), "")
        self.assertEqual(state(), before)
        self.assertEqual(self.image(remote), data)
        self.assertFalse(self.has_ref(d, "refs/remotes/origin/phone-view-m1"))
        self.assertNotEqual(subprocess.run(["git", "-C", d, "reflog", "exists", "refs/remotes/origin/phone-view-m1"],
                                           capture_output=True).returncode, 0)
        self.assertEqual(self.head(d, tb.IMAGE_REF),
                         bf.run_git("--git-dir", remote, "rev-parse", "refs/heads/phone-view-m1").strip())

    def test_image_digest_reads_back_and_notices_a_deleted_branch(self):
        self.need("push_image", "image_digest", "IMAGE_REF")
        remote, d, b = self.repo()
        self.assertEqual(tb.image_digest(d, "m1"), "")
        self.assertEqual(tb.push_image(d, "m1", self.png(PNG + b"one", "one.png"), "d1"), "")
        self.assertEqual(tb.image_digest(d, "m1"), "d1")
        bf.run_git("--git-dir", remote, "update-ref", "-d", "refs/heads/phone-view-m1")
        self.assertEqual(tb.image_digest(d, "m1"), "")
        self.assertEqual(tb.push_image(d, "m1", self.png(PNG + b"two", "two.png"), "d2"), "")
        self.assertEqual(tb.image_digest(d, "m1"), "d2")
        fresh = self.clone(remote, "fresh")
        self.assertFalse(self.has_ref(fresh, tb.IMAGE_REF))
        self.assertEqual(tb.image_digest(fresh, "m1"), "")
        # the remote branch and IMAGE_REF agree, but the commit is not an image commit
        bf.run_git("-C", d, "push", "--no-verify", "-q", "--force", "origin", "HEAD:refs/heads/phone-view-m1")
        bf.run_git("-C", d, "update-ref", tb.IMAGE_REF, "HEAD")
        self.assertEqual(tb.image_digest(d, "m1"), "")

    def test_image_digest_raises_when_the_remote_cannot_be_reached(self):
        self.need("push_image", "image_digest", "IMAGE_REF")
        remote, d, b = self.repo()
        self.assertEqual(tb.push_image(d, "m1", self.png(PNG + b"one"), "d1"), "")
        self.move_away(remote)
        for with_ref in (True, False):
            with self.subTest(with_ref=with_ref):
                if not with_ref:
                    bf.run_git("-C", d, "update-ref", "-d", tb.IMAGE_REF)
                self.assertEqual(self.has_ref(d, tb.IMAGE_REF), with_ref)
                with self.assertRaises(RuntimeError) as cm:
                    tb.image_digest(d, "m1")
                self.assertTrue(str(cm.exception).startswith("image check failed: "), str(cm.exception))

    def test_a_failed_image_push_keeps_the_old_image_ref(self):
        self.need("push_image", "IMAGE_REF")
        remote, d, b = self.repo()
        self.assertEqual(tb.push_image(d, "m1", self.png(PNG + b"one", "one.png"), "d1"), "")
        old = self.head(d, tb.IMAGE_REF)
        why = tb.push_image(d, "m1", os.path.join(self.tmp, "no-such.png"), "d2")
        self.assertTrue(why.startswith("image not stored: "), why)
        self.assertEqual(self.head(d, tb.IMAGE_REF), old)
        self.move_away(remote)
        why = tb.push_image(d, "m1", self.png(PNG + b"two", "two.png"), "d3")
        self.assertTrue(why.startswith("image push failed: "), why)
        self.assertEqual(self.head(d, tb.IMAGE_REF), old)

    def test_only_the_image_push_is_forced(self):
        self.need("sync", "commit", "push", "push_image")
        remote, d, b = self.repo()
        with self.recorder() as m:
            self.assertEqual(tb.sync(d, b), (True, ""))
            self.write(d, M1, '{"m": 1}\n')
            self.assertEqual(tb.commit(d, [M1], "backup t1"), M1)
            bf.push_from_other(remote, self.tmp, {M2: '{"m": 2}\n'})
            self.assertEqual(tb.push(d, b), "pushed after rebasing onto another machine's backup")
            self.assertEqual(tb.push_image(d, "m1", self.png(PNG + b"one"), "d1"), "")
        pushes = self.pushes(m)
        self.assertEqual(len(pushes), 3)
        forced = [args for args in pushes if "--force" in args]
        self.assertEqual(len(forced), 1)
        self.assertTrue(forced[0][-1].endswith(":refs/heads/phone-view-m1"), forced[0])
        for args in pushes:
            for a in args:
                self.assertFalse(a.startswith("--force-with-lease") or a in ("-f", "--mirror", "--delete")
                                 or a.startswith("+"), "a forcing push argument: %r" % (args,))


class HostileConfig(Clash):
    def test_refusing_hooks_and_a_broken_signer_never_stop_a_backup(self):
        self.need("sync", "commit", "push", "push_image")
        remote, d, b = self.repo()
        hooks = os.path.join(d, ".git", "hooks")
        os.makedirs(hooks, exist_ok=True)
        for name in ("pre-commit", "commit-msg", "pre-push", "pre-rebase", "post-rewrite"):
            path = os.path.join(hooks, name)
            with open(path, "wb") as f:
                f.write(b"#!/bin/sh\nexit 1\n")
            os.chmod(path, 0o755)
        bf.run_git("-C", d, "config", "core.hooksPath", hooks)   # wins over a hooks path in the user's own config
        bf.run_git("-C", d, "config", "commit.gpgSign", "true")
        bf.run_git("-C", d, "config", "gpg.program", os.path.join(self.tmp, "no-such-signer"))
        plain = subprocess.run(["git", "-C", d, "commit", "--allow-empty", "-q", "-m", "x"], capture_output=True)
        self.assertNotEqual(plain.returncode, 0, "the hostile setup does not bite")
        self.assertEqual(tb.sync(d, b), (True, ""))
        self.write(d, M1, '{"m": 1}\n')
        self.assertEqual(tb.commit(d, [M1], "backup t1"), M1)
        bf.push_from_other(remote, self.tmp, {M2: '{"m": 2}\n'})
        self.assertEqual(tb.push(d, b), "pushed after rebasing onto another machine's backup")
        shot = PNG + b"hostile"
        self.assertEqual(tb.push_image(d, "m1", self.png(shot), "d1"), "")
        files = bf.remote_files(remote, "refs/heads/" + b)
        self.assertIn(M1, files)
        self.assertIn(M2, files)
        self.assertEqual(self.image(remote), shot)


if __name__ == "__main__":
    unittest.main()
