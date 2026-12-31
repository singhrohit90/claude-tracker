"""Tests for the phone view of the per-machine backup (phase 6, plan 06-04; BAK-01 to BAK-03, the phone-view side):
each backup writes machines/<id>/README.md (the Markdown tables, and the image lines once this machine's image is on
the remote) and the top README.md index of machine folders, and pushes the screenshot to the machine's own orphan
branch phone-view-<id> (latest only: one commit, one image), never into the data branch. A failed screenshot, a
refused image push or an unreachable remote keeps the old image and still writes the tables; a user's own top README
is left alone; a v1 clone keeps its top-level files; on an empty repo the data goes first, then the image, then the
README image lines; several machines share one repo; no secret reaches any branch.
Run: python -m unittest discover -s tests -p "test_backup_phone.py"

Isolation: every test works in its own temp root. TRACKER_HOME, HOME and USERPROFILE point inside it;
CLAUDE_CONFIG_DIR, TRACKER_BACKUP, GIT_DIR, GIT_WORK_TREE and GIT_INDEX_FILE are removed; the default folder, home()
and every repo are checked to be inside it. git runs only against local bare repos inside the root. Edge never starts
(tracker.phone_png is replaced by a fake that writes made-up PNG bytes) and tracker.collect returns rows the test
sets: no port, no network, nothing read from or written to the real ~/.claude.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import datetime as dt
import hashlib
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
sys.path.insert(0, HERE)
import tracker  # noqa: E402
import tracker_backup as tb  # noqa: E402
import backup_fixtures as bf  # noqa: E402

tracker.PHONE_IMAGE = False  # tests turn it on one at a time, always with phone_png replaced: Edge never starts

MID = "m1"
MID2 = "m2"
LINK = "/../phone-view-m1/phone-view.png"   # written out: the exact relative link of the machine README (OQ6)
T0 = dt.datetime(2026, 12, 21, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
SETTINGS = "machines/m1/machine-settings.json"
EVENTS = "machines/m1/session-events.jsonl"
OWN = "machines/m1/README.md"
FIRST = ["README.md", OWN, SETTINGS, EVENTS]   # a first backup's paths, in git's byte order
NOT_OURS = " (index skipped: the backup repo's README.md was not written by claude-tracker)"


def row(sid, state, name):
    """A session row as collect() gives it (the key set of tests/test_tracker.py _row, copied by value)."""
    return {"id": sid, "name": name, "state": state, "start": T0, "end": None, "intent_at": T0, "cwd": "C:\\work\\demo",
            "host": "", "hidden": False, "entrypoint": "cli", "handoff": None}


def write_text(file, text):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def write_bytes(file, data):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "wb") as f:
        f.write(data)


def write_json(file, obj):
    write_text(file, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def read_bytes(file):
    with open(file, "rb") as f:
        return f.read()


def blob(remote, spec):
    """The bytes of `git --git-dir <remote> cat-file blob <spec>`."""
    return subprocess.run(["git", "--git-dir", remote, "cat-file", "blob", spec], capture_output=True,
                          check=True).stdout


def refs(remote):
    """Every ref name of the bare repo."""
    return bf.run_git("--git-dir", remote, "for-each-ref", "--format=%(refname)").split()


def tip(repo, ref, bare=True):
    """A ref's commit, read at run time (never written to a file)."""
    return bf.run_git("--git-dir" if bare else "-C", repo, "rev-parse", ref).strip()


