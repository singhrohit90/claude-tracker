"""Tests for the docs of phase 6 (BAK-01 to BAK-03): README, CHANGELOG and docs/v2-design.md describe the
per-machine backup (one folder machines/<id>/ per machine, every configured profile, WSL, the allow-listed
machine-settings.json, the latest-only screenshot on phone-view-<id>, several machines in one repo), and every file
name, key, path and message they quote is what the code gives.

The names come from tracker.backup_sources(), tracker.safe_machine_settings(), tracker.run_backup() and the
constants of tracker.py and tracker_backup.py; the only literal phrases are the ones the phase outline fixes for the
README.

The classes that run tracker code do so in their own temp TRACKER_HOME (<root>/.claude), with HOME and USERPROFILE
set to <root>, CLAUDE_CONFIG_DIR and TRACKER_BACKUP removed; subprocess.run and subprocess.Popen fail the test, so no
process and no git runs; no port is opened and nothing is read from or written to the real ~/.claude. All names are
made up.

Run: python -m unittest discover -s tests -p "test_docs_backup.py"
"""
import fnmatch
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402
import tracker_backup  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot


# read, flat, plain, section, subsection, entry, files_row, need and paragraphs are copied from
# tests/test_docs_settings.py (the repo copies helpers between test files).
def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


def flat(s):
    return " ".join(s.split())


def plain(s):
    return flat(s).replace("`", "")


def section(text, heading):
    """From the line starting with heading to the next line starting with "## "."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith(heading)), None)
    if start is None:
        raise AssertionError(heading + " missing")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start:end])


def subsection(text, heading):
    """The lines after the exact line heading up to the next heading of the same or a higher level, or None when
    the line is missing."""
    lines = text.splitlines()
    if heading not in lines:
        return None
    level = len(heading) - len(heading.lstrip("#"))
    out = []
    for line in lines[lines.index(heading) + 1:]:
        m = re.match(r"(#+) ", line)
        if m and len(m.group(1)) <= level:
            break
        out.append(line)
    return "\n".join(out)


def entry(text, start):
    """In plain(text), the part from start to the next " - **", or None when start is missing."""
    s = plain(text)
    at = s.find(start)
    if at < 0:
        return None
    end = s.find(" - **", at)
    return s[at:] if end < 0 else s[at:end]


def files_row(readme, path):
    """The line of "## Files" starting with "| `<path>` |", or None."""
    start = "| `" + path + "` |"
    return next((line for line in section(readme, "## Files").splitlines() if line.startswith(start)), None)


def need(test, want, text, where):
    """assertIn with a short message: the README part is named, not printed."""
    test.assertTrue(want in text, "%r missing from %s" % (want, where))


def paragraphs(sec):
    return re.split(r"\n\s*\n", sec)


def no_process(*a, **k):
    raise AssertionError("no process in a doc test")


# A machine file with every key safe_machine_settings() keeps (made-up values; port 47399, never 47321).
FULL_MACHINE = {"id": "m1", "label": "office laptop", "timezone": "Asia/Singapore",
                "hubs": [{"url": "http://hub-a:47399", "label": "hub a"}],
                "profiles": [{"dir": "~/.claude-made-up", "label": "personal"}]}

BACK_UP = "## Back up (optional)"


class Home(unittest.TestCase):
    """An existing, empty TRACKER_HOME (<root>/.claude) per test, a second profile folder <root>/.claude-work, and no
    process. Copied from tests/test_docs_settings.py Home, without the host name and push-config parts."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.home = os.path.join(self.root, ".claude")
        self.work = os.path.join(self.root, ".claude-work")
        os.makedirs(self.home)
        os.makedirs(self.work)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home, "HOME": self.root,
                                                    "USERPROFILE": self.root})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)   # patch.dict puts them back
        os.environ.pop("TRACKER_BACKUP", None)
        for name in ("run", "Popen"):
            p = unittest.mock.patch.object(subprocess, name, side_effect=no_process)
            p.start()
            self.addCleanup(p.stop)
        for p in (tracker.default_home(), tracker.home(), tracker.shared_path("tracker-config.json"),
                  tracker.machine_path(), tracker.path("tracker.log"), tracker.backup_dir()):
            self.assert_inside(p)

    def assert_inside(self, p):
        root = os.path.normcase(os.path.abspath(self.root))
        p = os.path.normcase(os.path.abspath(p))
        self.assertEqual(os.path.commonpath([p, root]), root, p)

    def write_json(self, p, obj):
        self.assert_inside(p)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(obj, f)

    def config(self, obj):
        self.write_json(os.path.join(self.home, "tracker-config.json"), obj)

    def machine(self, obj):
        self.write_json(os.path.join(self.home, "tracker-machine.json"), obj)

    def two_profiles_and_wsl(self):
        """Profiles personal (the default folder) and work, WSL set up with a fake distro root; returns
        tracker.backup_sources()."""
        self.config({"profiles": [{"dir": self.home, "label": "personal"}, {"dir": self.work, "label": "work"}]})
        self.write_json(os.path.join(self.home, "tracker-wsl.json"),
                        {"distro": "D", "user": "u", "root": os.path.join(self.root, "wslroot")})
        return tracker.backup_sources()


