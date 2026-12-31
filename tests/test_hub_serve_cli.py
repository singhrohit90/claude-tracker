"""Tests for the `hub-serve` command and the phase 3 docs (plan 03-06: HUB-01, HUB-03, HUB-09, HUB-11; plan 04-02:
HUB-14, HUB-16).
Run: python -m unittest discover -s tests -p "test_hub_serve_cli.py"

Every test that runs tracker code works in its own temp TRACKER_HOME, with HOME and USERPROFILE beside it and
CLAUDE_CONFIG_DIR and TRACKER_BACKUP removed, and asserts that the files it would touch lie in there before it acts:
nothing here reads or writes the real ~/.claude or ~/.claude-work. The host name is patched to office-laptop, no
connection is opened, and all names are made up. Tokens and keys are never put into a failure message.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import hashlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot
import tracker_hub as th  # noqa: E402
import tracker_web  # noqa: E402

PORT = 47999
HOST = "office-laptop"
USAGE = ("usage: python tracker.py hub-serve [--add-machine <label> | --remove-machine <label> | "
         "--viewer-key [--new]]")
UTC_ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
HEX64 = re.compile(r"[0-9a-f]{64}")
TOKEN_RE = re.compile(r"^(ctp1_)?[A-Za-z0-9_-]{43}$")   # ctp1_: a join token of a hub that proves itself
SENDER_LINE = re.compile(r"^python tracker\.py hub --add http://office-laptop:47999 --token (\S+)$", re.M)
# The D-12 line `hub-serve --add-machine` prints (plan 04-02): the Windows one names the script, the other one the port
FIREWALL_WINDOWS = "Firewall: run .\\install-hub.ps1 in PowerShell as administrator (once)"
FIREWALL_OTHER = "Firewall: make TCP 47999 reachable from the other machine (install-hub.ps1 is Windows only)"
FIREWALL_HINT = FIREWALL_WINDOWS if os.name == "nt" else FIREWALL_OTHER
# Windows keeps an older rule with the same name (one made without -Profile stays open on Public networks): remove first
REMOVE_FIREWALL = "Remove-NetFirewallRule -DisplayName claude-tracker-hub"
HUB_ON_LINE = "Restart the page server (Settings > Server > Restart server) to turn hub mode on."
HUB_OFF_LINE = "Restart the page server (Settings > Server > Restart server) to turn hub mode off."
HUB_OFF_LIST = ("Hub mode: off (no machine added). Add one with: python tracker.py hub-serve --add-machine <label>")
# Runs tracker.py as __main__ with the host name patched, so no output holds this machine's real name.
WRAP = """
import runpy, socket, sys
socket.gethostname = lambda: "office-laptop"
path = sys.argv[1]
sys.argv = sys.argv[1:]
runpy.run_path(path, run_name="__main__")
"""


def child_env(home, tmp, **extra):
    """os.environ for a child process: TRACKER_HOME = home, HOME = USERPROFILE = tmp, never CLAUDE_CONFIG_DIR or
    TRACKER_BACKUP."""
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "TRACKER_BACKUP")}
    env["TRACKER_HOME"] = home
    env["HOME"] = env["USERPROFILE"] = tmp
    env.update(extra)
    return env


def write_text(file, text):
    with open(file, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def read_bytes(file):
    with open(file, "rb") as f:
        return f.read()


def read_json(file):
    with open(file, encoding="utf-8") as f:
        return json.load(f)


def sha(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def flat(s):
    return " ".join(s.split())


class Home(unittest.TestCase):
    """An existing, empty TRACKER_HOME (<root>/.claude) per test, the host name and the port patched."""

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
        for p in (tracker.default_home(), th.hub_path(), th.store_path(), tracker.path("tracker.log"),
                  tracker.machine_path()):
            self.assert_inside(p)
        host = unittest.mock.patch("socket.gethostname", return_value=HOST)
        self.host = host.start()
        self.addCleanup(host.stop)
        port = unittest.mock.patch.object(tracker_web, "PORT", PORT)
        port.start()
        self.addCleanup(port.stop)
        self.env = child_env(self.home, self.root, TRACKER_PORT=str(PORT))

    def assert_inside(self, p):
        root = os.path.normcase(os.path.abspath(self.root))
        p = os.path.normcase(os.path.abspath(p))
        self.assertEqual(os.path.commonpath([p, root]), root, p)

    def call(self, *args):
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            code = tracker.main(["hub-serve", *args])
        return code, out.getvalue()

    def run_cli(self, *args, env=None):
        return subprocess.run([sys.executable, "-c", WRAP, os.path.join(ROOT, "tracker.py"), *args],
                              env=env or self.env, capture_output=True, text=True, encoding="utf-8")

    def hub(self):
        return read_json(th.hub_path())

    def hub_bytes(self):
        return read_bytes(th.hub_path())

    def labels(self):
        return [e["label"] for e in self.hub()["machines"]]

    def files(self):
        return sorted(os.listdir(self.home))

    def data_files(self):
        return [n for n in self.files() if n not in ("tracker.log", th.LOCK_FILE)]

    def token_of(self, out):
        tokens = SENDER_LINE.findall(out)
        self.assertEqual(len(tokens), 1)
        return tokens[0]


class Tracer(Home):
    def test_add_machine_then_list(self):
        r = self.run_cli("hub-serve", "--add-machine", "office laptop")
        self.assertEqual(r.returncode, 0)
        token = self.token_of(r.stdout)
        self.assertTrue(TOKEN_RE.match(token))
        self.assertEqual(r.stdout.count(token), 1)
        self.assertIn(FIREWALL_HINT, r.stdout.splitlines())
        self.assertNotIn("NetFirewallRule", r.stdout)
        self.assertNotIn("later release", r.stdout)

        entries = self.hub()["machines"]
        self.assertEqual(len(entries), 1)
        e = entries[0]
        self.assertEqual((e["label"], e["machine_id"]), ("office laptop", None))
        self.assertTrue(UTC_ISO.match(e["created"]), e["created"])
        self.assertTrue(e["sha256"] == sha(token))
        self.assertEqual(self.hub_bytes().count(token.encode()), 0)
        self.assertEqual(self.data_files(), ["tracker-hub.json"])
        log = tracker.path("tracker.log")
        self.assertEqual(read_bytes(log).count(token.encode()) if os.path.exists(log) else 0, 0)

        r2 = self.run_cli("hub-serve")
        self.assertEqual(r2.returncode, 0)
        self.assertEqual((r2.stdout.count(token), len(HEX64.findall(r2.stdout))), (0, 0))
        self.assertEqual(r2.stdout.splitlines(), [
            "Hub mode: on (1 machine)",
            "office laptop  machine not bound yet  last contact never",
            "Viewer key: none (create it with --viewer-key)"])

        # the printed command, exactly as it is, on the sending laptop
        sender = os.path.join(self.root, "sender")
        os.makedirs(sender)
        self.assert_inside(sender)
        parts = shlex.split(SENDER_LINE.search(r.stdout).group(0))
        self.assertEqual(parts[:4], ["python", "tracker.py", "hub", "--add"])
        r3 = subprocess.run([sys.executable, os.path.join(ROOT, "tracker.py"), *parts[2:]],
                            env=child_env(sender, self.root), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r3.returncode, 0)
        self.assertTrue(read_json(os.path.join(sender, "tracker-machine.json"))["hub_tokens"]
                        == {"http://office-laptop:47999": token})
        self.assertEqual(read_json(os.path.join(sender, "tracker-machine.json"))["hubs"],
                         [{"url": "http://office-laptop:47999"}])
        self.assertEqual(read_json(os.path.join(sender, "tracker-config.json")), {})
        self.assertEqual(self.data_files(), ["tracker-hub.json"])


class AddMachine(Home):
    def test_output_lines(self):
        code, out = self.call("--add-machine", "office laptop")
        self.assertEqual(code, 0)
        lines = out.replace(self.token_of(out), "<token>").splitlines()
        self.assertEqual(lines[4:], [FIREWALL_HINT, HUB_ON_LINE])
        self.assertEqual(len(lines), 6)
        self.assertEqual(lines[0], 'Added machine "office laptop".')
        self.assertTrue(lines[1].startswith("On the other laptop, run this once (the token is shown only now"), lines[1])
        self.assertEqual(lines[2], "python tracker.py hub --add http://office-laptop:47999 --token <token>")
        self.assertIn("Test-NetConnection office-laptop -Port 47999", lines[3])
        self.assertNotIn("NetFirewallRule", out)
        self.assertNotIn("later release", out)
        self.assertTrue(self.host.called)

    def test_firewall_hint_both_platforms(self):
        self.assertEqual(tracker._hub_firewall_hint(47999, True), FIREWALL_WINDOWS)
        self.assertEqual(FIREWALL_WINDOWS.count("\\"), 1)
        self.assertEqual(tracker._hub_firewall_hint(47999, False), FIREWALL_OTHER)
        self.assertIn("TCP 47321", tracker._hub_firewall_hint(47321, False))
        for windows in (True, False):
            self.assertNotIn("NetFirewallRule", tracker._hub_firewall_hint(47999, windows))

    def test_second_machine(self):
        code, out = self.call("--add-machine", "office laptop")
        self.assertEqual(code, 0)
        code, out2 = self.call("--add-machine", "home desktop")
        self.assertEqual(code, 0)
        self.assertEqual(out2.count("turn hub mode on"), 0)
        self.assertIn(FIREWALL_HINT, out2.splitlines())
        self.assertEqual(self.labels(), ["office laptop", "home desktop"])
        hashes = [e["sha256"] for e in self.hub()["machines"]]
        self.assertEqual(len(set(hashes)), 2)
        self.assertTrue(hashes == [sha(self.token_of(out)), sha(self.token_of(out2))])

    def test_invalid_labels(self):
        for label in ("", "   ", "x" * 25, "a\tb"):
            with self.subTest(label=label):
                code, out = self.call("--add-machine", label)
                self.assertEqual(code, 2)
                self.assertEqual(out, "A label is 1 to 24 characters, no control characters.\n")
                self.assertEqual(self.files(), [])
        self.assertEqual(self.call("--add-machine", "é" * 24)[0], 0)

    def test_non_ascii_label_real_process(self):
        self.assertEqual(self.run_cli("hub-serve", "--add-machine", "Büro 試験").returncode, 0)
        r = self.run_cli("hub-serve")
        self.assertEqual(r.returncode, 0)
        self.assertIn("Büro 試験  machine not bound yet  last contact never", r.stdout.splitlines())
        self.assertEqual(self.labels(), ["Büro 試験"])

    def test_existing_label(self):
        self.assertEqual(self.call("--add-machine", "Office")[0], 0)
        before = self.hub_bytes()
        code, out = self.call("--add-machine", " office ")
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), [
            'A machine labelled "office" already exists.',
            'Remove it first: python tracker.py hub-serve --remove-machine "office"'])
        self.assertTrue(self.hub_bytes() == before)
        self.assertEqual(self.call("--add-machine", "Office")[0], 1)
        self.assertTrue(self.hub_bytes() == before)

    def test_broken_hub_file(self):
        write_text(th.hub_path(), "{")
        code, out = self.call("--add-machine", "office laptop")
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("tracker-hub.json cannot be read"))
        self.assertEqual(self.hub_bytes(), b"{")
        self.assertEqual(self.data_files(), ["tracker-hub.json"])

    def test_write_error(self):
        def failing():
            return unittest.mock.patch("os.replace", side_effect=OSError(28, "No space left on device"))

        with failing():
            code, out = self.call("--add-machine", "office laptop")
        self.assertEqual(code, 1)
        self.assertTrue(any(x.startswith("tracker-hub.json cannot be written") for x in out.splitlines()))
        self.assertEqual(self.data_files(), [])
        self.assertEqual(self.call("--add-machine", "office laptop")[0], 0)
        before = self.hub_bytes()
        with failing():
            self.assertEqual(self.call("--add-machine", "home desktop")[0], 1)
        self.assertTrue(self.hub_bytes() == before)
        self.assertEqual(self.data_files(), ["tracker-hub.json"])


class RemoveMachine(Home):
    def test_remove(self):
        self.call("--add-machine", "office laptop")
        self.call("--add-machine", "home desktop")
        code, out = self.call("--remove-machine", " OFFICE LAPTOP ")
        self.assertEqual(code, 0)
        self.assertEqual(out, "Removed office laptop.\n")
        self.assertEqual(self.labels(), ["home desktop"])
        code, out = self.call("--remove-machine", "home desktop")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), ["Removed home desktop.", HUB_OFF_LINE])
        self.assertEqual(self.hub()["machines"], [])
        self.call("--add-machine", "Office")
        self.assertEqual(self.call("--remove-machine", " OFFICE ")[0], 0)
        self.assertEqual(self.hub()["machines"], [])

    def test_no_such_label(self):
        self.assertEqual(self.call("--remove-machine", "x"), (0, 'No machine labelled "x".\n'))
        self.assertEqual(self.files(), [])
        self.call("--add-machine", "office laptop")
        self.assertEqual(self.call("--remove-machine", "office laptop")[0], 0)
        before = self.hub_bytes()
        self.assertEqual(self.call("--remove-machine", "office laptop"), (0, 'No machine labelled "office laptop".\n'))
        self.assertEqual(self.hub_bytes(), before)


class ViewerKey(Home):
    def key_of(self, out):
        line = out.splitlines()[0]
        self.assertTrue(line.startswith("Viewer key: "))
        key = line[len("Viewer key: "):]
        self.assertTrue(TOKEN_RE.match(key))
        return key

    def test_create_and_reuse(self):
        code, out = self.call("--viewer-key")
        self.assertEqual(code, 0)
        key = self.key_of(out)
        lines = out.replace(key, "<key>").splitlines()
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[1].endswith(" http://office-laptop:47999/all?key=<key>"), lines[1])
        self.assertIn("http://127.0.0.1:47999/all", lines[2])
        self.assertIn("needs no key", lines[2])
        self.assertTrue(lines[3].startswith("Hub mode is off"), lines[3])
        self.assertTrue(self.hub() == {"machines": [], "viewer_key": key})
        self.assertEqual(self.data_files(), ["tracker-hub.json"])
        self.assertTrue(self.key_of(self.call("--viewer-key")[1]) == key)
        code, out = self.call()
        self.assertEqual((code, out.count(key)), (0, 0))
        self.assertEqual(out.splitlines(), [HUB_OFF_LIST, "Viewer key: set (print it with --viewer-key)"])

    def test_new_replaces(self):
        self.call("--add-machine", "office laptop")
        old = self.key_of(self.call("--viewer-key")[1])
        entries = self.hub()["machines"]
        code, out = self.call("--viewer-key", "--new")
        self.assertEqual(code, 0)
        new = self.key_of(out)
        self.assertTrue(new != old)
        self.assertEqual(out.count("The old key and every browser that used it are refused from now on.\n"), 1)
        self.assertEqual(out.count("Hub mode is off"), 0)
        self.assertTrue(self.hub()["viewer_key"] == new)
        self.assertEqual(self.hub_bytes().count(old.encode()), 0)
        self.assertTrue(self.hub()["machines"] == entries)


class ListMachines(Home):
    def test_empty(self):
        self.assertEqual(self.call(), (0, HUB_OFF_LIST + "\nViewer key: none (create it with --viewer-key)\n"))
        self.assertEqual(self.files(), [])
        write_text(th.hub_path(), '{"machines": []}')
        code, out = self.call()
        self.assertEqual((code, out.splitlines()[0]), (0, HUB_OFF_LIST))

    def test_order(self):
        labels = ["office laptop", "home desktop", "Büro 試験"]
        for label in labels:
            self.call("--add-machine", label)
        code, out = self.call()
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[:4], ["Hub mode: on (3 machines)"] + [
            label + "  machine not bound yet  last contact never" for label in labels])

    def test_bound_with_store(self):
        self.call("--add-machine", "office laptop")
        self.call("--add-machine", "home desktop")
        hub = self.hub()
        hub["machines"][0]["machine_id"] = "m-1"   # as the page server's first full push would
        write_text(th.hub_path(), json.dumps(hub, ensure_ascii=False, indent=1) + "\n")
        doc = {"format": 1, "machine": {"id": "m-1", "label": "office", "timezone": "UTC"}, "version": "v2",
               "sent": "2026-12-14T08:00:00+00:00", "rows": []}
        write_text(th.store_path(), json.dumps({"format": 1, "machines": {"m-1": {
            "doc": doc, "hash": hashlib.sha256(b"fixture").hexdigest(), "received": "2026-12-14T08:00:00+00:00",
            "contact": "2026-12-14T08:05:00+00:00"}}}))
        before = self.hub_bytes(), read_bytes(th.store_path())
        code, out = self.call()
        self.assertEqual(code, 0)
        self.assertEqual(len(HEX64.findall(out)), 0)
        self.assertEqual(out.splitlines()[1:3], [
            "office laptop  machine m-1  last contact 2026-12-14T08:05:00+00:00",
            "home desktop  machine not bound yet  last contact never"])
        self.assertTrue((self.hub_bytes(), read_bytes(th.store_path())) == before)


class BrokenHubFile(Home):
    def test_every_action(self):
        write_text(th.hub_path(), "{")
        for args in ((), ("--add-machine", "office laptop"), ("--remove-machine", "office laptop"), ("--viewer-key",),
                     ("--viewer-key", "--new")):
            with self.subTest(args=args):
                code, out = self.call(*args)
                self.assertEqual(code, 1)
                self.assertTrue(out.startswith("tracker-hub.json cannot be read"))
                self.assertEqual(self.hub_bytes(), b"{")
                self.assertEqual(self.data_files(), ["tracker-hub.json"])


class Usage(Home):
    def test_table(self):
        self.assertEqual(tracker.HUB_SERVE_USAGE, USAGE)
        for args in (["--bogus"], ["list"], ["--add-machine"], ["--remove-machine"], ["--new"],
                     ["--viewer-key", "--viewer-key"], ["--viewer-key", "x"],
                     ["--add-machine", "a", "--remove-machine", "b"], ["--add-machine", "a", "--viewer-key"],
                     ["--add-machine", "a", "--new"], ["--remove-machine", "a", "--new"],
                     ["--add-machine", "a", "--add-machine", "b"], ["--add-machine", "--viewer-key"]):
            with self.subTest(args=args):
                code, out = self.call(*args)
                self.assertEqual(code, 2)
                self.assertEqual(out.strip(), USAGE)
                self.assertEqual(self.files(), [])


IMPORT_CODE = """
import json, sys
sys.path.insert(0, sys.argv[1])
import tracker
print(json.dumps(sorted(set(sys.modules) & {"tracker_hub", "tracker_web", "tracker_push", "tracker_snapshot"})))
"""


class ImportRules(Home):
    def test_no_module_level_import(self):
        r = subprocess.run([sys.executable, "-c", IMPORT_CODE, ROOT], env=self.env, capture_output=True, text=True,
                           encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [])

    def test_opens_no_socket(self):
        patched = []
        for target in ("socket.socket.connect", "socket.socket.bind", "socket.socket.listen",
                       "socket.create_connection"):
            p = unittest.mock.patch(target, side_effect=AssertionError)
            patched.append(p.start())
            self.addCleanup(p.stop)
        for args in ((), ("--add-machine", "office laptop"), ("--viewer-key",), ("--remove-machine", "office laptop")):
            self.assertEqual(self.call(*args)[0], 0)
        for p in patched:
            p.assert_not_called()


class DocString(Home):
    def test_usage_text(self):
        r = self.run_cli("nosuch")
        self.assertEqual(r.returncode, 2)
        text = flat(r.stdout)
        for want in (USAGE[len("usage: "):], "tracker-hub.json", "tracker-hub-snapshots.json",
                     "python tracker.py hub ["):
            self.assertIn(want, text)
        for want in ("listens on the network only in hub mode", "no network unless you configure a hub"):
            self.assertIn(want, text.lower())


# ---------------------------------------------------------------- README and CHANGELOG

def plain(s):
    return flat(s).replace("`", "")


class DocsHubMode(unittest.TestCase):
    """README "Hub mode", the promises phase 3 changes, and CHANGELOG's Unreleased bullets. Reads only repo files."""

    def read(self, name):
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            return f.read()

    def section(self, text, heading):
        lines = text.splitlines()
        self.assertTrue(any(line.startswith(heading) for line in lines), heading + " missing")
        start = next(i for i, line in enumerate(lines) if line.startswith(heading))
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
        return "\n".join(lines[start:end])

    def test_readme_hub_mode_section(self):
        readme = self.read("README.md")
        s = plain(self.section(readme, "## Hub mode"))
        for want in (
                "python tracker.py hub-serve --add-machine",
                "python tracker.py hub --add http://office-laptop:47321 --token <token>",
                "python tracker.py hub-serve --remove-machine", "python tracker.py hub-serve --viewer-key",
                "--viewer-key --new", "/all?key=", "Hub mode: on (1 machine)", "machine not bound yet",
                "POST /api/push", "GET /all", "GET /api/all", "only http://127.0.0.1:47321/all needs no key",
                "opened on the hub itself is a network request and needs the viewer key",
                "403", "401", "409", "413", "2 MB", "503", "exclude_areas",
                "hub: push refused from <address>: unknown token", "token bound to another machine",
                "Restart server", "Hub mode changes after Settings > Server > Restart server", "All machines",
                "Test-NetConnection", "New-NetFirewallRule -DisplayName claude-tracker-hub",
                "-Action Allow -Profile Domain,Private",
                "Remove-NetFirewallRule -DisplayName claude-tracker-hub", "firewall prompt",
                "tracker-hub.json", "tracker-hub-snapshots.json",
                "own rows", "last contact", "10 minutes", "Copy resume", "30 s", "Machines", "asks you",
                "HttpOnly", "SameSite=Strict", "30 days", "Viewer key needed", "address bar",
                "unencrypted", "Turn hub mode off",
                # plan 04-02 (HUB-16, D-14): the script, in README's own form
                'install-hub.ps1 -AddMachine "home desktop"',
                "adds each machine through python tracker.py hub-serve --add-machine",
                "Without -AddMachine it sets up only the rule", "label that already exists is reported",
                "Firewall rule claude-tracker-hub: TCP 47321, Domain+Private, enabled",
                "Running it again is safe: it leaves one rule",
                "-Port when the page server runs on another TRACKER_PORT", "install-hub.ps1 -Port 47400",
                ".\\install-hub.ps1 -Remove", "Network profile type", "never changes it itself",
                "only if you trust it", "an older clone, or a policy that blocks scripts",
                "another process is changing it"):
            with self.subTest(want=want):
                self.assertTrue(want in s, want + " missing")
        self.assertIn("[Hub mode](#hub-mode)", readme)
        # the firewall step removes an older rule with the same name before it adds the new one (review 2 item 4)
        step = s[s.index("Firewall."):]
        self.assertIn("install-hub.ps1", step)
        self.assertLess(step.index("install-hub.ps1"), step.index(REMOVE_FIREWALL))   # the script, then the fallback
        self.assertLess(step.index(REMOVE_FIREWALL), step.index("New-NetFirewallRule -DisplayName claude-tracker-hub"))

    def test_readme_firewall_commands_only_in_the_fallback(self):
        """D-19, D-14: README carries firewall cmdlet lines only in the Firewall paragraph's by-hand fallback."""
        readme = self.read("README.md")
        start = readme.index("**Firewall.**")
        end = readme.index("**Machines.**", start)
        self.assertNotIn("NetFirewallRule", readme[:start] + readme[end:])
        self.assertEqual(readme.count("New-NetFirewallRule"), 1)
        self.assertNotIn("later release", flat(readme).lower())

    def test_readme_same_machine_id_repair_drops_the_copied_hub_files(self):
        """Review 2 item 5: a ~/.claude copied from the hub also holds its hub files, so the copy would be a second hub
        that accepts the real hub's tokens and viewer key."""
        s = plain(self.section(self.read("README.md"), "## Troubleshooting"))
        entry = s[s.index("this machine has the same machine id as the hub"):]
        entry = entry[:entry.index(" - **")]
        for want in ("tracker-machine.json", "tracker-hub.json", "tracker-hub-snapshots.json", "tracker-hub.lock",
                     "tracker-hub-exclude.txt", "Restart server"):
            with self.subTest(want=want):
                self.assertIn(want, entry)

    def test_design_doc_t3_matches_the_readme(self):
        t3 = self.read(os.path.join("docs", "v2-design.md"))
        t3 = t3[t3.index("**T3."):t3.index("After build step 3")]
        self.assertLess(t3.index(REMOVE_FIREWALL), t3.index("New-NetFirewallRule"))
        self.assertIn("-Action Allow -Profile Domain,Private", t3)

    def test_readme_develop_rule(self):
        s = plain(self.section(self.read("README.md"), "## Develop"))
        for want in ("binds 127.0.0.1 unless hub mode is on; then only /api/push, /api/moves and the read-only /all are reachable "
                     "from the network", "tracker_push.post", "tracker_hub.py", "tracker_all.html",
                     "uninstall starts one Windows PowerShell for a read-only lookup of the hub's firewall rule"):
            self.assertIn(want, s)

    def test_readme_promise(self):
        readme = self.read("README.md")
        for want in ("no network unless you configure a hub", "listens on the network only in hub mode"):
            self.assertIn(want, flat(readme).lower())
        for paragraph in re.split(r"\n\s*\n", readme):
            if "127.0.0.1` only" in flat(paragraph):
                self.assertIn("hub mode", flat(paragraph).lower())

    def test_readme_sender_side(self):
        readme = self.read("README.md")
        h = plain(self.section(readme, "## Hubs (v2)"))
        for want in ("Check connection", "reachable, token ok", "token refused (HTTP 401)", "not reachable", "409",
                     "(#hub-mode)", "hub-serve --add-machine", "asks you"):
            self.assertIn(want, h)
        for stale in ("comes in a later v2 step", "status line shows an error"):
            self.assertNotIn(stale, h)
        files = plain(self.section(readme, "## Files"))
        for want in ("tracker-hub.json", "tracker-hub-snapshots.json", "tracker_hub.py", "tracker_all.html",
                     "install-hub.ps1"):
            self.assertIn(want, files)
        uninstall = plain(self.section(readme, "## Uninstall"))
        for want in ("tracker-hub.json", "tracker-hub-snapshots.json", ".\\install-hub.ps1 -Remove",
                     "Firewall rule: run .\\install-hub.ps1 -Remove in PowerShell as administrator"):
            self.assertIn(want, uninstall)

    def test_changelog(self):
        text = self.read("CHANGELOG.md")
        s = flat(self.section(text, "## v2.0.0 (2026-12-24)"))
        for want in ("hub-serve --add-machine", "--remove-machine", "--viewer-key", "--new", "/api/push", "/all",
                     "/api/all", "Check connection", "409", "asks", "tracker-hub.json", "tracker-hub-snapshots.json",
                     "Restart server", "install-hub.ps1", "claude-tracker-hub", "-AddMachine", "-Remove"):
            self.assertIn(want, s)
        self.assertIn("listens on the network only in hub mode", s.lower())


