"""Tests for the docs of plan 05.1-05 (NOTE-01..03, CFG-01..03; D-29, D-30).

README and CHANGELOG describe the Settings screen, the notification switch, the kinds and the mutes (the row 🔕 and
projects, kept after /clear), Reset to last and Reset to default, `tracker-config.json.last`,
`tracker-config.default.json`, and the hub list and work profiles kept in tracker-machine.json (Connections, moved
once).

Every label README quotes is in tracker_page.html, every message README quotes is the text tracker.py gives, and every
claim about the move and the filter holds in tracker.py.

It reads README.md, CHANGELOG.md, tracker_page.html and tracker-config.default.json from the repo root, imports tracker
only, and uses nothing plans 05.1-04 and 05.1-06 add.

The two classes that run writing code do so in their own temp TRACKER_HOME, with HOME and USERPROFILE beside it,
CLAUDE_CONFIG_DIR and TRACKER_BACKUP removed and the host name patched to office-laptop. No server, no socket, no port.
All names are made up.

Run: python -m unittest discover -s tests -p "test_docs_settings.py"
"""
import glob
import json
import os
import platform
import re
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot

HOST = "office-laptop"


# read, flat, plain and section are copied from tests/test_docs_setup.py (the repo copies helpers between test files).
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


def compact(s):
    """s with all whitespace removed."""
    return "".join(s.split())


def paragraphs(sec):
    return re.split(r"\n\s*\n", sec)


def key_list(sec):
    """The names of the "- **<key>**" lines: the form every key-list entry has."""
    return re.findall(r"^- \*\*([A-Za-z_]+)\*\*", sec, re.M)


def files_row(readme, path):
    """The line of "## Files" starting with "| `<path>` |", or None."""
    start = "| `" + path + "` |"
    return next((line for line in section(readme, "## Files").splitlines() if line.startswith(start)), None)


def need(test, want, text, where):
    """assertIn with a short message: the README part is named, not printed."""
    test.assertTrue(want in text, "%r missing from %s" % (want, where))


def defaults_file():
    with open(os.path.join(ROOT, "tracker-config.default.json"), encoding="utf-8") as f:
        return json.load(f)


def page_text():
    """tracker_page.html with each JavaScript escape \\u{X..} or \\uXXXX replaced by its character."""
    s = read("tracker_page.html")
    s = re.sub(r"\\u\{([0-9A-Fa-f]+)\}", lambda m: chr(int(m.group(1), 16)), s)
    return re.sub(r"\\u([0-9A-Fa-f]{4})", lambda m: chr(int(m.group(1), 16)), s)


def subsection(text, heading):
    """The lines after the exact line heading up to the next heading of the same or a higher level (the RegionDocs
    rule of tests/test_page_tz.py), or None when the line is missing."""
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


# Labels of the Connections section, as tracker_page.html (05.1-02) writes them.
CONNECTION_LABELS = ("Connections (never reset)", "Takes effect at the next push", "Takes effect after Restart server",
                     "Removing a hub here keeps its token", "Leave hub in Hub setup removes both", "never shown here",
                     "Still read from tracker-config.json")

# Labels of the row 🔕 and the Notifications section, and of the rest of the Settings screen, as tracker_page.html
# (05.1-02) writes them. A label the page builds by joining strings holds only its fixed part ("at the next refresh").
NOTIFY_LABELS = ("Windows notifications", "Notify when", "a permission prompt", "a question", "Projects",
                 "Others (WSL)", "Muted sessions", "Unmute", "No notifications for this session",
                 "Notifications show on Windows only", "at once", "\U0001F515")
SETTINGS_LABELS = ("Nothing here is sent to a hub.", "Change Region", "at the next refresh", "Not used by the tracker",
                   "Save", "Remove", "Reset to last", "Reset to default",
                   "No last backup yet: the first change makes one.", "Replace the settings with the defaults?",
                   "The hub link and the work profiles (Connections) are kept.",
                   "The text that cannot be read becomes the last backup when you use a Reset.",
                   "Connections (never reset)")

