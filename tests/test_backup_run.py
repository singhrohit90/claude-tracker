"""Tests for run_backup() in tracker.py on the per-machine backup layout (phase 6, plan 06-03; BAK-01 to BAK-03, the
data side): one machine backs up into machines/<id>/ of the backup clone with its allow-listed machine-settings.json,
a machine without a usable id, a missing tracker_backup.py and a clone not on a branch are refused, every configured
profile, the WSL files, comments, legacy and the config land in the machine's folder, no secret reaches the clone or
the remote, one backup runs at a time, a killed run's leftovers are undone, several machines share one repo, and the
top-level files of the old layout stay as they are.
Run: python -m unittest discover -s tests -p "test_backup_run.py"

Isolation: every test works in its own temp root. TRACKER_HOME, HOME and USERPROFILE point inside it;
CLAUDE_CONFIG_DIR, TRACKER_BACKUP, GIT_DIR, GIT_WORK_TREE and GIT_INDEX_FILE are removed; the default folder, home()
and every repo are checked to be inside it. git runs only against local bare repos inside the root: no port, no
network, nothing read from or written to the real ~/.claude. The phone view is replaced by a stub returning ([], ""):
this file tests the data side, the phone view has its own tests (PhoneView in tests/test_tracker.py and
tests/test_backup_phone.py).
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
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

tracker.PHONE_IMAGE = False  # run alone no other file sets it, and on Windows a screenshot would start Edge

MID = "m1"
MID2 = "m2"
EVENTS = "machines/m1/session-events.jsonl"
SETTINGS = "machines/m1/machine-settings.json"
LOG = ".claude/tracker.log"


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


def tree(root):
    """The set of relative paths (with /) of every file and folder under root."""
    out = set()
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            out.add(os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/"))
    return out


def blob(remote, spec):
    """The bytes of `git --git-dir <remote> cat-file blob <spec>`."""
    return subprocess.run(["git", "--git-dir", remote, "cat-file", "blob", spec], capture_output=True,
                          check=True).stdout


def log_text(home):
    """tracker.log of that home, "" when missing."""
    try:
        with open(os.path.join(home, "tracker.log"), encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def line(sid, event="start"):
    return json.dumps({"session_id": sid, "event": event}) + "\n"


class Base(unittest.TestCase):
    """root = a temp folder; personal = <root>/.claude (TRACKER_HOME, the default folder), work =
    <root>/.claude-work."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)   # git objects are read-only on Windows
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.personal = os.path.join(self.root, ".claude")
        self.work = os.path.join(self.root, ".claude-work")
        os.makedirs(self.personal)
        os.makedirs(self.work)
        drop = ("CLAUDE_CONFIG_DIR", "TRACKER_BACKUP", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
        env = {k: v for k, v in os.environ.items() if k not in drop}
        env.update(bf.IDENT)
        env.update(TRACKER_HOME=self.personal, HOME=self.root, USERPROFILE=self.root)
        p = unittest.mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.inside(tracker.default_home())
        self.inside(tracker.home())
        s = unittest.mock.patch.object(tracker, "write_phone_view", return_value=([], ""))
        s.start()
        self.addCleanup(s.stop)

    def inside(self, p):
        self.assertTrue(os.path.abspath(p).startswith(os.path.abspath(self.root)), p)

    def repo(self, seed=False, where=None):
        """(remote, clone, branch): a new bare remote in the folder where (default root), seeded with one README.md
        by another clone when seed, and a clone of it at <where>/clone."""
        where = where or self.root
        os.makedirs(where, exist_ok=True)
        remote = bf.make_remote(where)
        if seed:
            bf.push_from_other(remote, where, {"README.md": "base\n"})
        clone = bf.make_clone(remote, os.path.join(where, "clone"))
        self.inside(remote)
        self.inside(clone)
        return remote, clone, bf.branch_of(clone)

    def backup(self, clone, home=None):
        with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": home or self.personal, "TRACKER_BACKUP": clone}):
            return tracker.run_backup()

    def last(self, clone, home=None):
        with unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": home or self.personal, "TRACKER_BACKUP": clone}):
            return tracker.last_backup()

    def files(self, remote, branch):
        return bf.remote_files(remote, branch)

    def machine_file(self):
        return os.path.join(self.personal, "tracker-machine.json")


class Tracer(Base):

    def test_one_machine_backs_up_into_its_own_folder(self):
        remote, clone, branch = self.repo()
        bf.write_machine(self.personal, MID, label="office laptop")
        text = line("s1")
        write_text(os.path.join(self.personal, "session-events.jsonl"), text)
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        self.assertEqual(sorted(self.files(remote, branch)), [SETTINGS, EVENTS])
        self.assertTrue(msg.startswith("backup: committed "), msg)
        self.assertIn(SETTINGS, msg)
        self.assertIn(EVENTS, msg)
        self.assertIn(", pushed", msg)
        self.assertNotIn("after rebasing", msg)
        self.assertEqual(blob(remote, branch + ":" + EVENTS), text.encode("utf-8"))
        self.assertEqual(json.loads(blob(remote, branch + ":" + SETTINGS)), {"id": MID, "label": "office laptop"})
        n = bf.remote_count(remote, branch)
        again = self.backup(clone)
        self.assertEqual(again, (True, "backup: nothing changed, pushed"))
        self.assertEqual(bf.remote_count(remote, branch), n)
        log = log_text(self.personal)
        self.assertIn(msg, log)
        self.assertIn(again[1], log)
        last = self.last(clone)
        self.assertTrue(last["ok_at"])
        self.assertEqual(last["last"], again[1])


class Refuse(Base):

    def test_no_usable_id_is_refused_and_the_machine_file_is_never_created(self):
        mfile = self.machine_file()
        for n, data in enumerate((None, b"{}", b"{bad")):
            with self.subTest(machine_file=data):
                if os.path.exists(mfile):
                    os.remove(mfile)
                if data is not None:
                    write_bytes(mfile, data)
                remote, clone, branch = self.repo(where=os.path.join(self.root, f"s{n}"))
                write_text(os.path.join(self.personal, "session-events.jsonl"), line("s1"))
                ok, msg = self.backup(clone)
                if data == b"{bad":
                    self.assertFalse(ok, msg)
                    self.assertTrue(msg.startswith("backup failed: tracker-machine.json cannot be read: "), msg)
                else:
                    self.assertEqual((ok, msg), (False, "backup failed: " + tracker.BACKUP_NO_ID))
                if data is None:
                    self.assertFalse(os.path.exists(mfile))
                else:
                    self.assertEqual(read_bytes(mfile), data)
                self.assertFalse(os.path.exists(os.path.join(clone, "machines")))
                self.assertEqual(bf.run_git("--git-dir", remote, "for-each-ref").strip(), "")
                self.assertIn(msg, log_text(self.personal))
                last = self.last(clone)
                self.assertEqual(last["ok_at"], "")
                self.assertEqual(last["last"], msg)

    def test_an_id_that_cannot_be_a_folder_name_is_refused(self):
        remote, clone, branch = self.repo()
        write_text(os.path.join(self.personal, "session-events.jsonl"), line("s1"))
        for mid in ("../x", "a/b"):
            with self.subTest(mid=mid):
                write_json(self.machine_file(), {"id": mid})
                before = tree(self.root) - {LOG}
                ok, msg = self.backup(clone)
                self.assertEqual((ok, msg), (False, "backup failed: " + tracker.BACKUP_BAD_ID))
                self.assertEqual(tree(self.root) - {LOG}, before)

    def test_a_missing_tracker_backup_module_is_reported(self):
        remote, clone, branch = self.repo()
        with unittest.mock.patch.dict(sys.modules, {"tracker_backup": None}):
            ok, msg = self.backup(clone)
        self.assertEqual((ok, msg), (False, "backup failed: tracker_backup.py is missing beside tracker.py"))
        self.assertIn(msg, log_text(self.personal))
        self.assertFalse(os.path.exists(self.machine_file()))

    def test_a_clone_not_on_a_branch_is_refused(self):
        remote, clone, branch = self.repo()
        bf.write_machine(self.personal, MID)
        events = os.path.join(self.personal, "session-events.jsonl")
        write_text(events, line("s1"))
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        n = bf.remote_count(remote, branch)
        bf.run_git("-C", clone, "checkout", "-q", "--detach")
        write_text(events, line("s1") + line("s1", "end"))
        self.assertEqual(self.backup(clone), (False, "backup failed: the backup clone is not on a branch"))
        self.assertEqual(bf.remote_count(remote, branch), n)


class Holds(Base):

    def wsl(self):
        """tracker-wsl.json in the default folder with a "root" member (Wsl.setUp's way); returns the WSL user's
        .claude folder under that root."""
        self.wslroot = os.path.join(self.root, "wslroot")
        write_json(os.path.join(self.personal, "tracker-wsl.json"), {"distro": "D", "user": "u", "root": self.wslroot})
        return os.path.join(self.wslroot, "home", "u", ".claude")

    def test_every_profile_wsl_comments_legacy_and_config_land_in_the_machine_folder(self):
        remote, clone, branch = self.repo()
        pwsl = os.path.join(self.root, "p-wsl")
        cfg = {"notify": False, "profiles": [{"dir": self.personal, "label": "personal"},
                                             {"dir": self.work, "label": "work"}, {"dir": pwsl, "label": "wsl"}]}
        config = b"\xef\xbb\xbf" + json.dumps(cfg, indent=2).replace("\n", "\r\n").encode("utf-8") + b"\r\n"
        write_bytes(os.path.join(self.personal, "tracker-config.json"), config)
        write_json(self.machine_file(), {"id": MID})
        wh = self.wsl()
        pw, ps = tracker.profile_folder("work"), tracker.profile_folder("wsl")
        self.assertTrue(pw.startswith("work-"), pw)
        self.assertTrue(ps.startswith("wsl-"), ps)
        top = "machines/m1/"
        sources = {
            top + "session-events.jsonl": (os.path.join(self.personal, "session-events.jsonl"), line("personal-1")),
            top + "session-intent.jsonl": (os.path.join(self.personal, "session-intent.jsonl"), ""),
            top + f"profiles/{pw}/session-events.jsonl": (os.path.join(self.work, "session-events.jsonl"),
                                                          line("work-1")),
            top + f"profiles/{ps}/session-events.jsonl": (os.path.join(pwsl, "session-events.jsonl"),
                                                          line("wsl-profile-1")),
            top + f"profiles/{ps}/session-intent.jsonl": (os.path.join(pwsl, "session-intent.jsonl"),
                                                          line("wsl-profile-2", "parked")),
            top + "wsl/session-events.jsonl": (os.path.join(wh, "session-events.jsonl"), line("distro-1")),
            top + "wsl/session-intent.jsonl": (os.path.join(wh, "session-intent.jsonl"), line("distro-2", "parked")),
            top + "tracker-comments.json": (os.path.join(self.personal, "tracker-comments.json"),
                                            '{"personal-1": [{"id": "a", "text": "a made-up note"}]}\n'),
            top + "tracker-legacy.json": (os.path.join(self.personal, "tracker-legacy.json"),
                                          '[{"name": "an old session"}]\n'),
        }
        for src, text in sources.values():
            write_text(src, text)
        bf.run_git("-C", clone, "config", "core.autocrlf", "false")   # this clone only: line ends kept as written
        write_text(os.path.join(clone, "machines", "m1", "stray.txt"), "stray\n")
        write_text(os.path.join(clone, "notes.txt"), "notes\n")
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        expected = sorted(list(sources) + [SETTINGS, top + "tracker-config.json"])
        self.assertEqual(len(expected), 11)
        self.assertEqual(sorted(self.files(remote, branch)), expected)
        for rel, (src, text) in sources.items():
            self.assertEqual(blob(remote, branch + ":" + rel), read_bytes(src), rel)
        self.assertEqual(blob(remote, branch + ":" + top + "session-intent.jsonl"), b"")   # empty copied empty
        # the tracker's own settings only (review 1 F6): no BOM, LF, never "profiles" or "hubs"
        settings_only = b'{\n  "notify": false\n}\n'
        self.assertEqual(blob(remote, branch + ":" + top + "tracker-config.json"), settings_only)
        self.assertEqual(read_bytes(os.path.join(clone, "machines", "m1", "tracker-config.json")), settings_only)
        status = bf.run_git("-C", clone, "status", "--porcelain", "--untracked-files=all").splitlines()
        self.assertIn("?? machines/m1/stray.txt", status)
        self.assertIn("?? notes.txt", status)
        committed = bf.run_git("--git-dir", remote, "log", "--name-only", "--format=", branch).split()
        self.assertNotIn("machines/m1/stray.txt", committed)
        self.assertNotIn("notes.txt", committed)
        absent = f"machines/m1/profiles/{pw}/session-intent.jsonl"   # work has no intent file: never created
        self.assertFalse(os.path.exists(os.path.join(clone, *absent.split("/"))))
        self.assertNotIn(absent, self.files(remote, branch))

    def test_a_wsl_copy_error_is_a_note_not_a_failure(self):
        remote, clone, branch = self.repo()
        bf.write_machine(self.personal, MID)
        wh = self.wsl()
        write_text(os.path.join(wh, "session-events.jsonl"), line("distro-1"))
        write_text(os.path.join(self.personal, "session-events.jsonl"), line("personal-1"))
        real = tracker.shutil.copyfile
        wslroot = os.path.abspath(self.wslroot)

        def copyfile(src, dst, *a, **kw):
            if os.path.abspath(src).startswith(wslroot):
                raise OSError("wsl unreachable")
            return real(src, dst, *a, **kw)

        with unittest.mock.patch.object(tracker.shutil, "copyfile", side_effect=copyfile):
            ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        self.assertTrue(msg.endswith(" (WSL files skipped: wsl unreachable)"), msg)
        files = self.files(remote, branch)
        self.assertIn(EVENTS, files)
        self.assertEqual([f for f in files if f.startswith("machines/m1/wsl/")], [])


class Settings(Base):

    def test_machine_settings_is_the_allow_list_in_utf8(self):
        remote, clone, branch = self.repo()
        label = "B\u00fcro"
        bf.write_machine(self.personal, MID, label=label, timezone="Asia/Singapore", timezone_set=True,
                         new_install=True, setup_choice="join", hubs=[{"url": "http://hub-a:47399", "label": "hub a"}],
                         profiles=[{"dir": self.personal, "label": "personal"},
                                   {"dir": self.work, "label": "work", "extra": "e"}])
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        raw = blob(remote, branch + ":" + SETTINGS)
        parsed = json.loads(raw.decode("utf-8"))
        self.assertEqual(parsed, {"id": MID, "label": label, "timezone": "Asia/Singapore",
                                  "hubs": [{"url": "http://hub-a:47399", "label": "hub a"}],
                                  "profiles": [{"dir": self.personal, "label": "personal"},
                                               {"dir": self.work, "label": "work"}]})
        self.assertEqual(list(parsed), ["id", "label", "timezone", "hubs", "profiles"])
        self.assertIn(label.encode("utf-8"), raw)
        self.assertNotIn(b"\\u00fc", raw)
        self.assertTrue(raw.endswith(b"\n") and not raw.endswith(b"\n\n"), raw[-5:])


class Secrets(Base):

    def test_no_token_join_code_or_hub_file_value_reaches_the_clone_or_the_remote(self):
        remote, clone, branch = self.repo()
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
        write_text(os.path.join(self.personal, "session-events.jsonl"), line("s1"))
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        work = bf.work_files(clone)
        blobs = bf.remote_blobs(remote)
        # positive control: the scan reads the backup itself
        rels = [os.path.relpath(f, clone).replace(os.sep, "/") for f in work]
        self.assertIn(SETTINGS, rels)
        self.assertIn(b"http://hub-a:47399", blob(remote, branch + ":" + SETTINGS))
        self.assertTrue(any(b"http://hub-a:47399" in b for b in blobs))
        for f, rel in zip(work, rels):
            data = read_bytes(f)
            for name, value in markers.items():
                self.assertFalse(value.encode("utf-8") in data, f"marker {name} in the clone file {rel}")
        for n, data in enumerate(blobs):
            for name, value in markers.items():
                self.assertFalse(value.encode("utf-8") in data, f"marker {name} in remote blob {n}")
        never = ("tracker-machine.json", "tracker-hub.json")
        for rel in rels:
            self.assertNotIn(os.path.basename(rel), never, rel)
        objects = bf.run_git("--git-dir", remote, "rev-list", "--all", "--objects").splitlines()
        for o in objects:
            parts = o.split(" ", 1)
            if len(parts) == 2:
                self.assertNotIn(parts[1].rsplit("/", 1)[-1], never, parts[1])


class OneAtATime(Base):

    def test_a_backup_while_another_runs_is_refused(self):
        remote, clone, branch = self.repo()
        bf.write_machine(self.personal, MID)
        write_text(os.path.join(self.personal, "session-events.jsonl"), line("s1"))
        with tb.lock(clone):
            got = self.backup(clone)
            self.assertEqual(got, (False, "backup failed: another backup is running"))
            self.assertFalse(os.path.exists(os.path.join(clone, "machines")))
            self.assertEqual(bf.run_git("--git-dir", remote, "for-each-ref").strip(), "")
            self.assertIn(got[1], log_text(self.personal))
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)

    def test_a_rebase_left_by_a_killed_run_is_undone_first(self):
        remote, clone, branch = self.repo()
        bf.write_machine(self.personal, MID)
        write_text(os.path.join(self.personal, "session-events.jsonl"), line("s1"))
        ok, msg = self.backup(clone)
        self.assertTrue(ok, msg)
        left = os.path.join(clone, ".git", "rebase-merge")
        os.makedirs(left)
        self.assertEqual(self.backup(clone), (True, "backup: nothing changed, pushed" + tb.REBASE_UNDONE))
        self.assertFalse(os.path.exists(left))


