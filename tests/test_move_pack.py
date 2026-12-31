"""Session move: move-out and session-pull between two fake laptops that share a folder.

Each laptop is a folder with its own home (.claude) and projects folder; the only git remote is a local bare repo. The
repos are made once per class and copied per test (starting git is the slow part on Windows). Nothing here reads or
writes the real ~/.claude, and claude itself is never started.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import contextlib
import errno
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import unittest.mock
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import backup_fixtures as bf  # noqa: E402
import tracker  # noqa: E402
import tracker_move  # noqa: E402
import tracker_pack as pack  # noqa: E402

SID = "11111111-2222-3333-4444-555555555555"
OTHER = "99999999-2222-3333-4444-555555555555"
IDS = {"A": "a" * 32, "B": "b" * 32}


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return path


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Laptops(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seed_dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.seed_dir.cleanup)
        cls.seed = os.path.realpath(cls.seed_dir.name)
        remote = bf.make_remote(cls.seed)
        bf.push_from_other(remote, cls.seed, {"src/app.py": "print(1)\n", ".gitignore": ".env\nLEARN.md\nHANDOFF*\n"})
        bf.make_clone(remote, os.path.join(cls.seed, "A", "work", "proj"))
        bf.make_clone(remote, os.path.join(cls.seed, "B", "src", "proj"))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(os.path.realpath(tmp.name), "t")
        shutil.copytree(self.seed, self.root)
        self.remote = os.path.join(self.root, "remote.git")
        self.shared = os.path.join(self.root, "shared")
        os.makedirs(self.shared)
        env = unittest.mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in ("CLAUDE_CONFIG_DIR", "TRACKER_BACKUP"):
            os.environ.pop(name, None)
        for lap, base in (("A", "work"), ("B", "src")):
            config = os.path.join(self.root, lap, base, "proj", ".git", "config")
            old = read(config)
            new = "\n".join("\turl = " + self.remote.replace("\\", "/") if x.strip().startswith("url =") else x
                            for x in old.split("\n"))
            write(config, new)
            bf.write_machine(self.home(lap), IDS[lap], "laptop " + lap, session_move={
                "folder": self.shared, "projects": os.path.join(self.root, lap, base), "personal": []})
        self.version = {"A": "2.1.358", "B": "2.1.358"}
        self.alive = set()
        for name, new in (("claude_version", lambda: self.version[self.lap]),
                          ("ALIVE", lambda pid, started: pid in self.alive)):
            p = unittest.mock.patch.object(pack, name, new)
            p.start()
            self.addCleanup(p.stop)
        self.on("A")

    # ------------------------------------------------ helpers
    def home(self, lap):
        return os.path.join(self.root, lap, ".claude")

    def on(self, lap):
        self.lap = lap
        os.environ.update(TRACKER_HOME=self.home(lap), HOME=os.path.join(self.root, lap),
                          USERPROFILE=os.path.join(self.root, lap))

    def proj(self, lap=None):
        lap = lap or self.lap
        return os.path.join(self.root, lap, "work" if lap == "A" else "src", "proj")

    def project_dir(self, lap=None, folder=None):
        lap = lap or self.lap
        return os.path.join(self.home(lap), "projects", pack.folder_key(folder or self.proj(lap)))

    def transcript(self, lap=None, sid=SID):
        return os.path.join(self.project_dir(lap), sid + ".jsonl")

    def memory(self, lap, name):
        return os.path.join(self.project_dir(lap), "memory", name)

    def say(self, text, sid=SID, folder=None, age=600):
        """Add one line to the session on the current laptop, as if it was closed `age` seconds ago."""
        folder = folder or self.proj()
        f = os.path.join(self.project_dir(folder=folder), sid + ".jsonl")
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({"type": "user", "sessionId": sid, "cwd": folder,
                                 "message": {"role": "user", "content": text}}) + "\n")
        os.utime(f, (time.time() - age,) * 2)
        return f

    def git(self, *args, lap=None):
        return bf.run_git("-C", self.proj(lap), *args)

    def commit(self, rel, text, lap=None, push=True):
        write(os.path.join(self.proj(lap), *rel.split("/")), text)
        self.git("add", "--", rel, lap=lap)
        self.git("-c", "commit.gpgSign=false", "commit", "--no-verify", "-q", "-m", "c", lap=lap)
        if push:
            self.git("push", "--no-verify", "-q", "origin", "HEAD", lap=lap)

    def refused(self, needle, fn, *args, **kw):
        with self.assertRaises(pack.Refused) as e:
            fn(*args, **kw)
        self.assertIn(needle, str(e.exception))
        return str(e.exception)

    def everything(self):
        """{path: bytes} of both homes, both projects (not .git) and the shared folder."""
        out = {}
        for d, dirs, names in os.walk(self.root):
            dirs[:] = [x for x in dirs if x not in (".git", "remote.git") and not x.startswith("other-")]
            for n in names:
                if n == "lock":   # the empty lock file of the move commands
                    continue
                with open(os.path.join(d, n), "rb") as f:
                    out[os.path.relpath(os.path.join(d, n), self.root)] = f.read()
        return out

    def state(self):
        h = tracker_move.FolderStateStore(self.shared).holder([SID])
        return h["state"], h["machine"], h["claimed_by"]

    def packs(self):
        return [n for _, _, names in os.walk(self.shared) for n in names if n.endswith(".zip")]

    def resumable(self):
        """The laptops on which the session could be resumed now."""
        return [lap for lap in "AB" if pack.copies(SID, [{"dir": self.home(lap), "label": ""}])]

    def there(self):
        """The session with memory and notes, moved out of A; now on B."""
        self.say("one")
        lines = pack.move_out(SID)
        self.on("B")
        return lines


class RoundTrip(Laptops):
    def test_there_and_back_and_there_again(self):
        self.say("one")
        write(os.path.join(self.project_dir(), SID, "subagents", "agent-1.jsonl"), "{}\n")
        write(self.memory("A", "MEMORY.md"), "- a\n")
        write(os.path.join(self.proj(), "HANDOFF.md"), "next: x\n")
        write(os.path.join(self.proj(), ".env"), "SECRET=1\n")
        write(os.path.join(self.proj(), ".claude", "settings.local.json"), "{}\n")
        self.git("config", "core.excludesFile", write(os.path.join(self.root, "ex"), ".claude/\n"))
        first = read(self.transcript("A"))
        out = "\n".join(pack.move_out(SID))
        self.assertIn(".env (ignored by git)", out)
        self.assertEqual((self.resumable(), self.state()), ([], ("offered", IDS["A"], "")))
        self.assertEqual(self.git("status", "--porcelain"), "")

        self.on("B")
        out = pack.pull()
        self.assertIn(f'claude --resume "{SID}"', out[-1])
        self.assertIn(self.proj("B"), out[-1])
        self.assertEqual(read(self.transcript("B")), first, "the transcript is never edited")
        self.assertTrue(os.path.isfile(os.path.join(self.project_dir("B"), SID, "subagents", "agent-1.jsonl")))
        self.assertEqual(read(self.memory("B", "MEMORY.md")), "- a\n")
        self.assertEqual(read(os.path.join(self.proj("B"), "HANDOFF.md")), "next: x\n")
        for absent in (".env", os.path.join(".claude", "settings.local.json")):
            self.assertFalse(os.path.exists(os.path.join(self.proj("B"), absent)), absent)
        self.assertEqual((self.resumable(), self.state(), self.packs()), (["B"], ("held", IDS["B"], ""), []))

        self.say("two")   # the transcript now names both folders
        write(os.path.join(self.proj("B"), "HANDOFF.md"), "next: y\n")
        pack.move_out(SID)
        self.on("A")
        out = "\n".join(pack.pull(SID))
        self.assertNotIn("Changed on both", out)
        self.assertEqual(read(os.path.join(self.proj("A"), "HANDOFF.md")), "next: y\n", "changed on one side only")
        self.assertEqual((self.resumable(), read(self.transcript("A")).count("\n")), (["A"], 2))
        self.say("three")
        pack.move_out(SID)
        self.on("B")
        pack.pull()
        self.assertEqual((self.resumable(), read(self.transcript("B")).count("\n")), (["B"], 3))

    def marks(self, lap):
        self.on(lap)
        return tracker.mark_state(tracker.read_marks(wsl=False))

    def test_a_hidden_session_arrives_hidden(self):
        for mark in ("hide", "pin"):
            tracker.append_json(tracker.path(tracker.MARKS_FILE), tracker.mark_line(mark, "session:" + SID, True))
        self.there()
        seen = []
        place = pack._place

        def then_look(src, dest):
            seen.append((os.path.basename(dest), self.marks("B")["hide"]))
            place(src, dest)
        with unittest.mock.patch.object(pack, "_place", then_look):
            self.assertIn("so it is hidden here too", "\n".join(pack.pull()))
        self.assertIn((SID + ".jsonl", ["session:" + SID]), seen, "hidden before it is in the list")
        self.assertEqual(self.marks("B"), {"pin": ["session:" + SID], "hide": ["session:" + SID]})

    def test_a_hide_on_the_id_before_clear_moves_too(self):
        tracker.append_json(tracker.path(tracker.MARKS_FILE), tracker.mark_line("hide", "session:" + OTHER, True))
        with unittest.mock.patch.object(pack, "_earlier_ids", return_value=[OTHER]):
            self.there()
        pack.pull()
        self.assertEqual(self.marks("B")["hide"], ["session:" + SID])

    def test_a_hide_made_in_wsl_moves_too(self):
        root = os.path.join(self.root, "linux")
        marks = os.path.join(root, "home", "u", ".claude", tracker.MARKS_FILE)
        write(marks, json.dumps(tracker.mark_line("hide", "session:" + SID, True)) + "\n")
        write(os.path.join(self.home("A"), "tracker-wsl.json"), json.dumps({"distro": "d", "user": "u", "root": root}))
        self.addCleanup(tracker._wsl_marks.clear)
        self.there()
        tracker._wsl_marks.clear()   # the other laptop is another process
        self.assertIn("so it is hidden here too", "\n".join(pack.pull()))

    def test_move_out_says_when_wsl_could_not_be_read(self):
        write(os.path.join(self.home("A"), "tracker-wsl.json"),
              json.dumps({"distro": "d", "user": "u", "root": os.path.join(self.root, "off")}))
        self.assertIn("made in WSL could not be read", "\n".join(self.there()))

    def test_unhidden_there_and_moved_back(self):
        tracker.append_json(tracker.path(tracker.MARKS_FILE), tracker.mark_line("hide", "session:" + SID, True))
        self.there()
        pack.pull()
        lines = tracker.read_marks(wsl=False)
        tracker.append_json(tracker.path(tracker.MARKS_FILE), tracker.mark_line("hide", "session:" + SID, False, lines))
        self.say("two")
        pack.move_out(SID)
        self.on("A")
        self.assertIn("hidden on this computer from before", "\n".join(pack.pull()))

    def test_an_earlier_id_that_was_resumed_is_a_session_of_its_own(self):
        at = lambda n: f"2026-12-29T10:{n:02}:00+08:00"
        base = {"cwd": self.proj(), "pid": 5}
        events = [dict(base, session_id=OTHER, at=at(0), event="start", source="startup"),
                  dict(base, session_id=OTHER, at=at(5), event="end", reason="clear"),
                  dict(base, session_id=SID, at=at(5), event="start", source="clear"),
                  dict(base, session_id=SID, at=at(9), event="end", reason="prompt_input_exit")]
        file = os.path.join(self.home("A"), "session-events.jsonl")
        write(file, "".join(json.dumps(e) + "\n" for e in events))
        self.assertEqual(pack._earlier_ids(self.home("A"), SID), [OTHER])
        events.append(dict(base, session_id=OTHER, at=at(20), event="start", source="resume", pid=6))
        write(file, "".join(json.dumps(e) + "\n" for e in events))
        self.assertEqual(pack._earlier_ids(self.home("A"), SID), [])
        self.assertEqual(pack._earlier_ids(self.home("A"), SID, resumed=True), [OTHER])

    def test_a_pack_left_by_a_stopped_pull_is_removed_by_the_next(self):
        self.there()
        with unittest.mock.patch.object(pack, "_remove_pack", return_value=""):
            pack.pull()
        self.assertEqual(len(self.packs()), 1)
        self.refused("already moved it in", pack.pull, SID)
        self.assertEqual((self.packs(), self.resumable()), ([], ["B"]))

    def test_the_only_copy_left_is_never_removed(self):
        self.there()
        with unittest.mock.patch.object(pack, "_remove_pack", return_value=""):
            pack.pull()
        os.remove(self.transcript("B"))   # stopped after the records said it arrived, and undone
        self.refused("already moved it in", pack.pull, SID)
        self.assertEqual(len(self.packs()), 1)

    def test_a_window_that_goes_by_an_earlier_id(self):
        self.say("one")
        with unittest.mock.patch.object(pack, "_earlier_ids", lambda c, s, resumed=False: [OTHER] if resumed else []), \
                unittest.mock.patch.object(pack, "running", return_value=[(OTHER, "w")]):
            self.refused("the session is open here", pack.move_out, SID)

    def test_an_ordinary_session_brings_no_marks(self):
        self.there()
        self.assertNotIn("hidden", "\n".join(pack.pull()))
        self.assertEqual(self.marks("B"), {"pin": [], "hide": []})

    def test_no_move_while_the_hides_cannot_be_read(self):
        self.say("one")
        write(os.path.join(self.home("A"), tracker.MARKS_FILE), "broken\n")
        self.refused("not known whether you hid this session", pack.move_out, SID)
        self.assertEqual((self.resumable(), self.state()[0], self.packs()), (["A"], "none", []))

    def test_repo_is_brought_to_the_branch(self):
        self.git("switch", "-q", "-c", "feature/x")
        self.commit("src/new.py", "2\n")
        self.there()
        pack.pull()
        self.assertEqual(self.git("branch", "--show-current").strip(), "feature/x")
        self.assertTrue(os.path.isfile(os.path.join(self.proj("B"), "src", "new.py")))
        self.assertEqual(self.git("rev-parse", "HEAD", lap="A"), self.git("rev-parse", "HEAD", lap="B"))

    def test_session_in_a_subfolder(self):
        sub = os.path.join(self.proj("A"), "src")
        self.say("one", folder=sub)
        pack.move_out(SID)
        self.on("B")
        pack.pull()
        self.assertTrue(os.path.isfile(os.path.join(
            self.project_dir("B", os.path.join(self.proj("B"), "src")), SID + ".jsonl")))

    def test_folder_without_git(self):
        plain = os.path.join(self.root, "A", "work", "plain")
        write(os.path.join(plain, "HANDOFF.md"), "h\n")
        self.say("one", folder=plain)
        self.assertIn("not a git repo", "\n".join(pack.move_out(SID)))
        self.on("B")
        self.version["B"] = "2.1.358"
        target = os.path.join(self.root, "B", "src", "plain")
        pack.pull(folder=target)
        self.assertEqual(read(os.path.join(target, "HANDOFF.md")), "h\n")
        self.assertEqual(self.resumable(), ["B"])

    def test_after_clear_the_earlier_id_finds_it(self):
        with unittest.mock.patch.object(pack, "_earlier_ids", return_value=[OTHER]):
            self.there()
        pack.pull(OTHER)
        self.assertEqual(self.resumable(), ["B"])


class MoveOutRefuses(Laptops):
    def check(self, needle, **kw):
        before = self.everything()
        self.refused(needle, pack.move_out, SID, **kw)
        self.assertEqual(self.everything(), before, "a refusal changes nothing")

    def test_every_kind_of_work_left_behind_at_once(self):
        self.say("one")
        self.commit("src/b.py", "1\n", push=False)
        write(os.path.join(self.proj(), "src", "app.py"), "stash\n")
        bf.run_git("-C", self.proj(), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "stash")
        write(os.path.join(self.proj(), "src", "app.py"), "changed\n")
        write(os.path.join(self.proj(), "new.py"), "1\n")
        before = self.everything()
        why = self.refused("uncommitted changes", pack.move_out, SID)
        for part in ("src/app.py", "new.py", "not pushed", "stashed changes"):
            self.assertIn(part, why)
        self.assertEqual(self.everything(), before)

    def test_unfinished_work_in_another_worktree(self):
        self.say("one")
        other = os.path.join(self.root, "A", "work", "wt")
        self.git("worktree", "add", "-q", "--detach", other)
        write(os.path.join(other, "src", "app.py"), "changed\n")
        self.check("uncommitted work in the worktree")

    def test_session_in_a_worktree(self):
        other = os.path.join(self.root, "A", "work", "wt")
        self.git("worktree", "add", "-q", "--detach", other)
        self.say("one", folder=other)
        self.check("git worktree")

    def test_detached_head(self):
        self.say("one")
        self.git("switch", "-q", "--detach")
        self.check("on no branch")

    def test_branch_behind(self):
        self.say("one")
        bf.push_from_other(self.remote, self.root, {"src/z.py": "1\n"})
        self.check("not the same as origin/")

    def test_open_or_just_used(self):
        self.say("one", age=5)
        self.check("last 2 minutes")
        self.say("two")
        write(os.path.join(self.home("A"), "sessions", "7.json"),
              json.dumps({"pid": 7, "sessionId": SID, "cwd": self.proj(), "startedAt": 1}))
        self.alive = {7}
        self.check("open here")
        self.alive = set()   # the file of a dead process
        pack.move_out(SID)

    def test_open_under_the_id_from_before_clear(self):
        self.say("one")
        write(os.path.join(self.home("A"), "sessions", "7.json"),
              json.dumps({"pid": 7, "sessionId": OTHER, "cwd": self.proj(), "startedAt": 1}))
        self.alive = {7}
        with unittest.mock.patch.object(pack, "_earlier_ids", return_value=[OTHER]):
            self.check("open here")

    def test_branch_deleted_on_the_remote(self):
        self.git("switch", "-q", "-c", "feature/x")
        self.commit("src/new.py", "2\n")
        bf.run_git("--git-dir", self.remote, "branch", "-D", "feature/x")
        self.say("one")
        self.check("is not on origin")

    def test_not_here_not_set_up_bad_id(self):
        self.check("not in this computer's list")
        self.refused("not a full session ID", pack.move_out, "../x")
        bf.write_machine(self.home("A"), IDS["A"], session_move=None)
        self.refused("not set up", pack.move_out, SID)

    def test_two_copies(self):
        self.say("one")
        write(os.path.join(self.home("A"), "projects", "elsewhere", SID + ".jsonl"), "{}\n")
        self.check("several copies")

    def test_twice(self):
        self.there()
        self.on("A")
        self.check("moved out before")


class MoveOutFails(Laptops):
    """Each step in turn fails; afterwards the session is where it was, and no offer or pack is left."""

    def broken(self, owner, name, effect=OSError("disk full")):
        f = self.say("one")
        write(os.path.join(self.project_dir(), SID, "tool.txt"), "x\n")
        text = read(f)
        kw = {"return_value": None} if effect is None else {"side_effect": effect}
        with unittest.mock.patch.object(owner, name, **kw):
            with self.assertRaises((OSError, pack.Refused)):
                pack.move_out(SID)
        self.assertEqual((self.resumable(), read(f), self.packs(), self.state()[0]), (["A"], text, [], "none"))
        self.assertTrue(os.path.isfile(os.path.join(self.project_dir(), SID, "tool.txt")))
        pack.move_out(SID)   # and it works the next time
        self.assertEqual((self.resumable(), self.state()[0]), ([], "offered"))

    def test_build(self):
        self.broken(pack, "_build")

    def test_save(self):
        self.broken(tracker_move.FolderPackStore, "save")

    def test_fetch_back(self):
        self.broken(tracker_move.FolderPackStore, "fetch")

    def test_put_away(self):
        self.broken(pack, "_put_away")

    def test_offer(self):
        self.broken(tracker_move.FolderStateStore, "offer")

    def test_offer_lost(self):
        self.broken(tracker_move.FolderStateStore, "offer", None)

    def test_transcript_locked(self):
        real = pack._move

        def move(src, dst):
            if src.endswith(".jsonl") and pack.KEEP in dst:
                raise PermissionError("in use")
            real(src, dst)
        self.broken(pack, "_move", move)


    def test_used_while_the_pack_was_copied(self):
        f = self.say("one")
        real = tracker_move.FolderPackStore.fetch

        def fetch(store, ref, dest):
            real(store, ref, dest)
            self.say("typed meanwhile")
        with unittest.mock.patch.object(tracker_move.FolderPackStore, "fetch", fetch):
            self.refused("was used while", pack.move_out, SID)
        self.assertEqual((read(f).count("\n"), self.resumable(), self.packs(), self.state()[0]), (2, ["A"], [], "none"))

    def test_one_move_command_at_a_time(self):
        self.say("one")
        real, seen = tracker_move.FolderPackStore.save, []

        def save(store, *args):
            seen.append(self.refused("still running", pack.cancel, SID))
            return real(store, *args)
        with unittest.mock.patch.object(tracker_move.FolderPackStore, "save", save):
            pack.move_out(SID)
        self.assertEqual((len(seen), self.state()[0], len(self.packs())), (1, "offered", 1))

    def test_killed_after_the_pack_was_saved(self):
        class Killed(BaseException):
            pass
        self.say("one")
        with unittest.mock.patch.object(pack, "_put_away", side_effect=Killed), \
                unittest.mock.patch.object(pack, "_remove_pack", side_effect=Killed):   # no clean-up ran either
            with self.assertRaises(Killed):
                pack.move_out(SID)
        out = next(n for n in os.listdir(os.path.join(self.home("A"), pack.KEEP)) if n.startswith("out-"))
        write(os.path.join(self.home("A"), pack.KEEP, out, "pack.zip.1.part"), "half read back")
        self.assertEqual((len(self.packs()), self.resumable()), (1, ["A"]))
        self.refused("already", pack.cancel, SID)
        self.assertEqual(self.packs(), [])
        self.assertEqual(sorted(os.listdir(os.path.join(self.home("A"), pack.KEEP))), ["last-pack", "lock"])

    def test_a_pack_that_cannot_be_deleted_is_named(self):
        self.say("one")
        with unittest.mock.patch.object(tracker_move.FolderStateStore, "offer", return_value=None), \
                unittest.mock.patch.object(tracker_move.FolderPackStore, "remove", side_effect=OSError("x")):
            self.assertIn(".zip", self.refused("could not be deleted", pack.move_out, SID))
        self.assertEqual(self.resumable(), ["A"])


class Cancel(Laptops):
    def test_by_an_id_from_before_clear(self):
        write(self.transcript("A", OTHER), "{}\n")
        with unittest.mock.patch.object(pack, "_earlier_ids", return_value=[OTHER]):
            self.say("one")
            pack.move_out(SID)
        pack.cancel(OTHER)
        self.assertEqual((self.resumable(), self.packs()), (["A"], []))

    def test_back(self):
        f = self.say("one")
        write(os.path.join(self.project_dir(), SID, "tool.txt"), "x\n")
        text = read(f)
        pack.move_out(SID)
        pack.cancel(SID)
        self.assertEqual((self.resumable(), read(f), self.packs()), (["A"], text, []))
        self.assertTrue(os.path.isfile(os.path.join(self.project_dir(), SID, "tool.txt")))
        self.on("B")
        self.refused("no session is waiting", pack.pull, SID)

    def test_after_a_crash_before_the_offer(self):
        f = self.say("one")
        away = os.path.join(self.home("A"), pack.KEEP, "out-20260101-000000-000000-x")
        write(os.path.join(away, "moved.json"), json.dumps({"id": SID, "transcript": f}))
        pack._put_away(f, away)
        self.assertEqual(self.resumable(), [])
        pack.cancel(SID)
        self.assertEqual(self.resumable(), ["A"])

    def test_refused_once_taken(self):
        self.there()
        self.refused("not by this computer", pack.cancel, SID)
        pack.pull()
        self.on("A")
        self.refused("already moved it in", pack.cancel, SID)
        self.assertEqual(self.resumable(), ["B"])


class PullRefuses(Laptops):
    def check(self, needle, *args, **kw):
        before, state = self.everything(), self.state()
        why = self.refused(needle, pack.pull, *args, **kw)
        self.assertEqual((self.everything(), self.state()), (before, state), "a refusal changes nothing")
        return why

    def test_nothing_or_several_waiting(self):
        self.on("B")
        self.check("no session is waiting")
        self.on("A")
        self.say("x", sid=OTHER)
        pack.move_out(OTHER)
        self.there()
        why = self.check("several sessions")
        self.assertIn(SID, why)
        pack.pull(OTHER)
        pack.pull()
        self.assertEqual(self.resumable(), ["B"])

    def test_own_offer_and_second_pull(self):
        self.there()
        self.on("A")
        self.check("--cancel", SID)
        self.on("B")
        pack.pull()
        self.check("already moved it in", SID)

    def test_pack_missing_or_half_synced(self):
        self.there()
        path = next(os.path.join(d, n) for d, _, names in os.walk(self.shared) for n in names if n.endswith(".zip"))
        with open(path, "rb") as f:
            data = f.read()
        with open(path, "wb") as f:
            f.write(data[:-10])
        self.check("still syncing")
        os.remove(path)
        self.check("not here yet")

    def test_repo_with_local_changes_or_commits(self):
        self.there()
        write(os.path.join(self.proj("B"), "src", "app.py"), "mine\n")
        self.check("uncommitted changes")
        self.git("checkout", "-q", "--", "src/app.py")
        self.commit("src/mine.py", "1\n", push=False)
        self.check("not pushed")

    def test_no_clone_or_another_repo(self):
        self.there()
        os.rename(self.proj("B"), self.proj("B") + "-moved")
        # on one machine the fake laptops share a disk, so A's folder must not be found either
        os.rename(self.proj("A"), self.proj("A") + "-moved")
        self.assertIn("remote", self.check("not on this computer"))
        os.rename(self.proj("B") + "-moved", self.proj("B"))
        self.git("remote", "set-url", "origin", "https://example.invalid/x/other.git")
        self.check("another repo")

    def test_older_claude(self):
        self.there()
        self.version["B"] = "2.1.99"
        self.check("older than 2.1.358")
        pack.pull(force=True)
        self.assertEqual(self.resumable(), ["B"])

    def test_other_session_open_in_the_repo(self):
        self.git("switch", "-q", "-c", "feature/x")
        self.commit("src/new.py", "2\n")
        self.there()
        write(os.path.join(self.home("B"), "sessions", "8.json"),
              json.dumps({"pid": 8, "sessionId": OTHER, "cwd": self.proj("B"), "startedAt": 1}))
        self.alive = {8}
        self.check("another Claude session is open")

    def test_newer_or_different_copy_here(self):
        self.there()
        kept = pack.put_away_copies(SID, [{"dir": self.home("A")}])[0]
        shutil.copyfile(kept, self.say("x"))
        self.say("more")
        self.check("NEWER")
        write(self.transcript("B"), '{"other": 1}\n')
        self.check("DIFFERENT")

    def test_older_copy_here_is_set_aside(self):
        self.there()
        kept = pack.put_away_copies(SID, [{"dir": self.home("A")}])[0]
        old = os.path.join(self.home("B"), "projects", "elsewhere", SID + ".jsonl")
        write(old, read(kept)[:20])
        pack.pull()
        self.assertFalse(os.path.exists(old))
        self.assertEqual(len(pack.copies(SID, [{"dir": self.home("B"), "label": ""}])), 1)

    def test_profile_kind(self):
        self.say("one")
        pack.move_out(SID)   # "personal" is empty on A: a work session
        self.on("B")
        bf.write_machine(self.home("B"), IDS["B"], profiles=[{"dir": self.home("B"), "label": "personal"}],
                         session_move={"folder": self.shared, "projects": os.path.join(self.root, "B", "src"),
                                       "personal": ["personal"]})
        self.check("this is a work session")


class PullFails(Laptops):
    def broken(self, owner, name, effect=OSError("disk full"), then=lambda: None):
        write(self.memory("A", "note.md"), "from A\n")
        self.there()
        write(self.memory("B", "MEMORY.md"), "- b\n")
        old = os.path.join(self.home("B"), "projects", "elsewhere", SID + ".jsonl")
        write(old, "")
        before = {k: v for k, v in self.everything().items() if "tracker.log" not in k}
        kw = {"return_value": False} if effect is None else {"side_effect": effect}
        with unittest.mock.patch.object(owner, name, **kw):
            with self.assertRaises((OSError, pack.Refused)):
                pack.pull()
        after = self.everything()
        for k, v in before.items():
            self.assertEqual(after.get(k), v, k)
        self.assertFalse(os.path.exists(self.memory("B", "note.md")))
        self.assertFalse(os.path.exists(self.transcript("B")))
        self.assertEqual((self.state(), len(self.packs())), (("offered", IDS["A"], ""), 1))
        then()
        pack.pull()
        self.assertEqual((self.resumable(), self.state()[0]), (["B"], "held"))

    def test_landing_a_note(self):
        self.broken(pack, "_land_note")

    def test_landing_the_transcript(self):
        real = pack._place

        def place(src, dest):
            if dest.endswith(SID + ".jsonl"):
                raise OSError("disk full")
            real(src, dest)
        self.broken(pack, "_place", place)

    def test_the_repo_goes_back_to_its_branch(self):
        self.git("switch", "-q", "-c", "feature/x")
        self.commit("src/new.py", "2\n")
        was = self.git("branch", lap="B")
        self.broken(tracker_move.FolderStateStore, "arrived", None, then=lambda: self.assertEqual(
            self.git("branch"), was))
        self.assertEqual(self.git("branch", "--show-current").strip(), "feature/x")

    def test_a_transcript_that_cannot_be_removed_keeps_the_claim(self):
        self.there()
        real, landed = os.remove, self.transcript("B")

        def remove(p, **kw):
            if str(p) == landed:
                raise PermissionError("in use")
            real(p, **kw)
        with unittest.mock.patch.object(tracker_move.FolderStateStore, "arrived", side_effect=OSError("x")), \
                unittest.mock.patch.object(os, "remove", remove), unittest.mock.patch.object(time, "sleep"):
            self.refused("session-pull --release", pack.pull)
        self.assertEqual(self.state(), ("offered", IDS["A"], IDS["B"]))
        pack.release(SID)
        self.assertEqual((self.resumable(), self.state()), ([], ("offered", IDS["A"], "")))

    def test_lost_to_another_computer_and_not_removable(self):
        self.there()
        real, landed = os.remove, self.transcript("B")

        def remove(p, **kw):
            if str(p) == landed:
                raise PermissionError("in use")
            real(p, **kw)

        def arrived(store, record, machine, label):   # C's claim, made before the folder had synced, shows up now
            store._act("claim", record, "c" * 32)
            return False
        with unittest.mock.patch.object(tracker_move.FolderStateStore, "arrived", arrived), \
                unittest.mock.patch.object(os, "remove", remove), unittest.mock.patch.object(time, "sleep"):
            self.assertIn(landed, self.refused("Delete it yourself", pack.pull))
        self.assertEqual(self.state()[2], "c" * 32, "this computer's claim is gone")

    def test_records_still_syncing_and_not_removable_keeps_the_claim(self):
        self.there()
        real, landed = os.remove, self.transcript("B")

        def remove(p, **kw):
            if str(p) == landed:
                raise PermissionError("in use")
            real(p, **kw)
        with unittest.mock.patch.object(tracker_move.FolderStateStore, "arrived", return_value=False), \
                unittest.mock.patch.object(os, "remove", remove), unittest.mock.patch.object(time, "sleep"):
            self.refused("session-pull --release", pack.pull)
        self.assertEqual(self.state()[2], IDS["B"])

    def test_a_clone_with_nothing_checked_out(self):
        self.there()
        self.git("symbolic-ref", "HEAD", "refs/heads/never-pushed")
        self.git("rm", "-r", "-q", "--cached", ".")
        for n in ("src/app.py", ".gitignore"):
            os.remove(os.path.join(self.proj("B"), *n.split("/")))
        self.git("branch", "-D", "main")
        pack.pull()
        self.assertEqual((self.resumable(), self.git("branch", "--show-current").strip()), (["B"], "main"))

    def test_arrived_is_refused(self):
        self.broken(tracker_move.FolderStateStore, "arrived", None)

    def test_release_after_a_crash(self):
        self.there()
        store = tracker_move.FolderStateStore(self.shared)
        record = store.holder([SID])["record"]
        self.assertEqual(store.claim(record, IDS["B"]), "ok")
        self.say("half")   # the crash came after the transcript landed
        said = pack.release(SID)
        kept = said[1].removeprefix("The copy that was here is in ")
        self.assertIn("half", read(os.path.join(kept, "replaced", "0.jsonl")))
        self.assertEqual((self.resumable(), self.state()), ([], ("offered", IDS["A"], "")))
        self.refused("not moving that session in", pack.release, SID)

    def test_release_keeps_a_session_you_went_on_with(self):
        self.there()
        store = tracker_move.FolderStateStore(self.shared)
        with unittest.mock.patch.object(tracker_move.FolderStateStore, "arrived", side_effect=KeyboardInterrupt), \
                unittest.mock.patch.object(pack, "_undo", return_value=["stopped"]), self.assertRaises(pack.Refused):
            pack.pull()
        self.assertEqual((self.resumable(), store.holder([SID])["claimed_by"]), (["B"], IDS["B"]))
        self.say("more")
        self.refused("you went on with this session here", pack.release, SID)
        store.unland(store.holder([SID])["record"], IDS["B"])   # cut off by a version that wrote no landed record
        with unittest.mock.patch.object(tracker_move.FolderPackStore, "fetch", side_effect=PermissionError("locked")):
            self.refused("not known whether this copy is newer", pack.release, SID)
        self.assertEqual((self.resumable(), store.holder([SID])["claimed_by"], len(self.packs())), (["B"], IDS["B"], 1))
        self.assertIn("more", read(self.transcript("B")))
        os.remove(self.transcript("B"))   # given up by hand
        self.assertIn("Released", pack.release(SID)[0])
        self.assertEqual(self.state(), ("offered", IDS["A"], ""))

    def test_killed_between_the_two_renames(self):
        self.say("one")
        agent = os.path.join(self.project_dir(), SID, "subagents", "agent-1.jsonl")
        write(agent, "{}\n")
        real, moved = pack._move, []

        def die(src, dst):
            if moved:
                raise SystemExit("killed")
            moved.append(src)
            real(src, dst)
        away = os.path.join(self.home("A"), pack.KEEP, "out-20261229-100000-" + SID[:8])
        os.makedirs(away)
        pack._note_down(away, {"id": SID, "transcript": self.transcript("A"), "pack": "x"})
        with unittest.mock.patch.object(pack, "_move", die), self.assertRaises(SystemExit):
            pack._put_away(self.transcript("A"), away)
        self.assertEqual(self.resumable(), [])
        shutil.copytree(os.path.join(self.project_dir(), SID), os.path.join(away, SID))   # or killed a little later
        pack.cancel(SID)
        self.assertEqual((self.resumable(), os.path.isfile(agent)), (["A"], True))

    def test_the_folder_cannot_be_put_away(self):
        self.say("one")
        agent = os.path.join(self.project_dir(), SID, "subagents", "agent-1.jsonl")
        write(agent, "{}\n")
        real = pack._move
        away = os.path.join(self.home("A"), pack.KEEP, "out-20261229-100000-" + SID[:8])
        os.makedirs(away)
        pack._note_down(away, {"id": SID, "transcript": self.transcript("A"), "pack": "x"})

        def then_stop(src, dst):
            real(src, dst)
            if dst == os.path.join(away, SID):
                raise KeyboardInterrupt

        def stuck(src, dst):
            if src != self.transcript("A"):
                raise PermissionError("in use")
            real(src, dst)
        with unittest.mock.patch.object(pack, "_move", then_stop), self.assertRaises(KeyboardInterrupt):
            pack._put_away(self.transcript("A"), away)
        self.assertEqual((self.resumable(), os.path.isfile(agent)), (["A"], True))
        with unittest.mock.patch.object(pack, "_move", stuck):
            self.refused("move-out --cancel " + SID, pack._put_away, self.transcript("A"), away)
        pack.cancel(SID)
        self.assertEqual((self.resumable(), os.path.isfile(agent)), (["A"], True))

    def test_a_personal_profile_that_was_renamed(self):
        self.say("one")
        bf.write_machine(self.home("A"), IDS["A"], profiles=[{"dir": self.home("A"), "label": "private"}], session_move={
            "folder": self.shared, "projects": "", "personal": ["personal"]})
        self.refused('labelled "personal" any more', pack.move_out, SID)
        self.assertEqual(self.resumable(), ["A"])
        self.assertTrue(pack.listing())   # what only lists or takes back goes on working
        pack.setup(personal=["none"])
        self.assertEqual(pack.settings(moving=True)["personal"], set())
        bf.write_machine(self.home("A"), IDS["A"], profiles=[{"dir": self.home("A"), "label": "per"}], session_move={
            "folder": self.shared, "projects": "", "personal": ["per", "side"]})
        self.refused('move-setup --personal "per" --personal <new label>', pack.move_out, SID)


class Notes(Laptops):
    def test_choice(self):
        f = write(os.path.join(self.root, "n.md"), "local")
        local = pack._sha(f)
        for bases, older, want in ((set(), False, "conflict"), ({local}, False, "replace"), ({local}, True, "conflict"),
                                   ({"in"}, False, "keep"), ({"in"}, True, "keep"), ({local, "in"}, False, "conflict"),
                                   ({local, "in"}, True, "keep"), ({"else"}, False, "conflict")):
            with self.subTest(bases=bases, older=older):
                self.assertEqual(pack._choice(f, "in", bases, older), want)
        self.assertEqual(pack._choice(f, local, set()), "same")
        self.assertEqual(pack._choice(f + "x", "in", set()), "write")

    def test_pack_times_only_rise(self):
        os.makedirs(os.path.join(self.home("A"), pack.KEEP))
        with unittest.mock.patch.object(pack, "_now", side_effect=[2000, 1000, 3000]):
            self.assertEqual([pack._pack_time() for _ in range(3)], [2000, 2001, 3000])

    def test_changed_on_both_keeps_mine_and_saves_the_other(self):
        write(self.memory("A", "MEMORY.md"), "- a\n- both\n")
        write(self.memory("A", "fact.md"), "A\n")
        write(os.path.join(self.proj("A"), "LEARN.md"), "learn A\n")
        write(self.memory("B", "MEMORY.md"), "- b\n- both\n")
        write(self.memory("B", "fact.md"), "B\n")
        write(os.path.join(self.proj("B"), "LEARN.md"), "learn B\n")
        self.there()
        out = "\n".join(pack.pull())
        self.assertIn("Changed on both", out)
        self.assertEqual(read(self.memory("B", "MEMORY.md")), "- b\n- both\n- a\n")
        self.assertEqual(read(self.memory("B", "fact.md")), "B\n")
        self.assertEqual(read(os.path.join(self.proj("B"), "LEARN.md")), "learn B\n")
        others = [read(p) for _, p in pack._files(os.path.join(self.home("B"), pack.KEEP)) if "not-applied" in p]
        self.assertEqual(sorted(others), ["A\n", "learn A\n"])

    def back_from_b(self):
        """The session went to B, where the HANDOFF changed, and is offered to A again."""
        write(os.path.join(self.proj("A"), "HANDOFF.md"), "old\n")
        self.there()
        pack.pull()
        write(os.path.join(self.proj("B"), "HANDOFF.md"), "new\n")
        self.say("two")
        pack.move_out(SID)
        self.on("A")

    def test_a_replaced_note_is_named_and_kept(self):
        self.back_from_b()
        out = "\n".join(pack.pull())
        self.assertIn("Newer from the other computer", out)
        self.assertIn(os.path.join(self.proj("A"), "HANDOFF.md"), out)
        self.assertIn("old\n", [read(p) for _, p in pack._files(os.path.join(self.home("A"), pack.KEEP))])

    def test_profile_on_another_drive(self):
        real = os.rename

        def rename(a, b):
            if (".claude" in str(a)) != (".claude" in str(b)):
                raise OSError(errno.EXDEV, "another drive")
            real(a, b)
        self.back_from_b()
        with unittest.mock.patch.object(os, "rename", rename):
            pack.pull()
        self.assertEqual(read(os.path.join(self.proj("A"), "HANDOFF.md")), "new\n")
        self.assertEqual([n for n in os.listdir(self.proj("A")) if "moving" in n], [])

    def two_sessions(self, first, second):
        """A packs S1 with fact.md v1, then S2 with v2; B, which has neither, pulls them in the given order."""
        for sid, text, clock in ((SID, "v1\n", 1000), (OTHER, "v2\n", 2000)):
            write(self.memory("A", "fact.md"), text)
            self.say("x", sid=sid)
            with unittest.mock.patch.object(pack, "_now", return_value=clock):
                pack.move_out(sid)
        self.on("B")
        pack.pull(first)
        return "\n".join(pack.pull(second))

    def test_a_second_session_brings_the_newer_note(self):
        self.assertNotIn("Changed on both", self.two_sessions(SID, OTHER))
        self.assertEqual(read(self.memory("B", "fact.md")), "v2\n")

    def test_an_older_pack_never_replaces_a_newer_note(self):
        self.two_sessions(OTHER, SID)
        self.assertEqual(read(self.memory("B", "fact.md")), "v2\n")

    def test_another_sessions_move_does_not_count_as_shared(self):
        write(self.memory("B", "fact.md"), "older\n")
        self.on("B")
        self.say("s2", sid=OTHER)
        pack.move_out(OTHER)
        self.on("A")
        write(self.memory("A", "fact.md"), "edited on A\n")
        self.say("one")
        pack.move_out(SID)
        pack.cancel(SID)
        self.assertIn("Changed on both", "\n".join(pack.pull(OTHER)))
        self.assertEqual(read(self.memory("A", "fact.md")), "edited on A\n")

    def test_tracked_notes_do_not_travel(self):
        self.commit("CLAUDE.md", "rules\n")
        self.assertEqual(pack._notes_of(self.proj(), True), [])

    def test_untracked_note_is_excluded_on_arrival(self):
        write(os.path.join(self.proj("A"), "CLAUDE.local.md"), "x\n")
        self.there()
        pack.pull()
        self.assertEqual(self.git("status", "--porcelain"), "")


class UntrustedPack(Laptops):
    """A pack that was changed by someone who could also change its record: the hash is right, the content is not."""

    def forge(self, change=None, files=None, twice=False):
        """Rewrite the waiting pack: change(manifest), files {name: bytes} added, and the record's size and hash."""
        self.there()
        path = next(os.path.join(d, n) for d, _, names in os.walk(self.shared) for n in names if n.endswith(".zip"))
        with zipfile.ZipFile(path) as z:
            data = {i.filename: z.read(i) for i in z.infolist()}
        m = json.loads(data.pop("manifest.json"))
        data.update(files or {})
        m["files"] = {n: hashlib.sha256(b).hexdigest() for n, b in data.items()}
        if change:
            change(m)
        with zipfile.ZipFile(path, "w") as z:
            for n, b in data.items():
                info = zipfile.ZipInfo("x")
                info.filename = n   # as given: ZipInfo() would tidy the name
                z.writestr(info, b)
            z.writestr("manifest.json", json.dumps(m))
        real = tracker_move.FolderStateStore.list

        def listing(store):
            found = real(store)
            for h in found:
                h["record"].update(size=os.path.getsize(path), sha256=pack._sha(path))
            return found
        p = unittest.mock.patch.object(tracker_move.FolderStateStore, "list", listing)
        p.start()
        self.addCleanup(p.stop)

    def nothing_landed(self, needle):
        before = self.everything()
        self.refused(needle, pack.pull)
        self.assertEqual((self.everything(), self.state()[2]), (before, ""))

    def test_a_forged_pack_that_is_fine_lands(self):
        self.forge()
        pack.pull()
        self.assertEqual(self.resumable(), ["B"])

    def test_names(self):
        for bad in ("../evil", "memory/../../evil", "/etc/evil", "C:/evil", "memory/C:evil", "memory\\evil",
                    "repo/.git/hooks/post-checkout", "repo/.claude/settings.json", "repo/src/app.py",
                    "repo/.claude/settings.local.json", "memory/con", "memory/a.", "memory/", "memory//a", "other/x",
                    f"session/{OTHER}.jsonl", f"session/{SID}", "repo/HANDOFF.md/x", "repo/.gsd", "memory/a:b"):
            with self.subTest(bad):
                self.assertFalse(pack._safe_name(bad, SID))
        for good in (f"session/{SID}.jsonl", f"session/{SID}/a/b.txt", "memory/MEMORY.md", "repo/HANDOFF-x.md",
                     "repo/.gsd/a.md", "repo/LEARN.md"):
            with self.subTest(good):
                self.assertTrue(pack._safe_name(good, SID))

    def test_bad_name_in_a_pack(self):
        self.forge(files={"repo/.git/hooks/post-checkout": b"x"})
        self.nothing_landed("cannot be moved")

    def test_wrong_hash(self):
        self.forge(lambda m: m["files"].update({f"session/{SID}.jsonl": "0" * 64}))
        self.nothing_landed("not what its list says")

    def test_branch_that_is_an_option(self):
        self.forge(lambda m: m["git"].update(branch="--upload-pack=x"))
        self.nothing_landed("cannot be used")

    def test_folder_that_leads_out(self):
        self.forge(lambda m: m.update(sub="../.."))
        self.nothing_landed("cannot be used")

    def test_too_large(self):
        self.forge()
        with unittest.mock.patch.object(pack, "MAX_BYTES", 10):
            self.nothing_landed("unpacks to more")

    def test_other_format(self):
        self.forge(lambda m: m.update(format=99))
        self.nothing_landed("another tracker version")