def doc_name(rel):
    """How README names a backed-up file: a rel under profiles/ by profiles/ and its file name, one under wsl/ by
    wsl/ and its file name, any other by itself."""
    head, _, name = rel.rpartition("/")
    if rel.startswith("profiles/"):
        return ["profiles/", name]
    if rel.startswith("wsl/"):
        return ["wsl/", name]
    return [rel]


class Tracer(Home):
    def test_back_up_names_every_file_one_backup_holds(self):
        sec = section(read("README.md"), BACK_UP)
        f = flat(sec)
        need(self, "machines/<id>/", f, BACK_UP)
        need(self, tracker.MACHINE_SETTINGS, f, BACK_UP)
        files, wsl = self.two_profiles_and_wsl()
        self.assertTrue(files and wsl, "two profiles and WSL give both lists")
        rels = [rel for _, rel in files + wsl]
        self.assertTrue(any(r.startswith("profiles/") for r in rels), rels)
        self.assertTrue(any(r.startswith("wsl/") for r in rels), rels)
        for rel in rels:
            for want in doc_name(rel):
                with self.subTest(rel=rel, want=want):
                    need(self, want, f, BACK_UP)
        keys = list(tracker.safe_machine_settings(FULL_MACHINE))
        self.assertEqual(keys, ["id", "label", "timezone", "hubs", "profiles"])   # no key filtered away
        for key in keys:
            with self.subTest(key=key):
                need(self, "`" + key + "`", f, BACK_UP)
        never = ("machine-settings.json", "hub_tokens", "hub_pending", "tracker-hub.json", "join code")
        self.assertTrue(any(all(w in flat(p) for w in never) for p in paragraphs(sec)),
                        "no paragraph of %s names all of %s" % (BACK_UP, never))
        need(self, "private", f, BACK_UP)


class BackUpSection(unittest.TestCase):
    def test_image_shared_repo_refusal_old_files_and_time_limit(self):
        sec = section(read("README.md"), BACK_UP)
        f = flat(sec)
        for want in (tracker_backup.image_branch("<id>"), tracker_backup.IMAGE_FILE, "only the latest screenshot",
                     "Open the screenshot", "phone view image skipped", "README.md was not written by claude-tracker",
                     tracker.BACKUP_NO_ID.split(" (")[0], "top level", "left as they are", "10 minutes"):
            with self.subTest(want=want):
                need(self, want, f, BACK_UP)
        paras = [flat(p) for p in paragraphs(sec)]
        self.assertTrue(any("another machine" in p and re.search(r"\brebas", p) and "never forced" in p
                            for p in paras), "no paragraph names another machine, a rebase and never forced")
        self.assertTrue(any("README.md" in p and "machines/<id>/" in p and "label" in p for p in paras),
                        "no paragraph names README.md, machines/<id>/ and label (the top index)")