def log_text(home):
    """tracker.log of that home, "" when missing."""
    try:
        with open(os.path.join(home, "tracker.log"), encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def has_ref(clone, ref):
    return subprocess.run(["git", "-C", clone, "rev-parse", "-q", "--verify", ref], capture_output=True).returncode == 0


class Base(unittest.TestCase):
    """root = a temp folder; personal = <root>/.claude (TRACKER_HOME, the default folder). self.rows are the rows
    collect() returns; self.shots counts screenshots, self.made keeps each fake image's bytes and self.outs each
    path the fake was asked to write."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)   # git objects are read-only on Windows
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.personal = os.path.join(self.root, ".claude")
        os.makedirs(self.personal)
        drop = ("CLAUDE_CONFIG_DIR", "TRACKER_BACKUP", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
        env = {k: v for k, v in os.environ.items() if k not in drop}
        env.update(bf.IDENT)
        env.update(TRACKER_HOME=self.personal, HOME=self.root, USERPROFILE=self.root)
        self.start(unittest.mock.patch.dict(os.environ, env, clear=True))
        self.inside(tracker.default_home())
        self.inside(tracker.home())
        self.shots, self.made, self.outs = 0, [], []
        self.rows = [row("p1", "parked", "first task")]
        self.start(unittest.mock.patch.object(tracker, "collect", side_effect=lambda *a, **kw: (self.rows, [], 0)))
        self.start(unittest.mock.patch.object(tracker, "phone_png", side_effect=self.fake_png))

    def start(self, p):
        got = p.start()
        self.addCleanup(p.stop)
        return got

    def inside(self, p):
        self.assertTrue(os.path.abspath(p).startswith(os.path.abspath(self.root)), p)

    def fake_png(self, page, height, out):
        self.shots += 1
        self.outs.append(out)
        data = b"\x89PNG\r\n\x1a\n\x00" + ("shot %d" % self.shots).encode()
        with open(out, "wb") as f:
            f.write(data)
        self.made.append(data)
        return ""

    def image_on(self):
        self.start(unittest.mock.patch.object(tracker, "PHONE_IMAGE", True))

    def repo(self, seed=True, where=None):
        """(remote, clone, branch): a new bare remote in the folder where (default root), seeded by another clone
        (True: an old phone-view README.md; a dict: those files; False: nothing), and a clone of it at <where>/clone.
        The seed's tip is kept in self.seed_tip."""
        where = where or self.root
        os.makedirs(where, exist_ok=True)
        remote = bf.make_remote(where)
        self.seed_tip = None
        if seed is True:
            seed = {"README.md": tracker.PHONE_MARK + "\nold tables\n"}
        if seed:
            self.seed_tip = bf.push_from_other(remote, where, seed)
        clone = bf.make_clone(remote, os.path.join(where, "clone"))
        self.inside(remote)
        self.inside(clone)
        return remote, clone, bf.branch_of(clone)

    def machine(self, home=None, mid=MID, label="office laptop"):
        home = home or self.personal
        bf.write_machine(home, mid, label=label)
        write_text(os.path.join(home, "session-events.jsonl"), json.dumps({"session_id": "s-" + mid}) + "\n")

    def backup(self, clone, home=None):
        with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": home or self.personal, "TRACKER_BACKUP": clone}):
            return tracker.run_backup()

    def last(self, clone, home=None):
        with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": home or self.personal, "TRACKER_BACKUP": clone}):
            return tracker.last_backup()

    def recorder(self):
        """Records every tracker_backup.git call (the real one still runs)."""
        return unittest.mock.patch.object(tb, "git", wraps=tb.git)

    def calls(self, rec):
        return [tuple(c.args[1:]) for c in rec.call_args_list]

    def pushes(self, rec):
        return [a for a in self.calls(rec) if "push" in a]

    def data_files(self, remote, branch):
        return bf.remote_files(remote, branch)

    def own(self, remote, branch, mid=MID):
        return bf.remote_text(remote, f"{branch}:machines/{mid}/README.md")

    def lines(self, link=LINK):
        return tracker.PHONE_IMAGE_MD.format(link=link)

    def image_files(self, remote, mid=MID):
        return bf.run_git("--git-dir", remote, "ls-tree", "--name-only", tb.image_branch(mid)).split()


class Tracer(Base):

    def test_the_image_goes_to_its_own_branch_and_the_readme_links_it(self):
        self.image_on()
        self.machine()
        remote, clone, branch = self.repo()
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        self.assertEqual([p for p in self.data_files(remote, branch) if p.endswith(".png")], [])   # never data
        self.assertEqual(msg, "backup: committed " + ", ".join(FIRST) + ", pushed")
        self.assertEqual(sorted(self.data_files(remote, branch)), sorted(FIRST))
        self.assertFalse(os.path.exists(os.path.join(clone, "phone-view.png")))
        self.assertEqual(self.shots, 1)
        for out in self.outs:   # the screenshot went to a temp folder outside the clone, removed after the run
            self.assertFalse(os.path.abspath(out).startswith(os.path.abspath(clone)), out)
            self.assertFalse(os.path.exists(os.path.dirname(out)), out)
        names = refs(remote)
        self.assertIn("refs/heads/phone-view-m1", names)
        self.assertEqual([n for n in names if n.startswith("refs/tracker/")], [])
        self.assertEqual(self.image_files(remote), ["phone-view.png"])
        self.assertEqual(bf.remote_count(remote, "phone-view-m1"), 1)
        self.assertEqual(blob(remote, "phone-view-m1:phone-view.png"), self.made[-1])
        own = self.own(remote, branch)
        self.assertTrue(own.startswith(tracker.PHONE_MARK), own)
        self.assertIn("## Parked (1)", own)
        self.assertIn("first task", own)
        self.assertIn(self.lines(), own)
        self.assertIn("![The sessions page in the dark theme](/../phone-view-m1/phone-view.png)\n\n"
                      "[Open the screenshot](/../phone-view-m1/phone-view.png)", own)
        self.assertEqual(bf.remote_text(remote, branch + ":README.md"),
                         tracker.backup_index_markdown(tracker.backup_index_entries(clone)))
        self.assertEqual(tip(clone, tb.IMAGE_REF, bare=False), tip(remote, "phone-view-m1"))
        n_data, n_image = bf.remote_count(remote, branch), bf.remote_count(remote, "phone-view-m1")
        again = self.backup(clone)
        self.assertEqual(again, (True, "backup: nothing changed, pushed"))
        self.assertEqual(self.shots, 1)   # an unchanged page makes no screenshot
        self.assertEqual(bf.remote_count(remote, branch), n_data)
        self.assertEqual(bf.remote_count(remote, "phone-view-m1"), n_image)
        log = log_text(self.personal)
        self.assertIn(msg, log)
        self.assertIn(again[1], log)
        self.assertEqual(self.last(clone)["last"], again[1])


class ImageOff(Base):

    def test_with_the_screenshot_off_no_image_step_runs(self):
        self.machine()
        for seed in (True, False):
            with self.subTest(seed=seed):
                remote, clone, branch = self.repo(seed=seed, where=os.path.join(self.root, f"s{int(seed)}"))
                with self.recorder() as rec:
                    ok, msg = self.backup(clone)
                self.assertTrue(ok, msg)
                for args in self.calls(rec):
                    self.assertFalse(any("phone-view" in str(a) for a in args), args)
                    self.assertNotIn(args[0], ("hash-object", "mktree", "commit-tree"), args)
                for args in self.pushes(rec):
                    self.assertNotIn("--force", args)
                self.assertEqual(self.shots, 0)
                own = self.own(remote, branch)
                self.assertIn("## Parked (1)", own)
                self.assertNotIn("![", own)
                self.assertNotIn("Open the screenshot", own)
                self.assertEqual(bf.remote_text(remote, branch + ":README.md"),
                                 tracker.backup_index_markdown(tracker.backup_index_entries(clone)))
                self.assertNotIn("refs/heads/phone-view-m1", refs(remote))
                if not seed:
                    self.assertEqual(bf.remote_count(remote, branch), 1)   # no second pass with the image off


class Latest(Base):

    def test_three_changed_pages_keep_one_image_commit_and_one_blob(self):
        self.image_on()
        self.machine()
        remote, clone, branch = self.repo()
        for name in ("first", "second", "third"):
            self.rows = [row("p1", "parked", name)]
            ok, msg = self.backup(clone)
            self.assertTrue(ok, msg)
        self.assertEqual(self.shots, 3)
        self.assertEqual(bf.remote_count(remote, "phone-view-m1"), 1)   # the image history never grows
        self.assertEqual(self.image_files(remote), ["phone-view.png"])
        blobs = bf.remote_blobs(remote)
        self.assertIn(self.made[2], blobs)
        self.assertNotIn(self.made[0], blobs)
        self.assertNotIn(self.made[1], blobs)
        self.assertEqual([p for p in self.data_files(remote, branch) if p.endswith(".png")], [])


class Retry(Base):

    def good_run(self):
        self.image_on()
        self.machine()
        remote, clone, branch = self.repo()
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        self.assertEqual(self.shots, 1)
        return remote, clone, branch

    def image(self, remote, clone):
        """(the clone's image ref, the remote image's bytes), read at run time."""
        return tip(clone, tb.IMAGE_REF, bare=False), blob(remote, "phone-view-m1:phone-view.png")

    def test_a_failed_screenshot_keeps_the_old_image_and_retries(self):
        remote, clone, branch = self.good_run()
        before = self.image(remote, clone)
        self.rows = [row("p1", "parked", "second task")]
        with unittest.mock.patch.object(tracker, "phone_png", return_value="Edge took longer than 90 s"):
            got = self.backup(clone)
        self.assertEqual(got, (True, "backup: committed machines/m1/README.md, pushed "
                                     "(phone view image skipped: Edge took longer than 90 s)"))
        self.assertEqual(self.image(remote, clone), before)
        own = self.own(remote, branch)
        self.assertIn("second task", own)
        self.assertIn(self.lines(), own)   # the old image is still on the remote: its lines stay
        with unittest.mock.patch.object(tracker, "phone_png", side_effect=PermissionError("[WinError 5] denied")):
            got = self.backup(clone)
        self.assertEqual(got, (True, "backup: nothing changed, pushed (phone view image skipped: [WinError 5] denied)"))
        self.assertEqual(self.image(remote, clone), before)
        got = self.backup(clone)
        self.assertEqual(got, (True, "backup: nothing changed, pushed"))
        self.assertEqual(self.shots, 2)
        ref, data = self.image(remote, clone)
        self.assertNotEqual(ref, before[0])
        self.assertEqual(data, self.made[-1])
        self.assertEqual(bf.remote_count(remote, "phone-view-m1"), 1)

    def test_a_refused_image_push_keeps_the_old_image_and_retries(self):
        remote, clone, branch = self.good_run()
        before = self.image(remote, clone)
        self.rows = [row("p1", "parked", "second task")]
        with unittest.mock.patch.object(tb, "push_image", return_value="image push failed: refused"):
            got = self.backup(clone)
        self.assertEqual(got, (True, "backup: committed machines/m1/README.md, pushed "
                                     "(phone view image skipped: image push failed: refused)"))
        self.assertEqual(self.shots, 2)   # Edge ran, the push was refused
        self.assertEqual(self.image(remote, clone), before)
        own = self.own(remote, branch)
        self.assertIn("second task", own)
        self.assertIn(self.lines(), own)
        got = self.backup(clone)
        self.assertEqual(got, (True, "backup: nothing changed, pushed"))
        self.assertEqual(self.shots, 3)
        self.assertEqual(self.image(remote, clone)[1], self.made[-1])

    def test_an_unreachable_remote_skips_the_image_and_still_writes_the_tables(self):
        self.image_on()
        self.machine()
        remote, clone, branch = self.repo()
        down = lambda: unittest.mock.patch.object(tb, "image_digest",   # noqa: E731
                                                  side_effect=RuntimeError("image check failed: unreachable"))
        skipped = " (phone view image skipped: image check failed: unreachable)"
        with down():
            got = self.backup(clone)
        self.assertEqual(got, (True, "backup: committed " + ", ".join(FIRST) + ", pushed" + skipped))
        self.assertEqual(self.shots, 0)   # no Edge while the remote cannot be read
        own = self.own(remote, branch)
        self.assertIn("## Parked (1)", own)
        self.assertIn("first task", own)
        self.assertNotIn("Open the screenshot", own)
        self.assertEqual(self.backup(clone), (True, "backup: committed machines/m1/README.md, pushed"))
        self.assertIn(self.lines(), self.own(remote, branch))
        ref = tip(clone, tb.IMAGE_REF, bare=False)
        path = os.path.join(clone, "machines", "m1", "README.md")   # as git checks it out under core.autocrlf
        write_bytes(path, read_bytes(path).replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        self.rows = [row("p1", "parked", "second task")]
        with down():
            got = self.backup(clone)
        self.assertEqual(got, (True, "backup: committed machines/m1/README.md, pushed" + skipped))
        self.assertEqual(self.shots, 1)
        self.assertEqual(tip(clone, tb.IMAGE_REF, bare=False), ref)
        own = self.own(remote, branch)
        self.assertIn("second task", own)
        self.assertIn(self.lines(), own)   # an unreachable remote never flips the README


class Index(Base):

    def test_the_top_readme_lists_every_machine_folder_with_its_label(self):
        self.image_on()
        self.machine()
        seed = {"README.md": tracker.PHONE_MARK + "\nold tables\n",
                "machines/m9/machine-settings.json": json.dumps({"id": "m9", "label": "Zeta"}, indent=2) + "\n",
                "machines/m9/README.md": tracker.PHONE_MARK + "\nm9 tables\n"}
        remote, clone, branch = self.repo(seed=seed)
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        top = bf.remote_text(remote, branch + ":README.md")
        self.assertEqual(top, tracker.backup_index_markdown([(MID, "office laptop"), ("m9", "Zeta")]))
        self.assertEqual(top, tracker.backup_index_markdown(tracker.backup_index_entries(clone)))
        self.assertNotIn("![", top)
        self.assertNotIn("phone-view", top)
        for rel in ("machines/m9/machine-settings.json", "machines/m9/README.md"):
            self.assertEqual(blob(remote, branch + ":" + rel), seed[rel].encode("utf-8"), rel)
        changed = bf.run_git("--git-dir", remote, "diff", "--name-only", self.seed_tip, branch).split()
        self.assertEqual([p for p in changed if p.startswith("machines/m9/")], [])

    def test_a_users_own_readme_is_left_alone(self):
        self.image_on()
        self.machine()
        with self.subTest("a tracked README"):
            remote, clone, branch = self.repo(seed={"README.md": "base\n"}, where=os.path.join(self.root, "s1"))
            mine = read_bytes(os.path.join(clone, "README.md"))
            got = self.backup(clone)
            self.assertEqual(got, (True, "backup: committed machines/m1/README.md, machines/m1/machine-settings.json, "
                                         "machines/m1/session-events.jsonl, pushed" + NOT_OURS))
            self.assertEqual(got[1].count("README.md was not written by claude-tracker"), 1)
            self.assertEqual(read_bytes(os.path.join(clone, "README.md")), mine)
            self.assertEqual(blob(remote, branch + ":README.md"), b"base\n")
            self.assertIn(OWN, self.data_files(remote, branch))
        with self.subTest("a README that is not UTF-8"):
            remote, clone, branch = self.repo(seed=False, where=os.path.join(self.root, "s2"))
            write_bytes(os.path.join(clone, "README.md"), b"\xffnotes\n")
            ok, msg = self.backup(clone)
            self.assertTrue(ok, msg)
            self.assertEqual(msg.count("README.md was not written by claude-tracker"), 1)
            self.assertEqual(read_bytes(os.path.join(clone, "README.md")), b"\xffnotes\n")
            files = self.data_files(remote, branch)
            self.assertNotIn("README.md", files)   # never committed
            self.assertIn(OWN, files)


class OldLayout(Base):

    def test_a_v1_clone_keeps_its_top_level_image_and_files(self):
        self.image_on()
        self.machine()
        remote = bf.make_remote(self.root)
        page, _ = tracker.phone_html(tracker.phone_groups(self.rows))
        digest = hashlib.sha256(page.encode("utf-8")).hexdigest()   # the current page: the old comment says unchanged
        seeded = bf.seed_v1(remote, self.root,
                            tracker.PHONE_MARK + "\n<!-- phone-view " + digest + " -->\nold tables\n")
        clone = bf.make_clone(remote, os.path.join(self.root, "clone"))
        self.inside(clone)
        branch = bf.branch_of(clone)
        seed = tip(remote, branch)
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        self.assertEqual(self.shots, 1)   # the old README comment is never read
        self.assertEqual(len(seeded), 7)
        for rel, data in seeded.items():
            if rel == "README.md":
                continue
            self.assertEqual(blob(remote, branch + ":" + rel), data, rel)
            self.assertTrue(os.path.isfile(os.path.join(clone, *rel.split("/"))), rel)
        self.assertEqual(bf.run_git("-C", clone, "status", "--porcelain").strip(), "")
        self.assertEqual(bf.remote_text(remote, branch + ":README.md"),
                         tracker.backup_index_markdown(tracker.backup_index_entries(clone)))
        changed = bf.run_git("--git-dir", remote, "diff", "--name-only", seed, branch).split()
        self.assertEqual(sorted(changed), sorted(FIRST))
        self.assertEqual(self.image_files(remote), ["phone-view.png"])
        self.assertEqual(blob(remote, "phone-view-m1:phone-view.png"), self.made[-1])


def kinds(pushes, branch, mid=MID):
    """Each recorded push as "data" (HEAD to the data branch), "image" (to phone-view-<mid>) or "other"."""
    out = []
    for args in pushes:
        if "HEAD:refs/heads/" + branch in args:
            out.append("data")
        elif any(str(a).endswith(":refs/heads/phone-view-" + mid) for a in args):
            out.append("image")
        else:
            out.append("other")
    return out


def commits(remote, branch):
    """The data branch's commits, oldest first, read at run time."""
    return bf.run_git("--git-dir", remote, "rev-list", "--reverse", branch).split()


def changed_in(remote, commit):
    return bf.run_git("--git-dir", remote, "diff-tree", "--no-commit-id", "--name-only", "-r", commit).split()


class EmptyRepo(Base):

    def test_the_data_goes_first_then_the_image_then_the_readme_lines(self):
        self.image_on()
        self.machine()
        remote, clone, branch = self.repo(seed=False)
        with self.recorder() as rec:
            ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        self.assertEqual(kinds(self.pushes(rec), branch), ["data", "image", "data"])
        self.assertEqual(msg, "backup: committed " + ", ".join(FIRST) + ", pushed")
        calls = self.calls(rec)
        first = next(n for n, a in enumerate(calls) if "push" in a and "HEAD:refs/heads/" + branch in a)
        self.assertEqual([a for a in calls[:first] if any("phone-view" in str(x) for x in a)], [])
        found = commits(remote, branch)
        self.assertEqual(len(found), 2)
        self.assertEqual(sorted(bf.remote_files(remote, found[0])), sorted(FIRST))
        before = bf.remote_text(remote, found[0] + ":" + OWN)
        self.assertNotIn("![", before)   # no image lines before the image exists
        self.assertNotIn("Open the screenshot", before)
        self.assertEqual(changed_in(remote, found[1]), [OWN])
        self.assertIn(self.lines(), self.own(remote, branch))
        self.assertEqual(self.shots, 1)
        self.assertEqual(self.backup(clone), (True, "backup: nothing changed, pushed"))
        self.assertEqual(self.shots, 1)

    def test_a_failed_first_screenshot_makes_one_commit_and_the_next_run_retries(self):
        self.image_on()
        self.machine()
        remote, clone, branch = self.repo(seed=False)
        with unittest.mock.patch.object(tracker, "phone_png", return_value="Edge made no image (exit code 1)"):
            ok, msg = self.backup(clone)
        self.assertEqual((ok, msg), (True, "backup: committed " + ", ".join(FIRST) + ", pushed "
                                           "(phone view image skipped: Edge made no image (exit code 1))"))
        self.assertEqual(msg.count("(phone view image skipped:"), 1)
        self.assertEqual(bf.remote_count(remote, branch), 1)
        self.assertNotIn("refs/heads/phone-view-m1", refs(remote))
        self.assertFalse(has_ref(clone, tb.IMAGE_REF))
        self.assertEqual(self.backup(clone), (True, "backup: committed machines/m1/README.md, pushed"))
        self.assertEqual(self.image_files(remote), ["phone-view.png"])
        self.assertIn(self.lines(), self.own(remote, branch))

    def test_a_refused_second_push_is_a_note_and_the_next_run_pushes_it(self):
        self.image_on()
        self.machine()
        remote, clone, branch = self.repo(seed=False)
        real, count = tb.push, []

        def push(d, b):
            count.append(b)
            if len(count) == 2:
                raise RuntimeError("push failed: offline")
            return real(d, b)

        with unittest.mock.patch.object(tb, "push", side_effect=push):
            got = self.backup(clone)
        self.assertEqual(got, (True, "backup: committed " + ", ".join(FIRST) + ", pushed "
                                     "(phone view skipped: push failed: offline)"))
        self.assertEqual(bf.remote_count(remote, branch), 1)
        self.assertIn("refs/heads/phone-view-m1", refs(remote))
        self.assertEqual(self.backup(clone), (True, "backup: nothing changed, pushed"))
        found = commits(remote, branch)
        self.assertEqual(len(found), 2)
        self.assertEqual(changed_in(remote, found[1]), [OWN])
        self.assertIn(self.lines(), self.own(remote, branch))


class SharedRepo(Base):

    def other_pushes_after_sync(self, remote, files):
        """A stand-in for tracker_backup.sync that runs the real one and then, once, lets another machine push files;
        the other machine's tip is kept in self.other."""
        real, self.other = tb.sync, None

        def sync(d, b):
            out = real(d, b)
            if self.other is None:
                self.other = bf.push_from_other(remote, self.root, files)
            return out
        return unittest.mock.patch.object(tb, "sync", side_effect=sync)

    def test_two_machines_with_the_phone_view_on_both_succeed(self):
        self.image_on()
        remote = bf.make_remote(self.root)
        clone_a = bf.make_clone(remote, os.path.join(self.root, "clone-a"))
        clone_b = bf.make_clone(remote, os.path.join(self.root, "clone-b"))
        branch = bf.branch_of(clone_a)
        self.assertEqual(bf.branch_of(clone_b), branch)
        home_a, home_b = os.path.join(self.root, "a", ".claude"), os.path.join(self.root, "b", ".claude")
        self.machine(home_a, MID, "laptop a")
        self.machine(home_b, MID2, "laptop b")
        rows_a, rows_b = [row("a1", "parked", "task of a")], [row("b1", "parked", "task of b")]
        self.rows = rows_a
        with self.recorder() as rec_a:
            ok, msg = self.backup(clone_a, home_a)
        self.assertTrue(ok, msg)
        before = tip(remote, branch)
        self.rows = rows_b
        with self.recorder() as rec_b:
            got = self.backup(clone_b, home_b)
        self.assertEqual(got, (True, "backup: committed README.md, machines/m2/README.md, "
                                     "machines/m2/machine-settings.json, machines/m2/session-events.jsonl, pushed"))
        diff = bf.run_git("--git-dir", remote, "diff", "--name-only", before, branch).split()
        self.assertEqual([p for p in diff if p != "README.md" and not p.startswith("machines/m2/")], [])
        self.rows = rows_a
        with self.recorder() as rec_a2:
            again = self.backup(clone_a, home_a)
        self.assertEqual(again, (True, "backup: nothing changed, pushed"))
        self.assertEqual(self.shots, 2)
        self.assertEqual(sorted(refs(remote)),
                         sorted(["refs/heads/" + branch, "refs/heads/phone-view-m1", "refs/heads/phone-view-m2"]))
        for mid, data in ((MID, self.made[0]), (MID2, self.made[1])):
            self.assertEqual(bf.remote_count(remote, "phone-view-" + mid), 1)
            self.assertEqual(blob(remote, "phone-view-" + mid + ":phone-view.png"), data, mid)
        for rec, mid in ((rec_a, MID), (rec_a2, MID), (rec_b, MID2)):
            for args in self.pushes(rec):
                if "--force" in args:   # each machine forces only its own image branch
                    self.assertTrue(args[-1].endswith(":refs/heads/phone-view-" + mid), args)
        top = bf.remote_text(remote, branch + ":README.md")
        self.assertEqual(top, tracker.backup_index_markdown([(MID, "laptop a"), (MID2, "laptop b")]))
        self.assertIn("(machines/m1/)", top)
        self.assertIn("(machines/m2/)", top)
        own_a, own_b = self.own(remote, branch, MID), self.own(remote, branch, MID2)
        self.assertIn("task of a", own_a)
        self.assertNotIn("task of b", own_a)
        self.assertIn(self.lines(), own_a)
        self.assertIn("task of b", own_b)
        self.assertNotIn("task of a", own_b)
        self.assertIn(self.lines("/../phone-view-m2/phone-view.png"), own_b)

    def test_a_push_between_sync_and_push_is_rebased_over(self):
        self.image_on()
        self.machine()
        remote, clone, branch = self.repo()
        with self.other_pushes_after_sync(remote, {"machines/m2/session-events.jsonl": '{"session_id": "m2-1"}\n'}), \
                self.recorder() as rec:
            got = self.backup(clone)
        self.assertEqual(got, (True, "backup: committed " + ", ".join(FIRST) + ", pushed after rebasing onto another "
                                     "machine's backup"))
        r = subprocess.run(["git", "--git-dir", remote, "merge-base", "--is-ancestor", self.other, branch],
                           capture_output=True)
        self.assertEqual(r.returncode, 0)   # the other machine's commit was kept: nothing was forced
        pushes = self.pushes(rec)
        data = [a for a in pushes if "HEAD:refs/heads/" + branch in a]
        self.assertEqual(len(data), 2, pushes)
        for args in data:
            for a in args:
                self.assertNotIn(a, ("--force", "--force-with-lease", "-f", "--mirror"), args)
                self.assertFalse(str(a).startswith("+"), args)
        forced = [a for a in pushes if "--force" in a]
        self.assertEqual(len(forced), 1, pushes)
        self.assertTrue(forced[0][-1].endswith(":refs/heads/phone-view-m1"), forced)

    def test_two_machines_joining_at_once_fail_once_then_both_are_listed(self):
        self.image_on()
        self.machine()
        remote, clone, branch = self.repo()
        theirs = {"machines/m2/machine-settings.json": json.dumps({"id": "m2", "label": "laptop b"}, indent=2) + "\n",
                  "README.md": tracker.backup_index_markdown([("m2", "laptop b")])}
        with self.other_pushes_after_sync(remote, theirs):
            got = self.backup(clone)
        self.assertEqual(got, (False, "backup failed: " + tb.CONFLICT))
        for name in ("rebase-merge", "rebase-apply"):
            self.assertFalse(os.path.exists(os.path.join(clone, ".git", name)), name)
        self.assertEqual(bf.run_git("-C", clone, "status", "--porcelain").strip(), "")
        shots = self.shots
        got = self.backup(clone)
        self.assertEqual(got, (True, "backup: committed " + ", ".join(FIRST) + ", pushed" + tb.SET_ASIDE))
        self.assertEqual(self.shots, shots)   # the image of the failed run is on the remote already
        top = bf.remote_text(remote, branch + ":README.md")
        self.assertEqual(top, tracker.backup_index_markdown(tracker.backup_index_entries(clone)))
        self.assertIn("(machines/m1/)", top)
        self.assertIn("(machines/m2/)", top)


class Secrets(Base):

    def test_no_secret_reaches_any_branch_with_the_phone_view_on(self):
        self.image_on()
        remote, clone, branch = self.repo(seed=False)
        # made-up values, built from parts so no scanner mistakes this file for a real secret
        tok = "tok-" + "SECRET-A-" + "1234567890"
        markers = {
            "TOK": tok,
            "NOTE": "tok-" + "SECRET-NOTE",
            "PW": "pw-" + "SECRET-LOGIN",
            "VIEW": "vk-" + "SECRET-VIEW",
            "SHA1": hashlib.sha256(b"made-up token").hexdigest(),
            "SHA2": hashlib.sha256(b"made-up join").hexdigest(),
            "REF": "5ec7" + "e7a1",
            "JOIN": "ctjoin-" + tok,
            "CREATED": "1767225600",
            "hub_tokens": "hub_tokens",
            "hub_pending": "hub_pending",
            "viewer_key": "viewer_key",
            "setup_choice": "setup_choice",
            "new_install": "new_install",
        }
        self.assertEqual(len(markers), 14)
        bf.write_machine(self.personal, MID, label="office laptop",
                         hub_tokens={"http://hub-a:47399": tok},
                         hub_pending={"http://hub-b:47399": {"created": 1767225600, "expired": False}},
                         hubs=[{"url": "http://hub-a:47399", "note": markers["NOTE"]},
                               {"url": "http://" + "u" + ":" + markers["PW"] + "@" + "hub-c:47399"}],
                         setup_choice="join", new_install=True)
        write_json(os.path.join(self.personal, "tracker-hub.json"), {
            "hub": True, "viewer_key": markers["VIEW"],
            "machines": [{"label": "laptop-b", "sha256": markers["SHA1"], "machine_id": "m9",
                          "created": "2026-12-01T10:00:00+08:00"},
                         {"label": "", "sha256": markers["SHA2"], "machine_id": None, "pending": True,
                          "ref": markers["REF"]}]})
        write_json(os.path.join(self.personal, "tracker-config.json"), {"notify": False})
        write_text(os.path.join(self.personal, "session-events.jsonl"), json.dumps({"session_id": "s1"}) + "\n")
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        work = bf.work_files(clone)
        blobs = bf.remote_blobs(remote)
        rels = [os.path.relpath(f, clone).replace(os.sep, "/") for f in work]
        # positive controls: the scan reads the image branch, the machine README and the index
        self.assertIn(self.made[-1], blobs)
        self.assertIn(OWN, rels)
        self.assertIn("README.md", rels)
        self.assertIn("Open the screenshot", self.own(remote, branch))
        self.assertIn("office laptop", bf.remote_text(remote, branch + ":README.md"))
        for f, rel in zip(work, rels):
            data = read_bytes(f)
            for name, value in markers.items():
                self.assertFalse(value.encode("utf-8") in data, f"marker {name} in the clone file {rel}")
        for n, data in enumerate(blobs):
            for name, value in markers.items():
                self.assertFalse(value.encode("utf-8") in data, f"marker {name} in remote blob {n}")
        self.assertEqual([r for r in refs(remote) if r.startswith("refs/tracker/")], [])
        never = ("tracker-machine.json", "tracker-hub.json")
        for o in bf.run_git("--git-dir", remote, "rev-list", "--all", "--objects").splitlines():
            parts = o.split(" ", 1)
            if len(parts) == 2:
                self.assertNotIn(parts[1].rsplit("/", 1)[-1], never, parts[1])


if __name__ == "__main__":
    unittest.main()