FIRST = "11111111-1111-4111-8111-111111111111"   # made-up session ids, used in code only, never in README
AFTER = "22222222-2222-4222-8222-222222222222"
AREAS = [{"name": "work", "env": "windows", "folders": ["C:/work"]}]   # the shape the page server's areas() gives


def prompt(**kw):
    """A needs_you() entry waiting on a permission prompt."""
    e = {"pid": 4242, "host": "", "cwd": "C:/work/app", "since": 1800000000.0, "name": "app",
         "why": "waiting for you", "episode": None}
    e.update(kw)
    return e


def question(**kw):
    """A needs_you() entry asking a question."""
    e = prompt(why="asks: Ready to merge?", episode="asks: Ready to merge?")
    e.update(kw)
    return e


def anchor(heading_text):
    """The GitHub anchor of a heading: lower case, every character that is not a word character, - or a space
    removed, spaces turned into -."""
    return re.sub(r"[^\w\- ]", "", heading_text.lower()).replace(" ", "-")


H = "http://office-laptop:47399"    # made-up hub addresses: nothing connects to them
H2 = "http://office-laptop:47400"
TOKEN = "tok-Docs5Made"
AREAS_CFG = [{"name": "work", "env": "windows", "folders": ["C:/work"]}]

EXAMPLES = {"notify_kinds": {"prompt": True, "question": False},
            "notify_mute": {"areas": [{"env": "windows", "name": "work"}, {"env": "wsl", "name": ""}],
                            "sessions": ["<session id>"]}}


class Tracer(unittest.TestCase):
    def test_every_key_and_file_is_documented(self):
        readme = read("README.md")
        keys = list(tracker.CONFIG_KEYS)
        conn = list(tracker.CONNECTION_KEYS)
        self.assertTrue(keys)
        self.assertTrue(conn)
        self.assertFalse(set(keys) & set(conn))
        areas = section(readme, "## Project areas (optional)")
        listed = key_list(areas)
        for key in keys:   # (a)
            with self.subTest(key_list=key):
                self.assertIn(key, listed)
        for key in conn:   # (b)
            with self.subTest(not_in_key_list=key):
                self.assertNotIn(key, listed)
        with self.subTest(connections_paragraph=True):
            self.assertTrue(any("`hubs`" in p and "`profiles`" in p and "tracker-machine.json" in p
                                for p in paragraphs(areas)),
                            "no paragraph of ## Project areas names `hubs`, `profiles` and tracker-machine.json")
        with self.subTest(row="~/.claude/tracker-config.json"):   # (c)
            row = files_row(readme, "~/.claude/tracker-config.json")
            self.assertIsNotNone(row)
            for key in keys:
                self.assertIn("`" + key + "`", row)
            for key in conn:
                self.assertNotIn("`" + key + "`", row)
        with self.subTest(row="~/.claude/tracker-machine.json"):   # (d)
            mrow = files_row(readme, "~/.claude/tracker-machine.json")
            self.assertIsNotNone(mrow)
            for want in ("`hubs`", "`profiles`", "hub_tokens", "hub_pending", "setup_choice", "new_install"):
                self.assertIn(want, mrow)
        with self.subTest(row="~/.claude/tracker-config.json.last"):   # (e)
            last = files_row(readme, "~/.claude/tracker-config.json.last")
            self.assertIsNotNone(last)
            self.assertIn("Reset to last", plain(last))
            self.assertIn(".bak-", plain(last))
        with self.subTest(row="tracker-config.default.json"):   # (f)
            dfl = files_row(readme, "tracker-config.default.json")
            self.assertIsNotNone(dfl)
            self.assertIn("Reset to default", plain(dfl))
        with self.subTest(uninstall=True):   # (g)
            self.assertIn("tracker-config.json.last", plain(section(readme, "## Uninstall")))