def tip(remote, branch):
    """The remote branch's commit, read at run time (never written to a file)."""
    return bf.run_git("--git-dir", remote, "rev-parse", branch).strip()


def changed(remote, before, after):
    return bf.run_git("--git-dir", remote, "diff", "--name-only", before, after).split()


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

    def test_two_machines_back_up_into_one_repo(self):
        remote = bf.make_remote(self.root)
        clone_a = bf.make_clone(remote, os.path.join(self.root, "clone-a"))
        clone_b = bf.make_clone(remote, os.path.join(self.root, "clone-b"))
        branch = bf.branch_of(clone_a)
        self.assertEqual(bf.branch_of(clone_b), branch)
        home_a, home_b = os.path.join(self.root, "a", ".claude"), os.path.join(self.root, "b", ".claude")
        bf.write_machine(home_a, MID, label="laptop a")
        bf.write_machine(home_b, MID2, label="laptop b")
        ev_a, ev_b = os.path.join(home_a, "session-events.jsonl"), os.path.join(home_b, "session-events.jsonl")
        write_text(ev_a, line("a-1"))
        write_text(ev_b, line("b-1"))
        ok, msg = self.backup(clone_a, home_a)
        self.assertTrue(ok, msg)
        self.assertTrue(msg.startswith("backup: committed machines/m1/"), msg)
        self.assertIn(", pushed", msg)
        self.assertNotIn("after rebasing", msg)
        first = tip(remote, branch)
        self.assertEqual([p for p in bf.remote_files(remote, first) if not p.startswith("machines/m1/")], [])
        self.assertEqual(self.backup(clone_b, home_b), (True, "backup: committed machines/m2/machine-settings.json, "
                                                              "machines/m2/session-events.jsonl, pushed"))
        second = tip(remote, branch)
        self.assertEqual([p for p in changed(remote, first, second) if not p.startswith("machines/m2/")], [])
        write_text(ev_a, line("a-1") + line("a-2"))
        self.assertEqual(self.backup(clone_a, home_a), (True, "backup: committed machines/m1/session-events.jsonl, "
                                                              "pushed"))
        third = tip(remote, branch)
        self.assertEqual(changed(remote, second, third), ["machines/m1/session-events.jsonl"])
        self.assertEqual(sorted(self.files(remote, branch)),
                         ["machines/m1/machine-settings.json", "machines/m1/session-events.jsonl",
                          "machines/m2/machine-settings.json", "machines/m2/session-events.jsonl"])
        self.assertEqual(bf.remote_count(remote, branch), 3)
        self.assertEqual(blob(remote, branch + ":machines/m1/session-events.jsonl"), read_bytes(ev_a))
        self.assertEqual(blob(remote, branch + ":machines/m2/session-events.jsonl"), read_bytes(ev_b))

    def test_a_push_between_sync_and_push_is_rebased_over(self):
        remote, clone, branch = self.repo(seed=True)
        bf.write_machine(self.personal, MID)
        write_text(os.path.join(self.personal, "session-events.jsonl"), line("s1"))
        with self.other_pushes_after_sync(remote, {"machines/m2/session-events.jsonl": line("m2-1")}), \
                unittest.mock.patch.object(tb, "git", wraps=tb.git) as g:
            got = self.backup(clone)
        self.assertEqual(got, (True, "backup: committed machines/m1/machine-settings.json, "
                                     "machines/m1/session-events.jsonl, pushed after rebasing onto another machine's "
                                     "backup"))
        self.assertTrue(log_text(self.personal).rstrip("\n").endswith(" " + got[1]))
        self.assertEqual(sorted(self.files(remote, branch)),
                         ["README.md", "machines/m1/machine-settings.json", "machines/m1/session-events.jsonl",
                          "machines/m2/session-events.jsonl"])
        r = subprocess.run(["git", "--git-dir", remote, "merge-base", "--is-ancestor", self.other, branch],
                           capture_output=True)
        self.assertEqual(r.returncode, 0)   # the other machine's commit was kept: nothing was forced
        self.assertEqual(bf.remote_count(remote, branch), 3)
        pushes = [c.args[1:] for c in g.call_args_list if len(c.args) > 1 and c.args[1] == "push"]
        self.assertEqual(len(pushes), 2, pushes)
        for args in pushes:
            for a in args:
                self.assertNotIn(a, ("--force", "--force-with-lease", "-f", "--mirror"), args)
                self.assertFalse(a.startswith("+"), args)

    def test_a_clash_is_reported_once_and_the_next_backup_sets_it_aside(self):
        remote, clone, branch = self.repo(seed=True)
        bf.write_machine(self.personal, MID)
        own = line("own-1")
        write_text(os.path.join(self.personal, "session-events.jsonl"), own)
        theirs = line("theirs-1")
        with self.other_pushes_after_sync(remote, {EVENTS: theirs}):
            got = self.backup(clone)
        self.assertEqual(got, (False, "backup failed: " + tb.CONFLICT))
        self.assertIn(got[1], log_text(self.personal))
        for name in ("rebase-merge", "rebase-apply"):
            self.assertFalse(os.path.exists(os.path.join(clone, ".git", name)), name)
        self.assertEqual(tb.current_branch(clone), branch)
        self.assertEqual(bf.run_git("-C", clone, "status", "--porcelain").strip(), "")
        self.assertEqual(blob(remote, branch + ":" + EVENTS), theirs.encode("utf-8"))
        self.assertEqual(self.backup(clone), (True, "backup: committed machines/m1/machine-settings.json, "
                                                    "machines/m1/session-events.jsonl, pushed" + tb.SET_ASIDE))
        self.assertEqual(blob(remote, branch + ":" + EVENTS), own.encode("utf-8"))
        r = subprocess.run(["git", "-C", clone, "rev-parse", "-q", "--verify", tb.UNPUSHED_REF], capture_output=True)
        self.assertEqual(r.returncode, 0)


