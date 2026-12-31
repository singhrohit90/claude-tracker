"""Tests for the pure layout and settings helpers of the per-machine backup in tracker.py (phase 6, plan 06-02;
BAK-01 to BAK-03): the machine id check, the machine read for a backup, the list of files a backup copies into
machines/<id>/, the allow-listed machine-settings.json content and the top README index of the backup repo.
Run: python -m unittest discover -s tests -p "test_backup_layout.py"

Every test works in its own temp folder: TRACKER_HOME, HOME and USERPROFILE point inside it, CLAUDE_CONFIG_DIR and
TRACKER_BACKUP are removed, and the default folder is checked to be inside it. No test starts a process (both
subprocess.run and subprocess.Popen fail the test), runs git or opens a port, and nothing is read from or written to
the real ~/.claude.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

MID = "m1"
NO_ID = ("this machine has no id yet (tracker-machine.json); start the sessions page once or run: "
         "python tracker.py machine")
BAD_ID = "the machine id in tracker-machine.json cannot be a folder name"
SHARED = ("tracker-comments.json", "tracker-legacy.json", "tracker-config.json")
SESSION = ("session-events.jsonl", "session-intent.jsonl", "session-marks.jsonl")


def write_json(file, obj):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def write_text(file, text):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as f:
        f.write(text)


def tree(root):
    """The sorted relative paths (with /) of every file and folder under root."""
    out = []
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            out.append(os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/"))
    return sorted(out)


def read_bytes(file):
    """The file's bytes, or None when there is no file."""
    if not os.path.exists(file):
        return None
    with open(file, "rb") as f:
        return f.read()


def h6(label):
    """The test's own oracle for the hash part of a profile folder name."""
    return hashlib.sha256(label.casefold().encode("utf-8")).hexdigest()[:6]


def slug_of(label):
    """The slug part the tests expect, written out per label (only the plain labels the source-list tests use)."""
    return {"work": "work", "x": "x", "w2": "w2", "wsl": "wsl", "profiles": "profiles", "Work!": "work",
            "work?": "work"}[label]


def no_process(*a, **kw):
    raise AssertionError("no process in a layout test")


class Base(unittest.TestCase):
    """root = a temp folder; personal = <root>/.claude (TRACKER_HOME, the default folder), work =
    <root>/.claude-work."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.personal = os.path.join(self.root, ".claude")
        self.work = os.path.join(self.root, ".claude-work")
        os.makedirs(self.personal)
        os.makedirs(self.work)
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "TRACKER_BACKUP")}
        env["TRACKER_HOME"] = self.personal
        env["HOME"] = self.root
        env["USERPROFILE"] = self.root
        p = unittest.mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.assertTrue(tracker.default_home().startswith(self.root))
        self.assertTrue(tracker.home().startswith(self.root))
        for name in ("run", "Popen"):
            s = unittest.mock.patch.object(subprocess, name, side_effect=no_process)
            s.start()
            self.addCleanup(s.stop)

    def need(self, name):
        self.assertTrue(hasattr(tracker, name), f"tracker.{name} is missing")

    def machine(self, obj):
        write_json(os.path.join(self.personal, "tracker-machine.json"), obj)

    def machine_bytes(self, data):
        with open(os.path.join(self.personal, "tracker-machine.json"), "wb") as f:
            f.write(data)

    def config(self, **kw):
        write_json(os.path.join(self.personal, "tracker-config.json"), kw)

    def folder(self, name):
        """An absolute profile folder <root>/<name>, created."""
        d = os.path.join(self.root, name)
        os.makedirs(d, exist_ok=True)
        return d

    def wsl(self, distro="D"):
        """tracker-wsl.json in the shared folder, with a "root" member as tests/test_tracker.py Wsl.setUp writes it;
        returns the WSL user's .claude folder under that root."""
        wslroot = os.path.join(self.root, "wslroot")
        write_json(tracker.shared_path("tracker-wsl.json"), {"distro": distro, "user": "u", "root": wslroot})
        return os.path.join(wslroot, "home", "u", ".claude")

    def shared(self):
        return [(os.path.join(self.personal, n), n) for n in SHARED]

    def top(self, d):
        return [(os.path.join(d, n), n) for n in SESSION]

    def under(self, d, label):
        return [(os.path.join(d, n), f"profiles/{slug_of(label)}-{h6(label)}/{n}") for n in SESSION]