def restore_part(test):
    """The lines of README Back up from the first line starting **Restore to the section end."""
    lines = section(read("README.md"), BACK_UP).splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith("**Restore")), None)
    test.assertIsNotNone(start, "no line starting **Restore in " + BACK_UP)
    return lines[start:]


def copy_commands(part):
    """[(line index, sources, destination)] of every line holding Copy-Item, each "$<name> = "<value>"" assignment
    of the part (other than $env) expanded in its double-quoted strings, the way PowerShell would."""
    names = {m.group(1): m.group(2) for line in part
             for m in re.finditer(r'\$([A-Za-z_]\w*)\s*=\s*"([^"]*)"', line) if m.group(1).lower() != "env"}
    out = []
    for i, line in enumerate(part):
        if "Copy-Item" not in line:
            continue
        args = re.findall(r'"([^"]*)"', line)
        for name, value in names.items():
            args = [re.sub(r"\$" + re.escape(name) + r"\b", lambda m: value, a) for a in args]
        out.append((i, args[:-1], args[-1] if args else ""))
    return out


def reaches(source, path):
    """True when the Copy-Item source matches the backed-up path: both taken from tracker-backup\\ on, split at \\,
    the same number of segments, and each source segment (every <...> made a *) matching with fnmatchcase. A
    PowerShell wildcard never crosses a backslash."""
    key = "tracker-backup\\"
    if key not in source or key not in path:
        return False
    s = source[source.index(key):].split("\\")
    p = path[path.index(key):].split("\\")
    if len(s) != len(p):
        return False
    return all(fnmatch.fnmatchcase(b, re.sub(r"<[^>]*>", "*", a)) for a, b in zip(s, p))


class Restore(Home):
    def test_restore_copies_every_backed_up_file_and_the_settings_file_only_onto_the_same_machine(self):
        part = restore_part(self)
        cmds = copy_commands(part)
        self.assertTrue(cmds, "no Copy-Item line in the restore part")
        files, wsl = self.two_profiles_and_wsl()
        backed = ["tracker-backup\\machines\\m1\\" + rel.replace("/", "\\") for _, rel in files + wsl]
        for p in backed:   # no subTest: the first path no source reaches ends the test
            self.assertTrue(any(reaches(s, p) for _, srcs, _ in cmds for s in srcs),
                            "no Copy-Item source of the restore reaches " + p)
        settings = "tracker-backup\\machines\\m1\\" + tracker.MACHINE_SETTINGS
        hits = [(i, s, dst) for i, srcs, dst in cmds for s in srcs if reaches(s, settings)]
        self.assertEqual(len(hits), 1, "Copy-Item sources reaching %s: %r" % (settings, [s for _, s, _ in hits]))
        i, _, dst = hits[0]
        self.assertTrue(dst.endswith("\\tracker-machine.json"), dst)
        before = [j for j, _, _ in cmds if j < i]
        lines = part[before[-1] if before else 0:i + 1]
        need(self, "same machine", flat("\n".join(lines)), "the restore step that copies " + tracker.MACHINE_SETTINGS)
        text = plain("\n".join(part))
        need(self, "another laptop", text, "the restore part")
        need(self, "Remove", text, "the restore part")


# What run_backup puts after "backup failed: " (06-01 to 06-03): whole messages, and the prefixes of the messages
# that carry a path or git's own text.
def full_messages():
    return ["backup failed: " + x for x in (tracker.BACKUP_NO_ID, tracker.BACKUP_BAD_ID, tracker_backup.BUSY,
                                             tracker_backup.CONFLICT, "tracker_backup.py is missing beside tracker.py",
                                             "the backup clone is not on a branch")]


PREFIXES = ["backup failed: " + p for p in ("no clone at ", "fetch failed: ", "commit failed: ", "push failed: ",
                                            "push failed after rebase: ", "tracker-machine.json cannot be read: ",
                                            "tracker-machine.json is not a JSON object",
                                            tracker_backup.LOCK_YOUNG.split("{")[0],
                                            tracker_backup.LOCK_STUCK.split("{")[0])]


def cut(msg):
    """The text after "backup failed: " up to its first " (" or ";"."""
    s = msg[len("backup failed: "):]
    return re.split(r" \(|;", s, maxsplit=1)[0]


