"""Tests for the docs of plan 04.1-08 (SETUP-08, D-17): README's hub sections lead with the page flow (Hub setup:
Create hub, Join hub, the pairing code, Add a machine, the firewall line), the command line stays documented as the
alternative, and every message README quotes is the text the code gives.
Run: python -m unittest discover -s tests -p "test_docs_setup.py"

README.md and CHANGELOG.md are read from the repo root. The classes that run tracker code do it in their own temp
TRACKER_HOME with HOME and USERPROFILE beside it, CLAUDE_CONFIG_DIR and TRACKER_BACKUP removed, the host name patched to
office-laptop, and the firewall product query and tracker_push.post patched: no PowerShell, no socket, no server.
This file never reads tracker_page.html (plan 04.1-07 writes it in the same wave). All names are made up.
"""
import safe_home  # noqa: F401  first: no test reaches the real ~/.claude
import io
import os
import re
import secrets
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402

tracker.PHONE_IMAGE = False  # backups in tests make no screenshot
import tracker_hub as th  # noqa: E402
import tracker_push as tp  # noqa: E402
import tracker_web  # noqa: E402

HOST = "office-laptop"
PORT = 47999
MID = "0123456789abcdef0123456789abcdef"
NOW = 1796000000
PRODUCT = "Acme Guard"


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


def subsections(sec):
    """[(heading line, raw text)] for each line starting with "### " up to the next such line."""
    lines = sec.splitlines()
    marks = [i for i, line in enumerate(lines) if line.startswith("### ")]
    out = []
    for n, i in enumerate(marks):
        end = marks[n + 1] if n + 1 < len(marks) else len(lines)
        out.append((lines[i], "\n".join(lines[i:end])))
    return out


def intro(sec):
    """The raw text before the first "### " line."""
    lines = sec.splitlines()
    end = next((i for i, line in enumerate(lines) if line.startswith("### ")), len(lines))
    return "\n".join(lines[:end])


def cli(sec):
    """The raw text of the "### From the command line" subsection, or None."""
    for heading, text in subsections(sec):
        if heading == "### From the command line":
            return text
    return None


def in_order(test, text, items):
    pos = 0
    for item in items:
        at = text.find(item, pos)
        if at < 0:
            test.fail(item + " missing or out of order")
        pos = at + len(item)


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
        host.start()
        self.addCleanup(host.stop)
        port = unittest.mock.patch.object(tracker_web, "PORT", PORT)
        port.start()
        self.addCleanup(port.stop)

    def assert_inside(self, p):
        root = os.path.normcase(os.path.abspath(self.root))
        p = os.path.normcase(os.path.abspath(p))
        self.assertEqual(os.path.commonpath([p, root]), root, p)

    def firewall_lines(self):
        """(product line, fallback line) as tracker.firewall_line gives them for Windows, product name -> <product>."""
        with unittest.mock.patch.object(tracker, "firewall_products", return_value=[PRODUCT]):
            product = tracker.firewall_line(PORT, windows=True)
        with unittest.mock.patch.object(tracker, "firewall_products", return_value=[]):
            fallback = tracker.firewall_line(PORT, windows=True)
        self.assertTrue(product and product.startswith(PRODUCT), product)
        self.assertTrue(fallback)
        return product.replace(PRODUCT, "<product>", 1), fallback