class Tracer(Base):

    def test_a_machine_with_no_profiles_lists_its_files_and_never_creates_the_machine_file(self):
        for name in ("valid_machine_id", "machine_for_backup", "backup_sources", "BACKUP_NO_ID",
                     "MACHINE_SETTINGS"):
            self.need(name)
        self.assertEqual(tracker.BACKUP_NO_ID, NO_ID)
        self.assertEqual(tracker.MACHINE_SETTINGS, "machine-settings.json")
        before = tree(self.root)
        self.assertEqual(tracker.machine_for_backup(), (None, NO_ID))
        self.assertFalse(os.path.exists(tracker.machine_path()))
        info = {"id": MID, "label": "office laptop"}
        self.machine(info)
        self.assertEqual(tracker.machine_for_backup(), (info, ""))
        h = self.personal
        files = [(os.path.join(h, n), n) for n in SESSION + SHARED]
        self.assertEqual(tracker.backup_sources(), (files, []))
        self.assertEqual(tree(self.root), sorted(before + [".claude/tracker-machine.json"]))


class MachineId(Base):

    def test_ids_that_are_safe_folder_and_ref_names(self):
        self.need("valid_machine_id")
        for s in ("m1", "0", uuid.uuid4().hex, "Laptop_2-b", "a" * 64):
            self.assertIs(tracker.valid_machine_id(s), True, s)

    def test_everything_else_is_refused(self):
        self.need("valid_machine_id")
        for s in ("", "a" * 65, "-a", "_a", ".a", "../x", "a/b", "a\\b", "a.b", "a b", "a:b", "m1\n",
                  "\u00e91", "\u0661\u0662", None, 5, b"m1", ["m1"]):
            self.assertIs(tracker.valid_machine_id(s), False, repr(s))


class MachineForBackup(Base):

    def states(self):
        """(write, expected) per machine file state; write None = no file, bytes = raw, else a dict."""
        return [
            (None, (None, NO_ID)),
            ({}, (None, NO_ID)),
            ({"id": ""}, (None, NO_ID)),
            ({"id": 5}, (None, NO_ID)),
            (b"{bad", "read"),
            (b"[1]", (None, "tracker-machine.json is not a JSON object")),
            ({"id": "../x"}, (None, BAD_ID)),
            ({"id": "a/b"}, (None, BAD_ID)),
            ({"id": "con.1"}, (None, BAD_ID)),
            ({"id": MID, "hub_tokens": {"http://hub-a:47399": "made-up"}}, "whole"),
        ]

    def put(self, write):
        p = tracker.machine_path()
        if os.path.exists(p):
            os.remove(p)
        if isinstance(write, bytes):
            self.machine_bytes(write)
        elif write is not None:
            self.machine(write)

    def test_each_machine_file_state(self):
        self.need("machine_for_backup")
        self.assertEqual(tracker.BACKUP_BAD_ID, BAD_ID)
        for write, want in self.states():
            with self.subTest(write=write):
                self.put(write)
                got = tracker.machine_for_backup()
                if want == "read":
                    self.assertIsNone(got[0])
                    self.assertTrue(got[1].startswith("tracker-machine.json cannot be read: "), got[1])
                    self.assertEqual(got[1], tracker.read_machine()[1])
                elif want == "whole":
                    self.assertEqual(got, (write, ""))
                else:
                    self.assertEqual(got, want)
                self.assertFalse(got[1].startswith("backup failed: "))

    def test_it_never_creates_changes_or_raises(self):
        self.need("machine_for_backup")
        p = tracker.machine_path()
        with unittest.mock.patch.object(tracker, "ensure_machine") as ens, \
                unittest.mock.patch.object(tracker, "_write_machine") as wr:
            for write, _ in self.states() + [(b"[" * 100000, None)]:
                with self.subTest(write=write if len(write or b"") < 100 else "deep"):
                    self.put(write)
                    old = read_bytes(p)
                    got = tracker.machine_for_backup()
                    new = read_bytes(p)
                    self.assertEqual(new, old)
                    if write == b"[" * 100000:
                        self.assertIsNone(got[0])
                        self.assertTrue(got[1].startswith("tracker-machine.json cannot be read"), got[1])
            ens.assert_not_called()
            wr.assert_not_called()