class Troubleshooting(Home):
    def test_every_quoted_backup_message_is_one_the_code_gives(self):
        ts = flat(section(read("README.md"), "## Troubleshooting"))
        spans = [s for s in re.findall(r"`([^`]*)`", ts) if s.startswith("backup failed: ")]
        full = full_messages()
        for span in spans:
            s = span[:-3] if span.endswith("...") else span
            s = s.rstrip()
            with self.subTest(span=span):
                ok = any(m.startswith(s) for m in full) or any(
                    s[:min(len(s), len(p))] == p[:min(len(s), len(p))] for p in PREFIXES)
                self.assertTrue(ok, "README Troubleshooting quotes a message the code never gives: " + span)
        for start in ("backup failed: this machine has no id yet", "backup failed: another machine changed the same file",
                      "backup failed: another backup is running"):
            with self.subTest(start=start):
                self.assertTrue(any(s.startswith(start) for s in spans), "no Troubleshooting entry quotes " + start)

    def test_the_refusals_run_backup_gives_are_explained(self):
        clone = os.path.join(self.root, "clone")
        os.makedirs(os.path.join(clone, ".git"))
        p = unittest.mock.patch.dict(os.environ, {"TRACKER_BACKUP": clone})
        p.start()
        self.addCleanup(p.stop)
        self.assert_inside(tracker.backup_dir())
        got = []
        self.assertEqual(tracker.run_backup(), (False, "backup failed: " + tracker.BACKUP_NO_ID))
        got.append("backup failed: " + tracker.BACKUP_NO_ID)
        self.assertFalse(os.path.exists(tracker.machine_path()), "a refused backup created the machine file")
        self.machine({"id": "../x"})
        self.assertEqual(tracker.run_backup(), (False, "backup failed: " + tracker.BACKUP_BAD_ID))
        got.append("backup failed: " + tracker.BACKUP_BAD_ID)
        self.machine({"id": "m1"})
        with tracker_backup.lock(clone):
            self.assertEqual(tracker.run_backup(), (False, "backup failed: " + tracker_backup.BUSY))
        got.append("backup failed: " + tracker_backup.BUSY)
        os.remove(tracker.machine_path())
        with unittest.mock.patch.dict(sys.modules, {"tracker_backup": None}):
            self.assertEqual(tracker.run_backup(),
                             (False, "backup failed: tracker_backup.py is missing beside tracker.py"))
        got.append("backup failed: tracker_backup.py is missing beside tracker.py")
        got += ["backup failed: " + tracker_backup.CONFLICT, "backup failed: the backup clone is not on a branch"]
        ts = plain(section(read("README.md"), "## Troubleshooting"))
        for msg in got:
            with self.subTest(msg=msg):
                need(self, cut(msg), ts, "## Troubleshooting")


class FilesAndDevelop(unittest.TestCase):
    def test_rows_and_rules_name_the_new_layout(self):
        readme = read("README.md")
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "tracker_backup.py")))
        self.assertTrue(callable(getattr(tracker_backup, "git", None)))
        row = files_row(readme, "tracker_backup.py")
        self.assertIsNotNone(row, "no Files row for tracker_backup.py")
        need(self, "phone-view-<id>", row, "the tracker_backup.py row")
        row = files_row(readme, "~/.claude/tracker-backup/")
        self.assertIsNotNone(row, "no Files row for ~/.claude/tracker-backup/")
        for want in ("machines/<id>/", "phone-view-<id>"):
            need(self, want, row, "the tracker-backup/ row")
        row = files_row(readme, "~/.claude/tracker-machine.json")
        self.assertIsNotNone(row, "no Files row for ~/.claude/tracker-machine.json")
        for want in (tracker.MACHINE_SETTINGS, "`hubs`", "`profiles`", "hub_tokens", "hub_pending", "setup_choice",
                     "new_install", "Connections (never reset)"):
            with self.subTest(want=want):
                need(self, want, row, "the tracker-machine.json row")
        row = files_row(readme, "~/.claude/tracker-hub.json")
        self.assertIsNotNone(row, "no Files row for ~/.claude/tracker-hub.json")
        need(self, "never backed up", row, "the tracker-hub.json row")
        dev = plain(section(readme, "## Develop"))
        for want in ("tracker_backup.git", "never forced", "local bare repos"):
            with self.subTest(develop=want):
                need(self, want, dev, "## Develop")