class KeyDoc(unittest.TestCase):
    def test_defaults_and_examples_are_what_the_code_takes(self):
        readme = read("README.md")
        obj = defaults_file()
        sec = section(readme, "## Project areas (optional)")
        self.assertEqual(tracker.config_defaults(), (obj, ""))   # (a)
        for key in tracker.CONNECTION_KEYS:
            self.assertNotIn(key, obj)
        para = next((p for p in paragraphs(sec) if "tracker-config.default.json" in p and "Reset to default" in p),
                    None)   # (b)
        self.assertIsNotNone(para, "no paragraph of ## Project areas names tracker-config.default.json and "
                                   "Reset to default")
        for k, v in obj.items():   # (c)
            with self.subTest(default=k):
                self.assertIn(compact('"%s": %s' % (k, json.dumps(v, ensure_ascii=False))), compact(para))
        gone = [k for k in tracker.CONFIG_KEYS if k not in obj]   # (d)
        self.assertTrue(gone)
        for k in gone:
            with self.subTest(removed=k):
                self.assertIn("`" + k + "`", para)
        self.assertIn("tracker-machine.json", para)
        self.assertIn("keeps `areas`, `exclude_areas` and `ignore` unchanged while `exclude_areas` names an area or "
                      "`ignore` holds a pattern", " ".join(para.split()))   # review 1 finding 1, review 2 finding A
        self.assertEqual(tracker.RESET_KEEPS, ("areas", "exclude_areas", "ignore"))
        cfg = {"areas": [{"name": "work", "env": "windows", "folders": ["C:/work"]}]}
        for k, v in EXAMPLES.items():   # (e)
            with self.subTest(example=k):
                self.assertEqual(tracker.validate_config_key(k, v, cfg), "")
                self.assertIn(compact('"%s": %s' % (k, json.dumps(v))), compact(sec))
        self.assertIn("500", plain(sec))   # (f)
        self.assertEqual(tracker.validate_config_key("notify_mute", {"sessions": ["s%d" % n for n in range(500)]}, {}),
                         "")
        self.assertTrue(tracker.validate_config_key("notify_mute", {"sessions": ["s%d" % n for n in range(501)]}, {}))