class ProfileFolder(Base):
    PATTERN = r"[a-z0-9._-]{1,24}-[0-9a-f]{6}"

    def check_shape(self, name):
        self.assertIsNotNone(re.fullmatch(self.PATTERN, name), name)
        slug = name[:-7]
        self.assertFalse(slug.startswith(("-", ".")) or slug.endswith(("-", ".")), name)

    def test_slug_and_hash_rules(self):
        self.need("profile_folder")
        letters = "abcdefghijklmnopqrstuvwx"
        self.assertEqual(len(letters), 24)
        cases = {
            "work": "work", "con": "con", "..": "profile", "work.": "work", "-x-": "x", "w\u00f6rk": "w-rk",
            "\u65e5\u672c": "profile", "": "profile", letters: letters,
        }
        for label, slug in cases.items():
            with self.subTest(label=label):
                name = tracker.profile_folder(label)
                self.assertEqual(name, f"{slug}-{h6(label)}")
                self.check_shape(name)
                self.assertEqual(tracker.profile_folder(label), name)
        dotted = "\u0130" * 24
        self.assertEqual(len(dotted.lower()), 48)
        name = tracker.profile_folder(dotted)
        self.check_shape(name)
        self.assertTrue(name.endswith("-" + h6(dotted)))
        self.assertLessEqual(len(name[:-7]), 24)
        self.assertFalse(name[:-7].endswith("-"))
        self.assertEqual(tracker.profile_folder(dotted), name)

    def test_labels_that_slug_alike_get_different_folders(self):
        self.need("profile_folder")
        a, b = tracker.profile_folder("Work!"), tracker.profile_folder("work?")
        self.assertNotEqual(a, b)
        self.assertTrue(a.startswith("work-") and b.startswith("work-"), (a, b))
        self.assertNotEqual(tracker.profile_folder("a b"), tracker.profile_folder("a-b"))
        self.assertEqual(tracker.profile_folder("Work"), tracker.profile_folder("work"))