def blocks(text):
    """README split into blocks: each table row is one; other lines form blocks split at blank lines and before every
    list item (a line whose stripped text starts with "- " or with digits and ". ")."""
    out, cur = [], []
    for line in text.splitlines():
        s = line.strip()
        if line.startswith("|"):
            if cur:
                out.append(cur)
            out.append([line])
            cur = []
        elif not s:
            if cur:
                out.append(cur)
            cur = []
        elif s.startswith("- ") or re.match(r"\d+\. ", s):
            if cur:
                out.append(cur)
            cur = [line]
        else:
            cur.append(line)
    if cur:
        out.append(cur)
    return ["\n".join(b) for b in out]


class StaleClaims(unittest.TestCase):
    def test_no_readme_block_says_the_machine_file_is_never_backed_up(self):
        for b in blocks(read("README.md")):
            low = b.lower()
            if "tracker-machine.json" in b and ("never backed up" in low or "never copies" in low):
                with self.subTest(block=flat(b)[:80]):
                    self.assertIn(tracker.MACHINE_SETTINGS, b,
                                  "a README block says the machine file is never backed up: " + flat(b)[:80])


def bullets(part):
    """Each "- " line of part with its indented continuation lines, as one text."""
    out, cur = [], None
    for line in part.splitlines():
        if line.startswith("- "):
            cur = [line]
            out.append(cur)
        elif cur is not None and line.startswith(" ") and line.strip():
            cur.append(line)
        else:
            cur = None
    return ["\n".join(b) for b in out]


class Changelog(unittest.TestCase):
    def test_unreleased_describes_the_backup(self):
        text = read("CHANGELOG.md")
        lines = text.splitlines()
        self.assertEqual(next(line for line in lines if line.startswith("## ")), "## Unreleased")
        start = lines.index("## Unreleased")
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## v")), len(lines))
        part = "\n".join(lines[start:end])
        f = flat(part)
        for want in ("machines/<id>/", tracker.MACHINE_SETTINGS, tracker_backup.image_branch("<id>"),
                     "every configured profile", "never forced", "left as they are", "another laptop",
                     tracker.BACKUP_NO_ID.split(" (")[0], "10 minutes", "install-backup-task.ps1", "re-run"):
            need(self, want, f, "CHANGELOG ## Unreleased")   # no subTest: the first missing phrase ends the test
        for b in bullets(part):
            if "tracker-machine.json" in b and "never backed up" in b:
                with self.subTest(bullet=flat(b)[:80]):
                    self.assertIn(tracker.MACHINE_SETTINGS, b,
                                  "an Unreleased bullet says the machine file is never backed up: " + flat(b)[:80])


class DesignDoc(unittest.TestCase):
    def test_decision_4_says_the_id_is_in_the_backup_and_never_restored_onto_another_laptop(self):
        lines = read(os.path.join("docs", "v2-design.md")).splitlines()
        start = next((i for i, line in enumerate(lines) if line.startswith("## 3.")), None)
        self.assertIsNotNone(start, "docs/v2-design.md has no section 3")
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## 4.")), len(lines))
        sec = lines[start:end]
        a = next((i for i, line in enumerate(sec) if line.startswith("4. ")), None)
        self.assertIsNotNone(a, "section 3 has no decision 4")
        b = next((i for i in range(a + 1, len(sec)) if sec[i].startswith("5. ")), len(sec))
        d4 = flat("\n".join(sec[a:b]))
        for want in (tracker.MACHINE_SETTINGS, "BAK-02", "another laptop"):
            with self.subTest(want=want):
                need(self, want, d4, "docs/v2-design.md section 3 decision 4")


if __name__ == "__main__":
    unittest.main()