class Tracer(Home):
    def test_hub_mode_leads_with_create_hub(self):
        sec = section(read("README.md"), "## Hub mode")
        subs = subsections(sec)
        self.assertTrue(subs, "## Hub mode has no ### subsection")
        self.assertNotIn("python tracker.py", plain(intro(sec)))
        product_line, fallback_line = self.firewall_lines()
        page = plain(subs[0][1])
        in_order(self, page, ["Hub setup", "Create hub", "Test-NetConnection office-laptop -Port 47321",
                              product_line, fallback_line, "Add a machine",
                              f'Added "home desktop": its sessions show on /all within {tp.PUSH_EVERY} seconds.'])
        text = cli(sec)
        self.assertIsNotNone(text, "## Hub mode has no ### From the command line")
        self.assertNotEqual(subs[0][0], "### From the command line")
        flat_sec = plain(sec)
        self.assertGreater(flat_sec.index("python tracker.py hub-serve --add-machine"),
                           flat_sec.index("### From the command line"))

    def test_hubs_leads_with_join_hub(self):
        sec = section(read("README.md"), "## Hubs (v2)")
        subs = subsections(sec)
        self.assertTrue(subs, "## Hubs (v2) has no ### subsection")
        self.assertNotIn("python tracker.py", plain(intro(sec)))
        page = plain(subs[0][1])
        in_order(self, page, ["Create hub", "Hub setup", "Join hub", "Copy", "Add a machine",
                              f"within {th.PAIR_CODE_TTL // 60} minutes",
                              "Waiting for office-laptop to accept this machine (code valid until hh:mm)",
                              "Sending to office-laptop"])
        self.assertIsNotNone(cli(sec), "## Hubs (v2) has no ### From the command line")
        self.assertNotEqual(subs[0][0], "### From the command line")
        flat_sec = plain(sec)
        self.assertGreater(flat_sec.index("python tracker.py hub --add"),
                           flat_sec.index("### From the command line"))

    def test_changelog_names_the_page_flow(self):
        text = read("CHANGELOG.md")
        first = next(line for line in text.splitlines() if line.startswith("## "))
        part = flat(section(text, "## v2.0.0 (2026-12-24)").split("\n## v")[0])
        for want in ("Hub setup", "Create hub", "Join hub", "pairing code", "Add a machine"):
            with self.subTest(want=want):
                self.assertIn(want, part)


class CodeTexts(Home):
    """Every message README quotes is the text the code gives (or the fixed parts of a template the code fills in)."""

    def test_refusal_texts_are_the_codes(self):
        code = th.make_pair_code(MID, "home desktop", secrets.token_urlsafe(32), NOW)
        malformed = th.read_pair_code("hello")[1]
        expired = th.read_pair_code(code, now=NOW + th.PAIR_CODE_TTL + 1)[1]
        future = th.read_pair_code(code, now=NOW - th.PAIR_CODE_FUTURE - 1)[1]
        self.assertEqual(malformed, th.PAIR_MALFORMED)
        hub = plain(section(read("README.md"), "## Hub mode"))
        for name, text in (("malformed", malformed), ("expired", expired), ("future", future),
                           ("reused", th.PAIR_REUSED), ("not a hub", tracker_web.SETUP_ACCEPT_NOT_HUB),
                           ("stays on", tracker_web.SETUP_STAYS_ON)):
            with self.subTest(name=name):
                self.assertTrue(text)
                self.assertIn(text, hub)

    def test_join_texts_are_the_codes(self):
        refused = urllib.error.URLError(ConnectionRefusedError(10061, "refused"))
        with unittest.mock.patch.object(tp, "post", side_effect=refused) as post:
            ok, line = tp.probe_hub("http://office-laptop:47999")
        self.assertIs(ok, False)
        self.assertEqual(post.call_count, 1)
        tail = "check the name, that Hub setup on that machine says it is a hub, and run the check it shows. " \
               "Nothing was stored."
        self.assertIn(tail, tracker_web.SETUP_PROBE_PROBLEM)
        hubs = plain(section(read("README.md"), "## Hubs (v2)"))
        self.assertIn(f"Cannot use office-laptop as a hub ({line}): " + tail, hubs)
        for part in ("Copy this code and paste it into Add a machine on", "(Settings > Hubs) within"):
            self.assertIn(part, tracker_web.SETUP_CODE_MESSAGE)
        self.assertIn("Copy this code and paste it into Add a machine on office-laptop (Settings > Hubs) within "
                      f"{th.PAIR_CODE_TTL // 60} minutes.", hubs)
        self.assertIn(": Leave hub first.", tracker_web.SETUP_ALREADY_SENDING)
        self.assertIn("Already sending to office-laptop: Leave hub first.", hubs)

    def test_check_and_address_are_what_the_screen_gives(self):
        with unittest.mock.patch.object(tracker, "firewall_line", return_value=None), \
                unittest.mock.patch.object(tracker_web, "HUB_ON", False):
            with unittest.mock.patch.object(tracker_web, "PORT", tracker_web.DEFAULT_PORT):
                hub = tracker_web.setup_state()["hub"]
            self.assertEqual(hub["address"], "office-laptop")
            self.assertEqual(hub["check"], f"Test-NetConnection office-laptop -Port {tracker_web.DEFAULT_PORT}")
            page = plain(subsections(section(read("README.md"), "## Hub mode"))[0][1])
            self.assertIn(hub["check"], page)
            with unittest.mock.patch.object(tracker_web, "PORT", 47400):
                hub = tracker_web.setup_state()["hub"]
        self.assertEqual(hub["address"], "http://office-laptop:47400")
        page = plain(subsections(section(read("README.md"), "## Hubs (v2)"))[0][1])
        for want in ("office-laptop", "http://office-laptop:47400"):
            self.assertIn(want, page)

    def test_flag_only_hub_line_is_what_hub_serve_prints(self):
        self.assertEqual(th.set_hub_flag(True), "")
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            self.assertEqual(tracker.main(["hub-serve"]), 0)
        first = out.getvalue().splitlines()[0]
        self.assertTrue(first.startswith("Hub mode: on"), first)
        self.assertIn(first, plain(section(read("README.md"), "## Hub mode")))