class OldLayout(Base):

    def test_old_top_level_files_stay_as_they_are(self):
        remote = bf.make_remote(self.root)
        seeded = bf.seed_v1(remote, self.root, tracker.PHONE_MARK + "\nold tables\n")
        clone = bf.make_clone(remote, os.path.join(self.root, "clone"))
        branch = bf.branch_of(clone)
        seed = tip(remote, branch)
        bf.write_machine(self.personal, MID)
        write_text(os.path.join(self.personal, "session-events.jsonl"), line("s1"))
        self.assertEqual(self.backup(clone), (True, "backup: committed machines/m1/machine-settings.json, "
                                                    "machines/m1/session-events.jsonl, pushed"))
        self.assertEqual(len(seeded), 7)
        for rel, data in seeded.items():
            self.assertEqual(blob(remote, branch + ":" + rel), data, rel)
            self.assertTrue(os.path.isfile(os.path.join(clone, *rel.split("/"))), rel)
        self.assertEqual(sorted(changed(remote, seed, branch)),
                         ["machines/m1/machine-settings.json", "machines/m1/session-events.jsonl"])


class DocString(Base):

    def test_the_docstring_says_what_the_backup_holds(self):
        lines = tracker.__doc__.splitlines()
        flat = lambda part: " ".join(" ".join(part).split())   # a phrase may wrap across lines
        start = next(n for n, x in enumerate(lines) if x.startswith("  tracker-machine.json"))
        hub = next(n for n, x in enumerate(lines) if x.startswith("  tracker-hub.json"))
        after = next(n for n in range(hub + 1, len(lines)) if lines[n].startswith("  tracker-"))
        machine = flat(lines[start:hub])
        for word in ("machine-settings.json", '"hubs"', '"profiles"', "hub_tokens", "hub_pending"):
            self.assertIn(word, machine)
        self.assertIn("Never backed up", flat(lines[hub:after]))
        cmd = next(n for n, x in enumerate(lines) if x.startswith("  python tracker.py backup"))
        end = next(n for n in range(cmd + 1, len(lines)) if not lines[n].startswith(" " * 20))
        self.assertIn("machines/<id>/", flat(lines[cmd:end]))


if __name__ == "__main__":
    unittest.main()