class EveryProfile(Base):

    def test_every_profile_is_listed_and_the_default_folder_is_the_root(self):
        self.config(profiles=[{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": "work"}])
        files, wsl = tracker.backup_sources()
        self.assertEqual(files, self.top(self.personal) + self.under(self.work, "work") + self.shared())
        self.assertEqual(wsl, [])

    def test_without_the_default_folder_the_first_profile_is_the_root(self):
        x = self.folder(".claude-x")
        self.machine({"id": MID, "profiles": [{"dir": self.work, "label": "work"}, {"dir": x, "label": "x"}]})
        files, wsl = tracker.backup_sources()
        self.assertEqual(files, self.top(self.work) + self.under(x, "x") + self.shared())
        self.assertEqual([p for p, _ in self.shared()], [tracker.shared_path(n) for n in SHARED])
        self.assertEqual(wsl, [])
        self.config(profiles=[{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": "work"}])
        self.machine({"id": MID, "profiles": []})
        self.assertEqual(tracker.backup_sources(), (self.top(self.personal) + self.shared(), []))

    def test_reordering_profiles_changes_no_path(self):
        w2 = self.folder("p-w2")
        p = [{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": "work"},
             {"dir": w2, "label": "w2"}]
        self.config(profiles=p)
        first, _ = tracker.backup_sources()
        self.assertEqual(first, self.top(self.personal) + self.under(self.work, "work") + self.under(w2, "w2")
                         + self.shared())
        self.assertEqual(tracker.backup_sources(), (first, []))
        self.config(profiles=p[::-1])
        second, _ = tracker.backup_sources()
        self.assertEqual(second, self.top(self.personal) + self.under(w2, "w2") + self.under(self.work, "work")
                         + self.shared())
        self.assertEqual(dict(first), dict(second))
        self.assertEqual(tracker.backup_sources(), (second, []))

    def test_wsl_files_are_listed_only_when_wsl_is_set_up(self):
        files, wsl = tracker.backup_sources()
        self.assertEqual(wsl, [])
        wh = self.wsl()
        files2, wsl2 = tracker.backup_sources()
        self.assertEqual(wsl2, [(os.path.join(wh, n), "wsl/" + n) for n in SESSION])
        self.wsl(distro="a b")
        files3, wsl3 = tracker.backup_sources()
        self.assertEqual(wsl3, [])
        self.assertEqual(files, files2)
        self.assertEqual(files, files3)

    def test_labels_named_wsl_or_profiles_never_collide(self):
        self.wsl()
        dirs = {lab: self.folder(n) for lab, n in
                (("wsl", "p-wsl"), ("profiles", "p-profiles"), ("Work!", "p-w1"), ("work?", "p-w2b"))}
        self.config(profiles=[{"dir": self.personal, "label": "personal"}]
                    + [{"dir": d, "label": lab} for lab, d in dirs.items()])
        files, wsl = tracker.backup_sources()
        self.assertEqual(files, self.top(self.personal) + self.under(dirs["wsl"], "wsl")
                         + self.under(dirs["profiles"], "profiles") + self.under(dirs["Work!"], "Work!")
                         + self.under(dirs["work?"], "work?") + self.shared())
        self.assertEqual([r for _, r in wsl], ["wsl/session-events.jsonl", "wsl/session-intent.jsonl",
                                                  "wsl/session-marks.jsonl"])
        self.assertNotEqual(self.under(dirs["Work!"], "Work!")[0][1], self.under(dirs["work?"], "work?")[0][1])
        rels = [r for _, r in files + wsl]
        self.assertEqual(len(rels), len(set(rels)))
        self.assertFalse([r for _, r in files if r.startswith("wsl/")])

    def test_a_work_profile_shell_lists_the_same_paths(self):
        self.config(profiles=[{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": "work"}])
        default = tracker.backup_sources()
        env = {k: v for k, v in os.environ.items() if k != "TRACKER_HOME"}
        env["CLAUDE_CONFIG_DIR"] = self.work
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(tracker.default_home(), os.path.join(self.root, ".claude"))
            self.assertEqual(tracker.home(), self.work)
            self.assertEqual(tracker.backup_sources(), default)


# made-up secret markers: none may reach what safe_machine_settings returns
TOK = "tok-SECRET-A-1234567890"
NOTE = "tok-SECRET-NOTE"
PW = "pw-SECRET-LOGIN"
VIEW = "vk-SECRET-VIEW"


class SafeSettings(Base):

    def safe(self, info):
        self.need("safe_machine_settings")
        return tracker.safe_machine_settings(info)

    def test_only_the_allowed_keys_and_members(self):
        self.need("safe_machine_settings")
        info = {
            "id": MID, "label": " office laptop ", "timezone": "Asia/Singapore", "timezone_set": True,
            "new_install": True, "setup_choice": "hub",
            "hub_tokens": {"http://hub-a:47399": TOK},
            "hub_pending": {"http://hub-a:47399": {"created": 1767225600, "expired": False}},
            "unknown_key": "unknown-value",
            "hubs": [{"url": "HTTP://Hub-A:47399/", "label": "hub a", "note": NOTE},
                     {"url": "http://" + "u" + ":" + PW + "@" + "hub-c:47399"},
                     "http://hub-d:47399", {"url": "ftp://hub-e"}, {"note": "x"},
                     {"url": "http://hub-b:47399", "label": "b" * 25}],
            "profiles": [{"dir": self.personal, "label": "personal", "extra": "e"}, {"dir": 5, "label": "x"},
                         "bare", {"dir": self.work, "label": "work"}],
        }
        before = copy.deepcopy(info)
        result = tracker.safe_machine_settings(info)
        self.assertEqual(result, {
            "id": MID, "label": "office laptop", "timezone": "Asia/Singapore",
            "hubs": [{"url": "http://hub-a:47399", "label": "hub a"}, {"url": "http://hub-b:47399"}],
            "profiles": [{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": "work"}],
        })
        self.assertEqual(list(result), ["id", "label", "timezone", "hubs", "profiles"])
        text = json.dumps(result, ensure_ascii=False)
        for marker in (TOK, NOTE, PW, "1767225600", "setup_choice", "new_install", "timezone_set", "hub_tokens",
                       "hub_pending", "unknown_key", "unknown-value"):
            self.assertNotIn(marker, text)
        self.assertEqual(info, before)

    def test_an_id_alone_and_empty_or_odd_values(self):
        self.assertEqual(self.safe({"id": MID}), {"id": MID})
        for hubs, profs in (([], []), ("x", {}), ([{"note": "x"}, "http://hub-d:47399", {"url": "ftp://hub-e"}], []),
                            (None, None)):
            with self.subTest(hubs=hubs, profiles=profs):
                self.assertEqual(self.safe({"id": MID, "hubs": hubs, "profiles": profs}), {"id": MID})
        for extra in ({"label": "   "}, {"label": "a\x01b"}, {"timezone": 5}):
            with self.subTest(extra=extra):
                self.assertEqual(self.safe(dict({"id": MID}, **extra)), {"id": MID})

    def test_labels_are_counted_in_characters_and_kept_as_text(self):
        buro = "B\u00fcro"
        result = self.safe({"id": MID, "label": buro, "hubs": [{"url": "http://hub-a:47399", "label": buro}]})
        self.assertEqual(result, {"id": MID, "label": buro, "hubs": [{"url": "http://hub-a:47399", "label": buro}]})
        self.assertIn(buro, json.dumps(result, ensure_ascii=False))
        long24 = "\u00fc" * 24
        self.assertEqual(len(long24.encode("utf-8")), 48)
        self.assertEqual(self.safe({"id": MID, "label": long24}), {"id": MID, "label": long24})
        self.assertEqual(self.safe({"id": MID, "label": "\u00fc" * 25}), {"id": MID})

    def test_values_before_the_one_time_move_come_from_the_config(self):
        self.config(hubs=[{"url": "http://hub-a:47399", "note": NOTE}],
                    profiles=[{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": "work"}])
        profs = [{"dir": self.personal, "label": "personal"}, {"dir": self.work, "label": "work"}]
        result = self.safe({"id": MID})
        self.assertEqual(result, {"id": MID, "hubs": [{"url": "http://hub-a:47399"}], "profiles": profs})
        self.assertNotIn(NOTE, json.dumps(result, ensure_ascii=False))
        self.assertEqual(self.safe({"id": MID, "hubs": []}), {"id": MID, "profiles": profs})

    def test_never_reads_the_hub_file(self):
        self.need("safe_machine_settings")
        sha = hashlib.sha256(b"made-up token").hexdigest()
        ref = "0a1b2c3d"
        write_json(os.path.join(self.personal, "tracker-hub.json"), {
            "viewer_key": VIEW,
            "machines": [{"label": "laptop b", "machine_id": "m2", "token_sha256": sha},
                         {"label": "", "machine_id": None, "pending": True, "ref": ref}],
        })
        self.config(hubs=[{"url": "http://hub-a:47399"}])
        seen = []
        real_open = open

        def spy(file, *a, **kw):
            seen.append(os.path.basename(os.fspath(file)))
            return real_open(file, *a, **kw)
        with unittest.mock.patch("builtins.open", side_effect=spy):
            result = tracker.safe_machine_settings({"id": MID})
        self.assertIn("tracker-config.json", seen)
        self.assertNotIn("tracker-hub.json", seen)
        text = json.dumps(result, ensure_ascii=False)
        for marker in (VIEW, sha, ref):
            self.assertNotIn(marker, text)


class Index(Base):

    def settings(self, clone, name, obj=None, data=None):
        f = os.path.join(clone, "machines", name, "machine-settings.json")
        if data is not None:
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "wb") as fh:
                fh.write(data)
        else:
            write_json(f, obj)

    def test_entries_come_from_the_settings_files(self):
        self.need("backup_index_entries")
        clone = os.path.join(self.root, "clone")
        self.settings(clone, "m1", {"id": "m1", "label": "alpha"})
        self.settings(clone, "m9", {"id": "m9", "label": "Alpha"})
        self.settings(clone, "m2", {"id": "m2", "label": "B\u00fcro"})
        self.settings(clone, "m3", {"id": "m3"})
        self.settings(clone, "m4", {"id": "other", "label": "x"})
        self.settings(clone, "m5", data=b"{bad")
        self.settings(clone, "m6", data=b"[1]")
        self.settings(clone, "m8", data=b"[" * 100000)
        self.settings(clone, "bad.id", {"id": "bad.id", "label": "bad"})
        os.makedirs(os.path.join(clone, "machines", "m7"))
        write_text(os.path.join(clone, "machines", "notes.txt"), "not a machine")
        self.assertEqual(tracker.backup_index_entries(clone), [
            ("m3", ""), ("m4", ""), ("m5", ""), ("m6", ""), ("m8", ""), ("m1", "alpha"), ("m9", "Alpha"),
            ("m2", "B\u00fcro")])
        empty = os.path.join(self.root, "empty-clone")
        os.makedirs(empty)
        self.assertEqual(tracker.backup_index_entries(empty), [])
        self.assertEqual(tracker.backup_index_entries(os.path.join(self.root, "missing")), [])

    def head(self):
        return [tracker.PHONE_MARK, "", "# Claude sessions", "",
                "Each machine backs up into its own folder. Open one to see that machine's sessions.", ""]

    def test_markdown_text(self):
        self.need("backup_index_markdown")
        text = tracker.backup_index_markdown([("m1", "office laptop"), ("m2", "")])
        self.assertEqual(text, "\n".join(self.head() + ["- [office laptop](machines/m1/)", "- [m2](machines/m2/)"])
                         + "\n")
        self.assertEqual(len(text.splitlines()), 8)
        empty = tracker.backup_index_markdown([])
        self.assertEqual(empty, "\n".join(self.head() + ["No machine has backed up here yet."]) + "\n")
        for t in (text, empty):
            self.assertNotIn("<!-- phone-view", t)
            self.assertNotIn("![", t)
            self.assertFalse(re.search(r"\d", t.replace("m1", "").replace("m2", "")), t)
        self.assertEqual(tracker.backup_index_markdown([("m1", "office laptop"), ("m2", "")]), text)

    def test_labels_cannot_break_the_link(self):
        self.need("backup_index_markdown")
        text = tracker.backup_index_markdown([("m3", "a]b*c_d|e<f"), ("m_4", "")])
        lines = text.splitlines()
        self.assertEqual(lines[6:], [r"- [a\]b\*c\_d\|e&lt;f](machines/m3/)", r"- [m\_4](machines/m_4/)"])
        self.assertTrue(lines[6].endswith("](machines/m3/)"))

    def test_two_trees_with_the_same_files_give_the_same_bytes(self):
        self.need("backup_index_entries")
        self.need("backup_index_markdown")
        files = [("m1", {"id": "m1", "label": "office laptop"}), ("m2", {"id": "m2", "label": "B\u00fcro"}),
                 ("m3", {"id": "m3"})]
        a, b = os.path.join(self.root, "clone-a"), os.path.join(self.root, "clone-b")
        for name, obj in files:
            self.settings(a, name, obj)
        for name, obj in reversed(files):
            self.settings(b, name, obj)
        ea, eb = tracker.backup_index_entries(a), tracker.backup_index_entries(b)
        self.assertEqual(ea, eb)
        self.assertEqual(tracker.backup_index_markdown(ea).encode("utf-8"),
                         tracker.backup_index_markdown(eb).encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