class Structure(unittest.TestCase):
    def test_cli_and_removal_either_way(self):
        readme = read("README.md")
        sec = section(readme, "## Hub mode")
        page = plain(subsections(sec)[0][1])
        text = plain(cli(sec))
        for want in ("python tracker.py hub-serve --add-machine",
                     "python tracker.py hub --add http://office-laptop:47321 --token <token>",
                     "Hub mode changes after Settings > Server > Restart server"):
            with self.subTest(hub_mode_cli=want):
                self.assertIn(want, text)
        for want in ("Remove", "hub-serve --remove-machine", "Stop being a hub"):
            with self.subTest(hub_mode_page=want):
                self.assertIn(want, page)
        sec = section(readme, "## Hubs (v2)")
        page = plain(subsections(sec)[0][1])
        text = plain(cli(sec))
        for want in ("python tracker.py hub --add", "python tracker.py hub --remove", "Restart server"):
            with self.subTest(hubs_cli=want):
                self.assertIn(want, text)
        for want in ("Leave hub", "hub --remove", "Make a new code", f"{th.PAIR_CODE_TTL // 60} minutes"):
            with self.subTest(hubs_page=want):
                self.assertIn(want, page)
        stale = "The page server starts its push thread only when a hub has a token at the moment it starts"
        self.assertNotIn(stale, plain(sec))

    def test_files_and_troubleshooting(self):
        readme = read("README.md")
        files = section(readme, "## Files").splitlines()

        def row(start):
            return plain(next(line for line in files if line.startswith(start)))
        for start, wants in (("| `~/.claude/tracker-machine.json` |", ("hub_tokens", "hub_pending", "setup_choice",
                                                                       "new_install")),
                             ("| `~/.claude/tracker-hub.json` |", ('"hub": true', "Create hub", "Add a machine")),
                             ("| `tracker_push.py` |", ("Join hub",))):
            for want in wants:
                with self.subTest(row=start, want=want):
                    self.assertIn(want, row(start))
        trouble = plain(section(readme, "## Troubleshooting"))
        for want in ("Add a machine", "Make a new code"):
            with self.subTest(trouble=want):
                self.assertIn(want, trouble)

    def test_develop_and_hub_mode_intro(self):
        readme = read("README.md")
        develop = plain(section(readme, "## Develop"))
        for want in ("firewall product", "Hub setup", "Join hub", "throwaway token", "tracker_push.post",
                     "uninstall starts one Windows PowerShell for a read-only lookup of the hub's firewall rule"):
            with self.subTest(develop=want):
                self.assertIn(want, develop)
        head = plain(intro(section(readme, "## Hub mode")))
        for want in ("Create hub", "at least one machine"):
            with self.subTest(intro=want):
                self.assertIn(want, head)

    def test_settings_menu_and_first_run(self):
        readme = read("README.md")
        self.assertIn("Hub setup", plain(section(readme, "## The page")))
        self.assertIn("Just this machine", plain(section(readme, "## Install on Windows")))
        paragraphs = re.split(r"\n\s*\n", section(readme, "## Hubs (v2)"))
        wants = ("Just this machine", "Create hub", "Join hub", "brand-new", "setup_choice")
        self.assertTrue(any(all(w in plain(p) for w in wants) for p in paragraphs),
                        "no paragraph of ## Hubs (v2) names " + ", ".join(wants))
        self.assertIs(tracker.FIRST_RUN_FOR_EXISTING_INSTALLS, False,
                      "README says only brand-new installs are asked: change that sentence together with this "
                      "constant (D-03)")