class Home(unittest.TestCase):
    """An existing, empty TRACKER_HOME (<root>/.claude) per test and the host name patched. Copied from
    tests/test_docs_setup.py Home, without the hub paths, the port patch and the firewall helper."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.home = os.path.join(self.root, ".claude")
        os.makedirs(self.home)
        env = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home, "HOME": self.root,
                                                    "USERPROFILE": self.root})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)   # patch.dict puts them back
        os.environ.pop("TRACKER_BACKUP", None)
        for p in (tracker.default_home(), tracker.shared_path("tracker-config.json"), tracker.machine_path(),
                  tracker.path("tracker.log")):
            self.assert_inside(p)
        platform.uname()   # fill platform's cache with the real name first: tracker.default_label() reads
        # platform.node(), which caches the first answer, and a cache filled under the patch below would make
        # later test files see office-laptop as this computer's name
        host = unittest.mock.patch("socket.gethostname", return_value=HOST)
        host.start()
        self.addCleanup(host.stop)
        logged = set(tracker._push_config_logged)   # push_config's log-once memory: put back for later test files
        self.addCleanup(lambda: (tracker._push_config_logged.clear(), tracker._push_config_logged.update(logged)))

    def assert_inside(self, p):
        root = os.path.normcase(os.path.abspath(self.root))
        p = os.path.normcase(os.path.abspath(p))
        self.assertEqual(os.path.commonpath([p, root]), root, p)

    def write_json(self, path, obj):
        self.assert_inside(path)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f)

    def write_bytes(self, path, b):
        self.assert_inside(path)
        with open(path, "wb") as f:
            f.write(b)

    def read_json(self, path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)


class ConnectionsDoc(unittest.TestCase):
    def test_readme_says_where_the_connections_live(self):
        readme = read("README.md")
        hubs = plain(section(readme, "## Hubs (v2)"))
        for want in ("Connections (never reset)", "moved once", "one hub list per machine", "keeps working",
                     "does not parse", "is ignored", "keeps its token", "Neither Reset changes them",
                     "still shows Sync now"):   # (a)
            with self.subTest(hubs=want):
                need(self, want, hubs, "## Hubs (v2)")
        page = page_text()
        for label in CONNECTION_LABELS:   # (b)
            with self.subTest(label=label):
                need(self, label, hubs, "## Hubs (v2)")
                need(self, label, page, "tracker_page.html")
        with self.subTest(profiles=True):   # (c)
            prof = section(readme, "## Profiles").splitlines()
            self.assertIn("### This machine", prof)
            part = plain("\n".join(prof[:prof.index("### This machine")]))
            for want in ("tracker-machine.json", "Connections (never reset)", "before the first install"):
                need(self, want, part, "## Profiles before ### This machine")
        with self.subTest(this_machine=True):   # (d)
            mine = subsection(readme, "### This machine")
            self.assertIsNotNone(mine)
            for want in ("`hubs`", "`profiles`"):
                need(self, want, flat(mine), "### This machine")
            for want in ("Connections (never reset)", "machine-settings.json"):
                need(self, want, plain(mine), "### This machine")
            self.assertNotIn("the backup does not hold them", plain(mine),
                             "### This machine still says the backup lacks the hubs and profiles")
        with self.subTest(troubleshooting=True):   # (e)
            e = entry(section(readme, "## Troubleshooting"), "this machine has the same machine id as the hub")
            self.assertIsNotNone(e)
            for want in ("hubs", "profiles", "Connections (never reset)", "machine-settings.json"):
                need(self, want, e, "the same machine id entry")
            self.assertNotIn("the backup does not hold them", e,
                             "the same machine id entry still says the backup lacks the hubs and profiles")
        with self.subTest(files_row=True):   # (f)
            row = files_row(readme, "~/.claude/tracker-machine.json")
            self.assertIsNotNone(row)
            need(self, "Connections (never reset)", plain(row), "the tracker-machine.json row")


class ConnectionsMove(Home):
    def test_what_readme_says_the_move_does(self):
        hubs = plain(section(read("README.md"), "## Hubs (v2)"))
        cfile = tracker.shared_path("tracker-config.json")
        mfile = tracker.machine_path()
        work = os.path.join(self.root, ".claude-work")
        os.makedirs(work)
        profs = [{"dir": self.home, "label": "personal"}, {"dir": work, "label": "work"}]

        # (1) A config that does not parse is not moved and keeps its bytes.
        need(self, "does not parse", hubs, "## Hubs (v2)")
        self.assertIsNotNone(tracker.ensure_machine())
        info = self.read_json(mfile)
        info["hub_tokens"] = {H: TOKEN}
        self.write_json(mfile, info)
        self.write_bytes(cfile, b'{"hubs": [')
        moved, problem = tracker.migrate_connections()
        self.assertEqual(moved, [])
        self.assertTrue(problem)
        with open(cfile, "rb") as f:
            self.assertEqual(f.read(), b'{"hubs": [')
        self.assertNotIn("hubs", self.read_json(mfile))

        # (2) From the sender state: moved once, with the same values; the hub link keeps working.
        need(self, "keeps working", hubs, "## Hubs (v2)")
        need(self, "moved once", hubs, "## Hubs (v2)")
        self.write_json(cfile, {"hubs": [{"url": H}], "profiles": profs, "areas": AREAS_CFG})
        before = tracker.hub_list()
        self.assertEqual([(h["url"], h["token"]) for h in before], [(H, TOKEN)])
        self.assertEqual(tracker.migrate_connections(), (["hubs", "profiles"], ""))
        self.assertEqual(tracker.hub_list(), before)
        self.assertEqual(self.read_json(mfile)["hubs"], [{"url": H}])
        self.assertEqual(self.read_json(mfile)["profiles"], profs)
        self.assertEqual(self.read_json(cfile), {"areas": AREAS_CFG})
        with open(cfile, encoding="utf-8") as f:
            self.assertNotIn(TOKEN, f.read())
        self.assertTrue(os.path.isfile(cfile + ".last"))
        self.assertEqual(len(glob.glob(cfile + ".bak-*")), 1)
        self.assertEqual(tracker.migrate_connections(), ([], ""))

        # (3) A broken config afterwards: the hub is still listed, Sync now answers with the problem.
        need(self, "still shows Sync now", hubs, "## Hubs (v2)")
        self.write_bytes(cfile, b"{")
        self.assertEqual(tracker.hub_list(), before)
        self.assertEqual(tracker.push_config(), (None, None, tracker.CONFIG_UNREADABLE))

        # (4) Neither Reset changes the connections.
        need(self, "Neither Reset changes them", hubs, "## Hubs (v2)")
        self.write_json(cfile, {"notify_after": 5})
        self.assertIs(tracker.set_config_key("notify_after", 7)[0], True)
        self.assertIs(tracker.reset_config("last")[0], True)
        self.assertIs(tracker.reset_config("default")[0], True)
        self.assertEqual(tracker.connection("hubs"), ([{"url": H}], "machine"))
        self.assertEqual(tracker.connection("profiles"), (profs, "machine"))

        # (5) A hubs copy written back into the config is ignored.
        need(self, "is ignored", hubs, "## Hubs (v2)")
        self.write_json(cfile, {"hubs": [{"url": H2}]})
        self.assertEqual(tracker.connection("hubs"), ([{"url": H}], "machine"))
        self.assertEqual(tracker.hub_list(), before)

        # (6) A hub typed under Connections has no token; removing one there keeps its token.
        need(self, "no token", hubs, "## Hubs (v2)")
        need(self, "keeps its token", hubs, "## Hubs (v2)")
        self.write_json(cfile, {})
        self.assertIs(tracker.set_connection("hubs", [{"url": H}, {"url": H2}])[0], True)
        added = next((h for h in tracker.hub_list() if h["url"] == H2), None)
        self.assertIsNotNone(added)
        self.assertFalse(added["token"])
        self.assertIs(tracker.set_connection("hubs", [{"url": H2}])[0], True)
        self.assertEqual(self.read_json(mfile)["hub_tokens"][H], TOKEN)


NOTIFY = "## Notifications and the taskbar app (Windows)"


class NotifyDoc(unittest.TestCase):
    def test_switches_kinds_and_mutes_are_described(self):
        readme = read("README.md")
        raw = section(readme, NOTIFY)
        n = plain(raw)
        page = plain(section(readme, "## The page"))
        for want in ("⚙ Settings > Notifications", "notify_kinds", "notify_mute", "notify_after", "Others", "after /clear",
                     "never sent to a hub", "within a second", "not even after", "from before this version"):   # (a)
            with self.subTest(notifications=want):
                need(self, want, n, NOTIFY)
        with self.subTest(notifications="`notify`"):
            need(self, "`notify`", flat(raw), NOTIFY)
        text = page_text()
        for label in NOTIFY_LABELS:   # (b), (e)
            with self.subTest(label=label):
                need(self, label, n + " " + page, NOTIFY + " and ## The page")
                need(self, label, text, "tracker_page.html")
        for want in ("\U0001F515", "No notifications for this session"):   # (c)
            with self.subTest(the_page=want):
                need(self, want, page, "## The page")
        with self.subTest(never_sent=True):   # (d)
            never = next((s for s in plain(section(readme, "## Hubs (v2)")).split(". ") if "Never sent:" in s), None)
            self.assertIsNotNone(never)
            need(self, "tracker-config.json", never, "the Never sent: sentence")

    def test_what_readme_says_the_filter_does(self):
        n = plain(section(read("README.md"), NOTIFY))
        w = tracker.notify_wanted

        # (a) Kinds: a question is silenced, a prompt is not.
        need(self, "a question", n, NOTIFY)
        cfg = {"notify_kinds": {"prompt": True, "question": False}}
        self.assertIs(w(question(), AFTER, cfg, AREAS, {}, {}), False)
        self.assertIs(w(prompt(), AFTER, cfg, AREAS, {}, {}), True)

        # (b) A muted project silences a session that is not muted itself.
        need(self, "Projects", n, NOTIFY)
        cfg = {"notify_mute": {"areas": [{"env": "windows", "name": "work"}], "sessions": []}}
        self.assertIs(w(prompt(), AFTER, cfg, AREAS, {}, {}), False)

        # (c) Others (WSL) is a project of its own.
        need(self, "Others (WSL)", n, NOTIFY)
        cfg = {"notify_mute": {"areas": [{"env": "wsl", "name": ""}], "sessions": []}}
        self.assertIs(w(prompt(host="wsl", cwd="/srv/x"), AFTER, cfg, AREAS, {}, {}), False)
        self.assertIs(w(prompt(cwd="C:/elsewhere"), AFTER, cfg, AREAS, {}, {}), True)

        # (d) A mute stays on the row after /clear.
        need(self, "after /clear", n, NOTIFY)
        cfg = {"notify_mute": {"areas": [], "sessions": [FIRST]}}
        self.assertIs(w(prompt(), AFTER, cfg, AREAS, {}, {AFTER: [FIRST]}), False)
        self.assertIs(w(prompt(), AFTER, cfg, AREAS, {}, {}), True)

        # (e) A config from before this version notifies as before.
        need(self, "from before this version", n, NOTIFY)
        cfg = {"notify_after": 5, "areas": AREAS}
        for make in (prompt, question):
            for where in ({}, {"cwd": "C:/elsewhere"}, {"host": "wsl", "cwd": "/srv/x"}):
                with self.subTest(kind=make.__name__, where=where):
                    self.assertIs(w(make(**where), AFTER, cfg, AREAS, {}, {}), True)


class SettingsDoc(unittest.TestCase):
    def test_screen_and_resets_are_described(self):
        readme = read("README.md")
        p = plain(section(readme, "## The page"))
        for want in ("⚙ Settings > Display", "⚙ Settings > Hubs", "Hub setup", "Region", "tracker-config.json.last",
                     "tracker-config.default.json", ".bak-", "asks first", "never shown", "tracker-machine.json",
                     "Connections (never reset)"):   # (a)
            with self.subTest(the_page=want):
                need(self, want, p, "## The page")
        text = page_text()
        for label in SETTINGS_LABELS:   # (b)
            with self.subTest(label=label):
                need(self, label, p, "## The page")
                need(self, label, text, "tracker_page.html")
        heads = {anchor(m) for m in re.findall(r"^#{1,6} (.+?)\s*$", readme, re.M)}   # (c)
        for target in re.findall(r"\]\(#([^)]+)\)", readme):
            with self.subTest(link=target):
                self.assertIn(target, heads)


class SettingsMessages(Home):
    def test_quoted_messages_are_the_codes(self):
        p = plain(section(read("README.md"), "## The page"))
        cfile = tracker.shared_path("tracker-config.json")
        refused = tracker.validate_config_key("ask_paragraphs", 9, {})   # (a)
        self.assertTrue(refused)
        need(self, refused, p, "## The page")
        self.write_json(cfile, {"notify_after": 5})   # (b)
        self.assertIs(tracker.set_config_key("notify_after", 7)[0], True)
        ok, back = tracker.reset_config("last")
        self.assertIs(ok, True)
        ok, dflt = tracker.reset_config("default")
        self.assertIs(ok, True)
        for msg in (back, dflt):
            with self.subTest(message=msg):
                self.assertTrue(msg)
                need(self, msg, p, "## The page")
        self.write_bytes(cfile, b"{")   # (c)
        problem = tracker.config_state()["problem"]
        self.assertTrue(problem.startswith("tracker-config.json "), problem)
        tail = problem.rstrip().rsplit(". ", 1)[1]
        self.assertTrue(tail)
        need(self, tail, p, "## The page")
        # (d) review 1, finding 4 as narrowed: a broken text naming an unmoved key stops both Resets; one naming
        # exclude_areas stops Reset to default; the panel text says which, and README quotes each
        self.write_bytes(cfile, b'{"profiles": [')
        ok, stop = tracker.reset_config("last")
        self.assertIs(ok, False)
        self.assertTrue(stop.startswith(tracker.RESET_LAST_STOPPED), stop)
        need(self, tracker.RESET_LAST_STOPPED.rstrip(), p, "## The page")
        held = tracker.config_state()["problem"]
        self.assertEqual(held, tracker.CONFIG_PROBLEM_HELD.format("does not parse (line 1, column 15)"))
        need(self, held.split(". ", 1)[1], p, "## The page")
        self.write_bytes(cfile, b'{"exclude_areas": [')
        self.assertEqual(tracker.reset_config("default"), (False, tracker.RESET_EXCLUDE_STOPPED))
        need(self, tracker.RESET_EXCLUDE_STOPPED, p, "## The page")
        excl = tracker.config_state()["problem"]
        self.assertEqual(excl, tracker.CONFIG_PROBLEM_EXCLUDE.format("does not parse (line 1, column 20)"))
        need(self, excl.split(". ", 1)[1], p, "## The page")
        need(self, "the old file was kept as tracker-config.json.bak-<time>.", p, "## The page")
        need(self, tracker.RESET_DEFAULT_KEPT, p, "## The page")   # (e) review 1, finding 1


class ChangelogDoc(unittest.TestCase):
    def test_unreleased_bullet(self):
        text = read("CHANGELOG.md")
        self.assertEqual(next((line for line in text.splitlines() if line.startswith("## ")), None), "## Unreleased")
        part = flat(section(text, "## Unreleased").split("\n## v")[0])
        for want in ("**⚙ Settings**", "notify_kinds", "notify_mute", "\U0001F515", "/clear",
                     "never sent to a hub", "Reset to last", "Reset to default", "tracker-config.json.last",
                     "tracker-config.default.json", "Connections (never reset)", "moved once"):
            with self.subTest(want=want):
                need(self, want, part, "CHANGELOG ## Unreleased")


class NamesDoc(unittest.TestCase):
    def test_only_made_up_names_and_no_hash(self):
        readme = read("README.md")
        texts = [(h, section(readme, h)) for h in ("## The page", NOTIFY, "## Profiles (optional)",
                                                   "## Project areas (optional)", "## Hubs (v2)", "## Files",
                                                   "## Uninstall", "## Troubleshooting")]
        texts.append(("CHANGELOG ## Unreleased", section(read("CHANGELOG.md"), "## Unreleased").split("\n## v")[0]))
        for name, raw in texts:
            s = flat(raw)
            with self.subTest(text=name):
                self.assertLessEqual(set(re.findall(r"https?://([A-Za-z0-9.-]+)", s)),
                                     {"github.com", "office-laptop", "127.0.0.1"})
                for ip in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", s):
                    self.assertTrue(ip in ("127.0.0.1", "0.0.0.0") or ip.startswith("192.0.2."), ip)
                self.assertEqual(re.findall(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b", s), [])
                self.assertEqual(re.findall(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", s), [])


if __name__ == "__main__":
    unittest.main()