class HandTypedKey(Home):
    """A viewer key typed into the hub file: the CLI prints one only when the server takes it."""
    BAD = ("abc\r\nX-Injected: 1", "clé-試験", "a;b", "a,b", 'a"b', "a\\b", "a b", "a\x7fb", "\ud800x")

    def put(self, key):
        with open(th.hub_path(), "w", encoding="utf-8") as f:
            json.dump({"machines": [], "viewer_key": key}, f)

    def server_takes(self, key, query):
        """tracker_web's own decision for a network request with this query."""
        handler = object.__new__(tracker_web.Handler)
        handler.headers = {}
        with unittest.mock.patch.dict(tracker_web._all_seen):
            return handler._viewer(query)[0]

    def test_a_key_the_server_refuses_is_never_printed(self):
        for key in self.BAD:
            with self.subTest(key=ascii(key)):
                self.put(key)
                before = self.hub_bytes()
                self.assertIs(self.server_takes(key, "key=" + urllib.parse.quote(key, errors="surrogatepass")), False)
                code, out = self.call("--viewer-key")
                self.assertEqual(code, 1)
                self.assertNotIn(key, out)
                self.assertNotIn("/all?key=", out)
                self.assertIn("python tracker.py hub-serve --viewer-key --new", out)
                self.assertEqual(self.hub_bytes(), before)
                code, out = self.call()
                self.assertEqual(code, 0)
                self.assertIn("Viewer key: not usable (make a new one with --viewer-key --new)", out)
                self.assertNotIn("Viewer key: set", out)
        code, out = self.call("--viewer-key", "--new")
        self.assertEqual(code, 0)
        key = self.hub()["viewer_key"]
        self.assertIn("/all?key=" + key, out)
        self.assertIs(self.server_takes(key, "key=" + key), True)

    def test_the_printed_link_opens_with_every_key_the_server_takes(self):
        for key in ("typed-by_hand.1~", "a&b=c", "a+b", "50%25", "a#b"):
            with self.subTest(key=key):
                self.put(key)
                code, out = self.call("--viewer-key")
                self.assertEqual(code, 0)
                self.assertIn("Viewer key: " + key + "\n", out)
                link = re.search(r"http://office-laptop:47999/all\S*", out).group()
                self.assertIs(self.server_takes(key, urllib.parse.urlsplit(link).query), True, link)


if __name__ == "__main__":
    unittest.main()