class Changelog(unittest.TestCase):
    def test_unreleased_bullets(self):
        part = flat(section(read("CHANGELOG.md"), "## v2.0.0 (2026-12-24)").split("\n## v")[0])
        for want in ("Stop being a hub", "Leave hub", "Make a new code", "Just this machine", "hub_pending",
                     "setup_choice", "new_install", '"hub": true', "Hub mode: on (no machine added yet)",
                     "Make a join code", "Cancel"):
            with self.subTest(want=want):
                self.assertIn(want, part)
        minutes = th.PAIR_CODE_TTL // 60
        self.assertTrue(f"within {minutes} minutes" in part or f"after {minutes} minutes" in part)
        stale = "The push thread starts only when a hub has a token when the page server starts"
        self.assertNotIn(stale, part)


class Names(unittest.TestCase):
    def test_only_made_up_names(self):
        readme = read("README.md")
        texts = (("hubs", section(readme, "## Hubs (v2)")), ("hub mode", section(readme, "## Hub mode")),
                 ("changelog", section(read("CHANGELOG.md"), "## v2.0.0 (2026-12-24)").split("\n## v")[0]))
        for name, raw in texts:
            s = flat(raw)
            with self.subTest(text=name):
                self.assertLessEqual(set(re.findall(r"https?://([A-Za-z0-9.-]+)", s)), {"office-laptop", "127.0.0.1"})
                for target in re.findall(r"Test-NetConnection (\S+)", s):
                    self.assertTrue(target == "office-laptop" or target.startswith("<"), target)
                for label in re.findall(r'(?:--add-machine|-AddMachine|Added) "([^"]+)"', s):
                    self.assertEqual(label, "home desktop")


class TwoDirections(Home):
    """SETUP-09: the pairing code made by Join hub (B) and the join code made by the hub (A), both documented."""

    def test_both_directions_documented(self):
        readme = read("README.md")
        hub = plain(subsections(section(readme, "## Hub mode"))[0][1])
        for want in ("Make a join code", "IPv4", "Copy", "Cancel", "works once", f"{th.PAIR_CODE_TTL // 60} minutes"):
            with self.subTest(hub_mode=want):
                self.assertIn(want, hub)
        hubs = plain(subsections(section(readme, "## Hubs (v2)"))[0][1])
        for want in ("Join code", "whole line", "nothing to paste back"):
            with self.subTest(hubs=want):
                self.assertIn(want, hubs)
        files = section(readme, "## Files").splitlines()
        hub_row = next(line for line in files if line.startswith("| `~/.claude/tracker-hub.json` |"))
        self.assertIn("join code", plain(hub_row))
        self.assertIn("getaddrinfo", plain(section(readme, "## Develop")))
        changelog = read("CHANGELOG.md")
        texts = (("hub mode", section(readme, "## Hub mode")), ("hubs", section(readme, "## Hubs (v2)")),
                 ("changelog", section(changelog, "## v2.0.0 (2026-12-24)").split("\n## v")[0]))
        for name, s in texts:
            with self.subTest(text=name):
                for ip in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", s):
                    self.assertTrue(ip in ("127.0.0.1", "0.0.0.0") or ip.startswith("192.0.2."), ip)
                self.assertEqual(re.findall(r"ct(?:join|hub)-[A-Za-z0-9_-]{8,}", s), [])

    def test_join_code_texts_are_the_codes(self):
        readme = read("README.md")
        hub = plain(section(readme, "## Hub mode"))
        for name, text in (("made", tracker_web.SETUP_CODE_MADE), ("wrong box", th.PAIR_WRONG_BOX)):
            with self.subTest(hub_mode=name):
                self.assertTrue(text)
                self.assertIn(text, hub)
        hubs = plain(section(readme, "## Hubs (v2)"))
        for name, text in (("malformed", th.JOIN_MALFORMED), ("wrong box", th.JOIN_WRONG_BOX)):
            with self.subTest(hubs=name):
                self.assertTrue(text)
                self.assertIn(text, hubs)
        tail = f": this machine's sessions are on its /all now and are sent every {tp.PUSH_EVERY} seconds."
        joined = tracker_web.SETUP_JOINED
        joined = joined.format(host="office-laptop", every=tp.PUSH_EVERY) if "{" in joined else joined
        self.assertIn(tail, joined)
        self.assertIn("Sending to office-laptop" + tail, hubs)
        for part in (" did not accept this join code (",
                     "): make a new join code on the hub and try again. Nothing was stored."):
            with self.subTest(refused=part):
                self.assertIn(part, tracker_web.SETUP_CODE_REFUSED)
                self.assertIn(part, hubs)


if __name__ == "__main__":
    unittest.main()