class Pieces(unittest.TestCase):
    def test_address(self):
        same = {pack.address(u) for u in ("https://github.com/o/r.git", "https://user:pw@github.com/o/r",
                                          "git@github.com:o/r.git", "ssh://git@github.com:22/o/r.git")}
        self.assertEqual(same, {"github.com/o/r"})
        self.assertNotIn("pw", pack.address("https://user:pw@github.com/o/r"))
        self.assertEqual(pack.address("C:\\a\\r.git"), "c:/a/r")
        self.assertEqual(pack.address(""), "")

    def test_folder_key(self):
        self.assertEqual(pack.folder_key("C:\\My Dir\\a_b.c"), "C--My-Dir-a-b-c")
        with self.assertRaises(pack.Refused):
            pack.folder_key("C:\\" + "x" * 200)

    def test_versions(self):
        self.assertTrue(pack._older("2.1.99", "2.1.100"))
        self.assertFalse(pack._older("2.1.100", "2.1.100"))
        self.assertFalse(pack._older("", "2.1.100"))


class Commands(Laptops):
    def run_main(self, cmd, *args, windows=True):
        out = io.StringIO()
        with unittest.mock.patch.object(pack, "WINDOWS", windows), contextlib.redirect_stdout(out):
            code = pack.main(cmd, list(args))
        return code, out.getvalue()

    def test_wrong_arguments_print_the_usage(self):
        for cmd, *args in (("move-out",), ("move-out", "--cancel"), ("move-out", SID, "--force"),
                           ("session-pull", "-x"),
                           ("session-pull", "--list", SID), ("move-setup", "x"), ("move-out", SID, SID)):
            with self.subTest(cmd=cmd, args=args):
                code, out = self.run_main(cmd, *args)
                self.assertEqual((code, out.startswith("usage: ")), (2, True))

    def test_setup_then_move(self):
        bf.write_machine(self.home("A"), IDS["A"], session_move=None)
        self.say("one")
        code, out = self.run_main("move-out", SID)
        self.assertEqual((code, "move-setup" in out), (2, True))
        code, out = self.run_main("move-setup", "--folder", self.shared, "--projects",
                                  os.path.join(self.root, "A", "work"))
        self.assertEqual((code, self.shared in out), (0, True))
        self.assertEqual(self.run_main("move-setup", "--folder", "nope")[0], 2)
        self.assertEqual(self.run_main("move-out", SID)[0], 0)
        self.assertIn("waiting, from this computer", self.run_main("session-pull", "--list")[1])
        self.on("B")
        self.assertEqual(self.run_main("session-pull")[0], 0)
        self.assertIn("on this computer", self.run_main("session-pull", "--list")[1])

    def test_failure_is_one_line_and_exit_1(self):
        self.say("one")
        with unittest.mock.patch.object(pack, "_build", side_effect=OSError("disk full")):
            code, out = self.run_main("move-out", SID)
        self.assertEqual((code, out), (1, "FAILED: OSError: disk full\n"))

    def test_windows_only(self):
        self.assertEqual(self.run_main("move-out", SID, windows=False)[0], 2)

    def test_settings_are_not_in_the_backup(self):
        info, _ = tracker.read_machine()
        self.assertIn(pack.SETTING, info)
        self.assertNotIn(pack.SETTING, json.dumps(tracker.safe_machine_settings(info)))


if __name__ == "__main__":
    unittest.main()
